from django.urls import reverse

from collection import importing
from collection.models import OwnedCopy
from collection import wishlists

from .test_decks import DeckTestBase


class ExportTests(DeckTestBase):
    def test_collection_csv_imports_back_unchanged(self):
        self.own(self.bolt, qty=3, location="Red box")
        self.own(self.rock, location="")
        data = self.client.get(reverse("collection:export")).content
        before = sorted(OwnedCopy.objects.filter(owner=self.user).values_list("printing_id", "quantity", "location", "condition", "finish"))
        rows, has_binders = importing.parse_csv(data)
        importing.match_rows(rows, self.user)
        self.assertTrue(has_binders)
        self.assertEqual(sorted((r.printing_id, r.quantity, r.binder) for r in rows),
                         sorted((str(p), q, loc) for p, q, loc, _, _ in before))

    def test_one_binder(self):
        self.own(self.bolt, location="Red box")
        self.own(self.rock, location="Other")
        text = self.client.get(reverse("collection:export") + "?binder=Red+box").content.decode("utf-8-sig")
        self.assertIn("Test Bolt", text)
        self.assertNotIn("Test Rock", text)

    def test_deck_text_and_csv(self):
        deck = self.deck("Exported", self.bolt, self.rock)
        text = self.client.get(reverse("decks:export", args=[deck.pk, "txt"])).content.decode()
        self.assertIn("Deck\n1 Test Bolt", text)
        csv_text = self.client.get(reverse("decks:export", args=[deck.pk, "csv"])).content.decode("utf-8-sig")
        self.assertTrue(csv_text.startswith("Quantity,Name"))
        theirs = self.deck("Theirs", self.bolt, user=self.other)
        self.assertEqual(self.client.get(reverse("decks:export", args=[theirs.pk, "txt"])).status_code, 404)

    def test_wishlist_text(self):
        wl = wishlists.get_list(self.user, "Wants")
        wishlists.add(wl, self.bolt, 2, foil=True)
        text = self.client.get(reverse("collection:wishlist_export", args=[wl.pk])).content.decode()
        self.assertEqual(text, "2 Test Bolt *F*\n")
