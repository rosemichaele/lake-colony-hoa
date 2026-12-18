from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from .throttle import client_ip, is_locked_out, record_failure

LOCAL_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


@override_settings(CACHES=LOCAL_CACHE, LOGIN_FAILURE_LIMIT_PER_USERNAME=3, LOGIN_FAILURE_LIMIT_PER_IP=5)
class SignInThrottleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create a resident and a board member to sign in as."""
        cls.resident = get_user_model().objects.create_user("resident", password="test-resident-password")
        cls.admin = get_user_model().objects.create_superuser("board", password="test-admin-password")

    def setUp(self):
        """Start every test with no recorded failures."""
        cache.clear()
        self.addCleanup(cache.clear)

    def sign_in(self, username, password, url_name="login"):
        """Post the sign-in form and return the response."""
        return self.client.post(reverse(url_name), {"username": username, "password": password})

    def test_username_is_locked_after_repeated_failures_even_with_the_right_password(self):
        for _ in range(3):
            self.assertContains(self.sign_in("resident", "wrong"), "Please enter a correct username")
        response = self.sign_in("Resident", "test-resident-password")
        self.assertContains(response, "Too many failed sign-in attempts")
        self.assertNotIn("_auth_user_id", self.client.session)

        cache.clear()
        self.assertRedirects(self.sign_in("resident", "test-resident-password"), reverse("resident_home"))

    def test_successful_sign_in_resets_the_username_count(self):
        for _ in range(2):
            self.sign_in("resident", "wrong")
        self.assertRedirects(self.sign_in("resident", "test-resident-password"), reverse("resident_home"))
        self.client.logout()
        for _ in range(2):
            self.sign_in("resident", "wrong")
        self.assertRedirects(self.sign_in("resident", "test-resident-password"), reverse("resident_home"))

    def test_client_is_locked_after_failures_across_usernames(self):
        for number in range(5):
            self.sign_in(f"guess{number}", "wrong")
        self.assertContains(self.sign_in("resident", "test-resident-password"), "Too many failed sign-in attempts")
        # A different visitor is not affected.
        response = self.client.post(
            reverse("login"),
            {"username": "resident", "password": "test-resident-password"},
            HTTP_X_FORWARDED_FOR="203.0.113.9",
        )
        self.assertRedirects(response, reverse("resident_home"))

    def test_admin_sign_in_shares_the_limits(self):
        for _ in range(3):
            self.sign_in("board", "wrong", url_name="admin:login")
        response = self.sign_in("board", "test-admin-password", url_name="admin:login")
        self.assertContains(response, "Too many failed sign-in attempts")
        self.assertNotIn("_auth_user_id", self.client.session)


class ClientIpTests(TestCase):
    def test_uses_the_address_caddy_appends_to_x_forwarded_for(self):
        factory = RequestFactory()
        self.assertEqual(client_ip(factory.get("/", HTTP_X_FORWARDED_FOR="198.51.100.1, 203.0.113.9")), "203.0.113.9")
        self.assertEqual(client_ip(factory.get("/", REMOTE_ADDR="192.0.2.4")), "192.0.2.4")


class ThrottleCacheCapacityTests(TestCase):
    def test_failures_on_other_usernames_do_not_evict_a_lockout(self):
        """A distributed attack must not reset a locked username by filling the cache until it culls entries."""
        with TemporaryDirectory() as location:
            caches = {"default": {**settings.CACHES["default"], "LOCATION": location}}
            with override_settings(CACHES=caches, LOGIN_FAILURE_LIMIT_PER_USERNAME=10, LOGIN_FAILURE_LIMIT_PER_IP=50):
                cache.clear()
                self.addCleanup(cache.clear)
                factory = RequestFactory()
                for _ in range(10):
                    record_failure(factory.get("/", HTTP_X_FORWARDED_FOR="10.0.0.1"), "board")
                # Junk failures from many addresses against other usernames, enough to fill a 300-entry cache.
                for number in range(400):
                    request = factory.get("/", HTTP_X_FORWARDED_FOR=f"10.1.{number // 250}.{number % 250}")
                    record_failure(request, f"guess{number}")
                self.assertTrue(is_locked_out(factory.get("/", HTTP_X_FORWARDED_FOR="10.9.9.9"), "board"))
