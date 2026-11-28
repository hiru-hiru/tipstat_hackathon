"""First-build timing (design open question): 175 messages through add_message with a fast fake model,
then one rebuild on the final state must finish in under 50 ms."""
import json
import time

import memory
from mem import config, forget
from tests.fakes import FakeLLM
from tests.streams import make_stream

N = 175
EMPTY = '{"useful": false, "is_forget": false, "statements": []}'


def _msg(m, i):
    if m["kind"] == "chat":
        return {"id": f"m{i:03d}", "ts": m["ts"], "type": "chat",
                "turns": [{"role": "user", "content": m["text"]}, {"role": "assistant", "content": "Noted."}]}
    return {"id": f"m{i:03d}", "ts": m["ts"], "type": "event", "source": "inbound", "op": "add_message",
            "data": {"id": f"x{i}", "from": f"@{m['source']}", "to": ["@hiru"], "text": m["text"], "ts": m["ts"]}}


def _stmt(i):
    return json.dumps({"useful": True, "is_forget": False, "statements": [{
        "turn": "turn:0", "node_ref": "new", "node_name": f"Topic {i % 40}", "node_kind": "item",
        "relation": "detail", "value": f"value {i}", "effective_text": None, "modality": "actual",
        "polarity": "pos", "user_quote": None, "importance": 1, "keywords": ["topic"],
        "context_node_ref": None, "rule": None}]})


def test_rebuild_under_50ms_on_175_messages(tmp_db, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_db["DB_PATH"])
    monkeypatch.setattr(config, "TOMBSTONE_PATH", tmp_db["TOMBSTONE_PATH"])
    llm = FakeLLM({"extract": [_stmt(i) if i % 3 else EMPTY for i in range(N * 2)]})
    per_call = []
    real = llm.call

    def timed(kind, messages):
        t0 = time.perf_counter()
        out = real(kind, messages)
        per_call.append((time.perf_counter() - t0) * 1000)
        return out
    monkeypatch.setattr("mem.llm.call", timed)

    ms = memory.MemorySystem()
    try:
        stream = make_stream(N, "2026-11-01T08:00:00+05:30", seed=7)
        for i, m in enumerate(stream):
            ms.add_message(_msg(m, i))
        assert ms._conn.execute("SELECT COUNT(*) FROM raw_messages").fetchone()[0] == N
        assert per_call, "the fake model was never called"
        assert max(per_call) < 1.0, f"fake model call took {max(per_call):.3f} ms"
        assert ms._conn.execute("SELECT COUNT(*) FROM statements").fetchone()[0] > 0

        from datetime import datetime
        now = datetime.fromisoformat(stream[-1]["ts"])
        best = float("inf")
        for _ in range(3):
            ms._conn.commit()
            ms._conn.execute("BEGIN IMMEDIATE")
            t0 = time.perf_counter()
            forget.rebuild_edges(ms._conn, now)
            ms._conn.commit()
            best = min(best, (time.perf_counter() - t0) * 1000)
        print(f"\nREBUILD_MS_175={best:.2f}")
        assert best < 50, f"rebuild took {best:.1f} ms"
    finally:
        ms._conn.close()
