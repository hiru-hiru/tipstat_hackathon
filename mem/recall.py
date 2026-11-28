"""/answer: code-only candidate retrieval, one model call, guarded output (D13, D14)."""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta

from mem import config, db, guard, logs, prompts, tokens, tombstones

FAIL_TEXT = "I could not produce an answer from memory."
FORGOTTEN_TEXT = "[forgotten at the user's request]"
_STATUS_ORDER = {"current": 0, "scheduled": 1, "cancelled": 2, "replaced": 3}
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_PENDING = re.compile(r"\b(pending|important|left to do|to do|to-do|todo|asked of me|asked me|"
                      r"need to|needs to|remaining|outstanding|should i|must i)\b", re.I)
_COMPUTE = re.compile(r"\b(how many days|days (?:until|left|to|before|away)|what day|which day|weekday|"
                      r"day of the week|how long until)\b", re.I)
_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_ID_REF = re.compile(r"\[(m\d+)\]")
_LINE_CHARS = 400
_question_no = 0


def _words(q: str) -> list[str]:
    norm = guard.normalise(q)
    out = []
    for w in re.findall(r"\w+", norm):
        if len(w) >= 3 and w not in guard.STOPWORDS and w not in out:
            out.append(w)
    return out


def _question_dates(q: str, now) -> set[str]:
    low = q.lower()
    today = now.date()
    out = set(_ISO_DATE.findall(q))
    if re.search(r"\btoday\b|\btonight\b", low):
        out.add(today.isoformat())
    if re.search(r"\btomorrow\b", low):
        out.add((today + timedelta(days=1)).isoformat())
    for i, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", low):
            delta = (i - today.weekday()) % 7
            out.add((today + timedelta(days=delta)).isoformat())
    return out


def _hit_terms(norm_q: str, terms) -> bool:
    padded = f" {norm_q} "
    for t in terms:
        n = guard.normalise(t)
        if n and f" {n} " in padded:
            return True
    return False


def _fts(conn, sql: str, words: list[str]):
    if not words:
        return []
    try:
        return conn.execute(sql, (db.fts_query(words),)).fetchall()
    except Exception:
        return []


def _short(d: str | None) -> str:
    return (d or "")[:10]


class _Ctx:
    """Preloaded lookups for one answer call."""

    def __init__(self, conn):
        self.nodes = {i: n for i, n in conn.execute("SELECT id, display_name FROM nodes")}
        self.stmts = {}
        for r in conn.execute("SELECT id, stream_id, author, subject_node, context_node, importance, "
                              "recorded_at, seq FROM statements"):
            self.stmts[r[0]] = dict(zip(("id", "stream", "author", "node", "ctx", "imp", "at", "seq"), r))
        self.edges = []
        for r in conn.execute("SELECT id, subject_node, relation, value, status, valid_from, valid_to, "
                              "changed_by, support FROM edges WHERE status != 'hidden'"):
            e = dict(zip(("id", "node", "rel", "value", "status", "from", "to", "by", "support"), r))
            try:
                e["support"] = [int(x) for x in json.loads(e["support"])]
            except (ValueError, TypeError):
                e["support"] = []
            self.edges.append(e)
        self.by_stmt: dict[int, list] = {}
        for e in self.edges:
            for s in e["support"]:
                self.by_stmt.setdefault(s, []).append(e)

    def last_support(self, e):
        sup = [self.stmts[s] for s in e["support"] if s in self.stmts]
        return max(sup, key=lambda s: s["seq"]) if sup else None


def _render_edge(ctx: _Ctx, e) -> tuple[str, str, int, int] | None:
    sup = ctx.last_support(e)
    if sup is None:
        return None
    display = ctx.nodes.get(e["node"], "?")
    author, at = sup["author"], _short(sup["at"])
    val = e["value"] or ""
    if e["status"] == "replaced":
        until = _short(e["to"]) or at
        body = f"{e['rel']} was {val} until {until}, changed by {e['by'] or author} on {until}"
    elif e["status"] == "cancelled":
        body = f"cancelled, said by {author}"
    elif e["status"] == "scheduled":
        body = f"{e['rel']} scheduled from {_short(e['from'])}: {val} (said by {author}, {at})"
    else:
        body = f"{e['rel']} {val} (said by {author}, {at})"
    line = f"[{sup['stream']}] {display}: {body}"
    return line[:_LINE_CHARS], sup["stream"], sup["seq"], sup["imp"]


