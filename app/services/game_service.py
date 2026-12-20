import json
import re
from datetime import datetime, timezone

from app.services.common import (
    CARD_KEY, EDITION_CARD_COLUMNS, LATEST_PRICE, OFFER_COLUMNS, better_title, cached, card_cover, card_group, edition_en,
    lowest_prices, page_result, stores_down, title_en, title_word_filters,
)
from app.services.genre_service import genre_filter
from core.normalizer import normalize_name
from app.services.listing_service import used_summaries
from app.services.review_service import mark_review_scores
from app.services.tag_service import mark_historical_lows, pegi_filter, tag_filters
from app.services.release_service import game_release_date, game_release_dates, offer_release_date
from db import fetch_all, fetch_one, placeholders

# A special edition whose game is a download code, not a disc ("Jogo Completo (Download Digital)")
DIGITAL_CODE = re.compile(r"download\s+digital|digital\s+download|c[oó]digo\s+(de\s+)?(download|digital|descarga)",
                          re.IGNORECASE)

# A wished edition that came back in stock is flagged for this many days
RESTOCK_ALERT_DAYS = 14

def search_filters(q, platform):
    """WHERE clause + params: every word of q must appear in the game's title."""
    words, params = title_word_filters(q)
    where = ["EXISTS (SELECT 1 FROM store_products sp WHERE sp.game_id = g.id AND sp.is_active)", *words]

    if platform:
        where.append("p.code = ?")
        params.append(platform)

    return " AND ".join(where), params


def list_games(q=None, platform=None, page=1, per_page=20):
    where, params = search_filters(q, platform)

    total = fetch_one(
        f"SELECT COUNT(*) AS total FROM games g JOIN platforms p ON p.id = g.platform_id WHERE {where}",
        *params,
    )["total"]

    games = fetch_all(
        f"""
        SELECT g.id, g.title, p.code AS platform, g.image_url AS image
        FROM games g JOIN platforms p ON p.id = g.platform_id
        WHERE {where}
        ORDER BY g.title, p.code, g.id
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """,
        *params, (page - 1) * per_page, per_page,
    )

    summaries = offer_summaries([g["id"] for g in games])
    for game in games:
        game.update(summaries.get(game["id"], {}))

    return page_result(page, per_page, total, games=games)


# The header's search suggests games while the name is typed (user, 2026-10-20): what Enter would find
SUGGEST_MIN_CHARS = 2
SUGGEST_LIMIT = 8


def suggest(q):
    """
    Up to SUGGEST_LIMIT games whose title has every word of q (as the search), one per game across platforms
    (card_key): games before consoles, titles starting with q first, then a word starting with it, then those
    more stores sell, then the most followed. Each:
    game_id (its first platform's), name, name_en, cover, platforms, price (the lowest new in stock, or None).
    """
    if len(normalize_name(q or "").replace(" ", "")) < SUGGEST_MIN_CHARS:
        return []

    def compute():
        where, params = search_filters(q, None)
        rows = fetch_all(f"""
            SELECT g.id, g.title, g.title_en, g.cover_image_id, g.image_url, p.code AS platform,
                   {CARD_KEY} AS card,
                   (SELECT MIN(o.price) FROM current_offers o
                    WHERE o.game_id = g.id AND o.is_active AND o.condition = 'new' AND o.in_stock) AS price
            FROM games g JOIN platforms p ON p.id = g.platform_id
            WHERE {where}
            ORDER BY CASE WHEN g.kind = 'game' THEN 0 ELSE 1 END,
                     CASE WHEN g.normalized_title LIKE ? THEN 0 WHEN g.normalized_title LIKE ? THEN 1 ELSE 2 END,
                     (SELECT COUNT(*) FROM store_products sp WHERE sp.game_id = g.id AND sp.is_active) DESC,
                     COALESCE(g.hypes, 0) DESC, g.title, p.sort_order, g.id
            LIMIT ?
        """, *params, normalize_name(q) + "%", "% " + normalize_name(q) + "%", SUGGEST_LIMIT * 5)
        games = {}
        for r in rows:
            game = games.get(r["card"])
            if game is None:
                if len(games) == SUGGEST_LIMIT:
                    continue
                game = games[r["card"]] = {
                    "game_id": r["id"], "name": better_title(r), "name_en": title_en(r),
                    "cover": card_cover(r) or r["image_url"], "platforms": [], "price": None}
            if r["platform"] not in game["platforms"]:
                game["platforms"].append(r["platform"])
            if r["price"] is not None and (game["price"] is None or r["price"] < game["price"]):
                game["price"] = r["price"]
        return list(games.values())

    return cached(("suggest", normalize_name(q)), compute)


