from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Reply, Topic
from .templatetags.community import resident_name


class ResidentNameTests(TestCase):
    def test_prefers_the_full_name_and_hides_email_domains(self):
        users = get_user_model().objects
        self.assertEqual(resident_name(users.create_user("jo", first_name="Jo", last_name="Park")), "Jo Park")
        self.assertEqual(resident_name(users.create_user("sam.lee@example.org")), "sam.lee")
        self.assertEqual(resident_name(users.create_user("pat")), "pat")
        self.assertEqual(resident_name(None), "Former resident")

    def test_discussions_do_not_show_email_usernames(self):
        author = get_user_model().objects.create_user("sam.lee@example.org", password="test-resident-password")
        topic = Topic.objects.create(title="Pool hours", body="When does it open?", author=author)
        Reply.objects.create(topic=topic, body="Memorial Day.", author=None)
        self.client.force_login(author)
        for url in (reverse("topics"), reverse("topic_detail", args=[topic.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, "sam.lee")
                self.assertNotContains(response, "@example.org")
        self.assertContains(self.client.get(reverse("topic_detail", args=[topic.pk])), "Former resident")
