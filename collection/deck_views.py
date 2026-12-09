"""Deck screens: list, create, view (phone-friendly), build (laptop), paste a decklist."""

import re
from collections import OrderedDict

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST


from cards.models import COLORS, Card, Printing
from cards.templatetags.mtg import card_img

from . import decklist, history, importing, ownership, rules
from .grade import grade as deck_grade
from .mana import mana_check
from .roles import ANSWERS, BY_KEY, ROLES, SHOWN, card_roles
from . import ai, arena, deck_page
from . import binders as binder_ops
from .forms import AddSlotForm, DeckForm, PasteDeckForm, SlotForm
from .models import Deck, DeckSlot, Finish, FormatProfile, OwnedCopy

TYPE_ORDER = ["Commander", "Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment", "Land", "Other"]


def primary_type(type_line):
    front = type_line.split(" // ")[0]
    if "Land" in front and "Creature" not in front:
        return "Land"
    for kind in TYPE_ORDER[1:-1]:
        if kind in front:
            return kind
    return "Other"


SYMBOL = re.compile(r"\{([^}]+)\}")
CURVE_BUCKETS = 8  # 0..6 and 7+


def annotate_slot(slot):
    """What the deck screens need per slot: the printing to show, rarity, and the keys the charts highlight by."""
    card = slot.card
    slot.printing = slot.preferred_printing or card.default_printing
    slot.rarity = slot.printing.rarity if slot.printing else ""
    front = card.type_line.split(" // ")[0]
    slot.is_land = "Land" in front and "Creature" not in front
    slot.mv_key = "land" if slot.is_land else str(min(CURVE_BUCKETS - 1, int(card.mana_value or 0)))
    slot.color_key = "".join(c for c in COLORS if any(c in sym for sym in SYMBOL.findall(card.mana_cost or "")))
    state = getattr(slot, "state", None)
    slot.need = 0
    if state and state.status == "missing":
        slot.need = slot.quantity
    slot.copies = range(slot.quantity)
    return slot


def deck_charts(groups):
    """Mana curve and color share of the spells (commander and main deck, lands left out)."""
    curve = [0] * CURVE_BUCKETS
    pips = dict.fromkeys(COLORS, 0)
    for name, slots in groups.items():
        if name == "Sideboard":
            continue
        for slot in slots:
            if slot.is_land:
                continue
            curve[int(slot.mv_key)] += slot.quantity
            for sym in SYMBOL.findall(slot.card.mana_cost or ""):
                for c in COLORS:
                    if c in sym:
                        pips[c] += slot.quantity
    top = max(curve) or 1
    bars = [
        {"key": str(i), "count": n, "label": f"{i}+" if i == CURVE_BUCKETS - 1 else str(i), "height": max(2, round(n / top * 56))}
        for i, n in enumerate(curve)
    ]
    total = sum(pips.values())
    stops, arcs, shares, start = [], [], [], 0.0
    for c in COLORS:
        if not pips[c]:
            continue
        end = start + pips[c] / total * 360
        stops.append(f"var(--{c}) {start:.1f}deg {end:.1f}deg")
        arcs.append(f"{c}:{start:.1f}:{end:.1f}")
        shares.append({"color": c, "percent": round(pips[c] / total * 100)})
        start = end
    return {
        "bars": bars,
        "pie": f"conic-gradient({', '.join(stops)})" if stops else "var(--C)",
        "arcs": ",".join(arcs),
        "shares": shares,
    }


def deck_text(groups):
    """The list as plain text in the format the paste screen (and Moxfield, Archidekt...) reads."""
    sections = {"Commander": [], "Deck": [], "Sideboard": []}
    for name, slots in groups.items():
        key = name if name in ("Commander", "Sideboard") else "Deck"
        sections[key].extend(f"{s.quantity} {s.card.name}" for s in slots)
    blocks = []
    for heading, lines in sections.items():
        if lines:
            lines.sort(key=lambda line: line.split(" ", 1)[1])
            blocks.append("\n".join([heading, *lines]))
    return "\n\n".join(blocks)


def deck_group(deck):
    """(sort key, heading): decks in folders come first, by folder; the rest by format."""
    return ((0, deck.folder.lower()), deck.folder) if deck.folder else ((1, deck.format.name.lower()), deck.format.name)


def folder_names(owner):
    return list(Deck.objects.filter(owner=owner).exclude(folder="").order_by("folder").values_list("folder", flat=True).distinct())


# For sums across a deck's cards: the maybeboard doesn't count (joins skip DeckSlot.objects' filter).
PLAYED = ~Q(slots__board=DeckSlot.Board.MAYBE)


