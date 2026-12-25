import os
from datetime import timedelta
from pathlib import Path

from corsheaders.defaults import default_headers
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Required values use os.environ[...] so a missing one fails at startup.
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
# Without it the server is a production one: `dastkar/checks.py` says what it must then be given.
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "accounts",  # before django.contrib.auth: its `changepassword` replaces Django's
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "catalog",
    "artisans",
    "marketplace",
    "orders",
    "customorders",
    "messaging",
    "notifications",
    "push",
    "deliveries",
    "reviews",
    "moderation",
    "dastkar",
]

MIDDLEWARE = [
    "dastkar.middleware.LengthRequiredMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "dastkar.urls"
WSGI_APPLICATION = "dastkar.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["POSTGRES_DB"],
        # A server may run as a role with fewer rights than the one that owns the database (docs/database-security.md).
        "USER": os.getenv("DJANGO_DB_USER") or os.environ["POSTGRES_USER"],
        "PASSWORD": os.getenv("DJANGO_DB_PASSWORD") or os.environ["POSTGRES_PASSWORD"],
        "HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
        "OPTIONS": {"connect_timeout": 3},
    }
}

AUTH_USER_MODEL = "accounts.User"

_VALIDATORS = "django.contrib.auth.password_validation."
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": _VALIDATORS + "UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ["email", "full_name", "phone_number"]},
    },
    {"NAME": _VALIDATORS + "MinimumLengthValidator"},
    {"NAME": _VALIDATORS + "CommonPasswordValidator"},
    {"NAME": _VALIDATORS + "NumericPasswordValidator"},
]

NUM_PROXIES = int(os.getenv("DJANGO_NUM_PROXIES") or "0")
# Only these peers (addresses or networks, comma separated) are believed about a client's address.
TRUSTED_PROXIES = [n.strip() for n in os.getenv("DJANGO_TRUSTED_PROXIES", "").split(",") if n.strip()]

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["dastkar.parsers.BoundedJSONParser"],  # no body is read without a limit
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "accounts.authentication.VersionedJWTAuthentication"
    ],
    # Private by default; public views opt out explicitly.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "dastkar.errors.exception_handler",
    # Only views with a throttle_scope are limited.
    # Counters are rows in PostgreSQL, shared by every process (`dastkar/throttling.py`).
    "DEFAULT_THROTTLE_CLASSES": ["dastkar.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "register": "10/hour",  # per client address
        "login": "10/min",  # per client address
        "login_account": "20/hour",  # per email
        "password_check": "10/hour",  # tries of the current password by a signed-in account
        "forgot": "10/hour",  # "forgot password" requests, per client address
        "forgot_address_network": "3/hour",  # per email address typed (anyone's or nobody's) and client network
        "reset": "30/hour",  # tries of an emailed code, per client address
        "email_code_hour": "3/hour",  # verification codes asked for, per account
        "rename": "10/hour",  # changes of one's own name; per account
        "token": "30/min",  # refresh and logout, per client address
        "custom_images": "60/hour",  # reference-picture uploads, per account
        "picture_minute": "20/min",  # every picture upload and publish together; per account
        "picture_hour": "120/hour",  # the same, but custom-request pictures count in their own hour above; per account
        "messages_send": "30/min",  # every message, also a conversation's first; per account
        "messages_create": "10/hour",  # new conversations; per account
        "messages_read": "120/min",  # reads, polling, acknowledgements, close, reopen, recovery; per account
        "driver_directory": "30/hour",  # searching for a Driver; per account
        "driver_offers": "20/hour",  # offering a delivery; per account
        "notifications": "120/min",  # the notification centre: lists, counts and marking read; per account
        "push_device": "60/hour",  # registering a phone (every app start); per account
        "push_release": "30/hour",  # ending a registration without signing in; per client address
        "reviews_write": "60/hour",  # writing, editing, withdrawing and republishing a review; per account
        "reviews_read": "120/min",  # a Customer's own review lists; per account
        "reports_write": "30/hour",  # filing and withdrawing reports, refused attempts included; per account (the quota of 10 a day is transactional)
        "reports_read": "120/min",  # My reports; per account
    },
    # 0 ignores X-Forwarded-For, which clients can forge. Behind reverse proxies,
    # set this to how many there are, and DJANGO_TRUSTED_PROXIES to their addresses.
    "NUM_PROXIES": NUM_PROXIES,
}

# Push notifications (push/). Off unless a server turns it on; only the worker holds the Firebase credential.
PUSH_PROVIDER = os.getenv("DJANGO_PUSH_PROVIDER", "off")  # off or fcm
FCM_PROJECT_ID = os.getenv("FCM_PROJECT_ID", "")
FCM_CREDENTIALS_FILE = os.getenv("FCM_CREDENTIALS_FILE", "")
FCM_GOOGLE = "https://fcm.googleapis.com"
FCM_BASE_URL = os.getenv("FCM_BASE_URL") or FCM_GOOGLE  # another address only for a stand-in (push/stub.py)

# Tokens are signed with DJANGO_SECRET_KEY; changing it logs everyone out.
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    # Changing a password rejects access tokens issued before the change.
    "CHECK_REVOKE_TOKEN": True,
    # Tokens also carry the account's authentication version (`accounts/tokens.py`).
    "AUTH_TOKEN_CLASSES": ("accounts.tokens.AccessToken",),
}

# Browsers hide most response headers; the app reads this one after a 429.
CORS_EXPOSE_HEADERS = ["Retry-After"]
CORS_ALLOW_HEADERS = [*default_headers, "idempotency-key", "x-dastkar-platform"]  # sent by checkout and sign-in

