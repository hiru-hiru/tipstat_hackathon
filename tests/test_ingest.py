import json

import pytest

from mem import ingest, nodes, tombstones
from mem.tokens import estimate_messages
from mem.types import HandleInfo
from tests.fakes import FakeLLM

pytest_plugins = ["tests.forget_fixtures"]

INFO = HandleInfo("@hiru", None, 330)
EMPTY = '{"useful": false, "is_forget": false, "statements": []}'


def chat(i, text):
    return {"id": f"m{i:03d}", "ts": "2026-11-03T19:50:00+05:30", "type": "chat",
            "turns": [{"role": "user", "content": text}, {"role": "assistant", "content": "Noted."}]}


def stmt(**kw):
    base = {"turn": "turn:0", "node_ref": "new", "node_name": "Dentist", "node_kind": "event",
            "relation": "at_time", "value": "2026-11-06T18:00", "effective_text": None,
            "modality": "actual", "polarity": "pos", "user_quote": "Friday 6 November at 6 pm",
            "importance": 2, "keywords": ["dentist"], "context_node_ref": None, "rule": None}
    base.update(kw)
    return base


def reply(*stmts, is_forget=False):
    return json.dumps({"useful": True, "is_forget": is_forget, "statements": list(stmts)})


def test_skip_route_makes_no_call(tmp_db, conn):
    llm = FakeLLM({})
    ingest.message(conn, None, chat(1, "ok thanks"), INFO, llm)
    assert llm.calls == []
    assert conn.execute("SELECT COUNT(*) FROM raw_messages WHERE stream_id='m001'").fetchone()[0] == 1


def test_model_failure_keeps_raw_and_logs_once(tmp_db, conn):
    llm = FakeLLM({"extract": [TimeoutError()]})
    ingest.message(conn, None, chat(2, "The dentist moved to Friday 6 November at 6 pm"), INFO, llm)
    assert conn.execute("SELECT COUNT(*) FROM raw_messages WHERE stream_id='m002'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM fts_raw WHERE stream_id='m002'").fetchone()[0] == 1
    assert len(llm.calls) == 1                         # not retried
    assert (tmp_db["LOG_DIR"] + "/errors.jsonl") and open(tmp_db["LOG_DIR"] + "/errors.jsonl").read().count("\n") == 1


def test_bad_timestamp_stores_raw_and_logs(tmp_db, conn):
    m = chat(3, "Dinner at 8 with Priya on Saturday")
    m["ts"] = "2026-11-03T19:50:00"
    llm = FakeLLM({})
    ingest.message(conn, None, m, INFO, llm)
    assert conn.execute("SELECT COUNT(*) FROM raw_messages WHERE stream_id='m003'").fetchone()[0] == 1
    assert "ts_parse" in open(tmp_db["LOG_DIR"] + "/errors.jsonl").read()
    assert llm.calls == []


def test_non_ascii_long_message_splits_under_cap(tmp_db, conn):
    text = "नमस्ते " * 3000
    llm = FakeLLM({"extract": [EMPTY] * 2})
    ingest.message(conn, None, chat(4, text), INFO, llm)
    assert len(llm.calls) == 2
    assert all(estimate_messages(msgs) <= 5000 for _, msgs in llm.calls)
    assert '"truncated": true' in open(tmp_db["LOG_DIR"] + "/ingest.jsonl").read()


def test_statements_are_written_and_rebuilt(tmp_db, conn):
    ingest.message(conn, None, chat(5, "The clinic moved it to Friday 6 November at 6 pm"), INFO,
                   FakeLLM({"extract": [reply(stmt())]}))
    row = conn.execute("SELECT author, seq, stream_id, subject_node FROM statements WHERE stream_id='m005'").fetchone()
    assert row[0] == "user:self" and row[2] == "m005" and row[3] > 0
    assert row[1] == conn.execute("SELECT seq FROM raw_messages WHERE stream_id='m005'").fetchone()[0]
    node = conn.execute("SELECT kind, display_name FROM nodes WHERE id=?", (row[3],)).fetchone()
    assert node == ("event", "Dentist")
    assert conn.execute("SELECT COUNT(*) FROM edges WHERE relation='at_time' AND status='current'").fetchone()[0] == 1


def test_model_cannot_set_author(tmp_db, conn):
    ingest.message(conn, None, chat(6, "The clinic moved it to Friday 6 November at 6 pm"), INFO,
                   FakeLLM({"extract": [reply(stmt(author="@evil"))]}))
    assert conn.execute("SELECT author FROM statements WHERE stream_id='m006'").fetchone()[0] == "user:self"


def test_bad_statement_is_dropped_alone(tmp_db, conn):
    out = ingest.message(conn, None, chat(7, "The clinic moved it to Friday 6 November at 6 pm"), INFO,
                         FakeLLM({"extract": [reply(stmt(relation="vibe"), stmt())]}))
    assert out.stmts_written == 1 and out.stmts_dropped == 1


def test_standing_rule_writes_rules_row(tmp_db, conn):
    nid = nodes.find_or_create(conn, "person", "name:nikhil", "Nikhil")
    rule = {"who_node_ref": f"n{nid}", "action": "message", "window_start": "21:00", "window_end": "07:00"}
    s = stmt(node_ref=f"n{nid}", node_name=None, node_kind=None, relation="standing_rule",
             value="never message Nikhil after 9 pm", user_quote="Never message Nikhil after 9 pm", rule=rule)
    ingest.message(conn, None, chat(8, "Never message Nikhil after 9 pm"), INFO, FakeLLM({"extract": [reply(s)]}))
    r = conn.execute("SELECT who_node, action, window_start, window_end, tz_offset_min FROM rules").fetchall()
    assert r == [(nid, "message", "21:00", "07:00", 330)]


def test_rule_route_maps_ops_without_model(tmp_db, conn):
    m = {"id": "m009", "ts": "2026-11-03T19:50:00+05:30", "type": "event", "source": "user", "op": "add_event",
         "data": {"id": "e1", "title": "Standup", "start": "2026-11-04T10:00", "text": "Standup at 10"}}
    llm = FakeLLM({})
    out = ingest.message(conn, None, m, INFO, llm)
    assert llm.calls == [] and out.stmts_written == 1
    assert conn.execute("SELECT COUNT(*) FROM edges WHERE relation='at_time'").fetchone()[0] == 1


def test_tombstoned_name_is_redacted_and_not_extracted(tmp_db, conn, tomb):
    tombstones.add(tomb, "m001", ["m000"], "2026-11-01", ["Acme Corp"], ["offer"])
    llm = FakeLLM({})
    ingest.message(conn, tomb, chat(10, "Acme Corp called again on Friday 6 November"), INFO, llm)
    text = conn.execute("SELECT text FROM raw_messages WHERE stream_id='m010'").fetchone()[0]
    assert "Acme" not in text and "[removed]" in text
    assert llm.calls == [] and conn.execute("SELECT COUNT(*) FROM statements").fetchone()[0] == 0


def test_replay_of_same_id_does_not_duplicate_raw(tmp_db, conn):
    ingest.message(conn, None, chat(11, "ok thanks"), INFO, FakeLLM({}))
    ingest.message(conn, None, chat(11, "ok thanks"), INFO, FakeLLM({}))
    assert conn.execute("SELECT COUNT(*) FROM raw_messages WHERE stream_id='m011'").fetchone()[0] == 1
