from django.urls import reverse

from collection import wishlists
from collection.importing import ImportRow
from collection.models import DeckSlot, OwnedCopy, WishItem, WishList

from .test_decks import DeckTestBase


class WishListTests(DeckTestBase):
    def test_add_by_name_step_and_price(self):
        wl = wishlists.get_list(self.user, "Wants")
        self.client.post(reverse("collection:wishlist_add", args=[wl.pk]), {"name": "Test Bolt", "quantity": 2})
        self.client.post(reverse("collection:wishlist_add", args=[wl.pk]), {"name": "test bolt"})
        item = wl.items.get()
        self.assertEqual((item.card, item.quantity), (self.bolt, 3))
        page = self.client.get(reverse("collection:wishlist", args=[wl.pk]))
        self.assertEqual(page.context["total"], 3 * page.context["items"][0].price)
        self.client.post(reverse("collection:wishitem_step", args=[item.pk]), {"delta": -3})
        self.assertFalse(wl.items.exists())

    def test_got_it_moves_into_a_binder(self):
        wl = wishlists.get_list(self.user, "Wants")
        item = wishlists.add(wl, self.rock, 2)
        self.client.post(reverse("collection:wishitem_got", args=[item.pk]), {"to": "__new__", "to_new": "Trade box"})
        self.assertFalse(WishItem.objects.exists())
        copy = OwnedCopy.objects.get(owner=self.user)
        self.assertEqual((copy.printing.card, copy.quantity, copy.location), (self.rock, 2, "Trade box"))

    def test_deck_buy_list(self):
        deck = self.deck("Needs", self.bolt, self.rock)
        self.own(self.rock)
        self.client.post(reverse("collection:wishlist_from_deck", args=[deck.pk]))
        wl = WishList.objects.get(owner=self.user)
        self.assertEqual(wl.name, "Needs: to buy")
        self.assertEqual([(i.card, i.quantity) for i in wl.items.all()], [(self.bolt, 1)])

    def test_card_page_adds_to_a_list(self):
        self.client.post(reverse("collection:wishlist_add_any"), {"card": str(self.bolt.pk), "list": "Birthday", "next": "/"})
        self.assertEqual(WishList.objects.get(owner=self.user).name, "Birthday")

    def test_import_wish_binders(self):
        p = self.bolt.default_printing
        rows = [ImportRow(line=1, name="Test Bolt", binder="Wants", owned=False, quantity=2, printing_id=str(p.pk), finish="foil"),
                ImportRow(line=2, name="Test Bolt", binder="Box", owned=True, printing_id=str(p.pk))]
        wishlists.import_rows(self.user, rows)
        item = WishItem.objects.get()
        self.assertEqual((item.wishlist.name, item.quantity, item.foil), ("Wants", 2, True))

    def test_lists_are_private(self):
        theirs = wishlists.get_list(self.other, "Theirs")
        self.assertEqual(self.client.get(reverse("collection:wishlist", args=[theirs.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("collection:wishlists")), "Theirs")
