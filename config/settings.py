"""
Django settings for the Community Cyber Safety Platform (CCSP).

Configuration comes from environment variables so the same code runs on a
laptop, a test server and production. See README.md for the full list.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("CCSP_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("CCSP_DEBUG", True)
ALLOWED_HOSTS = [h.strip() for h in env("CCSP_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env("CCSP_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "cases",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database: SQLite for development. For production set CCSP_DB_ENGINE=postgresql
# and the CCSP_DB_* variables.
if env("CCSP_DB_ENGINE", "sqlite") == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("CCSP_DB_NAME", "ccsp"),
            "USER": env("CCSP_DB_USER", "ccsp"),
            "PASSWORD": env("CCSP_DB_PASSWORD", ""),
            "HOST": env("CCSP_DB_HOST", "localhost"),
            "PORT": env("CCSP_DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
TIME_ZONE = "Africa/Lusaka"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Cache: used by the public website's rate limiter. File-based so the limit
# is shared by all gunicorn workers.
# ---------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": env("CCSP_CACHE_DIR", str(BASE_DIR / ".cache")),
    }
}

# ---------------------------------------------------------------------------
# Production security. Active automatically when DEBUG is off.
# ---------------------------------------------------------------------------
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(env("CCSP_HSTS_SECONDS", "31536000"))
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    X_FRAME_OPTIONS = "DENY"
    SILENCED_SYSTEM_CHECKS = [
        "security.W008",  # Nginx redirects HTTP to HTTPS (deploy/nginx-ccsp.conf)
        "security.W005",  # HSTS covers this host only; other skywavetech.co.zm hosts are separate
        "security.W021",  # not submitting to the browser HSTS preload list
    ]
SESSION_COOKIE_HTTPONLY = True

# ---------------------------------------------------------------------------
# Platform settings
# ---------------------------------------------------------------------------
CCSP = {
    # Name shown in USSD/SMS messages. Keep it short: every character counts on USSD.
    "SERVICE_NAME": env("CCSP_SERVICE_NAME", "Scam Check"),
    # The short code users dial, shown in SMS messages.
    "USSD_CODE": env("CCSP_USSD_CODE", "*000#"),
    # Default country calling code used to normalise local numbers (Zambia = 260).
    "COUNTRY_CODE": env("CCSP_COUNTRY_CODE", "260"),
    # Which inbound USSD request format to accept: "text_chain" (Africa's
    # Talking style, also used by many aggregators) or "json" (generic).
    "USSD_ADAPTER": env("CCSP_USSD_ADAPTER", "cases.gateways.TextChainUssdAdapter"),
    # Outbound SMS backend. The console backend stores messages in the
    # database and prints them; swap for a real provider in production.
    "SMS_BACKEND": env("CCSP_SMS_BACKEND", "cases.gateways.ConsoleSmsBackend"),
    # Shared secret that gateways must send (header X-CCSP-Token or ?token=).
    # Leave empty in development to accept all requests.
    "GATEWAY_TOKEN": env("CCSP_GATEWAY_TOKEN", ""),
    # Independent reporters needed before a number is listed as a confirmed
    # scam. Below this it shows as "suspicious".
    "CONFIRM_THRESHOLD": int(env("CCSP_CONFIRM_THRESHOLD", "3")),
    # If false, numbers never become "confirmed" automatically: they stay
    # "suspicious" until a staff member confirms them in the console.
    "AUTO_CONFIRM": env_bool("CCSP_AUTO_CONFIRM", True),
    # Salt used when hashing reporter phone numbers for independence checks.
    "HASH_SALT": env("CCSP_HASH_SALT", "change-this-salt"),
    # Wording similarity (0-1) needed for a forwarded SMS to join an
    # existing scam campaign, and how far back to look for campaigns.
    "CAMPAIGN_MATCH": float(env("CCSP_CAMPAIGN_MATCH", "0.45")),
    "CAMPAIGN_WINDOW_DAYS": int(env("CCSP_CAMPAIGN_WINDOW_DAYS", "90")),
    # URL path of the staff console's admin (keep it unguessable and restrict
    # it to your LAN/VPN in Nginx). Must end with "/".
    "ADMIN_PATH": env("CCSP_ADMIN_PATH", "admin/"),
    # True when running behind Nginx, so rate limits use the real visitor IP.
    "TRUST_PROXY": env_bool("CCSP_TRUST_PROXY", False),
    # Minutes of inactivity after which a USSD session is discarded.
    "USSD_SESSION_MINUTES": int(env("CCSP_USSD_SESSION_MINUTES", "5")),
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"cases": {"handlers": ["console"], "level": "INFO"}},
}

LOGIN_URL = "/" + CCSP["ADMIN_PATH"] + "login/"
