import datetime as dt
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from collection import values
from collection.models import ValueSnapshot

from .test_decks import DeckTestBase


class ValueHistoryTests(DeckTestBase):
    def test_snapshot_one_point_a_day(self):
        self.own(self.bolt, qty=2)
        now = timezone.localtime().replace(hour=12, minute=0)  # not near midnight, so +5 minutes is the same day
        values.snapshot(self.user, now)
        values.snapshot(self.user, now + dt.timedelta(minutes=5))
        self.assertEqual(ValueSnapshot.objects.filter(owner=self.user, deck=None).count(), 1)
        values.snapshot(self.user, now + dt.timedelta(days=1))
        points = values.series(self.user)
        self.assertEqual(len(points), 2)
        self.assertEqual(points[-1].cards, 2)
        self.assertEqual(points[-1].value, 2 * (self.bolt.default_printing.price_retail or 0))

    def test_deck_snapshots_and_change(self):
        deck = self.deck("Valued", self.bolt)
        t = timezone.now() - dt.timedelta(days=10)
        ValueSnapshot.objects.create(owner=self.user, deck=deck, taken_at=t, value=Decimal("10.00"))
        ValueSnapshot.objects.create(owner=self.user, deck=deck, taken_at=t + dt.timedelta(days=10), value=Decimal("12.50"))
        c = values.change(values.series(self.user, deck), 7)
        self.assertEqual((c["amount"], round(c["pct"])), (Decimal("2.50"), 25))
        chart = values.chart(values.series(self.user, deck))
        self.assertEqual(len(chart["points"]), 2)
        self.assertTrue(chart["path"].startswith("M"))

    def test_page_starts_history_and_shows_decks(self):
        self.own(self.bolt)
        self.deck("Valued", self.bolt)
        page = self.client.get(reverse("collection:value"))
        self.assertContains(page, "The history starts today")
        self.assertEqual(ValueSnapshot.objects.filter(owner=self.user, deck=None).count(), 1)
        theirs = self.deck("Theirs", self.bolt, user=self.other)
        self.assertEqual(self.client.get(reverse("collection:value") + f"?deck={theirs.pk}").status_code, 404)