def deck_sidebar(owner):
    """Every deck of the owner, grouped by folder or format, with its commander colors and card count."""
    decks = list(Deck.objects.filter(owner=owner).select_related("format").annotate(cards=Sum("slots__quantity", filter=PLAYED)).order_by("name"))
    identity = {}
    for deck_id, colors in DeckSlot.objects.filter(deck__owner=owner, board=DeckSlot.Board.COMMANDER).values_list(
        "deck_id", "card__color_identity"
    ):
        identity.setdefault(deck_id, set()).update(colors)
    by_format = OrderedDict()
    for d in sorted(decks, key=lambda d: (deck_group(d)[0], d.name.lower())):
        d.identity = [c for c in COLORS if c in identity.get(d.pk, ())]
        by_format.setdefault(deck_group(d)[1], []).append(d)
    return by_format


def grouped_slots(deck, statuses=None):
    """OrderedDict of group name -> [slot], commander first, sideboard last."""
    groups = OrderedDict((name, []) for name in TYPE_ORDER)
    sideboard = []
    for slot in deck.slots.select_related("card", "card__default_printing", "preferred_printing").order_by(
        "card__mana_value", "card__name"
    ):
        slot.state = statuses.get(slot.pk) if statuses else None
        annotate_slot(slot)
        if slot.board == DeckSlot.Board.COMMANDER:
            groups["Commander"].append(slot)
        elif slot.board == DeckSlot.Board.SIDEBOARD:
            sideboard.append(slot)
        else:
            groups[primary_type(slot.card.type_line)].append(slot)
    result = OrderedDict((k, v) for k, v in groups.items() if v)
    if sideboard:
        result["Sideboard"] = sideboard
    return result


def deck_identity(deck):
    colors = set()
    for slot in deck.slots.filter(board=DeckSlot.Board.COMMANDER).select_related("card"):
        colors.update(slot.card.color_identity)
    return [c for c in COLORS if c in colors]


def _get_deck(request, pk):
    return get_object_or_404(Deck.objects.select_related("format"), pk=pk, owner=request.user)


def deck_list(request):
    decks = (
        Deck.objects.filter(owner=request.user)
        .select_related("format")
        .annotate(cards=Sum("slots__quantity", filter=PLAYED), slot_count=Count("slots", filter=PLAYED))
        .prefetch_related("slots__card__default_printing")
        .order_by("format__name", "name")
    )
    short = ownership.overcommitted(request.user)
    short_by_deck = {}
    for item in short:
        for deck_id, _name, _n in item.decks:
            short_by_deck[deck_id] = short_by_deck.get(deck_id, 0) + 1
    rows = []
    for d in decks:
        commanders = [s.card for s in d.slots.all() if s.board == DeckSlot.Board.COMMANDER]
        colors = set().union(*(c.color_identity for c in commanders)) if commanders else set()
        check = rules.check_deck(d, list(d.slots.all()))
        rows.append(
            {
                "group": deck_group(d)[1],
                "group_key": deck_group(d)[0],
                "check": check,
                "deck": d,
                "commanders": commanders,
                "identity": [c for c in COLORS if c in colors],
                "warnings": short_by_deck.get(d.pk, 0),
            }
        )
    rows.sort(key=lambda r: (r["group_key"], r["deck"].name.lower()))
    return render(request, "decks/list.html", {"rows": rows, "short": short})


def deck_new(request):
    form = DeckForm(request.POST or None, owner=request.user)
    if request.method == "POST" and form.is_valid():
        deck = form.save(commit=False)
        deck.owner = request.user
        deck.save()
        messages.success(request, f"Created {deck.name}. Add cards below or paste a list.")
        return redirect("decks:edit", pk=deck.pk)
    return render(request, "decks/form.html", {"form": form, "title": "New deck", "folder_names": folder_names(request.user)})


