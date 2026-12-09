"""
database/sample.py: invented stores, games and prices for test copies (user, 2026-12-09), on a
database of its own so the sample never meets the rows other tests make.
"""
import time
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
        for _ in range(40):
            try:
                admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
                break
            except psycopg.errors.InsufficientPrivilege:
                # an autovacuum worker after the bulk updates: this role can't end it, it ends by itself
                time.sleep(0.5)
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


def test_used_copies_cost_less_than_new(loaded):
    assert one(loaded, """
        SELECT COUNT(*) FROM current_offers u
        WHERE u.condition = 'used' AND u.price >= (SELECT MIN(n.price) FROM current_offers n
                                                   WHERE n.edition_id = u.edition_id AND n.condition = 'new')""") == 0


def test_a_kept_sample_moves_to_today(loaded):
    """A container restarted weeks later: the sample is moved forward instead of ageing (the
    stores out of date, pre-orders turned into releases), and a real store an update switched on
    is off again."""
    from database.sample import load_sample
    counts = """SELECT COUNT(*) FILTER (WHERE is_preorder AND release_date > CAST(utcnow() AS date)) AS preorders,
                       COUNT(*) FILTER (WHERE NOT is_preorder AND release_date BETWEEN CAST(utcnow() AS date) - 40
                                        AND CAST(utcnow() AS date)) AS recent
                FROM store_products"""
    before = tuple(loaded.execute(counts).fetchone())
    discounts = one(loaded, "SELECT COUNT(*) FROM current_offers WHERE is_discount")
    estimate = one(loaded, "SELECT MIN(id) FROM store_products WHERE is_preorder AND to_char(release_date, 'MM-DD') = '12-31'")
    real = one(loaded, "SELECT MIN(id) FROM stores WHERE slug NOT LIKE 'sample\\_%'")

    # 50 days go by: everything the sample wrote is 50 days older, the estimate is a 31/12 gone by
    loaded.execute("UPDATE scrape_runs SET started_at = started_at - interval '50 days', "
                   "finished_at = finished_at - interval '50 days'")
    loaded.execute("UPDATE price_snapshots SET scraped_at = scraped_at - interval '50 days'")
    loaded.execute("UPDATE store_products SET first_seen_at = first_seen_at - interval '50 days', "
                   "last_seen_at = last_seen_at - interval '50 days', release_date = release_date - 50")
    loaded.execute("UPDATE store_products SET release_date = make_date(CAST(extract(year FROM utcnow()) AS int) - 1, 12, 31) "
                   "WHERE id = ?", estimate)
    loaded.execute("UPDATE stores SET is_active = true WHERE id = ?", real)

    for _ in range(2):              # the second start finds it fresh and moves nothing
        assert load_sample(if_empty=True) is False
        assert 1.9 < one(loaded, "SELECT extract(epoch FROM utcnow() - MAX(finished_at)) / 3600 FROM scrape_runs") < 2.1
        assert tuple(loaded.execute(counts).fetchone()) == before
    assert one(loaded, "SELECT COUNT(*) FROM current_offers WHERE is_discount") == discounts
    assert one(loaded, "SELECT to_char(release_date, 'MM-DD') = '12-31' AND release_date > CAST(utcnow() AS date) "
                       "FROM store_products WHERE id = ?", estimate) is True
    assert one(loaded, "SELECT is_active FROM stores WHERE id = ?", real) is False


def test_a_real_database_is_not_moved(sample_db, cursor):
    from database.sample import load_sample
    load_sample(replace=True)
    # the same rows under stores that aren't the sample's: a scraped database
    cursor.execute("UPDATE stores SET slug = replace(slug, 'sample_', 'real_') WHERE slug LIKE 'sample\\_%'")
    cursor.execute("UPDATE scrape_runs SET finished_at = finished_at - interval '50 days'")
    cursor.execute("UPDATE stores SET is_active = true")
    try:
        assert load_sample(if_empty=True) is False
        assert one(cursor, "SELECT utcnow() - MAX(finished_at) > interval '50 days' FROM scrape_runs") is True
        assert one(cursor, "SELECT bool_and(is_active) FROM stores") is True
    finally:
        cursor.execute("UPDATE stores SET slug = replace(slug, 'real_', 'sample_') WHERE slug LIKE 'real\\_%'")


@pytest.mark.parametrize("flag, loads", [("1", True), ("0", False), (None, False)])
def test_start_loads_the_sample_only_when_asked(tmp_path, flag, loads):
    """docker/start.sh with stand-ins for python and waitress-serve: the sample only where the
    compose file asks for it (SAMPLE_DATA=1); never on the real site."""
    import os
    import shutil
    import subprocess
    from pathlib import Path

    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no sh to run docker/start.sh")
    root = Path(__file__).resolve().parents[1]
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    for name in ("python", "waitress-serve"):
        stand_in = bin_dir / name
        stand_in.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log.as_posix()}"\n', newline="\n")
        stand_in.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "SAMPLE_DATA"}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", DEMO_FILE=(tmp_path / "none.json.gz").as_posix())
    if flag is not None:
        env["SAMPLE_DATA"] = flag

    subprocess.run([sh, "docker/start.sh"], cwd=root, env=env, check=True, timeout=30)
    calls = log.read_text().splitlines()
    assert calls[0] == "python -m database.setup --wait 120"
    assert ("python -m database.sample --if-empty" in calls) is loads
    assert calls[-1].startswith("waitress-serve ")


def test_the_real_site_never_loads_the_sample():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    test_copy = (root / "docker-compose.yml").read_text(encoding="utf-8")
    production = (root / "docker-compose.production.yml").read_text(encoding="utf-8")
    web = production.split("\n  web:\n")[1].split("\n  scheduler:\n")[0]
    assert 'SAMPLE_DATA: "1"' in test_copy
    assert 'SAMPLE_DATA: "0"' in web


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
