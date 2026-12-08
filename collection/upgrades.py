"""Better options from the collection: owned cards that do the same job as a deck card, cost no more,
and are clearly more played (EDHREC rank), so the swap is free.

A deck card is matched with at most one owned card and each owned card is offered once, best gains
first. "Clearly" means the owned card ranks at least GAP places and RATIO better.
"""

from cards.models import COLORS, Card

from . import ownership
from .models import DeckSlot
from .roles import BY_KEY, SHOWN, card_roles, is_land

GAP = 300
RATIO = 0.6  # the owned card's rank must be at most 60% of the deck card's
UNRANKED = 40000


def _rank(card):
    return card.edhrec_rank or UNRANKED


SPELLS = ("Instant", "Sorcery")


def _kind(card):
    """Instants and sorceries are swapped for each other, planeswalkers for planeswalkers, other permanents for permanents."""
    front = card.type_line.split(" // ")[0]
    if any(t in front for t in SPELLS):
        return "spell"
    return "planeswalker" if "Planeswalker" in front else "permanent"


TARGETS = {"answers-creature", "answers-artifact", "answers-enchantment", "answers-planeswalker", "answers-land"}


def _same_job(card_roles_, cand_roles, shared):
    if shared == {"removal"}:
        # A counterspell doesn't replace a kill spell, and the new card must hit everything the old one did.
        return bool(card_roles_ & cand_roles & {"counter", "spot"}) and (card_roles_ & TARGETS) <= (cand_roles & TARGETS)
    return True


def better_options(deck, slots, identity, include_used=False):
    played = [s for s in slots if s.board == DeckSlot.Board.MAIN and not is_land(s.card) and not s.card.is_basic_land]
    if not played:
        return []
    in_deck = {s.card_id for s in slots}
    key = deck.format.legality_key
    if deck.on_arena:  # one Arena copy serves every deck, so every Arena card is spare
        from .arena import counts as arena_counts

        owned_ids = arena_counts(deck.owner)
    else:
        owned_ids = ownership.owned_counts(deck.owner)
    candidates = [
        c for c in Card.objects.filter(pk__in=list(owned_ids)).exclude(pk__in=in_deck)
        if c.edhrec_rank and not is_land(c) and set(c.color_identity) <= set(identity or COLORS)
        and c.legality(key) in ("legal", "restricted")
    ]
    roles = card_roles([s.card for s in played] + candidates)
    used = {} if deck.on_arena else ownership.usage(deck.owner, [str(c.pk) for c in candidates])

    def spare_of(card):
        usage = used.get(str(card.pk))
        return owned_ids.get(str(card.pk), 0) - (usage.used if usage else 0)

    pairs = []
    for slot in played:
        mine = roles.get(slot.card_id, set()) & set(SHOWN)
        if not mine:
            continue
        old = _rank(slot.card)
        for cand in candidates:
            shared = roles.get(cand.pk, set()) & mine
            # The new card has to do every job the old one did.
            if shared != mine or cand.mana_value > slot.card.mana_value or _kind(cand) != _kind(slot.card):
                continue
            if not _same_job(roles.get(slot.card_id, set()), roles.get(cand.pk, set()), shared):
                continue
            if not include_used and spare_of(cand) <= 0:
                continue
            new = cand.edhrec_rank
            if old - new >= GAP and new <= old * RATIO:
                pairs.append((old - new, slot, cand, shared))
    pairs.sort(key=lambda p: -p[0])
    taken_out, taken_in, result = set(), set(), []
    for gain, slot, cand, shared in pairs:
        if slot.card_id in taken_out or cand.pk in taken_in:
            continue
        taken_out.add(slot.card_id)
        taken_in.add(cand.pk)
        usage = used.get(str(cand.pk))
        spare = spare_of(cand)
        result.append({
            "out": slot.card,
            "in": cand,
            "jobs": [BY_KEY[k].label for k in SHOWN if k in shared],
            "out_rank": slot.card.edhrec_rank,
            "in_rank": cand.edhrec_rank,
            "spare": spare,
            "decks": [name for _, name, _ in usage.decks] if usage else [],
        })
    return result
