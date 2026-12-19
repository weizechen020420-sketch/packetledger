"""End-to-end checks for the two snapshots and the evidence behind each label."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import grid_quality as grid


EDGE = "edge,E,A,1,10,,,up,24000,0,251"
CLOUD = "cloud,E,A,1,10,20,c1,live,24000,0,251"


def run(*rows):
    return grid.audit(StringIO("\n".join((grid.HEADER,) + rows)), 20, 40, late_ms=15)


def invoke(*args):
    output = StringIO()
    with redirect_stdout(output), redirect_stderr(StringIO()):
        code = grid.main(args)
    return code, output.getvalue()


class GridQuality(unittest.TestCase):
    def test_demo_counts_and_offline_report(self):
        code, data = invoke("--demo", "--check", "--json")
        self.assertEqual(code, 1)
        report = json.loads(data)
        self.assertEqual(report["counts"], {
            "gap": 7, "restored": 4, "backfilled": 3, "missing": 3,
            "offline_missing": 2, "late": 5, "duplicate": 1, "conflict": 1,
            "edge_blank": 1, "cloud_blank": 2, "lost_field": 1, "orphan": 1,
            "limit": 3, "edge": 20, "receipts": 20, "review": 7,
        })
        self.assertEqual(grid.render(report),
                         grid.DEMO.with_name("grid-report.html").read_text(encoding="utf-8"))

    def test_receipts_on_both_cutoffs_and_one_after(self):
        second = EDGE.replace(",A,", ",B,")
        final = CLOUD.replace(",A,", ",B,").replace("20,c1", "40,c2")
        extra = CLOUD.replace("20,c1", "41,c3")
        result = run(EDGE, CLOUD, second, extra, final)
        self.assertEqual(result["excluded_lines"], [5])
        self.assertEqual(result["samples"][0]["tags"], [])
        self.assertEqual(result["samples"][1]["tags"], ["gap", "restored", "late"])

    def test_late_boundary_without_a_gap(self):
        result = run(EDGE.replace(",10,", ",5,"), CLOUD.replace(",10,", ",5,"))
        self.assertEqual(result["samples"][0]["tags"], ["late"])
        self.assertEqual(result["counts"]["review"], 0)

    def test_only_first_receipt_can_fill_a_gap(self):
        retry = CLOUD.replace("20,c1,live", "33,c2,replay")
        s = run(retry, EDGE, CLOUD)["samples"][0]
        self.assertEqual(s["tags"], ["duplicate"])
        self.assertEqual(s["cloud"][1]["duplicate_of"], 4)
        self.assertFalse(s["review"])

    def test_declared_backfill_before_newer_retry(self):
        restored = CLOUD.replace("20,c1,live", "24,c2,replay")
        other = CLOUD.replace("20,c1", "24,c1")
        s = run(EDGE, restored, other)["samples"][0]
        self.assertEqual(s["tags"], ["gap", "restored", "backfilled", "duplicate"])
        self.assertEqual(s["delay_ms"], 14)

    def test_tail_gap_independent_of_sequence_holes(self):
        result = run(EDGE.replace(",up,", ",down,"),
                     EDGE.replace(",1,", ",9999,"))
        self.assertEqual(result["counts"]["missing"], 2)
        self.assertEqual(result["counts"]["offline_missing"], 1)

    def test_orphan_never_offsets_a_gap(self):
        result = run(EDGE, CLOUD.replace(",A,", ",B,"))
        self.assertEqual(result["counts"]["orphan"], 1)
        self.assertEqual(result["counts"]["review"], 2)
        self.assertIsNone(result["samples"][1]["delay_ms"])

    def test_consistent_cloud_retries_can_disagree_with_edge(self):
        wrong = CLOUD.replace("24000", "24500")
        s = run(EDGE, wrong, wrong.replace("c1", "c2"))["samples"][0]
        self.assertEqual(s["tags"], ["duplicate", "conflict"])
        self.assertEqual(s["cloud"][1]["conflicts"], {"mv": 2})

    def test_missing_edge_value_cannot_be_lost_in_transit(self):
        row = EDGE.replace("251", "")
        s = run(row, CLOUD.replace("251", ""))["samples"][0]
        self.assertEqual(s["tags"], ["edge_blank", "cloud_blank"])
        self.assertEqual(s["cloud"][0]["lost"], [])

    def test_missing_cloud_value_does_not_become_zero_or_conflict(self):
        s = run(EDGE, CLOUD.replace(",0,", ",,"))["samples"][0]
        self.assertEqual(s["tags"], ["cloud_blank", "lost_field"])
        self.assertEqual(s["cloud"][0]["lost"], ["ma"])

    def test_disagreement_when_original_field_unknown(self):
        other = CLOUD.replace("251", "252").replace("c1", "c2")
        s = run(EDGE.replace("251", ""), CLOUD, other)["samples"][0]
        self.assertEqual(s["cloud"][1]["conflicts"], {"temp_dc": 3})

    def test_timestamp_conflict_keeps_edge_as_delay_reference(self):
        s = run(EDGE, CLOUD.replace(",10,", ",11,"))["samples"][0]
        self.assertEqual(s["delay_ms"], 10)
        self.assertEqual(s["cloud"][0]["conflicts"], {"sent_ms": 2})

    def test_limit_only_does_not_fail_quality(self):
        for values, flags in [("22000,7999,599", []), ("26000,-7999,-1", []),
                              ("21999,-8000,600", ["mv", "ma", "temp_dc"]),
                              ("26001,8000,0", ["mv", "ma"])]:
            with self.subTest(values=values):
                s = run(*(row.replace("24000,0,251", values) for row in (EDGE, CLOUD)))["samples"][0]
                self.assertEqual(s["limits"], flags)
                self.assertFalse(s["review"])

    def test_invalid_or_ambiguous_input_rejected(self):
        for rows in [(), (CLOUD,), (EDGE, EDGE), (EDGE, CLOUD, CLOUD),
                     (EDGE.replace(",10,", ",21,"),), (EDGE.replace(",E,", ",<b>,"),),
                     (EDGE.replace("up", "live"),), (EDGE.replace("251", "25.1"),),
                     (EDGE, CLOUD.replace("20,c1", "9,c1")), (EDGE + ",",),
                     (EDGE, CLOUD.replace("10,20", "4,5"))]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                run(*rows)

    def test_bad_windows_and_headers(self):
        for first, final, delay in [(20, 20, 1), (-1, 1, 1), (20, 40, 0)]:
            with self.assertRaises(ValueError):
                grid.audit(StringIO(grid.HEADER + "\n" + EDGE), first, final, delay)
        with self.assertRaisesRegex(ValueError, "expected"):
            grid.audit(StringIO("device,seq"), 10, 20)

    def test_custom_file_and_no_clobber(self):
        with TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "import.csv", Path(tmp) / "report.html"
            src.write_text("\n".join([grid.HEADER, EDGE, CLOUD]), encoding="utf-8-sig")
            args = ("--input", str(src), "--first-ms", "20", "--final-ms", "40",
                    "--out", str(out), "--check")
            self.assertEqual(invoke(*args)[0], 0)
            raw = out.read_bytes()
            self.assertIn("自选 CSV", raw.decode("utf-8"))
            self.assertEqual(invoke(*args)[0], 2)
            self.assertEqual(out.read_bytes(), raw)
            self.assertEqual(invoke("--demo", "--out", str(src))[0], 2)


if __name__ == "__main__":
    unittest.main()
