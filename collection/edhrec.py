"""What other players run with a commander, from EDHREC's public commander pages.

Fetched only when asked for, cached in DATA_DIR/edhrec for a week, and read offline after that.
Nothing about the user is sent: the request names only the commander.
"""

import json
import re
import time

import httpx
from django.conf import settings

BASE = "https://json.edhrec.com/pages/commanders/{slug}.json"
MAX_AGE = 7 * 24 * 3600


class LookupFailed(Exception):
    pass


def slug(names):
    """EDHREC's page name: front faces, lower case, punctuation dropped; partners joined alphabetically."""
    parts = []
    for name in names:
        front = name.split(" // ")[0].lower()
        front = re.sub(r"['’,.!?]", "", front)
        parts.append(re.sub(r"[^a-z0-9]+", "-", front).strip("-"))
    return "-".join(sorted(parts))


def _path(page):
    return settings.DATA_DIR / "edhrec" / f"{page}.json"


def fetch(names, transport=None, refresh=False):
    """The commander page's JSON, from the cache when it's fresh enough."""
    page = slug(names)
    path = _path(page)
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < MAX_AGE:
        return json.loads(path.read_text(encoding="utf-8")), path.stat().st_mtime
    try:
        with httpx.Client(transport=transport, timeout=20, headers={"User-Agent": settings.SCRYFALL_USER_AGENT, "Accept": "application/json"}) as http:
            response = http.get(BASE.format(slug=page), follow_redirects=True)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        if path.exists():  # offline or blocked: an old copy beats nothing
            return json.loads(path.read_text(encoding="utf-8")), path.stat().st_mtime
        raise LookupFailed(str(exc)) from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data, time.time()


def card_lists(data):
    """[(heading, [{name, decks, of, share, synergy}])] in EDHREC's order."""
    lists = []
    for block in data.get("container", {}).get("json_dict", {}).get("cardlists", []):
        rows = []
        for view in block.get("cardviews", []):
            decks, of = view.get("num_decks") or 0, view.get("potential_decks") or 0
            rows.append({
                "name": view.get("name", ""),
                "decks": decks,
                "of": of,
                "share": round(decks / of * 100) if of else None,
                "synergy": round((view.get("synergy") or 0) * 100),
            })
        if rows:
            lists.append((block.get("header", ""), rows))
    return lists
