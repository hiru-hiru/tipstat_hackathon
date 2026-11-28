"""Check the database, its journal and the log folder for forgotten terms."""
import os
import sys
from pathlib import Path

from mem import config, leakscan, tombstones


def main() -> int:
    db_path = os.environ.get("DB_PATH", config.DB_PATH)
    log_dir = os.environ.get("LOG_DIR", config.LOG_DIR)
    tomb = tombstones.open(os.environ.get("TOMBSTONE_PATH", config.TOMBSTONE_PATH))
    names, words = tombstones.terms(tomb)
    tomb.close()
    terms = names + words
    hits = leakscan.scan([Path(db_path), Path(db_path + "-journal"), Path(log_dir)], terms)
    for h in hits:
        print(h)
    print(f"{len(hits)} file(s) with hits, {len(terms)} term(s) checked")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
