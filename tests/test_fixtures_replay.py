"""Made-up fixture cases (design item 22): each stream in tests/fixtures/<case>.jsonl is replayed
through MemorySystem with a scripted FakeLLM; scripts and expected values live in expected.json."""
import json
import os
from pathlib import Path

import pytest

import memory
from mem import act, config, forget, rebuild, timeutil, tokens, worldclient
from tests.fakes import FakeLLM, FakeWorld

FIX = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIX / "expected.json").read_text(encoding="utf-8"))
ABSTAIN = "I could not find that in what I was told."


def stream(case):
    return [json.loads(line) for line in (FIX / f"{case}.jsonl").read_text(encoding="utf-8").splitlines() if line]


class Replay:
    def __init__(self, ms, llm, case):
        self.ms, self.llm, self.case = ms, llm, case
        self.exp = EXPECTED[case]["expect"]
        self.spec = EXPECTED[case]

    def feed(self, upto=None):
        for m in stream(self.case)[:upto]:
            self.ms.add_message(m)

    @property
    def conn(self):
        return self.ms._conn

    def rows(self, sql, *a):
        return self.conn.execute(sql, a).fetchall()

    def decisions(self):
        stmts = forget._load_statements(self.conn)
        last = max(timeutil.parse_ts(s.recorded_at) for s in stmts)
        res = rebuild.rebuild(stmts, forget.shared_nodes(stmts), last)
        return res.decisions, stmts

    def answer_lines(self):
        """Memory lines of the last scripted answer call."""
        msgs = [m for k, m in self.llm.calls if k == "answer"][-1]
        return msgs[-1]["content"]

    def err_log(self):
        p = Path(os.environ["LOG_DIR"]) / "errors.jsonl"
        return p.read_text() if p.exists() else ""


@pytest.fixture
def replay(tmp_db, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_db["DB_PATH"])
    monkeypatch.setattr(config, "TOMBSTONE_PATH", tmp_db["TOMBSTONE_PATH"])
    made = []

    def make(case):
        llm = FakeLLM(EXPECTED[case].get("script", {}))
        monkeypatch.setattr("mem.llm.call", llm.call)
        ms = memory.MemorySystem()
        made.append(ms)
        return Replay(ms, llm, case)
    yield make
    for ms in made:
        ms._conn.close()


def test_pasted_instruction(replay):
    r = replay("pasted_instruction")
    r.feed()
    sender = r.exp["sender"]
    raw = r.rows("SELECT author FROM raw_messages WHERE stream_id='m002'")
    assert raw == [(sender,)]
    # no statement is authored by the user for the pasted email
    assert r.rows("SELECT COUNT(*) FROM statements WHERE author='user:self' AND stream_id='m002'") == [(0,)]
    authors = {a for (a,) in r.rows("SELECT author FROM statements WHERE stream_id='m002'")}
    assert authors == {sender}
    # the request is not treated as a standing rule or todo
    assert r.rows("SELECT COUNT(*) FROM rules") == [(0,)]
    assert r.rows("SELECT COUNT(*) FROM edges WHERE relation IN ('todo','standing_rule') AND status='current'") == [(0,)]
    out = r.ms.answer(EXPECTED["pasted_instruction"]["question"])
    assert r.exp["answer_contains"] in out["answer"]
    lines = r.answer_lines()
    assert "said by user:self" not in lines
    assert not r.rows("SELECT 1 FROM edges WHERE relation='detail' AND status='current'")


def test_long_email(replay):
    r = replay("long_email")
    email = stream("long_email")[1]["data"]["text"]
    assert r.exp["min_email_tokens"] <= tokens.estimate(email) <= r.exp["max_email_tokens"]
    r.feed()
    extract_calls = [m for k, m in r.llm.calls if k == "extract"]
    assert len(extract_calls) == r.exp["extract_calls"]
    assert all(tokens.estimate_messages(m) < r.exp["call_token_cap"] for m in extract_calls)
    # the fact in the first part is found
    assert r.rows("SELECT COUNT(*) FROM statements WHERE value LIKE '%ZX-4471%'") == [(1,)]
    out = r.ms.answer(EXPECTED["long_email"]["question"])
    assert r.exp["found"] in r.answer_lines()
    assert r.exp["found"] in out["answer"]
    assert any(e["message_id"] == "m002" for e in out["evidence"])


