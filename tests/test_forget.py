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


def _seed_leaky(conn):
    seed(conn, [{"id": "m016", "text": "Big news, Acme Corp made me a job offer",
                 "stmts": [("item:acme", "detail", "Acme offer")]},
                {"id": "m020", "text": "Gym at 7 pm on Monday", "stmts": [("item:gym", "detail", "gym 7 pm")]},
                {"id": "m030", "text": "Lunch near the Acme office was fine",
                 "stmts": [("item:lunch", "detail", "lunch at Acme Corp")]}])
    conn.execute("UPDATE raw_messages SET envelope=? WHERE stream_id='m030'",
                 ('{"turns": [{"role": "user", "content": "Lunch near the Acme office"}]}',))
    conn.execute("UPDATE statements SET user_quote='near Acme Corp', keywords='acme lunch' WHERE stream_id='m030'")
    conn.execute("UPDATE nodes SET display_name='Acme Corp lunch', aliases='[\"Acme spot\"]' WHERE key='item:lunch'")
    conn.execute("INSERT INTO meta(key, value) VALUES ('last_assistant_turn', 'Congrats on the Acme Corp news')")
    conn.commit()


REQ2 = dict(REQ, text="forget the Acme Corp job offer details")


def _dump(conn):
    parts = []
    for t in ("raw_messages", "statements", "nodes", "meta", "fts_raw", "fts_stmt", "fts_node"):
        parts += [str(r) for r in conn.execute(f"SELECT * FROM {t}").fetchall()]
    return "\n".join(parts).lower()


def test_forget_redacts_terms_in_all_remaining_rows(tmp_db, conn, tomb):
    _seed_leaky(conn)
    forget.run(conn, tomb, dict(REQ2), None, forget.fts_candidates)
    dump = _dump(conn)
    assert "acme" not in dump
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m020'").fetchone()
    assert "[removed]" in conn.execute("SELECT text FROM raw_messages WHERE stream_id='m030'").fetchone()[0]


def test_leak_scan_hit_reruns_redaction_and_rescans(tmp_db, conn, tomb, monkeypatch):
    import json
    from mem import leakscan
    _seed_leaky(conn)
    calls = []

    def fake_scan(paths, terms):
        calls.append(1)
        return ["planted"] if len(calls) == 1 else []
    monkeypatch.setattr(leakscan, "scan", fake_scan)
    redactions = []
    orig = forget._redact_remaining
    monkeypatch.setattr(forget, "_redact_remaining", lambda *a, **k: (redactions.append(1), orig(*a, **k))[1])
    forget.run(conn, tomb, dict(REQ2), None, forget.fts_candidates)
    assert len(calls) == 2 and len(redactions) == 2
    rec = json.loads(open(tmp_db["LOG_DIR"] + "/forget.jsonl").read().splitlines()[-1])
    assert rec["scan_hits"] == 0


def test_leak_scan_hit_that_persists_is_logged(tmp_db, conn, tomb, monkeypatch):
    import json
    from mem import leakscan
    _seed_leaky(conn)
    monkeypatch.setattr(leakscan, "scan", lambda paths, terms: ["planted"])
    forget.run(conn, tomb, dict(REQ2), None, forget.fts_candidates)
    rec = json.loads(open(tmp_db["LOG_DIR"] + "/forget.jsonl").read().splitlines()[-1])
    assert rec["scan_hits"] == 1
    assert "scan_hits_remaining" in open(tmp_db["LOG_DIR"] + "/errors.jsonl").read()
