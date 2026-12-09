from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.paginator import Paginator
from django.db.models import Case, F, Max, Q, Sum, Value, When
from django.db.models.functions import Least
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import patch_cache_control
from django.views.decorators.http import require_POST

from collection.arena import owned_on_arena
from collection.forms import AddCopyForm
from collection.models import Deck, DeckSlot, FormatProfile, OwnedCopy, SavedSearch

from . import images
from .models import COLORS, Card, CardTag, OracleTag, Precon, Printing, SyncLog, Token
from .search import CardSearchForm, popular_tags, rank_by_name, search_cards
from .sync import SyncAlreadyRunning, running_sync, start_sync_in_background
from .templatetags.mtg import card_img

PAGE_SIZE = 60


def home(request):
    return render(
        request,
        "home.html",
        {
            "card_count": Card.objects.count(),
            "printing_count": Printing.objects.count(),
            "owned_count": OwnedCopy.objects.filter(owner=request.user).aggregate(n=Sum("quantity"))["n"] or 0,
            "deck_count": Deck.objects.filter(owner=request.user).count(),
            "running": running_sync(),
        },
    )


def newest_owned(owner):
    """The release date of the newest printing in the collection: "new cards" are the ones after it."""
    return OwnedCopy.objects.filter(owner=owner).aggregate(d=Max("printing__released_at"))["d"]


def search(request):
    form = CardSearchForm(request.GET or None, owner=request.user)
    page, owned = None, {}
    if form.is_bound and form.is_valid() and form.has_criteria():
        paginator = Paginator(search_cards(form.cleaned_data, owner=request.user), PAGE_SIZE)
        page = paginator.get_page(request.GET.get("page"))
        owned = dict(
            OwnedCopy.objects.filter(owner=request.user, printing__card__in=[c.pk for c in page])
            .values_list("printing__card")
            .annotate(n=Sum("quantity"))
        )
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "cards/search.html",
        {
            "form": form,
            "page": page,
            "owned": owned,
            "query": query.urlencode(),
            "view": "list" if request.GET.get("view") == "list" else "grid",
            "tag_options": popular_tags(),
            "newest_owned": newest_owned(request.user),
            "saved": list(SavedSearch.objects.filter(owner=request.user)),
        },
    )


def banlist(request):
    """A format's banned cards (and Commander's Game Changers), which you own, and which of your decks hold them."""
    profiles = list(FormatProfile.objects.all())
    profile = next((p for p in profiles if p.slug == request.GET.get("format")), None) or next(
        (p for p in profiles if p.has_commander), profiles[0] if profiles else None
    )
    if profile is None:
        raise Http404("No formats set up.")
    show = "gc" if request.GET.get("show") == "gc" and profile.legality_key == "commander" else "banned"
    cards = Card.objects.select_related("default_printing").order_by("name")
    if show == "gc":
        cards = cards.filter(is_game_changer=True)
    else:
        cards = cards.filter(legalities__contains={profile.legality_key: "banned"})
    cards = list(cards)
    owned = dict(
        OwnedCopy.objects.filter(owner=request.user, printing__card__in=[c.pk for c in cards])
        .values_list("printing__card")
        .annotate(n=Sum("quantity"))
    )
    in_decks = {}
    slots = DeckSlot.objects.filter(deck__owner=request.user, deck__format=profile).exclude(board=DeckSlot.Board.SIDEBOARD)
    if show == "gc":
        slots = slots.filter(card__is_game_changer=True)
    else:
        slots = slots.exclude(card__legalities__contains={profile.legality_key: "legal"})
    for slot in slots.select_related("card", "deck").order_by("deck__name"):
        entry = in_decks.setdefault(slot.card_id, {"card": slot.card, "decks": []})
        entry["decks"].append({"deck": slot.deck, "house_rule": slot.house_rule})
    if request.GET.get("owned"):
        cards = [c for c in cards if c.pk in owned]
    return render(
        request,
        "cards/banned.html",
        {
            "profiles": profiles,
            "profile": profile,
            "show": show,
            "cards": cards,
            "owned": owned,
            "in_decks": sorted(in_decks.values(), key=lambda e: e["card"].name),
            "owned_only": bool(request.GET.get("owned")),
        },
    )


def card_faces(card, printing):
    """One dict per face: what the card panel shows. Single-faced cards get one face from the card itself."""
    raw = card.card_faces if len(card.card_faces or []) > 1 else [{}]
    image_faces = printing.face_count if printing else 0
    faces = []
    for i, f in enumerate(raw):
        faces.append(
            {
                "name": f.get("name", card.name),
                "mana_cost": f.get("mana_cost", card.mana_cost) if f else card.mana_cost,
                "type_line": f.get("type_line", card.type_line) if f else card.type_line,
                "oracle_text": f.get("oracle_text", "") if f else card.oracle_text,
                "power": f.get("power") if f else card.power,
                "toughness": f.get("toughness") if f else card.toughness,
                "loyalty": f.get("loyalty") if f else card.loyalty,
                "image": i if i < image_faces else None,
            }
        )
    return faces


