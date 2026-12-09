"""
Sample data: invented stores, games, consoles and prices, so a test copy shows every part of the
site without the private demo file (database/demo.py) and without reading the real stores
(user, 2026-12-09). Everything here is made up: no real store, brand or game.

    python -m database.sample              # an empty database (refuses one that has games)
    python -m database.sample --if-empty   # the container's start: loads an empty database, moves a
                                           # sample one to today, leaves any other alone
    python -m database.sample --replace    # deletes the catalogue and loads it again

Always the same data (a fixed seed). Every date counts from today, so pre-orders stay ahead and
discounts stay recent; a sample database kept between starts is moved forward so it never ages.
--replace never runs over users' listings, collections or reviews.
"""
import argparse
import logging
import random
import re
import sys
from datetime import date, timedelta
from urllib.parse import quote

from core.editions import key_of_edition_name, parse_title
from core.hardware import hardware_key
from db import connection

log = logging.getLogger(__name__)

SEED = 10794
HISTORY_DAYS = 45

# Made-up stores on the reserved .example domain
STORES = [("sample_alfa", "Loja Alfa"), ("sample_beta", "Loja Beta"), ("sample_gama", "Loja Gama"),
          ("sample_delta", "Loja Delta"), ("sample_epsilon", "Loja Épsilon")]

PLATFORMS = ("PS5", "PS4", "Switch2", "Switch", "XboxSeries", "PC")

# Invented titles: none is a real game
TITLES = [
    "Galáxia Perdida", "Rota Neon", "Rota Neon 2", "Cavaleiros de Basalto", "Ilha dos Ventos",
    "Fábrica de Robôs", "Corrida Solar", "Mistério em Alfama", "Torre Infinita", "Dragões de Papel",
    "Planeta Quintal", "Eco das Marés", "Sombras do Norte", "Pequenos Heróis", "Cidade Submersa",
    "Arena Prisma", "Guardiões do Farol", "Ritmo Total", "Xadrez Galáctico", "Fortaleza de Gelo",
    "Caçadores de Bolotas", "Noite Eterna", "Mina Profunda", "Voo Livre", "Reino de Cartão",
    "Operação Coruja", "Labirinto Vivo", "Estrelas Cadentes", "Pirata Vegetal", "Tempestade Elétrica",
    "Monstros do Sótão", "Vale das Lendas", "Quinta Feliz", "Circuito Lunar", "Pistoleiros do Oeste Azul",
    "Tribo dos Cogumelos", "Aldeia Flutuante", "Código Fantasma", "Era dos Titãs de Lata", "Farol das Bruxas",
]
SPECIAL_EDITIONS = ("Deluxe Edition", "Collector's Edition")

# Invented consoles, each on a real platform (the platform filter needs one)
CONSOLES = [("Consola Granito", "PS5"), ("Consola Granito Pro", "PS5"), ("Portátil Vento", "Switch2"),
            ("Portátil Vento Lite", "Switch"), ("Caixa Zeta", "XboxSeries"), ("Caixa Zeta Mini", "XboxSeries")]

# The IGDB names the filters group on (app/services/genre_service.py, tag_service.py)
GENRES = ["Adventure", "Role-playing (RPG)", "Platform", "Racing", "Shooter", "Puzzle", "Strategy",
          "Sport", "Fighting", "Simulator", "Indie", "Music"]
MODES = ["Single player", "Multiplayer", "Co-operative", "Split screen"]
THEMES = ["Fantasy", "Science fiction", "Open world", "Horror", "Survival", "Kids", "Party", "Comedy",
          "Mystery", "Historical", "Stealth"]
PEGI = ("3", "7", "12", "16", "18")
COLOURS = ("#3b5bdb", "#0c8599", "#2b8a3e", "#e8590c", "#c2255c", "#6741d9", "#1971c2", "#d6336c",
           "#5c940d", "#495057")


class SampleRefused(RuntimeError):
    """The database has data the sample must not overwrite."""


