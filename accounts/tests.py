from django.contrib.auth import get_user_model
from django.urls import reverse

from cards.tests import factories as f
from collection.models import OwnedCopy
from collection.tests.test_decks import DeckTestBase


class PlayerTests(DeckTestBase):
    def test_players_page_counts_only(self):
        OwnedCopy.objects.create(owner=self.other, printing=self.bolt.default_printing, quantity=3, location="Secret binder")
        page = self.client.get(reverse("players"))
        self.assertContains(page, "someone-else")
        self.assertNotContains(page, "Secret binder")
        self.assertIsNone(page.context["form"])  # not staff: can't add players

    def test_staff_adds_a_player(self):
        self.user.is_staff = True
        self.user.save()
        response = self.client.post(reverse("players"), {"username": "newfriend", "password1": "a-long-test-pass-91", "password2": "a-long-test-pass-91"})
        self.assertRedirects(response, reverse("players"))
        self.assertTrue(get_user_model().objects.filter(username="newfriend").exists())

    def test_non_staff_cannot_add(self):
        response = self.client.post(reverse("players"), {"username": "sneaky", "password1": "a-long-test-pass-91", "password2": "a-long-test-pass-91"})
        self.assertEqual(response.status_code, 403)

    def test_card_page_shows_other_players_counts(self):
        OwnedCopy.objects.create(owner=self.other, printing=self.bolt.default_printing, quantity=2)
        page = self.client.get(reverse("cards:detail", args=[f.ORACLE_BOLT]))
        self.assertContains(page, "<b>someone-else</b> ×2", html=False)

    def test_change_password(self):
        response = self.client.post(reverse("change_password"), {
            "old_password": "not-a-real-password-1", "new_password1": "another-long-pass-77", "new_password2": "another-long-pass-77"})
        self.assertRedirects(response, reverse("players"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("another-long-pass-77"))
