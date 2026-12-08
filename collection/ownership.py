"""Ownership rules: how many copies of a card are owned versus used by decks.

* Available = sum of OwnedCopy.quantity across every printing of the card.
* Used = sum of non-proxy DeckSlot.quantity across every deck.
* Used > available (and at least one owned) -> a warning naming the decks.
* Not owned at all -> the card belongs on the buy list.
* Basic lands are assumed to be in unlimited supply and never warn.
* MTG Arena decks use the Arena collection instead, where one copy serves every deck:
  a card is short only when this deck alone needs more copies than are owned there.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import Sum

from .models import DeckSlot, OwnedCopy


@dataclass
class CardUsage:
    card_id: str
    name: str
    available: int = 0
    used: int = 0
    decks: list = field(default_factory=list)  # [(deck id, deck name, quantity)]

    @property
    def short(self):
        return self.used > self.available

    @property
    def missing(self):
        return max(self.used - self.available, 0)

    def message(self):
        names = ", ".join(name for _, name, _ in self.decks)
        deck_word = "deck" if len(self.decks) == 1 else "decks"
        return f"{self.name}: own {self.available}, used in {len(self.decks)} {deck_word} ({names})"


def owned_counts(owner, card_ids=None):
    qs = OwnedCopy.objects.filter(owner=owner)
    if card_ids is not None:
        qs = qs.filter(printing__card_id__in=card_ids)
    return {
        str(row["printing__card_id"]): row["n"]
        for row in qs.values("printing__card_id").annotate(n=Sum("quantity"))
    }


def usage(owner, card_ids=None):
    """{card id: CardUsage} for every non-basic card used (non-proxy) in the owner's decks."""
    slots = DeckSlot.objects.filter(deck__owner=owner, deck__platform="paper", is_proxy=False).exclude(
        card__type_line__startswith="Basic "
    )
    if card_ids is not None:
        slots = slots.filter(card_id__in=card_ids)
    result = {}
    for row in (
        slots.values("card_id", "card__name", "deck_id", "deck__name")
        .annotate(n=Sum("quantity"))
        .order_by("card__name", "deck__name")
    ):
        cid = str(row["card_id"])
        item = result.setdefault(cid, CardUsage(cid, row["card__name"]))
        item.used += row["n"]
        item.decks.append((row["deck_id"], row["deck__name"], row["n"]))
    owned = owned_counts(owner, list(result))
    for cid, item in result.items():
        item.available = owned.get(cid, 0)
    return result


def overcommitted(owner, deck=None):
    """Cards owned at least once but used more times than owned, optionally only those in ``deck``."""
    card_ids = None
    if deck is not None:
        card_ids = list(deck.slots.filter(is_proxy=False).values_list("card_id", flat=True))
    items = usage(owner, card_ids)
    return [u for u in items.values() if u.available > 0 and u.short]


def not_owned(owner, deck=None):
    """Cards decks use (non-proxy) that the owner has no copy of."""
    card_ids = None
    if deck is not None:
        card_ids = list(deck.slots.filter(is_proxy=False).values_list("card_id", flat=True))
    return [u for u in usage(owner, card_ids).values() if u.available == 0]


@dataclass
class SlotStatus:
    status: str  # owned / short / missing / proxy / basic
    available: int
    used: int
    other_decks: list


def slot_statuses(deck):
    """{slot id: SlotStatus} for every slot in a deck."""
    if deck.on_arena:
        return _arena_statuses(deck)
    slots = list(deck.slots.select_related("card"))
    items = usage(deck.owner, [s.card_id for s in slots])
    owned = owned_counts(deck.owner, [s.card_id for s in slots])
    result = {}
    for slot in slots:
        cid = str(slot.card_id)
        available = owned.get(cid, 0)
        item = items.get(cid)
        others = [name for did, name, _ in (item.decks if item else []) if did != deck.pk]
        if slot.card.is_basic_land:
            status = "basic"
        elif slot.is_proxy:
            status = "proxy"
        elif available == 0:
            status = "missing"
        elif item and item.short:
            status = "short"
        else:
            status = "owned"
        result[slot.pk] = SlotStatus(status, available, item.used if item else 0, others)
    return result


def _arena_statuses(deck):
    from .arena import counts as arena_counts

    slots = list(deck.slots.select_related("card"))
    owned = arena_counts(deck.owner, [s.card_id for s in slots])
    needed = defaultdict(int)
    for slot in slots:
        needed[str(slot.card_id)] += slot.quantity
    result = {}
    for slot in slots:
        cid = str(slot.card_id)
        available, used = owned.get(cid, 0), needed[cid]
        if slot.card.is_basic_land:
            status = "basic"
        elif slot.is_proxy:
            status = "proxy"
        elif available == 0:
            status = "missing"
        elif available < used:
            status = "short"
        else:
            status = "owned"
        result[slot.pk] = SlotStatus(status, available, used, [])
    return result
