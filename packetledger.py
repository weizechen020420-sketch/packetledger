"""Command line interface for the telemetry replay ledger."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile

from faults import generate, inject
from ledger import connect, ingest, read_jsonl, report, validate


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def serialize(rows):
    lines = []
    for row in rows:
        validate(row)
        lines.append(json.dumps(row, separators=(",", ":"), ensure_ascii=False))
    return "\n".join(lines) + "\n"


def arguments(argv):
    p = argparse.ArgumentParser(prog="python3 -B packetledger.py")
    cmds = p.add_subparsers(dest="command", required=True)
    demo = cmds.add_parser("demo", help="generate and replay the synthetic trace")
    demo.add_argument("--seed", type=int, default=42)
    replay = cmds.add_parser("replay", help="append JSONL records and export the full ledger")
    replay.add_argument("source", type=Path)
    for cmd in (demo, replay):
        cmd.add_argument("--out", type=Path, default=Path("build"))
        cmd.add_argument("--check", action="store_true",
                         help="exit 1 for outstanding gaps or conflicting payloads")
    fault = cmds.add_parser("inject", help="perturb a single transmission in a copy")
    fault.add_argument("source", type=Path)
    fault.add_argument("target", type=Path)
    fault.add_argument("fault", choices=("delay", "drop", "duplicate", "conflict"))
    fault.add_argument("--device", required=True)
    fault.add_argument("--boot", required=True)
    fault.add_argument("--seq", required=True, type=int)
    fault.add_argument("--delay-ms", type=int, default=15000)
    return p.parse_args(argv)


def run(args):
    if args.command == "inject":
        if args.target.exists():
            raise ValueError("use a new target file")
        with args.source.open(encoding="utf-8") as source:
            rows = inject(read_jsonl(source), args.device, args.boot, args.seq,
                          args.fault, args.delay_ms)
        save(args.target, serialize(rows))
        print(f"{len(rows)} receipts -> {args.target}")
        return 0

    from dashboard import render
    out = args.out
    out.mkdir(exist_ok=True, parents=True)
    dbfile = out / "ledger.db"
    if args.command == "demo":
        source = out / "samples.jsonl"
        contents = serialize(generate(args.seed))
        if source.exists() and source.read_text(encoding="utf-8") != contents:
            raise ValueError("different demo data, select a fresh --out directory")
        if not source.exists():
            if dbfile.exists():
                raise ValueError("existing ledger, select a fresh --out directory")
            save(source, contents)
    else:
        source = args.source
    if any(source.resolve() == (out / name).resolve()
           for name in ("ledger.db", "report.json", "index.html")):
        raise ValueError("input overlaps an output file")
    with source.open(encoding="utf-8") as f, closing(connect(dbfile)) as db:
        added = ingest(db, read_jsonl(f))
        result = report(db)
    save(out / "report.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    save(out / "index.html", render(result))
    totals = result["summary"]
    print(f"appended={added}", *(f"{k}={v}" for k, v in totals.items()))
    print(f"Report: {out / 'index.html'}")
    return 1 if args.check and (totals["conflicts"] or totals["missing"]) else 0


def main(argv=None):
    try:
        return run(arguments(argv))
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"packetledger: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
