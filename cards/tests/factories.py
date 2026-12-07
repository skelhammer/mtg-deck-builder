"""Made-up Scryfall-shaped card data for tests. No real collection data."""

import gzip
import json
import uuid
from pathlib import Path

ORACLE_BOLT = "11111111-0000-0000-0000-000000000001"
ORACLE_ROCK = "11111111-0000-0000-0000-000000000002"
ORACLE_DFC = "11111111-0000-0000-0000-000000000003"
ORACLE_DIGITAL = "11111111-0000-0000-0000-000000000004"
ORACLE_LEGEND = "11111111-0000-0000-0000-000000000005"
ORACLE_REVERSIBLE = "11111111-0000-0000-0000-000000000006"

TAG_RAMP = "22222222-0000-0000-0000-000000000001"
TAG_ROCK = "22222222-0000-0000-0000-000000000002"
TAG_WIPE = "22222222-0000-0000-0000-000000000003"


def _img(name):
    base = f"https://cards.scryfall.io/{{size}}/front/{name}.jpg"
    return {s: base.format(size=s) for s in ("small", "normal", "large", "png")}


def legal(**overrides):
    data = {"commander": "legal", "standard": "not_legal", "vintage": "legal"}
    data.update(overrides)
    return data


NUMBERS = {}


def card(oracle_id, name, **extra):
    # Each made-up card gets its own collector number in the test set, as real sets do.
    number = NUMBERS.setdefault(name, str(len(NUMBERS) + 1))
    data = {
        "object": "card",
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{name}-default")),
        "oracle_id": oracle_id,
        "name": name,
        "lang": "en",
        "layout": "normal",
        "mana_cost": "{R}",
        "cmc": 1.0,
        "type_line": "Instant",
        "oracle_text": "Deal 3 damage to any target.",
        "colors": ["R"],
        "color_identity": ["R"],
        "keywords": [],
        "legalities": legal(),
        "game_changer": False,
        "reserved": False,
        "edhrec_rank": 100,
        "games": ["paper", "mtgo"],
        "digital": False,
        "set": "tst",
        "set_name": "Test Set",
        "collector_number": number,
        "rarity": "common",
        "released_at": "2020-01-01",
        "finishes": ["nonfoil", "foil"],
        "promo": False,
        "image_uris": _img(name.replace(" ", "-").lower()),
        "prices": {"usd": "0.50", "usd_foil": "2.00", "usd_etched": None},
    }
    data.update(extra)
    return data


def oracle_cards():
    return [
        card(ORACLE_BOLT, "Test Bolt"),
        card(
            ORACLE_ROCK,
            "Test Rock",
            mana_cost="{2}",
            cmc=2.0,
            type_line="Artifact",
            oracle_text="{T}: Add one mana of any color.",
            colors=[],
            color_identity=[],
            game_changer=True,
            edhrec_rank=5,
        ),
        {
            **card(ORACLE_DFC, "Day Side // Night Side", layout="transform"),
            "mana_cost": None,
            "cmc": 3.0,
            "type_line": "Creature — Human // Creature — Werewolf",
            "oracle_text": None,
            "colors": None,
            "color_identity": ["G"],
            "image_uris": None,
            "card_faces": [
                {"name": "Day Side", "mana_cost": "{2}{G}", "type_line": "Creature — Human",
                 "oracle_text": "Day text.", "colors": ["G"], "power": "2", "toughness": "2",
                 "image_uris": _img("day")},
                {"name": "Night Side", "mana_cost": "", "type_line": "Creature — Werewolf",
                 "oracle_text": "Night text.", "colors": ["G"], "power": "4", "toughness": "4",
                 "image_uris": _img("night")},
            ],
        },
        card(ORACLE_DIGITAL, "Arena Only Thing", legalities=legal(commander="not_legal")),
        card(
            ORACLE_LEGEND,
            "Testa, the Unifier",
            mana_cost="{W}{U}{B}{G}",
            cmc=4.0,
            type_line="Legendary Creature — Phyrexian Angel",
            oracle_text="Flying",
            colors=["W", "U", "B", "G"],
            color_identity=["W", "U", "B", "G"],
            legalities=legal(commander="banned"),
        ),
        {
            **card(None, "Two Sided Reprint", layout="reversible_card"),
            "oracle_id": None,
            "cmc": None,
            "colors": ["U"],
            "color_identity": ["U"],
            "card_faces": [
                {"oracle_id": ORACLE_REVERSIBLE, "name": "Two Sided Reprint", "mana_cost": "{1}{U}",
                 "cmc": 2.0, "type_line": "Sorcery", "oracle_text": "Draw two cards.", "colors": ["U"],
                 "image_uris": _img("reversible")},
            ],
        },
        card("11111111-0000-0000-0000-0000000000ff", "Some Token", layout="token"),
    ]


def default_cards():
    rows = oracle_cards()
    # An older reprint of Test Bolt with its own price.
    rows.append(
        card(ORACLE_BOLT, "Test Bolt", id="33333333-0000-0000-0000-000000000001", set="old",
             set_name="Old Set", released_at="2009-05-01", rarity="uncommon",
             prices={"usd": "1.25", "usd_foil": None, "usd_etched": None})
    )
    for row in rows:
        if row["oracle_id"] == ORACLE_DIGITAL:
            row["digital"] = True
            row["games"] = ["arena"]
    return rows


def oracle_tags():
    return [
        {"object": "tag", "id": TAG_RAMP, "label": "ramp", "slug": "ramp", "type": "oracle",
         "description": "Mana acceleration.", "parent_ids": [], "child_ids": [TAG_ROCK], "aliases": ["acceleration"],
         "taggings": [{"oracle_id": ORACLE_DFC, "weight": "median"}]},
        {"object": "tag", "id": TAG_ROCK, "label": "mana-rock", "slug": "mana-rock", "type": "oracle",
         "description": None, "parent_ids": [TAG_RAMP], "child_ids": [], "aliases": [],
         "taggings": [{"oracle_id": ORACLE_ROCK, "weight": "median"},
                      {"oracle_id": "99999999-0000-0000-0000-000000000000", "weight": "median"}]},
        {"object": "tag", "id": TAG_WIPE, "label": "sweeper", "slug": "sweeper", "type": "oracle",
         "description": None, "parent_ids": [], "child_ids": [], "aliases": ["boardwipe", "wipe"],
         "taggings": [{"oracle_id": ORACLE_BOLT, "weight": "median"}]},
    ]


def write_jsonl_gz(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    return path


def gz_bytes(rows):
    return gzip.compress("".join(json.dumps(r) + "\n" for r in rows).encode())
