import json
import subprocess
from unittest import mock

from django.test import override_settings
from django.urls import reverse

from collection import ai
from collection.models import AiQuestion

from .test_decks import DeckTestBase


class AiTests(DeckTestBase):
    def test_deck_context_lists_cards_problems_and_owned_options(self):
        deck = self.deck("Ask me", self.bolt)
        self.own(self.rock)
        text = ai.deck_context(deck)
        self.assertIn("1 Test Bolt", text)
        self.assertIn("[not owned]", text)
        self.assertIn("Problem:", text)
        self.assertIn("Test Rock", text.split("could play")[1])

    def test_cli_runs_without_tools_or_api_keys(self):
        done = subprocess.CompletedProcess([], 0, stdout=json.dumps({"result": "Play more [[Test Rock]].", "is_error": False}), stderr="")
        with mock.patch.object(ai, "cli_path", return_value="claude"), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "secret"}), \
                mock.patch.object(ai.subprocess, "run", return_value=done) as run:
            self.assertEqual(ai.ask_cli("hello"), "Play more [[Test Rock]].")
        args, kwargs = run.call_args
        self.assertIn("--tools", args[0])
        self.assertEqual(args[0][args[0].index("--tools") + 1], "")
        self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
        self.assertEqual(kwargs["input"], "hello")

    def test_cli_error_is_reported(self):
        done = subprocess.CompletedProcess([], 1, stdout="", stderr="Not logged in\n")
        with mock.patch.object(ai, "cli_path", return_value="claude"), mock.patch.object(ai.subprocess, "run", return_value=done):
            with self.assertRaisesMessage(ai.AiUnavailable, "Not logged in"):
                ai.ask_cli("hi")

    def test_render_is_safe_and_links_cards(self):
        html = ai.render("### Plan\n- Add [[Test Rock]]\n- <script>x</script> **now**", lambda n: f"<a>{n}</a>")
        self.assertIn("<h3>Plan</h3>", html)
        self.assertIn("<li>Add <a>Test Rock</a></li>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("<b>now</b>", html)
        names = []
        ai.render("[[Teferi's Protection]]", lambda n: names.append(n) or "")
        self.assertEqual(names, ["Teferi's Protection"])

    def test_ask_page_flow(self):
        deck = self.deck("Ask me", self.bolt)
        with mock.patch.object(ai, "backends", return_value=[("cli", "Claude Code")]), \
                mock.patch.object(ai, "start", side_effect=lambda q, b: ai.run(q.pk, b)), \
                mock.patch.object(ai, "ask", return_value="Try [[Test Rock]]."):
            self.client.post(reverse("decks:ask_post", args=[deck.pk]), {"question": "What now?", "backend": "cli"})
        q = AiQuestion.objects.get()
        self.assertEqual((q.status, q.deck), ("done", deck))
        page = self.client.get(reverse("decks:ask", args=[deck.pk]))
        self.assertContains(page, f'href="{reverse("cards:detail", args=[self.rock.pk])}"')

    def test_no_backend_says_how_to_set_up(self):
        with mock.patch.object(ai, "backends", return_value=[]):
            page = self.client.get(reverse("collection:ask"))
            self.assertContains(page, "No AI is set up")
            self.client.post(reverse("collection:ask_post"), {"question": "Hi"})
        self.assertFalse(AiQuestion.objects.exists())

    def test_questions_are_private(self):
        theirs = self.deck("Theirs", self.bolt, user=self.other)
        self.assertEqual(self.client.get(reverse("decks:ask", args=[theirs.pk])).status_code, 404)
        q = AiQuestion.objects.create(owner=self.other, question="secret plan", status="done", answer="x")
        self.assertNotContains(self.client.get(reverse("collection:ask")), "secret plan")
        self.assertEqual(self.client.post(reverse("collection:ask_delete", args=[q.pk])).status_code, 404)
