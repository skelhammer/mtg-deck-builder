"""Players: everyone with a login. Each player's collection and decks stay their own; only counts are shared."""

from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from collection.models import Deck, OwnedCopy


class NewPlayerForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username",)


def player_stats():
    User = get_user_model()
    rows = []
    for user in User.objects.filter(is_active=True).order_by("username"):
        copies = OwnedCopy.objects.filter(owner=user)
        totals = copies.aggregate(n=Sum("quantity"), unique=Count("printing__card", distinct=True))
        value = 0
        for qty, finish, retail, foil, etched in copies.values_list(
            "quantity", "finish", "printing__price_retail", "printing__price_retail_foil", "printing__price_retail_etched"
        ):
            price = {"foil": foil, "etched": etched or foil}.get(finish, retail)
            value += (price or 0) * qty
        rows.append({
            "user": user,
            "copies": totals["n"] or 0,
            "unique": totals["unique"] or 0,
            "value": value,
            "decks": Deck.objects.filter(owner=user).count(),
        })
    return rows


def players(request):
    form = NewPlayerForm(request.POST or None) if request.user.is_staff else None
    if request.method == "POST":
        if not request.user.is_staff:
            raise PermissionDenied
        if form.is_valid():
            user = form.save()
            messages.success(request, f"Added {user.username}. They can log in now; their collection and decks start empty.")
            return redirect("players")
    return render(request, "accounts/players.html", {"rows": player_stats(), "form": form, "password_form": PasswordChangeForm(request.user)})


@require_POST
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST)
    if form.is_valid():
        update_session_auth_hash(request, form.save())
        messages.success(request, "Password changed.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect("players")
