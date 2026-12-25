"""Hermetic known-answer tests for the waveform and sweep extractors.

No simulator: every waveform and sweep is SYNTHETIC, generated here from the
Vittoz closed forms of ``sim/harness/bvd.py``, so the extractors in
``measure.py`` are checked against answers that did not come from the
extraction path. Each measured quantity must land within 1% of its reference,
and every planted fault must fail its limit through the same extractors
that pass it at the nominal operating point.
"""

from __future__ import annotations

import itertools
import math
import unittest
from unittest.mock import patch

import _fixture as fx
from harness import bvd, measure

TOL = 0.01
HIGH_ESR = 5.0


def growing_sine(
    sigma: float,
    f: float,
    cycles: int,
    per_cycle: int = 120,
    amplitude: float = 1e-3,
    phase: float = 0.3,
):
    """``amplitude*exp(sigma*t)*cos(2*pi*f*t + phase)`` over ``cycles``
    cycles, on a slightly irregular grid (every eleventh sample shifted by
    half an interval) like a simulator's adaptive steps."""
    t_end = cycles / f
    count = cycles * per_cycle
    t, y = [], []
    for k in range(count + 1):
        tk = t_end * (k + (0.5 if k % 11 == 5 else 0.0)) / count
        t.append(tk)
        y.append(amplitude * math.exp(sigma * tk) * math.cos(bvd.TAU * f * tk + phase))
    return t, y


def clocked_sine(
    amplitude: float,
    reference: float,
    vdd: float,
    f: float,
    cycles: int = 40,
    per_cycle: int = 400,
    eps: float | None = None,
):
    """The behavioural buffer's output for a sinusoidal input of the given
    amplitude with a DC ``reference`` added to it; the inverting buffer is
    high for ``reference + amplitude*cos < 0``, a fraction
    ``acos(reference/amplitude)/pi`` of each cycle."""
    eps = (0.08 * amplitude) if eps is None else eps
    t, y = [], []
    period = 1.0 / f
    for k in range(cycles * per_cycle + 1):
        tk = period * k / per_cycle
        v_in = reference + amplitude * math.cos(bvd.TAU * f * tk)
        t.append(tk)
        y.append(vdd / 2 - vdd / 2 * math.tanh(v_in / eps))
    return t, y


def sweep(fn, f_start: float, f_stop: float, npts: int = 4001):
    freqs = [f_start + (f_stop - f_start) * i / (npts - 1) for i in range(npts)]
    return freqs, [fn(f) for f in freqs]


def crystal_sweep(xtal: bvd.Bvd):
    return sweep(lambda f: xtal.impedance(1j * bvd.TAU * f), 0.98 * fx.F_S, 1.02 * fx.XTAL.f_p)


def loop_sweep(xtal: bvd.Bvd, stage: bvd.PierceStage):
    return sweep(
        lambda f: bvd.loop_impedance(xtal, stage, 1j * bvd.TAU * f),
        0.98 * fx.F_S,
        fx.XTAL.f_p * 0.9999,
    )


def measured_loaded_resonance(xtal: bvd.Bvd, stage: bvd.PierceStage):
    """The measurement path: loop sweep to ``f_L``, crystal sweep to
    ``R_eff`` there, stage sweep to ``R_neg`` there."""
    f_l, _ = measure.zero_reactance(*loop_sweep(xtal, stage))[0]
    r_eff = measure.interpolate(*crystal_sweep(xtal), f_l).real
    f_stage, z_stage = sweep(
        lambda f: stage.impedance(1j * bvd.TAU * f), 0.98 * fx.F_S, fx.XTAL.f_p
    )
    r_neg = measure.neg_resistance(measure.interpolate(f_stage, z_stage, f_l))
    return f_l, r_eff, r_neg


