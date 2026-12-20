from app.services.common import (
    CARD_KEY, LATEST_PRICE, OFFER_COLUMNS, better_title, cached, card_cover, card_name, edition_en, page_result, same_card,
    title_en,
)
from app.services.review_service import mark_review_scores
from app.services.tag_service import mark_historical_lows
from db import fetch_all, fetch_one, placeholders


def attach_store_offers(items):
    """
    Give each featured item an `offers` list: its own offer plus the other stores' current
    offers for the same edition (new, in stock), cheapest first, so the card shows them all.
    """
    if not items:
        return items

    edition_ids = list({i["edition_id"] for i in items})
    others = fetch_all(
        f"""
        SELECT sp.id AS offer_id, sp.edition_id, s.slug AS store, s.name AS store_name, sp.condition,
               last.price, true AS in_stock, sp.is_preorder, sp.url, sp.image_url AS image
        FROM store_products sp
        JOIN stores s ON s.id = sp.store_id
        {LATEST_PRICE}
        WHERE sp.edition_id IN ({placeholders(edition_ids)}) AND sp.is_active AND sp.condition = 'new' AND last.in_stock
        ORDER BY last.price, sp.id
        """,
        *edition_ids,
    )

    for item in items:
        # the card's name in both languages ("Title — Edition")
        item["name"] = card_name(better_title(item), item["edition_key"], item["edition"])
        item["name_en"] = card_name(title_en(item), item["edition_key"], edition_en(item["edition"]))
        own = {k: item[k] for k in ("offer_id", "store", "store_name", "condition", "price", "in_stock",
                                    "is_preorder", "url", "image") if k in item}
        own.update(was_price=item.get("was_price"), discount_percent=item.get("discount_percent"))
        item["offers"] = [own] + [o for o in others
                                  if o["edition_id"] == item["edition_id"] and o["offer_id"] != item["offer_id"]]
        item["cover"] = card_cover(item, item["offers"])
    return mark_review_scores(mark_historical_lows(items))


def platform_filter(platforms: list[str] | None) -> tuple[str, list[str]]:
    """SQL and parameters keeping the chosen platforms (`p`: the platforms table); none chosen: every one."""
    if not platforms:
        return "TRUE", []
    return f"p.code IN ({placeholders(platforms)})", list(platforms)


def featured_discounts(limit: int = 12, min_percent: int = 10, platforms: list[str] | None = None) -> list[dict]:
    """
    Front page: the biggest real discounts, one offer per game edition (the cheapest),
    new copies in stock only, optionally for some platforms (so a filtered list still has
    `limit` games; several at once, user 2026-12-20). Cached for a few minutes, per set of platforms.
    """
    def compute():
        rows = _featured_discounts(limit, min_percent, platforms)
        for r in rows:
            r["same"] = same_card(r)          # the same game's discount on another platform: one card
        return attach_store_offers(rows)
    return cached(("featured", limit, min_percent, tuple(sorted(platforms or []))), compute)


def _featured_discounts(limit: int, min_percent: int, platforms: list[str] | None) -> list[dict]:
    on_platforms, platform_params = platform_filter(platforms)
    return fetch_all(
        f"""
        WITH ranked AS (
            SELECT o.*, ROW_NUMBER() OVER (PARTITION BY o.edition_id ORDER BY o.price, o.discount_percent DESC, o.store_product_id) AS rn
            FROM current_offers o
            WHERE o.is_discount AND o.is_active AND o.in_stock
              AND o.condition = 'new' AND o.discount_percent >= ?
        )
        SELECT g.title, g.title_en, g.cover_image_id, p.code AS platform, p.name AS platform_name,
               e.name AS edition, e.edition_key, {CARD_KEY} AS card_key, {OFFER_COLUMNS}
        FROM ranked o
        JOIN stores s ON s.id = o.store_id
        JOIN games g ON g.id = o.game_id
        JOIN platforms p ON p.id = g.platform_id
        JOIN game_editions e ON e.id = o.edition_id
        WHERE o.rn = 1 AND {on_platforms} AND g.kind = 'game'
        ORDER BY o.discount_percent DESC, o.price, o.store_product_id
        LIMIT {int(limit)}
        """,
        min_percent, *platform_params,
    )


def best_store_deals(limit: int = 12, min_percent: int = 15, max_percent: int = 60,
                     platforms: list[str] | None = None) -> list[dict]:
    """
    Front page while there are no real discounts yet: editions where the cheapest store is
    clearly cheaper than the next cheapest store, same day, new copies in stock.
    Not a discount claim, a comparison between stores ("-25% vs outras lojas").
    Gaps above max_percent are left out: they're more often two different products matched
    together than a real bargain.
    """
    return cached(("deals", limit, min_percent, max_percent, tuple(sorted(platforms or []))),
                  lambda: attach_store_offers(_best_store_deals(limit, min_percent, max_percent, platforms)))


