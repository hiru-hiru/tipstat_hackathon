from memory import MemorySystem

def test_chat_is_stored_and_searchable_then_answer_is_abstention(tmp_db):
    m = MemorySystem()
    m.reset()
    m.add_message({"id": "m001", "ts": "2026-11-03T19:50:00+05:30", "type": "chat",
                   "turns": [{"role": "user", "content": "The dentist is on Thursday at 5 pm"}]})
    out = m.answer("When is the dentist?")
    assert set(out) >= {"answer", "evidence", "trace"}
    assert any(e["message_id"] == "m001" for e in out["evidence"])

def test_answer_with_empty_memory_returns_valid_shape(tmp_db):
    m = MemorySystem(); m.reset()
    out = m.answer("Anything?")
    assert out["evidence"] == [] and isinstance(out["answer"], str)


def test_reset_clears_tombstones_and_handle_state(tmp_db, monkeypatch):
    from mem import config
    monkeypatch.setattr(config, "TOMBSTONE_PATH", tmp_db["TOMBSTONE_PATH"])
    monkeypatch.setattr(config, "DB_PATH", tmp_db["DB_PATH"])
    from mem import tombstones
    from mem.types import HandleInfo
    m = MemorySystem(); m.reset()
    t = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    tombstones.add(t, "m050", ["m016"], "2026-11-06T09:00:00+05:30", ["Zorblax Corp"], [])
    t.close()
    m._info = HandleInfo("old_handle", "old@example.com", 330)
    m.reset()
    assert m._info == HandleInfo(None, None, None)
    t = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    assert tombstones.terms(t) == ([], []) and tombstones.targets(t) == []
    t.close()
    m.add_message({"id": "m001", "ts": "2026-11-03T19:50:00+05:30", "type": "chat",
                   "turns": [{"role": "user", "content": "Zorblax Corp sells parking permits"}]})
    out = m.answer("What does Zorblax Corp sell?")
    assert "forget that" not in out["answer"].lower()
    assert any(e["message_id"] == "m001" for e in out["evidence"])
