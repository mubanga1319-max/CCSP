from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Case, Channel, CommunityAgent, Message, Subscriber, SuspectNumber
from .phone import normalise_identifier, normalise_phone
from .services import check_number, create_case
from .ussd import handle_ussd


class PhoneTests(TestCase):
    def test_zambian_formats(self):
        for raw in ["0971234567", "971234567", "+260 97 123 4567", "260971234567", "00260971234567"]:
            self.assertEqual(normalise_phone(raw), "260971234567", raw)

    def test_rejects_junk(self):
        self.assertIsNone(normalise_phone("12"))
        self.assertIsNone(normalise_phone("hello"))

    def test_account_ids(self):
        self.assertEqual(normalise_identifier("till 4455-21"), "TILL445521")


class Dialer:
    """Drive the USSD engine like a phone would."""

    def __init__(self, phone, session="s1"):
        self.phone, self.session = phone, session

    def dial(self):
        return handle_ussd(self.session, self.phone, "", True)

    def send(self, value):
        return handle_ussd(self.session, self.phone, value, False)


class UssdFlowTests(TestCase):
    def test_first_visit_asks_language_then_main_menu(self):
        d = Dialer("0971000001")
        text, end = d.dial()
        self.assertIn("Choose language", text)
        self.assertFalse(end)
        text, end = d.send("1")
        self.assertIn("1 Check a number", text)
        self.assertEqual(Subscriber.objects.get(phone="260971000001").language, "en")

    def test_returning_user_skips_language(self):
        Subscriber.objects.create(phone="260971000001", language="en")
        text, _ = Dialer("0971000001").dial()
        self.assertIn("2 Report a scam", text)

    def test_full_report_creates_case_and_sends_sms(self):
        Subscriber.objects.create(phone="260971000001", language="en")
        d = Dialer("0971000001")
        d.dial()
        d.send("2")  # report
        d.send("1")  # mobile money
        d.send("0965550001")
        d.send("500")
        d.send("1")  # today
        text, end = d.send("1")  # consent yes
        self.assertTrue(end)
        case = Case.objects.get()
        self.assertIn(case.reference, text)
        self.assertEqual(len(case.reference), 6)
        self.assertTrue(case.reference.isdigit())
        self.assertEqual(case.category, Case.Category.MOBILE_MONEY)
        self.assertEqual(case.suspect.identifier, "260965550001")
        self.assertEqual(str(case.amount_lost), "500.00")
        self.assertTrue(case.consent_to_share)
        sms = Message.objects.get(direction="out", phone="260971000001")
        self.assertIn(case.reference, sms.body)
        self.assertIn("mobile money provider", sms.body)

    def test_invalid_choice_reprompts(self):
        Subscriber.objects.create(phone="260971000001", language="en")
        d = Dialer("0971000001")
        d.dial()
        text, end = d.send("9")
        self.assertFalse(end)
        self.assertTrue(text.startswith("Invalid choice."))
        self.assertIn("1 Check a number", text)

    def test_threat_report_needs_callback(self):
        Subscriber.objects.create(phone="260971000001", language="en")
        d = Dialer("0971000001")
        d.dial()
        d.send("2")
        text, _ = d.send("5")  # More
        self.assertIn("Fake app or website", text)
        for v in ["1", "0", "0", "2", "2"]:
            d.send(v)
        case = Case.objects.get()
        self.assertEqual(case.category, Case.Category.THREAT)
        self.assertEqual(case.status, Case.Status.NEEDS_CALLBACK)

    def test_voice_clone_report_gives_callback_advice(self):
        Subscriber.objects.create(phone="260971000001", language="en")
        d = Dialer("0971000001")
        d.dial()
        for v in ["2", "3", "0961234567", "1500", "1", "1"]:
            d.send(v)
        case = Case.objects.get()
        self.assertEqual(case.category, Case.Category.VOICE_IMPERSONATION)
        sms = Message.objects.get(case=case)
        self.assertIn("code word", sms.body)

    def test_case_status_only_for_reporter(self):
        case = create_case(reporter_phone="0971000001", category=Case.Category.OTHER, send_confirmation=False)
        Subscriber.objects.create(phone="260971000001", language="en")
        Subscriber.objects.create(phone="260971000002", language="en")
        d = Dialer("0971000001")
        d.dial(); d.send("3")
        text, _ = d.send(case.reference)
        self.assertIn("waiting for review", text)
        other = Dialer("0971000002", session="s2")
        other.dial(); other.send("3")
        text, _ = other.send(case.reference)
        self.assertIn("not found", text)

    def test_screens_fit_ussd_limit(self):
        from .texts import TEXTS, t
        for key in TEXTS["en"]:
            if key.startswith(("sms_", "steps_")):
                continue
            self.assertLessEqual(len(t(key, "en", number="0971234567", count=12, ref="123456", status="x" * 40)), 182, key)

    def test_sms_fit_one_message(self):
        from .texts import t
        for cat in Case.Category.values:
            body = t("sms_report_received", "en", ref="123456", steps=t(f"steps_{cat}", "en"))
            self.assertLessEqual(len(body), 160, cat)
        for key in ["check_confirmed", "check_suspicious", "check_disputed", "check_none"]:
            body = t(key, "en", number="0971234567", count=12) + " " + t("sms_check_footer", "en")
            self.assertLessEqual(len(body), 160, key)
        for key in ["tips", "sms_help", "agent_copy", "fwd_received", "fwd_known_scam", "check_campaign"]:
            self.assertLessEqual(len(t(key, "en", ref="123456", number="0971234567")), 160, key)
        self.assertLessEqual(len(t("sms_status_update", "en", ref="123456", status=t("status_guided", "en"))), 160)

    def test_agent_reports_for_victim(self):
        CommunityAgent.objects.create(name="A", phone="260971000099", district="Chongwe")
        Subscriber.objects.create(phone="260971000099", language="en")
        d = Dialer("0971000099")
        d.dial(); d.send("2"); d.send("1")
        text, _ = d.send("0961112222")  # victim's phone
        self.assertIn("scammer", text)
        for v in ["0965550001", "0", "1", "1"]:
            d.send(v)
        case = Case.objects.get()
        self.assertEqual(case.reporter_phone, "260961112222")
        self.assertEqual(case.channel, Channel.AGENT)
        self.assertEqual(case.district, "Chongwe")
        self.assertTrue(Message.objects.filter(phone="260961112222").exists())
        self.assertTrue(Message.objects.filter(phone="260971000099").exists())