def deck_settings(request, pk):
    deck = _get_deck(request, pk)
    form = DeckForm(request.POST or None, instance=deck, owner=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Deck settings saved.")
        problem = binder_ops.sync_deck_place(deck)  # a deck made from a binder: its cards' place gets the new name
        if problem:
            messages.warning(request, problem)
        return redirect("decks:view", pk=deck.pk)
    return render(request, "decks/form.html", {"form": form, "title": f"{deck.name}: settings", "deck": deck, "folder_names": folder_names(request.user)})


def deck_delete(request, pk):
    deck = _get_deck(request, pk)
    if request.method == "POST":
        name = deck.name
        deck.delete()
        messages.success(request, f"Deleted {name}. Your collection is unchanged.")
        return redirect("decks:list")
    return render(request, "decks/delete.html", {"deck": deck})


def deck_foils(deck):
    """Card id -> "foil" or "etched" for deck cards to show as foils: the deck's binder holds a foil
    copy, or (a deck without a binder) every copy you own is one."""
    copies = OwnedCopy.objects.filter(owner=deck.owner, printing__card_id__in=deck.slots.values("card_id"))
    if deck.source_binder:
        copies = copies.filter(location=deck.source_binder)
    finishes = {}
    for card_id, finish in copies.values_list("printing__card_id", "finish"):
        finishes.setdefault(card_id, set()).add(finish)
    out = {}
    for card_id, found in finishes.items():
        if Finish.NONFOIL in found and not deck.source_binder:
            continue
        if Finish.FOIL in found:
            out[card_id] = "foil"
        elif Finish.ETCHED in found:
            out[card_id] = "etched"
    return out


def commander_choices(deck, groups):
    """Main-deck slots that could be the commander, while a commander deck has none."""
    if not deck.format.has_commander or "Commander" in groups:
        return []
    return [s for slots in groups.values() for s in slots if s.board == DeckSlot.Board.MAIN and s.card.can_be_commander]


def find_query(deck):
    """Search filters for cards this deck could play: its colors and format, not already in it."""
    from urllib.parse import urlencode

    from cards.search import FORMAT_CHOICES

    known = {key for key, _ in FORMAT_CHOICES}
    params = [("format", deck.format.legality_key if deck.format.legality_key in known else ""),
              ("not_in", deck.pk), ("sort", "popular"), ("arena", "on" if deck.on_arena else "")]
    params += [("colors", c) for c in deck_identity(deck)]
    return urlencode([(k, v) for k, v in params if v != ""])


def deck_check(deck, groups):
    """Rule problems, the bracket, and the deck's jobs (ramp, draw...) and types, tagging each slot for highlighting."""
    slots = [s for group in groups.values() for s in group]
    check = rules.check_deck(deck, slots)
    roles = card_roles({s.card for s in slots})
    for i, problem in enumerate(check.problems):
        problem.hl = f"p:{i}"
    by_name, illegal = {}, set()
    for i, problem in enumerate(check.problems):
        for entry in problem.cards:
            by_name.setdefault(entry.split(" ×")[0], []).append(str(i))
            if problem.level == "bad":
                illegal.add(entry.split(" ×")[0])
    played = [s for s in slots if s.board != DeckSlot.Board.SIDEBOARD]
    counts = dict.fromkeys([r.key for r in ROLES], 0)
    types = OrderedDict((t, 0) for t in TYPE_ORDER[1:])
    for slot in slots:
        slot.roles = " ".join(sorted(roles.get(slot.card_id, ())))
        slot.ptype = primary_type(slot.card.type_line)
        slot.problems = " ".join(by_name.get(slot.card.name, ()))
        slot.illegal = slot.card.name in illegal
        slot.allowed = slot.house_rule and slot.card.legality(deck.format.legality_key) not in ("legal", "restricted")
    for slot in played:
        for key in roles.get(slot.card_id, ()):
            counts[key] += slot.quantity
        types[slot.ptype] += slot.quantity
    lands = sum(s.quantity for s in played if s.is_land)
    targets = settings.COMMANDER_DECK_TARGETS if deck.format.has_commander and deck.format.deck_size >= 100 else {}
    def job(key, label, n, hl):
        low, high = targets.get(key, (None, None))
        status = "" if low is None else "is-low" if n < low else "is-high" if n > high else "is-ok"
        return {"key": key, "label": label, "count": n, "low": low, "high": high if high != 99 else None, "status": status, "hl": hl,
                "width": min(100, round(n / ((high if high != 99 else low) or max(n, 1)) * 100))}

    jobs = [job("lands", "Lands", lands, "mv:land")] + [job(k, BY_KEY[k].label, counts[k], f"role:{k}") for k in SHOWN]
    answers = [job(k, BY_KEY[k].label.split()[0], counts[k], f"role:{k}") for k in ANSWERS]
    return {
        "check": check,
        "jobs": jobs,
        "answers": answers,
        "find_query": find_query(deck),
        "odds_cards": [
            {"n": s.card.name, "q": s.quantity, "r": sorted(roles.get(s.card_id, ())), "l": s.is_land}
            for s in slots if s.board == DeckSlot.Board.MAIN
        ],
        "types": [{"type": t, "count": n} for t, n in types.items() if n],
        "targets": bool(targets),
    }


def deck_view(request, pk):
    deck = _get_deck(request, pk)
    statuses = ownership.slot_statuses(deck)
    groups = grouped_slots(deck, statuses)
    foils = deck_foils(deck)
    for slots in groups.values():
        for slot in slots:
            slot.foil = slot.finish if slot.finish != Finish.NONFOIL else foils.get(slot.card_id, "")
    counts = {k: sum(s.quantity for s in v) for k, v in groups.items()}
    states = [s.status for s in statuses.values()]
    checks = deck_check(deck, groups)
    slots = [s for g in groups.values() for s in g]
    mana = mana_check(deck, slots, deck_identity(deck))
    # Grouping and order stick for the session, so every deck opens the way you last looked at one.
    view_by = request.GET.get("group") or request.session.get("deck_group", "type")
    view_sort = request.GET.get("sort") or request.session.get("deck_sort", "name")
    view_by = view_by if view_by in deck_page.GROUPINGS else "type"
    view_sort = view_sort if view_sort in deck_page.SORTS else "name"
    request.session["deck_group"], request.session["deck_sort"] = view_by, view_sort
    shown = deck_page.regroup(groups, view_by, view_sort)
    maybe = [annotate_slot(s) for s in DeckSlot.all_objects.filter(deck=deck, board=DeckSlot.Board.MAYBE)
             .select_related("card", "card__default_printing", "preferred_printing")]
    for s in maybe:
        s.state, s.foil = None, s.finish if s.finish != Finish.NONFOIL else foils.get(s.card_id, "")
    maybe = deck_page.maybe_group(maybe, view_sort)
    prices = deck_page.deck_prices(groups)
    by_name = {s.card.name.lower(): s.card_id for s in slots}
    return render(
        request,
        "decks/view.html",
        {
            "deck": deck,
            "groups": groups,
            "shown": shown,
            "maybe": maybe,
            "tags": deck_page.tag_counts(groups),
            "tag_names": tag_names(request.user),
            "group_by": view_by,
            "sort_by": view_sort,
            "groupings": deck_page.GROUPINGS,
            "sorts": deck_page.SORTS,
            "counts": counts,
            "total": deck.card_count() - deck.card_count(DeckSlot.Board.SIDEBOARD),
            "identity": deck_identity(deck),
            "short": [] if deck.on_arena else ownership.overcommitted(request.user, deck),
            "missing_count": states.count("missing"),
            "wildcards": arena.wildcards(deck, statuses) if deck.on_arena else None,
            "has_arena": deck.on_arena and arena.has_collection(request.user),
            "proxy_count": states.count("proxy"),
            "charts": deck_charts(groups),
            "stats": deck_page.deck_stats(groups),
            "prices": prices,
            "notes_html": ai.render(deck.notes, lambda name: _note_link(name, by_name)) if deck.notes else "",
            "text": deck_text(groups),
            "sidebar": deck_sidebar(request.user),
            "commander_choices": commander_choices(deck, groups),
            "rarities": ["common", "uncommon", "rare", "mythic"],
            "filter_types": ["Creature", "Planeswalker", "Instant", "Sorcery", "Artifact", "Enchantment", "Land", "Battle", "Legendary"],
            **checks,
            "mana": mana,
            "grade": deck_grade(deck, checks["check"], checks["jobs"], checks["answers"], mana),
            "add_form": AddSlotForm(),
            "odds_roles": [("land", "Lands")] + [(k, BY_KEY[k].label) for k in SHOWN],
            "hand_cards": [
                {"n": s.card.name, "q": s.quantity, "l": s.is_land,
                 "img": card_img(s.printing, "normal", 0), "panel": reverse("cards:detail", args=[s.card_id]) + "panel/"}
                for s in slots if s.board == DeckSlot.Board.MAIN
            ],
        },
    )


def deck_play(request, pk):
    """The playtester: a solo practice game with the deck (all in the browser)."""
    deck = _get_deck(request, pk)
    groups = grouped_slots(deck)
    slots = [s for g in groups.values() for s in g if s.board in (DeckSlot.Board.COMMANDER, DeckSlot.Board.MAIN)]
    cards = [
        {"n": s.card.name, "q": s.quantity, "l": s.is_land, "t": s.card.type_line, "cmd": s.board == DeckSlot.Board.COMMANDER,
         "img": card_img(s.printing, "normal", 0) if s.printing and s.printing.images else "",
         "panel": reverse("cards:detail", args=[s.card_id]) + "panel/"}
        for s in slots
    ]
    tokens = [
        {"n": e["token"].label, "t": e["token"].type_line,
         "img": reverse("cards:token_image", args=[e["token"].scryfall_id, "normal"]) if e["token"].images else ""}
        for e in deck_page.deck_tokens(slots)
    ]
    life = 40 if deck.format.has_commander and deck.format.deck_size >= 100 else 30 if deck.format.has_commander else 20
    return render(request, "decks/play.html", {"deck": deck, "play_cards": cards, "play_tokens": tokens, "life": life})


def tag_names(user):
    """Every tag the user has put on a deck card, for suggestions."""
    names = set()
    for tags in DeckSlot.all_objects.filter(deck__owner=user).exclude(tags=[]).values_list("tags", flat=True):
        names.update(tags)
    return sorted(names, key=str.lower)


def clean_tags(text):
    """'combo, Win con,combo' -> ['combo', 'Win con']: trimmed, no repeats, at most 12."""
    out, seen = [], set()
    for t in (text or "").split(","):
        t = " ".join(t.split())[:40]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:12]


