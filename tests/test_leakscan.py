from pathlib import Path

from mem import forget, leakscan, logs, tombstones
from tests.forget_fixtures import seed

pytest_plugins = ["tests.forget_fixtures"]


def test_scan_finds_planted_term(tmp_path):
    f = tmp_path / "log.jsonl"
    f.write_text('{"x": "Acme"}')
    assert leakscan.scan([f], ["Acme"]) == [str(f)]


def test_scan_walks_directories_and_skips_missing(tmp_path):
    d = tmp_path / "logs"
    d.mkdir()
    (d / "a.jsonl").write_text("acme")
    (d / "b.jsonl").write_text("clean")
    assert leakscan.scan([d, tmp_path / "nope"], ["Acme"]) == [str(d / "a.jsonl")]


def _forget(conn, tomb):
    seed(conn, [{"id": "m016", "text": "Big news: Acme Corp made me a job offer", "stmts": [("item:acme", "detail", "Acme offer")]},
                {"id": "m020", "text": "Gym at 7 pm on Monday"}])
    return forget.run(conn, tomb, {"stream_id": "m050", "text": "forget what I told you about the Acme job offer",
                                   "ts": "2026-11-06T09:00:00+05:30"}, None, forget.fts_candidates)


def test_scan_clean_after_forget_and_vacuum(tmp_db, conn, tomb):
    logs.write("errors", {"stage": "x", "error": "y", "fallback_ran": False, "raw_stored": True})
    res = _forget(conn, tomb)
    assert res.path == "fallback"
    conn.execute("VACUUM")
    paths = [Path(tmp_db["DB_PATH"]), Path(tmp_db["DB_PATH"] + "-journal"), Path(tmp_db["LOG_DIR"])]
    assert leakscan.scan(paths, ["Acme", "offer"]) == []


def test_tombstone_file_is_not_scanned(tmp_db, conn, tomb):
    _forget(conn, tomb)
    assert "Acme Corp" in tombstones.terms(tomb)[0]
    assert Path(tmp_db["TOMBSTONE_PATH"]).read_bytes().find(b"Acme Corp") >= 0
    paths = [Path(tmp_db["DB_PATH"]), Path(tmp_db["DB_PATH"] + "-journal"), Path(tmp_db["LOG_DIR"])]
    assert leakscan.scan(paths, ["Acme"]) == []


def test_leakcheck_tool_exit_codes(tmp_db, conn, tomb, capsys):
    from tools import leakcheck
    _forget(conn, tomb)
    assert leakcheck.main() == 0
    Path(tmp_db["LOG_DIR"], "planted.jsonl").write_text("Acme Corp")
    assert leakcheck.main() == 1