def _computed(items, now, question: str) -> list[str]:
    if not _COMPUTE.search(question):
        return []
    out = []
    for it in items:
        e = it.get("edge")
        if not e or e["rel"] not in ("at_time", "due") or e["status"] not in ("current", "scheduled"):
            continue
        try:
            d = date.fromisoformat(_short(e["value"]))
        except ValueError:
            continue
        delta = (d - now.date()).days
        when = "today" if delta == 0 else f"in {delta} days" if delta > 0 else f"{-delta} days ago"
        out.append(f"Computed: {it['display']} {e['rel']} {d.isoformat()} is a "
                   f"{_WEEKDAYS[d.weekday()].capitalize()}, {when} (today is {now.date().isoformat()})")
        if len(out) >= 5:
            break
    return out


def _candidates(conn, ctx: _Ctx, question: str, now) -> list[dict]:
    words = _words(question)
    score: dict[int, float] = {}

    def bump(e, s):
        score[e["id"]] = min(score.get(e["id"], 0.0), s)

    for sid, rank in _fts(conn, "SELECT statement_id, rank FROM fts_stmt WHERE fts_stmt MATCH ? "
                                "ORDER BY rank LIMIT 60", words):
        for e in ctx.by_stmt.get(int(sid), []):
            bump(e, -1.0)  # a full-text hit is one tier; bm25 noise would reorder equal statuses
    stream_hits = [r for r in _fts(conn, "SELECT stream_id, rank FROM fts_raw WHERE fts_raw MATCH ? "
                                         "ORDER BY rank LIMIT 30", words)]
    rank_of = {s: r for s, r in stream_hits}
    for st in ctx.stmts.values():
        if st["stream"] in rank_of:
            for e in ctx.by_stmt.get(st["id"], []):
                bump(e, -1.0)
    matched_nodes = set()
    for nid, rank in _fts(conn, "SELECT node_id, rank FROM fts_node WHERE fts_node MATCH ? "
                                "ORDER BY rank LIMIT 20", words):
        matched_nodes.add(int(nid))
    # nodes of directly matched edges also count as matched for one-step neighbours
    direct = [e for e in ctx.edges if e["id"] in score]
    near_nodes = matched_nodes | {e["node"] for e in direct}
    for e in ctx.edges:
        if e["id"] in score:
            continue
        sup = [ctx.stmts[s] for s in e["support"] if s in ctx.stmts]
        in_matched = e["node"] in matched_nodes or any(s["ctx"] in matched_nodes for s in sup)
        if in_matched:
            bump(e, -0.5)
        elif e["node"] in near_nodes or any(s["ctx"] in near_nodes for s in sup):
            bump(e, 0.0)
    dates = _question_dates(question, now)
    if dates:
        for e in ctx.edges:
            if e["rel"] in ("at_time", "due") and _short(e["value"]) in dates:
                bump(e, -0.25)
    if _PENDING.search(question):
        for e in ctx.edges:
            sup = [ctx.stmts[s] for s in e["support"] if s in ctx.stmts]
            if e["status"] == "current" and (e["rel"] in ("todo", "request", "suggestion")
                                              or any(s["imp"] >= 2 for s in sup)):
                bump(e, -0.1)
    items = []
    for e in ctx.edges:
        if e["id"] not in score:
            continue
        r = _render_edge(ctx, e)
        if r is None:
            continue
        line, stream, seq, imp = r
        items.append({"line": line, "stream": stream, "edge": e, "display": ctx.nodes.get(e["node"], "?"),
                      "ids": [f"e{e['id']}"] + [f"s{s}" for s in e["support"]],
                      "key": (score[e["id"]], _STATUS_ORDER.get(e["status"], 4), -seq, -imp)})
    items.sort(key=lambda it: it["key"])
    rules = []
    for sid, who in conn.execute("SELECT statement_id, who_node FROM rules"):
        st = ctx.stmts.get(sid)
        if st is None:
            continue
        val = conn.execute("SELECT relation, value FROM statements WHERE id=?", (sid,)).fetchone()
        name = ctx.nodes.get(who) or ctx.nodes.get(st["node"], "?")
        line = f"[{st['stream']}] {name}: {val[0]} {val[1] or ''} (said by {st['author']}, {_short(st['at'])})"
        rules.append({"line": line[:_LINE_CHARS], "stream": st["stream"], "edge": None, "display": name,
                      "ids": [f"s{sid}"], "key": (-1e9, 0, 0, 0)})
    cap = config.RECALL_CANDIDATES_MAX
    rules = rules[:cap]
    return (rules + items)[:cap]


def _unwrap(res):
    """Accept a plain str (test fake) or an LLMResult. Return text or None."""
    if isinstance(res, str):
        return res
    if getattr(res, "ok", False) and isinstance(getattr(res, "text", None), str):
        return res.text
    return None


