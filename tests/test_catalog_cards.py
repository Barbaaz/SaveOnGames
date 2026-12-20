"""One card per game across platforms (game_service.catalog) and one deal per game (best_store_deals)."""
import pytest

from app.services import common, game_service, price_service

# (title key, platform) → {store slug: price}; every offer new and in stock
GAMES = {
    ("shared game", "PS5"):    {"mega-mania": 30.00, "cstech": 50.00},
    ("shared game", "Switch"): {"mega-mania": 25.00, "cstech": 60.00},
    ("solo game", "PS5"):      {"press_start": 45.00},
    ("big saver", "PS5"):      {"mega-mania": 100.00, "cstech": 150.00},
}


@pytest.fixture
def catalogue(app_on_test_db):
    common.clear_cache()
    c = app_on_test_db.conn.cursor()
    for (key, platform), offers in GAMES.items():
        platform_id = c.execute("SELECT id FROM platforms WHERE code = ?", platform).fetchone()[0]
        game_id = c.execute("INSERT INTO games (platform_id, title, normalized_title) VALUES (?, ?, ?) RETURNING id",
                            platform_id, key.title(), key).fetchone()[0]
        edition_id = c.execute("INSERT INTO game_editions (game_id, edition_key, name) VALUES (?, '', 'Standard') RETURNING id",
                               game_id).fetchone()[0]
        for slug, price in offers.items():
            sp_id = c.execute(
                "INSERT INTO store_products (store_id, game_id, edition_id, platform_id, url, external_name) "
                "SELECT id, ?, ?, ?, ?, ? FROM stores WHERE slug = ? RETURNING id",
                game_id, edition_id, platform_id, f"https://example.test/{slug}/{key}/{platform}", key, slug).fetchone()[0]
            c.execute("INSERT INTO price_snapshots (store_product_id, price, in_stock) VALUES (?, ?, true)", sp_id, price)
    yield
    for table in ("price_snapshots", "store_products", "game_editions", "games"):
        c.execute(f"DELETE FROM {table}")
    common.clear_cache()


def test_a_game_on_several_platforms_is_one_card(catalogue):
    page = game_service.catalog()
    assert page["total"] == 3                                    # shared (2 platforms), solo, big saver
    cards = {g["name"]: g for g in page["groups"]}
    shared = cards["Shared Game"]
    assert shared["console"] == "Switch"                         # the cheapest platform first
    assert [a["console"] for a in shared["alternatives"]] == ["PS5"]
    assert shared["alternatives"][0]["offers"][0]["price"] == 30.0
    assert cards["Solo Game"]["alternatives"] == []
    # cheapest first across cards, by the card's lowest price
    assert [g["name"] for g in game_service.catalog(sort="price_asc")["groups"]] == ["Shared Game", "Solo Game", "Big Saver"]


def test_with_a_platform_each_platform_is_its_own_card(catalogue):
    page = game_service.catalog(platforms=["PS5"])
    assert page["total"] == 3
    assert sorted(g["name"] for g in page["groups"]) == ["Big Saver", "Shared Game", "Solo Game"]
    assert all("alternatives" not in g for g in page["groups"])


def test_with_several_platforms_one_card_per_game_on_those_only(catalogue):
    """User, 2026-12-20: several platforms at once, one card per game with only the chosen ones."""
    cards = lambda platforms: {g["name"]: g for g in game_service.catalog(platforms=platforms)["groups"]}
    shared = cards(["PS5", "Switch"])["Shared Game"]
    assert (shared["console"], [a["console"] for a in shared["alternatives"]]) == ("Switch", ["PS5"])
    assert game_service.catalog(platforms=["PS5", "Switch"])["total"] == 3
    shared = cards(["PS5", "PC"])["Shared Game"]
    assert (shared["console"], shared["alternatives"]) == ("PS5", [])
    assert game_service.catalog(platforms=["Switch", "PC"])["total"] == 1


