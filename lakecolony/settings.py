import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DJANGO_DATA_DIR", BASE_DIR / "var")).resolve()

DEBUG = os.environ.get("DJANGO_DEBUG") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
    if host.strip()
]
if DEBUG:
    SECRET_KEY = SECRET_KEY or "django-insecure-lakecolony-local-development-only"
elif len(SECRET_KEY) < 50 or SECRET_KEY.startswith("django-insecure-"):
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY to a strong random value or enable local development mode.")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "community",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "community.middleware.content_security_policy",
]

ROOT_URLCONF = "lakecolony.urls"
WSGI_APPLICATION = "lakecolony.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "db.sqlite3",
        "OPTIONS": {"transaction_mode": "IMMEDIATE"},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{validator}"}
    for validator in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
# Resident discussion limits per account per hour (board members are exempt), to contain spam from a misused account.
DISCUSSION_TOPICS_PER_HOUR = 5
DISCUSSION_REPLIES_PER_HOUR = 30
# Sign-in attempt limits (community/throttle.py), for the resident sign-in page and Django admin alike.
AUTHENTICATION_BACKENDS = ["community.throttle.ThrottledModelBackend"]
LOGIN_FAILURE_LIMIT_PER_USERNAME = 10
LOGIN_FAILURE_LIMIT_PER_IP = 50
LOGIN_LOCKOUT_SECONDS = 15 * 60
# File-based so all gunicorn workers share the failure counts; DATA_DIR is the app's only writable directory.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": DATA_DIR / "cache",
        # The default of 300 entries is culled by deleting a random third, so failures from many addresses could evict
        # a username's count and reset its lockout. Entries are tiny files, so allow far more than any attack needs.
        "OPTIONS": {"MAX_ENTRIES": 100_000},
    }
}
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "resident_home"
LOGOUT_REDIRECT_URL = "home"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/New_York"
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = DATA_DIR / "static"
PRIVATE_DOCUMENT_ROOT = DATA_DIR / "private-documents"
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
# collectstatic output is public and served by Caddy (a different OS user), so it must not inherit the
# restrictive upload permissions above; otherwise Caddy answers 403 for every static asset.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        "OPTIONS": {"file_permissions_mode": 0o644, "directory_permissions_mode": 0o755},
    },
}

# Error alerts: with DEBUG off, unhandled exceptions (500s) and other ERROR logs are emailed to DJANGO_ADMINS.
# Comma-separated addresses; empty means no alert emails.
ADMINS = [
    (address.strip(), address.strip()) for address in os.environ.get("DJANGO_ADMINS", "").split(",") if address.strip()
]
SERVER_EMAIL = DEFAULT_FROM_EMAIL = os.environ.get("DJANGO_SERVER_EMAIL", "webmaster@localhost")
EMAIL_SUBJECT_PREFIX = os.environ.get("DJANGO_EMAIL_SUBJECT_PREFIX", "[Lake Colony] ")
if os.environ.get("DJANGO_EMAIL_HOST"):
    EMAIL_HOST = os.environ["DJANGO_EMAIL_HOST"]
    # "or": an empty DJANGO_EMAIL_PORT= line in the env file means the default, not a startup crash.
    EMAIL_PORT = int(os.environ.get("DJANGO_EMAIL_PORT") or "587")
    EMAIL_HOST_USER = os.environ.get("DJANGO_EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("DJANGO_EMAIL_HOST_PASSWORD", "")
    # Port 465 is implicit TLS; 587 and 2525 upgrade with STARTTLS.
    EMAIL_USE_SSL = EMAIL_PORT == 465
    EMAIL_USE_TLS = not EMAIL_USE_SSL
# Error emails are sent during the failing request, so a slow mail server must not hang it.
EMAIL_TIMEOUT = 10

# Logs go to stdout/stderr, which systemd stores in the journal (journalctl -u lakecolony). journald adds timestamps.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
        "not_health_check": {
            "()": "django.utils.log.CallbackFilter",
            "callback": "ext://community.log_filters.not_health_check",
        },
    },
    "formatters": {"plain": {"format": "{levelname} {name}: {message}", "style": "{"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
        "mail_admins": {
            "class": "django.utils.log.AdminEmailHandler",
            "level": "ERROR",
            "filters": ["require_debug_false", "not_health_check"],
        },
    },
    "root": {"handlers": ["console", "mail_admins"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        # Django's own loggers propagate to root; this replaces Django's default config, which only logs to the
        # console when DEBUG is on and so hid production tracebacks.
        "django": {"level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
        # Requests with a bad Host header are bot noise: log them, never email them.
        "django.security.DisallowedHost": {"handlers": ["console"], "propagate": False},
    },
}

if not DEBUG:
    # Behind a reverse proxy (Caddy) that terminates TLS, trust its X-Forwarded-Proto header.
    # Without this, SECURE_SSL_REDIRECT sees plain HTTP from the proxy and redirects forever.
    # Only safe when gunicorn listens on localhost, never directly on a public interface.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # HSTS: browsers that have visited once refuse plain HTTP for this long. Subdomains are not included, because
    # other lakecolonyhoa.com hosts (the old site, email) are not ours to commit to HTTPS. Set DJANGO_HSTS_SECONDS=0
    # in the env file to turn it off.
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS") or 31536000)
