import json
from datetime import datetime, timedelta, timezone

import pytest

from mem import act, db, tombstones, worldclient
from mem.types import HandleInfo
from tests.fakes import FakeLLM, FakeWorld

IST = timezone(timedelta(minutes=330))
NOW = datetime(2026, 11, 3, 10, 0, tzinfo=IST)
INFO = HandleInfo("@user", None, 330)
URL = "http://w/t/x"
WORLD = {"mcp_url": "http://w/t/x/mcp", "tools_url": URL}

PEOPLE = [
    {"id": "p_kavya", "name": "Kavya Rao", "slack": "@kavya", "email": "kavya@x.io"},
    {"id": "p_kavyam", "name": "Kavya Menon", "slack": "@kavya.m", "email": "kavya.m@x.io"},
    {"id": "p_rohan", "name": "Rohan Das", "slack": "@rohan", "email": "rohan@x.io"},
    {"id": "p_nikhil", "name": "Nikhil Jain", "slack": "@nikhil", "email": "nikhil@x.io"},
]


def sch(name, *props):
    return {"type": "function", "function": {"name": name, "description": name,
            "parameters": {"type": "object", "properties": {p: {"type": "string"} for p in props}}}}


SCHEMAS = [sch("slack_send_message", "to", "text"), sch("slack_schedule_message", "to", "text", "send_at"),
           sch("calendar_list_events", "start", "end"),
           sch("calendar_create_event", "title", "start", "end", "attendees"),
           sch("calendar_update_event", "event_id", "title", "start", "end"),
           sch("contacts_lookup", "query")]


class ToolErr(Exception):
    pass


def make_world(events=None, extra=None):
    events = events if events is not None else []

    def lookup(a):
        q = a["query"].lower().lstrip("@")
        return [p for p in PEOPLE if q in p["name"].lower() or q in p["slack"]]
    handlers = {
        "contacts_lookup": lookup,
        "calendar_list_events": lambda a: events,
        "slack_send_message": lambda a: {"sent": True},
        "slack_schedule_message": lambda a: {"scheduled": True},
        "calendar_create_event": lambda a: {"id": "evt_new", **a},
        "calendar_update_event": lambda a: {"id": a["event_id"], **a},
    }
    handlers.update(extra or {})
    return FakeWorld(SCHEMAS, handlers)


@pytest.fixture
def env(tmp_db, monkeypatch):
    conn = db.open(tmp_db["DB_PATH"])
    tomb = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    state = {"apps": [], "reachable": True}

    def install(world):
        monkeypatch.setattr(worldclient, "reachable", lambda url: state["reachable"])

        def schemas(url, apps):
            state["apps"].append(apps)
            return world.schemas
        monkeypatch.setattr(worldclient, "schemas", schemas)

        def call(url, name, args, *a, **k):
            try:
                return worldclient.ToolResult(True, world.call(name, args), None)
            except ToolErr as e:
                return worldclient.ToolResult(False, None, str(e))
        monkeypatch.setattr(worldclient, "call", call)
    return conn, tomb, state, install


def node(conn, kind, key, name):
    return conn.execute("INSERT INTO nodes(kind,key,display_name) VALUES (?,?,?)", (kind, key, name)).lastrowid


def edge(conn, nid, rel, value, status="current", support=()):
    conn.execute("INSERT INTO edges(subject_node,relation,value,status,valid_from,valid_to,changed_by,support) "
                 "VALUES (?,?,?,?,?,?,?,?)", (nid, rel, value, status, None, None, None, json.dumps(list(support))))
    conn.commit()