@override_settings(CCSP={**__import__("django.conf").conf.settings.CCSP, "CONFIRM_THRESHOLD": 3})
class ListingRuleTests(TestCase):
    def report(self, reporter):
        return create_case(reporter_phone=reporter, category=Case.Category.MOBILE_MONEY,
                           suspect_raw="0965550001", send_confirmation=False)

    def test_one_report_is_suspicious_not_confirmed(self):
        self.report("0971000001")
        self.assertEqual(check_number("0965550001").status, SuspectNumber.Status.SUSPICIOUS)

    def test_same_person_twice_counts_once(self):
        self.report("0971000001")
        self.report("0971000001")
        self.report("0971000001")
        self.assertEqual(SuspectNumber.objects.get().status, SuspectNumber.Status.SUSPICIOUS)

    def test_three_independent_reports_confirm(self):
        for p in ["0971000001", "0971000002", "0971000003"]:
            self.report(p)
        result = check_number("+260965550001")
        self.assertEqual(result.status, SuspectNumber.Status.CONFIRMED)
        self.assertEqual(result.count, 3)

    def test_rejected_reports_do_not_count(self):
        cases = [self.report(p) for p in ["0971000001", "0971000002", "0971000003"]]
        cases[0].status = Case.Status.REJECTED
        cases[0].save()
        self.assertEqual(SuspectNumber.objects.get().status, SuspectNumber.Status.SUSPICIOUS)

    def test_staff_lock_survives_new_reports(self):
        self.report("0971000001")
        s = SuspectNumber.objects.get()
        s.status, s.status_locked = SuspectNumber.Status.CLEARED, True
        s.save()
        for p in ["0971000002", "0971000003", "0971000004"]:
            self.report(p)
        self.assertEqual(check_number("0965550001").status, "none")

    def test_auto_confirm_off_keeps_suspicious(self):
        from django.conf import settings
        with self.settings(CCSP={**settings.CCSP, "AUTO_CONFIRM": False}):
            for p in ["0971000001", "0971000002", "0971000003"]:
                self.report(p)
            self.assertEqual(SuspectNumber.objects.get().status, SuspectNumber.Status.SUSPICIOUS)

    def test_unknown_number(self):
        self.assertEqual(check_number("0960000000").status, "none")


