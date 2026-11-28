from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Statement:
    id: int | None
    stream_id: str
    turn: str
    author: str
    subject_node: int
    relation: str
    value: str | None
    effective_from: str
    modality: str
    polarity: str
    user_quote: str | None
    importance: int
    context_node: int | None
    keywords: str
    recorded_at: str
    seq: int


@dataclass
class Edge:
    subject_node: int
    relation: str
    value: str | None
    status: str
    valid_from: str | None
    valid_to: str | None
    changed_by: str | None
    support: list[int]


@dataclass
class Candidate:
    id: int
    kind: str
    key: str
    display_name: str


@dataclass
class Route:
    kind: str
    forget: bool
    reason: str


@dataclass
class HandleInfo:
    user_handle: str | None
    user_email: str | None
    offset_min: int | None
