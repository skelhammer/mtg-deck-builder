"""Sets: every set with how much of it you've collected, and a set's cards with the missing ones dimmed."""

import re

from django.conf import settings
from django.contrib import messages
from django.db.models import Count, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.cache import patch_cache_control
from django.views.decorators.http import require_POST

from collection.models import OwnedCopy

from .models import Printing, Set
from .scryfall import ScryfallClient, ScryfallError

KINDS = {
    "main": ("Main sets", {"expansion", "core", "masters", "draft_innovation", "eternal"}),
    "commander": ("Commander", {"commander"}),
    "other": ("Everything else", None),
}
SKIP_TYPES = {"token", "memorabilia", "minigame", "vanguard", "alchemy", "treasure_chest"}


def _owned_cards(owner):
    return set(OwnedCopy.objects.filter(owner=owner).values_list("printing__card_id", flat=True))


def set_list(request):
    kind = request.GET.get("kind") if request.GET.get("kind") in KINDS else "main"
    mine = request.GET.get("mine") == "1"
    anyver = request.GET.get("any") == "1"
    q = request.GET.get("q", "").strip()
    totals = dict(Printing.objects.values_list("set_code").annotate(n=Count("pk")))
    if anyver:
        have = dict(Printing.objects.filter(card_id__in=_owned_cards(request.user)).values_list("set_code").annotate(n=Count("pk")))
    else:
        have = dict(OwnedCopy.objects.filter(owner=request.user).values_list("printing__set_code").annotate(n=Count("printing", distinct=True)))
    sets = Set.objects.filter(code__in=list(totals), digital=False).exclude(set_type__in=SKIP_TYPES)
    types = KINDS[kind][1]
    if types:
        sets = sets.filter(set_type__in=types)
    elif kind == "other":
        sets = sets.exclude(set_type__in=KINDS["main"][1] | KINDS["commander"][1])
    if q:
        sets = sets.filter(name__icontains=q) | sets.filter(code__iexact=q)
    rows = []
    for s in sets.order_by("-released_at", "name"):
        total, got = totals.get(s.code, 0), have.get(s.code, 0)
        if mine and not got:
            continue
        pct = 100 * got / total if total else 0
        rows.append({"set": s, "total": total, "have": got, "pct": round(pct), "label": _pct(pct)})
    return render(request, "cards/sets.html", {
        "rows": rows, "kind": kind, "kinds": [(k, v[0]) for k, v in KINDS.items()], "mine": mine, "anyver": anyver, "q": q,
        "started": sum(1 for r in rows if r["have"]),
    })


def _pct(pct):
    """Whole percent, but never 0% once you own a card of the set."""
    return "<1" if 0 < pct < 1 else str(round(pct))


def _number_key(printing):
    m = re.match(r"(\d+)(.*)", printing.collector_number)
    return (int(m.group(1)), m.group(2)) if m else (10**6, printing.collector_number)


def set_detail(request, code):
    s = get_object_or_404(Set, code=code)
    printings = sorted(Printing.objects.filter(set_code=code).select_related("card"), key=_number_key)
    if not printings:
        raise Http404("No cards from this set")
    anyver = request.GET.get("any") == "1"
    owned = dict(OwnedCopy.objects.filter(owner=request.user, printing__set_code=code).values_list("printing").annotate(n=Sum("quantity")))
    owned = {str(k): v for k, v in owned.items()}
    other = _owned_cards(request.user) if anyver else set()
    show = request.GET.get("show", "all")
    rarity = request.GET.get("rarity", "")
    rows = []
    for p in printings:
        n = owned.get(str(p.pk), 0)
        have = bool(n) or (anyver and p.card_id in other)
        p.qty, p.have = n, have
        rows.append(p)
    have_n = sum(1 for p in rows if p.have)
    missing_value = sum(p.price_retail or 0 for p in rows if not p.have)
    owned_value = sum((p.price_retail or 0) * p.qty for p in rows)
    shown = [p for p in rows if (show != "owned" or p.have) and (show != "missing" or not p.have) and (not rarity or p.rarity == rarity)]
    return render(request, "cards/set.html", {
        "set": s, "printings": shown, "total": len(rows), "have": have_n,
        "pct": round(100 * have_n / len(rows)), "pct_label": _pct(100 * have_n / len(rows)), "missing_value": missing_value, "owned_value": owned_value,
        "show": show, "rarity": rarity, "anyver": anyver,
        "show_options": [("all", "All"), ("owned", "Owned"), ("missing", "Missing")],
        "rarities": [r for r in ("common", "uncommon", "rare", "mythic") if any(p.rarity == r for p in rows)],
    })


@require_POST
def set_missing_to_wishlist(request, code):
    from collection import wishlists

    s = get_object_or_404(Set, code=code)
    owned = set(OwnedCopy.objects.filter(owner=request.user, printing__set_code=code).values_list("printing_id", flat=True))
    rarity = request.POST.get("rarity", "")
    missing = [p for p in Printing.objects.filter(set_code=code).select_related("card") if p.pk not in owned and (not rarity or p.rarity == rarity)]
    wl = wishlists.get_list(request.user, f"{s.name}: missing")
    wl.items.all().delete()
    for p in missing:
        wishlists.add(wl, p.card, 1, printing=p)
    messages.success(request, f"{len(missing)} missing card{'s' if len(missing) != 1 else ''} from {s.name} are on the wish list {wl.name}.")
    return redirect("collection:wishlist", pk=wl.pk)


def set_icon(request, code):
    """A set's symbol, fetched once from Scryfall and kept on disk."""
    s = get_object_or_404(Set, code=code)
    path = settings.DATA_DIR / "sets" / f"{re.sub(r'[^a-z0-9]', '_', s.code.lower())}.svg"
    if not path.exists():
        if not s.icon_url:
            raise Http404
        try:
            with ScryfallClient(timeout=20) as client:
                content = client.fetch_image(s.icon_url)
        except (ScryfallError, OSError):
            raise Http404
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    response = FileResponse(path.open("rb"), content_type="image/svg+xml")
    # Shown in <img> tags only; if opened directly, nothing in it may run.
    response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    patch_cache_control(response, private=True, max_age=60 * 60 * 24 * 30)
    return response