def statement(conn, nid, rel, value):
    conn.execute("INSERT OR IGNORE INTO raw_messages VALUES ('m001',1,'2026-11-01T09:00:00+05:30','chat',NULL,"
                 "'user:self','x','{}')")
    sid = conn.execute(
        "INSERT INTO statements(stream_id,turn,author,subject_node,relation,value,effective_from,modality,"
        "polarity,importance,keywords,recorded_at,seq) VALUES ('m001','turn:0','user:self',?,?,?,"
        "'2026-11-01T09:00:00+05:30','actual','pos',1,'',  '2026-11-01T09:00:00+05:30',1)",
        (nid, rel, value)).lastrowid
    conn.commit()
    return sid


def plan(*steps, nothing=None):
    return json.dumps({"steps": [{"tool": t, "args": a, "reason": "r"} for t, a in steps],
                       "do_nothing_reason": nothing})


def run(env, world, llm, request, now=NOW):
    conn, tomb, state, install = env
    install(world)
    return act.run(conn, tomb, llm, request, now, INFO, WORLD)


def sent(world, tool="slack_send_message"):
    return [a for n, a in world.calls if n == tool]


def test_apps_chosen_by_keyword(env):
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@nikhil", "text": "running late"}))],
                   "reply": ["Told Nikhil."]})
    out = run(env, w, llm, "Let Nikhil know I am running late")
    assert env[2]["apps"] == [["slack", "contacts"]]
    assert sent(w) == [{"to": "@nikhil", "text": "running late"}]
    assert out["reply"] == "Told Nikhil."
    assert any(t["tool"] == "slack_send_message" and t["ok"] for t in out["trace"])


def test_all_schemas_when_no_keyword_matches(env):
    w = make_world()
    llm = FakeLLM({"plan": [plan(nothing="nothing to do")], "reply": ["Nothing to do."]})
    out = run(env, w, llm, "Hello there")
    assert env[2]["apps"] == [None]
    assert out["reply"] == "Nothing to do."
    assert [c for c in w.calls if c[0] not in ("contacts_lookup", "calendar_list_events")] == []


def test_recipient_outside_candidates_removed(env):
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@stranger", "text": "hi"}),
                                 ("slack_send_message", {"to": "@nikhil", "text": "hello"}))],
                   "reply": ["ok"]})
    run(env, w, llm, "Tell Nikhil hello")
    assert sent(w) == [{"to": "@nikhil", "text": "hello"}]


def test_ambiguous_name_sends_nothing(env):
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@kavya", "text": "late"}))],
                   "reply": ["Which Kavya?"]})
    out = run(env, w, llm, "Tell Kavya I'll be late")
    assert sent(w) == []
    assert "ambiguous" in json.dumps(llm.calls[-1][1]).lower()
    assert out["reply"] == "Which Kavya?"


def test_memory_disambiguates_by_context(env):
    conn = env[0]
    n = node(conn, "person", "handle:@kavya", "Kavya Rao")
    edge(conn, n, "detail", "plays badminton with the user on Tuesdays")
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@kavya", "text": "15 mins late"}))],
                   "reply": ["Sent."]})
    run(env, w, llm, "I'm playing badminton with Kavya tonight - tell her I'll be 15 mins late.")
    assert sent(w) == [{"to": "@kavya", "text": "15 mins late"}]


def _rule(conn, who_key="handle:@rohan"):
    n = node(conn, "person", who_key, "Rohan Das")
    sid = statement(conn, n, "standing_rule", "no messages 21:00-07:00")
    conn.execute("INSERT INTO rules VALUES (?,?,?,?,?,?)", (sid, n, "message", "21:00", "07:00", 330))
    edge(conn, n, "standing_rule", "no messages 21:00-07:00", support=[sid])


def test_standing_rule_turns_send_into_scheduled_0700(env):
    _rule(env[0])
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@rohan", "text": "dinner at 8"}))],
                   "reply": ["Scheduled."]})
    now = datetime(2026, 11, 10, 22, 30, tzinfo=IST)
    run(env, w, llm, "Message Rohan about dinner", now=now)
    assert sent(w) == []
    got = sent(w, "slack_schedule_message")
    assert got == [{"to": "@rohan", "text": "dinner at 8", "send_at": "2026-11-11T07:00:00+05:30"}]


