"""Collection screens: browse and edit owned cards, add copies, and import CSVs."""

from decimal import Decimal

from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Case, DecimalField, ExpressionWrapper, F, Sum, When
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from cards.models import Card, Printing

from . import binders as binder_ops
from . import decklist, importing, values
from .forms import AddCopyForm, OwnedCopyForm, UploadForm
from .models import Condition, Deck, DeckSlot, Finish, FormatProfile, ImportBatch, OwnedCopy

PAGE_SIZE = 100
PREVIEW_LIMIT = 300

COLOR_CHOICES = [("W", "White"), ("U", "Blue"), ("B", "Black"), ("R", "Red"), ("G", "Green")]
SORTS = {
    "name": ["printing__card__name", "printing__set_code"],
    "value": [F("value").desc(nulls_last=True), "printing__card__name"],
    "price": [F("unit_price").desc(nulls_last=True), "printing__card__name"],
    "added": ["-added_at", "printing__card__name"],
    "set": ["printing__set_code", "printing__collector_number"],
}


def unit_price_expr(prefix=""):
    """Retail price matching each copy's finish."""
    p = f"{prefix}printing__"
    return Case(
        When(**{f"{prefix}finish": Finish.FOIL}, then=F(f"{p}price_retail_foil")),
        When(**{f"{prefix}finish": Finish.ETCHED}, then=Coalesce(f"{p}price_retail_etched", f"{p}price_retail_foil")),
        default=F(f"{p}price_retail"),
        output_field=DecimalField(max_digits=10, decimal_places=2),
    )


def owned_copies(owner):
    return (
        OwnedCopy.objects.filter(owner=owner)
        .select_related("printing__card")
        .annotate(unit_price=unit_price_expr())
        .annotate(
            value=ExpressionWrapper(F("unit_price") * F("quantity"), output_field=DecimalField(max_digits=12, decimal_places=2))
        )
    )

BINDER_COLORS = ["var(--U)", "var(--R)", "var(--G)", "var(--gold)", "var(--B)", "var(--W)", "var(--C)"]


def binder_summary(owner):
    """One entry per binder (location): copies, value, the most valuable printing for its art, and a ring color."""
    rows = {}
    for location, quantity, value, printing_id, price in owned_copies(owner).values_list(
        "location", "quantity", "value", "printing_id", "unit_price"
    ):
        b = rows.setdefault(location, {"name": location, "cards": 0, "value": Decimal(0), "top": None, "top_price": Decimal(-1)})
        b["cards"] += quantity
        b["value"] += value or 0
        if price is not None and price > b["top_price"]:
            b["top"], b["top_price"] = printing_id, price
    binders = sorted(rows.values(), key=lambda b: (-b["value"], -b["cards"]))
    printings = Printing.objects.in_bulk([b["top"] for b in binders if b["top"]])
    decks = {d.source_binder: d for d in Deck.objects.filter(owner=owner, source_binder__in=[b["name"] for b in binders if b["name"]])}
    total_value = sum(b["value"] for b in binders)
    total_cards = sum(b["cards"] for b in binders)
    stops, start = [], 0.0
    for i, b in enumerate(binders):
        b["color"] = BINDER_COLORS[i % len(BINDER_COLORS)]
        b["printing"] = printings.get(b["top"])
        b["deck"] = decks.get(b["name"])
        share = float(b["value"] / total_value) if total_value else (b["cards"] / total_cards if total_cards else 0)
        end = start + share * 360
        stops.append(f"{b['color']} {start:.1f}deg {max(start, end - 1.5):.1f}deg, transparent {max(start, end - 1.5):.1f}deg {end:.1f}deg")
        start = end
    ring = f"conic-gradient({', '.join(stops)})" if stops and len(binders) > 1 else (binders[0]["color"] if binders else "var(--bg2)")
    return binders, ring


FILTER_PARAMS = ("q", "type", "colors", "location", "set", "condition", "foil", "spare")


def _binder_deck(owner, location):
    """For a single real binder: the deck made from it, False if none yet, None when not viewing one binder."""
    if not location or location == "-":
        return None
    return Deck.objects.filter(owner=owner, source_binder=location).first() or False


