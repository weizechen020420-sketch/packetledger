"""Independent clock checks, including data rejected by the alignment gate."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree.ElementTree import fromstring

from clock_drift import Probe, align, analyze, demo, main, read_csv
from clock_report import graph, render


ROOT = Path(__file__).resolve().parent


def known(n=16):
    # The device gains 100 ms per 1,000,000 ms against the reference map.
    return [Probe("tap", "b", i+1, i*10000, 5000+i*9999-5, 5000+i*9999+5)
            for i in range(n)]


class Clocks(unittest.TestCase):
    def test_known_rate_and_offset(self):
        stream, = analyze(reversed(known()))
        self.assertAlmostEqual(stream["drift_ppm"], -100)
        self.assertEqual(align(stream, 5000), 9999.5)
        self.assertEqual(align(stream, 0), 5000)
        self.assertEqual(align(stream, 150000), 154985)

    def test_extrapolation_and_fractional_times(self):
        stream, = analyze(known())
        for value in (-1, 150001, True, 1.5):
            with self.assertRaises(ValueError):
                align(stream, value)

    def test_reset_isolated_by_boot(self):
        a, b, c = analyze(demo())
        self.assertEqual([(r["device"], r["boot"]) for r in (a,b,c)],
                         [("IMU-01", "A"), ("IMU-01", "B"), ("IMU-02", "A")])
        self.assertEqual([r["drift_ppm"] for r in (a,b,c)], [80., -40., 0.])
        self.assertEqual([r["status"] for r in (a,b,c)], ["pass", "pass", "review"])
        self.assertEqual(align(a, 800000), 1790813300040)

    def test_delay_bursts_filtered_without_leaking_holdout(self):
        for s in analyze(demo()):
            self.assertEqual(s["slow"], [13, 28, 42, 54, 67, 78])
            self.assertEqual(s["anchors"], 56)
            self.assertEqual(s["usable_holdout"], 18)
        rows = known()
        shifted = rows[:12] + [replace(p, request_ms=p.request_ms+20, reply_ms=p.reply_ms+20)
                               for p in rows[12:]]
        base, = analyze(rows)
        alt, = analyze(shifted)
        for key in ("drift_ppm", "limit_ms", "correction_ms"):
            self.assertEqual(base[key], alt[key])
        self.assertEqual(alt["misses"], [13,14,15,16])
        with self.assertRaises(ValueError):
            align(alt, 100)

    def test_bad_training_point_does_not_move_slope(self):
        rows = known()
        rows[2] = replace(rows[2], local_ms=20100)
        r, = analyze(rows)
        self.assertEqual(r["misses"], [3])
        self.assertAlmostEqual(r["drift_ppm"], -100)
        self.assertEqual(r["status"], "review")

    def test_insufficient_holdout_never_passes(self):
        rows = known(12)
        rows[-1] = replace(rows[-1], reply_ms=rows[-1].reply_ms+400)
        stream, = analyze(rows)
        self.assertEqual(stream["status"], "insufficient")
        with self.assertRaises(ValueError):
            align(stream, 5000)

    def test_interval_edge_is_inclusive(self):
        for lag, expected in [(6, "pass"), (7, "review")]:
            rows = known()
            r = rows[-1]
            rows[-1] = replace(r, request_ms=r.request_ms+lag, reply_ms=r.reply_ms+lag)
            self.assertEqual(analyze(rows)[0]["status"], expected)

    def test_unlabelled_resets_and_duplicate_ids(self):
        for change in (dict(seq=1), dict(local_ms=0), dict(request_ms=1),
                       dict(reply_ms=2), dict(local_ms=True), dict(boot="</b>")):
            rows = known()
            rows[-1] = replace(rows[-1], **change)
            with self.assertRaises(ValueError):
                analyze(rows)

    def test_bounds_and_empty_data(self):
        for size in (0, 11, 513):
            with self.assertRaises(ValueError):
                analyze(known(size))

    def test_csv_round_trip_and_schema(self):
        with (ROOT/"probes.csv").open(encoding="utf-8") as f:
            self.assertEqual(list(read_csv(f)), list(demo()))
        for invalid in ("x,y,z", "device,boot,seq,local_ms,request_ms,reply_ms\na,b,1,1.5,3,4"):
            with self.assertRaises(ValueError):
                list(read_csv(StringIO(invalid)))

    def test_chart_markings_and_report_reproduction(self):
        results = analyze(demo())
        svg = fromstring(graph(results[-1]))
        self.assertEqual(len(svg.findall(".//{*}title")), 80)
        self.assertEqual(render(results, True), (ROOT/"clocks.html").read_text(encoding="utf-8"))
        self.assertNotIn("合成实验", render(results, False))

    def test_cli_exit_codes_and_write_protection(self):
        with TemporaryDirectory() as td, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            out = Path(td)/"run"
            self.assertEqual(main(["--demo", "--check", "--out", str(out)]), 1)
            obj = json.loads((out/"clocks.json").read_bytes())
            self.assertTrue(obj["synthetic"])
            self.assertEqual(len(obj["streams"][-1]["misses"]), 18)
            self.assertEqual(main(["--demo", "--out", str(out)]), 2)
            self.assertEqual(main(["--input", str(out/"probes.csv")]), 0)
            self.assertEqual(main(["--demo", "--align", "IMU-02", "A", "24500"]), 2)
            self.assertEqual(main(["--demo", "--align", "unknown", "A", "0"]), 2)
