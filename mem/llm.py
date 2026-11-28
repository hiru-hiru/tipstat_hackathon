"""Model client (D22): one urllib attempt, no response_format, JSON from the outermost braces."""
import json
import re
import socket
import time
import urllib.request
from dataclasses import dataclass

from mem import config, tokens

# kind -> (max_tokens, timeout seconds)
PARAMS = {
    "extract": (1000, 12),
    "forget": (300, 12),
    "answer": (600, 15),
    "plan": (800, 20),
    "reply": (400, 10),
}
JSON_KINDS = {"extract", "forget", "answer", "plan"}
_FENCE = re.compile(r"```[a-zA-Z0-9_-]*")


@dataclass
class LLMResult:
    ok: bool
    text: str | None
    error: str | None
    latency_ms: int
    est_tokens: int


def _post(body: dict, timeout: float) -> dict:
    url = config.OPENAI_BASE_URL.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {config.OPENAI_API_KEY}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def extract_json(text: str) -> str | None:
    t = _FENCE.sub("", text)
    a, b = t.find("{"), t.rfind("}")
    if a == -1 or b <= a:
        return None
    return t[a:b + 1]


def call(kind: str, messages: list[dict]) -> LLMResult:
    max_tokens, timeout = PARAMS[kind]
    est = tokens.estimate_messages(messages)
    if est > config.MAX_CALL_TOKENS:
        return LLMResult(False, None, "over_cap", 0, est)
    body = {"model": config.MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
    t0 = time.monotonic()

    def done(ok, text, err):
        return LLMResult(ok, text, err, int((time.monotonic() - t0) * 1000), est)

    try:
        resp = _post(body, timeout)
    except (TimeoutError, socket.timeout):
        return done(False, None, "timeout")
    except Exception as e:  # URLError wrapping a timeout counts as timeout
        if isinstance(getattr(e, "reason", None), (TimeoutError, socket.timeout)):
            return done(False, None, "timeout")
        return done(False, None, "http_error")
    try:
        content = resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        content = None
    if not isinstance(content, str) or not content.strip():
        return done(False, None, "empty")
    if kind in JSON_KINDS:
        js = extract_json(content)
        if js is None:
            return done(False, None, "json_invalid")
        return done(True, js, None)
    return done(True, content.strip(), None)


def safe_call(client, kind: str, messages: list[dict]) -> LLMResult:
    """Call `client.call` and always return an LLMResult. Accepts a client that returns a plain
    string (test fakes) or raises: a raised timeout becomes `timeout`, anything else `http_error`."""
    est = tokens.estimate_messages(messages)
    t0 = time.monotonic()

    def done(ok, text, err):
        return LLMResult(ok, text, err, int((time.monotonic() - t0) * 1000), est)

    try:
        r = client.call(kind, messages)
    except (TimeoutError, socket.timeout):
        return done(False, None, "timeout")
    except Exception:
        return done(False, None, "http_error")
    if isinstance(r, LLMResult):
        return r
    if not isinstance(r, str) or not r.strip():
        return done(False, None, "empty")
    js = extract_json(r)
    return done(True, js, None) if js is not None else done(False, None, "json_invalid")
