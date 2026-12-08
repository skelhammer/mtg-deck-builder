from django.test import override_settings
from django.urls import reverse

from cards.models import Card
from cards.tests import factories as f
from collection import rules
from collection.models import DeckSlot
from collection.roles import card_roles

from .test_decks import DeckTestBase


def texts(check):
    return [p.key for p in check.problems]


class RuleCheckTests(DeckTestBase):
    def setUp(self):
        super().setUp()
        self.dfc = Card.objects.get(pk=f.ORACLE_DFC)

    def test_commander_deck_problems(self):
        deck = self.deck("Rules", self.bolt, self.dfc)
        DeckSlot.objects.create(deck=deck, card=self.legend, board=DeckSlot.Board.COMMANDER)
        check = rules.check_deck(deck)
        self.assertFalse(check.legal)
        self.assertEqual(texts(check), ["size", "banned", "identity"])
        banned = next(p for p in check.problems if p.key == "banned")
        self.assertEqual(banned.cards, ["Testa, the Unifier"])
        identity = next(p for p in check.problems if p.key == "identity")
        self.assertEqual(identity.cards, ["Test Bolt"])  # red, outside the commander's colors

    def test_house_rule_allows_a_banned_card(self):
        deck = self.deck("House", self.dfc)
        DeckSlot.objects.create(deck=deck, card=self.legend, board=DeckSlot.Board.COMMANDER, house_rule=True)
        check = rules.check_deck(deck)
        self.assertNotIn("banned", texts(check))
        self.assertEqual(check.allowed, ["Testa, the Unifier"])

    def test_no_commander_and_too_many_copies(self):
        deck = self.deck("Copies", self.dfc)
        DeckSlot.objects.filter(deck=deck).update(quantity=2)
        check = rules.check_deck(deck)
        self.assertIn("commander", texts(check))
        copies = next(p for p in check.problems if p.key == "copies")
        self.assertEqual(copies.cards, ["Day Side // Night Side ×2"])

    def test_basic_lands_and_any_number_text_are_not_singleton(self):
        basic = Card(name="Plains", type_line="Basic Land — Plains", legalities={"commander": "legal"})
        rats = Card(name="Rat Pack", type_line="Creature — Rat", oracle_text="A deck can have any number of cards named Rat Pack.")
        dwarves = Card(name="Seven Small", type_line="Creature — Dwarf", oracle_text="A deck can have up to seven cards named Seven Small.")
        self.assertIsNone(rules.copy_limit(basic, self.commander))
        self.assertIsNone(rules.copy_limit(rats, self.commander))
        self.assertEqual(rules.copy_limit(dwarves, self.commander), 7)
        self.assertEqual(rules.copy_limit(self.bolt, self.commander), 1)

    def test_partner_pairs(self):
        def card(name, text, type_line="Legendary Creature — Human"):
            return Card(name=name, oracle_text=text, type_line=type_line)

        plain_a = card("Alpha", "Partner (You can have two commanders if both have partner.)")
        plain_b = card("Beta", "Flying\nPartner (You can have two commanders if both have partner.)")
        with_a = card("Gamma", "Partner with Delta (When this creature enters...)")
        with_b = card("Delta", "Partner with Gamma (When this creature enters...)")
        chooser = card("Epsilon", "Choose a Background (You can have a Background as a second commander.)")
        background = card("Zeta", "Commander creatures you own have menace.", "Legendary Enchantment — Background")
        loner = card("Eta", "Flying")
        self.assertTrue(rules._partners(plain_a, plain_b))
        self.assertTrue(rules._partners(with_a, with_b))
        self.assertTrue(rules._partners(chooser, background))
        self.assertFalse(rules._partners(plain_a, with_a))
        self.assertFalse(rules._partners(plain_a, loner))
        self.assertTrue(rules._background(background, chooser))

    def test_bracket_estimate_and_target(self):
        self.assertEqual(rules.estimate_bracket([], [], [])["label"], "1–2")
        self.assertEqual(rules.estimate_bracket(["A"], [], [])["label"], "3")
        self.assertEqual(rules.estimate_bracket(["A", "B", "C", "D"], [], [])["label"], "4+")
        self.assertEqual(rules.estimate_bracket([], ["Wipe"], [])["label"], "4+")
        deck = self.deck("Bracket", self.rock)
        deck.target_bracket = 2
        deck.save()
        check = rules.check_deck(deck)
        bracket = next(p for p in check.problems if p.key == "bracket")
        self.assertEqual(bracket.level, "warn")
        self.assertEqual(check.game_changers, ["Test Rock"])

    @override_settings(COMMANDER_BRACKET_GAME_CHANGERS={1: 0, 2: 1, 3: 3, 4: None, 5: None})
    def test_bracket_limits_are_settings(self):
        deck = self.deck("Bracket", self.rock)
        deck.target_bracket = 2
        deck.save()
        self.assertNotIn("bracket", texts(rules.check_deck(deck)))

    def test_roles_follow_the_tag_tree(self):
        roles = card_roles([self.bolt, self.rock, self.dfc])
        self.assertEqual(roles[self.rock.pk], {"ramp"})  # tagged mana-rock, a child of ramp
        self.assertEqual(roles[self.dfc.pk], {"ramp"})
        self.assertEqual(roles[self.bolt.pk], {"wipes"})


