from mem import tombstones


def test_add_and_read_back(tmp_db):
    t = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    tombstones.add(t, "m050", ["m016"], "2026-11-05", ["Acme Corp"], ["offer"])
    tombstones.add(t, "m060", ["m020", "m016"], "2026-11-06", ["Acme Corp", "Beta"], ["gym"])
    assert tombstones.terms(t) == (["Acme Corp", "Beta"], ["offer", "gym"])
    assert tombstones.targets(t) == ["m016", "m020"]


def test_empty_file_has_no_terms(tmp_db):
    t = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    assert tombstones.terms(t) == ([], []) and tombstones.targets(t) == []


def test_persists_across_reopen(tmp_db):
    t = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    tombstones.add(t, "m050", ["m016"], "2026-11-05", ["Acme"], [])
    t.close()
    t2 = tombstones.open(tmp_db["TOMBSTONE_PATH"])
    assert tombstones.terms(t2) == (["Acme"], [])