def offer_summaries(game_ids):
    """{game_id: best price in stock, number of stores / editions, any real discount}"""
    if not game_ids:
        return {}

    rows = fetch_all(
        f"""
        SELECT game_id,
               MIN(CASE WHEN in_stock THEN price END) AS best_price,
               COUNT(DISTINCT store_id) AS stores,
               COUNT(DISTINCT edition_id) AS editions,
               BOOL_OR(is_discount) AS has_discount
        FROM current_offers
        WHERE is_active AND game_id IN ({placeholders(game_ids)})
        GROUP BY game_id
        """,
        *game_ids,
    )
    return {r.pop("game_id"): r for r in rows}


def get_game(game_id):
    """A game with its editions, each with its store offers (cheapest in-stock first)."""
    game = fetch_one(
        """
        SELECT g.id, g.title, NULLIF(g.title_en, '') AS title_en, p.code AS platform, p.name AS platform_name,
               g.kind, g.image_url AS image, g.igdb_id, g.summary, g.genres, g.publishers, g.developers, g.first_release_date,
               g.rating, g.rating_count, g.pegi, g.cover_image_id, g.screenshot_ids, g.video_ids AS videos,
               g.ttb_hastily, g.ttb_normally, g.ttb_completely, g.ttb_count
        FROM games g JOIN platforms p ON p.id = g.platform_id
        WHERE g.id = ?
        """,
        game_id,
    )
    if not game:
        return None
    game["title"] = better_title(game)
    game["screenshot_ids"] = json.loads(game["screenshot_ids"]) if game["screenshot_ids"] else []
    game["videos"] = json.loads(game["videos"]) if game["videos"] else []

    editions = fetch_all(
        "SELECT id, name FROM game_editions WHERE game_id = ? ORDER BY CASE WHEN edition_key = '' THEN 0 ELSE 1 END, name, id",
        game_id,
    )
    offers = fetch_all(
        f"""
        SELECT {OFFER_COLUMNS}
        FROM current_offers o JOIN stores s ON s.id = o.store_id
        WHERE o.game_id = ? AND o.is_active
        ORDER BY o.in_stock DESC, o.price, o.store_product_id
        """,
        game_id,
    )

    lowest = lowest_prices("sp.game_id = ?", game_id)
    descriptions = store_descriptions(game_id)
    photos = store_photos(game_id)

    for edition in editions:
        edition["name_en"] = edition_en(edition["name"])
        edition["offers"] = [o for o in offers if o["edition_id"] == edition["id"]]
        in_stock = [o["price"] for o in edition["offers"] if o["in_stock"]]
        edition["best_price"] = min(in_stock) if in_stock else None
        edition["lowest_price"] = lowest.get(edition["id"])
        # What the stores say about this edition (special editions: what's in the box)
        edition["descriptions"] = [d for d in descriptions if d["edition_id"] == edition["id"]]
        edition["digital_code"] = any(DIGITAL_CODE.search(d["text"]) for d in edition["descriptions"])
        # The stores' photos besides the cover (special editions: what's in the box)
        edition["photos"] = photos.get(edition["id"], [])

    # Store details (publisher, genre...) merged across stores, first value wins
    game["store_details"] = {}
    for d in descriptions:
        for key, value in (d["details"] or {}).items():
            game["store_details"].setdefault(key, value)

    # Editions whose products all left the stores have nothing to show; a game no store sells
    # (created from IGDB for a used copy) keeps its editions, to be sold / collected
    game["editions"] = mark_historical_lows([e for e in editions if e["offers"]] or editions, key="id")
    # The page's picture, as the cards' (common.card_cover): the stores in their order, the standard edition's first
    game["picture"] = card_cover(game, [o for e in game["editions"] for o in e["offers"]])

    release = game_release_date(game_id) or {}
    game["release_date"] = release.get("release_date")
    game["date_is_estimate"] = release.get("date_is_estimate", False)
    game["other_platforms"] = other_platforms(game)
    return game


def all_editions(game_id):
    """Every edition of a game, Standard first ([{id, name, name_en}]): the collection's "Qual edição?",
    also editions no store sells now (get_game shows only those with offers)."""
    editions = fetch_all("SELECT id, name FROM game_editions WHERE game_id = ? "
                         "ORDER BY CASE WHEN edition_key = '' THEN 0 ELSE 1 END, name, id", game_id)
    for e in editions:
        e["name_en"] = edition_en(e["name"])
    return editions


