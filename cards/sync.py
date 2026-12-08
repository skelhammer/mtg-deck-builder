"""Scryfall bulk sync: download the bulk files and upsert them into Postgres.

Three files are used (https://scryfall.com/docs/api/bulk-data):

* Oracle Cards  - one object per unique card            -> Card
* Default Cards - every printing, English where possible -> Printing (paper only)
* Oracle Tags   - Scryfall Tagger tags and their links   -> OracleTag, CardTag

Legality, prices and the Game Changer flag all come from these files, so none of
them is ever hard-coded.
"""

import logging
import threading

import httpx
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from .models import Card, CardTag, OracleTag, Printing, Ruling, Set, SyncLog, Token
from .scryfall import ScryfallClient, iter_jsonl

log = logging.getLogger(__name__)

BULK_TYPES = ("oracle_cards", "default_cards", "oracle_tags")
OPTIONAL_BULK_TYPES = ("rulings",)  # downloaded when Scryfall lists it; the sync works without it
SOURCE = "scryfall"
BATCH = 1000
STALE_AFTER = timedelta(hours=2)

# Layouts that are not cards you put in a deck.
SKIP_LAYOUTS = {"token", "double_faced_token", "emblem", "art_series"}
IMAGE_SIZES = ("small", "normal", "large")

_sync_lock = threading.Lock()


class SyncAlreadyRunning(RuntimeError):
    pass


# --------------------------------------------------------------------------- parsing


def _decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _date(value):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _faces(data):
    return data.get("card_faces") or []


def oracle_id_of(data):
    if data.get("oracle_id"):
        return data["oracle_id"]
    # Reversible cards carry the Oracle ID on each face instead.
    for face in _faces(data):
        if face.get("oracle_id"):
            return face["oracle_id"]
    return None


def card_from_json(data):
    """Build an unsaved Card from a Scryfall card object, or None to skip it."""
    if data.get("layout") in SKIP_LAYOUTS:
        return None
    oracle_id = oracle_id_of(data)
    if not oracle_id:
        return None
    faces = _faces(data)

    def joined(key, sep=" // "):
        top = data.get(key)
        if top:
            return top
        return sep.join(f[key] for f in faces if f.get(key))

    def first(key):
        if data.get(key) not in (None, ""):
            return data[key]
        for face in faces:
            if face.get(key) not in (None, ""):
                return face[key]
        return ""

    colors = data.get("colors")
    if colors is None:
        colors = sorted({c for f in faces for c in f.get("colors", [])})
    cmc = data.get("cmc")
    if cmc is None:
        cmc = faces[0].get("cmc", 0) if faces else 0

    return Card(
        oracle_id=oracle_id,
        name=data["name"],
        layout=data.get("layout", ""),
        mana_cost=joined("mana_cost"),
        mana_value=_decimal(cmc) or Decimal(0),
        type_line=joined("type_line"),
        oracle_text=joined("oracle_text", sep="\n//\n"),
        colors=list(colors),
        color_identity=list(data.get("color_identity", [])),
        keywords=list(data.get("keywords", [])),
        produced_mana=list(data.get("produced_mana", [])),
        power=str(first("power")),
        toughness=str(first("toughness")),
        loyalty=str(first("loyalty")),
        legalities=data.get("legalities", {}),
        is_game_changer=bool(data.get("game_changer")),
        is_reserved=bool(data.get("reserved")),
        edhrec_rank=data.get("edhrec_rank"),
        card_faces=[
            {
                k: f.get(k, "")
                for k in ("name", "mana_cost", "type_line", "oracle_text", "power", "toughness", "loyalty")
            }
            for f in faces
        ],
    )


STORES = ("tcgplayer", "cardmarket", "cardhoarder")
STORE_HOSTS = ("tcgplayer.com", "cardmarket.com", "cardhoarder.com")


def _buy_links(data):
    """Store links Scryfall gives for a printing, https only and only to the stores we name."""
    links = {}
    for store in STORES:
        url = (data.get("purchase_uris") or {}).get(store, "")
        host = httpx.URL(url).host if url.startswith("https://") else ""
        if host and any(host == h or host.endswith("." + h) for h in STORE_HOSTS):
            links[store] = url
    return links


