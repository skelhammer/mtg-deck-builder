"""Sharing a deck: a read-only page anyone with the link can open (no login), and the shared
decks of other players on this server, shown on Explore and copyable to your own decks."""

import uuid
from collections import OrderedDict

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import deck_page
from .deck_views import _get_deck, deck_charts, deck_identity, deck_text, grouped_slots
from .models import Deck, DeckSlot


@require_POST
def deck_share(request, pk):
    deck = _get_deck(request, pk)
    if request.POST.get("share") == "on":
        if not deck.share_token:
            deck.share_token = uuid.uuid4()
            deck.save(update_fields=["share_token"])
        messages.success(request, "Sharing is on: anyone with the link can see this deck (not your collection).")
    else:
        deck.share_token = None
        deck.save(update_fields=["share_token"])
        messages.success(request, "Sharing is off. The old link no longer works.")
    return redirect(reverse("decks:view", args=[deck.pk]) + "#info")


@login_not_required
def shared_deck(request, token):
    deck = get_object_or_404(Deck.objects.select_related("format", "owner"), share_token=token)
    groups = grouped_slots(deck)
    for slots in groups.values():
        for s in slots:
            s.foil = s.finish if s.finish != "nonfoil" else ""
    shown = deck_page.regroup(groups, "type", "mv")
    candidates = groups.get("Commander") or [s for g in groups.values() for s in g if not s.is_land]
    best = max((s for s in candidates if s.printing), key=lambda s: s.price or 0, default=None)
    cover = best.printing if best else None
    return render(request, "decks/shared.html", {
        "deck": deck, "shown": shown, "cover": cover, "identity": deck_identity(deck),
        "charts": deck_charts(groups), "prices": deck_page.deck_prices(groups), "text": deck_text(groups),
        "total": sum(s.quantity for name, g in groups.items() if name != "Sideboard" for s in g),
        "mine": request.user.is_authenticated and request.user.pk == deck.owner_id,
        "url": request.build_absolute_uri(),
    })


@require_POST
def shared_copy(request, token):
    """Copy a shared deck into your own decks."""
    deck = get_object_or_404(Deck.objects.select_related("format"), share_token=token)
    name, n = deck.name[:190], 2
    candidate = name
    while Deck.objects.filter(owner=request.user, name=candidate).exists():
        candidate, n = f"{name} ({n})", n + 1
    with transaction.atomic():
        copy = Deck.objects.create(
            owner=request.user, name=candidate, format=deck.format, platform=deck.platform,
            target_bracket=deck.target_bracket, notes=f"Copied from {deck.owner.username}'s {deck.name}.",
        )
        DeckSlot.objects.bulk_create([
            DeckSlot(deck=copy, card_id=s.card_id, board=s.board, quantity=s.quantity, finish=s.finish,
                     preferred_printing_id=s.preferred_printing_id, tags=list(s.tags))
            for s in DeckSlot.all_objects.filter(deck=deck)
        ])
    messages.success(request, f"Copied {deck.name} to your decks.")
    return redirect("decks:view", pk=copy.pk)


def players_decks(user, q=""):
    """Decks other players on this server share, newest change first."""
    decks = (
        Deck.objects.filter(share_token__isnull=False).exclude(owner=user).select_related("owner", "format")
        .annotate(cards=Sum("slots__quantity", filter=~Q(slots__board=DeckSlot.Board.MAYBE)))
        .order_by("-updated_at")
    )
    if q:
        has_card = DeckSlot.objects.filter(card__name__icontains=q).values("deck")
        decks = decks.filter(Q(name__icontains=q) | Q(owner__username__icontains=q) | Q(pk__in=has_card))
    decks = list(decks[:200])
    cmd = OrderedDict()
    for s in DeckSlot.objects.filter(deck__in=decks, board=DeckSlot.Board.COMMANDER).select_related("card__default_printing"):
        cmd.setdefault(s.deck_id, []).append(s.card)
    for d in decks:
        d.commanders = cmd.get(d.pk, [])
    return decks