def other_platforms(game):
    """
    The same game on our other platforms (the same IGDB entry), for "Também para Xbox Series X|S,
    desde 47,89 €": [{game_id, platform, platform_name, best_price}] (best_price None: none in stock).
    """
    if not game["igdb_id"] or game["kind"] != "game":
        return []
    return fetch_all(
        """
        SELECT g.id AS game_id, p.code AS platform, p.name AS platform_name,
               MIN(CASE WHEN o.in_stock THEN o.price END) AS best_price
        FROM games g JOIN platforms p ON p.id = g.platform_id
        LEFT JOIN current_offers o ON o.game_id = g.id AND o.is_active
        WHERE g.igdb_id = ? AND g.id <> ? AND g.kind = 'game'
          -- sold by a store or a user: not a game only in someone's collection (added from IGDB)
          AND (EXISTS (SELECT 1 FROM store_products sp WHERE sp.game_id = g.id AND sp.is_active)
               OR EXISTS (SELECT 1 FROM user_listings l JOIN game_editions le ON le.id = l.edition_id
                          WHERE le.game_id = g.id AND l.status = 'active'))
        GROUP BY g.id, p.code, p.name
        ORDER BY p.name, g.id
        """,
        game["igdb_id"], game["id"],
    )


def store_descriptions(game_id):
    """The stores' product descriptions for a game, longest first, one per store and edition."""
    rows = fetch_all(
        """
        SELECT sp.edition_id, s.slug AS store, s.name AS store_name, sp.description AS text, sp.details
        FROM store_products sp JOIN stores s ON s.id = sp.store_id
        WHERE sp.game_id = ? AND sp.is_active AND sp.description IS NOT NULL AND LENGTH(sp.description) > 20
        ORDER BY LENGTH(sp.description) DESC, sp.id
        """,
        game_id,
    )
    seen, result = set(), []
    for r in rows:
        if (r["edition_id"], r["store"]) in seen:
            continue
        seen.add((r["edition_id"], r["store"]))
        r["details"] = json.loads(r["details"]) if r["details"] else None
        result.append(r)
    return result


def store_photos(game_id, limit=12):
    """
    {edition_id: [{url, store}]}: the stores' photos of each edition, no repeats, at most `limit`; none from
    a store whose site may be down (stores_down): they'd be tiles opening the viewer on a broken address.
    """
    rows = fetch_all(
        """
        SELECT sp.edition_id, s.slug AS store, sp.image_urls
        FROM store_products sp JOIN stores s ON s.id = sp.store_id
        WHERE sp.game_id = ? AND sp.is_active AND sp.image_urls IS NOT NULL
        ORDER BY s.slug, sp.id
        """,
        game_id,
    )
    result, down = {}, stores_down()
    for r in rows:
        if r["store"] in down:
            continue
        photos = result.setdefault(r["edition_id"], [])
        for url in json.loads(r["image_urls"]):
            if len(photos) < limit and all(p["url"] != url for p in photos):
                photos.append({"url": url, "store": r["store"]})
    return result


def merged_into(kind, ids):
    """{old id: id now}: games / editions merged into another (pipeline/rematch.py, merged_ids)."""
    if not ids:
        return {}
    return dict((r["old_id"], r["new_id"]) for r in fetch_all(
        f"SELECT old_id, new_id FROM merged_ids WHERE kind = ? AND old_id IN ({placeholders(ids)})",
        kind, *ids,
    ))


