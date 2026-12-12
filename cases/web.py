"""
The public website: the same service as USSD and SMS, for people with a
smartphone or computer. Everything lands in the same database the triage
team works from.
"""
from datetime import timedelta

from django.conf import settings
from django.shortcuts import redirect, render
from django.utils import timezone

from .campaigns import record_forwarded_message
from .forms import CheckForm, MessageForm, ReportForm, StatusForm
from .models import Campaign, Case, Channel
from .ratelimit import rate_limited
from .services import check_number, create_case, public_status

VERDICTS = {
    # status -> (tone used for styling, short headline)
    "confirmed": ("danger", "Reported as a scam"),
    "campaign": ("danger", "Used in a known scam message"),
    "suspicious": ("caution", "Be careful"),
    "disputed": ("caution", "Under review"),
    "none": ("neutral", "No reports yet"),
}


def web_explanation(result):
    """One plain sentence for the website (USSD/SMS use shorter wording)."""
    n = result.count
    people = "1 person has" if n == 1 else f"{n} different people have"
    if result.status == "confirmed":
        return f"{people} reported this number to us for scams."
    if result.status == "campaign":
        return "This number appears in scam messages that our team has confirmed."
    if result.status == "suspicious":
        return f"{people} reported this number. Our team hasn't confirmed it yet."
    if result.status == "disputed":
        return "The owner of this number has asked us to review it. Our team is checking."
    return "Nobody has reported this number to us."


def _base_context():
    return {"service": settings.CCSP["SERVICE_NAME"], "ussd_code": settings.CCSP["USSD_CODE"]}


def active_warnings(limit=4):
    """Confirmed campaigns with a staff-written public summary, newest first."""
    since = timezone.now() - timedelta(days=60)
    return (
        Campaign.objects.filter(status=Campaign.Status.CONFIRMED, last_seen__gte=since)
        .exclude(public_summary="")
        .order_by("-last_seen")[:limit]
    )


def home(request):
    ctx = _base_context()
    ctx.update({"form": CheckForm(), "warnings": active_warnings()})
    return render(request, "public/home.html", ctx)


@rate_limited("check", limit=60, window_seconds=3600, methods=("GET",))
def check(request):
    form = CheckForm(request.GET or None)
    ctx = _base_context()
    ctx["form"] = form
    if form.is_valid():
        result = check_number(form.cleaned_data["number"])
        tone, headline = VERDICTS.get(result.status, VERDICTS["none"])
        ctx["result"] = {"tone": tone, "headline": headline, "message": web_explanation(result), "status": result.status}
    elif not request.GET:
        return redirect("public_home")
    return render(request, "public/check.html", ctx)


@rate_limited("report", limit=10, window_seconds=3600)
def report(request):
    form = ReportForm(request.POST or None, initial={"suspect": request.GET.get("suspect", "")[:40]})
    if request.method == "POST" and form.is_valid():
        if form.is_spam():
            return redirect("public_report_done")
        d = form.cleaned_data
        case = create_case(
            reporter_phone=d["phone"],
            category=d["category"],
            suspect_raw=d["suspect"] or None,
            amount=d["amount"] if d["amount"] else None,
            when=d["when"],
            consent=d["consent"],
            channel=Channel.WEB,
            language="en",
            description=d["description"],
        )
        if d["transaction_ids"]:
            case.transaction_ids = d["transaction_ids"]
            case.save(update_fields=["transaction_ids"])
        request.session["last_case"] = case.reference
        return redirect("public_report_done")
    ctx = _base_context()
    ctx["form"] = form
    return render(request, "public/report.html", ctx)


def report_done(request):
    ref = request.session.pop("last_case", None)
    ctx = _base_context()
    ctx["reference"] = ref
    return render(request, "public/report_done.html", ctx)


@rate_limited("message", limit=20, window_seconds=3600)
def message(request):
    form = MessageForm(request.POST or None)
    ctx = _base_context()
    if request.method == "POST" and form.is_valid():
        if form.is_spam():
            ctx["known"] = False
            return render(request, "public/message_done.html", ctx)
        fwd = record_forwarded_message(form.cleaned_data["phone"] or "web", form.cleaned_data["text"])
        ctx["known"] = bool(fwd.campaign and fwd.campaign.status == Campaign.Status.CONFIRMED)
        ctx["warning"] = fwd.campaign.public_summary if ctx["known"] else ""
        return render(request, "public/message_done.html", ctx)
    ctx["form"] = form
    return render(request, "public/message.html", ctx)


@rate_limited("status", limit=20, window_seconds=3600)
def status(request):
    form = StatusForm(request.POST or None)
    ctx = _base_context()
    ctx["form"] = form
    if request.method == "POST" and form.is_valid() and not form.is_spam():
        case = Case.objects.filter(
            reference=form.cleaned_data["reference"], reporter_phone=form.cleaned_data["phone"]
        ).first()
        if case:
            ctx["case"] = {"reference": case.reference, "status": public_status(case, "en"), "created": case.created}
        else:
            ctx["not_found"] = True
    return render(request, "public/status.html", ctx)


def privacy(request):
    return render(request, "public/privacy.html", _base_context())


def safety(request):
    return render(request, "public/safety.html", _base_context())
