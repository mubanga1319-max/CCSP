"""
Data model for the Community Cyber Safety Platform.

Design notes
- Case references are numeric only, because letters are slow to type on a
  feature-phone keypad.
- Reporter phone numbers are stored so we can send SMS updates, and also kept
  as a salted hash so we can count *independent* reporters of a scam number
  without comparing raw numbers.
- A suspect number is never shown as a confirmed scam on a single report.
"""
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from .phone import hash_phone


class Language(models.TextChoices):
    ENGLISH = "en", "English"
    BEMBA = "bem", "Bemba"
    NYANJA = "nya", "Nyanja"
    TONGA = "toi", "Tonga"
    LOZI = "loz", "Lozi"


class Channel(models.TextChoices):
    USSD = "ussd", "USSD"
    SMS = "sms", "SMS"
    VOICE = "voice", "Voice line"
    AGENT = "agent", "Community agent"
    WEB = "web", "Web / WhatsApp"


class Subscriber(models.Model):
    """A phone number that has used the service. Holds preferences only."""

    phone = models.CharField(max_length=20, unique=True)
    phone_hash = models.CharField(max_length=64, db_index=True, editable=False)
    language = models.CharField(max_length=3, choices=Language.choices, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.phone_hash = hash_phone(self.phone)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.phone


class CommunityAgent(models.Model):
    """A trusted person who files reports on behalf of others."""

    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, unique=True)
    organisation = models.CharField(max_length=160, blank=True, help_text="Church, cooperative, group, etc.")
    district = models.CharField(max_length=80, blank=True)
    active = models.BooleanField(default=True)
    trained_on = models.DateField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["district", "name"]

    def __str__(self):
        return f"{self.name} ({self.district or 'no district'})"


class SuspectNumber(models.Model):
    """A phone number, mobile money account or till reported as a scam."""

    class Status(models.TextChoices):
        SUSPICIOUS = "suspicious", "Suspicious (not yet confirmed)"
        CONFIRMED = "confirmed", "Confirmed scam"
        DISPUTED = "disputed", "Disputed (under review)"
        CLEARED = "cleared", "Cleared"

    identifier = models.CharField(max_length=40, unique=True, help_text="Normalised phone number or account ID")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUSPICIOUS)
    status_locked = models.BooleanField(
        default=False,
        help_text="Set when staff decide the status manually; new reports will then not change it.",
    )
    notes = models.TextField(blank=True)
    first_reported = models.DateTimeField(auto_now_add=True)
    last_reported = models.DateTimeField(default=timezone.now)
    check_count = models.PositiveIntegerField(default=0, help_text="How many times people looked this up")

    class Meta:
        ordering = ["-last_reported"]

    def __str__(self):
        return self.identifier

    @property
    def independent_reporters(self):
        return (
            self.cases.exclude(status=Case.Status.REJECTED)
            .values("reporter_hash")
            .distinct()
            .count()
        )

    def recompute_status(self):
        """Apply the listing rule unless staff have locked the status."""
        if self.status_locked:
            return
        threshold = settings.CCSP["CONFIRM_THRESHOLD"]
        count = self.independent_reporters
        if count >= threshold and settings.CCSP.get("AUTO_CONFIRM", True):
            self.status = self.Status.CONFIRMED
        elif count > 0:
            self.status = self.Status.SUSPICIOUS
        else:
            self.status = self.Status.CLEARED
        self.save(update_fields=["status"])


def new_reference():
    """Six-digit numeric reference, easy to type on any keypad."""
    while True:
        ref = f"{secrets.randbelow(900000) + 100000}"
        if not Case.objects.filter(reference=ref).exists():
            return ref


