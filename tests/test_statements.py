from mem import db, nodes, statements
from mem.types import HandleInfo, Statement

INFO = HandleInfo("@hiru", None, 330)


def _msg(op, data, source="user", mid="m1", ts="2026-11-05T11:00:00+05:30"):
    return {"id": mid, "ts": ts, "type": "event", "source": source, "op": op, "data": data}


def test_cancel_event_maps_to_status_cancelled(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    msg = _msg("cancel_event", {"id": "evt_dinner"}, source="inbound", mid="m030")
    st = statements.ops_to_statements(msg, INFO, conn)
    assert len(st) == 1 and st[0].relation == "status" and st[0].value == "cancelled"


def test_update_event_start_becomes_at_time(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    msg = _msg("update_event", {"id": "evt_dentist", "start": "2026-11-06T18:00",
                                "end": "2026-11-06T18:30"}, mid="m028")
    st = statements.ops_to_statements(msg, INFO, conn)
    assert any(s.relation == "at_time" and s.value == "2026-11-06T18:00/2026-11-06T18:30" for s in st)


def test_rsvp_is_attendee_statement_and_adds(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    msg = _msg("rsvp_event", {"id": "evt_dinner", "response": "declined"}, mid="m040")
    st = statements.ops_to_statements(msg, INFO, conn)
    assert st[0].relation == "attendee" and st[0].value == "@hiru:declined"
    assert st[0].author == "user:self" and st[0].effective_from == msg["ts"]


def test_add_event_statements(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    msg = _msg("add_event", {"id": "e1", "title": "Team lunch", "start": "2026-11-07T12:00",
                             "location": "Cafe", "attendees": ["@a", "@b"]})
    st = statements.ops_to_statements(msg, INFO, conn)
    assert [s.relation for s in st] == ["at_time", "at_place", "attendee", "attendee"]
    assert st[0].value == "2026-11-07T12:00"
    row = conn.execute("SELECT aliases FROM nodes WHERE key='event:e1'").fetchone()
    assert "Team lunch" in row[0]


def test_add_reminder_and_complete(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    st = statements.ops_to_statements(_msg("add_reminder", {"id": "r1", "text": "call mum"}), INFO, conn)
    assert st[0].relation == "todo" and st[0].value == "call mum" and st[0].importance == 1
    done = statements.ops_to_statements(_msg("complete_reminder", {"id": "r1"}, mid="m2"), INFO, conn)
    assert done[0].relation == "status" and done[0].value == "done"
    assert done[0].subject_node == st[0].subject_node


def test_add_task_and_update_task(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    st = statements.ops_to_statements(
        _msg("add_task", {"key": "T-1", "due": "2026-11-10", "owner": "@bo"}, source="inbound"), INFO, conn)
    assert {(s.relation, s.value) for s in st} == {("due", "2026-11-10"), ("owner", "@bo")}
    assert conn.execute("SELECT 1 FROM nodes WHERE key='item:ticket:T-1'").fetchone()
    up = statements.ops_to_statements(
        _msg("update_task", {"key": "T-1", "status": "done"}, source="inbound", mid="m3"), INFO, conn)
    assert [(s.relation, s.value) for s in up] == [("status", "done")]


def test_add_person_creates_node_only(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    st = statements.ops_to_statements(
        _msg("add_person", {"name": "Rahul Menon", "handle": "@rahul"}), INFO, conn)
    assert st == []
    row = conn.execute("SELECT kind, display_name, aliases FROM nodes WHERE key='handle:@rahul'").fetchone()
    assert row[0] == "person" and row[1] == "Rahul Menon" and "@rahul" in row[2]


def test_add_email_creates_no_statement(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    msg = _msg("add_email", {"id": "e1", "from": "rahul@x.com", "to": ["@hiru"], "subject": "Review",
                             "body": "..."}, source="inbound", mid="m041")
    assert statements.ops_to_statements(msg, INFO, conn) == []


def test_unknown_op_creates_nothing_and_does_not_raise(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    msg = _msg("not_a_real_op", {}, source="inbound", mid="m042")
    assert statements.ops_to_statements(msg, INFO, conn) == []


def test_standing_rule_row_is_written(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    conn.execute("INSERT INTO raw_messages(stream_id, seq, ts, type, source, author, text, envelope) "
                 "VALUES ('m50', 1, '2026-11-05T11:00:00+05:30', 'chat', NULL, 'user:self', 'x', '{}')")
    who = nodes.find_or_create(conn, "person", "handle:@rahul", "Rahul")
    subj = nodes.find_or_create(conn, "user", "user:self", "me")
    st = Statement(None, "m50", "m50", "user:self", subj, "standing_rule", "no calls at night",
                   "2026-11-05T11:00:00+05:30", "actual", "pos", None, 2, None, "", "2026-11-05T11:00:00+05:30", 1)
    sid = statements.insert_statement(conn, st)
    statements.insert_rule(conn, sid, {"who_node_ref": who, "action": "message",
                                       "window_start": "21:00", "window_end": "07:00"}, 330)
    assert conn.execute("SELECT window_start, window_end, tz_offset_min, who_node FROM rules").fetchone() \
        == ("21:00", "07:00", 330, who)
