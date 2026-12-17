"""Limits on failed sign-in attempts, shared by the resident sign-in page and Django admin.

Failures are counted per username and per client IP address in the default cache. Once either count reaches its
limit, sign-in for that username or from that address is refused until no failure has been recorded for
LOGIN_LOCKOUT_SECONDS. A correct password does not get through while locked out.
"""

import hashlib
import logging

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.forms import AuthenticationForm
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError

logger = logging.getLogger(__name__)


def client_ip(request):
    """Return the visitor's IP address.

    gunicorn only listens on localhost behind Caddy, which sets X-Forwarded-For to the real client address (it
    discards the header from untrusted clients), so the last entry is the visitor. Without the header (local
    development), fall back to the socket address.
    """
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "")


def _username_key(username):
    """Return the cache key counting failures for a username, case-insensitively."""
    digest = hashlib.sha256((username or "").strip().lower().encode()).hexdigest()
    return f"login-failures:user:{digest}"


def _ip_key(request):
    """Return the cache key counting failures from the request's client IP address."""
    return f"login-failures:ip:{client_ip(request)}"


def _counters(request, username):
    """Return (cache key, limit) pairs that apply to a sign-in attempt."""
    return (
        (_username_key(username), settings.LOGIN_FAILURE_LIMIT_PER_USERNAME),
        (_ip_key(request), settings.LOGIN_FAILURE_LIMIT_PER_IP),
    )


def is_locked_out(request, username):
    """Return True if sign-in for this username or from this client is currently refused."""
    return any(cache.get(key, 0) >= limit for key, limit in _counters(request, username))


def record_failure(request, username):
    """Count a failed sign-in against the username and the client IP address."""
    for key, limit in _counters(request, username):
        count = cache.get(key, 0) + 1
        # Each failure restarts the window, so a continuing attack stays locked out.
        cache.set(key, count, settings.LOGIN_LOCKOUT_SECONDS)
        if count == limit:
            logger.warning("Sign-in locked out after %d failed attempts (%s)", count, key.split(":")[1])


def clear_failures(username):
    """Forget failures for a username after a successful sign-in; the IP address count is kept."""
    cache.delete(_username_key(username))


def lockout_message():
    """Return the error shown to someone who is locked out."""
    minutes = max(1, settings.LOGIN_LOCKOUT_SECONDS // 60)
    return (
        f"Too many failed sign-in attempts. Please wait {minutes} minutes and try again, "
        "or contact the HOA to reset your password."
    )


class ThrottledModelBackend(ModelBackend):
    """ModelBackend that refuses locked-out sign-ins and counts failures.

    Covers every caller of authenticate() that passes the request, including Django admin.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        """Authenticate as ModelBackend does, unless the username or client is locked out."""
        if request is None:
            return super().authenticate(request, username=username, password=password, **kwargs)
        if username is None:
            username = kwargs.get(self._username_field())
        if is_locked_out(request, username):
            # authenticate() stops trying other backends and reports a failed sign-in.
            raise PermissionDenied
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None:
            record_failure(request, username)
        else:
            clear_failures(username)
        return user

    @staticmethod
    def _username_field():
        """Return the name of the user model's username field."""
        from django.contrib.auth import get_user_model

        return get_user_model().USERNAME_FIELD


class ThrottledAuthenticationMixin:
    """Form mixin that explains a lockout instead of reporting a wrong password."""

    def clean(self):
        """Reject the form with the lockout message before checking the password."""
        if self.request is not None and is_locked_out(self.request, self.cleaned_data.get("username")):
            raise ValidationError(lockout_message(), code="locked_out")
        return super().clean()


class LoginForm(ThrottledAuthenticationMixin, AuthenticationForm):
    """Resident sign-in form with failed-attempt limits."""
