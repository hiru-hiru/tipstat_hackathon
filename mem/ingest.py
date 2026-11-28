"""The /message pipeline: raw store, route, extract or rule-map, write statements, rebuild, log."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from mem import config, envelope, extract, forget, llm as llm_mod, logs, nodes, statements, tokens, tombstones
from mem.guard import redact
from mem.timeutil import TimeParseError, offset_min, parse_ts
from mem.types import HandleInfo

_HHMM = re.compile(r"^\d{1,2}:\d{2}$")
_EPOCH = "1970-01-01T00:00:00+00:00"


@dataclass
class IngestResult:
    stream_id: str
    route: str = ""
    stmts_written: int = 0
    stmts_dropped: int = 0
    calls: int = 0
    error: str | None = None
    forgot: str | None = None      # forget path ("model", "fallback", "none") when the forget flow ran


def _log(kind: str, rec: dict) -> None:
    try:
        logs.write(kind, rec)
    except Exception:
        rec = {k: v for k, v in rec.items() if k != "stream_id" and k != "trigger"}
        try:
            logs.write(kind, rec)
        except Exception:
            pass


def _code(s: str) -> str:
    return re.sub(r"[^a-z]+", "_", s.lower()).strip("_")[:40] or "none"


def _text_and_env(msg: dict) -> tuple[str, dict]:
    if msg.get("type") == "event":
        d = msg.get("data") or {}
        text = d.get("text")
        if not isinstance(text, str):
            text = json.dumps(d, ensure_ascii=False)
        env = {k: v for k, v in msg.items() if k != "data"}
        env["data"] = {k: v for k, v in d.items() if k != "text"}
        return text, env
    turns = msg.get("turns") or []
    text = "\n".join(str(t.get("content", "")) for t in turns)
    return text, {k: v for k, v in msg.items() if k != "turns"}


def _user_text(msg: dict) -> str:
    return "\n".join(str(t.get("content", "")) for t in (msg.get("turns") or []) if t.get("role") == "user")


def _next_seq(conn) -> int:
    return conn.execute("SELECT COALESCE(MAX(seq), 0) FROM raw_messages").fetchone()[0] + 1


def _store_raw(conn, sid: str, seq: int, ts: str, msg: dict, author: str, text: str, env: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO raw_messages(stream_id, seq, ts, type, source, author, text, envelope) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (sid, seq, ts, msg.get("type") if msg.get("type") in ("chat", "event") else "chat",
         msg.get("source"), author, text, json.dumps(env, ensure_ascii=False)))
    conn.execute("DELETE FROM fts_raw WHERE stream_id=?", (sid,))
    conn.execute("INSERT INTO fts_raw(stream_id, text) VALUES (?,?)", (sid, text))
    conn.commit()


def _known_names(conn) -> set[str]:
    out: set[str] = set()
    for name, aliases in conn.execute("SELECT display_name, aliases FROM nodes").fetchall():
        out.add(name)
        out.update(json.loads(aliases))
    return out


def _rebuild(conn, sid: str, now: datetime) -> None:
    t0 = time.time()
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        n_edges, _ = forget.rebuild_edges(conn, now)       # DELETE edges, then insert, one transaction
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    _log("rebuild", {"trigger": sid, "run_ms": round((time.time() - t0) * 1000, 1), "edges_added": n_edges})


def _parts(msg: dict, text: str) -> tuple[list[dict], bool]:
    """The part dicts to send to the model, and whether the middle was dropped."""
    if tokens.estimate(text) <= config.EXTRACT_TEXT_CAP:
        if msg.get("type") == "chat":
            return [{"turns": msg.get("turns") or []}], False
        return [{"text": text}], False
    pieces = extract.split_text(text)
    truncated = tokens.estimate(text) > config.MAX_READ_TOKENS
    if msg.get("type") == "chat":
        return [{"turns": [{"role": "user", "content": p}]} for p in pieces], truncated
    return [{"text": p} for p in pieces], truncated


def _prev_assistant(msg: dict) -> str:
    out = []
    for t in msg.get("turns") or []:
        if t.get("role") == "user":
            break
        if t.get("role") == "assistant":
            out.append(str(t.get("content", "")))
    return "\n".join(out)


def _open_todos(conn) -> list[str]:
    rows = conn.execute("SELECT value FROM statements WHERE relation='todo' AND value IS NOT NULL "
                        "ORDER BY seq DESC LIMIT ?", (extract.MAX_TODOS,)).fetchall()
    return [r[0] for r in rows]


def _resolve_node(conn, st) -> None:
    if st.subject_node == 0:
        kind = st.node_kind
        key = nodes.node_key("item" if kind == "event" else kind, st.node_name)
        st.subject_node = nodes.find_or_create(conn, kind, key, st.node_name)


def _write_statement(conn, st, sid: str, author: str, seq: int, candidates, offset: int,
                     pending: list | None = None) -> None:
    st.stream_id, st.author, st.seq = sid, author, seq
    _resolve_node(conn, st)
    sid_row = statements.insert_statement(conn, st)
    rule = getattr(st, "rule", None)
    if st.relation == "standing_rule" and rule:
        ref = rule.get("who_node_ref")
        who = None
        if isinstance(ref, str) and ref.startswith("n") and ref[1:].isdigit() \
                and any(c.id == int(ref[1:]) for c in candidates):
            who = ref[1:]
        if _HHMM.match(str(rule.get("window_start", ""))) and _HHMM.match(str(rule.get("window_end", ""))):
            if who is None and conn.execute("SELECT 1 FROM nodes WHERE id=? AND kind='person'",
                                            (st.subject_node,)).fetchone():
                who = str(st.subject_node)
            # the rules row is written after rebuild, and only if the statement was accepted (G2)
            if pending is not None:
                pending.append((sid_row, {**rule, "who_node_ref": who, "action": "message"}, offset))


def _commit_rules(conn, pending: list) -> None:
    for sid_row, rule, offset in pending:
        for (sup,) in conn.execute("SELECT support FROM edges WHERE relation='standing_rule'").fetchall():
            if sid_row in json.loads(sup or "[]"):
                statements.insert_rule(conn, sid_row, rule, offset)
                break


def message(conn, tomb, msg: dict, info: HandleInfo, llm) -> IngestResult:
    sid = str(msg.get("id"))
    res = IngestResult(sid)
    text, env = _text_and_env(msg)
    existing = conn.execute("SELECT seq FROM raw_messages WHERE stream_id=?", (sid,)).fetchone()
    seq = existing[0] if existing else (msg.get("seq") if isinstance(msg.get("seq"), int) else _next_seq(conn))
    msg = {**msg, "seq": seq}
    author = envelope.author_of(msg, info)

    # 1. timestamp
    try:
        now = parse_ts(msg.get("ts"))
    except (TimeParseError, TypeError, ValueError):
        last = conn.execute("SELECT ts FROM raw_messages ORDER BY seq DESC LIMIT 1").fetchone()
        _store_raw(conn, sid, seq, last[0] if last else _EPOCH, msg, author, text, env)
        _log("errors", {"stage": "ts_parse", "error": "ts_parse", "fallback_ran": False,
                        "raw_stored": True, "stream_id": sid})
        res.error = "ts_parse"
        return res
    ts = msg["ts"]

    # 2. handles
    info = envelope.infer_handles(info, msg)

    # 3. route and forget rule
    route = envelope.route(msg, info, _known_names(conn))
    res.route = route.kind
    base = {"stream_id": sid, "route": route.kind, "reason": _code(route.reason)}
    if route.forget:
        request = {"stream_id": sid, "text": _user_text(msg), "ts": ts, "seq": seq, "author": author,
                   "envelope": {k: v for k, v in env.items()}}
        try:
            fr = forget.run(conn, tomb, request, llm)
            res.forgot, res.calls = fr.path, 1 if fr.path == "model" else 0
        except Exception:
            _store_raw(conn, sid, seq, ts, msg, author, text, env)
            _log("errors", {"stage": "forget_failed", "error": "exception", "fallback_ran": False,
                            "raw_stored": True, "stream_id": sid})
            res.error = "forget_failed"
        _log("ingest", {**base, "rule": "forget", "raw_stored": True, "stmts_written": 0, "calls": res.calls})
        return res

    # 4/5. raw store, tombstone guard
    names = tombstones.terms(tomb)[0] if tomb is not None else []
    stored = redact(text, names) if names else text
    if stored != text:
        _store_raw(conn, sid, seq, ts, msg, author, stored, {"id": sid, "ts": ts, "type": msg.get("type")})
        _log("ingest", {**base, "reason": "tombstone", "raw_stored": True, "stmts_written": 0, "calls": 0})
        res.route = "raw_only"
        return res
    _store_raw(conn, sid, seq, ts, msg, author, text, env)

    # 6. route
    written = dropped = calls = est_total = 0
    json_ok = True
    truncated = False
    finish = "ok"
    offset = info.offset_min if info.offset_min is not None else offset_min(now)
    is_forget_flag = False
    pending: list = []
    if route.kind == "rule":
        for st in statements.ops_to_statements(msg, info, conn):
            _write_statement(conn, st, sid, author, seq, [], offset, pending)
            written += 1
    elif route.kind == "model":
        parts, truncated = _parts(msg, text)
        kept: list = []
        part_cands: list = []
        for part in parts:
            ptext = " ".join(str(t.get("content", "")) for t in part.get("turns") or []) or part.get("text", "")
            cands = nodes.candidates(conn, ptext, extract.MAX_CANDIDATES)
            msgs = extract.build_messages(part, cands, now, info, _prev_assistant(msg), _open_todos(conn))
            est = tokens.estimate_messages(msgs)
            if calls and (calls >= config.MSG_CALL_BUDGET or est_total + est > config.MSG_TOKEN_BUDGET):
                break
            r = llm_mod.safe_call(llm, "extract", msgs)
            calls += 1
            est_total += r.est_tokens
            if not r.ok:
                _log("errors", {"stage": "extract", "error": r.error or "model_failed",
                                "fallback_ran": False, "raw_stored": True, "stream_id": sid})
                json_ok, finish, res.error = r.error != "json_invalid", "model_failed", r.error
                kept = []
                break
            ex = extract.parse(r.text)
            if ex.error:
                _log("errors", {"stage": "extract", "error": ex.error, "fallback_ran": False,
                                "raw_stored": True, "stream_id": sid})
                json_ok, finish, res.error = False, "model_failed", ex.error
                kept = []
                break
            is_forget_flag = is_forget_flag or ex.is_forget
            ok, drops = extract.validate_all(ex.statements, extract.turn_texts(part), cands, now)
            kept += ok
            part_cands += cands
            dropped += len(drops)
        if finish == "ok" and is_forget_flag and calls < config.MSG_CALL_BUDGET \
                and est_total < config.MSG_TOKEN_BUDGET:
            request = {"stream_id": sid, "text": _user_text(msg), "ts": ts, "seq": seq, "author": author,
                       "envelope": {"id": sid, "ts": ts, "type": msg.get("type")}}
            try:
                fr = forget.run(conn, tomb, request, llm)
                res.forgot, calls = fr.path, calls + (1 if fr.path == "model" else 0)
                res.calls = calls
                _log("ingest", {**base, "rule": "forget_flag", "raw_stored": True, "stmts_written": 0,
                                "calls": calls, "est_tokens": est_total})
                return res
            except Exception:
                _log("errors", {"stage": "forget_failed", "error": "exception", "fallback_ran": False,
                                "raw_stored": True, "stream_id": sid})
        for st in kept:
            _write_statement(conn, st, sid, author, seq, part_cands, offset, pending)
            written += 1
        if msg.get("op") and finish == "ok":
            for st in statements.ops_to_statements(msg, info, conn):
                _write_statement(conn, st, sid, author, seq, [], offset, pending)
                written += 1
    else:
        finish = "no_extraction"

    # 7. rebuild
    if written:
        _rebuild(conn, sid, now)
        _commit_rules(conn, pending)

    # 8. log
    res.stmts_written, res.stmts_dropped, res.calls = written, dropped, calls
    _log("ingest", {**base, "est_tokens": est_total, "finish": finish, "json_ok": json_ok,
                    "stmts_written": written, "stmts_dropped": dropped, "raw_stored": True,
                    "indexed": True, "calls": calls, "truncated": truncated})
    return res
