"""Hermetic tests for ``harness/compare.py``: synthetic records and control
directories, no simulator and no PDK.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import _fixture as fx  # noqa: F401  (puts sim/ on sys.path)
from harness import compare, dut

N = dut.FIXTURES["N"]
NOMINAL = dut.NOMINAL.id
COLD, HOT = (c.id for c in dut.CONDITIONS[1:3])


def ac_text(r_neg: float) -> str:
    """A ``wrdata`` AC sweep whose motional root has resistance ``-r_neg``."""
    step = dut.AC_SPAN / (dut.AC_POINTS - 1)
    rows = []
    for k in range(dut.AC_POINTS):
        f = N.f_s + k * step
        w = dut.TAU * f
        # Im(Z) that leaves a residual rising through zero mid-sweep.
        im = 1.0 / (w * N.c_m) - w * N.l_m + (k - dut.AC_POINTS / 2 + 0.5)
        rows.append(f"{f!r} {-r_neg!r} {f!r} {im!r}")
    return "\n".join(rows) + "\n"


def point(cid: str, r_neg: float | None = 600.0, **values) -> dict:
    condition = next(c for c in dut.CONDITIONS if c.id == cid)
    return {"fixture": "N", "condition": condition.as_dict(), "r_neg_ohm": r_neg,
            "margin": None if r_neg is None else r_neg / dut.ESR_MAX,
            "ac": {"status": "ok"}, "tran_status": "ok", "tran_message": "", **values}


class NegativeControlTests(unittest.TestCase):
    UNIT = f"ac_N_{NOMINAL}"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.control = Path(tmp.name) / "control"
        self.baseline = Path(tmp.name) / "corners" / "sch"
        self.control.mkdir()
        self.baseline.mkdir(parents=True)
        patcher = patch.object(compare, "CORNERS", self.baseline.parent)
        patcher.start()
        self.addCleanup(patcher.stop)
        deck = f"{self.UNIT}.spice"
        (self.control / deck).write_text("deck\n")
        (self.baseline / deck).write_text("deck\n")
        (self.control / "units.json").write_text(json.dumps(
            {"units": [{"id": self.UNIT, "deck": deck, "fixture": "N", "condition": NOMINAL}]}))
        self.write_report("pass", b"deck\n")
        (self.control / f"{self.UNIT}.{dut.OUT_NAME}").write_text(ac_text(600.0))
        self.sch = dut.analyze_ac(ac_text(600.0), N)["r_neg_ohm"]

    def write_report(self, status: str, deck: bytes) -> None:
        (self.control / "report.json").write_text(json.dumps(
            {"units": [{"id": self.UNIT, "status": status, "deck_sha256": hashlib.sha256(deck).hexdigest()}]}))

    def check(self, sch: float | None = None):
        pairs = {"N": ({NOMINAL: point(NOMINAL, self.sch if sch is None else sch)},
                       {NOMINAL: point(NOMINAL, 550.0)})}
        return compare.negative_control(self.control, pairs, {"N": ("sch", "ext")})

    def test_a_reproduced_baseline_is_tabulated(self):
        self.assertEqual(self.check()[-1], f"| {self.UNIT} | yes | 600.00 | 600.00 | 550.00 |")

    def test_a_unit_that_did_not_pass_is_refused(self):
        self.write_report("error", b"deck\n")
        with self.assertRaisesRegex(ValueError, "did not run the archived deck"):
            self.check()

    def test_a_report_of_another_deck_is_refused(self):
        self.write_report("pass", b"other\n")
        with self.assertRaisesRegex(ValueError, "did not run the archived deck"):
            self.check()

    def test_a_deck_unlike_the_baseline_is_refused(self):
        (self.baseline / f"{self.UNIT}.spice").write_text("other\n")
        with self.assertRaisesRegex(ValueError, "does not reproduce"):
            self.check()

    def test_another_r_neg_is_refused(self):
        with self.assertRaisesRegex(ValueError, "does not reproduce"):
            self.check(sch=601.0)

    def test_an_output_without_r_neg_is_refused(self):
        (self.control / f"{self.UNIT}.{dut.OUT_NAME}").write_text("")
        with self.assertRaisesRegex(ValueError, "does not reproduce"):
            self.check()


class TableTests(unittest.TestCase):
    def test_missing_worker_result_and_simulator_timeout(self):
        refused = "KLT unit status: error: batch_no_capacity"
        timeout = "KLT unit status: timeout: ngspice exceeded the deck timeout"
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "ext"
            bundle.mkdir()
            points = [
                point(NOMINAL, tran_status="error", tran_message=refused),
                point(COLD, tran_status="error", tran_message=timeout),
            ]
            (bundle / "record.json").write_text(json.dumps({"points": points}))
            for cid, sim in (
                (NOMINAL, {"status": "error", "exit_code": None}),
                (COLD, {"status": "timeout", "deck_sha256": "a" * 64, "exit_code": None}),
            ):
                (bundle / f"tran_N_{cid}.json").write_text(json.dumps({"simulation": sim}))
            with patch.object(compare, "CORNERS", bundle.parent):
                _, recorded = compare.load("ext", "N")
        self.assertIn("transient execution unconfirmed", compare.status(recorded[NOMINAL]))
        self.assertIn(refused, compare.status(recorded[NOMINAL]))
        self.assertIn("transient ran with error", compare.status(recorded[COLD]))
        self.assertIn(timeout, compare.status(recorded[COLD]))

    def test_error_evidence_must_bind_a_deck_and_confirm_execution(self):
        deck = {"deck_sha256": "a" * 64}
        self.assertTrue(compare.confirmed_run("error", {**deck, "exit_code": 1}))
        self.assertFalse(compare.confirmed_run("error", {"status": "timeout"}))
        self.assertFalse(compare.confirmed_run("error", {**deck, "status": "error", "exit_code": None}))
        self.assertFalse(compare.confirmed_run(None, {}))
        self.assertTrue(compare.confirmed_run("no_oscillation", {}))

    def test_worst_is_bolded_and_change_is_na_when_a_side_is_missing(self):
        quantities = {label: (value, spec, badness) for label, value, spec, badness in compare.QUANTITIES}
        sch = {NOMINAL: point(NOMINAL, 600.0, irms_a=1e-3), COLD: point(COLD, 300.0, irms_a=2e-3),
               HOT: point(HOT, 500.0, irms_a=3e-3)}
        ext = {NOMINAL: point(NOMINAL, 550.0, irms_a=4e-3), COLD: point(COLD, None, irms_a=2e-3),
               HOT: point(HOT, 250.0, irms_a=1e-3)}
        for label, expected in (
            ("R_neg (ohm)", {NOMINAL: ["600.0", "550.0", "-50.0"], COLD: ["**300.0**", "n/a", "n/a"],
                             HOT: ["500.0", "**250.0**", "-250.0"]}),
            ("Motional current I_m,rms (mA), worst = largest",
             {NOMINAL: ["1.0000", "**4.0000**", "+3.0000"], COLD: ["2.0000", "2.0000", "+0.0000"],
              HOT: ["**3.0000**", "1.0000", "-2.0000"]}),
        ):
            value, spec, badness = quantities[label]
            lines = compare.quantity_table(label, value, spec, badness, {"N": (sch, ext)})
            rows = {cells[0]: cells[1:] for cells in
                    ([c.strip() for c in line.strip("|").split("|")] for line in lines if line.startswith("|"))}
            for cid, cells in expected.items():
                self.assertEqual(rows[cid], cells, f"{label} at {cid}")

    def test_render_survives_a_zero_margin_and_no_gds_digest(self):
        records = {
            "sch": {NOMINAL: point(NOMINAL, 600.0), COLD: point(COLD, 0.0)},
            "ext": {NOMINAL: point(NOMINAL, 550.0), COLD: point(COLD, 100.0)},
        }
        experiment = dut.EXPERIMENT_DIR
        control = experiment / "comparisons" / "control"
        output_dir = experiment / "comparisons" / "grid"
        with patch.object(compare, "load", lambda rid, fixture: ({"dut_sha256": "abc"}, records[rid])), \
                patch.object(compare, "negative_control", return_value=[]):
            text = compare.render({"N": ("sch", "ext")}, control, output_dir)
        self.assertIn("[`ext`](../../records/ext.md)", text)
        self.assertIn("[evidence](../control/negative-control/)", text)
        self.assertIn("N has confirmed transient runs at 2 of 25 conditions", text)
        self.assertIn("| `abc` | `not recorded` |", text)
        self.assertIn("-8.33 to -8.33", text)


class SubcircuitCheckTests(unittest.TestCase):
    def test_a_file_without_the_named_subcircuit_and_pins_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.spice"
            for header in (".SUBCKT other VDD VSS XIN XOUT EN CLKOUT",
                           ".SUBCKT pierce_osc_v3 VSS VDD XIN XOUT EN CLKOUT"):
                path.write_text(header + "\n.ENDS\n")
                with self.assertRaisesRegex(ValueError, "must define .SUBCKT pierce_osc_v3"):
                    dut.load_dut("pierce_osc_v3", path)


if __name__ == "__main__":
    unittest.main()