# Flutter web runs on a random localhost port during development.
# Native Android/iOS apps are not subject to CORS.
if DEBUG:
    CORS_ALLOWED_ORIGIN_REGEXES = [r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"]

if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]  # a check from inside the server has no TLS
    SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS") or 30 * 24 * 3600)
    if NUM_PROXIES:  # the proxy ends TLS and says so
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Django's default prints errors only with DEBUG. Here they go to stderr always, for the server's journal.
# `dastkar.security` is the record of audited actions (`accounts/journal.py`).
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["stderr"], "level": "WARNING"},
    "loggers": {
        "django": {"handlers": ["stderr"], "level": "WARNING", "propagate": False},
        "django.request": {"handlers": ["stderr"], "level": "ERROR", "propagate": False},  # 5xx, with tracebacks
        "dastkar.security": {"handlers": ["stderr"], "level": "INFO", "propagate": False},
        "dastkar.mail": {"handlers": ["stderr"], "level": "INFO", "propagate": False},  # row ids and kinds only
    },
}
# The record also goes to a file a server copies off itself: after a restore it says which actions to do again.
# A server must name one (`dastkar/checks.py`); a log rotation tool may move it (the handler reopens it).
SECURITY_LOG = os.getenv("DJANGO_SECURITY_LOG", "")
if SECURITY_LOG:
    LOGGING["handlers"]["security"] = {
        "class": "logging.handlers.WatchedFileHandler", "filename": SECURITY_LOG, "formatter": "plain", "encoding": "utf-8",
    }  # fmt: skip
    LOGGING["loggers"]["dastkar.security"]["handlers"].append("security")

# Email (Phase A.4a, docs/api-auth.md): off unless "smtp". The web server needs only the switch and the key that
# hashes emailed codes; the mail server's password belongs to the mail worker alone (deploy/compose.yml).
EMAIL_DELIVERY = os.getenv("DJANGO_EMAIL_DELIVERY") or "off"
EMAIL_CODE_KEY = os.getenv("DJANGO_EMAIL_CODE_KEY", "")
EMAIL_HOST = os.getenv("DJANGO_EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("DJANGO_EMAIL_PORT") or "587")
EMAIL_HOST_USER = os.getenv("DJANGO_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("DJANGO_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = (os.getenv("DJANGO_EMAIL_TLS") or "true").lower() == "true"
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = os.getenv("DJANGO_EMAIL_FROM", "")
# Emails a day. Each kind has its own, so a flood of reset requests cannot use up what a security notice needs.
EMAIL_BUDGETS = {
    "notices": int(os.getenv("DJANGO_EMAIL_DAILY_NOTICES") or "50"),
    "resets": int(os.getenv("DJANGO_EMAIL_DAILY_RESETS") or "80"),
    "codes": int(os.getenv("DJANGO_EMAIL_DAILY_CODES") or "70"),  # verification, activation, invitations
}
# What one account may take of the reset budget, and again of the code budget, in a day. The daily request limits of
# one address follow it (accounts/throttles.py).
EMAIL_DAILY_PER_ACCOUNT = int(os.getenv("DJANGO_EMAIL_DAILY_PER_ACCOUNT") or "10")

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Baghdad"
USE_I18N = True
USE_TZ = True

# Uploaded pictures (git-ignored). In production a web server serves MEDIA_URL.
# Permanent uploads: keep this folder backed up and never clear it in tests or cleanup.
# DJANGO_MEDIA_ROOT moves it (a throwaway folder for demo servers, a disk outside
# OneDrive for a real one).
MEDIA_ROOT = Path(os.getenv("DJANGO_MEDIA_ROOT") or BASE_DIR / "media")
MEDIA_URL = "/media/"
# Applicants' pictures are private: stored outside MEDIA_ROOT and never served by URL;
# only the API sends them, to the owner and to reviewers. Back this folder up too.
PRIVATE_MEDIA_ROOT = Path(os.getenv("DJANGO_PRIVATE_MEDIA_ROOT") or BASE_DIR / "private_media")
ARTISAN_PORTFOLIO_MAX_IMAGES = int(os.getenv("ARTISAN_PORTFOLIO_MAX_IMAGES", "8"))
SHOP_PORTFOLIO_MAX_IMAGES = int(os.getenv("SHOP_PORTFOLIO_MAX_IMAGES", "12"))  # public pictures
PRODUCT_MAX_IMAGES = int(os.getenv("PRODUCT_MAX_IMAGES", "10"))  # per product, in private storage
# Limits for every uploaded picture (see dastkar/images.py).
IMAGE_MAX_BYTES = int(os.getenv("IMAGE_MAX_BYTES", 2 * 1024 * 1024))
IMAGE_MIN_SIDE = int(os.getenv("IMAGE_MIN_SIDE", "64"))
IMAGE_MAX_SIDE = int(os.getenv("IMAGE_MAX_SIDE", "2048"))  # the app scales to this before sending
# Publishing re-encodes a picture stored earlier, when uploads could be 4096 px; a re-encoded file may also be larger
# than the upload it came from.
STORED_IMAGE_MAX_BYTES = 12 * 1024 * 1024
STORED_IMAGE_MAX_SIDE = 4096

# The most a request body (not counting uploaded files) may be. Django refuses a longer declared length before
# reading it, and the API's JSON parser enforces the same figure.
DATA_UPLOAD_MAX_MEMORY_SIZE = 128 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
