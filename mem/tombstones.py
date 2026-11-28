"""Tombstones: a separate SQLite file holding forgotten terms (D10)."""
import json
import sqlite3

_DDL = """CREATE TABLE IF NOT EXISTS tombstones (
  id INTEGER PRIMARY KEY,
  request_stream_id TEXT NOT NULL,
  target_stream_ids TEXT NOT NULL,
  date TEXT NOT NULL,
  name_terms TEXT NOT NULL,
  word_terms TEXT NOT NULL
)"""


def open(path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute(_DDL)
    conn.commit()
    return conn


def add(conn, request_id, target_ids, date, name_terms, word_terms) -> None:
    conn.execute(
        "INSERT INTO tombstones(request_stream_id, target_stream_ids, date, name_terms, word_terms) "
        "VALUES (?,?,?,?,?)",
        (request_id, json.dumps(list(target_ids)), date,
         json.dumps(list(name_terms), ensure_ascii=False),
         json.dumps(list(word_terms), ensure_ascii=False)))
    conn.commit()


def _union(conn, col: str) -> list[str]:
    out: list[str] = []
    for (raw,) in conn.execute(f"SELECT {col} FROM tombstones ORDER BY id"):
        for t in json.loads(raw):
            if t not in out:
                out.append(t)
    return out


def terms(conn) -> tuple[list[str], list[str]]:
    return _union(conn, "name_terms"), _union(conn, "word_terms")


def targets(conn) -> list[str]:
    return _union(conn, "target_stream_ids")