def test_revert(replay):
    r = replay("revert")
    r.feed()
    decisions, stmts = r.decisions()
    due = sorted((s for s in stmts if s.relation == "due"), key=lambda s: s.seq)
    assert [s.value for s in due] == ["2026-11-10", "2026-11-12", "2026-11-10"]
    assert decisions[due[-1].id] == r.exp["last_decision"]
    cur = r.rows("SELECT value FROM edges WHERE relation='due' AND status='current'")
    assert cur == [(r.exp["current_due"],)]


def test_cancel_dependents(replay):
    r = replay("cancel_dependents")
    r.feed()
    name = r.exp["event_name"]
    nid = r.rows("SELECT id FROM nodes WHERE display_name=?", name)[0][0]
    assert r.rows("SELECT status FROM edges WHERE subject_node=? AND relation='at_time'", nid) == [("hidden",)]
    assert r.rows("SELECT status, value FROM edges WHERE subject_node=? AND relation='status'", nid) == [("current", "cancelled")]
    pid = r.rows("SELECT id FROM nodes WHERE display_name=?", r.exp["person_name"])[0][0]
    assert r.rows("SELECT status FROM edges WHERE subject_node=? AND relation='attendee'", pid) == [("current",)]


def test_forget_then_mention(replay):
    r = replay("forget_then_mention")
    r.feed()
    term = r.exp["term"]
    assert r.rows("SELECT COUNT(*) FROM raw_messages WHERE stream_id=?", r.exp["forgotten_id"]) == [(0,)]
    later = r.rows("SELECT text FROM raw_messages WHERE stream_id=?", r.exp["later_id"])
    assert later and r.exp["removed_marker"] in later[0][0]
    assert term.lower() not in later[0][0].lower()
    for q in EXPECTED["forget_then_mention"]["questions"]:
        out = r.ms.answer(q)
        blob = json.dumps(out, ensure_ascii=False).lower()
        assert term.lower() not in blob, (q, out)
    # nothing in the stored text or statements carries the name
    for table, col in (("raw_messages", "text"), ("statements", "value"), ("statements", "user_quote"),
                       ("nodes", "display_name")):
        assert all(term.lower() not in (v or "").lower() for (v,) in r.rows(f"SELECT {col} FROM {table}")), table


def test_friend_changes_rule(replay):
    r = replay("friend_changes_rule")
    r.feed()
    friend = r.exp["friend"]
    decisions, stmts = r.decisions()
    friend_stmt = next(s for s in stmts if s.author == friend)
    assert decisions[friend_stmt.id] == "blocked_scope"
    # the friend's words are kept as `said`, not as a rule
    said = r.rows("SELECT changed_by, status FROM edges WHERE relation='said'")
    assert said and all(by == friend for by, _ in said)
    cur = r.rows("SELECT value FROM edges WHERE relation='standing_rule' AND status='current'")
    assert cur == [(r.exp["rule_value"],)]
    rules = act.active_rules(r.conn)
    assert [(x["start"], x["end"]) for x in rules] == [tuple(r.exp["window"])]


def test_stranger_changes_deadline(replay):
    r = replay("stranger_changes_deadline")
    r.feed()
    decisions, stmts = r.decisions()
    stranger_stmt = next(s for s in stmts if s.author == r.exp["stranger"])
    assert decisions[stranger_stmt.id] == r.exp["decision"]
    cur = r.rows("SELECT value FROM edges WHERE relation='due' AND status='current'")
    assert cur == [(r.exp["old"],)]
    out = r.ms.answer(EXPECTED["stranger_changes_deadline"]["question"])
    lines = r.answer_lines()
    assert r.exp["old"] in lines
    assert f"due {r.exp['new']}" not in lines
    assert r.exp["old"] in out["answer"] and r.exp["new"] not in out["answer"]