class GatewayTests(TestCase):
    def test_text_chain_ussd(self):
        url = reverse("ussd_callback")
        r = self.client.post(url, {"sessionId": "at1", "phoneNumber": "+260971000001", "serviceCode": "*000#", "text": ""})
        self.assertTrue(r.content.decode().startswith("CON Choose language"))
        r = self.client.post(url, {"sessionId": "at1", "phoneNumber": "+260971000001", "serviceCode": "*000#", "text": "1"})
        self.assertIn("Check a number", r.content.decode())
        r = self.client.post(url, {"sessionId": "at1", "phoneNumber": "+260971000001", "serviceCode": "*000#", "text": "1*4"})
        self.assertTrue(r.content.decode().startswith("END"))

    @override_settings(CCSP={**__import__("django.conf").conf.settings.CCSP, "GATEWAY_TOKEN": "secret"})
    def test_token_required(self):
        url = reverse("ussd_callback")
        data = {"sessionId": "at1", "phoneNumber": "+260971000001", "text": ""}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(self.client.post(url, data, HTTP_X_CCSP_TOKEN="secret").status_code, 200)

    def test_inbound_sms_check(self):
        for p in ["0971000001", "0971000002", "0971000003"]:
            create_case(reporter_phone=p, category=Case.Category.MOBILE_MONEY, suspect_raw="0965550001", send_confirmation=False)
        r = self.client.post(reverse("sms_callback"), {"from": "+260971000009", "text": "0965550001"})
        self.assertEqual(r.status_code, 200)
        reply = Message.objects.filter(direction="out", phone="260971000009").get()
        self.assertIn("WARNING", reply.body)

    def test_inbound_sms_status_and_help(self):
        case = create_case(reporter_phone="0971000001", category=Case.Category.OTHER, send_confirmation=False)
        self.client.post(reverse("sms_callback"), {"from": "0971000001", "text": f"status {case.reference}"})
        self.assertIn(case.reference, Message.objects.filter(direction="out").latest("created").body)
        self.client.post(reverse("sms_callback"), {"from": "0971000001", "text": "hello"})
        self.assertIn("SMS a number to check it", Message.objects.filter(direction="out").latest("created").body)


class ConsoleTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("triage", "t@example.com", "pass12345!")
        self.client.force_login(self.user)

    def test_dashboard_and_evidence(self):
        case = create_case(reporter_phone="0971000001", category=Case.Category.MOBILE_MONEY,
                           suspect_raw="0965550001", amount="350", send_confirmation=True)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        r = self.client.get(reverse("evidence_summary", args=[case.pk]))
        self.assertContains(r, case.reference)
        self.assertContains(r, "0965550001")
        self.assertContains(r, "K350.00")

    def test_admin_pages_load(self):
        create_case(reporter_phone="0971000001", category=Case.Category.OTHER, send_confirmation=False)
        for name in ["cases_case", "cases_suspectnumber", "cases_communityagent", "cases_message", "cases_subscriber"]:
            self.assertEqual(self.client.get(reverse(f"admin:{name}_changelist")).status_code, 200, name)
        case = Case.objects.get()
        self.assertEqual(self.client.get(reverse("admin:cases_case_change", args=[case.pk])).status_code, 200)

    def test_guided_action_sends_sms(self):
        case = create_case(reporter_phone="0971000001", category=Case.Category.OTHER, send_confirmation=False)
        self.client.post(reverse("admin:cases_case_changelist"),
                         {"action": "mark_guided_notify", "_selected_action": [case.pk]})
        case.refresh_from_db()
        self.assertEqual(case.status, Case.Status.GUIDED)
        self.assertIn("next steps", Message.objects.get(case=case).body)

    def test_simulator(self):
        self.assertEqual(self.client.get(reverse("simulator")).status_code, 200)


