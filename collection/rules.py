"""Deck rule checks: size, copies, commanders, color identity, banned cards and the bracket.

Everything comes from the deck's FormatProfile and synced card data; bracket limits come
from settings. Nothing here hard-codes a ban list or the Game Changer list.
"""

import re
from dataclasses import dataclass, field

from django.conf import settings

from .models import DeckSlot
from .roles import card_roles

WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
ANY_NUMBER = re.compile(r"a deck can have any number of cards named", re.I)
UP_TO = re.compile(r"a deck can have up to (\w+) cards named", re.I)
PARTNER_WITH = re.compile(r"partner with ([^(\n]+?)\s*(?:\(|$)", re.I | re.M)
PARTNER_GROUP = re.compile(r"^partner\s*[—-]\s*([^(\n]+?)\s*(?:\(|$)", re.I | re.M)
PLAIN_PARTNER = re.compile(r"^partner\s*(?:\(|$)", re.I | re.M)


@dataclass
class Problem:
    key: str
    text: str
    cards: list = field(default_factory=list)
    level: str = "bad"  # bad: not legal; warn: legal but over the deck's bracket; info: worth knowing


@dataclass
class DeckCheck:
    problems: list
    game_changers: list
    bracket: dict
    allowed: list  # banned cards the group allows by house rule

    @property
    def legal(self):
        return not any(p.level == "bad" for p in self.problems)

    @property
    def issues(self):
        return [p for p in self.problems if p.level != "info"]


def card_text(card):
    parts = [card.oracle_text or ""] + [f.get("oracle_text") or "" for f in card.card_faces or []]
    return "\n".join(p for p in parts if p)


def copy_limit(card, profile):
    if card.is_basic_land or ANY_NUMBER.search(card_text(card)):
        return None
    m = UP_TO.search(card_text(card))
    if m:
        return WORDS.get(m.group(1).lower(), profile.copy_limit)
    return 1 if card.legality(profile.legality_key) == "restricted" else profile.copy_limit


def _partners(a, b):
    ta, tb = card_text(a), card_text(b)
    if PLAIN_PARTNER.search(ta) and PLAIN_PARTNER.search(tb):
        return True
    with_a = [n.strip().lower() for n in PARTNER_WITH.findall(ta)]
    with_b = [n.strip().lower() for n in PARTNER_WITH.findall(tb)]
    if b.name.lower() in with_a and a.name.lower() in with_b:
        return True
    group_a = {g.strip().lower() for g in PARTNER_GROUP.findall(ta)}
    if group_a & {g.strip().lower() for g in PARTNER_GROUP.findall(tb)}:
        return True
    if "friends forever" in ta.lower() and "friends forever" in tb.lower():
        return True
    for x, y, tx in ((a, b, ta), (b, a, tb)):
        if "choose a background" in tx.lower() and "Background" in y.type_line:
            return True
        if "doctor's companion" in tx.lower() and "Time Lord Doctor" in y.type_line:
            return True
    return False


def _background(card, other):
    """A Background or a Doctor is a legal second commander next to the card that asks for it."""
    text = card_text(other).lower()
    return ("Background" in card.type_line and "choose a background" in text) or (
        "Time Lord Doctor" in card.type_line and "doctor's companion" in text
    )


def estimate_bracket(game_changers, land_denial, extra_turns):
    """The lowest bracket the deck's cards fit, and why. Combos aren't checked yet."""
    reasons = []
    low = 1
    gc = len(game_changers)
    for bracket in sorted(settings.COMMANDER_BRACKET_GAME_CHANGERS):
        limit = settings.COMMANDER_BRACKET_GAME_CHANGERS[bracket]
        if limit is None or gc <= limit:
            low = max(low, bracket)
            break
    if gc:
        reasons.append(f"{gc} Game Changer{'s' if gc != 1 else ''}")
    if land_denial:
        low = max(low, settings.COMMANDER_BRACKET_NO_MASS_LAND_DENIAL + 1)
        reasons.append("mass land denial")
    if extra_turns:
        reasons.append(f"{len(extra_turns)} extra-turn card{'s' if len(extra_turns) != 1 else ''}")
    if low <= 2 and not gc and not land_denial:
        label = "1–2"
    elif low >= 4:
        label = "4+"
    else:
        label = str(low)
    return {"low": low, "label": label, "reasons": reasons}


