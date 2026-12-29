"""Hermetic tests for the DUT benches (``harness/dut.py``): no simulator and
no PDK. They pin the fixtures and the grid to the spec draft, check the
motional-plane root against the closed form of ``bvd.PierceStage``, exercise
the steady-state reference interval and the startup timing logic on the
spec's analytic envelopes, and check the deck composition and the ``klt
sim`` request. ``DutPdkBench`` runs one AC deck against an installed PDK
and is skipped when none is found.
"""

from __future__ import annotations

import argparse
import platform
import gzip
import hashlib
import io
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import _fixture as fx  # noqa: F401  (puts sim/ on sys.path)
from harness import bvd, dut

TOL = 0.01


class FixtureTests(unittest.TestCase):
    def test_fixtures_match_the_spec_tables(self):
        n, h = dut.FIXTURES["N"], dut.FIXTURES["H"]
        self.assertAlmostEqual(n.l_m, 12.93811e-3, delta=2e-3 * 12.93811e-3)
        self.assertAlmostEqual(h.l_m, 12.93677e-3, delta=2e-3 * 12.93677e-3)
        self.assertAlmostEqual(n.l_m / h.l_m, 1.0001035, delta=2e-4)
        self.assertAlmostEqual(TAU_Q(n), 97536, delta=40)
        self.assertAlmostEqual(TAU_Q(h), 32510, delta=20)
        self.assertEqual(n.c_ext, 9e-12)
        self.assertEqual(h.c_ext, 13e-12)
        self.assertAlmostEqual(n.leg_pf, 19.5)
        self.assertAlmostEqual(h.leg_pf, 24.5)

    def test_loaded_frequencies_reproduce_24_mhz(self):
        for name, ppm in (("N", 3.5), ("H", -1.6)):
            f = dut.FIXTURES[name]
            f_l = f.f_s * math.sqrt(1.0 + f.c_m / (f.c_0 + f.leg_pf * 1e-12 / 2))
            self.assertAlmostEqual((f_l / 24e6 - 1.0) * 1e6, ppm, delta=0.5, msg=name)

    def test_grid_is_nominal_plus_24(self):
        self.assertEqual(len(dut.CONDITIONS), 25)
        self.assertTrue(dut.CONDITIONS[0].nominal)
        ids = [c.id for c in dut.CONDITIONS]
        self.assertEqual(len(set(ids)), 25)
        self.assertEqual(dut.MOS_SECTIONS["tt"], "typical")
        self.assertEqual({c.process for c in dut.CONDITIONS[1:]}, {"ss", "ff", "sf", "fs"})
        for c in dut.CONDITIONS[1:]:
            self.assertIn(c.temp_c, (-40.0, 25.0, 125.0))
            self.assertIn(c.vdd, (2.97, 3.63))


def TAU_Q(f: dut.Fixture) -> float:
    return dut.TAU * f.f_s * f.l_m / f.r_m


def spec_plane_sweep(fixture: dut.Fixture, stage: bvd.PierceStage):
    """``(freqs, Z_osc)`` of the ideal stage at the spec plane (C_0 retained)."""
    freqs = [fixture.f_s + k * 5.0 for k in range(dut.AC_POINTS)]
    zs = []
    for f in freqs:
        s = 1j * dut.TAU * f
        zs.append(1.0 / (1.0 / stage.impedance(s) + s * fixture.c_0))
    return freqs, zs


def wrdata_text(freqs, zs) -> str:
    return "".join(f"{f!r} {z.real!r} {f!r} {z.imag!r}\n" for f, z in zip(freqs, zs))


class MotionalPlaneTests(unittest.TestCase):
    def setUp(self):
        self.n = dut.FIXTURES["N"]
        c_leg = self.n.leg_pf * 1e-12
        self.stage = bvd.PierceStage(1.0e-3, c_leg, c_leg)

    def test_root_is_the_loaded_resonance_and_r_neg_matches_the_closed_form(self):
        freqs, zs = spec_plane_sweep(self.n, self.stage)
        f_root, z = dut.motional_root(freqs, zs, self.n)
        c_load = c_load_of(self.n)
        f_l = bvd.f_load_form(xtal_of(self.n), c_load)
        self.assertAlmostEqual(f_root / f_l, 1.0, delta=1e-4)
        # classic-plane negative resistance referred through C_0
        r_neg = -self.stage.impedance(1j * dut.TAU * f_l).real / (1.0 + self.n.c_0 / c_load) ** 2
        self.assertAlmostEqual(-z.real / r_neg, 1.0, delta=TOL)
        self.assertLess(z.real, 0.0)

    def test_analyze_ac_reports_margin_against_60_ohm(self):
        freqs, zs = spec_plane_sweep(self.n, self.stage)
        out = dut.analyze_ac(wrdata_text(freqs, zs), self.n)
        self.assertEqual(out["status"], "ok")
        self.assertAlmostEqual(out["margin"], out["r_neg_ohm"] / 60.0)
        self.assertEqual(out["verdict"], "pass" if out["margin"] >= 3.0 else "fail")
        weak = bvd.PierceStage(1.0e-5, self.stage.c_1, self.stage.c_2)
        freqs, zs = spec_plane_sweep(self.n, weak)
        out = dut.analyze_ac(wrdata_text(freqs, zs), self.n)
        self.assertEqual(out["verdict"], "fail")

    def test_complete_no_root_fails_margin_and_broken_sweeps_are_errors(self):
        freqs = [self.n.f_s + k * 5.0 for k in range(dut.AC_POINTS)]
        text = wrdata_text(freqs, [complex(-10.0, -1e6)] * len(freqs))
        out = dut.analyze_ac(text, self.n)
        summary = dut.point_summary(out, {}, self.n, dut.NOMINAL)
        self.assertEqual(summary["verdicts"]["margin"], "fail")
        self.assertIsNone(summary["f_root_hz"])
        rows = text.splitlines()
        for broken in (rows[:-1], rows[:3] + rows[4:], [rows[1]] + rows[1:],
                       ["bad row"] + rows[1:], [rows[0].replace("-10.0", "nan")] + rows[1:]):
            with self.subTest(first=broken[0], length=len(broken)):
                self.assertEqual(dut.analyze_ac("\n".join(broken), self.n)["status"], "error")


def xtal_of(fixture: dut.Fixture) -> bvd.Bvd:
    return bvd.Bvd(fixture.r_m, fixture.l_m, fixture.c_m, fixture.c_0)


def c_load_of(fixture: dut.Fixture) -> float:
    return fixture.leg_pf * 1e-12 / 2


