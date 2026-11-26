"""Append-only audit log of human decisions (JSON Lines).

Logs WHO decided WHAT about WHICH column. It never stores data values, so the
log itself contains no personal data.
"""
import json
from datetime import datetime, timezone
from pathlib import Path


def log_event(path, **fields) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **fields}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event) + "\n")
    return event


def read_log(path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