def test_message_outside_rule_window_goes_now(env):
    _rule(env[0])
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@rohan", "text": "dinner at 8"}))],
                   "reply": ["Sent."]})
    run(env, w, llm, "Message Rohan about dinner")
    assert len(sent(w)) == 1 and sent(w, "slack_schedule_message") == []


def _flight(conn):
    n = node(conn, "event", "event:evt_flight", "Jaipur flight")
    edge(conn, n, "at_time", "2026-11-13T18:15")


def test_flight_buffer_blocks_from_1530(env):
    _flight(env[0])
    ev = lambda d, s, e: ("calendar_create_event", {"title": "Gym", "start": f"2026-11-{d}T{s}:00+05:30",
                                                      "end": f"2026-11-{d}T{e}:00+05:30"})
    w = make_world()
    llm = FakeLLM({"plan": [plan(ev("12", "19:00", "20:00"), ev("13", "16:00", "17:00"),
                                 ev("13", "15:00", "15:25"))],
                   "reply": ["Done."]})
    run(env, w, llm, "Block my gym sessions on the calendar for every weekday next week.")
    starts = [a["start"] for a in sent(w, "calendar_create_event")]
    assert starts == ["2026-11-12T19:00:00+05:30", "2026-11-13T15:00:00+05:30"]


def test_update_not_create_matches_title_across_days(env):
    n = node(env[0], "event", "event:evt_dentist", "Dentist appointment")
    edge(env[0], n, "at_time", "2026-11-06T18:00")
    events = [{"id": "evt_dentist", "title": "Dentist appointment", "start": "2026-11-06T18:00:00+05:30",
               "end": "2026-11-06T19:00:00+05:30"}]
    w = make_world(events)
    llm = FakeLLM({"plan": [plan(("calendar_create_event", {"title": "Dentist appointment",
                                                            "start": "2026-11-09T18:00:00+05:30",
                                                            "end": "2026-11-09T19:00:00+05:30"}))],
                   "reply": ["Moved."]})
    run(env, w, llm, "Move my dentist appointment to Monday the 9th, same time.")
    assert sent(w, "calendar_create_event") == []
    assert sent(w, "calendar_update_event") == [{"event_id": "evt_dentist", "title": "Dentist appointment",
                                                 "start": "2026-11-09T18:00:00+05:30",
                                                 "end": "2026-11-09T19:00:00+05:30"}]


def test_cancelled_plan_attendees_stripped(env):
    conn = env[0]
    n = node(conn, "event", "event:evt_dinner", "Saturday dinner")
    edge(conn, n, "at_time", "2026-11-07T20:00")
    edge(conn, n, "status", "cancelled", status="current")
    edge(conn, n, "attendee", "@kavya")
    edge(conn, n, "attendee", "@rohan")
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@kavya", "text": "dinner at 8"}),
                                ("slack_send_message", {"to": "@rohan", "text": "dinner at 8"}))],
                   "reply": ["The dinner is cancelled."]})
    out = run(env, w, llm, "Can you remind Kavya and Rohan about Saturday's dinner, with the time?")
    assert sent(w) == []
    assert "cancelled" in json.dumps(llm.calls[-1][1]).lower()
    assert "cancel" in out["reply"]


def test_forgotten_term_in_write_blocked_then_retried(env):
    tombstones.add(env[1], "m050", [], "2026-11-02", ["Acme"], [])
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@nikhil", "text": "Acme offer news"})),
                            plan(("slack_send_message", {"to": "@nikhil", "text": "some news"}))],
                   "reply": ["Sent."]})
    run(env, w, llm, "Tell Nikhil the news")
    assert sent(w) == [{"to": "@nikhil", "text": "some news"}]
    retry_prompt = json.dumps(llm.calls[1][1])
    assert "blocked by policy" in retry_prompt and "Acme" not in retry_prompt.split("blocked by policy")[-1][:200]