class EnvelopeLogicTests(unittest.TestCase):
    """The spec's known-answer startup controls through the DUT timing path."""

    T = 1.0 / 24e6

    def envelope(self, amp):
        return [{"k": k, "t_end": (k + 1) * self.T, "vpp": a, "irms_sq": a * a} for k, a in enumerate(amp)]

    def test_geometric_drift_gives_a_bounded_interval_containing_the_limit(self):
        values = [1.0 - 0.01 * 0.998 ** k for k in range(512)]
        ref = dut.reference_interval(values, geometric_tail=True)
        self.assertTrue(ref["bounded"])
        self.assertLessEqual(ref["lo"], 1.0)
        self.assertGreater(ref["hi"], 0.9999)
        self.assertLess(ref["half_width"], 0.01)

    def test_unresolved_drift_is_not_a_bound(self):
        self.assertFalse(dut.reference_interval([1.0 + 1e-5 * k for k in range(512)], geometric_tail=True)["bounded"])
        noise = [1.0 + 1e-6 * (-1) ** k for k in range(512)]
        self.assertFalse(dut.reference_interval(noise, geometric_tail=True)["bounded"])
        # A slightly concave ramp has q just below one, unlike the exact
        # linear control. A large tail estimate also must not certify a bound.
        for factor in (0.99999, 0.999):
            values = [1.0 - factor ** (k + 1) for k in range(512)]
            ref = dut.reference_interval(values, geometric_tail=True)
            self.assertFalse(ref["bounded"])
            self.assertGreaterEqual(ref["lo"], 0)
        # Even a convincingly geometric-looking record needs a justified tail.
        self.assertFalse(dut.reference_interval([1.0 - 0.01 * 0.998 ** k for k in range(512)])["bounded"])
        with self.assertRaises(ValueError):
            dut.reference_interval([1.0] * 512, reference=(-1.0, 2.0))

    def test_insufficient_record_control(self):
        amp = [1.0 - math.exp(-((k + 1) * self.T) / 1e-3) for k in range(int(2.6e-3 / self.T))]
        t90 = dut.first_hold(self.envelope(amp), "vpp", 0.9)
        self.assertAlmostEqual(t90, math.log(10.0) * 1e-3, delta=2 * self.T)
        short = amp[: int(2.0e-3 / self.T)]
        self.assertIsNone(dut.first_hold(self.envelope(short), "vpp", 0.9))
        longer = amp[: int(2.3032e-3 / self.T)]
        self.assertIsNone(dut.first_hold(self.envelope(longer), "vpp", 0.9))
        exact = {"lo": 1.0, "hi": 1.0, "bounded": True}
        n, h = dut.FIXTURES["N"], dut.FIXTURES["H"]
        self.assertEqual(dut.startup_result(self.envelope(short), exact, n, True)["verdict"], "incomplete")
        self.assertEqual(dut.startup_result(self.envelope(amp), exact, n, True)["verdict"], "fail")
        self.assertEqual(dut.startup_result(self.envelope(amp), exact, h, True)["verdict"], "pass")
        self.assertEqual(dut.startup_result(self.envelope(short), exact, h, True)["verdict"], "incomplete")

    def test_slow_settling_control(self):
        k = ((1.0 - 0.015 * math.exp(-1.5e-3 / 30e-3)) / 0.9 - 1.0) * math.exp(1.5e-3 / 0.08e-3)
        ts = [(n + 1) * self.T for n in range(int(10e-3 / self.T))]
        amp = [(1.0 - 0.015 * math.exp(-t / 30e-3)) / (1.0 + k * math.exp(-t / 0.08e-3)) for t in ts]
        env = self.envelope(amp)
        t90 = dut.first_hold(env, "vpp", 0.9)
        self.assertAlmostEqual(t90, 1.5e-3, delta=3 * self.T)
        # within 1 % of the analytic reference 1 the last cycles still are not settled
        self.assertIsNone(dut.first_settle(env, "vpp", 0.99, 1.01))
        settled = dut.first_settle(env, "vpp", 0.98, 1.0 / 0.98)
        self.assertIsNotNone(settled)
        exact = {"lo": 1.0, "hi": 1.0, "bounded": True}
        # Include the deadline itself even when a float rounds to one cycle shy.
        env.append({"t_end": 0.010, "vpp": amp[-1], "irms_sq": amp[-1] ** 2})
        self.assertEqual(dut.settling_result(env, exact, exact, True)["verdict"], "fail")
        wide = {"lo": 0.98, "hi": 1.02, "bounded": True}
        on = self.envelope([0.1] + [1.0] * 99)
        self.assertEqual(dut.settling_result(on, wide, exact, True, tail_bounded=True)["verdict"], "incomplete")
        self.assertEqual(dut.settling_result(on, exact, exact, True)["verdict"], "incomplete")
        self.assertEqual(dut.settling_result(on, exact, exact, False, tail_bounded=True)["verdict"], "incomplete")
        self.assertEqual(dut.settling_result(on, exact, exact, True, tail_bounded=True),
                         {"verdict": "pass", "t_s": 2 * self.T})
        for row in on:
            row["irms_sq"] = 0.5
        self.assertEqual(dut.settling_result(on, exact, exact, True, tail_bounded=True)["verdict"], "incomplete")

    def test_trapezoidal_rule_frequency_bias_at_the_deck_step(self):
        n = dut.FIXTURES["N"]
        self.assertAlmostEqual(dut.trap_rule_bias_ppm(23.9521e6, n), 2050, delta=60)
        self.assertGreater(dut.trap_rule_bias_ppm(24e6, n), 2000)
        fine = dut.TMAX_PER_CYCLE * 10
        self.assertLess(dut.trap_rule_bias_ppm(24e6, n, fine), 25)

    def test_ceiling_verdict(self):
        self.assertEqual(dut.ceiling_verdict(80e-6, 99e-6, 100e-6, True), "pass")
        self.assertEqual(dut.ceiling_verdict(101e-6, 120e-6, 100e-6, True), "fail")
        self.assertEqual(dut.ceiling_verdict(95e-6, 105e-6, 100e-6, True), "incomplete")
        self.assertEqual(dut.ceiling_verdict(10e-6, 20e-6, 100e-6, False), "incomplete")


class CurrentControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls = dut.planted_current_controls()

    def test_drive_across_profiles_and_overdrive_sine(self):
        n = self.controls["profile_N"]["drive"]
        h = self.controls["profile_H"]["drive"]
        self.assertAlmostEqual(n["value_w"] * 1e6, 80.0)
        self.assertAlmostEqual(h["value_w"] * 1e6, 117.6)
        self.assertGreater(h["value_w"], n["value_w"])
        self.assertEqual((n["verdict"], h["verdict"]), ("pass", "fail"))
        over = self.controls["drive_240uW"]["drive"]
        self.assertAlmostEqual(over["value_w"] * 1e6, 240, delta=0.02)
        self.assertEqual(over["verdict"], "fail")

    def test_slow_drift_is_incomplete_or_fails_with_exact_references(self):
        for key, verdict in (("windows", "incomplete"), ("exact", "fail"), ("spanning", "incomplete")):
            result = self.controls[f"slow_drift_{key}"]
            self.assertTrue(result["stability_ok"])
            self.assertAlmostEqual(result["drive"]["value_w"] * 1e6, 99.778, places=3)
            self.assertAlmostEqual(result["active"]["mean_a"] * 1e6, 599.342, places=3)
            self.assertEqual(result["drive"]["verdict"], verdict)
            self.assertEqual(result["active"]["verdict"], verdict)
        exact = self.controls["slow_drift_exact"]
        self.assertAlmostEqual(exact["drive"]["lo_w"] * 1e6, 101)
        self.assertAlmostEqual(exact["active"]["lo_a"] * 1e6, 603)

    def test_planted_active_and_standby_current(self):
        for name, expected in (("active_N", 650), ("active_H", 1300)):
            active = self.controls[name]["active"]
            self.assertAlmostEqual(active["mean_a"] * 1e6, expected)
            self.assertEqual(active["verdict"], "fail")
        self.assertEqual(self.controls["standby_leakage"]["verdict"], "fail")

    def test_unstable_record_cannot_pass_even_with_reference(self):
        n = dut.FIXTURES["N"]
        data = [{"irms": 2e-3, "idd": 100e-6, "vpp": 1, "period": n.t_cycle}] * 510
        stable = dut.stability(data)["ok"]
        self.assertFalse(stable)
        _, drive, active = dut.current_results(data, n, True, stable,
                                                {"irms": (2e-3, 2e-3), "idd": (100e-6, 100e-6)})
        self.assertEqual((drive["verdict"], active["verdict"]), ("incomplete", "incomplete"))


class EsrControlTests(unittest.TestCase):
    def test_decay_control_requires_noise_floor_and_no_clock(self):
        tau, amplitude = 20e-6, 1e-6
        period = dut.FIXTURES["N"].t_cycle
        start, end = 10e-6, 10e-6 + 10 * tau
        unit = {"start_s": start, "end_s": end}
        t = [k * period / 40 for k in range(40 * round(end / period) + 80)]
        sustained = [amplitude * math.sin(dut.TAU * x / period) for x in t]
        decaying = [i * math.exp(-(x - start) / tau) for x, i in zip(t, sustained)]
        meas = {"control_clk_min": 0.0, "control_clk_max": 0.01}

        result = dut.esr_control_result(unit, t, decaying, meas, 3.3)
        self.assertEqual(result["verdict"], "pass")
        # RMS of the decaying sine over the first and last 32 cycles.
        ratio = 32 * period / tau
        early = amplitude / 2 * math.sqrt((1 - math.exp(-2 * ratio)) / ratio)
        late = early * math.exp(ratio - 10)
        self.assertAlmostEqual(result["early_rms_a"] / early, 1.0, delta=TOL)
        self.assertAlmostEqual(result["late_rms_a"] / late, 1.0, delta=TOL)

        self.assertEqual(dut.esr_control_result(unit, t, sustained, meas, 3.3)["verdict"], "fail")
        self.assertEqual(dut.esr_control_result(unit, t[:-200], decaying[:-200], meas, 3.3)["verdict"], "incomplete")
        meas["control_clk_max"] = 3.3
        self.assertEqual(dut.esr_control_result(unit, t, decaying, meas, 3.3)["verdict"], "fail")


