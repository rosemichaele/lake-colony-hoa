from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Document, Event, HomePage, Reply, Topic
from .storage import PrivateDocumentStorage


class PublicSiteTests(TestCase):
    def test_homepage_uses_admin_content_and_calendar_excludes_drafts(self):
        """Verify the homepage and calendar display published content and exclude drafts."""
        HomePage.objects.update(heading="Updated by the HOA")
        today = timezone.localdate()
        published = Event.objects.create(title="Annual meeting", date=today, is_published=True)
        Event.objects.create(title="Draft only", date=today)

        home = self.client.get(reverse("home"))
        self.assertContains(home, "Updated by the HOA")
        self.assertContains(home, published.title)
        self.assertNotContains(home, "Draft only")

        month = self.client.get(reverse("calendar"), {"month": today.strftime("%Y-%m")})
        self.assertContains(month, published.title)
        self.assertNotContains(month, "Draft only")
        self.assertEqual(self.client.get(reverse("calendar"), {"month": "next"}).status_code, 404)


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
        """Verify unauthenticated requests redirect to login and static paths do not expose documents."""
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
        """Verify document downloads enforce publication status, permissions, and active account status."""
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
        """Verify resident login, topic creation, replying, hiding, and locking behavior."""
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
