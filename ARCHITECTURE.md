# Architecture

How the MTG Deck Builder is put together, the decisions behind it, and the rules later phases must follow. The [README](README.md) covers setup; this file covers design.

## Goals

A personal Commander deck builder for casual play that:

1. Holds a whole collection and every deck, with quantities and condition, for paper and for MTG Arena.
2. Checks every deck for legality (Commander first; Standard for deck checks only).
3. Suggests synergy upgrades within a budget, preferring cards already owned, then cheap cards printed after the collection's newest card.
4. Shows which spare cards are worth selling, at online and cash prices.

Out of scope: hosting on a public server, competitive play. Paid services are optional extras only; everything else works for $0.

## Decisions

| Area | Decision |
| --- | --- |
| Where it runs | A local web app on the owner's computer, opened in a browser. `manage.py serve` (waitress + WhiteNoise) makes it reachable from a phone on the same home network; the computer's own addresses are allowed automatically, so no address is ever written into the repo. |
| Stack | Python 3.15, Django 6.1, PostgreSQL 18. Plain Django templates and one responsive stylesheet; no front-end framework. |
| Cost | $0 to run. Only free data downloads; the deck tools are rule-based. The optional AI helper uses either the Claude Code tool on your Claude plan (no extra cost) or the Anthropic API (billed per question), whichever is set up. |
| Card data refresh | Manual: a **Sync card data** button (or `manage.py sync_cards`), pressed after a set release or before pricing decisions. |
| Offline | Everything works offline except sync, first-time image loads, Commander Spellbook lookups (cached per deck), and a commander's popular cards from EDHREC (cached a week; only the commander's name is sent), and Ask AI. |
| Users | Login required on every page from day one. Collection and deck rows carry an `owner`, so a second player can get an account without a schema change. |
| Formats | Rules live in `FormatProfile` rows, so Standard is a profile, not a rewrite. |
| Hard-coding | Never hard-code legality, ban lists, or the Game Changer list: read them from synced data. Bracket limits are settings, not code. |
| Screens | Laptop first; card lookup, deck view and import are designed for phone from the start. |
| Versions | Track the newest releases of Python, Django, PostgreSQL and dependencies. |

## Layout

```
config/       settings (all secrets and machine-specific values from .env), root URLs
accounts/     custom User model
cards/        card knowledge: models, Scryfall client, sync, search, card pages, image cache, `serve` command
collection/   ownership and decks: models, importing.py (CSV import), decklist.py (paste),
              ownership.py (warnings), collection and deck views
templates/    base layout and pages
static/css/   app.css (light and dark, phone breakpoints)
data/         (gitignored) downloaded bulk files and cached images
```

## Data sources

