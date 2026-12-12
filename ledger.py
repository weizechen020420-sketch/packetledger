"""Append-only receipt log and first-observation projection in SQLite."""
import json
import re
import sqlite3
from collections import Counter

LABEL = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
LIMITS = {
    "seq": (1, 1_000_000), "sent_ms": (0, 253402300799999),
    "recv_ms": (0, 253402300799999), "ma": (-10**9, 10**9),
    "mv": (0, 10**9), "temp_dc": (-2731, 10**5),
}
LABELS = ("device", "boot", "receipt")
FIELDS = set(LABELS) | set(LIMITS)
PAYLOAD = ("sent_ms", "mv", "ma", "temp_dc")
LATE_MS = 15000
CURRENT_MA = 8000
TEMPERATURE_DC = 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS receipts (
    ordinal INTEGER PRIMARY KEY,
    receipt TEXT UNIQUE NOT NULL,
    device TEXT NOT NULL, boot TEXT NOT NULL,
    seq INTEGER NOT NULL CHECK (seq > 0),
    sent_ms INTEGER NOT NULL, recv_ms INTEGER NOT NULL,
    mv INTEGER NOT NULL, ma INTEGER NOT NULL, temp_dc INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('sample', 'duplicate', 'conflict')),
    canonical TEXT NOT NULL REFERENCES receipts(receipt)
);
CREATE UNIQUE INDEX IF NOT EXISTS first_sample
ON receipts(device, boot, seq) WHERE kind = 'sample';
CREATE VIEW IF NOT EXISTS samples AS
SELECT * FROM receipts WHERE kind = 'sample';
"""


def validate(event):
    if not isinstance(event, dict) or set(event) != FIELDS:
        raise ValueError("expected fields: " + ", ".join(sorted(FIELDS)))
    for field in LABELS:
        value = event[field]
        if not isinstance(value, str) or not LABEL.fullmatch(value):
            raise ValueError(f"invalid {field}: use 1–64 ASCII letters, digits or ._:-")
    for field, (lo, hi) in LIMITS.items():
        if type(event[field]) is not int or not lo <= event[field] <= hi:
            raise ValueError(f"invalid {field}: expected integer {lo}..{hi}")
    if event["recv_ms"] < event["sent_ms"]:
        raise ValueError("recv_ms precedes sent_ms")


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def read_jsonl(lines):
    for n, line in enumerate(lines, 1):
        try:
            event = json.loads(line, object_pairs_hook=_unique_fields)
            validate(event)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"line {n}: {exc}") from exc
        yield event


def connect(path=":memory:"):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA)
    except Exception:
        db.close()
        raise
    return db


def ingest(db, events):
    """Atomically append receipts. Equal timestamps are resolved by input order."""
    added = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        end = db.execute("SELECT recv_ms FROM receipts ORDER BY ordinal DESC LIMIT 1").fetchone()
        last = end[0] if end else -1
        for event in events:
            validate(event)
            rid = event["receipt"]
            known = db.execute("SELECT * FROM receipts WHERE receipt=?", (rid,)).fetchone()
            if known:
                if any(event[k] != known[k] for k in FIELDS):
                    raise ValueError(f"{rid}: receipt ID collision")
                continue
            if event["recv_ms"] < last:
                raise ValueError(f"{rid}: gateway clock moved backwards, sort new receipts by recv_ms")
            last = event["recv_ms"]
            sample = db.execute(
                "SELECT * FROM samples WHERE device=:device AND boot=:boot AND seq=:seq",
                event).fetchone()
            if sample is None:
                kind, canonical = "sample", rid
            else:
                same = all(event[k] == sample[k] for k in PAYLOAD)
                kind, canonical = ("duplicate" if same else "conflict"), sample["receipt"]
            db.execute("""INSERT INTO receipts
                (receipt, device, boot, seq, sent_ms, recv_ms, mv, ma, temp_dc, kind, canonical)
                VALUES (:receipt, :device, :boot, :seq, :sent_ms, :recv_ms, :mv, :ma,
                        :temp_dc, :kind, :canonical)""", dict(event, kind=kind, canonical=canonical))
            added += 1
    return added


def gaps(seen):
    """Find inclusive gaps without constructing all possible sequence numbers."""
    previous = 0
    intervals = []
    for seq in sorted(seen):
        if seq > previous + 1:
            intervals.append([previous + 1, seq - 1])
        previous = seq
    return intervals


def alarms(event):
    flags = []
    if abs(event["ma"]) >= CURRENT_MA:
        flags.append("current")
    if event["temp_dc"] >= TEMPERATURE_DC:
        flags.append("temperature")
    return flags


def report(db):
    """Derive traces from one committed snapshot and expose every decision."""
    buckets = {}
    events = []
    totals = Counter(received=0, samples=0, duplicates=0, conflicts=0,
                     missing=0, late=0, reordered=0, alarms=0)
    for row in db.execute("SELECT * FROM receipts ORDER BY ordinal"):
        e = dict(row)
        key = (e["device"], e["boot"])
        if key not in buckets:
            buckets[key] = (Counter(dict.fromkeys(totals, 0)), set(), 0)
        stats, seen, high = buckets[key]
        new = e["kind"] == "sample"
        e["late"] = e["recv_ms"] - e["sent_ms"] >= LATE_MS
        e["reordered"] = new and e["seq"] < high
        e["alarms"] = alarms(e) if new else []
        if new:
            seen.add(e["seq"])
            high = max(high, e["seq"])
        e["missing"] = high - len(seen)
        stats["received"] += 1
        stats[e["kind"] + "s"] += 1
        stats["missing"] = e["missing"]
        stats["late"] += int(e["late"])
        stats["reordered"] += int(e["reordered"])
        stats["alarms"] += len(e["alarms"])
        buckets[key] = stats, seen, high
        events.append(e)
    if not events:
        raise ValueError("ledger has no receipts")
    streams = []
    for (device, boot), (stats, seen, high) in sorted(buckets.items()):
        streams.append(dict(stats, device=device, boot=boot, gaps=gaps(seen), max_seq=high))
        totals.update(stats)
    return {
        "schema": 1, "summary": dict(totals), "streams": streams, "events": events,
        "rules": {"late_ms": LATE_MS, "abs_current_ma": CURRENT_MA,
                  "temperature_dc": TEMPERATURE_DC},
    }
