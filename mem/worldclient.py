"""Plain-HTTP client for the mock world (D21): schemas, tool calls, reachability."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from mem import config


@dataclass
class ToolResult:
    ok: bool
    result: Any
    error: str | None


def _get(url: str, timeout: float):
    with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def schemas(tools_url: str, apps: list[str] | None) -> list[dict]:
    url = tools_url.rstrip("/")
    if apps:
        url += "?apps=" + ",".join(apps)
    body = _get(url, config.TOOL_TIMEOUT_S)
    return body.get("tools", []) if isinstance(body, dict) else list(body)


def reachable(tools_url: str) -> bool:
    try:
        _get(tools_url.rstrip("/") + "?apps=contacts", config.TOOLS_REACHABLE_TIMEOUT_S)
        return True
    except Exception:
        return False


def _body_error(raw: bytes) -> str:
    try:
        obj = json.loads(raw.decode("utf-8"))
        if isinstance(obj, dict) and obj.get("error") is not None:
            return str(obj["error"])
    except Exception:
        pass
    return "tool call failed"


def call(tools_url: str, name: str, args: dict) -> ToolResult:
    req = urllib.request.Request(
        tools_url.rstrip("/") + "/" + name, data=json.dumps(args or {}).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=config.TOOL_TIMEOUT_S) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:
            raw = b""
        return ToolResult(False, None, _body_error(raw) if raw else f"http {e.code}")
    except Exception as e:
        return ToolResult(False, None, f"{type(e).__name__}")
    if isinstance(body, dict) and body.get("error") is not None:
        return ToolResult(False, None, str(body["error"]))
    return ToolResult(True, body.get("result") if isinstance(body, dict) else body, None)
