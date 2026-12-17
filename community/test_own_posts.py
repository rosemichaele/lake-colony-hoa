from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Reply, Topic


class OwnPostTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create two residents, a topic by the first and a reply by each."""
        users = get_user_model().objects
        cls.author = users.create_user("author", password="test-author-password")
        cls.neighbor = users.create_user("neighbor", password="test-neighbor-password")
        cls.topic = Topic.objects.create(title="Pool", body="Opening day?", author=cls.author)
        cls.own_reply = Reply.objects.create(topic=cls.topic, body="Bump", author=cls.author)
        cls.other_reply = Reply.objects.create(topic=cls.topic, body="Memorial Day.", author=cls.neighbor)

    def setUp(self):
        """Sign in as the topic's author."""
        self.client.force_login(self.author)

    def test_author_can_edit_their_topic_and_reply(self):
        response = self.client.post(reverse("edit_topic", args=[self.topic.pk]), {"title": "Pool", "body": "When?"})
        self.assertRedirects(response, reverse("topic_detail", args=[self.topic.pk]))
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.body, "When?")
        self.assertIsNotNone(self.topic.edited_at)

        response = self.client.post(reverse("edit_reply", args=[self.own_reply.pk]), {"body": "Any news?"})
        topic_url = reverse("topic_detail", args=[self.topic.pk])
        self.assertRedirects(response, f"{topic_url}?page=1#reply-{self.own_reply.pk}")
        self.own_reply.refresh_from_db()
        self.assertEqual(self.own_reply.body, "Any news?")
        page = self.client.get(reverse("topic_detail", args=[self.topic.pk]))
        self.assertContains(page, "· edited", count=2)

    def test_residents_cannot_edit_or_delete_others_posts(self):
        self.client.force_login(self.neighbor)
        for name, pk in (
            ("edit_topic", self.topic.pk),
            ("delete_topic", self.topic.pk),
            ("edit_reply", self.own_reply.pk),
            ("delete_reply", self.own_reply.pk),
        ):
            with self.subTest(view=name):
                response = self.client.post(reverse(name, args=[pk]), {"body": "x", "title": "x"})
                self.assertEqual(response.status_code, 404)
        self.own_reply.refresh_from_db()
        self.assertEqual(self.own_reply.body, "Bump")
        self.assertFalse(self.own_reply.is_hidden)

    def test_deleting_a_reply_hides_it(self):
        self.assertContains(self.client.get(reverse("delete_reply", args=[self.own_reply.pk])), "Delete reply")
        response = self.client.post(reverse("delete_reply", args=[self.own_reply.pk]))
        self.assertRedirects(response, reverse("topic_detail", args=[self.topic.pk]))
        self.own_reply.refresh_from_db()
        self.assertTrue(self.own_reply.is_hidden)
        self.assertNotContains(self.client.get(reverse("topic_detail", args=[self.topic.pk])), "Bump")

    def test_topic_with_replies_from_others_cannot_be_deleted(self):
        url = reverse("delete_topic", args=[self.topic.pk])
        self.assertNotContains(self.client.get(reverse("topic_detail", args=[self.topic.pk])), url)
        self.assertContains(self.client.post(url), "can't be deleted")
        self.topic.refresh_from_db()
        self.assertFalse(self.topic.is_hidden)

        self.other_reply.is_hidden = True
        self.other_reply.save(update_fields=["is_hidden"])
        self.assertContains(self.client.get(reverse("topic_detail", args=[self.topic.pk])), url)
        self.assertRedirects(self.client.post(url), reverse("topics"))
        self.topic.refresh_from_db()
        self.assertTrue(self.topic.is_hidden)

    def test_locked_topics_cannot_be_edited(self):
        self.topic.is_locked = True
        self.topic.save(update_fields=["is_locked"])
        self.assertNotContains(self.client.get(reverse("topic_detail", args=[self.topic.pk])), "Edit</a>")
        self.assertEqual(self.client.get(reverse("edit_topic", args=[self.topic.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("edit_reply", args=[self.own_reply.pk])).status_code, 404)
