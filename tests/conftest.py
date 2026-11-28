import pytest


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    db = tmp_path / "memory.db"
    tomb = tmp_path / "tombstones.db"
    logs = tmp_path / "memory-logs"
    logs.mkdir()
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.setenv("TOMBSTONE_PATH", str(tomb))
    monkeypatch.setenv("LOG_DIR", str(logs))
    return {"DB_PATH": str(db), "TOMBSTONE_PATH": str(tomb), "LOG_DIR": str(logs)}
