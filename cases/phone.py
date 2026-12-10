"""Phone number helpers."""
import hashlib
import re

from django.conf import settings


def normalise_phone(raw):
    """
    Turn what a user typed into an international number without '+'.

    Zambian examples (country code 260):
        0971234567    -> 260971234567
        971234567     -> 260971234567
        +260971234567 -> 260971234567
        260971234567  -> 260971234567

    Returns None if it does not look like a phone number.
    """
    if raw is None:
        return None
    digits = re.sub(r"\D", "", str(raw))
    cc = settings.CCSP["COUNTRY_CODE"]
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith(cc) and len(digits) == len(cc) + 9:
        return digits
    if digits.startswith("0") and len(digits) == 10:
        return cc + digits[1:]
    if len(digits) == 9 and not digits.startswith("0"):
        return cc + digits
    # Other international numbers (e.g. Malawi 265...) with a plausible length.
    if 11 <= len(digits) <= 15 and not digits.startswith("0"):
        return digits
    return None


def normalise_identifier(raw):
    """
    Normalise anything a user wants to check or report: a phone number if it
    looks like one, otherwise an account or till ID (digits/letters only).
    """
    phone = normalise_phone(raw)
    if phone:
        return phone
    cleaned = re.sub(r"[^0-9A-Za-z]", "", str(raw or "")).upper()
    if 4 <= len(cleaned) <= 30:
        return cleaned
    return None


def hash_phone(phone):
    salt = settings.CCSP["HASH_SALT"]
    return hashlib.sha256(f"{salt}:{phone}".encode()).hexdigest()


def display_phone(identifier):
    """Format 260971234567 as 0971234567 for local readers."""
    cc = settings.CCSP["COUNTRY_CODE"]
    if identifier and identifier.startswith(cc) and len(identifier) == len(cc) + 9:
        return "0" + identifier[len(cc):]
    return identifier
