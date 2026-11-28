import json


def estimate(text: str) -> int:
    ascii_n = sum(1 for ch in text if ord(ch) < 128)
    return max(1, ascii_n // 4 + (len(text) - ascii_n))


def _content(m: dict) -> str:
    c = m.get("content", "")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return str(c or "")


def estimate_messages(messages: list[dict], tools: list | None = None) -> int:
    parts = []
    for m in messages:
        parts.append(_content(m))
        for k in ("name", "tool_call_id"):
            if m.get(k):
                parts.append(str(m[k]))
        if m.get("tool_calls"):
            parts.append(json.dumps(m["tool_calls"], ensure_ascii=False))
    if tools:
        parts.append(json.dumps(tools, ensure_ascii=False))
    return estimate("\n".join(parts))