class EnvelopeTests(unittest.TestCase):
    def test_growth_rate_recovers_the_closed_form_sigma(self):
        for margin in (fx.NOMINAL, fx.UNDER_GAIN):
            sigma = fx.sigma_ref(margin)
            t, y = growing_sine(sigma, fx.F_L, cycles=800 if margin > 1.0 else 1000)
            fitted = measure.growth_rate(t, y, t_start=t[-1] * 0.05)
            self.assertTrue(fx.within(fitted, sigma, TOL), (margin, fitted, sigma))

    def test_e_folding_time_is_the_reciprocal(self):
        sigma = fx.sigma_ref(fx.NOMINAL)
        t, y = growing_sine(sigma, fx.F_L, cycles=800)
        tau = 1.0 / measure.growth_rate(t, y)
        r_neg = bvd.PierceStage(fx.NOMINAL * fx.GM_CRIT, fx.C_1, fx.C_2).r_neg(fx.F_L)
        self.assertTrue(
            fx.within(
                tau,
                2.0
                * bvd.l_eff_form(fx.XTAL, fx.C_LOAD)
                / (r_neg - bvd.r_eff_form(fx.XTAL, fx.C_LOAD)),
                TOL,
            )
        )

    def test_cycle_rms_of_a_sine(self):
        t, y = growing_sine(0.0, fx.F_L, cycles=50, amplitude=2e-4)
        self.assertTrue(fx.within(measure.rms_over_cycles(t, y), 2e-4 / math.sqrt(2.0), 1e-3))
        self.assertGreaterEqual(len(measure.cycle_rms(t, y)), 49)

    def test_cycle_integrals_with_exact_and_interpolated_boundaries(self):
        t = list(range(9))
        for y, mean_square, centre in (
            ([-1, 0, 1, 0, -1, 0, 1, 0, -1], 1 / 3, 3.0),
            ([-1, 1, 1, -1, -1, 1, 1, -1, -1], 2 / 3, 2.5),
        ):
            with self.subTest(y=y):
                rms = measure.rms_over_cycles(t, y)
                self.assertAlmostEqual(rms, math.sqrt(mean_square))
                self.assertAlmostEqual(measure.drive_power(rms, 1.0), mean_square)
                self.assertAlmostEqual(measure.mean_over_cycles(t, [1] * len(t), y), 1.0)
                cycles = measure.cycle_rms(t, y)
                self.assertEqual(len(cycles), 1)
                self.assertEqual(cycles[0][0], centre)
                self.assertAlmostEqual(cycles[0][1], math.sqrt(mean_square))

    def test_cycle_rms_windows_pair_each_cycle_with_its_integral(self):
        t = list(range(9))
        for y, mean_square, window in (
            ([-1, 0, 1, 0, -1, 0, 1, 0, -1], 1 / 3, (1.0, 5.0)),
            ([-1, 1, 1, -1, -1, 1, 1, -1, -1], 2 / 3, (0.5, 4.5)),
        ):
            with self.subTest(y=y):
                triples = measure.cycle_rms_windows(t, y)
                self.assertEqual([(ta, tb) for ta, tb, _ in triples], [window])
                self.assertAlmostEqual(triples[0][2], math.sqrt(mean_square))
        t, y = growing_sine(0.0, fx.F_L, cycles=50, amplitude=2e-4)
        full = measure.cycle_rms_windows(t, y)
        centres = measure.cycle_rms(t, y)
        self.assertEqual(len(full), len(centres))
        for (ta, tb, rms), (tc, centre_rms) in zip(full, centres, strict=True):
            self.assertEqual((tc, centre_rms), (0.5 * (ta + tb), rms))
            self.assertTrue(fx.within(rms, 2e-4 / math.sqrt(2.0), 1e-3))
        ta, tb = full[10][0], full[40][1]
        self.assertEqual(measure.cycle_rms_windows(t, y, t_start=ta, t_end=tb), full[10:41])

    def test_flat_trace_has_no_whole_cycles(self):
        t, y = [0, 1, 2], [1, 1, 1]
        self.assertEqual(measure.cycle_rms(t, y), [])
        with self.assertRaisesRegex(ValueError, "no whole cycle"):
            measure.rms_over_cycles(t, y)
        with self.assertRaisesRegex(ValueError, "no whole cycle"):
            measure.mean_over_cycles(t, y, y)
        with self.assertRaisesRegex(ValueError, "at least three whole cycles"):
            measure.growth_rate(t, y)

    def test_drive_power(self):
        i_rms = 60e-6 / math.sqrt(2.0)
        self.assertTrue(
            fx.within(measure.drive_power(i_rms, fx.R_M), 0.5 * (60e-6) ** 2 * fx.R_M, 1e-12)
        )


