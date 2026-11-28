import json
from mem import extract
from mem.types import Candidate, HandleInfo
from mem.timeutil import parse_ts

NOW = parse_ts("2026-11-03T19:50:00+05:30")
CANDS = [Candidate(12, "person", "handle:@kavya", "Kavya Rao")]


def raw_stmt(**kw):
    d = {"turn": "turn:0", "node_ref": "n12", "relation": "trait", "value": "x", "user_quote": "x",
         "modality": "actual", "polarity": "pos", "importance": 0, "effective_text": None, "keywords": []}
    d.update(kw)
    return d


def test_unknown_relation_is_dropped_alone():
    raw = {"turn": "turn:0", "node_ref": "n12", "relation": "vibe", "value": "x", "user_quote": "x"}
    assert extract.validate(raw, {"turn:0": "x"}, CANDS, NOW) == "bad_relation"


def test_quote_not_in_turn_is_dropped():
    raw = raw_stmt(value="peanut allergy", user_quote="allergic to shellfish")
    assert extract.validate(raw, {"turn:0": "She is allergic to peanuts"}, CANDS, NOW) == "bad_quote"


def test_quote_match_ignores_case_and_whitespace():
    raw = raw_stmt(value="peanut allergy", user_quote="ALLERGIC   to peanuts", importance=1)
    out = extract.validate(raw, {"turn:0": "She is allergic to peanuts"}, CANDS, NOW)
    assert not isinstance(out, str) and out.subject_node == 12 and out.importance == 1


def test_model_author_is_ignored_code_sets_author():
    out = extract.validate(raw_stmt(author="@evil"), {"turn:0": "x"}, CANDS, NOW)
    assert not hasattr(out, "author") or out.author != "@evil"


def test_bad_effective_text_drops_statement_only():
    raw = raw_stmt(relation="at_time", effective_text="whenever")
    assert extract.validate(raw, {"turn:0": "x"}, CANDS, NOW) == "bad_date"


def test_good_effective_text_resolves():
    out = extract.validate(raw_stmt(effective_text="from next week"), {"turn:0": "x"}, CANDS, NOW)
    assert out.effective_from.startswith("2026-11-09")


def test_unknown_node_is_dropped():
    assert extract.validate(raw_stmt(node_ref="n99"), {"turn:0": "x"}, CANDS, NOW) == "bad_node"


def test_new_node_needs_name_and_kind():
    assert extract.validate(raw_stmt(node_ref="new"), {"turn:0": "x"}, CANDS, NOW) == "bad_node"
    out = extract.validate(raw_stmt(node_ref="new", node_name="Dentist", node_kind="event"),
                           {"turn:0": "x"}, CANDS, NOW)
    assert out.node_name == "Dentist" and out.node_kind == "event"


def test_standing_rule_keeps_rule():
    rule = {"who_node_ref": "n12", "action": "message", "window_start": "21:00", "window_end": "07:00"}
    out = extract.validate(raw_stmt(relation="standing_rule", rule=rule), {"turn:0": "x"}, CANDS, NOW)
    assert out.rule == rule


def test_parse_returns_error_on_invalid_json():
    assert extract.parse("not json").error == "json_invalid"


def test_parse_reads_fields():
    r = extract.parse(json.dumps({"useful": True, "is_forget": False, "statements": [{"a": 1}]}))
    assert r.error is None and r.useful and not r.is_forget and r.statements == [{"a": 1}]


def test_parse_rejects_non_list_statements():
    assert extract.parse('{"useful": true, "statements": 3}').error == "json_invalid"


def test_validate_all_keeps_good_and_counts_drops():
    good, bad = raw_stmt(), raw_stmt(relation="vibe")
    kept, drops = extract.validate_all([good, bad], {"turn:0": "x"}, CANDS, NOW)
    assert len(kept) == 1 and drops == ["bad_relation"]


def test_build_messages_carries_text_candidates_and_data_rule():
    part = {"turns": [{"role": "user", "content": "Kavya moved it"}, {"role": "assistant", "content": "ok"}]}
    msgs = extract.build_messages(part, CANDS, NOW, HandleInfo("@hiru", None, 330), "prev reply", ["buy milk"])
    text = "\n".join(m["content"] for m in msgs)
    assert "turn:0" in text and "Kavya moved it" in text and "n12" in text and "buy milk" in text
    assert "2026-11-03" in text and "data" in msgs[0]["content"].lower()


def test_turn_texts_for_chat_and_event():
    assert extract.turn_texts({"turns": [{"role": "user", "content": "a"}]}) == {"turn:0": "a"}
    assert extract.turn_texts({"text": "b"}) == {"event:text": "b"}


def test_split_long_text_into_two_parts_under_cap():
    from mem.tokens import estimate
    parts = extract.split_text("नमस्ते " * 3000)
    assert len(parts) == 2 and all(estimate(p) <= 3000 for p in parts)
    assert extract.split_text("short") == ["short"]
