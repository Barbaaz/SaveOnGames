"""
Pieces the services share: the offer columns sent to clients, SQL fragments, how a card
is named and built, the lowest-price query, and a small cache.
"""
import re
import threading
import time

from app.config import DEMO_MODE
from core.normalizer import normalize_name
from db import fetch_all

# Offer columns sent to clients. The store's own crossed-out price is deliberately
# not included: "was_price" is only set when our price history confirms a real discount.
OFFER_COLUMNS = """
    o.store_product_id AS offer_id, o.game_id, o.edition_id,
    s.slug AS store, s.name AS store_name,
    o.condition, o.price, o.in_stock, o.is_preorder, o.url, o.image_url AS image, o.external_name,
    CASE WHEN o.is_discount THEN o.reference_price END AS was_price,
    o.discount_percent, o.is_discount, o.last_seen_at
"""

# TWO_STEPS: queries pick the edition / game ids first, then read current_offers with
# "IN (ids)", so the view is only worked out for those products (on SQL Server, joining it
# to a subquery took 30 s instead of 0.1 s).

# The latest price and stock of each store product `sp`, as `last`:
#   FROM store_products sp {LATEST_PRICE} WHERE last.in_stock
LATEST_PRICE = """
    CROSS JOIN LATERAL (SELECT price, in_stock FROM price_snapshots ps
                        WHERE ps.store_product_id = sp.id ORDER BY ps.scraped_at DESC, ps.id DESC LIMIT 1) last
"""

# One front-page card per game across platforms, also when the stores name it differently on one
# (games.card_key, pipeline/card_keys.py). Hardware never: its key leaves the platform out
# ("console:standard" is a Switch 2 and a PS5), and the platform is the product (user, 2026-12-09)
CARD_KEY = ("CASE WHEN g.kind = 'game' THEN COALESCE(g.card_key, g.normalized_title) "
            "ELSE g.normalized_title || '@' || g.platform_id END")

# What card_group() needs, from game_editions e JOIN games g JOIN platforms p
EDITION_CARD_COLUMNS = f"""
    e.id AS edition_id, e.name AS edition, e.edition_key, g.id AS game_id, g.title, g.title_en, g.cover_image_id,
    p.code AS console, p.name AS platform_name, g.kind, {CARD_KEY} AS card_key
"""

# The game's IGDB cover, double size (528 × 748) so cards stay sharp on phone screens
IGDB_COVER = "https://images.igdb.com/igdb/image/upload/t_cover_big_2x/{}.jpg"


# Whose photo a card shows, best first (user, 2026-10-13): these stores' pictures, then IGDB's cover
PICTURE_STORES = ("gaming_replay", "mega-mania", "cstech", "press_start")

# A store with no successful run for this long is out of date: the footer flags it (/api/stores), and
# its photos may be left out (stores_down), as its site may be down (Gaming Replay answered 403 to all, 2026-12-17)
STALE_AFTER_HOURS = 36


def stores_down() -> frozenset[str]:
    """
    Slugs of the stores whose site may be down, so their photos are left out: read successfully before
    but not in the last STALE_AFTER_HOURS. Not in it: a store never read successfully (nothing says its
    photos are broken; the footer flags it anyway), and one whose last answer was a 429 (its site answers,
    it only asked us to slow down: CSTech, whose photos on Shopify's servers still show, 2026-12-19).
    Empty in DEMO_MODE: demo data is a snapshot, as for the footer's flag (/api/stores).
    """
    if DEMO_MODE:
        return frozenset()

    def compute():
        # "Blocked: <host> answered 429 …": the message scheduler/jobs.py records for http_client's StoreBlocked
        rows = fetch_all("""
            SELECT s.slug FROM stores s
            WHERE (SELECT MAX(r.finished_at) FROM scrape_runs r WHERE r.store_id = s.id AND r.status = 'success')
                  < utcnow() - make_interval(hours => ?)
              AND COALESCE((SELECT r.error_message FROM scrape_runs r WHERE r.store_id = s.id AND r.status <> 'running'
                            ORDER BY r.id DESC LIMIT 1), '') NOT LIKE 'Blocked: % answered 429%'
        """, STALE_AFTER_HOURS)
        return frozenset(r["slug"] for r in rows)
    return cached(("stores_down",), compute)


def store_picture(offers: list[dict], skip: frozenset[str] = frozenset()) -> str | None:
    """The photo of the first store in PICTURE_STORES, but not in `skip`, that has one among these offers, or None."""
    for store in PICTURE_STORES:
        if store in skip:
            continue
        for offer in offers:
            if offer.get("store") == store and offer.get("image"):
                return offer["image"]
    return None


def card_cover(row, offers=()):
    """
    The card's picture: the edition's photo from the stores in PICTURE_STORES' order, leaving out the
    stores whose site may be down (stores_down), else the game's IGDB cover; None leaves it to the page.
    """
    picture = store_picture(offers, skip=stores_down())
    if picture:
        return picture
    return IGDB_COVER.format(row["cover_image_id"]) if row.get("cover_image_id") else None

