# SaveOnGames
Started as a small project for a Python course.

Price comparison for video games across Portuguese stores. Scrapers fill a PostgreSQL
database on a schedule; an API reads from it. Users will also be able to sell used games.

**Testing it?** Follow [GUIA-DE-TESTE.md](GUIA-DE-TESTE.md) (in Portuguese, no technical knowledge
needed): Docker Desktop, the demo data file and a double-click on `teste/INICIAR.bat` (Windows) or
`teste/iniciar.command` (Mac).
To put a test copy online instead (testers only need a link and a password): [HOSTING.md](HOSTING.md).

```
scheduler → scrapers → pipeline (normalise / match / dedupe) → PostgreSQL ← API
```

## Try it with Docker

The easiest way to run it on any computer (Windows, macOS, Linux): only
[Docker Desktop](https://www.docker.com/products/docker-desktop/) is needed. It starts PostgreSQL
and the site in containers and creates the database by itself.

1. Get the code and go into its folder:
   ```
   git clone https://github.com/Barbaaz/SaveOnGames.git
   cd SaveOnGames
   ```
2. Copy `.env.example` to `.env` and set your own `DB_PASSWORD` in it (letters and numbers only)
   and a long random `SECRET_KEY` (the file says how to make one).
3. **Data:** nothing to do. The first start fills an empty database with **invented sample data**
   (made-up stores, games and 45 days of prices: `database/sample.py`). If you were given the private
   `demo.json.gz` file instead (real prices collected from the stores, not in the repository), put
   it in `database/demo/` before the first start and it's loaded instead.
4. Start:
   ```
   docker compose up --build
   ```
   The first start downloads PostgreSQL and Python (a few hundred MB) and takes a few minutes. When the log says
   `Serving on http://0.0.0.0:5000`, open **http://localhost:5000**.

Stop with `Ctrl+C` (or `docker compose down`); the data is kept for the next start
(`docker compose down -v` deletes it).

The **test launchers** in `teste/` do the same for people who don't use a terminal: they write
`.env` with random passwords, start Docker in the background with `DEMO_MODE=1` (on the demo file
if it's in `database/demo/`, else on the sample data) and open the site on port 8010 (`WEB_PORT`;
macOS keeps 5000 for AirPlay). `DEMO_MODE=1` shows a "test version" banner with the date the prices
were collected, never flags stores as out of date, and the first time adds the demo marketplace
users (`demo_eva` as a moderator), on either kind of data. `PARAR` stops it, `REPOR` deletes what
testers did and starts again (also how to switch to a demo file received later).

**The sample data** covers every part of the site: discounts that are real and prices a store only
crosses out, historical lows, price charts, pre-orders and recent releases, consoles, used copies,
and the demo marketplace on top (`docker compose run --rm web python -m database.demo_market`). Each
start moves it forward to that day, so it doesn't age. To start it again from scratch:
`docker compose run --rm web python -m database.sample --replace` (after `database.demo_market --remove`:
it refuses a database where users' listings, collections or reviews point to the games).

**Don't scrape the real stores from a test copy.** The scrapers run only from the project's own
daily runs, and only for stores that allow it ([ADR 0017](docs/adr/0017-named-bot-and-store-permission.md)).

Run the tests with `docker compose run --rm web python -m pytest -q`.

**On a server** (the real site, with HTTPS, the daily runs and nightly backups):
[DEPLOY.md](DEPLOY.md), using `docker-compose.production.yml`.

## Setup on Windows without Docker

Needs [PostgreSQL](https://www.postgresql.org/download/) 15 or newer (built with ICU, as the
standard installers are; developed on 18). Make a login for the project that may create
databases, once, as the `postgres` superuser:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -c "CREATE ROLE project10794 LOGIN CREATEDB PASSWORD 'choose-one'"
```

and put its password in your pgpass file, `%APPDATA%\postgresql\pgpass.conf` (`~/.pgpass` on
macOS / Linux), so it never has to be in the code:

```
localhost:5432:*:project10794:choose-one
```

The connection is in `app/config.py` (`postgresql://project10794@localhost:5432/project10794`), or
the `DB_CONNECTION_STRING` environment variable.

```powershell
pip install -r requirements.txt
python -m database.setup                                        # creates / updates the database
python -m database.setup --demo database\demo\demo.json.gz      # ... and loads demo data, if you have it
python -m database.sample                                       # or the invented sample data (an empty database)
```

**Coming from SQL Server** (the project's database until October 2026): `pip install pyodbc`, then
`python -m database.from_sqlserver` copies every table of the old `localhost\SQLEXPRESS` /
`Project10794` database into the new one, ids included, and compares the two row by row
(`--source` for another SQL Server, `--replace` to copy again).

**Demo marketplace**: `python -m database.demo_market` adds 5 made-up users (`demo_ana`, `demo_bruno`…,
password `demo12345`) with 15 listings (generated photos marked DEMO) and conversations at every
purchase step; `python -m database.demo_market --remove` takes them all out again.

Sharing the collected data: `python -m database.demo export database\demo\demo.json.gz`
(`--without-texts` leaves out the stores' descriptions and IGDB summaries). Never commit it.

## API

```powershell
python app.py      # development server: http://127.0.0.1:5000 (web page) and /api/...
```

Read-only JSON, served from the database (nothing is scraped on request):

| Endpoint | What it returns |
|----------|-----------------|
| `GET /api/games?q=&platform=&page=&per_page=` | Games matching every word of `q`, with `best_price` (in stock), number of `stores` / `editions`, `has_discount` |
| `GET /api/games/<id>` | The game with its `editions`, each with its store `offers` (in stock first, cheapest first) |
| `GET /api/games/<id>/prices?days=90` | Price history per offer |
| `GET /api/games/<id>/editions` | Every edition of the game, Standard first, also those no store sells now (the collection's edition choice) |
| `GET /api/discounts?platform=&min_percent=&page=` | Offers that are really on sale, biggest discount first |
| `GET /api/discounts/featured?limit=12&min_percent=10&platform=` | Front page: biggest real discounts, one per game edition (new, in stock) |
| `GET /api/deals?limit=12&min_percent=15&platform=` | Editions clearly cheaper at one store than at the next cheapest (15–60% gap, a comparison, not a discount), one per game, the most money saved (`savings`) first; shown while there are no real discounts |
| `GET /api/preorders?platform=` | Games on pre-order, one group per edition, soonest release first |
| `GET /api/releases?platform=` | Games coming out from today on, by release date (`date_is_estimate` for "31/12" dates) |
| `GET /api/releases/recent?platform=` | Games out in the last 45 days that a store sells new, newest first (the home page) |
| `GET /api/games/catalog?platform=&sort=name\|price_asc\|price_desc&page=&per_page=48&editions=special&q=&store=&genre=&tags=&pegi=` | The whole catalogue (and the search): every edition with an offer in stock, paged. Unless exactly one `platform` is chosen, one card per game and edition across the platforms: the cheapest platform's group, the others in `alternatives`; `editions=special` = only editions above Standard; `q` = words in the title; `store` = only what that store has in stock; `genre` = only games in that category; `tags=coop,horror` = only games with all those tags; `pegi=12` = PEGI up to 12; `kind=hardware` (or `console`) = consoles instead of games |
| `GET /api/genres` | Categories with games in stock (`{genre, count}`), from the IGDB genres; close genres share one (TBS / RTS / Tactical → `strategy`) |
| `GET /api/tags` | Tags for the filter: game modes and themes from IGDB (with counts), price tags `on_sale`, `historical_low` (dropped to the lowest price ever), `used` |
| `GET /api/games/editions?ids=12,34` | The wishlist tab (up to 200): these editions with all offers, historical low and `restocked_at` (back in stock in the last 14 days) |
| `GET /api/stores` | Active stores with `last_updated`, `last_status` / `last_error` of the latest run and `is_stale` (no update in 36 h) |
| `GET /api/platforms` | Platforms with games on sale (`PS5`, `Switch2`, `XboxSeries`, `XboxOne`, `PC`...) for the `platform` filter. The `/browse` lists (catalogue, used, featured discounts, deals, pre-orders, releases) take several, comma-separated: `platform=PS5,Switch` |
| `POST /api/auth/register` `{username, email, password, display_name?, lang?}` | Create an account and log in (the session cookie); `lang` (pt / en) is kept for e-mails |
| `POST /api/auth/login` `{login, password, lang?}` | Log in with username or email; locked for 15 min after 5 wrong passwords |
| `POST /api/auth/forgot` `{email, lang}` | E-mail a link to choose a new password (valid 1 hour, works once); the same answer whether or not the email has an account. Sent by SMTP once `SMTP_HOST` is set (`.env.example`), else only logged |
| `POST /api/auth/reset` `{token, password}` | The new password from that link; logs in |
| `POST /api/auth/password` `{current, password}` | A new password; other sessions are logged out |
| `GET /api/auth/export` | The user's own data as a JSON file to save (GDPR): account, listings, conversations and messages, ratings given / received, reviews, collection, reports made, moderation actions |
| `POST /api/auth/delete` `{password}` | Delete the account: anonymised (e-mail, password, names, collection, listing photos gone; ratings, reviews and messages kept as "deleted user"); not while a purchase is under way, not for an admin; logs out |
| `POST /api/auth/logout` · `GET /api/auth/me` | Log out · the logged-in user (or `null`) |
| `GET /api/listings?game_id=` · `GET /api/listings/<id>` | Pre-owned copies people sell (active / reserved), with photos; never the seller's email |
| `GET /api/listings?platform=&sort=newest\|price_asc\|price_desc&page=` | The "Used" tab: one group per game edition with its sellers' active listings, paged |
| `GET /api/listings/mine` | The logged-in seller's listings |
| `GET /api/listings/in-demand` | The games most users wish for (2 or more; counts only) → `[{game_id, name, platform, wishers, used}]`, for /sell. A game's `wanted_by` (`GET /api/games/<id>`) is the same count |
| `POST /api/listings` (multipart: `game_id, edition_id, price, condition, description` + 3–10 `photos`) | Put a game up for sale; photos are re-saved without EXIF (no GPS location), 1600 px + thumbnail |
| `PATCH /api/listings/<id>` `{price?, condition?, description?, status?}` | The seller changes it (status: active / reserved / sold / removed) |
| `POST /api/listings/<id>/photos` · `DELETE /api/listings/<id>/photos/<photo_id>` | Add / remove photos (always 3–10) |
| `POST /api/listings/<id>/conversation` `{message?, buy?}` | Message / Buy: open (or reopen) the conversation with the seller → `{id}` |
| `GET /api/conversations` · `GET /api/conversations/unread` | The user's conversations (unread count, last message) · the total unread |
| `GET /api/conversations/<id>?after=` · `POST …/messages` `{body}` | One conversation (only messages after `after`, for refreshing) · send a message |
| `POST /api/conversations/<id>/steps` `{action}` | Purchase step: `request`, `accept` (reserves), `decline`, `sent`, `received` (sold), `problem`, `cancel`; 7 days after `sent` it completes by itself |
| `GET /api/igdb/games?q=` · `POST /api/igdb/games` `{igdb_id, platform}` | The sell form, for games the catalogue doesn't have (older platforms): IGDB games on our platforms · the game on that platform, created from IGDB if needed (20 per user per day) → `{game_id, edition_id}` |
| `PUT /api/mod/games/<id>/title` `{title}` | Moderators: correct a store's typo in a game's title, kept by the processing and the rematch (`""` = the stores' title again) |
| `PUT /api/mod/games/<id>/title-en` `{title_en}` | Moderators: a game's English name, shown when the page is in English (`""` = the store's title) |
| `POST /api/collection/import` `{ids}` | Favourites an old browser kept (before accounts; favourites are now the wishlist), put on the wishlist (merged editions followed) → `{added}` |
| `GET /api/ratings/pending` | Completed purchases the user still has to rate (`overdue` after 14 days: buying and selling blocked until rated) |
| `POST /api/conversations/<id>/rating` `{stars, comment?}` | Rate the other side of a completed purchase (changeable for 14 days) |
| `POST /api/ratings/<id>/reply` `{reply}` | The rated user answers a rating |
| `GET /api/users/<username>` | Public profile: display name, location, average rating, ratings received, listings, game reviews (never the email) |
| `PATCH /api/auth/profile` `{display_name?, location?}` | Edit the profile ("Editar perfil" on /account; empty name = the username) |
| `POST /api/auth/avatar` (multipart `avatar`) · `DELETE /api/auth/avatar` | The profile picture: JPEG / PNG / WebP, made a 256 px square without metadata, served at `/media/avatars/…`; the old file is deleted; moderators can remove one (`remove_avatar`) |
| `GET /api/users/<username>/follows` · `POST`/`DELETE /api/users/<username>/follow` · `GET /api/following` | Following (one way, quiet): a profile's follower / following counts and whether the visitor follows them · follow / unfollow · who the user follows (only they see it) |
| `GET /api/users/<username>/compare` | The user's owned games beside another user's (theirs public; wishlists never): `{me, them: {username, summary}, both, only_me, only_them}`, one game across platforms and copies, with hours, achievements / trophies, platinum. Page: `/compare/<username>` |
| `GET /api/collection` · `GET /api/collection/editions` | The user's collection and wishlist with current prices and statistics (per platform / status, hours, worth new / used) · which editions they have (for the game page's Tenho / Quero) |
| `POST /api/collection` `{edition_id \| game_id + new_edition, kind: owned\|wishlist, format?, status?, hours?, notes?}` · `PATCH` / `DELETE /api/collection/<id>` | Add (owning one takes it off the wishlist; `new_edition`: an edition the user names, made if we don't have it) · edit (`kind: owned` = bought it; `edition_id` / `new_edition` = another edition of the game) / remove |
| `PUT /api/collection/settings` `{public?, wish_alerts?, lang?}` · `GET /api/users/<username>/collection` | Show the collection on the profile (private by default; notes never shown; hours and achievements in the showcase and in comparisons); wishlist alerts by e-mail on / off · a public collection (its page: `/user/<username>/collection`) |
| `GET /api/push/key` · `POST /api/push/subscribe` `{endpoint, keys}` · `POST /api/push/unsubscribe` `{endpoint}` · `POST /api/push/test` | Push notifications on this device (Settings > Notificações): the site's VAPID key, keep / forget the browser's subscription, a test notification. The morning run sends the wishlist's news to them too (`app/services/push_service.py`, `static/sw.js`) |
| `POST /api/contact` `{name, email, topic, body}` · `GET /api/mod/contact[?handled=1]` · `POST /api/mod/contact/<id>` `{handled}` | The Contactos page (`/contact`, linked in every page's footer): a message to the site's team (at most 5 an hour per address, a hidden field against bots), e-mailed to `ALERT_EMAIL` once e-mail works · moderators read it and mark it handled in /admin > Mensagens |
| `PUT /api/collection/showcase` `{sections, favourites}` | The profile's showcase: which sections (`favourites`, `most_played`, `most_valuable`, `achievements`) it shows, in order, and the top 10 (owned item ids, in order). Shown with the public collection (`GET /api/users/<username>/collection` → `showcase`) |
| `POST /api/collection/alerts-off` `{token}` | The link in a wishlist alert switches the alerts off (no log-in needed) |
| `GET /api/games/<id>/reviews?page=` | Players' reviews of a game on that platform: average, count and how many gave each score 1–10, the user's own review, 20 shown reviews per page (newest first; hidden ones and blocked users' left out; `owner` = has the game in their collection). Catalogue / deals / wishlist cards carry `review_score` and `review_count` |
| `PUT /api/games/<id>/reviews/mine` `{score: 1–10, title?, body?}` · `DELETE` | Write or change one's review (one per user and game) · delete it (not once a moderator hid it) |
| `PUT /api/games/<id>/reviews/mine/score` `{score: 1–10 or ""}` | Only the review's score (the collection page's rating); its text is kept |
| `POST /api/reports` `{kind: listing\|user\|rating\|review, target_id, reason, details?}` | Report something to the moderators (not your own; once while open; 20 a day) |
| `GET /api/mod/reports` · `GET /api/mod/problems` · `GET /api/mod/log` | Moderators: open reports grouped by what was reported · purchases with a problem · past actions |
| `POST /api/mod/actions` `{action, target_id, note?}` | Moderators: `hide_listing` / `restore_listing`, `hide_rating` / `restore_rating`, `hide_review` / `restore_review`, `block_user` / `unblock_user`, `dismiss` (target = the report) |
| `GET /api/mod/conversations/<id>` | Moderators: a purchase's messages, read-only |
| `GET` / `POST /api/mod/staff` `{username, role: moderator\|user}` | Admins: the moderators and admins · name or remove a moderator |
| `GET /api/mod/matches?q=` · `POST /api/mod/matches` `{product_ids, edition_id \| game_id + new_edition}` | Moderators: a game's editions with their store products · move products to an edition and pin them there (the daily update and `pipeline.rematch` leave pinned products alone; an edition left empty is merged) |
| `GET /api/mod/pins` · `DELETE /api/mod/pins/<product_id>` | Moderators: pinned products · unpin (the next rematch goes by the name) |

**Moderation.** Users have a role: `user`, `moderator` or `admin`. Moderators and admins get a 🛡️
button in the header that opens `/admin` (reports, problem purchases, the log; admins also the
staff list). Admins are only made from the command line:

    python -m database.users role <username> admin     # or moderator / user
    python -m database.users list                      # who has which role

Requests that change something (POST / PUT / DELETE) must send the header `X-Requested-With: fetch`
(the pages' `api()` helper in `static/common.js` does): another site can't add it, so it can't act
as a logged-in visitor.

An offer has `price`, `in_stock`, `condition` (`new`/`used`), `url`, and — only when the
discount is real — `was_price` and `discount_percent`. Errors are `{"error": "..."}`
with status 400 or 404. `per_page` is at most 100.

## Home page and tabs

The landing page, `/` (`templates/home.html`, `static/pages/home.js`): the most anticipated games in a slider
(`static/slider.js`, shared with Lançamentos), then a sideways row each of the latest releases
(`/api/releases/recent`), the biggest discounts (store gaps until real discounts exist) and the historical lows;
one platform filter for all of them, remembered in the browser. Each "Ver tudo" opens the list's tab.

The tabs and the search are at `/browse` (old `/?tab=…` and `/?q=…` links redirect there with their
query). Tabs, the visitor's choice remembered in the browser (or opened with `/browse?tab=…`):
`discounts` (featured real discounts, or best prices between stores until there are some),
`preorders`, `releases` (calendar by month / day), `catalog` (everything in stock, by platform,
sortable, 48 at a time), `special` (only editions above Standard), `hardware` (consoles) and `market` (used
copies users sell). The wishlist is its own page, `/wishlist` (old `?tab=wishlist` / `?tab=favorites` links
go there). Search uses the
catalogue too: 48 editions per page, sort by name / price, and a store filter (also on the
catalogue tabs); the address keeps them (`/browse?q=zelda&page=2&store=cstech`). The game page's back
button returns to the search or tab the game was opened from. Wished editions that came back in
stock show as a banner. Each card's ☆ opens a menu: ⭐ Quero (wishlist; ★ on the card) and
📚 Tenho (collection; a small 📚 on the card). Favourites were folded into the wishlist
(migration 0007).

## The app on a phone

The site can be installed on a phone's home screen (and on a computer, from Chrome / Edge):
`static/manifest.webmanifest` (name, icons in `static/icons/`, colours) and a service worker,
`static/sw.js`, served as `/sw.js`. Android / desktop show a "📲 Instalar app" button in the header
when the browser offers it; on an iPhone it's Safari's Share → Add to Home Screen. Installing
needs HTTPS, except on `localhost`.

Without a connection (or one too slow to answer in 6 s), pages visited before open from what was
saved on the last visit; a page never visited shows `static/offline.html`. Only public reads are
saved (catalogue, game pages and price history, discounts, pre-orders, releases, lists, used
copies): whenever a page shows saved prices, a notice says so, with when they were saved.
Anything personal (account, messages, collection, moderation, reviews) or that changes something
always goes to the network. After changing what `sw.js` saves, raise its `VERSION`.

## Games and editions

Products are grouped as **game → edition → store offers**: "Silent Hill: Townfall" (PS5)
has a Standard and a Day One Edition, each with its own prices per store. The rules that
split a store's name into game + edition are in `core/editions.py`; `pipeline/matcher.py`
links each product, also when stores write a name differently:

- a shortened name goes to the one fuller known game it fits ("Doom Dark Ages" → "Doom: The
  Dark Ages"; `core/close_match.py`: same numbers, same first and last word, only linking words
  missing, exactly one candidate — so "F1 23" never joins "F1 Manager 23");
- a title cut in the wrong place is mended ("Star Wars" + "Galactic Racer Deluxe" → "Star Wars:
  Galactic Racer" + "Deluxe"), but edition words never move into a title;
- edition keys ignore word order, filler and synonyms ("Day 1 Steelbook" = "Steelbook Day One",
  "Game of the Year" = "GOTY"), and an edition differing by a typo from one the game already has
  is that edition ("Delixe" → "Deluxe").

Products sold as a code in a box ("Código na caixa", "Code in box", "Código de descarga")
are not tracked.

After changing the matching rules, re-link what is already stored (no scraping). Check the list of
merges first:

```powershell
python -m pipeline.rematch --dry-run
python -m pipeline.rematch
```

Games and editions merged into another are recorded in `merged_ids`: old `/game/<id>` links
redirect, and listings, collection items and reviews move to the game / edition that replaced theirs.

## Discounts

The stores' crossed-out prices are not trusted (many show one permanently). The
`current_offers` view decides `is_discount` from our own price history, like the EU
Omnibus rule: the current price must be lower than the lowest price recorded in the
30 days before it dropped. A product needs 30 days of history before it can show a
discount, so keep the scheduler running.

The connection string defaults to `project10794` on `localhost:5432`; set the
`DB_CONNECTION_STRING` environment variable to use another server.

## Filling the database

For maintainers, on the project's own daily runs: the stores are read only with their permission
([ADR 0017](docs/adr/0017-named-bot-and-store-permission.md)). To try the site, use the sample data
instead (`python -m database.sample`).

```powershell
python -m scheduler.run_all_scrapers            # every active store
python -m scheduler.run_single_store cstech     # one store
```

Each run is logged in the `scrape_runs` table and in `logs\scraper-<date>.log` (one file per day, kept 30 days).

### Daily update

The PC isn't on at fixed hours, so one Windows task, `Project10794-Scrapers`, starts 10 minutes
after logon and again every 2 hours while logged on, and runs whatever is due
(`python -m scheduler.run_all_scrapers --due`):

- the **full run** (`python -m scheduler.run_all_scrapers`) if none started in the last 20 hours:
  every store (including product pages for descriptions / release dates), then the IGDB lookups
  (new games, videos, tags, time to beat)
- otherwise the **light run** (`--light`): Press Start, Mega Mania and Gaming Replay again, listing
  pages only (~250 requests). CSTech and Rádio Popular stay once a day

So the stores get no more requests than with fixed 06:00 / 18:00 runs. A store isn't run again within
8 hours of a successful run (`MIN_HOURS_BETWEEN_RUNS`), nor within 24 hours of answering 403 / 429
(`BLOCKED_PAUSE_HOURS`); either is skipped without a request. One copy of the task runs at a time.

```powershell
powershell -ExecutionPolicy Bypass -File scheduler\register_daily_task.ps1                # every 2 h
powershell -ExecutionPolicy Bypass -File scheduler\register_daily_task.ps1 -EveryHours 3
Start-ScheduledTask -TaskName Project10794-Scrapers                                       # check now
Unregister-ScheduledTask -TaskName Project10794-Scrapers -Confirm:$false                  # remove
```

The task runs while you are logged on; if the computer was off at the scheduled time,
it runs as soon as it is on again.

When a store fails or looks half-broken, the daily run shows a **Windows notification**, and
the front page footer shows ⚠ next to that store (also when a store hasn't updated for 36 h). A full run takes about 8 minutes. A new price row is
only stored when a price or stock status changes.

After the morning run, **wishlist alerts** (`app/services/wish_alert_service.py`): each user with
alerts on gets at most one e-mail listing the wishes that came back in stock or dropped in price
(by at least 1 € and 5%; a new historical low says so) since the last check. Each wish remembers the
price at that check, so nothing is sent twice. Switched off on /collection or with the link in the
message; logged instead of sent until `SMTP_HOST` is set.

## Database code

- **Marketplace** (users, listings, photos, conversations, messages, ratings, collection, reviews):
  SQLAlchemy models in `app/models.py`, used by `app/services/{auth,listing,chat,rating,collection,review}_service.py`
  through `db.session()` — no SQL text there. Their tables are made and changed by **Alembic**
  migrations (`migrations/versions/`).
- **Pipeline** (`pipeline/process_scraped_data.py`, `matcher.py`, `rematch.py`): writes games,
  editions, store products, price snapshots and merges through the same models and `db.session()`.
  Their tables are made by `database/schema.sql` (not Alembic), which the models follow.
- **Price analysis** (the `current_offers` discount view, the catalogue / discount / history
  queries in `app/services/`): SQL in `database/*.sql` and `db.fetch_all`, being reports (latest
  price per product, 30-day windows) that read better as SQL. Parameters are written `?`
  (`db.fetch_all("... WHERE id = ?", game_id)`); `db.py` passes them to psycopg.
- **Times** are UTC without a time zone (`timestamp`), set by the database's `utcnow()`
  (`database/schema.sql`); the API sends them with a `Z`.
- **Names** that are sorted (game titles, edition, store and platform names) use the `pt_ci`
  collation: Portuguese order, case ignored, as SQL Server sorted them. Usernames are unique
  without case (an index on `lower(username)`; look users up with `User.named(name)`).

`python -m database.setup` runs both. To change a marketplace table:

```powershell
# 1. change the model in app/models.py, then:
alembic revision --autogenerate -m "listings: add a shipping cost"   # writes migrations/versions/…
# 2. read the generated file (autogenerate isn't perfect), then:
alembic upgrade head
alembic check            # "No new upgrade operations detected" = models and database agree
```

## Tests

```powershell
python -m pytest
```

- Parsers run against minimal pages made by hand in each store's format, in `tests/fixtures`: only
  what the parser reads, nothing copied from the stores. When a store changes its HTML, change the
  fixture to match and see which tests break.
- Edition splitting, platform detection, price parsing, the "código na caixa" exclusion and the
  half-broken-scraper safeguard are plain unit tests.
- The discount rule, the services and the pipeline run against a throwaway PostgreSQL database
  created and dropped by the tests (skipped when PostgreSQL isn't available).

## Game information

- **Store descriptions** (Portuguese; what each special edition includes): read from each
  product page once, at most 100 pages per store per daily run, special editions first.
  CSTech's come with its catalogue. Speed up the first fill with
  `python -m pipeline.fill_descriptions <store> --limit 100`.
- **Store photos**: the product's photos besides the cover (on special editions, what's in the
  box), read with the description: Press Start's gallery, pictures inside Mega Mania's
  description, CSTech's catalogue images. Shown under each special edition's "What's included".
- **IGDB** (summary, genres, publisher, developer, PEGI, rating, cover, screenshots, YouTube
  trailers): looked up once per game, new games after each daily run. Needs a Twitch developer
  app in the environment variables `IGDB_CLIENT_ID` / `IGDB_CLIENT_SECRET` (never in the code).
  First fill: `python -m pipeline.igdb --limit 6000`; trailers for games matched before they were
  kept: `python -m pipeline.igdb --videos`. The game page shows thumbnails and loads the
  YouTube player (youtube-nocookie) only when a video is clicked.
- **Release dates from IGDB**: each daily run asks IGDB for the release date, on their own platform, of the
  games the stores have on pre-order or dated (`python -m pipeline.igdb --release-dates`). Used only where no
  store gives a real date: IGDB's day over a store's "31/12", never over a store's real date, and only a date
  still to come.

## Not getting blocked by the stores

All scraper requests go through `scrapers/base/http_client.py`:

- every request says who is asking: `SaveOnGamesBot/1.0`, with a link to [docs/bot.md](docs/bot.md),
  the page for the stores (what it reads, how often, how to stop it)
- one request at a time, at least 3 s (+ 0–2 s random) between requests to the same store;
  a larger `Crawl-delay` in the store's robots.txt wins
- URLs disallowed by robots.txt are never fetched
- a 403 / 429 answer stops that store's run immediately (no retrying into a block)
- at most 600 requests per store per run; at most 50 product pages for release dates per run
- a store isn't scraped again within 8 hours of a successful run (`MIN_HOURS_BETWEEN_RUNS` in
  `scheduler/jobs.py`): `python -m scheduler.run_single_store <store> --force` overrides it

A daily run makes about 150 requests to Press Start, 60 to Mega Mania, 16 to CSTech, ~110 to
Gaming Replay, ~72 to Rádio Popular and ~155 to Techinn. Shopify stores (CSTech) answer 429 after many requests in a
short time: avoid extra manual runs.

## Safeguard against a half-broken scraper

If a store returns less than 70% of its last successful run's products (e.g. the site changed
and prices are no longer found), prices are still saved but missing products are **not**
deactivated, and the run is marked `warning` in `scrape_runs`. If the store really shrank:

```powershell
python -m scheduler.run_single_store <store> --accept-drop
```

## Stores

| Store       | Source                                   |
|-------------|------------------------------------------|
| Press Start | HTML, game category pages                |
| Mega Mania  | HTML, game category pages                |
| CSTech      | Shopify JSON feed (`/products.json`)     |
| Gaming Replay | HTML (PrestaShop), per platform the "Jogos" and "Seminovos" (pre-owned) category pages, 12 games per page (~110 requests a run); "(COIB)" = code in box, excluded; "(Edição Americana / Asiática / Japonesa)" = import editions |
| Rádio Popular | JSON from its "load more" request (POST `/ajax`, 12 games per page); match-only (see below) |
| Techinn | HTML: the 4 game category pages (only the ~96 most popular each; the rest load from Techinn's search service, not used) + the product sitemap and up to 150 product pages a run (schema.org price / stock), the longest unseen first, so each is re-read every ~4 days; only products gone from the sitemap are deactivated. Names cleaned (brand, box language, "IMP"); "CIAB" = code in a box, excluded; older platforms (PS2, PS3, Xbox 360, Wii U…) kept |

Rádio Popular shortens names ("TALES OF ETERNIA REMAS", "LUIGI MANS 3"): its products are also
matched to a known game they're a short form of (`core/close_match.py`: same numbers, same first
and last word, only linking words may be missing, exactly one candidate). Its names are too cut
down to start games from (a first run made 340 games like "INSP GADGET MAD TIME P"), so it's a
match-only store (`MATCH_ONLY_STORES` in `pipeline/matcher.py`): a product links only to a game and
edition that already exist, otherwise it stays unlinked and isn't shown.

Checked and not added (2026-10-02 / 03): Fnac, Worten and shop4nerds block plain requests (captcha /
Cloudflare challenge), Darty answered 429 to every run's first request (dropped), Amazon's
Conditions of Use forbid scraping, El Corte Inglés only has prices on
product pages (one request per game). The big chains (Worten, Fnac,
El Corte Inglés) are added only with their written permission, preferably as a product feed
([ADR 0017](docs/adr/0017-named-bot-and-store-permission.md)).

### Adding a store

1. Create `scrapers/<store>/scraper.py` with a class extending `BaseScraper`
   (HTML stores: set `catalog_urls`, `listing_parser` — the `parse_products` of the store's
   `parser.py` — and, if its product pages are useful, `product_page_parser`; implement
   `build_page_url`) or `scrapers.base.shopify.ShopifyScraper` (Shopify stores: `store_slug`,
   `base_url`; stores selling more than games also set `collections` / `game_type_prefix`, see
   `scrapers/base/shopify.py`).
2. Register it in `SCRAPERS` in `scheduler/jobs.py`.
3. Add a row to `database/seed_stores.sql` with the same slug and re-run it.

## Not affiliated

SaveOnGames is not affiliated with the stores it compares, nor with Sony, Microsoft, Nintendo or
Valve. Their names and trademarks belong to their owners. Prices come from the stores' sites and
may be out of date: the store's page is what counts.

## Licence

All rights reserved, for now: the code is here to be read, not to be copied or reused without
asking ([LICENSE](LICENSE)). Parts made by others keep their own licences:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). To report a vulnerability: [SECURITY.md](SECURITY.md).