def printing_from_json(data, as_of):
    """Build an unsaved Printing from a Scryfall card object, or None to skip it."""
    if data.get("digital") or "paper" not in data.get("games", ["paper"]):
        return None
    oracle_id = oracle_id_of(data)
    if not oracle_id or data.get("layout") in SKIP_LAYOUTS:
        return None
    if data.get("image_uris"):
        image_sets = [data["image_uris"]]
    else:
        image_sets = [f["image_uris"] for f in _faces(data) if f.get("image_uris")]
    prices = data.get("prices") or {}
    return Printing(
        scryfall_id=data["id"],
        card_id=oracle_id,
        set_code=data.get("set", ""),
        set_name=data.get("set_name", ""),
        collector_number=data.get("collector_number", ""),
        lang=data.get("lang", "en"),
        rarity=data.get("rarity", ""),
        released_at=_date(data.get("released_at")),
        finishes=list(data.get("finishes", [])),
        artist=(data.get("artist") or "")[:200],
        promo=bool(data.get("promo")),
        images=[{s: img[s] for s in IMAGE_SIZES if img.get(s)} for img in image_sets],
        price_retail=_decimal(prices.get("usd")),
        price_retail_foil=_decimal(prices.get("usd_foil")),
        price_retail_etched=_decimal(prices.get("usd_etched")),
        price_eur=_decimal(prices.get("eur")),
        price_eur_foil=_decimal(prices.get("eur_foil")),
        price_tix=_decimal(prices.get("tix")),
        buy_links=_buy_links(data),
        prices_as_of=as_of,
    )


# --------------------------------------------------------------------------- importing

CARD_FIELDS = [
    f.name
    for f in Card._meta.concrete_fields
    if f.name not in ("oracle_id", "default_printing", "first_released_at", "updated_at", "arena_rarity", "tokens")
] + ["updated_at"]
PRINTING_FIELDS = [
    f.name
    for f in Printing._meta.concrete_fields
    if f.name not in ("scryfall_id", "price_buylist", "price_buylist_foil")
]


def _flush(model, rows, unique, fields):
    if rows:
        model.objects.bulk_create(rows, update_conflicts=True, unique_fields=unique, update_fields=fields)
    return len(rows)


def import_oracle_cards(path, progress=None):
    """Upsert Cards. Returns (count, {oracle_id: representative scryfall_id})."""
    count, batch, representative = 0, [], {}
    now = timezone.now()
    for data in iter_jsonl(path):
        card = card_from_json(data)
        if card is None:
            continue
        card.updated_at = now
        representative[str(card.oracle_id)] = data.get("id")
        batch.append(card)
        if len(batch) >= BATCH:
            count += _flush(Card, batch, ["oracle_id"], CARD_FIELDS)
            batch = []
            if progress:
                progress(f"Importing cards: {count:,}")
    count += _flush(Card, batch, ["oracle_id"], CARD_FIELDS)
    return count, representative


def import_printings(path, as_of, progress=None):
    known = {str(pk) for pk in Card.objects.values_list("oracle_id", flat=True)}
    count, batch = 0, []
    for data in iter_jsonl(path):
        printing = printing_from_json(data, as_of)
        if printing is None or str(printing.card_id) not in known:
            continue
        batch.append(printing)
        if len(batch) >= BATCH:
            count += _flush(Printing, batch, ["scryfall_id"], PRINTING_FIELDS)
            batch = []
            if progress:
                progress(f"Importing printings: {count:,}")
    count += _flush(Printing, batch, ["scryfall_id"], PRINTING_FIELDS)
    return count


RARITY_ORDER = {"common": 0, "uncommon": 1, "rare": 2, "mythic": 3}


def import_arena_rarities(path, progress=None):
    """Mark which cards are on MTG Arena and the lowest rarity they have there (what a wildcard costs).

    Arena printings include digital-only ones (Arena reprint sets), which aren't stored as printings,
    so this reads every printing in the file.
    """
    if progress:
        progress("Finding the cards on MTG Arena")
    lowest = {}
    for data in iter_jsonl(path):
        if "arena" not in data.get("games", []):
            continue
        oracle_id = oracle_id_of(data)
        if not oracle_id:
            continue
        rarity = data.get("rarity", "")
        if rarity not in RARITY_ORDER:
            rarity = "rare"  # special / bonus rarity: crafted with a rare wildcard
        if oracle_id not in lowest or RARITY_ORDER[rarity] < RARITY_ORDER[lowest[oracle_id]]:
            lowest[oracle_id] = rarity
    current = {str(oid): r for oid, r in Card.objects.values_list("oracle_id", "arena_rarity")}
    changed = [
        Card(oracle_id=oid, arena_rarity=lowest.get(oid, ""))
        for oid, old in current.items()
        if lowest.get(oid, "") != old
    ]
    Card.objects.bulk_update(changed, ["arena_rarity"], batch_size=2000)
    return sum(1 for oid in current if oid in lowest)


