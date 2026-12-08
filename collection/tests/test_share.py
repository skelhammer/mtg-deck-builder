from django.urls import reverse

from collection.models import Deck, DeckSlot, OwnedCopy

from .test_decks import DeckTestBase


class ShareTests(DeckTestBase):
    def share(self, deck):
        self.client.post(reverse("decks:share", args=[deck.pk]), {"share": "on"})
        deck.refresh_from_db()
        return reverse("shared_deck", args=[deck.share_token])

    def test_shared_page_works_without_login_and_shows_no_collection(self):
        deck = self.deck("Showoff", self.bolt)
        self.own(self.bolt, location="Secret binder")
        url = self.share(deck)
        self.client.logout()
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Showoff")
        self.assertContains(page, self.bolt.name)
        self.assertNotContains(page, "Secret binder")
        self.assertNotContains(page, "Copy to my decks")
        # The card pictures load without login too.
        printing = self.bolt.default_printing
        r = self.client.get(reverse("cards:image", args=[printing.pk, "normal", 0]))
        self.assertNotIn("/login/", r.get("Location", ""))

    def test_stop_sharing_breaks_the_link(self):
        deck = self.deck("Brief", self.bolt)
        url = self.share(deck)
        self.client.post(reverse("decks:share", args=[deck.pk]), {"share": "off"})
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_others_see_it_on_explore_and_can_copy_it(self):
        deck = self.deck("Lendable", self.bolt, self.rock)
        DeckSlot.objects.create(deck=deck, card=self.legend, board="maybe")
        url = self.share(deck)
        self.client.force_login(self.other)
        page = self.client.get(reverse("decks:explore"), {"tab": "players"})
        self.assertContains(page, "Lendable")
        self.assertContains(page, "player")
        self.assertContains(self.client.get(url), "Copy to my decks")
        r = self.client.post(reverse("shared_copy", args=[deck.share_token]))
        copy = Deck.objects.get(owner=self.other, name="Lendable")
        self.assertRedirects(r, reverse("decks:view", args=[copy.pk]), fetch_redirect_response=False)
        self.assertEqual(copy.card_count(), 2)
        self.assertTrue(DeckSlot.all_objects.filter(deck=copy, board="maybe").exists())
        self.assertIsNone(copy.share_token)

    def test_own_shared_decks_are_not_on_your_explore(self):
        self.share(self.deck("Mine", self.bolt))
        page = self.client.get(reverse("decks:explore"), {"tab": "players"})
        self.assertContains(page, "No one else is sharing")

    def test_only_the_owner_can_share(self):
        theirs = self.deck("Theirs", self.rock, user=self.other)
        self.assertEqual(self.client.post(reverse("decks:share", args=[theirs.pk]), {"share": "on"}).status_code, 404)
