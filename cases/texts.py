"""
Every word the public sees, in one place, by language.

Only English is filled in. The other languages fall back to English until a
native speaker has translated and checked each line. Safety messages must be
translated by people, not machines: a wrong word can cost someone money.

Keep USSD screens under about 160 characters; operators cut longer ones.
Placeholders in {braces} are filled in by the code and must be kept.
"""
from django.conf import settings

# Shown in the language menu in each language's own name.
LANGUAGE_MENU_ORDER = ["en", "bem", "nya", "toi", "loz"]

TEXTS = {
    "en": {
        # --- USSD screens -------------------------------------------------
        "language_menu": "Choose language\n1 English\n2 Ichibemba\n3 Chinyanja\n4 Chitonga\n5 Silozi",
        "main_menu": "{service}\n1 Check a number\n2 Report a scam\n3 Case status\n4 Safety tips\n5 Language",
        "invalid_choice": "Invalid choice.",
        "check_prompt": "Enter the number or account to check\n(e.g. 0971234567):",
        "check_invalid": "That number was not recognised. Please dial {code} and try again.",
        "check_confirmed": "WARNING: {number} has been reported as a SCAM by {count} people. Do NOT send money or share your PIN.",
        "check_suspicious": "CAUTION: {number} has {count} report(s), not yet confirmed. Be careful. Never share your PIN.",
        "check_campaign": "WARNING: {number} has been used in a known scam message. Do NOT send money or share your PIN.",
        "check_disputed": "{number} is under review. Be careful and never share your PIN.",
        "check_none": "No reports for {number}. This does not prove it is safe. Never share your PIN or OTP.",
        "report_type": "What happened?\n1 Mobile money scam\n2 Fake call or SMS\n3 Call from 'family' asking money\n4 Hacked account\n5 More",
        "report_type_more": "What happened?\n1 Threats or blackmail\n2 Fake app or website\n3 Fake video or AI\n4 Other",
        "agent_victim_phone": "AGENT: Enter the victim's phone number.\nEnter 0 if they have no phone.",
        "agent_victim_invalid": "Number not recognised. Enter the victim's number again, or 0.",
        "agent_copy": "{service}: You filed case {ref} for a community member. Thank you.",
        "report_number": "Enter the scammer's number or account.\nEnter 0 if you do not have it.",
        "report_number_invalid": "Number not recognised. Enter it again, or 0 to skip.",
        "report_amount": "How much did you lose (ZMW)?\nEnter 0 if nothing.",
        "report_amount_invalid": "Please enter numbers only, e.g. 500. Enter 0 if nothing.",
        "report_when": "When did it happen?\n1 Today\n2 This week\n3 Earlier",
        "report_consent": "May we share your report with your bank, mobile money provider or police to help you?\n1 Yes\n2 No",
        "report_done": "Report received. Your case number is {ref}. We have sent you an SMS with next steps.",
        "status_prompt": "Enter your 6-digit case number:",
        "status_result": "Case {ref}: {status}.",
        "status_not_found": "Case number not found. Check the number in your SMS.",
        "tips": "Never share your PIN or OTP. Family asking for money by call? Hang up and call back on their usual number. Agree a family code word. Check: {code}",
        "language_saved": "Language saved. Dial {code} again to continue.",
        # --- Case status as the public sees it ------------------------------
        "status_new": "received, waiting for review",
        "status_in_triage": "being reviewed by our team",
        "status_needs_callback": "a team member will call you",
        "status_guided": "next steps and evidence summary sent to you",
        "status_closed": "closed",
        "status_rejected": "closed",
        # --- SMS ------------------------------------------------------------
        "sms_report_received": "{service}: Case {ref} received. {steps} Status: dial {code} opt 3.",
        "steps_mobile_money": "Call your mobile money provider NOW to block the transaction. Keep the transaction ID.",
        "steps_fake_call_sms": "Do not reply or call back. Do not send money. Block the number.",
        "steps_hacked": "Change your password and PIN now. Warn contacts not to send money if asked from your account.",
        "steps_threat": "Do not pay. Keep all messages as evidence. A trained person will call you.",
        "steps_voice_imperson": "Call them back on the number you know. Voices can be faked. Agree a family code word.",
        "steps_fake_app_web": "Delete the app. Change any PIN or password you entered. Tell your bank or mobile money provider.",
        "steps_fake_video_ai": "Videos and voices can be faked. Do not pay for offers seen online. Real offers do not rush you.",
        "steps_other": "Do not send money or share your PIN. A team member may call you.",
        "sms_check_footer": "Report scams: dial {code}.",
        "sms_status_update": "{service}: Case {ref} update: {status}.",
        "fwd_received": "{service}: Thank you. Message recorded. Do not reply, pay or click links in it. Check numbers: {code}",
        "fwd_known_scam": "{service}: Thank you. This matches a KNOWN SCAM. Do not reply, pay or click links. Delete it.",
        "sms_help": "{service}: SMS a number to check it. Forward a scam SMS to us. STATUS + case no. for updates. To report, dial {code}.",
    },
    # Translations go here, one dict per language, same keys as English.
    # Any key left out falls back to English.
    "bem": {},
    "nya": {},
    "toi": {},
    "loz": {},
}


def t(key, lang="en", **kwargs):
    """Look up a text in the user's language, falling back to English."""
    table = TEXTS.get(lang) or {}
    template = table.get(key) or TEXTS["en"][key]
    values = {
        "service": settings.CCSP["SERVICE_NAME"],
        "code": settings.CCSP["USSD_CODE"],
    }
    values.update(kwargs)
    return template.format(**values)


def missing_translations():
    """Report which keys each language still lacks. Used by a management command."""
    english = set(TEXTS["en"])
    return {lang: sorted(english - set(table)) for lang, table in TEXTS.items() if lang != "en"}