def _best_store_deals(limit: int, min_percent: int, max_percent: int, platforms: list[str] | None) -> list[dict]:
    on_platforms, platform_params = platform_filter(platforms)
    return fetch_all(
        f"""
        WITH offers AS (
            SELECT sp.id AS offer_id, sp.edition_id, sp.store_id, last.price
            FROM store_products sp {LATEST_PRICE}
            WHERE sp.is_active AND sp.condition = 'new' AND last.in_stock AND sp.edition_id IS NOT NULL
        ),
        -- the cheapest offer of each store, then the stores ranked by price
        per_store AS (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY edition_id, store_id ORDER BY price, offer_id) AS store_rn
            FROM offers
        ),
        -- the next store's price is the next row (LEAD): a join of the list with itself took 1.6 s (the planner
        -- guessed a row or two and compared every pair, 2026-10-15)
        ranked AS (
            SELECT *, ROW_NUMBER() OVER w AS rn, LEAD(price) OVER w AS next_price, LEAD(store_id) OVER w AS next_store_id
            FROM per_store WHERE store_rn = 1
            WINDOW w AS (PARTITION BY edition_id ORDER BY price, offer_id)
        ),
        gaps AS (
            SELECT offer_id, edition_id, price, next_price, next_store_id,
                   CAST(ROUND(100.0 * (next_price - price) / next_price, 0) AS integer) AS savings_percent
            FROM ranked
            WHERE rn = 1 AND next_price IS NOT NULL
        ),
        -- one deal per game (its platforms and editions compete), the most money saved first: a
        -- percentage sort put the same -60% on every card (the gaps are capped at max_percent)
        picked AS (
            SELECT gap.*,
                   ROW_NUMBER() OVER (PARTITION BY {CARD_KEY}
                                      ORDER BY gap.next_price - gap.price DESC, gap.offer_id) AS game_rn
            FROM gaps gap
            JOIN store_products sp ON sp.id = gap.offer_id
            JOIN games g ON g.id = sp.game_id
            JOIN platforms p ON p.id = g.platform_id
            WHERE gap.savings_percent BETWEEN ? AND ? AND {on_platforms} AND g.kind = 'game'
        )
        SELECT g.title, g.title_en, g.cover_image_id, p.code AS platform, p.name AS platform_name, e.name AS edition, e.edition_key,
               sp.id AS offer_id, sp.game_id, sp.edition_id, s.slug AS store, s.name AS store_name,
               sp.condition, gap.price, true AS in_stock, sp.is_preorder, sp.url,
               sp.image_url AS image, sp.external_name,
               gap.next_price, ns.slug AS next_store, gap.savings_percent, gap.next_price - gap.price AS savings
        FROM picked gap
        JOIN store_products sp ON sp.id = gap.offer_id
        JOIN stores s ON s.id = sp.store_id
        JOIN stores ns ON ns.id = gap.next_store_id
        JOIN games g ON g.id = sp.game_id
        JOIN platforms p ON p.id = g.platform_id
        JOIN game_editions e ON e.id = sp.edition_id
        WHERE gap.game_rn = 1
        ORDER BY savings DESC, gap.savings_percent DESC, gap.offer_id
        LIMIT {int(limit)}
        """,
        min_percent, max_percent, *platform_params,
    )


def list_discounts(platform=None, min_percent=0, page=1, per_page=20):
    """Offers that are really on sale (see current_offers in database/views.sql), biggest first."""
    where = ["o.is_discount", "o.is_active", "o.in_stock", "o.discount_percent >= ?", "g.kind = 'game'"]
    params = [min_percent]

    if platform:
        where.append("p.code = ?")
        params.append(platform)

    sql_from = f"""
        FROM current_offers o
        JOIN stores s ON s.id = o.store_id
        JOIN games g ON g.id = o.game_id
        JOIN platforms p ON p.id = g.platform_id
        JOIN game_editions e ON e.id = o.edition_id
        WHERE {" AND ".join(where)}
    """

    total = fetch_one(f"SELECT COUNT(*) AS total {sql_from}", *params)["total"]
    offers = fetch_all(
        f"""
        SELECT g.title, p.code AS platform, e.name AS edition, {OFFER_COLUMNS}
        {sql_from}
        ORDER BY o.discount_percent DESC, o.price, o.store_product_id
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """,
        *params, (page - 1) * per_page, per_page,
    )

    return page_result(page, per_page, total, offers=offers)