def check_deck(deck, slots=None):
    profile = deck.format
    slots = list(slots if slots is not None else deck.slots.select_related("card"))
    played = [s for s in slots if s.board != DeckSlot.Board.SIDEBOARD]
    sideboard = [s for s in slots if s.board == DeckSlot.Board.SIDEBOARD]
    commanders = [s.card for s in played if s.board == DeckSlot.Board.COMMANDER]
    problems = []

    count = sum(s.quantity for s in played)
    if profile.deck_size_exact and count != profile.deck_size:
        diff = count - profile.deck_size
        problems.append(Problem("size", f"{count} cards: {abs(diff)} {'too many' if diff > 0 else 'short of'} {profile.deck_size}"))
    elif not profile.deck_size_exact and count < profile.deck_size:
        problems.append(Problem("size", f"{count} cards: needs at least {profile.deck_size}"))
    if profile.sideboard_size and sum(s.quantity for s in sideboard) > profile.sideboard_size:
        problems.append(Problem("sideboard", f"Sideboard over {profile.sideboard_size} cards"))

    if profile.has_commander:
        if not commanders:
            problems.append(Problem("commander", "No commander picked"))
        elif len(commanders) > 2 or sum(s.quantity for s in played if s.board == DeckSlot.Board.COMMANDER) > 2:
            problems.append(Problem("commander", "More than two commanders", [c.name for c in commanders]))
        else:
            if len(commanders) == 2 and not _partners(*commanders):
                problems.append(Problem("commander", "These two can't be commanders together", [c.name for c in commanders]))
            for card in commanders:
                others = [c for c in commanders if c != card]
                if not card.can_be_commander and not any(_background(card, o) for o in others):
                    problems.append(Problem("commander", f"{card.name} can't be a commander", [card.name]))

    totals = {}
    for s in played:
        totals[s.card] = totals.get(s.card, 0) + s.quantity
    over = []
    for card, n in totals.items():
        limit = copy_limit(card, profile)
        if limit is not None and n > limit:
            over.append(f"{card.name} ×{n}")
    if over:
        word = "one copy" if profile.copy_limit == 1 else f"{profile.copy_limit} copies"
        problems.append(Problem("copies", f"More than {word} of a card", over))

    banned, not_legal, allowed = [], [], []
    for s in played:
        status = s.card.legality(profile.legality_key)
        if status in ("legal", "restricted"):
            continue
        if s.house_rule:
            allowed.append(s.card.name)
        elif status == "banned":
            banned.append(s.card.name)
        else:
            not_legal.append(s.card.name)
    if banned:
        problems.append(Problem("banned", f"Banned in {profile.name}", sorted(set(banned))))
    if not_legal:
        problems.append(Problem("not_legal", f"Not legal in {profile.name}", sorted(set(not_legal))))

    if profile.uses_color_identity and commanders:
        identity = set().union(*(c.color_identity for c in commanders))
        outside = sorted({s.card.name for s in played if s.board == DeckSlot.Board.MAIN and set(s.card.color_identity) - identity})
        if outside:
            problems.append(Problem("identity", "Outside the commander's colors", outside))

    if deck.on_arena:
        off_arena = sorted({s.card.name for s in played if not s.card.arena_rarity and not s.card.is_basic_land})
        if off_arena:
            problems.append(Problem("not_on_arena", "Not on MTG Arena", off_arena))

    # Brackets and Game Changers are Commander's; Brawl has its own ban list instead.
    is_commander = profile.legality_key == "commander"
    game_changers = sorted({s.card.name for s in played if s.card.is_game_changer}) if is_commander else []
    bracket = None
    if is_commander:
        roles = card_roles({s.card for s in played})
        land_denial = sorted({s.card.name for s in played if "land-denial" in roles.get(s.card_id, ())})
        extra_turns = sorted({s.card.name for s in played if "extra-turns" in roles.get(s.card_id, ())})
        bracket = estimate_bracket(game_changers, land_denial, extra_turns)
        target = deck.target_bracket
        if target:
            limit = settings.COMMANDER_BRACKET_GAME_CHANGERS.get(target)
            if limit is not None and len(game_changers) > limit:
                allowed_text = "no Game Changers" if limit == 0 else f"up to {limit} Game Changers"
                problems.append(Problem("bracket", f"Bracket {target} allows {allowed_text}; this deck has {len(game_changers)}", game_changers, "warn"))
            if land_denial and target <= settings.COMMANDER_BRACKET_NO_MASS_LAND_DENIAL:
                problems.append(Problem("bracket", f"Bracket {target} doesn't allow mass land denial", land_denial, "warn"))
            if extra_turns and target <= settings.COMMANDER_BRACKET_NO_CHAINED_EXTRA_TURNS:
                problems.append(Problem("extra_turns", f"Extra turns are fine in bracket {target} if they're not chained or looped", extra_turns, "info"))
    return DeckCheck(problems=problems, game_changers=game_changers, bracket=bracket, allowed=sorted(set(allowed)))