@require_POST
def slot_tags(request, pk, slot_pk):
    deck = _get_deck(request, pk)
    slot = get_object_or_404(DeckSlot.all_objects, pk=slot_pk, deck=deck)
    slot.tags = clean_tags(request.POST.get("tags"))
    slot.save(update_fields=["tags"])
    return _back(request, deck)


@require_POST
def slots_bulk(request, pk):
    """Select mode: move, tag or remove several deck cards at once."""
    deck = _get_deck(request, pk)
    slots = list(DeckSlot.all_objects.filter(deck=deck, pk__in=request.POST.getlist("slot")).select_related("card"))
    action = request.POST.get("action", "")
    if not slots:
        messages.error(request, "Select some cards first.")
        return _back(request, deck)
    history.before_change(deck)
    n = len(slots)
    with transaction.atomic():
        if action == "remove":
            for s in slots:
                s.delete()
            messages.success(request, f"Removed {n} card{'s' if n != 1 else ''}.")
        elif action.startswith("board:") and action[6:] in DeckSlot.Board.values:
            board = action[6:]
            for s in slots:
                if s.board == board:
                    continue
                clash = DeckSlot.all_objects.filter(deck=deck, card=s.card, board=board).exclude(pk=s.pk).first()
                if clash:
                    clash.quantity += s.quantity
                    clash.tags = clean_tags(", ".join(clash.tags + s.tags))
                    clash.save(update_fields=["quantity", "tags"])
                    s.delete()
                else:
                    s.board = board
                    s.save(update_fields=["board"])
            messages.success(request, f"Moved {n} card{'s' if n != 1 else ''} to {DeckSlot.Board(board).label}.")
        elif action in ("tag", "untag"):
            tags = clean_tags(request.POST.get("tag"))
            if not tags:
                messages.error(request, "Type a tag first.")
                return _back(request, deck)
            for s in slots:
                if action == "tag":
                    s.tags = clean_tags(", ".join(s.tags + tags))
                else:
                    s.tags = [t for t in s.tags if t.lower() not in {x.lower() for x in tags}]
                s.save(update_fields=["tags"])
            messages.success(request, f"{'Tagged' if action == 'tag' else 'Untagged'} {n} card{'s' if n != 1 else ''} “{', '.join(tags)}”.")
        else:
            messages.error(request, "Pick what to do with the cards.")
    return _back(request, deck)


