import sqlite3, pytest
from mem import db
from mem.config import SCHEMA_VERSION

def test_open_sets_required_pragmas(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"

def test_schema_version_is_stored(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    assert db.meta_get(conn, "schema_version") == str(SCHEMA_VERSION)

def test_schema_version_mismatch_recreates_database(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    db.meta_set(conn, "schema_version", "0")
    conn.execute("INSERT INTO raw_messages VALUES ('m001',1,'2026-11-03T09:00:00+05:30','chat',NULL,'user','x','{}')")
    conn.commit(); conn.close()
    conn = db.open(tmp_db["DB_PATH"])
    assert conn.execute("SELECT COUNT(*) FROM raw_messages").fetchone()[0] == 0

def test_fts_self_check_finds_inserted_word(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    conn.execute("INSERT INTO fts_raw(stream_id, text) VALUES ('m014', 'Coffee with Priya')")
    hits = conn.execute("SELECT stream_id FROM fts_raw WHERE fts_raw MATCH ?", (db.fts_query(["coffee"]),)).fetchall()
    assert hits == [("m014",)]

def test_fts_query_quotes_each_word_and_joins_with_or():
    assert db.fts_query(["meet up", "coffee"]) == '"meet" OR "up" OR "coffee"'

def test_fts_query_escapes_double_quotes():
    assert db.fts_query(['say "hi"']) == '"say" OR """hi"""'

def test_reset_recreates_empty_database(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    conn.execute("INSERT INTO raw_messages VALUES ('m001',1,'2026-11-03T09:00:00+05:30','chat',NULL,'user','x','{}')")
    conn.commit()
    db.reset(tmp_db["DB_PATH"])
    conn = db.open(tmp_db["DB_PATH"])
    assert conn.execute("SELECT COUNT(*) FROM raw_messages").fetchone()[0] == 0
