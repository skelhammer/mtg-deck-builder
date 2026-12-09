from django.contrib.auth import get_user_model
from django.urls import reverse

from cards.models import Card, Printing
from cards.tests import factories as f
from cards.tests.test_sync import SyncTestBase
from collection import decklist, ownership
from collection.importing import default_format
from collection.models import Deck, DeckSlot, ImportBatch, OwnedCopy

from .test_importing import csv_bytes, manabox_row


class DeckTestBase(SyncTestBase):
    def setUp(self):
        super().setUp()
        self.sync()
        User = get_user_model()
        self.user = User.objects.create_user("player", password="not-a-real-password-1")
        self.other = User.objects.create_user("someone-else", password="not-a-real-password-2")
        self.client.force_login(self.user)
        self.commander = default_format()
        self.bolt = Card.objects.get(pk=f.ORACLE_BOLT)
        self.rock = Card.objects.get(pk=f.ORACLE_ROCK)
        self.legend = Card.objects.get(pk=f.ORACLE_LEGEND)

    def own(self, card, qty=1, user=None, **kwargs):
        return OwnedCopy.objects.create(owner=user or self.user, printing=card.default_printing, quantity=qty, **kwargs)

    def deck(self, name, *cards, user=None, **slot_kwargs):
        deck = Deck.objects.create(owner=user or self.user, name=name, format=self.commander)
        for card in cards:
            DeckSlot.objects.create(deck=deck, card=card, **slot_kwargs)
        return deck


class DecklistParseTests(DeckTestBase):
    def test_formats_and_sections(self):
        text = """
About
Name My Testa List

Commander
1 Testa, the Unifier

Deck
1x Test Bolt
2 Test Rock (TST) 2 *F*
Day Side
// a comment
1 Unknown Thingamajig
SB: 1 Two Sided Reprint

Sideboard
1 Test Bolt
"""
        lines = decklist.match_decklist(decklist.parse_decklist(text))
        got = [(i.name, i.quantity, i.board, i.set_code, i.collector_number, bool(i.card_id)) for i in lines]
        self.assertEqual(got, [
            ("Testa, the Unifier", 1, "commander", "", "", True),
            ("Test Bolt", 1, "main", "", "", True),
            ("Test Rock", 2, "main", "tst", "2", True),
            ("Day Side", 1, "main", "", "", True),
            ("Unknown Thingamajig", 1, "main", "", "", False),
            ("Two Sided Reprint", 1, "sideboard", "", "", True),
            ("Test Bolt", 1, "sideboard", "", "", True),
        ])
        self.assertEqual(lines[3].card_name, "Day Side // Night Side")

    def test_preferred_printing_prefers_named_then_owned(self):
        old = Printing.objects.get(card=self.bolt, set_code="old")
        OwnedCopy.objects.create(owner=self.user, printing=old, quantity=1)
        lines = decklist.match_decklist(decklist.parse_decklist("1 Test Bolt\n1 Test Rock (TST)"))
        chosen = decklist.preferred_printings(self.user, lines)
        self.assertEqual(chosen[str(self.bolt.pk)], str(old.pk))
        self.assertEqual(chosen[str(self.rock.pk)], str(self.rock.default_printing_id))


class OwnershipTests(DeckTestBase):
    def test_short_warning_names_decks(self):
        self.own(self.rock, qty=1)
        self.deck("Alpha", self.rock)
        self.deck("Beta", self.rock)
        short = ownership.overcommitted(self.user)
        self.assertEqual(len(short), 1)
        self.assertEqual(short[0].message(), "Test Rock: own 1, used in 2 decks (Alpha, Beta)")

    def test_copies_across_printings_add_up(self):
        old = Printing.objects.get(card=self.bolt, set_code="old")
        OwnedCopy.objects.create(owner=self.user, printing=old, quantity=1)
        self.own(self.bolt, qty=1)
        self.deck("Alpha", self.bolt)
        self.deck("Beta", self.bolt)
        self.assertEqual(ownership.overcommitted(self.user), [])

    def test_proxies_basics_and_other_users_dont_count(self):
        self.own(self.rock, qty=1)
        self.deck("Alpha", self.rock)
        self.deck("Beta", self.rock, is_proxy=True)
        self.deck("Theirs", self.rock, user=self.other)
        self.assertEqual(ownership.overcommitted(self.user), [])

    def test_not_owned_and_slot_statuses(self):
        self.own(self.rock, qty=1)
        deck = self.deck("Alpha", self.rock, self.bolt)
        self.deck("Beta", self.rock)
        self.assertEqual([u.name for u in ownership.not_owned(self.user)], ["Test Bolt"])
        statuses = {s.card.name: ownership.slot_statuses(deck)[s.pk] for s in deck.slots.select_related("card")}
        self.assertEqual(statuses["Test Bolt"].status, "missing")
        self.assertEqual(statuses["Test Rock"].status, "short")
        self.assertEqual(statuses["Test Rock"].other_decks, ["Beta"])