def _note_link(name, by_name):
    """A [[Card]] in the deck's notes: a link to the card if the deck or the card data knows it."""
    from django.utils.html import escape

    card_id = by_name.get(name.lower())
    if card_id is None:
        card = Card.objects.filter(name__iexact=name).only("pk").first()
        card_id = card.pk if card else None
    if card_id is None:
        return escape(name)
    url = reverse("cards:detail", args=[card_id])
    return f'<a href="{escape(url)}" data-panel="{escape(url)}panel/">{escape(name)}</a>'


@require_POST
def deck_from_binder(request):
    """Make a deck from a binder already in the collection, or update the deck made from it."""
    binder = request.POST.get("binder", "").strip()
    cards = importing.deck_cards_from_collection(request.user, binder) if binder else {}
    if not cards:
        messages.error(request, "That binder has no cards in your collection.")
        return redirect("collection:list")
    existing = Deck.objects.filter(owner=request.user, source_binder=binder).first()
    profile = FormatProfile.objects.filter(pk=request.POST.get("format") or 0).first() or importing.default_format()
    with transaction.atomic():
        deck = importing.sync_deck_from_binder(request.user, binder, cards, profile, keep_proxies=True)
    if existing:
        messages.success(request, f"Updated {deck.name} to match the “{binder}” binder.")
    else:
        messages.success(request, f"Made {deck.name} from the “{binder}” binder.")
    return redirect("decks:view", pk=deck.pk)


@require_POST
def set_commander(request, pk):
    """Move one copy of a main-deck card to the commander board."""
    deck = _get_deck(request, pk)
    history.before_change(deck)
    slot = get_object_or_404(DeckSlot, pk=request.POST.get("slot") or 0, deck=deck, board=DeckSlot.Board.MAIN)
    with transaction.atomic():
        if slot.quantity > 1:
            slot.quantity -= 1
            slot.save(update_fields=["quantity"])
        else:
            slot.delete()
        DeckSlot.objects.update_or_create(
            deck=deck,
            card=slot.card,
            board=DeckSlot.Board.COMMANDER,
            defaults={"quantity": 1, "is_proxy": slot.is_proxy, "preferred_printing": slot.preferred_printing},
        )
    messages.success(request, f"{slot.card.name} is the commander.")
    return redirect("decks:view", pk=deck.pk)


def deck_edit(request, pk):
    deck = _get_deck(request, pk)
    statuses = ownership.slot_statuses(deck)
    groups = grouped_slots(deck, statuses)
    check = deck_check(deck, groups)["check"]
    maybe = [annotate_slot(s) for s in DeckSlot.all_objects.filter(deck=deck, board=DeckSlot.Board.MAYBE)
             .select_related("card", "card__default_printing", "preferred_printing").order_by("card__name")]
    if maybe:
        groups["Maybeboard"] = maybe
    for slots in groups.values():
        for slot in slots:
            slot.form = SlotForm(instance=slot, prefix=f"s{slot.pk}")
            slot.not_legal = slot.card.legality(deck.format.legality_key) not in ("legal", "restricted")
    return render(
        request,
        "decks/edit.html",
        {
            "deck": deck,
            "groups": groups,
            "add_form": AddSlotForm(),
            "total": deck.card_count() - deck.card_count(DeckSlot.Board.SIDEBOARD),
            "identity": deck_identity(deck),
            "short": [] if deck.on_arena else ownership.overcommitted(request.user, deck),
            "check": check,
            "tag_names": tag_names(request.user),
        },
    )


