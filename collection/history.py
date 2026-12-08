"""Deck versions: the deck's cards are saved before each round of edits, so changes can be seen and undone.

Edits close together (within SESSION) count as one round: only the state before the first of them is
saved. A version is never saved twice in a row with the same cards.
"""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import DeckSlot, DeckVersion

SESSION = timedelta(minutes=30)
KEEP = 200  # versions kept per deck


def rows(deck):
    return sorted(
        (
            {"c": str(s.card_id), "b": s.board, "q": s.quantity, "p": str(s.preferred_printing_id) if s.preferred_printing_id else None,
             "x": s.is_proxy, "h": s.house_rule}
            for s in deck.slots.all()
        ),
        key=lambda r: (r["c"], r["b"]),
    )


def _key(cards):
    return sorted((r["c"], r["b"], r["q"]) for r in cards)


def snapshot(deck, label=""):
    """Save the deck's cards now, unless the newest version already has exactly these cards."""
    current = rows(deck)
    latest = deck.versions.first()
    if latest and _key(latest.cards) == _key(current):
        if label and not latest.label:
            latest.label = label
            latest.save(update_fields=["label"])
        return latest
    version = DeckVersion.objects.create(deck=deck, label=label, cards=current)
    old = list(deck.versions.values_list("pk", flat=True)[KEEP:])
    if old:
        DeckVersion.objects.filter(pk__in=old).delete()
    return version


def before_change(deck, label=""):
    """Call before changing a deck's cards: saves the current cards unless this round of edits already did."""
    if deck.pk is None:
        return None
    latest = deck.versions.first()
    if latest and timezone.now() - latest.created_at < SESSION:
        return latest
    if latest is None and not deck.slots.exists():
        return None
    return snapshot(deck, label)


def diff(old_cards, new_cards):
    """(added, removed) as [(card id, board, copies)] from one list of cards to another."""
    count = lambda cards: {(r["c"], r["b"]): r["q"] for r in cards}
    old, new = count(old_cards), count(new_cards)
    added = [(c, b, new[(c, b)] - old.get((c, b), 0)) for (c, b) in new if new[(c, b)] > old.get((c, b), 0)]
    removed = [(c, b, old[(c, b)] - new.get((c, b), 0)) for (c, b) in old if old[(c, b)] > new.get((c, b), 0)]
    return added, removed


@transaction.atomic
def restore(deck, version):
    """Put the deck back to a version's cards; the cards it had are saved first so this can be undone too."""
    snapshot(deck, "Before going back")
    deck.slots.all().delete()
    DeckSlot.objects.bulk_create(
        DeckSlot(deck=deck, card_id=r["c"], board=r["b"], quantity=r["q"], preferred_printing_id=r.get("p"),
                 is_proxy=r.get("x", False), house_rule=r.get("h", False))
        for r in version.cards
    )
    when = timezone.localtime(version.created_at)
    return snapshot(deck, version.label or f"Went back to {when:%b} {when.day}, {when:%H:%M}")
