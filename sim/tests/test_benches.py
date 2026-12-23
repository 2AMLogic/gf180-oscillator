"""Simulator known-answer benches: the BVD fixture in ngspice, no PDK.

Everything here runs the behavioural decks of ``sim/harness/spice.py`` and
holds the extractors of ``measure.py`` against the references of
``bvd.py`` at 1%:

* 1-port AC sweeps of the crystal and of the active circuit at the XIN-XOUT
  test plane: ``-R_neg``, ``C_eff``, the unloaded series / parallel
  resonances and the loaded resonance with its ``R_eff``;
* the start-up envelope: the transient growth rate against the AC-measured
  ``R_neg`` closed form and against the exact natural frequency, for a
  growing and a decaying point, and the critical transconductance recovered
  from those two transients;
* the steady state of the saturating stage: clock frequency and duty cycle,
  ``I_m,rms``, ``P_xtal`` against the exact power balance of the same
  waveform, and the drive-level / clipping / duty checks;
* the negative controls through the same path: under-critical gain, excessive
  ESR (both must refuse to start, in AC and in transient) and the
  over-driven stage (flagged by drive level and clipping).

The benches are skipped when ngspice is absent; ``OSC_REQUIRE_NGSPICE=1``
turns that skip into a failure, which is how CI runs them.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from statistics import variance
from unittest.mock import patch

import _fixture as fx
from harness import bvd, dut, measure, noise, spice

TOL = 0.01
HIGH_ESR = 5.0
XTAL_HIGH_ESR = bvd.Bvd(HIGH_ESR * fx.R_M, fx.L_M, fx.C_M, fx.C_0, r_p=fx.XTAL_PORT.r_p)
T_STEP = fx.T_L / 100.0
T_MAX = fx.T_L / 200.0
STEADY_WINDOW = 30e-6


def setUpModule():
    if os.environ.get("OSC_REQUIRE_NGSPICE") == "1" and shutil.which(spice.NGSPICE) is None:
        raise RuntimeError("OSC_REQUIRE_NGSPICE=1 but ngspice is not on PATH")


def ac_measurements(xtal: bvd.Bvd, stage: bvd.PierceStage, workdir: str):
    """The measurement path in AC: crystal sweep and active-port sweep at the
    XIN-XOUT plane, combined into the loop; ``(f_L, R_eff, R_neg, C_eff)``."""
    sweep = (0.999 * fx.F_S, 0.999 * fx.XTAL.f_p, 4001)
    f_x, z_x = spice.sweep_impedance(
        spice.crystal_port_netlist(xtal), *sweep, workdir=workdir + "/xtal"
    )
    f_o, z_o = spice.sweep_impedance(
        spice.active_port_netlist(stage), *sweep, workdir=workdir + "/stage"
    )
    f_l = measure.zero_reactance(f_x, [a + b for a, b in zip(z_x, z_o)])[0][0]
    z_loop = measure.interpolate(f_o, z_o, f_l)
    return (
        f_l,
        measure.interpolate(f_x, z_x, f_l).real,
        measure.neg_resistance(z_loop),
        measure.c_eff(f_l, z_loop),
    )


class BenchCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix="bvd-bench-")
        cls.addClassCleanup(cls.work.cleanup)

    def transient(self, netlist, tstop, vectors, tmax=T_MAX):
        workdir = self.work.name + f"/run{len(os.listdir(self.work.name))}"
        return spice.run_transient(netlist, tstop, T_STEP, tmax, vectors, workdir=workdir)

    def startup(self, margin: float, xtal: bvd.Bvd, tstop: float):
        stage = fx.stage_at(margin)
        cols = self.transient(
            spice.oscillator_netlist(xtal, stage, seed=1e-3), tstop, ["i(l.x1.lm)"]
        )
        sigma = measure.growth_rate(cols.scale, cols.vectors["v0"], t_start=0.05 * tstop)
        return stage, sigma

    def steady_state(self, margin: float):
        stage = fx.stage_at(margin, v_lin=fx.V_LIN)
        netlist = spice.oscillator_netlist(
            fx.XTAL, stage, vdd=fx.V_DD, clock_eps=0.1 * fx.v_peak(margin), i_seed=fx.i_peak(margin)
        )
        cols = self.transient(
            netlist, 230e-6, ["v(xin)", "v(xout)", "i(l.x1.lm)", "i(vsen)", "v(clk)"]
        )
        t = cols.scale
        v_in, v_out, i_m, i_gm, clk = (cols.vectors[k] for k in ("v0", "v1", "v2", "v3", "v4"))
        t0, t1 = t[-1] - STEADY_WINDOW, t[-1]
        i_rms = measure.rms_over_cycles(t, i_m, t_start=t0, t_end=t1)
        p_delivered = -measure.mean_over_cycles(
            t, [a * b for a, b in zip(v_out, i_gm)], i_m, t_start=t0, t_end=t1
        )
        p_ro = measure.rms_over_cycles(t, v_out, t_start=t0, t_end=t1) ** 2 / fx.R_DC
        p_rf = (
            measure.rms_over_cycles(t, [a - b for a, b in zip(v_in, v_out)], t_start=t0, t_end=t1)
            ** 2
            / fx.R_DC
        )
        first = min(range(len(t)), key=lambda k: abs(t[k] - t0))
        return {
            "t": t[first:],
            "v_in": v_in[first:],
            "i_rms": i_rms,
            "p_xtal": measure.drive_power(i_rms, fx.R_M),
            "p_balance": p_delivered - p_ro - p_rf,
            "f_clk": measure.clock_frequency(t, clk, fx.V_DD, t_start=t0, t_end=t1),
            "duty": measure.clock_duty(t, clk, fx.V_DD, t_start=t0, t_end=t1),
        }


class AcSweepBenches(BenchCase):
    def test_active_port_matches_the_closed_form(self):
        for stage in (fx.stage_at(fx.NOMINAL), fx.stage_at(fx.NOMINAL, r_f=1e5, r_o=1e5)):
            f_l, _, r_neg, c_eff = ac_measurements(fx.XTAL, stage, self.work.name)
            self.assertTrue(fx.within(r_neg, stage.r_neg(f_l), TOL), (r_neg, stage.r_neg(f_l)))
            self.assertTrue(fx.within(c_eff, fx.C_LOAD, TOL), (c_eff, fx.C_LOAD))

    def test_crystal_resonances(self):
        freqs, z = spice.sweep_impedance(
            spice.crystal_port_netlist(fx.XTAL_PORT),
            0.98 * fx.F_S,
            1.02 * fx.XTAL.f_p,
            4001,
            workdir=self.work.name + "/xtal",
        )
        found = measure.resonances(freqs, z)
        x_c0 = 1.0 / (bvd.TAU * fx.XTAL.f_p * fx.C_0)
        self.assertTrue(fx.within(found["series"][0], fx.XTAL.f_s, TOL))
        self.assertTrue(fx.within(found["series"][1], fx.R_M, TOL))
        self.assertTrue(fx.within(found["parallel"][0], fx.XTAL.f_p, TOL))
        self.assertTrue(fx.within(found["parallel"][1], x_c0 * x_c0 / fx.R_M, TOL))
        self.assertTrue(
            fx.within(z[0].imag, fx.XTAL_PORT.impedance(1j * bvd.TAU * freqs[0]).imag, TOL)
        )

    def test_loaded_resonance_and_margin(self):
        for margin in (fx.NOMINAL, fx.UNDER_GAIN):
            f_l, r_eff, r_neg, _ = ac_measurements(fx.XTAL, fx.stage_at(margin), self.work.name)
            self.assertTrue(fx.within(f_l, bvd.f_load_form(fx.XTAL, fx.C_LOAD), TOL))
            self.assertTrue(fx.within(r_eff, bvd.r_eff_form(fx.XTAL, fx.C_LOAD), TOL))
            self.assertTrue(fx.within(r_neg / r_eff, margin, TOL), (r_neg / r_eff, margin))
            self.assertEqual(measure.check_startup("startup", r_neg, r_eff).ok, margin >= 3.0)


class StartUpBenches(BenchCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.growth = cls().startup(fx.NOMINAL, fx.XTAL, 90e-6)
        cls.decay = cls().startup(fx.UNDER_GAIN, fx.XTAL, 160e-6)

    def check_point(self, run, margin, xtal):
        stage, sigma_fit = run
        _, r_eff, r_neg, _ = ac_measurements(xtal, stage, self.work.name)
        sigma_ref = bvd.growth_rate_form(r_neg, xtal, fx.C_LOAD)
        sigma_exact = bvd.oscillation_mode(bvd.natural_frequencies(xtal, stage)).real
        self.assertTrue(fx.within(sigma_fit, sigma_ref, TOL), (margin, sigma_fit, sigma_ref))
        self.assertTrue(fx.within(sigma_fit, sigma_exact, TOL), (margin, sigma_fit, sigma_exact))
        self.assertTrue(fx.within(1.0 / sigma_fit, 1.0 / sigma_ref, TOL))
        self.assertEqual(measure.check_growth("growth", sigma_fit).ok, margin > 1.0)
        self.assertEqual(measure.check_startup("startup", r_neg, r_eff).ok, margin >= 3.0)

    def test_growth_and_decay_match_ac_and_closed_form(self):
        self.check_point(self.growth, fx.NOMINAL, fx.XTAL)
        self.check_point(self.decay, fx.UNDER_GAIN, fx.XTAL)

    def test_critical_transconductance_from_two_transients(self):
        (g_a, sigma_a), (g_b, sigma_b) = (
            (self.growth[0].g_m, self.growth[1]),
            (self.decay[0].g_m, self.decay[1]),
        )
        recovered = g_a - sigma_a * (g_b - g_a) / (sigma_b - sigma_a)
        self.assertTrue(fx.within(recovered, fx.GM_CRIT, TOL), (recovered, fx.GM_CRIT))
        self.assertTrue(fx.within(recovered, bvd.gm_crit_exact(fx.XTAL, fx.stage(1.0)), TOL))

    def test_excessive_esr_refuses_to_start(self):
        stage, sigma_fit = self.startup(fx.NOMINAL, XTAL_HIGH_ESR, 110e-6)
        _, r_eff, r_neg, _ = ac_measurements(XTAL_HIGH_ESR, stage, self.work.name)
        self.assertLess(r_neg, r_eff)
        self.assertFalse(measure.check_startup("startup", r_neg, r_eff).ok)
        self.assertTrue(
            fx.within(sigma_fit, bvd.growth_rate_form(r_neg, XTAL_HIGH_ESR, fx.C_LOAD), TOL),
            (sigma_fit, bvd.growth_rate_form(r_neg, XTAL_HIGH_ESR, fx.C_LOAD)),
        )
        self.assertFalse(measure.check_growth("growth", sigma_fit).ok)


class SteadyStateBenches(BenchCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.nominal = cls().steady_state(fx.NOMINAL)
        cls.over_driven = cls().steady_state(fx.OVER_DRIVE)

    def test_clock_frequency_and_duty(self):
        self.assertTrue(fx.within(self.nominal["f_clk"], fx.F_L, TOL))
        self.assertTrue(fx.within(self.nominal["duty"], 0.5, TOL), self.nominal["duty"])
        self.assertTrue(measure.check_duty(self.nominal["duty"], 0.45, 0.55).ok)

    def test_drive_power_satisfies_the_power_balance(self):
        for state in (self.nominal, self.over_driven):
            self.assertTrue(
                fx.within(state["p_xtal"], state["p_balance"], TOL),
                (state["p_xtal"], state["p_balance"]),
            )

    def test_nominal_point_passes_the_checks(self):
        self.assertTrue(measure.check_drive_level(self.nominal["p_xtal"], fx.P_MAX).ok)
        self.assertTrue(
            measure.check_swing(
                "swing", self.nominal["t"], self.nominal["v_in"], -fx.V_WIN, fx.V_WIN
            ).ok
        )

    def test_over_drive_is_flagged(self):
        self.assertGreater(self.over_driven["p_xtal"], self.nominal["p_xtal"])
        self.assertFalse(measure.check_drive_level(self.over_driven["p_xtal"], fx.P_MAX).ok)
        self.assertFalse(
            measure.check_swing(
                "swing", self.over_driven["t"], self.over_driven["v_in"], -fx.V_WIN, fx.V_WIN
            ).ok
        )


class ForcedKnownAnswers(BenchCase):
    def test_crystal_current_under_a_known_drive(self):
        """An ideal voltage source in the motional loop drives
        ``I_m = V/R_m`` at ``f_s``. The step must satisfy
        ``(2*pi*f_s*tmax)**2/12 << 1/Q``: the trapezoidal rule's frequency
        warping detunes a driven high-Q resonance otherwise (3% at ``T/100``
        for this Q = 400 crystal)."""
        amp = 1e-3
        netlist = [
            XTAL_HIGH_ESR.subckt(),
            "X1 xin xout xtal",
            f"Vdrv xout 0 sin(0 {amp!r} {fx.F_S!r})",
            "Vsense xin 0 dc 0",
        ]
        settle = 6.0 * 2.0 * fx.Q / HIGH_ESR / fx.W_S
        cols = self.transient(netlist, settle + 20e-6, ["i(l.x1.lm)"], tmax=fx.T_L / 1000.0)
        i_rms = measure.rms_over_cycles(
            cols.scale, cols.vectors["v0"], t_start=cols.scale[-1] - 20e-6
        )
        expected = amp / (HIGH_ESR * fx.R_M) / math.sqrt(2.0)
        self.assertTrue(fx.within(i_rms, expected, TOL), (i_rms, expected))
        self.assertTrue(
            fx.within(
                measure.drive_power(i_rms, HIGH_ESR * fx.R_M), expected**2 * HIGH_ESR * fx.R_M, TOL
            )
        )

    def test_clock_duty_from_an_offset_input(self):
        reference = 0.25
        netlist = [
            f"Vref ref 0 dc {reference!r}",
            f"Vdrv in ref sin(0 1 {fx.F_L!r})",
            *spice.clock_buffer(fx.V_DD, 0.08, inp="in"),
        ]
        cols = self.transient(netlist, 40 / fx.F_L, ["v(clk)"], tmax=fx.T_L / 1000.0)
        t, clk = cols.scale, cols.vectors["v0"]
        self.assertTrue(fx.within(measure.clock_frequency(t, clk, fx.V_DD), fx.F_L, TOL))
        with patch.object(measure, "_crossing_points", wraps=measure._crossing_points) as scan:
            duty = measure.clock_duty(t, clk, fx.V_DD)
        self.assertEqual(scan.call_count, 1)
        self.assertTrue(fx.within(duty, math.acos(reference) / math.pi, TOL), duty)


@unittest.skipUnless(shutil.which(spice.NGSPICE), "ngspice is not on PATH")
class JohnsonNoiseBench(BenchCase):
    def test_capacitor_variance_agrees_with_kt_over_c(self):
        # 1,000 RC time constants and 20 noise samples per RC keep the deck
        # small and the statistical scatter well inside the 25% tolerance.
        directory = Path(self.work.name)
        deck = noise.johnson_deck(1e5, 1e-12, 5e-9, 100e-6, 25.0)
        noise.run_deck(deck, directory, "johnson")
        t, (cap, source) = noise.parse_wrdata(directory / "ktc.txt")
        measured = variance(v for ti, v in zip(t, cap) if ti >= 0.5e-6)
        expected = 1.380649e-23 * 298.15 / 1e-12
        self.assertAlmostEqual(measured, expected, delta=0.25 * expected)
        self.assertGreater(variance(source), measured)


@unittest.skipUnless(shutil.which(spice.NGSPICE), "ngspice is not on PATH")
class NoiseControlBenches(BenchCase):
    def test_flicker_modulator_scales_every_pole(self):
        # Fix every pole at 1 V. Sweeping the modulator from zero to one
        # measures both the residual current and the full sum of gains.
        sections = noise.flicker_sections(4.587e-16, 0.95, 2e-9)
        lines = noise.flicker_network_lines("fl", "out", 4.587e-16, 0.95, 2e-9, mod="mod")
        deck = "\n".join([
            "* Flicker modulation control", *lines,
            *(f"V{k} fl{k} 0 1" for k in range(len(sections))),
            "Vsense out 0 0", "Vmod mod 0 0", ".control", "set wr_singlescale",
            "dc Vmod 0 1 1", "wrdata response.txt i(Vsense)", ".endc", ".end", "",
        ])
        directory = Path(self.work.name) / "modulation"
        noise.run_deck(deck, directory, "control")
        modulation, (current,) = noise.parse_wrdata(directory / "response.txt")
        self.assertEqual(modulation, [0.0, 1.0])
        self.assertEqual(current[0], 0.0)
        full = sum(gain for _, gain, _, _ in sections)
        self.assertAlmostEqual(-current[1] / full, 1.0)

    def test_dense_streams_are_the_reference_sequence(self):
        # Their multipliers near 1e8 show any difference in how the engine
        # reads a constant or folds a sine. Sampled in the middle of each hold
        # at the last indices of the 24th phase-noise realization.
        nt, shift = 1.25e-9, 24 * noise.REALIZATION_STRIDE + 47 * noise.SOURCE_SHIFT_STRIDE
        streams = range(noise.DENSE_STREAMS, noise.HELD_STREAMS)
        deck = "\n".join([
            "* Dense held streams",
            *(f"B{s} n{s} 0 V = {noise.held_noise_expression(nt, s, shift)}\nR{s} n{s} 0 1" for s in streams),
            ".options interp", ".control", "set numdgt=12", "set noaskquit", "set wr_singlescale",
            f"tran {nt / 2!r} 1e-6 0 {nt / 2!r}", "wrdata held.txt " + " ".join(f"v(n{s})" for s in streams),
            ".endc", ".end", "",
        ])
        directory = Path(self.work.name) / "dense"
        noise.run_deck(deck, directory, "held")
        _, columns = noise.parse_wrdata(directory / "held.txt")
        # Which of the two sequences a build gives depends on its compiler.
        fused = abs(columns[0][1] - noise.held_sample(0, noise.DENSE_STREAMS, shift, True)) < 1e-9
        for stream, values in zip(streams, columns, strict=True):
            middle = values[1::2]
            self.assertGreater(len(middle), 700)
            for k, value in enumerate(middle):
                self.assertAlmostEqual(value, noise.held_sample(k, stream, shift, fused), delta=1e-9)

    def test_phase_tables_follow_the_drive_and_the_profile(self):
        # The recorded drive and an edge 0.4 % of the period wide, read in the
        # third period, where the phase has been folded twice.
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        drive = json.loads((directory / "chain-drive.json").read_text())
        period = noise.drive_period(drive["t"], drive["xout"])
        phases, values = [0.0, 0.498, 0.5, 0.502, 1.0], [1.0, 1.0, 400.0, 4.0, 1.0]
        step = period / 2000
        deck = "\n".join([
            "* Phase tables", *noise.drive_lines(drive["t"], drive["xout"], table=True),
            *noise.phase_modulator("mw", phases, values, 4.0, period), "R1 xout 0 1", "R2 mw 0 1",
            ".options interp", ".control", "set numdgt=12", "set noaskquit", "set wr_singlescale",
            f"tran {step!r} {3 * period!r} {2 * period!r} {step!r}", "wrdata table.txt v(xout) v(mw)", ".endc", ".end", ""])
        noise.run_deck(deck, Path(self.work.name) / "table", "table")
        t, (xout, mw) = noise.parse_wrdata(Path(self.work.name) / "table" / "table.txt")
        self.assertGreater(len(t), 1990)
        roots = [math.sqrt(v / 4.0) for v in values]
        def line(at, xs, ys):
            k = max(i for i, x in enumerate(xs[:-1]) if x <= at)
            return ys[k] + (ys[k + 1] - ys[k]) * (at - xs[k]) / (xs[k + 1] - xs[k])
        grid, closed = [k / 40 for k in range(41)], [*drive["xout"], drive["xout"][0]]
        for at, x, m in zip(t[:-1], xout, mw):
            phase = at / period % 1.0
            self.assertAlmostEqual(x, line(phase, grid, closed), delta=1e-3)
            # The engine rounds the corners of a table over a twentieth of a segment.
            corner = min(abs(phase - x) for x in phases[1:-1]) < 3e-4
            self.assertAlmostEqual(m, line(phase, phases, roots), delta=1.0 if corner else 1e-4)
        self.assertGreater(max(mw), 9.0)

    def test_native_summer_and_quiet_level_give_the_behavioural_current(self):
        # Three forms of one network on one sequence in one deck, each into
        # 1 ohm: they share the solver's timepoints, so the summer and the
        # section level are compared and nothing else.
        a, alpha, nt = 4.587e-16, 0.95, 2e-9
        deck = "\n".join([
            "* Summer and section-level control",
            *noise.flicker_network_lines("fa", "na", a, alpha, nt, 1), "Rna na 0 1",
            *noise.flicker_network_lines("fb", "nb", a, alpha, nt, 1, summer="native"), "Rnb nb 0 1",
            *noise.flicker_network_lines("fc", "nc", a, alpha, nt, 1, summer="native",
                                         level=noise.FLICKER_LEVEL_QUIET, per_octave=noise.FLICKER_POLES_PER_OCTAVE),
            "Rnc nc 0 1",
            ".options interp",
            *noise._control([], "2e-08 2e-05 0 2e-09", ["wrdata forms.txt v(na) v(nb) v(nc)"], noise.SEED),
        ])
        directory = Path(self.work.name) / "summer"
        noise.run_deck(deck, directory, "control")
        _, (behavioural, native, quiet) = noise.parse_wrdata(directory / "forms.txt")
        scale = max(abs(v) for v in behavioural)
        self.assertGreater(scale, 0.0)
        for other in (native, quiet):
            self.assertLess(max(abs(x - y) for x, y in zip(behavioural, other)), 1e-6 * scale)

    def test_quiet_network_integrates_at_the_decks_step(self):
        # 50 us of the cheaper network alone. At six steps per hold no
        # timepoint is rejected and the current is the closed form of the
        # sections in band; at 1 V the engine refines every sample change;
        # at 2.4 steps per hold the fixed-step current departs from it.
        a, alpha, nt, cycle = 4.587e-16, 0.95, 2.5e-9, dut.FIXTURES["N"].t_cycle
        work = Path(self.work.name) / "step"
        options = {"per_octave": noise.FLICKER_POLES_CHEAP}
        even = noise.flicker_step_check(a, alpha, nt, cycle / 100, 5e-5, work / "even", [1e6, 5e6], **options)
        self.assertEqual(even["sections"], 23)
        self.assertEqual(even["timepoints"]["rejected"], 0)
        self.assertLess(even["timepoints"]["accepted"], 5e-5 / (cycle / 100) + 50)
        self.assertEqual(sorted(even["readings"]), [1e6, 5e6])
        for reading in even["readings"].values():
            self.assertLess(abs(reading["level_db"]), 0.05, even)
            self.assertLess(reading["error_db"], -40.0, even)
        loud = noise.flicker_step_check(a, alpha, nt, cycle / 100, 1e-5, work / "loud", [5e6], level=1.0, **options)
        self.assertGreater(loud["timepoints"]["rejected"], 1000)
        self.assertGreater(loud["timepoints"]["accepted"], 1e-5 / (cycle / 100) + 50)
        uneven = noise.flicker_step_check(a, alpha, nt, cycle / 40, 5e-5, work / "uneven", [1e6, 5e6], **options)
        self.assertEqual(uneven["timepoints"]["rejected"], 0)
        self.assertGreater(max(reading["error_db"] for reading in uneven["readings"].values()), -25.0, uneven)

    def test_planted_phase_deck_has_sampling_margin(self):
        directory = Path(self.work.name) / "24mhz"
        deck = noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 200e-6)
        noise.run_deck(deck, directory, "planted")
        t, (clk,) = noise.parse_wrdata(directory / "pn.txt")
        row = noise.phase_row(t, clk, deck, 1.65)
        self.assertAlmostEqual(row["carrier_hz"], 24e6, delta=1e3)
        self.assertLess(noise.uniform_step(t) * row["carrier_hz"], 1 / 8)
        self.assertFalse(row["spectra_qualified"])

    def test_planted_phase_deck_through_full_measurement(self):
        # Carrier-independent control at 1 MHz keeps the simulator export
        # small. Use twice the recorded duration to reduce single-bin sampling
        # variance: TRNOISE varies between runs even with a fixed seed.
        directory = Path(self.work.name) / "1mhz"
        deck = noise.planted_phase_deck(2e-12, 1e6, 3.3, 96e-9, 64e-3)
        noise.run_deck(deck, directory, "planted")
        t, (clk,) = noise.parse_wrdata(directory / "pn.txt")
        row = noise.phase_row(t, clk, deck, 1.65)
        self.assertTrue(row["spectra_qualified"], row)
        self.assertAlmostEqual(row["l_dbc_hz"], -120.0, delta=3.0)
        self.assertTrue(row["noise_enabled"])
        self.assertEqual(row["status"], "fail")

    def test_disabled_transient_noise_cannot_pass_phase(self):
        directory = Path(self.work.name) / "disabled-phase"
        deck = noise.planted_phase_deck(2e-12, 1e6, 3.3, 96e-9, 32e-3)
        deck = (deck.replace("unset notrnoise", "set notrnoise")
                .replace("+ V(np4)", "+ V(np4) + 1e-5*sin(2*pi*1e4*time)")
                .replace("wrdata pn.txt v(out)", "wrdata pn.txt v(out) v(nk)"))
        noise.run_deck(deck, directory, "disabled")
        t, (clk, source) = noise.parse_wrdata(directory / "pn.txt")
        self.assertTrue(all(v == 0.0 for v in source))
        row = noise.phase_row(t, clk, deck, 1.65)
        self.assertTrue(row["spectra_qualified"])
        self.assertLess(row["l_dbc_hz"], noise.L_LIMIT)
        self.assertGreater(row["l_dbc_hz"], noise.NUMERICAL_FLOOR)
        self.assertFalse(row["noise_enabled"])
        self.assertEqual(row["status"], "incomplete")

    def test_disabled_transient_noise_cannot_pass_jitter(self):
        directory = Path(self.work.name) / "disabled"
        deck = "\n".join([
            "* Disabled TRNOISE control",
            "Vclk clkraw 0 SIN(1.65 1.65 24.001e6)",
            "Vn clk clkraw DC 0 TRNOISE(1e-3 4e-9 0 0)",
            *noise.filter_lines(),
            ".options interp",
            ".control", "set num_threads=1", "set wr_singlescale", "set numdgt=10",
            "set notrnoise", "tran 1n 430u 0 0.5n",
            "wrdata clk.txt v(clkf) v(clk,clkraw)", ".endc", ".end", "",
        ])
        noise.run_deck(deck, directory, "disabled")
        t, (clk, source) = noise.parse_wrdata(directory / "clk.txt")
        self.assertTrue(all(v == 0.0 for v in source))
        row = noise.jitter_row(t, clk, deck, 1.65)
        self.assertEqual(row["periods"], 10_000)
        self.assertGreater(row["rms_ps"], noise.NOISELESS_PS)
        self.assertFalse(row["noise_enabled"])
        self.assertEqual(row["status"], "incomplete")
        short = noise.jitter_row(t[:1000], clk[:1000], deck, 1.65)
        self.assertEqual(short["periods"], len(measure.crossings(t[:1000], clk[:1000], 1.65)) - 1)
        self.assertEqual(short["status"], "incomplete")

    def test_held_source_charges_the_capacitor_to_kt_over_c(self):
        # The held B-source needs no breakpoint rule: 5 ns samples with a 5 ns
        # maximum step meet the export grid exactly.
        deck = noise.johnson_deck(1e5, 1e-12, 5e-9, 100e-6, 25.0, source="held")
        self.assertNotIn("TRNOISE(", deck)
        self.assertIn("Bn n1 0 V = ", deck)
        expected = 1.380649e-23 * 298.15 / 1e-12
        variances = []
        for flag in ("unset", "set"):
            with self.subTest(flag=flag):
                directory = Path(self.work.name) / f"johnson-held-{flag}"
                configured = deck.replace("unset notrnoise", f"{flag} notrnoise")
                noise.run_deck(configured, directory, "johnson")
                t, (cap, source) = noise.parse_wrdata(directory / "ktc.txt")
                measured = variance(v for ti, v in zip(t, cap) if ti >= 0.5e-6)
                self.assertAlmostEqual(measured, expected, delta=0.25 * expected)
                self.assertGreater(variance(source), measured)
                self.assertTrue(noise.noise_enabled(configured))
                variances.append((measured, variance(source)))
        self.assertEqual(variances[0], variances[1])


def pdk_root() -> str | None:
    """The installed gf180mcuD the device-noise benches need, or None."""
    root = os.environ.get("PDK_ROOT", str(Path.home() / ".ciel"))
    return root if (Path(root) / "gf180mcuD" / "SOURCES").is_file() else None


@unittest.skipUnless(shutil.which(spice.NGSPICE) and pdk_root(), "ngspice or gf180mcuD is not installed")
class DeviceNoiseBenches(BenchCase):
    """The calibrated GF180 transient noise sources against the AC analysis."""

    def setUp(self):
        self.env = patch.dict(os.environ, PDK_ROOT=pdk_root())
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_edge_sensitivity_of_the_output_chain(self):
        # README section 27: the 1/f phase noise of the chain at +10 kHz from
        # deterministic edge shifts, with period averages and with the
        # measured profiles.
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("chain_noise", directory / "chain_noise.py")
            chain = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(chain)
        found = chain.edge_shifts(Path(self.work.name) / "sensitivity")
        self.assertEqual(len(found), 18)
        self.assertLess(max(even for _, _, even, _ in found.values()), 0.03)
        for mode, expected in (("cyclo", -152.69), ("stationary", -173.23)):
            total = sum(s_phi for (kind, _), (*_, s_phi) in found.items() if kind == mode)
            self.assertAlmostEqual(10 * math.log10(total / 2.0), expected, delta=0.2)
        # Two sources between the same nodes shift the edges alike when constant.
        for n, p in zip(found["stationary", "mb1n"][:2], found["stationary", "mb1p"][:2]):
            self.assertAlmostEqual(n / p, 1.0, places=5)

    def test_resistor_johnson_transfer_through_jitter_band(self):
        for resistor in noise.dut_resistors(dut.load_dut()):
            name = resistor["name"]
            with self.subTest(name=name):
                directory = Path(self.work.name) / name
                ref = noise.resistor_reference(resistor, dut.NOMINAL, 0.0, directory)
                self.assertEqual(ref["flicker_psd"], 0.0)
                self.assertGreater(ref["thermal_psd"], 0.0)
                # Drive the emitted source with a unit equivalent open-circuit
                # voltage. Only replace the sequence, retaining its normalization,
                # orientation and the original PDK terminal connections.
                nt = 2.5e-9
                r = ref["resistance"]
                injected = noise.resistor_noise_lines(resistor, r, 25.0, nt, 0, 0)
                unit = noise.trnoise_na(noise.thermal_psd(r, 25.0), nt)
                injected[-1] = injected[-1].replace(noise.held_noise_expression(nt), f"(v(stim)/{unit!r})")
                p, m, b = (resistor[k] for k in ("p", "m", "b"))
                # In the reference the ideal source drives the return. Its
                # own pin capacitance draws current from the ideal source;
                # only the resistive branch drives the measured pin.
                deck = "\n".join([
                    "* Johnson transfer, 20 pF load", *dut.model_lines(dut.NOMINAL), *injected,
                    f"Vreturn {m} 0 0", f"Vbulk {b} 0 0", f"Cload {p} 0 20p",
                    (f"Xref ref stim 0 {resistor['model']} r_length={resistor['r_length']!r} "
                     f"r_width={resistor['r_width']!r}"),
                    "Cref ref 0 20p", "Vstim stim 0 dc 0 ac 1",
                    ".control", "set wr_singlescale", "set numdgt=12", "ac dec 20 10k 1g",
                    f"wrdata sweep.txt mag(v({p})) mag(v(ref)) mag(v({p})/v(ref)-1)",
                    "ac lin 1 200meg 200meg",
                    f"wrdata edge.txt mag(v({p})) mag(v(ref)) mag(v({p})/v(ref)-1)",
                    ".endc", ".end", "",
                ])
                noise.run_deck(deck, directory, "transfer")
                for output in ("sweep.txt", "edge.txt"):
                    f, (measured, reference, error) = noise.parse_wrdata(directory / output)
                    self.assertTrue(all(value > 0 for value in reference))
                    self.assertLess(max(error), 1e-8)
                    if output == "edge.txt":
                        self.assertEqual(f, [noise.FILTER_FC])
                        self.assertLess(measured[0], 1e-3)
                    else:
                        self.assertLessEqual(f[0], noise.OFFSET)
                        self.assertGreaterEqual(f[-1], noise.FILTER_FC)

    def test_flicker_generator_level_is_measurable(self):
        gain = noise.flicker_gain(0.95, noise.DEVICE_FLICKER_NT, Path(self.work.name) / "gain", t_end=6e-3)
        self.assertGreater(gain["psd"], 0.0)
        self.assertGreater(gain["k"], 0.0)

    def test_device_sources_match_the_ac_noise(self):
        device = ("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0)
        work = Path(self.work.name)
        record_s = 6e-3
        result = noise.calibrate_device_noise(*device, work / "cal", record_s=record_s)
        self.assertAlmostEqual(result["nalpha"], 0.95, delta=0.01)
        self.assertNotIn(1e4, result["total_check"])
        self.assertIn(1e7, result["thermal_check"])  # Diagnostic due to aliasing.
        self.assertLessEqual(abs(result["thermal_check"][1e6]["db"]), noise.DEVICE_THERMAL_TOL_DB, result)
        self.assertLessEqual(abs(result["thermal_check"][1e5]["db"]), 3.0, result)
        self.assertLessEqual(abs(result["total_check"][1e5]["db"]), noise.DEVICE_FLICKER_TOL_DB, result)
        total_limit_db = 1.5
        self.assertLessEqual(abs(result["total_check"][1e6]["db"]), total_limit_db, result)

        # Double only the injected flicker current amplitude. Read the new
        # waveform through the same filter and compare to the original AC PSD.
        deck = noise.device_source_deck(*device, result["nt"], result["na"], result["nalpha"],
                                        2 * result["namp"], result["flicker_nt"], t_end=record_s)
        wrong, _ = noise.measure_device_transient(deck, work / "double-flicker", bin_index=noise.DEVICE_TRNOISE_BIN)
        wrong_db = 10 * math.log10(wrong[1e6] / result["total_check"][1e6]["ac"])
        self.assertGreater(wrong_db, total_limit_db)

    def test_held_flicker_network_follows_its_law(self):
        # Two milliseconds check the network alone at 1 and 2 MHz (40 and 80
        # segments). The level of a 1/f process scatters by a decibel or two
        # between realizations, so each reading is held to its analytic value
        # and the pair to the law.
        a, alpha = 4.587e-16, 0.95
        work = Path(self.work.name) / "heldflicker"
        noise.run_deck(noise.flicker_network_probe_deck(a, alpha, noise.DEVICE_NT, 2e-3, noise.DEVICE_EXPORT_STEP),
                       work, "probe")
        t, (current,) = noise.parse_wrdata(work / "pf.txt")
        readings = []
        for frequency in (1e6, 2e6):
            psd = noise.voltage_psd(t, current, [frequency], noise.segments_for(frequency))[frequency]
            deviation = 10.0 * math.log10(psd / (a * frequency ** -alpha))
            self.assertLessEqual(abs(deviation - noise.flicker_response_db(frequency, a, alpha, noise.DEVICE_NT)),
                                 3.0, deviation)
            readings.append(deviation)
        self.assertLessEqual(abs(sum(readings) / len(readings)), 2.0, readings)

    def test_switching_noise_deck_matches_the_single_bias_deck(self):
        # One instance at one bias in the multi-bias deck reads the same AC
        # noise as the single-device deck of section 10 (one process, a second).
        work = Path(self.work.name) / "switching"
        device = {"model": "nfet_03v3", "w": 80e-6, "l": 0.5e-6, "m": 1.0}
        sweep = noise.switching_noise_deck([device], [[(1.0, 1.5, 0.0), (1.0, 1.5, 0.8)]], 25.0,
                                           fmin=1e2, fmax=1e7, per_decade=4)
        noise.run_deck(sweep, work / "map", "map")
        spectra = noise.read_switching_noise(work / "map", [device], [[(0, 0, 0)] * 2])
        noise.run_deck(noise.device_noise_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0), work / "ac", "devac")
        reference = noise.read_device_noise(work / "ac" / "devn.txt")
        for key in ("f", "thermal", "flicker", "total"):
            for value, expected in zip(spectra[0][0][key], reference[key]):
                self.assertAlmostEqual(value / expected, 1.0, delta=1e-6, msg=key)
        # The body effect of the sampled bulk: the same gate and drain bias
        # with the source 0.8 V above the bulk changes the device's noise.
        self.assertNotAlmostEqual(spectra[0][1]["thermal"][0] / spectra[0][0]["thermal"][0], 1.0, delta=0.05)
        summary = noise.switching_summary(spectra[0])
        self.assertLess(abs(summary["other_fraction"]), 1e-6)


@unittest.skipUnless(shutil.which(spice.NGSPICE) and pdk_root(), "ngspice or gf180mcuD is not installed")
class HeldNoiseRingBench(BenchCase):
    """The candidate's seeded ring in its first 50 us: a noise source that
    restarts the integration damps it, the held B-source does not."""

    def setUp(self):
        self.env = patch.dict(os.environ, PDK_ROOT=pdk_root())
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_held_noise_leaves_the_ring_growth_unchanged(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        work = Path(self.work.name)
        deterministic = noise.ring_growth(dut.NOMINAL, fixture, lines, work / "det")
        self.assertGreater(deterministic["rate_per_s"], 1000.0)
        self.assertTrue(all(p["irms"] > 0.0 for p in deterministic["trajectory"]))
        for nt in (4e-9, 2.5e-9):
            for dangling in (True, False):
                held = noise.ring_growth(dut.NOMINAL, fixture, lines, work / f"held-{nt}-{dangling}",
                                         nt, "held", dangling=dangling)
                if dangling:
                    self.assertEqual(held["trajectory"], deterministic["trajectory"])
                self.assertAlmostEqual(held["rate_per_s"] / deterministic["rate_per_s"], 1.0, delta=0.1)
        # Same deck and interval with TRNOISE: the restart of every sample
        # boundary exceeds the growth rate and the seed ring decays.
        restart = noise.ring_growth(dut.NOMINAL, fixture, lines, work / "trnoise", 4e-9, dangling=True)
        self.assertLess(restart["rate_per_s"], 0.0)


@unittest.skipUnless(shutil.which(spice.NGSPICE) and shutil.which(noise.KLT), "ngspice or klt is not on PATH")
class KltDeckListBenches(BenchCase):
    """A generated noise deck through the ``klt sim`` deck-list path on the
    local backend: the deck runs verbatim and writes the bytes a direct
    ``ngspice -b`` writes, the sealed report binds to the composed deck, and
    a rerun into its directory is not taken for the sealed run."""

    def test_local_deck_list_runs_the_composed_deck_verbatim(self):
        work = Path(self.work.name)
        deck = noise.johnson_deck(1e5, 1e-12, 5e-9, 100e-6, 25.0, source="held")
        units = noise.compose(work / "decks", {"johnson": (deck, 120.0)})
        request_path = work / "decks" / "request.json"
        request_path.write_text(json.dumps(noise.klt_request(units, backend="local")))
        report = noise.klt_sim(request_path, work / "out", "--backend", "local")
        self.assertEqual((report["mode"], report["status"], report["unit_count"]), ("decks", "pass", 1))
        self.assertEqual(report["environment"]["engine_version"], "47")
        self.assertEqual(json.loads((work / "out" / noise.KLT_SEALED_REPORT).read_text()), report)
        collected = noise.collected_units(report, work / "out", work / "decks")
        self.assertEqual(collected["johnson"]["missing_outputs"], [])
        self.assertEqual(collected["johnson"]["files"], {
            "ktc.txt": hashlib.sha256((work / "out" / "johnson" / "ktc.txt").read_bytes()).hexdigest()})
        self.assertIn("Doing analysis at TEMP = 25.000000", collected["johnson"]["log"])
        noise.run_deck(deck, work / "direct", "johnson")
        self.assertEqual((work / "out" / "johnson" / "ktc.txt").read_bytes(), (work / "direct" / "ktc.txt").read_bytes())

    def test_a_rerun_into_the_sealed_directory_is_refused(self):
        # One deck under one unit id, run twice into one directory with only
        # an included file changed: klt reports the same deck both times. A klt
        # that also reports digests of the include and the output must give both
        # in both runs, each changed; an older one gives neither in either run.
        work = Path(self.work.name) / "rerun"
        resistor = "Rn n1 n3 100000.0\n"
        deck = noise.johnson_deck(1e5, 1e-12, 5e-9, 100e-6, 25.0, source="held")
        self.assertIn(resistor, deck)
        units = noise.compose(work / "decks", {"johnson": (deck.replace(resistor, '.include "rn.inc"\n'), 120.0)})
        (work / "decks" / "rn.inc").write_text(resistor)
        request_path = work / "decks" / "request.json"
        request_path.write_text(json.dumps(noise.klt_request(units, backend="local")))
        report = noise.klt_sim(request_path, work / "out", "--backend", "local")
        first = noise.collected_units(report, work / "out", work / "decks")["johnson"]["files"]["ktc.txt"]
        with self.assertRaisesRegex(ValueError, "already holds a sealed run"):
            noise.klt_sim(request_path, work / "out", "--backend", "local")
        self.assertEqual(noise.collected_units(report, work / "out", work / "decks")["johnson"]["files"]["ktc.txt"], first)
        # klt itself takes the directory again and replaces the unit's files.
        (work / "decks" / "rn.inc").write_text("Rn n1 n3 200000.0\n")
        done = subprocess.run([noise.KLT, "sim", str(request_path), "--backend", "local", "-o", str(work / "out"),
                               "--format", "json"], capture_output=True, text=True, check=False)
        rerun = json.loads(done.stdout)["units"][0]
        sealed = report["units"][0]
        digests = ("include_sha256", "output_sha256")
        if not any(key in unit for unit in (sealed, rerun) for key in digests):
            digests = ()
        for key in digests:
            self.assertTrue(sealed.get(key), msg=f"no {key} in the sealed run")
            self.assertTrue(rerun.get(key), msg=f"no {key} in the rerun")
            self.assertNotEqual(rerun[key], sealed[key], msg=key)
        self.assertEqual({key: rerun[key] for key in rerun if key not in ("duration_s", *digests)},
                         {key: sealed[key] for key in sealed if key not in ("duration_s", "manifest", *digests)})
        self.assertNotEqual(hashlib.sha256((work / "out" / "johnson" / "ktc.txt").read_bytes()).hexdigest(), first)
        with self.assertRaisesRegex(ValueError, "differs from the sealed manifest"):
            noise.collected_units(report, work / "out", work / "decks")
        on_disk = json.loads((work / "out" / noise.KLT_SEALED_REPORT).read_text())
        self.assertEqual(on_disk, report)
        with self.assertRaisesRegex(ValueError, "not sealed"):
            noise.collected_units(json.loads(done.stdout), work / "out", work / "decks")
        with self.assertRaisesRegex(ValueError, "already holds a sealed run"):
            noise.seal_report(json.loads(done.stdout), work / "out", work / "decks")


if not shutil.which(spice.NGSPICE):
    for _name in ("AcSweepBenches", "StartUpBenches", "SteadyStateBenches", "ForcedKnownAnswers"):
        globals()[_name].__unittest_skip__ = True
        globals()[_name].__unittest_skip_why__ = "ngspice is not on PATH"
    del _name

if __name__ == "__main__":
    unittest.main()
