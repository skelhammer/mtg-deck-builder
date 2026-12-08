"""Explore: every precon deck ever sold. Browse them, see what you own of one, copy one to your
decks, or add a precon you bought to your collection as a binder."""

from collections import OrderedDict
from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, ExpressionWrapper, F, FloatField, IntegerField, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cards.models import Precon, PreconCard

from . import binders as binder_ops
from . import ownership
from .deck_views import TYPE_ORDER, primary_type
from .models import Deck, DeckSlot, FormatProfile, OwnedCopy

SORTS = OrderedDict([("new", "Newest"), ("old", "Oldest"), ("name", "Name"), ("owned", "Most of it owned")])
PER_PAGE = 48


def _with_owned(precons, user):
    """Annotate how many of each precon's different cards the user owns."""
    mine = OwnedCopy.objects.filter(owner=user).values("printing__card_id")
    owned = (
        PreconCard.objects.filter(precon=OuterRef("pk"), card__in=mine)
        .values("precon").annotate(n=Count("card", distinct=True)).values("n")
    )
    return precons.annotate(owned=Coalesce(Subquery(owned, output_field=IntegerField()), 0))


def explore(request):
    q = request.GET.get("q", "").strip()
    shared_count = Deck.objects.filter(share_token__isnull=False).exclude(owner=request.user).count()
    if request.GET.get("tab") == "players":
        from .share_views import players_decks

        return render(request, "decks/explore.html", {
            "tab": "players", "q": q, "decks": players_decks(request.user, q), "shared_count": shared_count,
            "total": Precon.objects.count(),
        })
    kind = request.GET.get("kind", "")
    sort = request.GET.get("sort", "new")
    if sort not in SORTS:
        sort = "new"
    precons = Precon.objects.select_related("cover")
    if q:
        has_card = PreconCard.objects.filter(card__name__icontains=q).values("precon")
        precons = precons.filter(Q(name__icontains=q) | Q(set_code__iexact=q) | Q(pk__in=has_card))
    kinds = list(precons.order_by().values("kind").annotate(n=Count("pk")).order_by("-n", "kind"))
    if kind:
        precons = precons.filter(kind=kind)
    precons = _with_owned(precons, request.user)
    order = {"new": ["-released_at", "name"], "old": ["released_at", "name"], "name": ["name"]}.get(sort)
    if sort == "owned":
        share = ExpressionWrapper(F("owned") * 1.0 / F("unique_cards"), output_field=FloatField())
        precons = precons.annotate(share=share)
        order = ["-share", "-owned", "name"]
    page = Paginator(precons.order_by(*order), PER_PAGE).get_page(request.GET.get("page"))
    for p in page:
        p.pct = round(p.owned * 100 / p.unique_cards) if p.unique_cards else 0
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "decks/explore.html", {
        "page": page, "q": q, "kind": kind, "sort": sort, "sorts": SORTS, "kinds": kinds,
        "total": Precon.objects.count(), "query": params.urlencode(), "tab": "precons", "shared_count": shared_count,
    })


def _rows(precon, user):
    rows = list(
        precon.cards.select_related("card", "printing", "card__default_printing").order_by("card__mana_value", "card__name")
    )
    owned = ownership.owned_counts(user, [r.card_id for r in rows])
    for r in rows:
        r.own = owned.get(str(r.card_id), 0)
        r.shown = r.printing or r.card.default_printing
        r.price = r.shown.price_for(r.finish) if r.shown else None
        r.short = max(0, r.quantity - r.own)
    return rows


def precon_view(request, file_name):
    precon = get_object_or_404(Precon.objects.select_related("cover"), pk=file_name)
    rows = _rows(precon, request.user)
    groups = OrderedDict((name, []) for name in TYPE_ORDER)
    sideboard = []
    for r in rows:
        if r.board == "commander":
            groups["Commander"].append(r)
        elif r.board == "sideboard":
            sideboard.append(r)
        else:
            groups[primary_type(r.card.type_line)].append(r)
    groups = OrderedDict((k, v) for k, v in groups.items() if v)
    if sideboard:
        groups["Sideboard"] = sideboard
    value = sum((r.price * r.quantity for r in rows if r.price is not None), Decimal(0))
    have = sum(min(r.own, r.quantity) for r in rows)
    short = sum(r.short for r in rows)
    need = sum(r.quantity for r in rows)
    return render(request, "decks/precon.html", {
        "precon": precon, "groups": groups, "value": value, "have": have, "need": need,
        "missing": [r for r in rows if r.own < r.quantity], "short": short,
        "binder_exists": OwnedCopy.objects.filter(owner=request.user, location=precon.name[:100]).exists(),
    })


def _format_for(precon, has_commander):
    slug = "casual"
    if "Brawl" in precon.kind:
        slug = "historic-brawl"
    elif has_commander:
        slug = "commander"
    return FormatProfile.objects.filter(slug=slug).first() or FormatProfile.objects.get(slug="commander")


def _free_name(user, name):
    name, n, candidate = name[:190], 2, name[:190]
    while Deck.objects.filter(owner=user, name=candidate).exists():
        candidate, n = f"{name} ({n})", n + 1
    return candidate


@require_POST
def precon_copy(request, file_name):
    """Make a deck of yours from a precon."""
    precon = get_object_or_404(Precon, pk=file_name)
    rows = list(precon.cards.select_related("card"))
    binder = precon.name[:100]
    with transaction.atomic():
        deck = Deck.objects.create(
            owner=request.user, name=_free_name(request.user, precon.name),
            format=_format_for(precon, any(r.board == "commander" for r in rows)),
            notes=f"{precon.kind} from {precon.set_code.upper()}"
            + (f", {precon.released_at:%B %Y}" if precon.released_at else "") + ".",
            source_binder=binder if OwnedCopy.objects.filter(owner=request.user, location=binder).exists() else "",
        )
        slots = OrderedDict()
        for r in rows:
            key = (r.card_id, r.board)
            if key in slots:
                slots[key].quantity += r.quantity
                if r.finish != "nonfoil":
                    slots[key].finish = r.finish
                continue
            slots[key] = DeckSlot(deck=deck, card_id=r.card_id, board=r.board, quantity=r.quantity,
                                  preferred_printing_id=r.printing_id, finish=r.finish)
        DeckSlot.objects.bulk_create(slots.values())
    messages.success(request, f"Copied {precon.name} to your decks.")
    return redirect("decks:view", pk=deck.pk)


@require_POST
def precon_own(request, file_name):
    """You bought this precon: add its cards to your collection, in a binder named after it."""
    precon = get_object_or_404(Precon, pk=file_name)
    binder = precon.name[:100]
    added = 0
    with transaction.atomic():
        for r in precon.cards.select_related("card__default_printing", "printing"):
            printing = r.printing or r.card.default_printing
            if printing is None:
                continue
            binder_ops.add_copies(request.user, printing, r.quantity, binder, finish=r.finish)
            added += r.quantity
    messages.success(request, f"Added {added} cards to your collection, in the binder “{binder}”.")
    return redirect("decks:precon", file_name=precon.pk)
