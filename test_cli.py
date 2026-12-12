from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from packetledger import main
from dashboard import render


class Commands(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.out = Path(td.name)
        self.source = self.out / "samples.jsonl"

    def call(self, *args):
        self.log = StringIO()
        with redirect_stdout(self.log), redirect_stderr(self.log):
            return main(list(map(str, args)))

    def test_demo_replay_is_stable(self):
        self.assertEqual(self.call("demo", "--out", self.out), 0)
        before = (self.out / "report.json").read_bytes()
        self.assertEqual(self.call("demo", "--check", "--out", self.out), 1)
        self.assertIn("appended=0 ", self.log.getvalue())
        self.assertEqual((self.out / "report.json").read_bytes(), before)
        self.assertEqual((self.out / "index.html").read_text(encoding="utf-8"),
                         render(json.loads(before)))
        self.assertEqual(self.call("demo", "--seed", "15", "--out", self.out), 2)

    def test_inject_and_gate_clean_trace(self):
        self.call("demo", "--out", self.out)
        single = self.out / "one.jsonl"
        single.write_text(self.source.read_text().splitlines()[0])
        new = self.out / "two.jsonl"
        args = ("inject", single, new, "duplicate", "--seq", 1,
                "--device", json.loads(single.read_text())["device"], "--boot", "A")
        self.assertEqual(self.call(*args), 0)
        self.assertEqual(self.call(*args), 2)
        self.assertEqual(self.call("replay", new, "--out", self.out / "clean", "--check"), 0)
        self.assertIn("duplicates=1", self.log.getvalue())

    def test_invalid_input_no_export(self):
        self.source.write_text("{}")
        self.assertEqual(self.call("replay", self.source, "--out", self.out), 2)
        self.assertIn("line 1", self.log.getvalue())
        self.assertFalse((self.out / "index.html").exists())

    def test_input_output_collision(self):
        path = self.out / "report.json"
        path.write_text("original")
        self.assertEqual(self.call("replay", path, "--out", self.out), 2)
        self.assertEqual(path.read_text(), "original")

    def test_html_json_is_inert(self):
        attack = "</script><script>run()</script>"
        html = render({"value": attack})
        self.assertNotIn(attack, html)
        self.assertIn(r"\u003c/script>", html)
