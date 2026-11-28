from mem.envelope import infer_handles, author_of, is_forget_request, is_short_chat, route
from mem.types import HandleInfo

EMPTY = HandleInfo(None, None, None)


def chat(text, role="user"):
    return {"id": "m001", "ts": "2026-11-03T09:00:00+05:30", "type": "chat",
            "turns": [{"role": role, "content": text}]}


def ev(source, **data):
    return {"id": "m1", "ts": "2026-11-03T10:00:00+05:30", "type": "event",
            "source": source, "op": "add_message", "data": data}


def test_handle_unknown_treats_only_chat_and_user_events_as_user():
    info = infer_handles(EMPTY, {"id": "m002", "ts": "2026-11-03T09:01:00+05:30", "type": "event",
                                 "source": "inbound", "op": "add_message",
                                 "data": {"channel": "#payments-team", "from": "@nikhil", "text": "Migration moved"}})
    assert info.user_handle is None
    assert author_of({"type": "event", "source": "inbound", "data": {"from": "@nikhil"}}, info) == "@nikhil"
    assert author_of(chat("hi"), info) == "user:self"


def test_user_handle_from_first_user_event():
    info = infer_handles(EMPTY, {"id": "m003", "ts": "2026-11-03T09:02:00+05:30", "type": "event",
                                 "source": "user", "op": "add_message", "data": {"from": "@hiru", "to": "@priya", "text": "ok"}})
    assert info.user_handle == "@hiru"


def test_first_user_event_wins():
    info = HandleInfo("@hiru", None, 330)
    assert infer_handles(info, ev("user", **{"from": "@other"})).user_handle == "@hiru"


def test_handle_from_direct_inbound_to():
    info = infer_handles(EMPTY, ev("inbound", **{"from": "@ravi", "to": ["@hiru"], "text": "hey"}))
    assert info.user_handle == "@hiru"
    info = infer_handles(EMPTY, ev("inbound", **{"from": "@ravi", "to": ["@a", "@b"], "text": "hey"}))
    assert info.user_handle is None
    info = infer_handles(EMPTY, ev("inbound", channel="#x", **{"from": "@ravi", "to": "@hiru"}))
    assert info.user_handle is None


def test_email_from_inbound_to():
    info = infer_handles(EMPTY, ev("inbound", channel="email", **{"from": "a@b.com", "to": "me@x.com"}))
    assert info.user_email == "me@x.com"


def test_author_rules():
    info = HandleInfo("@hiru", None, None)
    assert author_of(ev("user"), info) == "user:self"
    assert author_of(ev("assistant"), info) == "user:self"
    assert author_of(ev("inbound"), info) == "inbound:unknown"
    assert author_of(ev("inbound", **{"from": "a@b.com"}), info) == "a@b.com"


def test_forget_rule_matches_forget_phrases_not_dont_forget():
    assert is_forget_request("Please forget what I told you about the job offer")
    assert is_forget_request("forget about the Hyderabad thing")
    assert is_forget_request("Don't keep that")
    assert is_forget_request("delete what I said")
    assert not is_forget_request("Don't forget to buy the gift")


def test_short_chat_is_skipped_when_no_digit_or_name():
    assert is_short_chat([{"role": "user", "content": "ok sure thanks"}])
    assert not is_short_chat([{"role": "user", "content": "Dinner at 8 with Priya"}])
    assert not is_short_chat([{"role": "user", "content": "Yeah sounds good to me then"}])
    assert not is_short_chat([{"role": "user", "content": "ok see Priya"}])


def test_assistant_turn_is_never_counted_for_skip():
    turns = [{"role": "user", "content": "ok"}, {"role": "assistant", "content": "Your dentist is at 5 pm on Thursday"}]
    assert is_short_chat(turns)


def test_route_forget_chat_is_rule():
    r = route(chat("Forget what I told you about the job offer"), HandleInfo("@hiru", None, 330), set())
    assert (r.kind, r.forget) == ("rule", True)


def test_route_chat():
    info = HandleInfo("@hiru", None, 330)
    assert route(chat("ok thanks"), info, set()).kind == "skip"
    assert route(chat("I moved to Pune last week for work"), info, set()).kind == "model"


def test_route_inbound_channel_chatter_is_raw_only():
    r = route({"id": "m010", "ts": "2026-11-03T10:00:00+05:30", "type": "event", "source": "inbound",
               "op": "add_message", "data": {"channel": "#general", "from": "@ravi", "text": "lunch?"}},
              HandleInfo("@hiru", None, 330), set())
    assert r.kind == "raw_only"


def test_route_events():
    info = HandleInfo("@hiru", None, 330)
    assert route(ev("user", text="x"), info, set()).kind == "rule"
    assert route(ev("assistant", text="x"), info, set()).kind == "rule"
    assert route(ev("inbound", to="@hiru", text="hello"), info, set()).kind == "model"
    assert route(ev("inbound", channel="#g", text="ping @hiru"), info, set()).kind == "model"
    assert route(ev("inbound", channel="#g", labels=["newsletter"], text="due 5"), info, set()).kind == "raw_only"
    assert route(ev("inbound", channel="#g", text="Migration moved to Tuesday"), info, {"migration"}).kind == "model"
    assert route(ev("inbound", channel="#g", text="Migration moved"), info, set()).kind == "raw_only"
    assert route(ev("inbound", channel="#g", text="call at 5pm"), info, set()).kind == "model"
    assert route(ev("inbound", channel="#g", text="see you on Monday"), info, set()).kind == "model"