# Touches from below and above, real changes through two exact-level
# samples, and exact-level samples at an unbracketed endpoint.
PLATEAU_TRACE = [1, 0, 1, 1, 0, 1, 1, 2, 1, 1, 2, 1, 1, 0, 1, 1, 2, 1]


class ClockTests(unittest.TestCase):
    def test_threshold_touches_do_not_create_clock_edges(self):
        for y in ([0, 1, 0, 0, 0, 1, 0, 0, 0], [0, 1, 1, 0, 0, 1, 1, 0, 0]):
            with self.subTest(y=y):
                t = list(range(len(y)))
                self.assertEqual(measure.crossings(t, y, 1), [])
                self.assertEqual(measure.crossings(t, y, 1, rising=False), [])
                with self.assertRaisesRegex(ValueError, "two rising crossings"):
                    measure.clock_frequency(t, y, 2)
                with self.assertRaisesRegex(ValueError, "one whole clock cycle"):
                    measure.clock_duty(t, y, 2)

    def test_threshold_plateaus_cross_only_with_opposite_signs(self):
        y = PLATEAU_TRACE
        t = list(range(len(y)))
        self.assertEqual(measure.crossings(t, y, 1), [5, 14])
        self.assertEqual(measure.crossings(t, y, 1, rising=False), [11])
        self.assertAlmostEqual(measure.clock_frequency(t, y, 2), 1 / 9)
        self.assertAlmostEqual(measure.clock_duty(t, y, 2), 6 / 9)

    def test_clock_edges_are_the_two_direction_lists_from_one_scan(self):
        y = PLATEAU_TRACE
        t = list(range(len(y)))
        with patch.object(measure, "_crossing_points", wraps=measure._crossing_points) as scan:
            self.assertEqual(measure.clock_edges(t, y, 2), ([5, 14], [11]))
        self.assertEqual(scan.call_count, 1)

    def test_clock_edges_match_the_direction_filters_on_every_short_trace(self):
        # Every trace of up to eight samples taken below, at or above the level.
        for length in range(9):
            for samples in itertools.product((0, 1, 2), repeat=length):
                t, y = list(range(length)), list(samples)
                self.assertEqual(
                    measure.clock_edges(t, y, 2),
                    (measure.crossings(t, y, 1), measure.crossings(t, y, 1, rising=False)),
                    samples,
                )

    def test_frequency_and_duty_from_interpolated_crossings(self):
        reference = 0.25
        duty = math.acos(reference) / math.pi
        t, y = clocked_sine(1.0, reference, fx.V_DD, fx.F_L)
        self.assertTrue(fx.within(measure.clock_frequency(t, y, fx.V_DD), fx.F_L, TOL))
        self.assertTrue(fx.within(measure.clock_duty(t, y, fx.V_DD), duty, TOL))

    def test_duty_reads_rises_and_falls_from_one_scan(self):
        t, y = clocked_sine(1.0, 0.25, fx.V_DD, fx.F_L)
        duty = math.acos(0.25) / math.pi
        windows = ({}, {"t_start": 10 / fx.F_L}, {"t_end": 30 / fx.F_L},
                   {"t_start": 10 / fx.F_L, "t_end": 30 / fx.F_L})
        with patch.object(measure, "_crossing_points", wraps=measure._crossing_points) as scan:
            duties = [measure.clock_duty(t, y, fx.V_DD, **window) for window in windows]
        self.assertEqual(scan.call_count, len(windows))
        for value in duties:
            self.assertTrue(fx.within(value, duty, TOL), value)

    def test_symmetric_input_gives_half_duty(self):
        t, y = clocked_sine(1.0, 0.0, fx.V_DD, fx.F_L)
        self.assertTrue(fx.within(measure.clock_duty(t, y, fx.V_DD), 0.5, TOL))

    def test_phase_of_the_grid_does_not_matter(self):
        t, y = clocked_sine(1.0, 0.25, fx.V_DD, fx.F_L, per_cycle=397)
        shifted_t = [ti + 0.137e-9 for ti in t]
        self.assertTrue(
            fx.within(measure.clock_duty(shifted_t, y, fx.V_DD), math.acos(0.25) / math.pi, TOL)
        )


