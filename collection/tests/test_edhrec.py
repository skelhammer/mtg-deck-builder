import tempfile
import time
from pathlib import Path
from unittest import mock

import httpx
from django.test import override_settings
from django.urls import reverse

from collection import edhrec
from collection.models import DeckSlot

from .test_decks import DeckTestBase

PAGE = {"container": {"json_dict": {"cardlists": [
    {"header": "Top Cards", "cardviews": [
        {"name": "Test Rock", "num_decks": 900, "potential_decks": 1000, "synergy": 0.1},
        {"name": "Test Bolt", "num_decks": 500, "potential_decks": 1000, "synergy": 0.0},
        {"name": "Not A Real Card", "num_decks": 10, "potential_decks": 1000},
    ]},
]}}}


class EdhrecTests(DeckTestBase):
    def test_slug(self):
        self.assertEqual(edhrec.slug(["Atraxa, Praetors' Voice"]), "atraxa-praetors-voice")
        self.assertEqual(edhrec.slug(["Tymna the Weaver", "Kraum, Ludevic's Opus"]), "kraum-ludevics-opus-tymna-the-weaver")
        self.assertEqual(edhrec.slug(["Day Side // Night Side"]), "day-side")

    def test_fetch_caches_and_falls_back(self):
        calls = []

        def handler(request):
            calls.append(str(request.url))
            return httpx.Response(200, json=PAGE)

        with tempfile.TemporaryDirectory() as tmp, override_settings(DATA_DIR=Path(tmp)):
            data, _ = edhrec.fetch(["Testa, the Unifier"], transport=httpx.MockTransport(handler))
            self.assertEqual(calls, ["https://json.edhrec.com/pages/commanders/testa-the-unifier.json"])
            edhrec.fetch(["Testa, the Unifier"], transport=httpx.MockTransport(handler))
            self.assertEqual(len(calls), 1)  # cached
            failing = httpx.MockTransport(lambda r: httpx.Response(503))
            data, _ = edhrec.fetch(["Testa, the Unifier"], transport=failing, refresh=True)
            self.assertEqual(data, PAGE)  # an old copy when the site is down
            with self.assertRaises(edhrec.LookupFailed):
                edhrec.fetch(["Someone Else"], transport=failing)

    def test_page_marks_owned_and_in_deck(self):
        deck = self.deck("Pop", self.bolt)
        DeckSlot.objects.create(deck=deck, card=self.legend, board=DeckSlot.Board.COMMANDER)
        self.own(self.rock)
        with mock.patch("collection.edhrec.fetch", return_value=(PAGE, time.time())):
            response = self.client.get(reverse("decks:popular", args=[deck.pk]), {"show": "all"})
        self.assertEqual([r["name"] for r in response.context["owned_missing"]], ["Test Rock"])
        rows = response.context["lists"][0][1]
        self.assertEqual([(r["name"], r["share"], r["owned"], r["in_deck"]) for r in rows], [
            ("Test Rock", 90, 1, False), ("Test Bolt", 50, 0, True), ("Not A Real Card", 1, 0, False)])
        with mock.patch("collection.edhrec.fetch", return_value=(PAGE, time.time())):
            missing = self.client.get(reverse("decks:popular", args=[deck.pk]))
        self.assertNotIn("Test Bolt", [r["name"] for r in missing.context["lists"][0][1]])

    def test_offline_message(self):
        deck = self.deck("Offline")
        DeckSlot.objects.create(deck=deck, card=self.legend, board=DeckSlot.Board.COMMANDER)
        with mock.patch("collection.edhrec.fetch", side_effect=edhrec.LookupFailed("down")):
            self.assertContains(self.client.get(reverse("decks:popular", args=[deck.pk])), "reach EDHREC")
