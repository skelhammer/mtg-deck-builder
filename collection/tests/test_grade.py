from types import SimpleNamespace

from django.urls import reverse

from collection.grade import grade
from collection.models import DeckSlot

from .test_decks import DeckTestBase


def job(key, label, count, low, high):
    return {"key": key, "label": label, "count": count, "low": low, "high": high}


GOOD_JOBS = [job("lands", "Lands", 37, 36, 38), job("ramp", "Ramp", 11, 10, 12), job("draw", "Card draw", 10, 10, 12),
             job("removal", "Removal", 9, 8, 12), job("wipes", "Board wipes", 3, 2, 4), job("protection", "Protection", 4, 3, 6)]
GOOD_ANSWERS = [job(k, k.title(), 3, 3, None) for k in ("Artifact", "Enchantment", "Planeswalker")]
GOOD_MANA = {"lands": 37, "target": 37, "avg": 3.0, "tapped": ["A"], "colors": [{"color": "G", "lands": 30, "others": 2, "need": 26}]}


class GradeTests(DeckTestBase):
    def legal_check(self, legal=True, problems=()):
        return SimpleNamespace(legal=legal, problems=list(problems))

    def test_a_well_built_deck_scores_s(self):
        deck = self.deck("Good")
        deck.target_bracket = 3
        result = grade(deck, self.legal_check(), GOOD_JOBS, GOOD_ANSWERS, GOOD_MANA)
        self.assertEqual((result["letter"], result["score"]), ("S", 100))

    def test_gaps_lower_the_grade_and_are_named(self):
        deck = self.deck("Thin")
        jobs = [dict(j, count=2) if j["key"] in ("ramp", "draw") else j for j in GOOD_JOBS]
        mana = dict(GOOD_MANA, lands=30)
        result = grade(deck, self.legal_check(), jobs, GOOD_ANSWERS, mana)
        self.assertLess(result["score"], 75)
        self.assertEqual({p["key"] for p in result["weakest"]}, {"lands", "ramp", "draw"})

    def test_not_legal_is_f_and_page_shows_grade(self):
        deck = self.deck("Illegal")
        result = grade(deck, self.legal_check(legal=False), GOOD_JOBS, GOOD_ANSWERS, GOOD_MANA)
        self.assertEqual(result["letter"], "F")
        DeckSlot.objects.create(deck=deck, card=self.bolt)
        self.assertContains(self.client.get(reverse("decks:view", args=[deck.pk])), 'class="gletter">F<')
