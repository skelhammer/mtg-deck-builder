"""Exports: the collection as a ManaBox-style CSV (this app and ManaBox both read it back), decks and wish lists as text or CSV."""

import csv
import io

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.text import slugify

from .models import Condition, Deck, DeckSlot, Finish, OwnedCopy, WishList

COLLECTION_HEADERS = ["Binder Name", "Binder Type", "Name", "Set code", "Set name", "Collector number", "Foil",
                      "Rarity", "Quantity", "Scryfall ID", "Condition", "Language"]
CONDITIONS = {Condition.NM: "near_mint", Condition.LP: "lightly_played", Condition.MP: "moderately_played",
              Condition.HP: "heavily_played", Condition.DMG: "damaged"}
FINISHES = {Finish.NONFOIL: "normal", Finish.FOIL: "foil", Finish.ETCHED: "etched"}


def _csv_response(name, headers, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    writer.writerows(rows)
    response = HttpResponse("﻿" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    return response


def _text_response(name, text):
    response = HttpResponse(text, content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.txt"'
    return response


def collection_rows(owner, location=None):
    deck_binders = set(Deck.objects.filter(owner=owner).exclude(source_binder="").values_list("source_binder", flat=True))
    copies = OwnedCopy.objects.filter(owner=owner).select_related("printing", "printing__card")
    if location is not None:
        copies = copies.filter(location=location)
    for c in copies.order_by("location", "printing__card__name", "printing__set_code"):
        p = c.printing
        yield [c.location, "deck" if c.location in deck_binders else "binder", p.card.name, p.set_code.upper(), p.set_name,
               p.collector_number, FINISHES.get(c.finish, "normal"), p.rarity, c.quantity, str(p.pk),
               CONDITIONS.get(c.condition, "near_mint"), c.language]


def export_collection(request):
    location = request.GET.get("binder")
    location = None if location is None else ("" if location == "-" else location)
    name = f"collection-{slugify(location) or 'no-binder'}" if location is not None else "collection"
    return _csv_response(name, COLLECTION_HEADERS, collection_rows(request.user, location))


def deck_lines(deck):
    sections = [("Commander", DeckSlot.Board.COMMANDER), ("Deck", DeckSlot.Board.MAIN), ("Sideboard", DeckSlot.Board.SIDEBOARD)]
    slots = list(deck.slots.select_related("card", "preferred_printing").order_by("card__name"))
    return [(title, [s for s in slots if s.board == board]) for title, board in sections]


def export_deck(request, pk, kind):
    deck = get_object_or_404(Deck, pk=pk, owner=request.user)
    name = slugify(deck.name) or "deck"
    if kind == "csv":
        rows = []
        for title, slots in deck_lines(deck):
            for s in slots:
                p = s.preferred_printing
                rows.append([s.quantity, s.card.name, p.set_code.upper() if p else "", p.collector_number if p else "", title, "yes" if s.is_proxy else ""])
        return _csv_response(name, ["Quantity", "Name", "Set code", "Collector number", "Board", "Proxy"], rows)
    text = []
    for title, slots in deck_lines(deck):
        if not slots:
            continue
        text.append(title)
        for s in slots:
            p = s.preferred_printing
            text.append(f"{s.quantity} {s.card.name}" + (f" ({p.set_code.upper()}) {p.collector_number}" if p else ""))
        text.append("")
    return _text_response(name, "\n".join(text))


def export_wishlist(request, pk):
    wl = get_object_or_404(WishList, pk=pk, owner=request.user)
    lines = []
    for i in wl.items.select_related("card", "printing"):
        suffix = f" [{i.printing.set_code.upper()}]" if i.printing else ""
        lines.append(f"{i.quantity} {i.card.name}{suffix}{' *F*' if i.foil else ''}")
    return _text_response(slugify(wl.name) or "wish-list", "\n".join(lines) + "\n")
