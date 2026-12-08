"""What job each card in a deck does (ramp, card draw, removal...), from Scryfall's oracle tags.

A role names tags; a card has the role if it carries one of them or any tag below them in
the tag tree. Some roles leave tags out (a cantrip is not card advantage), and some leave
cards out entirely (land tutors are ramp, not tutors).
"""

from collections import defaultdict
from dataclasses import dataclass

from cards.models import CardTag, OracleTag


@dataclass(frozen=True)
class Role:
    key: str
    label: str
    tags: tuple
    skip_tags: tuple = ()  # tags under `tags` that don't count
    skip_cards: tuple = ()  # cards with these tags never count
    spells_only: bool = True  # lands are counted as lands, not as ramp
    skip_types: tuple = ()  # card types that never count


ROLES = [
    # Path to Exile gives the opponent the land: removal, not ramp.
    Role("ramp", "Ramp", ("ramp", "mana-rock", "mana-dork", "land-ramp"), skip_tags=("ritual", "combat-ramp"), skip_cards=("donate-rampant-growth",)),
    Role("draw", "Card draw", ("card-advantage",), skip_tags=("cantrip", "delayed-cantrip")),
    Role("removal", "Removal", ("spot-removal", "counterspell")),
    Role("wipes", "Board wipes", ("sweeper",)),
    Role("protection", "Protection", ("protection",)),
    Role("tutors", "Tutors", ("tutor",), skip_cards=("tutor-land-basic", "tutor-land-to-battlefield", "land-ramp")),
    # A planeswalker's ultimate is not what the brackets mean by mass land denial.
    # Shown with removal: answers to permanents that already resolved (counters and bounce don't count).
    Role("answers-artifact", "Artifact answers", ("removal-artifact",), skip_tags=("removal-bounce",)),
    Role("answers-enchantment", "Enchantment answers", ("removal-enchantment",), skip_tags=("removal-bounce",)),
    Role("answers-planeswalker", "Planeswalker answers", ("removal-planeswalker",), skip_tags=("removal-bounce",)),
    # Not shown: used by the mana check's cheap card draw count, and to match removal with removal of the same kind.
    Role("cantrip", "Cantrips", ("cantrip",)),
    Role("counter", "Counterspells", ("counterspell",)),
    Role("spot", "Targeted removal", ("spot-removal",)),
    Role("answers-creature", "Creature answers", ("removal-creature",), skip_tags=("removal-bounce",)),
    Role("answers-land", "Land answers", ("removal-land",)),
    Role("land-denial", "Mass land denial", ("mass-land-denial",), spells_only=False, skip_types=("Planeswalker",)),
    Role("extra-turns", "Extra turns", ("extra-turn",), spells_only=False),
]
BY_KEY = {r.key: r for r in ROLES}
SHOWN = ["ramp", "draw", "removal", "wipes", "protection", "tutors"]
ANSWERS = ["answers-artifact", "answers-enchantment", "answers-planeswalker"]


def _closure(slugs, children, by_slug):
    seen, stack = set(), [by_slug[s] for s in slugs if s in by_slug]
    while stack:
        tag = stack.pop()
        if tag not in seen:
            seen.add(tag)
            stack.extend(children.get(tag, ()))
    return seen


_cache = {}


def role_tags():
    """{role key: (tag ids that count, tag ids that rule a card out)}, rebuilt when the tags change."""
    stamp = (OracleTag.objects.count(), OracleTag.parents.through.objects.count())
    if _cache.get("stamp") != stamp:
        by_slug = dict(OracleTag.objects.values_list("slug", "id"))
        children = defaultdict(list)
        for child, parent in OracleTag.parents.through.objects.values_list("from_oracletag_id", "to_oracletag_id"):
            children[parent].append(child)
        _cache["roles"] = {
            r.key: (
                _closure(r.tags, children, by_slug) - _closure(r.skip_tags, children, by_slug),
                _closure(r.skip_cards, children, by_slug),
            )
            for r in ROLES
        }
        _cache["stamp"] = stamp
    return _cache["roles"]


def card_roles(cards):
    """{card id: set of role keys} for the given cards."""
    cards = list(cards)
    if not cards:
        return {}
    tag_sets = role_tags()
    card_tags = defaultdict(set)
    for card_id, tag_id in CardTag.objects.filter(card__in=[c.pk for c in cards]).values_list("card_id", "tag_id"):
        card_tags[card_id].add(tag_id)
    result = {}
    for role in ROLES:
        wanted, never = tag_sets[role.key]
        for card in cards:
            tags = card_tags.get(card.pk, set())
            if role.spells_only and is_land(card):
                continue
            if any(t in card.type_line for t in role.skip_types):
                continue
            if tags & wanted and not tags & never:
                result.setdefault(card.pk, set()).add(role.key)
    return result


def is_land(card):
    front = card.type_line.split(" // ")[0]
    return "Land" in front and "Creature" not in front
