"""Editing the collection: binders (the ``location`` of owned copies) and the cards in them.

A binder is just the name shared by its copies, so renaming, moving and deleting
are updates to OwnedCopy rows. Two rows for the same printing, condition, finish
and language in one binder are merged, which keeps the unique constraint.

A binder that a deck was made from is that deck's box: cards moved into it are
added to the deck, cards moved out or removed are taken out of the deck.
"""

from collections import Counter

from django.db import transaction

from .models import Deck, DeckSlot, OwnedCopy

MAX_NAME = 100


class BinderError(ValueError):
    """Something the user asked for can't be done; the message says why."""


def clean_name(name):
    name = " ".join((name or "").split())
    if len(name) > MAX_NAME:
        raise BinderError(f"Binder names can be at most {MAX_NAME} characters.")
    return name


def binder_names(owner):
    return list(OwnedCopy.objects.filter(owner=owner).order_by("location").values_list("location", flat=True).distinct())


def deck_places(owner):
    """{location: deck} for the places in the collection that are decks (a deck box, not a binder)."""
    return {d.source_binder: d for d in Deck.objects.filter(owner=owner).exclude(source_binder="")}


def sync_deck_place(deck):
    """After a deck is renamed: give its place in the collection the same name.

    Returns why it couldn't (another binder already has that name), else None."""
    old = deck.source_binder
    if not old or old == deck.name:
        return None
    try:
        new = clean_name(deck.name)
    except BinderError:
        return f"The deck's cards keep the place name “{old}”: binder names can be at most {MAX_NAME} characters."
    if new != old and OwnedCopy.objects.filter(owner=deck.owner, location=new).exists():
        return f"Your collection already has a binder called “{new}”, so the deck's cards keep the place name “{old}”."
    OwnedCopy.objects.filter(owner=deck.owner, location=old).update(location=new)
    deck.source_binder = new
    deck.save(update_fields=["source_binder"])
    return None


def linked_deck(owner, location):
    if not location:
        return None
    return Deck.objects.filter(owner=owner, source_binder=location).first()


def deck_adjust(owner, location, deltas, printings=None):
    """Add or take out cards of the deck linked to ``location``.

    ``deltas`` maps card id -> change in copies. Additions go to the main deck;
    removals come out of the main deck first, then the commander slot.
    ``printings`` maps card id -> printing id to show for newly added cards.
    """
    deck = linked_deck(owner, location)
    if deck is None:
        return None
    from . import history

    history.before_change(deck)
    printings = printings or {}
    slots = {}
    for s in deck.slots.all():
        slots.setdefault(str(s.card_id), {})[s.board] = s
    for card_id, delta in deltas.items():
        card_id = str(card_id)
        if delta > 0:
            slot = slots.get(card_id, {}).get(DeckSlot.Board.MAIN)
            if slot:
                slot.quantity += delta
                slot.save(update_fields=["quantity"])
            else:
                DeckSlot.objects.create(
                    deck=deck, card_id=card_id, board=DeckSlot.Board.MAIN, quantity=delta,
                    preferred_printing_id=printings.get(card_id),
                )
        elif delta < 0:
            left = -delta
            for board in (DeckSlot.Board.MAIN, DeckSlot.Board.COMMANDER):
                slot = slots.get(card_id, {}).get(board)
                if not slot or not left:
                    continue
                take = min(left, slot.quantity)
                left -= take
                if take == slot.quantity:
                    slot.delete()
                else:
                    slot.quantity -= take
                    slot.save(update_fields=["quantity"])
    return deck


def _put(owner, printing_id, condition, finish, language, location, quantity):
    """Add ``quantity`` copies to a row, merging with one that already exists."""
    copy, created = OwnedCopy.objects.get_or_create(
        owner=owner, printing_id=printing_id, condition=condition, finish=finish, language=language,
        location=location, defaults={"quantity": quantity},
    )
    if not created:
        copy.quantity += quantity
        copy.save(update_fields=["quantity", "updated_at"])
    return copy


def _card_counts(copies):
    counts, printings = Counter(), {}
    for c in copies:
        counts[str(c.printing.card_id)] += c.quantity
        printings.setdefault(str(c.printing.card_id), str(c.printing_id))
    return counts, printings


@transaction.atomic
def move_copies(owner, copy_ids, location):
    """Move whole rows to another binder. Returns the number of cards moved."""
    location = clean_name(location)
    copies = list(OwnedCopy.objects.filter(owner=owner, pk__in=copy_ids).exclude(location=location).select_related("printing"))
    moved = 0
    by_source = {}
    for c in copies:
        by_source.setdefault(c.location, []).append(c)
    for source, group in by_source.items():
        counts, printings = _card_counts(group)
        deck_adjust(owner, source, {k: -v for k, v in counts.items()})
        deck_adjust(owner, location, counts, printings)
        for c in group:
            _put(owner, c.printing_id, c.condition, c.finish, c.language, location, c.quantity)
            moved += c.quantity
            c.delete()
    return moved


