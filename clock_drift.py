"""Estimate local-to-gateway clock maps from two-way probes per boot.

All timestamps are integer milliseconds. The gateway brackets a device read.
Only the first three quarters of each stream participate in calibration.
"""
import argparse
from collections import defaultdict
import csv
from dataclasses import astuple, dataclass
from itertools import combinations
import json
from pathlib import Path
from statistics import median
import sys

from ledger import LABEL
from packetledger import save

HEADER = ("device", "boot", "seq", "local_ms", "request_ms", "reply_ms")
MAX_PROBES = 512


@dataclass(frozen=True)
class Probe:
    device: str
    boot: str
    seq: int
    local_ms: int
    request_ms: int
    reply_ms: int

    @property
    def rtt(self):
        return self.reply_ms - self.request_ms

    @property
    def midpoint(self):
        return self.request_ms + self.rtt / 2


def demo():
    """Three independent maps. The final one changes rate after calibration."""
    start = 1790812800000
    for device, boot, rate, shift, origin in (
            ("IMU-01", "A", 80, 0, 300000),
            ("IMU-01", "B", -40, 4100000, 800),
            ("IMU-02", "A", 0, 0, 24500)):
        for i in range(80):
            # 50 seconds per step makes the injected ppm values exact integers.
            local = origin + i * 50000
            gateway = start + shift + i * 50000 + i * rate // 20
            if device == "IMU-02":
                gateway += max(0, i - 59) * 10
            left = 4 + (i * 7) % 5
            right = 4 + (i * 3) % 5
            if i + 1 in (13, 28, 42, 54, 67, 78):
                right += 500
            yield Probe(device, boot, i+1, local, gateway-left, gateway+right)


def read_csv(stream):
    rows = csv.reader(stream, strict=True)
    if tuple(next(rows, [])) != HEADER:
        raise ValueError("expected header " + ",".join(HEADER))
    for row in rows:
        if len(row) != 6 or any(not x.isascii() or not x.isdecimal() or len(x) > 15
                                for x in row[2:]):
            raise ValueError(f"line {rows.line_num}: expected six fields and integer timestamps")
        yield Probe(*row[:2], *map(int, row[2:]))


def calibrate(rows):
    rows = sorted(rows, key=lambda p: p.seq)
    if len(rows) < 12:
        raise ValueError("need at least 12 probes per boot")
    if any(a.seq == b.seq or a.local_ms >= b.local_ms or a.request_ms >= b.request_ms
           for a, b in zip(rows, rows[1:])):
        raise ValueError("duplicate sequence or non-increasing time, check boot IDs")
    split = 3 * len(rows) // 4
    train = rows[:split]
    center = median(p.rtt for p in train)
    mad = median(abs(p.rtt-center) for p in train)
    limit = center + max(4, 4*mad)
    clean = [p for p in train if p.rtt <= limit]
    if len(clean) < 6:
        raise ValueError("fewer than six calibration probes after RTT filtering")
    first = clean[0]
    x0, y0 = first.local_ms, first.request_ms

    def offset(p):
        return (p.midpoint - y0) - (p.local_ms - x0)

    # Estimate the small correction to a unit slope. Keep the epoch separate.
    tilt = median((offset(b)-offset(a))/(b.local_ms-a.local_ms)
                  for a, b in combinations(clean, 2))
    if tilt <= -1:
        raise ValueError("non-positive clock slope")
    bias = median(offset(p) - tilt*(p.local_ms-x0) for p in clean)
    predictions = []
    for i, p in enumerate(rows):
        error = offset(p) - (bias + tilt*(p.local_ms-x0))
        # One millisecond of slack accounts for discrete timestamp units.
        outside = max(0., abs(error) - p.rtt/2 - 1.)
        flag = "slow" if p.rtt > limit else "miss" if outside > 1e-7 else "ok"
        predictions.append(dict(seq=p.seq, part="fit" if i < split else "holdout",
                                local_ms=p.local_ms, rtt_ms=p.rtt, flag=flag,
                                error_ms=round(error, 6), excess_ms=round(outside, 6)))
    holdout = [r for r in predictions[split:] if r["flag"] != "slow"]
    misses = [r["seq"] for r in predictions if r["flag"] == "miss"]
    state = ("review" if misses else "insufficient" if len(holdout) < 3 else "pass")
    return dict(device=first.device, boot=first.boot, status=state,
                probes=len(rows), training=split, anchors=len(clean), usable_holdout=len(holdout),
                limit_ms=limit, local_origin_ms=x0, gateway_origin_ms=y0, correction_ms=bias,
                drift_ppm=tilt*1e6, slow=[r["seq"] for r in predictions if r["flag"] == "slow"],
                misses=misses, points=predictions)


