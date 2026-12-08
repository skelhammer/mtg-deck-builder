from django.urls import reverse

from cards.models import Printing, Set
from collection.models import WishList
from collection.tests.test_decks import DeckTestBase


class SetTests(DeckTestBase):
    def setUp(self):
        super().setUp()
        Set.objects.create(code="tst", name="Test Set", set_type="expansion")
        self.total = Printing.objects.filter(set_code="tst").count()

    def test_list_shows_percent_collected(self):
        self.own(self.bolt)
        page = self.client.get(reverse("cards:sets"))
        row = next(r for r in page.context["rows"] if r["set"].code == "tst")
        self.assertEqual((row["have"], row["total"]), (1, self.total))
        mine = self.client.get(reverse("cards:sets") + "?mine=1&kind=commander")
        self.assertEqual(mine.context["rows"], [])

    def test_detail_marks_missing_and_filters(self):
        self.own(self.bolt)
        page = self.client.get(reverse("cards:set", args=["tst"]) + "?show=missing")
        names = [p.card.name for p in page.context["printings"]]
        self.assertNotIn("Test Bolt", names)
        self.assertEqual(len(names), self.total - 1)

    def test_missing_go_to_a_wish_list(self):
        self.own(self.bolt)
        self.client.post(reverse("cards:set_missing", args=["tst"]))
        wl = WishList.objects.get(owner=self.user)
        self.assertEqual(wl.name, "Test Set: missing")
        self.assertEqual(wl.items.count(), self.total - 1)
        self.assertTrue(all(i.printing_id for i in wl.items.all()))
