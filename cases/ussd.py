"""
The USSD menu as a small state machine.

Each state has a handler that receives the user's answer and returns
(next_state, screen_text, end_session). Session state lives in the
database, so the engine works with any gateway and survives restarts.

Menu tree (English):

    [Language]  (first visit only)
    Main menu
      1 Check a number   -> enter number -> result (END) + SMS
      2 Report a scam    -> type -> number -> amount -> when -> consent -> done (END) + SMS
      3 Case status      -> enter case number -> status (END)
      4 Safety tips      -> tips (END) + SMS
      5 Language         -> choose -> saved (END)
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import Case, Channel, CommunityAgent, UssdSession
from .phone import normalise_identifier, normalise_phone
from .services import check_number, create_case, get_subscriber, public_status, send_sms
from .texts import LANGUAGE_MENU_ORDER, t

# At most 5 options per screen, so less common types sit under "5 More".
REPORT_TYPES = {
    "1": Case.Category.MOBILE_MONEY,
    "2": Case.Category.FAKE_CALL_SMS,
    "3": Case.Category.VOICE_IMPERSONATION,
    "4": Case.Category.HACKED,
}
REPORT_TYPES_MORE = {
    "1": Case.Category.THREAT,
    "2": Case.Category.FAKE_APP_WEB,
    "3": Case.Category.FAKE_VIDEO_AI,
    "4": Case.Category.OTHER,
}
WHEN_CHOICES = {"1": Case.When.TODAY, "2": Case.When.THIS_WEEK, "3": Case.When.EARLIER}


class UssdEngine:
    def __init__(self, session, subscriber):
        self.session = session
        self.subscriber = subscriber

    @property
    def lang(self):
        return self.subscriber.language or "en"

    # -- helpers ---------------------------------------------------------
    def cont(self, state, key, **kw):
        return state, t(key, self.lang, **kw), False

    def end(self, text):
        return "done", text, True

    def retry(self, state, key, **kw):
        """Show the same screen again with an 'invalid choice' line on top."""
        return state, t("invalid_choice", self.lang) + "\n" + t(key, self.lang, **kw), False

    def main_menu(self):
        return self.cont("main", "main_menu")

    # -- entry point -----------------------------------------------------
    def handle(self, user_input):
        state = self.session.state
        user_input = (user_input or "").strip()
        if state == "start":
            if not self.subscriber.language:
                return self.cont("choose_language_first", "language_menu")
            return self.main_menu()
        handler = getattr(self, f"on_{state}", None)
        if handler is None:
            return self.main_menu()
        return handler(user_input)

    # -- language --------------------------------------------------------
    def _set_language(self, choice):
        if choice.isdigit() and 1 <= int(choice) <= len(LANGUAGE_MENU_ORDER):
            self.subscriber.language = LANGUAGE_MENU_ORDER[int(choice) - 1]
            self.subscriber.save(update_fields=["language"])
            return True
        return False

    def on_choose_language_first(self, value):
        if not self._set_language(value):
            return self.retry("choose_language_first", "language_menu")
        return self.main_menu()

    def on_choose_language(self, value):
        if not self._set_language(value):
            return self.retry("choose_language", "language_menu")
        return self.end(t("language_saved", self.lang))

    # -- main menu -------------------------------------------------------
    def on_main(self, value):
        if value == "1":
            return self.cont("check_number", "check_prompt")
        if value == "2":
            return self.cont("report_type", "report_type")
        if value == "3":
            return self.cont("status_ref", "status_prompt")
        if value == "4":
            tips = t("tips", self.lang)
            send_sms(self.subscriber.phone, tips)
            return self.end(tips)
        if value == "5":
            return self.cont("choose_language", "language_menu")
        return self.retry("main", "main_menu")

    # -- check a number --------------------------------------------------
    def on_check_number(self, value):
        result = check_number(value)
        text = result.message(self.lang)
        if result.status != "invalid":
            send_sms(self.subscriber.phone, text + " " + t("sms_check_footer", self.lang))
        return self.end(text)

    # -- report ----------------------------------------------------------
    @property
    def agent(self):
        return CommunityAgent.objects.filter(phone=self.subscriber.phone, active=True).first()

    def on_report_type(self, value):
        if value == "5":
            return self.cont("report_type_more", "report_type_more")
        category = REPORT_TYPES.get(value)
        if not category:
            return self.retry("report_type", "report_type")
        return self._after_type(category)

    def on_report_type_more(self, value):
        category = REPORT_TYPES_MORE.get(value)
        if not category:
            return self.retry("report_type_more", "report_type_more")
        return self._after_type(category)

    def _after_type(self, category):
        self.session.data["category"] = category
        if self.agent:
            # Community agents report on behalf of someone else.
            return self.cont("report_victim", "agent_victim_phone")
        return self.cont("report_number", "report_number")

    def on_report_victim(self, value):
        if value == "0":
            self.session.data["victim"] = None
        else:
            victim = normalise_phone(value)
            if not victim:
                return self.cont("report_victim", "agent_victim_invalid")
            self.session.data["victim"] = victim
        return self.cont("report_number", "report_number")

    def on_report_number(self, value):
        if value == "0":
            self.session.data["suspect"] = None
        else:
            if not normalise_identifier(value):
                return self.cont("report_number", "report_number_invalid")
            self.session.data["suspect"] = value
        return self.cont("report_amount", "report_amount")

    def on_report_amount(self, value):
        cleaned = value.replace(",", "")
        try:
            amount = float(cleaned)
            if amount < 0:
                raise ValueError
        except ValueError:
            return self.cont("report_amount", "report_amount_invalid")
        self.session.data["amount"] = cleaned if amount > 0 else None
        return self.cont("report_when", "report_when")

    def on_report_when(self, value):
        when = WHEN_CHOICES.get(value)
        if not when:
            return self.retry("report_when", "report_when")
        self.session.data["when"] = when
        return self.cont("report_consent", "report_consent")

    def on_report_consent(self, value):
        if value not in {"1", "2"}:
            return self.retry("report_consent", "report_consent")
        data = self.session.data
        agent = self.agent
        victim = data.get("victim") if agent else None
        case = create_case(
            reporter_phone=victim or self.subscriber.phone,
            category=data["category"],
            suspect_raw=data.get("suspect"),
            amount=data.get("amount"),
            when=data.get("when", Case.When.UNKNOWN),
            consent=value == "1",
            channel=Channel.AGENT if agent else Channel.USSD,
            language=self.lang,
            agent=agent,
            district=agent.district if agent else "",
        )
        if agent and victim:
            # The victim got the confirmation SMS; give the agent the reference too.
            send_sms(self.subscriber.phone, t("agent_copy", self.lang, ref=case.reference), case=case)
        return self.end(t("report_done", self.lang, ref=case.reference))

    # -- status ----------------------------------------------------------
    def on_status_ref(self, value):
        ref = "".join(ch for ch in value if ch.isdigit())
        # Only the person who reported can see the status of a case.
        case = Case.objects.filter(reference=ref, reporter_phone=self.subscriber.phone).first()
        if not case:
            return self.end(t("status_not_found", self.lang))
        return self.end(t("status_result", self.lang, ref=case.reference, status=public_status(case, self.lang)))


def handle_ussd(session_id, phone, user_input, is_new):
    """Process one USSD request. Returns (screen_text, end_session)."""
    subscriber = get_subscriber(phone)
    timeout = timezone.now() - timedelta(minutes=settings.CCSP["USSD_SESSION_MINUTES"])
    UssdSession.objects.filter(updated__lt=timeout).delete()

    session = UssdSession.objects.filter(session_id=session_id).first()
    if session is None or is_new:
        UssdSession.objects.filter(session_id=session_id).delete()
        session = UssdSession.objects.create(session_id=session_id, phone=subscriber.phone)
        user_input = ""

    engine = UssdEngine(session, subscriber)
    next_state, text, end = engine.handle(user_input)
    if end:
        session.delete()
    else:
        session.state = next_state
        session.save()
    return text, end
