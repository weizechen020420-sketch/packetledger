"""Restart consistency, batch isolation and report mismatch diagnostics."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_replay import difference, main, replay
from faults import generate, inject


class ReplayAudit(unittest.TestCase):
    def test_original_and_four_faults_across_restarts(self):
        source = list(generate())
        for fault, metric, expected in (
            (None, "received", 260), ("drop", "missing", 3), ("delay", "late", 12),
            ("duplicate", "duplicates", 3), ("conflict", "conflicts", 2),
        ):
            with self.subTest(fault=fault):
                rows = source if fault is None else inject(source, "ESS-03", "A", 12, fault)
                result, batches, retries, mismatch = replay(rows, 17)
                self.assertEqual((batches, retries, mismatch), (16, 0, None))
                self.assertEqual(result["summary"][metric], expected)

    def test_reboot_does_not_capture_delayed_packet_from_prior_boot(self):
        a = dict(next(generate()), device="unit", receipt="r1", boot="A", seq=1)
        rows = [a, dict(a, receipt="r2", boot="B", mv=1),
                dict(a, receipt="r3", mv=2), dict(a, receipt="r4", boot="B", mv=1)]
        for size in (1, 2, 3, 4, 5):
            with self.subTest(batch_size=size):
                result, _, retries, mismatch = replay(rows, size)
                self.assertEqual((retries, mismatch), (0, None))
                self.assertEqual([(e["kind"], e["canonical"]) for e in result["events"]],
                                 [("sample", "r1"), ("sample", "r2"),
                                  ("conflict", "r1"), ("duplicate", "r2")])

    def test_known_receipt_is_not_a_new_delivery(self):
        a = next(generate())
        report, batches, retries, mismatch = replay([a, dict(a)], 1)
        self.assertEqual((batches, retries, mismatch), (2, 0, None))
        self.assertEqual((report["summary"]["received"], report["summary"]["duplicates"]), (1, 0))

    def test_comparison_preserves_types_and_order(self):
        self.assertEqual(difference([{"late": True}], [{"late": 1}]), "$[0].late (type)")
        self.assertEqual(difference([1, 2], [2, 1]), "$[0] (value)")
        self.assertIsNone(difference({"a": 1, "b": 2}, {"b": 2, "a": 1}))

    def test_saved_report_catches_bad_reference_even_when_totals_match(self):
        with TemporaryDirectory() as tmp:
            source, saved = Path(tmp) / "input.jsonl", Path(tmp) / "report.json"
            row = next(generate())
            source.write_text(json.dumps(row), encoding="utf-8")
            report = replay([row], 1)[0]
            args = [str(source), "--report", str(saved)]
            saved.write_text(json.dumps(report), encoding="utf-8")
            with redirect_stdout(StringIO()):
                self.assertEqual(main(args), 0)
            report["events"][0]["canonical"] = "different"
            saved.write_text(json.dumps(report), encoding="utf-8")
            before = saved.read_bytes()
            with redirect_stderr(StringIO()) as error:
                self.assertEqual(main(args), 1)
            self.assertIn("$.events[0].canonical", error.getvalue())
            self.assertEqual(saved.read_bytes(), before)

    def test_input_errors_have_a_distinct_status(self):
        with TemporaryDirectory() as tmp:
            source, saved = Path(tmp) / "input.jsonl", Path(tmp) / "report.json"
            source.write_text(json.dumps(next(generate())), encoding="utf-8")
            saved.write_text('{"schema":1,"schema":1}', encoding="utf-8")
            with redirect_stderr(StringIO()):
                self.assertEqual(main([str(source), "--batch-size", "0"]), 2)
                self.assertEqual(main([str(source), "--report", str(saved)]), 2)
