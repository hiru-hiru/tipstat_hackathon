import io
import json
import urllib.error

from mem import worldclient


class _Resp:
    def __init__(self, obj):
        self._b = json.dumps(obj).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_http_400_error_body_is_read_not_raised(monkeypatch):
    def fake(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {},
                                     io.BytesIO(b'{"error": "event is cancelled"}'))
    monkeypatch.setattr(worldclient.urllib.request, "urlopen", fake)
    r = worldclient.call("http://w/t/x", "calendar_update_event", {})
    assert r.ok is False and r.error == "event is cancelled" and r.result is None


def test_call_posts_to_tool_path_and_reads_result(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["url"], seen["body"], seen["timeout"] = req.full_url, json.loads(req.data), timeout
        return _Resp({"result": {"sent": True}})
    monkeypatch.setattr(worldclient.urllib.request, "urlopen", fake)
    r = worldclient.call("http://w/t/x/", "slack_send_message", {"to": "@a", "text": "hi"})
    assert r.ok and r.result == {"sent": True} and r.error is None
    assert seen["url"] == "http://w/t/x/slack_send_message"
    assert seen["body"] == {"to": "@a", "text": "hi"}
    assert seen["timeout"] == 10


def test_call_network_failure_is_a_failed_result(monkeypatch):
    def fake(req, timeout=None):
        raise urllib.error.URLError("down")
    monkeypatch.setattr(worldclient.urllib.request, "urlopen", fake)
    r = worldclient.call("http://w/t/x", "contacts_lookup", {"query": "a"})
    assert r.ok is False and r.error


def test_unreachable_tools_url_is_reported():
    assert worldclient.reachable("http://127.0.0.1:9/t/none") is False


def test_reachable_true_when_schemas_come_back(monkeypatch):
    monkeypatch.setattr(worldclient.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp({"tools": []}))
    assert worldclient.reachable("http://w/t/x") is True


def test_schemas_requested_with_apps_filter(monkeypatch):
    seen = {}
    tools = [{"type": "function", "function": {"name": "contacts_lookup"}}]

    def fake(req, timeout=None):
        seen["url"] = req.full_url
        return _Resp({"tools": tools, "clock": "x"})
    monkeypatch.setattr(worldclient.urllib.request, "urlopen", fake)
    out = worldclient.schemas("http://w/t/x", ["slack", "contacts"])
    assert seen["url"] == "http://w/t/x?apps=slack,contacts"
    assert out == tools
    worldclient.schemas("http://w/t/x", None)
    assert seen["url"] == "http://w/t/x"