def load_sample(replace=False, if_empty=False):
    """
    Load the sample into this database. True when it loaded; False when `if_empty` found games
    already there (a sample database is then moved to today). Raises SampleRefused for a database
    with games (unless `replace`), and for one whose games users' listings, collections or reviews
    point to.
    """
    with connection() as conn:
        c = conn.cursor()
        if c.execute("SELECT EXISTS (SELECT 1 FROM games)").fetchone()[0]:
            if if_empty:
                if not _move_to_today(c):
                    log.info("The database already has games: sample data not loaded")
                return False
            if not replace:
                raise SampleRefused("The database already has games; --replace deletes them and loads the sample")
            if c.execute("SELECT EXISTS (SELECT 1 FROM user_listings) OR EXISTS (SELECT 1 FROM collection_items) "
                         "OR EXISTS (SELECT 1 FROM game_reviews)").fetchone()[0]:
                raise SampleRefused("Users' listings, collections or reviews point to this database's games: "
                                    "the sample won't delete them")
            _delete_catalogue(c)
        rng = random.Random(SEED)
        now = c.execute("SELECT utcnow()").fetchone()[0]      # one clock for every date: the database's
        stores = _add_stores(c)
        games = _add_games(c, rng)
        offers = _add_offers(c, rng, stores, games, now)
        _add_runs(c, stores, offers, now)
    log.info("Sample data loaded: %d stores, %d games and consoles, %d offers", len(STORES), len(games), len(offers))
    return True


def _move_to_today(c):
    """
    A sample database kept between starts, moved forward by the time since it was loaded: its runs
    are again a couple of hours old, pre-orders stay ahead, the 31/12 estimate stays one, and only
    the sample stores are active (an update may have added a real one). False for any other database.
    """
    last = c.execute("SELECT MAX(r.finished_at) FROM scrape_runs r JOIN stores s ON s.id = r.store_id "
                     "WHERE s.slug LIKE 'sample\\_%'").fetchone()[0]
    if last is None:
        return False
    c.execute("UPDATE stores SET is_active = (slug LIKE 'sample\\_%')")
    now = c.execute("SELECT utcnow()").fetchone()[0]
    shift = now - timedelta(hours=2) - last
    if shift < timedelta(hours=1):
        return True
    days = ((now - timedelta(hours=2)).date() - last.date()).days
    sample = "store_id IN (SELECT id FROM stores WHERE slug LIKE 'sample\\_%')"
    c.execute(f"UPDATE scrape_runs SET started_at = started_at + ?, finished_at = finished_at + ? WHERE {sample}",
              shift, shift)
    c.execute(f"UPDATE price_snapshots SET scraped_at = scraped_at + ? "
              f"WHERE store_product_id IN (SELECT id FROM store_products WHERE {sample})", shift)
    c.execute(f"UPDATE store_products SET first_seen_at = first_seen_at + ?, last_seen_at = last_seen_at + ?, "
              f"release_date = CASE WHEN is_preorder AND to_char(release_date, 'MM-DD') = '12-31' THEN ? "
              f"ELSE release_date + CAST(? AS integer) END WHERE {sample}",
              shift, shift, _estimate(now.date()), days)
    log.info("Sample data moved %d days forward, to today", days)
    return True


def _delete_catalogue(c):
    for table in ("price_snapshots", "scrape_runs", "match_overrides", "store_products", "duplicate_dismissals",
                  "game_editions", "merged_ids", "games"):
        c.execute(f"DELETE FROM {table}")
    c.execute("DELETE FROM stores WHERE slug LIKE 'sample\\_%'")


def _add_stores(c):
    """{slug: id} of the sample stores, and only they active: a sample database never reads a real store."""
    for slug, name in STORES:
        c.execute("INSERT INTO stores (slug, name, base_url, is_active) VALUES (?, ?, ?, true) "
                  "ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name, base_url = EXCLUDED.base_url",
                  slug, name, _base_url(slug))
    c.execute("UPDATE stores SET is_active = (slug LIKE 'sample\\_%')")
    return dict(c.execute("SELECT slug, id FROM stores WHERE slug LIKE 'sample\\_%'").fetchall())


