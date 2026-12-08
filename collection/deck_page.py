"""The deck page's ways of looking at a deck: grouping and sorting the cards, the Stats tab, and the Info tab's value."""

import re
from collections import Counter, OrderedDict
from decimal import Decimal

from cards.models import COLORS, Token

from .models import DeckSlot
from .roles import BY_KEY, SHOWN

GROUPINGS = OrderedDict([("type", "Type"), ("mv", "Mana value"), ("color", "Color"), ("job", "Job"), ("tag", "Tag"), ("own", "Owned")])
SORTS = OrderedDict([("name", "Name"), ("mv", "Mana value"), ("price", "Price")])
COLOR_NAMES = OrderedDict([("W", "White"), ("U", "Blue"), ("B", "Black"), ("R", "Red"), ("G", "Green"), ("M", "Multicolor"), ("C", "Colorless")])
CURVE_LABELS = ["0", "1", "2", "3", "4", "5", "6", "7+"]


def unit_price(slot):
    """Price of one copy as the deck plays it (foil if the copies in the binder are foil)."""
    if not slot.printing:
        return None
    return slot.printing.price_for("foil" if getattr(slot, "foil", False) else "nonfoil")


def color_key(card):
    """W/U/B/R/G for one color, M for more, C for none."""
    colors = [c for c in COLORS if c in card.colors]
    return colors[0] if len(colors) == 1 else "M" if colors else "C"


def _sorter(sort):
    if sort == "mv":
        return lambda s: (float(s.card.mana_value), s.card.name.lower())
    if sort == "price":
        return lambda s: (-(s.price or 0), s.card.name.lower())
    return lambda s: s.card.name.lower()


def prepare(s):
    """Price and color key of one deck card, as the card views show them."""
    s.price = unit_price(s)
    s.line_price = (s.price or 0) * s.quantity
    s.ck = "L" if s.is_land else color_key(s.card)
    card = s.card
    s.ftext = (card.oracle_text or " ".join(f.get("oracle_text", "") for f in card.card_faces or ())).lower()
    return s


def _group(name, group):
    return {
        "name": name,
        "slots": group,
        "count": sum(s.quantity for s in group),
        "value": sum(s.line_price for s in group),
        "anchor": "g-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
    }


def maybe_group(slots, sort="name"):
    """The maybeboard as one more group (cards being considered; they count for nothing)."""
    if not slots:
        return None
    for s in slots:
        prepare(s)
    group = _group("Maybeboard", sorted(slots, key=_sorter(sort)))
    group["maybe"] = True
    return group


def tag_counts(groups):
    """[(tag, copies)] across the deck, most used first."""
    counts = Counter()
    for g in groups.values():
        for s in g:
            for t in s.tags or ():
                counts[t] += s.quantity
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))


