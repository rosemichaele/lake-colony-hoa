from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class SitePoliciesPageTests(TestCase):
    def test_page_is_public_and_has_each_section(self):
        response = self.client.get(reverse("site_policies"))
        self.assertEqual(response.status_code, 200)
        for anchor in ("privacy", "discussion-guidelines", "disclaimer"):
            self.assertContains(response, f'id="{anchor}"')

    def test_footer_links_to_page_on_public_pages(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, f'href="{reverse("site_policies")}"')

    def test_signup_form_links_to_guidelines_and_privacy(self):
        response = self.client.get(reverse("signup"))
        self.assertContains(response, f"{reverse('site_policies')}#discussion-guidelines")
        self.assertContains(response, f"{reverse('site_policies')}#privacy")


class DiscussionDisclaimerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create a resident account to view the discussions."""
        cls.user = get_user_model().objects.create_user("resident", password="test-resident-password")

    def test_discussion_pages_show_disclaimer_and_link_guidelines(self):
        self.client.force_login(self.user)
        guidelines = f"{reverse('site_policies')}#discussion-guidelines"
        listing = self.client.get(reverse("topics"))
        self.assertContains(listing, "Posts are residents' own views")
        self.assertContains(listing, guidelines)
        self.assertContains(self.client.get(reverse("new_topic")), guidelines)

    def test_discussions_still_require_sign_in(self):
        response = self.client.get(reverse("topics"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('topics')}")