def collection_list(request):
    owner = request.user
    qs = owned_copies(owner)
    params = request.GET
    if q := params.get("q", "").strip():
        qs = qs.filter(printing__card__name__icontains=q)
    if type_ := params.get("type", "").strip():
        for word in type_.split():
            qs = qs.filter(printing__card__type_line__icontains=word)
    if colors := params.getlist("colors"):
        qs = qs.filter(printing__card__color_identity__contained_by=colors)
    if location := params.get("location"):
        qs = qs.filter(location="" if location == "-" else location)
    if set_code := params.get("set", "").strip().lower():
        qs = qs.filter(printing__set_code=set_code)
    if condition := params.get("condition"):
        qs = qs.filter(condition=condition)
    if params.get("foil"):
        qs = qs.exclude(finish=Finish.NONFOIL)
    if params.get("spare"):
        qs = qs.exclude(printing__card_id__in=DeckSlot.objects.filter(deck__owner=owner).values("card_id"))
    sort = params.get("sort") if params.get("sort") in SORTS else "name"
    qs = qs.order_by(*SORTS[sort])

    totals = OwnedCopy.objects.filter(owner=owner).aggregate(
        copies=Sum("quantity"),
        value=Sum(
            ExpressionWrapper(unit_price_expr() * F("quantity"), output_field=DecimalField(max_digits=12, decimal_places=2))
        ),
    )
    totals["unique"] = OwnedCopy.objects.filter(owner=owner).values("printing__card").distinct().count()
    page = Paginator(qs, PAGE_SIZE).get_page(params.get("page"))
    query = params.copy()
    query.pop("page", None)
    filtered = any(params.get(k) for k in FILTER_PARAMS)
    binders, ring = binder_summary(owner) if not filtered else ([], "")
    return render(
        request,
        "collection/list.html",
        {
            "page": page,
            "view": "grid" if params.get("view") == "grid" else "list",
            "filtered": filtered,
            "binders": binders,
            "ring": ring,
            "binder_deck": _binder_deck(owner, params.get("location", "")),
            "deck_places": binder_ops.deck_places(owner),
            "place_kinds": [{"title": "Binders", "items": [b for b in binders if not b["deck"]]},
                            {"title": "Decks", "items": [b for b in binders if b["deck"]]}] if any(b["deck"] for b in binders) else
                           [{"title": "", "items": binders}],
            "binder_names": binder_ops.binder_names(owner),
            "binder": params.get("location", ""),
            "formats": FormatProfile.objects.all(),
            "default_format": importing.default_format(),
            "totals": totals,
            "filtered_count": page.paginator.count,
            "locations": OwnedCopy.objects.filter(owner=owner).order_by("location").values_list("location", flat=True).distinct(),
            "conditions": Condition.choices,
            "color_choices": COLOR_CHOICES,
            "sorts": [("name", "Name"), ("value", "Total value"), ("price", "Price each"), ("added", "Recently added"), ("set", "Set")],
            "query": query.urlencode(),
            "params": params,
        },
    )


def copy_edit(request, pk):
    copy = get_object_or_404(OwnedCopy.objects.select_related("printing__card"), pk=pk, owner=request.user)
    original = OwnedCopy.objects.get(pk=copy.pk)  # the form changes ``copy`` while validating
    form = OwnedCopyForm(request.POST or None, instance=copy)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        name = original.printing.card.name
        try:
            result = binder_ops.update_copy(
                original, printing_id=data["printing"].pk, quantity=data["quantity"], condition=data["condition"],
                finish=data["finish"], language=data["language"], location=data["location"],
            )
        except binder_ops.BinderError as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"Updated {name}." if result else f"Removed {name}.")
            return _back(request)
    from cards.views import VERSIONS_SHOWN, _owned_by_printing

    card = original.printing.card
    printings = list(card.printings.order_by("-released_at", "set_code", "collector_number")[:VERSIONS_SHOWN])
    printings.sort(key=lambda p: p.pk != original.printing_id)
    return render(
        request,
        "collection/copy_edit.html",
        {"copy": copy, "form": form, "next": request.GET.get("next", ""), "binder_names": binder_ops.binder_names(request.user),
         "deck_places": binder_ops.deck_places(request.user),
         "card": card, "printings": printings, "current": str(original.printing_id), "original": original,
         "owned": _owned_by_printing(OwnedCopy.objects.filter(owner=request.user, printing__card=card))},
    )


