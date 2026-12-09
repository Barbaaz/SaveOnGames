"""
Sample data: invented stores, games, consoles and prices, so a test copy shows every part of the
site without the private demo file (database/demo.py) and without reading the real stores
(user, 2026-12-09). Everything here is made up: no real store, brand or game.

    python -m database.sample              # an empty database (refuses one that has games)
    python -m database.sample --if-empty   # skips a database that has games (the container's start)
    python -m database.sample --replace    # deletes the catalogue and loads it again

Always the same data (a fixed seed). Every date counts from today, so pre-orders stay ahead and
discounts stay recent. --replace never runs over users' listings, collections or reviews.
"""
import argparse
import logging
import random
import sys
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
    "Caçadores de Relíquias", "Noite Eterna", "Mina Profunda", "Voo Livre", "Reino de Cartão",
    "Operação Coruja", "Labirinto Vivo", "Estrelas Cadentes", "Pirata Vegetal", "Tempestade Elétrica",
    "Monstros do Sótão", "Vale das Lendas", "Quinta Feliz", "Circuito Lunar", "Pistoleiros do Oeste Azul",
    "Tribo dos Cogumelos", "Aldeia Flutuante", "Código Fantasma", "Era dos Titãs de Lata", "Farol das Bruxas",
]
SPECIAL_EDITIONS = ("Deluxe Edition", "Collector's Edition")

# Invented consoles, each on a real platform (the platform filter needs one)
CONSOLES = [("Consola Nimbus", "PS5"), ("Consola Nimbus Pro", "PS5"), ("Portátil Vento", "Switch2"),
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
    already there. Raises SampleRefused for a database with games (unless `replace`), and for one
    whose games users' listings, collections or reviews point to.
    """
    with connection() as conn:
        c = conn.cursor()
        if c.execute("SELECT EXISTS (SELECT 1 FROM games)").fetchone()[0]:
            if if_empty:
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
        _add_stores(c)
        games = _add_games(c, rng)
    log.info("Sample data loaded: %d stores, %d games and consoles", len(STORES), len(games))
    return True


def _delete_catalogue(c):
    for table in ("price_snapshots", "scrape_runs", "match_overrides", "store_products", "duplicate_dismissals",
                  "game_editions", "merged_ids", "games"):
        c.execute(f"DELETE FROM {table}")
    c.execute("DELETE FROM stores WHERE slug LIKE 'sample\\_%'")


def _add_stores(c):
    """The sample stores, and only they active: a sample database never reads a real store."""
    for slug, name in STORES:
        c.execute("INSERT INTO stores (slug, name, base_url, is_active) VALUES (?, ?, ?, true) "
                  "ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name, base_url = EXCLUDED.base_url",
                  slug, name, f"https://{slug.replace('_', '-')}.example")
    c.execute("UPDATE stores SET is_active = (slug LIKE 'sample\\_%')")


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
