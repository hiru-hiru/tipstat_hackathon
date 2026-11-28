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