def regroup(groups, by="type", sort="name"):
    """The deck's slots as [{name, slots, count, value}], grouped and sorted the way the page asks."""
    slots = [s for g in groups.values() for s in g]
    for s in slots:
        prepare(s)
    commander = [s for s in slots if s.board == DeckSlot.Board.COMMANDER]
    side = [s for s in slots if s.board == DeckSlot.Board.SIDEBOARD]
    main = [s for s in slots if s.board == DeckSlot.Board.MAIN]
    buckets = OrderedDict()

    def put(name, slot):
        buckets.setdefault(name, []).append(slot)

    if by == "own":
        names = {"missing": "Not owned", "short": "Short", "proxy": "Proxies", "owned": "Owned"}
        for name in names.values():
            buckets[name] = []
        for s in commander + main:
            put(names.get(getattr(s.state, "status", "owned"), "Owned"), s)
    else:
        if commander:
            buckets["Commander"] = list(commander)
        if by == "mv":
            for label in CURVE_LABELS:
                buckets[f"Mana value {label}"] = []
            for s in main:
                put("Lands" if s.is_land else f"Mana value {CURVE_LABELS[int(s.mv_key)]}", s)
        elif by == "color":
            for name in COLOR_NAMES.values():
                buckets[name] = []
            for s in main:
                put("Lands" if s.is_land else COLOR_NAMES[color_key(s.card)], s)
        elif by == "tag":
            for tag in sorted({t for s in main for t in (s.tags or ())}, key=str.lower):
                buckets[tag] = []
            for s in main:
                for t in s.tags or ():
                    put(t, s)
                if not s.tags:
                    put("No tag", s)
        elif by == "job":
            for key in SHOWN:
                buckets[BY_KEY[key].label] = []
            for s in main:
                jobs = [k for k in SHOWN if k in (s.roles or "").split()]
                if s.is_land:
                    put("Lands", s)
                for k in jobs:
                    put(BY_KEY[k].label, s)
                if not jobs and not s.is_land:
                    put("Other", s)
        else:
            for name, group in groups.items():
                if name not in ("Commander", "Sideboard"):
                    buckets[name] = list(group)
    if side and by != "own":
        buckets["Sideboard"] = side
    key = _sorter(sort)
    out = []
    for name, group in buckets.items():
        if not group:
            continue
        if not (name == "Commander" and sort == "name"):
            group = sorted(group, key=key)
        out.append(_group(name, group))
    return out


# ------------------------------------------------------------------------------------------- Stats

def _front_type(card):
    return card.type_line.split(" // ")[0]


def _pct_bars(counter, limit=None):
    """[{label, count, pct, width}] biggest first; with a limit the rest fold into Other."""
    items = counter.most_common()
    total = sum(counter.values()) or 1
    if limit and len(items) > limit:
        rest = sum(n for _, n in items[limit:])
        items = items[:limit] + [("Other", rest)]
    top = max((n for _, n in items), default=1) or 1
    return [{"label": k, "count": n, "pct": round(n / total * 100, 1), "width": round(n / top * 100)} for k, n in items]


def _pie(counts):
    """A conic-gradient pie over MTG colors (W/U/B/R/G/C) and its legend."""
    total = sum(counts.values())
    stops, legend, start = [], [], 0.0
    for c, n in counts.items():
        if not n:
            continue
        end = start + n / total * 360
        stops.append(f"var(--{c}) {start:.1f}deg {end:.1f}deg")
        legend.append({"color": c, "name": COLOR_NAMES.get(c, c), "count": n, "pct": round(n / total * 100)})
        start = end
    return {"gradient": f"conic-gradient({', '.join(stops)})" if stops else "", "legend": legend, "total": total}


SYMBOL = re.compile(r"\{([^}]+)\}")