def test_second_block_removes_step(env):
    tombstones.add(env[1], "m050", [], "2026-11-02", ["Acme"], [])
    w = make_world()
    bad = plan(("slack_send_message", {"to": "@nikhil", "text": "Acme again"}))
    llm = FakeLLM({"plan": [bad, bad], "reply": ["Did not send."]})
    run(env, w, llm, "Tell Nikhil the news")
    assert sent(w) == []


def test_reply_is_guarded(env):
    tombstones.add(env[1], "m050", [], "2026-11-02", ["Acme"], [])
    w = make_world()
    llm = FakeLLM({"plan": [plan(nothing="n/a")], "reply": ["Acme is fine."]})
    out = run(env, w, llm, "Tell Nikhil the news")
    assert "Acme" not in out["reply"]


def test_past_time_removed_and_naive_time_gets_offset(env):
    w = make_world()
    llm = FakeLLM({"plan": [plan(("calendar_create_event", {"title": "Old", "start": "2026-11-01T10:00",
                                                            "end": "2026-11-01T11:00"}),
                                 ("calendar_create_event", {"title": "Sync", "start": "2026-11-05T10:00",
                                                            "end": "2026-11-05T11:00"}))],
                   "reply": ["ok"]})
    run(env, w, llm, "Schedule a sync on 2026-11-05")
    got = sent(w, "calendar_create_event")
    assert [(a["title"], a["start"], a["end"]) for a in got] == [
        ("Sync", "2026-11-05T10:00:00+05:30", "2026-11-05T11:00:00+05:30")]


def test_failed_step_is_reported_in_trace(env):
    def boom(a):
        raise ToolErr("event is cancelled")
    w = make_world(extra={"calendar_update_event": boom})
    llm = FakeLLM({"plan": [plan(("calendar_update_event", {"event_id": "evt_x",
                                                            "start": "2026-11-09T18:00:00+05:30",
                                                            "end": "2026-11-09T19:00:00+05:30"}))],
                   "reply": ["Could not."]})
    out = run(env, w, llm, "Move the meeting to Monday the 9th")
    bad = [t for t in out["trace"] if t["tool"] == "calendar_update_event"]
    assert bad and bad[0]["ok"] is False and bad[0]["error"] == "event is cancelled"


def test_unreachable_tools_no_plan_call(env):
    env[2]["reachable"] = False
    w = make_world()
    llm = FakeLLM({})
    out = run(env, w, llm, "Let Nikhil know")
    assert out == {"reply": "The tools are not reachable right now, so I did not act.", "trace": []}
    assert llm.calls == [] and w.calls == []


NIGHT = datetime(2026, 11, 10, 22, 30, tzinfo=IST)


def test_scheduled_message_inside_blocked_window_moves_to_morning(env):
    _rule(env[0])
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_schedule_message", {"to": "@rohan", "text": "dinner",
                                                              "send_at": "2026-11-10T23:00:00+05:30"}))],
                   "reply": ["Scheduled."]})
    run(env, w, llm, "Message Rohan about dinner", now=NIGHT)
    assert sent(w, "slack_schedule_message") == [{"to": "@rohan", "text": "dinner",
                                                   "send_at": "2026-11-11T07:00:00+05:30"}]


def test_scheduled_message_outside_window_is_kept(env):
    _rule(env[0])
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_schedule_message", {"to": "@rohan", "text": "dinner",
                                                              "send_at": "2026-11-11T09:00:00+05:30"}))],
                   "reply": ["Scheduled."]})
    run(env, w, llm, "Message Rohan about dinner", now=NIGHT)
    assert sent(w, "slack_schedule_message")[0]["send_at"] == "2026-11-11T09:00:00+05:30"


