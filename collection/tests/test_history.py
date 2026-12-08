from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from collection import history
from collection.models import DeckSlot, DeckVersion

from .test_decks import DeckTestBase


class HistoryTests(DeckTestBase):
    def test_edits_in_one_round_save_one_version(self):
        deck = self.deck("Hist", self.bolt)
        slot = deck.slots.get()
        step = reverse("decks:slot_step", args=[deck.pk, slot.pk])
        self.client.post(step, {"delta": 1})
        self.client.post(step, {"delta": 1})
        self.assertEqual(deck.versions.count(), 1)
        self.assertEqual(deck.versions.get().cards[0]["q"], 1)  # the state before the edits
        DeckVersion.objects.update(created_at=timezone.now() - timedelta(hours=1))
        self.client.post(step, {"delta": -1})
        self.assertEqual(deck.versions.count(), 2)
        self.assertEqual(deck.versions.first().cards[0]["q"], 3)

    def test_no_duplicate_versions_and_diff(self):
        deck = self.deck("Same", self.bolt)
        first = history.snapshot(deck)
        self.assertEqual(history.snapshot(deck), first)
        DeckSlot.objects.create(deck=deck, card=self.rock)
        added, removed = history.diff(first.cards, history.rows(deck))
        self.assertEqual(added, [(str(self.rock.pk), "main", 1)])
        self.assertEqual(removed, [])

    def test_restore_saves_current_first(self):
        deck = self.deck("Back", self.bolt)
        old = history.snapshot(deck, "Bolt only")
        deck.slots.all().delete()
        DeckSlot.objects.create(deck=deck, card=self.rock, is_proxy=True)
        response = self.client.post(reverse("decks:version_restore", args=[deck.pk, old.pk]))
        self.assertRedirects(response, reverse("decks:view", args=[deck.pk]))
        self.assertEqual([s.card for s in deck.slots.all()], [self.bolt])
        saved = [v.label for v in deck.versions.all()]
        self.assertIn("Before going back", saved)
        before = deck.versions.get(label="Before going back")
        self.assertTrue(before.cards[0]["x"])  # the proxy flag is kept

    def test_history_page_and_named_save(self):
        deck = self.deck("Page", self.bolt)
        self.client.post(reverse("decks:version_save", args=[deck.pk]), {"label": "Precon"})
        DeckSlot.objects.create(deck=deck, card=self.rock)
        page = self.client.get(reverse("decks:history", args=[deck.pk]))
        self.assertContains(page, "Precon")
        self.assertContains(page, "+1")
        self.assertContains(page, "Test Rock")

    def test_other_players_versions_are_private(self):
        theirs = self.deck("Theirs", self.bolt, user=self.other)
        version = history.snapshot(theirs)
        self.assertEqual(self.client.get(reverse("decks:history", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("decks:version_restore", args=[theirs.pk, version.pk])).status_code, 404)

    def test_binder_moves_save_a_version(self):
        from collection import binders

        deck = self.deck("Boxed", self.bolt)
        deck.source_binder = "Box"
        deck.save()
        binders.deck_adjust(self.user, "Box", {self.rock.pk: 1})
        self.assertEqual(deck.versions.count(), 1)
