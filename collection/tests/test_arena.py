from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from collection import arena, ownership, rules
from collection.models import ArenaCard, Deck, DeckSlot, FormatProfile

from .test_decks import DeckTestBase


class ArenaTests(DeckTestBase):
    def setUp(self):
        super().setUp()
        self.bolt.arena_rarity = "common"
        self.bolt.save()
        self.rock.arena_rarity = "rare"
        self.rock.save()

    def arena_deck(self, *cards):
        deck = self.deck("Online", *cards)
        deck.platform = Deck.Platform.ARENA
        deck.save()
        return deck

    def test_import_reads_total_count_once_per_name(self):
        text = "Id,Name,Set,Color,Rarity,Count,PrintCount\n1,Test Bolt,AAA,Red,Common,4,1\n2,Test Bolt,BBB,Red,Common,4,3\n3,Not A Card,X,Red,Common,1,1\n"
        result = arena.import_collection(self.user, text)
        self.assertEqual((result.cards, result.copies, result.unmatched), (1, 4, ["Not A Card"]))
        self.assertEqual(ArenaCard.objects.get(owner=self.user).count, 4)

    def test_import_adds_up_per_printing_rows(self):
        arena.import_collection(self.user, "Name,Quantity\nTest Bolt,1\nTest Bolt,2\n")
        self.assertEqual(ArenaCard.objects.get().count, 3)

    def test_import_replaces_and_rejects_other_files(self):
        arena.import_collection(self.user, "Name,Count\nTest Bolt,2\n")
        arena.import_collection(self.user, "Name,Count\nTest Rock,1\n")
        self.assertEqual([a.card for a in ArenaCard.objects.all()], [self.rock])
        with self.assertRaises(arena.ArenaFileError):
            arena.import_collection(self.user, "Binder Name,Set code\nx,y\n")

    def test_arena_deck_uses_arena_cards_and_counts_wildcards(self):
        self.own(self.bolt)  # a paper copy doesn't count on Arena
        deck = self.arena_deck(self.bolt, self.rock)
        ArenaCard.objects.create(owner=self.user, card=self.rock, count=1)
        statuses = ownership.slot_statuses(deck)
        by_card = {s.card: statuses[s.pk].status for s in deck.slots.all()}
        self.assertEqual(by_card, {self.bolt: "missing", self.rock: "owned"})
        self.assertEqual(arena.wildcards(deck, statuses)["need"], [("common", 1)])

    def test_one_arena_copy_serves_every_deck(self):
        ArenaCard.objects.create(owner=self.user, card=self.rock, count=1)
        first, second = self.arena_deck(self.rock), self.deck("Online 2", self.rock)
        second.platform = Deck.Platform.ARENA
        second.save()
        for d in (first, second):
            self.assertEqual({s.status for s in ownership.slot_statuses(d).values()}, {"owned"})
        self.assertEqual(ownership.overcommitted(self.user), [])

    def test_arena_decks_leave_paper_counts_alone(self):
        self.own(self.rock)
        self.deck("Paper", self.rock)
        self.arena_deck(self.rock)
        self.assertEqual(ownership.overcommitted(self.user), [])

    def test_cards_not_on_arena_break_the_rules(self):
        self.rock.arena_rarity = ""
        self.rock.save()
        deck = self.arena_deck(self.rock)
        check = rules.check_deck(deck)
        self.assertIn("not_on_arena", [p.key for p in check.problems])

    def test_arena_format_makes_an_arena_deck(self):
        brawl = FormatProfile.objects.get(slug="historic-brawl")
        self.client.post(reverse("decks:new"), {"name": "Brawler", "format": brawl.pk, "platform": "paper"})
        deck = Deck.objects.get(name="Brawler")
        self.assertTrue(deck.on_arena)
        self.assertIsNone(rules.check_deck(deck).bracket)  # brackets are Commander's

    def test_pages(self):
        self.client.post(reverse("collection:arena_import"), {"file": SimpleUploadedFile("c.csv", b"Name,Count\nTest Bolt,4\n")})
        page = self.client.get(reverse("collection:arena"))
        self.assertContains(page, "Test Bolt")
        deck = self.arena_deck(self.bolt, self.rock)
        view = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(view, "1 to craft")
        self.assertEqual(view.context["wildcards"]["need"], [("rare", 1)])
        detail = self.client.get(reverse("cards:detail", args=[self.bolt.pk]))
        self.assertContains(detail, "you have 4")
