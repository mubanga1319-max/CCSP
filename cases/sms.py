"""
Inbound SMS keywords. Kept very simple so they work on any phone:

    <a number>            check that number
    CHECK <number>        same
    STATUS <case number>  status of your own case
    FWD <message>         report a suspicious SMS (or just forward it:
                          any longer message with words is treated as a
                          forwarded SMS, because most feature phones
                          forward the text as it is)
    HELP (or anything else) how to use the service
"""
import re

from .campaigns import record_forwarded_message
from .models import Campaign, Case, Message
from .phone import normalise_identifier, normalise_phone
from .services import check_number, get_subscriber, public_status, send_sms
from .texts import t


def handle_inbound_sms(phone, text):
    phone = normalise_phone(phone) or phone
    subscriber = get_subscriber(phone)
    lang = subscriber.language or "en"
    Message.objects.create(direction=Message.Direction.IN, phone=phone, body=text, status="received")

    words = text.strip().split(None, 1)
    keyword = words[0].upper() if words else ""
    rest = words[1] if len(words) > 1 else ""

    if keyword == "STATUS":
        ref = re.sub(r"\D", "", rest)
        case = Case.objects.filter(reference=ref, reporter_phone=phone).first()
        reply = (
            t("status_result", lang, ref=case.reference, status=public_status(case, lang))
            if case
            else t("status_not_found", lang)
        )
        return send_sms(phone, reply, case=case)

    if keyword in {"FWD", "FW", "FORWARD"} or (keyword not in {"CHECK", "HELP"} and looks_forwarded(text)):
        body = rest if keyword in {"FWD", "FW", "FORWARD"} else text
        if body.strip():
            fwd = record_forwarded_message(phone, body)
            known = fwd.campaign and fwd.campaign.status == Campaign.Status.CONFIRMED
            return send_sms(phone, t("fwd_known_scam" if known else "fwd_received", lang))

    target = rest if keyword == "CHECK" else text
    if keyword not in {"HELP", "INFO", "?"} and normalise_identifier(target) and re.search(r"\d{4,}", target):
        result = check_number(target)
        return send_sms(phone, result.message(lang) + " " + t("sms_check_footer", lang))

    return send_sms(phone, t("sms_help", lang))


def looks_forwarded(text):
    """A message with several words is a forwarded SMS, not a command or a number."""
    words = re.findall(r"[A-Za-z]{2,}", text)
    return len(text.strip()) >= 30 and len(words) >= 4
