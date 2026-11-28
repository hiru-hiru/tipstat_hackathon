"""Op-to-statement mapping (D2) and statement/rule persistence."""
from __future__ import annotations

from mem import envelope, nodes
from mem.types import HandleInfo, Statement


def _s(v) -> str:
    return str(v).strip()


def _handle_of(a) -> str | None:
    if isinstance(a, dict):
        a = a.get("handle") or a.get("id") or a.get("email")
    return _s(a) if a else None


def _event_node(conn, d: dict) -> int:
    eid = _s(d.get("id", ""))
    nid = nodes.find_or_create(conn, "event", nodes.node_key("event", eid), d.get("title") or eid)
    if d.get("title"):
        nodes.attach_alias(conn, nid, _s(d["title"]))
    return nid


def _todo_node(conn, d: dict) -> int:
    tid = _s(d.get("id", ""))
    return nodes.find_or_create(conn, "todo", "todo:" + tid, d.get("text") or tid)


def _task_node(conn, d: dict) -> int:
    key = _s(d.get("key") or d.get("id") or "")
    return nodes.find_or_create(conn, "item", "item:ticket:" + key, d.get("title") or key)


def _importance(d: dict) -> int:
    try:
        return max(0, min(3, int(d["priority"])))
    except (KeyError, TypeError, ValueError):
        return 1


def ops_to_statements(msg: dict, info: HandleInfo, conn) -> list[Statement]:
    op = msg.get("op")
    d = msg.get("data") or {}
    ts = msg.get("ts")
    author = envelope.author_of(msg, info)
    sid = str(msg.get("id"))
    seq = int(msg.get("seq") or 0)
    out: list[Statement] = []

    def mk(node, rel, value, importance=0, kw=""):
        out.append(Statement(None, sid, sid, author, node, rel, value, ts, "actual", "pos",
                             None, importance, None, kw, ts, seq))

    if op == "add_event":
        n = _event_node(conn, d)
        kw = _s(d.get("title") or "")
        if d.get("start"):
            mk(n, "at_time", _s(d["start"]), kw=kw)
        if d.get("location"):
            mk(n, "at_place", _s(d["location"]), kw=kw)
        for a in d.get("attendees") or []:
            h = _handle_of(a)
            if h:
                mk(n, "attendee", h, kw=kw)
    elif op == "update_event":
        n = _event_node(conn, d)
        kw = _s(d.get("title") or "")
        if d.get("start") or d.get("end"):
            val = f"{d.get('start') or ''}/{d.get('end') or ''}" if d.get("end") else _s(d["start"])
            mk(n, "at_time", val, kw=kw)
        if d.get("location"):
            mk(n, "at_place", _s(d["location"]), kw=kw)
        if d.get("status"):
            mk(n, "status", _s(d["status"]), kw=kw)
    elif op == "cancel_event":
        mk(_event_node(conn, d), "status", "cancelled")
    elif op == "rsvp_event":
        handle = _s(d.get("handle") or d.get("from") or info.user_handle or author)
        mk(_event_node(conn, d), "attendee", f"{handle}:{_s(d.get('response', ''))}")
    elif op == "add_reminder":
        mk(_todo_node(conn, d), "todo", _s(d.get("text", "")), importance=_importance(d),
           kw=_s(d.get("text", "")))
    elif op == "complete_reminder":
        mk(_todo_node(conn, d), "status", "done")
    elif op == "add_task":
        n = _task_node(conn, d)
        if d.get("due"):
            mk(n, "due", _s(d["due"]))
        if d.get("owner"):
            mk(n, "owner", _s(d["owner"]))
    elif op == "update_task":
        n = _task_node(conn, d)
        for rel in ("due", "owner", "status"):
            if d.get(rel):
                mk(n, rel, _s(d[rel]))
    elif op == "add_person":
        handle = d.get("handle")
        name = _s(d.get("name") or handle or "")
        if name or handle:
            nid = nodes.find_or_create(conn, "person", nodes.node_key("person", name, handle=handle), name)
            for alias in (d.get("name"), handle):
                if alias:
                    nodes.attach_alias(conn, nid, _s(alias))
    return out


def insert_statement(conn, st: Statement) -> int:
    cur = conn.execute(
        "INSERT INTO statements(stream_id, turn, author, subject_node, relation, value, effective_from, "
        "modality, polarity, user_quote, importance, context_node, keywords, recorded_at, seq) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (st.stream_id, st.turn, st.author, st.subject_node, st.relation, st.value, st.effective_from,
         st.modality, st.polarity, st.user_quote, st.importance, st.context_node, st.keywords,
         st.recorded_at, st.seq))
    sid = cur.lastrowid
    text = " ".join(x for x in (st.value, st.user_quote, st.keywords) if x)
    conn.execute("INSERT INTO fts_stmt(statement_id, text) VALUES (?,?)", (sid, text))
    conn.commit()
    return sid


def insert_rule(conn, statement_id: int, rule: dict, offset_min: int) -> None:
    who = None
    ref = rule.get("who_node_ref")
    if ref is not None:
        try:
            row = conn.execute("SELECT id FROM nodes WHERE id=?", (int(ref),)).fetchone()
        except (TypeError, ValueError):
            row = None
        who = row[0] if row else None
    conn.execute(
        "INSERT OR REPLACE INTO rules(statement_id, who_node, action, window_start, window_end, tz_offset_min) "
        "VALUES (?,?,?,?,?,?)",
        (statement_id, who, rule.get("action") or "message", rule["window_start"], rule["window_end"],
         offset_min))
    conn.commit()
