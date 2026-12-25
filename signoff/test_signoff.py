"""Negative controls for ``run_signoff.py --check``, on scratch copies.

Needs the pinned ``klt`` on PATH (layout/toolchain.json); no PDK.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GDS = "layout/gds/pierce_osc_v3.gds"
CITED = sorted(
    {e["file"] for e in json.loads((ROOT / "signoff/block-manifest.json").read_text())["evidence"].values()}
)


class SignoffCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.copy = Path(tmp.name)
        for name in ("signoff", "layout", "design"):
            shutil.copytree(ROOT / name, self.copy / name, ignore=shutil.ignore_patterns("__pycache__"))
        # Repo-scoped inputs resolve against the nearest tracked checkout.
        subprocess.run(["git", "init", "-q"], cwd=self.copy, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.copy, check=True)

    def check(self):
        return subprocess.run(
            [sys.executable, "signoff/run_signoff.py", "--check"],
            cwd=self.copy,
            capture_output=True,
            text=True,
            check=False,
        )

    def append(self, path, byte):
        with open(self.copy / path, "ab") as handle:
            handle.write(byte)

    def test_unchanged_copy_passes(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_one_byte_on_each_cited_report_fails(self):
        self.assertTrue(CITED)
        for path in CITED:
            with self.subTest(path=path):
                original = (self.copy / path).read_bytes()
                # Whitespace: the report still parses and grades the same.
                self.append(path, b" ")
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("evidence.sha256", result.stderr)
                (self.copy / path).write_bytes(original)

    def test_one_byte_on_the_gds_fails(self):
        self.append(GDS, b"\0")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("does not reproduce", result.stderr)


if __name__ == "__main__":
    unittest.main()
