"""Parse pasted decklists (MTG Arena, Moxfield, MTGO-style text) into deck slots."""

import re
from collections import Counter
from dataclasses import dataclass

from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import Sum

from cards.models import Card, Printing

from .importing import card_name_index
from .models import DeckSlot, OwnedCopy

SECTIONS = {
    "commander": DeckSlot.Board.COMMANDER,
    "commanders": DeckSlot.Board.COMMANDER,
    "deck": DeckSlot.Board.MAIN,
    "main": DeckSlot.Board.MAIN,
    "mainboard": DeckSlot.Board.MAIN,
    "main deck": DeckSlot.Board.MAIN,
    "sideboard": DeckSlot.Board.SIDEBOARD,
    "companion": DeckSlot.Board.SIDEBOARD,
    "maybeboard": DeckSlot.Board.MAYBE,
    "maybe": DeckSlot.Board.MAYBE,
    "considering": DeckSlot.Board.MAYBE,
}
IGNORED_SECTIONS = {"about", "tokens"}

# "1 Sol Ring", "1x Sol Ring", "Sol Ring", "1 Sol Ring (CMR) 472", "1 Sol Ring (CMR) 472 *F*"
LINE = re.compile(
    r"^(?:(?P<qty>\d+)\s*x?\s+)?(?P<name>.+?)"
    r"(?:\s+\((?P<set>[A-Za-z0-9]{2,6})\)(?:\s+(?P<number>[^\s*]+))?)?"
    r"(?:\s+\*[A-Za-z]+\*)*\s*$"
)


@dataclass
class ParsedLine:
    line: int
    text: str
    quantity: int
    name: str
    board: str
    set_code: str = ""
    collector_number: str = ""
    card_id: str = ""
    card_name: str = ""
    suggestions: tuple = ()


def parse_decklist(text):
    """Return [ParsedLine]. Section headers switch boards; comments and blank lines are skipped."""
    board = DeckSlot.Board.MAIN
    skipping = False
    parsed = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith(("//", "#")):
            continue
        header = line.rstrip(":").strip().lower()
        if header in SECTIONS:
            board, skipping = SECTIONS[header], False
            continue
        if header in IGNORED_SECTIONS:
            skipping = True
            continue
        if skipping or header.startswith("name "):
            continue
        line_board = board
        if line.upper().startswith("SB:"):
            line, line_board = line[3:].strip(), DeckSlot.Board.SIDEBOARD
        match = LINE.match(line)
        if not match:
            continue
        parsed.append(
            ParsedLine(
                line=number,
                text=raw.strip(),
                quantity=int(match["qty"] or 1),
                name=match["name"].strip(),
                board=line_board,
                set_code=(match["set"] or "").lower(),
                collector_number=match["number"] or "",
            )
        )
    return parsed


def match_decklist(lines):
    names = card_name_index()
    for item in lines:
        key = item.name.lower()
        card_id = names.get(key) or names.get(key.split(" // ")[0])
        if card_id:
            item.card_id = card_id
            continue
        item.suggestions = tuple(
            Card.objects.annotate(sim=TrigramSimilarity("name", item.name))
            .filter(sim__gt=0.3)
            .order_by("-sim")
            .values_list("name", flat=True)[:3]
        )
    found = {str(c.pk): c.name for c in Card.objects.filter(pk__in={i.card_id for i in lines if i.card_id})}
    for item in lines:
        item.card_name = found.get(item.card_id, "")
    return lines


def slots_from_lines(lines):
    """{(card_id, board): quantity}, merging repeated lines."""
    totals = Counter()
    for item in lines:
        if item.card_id:
            totals[(item.card_id, item.board)] += item.quantity
    return totals


def preferred_printings(owner, lines):
    """{card_id: printing_id}: the printing named in the list, else the owned printing with most copies."""
    chosen = {}
    named = [(i.card_id, i.set_code, i.collector_number) for i in lines if i.card_id and i.set_code]
    for card_id, set_code, number in named:
        qs = Printing.objects.filter(card_id=card_id, set_code=set_code)
        printing = (qs.filter(collector_number=number).first() if number else None) or qs.first()
        if printing:
            chosen[card_id] = str(printing.pk)
    ids = {i.card_id for i in lines if i.card_id} - set(chosen)
    owned = (
        OwnedCopy.objects.filter(owner=owner, printing__card_id__in=ids)
        .values("printing__card_id", "printing_id")
        .annotate(n=Sum("quantity"))
        .order_by("printing__card_id", "-n")
    )
    for row in owned:
        chosen.setdefault(str(row["printing__card_id"]), str(row["printing_id"]))
    return chosen