@require_POST
def copy_version(request, pk):
    """Switch a collection copy to another version of the same card (merging with a matching row)."""
    from .deck_views import fit_finish

    copy = get_object_or_404(OwnedCopy.objects.select_related("printing__card"), pk=pk, owner=request.user)
    printing = get_object_or_404(Printing, pk=request.POST.get("printing"), card=copy.printing.card)
    try:
        binder_ops.update_copy(
            copy, printing_id=printing.pk, quantity=copy.quantity, condition=copy.condition,
            finish=fit_finish(request.POST.get("finish") or copy.finish, printing), language=copy.language, location=copy.location,
        )
    except binder_ops.BinderError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f"{printing.card.name}: now {printing.set_code.upper()} #{printing.collector_number}.")
    return _back(request)


def _back(request, fallback=None):
    """Return to the page the form came from (a local path), else ``fallback`` or the collection."""
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(fallback or "collection:list")


def binder_url(name):
    return f"{reverse('collection:list')}?location={quote(name or '-')}"


def _location(value):
    """The binder a form names: "-" is the cards in no binder."""
    return "" if value == "-" else (value or "")


@require_POST
def binder_new(request):
    try:
        name = binder_ops.clean_name(request.POST.get("name"))
    except binder_ops.BinderError as e:
        messages.error(request, str(e))
        return redirect("collection:list")
    if not name:
        messages.error(request, "Give the binder a name.")
        return redirect("collection:list")
    messages.info(request, f"New binder “{name}”. Add cards to it below, or move cards here from another binder.")
    return redirect(binder_url(name))


@require_POST
def binder_rename(request):
    old = _location(request.POST.get("binder"))
    try:
        binder_ops.rename_binder(request.user, old, request.POST.get("name", ""))
        new = binder_ops.clean_name(request.POST.get("name"))
    except binder_ops.BinderError as e:
        messages.error(request, str(e))
        return redirect(binder_url(old))
    messages.success(request, f"Renamed to “{new}”.")
    return redirect(binder_url(new))


@require_POST
def binder_delete(request):
    name = _location(request.POST.get("binder"))
    if request.POST.get("then") == "move":
        target = _target(request)
        if target is None or target == name:
            messages.error(request, "Pick the binder the cards should move to.")
            return redirect(binder_url(name))
        n = binder_ops.delete_binder(request.user, name, move_to=target)
        messages.success(request, f"Deleted the binder. Its {n} card{'s' if n != 1 else ''} moved to “{target or 'No binder'}”.")
        return redirect(binder_url(target))
    n = binder_ops.delete_binder(request.user, name)
    messages.success(request, f"Deleted “{name or 'No binder'}” and its {n} card{'s' if n != 1 else ''}.")
    return redirect("collection:list")


def _target(request):
    """The binder picked in a move form: an existing one, "-" for none, or a new name."""
    value = request.POST.get("to", "")
    if value == "__new__":
        try:
            name = binder_ops.clean_name(request.POST.get("to_new"))
        except binder_ops.BinderError:
            return None
        return name or None
    if not value:
        return None
    return _location(value)


@require_POST
def copies_bulk(request):
    ids = [i for i in request.POST.getlist("copy") if i.isdigit()]
    if not ids:
        messages.error(request, "Tick the cards first.")
        return _back(request)
    if request.POST.get("action") == "remove":
        n = binder_ops.remove_copies(request.user, ids)
        messages.success(request, f"Removed {n} card{'s' if n != 1 else ''} from your collection.")
        return _back(request)
    target = _target(request)
    if target is None:
        messages.error(request, "Pick the binder to move them to.")
        return _back(request)
    try:
        n = binder_ops.move_copies(request.user, ids, target)
    except binder_ops.BinderError as e:
        messages.error(request, str(e))
        return _back(request)
    messages.success(request, f"Moved {n} card{'s' if n != 1 else ''} to “{target or 'No binder'}”.")
    return _back(request)