def _parse_answer(text: str) -> str:
    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and isinstance(obj.get("answer"), str):
            return obj["answer"].strip()
    except (ValueError, TypeError):
        pass
    return text.strip()


def _evidence(conn, stream_ids, names, words, banned) -> list[dict]:
    out, seen = [], set()
    for sid in stream_ids:
        if sid in seen or sid in banned:
            continue
        seen.add(sid)
        row = conn.execute("SELECT text FROM raw_messages WHERE stream_id=?", (sid,)).fetchone()
        if not row:
            continue
        text, how = guard.clean_answer(row[0], names, words)
        if how == "fixed_reply":
            continue
        out.append({"message_id": sid, "text": text})
    return out


def _answer(conn, tomb, llm, question: str, now, meta: dict) -> dict:
    question = question or ""
    names, words = tombstones.terms(tomb)
    norm_q = guard.normalise(question)
    banned = set(tombstones.targets(tomb))
    if _hit_terms(norm_q, names) or _hit_terms(norm_q, words):
        ev = [{"message_id": t, "text": FORGOTTEN_TEXT} for t in tombstones.targets(tomb)]
        meta.update(tombstone_hit=True, abstained=True)
        return {"answer": guard.FIXED_REPLY, "evidence": ev, "trace": []}

    ctx = _Ctx(conn)
    items = _candidates(conn, ctx, question, now)
    computed = _computed(items, now, question)
    lines, used, budget = [], [], config.RECALL_LINES_TOKENS
    for ln in computed:
        budget -= tokens.estimate(ln)
        lines.append(ln)
    for it in items:
        cost = tokens.estimate(it["line"])
        if cost > budget:
            break
        budget -= cost
        lines.append(it["line"])
        used.append(it)

    def build(lines, q):
        header = (f"Today is {now.strftime('%A')} {now.date().isoformat()}.\n"
                  f"Question: {q}\n\nMemory lines:\n")
        return [{"role": "system", "content": prompts.ANSWER_SYSTEM},
                {"role": "user", "content": header + ("\n".join(lines) if lines else "(none)")}]

    # count the input before sending; drop the lowest-ranked lines, then clip the question (D8, G8)
    spent = 0
    while tokens.estimate_messages(build(lines, question)) > config.ANSWER_TOKEN_BUDGET - spent and lines:
        lines.pop()
        if used and len(lines) < len(computed) + len(used):
            used.pop()
    while tokens.estimate_messages(build(lines, question)) > config.ANSWER_TOKEN_BUDGET - spent \
            and len(question) > 40:
        question = question[:len(question) * 3 // 4]
    messages = build(lines, question)
    trace = [i for it in used for i in it["ids"]]
    meta.update(retrieved_ids=len(used), est_tokens=tokens.estimate_messages(messages),
                current=sum(1 for it in used if it["edge"] and it["edge"]["status"] in ("current", "scheduled")),
                replaced=sum(1 for it in used if it["edge"] and it["edge"]["status"] == "replaced"),
                abstained=not used)
    top = [it["stream"] for it in used[:3]]
    if not top:  # nothing derived yet: fall back to raw full-text hits
        top = [r[0] for r in _fts(conn, "SELECT stream_id FROM fts_raw WHERE fts_raw MATCH ? "
                                        "ORDER BY rank LIMIT 3", _words(question))]
    try:
        text = _unwrap(llm.call("answer", messages))
    except Exception:
        text = None
    ans = _parse_answer(text) if text else ""
    if not ans:
        meta.update(fallback=True, abstained=True)
        return {"answer": FAIL_TEXT, "evidence": _evidence(conn, top, names, words, banned),
                "trace": trace}
    ans, how = guard.clean_answer(ans, names, words)
    meta["guard"] = how
    cited = [s for s in _ID_REF.findall(ans) if s in {it["stream"] for it in used}]
    return {"answer": ans, "evidence": _evidence(conn, cited + top, names, words, banned)[:3],
            "trace": trace}


def answer(conn, tomb, llm, question: str, now) -> dict:
    global _question_no
    _question_no += 1
    t0 = time.monotonic()
    meta = {"question_no": _question_no, "tombstone_hit": False, "retrieved_ids": 0, "current": 0,
            "replaced": 0, "est_tokens": 0, "guard": "none", "abstained": False, "fallback": False}
    try:
        return _answer(conn, tomb, llm, question, now, meta)
    finally:
        try:
            logs.write("answer", {**meta, "latency_ms": int((time.monotonic() - t0) * 1000)})
        except Exception:
            pass