class Case(models.Model):
    class Category(models.TextChoices):
        MOBILE_MONEY = "mobile_money", "Mobile money scam"
        FAKE_CALL_SMS = "fake_call_sms", "Fake call or SMS"
        VOICE_IMPERSONATION = "voice_imperson", "Voice of someone I know (possible voice clone)"
        HACKED = "hacked", "Hacked account or phone"
        THREAT = "threat", "Threats or blackmail"
        FAKE_APP_WEB = "fake_app_web", "Fake app or website"
        FAKE_VIDEO_AI = "fake_video_ai", "Fake video or AI content"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        NEW = "new", "New"
        IN_TRIAGE = "in_triage", "In triage"
        NEEDS_CALLBACK = "needs_callback", "Needs call-back"
        GUIDED = "guided", "Victim guided / evidence sent"
        CLOSED = "closed", "Closed"
        REJECTED = "rejected", "Rejected (false or duplicate)"

    class When(models.TextChoices):
        TODAY = "today", "Today"
        THIS_WEEK = "this_week", "This week"
        EARLIER = "earlier", "Earlier"
        UNKNOWN = "unknown", "Not given"

    reference = models.CharField(max_length=10, unique=True, default=new_reference, editable=False)
    category = models.CharField(max_length=20, choices=Category.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.USSD)
    language = models.CharField(max_length=3, choices=Language.choices, default=Language.ENGLISH)

    reporter_phone = models.CharField(max_length=20, help_text="Where SMS updates go")
    reporter_hash = models.CharField(max_length=64, db_index=True, editable=False)
    agent = models.ForeignKey(
        CommunityAgent, null=True, blank=True, on_delete=models.SET_NULL, related_name="cases",
        help_text="Set when a community agent filed the report for someone else",
    )

    suspect = models.ForeignKey(SuspectNumber, null=True, blank=True, on_delete=models.SET_NULL, related_name="cases")
    amount_lost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, help_text="ZMW")
    when = models.CharField(max_length=10, choices=When.choices, default=When.UNKNOWN)
    description = models.TextField(blank=True, help_text="Details from SMS follow-up or call-back")
    transaction_ids = models.TextField(blank=True, help_text="Mobile money or bank transaction IDs, one per line")
    district = models.CharField(max_length=80, blank=True)

    consent_to_share = models.BooleanField(
        default=False, help_text="Victim agreed that we may share this case with a bank, operator or police"
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_cases"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"#{self.reference} {self.get_category_display()}"

    def save(self, *args, **kwargs):
        self.reporter_hash = hash_phone(self.reporter_phone)
        super().save(*args, **kwargs)
        if self.suspect_id:
            self.suspect.recompute_status()


class CaseNote(models.Model):
    case = models.ForeignKey(Case, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    text = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]

    def __str__(self):
        return f"Note on #{self.case.reference}"


class Message(models.Model):
    """Every SMS in and out, for audit and for the simulator."""

    class Direction(models.TextChoices):
        IN = "in", "Inbound"
        OUT = "out", "Outbound"

    direction = models.CharField(max_length=3, choices=Direction.choices)
    phone = models.CharField(max_length=20)
    body = models.TextField()
    case = models.ForeignKey(Case, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages")
    status = models.CharField(max_length=20, default="queued")
    provider_id = models.CharField(max_length=80, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.direction} {self.phone}: {self.body[:40]}"


class UssdSession(models.Model):
    """State of a USSD conversation in progress."""

    session_id = models.CharField(max_length=100, unique=True)
    phone = models.CharField(max_length=20)
    state = models.CharField(max_length=40, default="start")
    data = models.JSONField(default=dict, blank=True)
    updated = models.DateTimeField(auto_now=True)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.session_id} ({self.state})"


class Campaign(models.Model):
    """
    A group of scam messages that use the same script. AI lets scammers send
    thousands of messages from many numbers; grouping by wording lets one
    decision cover every number and message in the campaign.
    """

    class Status(models.TextChoices):
        NEW = "new", "New (not reviewed)"
        CONFIRMED = "confirmed", "Confirmed scam campaign"
        HARMLESS = "harmless", "Not a scam"

    name = models.CharField(max_length=120, help_text="Short name staff will recognise, e.g. 'Fake ZESCO refund'")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)
    example_text = models.TextField(help_text="First message seen in this campaign")
    fingerprint = models.TextField(editable=False, help_text="Normalised words used for matching")
    ai_suspected = models.BooleanField(
        default=False, help_text="Staff judgement that the wording or volume suggests AI-generated messages"
    )
    notes = models.TextField(blank=True)
    public_summary = models.TextField(
        blank=True,
        help_text="Plain-language warning shown on the public website once the campaign is confirmed. "
        "Write it yourself; never paste a forwarded message, which may contain a real person's name.",
    )
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(default=timezone.now)
    message_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-last_seen"]

    def __str__(self):
        return self.name


class CampaignNumber(models.Model):
    """A phone number or account that appeared inside a campaign's messages."""

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="numbers")
    identifier = models.CharField(max_length=40, db_index=True)
    times_seen = models.PositiveIntegerField(default=1)
    excluded = models.BooleanField(
        default=False,
        help_text="Tick if this is a genuine number quoted in the scam (e.g. a real customer-care line), "
        "so it does not get a warning.",
    )

    class Meta:
        unique_together = [("campaign", "identifier")]

    def __str__(self):
        return self.identifier


class ForwardedMessage(models.Model):
    """A suspicious SMS that a member of the public forwarded to the service."""

    phone = models.CharField(max_length=20, help_text="Who forwarded it")
    phone_hash = models.CharField(max_length=64, db_index=True, editable=False)
    text = models.TextField()
    campaign = models.ForeignKey(Campaign, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages")
    similarity = models.FloatField(default=0, help_text="How closely it matched the campaign (0 to 1)")
    numbers = models.JSONField(default=list, blank=True, help_text="Phone numbers or accounts found in the text")
    links = models.JSONField(default=list, blank=True, help_text="Web links found in the text")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def save(self, *args, **kwargs):
        self.phone_hash = hash_phone(self.phone)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.text[:60]
