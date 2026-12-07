"""
Django settings for the GTM Fault Tracker.

All secrets and environment-specific values come from the .env file
(see .env.example). Never commit .env.
"""

import sys
from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # Third party
    "rest_framework",
    "rest_framework_simplejwt",
    "django_q",
    # Local
    "accounts",
    "faults",
    "web",
]

LOGIN_URL = "web:login"
LOGIN_REDIRECT_URL = "web:start"
LOGOUT_REDIRECT_URL = "web:login"

# Shows a "demo, not yet an official GTM service" banner on every page until GTM adopts the app.
DEMO_BANNER = env.bool("DEMO_BANNER", default=True)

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
                "web.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# Database: PostgreSQL via DATABASE_URL (docker-compose.yml).
# Falls back to SQLite only if DATABASE_URL is not set.
DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
}

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if len(sys.argv) > 1 and sys.argv[1] == "test":
    # The real hasher is deliberately slow; tests create many users, so use a fast one there only.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


# Internationalization

LANGUAGE_CODE = "en-za"
TIME_ZONE = "Africa/Johannesburg"
USE_I18N = True
USE_TZ = True


# Static and media files

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Django REST Framework + JWT

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "EXCEPTION_HANDLER": "faults.exceptions.api_exception_handler",
    # Public endpoints are rate-limited per IP address (staff endpoints are not throttled).
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "public_report": env("THROTTLE_PUBLIC_REPORT", default="10/hour"),
        "public_read": env("THROTTLE_PUBLIC_READ", default="120/hour"),
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
}


# Email (console in development; SMTP settings come in Phase 5)

_email_backend = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
MAILERS = {"default": {"BACKEND": _email_backend}}
if _email_backend.endswith("smtp.EmailBackend"):
    # Any SMTP service works (for example Brevo or SendGrid); details live in .env.
    MAILERS["default"]["OPTIONS"] = {
        "host": env("EMAIL_HOST", default="localhost"),
        "port": env.int("EMAIL_PORT", default=587),
        "username": env("EMAIL_HOST_USER", default=""),
        "password": env("EMAIL_HOST_PASSWORD", default=""),
        "use_tls": env.bool("EMAIL_USE_TLS", default=True),
        "timeout": 20,
    }
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="GTM Fault Tracker <noreply@example.com>")


# Notifications

# Public address of the site, used in links inside messages.
SITE_URL = env("SITE_URL", default="http://127.0.0.1:8000").rstrip("/")
# SMS provider. Empty = SMS off, so residents get email instead (when they gave an address).
# "faults.sms.ConsoleSMSBackend" prints messages to the worker console, for demos.
SMS_BACKEND = env("SMS_BACKEND", default="")
# Extra addresses for the weekly summary, besides supervisors and department managers.
SUMMARY_EMAILS = env.list("SUMMARY_EMAILS", default=[])


# Background jobs (django-q2). The queue is kept in the database, so no extra service is
# needed; with Redis running, set TASKS_BROKER=redis. Start the worker with:
#   python manage.py qcluster
Q_CLUSTER = {
    "name": "gtm",
    "workers": 2,
    "timeout": 120,  # seconds one job may run
    "retry": 180,  # must be longer than timeout
    "max_attempts": 3,
    "catch_up": False,  # after downtime, run a missed schedule once, not once per missed slot
    "ack_failures": True,
    "label": "Background jobs",
    # TASKS_SYNC=True runs jobs straight away inside the request (no worker needed; slower pages).
    "sync": env.bool("TASKS_SYNC", default=False),
}
if env("TASKS_BROKER", default="orm") == "redis":
    Q_CLUSTER["redis"] = env("REDIS_URL", default="redis://localhost:6379/0")
else:
    Q_CLUSTER["orm"] = "default"
