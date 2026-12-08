"""Importer tests. CSVs are built in code from made-up cards; no real collection data."""

from django.contrib.auth import get_user_model

from cards.models import Printing
from cards.tests import factories as f
from cards.tests.test_sync import SyncTestBase
from collection import importing
from collection.models import Deck, DeckSlot, ImportAlias, ImportBatch, OwnedCopy

HEADER = (
    "Binder Name,Binder Type,Name,Set code,Set name,Collector number,Foil,Rarity,Quantity,ManaBox ID,"
    "Scryfall ID,Purchase price,Misprint,Altered,Signed,Condition,Language,Proxy,Purchase price currency,Added"
)


def manabox_row(binder, name, set_code="tst", number="", qty=1, foil="normal", condition="near_mint",
                scryfall_id="", binder_type="binder", proxy="false", language="en", added="2026-01-01T10:00:00.000Z"):
    cells = [binder, binder_type, name, set_code, "Test Set", number, foil, "common", str(qty), "1", scryfall_id,
             "0.5", "false", "false", "false", condition, language, proxy, "USD", added]
    return ",".join(f'"{c}"' if "," in c else c for c in cells)


def csv_bytes(*rows, header=HEADER):
    return ("\n".join([header, *rows]) + "\n").encode("utf-8")


class ImportTestBase(SyncTestBase):
    def setUp(self):
        super().setUp()
        self.sync()
        self.user = get_user_model().objects.create_user("player", password="not-a-real-password-1")
        self.bolt_old = str(Printing.objects.get(card_id=f.ORACLE_BOLT, set_code="old").pk)

    def batch(self, data):
        rows, has_binders = importing.parse_csv(data)
        importing.match_rows(rows, self.user)
        return ImportBatch.objects.create(
            owner=self.user, filename="test.csv", has_binders=has_binders, rows=importing.rows_to_json(rows)
        )

    def run_import(self, data, **kwargs):
        batch = self.batch(data)
        plan = importing.build_plan(batch, scope=kwargs.pop("scope", None), location=kwargs.pop("location", ""),
                                    fixups=kwargs.get("fixups"))
        importing.apply_plan(batch, plan, **kwargs)
        return plan

    def owned(self):
        return {
            (c.printing.card.name, c.printing.set_code, c.condition, c.finish, c.location): c.quantity
            for c in OwnedCopy.objects.filter(owner=self.user).select_related("printing__card")
        }


class ParseTests(ImportTestBase):
    def test_manabox_header_and_values(self):
        rows, has_binders = importing.parse_csv(csv_bytes(
            manabox_row("Rares", "Test Bolt", qty=3, foil="foil", condition="lightly_played", language="Japanese"),
            manabox_row("Wants", "Test Rock", binder_type="list"),
            manabox_row("Deck A", "Test Rock", proxy="true"),
        ))
        self.assertTrue(has_binders)
        bolt, wish, proxy = rows
        self.assertEqual((bolt.quantity, bolt.finish, bolt.condition, bolt.language, bolt.binder), (3, "foil", "LP", "ja", "Rares"))
        self.assertFalse(wish.owned)
        self.assertTrue(proxy.proxy)

    def test_other_header_spellings_semicolons_and_bom(self):
        data = "﻿Card Name;Edition Code;Card Number;Count;Finish;Condition\nTest Bolt;OLD;1;2;Etched;Near Mint\n"
        rows, has_binders = importing.parse_csv(data.encode("utf-8"))
        self.assertFalse(has_binders)
        self.assertEqual((rows[0].name, rows[0].set_code, rows[0].quantity, rows[0].finish, rows[0].condition),
                         ("Test Bolt", "old", 2, "etched", "NM"))

    def test_quoted_names_with_commas(self):
        rows, _ = importing.parse_csv(csv_bytes(manabox_row("B", "Testa, the Unifier")))
        self.assertEqual(rows[0].name, "Testa, the Unifier")

    def test_cp1252_fallback(self):
        rows, _ = importing.parse_csv("Name,Quantity\nJötun Test,1\n".encode("cp1252"))
        self.assertEqual(rows[0].name, "Jötun Test")

    def test_bad_files(self):
        for data, message in [
            (b"", "empty"),
            (b"Foo,Bar\n1,2\n", "card name column"),
            (HEADER.encode(), "no cards"),
        ]:
            with self.subTest(message=message), self.assertRaisesMessage(importing.ImportFileError, message):
                importing.parse_csv(data)


