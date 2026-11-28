from mem import llm


def _reply(text):
    return lambda body, timeout: {"choices": [{"message": {"content": text}}]}


def test_fenced_json_is_extracted(monkeypatch):
    monkeypatch.setattr(llm, "_post", _reply("```json\n{\"useful\": true}\n```"))
    r = llm.call("extract", [{"role": "user", "content": "hi"}])
    assert r.ok and r.text == '{"useful": true}'


def test_empty_content_is_error(monkeypatch):
    monkeypatch.setattr(llm, "_post", _reply(""))
    assert llm.call("extract", [{"role": "user", "content": "hi"}]).error == "empty"


def test_timeout_is_returned_not_raised(monkeypatch):
    def boom(body, timeout):
        raise TimeoutError()
    monkeypatch.setattr(llm, "_post", boom)
    assert llm.call("answer", [{"role": "user", "content": "x"}]).error == "timeout"


def test_other_failure_is_http_error(monkeypatch):
    def boom(body, timeout):
        raise OSError("down")
    monkeypatch.setattr(llm, "_post", boom)
    assert llm.call("answer", [{"role": "user", "content": "x"}]).error == "http_error"


def test_over_cap_is_refused_without_sending(monkeypatch):
    called = []
    monkeypatch.setattr(llm, "_post", lambda b, t: called.append(1) or {})
    r = llm.call("extract", [{"role": "user", "content": "a" * 40000}])
    assert r.error == "over_cap" and called == []


def test_body_and_timeout_follow_d22(monkeypatch):
    seen = {}

    def post(body, timeout):
        seen["body"], seen["timeout"] = body, timeout
        return {"choices": [{"message": {"content": "{}"}}]}
    monkeypatch.setattr(llm, "_post", post)
    r = llm.call("plan", [{"role": "user", "content": "x"}])
    assert r.ok and r.est_tokens >= 1 and r.latency_ms >= 0
    assert seen["timeout"] == 20
    b = seen["body"]
    assert b["max_tokens"] == 800 and b["temperature"] == 0
    assert set(b) == {"model", "messages", "max_tokens", "temperature"}


def test_reply_without_braces_is_json_invalid(monkeypatch):
    monkeypatch.setattr(llm, "_post", _reply("sorry, no"))
    assert llm.call("forget", [{"role": "user", "content": "x"}]).error == "json_invalid"


def test_free_text_kind_returns_text_unparsed(monkeypatch):
    monkeypatch.setattr(llm, "_post", _reply("Hello there"))
    r = llm.call("reply", [{"role": "user", "content": "x"}])
    assert r.ok and r.text == "Hello there"


def test_malformed_response_shape_is_empty(monkeypatch):
    monkeypatch.setattr(llm, "_post", lambda b, t: {})
    assert llm.call("extract", [{"role": "user", "content": "x"}]).error == "empty"
