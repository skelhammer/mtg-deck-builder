"""Precons: every preconstructed deck ever sold, from MTGJSON's deck files.

https://mtgjson.com/api/v5/AllDeckFiles.tar.xz holds one JSON file per deck (about 150 MB packed).
It is downloaded to DATA_DIR (never committed), read as a stream, and only what the Explore pages
need is kept: each deck's name, kind, set and date, and its cards as links to our cards and
printings. New precons come out a few times a month, so it is fetched at most once a week.
"""

import json
import logging
import tarfile
from datetime import date, timedelta
from pathlib import PurePosixPath

import httpx
from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .models import Card, Precon, PreconCard, Printing

log = logging.getLogger(__name__)

FILES_URL = "https://mtgjson.com/api/v5/AllDeckFiles.tar.xz"
REFRESH_EVERY = timedelta(days=7)
BOARDS = (("commander", "commander"), ("mainBoard", "main"), ("sideBoard", "sideboard"))
RARITY_RANK = {"mythic": 4, "special": 3, "rare": 3, "uncommon": 2, "common": 1}


def due():
    """True when precons were never loaded or were last loaded over a week ago."""
    last = Precon.objects.aggregate(at=Max("loaded_at"))["at"]
    return last is None or last < timezone.now() - REFRESH_EVERY


def download(dest, progress=None, url=FILES_URL):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    headers = {"User-Agent": settings.SCRYFALL_USER_AGENT}
    with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        total, done = int(r.headers.get("Content-Length") or 0), 0
        with open(part, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if progress and done % (20 << 20) < (1 << 20):
                    pct = f" ({done * 100 // total}%)" if total else ""
                    progress(f"Downloading precon decks: {done / 1e6:,.0f} MB{pct}")
    part.replace(dest)
    return dest


def _date(value):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _finish(entry):
    if entry.get("isEtched"):
        return "etched"
    return "foil" if entry.get("isFoil") else "nonfoil"


def read_deck(data, file_name, cards, printings):
    """One MTGJSON deck -> (Precon, [PreconCard]), or None when none of its cards are known here."""
    rows, cover, best = {}, None, -1
    for key, board in BOARDS:
        for entry in data.get(key) or []:
            ids = entry.get("identifiers") or {}
            oracle, scry = ids.get("scryfallOracleId"), ids.get("scryfallId")
            if oracle not in cards:
                continue
            printing = scry if scry in printings else None
            finish = _finish(entry)
            k = (oracle, board, finish)
            if k in rows:
                rows[k]["quantity"] += int(entry.get("count") or 1)
                continue
            rows[k] = {"card_id": oracle, "printing_id": printing, "board": board, "finish": finish,
                       "quantity": int(entry.get("count") or 1)}
            # The cover: the commander, else the rarest nonland card with a picture.
            if printing:
                rank = 10 if board == "commander" else RARITY_RANK.get(entry.get("rarity"), 0)
                if "Land" in (entry.get("types") or []) and board != "commander":
                    rank = 0
                if rank > best:
                    best, cover = rank, printing
    if not rows:
        return None
    precon = Precon(
        file_name=file_name[:150], name=(data.get("name") or file_name)[:200], set_code=(data.get("code") or "")[:12],
        kind=(data.get("type") or "Deck")[:60], released_at=_date(data.get("releaseDate")),
        card_count=sum(r["quantity"] for r in rows.values() if r["board"] != "sideboard"),
        unique_cards=len({r["card_id"] for r in rows.values()}), cover_id=cover,
    )
    return precon, [PreconCard(precon_id=precon.file_name, **r) for r in rows.values()]


def import_precons(path, progress=None):
    """Replace every precon with the ones in the MTGJSON archive at ``path``. Returns the count."""
    cards = {str(c) for c in Card.objects.values_list("oracle_id", flat=True)}
    printings = {str(p) for p in Printing.objects.values_list("scryfall_id", flat=True)}
    precons, rows, seen = [], [], 0
    with tarfile.open(path, "r|xz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.endswith(".json"):
                continue
            f = tar.extractfile(member)
            if f is None:
                continue
            try:
                data = json.load(f).get("data") or {}
            except ValueError:
                log.warning("Skipped unreadable precon file %s", member.name)
                continue
            seen += 1
            if progress and seen % 250 == 0:
                progress(f"Reading precon decks: {seen:,}")
            found = read_deck(data, PurePosixPath(member.name).stem, cards, printings)
            if found:
                precons.append(found[0])
                rows.extend(found[1])
    if not precons:
        raise RuntimeError("No precon decks found in the archive")
    with transaction.atomic():
        PreconCard.objects.all().delete()
        Precon.objects.all().delete()
        Precon.objects.bulk_create(precons, batch_size=1000)
        PreconCard.objects.bulk_create(rows, batch_size=5000)
    return len(precons)


def sync_precons(progress=None, force=False):
    """Download and load the precons if due (or forced). Returns the count loaded, or None if skipped."""
    if not force and not due():
        return None
    path = download(settings.DATA_DIR / "mtgjson" / "AllDeckFiles.tar.xz", progress)
    try:
        return import_precons(path, progress)
    finally:
        path.unlink(missing_ok=True)  # 150 MB we no longer need
