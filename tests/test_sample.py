"""
database/sample.py: invented stores, games and prices for test copies (user, 2026-12-09), on a
database of its own so the sample never meets the rows other tests make.
"""
import uuid

import pytest

from core.editions import key_of_edition_name, parse_title


@pytest.fixture(scope="module")
def sample_db():
    import psycopg

    import db
    from app.config import DB_CONNECTION_STRING
    from database.setup import connect_server, setup, with_database

    name = f"project10794_sample_{uuid.uuid4().hex[:8]}"
    url = with_database(DB_CONNECTION_STRING, name)
    try:
        admin = connect_server(DB_CONNECTION_STRING)
    except psycopg.OperationalError as e:
        pytest.skip(f"PostgreSQL not available: {e}")
    setup(url)
    before = db.DB_CONNECTION_STRING
    db.DB_CONNECTION_STRING = url
    try:
        yield url
    finally:
        db.DB_CONNECTION_STRING = before
        for cache in (db._engines, db._pools):
            pooled = cache.pop(url, None)
            if pooled is not None:
                pooled.dispose() if hasattr(pooled, "dispose") else pooled.close()
        admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
        admin.close()


@pytest.fixture
def cursor(sample_db):
    from db import connect
    conn = connect(sample_db, autocommit=True)
    yield conn.cursor()
    conn.close()


@pytest.fixture
def loaded(sample_db, cursor):
    from database.sample import load_sample
    assert load_sample(replace=True) is True
    yield cursor


def one(cursor, sql, *params):
    return cursor.execute(sql, *params).fetchone()[0]


def test_refuses_a_database_with_games(sample_db, cursor):
    from database.sample import SampleRefused, load_sample
    load_sample(replace=True)
    cursor.execute("DELETE FROM price_snapshots; DELETE FROM scrape_runs; DELETE FROM store_products; "
                   "DELETE FROM game_editions; DELETE FROM games")
    ps5 = one(cursor, "SELECT id FROM platforms WHERE code = 'PS5'")
    cursor.execute("INSERT INTO games (platform_id, title, normalized_title) VALUES (?, 'Teste', 'teste')", ps5)

    with pytest.raises(SampleRefused):
        load_sample()
    assert load_sample(if_empty=True) is False
    assert one(cursor, "SELECT COUNT(*) FROM games") == 1          # nothing touched
    cursor.execute("DELETE FROM games")


def test_loads_the_catalogue(loaded):
    from database.sample import STORES
    active = [r[0] for r in loaded.execute("SELECT slug FROM stores WHERE is_active ORDER BY slug").fetchall()]
    assert active == sorted(slug for slug, _ in STORES)            # the real stores are switched off
    assert len(STORES) == 5
    assert one(loaded, "SELECT COUNT(*) FROM games WHERE kind = 'game'") >= 60
    assert one(loaded, "SELECT COUNT(*) FROM games WHERE kind = 'console'") >= 6
    assert one(loaded, "SELECT COUNT(*) FROM games g WHERE NOT EXISTS "
                       "(SELECT 1 FROM game_editions e WHERE e.game_id = g.id AND e.edition_key = '')") == 0
    assert one(loaded, "SELECT COUNT(*) FROM game_editions WHERE edition_key IN ('deluxe', 'collectors')") >= 5


def test_titles_follow_the_title_rules(loaded):
    for title, key in loaded.execute("SELECT title, normalized_title FROM games WHERE kind = 'game'").fetchall():
        assert key == parse_title(title).game_key, title
    for name, key in loaded.execute("SELECT name, edition_key FROM game_editions").fetchall():
        assert key == key_of_edition_name(name), name


def test_covers_fit_the_column(loaded):
    urls = [r[0] for r in loaded.execute("SELECT image_url FROM games").fetchall()]
    assert urls and all(u.startswith("data:image/svg+xml,") and len(u) <= 1000 for u in urls)


def test_same_data_every_time(sample_db, cursor):
    from database.sample import load_sample
    query = ("SELECT g.title, p.code FROM games g JOIN platforms p ON p.id = g.platform_id "
             "ORDER BY g.title, p.code")
    load_sample(replace=True)
    first = [tuple(r) for r in cursor.execute(query).fetchall()]
    load_sample(replace=True)
    assert [tuple(r) for r in cursor.execute(query).fetchall()] == first


