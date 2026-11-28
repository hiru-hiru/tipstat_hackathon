import json

import pytest

from mem import forget, ingest, tombstones
from mem.forget import Message
from mem.types import HandleInfo
from tests.fakes import FakeLLM
from tests.forget_fixtures import seed

pytest_plugins = ["tests.forget_fixtures"]

INFO = HandleInfo("@hiru", None, 330)
REQ = {"stream_id": "m050", "text": "forget what I told you about the Acme job offer",
       "ts": "2026-11-06T09:00:00+05:30"}
CANDS = [Message("m016", "Big news, Acme Corp made me a job offer"), Message("m033", "Acme Corp wants a reply on the offer")]


def fr(targets, terms):
    return json.dumps({"targets": targets, "terms": terms})


GOOD = fr(["m016"], [{"text": "Acme Corp", "tier": 1}, {"text": "offer", "tier": 2}])


def _seed(conn):
    seed(conn, [{"id": "m016", "text": "Big news, Acme Corp made me a job offer",
                 "stmts": [("item:acme", "detail", "Acme offer")]},
                {"id": "m033", "text": "Acme Corp wants a reply on the offer by Friday", "stmts": []},
                {"id": "m020", "text": "Gym at 7 pm on Monday", "stmts": [("item:gym", "detail", "gym 7 pm")]}])


def kinds(llm):
    return [k for k, _ in llm.calls]


def test_parse_maps_tiers_and_validates():
    p = forget.parse(GOOD, CANDS)
    assert p.error is None and p.targets == ["m016"]
    assert p.name_terms == ["Acme Corp"] and p.word_terms == ["offer"]


def test_parse_errors():
    assert forget.parse("nope", CANDS).error == "json_invalid"
    assert forget.parse(fr(["m999"], [{"text": "Acme", "tier": 1}]), CANDS).error == "bad_target"
    assert forget.parse(fr([], []), CANDS).error == "no_target"
    assert forget.parse(fr(["m016"], [{"text": "Zebra", "tier": 1}]), CANDS).error == "no_terms"


def test_model_targets_and_terms_are_used(tmp_db, conn, tomb):
    _seed(conn)
    llm = FakeLLM({"forget": [GOOD]})
    res = forget.run(conn, tomb, dict(REQ), llm)
    assert res.path == "model" and res.targets == ["m016"]
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m016'").fetchone() is None
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m033'").fetchone()   # not named by the model
    assert tombstones.terms(tomb) == (["Acme Corp"], ["offer"])
    assert tombstones.targets(tomb) == ["m016"]
    assert kinds(llm) == ["forget"]
    assert '"path": "model"' in open(tmp_db["LOG_DIR"] + "/forget.jsonl").read()


def test_term_not_found_in_targets_is_dropped(tmp_db, conn, tomb):
    _seed(conn)
    llm = FakeLLM({"forget": [fr(["m016"], [{"text": "Acme Corp", "tier": 1}, {"text": "Zebra", "tier": 1},
                                           {"text": "gym", "tier": 2}])]})
    res = forget.run(conn, tomb, dict(REQ), llm)
    assert res.path == "model" and res.name_terms == ["Acme Corp"] and res.word_terms == []
    assert tombstones.terms(tomb) == (["Acme Corp"], [])


def test_target_outside_candidates_is_rejected(tmp_db, conn, tomb):
    _seed(conn)
    llm = FakeLLM({"forget": [fr(["m020"], [{"text": "Gym", "tier": 1}])]})
    res = forget.run(conn, tomb, dict(REQ), llm)
    assert res.path == "fallback"
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m020'").fetchone()   # model target not deleted
    assert "bad_target" in open(tmp_db["LOG_DIR"] + "/errors.jsonl").read()


def test_model_failure_uses_fallback(tmp_db, conn, tomb):
    _seed(conn)
    llm = FakeLLM({"forget": [TimeoutError()]})
    res = forget.run(conn, tomb, dict(REQ), llm)
    assert res.path == "fallback" and "m016" in res.targets
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m016'").fetchone() is None


