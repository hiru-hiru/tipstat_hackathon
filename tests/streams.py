import random
from datetime import datetime, timedelta

_WORDS = ("budget review meeting launch invoice café naïve résumé 东京 データ "
          "schedule vendor delivery ₹500 deadline Müller señor update status "
          "contract hotel flight dinner project roadmap").split()


def _text(rng: random.Random) -> str:
    n = rng.randint(40, 300)  # approx tokens
    return " ".join(rng.choice(_WORDS) for _ in range(n))


def make_stream(n_messages: int, start_ts: str, seed: int = 0) -> list:
    """Alternating chat/event messages with ascending timestamps."""
    rng = random.Random(seed)
    ts = datetime.fromisoformat(start_ts)
    out = []
    for i in range(n_messages):
        ts += timedelta(seconds=rng.randint(5, 600))
        kind = "chat" if i % 2 == 0 else "event"
        msg = {"id": f"m{i}", "kind": kind, "ts": ts.isoformat(), "text": _text(rng)}
        if kind == "chat":
            msg["sender"] = rng.choice(["alice", "bob", "carol"])
        else:
            msg["source"] = rng.choice(["calendar", "email", "tracker"])
        out.append(msg)
    return out
