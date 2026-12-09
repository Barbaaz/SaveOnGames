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