def test_offers_and_history(loaded):
    per_edition = loaded.execute("""
        SELECT e.id, COUNT(DISTINCT sp.store_id) AS stores
        FROM game_editions e JOIN games g ON g.id = e.game_id
        LEFT JOIN store_products sp ON sp.edition_id = e.id AND sp.condition = 'new' AND sp.is_active
        WHERE g.kind = 'game' AND e.edition_key = '' GROUP BY e.id""").fetchall()
    assert per_edition and all(2 <= r.stores <= 5 for r in per_edition)
    assert one(loaded, "SELECT COUNT(*) FROM store_products WHERE condition = 'used'") >= 10
    assert one(loaded, "SELECT COUNT(*) FROM current_offers WHERE NOT in_stock") >= 5
    assert one(loaded, "SELECT MIN(scraped_at) <= utcnow() - interval '44 days' FROM price_snapshots") is True
    assert one(loaded, "SELECT COUNT(*) FROM store_products WHERE url NOT LIKE 'https://sample-%.example/%'") == 0


def test_real_and_claimed_discounts(loaded):
    assert one(loaded, "SELECT COUNT(*) FROM current_offers WHERE is_discount") >= 5
    # the store crosses a price out, our history doesn't back it: not a discount
    assert one(loaded, "SELECT COUNT(*) FROM current_offers WHERE store_claimed_old_price > price "
                       "AND NOT is_discount") >= 3


def test_restocked_and_historical_lows(loaded):
    assert one(loaded, """
        SELECT COUNT(*) FROM (
            SELECT store_product_id, in_stock, scraped_at,
                   LAG(in_stock) OVER (PARTITION BY store_product_id ORDER BY scraped_at, id) AS before
            FROM price_snapshots) s
        WHERE before = false AND in_stock AND scraped_at >= utcnow() - interval '14 days'""") >= 1
    # the edition's best new price in stock now is the lowest it ever had, and that store asked more before
    assert one(loaded, """
        SELECT COUNT(*) FROM (
            SELECT o.edition_id, MIN(o.price) AS now_price
            FROM current_offers o
            WHERE o.is_active AND o.in_stock AND o.condition = 'new' GROUP BY o.edition_id) b
        WHERE b.now_price <= (SELECT MIN(ps.price) FROM price_snapshots ps
                              JOIN store_products sp ON sp.id = ps.store_product_id
                              WHERE sp.edition_id = b.edition_id AND sp.condition = 'new')
          AND EXISTS (SELECT 1 FROM current_offers o JOIN price_snapshots ps ON ps.store_product_id = o.store_product_id
                      WHERE o.edition_id = b.edition_id AND o.price = b.now_price AND ps.price > o.price)""") >= 3


def test_preorders_and_recent_releases(loaded):
    upcoming = loaded.execute("""SELECT DISTINCT game_id, release_date FROM store_products
                                 WHERE is_preorder AND release_date > CAST(utcnow() AS date)""").fetchall()
    assert len({r.game_id for r in upcoming}) >= 8
    assert any(r.release_date.month == 12 and r.release_date.day == 31 for r in upcoming)
    assert one(loaded, """
        SELECT COUNT(DISTINCT o.game_id) FROM current_offers o
        WHERE o.condition = 'new' AND o.in_stock AND NOT o.is_preorder
          AND o.release_date BETWEEN CAST(utcnow() AS date) - 40 AND CAST(utcnow() AS date)""") >= 5


def test_store_runs_are_fresh(loaded):
    from database.sample import STORES
    fresh = [r[0] for r in loaded.execute("""
        SELECT s.slug FROM stores s WHERE EXISTS (SELECT 1 FROM scrape_runs r WHERE r.store_id = s.id
               AND r.status = 'success' AND r.finished_at >= utcnow() - interval '6 hours')
        ORDER BY s.slug""").fetchall()]
    assert fresh == sorted(slug for slug, _ in STORES)


def test_demo_market_works_on_it(loaded, tmp_path, monkeypatch):
    from app.services import photo_storage
    from database import demo_market
    from database.sample import SampleRefused, load_sample

    monkeypatch.setattr(photo_storage.storage, "root", tmp_path)
    demo_market.add()
    try:
        assert one(loaded, "SELECT COUNT(*) FROM user_listings") == demo_market.LISTINGS
        with pytest.raises(SampleRefused):
            load_sample(replace=True)
    finally:
        demo_market.remove()