def _owned_by_printing(owned):
    counts = {}
    for o in owned:
        counts[o.printing_id] = counts.get(o.printing_id, 0) + o.quantity
    return counts


def card_context(request, card):
    printings = list(card.printings.order_by("-released_at", "set_code"))
    printing = card.default_printing or (printings[0] if printings else None)
    shown = request.GET.get("printing")  # a particular version: the one in your deck or binder
    if shown:
        printing = next((p for p in printings if str(p.pk) == shown), printing)
    owned = list(
        OwnedCopy.objects.filter(owner=request.user, printing__card=card)
        .select_related("printing")
        .order_by("printing__set_code")
    )
    prices = [p.price_retail for p in printings if p.price_retail is not None]
    identity = [c for c in COLORS if c in card.color_identity]
    return {
        "card": card,
        "printing": printing,
        "printings": printings,
        "faces": card_faces(card, printing),
        "image_count": printing.face_count if printing else 0,
        "owned": owned,
        "owned_total": sum(o.quantity for o in owned),
        "owned_by_printing": _owned_by_printing(owned),
        "formats": [(profile, card.legality(profile.legality_key)) for profile in FormatProfile.objects.all()],
        "tags": OracleTag.objects.filter(cardtag__card=card).order_by("slug"),
        "rulings": list(card.rulings.all()),
        "decks": card.deck_slots.filter(deck__owner=request.user).select_related("deck"),
        "deck_places": {d.source_binder: d for d in Deck.objects.filter(owner=request.user).exclude(source_binder="")},
        "wishlist_names": list(request.user.wishlists.values_list("name", flat=True)),
        "arena_count": owned_on_arena(request.user, card) if card.arena_rarity else 0,
        # Counts only: other players' lists stay theirs.
        "others": list(
            OwnedCopy.objects.filter(printing__card=card).exclude(owner=request.user)
            .values("owner__username").annotate(n=Sum("quantity")).order_by("owner__username")
        ),
        "cheapest": min(prices) if prices else None,
        "tint": "gold" if len(identity) > 1 else (identity[0] if identity else "C"),
    }


def detail(request, oracle_id):
    card = get_object_or_404(Card.objects.select_related("default_printing"), pk=oracle_id)
    context = card_context(request, card)
    context["add_form"] = AddCopyForm(card=card) if context["printings"] else None
    context.update(price_history(card, context["owned"]))
    context["precons"] = list(
        Precon.objects.filter(cards__card=card).distinct().order_by("-released_at")[:40]
    )
    return render(request, "cards/detail.html", context)


def price_history(card, owned):
    """The price chart on a card page: the version you own (its finish), else the card's usual one."""
    from collection import prices, values

    copy = owned[0] if owned else None
    printing = copy.printing if copy else card.default_printing
    finish = copy.finish if copy else "nonfoil"
    if printing is None:
        return {}
    points = prices.chart_points(printing, finish)
    if finish != "nonfoil" and len(points) < 2:
        finish, points = "nonfoil", prices.chart_points(printing, "nonfoil")
    return {
        "price_chart": values.chart(points), "price_points": len(points), "price_printing": printing,
        "price_finish": finish, "price_change": values.change(points, 30) or values.change(points),
    }


def panel(request, oracle_id):
    """The card panel alone, for the pop-up a card row opens."""
    card = get_object_or_404(Card.objects.select_related("default_printing"), pk=oracle_id)
    return render(request, "cards/_panel_modal.html", card_context(request, card))


VERSIONS_SHOWN = 400  # basic lands have over a thousand printings


def versions(request, oracle_id):
    """Every printing of a card as pictures, for the pop-up. Given a deck card (slot) or a
    collection copy (copy), each picture switches that one to the version; otherwise it shows it."""
    card = get_object_or_404(Card, pk=oracle_id)
    printings = list(card.printings.order_by("-released_at", "set_code", "collector_number")[:VERSIONS_SHOWN])
    slot = copy = None
    if request.GET.get("slot", "").isdigit():
        slot = DeckSlot.all_objects.filter(pk=request.GET["slot"], deck__owner=request.user, card=card).select_related("deck").first()
    elif request.GET.get("copy", "").isdigit():
        copy = OwnedCopy.objects.filter(pk=request.GET["copy"], owner=request.user, printing__card=card).first()
    owned = _owned_by_printing(OwnedCopy.objects.filter(owner=request.user, printing__card=card))
    locked = bool(slot) and request.GET.get("locked") == "1"
    mine = slot or copy
    if slot:
        current = str(slot.preferred_printing_id or card.default_printing_id)
    elif copy:
        current = str(copy.printing_id)
    else:
        current = request.GET.get("shown") or str(card.default_printing_id)
    printings.sort(key=lambda p: str(p.pk) != current)  # yours (or the one showing) first; the rest newest first
    nxt = request.GET.get("next", "")
    return render(request, "cards/_versions.html", {
        "card": card, "printings": printings, "total": card.printings.count(), "slot": slot, "copy": copy,
        "pick": bool(mine) and not locked, "locked": locked, "current": current,
        "current_finish": mine.finish if mine else "", "quantity": mine.quantity if mine else 0, "owned": owned,
        "post_next": "view" if slot else (nxt if nxt.startswith("/") and not nxt.startswith("//") else ""),
    })