def analyze(probes):
    buckets = defaultdict(list)
    for p in probes:
        if not LABEL.fullmatch(p.device) or not LABEL.fullmatch(p.boot):
            raise ValueError("invalid device or boot")
        if (any(type(t) is not int or not 0 <= t <= 253402300799999 for t in astuple(p)[2:])
                or p.seq < 1 or p.reply_ms < p.request_ms):
            raise ValueError("invalid sequence, time or probe interval")
        bucket = buckets[(p.device, p.boot)]
        if len(bucket) >= MAX_PROBES or len(buckets) > 64:
            raise ValueError("split input into at most 64 streams of 512 probes each")
        bucket.append(p)
    if not buckets:
        raise ValueError("no probes")
    results = []
    for key in sorted(buckets):
        try:
            results.append(calibrate(buckets[key]))
        except ValueError as exc:
            raise ValueError("/".join(key) + ": " + str(exc)) from exc
    return results


def align(stream, local_ms):
    if stream["status"] != "pass":
        raise ValueError("alignment withheld, check stream status")
    lo, hi = stream["points"][0]["local_ms"], stream["points"][-1]["local_ms"]
    if type(local_ms) is not int or not lo <= local_ms <= hi:
        raise ValueError("expected an integer within the observed span")
    x = local_ms - stream["local_origin_ms"]
    return stream["gateway_origin_ms"] + x + (stream["correction_ms"] + x*stream["drift_ppm"]/1e6)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="use synthetic probes")
    source.add_argument("--input", type=Path, help="probe CSV")
    parser.add_argument("--out", type=Path, help="new directory for HTML and JSON")
    parser.add_argument("--check", action="store_true", help="exit 1 for unresolved streams")
    parser.add_argument("--align", nargs=3, metavar=("DEVICE", "BOOT", "LOCAL_MS"))
    args = parser.parse_args(argv)
    try:
        if args.demo:
            rows = list(demo())
            results = analyze(rows)
        else:
            with args.input.open(encoding="utf-8-sig", newline="") as f:
                results = analyze(read_csv(f))
        if args.align:
            name, boot, local = args.align
            stream = next((r for r in results if (r["device"], r["boot"]) == (name, boot)), None)
            if stream is None:
                raise ValueError("unknown stream")
            print(json.dumps({"estimated_gateway_ms": align(stream, int(local))}))
        else:
            for r in results:
                print("{device}/{boot} {drift_ppm:+.3f} ppm  {status}".format(**r),
                      f"slow={len(r['slow'])} misses={len(r['misses'])}")
        if args.out:
            from clock_report import render
            args.out.mkdir(parents=True, exist_ok=False)
            if args.demo:
                with (args.out / "probes.csv").open("w", encoding="utf-8", newline="") as f:
                    writer = csv.writer(f, lineterminator="\n")
                    writer.writerow(HEADER)
                    writer.writerows(astuple(p) for p in rows)
            save(args.out / "clocks.json", json.dumps(dict(synthetic=args.demo, streams=results),
                                                       indent=2, allow_nan=False) + "\n")
            save(args.out / "clocks.html", render(results, args.demo))
        return int(args.check and any(r["status"] != "pass" for r in results))
    except (ValueError, OSError, csv.Error) as exc:
        print(f"clock_drift: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