class SweepTests(unittest.TestCase):
    def test_negative_resistance_and_c_eff_from_a_vittoz_sweep(self):
        stage = bvd.PierceStage(fx.NOMINAL * fx.GM_CRIT, fx.C_1, fx.C_2)
        f, z = sweep(lambda f: stage.impedance(1j * bvd.TAU * f), 0.9 * fx.F_S, 1.1 * fx.F_S, 201)
        w = bvd.TAU * f[100]
        self.assertTrue(
            fx.within(measure.neg_resistance(z[100]), stage.g_m / (w * w * fx.C_1 * fx.C_2), 1e-6)
        )
        self.assertTrue(fx.within(measure.c_eff(f[100], z[100]), fx.C_LOAD, 1e-6))
        self.assertEqual(measure.peak_neg_resistance(f, z), (f[0], measure.neg_resistance(z[0])))

    def test_reactance_touches_are_not_resonances(self):
        for reactance in ([1, 0, 1], [-1, 0, 0, -1], [0, 1, 0], [0, 0, 0]):
            with self.subTest(reactance=reactance):
                f = list(range(1, len(reactance) + 1))
                z = [complex(1, x) for x in reactance]
                self.assertEqual(measure.zero_reactance(f, z), [])
                self.assertEqual(measure.resonances(f, z), {})

    def test_reactance_crossings_through_exact_zero_and_plateau(self):
        f = list(range(1, 8))
        z = [3 - 1j, 4 + 0j, 5 + 1j, 6 + 1j, 7 + 0j, 8 + 0j, 9 - 1j]
        self.assertEqual(measure.zero_reactance(f, z), [(2, 4 + 0j), (5, 7 + 0j)])
        self.assertEqual(measure.resonances(f, z), {"series": (2, 4), "parallel": (5, 7)})

    def test_crystal_resonances(self):
        found = measure.resonances(*crystal_sweep(fx.XTAL_PORT))
        x_c0 = 1.0 / (bvd.TAU * fx.XTAL.f_p * fx.C_0)
        self.assertTrue(fx.within(found["series"][0], fx.XTAL.f_s, TOL))
        self.assertTrue(fx.within(found["series"][1], fx.R_M, TOL))
        self.assertTrue(fx.within(found["parallel"][0], fx.XTAL.f_p, TOL))
        self.assertTrue(fx.within(found["parallel"][1], x_c0 * x_c0 / fx.R_M, TOL))

    def test_critical_transconductance_extracted_from_sweeps(self):
        f_l, r_eff, _ = measured_loaded_resonance(fx.XTAL, bvd.PierceStage(1.0, fx.C_1, fx.C_2))
        extracted = r_eff * (bvd.TAU * f_l) ** 2 * fx.C_1 * fx.C_2
        self.assertTrue(fx.within(f_l, fx.F_L, TOL))
        self.assertTrue(fx.within(extracted, fx.GM_CRIT, TOL), (extracted, fx.GM_CRIT))
        self.assertTrue(fx.within(extracted, bvd.gm_crit_exact(fx.XTAL, fx.stage(1.0)), TOL))


