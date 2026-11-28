import json

from mem import config, db, recall, tokens, tombstones
from mem.llm import LLMResult
from mem.timeutil import parse_ts
from tests.fakes import FakeLLM

NOW = parse_ts("2026-11-03T19:50:00+05:30")
TS = "2026-11-03T19:50:00+05:30"


import pytest


@pytest.fixture
def conn(tmp_db):
    c = db.open(tmp_db["DB_PATH"])
    yield c
    c.close()


@pytest.fixture
def tomb(tmp_db):
    t = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    yield t
    t.close()


def raw(conn, sid, text, seq=None, author="user:self"):
    seq = seq or int(sid[1:])
    conn.execute("INSERT INTO raw_messages VALUES (?,?,?,?,?,?,?,?)",
                 (sid, seq, TS, "chat", None, author, text, "{}"))
    conn.execute("INSERT INTO fts_raw(stream_id, text) VALUES (?,?)", (sid, text))
    conn.commit()


def node(conn, name, kind="event"):
    cur = conn.execute("INSERT INTO nodes(kind, key, display_name) VALUES (?,?,?)",
                       (kind, f"{kind}:{name.lower()}", name))
    conn.execute("INSERT INTO fts_node(node_id, text) VALUES (?,?)", (cur.lastrowid, name))
    conn.commit()
    return cur.lastrowid