def _back(request, deck):
    """After a change: back to the deck page if it was made there (unlocked), else to the editor."""
    if request.POST.get("next") == "view":
        return redirect("decks:view", pk=deck.pk)
    return redirect("decks:edit", pk=deck.pk)


def fit_finish(finish, printing):
    """Keep a copy's finish if the new version comes in it, else its plain (or only) finish."""
    if finish not in Finish.values:
        finish = Finish.NONFOIL
    if not printing.finishes or finish in printing.finishes:
        return finish
    return "nonfoil" if "nonfoil" in printing.finishes else printing.finishes[0]


@require_POST
def slot_version(request, pk, slot_pk):
    """Switch a deck card to another version (printing) of the same card."""
    deck = _get_deck(request, pk)
    slot = get_object_or_404(DeckSlot.all_objects.select_related("card"), pk=slot_pk, deck=deck)
    printing = get_object_or_404(Printing, pk=request.POST.get("printing"), card=slot.card)
    slot.preferred_printing = printing
    slot.finish = fit_finish(request.POST.get("finish") or slot.finish, printing)
    slot.save(update_fields=["preferred_printing", "finish"])
    messages.success(request, f"{slot.card.name}: now {printing.set_code.upper()} #{printing.collector_number}.")
    return _back(request, deck)


@require_POST
def slot_add(request, pk):
    deck = _get_deck(request, pk)
    history.before_change(deck)
    form = AddSlotForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a card name and quantity.")
        return _back(request, deck)
    name = form.cleaned_data["name"].strip()
    lines = decklist.match_decklist([decklist.ParsedLine(0, name, form.cleaned_data["quantity"], name, form.cleaned_data["board"])])
    item = lines[0]
    if not item.card_id:
        hint = f" Did you mean {', '.join(item.suggestions)}?" if item.suggestions else ""
        messages.error(request, f"No card called “{name}”.{hint}")
        return _back(request, deck)
    slot, created = DeckSlot.all_objects.get_or_create(
        deck=deck, card_id=item.card_id, board=item.board, defaults={"quantity": item.quantity}
    )
    if not created:
        slot.quantity += item.quantity
        slot.save(update_fields=["quantity"])
    preferred = decklist.preferred_printings(request.user, [item]).get(item.card_id)
    if preferred and not slot.preferred_printing_id:
        slot.preferred_printing_id = preferred
        slot.save(update_fields=["preferred_printing"])
    messages.success(request, f"Added {item.quantity}× {item.card_name}.")
    return _back(request, deck)


@require_POST
def slot_step(request, pk, slot_pk):
    """One more or one fewer copy of a deck card; at zero it leaves the deck."""
    deck = _get_deck(request, pk)
    history.before_change(deck)
    slot = get_object_or_404(DeckSlot.all_objects.select_related("card"), pk=slot_pk, deck=deck)
    try:
        delta = int(request.POST.get("delta", 0))
    except ValueError:
        delta = 0
    if slot.quantity + delta <= 0:
        slot.delete()
        messages.success(request, f"Removed {slot.card.name}.")
    else:
        slot.quantity += delta
        slot.save(update_fields=["quantity"])
    return _back(request, deck)


@require_POST
def slot_update(request, pk, slot_pk):
    deck = _get_deck(request, pk)
    history.before_change(deck)
    slot = get_object_or_404(DeckSlot.all_objects, pk=slot_pk, deck=deck)
    form = SlotForm(request.POST, instance=slot, prefix=f"s{slot.pk}")
    if form.is_valid():
        clash = DeckSlot.all_objects.filter(deck=deck, card=slot.card, board=form.cleaned_data["board"]).exclude(pk=slot.pk).first()
        if clash:
            clash.quantity += form.cleaned_data["quantity"]
            clash.save(update_fields=["quantity"])
            slot.delete()
        else:
            form.save()
    else:
        messages.error(request, "Quantity must be at least 1.")
    return _back(request, deck)


@require_POST
def slot_remove(request, pk, slot_pk):
    deck = _get_deck(request, pk)
    history.before_change(deck)
    slot = get_object_or_404(DeckSlot.all_objects.select_related("card"), pk=slot_pk, deck=deck)
    slot.delete()
    messages.success(request, f"Removed {slot.card.name}.")
    return _back(request, deck)


def deck_paste(request):
    initial = {}
    if deck_id := request.GET.get("deck"):
        initial = {"mode": PasteDeckForm.MODE_REPLACE, "deck": deck_id}
    form = PasteDeckForm(request.POST or None, owner=request.user, initial=initial)
    lines = None
    if request.method == "POST" and form.is_valid():
        lines = decklist.match_decklist(decklist.parse_decklist(form.cleaned_data["text"]))
        if not lines:
            form.add_error("text", "No cards found in that text.")
        elif request.POST.get("action") == "save":
            deck = _save_pasted(request.user, form.cleaned_data, lines)
            skipped = sum(1 for i in lines if not i.card_id)
            messages.success(request, f"Saved {deck.name}." + (f" {skipped} unknown lines were skipped." if skipped else ""))
            return redirect("decks:view", pk=deck.pk)
    return render(
        request,
        "decks/paste.html",
        {
            "form": form,
            "lines": lines,
            "matched": sum(i.quantity for i in lines or [] if i.card_id),
            "unmatched": [i for i in lines or [] if not i.card_id],
        },
    )


