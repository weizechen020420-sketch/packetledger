"""Compare a single ingest, a restart after each batch and an optional saved report."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from ledger import _unique_fields, connect, ingest, read_jsonl, report


def difference(expected, observed, path="$"):
    """Return the first structural difference without printing input payloads."""
    if type(expected) is not type(observed):
        return f"{path} (type)"
    if isinstance(expected, dict):
        for key in sorted(expected.keys() | observed.keys()):
            if key not in expected or key not in observed:
                return f"{path}.{key} (missing or extra)"
            mismatch = difference(expected[key], observed[key], f"{path}.{key}")
            if mismatch:
                return mismatch
    elif isinstance(expected, list):
        if len(expected) != len(observed):
            return f"{path} (length)"
        for index, (a, b) in enumerate(zip(expected, observed)):
            mismatch = difference(a, b, f"{path}[{index}]")
            if mismatch:
                return mismatch
    elif expected != observed:
        return f"{path} (value)"
    return None


def replay(rows, batch_size):
    """Reopen the ledger after each commit, then retry the preceding batch."""
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("batch size must be a positive integer")
    with closing(connect()) as db:
        ingest(db, rows)
        expected = report(db)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "restart.db"
        added = retried = batches = 0
        for offset in range(0, len(rows), batch_size):
            batch = rows[offset:offset + batch_size]
            with closing(connect(path)) as db:
                added += ingest(db, batch)
            with closing(connect(path)) as db:
                retried += ingest(db, batch)
            batches += 1
        with closing(connect(path)) as db:
            observed = report(db)
            retried += ingest(db, rows)
            final = report(db)
    mismatch = difference(expected, observed) or difference(expected, final)
    if retried or added != expected["summary"]["received"]:
        mismatch = mismatch or "unexpected receipt count on append or retry"
    return expected, batches, retried, mismatch


def invalid_constant(value):
    raise ValueError(f"invalid JSON number {value}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="complete input history in receipt order")
    parser.add_argument("--batch-size", type=int, default=17)
    parser.add_argument("--report", type=Path, help="also compare an existing report.json")
    args = parser.parse_args(argv)
    try:
        with args.source.open(encoding="utf-8") as source:
            rows = list(read_jsonl(source))
        baseline, batches, retried, mismatch = replay(rows, args.batch_size)
        if mismatch:
            print(f"Restart mismatch at {mismatch}", file=sys.stderr)
            return 1
        if args.report:
            saved = json.loads(args.report.read_text(encoding="utf-8"),
                               object_pairs_hook=_unique_fields, parse_constant=invalid_constant)
            mismatch = difference(baseline, saved)
            if mismatch:
                print(f"Saved report mismatch at {mismatch}", file=sys.stderr)
                return 1
        print(f"OK rows={len(rows)} receipts={baseline['summary']['received']} "
              f"streams={len(baseline['streams'])} batches={batches} "
              f"retry_added={retried} saved_report={'match' if args.report else 'skipped'}")
        return 0
    except (ValueError, OSError, sqlite3.Error, RecursionError) as error:
        print(f"audit_replay: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
