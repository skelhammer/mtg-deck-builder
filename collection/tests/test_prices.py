import datetime as dt
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from cards.models import PricePoint, Precon, PreconCard
from collection import prices
from collection.models import WishItem, WishList

from .test_decks import DeckTestBase


class PriceHistoryTests(DeckTestBase):
    def set_price(self, card, usd, foil=None):
        p = card.default_printing
        p.price_retail, p.price_retail_foil = usd, foil
        p.save(update_fields=["price_retail", "price_retail_foil"])
        return p

    def test_only_cards_someone_cares_about_are_recorded(self):
        self.set_price(self.bolt, Decimal("1.00"))
        self.set_price(self.rock, Decimal("2.00"))
        self.own(self.bolt)
        self.assertEqual(prices.record_prices(), 1)
        self.assertEqual(PricePoint.objects.get().printing, self.bolt.default_printing)
        # A second sync the same day updates the point instead of adding one.
        self.set_price(self.bolt, Decimal("1.50"))
        prices.record_prices()
        self.assertEqual(PricePoint.objects.get().usd, Decimal("1.50"))

    def test_card_page_charts_the_price(self):
        self.own(self.bolt)
        today = timezone.localdate()
        self.set_price(self.bolt, Decimal("1.00"))
        prices.record_prices(today - dt.timedelta(days=10))
        self.set_price(self.bolt, Decimal("3.00"))
        prices.record_prices(today)
        page = self.client.get(reverse("cards:detail", args=[self.bolt.pk]))
        self.assertContains(page, "Price history")
        self.assertContains(page, "data-linechart")
        self.assertContains(page, "+$2.00")

    def test_movers_rank_by_what_your_copies_gained_or_lost(self):
        self.own(self.bolt, qty=4)
        self.own(self.rock)
        today = timezone.localdate()
        self.set_price(self.bolt, Decimal("1.00")); self.set_price(self.rock, Decimal("10.00"))
        prices.record_prices(today - dt.timedelta(days=8))
        self.set_price(self.bolt, Decimal("2.00")); self.set_price(self.rock, Decimal("7.00"))
        prices.record_prices(today)
        m = prices.movers(self.user, days=7)
        self.assertEqual([r["card"] for r in m["up"]], [self.bolt])
        self.assertEqual(m["up"][0]["total"], Decimal("4.00"))
        self.assertEqual([r["card"] for r in m["down"]], [self.rock])
        page = self.client.get(reverse("collection:value"))
        self.assertContains(page, "Biggest price changes")
        self.assertContains(page, "+$4.00")

    def test_wish_list_alert_fires_when_the_price_drops(self):
        self.set_price(self.legend, Decimal("12.00"))
        wl = WishList.objects.create(owner=self.user, name="Wants")
        item = WishItem.objects.create(wishlist=wl, card=self.legend)
        self.client.post(reverse("collection:wishitem_alert", args=[item.pk]), {"below": "$10"})
        item.refresh_from_db()
        self.assertEqual(item.alert_below, Decimal("10"))
        self.assertIsNone(item.alert_hit_at)
        self.set_price(self.legend, Decimal("9.50"))
        self.assertEqual(prices.check_alerts(), 1)
        self.assertEqual(prices.check_alerts(), 0)  # fires once
        item.refresh_from_db()
        self.assertEqual(item.alert_price, Decimal("9.50"))
        self.assertContains(self.client.get(reverse("collection:wishlist", args=[wl.pk])), "Price drop")
        self.assertContains(self.client.get(reverse("collection:value")), "Price alerts")
        # Clearing it turns it off.
        self.client.post(reverse("collection:wishitem_alert", args=[item.pk]), {"below": ""})
        item.refresh_from_db()
        self.assertIsNone(item.alert_below)
        self.assertIsNone(item.alert_hit_at)

    def test_alert_needs_a_price(self):
        wl = WishList.objects.create(owner=self.user, name="Wants")
        item = WishItem.objects.create(wishlist=wl, card=self.legend)
        self.client.post(reverse("collection:wishitem_alert", args=[item.pk]), {"below": "cheap"})
        item.refresh_from_db()
        self.assertIsNone(item.alert_below)

    def test_card_page_lists_precons_with_the_card(self):
        precon = Precon.objects.create(file_name="MadeUp_TST", name="Made-Up Starter", set_code="tst", kind="Starter Deck")
        PreconCard.objects.create(precon=precon, card=self.bolt, printing=self.bolt.default_printing, board="main", quantity=2)
        page = self.client.get(reverse("cards:detail", args=[self.bolt.pk]))
        self.assertContains(page, "In precon decks")
        self.assertContains(page, "Made-Up Starter")