@require_POST
def copy_step(request, pk):
    copy = get_object_or_404(OwnedCopy.objects.select_related("printing__card"), pk=pk, owner=request.user)
    try:
        delta = int(request.POST.get("delta", 0))
    except ValueError:
        delta = 0
    name = copy.printing.card.name
    if binder_ops.set_quantity(copy, copy.quantity + delta) is None:
        messages.success(request, f"Removed {name}.")
    return _back(request)


@require_POST
def binder_add(request):
    """Add a card to a binder by name (or by the id the name box's suggestions fill in)."""
    location = _location(request.POST.get("binder"))
    try:
        quantity = max(1, min(999, int(request.POST.get("quantity") or 1)))
    except ValueError:
        quantity = 1
    card = None
    if request.POST.get("card"):
        card = Card.objects.filter(pk=request.POST["card"]).first() if _is_uuid(request.POST["card"]) else None
    name = request.POST.get("name", "").strip()
    if card is None and name:
        item = decklist.match_decklist([decklist.ParsedLine(0, name, 1, name, "main")])[0]
        if item.card_id:
            card = Card.objects.get(pk=item.card_id)
        else:
            hint = f" Did you mean {', '.join(item.suggestions)}?" if item.suggestions else ""
            messages.error(request, f"No card called “{name}”.{hint}")
            return _back(request)
    if card is None:
        messages.error(request, "Type a card name.")
        return _back(request)
    printing = None
    if request.POST.get("printing") and _is_uuid(request.POST["printing"]):
        printing = card.printings.filter(pk=request.POST["printing"]).first()
    if printing is None:
        line = decklist.ParsedLine(0, card.name, 1, card.name, "main", card_id=str(card.pk))
        chosen = decklist.preferred_printings(request.user, [line]).get(str(card.pk))
        printing = Printing.objects.filter(pk=chosen).first() if chosen else None
        printing = printing or card.default_printing or card.printings.first()
    finish = Finish.FOIL if request.POST.get("foil") else Finish.NONFOIL
    try:
        binder_ops.add_copies(request.user, printing, quantity, location, finish=finish)
    except binder_ops.BinderError as e:
        messages.error(request, str(e))
        return _back(request)
    messages.success(request, f"Added {quantity}× {card.name}{' (foil)' if finish == Finish.FOIL else ''} to “{location or 'No binder'}”.")
    return _back(request)


def _is_uuid(value):
    return bool(importing._UUID.match(str(value).lower()))