def editions_with_offers(edition_ids):
    """
    For the wishlist tab and the collection: each edition as a card group (same shape as /search) with all its
    current offers (in stock first, cheapest first) and its historical low (new, in stock).
    Offers that came back in stock in the last RESTOCK_ALERT_DAYS days have `restocked_at`.
    Editions no store sells anymore are kept, with no offers, so a wish doesn't vanish.
    """
    if not edition_ids:
        return []
    ids = placeholders(edition_ids)

    editions = fetch_all(
        f"""
        SELECT {EDITION_CARD_COLUMNS}, g.image_url AS image
        FROM game_editions e
        JOIN games g ON g.id = e.game_id
        JOIN platforms p ON p.id = g.platform_id
        WHERE e.id IN ({ids})
        """,
        *edition_ids,
    )
    # Two steps on purpose (see TWO_STEPS): filter current_offers by id, not by a join
    offers = fetch_all(
        f"""
        SELECT {OFFER_COLUMNS}, o.release_date AS own_release_date
        FROM current_offers o JOIN stores s ON s.id = o.store_id
        WHERE o.is_active AND o.edition_id IN ({ids})
        ORDER BY o.in_stock DESC, o.price, o.store_product_id
        """,
        *edition_ids,
    )
    lowest = lowest_prices(f"sp.edition_id IN ({ids})", *edition_ids)

    # Back in stock: the latest change from sold out to in stock, if recent. Read from the
    # price history, so it works even if the visitor wasn't here while it was sold out.
    restocked = dict((r["offer_id"], r["restocked_at"]) for r in fetch_all(
        f"""
        SELECT store_product_id AS offer_id, MAX(scraped_at) AS restocked_at
        FROM (
            SELECT ps.store_product_id, ps.scraped_at, ps.in_stock,
                   LAG(ps.in_stock) OVER (PARTITION BY ps.store_product_id ORDER BY ps.scraped_at, ps.id) AS was_in_stock
            FROM price_snapshots ps
            JOIN store_products sp ON sp.id = ps.store_product_id
            WHERE sp.edition_id IN ({ids})
        ) x
        WHERE in_stock AND NOT was_in_stock
        GROUP BY store_product_id
        HAVING MAX(scraped_at) > utcnow() + make_interval(days => ?)
        """,
        *edition_ids, -RESTOCK_ALERT_DAYS,
    ))
    for o in offers:
        o["restocked_at"] = restocked.get(o["offer_id"]) if o["in_stock"] else None

    order = {edition_id: i for i, edition_id in enumerate(edition_ids)}
    used = used_summaries(edition_ids)
    return mark_review_scores(mark_historical_lows(mark_preorders([
        card_group(e, [o for o in offers if o["edition_id"] == e["edition_id"]],
                   image=e["image"], lowest_price=lowest.get(e["edition_id"]), used=used.get(e["edition_id"]))
        for e in sorted(editions, key=lambda e: order[e["edition_id"]])
    ])))


def mark_preorders(groups):
    """
    Games not out yet (user, 2026-10-15: also on the wishlist): `is_preorder` when every offer in stock is
    a pre-order, and the game's release date, so the card can say so. Some stores keep the pre-order label
    after the release, so a labelled offer whose date (its own, else the game's) has passed is out already:
    the pre-orders tab's rule. The offers need `own_release_date` (taken off here).
    """
    stocked = lambda g: [o for o in g["offers"] if o["in_stock"]]
    labelled = {g["game_id"] for g in groups if stocked(g) and all(o["is_preorder"] for o in stocked(g))}
    dates = game_release_dates(list({o["game_id"] for g in groups for o in g["offers"] if o["is_preorder"]}))
    today = datetime.now(timezone.utc).date().isoformat()

    def not_out(o):
        day = offer_release_date(o["own_release_date"], dates.get(o["game_id"], {}).get("release_date"))
        return str(day or "9999-12-31") >= today

    pre_order_games = {g["game_id"] for g in groups if g["game_id"] in labelled and all(not_out(o) for o in stocked(g))}
    for g in groups:
        for o in g["offers"]:
            o["is_preorder"] = o["is_preorder"] and not_out(o)
            del o["own_release_date"]
        g["is_preorder"] = g["game_id"] in pre_order_games
        release = dates.get(g["game_id"]) or {}
        g["release_date"] = release.get("release_date")
        g["date_is_estimate"] = release.get("date_is_estimate", False)
    return groups


CATALOG_SORTS = {
    "name": "g.title, p.sort_order, CASE WHEN e.edition_key = '' THEN 0 ELSE 1 END, e.name, e.id",
    "price_asc": "ed.best_price, g.title, p.sort_order, e.id",
    "price_desc": "ed.best_price DESC, g.title, p.sort_order, e.id",
}
# Without a platform filter a page holds cards for a game's edition on every platform (the same
# name and edition key): these sorts order those cards (the keys end the order: unique)
CARD_SORTS = {
    "name": "MIN(g.title), CASE WHEN e.edition_key = '' THEN 0 ELSE 1 END, MIN(e.name), game_key, e.edition_key",
    "price_asc": "MIN(ed.best_price), MIN(g.title), game_key, e.edition_key",
    "price_desc": "MIN(ed.best_price) DESC, MIN(g.title), game_key, e.edition_key",
}