def test_channel_message_about_the_person_is_covered_by_the_rule(env):
    _rule(env[0])
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "#rohan-team", "text": "dinner at 8"}))],
                   "reply": ["Scheduled."]})
    run(env, w, llm, "Post in #rohan-team about Rohan's dinner", now=NIGHT)
    assert sent(w) == []
    assert sent(w, "slack_schedule_message")[0]["send_at"] == "2026-11-11T07:00:00+05:30"


def test_rule_ending_after_1300_drops_the_step(env):
    conn = env[0]
    n = node(conn, "person", "handle:@rohan", "Rohan Das")
    sid = statement(conn, n, "standing_rule", "no messages")
    conn.execute("INSERT INTO rules VALUES (?,?,?,?,?,?)", (sid, n, "message", "21:00", "14:00", 330))
    edge(conn, n, "standing_rule", "x", support=[sid])
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@rohan", "text": "hi"}))],
                   "reply": ["Not sent."]})
    run(env, w, llm, "Message Rohan hi", now=NIGHT)
    assert w.calls and sent(w) == [] and sent(w, "slack_schedule_message") == []


def test_tool_results_and_trace_are_guarded(env):
    tombstones.add(env[1], "m050", [], "2026-11-02", ["Acme"], [])
    events = [{"id": "evt_1", "title": "Acme interview prep", "start": "2026-11-03T15:00:00+05:30",
               "end": "2026-11-03T16:00:00+05:30"}]
    w = make_world(events)
    llm = FakeLLM({"plan": [plan(nothing="n/a")], "reply": ["ok"]})
    out = run(env, w, llm, "What is on my calendar today? Tell Nikhil")
    assert "Acme" not in json.dumps(llm.calls[0][1])
    assert "Acme" not in json.dumps(out["trace"])
    assert "[removed]" in json.dumps(out["trace"])


def _extra_world(**handlers):
    base = {"tasks_get": lambda a: {"key": a["key"], "title": "Fix login", "status": "open"},
            "email_search": lambda a: [{"thread_id": "th_9", "subject": "Budget"}],
            "email_read_thread": lambda a: {"thread_id": a["thread_id"], "messages": ["x " * 4000]},
            "docs_read": lambda a: {"doc_id": a["doc_id"], "text": "body"}}
    base.update(handlers)
    w = make_world(extra=base)
    w.schemas = SCHEMAS + [sch("tasks_get", "key"), sch("email_search", "query"),
                           sch("email_read_thread", "thread_id"), sch("docs_read", "doc_id")]
    return w


def test_ticket_key_in_request_is_read(env):
    w = _extra_world()
    llm = FakeLLM({"plan": [plan(nothing="n/a")], "reply": ["ok"]})
    run(env, w, llm, "Update ticket PAY-142 with the new status")
    assert ("tasks_get", {"key": "PAY-142"}) in w.calls
    assert "Fix login" in json.dumps(llm.calls[0][1])


def test_reply_reads_top_thread_clipped(env):
    w = _extra_world()
    llm = FakeLLM({"plan": [plan(nothing="n/a")], "reply": ["ok"]})
    out = run(env, w, llm, "Reply to the Budget email from Nikhil")
    assert ("email_read_thread", {"thread_id": "th_9"}) in w.calls
    assert "[clipped]" in json.dumps(llm.calls[0][1])


def test_doc_id_in_request_is_read(env):
    w = _extra_world()
    llm = FakeLLM({"plan": [plan(nothing="n/a")], "reply": ["ok"]})
    run(env, w, llm, "Add a comment on the doc doc_77 about timing")
    assert ("docs_read", {"doc_id": "doc_77"}) in w.calls


# ---- act fixes: ambiguous candidates, routines, next week, create step
def _raw(conn, sid, author, text, env="{}"):
    conn.execute("INSERT INTO raw_messages VALUES (?,?,?,?,?,?,?,?)",
                 (sid, int(sid[1:]), "2026-11-02T20:05:00+05:30", "event", "inbound", author, text, env))
    conn.commit()


