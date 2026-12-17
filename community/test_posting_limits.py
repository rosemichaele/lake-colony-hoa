from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Reply, Topic


@override_settings(DISCUSSION_TOPICS_PER_HOUR=2, DISCUSSION_REPLIES_PER_HOUR=2)
class PostingLimitTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create a resident, a board member and a topic to reply to."""
        users = get_user_model().objects
        cls.resident = users.create_user("resident", password="test-resident-password")
        cls.board = users.create_user("board", password="test-board-password", is_staff=True)
        cls.topic = Topic.objects.create(title="Pool", body="Opening day?", author=cls.board)

    def post_topic(self, number):
        """Post a new topic and return the response."""
        return self.client.post(reverse("new_topic"), {"title": f"Topic {number}", "body": "Hello"})

    def test_topics_are_limited_per_hour(self):
        self.client.force_login(self.resident)
        for number in range(2):
            self.assertEqual(self.post_topic(number).status_code, 302)
        self.assertContains(self.post_topic(2), "You can post up to 2 topics an hour")
        self.assertEqual(Topic.objects.filter(author=self.resident).count(), 2)

        Topic.objects.filter(author=self.resident).update(created_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(self.post_topic(3).status_code, 302)

    def test_replies_are_limited_per_hour_including_hidden_ones(self):
        self.client.force_login(self.resident)
        url = reverse("topic_detail", args=[self.topic.pk])
        for number in range(2):
            self.assertEqual(self.client.post(url, {"body": f"Reply {number}"}).status_code, 302)
        Reply.objects.filter(author=self.resident).update(is_hidden=True)
        self.assertContains(self.client.post(url, {"body": "One more"}), "You can post up to 2 replies an hour")
        self.assertEqual(Reply.objects.filter(author=self.resident).count(), 2)

    def test_board_members_are_not_limited(self):
        self.client.force_login(self.board)
        for number in range(3):
            self.assertEqual(self.post_topic(number).status_code, 302)
