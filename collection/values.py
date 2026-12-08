"""Value history: what the collection and each deck were worth over time.

A snapshot is taken after every card-data sync (new prices) and every import (new cards). Two
snapshots on the same day collapse into the later one, so the history keeps one point a day.
"""

import datetime as dt
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.utils import timezone

from .models import Deck, DeckSlot, OwnedCopy, ValueSnapshot


def collection_value(owner):
    from .views import unit_price_expr

    row = OwnedCopy.objects.filter(owner=owner).annotate(unit=unit_price_expr()).aggregate(
        value=Sum(ExpressionWrapper(F("unit") * F("quantity"), output_field=DecimalField(max_digits=12, decimal_places=2))),
        cards=Sum("quantity"),
    )
    return row["value"] or Decimal(0), row["cards"] or 0


def deck_value(deck):
    """Like the deck page: each slot at its chosen printing's normal price, sideboard left out."""
    total, cards = Decimal(0), 0
    for slot in deck.slots.exclude(board=DeckSlot.Board.SIDEBOARD).select_related("preferred_printing", "card__default_printing"):
        printing = slot.preferred_printing or slot.card.default_printing
        total += (printing.price_retail or 0) * slot.quantity if printing else 0
        cards += slot.quantity
    return total, cards


def _record(owner, deck, value, cards, now):
    today = timezone.localtime(now).date()
    last = ValueSnapshot.objects.filter(owner=owner, deck=deck).order_by("-taken_at").first()
    if last and timezone.localtime(last.taken_at).date() == today:
        last.taken_at, last.value, last.cards = now, value, cards
        last.save(update_fields=["taken_at", "value", "cards"])
    else:
        ValueSnapshot.objects.create(owner=owner, deck=deck, taken_at=now, value=value, cards=cards)


def snapshot(owner, now=None):
    now = now or timezone.now()
    if OwnedCopy.objects.filter(owner=owner).exists():
        _record(owner, None, *collection_value(owner), now)
    for deck in Deck.objects.filter(owner=owner, platform=Deck.Platform.PAPER):
        _record(owner, deck, *deck_value(deck), now)


def snapshot_everyone(now=None):
    for owner in get_user_model().objects.filter(is_active=True):
        snapshot(owner, now)


def series(owner, deck=None):
    return list(ValueSnapshot.objects.filter(owner=owner, deck=deck).order_by("taken_at"))


# --------------------------------------------------------------------------- chart geometry

# The plot is drawn in a 1000 x 300 box stretched to fit; labels and dots are HTML, placed by
# percent, so text and markers keep their size on any screen.
W, H, PAD = 1000, 300, 12


def _nice_step(span):
    raw = span / 4 or 1
    mag = 10 ** (len(str(int(raw))) - 1)
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _day(moment, year=False):
    text = timezone.localtime(moment).strftime("%b %d, %Y" if year else "%b %d")
    return text.replace(" 0", " ")


def chart(points):
    """Geometry for a one-series line chart, or None with fewer than two points."""
    if len(points) < 2:
        return None
    values = [float(p.value) for p in points]
    lo, hi = min(values), max(values)
    step = _nice_step(hi - lo if hi > lo else max(hi, 1) * 0.1)
    y0 = (lo // step) * step
    y1 = y0 + step * max(1, -(-(hi - y0) // step))
    t0, t1 = points[0].taken_at.timestamp(), points[-1].taken_at.timestamp()

    def x(p):
        return W * ((p.taken_at.timestamp() - t0) / (t1 - t0) if t1 > t0 else 0)

    def y(v):
        return PAD + (H - 2 * PAD) * (1 - (v - y0) / (y1 - y0))

    coords = [(round(x(p), 1), round(y(float(p.value)), 1)) for p in points]
    ticks = []
    v = y0
    while v <= y1 + step / 2:
        ticks.append({"y": round(y(v), 1), "top": round(100 * y(v) / H, 2), "label": f"${v:,.0f}"})
        v += step
    line = " L".join(f"{a},{b}" for a, b in coords)
    return {
        "w": W, "h": H,
        "path": "M" + line,
        "area": f"M{coords[0][0]},{H} L{line} L{coords[-1][0]},{H} Z",
        "ticks": ticks,
        "end": {"left": round(100 * coords[-1][0] / W, 2), "top": round(100 * coords[-1][1] / H, 2)},
        "points": [{"x": a, "left": round(100 * a / W, 2), "top": round(100 * b / H, 2), "date": _day(p.taken_at, True),
                    "value": f"${p.value:,.2f}", "cards": p.cards} for (a, b), p in zip(coords, points)],
        "first": _day(points[0].taken_at),
        "last": _day(points[-1].taken_at),
    }


def change(points, days=None):
    """(amount, percent) from the first point (or the last point at least ``days`` old) to now."""
    if len(points) < 2:
        return None
    now = points[-1]
    base = points[0]
    if days:
        cutoff = now.taken_at - dt.timedelta(days=days)
        older = [p for p in points if p.taken_at <= cutoff]
        if not older:
            return None
        base = older[-1]
    diff = now.value - base.value
    pct = (diff / base.value * 100) if base.value else None
    return {"amount": diff, "pct": pct, "since": base.taken_at}