class MatchTests(ImportTestBase):
    def test_match_order(self):
        rows = importing.match_rows([
            importing.ImportRow(1, "whatever", scryfall_id=self.bolt_old),
            importing.ImportRow(2, "Test Bolt", set_code="old", collector_number="1"),
            importing.ImportRow(3, "Test Bolt", set_code="old", collector_number="999"),  # wrong number, right set
            importing.ImportRow(4, "Day Side", set_code="zzz"),  # front face of a double-faced card
            importing.ImportRow(5, "Test Boltt"),
        ], self.user)
        self.assertEqual([r.matched_by for r in rows], ["scryfall_id", "set_number", "set_name", "name", ""])
        self.assertEqual(rows[1].printing_id, self.bolt_old)
        self.assertEqual(rows[2].printing_id, self.bolt_old)
        self.assertEqual(rows[3].card_id, f.ORACLE_DFC)
        self.assertIn("Test Bolt", rows[4].candidates[0]["label"])

    def test_set_name_without_code(self):
        rows, _ = importing.parse_csv(b"Name,Set name\nTest Bolt,Old Set\n")
        importing.match_rows(rows, self.user)
        self.assertEqual(rows[0].printing_id, self.bolt_old)


class PlanAndApplyTests(ImportTestBase):
    def test_first_import_then_identical_reimport_changes_nothing(self):
        data = csv_bytes(
            manabox_row("Rares", "Test Bolt", set_code="old", qty=2),
            manabox_row("Rares", "Test Bolt", set_code="old", qty=1),  # duplicate rows add up
            manabox_row("Rares", "Test Rock", qty=1, foil="foil"),
        )
        plan = self.run_import(data)
        self.assertEqual(len(plan.added), 2)
        self.assertEqual(self.owned(), {
            ("Test Bolt", "old", "NM", "nonfoil", "Rares"): 3,
            ("Test Rock", "tst", "NM", "foil", "Rares"): 1,
        })
        plan = importing.build_plan(self.batch(data))
        self.assertEqual(plan.scope, importing.SCOPE_NEW)  # after a first import, only new scans count
        self.assertFalse(plan.has_changes)
        self.assertEqual(plan.older, 3)  # every row of the file was imported before
        plan = importing.build_plan(self.batch(data), scope=importing.SCOPE_FULL)
        self.assertFalse(plan.has_changes)
        self.assertEqual(plan.unchanged, 2)

    def test_quantity_change_and_full_collection_removal(self):
        self.run_import(csv_bytes(
            manabox_row("Rares", "Test Bolt", set_code="old", qty=2),
            manabox_row("Box", "Test Rock", qty=1),
        ))
        plan = importing.build_plan(self.batch(csv_bytes(manabox_row("Rares", "Test Bolt", set_code="old", qty=4))),
                                    scope=importing.SCOPE_FULL)
        self.assertEqual([(i.old_quantity, i.new_quantity) for i in plan.changed], [(2, 4)])
        self.assertEqual(len(plan.removed), 1)
        # Not removed unless confirmed.
        self.run_import(csv_bytes(manabox_row("Rares", "Test Bolt", set_code="old", qty=4)), scope=importing.SCOPE_FULL, remove=False)
        self.assertEqual(len(self.owned()), 2)
        self.run_import(csv_bytes(manabox_row("Rares", "Test Bolt", set_code="old", qty=4)), scope=importing.SCOPE_FULL, remove=True)
        self.assertEqual(self.owned(), {("Test Bolt", "old", "NM", "nonfoil", "Rares"): 4})

    def test_binder_scope_leaves_other_binders_alone(self):
        self.run_import(csv_bytes(
            manabox_row("Rares", "Test Bolt", set_code="old"),
            manabox_row("Box", "Test Rock"),
        ))
        plan = importing.build_plan(self.batch(csv_bytes(manabox_row("Rares", "Test Rock"))), scope=importing.SCOPE_BINDERS)
        self.assertEqual(plan.scope, importing.SCOPE_BINDERS)
        self.assertEqual(len(plan.removed), 1)  # Test Bolt left the Rares binder
        self.assertEqual(len(plan.added), 1)
        self.run_import(csv_bytes(manabox_row("Rares", "Test Rock")))
        self.assertIn(("Test Rock", "tst", "NM", "nonfoil", "Box"), self.owned())

    def test_file_without_binders_uses_location(self):
        data = b"Name,Set code,Collector number,Quantity\nTest Bolt,old,1,2\n"
        self.run_import(data, location="Shoebox")
        self.assertEqual(self.owned(), {("Test Bolt", "old", "NM", "nonfoil", "Shoebox"): 2})

    def test_wishlist_and_proxies_are_not_owned(self):
        plan = self.run_import(csv_bytes(
            manabox_row("Wants", "Test Bolt", binder_type="list"),
            manabox_row("Deck A", "Test Rock", proxy="true"),
        ))
        self.assertEqual((plan.wishlist, plan.proxies), (1, 1))
        self.assertEqual(self.owned(), {})

    def test_unmatched_rows_are_listed_not_imported(self):
        plan = importing.build_plan(self.batch(csv_bytes(manabox_row("Rares", "Qwxzy Plorb", set_code="zzz"))))
        self.assertEqual(len(plan.unmatched), 1)
        self.assertEqual(plan.added, [])

    def test_fixups_are_applied_and_remembered(self):
        data = csv_bytes(manabox_row("Rares", "Bolt of Testing", set_code="zzz", number="7"))
        batch = self.batch(data)
        line = importing.rows_from_json(batch.rows)[0].line
        fixups = {line: self.bolt_old}
        plan = importing.build_plan(batch, fixups=fixups)
        importing.save_fixups(batch, fixups)
        importing.apply_plan(batch, plan, fixups=fixups)
        self.assertEqual(self.owned(), {("Test Bolt", "old", "NM", "nonfoil", "Rares"): 1})
        self.assertTrue(ImportAlias.objects.filter(owner=self.user, name="bolt of testing").exists())
        rows = importing.rows_from_json(self.batch(data).rows)
        self.assertEqual(rows[0].matched_by, "alias")


