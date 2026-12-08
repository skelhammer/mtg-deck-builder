"""Wish lists: cards wanted but not owned, with prices, and a way to move them into the collection once bought."""

from collections import Counter, defaultdict

from django.db import transaction
from django.db.models import Sum

from cards.models import Card, Printing

from . import binders as binder_ops
from . import ownership
from .models import WishItem, WishList


def get_list(owner, name):
    name = binder_ops.clean_name(name) or "Wish list"
    return WishList.objects.get_or_create(owner=owner, name=name)[0]


def add(wishlist, card, quantity=1, printing=None, foil=False):
    item, created = WishItem.objects.get_or_create(
        wishlist=wishlist, card=card, foil=foil, defaults={"quantity": quantity, "printing": printing}
    )
    if not created:
        item.quantity = min(999, item.quantity + quantity)
        if printing:
            item.printing = printing
        item.save(update_fields=["quantity", "printing"])
    return item


def cheapest(cards):
    """{card id: lowest normal price over its printings}."""
    best = {}
    for card_id, price in Printing.objects.filter(card__in=cards, price_retail__isnull=False).values_list("card_id", "price_retail"):
        if card_id not in best or price < best[card_id]:
            best[card_id] = price
    return best


def priced(items, owner):
    """Annotate each item with .price (each), .total, .owned (copies of the card owned)."""
    items = list(items)
    low = cheapest([i.card_id for i in items])
    owned = ownership.owned_counts(owner, [str(i.card_id) for i in items])
    for i in items:
        price = i.printing.price_for("foil" if i.foil else "nonfoil") if i.printing else None
        i.price = price if price is not None else low.get(i.card_id)
        i.total = (i.price or 0) * i.quantity
        i.owned = owned.get(str(i.card_id), 0)
        i.shown_printing = i.printing or i.card.default_printing
    return items


def summaries(owner):
    lists = list(WishList.objects.filter(owner=owner).prefetch_related("items__card__default_printing", "items__printing"))
    for wl in lists:
        items = priced(wl.items.all(), owner)
        wl.count = sum(i.quantity for i in items)
        wl.total = sum(i.total for i in items)
        wl.cover = max(items, key=lambda i: i.price or 0).shown_printing if items else None
    return lists


@transaction.atomic
def from_deck(deck):
    """A deck's buy list: the copies it uses beyond what's owned (proxies left out)."""
    from .ownership import slot_statuses

    wanted = Counter()
    statuses = slot_statuses(deck)
    for slot in deck.slots.select_related("card"):
        state = statuses.get(slot.pk)
        if not state or slot.is_proxy or slot.card.is_basic_land:
            continue
        if state.status == "missing":
            wanted[slot.card] += slot.quantity
        elif state.status == "short":
            wanted[slot.card] += max(1, state.used - state.available)
    wishlist = get_list(deck.owner, f"{deck.name}: to buy")
    wishlist.items.all().delete()
    for card, n in wanted.items():
        WishItem.objects.create(wishlist=wishlist, card=card, quantity=n)
    return wishlist, sum(wanted.values())


@transaction.atomic
def got_it(item, location, finish=None):
    """Bought: the card goes into a binder of the collection and leaves the list."""
    printing = item.printing or item.card.default_printing or item.card.printings.first()
    binder_ops.add_copies(item.wishlist.owner, printing, item.quantity, location, finish=finish or ("foil" if item.foil else "nonfoil"))
    item.delete()
    return printing


@transaction.atomic
def import_rows(owner, rows, replace=True):
    """ManaBox wish-list binders from an import: each becomes (or refreshes) a wish list of the same name."""
    by_binder = defaultdict(Counter)
    for row in rows:
        if row.owned or not row.printing_id:
            continue
        name = row.binder or "Wish list"
        key = (row.printing_id, row.finish != "nonfoil")
        by_binder[name][key] += row.quantity
    printings = {str(p.pk): p for p in Printing.objects.filter(pk__in={k[0] for c in by_binder.values() for k in c})}
    made = 0
    for name, counts in by_binder.items():
        wishlist = get_list(owner, name)
        if replace:
            wishlist.items.all().delete()
        for (printing_id, foil), qty in counts.items():
            printing = printings.get(printing_id)
            if printing:
                add(wishlist, printing.card, qty, printing=printing, foil=bool(foil))
                made += qty
    return made
