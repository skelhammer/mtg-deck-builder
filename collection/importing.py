"""Collection CSV import: parse, match to printings, diff against the collection, apply.

Built for ManaBox exports but tolerant of other collection CSVs. A ManaBox
collection export (2026) has these headers:

    Binder Name, Binder Type, Name, Set code, Set name, Collector number, Foil,
    Rarity, Quantity, ManaBox ID, Scryfall ID, Purchase price, Misprint, Altered,
    Signed, Condition, Language, Proxy, Purchase price currency, Added

Headers are matched by known aliases and values (condition, foil, language,
yes/no flags) are normalized from several spellings, so other tools' CSVs work too.

Flow: ``parse_csv`` -> ``match_rows`` -> stored on an ImportBatch -> ``build_plan``
(the preview, recomputed on demand) -> ``apply_plan`` (one transaction).
"""

import csv
import io
import re
from collections import Counter, defaultdict
from datetime import datetime
from datetime import timezone as dt_timezone
from dataclasses import asdict, dataclass, field

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from cards.models import Card, Printing

from . import binders as binder_ops
from .models import Condition, Deck, DeckSlot, Finish, FormatProfile, ImportAlias, ImportBatch, OwnedCopy

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


class ImportFileError(ValueError):
    """The file cannot be read as a collection CSV. The message is shown to the user."""


# --------------------------------------------------------------------------- headers and values