TOKEN_LAYOUTS = {"token", "double_faced_token", "emblem"}


@transaction.atomic
def import_tokens(path, progress=None):
    """Store the tokens and emblems cards make, and which ones each card makes, from the printings file."""
    if progress:
        progress("Finding the tokens cards make")
    tokens, makes = {}, {}
    for data in iter_jsonl(path):
        if data.get("layout") in TOKEN_LAYOUTS:
            if data.get("lang", "en") == "en" and not data.get("digital"):
                tokens[data["id"]] = data
            continue
        oracle_id = oracle_id_of(data)
        if not oracle_id:
            continue
        for part in data.get("all_parts") or ():
            if part.get("component") == "token" and part.get("id") != data["id"]:
                # One token per name: different printings of a card point at different printings of its token.
                makes.setdefault(oracle_id, {}).setdefault(part.get("name", ""), part["id"])
    used = {tid for named in makes.values() for tid in named.values() if tid in tokens}
    rows = []
    for tid in used:
        data = tokens[tid]
        faces = _faces(data)
        front = faces[0] if faces else data
        image_sets = [data["image_uris"]] if data.get("image_uris") else [f["image_uris"] for f in faces if f.get("image_uris")]
        rows.append(Token(
            scryfall_id=tid, name=data.get("name", ""), type_line=data.get("type_line", ""),
            power=str(data.get("power", front.get("power", "")) or ""), toughness=str(data.get("toughness", front.get("toughness", "")) or ""),
            oracle_text=data.get("oracle_text", front.get("oracle_text", "")) or "",
            images=[{s: img[s] for s in IMAGE_SIZES if img.get(s)} for img in image_sets],
        ))
    Token.objects.bulk_create(rows, batch_size=2000, update_conflicts=True, unique_fields=["scryfall_id"],
                              update_fields=["name", "type_line", "power", "toughness", "oracle_text", "images"])
    current = {str(oid): t for oid, t in Card.objects.values_list("oracle_id", "tokens")}
    changed = []
    for oid, old in current.items():
        new = sorted(t for t in makes.get(oid, {}).values() if t in used)
        if new != old:
            changed.append(Card(oracle_id=oid, tokens=new))
    Card.objects.bulk_update(changed, ["tokens"], batch_size=2000)
    return len(used)


@transaction.atomic
def import_rulings(path, progress=None):
    """Replace every card's rulings with the ones in Scryfall's rulings file."""
    if progress:
        progress("Importing rulings")
    known = {str(pk) for pk in Card.objects.values_list("oracle_id", flat=True)}
    rows = [
        Ruling(card_id=r["oracle_id"], source=r.get("source", ""), published_at=_date(r.get("published_at")), comment=r.get("comment", ""))
        for r in iter_jsonl(path)
        if r.get("oracle_id") in known and r.get("comment")
    ]
    Ruling.objects.all().delete()
    Ruling.objects.bulk_create(rows, batch_size=5000)
    return len(rows)


def import_sets(client, progress=None):
    """Store Scryfall's set list: names, types, release dates and icons."""
    if progress:
        progress("Updating the set list")
    rows = [
        Set(
            code=s["code"],
            name=s.get("name", s["code"]),
            set_type=s.get("set_type", ""),
            released_at=_date(s.get("released_at")),
            card_count=s.get("card_count") or 0,
            parent_code=s.get("parent_set_code", ""),
            icon_url=s.get("icon_svg_uri", ""),
            digital=bool(s.get("digital")),
        )
        for s in client.sets()
        if s.get("code")
    ]
    fields = ["name", "set_type", "released_at", "card_count", "parent_code", "icon_url", "digital"]
    Set.objects.bulk_create(rows, update_conflicts=True, unique_fields=["code"], update_fields=fields, batch_size=1000)
    return len(rows)


