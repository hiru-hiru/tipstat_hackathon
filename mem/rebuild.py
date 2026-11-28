"""Pure rebuild: statements -> edges + per-statement decision codes. Never touches the database."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from mem.relations import RELATIONS, scope_for
from mem.timeutil import parse_ts
from mem.types import Edge, Statement

USER = "user:self"
_PLANNED_OK = {"at_time", "at_place", "attendee", "status"}
# Facts about a person node survive the cancellation of an event they were tied to.
_PERSON_FACT_RELS = {"attendee", "trait", "relationship", "preference", "standing_rule"}
_GRANTING = {"owner", "attendee"}
_APPLIED = {"accepted", "revert", "scheduled", "restatement"}


@dataclass
class RebuildResult:
    edges: list[Edge] = field(default_factory=list)
    decisions: dict[int, str] = field(default_factory=dict)


def _key(s: Statement):
    return (parse_ts(s.recorded_at), s.seq)


def _eff(s: Statement) -> datetime:
    try:
        return parse_ts(s.effective_from)
    except ValueError:
        return parse_ts(s.recorded_at)


def _num(v: str | None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def rebuild(statements: list[Statement], shared_nodes: set[int], now: datetime) -> RebuildResult:
    edges: list[Edge] = []
    ctx_of: dict[int, int | None] = {}          # id(edge) -> context_node
    decisions: dict[int, str] = {}
    cur: dict[tuple[int, str], Edge] = {}       # single-valued / counter current edge
    sched: dict[tuple[int, str], Edge] = {}     # pending scheduled edge
    replaced_vals: dict[tuple[int, str], set] = {}
    last_changer: dict[tuple[int, str], str] = {}
    spoke: set[tuple[str, int]] = set()         # (author, node) earlier statements
    granted: set[tuple[str, int]] = set()       # owner/attendee handles per node
    touched: set[int] = set()                   # nodes with any earlier statement

    def add_edge(s, value, status, valid_from, relation=None, changed_by=None):
        e = Edge(s.subject_node, relation or s.relation, value, status, valid_from, None,
                 changed_by, [s.id])
        edges.append(e)
        ctx_of[id(e)] = s.context_node
        return e

    def said_evidence(s):
        add_edge(s, f"{s.relation}={s.value}", "current", s.recorded_at, "said", s.author)

    for s in sorted(statements, key=_key):
        rel, node, author = s.relation, s.subject_node, s.author
        kind = RELATIONS[rel][0]
        k = (node, rel)
        is_user = author == USER

        def finish(code, s=s, node=node, author=author, rel=rel):
            decisions[s.id] = code
            spoke.add((author, node))
            touched.add(node)
            if rel in _GRANTING and code in _APPLIED and s.value:
                granted.add((s.value, node))

        if rel == "said":
            add_edge(s, s.value, "current", s.recorded_at, changed_by=author)
            finish("said")
            continue

        # modality gate
        if s.modality != "actual" and not (s.modality == "planned" and rel in _PLANNED_OK):
            said_evidence(s)
            finish("gated_modality")
            continue

        # scope
        scope = scope_for(rel, node in shared_nodes, is_user)
        if not is_user:
            blocked = scope == "P"
            if scope == "Sh" and (node in shared_nodes or (kind == "S" and node in touched)):
                blocked = not ((author, node) in spoke or (author, node) in granted)
            if blocked:
                said_evidence(s)
                finish("blocked_scope")
                continue

        eff = _eff(s)
        if kind == "M":
            for e in edges:
                if (e.subject_node, e.relation, e.value, e.status) == (node, rel, s.value, "current"):
                    e.support.append(s.id)
                    finish("restatement")
                    break
            else:
                e = add_edge(s, s.value, "current", eff.isoformat())
                finish("accepted")
            continue

        old = cur.get(k)
        if kind == "C":
            new_n, old_n = _num(s.value), _num(old.value) if old else None
            if new_n is None:
                said_evidence(s)
                finish("said")
            elif old is None:
                cur[k] = add_edge(s, s.value, "current", eff.isoformat())
                finish("accepted")
            elif old_n is not None and new_n <= old_n:
                old.support.append(s.id)
                finish("restatement")
            else:
                old.status, old.valid_to, old.changed_by = "replaced", eff.isoformat(), author
                cur[k] = add_edge(s, s.value, "current", eff.isoformat())
                finish("accepted")
            continue

        # single-valued
        if old is not None and old.value == s.value:
            old.support.append(s.id)
            finish("restatement")
            continue
        code = "accepted"
        if old is not None and s.value in replaced_vals.get(k, set()) \
                and (is_user or last_changer.get(k) == author):
            code = "revert"
        # a message's own time never makes it future-dated (D4)
        if eff > max(now, parse_ts(s.recorded_at)):
            if k in sched:
                edges.remove(sched[k])
            sched[k] = add_edge(s, s.value, "scheduled", eff.isoformat())
            finish("scheduled")
            continue
        if k in sched:
            edges.remove(sched.pop(k))
        if old is not None:
            old.status, old.valid_to, old.changed_by = "replaced", eff.isoformat(), author
            replaced_vals.setdefault(k, set()).add(old.value)
        cur[k] = add_edge(s, s.value, "current", eff.isoformat())
        last_changer[k] = author
        finish(code)

    # cancel pass: nodes whose current status is 'cancelled' hide their dependents
    cancelled = {n for (n, r), e in cur.items() if r == "status" and e.value == "cancelled"}
    for e in edges:
        if e.status not in ("current", "scheduled") or e.relation == "said":
            continue
        own = e.subject_node in cancelled
        ctx = ctx_of.get(id(e)) in cancelled
        if not (own or ctx):
            continue
        if e.relation == "status" and own:
            continue
        if not own and e.relation in _PERSON_FACT_RELS:
            continue
        e.status = "hidden"
        for sid in e.support:
            decisions[sid] = "hidden_by_cancel"

    return RebuildResult(edges, decisions)
