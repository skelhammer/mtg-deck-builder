"""Deck screens: list, create, view (phone-friendly), build (laptop), paste a decklist."""

from collections import OrderedDict

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cards.models import COLORS

from . import decklist, ownership
from .forms import AddSlotForm, DeckForm, PasteDeckForm, SlotForm
from .models import Deck, DeckSlot

TYPE_ORDER = ["Commander", "Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment", "Land", "Other"]


def primary_type(type_line):
    front = type_line.split(" // ")[0]
    if "Land" in front and "Creature" not in front:
        return "Land"
    for kind in TYPE_ORDER[1:-1]:
        if kind in front:
            return kind
    return "Other"


def grouped_slots(deck, statuses=None):
    """OrderedDict of group name -> [slot], commander first, sideboard last."""
    groups = OrderedDict((name, []) for name in TYPE_ORDER)
    sideboard = []
    for slot in deck.slots.select_related("card", "card__default_printing", "preferred_printing").order_by(
        "card__mana_value", "card__name"
    ):
        slot.state = statuses.get(slot.pk) if statuses else None
        if slot.board == DeckSlot.Board.COMMANDER:
            groups["Commander"].append(slot)
        elif slot.board == DeckSlot.Board.SIDEBOARD:
            sideboard.append(slot)
        else:
            groups[primary_type(slot.card.type_line)].append(slot)
    result = OrderedDict((k, v) for k, v in groups.items() if v)
    if sideboard:
        result["Sideboard"] = sideboard
    return result


def deck_identity(deck):
    colors = set()
    for slot in deck.slots.filter(board=DeckSlot.Board.COMMANDER).select_related("card"):
        colors.update(slot.card.color_identity)
    return [c for c in COLORS if c in colors]


def _get_deck(request, pk):
    return get_object_or_404(Deck.objects.select_related("format"), pk=pk, owner=request.user)


def deck_list(request):
    decks = (
        Deck.objects.filter(owner=request.user)
        .select_related("format")
        .annotate(cards=Sum("slots__quantity"), slot_count=Count("slots"))
        .prefetch_related("slots__card")
    )
    short = ownership.overcommitted(request.user)
    short_by_deck = {}
    for item in short:
        for deck_id, _name, _n in item.decks:
            short_by_deck[deck_id] = short_by_deck.get(deck_id, 0) + 1
    rows = [
        {
            "deck": d,
            "commanders": [s.card for s in d.slots.all() if s.board == DeckSlot.Board.COMMANDER],
            "warnings": short_by_deck.get(d.pk, 0),
        }
        for d in decks
    ]
    return render(request, "decks/list.html", {"rows": rows, "short": short})


def deck_new(request):
    form = DeckForm(request.POST or None, owner=request.user)
    if request.method == "POST" and form.is_valid():
        deck = form.save(commit=False)
        deck.owner = request.user
        deck.save()
        messages.success(request, f"Created {deck.name}. Add cards below or paste a list.")
        return redirect("decks:edit", pk=deck.pk)
    return render(request, "decks/form.html", {"form": form, "title": "New deck"})