def link_cards_to_printings(representative):
    """Set each Card's first paper release date and its representative printing.

    Cards with no paper printing at all (Arena-only digital cards) are removed,
    unless a deck already uses one.
    """
    Card.objects.filter(printings__isnull=True, deck_slots__isnull=True).delete()
    with connection.cursor() as cur:
        cur.execute(
            """
            UPDATE cards_card c SET first_released_at = p.first
            FROM (SELECT card_id, MIN(released_at) AS first FROM cards_printing GROUP BY card_id) p
            WHERE c.oracle_id = p.card_id
            """
        )
    existing = {str(pk) for pk in Printing.objects.values_list("scryfall_id", flat=True)}
    updates = [
        Card(oracle_id=oid, default_printing_id=pid)
        for oid, pid in representative.items()
        if pid and pid in existing
    ]
    Card.objects.bulk_update(updates, ["default_printing"], batch_size=2000)
    # Cards whose representative printing was digital-only: fall back to the newest
    # non-promo paper printing.
    with connection.cursor() as cur:
        cur.execute(
            """
            UPDATE cards_card c SET default_printing_id = p.scryfall_id
            FROM (
                SELECT DISTINCT ON (card_id) card_id, scryfall_id FROM cards_printing
                ORDER BY card_id, promo, released_at DESC NULLS LAST
            ) p
            WHERE c.oracle_id = p.card_id
              AND (c.default_printing_id IS NULL
                   OR NOT EXISTS (SELECT 1 FROM cards_printing x WHERE x.scryfall_id = c.default_printing_id))
            """
        )


def import_oracle_tags(path, progress=None):
    """Replace all tags and taggings in one transaction. Returns the tagging count."""
    known = {str(pk) for pk in Card.objects.values_list("oracle_id", flat=True)}
    tags, parent_links, taggings = [], [], []
    for data in iter_jsonl(path):
        if data.get("type", "oracle") != "oracle":
            continue
        tags.append(
            OracleTag(
                id=data["id"],
                slug=data["slug"],
                label=data.get("label") or data["slug"],
                description=data.get("description") or "",
                aliases=list(data.get("aliases") or []),
            )
        )
        parent_links.extend((data["id"], pid) for pid in data.get("parent_ids") or [])
        taggings.extend(
            (t["oracle_id"], data["id"], t.get("weight") or "")
            for t in data.get("taggings") or []
            if t.get("oracle_id") in known
        )

    tag_ids = {str(t.id) for t in tags}
    Through = OracleTag.parents.through
    with transaction.atomic():
        CardTag.objects.all().delete()
        Through.objects.all().delete()
        OracleTag.objects.exclude(id__in=tag_ids).delete()
        # Slugs can move between tag ids; clear clashes before the upsert.
        OracleTag.objects.filter(slug__in=[t.slug for t in tags]).exclude(id__in=tag_ids).delete()
        OracleTag.objects.bulk_create(
            tags,
            batch_size=BATCH,
            update_conflicts=True,
            unique_fields=["id"],
            update_fields=["slug", "label", "description", "aliases"],
        )
        Through.objects.bulk_create(
            [
                Through(from_oracletag_id=child, to_oracletag_id=parent)
                for child, parent in parent_links
                if parent in tag_ids
            ],
            batch_size=5000,
            ignore_conflicts=True,
        )
        if progress:
            progress(f"Linking {len(taggings):,} card tags")
        CardTag.objects.bulk_create(
            [CardTag(card_id=c, tag_id=t, weight=w) for c, t, w in taggings],
            batch_size=5000,
            ignore_conflicts=True,
        )
    return len(taggings)


# --------------------------------------------------------------------------- orchestration


def _last_versions():
    last = SyncLog.objects.filter(source=SOURCE, status=SyncLog.Status.SUCCESS).first()
    return last.source_versions if last else {}


