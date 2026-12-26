"""Hermetic tests for the repo-level CI checks: the klt capability pin, the
reuse-lock check, and the section links of the ``sim/`` indexes.

Neither needs the real tools. The pin is exercised against a stub ``klt`` on
PATH that prints a chosen ``klt version --format json`` identity, and the
reuse check against the committed lock plus a planted violating one. The
real pinned install is checked in CI (``.github/workflows/ci.yml``) with the
same ``layout/toolchain_pin.py check`` these tests call.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _fixture as fx

REPO = fx.SIM_DIR.parent
PIN_PATH = REPO / "layout" / "toolchain.json"
REUSE_CHECK = REPO / "scripts" / "reuse-check.py"
#: sha256 of 2am's ``scripts/reuse-check.py``
#: (2AMLogic/2am @ f5d0f04e4dd8030e9b2221d3cb9061784d060840), copied verbatim.
REUSE_CHECK_SHA256 = "ce88ffacdf1922179e90b21a5fad0e5ae4db4e56119fec60b1fb5b0bdd9991a7"


def load_pin_module():
    spec = importlib.util.spec_from_file_location(
        "toolchain_pin", REPO / "layout" / "toolchain_pin.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["toolchain_pin"] = module
    spec.loader.exec_module(module)
    return module


def stub_klt(directory: Path, identity: dict) -> str:
    """An executable ``klt`` that answers ``version --format json`` with
    ``identity``; returns the path to put first on PATH."""
    klt = directory / "klt"
    directory.mkdir(parents=True, exist_ok=True)
    klt.write_text(f"#!/bin/sh\nprintf '%s\\n' '{json.dumps(identity)}'\n")
    klt.chmod(0o755)
    return str(directory)


def write_pin(path: Path, **overrides) -> Path:
    pin = {
        "klt_install": "git+https://github.com/2AMLogic/klayout-tools@" + "a" * 40,
        "klt_required_commands": ["drc"],
        "klt_last_verified_commit": "a" * 40,
        "klayout_package_min": "klayout>=0.30",
    }
    pin.update(overrides)
    path.write_text(json.dumps(pin))
    return path


def identity_for(pin: dict) -> dict:
    return {
        "version": "0.10.8.dev1+g" + pin["klt_last_verified_commit"][:12],
        "git_commit": pin["klt_last_verified_commit"],
        "dirty": False,
        "commands": [{"name": n} for n in pin["klt_required_commands"] + ["netlist"]],
    }


class ToolchainPinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tp = load_pin_module()
        cls.temp = tempfile.TemporaryDirectory(prefix="klt-pin-")
        cls.addClassCleanup(cls.temp.cleanup)

    def run_check(self, pin_path: Path, identity: dict | None):
        env = dict(os.environ)
        if identity is not None:
            path = stub_klt(
                Path(self.temp.name) / f"stub{len(os.listdir(self.temp.name))}", identity
            )
            env["PATH"] = path + os.pathsep + env["PATH"]
        return subprocess.run(
            [
                sys.executable,
                str(REPO / "layout" / "toolchain_pin.py"),
                "check",
                "--pin",
                str(pin_path),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_committed_pin_is_well_formed_and_pins_its_commands(self):
        pin = self.tp.load_pin(PIN_PATH)
        self.assertIn("drc", pin["klt_required_commands"])
        self.assertIn("gen", pin["klt_required_commands"])
        self.assertIn("netlist", pin["klt_required_commands"])
        self.assertIn("lvs", pin["klt_required_commands"])
        self.assertIn("erc", pin["klt_required_commands"])
        self.assertIn("signoff", pin["klt_required_commands"])
        self.assertIn("extract", pin["klt_required_commands"])
        self.assertIn("deck", pin["klt_required_commands"])
        self.assertTrue(pin["klt_install"].endswith("@" + pin["klt_last_verified_commit"]))

    def test_pinned_identity_passes_and_is_reported(self):
        pin = self.tp.load_pin(PIN_PATH)
        identity = {
            "git_commit": pin["klt_last_verified_commit"],
            "version": "0.10.8.dev201+gc3e630d28f19",
            "dirty": False,
            "commands": [{"name": n} for n in pin["klt_required_commands"]],
        }
        self.assertEqual(self.tp.check(pin, identity), [])
        result = self.run_check(PIN_PATH, identity)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "exposes drc, gen, netlist, lvs, erc, cell-hash, signoff, version, pdk, extract, deck",
            result.stdout,
        )

    def test_a_missing_pinned_command_fails_and_names_the_fix(self):
        pin = self.tp.load_pin(PIN_PATH)
        identity = {"git_commit": pin["klt_last_verified_commit"], "commands": [{"name": "drc"}]}
        self.assertEqual(
            self.tp.check(pin, identity),
            [
                f"installed klt does not expose the pinned command '{name}'"
                for name in (
                    "gen",
                    "netlist",
                    "lvs",
                    "erc",
                    "cell-hash",
                    "signoff",
                    "version",
                    "pdk",
                    "extract",
                    "deck",
                )
            ],
        )
        result = self.run_check(PIN_PATH, identity)
        self.assertEqual(result.returncode, 1)
        self.assertIn("'lvs'", result.stderr)
        self.assertIn("'signoff'", result.stderr)
        self.assertIn(pin["klt_install"], result.stderr)

    def test_a_different_commit_or_dirty_build_fails(self):
        pin = self.tp.load_pin(PIN_PATH)
        for change in ({"git_commit": "b" * 40}, {"dirty": True}):
            identity = {
                "git_commit": pin["klt_last_verified_commit"],
                "commands": [{"name": n} for n in pin["klt_required_commands"]],
            }
            identity.update(change)
            self.assertEqual(len(self.tp.check(pin, identity)), 1, change)

    def test_install_spec_needs_no_klt_and_only_a_valid_pin(self):
        """CI resolves the install URL before any klt exists, so
        ``install-spec`` must not probe the tool."""
        no_tools = dict(os.environ, PATH=self.temp.name)
        result = subprocess.run(
            [sys.executable, str(REPO / "layout" / "toolchain_pin.py"), "install-spec"],
            capture_output=True,
            text=True,
            env=no_tools,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), self.tp.load_pin(PIN_PATH)["klt_install"])
        result = subprocess.run(
            [
                sys.executable,
                str(REPO / "layout" / "toolchain_pin.py"),
                "install-spec",
                "--pin",
                "/dev/null",
            ],
            capture_output=True,
            text=True,
            env=no_tools,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")

    def test_malformed_pins_are_refused(self):
        path = Path(self.temp.name) / "pin.json"
        bad = [
            {"klt_install": "git+https://github.com/2AMLogic/klayout-tools@main"},
            {"klt_install": "klayout-tools==0.9.2"},
            {"klt_last_verified_commit": "b" * 40},
            {"klt_required_commands": []},
            {"klt_required_commands": ["drc", "drc"]},
            {"klt_required_commands": ["drc", " "]},
            {"klayout_package_min": "0.30"},
        ]
        for override in bad:
            with self.subTest(override=override):
                write_pin(path, **override)
                with self.assertRaises(self.tp.PinError):
                    self.tp.load_pin(path)
        path.write_text('{"klt_install": "x", "klt_install": "y"}')
        with self.assertRaises(self.tp.PinError):
            self.tp.load_pin(path)

    def test_a_well_formed_alternative_pin_passes(self):
        path = write_pin(Path(self.temp.name) / "ok.json")
        pin = self.tp.load_pin(path)
        self.assertEqual(self.tp.check(pin, identity_for(pin)), [])


class ReuseCheckTests(unittest.TestCase):
    def test_clean_checkout_passes(self):
        result = subprocess.run(
            [sys.executable, str(REUSE_CHECK), str(REPO)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads((REPO / "reuse.lock.json").read_text()), {"schema": 1, "imports": []}
        )

    def test_a_violation_propagates_a_failure(self):
        with tempfile.TemporaryDirectory(prefix="reuse-") as temp:
            Path(temp, "reuse.lock.json").write_text('{"schema": 2, "imports": []}')
            result = subprocess.run(
                [sys.executable, str(REUSE_CHECK), temp],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("schema must be 1", result.stderr)

    def test_vendored_script_is_the_verbatim_upstream_copy(self):
        digest = hashlib.sha256(REUSE_CHECK.read_bytes()).hexdigest()
        self.assertEqual(digest, REUSE_CHECK_SHA256)
        self.assertTrue(os.access(REUSE_CHECK, os.X_OK))


def heading_anchors(text: str) -> set[str]:
    """The fragments GitHub gives ``text``'s headings."""
    anchors: set[str] = set()
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        heading = None if fenced else re.match(r"#{1,6} +(.*)", line)
        if heading:
            slug = re.sub(r"[^\w\- ]", "", heading[1].strip().lower()).replace(" ", "-")
            anchor, n = slug, 0
            while anchor in anchors:
                n += 1
                anchor = f"{slug}-{n}"
            anchors.add(anchor)
    return anchors


class SectionLinks(unittest.TestCase):
    def test_every_readme_fragment_under_sim_names_a_heading(self):
        checked = 0
        broken = []
        for source in sorted(fx.SIM_DIR.rglob("*.md")):
            links = re.findall(r"\]\(([^()\s]*README\.md)#([^()\s]+)\)", source.read_text(encoding="utf-8"))
            for target, fragment in links:
                if "://" in target:
                    continue
                checked += 1
                anchors = heading_anchors((source.parent / target).read_text(encoding="utf-8"))
                if fragment not in anchors:
                    broken.append(f"{source.relative_to(REPO)} -> {target}#{fragment}")
        self.assertGreater(checked, 0)
        self.assertEqual(broken, [])


if __name__ == "__main__":
    unittest.main()
