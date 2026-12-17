import os
import stat
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.storage import StaticFilesStorage
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Document, Event, HomePage, Reply, Topic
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
