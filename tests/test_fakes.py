from tests.fakes import FakeLLM, FakeWorld
import pytest

def test_fake_llm_returns_scripted_reply_and_records_call():
    llm = FakeLLM({"extract": ['{"useful": false}']})
    assert llm.call("extract", [{"role": "user", "content": "hi"}]) == '{"useful": false}'
    assert llm.calls[0][0] == "extract"

def test_fake_llm_raises_scripted_exception():
    llm = FakeLLM({"answer": [TimeoutError("slow")]})
    with pytest.raises(TimeoutError):
        llm.call("answer", [])

def test_make_stream_has_requested_count_and_ascending_ts():
    from tests.streams import make_stream
    msgs = make_stream(50, "2026-11-03T09:00:00+05:30")
    assert len(msgs) == 50
    assert msgs == sorted(msgs, key=lambda m: m["ts"])
