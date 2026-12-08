"""Ask the AI helper about a deck, or about the whole collection."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import escape
from django.views.decorators.http import require_POST

from . import ai, decklist
from .models import AiQuestion, Deck

SHOWN = 20


def _deck(request, pk):
    return get_object_or_404(Deck.objects.select_related("format"), pk=pk, owner=request.user) if pk else None


def ask_page(request, pk=None):
    deck = _deck(request, pk)
    questions = list(AiQuestion.objects.filter(owner=request.user, deck=deck)[:SHOWN])
    names = decklist.card_name_index()

    def link_card(name):
        card_id = names.get(name.lower()) or names.get(name.lower().split(" // ")[0])
        if not card_id:
            return f"<b>{escape(name)}</b>"
        url = reverse("cards:detail", args=[card_id])
        return f'<a href="{url}" data-panel="{url}panel/">{escape(name)}</a>'

    for q in questions:
        q.html = ai.render(q.answer, link_card) if q.status == AiQuestion.Status.DONE else ""
    return render(request, "decks/ask.html", {
        "deck": deck,
        "questions": questions,
        "pending": any(q.status == AiQuestion.Status.PENDING for q in questions),
        "backends": ai.backends(),
        "suggestions": SUGGESTIONS_DECK if deck else SUGGESTIONS_COLLECTION,
    })


SUGGESTIONS_DECK = [
    "What are this deck's three biggest weaknesses, and which cards I own fix them?",
    "Suggest 10 cuts and 10 adds from my cards to make it more focused.",
    "How does this deck win, and how should I mulligan?",
    "Is the mana base right for these colors?",
]
SUGGESTIONS_COLLECTION = [
    "Which commander could I build around with the cards I'm not using?",
    "Which of my decks would gain most from my spare cards?",
]


@require_POST
def ask_post(request, pk=None):
    deck = _deck(request, pk)
    back = redirect("decks:ask", pk=deck.pk) if deck else redirect("collection:ask")
    text = request.POST.get("question", "").strip()[:2000]
    available = dict(ai.backends())
    backend = request.POST.get("backend") or next(iter(available), "")
    if not text:
        messages.error(request, "Type a question.")
        return back
    if backend not in available:
        messages.error(request, "No AI is set up on this computer yet. See the note on this page.")
        return back
    if AiQuestion.objects.filter(owner=request.user, status=AiQuestion.Status.PENDING).exists():
        messages.info(request, "One question at a time: wait for the answer that's coming.")
        return back
    question = AiQuestion.objects.create(owner=request.user, deck=deck, question=text)
    ai.start(question, backend)
    return back


@require_POST
def ask_delete(request, question_pk):
    q = get_object_or_404(AiQuestion, pk=question_pk, owner=request.user)
    deck_pk = q.deck_id
    q.delete()
    return redirect("decks:ask", pk=deck_pk) if deck_pk else redirect("collection:ask")
