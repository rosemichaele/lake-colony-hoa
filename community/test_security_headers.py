from django.test import TestCase
from django.urls import reverse

from .middleware import CONTENT_SECURITY_POLICY


class SecurityHeaderTests(TestCase):
    def test_pages_send_a_content_security_policy(self):
        for url in (reverse("home"), reverse("login"), reverse("admin:login")):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response["Content-Security-Policy"], CONTENT_SECURITY_POLICY)

    def test_policy_allows_only_the_sites_own_scripts(self):
        self.assertIn("script-src 'self'", CONTENT_SECURITY_POLICY)
        self.assertNotIn("unsafe-eval", CONTENT_SECURITY_POLICY)
        self.assertIn("frame-ancestors 'none'", CONTENT_SECURITY_POLICY)