def test_the_catalogue_reads_a_list_of_platforms(catalogue, web_client):
    get = lambda query: web_client.get(f"/api/games/catalog?{query}")
    assert get("platform=PS5,Switch").get_json()["total"] == 3
    one = get("platform=PS5").get_json()                                   # old links, the home page
    assert one["total"] == 3 and all("alternatives" not in g for g in one["groups"])
    assert all("alternatives" not in g for g in get("platform=Switch,,Switch ").get_json()["groups"])
    assert get("platform=PS5,Nope").get_json()["total"] == 3
    too_many = get("platform=" + ",".join(f"X{i}" for i in range(25)) + ",PS5")
    assert too_many.status_code == 200 and too_many.get_json()["total"] == 0   # PS5 is the 26th


def test_one_deal_per_game_most_money_saved_first(catalogue):
    deals = price_service.best_store_deals(limit=50)
    assert [(d["title"], d["platform"], d["savings"]) for d in deals] == [
        ("Big Saver", "PS5", 50.0),          # 33%, but 50 € saved
        ("Shared Game", "Switch", 35.0),     # its PS5 gap (20 €) left out: one deal per game
    ]


def test_a_game_named_differently_on_another_platform_joins_its_card(catalogue, app_on_test_db):
    """games.card_key (pipeline/card_keys.py): "Solo Game" on PS5 is "shared game" under another name."""
    app_on_test_db.conn.cursor().execute("UPDATE games SET card_key = 'shared game' WHERE normalized_title = 'solo game'")
    page = game_service.catalog()
    assert page["total"] == 2
    shared = {g["name"]: g for g in page["groups"]}["Shared Game"]
    assert sorted(a["name"] for a in shared["alternatives"]) == ["Shared Game", "Solo Game"]


def test_consoles_on_other_platforms_never_share_a_card(app_on_test_db):
    """A console's key leaves its platform out: a Switch 2 and a PS5 "Edição Standard" are both
    console:standard, and their card showed the PS5 chip on a Nintendo (user, 2026-12-09). The
    platform is part of the product: every list keeps them apart."""
    common.clear_cache()
    c = app_on_test_db.conn.cursor()
    for platform, price in (("PS5", 549.99), ("Switch2", 469.99)):
        platform_id = c.execute("SELECT id FROM platforms WHERE code = ?", platform).fetchone()[0]
        game_id = c.execute("INSERT INTO games (platform_id, title, normalized_title, kind) "
                            "VALUES (?, ?, 'console:standard', 'console') RETURNING id",
                            platform_id, f"Consola {platform}").fetchone()[0]
        edition_id = c.execute("INSERT INTO game_editions (game_id, edition_key, name) VALUES (?, '', 'Standard') "
                               "RETURNING id", game_id).fetchone()[0]
        sp_id = c.execute(
            "INSERT INTO store_products (store_id, game_id, edition_id, platform_id, url, external_name, kind) "
            "SELECT id, ?, ?, ?, ?, ?, 'console' FROM stores WHERE slug = 'mega-mania' RETURNING id",
            game_id, edition_id, platform_id, f"https://example.test/console/{platform}", f"Consola {platform}").fetchone()[0]
        c.execute("INSERT INTO price_snapshots (store_product_id, price, in_stock) VALUES (?, ?, true)", sp_id, price)
    try:
        page = game_service.catalog(kind="hardware")
        assert page["total"] == 2
        assert sorted(g["console"] for g in page["groups"]) == ["PS5", "Switch2"]
        assert all(g["alternatives"] == [] for g in page["groups"])
        assert [g["platforms"] for g in game_service.suggest("consola")] in ([["PS5"], ["Switch2"]], [["Switch2"], ["PS5"]], [])
    finally:
        for table in ("price_snapshots", "store_products", "game_editions", "games"):
            c.execute(f"DELETE FROM {table}")
        common.clear_cache()
