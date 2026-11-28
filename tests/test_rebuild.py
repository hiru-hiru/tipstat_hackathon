# tests/test_rebuild.py
from datetime import datetime
from mem.rebuild import rebuild
from mem.types import Statement
from mem.timeutil import parse_ts

NOW = parse_ts("2026-11-07T09:00:00+05:30")

def st(i, rel, value, author="user:self", node=1, ts="2026-11-03T19:50:00+05:30", modality="actual", ctx=None, eff=None):
    return Statement(id=i, stream_id=f"m{i:03d}", turn="turn:0", author=author, subject_node=node,
                     relation=rel, value=value, effective_from=eff or ts, modality=modality, polarity="pos",
                     user_quote=None, importance=0, context_node=ctx, keywords="", recorded_at=ts, seq=i)

def current(res, rel):
    return [e for e in res.edges if e.relation == rel and e.status == "current"]

def test_single_valued_new_value_replaces_old():
    res = rebuild([st(1, "at_time", "2026-11-05T17:00"),
                   st(2, "at_time", "2026-11-06T18:00", ts="2026-11-03T20:25:00+05:30")], set(), NOW)
    assert [e.value for e in current(res, "at_time")] == ["2026-11-06T18:00"]
    assert res.decisions[2] == "accepted"

def test_revert_counts_as_change_when_author_is_user():
    res = rebuild([st(1, "at_time", "A"), st(2, "at_time", "B"), st(3, "at_time", "A")], set(), NOW)
    assert res.decisions[3] == "revert"

def test_tentative_does_not_replace():
    res = rebuild([st(1, "at_time", "A"), st(2, "at_time", "B", modality="tentative")], set(), NOW)
    assert [e.value for e in current(res, "at_time")] == ["A"]
    assert res.decisions[2] == "gated_modality"

def test_friend_cannot_change_personal_rule():           # CUJ 6
    res = rebuild([st(1, "preference", "no work after 8pm"),
                   st(2, "preference", "9 pm is fine", author="@priya")], set(), NOW)
    assert [e.value for e in current(res, "preference")] == ["no work after 8pm"]
    assert res.decisions[2] == "blocked_scope"

def test_shared_change_accepted_when_author_has_earlier_statement_on_node():   # CUJ 2, D3
    shared = {5}
    res = rebuild([st(1, "due", "2026-11-20", node=5),                              # user
                   st(2, "due", "2026-11-20", author="@nikhil", node=5),            # first Nikhil statement: said
                   st(3, "due", "2026-11-24", author="@nikhil", node=5, ts="2026-11-08T10:00:00+05:30")],
                  shared, NOW)
    assert res.decisions[2] == "blocked_scope"
    assert [e.value for e in current(res, "due")] == ["2026-11-24"]

def test_stranger_without_prior_statement_changes_nothing():
    res = rebuild([st(1, "due", "2026-11-20", node=5), st(2, "due", "2026-11-24", author="@stranger", node=5)], {5}, NOW)
    assert [e.value for e in current(res, "due")] == ["2026-11-20"]

def test_cancel_hides_dependents_but_not_person_facts():
    res = rebuild([st(1, "at_time", "2026-11-07T20:00", node=2),
                   st(2, "attendee", "@kavya", node=2),
                   st(3, "trait", "peanut allergy", node=9, ctx=2),                 # about a person
                   st(4, "status", "cancelled", node=2)], {2}, NOW)
    assert all(e.status != "current" for e in res.edges if e.subject_node == 2 and e.relation == "at_time")
    assert [e for e in res.edges if e.relation == "at_time"][0].status == "hidden"
    assert res.decisions[1] == "hidden_by_cancel"
    assert any(e.relation == "status" and e.value == "cancelled" and e.status == "current" for e in res.edges)
    assert any(e.relation == "trait" and e.status == "current" for e in res.edges)

def test_future_effective_date_is_scheduled_and_keeps_current():
    res = rebuild([st(1, "routine", "gym 19:00"),
                   st(2, "routine", "gym 20:00 from 9 Nov", ts="2026-11-03T20:00:00+05:30",
                      eff="2026-11-09T00:00:00+05:30")], set(), NOW)
    # with NOW = 7 Nov, a change effective 9 Nov is scheduled
    s2 = [e for e in res.edges if e.relation == "routine"]
    assert any(e.status == "scheduled" and e.value == "gym 20:00 from 9 Nov" for e in s2)
    assert [e.value for e in current(res, "routine")] == ["gym 19:00"]
    assert res.decisions[2] == "scheduled"

