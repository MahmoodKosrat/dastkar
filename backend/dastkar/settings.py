import os
from datetime import timedelta
from pathlib import Path

from corsheaders.defaults import default_headers
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Required values use os.environ[...] so a missing one fails at startup.
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "accounts",
    "catalog",
    "artisans",
    "marketplace",
    "orders",
    "customorders",
    "messaging",
    "notifications",
    "deliveries",
    "reviews",
    "moderation",
    "dastkar",
]

MIDDLEWARE = [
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
        "USER": os.environ["POSTGRES_USER"],
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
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

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "accounts.authentication.VersionedJWTAuthentication"
    ],
    # Private by default; public views opt out explicitly.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "dastkar.errors.exception_handler",
    # Only views with a throttle_scope are limited.
    # shortcut: counters are per process (local memory cache); configure a shared
    # cache such as Redis before running several server processes.
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "register": "10/hour",  # per client address
        "login": "10/min",  # per client address
        "login_account": "20/hour",  # per email
        "token": "30/min",  # refresh and logout, per client address
        "custom_images": "60/hour",  # reference-picture uploads, per account
        "messages_send": "30/min",  # every message, also a conversation's first; per account
        "messages_create": "10/hour",  # new conversations; per account
        "messages_read": "120/min",  # reads, polling, acknowledgements, close, reopen, recovery; per account
        "driver_directory": "30/hour",  # searching for a Driver; per account
        "driver_offers": "20/hour",  # offering a delivery; per account
        "notifications": "120/min",  # the notification centre: lists, counts and marking read; per account
        "reviews_write": "60/hour",  # writing, editing, withdrawing and republishing a review; per account
        "reviews_read": "120/min",  # a Customer's own review lists; per account
        "reports_write": "30/hour",  # filing and withdrawing reports, refused attempts included; per account (the quota of 10 a day is transactional)
        "reports_read": "120/min",  # My reports; per account
    },
    # 0 ignores X-Forwarded-For, which clients can forge. Behind reverse proxies,
    # set this to how many there are.
    "NUM_PROXIES": int(os.getenv("DJANGO_NUM_PROXIES", "0")),
}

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
CORS_ALLOW_HEADERS = [*default_headers, "idempotency-key"]  # sent by checkout

# Flutter web runs on a random localhost port during development.
# Native Android/iOS apps are not subject to CORS.
if DEBUG:
    CORS_ALLOWED_ORIGIN_REGEXES = [r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"]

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
IMAGE_MAX_SIDE = int(os.getenv("IMAGE_MAX_SIDE", "4096"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
