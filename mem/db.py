"""SQLite access: open/create the schema, FTS helpers, meta table."""
import os
import sqlite3
from pathlib import Path

from mem import config

_SCHEMA = Path(__file__).resolve().parent / "schema.sql"
_FTS_TABLES = ("fts_raw", "fts_stmt", "fts_node")


class SchemaError(RuntimeError):
    pass


def _connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA secure_delete=ON")
    conn.execute("PRAGMA journal_mode=DELETE")
    return conn


def meta_get(conn, key):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def meta_set(conn, key, value):
    conn.execute("INSERT INTO meta(key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    conn.commit()


def _version_ok(conn) -> bool:
    try:
        return meta_get(conn, "schema_version") == str(config.SCHEMA_VERSION)
    except sqlite3.Error:
        return False


def _delete_files(path):
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            os.remove(str(path) + suffix)
        except FileNotFoundError:
            pass


def _self_check(conn):
    try:
        conn.execute("INSERT INTO fts_raw(stream_id, text) VALUES ('__check__', 'selfcheck probe')")
        hits = conn.execute("SELECT stream_id FROM fts_raw WHERE fts_raw MATCH ?",
                            (fts_query(["probe"]),)).fetchall()
        conn.execute("DELETE FROM fts_raw WHERE stream_id='__check__'")
        conn.commit()
    except sqlite3.Error as e:
        conn.rollback()
        raise SchemaError(f"FTS self-check failed: {e}") from e
    if hits != [("__check__",)]:
        raise SchemaError("FTS self-check found no hit")


def open(path) -> sqlite3.Connection:
    conn = _connect(path)
    if not _version_ok(conn):
        conn.close()
        _delete_files(path)
        conn = _connect(path)
        try:
            conn.executescript(_SCHEMA.read_text(encoding="utf-8"))
        except sqlite3.Error as e:
            raise SchemaError(f"schema creation failed: {e}") from e
        meta_set(conn, "schema_version", config.SCHEMA_VERSION)
    _self_check(conn)
    return conn


def reset(path):
    _delete_files(path)
    open(path).close()


def fts_query(words) -> str:
    out = []
    for w in words:
        for part in str(w).split():
            out.append('"' + part.replace('"', '""') + '"')
    return " OR ".join(out)


def fts_rebuild(conn):
    for t in _FTS_TABLES:
        conn.execute(f"INSERT INTO {t}({t}) VALUES ('rebuild')")
    conn.commit()
