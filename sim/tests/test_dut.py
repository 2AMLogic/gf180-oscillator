"""Hermetic tests for the DUT benches (``harness/dut.py``): no simulator and
no PDK. They pin the fixtures and the grid to the spec draft, check the
motional-plane root against the closed form of ``bvd.PierceStage``, exercise
the steady-state reference interval and the startup timing logic on the
spec's analytic envelopes, and check the deck composition and the ``klt
sim`` request. ``DutPdkBench`` runs one AC deck against an installed PDK
and is skipped when none is found.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import unittest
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

    def test_no_root_is_an_error(self):
        freqs = [self.n.f_s + k * 5.0 for k in range(11)]
        zs = [complex(-10.0, -700.0)] * 11
        out = dut.analyze_ac(wrdata_text(freqs, zs), self.n)
        self.assertEqual(out["status"], "error")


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
        saved = dut.TMAX_PER_CYCLE
        dut.TMAX_PER_CYCLE = fine
        try:
            self.assertLess(dut.trap_rule_bias_ppm(24e6, n), 25)
        finally:
            dut.TMAX_PER_CYCLE = saved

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
        tau = 100e-6
        period = dut.FIXTURES["N"].t_cycle
        start, end = 10e-6, 10e-6 + 10 * tau
        unit = {"start_s": start, "end_s": end}
        envelope = [{"t_end": t, "irms_sq": (1e-6 * math.exp(-(t - start) / tau)) ** 2}
                    for t in (k * period for k in range(round(end / period) + 2))]
        meas = {"control_clk_min": 0.0, "control_clk_max": 0.01}
        self.assertEqual(dut.esr_control_result(unit, envelope, meas, 3.3)["verdict"], "pass")
        meas["control_clk_max"] = 3.3
        self.assertEqual(dut.esr_control_result(unit, envelope, meas, 3.3)["verdict"], "fail")
        self.assertEqual(dut.esr_control_result(unit, envelope[:100], meas, 3.3)["verdict"], "incomplete")
        meas["control_clk_max"] = 0.01
        for row in envelope:
            row["irms_sq"] = 1e-12
        self.assertEqual(dut.esr_control_result(unit, envelope, meas, 3.3)["verdict"], "fail")


class DutReportingTests(unittest.TestCase):
    def test_no_oscillation_missing_rows_are_incomplete(self):
        summary = dut.point_summary({"verdict": "fail", "status": "ok"},
                                    {"status": "no_oscillation"}, dut.FIXTURES["H"], dut.NOMINAL)
        self.assertEqual(summary["verdicts"]["margin"], "fail")
        self.assertTrue(all(summary["verdicts"][r] == "incomplete" for r in dut.ROWS if r != "margin"))
        summary = dut.point_summary({"status": "error"}, {"status": "error"}, dut.FIXTURES["N"], dut.NOMINAL)
        self.assertTrue(all(v == "error" for v in summary["verdicts"].values()))

    def test_remote_missing_stamp_never_uses_local_version(self):
        with patch.object(dut, "pdk_stamp", return_value="local") as stamp:
            self.assertEqual(dut.reported_toolchain({"environment": {"engine_version": "47"}}, "batch"),
                             ("unknown", "47"))
            stamp.assert_not_called()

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
        self.assertIn(f"meas tran i_off AVG i(vdd) from={dut.T_EN_FALL + 10e-6!r}", deck)
        self.assertIn("setscale ts", deck)
        self.assertIn("set wr_singlescale\nwrdata env.txt vd im", deck)
        self.assertNotIn("sum(", deck)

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


class ParseTests(unittest.TestCase):
    def test_parse_columns_envelope_and_measures(self):
        cols = dut.parse_columns("0 1 0 2\n1 3 1 4\n", ("a", "b"))
        self.assertEqual(cols["t"], [0.0, 1.0])
        self.assertEqual(cols["a"], [1.0, 3.0])
        self.assertEqual(cols["b"], [2.0, 4.0])
        with self.assertRaises(ValueError):
            dut.parse_columns("0 1 0 2\n", ("a", "b", "c"))
        log = "ENV 0 1.5 -1.5 1e-6\nENV 1 1.6 -1.6 1.1e-6\ni_off = -2.0e-07 from=1 to=2\nclk_off_max = 3.0e-03 at=1\n"
        env = dut.parse_envelope(log, dut.tran_geometry(dut.FIXTURES["N"])["tstep"])
        self.assertEqual([e["k"] for e in env], [0, 1])
        self.assertAlmostEqual(env[1]["t_end"], 2 * dut.FIXTURES["N"].t_cycle)
        self.assertAlmostEqual(env[0]["vpp"], 3.0)
        self.assertEqual(env[0]["irms_sq"], 1e-6)
        meas = dut.parse_measures(log)
        self.assertEqual(meas, {"i_off": -2e-07, "clk_off_max": 3e-03})

    def test_waveform_envelope_and_fine_record_share_actual_crossings(self):
        period = dut.FIXTURES["N"].t_cycle
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env.txt"
            t = [(k + 0.25) * period / 400 for k in range(1601)]
            voltage = [math.sin(dut.TAU * time / period) for time in t]
            current = [math.sqrt(2) * 2e-3 * math.sin(dut.TAU * time / period) for time in t]
            path.write_text("".join(f"{x} {v} {i}\n" for x, v, i in zip(t, voltage, current)))
            envelope = [c for _, c in dut.cycle_envelope(*dut.read_enabled_waveform(path))]
        fine = dut.per_cycle(t, voltage, current, [650e-6] * len(t))
        self.assertGreater(len(envelope), 1)
        for e, c in zip(envelope, fine, strict=True):
            self.assertAlmostEqual(e["t_end"], c["t_end"])
            self.assertAlmostEqual(e["vpp"], 2.0, places=4)
            self.assertAlmostEqual(math.sqrt(e["irms_sq"]), c["irms"])
            self.assertAlmostEqual(c["idd"], 650e-6)
        self.assertAlmostEqual(envelope[1]["t_end"] - envelope[0]["t_end"], period)

    def test_h_no_oscillation_short_record_has_ten_ms_deadline(self):
        text = "0 0 0 0 0 0 0 1e-6\n1e-9 0 1e-9 0 1e-9 0 1e-9 1e-6\n"
        out = dut.analyze_tran("i_off = -2e-6\nclk_off_max = 0\n", text,
                               dut.FIXTURES["H"], 3.3, True)
        self.assertEqual(out["status"], "no_oscillation")
        self.assertEqual(out["t90"]["deadline_s"], 0.010)
        self.assertEqual(out["t90"]["verdict"], "incomplete")

    def test_missing_standby_measurement_is_an_error(self):
        out = dut.analyze_tran("ENV 0 0 0 0\n", "", dut.FIXTURES["N"], 3.3, True)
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
