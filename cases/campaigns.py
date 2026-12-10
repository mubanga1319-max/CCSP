"""
Grouping forwarded scam messages into campaigns.

AI lets one scammer write thousands of slightly different messages and send
them from many SIM cards, so blocking numbers one at a time falls behind.
Messages from the same campaign still share most of their wording, so we
compare *wording* rather than numbers:

1. Normalise the text: lower-case it, and replace phone numbers, amounts,
   links and names-in-greetings with placeholders, so "Send K500 to
   0971234567" and "Send K800 to 0961112222" look the same.
2. Turn it into a set of word pairs (bigrams).
3. Compare with each recent campaign using Jaccard similarity
   (shared pairs / all pairs). At or above CAMPAIGN_MATCH it joins that
   campaign; otherwise it starts a new one for staff to review.

This is deliberately simple, explainable and runs on a small server. It
does not try to decide whether a message was written by AI: no tool can do
that reliably, and a wrong answer would mislead people. Staff can tick
"AI suspected" on a campaign from what they see (volume, many numbers,
fluent local-language text).
"""
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Campaign, CampaignNumber, ForwardedMessage
from .phone import normalise_phone

LINK_RE = re.compile(
    r"(https?://\S+|www\.\S+|\b[a-z0-9-]+\.(?:com|zm|co|net|org|info|xyz|top|online|site|link|app|live|vip|cc)\b\S*)",
    re.IGNORECASE,
)
PHONE_RE = re.compile(r"(?<!\w)(\+?\d[\d\s-]{7,15}\d)(?!\w)")
AMOUNT_RE = re.compile(r"\b(?:k|zmw|kwacha|mk|mwk)\s?\d[\d,.]*\b|\b\d[\d,.]*\s?(?:kwacha|zmw)\b", re.IGNORECASE)
NUMBER_RE = re.compile(r"\d+")
WORD_RE = re.compile(r"[a-zÀ-ɏ']+|<[a-z]+>")


def extract_links(text):
    return sorted({m.group(0).rstrip(".,);") for m in LINK_RE.finditer(text)})


def extract_numbers(text):
    found = set()
    for m in PHONE_RE.finditer(text):
        phone = normalise_phone(m.group(1))
        if phone:
            found.add(phone)
    return sorted(found)


def normalise_text(text):
    text = text.lower()
    text = LINK_RE.sub(" <link> ", text)
    text = AMOUNT_RE.sub(" <amount> ", text)
    text = PHONE_RE.sub(" <phone> ", text)
    text = NUMBER_RE.sub(" <n> ", text)
    # "Dear Mary," / "Hello John" -> drop the name the scammer personalised
    text = re.sub(r"\b(dear|hello|hi|mwapoleni|muli bwanji)\s+[a-z']+", r"\1 <name>", text)
    return " ".join(WORD_RE.findall(text))


def features(normalised):
    words = normalised.split()
    if len(words) < 3:
        return set(words)
    return {f"{a} {b}" for a, b in zip(words, words[1:])}


def similarity(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def best_campaign(fp):
    """Return (campaign, score) for the closest recent campaign."""
    window = timezone.now() - timedelta(days=settings.CCSP.get("CAMPAIGN_WINDOW_DAYS", 90))
    target = features(fp)
    best, best_score = None, 0.0
    for campaign in Campaign.objects.filter(last_seen__gte=window).only("id", "fingerprint")[:2000]:
        score = similarity(target, features(campaign.fingerprint))
        if score > best_score:
            best, best_score = campaign, score
    return best, best_score


def auto_name(text):
    words = re.sub(r"\s+", " ", text).strip().split(" ")
    return "Unreviewed: " + " ".join(words[:7])[:100]


@transaction.atomic
def record_forwarded_message(phone, text):
    """Store a forwarded message, match it to a campaign, and return it."""
    fp = normalise_text(text)
    numbers = extract_numbers(text)
    links = extract_links(text)
    campaign, score = best_campaign(fp)
    if campaign is None or score < settings.CCSP.get("CAMPAIGN_MATCH", 0.45):
        campaign = Campaign.objects.create(name=auto_name(text), example_text=text, fingerprint=fp)
        score = 1.0
    Campaign.objects.filter(pk=campaign.pk).update(message_count=F("message_count") + 1, last_seen=timezone.now())
    for identifier in numbers:
        obj, created = CampaignNumber.objects.get_or_create(campaign=campaign, identifier=identifier)
        if not created:
            CampaignNumber.objects.filter(pk=obj.pk).update(times_seen=F("times_seen") + 1)
    campaign.refresh_from_db()
    return ForwardedMessage.objects.create(
        phone=phone, text=text, campaign=campaign, similarity=round(score, 3), numbers=numbers, links=links
    )


@transaction.atomic
def merge_campaigns(target, others):
    """Fold other campaigns into `target` (staff decided they are the same scam)."""
    for other in others:
        if other.pk == target.pk:
            continue
        ForwardedMessage.objects.filter(campaign=other).update(campaign=target)
        for num in other.numbers.all():
            obj, created = CampaignNumber.objects.get_or_create(
                campaign=target, identifier=num.identifier, defaults={"times_seen": num.times_seen}
            )
            if not created:
                CampaignNumber.objects.filter(pk=obj.pk).update(times_seen=F("times_seen") + num.times_seen)
        target.message_count += other.message_count
        target.last_seen = max(target.last_seen, other.last_seen)
        target.ai_suspected = target.ai_suspected or other.ai_suspected
        other.delete()
    target.save()
    return target


def confirmed_campaign_for(identifier):
    """The confirmed scam campaign this number appeared in, if any."""
    link = (
        CampaignNumber.objects.filter(
            identifier=identifier, campaign__status=Campaign.Status.CONFIRMED, excluded=False
        )
        .select_related("campaign")
        .first()
    )
    return link.campaign if link else None
