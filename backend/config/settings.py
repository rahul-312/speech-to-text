import os
import sys
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BASE_DIR.parent
# manage.py and uvicorn run from backend/, alongside the speech_engine package.
sys.path.append(str(PROJECT_DIR))
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"
load_dotenv(PROJECT_DIR / ".env")

DEBUG = os.getenv("DEBUG", "0") == "1"
SECRET_KEY = os.getenv("SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
if not DEBUG:
    for _name in ("SECRET_KEY", "DATABASE_URL"):
        if not globals()[_name]:
            raise ImproperlyConfigured(f"{_name} must be set when DEBUG=0")

ALLOWED_HOSTS = [
    h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]
if os.getenv("RENDER_EXTERNAL_HOSTNAME"):  # set automatically by Render
    ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS]
if DEBUG:
    CSRF_TRUSTED_ORIGINS.extend(["http://localhost:5173", "http://127.0.0.1:5173"])
# Uvicorn verifies the proxy address and supplies the ASGI scheme.
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else 3600
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG

INSTALLED_APPS = [
    "daphne",  # first, so runserver handles WebSockets
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "channels",
    "transcriptions",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
DATABASES = {
    "default": dj_database_url.parse(DATABASE_URL or f"sqlite:///{BASE_DIR / 'dev.sqlite3'}")
}
if not DEBUG and DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Production requires PostgreSQL")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
if FRONTEND_DIST.exists():
    WHITENOISE_ROOT = FRONTEND_DIST

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 10,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {"TITLE": "Speech to Text API", "VERSION": "1.0.0"}

MAX_API_BODY_BYTES = 1024 * 1024

# Resource limits for preview and recognition sessions.
MAX_RECORDING_MS = 9 * 60 * 1000
ENABLE_FEATURE_PREVIEW = os.getenv("ENABLE_FEATURE_PREVIEW", "1") == "1"
ASR_CHECKPOINT = os.getenv("ASR_CHECKPOINT", "")
ASR_HINDI_CHECKPOINT = os.getenv("ASR_HINDI_CHECKPOINT", "")


def bounded_int(name, default, maximum):
    try:
        value = int(os.getenv(name, str(default)))
        if 1 <= value <= maximum:
            return value
    except ValueError:
        pass
    raise ImproperlyConfigured(f"{name} must be an integer between 1 and {maximum}")


MAX_CONCURRENT_RECORDINGS = bounded_int("MAX_CONCURRENT_RECORDINGS", 3, 1024)
MAX_PENDING_SOCKETS = bounded_int("MAX_PENDING_SOCKETS", 32, 4096)
AUDIO_QUEUE_SIZE = bounded_int("AUDIO_QUEUE_SIZE", 200, 1000)
AUDIO_IO_TIMEOUT = bounded_int("AUDIO_IO_TIMEOUT", 15, 60)
LOGIN_ATTEMPTS = bounded_int("LOGIN_ATTEMPTS", 10, 1000)
LOGIN_WINDOW_SECONDS = 60
SESSION_COOKIE_AGE = 12 * 3600
AUTHENTICATION_BACKENDS = ["transcriptions.accounts.AccountBackend"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + validator}
    for validator in (
        "UserAttributeSimilarityValidator", "MinimumLengthValidator",
        "CommonPasswordValidator", "NumericPasswordValidator",
    )
]
AUDIO_IDLE_SECONDS = 20
FLUSH_IDLE_SECONDS = 2.5
FLUSH_MAX_SECONDS = 8
