"""Wish list screens."""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cards.models import Card, Printing

from . import binders as binder_ops
from . import decklist, wishlists
from .models import Deck, WishItem, WishList


def _list(request, pk):
    return get_object_or_404(WishList, pk=pk, owner=request.user)


def wishlist_index(request):
    return render(request, "collection/wishlists.html", {"lists": wishlists.summaries(request.user)})


@require_POST
def wishlist_new(request):
    wl = wishlists.get_list(request.user, request.POST.get("name", ""))
    return redirect("collection:wishlist", pk=wl.pk)


def wishlist_detail(request, pk):
    wl = _list(request, pk)
    items = wishlists.priced(wl.items.select_related("card", "card__default_printing", "printing"), request.user)
    return render(request, "collection/wishlist.html", {
        "wl": wl,
        "items": items,
        "count": sum(i.quantity for i in items),
        "total": sum(i.total for i in items),
        "binder_names": binder_ops.binder_names(request.user),
        "deck_places": binder_ops.deck_places(request.user),
    })


def _card_from_post(request):
    card_id = request.POST.get("card", "")
    if card_id:
        try:
            return Card.objects.filter(pk=card_id).first()
        except Exception:  # not a UUID
            pass
    name = request.POST.get("name", "").strip()
    if not name:
        return None
    item = decklist.match_decklist([decklist.ParsedLine(0, name, 1, name, "main")])[0]
    return Card.objects.filter(pk=item.card_id).first() if item.card_id else None


@require_POST
def wishlist_add(request, pk=None):
    """Add a card by name (a list page) or from a card page (which names the list)."""
    wl = _list(request, pk) if pk else wishlists.get_list(request.user, request.POST.get("list") or "Wish list")
    card = _card_from_post(request)
    if card is None:
        messages.error(request, "No card by that name.")
        return redirect(request.POST.get("next") or "collection:wishlist", **({} if request.POST.get("next") else {"pk": wl.pk}))
    try:
        quantity = max(1, min(99, int(request.POST.get("quantity") or 1)))
    except ValueError:
        quantity = 1
    printing = None
    if request.POST.get("printing"):
        printing = Printing.objects.filter(pk=request.POST["printing"], card=card).first()
    wishlists.add(wl, card, quantity, printing=printing, foil=bool(request.POST.get("foil")))
    messages.success(request, f"Added {quantity}× {card.name} to {wl.name}.")
    if request.POST.get("next", "").startswith("/"):
        return redirect(request.POST["next"])
    return redirect("collection:wishlist", pk=wl.pk)


@require_POST
def wishitem_step(request, pk):
    item = get_object_or_404(WishItem, pk=pk, wishlist__owner=request.user)
    try:
        delta = int(request.POST.get("delta", 0))
    except ValueError:
        delta = 0
    item.quantity += delta
    if item.quantity <= 0:
        item.delete()
    else:
        item.save(update_fields=["quantity"])
    return redirect("collection:wishlist", pk=item.wishlist_id)


@require_POST
def wishitem_alert(request, pk):
    """Set (or clear, when blank) the price the item should drop to; it re-arms either way."""
    item = get_object_or_404(WishItem, pk=pk, wishlist__owner=request.user)
    text = request.POST.get("below", "").strip().lstrip("$").replace(",", "")
    try:
        below = Decimal(text) if text else None
    except InvalidOperation:
        messages.error(request, "Give the alert as a price, like 4.50.")
        return redirect("collection:wishlist", pk=item.wishlist_id)
    item.alert_below = below if below is None or below > 0 else None
    item.alert_hit_at = item.alert_price = None
    item.save(update_fields=["alert_below", "alert_hit_at", "alert_price"])
    if item.alert_below is not None:
        from .prices import check_alerts

        check_alerts()  # maybe it's already that cheap
    return redirect("collection:wishlist", pk=item.wishlist_id)


@require_POST
def wishitem_got(request, pk):
    item = get_object_or_404(WishItem.objects.select_related("card", "wishlist"), pk=pk, wishlist__owner=request.user)
    to = request.POST.get("to", "")
    location = binder_ops.clean_name(request.POST.get("to_new", "") if to == "__new__" else "" if to == "-" else to)
    wl_pk, name, n = item.wishlist_id, item.card.name, item.quantity
    try:
        wishlists.got_it(item, location)
    except binder_ops.BinderError as e:
        messages.error(request, str(e))
        return redirect("collection:wishlist", pk=wl_pk)
    messages.success(request, f"{n}× {name} moved into “{location or 'No binder'}”.")
    return redirect("collection:wishlist", pk=wl_pk)


@require_POST
def wishlist_rename(request, pk):
    wl = _list(request, pk)
    name = binder_ops.clean_name(request.POST.get("name", ""))
    if name and not WishList.objects.filter(owner=request.user, name=name).exclude(pk=wl.pk).exists():
        wl.name = name
        wl.save(update_fields=["name"])
    else:
        messages.error(request, "Pick a name no other wish list has.")
    return redirect("collection:wishlist", pk=wl.pk)


@require_POST
def wishlist_delete(request, pk):
    wl = _list(request, pk)
    name = wl.name
    wl.delete()
    messages.success(request, f"Deleted the wish list {name}.")
    return redirect("collection:wishlists")


@require_POST
def wishlist_from_deck(request, deck_pk):
    deck = get_object_or_404(Deck, pk=deck_pk, owner=request.user)
    wl, n = wishlists.from_deck(deck)
    if n:
        messages.success(request, f"{n} card{'s' if n != 1 else ''} this deck needs are on {wl.name}.")
    else:
        messages.info(request, "You own every card this deck uses, so its buy list is empty.")
    return redirect("collection:wishlist", pk=wl.pk)
