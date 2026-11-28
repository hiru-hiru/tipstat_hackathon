"""Scan files for forgotten terms (byte search, case-insensitive)."""
from pathlib import Path


def _files(p: Path):
    if p.is_dir():
        for f in sorted(p.rglob("*")):
            if f.is_file():
                yield f
    elif p.is_file():
        yield p


def scan(paths, terms) -> list[str]:
    needles = [t.casefold().encode("utf-8") for t in terms if t]
    hits: list[str] = []
    if not needles:
        return hits
    for p in paths:
        for f in _files(Path(p)):
            try:
                data = f.read_bytes()
            except OSError:
                continue
            low = data.decode("utf-8", errors="ignore").casefold().encode("utf-8")
            if any(n in low or n in data.lower() for n in needles):
                hits.append(str(f))
    return hits
