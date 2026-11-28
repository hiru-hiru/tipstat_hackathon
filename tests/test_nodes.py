from mem import db, nodes

def test_find_or_create_is_idempotent(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    a = nodes.find_or_create(conn, "person", "handle:@kavya", "Kavya Rao")
    b = nodes.find_or_create(conn, "person", "handle:@kavya", "Kavya Rao")
    assert a == b

def test_candidates_finds_by_name_and_alias(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    rid = nodes.find_or_create(conn, "person", "handle:@kavya", "Kavya Rao")
    nodes.attach_alias(conn, rid, "badminton Kavya")
    got = nodes.candidates(conn, "badminton with Kavya tonight")
    assert [c.id for c in got] == [rid]

def test_bare_first_name_stays_unresolved(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    rid = nodes.find_or_create(conn, "person", "mention:kavya", "Kavya (no handle yet)")
    row = conn.execute("SELECT key FROM nodes WHERE id=?", (rid,)).fetchone()
    assert row[0] == "mention:kavya"

def test_alias_idempotent_and_short_text(tmp_db):
    conn = db.open(tmp_db["DB_PATH"])
    rid = nodes.find_or_create(conn, "person", "handle:@a", "Anika")
    nodes.attach_alias(conn, rid, "Ani")
    nodes.attach_alias(conn, rid, "Ani")
    import json
    assert json.loads(conn.execute("SELECT aliases FROM nodes WHERE id=?", (rid,)).fetchone()[0]) == ["Ani"]
    assert nodes.candidates(conn, "to be") == []