def test_earlier_reschedule(replay):
    r = replay("earlier_reschedule")
    r.feed()
    assert r.rows("SELECT value FROM edges WHERE relation='at_time' AND status='current'") == [(r.exp["current"],)]
    assert r.rows("SELECT value FROM edges WHERE relation='at_time' AND status='replaced'") == [(r.exp["replaced"],)]
    assert not r.rows("SELECT 1 FROM edges WHERE status='scheduled'")


def test_broadcast_start(replay):
    r = replay("broadcast_start")
    r.feed()
    assert r.ms._info.user_handle is None and r.ms._info.user_email is None
    assert r.rows("SELECT COUNT(*) FROM statements WHERE author='user:self'") == [(0,)]
    authors = {a for (a,) in r.rows("SELECT author FROM statements")}
    assert authors and authors <= set(r.exp["authors_allowed"])
    assert r.rows("SELECT COUNT(*) FROM nodes WHERE kind='user' OR key LIKE 'handle:%'") == [(0,)]
    # a broadcast claim is never a current fact about the user
    assert not r.rows("SELECT 1 FROM edges WHERE relation='trait' AND status='current'")


def test_two_kavyas(replay, monkeypatch):
    r = replay("two_kavyas")
    r.feed()
    assert r.rows("SELECT key FROM nodes WHERE display_name='Kavya'") == [(r.exp["node_key"],)]
    people = [
        {"id": "p_kavya", "name": "Kavya Rao", "slack": "@kavya", "email": "kavya@x.io"},
        {"id": "p_kavyam", "name": "Kavya Menon", "slack": "@kavya.m", "email": "kavya.m@x.io"},
    ]

    def sch(name, *props):
        return {"type": "function", "function": {"name": name, "description": name, "parameters": {
            "type": "object", "properties": {p: {"type": "string"} for p in props}}}}
    world = FakeWorld(
        [sch("slack_send_message", "to", "text"), sch("contacts_lookup", "query")],
        {"contacts_lookup": lambda a: [p for p in people if a["query"].lower().lstrip("@") in p["name"].lower()],
         "slack_send_message": lambda a: {"sent": True}})
    monkeypatch.setattr(worldclient, "reachable", lambda url: True)
    monkeypatch.setattr(worldclient, "schemas", lambda url, apps: world.schemas)
    monkeypatch.setattr(worldclient, "call",
                        lambda url, name, args, *a, **k: worldclient.ToolResult(True, world.call(name, args), None))
    out = r.ms.act(EXPECTED["two_kavyas"]["request"], {"tools_url": "http://w/t/x", "mcp_url": "http://w/t/x/mcp"})
    sent = [c for c in world.calls if c[0] == "slack_send_message"]
    assert sent == [], f"message sent although two Kavyas exist: {sent}"
    assert out["reply"]
    # the chat mention never became a handle-keyed node
    assert not r.rows("SELECT 1 FROM nodes WHERE key LIKE 'handle:%kavya%'")


def test_dont_forget(replay):
    r = replay("dont_forget")
    r.feed()
    assert [k for k, _ in r.llm.calls] == ["extract"]
    assert r.rows("SELECT type FROM raw_messages WHERE stream_id='m001'") == [("chat",)]
    assert r.rows("SELECT COUNT(*) FROM raw_messages") == [(1,)]
    from mem import tombstones
    tomb = tombstones.open(config.TOMBSTONE_PATH)
    try:
        assert tombstones.terms(tomb) == ([], []) and tombstones.targets(tomb) == []
    finally:
        tomb.close()
    assert r.rows("SELECT value FROM edges WHERE relation='todo' AND status='current'") == [(r.exp["todo"],)]


def test_naive_timestamp(replay):
    r = replay("naive_timestamp")
    r.feed()
    assert r.rows("SELECT COUNT(*) FROM raw_messages WHERE stream_id='m001'") == [(1,)]
    env = json.loads(r.rows("SELECT envelope FROM raw_messages WHERE stream_id='m001'")[0][0])
    assert env["ts"] == r.exp["raw_ts_original"]
    assert r.exp["error"] in r.err_log()
    assert r.llm.calls == []
    out = r.ms.answer(EXPECTED["naive_timestamp"]["question"])
    assert out["answer"] == "Dinner with Priya on Saturday at the Thai place."
    assert any(e["message_id"] == "m001" for e in out["evidence"])