| Source | Provides | How it is used |
| --- | --- | --- |
| [Scryfall bulk data](https://scryfall.com/docs/api/bulk-data) | Oracle Cards (one per card), Default Cards (every printing), Oracle Tags (Tagger tags with hierarchy) | Downloaded on sync as gzipped JSON Lines and upserted into Postgres. Supplies text, types, mana value, color identity, legalities, the `game_changer` flag, rarity, images and daily retail prices. |
| [MTGJSON](https://mtgjson.com/downloads/all-files/) | Buylist (cash) and retail prices per provider | Phase 4: downloaded on sync for cash prices. Expect gaps for cheap cards. |
| [Commander Spellbook](https://commanderspellbook.com/) | Combos present and one card away; bracket estimate | Phase 5: called during deck analysis, results cached per deck. |

Rules for these sources:

- Send a User-Agent naming the app and its repository (never a personal email) and an Accept header. Stay under Scryfall's [rate limits](https://scryfall.com/docs/api/rate-limits); the bulk files make per-card API calls unnecessary.
- Scryfall prices are about a day old. Show the sync date next to prices.
- Scryfall's terms require adding value rather than republishing their data. A personal collection and deck analyzer does; the repository never contains Scryfall data.

## Sync

```mermaid
flowchart LR
    idx[Scryfall bulk-data index] -->|updated_at unchanged| skip[Already up to date]
    idx -->|changed or --force| dl[Download 3 files to data/scryfall]
    dl --> oc[Oracle Cards -> Card upsert]
    oc --> dc[Default Cards -> Printing upsert, paper only]
    dc --> link[Drop cards with no paper printing; set first release date and default printing]
    link --> tags[Oracle Tags -> replace OracleTag, parents, CardTag in one transaction]
```

- `cards/sync.py` runs the pipeline; the Settings button starts it on a background thread and the page polls `/cards/settings/sync/status/`. A process lock plus a `running` `SyncLog` row prevent two syncs at once; a sync stuck for two hours is marked failed.
- Each `SyncLog` stores the `updated_at` of the three files used, so an unchanged sync costs one API call.
- Tokens, emblems and art cards are skipped. Arena-only cards are removed after printings load, unless a deck uses one.
- `Card.arena_rarity` is the card's lowest rarity on MTG Arena (what a wildcard costs), read from every printing's `games`, digital ones included; empty means not on Arena.
- Double-faced, split and adventure cards keep per-face text in `card_faces`; top-level fields join the faces (`{2}{G} // ...`, text separated by `//`).
- Upserts use `bulk_create(update_conflicts=True)` in batches of 1,000. A full sync takes about a minute.

## Data model

| Model | Key fields | Notes |
| --- | --- | --- |
| `Card` | `oracle_id` (PK), name, type_line, oracle_text, mana_value, color_identity, legalities (JSON), is_game_changer, edhrec_rank, first_released_at, default_printing | One row per unique card. Trigram index on name; GIN on color identity and legalities. |
| `Printing` | `scryfall_id` (PK), card, set_code, collector_number, rarity, released_at, images, price_retail(_foil/_etched), price_buylist(_foil), prices_as_of | Paper printings only. Prices are per printing. |
| `OracleTag`, `CardTag` | slug, aliases, parents; card, tag, weight | A tag search includes all sub-tags (`ramp` includes `mana-rock`). Names are matched ignoring spaces and dashes, so `board-wipe` finds `sweeper` through its alias. |
| `SyncLog` | source, status, started_at, finished_at, rows_changed, message, source_versions | Drives the Settings page and the price-age footer. |
| `FormatProfile` | slug, deck_size, deck_size_exact, copy_limit, has_commander, uses_color_identity, sideboard_size, legality_key | Commander and Standard are seeded by a migration. |
| `OwnedCopy` | owner, printing, quantity, condition (NM/LP/MP/HP/DMG), finish (nonfoil/foil/etched), language, location | Unique per owner + printing + condition + finish + language + location. Location is the binder or box. |
| `Deck` | owner, name, format, target_bracket, upgrade_budget, per_card_cap, source_binder | `source_binder` links a deck to the ManaBox binder it is imported from. |
| `Precon`, `PreconCard` | name, set_code, kind, released_at, card_count, cover; card, printing, board, quantity, finish | Every precon deck ever sold, from MTGJSON. Reference data like cards, replaced on each load. |
| `DeckSlot` | deck, card, board (commander/main/sideboard), quantity, preferred_printing, is_proxy, house_rule, finish (nonfoil/foil/etched), tags | References the card, not a copy, so any owned printing can fill it. |
| `ImportBatch` | owner, filename, status, has_binders, rows (JSON), summary | A parsed, matched upload waiting for confirmation; the preview is recomputed from it. |
| `ImportAlias` | owner, name, set_code, collector_number, printing | A hand-picked match for a row the importer couldn't match, reused on the next import. |

### Ownership rules

- Available copies of a card = sum of `OwnedCopy.quantity` across all its printings (two Sol Rings from different sets count as 2).
- Used copies = sum of non-proxy `DeckSlot.quantity` across all decks.
- Used > available: warn and name the decks, e.g. "Sol Ring: own 2, used in 3 decks (A, B, C)".
- `is_proxy` (off by default) marks a slot deliberately shared with another deck; proxy slots never trigger the warning.
- Cards a deck needs that are not owned at all go on the buy list.
- Basic lands are treated as unlimited and never warn.

## Importing

The collection comes from a [ManaBox](https://manabox.app/guides/collection/import-export/) CSV export; ManaBox is only the scanner and this app owns the data.

| Importer | Input | Behavior |
| --- | --- | --- |
| ManaBox CSV | Whole-collection export or one binder | Match by Scryfall ID, else set code + collector number, else name. Bring in quantity, finish, condition, language and binder. |
| Text paste | MTGA-style lines (`1 Sol Ring`) | For decklists. Match by name; pick an owned printing when possible. |
| Phone upload | The CSV importer's page, opened from a phone on the home network | Same as the CSV importer. |

- **Preview before saving:** rows added, changed, removed and unmatched. Nothing is written until confirmed.
- **Re-import syncs, never duplicates.** A whole-collection export is the source of truth: cards missing from it are shown as removed and deleted only on confirmation. A single-binder export only touches that binder.
- **Binders can become decks.** In the preview the user ticks which binders are decks; the import creates or updates those decks.
- **Unmatched rows** go to a fix-up list where the user picks the right card.
- **Proxies and wish lists:** rows marked `Proxy` are never counted as owned (a binder imported as a deck gets a proxy slot for them); rows in a binder of type `list` are wish lists and are skipped.
- Scanning tip for old collections: set codes only appear on cards from Magic 2015 on, so older printings need a check that the scanner picked the right set.

A ManaBox collection export has these columns (2026):

```
Binder Name, Binder Type, Name, Set code, Set name, Collector number, Foil, Rarity,
Quantity, ManaBox ID, Scryfall ID, Purchase price, Misprint, Altered, Signed,
Condition, Language, Proxy, Purchase price currency, Added
```

Headers are matched by aliases (`Card name`, `Card number`, `Count`...), delimiters are sniffed (comma, semicolon, tab), text is read as UTF-8 or Windows-1252, and condition / finish / language values are normalized from several spellings, so CSVs from other tools work too. Pasted decklists accept `1 Sol Ring`, `1x Sol Ring`, `1 Sol Ring (CMR) 472 *F*`, `SB:` prefixes and `Commander` / `Deck` / `Sideboard` headings.

## Legality (phase 3, done)

Every deck is checked whenever it is shown, from its format profile and synced legality data (`collection/rules.py`). The deck page lists each problem; hovering one lights up its cards. The deck list marks each deck legal or not, and the edit screen shows the same check.

| Check | Commander | Standard |
| --- | --- | --- |
| Deck size | Exactly 100 including commander(s) | At least 60 |
| Copy limit | 1, except basic lands and cards whose text allows more | 4, except basic lands |
| Sideboard | None | Up to 15 |
| Legality | `legalities.commander` | `legalities.standard` |
| Color identity | Every card within the commanders' combined identity | Not checked |

Flags on a deck: **banned**, **outside color identity**, **over the copy limit**, and **Game Changer count** against the deck's target bracket. The defaults are 0 Game Changers in brackets 1–2, up to 3 in bracket 3 and no limit in 4–5; they are settings, so they can follow changes to the [bracket rules](https://magic.wizards.com/en/content/commander-format). A per-card **house-rule override** (a checkbox on the edit screen, shown only for cards that aren't legal) keeps a banned card for games by agreement while still showing it as not legal elsewhere.

Also checked: the commander can be one (a legendary creature, or its text says so), and two commanders must pair (partner, partner with each other, the same partner group, friends forever, choose a Background, a Doctor's companion). Cards whose text allows any number, or up to N copies, get that limit. The bracket estimate uses the Game Changer count and flags mass land denial and extra turns from oracle tags; two-card combos wait for phase 5. The **Ban list** page (from Cards or Decks) shows a format's banned cards and Commander's Game Changers, which you own, and which of your decks hold them.

## Pricing and selling (phase 4)

- Every card shows two prices: online (retail, Scryfall) and cash (buylist, MTGJSON), each adjusted for the copy's condition and finish. Condition discounts are percentages set in Settings.
- **Sell list:** owned cards not in any deck, above a minimum price, sorted by value, online and cash side by side so a poor cash offer is obvious. CSV export.
- **Hunt list:** for each scanned set, commons and uncommons above a price threshold, so bulk boxes can be searched for just those cards instead of being scanned.
- **Buy list:** cards decks need that are not owned, with prices.
- The **keep list** (spares the suggestion engine expects to use) arrives with phase 6 and then also excludes those cards from the sell list.

## Analysis and suggestions (phases 5–6)

All local and rule-based, from synced data; only Commander Spellbook needs the network.

**Deck jobs (done):** the deck page counts lands, ramp, card draw, removal, board wipes, protection and tutors from Scryfall's oracle tags, including every tag below them in the tag tree (`collection/roles.py`), against a usual range for 100-card decks (`COMMANDER_DECK_TARGETS` in settings), plus a count per card type. Each count lights up its cards.

**Deck tools (done):**

- **Deck page tabs:** Cards, Stats, Test and Info (`templates/decks/view.html`). Grouping and sort (`collection/deck_page.py`) are server-side and remembered in the session; the four card views are one set of markup styled four ways. Stats and Info items filter the Cards tab to their cards.
- **Tokens:** each sync stores the tokens and emblems cards make (Scryfall's related parts) as `Token` rows and `Card.tokens`; the Stats tab lists them with the cards that make them.
- **Mana base (Stats tab):** land count against Frank Karsten's Commander target (31.42 + 3.13 × average mana value − 0.28 × cheap draw and ramp), colored sources per color against Karsten's table for the deck's hardest card of that color, and lands that enter tapped or make none of the deck's colors (`collection/mana.py`).
- **Draw odds (Test tab):** the chance of seeing at least N lands, cards of a job, or one card by a turn, on the play or the draw, and the land count of the opening seven (hypergeometric, in the browser).
- **Grade:** S to F out of 100 for the basics: lands, colors, jobs, answers to artifacts, enchantments and planeswalkers, curve, tapped lands and bracket fit. A deck that breaks the rules gets F (`collection/grade.py`).
- **Find cards by job:** card search filters by job (the same tags), rarity, printed since, only owned, and not in a deck; each job on the deck page links to that search for the deck's colors. **New cards** shows cards printed since the collection's newest printing.
- **Better options:** owned cards that do every job a deck card does, cost no more, are the same kind of card, and are played far more (EDHREC rank); spare copies first (`collection/upgrades.py`).
- **Popular cards:** what other players run with the commander, from EDHREC, marked owned and in the deck (`collection/edhrec.py`).
- **Compare** two decks side by side, and **History**: the deck's cards are saved before each round of changes, with what changed and a way back (`collection/history.py`).
- **MTG Arena:** a deck is played on paper or on Arena (Historic Brawl, Standard Brawl, Historic, Timeless and Alchemy are Arena-only formats). The Arena collection is a count per card (`ArenaCard`), imported from an Arena collection CSV and kept apart from the paper binders. One Arena copy serves every deck, so Arena decks never warn about sharing; they show the wildcards left to craft by rarity and flag cards that aren't on Arena (`collection/arena.py`). Brackets and Game Changers apply to Commander only.
- **Value history:** `ValueSnapshot` rows (collection, or one paper deck) are taken after each sync and each import, one per day per owner and deck, at retail prices (`collection/values.py`).
- **Rulings:** the sync downloads Scryfall's rulings file too when it's listed (it's optional; a sync without it still works) and replaces every card's rulings.
- **Sets:** the sync also stores Scryfall's set list (`Set`: type, release date, icon). Sets pages count stored printings per set against the printings owned; set symbols are fetched once and kept on disk, served with a no-script policy.
- **Ask AI:** a question about a deck (or the whole collection) goes to Claude with the deck's list, its rule problems and jobs, and the owned cards that could go in; card names in the answer link to their pages. Two ways in, chosen per question when both are set up: the Claude Code command on this computer (`claude -p` with its tools turned off, run from an empty folder, API keys removed from its environment so it uses the Claude plan) or the Anthropic API through the official SDK (`ant auth login` or `ANTHROPIC_API_KEY`). Answers run on a background thread and are kept per deck (`collection/ai.py`). The deck list and question are sent to Anthropic; nothing else leaves the computer.
- **Wish lists:** cards wanted but not owned. ManaBox wish-list binders import into them, a deck can put what it's missing on its own list, and a bought card moves into a binder (`collection/wishlists.py`).
- **Players:** everyone with a login keeps their own collection and decks; the Players page and card pages share counts only. Staff accounts add players.

**Deck stats:** mana curve and average mana value; land count and color sources against color requirements; counts of ramp, card draw, targeted removal and board wipes from tags; combos present and one card away; estimated bracket from the Game Changer count plus Commander Spellbook's estimate.

**Suggestions:**

1. Detect the deck's themes from tags its cards share (tokens, sacrifice, mill...).
2. Find cards with those tags inside the commander's color identity that are Commander legal.
3. Filter by the deck's per-card cap and total upgrade budget.
4. Stay inside the deck's target bracket.
5. Rank by fit and label each suggestion: **in my collection** (free; shows if another deck uses it), **new since** (printed after the collection's newest card), or **buy for about $X**.
6. For each suggestion, propose a cut: the weakest card in the same role. "Fit" and "weakest" are defined when this phase is built, against real decks.

**Matchup balance:** compare two decks' brackets and stats so games stay even, and optionally build a deck for a second player from spare cards.

## Screens

| Screen | Purpose | Phone |
| --- | --- | --- |
| Cards (search and card page) | Find any card; "do I own this, how many, which decks?" | Designed for phone |
| Collection | Browse and filter owned cards; edit quantity and condition | Usable |
| Deck builder | Edit a deck, see stats, flags and suggestions | Read-only is fine |
| Deck view | Decklist grouped by type in three modes (list, a picture per copy, stacked pictures), mana curve and color charts that highlight their cards, a copyable text list, the owner's other decks alongside | Designed for phone |
| Import | Upload a CSV or paste a list; preview before saving | Designed for phone |
| Sell / keep / hunt / buy lists | Selling decisions and bulk-box pulls | Usable |
| Settings | Sync, last sync date, condition discounts, price thresholds, bracket limits | Usable |

### Look and feel

Server-rendered Django templates with one stylesheet (`static/css/app.css`, dark by default with a light theme) and one small script (`static/js/app.js`) that only adds to pages that already work without it: the theme switch, a card picture on hover, a card details pop-up (`/cards/<id>/panel/`, a fragment of the card page), the deck display modes, chart highlighting and find-in-deck. Card pictures, including the art crops on deck tiles, come through the local image cache.

Other screens:

- **Collection:** a ring shows the collection's value split by binder (the ManaBox location), with one tile per binder showing its most valuable card's art. It has a list view and a pictures view showing price and quantity.
- **Card page:** an art banner, then one row per printing, each with its picture, its normal and foil price, and how many you own, with a filter by set.
- **Explore (precons):** every preconstructed deck ever sold, from MTGJSON's deck files (`AllDeckFiles.tar.xz`, about 150 MB). A real card sync loads it at most once a week (`manage.py sync_precons --force` loads it now): the archive is downloaded to `data/` (gitignored), read as a stream, and deleted; only `Precon` (name, kind, set, date, cover printing) and `PreconCard` (card, printing, board, quantity, finish) rows are kept, linked to our cards. Decks with no card we know are skipped. A precon can be copied to your decks (Commander decks as Commander, Brawl precons as Historic Brawl, the rest as Casual) or added to your collection as a binder named after it; a copy made after that uses the binder.
- **Maybeboard and tags:** the maybeboard is a board (`maybe`) that counts for nothing: `DeckSlot.objects` leaves it out, so ownership, legality, prices, stats, exports and history never see it; only the deck page, the editor and the slot endpoints use `DeckSlot.all_objects`. Pasted lists' Maybeboard/Considering sections go there. Tags are free text per deck card (at most 12, 40 characters each), offered back as suggestions from every tag you've used; the deck groups and highlights by tag. Select mode on the unlocked deck page moves, tags, untags or removes several cards in one request.
- **Decks as places:** a deck made from a binder (`Deck.source_binder`) is where its cards are: the collection lists such places under Decks, by the deck's name, apart from the binders, and `collection/_where.html` labels a copy's place with a deck icon. The deck and its place share a name: renaming the deck renames the place (`binders.sync_deck_place`, unless another binder already has the name) and renaming the place renames the deck (`binders.rename_binder`). Migration 0019 lined up places whose deck had been renamed.
- **Versions:** `cards:versions` renders every printing of a card (newest 400) for the pop-up. Given `slot` (a deck card, unless `locked`) or `copy` (a collection row) owned by the viewer, each picture (`cards/_version_tiles.html`, shared with the copy edit page's Change version dialog, where a picture only fills the form) is a button posting to `decks:slot_version` (sets `preferred_printing` and finish) or `collection:copy_version` (goes through `binders.update_copy`, so it merges with a matching row). A finish the version doesn't come in falls back to one it does. Card pop-ups take `?printing=` to show a particular version; deck and collection cards open on their own.
- **Price history:** `cards.PricePoint` holds one row per printing per day (usd, foil, etched). `collection/prices.py` records it at the end of each sync for tracked printings only (owned, wished, or in a deck: the chosen version, else the card's usual one), so the table grows with what people care about, not with Scryfall's 100k printings. Movers compare each owned copy's finish price now against the last point at least N days old. Wish-list alerts (`WishItem.alert_below`) are checked after each sync and when set; a fired alert keeps its price and time until cleared.
- **Sharing:** `Deck.share_token` (a random UUID) is set while a deck is shared; `/s/<token>/` is the one page that needs no login (it shows the deck only: no binders, ownership or notes), and card pictures are served without login for it. Turning sharing off clears the token, so old links die. Shared decks of other players are listed on Explore → Players' decks and can be copied (all boards, finishes and tags).
- **Foils:** foil and etched copies get a simulated foil look on their pictures (CSS only: a holographic rainbow or a silver sheen, a band of light and fine glitter, drifting on its own and following the pointer). A deck card looks foil when it is marked foil in the editor, when the deck's binder holds a foil copy, or (no binder) when every copy you own is foil. The card pop-up has a Foil button to preview any printing that comes in foil.
- **Search results:** each card shows its cheapest price and how many you own.
- **Deck page:** a sample hand on the Test tab: draw 7, mulligan, or draw a card.
- **Organizing:** this app is where the collection is organized; ManaBox is the scanner. Make, rename (renaming onto another binder merges them) and delete binders; tick cards and move them to another binder or remove them; change counts with +/−; change a copy's version, foil, condition, language or binder; add a card to a binder by name with picture suggestions. Edits apply in place without reloading the page. A binder that a deck was made from is that deck's box: cards added to it or moved in join the deck, cards moved out or removed leave it (collection/binders.py).
- **Imports after the first:** ManaBox exports date every scan ("Added"). After an import, the next one defaults to *only cards scanned since*, which adds them (and adds new scans in a deck's binder to that deck) without moving, lowering or removing anything organized here. Treating the file as the whole collection is still a choice, with a warning.
- **Deck editing:** phone-first rows with +/−, board, proxy and remove, plus the same add-a-card box.
- **Binder to deck:** bulk scan a deck into its own ManaBox binder, import, then "Make a deck from this binder" on that binder's collection page (or tick the binder at import). The deck uses the scanned versions, shows foils, and gets its commander picked automatically when only one card can be it (otherwise you tap one). "Update from binder" re-matches the deck after you change the binder.
- **Phones:** the main tabs sit in a bar at the bottom of the screen.

## Phases

Each phase is usable on its own.

1. **Foundation** (done): project, data model, Scryfall sync, card search, card pages, image cache, login.
2. **Collection and decks** (done): importers, collection and deck screens, ownership warnings, proxy flag, `serve` for phone access.
3. **Legality** (done): format checks, Game Changer count, house-rule override, bracket settings, ban list.
4. **Pricing and selling:** MTGJSON cash prices, condition discounts, sell / hunt / buy lists, CSV export.
5. **Analysis:** deck stats, tag themes, Commander Spellbook combos and bracket estimate.
6. **Suggestions:** budget- and bracket-aware upgrades with proposed cuts; keep list.

Done means every deck owned is in the app, legal or flagged, and the sell list can be trusted.

**Later:** a second player's login; an in-app card scanner (phone photo, read the name, match the printing against Scryfall images); price alerts for buy-list cards; a game log to track balance between decks; scheduled `pg_dump` backups; competitive Standard suggestions from tournament data.

## Privacy

This repository is public. Nothing personal goes into it: no names, emails, home paths, collection contents or credentials. Secrets live only in `.env`; tests use made-up cards; commits use a no-reply address.
