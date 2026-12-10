"""
Business logic shared by USSD, SMS, the console and (later) the voice line.
Nothing here knows which channel a request came from.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .campaigns import confirmed_campaign_for
from .gateways import get_sms_backend
from .models import Case, Channel, Message, Subscriber, SuspectNumber
from .phone import display_phone, normalise_identifier, normalise_phone
from .texts import t


# ---------------------------------------------------------------------------
# Subscribers
# ---------------------------------------------------------------------------
def get_subscriber(phone):
    phone = normalise_phone(phone) or phone
    sub, _ = Subscriber.objects.get_or_create(phone=phone)
    return sub


# ---------------------------------------------------------------------------
# SMS
# ---------------------------------------------------------------------------
def send_sms(phone, body, case=None):
    """Send an SMS through the configured backend and log it."""
    result = get_sms_backend().send(phone, body)
    return Message.objects.create(
        direction=Message.Direction.OUT,
        phone=phone,
        body=body,
        case=case,
        status=result.get("status", "sent"),
        provider_id=result.get("provider_id", ""),
    )


# ---------------------------------------------------------------------------
# Number checks
# ---------------------------------------------------------------------------
@dataclass
class CheckResult:
    identifier: str | None
    status: str  # "invalid", "none", or a SuspectNumber.Status value
    count: int = 0

    def message(self, lang):
        if self.status == "invalid":
            return t("check_invalid", lang)
        number = display_phone(self.identifier)
        key = {
            "campaign": "check_campaign",
            SuspectNumber.Status.CONFIRMED: "check_confirmed",
            SuspectNumber.Status.SUSPICIOUS: "check_suspicious",
            SuspectNumber.Status.DISPUTED: "check_disputed",
        }.get(self.status, "check_none")
        return t(key, lang, number=number, count=self.count)


def check_number(raw):
    identifier = normalise_identifier(raw)
    if not identifier:
        return CheckResult(None, "invalid")
    suspect = SuspectNumber.objects.filter(identifier=identifier).first()
    if suspect:
        SuspectNumber.objects.filter(pk=suspect.pk).update(check_count=suspect.check_count + 1)
    # A staff decision on the number itself always wins.
    if suspect and suspect.status_locked:
        if suspect.status == SuspectNumber.Status.CLEARED:
            return CheckResult(identifier, "none")
        return CheckResult(identifier, suspect.status, suspect.independent_reporters)
    if suspect and suspect.status == SuspectNumber.Status.CONFIRMED:
        return CheckResult(identifier, suspect.status, suspect.independent_reporters)
    # Used inside a confirmed scam message campaign (e.g. found in forwarded SMS).
    if confirmed_campaign_for(identifier):
        return CheckResult(identifier, "campaign")
    if not suspect or suspect.status == SuspectNumber.Status.CLEARED:
        return CheckResult(identifier, "none")
    return CheckResult(identifier, suspect.status, suspect.independent_reporters)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
CALLBACK_CATEGORIES = {Case.Category.THREAT}


@transaction.atomic
def create_case(
    *,
    reporter_phone,
    category,
    suspect_raw=None,
    amount=None,
    when=Case.When.UNKNOWN,
    consent=False,
    channel=Channel.USSD,
    language="en",
    agent=None,
    description="",
    district="",
    send_confirmation=True,
):
    reporter_phone = normalise_phone(reporter_phone) or reporter_phone
    suspect = None
    identifier = normalise_identifier(suspect_raw) if suspect_raw else None
    if identifier:
        suspect, _ = SuspectNumber.objects.get_or_create(identifier=identifier)
        suspect.last_reported = timezone.now()
        suspect.save(update_fields=["last_reported"])

    status = Case.Status.NEEDS_CALLBACK if category in CALLBACK_CATEGORIES else Case.Status.NEW
    case = Case.objects.create(
        reporter_phone=reporter_phone,
        category=category,
        suspect=suspect,
        amount_lost=Decimal(amount) if amount else None,
        when=when,
        consent_to_share=consent,
        channel=channel,
        language=language,
        agent=agent,
        description=description,
        district=district,
        status=status,
    )
    if send_confirmation:
        body = t("sms_report_received", language, ref=case.reference, steps=t(f"steps_{category}", language))
        send_sms(reporter_phone, body, case=case)
    return case


def public_status(case, lang=None):
    return t(f"status_{case.status}", lang or case.language)


def notify_status(case):
    """Send the victim an SMS with the current status of their case."""
    body = t("sms_status_update", case.language, ref=case.reference, status=public_status(case))
    return send_sms(case.reporter_phone, body, case=case)