@transaction.atomic
def _save_pasted(owner, data, lines):
    mode = data["mode"]
    if mode == PasteDeckForm.MODE_NEW:
        platform = Deck.Platform.ARENA if data["format"].arena_only else (data.get("platform") or Deck.Platform.PAPER)
        deck = Deck.objects.create(owner=owner, name=data["name"].strip(), format=data["format"], platform=platform)
    else:
        deck = data["deck"]
        history.before_change(deck)
        if mode == PasteDeckForm.MODE_REPLACE:
            deck.slots.all().delete()
    preferred = decklist.preferred_printings(owner, lines)
    for (card_id, board), qty in decklist.slots_from_lines(lines).items():
        slot, created = DeckSlot.all_objects.get_or_create(
            deck=deck,
            card_id=card_id,
            board=board,
            defaults={"quantity": qty, "preferred_printing_id": preferred.get(card_id)},
        )
        if not created:
            slot.quantity += qty
            slot.save(update_fields=["quantity"])
    return deck



def deck_value(groups):
    total = 0
    for name, slots in groups.items():
        if name == "Sideboard":
            continue
        for slot in slots:
            price = slot.printing.price_for("foil" if getattr(slot, "foil", False) else "nonfoil") if slot.printing else None
            total += (price or 0) * slot.quantity
    return total


def deck_summary(deck):
    """Everything the compare screen shows for one deck."""
    groups = grouped_slots(deck, ownership.slot_statuses(deck))
    slots = [s for g in groups.values() for s in g]
    checks = deck_check(deck, groups)
    return {
        "deck": deck,
        "groups": groups,
        "identity": deck_identity(deck),
        "total": sum(s.quantity for s in slots if s.board != DeckSlot.Board.SIDEBOARD),
        "charts": deck_charts(groups),
        "mana": mana_check(deck, slots, deck_identity(deck)),
        "value": deck_value(groups),
        "missing": sum(1 for s in slots if s.state and s.state.status == "missing"),
        "grade": deck_grade(deck, checks["check"], checks["jobs"], checks["answers"], mana_check(deck, slots, deck_identity(deck))),
        "names": {s.card.name: s for s in slots if s.board != DeckSlot.Board.SIDEBOARD},
        **checks,
    }


def deck_compare(request):
    """Two decks side by side: legality, bracket, curve, jobs, mana, value, and the cards each has."""
    decks = list(Deck.objects.filter(owner=request.user).select_related("format").order_by("name"))
    by_pk = {d.pk: d for d in decks}

    def pick(key):
        try:
            return by_pk.get(int(request.GET.get(key, "")))
        except ValueError:
            return None

    a, b = pick("a"), pick("b")
    context = {"decks": decks, "a": a, "b": b}
    if a and b:
        left, right = deck_summary(a), deck_summary(b)
        rows = []
        for i, job in enumerate(left["jobs"] + left["answers"]):
            other = (right["jobs"] + right["answers"])[i]
            label = BY_KEY[job["key"]].label if job["key"] in BY_KEY else job["label"]
            rows.append({"label": label, "a": job["count"], "b": other["count"], "low": job["low"], "high": job["high"]})
        types = sorted({t["type"] for t in left["types"] + right["types"]}, key=TYPE_ORDER.index)
        type_counts = lambda side: {t["type"]: t["count"] for t in side["types"]}
        ta, tb = type_counts(left), type_counts(right)
        names_a, names_b = set(left["names"]), set(right["names"])
        top = max(max(b_["count"] for b_ in left["charts"]["bars"]), max(b_["count"] for b_ in right["charts"]["bars"])) or 1
        curve = [
            {"label": x["label"], "a": x["count"], "b": y["count"],
             "ha": max(2, round(x["count"] / top * 56)), "hb": max(2, round(y["count"] / top * 56))}
            for x, y in zip(left["charts"]["bars"], right["charts"]["bars"])
        ]
        context.update({
            "left": left,
            "right": right,
            "jobs": rows,
            "types": [{"type": t, "a": ta.get(t, 0), "b": tb.get(t, 0)} for t in types],
            "curve": curve,
            "only_a": sorted((left["names"][n] for n in names_a - names_b), key=lambda s: s.card.name),
            "only_b": sorted((right["names"][n] for n in names_b - names_a), key=lambda s: s.card.name),
            "both": sorted((left["names"][n] for n in names_a & names_b), key=lambda s: s.card.name),
        })
    return render(request, "decks/compare.html", context)


