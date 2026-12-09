# MTG Deck Builder

A self-hosted Commander deck builder that knows every Magic: The Gathering card, tracks the cards you own, and (in later phases) checks legality and suggests budget upgrades that fit each deck. It runs on your own computer, works offline after a sync, and costs nothing to operate: all card data comes from free bulk downloads.

> Status: **Phase 2 of 6** (collection and decks). Card data, search, collection import and decks work. Legality checks, pricing and suggestions come next. See [Roadmap](#roadmap), and [ARCHITECTURE.md](ARCHITECTURE.md) for how it works and the design decisions.

## Features so far

- **Every card, offline.** A *Sync card data* button downloads Scryfall's daily bulk files (about 110 MB compressed) and loads roughly 35,000 cards, 105,000 paper printings and 230,000 community tags into PostgreSQL in about a minute.
- **Saved searches.** Keep any card search under a name and run it again in one click.
- **Card search** by name (typo-tolerant), rules text, type, color identity, mana value, format legality, Scryfall Tagger tags (e.g. `ramp`, `board-wipe`, including sub-tags), price and Game Changer status.
- **Card pages** with Oracle text, legality, tags, official rulings and every paper printing with its TCGplayer price, Cardmarket (€) and MTGO (tix) prices, buy links, and the date of those prices.
- **Image cache.** Card images are fetched once from Scryfall's CDN and served from disk after that.
- **Collection import from ManaBox.** Upload a CSV export (whole collection or one binder) and see what will be added, changed or removed before anything is saved. Re-importing the same file never doubles anything; rows that don't match a card can be fixed by hand, and the fix is remembered.
- **Binders become decks.** Tick which ManaBox binders are decks during import; re-importing updates them.
- **Decks.** Create a deck, paste a list from MTG Arena / Moxfield / plain text, or build it card by card. Prices are saved at each card-data sync for the cards anyone owns, wants or plays, so card pages chart a price over time, Value history lists your cards' biggest gains and losses (day, week or month), and a wish-list card can carry a price alert that fires when it drops to your price. Card pages also list the precon decks the card came in. Added the wrong printing? Editing a collection card has a Change version button that opens every version as pictures to pick from, and a card's pop-up has a Versions button with the same pictures: opened from a deck or collection card, tapping one switches your copy to it. Share a deck from its Info tab: anyone with the link sees its cards, pictures, curve and price without logging in (never your collection), and the other players on your server find it under Explore → Players' decks and can copy it. Explore every precon deck ever sold (Commander decks, theme decks, Secret Lair drops and more, from MTGJSON): see how much of one you own, copy it to your decks, or add one you bought to your collection as a binder. Put decks in folders to group the deck list your way, and search the list by name, commander, format or folder.
- **Deck page.** Four tabs. **Cards:** list, grid, compact or stacked views; group by type, mana value, color, job or owned; sort by name, mana value or price; each group shows its count and price. Foil cards shine like foils. Tap a card, then flip through the deck with the arrows, arrow keys or a swipe. Unlock the deck with the lock button to add cards, change counts and remove cards right there (and from a card's pop-up); lock it again when you're done. Tag cards (combo, win con, cut first…) and group or highlight the deck by tag; keep cards you're considering on a maybeboard that counts for nothing; and use Select to tick several cards and move, tag or remove them together. Filters narrow the deck by type, rules text, mana value, color, rarity, price, set, artist, tag or ownership, all at once. Play a practice game from the Test tab: draw, play lands and spells, tap, counters, tokens, life, graveyard, exile and the command zone (with commander tax). **Stats:** mana value by color, colored mana in costs, mana sources, card types, subtypes, jobs, grade, rarity, the tokens the deck makes, and the mana base. Tapping any of them shows just those cards. **Test:** a sample hand and draw odds. **Info:** rules problems, bracket, value at TCGplayer, Cardmarket and MTGO, the cards still to buy (copy them for TCGplayer Mass Entry or a wish list), notes with [[Card]] links, and the list as text.
- **MTG Arena too.** Import your Arena collection beside the paper one. Arena decks (Historic Brawl, Historic, Standard and more) show the wildcards left to craft by rarity.
- **Value history.** What the collection and each paper deck were worth after every sync and import, as a chart with the change over 7 and 30 days.
- **Export.** The collection (or one binder) as a ManaBox-style CSV that ManaBox and this app import, decks as text or CSV, and wish lists in the format stores' mass-entry boxes read.
- **Sets.** Every set with the percent you've collected (that printing, or any version), its cards with the missing ones dimmed, and the missing ones one click from a wish list.
- **Ask AI.** Ask Claude about a deck or your cards; it sees the list, the rule problems and what you own, and card names in the answer link to their pages. Uses Claude Code on your Claude plan, or the Anthropic API, whichever you've set up.
- **Wish lists.** ManaBox wish lists import; any card or a deck's missing cards can go on one, with prices.
- **Ownership warnings.** "Sol Ring: own 2, used in 3 decks (A, B, C)". Mark a slot as a proxy when you share a card between decks on purpose; cards you don't own at all are flagged.
- **Use it from your phone.** `python manage.py serve` runs the app on your home network and prints the address to open on your phone.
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

### Using it from your phone

```sh
python manage.py serve
```

This serves the app on your home network (with [waitress](https://docs.pylonsproject.org/projects/waitress/)) and prints the address to open on a phone connected to the same Wi-Fi. The computer's own network addresses are allowed automatically. On Windows, allow Python through the firewall for private networks when asked. Set `DJANGO_DEBUG=0` in `.env` for everyday use.

### Importing a ManaBox collection

In ManaBox, open the Collection tab (or a binder), use the top-right menu and choose Export. Upload the CSV under **Import**. CSV files are gitignored, so an export dropped into the project folder is never committed.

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
2. **Collection and decks** (done): ManaBox CSV import with a preview and re-import sync (binders can become decks), decklist paste, phone upload page, collection and deck screens, ownership warnings, proxy flag.
3. **Legality**: Commander and Standard format profiles; banned, color identity, duplicate and Game Changer checks; house-rule override.
4. **Pricing and selling**: MTGJSON cash prices, condition discounts, sell / hunt / buy lists, CSV export.
5. **Analysis**: deck stats, themes from tags, Commander Spellbook combos and bracket estimate.
6. **Suggestions**: budget-filtered, bracket-aware upgrades labeled owned / new / buy, each with a proposed cut; keep list.

## License

[MIT](LICENSE). Card data, prices and images belong to their providers and are not covered by this license.
