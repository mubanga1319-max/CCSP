"""
Gateway adapters: the only code that knows how a particular USSD/SMS
provider formats its requests. Everything else works with plain Python
objects, so switching provider means writing one small class here and
changing a setting.
"""
import json
import logging
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.utils.module_loading import import_string

log = logging.getLogger("cases")


# ---------------------------------------------------------------------------
# USSD
# ---------------------------------------------------------------------------
@dataclass
class UssdRequest:
    session_id: str
    phone: str
    user_input: str  # what the user typed on this screen ("" on the first request)
    is_new: bool


class TextChainUssdAdapter:
    """
    The "text chain" format used by Africa's Talking and many aggregators.

    POST form fields: sessionId, phoneNumber, serviceCode, text
    `text` holds every answer so far joined by '*' (e.g. "2*1*0971234567").
    Reply: plain text starting with "CON " (continue) or "END " (finish).
    """

    def parse(self, request):
        data = request.POST
        text = data.get("text", "") or ""
        return UssdRequest(
            session_id=data.get("sessionId", ""),
            phone=data.get("phoneNumber", ""),
            user_input=text.split("*")[-1] if text else "",
            is_new=text == "",
        )

    def render(self, message, end):
        prefix = "END " if end else "CON "
        return HttpResponse(prefix + message, content_type="text/plain; charset=utf-8")


class JsonUssdAdapter:
    """
    A simple JSON format for aggregators that send one answer at a time.

    Request:  {"session_id": "...", "msisdn": "...", "input": "...", "new": true}
    Response: {"message": "...", "end": false}
    """

    def parse(self, request):
        try:
            data = json.loads(request.body or b"{}")
        except json.JSONDecodeError:
            data = {}
        return UssdRequest(
            session_id=str(data.get("session_id", "")),
            phone=str(data.get("msisdn", "")),
            user_input=str(data.get("input", "") or ""),
            is_new=bool(data.get("new", False)),
        )

    def render(self, message, end):
        return JsonResponse({"message": message, "end": end})


def get_ussd_adapter():
    return import_string(settings.CCSP["USSD_ADAPTER"])()


# ---------------------------------------------------------------------------
# Inbound SMS
# ---------------------------------------------------------------------------
def parse_inbound_sms(request):
    """Accept form or JSON posts using common field names. Returns (phone, text)."""
    if request.content_type == "application/json":
        try:
            data = json.loads(request.body or b"{}")
        except json.JSONDecodeError:
            data = {}
    else:
        data = request.POST
    phone = data.get("from") or data.get("phone") or data.get("msisdn") or ""
    text = data.get("text") or data.get("message") or data.get("body") or ""
    return str(phone), str(text)


# ---------------------------------------------------------------------------
# Outbound SMS
# ---------------------------------------------------------------------------
class ConsoleSmsBackend:
    """Development backend: nothing leaves the server, messages are logged."""

    def send(self, phone, body):
        log.info("SMS to %s: %s", phone, body)
        return {"status": "sent", "provider_id": "console"}


class HttpJsonSmsBackend:
    """
    Generic HTTP backend for providers that accept a JSON POST.

    Configure with environment variables:
        CCSP_SMS_URL       endpoint URL
        CCSP_SMS_API_KEY   sent as "Authorization: Bearer <key>"
        CCSP_SMS_SENDER    sender ID or short code
    Adjust `payload` below to match your provider's field names.
    """

    def send(self, phone, body):
        url = os.environ["CCSP_SMS_URL"]
        payload = {"to": phone, "message": body, "from": os.environ.get("CCSP_SMS_SENDER", "")}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {os.environ.get('CCSP_SMS_API_KEY', '')}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return {"status": "sent", "provider_id": resp.headers.get("X-Message-Id", "")}
        except Exception as exc:  # noqa: BLE001 - record any provider failure
            log.error("SMS to %s failed: %s", phone, exc)
            return {"status": "failed", "provider_id": ""}


class AfricasTalkingSmsBackend:
    """
    Africa's Talking bulk SMS API (form-encoded).

        CCSP_AT_USERNAME, CCSP_AT_API_KEY, CCSP_SMS_SENDER (optional)
        CCSP_AT_SANDBOX=1 to use the sandbox endpoint
    """

    def send(self, phone, body):
        sandbox = os.environ.get("CCSP_AT_SANDBOX") == "1"
        url = (
            "https://api.sandbox.africastalking.com/version1/messaging"
            if sandbox
            else "https://api.africastalking.com/version1/messaging"
        )
        fields = {"username": os.environ["CCSP_AT_USERNAME"], "to": "+" + phone.lstrip("+"), "message": body}
        if os.environ.get("CCSP_SMS_SENDER"):
            fields["from"] = os.environ["CCSP_SMS_SENDER"]
        req = urllib.request.Request(
            url,
            data=urllib.parse.urlencode(fields).encode(),
            headers={
                "apiKey": os.environ["CCSP_AT_API_KEY"],
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read() or b"{}")
            recipients = data.get("SMSMessageData", {}).get("Recipients", [])
            first = recipients[0] if recipients else {}
            return {"status": first.get("status", "sent").lower(), "provider_id": first.get("messageId", "")}
        except Exception as exc:  # noqa: BLE001
            log.error("SMS to %s failed: %s", phone, exc)
            return {"status": "failed", "provider_id": ""}


def get_sms_backend():
    return import_string(settings.CCSP["SMS_BACKEND"])()
