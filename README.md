# MTG Deck Builder

A self-hosted Commander deck builder that knows every Magic: The Gathering card, tracks the cards you own, and (in later phases) checks legality and suggests budget upgrades that fit each deck. It runs on your own computer, works offline after a sync, and costs nothing to operate: all card data comes from free bulk downloads.

> Status: **Phase 1 of 6** (foundation). Card data sync, card search and card pages work. Collection import, decks, legality checks, pricing and suggestions come next. See [Roadmap](#roadmap), and [ARCHITECTURE.md](ARCHITECTURE.md) for how it works and the design decisions.

## Features so far

- **Every card, offline.** A *Sync card data* button downloads Scryfall's daily bulk files (about 110 MB compressed) and loads roughly 35,000 cards, 105,000 paper printings and 230,000 community tags into PostgreSQL in about a minute.
- **Card search** by name (typo-tolerant), rules text, type, color identity, mana value, format legality, Scryfall Tagger tags (e.g. `ramp`, `board-wipe`, including sub-tags), price and Game Changer status.
- **Card pages** with Oracle text, legality, tags and every paper printing with its retail price and the date of that price.
- **Image cache.** Card images are fetched once from Scryfall's CDN and served from disk after that.
- **Login from day one**, so the app can be opened from a phone on the same network without being open to everyone on it.
- Legality and the Game Changer list are never hard-coded: they are read from synced data.

## Requirements

- Python 3.15
- PostgreSQL 18
- About 1 GB of disk for bulk files, the database and cached images

## Setup

```sh
git clone https://github.com/skelhammer/mtg-deck-builder.git
cd mtg-deck-builder
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Create a database and a user for the app (the user needs `CREATEDB` only if you want to run the tests):

```sql
CREATE ROLE mtg LOGIN PASSWORD 'choose-a-password' CREATEDB;
CREATE DATABASE mtg_deck_builder OWNER mtg ENCODING 'UTF8';
```

Copy `.env.example` to `.env` and fill in `DJANGO_SECRET_KEY` and `DATABASE_PASSWORD`. Then:

```sh
python manage.py migrate
python manage.py createsuperuser      # your login
python manage.py sync_cards           # or press "Sync card data" in Settings
python manage.py runserver
```

Open http://localhost:8000 and log in.

## Running the tests

```sh
python manage.py test
```

Tests use small made-up card data and a fake Scryfall, so they run offline.

## Data sources and etiquette

| Source | Used for |
| --- | --- |
| [Scryfall bulk data](https://scryfall.com/docs/api/bulk-data) | Cards, printings, legality, retail prices, images, Oracle tags |
| [MTGJSON](https://mtgjson.com/) (planned) | Cash (buylist) prices |
| [Commander Spellbook](https://commanderspellbook.com/) (planned) | Combos and bracket estimates |

Downloaded data stays on your machine: bulk files and cached images go in `data/`, which is gitignored, and this repository never contains Scryfall or MTGJSON data. The app identifies itself to Scryfall with a User-Agent, uses bulk files instead of thousands of API calls, and caches images locally, in line with [Scryfall's API guidelines](https://scryfall.com/docs/api). Scryfall prices are updated about once a day, so every price is shown with its sync date.

This project is unofficial Fan Content permitted under the Wizards of the Coast [Fan Content Policy](https://company.wizards.com/en/legal/fancontentpolicy). It is not approved or endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast. ©Wizards of the Coast LLC. Card data and images are provided by Scryfall; this project is not produced by or endorsed by Scryfall.

## Roadmap

1. **Foundation** (done): Django project, PostgreSQL, data model, Scryfall sync, card search.
2. **Collection and decks**: ManaBox CSV import with a preview and re-import sync (binders can become decks), decklist paste, phone upload page, collection and deck screens, ownership warnings, proxy flag.
3. **Legality**: Commander and Standard format profiles; banned, color identity, duplicate and Game Changer checks; house-rule override.
4. **Pricing and selling**: MTGJSON cash prices, condition discounts, sell / hunt / buy lists, CSV export.
5. **Analysis**: deck stats, themes from tags, Commander Spellbook combos and bracket estimate.
6. **Suggestions**: budget-filtered, bracket-aware upgrades labeled owned / new / buy, each with a proposed cut; keep list.

## License

[MIT](LICENSE). Card data, prices and images belong to their providers and are not covered by this license.