def stmt(conn, sid, nid, rel, value, author="user:self", importance=1, ctx=None, kw="", seq=None):
    seq = seq or int(sid[1:])
    cur = conn.execute(
        "INSERT INTO statements(stream_id, turn, author, subject_node, relation, value, effective_from, "
        "modality, polarity, user_quote, importance, context_node, keywords, recorded_at, seq) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, "turn:0", author, nid, rel, value, TS, "actual", "pos", None, importance, ctx, kw, TS, seq))
    conn.execute("INSERT INTO fts_stmt(statement_id, text) VALUES (?,?)",
                 (cur.lastrowid, " ".join(x for x in (value, kw) if x)))
    conn.commit()
    return cur.lastrowid


def edge(conn, nid, rel, value, status, support, valid_to=None, changed_by=None):
    cur = conn.execute(
        "INSERT INTO edges(subject_node, relation, value, status, valid_from, valid_to, changed_by, support) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (nid, rel, value, status, TS, valid_to, changed_by, json.dumps(support)))
    conn.commit()
    return cur.lastrowid


def prompt_text(llm):
    return "\n".join(m["content"] for m in llm.calls[0][1])


def test_tombstone_name_returns_fixed_reply_with_no_model_call(tmp_db, conn, tomb):
    raw(conn, "m016", "Acme Corp made me a job offer")
    tombstones.add(tomb, "m017", ["m016"], "2026-11-03", ["Acme Corp"], ["offer"])
    llm = FakeLLM({})
    out = recall.answer(conn, tomb, llm, "Which company made me a job offer?", NOW)
    assert out["answer"] == "You asked me to forget that." and llm.calls == []
    assert out["evidence"] == [{"message_id": "m016", "text": "[forgotten at the user's request]"}]


def test_cancelled_dinner_is_rendered_as_cancelled(tmp_db, conn, tomb):
    raw(conn, "m005", "Dinner with Kavya on Saturday")
    raw(conn, "m009", "Cancel the dinner with Kavya", author="user:self")
    n = node(conn, "Dinner with Kavya")
    s1 = stmt(conn, "m005", n, "at_time", "2026-11-07T20:00", kw="dinner kavya")
    s2 = stmt(conn, "m009", n, "status", "cancelled", kw="dinner cancelled")
    edge(conn, n, "at_time", "2026-11-07T20:00", "hidden", [s1])
    edge(conn, n, "status", "cancelled", "cancelled", [s2])
    llm = FakeLLM({"answer": ['{"answer": "The dinner with Kavya was cancelled."}']})
    out = recall.answer(conn, tomb, llm, "Is the dinner with Kavya still on?", NOW)
    p = prompt_text(llm)
    assert "cancelled, said by user:self" in p
    assert "2026-11-07T20:00" not in p
    assert out["answer"] == "The dinner with Kavya was cancelled."
    assert out["trace"]


def test_hidden_edge_is_never_rendered(tmp_db, conn, tomb):
    raw(conn, "m005", "Dentist at 5pm")
    n = node(conn, "Dentist")
    s1 = stmt(conn, "m005", n, "at_time", "SECRETHIDDENVALUE", kw="dentist")
    edge(conn, n, "at_time", "SECRETHIDDENVALUE", "hidden", [s1])
    llm = FakeLLM({"answer": ['{"answer": "Not mentioned."}']})
    recall.answer(conn, tomb, llm, "When is the dentist?", NOW)
    assert "SECRETHIDDENVALUE" not in prompt_text(llm)


def test_replaced_value_is_shown_with_change(tmp_db, conn, tomb):
    raw(conn, "m003", "Dentist Thursday 5pm")
    raw(conn, "m007", "Dentist moved to Friday 6pm")
    n = node(conn, "Dentist")
    s1 = stmt(conn, "m003", n, "at_time", "2026-11-05T17:00", kw="dentist")
    s2 = stmt(conn, "m007", n, "at_time", "2026-11-06T18:00", kw="dentist")
    edge(conn, n, "at_time", "2026-11-05T17:00", "replaced", [s1], valid_to="2026-11-03T19:50:00+05:30",
         changed_by="user:self")
    edge(conn, n, "at_time", "2026-11-06T18:00", "current", [s2])
    llm = FakeLLM({"answer": ["The dentist is now Friday 6 pm."]})
    out = recall.answer(conn, tomb, llm, "When is the dentist?", NOW)
    p = prompt_text(llm)
    assert "[m007]" in p and "at_time 2026-11-06T18:00" in p
    assert "was 2026-11-05T17:00 until 2026-11-03, changed by user:self on 2026-11-03" in p
    assert p.index("2026-11-06T18:00") < p.index("was 2026-11-05T17:00")  # current ranks first
    assert out["answer"] == "The dentist is now Friday 6 pm."
    assert {"message_id": "m007", "text": "Dentist moved to Friday 6pm"} in out["evidence"]


def test_prompt_is_under_the_answer_cap(tmp_db, conn, tomb):
    n = node(conn, "Project Alpha", "project")
    for i in range(1, 301):
        sid = f"m{i:03d}"
        raw(conn, sid, f"alpha note number {i} " + "filler " * 20)
        s = stmt(conn, sid, n, "detail", f"alpha detail {i} " + "word " * 25, kw="alpha")
        edge(conn, n, "detail", f"alpha detail {i} " + "word " * 25, "current", [s])
    llm = FakeLLM({"answer": ["ok"]})
    recall.answer(conn, tomb, llm, "What do I know about alpha?", NOW)
    msgs = llm.calls[0][1]
    assert tokens.estimate_messages(msgs) <= 3800
    assert prompt_text(llm).count("[m") <= config.RECALL_CANDIDATES_MAX


def test_model_failure_gives_fixed_text_and_no_guessed_value(tmp_db, conn, tomb):
    raw(conn, "m003", "Dentist Friday 6pm")
    n = node(conn, "Dentist")
    s = stmt(conn, "m003", n, "at_time", "2026-11-06T18:00", kw="dentist")
    edge(conn, n, "at_time", "2026-11-06T18:00", "current", [s])
    llm = FakeLLM({"answer": [RuntimeError("boom")]})
    out = recall.answer(conn, tomb, llm, "When is the dentist?", NOW)
    assert out["answer"] == "I could not produce an answer from memory."
    assert "2026-11-06" not in out["answer"]
    assert out["evidence"] and out["evidence"][0]["message_id"] == "m003"
    # a failed LLMResult is treated the same way
    class Failing:
        def call(self, kind, messages):
            return LLMResult(False, None, "timeout", 0, 10)
    out2 = recall.answer(conn, tomb, Failing(), "When is the dentist?", NOW)
    assert out2["answer"] == "I could not produce an answer from memory."


def test_guard_drops_forgotten_name_from_answer(tmp_db, conn, tomb):
    raw(conn, "m003", "Dentist Friday 6pm")
    n = node(conn, "Dentist")
    s = stmt(conn, "m003", n, "at_time", "2026-11-06T18:00", kw="dentist")
    edge(conn, n, "at_time", "2026-11-06T18:00", "current", [s])
    tombstones.add(tomb, "m020", ["m099"], "2026-11-03", ["Zorblax"], [])
    llm = FakeLLM({"answer": ['{"answer": "The dentist is Friday. Zorblax also called."}']})
    out = recall.answer(conn, tomb, llm, "When is the dentist?", NOW)
    assert "Zorblax" not in out["answer"]
    assert out["answer"] == "The dentist is Friday."


def test_pending_question_adds_open_todos_and_rules(tmp_db, conn, tomb):
    raw(conn, "m004", "I need to file taxes")
    t = node(conn, "File taxes", "todo")
    s = stmt(conn, "m004", t, "todo", "file taxes", importance=3)
    edge(conn, t, "todo", "file taxes", "current", [s])
    raw(conn, "m006", "Don't message Priya after 9pm")
    p = node(conn, "Priya", "person")
    rs = stmt(conn, "m006", p, "standing_rule", "no messages 21:00-07:00")
    conn.execute("INSERT INTO rules VALUES (?,?,?,?,?,?)", (rs, p, "message", "21:00", "07:00", 330))
    conn.commit()
    llm = FakeLLM({"answer": ["You still need to file taxes."]})
    recall.answer(conn, tomb, llm, "What is pending for me?", NOW)
    p_text = prompt_text(llm)
    assert "file taxes" in p_text and "no messages 21:00-07:00" in p_text


def test_days_until_is_computed_in_code(tmp_db, conn, tomb):
    raw(conn, "m003", "Report due Friday")
    n = node(conn, "Report", "project")
    s = stmt(conn, "m003", n, "due", "2026-11-06", kw="report")
    edge(conn, n, "due", "2026-11-06", "current", [s])
    llm = FakeLLM({"answer": ["3 days"]})
    recall.answer(conn, tomb, llm, "How many days until the report is due?", NOW)
    assert "3 days" in prompt_text(llm) and "Friday" in prompt_text(llm)


def test_real_llm_module_result_is_accepted(tmp_db, conn, tomb, monkeypatch):
    raw(conn, "m003", "Dentist Friday 6pm")
    n = node(conn, "Dentist")
    s = stmt(conn, "m003", n, "at_time", "2026-11-06T18:00", kw="dentist")
    edge(conn, n, "at_time", "2026-11-06T18:00", "current", [s])

    class Ok:
        def call(self, kind, messages):
            return LLMResult(True, '{"answer": "Friday 6 pm."}', None, 1, 1)
    out = recall.answer(conn, tomb, Ok(), "When is the dentist?", NOW)
    assert out["answer"] == "Friday 6 pm."


def _seed_dentist(conn):
    raw(conn, "m003", "Dentist Friday 6pm")
    n = node(conn, "Dentist")
    s = stmt(conn, "m003", n, "at_time", "2026-11-06T18:00", kw="dentist")
    edge(conn, n, "at_time", "2026-11-06T18:00", "current", [s])


def _answer_log(tmp_db):
    import pathlib
    p = pathlib.Path(tmp_db["LOG_DIR"]) / "answer.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()]


def test_answer_writes_one_log_line(tmp_db, conn, tomb):
    _seed_dentist(conn)
    llm = FakeLLM({"answer": ['{"answer": "Friday 6 pm."}']})
    recall.answer(conn, tomb, llm, "When is the dentist?", NOW)
    (rec,) = _answer_log(tmp_db)
    assert rec["tombstone_hit"] is False and rec["retrieved_ids"] == 1 and rec["current"] == 1
    assert rec["replaced"] == 0 and rec["abstained"] is False and rec["fallback"] is False
    assert rec["guard"] == "none" and rec["est_tokens"] > 0 and isinstance(rec["latency_ms"], int)
    assert "Friday" not in json.dumps(rec) and "dentist" not in json.dumps(rec).lower()


def test_answer_logs_tombstone_hit_and_fallback(tmp_db, conn, tomb):
    _seed_dentist(conn)
    tombstones.add(tomb, "m017", ["m016"], "2026-11-03", ["Acme Corp"], [])
    recall.answer(conn, tomb, FakeLLM({}), "Tell me about Acme Corp", NOW)
    recall.answer(conn, tomb, FakeLLM({"answer": [RuntimeError("x")]}), "When is the dentist?", NOW)
    a, b = _answer_log(tmp_db)
    assert a["tombstone_hit"] is True and a["est_tokens"] == 0
    assert b["fallback"] is True and b["abstained"] is True


def test_huge_question_still_fits_the_answer_budget(tmp_db, conn, tomb):
    _seed_dentist(conn)
    llm = FakeLLM({"answer": ["ok"]})
    recall.answer(conn, tomb, llm, "dentist " + "very long question text " * 3000, NOW)
    assert tokens.estimate_messages(llm.calls[0][1]) < config.ANSWER_TOKEN_BUDGET