# What catalog(kind=…) lists: games, or the consoles tab's (core/hardware.py; consoles only, user 2026-10-07)
HARDWARE_KINDS = ("console",)


def catalog(platforms: list[str] | None = None, sort: str = "name", page: int = 1, per_page: int = 48,
            special_only: bool = False, q: str | None = None, store: str | None = None, genre: str | None = None,
            tags: list[str] | None = None, pegi: int | None = None, kind: str = "game") -> dict:
    """
    The whole catalogue: every edition with at least one offer in stock at a store or a used
    copy for sale by a user, as card groups (same shape as /search), one page at a time; each
    group has `used` ({count, price, listing_id}) when users sell it. sort: name / price_asc /
    price_desc (the lowest price, store or used).
    platforms: the chosen platform codes; none = every platform. Unless exactly one is chosen: one card
    per game and edition across the platforms (the same name and edition key; a page is per_page cards):
    the cheapest platform's group, its other platforms' groups in `alternatives` (the card's platform
    chips switch between them); several chosen, only theirs (user, 2026-12-20). One platform: a card
    per edition, no `alternatives`.
    special_only: only editions above Standard (Deluxe, Collector's, Steelbook...). Keys are
    "" for Standard and "|Game Key Card" for a Standard that only differs in format.
    q: every word must be in the game's title (the search uses this).
    store: only editions this store has in stock (all stores' offers and used copies are still
    shown, to compare).
    genre: only games in this category (app/services/genre_service.py); an unknown one is ignored.
    tags: only games with all these tags; pegi: PEGI rating up to this age (app/services/tag_service.py).
    kind: "game" (default), or "hardware" / "console": the consoles.
    """
    order_by = CATALOG_SORTS.get(sort, CATALOG_SORTS["name"])
    kinds = HARDWARE_KINDS if kind == "hardware" else (kind,) if kind in HARDWARE_KINDS else ("game",)
    in_stock_editions = f"""
        WITH offers AS (
            SELECT sp.id AS store_product_id, sp.edition_id, sp.store_id, sp.condition, last.price
            FROM store_products sp {LATEST_PRICE}
            WHERE sp.is_active AND last.in_stock AND sp.edition_id IS NOT NULL
        ),
        used AS (       -- a blocked seller's copies don't count (listing_service.SELLER_ACTIVE)
            SELECT l.edition_id, l.price FROM user_listings l JOIN users u ON u.id = l.user_id
            WHERE l.status = 'active' AND l.edition_id IS NOT NULL AND u.is_active
        ),
        ed AS (
            SELECT edition_id, MIN(price) AS best_price
            FROM (SELECT edition_id, price FROM offers UNION ALL SELECT edition_id, price FROM used) x
            GROUP BY edition_id
        )
    """
    platforms = platforms or []
    filters, params = [f"g.kind IN ({placeholders(kinds)})"], [*kinds]
    if platforms:
        filters.append(f"p.code IN ({placeholders(platforms)})")
        params += platforms
    if special_only:
        filters.append("e.edition_key <> '' AND e.edition_key NOT LIKE '|%'")
    words, word_params = title_word_filters(q)
    filters += words
    params += word_params
    if store:
        filters.append("ed.edition_id IN (SELECT o.edition_id FROM offers o JOIN stores s ON s.id = o.store_id "
                       "WHERE s.slug = ?)")
        params.append(store)
    for chosen in [genre_filter(genre), pegi_filter(pegi), *tag_filters(tags)]:
        if chosen:                                  # None: not chosen, or not a known one
            filters.append(chosen[0])
            params += chosen[1]
    filters = " AND ".join(filters)

    joins = """FROM ed
        JOIN game_editions e ON e.id = ed.edition_id
        JOIN games g ON g.id = e.game_id
        JOIN platforms p ON p.id = g.platform_id"""
    by_game = len(platforms) != 1
    if by_game:
        total = fetch_one(
            f"""{in_stock_editions}
            SELECT COUNT(*) AS total FROM (SELECT 1 {joins} WHERE {filters}
                                           GROUP BY {CARD_KEY}, e.edition_key) cards""",
            *params,
        )["total"]
        keys = fetch_all(
            f"""{in_stock_editions}
            SELECT {CARD_KEY} AS game_key, e.edition_key {joins} WHERE {filters}
            GROUP BY {CARD_KEY}, e.edition_key
            ORDER BY {CARD_SORTS.get(sort, CARD_SORTS["name"])}
            OFFSET ? ROWS FETCH NEXT ? ROWS ONLY""",
            *params, (page - 1) * per_page, per_page,
        )
        page_editions = fetch_all(
            f"""{in_stock_editions}
            SELECT {EDITION_CARD_COLUMNS}, g.image_url AS image, {CARD_KEY} AS game_key, ed.best_price
            {joins}
            WHERE {filters} AND ({CARD_KEY}, e.edition_key) IN ({", ".join(["(?, ?)"] * len(keys)) or "(NULL, NULL)"})
            ORDER BY ed.best_price, p.sort_order, e.id""",
            *params, *[v for k in keys for v in (k["game_key"], k["edition_key"])],
        ) if keys else []
    else:
        total = fetch_one(f"{in_stock_editions} SELECT COUNT(*) AS total {joins} WHERE {filters}", *params)["total"]
        page_editions = fetch_all(
            f"""{in_stock_editions}
            SELECT {EDITION_CARD_COLUMNS}, g.image_url AS image
            {joins}
            WHERE {filters}
            ORDER BY {order_by}
            OFFSET ? ROWS FETCH NEXT ? ROWS ONLY""",
            *params, (page - 1) * per_page, per_page,
        )

    groups = []
    if page_editions:
        ids = [e["edition_id"] for e in page_editions]
        # Two steps on purpose (see TWO_STEPS): filter current_offers by id, not by a join
        offers = fetch_all(
            f"""
            SELECT {OFFER_COLUMNS}, o.release_date AS own_release_date
            FROM current_offers o JOIN stores s ON s.id = o.store_id
            WHERE o.is_active AND o.in_stock AND o.edition_id IN ({placeholders(ids)})
            ORDER BY o.price, o.store_product_id
            """,
            *ids,
        )
        used = used_summaries(ids)
        groups = mark_preorders([card_group(e, [o for o in offers if o["edition_id"] == e["edition_id"]],
                                            image=e["image"], used=used.get(e["edition_id"]))
                                 for e in page_editions])

    groups = mark_review_scores(mark_historical_lows(groups))
    if by_game and groups:
        groups = one_card_per_game(groups, page_editions, keys)
    return page_result(page, per_page, total, groups=groups)


