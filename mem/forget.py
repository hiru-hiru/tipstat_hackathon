"""Forget flow. Fallback (rule) path only; the model path is added in Task 10 (D11, D12)."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from mem import config, db, guard, leakscan, logs, rebuild, tombstones
from mem.guard import DISTINCT_STOP, STOPWORDS
from mem.types import Statement

_REQUEST_STOP = {"forget", "remember", "delete", "please", "told", "tell", "keep", "everything", "anything"}
_TOKEN = re.compile(r"\w+", re.UNICODE)
_FTS_DDL = (
    "CREATE VIRTUAL TABLE fts_raw USING fts5(stream_id UNINDEXED, text, tokenize='porter unicode61')",
    "CREATE VIRTUAL TABLE fts_stmt USING fts5(statement_id UNINDEXED, text, tokenize='porter unicode61')",
    "CREATE VIRTUAL TABLE fts_node USING fts5(node_id UNINDEXED, text, tokenize='porter unicode61')",
)


@dataclass
class ForgetResult:
    path: str
    targets: list[str] = field(default_factory=list)
    name_terms: list[str] = field(default_factory=list)
    word_terms: list[str] = field(default_factory=list)


def request_words(text: str) -> list[str]:
    out: list[str] = []
    for w in _TOKEN.findall(text.lower()):
        if len(w) >= 4 and w not in STOPWORDS and w not in _REQUEST_STOP and w not in out:
            out.append(w)
    return out


def fts_candidates(conn, words, k: int = config.FORGET_CANDIDATES) -> list[str]:
    if not words:
        return []
    rows = conn.execute(
        "SELECT r.stream_id FROM fts_raw JOIN raw_messages r ON r.stream_id = fts_raw.stream_id "
        "WHERE fts_raw MATCH ? AND r.type != 'forget_request' ORDER BY fts_raw.rank LIMIT ?",
        (db.fts_query(words), k)).fetchall()
    return [r[0] for r in rows]


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 4 and w.endswith("s") else w


def _overlap(words: list[str], text: str) -> tuple[float, list[str]]:
    toks = {_stem(t) for t in _TOKEN.findall(text.lower())}
    matched = [w for w in words if _stem(w) in toks]
    return (len(matched) / len(words) if words else 0.0), matched


def name_terms_of(text: str) -> list[str]:
    """Capitalised tokens (len >= 3, not stopwords, not sentence-initial) joined when adjacent.
    A sentence-initial token counts only as the head of a multi-token capitalised phrase."""
    toks = [(m.start(), m.end(), m.group()) for m in _TOKEN.finditer(text)]
    terms: list[str] = []
    i = 0
    while i < len(toks):
        s, e, w = toks[i]
        cap = w[0].isupper() and len(w) >= 3 and w.lower() not in STOPWORDS
        if not cap:
            i += 1
            continue
        initial = text[:s].rstrip() == "" or text[:s].rstrip()[-1] in ".!?"
        phrase, j = [w], i + 1
        while j < len(toks):
            s2, _, w2 = toks[j]
            if (w2[0].isupper() and len(w2) >= 3 and w2.lower() not in STOPWORDS
                    and text[toks[j - 1][1]:s2].strip() == "" and "\n" not in text[toks[j - 1][1]:s2]):
                phrase.append(w2)
                j += 1
            else:
                break
        if not (initial and len(phrase) == 1):
            term = " ".join(phrase)
            if term not in terms:
                terms.append(term)
        i = j
    return terms


def _rebuild_fts(conn) -> None:
    """Drop and recreate the three FTS tables from surviving rows (D9). No commit."""
    for t in ("fts_raw", "fts_stmt", "fts_node"):
        conn.execute(f"DROP TABLE IF EXISTS {t}")
    for ddl in _FTS_DDL:
        conn.execute(ddl)
    conn.execute("INSERT INTO fts_raw(stream_id, text) SELECT stream_id, text FROM raw_messages")
    for sid, value, quote, kw in conn.execute(
            "SELECT id, value, user_quote, keywords FROM statements").fetchall():
        conn.execute("INSERT INTO fts_stmt(statement_id, text) VALUES (?,?)",
                     (sid, " ".join(x for x in (value, quote, kw) if x)))
    for nid, name, aliases in conn.execute("SELECT id, display_name, aliases FROM nodes").fetchall():
        conn.execute("INSERT INTO fts_node(node_id, text) VALUES (?,?)",
                     (nid, " ".join([name, *json.loads(aliases)])))


def _load_statements(conn) -> list[Statement]:
    rows = conn.execute(
        "SELECT id, stream_id, turn, author, subject_node, relation, value, effective_from, modality, "
        "polarity, user_quote, importance, context_node, keywords, recorded_at, seq FROM statements").fetchall()
    return [Statement(*r) for r in rows]


def _shared_nodes(stmts: list[Statement]) -> set[int]:
    vals: dict[int, set] = {}
    for s in stmts:
        if s.relation == "attendee" and s.value:
            vals.setdefault(s.subject_node, set()).add(s.value.split(":")[0])
    return {n for n, v in vals.items() if len(v) > 1}


def _rebuild_edges(conn, now: datetime) -> tuple[int, int]:
    stmts = _load_statements(conn)
    res = rebuild.rebuild(stmts, _shared_nodes(stmts), now)
    for e in res.edges:
        conn.execute(
            "INSERT INTO edges(subject_node, relation, value, status, valid_from, valid_to, changed_by, support) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (e.subject_node, e.relation, e.value, e.status, e.valid_from, e.valid_to, e.changed_by,
             json.dumps(e.support)))
    return len(res.edges), len(stmts)


def _db_file(conn) -> str:
    for _, name, file in conn.execute("PRAGMA database_list").fetchall():
        if name == "main":
            return file
    return ""


def _store_request(conn, request: dict, text: str) -> None:
    sid = request["stream_id"]
    seq = request.get("seq")
    if seq is None:
        seq = (conn.execute("SELECT COALESCE(MAX(seq), 0) FROM raw_messages").fetchone()[0]) + 1
    env = {k: v for k, v in (request.get("envelope") or {}).items() if k != "text"}
    conn.execute(
        "INSERT OR REPLACE INTO raw_messages(stream_id, seq, ts, type, source, author, text, envelope) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (sid, seq, request.get("ts") or datetime.now(timezone.utc).isoformat(), "forget_request",
         None, request.get("author") or "user:self", text, json.dumps(env)))


def _log(kind: str, rec: dict) -> None:
    try:
        logs.write(kind, rec)
    except Exception:
        pass


def run(conn, tomb, request: dict, llm, candidates_fn=None) -> ForgetResult:
    """Fallback path (the model path arrives in Task 10; llm is accepted and ignored)."""
    t0 = time.time()
    candidates_fn = candidates_fn or fts_candidates
    sid = request["stream_id"]
    text = request.get("text") or ""
    words = request_words(text)
    conn.commit()
    candidate_ids = [c for c in candidates_fn(conn, words) if c != sid]

    targets: list[str] = []
    matched_all: list[str] = []
    target_texts: list[str] = []
    for cid in candidate_ids:
        row = conn.execute("SELECT text FROM raw_messages WHERE stream_id=?", (cid,)).fetchone()
        if row is None:
            continue
        ratio, matched = _overlap(words, row[0])
        if ratio >= config.FORGET_OVERLAP_MIN:
            targets.append(cid)
            target_texts.append(row[0])
            matched_all += [m for m in matched if m not in matched_all]

    if not targets:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _store_request(conn, request, text)
            conn.execute("DELETE FROM fts_raw WHERE stream_id=?", (sid,))
            conn.execute("INSERT INTO fts_raw(stream_id, text) VALUES (?,?)", (sid, text))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        _log("errors", {"stage": "forget_no_target", "error": "no_candidate", "fallback_ran": True,
                        "raw_stored": True, "stream_id": sid})
        return ForgetResult("none", [], [], [])

    names: list[str] = []
    for t in target_texts:
        for n in name_terms_of(t):
            if n not in names:
                names.append(n)
    name_tokens = {w.lower() for n in names for w in n.split()}
    word_terms = [w for w in matched_all if w not in DISTINCT_STOP and w not in name_tokens]
    redact_terms = names + [w for n in names for w in n.split() if len(n.split()) > 1] + word_terms

    qs = ",".join("?" * len(targets))
    now = datetime.now(timezone.utc)
    stmts_removed = conn.execute(f"SELECT COUNT(*) FROM statements WHERE stream_id IN ({qs})",
                                 targets).fetchone()[0]
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"DELETE FROM raw_messages WHERE stream_id IN ({qs})", targets)
        conn.execute("DELETE FROM edges")
        conn.execute(
            "DELETE FROM nodes WHERE id NOT IN (SELECT subject_node FROM statements) "
            "AND id NOT IN (SELECT context_node FROM statements WHERE context_node IS NOT NULL) "
            "AND id NOT IN (SELECT who_node FROM rules WHERE who_node IS NOT NULL)")
        _store_request(conn, request, guard.redact(text, redact_terms))
        n_edges, _ = _rebuild_edges(conn, now)
        _rebuild_fts(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        _log("errors", {"stage": "forget_transaction", "error": "rolled_back", "fallback_ran": True,
                        "raw_stored": False, "stream_id": sid})
        raise

    tombstones.add(tomb, sid, targets, request.get("ts") or now.isoformat(), names, word_terms)

    try:
        conn.execute("VACUUM")
    except Exception:
        _log("errors", {"stage": "forget_vacuum", "error": "vacuum_failed", "fallback_ran": True,
                        "raw_stored": True, "stream_id": sid})

    db_file = _db_file(conn)
    log_dir = os.environ.get("LOG_DIR", config.LOG_DIR)
    hits = leakscan.scan([Path(db_file), Path(db_file + "-journal"), Path(log_dir)],
                         names + list(name_tokens) + word_terms) if db_file else []
    _log("rebuild", {"trigger": sid, "run_ms": round((time.time() - t0) * 1000, 1),
                     "edges_added": n_edges})
    _log("forget", {"request_stream_id": sid, "path": "fallback", "targets": len(targets),
                    "terms_tier1": len(names), "terms_tier2": len(word_terms),
                    "rows_removed": len(targets), "stmts_removed": stmts_removed,
                    "scan_hits": len(hits), "time_ms": int((time.time() - t0) * 1000)})
    return ForgetResult("fallback", targets, names, word_terms)