class SwingTests(unittest.TestCase):
    def test_clipping_fraction_for_linear_segments(self):
        for y, expected in (
            ([-2, 2], 0.5),
            ([2, -2], 0.5),
            ([-2, 0], 0.5),
            ([0, 2], 0.5),
            ([-3, -2], 1.0),
            ([1, 1], 0.0),
            ([2, 2], 1.0),
            ([-1, 1], 0.0),
        ):
            with self.subTest(y=y):
                self.assertAlmostEqual(measure.outside_fraction([0, 1], y, -1, 1), expected)

    def test_swing_limit_for_ramps_through_both_limits(self):
        for y in ([-2, 2], [2, -2]):
            with self.subTest(y=y):
                fraction = measure.outside_fraction([0, 1], y, -1, 1)
                self.assertLessEqual(fraction, 0.6)
                self.assertGreater(fraction, 0.4)


class PlantedNegativeControls(unittest.TestCase):
    """Each fault through the same extractors, expecting the extracted value
    to fail its limit."""

    def startup_margin(self, margin: float, xtal: bvd.Bvd) -> float:
        """``R_neg / R_eff`` at the loaded resonance."""
        stage = bvd.PierceStage(margin * fx.GM_CRIT, fx.C_1, fx.C_2)
        _, r_eff, r_neg = measured_loaded_resonance(xtal, stage)
        return r_neg / r_eff

    def growth_rate(self, margin: float, xtal: bvd.Bvd) -> float:
        """The fitted growth rate of the synthetic start-up."""
        sigma = fx.sigma_ref(margin, xtal)
        t, y = growing_sine(sigma, fx.F_L, cycles=800 if sigma > 0 else 1000)
        return measure.growth_rate(t, y, t_start=t[-1] * 0.05)

    def test_nominal_point_passes(self):
        self.assertGreaterEqual(self.startup_margin(fx.NOMINAL, fx.XTAL), 3.0)
        self.assertGreater(self.growth_rate(fx.NOMINAL, fx.XTAL), 0.0)

    def test_under_critical_gain_is_rejected(self):
        self.assertLess(self.startup_margin(fx.UNDER_GAIN, fx.XTAL), 3.0)
        self.assertLessEqual(self.growth_rate(fx.UNDER_GAIN, fx.XTAL), 0.0)

    def test_excessive_esr_is_rejected(self):
        high = bvd.Bvd(HIGH_ESR * fx.R_M, fx.L_M, fx.C_M, fx.C_0, r_p=fx.XTAL_PORT.r_p)
        self.assertLess(self.startup_margin(fx.NOMINAL, high), 3.0)
        self.assertLessEqual(self.growth_rate(fx.NOMINAL, high), 0.0)

    def test_over_drive_fails_drive_level_and_swing(self):
        for margin, clipped in ((fx.NOMINAL, False), (fx.OVER_DRIVE, True)):
            swing = 4.0 / math.pi * fx.V_LIN * margin
            t, i_m = growing_sine(0.0, fx.F_L, cycles=20, amplitude=fx.i_peak(margin), phase=0.0)
            p_xtal = measure.drive_power(measure.rms_over_cycles(t, i_m), fx.R_M)
            t, v_in = growing_sine(0.0, fx.F_L, cycles=20, amplitude=swing, phase=0.0)
            outside = measure.outside_fraction(t, v_in, -fx.V_WIN, fx.V_WIN)
            self.assertEqual(p_xtal <= fx.P_MAX, not clipped)
            self.assertEqual(outside <= 0.0, not clipped)

    def test_duty_window(self):
        duty = measure.clock_duty(*clocked_sine(1.0, 0.0, fx.V_DD, fx.F_L), fx.V_DD)
        self.assertTrue(0.45 <= duty <= 0.55, duty)
        duty = measure.clock_duty(*clocked_sine(1.0, -0.25, fx.V_DD, fx.F_L), fx.V_DD)
        self.assertFalse(0.45 <= duty <= 0.55, duty)


if __name__ == "__main__":
    unittest.main()