def one_card_per_game(groups, page_editions, keys):
    """
    The page's edition groups as one card per game and edition (keys: the page's cards in order):
    its cheapest platform first (page_editions come cheapest first), the others in `alternatives`.
    """
    key_of = {e["edition_id"]: (e["game_key"], e["edition_key"]) for e in page_editions}
    by_key = {}
    for g in groups:
        by_key.setdefault(key_of[g["edition_id"]], []).append(g)
    cards = []
    for k in keys:
        found = by_key.get((k["game_key"], k["edition_key"]))
        if found:
            cards.append({**found[0], "alternatives": found[1:]})
    return cards


def game_exists(game_id):
    return fetch_one("SELECT 1 AS found FROM games WHERE id = ?", game_id) is not None


def get_price_history(game_id, days=90):
    """Price changes per offer over the last `days`, plus the price in effect at the start."""
    rows = fetch_all(
        """
        WITH window_start AS (SELECT utcnow() - make_interval(days => ?) AS since)
        SELECT sp.id AS offer_id, s.slug AS store, s.name AS store_name, sp.edition_id, e.name AS edition,
               sp.condition, ps.scraped_at AS date, ps.price, ps.in_stock
        FROM store_products sp
        JOIN stores s ON s.id = sp.store_id
        LEFT JOIN game_editions e ON e.id = sp.edition_id
        JOIN price_snapshots ps ON ps.store_product_id = sp.id
        CROSS JOIN window_start w
        WHERE sp.game_id = ?
          AND (ps.scraped_at >= w.since
               OR ps.id = (SELECT x.id FROM price_snapshots x
                           WHERE x.store_product_id = sp.id AND x.scraped_at < w.since
                           ORDER BY x.scraped_at DESC, x.id DESC LIMIT 1))
        ORDER BY sp.id, ps.scraped_at
        """,
        days, game_id,
    )

    offers = {}
    for r in rows:
        offer = offers.setdefault(r["offer_id"], {
            "offer_id": r["offer_id"], "store": r["store"], "store_name": r["store_name"],
            "edition_id": r["edition_id"], "edition": r["edition"],
            "condition": r["condition"], "history": [],
        })
        offer["history"].append({"date": r["date"], "price": r["price"], "in_stock": r["in_stock"]})

    return list(offers.values())
