import io
import json
import tarfile
import tempfile
from pathlib import Path

from django.urls import reverse

from cards.models import Precon, PreconCard
from cards.precons import import_precons
from cards.tests import factories as f
from collection.models import Deck, OwnedCopy

from .test_decks import DeckTestBase


def entry(card, count=1, foil=False):
    p = card.default_printing
    return {"name": card.name, "count": count, "isFoil": foil, "rarity": p.rarity, "types": [],
            "identifiers": {"scryfallOracleId": str(card.pk), "scryfallId": str(p.pk)}}


def archive(folder, decks):
    """A small MTGJSON-style AllDeckFiles.tar.xz with made-up decks."""
    path = Path(folder) / "AllDeckFiles.tar.xz"
    with tarfile.open(path, "w:xz") as tar:
        for file_name, data in decks.items():
            raw = json.dumps({"meta": {}, "data": data}).encode()
            info = tarfile.TarInfo(f"AllDeckFiles/{file_name}.json")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
    return path


class PreconTests(DeckTestBase):
    def setUp(self):
        super().setUp()
        decks = {
            "TestaTyrants_TST": {
                "name": "Testa Tyrants", "code": "TST", "type": "Commander Deck", "releaseDate": "2024-05-01",
                "commander": [entry(self.legend, foil=True)],
                "mainBoard": [entry(self.bolt, 2), entry(self.rock)], "sideBoard": [],
            },
            "Unknowns_TST": {  # no card we know: skipped
                "name": "Unknowns", "code": "TST", "type": "Theme Deck", "releaseDate": "2001-01-01",
                "mainBoard": [{"name": "Nope", "count": 1, "identifiers": {"scryfallOracleId": "00000000-0000-0000-0000-000000000000"}}],
            },
        }
        with tempfile.TemporaryDirectory() as folder:
            self.count = import_precons(archive(folder, decks))

    def test_import_keeps_known_decks_and_foils(self):
        self.assertEqual(self.count, 1)
        precon = Precon.objects.get()
        self.assertEqual((precon.name, precon.kind, precon.card_count, precon.unique_cards), ("Testa Tyrants", "Commander Deck", 4, 3))
        self.assertEqual(precon.cover_id, self.legend.default_printing.pk)
        self.assertEqual(PreconCard.objects.get(board="commander").finish, "foil")

    def test_explore_lists_searches_and_counts_what_you_own(self):
        self.own(self.bolt, 2)
        page = self.client.get(reverse("decks:explore"))
        self.assertContains(page, "Testa Tyrants")
        self.assertContains(page, "you own 1 of 3")
        page = self.client.get(reverse("decks:explore"), {"q": self.rock.name})
        self.assertContains(page, "Testa Tyrants")
        page = self.client.get(reverse("decks:explore"), {"q": "no such deck"})
        self.assertContains(page, "No precon matches")
        page = self.client.get(reverse("decks:explore"), {"sort": "owned", "kind": "Commander Deck"})
        self.assertContains(page, "Testa Tyrants")

    def test_precon_page_shows_cards_and_missing(self):
        page = self.client.get(reverse("decks:precon", args=["TestaTyrants_TST"]))
        self.assertContains(page, self.legend.name)
        self.assertContains(page, 'data-foil="foil"')
        self.assertContains(page, "4 missing")

    def test_copy_to_my_decks(self):
        r = self.client.post(reverse("decks:precon_copy", args=["TestaTyrants_TST"]))
        deck = Deck.objects.get(owner=self.user, name="Testa Tyrants")
        self.assertRedirects(r, reverse("decks:view", args=[deck.pk]), fetch_redirect_response=False)
        self.assertEqual(deck.format.slug, "commander")
        self.assertEqual(deck.slots.get(board="commander").finish, "foil")
        self.assertEqual(deck.slots.get(card=self.bolt).quantity, 2)
        self.client.post(reverse("decks:precon_copy", args=["TestaTyrants_TST"]))
        self.assertTrue(Deck.objects.filter(owner=self.user, name="Testa Tyrants (2)").exists())

    def test_i_own_it_adds_a_binder(self):
        self.client.post(reverse("decks:precon_own", args=["TestaTyrants_TST"]))
        copies = OwnedCopy.objects.filter(owner=self.user, location="Testa Tyrants")
        self.assertEqual(sum(c.quantity for c in copies), 4)
        self.assertEqual(copies.get(printing__card=self.legend).finish, "foil")
        # A deck copied afterwards uses that binder.
        self.client.post(reverse("decks:precon_copy", args=["TestaTyrants_TST"]))
        self.assertEqual(Deck.objects.get(owner=self.user, name="Testa Tyrants").source_binder, "Testa Tyrants")