# Portuguese edition words in English, for the English page ("Edição Especial" → "Special Edition")
EDITION_WORDS_EN = [(re.compile(rf"\b{pt}\b", re.IGNORECASE), en) for pt, en in [
    ("de colecionador", "Collector's"), ("colecionador", "Collector's"), ("jogo do ano", "Game of the Year"),
    ("especial", "Special"), ("limitada", "Limited"), ("definitiva", "Definitive"), ("completa", "Complete"),
    ("ouro", "Gold"), ("europeia", "European"), ("americana", "American"),
]]
EDITION_FIRST = re.compile(r"(edição|versão)\s+(.+)", re.IGNORECASE)


def edition_en(name):
    """An edition's name in English: "Edição Especial Limitada" → "Special Limited Edition"."""
    text = name or ""
    for pattern, english in EDITION_WORDS_EN:
        text = pattern.sub(english, text)
    if m := EDITION_FIRST.fullmatch(text):
        text = f"{m.group(2)} {'Edition' if m.group(1).lower().startswith('edi') else 'Version'}"
    return text


def title_en(row):
    """The game's English name when it has one, else its title (row: title, title_en)."""
    return row.get("title_en") or row["title"]


def better_title(row):
    """
    The title for the Portuguese page: the English name when it's the same words better written
    ("ASSASSINS CREED ODYSSEY" → "Assassin's Creed Odyssey"), else the store's title (an English
    name in other words is a translation: English page only).
    """
    english = row.get("title_en")
    return english if english and normalize_name(english) == normalize_name(row["title"]) else row["title"]

CACHE_SECONDS = 600   # prices change once a day; no need to recompute on every visit
# Keys hold request values (a platform typed in the address): at most this many, the oldest go first
MAX_CACHED = 500
_cache = {}
_cache_lock = threading.Lock()


def cached(key, compute, seconds=CACHE_SECONDS):
    """compute()'s result, kept for `seconds` under `key`."""
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < seconds:
        return hit[1]
    value = compute()
    with _cache_lock:
        _cache.pop(key, None)                     # re-added last: the newest
        while len(_cache) >= MAX_CACHED:
            del _cache[next(iter(_cache))]
        _cache[key] = (time.monotonic(), value)
    return value


def clear_cache():
    with _cache_lock:
        _cache.clear()


def title_word_filters(q):
    """(conditions, params): every word of q must be in the game's title (games g)."""
    words = normalize_name(q or "").split()
    return ["g.normalized_title LIKE ?"] * len(words), [f"%{w}%" for w in words]


def card_name(title, edition_key, edition):
    """ "Silent Hill f" for the Standard edition, "Silent Hill f — Day One Edition" for the others."""
    return title if edition_key == "" else f"{title} — {edition}"


def same_card(row):
    """The same game and edition on another platform has the same: the page shows them as one card with
    platform chips (user, 2026-10-14: every list, not only the catalogue). None: never merged."""
    return f"{row['card_key']}|{row['edition_key']}" if row.get("card_key") else None


def card_group(row, offers, **extra):
    """
    One card of the page (an edition with its offers), from a row with edition_id, game_id,
    title, edition_key, edition, console and platform_name.
    """
    return {
        "edition_id": row["edition_id"],
        "game_id": row["game_id"],
        "name": card_name(better_title(row), row["edition_key"], row["edition"]),
        "name_en": card_name(title_en(row), row["edition_key"], edition_en(row["edition"])),
        "cover": card_cover(row, offers),
        "console": row["console"],
        "platform_name": row["platform_name"],
        "kind": row.get("kind", "game"),        # game / console (core/hardware.py)
        "same": same_card(row),
        **extra,
        "offers": offers,
    }


def lowest_prices(condition, *params):
    """
    {edition_id: {price, date, store, offer_id, tracked_since}}: the lowest price ever recorded
    for each edition of the store products matching `condition` (SQL on store_products sp),
    across all stores (also products no longer sold). Only new copies, and only while in stock:
    a used copy or a sold-out price isn't a price you could have paid. The earliest date wins a tie.
    """
    rows = fetch_all(
        f"""
        SELECT edition_id, price, date, store, offer_id, tracked_since
        FROM (
            SELECT sp.edition_id, ps.price, ps.scraped_at AS date, s.slug AS store, sp.id AS offer_id,
                   ROW_NUMBER() OVER (PARTITION BY sp.edition_id ORDER BY ps.price, ps.scraped_at, ps.id) AS rn,
                   MIN(ps.scraped_at) OVER (PARTITION BY sp.edition_id) AS tracked_since
            FROM store_products sp
            JOIN price_snapshots ps ON ps.store_product_id = sp.id
            JOIN stores s ON s.id = sp.store_id
            WHERE {condition} AND sp.condition = 'new' AND ps.in_stock
        ) x
        WHERE rn = 1
        """,
        *params,
    )
    return {r.pop("edition_id"): r for r in rows}


def page_result(page, per_page, total, **items):
    """The paging fields every paged answer has, plus its items."""
    return {"page": page, "per_page": per_page, "pages": max(1, -(-total // per_page)), "total": total, **items}