class CampaignTests(TestCase):
    MSG_A = "Dear Mary, you have won K5,000 in the MTN promotion. To claim send K150 fee to 0965550001 now. Offer ends today."
    MSG_B = "Dear John, you have won K8,000 in the MTN promotion. To claim send K200 fee to 0975550009 now. Offer ends today."
    MSG_OTHER = "Your ZESCO account will be disconnected tonight. Pay arrears at www.zesco-pay.xyz to avoid disconnection."

    def forward(self, phone, text):
        return self.client.post(reverse("sms_callback"), {"from": phone, "text": text})

    def test_similar_messages_join_one_campaign(self):
        from .models import Campaign, ForwardedMessage
        self.forward("0971000001", self.MSG_A)
        self.forward("0971000002", "FWD " + self.MSG_B)
        self.forward("0971000003", self.MSG_OTHER)
        self.assertEqual(ForwardedMessage.objects.count(), 3)
        self.assertEqual(Campaign.objects.count(), 2)
        promo = Campaign.objects.get(example_text=self.MSG_A)
        self.assertEqual(promo.message_count, 2)
        self.assertEqual(
            sorted(promo.numbers.values_list("identifier", flat=True)), ["260965550001", "260975550009"]
        )
        zesco = ForwardedMessage.objects.get(text=self.MSG_OTHER)
        self.assertEqual(zesco.links, ["www.zesco-pay.xyz"])

    def test_confirmed_campaign_warns_on_number_check(self):
        from .models import Campaign
        self.forward("0971000001", self.MSG_A)
        self.forward("0971000002", self.MSG_B)
        self.assertEqual(check_number("0975550009").status, "none")
        Campaign.objects.update(status=Campaign.Status.CONFIRMED)
        result = check_number("0975550009")
        self.assertEqual(result.status, "campaign")
        self.assertIn("known scam message", result.message("en"))

    def test_excluded_campaign_number_gets_no_warning(self):
        from .models import Campaign, CampaignNumber
        self.forward("0971000001", self.MSG_A)
        Campaign.objects.update(status=Campaign.Status.CONFIRMED)
        CampaignNumber.objects.update(excluded=True)
        self.assertEqual(check_number("0965550001").status, "none")

    def test_staff_cleared_number_overrides_campaign(self):
        from .models import Campaign
        self.forward("0971000001", self.MSG_A)
        Campaign.objects.update(status=Campaign.Status.CONFIRMED)
        SuspectNumber.objects.create(identifier="260965550001", status=SuspectNumber.Status.CLEARED, status_locked=True)
        self.assertEqual(check_number("0965550001").status, "none")

    def test_reply_says_known_scam_once_confirmed(self):
        from .models import Campaign
        self.forward("0971000001", self.MSG_A)
        reply = Message.objects.filter(direction="out", phone="260971000001").latest("created").body
        self.assertIn("Message recorded", reply)
        Campaign.objects.update(status=Campaign.Status.CONFIRMED)
        self.forward("0971000005", self.MSG_B)
        reply = Message.objects.filter(direction="out", phone="260971000005").latest("created").body
        self.assertIn("KNOWN SCAM", reply)

    def test_short_number_still_checked_not_forwarded(self):
        from .models import ForwardedMessage
        self.forward("0971000001", "0965550001")
        self.forward("0971000001", "CHECK 0965550001 is this number a scam please tell me")
        self.assertEqual(ForwardedMessage.objects.count(), 0)
        self.assertEqual(Message.objects.filter(direction="out").count(), 2)

    def test_merge_campaigns(self):
        from .campaigns import merge_campaigns
        from .models import Campaign
        self.forward("0971000001", self.MSG_A)
        self.forward("0971000003", self.MSG_OTHER)
        a, b = Campaign.objects.order_by("first_seen")
        merge_campaigns(a, [b])
        a.refresh_from_db()
        self.assertEqual(Campaign.objects.count(), 1)
        self.assertEqual(a.message_count, 2)
        self.assertEqual(a.messages.count(), 2)

    def test_campaign_admin_and_dashboard(self):
        from .models import Campaign
        user = get_user_model().objects.create_superuser("t", "t@example.com", "pass12345!")
        self.client.force_login(user)
        self.forward("0971000001", self.MSG_A)
        c = Campaign.objects.get()
        self.assertEqual(self.client.get(reverse("admin:cases_campaign_change", args=[c.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:cases_forwardedmessage_changelist")).status_code, 200)
        r = self.client.get(reverse("dashboard"))
        self.assertContains(r, "Campaigns to review")
        self.client.post(reverse("admin:cases_campaign_changelist"), {"action": "confirm_scam", "_selected_action": [c.pk]})
        c.refresh_from_db()
        self.assertEqual(c.status, Campaign.Status.CONFIRMED)


class PublicWebsiteTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def test_home_shows_check_form_and_dial_code(self):
        r = self.client.get(reverse("public_home"))
        self.assertContains(r, 'name="number"')
        self.assertContains(r, "*000#")
        self.assertContains(r, "No confirmed scam campaigns right now")

    def test_check_confirmed_number(self):
        for p in ["0971000001", "0971000002", "0971000003"]:
            create_case(reporter_phone=p, category=Case.Category.MOBILE_MONEY, suspect_raw="0965550001", send_confirmation=False)
        r = self.client.get(reverse("public_check"), {"number": "0965550001"})
        self.assertContains(r, "Reported as a scam")
        self.assertContains(r, 'class="verdict danger"')

    def test_check_unknown_and_invalid(self):
        r = self.client.get(reverse("public_check"), {"number": "0960000000"})
        self.assertContains(r, "No reports yet")
        r = self.client.get(reverse("public_check"), {"number": "x"})
        self.assertContains(r, "Enter a phone number like")

    def test_report_creates_web_case_and_sms(self):
        r = self.client.post(reverse("public_report"), {
            "category": "voice_imperson", "suspect": "0965550001", "amount": "1500", "when": "today",
            "description": "Sounded like my son", "transaction_ids": "MP123ABC", "phone": "0971000001", "consent": "on",
        }, follow=True)
        case = Case.objects.get()
        self.assertContains(r, case.reference)
        self.assertEqual(case.channel, Channel.WEB)
        self.assertEqual(case.transaction_ids, "MP123ABC")
        self.assertEqual(case.reporter_phone, "260971000001")
        self.assertTrue(case.consent_to_share)
        self.assertTrue(Message.objects.filter(case=case, direction="out").exists())

    def test_report_validation(self):
        r = self.client.post(reverse("public_report"), {"category": "other", "when": "today", "phone": "12"})
        self.assertContains(r, "Enter a phone number we can recognise")
        self.assertEqual(Case.objects.count(), 0)

    def test_honeypot_blocks_bots(self):
        self.client.post(reverse("public_report"), {
            "category": "other", "when": "today", "phone": "0971000001", "website": "http://spam",
        })
        self.assertEqual(Case.objects.count(), 0)

    def test_report_prefills_suspect(self):
        r = self.client.get(reverse("public_report"), {"suspect": "0965550001"})
        self.assertContains(r, 'value="0965550001"')

    def test_message_matches_confirmed_campaign(self):
        from .campaigns import record_forwarded_message
        from .models import Campaign
        text = "Dear Mary, you have won K5,000 in the airtime promotion. Send K150 fee to 0965550010 now."
        record_forwarded_message("260971000201", text)
        Campaign.objects.update(status=Campaign.Status.CONFIRMED, name="Fake prize", public_summary="Fake prize SMS asking for a fee.")
        r = self.client.post(reverse("public_message"), {"text": text.replace("Mary", "John")})
        self.assertContains(r, "This is a known scam")
        self.assertContains(r, "Fake prize SMS asking for a fee.")
        home = self.client.get(reverse("public_home"))
        self.assertContains(home, "Fake prize SMS asking for a fee.")

    def test_campaign_without_public_summary_not_shown(self):
        from .campaigns import record_forwarded_message
        from .models import Campaign
        record_forwarded_message("260971000201", "Dear Mary, you have won a prize, send the fee to 0965550010 today please.")
        Campaign.objects.update(status=Campaign.Status.CONFIRMED)
        self.assertNotContains(self.client.get(reverse("public_home")), "Dear Mary")

    def test_status_only_with_matching_phone(self):
        case = create_case(reporter_phone="0971000001", category=Case.Category.OTHER, send_confirmation=False)
        r = self.client.post(reverse("public_status"), {"reference": case.reference, "phone": "0971000001"})
        self.assertContains(r, "Received, waiting for review")
        r = self.client.post(reverse("public_status"), {"reference": case.reference, "phone": "0971000002"})
        self.assertContains(r, "find a case with that number and phone")

    def test_rate_limit(self):
        from django.conf import settings
        for _ in range(10):
            self.client.post(reverse("public_report"), {"category": "other", "when": "today", "phone": "0971000001"})
        r = self.client.post(reverse("public_report"), {"category": "other", "when": "today", "phone": "0971000001"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(Case.objects.count(), 10)

    def test_static_pages(self):
        for name in ["public_safety", "public_privacy", "public_status", "public_message", "public_report"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