class RuleScreenTests(DeckTestBase):
    def test_deck_page_shows_problems_and_jobs(self):
        deck = self.deck("Shown", self.bolt, self.rock)
        DeckSlot.objects.create(deck=deck, card=self.legend, board=DeckSlot.Board.COMMANDER)
        response = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(response, "Not legal in Commander yet")
        self.assertContains(response, "Banned in Commander")
        self.assertContains(response, 'data-hl="role:ramp"')
        self.assertContains(response, 'data-roles="ramp"')

    def test_deck_list_marks_legality(self):
        self.deck("Listed", self.bolt)
        self.assertContains(self.client.get(reverse("decks:list")), "not legal yet")

    def test_house_rule_checkbox_saves(self):
        deck = self.deck("Edit")
        slot = DeckSlot.objects.create(deck=deck, card=self.legend, board=DeckSlot.Board.COMMANDER)
        edit = self.client.get(reverse("decks:edit", args=[deck.pk]))
        self.assertContains(edit, f"s{slot.pk}-house_rule")
        self.client.post(reverse("decks:slot_update", args=[deck.pk, slot.pk]), {
            f"s{slot.pk}-quantity": 1, f"s{slot.pk}-board": "commander", f"s{slot.pk}-house_rule": "on"})
        slot.refresh_from_db()
        self.assertTrue(slot.house_rule)

    def test_ban_list_shows_your_decks(self):
        deck = self.deck("Banned one", self.bolt)
        DeckSlot.objects.create(deck=deck, card=self.legend, board=DeckSlot.Board.COMMANDER)
        response = self.client.get(reverse("cards:banned"))
        self.assertContains(response, "Testa, the Unifier")
        self.assertContains(response, "Banned one")
        gc = self.client.get(reverse("cards:banned") + "?show=gc")
        self.assertContains(gc, "Test Rock")
        self.assertNotContains(gc, "Testa, the Unifier")

    def test_ban_list_is_per_user(self):
        other_deck = self.deck("Theirs", user=self.other)
        DeckSlot.objects.create(deck=other_deck, card=self.legend, board=DeckSlot.Board.COMMANDER)
        self.assertNotContains(self.client.get(reverse("cards:banned")), "Theirs")


class FindByJobTests(DeckTestBase):
    def names(self, **data):
        from cards.search import search_cards

        return sorted(c.name for c in search_cards(data, owner=self.user))

    def test_job_owned_not_in_and_since(self):
        self.assertEqual(self.names(role="ramp"), ["Day Side // Night Side", "Test Rock"])
        self.assertEqual(self.names(role="wipes"), ["Test Bolt"])
        self.own(self.rock)
        self.assertEqual(self.names(role="ramp", owned=True), ["Test Rock"])
        deck = self.deck("Has rock", self.rock)
        self.assertEqual(self.names(role="ramp", not_in=deck.pk), ["Day Side // Night Side"])
        self.assertEqual(self.names(role="ramp", not_in=self.deck("Theirs", self.rock, user=self.other).pk), ["Day Side // Night Side", "Test Rock"])

    def test_search_page_has_job_filter_and_deck_links(self):
        response = self.client.get(reverse("cards:search"), {"role": "ramp"})
        self.assertEqual(sorted(c.name for c in response.context["page"]), ["Day Side // Night Side", "Test Rock"])
        deck = self.deck("Links", self.bolt)
        self.assertContains(self.client.get(reverse("decks:view", args=[deck.pk])), "?role=ramp&format=commander&amp;not_in=")


class CompareTests(DeckTestBase):
    def test_compare_two_decks(self):
        a = self.deck("Alpha deck", self.bolt, self.rock)
        b = self.deck("Beta deck", self.rock)
        response = self.client.get(reverse("decks:compare"), {"a": a.pk, "b": b.pk})
        self.assertEqual([s.card.name for s in response.context["only_a"]], ["Test Bolt"])
        self.assertEqual([s.card.name for s in response.context["both"]], ["Test Rock"])
        self.assertEqual(response.context["only_b"], [])
        self.assertContains(response, "Average mana value")

    def test_compare_only_your_decks(self):
        mine = self.deck("Mine", self.bolt)
        theirs = self.deck("Theirs", self.bolt, user=self.other)
        response = self.client.get(reverse("decks:compare"), {"a": mine.pk, "b": theirs.pk})
        self.assertIsNone(response.context["b"])
        self.assertNotContains(response, "Theirs")
