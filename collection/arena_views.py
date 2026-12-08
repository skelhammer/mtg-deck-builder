"""The MTG Arena collection screen."""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from . import arena
from .models import ArenaCard, Deck

PAGE = 120


def arena_collection(request):
    cards = ArenaCard.objects.filter(owner=request.user).select_related("card", "card__default_printing")
    totals = cards.aggregate(cards=Count("pk"), copies=Sum("count"))
    by_rarity = dict(cards.values_list("card__arena_rarity").annotate(n=Count("pk")))
    q = request.GET.get("q", "").strip()
    rarity = request.GET.get("rarity", "")
    shown = cards
    if q:
        shown = shown.filter(card__name__icontains=q)
    if rarity in arena.RARITIES:
        shown = shown.filter(card__arena_rarity=rarity)
    page = Paginator(shown.order_by("card__name"), PAGE).get_page(request.GET.get("page"))
    return render(request, "collection/arena.html", {
        "page": page,
        "totals": totals,
        "by_rarity": [(r, by_rarity.get(r, 0)) for r in arena.RARITIES],
        "q": q,
        "rarity": rarity,
        "updated": cards.order_by("-updated_at").values_list("updated_at", flat=True).first(),
        "arena_decks": Deck.objects.filter(owner=request.user, platform=Deck.Platform.ARENA).select_related("format"),
    })


@require_POST
def arena_import(request):
    upload = request.FILES.get("file")
    if not upload:
        messages.error(request, "Pick your Arena collection file.")
        return redirect("collection:arena")
    try:
        text = upload.read().decode("utf-8-sig")
        result = arena.import_collection(request.user, text)
    except UnicodeDecodeError:
        messages.error(request, "That file isn't text. Export the collection as CSV.")
        return redirect("collection:arena")
    except arena.ArenaFileError as e:
        messages.error(request, str(e))
        return redirect("collection:arena")
    note = f"Arena collection updated: {result.cards:,} different cards, {result.copies:,} copies."
    if result.unmatched:
        shown = ", ".join(result.unmatched[:8]) + (" and more" if len(result.unmatched) > 8 else "")
        note += f" {len(result.unmatched)} name{'s' if len(result.unmatched) != 1 else ''} not found (Arena-only cards aren't in the card data): {shown}."
    messages.success(request, note)
    return redirect("collection:arena")
