"""The value history screen."""

from django.shortcuts import get_object_or_404, render

from . import values
from .models import Deck


def value_history(request):
    deck = None
    if request.GET.get("deck"):
        deck = get_object_or_404(Deck, pk=request.GET["deck"], owner=request.user)
    if not values.series(request.user, deck):
        values.snapshot(request.user)  # the first visit starts the history
    points = values.series(request.user, deck)
    decks = []
    for d in Deck.objects.filter(owner=request.user, platform=Deck.Platform.PAPER).select_related("format"):
        s = values.series(request.user, d)
        if s:
            decks.append({"deck": d, "now": s[-1].value, "week": values.change(s, 7), "all": values.change(s)})
    decks.sort(key=lambda r: -r["now"])
    return render(request, "collection/value.html", {
        "deck": deck,
        "points": points,
        "now": points[-1] if points else None,
        "chart": values.chart(points),
        "changes": [(label, values.change(points, days)) for label, days in (("Last 7 days", 7), ("Last 30 days", 30), ("Since the start", None))],
        "decks": decks,
    })
