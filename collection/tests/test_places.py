from django.urls import reverse

from collection.models import Deck, OwnedCopy

from .test_decks import DeckTestBase


class DeckPlaceTests(DeckTestBase):
    """A deck made from a binder: its cards' place in the collection is the deck, and shares its name."""

    def setUp(self):
        super().setUp()
        self.own(self.bolt, location="Made Up Deck")
        self.own(self.rock, location="Trade binder")
        self.linked = self.deck("Made Up Deck", self.bolt)
        self.linked.source_binder = "Made Up Deck"
        self.linked.save()

    def rename_deck(self, name):
        return self.client.post(reverse("decks:settings", args=[self.linked.pk]), {"name": name, "format": self.commander.pk})

    def test_renaming_the_deck_renames_its_place(self):
        self.rename_deck("Renamed Deck")
        self.linked.refresh_from_db()
        self.assertEqual(self.linked.source_binder, "Renamed Deck")
        self.assertEqual(OwnedCopy.objects.get(printing__card=self.bolt).location, "Renamed Deck")

    def test_renaming_onto_a_binder_name_keeps_the_place_and_says_why(self):
        r = self.rename_deck("Trade binder")
        self.linked.refresh_from_db()
        self.assertEqual(self.linked.name, "Trade binder")
        self.assertEqual(self.linked.source_binder, "Made Up Deck")
        self.assertEqual(OwnedCopy.objects.get(printing__card=self.rock).location, "Trade binder")
        self.assertContains(self.client.get(r["Location"]), "already has a binder called")

    def test_renaming_the_place_renames_the_deck(self):
        self.client.post(reverse("collection:binder_rename"), {"binder": "Made Up Deck", "name": "New Name"})
        self.linked.refresh_from_db()
        self.assertEqual((self.linked.name, self.linked.source_binder), ("New Name", "New Name"))

    def test_collection_shows_decks_apart_from_binders(self):
        page = self.client.get(reverse("collection:list"))
        self.assertContains(page, '<h2 class="placehead">Binders</h2>')
        self.assertContains(page, '<h2 class="placehead">Decks</h2>')
        self.assertContains(page, 'class="binder isdeck"')
        one = self.client.get(reverse("collection:list"), {"location": "Made Up Deck"})
        self.assertContains(one, '<span class="kindchip">deck</span>')
        self.assertContains(one, "The cards in your deck")
        self.assertNotContains(one, "This binder is the deck")

    def test_places_name_the_deck(self):
        page = self.client.get(reverse("cards:detail", args=[self.bolt.pk]))
        self.assertContains(page, 'class="wheredeck"')
        listing = self.client.get(reverse("collection:list"), {"q": "Test"})
        self.assertContains(listing, 'class="wheredeck"')