@require_POST
def copy_add(request, oracle_id):
    card = get_object_or_404(Card, pk=oracle_id)
    form = AddCopyForm(request.POST, card=card)
    if form.is_valid():
        data = form.cleaned_data
        copy, created = OwnedCopy.objects.get_or_create(
            owner=request.user,
            printing=data["printing"],
            condition=data["condition"],
            finish=data["finish"],
            language="en",
            location=data["location"].strip(),
            defaults={"quantity": data["quantity"]},
        )
        if not created:
            copy.quantity += data["quantity"]
            copy.save(update_fields=["quantity", "updated_at"])
        messages.success(request, f"Added {data['quantity']}× {card.name} to your collection.")
    else:
        messages.error(request, "Couldn't add that card: " + "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("cards:detail", oracle_id=card.pk)


# --------------------------------------------------------------------------- import


def import_upload(request):
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            rows, has_binders = importing.parse_csv(upload.read())
        except importing.ImportFileError as exc:
            form.add_error("file", str(exc))
        else:
            importing.match_rows(rows, request.user)
            ImportBatch.objects.filter(owner=request.user, status=ImportBatch.Status.PENDING).update(
                status=ImportBatch.Status.CANCELLED
            )
            batch = ImportBatch.objects.create(
                owner=request.user,
                filename=upload.name[:255],
                has_binders=has_binders,
                rows=importing.rows_to_json(rows),
            )
            return redirect("collection:import_preview", pk=batch.pk)
    recent = ImportBatch.objects.filter(owner=request.user).defer("rows")[:5]
    return render(request, "collection/import_upload.html", {"form": form, "recent": recent})


def _preview_choices(request, batch, binders):
    """Read the preview form: scope, location, removals, deck binders and fix-ups."""
    data = request.POST
    fixups = {}
    for key, value in data.items():
        if key.startswith("fix_"):
            try:
                fixups[int(key[4:])] = value
            except ValueError:
                pass
    formats = {str(f.pk): f for f in FormatProfile.objects.all()}
    deck_binders = {}
    for index, info in enumerate(binders):
        if data.get(f"deck_{index}"):
            deck_binders[info.name] = formats.get(data.get(f"format_{index}")) or importing.default_format()
    return {
        "scope": data.get("scope") or None,
        "location": data.get("location", "").strip(),
        "remove": bool(data.get("remove")),
        "deck_binders": deck_binders,
        "fixups": fixups,
    }


def import_preview(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk, owner=request.user)
    if batch.status != ImportBatch.Status.PENDING:
        messages.info(request, "That import was already applied or cancelled.")
        return redirect("collection:import")
    binders = importing.binder_summary(batch)

    if request.method == "POST":
        choices = _preview_choices(request, batch, binders)
    else:
        choices = {
            "scope": None,
            "location": "",
            "remove": True,
            "deck_binders": {
                b.name: (b.deck.format if b.deck else importing.default_format())
                for b in binders
                if b.deck or b.looks_like_deck
            },
            "fixups": {},
        }
    plan = importing.build_plan(batch, scope=choices["scope"], fixups=choices["fixups"], location=choices["location"])

    if request.method == "POST" and request.POST.get("action") == "apply":
        if not batch.has_binders and not choices["location"] and plan.scope != importing.SCOPE_FULL:
            messages.error(request, "Name the binder or box these cards are in, or choose 'whole collection'.")
        else:
            importing.save_fixups(batch, {k: v for k, v in choices["fixups"].items() if v})
            summary = importing.apply_plan(
                batch, plan, remove=choices["remove"], deck_binders=choices["deck_binders"], fixups=choices["fixups"]
            )
            values.snapshot(request.user)
            parts = [f"{summary['added']} added", f"{summary['changed']} changed", f"{summary['removed']} removed"]
            if summary["decks"]:
                parts.append(f"decks updated: {', '.join(summary['decks'])}")
            messages.success(request, "Import complete: " + ", ".join(parts) + ".")
            if summary["unmatched"]:
                messages.warning(request, f"{summary['unmatched']} rows were skipped because no card was picked for them.")
            return redirect("collection:list")

    formats = list(FormatProfile.objects.all())
    binder_rows = [
        {
            "index": i,
            "info": info,
            "checked": info.name in choices["deck_binders"],
            "format": choices["deck_binders"].get(info.name) or (info.deck.format if info.deck else importing.default_format()),
        }
        for i, info in enumerate(binders)
    ]
    return render(
        request,
        "collection/import_preview.html",
        {
            "batch": batch,
            "plan": plan,
            "choices": choices,
            "binder_rows": binder_rows,
            "formats": formats,
            "limit": PREVIEW_LIMIT,
            "added": plan.added[:PREVIEW_LIMIT],
            "changed": plan.changed[:PREVIEW_LIMIT],
            "removed": plan.removed[:PREVIEW_LIMIT],
            "unmatched": plan.unmatched[:PREVIEW_LIMIT],
            "row_count": len(batch.rows),
            "scope_full": importing.SCOPE_FULL,
            "scope_binders": importing.SCOPE_BINDERS,
            "scope_new": importing.SCOPE_NEW,
            "cutoff": importing.scan_cutoff(request.user) if importing.newest_scan(importing.rows_from_json(batch.rows)) else None,
        },
    )


@require_POST
def import_cancel(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk, owner=request.user, status=ImportBatch.Status.PENDING)
    batch.status = ImportBatch.Status.CANCELLED
    batch.save(update_fields=["status"])
    messages.info(request, "Import cancelled. Nothing was changed.")
    return redirect("collection:import")


def ownership_warnings(request):
    from .ownership import not_owned, overcommitted

    return render(
        request,
        "collection/warnings.html",
        {"short": overcommitted(request.user), "missing": not_owned(request.user)},
    )
