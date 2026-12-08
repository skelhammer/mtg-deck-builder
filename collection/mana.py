"""Mana check, after Frank Karsten's 2022 Commander numbers.

Land count: Karsten's target for a 99-card deck is about 31.42 + 3.13 x the average mana value of
the nonland cards - 0.28 x the number of cheap (mana value 2 or less) card draw and ramp cards.
Colored sources: for each color, the spell that needs the most sources (by its pips of that color
and its other mana) against Karsten's table of sources needed to cast it on curve about 90% of
the time. Lands count as full sources; mana rocks and creatures are shown beside them.
"""

import re

from cards.models import COLORS

from .models import DeckSlot
from .roles import card_roles, is_land

# Sources needed in a 99-card deck: (other mana, pips of one color) -> sources. Karsten 2022.
SOURCES_99 = {
    (0, 1): 19, (1, 1): 19, (2, 1): 18, (3, 1): 16, (4, 1): 15, (5, 1): 14,
    (0, 2): 30, (1, 2): 28, (2, 2): 26, (3, 2): 23, (4, 2): 22, (5, 2): 20,
    (0, 3): 36, (1, 3): 33, (2, 3): 30, (3, 3): 28, (4, 3): 26,
    (0, 4): 39, (1, 4): 36,
}
# 60-card decks, for formats without a commander.
SOURCES_60 = {
    (0, 1): 14, (1, 1): 13, (2, 1): 12, (3, 1): 10, (4, 1): 9, (5, 1): 9,
    (0, 2): 21, (1, 2): 18, (2, 2): 16, (3, 2): 15, (4, 2): 13, (5, 2): 12,
    (0, 3): 23, (1, 3): 21, (2, 3): 19, (3, 3): 17, (4, 3): 16,
    (0, 4): 24, (1, 4): 22,
}
BASIC_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}
SYMBOL = re.compile(r"\{([^}]+)\}")
ADD = re.compile(r"\badd\b([^.]*)", re.I)
ANY_COLOR = re.compile(r"any color|the chosen color|any one color|any type|commander's color identity|any combination of colors", re.I)
FETCH = re.compile(r"search your library for (?:a|an|up to \w+) ([^.]*?) cards?", re.I)
TAPPED = re.compile(r"enters (?:the battlefield )?tapped", re.I)
UNLESS = re.compile(r"enters (?:the battlefield )?tapped unless|you may pay \d+ life\. if you don't, it enters tapped|if you don't, it enters tapped", re.I)


def sources_needed(other, pips, deck_size):
    table = SOURCES_99 if deck_size >= 90 else SOURCES_60
    pips = max(1, min(pips, 4))
    other = max(0, min(other, 5))
    while (other, pips) not in table:
        other -= 1
    return table[(other, pips)]


def front_text(card):
    if card.card_faces:
        return card.card_faces[0].get("oracle_text") or ""
    return card.oracle_text or ""


def produces(card, deck_colors):
    """The deck colors a land, rock or creature can make (fetches count for what they find)."""
    text = front_text(card) if card.card_faces else card.oracle_text or ""
    colors = set()
    if ANY_COLOR.search(text):
        return set(deck_colors)
    for clause in ADD.findall(text):
        for sym in SYMBOL.findall(clause):
            colors.update(c for c in COLORS if c in sym)
    front = card.type_line.split(" // ")[0]
    if "Land" in front:
        colors.update(c for t, c in BASIC_TYPES.items() if t in front)
        for found in FETCH.findall(text):
            if "basic land" in found.lower() and not any(t in found for t in BASIC_TYPES):
                colors.update(deck_colors)
            elif "land" in found.lower() and not any(t in found for t in BASIC_TYPES):
                colors.update(deck_colors)
            else:
                colors.update(c for t, c in BASIC_TYPES.items() if t in found)
    return colors & set(deck_colors)


def enters_tapped(card):
    text = front_text(card)
    return bool(TAPPED.search(text)) and not UNLESS.search(text)


def cost_needs(card):
    """{color: (pips, other mana)} from the card's (front) mana cost. Hybrid and Phyrexian pips are skipped."""
    cost = card.card_faces[0].get("mana_cost", "") if card.card_faces and not card.mana_cost else card.mana_cost or ""
    cost = cost.split(" // ")[0]
    pips, total = {}, 0
    for sym in SYMBOL.findall(cost):
        if sym.isdigit():
            total += int(sym)
        elif sym in COLORS:
            pips[sym] = pips.get(sym, 0) + 1
            total += 1
        elif sym not in ("X", "Y", "Z"):
            total += 1
    return {c: (n, total - n) for c, n in pips.items()}


def mana_check(deck, slots, identity):
    played = [s for s in slots if s.board != DeckSlot.Board.SIDEBOARD]
    deck_colors = identity or sorted({c for s in played for c in s.card.color_identity}, key=COLORS.index)
    roles = card_roles({s.card for s in played})
    lands = [s for s in played if is_land(s.card)]
    spells = [s for s in played if not is_land(s.card)]
    library = [s for s in spells if s.board != DeckSlot.Board.COMMANDER]
    n_spells = sum(s.quantity for s in library) or 1
    avg = sum(float(s.card.mana_value) * s.quantity for s in library) / n_spells
    cheap = sum(
        s.quantity for s in library
        if s.card.mana_value <= 2 and roles.get(s.card_id, set()) & {"ramp", "draw", "cantrip"}
    )
    land_count = sum(s.quantity for s in lands)
    size = deck.format.deck_size
    if size >= 90:
        target = 31.42 + 3.13 * avg - 0.28 * cheap
    else:
        target = 19.59 + 1.90 * avg - 0.28 * cheap
    target = round(target)

    rows = []
    for color in deck_colors:
        land_sources = sum(s.quantity for s in lands if color in produces(s.card, deck_colors))
        other_sources = [s for s in spells if "ramp" in roles.get(s.card_id, ()) and color in produces(s.card, deck_colors)]
        hardest, need = None, 0
        for s in spells:
            if color not in cost_needs(s.card):
                continue
            pips, other = cost_needs(s.card)[color]
            gold = len(cost_needs(s.card)) > 1
            n = sources_needed(other, pips, size) + (1 if gold else 0)
            if n > need:
                hardest, need = s.card, n
        status = "" if not need else "ok" if land_sources >= need else "close" if land_sources + len(other_sources) // 2 >= need else "low"
        rows.append({
            "color": color, "lands": land_sources, "others": sum(s.quantity for s in other_sources),
            "other_names": sorted(s.card.name for s in other_sources),
            "need": need, "hardest": hardest, "status": status,
        })
    tapped = sorted(s.card.name for s in lands if enters_tapped(s.card))
    return {
        "avg": round(avg, 2),
        "cheap": cheap,
        "lands": land_count,
        "target": target,
        "land_status": "ok" if abs(land_count - target) <= 1 else "low" if land_count < target else "high",
        "colors": rows,
        "tapped": tapped,
        "colorless_lands": sorted(s.card.name for s in lands if not produces(s.card, deck_colors) and deck_colors),
    }