def test_rule_match_makes_only_the_forget_call(tmp_db, conn, tomb):
    _seed(conn)
    llm = FakeLLM({"forget": [GOOD]})
    msg = {"id": "m050", "ts": "2026-11-06T09:00:00+05:30", "type": "chat",
           "turns": [{"role": "user", "content": REQ["text"]}, {"role": "assistant", "content": "Okay."}]}
    out = ingest.message(conn, tomb, msg, INFO, llm)
    assert kinds(llm) == ["forget"] and out.forgot == "model"
    row = conn.execute("SELECT type, text FROM raw_messages WHERE stream_id='m050'").fetchone()
    assert row[0] == "forget_request" and "Acme" not in row[1] and "offer" not in row[1]


def test_flag_only_makes_a_second_call_within_budget(tmp_db, conn, tomb):
    _seed(conn)
    llm = FakeLLM({"extract": ['{"useful": true, "is_forget": true, "statements": []}'], "forget": [GOOD]})
    msg = {"id": "m051", "ts": "2026-11-06T09:00:00+05:30", "type": "chat",
           "turns": [{"role": "user", "content": "I would rather the Acme Corp job offer were not on record any more"},
                     {"role": "assistant", "content": "Okay."}]}
    out = ingest.message(conn, tomb, msg, INFO, llm)
    assert kinds(llm) == ["extract", "forget"] and out.forgot == "model"
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m016'").fetchone() is None


def test_flag_is_ignored_when_budget_is_spent(tmp_db, conn, tomb):
    _seed(conn)
    flag = '{"useful": true, "is_forget": true, "statements": []}'
    llm = FakeLLM({"extract": [flag, flag], "forget": [GOOD]})
    msg = {"id": "m052", "ts": "2026-11-06T09:00:00+05:30", "type": "chat",
           "turns": [{"role": "user", "content": "नमस्ते " * 3000}]}
    out = ingest.message(conn, tomb, msg, INFO, llm)
    assert kinds(llm) == ["extract", "extract"] and out.forgot is None
    assert conn.execute("SELECT type FROM raw_messages WHERE stream_id='m052'").fetchone()[0] == "chat"
    assert conn.execute("SELECT 1 FROM raw_messages WHERE stream_id='m016'").fetchone()


def test_no_target_found_deletes_nothing_and_logs(tmp_db, conn, tomb):
    _seed(conn)
    before = conn.execute("SELECT COUNT(*) FROM statements").fetchone()[0]
    llm = FakeLLM({"forget": [fr([], [])]})
    req = dict(REQ, text="forget the offer from the Hyderabad apartment landlord")
    res = forget.run(conn, tomb, req, llm)
    assert res.path == "none"
    assert conn.execute("SELECT COUNT(*) FROM statements").fetchone()[0] == before
    assert conn.execute("SELECT COUNT(*) FROM raw_messages WHERE type != 'forget_request'").fetchone()[0] == 3
    assert "forget_no_target" in open(tmp_db["LOG_DIR"] + "/errors.jsonl").read()
    assert tombstones.terms(tomb) == ([], [])


def test_request_text_stored_redacted_only_after_terms_found(tmp_db, conn, tomb):
    _seed(conn)
    forget.run(conn, tomb, dict(REQ), FakeLLM({"forget": [GOOD]}))
    redacted = conn.execute("SELECT text FROM raw_messages WHERE stream_id='m050'").fetchone()[0]
    assert "Acme" not in redacted and "offer" not in redacted and "[removed]" in redacted
    req2 = dict(REQ, stream_id="m051", text="forget what I said about the Hyderabad apartment")
    forget.run(conn, tomb, req2, FakeLLM({"forget": [fr([], [])]}))
    assert conn.execute("SELECT text FROM raw_messages WHERE stream_id='m051'").fetchone()[0] == req2["text"]