SIZES = {"small", "normal", "large", "art_crop"}


@login_not_required  # card pictures are public (Scryfall's); shared deck pages show them
def image(request, scryfall_id, size, face):
    if size not in SIZES:
        raise Http404
    printing = get_object_or_404(Printing, pk=scryfall_id)
    path = images.get_image(printing, size, face)
    if path is None:
        url = printing.image_url(size, face)
        if url:
            return redirect(url)  # online but uncached fetch failed: let the browser try
        raise Http404("No image")
    response = FileResponse(path.open("rb"), content_type="image/jpeg")
    patch_cache_control(response, private=True, max_age=60 * 60 * 24 * 30)
    return response


@login_not_required
def token_image(request, scryfall_id, size):
    if size not in SIZES:
        raise Http404
    token = get_object_or_404(Token, pk=scryfall_id)
    path = images.get_image(token, size, 0)
    if path is None:
        url = token.image_url(size, 0)
        if url:
            return redirect(url)
        raise Http404("No image")
    response = FileResponse(path.open("rb"), content_type="image/jpeg")
    patch_cache_control(response, private=True, max_age=60 * 60 * 24 * 30)
    return response


def autocomplete(request):
    """Card names for the deck builder's name field: prefix matches first, then contains."""
    q = request.GET.get("q", "").strip()
    if len(q) < 2:
        return JsonResponse({"names": [], "cards": []})
    every_word = Q()
    for word in q.split():
        every_word &= Q(name__icontains=word)
    cards = list(
        rank_by_name(Card.objects.select_related("default_printing").filter(every_word), q)
        # While typing, a prefix ("sol r") is the strongest hint after an exact name.
        .order_by(Least("name_rank", Case(When(name__istartswith=q, then=Value(2)), default=Value(9))), F("edhrec_rank").asc(nulls_last=True), "name")[:10]
    )
    return JsonResponse({
        "names": [c.name for c in cards],
        "cards": [
            {"id": str(c.pk), "name": c.name, "type": c.type_line, "img": card_img(c.default_printing, "small", 0)}
            for c in cards
        ],
    })


def data_settings(request):
    return render(
        request,
        "cards/settings.html",
        {
            "running": running_sync(),
            "logs": SyncLog.objects.all()[:10],
            "card_count": Card.objects.count(),
            "printing_count": Printing.objects.count(),
            "tagging_count": CardTag.objects.count(),
        },
    )


@require_POST
def start_sync(request):
    try:
        start_sync_in_background(force=bool(request.POST.get("force")))
        messages.info(request, "Sync started. This page updates as it runs.")
    except SyncAlreadyRunning:
        messages.warning(request, "A sync is already running.")
    return redirect("cards:settings")


def sync_status(request):
    current = running_sync() or SyncLog.objects.first()
    if current is None:
        return JsonResponse({"status": "none"})
    return JsonResponse(
        {
            "status": current.status,
            "message": current.message,
            "started_at": current.started_at.isoformat(),
            "finished_at": current.finished_at.isoformat() if current.finished_at else None,
        }
    )


@require_POST
def search_save(request):
    """Keep the current search under a name (saving the same name again replaces it)."""
    from urllib.parse import parse_qsl, urlencode

    name = request.POST.get("name", "").strip()[:80]
    pairs = [(k, v) for k, v in parse_qsl(request.POST.get("query", "")) if k not in ("page", "csrfmiddlewaretoken") and v]
    if not name or not pairs:
        messages.error(request, "Search for something and give it a name to save it.")
        return redirect("cards:search")
    query = urlencode(pairs)
    SavedSearch.objects.update_or_create(owner=request.user, name=name, defaults={"query": query})
    messages.success(request, f"Saved the search “{name}”.")
    return redirect(f"{reverse('cards:search')}?{query}")


@require_POST
def search_forget(request, pk):
    get_object_or_404(SavedSearch, pk=pk, owner=request.user).delete()
    return redirect("cards:search")
