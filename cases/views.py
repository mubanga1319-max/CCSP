import json
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Sum
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .gateways import get_ussd_adapter, parse_inbound_sms
from .models import Campaign, Case, Channel, ForwardedMessage, Message, SuspectNumber
from .phone import display_phone, normalise_phone
from .sms import handle_inbound_sms
from .ussd import handle_ussd


def _gateway_allowed(request):
    expected = settings.CCSP["GATEWAY_TOKEN"]
    if not expected:
        return True
    given = request.headers.get("X-CCSP-Token") or request.GET.get("token", "")
    return secrets.compare_digest(given, expected)


# ---------------------------------------------------------------------------
# Gateway callbacks
# ---------------------------------------------------------------------------
@csrf_exempt
@require_POST
def ussd_callback(request):
    if not _gateway_allowed(request):
        return HttpResponseForbidden("bad token")
    adapter = get_ussd_adapter()
    req = adapter.parse(request)
    if not req.session_id or not req.phone:
        return adapter.render("Service error. Please try again.", end=True)
    text, end = handle_ussd(req.session_id, req.phone, req.user_input, req.is_new)
    return adapter.render(text, end)


@csrf_exempt
@require_POST
def sms_callback(request):
    if not _gateway_allowed(request):
        return HttpResponseForbidden("bad token")
    phone, text = parse_inbound_sms(request)
    if not phone:
        return JsonResponse({"ok": False, "error": "missing phone"}, status=400)
    handle_inbound_sms(phone, text)
    return JsonResponse({"ok": True})


# ---------------------------------------------------------------------------
# Triage console pages
# ---------------------------------------------------------------------------
@staff_member_required
def dashboard(request):
    since = timezone.now() - timedelta(days=30)
    cases = Case.objects.all()
    recent = cases.filter(created__gte=since)
    context = {
        **admin.site.each_context(request),
        "title": "Dashboard",
        "open_cases": cases.exclude(status__in=[Case.Status.CLOSED, Case.Status.REJECTED]).count(),
        "needs_callback": cases.filter(status=Case.Status.NEEDS_CALLBACK).count(),
        "new_cases": cases.filter(status=Case.Status.NEW).count(),
        "recent_total": recent.count(),
        "recent_lost": recent.aggregate(total=Sum("amount_lost"))["total"] or 0,
        "by_category": [
            (dict(Case.Category.choices).get(r["category"], r["category"]), r["n"])
            for r in recent.values("category").annotate(n=Count("id")).order_by("-n")
        ],
        "by_channel": [
            (dict(Channel.choices).get(r["channel"], r["channel"]), r["n"])
            for r in recent.values("channel").annotate(n=Count("id")).order_by("-n")
        ],
        "confirmed_numbers": SuspectNumber.objects.filter(status=SuspectNumber.Status.CONFIRMED).count(),
        "suspicious_numbers": SuspectNumber.objects.filter(status=SuspectNumber.Status.SUSPICIOUS).count(),
        "top_numbers": [
            (s.pk, display_phone(s.identifier), s.get_status_display(), s.n)
            for s in SuspectNumber.objects.exclude(status=SuspectNumber.Status.CLEARED)
            .annotate(n=Count("cases"))
            .order_by("-n")[:10]
        ],
        "latest": cases.select_related("suspect")[:10],
        "forwarded_recent": ForwardedMessage.objects.filter(created__gte=since).count(),
        "campaigns_new": Campaign.objects.filter(status=Campaign.Status.NEW).count(),
        "campaigns_confirmed": Campaign.objects.filter(status=Campaign.Status.CONFIRMED).count(),
        "top_campaigns": Campaign.objects.exclude(status=Campaign.Status.HARMLESS)
        .filter(last_seen__gte=since)
        .order_by("-message_count")[:8],
        "voice_clone_recent": recent.filter(category=Case.Category.VOICE_IMPERSONATION).count(),
    }
    return render(request, "cases/dashboard.html", context)


@staff_member_required
def evidence_summary(request, pk):
    case = get_object_or_404(Case.objects.select_related("suspect", "agent"), pk=pk)
    other_reports = 0
    if case.suspect:
        other_reports = max(case.suspect.independent_reporters - 1, 0)
    return render(
        request,
        "cases/evidence_summary.html",
        {
            "case": case,
            "reporter": display_phone(case.reporter_phone),
            "suspect": display_phone(case.suspect.identifier) if case.suspect else None,
            "other_reports": other_reports,
            "campaigns": Campaign.objects.filter(numbers__identifier=case.suspect.identifier).distinct()
            if case.suspect
            else [],
            "messages_log": case.messages.order_by("created"),
            "notes": case.notes.select_related("author"),
            "generated": timezone.now(),
            "service": settings.CCSP["SERVICE_NAME"],
        },
    )


# ---------------------------------------------------------------------------
# Phone simulator (for development, training and demos)
# ---------------------------------------------------------------------------
def _simulator_allowed(request):
    return settings.DEBUG or (request.user.is_authenticated and request.user.is_staff)


def simulator(request):
    if not _simulator_allowed(request):
        raise Http404
    return render(request, "cases/simulator.html", {"ussd_code": settings.CCSP["USSD_CODE"]})


@require_POST
def simulator_ussd(request):
    if not _simulator_allowed(request):
        raise Http404
    data = json.loads(request.body or b"{}")
    text, end = handle_ussd(
        str(data.get("session_id", "")), str(data.get("phone", "")), str(data.get("input", "")), bool(data.get("new"))
    )
    return JsonResponse({"message": text, "end": end})


@require_POST
def simulator_sms(request):
    if not _simulator_allowed(request):
        raise Http404
    data = json.loads(request.body or b"{}")
    handle_inbound_sms(str(data.get("phone", "")), str(data.get("text", "")))
    return JsonResponse({"ok": True})


@require_GET
def simulator_inbox(request):
    if not _simulator_allowed(request):
        raise Http404
    phone = normalise_phone(request.GET.get("phone", "")) or ""
    msgs = Message.objects.filter(phone=phone).order_by("-created")[:30]
    return JsonResponse(
        {
            "messages": [
                {"direction": m.direction, "body": m.body, "time": timezone.localtime(m.created).strftime("%H:%M")}
                for m in msgs
            ]
        }
    )
