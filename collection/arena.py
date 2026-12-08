"""MTG Arena: the Arena collection (a count per card), and what an Arena deck costs in wildcards.

An Arena collection export is a CSV with a card name column and a count column, such as
``Id,Name,Set,Color,Rarity,Count,PrintCount`` (Count is the total across printings, PrintCount
the copies of that one printing). Files with only a per-printing count are added up by name.
"""

import csv
import io
from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction

from . import decklist
from .models import ArenaCard

RARITIES = ["mythic", "rare", "uncommon", "common"]
NAME_HEADERS = ("name", "card name", "card")
COUNT_HEADERS = ("count", "quantity", "qty", "owned", "amount")


class ArenaFileError(ValueError):
    pass


@dataclass
class ArenaImport:
    cards: int = 0  # different cards matched
    copies: int = 0
    unmatched: list = field(default_factory=list)  # names not found (Alchemy-only cards and the like)


def read_counts(text):
    """{name: count} from an Arena collection CSV."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise ArenaFileError("The file is empty.")
    headers = [h.strip().lower() for h in rows[0]]
    name_col = next((headers.index(h) for h in NAME_HEADERS if h in headers), None)
    count_col = next((headers.index(h) for h in COUNT_HEADERS if h in headers), None)
    if name_col is None or count_col is None:
        raise ArenaFileError("This doesn't look like an Arena collection: it needs a Name column and a Count column.")
    # Count is already the total across printings when a per-printing column sits beside it.
    total_given = "printcount" in headers or "print count" in headers
    counts = Counter()
    for cells in rows[1:]:
        if len(cells) <= max(name_col, count_col) or not cells[name_col].strip():
            continue
        try:
            n = int(cells[count_col])
        except ValueError:
            continue
        name = cells[name_col].strip()
        counts[name] = max(counts[name], n) if total_given else counts[name] + n
    return counts


@transaction.atomic
def import_collection(owner, text):
    counts = read_counts(text)
    lines = decklist.match_decklist([decklist.ParsedLine(i, name, n, name, "main") for i, (name, n) in enumerate(counts.items())])
    by_card = Counter()
    result = ArenaImport()
    for line in lines:
        if line.card_id:
            by_card[line.card_id] = max(by_card[line.card_id], line.quantity)  # front and full names of one card
        else:
            result.unmatched.append(line.name)
    ArenaCard.objects.filter(owner=owner).delete()
    ArenaCard.objects.bulk_create([ArenaCard(owner=owner, card_id=cid, count=n) for cid, n in by_card.items() if n > 0])
    result.cards = sum(1 for n in by_card.values() if n > 0)
    result.copies = sum(by_card.values())
    result.unmatched.sort()
    return result


def counts(owner, card_ids=None):
    qs = ArenaCard.objects.filter(owner=owner)
    if card_ids is not None:
        qs = qs.filter(card_id__in=card_ids)
    return {str(cid): n for cid, n in qs.values_list("card_id", "count")}


def wildcards(deck, statuses):
    """What finishing an Arena deck costs: {rarity: copies} to craft, and the cards that aren't on Arena."""
    need = Counter()
    off_arena = []
    seen = set()
    for slot in deck.slots.select_related("card"):
        card = slot.card
        if card.pk in seen or card.is_basic_land:
            continue
        seen.add(card.pk)
        if not card.arena_rarity:
            off_arena.append(card.name)
            continue
        state = statuses.get(slot.pk)
        if state and state.status in ("missing", "short"):
            need[card.arena_rarity] += state.used - state.available
    return {"need": [(r, need[r]) for r in RARITIES if need[r]], "total": sum(need.values()), "off_arena": sorted(off_arena)}


def owned_on_arena(owner, card):
    return ArenaCard.objects.filter(owner=owner, card=card).values_list("count", flat=True).first() or 0


def has_collection(owner):
    return ArenaCard.objects.filter(owner=owner).exists()