class DeckPageTests(DeckTestBase):
    def test_pages_require_login_and_ownership(self):
        theirs = self.deck("Theirs", self.rock, user=self.other)
        for name in ("decks:view", "decks:edit", "decks:settings", "decks:delete"):
            self.assertEqual(self.client.get(reverse(name, args=[theirs.pk])).status_code, 404, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("decks:list")).status_code, 302)

    def test_create_add_update_remove(self):
        response = self.client.post(reverse("decks:new"), {"name": "Testa", "format": self.commander.pk})
        deck = Deck.objects.get(name="Testa")
        self.assertRedirects(response, reverse("decks:edit", args=[deck.pk]))
        self.client.post(reverse("decks:slot_add", args=[deck.pk]), {"name": "testa, the unifier", "quantity": 1, "board": "commander"})
        self.client.post(reverse("decks:slot_add", args=[deck.pk]), {"name": "Test Rock", "quantity": 1, "board": "main"})
        self.client.post(reverse("decks:slot_add", args=[deck.pk]), {"name": "Test Rock", "quantity": 1, "board": "main"})
        rock = deck.slots.get(card=self.rock)
        self.assertEqual(rock.quantity, 2)
        response = self.client.post(reverse("decks:slot_add", args=[deck.pk]), {"name": "Tset Rock", "quantity": 1, "board": "main"}, follow=True)
        self.assertContains(response, "Did you mean")
        self.client.post(reverse("decks:slot_update", args=[deck.pk, rock.pk]), {f"s{rock.pk}-quantity": 1, f"s{rock.pk}-board": "main", f"s{rock.pk}-is_proxy": "on"})
        rock.refresh_from_db()
        self.assertEqual((rock.quantity, rock.is_proxy), (1, True))
        self.client.post(reverse("decks:slot_remove", args=[deck.pk, rock.pk]))
        self.assertFalse(deck.slots.filter(pk=rock.pk).exists())

    def test_view_and_edit_render(self):
        self.own(self.rock)
        deck = self.deck("Alpha", self.rock, self.bolt)
        DeckSlot.objects.create(deck=deck, card=self.legend, board="commander")
        response = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(response, "Commander")
        self.assertContains(response, "Artifact")
        self.assertContains(response, "not owned")
        self.assertContains(response, " st-missing")  # unowned cards are marked
        self.assertContains(response, 'id="deckText">Commander\n1 Testa, the Unifier\n\nDeck\n1 Test Bolt')  # the copyable list
        self.assertContains(response, 'data-hl="mv:')  # the mana curve
        self.assertContains(self.client.get(reverse("decks:edit", args=[deck.pk])), "Add a card")
        self.assertContains(self.client.get(reverse("decks:list")), "Alpha")

    def test_paste_creates_and_replaces(self):
        text = "Commander\n1 Testa, the Unifier\nDeck\n1 Test Bolt\n1 Nonsense Card Name"
        response = self.client.post(reverse("decks:paste"), {"text": text, "mode": "new", "name": "Pasted", "format": self.commander.pk, "action": "preview"})
        self.assertContains(response, "1 line not recognised")
        self.assertFalse(Deck.objects.filter(name="Pasted").exists())
        response = self.client.post(reverse("decks:paste"), {"text": text, "mode": "new", "name": "Pasted", "format": self.commander.pk, "action": "save"})
        deck = Deck.objects.get(name="Pasted")
        self.assertRedirects(response, reverse("decks:view", args=[deck.pk]))
        self.assertEqual({(s.card.name, s.board) for s in deck.slots.all()}, {("Testa, the Unifier", "commander"), ("Test Bolt", "main")})
        self.client.post(reverse("decks:paste"), {"text": "1 Test Rock", "mode": "replace", "deck": deck.pk, "action": "save"})
        self.assertEqual([s.card.name for s in deck.slots.all()], ["Test Rock"])

    def test_delete_keeps_collection(self):
        self.own(self.rock)
        deck = self.deck("Alpha", self.rock)
        self.client.post(reverse("decks:delete", args=[deck.pk]))
        self.assertFalse(Deck.objects.exists())
        self.assertEqual(OwnedCopy.objects.count(), 1)



