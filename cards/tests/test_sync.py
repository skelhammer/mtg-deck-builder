import tempfile
from decimal import Decimal
from pathlib import Path

import httpx
from django.test import TestCase, override_settings

from cards.models import Card, CardTag, OracleTag, Printing, SyncLog
from cards.scryfall import ScryfallClient, ScryfallError
from cards.sync import SOURCE, run_sync

from . import factories as f


def bulk_transport(versions=None, fail_download=False):
    """A fake Scryfall serving the bulk index and three tiny bulk files."""
    versions = versions or {}
    files = {
        "oracle_cards": f.gz_bytes(f.oracle_cards()),
        "default_cards": f.gz_bytes(f.default_cards()),
        "oracle_tags": f.gz_bytes(f.oracle_tags()),
    }
    calls = []

    def handler(request):
        calls.append(str(request.url))
        assert request.headers["User-Agent"].startswith("mtg-deck-builder/")
        assert "@" not in request.headers["User-Agent"]  # never an email address
        if request.url.path == "/bulk-data":
            data = [
                {
                    "object": "bulk_data",
                    "type": t,
                    "name": t.replace("_", " ").title(),
                    "updated_at": versions.get(t, "2026-01-01T00:00:00+00:00"),
                    "jsonl_download_uri": f"https://data.scryfall.io/{t}/{t}.jsonl.gz",
                }
                for t in files
            ]
            return httpx.Response(200, json={"object": "list", "data": data})
        if request.url.host == "data.scryfall.io":
            if fail_download:
                return httpx.Response(503)
            name = request.url.path.split("/")[1]
            return httpx.Response(200, content=files[name], headers={"Content-Type": "application/gzip"})
        return httpx.Response(404)

    return httpx.MockTransport(handler), calls


class SyncTestBase(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override = override_settings(DATA_DIR=Path(self.tmp.name))
        override.enable()
        self.addCleanup(override.disable)

    def sync(self, force=False, **kwargs):
        transport, calls = bulk_transport(**kwargs)
        log = SyncLog.objects.create(source=SOURCE)
        with ScryfallClient(transport=transport) as client:
            run_sync(log, client=client, force=force)
        log.refresh_from_db()
        return log, calls


class RunSyncTests(SyncTestBase):
    def test_full_sync_loads_cards_printings_and_tags(self):
        log, _ = self.sync()
        self.assertEqual(log.status, SyncLog.Status.SUCCESS)
        names = set(Card.objects.values_list("name", flat=True))
        self.assertEqual(
            names,
            {"Test Bolt", "Test Rock", "Day Side // Night Side", "Testa, the Unifier", "Two Sided Reprint"},
        )
        self.assertIn("5 cards", log.message)
        self.assertEqual(log.source_versions["oracle_cards"], "2026-01-01T00:00:00+00:00")

    def test_tokens_and_arena_only_cards_are_skipped(self):
        self.sync()
        self.assertFalse(Card.objects.filter(name="Some Token").exists())
        self.assertFalse(Card.objects.filter(name="Arena Only Thing").exists())
        self.assertFalse(Printing.objects.filter(card__name="Arena Only Thing").exists())

    def test_card_fields(self):
        self.sync()
        rock = Card.objects.get(name="Test Rock")
        self.assertTrue(rock.is_game_changer)
        self.assertEqual(rock.color_identity, [])
        self.assertEqual(rock.mana_value, Decimal("2"))
        legend = Card.objects.get(name="Testa, the Unifier")
        self.assertEqual(legend.legality("commander"), "banned")
        self.assertEqual(legend.legality("pauper"), "not_legal")

    def test_double_faced_card_joins_faces(self):
        self.sync()
        dfc = Card.objects.get(name="Day Side // Night Side")
        self.assertEqual(dfc.mana_cost, "{2}{G}")
        self.assertEqual(dfc.oracle_text, "Day text.\n//\nNight text.")
        self.assertEqual(dfc.colors, ["G"])
        self.assertEqual(dfc.power, "2")
        self.assertEqual(len(dfc.card_faces), 2)
        self.assertEqual(dfc.default_printing.face_count, 2)
        self.assertTrue(dfc.default_printing.image_url("normal", 1).endswith("/night.jpg"))

    def test_reversible_card_uses_face_oracle_id(self):
        self.sync()
        card = Card.objects.get(pk=f.ORACLE_REVERSIBLE)
        self.assertEqual(card.mana_value, Decimal("2"))

    def test_printings_prices_and_first_release(self):
        log, _ = self.sync()
        bolt = Card.objects.get(name="Test Bolt")
        self.assertEqual(bolt.printings.count(), 2)
        self.assertEqual(str(bolt.first_released_at), "2009-05-01")
        old = bolt.printings.get(set_code="old")
        self.assertEqual(old.price_retail, Decimal("1.25"))
        self.assertIsNone(old.price_retail_foil)
        self.assertIsNotNone(old.prices_as_of)
        self.assertEqual(old.images[0].keys(), {"small", "normal", "large"})
        # The representative printing from the Oracle file wins.
        self.assertEqual(bolt.default_printing.set_code, "tst")

    def test_tags_hierarchy_and_unknown_cards(self):
        self.sync()
        self.assertEqual(OracleTag.objects.count(), 3)
        rock_tag = OracleTag.objects.get(slug="mana-rock")
        self.assertEqual(list(rock_tag.parents.values_list("slug", flat=True)), ["ramp"])
        # The tagging for an oracle id we do not have is dropped.
        self.assertEqual(CardTag.objects.filter(tag=rock_tag).count(), 1)
        self.assertEqual(OracleTag.objects.get(slug="ramp").description, "Mana acceleration.")

    def test_second_sync_with_same_files_is_skipped(self):
        self.sync()
        log, calls = self.sync()
        self.assertEqual(log.message, "Already up to date")
        self.assertEqual(len(calls), 1)  # just the index

    def test_force_reimports_and_is_idempotent(self):
        self.sync()
        self.sync(force=True)
        self.assertEqual(Card.objects.count(), 5)
        self.assertEqual(Printing.objects.count(), 6)
        self.assertEqual(CardTag.objects.count(), 3)

    def test_new_file_version_triggers_import(self):
        self.sync()
        log, calls = self.sync(versions={"default_cards": "2026-01-02T00:00:00+00:00"})
        self.assertNotEqual(log.message, "Already up to date")
        self.assertGreater(len(calls), 1)

    def test_failed_download_is_recorded(self):
        with self.assertRaises(ScryfallError):
            self.sync(fail_download=True)
        log = SyncLog.objects.get()
        self.assertEqual(log.status, SyncLog.Status.FAILED)
        self.assertIn("HTTP 503", log.message)
        self.assertIsNotNone(log.finished_at)


class ImageFetchTests(TestCase):
    def test_refuses_other_hosts(self):
        with ScryfallClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as client:
            with self.assertRaises(ScryfallError):
                client.fetch_image("https://evil.example.com/x.jpg")