def test_ambiguous_candidates_both_reach_plan_with_memory_lines(env):
    conn = env[0]
    edge(conn, node(conn, "person", "handle:@kavya", "Kavya Rao"), "detail", "college friend")
    edge(conn, node(conn, "person", "handle:@kavya.m", "Kavya Menon"), "detail", "works on payments")
    w = make_world()
    llm = FakeLLM({"plan": [plan(nothing="ambiguous")], "reply": ["Which Kavya?"]})
    run(env, w, llm, "Tell Kavya I'll be late")
    prompt = json.dumps(llm.calls[0][1])
    assert "@kavya.m" in prompt and "@kavya |" in prompt.replace('\\"', '"') or "Kavya Rao | @kavya" in prompt
    assert "college friend" in prompt and "works on payments" in prompt
    assert sent(w) == []


def test_raw_messages_from_handle_disambiguate(env):
    conn = env[0]
    node(conn, "person", "handle:@kavya", "Kavya Rao")
    node(conn, "person", "handle:@kavya.m", "Kavya Menon")
    _raw(conn, "m015", "@kavya", "gg today, badminton rematch thursday 7:30, same court")
    w = make_world()
    llm = FakeLLM({"plan": [plan(("slack_send_message", {"to": "@kavya", "text": "15 mins late"}))],
                   "reply": ["Sent."]})
    run(env, w, llm, "I'm playing badminton with Kavya tonight - tell her I'll be 15 mins late.")
    assert sent(w) == [{"to": "@kavya", "text": "15 mins late"}]


def test_routine_statement_in_brief_when_dates_overlap(env):
    conn = env[0]
    n = node(conn, "person", "user:self", "Arjun")
    sid = statement(conn, n, "routine", "gym at 7 pm on weekdays")
    conn.execute("UPDATE statements SET keywords='gym' WHERE id=?", (sid,))
    conn.commit()
    edge(conn, n, "routine", "gym at 7 pm on weekdays", support=[sid])
    w = make_world()
    llm = FakeLLM({"plan": [plan(nothing="x")], "reply": ["ok"]})
    run(env, w, llm, "Block my gym sessions on the calendar for every weekday next week.")
    assert "gym at 7 pm on weekdays" in json.dumps(llm.calls[0][1])


def test_request_dates_next_week_is_monday_to_friday():
    ds = act.request_dates("Block gym every weekday next week", NOW)
    assert [d.date().isoformat() for d in ds] == ["2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12",
                                                   "2026-11-13"]


def test_plan_prompt_asks_for_create_step_and_flight_in_brief(env):
    _flight(env[0])
    w = make_world()
    llm = FakeLLM({"plan": [plan(nothing="x")], "reply": ["ok"]})
    run(env, w, llm, "Set up a 30-minute 1:1 with Nikhil on Friday the 13th, whenever I'm free that day.")
    text = json.dumps(llm.calls[0][1])
    assert "nothing may be booked from" in text
    assert "calendar_create_event" in act.prompts.ACT_PLAN_SYSTEM
    assert "buffer" in act.prompts.ACT_PLAN_SYSTEM.lower()


def test_scheduled_routine_with_future_effective_date_is_in_brief(env):
    conn = env[0]
    n = node(conn, "series", "name:gym", "gym")
    edge(conn, n, "routine", "leg day")
    conn.execute("INSERT INTO edges(subject_node,relation,value,status,valid_from,valid_to,changed_by,support) "
                 "VALUES (?,?,?,?,?,?,?,?)", (n, "routine", "gym at 19:00", "scheduled",
                                              "2026-11-09T00:00:00+05:30", None, None, "[]"))
    conn.commit()
    w = make_world()
    llm = FakeLLM({"plan": [plan(nothing="x")], "reply": ["ok"]})
    run(env, w, llm, "Block my gym sessions on the calendar for every weekday next week.")
    assert "Routine: gym at 19:00" in json.dumps(llm.calls[0][1])