def deck_history(request, pk):
    """Saved versions, newest first, each with what changed from it to the next one (or to now)."""
    from cards.models import Card

    deck = _get_deck(request, pk)
    versions = list(deck.versions.all())
    now = history.rows(deck)
    ids = {r["c"] for v in versions for r in v.cards} | {r["c"] for r in now}
    cards = {str(c.pk): c for c in Card.objects.filter(pk__in=ids)}
    board_label = dict(DeckSlot.Board.choices)

    def describe(changes):
        return [{"card": cards.get(c), "board": board_label.get(b, b) if b != DeckSlot.Board.MAIN else "", "n": n} for c, b, n in changes]

    entries, newer = [], now
    for v in versions:
        added, removed = history.diff(v.cards, newer)
        entries.append({"version": v, "added": describe(sorted(added, key=lambda x: cards[x[0]].name if x[0] in cards else "")),
                        "removed": describe(sorted(removed, key=lambda x: cards[x[0]].name if x[0] in cards else "")),
                        "is_now": not added and not removed and newer is now})
        newer = v.cards
    return render(request, "decks/history.html", {"deck": deck, "entries": entries, "now_count": sum(r["q"] for r in now if r["b"] != DeckSlot.Board.SIDEBOARD)})


@require_POST
def version_save(request, pk):
    deck = _get_deck(request, pk)
    label = request.POST.get("label", "").strip()[:120]
    history.snapshot(deck, label or "Saved")
    messages.success(request, f"Saved this version{f' as “{label}”' if label else ''}.")
    return redirect("decks:history", pk=deck.pk)


@require_POST
def version_restore(request, pk, version_pk):
    deck = _get_deck(request, pk)
    version = get_object_or_404(deck.versions, pk=version_pk)
    history.restore(deck, version)
    messages.success(request, "The deck is back to that version. What it had before is saved too, so you can undo this.")
    return redirect("decks:view", pk=deck.pk)


def deck_popular(request, pk):
    """What other players run with this deck's commander (EDHREC), marked with what you own and what's in the deck."""
    from datetime import datetime

    from django.db.models import Q, Sum

    from cards.models import Card

    from . import edhrec

    deck = _get_deck(request, pk)
    commanders = deck.commanders()
    context = {"deck": deck, "commanders": commanders, "lists": [], "error": "", "show": request.GET.get("show", "missing")}
    if not commanders:
        return render(request, "decks/popular.html", context)
    try:
        data, fetched = edhrec.fetch([c.name for c in commanders], refresh=request.GET.get("refresh") == "1")
    except edhrec.LookupFailed:
        context["error"] = "Couldn't reach EDHREC. This page needs the internet the first time for each commander."
        return render(request, "decks/popular.html", context)
    lists = edhrec.card_lists(data)
    names = {row["name"] for _, rows in lists for row in rows}
    fronts = {n.split(" // ")[0] for n in names}
    found = {}
    for card in Card.objects.filter(Q(name__in=names) | Q(name__in=fronts)).select_related("default_printing"):
        found.setdefault(card.name, card)
        found.setdefault(card.name.split(" // ")[0], card)
    owned = dict(
        OwnedCopy.objects.filter(owner=request.user, printing__card__in=[c.pk for c in found.values()])
        .values_list("printing__card").annotate(n=Sum("quantity"))
    )
    in_deck = set(deck.slots.values_list("card_id", flat=True))
    show = context["show"]
    shown_lists, owned_missing = [], []
    for heading, rows in lists:
        keep = []
        for row in rows:
            card = found.get(row["name"]) or found.get(row["name"].split(" // ")[0])
            row["card"] = card
            row["owned"] = owned.get(card.pk, 0) if card else 0
            row["in_deck"] = bool(card and card.pk in in_deck)
            if card and not row["in_deck"] and row["owned"] and row["name"] not in {r["name"] for r in owned_missing}:
                owned_missing.append(row)
            if show == "missing" and row["in_deck"]:
                continue
            if show == "owned" and not row["owned"]:
                continue
            keep.append(row)
        if keep:
            shown_lists.append((heading, keep))
    owned_missing.sort(key=lambda r: -(r["share"] or 0))
    context.update({
        "lists": shown_lists,
        "owned_missing": owned_missing[:24],
        "fetched": datetime.fromtimestamp(fetched),
        "edhrec_url": "https://edhrec.com/commanders/" + edhrec.slug([c.name for c in commanders]),
        "in_deck_count": sum(1 for _, rows in lists for r in rows if r.get("in_deck")),
        "total": len(names),
    })
    return render(request, "decks/popular.html", context)


def deck_upgrades(request, pk):
    """Owned cards that do a deck card's job for the same mana or less and are played far more."""
    from .upgrades import better_options

    deck = _get_deck(request, pk)
    slots = list(deck.slots.select_related("card", "card__default_printing"))
    include_used = request.GET.get("used") == "1"
    return render(request, "decks/upgrades.html", {
        "deck": deck, "include_used": include_used,
        "swaps": better_options(deck, slots, deck_identity(deck), include_used=include_used),
    })