class DutReportingTests(unittest.TestCase):
    def test_no_oscillation_missing_rows_are_incomplete(self):
        summary = dut.point_summary({"verdict": "fail", "status": "ok"},
                                    {"status": "no_oscillation"}, dut.FIXTURES["H"], dut.NOMINAL)
        self.assertEqual(summary["verdicts"]["margin"], "fail")
        self.assertTrue(all(summary["verdicts"][r] == "incomplete" for r in dut.ROWS if r != "margin"))
        summary = dut.point_summary({"status": "error"}, {"status": "error"}, dut.FIXTURES["N"], dut.NOMINAL)
        self.assertTrue(all(v == "error" for v in summary["verdicts"].values()))

    def test_analyze_rejects_wrong_supply_temperature_and_restored_deck(self):
        condition = dut.Condition("ff", 25.0, 2.97)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unit = dut.compose(root, [condition], {"N": dut.FIXTURES["N"]}, "pierce_osc_v1")[0]
            (root / "units.json").write_text(json.dumps({"units": [unit], "dut": "pierce_osc_v1"}))
            udir = root / unit["id"]
            udir.mkdir()
            path = root / unit["deck"]
            original = path.read_bytes()
            wrong = original.replace(b"vdd_val=2.97", b"vdd_val=3.30")
            for executed, archived, vdd, temp, reason in (
                (wrong, wrong, 3.30, 25, "simulated VDD"),
                (wrong, original, 3.30, 25, "deck SHA-256"),
                (original, original, 2.97, -40, "simulated temperatures"),
            ):
                with self.subTest(reason=reason):
                    path.write_bytes(archived)
                    report = {"backend": "batch",
                              "units": [{"id": unit["id"], "deck": unit["deck"], "status": "pass",
                                         "deck_sha256": hashlib.sha256(executed).hexdigest()}]}
                    (root / "report.json").write_text(json.dumps(report))
                    (udir / "stdout.bin").write_text(f"actual_vdd = {vdd}\nDoing analysis at TEMP = {temp} and TNOM = 27\n")
                    with patch.object(dut.toolchain, "check", return_value=[]), patch.object(dut, "write_record") as write:
                        with redirect_stderr(io.StringIO()) as err:
                            code = dut.main(["analyze", tmp, "--decks", tmp, "--report", str(root / "report.json")])
                        self.assertEqual(code, 2)
                        self.assertIn(reason, err.getvalue())
                        write.assert_not_called()

    def test_remote_missing_stamp_never_uses_local_version(self):
        with patch.object(dut, "pdk_stamp", return_value="local") as stamp:
            self.assertEqual(dut.reported_toolchain({"environment": {"engine_version": "47"}}, "batch"),
                             ("unknown", "47"))
            stamp.assert_not_called()

    def test_batch_worker_stamp_text_is_the_reported_pdk_version(self):
        pin = dut.toolchain.load_pins()["pdk_version"]
        worker = {"pdk": {"variant": "gf180mcuD", "stamp_scheme": "sources-sha256", "stamp_text": pin,
                          "models_staged": False, "stamp_scope": "executed"},
                  "pdk_stamp_comparison": {"status": "match"}}
        report = {"environment": {"engine_version": "47", "remote": {"worker_environment": worker}}}
        with patch.object(dut, "pdk_stamp", return_value="local") as stamp:
            self.assertEqual(dut.reported_toolchain(report, "batch"), (pin, "47"))
            worker["pdk"]["stamp_text"] = ""
            self.assertEqual(dut.reported_toolchain(report, "batch"), ("unknown", "47"))
            worker["pdk"]["stamp_text"] = pin
            del worker["pdk"]["stamp_scope"]
            self.assertEqual(dut.reported_toolchain(report, "batch"), ("unknown", "47"))
            stamp.assert_not_called()

    def test_image_scope_stamp_never_establishes_the_executed_models(self):
        """A stamp of the image tree says nothing about staged models that
        ran instead, so the pinned text must not yield a conforming record."""
        pin = dut.toolchain.load_pins()["pdk_version"]
        for staged, scope, comparison in (
            (True, "image", {"basis": "staged_model_inputs", "status": "mismatch"}),
            (True, "image", {"basis": "staged_model_inputs", "status": "not_comparable"}),
            (True, "image", {"basis": "staged_model_inputs", "status": "match", "client_stamp": pin}),
            (False, "image", {"status": "not_comparable", "reason": "stamp_scope_image"}),
            (True, "executed", {"status": "match"}),
        ):
            for field in ("stamp_text", "version"):
                with self.subTest(staged=staged, scope=scope, comparison=comparison["status"], field=field):
                    worker = {"pdk": {"variant": "gf180mcuD", field: pin, "models_staged": staged,
                                      "stamp_scope": scope},
                              "pdk_stamp_comparison": comparison}
                    report = {"environment": {"engine_version": "47", "remote": {"worker_environment": worker}}}
                    with patch.object(dut, "pdk_stamp", return_value=pin) as local_stamp:
                        found, ngspice = dut.reported_toolchain(report, "batch")
                        local_stamp.assert_not_called()
                    self.assertEqual(found, "unknown")
                    drifts = dut.toolchain.check(found, f"ngspice-{ngspice}", platform.python_version())
                    self.assertEqual([d.tool for d in drifts], ["pdk"])

    def test_executed_multiline_stamp_is_compared_by_its_first_line(self):
        pin = dut.toolchain.load_pins()["pdk_version"]
        text = pin + "\ngf180mcu_fd_pr 9f992d5a9186d1f7820c58f039c484ad35b2edea\n"
        worker = {"pdk": {"variant": "gf180mcuD", "stamp_text": text, "models_staged": False,
                          "stamp_scope": "executed"}}
        report = {"environment": {"engine_version": "47", "remote": {"worker_environment": worker}}}
        found, ngspice = dut.reported_toolchain(report, "batch")
        self.assertEqual(found, pin)
        self.assertEqual(dut.toolchain.check(found, f"ngspice-{ngspice}", platform.python_version()), [])
        worker["pdk"]["stamp_text"] = "open_pdks 0000000\n" + pin + "\n"
        found, ngspice = dut.reported_toolchain(report, "batch")
        self.assertEqual([d.tool for d in dut.toolchain.check(found, f"ngspice-{ngspice}", platform.python_version())],
                         ["pdk"])

    def test_split_deck_list_needs_one_revision_from_every_shard(self):
        pin = dut.toolchain.load_pins()["pdk_version"]
        worker = {"pdk": {"stamp_text": pin, "models_staged": False, "stamp_scope": "executed"}}
        other = {"pdk": {"stamp_text": "open_pdks 0000000", "models_staged": False, "stamp_scope": "executed"}}
        for second, expected in ((worker, pin), (other, "unknown"), ({}, "unknown")):
            report = {"environment": {"engine_version": "47", "remote": {"shards": [
                {"remote": {"worker_environment": worker}}, {"remote": {"worker_environment": second}}]}}}
            with patch.object(dut, "pdk_stamp", return_value=pin):
                self.assertEqual(dut.reported_toolchain(report, "batch"), (expected, "47"))

    def test_failed_unit_carries_its_reason(self):
        self.assertEqual(dut.unit_failure(None), "KLT unit status: missing")
        unit = {"status": "error", "diagnostics": [{"code": "batch_no_capacity", "message": "no\n room"}]}
        self.assertEqual(dut.unit_failure(unit), "KLT unit status: error: batch_no_capacity: no room")

    def test_analyze_refuses_drift_before_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            (build / "units.json").write_text(json.dumps({"dut": "pierce_osc_v1", "units": []}))
            report = build / "report.json"
            report.write_text(json.dumps({"backend": "batch", "environment": {"engine_version": "46",
                             "remote": {"worker_environment": {"pdk": {"version": "different"}}}}}))
            with patch.object(dut, "collect_unit") as collect, patch.object(dut, "write_record") as write:
                self.assertEqual(dut.main(["analyze", tmp, "--decks", tmp, "--report", str(report)]), 3)
                collect.assert_not_called()
                write.assert_not_called()


class NetlistSelectionTests(unittest.TestCase):
    """``--dut-netlist`` swaps the netlist under the same decks."""

    PEX = "layout/reports-r3/pierce_osc_v3.pex.spice"
    GDS = "layout/gds/pierce_osc_v3.gds"

    def compose(self, root: Path, *flags: str) -> Path:
        with redirect_stdout(io.StringIO()):
            self.assertEqual(dut.main(["compose", "--out", str(root), "--dut", "pierce_osc_v3", "--fixtures", "N",
                                       "--conditions", "nominal", *flags]), 0)
        (build,) = root.iterdir()
        return build

    def test_selected_netlist_replaces_the_schematic_and_is_identified(self):
        with tempfile.TemporaryDirectory() as tmp:
            sch = self.compose(Path(tmp) / "sch")
            pex = self.compose(Path(tmp) / "pex", "--dut-netlist", self.PEX, "--gds", self.GDS,
                               "--tran-timeout-s", "6800", "--max-units-per-job", "13", "--job-timeout-s", "7200")
            unit = "ac_N_tt_25c_3.30v.spice"
            candidate = (dut.REPO_ROOT / self.PEX).read_text()
            self.assertIn("\n" + candidate, (pex / unit).read_text())
            self.assertNotIn("\n" + candidate, (sch / unit).read_text())
            manifest = json.loads((pex / "units.json").read_text())
            self.assertEqual(manifest["dut_netlist"], self.PEX)
            self.assertEqual(manifest["gds_sha256"], hashlib.sha256((dut.REPO_ROOT / self.GDS).read_bytes()).hexdigest())
            self.assertEqual([u["timeout_s"] for u in manifest["units"]], [1800, 6800])
            self.assertEqual(json.loads((pex / "request.json").read_text())["batch"],
                             {"max_units_per_job": 13, "job_timeout_s": 7200})
            self.assertNotIn("dut_netlist", json.loads((sch / "units.json").read_text()))

    def test_selecting_the_schematic_file_composes_the_default_decks(self):
        with tempfile.TemporaryDirectory() as tmp:
            default = self.compose(Path(tmp) / "default")
            named = self.compose(Path(tmp) / "named", "--dut-netlist", "design/netlist/pierce_osc_v3.spice")
            for path in default.glob("*.spice"):
                self.assertEqual(path.read_bytes(), (named / path.name).read_bytes())