def run_sync(sync_log, client=None, force=False):
    """Run a full sync, recording progress and the result on ``sync_log``."""

    def progress(message):
        sync_log.message = message
        sync_log.save(update_fields=["message"])
        log.info(message)

    owns_client = client is None
    client = client or ScryfallClient()
    try:
        progress("Checking Scryfall for new data")
        index = client.bulk_index()
        missing = [t for t in BULK_TYPES if t not in index]
        if missing:
            raise RuntimeError(f"Scryfall bulk index is missing {', '.join(missing)}")
        versions = {t: index[t]["updated_at"] for t in BULK_TYPES + OPTIONAL_BULK_TYPES if t in index}
        if not force and versions == _last_versions():
            sync_log.status = SyncLog.Status.SUCCESS
            sync_log.message = "Already up to date"
            sync_log.source_versions = versions
            return sync_log

        folder = settings.DATA_DIR / "scryfall"
        paths = {}
        for bulk_type in [t for t in BULK_TYPES + OPTIONAL_BULK_TYPES if t in index]:
            entry = index[bulk_type]
            url = entry.get("jsonl_download_uri") or entry.get("download_uri")
            name = entry.get("name", bulk_type)

            def report(done, total, name=name):
                pct = f" ({done * 100 // total}%)" if total else ""
                progress(f"Downloading {name}: {done / 1e6:,.0f} MB{pct}")

            progress(f"Downloading {name}")
            paths[bulk_type] = client.download(url, folder / f"{bulk_type}.jsonl.gz", progress=report)

        as_of = timezone.now()
        cards, representative = import_oracle_cards(paths["oracle_cards"], progress)
        printings = import_printings(paths["default_cards"], as_of, progress)
        progress("Linking cards to printings")
        link_cards_to_printings(representative)
        cards = Card.objects.count()  # after Arena-only cards are dropped
        import_arena_rarities(paths["default_cards"], progress)
        import_tokens(paths["default_cards"], progress)
        try:
            import_sets(client, progress)
        except Exception as exc:  # the set list is a nice-to-have; cards still sync without it
            log.warning("Set list not updated: %s", exc)
        taggings = import_oracle_tags(paths["oracle_tags"], progress)
        if "rulings" in paths:
            import_rulings(paths["rulings"], progress)
        if owns_client:  # a real sync, not a test's stand-in Scryfall
            try:  # every precon deck ever sold (weekly; a nice-to-have, so a failure doesn't fail the sync)
                from .precons import sync_precons

                sync_precons(progress)
            except Exception as exc:
                log.warning("Precon decks not updated: %s", exc)
        try:  # new prices: note what everyone's collection and decks are worth now
            from collection.values import snapshot_everyone

            progress("Updating value history")
            snapshot_everyone()
        except Exception as exc:
            log.warning("Value history not updated: %s", exc)
        try:  # price history of the cards people have or want, and wish-list price alerts
            from collection.prices import check_alerts, record_prices

            progress("Saving price history")
            record_prices()
            check_alerts()
        except Exception as exc:
            log.warning("Price history not updated: %s", exc)

        sync_log.status = SyncLog.Status.SUCCESS
        sync_log.rows_changed = cards + printings + taggings
        sync_log.source_versions = versions
        sync_log.message = f"{cards:,} cards, {printings:,} printings, {taggings:,} card tags"
        return sync_log
    except Exception as exc:  # recorded on the log and re-raised for the caller
        sync_log.status = SyncLog.Status.FAILED
        sync_log.message = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        sync_log.finished_at = timezone.now()
        sync_log.save()
        if owns_client:
            client.close()


def running_sync():
    """The sync in progress, if any. Syncs stuck for hours are marked failed."""
    cutoff = timezone.now() - STALE_AFTER
    SyncLog.objects.filter(status=SyncLog.Status.RUNNING, started_at__lt=cutoff).update(
        status=SyncLog.Status.FAILED, message="Interrupted", finished_at=timezone.now()
    )
    return SyncLog.objects.filter(status=SyncLog.Status.RUNNING).first()


def start_sync_in_background(force=False):
    """Start a sync on a background thread and return its SyncLog."""
    if not _sync_lock.acquire(blocking=False):
        raise SyncAlreadyRunning("A sync is already running")
    if running_sync():  # e.g. one started from the command line
        _sync_lock.release()
        raise SyncAlreadyRunning("A sync is already running")
    sync_log = SyncLog.objects.create(source=SOURCE)

    def worker():
        try:
            run_sync(sync_log, force=force)
        except Exception:
            log.exception("Card sync failed")
        finally:
            connection.close()
            _sync_lock.release()

    threading.Thread(target=worker, name="card-sync", daemon=True).start()
    return sync_log