@transaction.atomic
def remove_copies(owner, copy_ids):
    """Delete rows from the collection. Returns the number of cards removed."""
    copies = list(OwnedCopy.objects.filter(owner=owner, pk__in=copy_ids).select_related("printing"))
    by_source = {}
    for c in copies:
        by_source.setdefault(c.location, []).append(c)
    for source, group in by_source.items():
        counts, _ = _card_counts(group)
        deck_adjust(owner, source, {k: -v for k, v in counts.items()})
    removed = sum(c.quantity for c in copies)
    OwnedCopy.objects.filter(pk__in=[c.pk for c in copies]).delete()
    return removed


@transaction.atomic
def set_quantity(copy, quantity):
    """Change how many copies a row holds; 0 removes it. Returns the row or None."""
    quantity = max(0, int(quantity))
    delta = quantity - copy.quantity
    if delta:
        deck_adjust(copy.owner, copy.location, {str(copy.printing.card_id): delta}, {str(copy.printing.card_id): str(copy.printing_id)})
    if quantity == 0:
        copy.delete()
        return None
    copy.quantity = quantity
    copy.save(update_fields=["quantity", "updated_at"])
    return copy


@transaction.atomic
def update_copy(copy, *, printing_id, quantity, condition, finish, language, location):
    """Apply an edit of one row (version, count, condition, finish, language, binder)."""
    location = clean_name(location)
    card_id = str(copy.printing.card_id)
    old_location, old_quantity = copy.location, copy.quantity
    if quantity == 0:
        deck_adjust(copy.owner, old_location, {card_id: -old_quantity})
        copy.delete()
        return None
    if location != old_location:
        deck_adjust(copy.owner, old_location, {card_id: -old_quantity})
        deck_adjust(copy.owner, location, {card_id: quantity}, {card_id: str(printing_id)})
    elif quantity != old_quantity:
        deck_adjust(copy.owner, location, {card_id: quantity - old_quantity}, {card_id: str(printing_id)})
    owner = copy.owner
    copy.delete()
    return _put(owner, printing_id, condition, finish, language, location, quantity)


@transaction.atomic
def add_copies(owner, printing, quantity, location, condition="NM", finish="nonfoil", language="en"):
    location = clean_name(location)
    deck_adjust(owner, location, {str(printing.card_id): quantity}, {str(printing.card_id): str(printing.pk)})
    return _put(owner, printing.pk, condition, finish, language, location, quantity)


@transaction.atomic
def rename_binder(owner, old, new):
    """Rename a binder. Renaming onto an existing binder merges the two."""
    new = clean_name(new)
    if not new:
        raise BinderError("Give the binder a name.")
    if new == old:
        return 0
    old_deck, new_deck = linked_deck(owner, old), linked_deck(owner, new)
    if old_deck and new_deck:
        raise BinderError(f"“{new}” is already the binder of the deck {new_deck.name}. Pick another name.")
    copies = list(OwnedCopy.objects.filter(owner=owner, location=old).select_related("printing"))
    if new_deck:  # merging cards into a deck's binder adds them to that deck
        counts, printings = _card_counts(copies)
        deck_adjust(owner, new, counts, printings)
    for c in copies:
        _put(owner, c.printing_id, c.condition, c.finish, c.language, new, c.quantity)
        c.delete()
    if old_deck:  # the deck and its place share a name: renaming one renames the other
        old_deck.source_binder = new
        fields = ["source_binder"]
        if not Deck.objects.filter(owner=owner, name__iexact=new).exclude(pk=old_deck.pk).exists():
            old_deck.name = new
            fields.append("name")
        old_deck.save(update_fields=fields)
    return len(copies)


@transaction.atomic
def delete_binder(owner, name, move_to=None):
    """Delete a binder: its cards are removed, or moved to ``move_to`` if given.

    A deck made from the binder keeps its cards but is no longer linked to it.
    """
    deck = linked_deck(owner, name)
    if deck:
        deck.source_binder = ""
        deck.save(update_fields=["source_binder"])
    ids = list(OwnedCopy.objects.filter(owner=owner, location=name).values_list("pk", flat=True))
    if move_to is not None:
        return move_copies(owner, ids, move_to)
    removed = sum(OwnedCopy.objects.filter(pk__in=ids).values_list("quantity", flat=True))
    OwnedCopy.objects.filter(pk__in=ids).delete()
    return removed
