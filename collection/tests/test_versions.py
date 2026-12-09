from django.urls import reverse

from cards.models import Printing
from collection.models import DeckSlot, OwnedCopy

from .test_decks import DeckTestBase

OLD_BOLT = "33333333-0000-0000-0000-000000000001"


class VersionTests(DeckTestBase):
    def setUp(self):
        super().setUp()
        self.old = Printing.objects.get(pk=OLD_BOLT)
        self.new = self.bolt.default_printing
        self.assertNotEqual(self.old, self.new)

    def versions(self, **params):
        return self.client.get(reverse("cards:versions", args=[self.bolt.pk]), params)

    def test_lists_every_version_to_look_at(self):
        page = self.versions()
        self.assertContains(page, "2 versions")
        self.assertContains(page, "Old Set · OLD")
        self.assertContains(page, "data-version-show", count=2)
        self.assertNotContains(page, "data-close-modal")

    def test_pop_up_shows_a_chosen_version(self):
        page = self.client.get(reverse("cards:panel", args=[self.bolt.pk]), {"printing": OLD_BOLT})
        self.assertContains(page, "OLD")
        self.assertContains(page, "2 versions")

    def test_switch_a_deck_card_to_another_version_and_finish(self):
        deck = self.deck("Burn", self.bolt)
        slot = DeckSlot.objects.get(deck=deck)
        page = self.versions(slot=slot.pk)
        self.assertContains(page, reverse("decks:slot_version", args=[deck.pk, slot.pk]))
        self.client.post(reverse("decks:slot_version", args=[deck.pk, slot.pk]),
                         {"printing": OLD_BOLT, "finish": "nonfoil", "next": "view"})
        slot.refresh_from_db()
        self.assertEqual(slot.preferred_printing_id, self.old.pk)
        self.assertEqual(slot.finish, "nonfoil")
        # A finish the version doesn't come in falls back to one it does.
        self.client.post(reverse("decks:slot_version", args=[deck.pk, slot.pk]), {"printing": OLD_BOLT, "finish": "sparkly"})
        slot.refresh_from_db()
        self.assertIn(slot.finish, self.old.finishes)

    def test_locked_deck_only_looks(self):
        deck = self.deck("Burn", self.bolt)
        slot = DeckSlot.objects.get(deck=deck)
        page = self.versions(slot=slot.pk, locked="1")
        self.assertContains(page, "Unlock the deck to change")
        self.assertNotContains(page, "data-close-modal")

    def test_switch_a_collection_copy_merges_with_a_matching_row(self):
        mine = self.own(self.bolt, qty=2, location="Box")
        OwnedCopy.objects.create(owner=self.user, printing=self.old, quantity=1, location="Box")
        page = self.versions(copy=mine.pk)
        self.assertContains(page, reverse("collection:copy_version", args=[mine.pk]))
        self.client.post(reverse("collection:copy_version", args=[mine.pk]), {"printing": OLD_BOLT, "finish": "nonfoil"})
        rows = OwnedCopy.objects.filter(owner=self.user, printing__card=self.bolt)
        self.assertEqual([(r.printing_id, r.quantity) for r in rows], [(self.old.pk, 3)])

    def test_cannot_switch_someone_elses_cards(self):
        theirs = self.own(self.bolt, user=self.other)
        r = self.client.post(reverse("collection:copy_version", args=[theirs.pk]), {"printing": OLD_BOLT})
        self.assertEqual(r.status_code, 404)
        their_deck = self.deck("Theirs", self.bolt, user=self.other)
        slot = DeckSlot.objects.get(deck=their_deck)
        r = self.client.post(reverse("decks:slot_version", args=[their_deck.pk, slot.pk]), {"printing": OLD_BOLT})
        self.assertEqual(r.status_code, 404)
        # Their slot in the versions list is ignored: it only lets you look.
        self.assertNotContains(self.versions(slot=slot.pk), "data-close-modal")

    def test_a_version_of_another_card_is_refused(self):
        deck = self.deck("Burn", self.bolt)
        slot = DeckSlot.objects.get(deck=deck)
        r = self.client.post(reverse("decks:slot_version", args=[deck.pk, slot.pk]), {"printing": self.rock.default_printing_id})
        self.assertEqual(r.status_code, 404)

    def test_your_version_comes_first(self):
        deck = self.deck("Burn", self.bolt)
        slot = DeckSlot.objects.get(deck=deck)
        slot.preferred_printing = self.old
        slot.save()
        printings = self.versions(slot=slot.pk).context["printings"]
        self.assertEqual(printings[0], self.old)

    def test_edit_page_picks_the_version_from_pictures(self):
        mine = self.own(self.bolt, qty=1, location="Box")
        url = reverse("collection:copy_edit", args=[mine.pk])
        page = self.client.get(url)
        self.assertContains(page, "Change version")
        self.assertContains(page, 'data-pick="%s"' % OLD_BOLT)
        self.assertContains(page, '<dialog class="vpickbox"')
        self.assertNotContains(page, "<select name=\"printing\"")
        self.client.post(url, {"printing": OLD_BOLT, "quantity": 1, "condition": mine.condition, "finish": "nonfoil",
                               "language": mine.language, "location": "Box"})
        self.assertEqual(OwnedCopy.objects.get(owner=self.user, printing__card=self.bolt).printing_id, self.old.pk)
