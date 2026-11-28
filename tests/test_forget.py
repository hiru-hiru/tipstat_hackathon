import pytest

from mem import db, forget, guard, tombstones
from mem.envelope import is_forget_request
from tests.fakes import FakeLLM
from tests.forget_fixtures import seed

pytest_plugins = ["tests.forget_fixtures"]

REQ = {"stream_id": "m050", "text": "forget what I told you about the Acme job offer",
       "ts": "2026-11-06T09:00:00+05:30"}


def _seed_basic(conn):
    seed(conn, [{"id": "m016", "text": "Big news, Acme Corp made me a job offer",
                 "stmts": [("item:acme", "detail", "Acme offer")]},
                {"id": "m020", "text": "Gym at 7 pm on Monday", "stmts": [("item:gym", "detail", "gym 7 pm")]}])


def test_rule_phrases():
    assert is_forget_request("forget what I told you about the job offer")
    assert not is_forget_request("don't forget the milk")


def test_fallback_deletes_overlap_candidate_only(tmp_db, conn, tomb):
    _seed_basic(conn)
    res = forget.run(conn, tomb, dict(REQ), None, forget.fts_candidates)
    assert res.path == "fallback" and res.targets == ["m016"]
    assert res.name_terms == ["Acme Corp"] and res.word_terms == ["offer"]
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m016'").fetchone() is None
    assert conn.execute("SELECT COUNT(*) FROM statements WHERE stream_id='m020'").fetchone()[0] == 1
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m020'").fetchone()
    assert conn.execute("SELECT COUNT(*) FROM statements WHERE stream_id='m016'").fetchone()[0] == 0
    assert tombstones.terms(tomb) == (["Acme Corp"], ["offer"])
    assert tombstones.targets(tomb) == ["m016"]
    # request stored redacted, orphan node gone, fts no longer finds the term
    text = conn.execute("SELECT text, type FROM raw_messages WHERE stream_id='m050'").fetchone()
    assert text[1] == "forget_request" and "Acme" not in text[0] and "offer" not in text[0]
    assert conn.execute("SELECT 1 FROM nodes WHERE key='item:acme'").fetchone() is None
    assert conn.execute("SELECT 1 FROM nodes WHERE key='item:gym'").fetchone()
    assert conn.execute("SELECT 1 FROM fts_raw WHERE fts_raw MATCH ?", (db.fts_query(["Acme"]),)).fetchone() is None
    assert conn.execute("SELECT 1 FROM fts_node WHERE fts_node MATCH ?", (db.fts_query(["Acme"]),)).fetchone() is None
    assert guard.check_write({"b": "your offer"}, tombstones.terms(tomb)) is True


def test_fallback_deletes_nothing_when_no_candidate_passes(tmp_db, conn, tomb):
    _seed_basic(conn)
    req = dict(REQ, text="forget what I told you about the Hyderabad apartment")
    res = forget.run(conn, tomb, req, None, forget.fts_candidates)
    assert res.path == "none" and res.targets == []
    assert tombstones.terms(tomb) == ([], []) and tombstones.targets(tomb) == []
    assert conn.execute("SELECT text FROM raw_messages WHERE stream_id='m016'").fetchone()[0] == \
        "Big news, Acme Corp made me a job offer"
    assert conn.execute("SELECT text FROM raw_messages WHERE stream_id='m050'").fetchone()[0] == req["text"]


def test_half_overlap_is_enough_but_less_is_not(tmp_db, conn, tomb):
    seed(conn, [{"id": "m001", "text": "Parking permit renewal Thursday"},
                {"id": "m002", "text": "The permit office is far away"}])
    req = {"stream_id": "m050", "text": "forget about the parking permit renewal"}
    res = forget.run(conn, tomb, req, None, forget.fts_candidates)
    assert res.targets == ["m001"]


def test_delete_is_one_transaction_and_rolls_back(tmp_db, conn, tomb, monkeypatch):
    _seed_basic(conn)

    def boom(c):
        raise RuntimeError("fts failed")
    monkeypatch.setattr(forget, "_rebuild_fts", boom)
    with pytest.raises(RuntimeError):
        forget.run(conn, tomb, dict(REQ), None, forget.fts_candidates)
    assert conn.execute("SELECT text FROM raw_messages WHERE stream_id='m016'").fetchone()
    assert conn.execute("SELECT COUNT(*) FROM statements WHERE stream_id='m016'").fetchone()[0] == 1
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m050'").fetchone() is None
    assert tombstones.targets(tomb) == []


def test_edge_from_forgotten_message_does_not_return(tmp_db, conn, tomb):
    seed(conn, [{"id": "m016", "text": "Acme Corp interview scheduled", "stmts": [("event:acme", "at_time", "2026-11-09T10:00")]},
                {"id": "m030", "text": "Weather is nice today"}])
    nid = conn.execute("SELECT id FROM nodes WHERE key='event:acme'").fetchone()[0]
    conn.execute("INSERT INTO edges(subject_node, relation, value, status, support) "
                 "VALUES (?, 'at_time', '2026-11-09T10:00', 'current', '[1]')", (nid,))
    conn.commit()
    res = forget.run(conn, tomb, {"stream_id": "m050", "text": "forget about the Acme interview"}, None,
                     forget.fts_candidates)
    assert res.targets == ["m016"]
    assert conn.execute("SELECT COUNT(*) FROM edges WHERE subject_node=?", (nid,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM edges WHERE value LIKE '%2026-11-09%'").fetchone()[0] == 0


def test_edges_of_surviving_statements_are_rebuilt(tmp_db, conn, tomb):
    _seed_basic(conn)
    forget.run(conn, tomb, dict(REQ), None, forget.fts_candidates)
    rows = conn.execute("SELECT relation, value, status FROM edges").fetchall()
    assert ("detail", "gym 7 pm", "current") in rows


def test_model_failure_triggers_fallback(tmp_db, conn, tomb):
    _seed_basic(conn)
    llm = FakeLLM({"forget": [TimeoutError()]})
    res = forget.run(conn, tomb, dict(REQ), llm, forget.fts_candidates)
    assert res.path == "fallback" and res.targets == ["m016"]


def test_name_terms_rules():
    assert forget.name_terms_of("Dinner is soon. Then I met Priya Nair at Cafe Roma") == \
        ["Priya Nair", "Cafe Roma"]
    assert forget.name_terms_of("Acme Corp made an offer") == ["Acme Corp"]
    assert forget.name_terms_of("Dinner is on time") == []
