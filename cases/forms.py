"""Forms for the public website. Every form has a hidden honeypot field that
people never see; automated spam tends to fill it in."""
from django import forms

from .models import Case
from .phone import normalise_identifier, normalise_phone


class HoneypotMixin(forms.Form):
    website = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))

    def is_spam(self):
        return bool(self.data.get("website"))


def clean_phone_value(value, required=True):
    value = (value or "").strip()
    if not value:
        if required:
            raise forms.ValidationError("Enter your phone number, for example 0971234567.")
        return ""
    phone = normalise_phone(value)
    if not phone:
        raise forms.ValidationError("Enter a phone number we can recognise, for example 0971234567.")
    return phone


class CheckForm(forms.Form):
    number = forms.CharField(
        max_length=40,
        label="Phone number or account",
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "off", "placeholder": "0971234567"}),
    )

    def clean_number(self):
        value = self.cleaned_data["number"]
        if not normalise_identifier(value):
            raise forms.ValidationError("Enter a phone number like 0971234567, or a mobile money or till account.")
        return value


WEB_CATEGORIES = [
    (Case.Category.MOBILE_MONEY, "Mobile money scam"),
    (Case.Category.FAKE_CALL_SMS, "Fake call or SMS"),
    (Case.Category.VOICE_IMPERSONATION, "A call from 'family' or someone I know asking for money"),
    (Case.Category.HACKED, "My account or phone was hacked"),
    (Case.Category.THREAT, "Threats or blackmail"),
    (Case.Category.FAKE_APP_WEB, "Fake app or website"),
    (Case.Category.FAKE_VIDEO_AI, "Fake video or AI content"),
    (Case.Category.OTHER, "Something else"),
]


class ReportForm(HoneypotMixin):
    category = forms.ChoiceField(choices=WEB_CATEGORIES, widget=forms.RadioSelect, label="What happened?")
    suspect = forms.CharField(
        max_length=40, required=False, label="The scammer's number or account",
        help_text="Leave empty if you don't have it.",
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "off"}),
    )
    amount = forms.DecimalField(
        required=False, min_value=0, max_digits=12, decimal_places=2, label="Money lost (Kwacha)",
        help_text="Leave empty if you lost nothing.",
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
    )
    when = forms.ChoiceField(
        choices=[(Case.When.TODAY, "Today"), (Case.When.THIS_WEEK, "This week"), (Case.When.EARLIER, "Earlier")],
        widget=forms.RadioSelect, label="When did it happen?",
    )
    description = forms.CharField(
        max_length=2000, required=False, label="What happened, in your own words",
        widget=forms.Textarea(attrs={"rows": 4}),
    )
    transaction_ids = forms.CharField(
        max_length=300, required=False, label="Transaction ID",
        help_text="From your mobile money or bank SMS, if you sent money.",
    )
    phone = forms.CharField(
        max_length=20, label="Your phone number",
        help_text="We send your case number and updates here by SMS.",
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}),
    )
    consent = forms.BooleanField(
        required=False,
        label="You may share my report with my bank, mobile money provider or the police to help me.",
    )

    def clean_suspect(self):
        value = self.cleaned_data.get("suspect", "").strip()
        if value and not normalise_identifier(value):
            raise forms.ValidationError("We can't recognise that number. Check it, or leave it empty.")
        return value

    def clean_phone(self):
        return clean_phone_value(self.cleaned_data.get("phone"))


class MessageForm(HoneypotMixin):
    text = forms.CharField(
        min_length=10, max_length=1600, label="The message you received",
        widget=forms.Textarea(attrs={"rows": 6, "placeholder": "Paste or type the whole message here"}),
    )
    phone = forms.CharField(
        max_length=20, required=False, label="Your phone number (optional)",
        help_text="Only used if our team needs to ask you about it.",
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}),
    )

    def clean_phone(self):
        return clean_phone_value(self.cleaned_data.get("phone"), required=False)


class StatusForm(HoneypotMixin):
    reference = forms.CharField(
        max_length=10, label="Case number",
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off", "placeholder": "6 digits"}),
    )
    phone = forms.CharField(
        max_length=20, label="The phone number you reported with",
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}),
    )

    def clean_reference(self):
        ref = "".join(ch for ch in self.cleaned_data["reference"] if ch.isdigit())
        if len(ref) != 6:
            raise forms.ValidationError("Your case number has 6 digits. You'll find it in our SMS.")
        return ref

    def clean_phone(self):
        return clean_phone_value(self.cleaned_data.get("phone"))
