"""The Steam and PSN imports are gone (user, 2026-11-27; ADR 0016), on a throwaway database."""
from helpers import HEADERS, sign_up


def test_the_import_endpoints_are_gone(market):
    client = market["client"]
    sign_up(client, "no_imports")
    for path in ("/api/collection/steam", "/api/collection/psn"):
        assert client.get(path).status_code == 404
        assert client.post(path, json={}, headers=HEADERS).status_code == 404


def test_taking_a_game_out_answers_only_ok(market):
    client = market["client"]
    sign_up(client, "taker")
    item = client.post("/api/collection", json={"edition_id": market["edition"], "kind": "owned", "format": "digital"},
                       headers=HEADERS).get_json()["id"]
    assert client.delete(f"/api/collection/{item}", headers=HEADERS).get_json() == {"ok": True}


def test_the_export_has_no_import_ids(market):
    client = market["client"]
    sign_up(client, "exporter")
    data = client.get("/api/auth/export").get_json()
    assert not {"steam_skipped_apps", "psn_skipped_lists"} & set(data)
    assert not {"steam_id", "steam_imported_at", "psn_online_id", "psn_imported_at"} & set(data["account"])


def test_the_import_tables_and_columns_are_dropped(market):
    c = market["db"]
    assert tuple(c.execute("SELECT to_regclass('steam_skips') AS steam, to_regclass('psn_skips') AS psn").fetchone()) \
           == (None, None)
    columns = {r[0] for r in c.execute("SELECT table_name || '.' || column_name FROM information_schema.columns "
                                       "WHERE table_name IN ('users', 'collection_items')").fetchall()}
    assert not {"users.steam_id", "users.steam_imported_at", "users.psn_account_id", "users.psn_online_id",
                "users.psn_imported_at", "collection_items.psn_id"} & columns
