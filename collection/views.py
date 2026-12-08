"""Collection screens: browse and edit owned cards, add copies, and import CSVs."""

from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Case, DecimalField, ExpressionWrapper, F, Sum, When
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cards.models import Card, Printing

from . import importing
from .forms import AddCopyForm, OwnedCopyForm, UploadForm
from .models import Condition, Deck, Finish, FormatProfile, ImportBatch, OwnedCopy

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
        qs = qs.exclude(printing__card__deck_slots__deck__owner=owner)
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
    form = OwnedCopyForm(request.POST or None, instance=copy)
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["quantity"] == 0:
            copy.delete()
            messages.success(request, f"Removed {copy.printing.card.name} ({copy.printing.set_code.upper()}).")
            return redirect("collection:list")
        clash = (
            OwnedCopy.objects.filter(
                owner=request.user,
                printing=copy.printing,
                condition=form.cleaned_data["condition"],
                finish=form.cleaned_data["finish"],
                language=form.cleaned_data["language"],
                location=form.cleaned_data["location"],
            )
            .exclude(pk=copy.pk)
            .first()
        )
        if clash:  # merge into the existing row instead of breaking the unique constraint
            clash.quantity += form.cleaned_data["quantity"]
            clash.save(update_fields=["quantity", "updated_at"])
            copy.delete()
        else:
            form.save()
        messages.success(request, f"Updated {copy.printing.card.name}.")
        return redirect(request.POST.get("next") or "collection:list")
    return render(request, "collection/copy_edit.html", {"copy": copy, "form": form, "next": request.GET.get("next", "")})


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