def test_reschedule_to_earlier_date_replaces_when_effective_is_message_time():   # D4, Stage 8 M4
    res = rebuild([st(1, "at_time", "2026-11-09T10:00"), st(2, "at_time", "2026-11-06T10:00")], set(), NOW)
    assert [e.value for e in current(res, "at_time")] == ["2026-11-06T10:00"]

def test_restatement_adds_support_only():
    res = rebuild([st(1, "at_time", "A"), st(2, "at_time", "A", ts="2026-11-03T21:00:00+05:30")], set(), NOW)
    assert res.decisions[2] == "restatement"
    assert 2 in [e for e in current(res, "at_time")][0].support

def test_every_statement_gets_a_decision_code():
    res = rebuild([st(1, "at_time", "A"), st(2, "said", "x", author="@a")], set(), NOW)
    assert set(res.decisions) == {1, 2}

def test_rebuild_is_pure():
    s = [st(1, "at_time", "A"), st(2, "at_time", "B")]
    assert rebuild(s, set(), NOW) == rebuild(s, set(), NOW)


def test_planned_may_replace_time_but_not_preference():
    res = rebuild([st(1, "at_time", "A"), st(2, "at_time", "B", modality="planned"),
                   st(3, "preference", "x"), st(4, "preference", "y", modality="planned")], set(), NOW)
    assert [e.value for e in current(res, "at_time")] == ["B"]
    assert [e.value for e in current(res, "preference")] == ["x"]
    assert res.decisions[4] == "gated_modality"

def test_gated_and_blocked_are_kept_as_said_evidence():
    res = rebuild([st(1, "preference", "x"), st(2, "preference", "y", author="@priya")], set(), NOW)
    assert any(e.relation == "said" and 2 in e.support and e.changed_by == "@priya" for e in res.edges)

def test_multi_valued_adds_and_counter_keeps_highest():
    res = rebuild([st(1, "trait", "a"), st(2, "trait", "b"), st(3, "progress", "40"),
                   st(4, "progress", "9"), st(5, "progress", "60")], set(), NOW)
    assert sorted(e.value for e in current(res, "trait")) == ["a", "b"]
    assert [e.value for e in current(res, "progress")] == ["60"]

def test_superseded_edge_is_closed_with_valid_to_and_changed_by():
    res = rebuild([st(1, "at_time", "A"), st(2, "at_time", "B", ts="2026-11-04T10:00:00+05:30")], set(), NOW)
    old = [e for e in res.edges if e.value == "A"][0]
    assert old.status == "replaced" and old.valid_to == "2026-11-04T10:00:00+05:30" and old.changed_by == "user:self"

def test_attendee_statement_grants_involvement():
    res = rebuild([st(1, "due", "2026-11-20", node=5),
                   st(2, "attendee", "@nikhil", node=5),
                   st(3, "due", "2026-11-24", author="@nikhil", node=5)], {5}, NOW)
    assert res.decisions[3] == "accepted"

def test_revert_by_stranger_is_plain_accept_not_revert():
    res = rebuild([st(1, "due", "A", node=5), st(2, "due", "B", node=5),
                   st(3, "owner", "@n", node=5), st(4, "due", "A", author="@n", node=5)], {5}, NOW)
    assert res.decisions[4] != "revert"


def test_stranger_on_unshared_node_is_blocked_scope():
    res = rebuild([st(1, "due", "2026-11-20", node=5), st(2, "due", "2026-11-24", author="@stranger", node=5)],
                  set(), NOW)
    assert res.decisions[2] == "blocked_scope"
    assert [e.value for e in current(res, "due")] == ["2026-11-20"]


def test_first_statement_on_a_new_node_by_non_user_is_accepted():
    res = rebuild([st(1, "due", "2026-11-24", author="@tracker", node=7)], set(), NOW)
    assert res.decisions[1] == "accepted"