def deck_settings(request, pk):
    deck = _get_deck(request, pk)
    form = DeckForm(request.POST or None, instance=deck, owner=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Deck settings saved.")
        return redirect("decks:view", pk=deck.pk)
    return render(request, "decks/form.html", {"form": form, "title": f"{deck.name}: settings", "deck": deck})


def deck_delete(request, pk):
    deck = _get_deck(request, pk)
    if request.method == "POST":
        name = deck.name
        deck.delete()
        messages.success(request, f"Deleted {name}. Your collection is unchanged.")
        return redirect("decks:list")
    return render(request, "decks/delete.html", {"deck": deck})


def deck_view(request, pk):
    deck = _get_deck(request, pk)
    statuses = ownership.slot_statuses(deck)
    groups = grouped_slots(deck, statuses)
    counts = {k: sum(s.quantity for s in v) for k, v in groups.items()}
    return render(
        request,
        "decks/view.html",
        {
            "deck": deck,
            "groups": groups,
            "counts": counts,
            "total": deck.card_count() - deck.card_count(DeckSlot.Board.SIDEBOARD),
            "identity": deck_identity(deck),
            "images": request.GET.get("images") == "1",
            "short": ownership.overcommitted(request.user, deck),
            "missing_count": sum(1 for s in statuses.values() if s.status == "missing"),
        },
    )


def deck_edit(request, pk):
    deck = _get_deck(request, pk)
    statuses = ownership.slot_statuses(deck)
    groups = grouped_slots(deck, statuses)
    for slots in groups.values():
        for slot in slots:
            slot.form = SlotForm(instance=slot, prefix=f"s{slot.pk}")
    return render(
        request,
        "decks/edit.html",
        {
            "deck": deck,
            "groups": groups,
            "add_form": AddSlotForm(),
            "total": deck.card_count() - deck.card_count(DeckSlot.Board.SIDEBOARD),
            "identity": deck_identity(deck),
            "short": ownership.overcommitted(request.user, deck),
        },
    )


@require_POST
def slot_add(request, pk):
    deck = _get_deck(request, pk)
    form = AddSlotForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a card name and quantity.")
        return redirect("decks:edit", pk=deck.pk)
    name = form.cleaned_data["name"].strip()
    lines = decklist.match_decklist([decklist.ParsedLine(0, name, form.cleaned_data["quantity"], name, form.cleaned_data["board"])])
    item = lines[0]
    if not item.card_id:
        hint = f" Did you mean {', '.join(item.suggestions)}?" if item.suggestions else ""
        messages.error(request, f"No card called “{name}”.{hint}")
        return redirect("decks:edit", pk=deck.pk)
    slot, created = DeckSlot.objects.get_or_create(
        deck=deck, card_id=item.card_id, board=item.board, defaults={"quantity": item.quantity}
    )
    if not created:
        slot.quantity += item.quantity
        slot.save(update_fields=["quantity"])
    preferred = decklist.preferred_printings(request.user, [item]).get(item.card_id)
    if preferred and not slot.preferred_printing_id:
        slot.preferred_printing_id = preferred
        slot.save(update_fields=["preferred_printing"])
    messages.success(request, f"Added {item.quantity}× {item.card_name}.")
    return redirect("decks:edit", pk=deck.pk)


@require_POST
def slot_update(request, pk, slot_pk):
    deck = _get_deck(request, pk)
    slot = get_object_or_404(DeckSlot, pk=slot_pk, deck=deck)
    form = SlotForm(request.POST, instance=slot, prefix=f"s{slot.pk}")
    if form.is_valid():
        clash = DeckSlot.objects.filter(deck=deck, card=slot.card, board=form.cleaned_data["board"]).exclude(pk=slot.pk).first()
        if clash:
            clash.quantity += form.cleaned_data["quantity"]
            clash.save(update_fields=["quantity"])
            slot.delete()
        else:
            form.save()
    else:
        messages.error(request, "Quantity must be at least 1.")
    return redirect("decks:edit", pk=deck.pk)


@require_POST
def slot_remove(request, pk, slot_pk):
    deck = _get_deck(request, pk)
    slot = get_object_or_404(DeckSlot.objects.select_related("card"), pk=slot_pk, deck=deck)
    slot.delete()
    messages.success(request, f"Removed {slot.card.name}.")
    return redirect("decks:edit", pk=deck.pk)


def deck_paste(request):
    initial = {}
    if deck_id := request.GET.get("deck"):
        initial = {"mode": PasteDeckForm.MODE_REPLACE, "deck": deck_id}
    form = PasteDeckForm(request.POST or None, owner=request.user, initial=initial)
    lines = None
    if request.method == "POST" and form.is_valid():
        lines = decklist.match_decklist(decklist.parse_decklist(form.cleaned_data["text"]))
        if not lines:
            form.add_error("text", "No cards found in that text.")
        elif request.POST.get("action") == "save":
            deck = _save_pasted(request.user, form.cleaned_data, lines)
            skipped = sum(1 for i in lines if not i.card_id)
            messages.success(request, f"Saved {deck.name}." + (f" {skipped} unknown lines were skipped." if skipped else ""))
            return redirect("decks:view", pk=deck.pk)
    return render(
        request,
        "decks/paste.html",
        {
            "form": form,
            "lines": lines,
            "matched": sum(i.quantity for i in lines or [] if i.card_id),
            "unmatched": [i for i in lines or [] if not i.card_id],
        },
    )


@transaction.atomic
def _save_pasted(owner, data, lines):
    mode = data["mode"]
    if mode == PasteDeckForm.MODE_NEW:
        deck = Deck.objects.create(owner=owner, name=data["name"].strip(), format=data["format"])
    else:
        deck = data["deck"]
        if mode == PasteDeckForm.MODE_REPLACE:
            deck.slots.all().delete()
    preferred = decklist.preferred_printings(owner, lines)
    for (card_id, board), qty in decklist.slots_from_lines(lines).items():
        slot, created = DeckSlot.objects.get_or_create(
            deck=deck,
            card_id=card_id,
            board=board,
            defaults={"quantity": qty, "preferred_printing_id": preferred.get(card_id)},
        )
        if not created:
            slot.quantity += qty
            slot.save(update_fields=["quantity"])
    return deck

