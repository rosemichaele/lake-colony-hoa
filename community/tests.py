import io
import logging
import os
import stat
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission
from django.contrib.staticfiles.storage import StaticFilesStorage
from django.core import mail
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import path, reverse
from django.utils import timezone

from . import views
from .forms import ResidentSignupForm
from .models import MAX_ACCOUNTS_PER_PROPERTY, Document, Event, HomePage, Property, Reply, Resident, Topic
from .storage import PrivateDocumentStorage


class PublicSiteTests(TestCase):
    def test_homepage_uses_admin_content_and_calendar_excludes_drafts(self):
        HomePage.objects.update(heading="Updated by the HOA")
        today = timezone.localdate()
        published = Event.objects.create(title="Annual meeting", date=today, is_published=True)
        Event.objects.create(title="Draft only", date=today)

        home = self.client.get(reverse("home"))
        self.assertContains(home, "Updated by the HOA")
        self.assertContains(home, published.title)
        self.assertNotContains(home, "Draft only")
        self.assertContains(home, "data-carousel")
        self.assertContains(home, "community/carousel/entrance-sign.png")
        self.assertContains(home, "community/carousel/pool-gazebo.jpg")
        self.assertContains(home, "https://www.facebook.com/lakecolonyhoa")
        self.assertContains(home, "Email the Board of Directors")
        self.assertContains(home, "mailto:lakecolonyhoa@gmail.com")
        self.assertNotContains(home, "Community Facebook group")

        month = self.client.get(reverse("calendar"), {"month": today.strftime("%Y-%m")})
        self.assertContains(month, published.title)
        self.assertNotContains(month, "Draft only")
        self.assertEqual(self.client.get(reverse("calendar"), {"month": "next"}).status_code, 404)

    def test_photos_page_and_legacy_redirect(self):
        """Verify the public photos gallery renders and the legacy photos.html URL redirects."""
        self.assertRedirects(self.client.get("/photos.html"), reverse("photos"), status_code=301)
        response = self.client.get(reverse("photos"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fall color is glorious in our neighborhood.")
        self.assertContains(response, "Snow in December 2017")
        self.assertContains(response, "community/photos/fall-color.jpg")
        self.assertContains(response, "community/carousel/entrance-sign.png")
        self.assertContains(response, "data-lightbox-trigger")
        self.assertContains(response, "data-lightbox")
        self.assertContains(response, 'aria-label="Close slideshow"')
        self.assertNotContains(response, "×")

    def test_homepage_carousel_is_pausable_and_keyboard_reachable(self):
        """Verify the auto-advancing carousel exposes a pause control, slide announcer, and focusable region."""
        response = self.client.get(reverse("home"))
        self.assertContains(response, "data-carousel-toggle")
        self.assertContains(response, 'aria-label="Pause slideshow"')
        self.assertContains(response, 'data-carousel-status aria-live="polite" aria-atomic="true"')
        self.assertContains(response, 'aria-label="Lake Colony neighborhood photos" tabindex="0"')
        self.assertContains(response, '<svg class="icon" aria-hidden="true" focusable="false"', count=4)


def _raise_error(request):
    """Raise an unhandled exception, standing in for a bug in a view."""
    raise RuntimeError("simulated failure")


# URLconf for ObservabilityTests, which point ROOT_URLCONF at this module.
urlpatterns = [path("boom/", _raise_error), path("healthz/", views.healthz, name="healthz")]


class HealthCheckTests(TestCase):
    def test_reports_ok_when_database_is_reachable(self):
        """Verify the health check answers 200 "ok", is never cached, and accepts only safe methods."""
        response = self.client.get(reverse("healthz"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok\n")
        self.assertIn("no-cache", response["Cache-Control"])
        self.assertEqual(self.client.post(reverse("healthz")).status_code, 405)

    def test_reports_unavailable_when_database_query_fails(self):
        """Verify a database error turns the health check into a 503 so monitors alert."""
        with (
            patch("community.views.connection.cursor", side_effect=DatabaseError("disk I/O error")),
            self.assertLogs("community.views", "WARNING"),
        ):
            response = self.client.get(reverse("healthz"))
        self.assertEqual(response.status_code, 503)


@override_settings(ADMINS=[("Admin", "admin@example.org")], ROOT_URLCONF="community.tests")
class ObservabilityTests(TestCase):
    def setUp(self):
        """Capture the console log handler's output so tests can inspect it without printing it."""
        self.console = io.StringIO()
        handler = next(h for h in logging.getLogger().handlers if h.name == "console")
        patcher = patch.object(handler, "stream", self.console)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unhandled_error_is_logged_and_emailed_to_admins(self):
        """Verify a 500 writes its traceback to the console log and emails the admins."""
        client = self.client_class(raise_request_exception=False)
        self.assertEqual(client.get("/boom/").status_code, 500)
        self.assertIn("RuntimeError: simulated failure", self.console.getvalue())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["admin@example.org"])
        self.assertIn("/boom/", mail.outbox[0].subject)

    def test_failed_health_check_is_logged_but_not_emailed(self):
        """Verify a 503 from /healthz/ reaches the log without emailing admins on every uptime poll."""
        with patch("community.views.connection.cursor", side_effect=DatabaseError("disk I/O error")):
            self.assertEqual(self.client.get("/healthz/").status_code, 503)
        self.assertIn("Service Unavailable: /healthz/", self.console.getvalue())
        self.assertEqual(mail.outbox, [])

    def test_bad_host_header_is_logged_but_not_emailed(self):
        """Verify bot requests with an unknown Host header are logged without alerting anyone."""
        self.assertEqual(self.client.get("/boom/", HTTP_HOST="attacker.example").status_code, 400)
        self.assertIn("DisallowedHost", self.console.getvalue())
        self.assertEqual(mail.outbox, [])


class StaticFilePermissionTests(TestCase):
    def test_collected_static_files_are_readable_by_the_web_server(self):
        """Verify collectstatic output is world-readable while uploads stay private."""
        with TemporaryDirectory() as root:
            storage = StaticFilesStorage(**settings.STORAGES["staticfiles"]["OPTIONS"], location=root)
            storage.save("nested/site.css", ContentFile(b"body {}"))
            self.assertEqual(stat.S_IMODE(os.stat(storage.path("nested/site.css")).st_mode), 0o644)
            self.assertEqual(stat.S_IMODE(os.stat(storage.path("nested")).st_mode), 0o755)
        self.assertEqual(settings.FILE_UPLOAD_PERMISSIONS, 0o600)
        self.assertEqual(settings.FILE_UPLOAD_DIRECTORY_PERMISSIONS, 0o700)


class ResidentPortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create shared resident, admin, and topic fixtures for portal tests."""
        cls.resident = get_user_model().objects.create_user("resident", password="test-resident-password")
        cls.admin = get_user_model().objects.create_superuser("board", password="test-admin-password")
        cls.topic = Topic.objects.create(title="Neighbors", body="A resident discussion.", author=cls.resident)

    def setUp(self):
        """Isolate private document storage in a temporary directory for each test."""
        field = Document._meta.get_field("file")
        temporary_root = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(PRIVATE_DOCUMENT_ROOT=temporary_root))
        self.enterContext(patch.object(field, "storage", PrivateDocumentStorage()))

    def create_document(self, title, published):
        """Create a test Document instance with an uploaded PDF payload."""
        return Document.objects.create(
            title=title,
            file=SimpleUploadedFile("minutes.pdf", b"test document", content_type="application/pdf"),
            is_published=published,
        )

    def test_private_pages_redirect_and_public_static_cannot_serve_documents(self):
        document = self.create_document("Minutes", True)
        for name, args in (
            ("resident_home", []),
            ("documents", []),
            ("download_document", [document.pk]),
            ("topics", []),
            ("new_topic", []),
            ("topic_detail", [self.topic.pk]),
        ):
            with self.subTest(view=name):
                url = reverse(name, args=args)
                self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        self.assertEqual(self.client.get("/static/" + document.file.name).status_code, 404)

    def test_admin_manageable_files_require_current_access(self):
        public = self.create_document("Minutes", True)
        draft = self.create_document("Draft minutes", False)
        self.client.force_login(self.resident)

        documents = self.client.get(reverse("documents"))
        self.assertContains(documents, public.title)
        self.assertNotContains(documents, draft.title)

        published_url = reverse("download_document", args=[public.pk])
        response = self.client.get(published_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"test document")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(reverse("download_document", args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(draft.file.url).status_code, 403)

        self.client.force_login(self.admin)
        response = self.client.get(draft.file.url)
        self.assertEqual(response.status_code, 200)
        response.close()

        self.client.force_login(self.resident)
        self.resident.is_active = False
        self.resident.save(update_fields=["is_active"])
        self.assertRedirects(self.client.get(published_url), f"{reverse('login')}?next={published_url}")

    def test_resident_can_sign_in_start_topic_and_reply_until_locked(self):
        self.assertRedirects(
            self.client.post(reverse("login"), {"username": "resident", "password": "test-resident-password"}),
            reverse("resident_home"),
        )
        self.assertContains(self.client.get(reverse("password_change")), "Change password")
        response = self.client.post(reverse("new_topic"), {"title": "Pool", "body": "<b>Anyone going?</b>"})
        topic = Topic.objects.get(title="Pool", author=self.resident)
        url = reverse("topic_detail", args=[topic.pk])
        self.assertRedirects(response, url)
        self.assertContains(self.client.get(url), "&lt;b&gt;Anyone going?&lt;/b&gt;")

        response = self.client.post(url, {"body": "Yes!"})
        reply = Reply.objects.get(topic=topic, author=self.resident)
        self.assertRedirects(response, f"{url}?page=1#reply-{reply.pk}")

        reply.is_hidden = True
        reply.save(update_fields=["is_hidden"])
        self.assertNotContains(self.client.get(url), "Yes!")
        self.assertContains(self.client.get(reverse("topics")), "0 replies")

        topic.is_locked = True
        topic.save(update_fields=["is_locked"])
        self.assertContains(self.client.get(url), "closed to new replies")
        self.assertRedirects(self.client.post(url, {"body": "Can I still reply?"}), url)
        self.assertEqual(topic.replies.count(), 1)

        topic.is_hidden = True
        topic.save(update_fields=["is_hidden"])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get(reverse("topics")), "Pool")


class OnlyConfiguredBackend(ModelBackend):
    """Stand-in for a project-specific authentication backend in tests."""


class HouseholdSignupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create an active and an inactive property for signup tests."""
        cls.home = Property.objects.create(house_number="12", street="Lake Colony Drive", signup_code="ABCD2345")
        cls.inactive = Property.objects.create(
            house_number="14", street="Lake Colony Drive", signup_code="WXYZ6789", is_active=False
        )

    def signup_data(self, **overrides):
        """Return valid signup form data, with optional overrides."""
        data = {
            "house_number": " 12 ",
            "street": "Lake Colony Drive",
            "signup_code": "abcd-2345",
            "role": "owner",
            "first_name": "Pat",
            "last_name": "Neighbor",
            "email": "Pat.Neighbor@Example.COM",
            "username": "pat",
            "password1": "a-long-test-password-1",
            "password2": "a-long-test-password-1",
        }
        data.update(overrides)
        return data

    def test_matching_address_and_code_creates_linked_resident_and_signs_in(self):
        response = self.client.post(reverse("signup"), self.signup_data())
        self.assertRedirects(response, reverse("resident_home"))
        resident = Resident.objects.get(user__username="pat")
        self.assertEqual(resident.property, self.home)
        self.assertEqual(resident.role, Resident.Role.OWNER)
        self.assertEqual(resident.user.email, "Pat.Neighbor@example.com")
        self.assertContains(self.client.get(reverse("resident_home")), "12 Lake Colony Drive")

    @override_settings(AUTHENTICATION_BACKENDS=["community.tests.OnlyConfiguredBackend"])
    def test_new_resident_stays_signed_in_with_the_configured_backend(self):
        self.assertRedirects(self.client.post(reverse("signup"), self.signup_data()), reverse("resident_home"))
        self.assertEqual(self.client.session["_auth_user_backend"], "community.tests.OnlyConfiguredBackend")
        self.assertContains(self.client.get(reverse("resident_home")), "Signed in as pat")

    def test_wrong_code_unknown_or_inactive_address_give_the_same_error(self):
        for overrides in (
            {"signup_code": "ABCD2346"},
            {"house_number": "99"},
            {"house_number": "14", "signup_code": "WXYZ6789"},
        ):
            with self.subTest(**overrides):
                response = self.client.post(reverse("signup"), self.signup_data(**overrides))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "match our records")
        self.assertFalse(get_user_model().objects.filter(username="pat").exists())

    def test_email_is_required_valid_and_unused(self):
        for overrides, message in (
            ({"email": ""}, "This field is required."),
            ({"email": "not-an-email"}, "Enter a valid email address."),
        ):
            with self.subTest(**overrides):
                self.assertContains(self.client.post(reverse("signup"), self.signup_data(**overrides)), message)

        get_user_model().objects.create_user("existing", email="pat.neighbor@EXAMPLE.com")
        response = self.client.post(reverse("signup"), self.signup_data())
        self.assertContains(response, "An account already uses this email address.")
        # With the wrong code, the form says nothing about the email, so it cannot be used to look up accounts.
        response = self.client.post(reverse("signup"), self.signup_data(signup_code="ABCD2346"))
        self.assertContains(response, "match our records")
        self.assertNotContains(response, "already uses this email")
        self.assertFalse(get_user_model().objects.filter(username="pat").exists())

    def test_street_choices_only_list_active_properties(self):
        Property.objects.create(house_number="1", street="Retired Road", is_active=False)
        response = self.client.get(reverse("signup"))
        self.assertContains(response, "Lake Colony Drive")
        self.assertNotContains(response, "Retired Road")
        self.assertContains(self.client.get(reverse("login")), reverse("signup"))

    def test_property_account_limit(self):
        for index in range(MAX_ACCOUNTS_PER_PROPERTY):
            user = get_user_model().objects.create_user(f"member{index}")
            Resident.objects.create(user=user, property=self.home)
        response = self.client.post(reverse("signup"), self.signup_data())
        self.assertContains(response, "maximum number of accounts")

    def test_moved_out_and_deactivated_accounts_do_not_count_toward_the_limit(self):
        for index in range(MAX_ACCOUNTS_PER_PROPERTY):
            user = get_user_model().objects.create_user(f"former{index}", is_active=index % 2 == 0)
            Resident.objects.create(user=user, property=self.home, moved_out_at=timezone.now() if index % 2 else None)
        Resident.objects.filter(user__is_active=True).update(moved_out_at=timezone.now())
        self.assertRedirects(self.client.post(reverse("signup"), self.signup_data()), reverse("resident_home"))

    def test_save_rechecks_property_that_filled_or_closed_after_validation(self):
        for change in ("fill", "deactivate", "new-code", "email-taken"):
            with self.subTest(change=change):
                Resident.objects.filter(property=self.home).delete()
                Property.objects.filter(pk=self.home.pk).update(is_active=True, signup_code="ABCD2345")
                form = ResidentSignupForm(self.signup_data(username=f"late-{change}"))
                self.assertTrue(form.is_valid())
                if change == "fill":
                    for index in range(MAX_ACCOUNTS_PER_PROPERTY):
                        user = get_user_model().objects.create_user(f"racer{index}")
                        Resident.objects.create(user=user, property=self.home)
                elif change == "deactivate":
                    Property.objects.filter(pk=self.home.pk).update(is_active=False)
                elif change == "new-code":
                    Property.objects.filter(pk=self.home.pk).update(signup_code="NEWC0DE2")
                else:
                    get_user_model().objects.create_user("quick", email="pat.neighbor@example.com")
                self.assertIsNone(form.save())
                self.assertTrue(form.errors["email" if change == "email-taken" else "__all__"])
                self.assertFalse(get_user_model().objects.filter(username=f"late-{change}").exists())

    def test_signed_in_users_are_redirected(self):
        self.client.force_login(get_user_model().objects.create_user("existing"))
        self.assertRedirects(self.client.get(reverse("signup")), reverse("resident_home"))

    def test_generated_codes_are_normalized_and_formatted(self):
        prop = Property.objects.create(house_number=" 3b ", street="  Shore   Lane ")
        self.assertEqual((prop.house_number, prop.street), ("3B", "Shore Lane"))
        self.assertRegex(prop.signup_code, r"^[A-Z2-9]{8}$")
        self.assertEqual(prop.formatted_signup_code, f"{prop.signup_code[:4]}-{prop.signup_code[4:]}")


class PropertyAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create an admin user and a property for admin tests."""
        cls.admin = get_user_model().objects.create_superuser("board", password="test-admin-password")
        cls.home = Property.objects.create(house_number="12", street="Lake Colony Drive", signup_code="ABCD2345")

    def setUp(self):
        """Sign in as the admin user."""
        self.client.force_login(self.admin)

    def run_action(self, action):
        """Post a Property admin action for the test property and return the response."""
        return self.client.post(
            reverse("admin:community_property_changelist"),
            {"action": action, "_selected_action": [self.home.pk]},
        )

    def test_print_letters_and_regenerate_codes(self):
        response = self.run_action("print_signup_letters")
        self.assertContains(response, "12 Lake Colony Drive")
        self.assertContains(response, "ABCD-2345")
        self.assertContains(response, "http://testserver/signup/")
        self.assertContains(response, '<button type="button" data-print>Print</button>')
        self.assertContains(response, "community/print.js")
        self.assertNotContains(response, "onclick")

        self.run_action("regenerate_signup_codes")
        self.home.refresh_from_db()
        self.assertNotEqual(self.home.signup_code, "ABCD2345")

    def test_move_out_confirms_then_retires_residents_and_issues_new_code(self):
        leaving = get_user_model().objects.create_user("leaving", first_name="Lee", last_name="Ving")
        Resident.objects.create(user=leaving, property=self.home)
        disabled = get_user_model().objects.create_user("disabled", is_active=False)
        Resident.objects.create(user=disabled, property=self.home)
        Resident.objects.create(user=self.admin, property=self.home)

        response = self.run_action("move_out")
        self.assertContains(response, "Residents who will be moved out")
        self.assertContains(response, "Lee Ving (leaving)")
        self.assertContains(response, "staff account")
        self.assertContains(response, "account already inactive")
        leaving.refresh_from_db()
        self.assertTrue(leaving.is_active)
        self.assertEqual(Resident.objects.current().filter(property=self.home).count(), 2)

        response = self.client.post(
            reverse("admin:community_property_changelist"),
            {"action": "move_out", "_selected_action": [self.home.pk], "confirm": "yes"},
        )
        self.assertContains(response, "Moved out 1 household: deactivated 1 account and issued new codes.")
        self.assertContains(response, "left active: board")
        leaving.refresh_from_db()
        self.admin.refresh_from_db()
        self.home.refresh_from_db()
        self.assertFalse(leaving.is_active)
        self.assertTrue(self.admin.is_active)
        self.assertFalse(Resident.objects.filter(property=self.home, moved_out_at__isnull=True).exists())
        self.assertNotEqual(self.home.signup_code, "ABCD2345")
        self.assertContains(response, self.home.formatted_signup_code)

    def test_regenerating_codes_requires_change_permission(self):
        viewer = get_user_model().objects.create_user("viewer", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_property"))
        self.client.force_login(viewer)
        self.run_action("regenerate_signup_codes")
        self.run_action("move_out")
        self.home.refresh_from_db()
        self.assertEqual(self.home.signup_code, "ABCD2345")

    def test_admin_rejects_an_address_that_differs_only_in_spacing(self):
        response = self.client.post(
            reverse("admin:community_property_add"),
            {
                "house_number": " 12 ",
                "street": "lake   colony  drive",
                "is_active": "on",
                "residents-TOTAL_FORMS": "0",
                "residents-INITIAL_FORMS": "0",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A property with this address already exists.")
        self.assertEqual(Property.objects.count(), 1)

    def test_regenerate_reports_properties_it_could_not_update(self):
        Property.objects.create(house_number="14", street="Lake Colony Drive", signup_code="TAKEN234")
        with patch("community.admin.generate_signup_code", return_value="TAKEN234"):
            response = self.client.post(
                reverse("admin:community_property_changelist"),
                {"action": "regenerate_signup_codes", "_selected_action": [self.home.pk]},
                follow=True,
            )
        self.assertContains(response, "Could not generate new codes for: 12 Lake Colony Drive")
        self.assertNotContains(response, "Generated new signup codes")
        self.home.refresh_from_db()
        self.assertEqual(self.home.signup_code, "ABCD2345")

    def test_properties_without_parcel_ids_can_be_added_in_admin(self):
        for number in ("20", "22"):
            response = self.client.post(
                reverse("admin:community_property_add"),
                {
                    "house_number": number,
                    "street": "Colony Cir",
                    "lot": "",
                    "parcel_id": "  ",
                    "is_active": "on",
                    "notes": "",
                    "residents-TOTAL_FORMS": "0",
                    "residents-INITIAL_FORMS": "0",
                },
            )
            self.assertEqual(response.status_code, 302, response.content[:2000])
        self.assertEqual(Property.objects.filter(street="Colony Cir", parcel_id__isnull=True).count(), 2)

    def test_guide_is_rendered_from_the_docs_and_linked_from_admin_pages(self):
        guide_url = reverse("admin:community_property_guide")
        response = self.client.get(guide_url)
        self.assertContains(response, '<h3 id="a-home-is-sold-or-has-new-tenants">')
        self.assertContains(response, "<table>")
        for url in (
            reverse("admin:community_property_changelist"),
            reverse("admin:community_property_change", args=[self.home.pk]),
            reverse("admin:auth_user_changelist"),
        ):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), f'href="{guide_url}"')
        self.client.logout()
        self.assertRedirects(self.client.get(guide_url), f"{reverse('admin:login')}?next={guide_url}")

    def test_admin_pages_render(self):
        Resident.objects.create(user=self.admin, property=self.home)
        for url in (
            reverse("admin:community_property_changelist"),
            reverse("admin:community_property_change", args=[self.home.pk]),
            reverse("admin:auth_user_changelist"),
            reverse("admin:auth_user_change", args=[self.admin.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


class ImportPropertiesCommandTests(TestCase):
    def test_imports_new_addresses_and_fills_missing_parcel_ids(self):
        Property.objects.create(house_number="12", street="Lake Colony Drive")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "homes.csv"
            path.write_text(
                "house_number,street,lot,parcel_id,notes\n"
                "12,lake colony drive,,16-0001-0-001-0,\n"
                "14 ,Lake Colony Drive,7,16-0001-0-002-0,Vacant lot\n"
            )
            output = StringIO()
            call_command("import_properties", str(path), stdout=output)
        self.assertIn("Created 1 properties; filled in 1 parcel IDs; 0 already on file; 0 conflicts", output.getvalue())
        self.assertEqual(Property.objects.get(house_number="12").parcel_id, "16-0001-0-001-0")
        self.assertEqual(Property.objects.get(house_number="14").lot, "7")
        self.assertEqual(Property.objects.get(house_number="14").notes, "Vacant lot")
