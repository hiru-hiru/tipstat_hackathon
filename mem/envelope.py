"""Envelope rules: handles, author, routing, forget and skip rules."""
from __future__ import annotations

import re
from dataclasses import replace

from mem.config import SHORT_TURN_WORDS
from mem.types import HandleInfo, Route

_FORGET = re.compile(
    r"((?<!don't )(?<!dont )(?<!don’t )forget (what|about|that|everything|the)|don'?t keep (that|this|it)|delete what i (said|told))",
    re.IGNORECASE,
)
_CHANGE_WORDS = {"moved", "cancelled", "changed", "due", "deadline", "postponed"}
_QUIET_LABELS = {"notification", "update", "newsletter"}
_DATE_WORDS = {
    "today", "tomorrow", "tonight", "yesterday",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "june", "july", "august",
    "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
}
_WORD = re.compile(r"[A-Za-z0-9']+")


def _data(msg: dict) -> dict:
    return msg.get("data") or {}


def _to_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return [str(value)]


def _is_email(addr: str) -> bool:
    return "@" in addr and not addr.startswith("@")


def infer_handles(info: HandleInfo, msg: dict) -> HandleInfo:
    """Return info updated from msg. First evidence wins."""
    if msg.get("type") != "event":
        return info
    d = _data(msg)
    handle, email = info.user_handle, info.user_email
    if msg.get("source") == "user":
        frm = d.get("from")
        if handle is None and frm and not _is_email(str(frm)):
            handle = str(frm)
        if email is None and frm and _is_email(str(frm)):
            email = str(frm)
    elif msg.get("source") == "inbound":
        to = _to_list(d.get("to"))
        if len(to) == 1:
            if email is None and _is_email(to[0]):
                email = to[0]
            elif handle is None and not d.get("channel") and not _is_email(to[0]):
                handle = to[0]
    if handle == info.user_handle and email == info.user_email:
        return info
    return replace(info, user_handle=handle, user_email=email)


def author_of(msg: dict, info: HandleInfo) -> str:
    if msg.get("type") == "chat":
        return "user:self"
    if msg.get("source") in ("user", "assistant"):
        return "user:self"
    frm = _data(msg).get("from")
    return str(frm) if frm else "inbound:unknown"


def is_forget_request(text: str) -> bool:
    return bool(_FORGET.search(text or ""))


def is_short_chat(turns: list[dict]) -> bool:
    user_turns = [t for t in turns if t.get("role") == "user"]
    if not user_turns:
        return False
    for t in user_turns:
        text = t.get("content") or ""
        words = text.split()
        if len(words) >= SHORT_TURN_WORDS:
            return False
        if any(c.isdigit() for c in text):
            return False
        if any(w[:1].isupper() for w in words[1:]):
            return False
    return True


def _mentions_user(text: str, info: HandleInfo) -> bool:
    low = text.lower()
    if "@user" in low:
        return True
    return bool(info.user_handle and info.user_handle.lower() in low)


def _labels(d: dict) -> set[str]:
    out = set()
    for key in ("labels", "label"):
        out.update(s.lower() for s in _to_list(d.get(key)))
    return out


def route(msg: dict, info: HandleInfo, known_names: set[str]) -> Route:
    if msg.get("type") == "chat":
        turns = msg.get("turns") or []
        if any(t.get("role") == "user" and is_forget_request(t.get("content") or "") for t in turns):
            return Route("rule", True, "forget request")
        if is_short_chat(turns):
            return Route("skip", False, "short chat")
        return Route("model", False, "chat")

    d = _data(msg)
    source = msg.get("source")
    if source in ("user", "assistant") and msg.get("op"):
        return Route("rule", False, f"{source} event")

    text = str(d.get("text") or "")
    to = _to_list(d.get("to"))
    direct = not d.get("channel") and len(to) == 1
    if direct or _mentions_user(text, info):
        return Route("model", False, "addressed to user")
    if _labels(d) & _QUIET_LABELS:
        return Route("raw_only", False, "quiet label")

    tokens = [w.lower() for w in _WORD.findall(text)]
    low = text.lower()
    has_change = any(t in _CHANGE_WORDS for t in tokens)
    names = {n.lower() for n in known_names if n}
    if has_change and any(n in low for n in names):
        return Route("model", False, "change about known name")
    if any(c.isdigit() for c in text) or any(t in _DATE_WORDS for t in tokens):
        return Route("model", False, "date or number")
    return Route("raw_only", False, "inbound chatter")