def deck_stats(groups):
    """Everything the Stats tab draws, from the commander and main deck (the sideboard is left out)."""
    played = [s for name, g in groups.items() if name != "Sideboard" for s in g]
    spells = [s for s in played if not s.is_land]

    # Mana value bars, each split by the cards' colors.
    by_color = [Counter() for _ in CURVE_LABELS]
    for s in spells:
        by_color[int(s.mv_key)][color_key(s.card)] += s.quantity
    top = max((sum(c.values()) for c in by_color), default=0) or 1

    def segs(counter):
        return [{"key": k, "name": COLOR_NAMES[k], "n": counter[k]} for k in COLOR_NAMES if counter[k]]

    curve = [
        {"label": label, "key": str(i), "total": sum(by_color[i].values()),
         "height": round(sum(by_color[i].values()) / top * 100, 1),
         "colors": segs(by_color[i])}
        for i, label in enumerate(CURVE_LABELS)
    ]
    n_spells = sum(s.quantity for s in spells)
    mv_total = sum(float(s.card.mana_value) * s.quantity for s in spells)
    curve_colors = [{"key": k, "name": COLOR_NAMES[k], "count": sum(c[k] for c in by_color)} for k in COLOR_NAMES]

    # Colored symbols in costs, and sources that make each color.
    pips = OrderedDict((c, 0) for c in COLORS)
    for s in spells:
        for sym in SYMBOL.findall(s.card.mana_cost or ""):
            for c in COLORS:
                if c in sym:
                    pips[c] += s.quantity
    makes = OrderedDict((c, 0) for c in [*COLORS, "C"])
    for s in played:
        for c in set(s.card.produced_mana or ()):
            if c in makes:
                makes[c] += s.quantity

    # Types and subtypes.
    types = Counter()
    subtypes = OrderedDict()
    for s in played:
        types[s.ptype if s.ptype != "Other" else "Other"] += s.quantity
        front = _front_type(s.card)
        if "—" in front:
            kind = "Land" if s.is_land else s.ptype
            for sub in front.split("—", 1)[1].split():
                subtypes.setdefault(kind, Counter())[sub] += s.quantity
    subtype_lists = [
        {"type": kind, "rows": _pct_bars(counter), "short": _pct_bars(counter, 5)}
        for kind, counter in sorted(subtypes.items(), key=lambda kv: (kv[0] != "Creature", -sum(kv[1].values())))
    ]

    rarity = Counter(s.rarity or "unknown" for s in played for _ in range(s.quantity))
    return {
        "tokens": deck_tokens(played),
        "curve": curve,
        "curve_colors": [c for c in curve_colors if c["count"]],
        "avg_mv": round(mv_total / n_spells, 2) if n_spells else 0,
        "total_mv": round(mv_total),
        "pips": _pie(pips),
        "makes": _pie(makes),
        "types": _pct_bars(types),
        "subtypes": subtype_lists,
        "rarity": [{"key": r, "count": rarity[r]} for r in ("common", "uncommon", "rare", "mythic") if rarity[r]],
    }


def deck_tokens(slots):
    """[{token, makers}] for the tokens and emblems the deck's cards make, the most-made first."""
    wanted = {tid for s in slots for tid in (s.card.tokens or ())}
    if not wanted:
        return []
    found = {str(t.scryfall_id): t for t in Token.objects.filter(scryfall_id__in=wanted)}
    by_label = OrderedDict()
    for s in sorted(slots, key=lambda s: s.card.name):
        for tid in s.card.tokens or ():
            token = found.get(tid)
            if token is None:
                continue
            entry = by_label.setdefault((token.label, token.type_line), {"token": token, "makers": []})
            if all(m.pk != s.card.pk for m in entry["makers"]):
                entry["makers"].append(s.card)
    return sorted(by_label.values(), key=lambda e: (-len(e["makers"]), e["token"].label))


# -------------------------------------------------------------------------------------------- Info

def deck_prices(groups):
    """The deck's value at each store, and what the cards still to buy would cost."""
    played = [s for name, g in groups.items() if name != "Sideboard" for s in g]
    usd = eur = tix = Decimal(0)
    no_usd = no_eur = 0
    missing, missing_usd = [], Decimal(0)
    for s in played:
        p = s.printing
        price = unit_price(s)
        if price is None:
            no_usd += 1
        else:
            usd += price * s.quantity
        euro = (p.price_eur_foil if getattr(s, "foil", False) and p.price_eur_foil is not None else p.price_eur) if p else None
        if euro is None:
            no_eur += 1
        else:
            eur += euro * s.quantity
        if p and p.price_tix is not None:
            tix += p.price_tix * s.quantity
        status = getattr(s.state, "status", None)
        if status in ("missing", "short"):
            # Short: buy enough copies that every deck using the card has one.
            n = s.quantity if status == "missing" else min(s.quantity, max(1, s.state.used - s.state.available))
            missing.append(f"{n} {s.card.name}")
            missing_usd += (price or 0) * n
    return {
        "usd": usd, "eur": eur, "tix": tix, "no_usd": no_usd, "no_eur": no_eur,
        "missing": sorted(missing, key=lambda line: line.split(" ", 1)[1]),
        "missing_usd": missing_usd,
    }