class BinderDeckTests(ImportTestBase):
    def deck_file(self, *extra):
        return csv_bytes(
            manabox_row("Testa Deck", "Testa, the Unifier", binder_type="deck"),
            manabox_row("Testa Deck", "Test Rock"),
            manabox_row("Testa Deck", "Day Side // Night Side", proxy="true"),
            *extra,
        )

    def test_binder_becomes_deck_and_reimport_updates_it(self):
        batch = self.batch(self.deck_file())
        info = importing.binder_summary(batch)
        self.assertEqual([(b.name, b.cards, b.looks_like_deck) for b in info], [("Testa Deck", 3, True)])
        plan = importing.build_plan(batch)
        importing.apply_plan(batch, plan, deck_binders={"Testa Deck": importing.default_format()})
        deck = Deck.objects.get(owner=self.user)
        self.assertEqual(deck.source_binder, "Testa Deck")
        slots = {s.card.name: s for s in deck.slots.select_related("card")}
        self.assertEqual(set(slots), {"Testa, the Unifier", "Test Rock", "Day Side // Night Side"})
        self.assertTrue(slots["Day Side // Night Side"].is_proxy)
        self.assertFalse(slots["Test Rock"].is_proxy)

        # The user makes Testa the commander; a re-import keeps that and drops removed cards.
        slots["Testa, the Unifier"].board = DeckSlot.Board.COMMANDER
        slots["Testa, the Unifier"].save()
        batch = self.batch(csv_bytes(
            manabox_row("Testa Deck", "Testa, the Unifier"),
            manabox_row("Testa Deck", "Test Bolt", set_code="old", qty=1),
        ))
        importing.apply_plan(batch, importing.build_plan(batch, scope=importing.SCOPE_BINDERS), deck_binders={"Testa Deck": importing.default_format()})
        deck.refresh_from_db()
        self.assertEqual(
            {(s.card.name, s.board) for s in deck.slots.select_related("card")},
            {("Testa, the Unifier", "commander"), ("Test Bolt", "main")},
        )
        self.assertEqual(Deck.objects.count(), 1)

    def test_deck_name_clash_gets_suffix(self):
        Deck.objects.create(owner=self.user, name="Testa Deck", format=importing.default_format())
        batch = self.batch(self.deck_file())
        importing.apply_plan(batch, importing.build_plan(batch), deck_binders={"Testa Deck": importing.default_format()})
        self.assertTrue(Deck.objects.filter(name="Testa Deck (2)", source_binder="Testa Deck").exists())