class ReplayCommandTests(unittest.TestCase):
    """A record's rerun command executes its archived request as recorded."""

    COMMAND = re.compile(r'`(klt sim "\$bundle/request\.json"[^`]*)`')

    @staticmethod
    def runs(backend: str, request: dict) -> tuple[str, str | None, list[str]]:
        """The backend, batch image profile and decks of ``request`` on
        ``backend``: ``klt sim`` reads the ``batch`` block only on the batch
        backend."""
        profile = request.get("batch", {}).get("image_profile") if backend == "batch" else None
        return backend, profile, [deck["id"] for deck in request["decks"]]

    def replayed(self, command: str, request: dict) -> tuple[str, str | None, list[str]]:
        """What ``command`` runs from ``request``. ``klt sim`` resolves
        ``--backend`` ahead of the request's field. A flag other than the
        four parsed here could narrow or replace what the request declares,
        so it fails the test."""
        parser = argparse.ArgumentParser(allow_abbrev=False)
        parser.add_argument("request")
        for flag in ("--backend", "--wait-for-capacity", "-o", "--report-out"):
            parser.add_argument(flag)
        argv = shlex.split(command)
        self.assertEqual(argv[:2], ["klt", "sim"])
        args, unknown = parser.parse_known_args(argv[2:])
        self.assertEqual(unknown, [])
        self.assertEqual(args.request, "$bundle/request.json")
        return self.runs(args.backend or request["backend"], request)

    def analyze(self, root: Path, backend: str, profile: str = "", *, report: dict | None = None,
                flags: tuple[str, ...] = (), edit=None) -> int:
        """Compose a ``backend`` request and analyze a report of it without
        simulating; the exit code of ``analyze``. The report holds no unit
        and names ``backend`` unless ``report`` gives its backend fields.
        ``flags`` are passed to ``analyze``. ``edit`` may change the composed
        directory first."""
        compose = ["compose", "--out", str(root / "build"), "--fixtures", "N", "--conditions", "nominal",
                   "--backend", backend, *(["--image-profile", profile] if profile else [])]
        path = root / "report.json"
        path.write_text(json.dumps({"units": [], "environment": {"engine_version": "47"},
                                    **({"backend": backend} if report is None else report)}))
        with redirect_stdout(io.StringIO()), patch.object(dut, "EXPERIMENT_DIR", root / "experiment"), \
                patch.object(dut.toolchain, "check", return_value=[]):
            self.assertEqual(dut.main(compose), 0)
            (build,) = (root / "build").iterdir()
            if edit is not None:
                edit(build)
            return dut.main(["analyze", str(root / "out"), "--decks", str(build), "--report", str(path), *flags])

    def test_analyze_merges_the_reports_of_one_grid(self):
        def shard(unit: str, job: str, engine: str = "47", deck: str | None = "d") -> dict:
            return {"backend": "batch", "units": [{"id": unit, "deck_sha256": deck}],
                    "environment": {"engine_version": engine, "klt_version": job, "remote": {
                        "job_id": job, "worker_environment": {"pdk": {"version": "rev"}}}}}

        first, second = shard("ac_N", "a"), shard("tran_N", "b")
        merged = dut.merge_reports([first, second])
        self.assertEqual([u["id"] for u in merged["units"]], ["ac_N", "tran_N"])
        self.assertEqual(merged["environment"]["klt_version"], "a, b")
        self.assertEqual(dut.reported_toolchain(merged, "batch"), ("rev", "47"))
        second["environment"]["remote"]["worker_environment"]["pdk"]["version"] = "other"
        self.assertEqual(dut.reported_toolchain(dut.merge_reports([first, second]), "batch")[0], "unknown")
        # A unit that never ran gives way, and its empty worker is not counted.
        never = shard("ac_N", "c", deck=None)
        never["environment"]["remote"] = {}
        for order in ([never, first], [first, never]):
            merged = dut.merge_reports(order)
            self.assertEqual([u["deck_sha256"] for u in merged["units"]], ["d"])
            self.assertEqual(dut.reported_toolchain(merged, "batch"), ("rev", "47"))
        with self.assertRaisesRegex(ValueError, "more than one report: ac_N"):
            dut.merge_reports([first, shard("ac_N", "c")])
        with self.assertRaisesRegex(ValueError, "differ in engine_version"):
            dut.merge_reports([first, shard("tran_N", "b", "46")])

    def test_analyze_archives_each_report_of_a_merged_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            other = root / "other.json"
            other.write_text(json.dumps({"units": [], "backend": "batch", "environment": {"engine_version": "47"}}))
            self.assertEqual(self.analyze(root, "batch", flags=("--report", str(other))), 0)
            (bundle,) = (root / "experiment" / "corners").iterdir()
            self.assertEqual((bundle / "klt-report-2.json").read_bytes(), other.read_bytes())
            self.assertTrue((bundle / "klt-report-1.json").is_file())
            self.assertFalse((bundle / "klt-report.json").exists())

    def record(self, root: Path, backend: str, profile: str = "", **given) -> tuple[str, Path]:
        """Record a report of a composed request without simulating. Every
        point of the record is an error; its provenance and its rerun text
        are those of a real run."""
        self.assertEqual(self.analyze(root, backend, profile, **given), 0)
        (path,) = (root / "experiment" / "records").iterdir()
        return path.read_text(), root / "experiment" / "corners" / path.stem

    def test_new_record_replays_its_request_on_the_recorded_backend(self):
        decks = ["ac_N_tt_25c_3.30v", "tran_N_tt_25c_3.30v"]
        for backend, profile in (("batch", "simlong"), ("local-parallel", "")):
            with self.subTest(backend=backend), tempfile.TemporaryDirectory() as tmp:
                text, bundle = self.record(Path(tmp), backend, profile)
                request = json.loads((bundle / "request.json").read_text())
                self.assertEqual(self.runs(request["backend"], request), (backend, profile or None, decks))
                self.assertIn(f"Backend: {backend}\n", text)
                self.assertIn(f"`bundle=dut-feasibility/corners/{bundle.name}`", text)
                (command,) = self.COMMAND.findall(text)
                self.assertEqual(self.replayed(command, request), (backend, profile or None, decks))
                replay, *others = [b for b in re.split(r"\n(?=- )", text) if "--backend" in b]
                self.assertIn(command, replay)
                if backend == "batch":
                    # The fleet refuses a burst; the submit waits instead of failing.
                    self.assertIn(" --wait-for-capacity 600 ", command)
                    self.assertNotIn("local", replay)
                    (departure,) = others
                    self.assertTrue(departure.startswith("- Departure from the recorded backend:"), departure)
                    self.assertIn("`--backend local-parallel`", departure)
                else:
                    self.assertEqual(command, 'klt sim "$bundle/request.json" --backend local-parallel '
                                              '-o "$out" --report-out "$out.json"')
                    self.assertEqual(others, [])

    def test_backend_comes_from_the_report_then_the_argument_then_the_request(self):
        """A report that names no backend never sends a local request to the
        fleet by default, and a backend the report does name is kept against
        the request and the argument."""
        local = 'klt sim "$bundle/request.json" --backend local-parallel -o "$out" --report-out "$out.json"'
        fleet = 'klt sim "$bundle/request.json" --backend batch --wait-for-capacity 600 -o "$out" --report-out "$out.json"'
        decks = ["ac_N_tt_25c_3.30v", "tran_N_tt_25c_3.30v"]
        for report, flags, ran, source, command in (
            ({}, (), "local-parallel", "request", local),
            ({"backend": None}, (), "local-parallel", "request", local),
            ({}, ("--backend", "batch"), "batch", "argument", fleet),
            ({"backend": "batch"}, (), "batch", "report", fleet),
            ({"backend": "batch"}, ("--backend", "local-parallel"), "batch", "report", fleet),
        ):
            with self.subTest(report=report, flags=flags), tempfile.TemporaryDirectory() as tmp:
                text, bundle = self.record(Path(tmp), "local-parallel", report=report, flags=flags)
                request = json.loads((bundle / "request.json").read_text())
                self.assertEqual(self.runs(request["backend"], request), ("local-parallel", None, decks))
                self.assertIn(f"Backend: {ran}\n", text)
                self.assertEqual(self.COMMAND.findall(text), [command])
                self.assertEqual(self.replayed(command, request), (ran, None, decks))
                self.assertEqual(json.loads((bundle / "record.json").read_text())["backend_source"], source)
                stated = [line for line in text.splitlines() if "names no backend" in line]
                if source == "report":
                    self.assertEqual(stated, [])
                else:
                    self.assertEqual(stated, [f"- The execution report names no backend. `{ran}` is "
                                              f"{dut.BACKEND_NAMED_BY[source]}."])
                if ran == "local-parallel":
                    self.assertNotIn("batch", "".join(b for b in re.split(r"\n(?=- )", text) if "--backend" in b))
                    self.assertNotIn("--wait-for-capacity", text)

    def test_run_without_an_identified_backend_needs_the_argument(self):
        """With neither a report backend nor a request that names one, the
        run is recorded only on the backend ``analyze --backend`` states."""
        def unnamed(build: Path) -> None:
            request = json.loads((build / "request.json").read_text())
            del request["backend"]
            (build / "request.json").write_text(json.dumps(request))

        for label, edit in (("request without the field", unnamed),
                            ("unreadable request", lambda build: (build / "request.json").write_text("{")),
                            ("no request", lambda build: (build / "request.json").unlink())):
            with self.subTest(request=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(self.analyze(root, "local-parallel", report={}, edit=edit), 2)
                self.assertIn("record refused", err.getvalue())
                self.assertIn("pass --backend", err.getvalue())
                self.assertFalse((root / "experiment").exists())
                shutil.rmtree(root / "build")
                text, _ = self.record(root, "local-parallel", report={}, edit=edit, flags=("--backend", "local-parallel"))
                self.assertIn("Backend: local-parallel\n", text)
                self.assertIn(f"`local-parallel` is {dut.BACKEND_NAMED_BY['argument']}.", text)

    def test_unsupported_backend_never_reaches_a_record(self):
        """The backend is printed in a shell command, so text that is not a
        KLT backend name is refused before a record id is reserved, whatever
        names it."""
        def requested(value):
            def edit(build: Path) -> None:
                request = json.loads((build / "request.json").read_text())
                (build / "request.json").write_text(json.dumps({**request, "backend": value}))
            return edit

        injected = "local-parallel --max-workers 64"
        for value in (injected, "batch\n- Then run `klt sim other.json`.", "batch`", " batch", "Batch", "", "spot", ["batch"], 1):
            for named_by, given in (("report", {"report": {"backend": value}}),
                                    ("request", {"report": {}, "edit": requested(value)})):
                with self.subTest(value=value, named_by=named_by), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    with redirect_stderr(io.StringIO()) as err:
                        self.assertEqual(self.analyze(root, "local-parallel", **given), 2)
                    self.assertIn(f"names an unsupported backend {value!r}", err.getvalue())
                    self.assertFalse((root / "experiment").exists())
        for command in ("analyze", "compose"):
            with self.subTest(argument=command), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                argv = {"compose": ["compose", "--out", str(root / "build"), "--backend", injected],
                        "analyze": ["--backend", injected]}
                with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as refused:
                    if command == "compose":
                        dut.main(argv["compose"])
                    else:
                        self.analyze(root, "local-parallel", flags=tuple(argv["analyze"]))
                self.assertEqual(refused.exception.code, 2)
                self.assertIn("invalid choice", err.getvalue())
                self.assertFalse((root / "experiment").exists())
                self.assertEqual(command == "analyze", (root / "build").exists())
        with self.assertRaisesRegex(ValueError, "unsupported backend"):
            dut.replay_lines("20261222-000000-0000000", injected)
        with patch.object(dut, "reserve_record_id") as reserve:
            for backend, source, reason in ((injected, "report", "unsupported backend"),
                                            ("batch", "operator", "unknown backend source")):
                with self.assertRaisesRegex(ValueError, reason):
                    dut.write_record([], [], {}, "pierce_osc_v1", backend, "unknown", "47", {}, decks={},
                                     backend_source=source)
        reserve.assert_not_called()
        for backend in dut.KLT_BACKENDS:
            (command,) = self.COMMAND.findall("\n".join(dut.replay_lines("20261222-000000-0000000", backend)))
            self.assertEqual(shlex.split(command)[3:5], ["--backend", backend])

    def test_finished_records_replay_on_their_backend_or_are_corrected(self):
        """Finished records are never edited, so one whose command leaves the
        backend it states must be listed by the correction in the experiment
        README, whose own command must run each listed request as recorded."""
        readme = (dut.EXPERIMENT_DIR / "README.md").read_text()
        _, _, correction = readme.partition("### 2026-12-22: replay backend of eight v3 records\n")
        correction = re.split(r"\n#{2,3} ", correction)[0]
        listed = set(re.findall(r"\[`(\d{8}-\d{6}-\w+)`\]", correction))
        (corrected,) = re.findall(r"^klt sim .*$", correction, re.M)
        contradicted, checked = set(), 0
        for path in sorted((dut.EXPERIMENT_DIR / "records").glob("*.md")):
            text = path.read_text()
            commands = self.COMMAND.findall(text)
            if not commands:
                continue  # The first records have no archived request to replay.
            (command,) = commands
            (ran,) = re.findall(r"^Backend: (\S+)$", text, re.M)
            request = json.loads((dut.EXPERIMENT_DIR / "corners" / path.stem / "request.json").read_text())
            checked += 1
            if self.replayed(command, request) != self.runs(ran, request):
                contradicted.add(path.stem)
                self.assertEqual(self.runs(ran, request)[:2], ("batch", "simlong"))
                self.assertEqual(self.replayed(corrected, request), self.runs(ran, request))
        self.assertGreaterEqual(checked, 17)
        self.assertEqual(len(listed), 8)
        self.assertEqual(contradicted, listed)


class DeckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = dut.load_dut()

    def test_dut_is_the_six_pin_subckt_on_native_devices(self):
        self.assertTrue(self.lines[0].startswith("* gf180-oscillator candidate"))
        start = next(i for i, l in enumerate(self.lines) if l.startswith(".subckt"))
        self.assertEqual(self.lines[start].split()[1:], ["pierce_osc_v1", "VDD", "VSS", "XIN", "XOUT", "EN", "CLKOUT"])
        self.assertTrue(self.lines[-1].startswith(".ends pierce_osc_v1"))
        models = {l.split()[5] for l in self.lines if l[:1] == "M"}
        self.assertTrue(models <= {"nfet_03v3", "pfet_03v3"}, models)
        for l in self.lines:
            if l.startswith("X"):
                self.assertRegex(l, r"ppolyf_u_1k|cap_mim_2f0_m4m5_noshield")
        for forbidden in (".lib", ".include", ".temp", ".control", ".model"):
            self.assertFalse(any(l.startswith(forbidden) for l in self.lines), forbidden)
        for l in self.lines:
            if l[:1] == "M":
                w = float(re.search(r"w=([\d.]+)u", l).group(1))
                self.assertLessEqual(w, 100.0, "wider than the model bins; use m=")

    def test_ac_deck_removes_only_the_motional_branch(self):
        deck = dut.ac_deck(dut.NOMINAL, dut.FIXTURES["N"], "pierce_osc_v1", self.lines)
        self.assertIn(f'.lib "{dut.PDK_LIB}/sm141064.ngspice" typical', deck)
        for section in dut.PASSIVE_SECTIONS:
            self.assertIn(f"sm141064.ngspice\" {section}", deck)
        self.assertIn("C0 xin xout 1.2e-12", deck)
        self.assertIn("Cext1 xin 0 9e-12", deck)
        self.assertIn("Cload clk 0 5e-14", deck)
        self.assertIn(dut.TEST_CURRENT, deck)
        self.assertNotIn("Lm ", deck)
        self.assertNotIn("Iseed", deck)
        self.assertIn(".temp 25.0", deck)
        ss = dut.ac_deck(dut.Condition("ss", -40.0, 2.97), dut.FIXTURES["H"], "pierce_osc_v1", self.lines)
        self.assertIn("sm141064.ngspice\" ss", ss)
        self.assertIn("Cpad1 xin 0 3e-12", ss)
        self.assertIn(".temp -40.0", ss)

    def test_tran_deck_seeds_and_enables_per_the_spec(self):
        f = dut.FIXTURES["N"]
        deck = dut.tran_deck(dut.NOMINAL, f, "pierce_osc_v1", self.lines)
        self.assertIn(f"Iseed n1 xin PWL(0 5e-10 1e-09 0)", deck)
        self.assertIn(
            f"PWL(0 0 {dut.T_RAMP!r} {{vdd_val}} {dut.T_EN_FALL!r} {{vdd_val}} "
            f"{dut.T_EN_FALL + dut.T_RAMP!r} 0 {dut.T_END!r} 0)", deck
        )
        self.assertIn(f"ic=0", deck)
        self.assertIn(f"Rm n2 xout 20.0", deck)
        self.assertNotIn(" uic", deck)
        self.assertIn("method=trap", deck)
        g = dut.tran_geometry(f)
        self.assertAlmostEqual(g["tmax"], f.t_cycle / 40)
        self.assertAlmostEqual(g["tstep"], f.t_cycle / 40)
        self.assertAlmostEqual(g["n_en"] * g["tstep"], dut.T_EN_FALL)
        self.assertEqual(g["n_blocks"], 57600)
        measures = [line for line in deck.splitlines() if line.startswith("meas tran")]
        self.assertEqual(len(measures), 4)
        for line in measures:
            lo, hi = line.split()[-2:]
            self.assertAlmostEqual(float(lo.removeprefix("from=")), 0.002410005, places=14)
            self.assertAlmostEqual(float(hi.removeprefix("to=")), 0.002510005, places=14)
        self.assertIn("setscale ts", deck)
        self.assertIn("set wr_singlescale\nwrdata env.txt vd im v(clk)\n", deck)
        self.assertNotIn("sum(", deck)

    def test_extended_revision_run_binds_candidate_timing_and_standby(self):
        name = "pierce_osc_v2"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            units = dut.compose(root, [dut.NOMINAL], {"H": dut.FIXTURES["H"]}, name, 0.0101, 160)
            for unit in units:
                deck = (root / unit["deck"]).read_bytes()
                self.assertIn(f"X1 vdd 0 xin xout en clk {name}\n".encode(), deck)
                sim = {"status": "pass", "deck_sha256": hashlib.sha256(deck).hexdigest()}
                log = "actual_vdd = 3.3\nDoing analysis at TEMP = 25 and TNOM = 27"
                candidate = (dut.DESIGN_DIR / f"{name}.spice").read_bytes()
                self.assertEqual(dut.verify_run(sim, deck, log, dut.NOMINAL, name, candidate, unit)["vdd_v"], 3.3)
                with self.assertRaisesRegex(ValueError, "identified candidate"):
                    dut.verify_run(sim, deck, log, dut.NOMINAL, name, b"wrong candidate", unit)
            for changed in ({"enabled_s": dut.T_EN_FALL}, {"step_divisor": 40}):
                with self.assertRaisesRegex(ValueError, "transient timing"):
                    dut.verify_run(sim, deck, log, dut.NOMINAL, name, candidate, {**unit, **changed})
            measure = next(line for line in deck.decode().splitlines() if line.startswith("meas tran i_off AVG"))
            self.assertAlmostEqual(float(measure.split()[-2][5:]), 0.010110005)
            self.assertAlmostEqual(float(measure.split()[-1][3:]), 0.010210005)
            wave = root / "env.txt"
            wave.write_text("0.0024 1 0 0\n0.0101 1 0 0\n0.01010001 1 0 0\n")
            self.assertEqual(dut.read_enabled_waveform(wave, unit["enabled_s"])[0], [0.0024, 0.0101])

    def test_dense_export_keeps_the_integration_step_and_fine_window_duration(self):
        f = dut.FIXTURES["N"]
        g = dut.tran_geometry(f, 0.0012, 320, 160)
        self.assertAlmostEqual(g["tmax"], f.t_cycle / 320)
        self.assertAlmostEqual(g["tstep"], f.t_cycle / 160)
        self.assertAlmostEqual(g["ss"] * g["tstep"], dut.SS_CYCLES * f.t_cycle)
        with self.assertRaises(ValueError):
            dut.tran_geometry(f, 0.0012, 160, 20)
        with self.assertRaisesRegex(ValueError, "ngspice interp"):
            dut.tran_geometry(f, 0.0012, 160, 320)

    def test_fine_window_export_is_one_block_shared_by_every_tran_deck(self):
        self.assertEqual(dut.fine_window_lines(11499200, 11520000), [
            "let vds = vd[11499200,11520000]",
            "let ims = im[11499200,11520000]",
            "let clks = v(clk)[11499200,11520000]",
            "let ivs = (-i(vdd))[11499200,11520000]",
            "let ts = time[11499200,11520000]",
            "setscale ts",
            "wrdata ss.txt vds ims clks ivs",
        ])
        for fixture in dut.FIXTURES.values():
            g = dut.tran_geometry(fixture)
            block = dut.fine_window_lines(g["n_en"] - g["ss"], g["n_en"])
            deck = dut.tran_deck(dut.NOMINAL, fixture, "pierce_osc_v1", self.lines)
            self.assertEqual(deck.count("wrdata ss.txt"), 1)
            self.assertEqual(deck.count("setscale ts"), 1)
            self.assertIn("\n".join([*block, "setscale time", "set wr_singlescale",
                                     "wrdata env.txt vd im v(clk)"]) + "\n", deck)

    def test_compose_and_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            units = dut.compose(Path(tmp), [dut.NOMINAL], {"N": dut.FIXTURES["N"]}, "pierce_osc_v1")
            self.assertEqual([u["id"] for u in units], ["ac_N_tt_25c_3.30v", "tran_N_tt_25c_3.30v"])
            for u in units:
                self.assertTrue((Path(tmp) / u["deck"]).is_file())
            request = dut.klt_request(units, max_workers=6)
            self.assertEqual(request["backend"], "batch")
            self.assertEqual(request["models"], {"pdk": "gf180mcuD"})
            self.assertEqual(request["options"]["max_workers"], 6)
            self.assertEqual([d["id"] for d in request["decks"]], [u["id"] for u in units])
            self.assertEqual(request["decks"][0]["outputs"], [dut.OUT_NAME])
            self.assertEqual(request["decks"][1]["outputs"], ["ss.txt", "env.txt"])
            self.assertNotIn("batch", request)
            long_job = dut.klt_request(units, image_profile="simlong")
            self.assertEqual(long_job["batch"], {"image_profile": "simlong"})
            self.assertEqual({k: v for k, v in long_job.items() if k != "batch"},
                             dut.klt_request(units))

    def test_compose_command_passes_the_image_profile_to_the_request(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            argv = ["compose", "--out", tmp, "--fixtures", "N", "--conditions", "nominal"]
            self.assertEqual(dut.main([*argv, "--image-profile", "simlong"]), 0)
            (build,) = Path(tmp).iterdir()
            request = json.loads((build / "request.json").read_text())
            self.assertEqual(request["batch"], {"image_profile": "simlong"})
            self.assertEqual(len(request["decks"]), 2)


class ParseTests(unittest.TestCase):
    def test_parse_columns_and_measures(self):
        cols = dut.parse_columns("0 1 0 2\n1 3 1 4\n", ("a", "b"))
        self.assertEqual(cols["t"], [0.0, 1.0])
        self.assertEqual(cols["a"], [1.0, 3.0])
        self.assertEqual(cols["b"], [2.0, 4.0])
        with self.assertRaises(ValueError):
            dut.parse_columns("0 1 0 2\n", ("a", "b", "c"))
        meas = dut.parse_measures("i_off = -2.0e-07 from=1 to=2\nclk_off_max = 3.0e-03 at=1\n")
        self.assertEqual(meas, {"i_off": -2e-07, "clk_off_max": 3e-03})

    def test_waveform_envelope_and_fine_record_share_actual_crossings(self):
        period = dut.FIXTURES["N"].t_cycle
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env.txt"
            t = [(k + 0.25) * period / 400 for k in range(1601)]
            voltage = [math.sin(dut.TAU * time / period) for time in t]
            current = [math.sqrt(2) * 2e-3 * math.sin(dut.TAU * time / period) for time in t]
            path.write_text("".join(f"{x} {v} {i}\n" for x, v, i in zip(t, voltage, current)))
            envelope = [c for _, c in dut.cycle_envelope(*dut.read_enabled_waveform(path)[:3])]
        fine = dut.per_cycle(t, voltage, current, [650e-6] * len(t))
        self.assertGreater(len(envelope), 1)
        for e, c in zip(envelope, fine, strict=True):
            self.assertAlmostEqual(e["t_end"], c["t_end"])
            self.assertAlmostEqual(e["vpp"], 2.0, places=4)
            self.assertAlmostEqual(math.sqrt(e["irms_sq"]), c["irms"])
            self.assertAlmostEqual(c["idd"], 650e-6)
        self.assertAlmostEqual(envelope[1]["t_end"] - envelope[0]["t_end"], period)

    def test_cycle_envelope_reads_each_cycle_from_one_crossing_scan(self):
        period = dut.FIXTURES["N"].t_cycle
        t = [(k + 0.25) * period / 400 for k in range(1601)]
        voltage = [math.sin(dut.TAU * time / period) for time in t]
        current = [math.sqrt(2) * 2e-3 * math.sin(dut.TAU * time / period) for time in t]
        with patch.object(dut.measure, "crossings", wraps=dut.measure.crossings) as scan:
            envelope = list(dut.cycle_envelope(t, voltage, current))
        self.assertEqual(scan.call_count, 1)
        centres = dut.measure.cycle_rms(t, current)
        self.assertEqual(len(envelope), len(centres))
        self.assertEqual([c["k"] for _, c in envelope], list(range(len(centres))))
        for (ta, cycle), (tc, irms) in zip(envelope, centres, strict=True):
            self.assertEqual((0.5 * (ta + cycle["t_end"]), cycle["irms"]), (tc, irms))

    def test_h_no_oscillation_short_record_has_ten_ms_deadline(self):
        text = "0 0 0 0 0 0 0 1e-6\n1e-9 0 1e-9 0 1e-9 0 1e-9 1e-6\n"
        out = dut.analyze_tran("i_off = -2e-6\nclk_off_max = 0\n", text,
                               dut.FIXTURES["H"], 3.3, True, envelope=[])
        self.assertEqual(out["status"], "no_oscillation")
        self.assertEqual(out["t90"]["deadline_s"], 0.010)
        self.assertEqual(out["t90"]["verdict"], "incomplete")

    def test_frequency_uses_last_256_periods_and_needs_257_edges(self):
        fixture = dut.FIXTURES["N"]
        # Clock is twice as slow initially, then at exactly 24 MHz. Keep
        # motional cycles uniform so the full steady-record path runs.
        t = [k * fixture.t_cycle / 8 for k in range(520 * 8 + 1)]
        im = [math.sin(dut.TAU * (k % 8) / 8 - 0.2) for k in range(len(t))]
        for final_cycles in (256, 255):
            with self.subTest(final_cycles=final_cycles):
                start = (520 - final_cycles) * 8 - 2
                clk = [float((k % 16) < 8) * 3.3 if final_cycles == 256 and k < start
                       else float(k >= start and (k - start) % 8 < 4) * 3.3 for k in range(len(t))]
                text = "".join(f"{x} {v} {x} {v} {x} {c} {x} 0.0004\n" for x, v, c in zip(t, im, clk))
                out = dut.analyze_tran("i_off = 0", text, fixture, 3.3, True, envelope=[])
                self.assertEqual(out["freq"]["verdict"], "incomplete")
                if final_cycles == 256:
                    self.assertAlmostEqual(out["freq"]["f_out_hz"] / dut.F_MARK, 1.0)
                    lo, hi = out["freq"]["sample_pull_interval_ppm"]
                    self.assertLess(lo, 0)
                    self.assertGreater(hi, 0)
                else:
                    self.assertIsNone(out["freq"]["f_out_hz"])

    def test_submillivolt_window_reports_observations_without_settled_verdicts(self):
        fixture = dut.FIXTURES["H"]
        t = [k * fixture.t_cycle / 32 for k in range(520 * 32 + 1)]
        def row(k, x):
            sine = math.sin(dut.TAU * (k % 32) / 32 - 0.1)
            idd = 400e-6 if k >= 260 * 32 else 100e-6
            return f"{x} {5e-6 * sine} {x} {1e-8 * sine} {x} 0 {x} {idd}\n"
        out = dut.analyze_tran("i_off = 0", "".join(row(k, x) for k, x in enumerate(t)),
                               fixture, 3.3, True, envelope=[])
        point = dut.point_summary({}, out, fixture, dut.NOMINAL)
        self.assertEqual(point["tran_status"], "no_oscillation")
        self.assertEqual(point["motional_window_cycles"], 256)
        self.assertAlmostEqual(point["i_act_uA"], 400)
        self.assertAlmostEqual(point["vpp_v"] * 1e6, 10, places=2)
        self.assertAlmostEqual(point["irms_a"] * 1e9, 7.05, delta=.02)
        self.assertTrue(all(point["verdicts"][r] == "incomplete" for r in dut.ROWS if r != "margin"))

    def test_export_phase_current_uses_identical_cycle_endpoints(self):
        n = 258 * 80
        times = [k / 80 for k in range(n)]
        current = [0.001 + (-1)**k * 0.0003 for k in range(n)]
        cycles = [dict(t_end=k, period=1.0) for k in range(1, 258)]
        fine = dut.FineWindow(cycles, [], ([], []), times, current)
        result = dut.current_export_phases(fine, 80)
        self.assertEqual(result["end_s"] - result["start_s"], 256)
        self.assertAlmostEqual(result["dense_mean_a"], 0.001)
        for value, expected in zip(result["t_over_40_mean_a_by_phase"], (0.0013, 0.0007), strict=True):
            self.assertAlmostEqual(value, expected)

    def test_observed_start_and_suffix_are_limited_to_the_record(self):
        envelope = [{"t_end": k * 1e-6, "vpp": min(1, k / 1000),
                     "irms_sq": min(1, k / 2000)**2} for k in range(1, 3001)]
        observation = dut.observed_envelope(envelope, {"vpp_v": 1, "irms_a": 1})
        self.assertAlmostEqual(observation["t90_s"], 900e-6)
        self.assertAlmostEqual(observation["in_band_observed_suffix_s"], 1980e-6)
        windows = observation["checkpoints"]
        self.assertAlmostEqual(windows[-1]["mean_irms_a"], 1)
        self.assertLess(windows[0]["mean_irms_a"], 0.5)
        self.assertEqual(windows[-1]["cycles"], 256)

    def test_deadline_suffix_constrains_but_does_not_certify_settling(self):
        envelope = [{"t_end": t, "vpp": swing, "irms_sq": rms**2}
                    for t, swing, rms in [(0.00998, 0.5, 0.5), (0.00999, 1, 2), (0.01001, 1.03, 2)]]
        self.assertIsNone(dut.compatible_settling_reference(envelope[:2]))
        ref = dut.compatible_settling_reference(envelope)
        self.assertEqual(ref["cycles"], 2)
        self.assertEqual(ref["first_end_s"], 0.00999)
        self.assertEqual(ref["vpp_v"], [1.03 / 1.01, 1 / 0.99])
        self.assertEqual(ref["irms_a"], [2 / 1.01, 2 / 0.99])

    def test_first_clock_requires_33_consecutive_one_to_one_good_cycles(self):
        # One unit of time per motional cycle. Output rises 1/4 cycle later.
        t = [k / 64 for k in range(64 * 75)]
        im = [math.sin(dut.TAU * (x - 0.1)) for x in t]
        def clock(x, duty=.5, rate=1):
            return 3.3 * (0 <= (x * rate - .25) % 1 < duty)
        # 32 good cycles, then a bad duty cycle, then a full qualifying run.
        clk = [clock(x, duty=.625 if 32.25 <= x < 33.25 else .5) for x in t]
        out = dut.clock_start(t, clk, im, 3.3)
        self.assertEqual(out["status"], "observed")
        self.assertAlmostEqual(out["first_rise_s"], 33.25 - 1/128)
        self.assertAlmostEqual(out["hold_end_s"] - out["first_rise_s"], 33)
        for bad in ([clock(x, duty=.625) for x in t], [clock(x, rate=2) for x in t],
                    [.66 + .6 * clock(x) for x in t], [0.] * len(t)):
            self.assertEqual(dut.clock_start(t, bad, im, 3.3)["status"], "not_observed")
        self.assertEqual(dut.clock_start(t, [], im, 3.3)["status"], "unmeasured")

    def test_startup_reads_rises_and_falls_from_one_clock_scan(self):
        t = [k / 64 for k in range(64 * 75)]
        im = [math.sin(dut.TAU * (x - 0.1)) for x in t]
        clk = [3.3 * (0 <= (x - .25) % 1 < .5) for x in t]
        points = dut.measure._crossing_points
        with patch.object(dut.measure, "_crossing_points", wraps=points) as scan:
            start = dut.clock_start(t, clk, im, 3.3)
            cycles = dut.clock_cycles(t, clk, 3.3)
        # The clock once for the startup gate and once for the cycle rows;
        # the motional current is the only other waveform read.
        scanned = [id(call.args[1]) for call in scan.call_args_list]
        self.assertEqual(scanned, [id(clk), id(im), id(clk)])
        self.assertEqual(start["status"], "observed")
        self.assertEqual(len(cycles), 74)
        self.assertTrue(all(cycle["duty"] is not None for cycle in cycles))

    def test_retained_clock_rows_alone_repeat_the_clock_start_result(self):
        """One unit of time per motional cycle. The clock starts 500 cycles
        late, cycle 600 has a bad duty, cycle 1500 lasts two motional cycles
        and breaks the run without a bad cycle, and the last run is long.
        The retained rows alone, before and after the table file, give the
        result of the full waveform."""
        samples = 32
        t = [k / samples for k in range(3001 * samples)]
        im = [math.sin(dut.TAU * (x - 0.1)) for x in t]

        def waveform(good_from=500, good_until=3000):
            clk = [0.0] * len(t)
            for k in range(good_until + 1):
                if k == 1501:
                    continue
                width = 20 if k == 600 else 31 if k == 1500 else 16
                level = 3.3 if good_from <= k < good_until else 2.0
                for j in range(k * samples + 4, k * samples + 4 + width):
                    clk[j] = level
            return clk

        cases = {"late start, bad duty, skipped motional cycle, long run":
                 (waveform(), 500 + 3.5 / 32, 1498),
                 "clock never qualifies": (waveform(good_until=532), None, 32),
                 "no qualifying cycle": (waveform(good_from=3000), None, 0),
                 "no clock": ([0.0] * len(t), None, 0)}
        for name, (clk, first_rise, longest) in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "enabled_clock_cycles_retained.txt.gz"
                full = dut.clock_start(t, clk, im, 3.3)
                rows = dut.clock_rows(t, clk, im, 3.3)
                keep = dut.retained_clock_rows(rows)
                from_rows = dut.clock_start_from_rows([rows[k] for k in keep])
                self.assertEqual({key: full[key] for key in dut.CLOCK_RESULT_KEYS}, from_rows)
                self.assertEqual((full["status"], full["first_rise_s"], full["longest_run_cycles"]),
                                 ("observed" if first_rise else "not_observed", first_rise, longest))
                dut.write_clock_table(path, rows, full, 3.3)
                table = dut.read_clock_table(path, 3.3)
                self.assertEqual(table, [rows[k] for k in keep])
                self.assertEqual(dut.clock_start_from_rows(table), from_rows)
        rows = dut.clock_rows(t, waveform(), im, 3.3)
        full = dut.clock_start_from_rows(rows)
        keep = dut.retained_clock_rows(rows)
        self.assertEqual((full["first_end_s"], full["hold_end_s"]), (501 + 3.5 / 32, 533 + 3.5 / 32))
        self.assertEqual(len(rows), 2999)
        for k in (0, 499, 500, 532, 599, 600, 601, 1500, 1501, 1975, 2998):
            self.assertIn(k, keep)
        for k in (602, 1000, 1502, 1974):
            self.assertNotIn(k, keep)
        torn = [dict(rows[k]) for k in keep]
        torn[[r["k"] for r in torn].index(1504)]["motional_cycle"] += 1
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "enabled_clock_cycles_retained.txt.gz"
            for damaged in ([rows[k] for k in keep if k != 500], torn):
                with self.assertRaises(ValueError):
                    dut.clock_start_from_rows(damaged)
            with self.assertRaises(ValueError):
                dut.write_clock_table(path, rows, {**full, "longest_run_cycles": 1}, 3.3)

    def test_clock_table_reads_full_and_retained_tables(self):
        """A full table numbers its rows by position; the VDD the reader
        supplies decides the levels; a row that is not a cycle is refused."""
        columns = "rise_s period_s duty low_v high_v motional_cycle rises_in_cycle falls_in_cycle"
        rows = ("0.25 1.0 0.5 0.0 3.3 0 1 1\n"
                "1.25 1.0 0.625 0.0 3.3 1 1 1\n"
                "2.25 1.0 None None None 2 None None\n"
                "3.25 1.0 0.5 0.0 3.3 3 1 1\n")
        indexed = "".join(f"{k} {row}\n" for k, row in enumerate(rows.splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            full = Path(tmp) / "enabled_clock_cycles.txt.gz"
            with gzip.open(full, "wt") as fh:
                fh.write(f"# {columns}\n{rows}")
            retained = Path(tmp) / "retained.txt"
            retained.write_text(f"# cycle {columns}\n{indexed}")
            for path in (full, retained):
                table = dut.read_clock_table(path, 3.3)
                self.assertEqual([r["k"] for r in table], [0, 1, 2, 3])
                self.assertEqual([r["good"] for r in table], [True, False, False, True])
                self.assertEqual((table[0]["t_rise"], table[0]["period"], table[0]["rises"]),
                                 (0.25, 1.0, 1))
                self.assertEqual((table[2]["duty"], table[2]["rises"], table[2]["falls"]),
                                 (None, None, None))
                self.assertEqual(dut.clock_start_from_rows(table[:1] + table[3:])["longest_run_cycles"],
                                 4)
            self.assertFalse(any(r["good"] for r in dut.read_clock_table(full, 4.0)))
            retained.write_text("0 0.25 1.0 0.5\n")
            with self.assertRaises(ValueError):
                dut.read_clock_table(retained, 3.3)

    def test_missing_standby_still_archives_readable_cycle_rows(self):
        unit = {"id": "tran_N_tt_25c_3.30v", "kind": "tran", "fixture": "N",
                "condition": dut.NOMINAL.id, "outputs": ["ss.txt", "env.txt"]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / unit["id"]
            folder.mkdir()
            rows, enabled = [], []
            for k in range(4 * 32):
                t = k * dut.FIXTURES["N"].t_cycle / 32
                x = math.sin(dut.TAU * (k % 32) / 32 - 0.21)
                clk = 3.3 if x > 0 else 0
                rows.append(f"{t} {x} {t} {x*1e-3} {t} {clk} {t} 5e-4\n")
                enabled.append(f"{t} {x} {x*1e-3} {clk}\n")
            (folder / "ss.txt").write_text("".join(rows))
            (folder / "env.txt").write_text("".join(enabled))
            with patch.object(dut, "per_cycle", wraps=dut.per_cycle) as extract:
                result, keep = dut.collect_unit(unit, root, dut.FIXTURES, "")
                extract.assert_called_once()
            self.assertEqual(result["status"], "error")
            clock = folder / dut.CLOCK_TABLE
            self.assertIn(clock, keep)
            self.assertFalse((folder / "enabled_clock_cycles.txt.gz").exists())
            self.assertEqual(dut.clock_start_from_rows(dut.read_clock_table(clock, 3.3)),
                             {key: result["clock_start"][key] for key in dut.CLOCK_RESULT_KEYS})
            table = folder / "steady_cycles.txt"
            self.assertIn(table, keep)
            cycles = table.read_text().splitlines()[1:]
            self.assertEqual([row[0] for row in cycles], list("ccckkk"))

    def test_missing_enabled_waveform_is_an_error_even_if_undeclared(self):
        for outputs in (["ss.txt", "env.txt"], ["ss.txt"]):
            unit = {"id": "tran_N_tt_25c_3.30v", "kind": "tran", "fixture": "N",
                    "condition": dut.NOMINAL.id, "outputs": outputs}
            with self.subTest(outputs=outputs), tempfile.TemporaryDirectory() as tmp:
                result, _ = dut.collect_unit(unit, Path(tmp), dut.FIXTURES, "i_off = 0")
                self.assertEqual((result["status"], result["message"]), ("error", "missing enabled waveform"))

    def test_missing_standby_measurement_is_an_error(self):
        out = dut.analyze_tran("", "", dut.FIXTURES["N"], 3.3, True, envelope=[])
        self.assertEqual(out["status"], "error")


class DutPdkBench(unittest.TestCase):
    """One AC deck of the committed candidate on an installed gf180mcuD."""

    @classmethod
    def setUpClass(cls):
        root = os.environ.get("PDK_ROOT", str(Path.home() / ".ciel"))
        if not (Path(root) / "gf180mcuD" / "SOURCES").is_file() or shutil.which("ngspice") is None:
            raise unittest.SkipTest("needs a gf180mcuD install (PDK_ROOT) and ngspice")
        cls.work = tempfile.TemporaryDirectory(prefix="dut-ac-")
        cls.addClassCleanup(cls.work.cleanup)
        deck = dut.ac_deck(dut.NOMINAL, dut.FIXTURES["N"], "pierce_osc_v1", dut.load_dut())
        path = Path(cls.work.name) / "ac.spice"
        path.write_text(deck)
        env = dict(os.environ, PDK_ROOT=root)
        proc = subprocess.run(["ngspice", "-b", "ac.spice"], cwd=cls.work.name, capture_output=True,
                              text=True, env=env, check=False, timeout=300)
        cls.log = proc.stdout + proc.stderr
        cls.out = (Path(cls.work.name) / dut.OUT_NAME).read_text()

    def test_ac_margin_at_nominal(self):
        self.assertEqual(proc_ok(self.log), True, self.log[-500:])
        out = dut.analyze_ac(self.out, dut.FIXTURES["N"])
        self.assertEqual(out["status"], "ok")
        self.assertAlmostEqual(out["f_root_hz"] / 24e6, 1.0, delta=50e-6)
        self.assertGreater(out["r_neg_ohm"], 0.0)
        self.assertLess(out["re_zosc_ohm"], 0.0)


def proc_ok(log: str) -> bool:
    return not re.search(r"^\s*(Error|ERROR|Fatal|fatal error)", log, re.MULTILINE)


if __name__ == "__main__":
    unittest.main()