def _base_url(slug):
    return f"https://{slug.replace('_', '-')}.example"


def _add_games(c, rng):
    """[{id, title, platform, kind, editions: [(id, name)]}]: the games on 1 to 3 platforms each, then the consoles."""
    platforms = dict(c.execute("SELECT code, id FROM platforms").fetchall())
    names = dict(c.execute("SELECT code, name FROM platforms").fetchall())
    games = []
    for title in TITLES:
        special = rng.choice(SPECIAL_EDITIONS) if rng.random() < 0.25 else None
        info = _game_info(rng)
        for code in sorted(rng.sample(PLATFORMS, rng.choice((1, 1, 2, 2, 3)))):
            game_id = c.execute(
                "INSERT INTO games (platform_id, title, normalized_title, image_url, summary, genres, publishers, "
                "developers, rating, rating_count, pegi, game_modes, themes, ttb_hastily, ttb_normally, "
                "ttb_completely, ttb_count, hypes, kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "'game') RETURNING id",
                platforms[code], title, parse_title(title).game_key,
                cover_data_uri(title, names[code], info["colour"]), info["summary"], info["genres"],
                info["company"], info["company"], info["rating"], info["rating_count"], info["pegi"],
                info["modes"], info["themes"], *info["ttb"], info["hypes"]).fetchone()[0]
            editions = [_add_edition(c, game_id, "Standard")]
            if special:
                editions.append(_add_edition(c, game_id, special))
            games.append({"id": game_id, "title": title, "platform": code, "kind": "game", "editions": editions})
    for title, code in CONSOLES:
        game_id = c.execute(
            "INSERT INTO games (platform_id, title, normalized_title, image_url, kind) "
            "VALUES (?, ?, ?, ?, 'console') RETURNING id",
            platforms[code], title, hardware_key(title, "console"),
            cover_data_uri(title, names[code], rng.choice(COLOURS))).fetchone()[0]
        games.append({"id": game_id, "title": title, "platform": code, "kind": "console",
                      "editions": [_add_edition(c, game_id, "Standard")]})
    return games


def _add_edition(c, game_id, name):
    edition_id = c.execute("INSERT INTO game_editions (game_id, edition_key, name) VALUES (?, ?, ?) RETURNING id",
                           game_id, key_of_edition_name(name), name).fetchone()[0]
    return edition_id, name


