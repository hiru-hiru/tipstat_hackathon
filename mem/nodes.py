"""Node identity, lookup and alias handling."""
import json
import re
import unicodedata

from mem import db
from mem.types import Candidate


def _normalise(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw).casefold()
    s = "".join(ch for ch in s if not unicodedata.category(ch).startswith("P"))
    return " ".join(s.split())


def node_key(kind: str, raw: str, handle: str | None = None) -> str:
    if handle:
        return "handle:" + handle.strip().lower()
    if kind == "event":
        r = raw.strip()
        # D5: an event is keyed by its event id; the caller passes the id, never free text
        if r:
            return "event:" + r
    norm = _normalise(raw)
    if kind == "person" and norm and " " not in norm:
        return "mention:" + norm
    return "name:" + norm


def _fts_text(display_name: str, aliases: list[str]) -> str:
    return " ".join([display_name, *aliases])


def find_or_create(conn, kind: str, key: str, display_name: str) -> int:
    row = conn.execute("SELECT id FROM nodes WHERE key=?", (key,)).fetchone()
    if row:
        return row[0]
    cur = conn.execute("INSERT INTO nodes(kind, key, display_name) VALUES (?,?,?)",
                       (kind, key, display_name))
    nid = cur.lastrowid
    conn.execute("INSERT INTO fts_node(node_id, text) VALUES (?,?)",
                 (nid, _fts_text(display_name, [])))
    conn.commit()
    return nid


def candidates(conn, text: str, k: int = 5) -> list[Candidate]:
    words = [w for w in re.findall(r"\w+", text) if len(w) >= 3]
    if not words:
        return []
    rows = conn.execute(
        "SELECT n.id, n.kind, n.key, n.display_name FROM fts_node "
        "JOIN nodes n ON n.id = fts_node.node_id "
        "WHERE fts_node MATCH ? ORDER BY fts_node.rank LIMIT ?",
        (db.fts_query(words), k)).fetchall()
    return [Candidate(*r) for r in rows]


def attach_alias(conn, node_id: int, alias: str) -> None:
    row = conn.execute("SELECT display_name, aliases FROM nodes WHERE id=?", (node_id,)).fetchone()
    if row is None:
        raise KeyError(node_id)
    aliases = json.loads(row[1])
    if alias in aliases:
        return
    aliases.append(alias)
    conn.execute("UPDATE nodes SET aliases=? WHERE id=?", (json.dumps(aliases), node_id))
    conn.execute("DELETE FROM fts_node WHERE node_id=?", (node_id,))
    conn.execute("INSERT INTO fts_node(node_id, text) VALUES (?,?)",
                 (node_id, _fts_text(row[0], aliases)))
    conn.commit()