class BinderDeckTests(DeckTestBase):
    def make(self, binder="Box"):
        return self.client.post(reverse("decks:from_binder"), {"binder": binder, "format": self.commander.pk})

    def test_make_deck_from_binder_then_update(self):
        self.own(self.legend, location="Box")
        self.own(self.rock, qty=2, finish="foil", location="Box")
        self.own(self.bolt, location="Elsewhere")
        response = self.make()
        deck = Deck.objects.get(source_binder="Box")
        self.assertRedirects(response, reverse("decks:view", args=[deck.pk]))
        slots = {s.card_id: s for s in deck.slots.all()}
        self.assertEqual(set(slots), {self.legend.pk, self.rock.pk})  # only that binder's cards
        self.assertEqual(slots[self.legend.pk].board, DeckSlot.Board.COMMANDER)  # the only possible commander
        self.assertEqual(slots[self.rock.pk].quantity, 2)
        self.assertEqual(slots[self.rock.pk].preferred_printing, self.rock.default_printing)  # the scanned version
        view = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(view, "st-owned foil")
        self.assertContains(view, "Update from collection")

        self.own(self.bolt, location="Box")
        OwnedCopy.objects.filter(location="Box", printing__card=self.rock).update(quantity=1)
        self.make()
        slots = {s.card_id: s for s in Deck.objects.get(pk=deck.pk).slots.all()}
        self.assertEqual(Deck.objects.count(), 1)  # updated, not duplicated
        self.assertEqual(slots[self.rock.pk].quantity, 1)
        self.assertIn(self.bolt.pk, slots)
        self.assertEqual(slots[self.legend.pk].board, DeckSlot.Board.COMMANDER)

    def test_binder_bar_on_collection_page(self):
        self.own(self.rock, location="Box")
        self.assertContains(self.client.get(reverse("collection:list"), {"location": "Box"}), "Make a deck</button>")
        self.make()
        self.assertContains(self.client.get(reverse("collection:list"), {"location": "Box"}), "Resync deck")

    def test_empty_or_unknown_binder(self):
        self.assertRedirects(self.make("Nowhere"), reverse("collection:list"))
        self.assertFalse(Deck.objects.exists())

    def test_pick_commander(self):
        deck = self.deck("Alpha", self.legend, self.rock)
        view = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(view, "Who's the commander?")
        slot = deck.slots.get(card=self.legend)
        self.client.post(reverse("decks:set_commander", args=[deck.pk]), {"slot": slot.pk})
        self.assertEqual(deck.slots.get(card=self.legend).board, DeckSlot.Board.COMMANDER)
        self.assertNotContains(self.client.get(reverse("decks:view", args=[deck.pk])), "Who's the commander?")
        other = self.deck("Theirs", self.legend, user=self.other)
        response = self.client.post(reverse("decks:set_commander", args=[other.pk]), {"slot": other.slots.get().pk})
        self.assertEqual(response.status_code, 404)