def _game_info(rng):
    """What IGDB would say about a game, invented: the same on every platform it's on."""
    genres = rng.sample(GENRES, rng.choice((1, 2)))
    hours = rng.choice((6, 10, 15, 25, 40, 60))
    return {
        "colour": rng.choice(COLOURS),
        "summary": f"An invented {genres[0].lower()} game for testing SaveOnGames. Nothing here is real.",
        "genres": ", ".join(genres),
        "company": rng.choice(("Estúdio Exemplo", "Jogos Fictícios", "Casa Inventada")),
        "rating": rng.randint(55, 94),
        "rating_count": rng.randint(3, 40),
        "pegi": rng.choice(PEGI),
        "modes": ", ".join(rng.sample(MODES, rng.choice((1, 2)))),
        "themes": ", ".join(rng.sample(THEMES, rng.choice((1, 2)))),
        "ttb": (hours * 3600 * 2 // 3, hours * 3600, hours * 3600 * 2, rng.randint(5, 80)),
        "hypes": rng.choice((None, None, rng.randint(5, 400))),
    }


# How an offer's price and stock moved over the HISTORY_DAYS, so every kind of price shows:
# a real discount (lower than the 30 days before it), a price the store crosses out without a drop,
# back in stock lately, sold out, a rise; the rest stay put
PATTERNS = ["real_drop"] * 8 + ["claimed"] * 5 + ["restocked"] * 3 + ["sold_out"] * 6 + ["price_up"] * 4
BASE_PRICES = (19.99, 24.99, 29.99, 39.99, 49.99, 59.99, 69.99)


def _add_offers(c, rng, stores, games, now):
    """
    The stores' offers with their price history, and the release dates: about 8 titles on
    pre-order (one dated 31/12, the stores' "this year, no day yet"), about 6 out in the last 40
    days, the rest out long ago. [{id, store_id}] of every offer.
    """
    today = now.date()
    titles = sorted({g["title"] for g in games if g["kind"] == "game"})
    rng.shuffle(titles)
    release = {title: today + timedelta(days=rng.randint(10, 120)) for title in titles[:8]}
    release[titles[0]] = _estimate(today)
    release.update({title: today - timedelta(days=rng.randint(1, 40)) for title in titles[8:14]})

    slugs = sorted(stores)
    names = dict(c.execute("SELECT code, name FROM platforms").fetchall())
    planned = []        # (game, edition, store slug, price, condition, release date)
    for g in games:
        day = release.get(g["title"])
        for edition_id, edition in g["editions"]:
            if g["kind"] == "console":
                base, count = rng.choice((249.99, 349.99, 449.99, 549.99)), rng.randint(2, 4)
            elif edition == "Standard":
                base, count = rng.choice(BASE_PRICES), rng.randint(2, 5)
            else:
                base, count = rng.choice(BASE_PRICES) + rng.choice((20, 40)), rng.randint(1, 3)
            for slug in rng.sample(slugs, count):
                planned.append((g, edition_id, edition, slug, base + rng.choice((0, 0, 1, 2, 5)), "new", day))
        if g["kind"] == "game" and g["title"] not in release and rng.random() < 0.3:
            edition_id, edition = g["editions"][0]
            new = min(p[4] for p in planned if p[1] == edition_id and p[5] == "new")
            price = round(new * 0.6) - 0.01
            planned.append((g, edition_id, edition, rng.choice(slugs), max(price, 4.99), "used", None))
        if day and day > today:
            c.execute("UPDATE games SET hypes = ? WHERE id = ?", rng.randint(40, 500), g["id"])
        elif not day and g["kind"] == "game":
            c.execute("UPDATE games SET first_release_date = ? WHERE id = ?",
                      date(today.year - rng.randint(1, 4), rng.randint(1, 12), rng.randint(1, 28)), g["id"])

    # the price patterns go to new offers of games out long ago, where 45 days of history make sense
    steady = [i for i, p in enumerate(planned) if p[5] == "new" and p[6] is None and p[0]["kind"] == "game"]
    rng.shuffle(steady)
    pattern = dict(zip(steady, PATTERNS))

    offers = []
    for i, (g, edition_id, edition, slug, price, condition, day) in enumerate(planned):
        preorder = bool(day and day > today)
        suffix = "" if edition == "Standard" else f" {edition}"
        name = f"{g['title']}{suffix}" + ("" if g["kind"] == "console" else f" {names[g['platform']]}")
        path = re.sub(r"[^a-z0-9]+", "-", parse_title(f"{g['title']} {g['platform']} {suffix}").game_key or g["title"].lower())
        url = f"{_base_url(slug)}/p/{path}-{g['platform'].lower()}-{edition_id}"
        first_seen = now - timedelta(days=20 if preorder else HISTORY_DAYS)
        product_id = c.execute(
            "INSERT INTO store_products (store_id, game_id, edition_id, platform_id, external_name, url, image_url, "
            "condition, is_preorder, release_date, first_seen_at, last_seen_at, is_active, kind) "
            "SELECT ?, ?, ?, platform_id, ?, ?, image_url, ?, ?, ?, ?, ?, true, kind FROM games WHERE id = ? RETURNING id",
            stores[slug], g["id"], edition_id, name, url, condition, preorder, day, first_seen,
            now - timedelta(hours=2), g["id"]).fetchone()[0]
        for when, snap_price, old_price, in_stock in _history(rng, pattern.get(i, "stable"), price, first_seen, now):
            c.execute("INSERT INTO price_snapshots (store_product_id, price, old_price, in_stock, scraped_at) "
                      "VALUES (?, ?, ?, ?, ?)", product_id, f"{snap_price:.2f}",
                      None if old_price is None else f"{old_price:.2f}", in_stock, when)
        offers.append({"id": product_id, "store_id": stores[slug]})
    return offers


def _estimate(today):
    """The stores' "this year, no day yet": 31/12, of next year once this one is less than 10 days away."""
    this_year = date(today.year, 12, 31)
    return this_year if this_year > today + timedelta(days=10) else date(today.year + 1, 12, 31)


def _history(rng, pattern, price, first_seen, now):
    """[(when, price, crossed-out price, in stock)]: the first snapshot, then only the changes."""
    def ago(days):
        return now - timedelta(days=days, hours=rng.randint(1, 5))
    if pattern == "real_drop":         # 15–40 % off a few days ago, after 40 days at the old price
        low = round(price * (1 - rng.uniform(0.15, 0.40))) - 0.01
        return [(first_seen, price, None, True), (ago(rng.randint(1, 5)), low, price, True)]
    if pattern == "claimed":           # the store shows a "was" price it never charged here
        return [(first_seen, price, round(price * 1.25) + 0.99, True)]
    if pattern == "restocked":
        return [(first_seen, price, None, True), (ago(20), price, None, False), (ago(rng.randint(2, 6)), price, None, True)]
    if pattern == "sold_out":
        return [(first_seen, price, None, True), (ago(rng.randint(7, 15)), price, None, False)]
    if pattern == "price_up":
        return [(first_seen, price, None, True), (ago(12), price + 5, None, True)]
    return [(first_seen, price, None, True)]


def _add_runs(c, stores, offers, now):
    """A successful run per store a couple of hours ago, so no store shows as out of date."""
    for slug, store_id in stores.items():
        found = sum(1 for o in offers if o["store_id"] == store_id)
        c.execute("INSERT INTO scrape_runs (store_id, started_at, finished_at, status, products_found) "
                  "VALUES (?, ?, ?, 'success', ?)", store_id, now - timedelta(hours=2, minutes=10),
                  now - timedelta(hours=2), found)


def cover_data_uri(title, platform, colour):
    """A plain made-up cover: the title on one colour, the platform below, as an SVG data: URI (short
    enough for image_url, 1000 characters)."""
    lines, line = [], ""
    for word in title.split():
        if line and len(line) + 1 + len(word) > 14:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    top = 200 - 17 * (len(lines) - 1)
    text = "".join(f"<text x='150' y='{top + 34 * i}'>{_xml(part)}</text>" for i, part in enumerate(lines))
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' width='300' height='400'>"
           f"<rect width='300' height='400' fill='{colour}'/>"
           f"<g fill='#fff' font-family='sans-serif' text-anchor='middle'><g font-size='28' font-weight='700'>{text}</g>"
           f"<text x='150' y='370' font-size='18'>{_xml(platform)}</text></g></svg>")
    uri = "data:image/svg+xml," + quote(svg, safe=" '=:/,")
    if len(uri) > 1000:
        raise ValueError(f"cover too long for {title!r}")
    return uri


def _xml(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


if __name__ == "__main__":
    from scheduler.jobs import setup_logging

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--replace", action="store_true", help="delete the catalogue and load the sample again")
    group.add_argument("--if-empty", action="store_true", help="skip a database that already has games")
    args = parser.parse_args()
    setup_logging()
    try:
        load_sample(replace=args.replace, if_empty=args.if_empty)
    except SampleRefused as e:
        log.error("%s", e)
        sys.exit(1)