def _norm_header(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").strip().lower()).strip()


HEADER_ALIASES = {
    "name": {"name", "card name", "card"},
    "set_code": {"set code", "set", "edition code", "set id"},
    "set_name": {"set name", "edition", "edition name"},
    "collector_number": {"collector number", "card number", "number", "cn", "collector no"},
    "quantity": {"quantity", "qty", "count", "amount"},
    "foil": {"foil", "finish", "printing", "foil type"},
    "condition": {"condition", "card condition"},
    "language": {"language", "lang"},
    "scryfall_id": {"scryfall id", "scryfallid", "scryfall uuid"},
    "binder_name": {"binder name", "binder", "list name", "location", "folder"},
    "binder_type": {"binder type", "list type", "type of binder"},
    "proxy": {"proxy", "is proxy"},
    "added": {"added", "date added", "added at", "added on"},
}
HEADER_LOOKUP = {alias: key for key, aliases in HEADER_ALIASES.items() for alias in aliases}

CONDITION_VALUES = {
    "mint": Condition.NM,
    "near mint": Condition.NM,
    "nm": Condition.NM,
    "nm m": Condition.NM,
    "m": Condition.NM,
    "excellent": Condition.LP,
    "lightly played": Condition.LP,
    "light played": Condition.LP,
    "lp": Condition.LP,
    "ex": Condition.LP,
    "good": Condition.MP,
    "moderately played": Condition.MP,
    "played": Condition.MP,
    "mp": Condition.MP,
    "gd": Condition.MP,
    "heavily played": Condition.HP,
    "hp": Condition.HP,
    "poor": Condition.DMG,
    "damaged": Condition.DMG,
    "dmg": Condition.DMG,
    "po": Condition.DMG,
}

FOIL_VALUES = {
    "": Finish.NONFOIL,
    "normal": Finish.NONFOIL,
    "nonfoil": Finish.NONFOIL,
    "non foil": Finish.NONFOIL,
    "no": Finish.NONFOIL,
    "false": Finish.NONFOIL,
    "0": Finish.NONFOIL,
    "foil": Finish.FOIL,
    "yes": Finish.FOIL,
    "true": Finish.FOIL,
    "1": Finish.FOIL,
    "etched": Finish.ETCHED,
    "etched foil": Finish.ETCHED,
}

LANGUAGE_VALUES = {
    "english": "en", "japanese": "ja", "german": "de", "french": "fr", "italian": "it",
    "spanish": "es", "portuguese": "pt", "russian": "ru", "korean": "ko",
    "chinese simplified": "zhs", "simplified chinese": "zhs", "chinese traditional": "zht",
    "traditional chinese": "zht", "phyrexian": "ph",
}

# Binder types whose cards are tracked but not owned (wish lists).
NOT_OWNED_BINDER_TYPES = {"list", "wishlist", "wish list", "want", "wants"}


def normalize_condition(value):
    key = _norm_header(value).replace("_", " ")
    return CONDITION_VALUES.get(key, Condition.NM)


def normalize_finish(value):
    return FOIL_VALUES.get(_norm_header(value), Finish.NONFOIL)


def normalize_language(value):
    raw = (value or "").strip().lower()
    if not raw:
        return "en"
    if raw in LANGUAGE_VALUES:
        return LANGUAGE_VALUES[raw]
    return raw[:5]


def _flag(value):
    return _norm_header(value) in {"true", "yes", "y", "1", "x"}


def _quantity(value):
    try:
        return max(int(float((value or "1").strip() or 1)), 0)
    except ValueError:
        return 1


# --------------------------------------------------------------------------- parsing


@dataclass
class ImportRow:
    line: int
    name: str
    set_code: str = ""
    set_name: str = ""
    collector_number: str = ""
    quantity: int = 1
    finish: str = Finish.NONFOIL
    condition: str = Condition.NM
    language: str = "en"
    scryfall_id: str = ""
    binder: str = ""
    binder_type: str = ""
    owned: bool = True  # False for wish-list binders
    proxy: bool = False  # a printed stand-in: never counted as owned
    added: str = ""  # when the card was scanned (ManaBox "Added"), ISO 8601
    # Filled in by match_rows:
    printing_id: str = ""
    card_id: str = ""
    matched_by: str = ""  # scryfall_id / set_number / set_name / name / alias / ""
    candidates: list = field(default_factory=list)  # for unmatched rows: [{printing_id, label}]

    @property
    def matched(self):
        return bool(self.printing_id)

    def raw_key(self):
        return (self.name.strip().lower(), self.set_code.lower(), self.collector_number.lower())


def _decode(data: bytes):
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportFileError("The file isn't readable text. Export it again as CSV.")


def parse_csv(data: bytes):
    """Return (rows, has_binder_column). Raises ImportFileError for unusable files."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImportFileError("That file is larger than 20 MB.")
    text = _decode(data)
    if not text.strip():
        raise ImportFileError("The file is empty.")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    header = next(reader, None) or []
    columns = {}
    for index, title in enumerate(header):
        key = HEADER_LOOKUP.get(_norm_header(title))
        if key and key not in columns:
            columns[key] = index
    if "name" not in columns and "scryfall_id" not in columns:
        raise ImportFileError(
            "Couldn't find a card name column. The first row should be headers such as "
            "Name, Set code, Collector number, Quantity."
        )

    def get(cells, key):
        index = columns.get(key)
        return cells[index].strip() if index is not None and index < len(cells) else ""

    rows = []
    for line, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        name = get(cells, "name")
        scryfall_id = get(cells, "scryfall_id")
        if not name and not scryfall_id:
            continue
        binder_type = _norm_header(get(cells, "binder_type"))
        rows.append(
            ImportRow(
                line=line,
                name=name,
                set_code=get(cells, "set_code").lower(),
                set_name=get(cells, "set_name"),
                collector_number=get(cells, "collector_number"),
                quantity=_quantity(get(cells, "quantity")),
                finish=normalize_finish(get(cells, "foil")),
                condition=normalize_condition(get(cells, "condition")),
                language=normalize_language(get(cells, "language")),
                scryfall_id=scryfall_id.lower(),
                binder=get(cells, "binder_name"),
                binder_type=binder_type,
                owned=binder_type not in NOT_OWNED_BINDER_TYPES,
                proxy=_flag(get(cells, "proxy")),
                added=get(cells, "added"),
            )
        )
    if not rows:
        raise ImportFileError("The file has headers but no cards.")
    return rows, "binder_name" in columns


# --------------------------------------------------------------------------- matching

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def card_name_index():
    """{lowercase name: card id}, including each double-faced card's front face name."""
    index = {}
    for oracle_id, name in Card.objects.values_list("oracle_id", "name"):
        key = name.lower()
        index[key] = str(oracle_id)
        if " // " in key:
            index.setdefault(key.split(" // ")[0], str(oracle_id))
    return index


def match_rows(rows, owner):
    """Resolve each row to a printing. Unmatched rows get up to five candidates."""
    ids = {r.scryfall_id for r in rows if _UUID.match(r.scryfall_id)}
    by_id = {str(p.scryfall_id): p for p in Printing.objects.filter(scryfall_id__in=ids).only("scryfall_id", "card_id")}

    sets = {r.set_code for r in rows if r.set_code}
    set_names = {r.set_name.lower() for r in rows if r.set_name and not r.set_code}
    by_set_number, by_set_card = {}, {}
    set_code_for_name = {}
    printing_qs = Printing.objects.filter(Q(set_code__in=sets) | Q(set_name__in=[s for s in {r.set_name for r in rows} if s]))
    for p in printing_qs.only("scryfall_id", "card_id", "set_code", "set_name", "collector_number"):
        pid, cid = str(p.scryfall_id), str(p.card_id)
        by_set_number[(p.set_code, p.collector_number.lower())] = (pid, cid)
        by_set_card.setdefault((p.set_code, cid), (pid, cid))
        if p.set_name.lower() in set_names:
            set_code_for_name[p.set_name.lower()] = p.set_code

    aliases = {
        (a.name, a.set_code, a.collector_number): a
        for a in ImportAlias.objects.filter(owner=owner).select_related("printing")
    }
    names = card_name_index()
    default_printing = dict(Card.objects.filter(default_printing__isnull=False).values_list("oracle_id", "default_printing_id"))
    default_printing = {str(k): str(v) for k, v in default_printing.items()}

    for row in rows:
        if row.set_name and not row.set_code:
            row.set_code = set_code_for_name.get(row.set_name.lower(), "")
        hit = by_id.get(row.scryfall_id)
        if hit:
            row.printing_id, row.card_id, row.matched_by = str(hit.scryfall_id), str(hit.card_id), "scryfall_id"
            continue
        hit = by_set_number.get((row.set_code, row.collector_number.lower())) if row.collector_number else None
        if hit:
            row.printing_id, row.card_id, row.matched_by = *hit, "set_number"
            continue
        alias = aliases.get(row.raw_key())
        if alias:
            row.printing_id, row.card_id, row.matched_by = str(alias.printing_id), str(alias.printing.card_id), "alias"
            continue
        card_id = names.get(row.name.strip().lower())
        if card_id:
            hit = by_set_card.get((row.set_code, card_id))
            if hit:
                row.printing_id, row.card_id, row.matched_by = *hit, "set_name"
            elif card_id in default_printing:
                row.printing_id, row.card_id, row.matched_by = default_printing[card_id], card_id, "name"
            continue
    _add_candidates([r for r in rows if not r.matched])
    return rows


def _add_candidates(rows):
    from django.contrib.postgres.search import TrigramSimilarity

    for row in rows[:200]:  # keep the preview fast on a badly matched file
        if not row.name:
            continue
        cards = (
            Card.objects.filter(default_printing__isnull=False)
            .annotate(sim=TrigramSimilarity("name", row.name))
            .filter(sim__gt=0.25)
            .order_by("-sim")
            .select_related("default_printing")[:5]
        )
        row.candidates = [
            {
                "printing_id": str(c.default_printing_id),
                "label": f"{c.name} ({c.default_printing.set_code.upper()} {c.default_printing.collector_number})",
            }
            for c in cards
        ]


def rows_to_json(rows):
    return [asdict(r) for r in rows]


def rows_from_json(data):
    return [ImportRow(**d) for d in data]


# --------------------------------------------------------------------------- plan (the preview)

Key = tuple  # (printing_id, condition, finish, language, location)

SCOPE_FULL = "full"
SCOPE_BINDERS = "binders"
SCOPE_NEW = "new"  # only rows scanned after the last import: adds, never removes


def parse_added(value):
    """ManaBox's "Added" timestamp as an aware datetime, or None."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=dt_timezone.utc)


def scan_cutoff(owner):
    """Cards scanned after this were not in any applied import yet."""
    last = (
        ImportBatch.objects.filter(owner=owner, status=ImportBatch.Status.APPLIED, applied_at__isnull=False)
        .order_by("-applied_at")
        .first()
    )
    if last is None:
        return None
    return last.scanned_through or last.applied_at


def newest_scan(rows):
    dates = [d for d in (parse_added(r.added) for r in rows) if d]
    return max(dates) if dates else None


@dataclass
class PlanItem:
    key: Key
    printing_id: str
    old_quantity: int
    new_quantity: int


@dataclass
class Plan:
    scope: str
    added: list
    changed: list
    removed: list
    unchanged: int
    unmatched: list
    wishlist: int
    proxies: int
    binders: dict  # binder name -> number of owned cards in the file
    printings: dict  # printing id -> Printing, for display
    cutoff: object = None  # for SCOPE_NEW: rows scanned after this are new
    older: int = 0  # for SCOPE_NEW: rows skipped because they were imported before
    lines: frozenset = frozenset()  # line numbers of the rows the plan uses

    @property
    def has_changes(self):
        return bool(self.added or self.changed or self.removed)


def _key_of(copy):
    return (str(copy.printing_id), copy.condition, copy.finish, copy.language, copy.location)


def build_plan(batch: ImportBatch, scope=None, fixups=None, location=""):
    """Compare the file with the owner's collection. Nothing is written.

    ``fixups`` maps row line numbers to a chosen printing id (or "" to skip).
    ``location`` names the binder for files without a binder column.
    """
    rows = rows_from_json(batch.rows)
    fixups = fixups or {}
    cutoff = scan_cutoff(batch.owner) if newest_scan(rows) else None
    if scope == SCOPE_NEW and cutoff is None:
        scope = None
    scope = scope or (
        SCOPE_NEW if cutoff else SCOPE_FULL if batch.has_binders and len({r.binder for r in rows}) > 1 else SCOPE_BINDERS
    )

    wanted = Counter()
    unmatched, wishlist, proxies, older = [], 0, 0, 0
    binders = Counter()
    lines = set()
    for row in rows:
        if scope == SCOPE_NEW:
            added = parse_added(row.added)
            if added is None or added <= cutoff:
                older += 1
                continue
        if not row.owned:
            wishlist += 1
            continue
        if row.proxy:
            proxies += row.quantity
            continue
        printing_id = row.printing_id or fixups.get(row.line, "")
        if not printing_id:
            unmatched.append(row)
            continue
        where = row.binder or location
        binders[where] += row.quantity
        lines.add(row.line)
        wanted[(printing_id, row.condition, row.finish, row.language, where)] += row.quantity

    existing_qs = OwnedCopy.objects.filter(owner=batch.owner)
    if scope != SCOPE_FULL:
        existing_qs = existing_qs.filter(location__in=list(binders) or [location])
    existing = {_key_of(c): c.quantity for c in existing_qs}

    added, changed, removed, unchanged = [], [], [], 0
    if scope == SCOPE_NEW:  # new scans add to what's there; nothing is lowered or removed
        wanted = Counter({key: existing.get(key, 0) + qty for key, qty in wanted.items()})
        existing = {key: qty for key, qty in existing.items() if key in wanted}
    for key, qty in wanted.items():
        if key not in existing:
            added.append(PlanItem(key, key[0], 0, qty))
        elif existing[key] != qty:
            changed.append(PlanItem(key, key[0], existing[key], qty))
        else:
            unchanged += 1
    for key, qty in existing.items():
        if key not in wanted:
            removed.append(PlanItem(key, key[0], qty, 0))

    printing_ids = {i.printing_id for i in added + changed + removed}
    printings = {
        str(p.pk): p for p in Printing.objects.filter(pk__in=printing_ids).select_related("card")
    }
    order = lambda item: (printings[item.printing_id].card.name if item.printing_id in printings else "", item.key)  # noqa: E731
    return Plan(
        scope=scope,
        added=sorted(added, key=order),
        changed=sorted(changed, key=order),
        removed=sorted(removed, key=order),
        unchanged=unchanged,
        unmatched=unmatched,
        wishlist=wishlist,
        proxies=proxies,
        binders=dict(sorted(binders.items())),
        printings=printings,
        cutoff=cutoff if scope == SCOPE_NEW else None,
        older=older,
        lines=frozenset(lines),
    )


# --------------------------------------------------------------------------- applying


def save_fixups(batch, fixups):
    """Remember chosen printings for unmatched rows so the next import matches them."""
    rows = {r.line: r for r in rows_from_json(batch.rows)}
    for line, printing_id in fixups.items():
        row = rows.get(line)
        if row is None or not printing_id:
            continue
        name, set_code, number = row.raw_key()
        ImportAlias.objects.update_or_create(
            owner=batch.owner,
            name=name,
            set_code=set_code,
            collector_number=number,
            defaults={"printing_id": printing_id},
        )


def _deck_cards(real, proxy, printings):
    """{card id: (real copies, proxy copies, printing id with the most copies)}."""
    return {
        cid: (real[cid], proxy[cid], printings[cid].most_common(1)[0][0] if printings[cid] else None)
        for cid in set(real) | set(proxy)
    }


def deck_cards_from_rows(batch, binder, fixups=None, lines=None):
    """Deck cards (see ``_deck_cards``) for one binder's rows in an import file.

    ``lines`` limits it to those row numbers (the new scans of a SCOPE_NEW plan).
    """
    fixups = fixups or {}
    real, proxy, printings = Counter(), Counter(), defaultdict(Counter)
    card_for_printing = {}
    for row in rows_from_json(batch.rows):
        if row.binder != binder or not row.owned or (lines is not None and row.line not in lines):
            continue
        card_id, pid = row.card_id, row.printing_id
        if not card_id and fixups.get(row.line):
            pid = fixups[row.line]
            if pid not in card_for_printing:
                card_for_printing[pid] = str(Printing.objects.values_list("card_id", flat=True).get(pk=pid))
            card_id = card_for_printing[pid]
        if card_id:
            (proxy if row.proxy else real)[card_id] += row.quantity
            if pid:
                printings[card_id][pid] += row.quantity
    return _deck_cards(real, proxy, printings)


def deck_cards_from_collection(owner, binder):
    """Deck cards (see ``_deck_cards``) for the copies already in a binder of the collection."""
    real, printings = Counter(), defaultdict(Counter)
    for card_id, pid, qty in OwnedCopy.objects.filter(owner=owner, location=binder).values_list(
        "printing__card_id", "printing_id", "quantity"
    ):
        real[str(card_id)] += qty
        printings[str(card_id)][str(pid)] += qty
    return _deck_cards(real, Counter(), printings)


def sync_deck_from_binder(owner, binder, cards, format_profile, keep_proxies=False):
    """Create or update the deck linked to ``binder`` so its cards match ``cards``.

    ``cards`` maps card id -> (real copies, proxy copies, printing id). A card
    present only as proxies gets a proxy slot, and each slot shows the printing
    the binder holds most of. Cards already marked as commander stay commanders
    if still present; everything else goes in the main deck. A new commander
    deck whose binder holds exactly one card that can be a commander gets that
    card as its commander. ``keep_proxies`` leaves existing proxy slots alone
    (the collection has no proxies to sync from).
    """
    deck = Deck.objects.filter(owner=owner, source_binder=binder).first()
    if deck is None:
        name, n = binder, 2
        while Deck.objects.filter(owner=owner, name=name).exists():
            name, n = f"{binder} ({n})", n + 1
        deck = Deck.objects.create(owner=owner, name=name, format=format_profile, source_binder=binder)
    else:
        from . import history

        history.before_change(deck)
    slots = {(str(s.card_id), s.board): s for s in deck.slots.all()}
    commanders = {cid for (cid, board) in slots if board == DeckSlot.Board.COMMANDER}
    if not commanders and deck.format.has_commander:
        eligible = [str(c.pk) for c in Card.objects.filter(pk__in=list(cards)).only("type_line", "oracle_text") if c.can_be_commander]
        if len(eligible) == 1:
            commanders = set(eligible)
    keep = set()
    for card_id, (real, proxies, printing_id) in cards.items():
        qty = real + proxies
        is_proxy = real == 0
        board = DeckSlot.Board.COMMANDER if card_id in commanders else DeckSlot.Board.MAIN
        if board == DeckSlot.Board.COMMANDER:
            qty = 1
        slot = slots.get((card_id, board))
        if slot:
            printing_id = printing_id or slot.preferred_printing_id
            if (slot.quantity, slot.is_proxy, str(slot.preferred_printing_id or "")) != (qty, is_proxy, str(printing_id or "")):
                slot.quantity, slot.is_proxy, slot.preferred_printing_id = qty, is_proxy, printing_id
                slot.save(update_fields=["quantity", "is_proxy", "preferred_printing"])
        else:
            slot = DeckSlot.objects.create(
                deck=deck, card_id=card_id, board=board, quantity=qty, is_proxy=is_proxy, preferred_printing_id=printing_id
            )
        keep.add(slot.pk)
    stale = deck.slots.filter(board__in=[DeckSlot.Board.MAIN, DeckSlot.Board.COMMANDER]).exclude(pk__in=keep)
    if keep_proxies:
        stale = stale.exclude(is_proxy=True)
    stale.delete()
    return deck


@transaction.atomic
def apply_plan(batch, plan, remove=True, deck_binders=None, fixups=None):
    """Write the plan. ``deck_binders`` maps binder name -> FormatProfile for binders that are decks."""
    from . import wishlists

    owner = batch.owner
    wish_rows = [r for r in rows_from_json(batch.rows) if not r.owned]
    if plan.scope == SCOPE_NEW:
        wish_rows = [r for r in wish_rows if (parse_added(r.added) or plan.cutoff) > plan.cutoff]
    wishlists.import_rows(owner, wish_rows, replace=plan.scope != SCOPE_NEW)
    to_write = [
        OwnedCopy(
            owner=owner,
            printing_id=item.key[0],
            condition=item.key[1],
            finish=item.key[2],
            language=item.key[3],
            location=item.key[4],
            quantity=item.new_quantity,
        )
        for item in plan.added + plan.changed
    ]
    OwnedCopy.objects.bulk_create(
        to_write,
        batch_size=1000,
        update_conflicts=True,
        unique_fields=["owner", "printing", "condition", "finish", "language", "location"],
        update_fields=["quantity", "updated_at"],
    )
    removed = 0
    if remove:
        for start in range(0, len(plan.removed), 500):
            q = Q()
            for item in plan.removed[start : start + 500]:
                pid, condition, finish, language, location = item.key
                q |= Q(printing_id=pid, condition=condition, finish=finish, language=language, location=location)
            removed += OwnedCopy.objects.filter(owner=owner).filter(q).delete()[0]

    decks = []
    for binder, profile in (deck_binders or {}).items():
        if plan.scope == SCOPE_NEW:
            # New scans go into the deck already made from the binder; a binder
            # with no deck yet becomes one from its (all new) cards.
            cards = deck_cards_from_rows(batch, binder, fixups, lines=plan.lines)
            if not cards:
                continue
            if binder_ops.linked_deck(owner, binder):
                deck = binder_ops.deck_adjust(
                    owner, binder, {cid: real for cid, (real, _p, _pr) in cards.items() if real},
                    {cid: pr for cid, (_r, _p, pr) in cards.items() if pr},
                )
                decks.append(deck.name)
                continue
        else:
            cards = deck_cards_from_rows(batch, binder, fixups)
        if cards:
            decks.append(sync_deck_from_binder(owner, binder, cards, profile).name)

    batch.status = ImportBatch.Status.APPLIED
    batch.applied_at = timezone.now()
    batch.scanned_through = newest_scan(rows_from_json(batch.rows))
    batch.summary = {
        "added": len(plan.added),
        "changed": len(plan.changed),
        "removed": removed,
        "unmatched": len(plan.unmatched),
        "decks": decks,
    }
    batch.save(update_fields=["status", "applied_at", "scanned_through", "summary"])
    return batch.summary


def default_format():
    return FormatProfile.objects.filter(slug="commander").first() or FormatProfile.objects.first()


@dataclass
class BinderInfo:
    name: str
    cards: int
    deck: Deck | None
    looks_like_deck: bool  # ManaBox binder type says "deck"


def binder_summary(batch):
    """One BinderInfo per binder in the file, for the "this binder is a deck" checkboxes."""
    counts, deck_type = defaultdict(int), set()
    for row in rows_from_json(batch.rows):
        if row.owned and row.binder:
            counts[row.binder] += row.quantity
            if "deck" in row.binder_type:
                deck_type.add(row.binder)
    decks = {d.source_binder: d for d in Deck.objects.filter(owner=batch.owner, source_binder__in=list(counts))}
    return [BinderInfo(n, counts[n], decks.get(n), n in deck_type) for n in sorted(counts)]
