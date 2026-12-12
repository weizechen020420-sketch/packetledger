from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from faults import generate, inject
from ledger import connect, gaps, ingest, read_jsonl, report, validate


def event(receipt="r", seq=1, **overrides):
    row = dict(device="rack", boot="a", seq=seq, receipt=receipt, ma=220,
               mv=24050, temp_dc=280, sent_ms=1, recv_ms=50)
    return dict(row, **overrides)


class Ledger(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)

    def run_rows(self, *rows):
        ingest(self.db, rows)
        return report(self.db)

    def test_demo(self):
        self.assertEqual(ingest(self.db, generate()), 260)
        data = report(self.db)
        self.assertEqual(data["summary"], dict(received=260, samples=257, duplicates=2,
            conflicts=1, missing=2, late=11, reordered=17, alarms=2))
        self.assertEqual(data["streams"][2]["gaps"], [[7, 7], [39, 39]])

    def test_offline_queue_drains(self):
        data = self.run_rows(*generate())
        session = [e for e in data["events"] if (e["device"], e["boot"]) == ("ESS-01", "A")]
        self.assertEqual([e["missing"] for e in session[25:36]], list(range(10, -1, -1)))
        self.assertEqual({e["seq"] for e in session}, set(range(1, 46)))
        self.assertEqual([e["kind"] for e in session[-2:]], ["duplicate", "duplicate"])

    def test_partial_replay_then_full(self):
        trace = list(generate())
        self.assertEqual(ingest(self.db, trace[:50]), 50)
        self.assertEqual(ingest(self.db, trace), 210)
        result = report(self.db)
        self.assertEqual(ingest(self.db, trace), 0)
        self.assertEqual(result, report(self.db))

    def test_persistent_across_connections(self):
        with TemporaryDirectory() as td:
            name = Path(td) / "test.db"
            with closing(connect(name)) as db:
                ingest(db, [event()])
            with closing(connect(name)) as db:
                self.assertEqual(ingest(db, [event(), event("b")]), 1)
                self.assertEqual(report(db)["summary"]["duplicates"], 1)

    def test_no_cross_boot_or_device_collision(self):
        data = self.run_rows(event(), event("t", boot="b"), event("u", device="rack2"))
        self.assertEqual(data["summary"]["samples"], 3)
        self.assertEqual(len(data["streams"]), 3)

    def test_first_sample_wins_and_conflicts_are_retained(self):
        data = self.run_rows(event(), event("t", mv=7), event("u", sent_ms=2), event("v"))
        self.assertEqual([e["kind"] for e in data["events"]],
                         ["sample", "conflict", "conflict", "duplicate"])
        self.assertEqual([e["canonical"] for e in data["events"]], ["r"] * 4)
        self.assertEqual(self.db.execute("SELECT mv FROM samples").fetchone()[0], 24050)

    def test_duplicate_cannot_trigger_second_alarm(self):
        data = self.run_rows(event(ma=-8000, temp_dc=600),
                             event("t", ma=-8000, temp_dc=600, recv_ms=15001),
                             event("u", ma=8000, temp_dc=600, recv_ms=16000))
        self.assertEqual([e["alarms"] for e in data["events"]], [["current", "temperature"], [], []])
        self.assertEqual(data["summary"]["alarms"], 2)

    def test_late_and_reordered_are_independent(self):
        data = self.run_rows(event(seq=2, recv_ms=15001), event("t", sent_ms=100, recv_ms=15001))
        self.assertEqual([(e["late"], e["reordered"]) for e in data["events"]],
                         [(True, False), (False, True)])

    def test_no_half_commit_on_id_collision(self):
        self.run_rows(event())
        with self.assertRaisesRegex(ValueError, "collision"):
            ingest(self.db, [event("t", 2), event(ma=98)])
        self.assertEqual(report(self.db)["summary"]["received"], 1)

    def test_invalid_line_rolls_back_batch(self):
        with self.assertRaisesRegex(ValueError, "line 2"):
            ingest(self.db, read_jsonl([json.dumps(event()), "not json"]))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 0)

    def test_clock_regression(self):
        self.run_rows(event())
        with self.assertRaisesRegex(ValueError, "backwards"):
            self.run_rows(event("t", 2, recv_ms=49))

    def test_sparse_extreme(self):
        self.assertEqual(gaps([1, 4, 6, 1000000]), [[2, 3], [5, 5], [7, 999999]])

    def test_random_gap_invariants(self):
        rng = random.Random(91)
        for _ in range(100):
            seen = set(rng.sample(range(1, 150), rng.randint(1, 149)))
            actual = {n for a, b in gaps(seen) for n in range(a, b + 1)}
            self.assertEqual(actual, set(range(1, max(seen) + 1)) - seen)

    def test_sqlite_enforces_sample_uniqueness(self):
        self.run_rows(event())
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("""INSERT INTO receipts
                SELECT 2, 'r2', device, boot, seq, sent_ms, recv_ms, mv, ma, temp_dc, kind, canonical
                FROM samples""")

    def test_invalid_types_units_and_labels(self):
        for bad in [dict(seq=True), dict(seq=0), dict(seq=1.5), dict(mv=-1),
                    dict(device="</script>"), dict(boot=""), dict(other=1), dict(sent_ms=99)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate(event(**bad))
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            list(read_jsonl(['{"seq":1,"seq":2}']))

    def test_empty_report(self):
        with self.assertRaisesRegex(ValueError, "no receipts"):
            report(self.db)


class Injection(unittest.TestCase):
    def test_four_faults(self):
        trace = [event("a"), event("b", 2), event("c", 3)]
        for fault, metric in [("duplicate", "duplicates"), ("conflict", "conflicts"),
                              ("delay", "reordered"), ("drop", "missing")]:
            with self.subTest(fault=fault), closing(connect()) as db:
                ingest(db, inject(trace, "rack", "a", 2, fault))
                self.assertEqual(report(db)["summary"][metric], 1)
        self.assertEqual(trace[1], event("b", 2))

    def test_ambiguous_or_missing_target(self):
        for rows in ([event(), event("b")], []):
            with self.assertRaises(ValueError):
                inject(rows, "rack", "a", 1, "drop")

    def test_seed_varies_only_payload_and_jitter(self):
        self.assertEqual(list(generate()), list(generate()))
        self.assertNotEqual(list(generate()), list(generate(3)))
        for seed in (0, 20, 90):
            with closing(connect()) as db:
                ingest(db, generate(seed))
                self.assertEqual(report(db)["summary"]["reordered"], 17)
