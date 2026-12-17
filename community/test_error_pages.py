import io
import logging
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import path

from lakecolony.urls import urlpatterns as site_urlpatterns


def boom(request):
    """Raise an unhandled error so the 500 page renders."""
    raise RuntimeError("simulated failure")


urlpatterns = [*site_urlpatterns, path("boom/", boom)]


@override_settings(DEBUG=False, ROOT_URLCONF="community.test_error_pages")
class ErrorPageTests(TestCase):
    def test_missing_page_uses_the_site_layout(self):
        response = self.client.get("/no-such-page/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Page not found", status_code=404)
        self.assertContains(response, "Lake Colony", status_code=404)

    def test_forbidden_page_explains_admin_only_access(self):
        resident = get_user_model().objects.create_user("resident", password="test-resident-password")
        self.client.force_login(resident)
        response = self.client.get("/staff-document/missing.pdf/")
        self.assertContains(response, "only available to HOA administrators", status_code=403)

    def test_server_error_page_is_friendly(self):
        console = next(h for h in logging.getLogger().handlers if h.name == "console")
        with patch.object(console, "stream", io.StringIO()):
            response = self.client_class(raise_request_exception=False).get("/boom/")
        self.assertContains(response, "Something went wrong", status_code=500)
        self.assertNotContains(response, "simulated failure", status_code=500)
