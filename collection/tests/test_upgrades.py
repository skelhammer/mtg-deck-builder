from django.urls import reverse

from cards.models import Card
from cards.tests import factories as f
from collection.upgrades import better_options

from .test_decks import DeckTestBase


class UpgradeTests(DeckTestBase):
    def setUp(self):
        super().setUp()
        self.dfc = Card.objects.get(pk=f.ORACLE_DFC)
        Card.objects.filter(pk=self.dfc.pk).update(edhrec_rank=5000, mana_value=3)
        Card.objects.filter(pk=self.rock.pk).update(edhrec_rank=5)
        self.dfc.refresh_from_db()
        self.rock.refresh_from_db()

    def options(self, deck, **kw):
        return better_options(deck, list(deck.slots.select_related("card")), [], **kw)

    def test_spare_owned_card_with_the_same_job(self):
        deck = self.deck("Ramp deck", self.dfc)
        self.assertEqual(self.options(deck), [])  # nothing owned yet
        self.own(self.rock)
        swaps = self.options(deck)
        self.assertEqual([(s["out"], s["in"], s["jobs"], s["spare"]) for s in swaps], [(self.dfc, self.rock, ["Ramp"], 1)])

    def test_cards_used_elsewhere_only_when_asked(self):
        deck = self.deck("Ramp deck", self.dfc)
        self.own(self.rock)
        self.deck("Other", self.rock)
        self.assertEqual(self.options(deck), [])
        swaps = self.options(deck, include_used=True)
        self.assertEqual(swaps[0]["decks"], ["Other"])

    def test_not_more_expensive_and_page(self):
        Card.objects.filter(pk=self.dfc.pk).update(mana_value=1)
        self.dfc.refresh_from_db()
        deck = self.deck("Cheap", self.dfc)
        self.own(self.rock)
        self.assertEqual(self.options(deck), [])  # the rock costs more than the card it would replace
        self.assertContains(self.client.get(reverse("decks:upgrades", args=[deck.pk])), "Nothing clearly better")