class CollectionPageTests(DeckTestBase):
    def test_list_filters_and_totals(self):
        self.own(self.rock, qty=2, location="Box")
        self.own(self.bolt, qty=1, finish="foil", location="Binder")
        response = self.client.get(reverse("collection:list"))
        self.assertContains(response, "Test Rock")
        self.assertContains(response, "$3.00")  # 2 x 0.50 + 1 foil x 2.00
        response = self.client.get(reverse("collection:list"), {"location": "Box"})
        self.assertContains(response, "Test Rock")
        self.assertNotContains(response, "Test Bolt</a>")
        self.deck("Alpha", self.rock)
        response = self.client.get(reverse("collection:list"), {"spare": "1"})
        self.assertNotContains(response, "Test Rock</a>")

    def test_binders_and_picture_view(self):
        self.own(self.rock, qty=2, location="Box")
        self.own(self.bolt, qty=1, finish="foil", location="Binder")
        response = self.client.get(reverse("collection:list"))
        binders = response.context["binders"]
        self.assertEqual([b["name"] for b in binders], ["Binder", "Box"])  # most valuable first
        self.assertEqual([b["cards"] for b in binders], [1, 2])
        self.assertContains(response, 'class="binder"', count=2)
        self.assertContains(response, "conic-gradient(")
        filtered = self.client.get(reverse("collection:list"), {"location": "Box"})
        self.assertEqual(filtered.context["binders"], [])  # a filtered view drops the binder tiles
        self.assertContains(filtered, "Whole collection")
        grid = self.client.get(reverse("collection:list"), {"view": "grid"})
        self.assertContains(grid, 'class="cardgrid"')
        self.assertContains(grid, 'class="ptag pt-mid foil"')

    def test_other_users_copies_are_hidden(self):
        theirs = self.own(self.rock, user=self.other)
        self.assertNotContains(self.client.get(reverse("collection:list")), "Test Rock</a>")
        self.assertEqual(self.client.get(reverse("collection:copy_edit", args=[theirs.pk])).status_code, 404)

    def test_edit_merge_and_remove(self):
        a = self.own(self.rock, qty=1, location="Box")
        b = self.own(self.rock, qty=2, location="Binder")
        self.client.post(reverse("collection:copy_edit", args=[a.pk]), {"quantity": 1, "condition": "NM", "finish": "nonfoil", "language": "en", "location": "Binder"})
        self.assertEqual(OwnedCopy.objects.get().quantity, 3)
        self.client.post(reverse("collection:copy_edit", args=[b.pk]), {"quantity": 0, "condition": "NM", "finish": "nonfoil", "language": "en", "location": "Binder"})
        self.assertFalse(OwnedCopy.objects.exists())

    def test_add_from_card_page(self):
        self.client.post(reverse("collection:copy_add", args=[self.bolt.pk]), {"printing": self.bolt.default_printing_id, "quantity": 2, "condition": "LP", "finish": "nonfoil", "location": ""})
        self.client.post(reverse("collection:copy_add", args=[self.bolt.pk]), {"printing": self.bolt.default_printing_id, "quantity": 1, "condition": "LP", "finish": "nonfoil", "location": ""})
        self.assertEqual(OwnedCopy.objects.get().quantity, 3)
        self.assertContains(self.client.get(reverse("cards:detail", args=[self.bolt.pk])), "Add to collection")

    def test_upload_preview_apply_flow(self):
        data = csv_bytes(
            manabox_row("Testa Deck", "Testa, the Unifier", binder_type="deck"),
            manabox_row("Testa Deck", "Test Rock"),
            manabox_row("Rares", "Qwxzy Plorb", set_code="zzz"),
        )
        from django.core.files.uploadedfile import SimpleUploadedFile

        response = self.client.post(reverse("collection:import"), {"file": SimpleUploadedFile("collection.csv", data, "text/csv")})
        batch = ImportBatch.objects.get()
        self.assertRedirects(response, reverse("collection:import_preview", args=[batch.pk]))
        response = self.client.get(reverse("collection:import_preview", args=[batch.pk]))
        self.assertContains(response, "Binders that are decks")
        self.assertContains(response, "Pick the right card")
        self.assertContains(response, 'name="deck_1" value="1" aria-label="Testa Deck is a deck" checked')
        response = self.client.post(
            reverse("collection:import_preview", args=[batch.pk]),
            {"scope": "binders", "remove": "1", "deck_1": "1", "format_1": self.commander.pk, f"fix_{4}": str(self.bolt.default_printing_id), "action": "apply"},
            follow=True,
        )
        self.assertContains(response, "Import complete")
        self.assertEqual(OwnedCopy.objects.filter(owner=self.user).count(), 3)
        self.assertTrue(Deck.objects.filter(source_binder="Testa Deck").exists())
        batch.refresh_from_db()
        self.assertEqual(batch.status, "applied")

    def test_bad_upload_shows_error(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        response = self.client.post(reverse("collection:import"), {"file": SimpleUploadedFile("x.csv", b"Foo,Bar\n1,2\n")})
        self.assertContains(response, "card name column")

    def test_cancel(self):
        batch = ImportBatch.objects.create(owner=self.user, rows=[])
        self.client.post(reverse("collection:import_cancel", args=[batch.pk]))
        batch.refresh_from_db()
        self.assertEqual(batch.status, "cancelled")

    def test_warnings_page_and_autocomplete(self):
        self.own(self.rock)
        self.deck("Alpha", self.rock)
        self.deck("Beta", self.rock)
        self.assertContains(self.client.get(reverse("collection:warnings")), "own 1, used 2 times")
        names = self.client.get(reverse("cards:autocomplete"), {"q": "test"}).json()["names"]
        self.assertEqual(names[:2], ["Test Rock", "Test Bolt"])  # more played first
        self.assertIn("Testa, the Unifier", names)


class BinderEditTests(DeckTestBase):
    """Organizing the collection here: binders, moving, steppers, adding cards, decks following their binder."""

    def post(self, name, data, *args):
        return self.client.post(reverse(name, args=args), data)

    def linked(self, binder="Box", *cards):
        for card in cards:
            self.own(card, location=binder)
        self.client.post(reverse("decks:from_binder"), {"binder": binder, "format": self.commander.pk})
        return Deck.objects.get(source_binder=binder)

    def counts(self, deck):
        return {(s.card.name, s.board): s.quantity for s in deck.slots.select_related("card")}

    def test_new_binder_page_and_add_cards(self):
        response = self.post("collection:binder_new", {"name": "  Trade   binder "})
        self.assertRedirects(response, reverse("collection:list") + "?location=Trade%20binder", fetch_redirect_response=False)
        page = self.client.get(reverse("collection:list"), {"location": "Trade binder"})
        self.assertContains(page, "This binder is empty")
        self.post("collection:binder_add", {"binder": "Trade binder", "name": "test bolt", "quantity": 2})
        self.post("collection:binder_add", {"binder": "Trade binder", "card": str(self.rock.pk), "quantity": 1, "foil": "1"})
        self.post("collection:binder_add", {"binder": "Trade binder", "name": "Test Bolt", "quantity": 1})
        rows = {(c.printing.card.name, c.finish): c.quantity for c in OwnedCopy.objects.filter(location="Trade binder")}
        self.assertEqual(rows, {("Test Bolt", "nonfoil"): 3, ("Test Rock", "foil"): 1})
        response = self.post("collection:binder_add", {"binder": "Trade binder", "name": "Definitely Not A Card"})
        self.assertEqual(OwnedCopy.objects.count(), 2)

    def test_steppers(self):
        copy = self.own(self.rock, qty=1, location="Box")
        self.post("collection:copy_step", {"delta": "1"}, copy.pk)
        copy.refresh_from_db()
        self.assertEqual(copy.quantity, 2)
        self.post("collection:copy_step", {"delta": "-1"}, copy.pk)
        self.post("collection:copy_step", {"delta": "-1"}, copy.pk)
        self.assertFalse(OwnedCopy.objects.exists())

    def test_rename_merges_and_keeps_deck_link(self):
        deck = self.linked("Box", self.rock)
        self.own(self.rock, location="Other")
        self.post("collection:binder_rename", {"binder": "Box", "name": "Shelf"})
        deck.refresh_from_db()
        self.assertEqual(deck.source_binder, "Shelf")
        self.post("collection:binder_rename", {"binder": "Other", "name": "Shelf"})  # merging into the deck's binder
        self.assertEqual(OwnedCopy.objects.get(location="Shelf").quantity, 2)
        self.assertEqual(self.counts(deck)[("Test Rock", "main")], 2)

    def test_moving_cards_in_and_out_of_a_deck_binder_updates_the_deck(self):
        deck = self.linked("Deckbox", self.legend, self.rock)
        bolt = self.own(self.bolt, qty=2, location="Binder")
        self.post("collection:copies_bulk", {"copy": [bolt.pk], "action": "move", "to": "Deckbox"})
        self.assertEqual(self.counts(deck)[("Test Bolt", "main")], 2)
        rock = OwnedCopy.objects.get(location="Deckbox", printing__card=self.rock)
        self.post("collection:copies_bulk", {"copy": [rock.pk], "action": "move", "to": "__new__", "to_new": "Spares"})
        self.assertNotIn(("Test Rock", "main"), self.counts(deck))
        self.assertTrue(OwnedCopy.objects.filter(location="Spares", printing__card=self.rock).exists())
        legend = OwnedCopy.objects.get(location="Deckbox", printing__card=self.legend)
        self.post("collection:copies_bulk", {"copy": [legend.pk], "action": "remove"})
        self.assertNotIn(("Testa, the Unifier", "commander"), self.counts(deck))  # gone from the box, gone from the deck

    def test_delete_binder_moves_or_removes(self):
        deck = self.linked("Box", self.rock)
        self.own(self.bolt, location="Old")
        self.post("collection:binder_delete", {"binder": "Old", "then": "move", "to": "-"})
        self.assertTrue(OwnedCopy.objects.filter(location="", printing__card=self.bolt).exists())
        self.post("collection:binder_delete", {"binder": "Box", "then": "remove"})
        deck.refresh_from_db()
        self.assertEqual(deck.source_binder, "")  # unlinked, but keeps its cards
        self.assertIn(("Test Rock", "main"), self.counts(deck))
        self.assertFalse(OwnedCopy.objects.filter(location="Box").exists())

    def test_edit_copy_version_and_binder(self):
        old = Printing.objects.filter(card=self.bolt).exclude(pk=self.bolt.default_printing_id).first()
        copy = self.own(self.bolt, qty=1, location="Box")
        self.post("collection:copy_edit", {"printing": old.pk, "quantity": 2, "condition": "LP", "finish": "foil", "language": "en", "location": "Shelf"}, copy.pk)
        moved = OwnedCopy.objects.get()
        self.assertEqual((moved.printing_id, moved.quantity, moved.condition, moved.finish, moved.location), (old.pk, 2, "LP", "foil", "Shelf"))

    def test_other_users_rows_are_off_limits(self):
        theirs = self.own(self.rock, user=self.other, location="Box")
        self.assertEqual(self.post("collection:copy_step", {"delta": "5"}, theirs.pk).status_code, 404)
        self.post("collection:copies_bulk", {"copy": [theirs.pk], "action": "remove"})
        self.post("collection:binder_rename", {"binder": "Box", "name": "Mine now"})
        theirs.refresh_from_db()
        self.assertEqual((theirs.quantity, theirs.location), (1, "Box"))

    def test_autocomplete_gives_ids_and_pictures(self):
        data = self.client.get(reverse("cards:autocomplete"), {"q": "test b"}).json()
        self.assertEqual(data["cards"][0]["name"], "Test Bolt")
        self.assertEqual(data["cards"][0]["id"], str(self.bolt.pk))
        self.assertIn("/small/", data["cards"][0]["img"])

    def test_deck_edit_page_steppers(self):
        deck = self.deck("Alpha", self.rock)
        slot = deck.slots.get()
        page = self.client.get(reverse("decks:edit", args=[deck.pk]))
        self.assertContains(page, 'class="stepper"')
        self.client.post(reverse("decks:slot_step", args=[deck.pk, slot.pk]), {"delta": "1"})
        slot.refresh_from_db()
        self.assertEqual(slot.quantity, 2)
        self.client.post(reverse("decks:slot_step", args=[deck.pk, slot.pk]), {"delta": "-2"})
        self.assertFalse(deck.slots.exists())


class NewScanImportTests(DeckTestBase):
    """After the first import, ManaBox files only add what was scanned since."""

    def upload(self, *rows):
        batch = ImportBatch.objects.create(owner=self.user, filename="t.csv", rows=[], has_binders=True)
        from collection import importing
        parsed, has_binders = importing.parse_csv(csv_bytes(*rows))
        importing.match_rows(parsed, self.user)
        batch.rows, batch.has_binders = importing.rows_to_json(parsed), has_binders
        batch.save()
        return importing, batch

    def test_new_scans_add_without_undoing_edits(self):
        importing, batch = self.upload(
            manabox_row("Deckbox", "Testa, the Unifier", binder_type="deck", added="2026-03-01T10:00:00Z"),
            manabox_row("Deckbox", "Test Rock", binder_type="deck", added="2026-03-01T10:00:00Z"),
        )
        importing.apply_plan(batch, importing.build_plan(batch), deck_binders={"Deckbox": self.commander})
        deck = Deck.objects.get(source_binder="Deckbox")
        OwnedCopy.objects.filter(printing__card=self.rock).update(location="Moved here")  # organized in the app

        importing, batch = self.upload(
            manabox_row("Deckbox", "Testa, the Unifier", binder_type="deck", added="2026-03-01T10:00:00Z"),
            manabox_row("Deckbox", "Test Rock", binder_type="deck", added="2026-03-01T10:00:00Z"),
            manabox_row("Deckbox", "Test Bolt", binder_type="deck", qty=2, added="2026-03-05T09:00:00Z"),
        )
        plan = importing.build_plan(batch)
        self.assertEqual(plan.scope, importing.SCOPE_NEW)
        self.assertEqual(plan.older, 2)
        self.assertFalse(plan.removed)
        importing.apply_plan(batch, plan, deck_binders={"Deckbox": self.commander})
        self.assertTrue(OwnedCopy.objects.filter(location="Moved here", printing__card=self.rock).exists())  # edit kept
        self.assertFalse(OwnedCopy.objects.filter(location="Deckbox", printing__card=self.rock).exists())
        self.assertEqual(OwnedCopy.objects.get(printing__card=self.bolt).quantity, 2)
        slots = {s.card.name: s.quantity for s in deck.slots.select_related("card")}
        self.assertEqual(slots.get("Test Bolt"), 2)  # the new scans joined the deck
        self.assertIn("Test Rock", slots)  # and nothing was taken out of it
        batch.refresh_from_db()
        self.assertEqual(batch.scanned_through.isoformat(), "2026-03-05T09:00:00+00:00")


class DeckFolderTests(DeckTestBase):
    def test_folders_group_the_deck_list(self):
        a = self.deck("Alpha", self.bolt)
        self.deck("Beta", self.rock)
        response = self.client.post(reverse("decks:settings", args=[a.pk]), {"name": "Alpha", "format": self.commander.pk, "folder": " Casual "})
        self.assertEqual(response.status_code, 302)
        a.refresh_from_db()
        self.assertEqual(a.folder, "Casual")
        page = self.client.get(reverse("decks:list"))
        groups = [r["group"] for r in page.context["rows"]]
        self.assertEqual(groups, ["Casual", self.commander.name])
        sidebar = self.client.get(reverse("decks:view", args=[a.pk])).context["sidebar"]
        self.assertEqual(list(sidebar), ["Casual", self.commander.name])


class DeckPageViewsTests(DeckTestBase):
    def test_grouping_sticks_and_info_shows_value_and_buy_list(self):
        deck = self.deck("Grouped", self.bolt, self.rock)
        page = self.client.get(reverse("decks:view", args=[deck.pk]) + "?group=own&sort=price")
        names = [g["name"] for g in page.context["shown"]]
        self.assertIn("Not owned", names)
        self.assertEqual(self.client.session["deck_group"], "own")
        again = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertEqual(again.context["group_by"], "own")
        self.assertContains(again, 'id="buyText"')
        self.assertContains(again, "TCGplayer Mass Entry")
        bad = self.client.get(reverse("decks:view", args=[deck.pk]) + "?group=nonsense")
        self.assertEqual(bad.context["group_by"], "type")

    def test_every_grouping_renders(self):
        deck = self.deck("Grouped", self.bolt, self.rock)
        for key in ("type", "mv", "color", "job", "own"):
            page = self.client.get(reverse("decks:view", args=[deck.pk]) + f"?group={key}")
            self.assertEqual(page.status_code, 200, key)
            self.assertTrue(page.context["shown"], key)

    def test_notes_link_cards_and_escape_html(self):
        deck = self.deck("Noted", self.bolt)
        deck.notes = "Plan: cast [[Test Bolt]] <script>x</script>"
        deck.save()
        page = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(page, ">Test Bolt</a>")
        self.assertNotContains(page, "<script>x</script>")


class DeckTokenTests(DeckTestBase):
    def test_stats_list_the_tokens_the_deck_makes(self):
        import uuid

        from cards.models import Token

        token = Token.objects.create(scryfall_id=uuid.uuid4(), name="Testling", type_line="Token Creature — Testling", power="1", toughness="1")
        self.bolt.tokens = [str(token.scryfall_id)]
        self.bolt.save()
        deck = self.deck("Makers", self.bolt, self.rock)
        page = self.client.get(reverse("decks:view", args=[deck.pk]))
        tokens = page.context["stats"]["tokens"]
        self.assertEqual([(t["token"].label, [c.name for c in t["makers"]]) for t in tokens], [("1/1 Testling", ["Test Bolt"])])
        self.assertContains(page, "1/1 Testling")


class DeckEditInPlaceTests(DeckTestBase):
    def test_changes_from_the_deck_page_return_to_it(self):
        deck = self.deck("Inline", self.bolt)
        slot = deck.slots.get()
        view = reverse("decks:view", args=[deck.pk])
        page = self.client.get(view)
        self.assertContains(page, "data-lock")
        self.assertContains(page, f'data-slot="{slot.pk}"')
        r = self.client.post(reverse("decks:slot_step", args=[deck.pk, slot.pk]), {"delta": "1", "next": "view"})
        self.assertRedirects(r, view, fetch_redirect_response=False)
        slot.refresh_from_db()
        self.assertEqual(slot.quantity, 2)
        r = self.client.post(reverse("decks:slot_add", args=[deck.pk]), {"name": self.rock.name, "quantity": "1", "board": "main", "next": "view"})
        self.assertRedirects(r, view, fetch_redirect_response=False)
        self.assertTrue(deck.slots.filter(card=self.rock).exists())
        r = self.client.post(reverse("decks:slot_remove", args=[deck.pk, slot.pk]), {"next": "view"})
        self.assertRedirects(r, view, fetch_redirect_response=False)
        # Without "next" the editor is still where changes land.
        other = deck.slots.get(card=self.rock)
        r = self.client.post(reverse("decks:slot_step", args=[deck.pk, other.pk]), {"delta": "1"})
        self.assertRedirects(r, reverse("decks:edit", args=[deck.pk]), fetch_redirect_response=False)

    def test_deck_list_has_a_search_box(self):
        self.deck("Alpha", self.bolt)
        self.deck("Beta", self.rock)
        page = self.client.get(reverse("decks:list"))
        self.assertContains(page, "Search decks")
        self.assertContains(page, 'data-find="alpha ')


class DeckFoilTests(DeckTestBase):
    def test_a_deck_card_marked_foil_shows_the_foil_look(self):
        deck = self.deck("Shiny", self.bolt)
        slot = deck.slots.get()
        page = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertNotContains(page, "foilfx")
        slot.finish = "etched"
        slot.save()
        page = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(page, 'data-foil="etched"')
        self.assertContains(page, "foilfx etched")


class TagsMaybeSelectTests(DeckTestBase):
    def test_tags_group_and_highlight(self):
        deck = self.deck("Tagged", self.bolt, self.rock)
        bolt = deck.slots.get(card=self.bolt)
        self.client.post(reverse("decks:slot_tags", args=[deck.pk, bolt.pk]), {"tags": " combo, Win con ,combo", "next": "view"})
        bolt.refresh_from_db()
        self.assertEqual(bolt.tags, ["combo", "Win con"])
        page = self.client.get(reverse("decks:view", args=[deck.pk]), {"group": "tag"})
        self.assertContains(page, 'data-tg="combo|Win con"')
        self.assertContains(page, 'data-hl="tag:combo"')
        self.assertContains(page, "No tag")

    def test_maybeboard_counts_for_nothing(self):
        deck = self.deck("Maybe", self.bolt)
        from collection.models import DeckSlot
        DeckSlot.objects.create(deck=deck, card=self.rock, board="maybe", quantity=2)
        self.assertEqual(deck.card_count(), 1)  # the maybeboard is left out
        self.assertEqual(DeckSlot.all_objects.filter(deck=deck).count(), 2)
        page = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(page, "Maybeboard")
        self.assertContains(page, self.rock.name)
        # Adding the same card to the maybeboard again adds to it.
        self.client.post(reverse("decks:slot_add", args=[deck.pk]), {"name": self.rock.name, "quantity": "1", "board": "maybe"})
        self.assertEqual(DeckSlot.all_objects.get(deck=deck, card=self.rock).quantity, 3)

    def test_pasted_maybeboard_section(self):
        lines = decklist.parse_decklist("Deck\n1 Lightning Bolt\nMaybeboard\n1 Sol Ring")
        boards = {l.name: l.board for l in lines}
        self.assertEqual(boards.get("Sol Ring"), "maybe")

    def test_bulk_move_tag_and_remove(self):
        deck = self.deck("Bulk", self.bolt, self.rock)
        ids = [str(s.pk) for s in deck.slots.all()]
        url = reverse("decks:slots_bulk", args=[deck.pk])
        self.client.post(url, {"slot": ids, "action": "tag", "tag": "cut first", "next": "view"})
        self.assertEqual({tuple(s.tags) for s in deck.slots.all()}, {("cut first",)})
        r = self.client.post(url, {"slot": ids[:1], "action": "board:maybe", "next": "view"})
        self.assertRedirects(r, reverse("decks:view", args=[deck.pk]), fetch_redirect_response=False)
        self.assertEqual(deck.slots.count(), 1)
        self.client.post(url, {"slot": ids, "action": "untag", "tag": "Cut First"})
        self.assertFalse(any(s.tags for s in DeckSlot_all(deck)))
        self.client.post(url, {"slot": ids, "action": "remove"})
        self.assertEqual(DeckSlot_all(deck).count(), 0)

    def test_bulk_ignores_other_peoples_cards(self):
        mine = self.deck("Mine", self.bolt)
        theirs = self.deck("Theirs", self.rock, user=self.other)
        slot = theirs.slots.get()
        self.client.post(reverse("decks:slots_bulk", args=[mine.pk]), {"slot": [slot.pk], "action": "remove"})
        self.assertTrue(theirs.slots.filter(pk=slot.pk).exists())


def DeckSlot_all(deck):
    from collection.models import DeckSlot
    return DeckSlot.all_objects.filter(deck=deck)


class DeckFilterDataTests(DeckTestBase):
    def test_cards_carry_what_the_filters_need(self):
        deck = self.deck("Filters", self.bolt)
        page = self.client.get(reverse("decks:view", args=[deck.pk]))
        self.assertContains(page, "data-filters-toggle")
        self.assertContains(page, 'data-tl="')
        self.assertContains(page, 'data-text="')
        self.assertContains(page, 'data-mvn="')
        self.assertContains(page, 'data-artist="')


class PlaytesterTests(DeckTestBase):
    def test_play_page_has_the_deck(self):
        deck = self.deck("Goldfish", self.bolt, self.rock)
        page = self.client.get(reverse("decks:play", args=[deck.pk]))
        self.assertContains(page, 'id="playCards"')
        self.assertContains(page, self.bolt.name)
        self.assertContains(page, 'data-life="40"')
        self.assertContains(self.client.get(reverse("decks:view", args=[deck.pk])), reverse("decks:play", args=[deck.pk]))

    def test_play_page_is_private(self):
        theirs = self.deck("Theirs", self.rock, user=self.other)
        self.assertEqual(self.client.get(reverse("decks:play", args=[theirs.pk])).status_code, 404)


class MaybeboardCountTests(DeckTestBase):
    def test_deck_list_counts_leave_out_the_maybeboard(self):
        from collection.models import DeckSlot
        deck = self.deck("Counted", self.bolt)
        DeckSlot.objects.create(deck=deck, card=self.rock, board="maybe", quantity=5)
        page = self.client.get(reverse("decks:list"))
        self.assertContains(page, "1 cards")
        self.assertNotContains(page, "6 cards")
