import json
from pathlib import Path

import pytest

from mem import logs


def test_write_accepts_codes_ids_and_ints(tmp_db):
    logs.write("ingest", {"stream_id": "m014", "route": "model", "est_tokens": 812, "raw_stored": True})
    line = json.loads((Path(tmp_db["LOG_DIR"]) / "ingest.jsonl").read_text().splitlines()[0])
    assert line["stream_id"] == "m014" and "ts" in line


def test_write_rejects_message_text(tmp_db):
    with pytest.raises(logs.LogFieldError):
        logs.write("ingest", {"stream_id": "m014", "note": "Kavya is allergic to peanuts"})


def test_write_rejects_exception_text(tmp_db):
    with pytest.raises(logs.LogFieldError):
        logs.write("errors", {"stage": "llm", "error": "Traceback (most recent call last)"})


def test_write_rejects_wrong_kind_and_unknown_log(tmp_db):
    with pytest.raises(logs.LogFieldError):
        logs.write("ingest", {"est_tokens": True})
    with pytest.raises(logs.LogFieldError):
        logs.write("ingest", {"est_tokens": "12"})
    with pytest.raises(logs.LogFieldError):
        logs.write("nope", {})
    assert not (Path(tmp_db["LOG_DIR"]) / "ingest.jsonl").exists()
