"""Structured logs. Only typed, non-free-text fields are allowed."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from mem import config


class LogFieldError(ValueError):
    pass


_CODE = re.compile(r"^[a-z_]{1,40}$")
_ID = re.compile(r"^(m\d{1,5}|s\d{1,7}|n\d{1,7}|e\d{1,7})$")

SCHEMAS = {
    "ingest": {"stream_id": "id", "route": "code", "reason": "code", "rule": "code",
               "est_tokens": "int", "latency_ms": "int", "finish": "code", "json_ok": "bool",
               "stmts_written": "int", "stmts_dropped": "int", "raw_stored": "bool",
               "indexed": "bool", "calls": "int", "truncated": "bool"},
    "rebuild": {"trigger": "id", "run_ms": "float", "stmt_id": "id", "decision": "code",
                "edges_added": "int", "edges_closed": "int", "edges_hidden": "int"},
    "answer": {"question_no": "int", "tombstone_hit": "bool", "retrieved_ids": "int",
               "current": "int", "replaced": "int", "est_tokens": "int", "latency_ms": "int",
               "guard": "code", "abstained": "bool", "fallback": "bool"},
    "act": {"request_no": "int", "apps": "int", "brief_items": "int", "plan_calls": "int",
            "est_tokens": "int", "tool": "code", "tool_ok": "bool", "guard_block": "code",
            "stop": "code", "time_ms": "int", "steps_run": "int"},
    "forget": {"request_stream_id": "id", "path": "code", "targets": "int", "terms_tier1": "int",
               "terms_tier2": "int", "rows_removed": "int", "stmts_removed": "int",
               "scan_hits": "int", "time_ms": "int"},
    "errors": {"stage": "code", "error": "code", "fallback_ran": "bool", "raw_stored": "bool",
               "stream_id": "id"},
}


def _ok(kind: str, v) -> bool:
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "int":
        return isinstance(v, int) and not isinstance(v, bool)
    if kind == "float":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if kind == "code":
        return isinstance(v, str) and bool(_CODE.match(v))
    if kind == "id":
        return isinstance(v, str) and bool(_ID.match(v))
    if kind == "ts":
        if not isinstance(v, str):
            return False
        try:
            datetime.fromisoformat(v)
            return True
        except ValueError:
            return False
    return False


def write(log: str, record: dict) -> None:
    schema = SCHEMAS.get(log)
    if schema is None:
        raise LogFieldError(f"unknown log: {log}")
    for k, v in record.items():
        kind = schema.get(k)
        if kind is None:
            raise LogFieldError(f"field not allowed in {log}: {k}")
        if not _ok(kind, v):
            raise LogFieldError(f"bad {kind} value for {log}.{k}")
    out = dict(record)
    out["ts"] = datetime.now(timezone.utc).isoformat()
    d = Path(os.environ.get("LOG_DIR", config.LOG_DIR))
    d.mkdir(parents=True, exist_ok=True)
    with open(d / f"{log}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
