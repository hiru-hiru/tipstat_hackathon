"""Fixtures shared by the forget and leak-scan tests (loaded with pytest_plugins)."""
import json

import pytest

from mem import db, nodes, statements, tombstones
from mem.types import Statement

TS = "2026-11-05T11:00:00+05:30"


@pytest.fixture
def conn(tmp_db):
    c = db.open(tmp_db["DB_PATH"])
    yield c
    c.close()


@pytest.fixture
def tomb(tmp_db):
    c = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    yield c
    c.close()


def seed(conn, msgs):
    """msgs: [{id, text, seq, stmts: [(node_key, relation, value)]}]. Stores raw rows and statements."""
    for i, m in enumerate(msgs, start=1):
        seq = m.get("seq", i)
        conn.execute(
            "INSERT INTO raw_messages(stream_id, seq, ts, type, source, author, text, envelope) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (m["id"], seq, TS, "chat", None, "user:self", m["text"], json.dumps({})))
        conn.execute("INSERT INTO fts_raw(stream_id, text) VALUES (?,?)", (m["id"], m["text"]))
        conn.commit()
        for key, rel, value in m.get("stmts", []):
            nid = nodes.find_or_create(conn, "item", key, key)
            statements.insert_statement(conn, Statement(
                None, m["id"], m["id"], "user:self", nid, rel, value, TS, "actual", "pos",
                None, 0, None, value or "", TS, seq))
