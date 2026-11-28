"""Your memory system. This file is deliberately empty - the design is the competition.

The server loads this class and calls these four methods. Keep the signatures; everything
inside is yours. Any storage, any retrieval, any structure.

Every LLM call must go through the helper below, which uses OPENAI_BASE_URL /
OPENAI_API_KEY / MODEL from the environment. At evaluation those point at our proxy, which
allows one model, 8,000 input tokens per call, and a budget per message, question and job
(RULES.md section 5).
"""
from __future__ import annotations

import json
import os
import re
import threading
import urllib.request

from mem import config, db, logs
from mem.types import HandleInfo

BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
API_KEY = os.environ.get("OPENAI_API_KEY", "")
MODEL = os.environ.get("MODEL", "deepseek/deepseek-v4.1-flash")

# IMPORTANT - the allowed model is a reasoning model. If you call it with a small
# max_tokens it will spend the whole budget on reasoning and return EMPTY content.
# Our proxy sets reasoning effort to "none" for you, so through OPENAI_BASE_URL you get
# normal replies at any max_tokens. If you ever call OpenRouter directly in development,
# either pass reasoning={"effort": "none"} yourself or allow 1500+ max_tokens.



def llm(messages, max_tokens: int = 500, temperature: float = 0.2) -> str:
    """One chat completion through the allowed model. Do not call any other provider."""
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps({"model": MODEL, "messages": messages,
                         "max_tokens": max_tokens, "temperature": temperature}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"},
        method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())["choices"][0]["message"]["content"] or ""


ABSTAIN = "I could not find that in what I was told."


def _text_of(message: dict):
    """Return (author, source, text, envelope) for one inbound message."""
    if message.get("type") == "event":
        data = message.get("data") or {}
        text = data.get("text")
        if not isinstance(text, str):
            text = json.dumps(data, ensure_ascii=False)
        env = dict(message)
        env["data"] = {k: v for k, v in data.items() if k != "text"}
        return str(data.get("from") or message.get("source") or "unknown"), message.get("source"), text, env
    turns = message.get("turns") or []
    text = "\n".join(str(t.get("content", "")) for t in turns)
    env = dict(message)
    env["turns"] = [{k: v for k, v in t.items() if k != "content"} for t in turns]
    return "user:self", None, text, env


class MemorySystem:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conn = db.open(config.DB_PATH)
        self._info = HandleInfo(None, None, None)

    def reset(self) -> None:
        """Wipe everything. Called once before a run starts."""
        with self._lock:
            self._conn.close()
            db.reset(config.DB_PATH)
            self._conn = db.open(config.DB_PATH)
            for suffix in ("", "-journal", "-wal", "-shm"):
                try:
                    os.remove(str(config.TOMBSTONE_PATH) + suffix)
                except FileNotFoundError:
                    pass
            self._info = HandleInfo(None, None, None)

    def add_message(self, message: dict) -> None:
        """Run the ingest pipeline (raw store, rules, one model call at most). Never raises.

        Handle and offset knowledge persists across messages in self._info; if the
        pipeline itself fails, the raw message is still stored (fallback below).
        """
        try:
            from mem import envelope, ingest, llm as mem_llm, timeutil, tombstones
            with self._lock:
                try:
                    self._info = envelope.infer_handles(self._info, message)
                    self._info = HandleInfo(self._info.user_handle, self._info.user_email,
                                            timeutil.offset_min(timeutil.parse_ts(message.get("ts"))))
                except Exception:
                    pass
                tomb = tombstones.open(config.TOMBSTONE_PATH)
                try:
                    ingest.message(self._conn, tomb, message, self._info, mem_llm)
                finally:
                    tomb.close()
            return
        except Exception as exc:
            # record why the pipeline failed (class name only, never the text), then store raw
            try:
                cls = re.sub(r"[^a-z_]", "", type(exc).__name__.lower())[:40] or "unknown"
                logs.write("errors", {"stage": "ingest", "error": cls, "fallback_ran": True,
                                      "stream_id": str(message.get("id", ""))[:10]})
            except Exception:
                pass
            self._store_raw_fallback(message)

    def _store_raw_fallback(self, message: dict) -> None:
        """Store the raw message and index it. Never raises."""
        try:
            author, source, text, env = _text_of(message)
            with self._lock:
                c = self._conn
                seq = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM raw_messages").fetchone()[0]
                c.execute("INSERT INTO raw_messages VALUES (?,?,?,?,?,?,?,?)",
                          (message["id"], seq, message.get("ts", ""), message["type"], source,
                           author, text, json.dumps(env, ensure_ascii=False)))
                c.execute("INSERT INTO fts_raw(stream_id, text) VALUES (?, ?)", (message["id"], text))
                c.commit()
        except Exception:
            try:
                self._conn.rollback()
            except Exception:
                pass
            try:
                logs.write("errors", {"stage": "raw_store", "error": "store_failed", "raw_stored": False})
            except Exception:
                pass

    def answer(self, question: str) -> dict:
        """Recall from memory; on any internal error fall back to raw-text hits."""
        try:
            from datetime import datetime, timezone

            from mem import llm as mem_llm, recall, timeutil, tombstones
            with self._lock:
                row = self._conn.execute("SELECT MAX(ts) FROM raw_messages").fetchone()
                try:
                    now = timeutil.parse_ts(row[0])
                except Exception:
                    now = datetime.now(timezone.utc)
                tomb = tombstones.open(config.TOMBSTONE_PATH)
                try:
                    return recall.answer(self._conn, tomb, mem_llm, question, now)
                finally:
                    tomb.close()
        except Exception:
            return self._fallback_answer(question)

    def _fallback_answer(self, question: str) -> dict:
        """Model-free fallback: top raw-text hits as evidence, honest abstention."""
        words = re.findall(r"\w+", question or "")
        evidence = []
        if words:
            try:
                with self._lock:
                    rows = self._conn.execute(
                        "SELECT r.stream_id, r.text FROM fts_raw f JOIN raw_messages r "
                        "ON r.stream_id=f.stream_id WHERE fts_raw MATCH ? ORDER BY rank LIMIT 3",
                        (db.fts_query(words),)).fetchall()
                evidence = [{"message_id": sid, "text": t} for sid, t in rows]
            except Exception:
                evidence = []
        return {"answer": ABSTAIN, "evidence": evidence, "trace": []}

    def act(self, request: str, world: dict) -> dict:
        """Plan, check, execute and reply through mem.act (Task 12)."""
        from datetime import datetime

        from mem import act, llm as llm_mod, timeutil, tombstones
        from mem.types import HandleInfo
        with self._lock:
            row = self._conn.execute("SELECT ts FROM raw_messages ORDER BY seq DESC LIMIT 1").fetchone()
            try:
                now = timeutil.parse_ts(row[0])
            except Exception:
                now = datetime.now().astimezone()
            tomb = tombstones.open(config.TOMBSTONE_PATH)
            try:
                return act.run(self._conn, tomb, llm_mod, request, now,
                               HandleInfo(None, None, timeutil.offset_min(now)), world)
            finally:
                tomb.close()
