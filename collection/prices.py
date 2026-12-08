"""Price history for the cards people care about, the collection's biggest price changes, and
wish-list price alerts. Points are recorded at each card-data sync (Scryfall's prices are a day
old and it keeps no history of its own)."""

import datetime as dt
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from cards.models import Card, Printing, PricePoint

from .models import DeckSlot, Finish, OwnedCopy, WishItem
from .wishlists import cheapest


def tracked_printings():
    """Printings someone owns, wants, or plays in a deck (their chosen version, else the card's usual one)."""
    ids = set(OwnedCopy.objects.values_list("printing_id", flat=True).distinct())
    ids |= set(WishItem.objects.filter(printing__isnull=False).values_list("printing_id", flat=True))
    ids |= set(DeckSlot.all_objects.filter(preferred_printing__isnull=False).values_list("preferred_printing_id", flat=True))
    cards = set(WishItem.objects.filter(printing__isnull=True).values_list("card_id", flat=True))
    cards |= set(DeckSlot.all_objects.filter(preferred_printing__isnull=True).values_list("card_id", flat=True))
    ids |= set(Card.objects.filter(pk__in=cards, default_printing__isnull=False).values_list("default_printing_id", flat=True))
    return ids


def record_prices(day=None):
    """Save today's prices of the tracked printings (one point a day; a second sync the same day updates it)."""
    day = day or timezone.localdate()
    rows = [
        PricePoint(printing_id=pk, day=day, usd=usd, usd_foil=foil, usd_etched=etched)
        for pk, usd, foil, etched in Printing.objects.filter(pk__in=tracked_printings())
        .values_list("pk", "price_retail", "price_retail_foil", "price_retail_etched")
        if usd is not None or foil is not None or etched is not None
    ]
    PricePoint.objects.bulk_create(rows, batch_size=2000, update_conflicts=True,
                                   unique_fields=["printing", "day"], update_fields=["usd", "usd_foil", "usd_etched"])
    return len(rows)


def history(printing, finish="nonfoil"):
    """[(day, price)] for one printing and finish, oldest first, days without a price left out."""
    return [(p.day, p.price(finish)) for p in printing.price_points.all() if p.price(finish) is not None]


class Point:
    """What the line chart reads: a value and a moment."""

    def __init__(self, day, value):
        self.value = value
        self.taken_at = timezone.make_aware(dt.datetime.combine(day, dt.time(12)))
        self.cards = None


def chart_points(printing, finish="nonfoil"):
    return [Point(day, price) for day, price in history(printing, finish)]


def movers(owner, days=7, limit=8):
    """The owned cards whose price moved most over ``days`` (by the change in what your copies are worth)."""
    copies = list(OwnedCopy.objects.filter(owner=owner).select_related("printing__card"))
    if not copies:
        return {"up": [], "down": [], "days": days}
    today = timezone.localdate()
    since = today - dt.timedelta(days=days)
    points = {}
    for p in PricePoint.objects.filter(printing__in={c.printing_id for c in copies}, day__gte=since - dt.timedelta(days=days)):
        points.setdefault(p.printing_id, []).append(p)
    rows = {}
    for c in copies:
        pts = sorted(points.get(c.printing_id, []), key=lambda p: p.day)
        old = [p for p in pts if p.day <= since]
        if not pts or not old:
            continue
        then, now = old[-1].price(c.finish), pts[-1].price(c.finish)
        if then is None or now is None or then == now:
            continue
        key = (c.printing_id, c.finish)
        row = rows.setdefault(key, {"printing": c.printing, "card": c.printing.card, "finish": c.finish,
                                    "then": then, "now": now, "quantity": 0})
        row["quantity"] += c.quantity
    for r in rows.values():
        r["diff"] = r["now"] - r["then"]
        r["total"] = r["diff"] * r["quantity"]
        r["pct"] = (r["diff"] / r["then"] * 100) if r["then"] else None
    ranked = sorted(rows.values(), key=lambda r: r["total"])
    return {
        "up": [r for r in reversed(ranked) if r["total"] > 0][:limit],
        "down": [r for r in ranked if r["total"] < 0][:limit],
        "days": days,
    }


def check_alerts(now=None):
    """Mark wish-list items whose price fell to their alert (or below). Returns how many fired."""
    now = now or timezone.now()
    items = list(WishItem.objects.filter(alert_below__isnull=False, alert_hit_at__isnull=True).select_related("printing"))
    low = cheapest([i.card_id for i in items if not i.printing_id])
    fired = 0
    for i in items:
        price = i.printing.price_for("foil" if i.foil else "nonfoil") if i.printing else low.get(i.card_id)
        if price is not None and price <= i.alert_below:
            i.alert_hit_at, i.alert_price = now, price
            i.save(update_fields=["alert_hit_at", "alert_price"])
            fired += 1
    return fired


def alerts(owner):
    """The owner's fired price alerts, newest first."""
    return list(
        WishItem.objects.filter(wishlist__owner=owner, alert_hit_at__isnull=False)
        .select_related("card", "wishlist").order_by("-alert_hit_at")
    )
