"""Noise measurement flow (sim/harness/noise.py): the planted controls of the
pinned specification draft must come out at their known answers, and each row
check must reject the control it was designed to reject."""
import cmath
import csv
import hashlib
import importlib.util
import inspect
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from statistics import stdev
from unittest.mock import patch

import _fixture as fx  # noqa: F401  (puts sim/ on sys.path)
from harness import dut, noise, spice


def _edge_points(f0: float, shifts: list[float], vdd: float) -> tuple[list[float], list[float]]:
    """Breakpoints of the trapezoidal clock. The input is piecewise linear, so
    interpolating and filtering these points is exact, with no sampling grid."""
    period = 1.0 / f0
    t: list[float] = []
    y: list[float] = []
    level = 0.0
    for k, shift in enumerate(shifts):
        for at, direction in ((k * period + shift, 1.0), (k * period + shift + period / 2.0, -1.0)):
            t.append(at)
            y.append(level)
            level += direction * vdd
            t.append(at + 0.4e-9)
            y.append(level)
    return t, y


def _square_wave(f0: float, shifts: list[float], vdd: float, h: float,
                 ramp: float = 0.4e-9) -> tuple[list[float], list[float]]:
    """Trapezoidal clock whose k-th rising edge is at ``k / f0 + shifts[k]``.
    The ramps are linear, so interpolating the half-supply crossing is exact.
    Edge shifts of +A and -A on alternate edges make the periods alternate by
    2A about the mean; A = 10 ps is the specification's planted record."""
    period = 1.0 / f0
    points: list[tuple[float, float]] = [(0.0, 0.0)]
    level = 0.0
    for k, shift in enumerate(shifts):
        for at, direction in ((k * period + shift, 1.0), (k * period + shift + period / 2.0, -1.0)):
            points.append((at, level))
            level += direction * vdd
            points.append((at + ramp, level))
    t: list[float] = []
    y: list[float] = []
    i = 0
    time = 0.0
    while time < points[-1][0]:
        while i + 2 < len(points) and points[i + 1][0] <= time:
            i += 1
        t0, v0 = points[i]
        t1, v1 = points[i + 1]
        y.append(v0 if t1 <= t0 else v0 + (v1 - v0) * (time - t0) / (t1 - t0))
        t.append(time)
        time += h
    return t, y


def export_floor(ramp: float, per_cycle: int) -> tuple[float, float]:
    """Raw and digitally filtered period SDs for section 16's noiseless
    23.9508 MHz trapezoid, exported on a nominal 24 MHz grid. Measure the
    last 10,000 periods in each record, as for the PERIOD-JITTER row."""
    step = dut.FIXTURES["N"].t_cycle / per_cycle
    t, raw = _square_wave(23.9508e6, [0.0] * (noise.JIT_CYCLES + 2), 3.3, step, ramp=ramp)
    filtered = noise.single_pole(t, raw, noise.FILTER_FC)
    raw_edges = noise.rising_crossings(t, raw, 1.65)
    filtered_edges = noise.rising_crossings(t, filtered, 1.65)
    return noise.period_jitter(raw_edges)["rms_ps"], noise.period_jitter(filtered_edges)["rms_ps"]


def _phased_clock(f0: float, s_phi: float, t_end: float, vdd: float, seed: int,
                  per_cycle: int = 40, noiseless: bool = False) -> tuple[list[float], list[float]]:
    """Ideal clock with phase noise whose one-sided PSD is flat at ``s_phi`` up
    to ``f0 / 4`` (a physical record: the phase-noise bandwidth is far below the
    carrier, as it is for a crystal oscillator)."""
    fs = f0 * per_cycle
    n = int(t_end * fs)
    rng = random.Random(seed)
    sigma = 0.0 if noiseless else math.sqrt(s_phi * fs / 2.0)
    dt = 1.0 / fs
    a = math.exp(-2.0 * math.pi * (f0 / 4.0) * dt)
    state = [0.0] * noise.POLES
    t = [i * dt for i in range(n)]
    y = []
    for ti in t:
        v = rng.gauss(0.0, sigma)
        for j in range(noise.POLES):
            state[j] = a * state[j] + (1.0 - a) * (v if j == 0 else state[j - 1])
        y.append(vdd / 2.0 + vdd / 2.0 * math.sin(2.0 * math.pi * f0 * ti + state[-1]))
    return t, y


def _printed(case: unittest.TestCase, cell: str, value: float, where: str = "") -> None:
    """A cell of a recorded table holds ``value`` to half of the last digit it
    prints."""
    mantissa, _, exponent = cell.partition("e")
    places = len(mantissa.partition(".")[2])
    case.assertAlmostEqual(float(cell), value, delta=1.001 * 0.5 * 10.0 ** (int(exponent or 0) - places),
                           msg=f"{where}: {cell} for {value}")


class TrnoiseCalibration(unittest.TestCase):
    def test_roundtrip_and_thermal_psd(self):
        self.assertAlmostEqual(noise.thermal_psd(20.0, 25.0), 3.29312e-19, delta=2e-23)
        na = noise.trnoise_na(noise.thermal_psd(20.0, 25.0), 1e-9)
        self.assertAlmostEqual(noise.trnoise_psd(na, 1e-9), noise.thermal_psd(20.0, 25.0))

    def test_johnson_deck_carries_4ktr(self):
        deck = noise.johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0)
        na = noise.trnoise_na(noise.thermal_psd(1e6, 25.0), 0.5e-9)
        self.assertIn(f"TRNOISE({na!r} 5e-10 0 0)", deck)
        self.assertIn("setseed", deck)

    def test_crystal_lines_add_motional_noise_in_series(self):
        lines = noise.crystal_noise_lines(dut.FIXTURES["N"], 25.0, 1e-9)
        text = "\n".join(lines)
        self.assertIn("Lm xin n1", text)
        self.assertIn("Vnrm n2 nrm DC 0 TRNOISE(", text)
        self.assertIn("Rm nrm xout 20.0", text)
        self.assertNotIn("Rm n2 xout", text)


class VoltagePsd(unittest.TestCase):
    def test_sub_bin_frequency_and_first_bin_share_the_same_power(self):
        t = [i * 1e-10 for i in range(8192)]
        bin_hz = 1e10 / 4096
        y = [math.cos(2 * math.pi * bin_hz * ti) for ti in t]
        psd = noise.voltage_psd(t, y, [1e6, bin_hz], 4096)
        self.assertGreater(psd[bin_hz], 0)
        self.assertEqual(psd[1e6], psd[bin_hz])

    def test_incomplete_segment(self):
        with self.assertRaisesRegex(ValueError, "full segment"):
            noise.voltage_psd([0.0, 1.0], [0.0, 1.0], [0.25], 4)


class NoiseDeckFailures(unittest.TestCase):
    def test_failed_run_cannot_return_an_old_export(self):
        deck = noise.johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "ktc.txt").write_text("old export")
            for code, diagnostic, expected in (
                (1, "", "exit 1"), (0, "Error: transient failed", "transient failed"),
                (0, "", "no new wrdata"),
            ):
                proc = subprocess.CompletedProcess([], code, "", diagnostic)
                with self.subTest(code=code, diagnostic=diagnostic), patch.object(spice.subprocess, "run", return_value=proc):
                    with self.assertRaisesRegex(spice.BenchError, expected) as caught:
                        noise.run_deck(deck, directory, "johnson")
                    self.assertEqual(caught.exception.log, (directory / "johnson.log").read_text())


class MeasurementFilter(unittest.TestCase):
    def test_single_pole_step_response(self):
        h = 0.01e-9
        t = [i * h for i in range(2000)]
        y = [0.0 if x < 1e-9 else 1.0 for x in t]
        out = noise.single_pole(t, y, noise.FILTER_FC)
        tau = 1.0 / (2.0 * math.pi * noise.FILTER_FC)
        self.assertAlmostEqual(out[1500], 1.0 - math.exp(-(t[1500] - 1e-9) / tau), delta=2e-3)
        self.assertAlmostEqual(out[-1], 1.0, delta=1e-6)

    def test_filter_lines_are_ideal_single_pole_at_200mhz(self):
        lines = noise.filter_lines()
        self.assertIn("Ein nin 0 clk 0 1", lines)
        self.assertIn("Eclkf clkf 0 nf 0 1", lines)
        c = float(next(l for l in lines if l.startswith("Cf")).split()[-1])
        self.assertAlmostEqual(1.0 / (2.0 * math.pi * 1.0 * c), noise.FILTER_FC)

    def test_filter_agreement_between_two_filtered_records(self):
        f0 = 24e6
        t, y = _square_wave(f0, [0.0] * 60, 3.3, 0.1e-9)
        same = noise.filter_agreement(t, y, noise.single_pole(t, y, noise.FILTER_FC), 1.65)
        self.assertEqual(same["rms_ps"], 0.0)
        self.assertEqual(same["max_ps"], 0.0)
        self.assertEqual(same["crossings"], 60)
        shifted, ys = _square_wave(f0, [5e-12] * 60, 3.3, 0.1e-9)
        # the deck-filtered clock is 5 ps late against the digital one
        late = noise.filter_agreement(t, y, noise.single_pole(shifted, ys, noise.FILTER_FC), 1.65)
        self.assertAlmostEqual(late["mean_ps"], 5.0, delta=0.1)
        self.assertLess(late["rms_ps"] - abs(late["mean_ps"]), 0.1)
        unavailable = noise.filter_agreement(t, [0.0] * len(t), y, 1.65)
        self.assertEqual(unavailable["crossings"], 0)
        self.assertTrue(math.isnan(unavailable["rms_ps"]))

    def test_filter_agreement_with_clipped_or_missing_crossings(self):
        period = 1.0 / 24e6
        t, raw = _square_wave(24e6, [0.0] * 12, 3.3, 0.1e-9)
        digital = noise.single_pole(t, raw, noise.FILTER_FC)
        late = [digital[0]] * 2 + digital[:-2]
        edges = noise.crossings(t, digital, 1.65)
        end = next(i for i, ti in enumerate(t) if ti > edges[-1] + 0.1e-9)
        self.assertEqual(len(noise.crossings(t[:end], digital[:end], 1.65)), 12)
        self.assertEqual(len(noise.crossings(t[:end], late[:end], 1.65)), 11)
        clipped = noise.filter_agreement(t[:end], raw[:end], late[:end], 1.65)
        missing = [0.0 if edges[5] - period / 4 < ti < edges[5] + 3 * period / 4 else v
                   for ti, v in zip(t, late)]
        self.assertEqual(len(noise.crossings(t, missing, 1.65)), 11)
        interior = noise.filter_agreement(t, raw, missing, 1.65)
        for agreement in (clipped, interior):
            self.assertEqual(agreement["crossings"], 11)
            self.assertAlmostEqual(agreement["rms_ps"], 200.0, delta=0.1)
            self.assertAlmostEqual(agreement["mean_ps"], 200.0, delta=0.1)
            self.assertAlmostEqual(agreement["max_ps"], 200.0, delta=0.1)
        # Crossings measured beforehand give the same agreement, and it
        # needs all of them: a window of the list leaves the rest unmatched.
        measured = noise.crossings(t, missing, 1.65)
        self.assertEqual(noise.edge_filter_agreement(t, raw, measured, 1.65), interior)
        self.assertEqual(noise.edge_filter_agreement(t, raw, measured[-4:], 1.65)["crossings"], 4)

        # A half-cycle displacement cannot establish a same-cycle match.
        inverted = [3.3 - v for v in digital]
        ambiguous = noise.filter_agreement(t, raw, inverted, 1.65)
        self.assertEqual(ambiguous["crossings"], 0)
        self.assertTrue(math.isnan(ambiguous["mean_ps"]))

    def test_period_wander_views(self):
        f0 = 24e6
        t, y = _edge_points(f0, [10e-12 * (1 if k % 2 == 0 else -1) for k in range(10003)], 3.3)
        edges = noise.crossings(t, y, 1.65, rising=True)
        wander = noise.period_wander(edges)
        # the n - 1 sample standard deviation of an exactly alternating record
        self.assertAlmostEqual(wander["rms_ps"], 20.0, delta=0.5)
        self.assertAlmostEqual(wander["adjacent_difference_rms_ps"], 40.0, delta=0.5)
        self.assertEqual(len(wander["block_sd_ps"]), 20)
        self.assertAlmostEqual(wander["block_sd_ps"][0], 20.0, delta=0.5)
        self.assertAlmostEqual(wander["block_mean_ps"][0], 1e12 / f0, delta=1e-6)
        # a slow departure: large about the mean, small between adjacent periods
        period = 1.0 / f0
        edges = [k * period + 2e-9 * math.sin(2.0 * math.pi * k / 700.0) for k in range(10001)]
        slow = noise.period_wander(edges)
        self.assertAlmostEqual(slow["rms_ps"], 2000.0 * 2.0 * math.pi / 700.0 / math.sqrt(2.0), delta=0.05)
        self.assertLess(slow["adjacent_difference_rms_ps"], 0.2)
        self.assertGreater(max(slow["block_mean_ps"]) - min(slow["block_mean_ps"]), 10.0)
        with self.assertRaises(ValueError):
            noise.period_wander(edges, block=1)

    def test_period_wander_adjacent_difference_includes_drift(self):
        period = 1.0 / 24e6
        edges = [k * period + k * (k - 1) / 2 * 1e-12 for k in range(1001)]
        wander = noise.period_wander(edges)
        self.assertAlmostEqual(wander["adjacent_difference_rms_ps"], 1.0, delta=1e-8)
        self.assertAlmostEqual(wander["rms_ps"], noise.period_jitter(edges)["rms_ps"])
        self.assertAlmostEqual(wander["block_sd_ps"][0], noise.period_jitter(edges[:501])["rms_ps"])
        # Two periods suffice for a single adjacent difference.
        self.assertAlmostEqual(noise.period_wander(edges[:3])["adjacent_difference_rms_ps"], 1.0, delta=1e-8)
        self.assertTrue(math.isnan(noise.period_wander(edges[:2])["adjacent_difference_rms_ps"]))

    def test_export_step_bounds_the_floor_of_the_digital_filter(self):
        """The same noiseless trapezoid, exported at 40 and 100 samples per
        nominal cycle, exhibits the period wander recorded in section 16."""
        _, coarse = export_floor(0.4e-9, 40)
        _, fine = export_floor(0.4e-9, 100)
        self.assertAlmostEqual(coarse, 101.84, delta=0.01)
        self.assertAlmostEqual(fine, 21.10, delta=0.01)


class PeriodJitterControls(unittest.TestCase):
    NOISY = "Vn n1 0 DC 0 TRNOISE(1e-3 1e-9 0 0)"

    def measure(self, amplitude: float, count: int = noise.CROSSINGS, deck: str = NOISY) -> dict:
        f0 = 24e6
        shifts = [amplitude / 2.0 * (1 if k % 2 == 0 else -1) for k in range(count + 2)]
        t, y = _edge_points(f0, shifts, 3.3)
        return noise.jitter_row(t, noise.single_pole(t, y, noise.FILTER_FC), deck, 1.65)

    def test_alternating_twenty_ps_record_fails(self):
        result = self.measure(20e-12)
        self.assertEqual(result["periods"], 10_000)
        self.assertAlmostEqual(result["rms_ps"], 20.0, delta=0.5)
        self.assertEqual(result["status"], "fail")

    def test_two_ps_record_passes_with_full_period_count(self):
        result = self.measure(2e-12)
        self.assertEqual(result["periods"], 10_000)
        self.assertAlmostEqual(result["rms_ps"], 2.0, delta=0.2)
        self.assertEqual(result["status"], "pass")

    def test_noiseless_record_is_incomplete(self):
        result = self.measure(0.0)
        self.assertLess(result["rms_ps"], noise.NOISELESS_PS)
        self.assertEqual(result["status"], "incomplete")

    def test_noiseless_off_grid_clock_is_incomplete(self):
        """Interpolation error alone gives a nonzero RMS on a pure periodic clock;
        a run without a noise source must not pass on it."""
        f0, fs = 24.001e6, 2.4e9
        n = int(10_100 / f0 * fs)
        t = [i / fs for i in range(n)]
        y = [1.65 + 1.65 * math.sin(2.0 * math.pi * f0 * x) for x in t]
        filtered = noise.single_pole(t, y, noise.FILTER_FC)
        quiet = noise.jitter_row(t, filtered, "Vclk clk 0 SIN(1.65 1.65 24.001e6)", 1.65)
        self.assertFalse(quiet["noise_enabled"])
        self.assertEqual(quiet["status"], "incomplete")
        fixture = dut.FIXTURES["N"]
        for source in noise.SOURCES:
            for dangling in (True, False):
                with self.subTest(source=source, dangling=dangling):
                    deck = noise.dut_settling_deck(
                        dut.NOMINAL, fixture, dut.load_dut(), noise.RING_EN_FALL_S, 60.03e-6, [],
                        nt=4e-9, source=source, dangling=dangling)
                    row = noise.jitter_row(t, filtered, deck, 1.65)
                    self.assertEqual(row["periods"], 10_000)
                    self.assertGreater(row["rms_ps"], noise.NOISELESS_PS)
                    self.assertLess(row["rms_ps"], 10.0)
                    self.assertEqual(row["noise_enabled"], not dangling)
                    self.assertEqual(row["status"], "incomplete")

    def test_short_record_is_incomplete(self):
        result = self.measure(2e-12, count=1000)
        self.assertEqual(result["periods"], 1001)
        self.assertAlmostEqual(result["rms_ps"], 2.0, delta=0.2)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(noise.check_period_jitter(2.0, 10_000, True), "pass")
        self.assertEqual(noise.check_period_jitter(2.0, 10_000, False), "incomplete")

    def test_records_without_two_periods_are_incomplete(self):
        for crossings in range(3):
            t, y = _edge_points(24e6, [0.0] * crossings, 3.3)
            row = noise.jitter_row(t, y, self.NOISY, 1.65)
            self.assertEqual(row["periods"], max(0, crossings - 1))
            self.assertTrue(math.isnan(row["rms_ps"]))
            self.assertEqual(row["status"], "incomplete")

    def test_row_of_measured_crossings_is_the_waveform_row(self):
        shifts = [1e-12 * (1 if k % 2 == 0 else -1) for k in range(noise.CROSSINGS + 40)]
        t, y = _edge_points(24e6, shifts, 3.3)
        filtered = noise.single_pole(t, y, noise.FILTER_FC)
        edges = noise.crossings(t, filtered, 1.65)
        self.assertEqual(len(edges), noise.CROSSINGS + 40)
        row = noise.jitter_row(t, filtered, self.NOISY, 1.65)
        self.assertEqual(row["periods"], noise.CROSSINGS - 1)
        self.assertEqual(row["status"], "pass")
        # The row reads the last 10,001 of a longer list, or a list cut to them.
        self.assertEqual(noise.edge_jitter_row(edges, self.NOISY), row)
        self.assertEqual(noise.edge_jitter_row(edges[-noise.CROSSINGS:], self.NOISY), row)
        # The excitation and period-count checks are the waveform row's.
        quiet = noise.edge_jitter_row(edges, "V1 a 0 SIN(0 1 1e6)")
        self.assertFalse(quiet["noise_enabled"])
        self.assertEqual(quiet["status"], "incomplete")
        short = noise.edge_jitter_row(edges[-noise.CROSSINGS + 1:], self.NOISY)
        self.assertEqual(short["periods"], noise.CROSSINGS - 2)
        self.assertEqual(short["status"], "incomplete")
        self.assertEqual(noise.edge_jitter_row(edges, self.NOISY, limit=1.0)["status"], "fail")

    def test_noise_enabled_reads_the_deck(self):
        self.assertTrue(noise.noise_enabled(noise.johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0)))
        self.assertFalse(noise.noise_enabled("Vn n1 0 DC 0 TRNOISE(0 1e-9 0 0)\nV1 a 0 1"))
        self.assertTrue(noise.noise_enabled(
            "Ifl d 0 TRNOISE(0.0 4e-08 0.95 4.5e-08)\n.control\nunset notrnoise\ntran 1n 1u\n.endc"))
        self.assertFalse(noise.noise_enabled(
            "Ifl d 0 TRNOISE(0.0 4e-08 0.95 0)\n.control\ntran 1n 1u\n.endc"))
        self.assertFalse(noise.noise_enabled("V1 a 0 SIN(0 1 1e6)"))
        self.assertFalse(noise.noise_enabled("* Vn n1 0 DC 0 TRNOISE(1e-3 1e-9 0 0)"))
        disabled = self.NOISY + "\n.control\nset numdgt=10 notrnoise\ntran 1n 1u\n.endc"
        self.assertFalse(noise.noise_enabled(disabled))
        self.assertTrue(noise.noise_enabled(disabled.replace("tran", "unset notrnoise\ntran")))
        self.assertFalse(noise.noise_enabled(disabled.replace(".endc", "unset notrnoise\n.endc")))

    def test_noise_amplitudes_with_spice_suffixes(self):
        for token, enabled in (("1m", True), (".25uV", True), ("2MEG", True), ("0m", False)):
            with self.subTest(token=token):
                self.assertEqual(noise.noise_enabled(self.NOISY.replace("1e-3", token)), enabled)

    def test_notrnoise_applies_individually_in_a_mixed_deck(self):
        held_rc = noise.dangling_noise_lines(1e-3, 4e-9, "held")
        johnson = noise.johnson_deck(1e5, 1e-12, 5e-9, 100e-6, 25.0)
        mixed = johnson.replace(".control", "\n".join([*held_rc, ".control"]))
        mixed = mixed.replace("unset notrnoise", "set notrnoise")
        self.assertFalse(noise.noise_enabled(mixed))
        self.assertTrue(noise.noise_enabled(mixed.replace("set notrnoise", "unset notrnoise")))
        connected = johnson.replace("Vn n1 0", "Vn n1 nk").replace("unset notrnoise", "set notrnoise")
        connected = connected.replace(".control", held_rc[0].replace("Bnrc nrc 0", "Bwn nk 0") + "\n.control")
        self.assertTrue(noise.noise_enabled(connected))

    def test_missing_crossings_is_an_error(self):
        with self.assertRaises(ValueError):
            noise.rising_crossings([0.0, 1.0], [0.0, 1.0], 0.5, 10)

    def test_filter_then_crossings_on_twenty_ps_record(self):
        f0 = 24e6
        shifts = [10e-12 * (1 if k % 2 == 0 else -1) for k in range(1003)]
        t, y = _square_wave(f0, shifts, 3.3, 0.05e-9)
        filtered = noise.single_pole(t, y, noise.FILTER_FC)
        result = noise.period_jitter(noise.rising_crossings(t, filtered, 1.65, 1001))
        self.assertAlmostEqual(result["rms_ps"], 20.0, delta=1.0)


class PhaseNoiseControls(unittest.TestCase):
    def test_planted_sphi_2e12_gives_minus_120_dbc_and_fails(self):
        # Average more independent segments for the single-frequency white PSD.
        t, y = _phased_clock(1e6, 2e-12, 128e-3, 3.3, seed=7)
        result = noise.phase_noise(t, y, 1.65)
        self.assertTrue(result["qualified"], result)
        self.assertGreaterEqual(result["spectra"], 80)
        self.assertEqual(result["bins"], 1)
        self.assertLessEqual(result["enbw_hz"], 1e3 + 1e-6)
        self.assertAlmostEqual(result["carrier_hz"], 1e6, delta=20.0)
        self.assertAlmostEqual(result["l_dbc_hz"], -120.0, delta=1.5)
        self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"], enabled=True), "fail")

    def test_noiseless_clock_is_incomplete(self):
        t, y = _phased_clock(1e6, 0.0, 31e-3, 3.3, seed=7, noiseless=True)
        result = noise.phase_noise(t, y, 1.65)
        self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"], enabled=True), "incomplete")

    def test_short_record_stays_incomplete(self):
        t, y = _phased_clock(1e6, 2e-12, 3e-3, 3.3, seed=7)
        result = noise.phase_noise(t, y, 1.65)
        self.assertFalse(result["qualified"])
        self.assertLess(result["spectra"], 20)
        self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"], enabled=True), "incomplete")

    def test_passing_level_passes(self):
        self.assertEqual(noise.check_phase_noise(-135.0, True, enabled=True), "pass")
        self.assertEqual(noise.check_phase_noise(-125.0, True, enabled=True), "fail")
        self.assertEqual(noise.check_phase_noise(-135.0, False, enabled=True), "incomplete")
        self.assertEqual(noise.check_phase_noise(-135.0, True), "incomplete")

    def test_tone_power_calibrates_bandwidth_at_measurement_offset(self):
        amplitude = 1e-4
        fs = 20e6
        t = [i / fs for i in range(int(32e-3 * fs))]
        y = [1.65 + math.sin(2 * math.pi * 1e6 * x + amplitude * math.sin(2 * math.pi * noise.OFFSET * x))
             for x in t]
        deck = noise.dut_noise_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 4e-9, 32e-3,
                                    source="held")
        result = noise.phase_row(t, y, deck, 1.65)
        measured_enbw = (amplitude ** 2 / 2) / result["s_phi"]
        self.assertTrue(result["spectra_qualified"])
        self.assertTrue(result["noise_enabled"])
        self.assertEqual(result["status"], "incomplete")
        self.assertGreaterEqual(result["spectra"], 20)
        self.assertLessEqual(measured_enbw, noise.ENBW_MAX)
        self.assertAlmostEqual(measured_enbw, result["enbw_hz"], delta=0.5)

    def test_short_phase_row_without_measurable_carrier(self):
        deck = noise.planted_phase_deck(2e-12, 1e6, 3.3, 96e-9, 32e-3)
        for count in (0, 1, 20, 40):
            with self.subTest(count=count):
                t = [i / 20e6 for i in range(count)]
                y = [1.65 + math.sin(2 * math.pi * 1e6 * x) for x in t]
                row = noise.phase_row(t, y, deck, 1.65)
                self.assertTrue(row["noise_enabled"])
                self.assertFalse(row["spectra_qualified"])
                self.assertTrue(math.isnan(row["carrier_hz"]))
                self.assertTrue(math.isnan(row["s_phi"]))
                self.assertEqual(row["spectra"], 0)
                self.assertEqual(row["status"], "incomplete")

    def test_detuned_carrier_on_fixed_grid_keeps_the_image_out(self):
        """A 20 MS/s grid gives 10 samples per half period only at 1.000 MHz; at
        1.005 MHz the rounded block no longer nulls the -2 f0 mixer image."""
        reference = None
        for f0 in (1.000e6, 1.005e6):
            fs = 20e6
            t = [i / fs for i in range(int(32e-3 * fs))]
            rng = random.Random(11)
            a = math.exp(-2.0 * math.pi * 250e3 / fs)
            state = [0.0] * noise.POLES
            sigma = math.sqrt(2e-12 * fs / 2.0)
            y = []
            for x in t:
                v = rng.gauss(0.0, sigma)
                for j in range(noise.POLES):
                    state[j] = a * state[j] + (1.0 - a) * (v if j == 0 else state[j - 1])
                y.append(1.65 + 1.65 * math.sin(2.0 * math.pi * f0 * x + state[-1]))
            result = noise.phase_noise(t, y, 1.65)
            self.assertTrue(result["qualified"], result)
            if reference is None:
                reference = result["l_dbc_hz"]
            self.assertAlmostEqual(result["l_dbc_hz"], reference, delta=1.5)
        pure = [1.65 + 1.65 * math.sin(2.0 * math.pi * 1.005e6 * x) for x in t]
        clean = noise.phase_noise(t, pure, 1.65)
        self.assertEqual(noise.check_phase_noise(clean["l_dbc_hz"], clean["qualified"], enabled=True), "incomplete")

    def test_detuned_harmonics_do_not_fold_to_measurement_offset(self):
        # 4*f0 aliases to 10 kHz at the rounded 2 MHz block rate. Keep the
        # fundamental and planted phase sequence identical in both records.
        fs, f0 = 20e6, 1.0025e6
        t = [i / fs for i in range(int(128e-3 * fs))]
        rng = random.Random(11)
        a = math.exp(-2.0 * math.pi * 250e3 / fs)
        state = [0.0] * noise.POLES
        theta = []
        for x in t:
            v = rng.gauss(0.0, math.sqrt(2e-14 * fs / 2.0))
            for j in range(noise.POLES):
                state[j] = a * state[j] + (1.0 - a) * (v if j == 0 else state[j - 1])
            theta.append(2.0 * math.pi * f0 * x + state[-1])
        reference = None
        for third, fifth in ((0.0, 0.0), (0.1, 0.0), (0.1, 0.03)):
            y = [1.65 + math.sin(p) + third * math.sin(3.0 * p) + fifth * math.sin(5.0 * p)
                 for p in theta]
            result = noise.phase_noise(t, y, 1.65)
            self.assertTrue(result["qualified"], result)
            self.assertAlmostEqual(result["l_dbc_hz"], -140.0, delta=1.5)
            self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"], enabled=True), "pass")
            if reference is None:
                reference = result["l_dbc_hz"]
            self.assertAlmostEqual(result["l_dbc_hz"], reference, delta=1.0)
        pure = [1.65 + math.sin(p) + 0.1 * math.sin(3.0 * p) + 0.03 * math.sin(5.0 * p)
                for p in (2.0 * math.pi * f0 * x for x in t)]
        clean = noise.phase_noise(t, pure, 1.65)
        self.assertTrue(clean["qualified"])
        self.assertEqual(noise.check_phase_noise(clean["l_dbc_hz"], clean["qualified"], enabled=True), "incomplete")

    def test_irregular_grid_is_rejected(self):
        fs = 20e6
        t = [i / fs + 0.1e-9 * math.sin(2.0 * math.pi * 10e3 * i / fs) for i in range(2000)]
        y = [math.sin(2.0 * math.pi * 1e6 * x) for x in t]
        with self.assertRaisesRegex(ValueError, "uniform"):
            noise.phase_noise(t, y, 0.0)
        with self.assertRaisesRegex(ValueError, "uniform"):
            noise.voltage_psd(t, y, [1e6], 64)

    def test_planted_phase_deck_exports_on_the_step_grid(self):
        deck = noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 32e-3)
        self.assertIn(".options interp", deck)

    def test_shifted_planted_phase_uses_the_requested_realization(self):
        deck = noise.planted_phase_deck(2e-12, 24e6, 3.3, 1.25e-9, 34e-3,
                                        source="held", stream=3, shift=4_000_012)
        self.assertIn(noise.held_noise_expression(1.25e-9, 3, 4_000_012), deck)
        with self.assertRaisesRegex(ValueError, "shift"):
            noise.planted_phase_deck(2e-12, 24e6, 3.3, 1.25e-9, 34e-3, shift=1)

    def test_planted_phase_deck_amplitude(self):
        deck = noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 32e-3)
        na = math.sqrt(2e-12 / (2.0 * 4e-9))
        self.assertIn(f"TRNOISE({na!r} 4e-09 0 0)", deck)
        self.assertIn("sin(2*pi*24000000.0*time + V(np4))", deck)
        c = float(next(line for line in deck.splitlines() if line.startswith("Cpn0 ")).split()[-1])
        self.assertAlmostEqual(1.0 / (2.0 * math.pi * c), 24e6 / 4.0)


class DutNoiseDeck(unittest.TestCase):
    def test_deck_holds_en_adds_noise_and_filter(self):
        deck = noise.dut_noise_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 0.7e-9, 1.3e-3)
        self.assertIn("VDD vdd 0 {vdd_val}", deck)
        self.assertIn("PWL(0 0 1e-08 {vdd_val} 0.0013 {vdd_val})", deck)
        self.assertIn("Cload clk 0 5e-14", deck)
        self.assertIn("Vnrm n2 nrm DC 0 TRNOISE(", deck)
        self.assertIn("Eclkf clkf 0 nf 0 1", deck)
        self.assertIn('.lib "' + dut.PDK_LIB + '/sm141064.ngspice" typical', deck)
        self.assertIn("linearize v(clk) v(clkf)\nwrdata clk.txt v(clk) v(clkf)", deck)
        self.assertNotIn("pss", deck)
        step = dut.FIXTURES["N"].t_cycle / noise.EXPORT_PER_CYCLE
        self.assertIn(f"tran {step!r} 0.0013 0 {step!r}", deck)
        digital = noise.dut_noise_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 2.5e-9, 1.3e-3,
                                       source="held", jitter_filter="digital")
        self.assertIn("jitter_filter=digital", digital)
        self.assertNotIn("clkf", digital)
        self.assertIn("linearize v(clk)\nwrdata clk.txt v(clk)", digital)
        self.assertIn("Bnrm n2 nrm V = ", digital)
        with self.assertRaisesRegex(ValueError, "unknown measurement filter"):
            noise.dut_noise_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 0.7e-9, 1.3e-3, jitter_filter="analog")

    def test_dut_decks_reject_solver_steps_larger_than_the_export_step(self):
        fixture = dut.FIXTURES["N"]
        lines = dut.load_dut()
        with self.assertRaisesRegex(ValueError, "maximum timestep.*export step"):
            noise.dut_noise_deck(dut.NOMINAL, fixture, lines, 0.7e-9, 1.3e-3, tmax_per_cycle=40)
        with self.assertRaisesRegex(ValueError, "maximum timestep.*export step"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 12e-3, 12.12e-3, [], tmax_per_cycle=20)

    def test_device_noise_deck_loads_pinned_section(self):
        deck = noise.device_noise_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0)
        self.assertIn("M1 d g 0 0 nfet_03v3 w=8e-05 l=5e-07", deck)
        self.assertIn("Hs out 0 Vd 1", deck)
        self.assertIn("noise v(out) vd dec 4 1e2 1e7 1", deck)
        self.assertIn("wrdata devn.txt onoise_spectrum onoise.m1.id onoise.m1.1overf", deck)
        self.assertIn(".temp 25.0", deck)

    def test_relative_change(self):
        self.assertAlmostEqual(noise.relative_change(10.0, 9.6), 0.04)
        self.assertLess(noise.relative_change(10.0, 9.6), noise.CONVERGENCE)


class BreakpointCoincidence(unittest.TestCase):
    """This ngspice build aborts a noise-enabled transient when a TRNOISE
    interval boundary meets a PWL breakpoint; the decks refuse such intervals."""

    def test_rule(self):
        for nt in (1e-9, 0.5e-9, 2e-9, 5e-9, 0.2e-9):
            self.assertTrue(noise.coincident_breakpoint(nt, dut.T_RAMP), nt)
        self.assertTrue(noise.coincident_breakpoint(0.2e-9, dut.T_RELEASE))
        self.assertTrue(noise.coincident_breakpoint(1e-9, 1.0))
        for nt in (0.7e-9, 1.5e-9, 0.3e-9, 4e-9):
            self.assertFalse(noise.coincident_breakpoint(nt, dut.T_RAMP), nt)
            self.assertFalse(noise.coincident_breakpoint(nt, dut.T_RELEASE), nt)
        with self.assertRaises(ValueError):
            noise.coincident_breakpoint(0.0, dut.T_RAMP)

    def test_dut_decks_refuse_a_coincident_interval(self):
        lines = dut.load_dut()
        fixture = dut.FIXTURES["N"]
        for nt in (1e-9, 0.5e-9, 2e-9):
            with self.subTest(nt=nt), self.assertRaisesRegex(ValueError, "breakpoint"):
                noise.dut_noise_deck(dut.NOMINAL, fixture, lines, nt, 1.3e-3)
        deck = noise.dut_noise_deck(dut.NOMINAL, fixture, lines, 0.7e-9, 1.3e-3)
        self.assertTrue(noise.noise_enabled(deck))
        windows = noise.settling_windows(12e-3, 1e-3, fixture)
        with self.assertRaisesRegex(ValueError, "breakpoint"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 12e-3, 12.12e-3, windows, nt=1e-9)
        settling = noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 12.0000005e-3, 12.1200005e-3, windows,
                                           nt=4e-9, jit_cycles=noise.JIT_CYCLES)
        self.assertTrue(noise.noise_enabled(settling))
        self.assertNotIn("TRNOISE", noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 12e-3, 12.12e-3, windows))

    def test_settling_deck_geometry(self):
        fixture = dut.FIXTURES["N"]
        windows = noise.settling_windows(12e-3, 1e-3, fixture)
        self.assertEqual(len(windows), 12)
        self.assertAlmostEqual(windows[0][1] - windows[0][0], 256 * fixture.t_cycle)
        self.assertAlmostEqual(windows[-1][1], 12e-3)
        deck = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 12e-3, 12.12e-3, windows)
        self.assertIn("PWL(0 0 1e-08 {vdd_val} 0.012 {vdd_val} 0.01200001 0 0.01212 0)", deck)
        self.assertIn("let vd = v(xin,xout)", deck.split("meas tran")[0])
        self.assertIn("meas tran irms_0 RMS im from=", deck)
        self.assertIn("meas tran vmax_11 MAX vd from=0.011989333333333333 to=0.012", deck)
        self.assertIn("let vds = vd[11499200,11520000]", deck)
        self.assertIn("wrdata ss.txt vds ims clks ivs", deck)
        self.assertNotIn("wrdata env.txt", deck)
        self.assertNotIn("clkf", deck)
        with_jitter = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 12.0000005e-3, 12.1200005e-3,
                                              windows, nt=4e-9, tmax_per_cycle=40, jit_cycles=noise.JIT_CYCLES)
        self.assertIn("tran 1.0416666666666667e-09 0.0121200005 0 1.0416666666666667e-09", with_jitter)
        self.assertIn("Eclkf clkf 0 nf 0 1", with_jitter)
        self.assertIn("let clkj = v(clk)[11118000,11520000]", with_jitter)
        self.assertIn("wrdata jit.txt clkj clkfj", with_jitter)
        digital = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 12.0000005e-3, 12.1200005e-3,
                                          windows, nt=2.5e-9, tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES,
                                          source="held", jitter_filter="digital")
        self.assertIn("source=held jitter_filter=digital", digital)
        self.assertNotIn("clkf", digital)
        self.assertNotIn("Eclkf", digital)
        self.assertIn("wrdata jit.txt clkj\nsetscale ts", digital)
        self.assertIn("tran 1.0416666666666667e-09 0.0121200005 0 4.166666666666667e-10", digital)
        with self.assertRaisesRegex(ValueError, "unknown measurement filter"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 12e-3, 12.12e-3, windows,
                                    jit_cycles=noise.JIT_CYCLES, jitter_filter="off")

    def test_settling_deck_slices_the_node_export_onto_the_shared_fine_window(self):
        fixture = dut.FIXTURES["N"]
        t_en_fall = 12.0000005e-3
        windows = noise.settling_windows(t_en_fall, 1e-3, fixture)
        n_en = round(t_en_fall / (fixture.t_cycle / dut.SAMPLES_PER_CYCLE))
        ss = dut.SS_CYCLES * dut.SAMPLES_PER_CYCLE
        nj = n_en - noise.JIT_CYCLES * dut.SAMPLES_PER_CYCLE
        block = dut.fine_window_lines(n_en - ss, n_en)
        deck = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 12.1200005e-3, windows,
                                       nt=4e-9, jit_cycles=noise.JIT_CYCLES, node_vectors=("x1.vtail", "xin"))
        rows = deck.splitlines()
        k = rows.index(block[0])
        self.assertGreater(k, rows.index("let vd = v(xin,xout)"))
        self.assertEqual(rows[k:], [
            *block,
            f"let clkj = v(clk)[{nj},{n_en}]", f"let clkfj = v(clkf)[{nj},{n_en}]", f"let tj = time[{nj},{n_en}]",
            "setscale tj", "wrdata jit.txt clkj clkfj", "setscale ts",
            f"let n_x1_vtail = v(x1.vtail)[{n_en - ss},{n_en}]", f"let n_xin = v(xin)[{n_en - ss},{n_en}]",
            "wrdata nodes.txt n_x1_vtail n_xin", ".endc", ".end",
        ])
        plain = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 12.1200005e-3, windows).splitlines()
        self.assertEqual(plain[plain.index(block[0]):], [*block, ".endc", ".end"])

    def test_settling_deck_export_grid(self):
        # Both the stability and jitter readers use this grid. The settling
        # window needs at least 40 samples per cycle, and interp limits the
        # finest export to the solver's maximum step.
        fixture = dut.FIXTURES["N"]
        t_en_fall, windows = 6e-3, noise.settling_windows(6e-3, 1e-3, fixture)
        coarse = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 6.12e-3, windows,
                                         nt=2.5e-9, tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES, source="held",
                                         jitter_filter="deck")
        self.assertNotIn("jit_per_cycle", coarse)
        n_en = round(t_en_fall / (fixture.t_cycle / 100))
        fine = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 6.12e-3, windows,
                                       nt=2.5e-9, tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES, source="held",
                                       jitter_filter="deck", jit_per_cycle=100)
        self.assertIn(" source=held jit_per_cycle=100\n", fine)
        self.assertIn("tran 4.166666666666667e-10 0.00612 0 4.166666666666667e-10", fine)
        self.assertIn(f"let vds = vd[{n_en - dut.SS_CYCLES * 100},{n_en}]", fine)
        self.assertIn(f"let clkj = v(clk)[{n_en - noise.JIT_CYCLES * 100},{n_en}]", fine)
        self.assertEqual(noise.deck_sources(fine), ())
        self.assertEqual(noise._row_excitation(fine), (True, False))
        # The solver's step is the deck's either way: only the export differs.
        self.assertEqual([line for line in coarse.splitlines() if line.startswith("tran ")][0].split()[2:],
                         [line for line in fine.splitlines() if line.startswith("tran ")][0].split()[2:])
        with self.assertRaisesRegex(ValueError, "maximum timestep.*export step"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 6.12e-3, windows,
                                    nt=2.5e-9, tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES, source="held",
                                    jit_per_cycle=200)
        with self.assertRaisesRegex(ValueError, "export grid of its own"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 6.12e-3, windows,
                                    tmax_per_cycle=100, jit_per_cycle=100)
        for samples in (-5, 0, 1, 39):
            with self.subTest(samples=samples), self.assertRaisesRegex(ValueError, "at least 40"):
                noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 6.12e-3, windows,
                                        tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES, jit_per_cycle=samples)
        minimum = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), t_en_fall, 6.12e-3, windows,
                                          nt=2.5e-9, tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES, source="held",
                                          jit_per_cycle=40)
        self.assertEqual(minimum.replace(" jit_per_cycle=40", ""), coarse)

    def test_settling_result_reads_the_run_back(self):
        fixture = dut.FIXTURES["N"]
        f0 = 1.0 / (fixture.t_cycle * (1.0 - 2050e-6))
        n = 560 * dut.SAMPLES_PER_CYCLE
        h = fixture.t_cycle / dut.SAMPLES_PER_CYCLE
        t = [i * h for i in range(n)]
        im = [2.7e-3 * math.sin(2 * math.pi * f0 * x) for x in t]
        vd = [2.3 * math.sin(2 * math.pi * f0 * x + 0.3) for x in t]
        clk = [3.3 if math.sin(2 * math.pi * f0 * x + 0.3) > 0.0 else 0.0 for x in t]
        shifts = [209.8e-12 * (1 if k % 2 == 0 else -1) for k in range(noise.JIT_CYCLES + 2)]
        tj, yj = _square_wave(f0, shifts, 3.3, 0.2e-9)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "ss.txt").write_text("".join(f"{a!r} {b!r} {c!r} {d!r} 4.01e-04\n" for a, b, c, d in zip(t, vd, im, clk)))
            (work / "jit.txt").write_text("".join(f"{a!r} {b!r} {b!r}\n" for a, b in zip(tj, yj)))
            log = "vmax_0 = 4.6241e+00 at= 9.9e-04\nvmin_0 = 2.2e-05 at= 9.9e-04\nirms_0 = 2.7283e-03 at= 9.9e-04\n"
            deck = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 8.0000005e-3, 8.1200005e-3,
                                           [(0.989e-3, 1e-3)], nt=4e-9, jit_cycles=noise.JIT_CYCLES,
                                           source="held")
            scanned: list[list[float]] = []
            crossings = noise.crossings

            def scan(t, y, *args, **kwargs):
                scanned.append(y)
                return crossings(t, y, *args, **kwargs)

            with patch.object(noise, "crossings", scan):
                result = noise.settling_result(log, work, deck, dut.NOMINAL, fixture)
            # One crossing scan per waveform: the raw clock, the deck-filtered
            # clock and the digital filter of the raw clock.
            self.assertEqual(len(scanned), 3)
            self.assertEqual(len({id(y) for y in scanned}), 3)
            # the same run exported for the digital filter: the raw clock alone
            (work / "jit.txt").write_text("".join(f"{a!r} {b!r}\n" for a, b in zip(tj, yj)))
            digital_deck = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 8.0000005e-3, 8.1200005e-3,
                                                   [(0.989e-3, 1e-3)], nt=4e-9, jit_cycles=noise.JIT_CYCLES,
                                                   source="held", jitter_filter="digital")
            scanned.clear()
            with patch.object(noise, "crossings", scan):
                digital = noise.settling_result(log, work, digital_deck, dut.NOMINAL, fixture)
            # The raw clock and its digital filter.
            self.assertEqual(len(scanned), 2)
            self.assertEqual(len({id(y) for y in scanned}), 2)

            # Exercise the settling entry point with a full raw record and
            # a short or absent filtered crossing list, and vice versa.
            short_t, full = _edge_points(f0, [0.0] * noise.CROSSINGS, 3.3)
            short = [0.0] * 4 + full[4:]
            flat = [0.0] * len(full)
            for raw, filtered, expected in (
                (full, short, noise.CROSSINGS - 2),
                (full, flat, 0),
                (flat, full, noise.CROSSINGS - 1),
            ):
                with self.subTest(raw_rises=len(noise.crossings(short_t, raw, 1.65)), periods=expected):
                    (work / "jit.txt").write_text("".join(
                        f"{a!r} {b!r} {c!r}\n" for a, b, c in zip(short_t, raw, filtered)
                    ))
                    partial = noise.settling_result(log, work, deck, dut.NOMINAL, fixture)
                    self.assertEqual(partial["jitter"]["periods"], expected)
                    self.assertEqual(partial["jitter"]["status"], "incomplete")
                    self.assertEqual(partial["jitter"]["export_samples"], len(short_t))
                    for field in ("trajectory", "stability", "fine_record", "clock", "motional"):
                        self.assertEqual(partial[field], result[field])
                    if expected == 0 or raw is flat:
                        self.assertEqual(partial["filter_agreement"]["crossings"], 0)
                        self.assertTrue(math.isnan(partial["filter_agreement"]["rms_ps"]))
                    if expected == 0:
                        self.assertTrue(math.isnan(partial["jitter"]["wander"]["rms_ps"]))
                        self.assertEqual(partial["jitter"]["wander"]["block_sd_ps"], [])
                    if raw is flat:
                        self.assertTrue(math.isnan(partial["jitter"]["unfiltered_rms_ps"]))

            # A one-column record can also be too short for the jitter row.
            (work / "jit.txt").write_text("".join(
                f"{a!r} {b!r}\n" for a, b in zip(short_t, short)
            ))
            partial_digital = noise.settling_result(log, work, digital_deck, dut.NOMINAL, fixture)
            self.assertEqual(partial_digital["jitter"]["periods"], noise.CROSSINGS - 2)
            self.assertEqual(partial_digital["jitter"]["status"], "incomplete")
            self.assertNotIn("filter_agreement", partial_digital)
        self.assertEqual(result["trajectory"], [{"window": 0, "vpp": 4.6241 - 2.2e-05, "irms": 2.7283e-03}])
        self.assertEqual(result["fine_record"]["cycles"], 560)
        self.assertTrue(result["noise_enabled"])
        self.assertAlmostEqual(result["clock"]["mean_period_s"], 1.0 / f0, delta=2e-11)
        self.assertAlmostEqual(result["motional"]["irms_a"], 2.7e-3 / math.sqrt(2.0), delta=1e-5)
        jitter = result["jitter"]
        self.assertEqual(jitter["periods"], noise.CROSSINGS - 1)
        self.assertAlmostEqual(jitter["rms_ps"], 419.6, delta=0.2)
        self.assertEqual(jitter["status"], "incomplete")
        self.assertEqual(jitter["export_samples"], len(tj))
        self.assertAlmostEqual(jitter["unfiltered_rms_ps"], 419.6, delta=0.2)
        self.assertAlmostEqual(jitter["wander"]["adjacent_difference_rms_ps"], 2.0 * 419.6, delta=0.5)
        self.assertEqual(len(jitter["wander"]["block_sd_ps"]), 20)
        # the wander is of the periods of the row
        self.assertEqual(jitter["wander"]["rms_ps"], jitter["rms_ps"])
        # here the "deck-filtered" column is the raw record itself: the digital
        # filter only delays it, by the same amount at every edge
        agreement = result["filter_agreement"]
        self.assertEqual(agreement["crossings"], noise.JIT_CYCLES + 2)
        self.assertLess(abs(agreement["rms_ps"] - abs(agreement["mean_ps"])), 0.05)
        self.assertGreater(agreement["max_ps"], 500.0)
        self.assertLess(agreement["max_ps"], 600.0)
        # filtered digitally, the one-column record reads the same planted record
        digital_jitter = digital["jitter"]
        self.assertAlmostEqual(digital_jitter["rms_ps"], 419.6, delta=1.0)
        self.assertAlmostEqual(digital_jitter["unfiltered_rms_ps"], 419.6, delta=0.2)
        self.assertNotIn("filter_agreement", digital)
        self.assertEqual(digital_jitter["status"], "incomplete")


class DeviceNoiseCalibration(unittest.TestCase):
    def test_read_device_noise_squares_the_amplitudes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "devn.txt"
            path.write_text("1.0000000000e+02  2.0e-09  1.0e-09  1.5e-09\n"
                            "head\n1.0000000000e+03  2.0e-10  1.0e-09  1.0e-10\n"
                            "1.0000000000e+04  2.0e-11  1.0e-09  1.0e-11\n")
            psd = noise.read_device_noise(path)
        self.assertEqual(psd["f"], [1e2, 1e3, 1e4])
        for measured, expected in zip(psd["thermal"] + psd["flicker"] + psd["total"],
                                      [1e-18] * 3 + [2.25e-18, 1e-20, 1e-22] + [4e-18]):
            self.assertAlmostEqual(measured, expected, delta=1e-34)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "devn.txt"
            path.write_text("1.0 1 1 1\n")
            with self.assertRaisesRegex(ValueError, "three frequencies"):
                noise.read_device_noise(path)

    def test_fit_flicker_recovers_the_power_law(self):
        freqs = [10e0 ** (2 + k / 4) for k in range(21)]
        psd = [4.587e-16 * f ** -0.95 for f in freqs]
        fit = noise.fit_flicker(freqs, psd)
        self.assertAlmostEqual(fit["a"] / 4.587e-16, 1.0, delta=1e-9)
        self.assertAlmostEqual(fit["alpha"], 0.95, delta=1e-12)
        self.assertLess(fit["log_residual"], 1e-14)
        with self.assertRaises(ValueError):
            noise.fit_flicker(freqs, psd[:-1])
        with self.assertRaises(ValueError):
            noise.fit_flicker(freqs, [0.0] * len(freqs))

    def test_flicker_amplitude_from_the_measured_generator_level(self):
        target = 8.2391e-21
        namp = noise.flicker_namp(target, noise.DEVICE_F_REF, 0.95, 0.22106)
        self.assertAlmostEqual(0.22106 * namp * namp * noise.DEVICE_F_REF ** -0.95, target, delta=1e-30)
        self.assertAlmostEqual(noise.flicker_namp(4.0 * target, noise.DEVICE_F_REF, 0.95, 0.22106),
                               2.0 * namp, delta=1e-25)

    def test_source_decks(self):
        probe = noise.flicker_probe_deck(0.95, 1e-6, 40e-9, 10e-3, 20e-9)
        self.assertIn("Iprobe 0 n TRNOISE(0.0 4e-08 0.95 1e-06)", probe)
        self.assertIn("Rn n 0 1", probe)
        self.assertIn("tran 2e-08 0.01 0 5e-09", probe)
        self.assertTrue(noise.noise_enabled(probe))
        thermal = noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, 0.0, 40e-9)
        self.assertIn("Ind d 0 TRNOISE(1.43e-07 2e-09 0 0)", thermal)
        self.assertNotIn("Ifl", thermal)
        self.assertIn("Vd d 0 {vds_val}", thermal)
        self.assertIn("Hs out 0 Vd 1", thermal)
        self.assertIn("Rf out nf 1", thermal)
        self.assertIn(f"Cf nf 0 {1.0 / (2.0 * math.pi * 1e6)!r}", thermal)
        self.assertIn("wrdata devt.txt v(nf)", thermal)
        both = noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, 4.5e-8, 40e-9)
        self.assertIn("Ifl d 0 TRNOISE(0.0 4e-08 0.95 4.5e-08)", both)
        self.assertIn('.lib "' + dut.PDK_LIB + '/sm141064.ngspice" typical', both)

    def test_generator_band_refers_each_density_to_the_reference_frequency(self):
        fs, f_ref, alpha, namp, k = 1.6e6, 100e3, 0.95, 1e-6, 0.3
        n = 10 * noise.segments_for(f_ref, fs)
        samples = [0.0] * n

        def power_law(t, current, frequencies, n_seg):
            return {f: k * namp**2 * f**-alpha for f in frequencies}

        with tempfile.TemporaryDirectory() as tmp, patch.object(noise, "run_deck"), \
                patch.object(noise, "_sha256"), patch.object(noise, "parse_wrdata", return_value=(samples, [samples])), \
                patch.object(noise, "voltage_psd", side_effect=power_law):
            gain = noise.flicker_gain(alpha, 40e-9, Path(tmp), namp=namp, f_ref=f_ref, tstep=1 / fs)
        for measured, expected in zip(gain["band_hz"], [75e3, 87.5e3, 100e3, 112.5e3, 125e3], strict=True):
            self.assertAlmostEqual(measured, expected)
        self.assertAlmostEqual(gain["k"], k)

    def test_generator_level_needs_ten_segments(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(noise, "run_deck"), \
                patch.object(noise, "parse_wrdata", return_value=([0.0, 1e-9], [[0.0]])):
            with self.assertRaisesRegex(ValueError, "too short"):
                noise.flicker_gain(0.95, 40e-9, Path(tmp), f_ref=100e3)

    def test_sense_response_is_undone(self):
        self.assertAlmostEqual(noise.sense_response(1e3), 1.0, delta=1e-6)
        self.assertAlmostEqual(noise.sense_response(1e6), 2.0)
        self.assertAlmostEqual(noise.sense_response(1e7), 101.0)

    def test_check_frequencies_use_their_own_segment(self):
        self.assertEqual(noise.segments_for(1e4), 250_000)  # 5 ms at 50 MS/s
        self.assertEqual(noise.segments_for(1e5), 25_000)
        self.assertEqual(noise.segments_for(1e5, bin_index=noise.DEVICE_TRNOISE_BIN), 4_000)
        self.assertEqual(noise.segments_for(1e7), 250)
        self.assertEqual(noise.segments_for(1e11), 16)

    def test_thermal_calibration_keeps_the_aliased_point_out_of_the_gate(self):
        ac = {"f": [1e5, 1e6, 1e7], "thermal": [1e-21] * 3, "flicker": [1e-20, 1e-21, 1e-22]}
        white = {1e5: 1.05e-21, 1e6: 1.1e-21, 1e7: 2e-21}
        total = {1e5: 1.1e-20, 1e6: 2e-21, 1e7: 1.1e-21}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(noise, "run_deck", return_value=(Path(tmp) / "devac.sp", "")), \
                patch.object(noise, "_sha256"), patch.object(noise, "read_device_noise", return_value=ac), \
                patch.object(noise, "flicker_gain", return_value={"k": 1.0}), \
                patch.object(noise, "measure_device_transient", side_effect=[(white, {}), (total, {})]):
            result = noise.calibrate_device_noise("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, Path(tmp))
        self.assertAlmostEqual(result["thermal_db"], 10.0 * math.log10(1.1))
        self.assertGreater(result["thermal_check"][1e7]["db"], noise.DEVICE_THERMAL_TOL_DB)
        self.assertTrue(result["ok"])

    def test_device_psd_of_white_noise(self):
        fs = 1.0 / noise.DEVICE_EXPORT_STEP
        rng = random.Random(3)
        n = 400_000
        t = [i / fs for i in range(n)]
        y = [rng.gauss(0.0, 1e-3) for _ in range(n)]
        psd = noise.device_psd(t, y, [1e4, 1e5, 1e6, 1e7])
        self.assertNotIn(1e4, psd)
        for frequency in (1e5, 1e6, 1e7):
            self.assertAlmostEqual(psd[frequency] / (1e-6 * 2.0 / fs), 1.0, delta=0.4)
        mean = sum(math.log(psd[f]) for f in psd) / len(psd)
        self.assertAlmostEqual(math.exp(mean) / (1e-6 * 2.0 / fs), 1.0, delta=0.15)


class SwitchingNoiseCoverage(unittest.TestCase):
    """The candidate's MOS instances at the biases of their settled trajectory,
    and the period-stationary source read from them."""

    def test_devices_resolve_their_terminals_through_the_x1_card(self):
        fixture = dut.FIXTURES["N"]
        devices = noise.dut_devices(noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 6e-3, 6.02e-3, []))
        self.assertEqual(len(devices), 25)
        by_name = {dev["name"]: dev for dev in devices}
        self.assertEqual(by_name["mdp2"]["d"], "xout")
        self.assertEqual(by_name["mdp2"]["g"], "xin")
        self.assertEqual(by_name["mdp2"]["s"], "x1.vtail")
        self.assertEqual(by_name["mdp2"]["b"], "0")
        self.assertEqual((by_name["mdp2"]["model"], by_name["mdp2"]["l"], by_name["mdp2"]["m"]),
                         ("nfet_03v3", 0.5e-6, 1.0))
        self.assertAlmostEqual(by_name["mdp2"]["w"], 80e-6)
        self.assertEqual(by_name["moutp"]["s"], "vdd")
        self.assertEqual(by_name["moutp"]["model"], "pfet_03v3")
        self.assertAlmostEqual(by_name["moutp"]["w"], 16e-6)
        self.assertAlmostEqual(by_name["mref"]["l"], 5e-6)
        self.assertEqual(noise._spice_value("1meg"), 1e6)
        self.assertEqual(noise._spice_value("1.5u"), 1.5e-6)
        for bad in ("80x", "u8", "8 0"):
            with self.assertRaises(ValueError):
                noise._spice_value(bad)
        with self.assertRaisesRegex(ValueError, "subcircuit"):
            noise.dut_devices("* no candidate here\nR1 1 0 1k\n")

    def test_biases_are_sampled_over_the_last_period(self):
        samples = 4
        device = {"name": "m1", "d": "d", "g": "g", "s": "x1.s", "b": "0"}
        grounded = {"name": "m2", "d": "d", "g": "g", "s": "0", "b": "0"}
        nodes = ("d", "g", "x1.s")
        columns = [[9.0, 1.0, 2.0, 3.0, 3.0], [9.0, 0.5, 1.0, 1.5, 1.5], [9.0, 0.25, 0.5, 0.75, 0.75]]
        biases = noise.switching_biases([device, grounded], nodes, [0.0] * 5, columns, samples)
        self.assertEqual(biases[0], [(0.25, 0.75, 0.25), (0.5, 1.5, 0.5), (0.75, 2.25, 0.75), (0.75, 2.25, 0.75)])
        self.assertEqual(biases[1], [(0.5, 1.0, 0.0), (1.0, 2.0, 0.0), (1.5, 3.0, 0.0), (1.5, 3.0, 0.0)])
        with self.assertRaisesRegex(ValueError, "node 'd' of m2"):
            noise.switching_biases([grounded], ("g",), [0.0] * 5, [columns[1]], samples)
        with self.assertRaisesRegex(ValueError, "one column per node"):
            noise.switching_biases([device], nodes, [0.0] * 4, columns[:1], samples)

    def test_map_deck_sweeps_every_sample_in_one_process(self):
        devices = [{"model": "nfet_03v3", "w": 80e-6, "l": 0.5e-6, "m": 1.0},
                   {"model": "pfet_03v3", "w": 16e-6, "l": 0.5e-6, "m": 1.0}]
        biases = [[(1.0, 1.5, 0.0), (0.3, 0.1, 1.2)], [(1.0, 1.5, 0.0)]]
        deck = noise.switching_noise_deck(devices, biases, 25.0)
        self.assertIn("Vd0 d0 0 0 AC 1", deck)
        self.assertIn("M1 d1 g1 s1 0 pfet_03v3 w=1.6e-05 l=5e-07 m=1.0", deck)
        self.assertIn("alter vs0 = 1.2\nalter vg0 = 1.5\nalter vd0 = 1.3\n", deck)
        self.assertIn("noise v(out0) vd0 dec 10 1000.0 100000000.0 1\nsetplot noise3\n", deck)
        self.assertIn("wrdata devn_1_0.txt onoise_spectrum onoise.m1.id onoise.m1.1overf", deck)
        self.assertEqual(deck.count("noise v(out"), 3)
        self.assertNotIn("tran", deck)
        for bad in ([], [[(1.0, 1.0, 0.0)], []]):
            with self.assertRaises(ValueError):
                noise.switching_noise_deck(devices, bad, 25.0)

    def test_summary_averages_the_period(self):
        freqs = [10e0 ** (3 + k / 10) for k in range(51)]
        offset = 10e3
        # Sample 0: 1 A^2/Hz thermal and 1e4/f flicker; sample 1: 3 and 1e4/f.
        spectra = [{"f": freqs, "thermal": [th] * 51, "flicker": [1e4 / f for f in freqs],
                    "total": [th + 1e4 / f for f in freqs]} for th in (1.0, 3.0)]
        summary = noise.switching_summary(spectra, offset)
        self.assertEqual(summary["samples"], 2)
        self.assertAlmostEqual(summary["thermal_psd"], 2.0)
        self.assertAlmostEqual(summary["thermal_peak_psd"], 3.0)
        self.assertAlmostEqual(summary["thermal_peak_ratio"], 1.5)
        self.assertAlmostEqual(summary["flicker_at_offset"], 1.0, delta=1e-9)
        self.assertAlmostEqual(summary["flicker_corner_hz"], 5e3, delta=1e-6)
        self.assertAlmostEqual(summary["flicker_fit"]["alpha"], 1.0, delta=1e-9)
        self.assertAlmostEqual(summary["other_fraction"], 0.0, delta=1e-12)
        self.assertEqual(len(summary["thermal_profile"]), 2)
        silent = [{"f": freqs, "thermal": [4.0] * 51, "flicker": [0.0] * 51, "total": [3.0] * 51}]
        none = noise.switching_summary(silent, offset)
        self.assertEqual(none["flicker_at_offset"], 0.0)
        self.assertTrue(math.isnan(none["flicker_corner_hz"]))
        self.assertAlmostEqual(none["other_fraction"], -1 / 3)
        with self.assertRaises(ValueError):
            noise.switching_summary([], offset)
        with self.assertRaises(ValueError):
            noise._log_log(spectra[0], "thermal", 1.0)

    def test_node_export_extends_the_settling_deck(self):
        fixture = dut.FIXTURES["N"]
        lines = dut.load_dut()
        plain = noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 6e-3, 6.02e-3, [])
        self.assertNotIn("nodes.txt", plain)
        deck = noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 6e-3, 6.02e-3, [], node_vectors=("x1.vtail", "xin"))
        self.assertIn("let n_x1_vtail = v(x1.vtail)[5739200,5760000]", deck)
        self.assertIn("let n_xin = v(xin)[5739200,5760000]\nwrdata nodes.txt n_x1_vtail n_xin", deck)
        with self.assertRaisesRegex(ValueError, "distinct"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 6e-3, 6.02e-3, [], node_vectors=("a.b", "a_b"))

    def test_trajectory_reuse_requires_the_requested_successful_run(self):
        fixture = dut.FIXTURES["N"]
        lines = [".subckt pierce_osc_v1 VDD VSS XIN XOUT EN CLK_OUT",
                 "M1 XOUT XIN VSS VSS nfet_03v3 w=80u l=0.5u", ".ends"]
        spectrum = {"f": [1e3, 1e4, 1e5], "thermal": [1.0] * 3,
                    "flicker": [10.0, 1.0, 0.1], "total": [11.0, 2.0, 1.1]}

        def simulate(deck, directory, name, timeout=1800.0):
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{name}.sp"
            path.write_text(deck)
            if name == "traj":
                (directory / "ss.txt").write_text("settling export")
                (directory / "nodes.txt").write_text("".join(
                    f"{i * fixture.t_cycle / dut.SAMPLES_PER_CYCLE} 1.0 1.5\n"
                    for i in range(dut.SAMPLES_PER_CYCLE)))
            return path, "simulator log"

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(noise, "run_deck", side_effect=simulate) as run, \
                patch.object(noise, "settling_result", return_value={"settled": True}) as settled, \
                patch.object(noise, "read_switching_noise", return_value=[[spectrum] * dut.SAMPLES_PER_CYCLE]):
            work = Path(tmp)
            args = (dut.NOMINAL, fixture, lines, work, 6e-3)
            original = noise.switching_noise(*args, tmax_per_cycle=40)
            self.assertEqual(run.call_count, 2)
            reused = noise.switching_noise(*args, tmax_per_cycle=40, run=False)
            self.assertEqual(reused, original)
            self.assertEqual(run.call_count, 3)
            self.assertEqual(run.call_args.args[2], "map")

            # Neither a different timestep nor a different seed can reuse
            # the same saved exports. Reject before reading them or running AC.
            for settings in ({"tmax_per_cycle": 100}, {"seed": noise.SEED + 1}):
                with self.subTest(settings=settings):
                    with self.assertRaisesRegex(ValueError, "trajectory deck"):
                        noise.switching_noise(*args, run=False, **settings)
            self.assertEqual(run.call_count, 3)
            self.assertEqual(settled.call_count, 2)

            # A failed rerun can leave old or partial exports in the directory.
            run.side_effect = spice.BenchError("transient failed", "")
            with self.assertRaises(spice.BenchError):
                noise.switching_noise(*args)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                noise.switching_noise(*args, run=False)
            self.assertEqual(run.call_count, 4)
            self.assertEqual(settled.call_count, 2)
            run.side_effect = simulate
            retry = noise.switching_noise(*args, tmax_per_cycle=100)
            self.assertNotEqual(retry["trajectory_deck_sha256"], original["trajectory_deck_sha256"])
            self.assertEqual(noise.switching_noise(*args, tmax_per_cycle=100, run=False), retry)


class ExportedGrid(unittest.TestCase):
    def test_slow_drift_is_put_on_the_grid(self):
        h, n = 2.6e-9, 2_000_000
        t = [i * h + 4.2e-12 * (i / n) ** 2 for i in range(n)]
        y = [math.sin(2.0 * math.pi * 1e5 * x) for x in t]
        step = noise.uniform_step(t)
        self.assertAlmostEqual(step, h + 4.2e-12 / (n - 1), delta=1e-22)
        on_grid = noise.to_grid(t, y)
        self.assertEqual(len(on_grid), n)
        for i in (0, 1, n // 2, n - 2, n - 1):
            self.assertAlmostEqual(on_grid[i], math.sin(2.0 * math.pi * 1e5 * i * step), delta=2e-7)
        exact = [i * h for i in range(100)]
        values = list(range(100))
        self.assertIs(noise.to_grid(exact, values), values)
        self.assertEqual(noise.to_grid(exact, list(range(100))), list(range(100)))
        with self.assertRaises(ValueError):
            noise.to_grid(exact, [0.0] * 99)

    def test_drift_beyond_the_record_fraction_is_rejected(self):
        h, n = 2.6e-9, 100_000
        t = [i * h + 20e-12 * (i / n) ** 2 for i in range(n)]
        with self.assertRaisesRegex(ValueError, "uniform"):
            noise.uniform_step(t)


class HeldNoiseSource(unittest.TestCase):
    """The held B-source: white noise that restarts no integration."""

    def _correlation(self, a: list[float], b: list[float]) -> float:
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        return (sum((x - ma) * (y - mb) for x, y in zip(a, b))
                / sum((x - ma) ** 2 for x in a) ** 0.5 / sum((y - mb) ** 2 for y in b) ** 0.5)

    def test_expression_hashes_the_interval_index(self):
        expression = noise.held_noise_expression(2.5e-9)
        self.assertEqual(expression.count("floor(time/2.5e-09)"), 2 * noise.HELD_TERMS)
        self.assertEqual(expression.count("-floor(sin("), noise.HELD_TERMS)
        self.assertEqual(expression.count(f"*{noise.HELD_HASH[0][0]})*{noise.HELD_HASH[0][1]}"), 2)
        self.assertTrue(expression.startswith(f"{noise.HELD_SCALE!r}*(("))
        self.assertTrue(expression.endswith(f"-{noise.HELD_TERMS / 2.0!r})"))
        self.assertNotIn("trnoise", expression.lower())
        self.assertEqual(noise.held_noise_expression(1e-9, 1).count(f"*{noise.HELD_HASH[0][0]})*"), 0)
        self.assertIn(f"*{noise.HELD_HASH[noise.HELD_TERMS][0]})*", noise.held_noise_expression(1e-9, 1))
        with self.assertRaises(ValueError):
            noise.held_noise_expression(0.0)
        with self.assertRaises(ValueError):
            noise.held_noise_expression(1e-9, noise.HELD_STREAMS)
        with self.assertRaises(ValueError):
            noise.white_noise(1e-3, 1e-9, "pwl")
        self.assertEqual(noise.white_noise(1e-3, 4e-9), "TRNOISE(0.001 4e-09 0 0)")
        self.assertTrue(noise.white_noise(1e-3, 4e-9, "held").startswith("0.001*1.7320508075688772*(("))

    def test_reference_sequence_variance_and_short_lag_correlations(self):
        n = 200_000
        streams = [[noise.held_sample(k, s) for k in range(n)] for s in range(noise.HELD_STREAMS)]
        for values in streams:
            mean = sum(values) / n
            var = sum((v - mean) ** 2 for v in values) / n
            self.assertAlmostEqual(mean, 0.0, delta=0.02)
            self.assertAlmostEqual(var, 1.0, delta=0.03)
            self.assertLessEqual(max(abs(v) for v in values), noise.HELD_SCALE * noise.HELD_TERMS / 2.0)
            for lag in (1, 2, 3, 5, 10, 50):
                self.assertLess(abs(self._correlation(values[:-lag], values[lag:])), 0.02, lag)
        for a in range(noise.HELD_STREAMS):
            for b in range(a + 1, noise.HELD_STREAMS):
                self.assertLess(abs(self._correlation(streams[a], streams[b])), 0.02)

    def test_dense_streams_follow_the_sine_of_the_engine(self):
        # ngspice-47 (build 2026-12-07) prints 0.87722416655856927 for sin(3741010575).
        self.assertEqual(noise.engine_sine(3741010575.0), 0.87722416655856927)
        self.assertNotEqual(math.sin(3741010575.0), 0.87722416655856927)
        # The first sample of the bench of these streams on Ubuntu 26.04's ngspice-45.2.
        shift = 24 * noise.REALIZATION_STRIDE + 47 * noise.SOURCE_SHIFT_STRIDE
        self.assertAlmostEqual(noise.held_sample(0, noise.DENSE_STREAMS, shift, fused=True), 0.06408277710652, places=11)
        self.assertGreater(abs(noise.held_sample(0, noise.DENSE_STREAMS, shift) - 0.06408277710652), 0.9)
        with self.assertRaisesRegex(ValueError, "turn count"):
            noise.engine_sine(2.0 ** 31 * math.tau * 1.001)
        dense = noise.HELD_HASH[noise.DENSE_STREAMS * noise.HELD_TERMS:]
        last = 25 * noise.REALIZATION_STRIDE
        for c, m in dense:
            self.assertIsInstance(c, int)
            self.assertIsInstance(m, int)
            self.assertLess(last * c / math.tau, 2 ** 31)

    # The first index the reference refuses on each dense stream: the largest
    # constant is 9 on streams 4 and 6 and 10 on streams 5 and 7.
    DENSE_LIMITS = {4: 1_499_226_412, 5: 1_349_303_771, 6: 1_499_226_412, 7: 1_349_303_771}
    # Stop time of the phase decks of the noise record's sections 26 and 27.
    PHASE_T_END = 1.85002e-3

    def _refused(self, realization: int, hold: float, strides: int, t_end: float) -> set[int]:
        """The dense streams the composer refuses for one source of a realization."""
        shift = realization * noise.REALIZATION_STRIDE + strides * noise.SOURCE_SHIFT_STRIDE
        refused = set()
        for stream in self.DENSE_LIMITS:
            try:
                noise.held_noise_expression(hold, stream, shift, t_end)
            except ValueError as error:
                self.assertIn("turn count", str(error))
                refused.add(stream)
        return refused

    def test_dense_streams_end_at_the_turn_count_of_the_engine(self):
        nt = 1.25e-9
        self.assertEqual(set(self.DENSE_LIMITS), set(range(noise.DENSE_STREAMS, noise.HELD_STREAMS)))
        for stream, limit in self.DENSE_LIMITS.items():
            # The composer stops where the reference does.
            noise.held_sample(limit - 1, stream)
            with self.assertRaisesRegex(ValueError, "turn count"):
                noise.held_sample(limit, stream)
            noise.held_noise_expression(nt, stream, limit - 1)
            with self.assertRaisesRegex(ValueError, "turn count"):
                noise.held_noise_expression(nt, stream, limit)
            # The last index of a record is the holds to its stop time past the shift.
            noise.held_noise_expression(nt, stream, limit - 801, 800.5 * nt)
            with self.assertRaisesRegex(ValueError, "turn count"):
                noise.held_noise_expression(nt, stream, limit - 800, 800.5 * nt)
            with self.assertRaisesRegex(ValueError, "turn count"):
                noise.white_noise(1e-3, nt, "held", stream, limit - 800, 800.5 * nt)
        # The last source of a realization over the phase decks' 1,480,016 holds.
        self.assertEqual([self._refused(r, nt, 47, self.PHASE_T_END) for r in (24, 26, 27, 40)],
                         [set(), set(), {5, 7}, set(self.DENSE_LIMITS)])
        # At a quarter of the hold, realization 26 starts inside the count and ends past it.
        self.assertEqual(self._refused(26, nt / 4, 46, 0.0), set())
        self.assertEqual(self._refused(26, nt / 4, 46, self.PHASE_T_END), {5, 7})
        shift = 26 * noise.REALIZATION_STRIDE + 46 * noise.SOURCE_SHIFT_STRIDE
        holds = math.floor(self.PHASE_T_END / (nt / 4))
        self.assertEqual((shift, shift + holds), (1_346_003_804, 1_351_923_868))
        noise.held_sample(0, 5, shift)
        with self.assertRaisesRegex(ValueError, "turn count"):
            noise.held_sample(holds, 5, shift)
        # The stop time selects no other sequence, and the first four streams have no such limit.
        accepted = 24 * noise.REALIZATION_STRIDE + 47 * noise.SOURCE_SHIFT_STRIDE
        for stream in range(noise.HELD_STREAMS):
            self.assertEqual(noise.held_noise_expression(nt, stream, accepted, self.PHASE_T_END),
                             noise.held_noise_expression(nt, stream, accepted))
        for stream in range(noise.DENSE_STREAMS):
            noise.held_noise_expression(nt, stream, 40 * noise.REALIZATION_STRIDE, self.PHASE_T_END)
        self.assertEqual(noise.white_noise(1e-3, 4e-9, t_end=4.0), "TRNOISE(0.001 4e-09 0 0)")
        for bad in (-1e-9, math.inf, math.nan):
            with self.assertRaisesRegex(ValueError, "stop time"):
                noise.held_noise_expression(nt, 0, 0, bad)

    def test_every_deck_hands_its_stop_time_to_the_held_sources(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        limit = self.DENSE_LIMITS[5]
        # 400,016 holds to the stop time, which follows the fall of EN.
        def settling(t_end, **source):
            return noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 5e-4, t_end, [(1e-4, 2e-4)], nt=1.25e-9,
                                           source="held", **source)
        self.assertIn(f"+{limit - 400_100})*10)", settling(5.0002e-4, stream=5, shift=limit - 400_100))
        with self.assertRaisesRegex(ValueError, "turn count"):
            settling(5.1e-4, stream=5, shift=limit - 400_100)
        settling(5.1e-4, stream=1, shift=limit - 400_100)
        with self.assertRaisesRegex(ValueError, "turn count"):
            settling(4.0, stream=5, dangling=True)
        # The decks below have no shift, or a short record: 1.6e9 holds of 2.5 ns in 4 s.
        composers = {
            "noise": lambda t_end, **source: noise.dut_noise_deck(dut.NOMINAL, fixture, lines, 2.5e-9, t_end,
                                                                  source="held", **source),
            "johnson": lambda t_end, **source: noise.johnson_deck(1e6, 1e-12, 2.5e-9, t_end, 25.0, source="held", **source),
            "planted": lambda t_end, **source: noise.planted_phase_deck(2e-12, 24e6, 3.3, 2.5e-9, t_end, source="held",
                                                                        **source),
            "probe": lambda t_end, **source: noise.flicker_network_probe_deck(4.587e-16, 0.95, 2.5e-9, t_end, 20e-9,
                                                                              **source),
            "device": lambda t_end, **source: noise.device_source_deck(
                "nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2.5e-9, 1.43e-7, 0.95, None, 40e-9, t_end, source="held",
                flicker="held", flicker_a=4.587e-16, **source),
        }
        for name, compose in composers.items():
            with self.subTest(deck=name):
                self.assertIn("*10)*67867967", compose(4e-3, stream=5))
                with self.assertRaisesRegex(ValueError, "turn count"):
                    compose(4.0, stream=5)
                compose(4.0, stream=1)
        # The device deck's 1/f network is on a stream of its own.
        with self.assertRaisesRegex(ValueError, "turn count"):
            composers["device"](4.0, stream=1, flicker_stream=5)
        with self.assertRaisesRegex(ValueError, "turn count"):
            noise.planted_phase_deck(2e-12, 24e6, 3.3, 2.5e-9, 4e-3, source="held", stream=5, shift=limit - 1000)

    def test_held_decks_carry_the_trnoise_amplitude(self):
        fixture = dut.FIXTURES["N"]
        na = noise.trnoise_na(noise.thermal_psd(fixture.r_m, 25.0), 2.5e-9)
        crystal = noise.crystal_noise_lines(fixture, 25.0, 2.5e-9, "held")
        self.assertNotIn("Vnrm", "\n".join(crystal))
        self.assertIn(f"Bnrm n2 nrm V = {na!r}*{noise.held_noise_expression(2.5e-9)}", crystal)
        self.assertEqual(crystal[:2] + crystal[4:], dut.crystal_lines(fixture)[:2] + dut.crystal_lines(fixture)[3:])
        self.assertEqual(crystal[3], "Rm nrm xout 20.0")
        johnson = noise.johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0, source="held")
        self.assertNotIn("TRNOISE(", johnson)
        self.assertIn("Bn n1 0 V = ", johnson)
        dangling = noise.dangling_noise_lines(1e-3, 4e-9, "held", 1)
        self.assertEqual(dangling[0], f"Bnrc nrc 0 V = 0.001*{noise.held_noise_expression(4e-9, 1)}")
        self.assertEqual(noise.dangling_noise_lines(1e-3, 4e-9)[0], "Vnrc nrc 0 DC 0 TRNOISE(0.001 4e-09 0 0)")

    def test_trnoise_decks_keep_their_fingerprints(self):
        decks = {
            noise.johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0, seed=20261221):
                "e2b7c19e1aea2be20ea604ab762efe6e7e9768d19c1ed60f8d852da804c7674a",
            noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 34e-3):
                "b4bfcd0de7ab018ed99e4f664739eb9dc7bb2ffba52f1af7d5d6489cf57ad4ed",
        }
        for deck, digest in decks.items():
            self.assertEqual(hashlib.sha256(deck.encode()).hexdigest(), digest)
        planted = noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 34e-3, source="held", extra_vectors=("v(nk)",))
        self.assertIn("Bwn nk 0 V = ", planted)
        self.assertIn("\nwrdata pn.txt v(out) v(nk)\n", planted)

    def test_held_sources_are_noise_and_need_no_breakpoint_rule(self):
        fixture = dut.FIXTURES["N"]
        lines = dut.load_dut()
        windows = noise.settling_windows(noise.RING_EN_FALL_S, noise.RING_WINDOW_S, fixture, 240)
        self.assertEqual(len(windows), 5)
        self.assertAlmostEqual(windows[-1][1], noise.RING_END_S)
        held = noise.dut_settling_deck(dut.NOMINAL, fixture, lines, noise.RING_EN_FALL_S, 60.03e-6, windows,
                                       nt=1e-8, source="held", jit_cycles=100)
        self.assertTrue(noise.noise_enabled(held))
        self.assertIn("source=held", held)
        self.assertIn("jit.txt", held)
        self.assertTrue(noise.noise_enabled(noise.johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0, source="held")))
        self.assertTrue(noise.noise_enabled(
            noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 34e-3, source="held")))
        self.assertTrue(noise.noise_enabled(
            noise.dut_noise_deck(dut.NOMINAL, fixture, lines, 1e-8, 1.3e-3, source="held")))
        na = noise.trnoise_na(noise.thermal_psd(fixture.r_m, 25.0), 1e-8)
        self.assertFalse(noise.noise_enabled(held.replace(f"V = {na!r}*", "V = 0.0*")))
        self.assertFalse(noise.noise_enabled(
            noise.dut_settling_deck(dut.NOMINAL, fixture, lines, noise.RING_EN_FALL_S, 60.03e-6, windows,
                                    jit_cycles=100)))
        with self.assertRaisesRegex(ValueError, "breakpoint"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, lines, noise.RING_EN_FALL_S, 60.03e-6, windows,
                                    nt=1e-8, jit_cycles=100)
        with self.assertRaisesRegex(ValueError, "breakpoint"):
            noise.dut_noise_deck(dut.NOMINAL, fixture, lines, 1e-8, 1.3e-3)
        dangling = noise.dut_settling_deck(dut.NOMINAL, fixture, lines, noise.RING_EN_FALL_S, 60.03e-6, windows,
                                           nt=4e-9, source="held", dangling=True)
        self.assertNotIn("Vnrm", dangling)
        self.assertNotIn("Bnrm", dangling)
        self.assertIn("Rm n2 xout 20.0", dangling)
        self.assertIn("Bnrc nrc 0 V = ", dangling)

    def test_growth_rate_is_the_log_slope_of_the_window_ends(self):
        windows = noise.settling_windows(noise.RING_EN_FALL_S, noise.RING_WINDOW_S, dut.FIXTURES["N"], 240)
        rate = 5443.093156132476
        trajectory = [{"window": k, "irms": 0.5e-9 * math.exp(rate * hi)} for k, (_, hi) in enumerate(windows)]
        self.assertAlmostEqual(noise.growth_rate(trajectory, windows), rate, delta=1e-6)
        decay = [{"window": k, "irms": 0.5e-9 * math.exp(-25454.0 * hi)} for k, (_, hi) in enumerate(windows)]
        self.assertAlmostEqual(noise.growth_rate(decay, windows), -25454.0, delta=1e-6)
        with self.assertRaises(ValueError):
            noise.growth_rate(trajectory[:1], windows)
        with self.assertRaises(ValueError):
            noise.growth_rate([{"irms": 0.0}] + trajectory[1:], windows)

    def test_spectrum_of_a_shifted_source_uses_its_deck_indices(self):
        nt, frequency, stream = 2.5e-9, 25e6, 2
        first, shift, length = 27, 46 * noise.SOURCE_SHIFT_STRIDE, 64
        count = 12 * length
        # An integer shift must advance the realization without moving the
        # measurement window. Cross-check the normalization on native samples.
        window = noise._hann(length)
        powers = []
        for start in range(first, first + count, length):
            samples = [noise.held_sample(i + shift, stream) for i in range(start, start + length)]
            powers.append(noise._segment_psd(noise._detrend(samples), window, 1 / nt, frequency))
        measured = noise.held_spectrum(stream, nt, first * nt, count * nt, [frequency], bin_target=4, shift=shift)
        self.assertAlmostEqual(measured[frequency], sum(powers) / len(powers) / (2 * nt))

    def test_hold_response_and_the_sequence_spectrum(self):
        self.assertEqual(noise.hold_power_db(0, 2.5e-9), 0.0)
        self.assertEqual(noise.held_input_psd(0, 2.5e-9), 5e-9)
        self.assertAlmostEqual(noise.hold_power_db(1e4, 2.5e-9), 0.0, delta=1e-6)
        self.assertAlmostEqual(noise.hold_power_db(2e8, 2.5e-9), -3.92, delta=0.01)
        self.assertAlmostEqual(noise.hold_power_db(2e8, 1.25e-9), -0.91, delta=0.01)
        self.assertLess(noise.hold_power_db(1 / 2.5e-9, 2.5e-9), -300.0)
        # Too short for ten segments at 10 kHz: the frequency is left out.
        self.assertEqual(noise.held_spectrum(0, 2.5e-9, 0.0, 1e-4, [1e4, 1e6]), {})
        # A mid-band frequency of the same sequence reads near its nominal level.
        level = noise.held_spectrum(1, 1e-9, 0.0, 2e-3, [1e6])[1e6]
        self.assertAlmostEqual(10.0 * math.log10(level), 0.0, delta=1.5)
        self.assertEqual(noise.held_spectrum(1, 1e-9, 0.0, 2e-3, [1e6], bin_target=1e9), {})

    def test_johnson_and_device_source_overrides(self):
        default = noise.johnson_deck(1e6, 1e-12, 2.5e-9, 400e-6, 25.0)
        self.assertIn("tran 1.25e-09 0.0004 0 2.5e-09 uic", default)
        fine = noise.johnson_deck(1e6, 1e-12, 2.5e-9, 400e-6, 25.0, source="held", export_step=0.25e-9, tmax=0.25e-9)
        self.assertIn("tran 2.5e-10 0.0004 0 2.5e-10 uic", fine)
        self.assertIn("Bn n1 0 V = ", fine)
        held = noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, 0.0, 40e-9,
                                        source="held", stream=1)
        self.assertNotIn("TRNOISE(", held)
        self.assertIn(f"Bnd d 0 I = 1.43e-07*{noise.held_noise_expression(2e-9, 1)}", held)
        self.assertTrue(noise.noise_enabled(held))
        with self.assertRaisesRegex(ValueError, "unknown noise source"):
            noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, 0.0, 40e-9,
                                     source="pwl")


class HeldFlickerSource(unittest.TestCase):
    """The held 1/f network: a f^-alpha law without a TRNOISE generator."""

    A = 4.587e-16

    def test_network_follows_the_law_over_its_band(self):
        for alpha in (0.95, 1.12):
            sections = noise.flicker_sections(self.A, alpha, 2e-9)
            self.assertEqual(len(sections), 67)
            self.assertAlmostEqual(sections[0][0], noise.FLICKER_FMIN * 2.0 ** -noise.FLICKER_LOW_OCTAVES)
            self.assertLess(sections[-1][0] * 2e-9, 0.5)
            for pole, gain, resistance, capacitance in sections:
                self.assertAlmostEqual(resistance * capacitance, 1.0 / (2.0 * math.pi * pole))
                self.assertEqual(capacitance, noise.FLICKER_CAPACITANCE)
                self.assertGreater(gain, 0.0)
            self.assertLessEqual(noise.flicker_ripple_db(self.A, alpha, 2e-9), noise.FLICKER_RIPPLE_DB)
            for frequency in (noise.FLICKER_FMIN, 1e5, 1e6, noise.FLICKER_FMAX):
                self.assertLess(abs(noise.flicker_response_db(frequency, self.A, alpha, 2e-9)), noise.FLICKER_RIPPLE_DB)
            # Beyond the band the network falls below the law instead of following it.
            self.assertLess(noise.flicker_response_db(10 * noise.FLICKER_FMAX, self.A, alpha, 2e-9), -1.0)
            # The phase of the law, -alpha times a quarter turn, in mid-band.
            response = noise.flicker_response(1e5, self.A, alpha, 2e-9)
            phase = math.atan2(response.imag, response.real)
            self.assertAlmostEqual(phase, -math.pi * alpha / 4, delta=0.05)
        # The scale against the continuum: a dense network with wide margins.
        dense = dict(per_octave=40, low_octaves=12)
        for alpha in (0.95, 1.12):
            deviation = noise.flicker_response_db(1e5, self.A, alpha, 2e-9, **dense)
            self.assertGreater(deviation, -0.3)
            self.assertLess(deviation, 0.05)
        self.assertAlmostEqual(noise.flicker_response_db(1e5, self.A, 0.95, 2e-9),
                               noise.flicker_response_db(1e5, 2 * self.A, 0.95, 2e-9))

    def test_network_refuses_what_it_cannot_build(self):
        for args in ((1e-16, 2.5, 2e-9), (0.0, 0.95, 2e-9), (1e-16, 0.95, 4e-9), (1e-16, 0.95, 2e-9, 1e3, 1e2)):
            with self.assertRaises(ValueError):
                noise.flicker_sections(*args)
        for option in ({"per_octave": 0}, {"low_octaves": -1}, {"high_octaves": -1}):
            with self.assertRaises(ValueError):
                noise.flicker_sections(1e-16, 0.95, 2e-9, **option)
        # A shorter hold admits the same network at the wider band.
        self.assertGreater(len(noise.flicker_sections(1e-16, 0.95, 0.5e-9, fmax=25e6)), 67)
        with self.assertRaises(ValueError):
            noise.flicker_sections(1e-16, 0.95, 1e-9, fmax=25e6)
        # The nominal upper pole is below Nyquist at 3.1 ns, but rounding
        # the count puts the generated highest pole above it.
        with self.assertRaisesRegex(ValueError, "Nyquist"):
            noise.flicker_sections(1e-16, 0.95, 3.1e-9)

    def test_network_lines_and_decks(self):
        a, alpha = 4.587e-16, 0.95
        sections = noise.flicker_sections(a, alpha, 2e-9)
        lines = noise.flicker_network_lines("fl", "n", a, alpha, 2e-9, 1)
        self.assertEqual(lines[0], f"Bflw flw 0 V = 1.0*{noise.held_noise_expression(2e-9, 1)}")
        self.assertEqual(lines[1], f"Rfl0 flw fl0 {sections[0][2]!r}")
        self.assertEqual(lines[2], "Cfl0 fl0 0 1e-09")
        self.assertEqual(lines[2 + 2 * 66], f"Cfl66 fl66 0 1e-09")
        self.assertEqual(lines[3 + 2 * 66],
                         "Bfl n 0 I = " + "+".join(f"{gain!r}*v(fl{k})" for k, (_, gain, _, _) in enumerate(sections)))
        self.assertEqual(lines[-1], ".ic " + " ".join(f"V(fl{k})=0" for k in range(67)))
        probe = noise.flicker_network_probe_deck(a, alpha, 2e-9, 4e-3, 20e-9)
        self.assertIn("Rn n 0 1", probe)
        self.assertIn("tran 2e-08 0.004 0 2e-09", probe)
        self.assertIn("wrdata pf.txt v(n)", probe)
        self.assertNotIn("TRNOISE", probe)
        self.assertTrue(noise.noise_enabled(probe))
        both = noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, None, 40e-9,
                                        source="held", flicker="held", flicker_a=a)
        self.assertNotIn("TRNOISE(", both)
        self.assertIn("Bfl d 0 I = ", both)
        self.assertIn(f"Bnd d 0 I = 1.43e-07*{noise.held_noise_expression(2e-9)}", both)
        self.assertIn(f"Bflw flw 0 V = 1.0*{noise.held_noise_expression(2e-9, 1)}", both)
        self.assertIn(".ic V(fl0)=0 ", both)
        self.assertTrue(noise.noise_enabled(both))
        chosen = noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, None, 40e-9,
                                          source="held", stream=2, flicker="held", flicker_a=a, flicker_stream=0)
        self.assertIn(f"Bnd d 0 I = 1.43e-07*{noise.held_noise_expression(2e-9, 2)}", chosen)
        self.assertIn(f"Bflw flw 0 V = 1.0*{noise.held_noise_expression(2e-9)}", chosen)
        white = noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, None, 40e-9,
                                         source="held", flicker="held", flicker_a=0.0)
        self.assertNotIn("Bfl", white)
        self.assertNotIn(".ic", white)
        with self.assertRaisesRegex(ValueError, "flicker_a"):
            noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, None, 40e-9,
                                     flicker="held")
        with self.assertRaisesRegex(ValueError, "unknown flicker source"):
            noise.device_source_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, 2e-9, 1.43e-7, 0.95, 1e-6, 40e-9,
                                     flicker="pwl")

    def test_held_flicker_calibration_needs_no_generator_probe(self):
        ac = {"f": [1e5, 1e6, 1e7], "thermal": [1e-21] * 3, "flicker": [1e-20, 1e-21, 1e-22]}
        white = {1e5: 1.05e-21, 1e6: 1.1e-21}
        total = {1e5: 1.1e-20, 1e6: 2e-21}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(noise, "run_deck", return_value=(Path(tmp) / "devac.sp", "")) as run, \
                patch.object(noise, "_sha256"), patch.object(noise, "read_device_noise", return_value=ac), \
                patch.object(noise, "flicker_gain") as gain, \
                patch.object(noise, "held_spectrum", return_value={1e5: 0.8, 1e6: 1.25}) as spectrum, \
                patch.object(noise, "measure_device_transient", side_effect=[(white, {}), (total, {})]) as transient:
            result = noise.calibrate_device_noise("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, Path(tmp),
                                                  source="held", flicker="held", flicker_stream=3)
            with self.assertRaisesRegex(ValueError, "unknown flicker source"):
                noise.calibrate_device_noise("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, Path(tmp), flicker="pwl")
        gain.assert_not_called()
        self.assertIsNone(result["generator"])
        self.assertIsNone(result["namp"])
        self.assertEqual(result["flicker"], "held")
        self.assertLessEqual(result["flicker_ripple_db"], noise.FLICKER_RIPPLE_DB)
        deck = transient.call_args_list[1].args[0]
        self.assertIn("Bfl d 0 I = ", deck)
        self.assertIn(f"Bnd d 0 I = {result['na']!r}*{noise.held_noise_expression(2e-9)}", deck)
        self.assertNotIn("Bfl", transient.call_args_list[0].args[0])
        self.assertTrue(result["ok"])
        # The level of each held stream over the record is reported with the
        # readings: the white source keeps its stream, the network takes the one chosen.
        self.assertEqual([call.args[0] for call in spectrum.call_args_list], [0, 3])
        self.assertEqual(result["sequence_level"]["white"], {1e5: 10.0 * math.log10(0.8), 1e6: 10.0 * math.log10(1.25)})
        self.assertEqual(result["sequence_level"]["flicker"], result["sequence_level"]["white"])
        self.assertEqual(result["flicker_stream"], 3)
        self.assertTrue(str(run.call_args_list[0].args[1]).endswith("_held0_heldflicker/ac"))

        # A TRNOISE white source beside the held network: the network's stream
        # still has a level to report, the white source has none.
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(noise, "run_deck", return_value=(Path(tmp) / "devac.sp", "")), \
                patch.object(noise, "_sha256"), patch.object(noise, "read_device_noise", return_value=ac), \
                patch.object(noise, "held_spectrum", return_value={1e5: 0.8}) as spectrum, \
                patch.object(noise, "measure_device_transient", side_effect=[(white, {}), (total, {})]):
            mixed = noise.calibrate_device_noise("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, Path(tmp), flicker="held")
        self.assertEqual([call.args[0] for call in spectrum.call_args_list], [1])
        self.assertEqual(mixed["sequence_level"], {"flicker": {1e5: 10.0 * math.log10(0.8)}})


class DutSourceInjection(unittest.TestCase):
    """The transient noise sources of the candidate's own MOS instances and
    resistors (``dut_injection``): what the deck carries, and what a deck
    with them still cannot claim."""

    NT = 2.5e-9

    def summary(self, quiet: str = "menp") -> list[dict]:
        """A switching summary of the candidate with a distinct thermal level
        per instance; ``quiet`` is the instance whose 1/f noise is negligible."""
        devices = noise.dut_devices("\n".join([*dut.load_dut(), noise.X1_CARD]))
        return [{"name": dev["name"], "thermal_psd": 1e-23 * (k + 1),
                 "flicker_at_offset": 1e-21 if dev["name"] != quiet else 1e-30 * (k + 1),
                 "flicker_fit": {"a": 1e-16 if dev["name"] != quiet else 1e-40, "alpha": 0.95, "log_residual": 0.0}}
                for k, dev in enumerate(devices)]

    def injection(self, **overrides) -> noise.Injection:
        return noise.dut_injection(self.summary(**overrides), dut.load_dut(),
                                   {"xrbias": 87768.778854, "xrf": 1030678.919}, 25.0, self.NT)

    def test_shift_advances_the_sequence(self):
        self.assertEqual(noise.held_noise_expression(2e-9, 0), noise.held_noise_expression(2e-9, 0, 0))
        self.assertIn("sin(floor(time/2e-09)*12.9898)*43758.5453", noise.held_noise_expression(2e-9, 0))
        shifted = noise.held_noise_expression(2e-9, 0, 5)
        self.assertIn("sin((floor(time/2e-09)+5)*12.9898)*43758.5453", shifted)
        self.assertNotIn("-5", shifted)
        for n in (0, 1, 7919, 1_000_003):
            self.assertAlmostEqual(noise.held_sample(n, 0, 5), noise.held_sample(n + 5, 0))
            self.assertNotAlmostEqual(noise.held_sample(n, 0, 5), noise.held_sample(n, 0))
        self.assertEqual(noise._row_excitation(f"Bwn nk 0 V = 2.3e-07*{shifted}\n.control\ntran 0 1 0 1\n.endc"),
                         (True, True))
        for bad in (-1, 2.5, True):
            with self.assertRaisesRegex(ValueError, "shift"):
                noise.held_noise_expression(2e-9, 0, bad)
        with self.assertRaisesRegex(ValueError, "shift"):
            noise.white_noise(1e-3, 2e-9, "held", 0, -2)

    def test_network_can_return_to_a_node(self):
        lines = noise.flicker_network_lines("fl", "d", 4.587e-16, 0.95, 2e-9, 1, "s", 3)
        sections = noise.flicker_sections(4.587e-16, 0.95, 2e-9)
        self.assertEqual(lines[0], f"Bflw flw 0 V = 1.0*{noise.held_noise_expression(2e-9, 1, 3)}")
        self.assertEqual(lines[3 + 2 * 66],
                         "Bfl d s I = " + "+".join(f"{gain!r}*v(fl{k})" for k, (_, gain, _, _) in enumerate(sections)))
        self.assertEqual(len(lines), 2 * len(sections) + 3)

    def test_resistor_instances_and_their_parallel_source(self):
        resistors = noise.dut_resistors(dut.load_dut())
        self.assertEqual([(r["name"], r["p"], r["m"], r["b"]) for r in resistors],
                         [("xrbias", "vdd", "nbias", "vss"), ("xrf", "xin", "xout", "vss")])
        self.assertAlmostEqual(resistors[0]["r_length"], 85e-6)
        self.assertAlmostEqual(resistors[1]["r_length"], 1e-3)
        self.assertEqual((resistors[0]["r_width"], resistors[1]["r_width"]), (1e-6, 1e-6))
        self.assertEqual(resistors[0]["line"], "XRBIAS VDD nbias VSS ppolyf_u_1k r_length=85u r_width=1u")
        na = math.sqrt(4 * noise.K_B * 298.15 / 87768.778854 / (2 * self.NT))
        lines = noise.resistor_noise_lines(resistors[0], 87768.778854, 25.0, self.NT, 1, 7)
        self.assertEqual(lines, [
            "XRBIAS VDD nbias VSS ppolyf_u_1k r_length=85u r_width=1u",
            f"Bnrbias nbias vdd I = {na!r}*{noise.held_noise_expression(self.NT, 1, 7)}",
        ])
        self.assertEqual(noise.dut_resistors(["XC1 XIN VSS cap_mim_2f0_m4m5_noshield c_length=63.3u c_width=63.3u"]), [])

    def test_resistor_reference_and_operating_point_decks(self):
        resistor = noise.dut_resistors(dut.load_dut())[0]
        deck = noise.resistor_reference_deck(resistor, dut.NOMINAL, 2.4233e-5)
        self.assertIn("X1 p n 0 ppolyf_u_1k r_length=8.499999999999999e-05 r_width=1e-06", deck)
        self.assertIn("Vm n 0 0", deck)
        self.assertIn("Ib 0 p dc 0.001 ac 1", deck)
        self.assertIn("op\nprint v(p) v(n)", deck)
        self.assertIn("alter ib = 2.4233e-05", deck)
        self.assertIn("noise v(p,n) ib dec 10 1e3 1e8 1", deck)
        self.assertIn("\n".join(dut.model_lines(dut.NOMINAL)), deck)
        op = noise.operating_point_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), ("vdd", "x1.nbias"))
        self.assertIn("VEN en 0 {vdd_val}", op)
        self.assertIn("op\nprint v(vdd) v(x1.nbias)", op)
        self.assertNotIn("tran ", op)
        self.assertNotIn("TRNOISE", deck + op)

    def test_injection_gives_every_instance_its_sources(self):
        lines = dut.load_dut()
        devices = {dev["name"]: dev for dev in noise.dut_devices("\n".join([*lines, noise.X1_CARD]))}
        injection = self.injection()
        self.assertEqual(injection.nt, self.NT)
        whites = [s for s in injection.sources if s["kind"] == "white"]
        flickers = [s for s in injection.sources if s["kind"] == "flicker"]
        resistors = [s for s in injection.sources if s["kind"] == "resistor"]
        self.assertEqual((len(whites), len(flickers), len(resistors)), (25, 24, 2))
        self.assertNotIn("menp", {s["device"] for s in flickers})
        pairs = [(s["stream"], s["shift"]) for s in injection.sources]
        self.assertEqual(len(set(pairs)), len(pairs))
        self.assertNotIn((0, 0), pairs)
        self.assertTrue(all(s["shift"] % noise.SOURCE_SHIFT_STRIDE == 0 and s["shift"] > 0 for s in injection.sources))
        text = "\n".join(injection.lines)
        self.assertNotIn("TRNOISE", text)
        self.assertEqual(text.count("\n.ic "), 24)
        by_device = {(s["kind"], s["device"]): s for s in injection.sources}
        for name, k in ((dev["name"], k + 1) for k, dev in enumerate(devices.values())):
            white, flicker = by_device[("white", name)], by_device.get(("flicker", name))
            na = noise.trnoise_na(1e-23 * k, self.NT)
            self.assertEqual(white["psd"], 1e-23 * k)
            self.assertIn(f"Bw{name[1:]} {devices[name]['d']} {devices[name]['s']} I = "
                          f"{na!r}*{noise.held_noise_expression(self.NT, white['stream'], white['shift'])}", injection.lines)
            if flicker is not None:
                self.assertNotEqual(white["stream"], flicker["stream"])
                self.assertTrue(any(line.startswith(f"Bf{name[1:]} {devices[name]['d']} {devices[name]['s']} I = ")
                                   for line in injection.lines))
                self.assertIn(f"Bf{name[1:]}w f{name[1:]}w 0 V = 1.0*"
                              f"{noise.held_noise_expression(self.NT, flicker['stream'], flicker['shift'])}", injection.lines)
            else:
                self.assertFalse(any(line.startswith(f"Bf{name[1:]} ") for line in injection.lines))
        self.assertEqual((by_device[("white", "mdp1")]["stream"], by_device[("white", "mdp2")]["stream"]), (0, 1))
        self.assertEqual((by_device[("white", "mlm")]["stream"], by_device[("white", "mlr")]["stream"]), (2, 3))
        self.assertEqual((by_device[("white", "moutn")]["stream"], by_device[("white", "moutp")]["stream"]), (1, 2))
        self.assertEqual(sum(line.startswith("Rf") for line in injection.lines), 24 * 67)
        self.assertAlmostEqual(resistors[0]["psd"] * 87768.778854 / (4 * noise.K_B * 298.15), 1.0)
        self.assertEqual(resistors[1]["resistance"], 1030678.919)
        body = "\n".join(injection.dut_lines)
        self.assertIn("XRBIAS VDD nbias VSS ppolyf_u_1k r_length=85u r_width=1u\nBnrbias nbias vdd I = ", body)
        self.assertIn("XRF XIN XOUT VSS ppolyf_u_1k r_length=1000u r_width=1u\nBnrf xout xin I = ", body)
        self.assertLess(body.index(".subckt"), body.index("Bnrbias"))
        self.assertLess(body.index("Bnrf"), body.index(".ends"))
        self.assertEqual(len(injection.dut_lines), len(lines) + 2)

    def test_resistor_model_probe_deck(self):
        deck = noise.resistor_model_probe_deck(87768.778854, 2.4158e-5, 25.0)
        self.assertIn("Rlin lin 0 probe_body r=87768.778854", deck)
        self.assertIn("Rbeh beh 0 probe_body r='87768.778854*(1+0*abs(v(beh)))'", deck)
        self.assertIn("Rterm term 0 probe_term l=1u w=0.9704u", deck)
        self.assertIn("noise v(beh) ibeh dec 10 1e3 1e8 1", deck)
        self.assertNotIn("ppolyf_u_1k_body", deck)

    def test_resistor_reference_sums_component_powers(self):
        # Total output noise rolls off even without flicker. The component
        # columns vary independently of the total and of each other.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            path = work / "res.sp"
            path.touch()
            (work / "resn.txt").write_text("1e4 20e-9 10e-9 16e-9 3e-9 4e-9\n"
                                          "1e8 13e-9 5e-9 12e-9 0 0\n")
            resistor = noise.dut_resistors(dut.load_dut())[0]
            with patch.object(noise, "run_deck", return_value=(path, "v(p) = 80.0\nv(n) = 0.0")):
                ref = noise.resistor_reference(resistor, dut.NOMINAL, 24e-6, work)
            self.assertEqual(ref["flicker_psd"], (3e-9)**2 + (4e-9)**2)
            self.assertEqual(ref["thermal_psd"], (5e-9)**2 + (12e-9)**2)

    def test_resistor_model_probe_reads_measured_frequencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("lin", "beh", "term"):
                (work / f"{name}.txt").write_text("1e4 2e-9\n1e7 3e-9\n1e8 4e-9\n")
            with patch.object(noise, "run_deck"):
                result = noise.resistor_model_probe(88e3, 24e-6, 25.0, work)
            for name in ("lin", "beh", "term"):
                self.assertEqual(result[name], {"offset": (2e-9)**2, "thermal": (4e-9)**2})

    def test_injection_refuses_incomplete_inputs(self):
        with self.assertRaisesRegex(ValueError, "exactly one entry"):
            noise.dut_injection(self.summary()[:-1], dut.load_dut(), {"xrbias": 1.0, "xrf": 1.0}, 25.0, self.NT)
        with self.assertRaisesRegex(ValueError, "resistance"):
            noise.dut_injection(self.summary(), dut.load_dut(), {"xrbias": 1.0}, 25.0, self.NT)

    def test_dense_injection_is_refused_past_the_turn_count_of_the_engine(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        resistances = {"xrbias": 87768.778854, "xrf": 1030678.919}
        def dense(shift, nt, dense=True):
            return noise.dut_injection(self.summary(), lines, resistances, 25.0, nt, dense=dense, shift=shift)
        # Streams 5 and 7 end first, at this index.
        limit = 1_349_303_771
        with self.assertRaisesRegex(ValueError, "turn count"):
            dense(limit, 1.25e-9)
        self.assertEqual(len(dense(limit, 1.25e-9, dense=False).sources), 51)
        # The last of the 51 sources on those streams then starts 3 million
        # samples before it: inside it over 1.85 ms at a 1.25 ns hold (1.48
        # million holds), and at a quarter of that hold only over a shorter record.
        shift = limit - 52 * noise.SOURCE_SHIFT_STRIDE - 1_000_000
        coarse, fine = dense(shift, 1.25e-9), dense(shift, 0.3125e-9)
        ends = max(s["shift"] for s in fine.sources if s["stream"] in (5, 7))
        self.assertEqual(limit - ends, 3_000_006)
        coarse.check_reach(1.85002e-3)
        fine.check_reach(0.55002e-3)
        with self.assertRaisesRegex(ValueError, "turn count"):
            fine.check_reach(1.85002e-3)
        dense(shift, 0.3125e-9, dense=False).check_reach(1.85002e-3)
        def settling(injection, t_en):
            return noise.dut_settling_deck(dut.NOMINAL, fixture, lines, t_en, t_en + 2e-8, [], nt=injection.nt,
                                           source="held", stream=noise.DENSE_STREAMS, injection=injection, shift=shift)
        self.assertIn(" held_streams=dense ", settling(coarse, 1.85e-3))
        self.assertIn(" held_streams=dense ", settling(fine, 0.55e-3))
        with self.assertRaisesRegex(ValueError, "turn count"):
            settling(fine, 1.85e-3)
        # A deck without a shift reaches it by its length alone.
        still = dense(0, self.NT)
        self.assertIn(" held_streams=dense ", noise.dut_noise_deck(dut.NOMINAL, fixture, lines, self.NT, 6e-3,
                                                                   source="held", injection=still))
        with self.assertRaisesRegex(ValueError, "turn count"):
            noise.dut_noise_deck(dut.NOMINAL, fixture, lines, self.NT, 4.0, source="held", injection=still)

    def test_decks_carry_the_injection_and_stay_ineligible(self):
        fixture = dut.FIXTURES["N"]
        injection = self.injection()
        for deck in (noise.dut_noise_deck(dut.NOMINAL, fixture, dut.load_dut(), 2.5e-9, 6e-3, source="held", stream=2,
                                          injection=injection),
                     noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 6e-3, 6.12e-3, [], nt=2.5e-9,
                                             source="held", stream=2, injection=injection)):
            self.assertEqual(noise.deck_sources(deck), ("crystal", "devices", "resistors"))
            self.assertIn(" sources=crystal,devices,resistors\n", deck)
            self.assertIn("XRBIAS VDD nbias VSS ppolyf_u_1k r_length=85u r_width=1u", deck)
            self.assertIn(f"Bnrm n2 nrm V = {noise.trnoise_na(noise.thermal_psd(fixture.r_m, 25.0), 2.5e-9)!r}*"
                          f"{noise.held_noise_expression(2.5e-9, 2)}", deck)
            self.assertLess(deck.index("X1 vdd 0 xin xout en clk pierce_osc_v1"), deck.index("Bwdp2 xout x1.vtail I = "))
            self.assertLess(deck.index("Bwdp2 xout x1.vtail I = "), deck.index(".options method=trap"))
            self.assertNotIn("TRNOISE", deck)
            self.assertEqual(noise._row_excitation(deck), (True, False))
        plain = noise.dut_noise_deck(dut.NOMINAL, fixture, dut.load_dut(), 2.5e-9, 6e-3, source="held")
        self.assertEqual(noise.deck_sources(plain), ())
        self.assertNotIn("sources=", plain)
        self.assertNotIn("Bwdp2", plain)
        self.assertEqual(noise._row_excitation(plain), (True, False))
        stream = noise.device_streams([{"model": "nfet_03v3"}, {"model": "nfet_03v3"}, {"model": "pfet_03v3"},
                                       {"model": "pfet_03v3"}, {"model": "nfet_03v3"}])
        self.assertEqual(stream, [(0, 2), (1, 3), (2, 0), (3, 1), (0, 2)])

    def test_injection_must_match_requested_bandwidth(self):
        args = dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut()
        injection = self.injection()
        fine_nt = self.NT / 2
        with self.assertRaisesRegex(ValueError, "hold interval"):
            noise.dut_noise_deck(*args, fine_nt, 6e-3, source="held", injection=injection)
        with self.assertRaisesRegex(ValueError, "hold interval"):
            noise.dut_settling_deck(*args, 6e-3, 6.12e-3, [], nt=fine_nt, source="held", injection=injection)
        fine = noise.dut_injection(self.summary(), args[2], {"xrbias": 87768.778854, "xrf": 1030678.919},
                                   25.0, fine_nt)
        deck = noise.dut_noise_deck(*args, fine_nt, 6e-3, source="held", injection=fine)
        cards = [line for line in deck.splitlines() if "floor(time/" in line]
        self.assertEqual(len(cards), len(injection.sources) + 1)
        self.assertTrue(all(f"floor(time/{fine_nt!r})" in line and f"floor(time/{self.NT!r})" not in line
                            for line in cards))

    def test_injection_without_connected_crystal(self):
        args = dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 6e-3, 6.12e-3, []
        injection = self.injection()
        for options in ({}, {"nt": self.NT, "source": "held", "dangling": True}):
            with self.subTest(options=options):
                deck = noise.dut_settling_deck(*args, injection=injection, **options)
                self.assertEqual(noise.deck_sources(deck), ("devices", "resistors"))
                self.assertIn(f"injection_source=held injection_nt={self.NT!r}", deck)
                self.assertEqual(noise._row_excitation(deck), (True, False))
                quiet = noise.dut_settling_deck(*args, **options)
                self.assertEqual(noise._row_excitation(quiet), (False, False))

    def test_sources_on_one_stream_are_not_the_same_realization(self):
        sources = self.injection().sources
        self.assertEqual(noise.stream_correlation([{"stream": 0, "shift": 5}, {"stream": 0, "shift": 5}], 500)["worst_r"], 1.0)
        same_offset = noise.stream_correlation([{"stream": 0, "shift": 5}, {"stream": 3, "shift": 5}], 500)
        self.assertLess(abs(same_offset["worst_r"]), 0.06)
        result = noise.stream_correlation(sources, 20_000)
        self.assertEqual(result["pairs"], 301)
        self.assertLess(result["rms_r"], 0.01)
        self.assertLess(abs(result["worst_r"]), 0.04)


class CheaperSourceSet(unittest.TestCase):
    """The cheaper form of the 1/f networks: a native summer, one pole per
    octave and a section level below the engine's truncation floors, with the
    hold a whole number of the deck's steps."""

    A = 4.587e-16
    RESISTANCES = {"xrbias": 87768.778854, "xrf": 1030678.919}

    def test_native_summer_is_one_controlled_source_per_section(self):
        sections = noise.flicker_sections(self.A, 0.95, 2e-9)
        behavioural = noise.flicker_network_lines("fl", "d", self.A, 0.95, 2e-9, 1, "s", 3)
        native = noise.flicker_network_lines("fl", "d", self.A, 0.95, 2e-9, 1, "s", 3, summer="native")
        body = 1 + 2 * len(sections)
        # The input sequence, the sections and their initial condition are the recorded network's.
        self.assertEqual(native[:body], behavioural[:body])
        self.assertEqual(native[-1], behavioural[-1])
        self.assertEqual(native[body:-1], [f"Gfl{k} d s fl{k} 0 {gain!r}" for k, (_, gain, _, _) in enumerate(sections)])
        self.assertEqual(behavioural[body:-1],
                         ["Bfl d s I = " + "+".join(f"{gain!r}*v(fl{k})" for k, (_, gain, _, _) in enumerate(sections))])
        modulated = noise.flicker_network_lines("fl", "d", self.A, 0.95, 2e-9, 1, "s", 3, "m", summer="native")
        self.assertEqual(modulated[body:-1],
                         [*(f"Gfl{k} 0 fls fl{k} 0 {gain!r}" for k, (_, gain, _, _) in enumerate(sections)),
                          "Rfls fls 0 1", "Bfl d s I = v(m)*v(fls)"])
        with self.assertRaisesRegex(ValueError, "summer"):
            noise.flicker_network_lines("fl", "d", self.A, 0.95, 2e-9, summer="xspice")
        with self.assertRaisesRegex(ValueError, "summer"):
            noise.dut_injection([], dut.load_dut(), self.RESISTANCES, 25.0, 2.5e-9, summer="xspice")

    def test_level_scales_the_sections_and_not_the_output(self):
        level = noise.FLICKER_LEVEL_QUIET
        sections = noise.flicker_sections(self.A, 0.95, 2e-9)
        quiet = noise.flicker_network_lines("fl", "d", self.A, 0.95, 2e-9, 1, "s", 3, summer="native", level=level)
        self.assertEqual(quiet[0], f"Bflw flw 0 V = {level!r}*{noise.held_noise_expression(2e-9, 1, 3)}")
        gains = [float(line.split()[-1]) for line in quiet if line.startswith("Gfl")]
        self.assertEqual(len(gains), len(sections))
        for gain, (_, unit, _, _) in zip(gains, sections):
            self.assertAlmostEqual(gain * level / unit, 1.0)
        behavioural = noise.flicker_network_lines("fl", "d", self.A, 0.95, 2e-9, 1, "s", 3, level=level)
        self.assertTrue(behavioural[-2].startswith(f"Bfl d s I = {sections[0][1] / level!r}*v(fl0)+"))
        # The largest swing of a section's charge at a sample change stays
        # four decades below ngspice's chgtol (1e-14 C).
        swing = noise.FLICKER_CAPACITANCE * level * noise.HELD_SCALE * noise.HELD_TERMS
        self.assertLess(swing, 1e-14 * 1e-3)
        # The input is still a held source of the deck.
        self.assertTrue(noise.noise_enabled("\n".join(quiet)))
        for bad in (0.0, -1.0, math.inf):
            with self.assertRaisesRegex(ValueError, "level"):
                noise.flicker_network_lines("fl", "d", self.A, 0.95, 2e-9, level=bad)

    def test_one_pole_per_octave_follows_the_law_as_closely(self):
        self.assertEqual(noise.FLICKER_POLES_CHEAP, 1)
        for nt in (2.5e-9, 1.25e-9, 0.625e-9):
            for alpha in (0.95, 1.12):
                cheap = noise.flicker_ripple_db(self.A, alpha, nt, poles_per_octave=noise.FLICKER_POLES_CHEAP)
                dense = noise.flicker_ripple_db(self.A, alpha, nt)
                self.assertLessEqual(cheap, noise.FLICKER_RIPPLE_DB, (nt, alpha))
                self.assertLessEqual(cheap, dense, (nt, alpha))
                sections = noise.flicker_sections(self.A, alpha, nt, per_octave=noise.FLICKER_POLES_CHEAP)
                self.assertEqual(len(sections), 23)
                self.assertAlmostEqual(sections[0][0], noise.FLICKER_FMIN * 2.0 ** -noise.FLICKER_LOW_OCTAVES)
                self.assertAlmostEqual(sections[-1][0], noise.FLICKER_FMAX * 2.0 ** noise.FLICKER_HIGH_OCTAVES,
                                       delta=0.05 * sections[-1][0])
        self.assertEqual(noise.flicker_ripple_db(self.A, 0.95, 2e-9, poles_per_octave=noise.FLICKER_POLES_PER_OCTAVE),
                         noise.flicker_ripple_db(self.A, 0.95, 2e-9))

    def test_reference_is_the_exact_response_of_the_sections(self):
        nt = 2e-9
        band = {"fmin": 1e6, "fmax": 2e6, "per_octave": 1, "low_octaves": 0, "high_octaves": 0}
        sections = noise.flicker_sections(self.A, 0.95, nt, **band)
        self.assertEqual([round(pole) for pole, _, _, _ in sections], [1_000_000, 2_000_000])
        samples = [noise.held_sample(n, 1, 3) for n in range(3)]

        def section(pole: float, t: float) -> float:
            rate, value = 2.0 * math.pi * pole, 0.0
            index = int(t // nt)
            for n in range(index):
                value = samples[n] + (value - samples[n]) * math.exp(-rate * nt)
            return samples[index] + (value - samples[index]) * math.exp(-rate * (t - index * nt))

        times = [0.0, 0.5e-9, 2.5e-9, 3e-9, 4.5e-9]
        got = noise.flicker_network_reference(self.A, 0.95, nt, times, 1, 3, **band)
        self.assertEqual(got[0], 0.0)
        for t, value in zip(times[1:], got[1:]):
            expected = sum(gain * section(pole, t) for pole, gain, _, _ in sections)
            self.assertNotEqual(expected, 0.0)
            self.assertAlmostEqual(value / expected, 1.0, places=12)
        with self.assertRaisesRegex(ValueError, "ascending"):
            noise.flicker_network_reference(self.A, 0.95, nt, [1e-9, 0.5e-9], **band)

    def test_hold_is_a_whole_number_of_steps(self):
        cycle = dut.FIXTURES["N"].t_cycle
        self.assertEqual(noise.hold_steps(2.5e-9, cycle / 100), 6)
        self.assertEqual(noise.hold_steps(1.25e-9, cycle / 200), 6)
        self.assertEqual(noise.hold_steps(0.625e-9, cycle / 400), 6)
        self.assertEqual(noise.hold_steps(cycle / 20, cycle / 40), 2)
        for nt, tmax in ((2.5e-9, cycle / 40), (1e-9, cycle / 40), (0.4e-9, cycle / 100)):
            with self.assertRaisesRegex(ValueError, "whole number"):
                noise.hold_steps(nt, tmax)
        for nt, tmax in ((0.0, 1e-9), (1e-9, 0.0)):
            with self.assertRaisesRegex(ValueError, "positive"):
                noise.hold_steps(nt, tmax)

    def test_solver_points_and_their_accounting(self):
        t = [0.0, 1e-11, 3e-11, 1.03e-9, 2.03e-9, 3.03e-9, 3.5e-9]
        self.assertEqual(noise.uniform_span(t), (2, 5))
        self.assertEqual(noise.uniform_span([0.0, 1e-9, 2e-9]), (0, 2))
        with self.assertRaises(ValueError):
            noise.uniform_span([0.0, 1e-9])
        log = "Transient timepoints = 19268\nRejected timepoints = 11\n"
        self.assertEqual(noise.transient_points(log), {"accepted": 19268, "rejected": 11})
        with self.assertRaisesRegex(ValueError, "rusage"):
            noise.transient_points("Total analysis time (seconds) = 1.2\n")
        probe = noise.flicker_network_probe_deck(self.A, 0.95, 2.5e-9, 1e-4, 4e-10, tmax=4e-10, account=True,
                                                 interp=False, summer="native", level=noise.FLICKER_LEVEL_QUIET,
                                                 per_octave=noise.FLICKER_POLES_CHEAP)
        self.assertIn("tran 4e-10 0.0001 0 4e-10\nrusage all\nwrdata pf.txt v(n)", probe)
        self.assertNotIn(".options interp", probe)
        self.assertEqual(sum(line.startswith("Gfl") for line in probe.splitlines()), 23)
        with self.assertRaises(ValueError):
            noise.flicker_network_probe_deck(self.A, 0.95, 2.5e-9, 1e-4, 4e-10, tmax=5e-10)
        # The recorded probe is unchanged by the new options.
        self.assertIn(".options interp\n", noise.flicker_network_probe_deck(self.A, 0.95, 2e-9, 4e-3, 20e-9))
        self.assertIn("tran 2e-08 0.004 0 2e-09\nwrdata pf.txt v(n)",
                      noise.flicker_network_probe_deck(self.A, 0.95, 2e-9, 4e-3, 20e-9))

    def test_cheaper_injection_is_the_same_sources_in_another_form(self):
        lines, fixture = dut.load_dut(), dut.FIXTURES["N"]
        devices = noise.dut_devices("\n".join([*lines, noise.X1_CARD]))
        summary = [{"name": dev["name"], "thermal_psd": 1e-23 * (k + 1), "flicker_at_offset": 1e-21,
                    "flicker_fit": {"a": 1e-16, "alpha": 0.95 if dev["model"].startswith("nfet") else 1.12,
                                    "log_residual": 0.0}}
                   for k, dev in enumerate(devices)]
        recorded = noise.dut_injection(summary, lines, self.RESISTANCES, 25.0, 2.5e-9)
        cheap = noise.dut_injection(summary, lines, self.RESISTANCES, 25.0, 2.5e-9, summer="native",
                                    poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        # Every source keeps its level, stream and shift; only the networks' cards differ.
        self.assertEqual(cheap.sources, recorded.sources)
        self.assertEqual(cheap.dut_lines, recorded.dut_lines)
        self.assertEqual([line for line in cheap.lines if line.startswith("Bw")],
                         [line for line in recorded.lines if line.startswith("Bw")])
        networks = sum(source["kind"] == "flicker" for source in cheap.sources)
        self.assertEqual(networks, len(devices))
        self.assertEqual(sum(line.startswith("G") for line in cheap.lines), 23 * networks)
        self.assertEqual(sum(line.startswith("C") for line in cheap.lines), 23 * networks)
        self.assertEqual(sum(line.startswith("C") for line in recorded.lines), 67 * networks)
        # The only behavioural sources left are the held sequences.
        self.assertTrue(all("floor(time/" in line for line in cheap.lines if line.startswith("B")))
        self.assertEqual(sum(line.startswith("Bf") for line in cheap.lines), networks)
        self.assertEqual((cheap.summer, cheap.poles_per_octave, cheap.level), ("native", 1, 1e-9))
        self.assertEqual((recorded.summer, recorded.poles_per_octave, recorded.level), ("behavioural", 3, 1.0))
        args = dut.NOMINAL, fixture, lines
        deck = noise.dut_settling_deck(*args, 6e-3, 6.12e-3, [], nt=2.5e-9, tmax_per_cycle=100, source="held",
                                       injection=cheap)
        self.assertIn(" injection_source=held injection_nt=2.5e-09 flicker_summer=native "
                      "flicker_poles_per_octave=1 flicker_level=1e-09 sources=crystal,devices,resistors\n", deck)
        self.assertEqual(noise.deck_sources(deck), ("crystal", "devices", "resistors"))
        self.assertEqual(noise._row_excitation(deck), (True, False))
        self.assertNotIn("flicker_summer", noise.dut_settling_deck(*args, 6e-3, 6.12e-3, [], nt=2.5e-9,
                                                                   source="held", injection=recorded))
        # Nothing in a deck with quiet sections refines the step at a sample
        # change, so its hold must be a whole number of maximum steps.
        with self.assertRaisesRegex(ValueError, "whole number"):
            noise.dut_settling_deck(*args, 6e-3, 6.12e-3, [], nt=2.5e-9, tmax_per_cycle=40, source="held",
                                    injection=cheap)
        with self.assertRaisesRegex(ValueError, "whole number"):
            noise.dut_noise_deck(*args, 2.5e-9, 6e-3, 120, source="held", injection=cheap)
        noise.dut_noise_deck(*args, 2.5e-9, 6e-3, 100, source="held", injection=cheap)
        even = noise.dut_injection(summary, lines, self.RESISTANCES, 25.0, fixture.t_cycle / 20, summer="native",
                                   poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        noise.dut_settling_deck(*args, 6e-3, 6.12e-3, [], nt=fixture.t_cycle / 20, tmax_per_cycle=40, source="held",
                                injection=even)
        # The recorded 1 V decks keep building at any step: the engine refines their sample changes.
        noise.dut_settling_deck(*args, 6e-3, 6.12e-3, [], nt=2.5e-9, tmax_per_cycle=40, source="held",
                                injection=recorded)


class OutputChainDeck(unittest.TestCase):
    """The output chain driven by one recorded period of the crystal node: the
    deck, its periodic drive, and the modulator that makes the chain's sources
    cyclostationary."""

    T = tuple(k * 1.0e-9 for k in range(50))
    Y = tuple(1.0 + math.sin(0.1 * k) for k in range(50))

    def records(self) -> list[dict]:
        return [
            {"kind": "flicker", "device": "moutn", "a": 1.156e-17, "alpha": 0.95, "psd": 1.8e-21, "stream": 3,
             "shift": 3 * noise.SOURCE_SHIFT_STRIDE},
            {"kind": "white", "device": "moutn", "psd": 1.86e-23, "stream": 1, "shift": 2 * noise.SOURCE_SHIFT_STRIDE},
            {"kind": "white", "device": "mb1n", "psd": 5.5e-24, "stream": 0, "shift": 5 * noise.SOURCE_SHIFT_STRIDE},
        ]

    def test_chain_instances_and_the_recorded_drive(self):
        devices = noise.buffer_devices(dut.load_dut())
        self.assertEqual([dev["name"] for dev in devices], list(noise.BUFFER_DEVICES))
        self.assertEqual((devices[0]["d"], devices[0]["g"], devices[0]["s"], devices[0]["b"]), ("x1.nb1", "xout", "0", "0"))
        self.assertEqual((devices[-1]["d"], devices[-1]["g"], devices[-1]["s"]), ("clk", "x1.nand", "vdd"))
        self.assertEqual(devices[7]["name"], "mndd")
        with self.assertRaisesRegex(ValueError, "output chain"):
            noise.buffer_devices([line for line in dut.load_dut() if not line.startswith("MOUTN")])
        self.assertEqual(noise.drive_period(self.T[-40:], self.Y[-40:]), 40e-9)
        drive = noise.drive_lines(self.T[-40:], self.Y[-40:])[0]
        self.assertTrue(drive.startswith(f"Vdrive xout 0 PWL(0.0 {self.Y[10]!r} 1e-09 {self.Y[11]!r} "))
        spacing = (self.T[49] - self.T[10]) / 39
        self.assertTrue(drive.endswith(f" {39 * spacing!r} {self.Y[49]!r} {len(self.Y[-40:]) * spacing!r} {self.Y[10]!r}) r=0"))
        with self.assertRaises(ValueError):
            noise.drive_lines(self.T[:2], self.Y[:2])

    def test_modulator_is_a_staircase_of_unit_mean_square(self):
        root2 = math.sqrt(2.0)
        line = noise.profile_modulator("m1", [4.0, 0.0, 4.0, 0.0], 8e-9)[0]
        self.assertEqual(line, f"Vm1 m1 0 PWL(0.0 {root2!r} 2e-09 {root2!r} 2e-09 0.0 4e-09 0.0 "
                               f"4e-09 {root2!r} {3 * 2e-9!r} {root2!r} {3 * 2e-9!r} 0.0 8e-09 0.0) r=0")
        for profile in ([4.0, 0.0, 4.0, 0.0], [1e-23, 5e-24, 0.0, 3e-23], [3e-24] * 40):
            points = noise.profile_modulator("m", profile, 1e-8)[0].split("PWL(")[1][:-len(") r=0")]
            steps = [float(value) for value in points.split()[1::2]][::2]
            width = 1e-8 / len(profile)
            self.assertEqual([float(at) for at in points.split()[0::2]],
                             [((k + 1) // 2) * width for k in range(2 * len(profile))])
            mean = sum(profile) / len(profile)
            self.assertEqual(steps, [math.sqrt(p / mean) for p in profile])
            self.assertAlmostEqual(sum(v * v for v in steps) / len(steps), 1.0)
        with self.assertRaises(ValueError):
            noise.profile_modulator("m", [0.0, 0.0], 1e-8)
        modulated = noise.flicker_network_lines("fl", "d", 4.587e-16, 0.95, 2e-9, 1, "s", 3, "m")
        sections = noise.flicker_sections(4.587e-16, 0.95, 2e-9)
        self.assertEqual(modulated[3 + 2 * 66], "Bfl d s I = v(m)*(" + "+".join(
            f"{gain!r}*v(fl{k})" for k, (_, gain, _, _) in enumerate(sections)) + ")")

    def test_chain_deck_is_stationary_or_cyclostationary(self):
        fixture = dut.FIXTURES["N"]
        na = noise.trnoise_na(1.86e-23, 2.5e-9)
        na1 = noise.trnoise_na(5.5e-24, 2.5e-9)
        stationary = noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                                       self.records(), 100, 2.5e-9, 10050)
        self.assertIn("* dut=pierce_osc_v1 mos=typical passives=res_typical,mimcap_typical nt=2.5e-09 sources=chain\n",
                      stationary)
        self.assertNotIn("modulated", stationary)
        self.assertIn("MB1N x1.nb1 xout 0 0 nfet_03v3 w=1.5e-06 l=5e-07 m=1.0", stationary)
        self.assertIn("MNDD x1.nand x1.nb2 x1.n4 0 nfet_03v3 w=4e-06 l=5e-07 m=1.0", stationary)
        self.assertIn("MOUTP clk x1.nand vdd vdd pfet_03v3 w=1.6e-05 l=5e-07 m=1.0", stationary)
        self.assertIn("VEN en 0 {vdd_val}", stationary)
        self.assertIn("Cload clk 0 5e-14", stationary)
        self.assertIn("Ein nin 0 clk 0 1", stationary)
        self.assertIn("Vdrive xout 0 PWL(0.0 ", stationary)
        self.assertIn(f"Bwoutn clk 0 I = {na!r}*{noise.held_noise_expression(2.5e-9, 1, 2 * noise.SOURCE_SHIFT_STRIDE)}\n",
                      stationary)
        self.assertIn(f"Bwb1n x1.nb1 0 I = {na1!r}*{noise.held_noise_expression(2.5e-9, 0, 5 * noise.SOURCE_SHIFT_STRIDE)}\n",
                      stationary)
        self.assertTrue(any(line.startswith("Bfoutn clk 0 I = 6.") and line.count("v(foutn") == 67
                            for line in stationary.splitlines()))
        self.assertNotIn("Bfb1n", stationary)
        self.assertNotIn("\nVm", stationary)
        self.assertNotIn("TRNOISE", stationary)
        self.assertIn("tran 4.166666666666667e-10 0.000460625 0 4.166666666666667e-10", stationary)
        self.assertIn("let clkj = v(clk)[100500,1105500]", stationary)
        finer = noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:], [], 200, 1.25e-9,
                                  10050, export_per_cycle=200)
        self.assertRegex(finer, r"\ntran 2\.0833333333333\d*e-10 0\.000460625 0 2\.0833333333333\d*e-10\n")
        self.assertIn("let clkj = v(clk)[201000,2211000]", finer)
        self.assertIn("wrdata jit.txt clkj clkfj", stationary)
        self.assertEqual(noise._row_excitation(stationary), (True, True))
        deterministic = noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                                          [], 200, 1.25e-9, 10050)
        self.assertIn(" nt=1.25e-09\n", deterministic)
        self.assertNotIn(" sources=", deterministic)
        self.assertNotIn("\nB", deterministic)
        self.assertNotIn(".ic", deterministic)
        self.assertEqual(noise._row_excitation(deterministic), (False, False))
        flat = {"thermal": [1e-24] * 40, "flicker": [1e-22] * 40}
        profiles = {"moutn": {"thermal": [4e-23, 1e-23] * 20, "flicker": [2e-21, 6e-21] * 20}, "mb1n": flat}
        cyclo = noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                                  self.records(), 100, 2.5e-9, 10050, profiles=profiles)
        self.assertIn(" nt=2.5e-09 sources=chain modulated\n", cyclo)
        self.assertIn("Bfoutn clk 0 I = v(mfoutn)*", cyclo)
        self.assertIn(f"Bwoutn clk 0 I = {na!r}*{noise.held_noise_expression(2.5e-9, 1, 2 * noise.SOURCE_SHIFT_STRIDE)}*v(mwoutn)\n",
                      cyclo)
        self.assertTrue(any(line.startswith("Bfoutn clk 0 I = v(mfoutn)*") for line in cyclo.splitlines()))
        self.assertIn(f"Bwb1n x1.nb1 0 I = {na1!r}*{noise.held_noise_expression(2.5e-9, 0, 5 * noise.SOURCE_SHIFT_STRIDE)}*v(mwb1n)\n",
                      cyclo)
        self.assertNotIn("Vmfb1n", cyclo)
        self.assertIn(f"Vmwoutn mwoutn 0 PWL(0.0 {math.sqrt(1.6)!r} ", cyclo)
        self.assertIn(f"Vmfoutn mfoutn 0 PWL(0.0 {math.sqrt(0.5)!r} ", cyclo)
        self.assertIn("Vmwb1n mwb1n 0 PWL(0.0 1.0 ", cyclo)
        self.assertEqual(cyclo.count(") r=0"), 4)
        self.assertEqual(noise._row_excitation(cyclo), (True, True))
        with self.assertRaisesRegex(ValueError, "chain's instances"):
            noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                              [{"kind": "white", "device": "mdp1", "psd": 1e-23, "stream": 0, "shift": 7}],
                              100, 2.5e-9, 10050)
        with self.assertRaisesRegex(ValueError, "white record"):
            noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                              self.records()[:1], 100, 2.5e-9, 10050)

    def test_chain_deck_refuses_a_record_past_the_turn_count_of_the_engine(self):
        # The white source of MOUTN on dense stream 5, 100,000 samples before
        # the stream's last index, and its 1/f network on stream 7.
        limit = 1_349_303_771
        def deck(cycles, white=limit - 100_000, flicker=0):
            first, second, third = self.records()
            records = [dict(first, stream=7, shift=flicker), dict(second, stream=5, shift=white), third]
            return noise.buffer_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), self.T[-40:], self.Y[-40:],
                                     records, 100, 2.5e-9, cycles)
        # 1,100 periods are 18,333 holds of 2.5 ns, and 11,055 are 184,250.
        self.assertIn(f"+{limit - 100_000})*10)*67867967", deck(1000))
        with self.assertRaisesRegex(ValueError, "turn count"):
            deck(10050)
        with self.assertRaisesRegex(ValueError, "turn count"):
            deck(10050, white=0, flicker=limit - 100_000)
        self.assertIn("sources=chain", deck(10050, white=limit - 200_000, flicker=limit - 200_000))

    def test_chain_deck_takes_the_quiet_form(self):
        # The cheaper form of the 1/f networks in the chain deck: the same
        # sources in the native summer at one pole per octave and 1 nV
        # sections, the form of the candidate's decks. The defaults are the
        # recorded cells (their hashes, below), and at a level other than 1 V
        # the hold must be a whole number of maximum steps.
        fixture = dut.FIXTURES["N"]
        quiet = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        deck = noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                                 self.records(), 100, 2.5e-9, 10050, **quiet)
        self.assertIn(" nt=2.5e-09 sources=chain flicker_summer=native flicker_poles_per_octave=1 flicker_level=1e-09\n", deck)
        recorded = noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                                     self.records(), 100, 2.5e-9, 10050)
        self.assertNotIn("flicker_summer", recorded)
        a, alpha = self.records()[0]["a"], self.records()[0]["alpha"]
        sections = noise.flicker_sections(a, alpha, 2.5e-9, per_octave=noise.FLICKER_POLES_CHEAP)
        self.assertEqual(len(sections), 23)
        self.assertEqual([f"Gfoutn{k} clk 0 foutn{k} 0 {gain / noise.FLICKER_LEVEL_QUIET!r}" for k, (_, gain, _, _) in enumerate(sections)],
                         [line for line in deck.splitlines() if line.startswith("Gfoutn")])
        self.assertIn("Bfoutnw foutnw 0 V = 1e-09*" + noise.held_noise_expression(2.5e-9, 3, 3 * noise.SOURCE_SHIFT_STRIDE), deck)
        self.assertIn(".ic " + " ".join(f"V(foutn{k})=0" for k in range(23)), deck)
        self.assertFalse(any(line.startswith("Bfoutn ") for line in deck.splitlines()))
        self.assertEqual(noise._row_excitation(deck), (True, True))
        # The white sources and the drive are the recorded deck's.
        self.assertEqual([line for line in deck.splitlines() if line.startswith("Bw")],
                         [line for line in recorded.splitlines() if line.startswith("Bw")])
        # The modulator product of the cyclostationary chain in the native form.
        flat = {"thermal": [1e-24] * 40, "flicker": [1e-22] * 40}
        profiles = {"moutn": {"thermal": [4e-23, 1e-23] * 20, "flicker": [2e-21, 6e-21] * 20}, "mb1n": flat}
        cyclo = noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                                  self.records(), 100, 2.5e-9, 10050, profiles=profiles, **quiet)
        self.assertIn(" nt=2.5e-09 sources=chain modulated flicker_summer=native", cyclo)
        self.assertEqual([f"Gfoutn{k} 0 foutns foutn{k} 0 {gain / noise.FLICKER_LEVEL_QUIET!r}" for k, (_, gain, _, _) in enumerate(sections)],
                         [line for line in cyclo.splitlines() if line.startswith("Gfoutn")])
        self.assertIn("Rfoutns foutns 0 1\nBfoutn clk 0 I = v(mfoutn)*v(foutns)", cyclo)
        # A quiet network is integrated at the deck's step: the hold divides it or the deck is refused.
        self.assertEqual(noise.hold_steps(2.5e-9, fixture.t_cycle / 100), 6)
        with self.assertRaisesRegex(ValueError, "whole number"):
            noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                              self.records(), 40, 2.5e-9, 10050, export_per_cycle=40, **quiet)
        with self.assertRaisesRegex(ValueError, "unknown flicker summer"):
            noise.buffer_deck(dut.NOMINAL, fixture, dut.load_dut(), self.T[-40:], self.Y[-40:],
                              self.records(), 100, 2.5e-9, 10050, summer="diode")

    def test_recorded_grid_cells_compose_to_their_hashes(self):
        # The cells of the noise record (sections 19 to 21) from the committed
        # source table and drive: ``decks`` refuses a cell whose SHA-256 is not
        # the recorded one, so a change to a deck's bytes fails here.
        path = Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "chain_grid.py"
        spec = importlib.util.spec_from_file_location("chain_grid", path)
        grid = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(grid)
        self.assertEqual([(directory, hold, suffix) for directory, _, hold, suffix, _ in grid.GRIDS],
                         [("batch-grid", None, ""), ("batch-grid-t800", None, ""),
                          ("batch-grid-hold", 2.5e-9, "_h2500ps"), ("batch-grid-quiet", 2.5e-9, "_q")])
        cycle = dut.FIXTURES["N"].t_cycle
        for _, cells, hold, suffix, form in grid.GRIDS:
            built = grid.decks(cells, hold, suffix, form)
            self.assertEqual(list(built), [f"chain_t{steps}_x{export}{suffix}" for steps, export, _, _ in cells])
            for (steps, export, timeout_s, _), (deck, timeout) in zip(cells, built.values()):
                self.assertEqual(timeout, timeout_s)
                self.assertGreaterEqual(export, 100)
                self.assertLessEqual(export, steps)
                # A cell halves the hold with the step, or keeps one hold at every step.
                self.assertEqual(noise.hold_steps(grid.HOLD_S[steps] if hold is None else hold, cycle / steps),
                                 6 if hold is None else 6 * steps // 100)
                self.assertIn("wrdata jit.txt", deck)
                self.assertEqual("flicker_level=1e-09" in deck, form is not None)
        # The quiet series is the one-hold series' steps and exports in the cheaper form.
        self.assertEqual([(steps, export) for steps, export, _, _ in grid.QUIET_CELLS[1:]],
                         [(steps, export) for steps, export, _, _ in grid.SAME[1:]])
        self.assertEqual(grid.QUIET, dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP,
                                          level=noise.FLICKER_LEVEL_QUIET))
        # The one-hold series starts from the recorded T/100 cell: its hold is that cell's.
        self.assertEqual(grid.SAME_HOLD_S, grid.HOLD_S[100])
        with self.assertRaisesRegex(SystemExit, "differs from the recorded"):
            grid.decks(((100, 100, 800.0, ""),))
        with patch.object(grid, "HOLD_S", {**grid.HOLD_S, 800: 0.3e-9}), \
                self.assertRaisesRegex(SystemExit, "differs from the recorded"):
            grid.decks(grid.FINE)
        with patch.object(grid, "QUIET", {**grid.QUIET, "level": 1.0}), \
                self.assertRaisesRegex(SystemExit, "differs from the recorded"):
            grid.decks(grid.QUIET_CELLS, grid.SAME_HOLD_S, "_q", grid.QUIET)


class SeededStart(unittest.TestCase):
    """A seed that starts the candidate at its settled amplitude, the
    halved-step comparison of two settling records, and the seeded decks of
    the noise record (section 23) at their recorded hashes."""

    def _deck(self, **options):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        windows = noise.settling_windows(2.0e-3, 2.5e-4, fixture)
        return noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 2.0e-3, 2.12e-3, windows,
                                       nt=2.5e-9, source="held", jitter_filter="digital", **options)

    def test_seed_is_the_settled_peak_motional_current(self):
        self.assertEqual(noise.settled_seed(), noise.SETTLED_SEED_A)
        self.assertAlmostEqual(noise.settled_seed(), math.sqrt(2.0) * noise.SETTLED_IRMS_A)
        self.assertAlmostEqual(noise.SETTLED_IRMS_A, 0.5 * (2.737075e-3 + 2.737086e-3), delta=1e-12)

    def test_default_seed_leaves_the_decks_unchanged(self):
        fixture = dut.FIXTURES["N"]
        card = f"Iseed n1 xin PWL(0 {dut.I_SEED!r} {dut.T_RELEASE!r} 0)"
        self.assertEqual(dut.crystal_lines(fixture), [f"Lm xin n1 {fixture.l_m!r} ic=0", f"Cm n1 n2 {fixture.c_m!r}",
                                                      f"Rm n2 xout {fixture.r_m!r}", f"C0 xin xout {fixture.c_0!r}", card])
        self.assertEqual(dut.crystal_lines(fixture), dut.crystal_lines(fixture, seed_a=dut.I_SEED))
        self.assertEqual(noise.crystal_noise_lines(fixture, 25.0, 2.5e-9, "held"),
                         noise.crystal_noise_lines(fixture, 25.0, 2.5e-9, "held", seed_a=dut.I_SEED))
        self.assertIn(card, noise.crystal_noise_lines(fixture, 25.0, 2.5e-9, "held"))
        plain = self._deck()
        self.assertEqual(plain, self._deck(seed_a=dut.I_SEED))
        self.assertNotIn(" seed=", plain)

    def test_seeded_deck_is_the_inductors_ic_under_uic(self):
        seed = noise.settled_seed()
        fixture = dut.FIXTURES["N"]
        self.assertEqual(dut.crystal_lines(fixture, seed_a=seed),
                         [f"Lm xin n1 {fixture.l_m!r} ic={seed!r}", f"Cm n1 n2 {fixture.c_m!r}",
                          f"Rm n2 xout {fixture.r_m!r}", f"C0 xin xout {fixture.c_0!r}"])
        plain, seeded = self._deck().splitlines(), self._deck(seed_a=seed).splitlines()
        self.assertEqual(len(plain), len(seeded) + 1)
        self.assertEqual(set(a for a in plain if a not in seeded),
                         {f"Lm xin n1 {fixture.l_m!r} ic=0",
                          f"tran {fixture.t_cycle / 40!r} 0.00212 0 {fixture.t_cycle / 40!r}",
                          f"Iseed n1 xin PWL(0 {dut.I_SEED!r} {dut.T_RELEASE!r} 0)",
                          next(a for a in plain if a.startswith("* dut="))})
        self.assertEqual(set(b for b in seeded if b not in plain),
                         {f"Lm xin n1 {fixture.l_m!r} ic={seed!r}",
                          f"tran {fixture.t_cycle / 40!r} 0.00212 0 {fixture.t_cycle / 40!r} uic",
                          next(b for b in seeded if b.startswith("* dut="))})
        header = next(b for b in seeded if b.startswith("* dut="))
        self.assertEqual(header, next(a for a in plain if a.startswith("* dut=")) + f" seed={seed!r} uic")
        self.assertNotIn("Iseed", seeded)
        # The deterministic and the dangling decks take the seed as well.
        for options in ({}, dict(nt=2.5e-9, source="held", dangling=True)):
            deck = noise.dut_settling_deck(dut.NOMINAL, fixture, dut.load_dut(), 2.0e-3, 2.12e-3, [],
                                           seed_a=2e-3, **options).splitlines()
            self.assertIn(f"Lm xin n1 {fixture.l_m!r} ic=0.002", deck)
            self.assertNotIn("Iseed", "\n".join(deck))
            self.assertTrue(next(line for line in deck if line.startswith("tran ")).endswith(" uic"))
            self.assertIn(" seed=0.002 uic", deck[1])

    def test_seed_must_be_positive_and_finite(self):
        for bad in (0.0, -1e-3, math.nan, math.inf):
            with self.assertRaisesRegex(ValueError, "seed current"):
                self._deck(seed_a=bad)

    def test_step_convergence_compares_the_filtered_rms(self):
        def record(rms, settled=True, status="incomplete"):
            return {"jitter": {"rms_ps": rms, "status": status}, "settled": settled}

        pair = noise.step_convergence(record(10.0), record(10.4))
        self.assertAlmostEqual(pair["relative_change"], 0.4 / 10.4)
        self.assertEqual((pair["coarse_rms_ps"], pair["fine_rms_ps"], pair["tolerance"]), (10.0, 10.4, 0.05))
        self.assertEqual((pair["within_tolerance"], pair["settled"], pair["status"]), (True, [True, True], ["incomplete"] * 2))
        self.assertTrue(noise.step_convergence(record(10.0), record(9.5))["within_tolerance"])
        self.assertFalse(noise.step_convergence(record(10.0), record(10.6))["within_tolerance"])
        self.assertFalse(noise.step_convergence(record(10.0), record(9.4))["within_tolerance"])
        self.assertEqual(noise.step_convergence(record(10.0), record(10.4), tolerance=0.03)["within_tolerance"], False)
        unsettled = noise.step_convergence(record(10.0, settled=False), record(10.4))
        self.assertEqual(unsettled["settled"], [False, True])
        self.assertTrue(unsettled["within_tolerance"])
        with self.assertRaisesRegex(ValueError, "tolerance"):
            noise.step_convergence(record(10.0), record(10.4), tolerance=1.0)

    def test_step_convergence_for_exact_periods(self):
        jitter = noise.period_jitter([n * 2**-25 for n in range(10001)])
        self.assertEqual((jitter["periods"], jitter["rms_ps"]), (10000, 0.0))
        coarse = {"jitter": {**jitter, "status": "incomplete"}, "settled": False}
        fine = {"jitter": {**jitter, "status": "pass"}, "settled": True}
        pair = noise.step_convergence(coarse, fine)
        self.assertEqual(pair["relative_change"], 0.0)
        self.assertTrue(pair["within_tolerance"])
        self.assertEqual(pair["settled"], [False, True])
        self.assertEqual(pair["status"], ["incomplete", "pass"])

        noisy = {"jitter": {"rms_ps": 1.0, "status": "pass"}, "settled": True}
        for records in ((coarse, noisy), (noisy, fine)):
            pair = noise.step_convergence(*records)
            self.assertEqual(pair["relative_change"], 1.0)
            self.assertFalse(pair["within_tolerance"])

    def test_recorded_seeded_decks_compose_to_their_hashes(self):
        # The decks of the noise record's section 23: ``decks`` refuses one
        # whose SHA-256 prefix is not the recorded one, so a change to a
        # deck's bytes fails here.
        path = Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "seeded_pair.py"
        spec = importlib.util.spec_from_file_location("seeded_pair", path)
        pair = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pair)
        built = pair.decks()
        self.assertEqual(list(built), [unit_id for unit_id, *_ in pair.DECKS])
        cycle = dut.FIXTURES["N"].t_cycle
        for unit_id, steps, sources, timeout_s, recorded in pair.DECKS:
            deck, timeout = built[unit_id]
            self.assertEqual(timeout, timeout_s)
            self.assertEqual(hashlib.sha256(deck.encode()).hexdigest()[:16], recorded)
            lines = deck.splitlines()
            header = next(line for line in lines if line.startswith("* dut="))
            self.assertIn(f" jitter_filter=digital seed={noise.settled_seed()!r} uic jit_per_cycle={steps}", header)
            self.assertIn(f"tran {cycle / steps!r} {pair.T_EN_S + 0.12e-3!r} 0 {cycle / steps!r} uic", lines)
            self.assertIn(f"Lm xin n1 {dut.FIXTURES['N'].l_m!r} ic={noise.settled_seed()!r}", lines)
            self.assertNotIn("Iseed", deck)
            self.assertEqual(noise.hold_steps(pair.HOLD_S[steps], cycle / steps), 6)
            self.assertEqual("Bnrm n2 nrm V" in deck, sources in ("crystal", "all"))
            self.assertEqual("sources=crystal,devices,resistors" in deck, sources == "all")
            self.assertEqual(noise.deck_outputs(deck), ["ss.txt", "jit.txt"])
        # T/200 halves the step and the hold of T/100 and doubles the export.
        self.assertEqual(pair.HOLD_S, {100: 2.5e-9, 200: 1.25e-9})
        self.assertEqual([(unit_id, steps, sources) for unit_id, steps, sources, _, _ in pair.DECKS],
                         [("seed_t100_det", 100, None), ("seed_t200_det", 200, None),
                          ("seed_t100_mot", 100, "crystal"), ("seed_t200_mot", 200, "crystal"),
                          ("seed_t100_all", 100, "all"), ("seed_t200_all", 200, "all")])
        self.assertEqual(pair.QUIET, dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP,
                                          level=noise.FLICKER_LEVEL_QUIET))
        for _, members, _ in pair.JOBS:
            self.assertLessEqual(sum(built[name][1] for name in members) + noise.KLT_RESERVE_S, noise.KLT_SIMLONG_JOB_S)
        self.assertEqual(pair.JOBS[0][1], ("seed_t100_det", "seed_t200_det", "seed_t100_mot", "seed_t200_mot"))
        self.assertEqual([members for _, members, _ in pair.JOBS[1:]], [("seed_t100_all",), ("seed_t200_all",)])
        with self.assertRaisesRegex(ValueError, "unknown source set"):
            pair.deck(100, "devices")
        with patch.object(pair, "DECKS", pair.DECKS[:1] + (("seed_t200_det", 200, None, 2000.0, "0" * 16),)
                          + pair.DECKS[2:]), self.assertRaisesRegex(SystemExit, "differs from the recorded"):
            pair.decks()

    def test_offset_record_covers_each_seeded_source_at_both_holds(self):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        spec = importlib.util.spec_from_file_location("seeded_pair", directory / "seeded_pair.py")
        pair = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pair)
        expected = []
        for steps in (100, 200):
            hold = pair.HOLD_S[steps]
            expected.append((steps, hold, "Rm", "motional", 0, 0))
            for s in pair.device_injection(dut.load_dut(), hold).sources:
                expected.append((steps, hold, s["device"], s["kind"], s["stream"], s["shift"]))
        with (directory / "shifted-source-levels-20261223.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertCountEqual([(int(r["steps_per_cycle"]), float(r["hold_s"]), r["device"], r["source"],
                                int(r["stream"]), int(r["shift_samples"])) for r in rows], expected)
        for row in rows:
            gain_db = 20 * math.log10(float(row["amplitude_gain"]))
            self.assertAlmostEqual(gain_db + float(row["fit_level_db"]), 0.0, delta=1e-5)
            self.assertAlmostEqual(gain_db + float(row["holdout_level_db"]),
                                   float(row["corrected_holdout_db"]), delta=2e-5)


class SettledRecords(unittest.TestCase):
    """The settled records of the noise record's section 26: realizations of
    the held sources, the saved-vector list, the pooled fleet request and the
    pooled phase-noise estimate."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("settled_records", directory / "settled_records.py")
            cls.records = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.records)

    def test_a_realization_shifts_every_source_of_the_deck(self):
        options = self.records.unit_options()
        first, second = (self.records.seeded_pair.deck(**options[self.records.phase_unit(r)]) for r in (1, 2))
        def shifts(deck):
            # Each source writes its shift eight times: two readings of four hash terms.
            found = re.findall(r"sin\(\(floor\(time/1\.25e-09\)\+(\d+)\)", deck)
            self.assertEqual(found, [s for s in found[::8] for _ in range(8)])
            return [int(s) for s in found[::8]]
        a, b = shifts(first), shifts(second)
        self.assertEqual(len(a), 48)
        self.assertEqual({y - x for x, y in zip(a, b)}, {noise.REALIZATION_STRIDE})
        self.assertEqual(min(a), noise.REALIZATION_STRIDE)
        # No two sources, in one realization or the next, read one span of a stream.
        samples = round(self.records.T_PHASE_S / 1.25e-9)
        self.assertLess(max(a) + samples, min(b))
        self.assertIn(f" source_shift={noise.REALIZATION_STRIDE} ", first)
        strip = re.compile(r"\+\d+\)|source_shift=\d+")
        self.assertEqual(strip.sub("", first), strip.sub("", second))

    def test_injection_and_crystal_share_the_realization(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        injection = self.records.seeded_pair.device_injection(lines, 2.5e-9, 7)
        with self.assertRaisesRegex(ValueError, "realization differs"):
            noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 5e-5, 5.1e-5, [], nt=2.5e-9, source="held",
                                    tmax_per_cycle=100, injection=injection)
        with self.assertRaisesRegex(ValueError, "only a held source"):
            noise.crystal_noise_lines(fixture, 25.0, 2.5e-9, "trnoise", shift=7)

    def test_saved_vectors_are_the_ones_the_exports_read(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        def deck(**options):
            return noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 5e-4, 5.1e-4, [(1e-4, 2e-4)],
                                           jit_cycles=600, node_vectors=("x1.ndl",), **options).splitlines()
        plain, saved = deck(), deck(save_exports=True)
        line = "save v(xin) v(xout) v(clk) i(lm) i(vdd) v(clkf) v(x1.ndl)"
        self.assertEqual([x for x in saved if x != line], plain)
        self.assertLess(saved.index("print v(vdd)"), saved.index(line))
        self.assertTrue(saved[saved.index(line) + 1].startswith("tran "))

    def test_pool_request_states_its_wall_bound(self):
        units = [{"id": f"u{k}", "deck": f"u{k}.spice", "outputs": ["a.txt"], "timeout_s": 3000.0} for k in range(4)]
        request = noise.klt_request(units, max_workers=4, image_profile="sim", job_timeout_s=3500.0)
        self.assertEqual(request["batch"]["job_timeout_s"], 3500.0)
        self.assertEqual(request["options"]["max_workers"], 4)
        self.assertNotIn("job_timeout_s", noise.klt_request(units, max_workers=4)["batch"])
        for options in (dict(max_workers=3, job_timeout_s=3500.0), dict(max_workers=4, job_timeout_s=3601.0),
                        dict(max_workers=4, job_timeout_s=3100.0),
                        dict(max_workers=4, job_timeout_s=3500.0, backend="local")):
            with self.assertRaises(ValueError):
                noise.klt_request(units, **{"image_profile": "sim", **options})

    def test_jobs_hold_every_unit_once_in_full_pools(self):
        members = [name for job in self.records.JOBS.values() for name in job]
        self.assertEqual(members, list(self.records.unit_options()))
        self.assertEqual({len(job) for job in self.records.JOBS.values()}, {self.records.POOL})
        self.assertGreaterEqual(self.records.REALIZATIONS, noise.MIN_SPECTRA)

    def test_recorded_rows_are_of_the_composed_decks(self):
        rows, states = self.records.recorded(), self.records.recorded(self.records.STATES)
        self.assertEqual(list(rows), list(states))
        self.assertLessEqual(set(self.records.JOBS["series"]), set(rows))
        self.assertEqual(len(self.records.phase_records(rows)), self.records.REALIZATIONS)
        for name, row in rows.items():
            digest = noise.hashlib.sha256(self.records.deck(name).encode()).hexdigest()
            self.assertEqual((row["status"], row["deck_sha256"]), ("pass", digest[:16]), name)

    def test_grid_edges_are_the_crossings_of_the_export(self):
        step, period = 2.0833333333e-10, 4.1669e-8
        times = [1.05e-4 + k * step for k in range(4000)]
        clock = [1.65 + 1.65 * math.tanh(4 * math.sin(2 * math.pi * t / period)) for t in times]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jit.txt"
            path.write_text("".join(f"{t: .10e} {v: .10e} \n" for t, v in zip(times, clock)))
            expected = noise.crossings(*(lambda t, c: (t, c[0]))(*noise.parse_wrdata(path)), 1.65, rising=True)
            found = self.records.grid_edges(path, 1.65)
            self.assertEqual(len(found), 20)
            for a, b in zip(found, expected, strict=True):
                self.assertAlmostEqual(a, b, delta=1e-18)
            path.write_text(path.read_text() + "1.0 2.0\n")
            with self.assertRaisesRegex(ValueError, "fixed-width"):
                self.records.grid_edges(path, 1.65)

    def test_blocks_tell_alternating_edges_from_white_ones(self):
        size, period = self.records.BLOCK, 4.1669e-8
        alternating = [k * period + (k % 2) * 13.5e-12 for k in range(2 * size + 1)]
        white = [k * period + 2e-12 * noise.held_sample(k, 0) for k in range(2 * size + 1)]
        for rms, lag in self.records.blocks(alternating):
            self.assertAlmostEqual(rms, 13.5, places=1)
            self.assertLess(lag, self.records.ALTERNATING)
        for rms, lag in self.records.blocks(white):
            self.assertAlmostEqual(lag, -0.5, delta=0.1)

    def test_ensemble_weighs_records_by_their_spectra(self):
        def record(s_phi, spectra=1, **changes):
            return {"s_phi": s_phi, "spectra": spectra, "offset_hz": 1e4, "segment_s": 1.51e-3,
                    "enbw_hz": 993.4, "carrier_hz": 24e6, **changes}
        pooled = noise.phase_ensemble([record(1e-13), record(4e-13, 2)])
        self.assertAlmostEqual(pooled["s_phi"], 3e-13)
        self.assertAlmostEqual(pooled["l_dbc_hz"], 10 * math.log10(1.5e-13))
        self.assertEqual((pooled["records"], pooled["spectra"], pooled["qualified"]), (2, 3, False))
        self.assertTrue(noise.phase_ensemble([record(1e-13)] * 20)["qualified"])
        self.assertFalse(noise.phase_ensemble([record(1e-13)] * 19)["qualified"])
        self.assertFalse(noise.phase_ensemble([record(1e-13)] * 19 + [record(1e-13, enbw_hz=1100.0)])["qualified"])
        # Two values one apart: the standard error of the mean is half of it.
        spread = noise.phase_ensemble([record(1e-13), record(3e-13)])
        self.assertAlmostEqual(spread["standard_error_db"], 10 * math.log10(1.5))
        for bad in ([record(1e-13)], [record(1e-13), record(1e-13, spectra=0)],
                    [record(1e-13), record(1e-13, offset_hz=2e4)], [record(1e-13), record(1e-13, segment_s=3e-3)]):
            with self.assertRaises(ValueError):
                noise.phase_ensemble(bad)


class EdgeSteps(unittest.TestCase):
    """The records of the noise record's section 27: the solver tolerances of
    a settling deck and the pair that halves every step."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("edge_steps", directory / "edge_steps.py")
            cls.edges = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.edges)

    def test_solver_options_change_the_tolerances_and_nothing_else(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        def deck(**options):
            return noise.dut_settling_deck(dut.NOMINAL, fixture, lines, 5e-4, 5.1e-4, [(1e-4, 2e-4)], **options)
        plain, tight = deck().splitlines(), deck(solver={"trtol": 0.25, "chgtol": 1e-16}).splitlines()
        self.assertEqual(deck(solver={}), deck())
        k = plain.index(".options method=trap interp")
        self.assertEqual(tight[k], ".options method=trap interp trtol=0.25 chgtol=1e-16")
        account = tight.index("rusage all")
        self.assertTrue(tight[account - 1].startswith("tran "))
        self.assertEqual(tight[:k] + plain[k:k + 1] + tight[k + 1:account] + tight[account + 1:], plain)
        with self.assertRaisesRegex(ValueError, "unknown solver options"):
            deck(solver={"gmin": 1e-9})
        with self.assertRaisesRegex(ValueError, "unknown solver options"):
            deck(solver={"method": 1.0, "gmin": 1e-9})
        # The method is the first card of the line and the defaults are the
        # trapezoidal rule's: a deck that names it is otherwise the plain one's.
        self.assertEqual(noise.SOLVER_METHODS, ("trap", "gear", "traponly"))
        for method in noise.SOLVER_METHODS:
            geared = deck(solver={"method": method, "trtol": 0.25}).splitlines()
            self.assertEqual(geared[k], f".options method={method} interp trtol=0.25")
            account = geared.index("rusage all")
            self.assertEqual(geared[:k] + plain[k:k + 1] + geared[k + 1:account] + geared[account + 1:], plain)
            self.assertEqual(noise.solver_line({"trtol": 0.25, "method": method}), noise.solver_line({"method": method, "trtol": 0.25}))
        for other in ("gearonly", "euler", "Gear", None):
            with self.assertRaisesRegex(ValueError, "unknown integration method"):
                deck(solver={"method": other})

    def test_the_pair_halves_every_step_and_doubles_the_bandwidth(self):
        coarse, fine = (self.edges.unit_options()[self.edges.pair_unit(steps, 3)] for steps in (200, 400))
        self.assertEqual((fine["steps"], fine["hold"]), (2 * coarse["steps"], coarse["hold"] / 2))
        # A trapezoidal step goes with the square root of trtol.
        self.assertEqual(math.sqrt(fine["solver"]["trtol"] / coarse["solver"]["trtol"]), 0.5)
        phase, finer = (self.edges.unit_options()[unit] for unit in (self.edges.phase_unit(3), self.edges.fine_unit(3)))
        self.assertEqual((finer["steps"], finer["hold"]), (2 * phase["steps"], phase["hold"] / 2))
        self.assertEqual(math.sqrt(finer["solver"]["trtol"] / phase["solver"]["trtol"]), 0.5)
        same = {"steps", "hold", "solver"}
        self.assertEqual({k: v for k, v in coarse.items() if k not in same},
                         {k: v for k, v in fine.items() if k not in same})

    def test_phase_decks_are_those_of_section_26_on_dense_streams(self):
        base = self.edges.base
        def neutral(stream):
            # The four constant pairs of a stream, as one source writes them.
            pairs = noise.HELD_HASH[stream * noise.HELD_TERMS:(stream + 1) * noise.HELD_TERMS]
            return [(f"*{c!r})*{m!r}", f"*c{stream % 4}.{k})*m") for k, (c, m) in enumerate(pairs)]
        for r in (1, 24):
            new = self.edges.deck(self.edges.phase_unit(r))
            old = base.deck(base.phase_unit(r))
            for stream in range(noise.HELD_STREAMS):
                for constants, name in neutral(stream):
                    self.assertNotIn(constants, new if stream < noise.DENSE_STREAMS else old)
                    new, old = new.replace(constants, name), old.replace(constants, name)
            new = new.replace("rusage all\n", "").replace(" trtol=0.25", "").replace(" held_streams=dense", "")
            self.assertEqual(new, old)
        chain = {name for job in (*self.edges.CHAINS, "chain-fine") for name in self.edges.JOBS[job]}
        units = [name for job in self.edges.JOBS.values() for name in job if name not in chain]
        self.assertEqual(sorted(units), sorted(self.edges.unit_options()))
        self.assertGreaterEqual(sum(map(len, self.edges.PHASES.values())), noise.MIN_SPECTRA)

    def test_phase_and_chain_decks_end_with_the_turn_count_of_the_engine(self):
        base, chain = self.edges.base, self.edges.chain_noise
        phase = self.edges.unit_options()[self.edges.phase_unit(24)]
        def deck(realization, **options):
            return base.seeded_pair.deck(**dict(phase, shift=realization * noise.REALIZATION_STRIDE, **options))
        # The recorded decks stop at realization 24. At their 1.25 ns hold 26
        # is the last whose 1.85 ms record the reference describes.
        self.assertEqual(hashlib.sha256(deck(24).encode()).hexdigest()[:16],
                         base.recorded(self.edges.RECORD)[self.edges.phase_unit(24)]["deck_sha256"])
        self.assertIn(f" source_shift={26 * noise.REALIZATION_STRIDE} ", deck(26))
        for realization in (27, 40):
            with self.assertRaisesRegex(ValueError, "turn count"):
                deck(realization)
        # At a quarter of the hold realization 26 starts inside the count and
        # ends past it: only its length refuses the deck.
        fine = dict(steps=800, hold=base.HOLD_S[800])
        self.assertEqual(base.HOLD_S[800], base.HOLD_S[200] / 4)
        base.seeded_pair.device_injection(base.dut.load_dut(), fine["hold"], 26 * noise.REALIZATION_STRIDE, dense=True)
        with self.assertRaisesRegex(ValueError, "turn count"):
            deck(26, **fine)
        short = dict(fine, t_en=base.T_SERIES_S, jit_cycles=noise.JIT_CYCLES)
        self.assertIn(f" source_shift={26 * noise.REALIZATION_STRIDE} ", deck(26, **short))
        self.assertIn(f" source_shift={25 * noise.REALIZATION_STRIDE} ", deck(25, **fine))
        # Section 26's streams have no such limit in the reference.
        self.assertIn(f" source_shift={40 * noise.REALIZATION_STRIDE} ", deck(40, dense=False))
        # The chain reads the same sequences over 1.92 ms.
        self.assertIn("sources=chain", chain.chain_deck("stationary", 26))
        with self.assertRaisesRegex(ValueError, "turn count"):
            chain.chain_deck("stationary", 27)

    def test_levels_cover_the_measured_segment_of_every_source(self):
        base, sources = self.edges.base, self.edges.phase_sources()
        self.assertEqual(len(sources), 48)
        # The segment ends with the record: nothing of it precedes the export
        # and the 0.21 ms the demodulator discards.
        start = base.T_PHASE_S - base.SEGMENT_S
        self.assertGreater(start, base.T_PHASE_S - base.PHASE_CYCLES * dut.FIXTURES["N"].t_cycle + 0.212e-3)
        deck = self.edges.deck(self.edges.phase_unit(5))
        for source in sources:
            index = source["shift"] + 5 * noise.REALIZATION_STRIDE
            self.assertIn(f"+{index})*{noise.HELD_HASH[4 * source['stream']][0]!r})", deck)

    def test_chain_decks_differ_only_in_the_modulation(self):
        cyclo, stationary = (self.edges.chain_noise.chain_deck(mode, 2).splitlines() for mode in self.edges.MODES)
        tables = [line for line in cyclo if re.match(r"Bm[wf]\w+ m[wf]\w+ 0 V = pwl\(", line)]
        self.assertEqual(len(tables), 19)  # Ten thermal, and nine 1/f: mnda has none.
        # A modulated 1/f network sums its sections on a node of its own,
        # which one source multiplies by the table.
        sums = [line for line in cyclo if re.search(r"\bf\w+s\b", line) and not line.startswith("G")]
        self.assertEqual(sum("I = v(mf" in line for line in sums), 9)
        def bare(lines):
            kept = [line for line in lines if line not in tables and line not in sums]
            kept = [re.sub(r"^(Gf\S+) \S+ \S+ ", r"\1 ", re.sub(r"\*v\(mw\w+\)", "", line)) for line in kept]
            return [line.replace(" modulated", "") for line in kept]
        self.assertEqual(bare(cyclo), bare(stationary))
        # Nothing in either deck repeats breakpoints.
        self.assertNotIn("r=0", "\n".join([*stationary, *cyclo]))
        # The chain reads the sequences of the candidate's phase deck.
        shifts = set(re.findall(r"\+(\d+)\)", "\n".join(cyclo)))
        self.assertLess(shifts, set(re.findall(r"\+(\d+)\)", self.edges.deck(self.edges.phase_unit(2)))))

    def test_profiles_resolve_the_clock_edges(self):
        recorded = json.loads(self.edges.chain_noise.PROFILES.read_text())
        record, _ = self.edges.chain_noise.profile_decks()
        self.assertEqual(hashlib.sha256(record.encode()).hexdigest()[:16], recorded["record_deck_sha256"])
        self.assertEqual(recorded["phase"], [k / self.edges.chain_noise.PROFILE_GRID for k in self.edges.chain_noise.PROFILE_SAMPLES])
        self.assertEqual(set(recorded["devices"]), set(noise.BUFFER_DEVICES))
        used = self.edges.chain_noise.period_averages()
        for name, entry in recorded["devices"].items():
            means = {kind: self.edges.chain_noise.period_average(recorded["phase"], entry[kind]) for kind in entry}
            half = {kind: self.edges.chain_noise.period_average(recorded["phase"][::2], entry[kind][::2]) for kind in entry}
            for kind in entry:
                self.assertLess(abs(half[kind] / means[kind] - 1.0), 0.11, (name, kind))
            if name != "mnda":  # Off for the whole period.
                self.assertLess(abs(used[name]["thermal_psd"] / means["thermal"] - 1.0), 0.05, name)

    def test_phase_tables_reject_bad_profiles(self):
        good = dict(phases=[0.0, 0.5, 1.0], values=[1.0, 2.0, 1.0], psd=1.0, period=1e-8)
        self.assertEqual(noise.phase_modulator("m", **good),
                         ["Bm m 0 V = pwl(time/1e-08 - floor(time/1e-08), 0, 1, 0.5, 1.41421356, 1, 1)"])
        for bad in (dict(phases=[0.0, 0.5, 0.9]), dict(phases=[0.0, 1.0]), dict(values=[1.0, -1.0, 1.0]), dict(psd=0.0)):
            with self.assertRaises(ValueError):
                noise.phase_modulator("m", **{**good, **bad})
        drive = json.loads((self.edges.base.HERE / "chain-drive.json").read_text())
        with self.assertRaisesRegex(ValueError, "saves only its exports"):
            noise.buffer_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), drive["t"], drive["xout"], [], 200,
                              1.25e-9, 10, save_exports=True, export_nodes=("xout",))

    def test_recorded_rows_are_of_the_composed_decks(self):
        rows, states = self.edges.base.recorded(self.edges.RECORD), self.edges.base.recorded(self.edges.STATES)
        self.assertLessEqual({name for name in rows if not name.startswith("chain_")}, set(states))
        self.assertLessEqual(set(self.edges.JOBS["pair"]), set(rows))
        for name, row in rows.items():
            if row["status"] == "pass":
                digest = hashlib.sha256(self.edges.deck(name).encode()).hexdigest()
                self.assertEqual(row["deck_sha256"], digest[:16], name)

    def test_the_record_names_the_local_decks(self):
        text = (self.edges.base.HERE / "README.md").read_text()
        chain = self.edges.chain_noise
        decks = [chain.sensitivity_deck()[0], chain.pulse_deck()[0],
                 chain.quiet_chain(chain.GAIN_GRID, drive_table=True, export_nodes=("clk",)),
                 *map(self.edges.probe_deck, self.edges.PROBES)]
        for deck in decks:
            self.assertTrue(hashlib.sha256(deck.encode()).hexdigest()[:16] in text, deck[:80])

    def test_white_variance_of_ideal_and_held_sources(self):
        samples, grid = self.edges.chain_noise.PROFILE_SAMPLES, self.edges.chain_noise.PROFILE_GRID
        period = dut.FIXTURES["N"].t_cycle
        flat = [1.0] * len(samples)
        for hold in (0.0, 1.25e-9):
            self.assertAlmostEqual(self.edges.chain_noise.white_variance(flat, hold) / (period / 2.0), 1.0, places=3)
        # A box shorter than the hold: the held value is nearly constant over
        # it, w^2 / h - w^3 / (3 h^2) of the ideal source's w.
        first, last = samples.index(100), samples.index(120)
        box = [1.0 if first <= k <= last else 0.0 for k in range(len(samples))]
        # The table falls to zero over 2 samples on either side.
        width, hold = 22 * period / grid, 1.25e-9
        self.assertAlmostEqual(self.edges.chain_noise.white_variance(box, 0.0) / (width / 2.0), 1.0, delta=0.04)
        held = width ** 2 / hold - width ** 3 / (3.0 * hold ** 2)
        self.assertAlmostEqual(self.edges.chain_noise.white_variance(box, hold) / (held / 2.0), 1.0, delta=0.02)

    def test_flicker_variance_of_a_constant_response(self):
        # A white spectrum (alpha 0) of density a gives the variance of the
        # difference of two independent integrals, twice that of one.
        chain = self.edges.chain_noise
        first, last = chain.PROFILE_SAMPLES.index(90), chain.PROFILE_SAMPLES.index(148)
        box = [1.0 if first <= k <= last else 0.0 for k in range(len(chain.PROFILE_SAMPLES))]
        self.assertAlmostEqual(chain.flicker_variance(box, 1.0, 0.0, 1.25e-9) / (2.0 * chain.white_variance(box, 1.25e-9)),
                               1.0, delta=0.05)
        # Slow noise cancels in a period.
        self.assertLess(chain.flicker_variance(box, 1e18, 3.0, 0.0), chain.flicker_variance(box, 1.0, 0.0, 0.0))

    def test_edge_gain_is_one_on_a_ramp_and_varies_on_an_edge_the_grid_misses(self):
        chain, n = self.edges.chain_noise, self.edges.chain_noise.GAIN_GRID
        slow = [1.65 - 1.65 * math.cos(2 * math.pi * k / n) for k in range(n)]
        self.assertAlmostEqual(chain.edge_gain(slow, 400, True), 1.0, places=3)
        steep = [1.65 - 1.65 * math.tanh(40 * math.cos(2 * math.pi * k / n)) for k in range(n)]
        gains = [chain.edge_gain(steep, 200, rising, k / 10) for k in range(10) for rising in (True, False)]
        self.assertGreater(max(gains), 1.05)
        self.assertLess(min(gains), 0.95)
        self.assertAlmostEqual(sum(gains) / len(gains), 1.0, delta=0.05)

    def test_offsets_separate_the_phase_from_the_duty_cycle(self):
        # A 1 ps, 10 kHz shift of both edges together, then against each other.
        period, step = 4.1669e-8, 2.0833333333e-10
        times = [k * step for k in range(int(10_020 * period / step))]
        found = []
        with tempfile.TemporaryDirectory() as tmp:
            for sign in (1.0, -1.0):
                path = Path(tmp) / f"unit{sign:+.0f}" / "jit.txt"
                path.parent.mkdir()
                with path.open("w") as handle:
                    for t in times:
                        shift = 1e-12 * math.sin(2 * math.pi * 1e4 * t)
                        turn = 2 * math.pi * t / period
                        # Near the rising edge cos is positive, near the falling one negative.
                        moved = shift * (1.0 if sign > 0 else math.copysign(1.0, math.cos(turn)))
                        value = 1.65 + 1.65 * math.tanh(4 * math.sin(2 * math.pi * (t - moved) / period))
                        handle.write(f"{t: .10e} {value: .10e} \n")
                found.append(self.edges.near_carrier(path))
        together, apart = found
        self.assertGreater(float(together["phase_10k_dbc_hz"]), float(together["duty_10k_dbc_hz"]) + 40)
        self.assertGreater(float(apart["duty_10k_dbc_hz"]), float(apart["phase_10k_dbc_hz"]) + 40)
        # S/2 of a sine of amplitude A over the 3.6 kHz bandwidth of the segment.
        expected = 10 * math.log10((2 * math.pi / period * 1e-12) ** 2 / 4 / (noise.HANN_ENBW / (10_000 * period)))
        self.assertAlmostEqual(float(together["phase_10k_dbc_hz"]), expected, delta=0.3)
        self.assertAlmostEqual(float(apart["duty_10k_dbc_hz"]), expected, delta=0.3)

    def test_phase_jobs_take_the_long_profile(self):
        self.assertEqual(set(self.edges.CAMPAIGN.long), set(self.edges.PHASES))
        self.assertEqual(self.edges.base.CAMPAIGN.long, ())
        base = self.edges.base
        self.assertLessEqual(base.LONG_JOB_S, noise.KLT_PROFILE_JOB_S["simlong"])
        self.assertGreaterEqual(base.LONG_JOB_S, base.LONG_UNIT_S + noise.KLT_RESERVE_S)

    def test_pooled_jitter_is_the_root_mean_variance(self):
        rows = {u: {"filtered_rms_ps": str(rms), "settled": "True"} for u, rms in (("a", 1.0), ("b", 7.0))}
        pool = self.edges.pooled_jitter(rows, ["a", "b"])
        self.assertAlmostEqual(pool["rms_ps"], 5.0)
        # Variances 1 and 49: standard error of the mean 24, over 2 x 5 ps.
        self.assertAlmostEqual(pool["standard_error_ps"], 2.4)
        self.assertEqual((pool["range_ps"], pool["settled"]), ([1.0, 7.0], True))


class DenseSteps(unittest.TestCase):
    """The records of the noise record's section 28: the every-source deck on
    the dense streams at ``T/400`` and ``T/800``, the square they make with
    section 27's sparse records, and the phase records at ``T/400``."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("dense_steps", directory / "dense_steps.py")
            cls.dense = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.dense)

    @staticmethod
    def neutral(text, up_to):
        """``text`` with the constant pairs of the first ``up_to`` streams
        replaced by names, as the decks write each pair."""
        for stream in range(up_to):
            pairs = noise.HELD_HASH[stream * noise.HELD_TERMS:(stream + 1) * noise.HELD_TERMS]
            for k, (c, m) in enumerate(pairs):
                text = text.replace(f"*{c!r})*{m!r}", f"*c{stream % 4}.{k})*m")
        return text.replace(" held_streams=dense", "")

    def test_split_decks_are_section_27_twins_on_the_dense_streams(self):
        edges = self.dense.edges
        twins = {400: edges.fine_unit(3), 800: edges.pair_unit(800, 3)}
        for steps, twin in twins.items():
            new = self.neutral(self.dense.deck(self.dense.split_unit(steps, 3)), noise.HELD_STREAMS)
            old = self.neutral(edges.deck(twin), noise.DENSE_STREAMS)
            self.assertEqual(new, old)

    def test_the_split_halves_the_hold_and_keeps_the_tolerance(self):
        coarse, fine = (self.dense.unit_options()[self.dense.split_unit(steps, 3)] for steps in (400, 800))
        self.assertEqual((fine["steps"], fine["hold"]), (2 * coarse["steps"], coarse["hold"] / 2))
        self.assertEqual(fine["solver"], coarse["solver"])
        self.assertEqual(coarse["solver"]["trtol"], self.dense.edges.FINE_TRTOL)
        same = {"steps", "hold"}
        self.assertEqual({k: v for k, v in coarse.items() if k not in same}, {k: v for k, v in fine.items() if k not in same})

    def test_dense_records_are_phase_records_at_t400(self):
        base, edges = self.dense.base, self.dense.edges
        new = self.dense.deck(self.dense.dense_unit(5)).splitlines()
        old = self.neutral(edges.deck(edges.phase_unit(5)), noise.DENSE_STREAMS).splitlines()
        header = [k for k, line in enumerate(new) if line.startswith("* dut=")]
        self.assertEqual(len(header), 1)
        k = header[0]
        self.assertIn(" nt=6.25e-10 ", new[k])
        self.assertIn(" jit_per_cycle=400 ", new[k])
        self.assertIn(" nt=1.25e-09 ", old[k])
        self.assertIn(" jit_per_cycle=200 ", old[k])

        def rest(lines):
            return [line for j, line in enumerate(lines) if j != k and "floor(time/" not in line
                    and not line.startswith(("Gf", "tran ", ".options")) and not (line.startswith("let ") and "[" in line)]

        def windows(lines):
            return {line.split()[1]: tuple(int(x) for x in line.split("[")[1].split("]")[0].split(","))
                    for line in lines if line.startswith("let ") and "[" in line}

        self.assertEqual(rest(new), rest(old))
        # Every export window ends at EN falling and covers the same time on half the grid.
        self.assertEqual(len(windows(new)), len(windows(old)))
        for name, (first, last) in windows(new).items():
            self.assertEqual((first, last), tuple(2 * x for x in windows(old)[name]))
        self.assertEqual(windows(new)["clkj"][1] - windows(new)["clkj"][0], base.PHASE_CYCLES * 400)
        # The export holds one whole measured segment after what the demodulator discards.
        self.assertGreaterEqual((windows(new)["clkj"][1] - windows(new)["clkj"][0]) * dut.FIXTURES["N"].t_cycle,
                                base.T_PHASE_S - base.SEGMENT_S + 0.21e-3)

        def held(lines):
            return [line for line in lines if "floor(time/" in line]

        def flicker(lines):
            return {line.split()[0]: float(line.split()[-1]) for line in lines if line.startswith("Gf")}

        # A held source's amplitude at half the hold is sqrt(2) times higher
        # for the same PSD, and the admittance of a 1/f section follows within
        # 6 % (the cheap network's lowest sections least).
        self.assertEqual((len(held(new)), len(held(old))), (48, 48))
        self.assertTrue(all("floor(time/6.25e-10)" in line for line in held(new)))
        self.assertTrue(all("floor(time/1.25e-09)" in line for line in held(old)))
        (a,), (b,) = ([float(line.split(" = ")[1].split("*")[0]) for line in held(lines)[:1]] for lines in (new, old))
        self.assertAlmostEqual(a / b, math.sqrt(2.0), places=12)
        self.assertEqual(sorted(flicker(new)), sorted(flicker(old)))
        for name, value in flicker(new).items():
            self.assertAlmostEqual(value / flicker(old)[name], math.sqrt(2.0), delta=0.09)
        self.assertEqual([line for line in new if line.startswith(".options")], [".options method=trap interp trtol=0.0625"])
        self.assertEqual([line for line in old if line.startswith(".options")], [".options method=trap interp trtol=0.25"])
        (tran,) = [line for line in new if line.startswith("tran ")]
        self.assertEqual(tran.split()[1:5], [f"{dut.FIXTURES['N'].t_cycle / 400!r}", f"{base.T_PHASE_S + 2 * dut.T_RAMP!r}", "0",
                                             f"{dut.FIXTURES['N'].t_cycle / 400!r}"])
        self.assertTrue(all(self.dense.dense_unit(r).startswith("phase_") for r in range(1, 25)))
        self.assertEqual(self.dense.dense_unit(24), "phase_dense_t400_r24")

    def test_jobs_cover_the_units_and_take_the_long_profile(self):
        self.assertEqual(sorted(name for job in self.dense.JOBS.values() for name in job), sorted(self.dense.unit_options()))
        # Every job's unit bound holds the slowest instance the fleet assigns.
        self.assertEqual(set(self.dense.CAMPAIGN.long), set(self.dense.JOBS))
        base = self.dense.base
        self.assertLessEqual(base.LONG_UNIT_S + noise.KLT_RESERVE_S, base.LONG_JOB_S)
        self.assertLessEqual(base.LONG_JOB_S, noise.KLT_PROFILE_JOB_S["simlong"])
        self.assertGreaterEqual(sum(map(len, self.dense.PHASES.values())), noise.MIN_SPECTRA)
        self.assertEqual(self.dense.CAMPAIGN.build, self.dense.base.BUILD.with_name("dense"))
        for steps in self.dense.SPLITS:
            self.assertEqual(self.dense.unit_options()[self.dense.split_unit(steps, 1)]["t_en"], base.T_SERIES_S)
            self.assertIn(f" jit_per_cycle={steps} ", self.dense.deck(self.dense.split_unit(steps, 8)).split("* dut=")[1].split("\n")[0])
        self.assertIn(" jit_per_cycle=400 ", self.dense.deck(self.dense.dense_unit(1)).split("* dut=")[1].split("\n")[0])
        self.assertEqual(self.dense.unit_options()[self.dense.dense_unit(1)]["t_en"], base.T_PHASE_S)
        self.assertEqual(self.dense.CAMPAIGN.fields[-2:], ("accepted", "rejected"))
        self.assertIs(self.dense.CAMPAIGN.reading, base.reading)

    def test_the_square_splits_the_change_between_solver_and_streams(self):
        levels = {("sparse", 400): (-140.6, -132.2), ("dense", 400): (-139.6, -133.0),
                  ("sparse", 800): (-148.9, -133.3), ("dense", 800): (-147.9, -133.5)}
        sparse, dense = {}, {}
        for (streams, steps), (phase, duty) in levels.items():
            rows = sparse if streams == "sparse" else dense
            rows.update({self.dense.SQUARE[(streams, steps)](r): {"carrier_hz": "23998156.0", "phase_10k_dbc_hz": f"{phase}",
                                                                    "duty_10k_dbc_hz": f"{duty}"} for r in range(1, 9)})
        found = self.dense.square(sparse, dense)
        self.assertEqual(found["corners"][("dense", 400)]["dbc_hz"], {"phase_10k_dbc_hz": -139.6, "duty_10k_dbc_hz": -133.0})
        self.assertEqual(found["corners"][("dense", 400)]["carrier_hz"], (23998156.0, 23998156.0))
        change = {name: {k: round(v, 1) for k, v in found["change"][name].items()} for name in found["change"]}
        self.assertEqual(change, {"solver on sparse streams": {"phase_10k_dbc_hz": -8.3, "duty_10k_dbc_hz": -1.1},
                                  "solver on dense streams": {"phase_10k_dbc_hz": -8.3, "duty_10k_dbc_hz": -0.5},
                                  "streams at T/400": {"phase_10k_dbc_hz": 1.0, "duty_10k_dbc_hz": -0.8},
                                  "streams at T/800": {"phase_10k_dbc_hz": 1.0, "duty_10k_dbc_hz": -0.2}})
        # A corner without a record leaves its two differences out.
        missing = self.dense.square(sparse, {k: v for k, v in dense.items() if not k.startswith("dsplit_t800")})
        self.assertEqual(sorted(missing["change"]), ["solver on sparse streams", "streams at T/400"])
        self.assertIsNone(missing["corners"][("dense", 800)])

    def test_around_is_the_power_mean_of_the_realizations_that_ran(self):
        unit = lambda r: f"u{r}"  # noqa: E731
        rows = {unit(r): {"carrier_hz": f"{23998150 + r}.5", "phase_10k_dbc_hz": f"{10 * math.log10(power):.6f}"}
                for r, power in zip(range(1, 9), (1.0, 1.0, 1.0, 1.0, 0.25, 0.25, 0.25, 0.25))}
        found = self.dense.around(rows, unit)
        self.assertAlmostEqual(found["dbc_hz"]["phase_10k_dbc_hz"], 10 * math.log10(0.625), places=5)
        self.assertEqual((found["records"], found["carrier_hz"]), (8, (23998151.5, 23998158.5)))
        self.assertIsNone(self.dense.around(rows, lambda r: f"v{r}"))

    def test_recorded_rows_are_of_the_composed_decks(self):
        base = self.dense.base
        rows, states, near = (base.recorded(path) for path in (self.dense.RECORD, self.dense.STATES, self.dense.OFFSET))
        self.assertEqual(set(rows), set(states))
        self.assertLessEqual(set(rows), set(near))
        self.assertLessEqual({self.dense.split_unit(400, 1), self.dense.dense_unit(1)}, set(rows))
        for name, row in rows.items():
            if row["status"] == "pass":
                digest = hashlib.sha256(self.dense.deck(name).encode()).hexdigest()
                self.assertEqual(row["deck_sha256"], digest[:16], name)
        # A jitter record holds one segment of the edge spectrum, a phase record four.
        self.assertEqual(near[self.dense.split_unit(400, 1)]["segments"], "1")
        self.assertEqual(near[self.dense.dense_unit(1)]["segments"], "4")

    def test_the_record_names_what_is_submitted_and_not_collected(self):
        text = (self.dense.base.HERE / "README.md").read_text()
        self.assertIn("## 28. ", text)
        for job in self.dense.JOBS:
            self.assertIn(f"`{job}`", text)
        for failed in ("klt-sim-4d46c4596754", "klt-sim-ecd753879930"):
            self.assertIn(failed, text)

    def test_a_corner_carries_the_scatter_of_its_records(self):
        unit = lambda r: f"u{r}"  # noqa: E731
        levels = (-140.0,) * 4 + (-146.0,) * 4
        rows = {unit(r): {"carrier_hz": "23998156.0", "phase_10k_dbc_hz": f"{level}"} for r, level in zip(range(1, 9), levels)}
        found = self.dense.around(rows, unit)
        self.assertAlmostEqual(found["dbc_hz"]["phase_10k_dbc_hz"], 10 * math.log10(0.5 * (10 ** -14.0 + 10 ** -14.6)), places=5)
        # The scatter of the record values in dB, as the standard error of their mean.
        self.assertAlmostEqual(found["standard_error_db"]["phase_10k_dbc_hz"], math.sqrt(9.0 * 8 / 7) / math.sqrt(8))
        # One record has no scatter to report.
        self.assertEqual(self.dense.around({unit(1): rows[unit(1)]}, unit)["standard_error_db"], {"phase_10k_dbc_hz": 0.0})
        self.assertIsNone(self.dense.around(rows, lambda r: f"v{r}"))

    def test_the_square_gives_each_difference_its_standard_error(self):
        levels = {("sparse", 400): -140.0, ("sparse", 800): -148.0, ("dense", 400): -141.0, ("dense", 800): -144.0}
        sparse, dense = {}, {}
        for (streams, steps), level in levels.items():
            rows = sparse if streams == "sparse" else dense
            rows.update({self.dense.SQUARE[(streams, steps)](r): {"carrier_hz": "23998156.0", "phase_10k_dbc_hz": f"{level}"}
                         for r in range(1, 9)})
        # One record of the dense T/800 corner sits 6 dB below the other seven.
        dense[self.dense.SQUARE[("dense", 800)](1)]["phase_10k_dbc_hz"] = "-150.0"
        found = self.dense.square(sparse, dense)
        change = found["change"]["solver on dense streams"]["phase_10k_dbc_hz"]
        error = found["change_error_db"]["solver on dense streams"]["phase_10k_dbc_hz"]
        self.assertEqual(round(change, 2), -3.43)
        # The scatter of seven equal values and one 6 dB lower, as a standard error of their mean.
        self.assertEqual((found["change_error_db"]["streams at T/400"]["phase_10k_dbc_hz"], error), (0.0, 0.75))
        # A corner without a record leaves its differences and its errors out.
        missing = self.dense.square(sparse, {k: v for k, v in dense.items() if not k.startswith("dsplit_t800")})
        self.assertEqual(sorted(missing["change_error_db"]), sorted(missing["change"]))

    def test_the_dense_jitter_pair_is_compared_by_the_drafts_rule(self):
        rows = {self.dense.split_unit(steps, r): {"settled": "True", "filtered_rms_ps": f"{rms}"}
                for steps, rms in ((400, 1.82), (800, 1.89)) for r in range(1, 9)}
        pair = self.dense.pair(rows)
        self.assertAlmostEqual(pair["coarse_rms_ps"], 1.82)
        self.assertAlmostEqual(pair["fine_rms_ps"], 1.89)
        self.assertAlmostEqual(pair["relative_change"], 0.07 / 1.89)
        self.assertEqual((pair["within_tolerance"], pair["settled"]), (True, [True, True]))
        # A reading that moves by a tenth is outside the rule.
        for r in range(1, 9):
            rows[self.dense.split_unit(800, r)]["filtered_rms_ps"] = "2.0"
        self.assertFalse(self.dense.pair(rows)["within_tolerance"])
        rows = {self.dense.split_unit(steps, r): {"settled": "True", "filtered_rms_ps": f"{rms}"}
                for steps, rms in ((400, 1.82), (800, 1.89)) for r in range(1, 9)}
        rows[self.dense.split_unit(800, 3)]["settled"] = "False"
        self.assertEqual(self.dense.pair(rows)["settled"], [True, False])
        # A step without a record leaves no comparison.
        self.assertIsNone(self.dense.pair({k: v for k, v in rows.items() if "_t800_" not in k}))

    def test_failed_rows_read_the_runner_record_of_a_killed_unit(self):
        deck = self.dense.deck(self.dense.dense_unit(9))
        digest = hashlib.sha256(deck.encode()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp) / "phase_dense_t400_r09"
            unit.mkdir()
            (unit / "phase_dense_t400_r09.spice").write_text(deck)
            record = {"result": {"id": "phase_dense_t400_r09", "status": "timeout", "timed_out": True,
                                 "duration_s": 7000.171, "deck": "phase_dense_t400_r09.spice",
                                 "deck_sha256": digest, "stdout": "phase_dense_t400_r09/stdout.bin",
                                 "diagnostics": [{"code": "timeout"}]}}
            (unit / "unit.json").write_text(json.dumps(record))
            # The last time the engine printed is a lower bound on what it had simulated.
            (unit / "stdout.bin").write_text("Doing analysis at TEMP = 25.000000\n\n Reference value :  4.52002e-08\n"
                                             " Reference value :  1.63761e-03\n")
            row = self.dense.failed_unit(("phase_dense_t400_r09", unit, digest))
            base = self.dense.base
            self.assertEqual(row, {"unit": "phase_dense_t400_r09", "status": "timeout", "timed_out": "True",
                                   "unit_s": 7000.171, "deck_sha256": digest[:16], "reached_s": "0.00163761",
                                   "share": f"{1.63761e-3 / (base.T_PHASE_S + 2 * dut.T_RAMP):.4f}"})
            # A unit the runner killed before the transient printed no time.
            (unit / "stdout.bin").write_text("Doing analysis at TEMP = 25.000000\n")
            row = self.dense.failed_unit(("phase_dense_t400_r09", unit, digest))
            self.assertEqual((row["reached_s"], row["share"]), ("", ""))
            # The row is of the composed deck or it is refused.
            with self.assertRaises(ValueError):
                self.dense.failed_unit(("phase_dense_t400_r09", unit, "0" * 64))

    def test_failed_reads_what_klt_collected_before_it_refused_the_report(self):
        # klt collects the units of a job, then refuses its report on stderr:
        # an engine that was killed printed no version to pin.
        refused = json.dumps({"schema_version": 1, "error": {"command": "sim", "message": "pinned simulator unavailable",
                                                             "code": "engine_version_unmet"}})
        name = self.dense.dense_unit(9)
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.dense, "BUILD", Path(tmp)), \
                patch.object(self.dense, "JOBS", {"dense-b": (name,)}), patch("sys.stdout", new_callable=io.StringIO) as printed:
            out = Path(tmp) / "dense-b" / "failed-klt-sim-0"

            def collect(command, **options):
                (out / name).mkdir(parents=True)
                return subprocess.CompletedProcess(command, 1, stdout="", stderr=refused)

            rows = lambda function, tasks, fields, workers: [print(function(task)["unit"]) for task in tasks]  # noqa: E731
            with patch.object(self.dense.subprocess, "run", collect), patch.object(self.dense.base, "table", rows):
                # The unit directory holds no runner record here, so its row cannot be read.
                with self.assertRaises(FileNotFoundError):
                    self.dense.failed("dense-b", "klt-sim-0")
            self.assertTrue(out.is_dir())
            # A job klt reads whole is `read`'s, and another refusal is not accepted.
            for code, returncode in (("engine_version_unmet", 0), ("batch_other", 1)):
                shutil.rmtree(out, ignore_errors=True)
                other = subprocess.CompletedProcess(["klt"], returncode, stdout="", stderr=refused.replace("engine_version_unmet", code))
                with patch.object(self.dense.subprocess, "run", lambda command, **options: other), self.assertRaises(SystemExit):
                    self.dense.failed("dense-b", "klt-sim-0")
            self.assertEqual(printed.getvalue(), "")

    def test_recorded_failed_rows_are_of_the_composed_decks(self):
        base = self.dense.base
        rows = base.recorded(self.dense.FAILED)
        # The sixteen phase records of section 28 that the fleet killed at the unit bound.
        self.assertEqual(sorted(rows), sorted(self.dense.dense_unit(r) for r in range(9, 25)))
        for name, row in rows.items():
            self.assertEqual(row["status"], "timeout", name)
            self.assertEqual(row["deck_sha256"], hashlib.sha256(self.dense.deck(name).encode()).hexdigest()[:16], name)
            self.assertEqual((row["timed_out"], row["reached_s"] == "", row["share"] == ""), ("True", False, False))
            self.assertTrue(0.0 < float(row["share"]) < 1.0, name)

    def test_the_record_names_the_collected_corner_and_the_refused_resubmissions(self):
        text = (self.dense.base.HERE / "README.md").read_text()
        self.assertIn("## 29. ", text)
        for job_id in ("klt-sim-ba6019dc9ad3", "klt-sim-25164dcde67a", "klt-sim-24176093259c", "klt-sim-9483b8dce7c6",
                       "klt-sim-451cd793f5e9", "klt-sim-f83b6d8550cf"):
            self.assertIn(job_id, text)


class NoiseRecord(unittest.TestCase):
    """The noise qualification record (``sim/noise-qualification/README.md``):
    a table column headed ``(first N)`` holds SHA-256 prefixes of N lowercase
    hex digits. The ``seed_t200_mot`` ``ss.txt`` prefix of section 23 reached
    the record with fifteen characters of ``SEED_T200_MOT_SS``, the digest of
    that unit's file in job ``klt-sim-bbb056a681fa`` as section 24 collected
    it. Section 23 stands as written (``SUPERSEDED``: its row label, width and
    cell), and this check reads every such column so that the next one fails
    ``sim/tests``."""

    README = Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md"
    SEED_T200_MOT_SS = "c7515a325d595e305d444772593da6bc1e1b1691769623831ff6a7482a61671f"
    SUPERSEDED = ("`seed_t200_mot`", 16, f"`{SEED_T200_MOT_SS[:15]}`")
    RING_DECK = (
        "| Ring deck | SHA-256 (first 16) |",
        "|---|---|",
        "| Deterministic, `T/40` | `ae94869e0d1d554b` |",
        "| `TRNOISE` unconnected RC, 4 ns / 40 ns | `aa92ac703a45095b` / `03e005e16c764549` |",
        "| Held unconnected RC, 4 ns / 2.5 ns / 40 ns | `f7fe94db114c7db0` / `b803c45700761df8` / `cf7ec5165d76cfe1` |",
        "| `TRNOISE` motional, 4 ns / 40 ns | `78a067b1fa0b1d0d` / `911ad96dd989bee9` |",
        "| Held motional, 4 ns | `b5618175a8f9d6be` |",
        "| Held motional, 2.5 ns, streams 0 / 1 / 2 / 3 | `3295d308697e4429` / `6c16ad601b6df627` / `c14670a86ff6e409` / `b9b608fe072c2f12` |",
        "| `T/80`: deterministic / held unconnected RC / `TRNOISE` unconnected RC | `7859dc96d2b42741` / `c18e18c5ec0b0c9d` / `90fa06fc7922300d` |",
        "| `T/100`: deterministic / held unconnected RC / `TRNOISE` unconnected RC / held motional | `f9f709774d461f71` / `dac8b1e22faba9ea` / `ff89e79403d42506` / `527bb37a97851bfb` |",
    )
    STREAMS = (
        "| Interval | Stream | `kT / C` | 1 MHz | 50 MHz | 100 MHz | 150 MHz | 200 MHz | Deck / export SHA-256 (first 16) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
        "| 2.5 ns | 0 | 1.0325 | -0.30 | -0.40 | -0.99 | -1.91 | -3.64 | `68722a48dafb0d65` / `197a1974bc96705a` |",
        "| 2.5 ns | 1 | 0.9300 | +0.02 | -0.09 | -1.02 | -1.89 | -4.13 | `dfc8eee0cf44bc5d` / `119b5d5ed10f30ee` |",
        "| 2.5 ns | 2 | 0.9477 | +0.08 | -0.38 | -0.85 | -1.78 | -3.73 | `2562b29783d779e3` / `4061ca0430f37fbd` |",
        "| 2.5 ns | 3 | 0.9843 | +0.18 | -0.17 | -0.81 | -2.22 | -4.01 | `44a6fbe92abecf3d` / `a19beaa227abd8ac` |",
        "| 1.25 ns | 0 | 1.0004 | +0.39 | -0.06 | -0.18 | -0.48 | -0.91 | `2b8f37700d44d782` / `1cd93eb9522ee41c` |",
        "| 1.25 ns | 1 | 0.9399 | -0.47 | +0.12 | -0.31 | -0.45 | -0.86 | `e59771bbe376a166` / `d11f4fc95e37ec4f` |",
        "| 1.25 ns | 2 | 0.9807 | +0.22 | +0.10 | -0.29 | -0.77 | -0.83 | `923fce1a5f31bac2` / `eb70f619a42fdb4d` |",
        "| 1.25 ns | 3 | 1.0514 | +0.25 | -0.03 | -0.42 | -0.36 | -0.84 | `db3a3099c9a610ea` / `a15256d3ed96fce3` |",
        "| 2.5 ns | hold (dB) | \u2014 | -0.00 | -0.23 | -0.91 | -2.11 | -3.92 | |",
        "| 1.25 ns | hold (dB) | \u2014 | -0.00 | -0.06 | -0.23 | -0.51 | -0.91 | |",
    )

    @staticmethod
    def short_prefixes(text: str) -> list[tuple[int, str, int, str]]:
        """``(line, row label, width, cell)`` for every cell that a table
        column headed ``(first N)`` does not hold as N lowercase hex digits
        in backticks, or ``a / b`` for a deck and its export: a cell that
        differs, one left empty, and a heading that says ``(first``
        without a width (width 0). A row names a deck, and every prefix
        cell it leaves empty is reported, alone or beside filled ones,
        except on a file-free summary marked ``hold (dB)`` in the
        ``Stream`` column with all prefix cells empty. A table heading is
        a table line followed by a separator row, wherever it stands."""
        digits = r"`[0-9a-f]{%s}`(?: / `[0-9a-f]{%s}`)*"
        width_of = re.compile(r"\(first (\d+)\)$")

        def cells_of(line: str) -> list[str]:
            return [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]]

        def separator(k: int) -> bool:
            return k < len(lines) and re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", lines[k].strip()) is not None

        short, lines, n = [], text.split("\n"), 0
        while n < len(lines):
            if not (lines[n].startswith("|") and separator(n + 1)):
                n += 1
                continue
            heading = cells_of(lines[n])
            columns = [(k, int(m.group(1))) for k, cell in enumerate(heading)
                       for m in [width_of.search(cell)] if m]
            short += [(n + 1, heading[0], 0, cell) for cell in heading if "(first" in cell and not width_of.search(cell)]
            n += 2
            while n < len(lines) and lines[n].startswith("|") and not separator(n + 1):
                row = cells_of(lines[n])
                cells = {k: (row[k] if k < len(row) else "") for k, _ in columns}
                label = row[0] if row else ""
                summary = ("Stream", "hold (dB)") in zip(heading, row)
                for k, width in columns:
                    if cells[k]:
                        if not re.fullmatch(digits % (width, width), cells[k]):
                            short.append((n + 1, label, width, cells[k]))
                    elif any(cells.values()) or not summary:
                        short.append((n + 1, label, width, ""))
                n += 1
        return short

    def test_short_prefixes_reports_every_cell_that_is_not_n_hex_digits(self):
        """Reported, in order: a character short, a cell dropped from a row
        that has hashes, three digits where twelve are wanted, upper case,
        not hex digits, the whole digest, not in backticks, every prefix of
        the row ``d`` left empty under ``Deck``, and a heading the check
        cannot read. Not reported: a heading repeated inside its table,
        prose, and a table whose heading names no width."""
        table = "\n".join((
            "| Deck | `jit.txt` (first 16) | `ss.txt` (first 16) | Export (first 12) | Unit (s) |",
            "|---|---|---|---|---:|",
            "| `a` | `8dbaaeec8a4afda0` | `7302e002bb4cb4bf` | `68722a48dafb` | 532.0 |",
            "| `b` | `1c762e2cf57c9125` | `c7515a325d595e3` | `197a1974bc96` | 889.4 |",
            "| `c` | `c2f81f308dafe512` | | `abc` | 860.5 |",
            "| `d` | | | | |",
            "| Deck | `jit.txt` (first 16) | `ss.txt` (first 16) | Export (first 12) | Unit (s) |",
            "|---|---|---|---|---:|",
            "| `e` | `7302e002bb4cb4bf` / `8dbaaeec8a4afda0` | `7302E002BB4CB4BF` | `x` | 1.0 |",
            "| `f` | `7302e002bb4cb4bff72dd5d213eb568734bd9ac8` | `7302e002bb4cb4bf` | 1 | 1.0 |",
            "",
            "Prose outside a table is no column: `c7515a325d595e3` (first 16).",
            "",
            "| Deck | SHA-256 |",
            "|---|---|",
            "| `g` | `c7515a325d595e3` |",
            "",
            "| Deck | SHA-256 (first 16 digits) |",
            "|---|---|",
            "| `h` | `c7515a325d595e3` |",
        ))
        self.assertEqual(self.short_prefixes(table), [
            (4, "`b`", 16, "`c7515a325d595e3`"),
            (5, "`c`", 16, ""),
            (5, "`c`", 12, "`abc`"),
            (6, "`d`", 16, ""),
            (6, "`d`", 16, ""),
            (6, "`d`", 12, ""),
            (9, "`e`", 16, "`7302E002BB4CB4BF`"),
            (9, "`e`", 12, "`x`"),
            (10, "`f`", 16, "`7302e002bb4cb4bff72dd5d213eb568734bd9ac8`"),
            (10, "`f`", 12, "1"),
            (18, "Deck", 0, "SHA-256 (first 16 digits)"),
        ])

    def test_a_deck_row_with_its_only_prefix_deleted_is_reported(self):
        """Section 13's ``Ring deck`` table holds one prefix column, so a
        deleted prefix leaves its row with none. Every row of it names a
        deck: the cleared row is reported for its empty cell, and only it.
        The table as recorded passes."""
        table = list(self.RING_DECK)
        self.assertEqual(self.short_prefixes("\n".join(table)), [])
        for k, row in enumerate(table[2:], start=2):
            label, prefix = row.split("|")[1:3]
            with self.subTest(row=label.strip()):
                cleared = table[:k] + [row.replace(prefix, " ")] + table[k + 1:]
                self.assertEqual(self.short_prefixes("\n".join(cleared)), [(k + 1, label.strip(), 16, "")])

    def test_a_summary_row_leaves_its_prefix_empty(self):
        """The two ``hold (dB)`` rows of section 14's end-to-end table name
        no run. Each numbered stream names a run and requires a prefix."""
        table = list(self.STREAMS)
        self.assertEqual(self.short_prefixes("\n".join(table)), [])
        for k in range(2, 10):
            cells = table[k].split("|")
            label, stream, prefix = cells[1].strip(), cells[2].strip(), cells[-2]
            with self.subTest(row=f"{label} {stream}"):
                cleared = table[:k] + [table[k].replace(prefix, " ")] + table[k + 1:]
                self.assertEqual(self.short_prefixes("\n".join(cleared)), [(k + 1, label, 16, "")])

    def test_a_numbered_stream_with_unavailable_variance_requires_a_prefix(self):
        table = list(self.STREAMS)
        table[3] = "| 2.5 ns | 1 | — | +0.02 | -0.09 | -1.02 | -1.89 | -4.13 | |"
        self.assertEqual(self.short_prefixes("\n".join(table)), [(4, "2.5 ns", 16, "")])

    def test_a_second_run_of_a_repeated_label_is_no_summary(self):
        """Section 20's network table lists one deck at two steps, the
        second repeating the first's label and, like it, standing the dash
        for its error. The second names a run: its cleared prefix is
        reported."""
        twins = (
            "| Network | `tmax` | Error (dB) | Export SHA-256 (first 16) |",
            "|---|---|---:|---|",
            "| 1 V, `NT` 2.5 ns | `T/40` | \u2014 | `9240fc0887c05279` |",
            "| 1 V, `NT` 2.5 ns | `T/100` | \u2014 | |",
        )
        self.assertEqual(self.short_prefixes("\n".join(twins)), [(4, "1 V, `NT` 2.5 ns", 16, "")])

    def test_the_record_s_prefix_columns_hold_their_width(self):
        """Every ``(first N)`` cell of the record is N lowercase hex digits
        but the one section 24 supersedes: section 23 stands as written."""
        text = self.README.read_text(encoding="utf-8")
        self.assertEqual([(label, width, cell) for _, label, width, cell in self.short_prefixes(text)],
                         [self.SUPERSEDED])

    def test_the_superseded_prefix_is_corrected_by_a_later_entry(self):
        """The fifteen recorded characters begin the digest a later entry
        verified, and that entry names its first sixteen and all of it."""
        text = self.README.read_text(encoding="utf-8")
        lines = [line for line, label, width, cell in self.short_prefixes(text)
                 if (label, width, cell) == self.SUPERSEDED]
        self.assertEqual(len(lines), 1, "the superseded cell of section 23")
        line = lines[0]
        later = "\n".join(text.split("\n")[line:])
        digest = self.SEED_T200_MOT_SS
        self.assertEqual(f"`{digest[:15]}`", self.SUPERSEDED[2])
        self.assertIn(f"`{digest[:16]}`", later)
        self.assertIn(f"`{digest}`", later)


class DriverNoise(unittest.TestCase):
    """The crystal's driver under a constant current: the decks, the
    sensitivity and the 1/f phase noise of the noise record's section 30."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("driver_noise", directory / "driver_noise.py")
            cls.driver = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.driver)

    def test_the_ports_are_the_instances_outside_the_output_chain(self):
        driver = self.driver
        ports = driver.ports()
        lines = dut.load_dut()
        devices = noise.dut_devices("\n".join([*lines, noise.X1_CARD]))
        self.assertEqual(set(ports) | set(noise.BUFFER_DEVICES), {dev["name"] for dev in devices})
        self.assertEqual(len(ports), 15)
        for dev in devices:
            if dev["name"] in ports:
                self.assertEqual(ports[dev["name"]], (dev["d"], dev["s"]))

    def test_a_current_deck_differs_from_its_twin_by_the_current_line_alone(self):
        driver = self.driver
        twin = driver.twin()
        self.assertEqual(driver.deck(), twin)
        self.assertTrue(twin.splitlines()[1].endswith(" jit_per_cycle=400"))
        self.assertIn(".options method=trap interp trtol=0.0625\n", twin)
        self.assertNotIn("floor(time/", twin)
        for name, sign in (("mdp2", 1), ("mnbd", -1), ("mpdn", 1)):
            lines = driver.deck(name, sign).splitlines()
            added = [line for line in lines if line.startswith("Idrive ")]
            rest = [line for line in lines if not line.startswith("Idrive ")]
            self.assertEqual(rest, twin.splitlines())
            drain, source = driver.ports()[name]
            self.assertEqual(added, [f"Idrive {drain} {source} {sign * driver.current(name)!r}"])
            self.assertLess(lines.index(added[0]), lines.index(".control"))
        with self.assertRaises(ValueError):
            driver.deck("mb1n", 1)
        with self.assertRaises(ValueError):
            driver.deck("mdp1", 0)
        self.assertEqual(len(driver.decks()), 31)

    def test_the_current_is_a_tenth_of_the_drain_current_or_the_floor(self):
        driver = self.driver
        self.assertAlmostEqual(driver.current("mdp1"), 14.4843e-6)
        self.assertAlmostEqual(driver.current("mtail"), 29.0247e-6)
        self.assertEqual(driver.current("menp"), driver.CURRENT_FLOOR_A)
        self.assertEqual(driver.current("miref"), 2.4568e-6)
        self.assertEqual(driver.current("menip"), driver.CURRENT_FLOOR_A)
        self.assertTrue(all(driver.current(name) > 0.0 for name in driver.ports()))

    def test_sensitivity_takes_the_odd_part_and_its_scatter(self):
        reference = [41669.9] * 3
        plus = [r + 0.1 * k for r, k in zip(reference, (1.0, 1.2, 1.1))]
        minus = [r - 0.1 * k for r, k in zip(reference, (1.0, 1.2, 1.1))]
        found = self.driver.sensitivity(reference, plus, minus, 14.4843e-6)
        # Half the difference of the two directions' moves: the +I deck has the
        # longer period and the lower carrier, so K is negative here.
        blocks = [(1e12 / p - 1e12 / r - (1e12 / m - 1e12 / r)) / 2.0 for r, p, m in zip(reference, plus, minus)]
        self.assertTrue(all(b < 0.0 for b in blocks))
        self.assertEqual(len(found["blocks_hz"]), 3)
        for got, want in zip(found["blocks_hz"], blocks):
            self.assertAlmostEqual(got, want, places=9)
        self.assertAlmostEqual(found["k_hz_per_a"], sum(blocks) / 3 / 14.4843e-6, delta=1e-3)
        mean = sum(blocks) / 3
        error = math.sqrt(sum((b - mean) ** 2 for b in blocks) / 2 / 3)
        self.assertAlmostEqual(found["k_error_hz_per_a"], error / 14.4843e-6, delta=1e-3)
        # The even part of a symmetric pair is second order: under a
        # millihertz for a 0.1 ps move of a 41.67 ns period.
        self.assertLess(abs(found["even_hz_per_a"] * 14.4843e-6), 1e-3)
        with self.assertRaises(ValueError):
            self.driver.sensitivity(reference, plus[:2], minus, 1e-6)

    def test_the_phase_noise_of_a_slow_current(self):
        level = self.driver.phase_noise(1e6, 1e-21)
        self.assertAlmostEqual(level, 10 * math.log10(1e12 * 1e-21 / 2e8))
        self.assertAlmostEqual(level, -173.0103, places=3)
        self.assertEqual(self.driver.phase_noise(0.0, 1e-21), -math.inf)
        self.assertEqual(self.driver.phase_noise(1e6, 0.0), -math.inf)
        # A source of twice the PSD, or a carrier twice as sensitive, is 6 dB louder.
        self.assertAlmostEqual(self.driver.phase_noise(2e6, 1e-21) - level, 10 * math.log10(4.0))

    def test_the_record_holds_the_composed_decks(self):
        driver = self.driver
        rows = driver.recorded()
        self.assertEqual(set(rows), set(driver.decks()))
        for name, text in driver.decks().items():
            self.assertEqual(rows[name]["deck_sha256"], noise.hashlib.sha256(text.encode()).hexdigest()[:16])
            self.assertEqual(rows[name]["status"], "pass")
            self.assertEqual(rows[name]["settled"], "True")
            self.assertEqual(len(rows[name]["block_period_ps"].split()), 2)

    def test_the_summary_is_the_recorded_one(self):
        driver = self.driver
        rows = driver.recorded()
        sources = {d["name"]: d for d in json.loads((driver.base.HERE / "switching-sources.json").read_text())["devices"]}
        reference = [float(v) for v in rows["driver_ref"]["block_period_ps"].split()]
        total, resolved = 0.0, []
        for name in driver.ports():
            found = driver.sensitivity(reference, [float(v) for v in rows[driver.unit(name, 1)]["block_period_ps"].split()],
                                       [float(v) for v in rows[driver.unit(name, -1)]["block_period_ps"].split()], driver.current(name))
            if abs(found["k_hz_per_a"]) >= 2.0 * found["k_error_hz_per_a"]:
                resolved.append(name)
            total += 10 ** (driver.phase_noise(found["k_hz_per_a"], sources[name]["flicker_at_offset"]) / 10.0)
        self.assertAlmostEqual(10 * math.log10(total), -172.68, places=2)
        self.assertEqual(len(resolved), 10)
        self.assertEqual(set(driver.ports()) - set(resolved), {"mdp1", "mref", "menn", "menip", "mpdn"})

    def test_the_table_of_section_30_prints_the_summary(self):
        driver = self.driver
        text = (driver.base.HERE / "README.md").read_text().split("\n## 30. ", 1)[1].split("\n## ", 1)[0]
        table = {}
        for line in text.splitlines():
            cells = [cell.strip().replace("\u2212", "-") for cell in line.strip("|").split("|")]
            if line.startswith("| `"):
                table[cells[0].strip("`")] = cells
        self.assertEqual(set(table), set(driver.ports()))
        rows = driver.recorded()
        sources = {d["name"]: d for d in json.loads((driver.base.HERE / "switching-sources.json").read_text())["devices"]}
        blocks = lambda unit: [float(v) for v in rows[unit]["block_period_ps"].split()]

        for name, cells in table.items():
            found = driver.sensitivity(blocks("driver_ref"), blocks(driver.unit(name, 1)),
                                       blocks(driver.unit(name, -1)), driver.current(name))
            _printed(self, cells[3], found["k_hz_per_a"], name)
            _printed(self, cells[4], found["k_error_hz_per_a"], name)
            _printed(self, cells[5], found["even_hz_per_a"], name)
            for cell, value in zip(cells[6].split(" / "), found["blocks_hz"]):
                _printed(self, cell, value, name)
            if cells[8] != "not resolved":
                _printed(self, cells[8], driver.phase_noise(found["k_hz_per_a"], sources[name]["flicker_at_offset"]), name)


class KltDeckList(unittest.TestCase):
    """The noise decks as a ``klt sim`` deck-list request: the composed units,
    the request's pins and the collected report bound to the composed bytes."""

    DECK = ("* probe -- GENERATED\n", "B1 1 0 V = 1\n", "R1 1 0 1\n", ".control\n", "tran 1 1\n",
            "wrdata out.txt v(1)\n", "wrdata raw.txt v(1)\n", ".endc\n", ".end\n")

    def decks(self) -> dict[str, tuple[str, float]]:
        return {"det_t100": ("".join(self.DECK), 600.0), "all_t200": ("* other\n" + "".join(self.DECK), 5400.0)}

    def report(self, units: list[dict], **overrides) -> dict:
        return {"mode": "decks", "status": "pass", "units": [
            {"id": u["id"], "status": "pass", "exit_code": 0, "timed_out": False, "duration_s": 1.5,
             "engine_version": "47", "deck": u["deck"],
             "deck_sha256": hashlib.sha256((self.root / "decks" / u["deck"]).read_bytes()).hexdigest(),
             "outputs": u["outputs"], "missing_outputs": [], **overrides}
            for u in units]}

    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="klt-decks-")
        self.addClassCleanup(self.work.cleanup)
        self.root = Path(self.work.name)

    def test_file_digest_reads_bounded_blocks(self):
        # The digest of a waveform is that of its bytes, whatever the file's
        # length relative to the 256 KiB block: empty, one byte either side of
        # the boundary, and several blocks with a partial last one.
        block = 256 * 1024
        data = random.Random(54).randbytes(16 * block + 17)
        path = self.root / "export.txt"
        for size in (0, 1, block - 1, block, block + 1, len(data)):
            path.write_bytes(data[:size])
            with self.subTest(size=size):
                self.assertEqual(noise._sha256(path), hashlib.sha256(data[:size]).hexdigest())
                self.assertEqual(noise._sha256(str(path)), hashlib.sha256(data[:size]).hexdigest())
        # A 10,000-period export is tens of megabytes: the file is never held
        # whole, so the peak allocation does not grow with its length.
        del data
        tracing = tracemalloc.is_tracing()
        if not tracing:
            tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            before = tracemalloc.get_traced_memory()[0]
            noise._sha256(path)
            peak = tracemalloc.get_traced_memory()[1] - before
        finally:
            if not tracing:
                tracemalloc.stop()
        self.assertLess(peak, 4 * block)

    def test_deck_outputs_follow_the_wrdata_cards(self):
        self.assertEqual(noise.deck_outputs("".join(self.DECK)), ["out.txt", "raw.txt"])
        self.assertEqual(noise.deck_outputs("* none\nWRDATA a.txt v(1)\n  wrdata   b.txt  v(2)\n"), ["a.txt", "b.txt"])
        self.assertEqual(noise.deck_outputs("wrdata\nwrdata only\n"), ["only"])
        self.assertEqual(noise.deck_outputs("* wrdata a.txt is a comment\n"), [])

    def test_compose_writes_the_decks_and_declares_their_outputs(self):
        units = noise.compose(self.root / "decks", self.decks())
        self.assertEqual(units, [
            {"id": "det_t100", "deck": "det_t100.spice", "outputs": ["out.txt", "raw.txt"], "timeout_s": 600.0},
            {"id": "all_t200", "deck": "all_t200.spice", "outputs": ["out.txt", "raw.txt"], "timeout_s": 5400.0},
        ])
        self.assertEqual((self.root / "decks" / "det_t100.spice").read_text(), "".join(self.DECK))
        self.assertEqual((self.root / "decks" / "all_t200.spice").read_text(), "* other\n" + "".join(self.DECK))
        for unit_id, (deck, timeout_s) in (("a/b", ("".join(self.DECK), 1.0)), ("..", ("".join(self.DECK), 1.0)),
                                           ("x", ("".join(self.DECK), 0.0)), ("x", ("".join(self.DECK), math.inf)),
                                           ("x", ("* none\n.end\n", 1.0)),
                                           ("x", ("* reserved\nwrdata stdout.bin v(1)\n", 1.0)),
                                           (noise.KLT_SEALED_REPORT, ("".join(self.DECK), 1.0))):
            with self.subTest(unit=unit_id, timeout=timeout_s), self.assertRaises(ValueError):
                noise.compose(self.root / "refused", {unit_id: (deck, timeout_s)})
        self.assertFalse((self.root / "refused").exists())

    def test_request_pins_the_engine_and_the_fleet_profile(self):
        units = noise.compose(self.root / "decks", self.decks())
        request = noise.klt_request(units)
        self.assertEqual(request["backend"], "batch")
        self.assertEqual(request["models"], {"pdk": "gf180mcuD"})
        self.assertEqual(request["engine_version"], "47")
        self.assertEqual(request["options"], {"max_workers": 1, "timeout_s": 5400.0, "require_pdk_match": True})
        self.assertEqual(request["batch"], {"image_profile": "simlong", "capacity_wait_s": 600,
                                            "job_ceiling_check": "enforce"})
        self.assertEqual([{k: d[k] for k in ("id", "deck", "outputs", "timeout_s")} for d in request["decks"]], units)
        local = noise.klt_request(units, backend="local", max_workers=2)
        self.assertEqual(local["options"], {"max_workers": 2, "timeout_s": 5400.0})
        self.assertNotIn("batch", local)
        self.assertEqual(noise.klt_request(units, image_profile="sim", capacity_wait_s=0, ceiling_check="warn")["batch"],
                         {"image_profile": "sim", "capacity_wait_s": 0, "job_ceiling_check": "warn"})

    def test_requests_pack_the_decks_under_one_job_ceiling(self):
        units = [{"id": f"u{k}", "deck": f"u{k}.spice", "outputs": ["o.txt"], "timeout_s": t}
                 for k, t in enumerate((400.0, 800.0, 1500.0, 1500.0, 1500.0, 1500.0))]
        requests = noise.klt_requests(units)
        self.assertEqual([[d["id"] for d in r["decks"]] for r in requests],
                         [["u0", "u1", "u2", "u3", "u4"], ["u5"]])
        self.assertEqual([r["options"]["timeout_s"] for r in requests], [1500.0, 1500.0])
        self.assertEqual(noise.klt_requests(units[:2])[0]["options"]["timeout_s"], 800.0)
        self.assertEqual(len(noise.klt_requests(units, max_job_s=3600)), 3)
        self.assertEqual([[d["id"] for d in r["decks"]] for r in noise.klt_requests(units, max_job_s=1620.0)],
                         [["u0", "u1"], ["u2"], ["u3"], ["u4"], ["u5"]])
        with self.assertRaisesRegex(ValueError, "exceeds the fleet's 1500 s job ceiling"):
            noise.klt_requests(units, max_job_s=1500)
        self.assertEqual(noise.klt_requests([]), [])
        # The default profile's ceiling is half of simlong's.
        pair = [{**unit, "timeout_s": 1800.0} for unit in units[:2]]
        self.assertEqual(len(noise.klt_requests(pair)), 1)
        split = noise.klt_requests(pair, image_profile="sim")
        self.assertEqual([[d["id"] for d in r["decks"]] for r in split], [["u0"], ["u1"]])
        self.assertEqual({r["batch"]["image_profile"] for r in split}, {"sim"})
        for options in ({"image_profile": "sim", "max_job_s": 7200}, {"image_profile": "sim", "max_job_s": math.nan},
                        {"image_profile": "other"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                noise.klt_requests(pair, **options)

    def test_requests_never_pack_under_less_than_the_fleet_reserve(self):
        # The fleet bounds a job at the sum of its deck timeouts plus 120 s:
        # two 1750 s decks are 3620 s against the 3600 s of ``sim``.
        pair = [{"id": f"u{k}", "deck": f"u{k}.spice", "outputs": ["o.txt"], "timeout_s": 1750.0} for k in range(2)]
        self.assertEqual([[d["id"] for d in r["decks"]] for r in noise.klt_requests(pair, image_profile="sim")],
                         [["u0"], ["u1"]])
        for reserve_s in (60, 119.9, 0, -1, math.nan):
            with self.subTest(reserve_s=reserve_s), self.assertRaisesRegex(ValueError, "below the 120 s the fleet adds"):
                noise.klt_requests(pair, image_profile="sim", reserve_s=reserve_s)
        # At the ceiling exactly a group still fits; a larger reserve only splits sooner.
        fit = [{**unit, "timeout_s": 1740.0} for unit in pair]
        self.assertEqual(len(noise.klt_requests(fit, image_profile="sim")), 1)
        self.assertEqual(len(noise.klt_requests(fit, image_profile="sim", reserve_s=120)), 1)
        self.assertEqual(len(noise.klt_requests(fit, image_profile="sim", reserve_s=121)), 2)
        with self.assertRaisesRegex(ValueError, "exceeds the fleet's 3600 s job ceiling"):
            noise.klt_requests(fit, image_profile="sim", reserve_s=math.inf)

    def leave(self, unit: dict, udir: Path, run: str = "", **files: str) -> None:
        """A unit directory as the runner leaves it: recreated, with both
        streams, the outputs the unit reports and its ``unit.json``."""
        if udir.exists():
            shutil.rmtree(udir)
        udir.mkdir(parents=True)
        for name in ("stdout.bin", "stderr.bin", *unit["outputs"]):
            (udir / name).write_text(files.get(name, f"{name} of run {run}"))
        (udir / "unit.json").write_text(json.dumps({
            "record_version": 1, "key": {"deck_sha256": unit["deck_sha256"]}, "result": unit,
            "output_sha256": {name: hashlib.sha256((udir / name).read_bytes()).hexdigest()
                              for name in unit["outputs"]}}))

    def test_seal_refuses_a_unit_record_of_another_run(self):
        # Two runs under one unit id with different decks, as a retry that
        # reuses an output directory leaves them.
        runs = []
        for k, seconds in enumerate((600.0, 700.0)):
            self.root = Path(self.work.name) / f"run{k}"
            units = noise.compose(self.root / "decks", {"u": (f"* {k}\n" + "".join(self.DECK), seconds)})
            report = self.report(units)
            self.leave(report["units"][0], self.root / "out" / "u", str(k))
            runs.append((report, self.root / "out", self.root / "decks"))
        (report, out, decks), (_, other, _) = runs
        with self.assertRaisesRegex(ValueError, "different deck or version"):
            noise.seal_report(report, other, decks)
        rerun = {"units": [{**report["units"][0], "duration_s": 9.0}]}
        with self.assertRaisesRegex(ValueError, "different run"):
            noise.seal_report(rerun, out, decks)
        (out / "u" / "out.txt").write_text("overwritten")
        with self.assertRaisesRegex(ValueError, "differs from the unit record"):
            noise.seal_report(report, out, decks)
        (out / "u" / "unit.json").unlink()
        with self.assertRaisesRegex(ValueError, "no readable unit record"):
            noise.seal_report(report, out, decks)
        # A refused seal claims neither directory.
        self.assertFalse((out / noise.KLT_SEALED_REPORT).exists() or (other / noise.KLT_SEALED_REPORT).exists())
        self.leave(report["units"][0], out / "u", "0")
        sealed = noise.seal_report(report, out, decks)
        self.assertEqual(json.loads((out / noise.KLT_SEALED_REPORT).read_text()), sealed)
        self.assertEqual(sealed["units"][0]["manifest"], {"version": 1, "outputs": {
            name: hashlib.sha256(f"{name} of run 0".encode()).hexdigest() for name in ("out.txt", "raw.txt")}, "streams": {
            name: hashlib.sha256(f"{name} of run 0".encode()).hexdigest() for name in ("stdout.bin", "stderr.bin")}})
        self.assertNotIn("manifest", report["units"][0])
        # One execution, one directory; and a sealed report is not sealed again elsewhere.
        with self.assertRaisesRegex(ValueError, "already holds a sealed run"):
            noise.seal_report(report, out, decks)
        with self.assertRaisesRegex(ValueError, "already sealed"):
            noise.seal_report(sealed, self.root / "elsewhere", decks)

    def test_collected_units_refuse_a_rerun_into_the_sealed_directory(self):
        # One deck, one unit id, one output directory, run twice: the deck and
        # the rounded duration match, so klt's two reports are one document,
        # and only the waveform differs (an included file changed in between).
        units = noise.compose(self.root / "decks", {"u": ("".join(self.DECK), 600.0)})
        report, out, decks = self.report(units), self.root / "out", self.root / "decks"
        same = {"stdout.bin": "the same banner", "stderr.bin": ""}
        self.leave(report["units"][0], out / "u", "first", **same)
        sealed = noise.seal_report(report, out, decks)
        first = hashlib.sha256(b"out.txt of run first").hexdigest()
        self.assertEqual(noise.collected_units(sealed, out, decks)["u"]["files"]["out.txt"], first)
        # The retry: the runner replaces the directory and its unit.json, which agree with each other.
        self.leave(report["units"][0], out / "u", "retry", **same)
        self.assertEqual(self.report(units), report)
        self.assertNotEqual(hashlib.sha256((out / "u" / "out.txt").read_bytes()).hexdigest(), first)
        with self.assertRaisesRegex(ValueError, "'out.txt' differs from the sealed manifest"):
            noise.collected_units(sealed, out, decks)
        # The retry's own report was never sealed, and this directory takes no second seal.
        with self.assertRaisesRegex(ValueError, "not sealed"):
            noise.collected_units(self.report(units), out, decks)
        with self.assertRaisesRegex(ValueError, "already holds a sealed run"):
            noise.seal_report(self.report(units), out, decks)
        # A later session reads the sealed report from the directory: the same refusal.
        with self.assertRaisesRegex(ValueError, "differs from the sealed manifest"):
            noise.collected_units(json.loads((out / noise.KLT_SEALED_REPORT).read_text()), out, decks)
        # The first run's bytes are accepted again; a log that is not the sealed run's is not.
        self.leave(report["units"][0], out / "u", "first", **same)
        self.assertEqual(noise.collected_units(sealed, out, decks)["u"]["files"]["out.txt"], first)
        (out / "u" / "stdout.bin").write_text("another banner")
        with self.assertRaisesRegex(ValueError, "'stdout.bin' differs from the sealed manifest"):
            noise.collected_units(sealed, out, decks)
        # A manifest that does not cover the unit is not a seal.
        self.leave(report["units"][0], out / "u", "first", **same)
        entry = sealed["units"][0]
        for manifest, why in (({**entry["manifest"], "version": 2}, "different version"),
                              ({**entry["manifest"], "outputs": {"out.txt": first}}, "does not cover"),
                              ({**entry["manifest"], "streams": {}}, "does not cover"),
                              ({"version": 1}, "not sealed"), (None, "not sealed")):
            with self.subTest(manifest=manifest), self.assertRaisesRegex(ValueError, why):
                noise.collected_units({"units": [{**entry, "manifest": manifest}]}, out, decks)

    def test_collected_units_bind_the_report_to_the_composed_bytes(self):
        units = noise.compose(self.root / "decks", self.decks())
        report, out, decks = self.report(units), self.root / "out", self.root / "decks"
        for unit in report["units"]:
            self.leave(unit, out / unit["id"], **{"stdout.bin": "stdout of " + unit["id"], "stderr.bin": "",
                                                  "out.txt": "0 1\n1 2\n", "raw.txt": "0 3\n"})
        collected = noise.collected_units(noise.seal_report(report, out, decks), out, decks)
        self.assertEqual(list(collected), ["det_t100", "all_t200"])
        self.assertEqual(collected["det_t100"]["log"], "stdout of det_t100\n\n")
        self.assertEqual(collected["det_t100"]["deck_text"], "".join(self.DECK))
        self.assertEqual(collected["det_t100"]["directory"], out / "det_t100")
        self.assertEqual(collected["det_t100"]["files"], {"out.txt": hashlib.sha256(b"0 1\n1 2\n").hexdigest(),
                                                          "raw.txt": hashlib.sha256(b"0 3\n").hexdigest()})
        self.assertEqual(collected["det_t100"]["duration_s"], 1.5)
        for refused in (noise.collected_units, noise.seal_report):
            with self.subTest(refused=refused.__name__), self.assertRaisesRegex(ValueError, "different deck"):
                refused(self.report(units[:1], deck_sha256="0" * 64), self.root / "other", decks)
        with self.assertRaisesRegex(ValueError, "passed without the composed deck"):
            noise.collected_units(self.report(units[:1], deck_sha256=None), out, decks)
        # A unit the runner never executed, and one it killed: neither claims
        # an output, and a directory an earlier run left behind is not the
        # unrun unit's.
        unrun = {"id": "all_t200", "deck": "all_t200.spice", "status": "error", "exit_code": None,
                 "deck_sha256": None, "outputs": [], "missing_outputs": ["out.txt"],
                 "diagnostics": [{"severity": "error", "code": "batch_no_capacity", "message": "refused"}]}
        killed = {**self.report(units[:1], status="timeout", exit_code=None, timed_out=True, outputs=[],
                                missing_outputs=["out.txt", "raw.txt"])["units"][0],
                  "diagnostics": [{"severity": "error", "code": "timeout", "message": "killed"}]}
        again = self.root / "again"
        self.leave(killed, again / "det_t100", **{"stdout.bin": "partial", "stderr.bin": ""})
        shutil.copytree(out / "all_t200", again / "all_t200")
        lost = noise.collected_units({"units": [unrun]}, again, decks)
        self.assertEqual((lost["all_t200"]["log"], lost["all_t200"]["files"]), ("", {}))
        with self.assertRaisesRegex(ValueError, "not sealed"):
            noise.collected_units({"units": [killed]}, again, decks)
        sealed = noise.seal_report({"mode": "decks", "status": "error", "units": [killed, unrun]}, again, decks)
        self.assertEqual(sealed["units"][1]["manifest"], {"version": 1, "outputs": {}, "streams": {}})
        failed = noise.collected_units(sealed, again, decks)
        self.assertEqual((failed["det_t100"]["log"], failed["det_t100"]["files"]), ("partial\n\n", {}))
        self.assertEqual(failed["det_t100"]["diagnostics"], killed["diagnostics"])
        self.assertEqual((failed["all_t200"]["log"], failed["all_t200"]["files"]), ("", {}))
        self.assertEqual(failed["all_t200"]["missing_outputs"], ["out.txt"])
        self.assertEqual(failed["all_t200"]["diagnostics"], unrun["diagnostics"])
        (again / "det_t100" / "stdout.bin").write_text("of another run")
        with self.assertRaisesRegex(ValueError, "'stdout.bin' differs from the sealed manifest"):
            noise.collected_units(sealed, again, decks)
        self.assertEqual(noise.collected_units({"mode": "decks", "units": []}, out, decks), {})

    def klt(self, document: dict, returncode: int = 0, stderr: str = "", leave=lambda: None):
        """``klt sim`` replaced by a process that leaves ``leave()`` behind
        and prints ``document``; the argument vectors it was started with."""
        started: list[list[str]] = []

        def run(argv, **_):
            started.append(argv)
            leave()
            return subprocess.CompletedProcess(argv, returncode, json.dumps(document), stderr)

        return started, patch.object(noise.subprocess, "run", run)

    def test_klt_sim_seals_the_run_it_started_and_takes_one_run_per_directory(self):
        units = noise.compose(self.root / "decks", {"u": ("".join(self.DECK), 600.0)})
        request, out = self.root / "decks" / "request.json", self.root / "out"
        request.write_text(json.dumps(noise.klt_request(units, backend="local")))
        report = self.report(units)
        started, klt = self.klt(report, leave=lambda: self.leave(report["units"][0], out / "u", "first"))
        with klt:
            sealed = noise.klt_sim(request, out, "--backend", "local")
            self.assertEqual(started, [["klt", "sim", str(request), "-o", str(out), "--format", "json",
                                        "--backend", "local"]])
            self.assertEqual(json.loads((out / noise.KLT_SEALED_REPORT).read_text()), sealed)
            self.assertEqual(noise.collected_units(sealed, out, self.root / "decks")["u"]["files"]["out.txt"],
                             hashlib.sha256(b"out.txt of run first").hexdigest())
            # The sealed directory is refused before klt is started again.
            with self.assertRaisesRegex(ValueError, "already holds a sealed run"):
                noise.klt_sim(request, out, "--backend", "local")
            self.assertEqual(len(started), 1)
        # A unit that did not pass is sealed too; the caller gates on the status.
        killed = self.report(units, status="timeout", exit_code=None, timed_out=True, outputs=[],
                             missing_outputs=["out.txt", "raw.txt"])
        _, klt = self.klt({**killed, "status": "error"}, returncode=4,
                          leave=lambda: self.leave(killed["units"][0], self.root / "late" / "u", "late"))
        with klt:
            late = noise.klt_sim(request, self.root / "late", "--backend", "local")
        self.assertEqual((late["status"], late["units"][0]["manifest"]["outputs"]), ("error", {}))
        self.assertEqual(sorted(late["units"][0]["manifest"]["streams"]), ["stderr.bin", "stdout.bin"])
        # Nothing ran: a dry-run plan and a submit-only receipt come back as printed, unsealed.
        for k, document in enumerate(({"mode": "decks", "dry_run": True, "status": "valid", "staged_files": [],
                                       "units": [{key: units[0][key] for key in ("id", "deck", "outputs")}]},
                                      {"schema_version": 1, "status": "submitted", "job_id": "klt-sim-0", "unit_count": 1})):
            _, klt = self.klt(document)
            with self.subTest(document=document["status"]), klt:
                self.assertEqual(noise.klt_sim(request, self.root / f"plan{k}", "--dry-run"), document)
                self.assertFalse((self.root / f"plan{k}").exists())
        # Any other exit is the tool's failure, with what it printed.
        for returncode in (1, 2, 3):
            _, klt = self.klt({"error": {"code": "batch_job_ceiling_exceeded"}}, returncode, "klt sim: error: refused")
            with self.subTest(returncode=returncode), klt, self.assertRaisesRegex(
                    RuntimeError, f"exited {returncode}: klt sim: error: refused.*batch_job_ceiling_exceeded"):
                noise.klt_sim(request, self.root / "failed")

    def test_attached_units_reads_one_job_and_refuses_any_other_before_collecting(self):
        units = noise.compose(self.root / "decks",
                              {name: ("".join(self.DECK), 600.0) for name in ("done", "killed")})
        request = self.root / "decks" / "batch.json"
        passed, killed = self.report(units)["units"]
        killed.update(status="timeout", exit_code=None, timed_out=True, outputs=[],
                      missing_outputs=["out.txt", "raw.txt"])
        unnamed = {"mode": "decks", "status": "error", "units": [passed, killed]}
        document = {**unnamed, "environment": {"remote": {"job_id": "klt-sim-a"}}}

        def leave(run):
            return lambda: [self.leave(unit, run / unit["id"], run_id) for unit, run_id in
                            ((passed, "first"), (killed, "second"))]

        run = self.root / "run"
        attach = ["klt", "sim", str(request), "-o", str(run), "--format", "json",
                  "--backend", "batch", "--attach", "klt-sim-a"]
        started, klt = self.klt(document, returncode=4, leave=leave(run))
        with klt:
            attached = noise.attached_units(request, run, "klt-sim-a")
            self.assertEqual(started, [attach])
            self.assertEqual({k: u["status"] for k, u in attached.items()}, {"done": "pass", "killed": "timeout"})
            self.assertEqual(sorted(attached["done"]["files"]), ["out.txt", "raw.txt"])
            self.assertEqual(attached["killed"]["files"], {})
            # The sealed report is read back: nothing is invoked again.
            self.assertEqual(noise.attached_units(request, run, "klt-sim-a"), attached)
            with patch.object(noise, "collected_units") as collect, \
                    self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b: move it aside"):
                noise.attached_units(request, run, "klt-sim-b")
            collect.assert_not_called()
            self.assertEqual(started, [attach])
        # A report that names no job, attached now and then read back sealed.
        run = self.root / "unnamed"
        started, klt = self.klt(unnamed, returncode=4, leave=leave(run))
        with klt, patch.object(noise, "collected_units") as collect:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "job None, not of klt-sim-a"):
                    noise.attached_units(request, run, "klt-sim-a")
            self.assertEqual(len(started), 1)
            collect.assert_not_called()


class SustainingNoise(unittest.TestCase):
    """What the +10 kHz reading of the candidate is made of: the white floor
    of a period jitter, the motional-current noise bench and the record of the
    noise record's section 31."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("sustaining_noise", directory / "sustaining_noise.py")
            cls.sustaining = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.sustaining)

    def test_the_floor_of_a_white_period_jitter(self):
        floor = self.sustaining.floor
        # The chain's own jitter, computed in section 27 from the sources at
        # their period averages, stands within 0.2 dB of the white floor of its
        # period RMS (1.792 ps, no hold, against -151.02 dBc/Hz there).
        self.assertAlmostEqual(floor(1.792, 24e6), -151.19, places=2)
        self.assertLess(abs(floor(1.792, 24e6) + 151.02), 0.2)
        self.assertAlmostEqual(floor(3.584, 24e6) - floor(1.792, 24e6), 10 * math.log10(4.0), places=9)

    def test_the_part_above_the_floor(self):
        excess = self.sustaining.excess
        self.assertAlmostEqual(excess(-141.73, -150.85), -142.30, places=2)
        self.assertEqual(excess(-151.0, -150.85), -math.inf)
        self.assertEqual(excess(-152.38, -150.85), -math.inf)
        # A reading far above its floor is its own part.
        self.assertAlmostEqual(excess(-120.0, -150.85), -120.0, delta=0.005)

    def test_both_sidebands_give_the_phase_noise(self):
        level = self.sustaining.level
        self.assertAlmostEqual(level(1e-23, 1e-23, 1e-3), 10 * math.log10(1e-23 / 1e-6), places=12)
        # One sideband alone, or a carrier of twice the current, is 3 dB lower.
        self.assertAlmostEqual(level(1e-23, 0.0, 1e-3) - level(1e-23, 1e-23, 1e-3), -10 * math.log10(2.0), places=12)
        self.assertAlmostEqual(level(1e-23, 1e-23, 2e-3) - level(1e-23, 1e-23, 1e-3), -10 * math.log10(4.0), places=12)

    def test_a_planted_sideband_reads_its_level_through_the_estimator(self):
        # The absolute scale, against the estimator the records are read with:
        # one current sideband of known power beside a carrier.
        f0, offset, i_peak, amplitude, enbw = 24e6, 1e6, 1.0, 1e-4, 50e3
        step = 1.0 / (40 * f0)
        t = [k * step for k in range(int(0.4e-3 / step))]
        y = [i_peak * math.sin(2 * math.pi * f0 * ti) + amplitude * math.sin(2 * math.pi * (f0 + offset) * ti) for ti in t]
        read = noise.phase_noise(t, y, 0.0, offset=offset, enbw_max=enbw)
        # The line holds amplitude^2 / 2; as a density it is that over the
        # bandwidth of the estimate. Half a decibel of the window's scalloping.
        density = amplitude ** 2 / 2.0 / read["enbw_hz"]
        self.assertAlmostEqual(read["l_dbc_hz"], self.sustaining.level(density, 0.0, i_peak), delta=1.0)

    def test_the_bench_is_the_enabled_candidate_with_the_crystal_complete(self):
        sustaining, fixture = self.sustaining, dut.FIXTURES["N"]
        lines = sustaining.bench(sustaining.CARRIERS[400]).splitlines()
        self.assertEqual(lines[2:7], dut.model_lines(dut.NOMINAL))
        self.assertIn(f".param vdd_val={dut.NOMINAL.vdd!r}", lines)
        self.assertEqual(lines[lines.index("VEN en 0 {vdd_val}") + 1], noise.X1_CARD)
        # A zero-volt source between XIN and the motional inductor, read
        # across a noiseless ohm: the current through it is the motional current.
        self.assertEqual(["Lm x1 n1 " + repr(fixture.l_m), "Cm n1 n2 " + repr(fixture.c_m), f"Rm n2 xout {fixture.r_m!r}",
                          "Vsen xin x1 DC 0", "Hm mson 0 Vsen 1", f"C0 xin xout {fixture.c_0!r}"],
                         lines[lines.index("Vsen xin x1 DC 0") - 3:lines.index("Vsen xin x1 DC 0") + 3])
        self.assertNotIn("Iseed", "\n".join(lines))
        self.assertIn(f"Cload clk 0 {dut.C_LOAD_50F!r}", lines)
        control = lines[lines.index(".control") + 1:]
        self.assertEqual(control[:6], ["set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale", "op",
                                       "noise v(mson) vdd lin 6401 20799569.0 27199569.0 1"])
        self.assertEqual(control[6], "setplot noise1")
        self.assertEqual(control[-2:], [".endc", ".end"])
        self.assertEqual(control[7].split()[0], "wrdata")
        self.assertEqual(control[7].split()[1], "motional.txt")
        self.assertEqual(control[7].split()[2:], sustaining.vectors())
        self.assertEqual(control[7].split()[2], "onoise_spectrum")
        self.assertEqual(control[7].split()[3:5], ["onoise.m.x1.mdp1.id", "onoise.m.x1.mdp1.1overf"])
        self.assertEqual(len(control[7].split()[2:]), 1 + 2 * 25)
        carrier = sustaining.CARRIERS[800]
        sweep = [line for line in sustaining.bench(carrier).splitlines() if line.startswith("noise ")][0]
        self.assertEqual(sweep.split()[5:], [repr(carrier - sustaining.SPAN_HZ), repr(carrier + sustaining.SPAN_HZ), "1"])
        for name in sustaining.instances():
            self.assertIn(f"onoise.m.x1.{name}.id", sustaining.vectors())
        self.assertEqual(set(sustaining.instances()) | set(noise.BUFFER_DEVICES),
                         {dev["name"] for dev in noise.dut_devices("\n".join([*dut.load_dut(), noise.X1_CARD]))})

    def test_the_record_holds_the_composed_benches(self):
        sustaining = self.sustaining
        with (sustaining.base.HERE / sustaining.RECORD.name).open() as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
            self.assertEqual(reader.fieldnames, list(sustaining.FIELDS))
        self.assertEqual({(int(row["carrier_hz"]), float(row["offset_hz"]), row["unit"]) for row in rows},
                         {(carrier, offset, name) for carrier in sustaining.CARRIERS.values() for offset in sustaining.OFFSETS_HZ
                          for name in (sustaining.TOTAL, *sustaining.instances())})
        self.assertEqual(len(rows), 2 * len(sustaining.OFFSETS_HZ) * 26)
        found = sustaining.recorded()
        for carrier in sustaining.CARRIERS.values():
            for offset, units in found[carrier].items():
                for name, part in units.items():
                    self.assertAlmostEqual(part["l_dbc_hz"], sustaining.level(part["psd_upper"], part["psd_lower"], math.sqrt(2.0) * sustaining.IRMS_A), delta=1e-3)
        # The instances are parts of the whole candidate: the rest is the
        # resistors' terminals and Rm.
        for carrier, offsets in found.items():
            for offset, units in offsets.items():
                whole = units[sustaining.TOTAL]
                summed = sum(part["psd_upper"] + part["psd_lower"] for name, part in units.items() if name != sustaining.TOTAL)
                self.assertLessEqual(summed, whole["psd_upper"] + whole["psd_lower"])
                self.assertGreater(summed, 0.5 * (whole["psd_upper"] + whole["psd_lower"]))

    def test_the_prediction_falls_as_the_inverse_square_and_does_not_follow_the_step(self):
        found = self.sustaining.recorded()
        for carrier, offsets in found.items():
            levels = [offsets[offset][self.sustaining.TOTAL]["l_dbc_hz"] for offset in self.sustaining.OFFSETS_HZ]
            self.assertAlmostEqual(levels[0], -181.21, delta=0.05)
            # Twenty decibels per decade from +30 kHz to +3 MHz, the far side
            # of the pole (100 / 30 is 10.46 dB), and the law already at +10 kHz.
            self.assertAlmostEqual(levels[2] - levels[1], -10.456, delta=0.02)
            self.assertAlmostEqual(levels[3] - levels[2], -9.542, delta=0.02)
            self.assertAlmostEqual(levels[5] - levels[1], -39.68, delta=0.1)
            self.assertAlmostEqual(levels[1] - levels[0], -9.53, delta=0.1)
        coarse, fine = (found[carrier] for carrier in self.sustaining.CARRIERS.values())
        for offset in self.sustaining.OFFSETS_HZ:
            self.assertAlmostEqual(coarse[offset][self.sustaining.TOTAL]["l_dbc_hz"], fine[offset][self.sustaining.TOTAL]["l_dbc_hz"], delta=0.05)

    def test_the_bias_network_leads_the_prediction(self):
        found = self.sustaining.recorded()[self.sustaining.CARRIERS[400]]
        at = {name: part["l_dbc_hz"] for name, part in found[noise.OFFSET].items()}
        instances = sorted((name for name in at if name != self.sustaining.TOTAL), key=at.get, reverse=True)
        self.assertEqual(set(instances[:4]), {"mnm", "miref", "mnbd", "mpbd"})
        self.assertGreater(at[self.sustaining.TOTAL], at["mnm"])
        for name, want in (("mnm", -188.57), ("mdp1", -192.48), ("mdp2", -192.72), ("mtail", -216.6), ("mb1n", -259.2)):
            self.assertAlmostEqual(at[name], want, delta=0.05)
        # No instance of the output chain reaches the motional branch.
        self.assertTrue(all(at[name] < -247.0 for name in noise.BUFFER_DEVICES))
        self.assertAlmostEqual(sum(10 ** (at[name] / 10) for name in self.sustaining.instances()) / 10 ** (at[self.sustaining.TOTAL] / 10), 0.989, delta=0.002)

    def test_the_table_is_the_recorded_one(self):
        sustaining = self.sustaining
        table = sustaining.table()
        self.assertEqual([(row["steps"], row["kind"]) for row in table[::4]],
                         [(400, "jitter record"), (400, "phase record"), (800, "jitter record")])
        self.assertTrue(all(row["records"] == 8 for row in table))
        first, phase, fine = table[0], table[4], table[8]
        for got, want in zip((first["raw_rms_ps"], phase["raw_rms_ps"], fine["raw_rms_ps"]), (1.8626, 1.8671, 1.8921)):
            self.assertAlmostEqual(got, want, places=4)
        self.assertAlmostEqual(first["floor_db"], -150.85, places=2)
        for key, want in (("read_dbc_hz", -141.73), ("read_error_db", 1.62), ("above_dbc_hz", -142.30), ("ac_dbc_hz", -181.21)):
            self.assertAlmostEqual(first[key], want, places=2)
        self.assertAlmostEqual(phase["read_dbc_hz"], -138.42, places=2)
        self.assertAlmostEqual(phase["above_dbc_hz"], -138.67, places=2)
        self.assertAlmostEqual(fine["read_dbc_hz"], -144.49, places=2)
        self.assertAlmostEqual(fine["above_dbc_hz"], -145.67, places=2)
        # Only the jitter records at T/400 read under their floor at 1 MHz.
        self.assertTrue(math.isinf(table[3]["above_dbc_hz"]))
        self.assertFalse(any(math.isinf(row["above_dbc_hz"]) for row in table if row is not table[3]))
        self.assertEqual([row["offset_hz"] for row in table[:4]], [1e4, 3e4, 1e5, 1e6])
        self.assertAlmostEqual(sustaining.remainder(1.8626, 1.701), 0.759, places=3)
        self.assertAlmostEqual(sustaining.remainder(1.8921, 1.765), 0.682, places=3)

    def test_the_scatter_behind_the_part_above_the_floor(self):
        scatter, cycle = self.sustaining.scatter_hz, dut.FIXTURES["N"].t_cycle
        self.assertAlmostEqual(scatter(-142.30, 1e4, cycle / 400), 75.2, delta=0.1)
        self.assertAlmostEqual(scatter(-145.67, 1e4, cycle / 800), 72.1, delta=0.1)
        # A reading 6 dB higher is twice the scatter; a step twice as long is
        # sqrt(2) less of it at the same reading.
        self.assertAlmostEqual(scatter(-136.30, 1e4, cycle / 400) / scatter(-142.30, 1e4, cycle / 400), 2.0, delta=0.01)
        self.assertAlmostEqual(scatter(-142.30, 1e4, 2 * cycle / 400) / scatter(-142.30, 1e4, cycle / 400), 1 / math.sqrt(2.0), places=9)

    def test_a_planted_carrier_scatter_is_recovered_through_the_estimator(self):
        # A carrier error of known RMS, redrawn every ``hold``, read by the
        # estimator of the records and inverted back to hertz.
        f0, offset, sigma, hold_points = 1e6, 20e3, 100.0, 20
        step = 1.0 / (20 * f0)
        hold = hold_points * step
        rng = random.Random(31)
        t, y, phase, error = [], [], 0.0, 0.0
        for k in range(int(20e-3 / step)):
            if k % hold_points == 0:
                error = rng.gauss(0.0, sigma)
            t.append(k * step)
            y.append(math.sin(2 * math.pi * f0 * k * step + phase))
            phase += 2 * math.pi * error * step
        read = noise.phase_noise(t, y, 0.0, offset=offset, enbw_max=4e3)
        self.assertGreater(read["spectra"], 20)
        self.assertAlmostEqual(self.sustaining.scatter_hz(read["l_dbc_hz"], offset, hold), sigma, delta=0.2 * sigma)

    def test_the_table_of_section_31_prints_the_record(self):
        sustaining = self.sustaining
        text = (sustaining.base.HERE / "README.md").read_text().split("\n## 31. ", 1)[1].split("\n## ", 1)[0]
        # The table of the records follows its header line; the other tables of
        # the section have other columns.
        lines = text.splitlines()
        start = lines.index(next(line for line in lines if line.startswith("| Group"))) + 2
        cells = {}
        for line in lines[start:]:
            if not line.startswith("|"):
                break
            group, offset, *values = [cell.strip().replace("\u2212", "-") for cell in line.strip("|").split("|")]
            cells[(group, float(offset.removesuffix(" kHz")) * 1e3)] = values
        table = {(f"T/{row['steps']} {row['kind']}", row["offset_hz"]): row for row in sustaining.table()}
        self.assertEqual(len(table), 12)
        self.assertEqual(set(cells), set(table))

        for key, values in cells.items():
            row, where = table[key], f"{key[0]} {key[1]:g} Hz"
            self.assertEqual(values[0], "8")
            _printed(self, values[1], row["floor_db"], where)
            _printed(self, values[2], row["read_dbc_hz"], where)
            _printed(self, values[3], row["read_error_db"], where)
            if values[4] != "under the floor":
                _printed(self, values[4], row["above_dbc_hz"], where)
            else:
                self.assertTrue(math.isinf(row["above_dbc_hz"]))
            _printed(self, values[5], row["ac_dbc_hz"], where)

    def test_the_per_instance_table_of_section_31_prints_the_record(self):
        sustaining = self.sustaining
        text = (sustaining.base.HERE / "README.md").read_text().split("\n## 31. ", 1)[1].split("\n## ", 1)[0]
        lines = text.splitlines()
        header = "| Part of the candidate | L(+10 kHz) (dBc/Hz) | L(+1 MHz) (dBc/Hz) |"
        self.assertEqual(lines.count(header), 1)
        offsets = (noise.OFFSET, 1e6)
        table = {}
        for line in lines[lines.index(header) + 2:]:
            if not line.startswith("|"):
                break
            label, *values = [cell.strip().strip("*").replace("\u2212", "-") for cell in line.strip("|").split("|")]
            table[label] = values
        found = sustaining.recorded()[sustaining.CARRIERS[400]]
        levels = {offset: {name: part["l_dbc_hz"] for name, part in found[offset].items()} for offset in offsets}
        highest = {offset: max(noise.BUFFER_DEVICES, key=levels[offset].get) for offset in offsets}
        self.assertEqual(len(noise.BUFFER_DEVICES), 10)
        self.assertEqual(len(set(highest.values())), 1)
        rows = {f"`{name}`": {offset: levels[offset][name] for offset in offsets}
                for name in ("mnm", "miref", "mnbd", "mpbd", "mref", "mdp1", "mdp2", "mlr", "mlm", "menn", "mtail")}
        rows[f"the ten instances of the output chain, the highest `{highest[noise.OFFSET]}`"] = {
            offset: max(levels[offset][name] for name in noise.BUFFER_DEVICES) for offset in offsets}
        rows["both resistors' terminal resistors and `Rm`"] = {
            offset: sustaining.excess(levels[offset][sustaining.TOTAL], 10 * math.log10(sum(
                10 ** (level / 10) for name, level in levels[offset].items() if name != sustaining.TOTAL)))
            for offset in offsets}
        rows["the whole candidate"] = {offset: levels[offset][sustaining.TOTAL] for offset in offsets}
        self.assertEqual(set(table), set(rows))
        for label, values in table.items():
            self.assertEqual(len(values), len(offsets))
            for cell, offset in zip(values, offsets):
                _printed(self, cell, rows[label][offset], f"{label} {offset:g} Hz")


def _pdk_root() -> str | None:
    """The installed gf180mcuD the candidate's benches need, or None."""
    root = os.environ.get("PDK_ROOT", str(Path.home() / ".ciel"))
    return root if (Path(root) / "gf180mcuD" / "SOURCES").is_file() else None


class PlantNoise(unittest.TestCase):
    """The PHASE-NOISE flow on the candidate against a plant in the crystal:
    the noise record's section 32."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("plant_noise", directory / "plant_noise.py")
            cls.plant = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.plant)

    def test_the_plant_is_in_series_with_the_motional_resistor(self):
        fixture = dut.FIXTURES["N"]
        plant = noise.Plant(4e-11, 5, 7)
        lines = noise.plant_lines(dut.crystal_lines(fixture), plant, 0.625e-9, 0.8e-3)
        crystal = dut.crystal_lines(fixture)
        k = [line.split()[0] for line in crystal].index("Rm")
        self.assertEqual(lines[:k], crystal[:k])
        self.assertEqual(lines[k + 2:], crystal[k + 1:])
        # The source sits between Cm's node and Rm, as the crystal's own
        # source does (``crystal_noise_lines``), with the hold of the deck.
        rms = noise.trnoise_na(4e-11, 0.625e-9)
        self.assertEqual(lines[k].split()[1:3], [crystal[k].split()[1], "npl"])
        self.assertEqual(lines[k], f"Bplant n2 npl V = {noise.white_noise(rms, 0.625e-9, 'held', 5, 7, 0.8e-3)}")
        self.assertEqual(lines[k + 1], "Rm npl xout 20.0")
        self.assertEqual(lines[k + 1].split()[1:], ["npl", *crystal[k].split()[2:]])
        self.assertAlmostEqual(noise.trnoise_psd(rms, 0.625e-9), 4e-11)
        with self.assertRaises(ValueError):
            noise.plant_lines([*crystal, crystal[k]], plant, 0.625e-9)
        with self.assertRaises(ValueError):
            noise.plant_lines([line for line in crystal if line.split()[0] != "Rm"], plant, 0.625e-9)

    def test_a_plant_refuses_what_a_held_source_refuses(self):
        for bad in (0.0, -1e-11, math.inf, math.nan):
            with self.assertRaises(ValueError):
                noise.Plant(bad)
        with self.assertRaises(ValueError):
            noise.Plant(1e-11, 5, -1)
        with self.assertRaises(ValueError):
            noise.Plant(1e-11, 5, 1.5)
        with self.assertRaises(ValueError):
            noise.Plant(1e-11, noise.HELD_STREAMS)
        # A dense stream past the engine's turn count at the record's end.
        with self.assertRaises(ValueError):
            noise.plant_lines(dut.crystal_lines(dut.FIXTURES["N"]), noise.Plant(1e-11, 5, 1_400_000_000), 0.625e-9, 0.8e-3)

    def test_the_plant_needs_the_hold_and_the_held_source(self):
        seeded = self.plant.base.seeded_pair
        options = dict(hold=0.625e-9, shift=3, dense=True, plant=noise.Plant(4e-11, 5, 3), t_en=30e-6, tail=0.12e-3,
                       window=5e-6, jit_cycles=600)
        with self.assertRaises(ValueError):
            seeded.deck(400, None, **options)
        plant = options["plant"]
        for bad in ({"nt": None}, {"nt": 0.625e-9, "source": "trnoise"}):
            with self.assertRaises(ValueError):
                noise.dut_settling_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 30e-6, 30e-6 + 0.12e-3, [],
                                        jit_cycles=600, plant=plant, **bad)
        text = seeded.deck(400, "crystal", **options)
        header = next(line for line in text.splitlines() if line.startswith("* dut="))
        self.assertIn(" nt=6.25e-10 source=held ", header)
        self.assertIn(f" plant_psd={4e-11!r} plant_stream=5 plant_shift=3", header)
        self.assertIn("Bplant nrm npl V = ", text)
        self.assertTrue(noise.noise_enabled(text))
        bare = seeded.deck(400, "crystal", **{k: v for k, v in options.items() if k != "plant"})
        self.assertNotIn("plant_psd", bare)
        self.assertNotIn("Bplant", bare)

    def test_the_closed_form_is_the_crystal_s_own_noise_and_the_draft_s_plant(self):
        fixture, offset = dut.FIXTURES["N"], noise.OFFSET
        i_peak = math.sqrt(2.0) * self.plant.sustaining.IRMS_A
        # The closed form of the crystal's own source, -200.81 dBc/Hz. The
        # ``Rm`` row of section 31 is the AC bench's figure for the same source,
        # left as the remainder of the whole candidate: -200.79 dBc/Hz.
        own = noise.planted_phase_psd(noise.thermal_psd(fixture.r_m, 25.0), offset, fixture, i_peak)
        closed = 10 * math.log10(own / 2.0)
        sustaining = self.plant.sustaining
        levels = {name: part["l_dbc_hz"]
                  for name, part in sustaining.recorded()[sustaining.CARRIERS[400]][offset].items()}
        row = sustaining.excess(levels[sustaining.TOTAL], 10 * math.log10(sum(
            10 ** (level / 10) for name, level in levels.items() if name != sustaining.TOTAL)))
        self.assertAlmostEqual(closed, row, delta=0.012)
        # Section 32 quotes both.
        text = (sustaining.base.HERE / "README.md").read_text().split("\n## 32. ", 1)[1].split("\n## ", 1)[0]
        quoted = re.findall(r"the closed form is \u2212([\d.]+) dBc/Hz at \+10 kHz, which is the `Rm` row of "
                            r"section 31 \(\u2212([\d.]+)\) to ([\d.]+) dB", text)
        self.assertEqual(len(quoted), 1)
        _printed(self, "-" + quoted[0][0], closed, "the closed form")
        _printed(self, "-" + quoted[0][1], row, "the `Rm` row")
        self.assertLessEqual(abs(closed - row), float(quoted[0][2]))
        # The draft's planted control: S_phi of 2e-12 rad^2/Hz at +10 kHz.
        psd = self.plant.series_psd(-120.0)
        self.assertAlmostEqual(noise.planted_phase_psd(psd, offset, fixture, i_peak), noise.PHASE_PLANT, delta=1e-20)
        self.assertAlmostEqual(noise.plant_psd(noise.PHASE_PLANT, offset, fixture, i_peak), psd)
        # White frequency noise: the phase spectrum falls by 20 dB per decade.
        for coarse, fine in ((1e4, 1e5), (1e5, 1e6), (3e4, 3e5)):
            self.assertAlmostEqual(10 * math.log10(noise.planted_phase_psd(psd, fine, fixture, i_peak)
                                                   / noise.planted_phase_psd(psd, coarse, fixture, i_peak)), -20.0, places=9)
        # Twice the motional current, a quarter of the phase noise; the slope
        # of the resonator's reactance is 2 L_m per rad/s, not L_m.
        self.assertAlmostEqual(10 * math.log10(noise.planted_phase_psd(psd, offset, fixture, 2 * i_peak) / noise.PHASE_PLANT),
                               -10 * math.log10(4.0), places=9)
        half = dut.Fixture("half", 10e-12, 20.0, 1.2e-12, 3.4e-15, 23996358.0, 2e-12)
        self.assertAlmostEqual(noise.planted_phase_psd(psd, offset, half, i_peak) / noise.PHASE_PLANT, 1.0, delta=1e-12)
        with self.assertRaises(ValueError):
            noise.planted_phase_psd(psd, 0.0, fixture, i_peak)
        with self.assertRaises(ValueError):
            noise.plant_psd(0.0, offset, fixture, i_peak)

    def test_the_planted_decks_differ_from_their_twins_by_the_plant_alone(self):
        plant, seeded = self.plant, self.plant.base.seeded_pair
        quiet = plant.unit_options()[plant.plant_unit(-120.0, 3)]
        twins = {plant.plant_unit(-120.0, 3): seeded.deck(400, "crystal", **{k: v for k, v in quiet.items() if k not in ("plant", "steps", "sources")}),
                 plant.all_unit(-120.0, 3): plant.dense.deck(plant.dense.split_unit(400, 3)),
                 plant.all_unit(-140.0, 2): plant.dense.deck(plant.dense.split_unit(400, 2))}

        def body(lines):
            return [line for line in lines if not line.startswith(("* dut=", "Rm ", "Bplant "))]

        for unit, twin in twins.items():
            new, old = plant.deck(unit).splitlines(), twin.splitlines()
            self.assertEqual(body(new), body(old))
            self.assertEqual(len([line for line in new if line.startswith("Bplant ")]), 1)
            self.assertIn("Rm npl xout 20.0", new)
            self.assertNotIn("Rm npl xout 20.0", old)
            self.assertIn("Rm nrm xout 20.0", old)
            header = [line for line in new if line.startswith("* dut=")]
            self.assertEqual(len(header), 1)
            token = re.search(r" plant_psd=\S+ plant_stream=\d+ plant_shift=\d+", header[0])[0]
            self.assertEqual(header[0].replace(token, ""), next(line for line in old if line.startswith("* dut=")))
            source = plant.plant_of(unit)
            self.assertEqual(token, f" plant_psd={source.psd!r} plant_stream={plant.STREAM} plant_shift={source.shift}")
            planted = next(line for line in new if line.startswith("Bplant "))
            self.assertEqual(planted.split()[1:3], ["nrm", "npl"])
            self.assertEqual(planted, f"Bplant nrm npl V = {noise.white_noise(noise.trnoise_na(source.psd, plant.HOLD), plant.HOLD, 'held', plant.STREAM, source.shift)}")
        # The candidate without a source is the section 26 deck at this
        # tolerance, with the crystal noiseless.
        det = plant.deck(plant.det_unit(1))
        self.assertNotIn("plant_psd", det)
        self.assertIn("Rm n2 xout 20.0", det)
        self.assertNotIn("Bnrm", det)
        self.assertIn(" trtol=0.0625", det)
        for unit in (plant.plant_unit(-150.0, 8), plant.all_unit(-140.0, 1)):
            header = next(line for line in plant.deck(unit).splitlines() if line.startswith("* dut="))
            self.assertIn(" nt=6.25e-10 ", header)
            self.assertIn(" jit_per_cycle=400 ", header)
            self.assertEqual(" held_streams=dense" in header, unit.startswith("all_"))
            self.assertEqual(" sources=" in header, unit.startswith("all_"))
        self.assertNotEqual(plant.deck(plant.plant_unit(-120.0, 1)), plant.deck(plant.plant_unit(-120.0, 2)))

    def test_the_jobs_are_pools_of_eight_at_the_setting_of_the_dense_records(self):
        plant = self.plant
        units = [u for members in plant.JOBS.values() for u in members]
        self.assertEqual(len(units), len(set(units)))
        self.assertTrue(all(0 < len(members) <= plant.base.POOL for members in plant.JOBS.values()))
        self.assertEqual(plant.CAMPAIGN.long, ())
        self.assertEqual(set(plant.CAMPAIGN.jobs), {"plant-a", "plant-b", "plant-all"})
        self.assertTrue(set(units) <= set(plant.unit_options()))
        self.assertEqual(plant.STEPS, 400)
        self.assertEqual(plant.TRTOL, plant.dense.TRTOL)
        self.assertEqual((plant.HOLD, plant.STREAM), (plant.base.HOLD_S[400], noise.DENSE_STREAMS + 1))
        # Every planted level is in a job, the plant alone in four realizations
        # or more, and beside every source in two.
        for level in plant.LEVELS:
            self.assertEqual(sum(u in units for u in (plant.plant_unit(level, r) for r in plant.REALIZATIONS)), 4 if level in (-140.0, -150.0) else 2 if level == -130.0 else 5)
        for level in (-120.0, -140.0):
            self.assertEqual([u for u in units if u.startswith(f"all_m{abs(level):.0f}_")], [plant.all_unit(level, 1), plant.all_unit(level, 2)])
        self.assertEqual([u for u in units if u.startswith("plant_det")], ["plant_det"])

    def test_the_prediction_carries_the_stream_s_own_level_in_its_window(self):
        plant = self.plant
        carrier, i_peak = 23999569.0, math.sqrt(2.0) * 2.7386e-3
        rising = [k / carrier for k in range(plant.edges.OFFSET_PERIODS)]
        planted = plant.plant_of(plant.plant_unit(-120.0, 1))
        # Stream 5's window of realization 1 is 4.2 dB under its nominal
        # level at +10 kHz; the prediction is the closed form at that level.
        self.assertEqual({k: round(v, 2) for k, v in plant.planted_reading(planted, plant.HOLD, rising, carrier, i_peak).items()},
                         {1e4: -124.25, 3e4: -131.74, 1e5: -144.98, 1e6: -166.29})
        self.assertEqual({k: round(v, 2) for k, v in plant.nominal_level(planted, i_peak).items()},
                         {1e4: -120.0, 3e4: -129.54, 1e5: -140.0, 1e6: -160.0})
        # Linear in the plant: a tenth of the PSD reads 10 dB lower.
        tenth = noise.Plant(planted.psd / 10.0, planted.stream, planted.shift)
        for offset, value in plant.planted_reading(planted, plant.HOLD, rising, carrier, i_peak).items():
            self.assertAlmostEqual(plant.planted_reading(tenth, plant.HOLD, rising, carrier, i_peak)[offset] - value, -10.0, places=9)
        self.assertNotEqual(plant.plant_of(plant.plant_unit(-120.0, 1)).shift, plant.plant_of(plant.plant_unit(-120.0, 2)).shift)
        # The shift is in turns of the carrier over the integral of the
        # frequency noise, and it vanishes with the plant.
        (only,) = plant.planted_times(planted, plant.HOLD, 0.0, [rising[0]], carrier, i_peak)
        self.assertLess(abs(only), 1e-12)

    def test_the_groups_read_the_plant_and_what_is_above_it(self):
        plant = self.plant
        row = {"status": "pass", "settled": "True", "phase_10k_dbc_hz": "-118.00", "planted_10k_dbc_hz": "-120.00",
               "phase_30k_dbc_hz": "-129.00", "planted_30k_dbc_hz": "-129.54", "phase_100k_dbc_hz": "-140.40",
               "planted_100k_dbc_hz": "-140.00", "phase_1000k_dbc_hz": "-160.00", "planted_1000k_dbc_hz": "-160.00"}
        loud = dict(row, **{"phase_10k_dbc_hz": "-116.00"})
        low = dict(row, **{"phase_10k_dbc_hz": "-120.00"})
        found = plant.group({plant.plant_unit(-120.0, 1): loud, plant.plant_unit(-120.0, 2): low,
                             plant.plant_unit(-120.0, 3): dict(row, status="fail"), plant.plant_unit(-120.0, 4): dict(row, status="missing")},
                            tuple(plant.plant_unit(-120.0, r) for r in plant.REALIZATIONS))
        self.assertEqual((found["records"], found["settled"]), (2, 2))
        at = found["offsets"][1e4]
        self.assertAlmostEqual(at["read_dbc_hz"], 10 * math.log10((10 ** (-11.6) + 10 ** (-12.0)) / 2.0))
        self.assertAlmostEqual(at["planted_dbc_hz"], -120.0)
        self.assertAlmostEqual(at["excess_db"], 2.0)
        self.assertAlmostEqual(at["excess_error_db"], 2.0)
        self.assertFalse(at["calibrated"])
        self.assertTrue(found["offsets"][1e6]["calibrated"])
        self.assertEqual((found["offsets"][1e6]["excess_db"], found["offsets"][1e6]["excess_error_db"]), (0.0, 0.0))
        self.assertIsNone(plant.group({}, ("plant_det",)))
        bare = {k: v for k, v in row.items() if not k.startswith("planted_")}
        self.assertNotIn("planted_dbc_hz", plant.group({"plant_det": bare}, ("plant_det",))["offsets"][1e4])
        self.assertAlmostEqual(plant.additive(-140.0, -140.0), -136.99, places=2)
        self.assertAlmostEqual(plant.additive(-120.0, -141.7), -119.97, places=2)
        unplanted = plant.unplanted_level()
        if unplanted is not None:
            self.assertAlmostEqual(unplanted, -141.7, delta=0.05)


    def test_the_record_holds_the_two_local_units_of_section_32(self):
        plant = self.plant
        with (plant.base.HERE / plant.RECORD.name).open() as handle:
            reader = csv.DictReader(handle)
            rows = {row["unit"]: row for row in reader}
            self.assertEqual(reader.fieldnames, list(plant.FIELDS))
        self.assertEqual(set(rows), {"plant_m140_r01", "plant_m120_r08", "plant_m120_r01", "plant_m140_r08"})
        fixture = dut.FIXTURES["N"]
        for unit, row in rows.items():
            # The closed form at the record's own motional current.
            i_peak = math.sqrt(2.0) * float(row["irms_ma"]) * 1e-3
            self.assertEqual((row["status"], row["settled"], row["near_segments"]), ("pass", "True", "1"))
            self.assertEqual(row["deck_sha256"], hashlib.sha256(plant.deck(unit).encode()).hexdigest()[:16])
            self.assertEqual(row["nominal_10k_dbc_hz"], {"plant_m140_r01": "-140.00", "plant_m120_r08": "-119.99",
                                                         "plant_m120_r01": "-120.00", "plant_m140_r08": "-140.00"}[unit])
            for offset in plant.edges.OFFSETS_HZ:
                closed = 10 * math.log10(noise.planted_phase_psd(plant.plant_of(unit).psd, offset, fixture, i_peak) / 2.0)
                self.assertAlmostEqual(float(row[f"nominal_{offset / 1e3:.0f}k_dbc_hz"]), closed, places=2)
            self.assertLess(float(row["filtered_rms_ps"]), 0.20)
        low, loud = rows["plant_m140_r01"], rows["plant_m120_r08"]
        # At -140 the fundamental reads its prediction and the two edges agree.
        self.assertAlmostEqual(float(low["phase_10k_dbc_hz"]) - float(low["planted_10k_dbc_hz"]), -0.22, places=2)
        self.assertAlmostEqual(float(low["phase_10k_dbc_hz"]) - float(low["rising_10k_dbc_hz"]), -0.18, places=2)
        self.assertAlmostEqual(float(low["duty_10k_dbc_hz"]) - float(low["rising_10k_dbc_hz"]), -21.60, places=2)
        # At -120 the rising edge reads and the fundamental is 2.7 dB under the plant.
        self.assertAlmostEqual(float(loud["rising_10k_dbc_hz"]) - float(loud["planted_10k_dbc_hz"]), -0.65, places=2)
        self.assertAlmostEqual(float(loud["phase_10k_dbc_hz"]) - float(loud["rising_10k_dbc_hz"]), -3.09, places=2)
        self.assertAlmostEqual(float(loud["phase_10k_dbc_hz"]) - float(loud["nominal_10k_dbc_hz"]), -2.69, places=2)
        self.assertAlmostEqual(float(loud["duty_10k_dbc_hz"]) - float(loud["rising_10k_dbc_hz"]), -9.58, places=2)
        levels = tuple(plant.plant_unit(-140.0, r) for r in plant.REALIZATIONS), tuple(plant.plant_unit(-120.0, r) for r in plant.REALIZATIONS)
        self.assertTrue(plant.group(rows, levels[0])["offsets"][1e4]["calibrated"])
        self.assertFalse(plant.group(rows, levels[1])["offsets"][1e4]["calibrated"])
        # The tables of the section are this record.
        text = (plant.base.HERE / "README.md").read_text().split("\n## 32. ", 1)[1].split("\n## ", 1)[0].replace("\u2212", "-")
        for row in (low, loud):
            for key in ("phase", "rising", "duty", "planted", "nominal"):
                self.assertIn(" / ".join(row[f"{key}_{o}k_dbc_hz"] for o in ("10", "30", "100", "1000")), text)
            for key in ("deck_sha256", "jit_sha256", "ss_sha256"):
                self.assertIn(row[key], text)
        for job in ("klt-sim-e520b525fd14", "klt-sim-7d100655c00e", "klt-sim-42c3260ed100"):
            self.assertIn(job, text)


class PlantEdges(unittest.TestCase):
    """The two edges of every collected record read apart over bands: the
    noise record's section 33."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("plant_noise", directory / "plant_noise.py")
            cls.plant = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.plant)

    def test_the_band_periodogram_is_the_estimator_s_single_bin(self):
        plant = self.plant
        period = dut.FIXTURES["N"].t_cycle
        source = random.Random(33)
        part = [k * period + source.gauss(0.0, 2e-12) + 3e-13 * (k % 97) / 97 for k in range(plant.edges.OFFSET_PERIODS)]
        spacing, powers, fourier = plant.band_powers(part)
        self.assertEqual(len(powers), plant.PAD // 2 + 1)
        detrended, window = noise._detrend(part), noise._hann(len(part))
        weight = sum(w * w for w in window)
        for k in (1, 4, 5, 13, 41, 118, 683, 4096, 8191):
            direct = sum(v * w * complex(math.cos(2 * math.pi * k * n / plant.PAD), -math.sin(2 * math.pi * k * n / plant.PAD))
                         for n, (v, w) in enumerate(zip(detrended, window)))
            expected = 2.0 * period * abs(direct) ** 2 / weight
            self.assertAlmostEqual(powers[k] / expected, 1.0, delta=1e-7)
            self.assertEqual(abs(fourier[k]) ** 2, powers[k])
        # At the sequence's strongest bin the estimator's own single bin agrees to its recurrence's rounding, a 1e-5 of the power.
        top = max(range(plant.PAD // 2 + 1), key=powers.__getitem__)
        self.assertAlmostEqual(powers[top] / noise._segment_psd(detrended, window, 1.0 / period, top * spacing), 1.0, delta=1e-4)
        self.assertAlmostEqual(spacing, 1.0 / (period * plant.PAD), places=3)
        # Half the distance of two edges is not an edge's own times: it needs
        # the clock's period, and its own span gives none.
        duty = [period / 2 + v for v in noise._detrend(part)]
        self.assertAlmostEqual(plant.band_powers(duty, period)[0], spacing, places=2)
        self.assertNotAlmostEqual(plant.band_powers(duty)[0], spacing, places=0)

    def test_the_transform_is_the_direct_sum(self):
        plant = self.plant
        values = [complex(math.sin(0.3 * i) + 0.2 * i, i - 8) for i in range(16)]

        def phase(turns: float) -> complex:
            return complex(math.cos(2 * math.pi * turns), -math.sin(2 * math.pi * turns))

        direct = [sum(values[n] * phase(k * n / 16) for n in range(16)) for k in range(16)]
        with patch.object(plant, "TWIDDLES", tuple(phase(k / 16) for k in range(8))):
            for found, expected in zip(plant.fft(list(values)), direct):
                self.assertAlmostEqual(found.real, expected.real, places=9)
                self.assertAlmostEqual(found.imag, expected.imag, places=9)
        self.assertEqual(len(plant.TWIDDLES), plant.PAD // 2)

    def test_a_band_holds_its_width_over_the_hann_bandwidth_in_independent_bins(self):
        plant = self.plant
        period = dut.FIXTURES["N"].t_cycle
        spacing = 1.0 / (period * plant.PAD)
        self.assertAlmostEqual(spacing, 1464.844, places=3)
        first, last = plant.bins_of(plant.BANDS[0], spacing), plant.bins_of(plant.BANDS[-1], spacing)
        self.assertEqual(((first.start, first.stop), (last.start, last.stop)), ((5, 14), (410, 1229)))
        self.assertAlmostEqual(plant.independent(first, 10_000, 1), 9 * 10_000 / (1.5 * plant.PAD), places=12)
        white = [1e-24] * (plant.PAD // 2 + 1)
        level, error = plant.band_level(white, period, first, 10_000, 1)
        self.assertAlmostEqual(level, 10 * math.log10((2 * math.pi / period) ** 2 / 2 * 1e-24), places=9)
        # One segment of 10,000 cycles: 2.27 dB at 7 to 20 kHz, 0.24 dB from 600 kHz to 1.8 MHz.
        self.assertAlmostEqual(error, 2.27, places=2)
        self.assertAlmostEqual(plant.band_level(white, period, last, 10_000, 1)[1], 0.24, places=2)
        self.assertAlmostEqual(plant.band_level(white, period, first, 10_000, 4)[1], error / 2.0, places=12)

    def test_the_line_is_the_strongest_bin_and_its_excess_over_its_neighbourhood(self):
        plant = self.plant
        period = dut.FIXTURES["N"].t_cycle
        powers = [1e-30] * (plant.PAD // 2 + 1)
        powers[118], powers[46] = 1e-24, 2e-24
        hz, level, excess = plant.line(powers, period, 1464.8)
        self.assertEqual((hz, excess), (46 * 1464.8, 10 * math.log10(2e-24 / 1e-30)))
        self.assertEqual(level, 10 * math.log10((2 * math.pi / period) ** 2 / 2 * 2e-24))
        # Below the lowest offset looked at, a bin is not a line.
        powers[46] = 1e-30
        self.assertEqual(plant.line(powers, period, 1464.8)[0], 118 * 1464.8)
        self.assertEqual((plant.LINE[0], plant.LINE[1]), (20e3, 2e6))

    def test_the_unit_s_id_gives_its_plant_and_its_step(self):
        plant = self.plant
        self.assertEqual(plant.planted_unit("plant_m120_r08"), (-120.0, 8))
        self.assertIsNone(plant.planted_unit("plant_det"))
        self.assertEqual((plant.steps_of("plant_m120_r08"), plant.steps_of("dsplit_t800_r01"),
                          plant.steps_of("phase_dense_t400_r01")), (plant.STEPS, 800, 400))

    def test_the_edges_table_is_bound_to_the_records_and_the_section(self):
        plant = self.plant
        with plant.EDGES.open() as handle:
            reader = csv.DictReader(handle)
            rows = {row["unit"]: row for row in reader}
            self.assertEqual(reader.fieldnames, list(plant.EDGE_FIELDS))
        tables = {**plant.base.recorded(plant.RECORD), **plant.base.recorded(plant.dense.RECORD)}
        self.assertEqual(set(rows), set(tables))
        self.assertEqual(len(rows), 28)
        text = (plant.base.HERE / "README.md").read_text().split("\n## 33. ", 1)[1].split("\n## ", 1)[0].replace("\u2212", "-")
        for name, row in rows.items():
            planted = row["kind"] == "planted"
            self.assertEqual(row["kind"], "planted" if name.startswith("plant_m") else "every source")
            self.assertEqual((row["jit_sha256"], row["segments"]), (tables[name]["jit_sha256"], "4" if name.startswith("phase_") else "1"))
            # The line of every record is the beat of its carrier with the deck's maximum step, to the bin.
            beat, hz = float(row["beat_hz"]), float(row["line_rising_hz"])
            self.assertLess(abs(beat - hz), 1465.0)
            self.assertEqual(row["line_rising_hz"], "172848" if row["steps"] == "400" else ("68847" if name in ("dsplit_t800_r05", "dsplit_t800_r08") else "67383"))
            self.assertEqual(row["line_falling_hz"], "172848" if row["steps"] == "400" else "67383")
            for key in ("jit_sha256", "carrier_hz", "beat_hz", "line_rising_dbc_hz", "line_falling_dbc_hz"):
                if planted:
                    self.assertIn(row[key], text)
            for band, _, _ in plant.BANDS[:2]:
                if planted:
                    self.assertIn(" / ".join(f"{float(row[f'band_{key}_{band}_dbc_hz']) - float(row[f'band_planted_{band}_dbc_hz']):+.2f}"
                                             for key in plant.SEQUENCES), text)
        # The line is the same in every record of a step, whatever the sources, the level or the realization: at T/400 to 0.7 dB,
        # where it stands 33 dB over its neighbourhood; at T/800, 16 dB over it, to 4 dB.
        for steps, spread, excess in (("400", 0.7, 32.0), ("800", 4.0, 12.0)):
            found = [row for row in rows.values() if row["steps"] == steps]
            self.assertEqual(len(found), 20 if steps == "400" else 8)
            for edge in ("rising", "falling"):
                levels = [float(row[f"line_{edge}_dbc_hz"]) for row in found]
                self.assertLess(max(levels) - min(levels), spread)
                self.assertGreater(min(float(row[f"line_{edge}_excess_db"]) for row in found), excess)
        # The two-edge table of the section is this record: its pooled rows.
        for job in ("split-400", "split-800", "dense-a"):
            found = [rows[unit] for unit in plant.dense.JOBS[job]]
            self.assertEqual(len(found), 8)
            for band, _, _ in plant.BANDS:
                for key in plant.SEQUENCES:
                    mean, _ = plant.power_mean([float(row[f"band_{key}_{band}_dbc_hz"]) for row in found])
                    self.assertIn(f"{key} {mean:8.2f}", text)


@unittest.skipUnless(shutil.which(spice.NGSPICE) and _pdk_root(), "ngspice or gf180mcuD is not installed")
class PlantBench(unittest.TestCase):
    """The closed form of the plant against the AC analysis of the candidate
    at its operating point, and the committed bench record."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("plant_noise", directory / "plant_noise.py")
            cls.plant = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.plant)
        cls.env = patch.dict(os.environ, PDK_ROOT=_pdk_root())
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()

    def test_the_bench_is_the_candidate_with_the_plant_as_its_input(self):
        plant = self.plant
        lines = plant.bench(plant.sustaining.CARRIERS[400]).splitlines()
        self.assertEqual(lines[2:7], dut.model_lines(dut.NOMINAL))
        self.assertEqual(lines[lines.index("Vsen xin x1 DC 0") + 2], "Vplant n2 npl DC 0 AC 1")
        self.assertEqual(lines[lines.index("Vsen xin x1 DC 0") + 3], "Rm npl xout 20.0")
        self.assertEqual(lines[lines.index("Vsen xin x1 DC 0") + 1], "Hm mson 0 Vsen 1")
        self.assertEqual(lines[lines.index("Vsen xin x1 DC 0") - 1], "Cm n1 n2 3.4e-15")
        self.assertNotIn("AC 1", "\n".join(line for line in lines if line.startswith("VDD")))
        control = lines[lines.index(".control") + 1:]
        self.assertEqual(control[:5], ["set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale", "op"])
        self.assertEqual(control[5], f"ac lin 3 {23999569 - 1e4!r} {23999569 + 1e4!r}")
        self.assertEqual(control[6], "wrdata m10k.txt v(mson)")
        self.assertEqual(control[-4:], [f"ac lin 3 {23999569 - 1e6!r} {23999569 + 1e6!r}", "wrdata m1000k.txt v(mson)", ".endc", ".end"])

    def test_the_ac_analysis_of_the_candidate_is_the_closed_form(self):
        plant = self.plant
        with tempfile.TemporaryDirectory() as work:
            out = Path(work)
            plant.ac(out / "ac", out / "record.csv")
            with (out / "record.csv").open() as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 2 * len(plant.edges.OFFSETS_HZ))
            for row in rows:
                self.assertLess(abs(float(row["difference_db"])), 0.05)
                self.assertEqual(row["deck_sha256"], hashlib.sha256(plant.bench(int(row["carrier_hz"])).encode()).hexdigest()[:16])

    def test_the_committed_bench_agrees_with_the_closed_form(self):
        plant = self.plant
        with (plant.base.HERE / plant.AC.name).open() as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
            self.assertEqual(reader.fieldnames, list(plant.AC_FIELDS))
        self.assertEqual({(int(r["carrier_hz"]), float(r["offset_hz"])) for r in rows},
                         {(carrier, offset) for carrier in plant.sustaining.CARRIERS.values() for offset in plant.edges.OFFSETS_HZ})
        for row in rows:
            self.assertLess(abs(float(row["difference_db"])), 0.05)
            self.assertEqual(row["deck_sha256"], hashlib.sha256(plant.bench(int(row["carrier_hz"])).encode()).hexdigest()[:16])
            upper, lower = float(row["gain_upper"]), float(row["gain_lower"])
            self.assertAlmostEqual(10 * math.log10(plant.series_psd(-120.0) * (upper + lower) / (2 * 2 * plant.sustaining.IRMS_A ** 2)),
                                   float(row["l_ac_dbc_hz"]), delta=1e-3)
            self.assertGreater(upper, 0.0)
            # The slope of the resonator's reactance, 4 pi f L_m, to the per cent.
            offset, fixture = float(row["offset_hz"]), dut.FIXTURES["N"]
            self.assertAlmostEqual((upper + lower) / 2.0 * (4 * math.pi * offset * fixture.l_m) ** 2, 1.0, delta=0.01)


class SourceScale(unittest.TestCase):
    """Every noise source of a deck at a fraction of its measured one-sided
    PSD (``psd_scale``): the amplitude control of the noise record's section
    34. The sequences, streams, shifts and holds stay; the amplitude of every
    white source and of every 1/f network follows the square root of the
    scale."""

    NT = 2.5e-9
    RESISTANCES = {"xrbias": 87768.778854, "xrf": 1030678.919}

    def summary(self) -> list[dict]:
        """A switching summary with a distinct level per instance; every
        third instance has no 1/f noise to speak of."""
        devices = noise.dut_devices("\n".join([*dut.load_dut(), noise.X1_CARD]))
        return [{"name": dev["name"], "thermal_psd": 1e-23 * (k + 1),
                 "flicker_at_offset": 1e-21 if k % 3 else 1e-30 * (k + 1),
                 "flicker_fit": {"a": 1e-16 * (k + 1) if k % 3 else 1e-40, "alpha": 0.95, "log_residual": 0.0}}
                for k, dev in enumerate(devices)]

    def injection(self, **options) -> noise.Injection:
        return noise.dut_injection(self.summary(), dut.load_dut(), self.RESISTANCES, 25.0, self.NT, summer="native",
                                   poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET, **options)

    @staticmethod
    def amplitude(line: str) -> tuple[str, float, str]:
        """``(cards, amplitude, the rest)`` of a held source: what stands
        before the amplitude, the amplitude, and the sequence it scales."""
        cards, _, value = line.partition(" = ")
        amplitude, _, rest = value.partition("*")
        return cards, float(amplitude), rest

    def test_the_crystal_source_scales_in_amplitude(self):
        fixture = dut.FIXTURES["N"]
        na = noise.trnoise_na(noise.thermal_psd(fixture.r_m, 25.0), self.NT)
        args = fixture, 25.0, self.NT, "held", 4, noise.settled_seed(), 7
        full, tenth = (noise.crystal_noise_lines(*args, t_end=1e-3, psd_scale=scale) for scale in (1.0, 0.1))
        self.assertEqual(noise.crystal_noise_lines(*args, t_end=1e-3), full)
        self.assertEqual(tenth[:2] + tenth[3:], full[:2] + full[3:])
        (a, value, rest), (b, scaled, same) = map(self.amplitude, (full[2], tenth[2]))
        self.assertEqual((a, rest), ("Bnrm n2 nrm V", noise.held_noise_expression(self.NT, 4, 7, 1e-3)))
        self.assertEqual((b, same), (a, rest))
        self.assertAlmostEqual(value, na, places=20)
        self.assertAlmostEqual(scaled / value, math.sqrt(0.1), places=12)
        trnoise = noise.crystal_noise_lines(fixture, 25.0, self.NT, psd_scale=0.1)[2]
        self.assertEqual(trnoise, f"Vnrm n2 nrm DC 0 TRNOISE({noise.trnoise_na(0.1 * noise.thermal_psd(fixture.r_m, 25.0), self.NT)!r} "
                                  f"{self.NT!r} 0 0)")
        for bad in (0.0, -1.0, math.nan, math.inf):
            with self.assertRaisesRegex(ValueError, "scale"):
                noise.crystal_noise_lines(fixture, 25.0, self.NT, psd_scale=bad)

    def test_every_injected_source_scales_in_psd(self):
        full, tenth = self.injection(), self.injection(psd_scale=0.1)
        self.assertEqual((full.psd_scale, tenth.psd_scale), (1.0, 0.1))
        self.assertEqual([s["device"] for s in tenth.sources], [s["device"] for s in full.sources])
        # Every source keeps its kind, stream and shift, and the instances
        # that keep a 1/f network are the same: the share a 1/f source has of
        # its instance's thermal noise does not depend on the scale.
        for a, b in zip(full.sources, tenth.sources):
            self.assertEqual({k: v for k, v in a.items() if k not in ("psd", "a")},
                             {k: v for k, v in b.items() if k not in ("psd", "a")})
            self.assertAlmostEqual(b["psd"], 0.1 * a["psd"], delta=1e-6 * a["psd"])
            if a["kind"] == "flicker":
                self.assertAlmostEqual(b["a"], 0.1 * a["a"], delta=1e-6 * a["a"])
        self.assertEqual(len(tenth.sources), 25 + sum(k % 3 > 0 for k in range(25)) + 2)
        whites = lambda inj: [self.amplitude(line) for line in inj.lines if line.startswith("Bw")]  # noqa: E731
        resistors = lambda inj: [self.amplitude(line) for line in inj.dut_lines if line.startswith("Bn")]  # noqa: E731
        self.assertEqual((len(whites(tenth)), len(resistors(tenth))), (25, 2))
        for a, b in zip(whites(full) + resistors(full), whites(tenth) + resistors(tenth)):
            self.assertEqual((a[0], a[2]), (b[0], b[2]))
            self.assertAlmostEqual(b[1] / a[1], math.sqrt(0.1), places=12)
        gains = lambda inj: [float(line.split()[-1]) for line in inj.lines if line.startswith("G")]  # noqa: E731
        self.assertEqual(len(gains(tenth)), 23 * sum(k % 3 > 0 for k in range(25)))
        for a, b in zip(gains(full), gains(tenth)):
            self.assertAlmostEqual(b / a, math.sqrt(0.1), places=12)
        # The input sequences, the sections and every other card are the same.
        same = ("Bw", "G")
        self.assertEqual([line for line in full.lines if not line.startswith(same)],
                         [line for line in tenth.lines if not line.startswith(same)])
        self.assertEqual([line for line in full.dut_lines if not line.startswith("Bn")],
                         [line for line in tenth.dut_lines if not line.startswith("Bn")])
        for bad in (0.0, -1.0, math.nan, math.inf):
            with self.assertRaisesRegex(ValueError, "scale"):
                self.injection(psd_scale=bad)
            resistor = noise.dut_resistors(dut.load_dut())[0]
            with self.assertRaisesRegex(ValueError, "scale"):
                noise.resistor_noise_lines(resistor, 87768.778854, 25.0, self.NT, 1, 7, psd_scale=bad)

    def test_a_scaled_deck_declares_its_scale_and_stays_ineligible(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        nt = 2.5e-9
        # The quiet 1/f sections need a hold that is a whole number of steps.
        args = dut.NOMINAL, fixture, lines, 6e-3, 6.12e-3, []
        common = dict(nt=nt, source="held", tmax_per_cycle=100, seed_a=noise.settled_seed())
        deck = noise.dut_settling_deck(*args, **common, injection=self.injection(psd_scale=0.1, shift=3),
                                       psd_scale=0.1, shift=3)
        header = deck.split("* dut=")[1].split("\n")[0]
        self.assertTrue(header.endswith(f" seed={noise.settled_seed()!r} uic source_shift=3 source_psd_scale=0.1 "
                                         "injection_source=held "
                                         f"injection_nt={nt!r} flicker_summer=native "
                                         "flicker_poles_per_octave=1 flicker_level=1e-09 sources=crystal,devices,resistors"), header)
        self.assertEqual(noise.source_psd_scale(deck), 0.1)
        self.assertEqual(noise.deck_sources(deck), ("crystal", "devices", "resistors"))
        self.assertIn(f"Bnrm n2 nrm V = {noise.trnoise_na(0.1 * noise.thermal_psd(fixture.r_m, 25.0), nt)!r}*", deck)
        # The control is noise-enabled and is not a row of the candidate.
        self.assertEqual(noise._row_excitation(deck), (True, False))
        plain = noise.dut_settling_deck(*args, **common, injection=self.injection(shift=3), shift=3)
        self.assertNotIn("source_psd_scale", plain)
        self.assertEqual(noise.source_psd_scale(plain), 1.0)
        self.assertEqual(plain.split("\n", 3)[1], "* dut=" + header.replace(" source_psd_scale=0.1", ""))
        crystal = noise.dut_settling_deck(*args, **common, psd_scale=0.1)
        self.assertTrue(crystal.split("* dut=")[1].split("\n")[0].endswith(" source_psd_scale=0.1"))
        self.assertEqual((noise.source_psd_scale(crystal), noise.deck_sources(crystal)), (0.1, ()))
        self.assertEqual(noise._row_excitation(crystal), (True, False))
        self.assertEqual(noise.source_psd_scale("* pierce_osc settling N tt\n* no sources here"), 1.0)

    def test_the_scale_is_refused_where_it_does_not_hold(self):
        fixture, lines = dut.FIXTURES["N"], dut.load_dut()
        nt = 2.5e-9
        args = dut.NOMINAL, fixture, lines, 6e-3, 6.12e-3, []
        scaled, unscaled = self.injection(psd_scale=0.1), self.injection()
        # The injection and the deck scale the sources together, or not at all.
        with self.assertRaisesRegex(ValueError, "rebuild the injection"):
            noise.dut_settling_deck(*args, nt=nt, source="held", injection=scaled)
        with self.assertRaisesRegex(ValueError, "rebuild the injection"):
            noise.dut_settling_deck(*args, nt=nt, source="held", injection=unscaled, psd_scale=0.1)
        # A deck without the crystal's source has nothing for the scale.
        for options in ({}, {"nt": nt, "source": "held", "dangling": True}):
            with self.assertRaisesRegex(ValueError, "crystal"):
                noise.dut_settling_deck(*args, **options, psd_scale=0.1)
        # A planted source would stand at its full level under a scaled header.
        planted = {"nt": nt, "source": "held", "plant": noise.Plant(1e-11, 5, 0)}
        with self.assertRaisesRegex(ValueError, "planted source"):
            noise.dut_settling_deck(*args, **planted, psd_scale=0.1)
        self.assertIn("Bplant", noise.dut_settling_deck(*args, **planted))
        for bad in (0.0, -1.0, math.nan, math.inf):
            with self.assertRaisesRegex(ValueError, "scale"):
                noise.dut_settling_deck(*args, nt=nt, source="held", psd_scale=bad)
        self.assertIn("dangling", noise.dut_settling_deck(*args, nt=nt, source="held", dangling=True))


class AmplitudeControl(unittest.TestCase):
    """The amplitude control of the noise record's section 34, the jitter
    record of the dense streams at ``T/400`` with every source at a tenth of
    its PSD beside the eight records of section 28 at the measured level and
    the candidate without a source, and of section 38, the same control at
    ``T/800`` beside the eight records of section 29."""

    @staticmethod
    def recorded(path):
        with path.open() as handle:
            return {row["unit"]: row for row in csv.DictReader(handle)}

    amplitude = staticmethod(SourceScale.amplitude)

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("amplitude_control", directory / "amplitude_control.py")
            cls.control = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.control)
        cls.plant = cls.control.plant

    def test_the_tenth_decks_are_the_records_of_their_step_with_every_source_scaled(self):
        control, dense = self.control, self.control.dense
        self.assertEqual((control.SCALE, control.STEPS), (0.1, (400, 800)))
        for steps in control.STEPS:
            for r in (1, 8):
                full, tenth = (deck.splitlines() for deck in (dense.deck(dense.split_unit(steps, r)),
                                                              control.deck(control.tenth_unit(r, steps))))
                self.assertEqual(len(full), len(tenth))
                self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / steps!r} ", "\n".join(tenth))
                changed = {"header": 0, "white": 0, "gain": 0}
                for a, b in zip(full, tenth):
                    if a == b:
                        continue
                    if a.startswith("* dut="):
                        # The deck's own token stands before the injection's, and
                        # the injection's metadata says what it said.
                        at = a.index(" injection_source=held")
                        self.assertEqual(b, a[:at] + " source_psd_scale=0.1" + a[at:])
                        changed["header"] += 1
                    elif a.startswith(("Bw", "Bnrm", "Bnrbias", "Bnrf")):
                        (cards, value, rest), (other, scaled, same) = self.amplitude(a), self.amplitude(b)
                        self.assertEqual((cards, rest), (other, same))
                        self.assertAlmostEqual(scaled / value, math.sqrt(0.1), places=12)
                        changed["white"] += 1
                    elif a.startswith("Gf"):
                        self.assertEqual(a.split()[:-1], b.split()[:-1])
                        self.assertAlmostEqual(float(b.split()[-1]) / float(a.split()[-1]), math.sqrt(0.1), places=12)
                        changed["gain"] += 1
                    else:
                        self.fail(f"a card of realization {r} differs in another way: {a}")
                # The header, the 25 device sources, the crystal's, the two
                # resistors' and every section of every 1/f network: the input
                # sequences of those networks are among the cards that stand.
                networks = sum(line.startswith("Gf") for line in full) // 23
                self.assertEqual(changed, {"header": 1, "white": 28, "gain": 23 * networks})
                self.assertEqual(sum(line.startswith("Bf") for line in tenth), networks)
                self.assertTrue(all(line in tenth for line in full if line.startswith("Bf")))
        for steps in control.STEPS:
            self.assertEqual(noise.source_psd_scale(control.deck(control.tenth_unit(1, steps))), 0.1)
            self.assertEqual(noise.deck_sources(control.deck(control.tenth_unit(1, steps))), ("crystal", "devices", "resistors"))
            self.assertEqual(noise.source_psd_scale(dense.deck(dense.split_unit(steps, 1))), 1.0)

    def test_four_pools_of_four_and_three_one_unit_jobs_take_the_profile_their_twins_ran_on(self):
        control, base, dense = self.control, self.control.base, self.control.dense
        self.assertEqual((control.LOCAL, control.NONE, control.LATER), ("tenth-local", "none", "none-later"))
        self.assertEqual((control.POOLS, control.POOLS_TENTHS),
                         ({400: ("tenth-a", "tenth-b"), 800: ("tenth-800-a", "tenth-800-b")},
                          ("tenth-a", "tenth-b", "tenth-800-a", "tenth-800-b")))
        self.assertEqual(list(control.JOBS), ["tenth-a", "tenth-b", "tenth-800-a", "tenth-800-b", "tenth-local", "none", "none-later"])
        self.assertEqual([name for job in control.JOBS.values() for name in job],
                         [*(control.tenth_unit(r) for r in range(1, 9)), *(control.tenth_unit(r, 800) for r in range(1, 9)),
                          control.local_unit(1), control.NONE_UNIT, control.LATER_UNIT])
        self.assertEqual(sorted(control.unit_options()),
                         sorted([*(control.tenth_unit(r, steps) for steps in control.STEPS for r in range(1, 9)),
                                 control.local_unit(1), control.NONE_UNIT, control.LATER_UNIT]))
        # The local unit is the fleet's first realization under its own name.
        self.assertEqual(control.deck(control.local_unit(1)), control.deck(control.tenth_unit(1)))
        self.assertEqual((control.tenth_unit(8), control.tenth_unit(1, 800), control.local_unit(1)),
                         ("dtenth_t400_r08", "dtenth_t800_r01", "ltenth_t400_r01"))
        # The ``T/400`` pools take the ``sim`` profile and the ``T/800`` ones ``simlong``: the
        # ``T/800`` twins of section 29 ran 3595 to 3813 s, over the former's unit bound and
        # under the latter's, and each profile's bound holds a unit with the runner's reserve.
        self.assertEqual(control.CAMPAIGN.long, control.POOLS[800])
        self.assertLessEqual(base.UNIT_S + noise.KLT_RESERVE_S, base.JOB_S)
        self.assertLessEqual(base.JOB_S, noise.KLT_PROFILE_JOB_S["sim"])
        self.assertLessEqual(base.LONG_UNIT_S + noise.KLT_RESERVE_S, base.LONG_JOB_S)
        self.assertLessEqual(base.LONG_JOB_S, noise.KLT_PROFILE_JOB_S["simlong"])
        recorded = self.recorded(dense.RECORD)
        for r in range(1, 9):
            self.assertLess(float(recorded[dense.split_unit(400, r)]["unit_s"]), base.UNIT_S)
            self.assertTrue(base.UNIT_S < float(recorded[dense.split_unit(800, r)]["unit_s"]) < base.LONG_UNIT_S)
        self.assertIs(control.CAMPAIGN.reading, base.reading)
        self.assertEqual(control.CAMPAIGN.build, dense.BUILD.with_name("amplitude"))
        for steps in control.STEPS:
            for r in range(1, 9):
                twin = dict(dense.unit_options()[dense.split_unit(steps, r)])
                self.assertEqual(control.unit_options()[control.tenth_unit(r, steps)], dict(twin, psd_scale=0.1))
                self.assertEqual(twin["t_en"], base.T_SERIES_S)
                self.assertEqual((twin["hold"], twin["steps"], twin["dense"], twin["solver"]),
                                 (base.HOLD_S[steps], steps, True, {"trtol": dense.TRTOL}))
        self.assertEqual(control.unit_options()[control.tenth_unit(4)]["shift"], 4 * noise.REALIZATION_STRIDE)
        self.assertEqual(control.unit_options()[control.tenth_unit(4, 800)]["shift"], 4 * noise.REALIZATION_STRIDE)
        # The candidate without a source is section 26's deterministic deck at
        # the step and tolerance of the twins, over its own window and over the
        # next one after it: nothing in either scales, and neither is a row.
        bare = dict(base.unit_options()["series_t400_det"], solver={"trtol": dense.TRTOL})
        self.assertEqual(control.unit_options()[control.NONE_UNIT], bare)
        self.assertEqual(control.unit_options()[control.LATER_UNIT], dict(bare, t_en=2.0 * base.T_SERIES_S))
        self.assertEqual(control.LATER_TIMES, 2.0)
        for unit in (control.NONE_UNIT, control.LATER_UNIT):
            self.assertEqual((noise.source_psd_scale(control.deck(unit)), noise.deck_sources(control.deck(unit))), (1.0, ()))
            self.assertEqual(noise._row_excitation(control.deck(unit)), (False, False))
        full = dense.deck(dense.split_unit(400, 1)).splitlines()
        bare_lines, later = (control.deck(u).splitlines() for u in (control.NONE_UNIT, control.LATER_UNIT))
        # Every card of the source-free deck is the every-source deck's own but
        # its header and the crystal's resistor, which the noise source rewires.
        self.assertEqual([line for line in bare_lines if line not in full][1:], ["Rm n2 xout 20.0"])
        self.assertTrue(all(line.startswith(("* dut=", "Rm ")) for line in bare_lines if line not in full))
        self.assertNotIn("source=", [line for line in bare_lines if line.startswith("* dut=")][0])
        # The later window is the same deck enabled for twice the time: its
        # transient and its enable move with it, its settling windows run on
        # at the same spacing to the later fall, the vectors of its last
        # window are at twice the index, and its jitter record is the same
        # length of cycles ending at the later fall, the window after the
        # bare deck's own and disjoint from it.
        moved = ("VEN ", "tran ", "meas tran", "let ")
        self.assertEqual([line for line in later if not line.startswith(moved)], [line for line in bare_lines if not line.startswith(moved)])
        ven = [line for line in later if line.startswith("VEN ")]
        self.assertEqual(len(ven), 1)
        self.assertTrue(2.0 * base.T_SERIES_S >= float(ven[0].split()[7]) > base.T_SERIES_S)
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 400!r} {2.0 * base.T_SERIES_S + 2 * dut.T_RAMP!r} 0 ", "\n".join(later))
        fx, step = dut.FIXTURES["N"], control.unit_options()[control.NONE_UNIT]["window"]
        for lines, enabled in ((bare_lines, base.T_SERIES_S), (later, 2.0 * base.T_SERIES_S)):
            windows = noise.settling_windows(enabled, step, fx)
            measures = [line for line in lines if line.startswith("meas tran")]
            self.assertEqual(measures, [f"meas tran {name}_{k} {what} {vector} from={a!r} to={b!r}"
                                        for k, (a, b) in enumerate(windows)
                                        for name, what, vector in (("vmax", "MAX", "vd"), ("vmin", "MIN", "vd"), ("irms", "RMS", "im"))])
        self.assertEqual(len(later), len(bare_lines) + 33)
        bare_lets, later_lets = ([line for line in lines if line.startswith("let ")] for lines in (bare_lines, later))
        self.assertEqual(bare_lets[:2], later_lets[:2])
        self.assertEqual([line.split()[1] for line in bare_lets], [line.split()[1] for line in later_lets])
        self.assertEqual(len(bare_lets), 9)
        for a, b in zip(bare_lets[2:], later_lets[2:]):
            self.assertEqual(a.split(" = ")[0], b.split(" = ")[0])
            self.assertEqual(a.split(" = ")[1].split("[")[0], b.split(" = ")[1].split("[")[0])
            first, last = (int(x) for x in re.findall(r"\d+", a))
            # Every vector keeps its width and ends at the later fall.
            self.assertEqual([int(x) for x in re.findall(r"\d+", b)], [first + last, 2 * last])
        # The jitter record of the later deck begins after the bare deck's
        # record ends: the window after it.
        first, last = (int(x) for x in re.findall(r"\d+", bare_lets[7]))
        self.assertLess(last, first + last)

    def test_the_change_splits_the_reading_between_the_sources_and_the_solver(self):
        control = self.control
        split = control.split
        # The sources' part falls by the scale in power and the solver's does not.
        self.assertAlmostEqual(split(1.0, 0.1)[0] + split(1.0, 0.1)[1], 1.0, places=15)
        sources, solver = split(1.0, 0.1)
        self.assertAlmostEqual(solver, 0.0, places=15)
        self.assertAlmostEqual(sources, 1.0, places=15)
        sources, solver = split(1.0, 1.0)
        self.assertAlmostEqual(solver, 1.0, places=15)
        self.assertAlmostEqual(sources, 0.0, places=15)
        shares = control.shares(-142.0, -152.0)
        self.assertAlmostEqual(shares["sources"], 1.0, places=12)
        self.assertAlmostEqual(shares["solver"], 0.0, places=12)
        shares = control.shares(-142.0, -142.0)
        self.assertAlmostEqual(shares["solver"], 1.0, places=12)
        # A reading that falls to 0.55 of its power is half the sources' and half the solver's.
        shares = control.shares(-142.0, -144.60)
        self.assertAlmostEqual(shares["solver"], 0.5, places=2)
        self.assertAlmostEqual(shares["sources"], 0.5, places=2)
        with self.assertRaises(ValueError):
            control.split(1.0, 0.1, 1.0)
        # What the control says the deck reads by itself is the part that does
        # not fall: the measured level where the tenth stands, under zero
        # (and not a decibel) where the tenth reads a tenth of the measured
        # level or under it, and near half the power at −144.60.
        self.assertEqual(control.bare(-142.0, -142.0), -142.0)
        self.assertEqual(control.bare(-142.0, -152.0), -math.inf)
        self.assertEqual(control.bare(-142.0, -163.0), -math.inf)
        self.assertAlmostEqual(control.bare(-142.0, -144.60), 10.0 * math.log10((10.0 ** -14.46 - 0.1 * 10.0 ** -14.2) / 0.9), places=12)
        self.assertLess(abs(control.bare(-142.0, -144.60) + 145.0), 0.1)
        # The level the control reads if the deck's own reading stays: a tenth
        # of the sources' part and all of the deck's, so the full 10 dB of the
        # scale where the deck reads nothing and the measured level where it
        # reads all. Section 37's prediction for the ``T/800`` deck from its
        # three first windows, and from its first window alone.
        self.assertAlmostEqual(control.kept(-142.0, -142.0), -142.0, places=12)
        self.assertAlmostEqual(control.kept(-142.0, -math.inf), -152.0, places=12)
        self.assertAlmostEqual(control.kept(-146.53, -156.21), -153.59, places=2)
        self.assertAlmostEqual(control.kept(-146.53, -163.55), -155.82, places=2)
        # The two are each other's inverse where both are decibels.
        for deck in (-170.0, -160.0, -150.0, -146.0):
            self.assertAlmostEqual(control.bare(-146.53, control.kept(-146.53, deck)), deck, places=9)

    @staticmethod
    def power_mean(levels) -> float:
        return 10.0 * math.log10(sum(10.0 ** (level / 10.0) for level in levels) / len(levels))

    def test_the_control_compares_the_two_groups_record_by_record(self):
        control, dense = self.control, self.control.dense
        recorded = (-136.4, -143.8, -142.7, -146.8, -142.0, -152.4, -141.8, -142.6)
        full = {dense.split_unit(400, r): {"carrier_hz": "23999569.0", "phase_10k_dbc_hz": f"{level}"}
                for r, level in zip(range(1, 9), recorded)}
        # The first record is the one that falls; the other seven stand.
        tenth = {control.tenth_unit(r): {"carrier_hz": "23999569.0", "phase_10k_dbc_hz": f"{level}"}
                 for r, level in zip(range(1, 9), (-142.0, *recorded[1:]))}
        found = control.amplitude(full, tenth)
        self.assertEqual((found["full"]["records"], found["tenth"]["records"]), (8, 8))
        self.assertAlmostEqual(found["full"]["dbc_hz"]["phase_10k_dbc_hz"], self.power_mean(recorded), places=12)
        self.assertAlmostEqual(found["change_db"]["phase_10k_dbc_hz"], self.power_mean((-142.0, *recorded[1:]))
                               - self.power_mean(recorded), places=12)
        full_power, tenth_power = (10.0 ** (found[k]["dbc_hz"]["phase_10k_dbc_hz"] / 10.0) for k in ("full", "tenth"))
        self.assertAlmostEqual(found["shares"]["phase_10k_dbc_hz"]["solver"], (tenth_power - 0.1 * full_power) / (0.9 * full_power),
                               places=12)
        self.assertAlmostEqual(found["change_error_db"]["phase_10k_dbc_hz"],
                               math.hypot(found["full"]["standard_error_db"]["phase_10k_dbc_hz"],
                                          found["tenth"]["standard_error_db"]["phase_10k_dbc_hz"]), places=12)
        self.assertGreater(found["change_error_db"]["phase_10k_dbc_hz"], 1.0)
        # One record alone has no scatter: its standard error is zero.
        one = control.amplitude({dense.split_unit(400, 1): full[dense.split_unit(400, 1)]},
                                {control.tenth_unit(1): tenth[control.tenth_unit(1)]})
        self.assertEqual((one["full"]["records"], one["tenth"]["records"]), (1, 1))
        self.assertEqual(one["change_error_db"]["phase_10k_dbc_hz"], 0.0)
        self.assertAlmostEqual(one["change_db"]["phase_10k_dbc_hz"], -142.0 + 136.4, places=12)
        self.assertIsNone(control.amplitude(full, {}))
        self.assertIsNone(control.amplitude({}, tenth))

    def test_the_jitter_control_compares_pooled_rms_and_names_the_sources_expectation(self):
        control, dense = self.control, self.control.dense
        rms = (1.80, 1.80, 1.82, 1.82, 1.83, 1.84, 1.85, 1.86)
        rows = {dense.split_unit(400, r): {"settled": "True", "filtered_rms_ps": f"{value}"}
                for r, value in zip(range(1, 9), rms)}
        # Every source's jitter scales with the square root of its PSD: a
        # reading at 0.6 of the full record's stands above that expectation.
        tenth = {control.tenth_unit(r): {"settled": "True", "filtered_rms_ps": f"{0.6 * value:.12f}"}
                 for r, value in zip(range(1, 9), rms)}
        found = control.jitter(rows, tenth)
        pooled = math.sqrt(sum(value * value for value in rms) / 8.0)
        self.assertAlmostEqual(found["full"]["rms_ps"], pooled, places=12)
        self.assertAlmostEqual(found["tenth"]["rms_ps"], 0.6 * pooled, places=10)
        # What the sources alone read at a tenth of their PSD.
        self.assertAlmostEqual(found["expected_rms_ps"], pooled / math.sqrt(10.0), places=12)
        self.assertAlmostEqual(found["change_fraction"], -0.4, places=10)
        # The solver's part of the variance does not scale with the sources.
        solver = (0.6 ** 2 - control.SCALE) / (1.0 - control.SCALE)
        self.assertAlmostEqual(found["shares"]["solver"], solver, places=10)
        self.assertAlmostEqual(found["shares"]["sources"], 1.0 - solver, places=10)
        self.assertTrue(found["settled"])
        at_sources = {control.tenth_unit(r): {"settled": "True", "filtered_rms_ps": f"{value / math.sqrt(10.0):.15f}"}
                      for r, value in zip(range(1, 9), rms)}
        self.assertAlmostEqual(control.jitter(rows, at_sources)["shares"]["sources"], 1.0, places=9)
        unscaled = {control.tenth_unit(r): row for r, row in zip(range(1, 9), rows.values())}
        self.assertAlmostEqual(control.jitter(rows, unscaled)["shares"]["solver"], 1.0, places=9)
        rows[dense.split_unit(400, 3)]["settled"] = "False"
        self.assertFalse(control.jitter(rows, tenth)["settled"])
        self.assertIsNone(control.jitter(rows, {}))
        # The local unit alone is its own pool, with no scatter to report.
        one = control.jitter(rows, {control.local_unit(1): {"settled": "True", "filtered_rms_ps": "0.57"}}, unit=control.local_unit)
        self.assertEqual((one["tenth"]["records"], one["tenth"]["standard_error_ps"], one["tenth"]["range_ps"]), (1, 0.0, [0.57, 0.57]))
        self.assertAlmostEqual(one["change_fraction"], 0.57 / pooled - 1.0, places=12)
        self.assertIsNone(control.jitter(rows, tenth, unit=control.local_unit))

    @staticmethod
    def rows(level: float, unit, count: int = 8) -> dict[str, dict]:
        """``count`` two-edge rows at ``level`` dBc/Hz in every band of every
        sequence, keyed by ``unit`` of their number."""
        plant = AmplitudeControl.plant
        return {unit(r): {"kind": "row", **{f"band_{key}_{band}_dbc_hz": f"{level}" for band, _, _ in plant.BANDS
                                            for key in plant.SEQUENCES}} for r in range(1, count + 1)}

    def test_the_band_control_pools_every_sequence_of_the_two_edges(self):
        control, dense, plant = self.control, self.control.dense, self.control.plant
        full = self.rows(-130.0, lambda r: dense.split_unit(400, r))
        tenth = self.rows(-140.0, control.tenth_unit)
        found = control.bands(full, tenth)
        self.assertEqual(list(found), [band for band, _, _ in plant.BANDS])
        for cells in found.values():
            self.assertEqual(list(cells), list(plant.SEQUENCES))
            for cell in cells.values():
                self.assertEqual((cell["full"], cell["tenth"], cell["change_db"], cell["change_error_db"]),
                                 ((-130.0, 0.0), (-140.0, 0.0), -10.0, 0.0))
                # What falls by the scale in power is all the sources'.
                self.assertAlmostEqual(cell["shares"]["sources"], 1.0, places=12)
                self.assertAlmostEqual(cell["shares"]["solver"], 0.0, places=12)
                self.assertEqual(cell["bare"], -math.inf)
                self.assertNotIn("none", cell)
                # Record by record the twins differ by the scale in power;
                # levels that do not vary have no correlation to speak of.
                pair = cell["twins"]
                self.assertEqual((pair["records"], pair["change_db"], pair["change_error_db"]), (8, -10.0, 0.0))
                self.assertTrue(math.isnan(pair["correlation"]))
        # The rows of the second group are found by their own names: the
        # local unit's alone stands for its group.
        local = control.bands(full, self.rows(-140.0, control.local_unit, 1), unit=control.local_unit)
        self.assertEqual((local["7k"]["duty"]["tenth"], local["7k"]["duty"]["change_error_db"]), ((-140.0, 0.0), 0.0))
        self.assertEqual(control.bands(full, {}), {})
        # A sequence one side does not report is left out of its band; a record
        # that lacks it is pooled without.
        del tenth[control.tenth_unit(3)]["band_rising_600k_dbc_hz"]
        self.assertEqual(list(control.bands(full, tenth)["600k"]), list(plant.SEQUENCES))
        for row in tenth.values():
            row.pop("band_rising_600k_dbc_hz", None)
        self.assertEqual(list(control.bands(full, tenth)["600k"]), ["falling", "fundamental", "duty"])
        # The scatter of each group is the standard error of its mean, and the
        # change carries both in quadrature. A tenth that reads the level of
        # the full records is none of the sources', as in the record's lowest band.
        for r, level in zip(range(1, 9), (-138.85, -147.20, -138.47, -147.24, -138.77, -146.25, -144.47, -143.61)):
            full[dense.split_unit(400, r)]["band_fundamental_7k_dbc_hz"] = f"{level}"
        for r, level in zip(range(1, 9), ("-155.96", "-141.10", "-144.17", "-150.34", "-140.86", "-135.60", "-139.18", "-138.81")):
            tenth[control.tenth_unit(r)]["band_fundamental_7k_dbc_hz"] = level
        cell = control.bands(full, tenth)["7k"]["fundamental"]
        self.assertAlmostEqual(cell["full"][0], -141.66, places=2)
        self.assertAlmostEqual(cell["full"][1], 1.36, places=2)
        self.assertAlmostEqual(cell["tenth"][0], -140.35, places=2)
        self.assertAlmostEqual(cell["change_db"], 1.30, places=2)
        self.assertAlmostEqual(cell["change_error_db"], 2.75, places=2)
        self.assertAlmostEqual(cell["change_error_db"], math.hypot(cell["full"][1], cell["tenth"][1]), places=12)
        self.assertAlmostEqual(cell["shares"]["solver"], 1.39, places=2)
        self.assertAlmostEqual(cell["shares"]["sources"], -0.39, places=2)
        # What does not fall is 1.39 of the reading at the measured level and reads
        # 1.43 dB above it: the control puts the deck's own reading there at −140.23.
        self.assertAlmostEqual(cell["bare"], -140.23, places=2)
        # The fundamental of the record's lowest band: the twins share one
        # noise sequence at two levels, and their readings do not follow it.
        pair = control.bands(full, tenth)["7k"]["fundamental"]["twins"]
        self.assertEqual(pair["records"], 8)
        self.assertAlmostEqual(pair["change_db"], -0.14, places=2)
        self.assertAlmostEqual(pair["change_error_db"], 3.11, places=2)
        self.assertAlmostEqual(pair["correlation"], -0.33, places=2)
        # One pair alone has no scatter and no correlation.
        pair = control.bands({dense.split_unit(400, 1): full[dense.split_unit(400, 1)]},
                             {control.tenth_unit(1): tenth[control.tenth_unit(1)]})["20k"]["duty"]["twins"]
        self.assertEqual((pair["records"], pair["change_error_db"]), (1, 0.0))
        self.assertTrue(math.isnan(pair["correlation"]))
        # Two records without a source pool like the others where they report
        # a sequence, and the control stands against their mean.
        none = {"dnone_t400_w1": {"band_rising_7k_dbc_hz": "-155.0"}, "dnone_t400_w2": {"band_rising_7k_dbc_hz": "-145.0"}}
        found = control.bands(full, tenth, none)
        cell = found["7k"]["rising"]
        self.assertAlmostEqual(cell["none"][0], 10.0 * math.log10((10.0 ** -15.5 + 10.0 ** -14.5) / 2.0), places=12)
        self.assertAlmostEqual(cell["none"][1], plant.power_mean([-155.0, -145.0])[1], places=12)
        self.assertAlmostEqual(cell["above_none_db"], -140.0 - cell["none"][0], places=12)
        self.assertNotIn("none", found["7k"]["falling"])
        self.assertNotIn("none", found["20k"]["rising"])
        table = control.band_table(found).split("\n")
        self.assertEqual(len(table), 4 * len(plant.BANDS) - 1)
        fund = found["7k"]["fundamental"]
        line = (f"   7k  fundamental full {fund['full'][0]:8.2f} +- {fund['full'][1]:4.2f}   tenth {fund['tenth'][0]:8.2f} "
                f"+- {fund['tenth'][1]:4.2f}   change {fund['change_db']:+6.2f} +- {fund['change_error_db']:4.2f}   "
                f"sources {fund['shares']['sources']:6.2f}   solver {fund['shares']['solver']:6.2f}   "
                f"twins {fund['twins']['change_db']:+6.2f} +- {fund['twins']['change_error_db']:4.2f}   "
                f"rho {fund['twins']['correlation']:+5.2f}")
        self.assertEqual([part for part in table if " fundamental " in part and part.startswith("   7k")], [line])
        self.assertTrue(table[0].endswith(f"   none {cell['none'][0]:8.2f}   above none {cell['above_none_db']:+6.2f}"))
        self.assertTrue(table[0].startswith("   7k  rising      full  -130.00 +- 0.00   tenth  -140.00 +- 0.00   change -10.00 +- 0.00"
                                            "   sources   1.00   solver   0.00"))
        self.assertTrue(all(" none " not in part for part in table[1:]))

    def test_the_edges_table_is_bound_to_the_records_and_the_section(self):
        control, plant, base = self.control, self.control.plant, self.control.base
        with control.EDGE.open() as handle:
            reader = csv.DictReader(handle)
            rows = {row["unit"]: row for row in reader}
            self.assertEqual(reader.fieldnames, list(plant.EDGE_FIELDS))
        recorded = base.recorded(control.RECORD)
        # Section 34's rows are the control's at T/400; the eight of section 38 are bound by its own test.
        self.assertEqual(sum(row["steps"] == "800" for row in rows.values()), 8)
        rows = {unit: row for unit, row in rows.items() if row["steps"] == "400"}
        self.assertEqual(set(rows), {unit for unit in recorded if control.plant.steps_of(unit) == 400 or unit in control.JOBS[control.NONE]})
        self.assertEqual(len(rows), 11)
        text = (base.HERE / "README.md").read_text().split("\n## 34. ", 1)[1].split("\n## ", 1)[0].replace("\u2212", "-")
        bare = control.JOBS[control.NONE] + control.JOBS[control.LATER]
        for name, row in rows.items():
            self.assertEqual(row["kind"], "no source" if name in bare else control.TENTH_KIND)
            self.assertEqual((row["jit_sha256"], row["segments"], row["steps"]), (recorded[name]["jit_sha256"], "1", "400"))
            # The line of every record is the beat of its carrier with the deck's maximum step, whatever the sources: in the
            # bin of the beat or in the one next to it, 1465 Hz away. The later window's carrier is 23999566.3 Hz, a few
            # hertz under the others', and its line moves a bin with it.
            beat, hz = float(row["beat_hz"]), float(row["line_rising_hz"])
            self.assertEqual(row["line_falling_hz"], row["line_rising_hz"])
            self.assertLessEqual(abs(hz - beat), 1465.0)
            self.assertEqual(hz, 174313.0 if name == control.LATER_UNIT else 172848.0)
        # The local unit is the fleet's first realization: the same export and the same row.
        local, twin = (dict(rows[u], unit="") for u in (control.local_unit(1), control.tenth_unit(1)))
        self.assertEqual(local, twin)
        self.assertEqual(recorded[control.local_unit(1)]["deck_sha256"], recorded[control.tenth_unit(1)]["deck_sha256"])
        # The record's table of the bands is this record: recomputed from the
        # two-edge rows of section 33 and of the control.
        found = control.bands(base.recorded(plant.EDGES), rows, {u: r for u, r in rows.items() if r["kind"] == "no source"})
        table = control.band_table(found).split("\n")
        self.assertEqual((len(table), len(found)), (20, 5))
        for line in table:
            self.assertIn(line, text)
        period = control.jitter(base.recorded(control.dense.RECORD), recorded)
        self.assertGreater(period["shares"]["sources"], 0.99)
        self.assertLess(abs(period["tenth"]["rms_ps"] - period["expected_rms_ps"]), 0.005)
        self.assertTrue(period["settled"])
        self.assertEqual((period["full"]["records"], period["tenth"]["records"]), (8, 8))
        cells = found["7k"]
        # The pulse width of the clock is the sources': it falls by the scale
        # in power in the row's band and beyond it, within the record's errors.
        # In the last band it is a quarter of a decibel short, two standard
        # errors and the same quarter record by record: the source-free deck
        # reads 12.8 dB under the control there, and the deck's reading at
        # that distance raises the control by all but a fortieth of the
        # quarter.
        for band, error in (("7k", 1.3), ("20k", 0.4), ("600k", 0.3)):
            self.assertLess(abs(found[band]["duty"]["change_db"] + 10.0), error)
            self.assertGreater(found[band]["duty"]["shares"]["sources"], 0.99)
        rise = 10.0 * math.log10(1.0 + 10.0 ** (-found["600k"]["duty"]["above_none_db"] / 10.0))
        self.assertLess(abs(found["600k"]["duty"]["change_db"] + 10.0 - rise), 0.06)
        # Record by record the twins, which share one noise sequence, put the
        # pulse width 10 dB down to a tenth of a decibel: it follows the sequence
        # (a correlation of 0.99) where the line does too (0.96 to 0.98).
        for band in ("7k", "20k", "600k"):
            pair = found[band]["duty"]["twins"]
            self.assertEqual(pair["records"], 8)
            self.assertLess(abs(pair["change_db"] + 10.0), 0.3)
            self.assertLess(pair["change_error_db"], 0.15)
            self.assertGreater(pair["correlation"], 0.7)
        for key in plant.SEQUENCES:
            self.assertGreater(found["60k"][key]["twins"]["correlation"], 0.9)
            self.assertLess(abs(found["60k"][key]["twins"]["change_db"]), 0.1)
        for key in ("rising", "falling", "duty"):
            self.assertGreater(found["20k"][key]["twins"]["correlation"], 0.9)
            self.assertLess(abs(found["20k"][key]["twins"]["change_db"] + 10.0), 0.25)
        # The mean of the two edges does not fall in the row's band and does not
        # follow the sequence; each edge alone at a tenth reads what the deck
        # reads without a source, and the mean of the two reads under it.
        fund = cells["fundamental"]
        self.assertLess(abs(fund["change_db"]), fund["change_error_db"])
        self.assertGreater(fund["shares"]["solver"], 1.0)
        self.assertLess(abs(fund["twins"]["change_db"]), fund["twins"]["change_error_db"])
        self.assertGreater(fund["twins"]["change_error_db"], 2.0)
        self.assertLess(abs(fund["twins"]["correlation"]), 0.6)
        self.assertLess(fund["above_none_db"], -2.0)
        for key in ("rising", "falling"):
            self.assertLess(abs(cells[key]["above_none_db"]), 0.5)
        self.assertGreater(cells["duty"]["above_none_db"], 15.0)
        self.assertEqual({u: float(r["band_fundamental_7k_dbc_hz"]) for u, r in rows.items() if r["kind"] == "no source"},
                         {"dnone_t400": -134.54, "lnone_t400": -147.86})
        # The line is the deck's: it stands at the same level with a tenth of
        # the sources and with none, in the band it falls in and in the band of its harmonics.
        for key in plant.SEQUENCES:
            self.assertLess(abs(found["60k"][key]["change_db"]), 0.15)
            self.assertLess(abs(found["60k"][key]["above_none_db"]), 0.1)
            self.assertLess(abs(found["200k"][key]["above_none_db"]), 0.6)
        for unit in bare:
            self.assertEqual(recorded[unit]["settled"], "True")
            self.assertLess(float(recorded[unit]["filtered_rms_ps"]), 0.1)

    def test_the_records_without_a_source_are_the_windows_of_their_step(self):
        control, solver = self.control, self.control.solver
        self.assertEqual(control.BARE, {400: (control.NONE_UNIT, control.LATER_UNIT), 800: ("sbase_t800",)})
        # The ``T/400`` ones are this campaign's own two windows; the ``T/800`` one is
        # the first window of section 35's reference, from the solver search's table.
        self.assertEqual(list(control.source_free(400)), [control.NONE_UNIT, control.LATER_UNIT])
        self.assertEqual(control.source_free(400), {u: r for u, r in self.recorded(control.EDGE).items() if u in control.BARE[400]})
        found = control.source_free(800)
        self.assertEqual(found, {u: r for u, r in self.recorded(solver.EDGE).items() if u == "sbase_t800"})
        self.assertEqual((found["sbase_t800"]["kind"], found["sbase_t800"]["steps"], found["sbase_t800"]["band_fundamental_7k_dbc_hz"]),
                         ("no source", "800", "-163.55"))
        # A table that is not there leaves the control nothing to stand against.
        with patch.object(Path, "is_file", return_value=False):
            self.assertEqual((control.source_free(400), control.source_free(800)), ({}, {}))
        # Nothing is sealed where no pool ran: there is nothing to collect.
        with patch.object(control, "BUILD", Path(tempfile.gettempdir()) / "no-amplitude-control-here"):
            self.assertEqual(control.collected(), [])
            with patch("sys.stdout", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as refused:
                    control.collect(1)
        self.assertEqual(str(refused.exception), "nothing to collect: every sealed run has its row")
        # Two sealed pools of four are read once each: a job's report holds all of its units,
        # and the task of a unit is made once however many of its pool's units are fresh.
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            sealed = {}
            for job in control.POOLS[800]:
                (build / job / "run").mkdir(parents=True)
                (build / job / "run" / noise.KLT_SEALED_REPORT).write_text("{}")
                sealed[job] = {unit: {"id": unit} for unit in control.JOBS[job]}
            reads = []
            with patch.object(control, "BUILD", build):
                def units_of(report, run, decks):
                    reads.append(run.parent.name)
                    return sealed[run.parent.name]
                with patch.object(noise, "collected_units", units_of):
                    tasks = control.reading_tasks([(unit, build / job / "run" / unit / "jit.txt")
                                                   for job in control.POOLS[800] for unit in control.JOBS[job]])
                    self.assertEqual(control.collected(), [(unit, build / job / "run" / unit / "jit.txt")
                                                           for job in control.POOLS[800] for unit in control.JOBS[job]])
                    # A unit the tables hold is not asked for again.
                    again = control.reading_tasks([("dtenth_t800_r05", build / "tenth-800-b" / "run" / "dtenth_t800_r05" / "jit.txt")])
            self.assertEqual(reads, ["tenth-800-a", "tenth-800-b", "tenth-800-b"])
            self.assertEqual([task[0] for task in tasks], [*(control.tenth_unit(r, 800) for r in range(1, 9))])
            self.assertEqual([(task[1], task[2]) for task in tasks], [({"id": unit}, 0.5 * dut.NOMINAL.vdd) for unit in [t[0] for t in tasks]])
            self.assertEqual([task[0] for task in again], ["dtenth_t800_r05"])

    def test_the_control_reads_either_step_beside_the_records_of_that_step(self):
        control, dense = self.control, self.control.dense
        # The twins at the measured level are found by the step: the eight realizations
        # of section 28 or of section 29, beside a control keyed by the units of that step.
        levels = {400: (-141.66, -140.35), 800: (-146.53, -153.60)}
        rows = {dense.split_unit(steps, r): {"settled": "True", "filtered_rms_ps": f"{1.88 if steps == 800 else 1.82}"}
                for steps in control.STEPS for r in range(1, 9)}
        pairs = {control.tenth_unit(r, steps): {"settled": "True", "filtered_rms_ps": f"{0.59 if steps == 800 else 0.58}"}
                 for steps in control.STEPS for r in range(1, 9)}
        for steps in control.STEPS:
            full = {dense.split_unit(s, r): {"carrier_hz": "23999915.0", "phase_10k_dbc_hz": f"{levels[s][0]}"}
                    for s in control.STEPS for r in range(1, 9)}
            tenth = {control.tenth_unit(r, s): {"carrier_hz": "23999915.0", "phase_10k_dbc_hz": f"{levels[s][1]}"}
                     for s in control.STEPS for r in range(1, 9)}
            found = control.amplitude(full, tenth, steps)
            self.assertEqual((found["full"]["records"], found["tenth"]["records"]), (8, 8))
            self.assertAlmostEqual(found["change_db"]["phase_10k_dbc_hz"], levels[steps][1] - levels[steps][0], places=12)
            period = control.jitter(rows, pairs, steps)
            self.assertEqual((period["full"]["records"], period["tenth"]["records"]), (8, 8))
            self.assertAlmostEqual(period["full"]["rms_ps"], 1.88 if steps == 800 else 1.82, places=12)
            self.assertAlmostEqual(period["tenth"]["rms_ps"], 0.59 if steps == 800 else 0.58, places=12)
            # A control of the other step alone is no control of this one.
            (other_step,) = [s for s in control.STEPS if s != steps]
            other = [control.tenth_unit(r, other_step) for r in range(1, 9)]
            self.assertIsNone(control.amplitude(full, {u: tenth[u] for u in other}, steps))
            self.assertIsNone(control.jitter(rows, {u: pairs[u] for u in other}, steps))
            foreign = self.rows(-150.0, lambda r: control.tenth_unit(r, other_step))
            self.assertEqual(control.bands(self.recorded(control.plant.EDGES), foreign, steps=steps), {})
        # The committed tables hold the eight twins of each step at every level the control reads.
        for steps in control.STEPS:
            self.assertEqual(sum(dense.split_unit(steps, r) in self.recorded(dense.OFFSET) for r in range(1, 9)), 8)
            self.assertEqual(sum(dense.split_unit(steps, r) in self.recorded(dense.RECORD) for r in range(1, 9)), 8)
            self.assertEqual(sum(dense.split_unit(steps, r) in self.recorded(control.plant.EDGES) for r in range(1, 9)), 8)

    def test_the_red_content_of_a_record_is_the_departure_its_bins_hold(self):
        control, solver, plant, dense = self.control, self.control.solver, self.control.plant, self.control.dense
        # A 100 ps shift of both edges together at the second bin of the record's own
        # periodogram, exported at 200 samples a cycle as the decks export it. The
        # departure is the solver search's procedure on the mean of the two edges, a
        # detrended Hann periodogram summed under 6 kHz, so its answer is read from
        # the ideal sequence of that mean the same way: what the file adds is the
        # crossing interpolation and the 0.01 ps the ten digits of a stamp resolve to.
        period, step, shift, count = 4.1669e-8, 2.0833333333e-10, 100e-12, solver.edges.OFFSET_PERIODS
        spacing = 1.0 / (period * plant.PAD)
        moved = lambda t: shift * math.sin(2 * math.pi * 2 * spacing * t)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dtenth_t800_r01" / "jit.txt"
            path.parent.mkdir()
            with path.open("w") as handle:
                for k in range(int(10_020 * period / step)):
                    t = k * step
                    value = 1.65 + 1.65 * math.tanh(4 * math.sin(2 * math.pi * (t - moved(t)) / period))
                    handle.write(f"{t: .10e} {value: .10e} \n")
            digest = noise.hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            found = control.red_content(("dtenth_t800_r01", path, digest))
            with self.assertRaisesRegex(ValueError, "not the recorded export"):
                control.red_content(("dtenth_t800_r01", path, "0" * 16))
            # Its committed row carries its level, the four departures, the four bins and the share.
            row = control.red(("dtenth_t800_r01", path, digest, control.TENTH_KIND))
            self.assertEqual(list(row), list(control.RED_FIELDS))
            self.assertEqual((row["unit"], row["level"]), ("dtenth_t800_r01", control.TENTH_KIND))
            self.assertEqual({key: row[key] for key in ("fundamental_ps", "rising_ps", "falling_ps", "duty_ps")},
                             {f"{key}_ps": f"{value:.4f}" for key, value in found["departure_ps"].items()})
            # Where no record is in place, the source-free window is the solver search's
            # committed one, and the ``T/400`` windows are this campaign's own runs.
            with patch.object(control, "BUILD", Path(tmp) / "nowhere"), patch.object(dense, "BUILD", Path(tmp) / "nowhere"):
                self.assertEqual(control.red_tasks(800), [("sbase_t800", None, None, "no source")])
                self.assertEqual(control.red_tasks(400), [])
            # The window without a source comes from the solver search's committed periodogram
            # of the mean of the two edges, and from nothing else: it has that departure alone.
            bare = control.red(("sbase_t800", None, None, "no source"))
            held = solver.red("sbase_t800")
            self.assertEqual((bare["unit"], bare["level"], bare["fundamental_ps"]), ("sbase_t800", "no source", f"{held['wander_ps']:.4f}"))
            self.assertEqual([int(bare[f"bin{k}_hz"]) for k in range(1, 5)], [hz for hz, _ in held["bins"]])
            self.assertEqual(bare["strongest_three"], f"{held['share']:.2f}")
            self.assertEqual({key for key in control.RED_FIELDS if key not in bare}, {"rising_ps", "falling_ps", "duty_ps"})
            # The table is read back from the committed rows: this step's records and its
            # window without a source, in the order written, each level's cells where the
            # level has them.
            table = Path(tmp) / "red.csv"
            with table.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, control.RED_FIELDS, lineterminator="\n")
                writer.writeheader()
                writer.writerow(bare)
                writer.writerow(dict(row, bin3_hz="10254", bin4_hz="11719"))
            self.assertEqual(list(control.red_rows(800, table)), ["sbase_t800", "dtenth_t800_r01"])
            self.assertEqual(control.red_rows(400, table), {})
            self.assertEqual((control.red_rows(800, Path(tmp) / "absent"), control.red_rows(400, Path(tmp) / "absent")), ({}, {}))
            lines = solver.captured_table(lambda: control.red_table(800, table))
            # A record whose bins are not the table's is refused.
            with table.open("a", newline="") as handle:
                csv.DictWriter(handle, control.RED_FIELDS, lineterminator="\n").writerow(row)
            with self.assertRaises(SystemExit):
                control.red_table(800, table)
        bins = plant.bins_of(plant.BANDS[0], spacing)
        self.assertEqual([int(row[f"bin{k}_hz"]) for k in range(1, 5)], [round(k * spacing) for k in range(bins.start, bins.start + 4)])
        self.assertEqual(lines[0].split(" | ")[6:10], ["Bin 7324 Hz", "Bin 8789 Hz", "Bin 10254 Hz", "Bin 11719 Hz"])
        self.assertEqual(lines[2:],
                         [f"| `sbase_t800` | no source | {float(held['wander_ps']):.4f} | — | — | — | "
                          + " | ".join(solver.minus(value) for _, value in held["bins"]) + f" | {100 * held['share']:.0f} % |",
                          f"| `dtenth_t800_r01` | {control.TENTH_KIND} | {row['fundamental_ps']} | {row['rising_ps']} | "
                          f"{row['falling_ps']} | {row['duty_ps']} | "
                          + " | ".join(solver.minus(float(row[f'bin{k}_dbc_hz'])) for k in range(1, 5))
                          + f" | {100 * found['share']:.0f} % |"])
        with self.assertRaises(SystemExit):
            control.red_table(400, Path(tmp) / "absent")
        # The departure inverts the harness's own periodogram of the same edge: the
        # level of one bin under 6 kHz is the departure of one sine at its spacing.
        level = -150.0
        self.assertAlmostEqual(solver.departure_ps([level], spacing, 1.0 / period),
                               math.sqrt(2.0 * 10.0 ** (level / 10.0) * spacing) / (2 * math.pi / period) * 1e12, places=12)

    def test_the_t800_control_is_bound_to_the_records_and_the_section(self):
        control, plant, dense, solver = self.control, self.control.plant, self.control.dense, self.control.solver
        raw = (control.base.HERE / "README.md").read_text().split("\n## 38. ", 1)[1].split("\n## ", 1)[0]
        text = raw.replace("\u2212", "-")
        tables = {name: self.recorded(path) for name, path in (("record", control.RECORD), ("states", control.STATES),
                                                                ("offset", control.OFFSET), ("edge", control.EDGE))}
        red = self.recorded(control.RED)
        units = [control.tenth_unit(r, 800) for r in range(1, 9)]
        twins = [dense.split_unit(800, r) for r in range(1, 9)]
        recorded = tables["record"]
        # Eight records, each the composed twin of its realization at a tenth of every
        # source, passed and settled, with its row in every table of the section.
        for unit in units:
            row = recorded[unit]
            self.assertEqual((row["status"], row["settled"]), ("pass", "True"), unit)
            self.assertEqual(noise.hashlib.sha256(control.deck(unit).encode()).hexdigest()[:16], row["deck_sha256"], unit)
            self.assertEqual((tables["edge"][unit]["jit_sha256"], tables["edge"][unit]["segments"]), (row["jit_sha256"], "1"))
            self.assertEqual(tables["offset"][unit]["segments"], "1")
            self.assertEqual((tables["states"][unit]["alternating_blocks"], tables["states"][unit]["blocks"]), ("0", "10"))
            self.assertIn(unit, red)
            edge = tables["edge"][unit]
            self.assertEqual((edge["kind"], edge["steps"], edge["segments"]), (control.TENTH_KIND, "800", "1"))
            # Its line is at the beat of its carrier with the deck's maximum step, within
            # a bin of 1465 Hz, on both edges alike.
            self.assertEqual(edge["line_rising_hz"], edge["line_falling_hz"])
            self.assertLessEqual(abs(float(edge["line_rising_hz"]) - float(edge["beat_hz"])), 1465.0)
        # Section 34's eleven rows are as they were: the control at T/400.
        self.assertEqual(sum(row["steps"] == "400" for row in tables["edge"].values()), 11)
        # The red content holds the eight twins at the measured level, the eight controls
        # and the first window without a source, in the order of its table.
        self.assertEqual(list(red), [*twins, *units, "sbase_t800"])
        self.assertEqual([red[unit]["level"] for unit in (*twins, *units, "sbase_t800")],
                         [*(control.MEASURED_KIND,) * 8, *(control.TENTH_KIND,) * 8, "no source"])
        self.assertEqual({red[unit]["bin1_hz"] for unit in (*twins, *units)}, {"7324"})
        self.assertTrue(all(math.isfinite(float(red[unit][f"{key}_ps"])) for unit in units for key in ("fundamental", "rising", "falling", "duty")))
        # The record's tables are these records: the jitter record by record, the bands
        # beside the first window without a source and the red content, recomputed.
        self.assertIn(control.jitter_table(control.jitter_rows(800)), text)
        found = control.bands(self.recorded(plant.EDGES), tables["edge"], control.source_free(800), 800)
        deck = control.deck_table(found).split("\n")
        self.assertEqual((len(deck), len(found)), (20, 5))
        for line in deck:
            self.assertIn(line, text)
        for line in solver.captured_table(lambda: control.red_table(800)):
            self.assertIn(line, raw)
        self.assertEqual(len(solver.captured_table(lambda: control.red_table(800))), 19)
        rows, offset, edge = tables["record"], tables["offset"], tables["edge"]
        twins_rows, twin_edges = self.recorded(dense.RECORD), self.recorded(plant.EDGES)
        near = self.recorded(control.OFFSET)
        # The row's quantity in its band: the full fall of the scale, record by record too,
        # under both of section 37's predictions and 0.23 dB above the full fall; what does
        # not fall is 0.6 % of the reading and 2 % at one standard error of the control.
        fund = found["7k"]["fundamental"]
        self.assertEqual([round(fund[k][0], 2) for k in ("full", "tenth", "none")], [-146.53, -156.30, -163.55])
        self.assertEqual([round(fund[k][1], 2) for k in ("full", "tenth")], [0.54, 0.50])
        self.assertEqual((round(fund["change_db"], 2), round(fund["change_error_db"], 2)), (-9.77, 0.73))
        self.assertEqual((fund["twins"]["records"], round(fund["twins"]["change_db"], 2), round(fund["twins"]["change_error_db"], 2)), (8, -9.73, 0.47))
        self.assertEqual(round(fund["twins"]["correlation"], 2), 0.59)
        fall = control.kept(fund["full"][0], -math.inf)
        self.assertAlmostEqual(fall, -156.53, places=2)
        self.assertAlmostEqual(fund["tenth"][0] - fall, 0.23, places=2)
        self.assertLess(abs(fund["tenth"][0] - fall), fund["tenth"][1])
        self.assertAlmostEqual(control.kept(fund["full"][0], -156.21), -153.59, places=2)
        self.assertLess(fund["tenth"][0], control.kept(fund["full"][0], -156.21) - 5.0 * fund["tenth"][1])
        self.assertAlmostEqual(fund["tenth"][0] - control.kept(fund["full"][0], fund["none"][0]), -0.49, places=2)
        self.assertAlmostEqual(fund["bare"], -168.75, places=2)
        self.assertAlmostEqual(10.0 ** (fund["bare"] / 10.0) / 10.0 ** (fund["full"][0] / 10.0), 0.006, places=3)
        self.assertAlmostEqual(control.bare(fund["full"][0], fund["tenth"][0] + fund["tenth"][1]), -163.5, places=1)
        self.assertAlmostEqual(10.0 ** (control.bare(fund["full"][0], fund["tenth"][0] + fund["tenth"][1]) / 10.0)
                               / 10.0 ** (fund["full"][0] / 10.0), 0.020, places=3)
        self.assertAlmostEqual(fund["above_none_db"], 7.25, places=2)
        by_record = [float(edge[u]["band_fundamental_7k_dbc_hz"]) - float(twin_edges[dense.split_unit(800, r)]["band_fundamental_7k_dbc_hz"])
                     for r in range(1, 9) for u in [control.tenth_unit(r, 800)]]
        self.assertEqual((round(min(by_record), 2), round(max(by_record), 2)), (-11.60, -8.27))
        # The sources leave, beside the deck's own reading, what stands 4.8 dB above the
        # decks' computed content in section 31.
        sources = fund["full"][0] + 10.0 * math.log10(1.0 - 10.0 ** (fund["bare"] / 10.0) / 10.0 ** (fund["full"][0] / 10.0))
        self.assertAlmostEqual(sources, -146.56, places=2)
        self.assertAlmostEqual(sources + 151.4, 4.8, places=1)
        for quote in ("−156.30 ± 0.50 dBc/Hz", "9.77 ± 0.73 dB", "−9.73 ± 0.47 dB with a correlation of 0.59", "0.23 ± 0.50 dB above the full fall",
                      "−168.75 dBc/Hz by the control and −163.5 at one standard error", "4.8 dB above it"):
            self.assertIn(quote, raw)
        # Each edge alone and their pulse width fall by the scale, record by record tightly;
        # away from the line every sequence in every band does, and most tightly of all at 600 kHz.
        for key, change, error, above in (("rising", -9.95, 1.23, 22.59), ("falling", -9.80, 1.13, 17.42), ("duty", -9.87, 1.16, 22.43)):
            cell = found["7k"][key]
            self.assertEqual((round(cell["change_db"], 2), round(cell["change_error_db"], 2)), (change, error))
            self.assertEqual(cell["twins"]["records"], 8)
            self.assertLess(abs(cell["twins"]["change_db"] + 10.0), 0.15)
            self.assertLess(cell["twins"]["change_error_db"], 0.15)
            self.assertEqual(round(cell["twins"]["correlation"], 2), 0.99 if key != "duty" else 1.0)
            self.assertAlmostEqual(cell["above_none_db"], above, places=2)
        for band in ("20k", "200k", "600k"):
            for key, cell in found[band].items():
                self.assertLess(abs(cell["change_db"] + 10.0), 0.35, (band, key))
                self.assertGreater(cell["twins"]["correlation"], 0.87, (band, key))
                self.assertLess(abs(cell["twins"]["change_db"] + 10.0), 0.3, (band, key))
        for key, cell in found["600k"].items():
            self.assertLess(abs(cell["change_db"] + 10.0), 0.006)
            self.assertLess(cell["twins"]["change_error_db"], 0.011)
        # The line is the deck's: its band falls by 1 to 2 dB and the control stands on the
        # source-free window there; the controls' line is at the step's frequency and level.
        for key, cell in found["60k"].items():
            self.assertTrue(-2.2 < cell["change_db"] < -1.0, key)
            self.assertLess(abs(cell["above_none_db"]), 0.21, key)
        self.assertEqual({(band, key) for band, cells in found.items() for key, cell in cells.items() if not math.isfinite(cell["bare"])},
                         {("20k", "rising"), ("20k", "duty"), ("600k", "rising")})
        self.assertEqual([edge[control.tenth_unit(r, 800)]["line_rising_hz"] for r in range(1, 9)], ["67383"] * 8)
        self.assertEqual([twin_edges[dense.split_unit(800, r)]["line_rising_hz"] for r in range(1, 9)], ["67383"] * 4 + ["68847"] + ["67383"] * 2 + ["68847"])
        levels = lambda table, names, key: (min(float(table[u][key]) for u in names), max(float(table[u][key]) for u in names))
        mine = [control.tenth_unit(r, 800) for r in range(1, 9)]
        theirs = [dense.split_unit(800, r) for r in range(1, 9)]
        self.assertEqual([tuple(round(x, 2) for x in levels(edge, mine, k)) for k in ("line_rising_dbc_hz", "line_falling_dbc_hz")], [(-121.71, -120.77), (-118.58, -117.79)])
        self.assertEqual([tuple(round(x, 2) for x in levels(twin_edges, theirs, k)) for k in ("line_rising_dbc_hz", "line_falling_dbc_hz")], [(-123.95, -120.43), (-120.06, -117.54)])
        # The single bins: the row's bin falls by more than the scale, within its error of it.
        bins = control.amplitude(self.recorded(dense.OFFSET), near, 800)
        self.assertEqual([round(bins[k]["dbc_hz"]["phase_10k_dbc_hz"], 2) for k in ("full", "tenth")], [-144.49, -155.31])
        self.assertEqual([round(bins[k]["standard_error_db"]["phase_10k_dbc_hz"], 2) for k in ("full", "tenth")], [0.90, 1.26])
        for key, change, error in (("phase_10k_dbc_hz", -10.82, 1.55), ("phase_30k_dbc_hz", -10.09, 2.80), ("phase_100k_dbc_hz", -9.50, 2.17),
                                   ("phase_1000k_dbc_hz", -10.13, 4.73), ("duty_10k_dbc_hz", -10.05, 2.59), ("duty_30k_dbc_hz", -9.90, 2.45),
                                   ("duty_100k_dbc_hz", -10.05, 3.17), ("duty_1000k_dbc_hz", -10.05, 1.67)):
            self.assertEqual((round(bins["change_db"][key], 2), round(bins["change_error_db"][key], 2)), (change, error), key)
        # The period jitter falls by the square root of the scale: 99.97 % of its variance.
        period = control.jitter(twins_rows, rows, 800)
        self.assertEqual((period["full"]["records"], period["tenth"]["records"], period["settled"]), (8, 8, True))
        self.assertEqual([round(period[k]["rms_ps"], 4) for k in ("full", "tenth")], [1.8889, 0.5981])
        self.assertEqual([round(period[k]["standard_error_ps"], 4) for k in ("full", "tenth")], [0.0059, 0.0018])
        self.assertEqual(round(period["expected_rms_ps"], 4), 0.5973)
        self.assertEqual(round(period["shares"]["sources"], 4), 0.9997)
        self.assertEqual(len(control.jitter_rows(800)), 8)
        for row in control.jitter_rows(800):
            self.assertTrue(row["settled"])
            self.assertLess(abs(row["over"]), 0.0028)
            self.assertTrue(3588.0 <= round(row["run_s"]) <= 3932.0)
            unit = control.tenth_unit(row["realization"], 800)
            twin = twins_rows[dense.split_unit(800, row["realization"])]
            self.assertEqual((twin["status"], twin["settled"]), ("pass", "True"))
            self.assertTrue(4.632084 <= float(rows[unit]["swing_v"]) <= 4.632171 and 4.631984 <= float(twin["swing_v"]) <= 4.632263)
            self.assertTrue(2.738571 <= float(rows[unit]["irms_ma"]) <= 2.738622 and 2.738511 <= float(twin["irms_ma"]) <= 2.738672)
            self.assertTrue(-0.113 <= float(rows[unit]["period_change_ppm"]) <= 0.311)
            self.assertTrue(-0.482 <= float(twin["period_change_ppm"]) <= 0.883)
            self.assertLess(abs(int(rows[unit]["accepted"]) / int(twin["accepted"]) - 1.0), 0.008)
            # White edge noise block to block, the slow wander of the deck not in them to see.
            blocks = [float(x) for x in tables["states"][unit]["block_rms_ps"].split()]
            lags = [float(x) for x in tables["states"][unit]["block_lag1"].split()]
            self.assertEqual((len(blocks), tables["states"][unit]["alternating_blocks"]), (10, "0"))
            self.assertTrue(0.56 <= min(blocks) and max(blocks) <= 0.65)
            self.assertTrue(-0.49 <= min(lags) and max(lags) <= -0.39)
        self.assertIn("0.5981 ± 0.0018 ps at a tenth, where the sources alone give 0.5973: 99.97 %", raw)
        # The red departure under 6 kHz is not the sources': it does not fall by the square root
        # of the scale and does not follow the twin.
        theirs_ps = [float(red[u]["fundamental_ps"]) for u in theirs]
        mine_ps = [float(red[u]["fundamental_ps"]) for u in mine]
        self.assertEqual((min(theirs_ps), max(theirs_ps)), (0.0897, 0.3766))
        self.assertEqual((min(mine_ps), max(mine_ps)), (0.033, 0.3436))
        self.assertEqual(red["sbase_t800"]["fundamental_ps"], "0.0600")
        self.assertAlmostEqual(sum(mine_ps) / 8.0, 0.1425, places=4)
        self.assertAlmostEqual(sum(theirs_ps) / 8.0, 0.1889, places=4)
        # Twice and more the third the sources alone would leave, pair by pair.
        self.assertGreater(sum(mine_ps) / sum(theirs_ps), 2.0 * math.sqrt(control.SCALE))
        self.assertEqual(round(control.twins(list(zip(theirs_ps, mine_ps)))["correlation"], 2), -0.18)
        self.assertEqual(round(mine_ps[1] / theirs_ps[1], 1), 2.6)
        for key, mine_range, their_range in (("rising", (0.037, 0.380), (0.134, 0.334)), ("falling", (0.037, 0.323), (0.038, 0.715))):
            self.assertEqual(tuple(round(x, 3) for x in levels(red, mine, f"{key}_ps")), mine_range)
            self.assertEqual(tuple(round(x, 3) for x in levels(red, theirs, f"{key}_ps")), their_range)
        self.assertEqual(tuple(round(float(x), 2) for x in levels(red, mine, "bin1_dbc_hz")), (-159.43, -149.16))
        self.assertEqual(tuple(float(x) for x in levels(red, mine, "strongest_three")), (0.57, 0.79))
        self.assertEqual(red["sbase_t800"]["bin1_dbc_hz"], "-155.54")
        for unit in theirs:
            self.assertEqual(red[unit]["bin1_hz"], "7324")

    def test_the_record_names_the_control(self):
        text = (self.control.base.HERE / "README.md").read_text()
        self.assertIn("## 34. ", text)
        self.assertIn("## 38. ", text)
        for job in self.control.JOBS:
            self.assertIn(f"`{job}`", text)


class SolverSearch(unittest.TestCase):
    """The solver search of the noise record's section 35: the candidate
    without a source at other settings of the solver, beside section 34's
    reference deck."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("solver_search", directory / "solver_search.py")
            cls.search = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.search)
        cls.plant, cls.base = cls.search.plant, cls.search.base

    def test_every_deck_is_the_reference_with_its_setting_changed_and_nothing_else(self):
        search, base = self.search, self.search.base
        recorded = base.unit_options()["series_t400_det"]
        self.assertEqual(search.deck("sbase_t400"), base.seeded_pair.deck(**dict(recorded, solver={"trtol": search.TRTOL})))
        self.assertEqual(search.REFERENCES, {"sbase_t400": "3247b09ee60d390f"})
        # Section 34's next window of the reference, ``lnone_t400``, is the
        # reference enabled for twice the time.
        later = base.seeded_pair.deck(**dict(recorded, solver={"trtol": search.TRTOL}, t_en=2.0 * base.T_SERIES_S))
        self.assertEqual(noise.hashlib.sha256(later.encode()).hexdigest()[:16], "1d34c99a81f4de14")
        for unit, expected in search.REFERENCES.items():
            self.assertEqual(noise.hashlib.sha256(search.deck(unit).encode()).hexdigest()[:16], expected)
        # Every setting at T/400 changes the ``.options`` line of the
        # reference and nothing else; the ``T/800`` decks change their step,
        # their hold and their export with it, from section 26's ``T/800`` deck.
        reference = search.deck("sbase_t400").splitlines()
        k = reference.index(".options method=trap interp trtol=0.0625")
        for unit, (steps, solver, change) in search.SETTINGS.items():
            text = search.deck(unit)
            lines = text.splitlines()
            self.assertEqual(lines[k], noise.solver_line(solver))
            self.assertEqual(search.change(unit), change)
            self.assertEqual((noise.source_psd_scale(text), noise.deck_sources(text)), (1.0, ()))
            self.assertEqual(noise._row_excitation(text), (False, False))
            self.assertEqual((search.unit_options()[unit]["steps"], search.steps(unit)), (steps, steps))
            self.assertEqual(int(re.search(r"jit_per_cycle=(\d+)", text)[1]), steps)
            if unit in search.WINDOWS:
                own, count = search.WINDOWS[unit]
                self.assertEqual(search.unit_options()[unit], dict(search.unit_options()[own], t_en=count * base.T_SERIES_S))
                self.assertEqual(search.windows(unit), count)
            else:
                self.assertEqual(search.windows(unit), 1)
                seeded = {"seed_a": noise.settled_seed()} if unit in search.SEEDED else {}
                self.assertEqual(search.unit_options()[unit], dict(recorded if steps == 400 else base.unit_options()["series_t800_det"], solver=solver, **seeded))
        for unit in ("sbase_t400", "sreltol4_t400", "sgear_t400", "straponly_t400", "strtol64_t400", "sreltol5_t400"):
            lines = search.deck(unit).splitlines()
            self.assertEqual([line for i, line in enumerate(lines) if i != k], [line for i, line in enumerate(reference) if i != k])
            self.assertIn("tran 1.0416666666666667e-10 0.00055002 0 ", "\n".join(lines))
        self.assertEqual([search.deck(u).splitlines()[k] for u in ("straponly_t400", "sgear_t400", "sreltol4_t400", "sreltol5_t400", "strtol64_t400")],
                         [".options method=traponly interp trtol=0.0625", ".options method=gear interp trtol=0.0625",
                          ".options method=trap interp trtol=0.0625 reltol=0.0001", ".options method=trap interp trtol=0.0625 reltol=1e-05",
                          ".options method=trap interp trtol=0.015625"])
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 800!r} 0.00055002 0 ", search.deck("sreltol4_t800"))
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 400!r} 0.0011000200000000002 0 ", search.deck("sreltol4_t400_later"))
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 800!r} 0.00165002 0 ", search.deck("sbase_t800_third"))
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 400!r} 0.0011000200000000002 0 ", search.deck("sreltol5_t400_later"))
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 800!r} 0.00220002 0 ", search.deck("sbase_t800_fourth"))
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 800!r} 0.00275002 0 ", search.deck("sbase_t800_fifth"))
        self.assertIn(f"tran {dut.FIXTURES['N'].t_cycle / 800!r} 0.00330002 0 ", search.deck("sbase_t800_sixth"))
        # A unit on the host gets one fleet unit, or half again the recorded
        # cost of the windows it runs where that is longer.
        self.assertEqual([search.local_timeout(u) for u in ("sbase_t400", "sreltol5_t800", "sreltol4_t800_later",
                                                            "sreltol5_t400_later", "sbase_t800_third", "sbase_t800_fourth",
                                                            "sbase_t800_fifth", "sbase_t800_sixth", "sseed_t800_later")],
                         [base.UNIT_S, base.UNIT_S, base.UNIT_S, 4317.0, 3996.0, 5328.0, 6660.0, 7992.0, base.UNIT_S])
        # A ``later`` deck is its own enabled for twice the time: the window
        # after the jitter record's.
        self.assertEqual(search.LATER_TIMES, 2.0)
        self.assertEqual(search.LATER, {"sreltol4_t400": "sreltol4_t400_later", "sbase_t800": "sbase_t800_later",
                                        "sreltol5_t400": "sreltol5_t400_later", "sreltol4_t800": "sreltol4_t800_later",
                                        "sseed_t800": "sseed_t800_later"})
        self.assertEqual(sorted(search.WINDOWS), sorted((*search.LATER.values(), "sbase_t800_third", "sbase_t800_fourth",
                                                         "sbase_t800_fifth", "sbase_t800_sixth")))
        # The units of section 36 are the windowed ones sections 35 and 37 do
        # not hold and the tightest ``T/800`` deck; section 37's are the
        # reference's fourth, fifth and sixth windows, the reference at
        # section 23's seed in its first two and the ``T/800`` deck at
        # ``reltol`` 1e-4 at that seed in its first.
        self.assertEqual(sorted(search.LATER_UNITS),
                         sorted((set(search.WINDOWS) - {"sreltol4_t400_later", "sbase_t800_later", *search.SECTION_37})
                                | {"sreltol5_t800"}))
        self.assertEqual(sorted(search.SECTION_37), sorted((*set(search.WINDOWS) & set(search.SECTION_37), "sseed_t800", "sseed4_t800")))
        self.assertEqual(sorted(search.SEEDED), ["sseed4_t800", "sseed_t800"])
        self.assertEqual(sorted(search.DECKS["T/800, reltol 1e-3, the settled seed"]), ["sseed_t800", "sseed_t800_later"])
        self.assertEqual(sorted(search.DECKS["T/800, reltol 1e-4, the settled seed"]), ["sseed4_t800"])
        for later, (unit, count) in search.WINDOWS.items():
            self.assertEqual(search.unit_options()[later], dict(search.unit_options()[unit], t_en=count * base.T_SERIES_S))
            self.assertEqual(search.SETTINGS[later][:2], search.SETTINGS[unit][:2])
            a, b = search.deck(unit).splitlines(), search.deck(later).splitlines()
            moved = ("VEN ", "tran ", "meas tran", "let ")
            self.assertEqual([line for line in b if not line.startswith(moved)], [line for line in a if not line.startswith(moved)])
        self.assertEqual(sorted(search.JOBS), sorted(search.SETTINGS))
        self.assertTrue(all(len(units) == 1 for units in search.JOBS.values()))
        self.assertEqual(search.CAMPAIGN.build, search.dense.BUILD.with_name("solver"))
        self.assertIs(search.CAMPAIGN.reading, base.reading)

    def test_the_recorded_decks_read_what_the_record_says(self):
        search, base = self.search, self.search.base
        rows = base.recorded(search.RECORD)
        edges = base.recorded(search.EDGE)
        self.assertEqual(sorted(rows), sorted(search.JOBS))
        for unit, row in rows.items():
            self.assertEqual(row["status"], "pass")
            self.assertEqual(row["deck_sha256"], noise.hashlib.sha256(search.deck(unit).encode()).hexdigest()[:16])
            self.assertEqual(edges[unit]["jit_sha256"], row["jit_sha256"])
            self.assertEqual(edges[unit]["kind"], "no source")
            self.assertEqual(edges[unit]["steps"], str(search.steps(unit)))
        # The reference is section 34's record, byte for byte, and so is its
        # next window; ``traponly`` runs the reference's own steps.
        unit, (deck, export, accepted) = "sbase_t400", ("3247b09ee60d390f", "d1261aac429db5b0", "8024331")
        self.assertEqual((rows[unit]["deck_sha256"], rows[unit]["jit_sha256"], rows[unit]["accepted"], rows[unit]["ss_sha256"]),
                         (deck, export, accepted, "c8bb40be13e3b060"))
        self.assertEqual(rows["straponly_t400"]["jit_sha256"], rows["sbase_t400"]["jit_sha256"])
        self.assertEqual(rows["straponly_t400"]["accepted"], rows["sbase_t400"]["accepted"])
        band = lambda unit, name="fundamental", tag="7k": float(edges[unit][f"band_{name}_{tag}_dbc_hz"])
        # At T/400 the deck reads above the candidate's computed -151.4 dBc/Hz
        # in every window but one, whichever tolerance is set.
        for unit in ("sbase_t400", "sreltol4_t400_later", "strtol64_t400", "sgear_t400"):
            self.assertGreater(band(unit), -151.4)
        # Section 34's second window of the reference reads above it too.
        self.assertEqual(float(base.recorded(base.HERE / "amplitude-control-edges-20261224.csv")["lnone_t400"]["band_fundamental_7k_dbc_hz"]),
                         -147.86)
        self.assertLess(band("sreltol4_t400"), -151.4)
        self.assertLess(band("sreltol5_t400"), -151.4)
        # The T/800 deck reads under it in both of its windows.
        for unit in ("sbase_t800", "sbase_t800_later", "sreltol4_t800"):
            self.assertLess(band(unit), -151.4)
        self.assertLess(band("sbase_t800_later", "rising"), -151.4)
        # The reading moves between the windows of one deck, and the mean of
        # the two edges is each edge's own at every setting but Gear's.
        self.assertGreater(abs(band("sreltol4_t400") - band("sreltol4_t400_later")), 15.0)
        self.assertLess(abs(band("sbase_t800") - band("sbase_t800_later")), 8.0)
        # Three records are excepted, by name. ``sreltol5_t800``: its two
        # edges disagree at its very low level (section 36, item 7).
        excepted = "sreltol5_t800"
        # ``sseed_t800_later`` and ``sbase_t800_fifth``: the centre of the
        # pulse reads under its width, the two edges within 3 dB and moving
        # against each other (section 37, item 1). Each exception is held to
        # what its section says of it, so it cannot outlive its reason.
        centres = ("sseed_t800_later", "sbase_t800_fifth")
        for unit in sorted(set(rows) - {excepted, *centres}):
            self.assertLess(abs(band(unit, "rising") - band(unit, "falling")), 7.0, unit)
            self.assertLess(band(unit, "duty"), band(unit), unit)
        self.assertAlmostEqual(band(excepted, "falling") - band(excepted, "rising"), 7.79, delta=0.005)
        self.assertLess(band(excepted, "rising"), band(excepted))
        self.assertLess(band(excepted), band(excepted, "duty"))
        self.assertLess(band(excepted, "duty"), band(excepted, "falling"))
        for name in ("fundamental", "rising", "falling", "duty"):
            self.assertLess(band(excepted, name), -151.4)
        for centre in centres:
            for name in ("fundamental", "rising", "falling", "duty"):
                self.assertLess(band(centre, name), -158.0, (centre, name))
            self.assertLess(abs(band(centre, "rising") - band(centre, "falling")), 3.0, centre)
            self.assertLess(band(centre), band(centre, "rising") - 4.0, centre)
            self.assertLess(band(centre), band(centre, "duty"), centre)
            self.assertLess(band(centre, "duty"), band(centre, "falling"), centre)
        # The line's band does not move with a tolerance or with the scale of
        # the source: it is the step's.
        for unit in ("sbase_t400", "sreltol4_t400", "sreltol5_t400", "strtol64_t400", "sreltol4_t400_later"):
            self.assertLess(abs(band(unit, tag="60k") + 121.0), 0.5)
        for unit in ("sbase_t800", "sreltol4_t800", "sbase_t800_later"):
            self.assertLess(abs(band(unit, tag="60k") + 148.0), 0.7)
        # The period wander of the deck falls with the step and with reltol:
        # the candidate's state does not.
        raw = lambda unit: float(rows[unit]["raw_rms_ps"])
        self.assertLess(raw("sbase_t800"), raw("sbase_t400") / 5.0)
        self.assertLess(raw("sreltol5_t400"), raw("sbase_t400") / 1.5)
        for unit in rows:
            if not search.seeded(unit):
                self.assertLess(abs(float(rows[unit]["irms_ma"]) - 2.7383), 0.0012 if unit != "sgear_t400" else 0.11)
        self.assertEqual([rows[u]["settled"] for u in sorted(rows)], ["False" if u == "sreltol4_t400_later" else "True" for u in sorted(rows)])
        self.assertGreater(float(rows["sgear_t400"]["raw_rms_ps"]), 4.0 * raw("sbase_t400"))

    @staticmethod
    def cells(line: str) -> list[str]:
        return [cell.strip() for cell in line.split("|")[1:-1]]

    def assert_table_quotes(self, section: str, units: tuple[str, ...]) -> None:
        """A table of the record whose rows start with a unit's id in backticks,
        with or without the section it was recorded in, quotes, for every
        unit, the window, the settling row, the mean of the
        two edges in the three lowest bands and the digests the record's tables
        hold, and ``Rest`` what the committed periodogram leaves of the lowest
        band above its three strongest bins (rounded to 0.01 dB)."""
        search, plant = self.search, self.search.plant
        rows, edges = self.base.recorded(search.RECORD), self.base.recorded(search.EDGE)
        with search.SPECTRUM.open(newline="") as handle:
            spectra = list(csv.DictReader(handle))
        level = lambda cell: float(cell.replace("\u2212", "-"))
        for unit in units:
            mine = [row for row in spectra if row["unit"] == unit]
            bins = plant.bins_of(plant.BANDS[0], float(mine[0]["spacing_hz"]))
            powers = sorted((10.0 ** (float(row["fundamental"]) / 10.0) for row in mine[bins]), reverse=True)
            rest = powers[search.LINES:]
            lines = [line for line in section.splitlines() if len(self.cells(line)) == 13
                     and re.fullmatch(rf"`{unit}`( \(section \d+\))?", self.cells(line)[0])]
            self.assertTrue(lines, unit)
            row = rows[unit]
            ppm = float(row["period_change_ppm"])
            for line in lines:
                cells = self.cells(line)
                self.assertEqual(cells[1], f"`{search.change(unit)}`")
                self.assertEqual(cells[2], str(search.windows(unit)))
                self.assertEqual(cells[3], "yes" if row["settled"] == "True" else "**no**")
                self.assertEqual(cells[4], f"\u2212{abs(ppm):.3f}" if ppm < 0.0 else f"+{ppm:.3f}")
                self.assertEqual((cells[5], cells[6], cells[11]), (row["swing_v"], row["raw_rms_ps"], f"{float(row['unit_s']):.0f}"))
                for cell, key in zip((cells[7], cells[9], cells[10]), ("7k", "20k", "60k")):
                    self.assertAlmostEqual(level(cell), float(edges[unit][f"band_fundamental_{key}_dbc_hz"]), delta=1e-9, msg=(unit, key))
                self.assertAlmostEqual(level(cells[8]), 10.0 * math.log10(sum(rest) / len(rest)), delta=0.015, msg=unit)
                self.assertEqual(cells[12], f"`{row['deck_sha256']}` / `{row['jit_sha256']}`")
            # Where the unit's record is on this host, the row is the one
            # ``table`` prints from it.
            if search.BUILD.joinpath(unit, "run", unit, "jit.txt").is_file():
                self.assertEqual([c.strip() for c in search.markdown(unit).split("|")[1:-1]], self.cells(lines[0]), unit)

    def test_the_table_quotes_the_fundamental_rest_of_the_committed_spectra(self):
        search, plant = self.search, self.search.plant
        text = (self.base.HERE / "README.md").read_text()
        section = text[text.index("## 35. "):text.index("## 36. ")]
        with search.SPECTRUM.open(newline="") as handle:
            spectra = list(csv.DictReader(handle))
        shares = []
        for unit in sorted(set(search.JOBS) - set(search.LATER_UNITS) - set(search.SECTION_37)):
            mine = [row for row in spectra if row["unit"] == unit]
            bins = plant.bins_of(plant.BANDS[0], float(mine[0]["spacing_hz"]))
            powers = sorted((10.0 ** (float(row["fundamental"]) / 10.0) for row in mine[bins]), reverse=True)
            rest = powers[search.LINES:]
            line = next(line for line in section.splitlines() if line.startswith(f"| `{unit}` |"))
            # The ninth cell is ``Rest``; the CSV is rounded to 0.01 dB.
            quoted = float(line.split("|")[9].strip().replace("\u2212", "-"))
            self.assertAlmostEqual(quoted, 10.0 * math.log10(sum(rest) / len(rest)), delta=0.015, msg=unit)
            shares.append(100.0 * sum(powers[:search.LINES]) / sum(powers))
        self.assertIn(f"hold {min(shares):.0f} to {max(shares):.0f} % of its power", section)

    def test_the_windows_of_section_36_read_what_the_record_says(self):
        search, base = self.search, self.search.base
        rows, edges = base.recorded(search.RECORD), base.recorded(search.EDGE)
        band = lambda unit, name="fundamental", tag="7k": float(edges[unit][f"band_{name}_{tag}_dbc_hz"])
        raw = lambda unit: float(rows[unit]["raw_rms_ps"])
        with search.SPECTRUM.open(newline="") as handle:
            spectra = [row for row in csv.DictReader(handle) if row["unit"] in (*search.LATER_UNITS, "sreltol5_t400", "sreltol4_t800")]

        def near_ten(unit: str) -> float:
            mine = [row for row in spectra if row["unit"] == unit]
            return float(min(mine, key=lambda row: abs(float(row["offset_hz"]) - 1e4))["fundamental"].replace("\u2212", "-"))

        # The tightest ``T/400`` deck is settled and under the candidate in
        # both of its windows, narrowly in the second, its wander unchanged;
        # at +10 kHz alone the second window reads at the candidate's level.
        for unit in ("sreltol5_t400", "sreltol5_t400_later"):
            self.assertEqual(rows[unit]["settled"], "True")
            self.assertLess(band(unit), -151.4)
        self.assertGreater(band("sreltol5_t400_later"), -153.4)
        self.assertGreater(abs(band("sreltol5_t400") - band("sreltol5_t400_later")), 8.0)
        self.assertLess(abs(raw("sreltol5_t400_later") / raw("sreltol5_t400") - 1.0), 0.03)
        self.assertLess(near_ten("sreltol5_t400"), -170.0)
        self.assertGreater(near_ten("sreltol5_t400_later"), -151.4)
        # The two edges read together in every new window but come apart by
        # 7.8 dB in the one window of ``sreltol5_t800``, at -170 dBc/Hz.
        for unit in search.LATER_UNITS:
            self.assertLess(abs(band(unit, "rising") - band(unit, "falling")), 8.0)
        for unit in ("sreltol5_t400", "sreltol5_t400_later"):
            self.assertLess(band(unit, "duty"), band(unit) - 7.0)
        # The ``T/800`` reference's reading rises window over window and its
        # wander with it: the third window is under the candidate by under 2 dB
        # in the band and by over 1 dB in the bin at +10 kHz.
        reference = ("sbase_t800", "sbase_t800_later", "sbase_t800_third")
        self.assertEqual([band(unit) for unit in reference], sorted(band(unit) for unit in reference))
        self.assertEqual([raw(unit) for unit in reference], sorted(raw(unit) for unit in reference))
        self.assertLess(band("sbase_t800_third"), -151.4)
        self.assertGreater(band("sbase_t800_third"), -154.0)
        self.assertLess(near_ten("sbase_t800_third"), -151.4)
        self.assertGreater(near_ten("sbase_t800_third"), -153.6)
        # ``reltol`` holds the margin at ``T/800``: every window of the two
        # tighter decks is more than 15 dB under the candidate.
        for unit in ("sreltol4_t800", "sreltol4_t800_later", "sreltol5_t800"):
            self.assertLess(band(unit), -166.0)
            self.assertLess(near_ten(unit), -170.0)
        # A deck's reading is the power mean of its windows'.
        decks = {row["deck"]: row for row in search.deck_rows()}
        self.assertEqual(list(decks), list(search.DECKS))
        self.assertEqual([row["windows"] for row in decks.values()], [1, 2, 2, 6, 2, 1, 2, 1])
        for row in decks.values():
            mean, error = search.plant.power_mean(row["levels_dbc_hz"])
            self.assertAlmostEqual(row["mean_dbc_hz"], mean, delta=1e-9)
            self.assertAlmostEqual(row["scatter_db"], error, delta=1e-9)
        self.assertAlmostEqual(decks["T/400, reltol 1e-5"]["mean_dbc_hz"], -155.49, delta=0.006)
        self.assertAlmostEqual(decks["T/800, reltol 1e-4"]["mean_dbc_hz"], -173.25, delta=0.006)
        # Over the three windows section 36 recorded of the ``T/800``
        # reference, which section 37 extends to six.
        third = decks["T/800, reltol 1e-3"]
        self.assertEqual(third["units"][:3], list(search.REFERENCE))
        mean, error = search.plant.power_mean(third["levels_dbc_hz"][:3])
        self.assertEqual((round(mean, 2), round(error, 2)), (-156.21, 2.97))
        # The line stands within a bin of the beat of the carrier with the step
        # in every new record, at the level of its step and of no tolerance.
        for unit in search.LATER_UNITS:
            self.assertLess(abs(float(edges[unit]["line_rising_hz"]) - float(edges[unit]["beat_hz"])), 1500.0)
            self.assertLess(abs(float(edges[unit]["line_falling_hz"]) - float(edges[unit]["line_rising_hz"])), 1.0)
            low, high = ((-121.3, -120.7), (-118.2, -117.7)) if search.steps(unit) == 800 else ((-105.1, -104.6), (-101.6, -101.2))
            self.assertTrue(low[0] <= float(edges[unit]["line_rising_dbc_hz"]) <= high[0], unit)
            self.assertTrue(low[1] <= float(edges[unit]["line_falling_dbc_hz"]) <= high[1])

    def test_the_record_names_the_search(self):
        text = (self.base.HERE / "README.md").read_text()
        self.assertIn("## 35. ", text)
        self.assertIn("## 36. ", text)
        for unit in self.search.JOBS:
            self.assertIn(f"`{unit}`", text)

    def bin_at(self, unit: str, offset: float = 1e4) -> float:
        """The level of the committed bin nearest ``offset`` in the mean of a
        record's two edges."""
        with self.search.SPECTRUM.open(newline="") as handle:
            mine = [row for row in csv.DictReader(handle) if row["unit"] == unit]
        nearest = min(mine, key=lambda row: abs(float(row["offset_hz"]) - offset))
        return float(nearest["fundamental"].replace("\u2212", "-"))

    def test_the_later_windows_and_the_other_seed_read_what_the_record_says(self):
        search, base = self.search, self.search.base
        rows, edges = base.recorded(search.RECORD), base.recorded(search.EDGE)
        band = lambda unit, name="fundamental", tag="7k": float(edges[unit][f"band_{name}_{tag}_dbc_hz"])
        raw = lambda unit: float(rows[unit]["raw_rms_ps"])
        departure = lambda unit: search.red(unit)["wander_ps"]
        carrier = lambda unit: float(edges[unit]["carrier_hz"])
        reference = search.DECKS["T/800, reltol 1e-3"]
        # A seeded deck is its setting's deck with another inductor current and
        # nothing else, in every window it runs.
        for own, other in (("sbase_t800", "sseed_t800"), ("sbase_t800_later", "sseed_t800_later"), ("sreltol4_t800", "sseed4_t800")):
            a, b = search.deck(own).splitlines(), search.deck(other).splitlines()
            self.assertEqual(len(a), len(b))
            self.assertEqual([x.split()[0] for x, y in zip(a, b) if x != y], ["*", "Lm"])
            self.assertIn(f"Lm xin n1 {dut.FIXTURES['N'].l_m!r} ic={noise.settled_seed()!r}", search.deck(other))
            self.assertEqual(search.windows(other), search.windows(own))
        self.assertTrue(all(search.seeded(u) for u in ("sseed_t800", "sseed_t800_later", "sseed4_t800")))
        self.assertFalse(any(search.seeded(u) for u in reference))
        self.assertEqual(reference, (*search.REFERENCE, "sbase_t800_fourth", "sbase_t800_fifth", "sbase_t800_sixth"))
        self.assertEqual([search.windows(u) for u in reference], [1, 2, 3, 4, 5, 6])
        self.assertEqual(sorted(search.SECTION_37), sorted((*reference[3:], "sseed_t800", "sseed_t800_later", "sseed4_t800")))
        # The reference's six windows are settled and read under the candidate's
        # computed -151.4 dBc/Hz in the band and in the bin at +10 kHz. The
        # reading does not rise over the run: it moves, the third window the
        # nearest to the candidate, the fifth the farthest, and the sixth back
        # within 0.2 dB of the second.
        levels = [band(unit) for unit in reference]
        self.assertEqual([rows[unit]["settled"] for unit in reference], ["True"] * 6)
        self.assertEqual(levels, [-163.55, -156.24, -153.61, -165.09, -166.30, -156.05])
        self.assertEqual([self.bin_at(unit) for unit in reference], [-163.09, -166.75, -152.61, -168.28, -163.17, -166.89])
        self.assertTrue(all(x < -151.4 for x in levels))
        self.assertEqual((levels.index(max(levels)), levels.index(min(levels))), (2, 4))
        self.assertLess(max(levels[3:]), levels[2])
        self.assertEqual(sorted(levels[:3]), levels[:3])
        self.assertAlmostEqual(levels[5] - levels[1], 0.19, delta=0.006)
        self.assertAlmostEqual(-151.4 - levels[2], 2.21, delta=0.006)
        self.assertAlmostEqual(-151.4 - levels[4], 14.90, delta=0.006)
        # Its red departure under 6 kHz is small, falls from the second window to the fifth as its swing
        # settles, and is the run's largest in the sixth, where the swing moves 1 ppm.
        departures = [departure(unit) for unit in reference]
        self.assertEqual([round(x, 4) for x in departures], [0.0600, 0.0851, 0.0404, 0.0216, 0.0147, 0.1345])
        self.assertEqual((departures.index(min(departures)), departures.index(max(departures))), (4, 5))
        self.assertEqual(departures[1:5], sorted(departures[1:5], reverse=True))
        self.assertGreater(departures[1], departures[0])
        # The third window departs less than the second under 6 kHz and reads above it in the band: the
        # departure's spectrum is not one shape from window to window.
        self.assertGreater(band(reference[2]), band(reference[1]))
        swings = [float(rows[unit]["swing_v"]) for unit in reference]
        self.assertEqual(swings, [4.632130, 4.632669, 4.632781, 4.632798, 4.632805, 4.632802])
        steps = [1e6 * (b - a) / a for a, b in zip(swings, swings[1:])]
        self.assertEqual(steps, sorted(steps, reverse=True))
        self.assertTrue(all(abs(x - swings[-1]) / x < 5e-6 for x in swings[2:]))
        self.assertTrue(all(abs(x - swings[-1]) / x < 2e-6 for x in swings[3:]))
        # The other start reads at the candidate's level in its first window at either tolerance, with the
        # line and the adjacent periods of its twin and a red departure many times its twin's.
        for own, other, factor in (("sbase_t800", "sseed_t800", 13.0), ("sreltol4_t800", "sseed4_t800", 9.0)):
            self.assertTrue(-153.0 < band(other) < -150.0, other)
            self.assertGreater(band(other) - band(own), 13.0)
            self.assertGreater(departure(other), factor * departure(own))
            self.assertLess(abs(raw(other) / raw(own) - 1.0), 0.15)
            for key in ("line_rising_dbc_hz", "line_falling_dbc_hz"):
                self.assertLess(abs(float(edges[other][key]) - float(edges[own][key])), 0.35)
            self.assertLess(abs(float(edges[other]["line_rising_hz"]) - float(edges[own]["beat_hz"])), 1500.0)
            self.assertEqual(rows[other]["settled"], "True")
        self.assertEqual(band("sseed_t800"), -150.40)
        self.assertEqual(band("sseed4_t800"), -152.42)
        self.assertLess(band("sseed_t800_later"), band("sbase_t800_later") - 9.0)
        self.assertLess(abs(raw("sseed_t800_later") / raw("sbase_t800_later") - 1.0), 0.15)
        # It follows the amplitude: the seeded deck is 0.26 % under the limit cycle at the end of its first
        # window and 0.05 % at the end of its second, and its carrier is 1.3 and 0.2 Hz over its twin's.
        for unit, twin, share, hz in (("sseed_t800", "sbase_t800", 0.0026, 1.3), ("sseed_t800_later", "sbase_t800_later", 0.0005, 0.2)):
            self.assertAlmostEqual(1.0 - float(rows[unit]["swing_v"]) / float(rows[twin]["swing_v"]), share, delta=0.0003)
            self.assertAlmostEqual(carrier(unit) - carrier(twin), hz, delta=0.06)
        self.assertAlmostEqual(carrier("sseed4_t800") - carrier("sreltol4_t800"), 1.2, delta=0.06)
        self.assertAlmostEqual(1.0 - float(rows["sseed4_t800"]["swing_v"]) / float(rows["sreltol4_t800"]["swing_v"]), 0.0026, delta=0.0003)
        # What each window takes: a window's points are the difference of two consecutive runs' counts, and
        # the step pattern changes by a percent from window to window in neither direction.
        taken = search.window_points(reference)
        self.assertEqual([unit for unit, _, _ in taken], list(reference))
        self.assertEqual(taken[-1][1], int(rows[reference[-1]]["accepted"]) - int(rows[reference[-2]]["accepted"]))
        self.assertEqual(taken[0], (reference[0], int(rows[reference[0]]["accepted"]), int(rows[reference[0]]["rejected"])))
        totals = [(a + r) / 1e6 for _, a, r in taken]
        self.assertEqual([round(x, 3) for x in totals], [13.659, 13.605, 13.507, 13.577, 13.614, 13.412])
        self.assertLess(max(totals) / min(totals), 1.02)
        self.assertGreater(totals[3], totals[2])
        self.assertEqual(sorted(totals)[:2], [totals[5], totals[2]])
        self.assertLess(abs(sum(a + r for _, a, r in search.window_points(search.DECKS["T/800, reltol 1e-3, the settled seed"])) / 1e6 - 27.349), 0.002)
        # A deck's reading is the power mean of its windows: the reference's over six, and over the three
        # section 36 recorded.
        decks = {row["deck"]: row for row in search.deck_rows()}
        self.assertEqual([row["windows"] for row in decks.values()], [1, 2, 2, 6, 2, 1, 2, 1])
        self.assertEqual(decks["T/800, reltol 1e-3"]["levels_dbc_hz"], levels)
        mean, error = search.plant.power_mean(levels)
        self.assertAlmostEqual(decks["T/800, reltol 1e-3"]["mean_dbc_hz"], mean, delta=1e-9)
        self.assertAlmostEqual(decks["T/800, reltol 1e-3"]["scatter_db"], error, delta=1e-9)
        self.assertEqual((round(mean, 2), round(error, 2)), (-157.70, 2.23))
        self.assertEqual(decks["T/800, reltol 1e-4, the settled seed"]["levels_dbc_hz"], [band("sseed4_t800")])

    def test_the_departure_inverts_the_harness_periodogram(self):
        # A clock with a known white scatter, taken to dBc/Hz bins as the
        # record's are and back, keeps its RMS.
        search, plant = self.search, self.search.plant
        draw, period, sigma = random.Random(94), 1.0 / 32768.0, 1e-12
        times = [i * period + draw.gauss(0.0, sigma) for i in range(10000)]
        spacing, powers, _ = plant.band_powers(times)
        levels = [search.decibels(power, period) for power in powers]
        self.assertAlmostEqual(search.departure_ps(levels, spacing, 1.0 / period), 1.0, delta=0.03)

    def test_the_tables_of_section_37_quote_their_records(self):
        search = self.search
        text = (self.base.HERE / "README.md").read_text()
        self.assertIn("## 37. ", text)
        for unit in self.search.SECTION_37:
            self.assertIn(f"`{unit}`", text)
        section = text[text.index("## 37. "):]
        quoted = (*search.SECTION_37, *search.REFERENCE, "sreltol4_t800")
        self.assert_table_quotes(section, quoted)
        # The table of red content quotes ``red`` of the same records: the departure under 6 kHz, the four
        # lowest bins of the lowest band, the band and the share of its three strongest bins.
        for unit in quoted:
            row = search.red(unit)
            (line,) = [line for line in section.splitlines() if len(self.cells(line)) == 9 and self.cells(line)[0] == f"`{unit}`"]
            cells = self.cells(line)
            self.assertEqual(cells[1], str(row["window"]))
            self.assertEqual(cells[2], f"{row['wander_ps']:.4f}")
            self.assertEqual(cells[3:7], [f"{value:.2f}".replace("-", "\u2212") for _, value in row["bins"]])
            self.assertEqual(cells[7], f"{row['band_dbc_hz']:.2f}".replace("-", "\u2212"))
            self.assertEqual(cells[8], f"{100 * row['share']:.0f} %")

    def test_a_missing_table_is_written_with_its_header_and_a_held_one_keeps_one(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "table.csv"
            self.search.appended(path, ["unit,x", "a,1"])
            self.assertEqual(path.read_text(), "unit,x\na,1\n")
            self.search.appended(path, ["unit,x", "b,2"])
            self.assertEqual(path.read_text(), "unit,x\na,1\nb,2\n")

    def test_the_table_of_section_36_quotes_its_records(self):
        text = (self.base.HERE / "README.md").read_text()
        self.assert_table_quotes(text[text.index("## 36. "):], self.search.LATER_UNITS)
        # The unit of section 35 the second window follows is in that table
        # too, with the row section 35 printed.
        self.assert_table_quotes(text[text.index("## 36. "):], ("sreltol5_t400",))

    def test_the_cost_table_quotes_the_points_of_each_setting(self):
        search = self.search
        text = (self.base.HERE / "README.md").read_text()
        section = text[text.index("## 36. "):]
        costs = search.phase_costs()
        self.assertEqual(sorted(costs), sorted(set(search.JOBS) - set(search.WINDOWS) - set(search.SEEDED)))
        for unit, (per_ms, seconds) in costs.items():
            (line,) = [line for line in section.splitlines() if line.startswith(f"| `{unit}` |") and len(self.cells(line)) == 6]
            cells = self.cells(line)
            self.assertEqual(cells[2], f"{per_ms / 1e6:.1f}", unit)
            self.assertTrue(cells[3].startswith(f"{seconds:,.0f}"), (unit, cells[3]))
            self.assertEqual(cells[4], f"{seconds / search.CEILING_S:.2f}", unit)
        # The model is the recorded cost of the eight ``T/400`` phase records
        # of section 28, and the reference is the one setting under the ceiling.
        self.assertTrue(5770.0 <= costs["sbase_t400"][1] <= 6225.0)
        under = [unit for unit, (_, seconds) in costs.items() if seconds <= search.CEILING_S]
        self.assertEqual(under, ["sbase_t400", "straponly_t400"])


class DraftPlant(unittest.TestCase):
    """The draft's planted control on the candidate at the row's length: the
    noise record's section 39."""

    @staticmethod
    def recorded(path):
        with path.open() as handle:
            return {row["unit"]: row for row in csv.DictReader(handle)}

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("draft_plant", directory / "draft_plant.py")
            cls.draft = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.draft)
        cls.plant, cls.base = cls.draft.plant, cls.draft.base
        cls.fixture = dut.FIXTURES["N"]
        cls.i_peak = math.sqrt(2.0) * cls.plant.sustaining.IRMS_A
        cls.level = 0.5 * dut.NOMINAL.vdd

    def source(self, shift: int) -> noise.Plant:
        return noise.Plant(self.plant.series_psd(self.draft.LEVEL), self.plant.STREAM, shift)

    def test_the_clock_carries_the_plant_s_edges(self):
        draft = self.draft
        carrier, per, cycles = 1.0 / self.fixture.t_cycle, 400, 200
        t = [k / (carrier * per) for k in range(cycles * per)]
        source = self.source(7)
        clock = draft.planted_clock(t, source, carrier, self.i_peak, self.level)
        self.assertEqual(len(clock), len(t))
        self.assertAlmostEqual(min(clock), self.level - 1.0, places=9)
        self.assertAlmostEqual(max(clock), self.level + 1.0, places=9)
        found = noise.crossings(t, clock, self.level, rising=True)
        ideal = [k / carrier for k in range(1, cycles)]
        moved = [a + b for a, b in zip(ideal, self.plant.planted_times(source, draft.HOLD, ideal[0], ideal, carrier, self.i_peak))]
        self.assertEqual(len(found), len(ideal))
        self.assertLess(max(abs(a - b) for a, b in zip(found, moved)), 1e-13)
        # The clock's frequency noise is the closed form's: a held sequence of RMS ``hz`` in Hz carries
        # ``2 hz^2 NT`` of one-sided PSD, and the phase noise of a 1/f^2 spectrum is that over the offset's square.
        hz = noise.trnoise_na(source.psd, draft.HOLD) / (2.0 * math.sqrt(2.0) * math.pi * self.fixture.l_m * self.i_peak)
        for offset in (1.0, noise.OFFSET, 1e6):
            self.assertAlmostEqual(noise.planted_phase_psd(source.psd, offset, self.fixture, self.i_peak) * offset ** 2
                                   / (2.0 * hz ** 2 * draft.HOLD), 1.0, places=12)

    def test_the_row_s_estimator_reads_the_plant_s_level_on_its_own_clock(self):
        draft = self.draft
        # The plant's phase noise is its frequency noise over the carrier's square, and does not depend on the
        # carrier: a 1 MHz clock with ten samples per cycle carries the 24 MHz plant's -120 dBc/Hz and costs a
        # hundredth of the samples. One record is one spectrum of the row's ENBW.
        carrier, per = 1e6, 10
        t = [k / (carrier * per) for k in range(int(math.ceil(draft.base.T_PHASE_S * carrier * per)))]
        levels, expected = [], []
        for r in range(1, 9):
            source = self.source(r * 5_000_003)
            result = noise.phase_noise(t, draft.planted_clock(t, source, carrier, self.i_peak, self.level), self.level)
            self.assertEqual((result["spectra"], result["qualified"]), (1, False))
            self.assertAlmostEqual(result["enbw_hz"], 993.38, places=2)
            self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"], enabled=True), "incomplete")
            self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], True, enabled=True), "fail")
            levels.append(result["l_dbc_hz"])
            expected.append(draft.planted_row(t, source, carrier, self.i_peak, self.level))
        self.assertEqual(levels, expected)
        closed = 10 * math.log10(noise.planted_phase_psd(self.source(1).psd, noise.OFFSET, self.fixture, self.i_peak) / 2.0)
        pooled = 10 * math.log10(sum(10 ** (x / 10) for x in levels) / len(levels))
        self.assertAlmostEqual(closed, -120.0, delta=0.01)
        self.assertAlmostEqual(pooled, -118.34, delta=0.05)
        self.assertLessEqual(abs(pooled - closed), 3.0)

    def test_the_planted_decks_are_the_phase_deck_at_the_row_s_length(self):
        draft, base = self.draft, self.base
        self.assertEqual((draft.STEPS, draft.HOLD, draft.LEVEL, draft.REALIZATIONS), (400, base.HOLD_S[400], -120.0, range(1, 6)))
        self.assertEqual(list(draft.JOBS), ["draft-400-a", "draft-400-b"])
        self.assertEqual(tuple(draft.JOBS.values()), (("phase_plant_m120_r01", "phase_plant_m120_r02", "phase_plant_m120_r03"),
                                                     ("phase_plant_m120_r04", "phase_plant_m120_r05", draft.DET_UNIT)))
        self.assertEqual(draft.DET_UNIT, "phase_plant_det")
        recorded = base.unit_options()
        for unit, options in draft.unit_options().items():
            self.assertEqual((options["steps"], options["hold"], options["t_en"], options["jit_cycles"], options["solver"],
                              options.get("dense", False)),
                             (400, base.HOLD_S[400], base.T_PHASE_S, base.PHASE_CYCLES, {"trtol": draft.dense.TRTOL}, unit != draft.DET_UNIT))
            deck = draft.deck(unit)
            lines = deck.splitlines()
            header = lines[1]
            self.assertEqual(noise.deck_sources(deck), ())
            self.assertIn(" jitter_filter=digital", header)
            self.assertIn(" jit_per_cycle=400", header)
            self.assertIn(f"tran {self.fixture.t_cycle / 400!r} {base.T_PHASE_S + 2 * dut.T_RAMP!r} 0 {self.fixture.t_cycle / 400!r} uic", lines)
            # The export is the row's record: the last PHASE_CYCLES periods before EN falls, on the step's own grid.
            n_en = round(base.T_PHASE_S / (self.fixture.t_cycle / 400))
            self.assertIn(f"let clkj = v(clk)[{n_en - base.PHASE_CYCLES * 400},{n_en}]", lines)
            if unit == draft.DET_UNIT:
                self.assertEqual(options, dict(recorded["phase_t200_det"], steps=400, hold=base.HOLD_S[400], solver={"trtol": draft.dense.TRTOL}))
                self.assertIn("nt=None", header)
                self.assertNotIn("plant_psd", header)
                self.assertFalse(any(line.startswith(("Bnrm", "Bplant")) for line in lines))
                continue
            r = int(unit[-2:])
            shift = r * noise.REALIZATION_STRIDE
            plant = options["plant"]
            self.assertEqual((plant.psd, plant.stream, plant.shift), (self.plant.series_psd(-120.0), self.plant.STREAM, shift))
            self.assertEqual(options, dict(recorded["phase_t200_det"], steps=400, hold=base.HOLD_S[400], solver={"trtol": draft.dense.TRTOL},
                                           sources="crystal", shift=shift, dense=True, plant=plant))
            self.assertIn(f"nt={base.HOLD_S[400]!r} source=held jitter_filter=digital", header)
            self.assertIn(f" jit_per_cycle=400 source_shift={shift} plant_psd={plant.psd!r} plant_stream={self.plant.STREAM} plant_shift={shift}", header)
            crystals = [line for line in lines if line.startswith("Bnrm ")]
            self.assertEqual(len(crystals), 1)
            self.assertIn(f"+{shift})*3)*99990001", crystals[0])
            sown = [line for line in lines if line.startswith("Bplant ")]
            self.assertEqual(len(sown), 1)
            self.assertIn(f"+{shift})*4)*160481183", sown[0])
            # The draft's plant: S_phi = 2e-12 rad^2/Hz at +10 kHz, the ``-120`` of the row check.
            self.assertAlmostEqual(noise.planted_phase_psd(plant.psd, noise.OFFSET, self.fixture, math.sqrt(2.0) * self.plant.sustaining.IRMS_A),
                                   2e-12, delta=1e-20)
        self.assertEqual(draft.plant_of(draft.DET_UNIT), None)
        self.assertEqual(draft.plant_of("phase_plant_m120_r03"), draft.unit_options()["phase_plant_m120_r03"]["plant"])

    def test_the_pools_take_the_simlong_profile(self):
        draft, base = self.draft, self.base
        self.assertEqual(draft.CAMPAIGN.long, tuple(draft.POOLS))
        self.assertEqual(draft.CAMPAIGN.build, draft.dense.BUILD.with_name("draft"))
        self.assertIs(draft.CAMPAIGN.reading, draft.reading)
        self.assertEqual(draft.FIELDS, (*self.plant.FIELDS, *draft.ROW))
        self.assertLessEqual(base.LONG_UNIT_S + noise.KLT_RESERVE_S, base.LONG_JOB_S)
        self.assertLessEqual(base.LONG_JOB_S, noise.KLT_PROFILE_JOB_S["simlong"])
        # The planted jitter record of section 33 ran 553 to 695 s for 0.55 ms on this host; the row's length
        # is 3.36 times that, and the fleet's slowest instance type about twice as slow: under the unit bound.
        seconds = [float(row["unit_s"]) for row in self.recorded(self.plant.RECORD).values()]
        self.assertTrue(max(seconds) * draft.base.T_PHASE_S / draft.base.T_SERIES_S * 2.0 < base.LONG_UNIT_S)
        for unit in (*draft.unit_options(),):
            self.assertEqual(draft.job_of(unit), "draft-400-a" if unit in draft.JOBS["draft-400-a"] else "draft-400-b")
        # Every unit came back inside the bound: the six records took 1906 to 2097 s on an m6i.4xlarge.
        seconds = [float(row["unit_s"]) for row in self.recorded(draft.RECORD).values()]
        self.assertEqual((len(seconds), min(seconds), max(seconds)), (6, 1905.905, 2096.723))
        self.assertLess(max(seconds), base.LONG_UNIT_S)

    @classmethod
    def section(cls) -> str:
        text = (cls.base.HERE / "README.md").read_text()
        text = text[text.index("\n## 39. "):]
        return text[:text.index("\n## 40. ") if "\n## 40. " in text else None].replace("\u2212", "-")

    def test_the_record_table_is_bound_to_the_committed_rows(self):
        draft = self.draft
        rows = self.recorded(draft.RECORD)
        self.assertEqual(list(rows), [*(draft.phase_unit(r) for r in range(1, 6)), draft.DET_UNIT])
        text = self.section()
        for unit, row in rows.items():
            self.assertEqual(row["status"], "pass")
            accepted, rejected = (f"{int(row[key]):,}" for key in ("accepted", "rejected"))
            cells = (f"`{unit}`", f"{float(row['unit_s']):.0f}", "yes", f"{float(row['period_change_ppm']):+.3f}", row["swing_v"], row["irms_ma"],
                     f"{row['raw_rms_ps']} / {row['filtered_rms_ps']}", f"{accepted} / {rejected}",
                     f"`{row['deck_sha256']}` / `{row['jit_sha256']}` / `{row['ss_sha256']}`")
            line = f"| {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} | {cells[4]} | {cells[5]} | {cells[6]} | {cells[7]} | {cells[8]} |"
            self.assertTrue(line in text.splitlines(), line)
            # Settled at one operating point, each with one spectrum of the row's ENBW.
            self.assertEqual(row["settled"], "True")
            self.assertLess(abs(float(row["period_change_ppm"])), 1.0)
            self.assertEqual((row["spectra"], row["enbw_hz"]), ("1", "986.842"))
            self.assertEqual(draft.noise.deck_sources(draft.deck(unit)), ())

    def test_the_row_s_estimator_reads_the_plant_and_the_limit_rejects_it(self):
        draft = self.draft
        rows = self.recorded(draft.RECORD)
        text = self.section()
        planted = [rows[draft.phase_unit(r)] for r in range(1, 6)]
        for r, row in enumerate(planted, 1):
            sign = row["row_minus_baseband_db"].replace("-", "\u2212")
            line = (f"| {r} | {row['carrier_hz']} | {row['row_dbc_hz'] if False else row['l_dbc_hz']} | {row['baseband_dbc_hz']} | {sign} | "
                    f"{row['nominal_dbc_hz']} | {row['row_minus_nominal_db'].replace('-', '\u2212')} | yes |").replace("\u2212", "-")
            self.assertTrue(line in text.splitlines(), line)
            self.assertEqual(row["limit_rejects"], "True")
            # The draft's plant fails the row's check in every record: the level stands over the limit.
            self.assertEqual(noise.check_phase_noise(float(row["l_dbc_hz"]), True, enabled=True), "fail")
            self.assertGreater(float(row["l_dbc_hz"]), noise.L_LIMIT)
            # The baseband samples through the same estimator are another realization of the level: under the record
            # in every record but the fifth, where they stand at it.
            self.assertAlmostEqual(float(row["row_dbc_hz"]), float(row["l_dbc_hz"]), places=2)
            self.assertAlmostEqual(float(row["row_minus_baseband_db"]), float(row["row_dbc_hz"]) - float(row["baseband_dbc_hz"]), places=2)
            self.assertAlmostEqual(float(row["row_minus_nominal_db"]), float(row["row_dbc_hz"]) - float(row["nominal_dbc_hz"]), places=2)
        records = [{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(r["enbw_hz"]), "spectra": 1,
                    **{key: float(r[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")}} for r in planted]
        pooled = noise.phase_ensemble(records)
        self.assertEqual((pooled["records"], pooled["spectra"], pooled["qualified"]), (5, 5, False))
        self.assertIn(f"**-{abs(pooled['l_dbc_hz']):.2f} ± {pooled['standard_error_db']:.2f} dBc/Hz**", text)
        self.assertAlmostEqual(10 * math.log10(pooled["s_phi"] / 2.0) - pooled["l_dbc_hz"], 0.0, places=9)
        self.assertAlmostEqual(pooled["l_dbc_hz"] + 120.0, 3.72, places=2)
        # The mean of the per-record differences from the plant, and from the baseband samples, with the scatter of the five.
        for key, quoted in (("row_minus_nominal_db", "+2.28 ± 1.89"), ("row_minus_baseband_db", "+6.94 ± 2.52")):
            differences = [float(r[key]) for r in planted]
            mean, error = sum(differences) / 5, draft.plant.power_mean(differences)[1]
            self.assertIn(quoted, text, key)
            self.assertAlmostEqual((round(mean, 2), round(error, 2)), tuple(float(x) for x in quoted.replace("+", "").split(" ± ")), places=2)
        # Five spectra of two degrees of freedom scatter from 0.33 to 2.05 of a level, -4.9 to +3.1 dB.
        self.assertIn("0.33 to 2.05 of the level, -4.9 to +3.1 dB", text)
        # The candidate with no source reads 15 dB under the plant in the row's bin and the band.
        bare = rows[draft.DET_UNIT]
        self.assertEqual(bare["l_dbc_hz"], "-141.6549")
        self.assertAlmostEqual(draft.plant.power_mean([float(r["l_dbc_hz"]) for r in planted])[0] - float(bare["l_dbc_hz"]), 25.4, places=1)

    def test_the_first_segment_and_the_bands_read_the_plant_within_the_tolerance(self):
        draft, plant = self.draft, self.plant
        rows, text = self.recorded(draft.RECORD), self.section()
        tags = ("10k", "30k", "100k", "1000k")
        planted = [rows[draft.phase_unit(r)] for r in range(1, 6)]
        for row in (*planted, rows[draft.DET_UNIT]):
            four = lambda prefix: " / ".join(row[f"{prefix}_{tag}_dbc_hz"].replace("-", "\u2212") for tag in tags).replace("\u2212", "-")  # noqa: E731
            cells = [f"`{row['unit']}`", four("nominal") if row["unit"] != draft.DET_UNIT else "", four("phase"), four("rising"), four("duty")]
            line = ("| " + " | ".join(cells) + " |").replace("|  |", "| |")
            self.assertTrue(line in text.splitlines(), line)
        pooled_cells = lambda prefix: " / ".join(  # noqa: E731
            f"{mean:.2f} ± {error:.2f}" for mean, error in (draft.plant.power_mean([float(r[f"{prefix}_{tag}_dbc_hz"]) for r in planted]) for tag in tags)).replace("--", "-−")
        self.assertTrue(("| pooled, the five | | " + pooled_cells("phase") + " | " + pooled_cells("rising") + " | " + pooled_cells("duty") + " |") in text.splitlines())
        less = {}
        for key in ("phase", "rising"):
            cells = []
            for tag in tags:
                differences = [float(r[f"{key}_{tag}_dbc_hz"]) - float(r[f"nominal_{tag}_dbc_hz"]) for r in planted]
                mean = sum(differences) / 5
                # Within the tolerance of section 13 at the three offsets below the line; at +1 MHz within two standard errors.
                self.assertLess(abs(mean), plant.TOLERANCE_DB if tag != "1000k" else 2 * draft.plant.power_mean(differences)[1], (key, tag))
                cells.append(f"{mean:+.2f} ± {draft.plant.power_mean(differences)[1]:.2f}")
            less[key] = " / ".join(cells)
        line = f"| pooled less nominal | | {less['phase']} | {less['rising']} | |"
        self.assertTrue(line in text.splitlines(), line)
        # The bands: the mean of the two edges against the closed form over twenty segments.
        bands = draft.band_rows()
        band_of = lambda tag: next(band for band in plant.BANDS if band[0] == tag)  # noqa: E731
        self.assertEqual((len(bands), sum(r["segments"] for r in bands.values())), (6, 24))
        for tag, _, _ in plant.BANDS:
            found = [bands[u] for u in bands if u in draft.PLANTED]
            cells = [{"7k": "7 to 20 kHz", "20k": "20 to 60 kHz", "60k": "60 to 200 kHz", "200k": "200 to 600 kHz", "600k": "600 kHz to 1.8 MHz"}[tag]]
            cells += [f"{mean:.2f} ± {error:.2f}" for key in ("rising", "falling", "fundamental", "duty")
                                 for mean, error in (draft.plant.power_mean([r[f"{key}_{tag}"] for r in found]),)]
            nominal = found[0][f"nominal_{tag}"]
            cells.append(f"{nominal:.2f}")
            differences = [r[f"fundamental_{tag}_minus_nominal"] for r in found]
            mean = sum(differences) / 5
            cell = f"{mean:+.2f} ± {draft.plant.power_mean(differences)[1]:.2f}"
            cells.append(f"**{cell}**" if tag in ("7k", "20k") else cell)
            cells.append(", ".join(f"{d:+.2f}" for d in differences))
            line = "| " + " | ".join(cells) + " |"
            self.assertTrue(line in text.splitlines(), line)
            self.assertEqual(abs(mean) <= plant.TOLERANCE_DB, tag in ("7k", "20k"), tag)
            # The nominal band level is the closed form over the band's bins, and the records share one to a hundredth of a decibel.
            for r in range(1, 6):
                unit = draft.phase_unit(r)
                self.assertAlmostEqual(bands[unit][f"nominal_{tag}"], nominal, places=1)
                self.assertAlmostEqual(bands[unit][f"fundamental_{tag}_minus_nominal"], bands[unit][f"fundamental_{tag}"] - bands[unit][f"nominal_{tag}"], places=9)
                self.assertAlmostEqual(bands[unit][f"nominal_{tag}"], draft.nominal_band(draft.plant_of(unit), 1e-3 * float(rows[unit]["irms_ma"]),
                                                                                           1.0 / float(rows[unit]["carrier_hz"]), band_of(tag)), places=3)
        # In the row's band the closed form is 1.46 dB under the +10 kHz level of a 1/f^2 spectrum, and the plant stands 15 dB over the deck.
        first = bands[draft.phase_unit(1)]
        self.assertAlmostEqual(first["nominal_7k"], -121.18, places=2)
        self.assertAlmostEqual(first["nominal_7k"] - bands[draft.DET_UNIT]["fundamental_7k"], 15.41, places=2)
        for tag, added, read in (("60k", 19.52, 19.47), ("200k", 3.54, 4.15), ("600k", 2.47, 2.67)):
            together = plant.additive(first[f"nominal_{tag}"], bands[draft.DET_UNIT][f"fundamental_{tag}"])
            self.assertAlmostEqual(together - first[f"nominal_{tag}"], added, places=2)
            self.assertIn(f"together +{added:.2f}", text)
            self.assertIn(f"read +{read:.2f} ±", text)
        self.assertIn("added to the plant's -121.18 in power it gives +0.12 dB", text)

    def test_the_record_follows_the_plant_s_sidebands_and_not_its_baseband_samples(self):
        draft = self.draft
        rows, text = self.recorded(draft.SIDEBANDS), self.section()
        self.assertEqual(list(rows), [draft.phase_unit(r) for r in range(1, 6)])
        bins = sum(int(row["bins"]) for row in rows.values())
        base = sum(int(row["baseband_above"]) for row in rows.values())
        side = sum(int(row["passband_above"]) for row in rows.values())
        self.assertEqual((bins, base, side), (105, 27, 67))
        self.assertAlmostEqual(draft.chance(), 0.295, places=3)
        self.assertLess(base / bins, draft.chance() + 0.02)
        self.assertGreater(side / bins, 2 * draft.chance())
        self.assertIn("| pooled | 27 of 105 (26 %) | 67 of 105 (64 %) | |", text.splitlines())
        for unit, row in rows.items():
            cos_base = [float(c) for c in row["baseband_cos2"].split()]
            cos_side = [float(c) for c in row["passband_cos2"].split()]
            phases = [float(p) for p in row["passband_phase_deg"].split() if p != "nan"]
            self.assertEqual((len(cos_base), len(cos_side)), (21, 21))
            self.assertEqual((int(row["baseband_above"]), int(row["passband_above"])), (sum(c >= draft.COHERENT for c in cos_base), sum(c >= draft.COHERENT for c in cos_side)))
            # A phase is kept only where the coefficients are collinear, and there it is the ratio's, within 27 degrees but for one bin.
            self.assertEqual(len(phases), int(row["passband_above"]))
            self.assertGreater(min(phases), -180.0)
            self.assertLessEqual(max(abs(p) for p in phases if abs(p) < 90.0), 26.1)
            self.assertTrue(f"| `{unit}` | {row['baseband_above']} of 21 | {row['passband_above']} of 21 | {min(phases):+.1f} to {max(phases):+.1f} |" in text.splitlines(), unit)
        self.assertEqual(len([p for row in rows.values() for p in row["passband_phase_deg"].split() if p != "nan" and float(p) < -90.0]), 1)
        frequencies = [float(f) for f in rows[draft.phase_unit(1)]["fm_hz"].split()]
        self.assertEqual((len(frequencies), frequencies[0], frequencies[-1]), (21, 5157.6, 39541.8))
        for r in range(2, 6):
            self.assertTrue(all(abs(float(a) - float(b)) < 0.15 for a, b in zip(rows[draft.phase_unit(r)]["fm_hz"].split(), rows[draft.phase_unit(1)]["fm_hz"].split())))

    def test_the_quadrature_half_of_a_pair_of_sidebands_drives_the_frequency(self):
        draft = self.draft
        # A lower sideband that is the conjugate of the upper is amplitude modulation about the carrier: no quadrature half.
        self.assertEqual(draft.quadrature(1 + 0j, 1 + 0j), 0j)
        self.assertEqual(draft.quadrature(0.3 - 0.4j, 0.3 + 0.4j), 0j)
        # The lower sideband the negative of the upper's conjugate is pure phase modulation.
        upper = 0.3 + 0.4j
        quadrature = draft.quadrature(upper, -upper.conjugate())
        self.assertAlmostEqual(quadrature, 1j * upper, places=15)
        # The shift falls as 1 / offset (frequency noise integrated) and as 1 / carrier (a shift of the edges), and scales with the plant.
        fixture = dut.FIXTURES["N"]
        i_peak = math.sqrt(2.0) * self.plant.sustaining.IRMS_A
        a = draft.frequency_shift(upper, -upper.conjugate(), 24e6, 1e4, i_peak)
        self.assertAlmostEqual(abs(draft.frequency_shift(upper, -upper.conjugate(), 24e6, 3e4, i_peak)) / abs(a), 1.0 / 3.0, places=12)
        self.assertAlmostEqual(abs(draft.frequency_shift(upper, -upper.conjugate(), 12e6, 1e4, i_peak)) / abs(a), 2.0, places=12)
        self.assertAlmostEqual(abs(draft.frequency_shift(upper, -upper.conjugate(), 24e6, 1e4, 2 * i_peak)) / abs(a), 0.5, places=12)
        # Through the closed form: a held sequence of RMS NA on the quadrature half moves the edges as ``planted_times`` moves them.
        nt, carrier, offset = draft.HOLD, 1.0 / fixture.t_cycle, 1234.5
        samples = [noise.held_sample(k, 5, 7) for k in range(4000)]
        upper, lower = draft.sidebands(samples, [1.0] * len(samples), nt, carrier, offset)
        direct = sum(v * cmath.exp(-2j * math.pi * (carrier + offset) * k * nt) for k, v in enumerate(samples)) * nt
        self.assertAlmostEqual(upper / direct, 1.0, places=9)
        self.assertAlmostEqual(cmath.phase(upper / direct), 0.0, places=9)
        # Two collinear coefficients and two at a right angle.
        self.assertAlmostEqual(draft.cosine(1 + 2j, 2 + 4j), 1.0, places=15)
        self.assertEqual(draft.cosine(1 + 0j, 1j), 0.0)
        self.assertEqual(draft.cosine(0j, 1j), 0.0)


class DraftPlantFine(unittest.TestCase):
    """The draft's planted control at the step of the row's records, twenty
    spectra in the row's own bin: the noise record's section 40, which reads
    the six of them that had run; section 41 reads the rest and every record
    together."""

    SIX = (1, 11, 12, 13, 14, 15)

    @staticmethod
    def recorded(path):
        with path.open() as handle:
            return {row["unit"]: row for row in csv.DictReader(handle)}

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("draft_plant", directory / "draft_plant.py")
            cls.draft = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.draft)
        cls.plant, cls.base = cls.draft.plant, cls.draft.base
        cls.fixture = dut.FIXTURES["N"]

    @classmethod
    def section(cls) -> str:
        text = (cls.base.HERE / "README.md").read_text()
        text = text[text.index("\n## 40. "):]
        return text[:text.index("\n## 41. ") if "\n## 41. " in text else None].replace("\u2212", "-")

    def test_the_planted_decks_are_the_phase_deck_at_the_row_s_length_and_step(self):
        draft, base = self.draft, self.base
        self.assertEqual((draft.FINE_STEPS, draft.FINE_HOLD, draft.FINE_REALIZATIONS), (800, base.HOLD_S[800], range(1, noise.MIN_SPECTRA + 1)))
        self.assertEqual(list(draft.FINE_JOBS), ["draft-800-a", "draft-800-b", "draft-800-c", "draft-800-d"])
        self.assertEqual(tuple(draft.FINE_JOBS.values()), tuple(tuple(draft.fine_unit(r) for r in range(1 + 5 * i, 6 + 5 * i)) for i in range(4)))
        self.assertEqual(draft.FINE_PLANTED, tuple(draft.fine_unit(r) for r in range(1, 21)))
        recorded = base.unit_options()
        for unit, options in draft.fine_options().items():
            self.assertEqual((options["steps"], options["hold"], options["t_en"], options["jit_cycles"], options["solver"], options["dense"],
                              options["sources"]),
                             (800, base.HOLD_S[800], base.T_PHASE_S, base.PHASE_CYCLES, {"trtol": draft.dense.TRTOL}, True, "crystal"))
            deck = draft.fine_deck(unit)
            lines = deck.splitlines()
            header = lines[1]
            self.assertEqual(noise.deck_sources(deck), ())
            self.assertIn(" jitter_filter=digital", header)
            self.assertIn(" jit_per_cycle=800", header)
            self.assertIn(f"tran {self.fixture.t_cycle / 800!r} {base.T_PHASE_S + 2 * dut.T_RAMP!r} 0 {self.fixture.t_cycle / 800!r} uic", lines)
            # The export is the row's record at the row's step: the last PHASE_CYCLES periods before EN falls, 800 samples a period.
            n_en = round(base.T_PHASE_S / (self.fixture.t_cycle / 800))
            self.assertIn(f"let clkj = v(clk)[{n_en - base.PHASE_CYCLES * 800},{n_en}]", lines)
            r = int(unit[-2:])
            shift = r * noise.REALIZATION_STRIDE
            plant = options["plant"]
            self.assertEqual((plant.psd, plant.stream, plant.shift), (self.plant.series_psd(-120.0), self.plant.STREAM, shift))
            self.assertEqual(options, dict(recorded["phase_t200_det"], steps=800, hold=base.HOLD_S[800], solver={"trtol": draft.dense.TRTOL},
                                           sources="crystal", shift=shift, dense=True, plant=plant))
            self.assertIn(f"nt={base.HOLD_S[800]!r} source=held jitter_filter=digital", header)
            self.assertIn(f" jit_per_cycle=800 source_shift={shift} plant_psd={plant.psd!r} plant_stream={self.plant.STREAM} plant_shift={shift}", header)
            crystals = [line for line in lines if line.startswith("Bnrm ")]
            self.assertEqual(len(crystals), 1)
            self.assertIn(f"floor(time/{base.HOLD_S[800]!r})+{shift})*3)*99990001", crystals[0])
            sown = [line for line in lines if line.startswith("Bplant ")]
            self.assertEqual(len(sown), 1)
            self.assertIn(f"floor(time/{base.HOLD_S[800]!r})+{shift})*4)*160481183", sown[0])
            # The draft's plant: S_phi = 2e-12 rad^2/Hz at +10 kHz, the ``-120`` of the row check, at the hold of the step.
            self.assertAlmostEqual(noise.planted_phase_psd(plant.psd, noise.OFFSET, self.fixture, math.sqrt(2.0) * self.plant.sustaining.IRMS_A),
                                   2e-12, delta=1e-20)
            self.assertEqual(draft.fine_job_of(unit), f"draft-800-{'abcd'[(r - 1) // 5]}")
        self.assertIsNone(draft.plant_of(draft.DET_UNIT))
        self.assertEqual(draft.fine_plant_of(draft.fine_unit(3)), draft.fine_options()[draft.fine_unit(3)]["plant"])
        # Section 39's deck of a realization and this one differ in the step, the hold and the export alone.
        for line in ("Bplant",):
            self.assertEqual([l.split(" V = ")[0] for l in draft.fine_deck(draft.fine_unit(1)).splitlines() if l.startswith(line)],
                             [l.split(" V = ")[0] for l in draft.deck(draft.phase_unit(1)).splitlines() if l.startswith(line)])

    def test_the_pools_take_the_simlong_profile(self):
        draft, base = self.draft, self.base
        self.assertEqual(draft.FINE_CAMPAIGN.long, tuple(draft.FINE_POOLS))
        self.assertEqual(draft.FINE_CAMPAIGN.build, draft.dense.BUILD.with_name("draft"))
        self.assertIs(draft.FINE_CAMPAIGN.reading, draft.fine_reading)
        self.assertEqual(draft.FINE_FIELDS, (*self.plant.FIELDS[:len(self.plant.FIELDS) - len(self.plant.PLANTED)], *draft.FINE_ROW))
        self.assertNotIn("baseband_dbc_hz", draft.FINE_FIELDS)
        # What a record should cost: section 39's at T/400 on the fleet's slowest instance, by the ratio of a T/800 window to a T/400 one of
        # the source-free deck (section 35): under the unit bound before any ran.
        search = self.recorded(base.HERE / "solver-search-20261224.csv")
        ratio = float(search["sbase_t800"]["unit_s"]) / float(search["sbase_t400"]["unit_s"])
        seconds = [float(row["unit_s"]) for row in self.recorded(draft.RECORD).values()]
        self.assertTrue(max(seconds) * ratio < base.LONG_UNIT_S)
        # A record is read by the closed form alone: the row's level, the nominal plant at the record's own current and the limit on the level.
        row = {key: "0" for key in base.FIELDS}
        row.update(unit="u", status="pass", irms_ma="2.738461", l_dbc_hz="-112.7652", accepted="1", rejected="1")
        with patch.object(draft.base, "reading", return_value=dict(row)), patch.object(draft.edges, "near_carrier", return_value={
                "segments": 4, "carrier_hz": "23999569.2", **{key: "-120.00" for key in self.plant.NEAR}}), \
                patch.object(draft.base, "grid_edges", return_value=[0.0]), \
                patch.object(self.plant, "edge_spectrum", return_value=-121.0):
            found = draft.fine_reading(("phase_plant800_m120_r01", {"status": "pass", "directory": Path(".")}, 1.65))
        self.assertEqual((found["row_minus_nominal_db"], found["limit_rejects"]), ("+7.23", True))
        self.assertEqual(found["nominal_10k_dbc_hz"], found["nominal_dbc_hz"])
        self.assertEqual(found["rising_10k_dbc_hz"], "-121.00")
        # What ``reading`` returns and what ``fine_reading`` adds is the table's columns exactly.
        self.assertEqual(set(found) - {"segments"}, set(draft.FINE_FIELDS))
        # A unit that did not pass is ``reading``'s row and nothing more: no export of it is opened.
        with patch.object(draft.base, "reading", return_value={"unit": "x", "status": "fail"}), \
                patch.object(draft.edges, "near_carrier", side_effect=AssertionError("opened")):
            self.assertEqual(draft.fine_reading(("x", {"status": "fail", "directory": Path(".")}, 1.65)), {"unit": "x", "status": "fail"})

    @classmethod
    def found(cls) -> list[dict]:
        """The committed rows of the six records this section reads, in the order of their realizations; the table carries every record of the campaign."""
        draft = cls.draft
        rows = cls.recorded(draft.FINE_RECORD) if draft.FINE_RECORD.is_file() else {}
        return [rows[u] for r in cls.SIX if (u := draft.fine_unit(r)) in rows]

    def test_the_record_table_is_bound_to_the_committed_rows(self):
        draft, base = self.draft, self.base
        found = self.found()
        self.assertTrue(found)
        text = self.section()
        for row in found:
            unit = row["unit"]
            self.assertEqual(row["status"], "pass")
            accepted, rejected = (f"{int(row[key]):,}" for key in ("accepted", "rejected"))
            cells = (f"`{unit}`", f"{float(row['unit_s']):.0f}", "yes", f"{float(row['period_change_ppm']):+.3f}", row["swing_v"], row["irms_ma"],
                     f"{row['raw_rms_ps']} / {row['filtered_rms_ps']}", f"{accepted} / {rejected}",
                     f"`{row['deck_sha256']}` / `{row['jit_sha256']}` / `{row['ss_sha256']}`")
            line = f"| {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} | {cells[4]} | {cells[5]} | {cells[6]} | {cells[7]} | {cells[8]} |"
            self.assertTrue(line in text.splitlines(), line)
            # Settled at one operating point, each with one spectrum of the row's ENBW, from the deck this module composes.
            self.assertEqual(row["settled"], "True")
            self.assertLess(abs(float(row["period_change_ppm"])), 1.0)
            self.assertEqual((row["spectra"], row["enbw_hz"]), ("1", "986.842"))
            self.assertEqual(row["deck_sha256"], noise.hashlib.sha256(draft.fine_deck(unit).encode()).hexdigest()[:16])
            self.assertEqual(noise.deck_sources(draft.fine_deck(unit)), ())
            self.assertLess(float(row["unit_s"]), base.LONG_UNIT_S)
            # Every record is over the limit, and the limit rejects it.
            self.assertEqual(row["limit_rejects"], "True")
            self.assertEqual(noise.check_phase_noise(float(row["l_dbc_hz"]), True, enabled=True), "fail")
            self.assertGreater(float(row["l_dbc_hz"]), noise.L_LIMIT)
            self.assertAlmostEqual(float(row["row_minus_nominal_db"]), float(row["l_dbc_hz"]) - float(row["nominal_dbc_hz"]), delta=0.01)

    @staticmethod
    def range_of(count: int) -> tuple[float, float]:
        """The 95 % range of the mean of ``count`` spectra of two degrees of
        freedom each, as a share of the level: the chi-square of ``2 * count``
        degrees of freedom over ``2 * count``, at its 2.5 and 97.5 % points."""
        def upper(x: float) -> float:
            half = x / 2.0
            return math.exp(-half) * sum(half ** i / math.factorial(i) for i in range(count))

        def quantile(p: float) -> float:
            lo, hi = 0.0, 1.0
            while upper(hi) > 1.0 - p:
                hi *= 2.0
            for _ in range(100):
                mid = 0.5 * (lo + hi)
                if upper(mid) > 1.0 - p:
                    lo = mid
                else:
                    hi = mid
            return 0.5 * (lo + hi)

        return quantile(0.025) / (2 * count), quantile(0.975) / (2 * count)

    def test_the_row_s_estimator_reads_the_plant_s_bin_and_the_limit_rejects_it(self):
        draft = self.draft
        found, text = self.found(), self.section()
        self.assertEqual((len(found), [int(r["unit"][-2:]) for r in found]), (6, [1, 11, 12, 13, 14, 15]))
        for row in found:
            line = f"| {int(row['unit'][-2:])} | {row['carrier_hz']} | {row['l_dbc_hz']} | {row['nominal_dbc_hz']} | {row['row_minus_nominal_db']} | yes |"
            self.assertTrue(line in text.splitlines(), line)
        records = [{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(r["enbw_hz"]), "spectra": 1,
                    **{key: float(r[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")}} for r in found]
        pooled = noise.phase_ensemble(records)
        # Six spectra of the row's ENBW pool to the plant's level to a hundredth of a decibel, and are not the draft's twenty.
        self.assertEqual((pooled["records"], pooled["spectra"], pooled["qualified"]), (6, 6, False))
        self.assertAlmostEqual(pooled["l_dbc_hz"], -120.012, places=2)
        self.assertAlmostEqual(pooled["standard_error_db"], 1.17, places=2)
        self.assertIn("**-120.01 ± 1.17 dBc/Hz**", text)
        self.assertEqual(noise.check_phase_noise(pooled["l_dbc_hz"], pooled["qualified"], enabled=True), "incomplete")
        self.assertEqual(noise.check_phase_noise(pooled["l_dbc_hz"], True, enabled=True), "fail")
        # The records scatter about the plant as bins of two degrees of freedom do: the pooled power lies inside the 95 % range of six.
        differences = [float(r["row_minus_nominal_db"]) for r in found]
        mean, error = sum(differences) / 6, draft.plant.power_mean(differences)[1]
        self.assertEqual((round(mean, 2), round(error, 2)), (-1.83, 2.05))
        self.assertEqual((round(min(differences), 2), round(max(differences), 2)), (-9.14, 2.84))
        self.assertIn("-1.83 ± 2.05 dB", text)
        self.assertIn("-9.14 to +2.84 dB", text)
        low, high = self.range_of(6)
        self.assertEqual((round(low, 2), round(high, 2)), (0.37, 1.94))
        self.assertTrue(low <= 10 ** (pooled["l_dbc_hz"] / 10) / 1e-12 <= high)
        self.assertEqual(tuple(round(10 * math.log10(x), 1) for x in self.range_of(5)), (-4.9, 3.1))
        self.assertIn("0.37 to 1.94 of a level", text)
        # One spectrum stands 0.9 dB over the row's limit and the others further over it.
        over = sorted(round(float(r["l_dbc_hz"]) - noise.L_LIMIT, 1) for r in found)
        self.assertEqual(over, [0.9, 3.3, 8.5, 11.5, 12.1, 12.8])
        self.assertIn("0.9 to 12.8 dB over -130", text)

    def test_the_first_segment_and_the_bands_read_the_plant_within_the_tolerance(self):
        draft, plant = self.draft, self.plant
        found, text = self.found(), self.section()
        tags = ("10k", "30k", "100k", "1000k")
        for row in found:
            four = lambda prefix: " / ".join(row[f"{prefix}_{tag}_dbc_hz"] for tag in tags)  # noqa: E731
            line = f"| `{row['unit']}` | {four('nominal')} | {four('phase')} | {four('rising')} | {four('duty')} |"
            self.assertTrue(line in text.splitlines(), line)
        pooled_cells = lambda prefix: " / ".join(  # noqa: E731
            f"{mean:.2f} ± {error:.2f}" for mean, error in (draft.plant.power_mean([float(r[f"{prefix}_{tag}_dbc_hz"]) for r in found]) for tag in tags)
        )
        self.assertTrue(("| pooled, the six | | " + pooled_cells("phase") + " | " + pooled_cells("rising") + " | " + pooled_cells("duty") + " |")
                        in text.splitlines())
        less = [l for l in text.splitlines() if l.startswith("| pooled less nominal |")]
        self.assertEqual(len(less), 1)
        for key in ("phase", "rising"):
            cells = []
            for tag in tags:
                differences = [float(r[f"{key}_{tag}_dbc_hz"]) - float(r[f"nominal_{tag}_dbc_hz"]) for r in found]
                mean = sum(differences) / 6
                # The mean of the two edges, the row's quantity, is within the tolerance of section 13 at the three offsets below the line; at
                # +1 MHz it stands over the plant in five of the six records, as the record says, and is not judged by the tolerance.
                if key == "phase" and tag != "1000k":
                    self.assertLess(abs(mean), plant.TOLERANCE_DB, (key, tag))
                cells.append(f"{mean:+.2f} ± {draft.plant.power_mean(differences)[1]:.2f}")
                if (key, tag) == ("phase", "1000k"):
                    self.assertEqual((cells[-1], sum(d > 0.0 for d in differences)), ("+2.32 ± 0.92", 5))
                    self.assertIn("+2.32 ± 0.92 at +1 MHz, 2.5 standard errors over the plant", text)
            self.assertIn(" / ".join(cells), less[0])
            if key == "phase":
                self.assertEqual(cells[0], "+0.93 ± 0.94")
                self.assertIn("+0.93 ± 0.94 dB at +10 kHz", text)
        # The pulse width carries a tenth of the plant at every offset.
        for tag in tags:
            duty = draft.plant.power_mean([float(r[f"duty_{tag}_dbc_hz"]) for r in found])[0]
            self.assertTrue(7.0 < float(found[0][f"nominal_{tag}_dbc_hz"]) - duty < 13.0, tag)
        # The bands: the mean of the two edges against the closed form over twenty-four segments, within the tolerance in all five.
        bands = draft.band_rows(draft.FINE_EDGE, planted=draft.FINE_PLANTED, source_of=draft.fine_plant_of, record=draft.FINE_RECORD)
        six = [draft.fine_unit(r) for r in self.SIX]
        self.assertEqual(six, [draft.fine_unit(r) for r in draft.FINE_READ])
        self.assertEqual(tuple(draft.fine_unit(r) for r in draft.FINE_REST), tuple(u for u in draft.FINE_PLANTED if u not in six))
        bands = {unit: row for unit, row in bands.items() if unit in six}
        self.assertEqual((len(bands), sum(r["segments"] for r in bands.values())), (6, 24))
        for tag, _, _ in plant.BANDS:
            group = [bands[u] for u in six if u in bands]
            cells = [{"7k": "7 to 20 kHz", "20k": "20 to 60 kHz", "60k": "60 to 200 kHz", "200k": "200 to 600 kHz", "600k": "600 kHz to 1.8 MHz"}[tag]]
            cells += [f"{mean:.2f} ± {error:.2f}" for key in ("rising", "falling", "fundamental", "duty")
                      for mean, error in (draft.plant.power_mean([r[f"{key}_{tag}"] for r in group]),)]
            nominal = group[0][f"nominal_{tag}"]
            cells.append(f"{nominal:.2f}")
            differences = [r[f"fundamental_{tag}_minus_nominal"] for r in group]
            mean = sum(differences) / 6
            cell = f"{mean:+.2f} ± {draft.plant.power_mean(differences)[1]:.2f}"
            cells.append(f"**{cell}**" if tag in ("7k", "20k") else cell)
            cells.append(", ".join(f"{d:+.2f}" for d in differences))
            line = "| " + " | ".join(cells) + " |"
            self.assertTrue(line in text.splitlines(), line)
            self.assertLess(abs(mean), plant.TOLERANCE_DB, tag)
            self.assertTrue(0.0 <= mean, tag)
        self.assertIn("**+0.94 ± 0.61**", text)
        self.assertIn("**+0.34 ± 0.33**", text)
        # The line of section 33 at the beat of each carrier with the deck's step, on the falling edge of every record.
        for unit, row in self.recorded(draft.FINE_EDGE).items():
            self.assertEqual((row["steps"], row["segments"]), ("800", "4"))
            beat = 800 * abs(1.0 / self.fixture.t_cycle - float(row["carrier_hz"]))
            # The table's carrier is printed to 0.1 Hz, which the beat of 800 steps a cycle carries to 40 Hz.
            self.assertLess(abs(beat - int(row["beat_hz"])), 45.0)
            self.assertLess(abs(beat - int(row["line_falling_hz"])), 2400.0)

    def test_the_line_s_bins_and_levels_in_the_record_are_the_table_s(self):
        draft, six = self.draft, {self.draft.fine_unit(r) for r in self.SIX}
        rows, text = {unit: row for unit, row in self.recorded(draft.FINE_EDGE).items() if unit in six}, self.section()
        beats = [int(row["beat_hz"]) for row in rows.values()]
        self.assertIn(f"the six beats are {min(beats):,} to {max(beats):,} Hz", text)
        common, other, stray = "phase_plant800_m120_r01", "phase_plant800_m120_r11", "phase_plant800_m120_r15"
        at = {edge: {unit: int(row[f"line_{edge}_hz"]) for unit, row in rows.items()} for edge in ("rising", "falling")}
        usual, second, away = at["falling"][common], at["falling"][other], at["rising"][stray]
        # Which record stands in which bin, edge by edge.
        self.assertEqual(at["falling"], {unit: second if unit == other else usual for unit in rows})
        self.assertEqual(at["rising"], {unit: {other: second, stray: away}.get(unit, usual) for unit in rows})
        span = lambda values: f"{max(values):.2f} to {min(values):.2f}"  # noqa: E731
        falling = span([float(row["line_falling_dbc_hz"]) for row in rows.values()])
        on_line = [row for unit, row in rows.items() if unit != stray]
        rising = span([float(row["line_rising_dbc_hz"]) for row in on_line])
        excess = [float(row["line_rising_excess_db"]) for row in on_line]
        self.assertIn(f"the line's bin is {usual:,} Hz in five records and {second:,} Hz in realization 11, at {falling} dBc/Hz", text)
        self.assertIn(f"it is {usual:,} Hz in four records and {second:,} Hz in realization 11, at {rising} dBc/Hz "
                      f"({min(excess):.1f} to {max(excess):.1f} dB over its neighbourhood)", text)
        self.assertIn(f"another, {away:,} Hz at {float(rows[stray]['line_rising_dbc_hz']):.2f} dBc/Hz, "
                      f"{float(rows[stray]['line_rising_excess_db']):.1f} dB over its own", text)
        # The margin of the source-free deck at T/800 under what it reads at T/400.
        margin = -136.59 - -156.21
        self.assertIn(f"35 dB under the plant and {margin:.0f} dB under the -136.59", text)


class DraftPlantFineRest(unittest.TestCase):
    """The other spectra of the draft's planted control at the step of the row's
    records and every record pooled in the row's own bin: the noise record's
    section 41."""

    # The realizations this section records, and the seven records it pools with section 40's six, in the order of
    # their realizations; the pools the fleet refused a second time, with the launch attempts each wait budget
    # allowed.
    NEW = (2,)
    SEVEN = (1, 2, 11, 12, 13, 14, 15)
    POOLS = (("draft-800-a", "klt-sim-d401c3bcb546"), ("draft-800-b", "klt-sim-ae35ce3635e1"), ("draft-800-d", "klt-sim-ae3808c41fd5"))
    ASKS = (6, 5, 5)
    # What the section states of the records its tables hold: the pooled level of every record with its standard
    # error, the mean of the per-record differences from the closed form with its own, the margins by which the
    # records stand over the row's limit, the mean of the two edges less the closed form in the two lowest bands,
    # the same in the first segment's three single bins below the line, and the load the probe ran under.
    STATED = dict(pooled=(-120.40, 1.14), mean=(-2.15, 1.76), over=(0.9, 12.8), band=((+0.98, 0.52), (+0.43, 0.30)),
                  segment=("+0.88 ± 0.79", "+0.69 ± 1.23", "+0.43 ± 0.63"), loads="23 to 71")

    @staticmethod
    def recorded(path):
        with path.open() as handle:
            return {row["unit"]: row for row in csv.DictReader(handle)}

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("draft_plant", directory / "draft_plant.py")
            cls.draft = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.draft)
        cls.plant, cls.base = cls.draft.plant, cls.draft.base
        cls.fixture = dut.FIXTURES["N"]

    @classmethod
    def section(cls) -> str:
        text = (cls.base.HERE / "README.md").read_text()
        return text[text.index("\n## 41. "):text.index("\n## 42. ")].replace("\u2212", "-")

    @classmethod
    def found(cls, realizations) -> list[dict]:
        """The committed rows of the ``realizations`` that are in the table, in their order."""
        rows = cls.recorded(cls.draft.FINE_RECORD)
        return [rows[u] for r in realizations if (u := cls.draft.fine_unit(r)) in rows]

    @classmethod
    def seven(cls) -> list[dict]:
        """The committed rows of the seven records this section pools, in the order of their realizations; the
        table carries every record of the campaign, the later sections' among them."""
        return cls.found(cls.SEVEN)

    def stated(self, text: str, *phrases: str) -> None:
        """The section carries each phrase, or names the one it lacks."""
        for phrase in phrases:
            self.assertTrue(phrase in text, phrase)

    def test_the_other_records_are_bound_to_the_committed_rows(self):
        draft, base = self.draft, self.base
        # The twenty realizations in the two sections: the six section 40 read and the rest.
        self.assertEqual(draft.FINE_READ, (1, 11, 12, 13, 14, 15))
        self.assertEqual(draft.FINE_REST, (2, 3, 4, 5, 6, 7, 8, 9, 10, 16, 17, 18, 19, 20))
        self.assertEqual(sorted((*draft.FINE_READ, *draft.FINE_REST)), list(range(1, noise.MIN_SPECTRA + 1)))
        rest, text = self.found(self.NEW), self.section()
        # The realizations this section records: one more, on this host, beside section 40's six.
        self.assertEqual([int(r["unit"][-2:]) for r in rest], list(self.NEW))
        self.assertEqual([int(r["unit"][-2:]) for r in self.seven()], list(self.SEVEN))
        for row in rest:
            unit = row["unit"]
            self.assertEqual(row["status"], "pass")
            accepted, rejected = (f"{int(row[key]):,}" for key in ("accepted", "rejected"))
            cells = (f"`{unit}`", f"{float(row['unit_s']):.0f}", "yes", f"{float(row['period_change_ppm']):+.3f}", row["swing_v"], row["irms_ma"],
                     f"{row['raw_rms_ps']} / {row['filtered_rms_ps']}", f"{accepted} / {rejected}",
                     f"`{row['deck_sha256']}` / `{row['jit_sha256']}` / `{row['ss_sha256']}`")
            line = f"| {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} | {cells[4]} | {cells[5]} | {cells[6]} | {cells[7]} | {cells[8]} |"
            self.stated(text, line)
            # Settled at the operating point of section 40's six, with one spectrum of the row's ENBW, from the deck this module composes.
            self.assertEqual(row["settled"], "True")
            self.assertLess(abs(float(row["period_change_ppm"])), 1.0)
            self.assertEqual((row["spectra"], row["enbw_hz"]), ("1", "986.842"))
            self.assertEqual(row["deck_sha256"], noise.hashlib.sha256(draft.fine_deck(unit).encode()).hexdigest()[:16])
            self.assertEqual(noise.deck_sources(draft.fine_deck(unit)), ())
            self.assertLessEqual(float(row["unit_s"]), base.LONG_UNIT_S)
            # This host took longer than the fleet's slowest unit of section 40.
            self.assertGreater(float(row["unit_s"]), 3258.107)
            # Every record is over the limit, and the limit rejects it.
            self.assertEqual(row["limit_rejects"], "True")
            self.assertEqual(noise.check_phase_noise(float(row["l_dbc_hz"]), True, enabled=True), "fail")
            self.assertGreater(float(row["l_dbc_hz"]), noise.L_LIMIT)
            self.assertAlmostEqual(float(row["row_minus_nominal_db"]), float(row["l_dbc_hz"]) - float(row["nominal_dbc_hz"]), delta=0.01)
        # The six of section 40 are the rows it recorded, by their exports.
        six = self.found(draft.FINE_READ)
        self.assertEqual([r["jit_sha256"] for r in six], ["e7b99bc537df9e8c", "e79cc3b16f7317ca", "c51a2bdeb34aaf08", "006cb2b7821c3371",
                                                          "9366a7e893496a8f", "8f7b8cab7b3935ad"])
        self.stated(text, "The other thirteen spectra of this control at `T/800`", "nothing of that section is changed")
        # The new record's deck is pool a's second unit: when the pool runs, its export is to be held to this record's digest.
        self.assertEqual(draft.fine_job_of(rest[0]["unit"]), "draft-800-a")
        self.stated(text, f"its second to realization {self.NEW[0]}'s `{rest[0]['jit_sha256']}` (section 20), and neither row is appended a second time")

    def test_every_record_is_pooled_in_the_row_s_own_bin(self):
        draft = self.draft
        every, text = self.seven(), self.section()
        self.stated(text, *(f"| {int(row['unit'][-2:])} | {row['carrier_hz']} | {row['l_dbc_hz']} | {row['nominal_dbc_hz']} | "
                            f"{row['row_minus_nominal_db']} | yes |" for row in every))
        records = lambda rows: [{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(r["enbw_hz"]), "spectra": 1,  # noqa: E731
                                 **{key: float(r[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")}} for r in rows]
        pooled = noise.phase_ensemble(records(every))
        # Seven spectra pool to the plant's level, and are not the draft's twenty.
        self.assertEqual((pooled["records"], pooled["spectra"], pooled["qualified"]), (7, 7, False))
        self.assertEqual((round(pooled["l_dbc_hz"], 2), round(pooled["standard_error_db"], 2)), self.STATED["pooled"])
        self.stated(text, f"**{pooled['l_dbc_hz']:.2f} ± {pooled['standard_error_db']:.2f} dBc/Hz**",
                    f"{abs(pooled['l_dbc_hz'] + 120):.2f} dB {'under' if pooled['l_dbc_hz'] < -120 else 'over'} the closed form")
        self.assertEqual(noise.check_phase_noise(pooled["l_dbc_hz"], pooled["qualified"], enabled=True), "incomplete")
        self.assertEqual(noise.check_phase_noise(pooled["l_dbc_hz"], True, enabled=True), "fail")
        # Section 40's six pool to what section 40 read, from their own rows.
        six = noise.phase_ensemble(records(self.found(draft.FINE_READ)))
        self.assertEqual((round(six["l_dbc_hz"], 2), round(six["standard_error_db"], 2)), (-120.01, 1.17))
        self.stated(text, "-120.01 ± 1.17 dBc/Hz recomputed from their own rows",
                    f"moves the pooled level by {pooled['l_dbc_hz'] - six['l_dbc_hz']:+.2f} dB")
        # The pooled power lies inside the 95 % range of seven spectra of two degrees of freedom each.
        low, high = DraftPlantFine.range_of(7)
        self.assertEqual((round(low, 2), round(high, 2)), (0.40, 1.87))
        self.assertTrue(low <= 10 ** (pooled["l_dbc_hz"] / 10) / 1e-12 <= high)
        self.stated(text, f"{low:.2f} to {high:.2f} of a level")
        # The scatter two degrees of freedom alone give, on seven and on twenty.
        self.assertEqual(tuple(round(10.0 / math.log(10) / math.sqrt(n), 2) for n in (7, 20)), (1.64, 0.97))
        self.stated(text, "1.64 dB for seven and 0.97 dB for twenty")
        # The records scatter about the plant as bins of two degrees of freedom do.
        differences = [float(r["row_minus_nominal_db"]) for r in every]
        mean, error = sum(differences) / 7, draft.plant.power_mean(differences)[1]
        self.assertEqual((round(mean, 2), round(error, 2)), self.STATED["mean"])
        self.stated(text, f"{mean:+.2f} ± {error:.2f} dB in the mean", f"{min(differences):+.2f} to {max(differences):+.2f} dB from it")
        # Every record is over the limit, by the margins the section lists.
        over = sorted(round(float(r["l_dbc_hz"]) - noise.L_LIMIT, 1) for r in every)
        self.assertEqual((over[0], over[-1]), self.STATED["over"])
        self.stated(text, f"{over[0]:.1f} to {over[-1]:.1f} dB over -130", "by " + ", ".join(f"{o:.1f}" for o in over[:-1]) + f" and {over[-1]:.1f} dB",
                    f"realization {self.NEW[0]} by {float(every[1]['l_dbc_hz']) - noise.L_LIMIT:.1f} dB")

    def test_the_first_segment_and_the_bands_of_every_record_read_the_plant_within_the_tolerance(self):
        draft, plant = self.draft, self.plant
        every, rest, text = self.seven(), self.found(self.NEW), self.section()
        tags = ("10k", "30k", "100k", "1000k")
        for row in rest:
            four = lambda prefix: " / ".join(row[f"{prefix}_{tag}_dbc_hz"] for tag in tags)  # noqa: E731
            self.stated(text, f"| `{row['unit']}` | {four('nominal')} | {four('phase')} | {four('rising')} | {four('duty')} |")
        pooled_cells = lambda prefix: " / ".join(  # noqa: E731
            f"{mean:.2f} ± {error:.2f}" for mean, error in (draft.plant.power_mean([float(r[f"{prefix}_{tag}_dbc_hz"]) for r in every]) for tag in tags)
        )
        self.stated(text, "| pooled, the seven | | " + pooled_cells("phase") + " | " + pooled_cells("rising") + " | " + pooled_cells("duty") + " |")
        less = lambda key: " / ".join(  # noqa: E731
            f"{sum(differences) / 7:+.2f} ± {draft.plant.power_mean(differences)[1]:.2f}"
            for differences in ([float(r[f"{key}_{tag}_dbc_hz"]) - float(r[f"nominal_{tag}_dbc_hz"]) for r in every] for tag in tags))
        self.stated(text, "| pooled less nominal | | " + less("phase") + " | " + less("rising") + " | |")
        # The mean of the two edges, the row's quantity, is within the tolerance of section 13 in the first segment's
        # three single bins below the line, as the section states them.
        cells = less("phase").split(" / ")
        self.assertEqual(tuple(cells[:3]), self.STATED["segment"])
        for tag, cell in zip(tags[:3], cells[:3]):
            differences = [float(r[f"phase_{tag}_dbc_hz"]) - float(r[f"nominal_{tag}_dbc_hz"]) for r in every]
            self.assertLess(abs(sum(differences) / 7), plant.TOLERANCE_DB, tag)
            self.stated(text, f"read the plant to {cell} dB**" if tag == "10k" else cell)
        # The pulse width carries a tenth of the plant at every offset.
        for tag in tags:
            duty = draft.plant.power_mean([float(r[f"duty_{tag}_dbc_hz"]) for r in every])[0]
            self.assertTrue(7.0 < float(every[0][f"nominal_{tag}_dbc_hz"]) - duty < 13.0, tag)
        # The bands: the mean of the two edges against the closed form over every segment, within the tolerance in all five.
        bands = draft.band_rows(draft.FINE_EDGE, planted=draft.FINE_PLANTED, source_of=draft.fine_plant_of, record=draft.FINE_RECORD)
        group = [bands[u] for u in map(draft.fine_unit, self.SEVEN) if u in bands]
        self.assertEqual((len(group), sum(r["segments"] for r in group)), (7, 28))
        spacing = (1.0 / self.fixture.t_cycle) / plant.PAD
        names = {"7k": "7 to 20 kHz", "20k": "20 to 60 kHz", "60k": "60 to 200 kHz", "200k": "200 to 600 kHz", "600k": "600 kHz to 1.8 MHz"}
        for tag, _, _ in plant.BANDS:
            cells = [names[tag]]
            cells += [f"{mean:.2f} ± {error:.2f}" for key in ("rising", "falling", "fundamental", "duty")
                      for mean, error in (draft.plant.power_mean([r[f"{key}_{tag}"] for r in group]),)]
            cells.append(f"{group[0][f'nominal_{tag}']:.2f}")
            differences = [r[f"fundamental_{tag}_minus_nominal"] for r in group]
            mean = sum(differences) / 7
            cell = f"{mean:+.2f} ± {draft.plant.power_mean(differences)[1]:.2f}"
            cells.append(f"**{cell}**" if tag in ("7k", "20k") else cell)
            cells.append(", ".join(f"{d:+.2f}" for d in differences))
            self.stated(text, "| " + " | ".join(cells) + " |")
            self.assertLess(abs(mean), plant.TOLERANCE_DB, tag)
            # The four segments of a record are independent in time, as the table's own standard error of a record says; section 40's 24 hold 88 and 264
            # independent bins in the two lowest bands and these 28 hold 103 and 308, where it counted 22 and 66.
            band = next(b for b in plant.BANDS if b[0] == tag)
            self.assertAlmostEqual(4.343 / math.sqrt(plant.independent(plant.bins_of(band, spacing), draft.edges.OFFSET_PERIODS, 4)),
                                   float(self.recorded(draft.FINE_EDGE)[rest[0]["unit"]][f"band_fundamental_{tag}_se_db"]), delta=0.006)
            if tag in ("7k", "20k"):
                count = tuple(round(plant.independent(plant.bins_of(band, spacing), draft.edges.OFFSET_PERIODS, n)) for n in (28, 24, 6))
                self.assertEqual(count, {"7k": (103, 88, 22), "20k": (308, 264, 66)}[tag])
        self.stated(text, *(f"**{mean:+.2f} ± {error:.2f}**" for mean, error in self.STATED["band"]),
                    "28 segments that hold 103 and 308 independent bins", "Section 40 counted 22 and 66 for its 24 segments")
        # The line of section 33 at the beat of the new record's carrier with the deck's step, on both of its edges.
        rows = {unit: row for unit, row in self.recorded(draft.FINE_EDGE).items() if unit in map(draft.fine_unit, self.SEVEN)}
        self.assertEqual(len(rows), 7)
        for unit, row in rows.items():
            self.assertEqual((row["steps"], row["segments"]), ("800", "4"))
            # The table's carrier is printed to 0.1 Hz, which the beat of 800 steps a cycle carries to 40 Hz.
            beat = 800 * abs(1.0 / self.fixture.t_cycle - float(row["carrier_hz"]))
            self.assertLess(abs(beat - int(row["beat_hz"])), 45.0)
            self.assertLess(abs(beat - int(row["line_falling_hz"])), 2400.0)
        new = rows[rest[0]["unit"]]
        usual, second = int(rows["phase_plant800_m120_r01"]["line_falling_hz"]), int(rows["phase_plant800_m120_r11"]["line_falling_hz"])
        self.assertEqual((int(new["line_falling_hz"]), int(new["line_rising_hz"])), (usual, usual))
        self.stated(text, f"the seven beats are {min(int(r['beat_hz']) for r in rows.values()):,} to {max(int(r['beat_hz']) for r in rows.values()):,} Hz",
                    f"Realization {self.NEW[0]}'s line is at {new['line_rising_dbc_hz']} dBc/Hz on the rising edge and {new['line_falling_dbc_hz']} on the falling")

    def test_the_pools_were_refused_and_the_probe_ran_on_this_host(self):
        draft = self.draft
        text, rest = self.section(), self.found(self.NEW)
        words = {5: "five", 6: "six"}
        for (job, job_id), asks in zip(self.POOLS, self.ASKS):
            self.stated(text, f"| `{job}` | `{job_id}` | `simlong` | — | 5 | ")
            self.stated(text, f"# {job_id}: batch_no_capacity, {words[asks]} asks")
        self.stated(text, "| `fine probe phase_plant800_m120_r02` | — | local (`klt sim --backend local`) | `loom-crew-5` | 1 | 22:27:40 | "
                    f"{float(rest[0]['unit_s']):.0f} s |", f"under a load of {self.STATED['loads']} on 16 cores",
                    "the capacity wait budget of 600 s exhausted after six, five and five launch attempts",
                    "nothing of this record is in flight or queued", "`--wait-for-capacity 600`")
        # Every pool's decks compose to the digests section 40's table carries for the units it ran.
        for unit in ("phase_plant800_m120_r01", "phase_plant800_m120_r11"):
            self.assertEqual(noise.hashlib.sha256(draft.fine_deck(unit).encode()).hexdigest()[:16], self.recorded(draft.FINE_RECORD)[unit]["deck_sha256"])

class DraftPlantFinePool(unittest.TestCase):
    """The draft's planted control at the step of the row's records, from the
    pool the fleet ran, the pool a Spot reclamation took and the unit read on
    a host meanwhile: the new records and every record pooled in the row's own
    bin, and ``fine held``, which holds a host's record to the fleet's export
    of the same deck: the noise record's section 42."""

    SEVEN = (1, 2, 11, 12, 13, 14, 15)
    # The realizations this section records; those of them read on this host through ``fine probe``; the pool the
    # fleet ran; the pool a Spot reclamation took, with the seconds it had run; every refused submission, with the
    # launch attempts its wait budget allowed.
    NEW = (3, 16, 17, 18, 19, 20)
    HOST = (3,)
    POOL = ("draft-800-d", "klt-sim-850d44f9ea41")
    RECLAIMED = ("draft-800-a", "klt-sim-04b4b434af97", 1745)
    REFUSED = (("draft-800-b", "klt-sim-ca50f8d28250", 5), ("draft-800-d", "klt-sim-0491725fc12e", 4), ("draft-800-b", "klt-sim-bdac1210c05f", 4),
               ("draft-800-b", "klt-sim-ce9084f90c56", 5), ("draft-800-a", "klt-sim-5c15f1065783", 5), ("draft-800-b", "klt-sim-ac961972ef1d", 4),
               ("draft-800-a", "klt-sim-c32c1ca0aeb5", 3))
    WORD = "thirteen"
    # What the section states of the records its tables hold: the pooled level of every record with its standard
    # error, the 95 % range of the pooled power, the mean of the per-record differences from the closed form with its
    # own, the margins by which the records stand over the row's limit, the mean of the two edges less the closed form
    # in the two lowest bands, the same at the first three discrete offsets, and the independent
    # bins the two lowest bands hold over every segment.
    STATED = dict(pooled=(-120.55, 0.81), range=(0.53, 1.61), mean=(-2.02, 1.19), over=(0.03, 12.8), band=((0.92, 0.34), (0.25, 0.24)),
                  offsets=(0.56, 0.76, -0.26, 0.96, 0.71, 0.48), bins=(190, 571), dof=1.2)

    @staticmethod
    def recorded(path):
        with path.open() as handle:
            return {row["unit"]: row for row in csv.DictReader(handle)}

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("draft_plant", directory / "draft_plant.py")
            cls.draft = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.draft)
        cls.plant, cls.base = cls.draft.plant, cls.draft.base
        cls.fixture = dut.FIXTURES["N"]

    @classmethod
    def section(cls) -> str:
        text = (cls.base.HERE / "README.md").read_text()
        start = text.index("\n## 42. ") + 1
        return text[start:].partition("\n## ")[0].replace("\u2212", "-")

    @classmethod
    def found(cls, realizations) -> list[dict]:
        """The committed rows for the given realizations, in their order."""
        rows = cls.recorded(cls.draft.FINE_RECORD)
        return [rows[cls.draft.fine_unit(r)] for r in realizations]

    @classmethod
    def every(cls) -> list[dict]:
        """The thirteen records pooled in section 42, in realization order."""
        return cls.found(sorted((*cls.SEVEN, *cls.NEW)))

    @staticmethod
    def expected_pool(levels) -> tuple[float, float]:
        powers = [10.0 ** (level / 10.0) for level in levels]
        power = sum(powers) / len(powers)
        sem = stdev(powers) / math.sqrt(len(powers))
        return 10.0 * math.log10(power), 10.0 * sem / (power * math.log(10.0))

    @staticmethod
    def expected_residual(differences) -> tuple[float, float]:
        return sum(differences) / len(differences), stdev(differences) / math.sqrt(len(differences))

    def stated(self, text: str, *phrases: str) -> None:
        """The section carries each phrase, or names the one it lacks."""
        for phrase in phrases:
            self.assertTrue(phrase in text, phrase)

    def test_the_new_records_are_bound_to_the_committed_rows(self):
        draft, base = self.draft, self.base
        new, every, text = self.found(self.NEW), self.every(), self.section()
        # The twenty realizations in the three sections: sections 40 and 41's seven and this section's, the host's among them.
        self.assertEqual(draft.FINE_READ, (1, 11, 12, 13, 14, 15))
        self.assertEqual(draft.FINE_REST, (2, 3, 4, 5, 6, 7, 8, 9, 10, 16, 17, 18, 19, 20))
        self.assertEqual([int(r["unit"][-2:]) for r in new], list(self.NEW))
        self.assertEqual([int(r["unit"][-2:]) for r in every], sorted((*self.SEVEN, *self.NEW)))
        count = len(every)
        self.assertEqual(count, {"eight": 8, "ten": 10, "thirteen": 13, "fifteen": 15, "twenty": 20}[self.WORD])
        self.assertTrue(set(self.HOST) <= set(self.NEW))
        pool_members = tuple(r for r in range(1, 21) if draft.fine_job_of(draft.fine_unit(r)) == self.POOL[0])
        fleet = tuple(r for r in self.NEW if r not in self.HOST)
        self.assertEqual(pool_members[-len(fleet):], fleet)
        self.assertIn(self.POOL[0], draft.FINE_CAMPAIGN.long)
        for row in new:
            unit = row["unit"]
            self.assertEqual(row["status"], "pass")
            accepted, rejected = (f"{int(row[key]):,}" for key in ("accepted", "rejected"))
            cells = (f"`{unit}`", f"{float(row['unit_s']):.0f}", "yes", f"{float(row['period_change_ppm']):+.3f}", row["swing_v"], row["irms_ma"],
                     f"{row['raw_rms_ps']} / {row['filtered_rms_ps']}", f"{accepted} / {rejected}",
                     f"`{row['deck_sha256']}` / `{row['jit_sha256']}` / `{row['ss_sha256']}`")
            self.stated(text, "| " + " | ".join(cells) + " |")
            # Settled at the operating point of sections 40 and 41's seven, with one spectrum of the row's ENBW, from the deck this
            # module composes, inside the unit bound.
            self.assertEqual(row["settled"], "True")
            self.assertLess(abs(float(row["period_change_ppm"])), 1.0)
            self.assertEqual((row["spectra"], row["enbw_hz"]), ("1", "986.842"))
            self.assertEqual(row["deck_sha256"], noise.hashlib.sha256(draft.fine_deck(unit).encode()).hexdigest()[:16])
            self.assertEqual(noise.deck_sources(draft.fine_deck(unit)), ())
            self.assertLess(float(row["unit_s"]), base.LONG_UNIT_S)
            # The fleet's units ran in the time of section 40's, and the host's took longer than the fleet's slowest.
            if int(unit[-2:]) in self.HOST:
                self.assertGreater(float(row["unit_s"]), 3258.107)
            else:
                self.assertLess(float(row["unit_s"]), 3260.0)
            # Every record is over the limit, and the limit rejects it.
            self.assertEqual(row["limit_rejects"], "True")
            self.assertEqual(noise.check_phase_noise(float(row["l_dbc_hz"]), True, enabled=True), "fail")
            self.assertGreater(float(row["l_dbc_hz"]), noise.L_LIMIT)
            self.assertAlmostEqual(float(row["row_minus_nominal_db"]), float(row["l_dbc_hz"]) - float(row["nominal_dbc_hz"]), delta=0.01)
        # Sections 40 and 41's seven are the rows they recorded, by their exports and their run times.
        seven = self.found(self.SEVEN)
        self.assertEqual([r["jit_sha256"] for r in seven], ["e7b99bc537df9e8c", "56dca4695c5ff899", "e79cc3b16f7317ca", "c51a2bdeb34aaf08",
                                                            "006cb2b7821c3371", "9366a7e893496a8f", "8f7b8cab7b3935ad"])
        self.assertEqual([r["unit_s"] for r in seven[:2]], ["5296.302", "5623.397"])
        self.stated(text, "Sections 40 and 41's seven rows are read from the tables as they recorded them", "nothing of those sections is changed",
                    "and this section pools every record")

    def test_white_jitter_comparisons_at_the_recorded_carrier(self):
        section = self.section()
        rows = self.every()
        carrier = sum(float(row["carrier_hz"]) for row in rows) / len(rows)
        comparisons = re.findall(r"(-\d+) dBc/Hz at ([\d.]+) ps", section)
        for level, rms_ps in comparisons:
            with self.subTest(floor_dbc_hz=level):
                self.assertAlmostEqual(self.plant.sustaining.floor(float(rms_ps), carrier),
                                       float(level), delta=0.001)
        self.assertCountEqual([level for level, _ in comparisons], ["-120", "-140"])
        self.assertIn(f"{carrier:,.2f} Hz", section)

    def test_the_campaign_tables_have_matching_unique_units(self):
        draft = self.draft
        units_by_table = []
        for path in (draft.FINE_RECORD, draft.FINE_EDGE):
            with path.open() as handle:
                units = [row["unit"] for row in csv.DictReader(handle)]
            self.assertEqual(len(units), len(set(units)), path.name)
            units_by_table.append(set(units))
        self.assertEqual(*units_by_table)
        self.assertLessEqual(units_by_table[0], set(draft.FINE_PLANTED))

    def test_fine_held_cli_requires_every_archived_pool_unit(self):
        draft = self.draft
        one, two, three, outside = self.found((1, 2, 3, 11))

        def attached(row):
            return {
                "status": "pass",
                "deck_sha256": row["deck_sha256"] + "0" * 48,
                "files": {f"{key}.txt": row[f"{key}_sha256"] + "0" * 48 for key in ("jit", "ss")},
            }

        complete = {row["unit"]: attached(row) for row in (one, two, three)}
        # Realization 4 is left out of this table and realization 11 belongs to another pool.
        extras = {draft.fine_unit(4): attached(one), outside["unit"]: attached(outside)}
        changed = attached(two)
        changed["files"]["jit.txt"] = "0" * 64
        failed = {**attached(two), "status": "fail", "deck_sha256": None, "files": {}}
        cases = (
            ("complete", complete | extras, 0, "held to the table's row"),
            ("matching strict subset", {one["unit"]: complete[one["unit"]]} | extras, 1,
             f"{two['unit']}: missing from the attached run"),
            ("mismatch", complete | {two["unit"]: changed}, 1, "differs from the table's row, pass in the run"),
            ("failed unit", complete | {two["unit"]: failed}, 1, "differs from the table's row, fail in the run"),
            ("empty run", {}, 1, f"{one['unit']}: missing from the attached run"),
        )
        with tempfile.TemporaryDirectory() as tmp, patch.object(draft, "BUILD", Path(tmp)), \
                patch.object(draft, "FINE_RECORD", Path(tmp) / draft.FINE_RECORD.name):
            with draft.FINE_RECORD.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=one)
                writer.writeheader()
                writer.writerows((one, two, three, outside))
            pool = draft.BUILD / "draft-800-a"
            run = pool / "run"
            run.mkdir(parents=True)
            (run / noise.KLT_SEALED_REPORT).write_text("{}")
            for label, units, status, message in cases:
                argv = ["draft_plant.py", "fine", "held", "draft-800-a"]
                with self.subTest(label=label), patch.object(sys, "argv", argv), \
                        patch.object(draft.noise, "collected_units", return_value=units) as collect, \
                        patch.object(sys, "stdout", new=io.StringIO()) as out:
                    self.assertEqual(draft.main(), status)
                collect.assert_called_once_with({}, run, pool / "decks")
                lines = out.getvalue().splitlines()
                self.assertEqual([line.split(":")[0] for line in lines], [one["unit"], two["unit"], three["unit"]])
                self.assertIn(message, out.getvalue())
                if label == "matching strict subset":
                    self.assertIn(f"{one['unit']}: held to the table's row", out.getvalue())
                    self.assertIn(f"{three['unit']}: missing from the attached run", out.getvalue())

            unrecorded = draft.BUILD / "draft-800-b" / "run"
            unrecorded.mkdir(parents=True)
            (unrecorded / noise.KLT_SEALED_REPORT).write_text("{}")
            with patch.object(sys, "argv", ["draft_plant.py", "fine", "held", "draft-800-b"]), \
                    self.assertRaisesRegex(SystemExit, "draft-800-b: none of its units is in the table"):
                draft.main()
            with self.assertRaisesRegex(SystemExit, "no attached run"):
                draft.fine_held("draft-800-c")
            with self.assertRaisesRegex(SystemExit, "neither a pool nor a unit"):
                draft.fine_held("draft-800-x")

            # A single probe uses its own sealed run and only its own archived row.
            probe = draft.BUILD / "probe" / one["unit"]
            (probe / "run").mkdir(parents=True)
            (probe / "run" / noise.KLT_SEALED_REPORT).write_text("{}")
            with patch.object(draft.noise, "collected_units", return_value=complete) as collect, \
                    patch.object(sys, "stdout", new=io.StringIO()):
                self.assertEqual(draft.fine_held(one["unit"]), [(one["unit"], True)])
            collect.assert_called_once_with({}, probe / "run", probe / "decks")

    def test_fine_held_refuses_duplicate_archived_rows(self):
        draft = self.draft
        header, row, *_ = draft.FINE_RECORD.read_text().splitlines()
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            archive = scratch / draft.FINE_RECORD.name
            archive.write_text(f"{header}\n{row}\n{row}\n")
            run = scratch / "draft-800-a" / "run"
            run.mkdir(parents=True)
            (run / noise.KLT_SEALED_REPORT).write_text("{}")
            with patch.object(draft, "BUILD", scratch), patch.object(draft, "FINE_RECORD", archive), \
                    self.assertRaisesRegex(SystemExit, f"duplicate archived unit {draft.fine_unit(1)}"):
                draft.fine_held("draft-800-a")

    def test_every_record_is_pooled_in_the_row_s_own_bin(self):
        every, text, word = self.every(), self.section(), self.WORD
        count = len(every)
        self.stated(text, *(f"| {int(row['unit'][-2:])} | {row['carrier_hz']} | {row['l_dbc_hz']} | {row['nominal_dbc_hz']} | "
                            f"{row['row_minus_nominal_db']} | yes |" for row in every))
        records = lambda rows: [{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(r["enbw_hz"]), "spectra": 1,  # noqa: E731
                                 **{key: float(r[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")}} for r in rows]
        pooled = noise.phase_ensemble(records(every))
        self.assertEqual((pooled["records"], pooled["spectra"], pooled["qualified"]), (count, count, count >= noise.MIN_SPECTRA))
        # The stated uncertainty is first-order in the linear powers, worked from the CSV apart from the ensemble's upper-side figure.
        levels = lambda rows: [10.0 * math.log10(float(r["s_phi"]) / 2.0) for r in rows]  # noqa: E731
        level, error = self.expected_pool(levels(every))
        self.assertAlmostEqual(level, pooled["l_dbc_hz"])
        self.assertEqual((round(level, 2), round(error, 2)), self.STATED["pooled"])
        self.stated(text, f"**{level:.2f} ± {error:.2f} dBc/Hz**",
                    f"{abs(pooled['l_dbc_hz'] + 120):.2f} dB {'under' if pooled['l_dbc_hz'] < -120 else 'over'} the closed form",
                    f"**In the row's own bin, at the step of the row's records, {word} spectra")
        self.assertEqual(noise.check_phase_noise(pooled["l_dbc_hz"], pooled["qualified"], enabled=True), "incomplete" if count < 20 else "fail")
        self.assertEqual(noise.check_phase_noise(pooled["l_dbc_hz"], True, enabled=True), "fail")
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            self.draft.row_table({row["unit"]: row for row in every}, self.draft.FINE_RECORD,
                                 tuple(row["unit"] for row in every), 800)
        self.stated(out.getvalue(), f"pooled: L = {level:.2f} +- {error:.2f} dBc/Hz")
        # Section 41's seven pool to what it read, from their own rows.
        seven = noise.phase_ensemble(records(self.found(self.SEVEN)))
        seven_error = self.expected_pool(levels(self.found(self.SEVEN)))[1]
        self.assertEqual((round(seven["l_dbc_hz"], 2), round(seven_error, 2), round(seven["standard_error_db"], 2)), (-120.40, 1.31, 1.14))
        self.stated(text, "-120.40 ± 1.31 dBc/Hz in this first-order form, recomputed from their own rows",
                    f"move the pooled level by {pooled['l_dbc_hz'] - seven['l_dbc_hz']:+.2f} dB")
        # The pooled power lies inside the 95 % range of the records' spectra of two degrees of freedom each.
        low, high = DraftPlantFine.range_of(count)
        self.assertEqual((round(low, 2), round(high, 2)), self.STATED["range"])
        self.assertTrue(low <= 10 ** (pooled["l_dbc_hz"] / 10) / 1e-12 <= high)
        self.stated(text, f"{low:.2f} to {high:.2f} of a level", f"this pooled power is {10 ** (pooled['l_dbc_hz'] / 10) / 1e-12:.2f} of the closed form's")
        # The scatter two degrees of freedom alone give, on these and on twenty.
        self.assertEqual(round(10.0 / math.log(10) / math.sqrt(count), 2), self.STATED["dof"])
        self.stated(text, f"{10.0 / math.log(10) / math.sqrt(count):.2f} dB for {word} and 0.97 dB for twenty")
        # The records scatter about the plant as bins of two degrees of freedom do.
        differences = [float(r["row_minus_nominal_db"]) for r in every]
        mean, error = self.expected_residual(differences)
        self.assertEqual((round(mean, 2), round(error, 2)), self.STATED["mean"])
        self.stated(text, f"{mean:+.2f} ± {error:.2f} dB in the mean", f"{min(differences):+.2f} to {max(differences):+.2f} dB from it")
        # Every record is over the limit, by the margins the section lists (a margin under a tenth of a decibel keeps its hundredths), and the
        # near ones are named.
        margin = lambda x: f"{x:.2f}" if x < 0.1 else f"{x:.1f}"  # noqa: E731
        over = sorted(float(r["l_dbc_hz"]) - noise.L_LIMIT for r in every)
        self.assertEqual((round(over[0], 2), round(over[-1], 1)), self.STATED["over"])
        self.stated(text, f"{margin(over[0])} to {margin(over[-1])} dB over -130", "by " + ", ".join(margin(o) for o in over[:-1]) + f" and {margin(over[-1])} dB")
        within_one_db = [int(r["unit"][-2:]) for r in every if abs(float(r["l_dbc_hz"]) - noise.L_LIMIT) < 1.0]
        self.assertEqual(sorted(within_one_db), [11, 19])
        self.stated(text, "Two of them stand within a decibel of the row's limit: realizations 11 and 19",
                    "two of them within a decibel of the row's limit")
        # The estimator is qualified at the draft's count and not before it.
        self.stated(text, "This list replaces that of section 41.")

    def test_the_row_s_window_is_the_one_the_estimator_reads(self):
        # The extractor's own settings at the deck's export step: the decimated rate, the settling samples and the segment.
        text = self.section()
        for row in self.every():
            carrier, step = float(row["carrier_hz"]), 52.0833e-12  # the deck's export step as written, T/800 rounded
            blocks = max(1, round(0.5 / (carrier * step)))
            rate = 1.0 / (blocks * step)
            rate /= max(1, round(rate / (10.0 * noise.OFFSET)))
            settle = noise.FILTER_SETTLE_TAU / (2.0 * math.pi) * (1.0 / (noise.MIX_FILTER * carrier) + 1.0 / (noise.FD_FILTER * rate))
            discarded = math.ceil(settle * rate)
            samples = math.ceil(noise.HANN_ENBW * rate / noise.ENBW_MAX) + 1
            self.assertEqual((round(rate), discarded, samples), (100000, 22, 152))
            # The archived ENBW is that segment's.
            self.assertAlmostEqual(float(row["enbw_hz"]), noise.HANN_ENBW * rate / samples, delta=0.05)
        self.stated(text, "to 100 kHz, discards its first 22 samples (0.22 ms", "the next 152 (1.52 ms, 986.8 Hz ENBW)")

    def test_only_the_phase_and_pulse_width_spectra_use_later_segments(self):
        draft = self.draft
        width = draft.edges.OFFSET_PERIODS
        carrier = 24e6
        unit_id = draft.fine_unit(3)

        def read(later_gain):
            rising, falling = [], []
            for cycle in range(4 * width):
                index = cycle % width
                # Four modulation cycles per segment, with fixed endpoints to preserve the carrier.
                modulation = math.sin(8.0 * math.pi * index / width) * math.sin(math.pi * index / (width - 1)) ** 2
                shift = 1e-12 * modulation * (later_gain if cycle >= width else 1.0)
                rising.append(cycle / carrier + shift)
                falling.append((cycle + 0.5) / carrier + 2.0 * shift)
            row = {"irms_ma": "2.74", "l_dbc_hz": "-120"}
            crossings = {True: rising, False: falling}
            with patch.object(draft.base, "reading", return_value=row), \
                    patch.object(draft.base, "grid_edges", side_effect=lambda path, level, rising=True: crossings[rising]):
                return draft.fine_reading((unit_id, {"status": "pass", "directory": Path(unit_id)}, 1.65))

        original, changed = read(1.0), read(10.0)
        self.assertEqual(original["near_segments"], 4)
        self.assertEqual(changed["near_segments"], 4)
        expected_gain = 10.0 * math.log10((1 + 3 * 10**2) / 4)
        for key in ("phase_10k_dbc_hz", "duty_10k_dbc_hz"):
            self.assertAlmostEqual(float(changed[key]) - float(original[key]), expected_gain, delta=0.02)
        for offset in draft.edges.OFFSETS_HZ:
            key = f"rising_{offset / 1e3:.0f}k_dbc_hz"
            self.assertEqual(changed[key], original[key])

    def test_pooled_edge_spectra_and_per_record_residuals_use_their_own_uncertainties(self):
        draft, plant = self.draft, self.plant
        every, new, text, word = self.every(), self.found(self.NEW), self.section(), self.WORD
        tags = ("10k", "30k", "100k", "1000k")
        self.assertEqual({row["near_segments"] for row in every}, {"4"})
        self.stated(text, "Mean of the two edges (4 segments) | Rising edge (segment 1) | Half their distance (4 segments)",
                    "eight degrees of freedom per phase or pulse-width bin")
        for row in new:
            four = lambda prefix: " / ".join(row[f"{prefix}_{tag}_dbc_hz"] for tag in tags)  # noqa: E731
            self.stated(text, f"| `{row['unit']}` | {four('nominal')} | {four('phase')} | {four('rising')} | {four('duty')} |")

        def levels(key, tag):
            return [float(row[f"{key}_{tag}_dbc_hz"]) for row in every]

        def residual(key, tag):
            differences = [level - nominal for level, nominal in zip(levels(key, tag), levels("nominal", tag))]
            return self.expected_residual(differences)

        keys = ("phase", "rising", "duty")
        pooled = {key: [self.expected_pool(levels(key, tag)) for tag in tags] for key in (*keys, "nominal")}
        nominal = " / ".join(f"{mean:.2f}" for mean, _ in pooled["nominal"])
        pooled_cells = [" / ".join(f"{mean:.2f} ± {error:.2f}" for mean, error in pooled[key]) for key in keys]
        self.stated(text, f"| pooled, the {word} | {nominal} | " + " | ".join(pooled_cells) + " |")

        pooled_delta = {
            key: [measured - reference for (measured, _), (reference, _) in zip(pooled[key], pooled["nominal"])]
            for key in ("phase", "rising")
        }
        delta_cells = [" / ".join(f"{delta:+.2f}" for delta in pooled_delta[key]) for key in pooled_delta]
        self.stated(text, "| Pooled level - pooled nominal | | " + " | ".join(delta_cells) + " | |")

        residuals = {key: [residual(key, tag) for tag in tags] for key in ("phase", "rising")}
        residual_cells = [" / ".join(f"{mean:+.2f} ± {error:.2f}" for mean, error in residuals[key]) for key in residuals]
        self.stated(text, "| Mean per-record difference | | " + " | ".join(residual_cells) + " | |")
        self.assertEqual(tuple(round(x, 2) for pair in residuals["phase"][:3] for x in pair), self.STATED["offsets"])
        for tag, (mean, _), delta in zip(tags[:3], residuals["phase"], pooled_delta["phase"]):
            self.assertLess(abs(mean), plant.TOLERANCE_DB, tag)
            self.assertLess(abs(delta), plant.TOLERANCE_DB, tag)
        mean, error = residuals["phase"][0]
        self.stated(text, f"**At +10 kHz the mean per-record difference is {mean:+.2f} ± {error:.2f} dB**")
        mean, error = residuals["phase"][-1]
        delta = pooled_delta["phase"][-1]
        self.assertLess(abs(mean), plant.TOLERANCE_DB)
        self.assertGreater(delta, plant.TOLERANCE_DB)
        self.stated(text, f"At +1 MHz the pooled difference is {delta:+.2f} dB, beyond ±{plant.TOLERANCE_DB} dB, "
                    f"and the mean per-record difference is {mean:+.2f} ± {error:.2f} dB")
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            draft.near_table({row["unit"]: row for row in every}, draft.FINE_PLANTED, "test plant", True)
        summary = out.getvalue()
        self.stated(summary, "phase and pulse width (duty): up to four 10,000-cycle segments averaged in power",
                    "rising edge: first 10,000-cycle segment")
        for key in keys:
            for index, (tag, (level, sem)) in enumerate(zip(tags, pooled[key])):
                level_cell = re.escape(f"{level:.2f} +- {sem:.2f}")
                pattern = rf"{key}\s+{tag[:-1]} kHz\s+pooled\s+{level_cell}"
                if key in residuals:
                    mean, error = residuals[key][index]
                    difference_cell = re.escape(f"{pooled_delta[key][index]:+.2f}")
                    residual_cell = re.escape(f"{mean:+.2f} +- {error:.2f}")
                    pattern += rf".*pooled difference\s+{difference_cell}\s+mean per-record difference\s+{residual_cell}"
                self.assertRegex(summary, pattern)

        # The pulse width carries a tenth of the plant at every offset.
        for (duty, _), (reference, _) in zip(pooled["duty"], pooled["nominal"]):
            self.assertTrue(7.0 < reference - duty < 13.0)

    def test_pooled_bands_and_per_record_residuals_use_their_own_uncertainties(self):
        draft, plant = self.draft, self.plant
        every, new, text, word = self.every(), self.found(self.NEW), self.section(), self.WORD
        count = len(every)
        members = tuple(row["unit"] for row in every)
        bands = draft.band_rows(draft.FINE_EDGE, planted=members, source_of=draft.fine_plant_of, record=draft.FINE_RECORD)
        group = [bands[unit] for unit in members]
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            draft.band_table(draft.FINE_EDGE, members, None, draft.fine_plant_of, draft.FINE_RECORD)
        summary = out.getvalue()
        self.assertEqual((len(group), sum(r["segments"] for r in group)), (count, 4 * count))
        spacing = (1.0 / self.fixture.t_cycle) / plant.PAD
        names = {"7k": "7 to 20 kHz", "20k": "20 to 60 kHz", "60k": "60 to 200 kHz", "200k": "200 to 600 kHz", "600k": "600 kHz to 1.8 MHz"}
        for tag, _, _ in plant.BANDS:
            cells = [names[tag]]
            pattern = rf"(?m)^ +{tag} +"
            for key in ("rising", "falling", "fundamental", "duty"):
                level, sem = self.expected_pool([r[f"{key}_{tag}"] for r in group])
                cells.append(f"{level:.2f} ± {sem:.2f}")
                level_cell = re.escape(f"{level:.2f} +- {sem:.2f}")
                pattern += rf"{key} +{level_cell} *"
            nominal, _ = self.expected_pool([r[f"nominal_{tag}"] for r in group])
            cells.append(f"{nominal:.2f}")
            differences = [r[f"fundamental_{tag}_minus_nominal"] for r in group]
            mean, error = self.expected_residual(differences)
            residual_cell = re.escape(f"{mean:+.2f} +- {error:.2f}")
            nominal_cell = re.escape(f"{nominal:.2f}")
            self.assertRegex(summary, pattern + rf"\n +pooled nominal +{nominal_cell} +"
                             rf"mean per-record difference \(fundamental\) +{residual_cell}")
            cell = f"{mean:+.2f} ± {error:.2f}"
            cells.append(f"**{cell}**" if tag in ("7k", "20k") else cell)
            cells.append(", ".join(f"{d:+.2f}" for d in differences))
            self.stated(text, "| " + " | ".join(cells) + " |")
            self.assertLess(abs(mean), plant.TOLERANCE_DB, tag)
        self.stated(text, *(f"**{mean:+.2f} ± {error:.2f}**" for mean, error in self.STATED["band"]))
        # The ENBW-based estimate of the independent bins in the two lowest bands. The archived per-record error comes from the same
        # formula, so the comparison is a consistency check of the arithmetic and says nothing about statistical independence.
        counts = []
        for tag in ("7k", "20k"):
            band = next(b for b in plant.BANDS if b[0] == tag)
            counts.append(round(plant.independent(plant.bins_of(band, spacing), draft.edges.OFFSET_PERIODS, 4 * count)))
            row = self.recorded(draft.FINE_EDGE)[new[0]["unit"]]
            self.assertAlmostEqual(4.343 / math.sqrt(plant.independent(plant.bins_of(band, spacing), draft.edges.OFFSET_PERIODS, 4)),
                                   float(row[f"band_fundamental_{tag}_se_db"]), delta=0.006)
        self.assertEqual(tuple(counts), self.STATED["bins"])
        self.stated(text, f"{4 * count} segments that hold an estimated {counts[0]} and {counts[1]} independent bins", f"### The bands, {4 * count} segments")
        # The line of section 33 at the beat of each carrier with the deck's step, on both edges of every record.
        archived_edges = self.recorded(draft.FINE_EDGE)
        rows = [archived_edges[row["unit"]] for row in every]
        for row in rows:
            self.assertEqual((row["steps"], row["segments"]), ("800", "4"))
            # The table's carrier is printed to 0.1 Hz, which the beat of 800 steps a cycle carries to 40 Hz.
            beat = 800 * abs(1.0 / self.fixture.t_cycle - float(row["carrier_hz"]))
            self.assertLess(abs(beat - int(row["beat_hz"])), 45.0)
            self.assertLess(abs(beat - int(row["line_falling_hz"])), 2400.0)
        beats = [int(r["beat_hz"]) for r in rows]
        self.stated(text, f"the {word} beats are {min(beats):,} to {max(beats):,} Hz")
        for edge in ("rising", "falling"):
            usual = [float(r[f"line_{edge}_dbc_hz"]) for r in rows if int(r[f"line_{edge}_hz"]) == 67383]
            self.assertGreater(len(usual), 0.7 * count)
            self.stated(text, f"at {max(usual):.2f} to {min(usual):.2f} dBc/Hz")
        # The deck's margin under the plant at this step, as sections 40 and 41 state it.
        self.stated(text, "35 dB under the plant and 20 dB under the -136.59")

    def test_the_pool_ran_on_the_fleet_a_reclamation_took_another_and_the_rest_were_refused(self):
        draft = self.draft
        text, new = self.section(), self.found(self.NEW)
        job, ident = self.POOL
        self.stated(text, f"| `{job}` | `{ident}` | `simlong` | m6i.4xlarge | 5 | ")
        lost, lost_id, elapsed = self.RECLAIMED
        self.stated(text, f"| `{lost}` | `{lost_id}` | `simlong` | m6i.4xlarge | 5 | ", f"`interrupted` at {elapsed} s",
                    "spot reclamation notice received; job did not complete")
        self.assertEqual(tuple(draft.FINE_JOBS[lost]), tuple(draft.fine_unit(r) for r in range(1, 6)))
        words = {3: "three", 4: "four", 5: "five"}
        for pool, refused_id, asks in self.REFUSED:
            prefix = f"| `{pool}` | `{refused_id}` | `simlong` | — | 5 |"
            self.assertRegex(text, re.escape(prefix) + rf"[^\n]+\| `batch_no_capacity` at {words[asks]} asks")
        self.stated(text, "`--wait-for-capacity 600`")
        # The host's units ran through the harness's own path, and their rows are in the table once.
        for r in self.HOST:
            self.stated(text, f"| `fine probe {draft.fine_unit(r)}` | — | local (`klt sim --backend local`) | `loom-crew-5` | 1 | ")
        # The host's record names the digest its unit's export is to be held to when the reclaimed pool runs.
        for r in self.HOST:
            row = self.found((r,))[0]
            self.assertEqual(draft.fine_job_of(row["unit"]), self.RECLAIMED[0])
            self.stated(text, f"realization {r}'s is `{row['jit_sha256']}`")
        # Every pool's decks compose to the digests the table carries for the units it holds from them, the host's among them.
        for row in self.found((1, 2, *self.NEW)):
            self.assertEqual(noise.hashlib.sha256(draft.fine_deck(row["unit"]).encode()).hexdigest()[:16], row["deck_sha256"])


class DraftPlantFineTwenty(unittest.TestCase):
    """Section 43 pools twenty shifted records of the planted control at T/800."""

    THIRTEEN = (1, 2, 3, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)
    # The realizations this section records; those of them read on this host through ``fine probe``; the pool the fleet ran; the pool it admitted last, with the time it
    # launched; every refused submission, with the launch attempts its wait budget allowed; the host the probes ran on; the records within a decibel of the row's limit.
    NEW = (4, 5, 6, 7, 8, 9, 10)
    HOST = (4, 5)
    RAN = (("draft-800-b", "klt-sim-5064be08ae5d"),)
    LATE = ("draft-800-a", "klt-sim-2136786c0839", "20:26:33")   # admitted at the fourth ask of its fifth submission
    REFUSED = (("draft-800-a", "klt-sim-a6c7c5a4a48a", 6), ("draft-800-a", "klt-sim-5abfadbe0082", 6), ("draft-800-a", "klt-sim-749e06a8a44b", 6),
               ("draft-800-a", "klt-sim-87781b076801", 6), ("draft-800-b", "klt-sim-b19d03e96d8a", 6), ("draft-800-b", "klt-sim-b710fecd9c2a", 6))
    WORD = "twenty"
    HOSTNAME = "loom-crew-10"
    NEAR = [11, 19]
    # What the section states of the records its tables hold: the pooled level of every record with its standard
    # error, the 95 % range of the pooled power, the mean of the per-record differences from the closed form with its
    # own, the margins by which the records stand over the row's limit, the mean of the two edges less the closed form
    # in the two lowest bands, the same at the first three discrete offsets, and the independent bins the two lowest
    # bands hold over every segment.
    STATED = dict(pooled=(-120.12, 0.73), range=(0.61, 1.48), mean=(-1.76, 0.97), over=(0.03, 14.4), band=((0.80, 0.27), (0.13, 0.17)),
                  offsets=(0.81, 0.54, -0.54, 0.67, 0.46, 0.43), bins=(293, 879), dof=0.97)

    @staticmethod
    def recorded(path):
        with path.open() as handle:
            return {row["unit"]: row for row in csv.DictReader(handle)}

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("draft_plant", directory / "draft_plant.py")
            cls.draft = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.draft)
        cls.plant, cls.base = cls.draft.plant, cls.draft.base
        cls.fixture = dut.FIXTURES["N"]

    @classmethod
    def section(cls) -> str:
        text = (cls.base.HERE / "README.md").read_text()
        start = text.index("\n## 43. ") + 1
        return text[start:].partition("\n## ")[0].replace("\u2212", "-")

    @classmethod
    def found(cls, realizations) -> list[dict]:
        """The committed rows for the given realizations, in their order."""
        rows = cls.recorded(cls.draft.FINE_RECORD)
        return [rows[cls.draft.fine_unit(r)] for r in realizations]

    @classmethod
    def every(cls) -> list[dict]:
        """The twenty records pooled in section 43, in realization order."""
        return cls.found(sorted((*cls.THIRTEEN, *cls.NEW)))

    @staticmethod
    def expected_pool(levels) -> tuple[float, float]:
        powers = [10.0 ** (level / 10.0) for level in levels]
        power = sum(powers) / len(powers)
        sem = stdev(powers) / math.sqrt(len(powers))
        return 10.0 * math.log10(power), 10.0 * sem / (power * math.log(10.0))

    @staticmethod
    def expected_residual(differences) -> tuple[float, float]:
        return sum(differences) / len(differences), stdev(differences) / math.sqrt(len(differences))

    def stated(self, text: str, *phrases: str) -> None:
        """The section carries each phrase, or names the one it lacks."""
        for phrase in phrases:
            self.assertTrue(phrase in text, phrase)

    def test_the_new_records_are_bound_to_the_committed_rows(self):
        draft, base = self.draft, self.base
        new, every, text = self.found(self.NEW), self.every(), self.section()
        # The twenty realizations in the four sections: sections 40 to 42's thirteen and this section's, the host's among them.
        self.assertEqual(draft.FINE_READ, (1, 11, 12, 13, 14, 15))
        self.assertEqual(draft.FINE_REST, (2, 3, 4, 5, 6, 7, 8, 9, 10, 16, 17, 18, 19, 20))
        self.assertEqual(sorted((*draft.FINE_READ, *draft.FINE_REST)), list(range(1, noise.MIN_SPECTRA + 1)))
        self.assertEqual([int(r["unit"][-2:]) for r in new], list(self.NEW))
        self.assertEqual([int(r["unit"][-2:]) for r in every], list(range(1, noise.MIN_SPECTRA + 1)))
        self.assertTrue(set(self.HOST) <= set(self.NEW))
        # The fleet's new records are the unread members of the pool that ran; the host's are the unread members of the pool admitted last.
        ran = tuple(r for r in range(1, 21) if draft.fine_job_of(draft.fine_unit(r)) in dict(self.RAN))
        self.assertEqual(tuple(r for r in self.NEW if r not in self.HOST), tuple(r for r in ran if r in self.NEW))
        self.assertEqual([draft.fine_job_of(r["unit"]) for r in new if int(r["unit"][-2:]) in self.HOST], [self.LATE[0]] * len(self.HOST))
        self.assertTrue(set(dict(self.RAN)) <= set(draft.FINE_CAMPAIGN.long))
        for row in new:
            unit = row["unit"]
            self.assertEqual(row["status"], "pass")
            accepted, rejected = (f"{int(row[key]):,}" for key in ("accepted", "rejected"))
            cells = (f"`{unit}`", f"{float(row['unit_s']):.0f}", "yes", f"{float(row['period_change_ppm']):+.3f}", row["swing_v"], row["irms_ma"],
                     f"{row['raw_rms_ps']} / {row['filtered_rms_ps']}", f"{accepted} / {rejected}",
                     f"`{row['deck_sha256']}` / `{row['jit_sha256']}` / `{row['ss_sha256']}`")
            self.stated(text, "| " + " | ".join(cells) + " |")
            # Settled at the operating point of sections 40 to 42's thirteen, with one spectrum of the row's ENBW, from the deck
            # this module composes, inside the unit bound.
            self.assertEqual(row["settled"], "True")
            self.assertLess(abs(float(row["period_change_ppm"])), 1.0)
            self.assertEqual((row["spectra"], row["enbw_hz"]), ("1", "986.842"))
            self.assertEqual(row["deck_sha256"], noise.hashlib.sha256(draft.fine_deck(unit).encode()).hexdigest()[:16])
            self.assertEqual(noise.deck_sources(draft.fine_deck(unit)), ())
            self.assertLess(float(row["unit_s"]), base.LONG_UNIT_S)
            # The fleet's units ran in the time of section 40's, and this host ran its two faster than the fleet's fastest there.
            if int(unit[-2:]) in self.HOST:
                self.assertLess(float(row["unit_s"]), 3172.096)
            else:
                self.assertLess(float(row["unit_s"]), 3260.0)
            # Every record is over the limit, and the limit rejects it.
            self.assertEqual(row["limit_rejects"], "True")
            self.assertEqual(noise.check_phase_noise(float(row["l_dbc_hz"]), True, enabled=True), "fail")
            self.assertGreater(float(row["l_dbc_hz"]), noise.L_LIMIT)
            self.assertAlmostEqual(float(row["row_minus_nominal_db"]), float(row["l_dbc_hz"]) - float(row["nominal_dbc_hz"]), delta=0.01)
        # Sections 40 to 42's thirteen are the rows they recorded, by their exports and their run times.
        thirteen = self.found(self.THIRTEEN)
        self.assertEqual([r["jit_sha256"] for r in thirteen], ["e7b99bc537df9e8c", "56dca4695c5ff899", "a0973f85fb1412be", "e79cc3b16f7317ca",
                                                              "c51a2bdeb34aaf08", "006cb2b7821c3371", "9366a7e893496a8f", "8f7b8cab7b3935ad",
                                                              "cbf8697a14bdba6b", "e2b924a9dae93394", "275d26155926c32d", "20792b9b248fcc52",
                                                              "3b8f7812ba6f8b7b"])
        self.assertEqual([r["unit_s"] for r in thirteen[:3]], ["5296.302", "5623.397", "5389.938"])
        self.stated(text, "Sections 40 to 42's thirteen rows are read from the tables as they recorded them", "nothing of those sections is changed",
                    "and this section pools every record")

    def test_white_jitter_comparisons_at_the_recorded_carrier(self):
        section = self.section()
        rows = self.every()
        carrier = sum(float(row["carrier_hz"]) for row in rows) / len(rows)
        comparisons = re.findall(r"(-\d+) dBc/Hz at ([\d.]+) ps", section)
        for level, rms_ps in comparisons:
            with self.subTest(floor_dbc_hz=level):
                self.assertAlmostEqual(self.plant.sustaining.floor(float(rms_ps), carrier),
                                       float(level), delta=0.001)
        self.assertCountEqual([level for level, _ in comparisons], ["-120", "-140"])
        self.assertIn(f"{carrier:,.2f} Hz", section)

    def test_every_record_is_pooled_in_the_row_s_own_bin(self):
        every, text, word = self.every(), self.section(), self.WORD
        count = len(every)
        self.stated(text, *(f"| {int(row['unit'][-2:])} | {row['carrier_hz']} | {row['l_dbc_hz']} | {row['nominal_dbc_hz']} | "
                            f"{row['row_minus_nominal_db']} | yes |" for row in every))

        def records(rows):
            return [
                {
                    "offset_hz": noise.OFFSET,
                    "segment_s": noise.HANN_ENBW / float(row["enbw_hz"]),
                    "spectra": int(row["spectra"]),
                    **{key: float(row[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")},
                }
                for row in rows
            ]

        pooled = noise.phase_ensemble(records(every))
        self.assertEqual((pooled["records"], pooled["spectra"]), (count, noise.MIN_SPECTRA))
        self.assertLessEqual(pooled["enbw_hz"], noise.ENBW_MAX)
        # The stated uncertainty is first-order in the linear powers, worked from the CSV apart from the ensemble's upper-side figure.
        levels = lambda rows: [10.0 * math.log10(float(r["s_phi"]) / 2.0) for r in rows]  # noqa: E731
        level, error = self.expected_pool(levels(every))
        self.assertAlmostEqual(level, pooled["l_dbc_hz"])
        self.assertEqual((round(level, 2), round(error, 2)), self.STATED["pooled"])
        Word = word.capitalize()
        R7 = {6: "six", 7: "seven"}
        self.stated(text, f"**{level:.2f} ± {error:.2f} dBc/Hz**",
                    f"{abs(pooled['l_dbc_hz'] + 120):.2f} dB {'under' if pooled['l_dbc_hz'] < -120 else 'over'} the closed form",
                    f"**In the row's own bin, at the step of the row's records, {word} spectra")
        excess = pooled["l_dbc_hz"] - noise.L_LIMIT
        self.assertGreater(excess, 0)
        paragraphs = (self.base.HERE.parent / "README.md").read_text().replace("−", "-").split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#43-" in p)
        for report in (text, overview):
            margins = re.findall(r"([+-]?\d+\.\d+) dB above the limit of (-?\d+) dBc/Hz", report)
            self.assertEqual(set(margins), {(f"{excess:.2f}", f"{noise.L_LIMIT:.0f}")})
            self.stated(report, "independence at +10 kHz is unverified", "draft qualification remains `incomplete`")
        self.stated(text, f"**{Word} spectra read the plant at {level:.2f} ± {error:.2f} dBc/Hz.**")
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            self.draft.row_table({row["unit"]: row for row in every}, self.draft.FINE_RECORD,
                                 tuple(row["unit"] for row in every), 800)
        self.stated(out.getvalue(), f"pooled: L = {level:.2f} +- {error:.2f} dBc/Hz",
                    f"L - limit = {excess:+.2f} dB", "count and ENBW met: True", "independence at +10 kHz unverified")
        # Section 42's thirteen pool to what it read, from their own rows.
        thirteen = noise.phase_ensemble(records(self.found(self.THIRTEEN)))
        thirteen_error = self.expected_pool(levels(self.found(self.THIRTEEN)))[1]
        self.assertEqual((round(thirteen["l_dbc_hz"], 2), round(thirteen_error, 2)), (-120.55, 0.81))
        self.stated(text, "-120.55 ± 0.81 dBc/Hz recomputed from their own rows",
                    f"{R7[len(self.NEW)]} new records move the pooled level by {pooled['l_dbc_hz'] - thirteen['l_dbc_hz']:+.2f} dB")
        # The reference range and theoretical SEM assume independent periodograms.
        low, high = DraftPlantFine.range_of(count)
        self.assertEqual((round(low, 2), round(high, 2)), self.STATED["range"])
        self.assertTrue(low <= 10 ** (pooled["l_dbc_hz"] / 10) / 1e-12 <= high)
        self.stated(text, f"{low:.2f} to {high:.2f} of the true power", f"observed pooled power is {10 ** (pooled['l_dbc_hz'] / 10) / 1e-12:.2f} of the closed form's")
        theoretical_error = (10.0 / math.log(10)) / math.sqrt(count)
        self.assertEqual(round(theoretical_error, 2), self.STATED["dof"])
        self.stated(text, f"observed record-to-record scatter gives {error:.2f} dB first-order standard error")
        for report in (text, overview):
            self.stated(report, f"independent-periodogram model predicts {theoretical_error:.2f} dB")
        # The records scatter about the plant as bins of two degrees of freedom do.
        differences = [float(r["row_minus_nominal_db"]) for r in every]
        mean, error = self.expected_residual(differences)
        self.assertEqual((round(mean, 2), round(error, 2)), self.STATED["mean"])
        self.stated(text, f"{mean:+.2f} ± {error:.2f} dB in the mean", f"{min(differences):+.2f} to {max(differences):+.2f} dB from it")
        # Every record is over the limit, by the margins the section lists (a margin under a tenth of a decibel keeps its hundredths), and the
        # near ones are named.
        margin = lambda x: f"{x:.2f}" if x < 0.1 else f"{x:.1f}"  # noqa: E731
        over = sorted(float(r["l_dbc_hz"]) - noise.L_LIMIT for r in every)
        self.assertEqual((round(over[0], 2), round(over[-1], 1)), self.STATED["over"])
        self.stated(text, f"{margin(over[0])} to {margin(over[-1])} dB over -130", "by " + ", ".join(margin(o) for o in over[:-1]) + f" and {margin(over[-1])} dB")
        within_one_db = sorted(int(r["unit"][-2:]) for r in every if float(r["l_dbc_hz"]) - noise.L_LIMIT < 1.0)
        self.assertEqual(within_one_db, sorted(self.NEAR))
        self.stated(text, "This list replaces that of section 42.")

    def test_shifted_windows_leave_independence_unverified(self):
        plants = [entry["plant"] for entry in self.draft.fine_options().values()]
        self.assertEqual({plant.stream for plant in plants}, {5})
        self.assertEqual(len({plant.shift for plant in plants}), noise.MIN_SPECTRA)
        self.assertIn("shifted windows of stream 5", self.section())

        # Negative control: repeat one spectrum. This meets count and ENBW
        # even though the pool has only one realization.
        row = self.every()[0]
        unit = row["unit"]
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            self.draft.row_table({unit: row}, self.draft.FINE_RECORD, (unit,) * noise.MIN_SPECTRA, 800)
        self.stated(out.getvalue(), "count and ENBW met: True", "independence at +10 kHz unverified")

    def test_the_row_s_window_is_the_one_the_estimator_reads(self):
        # The extractor's own settings at the deck's export step: the decimated rate, the settling samples and the segment.
        text = self.section()
        for row in self.every():
            carrier, step = float(row["carrier_hz"]), 52.0833e-12  # the deck's export step as written, T/800 rounded
            blocks = max(1, round(0.5 / (carrier * step)))
            rate = 1.0 / (blocks * step)
            rate /= max(1, round(rate / (10.0 * noise.OFFSET)))
            settle = noise.FILTER_SETTLE_TAU / (2.0 * math.pi) * (1.0 / (noise.MIX_FILTER * carrier) + 1.0 / (noise.FD_FILTER * rate))
            discarded = math.ceil(settle * rate)
            samples = math.ceil(noise.HANN_ENBW * rate / noise.ENBW_MAX) + 1
            self.assertEqual((round(rate), discarded, samples), (100000, 22, 152))
            # The archived ENBW is that segment's.
            self.assertAlmostEqual(float(row["enbw_hz"]), noise.HANN_ENBW * rate / samples, delta=0.05)
        self.stated(text, "to 100 kHz, discards its first 22 samples (0.22 ms", "the next 152 (1.52 ms, 986.8 Hz ENBW)")

    def test_pooled_edge_spectra_and_per_record_residuals_use_their_own_uncertainties(self):
        draft, plant = self.draft, self.plant
        every, new, text, word = self.every(), self.found(self.NEW), self.section(), self.WORD
        tags = ("10k", "30k", "100k", "1000k")
        self.assertEqual({row["near_segments"] for row in every}, {"4"})
        self.stated(text, "Mean of the two edges (4 segments) | Rising edge (segment 1) | Half their distance (4 segments)",
                    "eight degrees of freedom per phase or pulse-width bin")
        for row in new:
            four = lambda prefix: " / ".join(row[f"{prefix}_{tag}_dbc_hz"] for tag in tags)  # noqa: E731
            self.stated(text, f"| `{row['unit']}` | {four('nominal')} | {four('phase')} | {four('rising')} | {four('duty')} |")

        row7, row6 = self.found((7, 6))
        delta7, delta6 = (float(r["rising_10k_dbc_hz"]) - float(r["nominal_10k_dbc_hz"]) for r in (row7, row6))
        self.stated(text, f"first-segment rising edge is {delta7:+.2f} dB above nominal for realization 7 "
                    f"and {delta6:+.2f} dB above nominal for realization 6")

        def levels(key, tag):
            return [float(row[f"{key}_{tag}_dbc_hz"]) for row in every]

        def residual(key, tag):
            differences = [level - nominal for level, nominal in zip(levels(key, tag), levels("nominal", tag))]
            return self.expected_residual(differences)

        keys = ("phase", "rising", "duty")
        pooled = {key: [self.expected_pool(levels(key, tag)) for tag in tags] for key in (*keys, "nominal")}
        nominal = " / ".join(f"{mean:.2f}" for mean, _ in pooled["nominal"])
        pooled_cells = [" / ".join(f"{mean:.2f} ± {error:.2f}" for mean, error in pooled[key]) for key in keys]
        self.stated(text, f"| pooled, the {word} | {nominal} | " + " | ".join(pooled_cells) + " |")

        pooled_delta = {
            key: [measured - reference for (measured, _), (reference, _) in zip(pooled[key], pooled["nominal"])]
            for key in ("phase", "rising")
        }
        delta_cells = [" / ".join(f"{delta:+.2f}" for delta in pooled_delta[key]) for key in pooled_delta]
        self.stated(text, "| Pooled level - pooled nominal | | " + " | ".join(delta_cells) + " | |")

        residuals = {key: [residual(key, tag) for tag in tags] for key in ("phase", "rising")}
        residual_cells = [" / ".join(f"{mean:+.2f} ± {error:.2f}" for mean, error in residuals[key]) for key in residuals]
        self.stated(text, "| Mean per-record difference | | " + " | ".join(residual_cells) + " | |")
        self.assertEqual(tuple(round(x, 2) for pair in residuals["phase"][:3] for x in pair), self.STATED["offsets"])
        for tag, (mean, _), delta in zip(tags[:3], residuals["phase"], pooled_delta["phase"]):
            self.assertLess(abs(mean), plant.TOLERANCE_DB, tag)
            self.assertLess(abs(delta), plant.TOLERANCE_DB, tag)
        mean, error = residuals["phase"][0]
        self.stated(text, f"**At +10 kHz the mean per-record difference is {mean:+.2f} ± {error:.2f} dB**")
        mean, error = residuals["phase"][-1]
        delta = pooled_delta["phase"][-1]
        self.assertLess(abs(mean), plant.TOLERANCE_DB)
        above = sum(d > 0.0 for d in [a - b for a, b in zip(levels("phase", "1000k"), levels("nominal", "1000k"))])
        self.stated(text, f"At +1 MHz the pooled difference is {delta:+.2f} dB, "
                    f"{'beyond' if abs(delta) > plant.TOLERANCE_DB else 'within'} ±{plant.TOLERANCE_DB} dB, "
                    f"and the mean per-record difference is {mean:+.2f} ± {error:.2f} dB, with {above} of the {word} records above the plant")
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            draft.near_table({row["unit"]: row for row in every}, tuple(row["unit"] for row in every), "test plant", True)
        summary = out.getvalue()
        self.stated(summary, "phase and pulse width (duty): up to four 10,000-cycle segments averaged in power",
                    "rising edge: first 10,000-cycle segment")
        for key in keys:
            for index, (tag, (level, sem)) in enumerate(zip(tags, pooled[key])):
                level_cell = re.escape(f"{level:.2f} +- {sem:.2f}")
                pattern = rf"{key}\s+{tag[:-1]} kHz\s+pooled\s+{level_cell}"
                if key in residuals:
                    mean, error = residuals[key][index]
                    difference_cell = re.escape(f"{pooled_delta[key][index]:+.2f}")
                    residual_cell = re.escape(f"{mean:+.2f} +- {error:.2f}")
                    pattern += rf".*pooled difference\s+{difference_cell}\s+mean per-record difference\s+{residual_cell}"
                self.assertRegex(summary, pattern)

        # The pulse width carries a tenth of the plant at every offset.
        for (duty, _), (reference, _) in zip(pooled["duty"], pooled["nominal"]):
            self.assertTrue(7.0 < reference - duty < 13.0)

    def test_pooled_bands_and_per_record_residuals_use_their_own_uncertainties(self):
        draft, plant = self.draft, self.plant
        every, text, word = self.every(), self.section(), self.WORD
        count = len(every)
        members = tuple(row["unit"] for row in every)
        bands = draft.band_rows(draft.FINE_EDGE, planted=members, source_of=draft.fine_plant_of, record=draft.FINE_RECORD)
        group = [bands[unit] for unit in members]
        with patch.object(sys, "stdout", new=io.StringIO()) as out:
            draft.band_table(draft.FINE_EDGE, members, None, draft.fine_plant_of, draft.FINE_RECORD)
        summary = out.getvalue()
        self.assertEqual((len(group), sum(r["segments"] for r in group)), (count, 4 * count))
        spacing = (1.0 / self.fixture.t_cycle) / plant.PAD
        names = {"7k": "7 to 20 kHz", "20k": "20 to 60 kHz", "60k": "60 to 200 kHz", "200k": "200 to 600 kHz", "600k": "600 kHz to 1.8 MHz"}
        for tag, _, _ in plant.BANDS:
            cells = [names[tag]]
            pattern = rf"(?m)^ +{tag} +"
            for key in ("rising", "falling", "fundamental", "duty"):
                level, sem = self.expected_pool([r[f"{key}_{tag}"] for r in group])
                cells.append(f"{level:.2f} ± {sem:.2f}")
                level_cell = re.escape(f"{level:.2f} +- {sem:.2f}")
                pattern += rf"{key} +{level_cell} *"
            nominal, _ = self.expected_pool([r[f"nominal_{tag}"] for r in group])
            cells.append(f"{nominal:.2f}")
            differences = [r[f"fundamental_{tag}_minus_nominal"] for r in group]
            mean, error = self.expected_residual(differences)
            residual_cell = re.escape(f"{mean:+.2f} +- {error:.2f}")
            nominal_cell = re.escape(f"{nominal:.2f}")
            self.assertRegex(summary, pattern + rf"\n +pooled nominal +{nominal_cell} +"
                             rf"mean per-record difference \(fundamental\) +{residual_cell}")
            cell = f"{mean:+.2f} ± {error:.2f}"
            cells.append(f"**{cell}**" if tag in ("7k", "20k") else cell)
            cells.append(", ".join(f"{d:+.2f}" for d in differences))
            self.stated(text, "| " + " | ".join(cells) + " |")
            self.assertLess(abs(mean), plant.TOLERANCE_DB, tag)
        self.stated(text, *(f"**{mean:+.2f} ± {error:.2f}**" for mean, error in self.STATED["band"]))
        # The ENBW-based estimate of the independent bins in the two lowest bands. The archived per-record error comes from the same
        # formula, so the comparison is a consistency check of the arithmetic and says nothing about statistical independence.
        counts = []
        new = self.found(self.NEW)
        for tag in ("7k", "20k"):
            band = next(b for b in plant.BANDS if b[0] == tag)
            counts.append(round(plant.independent(plant.bins_of(band, spacing), draft.edges.OFFSET_PERIODS, 4 * count)))
            row = self.recorded(draft.FINE_EDGE)[new[0]["unit"]]
            self.assertAlmostEqual(4.343 / math.sqrt(plant.independent(plant.bins_of(band, spacing), draft.edges.OFFSET_PERIODS, 4)),
                                   float(row[f"band_fundamental_{tag}_se_db"]), delta=0.006)
        self.assertEqual(tuple(counts), self.STATED["bins"])
        self.stated(text, f"{4 * count} segments that hold an estimated {counts[0]} and {counts[1]} independent bins", f"### The bands, {4 * count} segments")
        # The line of section 33 at the beat of each carrier with the deck's step, on both edges of every record.
        archived_edges = self.recorded(draft.FINE_EDGE)
        rows = [archived_edges[row["unit"]] for row in every]
        for row in rows:
            self.assertEqual((row["steps"], row["segments"]), ("800", "4"))
            # The table's carrier is printed to 0.1 Hz, which the beat of 800 steps a cycle carries to 40 Hz.
            beat = 800 * abs(1.0 / self.fixture.t_cycle - float(row["carrier_hz"]))
            self.assertLess(abs(beat - int(row["beat_hz"])), 45.0)
            self.assertLess(abs(beat - int(row["line_falling_hz"])), 2400.0)
        beats = [int(r["beat_hz"]) for r in rows]
        self.stated(text, f"the {word} beats are {min(beats):,} to {max(beats):,} Hz")
        for edge in ("rising", "falling"):
            usual = [float(r[f"line_{edge}_dbc_hz"]) for r in rows if int(r[f"line_{edge}_hz"]) == 67383]
            # The bin most records' line falls in on that edge: its level span is what the section quotes.
            self.assertGreaterEqual(len(usual), 0.6 * count)
            self.stated(text, f"at {max(usual):.2f} to {min(usual):.2f} dBc/Hz")
        # The deck's margin under the plant at this step, as sections 40 to 42 state it.
        self.stated(text, "35 dB under the plant and 20 dB under the -136.59")

    def test_one_pool_ran_on_the_fleet_another_was_admitted_late_and_the_probes_ran_on_this_host(self):
        draft = self.draft
        text = self.section()
        job, ident = self.RAN[0]
        self.stated(text, f"| `{job}` | `{ident}` | `simlong` | m6i.4xlarge | 5 | ")
        late, late_id, launched = self.LATE
        self.stated(text, f"| `{late}` | `{late_id}` | `simlong` | m6i.4xlarge | 5 | {launched} | ")
        words = {3: "three", 4: "four", 5: "five", 6: "six"}
        for pool, refused_id, asks in self.REFUSED:
            prefix = f"| `{pool}` | `{refused_id}` | `simlong` | — | 5 |"
            self.assertRegex(text, re.escape(prefix) + rf"[^\n]+\| `batch_no_capacity` at {words[asks]} asks")
        self.stated(text, "`--wait-for-capacity 600`")
        # The host's units ran through the harness's own path, one at a time, and their rows are in the table once.
        for r in self.HOST:
            self.stated(text, f"| `fine probe {draft.fine_unit(r)}` | — | local (`klt sim --backend local`) | `{self.HOSTNAME}` | 1 | ")
        # The host's records belong to the pool admitted last, and the section names the digests their exports are to be held to.
        for r in self.HOST:
            row = self.found((r,))[0]
            self.assertEqual(draft.fine_job_of(row["unit"]), late)
            self.stated(text, f"`{row['deck_sha256']}` / `{row['jit_sha256']}` / `{row['ss_sha256']}`")
        # The pool admitted last ran the five host records' decks again, and its exports are held to their rows.
        self.stated(text, "`fine held draft-800-a` reads realizations 1 to 5 held to the fleet's exports")
        # Every pool's decks compose to the digests the table carries for the units it holds from them, the host's among them.
        for row in self.found((1, 2, 3, *self.NEW)):
            self.assertEqual(noise.hashlib.sha256(draft.fine_deck(row["unit"]).encode()).hexdigest()[:16], row["deck_sha256"])
        # Realizations 1 to 5 are the five members of the pool admitted last: the first three read on slower hosts (sections 40 to 42), the last two on this one.
        hosts = self.found((1, 2, 3, 4, 5))
        self.assertEqual([draft.fine_job_of(r["unit"]) for r in hosts], [late] * 5)
        self.assertTrue(all(float(r["unit_s"]) < 3172.096 for r in hosts[-2:]) and all(float(r["unit_s"]) > 3258.107 for r in hosts[:3]))

class ShiftedWindows(unittest.TestCase):
    """The twenty shifted windows of the planted control are independent at +10 kHz: the noise record's section 44,
    which reads the twenty collected records through the estimator's own demodulation, the plant's stream at the same
    windows and 160 disjoint windows of it, and the two controls."""

    STRIDE_LAGS = (1, 2, 3, 5, 10)
    LATTICE_LAGS = (1, 2, 10, 50)
    BINS_KHZ = ("4.61", "7.24", "12.50", "15.13", "17.76", "20.39")
    FIRST_STREAM = tuple(f"s{r:02d}" for r in range(1, 21))

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("shifted_windows", directory / "shifted_windows.py")
            cls.windows = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.windows)
        cls.draft, cls.base = cls.windows.draft, cls.windows.base
        cls.records, cls.stream = cls.windows.records(), cls.windows.stream()
        cls.fine = cls.base.recorded(cls.draft.FINE_RECORD)

    @classmethod
    def section(cls) -> str:
        text = (cls.base.HERE / "README.md").read_text()
        start = text.index("\n## 44. ") + 1
        return text[start:].partition("\n## ")[0].replace("\u2212", "-")

    def stated(self, text: str, *phrases: str) -> None:
        """The text carries each phrase, or names the one it lacks."""
        for phrase in phrases:
            self.assertTrue(phrase in text, phrase)

    def coefficients(self, table: dict, order: tuple[str, ...], name: str, side: str = "") -> list[complex]:
        return self.windows.column(table, order, name, side)

    def group(self, table: dict, order: tuple[str, ...]) -> list[list[complex]]:
        return self.windows.group(table, order)

    def test_phase_segments_is_the_record_phase_noise_reads(self):
        t, y = _phased_clock(1e6, 2e-12, 8e-3, 3.3, seed=7)
        result, record = noise.phase_noise(t, y, 1.65), noise.phase_segments(t, y, 1.65)
        self.assertEqual([record[k] for k in ("carrier_hz", "offset_hz", "enbw_hz", "segment_s", "spectra")],
                         [result[k] for k in ("carrier_hz", "offset_hz", "enbw_hz", "segment_s", "spectra")])
        self.assertEqual(noise._read_spectrum(record, noise.OFFSET), (result["s_phi"], result["l_dbc_hz"]))
        self.assertEqual((result["qualified"], record["qualified"]), (result["spectra"] >= noise.MIN_SPECTRA,) * 2)
        self.assertEqual(len(record["segments"]), result["spectra"])
        self.assertTrue(all(len(seg) == round(record["segment_s"] * record["fs_hz"]) for seg in record["segments"]))
        # Each segment is detrended: no constant or slope is left in it.
        for seg in record["segments"]:
            self.assertAlmostEqual(sum(seg), 0.0, delta=1e-9)
            self.assertAlmostEqual(sum(i * v for i, v in enumerate(seg)), 0.0, delta=1e-7)
        # The segment's coefficient is the spectrum before the two responses the estimator divides back out.
        window, fs = noise._hann(len(record["segments"][0])), record["fs_hz"]
        psd = sum(2.0 * abs(noise.segment_coefficient(seg, window, fs, noise.OFFSET)) ** 2
                  for seg in record["segments"]) / (len(record["segments"]) * fs * sum(w * w for w in window))
        self.assertTrue(1.0 < result["s_phi"] / psd < 3.0, result["s_phi"] / psd)
        self.assertAlmostEqual(noise._segment_psd(record["segments"][0], window, fs, noise.OFFSET),
                               2.0 * abs(noise.segment_coefficient(record["segments"][0], window, fs, noise.OFFSET)) ** 2
                               / (fs * sum(w * w for w in window)))
        # A record without a spectrum returns the same header and no segment; unequal records are refused.
        for t, y in (([], []), ([0.0], [1.65]), ([0.0, 1e-6, 2e-6], [1.65, 1.65, 1.65])):
            empty = noise.phase_segments(t, y, 1.65)
            self.assertEqual((empty["spectra"], empty["segments"], empty["qualified"]), (0, [], False))
            bare = noise.phase_noise(t, y, 1.65)
            self.assertEqual([empty[k] for k in ("carrier_hz", "offset_hz", "enbw_hz", "segment_s", "spectra", "qualified")],
                             [bare[k] for k in ("carrier_hz", "offset_hz", "enbw_hz", "segment_s", "spectra", "qualified")])
            self.assertEqual((bare["s_phi"], bare["l_dbc_hz"], bare["bins"]), (math.nan, math.nan, 0))
        with self.assertRaises(ValueError):
            noise.phase_segments([0.0], [1.65, 1.7], 1.65)

    def test_the_record_rows_are_the_fine_table_s_own(self):
        windows, table = self.windows, self.records
        self.assertEqual(tuple(table), windows.TWENTY)
        dt = dut.FIXTURES["N"].t_cycle / windows.PER_CYCLE
        start = (round(self.base.T_PHASE_S / dt) - windows.CYCLES * windows.PER_CYCLE) * dt
        window = noise._hann(windows.SEGMENT)
        for unit in windows.TWENTY:
            row, archived = table[unit], self.fine[unit]
            self.assertEqual([row[k] for k in ("l_dbc_hz", "carrier_hz", "enbw_hz", "spectra")],
                             [archived[k] for k in ("l_dbc_hz", "carrier_hz", "enbw_hz", "spectra")])
            self.assertEqual((row["fs_hz"], row["samples"], row["pool"], int(row["realization"])),
                             ("100000.000", str(windows.CYCLES * windows.PER_CYCLE + 1), self.draft.fine_job_of(unit), int(unit[-2:])))
            self.assertAlmostEqual(float(row["first_s"]), start + dt, delta=1e-10)
            self.assertAlmostEqual(float(row["last_s"]), self.base.T_PHASE_S + dt, delta=1e-9)
            fs = float(row["fs_hz"])
            self.assertEqual([f"{f / 1e3:.2f}" for f in windows.frequencies(fs)[1:]], list(self.BINS_KHZ))
            z = self.coefficients(table, (unit,), "offset")[0]
            psd = 2.0 * abs(z) ** 2 / (fs * sum(w * w for w in window))
            self.assertEqual(f"{10.0 * math.log10(psd / 2.0):.2f}", row["offset_dbc_hz"])
            self.assertTrue(1.0 < float(row["l_dbc_hz"]) - float(row["offset_dbc_hz"]) < 3.0)
        # The README's table of the records: the level of each, its power over the twenty's mean, and its coefficient
        # over the quadrature pair of the stream at the same window.
        found = self.coefficients(table, windows.TWENTY, "offset")
        mean = sum(abs(z) ** 2 for z in found) / 20
        ratios = [f / s for f, s in zip(found, self.coefficients(self.stream, windows.REAL, "offset"))]
        for unit, z, ratio in zip(windows.TWENTY, found, ratios):
            cells = (f"`{unit}`", f"{float(table[unit]['l_dbc_hz']):.4f}", f"{abs(z) ** 2 / mean:.3f}", f"{abs(ratio):.4f}",
                     f"{math.degrees(cmath.phase(ratio)):+.1f}")
            self.stated(self.section(), "| " + " | ".join(cells) + " |")
        magnitudes = [abs(r) for r in ratios]
        self.assertEqual((round(sum(magnitudes) / 20, 4), round(stdev(magnitudes) / (sum(magnitudes) / 20), 3)), (0.0466, 0.484))
        self.stated(self.section(), "0.0466 in magnitude and -3.2 ± 19.1 degrees in phase over the twenty",
                    "Eighteen of the twenty stand 0.0248 to 0.0537 times the pair", "stand 0.1268 and 0.0879 times it")

    def test_the_stream_table_is_the_records_windows_and_their_controls(self):
        windows, tables, stride = self.windows, self.stream, noise.REALIZATION_STRIDE
        nt, dt = self.draft.FINE_HOLD, dut.FIXTURES["N"].t_cycle / windows.PER_CYCLE
        self.assertEqual(tuple(tables), (*windows.STRIDE, *windows.LATTICE, "overlap", *self.FIRST_STREAM))
        self.assertEqual((len(windows.STRIDE), len(windows.LATTICE)), (windows.STRIDE_WINDOWS, windows.PACKED))
        # The stream is read to its reach and no further: the last stride window and the last lattice window end below it.
        terms = noise.HELD_HASH[self.draft.plant.STREAM * 4:(self.draft.plant.STREAM + 1) * 4]
        reach = math.ceil(noise.ENGINE_TURNS * math.tau / max(c for c, _ in terms))
        holds = (windows.DISCARD + windows.SEGMENT) * 32_000
        self.assertEqual(reach, 1_349_303_771)
        noise.check_held_reach(nt, self.draft.plant.STREAM, 0, (reach - 0.5) * nt)
        with self.assertRaises(ValueError):
            noise.check_held_reach(nt, self.draft.plant.STREAM, 0, (reach + 0.5) * nt)
        self.assertLess((windows.STRIDE_WINDOWS - 1) * stride + math.floor(1.05e-4 / nt) + holds, reach)
        self.assertGreater((windows.STRIDE_WINDOWS + 1) * stride + math.floor(1.05e-4 / nt) + holds, reach)
        self.assertLess((windows.PACKED - 1) * windows.PACK + holds, reach)
        with self.assertRaises(ValueError):
            noise.check_held_reach(nt, self.draft.plant.STREAM, (windows.STRIDE_WINDOWS + 1) * stride, 2e-3)
        for r, name in enumerate(windows.REAL, 1):
            row, record = tables[name], self.records[windows.TWENTY[r - 1]]
            self.assertEqual((int(row["shift"]), int(row["stream"]), int(row["realization"])), (r * stride, self.draft.plant.STREAM, r))
            self.assertEqual(row["carrier_hz"], record["carrier_hz"])
            self.assertEqual(int(row["first_hold"]), math.floor(float(record["first_s"]) / nt))
        for r, name in zip(range(21, windows.STRIDE_WINDOWS + 1), windows.STRIDE[20:]):
            self.assertEqual((int(tables[name]["shift"]), tables[name]["carrier_hz"], int(tables[name]["first_hold"])),
                             (r * stride, f"{windows.NOMINAL_CARRIER:.3f}", math.floor(1.05e-4 / nt)))
        for k, name in enumerate(windows.LATTICE):
            self.assertEqual((int(tables[name]["shift"]), int(tables[name]["stream"]), tables[name]["realization"]),
                             (k * windows.PACK, self.draft.plant.STREAM, ""))
        self.assertEqual(int(tables["overlap"]["shift"]), stride + windows.OVERLAP)
        self.assertEqual(tables["overlap"]["carrier_hz"], tables["r01"]["carrier_hz"])
        self.assertEqual(int(tables["overlap"]["first_hold"]), int(tables["r01"]["first_hold"]))
        self.assertEqual(windows.SPARSE, 0)
        for r, name in enumerate(self.FIRST_STREAM, 1):
            self.assertEqual((int(tables[name]["shift"]), int(tables[name]["stream"])), (r * stride, windows.SPARSE))
        # The windows of the lattice do not overlap, and a record's window is the row's.
        self.assertGreaterEqual(windows.PACK, holds)
        self.assertEqual((windows.DISCARD, windows.SEGMENT, windows.PER_CYCLE, windows.CYCLES), (22, 152, 800, self.base.PHASE_CYCLES))
        # Every window's coefficient is the quadrature pair of its two sidebands.
        for name in ("offset", *windows.COEFFICIENTS[1:]):
            for row in tables.values():
                upper = complex(float(row[f"{name}_up_re"]), float(row[f"{name}_up_im"]))
                lower = complex(float(row[f"{name}_lo_re"]), float(row[f"{name}_lo_im"]))
                pair = complex(float(row[f"{name}_re"]), float(row[f"{name}_im"]))
                # The table carries nine significant digits a part.
                self.assertLess(abs(pair - windows.quadrature_pair(upper, lower)), 1e-8 * (abs(pair) + abs(upper) + abs(lower)))
        # The unrolled sample is the reference's, on both kinds of stream.
        for stream in (0, 3, 4, 5, 7):
            terms = noise.HELD_HASH[stream * 4:(stream + 1) * 4]
            for n in (0, 1, 999, 50_000_141 * 7 + 3, 1_000_590_000):
                self.assertEqual(windows.held(n, terms, stream >= noise.DENSE_STREAMS), noise.held_sample(n, stream))
        # The bins are four apart: the covariance of a white segment's coefficients at two bins is the squared Hann
        # window's spectrum, which reaches two bins and no further; the one beside the offset is left out.
        window = noise._hann(windows.SEGMENT)
        spectrum = lambda k: sum(w * w * cmath.exp(-2j * math.pi * k * n / windows.SEGMENT) for n, w in enumerate(window))  # noqa: E731
        for k in (1, 2):
            self.assertGreater(abs(spectrum(k)), 1.0)
        for k in (3, 4, 8):
            self.assertAlmostEqual(abs(spectrum(k)), 0.0, delta=1e-12)
        self.assertEqual(windows.BINS, (7, 11, 19, 23, 27, 31))
        self.assertEqual([b - a for a, b in zip(windows.BINS, windows.BINS[1:])], [4, 8, 4, 4, 4])
        self.assertTrue(all(abs(b - noise.OFFSET * windows.SEGMENT / 1e5) >= 3.8 for b in windows.BINS))
        # A carrier's phase at an offset is half the difference of its sidebands and its amplitude half their mean.
        upper, lower = 3 + 4j, 5 - 2j
        self.assertEqual(windows.quadrature_pair(upper, lower), upper - lower)
        both = windows.sidebands([upper, lower], 1.0)[0]
        self.assertEqual(both, (noise.segment_coefficient([upper, lower], noise._hann(2), 1.0, noise.OFFSET),
                                noise.segment_coefficient([upper, lower], noise._hann(2), 1.0, -noise.OFFSET).conjugate()))

    def test_the_stream_windows_pool_to_the_sequence_s_own_psd(self):
        """The upper sideband of the stream's windows, at every frequency, to the held sequence's own PSD through the
        decimator's four poles and the periodogram's factor two: a white sequence's level, which the windows scatter
        about. The pair carries the two sidebands, twice the power."""
        windows = self.windows
        window, fs = noise._hann(windows.SEGMENT), 100e3
        alpha = math.exp(-2.0 * math.pi * noise.FD_FILTER * fs * self.draft.FINE_HOLD)
        for name, order in (("stride", windows.STRIDE), ("lattice", windows.LATTICE)):
            upper = [self.coefficients(self.stream, order, n, "up") for n in windows.COEFFICIENTS]
            pairs = [self.coefficients(self.stream, order, n) for n in windows.COEFFICIENTS]
            for index, (tag, frequency) in enumerate(zip(windows.COEFFICIENTS, windows.frequencies(fs))):
                scale = len(order) * fs * sum(w * w for w in window)
                response = abs((1.0 - alpha) / (1.0 - alpha * cmath.exp(-2j * math.pi * frequency * self.draft.FINE_HOLD))) ** (2 * noise.POLES)
                own = 10.0 * math.log10(2.0 * self.draft.FINE_HOLD * response)
                read = 10.0 * math.log10(sum(2.0 * abs(z) ** 2 for z in upper[index]) / scale)
                pair = 10.0 * math.log10(sum(2.0 * abs(z) ** 2 for z in pairs[index]) / scale)
                self.assertAlmostEqual(read, own, delta=2.0 if tag == "offset" else 1.05, msg=(name, tag))
                self.assertAlmostEqual(pair - read, 10.0 * math.log10(2.0), delta=1.5, msg=(name, tag))
        stride = [self.coefficients(self.stream, windows.STRIDE, n, "up") for n in windows.COEFFICIENTS]
        lattice = [self.coefficients(self.stream, windows.LATTICE, n, "up") for n in windows.COEFFICIENTS]
        scale = lambda n: len(n) * fs * sum(w * w for w in window)  # noqa: E731
        first = lambda columns: 10.0 * math.log10(sum(2.0 * abs(z) ** 2 for z in columns[0]) / scale(columns[0]))  # noqa: E731
        self.stated(self.section(), f"-95.79 against -93.87 dB at +10 kHz over the stride, -95.40 over the lattice",
                    "the pair stands 2.1 to 4.4 dB over the upper sideband, where two sidebands give 3.01")
        self.assertEqual((round(first(stride), 2), round(first(lattice), 2)), (-95.79, -95.40))

    def test_pair_correlation_s_null_and_its_planted_answer(self):
        pair = self.windows.pair_correlation
        generator = random.Random(11)
        k, n = len(self.windows.BINS) + 1, 200
        columns = [[complex(generator.gauss(0.0, 1.0), generator.gauss(0.0, 1.0)) * math.sqrt(1.0 + f) for _ in range(n)]
                   for f in range(k)]
        found = pair(columns)
        self.assertEqual((found["windows"], found["frequencies"], found["pairs"]), (n, k, n * (n - 1) // 2))
        self.assertAlmostEqual(found["sd"], math.sqrt(0.5 / (n * (n - 1) // 2 * k)))
        self.assertAlmostEqual(found["bound"], self.windows.CHI2_95 * found["sd"])
        self.assertAlmostEqual(self.windows.CHI2_95, math.sqrt(5.991464547107979))
        self.assertTrue(found["independent"], found)
        # A planted correlation of one half between every pair of windows is read as one half.
        planted = [[math.sqrt(0.5) + math.sqrt(0.5) * complex(generator.gauss(0.0, 1 / math.sqrt(2.0)), generator.gauss(0.0, 1 / math.sqrt(2.0)))
                    for _ in range(40)] for f in range(k)]
        read = pair(planted)
        self.assertLess(abs(read["re"] - 0.5), 4.0 * read["sd"], read)
        self.assertLess(abs(read["im"]), 4.0 * read["sd"], read)
        self.assertFalse(read["independent"])
        # The normalization is each frequency's own mean power: the planted answer holds for spectra that fall 20 dB across the bins.
        shaped = [[z * (10.0 ** (-f / 2.0)) for z in col] for f, col in enumerate(planted)]
        self.assertAlmostEqual(pair(shaped)["re"], read["re"])
        for bad in ([], [[1j]], [[1j, 1j], [1j]], [[0j, 0j]]):
            with self.assertRaises(ValueError):
                pair(bad)
        # The nulls of the power scatter are the seeded draws' and hold the exponential's own values.
        low, high = self.windows.cv_interval(20, draws=2000)
        self.assertEqual((low, high), self.windows.cv_interval(20, draws=2000))
        self.assertLess(low, 1.0)
        self.assertGreater(high, 1.0)
        lag_low, lag_high = self.windows.lag_interval(20, draws=2000)
        self.assertLess(lag_low, 0.0)
        self.assertGreater(lag_high, 0.0)
        # The lags of a window set are its pairs lag apart, read as pair_correlation reads them.
        lags = self.windows.lag_correlations(columns, (1, 3))
        for lag, value in lags.items():
            self.assertAlmostEqual(value["sd"], math.sqrt(0.5 / ((n - lag) * k)))

    def statistics_row(self, name: str, columns: list[list[complex]]) -> str:
        offset, every = self.windows.pair_correlation(columns[:1]), self.windows.pair_correlation(columns)
        powers = self.windows.power_statistics([abs(z) ** 2 for z in columns[0]])
        return (f"| {name} | {offset['windows']} | {offset['pairs']:,} | {offset['re']:+.4f} {offset['im']:+.4f}i | {offset['magnitude']:.4f} | "
                f"{offset['bound']:.4f} | {every['re']:+.4f} {every['im']:+.4f}i | {every['magnitude']:.4f} | {every['bound']:.4f} | "
                f"{powers['cv']:.3f} | {powers['lag1']:+.3f} |")

    def test_the_windows_of_the_stream_pair_to_zero(self):
        windows, text = self.windows, self.section()
        for name, order, lags, largest in (("the stream's windows a stride apart", windows.STRIDE, self.STRIDE_LAGS, 0.0510),
                                           ("the stream's disjoint windows over its reach", windows.LATTICE, self.LATTICE_LAGS, 0.0542)):
            columns = self.group(self.stream, order)
            offset, every = windows.pair_correlation(columns[:1]), windows.pair_correlation(columns)
            self.assertTrue(offset["independent"], (name, offset))
            self.assertTrue(every["independent"], (name, every))
            by_lag = windows.lag_correlations(columns, lags)
            self.assertTrue(all(c["magnitude"] <= c["bound"] for c in by_lag.values()), (name, by_lag))
            self.assertEqual(round(max(c["magnitude"] for c in by_lag.values()), 4), largest)
            self.stated(text, self.statistics_row(name, columns))
        self.stated(text, "the stride's largest 0.0510 against 0.1335, the lattice's 0.0542 against 0.0624",
                    "26 windows a `REALIZATION_STRIDE` apart, the twenty and six more to the reach, pair to |R| = 0.0167 at the offset (325 pairs, bound 0.0960) and 0.0247 at the seven frequencies (bound 0.0363)",
                    "160 disjoint windows over the reach pair to 0.0028 (12,720 pairs, bound 0.0153) and 0.0030 (bound 0.0058)")
        # The bound of the lattice: a correlation between two windows of the stream below 0.0058 at the 95 % contour.
        lattice = windows.pair_correlation(self.group(self.stream, windows.LATTICE))
        self.assertEqual((round(lattice["pairs"] / 1000), round(lattice["bound"], 4)), (13, 0.0058))
        self.assertEqual(lattice["pairs"] * 7, 160 * 159 // 2 * 7)

    def test_the_twenty_records_are_independent_and_scatter_as_two_degree_of_freedom_spectra(self):
        windows, text = self.windows, self.section()
        columns = self.group(self.records, windows.TWENTY)
        offset, every = windows.pair_correlation(columns[:1]), windows.pair_correlation(columns)
        self.assertTrue(offset["independent"], offset)
        self.assertTrue(every["independent"], every)
        powers = windows.power_statistics([abs(z) ** 2 for z in columns[0]])
        low, high = windows.cv_interval(20)
        lag_low, lag_high = windows.lag_interval(20)
        self.assertTrue(low <= powers["cv"] <= high, powers)
        self.assertTrue(lag_low <= powers["lag1"] <= lag_high, powers)
        by_lag = windows.lag_correlations(columns, self.STRIDE_LAGS)
        self.assertTrue(all(c["magnitude"] <= c["bound"] for c in by_lag.values()), by_lag)
        self.stated(text, self.statistics_row("the twenty records", columns),
                    "R = -0.0139 + 0.0153i over the 190 pairs: |R| = 0.0207 against the 0.1256", "|R| = 0.0090 against 0.0475",
                    "coefficient of variation of 0.757, where independent spectra of two degrees of freedom scatter 0.65 to 1.39",
                    "+0.134, against a null of -0.40 to +0.36", "by lag 0.0845 at most against 0.1501",
                    "(CV 0.757 in 0.65 to 1.39; lag-1 +0.134 in -0.40 to +0.36)")
        # With the independence shown, the estimator is qualified on the twenty and the row's check rejects the pooled control.
        levels = [float(self.records[u]["l_dbc_hz"]) for u in windows.TWENTY]
        pooled = noise.phase_ensemble([{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(self.records[u]["enbw_hz"]),
                                        "spectra": 1, **{key: float(self.records[u][key]) for key in ("enbw_hz", "carrier_hz")},
                                        "s_phi": 2.0 * 10.0 ** (level / 10.0)} for u, level in zip(windows.TWENTY, levels)])
        self.assertEqual((round(pooled["l_dbc_hz"], 2), round(pooled["l_dbc_hz"] - noise.L_LIMIT, 2), pooled["qualified"]), (-120.12, 9.88, True))
        self.assertEqual(noise.check_phase_noise(pooled["l_dbc_hz"], pooled["qualified"], enabled=True), "fail")
        self.stated(text, "the pooled level is -120.12 dBc/Hz, 9.88 dB over the limit, and the row's check on the pooled level is `fail`")
        for u, level in zip(windows.TWENTY, levels):
            self.assertEqual(noise.check_phase_noise(level, True, enabled=True), "fail")
        # The pooled level's scatter is the records' own and the model's.
        _, error = self.draft.pooled_level([10.0 * math.log10(2.0 * 10.0 ** (level / 10.0) / 2.0) for level in levels])
        self.assertEqual(round(error, 2), 0.73)
        self.stated(text, "0.73 dB from the twenty powers, 0.97 dB from two degrees of freedom each")

    def test_each_record_s_coefficient_is_the_quadrature_half_of_the_plant_s_two_sidebands(self):
        windows, text = self.windows, self.section()
        table, tables = self.records, self.stream
        got = windows.agreement(self.coefficients(table, windows.TWENTY, "offset"), self.coefficients(tables, windows.REAL, "offset"))
        self.assertEqual(round(got["coherence"], 4), 0.9732)
        self.stated(text, "coherence of 0.9732 with that difference at the same windows")
        bins = [windows.agreement(self.coefficients(table, windows.TWENTY, n), self.coefficients(tables, windows.REAL, n))["coherence"]
                for n in windows.COEFFICIENTS[1:]]
        self.assertEqual((round(min(bins), 4), round(max(bins), 4)), (0.9386, 0.9827))
        self.stated(text, "0.9386 to 0.9827 at the six bins")
        ratios, fits = [], []
        for n in windows.COEFFICIENTS:
            fit = windows.two_sidebands(self.coefficients(table, windows.TWENTY, n), self.coefficients(tables, windows.REAL, n, "up"),
                                        self.coefficients(tables, windows.REAL, n, "lo"))
            ratios.append(fit["ratio"])
            fits.append(fit["coherence"])
            self.assertTrue(0.9 < fit["ratio"] < 1.3, fit)
            self.assertGreater(fit["coherence"], 0.89, fit)
        # The fit is the least-squares one since section 45 corrected its normal equations. Section 44 recorded the
        # system it solved before, 0.957 to 1.225 at a coherence of 0.8962 to 0.9978, and section 45 states both.
        self.assertEqual((round(min(ratios), 3), round(max(ratios), 3)), (0.951, 1.029))
        self.assertEqual((round(min(fits), 4), round(max(fits), 4)), (0.9954, 0.9996))
        self.stated(text, "the lower's stands 0.957 to 1.225 times the upper's and the fit's coherence is 0.8962 to 0.9978")
        # With the upper sideband alone: half the power.
        upper = windows.agreement(self.coefficients(table, windows.TWENTY, "offset"), self.coefficients(tables, windows.REAL, "offset", "up"))
        self.assertEqual(round(upper["coherence"], 4), 0.7026)
        self.assertLess(abs(upper["coherence"] - 1 / math.sqrt(2.0)), 0.02)
        self.stated(text, "With the upper sideband alone the coherence is 0.7026: half the power")
        with self.assertRaises(ValueError):
            windows.two_sidebands([1j], [1j], [1j])

    def test_the_controls_read_dependence_where_it_is(self):
        windows, text, tables = self.windows, self.section(), self.stream
        for n in windows.COEFFICIENTS:
            coherence = windows.agreement(self.coefficients(tables, ("r01",), n), self.coefficients(tables, ("overlap",), n))["coherence"]
            self.assertEqual(round(coherence, 4), 1.0, n)
        self.stated(text, "stands at a coherence of 1.0000 with it at every frequency")
        columns = self.group(tables, self.FIRST_STREAM)
        offset, every = windows.pair_correlation(columns[:1]), windows.pair_correlation(columns)
        self.assertTrue(offset["independent"], offset)
        self.assertFalse(every["independent"], every)
        lag = windows.lag_correlations(columns, (1,))[1]
        self.assertGreater(lag["magnitude"], lag["bound"])
        self.stated(text, self.statistics_row("the first stream at the twenty shifts", columns),
                    "pairs to |R| = 0.1039 at the seven frequencies against the 0.0475 bound and 0.3336 at lag 1 against 0.1501",
                    "where the plant's stream reads 0.0247 and 0.0435")
        self.assertEqual((round(every["magnitude"], 4), round(lag["magnitude"], 4)), (0.1039, 0.3336))

    def test_the_section_closes_the_item_and_corrects_section_41(self):
        text = self.section()
        self.stated(text, "This list replaces that of section 43.", "gives 0.33, as section 40 has it", "-145.6 dBc/Hz, stands",
                    "Both DUT rows remain `incomplete`.", "The draft's planted control is qualified and rejected on the candidate")
        paragraphs = (self.base.HERE.parent / "README.md").read_text().replace("−", "-").split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#44-" in p)
        self.stated(overview, "independent spectra at +10 kHz", "the row's check on the pooled level is `fail`")


class TwoHalves(unittest.TestCase):
    """What the two lowest records of the planted control carry beside the plant: the noise record's section 45,
    which fits the twenty records' coefficients on the two halves of the plant's sidebands at their windows, the
    quadrature half and the in-phase half, at the row's offset and six bins, with two controls."""

    FACTOR = 0.0404
    AMPLITUDE = 0.0111
    CHANCE = 1.0 - 2.0 / 20

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("two_halves", directory / "two_halves.py")
            cls.halves = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.halves)
        cls.windows = cls.halves.windows
        cls.table, cls.tables = cls.windows.records(), cls.windows.stream()
        cls.records = cls.halves.read(cls.halves.RECORD, cls.halves.RECORD_FIELDS)
        cls.bins = cls.halves.read(cls.halves.BINS, cls.halves.BIN_FIELDS)
        cls.fine = cls.windows.base.recorded(cls.windows.draft.FINE_RECORD)

    @classmethod
    def section(cls) -> str:
        text = (cls.windows.base.HERE / "README.md").read_text()
        start = text.index("\n## 45. ") + 1
        return text[start:].partition("\n## ")[0].replace("\u2212", "-")

    def stated(self, text: str, *phrases: str) -> None:
        for phrase in phrases:
            self.assertTrue(phrase in text, phrase)

    def test_least_squares_recovers_planted_factors_and_keeps_the_noise_s_share(self):
        halves = self.halves
        rng = random.Random(45)
        gauss = lambda: complex(rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0))
        phase, amplitude, rest = ([gauss() for _ in range(20)] for _ in range(3))
        p, a = 0.0404 * cmath.exp(-0.03j), 0.0111 * cmath.exp(1.49j)
        found = [p * q + a * m + 0.0005 * r for q, m, r in zip(phase, amplitude, rest)]
        fit = halves.halves(found, phase, amplitude)
        self.assertLess(abs(fit["phase"] - p), 5e-4)
        self.assertLess(abs(fit["amplitude"] - a), 5e-4)
        # The fit's value and its rest reproduce every coefficient, and the rest's share is the noise's: a fortieth
        # of what the phase half alone leaves, which takes the amplitude half for noise.
        for f, g, r in zip(found, fit["fitted"], fit["residual"]):
            self.assertAlmostEqual(f, g + r)
        self.assertTrue(1e-4 < fit["share"] < 1e-3, fit["share"])
        (one,) = halves.least_squares(found, [phase])
        alone = halves.power([f - one * q for f, q in zip(found, phase)]) / halves.power(found)
        self.assertTrue(0.05 < alone < 0.1, alone)
        self.assertLess(fit["share"], alone / 20.0)
        self.assertAlmostEqual(fit["ratio_db"], 10.0 * math.log10(abs(a / p) ** 2), delta=0.2)
        self.assertAlmostEqual(fit["angle_deg"], math.degrees(cmath.phase(a / p)), delta=3.0)
        self.assertGreater(fit["coherence"], 0.99)
        # The normal equations pair one conjugation: a fit on a column with itself is refused, as are ragged lists.
        with self.assertRaises(ValueError):
            halves.least_squares(found, [phase, phase])
        with self.assertRaises(ValueError):
            halves.least_squares(found, [phase, amplitude[:-1]])
        with self.assertRaises(ValueError):
            halves.halves(found[:-1], phase, amplitude)
        with self.assertRaises(ValueError):
            halves.least_squares(found, [])
        # A column's own coefficient: the fit of a list on itself is exact.
        (w,) = halves.least_squares(found, [found])
        self.assertEqual(w, 1.0)

    def test_the_half_basis_is_the_two_sideband_fit_s_own(self):
        halves, windows = self.halves, self.windows
        for name in windows.COEFFICIENTS:
            found, phase, amplitude = halves.halves_of(self.table, self.tables, name)
            fit = halves.halves(found, phase, amplitude)
            two = windows.two_sidebands(found, windows.column(self.tables, windows.REAL, name, "up"),
                                        windows.column(self.tables, windows.REAL, name, "lo"))
            self.assertAlmostEqual(fit["phase"], (two["a"] - two["b"]) / 2.0)
            self.assertAlmostEqual(fit["amplitude"], (two["a"] + two["b"]) / 2.0)
            self.assertAlmostEqual(fit["coherence"], two["coherence"])
        # Section 44's fit is the least-squares one: its residual is the two halves', at every frequency, and
        # a tenth of the records' power at most.
        for name in windows.COEFFICIENTS:
            found = windows.column(self.table, windows.TWENTY, name)
            up, low = (windows.column(self.tables, windows.REAL, name, s) for s in ("up", "lo"))
            two = windows.two_sidebands(found, up, low)
            share = sum(abs(f - two["a"] * u - two["b"] * l) ** 2 for f, u, l in zip(found, up, low)) / sum(abs(f) ** 2 for f in found)
            self.assertLess(share, 0.01, (name, share))

    def test_the_records_table_is_the_fine_table_s_own_and_the_fit_s(self):
        halves, text = self.halves, self.section()
        self.assertEqual(tuple(self.records), self.windows.TWENTY)
        found, phase, amplitude = halves.halves_of(self.table, self.tables, "offset")
        fit = halves.halves(found, phase, amplitude)
        mean = halves.power(found)
        self.assertEqual((round(abs(fit["phase"]), 4), round(abs(fit["amplitude"]), 4)), (self.FACTOR, self.AMPLITUDE))
        self.assertEqual((round(fit["ratio_db"], 2), round(fit["angle_deg"], 1)), (-11.19, 85.5))
        self.assertEqual((round(fit["share"] * 100, 2), round(fit["coherence"], 4)), (0.26, 0.9987))
        spread = halves.jackknife(self.table, self.tables)
        self.assertEqual((round(spread["ratio_db"][0], 2), round(spread["ratio_db"][1], 2), round(spread["ratio_db"][2], 2), round(spread["ratio_db"][3], 2)),
                         (-11.19, 0.09, -11.48, -11.01))
        self.assertEqual((round(spread["angle_deg"][0], 1), round(spread["angle_deg"][1], 1), round(spread["angle_deg"][2], 1), round(spread["angle_deg"][3], 1)),
                         (85.5, 0.5, 84.4, 86.7))
        self.stated(text, "-11.19 ± 0.09 dB under the first and +85.5 ± 0.5 degrees from it", "(-11.48 to -11.01)", "(+84.4 to +86.7)",
                    "0.0404 at -1.7 degrees", "0.0111 at +83.7 degrees", "The phase half alone leaves 5.29 % of the mean power (coherence 0.9732", "the two leave 0.26 % (coherence 0.9987)",
                    "The phase half alone leaves 5.29 % of the mean power (coherence 0.9732", "the phase half is 99.76 %, the amplitude half 5.31 % and the rest 0.26 %",
                    "-120.13 and the amplitude half -132.88", "The rest pools to -146.0 dBc/Hz")
        # Each row is the fine table's level with the shares recomputed from the fit, and the README's table carries it.
        for unit, z, q, m, r in zip(self.windows.TWENTY, found, phase, amplitude, fit["residual"]):
            row = self.records[unit]
            self.assertEqual(row["l_dbc_hz"], self.fine[unit]["l_dbc_hz"])
            own, p_share, a_share, r_share = (abs(z) ** 2, abs(fit["phase"] * q) ** 2, abs(fit["amplitude"] * m) ** 2, abs(r) ** 2)
            self.assertEqual([row[k] for k in ("record_share", "phase_share", "amplitude_share", "residual_share")],
                             [f"{v / mean:.4f}" for v in (own, p_share, a_share, r_share)])
            level = float(row["l_dbc_hz"])
            self.assertEqual((row["amplitude_dbc_hz"], row["residual_dbc_hz"]),
                             (f"{level + halves.db(a_share / own):.2f}", f"{level + halves.db(r_share / own):.2f}"))
            cells = [f"`{unit}`", row["l_dbc_hz"], row["record_share"], row["phase_share"], row["amplitude_share"], row["residual_share"],
                     row["amplitude_dbc_hz"], row["residual_dbc_hz"]]
            self.stated(text, "| " + " | ".join(cells) + " |")
        # Realizations 11 and 15: the two lowest phase draws, amplitude draws above the mean, and what is left of them.
        share = {int(r["realization"]): r for r in self.records.values()}
        lowest = sorted(share, key=lambda k: float(share[k]["phase_share"]))[:2]
        self.assertEqual(lowest, [11, 15])
        self.assertEqual((share[11]["phase_share"], share[15]["phase_share"], share[11]["amplitude_share"], share[15]["amplitude_share"]),
                         ("0.0128", "0.0463", "0.1271", "0.1176"))
        self.assertEqual((share[11]["residual_share"], share[15]["residual_share"], share[11]["residual_dbc_hz"], share[15]["residual_dbc_hz"]),
                         ("0.0044", "0.0011", "-143.66", "-149.90"))
        self.assertEqual((share[19]["phase_share"], share[19]["amplitude_share"]), ("0.0843", "0.0170"))
        self.stated(text, "0.0128 and 0.0463 of the mean power (-18.9 and -13.3 dB), and their amplitude halves the third and fourth highest",
                    "0.1271 and 0.1176 (+3.8 and +3.5 dB over the twenty's mean amplitude share)", "the amplitude half is realization 11's coefficient to 0.1 dB, and in realization 15 it stands 2.7 dB under the record's coefficient with the phase half 6.7 dB under it", "0.44 and 0.11 % of the mean power, -143.66 and -149.90 dBc/Hz",
                    "(0.0843 and 0.0170): its ratio to the stream's pair was the twenty's own, 0.0449",
                    "from -128.02 to -152.36 dBc/Hz", "realization 9's 0.92 % (-140.47) is the largest, realization 13's 0.71 % the next",
                    "-163.55 to -153.61 dBc/Hz (section 37), 20.7 dB or more under the amplitude half's pooled level")
        self.assertEqual((min(float(r["residual_dbc_hz"]) for r in self.records.values()), max(float(r["residual_dbc_hz"]) for r in self.records.values())),
                         (-158.83, -140.47))

    def test_the_bins_table_and_its_controls_regenerate(self):
        halves, windows, text = self.halves, self.windows, self.section()
        self.assertEqual([r["name"] for r in self.bins.values()], list(windows.COEFFICIENTS))
        fs = float(self.table[windows.TWENTY[0]]["fs_hz"])
        self.assertEqual([float(r["frequency_hz"]) for r in self.bins.values()], [round(f, 4) for f in windows.frequencies(fs)])
        # Regenerated from the two tables of section 44, each row is the committed one, digit for digit.
        for want, got in zip(self.bins.values(), halves.bin_rows(self.table, self.tables)):
            self.assertEqual(want, got)
        self.assertEqual(list(self.records.values()), halves.record_rows(self.table, self.tables))
        column = lambda key: [float(r[key]) for r in self.bins.values()]
        rng = lambda key: (round(min(column(key)), 4 if abs(min(column(key))) < 1 else 1), round(max(column(key)), 4 if abs(max(column(key))) < 1 else 1))
        self.assertEqual(rng("phase_f"), (402.0, 407.2))
        self.assertEqual(rng("amplitude_f"), (100.6, 135.6))
        self.assertEqual((round(min(column("ratio_db")), 2), round(max(column("ratio_db")), 2)), (-12.03, -9.55))
        self.assertEqual((round(min(column("angle_deg")), 1), round(max(column("angle_deg")), 1)), (84.3, 92.7))
        self.assertEqual((round(min(column("residual_one")) * 100, 2), round(max(column("residual_one")) * 100, 2)), (3.42, 11.91))
        self.assertEqual((round(min(column("residual_both")) * 100, 2), round(max(column("residual_both")) * 100, 2)), (0.08, 0.91))
        self.assertEqual((round(min(column("coherence_one")), 4), round(max(column("coherence_one")), 4)), (0.9386, 0.9827))
        self.assertEqual((round(min(column("coherence_both")), 4), round(max(column("coherence_both")), 4)), (0.9954, 0.9996))
        self.assertEqual((round(min(column("wrong_windows_share")) * 100, 1), round(max(column("wrong_windows_share")) * 100, 1)), (74.6, 94.8))
        self.assertEqual((round(min(column("wrong_bin_share")) * 100, 1), round(max(column("wrong_bin_share")) * 100, 1)), (71.0, 98.3))
        # Every control keeps at least fifty times what the records' own halves leave at its bin, and more than half
        # the power: about the nine tenths a fit of two complex factors on twenty complex coefficients keeps by chance.
        controls = column("wrong_windows_share") + column("wrong_bin_share")
        self.assertTrue(all(v > 50.0 * r and v > 0.5 * self.CHANCE for v, r in zip(controls, column("residual_both") * 2)), controls)
        self.stated(text, "stands at 402.0 to 407.2 (within 0.8 % of 404.2) at -2.7 to -0.2 degrees", "100.6 to 135.6",
                    "-12.03 to -9.55 dB under the phase factor at +84.3 to +92.7 degrees", "Bin 7, 4.61 kHz, is the one that stands off",
                    "(-9.55 dB and +92.7 degrees)", "leaves 3.42 to 11.91 % of the mean power at a coherence of 0.9386 to 0.9827",
                    "the two leave 0.08 to 0.91 % at 0.9954 to 0.9996", "leave 74.6 to 94.8 %", "71.0 to 98.3 %",
                    "halves that are not the records' leave 71 to 98 %", "the phase half alone leaves 3.4 to 11.9 %")
        # The phase factor's angle falls from -0.2 to -2.7 degrees across the bins, and every factor's magnitude
        # times its frequency is one invariant to within a percent.
        angles = [math.degrees(cmath.phase(complex(float(r["phase_re"]), float(r["phase_im"])))) for r in self.bins.values()]
        self.assertEqual((round(min(angles), 1), round(max(angles), 1)), (-2.7, -0.2))
        # The README's table of the bins.
        names = dict(zip(windows.COEFFICIENTS, ("the offset", "bin 7", "bin 11", "bin 19", "bin 23", "bin 27", "bin 31")))
        for row in self.bins.values():
            pc = lambda key: f"{float(row[key]) * 100:.2f} %"
            cells = [names[row["name"]], f"{float(row['frequency_hz']) / 1e3:.2f}", row["phase_f"], row["amplitude_f"], row["ratio_db"],
                     row["angle_deg"], pc("residual_one"), pc("residual_both"), row["coherence_one"], row["coherence_both"],
                     pc("wrong_windows_share"), pc("wrong_bin_share")]
            self.stated(text, "| " + " | ".join(cells) + " |")

    def test_fit_writes_once_and_elsewhere_on_request(self):
        halves = self.halves
        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch)
            with patch.object(sys, "argv", ["two_halves.py", "fit", "--out", scratch]):
                self.assertEqual(halves.main(), 0)
            for path in (halves.RECORD, halves.BINS):
                self.assertTrue((out / path.name).is_file())
                self.assertEqual((out / path.name).read_text(), path.read_text())
            with patch.object(sys, "argv", ["two_halves.py", "fit", "--out", scratch]):
                with self.assertRaises(SystemExit):
                    halves.main()
            with patch.object(sys, "argv", ["two_halves.py", "summary"]):
                buffer = io.StringIO()
                with patch("sys.stdout", buffer):
                    self.assertEqual(halves.main(), 0)
            self.stated(buffer.getvalue(), "amplitude over phase: -11.19 dB, +85.5 deg", "residual 0.26 % of the mean power")

    def test_the_section_closes_the_item_and_corrects_section_44_s_fit(self):
        text, windows = self.section(), self.windows
        self.stated(text, "This list replaces that of section 44.", "Both DUT rows remain `incomplete` against the draft at `e51a57f`.", "**Realizations 11 and 15 carry the plant's amplitude half",
                    "The deck's own reading is not what they carry**", "**Section 44's two-sideband fit is corrected.**",
                    "0.951 to 1.029 times the upper's (section 44 recorded 0.957 to 1.225) at a coherence of 0.9954 to 0.9996",
                    "recorded as a hypothesis", "**Section 44's item 4 is closed.**", "The flow reads the plant's phase to 0.13 dB.**",
                    "A path the closed form does not have.**", "54.6 dB under the every-source `T/400` records' -140.78 ± 1.41 (section 28)",
                    "48.9 dB under the `T/800` ones' -146.53 ± 0.54 (section 33)", "it is not what section 38's item 2 asks for")
        # Section 44's text is the record of what it computed and stays; its fit is corrected in the code.
        record = (windows.base.HERE / "README.md").read_text().replace("\u2212", "-")
        start = record.index("\n## 44. ") + 1
        recorded = record[start:].partition("\n## 45.")[0]
        self.stated(recorded, "the lower's stands 0.957 to 1.225 times the upper's and the fit's coherence is 0.8962 to 0.9978",
                    "What the two lowest records carry beside the plant: realizations 11 and 15 stand 0.1268 and 0.0879 times the stream's pair")
        self.assertEqual(record.count("\n## 45. "), 1)
        paragraphs = (windows.base.HERE.parent / "README.md").read_text().replace("−", "-").split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#45-" in p)
        self.stated(overview, "its amplitude half, at the factor it has in the other eighteen", "-11.19 ± 0.09 dB under the first and +85.5 ± 0.5 degrees",
                    "`shifted_windows.two_sidebands` is corrected", "noise-qualification/two_halves.py`: `fit [--out DIR]`")


class AmplitudePhase(unittest.TestCase):
    """The amplitude half of the planted control on the candidate: the frames of section 45 and the deck that
    perturbs the amplitude of the oscillation alone, the noise record's section 46."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("am_pm", directory / "am_pm.py")
            cls.ampm = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.ampm)
        cls.fixture = dut.FIXTURES["N"]

    def test_the_modulation_scales_one_element_and_is_refused_otherwise(self):
        for bad in ((0.0, 0.5, 0.0), (10e3, 0.0, 0.0), (10e3, 0.5, 1e-5), (10e3, 1.0, 0.0), (10e3, 0.0, -1.0),
                    (10e3, math.nan, 0.0), (-1e3, 0.5, 0.0), (math.inf, 0.0, 1e-5)):
            with self.assertRaises(ValueError):
                noise.Modulation(*bad)
        self.assertEqual(noise.Modulation(10e3, r=0.75), noise.Modulation(10e3, 0.75, 0.0))
        self.assertEqual(noise.Modulation(20e3, l=-3e-5).l, -3e-5)
        # Beyond the half-width the current's envelope is the integral of the voltage's over the reactance's slope:
        # the resistor's modulation is the current's amplitude by r Rm / (4 pi f Lm), the inductor's its phase by
        # l w_c / (4 pi f), and neither is the other.
        r, l = noise.Modulation(10e3, r=0.75), noise.Modulation(10e3, l=self.ampm.LAMBDA)
        slope = 4.0 * math.pi * 10e3 * self.fixture.l_m
        self.assertAlmostEqual(r.response(self.fixture, 24e6)[1], 0.75 * self.fixture.r_m / slope)
        self.assertEqual(r.response(self.fixture, 24e6)[0], 0.0)
        self.assertAlmostEqual(l.response(self.fixture, 24e6)[0], self.ampm.LAMBDA * math.tau * 24e6 / (4.0 * math.pi * 10e3))
        self.assertEqual(l.response(self.fixture, 24e6)[1], 0.0)
        # The inductor's envelope equals the resistor's at the records' carrier: l w_c Lm = r Rm.
        self.assertAlmostEqual(abs(l.response(self.fixture, self.ampm.CARRIER)[0] - r.response(self.fixture, self.ampm.CARRIER)[1]), 0.0,
                               delta=1e-6)
        self.assertAlmostEqual(noise.Modulation(20e3, r=0.75).response(self.fixture, 24e6)[1] * 2.0,
                               r.response(self.fixture, 24e6)[1])

    def test_the_modulated_element_keeps_its_first_node_and_gains_its_own_voltage_in_series(self):
        crystal = dut.crystal_lines(self.fixture, 1e-3)
        k = [line.split()[0] for line in crystal].index("Rm")
        lines = noise.modulation_lines(crystal, noise.Modulation(10e3, r=0.5))
        self.assertEqual(lines[:k], crystal[:k])
        self.assertEqual(lines[k], "Rm n2 nmodr 20.0")
        self.assertEqual(lines[k + 1], f"Bmodr nmodr xout V = 0.5 * cos({math.tau * 10e3!r} * time) * v(n2, nmodr)")
        self.assertEqual(lines[k + 2:], crystal[k + 1:])
        j = [line.split()[0] for line in crystal].index("Lm")
        lines = noise.modulation_lines(crystal, noise.Modulation(20e3, l=-2e-5))
        self.assertEqual(lines[j], "Lm xin nmodl 0.01293810529292808 ic=0.001")
        self.assertEqual(lines[j + 1], f"Bmodl nmodl n1 V = -2e-05 * cos({math.tau * 20e3!r} * time) * v(xin, nmodl)")
        self.assertEqual(lines[j + 2:], crystal[j + 1:])
        self.assertEqual(len(lines), len(crystal) + 1)
        for without in ([line for line in crystal if not line.startswith("Rm")], [*crystal[:k], crystal[k], *crystal[k:]]):
            with self.assertRaises(ValueError):
                noise.modulation_lines(without, noise.Modulation(10e3, r=0.5))

    def test_the_deck_records_its_modulation_and_composes_with_the_plant(self):
        ampm, seeded = self.ampm, self.ampm.base.seeded_pair
        options = dict(t_en=30e-6, tail=0.12e-3, window=5e-6, jit_cycles=600)
        quiet = seeded.deck(200, None, **options)
        deck = seeded.deck(200, None, modulation=noise.Modulation(10e3, r=0.5), **options)
        self.assertIn(" modulation_fm=10000.0 modulation_r=0.5 modulation_l=0.0\n", deck)
        self.assertNotIn("modulation_fm", quiet)
        self.assertIn("Bmodr nmodr xout V = 0.5 * cos(62831.853071795864 * time) * v(n2, nmodr)", deck)
        self.assertIn("Rm n2 nmodr 20.0", deck)
        self.assertEqual(noise.noise_enabled(deck), noise.noise_enabled(quiet))
        # The other lines are the deterministic deck's: the metadata line without its record of the modulation, and
        # the motional resistor's line.
        stripped = [line.replace(" modulation_fm=10000.0 modulation_r=0.5 modulation_l=0.0", "") for line in deck.splitlines()
                    if not line.startswith("Bmodr ")]
        self.assertEqual([line for line in stripped if not line.startswith("Rm ")], [line for line in quiet.splitlines() if not line.startswith("Rm ")])
        planted = seeded.deck(200, "crystal", **options, hold=1.25e-9, plant=noise.Plant(4e-11, 5, 3),
                              modulation=noise.Modulation(10e3, r=0.5))
        # With the crystal's own source the plant stands between it and the resistor, and the modulation after.
        self.assertIn("Bplant nrm npl V = ", planted)
        self.assertIn("Rm npl nmodr 20.0", planted)
        self.assertIn("Bmodr nmodr xout V = 0.5 * cos(62831.853071795864 * time) * v(npl, nmodr)", planted)

    def test_the_units_are_the_deterministic_record_with_one_element_modulated(self):
        ampm = self.ampm
        units = ampm.unit_options()
        self.assertEqual(len(units), 9)
        self.assertEqual(ampm.POOLS["ampm-a"], (ampm.unit("r", 10e3, 0.75), ampm.unit("r", 20e3, 0.75), ampm.unit("r", 40e3, 0.75),
                                                 ampm.unit("r", 10e3, 0.375), ampm.CONTROL))
        self.assertEqual(ampm.POOLS["ampm-q"], (ampm.unit("l", 10e3, 0.75), ampm.unit("l", 20e3, 0.75), ampm.unit("l", 40e3, 0.75),
                                                 ampm.unit("l", 10e3, 0.375)))
        self.assertEqual(units[ampm.CONTROL].get("modulation"), None)
        for unit_id, options in units.items():
            self.assertEqual((options["steps"], options["t_en"], options["solver"]), (800, 0.55e-3, {"trtol": 0.0625}))
            self.assertNotIn("jit_cycles", options)
            self.assertEqual(options["window"], dut.WINDOW_CYCLES * self.fixture.t_cycle)
            self.assertIs(options.get("sources"), None)
            mod = options.get("modulation")
            if mod is None:
                self.assertEqual(unit_id, ampm.CONTROL)
                continue
            self.assertEqual(ampm.modulation_of(unit_id), mod)
            self.assertIn(unit_id.split("_")[1], ("r", "l"))
            self.assertEqual(abs(mod.r) > 0.0, unit_id.split("_")[1] == "r")
            self.assertEqual(mod.fm_hz, float(unit_id.split("_")[2][:-1]) * 1e3)
        self.assertAlmostEqual(ampm.LAMBDA * 0.375 / 0.75, ampm.modulation_of(ampm.unit("l", 10e3, 0.375)).l)

    def test_a_line_is_read_in_the_modulation_s_own_frame(self):
        ampm, fm = self.ampm, 10e3
        n = 9600
        times = [1.0e-4 + k / 24e6 for k in range(n)]
        rng = random.Random(46)
        for beta, phase in ((3.5e-12, -95.0), (1.2e-12, 170.0)):
            values = [beta * math.cos(math.tau * fm * t + math.radians(phase)) + 0.3e-12 + 1e-15 * (t - times[0]) / 1e-6
                      for t in times]
            found = ampm.line(times, values, fm)
            self.assertLess(abs(found), beta * (1 + 1e-5))
            self.assertGreater(abs(found), beta * (1 - 1e-5))
            self.assertAlmostEqual(math.degrees(cmath.phase(found)), phase, delta=0.1)
            # The same fit at another frequency reads the line only through the slope it is fitted with: a few per
            # cent of it, where a line of its own is read exactly.
            other = ampm.line(times, values, 20e3)
            self.assertLess(abs(other), beta * 0.03)
            self.assertLess(abs(other), beta * 0.005 if phase == 170.0 else beta)
        noise_line = [rng.gauss(0.0, 0.02e-12) for _ in times]
        self.assertLess(abs(ampm.line(times, noise_line, fm)), 0.02e-12 * 2.0 / math.sqrt(n) * 3.0)
        with self.assertRaises(ValueError):
            ampm.line(times[:7], values[:7], fm)

    def test_a_sinusoid_s_absolute_phase_is_read_by_least_squares(self):
        ampm, carrier = self.ampm, 23_999_915.643
        t = [0.0018283333848 + k * 41.6666666666667e-9 / 800.0 for k in range(416_000)]
        for phase in (0.03, 88.1, -175.0, 12.15):
            rad = math.radians(phase)
            y = [3.8724e-3 * math.cos(math.tau * carrier * tk + rad) for tk in t]
            found, amplitude = ampm.phase_at(t, y, carrier)
            self.assertAlmostEqual((found - phase + 180.0) % 360.0 - 180.0, 0.0, delta=0.01)
            self.assertAlmostEqual(amplitude, 3.8724e-3, delta=1e-8)

    def test_the_first_rising_crossing_is_read_from_a_fixed_width_record(self):
        ampm, level = self.ampm, 1.65
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "jit.txt"
            rows = []
            t = 1.05e-4
            for k in range(3000):
                value = 0.0 if k < 1234 else 3.3
                rows.append(f"{t:.9e} {value:.9e}\n")
                t += 41.6666666666667e-9 / 800.0
            path.write_text("".join(rows))
            with patch.object(ampm.base, "LINE", len(rows[0])):
                found = ampm.first_edge(path, level)
            self.assertAlmostEqual(found, 1.05e-4 + 1233.5 * 41.6666666666667e-9 / 800.0, delta=1e-13)
            path.write_text("".join(rows).replace(" 3.3", " 0.0"))
            with patch.object(ampm.base, "LINE", len(rows[0])), self.assertRaises(ValueError):
                ampm.first_edge(path, level)

    @classmethod
    def section(cls) -> str:
        text = (cls.ampm.base.HERE / "README.md").read_text()
        start = text.index("\n## 46. ") + 1
        return text[start:].partition("\n## ")[0].replace("\u2212", "-")

    def stated(self, text: str, *phrases: str) -> None:
        for phrase in phrases:
            self.assertTrue(phrase in text, phrase)

    def tables(self) -> tuple[dict, dict, dict]:
        ampm = self.ampm
        return ampm.base.recorded(ampm.RECORD), ampm.base.recorded(ampm.FRAMES), ampm.base.recorded(ampm.FREE)

    def test_the_stream_s_frame_is_the_current_s_and_the_halves_are_the_current_s(self):
        ampm = self.ampm
        _, frames, _ = self.tables()
        self.assertEqual(len(frames), 20)
        self.assertEqual(set(frames), set(self.ampm.windows.TWENTY))
        found = ampm.frames_summary()
        self.assertEqual(found["records"], 20)
        for key, mean, sd in (("current_deg", 0.010, 0.045), ("clock_deg", 12.150, 0.039), ("terminal_deg", 88.09, 0.04),
                              ("chi_deg", -12.138, 0.023), ("rms_deg", 0.008, 0.003)):
            self.assertAlmostEqual(found[key][0], mean, delta=0.006, msg=key)
            self.assertAlmostEqual(found[key][1], sd, delta=0.006, msg=key)
        self.assertAlmostEqual(min(float(r["current_deg"]) for r in frames.values()), -0.049, delta=0.001)
        self.assertAlmostEqual(max(float(r["current_deg"]) for r in frames.values()), 0.142, delta=0.001)
        # Each record's clock phase from its fine record agrees with the one from its first edge.
        for row in frames.values():
            clock = (float(row["current_deg"]) - float(row["chi_deg"])) % 360.0
            self.assertAlmostEqual(clock, float(row["clock_deg"]), delta=0.06)
        halves = ampm.halves_in_the_current_frame()
        self.assertAlmostEqual(halves["ratio"], 0.276, delta=0.002)
        self.assertAlmostEqual(halves["ratio_db"], -11.19, delta=0.1)
        self.assertAlmostEqual(halves["angle_deg"], -4.52, delta=0.1)
        self.assertAlmostEqual(halves["phase_half_deg"], 88.25, delta=0.1)
        self.assertAlmostEqual(halves["amplitude_half_deg"], 83.73, delta=0.1)
        # The stream's own frame: its mixer's phase is the absolute time's, the record's its first rising edge's.
        self.assertIn("The mixer's phase is the absolute time's, the stream's own frame", self.ampm.windows.stream_row.__doc__)
        self.assertIn("edges[0]", noise.__file__ and inspect.getsource(noise.phase_segments))

    def test_the_decks_read_the_two_paths_at_the_first_order_response(self):
        ampm = self.ampm
        rows, _, free = self.tables()
        self.assertEqual(len(rows), 9)
        self.assertTrue(all(row["status"] == "pass" for row in rows.values()))
        self.assertEqual(rows[ampm.CONTROL]["settled"], "True")
        self.assertTrue(all(row["settled"] == "False" for u, row in rows.items() if u != ampm.CONTROL and u != "ampm_l_10k_d375"))
        control = rows[ampm.CONTROL]
        self.assertLess(float(control["phase_ps"]), 0.05)
        self.assertLess(float(control["amplitude_ppm"]), 5.0)
        self.assertLess(float(control["pulse_ps"]), 0.05)
        for fm, amplitude, angle, phase, phase_angle, ratio, ratio_db, from_direct, from_amplitude in (
                (10, 9257.9, 92.4, 61.165, 90.04, 0.309, -10.2, -5.4, -7.7),
                (20, 4617.5, 91.1, 30.600, 90.08, 0.283, -11.0, -5.2, -6.2),
                (40, 2305.1, 90.5, 15.300, 90.17, 0.271, -11.3, -2.9, -3.2)):
            r, l = rows[ampm.unit("r", fm * 1e3, 0.75)], rows[ampm.unit("l", fm * 1e3, 0.75)]
            self.assertAlmostEqual(float(r["amplitude_ppm"]), amplitude, delta=0.1)
            self.assertAlmostEqual(float(r["amplitude_deg"]), angle, delta=0.05)
            self.assertAlmostEqual(float(r["amplitude_ppm"]) / float(r["predicted_ppm"]), 1.0, delta=0.004)
            self.assertAlmostEqual(float(r["vpp_ppm"]) / float(r["amplitude_ppm"]), 1.0, delta=0.6)
            self.assertAlmostEqual(float(l["phase_ps"]), phase, delta=0.002)
            self.assertAlmostEqual(float(l["phase_deg"]), phase_angle, delta=0.01)
            self.assertAlmostEqual(float(l["phase_ps"]) / float(l["predicted_ps"]), 1.0, delta=0.0005)
            self.assertLess(float(l["amplitude_ppm"]), 6.0)
            self.assertLess(float(l["pulse_ps"]), 0.1)
            self.assertAlmostEqual(abs(float(l["rising_ps"]) - float(l["falling_ps"])), 0.0, delta=0.03)
            found = ampm.ratio(rows, fm * 1e3)
            self.assertAlmostEqual(found["ratio"], ratio, delta=0.001)
            self.assertAlmostEqual(found["ratio_db"], ratio_db, delta=0.05)
            self.assertAlmostEqual(found["ratio_deg"], from_direct, delta=0.1)
            self.assertAlmostEqual(float(r["phase_deg"]) - float(r["amplitude_deg"]), from_amplitude, delta=0.1)
            # The lines stand over the deck's own floor.
            self.assertGreater(float(r["phase_ps"]), 150.0 * float(control["phase_ps"]))
            self.assertGreater(float(l["phase_ps"]), 500.0 * float(control["phase_ps"]))
            # The duty carries the same amplitude at about the phase's size.
            self.assertTrue(0.8 < float(r["pulse_ps"]) / float(r["phase_ps"]) < 1.2)
            # The free LC of the branch reads the inductor's unit at the first-order response.
            f = free[ampm.unit("l", fm * 1e3, 0.75)]
            self.assertAlmostEqual(float(f["phase_ps"]), float(f["predicted_ps"]), delta=0.004)
            self.assertAlmostEqual(float(f["phase_deg"]), 90.0, delta=0.005)
        self.assertLess(abs(float(free[ampm.CONTROL]["phase_ps"])), 0.001)
        # Linear in the depth.
        for kind in "rl":
            half, full = rows[ampm.unit(kind, 10e3, 0.375)], rows[ampm.unit(kind, 10e3, 0.75)]
            self.assertAlmostEqual(float(half["phase_ps"]) / float(full["phase_ps"]), 0.5, delta=0.002)
        self.assertAlmostEqual(float(rows[ampm.unit("r", 10e3, 0.375)]["amplitude_ppm"]) / float(rows[ampm.unit("r", 10e3, 0.75)]["amplitude_ppm"]),
                               0.5, delta=0.002)
        # The fleet's units and the host's two are the same decks and exports.
        self.assertEqual((rows[ampm.CONTROL]["deck_sha256"], rows[ampm.CONTROL]["jit_sha256"]),
                         ("ce56033764785cc8", "545f145bccf174d8"))
        self.assertEqual((rows[ampm.unit("r", 10e3, 0.75)]["deck_sha256"], rows[ampm.unit("r", 10e3, 0.75)]["ss_sha256"]),
                         ("570185b87723122b", "8b1924b496966295"))
        for unit_id, row in rows.items():
            self.assertEqual(row["deck_sha256"], noise.hashlib.sha256(ampm.deck(unit_id).encode()).hexdigest()[:16], unit_id)
            self.assertEqual(row["windows"], "38")
            self.assertEqual(row["edges"], "9599")

    def test_the_free_lc_is_the_branch_alone_with_the_unit_s_source(self):
        ampm = self.ampm
        for name in (ampm.CONTROL, ampm.unit("l", 10e3, 0.75)):
            deck = ampm.free_deck(ampm.modulation_of(name) if name != ampm.CONTROL else None)
            lines = deck.splitlines()
            self.assertEqual(lines[1], f"Lm 0 nmodl {self.fixture.l_m!r} ic={ampm.FREE_SEED!r}")
            self.assertEqual(lines[3], f"Cm n1 0 {self.fixture.c_m!r}")
            self.assertNotIn("pierce_osc_v1", deck)
            self.assertIn("wrdata im.txt imj", deck)
        scale = ampm.LAMBDA
        self.assertIn(f"Bmodl nmodl n1 V = {scale!r} * cos({math.tau * 10e3!r} * time) * v(0, nmodl)", ampm.free_deck(noise.Modulation(10e3, l=scale)))
        self.assertIn("V = 0.0 * cos(", ampm.free_deck(None))
        # The inductor's envelope equals the resistor's: the same per mille of LAMBDA scales Lm as of Rm.
        self.assertAlmostEqual(ampm.LAMBDA * math.tau * ampm.CARRIER * self.fixture.l_m, 0.75 * self.fixture.r_m, delta=1e-9)

    def test_the_summary_and_the_section_state_the_conversion(self):
        ampm = self.ampm
        buffer = io.StringIO()
        with patch.object(sys, "argv", ["am_pm.py", "summary"]), patch("sys.stdout", buffer):
            ampm.main()
        text = buffer.getvalue()
        for phrase in ('"ratio": 0.30879', '"ratio_db": -10.2067', '"ratio_deg": -5.392', '"current_deg": [0.0098, 0.0446]',
                       '"clock_deg": [12.1501, 0.0385]', '"ratio": 0.276', '"angle_deg": -4.52'):
            self.assertTrue(phrase in text, phrase)
        section, tables = self.section(), self.tables()
        self.stated(section, "This list replaces that of section 45.", "Both DUT rows remain `incomplete` against the draft at `e51a57f`.",
                    "**The two halves of section 45 are the motional current's own, and the quarter turn is the crystal's.**",
                    "+0.010° ± 0.045° over the twenty", "12.150° ± 0.039°", "0.0404∠+88.25°", "0.0111∠+83.73°",
                    "**-11.19 dB under the phase's and -4.52° from it**", "not an integration behind the amplitude's conversion",
                    "**A deck that perturbs the amplitude alone reads the conversion without a frame, and it is static.**",
                    "9257.9, 4617.5 and 2305.1 ppm at 10, 20 and 40 kHz against the 9225.9, 4613.0 and 2306.5 ppm",
                    "**at 18.887, 8.664 and 4.146 ps**", "**61.165, 30.600 and 15.300 ps at 90.04°, 90.08° and 90.17°",
                    "**The amplitude's conversion against the direct path is 0.309 at 10 kHz (-10.2 dB), 0.283 at 20 kHz (-11.0 dB) and 0.271 at 40 kHz (-11.3 dB), at -5.4°, -5.2° and -2.9° from it**",
                    "linear in the depth (the half decks read 0.5008 and 0.5000", "the decks read the records' factor 0.5 dB above at 10 kHz",
                    "**Section 45's item 4 is closed**", "a static conversion of the motional current's amplitude",
                    "not the sustaining stage's amplitude-to-frequency gain", "The control without a modulation reads 0.026 ps",
                    "61.181, 30.591 and 15.295 ps at 90.000°", "**The modulated decks are not settled by the adjacent-window check, by construction.**",
                    "**The fleet's export is the host's own.**", "**The conversion is static.**", "Section 38's item 2 stands as section 45 left it",
                    "The stream's frame is the current's because the seed is a current.**", "klt-sim-cee2ecd50509", "klt-sim-3bd9c2693020")
        # Section 45's text is the record of what it computed and stays.
        record = (ampm.base.HERE / "README.md").read_text().replace("\u2212", "-")
        self.assertEqual(record.count("\n## 45. "), 1)
        self.assertEqual(record.count("\n## 46. "), 1)
        self.stated(record[record.index("\n## 45. "):record.index("\n## 46. ")], "recorded as a hypothesis: the plant's in-phase component moves the amplitude of the oscillation, the amplitude moves the frequency through the sustaining stage")
        paragraphs = (ampm.base.HERE.parent / "README.md").read_text().replace("−", "-").split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#46-" in p)
        self.stated(overview, "by a static conversion a tenth of the direct path", "+0.010° ± 0.045°", "0.309 at 10 kHz (-10.2 dB)",
                    "Section 45's item 4 is closed", "`frames` reads the twenty records' frames from their attached exports, `free` runs the branch's free LC on the host",
                    "Both DUT rows remain `incomplete`")

    def test_the_ratio_of_the_two_decks_is_the_conversion(self):
        ampm = self.ampm
        rows = {}
        for kind, magnitude, phase in (("r", 16.9, -96.3), ("l", 61.2, -91.7)):
            rows[ampm.unit(kind, 10e3, 0.75)] = {"phase_ps": f"{magnitude:.4f}", "phase_deg": f"{phase:.3f}", "amplitude_ppm": "9226",
                                                 "predicted_ppm": "9225.9", "predicted_ps": "61.2"}
        found = ampm.ratio(rows, 10e3)
        self.assertAlmostEqual(found["ratio"], 16.9 / 61.2, delta=2e-4)
        self.assertAlmostEqual(found["ratio_db"], 20.0 * math.log10(16.9 / 61.2), delta=0.05)
        self.assertAlmostEqual(found["ratio_deg"], -4.6, delta=0.05)


SECTION_47_PHRASES: tuple[str, ...] = (
    "the output chain's sources hold five sixths of the period jitter and leave the row's quantity at the white floor",
    "1.7183 ± 0.0057 ps against the every-source twins' 1.8876 ± 0.0007",
    "82.9 % of the variance; 0.7812 ps left in quadrature",
    "the passives read 0.1519 ± 0.0025 ps (0.65 %), so 0.77 ps of the reading is the sustaining stage's sources",
    "-151.28 ± 0.64 dBc/Hz with the chain's sources, at the white floor of their own jitter (-151.55)",
    "the 4.8 dB of section 38 are not the chain's",
    "-10.52 ± 0.98 dB on the rising edge from 7 to 20 kHz",
    "pulse-width modulation at +10 kHz",
    "`noise-qualification/source_groups.py`: `compose`, `read`, `collect`, `probe` and `summary`",
    "Both DUT rows remain `incomplete`",
)

SECTION_47_RECORD: tuple[str, ...] = (
    "**The output chain's sources hold five sixths of the PERIOD-JITTER reading and none of the row's quantity above its white floor.**",
    "1.7183 ± 0.0057 ps against the every-source twins' 1.8876 ± 0.0007 ps: 82.9 % of the variance, and 0.7812 ps left in quadrature",
    "0.1519 ± 0.0025 ps, 0.65 % of the variance",
    "**the 4.8 dB of section 38 is not theirs**",
    "at +10 kHz the sustaining stage's sources reach CLK_OUT as pulse-width modulation, each edge moving against the other, and hardly as phase",
    "`dgrp_t800_chain_r01` | chain | 19 | `cb906439444016ae` | 2013.4",
    "`dgrp_t800_passives_r02` | passives | 3 | `0f5b8059ea84fe72` | 1017.6",
    "`dgrp_t800_stage_r01` | stage | 26 | `2d25bcece6efe267` | 2205.8",
    "0.7576 and 0.7539 ps of filtered period jitter, 0.7558 ± 0.0018 pooled",
    "-150.47 ± 0.56 dBc/Hz against -147.08 ± 1.50 with every source",
    "1.17 dB above its every-source twin in the first realization and 1.87 dB below it in the second",
    "The red departure under 6 kHz",
    "21.65 dB over the -172.12 dBc/Hz section 31 computes for these sources",
    "three groups add in quadrature to 1.8833 ps against the every-source 1.8876 ± 0.0007, 99.5 % of the variance",
    "This list replaces that of section 46.",
    "Both DUT rows remain `incomplete`",
)


SECTION_49_PHRASES: tuple[str, ...] = (
    "the three leads' sources are the pulse-width modulation of CLK_OUT, the reference's a seventh of it, and a displacement of `vref` moves the two edges against each other by 5 ns/V, which predicts the records to within 0.1 to 4 dB",
    "the reference `miref`, `mref` (4 sources) and the leads `mnm`, `mnbd`, `mpbd` (6), each at realizations 1 and 2 of `split-800` on the `sim` profile (807 to 938 s a unit on a c7i.4xlarge)",
    "-133.27 ± 1.48 and -132.28 ± 1.86 dBc/Hz against -134.21 ± 0.13 and -132.48 ± 0.11 (124.2 and 104.7 % of its power; record by record +0.70 ± 1.35 and -0.19 ± 1.75 dB)",
    "and with the reference's alone -141.98 ± 0.61 and -142.27 ± 0.52, 7.8 and 9.8 dB under them and 14 dB over their own mean (-156.04 ± 2.56)",
    "0.5907 ± 0.0052 ps with the leads' sources and 0.3313 ± 0.0010 with the reference's, against the network's 0.6760 ± 0.0062 (76.4 and 24.0 % of the variance)",
    "the two add in quadrature to 0.6773 ps, 100.4 % of it",
    "68.1 and 31.5 % of the network's power, 99.6 % together (-151.04 against -151.02 ± 1.16)",
    "within the network the sets add in power, where the pair's and the network's did not in section 48",
    "Both pools were refused capacity three and five times under `--wait-for-capacity 600` before admission",
    "`noise-qualification/bias_groups.py`: `compose`, `read`, `collect`, `probe`, `computed` and `summary`, with `verify` holding the tables to the sealed exports",
    "`noise-qualification/vref_path.py`: `local`, `read`, `bench`, `verify` and `summary`",
    "Both DUT rows remain `incomplete`",
)

SECTION_49_RECORD: tuple[str, ...] = (
    "**The pulse-width modulation of CLK_OUT at +10 kHz is the three leads'.**",
    "**-133.27 ± 1.48 dBc/Hz against the bias network's -134.21 ± 0.13 and the falling edge -132.28 ± 1.86 against -132.48 ± 0.11**",
    "**-141.98 ± 0.61 and -142.27 ± 0.52**",
    "**0.5907 ± 0.0052 ps with the leads' sources and 0.3313 ± 0.0010 ps with the reference's, against the bias network's 0.6760 ± 0.0062 (76.4 and 24.0 % of the variance); the two add in quadrature to 0.6773 ps, 100.4 % of it.**",
    "**The path is `vref`'s, and it is computed here to within 0.1 to 4 dB.**",
    "**55.57 ± 0.01 ps, 4.96 ns/V**",
    "**61.43 ps and the falling 65.57 ps in antiphase (3.24 rad apart), 5.49 and 5.86 ns/V, their mean 3.82 ps**",
    "**1.83e-14 V²/Hz and the leads' 2.62e-13, 11.6 dB apart**",
    "**-142.03 and -141.46 dBc/Hz for the reference's edges, against the records' -141.98 ± 0.61 and -142.27 ± 0.52; -130.48 and -129.91 for the leads', against -133.27 ± 1.48 and -132.28 ± 1.86; and -130.18 and -129.62 for the network's, against -134.21 ± 0.13 and -132.48 ± 0.11**",
    "The mean is not predicted",
    "`dbn_t800_reference_r01` | reference | 4 | `6eb7ed06c3ede05f` | 807.4",
    "`dbn_t800_leads_r02` | leads | 6 | `7291e48fb15e51bd` | 886.6",
    "**The leads' sources hold three quarters of the network's period jitter and the reference's the rest.**",
    "**Each edge is the leads' at the frequencies of the row.**",
    "**Within the network the two sets add in power.**",
    "99.6 % together, -151.04 against -151.02 ± 1.16 dBc/Hz**",
    "**A constant displacement moves the two edges against each other and not their mean.**",
    "**At 10 kHz the displacement reaches both edges in antiphase and their mean 24 dB less.**",
    "**The AC bench puts the leads' noise at `vref` 11.6 dB over the reference's at +10 kHz.**",
    "**The reference's edges are predicted to within 0.1 and 0.8 dB at the row's offset**",
    "**The ordering and the opposition are the path's.**",
    "**The mean of the edges is not the path's.**",
    "**Section 48's item 2 is answered: the modulation is the leads'.**",
    "**Section 48's item 1 is answered for the edges: the path is the reference's level at XOUT against the buffer's fixed trip point, and it is computed.**",
    "`vref_t800_ref` | nothing | `f9e4e3b7765ed55c` | 778.3 | `545f145bccf174d8`",
    "`vref_t800_30k` | a 30 kHz sinusoid of 0.5 µA | `cdd1274ac72e21ca` | 783.3 | `52c3b306e511962b`",
    "`bias-reference` | `klt-sim-588081b11e66` | `sim` | c7i.4xlarge | 2 | 10:19:50 | 833",
    "`bias-leads` | `klt-sim-4d787960ca57` | `sim` | c7i.4xlarge | 2 | 10:27:05 | 949",
    "This list replaces that of section 48.",
    "Both rows remain `incomplete`",
)

SECTION_49_PATH_PHRASES: tuple[str, ...] = (
    "A constant 11.15 mV moves the rising edge 56.5 ps earlier and the falling edge 54.6 ps later (half the distance of the edges 55.57 ± 0.01 ps, 4.96 ns/V, their mean 1.0 ps)",
    "at 10 kHz the rising edge carries 61.43 ps and the falling 65.57 ps in antiphase (5.49 and 5.86 ns/V) and their mean 3.82 ps, 24 dB under; at 30 kHz 5.79 and 6.61 ns/V",
    "gives the impedance of `vref` (22.39 kΩ)",
    "1.83e-14 V²/Hz from the reference's sources and 2.62e-13 from the leads' (the two NMOS leads' 1/f noise through `mpbd` and `miref`), 11.6 dB apart",
    "within 0.1 to 4.0 dB, where section 31's bench stands 22 to 30 dB under the same records in the mean of the edges",
    "The mean is not the path's (-166.16, -154.61 and -154.32 predicted against -156.04 ± 2.56, -152.69 ± 0.19 and -151.02 ± 1.16 read)",
)

SECTION_49_PATH_RECORD: tuple[str, ...] = (
    "### The path: `vref` to the two edges",
    "the deck with no current exports the record `545f145bccf174d8`, section 35's `sbase_t800` byte for byte",
    "The rising edge of CLK_OUT moves 56.5 ps earlier and the falling edge 54.6 ps later",
    "**5.49 and 5.86 ns/V**; half their distance 63.42 ps (5.67 ns/V); their mean **3.82 ps (0.34 ns/V), 24.1 and 24.7 dB under the edges**",
    "**5.79 and 6.61 ns/V**; half their distance 69.41 ps (6.20 ns/V); their mean 4.91 ps (0.44 ns/V), 22.4 and 23.6 dB under",
    "The transfer rises 1.16 dB from the constant to 10 kHz and 0.78 dB more to 30 kHz",
    "`miref` 22.38 kΩ, `mpbd` 22.33, `mnm` 22.18, `mnbd` 19.90 kΩ at +10 kHz",
    "1.9 to 10.1 dB over",
    "1. **The reference's edges are predicted to within 0.1 and 0.8 dB at the row's offset**",
    "3. **The mean of the edges is not the path's.**",
    "those runs are not records",
)


SECTION_50_PHRASES: tuple[str, ...] = (
    "the pulse-width modulation of CLK_OUT is the NMOS bias branch's, the PMOS diode's sources 2.5 % of its power in each edge",
    "the NMOS bias branch `mnm`, `mnbd` (4 sources) and the PMOS diode `mpbd` (2), each at realizations 1 and 2 of `split-800` on the `sim` profile (1013 to 1097 s a unit on an m6i.4xlarge)",
    "-133.55 ± 1.53 and -132.33 ± 1.87 dBc/Hz against -133.27 ± 1.48 and -132.28 ± 1.86 (93.8 and 99.0 % of its power; record by record -0.30 ± 0.05 and -0.05 ± 0.01 dB)",
    "and with the diode's alone -149.24 ± 2.22 and -147.90 ± 3.00, 15.7 and 15.6 dB under them and 16.0 and 17.4 dB over their own mean (-165.28 ± 0.44), as the AC bench's split of 15.18 dB at `vref` has them",
    "0.5250 ± 0.0043 ps with the branch's sources and 0.2670 ± 0.0006 with the diode's, against the leads' 0.5907 ± 0.0052 (79.0 and 20.4 % of the variance); the two add in quadrature to 0.5890 ps, 99.4 % of it",
    "The path, given the two sets, stands 1.2 to 3.5 dB over their edges at +10 kHz and +30 kHz, as over the leads'",
    "`noise-qualification/lead_groups.py`: `compose`, `read`, `collect`, `probe`, `computed`, `predicted` and `summary`, with `verify` holding the tables to the sealed exports",
    "Both DUT rows remain `incomplete`",
)

SECTION_50_RECORD: tuple[str, ...] = (
    "**The pulse-width modulation of CLK_OUT at +10 kHz is the NMOS bias branch's.**",
    "**-133.55 ± 1.53 dBc/Hz against the leads' -133.27 ± 1.48 and the falling edge -132.33 ± 1.87 against -132.28 ± 1.86**",
    "**-149.24 ± 2.22 and -147.90 ± 3.00**",
    "**0.5250 ± 0.0043 ps with the branch's sources and 0.2670 ± 0.0006 ps with the diode's, against the leads' 0.5907 ± 0.0052 (79.0 and 20.4 % of the variance); the two add in quadrature to 0.5890 ps, 99.4 % of it.**",
    "Section 49's path, given the two sets, puts their edges 2.3 to 3.5 dB over the records at +10 kHz and 1.2 to 2.9 dB over at +30 kHz, and their ordering 15.2 dB apart where the records read 15.6 to 16.7 dB",
    "`dld_t800_nmirror_r01` | nmirror | 4 | `1c76bb10e6a2f448` | 1097.1",
    "`dld_t800_pdiode_r02` | pdiode | 2 | `bf5041989991abaf` | 1012.7",
    "**The NMOS bias branch's sources hold four fifths of the leads' period jitter and the PMOS diode's the rest.**",
    "**Each edge is the NMOS bias branch's at the frequencies of the row.**",
    "**The split is the bench's.**",
    "**The two sets add in power in each edge and in their half-distance, and over two realizations not in their mean.**",
    "**The prediction stands over both sets' edges as it stands over the leads'**",
    "**The mean of the edges is not the path's for either set**",
    "This list replaces that of section 49.",
    "Both rows remain `incomplete`",
)

SECTION_50_PATH_PHRASES: tuple[str, ...] = (
    "and the transfer of `vref` to each edge saturates by 60 kHz, the path predicting the edges to within 1 dB from 200 kHz to 1.8 MHz",
    "section 49's deterministic deck with its 0.5 µA sinusoid into `vref` at 60 kHz, 100 kHz, 350 kHz and 1 MHz, four decks as one pool on the `sim` profile (893 to 906 s a unit), reproducing section 49's 10 kHz deck byte for byte through the same composition",
    "Per 11.19 mV of `vref` the rising edge carries 65.28, 65.38, 65.05 and 62.30 ps and the falling 75.15, 75.41, 75.10 and 71.83 (5.83 and 6.71 ns/V at 60 kHz, 5.83 and 6.73 at 350 kHz, 5.74 and 6.62 at 1 MHz) against 5.49 and 5.86 at 10 kHz",
    "the path predicts the three sets' edges to within 0.4 dB from 200 to 600 kHz and within 1.0 dB from 600 kHz to 1.8 MHz, where at +10 kHz and +30 kHz it stands 0.1 to 4.0 dB over the records, and the mean of the edges 1.3 to 10.1 dB under them in every band",
    "The band from 60 to 200 kHz is the deck's line's in every set",
    "The three pools were submitted under `--wait-for-capacity 600` and each admitted within its wait (the branch's at its fifth ask)",
    "`noise-qualification/vref_offsets.py`: `compose`, `read`, `collect`, `probe`, `table`, `predicted` and `summary`, with `verify`",
    "Both DUT rows remain `incomplete`",
)

SECTION_50_PATH_RECORD: tuple[str, ...] = (
    "**The transfer of `vref` to each edge saturates by 60 kHz, and the path predicts each edge to within 1 dB from 200 kHz to 1.8 MHz.**",
    "**65.28, 65.38, 65.05 and 62.30 ps and the falling 75.15, 75.41, 75.10 and 71.83 ps, 5.83 and 6.71 ns/V at 60 kHz, 5.84 and 6.74 at 100 kHz, 5.83 and 6.73 at 350 kHz and 5.74 and 6.62 at 1 MHz**",
    "**to within 0.4 dB**",
    "**and from 600 kHz to 1.8 MHz to within 1.0 dB**",
    "`vref_t800_60k` | a 60 kHz sinusoid of 0.5 µA | `c1664aea81d9cacc` | 905.5 | `214b3bd2171612f8`",
    "`vref_t800_1m` | a 1 MHz sinusoid of 0.5 µA | `1aeca985652155e5` | 900.6 | `fc78e824af1bb3de`",
    "**The transfer of each edge saturates by 60 kHz.**",
    "**The two edges stay in antiphase to 1 MHz and their mean under them.**",
    "**The decks are the reference's clock.**",
    "**From 200 kHz to 1.8 MHz the path predicts each edge to within 1 dB.**",
    "**The over-prediction of the edges is the two lowest bands'.**",
    "**The band from 60 to 200 kHz is the deck's line's, not the sources'.**",
    "**The mean of the edges stays off the path's in every band**",
    "**Section 49's item 2 is answered: the modulation is the NMOS bias branch's.**",
    "**Section 49's item 3 is half answered: the transfer is read at seven offsets, and the prediction holds above 200 kHz.**",
    "**The three pools ran on the fleet, the deterministic four with the noise decks.**",
    "`leads-nmirror` | `klt-sim-3c96e0c7006c` | `sim` | m6i.4xlarge | 2 | 12:32:27 | 1109",
    "`vref-offsets` | `klt-sim-771930993259` | `sim` | m6i.4xlarge | 4 | 12:39:03 | 920",
    "Both rows remain `incomplete`",
)


SECTION_51_PHRASES: tuple[str, ...] = (
    "the period jitter and each edge add in power across the three sets, the mean of the edges adds in power to the stage's own records "
    "where the bands resolve it, and a record's mean scatters 2 to 4 dB at +10 kHz",
    "one pool a set with a worker per deck on the `sim` profile (1080 to 1387 s a unit on an m6i.4xlarge), all eighteen settled",
    "0.3284 ± 0.0010 ps with the pair's sources, 0.5898 ± 0.0012 with the leads' and 0.3289 ± 0.0011 with the reference's, against the "
    "every-source records' 1.8889 ± 0.0059 (3.0, 9.75 and 3.0 % of the variance; in quadrature 0.7509 ps, 99.4 % of the stage's own "
    "0.7558 ± 0.0018, 98.7 % of its variance)",
    "the leads' set holds 93.0 and 90.0 % of the every-source power in the rising and the falling edge, the pair's 7.2 and 13.4 % and the "
    "reference's 8.9 and 7.2 %, and the three sets' sums stand within 0.5 dB of the every-source records in each edge and in their "
    "half-distance, record by record -0.02 ± 0.52 to +0.23 ± 0.36 dB",
    "the three sets read -151.85 ± 1.11 (pair), -150.79 ± 0.78 (leads) and -156.11 ± 1.48 dBc/Hz (reference), 78 % of the every-source "
    "power together (-147.61 against -146.53 ± 0.54), record by record -1.27 ± 0.83 dB from the every-source twins, from -4.52 to +2.89 dB",
    "From 200 kHz the three sets' means add in power to the stage's own group records to within 0.2 dB (-156.35 against -156.51 ± 0.08 and "
    "-158.43 against -158.35 ± 0.23), and from 20 to 60 kHz the sum stands 2.87 ± 0.43 dB under the every-source records in eight of eight, "
    "the chain's set's share",
    "against the stage-only deck's two matched records the sum stands +3.37 and -0.41 dB, the six new realizations cannot determine what "
    "caused the first, and stage additivity from 7 to 20 kHz stays open",
    "against a measured scatter of the eight realizations' means of 3.13, 2.20 and 4.17 dB: how much of it the estimator causes is open, "
    "as is the scatter of the NMOS bias branch alone",
    "would read 6.6 dB low by subtraction, assuming additivity",
    "`noise-qualification/more_realizations.py`: `compose`, `read`, `collect`, `probe`, `offsets`, `edges` and `summary`, with `verify` "
    "holding the four tables to the sealed exports",
    "Both DUT rows remain `incomplete`",
)

SECTION_51_RECORD: tuple[str, ...] = (
    "**The period jitter and each edge add in power across the three sets.**",
    "**From 7 to 20 kHz the leads' set holds 93.0 and 90.0 % of the every-source power in the rising and the falling edge, the pair's 7.2 and "
    "13.4 % and the reference's 8.9 and 7.2 %, and the three sets' sums stand within 0.5 dB of the every-source records in each edge and in "
    "their half-distance**",
    "**The mean of the edges adds in power to the stage's own records where the bands resolve it, and at the row's band it is open.**",
    "**-151.85 ± 1.11 (pair), -150.79 ± 0.78 (leads) and -156.11 ± 1.48 dBc/Hz (reference)**",
    "**record by record the sum stands -1.27 ± 0.83 dB from the every-source twins, from -4.52 to +2.89 dB**",
    "**The measured scatter of a record, beside the within-record error.**",
    "these figures do not determine how much of the variation the estimator causes",
    "**3.13 dB with the pair's sources, 2.20 with the leads' and 4.17 with the reference's**",
    "`dsub_t800_pair_r03` | pair | 10 | `3777dbd8dab19124` | 1381.6",
    "`dbn_t800_leads_r08` | leads | 6 | `824d12d598eb3ec3` | 1200.4",
    "`dbn_t800_reference_r05` | reference | 4 | `61ac62f4744a8b1e` | 1095.0",
    "**The three sets add in quadrature to the stage's period jitter.**",
    "**A record's share is its set's, not its realization's**",
    "**Each edge is the leads' at the frequencies of the row.**",
    "**In each edge and in their half-distance the three sets add in power in the two lowest bands**",
    "**The band from 60 to 200 kHz is the deck's line's in every set**",
    "**From 200 kHz the three sets' means add in power to the stage's own records to within 0.2 dB**",
    "**At the row's band the sum is not resolved from addition in power.**",
    "**From 20 to 60 kHz the three sets leave 45 % of the every-source power in the mean, and the chain's set holds it**",
    "**Stage additivity from 7 to 20 kHz stays open.**",
    "**Section 50's item 3 and section 48's item 3 are answered in part.**",
    "**The measured scatter of a record is 2.20 to 4.17 dB at the row's band**",
    "under an additivity assumption that stays open for the stage at this band",
    "**No cheaper deck for the row's records from leaving a group out.**",
    "**The mean of the edges is still off every computed path**",
    "**The three pools ran on the `sim` profile, one worker a deck.**",
    "`more-pair` | `klt-sim-4297724290e3` | `sim` | m6i.4xlarge | 6 | 15:15:22 | 1461",
    "`more-reference` | `klt-sim-f74c0e898396` | `sim` | m6i.4xlarge | 6 | 15:25:02 | 1114",
    "This list replaces that of section 50.",
    "Both rows remain `incomplete`",
)


class SourceGroups(unittest.TestCase):
    """The candidate's noise sources read by groups on the ``T/800`` deck of section 29's records: a named subset of
    the injection that keeps every kept source where the full one has it, the group decks, and the reading of a group
    beside its every-source twins (noise record section 47)."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("source_groups", directory / "source_groups.py")
            cls.groups = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.groups)

    def source_lines(self, text: str) -> dict[str, str]:
        return {line.split()[0]: line for line in text.splitlines()
                if line[:2] in ("Bw", "Bf", "Bn") and (" I = " in line or " V = " in line)}

    def test_the_groups_are_the_candidate_s_own_instances_and_resistors(self):
        groups, dut_lines = self.groups.groups(), dut.load_dut()
        names = {dev["name"] for dev in noise.dut_devices("\n".join([*dut_lines, noise.X1_CARD]))}
        self.assertEqual(set(groups["chain"]), set(noise.BUFFER_DEVICES))
        self.assertEqual(len(groups["chain"]), 10)
        self.assertEqual(len(groups["stage"]), 15)
        self.assertEqual(set(groups["stage"]) | set(groups["chain"]), names)
        self.assertFalse(set(groups["stage"]) & set(groups["chain"]))
        self.assertEqual(groups["passives"], ("xrbias", "xrf"))
        self.assertEqual(set(groups["passives"]), {r["name"] for r in noise.dut_resistors(dut_lines)})
        self.assertEqual((self.groups.KINDS, self.groups.STEPS, self.groups.REALIZATIONS), (("chain", "stage", "passives"), 800, (1, 2)))
        self.assertEqual(self.groups.unit("stage", 2), "dgrp_t800_stage_r02")
        self.assertEqual(self.groups.kind_of("dgrp_t800_passives_r01"), "passives")

    def test_a_subset_keeps_every_kept_source_where_the_full_injection_has_it(self):
        lines = dut.load_dut()
        table = json.loads((Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "switching-sources.json").read_text())
        resistances = {"xrbias": 87768.778854, "xrf": 1030678.919}
        quiet = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        common = (table["devices"], lines, resistances, dut.NOMINAL.temp_c, 0.3125e-9)
        full = noise.dut_injection(*common, shift=3, dense=True, **quiet)
        chain = [dev["name"] for dev in noise.buffer_devices(lines)]
        kept = noise.dut_injection(*common, shift=3, dense=True, only=chain, **quiet)
        self.assertEqual(kept.only, tuple(chain))
        self.assertIsNone(full.only)
        by_source = {(record["device"], record["kind"]): record for record in full.sources}
        for record in kept.sources:
            self.assertEqual(record, by_source[record["device"], record["kind"]])
        self.assertTrue(all(record["device"] in chain for record in kept.sources))
        self.assertEqual(len(full.sources), 47)
        self.assertEqual(len(kept.sources), 19)
        self.assertEqual(len(passives_sources := noise.dut_injection(*common, shift=3, dense=True, only=("mdp1", "mtail"), **quiet).sources), 4)
        # Every line the subset renders is the full injection's own, in its order, and nothing else's.
        self.assertEqual(kept.lines, tuple(line for line in full.lines if line in set(kept.lines)))
        self.assertLess(len(kept.lines), len(full.lines))
        self.assertEqual(sum(line.startswith("Bw") for line in kept.lines), 10)
        self.assertEqual(sum(line.startswith("Bf") for line in kept.lines), 9)
        # The passives: both resistors keep the stream and shift the full injection gives them, and the body carries
        # the resistor with its source.
        passives = noise.dut_injection(*common, shift=3, dense=True, only=("xrbias", "xrf"), **quiet)
        self.assertEqual([r["kind"] for r in passives.sources], ["resistor", "resistor"])
        for record in passives.sources:
            self.assertEqual(record, by_source[record["device"], record["kind"]])
        self.assertEqual(passives.lines, ())
        self.assertEqual(passives.dut_lines, full.dut_lines)
        # A group's deck with both resistors kept and the rest out is the full body where the resistors are concerned.
        stage = noise.dut_injection(*common, shift=3, dense=True, only=("mdp1",), **quiet)
        self.assertNotEqual(stage.dut_lines, full.dut_lines)
        self.assertEqual([line for line in stage.dut_lines if line.startswith("XR")], [line for line in lines if line.startswith("XR")])
        for bad in ((), ("mdp1", "mdp1"), ("mdp1", "mdpx"), ("xrbias", "nowhere")):
            with self.assertRaisesRegex(ValueError, "subset|names"):
                noise.dut_injection(*common, shift=3, dense=True, only=bad, **quiet)

    def test_the_metadata_names_the_subset_and_refuses_a_mismatched_deck(self):
        lines = dut.load_dut()
        table = json.loads((Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "switching-sources.json").read_text())
        quiet = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        kept = noise.dut_injection(table["devices"], lines, {"xrbias": 87768.778854, "xrf": 1030678.919}, dut.NOMINAL.temp_c,
                                  0.3125e-9, shift=7, dense=True, only=("mb1n",), **quiet)
        text = kept.deck_metadata(lines, dut.NOMINAL.temp_c, 0.3125e-9, crystal=False, shift=7)
        self.assertIn("source_only=mb1n ", text)
        self.assertTrue(text.endswith("sources=devices"))
        with self.assertRaisesRegex(ValueError, "realization"):
            kept.deck_metadata(lines, dut.NOMINAL.temp_c, 0.3125e-9, crystal=False, shift=0)

    def test_the_group_decks_are_section_29_s_with_the_other_sources_out(self):
        groups, dense = self.groups, self.groups.dense
        full = dense.deck(dense.split_unit(800, 1))
        # The full injection still composes the recorded deck of section 29.
        self.assertEqual(hashlib.sha256(full.encode()).hexdigest()[:16], "f049327201f42f75")
        self.assertEqual(len(self.source_lines(full)), 48)
        for kind in self.groups.KINDS:
            for r in self.groups.REALIZATIONS:
                every = self.source_lines(dense.deck(dense.split_unit(800, r)))
                options = self.groups.unit_options()[self.groups.unit(kind, r)]
                twin = dense.unit_options()[dense.split_unit(800, r)]
                self.assertEqual({k: v for k, v in options.items() if k not in ("only", "crystal")},
                                 {k: v for k, v in twin.items() if k != "dense"} | {"dense": True})
                self.assertEqual(options["only"], self.groups.groups()[kind])
                self.assertEqual(options["crystal"], kind == "passives")
                text = self.groups.deck(self.groups.unit(kind, r))
                header = next(line for line in text.splitlines() if line.startswith("* dut="))
                self.assertIn(f"source_shift={r * noise.REALIZATION_STRIDE} ", header)
                self.assertIn(f"source_only={','.join(self.groups.groups()[kind])} ", header)
                self.assertIn(" held_streams=dense ", header)
                found = self.source_lines(text)
                self.assertTrue(all(every.get(name) == line for name, line in found.items()), kind)
                if kind == "passives":
                    self.assertTrue(header.endswith("sources=crystal,resistors"))
                    self.assertIn(" nt=3.125e-10 source=held ", header)
                    self.assertEqual(len(found), 3)
                    self.assertTrue(any(name == "Bnrm" for name in found))
                else:
                    self.assertTrue(header.endswith("sources=devices"))
                    self.assertIn(" nt=None ", header)
                    self.assertEqual(len(found), {"chain": 19, "stage": 26}[kind])
                    self.assertFalse(any(name == "Bnrm" for name in found))
                    self.assertIn("Rm n2 xout 20.0", text.splitlines())
                    self.assertNotIn("Bnrm", text)
        self.assertEqual(self.groups.JOBS, {f"groups-{kind}": tuple(self.groups.unit(kind, r) for r in (1, 2)) for kind in self.groups.KINDS})
        self.assertEqual(set(self.groups.TIMEOUT_S), set(self.groups.KINDS))
        self.assertLess(max(self.groups.TIMEOUT_S.values()) + noise.KLT_RESERVE_S, self.groups.base.LONG_UNIT_S)

    def test_a_group_is_read_beside_its_twins(self):
        groups, dense = self.groups, self.groups.dense
        rows = {}
        for r in (1, 2):
            rows[dense.split_unit(800, r)] = {"filtered_rms_ps": "1.8888", "settled": "True", "band": "-146.00"}
            rows[groups.unit("chain", r)] = {"filtered_rms_ps": "1.7000", "settled": "True", "band": "-146.00" if r == 1 else "-146.50"}
        rows[groups.unit("stage", 1)] = {"filtered_rms_ps": "0.8000", "settled": "True", "band": "-156.00"}
        rows[dense.split_unit(800, 3)] = {"filtered_rms_ps": "9.0", "settled": "True", "band": "9.0"}
        self.assertEqual(groups.group(rows, "chain"), {r: rows[groups.unit("chain", r)] for r in (1, 2)})
        self.assertEqual(groups.every(rows, "stage"), {1: rows[dense.split_unit(800, 1)]})
        self.assertEqual(groups.group(rows, "passives"), {})
        found = groups.levels(rows, "chain", "band")
        self.assertEqual(found["records"], 2)
        self.assertAlmostEqual(found["group"][0], 10 * math.log10((10 ** -14.6 + 10 ** -14.65) / 2))
        self.assertAlmostEqual(found["share"], 10 ** ((found["group"][0] - found["every"][0]) / 10))
        self.assertAlmostEqual(found["difference_db"], -0.243, delta=1e-3)
        self.assertAlmostEqual(found["remainder_db"], groups.remainder(-146.0, found["group"][0]))
        self.assertAlmostEqual(found["remainder_db"], -158.65, delta=0.02)
        self.assertEqual(found["twins"]["records"], 2)
        self.assertAlmostEqual(found["twins"]["change_db"], -0.25)
        self.assertTrue(math.isnan(found["twins"]["correlation"]))
        self.assertEqual(groups.remainder(-146.0, -146.0), -math.inf)
        self.assertNotIn("group", groups.levels(rows, "passives", "band"))
        jitter = groups.jitter(rows, "chain")
        self.assertAlmostEqual(jitter["group"]["rms_ps"], 1.7)
        self.assertAlmostEqual(jitter["every"]["rms_ps"], 1.8888)
        self.assertAlmostEqual(jitter["share"], (1.7 / 1.8888) ** 2)
        self.assertAlmostEqual(jitter["remainder_ps"], math.sqrt(1.8888 ** 2 - 1.7 ** 2))
        self.assertAlmostEqual(jitter["floor_db"]["group"], 10 * math.log10(math.pi ** 2 * groups.CARRIER * (1.7e-12) ** 2))
        self.assertIsNone(groups.jitter(rows, "passives"))
        self.assertEqual(groups.COMPUTED_DB, {"chain": -151.1, "stage": -172.12, "passives": -200.8})

    def test_the_crystal_switch_refuses_a_crystal_source_setting(self):
        options = self.groups.unit_options()[self.groups.unit("chain", 1)]
        for bad in ({"nt": options["hold"]}, {"source": "held"}, {"stream": 0}, {"sources": "crystal"}):
            with self.assertRaisesRegex(ValueError, "noiseless"):
                self.groups.base.seeded_pair.deck(**(options | bad))

    def sealed_run(self, root: Path, statuses: dict[str, str]) -> dict:
        """A sealed ``groups-stage`` run of job ``klt-sim-a`` under ``root``, its units of the given statuses."""
        out = root / "groups-stage"
        decks, run = out / "decks", out / "run"
        decks.mkdir(parents=True)
        units = []
        for name, status in statuses.items():
            (decks / f"{name}.spice").write_text(name)
            udir = run / name
            udir.mkdir(parents=True)
            digests = {}
            for file in (*noise._UNIT_STREAMS, "jit.txt"):
                (udir / file).write_text(f"{name} {file}")
                digests[file] = noise._sha256(udir / file)
            passed = status == "pass"
            units.append({"id": name, "status": status, "deck": f"{name}.spice", "outputs": ["jit.txt"],
                          "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                          "manifest": {"version": noise._MANIFEST_VERSION,
                                       "outputs": {"jit.txt": digests["jit.txt"]} if passed else {},
                                       "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
        report = {"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}
        (run / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
        return report

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.groups, "BUILD", Path(directory)):
            self.sealed_run(Path(directory), {self.groups.unit("stage", 1): "timeout"})
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                self.groups.read("groups-stage", "klt-sim-b")

    def test_collection_keeps_failed_runs_and_fills_missing_tables_once(self):
        groups, root = self.groups, None
        passed, failed = groups.unit("stage", 1), groups.unit("stage", 2)

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, {passed: "pass", failed: "timeout"})
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(groups, BUILD=root, **paths), patch.object(groups.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                groups.collect()
                self.assertEqual({k: r["status"] for k, r in groups.base.recorded(paths["RECORD"]).items()},
                                 {passed: "pass", failed: "timeout"})
                complete = {key: path.read_text() for key, path in paths.items()}
                for key in ("STATES", "OFFSET", "EDGE"):
                    self.assertEqual(list(groups.base.recorded(paths[key])), [passed])
                    paths[key].unlink()
                groups.collect()
                groups.collect()
                self.assertEqual({key: path.read_text() for key, path in paths.items()}, complete)
                # A waveform with no sealed report is no record.
                (root / "groups-stage" / "run" / noise.KLT_SEALED_REPORT).unlink()
                self.assertEqual(groups.collected(), [])
                self.assertEqual(groups.waveforms(groups.exports(groups.collected())), [])

    def test_the_section_states_the_groups_reading(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#47-" in p)
        # a paragraph of its own, not run on from section 46's entry
        self.assertTrue(overview.startswith("The candidate's noise sources read by groups"), overview[:80])
        self.assertNotIn("(noise-qualification/README.md#46-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 47. "):record.index("\n## 48. ")]
        for phrase in SECTION_47_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_47_PHRASES:
            self.assertTrue(phrase in overview, phrase)


SECTION_48_PHRASES: tuple[str, ...] = (
    "the bias and reference network's sources are the pulse-width modulation of CLK_OUT and four fifths of the stage's period jitter, and the pair's sources are the rest",
    "on the `sim` profile, whose ceiling the sets' decks fit (1122 to 1387 s a unit against the stage's 2109 to 2206)",
    "-134.21 ± 0.13 and -132.48 ± 0.11 dBc/Hz against -133.87 ± 1.11 and -133.25 ± 2.01, 16.8 and 18.5 dB over their mean (-151.02 ± 1.16)",
    "each edge stands 7.3 to 10.4 dB under the stage's records and with the enable devices' 26 dB under, at the deck's own reading",
    "0.6760 ± 0.0062 ps with the bias network's sources, 0.3285 ± 0.0018 with the pair's and 0.0976 ± 0.0017 with the enable devices', against the stage twins' 0.7558 ± 0.0018",
    "the three add in quadrature to 0.7579 ps, 100.6 % of it",
    "22.91 and 23.61 dB over the -175.71 and -174.63 section 31 computes for the two sets alike",
    "the mean does not add in power between them",
    "`noise-qualification/stage_groups.py`: `compose`, `read`, `collect`, `probe`, `computed` and `summary`",
    "Both DUT rows remain `incomplete`",
)

SECTION_48_RECORD: tuple[str, ...] = (
    "**The pulse-width modulation of CLK_OUT at +10 kHz is the bias and reference network's.**",
    "92.3, 119.3 and 107.2 % of the stage's power",
    "**The period jitter is four fifths the bias network's, and the sets add in quadrature.**",
    "**0.6760 ± 0.0062 ps with the bias network's sources, against the stage twins' 0.7558 ± 0.0018 ps: 80.0 % of the variance; 0.3285 ± 0.0018 ps with the pair's (18.9 %) and 0.0976 ± 0.0017 ps with the enable devices' (1.7 %)**",
    "**0.7579 ps against the stage's 0.7558 ± 0.0018: 100.6 % of the variance**",
    "**22.91 and 23.61 dB over it**",
    "1.9 dB above the stage records' -150.47 ± 0.56 and 1.5 dB below the every-source records' -147.08 ± 1.50",
    "The edges do add in power",
    "`dsub_t800_pair_r01` | pair | 10 | `ab9667f014a977dc` | 1387.4",
    "`dsub_t800_bias_r02` | bias | 10 | `d06fe6a7260caf6d` | 1373.7",
    "`dsub_t800_enable_r01` | enable | 6 | `cbb3bd37f4f45437` | 1130.2",
    "**The path of the pulse-width modulation is the reference's, not the crystal's.**",
    "40 and 42 dB over the computed, with the two edges 16.8 and 18.5 dB over their mean",
    "**The pair's sources reach the row's quantity by a path 23 dB above section 31's bench, as the bias network's do.**",
    "**The mean of the edges does not add in power between the pair and the bias network over two realizations.**",
    "**The pools ran on the `sim` profile, not `simlong`.**",
    "`klt-sim-81af2c226475` | `sim` | m6i.4xlarge | 2 | 07:41:18 | 1400",
    "`klt-sim-88b065a874c0` | `sim` | c6i.4xlarge | 2 | 07:52:32, admitted 07:56:31 | 1142",
    "This list replaces that of section 47.",
    "Both DUT rows remain `incomplete`",
)


class StageGroups(unittest.TestCase):
    """The sustaining stage's fifteen instances read in three sets on section 47's ``stage`` deck: a partition of the
    stage's instances, the set decks as the stage deck's twins in what they carry, the reading of a set beside the
    stage's and the every-source records, and what section 31 computes for each set (noise record section 48)."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("stage_groups", directory / "stage_groups.py")
            cls.sets = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.sets)

    def source_lines(self, text: str) -> dict[str, str]:
        return {line.split()[0]: line for line in text.splitlines()
                if line[:2] in ("Bw", "Bf", "Bn") and (" I = " in line or " V = " in line)}

    def test_the_sets_partition_the_stage_s_own_instances(self):
        sets, groups = self.sets.groups_of_stage(), self.sets.groups.groups()
        self.assertEqual((self.sets.KINDS, self.sets.STEPS, self.sets.REALIZATIONS), (("pair", "bias", "enable"), 800, (1, 2)))
        self.assertEqual(set(sets), set(self.sets.KINDS))
        self.assertEqual(sorted(name for only in sets.values() for name in only), sorted(groups["stage"]))
        self.assertEqual(len(groups["stage"]), 15)
        for name, only in sets.items():
            self.assertEqual(len(set(only)), len(only), name)
            self.assertFalse(set(only) & set(groups["chain"]), name)
        self.assertEqual(sets["pair"], ("mdp1", "mdp2", "mtail", "mlm", "mlr"))
        self.assertEqual(sets["bias"], ("mnm", "mnbd", "mpbd", "miref", "mref"))
        self.assertEqual(sets["enable"], ("menn", "menp", "menip", "menin", "mpdn"))
        self.assertEqual(self.sets.unit("bias", 2), "dsub_t800_bias_r02")
        self.assertEqual(self.sets.kind_of("dsub_t800_enable_r01"), "enable")
        self.assertEqual(self.sets.stage_unit(1), "dgrp_t800_stage_r01")
        # A set that is not a partition of the stage is refused.
        with patch.object(self.sets, "SETS", {"pair": ("mdp1",), "bias": ("mdp2",), "enable": ("mtail",)}):
            with self.assertRaisesRegex(ValueError, "partition"):
                self.sets.groups_of_stage()

    def test_the_set_decks_are_section_47_s_stage_deck_with_the_other_instances_out(self):
        sets, groups, dense = self.sets, self.sets.groups, self.sets.groups.dense
        self.assertEqual((sets.PROFILE, dense.BUILD.with_name("stage")), ("sim", sets.BUILD))
        # Section 47's stage deck still composes as recorded, and the every-source deck keeps its digest.
        self.assertEqual(hashlib.sha256(groups.deck(groups.unit("stage", 1)).encode()).hexdigest()[:16], "2d25bcece6efe267")
        self.assertEqual(hashlib.sha256(dense.deck(dense.split_unit(800, 1)).encode()).hexdigest()[:16], "f049327201f42f75")
        recorded = {"pair": ("ab9667f014a977dc", "b7af3cde481fc007"), "bias": ("be3226178b051235", "d06fe6a7260caf6d"),
                    "enable": ("cbb3bd37f4f45437", "d6d39d7c76be5466")}
        sources = {"pair": 10, "bias": 10, "enable": 6}
        for kind in sets.KINDS:
            for r in sets.REALIZATIONS:
                stage = self.source_lines(groups.deck(groups.unit(kind="stage", realization=r)))
                every = self.source_lines(dense.deck(dense.split_unit(800, r)))
                options = sets.unit_options()[sets.unit(kind, r)]
                twin = dense.unit_options()[dense.split_unit(800, r)]
                self.assertEqual({k: v for k, v in options.items() if k not in ("only", "crystal")},
                                 {k: v for k, v in twin.items() if k != "dense"} | {"dense": True})
                self.assertEqual(options["only"], sets.groups_of_stage()[kind])
                self.assertFalse(options["crystal"])
                text = sets.deck(sets.unit(kind, r))
                header = next(line for line in text.splitlines() if line.startswith("* dut="))
                self.assertIn(f"source_shift={r * noise.REALIZATION_STRIDE} ", header)
                self.assertIn(f"source_only={','.join(sets.groups_of_stage()[kind])} ", header)
                self.assertIn(" held_streams=dense ", header)
                self.assertTrue(header.endswith("sources=devices"))
                self.assertIn(" nt=None ", header)
                found = self.source_lines(text)
                self.assertEqual(len(found), sources[kind], (kind, r))
                self.assertEqual(sum(name.startswith("Bw") for name in found), 5)
                self.assertEqual(sum(name.startswith("Bf") for name in found), sources[kind] - 5)
                # Every card the set renders is the every-source deck's own and the stage deck's own, and no other.
                self.assertTrue(all(every.get(name) == line for name, line in found.items()), kind)
                self.assertTrue(all(stage.get(name) == line for name, line in found.items()), kind)
                self.assertNotIn("Bnrm", text)
                self.assertIn("Rm n2 xout 20.0", text.splitlines())
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[kind][r - 1], (kind, r))
        self.assertEqual(sets.JOBS, {f"stage-{kind}": tuple(sets.unit(kind, r) for r in (1, 2)) for kind in sets.KINDS})
        self.assertEqual(set(sets.TIMEOUT_S), set(sets.KINDS))
        # Every deck's timeout and the reserve fit the ``sim`` profile's whole-job ceiling, the request's bound.
        self.assertLessEqual(max(sets.TIMEOUT_S.values()) + noise.KLT_RESERVE_S, sets.base.JOB_S)
        self.assertLessEqual(sets.base.JOB_S, noise.KLT_PROFILE_JOB_S[sets.PROFILE])
        self.assertEqual(tuple(sets.UNITS), tuple(sets.unit(kind, r) for kind in sets.KINDS for r in (1, 2)))

    def test_a_subset_of_the_stage_keeps_its_sources_where_the_stage_deck_has_them(self):
        lines = dut.load_dut()
        table = json.loads((Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "switching-sources.json").read_text())
        quiet = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        common = (table["devices"], lines, {"xrbias": 87768.778854, "xrf": 1030678.919}, dut.NOMINAL.temp_c, 0.3125e-9)
        stage = noise.dut_injection(*common, shift=50000141, dense=True, only=self.sets.groups.groups()["stage"], **quiet)
        self.assertEqual(len(stage.sources), 26)
        by_source = {(record["device"], record["kind"]): record for record in stage.sources}
        for kind, only in self.sets.groups_of_stage().items():
            kept = noise.dut_injection(*common, shift=50000141, dense=True, only=only, **quiet)
            for record in kept.sources:
                self.assertEqual(record, by_source[record["device"], record["kind"]])
            self.assertTrue(all(record["device"] in only for record in kept.sources))
            self.assertEqual(kept.lines, tuple(line for line in stage.lines if line in set(kept.lines)))
        # The three sets' cards are the stage deck's, all of them and once each.
        cards = [line for only in self.sets.groups_of_stage().values()
                 for line in noise.dut_injection(*common, shift=50000141, dense=True, only=only, **quiet).lines]
        self.assertEqual(sorted(cards), sorted(stage.lines))

    def test_a_set_is_read_beside_its_twins(self):
        sets, groups, dense = self.sets, self.sets.groups, self.sets.groups.dense
        rows = {}
        for r in (1, 2):
            rows[dense.split_unit(800, r)] = {"filtered_rms_ps": "1.8888", "settled": "True", "band": "-146.00"}
            rows[groups.unit("stage", r)] = {"filtered_rms_ps": "0.7600", "settled": "True", "band": "-150.00"}
            rows[sets.unit("bias", r)] = {"filtered_rms_ps": "0.7000", "settled": "True", "band": "-151.00" if r == 1 else "-151.50"}
        rows[sets.unit("pair", 1)] = {"filtered_rms_ps": "0.3000", "settled": "True", "band": "-158.00"}
        rows[dense.split_unit(800, 3)] = {"filtered_rms_ps": "9.0", "settled": "True", "band": "9.0"}
        self.assertEqual(sets.set_of(rows, "bias"), {r: rows[sets.unit("bias", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "bias", "stage"), {r: rows[groups.unit("stage", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "pair", "every"), {1: rows[dense.split_unit(800, 1)]})
        self.assertEqual(sets.set_of(rows, "enable"), {})
        found = sets.levels(rows, "bias", "band", "stage")
        self.assertEqual(found["records"], 2)
        self.assertAlmostEqual(found["group"][0], 10 * math.log10((10 ** -15.1 + 10 ** -15.15) / 2))
        self.assertEqual(found["stage"], (-150.0, 0.0))
        self.assertAlmostEqual(found["share"], 10 ** ((found["group"][0] + 150.0) / 10.0))
        self.assertAlmostEqual(found["difference_db"], found["group"][0] + 150.0)
        self.assertAlmostEqual(found["remainder_db"], groups.remainder(-150.0, found["group"][0]))
        self.assertAlmostEqual(found["remainder_db"], -156.04, delta=0.02)
        self.assertEqual(found["twins"]["records"], 2)
        self.assertAlmostEqual(found["twins"]["change_db"], -1.25)
        self.assertAlmostEqual(found["twins"]["change_error_db"], 0.25)
        every = sets.levels(rows, "bias", "band", "every")
        self.assertEqual(every["every"], (-146.0, 0.0))
        self.assertAlmostEqual(every["share"], 10 ** ((found["group"][0] + 146.0) / 10.0))
        self.assertNotIn("group", sets.levels(rows, "enable", "band"))
        # A set with one record is read beside that realization's companion alone.
        pair = sets.levels(rows, "pair", "band", "stage")
        self.assertEqual((pair["records"], pair["group"], pair["stage"], pair["difference_db"]), (1, (-158.0, 0.0), (-150.0, 0.0), -8.0))
        jitter = sets.jitter(rows, "bias", "stage")
        self.assertAlmostEqual(jitter["group"]["rms_ps"], 0.7)
        self.assertAlmostEqual(jitter["stage"]["rms_ps"], 0.76)
        self.assertAlmostEqual(jitter["share"], (0.7 / 0.76) ** 2)
        self.assertAlmostEqual(jitter["remainder_ps"], math.sqrt(0.76 ** 2 - 0.7 ** 2))
        self.assertAlmostEqual(jitter["floor_db"]["group"], 10 * math.log10(math.pi ** 2 * sets.CARRIER * (0.7e-12) ** 2))
        self.assertAlmostEqual(sets.jitter(rows, "bias", "every")["share"], (0.7 / 1.8888) ** 2)
        self.assertIsNone(sets.jitter(rows, "enable"))

    def test_what_section_31_computes_for_the_sets(self):
        computed = self.sets.computed()
        self.assertEqual(set(computed), set(self.sets.KINDS))
        # The three sets make the stage's computed content of section 47: -172.68 from the 1/f noise through the
        # carrier's shift, -172.12 together with the thermal noise of the motional branch.
        self.assertAlmostEqual(10 * math.log10(sum(10 ** (c["flicker_dbc_hz"] / 10) for c in computed.values())), -172.68, delta=0.02)
        self.assertAlmostEqual(10 * math.log10(sum(10 ** (c["together_dbc_hz"] / 10) for c in computed.values())), -172.12, delta=0.02)
        self.assertAlmostEqual(10 * math.log10(sum(10 ** (c["thermal_dbc_hz"] / 10) for c in computed.values())), -181.28, delta=0.1)
        # The bias network leads are the thermal part; the 1/f part is the pair's and the leads' alike; the enable
        # devices are 23 dB under.
        self.assertAlmostEqual(computed["pair"]["together_dbc_hz"], -175.71, delta=0.02)
        self.assertAlmostEqual(computed["bias"]["together_dbc_hz"], -174.63, delta=0.02)
        self.assertAlmostEqual(computed["enable"]["together_dbc_hz"], -198.15, delta=0.02)
        self.assertLess(computed["pair"]["thermal_dbc_hz"], computed["bias"]["thermal_dbc_hz"])
        self.assertLess(computed["enable"]["thermal_dbc_hz"], computed["pair"]["thermal_dbc_hz"])
        self.assertLess(computed["enable"]["flicker_dbc_hz"], computed["pair"]["flicker_dbc_hz"])

    def sealed_run(self, root: Path, statuses: dict[str, str]) -> dict:
        """Sealed runs under ``root`` of job ``klt-sim-a``, each unit in its own pool's directory (``stage-<set>``),
        its units of the given statuses."""
        report = {}
        for job in dict.fromkeys(f"stage-{self.sets.kind_of(name)}" for name in statuses):
            decks, run = root / job / "decks", root / job / "run"
            decks.mkdir(parents=True)
            units = []
            for name, status in statuses.items():
                if f"stage-{self.sets.kind_of(name)}" != job:
                    continue
                (decks / f"{name}.spice").write_text(name)
                udir = run / name
                udir.mkdir(parents=True)
                digests = {}
                for file in (*noise._UNIT_STREAMS, "jit.txt"):
                    (udir / file).write_text(f"{name} {file}")
                    digests[file] = noise._sha256(udir / file)
                passed = status == "pass"
                units.append({"id": name, "status": status, "deck": f"{name}.spice", "outputs": ["jit.txt"],
                              "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                              "manifest": {"version": noise._MANIFEST_VERSION,
                                           "outputs": {"jit.txt": digests["jit.txt"]} if passed else {},
                                           "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
            report = {"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}
            (run / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
        return report

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.sets, "BUILD", Path(directory)):
            self.sealed_run(Path(directory), {self.sets.unit("bias", 1): "timeout"})
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                self.sets.read("stage-bias", "klt-sim-b")

    def test_collection_keeps_failed_runs_and_fills_missing_tables_once(self):
        sets, root = self.sets, None
        passed, failed = sets.unit("pair", 1), sets.unit("pair", 2)

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, {passed: "pass", failed: "timeout"})
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(sets, BUILD=root, **paths), patch.object(sets.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                sets.collect()
                self.assertEqual({k: r["status"] for k, r in sets.base.recorded(paths["RECORD"]).items()}, {passed: "pass", failed: "timeout"})
                complete = {key: path.read_text() for key, path in paths.items()}
                for key in ("STATES", "OFFSET", "EDGE"):
                    self.assertEqual(list(sets.base.recorded(paths[key])), [passed])
                    paths[key].unlink()
                sets.collect()
                sets.collect()
                self.assertEqual({key: path.read_text() for key, path in paths.items()}, complete)
                # A waveform with no sealed report is no record.
                (root / "stage-pair" / "run" / noise.KLT_SEALED_REPORT).unlink()
                self.assertEqual(sets.collected(), [])
                self.assertEqual(sets.waveforms(sets.exports(sets.collected())), [])

    def test_the_section_states_the_sets_reading(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#48-" in p)
        self.assertTrue(overview.startswith("The sustaining stage's fifteen instances read in three sets"), overview[:90])
        self.assertNotIn("(noise-qualification/README.md#47-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 48. "):]
        for phrase in SECTION_48_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_48_PHRASES:
            self.assertTrue(phrase in overview, phrase)


class BiasGroups(unittest.TestCase):
    """The bias and reference network's five instances read in two sets on section 48's ``bias`` deck: a partition of
    the bias set's instances, the set decks as the bias deck's twins in what they carry, the reading of a set beside the
    bias set's, the stage's and the every-source records, and what section 31 computes for each set (noise record
    section 49)."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("bias_groups", directory / "bias_groups.py")
            cls.sets = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.sets)

    def source_lines(self, text: str) -> dict[str, str]:
        return {line.split()[0]: line for line in text.splitlines()
                if line[:2] in ("Bw", "Bf", "Bn") and (" I = " in line or " V = " in line)}

    def test_the_sets_partition_the_bias_network_s_own_instances(self):
        sets = self.sets
        stage = sets.stage.groups_of_stage()
        self.assertEqual((sets.KINDS, sets.STEPS, sets.REALIZATIONS, sets.COMPANIONS), (("reference", "leads"), 800, (1, 2),
                                                                                       ("bias", "stage", "every")))
        self.assertEqual(set(sets.sets_of_bias()), set(sets.KINDS))
        self.assertEqual(sorted(name for only in sets.sets_of_bias().values() for name in only), sorted(stage["bias"]))
        self.assertEqual(len(stage["bias"]), 5)
        for name, only in sets.sets_of_bias().items():
            self.assertEqual(len(set(only)), len(only), name)
            self.assertFalse(set(only) & (set(stage["pair"]) | set(stage["enable"])), name)
        self.assertEqual(sets.SETS["reference"], ("miref", "mref"))
        self.assertEqual(sets.SETS["leads"], ("mnm", "mnbd", "mpbd"))
        self.assertEqual(sets.unit("leads", 2), "dbn_t800_leads_r02")
        self.assertEqual(sets.kind_of("dbn_t800_reference_r01"), "reference")
        self.assertEqual(sets.companion_unit("bias", 1), "dsub_t800_bias_r01")
        self.assertEqual(sets.companion_unit("stage", 2), "dgrp_t800_stage_r02")
        self.assertEqual(sets.companion_unit("every", 1), "dsplit_t800_r01")
        with self.assertRaisesRegex(ValueError, "unknown companion"):
            sets.companion_unit("pair", 1)
        # A set that is not a partition of the bias network is refused.
        with patch.object(sets, "SETS", {"reference": ("miref",), "leads": ("mdp1", "mref", "mnbd", "mpbd")}):
            with self.assertRaisesRegex(ValueError, "partition"):
                sets.sets_of_bias()

    def test_the_set_decks_are_section_48_s_bias_deck_with_the_other_instances_out(self):
        sets, stage, groups, dense = self.sets, self.sets.stage, self.sets.groups, self.sets.groups.dense
        self.assertEqual((sets.PROFILE, dense.BUILD.with_name("bias")), ("sim", sets.BUILD))
        # Section 48's bias deck and section 47's stage deck still compose as recorded.
        self.assertEqual(hashlib.sha256(stage.deck(stage.unit("bias", 1)).encode()).hexdigest()[:16], "be3226178b051235")
        self.assertEqual(hashlib.sha256(groups.deck(groups.unit("stage", 2)).encode()).hexdigest()[:16], "b376457ebfba8cca")
        recorded = {"reference": ("6eb7ed06c3ede05f", "ebda3edd4d077ec9"), "leads": ("dd8747a58d6f5e44", "7291e48fb15e51bd")}
        sources = {"reference": 4, "leads": 6}
        for kind in sets.KINDS:
            for r in sets.REALIZATIONS:
                bias = self.source_lines(stage.deck(stage.unit("bias", r)))
                every = self.source_lines(dense.deck(dense.split_unit(800, r)))
                options = sets.unit_options()[sets.unit(kind, r)]
                twin = dense.unit_options()[dense.split_unit(800, r)]
                self.assertEqual({k: v for k, v in options.items() if k not in ("only", "crystal")},
                                 {k: v for k, v in twin.items() if k != "dense"} | {"dense": True})
                self.assertEqual(options["only"], sets.sets_of_bias()[kind])
                self.assertFalse(options["crystal"])
                text = sets.deck(sets.unit(kind, r))
                header = next(line for line in text.splitlines() if line.startswith("* dut="))
                self.assertIn(f"source_shift={r * noise.REALIZATION_STRIDE} ", header)
                self.assertIn(f"source_only={','.join(sets.sets_of_bias()[kind])} ", header)
                self.assertIn(" held_streams=dense ", header)
                self.assertTrue(header.endswith("sources=devices"))
                self.assertIn(" nt=None ", header)
                found = self.source_lines(text)
                self.assertEqual(len(found), sources[kind], (kind, r))
                self.assertEqual(sum(name.startswith("Bw") for name in found), sources[kind] // 2)
                self.assertEqual(sum(name.startswith("Bf") for name in found), sources[kind] // 2)
                # Every card the set renders is the every-source deck's own and the bias deck's own, and no other.
                self.assertTrue(all(every.get(name) == line for name, line in found.items()), kind)
                self.assertTrue(all(bias.get(name) == line for name, line in found.items()), kind)
                self.assertNotIn("Bnrm", text)
                self.assertIn("Rm n2 xout 20.0", text.splitlines())
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[kind][r - 1], (kind, r))
        self.assertEqual(sets.JOBS, {f"bias-{kind}": tuple(sets.unit(kind, r) for r in (1, 2)) for kind in sets.KINDS})
        self.assertEqual(set(sets.TIMEOUT_S), set(sets.KINDS))
        # Every deck's timeout and the reserve fit the ``sim`` profile's whole-job ceiling, the request's bound.
        self.assertLessEqual(max(sets.TIMEOUT_S.values()) + noise.KLT_RESERVE_S, sets.base.JOB_S)
        self.assertLessEqual(sets.base.JOB_S, noise.KLT_PROFILE_JOB_S[sets.PROFILE])
        self.assertEqual(tuple(sets.UNITS), tuple(sets.unit(kind, r) for kind in sets.KINDS for r in (1, 2)))

    def test_a_subset_of_the_bias_network_keeps_its_sources_where_the_bias_deck_has_them(self):
        lines = dut.load_dut()
        table = json.loads((Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "switching-sources.json").read_text())
        quiet = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        common = (table["devices"], lines, {"xrbias": 87768.778854, "xrf": 1030678.919}, dut.NOMINAL.temp_c, 0.3125e-9)
        bias = noise.dut_injection(*common, shift=50000141, dense=True, only=self.sets.stage.groups_of_stage()["bias"], **quiet)
        self.assertEqual(len(bias.sources), 10)
        by_source = {(record["device"], record["kind"]): record for record in bias.sources}
        for kind, only in self.sets.sets_of_bias().items():
            kept = noise.dut_injection(*common, shift=50000141, dense=True, only=only, **quiet)
            for record in kept.sources:
                self.assertEqual(record, by_source[record["device"], record["kind"]])
                self.assertTrue(all(record["device"] in only for record in kept.sources))
            self.assertEqual(kept.lines, tuple(line for line in bias.lines if line in set(kept.lines)))
        cards = [line for only in self.sets.sets_of_bias().values()
                 for line in noise.dut_injection(*common, shift=50000141, dense=True, only=only, **quiet).lines]
        self.assertEqual(sorted(cards), sorted(bias.lines))

    def test_a_set_is_read_beside_its_twins(self):
        sets, stage, dense = self.sets, self.sets.stage, self.sets.groups.dense
        rows = {}
        for r in (1, 2):
            rows[dense.split_unit(800, r)] = {"filtered_rms_ps": "1.8888", "settled": "True", "band": "-147.00"}
            rows[sets.groups.unit("stage", r)] = {"filtered_rms_ps": "0.7600", "settled": "True", "band": "-150.00"}
            rows[stage.unit("bias", r)] = {"filtered_rms_ps": "0.6800", "settled": "True", "band": "-151.00" if r == 1 else "-151.50"}
            rows[sets.unit("reference", r)] = {"filtered_rms_ps": "0.3300", "settled": "True", "band": "-137.00" if r == 1 else "-137.50"}
        rows[sets.unit("leads", 1)] = {"filtered_rms_ps": "0.5900", "settled": "True", "band": "-135.00"}
        rows[dense.split_unit(800, 3)] = {"filtered_rms_ps": "9.0", "settled": "True", "band": "9.0"}
        self.assertEqual(sets.set_of(rows, "reference"), {r: rows[sets.unit("reference", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "reference", "bias"), {r: rows[stage.unit("bias", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "reference", "stage"), {r: rows[sets.groups.unit("stage", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "leads", "every"), {1: rows[dense.split_unit(800, 1)]})
        self.assertEqual(sets.set_of(rows, "leads"), {1: rows[sets.unit("leads", 1)]})
        found = sets.levels(rows, "reference", "band", "bias")
        self.assertEqual(found["records"], 2)
        self.assertAlmostEqual(found["group"][0], 10 * math.log10((10 ** -13.7 + 10 ** -13.75) / 2))
        self.assertAlmostEqual(found["bias"][0], 10 * math.log10((10 ** -15.1 + 10 ** -15.15) / 2))
        self.assertAlmostEqual(found["share"], 10 ** ((found["group"][0] - found["bias"][0]) / 10.0))
        self.assertAlmostEqual(found["difference_db"], found["group"][0] - found["bias"][0])
        # The reference's records stand over the bias set's: nothing is left in quadrature.
        self.assertEqual(found["remainder_db"], -math.inf)
        self.assertEqual(sets.groups.remainder_text(found["remainder_db"]), "under 0")
        self.assertEqual(found["twins"]["records"], 2)
        self.assertAlmostEqual(found["twins"]["change_db"], 14.0)
        self.assertAlmostEqual(found["twins"]["change_error_db"], 0.0)
        every = sets.levels(rows, "reference", "band", "every")
        self.assertEqual(every["every"], (-147.0, 0.0))
        self.assertAlmostEqual(every["remainder_db"], sets.groups.remainder(-147.0, every["group"][0]))
        # A set with one record is read beside that realization's companion alone.
        leads = sets.levels(rows, "leads", "band", "bias")
        self.assertEqual((leads["records"], leads["group"], leads["bias"], leads["difference_db"]), (1, (-135.0, 0.0), (-151.0, 0.0), 16.0))
        jitter = sets.jitter(rows, "reference", "bias")
        self.assertAlmostEqual(jitter["group"]["rms_ps"], 0.33)
        self.assertAlmostEqual(jitter["bias"]["rms_ps"], 0.68)
        self.assertAlmostEqual(jitter["share"], (0.33 / 0.68) ** 2)
        self.assertAlmostEqual(jitter["remainder_ps"], math.sqrt(0.68 ** 2 - 0.33 ** 2))
        self.assertAlmostEqual(jitter["floor_db"]["group"], 10 * math.log10(math.pi ** 2 * sets.CARRIER * (0.33e-12) ** 2))
        self.assertAlmostEqual(sets.jitter(rows, "reference", "every")["share"], (0.33 / 1.8888) ** 2)
        self.assertIsNone(sets.jitter({sets.unit("reference", 1): {"status": "timeout"}}, "reference"))
        self.assertIsNone(sets.jitter({}, "reference"))

    def test_what_section_31_computes_for_the_sets(self):
        computed = self.sets.computed()
        self.assertEqual(set(computed), {"reference", "leads", "bias"})
        # The two sets make the bias network's computed content of section 48: -174.63 at +10 kHz.
        self.assertAlmostEqual(10 * math.log10(sum(10 ** (computed[k]["together_dbc_hz"] / 10) for k in ("reference", "leads"))),
                               computed["bias"]["together_dbc_hz"], delta=1e-9)
        self.assertAlmostEqual(computed["bias"]["together_dbc_hz"], -174.63, delta=0.02)
        self.assertAlmostEqual(computed["bias"]["flicker_dbc_hz"], -175.47, delta=0.02)
        self.assertAlmostEqual(computed["bias"]["thermal_dbc_hz"], -182.20, delta=0.02)
        self.assertLess(computed["reference"]["together_dbc_hz"], computed["leads"]["together_dbc_hz"] + 20.0)
        self.assertLess(computed["reference"]["flicker_dbc_hz"], computed["leads"]["flicker_dbc_hz"])

    def sealed_run(self, root: Path, statuses: dict[str, str]) -> dict:
        """Sealed runs under ``root`` of job ``klt-sim-a``, each unit in its own pool's directory (``bias-<set>``),
        its units of the given statuses."""
        report = {}
        for job in dict.fromkeys(f"bias-{self.sets.kind_of(name)}" for name in statuses):
            decks, run = root / job / "decks", root / job / "run"
            decks.mkdir(parents=True)
            units = []
            for name, status in statuses.items():
                if f"bias-{self.sets.kind_of(name)}" != job:
                    continue
                (decks / f"{name}.spice").write_text(name)
                udir = run / name
                udir.mkdir(parents=True)
                digests = {}
                for file in (*noise._UNIT_STREAMS, "jit.txt"):
                    (udir / file).write_text(f"{name} {file}")
                    digests[file] = noise._sha256(udir / file)
                passed = status == "pass"
                units.append({"id": name, "status": status, "deck": f"{name}.spice", "outputs": ["jit.txt"],
                              "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                              "manifest": {"version": noise._MANIFEST_VERSION,
                                           "outputs": {"jit.txt": digests["jit.txt"]} if passed else {},
                                           "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
            report = {"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}
            (run / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
        return report

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.sets, "BUILD", Path(directory)):
            self.sealed_run(Path(directory), {self.sets.unit("leads", 1): "timeout"})
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                self.sets.read("bias-leads", "klt-sim-b")

    def test_collection_keeps_failed_runs_and_fills_missing_tables_once(self):
        sets, root = self.sets, None
        passed, failed = sets.unit("reference", 1), sets.unit("reference", 2)

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, {passed: "pass", failed: "timeout"})
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(sets, BUILD=root, **paths), patch.object(sets.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                sets.collect()
                self.assertEqual({k: r["status"] for k, r in sets.base.recorded(paths["RECORD"]).items()}, {passed: "pass", failed: "timeout"})
                complete = {key: path.read_text() for key, path in paths.items()}
                for key in ("STATES", "OFFSET", "EDGE"):
                    self.assertEqual(list(sets.base.recorded(paths[key])), [passed])
                    paths[key].unlink()
                sets.collect()
                sets.collect()
                self.assertEqual({key: path.read_text() for key, path in paths.items()}, complete)
                # A waveform with no sealed report is no record.
                (root / "bias-reference" / "run" / noise.KLT_SEALED_REPORT).unlink()
                self.assertEqual(sets.collected(), [])
                self.assertEqual(sets.waveforms(sets.exports(sets.collected())), [])

    def test_the_committed_tables_hold_the_sealed_exports(self):
        """``verify`` over the two recorded pools: every row of the four tables against its sealed export."""
        sets = self.sets
        if not sets.RECORD.is_file() or not all((sets.BUILD / job / "run" / noise.KLT_SEALED_REPORT).is_file() for job in sets.JOBS):
            self.skipTest("the fleet's sealed runs are not under this checkout's _build")
        with patch("sys.stdout", io.StringIO()):
            sets.verify(2)

    def test_the_stated_power_sum_follows_from_the_committed_tables(self):
        sets, plant = self.sets, self.sets.plant

        def level(path, prefix):
            return plant.power_mean([float(r["band_fundamental_7k_dbc_hz"]) for unit, r in sets.base.recorded(path).items()
                                     if unit.startswith(prefix)])[0]

        total = sum(10.0 ** (level(sets.EDGE, f"dbn_t800_{kind}_") / 10.0) for kind in sets.KINDS)
        network = level(sets.stage.EDGE, "dsub_t800_bias_")
        stated = (f"{100.0 * total / 10.0 ** (network / 10.0):.1f} % together",
                  f"{10.0 * math.log10(total):.2f} against {network:.2f}")
        for phrases in (SECTION_49_PHRASES, SECTION_49_RECORD):
            self.assertTrue(any(all(part in phrase for part in stated) for phrase in phrases), stated)

    def test_the_section_states_the_sets_reading(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#49-" in p)
        self.assertTrue(overview.startswith("The bias and reference network's five instances read in two sets"), overview[:90])
        self.assertNotIn("(noise-qualification/README.md#48-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 49. "):record.index("\n## 50. ") if "\n## 50. " in record else None]
        for phrase in SECTION_49_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_49_PHRASES:
            self.assertTrue(phrase in overview, phrase)


class VrefPath(unittest.TestCase):
    """The path of the pulse-width modulation: ``vref`` to the two edges on a deterministic deck (noise record
    section 49). The decks are section 35's ``T/800`` reference with a current source into ``vref`` and nothing
    else changed, the sinusoid of a sequence is fitted beside a line, the AC bench gives the impedance of
    ``vref`` and each instance's transfer to it, and the level of an edge is the row's own quantity."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("vref_path", directory / "vref_path.py")
            cls.path = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.path)

    def test_the_decks_are_section_35_s_reference_with_a_current_into_vref(self):
        path, groups = self.path, self.path.groups
        self.assertEqual((path.STEPS, path.CURRENT_A, sorted(path.DECKS)), (800, 0.5e-6, sorted(
            ("vref_t800_ref", "vref_t800_dc", "vref_t800_10k", "vref_t800_30k"))))
        self.assertEqual(path.FREQUENCIES, {"vref_t800_10k": 10e3, "vref_t800_30k": 30e3})
        # Without its card a deck is section 29's deterministic ``split-800`` deck: section 35's ``sbase_t800``.
        twin = path.twin()
        self.assertEqual(hashlib.sha256(twin.encode()).hexdigest()[:16], "397a9daafe864bc6")
        self.assertEqual(hashlib.sha256(groups.dense.deck(groups.dense.split_unit(800, 1)).encode()).hexdigest()[:16],
                         "f049327201f42f75")
        recorded = {"vref_t800_ref": "f9e4e3b7765ed55c", "vref_t800_dc": "f0ffd315c24418de",
                    "vref_t800_10k": "b4ed833d66d5e40f", "vref_t800_30k": "cdd1274ac72e21ca"}
        for unit_id, (current, _) in path.DECKS.items():
            text = path.deck(unit_id)
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[unit_id], unit_id)
            self.assertEqual(text.splitlines().count(f"Idis 0 vref {current}"), 1)
            self.assertLess(text.index("Idis 0 vref"), text.index(".ends pierce_osc_v1"))
            self.assertLess(text.index("MOUTP CLKOUT"), text.index("Idis 0 vref"))
            self.assertIn(" nt=None ", text.splitlines()[1])
            self.assertTrue(text.splitlines()[1].endswith(" jit_per_cycle=800"), text.splitlines()[1][-40:])
            self.assertIn(" jitter_filter=digital ", text.splitlines()[1])
            self.assertIn("save v(xin) v(xout) v(clk) i(lm) i(vdd) v(x1.vref)", text.splitlines())
            self.assertIn("wrdata nodes.txt n_x1_vref", text.splitlines())
            self.assertNotIn("Bnrm", text)
            # The card, the saved vector and its export are the deck's whole difference from its twin.
            restored = ["save v(xin) v(xout) v(clk) i(lm) i(vdd)" if line.startswith("save ") else line
                        for line in text.splitlines()
                        if not line.startswith("Idis ") and not line.startswith("let n_x1_vref") and "nodes.txt" not in line]
            self.assertEqual(restored, twin.splitlines())
            self.assertEqual(len(text.splitlines()), len(twin.splitlines()) + 3)
        self.assertEqual(path.DECKS["vref_t800_ref"][0], "0")
        self.assertEqual(path.DECKS["vref_t800_10k"][0], "SIN(0 5e-07 10e3)")

    def test_a_sinusoid_is_fitted_beside_a_line(self):
        fit, solve = self.path.fit, self.path.solve
        self.assertEqual(solve([[2.0, 0.0], [0.0, 4.0]], [6.0, 8.0]), (3.0, 2.0))
        # A system that needs a pivot.
        self.assertEqual(solve([[0.0, 1.0], [1.0, 0.0]], [2.0, 3.0]), (3.0, 2.0))
        self.assertEqual(solve([[2.0, 1.0], [1.0, 3.0]], [5.0, 10.0]), (1.0, 3.0))
        times = [n * 1e-6 for n in range(4000)]
        values = [3e-12 + 1e-15 * t / 1e-6 + 2e-12 * math.cos(2 * math.pi * 1e5 * t) - 1e-12 * math.sin(2 * math.pi * 1e5 * t)
                  for t in times]
        constant, slope, cosine, sine = fit(values, times, 1e5)
        self.assertAlmostEqual(constant, 3e-12, delta=1e-15)
        self.assertAlmostEqual(slope, 1e-9, delta=1e-11)
        self.assertAlmostEqual(cosine, 2e-12, delta=1e-17)
        self.assertAlmostEqual(sine, -1e-12, delta=1e-17)
        self.assertAlmostEqual(math.hypot(cosine, sine), math.sqrt(5) * 1e-12, delta=1e-17)
        self.assertAlmostEqual(math.atan2(sine, cosine), -math.atan(0.5), delta=1e-5)

    def test_the_sequences_are_the_two_edges_their_mean_and_half_their_distance(self):
        path = self.path
        count = 200
        period = 41.666666666666664e-9
        with tempfile.TemporaryDirectory() as directory:
            record = Path(directory) / "jit.txt"
            # A clock of ``count`` periods at the harness's 40 samples a period, high from sample 10 to sample 30:
            # its rising crossing at 9.5 samples and its falling one at 29.5.
            lines = []
            for n in range(count):
                for s in range(40):
                    lines.append(f"{(n + s / 40) * period:17.9e} {(3.3 if 10 <= s < 30 else 0.0):18.9e}\n")
            record.write_text("".join(lines))
            found = path.sequences(record, count - 2)
            self.assertEqual(list(found), ["rising", "falling", "fundamental", "duty", "times", "period"])
            self.assertAlmostEqual(found["rising"][0], 9.5 / 40 * period, delta=1e-16)
            self.assertAlmostEqual(found["falling"][0], 29.5 / 40 * period, delta=1e-16)
            self.assertAlmostEqual(found["duty"][0], 10.0 / 40 * period, delta=1e-16)
            self.assertAlmostEqual(found["fundamental"][0], 19.5 / 40 * period, delta=1e-16)
            self.assertAlmostEqual(found["period"], period, delta=1e-15)

    def test_the_level_of_an_edge_is_the_row_s_own_quantity(self):
        path, plant = self.path, self.path.plant
        # A transfer of 1 ns/V and a ``vref`` noise of 1e-12 V^2/Hz: S_t = 1e-21 s^2/Hz.
        level = path.edge_level(1e-9, 1e-12)
        # The row's estimator of a white spectrum of that time PSD, :func:`plant_noise.band_level`, reads the same.
        power = [1e-9 ** 2 * 1e-12] + [0.0] * plant.PAD
        expected, _ = plant.band_level(power, 1.0 / path.sets.CARRIER, slice(0, 1), 10_000, 1)
        self.assertAlmostEqual(level, expected, delta=1e-9)
        self.assertLess(level, -100.0)
        self.assertAlmostEqual(path.edge_level(1e-9, 1e-11), level + 10.0, delta=1e-9)
        self.assertAlmostEqual(path.edge_level(2e-9, 1e-12), level + 6.02, delta=0.01)

    def test_the_bench_reads_the_impedance_of_vref_and_each_instance_s_transfer(self):
        path = self.path
        self.assertEqual(set(path.PORTS), set(self.path.sets.stage.groups_of_stage()["bias"]))
        self.assertEqual(path.PORTS["mref"], ("x1.vref", "0"))
        text = path.bench_deck(path.PORTS["mnm"])
        self.assertIn("Iinj x1.nbss x1.pbias DC 0 AC 1", text.splitlines())
        self.assertIn(f"ac dec {path.AC_POINTS} {path.AC_LOW_HZ!r} {path.AC_HIGH_HZ!r}", text.splitlines())
        self.assertIn("wrdata transfer.txt v(x1.vref)", text.splitlines())
        self.assertIn("op", text.splitlines())
        thermal, flicker = path.injected("mref", 10e3)
        self.assertAlmostEqual(thermal, 6.736497583690729e-25, delta=1e-34)
        self.assertAlmostEqual(flicker, 1.9411281642090287e-23, delta=1e-31)
        self.assertGreater(path.injected("mnm", 10e3)[1], 10 * path.injected("mref", 10e3)[1])
        self.assertAlmostEqual(path.injected("mnm", 30e3)[1] * (3.0 ** 0.95), path.injected("mnm", 10e3)[1], delta=1e-24)
        freqs = [10.0 ** k for k in range(-6, 7)]
        self.assertEqual(path.at(freqs, [f for f in freqs], 1e4), 1e4)
        self.assertEqual(path.at(freqs, [f for f in freqs], 2e4), 1e4)
        self.assertEqual(path.at(freqs, [f for f in freqs], 4e4), 1e5)

    def test_the_committed_tables_hold_the_sealed_runs(self):
        path = self.path
        if not path.RECORD.is_file() or not all((path.BUILD / u / "run" / noise.KLT_SEALED_REPORT).is_file() for u in path.DECKS):
            self.skipTest("the sealed runs are not under this checkout's _build")
        with patch("sys.stdout", io.StringIO()):
            path.verify()

    def test_the_committed_tables_state_the_decks_and_the_bench(self):
        path, plant = self.path, self.path.plant
        rows = path.base.recorded(path.RECORD)
        self.assertEqual(list(rows), list(path.DECKS))
        for unit_id, row in rows.items():
            self.assertEqual(row["status"], "pass", unit_id)
            self.assertEqual(row["periods"], str(path.OFFSET_PERIODS))
            self.assertLess(abs(float(row["period_ps"]) - 41666.8), 0.05, unit_id)
            if unit_id in path.FREQUENCIES:
                # The half-distance's RMS is the sinusoid's.
                self.assertGreater(float(row["duty_rms_ps"]), 30.0, unit_id)
            else:
                # The half-distance's own RMS is the export's interpolation of the crossing on its 52 ps grid.
                self.assertLess(float(row["duty_rms_ps"]), 0.7, unit_id)
            if unit_id in path.FREQUENCIES:
                for key in path.SEQUENCES:
                    self.assertIn(f"amplitude_{key}", row)
                self.assertLess(float(row["amplitude_fundamental"]), 0.1 * float(row["amplitude_duty"]))
            else:
                self.assertEqual((row["amplitude_duty"], row["phase_fundamental"]), ("", ""))
        # The reference and the constant are the same clock within the constant's shift of half the distance
        # of the edges, which is positive: the falling edge moves away from the rising one.
        shift = float(rows[path.CONSTANT]["duty_mean_ps"]) - float(rows[path.REFERENCE]["duty_mean_ps"])
        self.assertGreater(shift, 5.0)
        self.assertLess(shift, 100.0)
        table = path.transfer_rows()
        self.assertEqual(len(table), 5 * 4 + 3 * 4)
        for column in next(iter(table.values())):
            self.assertTrue(any(row[column] for row in table.values()), f"empty column {column}")
        for kind in ("reference", "leads", "bias"):
            self.assertIn((kind, "10000"), table)
            self.assertGreater(float(table[(kind, "10000")]["s_vref_v2_hz"]), 0.0)
        self.assertAlmostEqual(float(table[("bias", "10000")]["s_vref_v2_hz"]),
                               float(table[("reference", "10000")]["s_vref_v2_hz"]) + float(table[("leads", "10000")]["s_vref_v2_hz"]),
                               delta=1e-19)
        for name in path.PORTS:
            self.assertIn((name, "10000"), table)
            expected = ((float(table[(name, "10000")]["thermal_a2_hz"]) + float(table[(name, "10000")]["flicker_a2_hz"]))
                        * float(table[(name, "10000")]["transfer_v_per_a"]) ** 2)
            self.assertAlmostEqual(float(table[(name, "10000")]["s_vref_v2_hz"]), expected, delta=1e-6 * expected)
            self.assertAlmostEqual(float(table[(name, "10000")]["z_vref_ohm"]), float(table[("mref", "10000")]["z_vref_ohm"]), delta=1e-2)
            if "rising_dbc_hz" in table[(name, "10000")]:
                self.assertLess(float(table[(name, "10000")]["rising_dbc_hz"]), -100.0)

    def test_the_section_states_the_path(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#49-" in p)
        for phrase in SECTION_49_PATH_PHRASES:
            self.assertTrue(phrase in overview, phrase)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 49. "):]
        for phrase in SECTION_49_PATH_RECORD:
            self.assertTrue(phrase in section, phrase)


class LeadGroups(unittest.TestCase):
    """The three leads of the bias network read in two sets on section 49's ``leads`` deck: a partition of the
    leads' instances, the set decks as the leads deck's twins in what they carry, the reading of a set beside the
    leads', the bias network's and the every-source records, what section 31 computes for each set and what
    section 49's path predicts for it (noise record section 50)."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("lead_groups", directory / "lead_groups.py")
            cls.sets = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.sets)

    def source_lines(self, text: str) -> dict[str, str]:
        return {line.split()[0]: line for line in text.splitlines()
                if line[:2] in ("Bw", "Bf", "Bn") and (" I = " in line or " V = " in line)}

    def test_the_sets_partition_the_leads_own_instances(self):
        sets = self.sets
        self.assertEqual((sets.KINDS, sets.STEPS, sets.REALIZATIONS, sets.COMPANIONS), (("nmirror", "pdiode"), 800, (1, 2),
                                                                                        ("leads", "bias", "every")))
        self.assertEqual(set(sets.sets_of_leads()), set(sets.KINDS))
        self.assertEqual(sorted(name for only in sets.sets_of_leads().values() for name in only), sorted(sets.leads.SETS["leads"]))
        self.assertEqual(len(sets.leads.SETS["leads"]), 3)
        for name, only in sets.sets_of_leads().items():
            self.assertEqual(len(set(only)), len(only), name)
            self.assertFalse(set(only) & set(sets.leads.SETS["reference"]), name)
        self.assertEqual(sets.SETS["nmirror"], ("mnm", "mnbd"))
        self.assertEqual(sets.SETS["pdiode"], ("mpbd",))
        self.assertEqual(sets.unit("pdiode", 2), "dld_t800_pdiode_r02")
        self.assertEqual(sets.kind_of("dld_t800_nmirror_r01"), "nmirror")
        self.assertEqual(sets.companion_unit("leads", 1), "dbn_t800_leads_r01")
        self.assertEqual(sets.companion_unit("bias", 2), "dsub_t800_bias_r02")
        self.assertEqual(sets.companion_unit("every", 1), "dsplit_t800_r01")
        with self.assertRaisesRegex(ValueError, "unknown companion"):
            sets.companion_unit("stage", 1)
        # A set that is not a partition of the leads is refused.
        with patch.object(sets, "SETS", {"nmirror": ("mnm", "miref"), "pdiode": ("mpbd",)}):
            with self.assertRaisesRegex(ValueError, "partition"):
                sets.sets_of_leads()

    def test_the_set_decks_are_section_49_s_leads_deck_with_the_other_instances_out(self):
        sets, leads, groups, dense = self.sets, self.sets.leads, self.sets.groups, self.sets.groups.dense
        self.assertEqual((sets.PROFILE, dense.BUILD.with_name("leads")), ("sim", sets.BUILD))
        # Section 49's leads deck and section 48's bias deck still compose as recorded.
        self.assertEqual(hashlib.sha256(leads.deck(leads.unit("leads", 1)).encode()).hexdigest()[:16], "dd8747a58d6f5e44")
        self.assertEqual(hashlib.sha256(sets.stage.deck(sets.stage.unit("bias", 2)).encode()).hexdigest()[:16], "d06fe6a7260caf6d")
        recorded = {"nmirror": ("1c76bb10e6a2f448", "3c649fdec35ea6e9"), "pdiode": ("a5e6473e4462f62e", "bf5041989991abaf")}
        sources = {"nmirror": 4, "pdiode": 2}
        for kind in sets.KINDS:
            for r in sets.REALIZATIONS:
                leads_text = self.source_lines(leads.deck(leads.unit("leads", r)))
                every = self.source_lines(dense.deck(dense.split_unit(800, r)))
                options = sets.unit_options()[sets.unit(kind, r)]
                twin = dense.unit_options()[dense.split_unit(800, r)]
                self.assertEqual({k: v for k, v in options.items() if k not in ("only", "crystal")},
                                 {k: v for k, v in twin.items() if k != "dense"} | {"dense": True})
                self.assertEqual(options["only"], sets.sets_of_leads()[kind])
                self.assertFalse(options["crystal"])
                text = sets.deck(sets.unit(kind, r))
                header = next(line for line in text.splitlines() if line.startswith("* dut="))
                self.assertIn(f"source_shift={r * noise.REALIZATION_STRIDE} ", header)
                self.assertIn(f"source_only={','.join(sets.sets_of_leads()[kind])} ", header)
                self.assertIn(" held_streams=dense ", header)
                self.assertTrue(header.endswith("sources=devices"))
                self.assertIn(" nt=None ", header)
                found = self.source_lines(text)
                self.assertEqual(len(found), sources[kind], (kind, r))
                self.assertEqual(sum(name.startswith("Bw") for name in found), sources[kind] // 2)
                self.assertEqual(sum(name.startswith("Bf") for name in found), sources[kind] // 2)
                # Every card the set renders is the every-source deck's own and the leads deck's own, and no other.
                self.assertTrue(all(every.get(name) == line for name, line in found.items()), kind)
                self.assertTrue(all(leads_text.get(name) == line for name, line in found.items()), kind)
                self.assertNotIn("Bnrm", text)
                self.assertIn("Rm n2 xout 20.0", text.splitlines())
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[kind][r - 1], (kind, r))
        self.assertEqual(sets.JOBS, {f"leads-{kind}": tuple(sets.unit(kind, r) for r in (1, 2)) for kind in sets.KINDS})
        self.assertEqual(set(sets.TIMEOUT_S), set(sets.KINDS))
        # Every deck's timeout and the reserve fit the ``sim`` profile's whole-job ceiling, the request's bound.
        self.assertLessEqual(max(sets.TIMEOUT_S.values()) + noise.KLT_RESERVE_S, sets.base.JOB_S)
        self.assertLessEqual(sets.base.JOB_S, noise.KLT_PROFILE_JOB_S[sets.PROFILE])
        self.assertEqual(tuple(sets.UNITS), tuple(sets.unit(kind, r) for kind in sets.KINDS for r in (1, 2)))

    def test_a_subset_of_the_leads_keeps_its_sources_where_the_leads_deck_has_them(self):
        lines = dut.load_dut()
        table = json.loads((Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "switching-sources.json").read_text())
        quiet = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
        common = (table["devices"], lines, {"xrbias": 87768.778854, "xrf": 1030678.919}, dut.NOMINAL.temp_c, 0.3125e-9)
        leads = noise.dut_injection(*common, shift=50000141, dense=True, only=self.sets.leads.SETS["leads"], **quiet)
        self.assertEqual(len(leads.sources), 6)
        by_source = {(record["device"], record["kind"]): record for record in leads.sources}
        for kind, only in self.sets.sets_of_leads().items():
            kept = noise.dut_injection(*common, shift=50000141, dense=True, only=only, **quiet)
            for record in kept.sources:
                self.assertEqual(record, by_source[record["device"], record["kind"]])
                self.assertTrue(all(record["device"] in only for record in kept.sources))
            self.assertEqual(kept.lines, tuple(line for line in leads.lines if line in set(kept.lines)))
        cards = [line for only in self.sets.sets_of_leads().values()
                 for line in noise.dut_injection(*common, shift=50000141, dense=True, only=only, **quiet).lines]
        self.assertEqual(sorted(cards), sorted(leads.lines))

    def test_a_set_is_read_beside_its_twins(self):
        sets, leads, dense = self.sets, self.sets.leads, self.sets.groups.dense
        rows = {}
        for r in (1, 2):
            rows[dense.split_unit(800, r)] = {"filtered_rms_ps": "1.8888", "settled": "True", "band": "-147.00"}
            rows[sets.stage.unit("bias", r)] = {"filtered_rms_ps": "0.6800", "settled": "True", "band": "-151.00" if r == 1 else "-151.50"}
            rows[leads.unit("leads", r)] = {"filtered_rms_ps": "0.5900", "settled": "True", "band": "-152.50" if r == 1 else "-153.00"}
            rows[sets.unit("nmirror", r)] = {"filtered_rms_ps": "0.5800", "settled": "True", "band": "-153.00" if r == 1 else "-153.50"}
        rows[sets.unit("pdiode", 1)] = {"filtered_rms_ps": "0.1200", "settled": "True", "band": "-160.00"}
        rows[dense.split_unit(800, 3)] = {"filtered_rms_ps": "9.0", "settled": "True", "band": "9.0"}
        self.assertEqual(sets.set_of(rows, "nmirror"), {r: rows[sets.unit("nmirror", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "nmirror", "leads"), {r: rows[leads.unit("leads", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "nmirror", "bias"), {r: rows[sets.stage.unit("bias", r)] for r in (1, 2)})
        self.assertEqual(sets.twins_of(rows, "pdiode", "every"), {1: rows[dense.split_unit(800, 1)]})
        self.assertEqual(sets.set_of(rows, "pdiode"), {1: rows[sets.unit("pdiode", 1)]})
        found = sets.levels(rows, "nmirror", "band", "leads")
        self.assertEqual(found["records"], 2)
        self.assertAlmostEqual(found["group"][0], 10 * math.log10((10 ** -15.3 + 10 ** -15.35) / 2))
        self.assertAlmostEqual(found["leads"][0], 10 * math.log10((10 ** -15.25 + 10 ** -15.3) / 2))
        self.assertAlmostEqual(found["share"], 10 ** ((found["group"][0] - found["leads"][0]) / 10.0))
        self.assertAlmostEqual(found["difference_db"], found["group"][0] - found["leads"][0])
        self.assertAlmostEqual(found["twins"]["change_db"], -0.5)
        self.assertAlmostEqual(found["twins"]["change_error_db"], 0.0)
        # The nmirror set's records stand under the leads': the remainder is what the leads read beyond it.
        self.assertEqual(found["remainder_db"], sets.groups.remainder(found["leads"][0], found["group"][0]))
        # A set with one record is read beside that realization's companion alone.
        pdiode = sets.levels(rows, "pdiode", "band", "every")
        self.assertEqual((pdiode["records"], pdiode["group"], pdiode["every"], pdiode["difference_db"]), (1, (-160.0, 0.0), (-147.0, 0.0), -13.0))
        # The every-source record reads beyond the PMOS diode's set: the remainder is what it reads beyond the set.
        self.assertAlmostEqual(pdiode["remainder_db"], sets.groups.remainder(-147.0, -160.0))
        jitter = sets.jitter(rows, "nmirror", "leads")
        self.assertAlmostEqual(jitter["group"]["rms_ps"], 0.58)
        self.assertAlmostEqual(jitter["leads"]["rms_ps"], 0.59)
        self.assertAlmostEqual(jitter["share"], (0.58 / 0.59) ** 2)
        self.assertAlmostEqual(jitter["remainder_ps"], math.sqrt(0.59 ** 2 - 0.58 ** 2))
        self.assertAlmostEqual(jitter["floor_db"]["group"], 10 * math.log10(math.pi ** 2 * sets.CARRIER * (0.58e-12) ** 2))
        # A set's jitter beside the bias network's records at the same realizations.
        self.assertAlmostEqual(sets.jitter(rows, "nmirror", "bias")["share"], (0.58 / 0.68) ** 2)
        self.assertIsNone(sets.jitter({sets.unit("nmirror", 1): {"status": "timeout"}}, "nmirror"))
        self.assertIsNone(sets.jitter({}, "nmirror"))

    def test_what_section_31_computes_for_the_sets(self):
        sets = self.sets
        computed = sets.computed()
        self.assertEqual(set(computed), {"nmirror", "pdiode", "leads"})
        # The two sets make the leads' computed content of section 49: -174.94 at +10 kHz.
        self.assertAlmostEqual(10 * math.log10(sum(10 ** (computed[k]["together_dbc_hz"] / 10) for k in sets.KINDS)),
                               computed["leads"]["together_dbc_hz"], delta=1e-9)
        self.assertAlmostEqual(computed["leads"]["together_dbc_hz"], -174.94, delta=0.02)
        self.assertAlmostEqual(computed["leads"]["flicker_dbc_hz"], -175.53, delta=0.02)
        # The PMOS diode's computed content is its thermal noise: its 1/f noise stands 12 dB under it.
        self.assertAlmostEqual(computed["pdiode"]["together_dbc_hz"], computed["pdiode"]["thermal_dbc_hz"], delta=0.3)
        self.assertLess(computed["pdiode"]["flicker_dbc_hz"], computed["pdiode"]["thermal_dbc_hz"] - 10.0)
        self.assertLess(computed["pdiode"]["together_dbc_hz"], computed["nmirror"]["together_dbc_hz"])

    @unittest.skipUnless(shutil.which(spice.NGSPICE) and _pdk_root(), "ngspice or gf180mcuD is not installed")
    def test_what_section_49_s_path_predicts_for_the_sets(self):
        """The prediction runs the five AC benches of section 49's circuit on the host, under a second each."""
        sets = self.sets
        with patch("sys.stdout", io.StringIO()):
            predicted = sets.predicted()
        self.assertEqual(set(predicted), {(kind, offset) for kind in ("nmirror", "pdiode", "leads") for offset in (10e3, 30e3)})
        rows = sets.path.transfer_rows()
        for (kind, offset), found in predicted.items():
            names = sets.leads.SETS["leads"] if kind == "leads" else sets.sets_of_leads()[kind]
            total = sum(float(rows[(name, f"{offset:.0f}")]["s_vref_v2_hz"]) for name in names)
            self.assertAlmostEqual(found["s_vref_v2_hz"], total, delta=1e-6 * total)
            if kind == "leads":
                # Section 49's own set row: the prediction reproduces the transfer table's.
                self.assertAlmostEqual(found["s_vref_v2_hz"], float(rows[(kind, f"{offset:.0f}")]["s_vref_v2_hz"]), delta=1e-6 * total)
                for key in sets.SEQUENCES:
                    self.assertAlmostEqual(found[key], float(rows[(kind, f"{offset:.0f}")][f"{key}_dbc_hz"]), delta=0.02, msg=(kind, offset, key))
        # The bench puts the PMOS diode's noise at ``vref`` 15 dB under the NMOS branch's at +10 kHz.
        self.assertAlmostEqual(10 * math.log10(predicted[("nmirror", 10e3)]["s_vref_v2_hz"] / predicted[("pdiode", 10e3)]["s_vref_v2_hz"]), 15.18, delta=0.02)
        self.assertAlmostEqual(predicted[("pdiode", 10e3)]["rising"] - predicted[("nmirror", 10e3)]["rising"], -15.18, delta=0.02)
        # The mean of the edges stands 24 dB under them at +10 kHz and 22 dB at +30 kHz in the prediction, as the
        # decks' sinusoids put it (section 49).
        for key, found in predicted.items():
            under = found["rising"] - found["fundamental"]
            self.assertAlmostEqual(under, 24.1 if key[1] == 10e3 else 22.4, delta=0.2, msg=key)
            self.assertGreater(found["falling"] - found["fundamental"], 20.0, msg=key)

    def sealed_run(self, root: Path, statuses: dict[str, str]) -> dict:
        """Sealed runs under ``root`` of job ``klt-sim-a``, each unit in its own pool's directory (``leads-<set>``),
        its units of the given statuses."""
        report = {}
        for job in dict.fromkeys(f"leads-{self.sets.kind_of(name)}" for name in statuses):
            decks, run = root / job / "decks", root / job / "run"
            decks.mkdir(parents=True)
            units = []
            for name, status in statuses.items():
                if f"leads-{self.sets.kind_of(name)}" != job:
                    continue
                (decks / f"{name}.spice").write_text(name)
                udir = run / name
                udir.mkdir(parents=True)
                digests = {}
                for file in (*noise._UNIT_STREAMS, "jit.txt"):
                    (udir / file).write_text(f"{name} {file}")
                    digests[file] = noise._sha256(udir / file)
                passed = status == "pass"
                units.append({"id": name, "status": status, "deck": f"{name}.spice", "outputs": ["jit.txt"],
                              "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                              "manifest": {"version": noise._MANIFEST_VERSION,
                                           "outputs": {"jit.txt": digests["jit.txt"]} if passed else {},
                                           "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
            report = {"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}
            (run / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
        return report

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.sets, "BUILD", Path(directory)):
            self.sealed_run(Path(directory), {self.sets.unit("pdiode", 1): "timeout"})
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                self.sets.read("leads-pdiode", "klt-sim-b")

    def test_collection_keeps_failed_runs_and_fills_missing_tables_once(self):
        sets, root = self.sets, None
        passed, failed = sets.unit("nmirror", 1), sets.unit("nmirror", 2)

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, {passed: "pass", failed: "timeout"})
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(sets, BUILD=root, **paths), patch.object(sets.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                sets.collect()
                self.assertEqual({k: r["status"] for k, r in sets.base.recorded(paths["RECORD"]).items()}, {passed: "pass", failed: "timeout"})
                complete = {key: path.read_text() for key, path in paths.items()}
                for key in ("STATES", "OFFSET", "EDGE"):
                    self.assertEqual(list(sets.base.recorded(paths[key])), [passed])
                    paths[key].unlink()
                sets.collect()
                sets.collect()
                self.assertEqual({key: path.read_text() for key, path in paths.items()}, complete)
                # A waveform with no sealed report is no record.
                (root / "leads-nmirror" / "run" / noise.KLT_SEALED_REPORT).unlink()
                self.assertEqual(sets.collected(), [])
                self.assertEqual(sets.waveforms(sets.exports(sets.collected())), [])

    def test_the_committed_tables_hold_the_sealed_exports(self):
        """``verify`` over the two recorded pools: every row of the four tables against its sealed export."""
        sets = self.sets
        if not sets.RECORD.is_file() or not all((sets.BUILD / job / "run" / noise.KLT_SEALED_REPORT).is_file() for job in sets.JOBS):
            self.skipTest("the fleet's sealed runs are not under this checkout's _build")
        with patch("sys.stdout", io.StringIO()):
            sets.verify(2)

    def test_the_committed_tables_state_the_sets_reading(self):
        sets, plant, edges = self.sets, self.sets.plant, self.sets.edges
        rows = sets.base.recorded(sets.RECORD)
        self.assertEqual(list(rows), list(sets.UNITS))
        for row in rows.values():
            self.assertEqual(row["status"], "pass")
            self.assertEqual(row["settled"], "True")
        # The sets' period jitter adds in quadrature to the leads'.
        kinds = {kind: edges.pooled_jitter(sets.set_of(rows, kind), list(sets.REALIZATIONS)) for kind in sets.KINDS}
        leads_rows = sets.base.recorded(sets.leads.RECORD)
        leads = edges.pooled_jitter({r: leads_rows[sets.leads.unit("leads", r)] for r in sets.REALIZATIONS}, list(sets.REALIZATIONS))
        quadrature = math.sqrt(sum(kinds[k]["rms_ps"] ** 2 for k in sets.KINDS))
        self.assertAlmostEqual(quadrature / leads["rms_ps"], 1.0, delta=0.05)
        # Each set's edges in the two lowest bands beside the leads' records: the NMOS branch holds most of each edge.
        bands = sets.base.recorded(sets.EDGE)
        for band in ("7k", "20k"):
            for key in plant.SEQUENCES:
                nm = plant.power_mean([float(bands[sets.unit("nmirror", r)][f"band_{key}_{band}_dbc_hz"]) for r in sets.REALIZATIONS])
                pd = plant.power_mean([float(bands[sets.unit("pdiode", r)][f"band_{key}_{band}_dbc_hz"]) for r in sets.REALIZATIONS])
                if key in ("rising", "falling", "duty"):
                    self.assertLess(pd[0], nm[0] - 5.0, (band, key))
        # The PMOS diode's edges stand under the NMOS branch's in the row's band.
        nm = plant.power_mean([float(bands[sets.unit("nmirror", r)]["band_rising_7k_dbc_hz"]) for r in sets.REALIZATIONS])
        pd = plant.power_mean([float(bands[sets.unit("pdiode", r)]["band_rising_7k_dbc_hz"]) for r in sets.REALIZATIONS])
        self.assertLess(pd[0], nm[0] - 5.0)

    def test_the_section_states_the_sets_reading(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#50-" in p)
        self.assertTrue(overview.startswith("The three leads of the bias network read in two sets"), overview[:90])
        self.assertNotIn("(noise-qualification/README.md#49-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 50. "):record.index("\n## 51. ") if "\n## 51. " in record else None]
        for phrase in SECTION_50_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_50_PHRASES:
            self.assertTrue(phrase in overview, phrase)


class VrefOffsets(unittest.TestCase):
    """The transfer of ``vref`` to the two edges at four more offsets on section 49's deterministic deck (noise
    record section 50): the decks are section 49's with another sinusoid and nothing else changed, the record is
    read as section 49's, the transfer at every offset a deck has run for, and the prediction of each set's
    levels in every band from the transfer at the band's own offset."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("vref_offsets", directory / "vref_offsets.py")
            cls.offsets = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.offsets)

    def test_the_decks_are_section_49_s_deck_at_four_more_offsets(self):
        offsets, path = self.offsets, self.offsets.path
        self.assertEqual((offsets.STEPS, offsets.CURRENT_A, offsets.JOB, offsets.PROFILE), (800, 0.5e-6, "vref-offsets", "sim"))
        self.assertEqual(sorted(offsets.DECKS), sorted(offsets.FREQUENCIES))
        self.assertEqual(tuple(offsets.FREQUENCIES.values()), (60e3, 100e3, 350e3, 1e6))
        self.assertEqual(offsets.BAND_OFFSETS, {"7k": 10e3, "20k": 30e3, "60k": 60e3, "200k": 350e3, "600k": 1e6})
        # Through the same composition section 49's 10 kHz deck is reproduced byte for byte.
        with patch.object(offsets, "DECKS", {"vref_t800_10k": path.DECKS["vref_t800_10k"]}):
            self.assertEqual(hashlib.sha256(offsets.deck("vref_t800_10k").encode()).hexdigest()[:16], "b4ed833d66d5e40f")
        recorded = {"vref_t800_60k": "c1664aea81d9cacc", "vref_t800_100k": "ab2204654dd1a081",
                    "vref_t800_350k": "25b8c585ec895fd3", "vref_t800_1m": "1aeca985652155e5"}
        twin = path.deck(path.REFERENCE)
        for unit_id, (current, _) in offsets.DECKS.items():
            text = offsets.deck(unit_id)
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[unit_id], unit_id)
            self.assertEqual(text.splitlines().count(f"Idis 0 vref {current}"), 1)
            self.assertLess(text.index("Idis 0 vref"), text.index(".ends pierce_osc_v1"))
            self.assertIn(" nt=None ", text.splitlines()[1])
            # The card is the deck's whole difference from section 49's reference deck, which carries a dead source.
            restored = [line.replace(f"Idis 0 vref {current}", "Idis 0 vref 0") for line in text.splitlines()]
            self.assertEqual(restored, twin.splitlines())
        self.assertLessEqual(offsets.TIMEOUT_S + noise.KLT_RESERVE_S, offsets.base.JOB_S)
        self.assertLessEqual(offsets.base.JOB_S, noise.KLT_PROFILE_JOB_S[offsets.PROFILE])

    def sealed_run(self, root: Path, statuses: dict[str, str]) -> dict:
        run, decks = root / self.offsets.JOB / "run", root / self.offsets.JOB / "decks"
        decks.mkdir(parents=True)
        units = []
        for name, status in statuses.items():
            (decks / f"{name}.spice").write_text(name)
            udir = run / name
            udir.mkdir(parents=True)
            digests = {}
            for file in (*noise._UNIT_STREAMS, "jit.txt"):
                (udir / file).write_text(f"{name} {file}")
                digests[file] = noise._sha256(udir / file)
            passed = status == "pass"
            units.append({"id": name, "status": status, "deck": f"{name}.spice", "outputs": ["jit.txt"],
                          "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                          "manifest": {"version": noise._MANIFEST_VERSION,
                                       "outputs": {"jit.txt": digests["jit.txt"]} if passed else {},
                                       "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
        report = {"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}
        (run / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
        return report

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.offsets, "BUILD", Path(directory)):
            self.sealed_run(Path(directory), {"vref_t800_60k": "timeout"})
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                self.offsets.read(self.offsets.JOB, "klt-sim-b")

    def test_the_record_is_read_as_section_49_s_and_collected_once(self):
        offsets, path = self.offsets, self.offsets.path
        count = 400
        period = 41.666666666666664e-9
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            record = root / "jit.txt"
            # A clock of ``count`` periods at the harness's 40 samples a period, high from sample 10 to sample 30 with
            # sample 10's value set so that the interpolated half-supply crossing moves by a 60 kHz sinusoid of 20 ps.
            step = period / 40
            lines = []
            for n in range(count):
                shift = 20e-12 * math.cos(2 * math.pi * 60e3 * n * period)
                top = 3.3 / (1.0 + 2.0 * shift / step)
                for s in range(40):
                    value = (top if s == 10 else 3.3) if 10 <= s < 30 else 0.0
                    lines.append(f"{(n + s / 40) * period:17.9e} {value:18.9e}\n")
            record.write_text("".join(lines))
            found = path.sequences(record, count - 2)
            times = [k * found["period"] for k in range(count - 2)]
            *_, cosine, sine = path.fit(found["rising"], times, 60e3)
            self.assertAlmostEqual(math.hypot(cosine, sine), 20e-12, delta=0.5e-12)
            self.assertAlmostEqual(math.atan2(sine, cosine), 0.0, delta=0.05)
            # A failed unit has no record; a passed one's row carries its fitted sinusoid.
            unit = {"id": "vref_t800_60k", "status": "timeout", "directory": root, "files": {"jit.txt": "x" * 64},
                    "deck_sha256": "0" * 64}
            with self.assertRaisesRegex(ValueError, "did not pass"):
                offsets.reading("vref_t800_60k", unit)
            with tempfile.TemporaryDirectory() as other:
                other_root = Path(other)
                self.sealed_run(other_root, {"vref_t800_60k": "pass", "vref_t800_100k": "timeout"})
                udir = other_root / self.offsets.JOB / "run" / "vref_t800_60k"
                shutil.copy(record, udir / "jit.txt")
                report = json.loads((other_root / self.offsets.JOB / "run" / noise.KLT_SEALED_REPORT).read_text())
                for file in (*noise._UNIT_STREAMS, "jit.txt"):
                    (udir / file).write_text(f"vref_t800_60k {file}" if file != "jit.txt" else record.read_text())
                    if file == "jit.txt":
                        report["units"][0]["manifest"]["outputs"]["jit.txt"] = noise._sha256(udir / file)
                (other_root / self.offsets.JOB / "run" / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
                with patch.object(offsets, "BUILD", other_root), patch.object(offsets, "RECORD", other_root / "table.csv"), \
                        patch("sys.stdout", io.StringIO()):
                    offsets.collect()
                    rows = offsets.base.recorded(other_root / "table.csv")
                    self.assertEqual(list(rows), ["vref_t800_60k"])
                    self.assertEqual(rows["vref_t800_60k"]["status"], "pass")
                    self.assertGreaterEqual(int(rows["vref_t800_60k"]["periods"]), count - 2)
                    self.assertGreater(float(rows["vref_t800_60k"]["amplitude_rising"]), 10.0)
                    offsets.collect()
                    self.assertEqual(list(offsets.base.recorded(other_root / "table.csv")), ["vref_t800_60k"])

    @unittest.skipUnless(shutil.which(spice.NGSPICE) and _pdk_root(), "ngspice or gf180mcuD is not installed")
    def test_the_committed_tables_hold_the_sealed_run(self):
        """``verify`` over the recorded pool where its sealed export is here, and the transfer at six offsets from the
        five AC benches of section 49's circuit, under a second each on the host."""
        offsets, path, plant = self.offsets, self.offsets.path, self.offsets.plant
        if not offsets.RECORD.is_file():
            self.skipTest("the fleet's sealed run is not under this checkout's _build")
        rows = offsets.base.recorded(offsets.RECORD)
        self.assertEqual(list(rows), list(offsets.DECKS))
        with patch("sys.stdout", io.StringIO()):
            if (offsets.BUILD / offsets.JOB / "run" / noise.KLT_SEALED_REPORT).is_file():
                offsets.verify()
            transfers = offsets.transfers()
            table = offsets.predicted()
        for unit_id, row in rows.items():
            self.assertEqual(row["status"], "pass", unit_id)
            self.assertEqual(row["periods"], str(path.OFFSET_PERIODS))
            self.assertLess(abs(float(row["period_ps"]) - 41666.8), 0.05, unit_id)
            for key in offsets.SEQUENCES:
                self.assertGreater(float(row[f"amplitude_{key}"]), 0.0)
            # The displacement reaches the two edges against each other and their mean less.
            self.assertGreater(float(row["amplitude_duty"]), 0.5 * float(row["amplitude_rising"]))
        self.assertEqual(set(transfers), {10e3, 30e3, 60e3, 100e3, 350e3, 1e6})
        # At every offset the two edges carry the modulation and their mean a twelfth of it or less.
        for offset, found in transfers.items():
            self.assertGreater(found["rising"], 2.0e-9, offset)
            self.assertGreater(found["falling"], 2.0e-9, offset)
            self.assertLess(found["fundamental"], 0.1 * found["rising"], offset)
        held = offsets.transfer_rows()
        self.assertEqual(set(held), {(set_name, band) for set_name in path.SETS for band, _, _ in plant.BANDS})
        for (set_name, band), row in held.items():
            self.assertEqual(float(row["offset_hz"]), offsets.BAND_OFFSETS[band])
            for key in offsets.SEQUENCES:
                self.assertTrue(row[f"{key}_record_dbc_hz"], (set_name, band, key))
                self.assertLess(float(row[f"{key}_predicted_dbc_hz"]), -100.0)

    def test_the_section_states_the_transfer(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 50. "):record.index("\n## 51. ") if "\n## 51. " in record else None]
        for phrase in SECTION_50_PATH_RECORD:
            self.assertTrue(phrase in section, phrase)
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#50-" in p)
        for phrase in SECTION_50_PATH_PHRASES:
            self.assertTrue(phrase in overview, phrase)


class MoreRealizations(unittest.TestCase):
    """Six more realizations of the pair's, the leads' and the reference's decks at ``T/800``: section 48's and
    section 49's sets at realizations 3 to 8 of section 29's ``split-800`` decks, the set decks as the every-source
    deck's twins in what they carry, the reading of a set beside the every-source records over eight realizations,
    the scatter of a record and whether the three sets' means add in power (noise record section 51)."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("more_realizations", directory / "more_realizations.py")
            cls.sets = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.sets)

    def source_lines(self, text: str) -> dict[str, str]:
        return {line.split()[0]: line for line in text.splitlines()
                if line[:2] in ("Bw", "Bf", "Bn") and (" I = " in line or " V = " in line)}

    def test_the_sets_are_sections_48_and_49_s_at_six_more_realizations(self):
        sets = self.sets
        self.assertEqual((sets.KINDS, sets.STEPS, sets.EIGHT, sets.REALIZATIONS, sets.COMPANIONS),
                         (("pair", "leads", "reference"), 800, (1, 2, 3, 4, 5, 6, 7, 8), (3, 4, 5, 6, 7, 8), ("every", "chain")))
        self.assertEqual(sets.REALIZATIONS, tuple(r for r in sets.groups.dense.REALIZATIONS if r not in sets.groups.REALIZATIONS))
        self.assertEqual(sets.SETS, {"pair": ("mdp1", "mdp2", "mtail", "mlm", "mlr"), "leads": ("mnm", "mnbd", "mpbd"),
                                     "reference": ("miref", "mref")})
        # With the enable devices the three sets are section 47's stage; the leads and the reference are section 49's
        # partition of section 48's bias network.
        self.assertEqual(sorted(set(sets.stage.SETS["enable"]) | {name for only in sets.SETS.values() for name in only}),
                         sorted(sets.groups.groups()["stage"]))
        self.assertEqual(sorted(name for only in sets.SETS.values() for name in only), sorted(sets.stage.SETS["bias"] + sets.stage.SETS["pair"]))
        self.assertEqual(sets.unit("pair", 3), "dsub_t800_pair_r03")
        self.assertEqual(sets.unit("leads", 8), "dbn_t800_leads_r08")
        self.assertEqual(sets.unit("reference", 5), "dbn_t800_reference_r05")
        self.assertEqual(sets.kind_of("dbn_t800_leads_r03"), "leads")
        self.assertEqual(sets.companion_unit("every", 4), "dsplit_t800_r04")
        self.assertEqual(sets.companion_unit("chain", 2), "dgrp_t800_chain_r02")
        with self.assertRaisesRegex(ValueError, "unknown companion"):
            sets.companion_unit("bias", 1)
        with self.assertRaisesRegex(ValueError, "unknown companion"):
            sets.twins_of({}, "pair", "bias")

    def test_the_set_decks_are_section_29_s_split_800_decks_with_the_other_sources_out(self):
        sets, dense = self.sets, self.sets.dense
        self.assertEqual((sets.PROFILE, dense.BUILD.with_name("more")), ("sim", sets.BUILD))
        # Sections 48's and 49's decks at realizations 1 and 2 still compose as recorded.
        self.assertEqual(hashlib.sha256(sets.stage.deck(sets.stage.unit("pair", 1)).encode()).hexdigest()[:16], "ab9667f014a977dc")
        self.assertEqual(hashlib.sha256(sets.stage.deck(sets.stage.unit("pair", 2)).encode()).hexdigest()[:16], "b7af3cde481fc007")
        self.assertEqual(hashlib.sha256(sets.leads.deck(sets.leads.unit("leads", 1)).encode()).hexdigest()[:16], "dd8747a58d6f5e44")
        self.assertEqual(hashlib.sha256(sets.leads.deck(sets.leads.unit("reference", 2)).encode()).hexdigest()[:16], "ebda3edd4d077ec9")
        # A set's deck at realizations 1 and 2 is its section's own, card for card.
        for kind in sets.KINDS:
            for r in (1, 2):
                options = dict(dense.unit_options()[dense.split_unit(800, r)], only=sets.SETS[kind], crystal=False)
                self.assertEqual(sets.base.seeded_pair.deck(**options), sets.OWNERS[kind].deck(sets.OWNERS[kind].unit(kind, r)), (kind, r))
        recorded = {"pair": ("3777dbd8dab19124", "172ac46239d87ff7", "cf441de1579302ec", "e8d402214a4c2c12", "2343a27f7632cfd7", "e3ba5bc9e2275813"),
                    "leads": ("06ffadee986b6c5b", "fbf401deb1100290", "9bcdca44e276134b", "7c1797041cf8db29", "118e16f71323e192", "824d12d598eb3ec3"),
                    "reference": ("31a09993a7614a43", "5db14a3e3ddaf9ef", "61ac62f4744a8b1e", "e1b7f9ee6fccd666", "6268729b7e147f7a", "831773d9fa6f7aa2")}
        sources = {"pair": 10, "leads": 6, "reference": 4}
        for kind in sets.KINDS:
            for r in sets.REALIZATIONS:
                every = self.source_lines(dense.deck(dense.split_unit(800, r)))
                options = sets.unit_options()[sets.unit(kind, r)]
                twin = dense.unit_options()[dense.split_unit(800, r)]
                self.assertEqual({k: v for k, v in options.items() if k not in ("only", "crystal")},
                                 {k: v for k, v in twin.items() if k != "dense"} | {"dense": True})
                self.assertEqual(options["only"], sets.SETS[kind])
                self.assertFalse(options["crystal"])
                text = sets.deck(sets.unit(kind, r))
                header = next(line for line in text.splitlines() if line.startswith("* dut="))
                self.assertIn(f"source_shift={r * noise.REALIZATION_STRIDE} ", header)
                self.assertIn(f"source_only={','.join(sets.SETS[kind])} ", header)
                self.assertIn(" held_streams=dense ", header)
                self.assertTrue(header.endswith("sources=devices"))
                self.assertIn(" nt=None ", header)
                found = self.source_lines(text)
                self.assertEqual(len(found), sources[kind], (kind, r))
                self.assertEqual(sum(name.startswith("Bw") for name in found), sources[kind] // 2)
                self.assertEqual(sum(name.startswith("Bf") for name in found), sources[kind] // 2)
                # Every card the set renders is the every-source deck's own, and no other.
                self.assertTrue(all(every.get(name) == line for name, line in found.items()), kind)
                self.assertNotIn("Bnrm", text)
                self.assertIn("Rm n2 xout 20.0", text.splitlines())
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[kind][r - 3], (kind, r))
        self.assertEqual(sets.JOBS, {f"more-{kind}": tuple(sets.unit(kind, r) for r in range(3, 9)) for kind in sets.KINDS})
        self.assertEqual(set(sets.TIMEOUT_S), set(sets.KINDS))
        # Every deck's timeout and the reserve fit the ``sim`` profile's whole-job ceiling, the request's bound.
        self.assertLessEqual(max(sets.TIMEOUT_S.values()) + noise.KLT_RESERVE_S, sets.base.JOB_S)
        self.assertLessEqual(sets.base.JOB_S, noise.KLT_PROFILE_JOB_S[sets.PROFILE])
        self.assertEqual(tuple(sets.UNITS), tuple(sets.unit(kind, r) for kind in sets.KINDS for r in range(3, 9)))
        self.assertEqual(len(sets.UNITS), 18)

    def test_a_set_is_read_beside_its_twins_over_eight(self):
        sets, dense, groups = self.sets, self.sets.dense, self.sets.groups
        rows = {}
        for r in range(1, 9):
            rows[dense.split_unit(800, r)] = {"filtered_rms_ps": "1.8888", "settled": "True", "band": "-147.00"}
            for kind, level in (("pair", -152.0 + r), ("leads", -152.5), ("reference", -156.0 - 0.5 * r)):
                rows[sets.unit(kind, r)] = {"filtered_rms_ps": "0.5000", "settled": "True", "band": f"{level:.2f}",
                                            "band_fundamental_x_dbc_hz": f"{level:.2f}"}
            rows[dense.split_unit(800, r)]["band_fundamental_x_dbc_hz"] = "-147.00"
        rows[sets.unit("pair", 7)] = {"filtered_rms_ps": "0.5000", "settled": "True", "band": "0", "status": "timeout"}
        del rows[sets.unit("reference", 8)]
        rows[groups.unit("chain", 1)] = {"band": "-151.28", "band_fundamental_x_dbc_hz": "-151.28"}
        rows[groups.unit("chain", 2)] = {"band": "-151.28", "band_fundamental_x_dbc_hz": "-151.28"}
        rows[groups.unit("stage", 1)] = {"band": "-150.47", "band_fundamental_x_dbc_hz": "-150.47"}
        rows[groups.unit("stage", 2)] = {"band": "-150.47", "band_fundamental_x_dbc_hz": "-150.47"}
        self.assertEqual(sets.set_of(rows, "pair"), {r: rows[sets.unit("pair", r)] for r in (1, 2, 3, 4, 5, 6, 8)})
        self.assertEqual(sets.set_of(rows, "reference"), {r: rows[sets.unit("reference", r)] for r in range(1, 8)})
        self.assertEqual(sets.set_of(rows, "leads"), {r: rows[sets.unit("leads", r)] for r in range(1, 9)})
        self.assertEqual(sets.twins_of(rows, "pair"), {r: rows[dense.split_unit(800, r)] for r in (1, 2, 3, 4, 5, 6, 8)})
        # A companion that did not run at a realization is left out of the twins, not substituted.
        self.assertEqual(sets.twins_of(rows, "leads", "chain"), {1: rows[groups.unit("chain", 1)], 2: rows[groups.unit("chain", 2)]})
        found = sets.levels(rows, "pair", "band")
        self.assertEqual(found["records"], 7)
        self.assertAlmostEqual(found["group"][0], 10 * math.log10(sum(10 ** ((-152.0 + r) / 10) for r in (1, 2, 3, 4, 5, 6, 8)) / 7))
        self.assertAlmostEqual(found["every"][0], -147.0)
        self.assertAlmostEqual(found["share"], 10 ** ((found["group"][0] - found["every"][0]) / 10.0))
        self.assertAlmostEqual(found["remainder_db"], groups.remainder(-147.0, found["group"][0]))
        self.assertEqual(found["twins"]["records"] if "records" in found["twins"] else 7, 7)
        # The scatter of a record: the standard deviation of its dB values and their least and greatest.
        values = [-152.0 + r for r in (1, 2, 3, 4, 5, 6, 8)]
        self.assertAlmostEqual(found["group_scatter_db"]["sd_db"], math.sqrt(sum((x - sum(values) / 7) ** 2 for x in values) / 6))
        self.assertEqual((found["group_scatter_db"]["least_db"], found["group_scatter_db"]["greatest_db"]), (-151.0, -144.0))
        self.assertEqual(found["companion_scatter_db"]["sd_db"], 0.0)
        # A set beside the chain's records is read over the two realizations the chain ran at.
        chain = sets.levels(rows, "leads", "band", "chain")
        self.assertEqual((chain["records"], chain["chain"][0], chain["chain"][1]), (2, -151.28, 0.0))
        self.assertEqual(sets.levels({}, "pair", "band"), {"records": 0})
        self.assertEqual(found := sets.levels({sets.unit("pair", 1): {"band": "1"}}, "pair", "band"), {"records": 0})
        # A set's jitter beside the chain's records is pooled over the chain's two realizations on both sides.
        for r, rms in ((1, "0.3000"), (2, "0.4000")):
            rows[sets.unit("leads", r)]["filtered_rms_ps"] = rms
            rows[groups.unit("chain", r)].update(filtered_rms_ps="1.0000", settled="True")
        matched = sets.jitter(rows, "leads", "chain")
        self.assertEqual((matched["group"]["records"], matched["chain"]["records"]), (2, 2))
        self.assertAlmostEqual(matched["group"]["rms_ps"], math.sqrt((0.3 ** 2 + 0.4 ** 2) / 2))
        self.assertAlmostEqual(matched["share"], (0.3 ** 2 + 0.4 ** 2) / 2)
        for r in (1, 2):
            rows[sets.unit("leads", r)]["filtered_rms_ps"] = "0.5000"
        jitter = sets.jitter(rows, "leads")
        self.assertAlmostEqual(jitter["group"]["rms_ps"], 0.5)
        self.assertAlmostEqual(jitter["every"]["rms_ps"], 1.8888)
        self.assertAlmostEqual(jitter["share"], (0.5 / 1.8888) ** 2)
        self.assertAlmostEqual(jitter["remainder_ps"], math.sqrt(1.8888 ** 2 - 0.5 ** 2))
        self.assertAlmostEqual(jitter["floor_db"]["group"], 10 * math.log10(math.pi ** 2 * sets.CARRIER * (0.5e-12) ** 2))
        self.assertIsNone(sets.jitter({sets.unit("pair", 1): {"status": "timeout"}}, "pair"))
        self.assertIsNone(sets.jitter({}, "pair"))
        # Whether the three sets' means add in power: over the realizations the three share, here 1 to 6 (the
        # pair's seventh did not pass and the reference's eighth did not run).
        added = sets.added(rows, "x")
        self.assertEqual(added["realizations"], list(range(1, 7)))
        pair = 10 * math.log10(sum(10 ** ((-152.0 + r) / 10) for r in range(1, 7)) / 6)
        self.assertAlmostEqual(added["sets"]["pair"][0], pair)
        self.assertEqual(added["sets"]["leads"][0], -152.5)
        reference = 10 * math.log10(sum(10 ** ((-156.0 - 0.5 * r) / 10) for r in range(1, 7)) / 6)
        self.assertAlmostEqual(added["sets"]["reference"][0], reference)
        self.assertAlmostEqual(added["power_sum_db"], 10 * math.log10(10 ** (pair / 10) + 10 ** (-15.25) + 10 ** (reference / 10)))
        self.assertEqual(added["every"][0], -147.0)
        self.assertAlmostEqual(added["sum_over_every_db"], added["power_sum_db"] + 147.0)
        self.assertEqual((added["groups_realizations"], added["chain"][0], added["every_beyond_chain_db"], added["stage_group"][0]),
                         ([1, 2], -151.28, groups.remainder(-147.0, -151.28), -150.47))
        # Without section 47's groups at any shared realization the additivity is read against the every-source records alone.
        for name in (groups.unit("chain", 1), groups.unit("chain", 2), groups.unit("stage", 1), groups.unit("stage", 2)):
            del rows[name]
        self.assertNotIn("stage_group", sets.added(rows, "x"))
        self.assertEqual(sets.added({}, "x"), {"realizations": []})

    def sealed_run(self, root: Path, statuses: dict[str, str]) -> dict:
        """Sealed runs under ``root`` of job ``klt-sim-a``, each unit in its own pool's directory (``more-<set>``),
        its units of the given statuses."""
        report = {}
        for job in dict.fromkeys(f"more-{self.sets.kind_of(name)}" for name in statuses):
            decks, run = root / job / "decks", root / job / "run"
            decks.mkdir(parents=True)
            units = []
            for name, status in statuses.items():
                if f"more-{self.sets.kind_of(name)}" != job:
                    continue
                (decks / f"{name}.spice").write_text(name)
                udir = run / name
                udir.mkdir(parents=True)
                digests = {}
                for file in (*noise._UNIT_STREAMS, "jit.txt"):
                    (udir / file).write_text(f"{name} {file}")
                    digests[file] = noise._sha256(udir / file)
                passed = status == "pass"
                units.append({"id": name, "status": status, "deck": f"{name}.spice", "outputs": ["jit.txt"],
                              "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                              "manifest": {"version": noise._MANIFEST_VERSION,
                                           "outputs": {"jit.txt": digests["jit.txt"]} if passed else {},
                                           "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
            report = {"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}
            (run / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
        return report

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.sets, "BUILD", Path(directory)):
            self.sealed_run(Path(directory), {self.sets.unit("reference", 3): "timeout"})
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                self.sets.read("more-reference", "klt-sim-b")

    def test_collection_keeps_failed_runs_and_fills_missing_tables_once(self):
        sets, root = self.sets, None
        passed, failed = sets.unit("leads", 3), sets.unit("leads", 4)

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, {passed: "pass", failed: "timeout"})
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(sets, BUILD=root, **paths), patch.object(sets.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                sets.collect()
                self.assertEqual({k: r["status"] for k, r in sets.base.recorded(paths["RECORD"]).items()}, {passed: "pass", failed: "timeout"})
                complete = {key: path.read_text() for key, path in paths.items()}
                for key in ("STATES", "OFFSET", "EDGE"):
                    self.assertEqual(list(sets.base.recorded(paths[key])), [passed])
                    paths[key].unlink()
                sets.collect()
                sets.collect()
                self.assertEqual({key: path.read_text() for key, path in paths.items()}, complete)
                # A waveform with no sealed report is no record.
                (root / "more-leads" / "run" / noise.KLT_SEALED_REPORT).unlink()
                self.assertEqual(sets.collected(), [])
                self.assertEqual(sets.waveforms(sets.exports(sets.collected())), [])

    def test_verification_holds_each_table_to_exactly_the_sealed_units(self):
        sets = self.sets
        statuses = {name: "pass" for name in sets.UNITS}
        failed = sets.unit("leads", 4)
        statuses[failed] = "timeout"

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, statuses)
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(sets, BUILD=root, **paths), patch.object(sets.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                sets.collect()
                sets.verify()
                for key, path in paths.items():
                    complete = path.read_text()
                    header, first, *rest = complete.splitlines()
                    name = first.split(",")[0]
                    outside = "dsplit_t800_r01" + first[len(name):]
                    for lines, message in (([header, first, first, *rest], f"repeated rows of {name}"),
                                           ([header, first, *rest, outside], "outside these pools: dsplit_t800_r01"),
                                           ([header, *rest], f"missing {name}")):
                        path.write_text("\n".join(lines) + "\n")
                        with self.assertRaisesRegex(SystemExit, message, msg=key):
                            sets.verify()
                        # The merge behind ``summary`` refuses the two that would displace an earlier record.
                        if key != "STATES" and "missing" not in message:
                            with self.assertRaisesRegex(SystemExit, message, msg=key):
                                sets.tables()
                    path.write_text(complete)
                # A waveform row of a unit that did not pass is no record.
                complete = paths["STATES"].read_text()
                paths["STATES"].write_text(complete + failed + "," * complete.splitlines()[0].count(",") + "\n")
                with self.assertRaisesRegex(SystemExit, f"not passed {failed}"):
                    sets.verify()

    def test_the_committed_tables_hold_the_sealed_exports(self):
        """``verify`` over the three recorded pools: every row of the four tables against its sealed export."""
        sets = self.sets
        if not sets.RECORD.is_file() or not all((sets.BUILD / job / "run" / noise.KLT_SEALED_REPORT).is_file() for job in sets.JOBS):
            self.skipTest("the fleet's sealed runs are not under this checkout's _build")
        with patch("sys.stdout", io.StringIO()):
            sets.verify(2)

    def test_the_committed_tables_state_the_sets_reading(self):
        """The four committed tables read as section 51 states them: the three sets over eight realizations beside the every-source
        records, their period jitter and each edge adding in power, their means adding where the bands resolve them, and the scatter
        of a record beside the within-record error."""
        sets, groups, edges = self.sets, self.sets.groups, self.sets.edges
        rows, near, bands = sets.tables()
        self.assertEqual(list(sets.base.recorded(sets.RECORD)), list(sets.UNITS))
        for name, row in sets.base.recorded(sets.RECORD).items():
            self.assertEqual((row["status"], row["settled"]), ("pass", "True"), name)
        self.assertEqual({kind: len(sets.set_of(rows, kind)) for kind in sets.KINDS}, {kind: 8 for kind in sets.KINDS})

        def difference(band: str, key: str) -> list[float]:
            out = []
            for r in sets.EIGHT:
                total = sum(10 ** (float(bands[sets.unit(kind, r)][f"band_{key}_{band}_dbc_hz"]) / 10) for kind in sets.KINDS)
                every = 10 ** (float(bands[sets.companion_unit("every", r)][f"band_{key}_{band}_dbc_hz"]) / 10)
                out.append(10 * math.log10(total / every))
            return out

        def mean_error(values: list[float]) -> tuple[float, float]:
            mean = sum(values) / len(values)
            return mean, math.sqrt(sum((x - mean) ** 2 for x in values) / (len(values) - 1) / len(values))

        def close(actual: tuple, expected: tuple, delta: float, msg: object = None) -> None:
            for found, wanted in zip(actual, expected):
                self.assertAlmostEqual(found, wanted, delta=delta, msg=msg)
            self.assertEqual(len(actual), len(expected))

        # The period jitter adds in the variance: each set's share of the every-source records' and the three in quadrature at the
        # stage's own reading (section 47).
        jitter = {kind: sets.jitter(rows, kind) for kind in sets.KINDS}
        for kind, rms, share in (("pair", 0.3284, 0.0302), ("leads", 0.5898, 0.0975), ("reference", 0.3289, 0.0303)):
            self.assertAlmostEqual(jitter[kind]["group"]["rms_ps"], rms, delta=5e-5, msg=kind)
            self.assertAlmostEqual(jitter[kind]["share"], share, delta=5e-5, msg=kind)
        self.assertAlmostEqual(jitter["pair"]["every"]["rms_ps"], 1.8889, delta=5e-5)
        chain = sets.jitter(rows, "reference", "chain")
        self.assertEqual((chain["group"]["records"], chain["chain"]["records"]), (2, 2))
        self.assertAlmostEqual(chain["group"]["rms_ps"], 0.331252, delta=5e-7)
        stage_rows = sets.base.recorded(groups.RECORD)
        stage = edges.pooled_jitter({r: stage_rows[groups.unit("stage", r)] for r in groups.REALIZATIONS}, list(groups.REALIZATIONS))
        quadrature = math.sqrt(sum(jitter[kind]["group"]["rms_ps"] ** 2 for kind in sets.KINDS))
        self.assertAlmostEqual(quadrature, 0.7509, delta=5e-5)
        self.assertAlmostEqual(quadrature / stage["rms_ps"], 0.994, delta=0.001)
        self.assertAlmostEqual((quadrature / stage["rms_ps"]) ** 2, 0.987, delta=0.001)
        # Each edge and their half-distance: the leads' set holds most of the every-source power in the two lowest bands, and the three
        # sets' sums stand within half a decibel of the every-source records there.
        for band, shares in (("7k", (0.930, 0.900, 0.934)), ("20k", (0.831, 0.778, 0.819))):
            for key, share in zip(("rising", "falling", "duty"), shares):
                found = sets.levels(bands, "leads", f"band_{key}_{band}_dbc_hz")
                self.assertAlmostEqual(found["share"], share, delta=0.001, msg=(band, key))
                self.assertLess(abs(mean_error(difference(band, key))[0]), 0.5, (band, key))
        self.assertAlmostEqual(sets.levels(bands, "pair", "band_falling_7k_dbc_hz")["share"], 0.134, delta=0.001)
        self.assertAlmostEqual(sets.levels(bands, "pair", "band_rising_7k_dbc_hz")["share"], 0.072, delta=0.001)
        self.assertAlmostEqual(sets.levels(bands, "reference", "band_rising_7k_dbc_hz")["share"], 0.089, delta=0.001)
        self.assertAlmostEqual(sets.levels(bands, "reference", "band_falling_7k_dbc_hz")["share"], 0.072, delta=0.001)
        # The mean of the edges at the row's band: the three sets' levels and shares, and their sums record by record.
        for kind, (level, error), share in (("pair", (-151.85, 1.11), 0.294), ("leads", (-150.79, 0.78), 0.376),
                                            ("reference", (-156.11, 1.48), 0.110)):
            found = sets.levels(bands, kind, "band_fundamental_7k_dbc_hz")
            self.assertAlmostEqual(found["group"][0], level, delta=0.005, msg=kind)
            self.assertAlmostEqual(found["group"][1], error, delta=0.005, msg=kind)
            self.assertAlmostEqual(found["share"], share, delta=0.001, msg=kind)
            self.assertAlmostEqual(found["every"][0], -146.53, delta=0.005)
        self.assertAlmostEqual(found["every"][1], 0.54, delta=0.005)
        mean, error = mean_error(difference("7k", "fundamental"))
        close(mean_error(difference("7k", "fundamental")), (-1.27, 0.83), 0.005)
        close((min(difference("7k", "fundamental")), max(difference("7k", "fundamental"))), (-4.52, 2.89), 0.005)
        # From 20 to 60 kHz the sum stands under the every-source records in all eight; from 200 kHz the sets add in power to the
        # stage's own group records and to what the chain's set leaves of the every-source records.
        close(mean_error(difference("20k", "fundamental")), (-2.87, 0.43), 0.005)
        self.assertTrue(all(x < 0.0 for x in difference("20k", "fundamental")))
        for band, (pooled, stage_group, beyond) in (("200k", (-156.35, -156.51, -156.03)), ("600k", (-158.43, -158.35, -158.02))):
            added = sets.added(bands, band)
            self.assertEqual(added["realizations"], list(range(1, 9)))
            self.assertAlmostEqual(added["power_sum_db"], pooled, delta=0.005, msg=band)
            self.assertAlmostEqual(added["stage_group"][0], stage_group, delta=0.005, msg=band)
            self.assertAlmostEqual(added["every_beyond_chain_db"], beyond, delta=0.005, msg=band)
            self.assertAlmostEqual(added["sum_over_every_db"], added["power_sum_db"] - added["every"][0], delta=1e-9, msg=band)
        self.assertAlmostEqual(sets.added(bands, "7k")["power_sum_db"], -147.61, delta=0.005)
        self.assertAlmostEqual(groups.remainder(-146.53, sets.added(bands, "7k")["power_sum_db"]), -153.11, delta=0.02)
        # The band from 60 to 200 kHz is the deck's line's, counted three times.
        self.assertAlmostEqual(mean_error(difference("60k", "fundamental"))[0], 2.80, delta=0.005)
        committed = sets.base.recorded(sets.EDGE)
        self.assertEqual({row["line_rising_hz"] for row in committed.values()}, {"67383"})
        # The measured scatter of a record's mean at the row's band, beside the 2.27 dB standard error within a record.
        for kind, (scatter, least, greatest) in (("pair", (3.13, -156.93, -147.39)), ("leads", (2.20, -153.05, -146.47)),
                                                 ("reference", (4.17, -164.60, -151.45))):
            found = sets.levels(bands, kind, "band_fundamental_7k_dbc_hz")["group_scatter_db"]
            self.assertAlmostEqual(found["sd_db"], scatter, delta=0.005, msg=kind)
            self.assertAlmostEqual(found["least_db"], least, delta=0.005, msg=kind)
            self.assertAlmostEqual(found["greatest_db"], greatest, delta=0.005, msg=kind)
        self.assertEqual({row["band_fundamental_7k_se_db"] for row in committed.values()}, {"2.27"})
        # The single bins scatter as single bins do and pool near the bands.
        for kind, (level, error) in (("pair", (-151.13, 1.70)), ("leads", (-149.53, 1.99)), ("reference", (-155.96, 1.54))):
            found = sets.levels(near, kind, "phase_10k_dbc_hz")
            self.assertAlmostEqual(found["group"][0], level, delta=0.005, msg=kind)
            self.assertAlmostEqual(found["group"][1], error, delta=0.005, msg=kind)
        self.assertAlmostEqual(found["every"][0], -144.49, delta=0.005)

    def test_the_section_states_the_sets_reading(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#51-" in p)
        self.assertTrue(overview.startswith("The pair's, the leads' and the reference's decks at `T/800` in eight realizations"), overview[:90])
        self.assertNotIn("(noise-qualification/README.md#50-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 51. "):record.index("\n## 52. ") if "\n## 52. " in record else None]
        for phrase in SECTION_51_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_51_PHRASES:
            self.assertTrue(phrase in overview, phrase)


SECTION_52_PHRASES: tuple[str, ...] = (
    "the three sets' edges and period jitter add in power to the stage's own records over eight realizations, their means stand +1.94 ± 1.03 dB over "
    "them at the row's band with a record's scatter of 2.9 dB, and the branch's record scatters 3.07 dB in the mean, the estimator's own",
    "one pool a kind with a worker per deck on the `sim` profile (809 to 1637 s a unit on a c7i.4xlarge and a c6i.4xlarge), all eighteen settled",
    "0.7545 ± 0.0010 ps of filtered period RMS (15.95 % of the every-source variance)",
    "the pair's, the leads' and the reference's power sum stands +0.68 ± 0.44, +0.85 ± 0.39 and +0.71 ± 0.38 dB in the rising edge, the falling edge "
    "and their half-distance at the row's band, within 0.15 dB from 200 kHz, and the period jitter in quadrature 0.7509 against 0.7545 ps (99.06 % of "
    "the variance)",
    "in the mean of the edges the sum stands +1.94 ± 1.03 dB over the stage's own records, record by record from -1.20 to +7.48 dB with a standard "
    "deviation of 2.91 dB and no correlation (0.28)",
    "The eighth realization's +7.48 dB is one record's: its pair's record reads -147.39 in the mean, 4.46 dB over the pair's eight",
    "-149.09 ± 1.09 dBc/Hz in the mean from 7 to 20 kHz with a standard deviation of 3.07 dB against the within-record standard error of 2.27 dB",
    "hold 90 to 109 % of the leads' power in each edge (0.5264 ± 0.0010 ps of 0.5898 ± 0.0012); the PMOS diode's 3 to 4 % (0.2660 ± 0.0007 ps)",
    "The cause of a record's departure in the mean is bounded at 2.9 dB and stays open; the mean of the edges is still off every computed path",
    "`noise-qualification/stage_eight.py`: `compose`, `read`, `collect`, `probe`, `offsets`, `edges` and `summary`, with `verify` holding the four "
    "tables to the sealed exports",
    "Both DUT rows remain `incomplete`",
)

SECTION_52_RECORD: tuple[str, ...] = (
    "**The stage's own records over eight.**",
    "**0.7545 ± 0.0010 ps, 15.95 % of the every-source records' variance**",
    "**In the mean of the edges, the row's quantity, the stage's eight records read -149.05 ± 0.96 dBc/Hz from 7 to 20 kHz**",
    "**The three sets' edges and period jitter add in power to the stage's own records over eight realizations, and their means do not resolve from "
    "addition in power at the row's band.**",
    "**In the mean of the edges the sum stands +1.94 ± 1.03 dB over the stage's own records from 7 to 20 kHz**",
    "**record by record from -1.20 to +7.48 dB with a standard deviation of 2.91 dB and a correlation of 0.28**",
    "**The period jitter adds in quadrature: 0.7509 ± 0.0013 ps against the stage's own 0.7545 ± 0.0010, 99.06 % of its variance**",
    "**What the eighth realization shows of the scatter.**",
    "**The scatter of the NMOS bias branch's record is the estimator's own.**",
    "**-149.09 ± 1.09 dBc/Hz in the mean of the edges from 7 to 20 kHz, standard deviation 3.07 dB, from -153.42 to -143.41**",
    "**Section 50's two records, 4.13 dB apart in the mean, are one draw of it.**",
    "**The leads' two sets add in power to the leads' records over eight.**",
    "**-0.11 ± 0.21, +0.17 ± 0.18 and +0.03 ± 0.16 dB in the rising edge, the falling edge and their half-distance from 7 to 20 kHz**",
    "**In the mean of the edges the sum stands +1.41 ± 0.59 dB over the leads' records at the row's band**",
    "**The period jitter adds in quadrature to 0.5898 ± 0.0010 ps against the leads' 0.5898 ± 0.0012, 99.99 % of its variance.**",
    "**Section 51's item 1 is answered in its size and open in its cause.**",
    "**The scatter of the NMOS bias branch alone is 3.07 dB in the mean over eight, the estimator's own**",
    "**The row's quantity is still read through a mean that no set holds.**",
    "**The three pools ran on the `sim` profile, one worker a deck.**",
    "`eight-stage` | `klt-sim-8032669e1b35` | `sim` | c7i.4xlarge | 6 | 20:12:19 | 1651",
    "`eight-pdiode` | `klt-sim-0e6c316e99ca` | `sim` | c6i.4xlarge | 6 | 20:14:48 | 1016",
    "`dgrp_t800_stage_r03` | stage | 26 | `67d1f86585068a88` | 1623.7",
    "`dld_t800_nmirror_r08` | nmirror | 4 | `24513df317963f69` | 816.0",
    "`dld_t800_pdiode_r05` | pdiode | 2 | `532054854a2b6a29` | 989.3",
    "Both DUT rows remain `incomplete`",
)


class StageEight(unittest.TestCase):
    """The stage's own deck and the NMOS bias branch's at ``T/800`` in six more realizations: section 47's ``stage``
    deck and section 50's two sets at realizations 3 to 8 of section 29's ``split-800`` decks, each deck the
    every-source record's twin in what it carries, the three sets' power sum read record by record beside the
    stage's own records, the leads' two sets' beside the leads' records, and the scatter of the branch's record
    (noise record section 52)."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("stage_eight", directory / "stage_eight.py")
            cls.sets = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.sets)

    def source_lines(self, text: str) -> dict[str, str]:
        return {line.split()[0]: line for line in text.splitlines()
                if line[:2] in ("Bw", "Bf", "Bn") and (" I = " in line or " V = " in line)}

    def test_the_kinds_are_sections_47_and_50_s_decks_at_six_more_realizations(self):
        sets = self.sets
        self.assertEqual((sets.KINDS, sets.STEPS, sets.EIGHT, sets.REALIZATIONS, sets.COMPANIONS),
                         (("stage", "nmirror", "pdiode"), 800, (1, 2, 3, 4, 5, 6, 7, 8), (3, 4, 5, 6, 7, 8),
                          ("every", "chain", "stage", "leads")))
        self.assertEqual((sets.THREE, sets.TWO), (("pair", "leads", "reference"), ("nmirror", "pdiode")))
        self.assertEqual(sets.REALIZATIONS, tuple(r for r in sets.more.EIGHT if r not in sets.groups.REALIZATIONS))
        self.assertEqual(sets.SETS, {"stage": sets.groups.groups()["stage"], "nmirror": ("mnm", "mnbd"), "pdiode": ("mpbd",)})
        self.assertEqual(sorted([name for kind in sets.more.KINDS for name in sets.more.SETS[kind]] + list(sets.stage.SETS["enable"])),
                         sorted(sets.SETS["stage"]))
        self.assertEqual(sorted(name for kind in sets.TWO for name in sets.SETS[kind]), sorted(sets.leads.SETS["leads"]))
        self.assertEqual(sets.unit("stage", 3), "dgrp_t800_stage_r03")
        self.assertEqual(sets.unit("nmirror", 8), "dld_t800_nmirror_r08")
        self.assertEqual(sets.unit("pdiode", 5), "dld_t800_pdiode_r05")
        self.assertEqual(sets.kind_of("dld_t800_pdiode_r03"), "pdiode")
        self.assertEqual(sets.companion_unit("every", 4), "dsplit_t800_r04")
        self.assertEqual(sets.companion_unit("chain", 2), "dgrp_t800_chain_r02")
        self.assertEqual(sets.companion_unit("stage", 7), "dgrp_t800_stage_r07")
        self.assertEqual(sets.companion_unit("leads", 1), "dbn_t800_leads_r01")
        with self.assertRaisesRegex(ValueError, "unknown companion"):
            sets.companion_unit("bias", 1)
        with self.assertRaisesRegex(ValueError, "unknown companion"):
            sets.twins_of({}, "stage", "bias")

    def test_the_decks_are_section_29_s_split_800_decks_with_the_other_sources_out(self):
        sets, dense, groups, pool = self.sets, self.sets.dense, self.sets.groups, self.sets.pool
        self.assertEqual((sets.PROFILE, dense.BUILD.with_name("eight")), ("sim", sets.BUILD))
        # A kind's deck at realizations 1 and 2 is its section's own, card for card.
        for r in (1, 2):
            self.assertEqual(sets.base.seeded_pair.deck(**dict(dense.unit_options()[dense.split_unit(800, r)], only=sets.SETS["stage"], crystal=False)),
                             groups.deck(groups.unit("stage", r)), ("stage", r))
            for kind in sets.TWO:
                self.assertEqual(sets.base.seeded_pair.deck(**dict(dense.unit_options()[dense.split_unit(800, r)], only=sets.SETS[kind], crystal=False)),
                                 pool.deck(pool.unit(kind, r)), (kind, r))
        recorded = {"stage": ("67d1f86585068a88", "85acd394bb13027c", "9a70ef6e940e04d7", "c455a9886985d874", "374028beafa531f7", "a57973c8ee9a8604"),
                    "nmirror": ("f69d0b260350aaa8", "05eab9f1f61fe986", "c36282a4fd4d1f1f", "8a0a80117dbd0c1b", "351a5b9b84b91516", "24513df317963f69"),
                    "pdiode": ("7a94ed9748fc8f72", "7533fb41b39cb2d2", "532054854a2b6a29", "82dfefd6efe3375a", "3dc1f36232533b9a", "d272c09efccb9841")}
        sources = {"stage": 26, "nmirror": 4, "pdiode": 2}
        for kind in sets.KINDS:
            for r in sets.REALIZATIONS:
                every = self.source_lines(dense.deck(dense.split_unit(800, r)))
                options = sets.unit_options()[sets.unit(kind, r)]
                twin = dense.unit_options()[dense.split_unit(800, r)]
                self.assertEqual({k: v for k, v in options.items() if k not in ("only", "crystal")},
                                 {k: v for k, v in twin.items() if k != "dense"} | {"dense": True})
                self.assertEqual(tuple(options["only"]), sets.SETS[kind])
                self.assertFalse(options["crystal"])
                text = sets.deck(sets.unit(kind, r))
                header = next(line for line in text.splitlines() if line.startswith("* dut="))
                self.assertIn(f"source_shift={r * noise.REALIZATION_STRIDE} ", header)
                self.assertIn(f"source_only={','.join(sets.SETS[kind])} ", header)
                self.assertIn(" held_streams=dense ", header)
                self.assertTrue(header.endswith("sources=devices"))
                self.assertIn(" nt=None ", header)
                found = self.source_lines(text)
                self.assertEqual(len(found), sources[kind], (kind, r))
                self.assertEqual(sum(name.startswith("Bw") for name in found), len(sets.SETS[kind]))
                # Every card the kind renders is the every-source deck's own, and no other.
                self.assertTrue(all(every.get(name) == line for name, line in found.items()), kind)
                self.assertNotIn("Bnrm", text)
                self.assertIn("Rm n2 xout 20.0", text.splitlines())
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[kind][r - 3], (kind, r))
        self.assertEqual(sets.JOBS, {f"eight-{kind}": tuple(sets.unit(kind, r) for r in range(3, 9)) for kind in sets.KINDS})
        self.assertEqual(set(sets.TIMEOUT_S), set(sets.KINDS))
        # Every deck's timeout and the reserve fit the ``sim`` profile's whole-job ceiling, the request's bound.
        self.assertLessEqual(max(sets.TIMEOUT_S.values()) + noise.KLT_RESERVE_S, sets.base.JOB_S)
        self.assertLessEqual(sets.base.JOB_S, noise.KLT_PROFILE_JOB_S[sets.PROFILE])
        self.assertEqual(tuple(sets.UNITS), tuple(sets.unit(kind, r) for kind in sets.KINDS for r in range(3, 9)))
        self.assertEqual(len(sets.UNITS), 18)

    def test_a_kind_is_read_beside_its_companions_and_the_sums_record_by_record(self):
        sets, groups, pool, leads, more = self.sets, self.sets.groups, self.sets.pool, self.sets.leads, self.sets.more
        key = "band_fundamental_x_dbc_hz"
        rms = {"pair": "0.3300", "leads": "0.5900", "reference": "0.3300"}
        rows = {}

        def close(actual: tuple, expected: tuple, msg: object = None) -> None:
            for found, wanted in zip(actual, expected):
                self.assertAlmostEqual(found, wanted, delta=1e-9, msg=msg)
            self.assertEqual(len(actual), len(expected))
        for r in range(1, 9):
            rows[sets.dense.split_unit(800, r)] = {"filtered_rms_ps": "1.8888", "settled": "True", key: "-147.00"}
            # The leads' set is section 49's record, the companion of section 50's two sets.
            self.assertEqual(leads.unit("leads", r), more.unit("leads", r))
            for kind, level in (("pair", -152.0 + r), ("leads", -150.79), ("reference", -156.0 - 0.5 * r)):
                rows[more.unit(kind, r)] = {"filtered_rms_ps": rms[kind], "settled": "True", key: f"{level:.2f}"}
            rows[groups.unit("stage", r)] = {"filtered_rms_ps": "0.7558", "settled": "True", key: "-150.00"}
            rows[groups.unit("chain", r)] = {"filtered_rms_ps": "1.7100", "settled": "True", key: "-151.28"}
            rows[pool.unit("nmirror", r)] = {"filtered_rms_ps": "0.5250", "settled": "True", key: f"{-151.0 - 0.5 * r:.2f}"}
            rows[pool.unit("pdiode", r)] = {"filtered_rms_ps": "0.2670", "settled": "True", key: "-165.28"}
        self.assertEqual(sets.set_of(rows, "stage"), {r: rows[groups.unit("stage", r)] for r in range(1, 9)})
        self.assertEqual(sets.twins_of(rows, "stage", "chain"), {r: rows[groups.unit("chain", r)] for r in range(1, 9)})
        found = sets.levels(rows, "stage", key, "every")
        self.assertEqual((found["records"], found["group"][0], found["group"][1], found["every"][0]), (8, -150.0, 0.0, -147.0))
        self.assertAlmostEqual(found["share"], 10 ** (-0.3))
        self.assertAlmostEqual(found["remainder_db"], groups.remainder(-147.0, -150.0))
        self.assertEqual((found["twins"]["change_db"], found["companion_scatter_db"]["sd_db"]), (-3.0, 0.0))
        chain = sets.levels(rows, "stage", key, "chain")
        self.assertEqual((chain["records"], chain["group"][0], chain["chain"][0]), (8, -150.0, -151.28))
        self.assertAlmostEqual(chain["share"], 10 ** 0.128)
        self.assertEqual(chain["remainder_db"], -math.inf)
        self.assertAlmostEqual(chain["twins"]["change_db"], 1.28)
        self.assertEqual((chain["group_scatter_db"]["sd_db"], chain["companion_scatter_db"]["sd_db"]), (0.0, 0.0))
        # A companion that did not run at a realization is left out of the twins, not substituted.
        del rows[groups.unit("chain", 4)]
        self.assertEqual(sets.twins_of(rows, "stage", "chain"), {r: rows[groups.unit("chain", r)] for r in range(1, 9) if r != 4})
        self.assertEqual(sets.levels(rows, "stage", key, "chain")["records"], 7)
        self.assertEqual(sets.levels({}, "stage", key), {"records": 0})
        jitter = sets.jitter(rows, "stage", "every")
        self.assertEqual((jitter["group"]["rms_ps"], jitter["every"]["rms_ps"]), (0.7558, 1.8888))
        self.assertAlmostEqual(jitter["share"], (0.7558 / 1.8888) ** 2)
        self.assertAlmostEqual(jitter["remainder_ps"], math.sqrt(1.8888 ** 2 - 0.7558 ** 2))
        self.assertAlmostEqual(jitter["floor_db"]["group"], 10 * math.log10(math.pi ** 2 * sets.CARRIER * (0.7558e-12) ** 2))
        self.assertIsNone(sets.jitter({sets.unit("stage", 1): {"status": "timeout"}}, "stage"))
        self.assertIsNone(sets.jitter({}, "stage", "stage"))
        self.assertIsNone(sets.jitter({sets.unit("stage", 1): {"filtered_rms_ps": "0.7"}}, "stage", "chain"))
        # The three sets' power sum beside the stage's own record at each of the eight realizations.
        sums = [10 * math.log10(10 ** ((-152.0 + r) / 10) + 10 ** (-15.079) + 10 ** ((-156.0 - 0.5 * r) / 10)) for r in range(1, 9)]
        added = sets.summed(rows, sets.THREE, key, "stage")
        self.assertEqual(added["realizations"], list(range(1, 9)))
        close(added["sum"], more.plant.power_mean(sums))
        close(added["stage"], (-150.0, 0.0))
        mean = sum(sums) / 8 + 150.0
        error = math.sqrt(sum((s + 150.0 - mean) ** 2 for s in sums) / 7 / 8)
        self.assertAlmostEqual(added["twins"]["change_db"], mean)
        self.assertAlmostEqual(added["difference_db"], added["sum"][0] + 150.0)
        self.assertAlmostEqual(added["twins"]["change_error_db"], error)
        # A companion at one level in every record has no correlation with the sum.
        self.assertTrue(math.isnan(added["twins"]["correlation"]))
        close((added["least_db"], added["greatest_db"]), (min(sums) + 150.0, max(sums) + 150.0))
        self.assertAlmostEqual(added["sd_db"], error * math.sqrt(8))
        # A kind or a companion without a record at a realization leaves it out of the shared realizations.
        rows[groups.unit("stage", 5)] = {"status": "timeout"}
        self.assertEqual(sets.summed(rows, sets.THREE, key, "stage")["realizations"], [1, 2, 3, 4, 6, 7, 8])
        del rows[more.unit("pair", 3)]
        shared = [1, 2, 4, 6, 7, 8]
        self.assertEqual(sets.summed(rows, sets.THREE, key, "stage")["realizations"], shared)
        self.assertEqual(sets.shared(rows, sets.TWO, lambda r: leads.unit("leads", r)), list(range(1, 9)))
        self.assertEqual(sets.summed({}, sets.THREE, key, "stage"), {"realizations": []})
        self.assertEqual(sets.summed(rows, (), key, "stage"), {"realizations": []})
        # The period jitter of the three in quadrature beside the stage's own, record by record.
        quadrature = math.sqrt(0.33 ** 2 + 0.59 ** 2 + 0.33 ** 2)
        added = sets.in_quadrature(rows, sets.THREE, "stage")
        self.assertEqual(added["realizations"], shared)
        close((added["sum"]["rms_ps"], added["sum"]["standard_error_ps"], added["stage"]["rms_ps"]), (quadrature, 0.0, 0.7558))
        self.assertAlmostEqual(added["share"], quadrature ** 2 / 0.7558 ** 2)
        close((added["difference_ps"], added["difference_error_ps"]), (quadrature - 0.7558, 0.0))
        self.assertEqual((added["each"]["leads"]["rms_ps"], added["each"]["pair"]["records"]), (0.59, len(shared)))
        self.assertIsNone(sets.in_quadrature({}, sets.THREE, "stage"))
        # The leads' two sets beside the leads' records.
        two = [10 * math.log10(10 ** ((-151.0 - 0.5 * r) / 10) + 10 ** (-16.528)) for r in range(1, 9)]
        added = sets.summed(rows, sets.TWO, key, "leads")
        self.assertEqual(added["realizations"], list(range(1, 9)))
        close((added["sum"][0], added["leads"][0]), (more.plant.power_mean(two)[0], -150.79))
        self.assertAlmostEqual(added["twins"]["change_db"], sum(two) / 8 + 150.79)
        # The scatter of the branch's record beside the diode's.
        scatter = sets.branch_scatter(rows, key)
        values = [-151.0 - 0.5 * r for r in range(1, 9)]
        self.assertEqual(scatter["nmirror"]["records"], 8)
        self.assertEqual((scatter["nmirror"]["least_db"], scatter["nmirror"]["greatest_db"]), (-155.0, -151.5))
        self.assertAlmostEqual(scatter["nmirror"]["sd_db"], math.sqrt(sum((x + 153.25) ** 2 for x in values) / 7))
        self.assertEqual(sets.set_of(rows, "pair"), {r: rows[more.unit("pair", r)] for r in range(1, 9) if r != 3})
        close((scatter["nmirror"]["level"][0], scatter["nmirror"]["level"][1]), more.plant.power_mean(values))
        close((scatter["pdiode"]["sd_db"], scatter["pdiode"]["level"][0]), (0.0, -165.28))
        self.assertEqual(sets.branch_scatter({}, key), {"nmirror": {"records": 0}, "pdiode": {"records": 0}})
        self.assertAlmostEqual(sets.power_sum([-150.0, -150.0]), -150.0 + 10 * math.log10(2.0))
        with self.assertRaises(ValueError):
            sets.power_sum([])

    def sealed_run(self, root: Path, statuses: dict[str, str]) -> dict:
        """Sealed runs under ``root`` of job ``klt-sim-a``, each unit in its own pool's directory (``eight-<kind>``),
        its units of the given statuses."""
        report = {}
        for job in dict.fromkeys(f"eight-{self.sets.kind_of(name)}" for name in statuses):
            decks, run = root / job / "decks", root / job / "run"
            decks.mkdir(parents=True)
            units = []
            for name, status in statuses.items():
                if f"eight-{self.sets.kind_of(name)}" != job:
                    continue
                (decks / f"{name}.spice").write_text(name)
                udir = run / name
                udir.mkdir(parents=True)
                digests = {}
                for file in (*noise._UNIT_STREAMS, "jit.txt"):
                    (udir / file).write_text(f"{name} {file}")
                    digests[file] = noise._sha256(udir / file)
                passed = status == "pass"
                units.append({"id": name, "status": status, "deck": f"{name}.spice", "outputs": ["jit.txt"],
                              "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                              "manifest": {"version": noise._MANIFEST_VERSION,
                                           "outputs": {"jit.txt": digests["jit.txt"]} if passed else {},
                                           "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
            report = {"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}
            (run / noise.KLT_SEALED_REPORT).write_text(json.dumps(report))
        return report

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.sets, "BUILD", Path(directory)):
            self.sealed_run(Path(directory), {self.sets.unit("pdiode", 3): "timeout"})
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                self.sets.read("eight-pdiode", "klt-sim-b")

    def test_collection_keeps_failed_runs_and_fills_missing_tables_once(self):
        sets, root = self.sets, None
        passed, failed = sets.unit("nmirror", 3), sets.unit("nmirror", 4)

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, {passed: "pass", failed: "timeout"})
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(sets, BUILD=root, **paths), patch.object(sets.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                sets.collect()
                self.assertEqual({k: r["status"] for k, r in sets.base.recorded(paths["RECORD"]).items()}, {passed: "pass", failed: "timeout"})
                complete = {key: path.read_text() for key, path in paths.items()}
                for key in ("STATES", "OFFSET", "EDGE"):
                    self.assertEqual(list(sets.base.recorded(paths[key])), [passed])
                    paths[key].unlink()
                sets.collect()
                sets.collect()
                self.assertEqual({key: path.read_text() for key, path in paths.items()}, complete)
                # A waveform with no sealed report is no record.
                (root / "eight-nmirror" / "run" / noise.KLT_SEALED_REPORT).unlink()
                self.assertEqual(sets.collected(), [])
                self.assertEqual(sets.waveforms(sets.exports(sets.collected())), [])

    def test_verification_holds_each_table_to_exactly_the_sealed_units(self):
        sets = self.sets
        statuses = {name: "pass" for name in sets.UNITS}
        failed = sets.unit("stage", 4)
        statuses[failed] = "timeout"

        def table(function, tasks, fields, workers):
            print(",".join(fields))
            for task in tasks:
                name = task[0] if isinstance(task, tuple) else task.parent.name
                row = {"unit": name}
                if "status" in fields:
                    row.update(status=task[1]["status"], jit_sha256=task[1]["files"].get("jit.txt", "")[:16])
                print(",".join(row.get(field, "") for field in fields))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.sealed_run(root, statuses)
            paths = {key: root / f"{key}.csv" for key in ("RECORD", "STATES", "OFFSET", "EDGE")}
            with patch.multiple(sets, BUILD=root, **paths), patch.object(sets.base, "table", table), \
                    patch("sys.stdout", io.StringIO()):
                sets.collect()
                sets.verify()
                for key, path in paths.items():
                    complete = path.read_text()
                    header, first, *rest = complete.splitlines()
                    name = first.split(",")[0]
                    outside = "dgrp_t800_stage_r01" + first[len(name):]
                    for lines, message in (([header, first, first, *rest], f"repeated rows of {name}"),
                                           ([header, first, *rest, outside], "outside these pools: dgrp_t800_stage_r01"),
                                           ([header, *rest], f"missing {name}")):
                        path.write_text("\n".join(lines) + "\n")
                        with self.assertRaisesRegex(SystemExit, message, msg=key):
                            sets.verify()
                        # The merge behind ``summary`` refuses the two that would displace an earlier record.
                        if key != "STATES" and "missing" not in message:
                            with self.assertRaisesRegex(SystemExit, message, msg=key):
                                sets.tables()
                    path.write_text(complete)
                # A waveform row of a unit that did not pass is no record.
                complete = paths["STATES"].read_text()
                paths["STATES"].write_text(complete + failed + "," * complete.splitlines()[0].count(",") + "\n")
                with self.assertRaisesRegex(SystemExit, f"not passed {failed}"):
                    sets.verify()

    def test_the_committed_tables_hold_the_sealed_exports(self):
        """``verify`` over the three recorded pools: every row of the four tables against its sealed export."""
        sets = self.sets
        if not sets.RECORD.is_file() or not all((sets.BUILD / job / "run" / noise.KLT_SEALED_REPORT).is_file() for job in sets.JOBS):
            self.skipTest("the fleet's sealed runs are not under this checkout's _build")
        with patch("sys.stdout", io.StringIO()):
            sets.verify(2)

    def test_the_committed_tables_state_the_reading(self):
        """The four committed tables read as section 52 states them: the stage's own records over eight beside the every-source records, the three sets'
        power sum beside the stage's own record at each realization, the leads' two sets beside the leads' records, the period jitter in quadrature and
        the scatter of the branch's and the diode's records."""
        sets, groups, edges = self.sets, self.sets.groups, self.sets.edges
        rows, near, bands = sets.tables()
        # The table holds the eighteen units in the order the pools were read: the branch's, the diode's, then the stage's.
        self.assertEqual(list(sets.base.recorded(sets.RECORD)), [name for kind in ("nmirror", "pdiode", "stage") for name in sets.JOBS[f"eight-{kind}"]])
        for name, row in sets.base.recorded(sets.RECORD).items():
            self.assertEqual((row["status"], row["settled"]), ("pass", "True"), name)
        self.assertEqual({kind: len(sets.set_of(rows, kind)) for kind in sets.KINDS}, {kind: 8 for kind in sets.KINDS})
        self.assertEqual({kind: len(sets.set_of(rows, kind)) for kind in sets.THREE}, {kind: 8 for kind in sets.THREE})

        def close(actual: tuple, expected: tuple, delta: float, msg: object = None) -> None:
            for found, wanted in zip(actual, expected):
                self.assertAlmostEqual(found, wanted, delta=delta, msg=msg)
            self.assertEqual(len(actual), len(expected))

        # The decks of the table: the stage's 26 sources ran 1613 to 1637 s, the branch's four 809 to 818 and the diode's two 986 to 1001.
        committed = sets.base.recorded(sets.RECORD)
        self.assertEqual((committed["dgrp_t800_stage_r03"]["deck_sha256"][:16], float(committed["dgrp_t800_stage_r03"]["unit_s"])), ("67d1f86585068a88", 1623.665))
        self.assertEqual((committed["dld_t800_nmirror_r08"]["deck_sha256"][:16], float(committed["dld_t800_nmirror_r08"]["unit_s"])), ("24513df317963f69", 815.962))
        self.assertEqual((committed["dld_t800_pdiode_r05"]["deck_sha256"][:16], float(committed["dld_t800_pdiode_r05"]["unit_s"])), ("532054854a2b6a29", 989.327))
        for kind, (least, greatest) in (("stage", (1613.356, 1637.057)), ("nmirror", (808.783, 817.745)), ("pdiode", (986.375, 1001.015))):
            walls = [float(committed[name]["unit_s"]) for name in sets.JOBS[f"eight-{kind}"]]
            self.assertEqual((min(walls), max(walls)), (least, greatest), kind)
        self.assertEqual((min(float(row["period_change_ppm"]) for row in committed.values()), max(float(row["period_change_ppm"]) for row in committed.values())),
                         (-0.372, 0.394))
        # The record's deck table is the committed rows': these eighteen, and sections 47 and 50's two of each kind before them.
        section = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text()
        table = section[section.index("| Unit | Kind | Sources | Deck (first 16) |"):]
        table = table[:table.index("\n\n")]
        earlier = {**sets.base.recorded(sets.groups.RECORD), **sets.base.recorded(sets.pool.RECORD), **committed}
        cells = [line.split("|")[1:-1] for line in table.splitlines()[2:]]
        self.assertEqual(len(cells), 24)
        for cell, (kind, r) in zip(cells, [(kind, r) for kind in sets.KINDS for r in range(1, 9)]):
            name, row = sets.unit(kind, r), earlier[sets.unit(kind, r)]
            self.assertEqual([c.strip() for c in cell[:4]], [f"`{name}`" + (" (section 47)" if kind == "stage" and r <= 2 else " (section 50)" if r <= 2 else ""),
                                                               kind, str({"stage": 26, "nmirror": 4, "pdiode": 2}[kind]), f"`{row['deck_sha256'][:16]}`"], (kind, r))
            self.assertEqual([c.strip() for c in cell[4:]], [f"{float(row['unit_s']):.1f}", "yes", f"{float(row['period_change_ppm']):+.3f}".replace("-", "−"),
                                                              row["swing_v"], row["irms_ma"], row["raw_rms_ps"], f"`{row['jit_sha256'][:16]}`"], (kind, r))
        # The line of section 33 is in every record, and every kind's steps are within 1.2 % of its twins'.
        edge_rows = sets.base.recorded(sets.EDGE)
        self.assertEqual({float(row["line_rising_hz"]) for row in edge_rows.values()} | {float(row["line_falling_hz"]) for row in edge_rows.values()}, {67383.0})
        for name, row in committed.items():
            every = float(sets.base.recorded(sets.dense.RECORD)[sets.companion_unit("every", int(name[-2:]))]["accepted"])
            self.assertLess(abs(float(row["accepted"]) / every - 1.0), 0.012, name)
        # The stage's own records over eight beside the every-source records.
        found = sets.levels(bands, "stage", "band_fundamental_7k_dbc_hz")
        close(found["group"], (-149.05, 0.96), 0.005)
        close(found["every"], (-146.53, 0.54), 0.005)
        self.assertAlmostEqual(found["share"], 0.560, delta=0.001)
        close((found["twins"]["change_db"], found["twins"]["change_error_db"]), (-3.20, 0.57), 0.005)
        close((found["group_scatter_db"]["sd_db"], found["group_scatter_db"]["least_db"], found["group_scatter_db"]["greatest_db"]), (2.72, -152.77, -144.03), 0.005)
        for band, key, level, error, share in (("7k", "rising", -133.43, 1.05, 0.917), ("7k", "falling", -131.96, 1.01, 0.955), ("7k", "duty", -132.73, 1.00, 0.953),
                                               ("20k", "fundamental", -150.37, 0.82, 0.500), ("60k", "fundamental", -147.49, 0.27, 0.695),
                                               ("200k", "fundamental", -156.68, 0.13, 0.223), ("600k", "fundamental", -158.57, 0.11, 0.155)):
            found = sets.levels(bands, "stage", f"band_{key}_{band}_dbc_hz")
            close(found["group"], (level, error), 0.005, (band, key))
            self.assertAlmostEqual(found["share"], share, delta=0.001, msg=(band, key))
        jitter = sets.jitter(rows, "stage")
        close((jitter["group"]["rms_ps"], jitter["group"]["standard_error_ps"], jitter["every"]["rms_ps"]), (0.7545, 0.0010, 1.8889), 0.00005)
        self.assertAlmostEqual(jitter["share"], 0.1595, delta=0.0005)
        close((jitter["floor_db"]["group"], jitter["floor_db"]["every"]), (-158.70, -150.73), 0.005)
        # The three sets' power sum beside the stage's own record at each of the eight realizations.
        added = sets.summed(bands, sets.THREE, "band_fundamental_7k_dbc_hz", "stage")
        self.assertEqual(added["realizations"], list(range(1, 9)))
        close(added["sum"], (-147.61, 0.73), 0.005)
        close(added["stage"], (-149.05, 0.96), 0.005)
        close((added["twins"]["change_db"], added["twins"]["change_error_db"], added["twins"]["correlation"]), (1.94, 1.03, 0.28), 0.005)
        close((added["sd_db"], added["least_db"], added["greatest_db"]), (2.91, -1.20, 7.48), 0.005)
        for band, key, change, error, least, greatest, correlation in (
                ("7k", "rising", 0.68, 0.44, -1.96, 2.02, 0.92), ("7k", "falling", 0.85, 0.39, -0.86, 3.00, 0.92), ("7k", "duty", 0.71, 0.38, -1.49, 2.17, 0.93),
                ("20k", "fundamental", 0.57, 0.30, -0.36, 2.00, 0.95), ("60k", "fundamental", 4.39, 0.15, 3.93, 5.18, 0.96),
                ("200k", "fundamental", 0.34, 0.15, -0.15, 0.83, 0.09), ("200k", "rising", 0.08, 0.12, -0.42, 0.73, 0.57),
                ("600k", "fundamental", 0.15, 0.09, -0.32, 0.45, 0.55), ("600k", "duty", 0.12, 0.09, -0.29, 0.45, 0.71)):
            added = sets.summed(bands, sets.THREE, f"band_{key}_{band}_dbc_hz", "stage")
            close((added["twins"]["change_db"], added["twins"]["change_error_db"], added["twins"]["correlation"]), (change, error, correlation), 0.005, (band, key))
            close((added["least_db"], added["greatest_db"]), (least, greatest), 0.005, (band, key))
        # Record by record: the eighth's +7.48 dB is its pair's record's mean, the greatest of the pair's eight.
        self.assertEqual([round(10 * math.log10(sum(10 ** (float(bands[sets.unit(kind, r)]["band_fundamental_7k_dbc_hz"]) / 10) for kind in sets.THREE))
                                 - float(bands[sets.unit("stage", r)]["band_fundamental_7k_dbc_hz"]), 2) for r in range(1, 9)],
                         [3.37, -0.41, -0.81, 2.4, 1.08, 3.58, -1.2, 7.48])
        self.assertEqual(max(range(1, 9), key=lambda r: float(bands[sets.unit("pair", r)]["band_fundamental_7k_dbc_hz"])), 8)
        self.assertEqual(float(bands[sets.unit("pair", 8)]["band_fundamental_7k_dbc_hz"]), -147.39)
        self.assertEqual(float(bands[sets.unit("pair", 8)]["band_falling_7k_dbc_hz"]), -136.93)
        self.assertEqual(float(bands[sets.unit("stage", 8)]["band_fundamental_7k_dbc_hz"]), -152.66)
        # The period jitter of the three in quadrature beside the stage's own.
        quadrature = sets.in_quadrature(rows, sets.THREE, "stage")
        self.assertEqual(quadrature["realizations"], list(range(1, 9)))
        close((quadrature["sum"]["rms_ps"], quadrature["sum"]["standard_error_ps"], quadrature["stage"]["rms_ps"]), (0.7509, 0.0013, 0.7545), 0.00005)
        self.assertAlmostEqual(quadrature["share"], 0.9906, delta=0.0005)
        close((quadrature["difference_ps"], quadrature["difference_error_ps"]), (-0.0036, 0.0009), 0.00005)
        # The branch's records beside the leads': the scatter of a record in the mean at the row's band.
        found = sets.levels(bands, "nmirror", "band_fundamental_7k_dbc_hz", "leads")
        close(found["group"], (-149.09, 1.09), 0.005)
        close(found["leads"], (-150.79, 0.78), 0.005)
        close((found["twins"]["change_db"], found["twins"]["change_error_db"]), (1.01, 0.56), 0.005)
        close((found["group_scatter_db"]["sd_db"], found["group_scatter_db"]["least_db"], found["group_scatter_db"]["greatest_db"]), (3.07, -153.42, -143.41), 0.005)
        for band, key, level, error, share in (("7k", "rising", -133.80, 1.18, 0.904), ("7k", "falling", -131.85, 1.25, 1.087), ("7k", "duty", -132.82, 1.23, 1.001),
                                               ("20k", "fundamental", -151.38, 0.97, 1.054), ("200k", "fundamental", -159.35, 0.21, 0.974)):
            found = sets.levels(bands, "nmirror", f"band_{key}_{band}_dbc_hz", "leads")
            close(found["group"], (level, error), 0.005, (band, key))
            self.assertAlmostEqual(found["share"], share, delta=0.001, msg=(band, key))
        scatter = sets.branch_scatter(bands, "band_fundamental_7k_dbc_hz")
        self.assertEqual({kind: found["records"] for kind, found in scatter.items()}, {"nmirror": 8, "pdiode": 8})
        close((scatter["nmirror"]["sd_db"], scatter["nmirror"]["least_db"], scatter["nmirror"]["greatest_db"], *scatter["nmirror"]["level"]),
              (3.07, -153.42, -143.41, -149.09, 1.09), 0.005)
        close((scatter["pdiode"]["sd_db"], scatter["pdiode"]["least_db"], scatter["pdiode"]["greatest_db"], *scatter["pdiode"]["level"]),
              (4.99, -168.94, -154.15, -160.78, 1.77), 0.005)
        # The two record levels that section 50 read 4.1 dB apart.
        close(tuple(float(bands[sets.unit("nmirror", r)]["band_fundamental_7k_dbc_hz"]) for r in (1, 2)), (-153.42, -149.29), 0.005)
        # The leads' two sets beside the leads' records, and their period jitter in quadrature.
        added = sets.summed(bands, sets.TWO, "band_fundamental_7k_dbc_hz", "leads")
        close((*added["sum"], *added["leads"]), (-148.81, 1.04, -150.79, 0.78), 0.005)
        close((added["twins"]["change_db"], added["twins"]["change_error_db"], added["twins"]["correlation"]), (1.41, 0.59, 0.83), 0.005)
        close((added["least_db"], added["greatest_db"]), (-0.62, 3.70), 0.005)
        for band, key, change, error, correlation in (("7k", "rising", -0.11, 0.21, 0.98), ("7k", "falling", 0.17, 0.18, 0.99), ("7k", "duty", 0.03, 0.16, 0.99),
                                                      ("20k", "fundamental", 0.09, 0.32, 0.96), ("200k", "fundamental", 0.31, 0.07, 0.92),
                                                      ("600k", "fundamental", -0.03, 0.03, 0.96)):
            added = sets.summed(bands, sets.TWO, f"band_{key}_{band}_dbc_hz", "leads")
            close((added["twins"]["change_db"], added["twins"]["change_error_db"], added["twins"]["correlation"]), (change, error, correlation), 0.005, (band, key))
        for kind, rms, error, share in (("nmirror", 0.5264, 0.0010, 0.7964), ("pdiode", 0.2660, 0.0007, 0.2035)):
            jitter = sets.jitter(rows, kind, "leads")
            close((jitter["group"]["rms_ps"], jitter["group"]["standard_error_ps"], jitter["leads"]["rms_ps"]), (rms, error, 0.5898), 0.00005, kind)
            self.assertAlmostEqual(jitter["share"], share, delta=0.0005, msg=kind)
        quadrature = sets.in_quadrature(rows, sets.TWO, "leads")
        close((quadrature["sum"]["rms_ps"], quadrature["sum"]["standard_error_ps"], quadrature["leads"]["rms_ps"], quadrature["leads"]["standard_error_ps"]),
              (0.5898, 0.0010, 0.5898, 0.0012), 0.00005)
        self.assertAlmostEqual(quadrature["share"], 0.9999, delta=0.0001)
        # The single bins scatter as single bins do and pool near the bands.
        for kind, level in (("stage", (-146.86, 1.71)), ("nmirror", (-147.82, 1.67)), ("pdiode", (-160.37, 1.93))):
            found = sets.levels(near, kind, "phase_10k_dbc_hz")
            close(found["group"], level, 0.005, kind)
        self.assertEqual({row["band_fundamental_7k_se_db"] for row in edge_rows.values()}, {"2.27"})

    def test_the_section_states_the_reading(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#52-" in p)
        self.assertTrue(overview.startswith("The stage's own deck and the NMOS bias branch's at `T/800` in six more realizations"), overview[:90])
        self.assertNotIn("(noise-qualification/README.md#51-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 52. "):record.index("\n## 53. ") if "\n## 53. " in record else None]
        for phrase in SECTION_52_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_52_PHRASES:
            self.assertTrue(phrase in overview, phrase)


class PortPath(unittest.TestCase):
    """The slow transfer of each instance's drain-source current to the two edges on section 35's deterministic
    deck (noise record section 53): the decks are the reference with one sinusoidal card across a port, the
    fitted sinusoid of each sequence is turned onto the injected current's axes, and the in-phase and
    quadrature parts predict each set's band levels beside its records."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("port_path", directory / "port_path.py")
            cls.ports = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.ports)

    def test_the_decks_are_section_35_s_deck_with_one_card_across_a_port(self):
        ports = self.ports
        self.assertEqual((ports.STEPS, ports.SHARE, ports.JOB, ports.PROFILE, ports.OFFSETS), (800, 0.1, "port", "sim", (10e3, 30e3)))
        self.assertEqual(ports.PAIR, ("mdp1", "mdp2", "mtail", "mlm", "mlr"))
        self.assertEqual(ports.NETWORK, ("mnm", "mnbd", "mpbd", "miref", "mref"))
        self.assertEqual(len(ports.DECKS), 17)
        self.assertEqual(sorted(ports.DECKS), sorted(ports.FREQUENCIES))
        self.assertEqual(ports.unit_id("mdp2", 10e3, 0.5), "port_t800_mdp2_10k_half")
        self.assertEqual(hashlib.sha256(ports.twin().encode()).hexdigest()[:16], "397a9daafe864bc6")
        recorded = {"port_t800_mdp1_10k": "4f474638d43195ca", "port_t800_mdp2_10k": "23f8378250f10db1",
                    "port_t800_mtail_10k": "35d2e850b75a1c46", "port_t800_mlm_10k": "50bee5cbf77885a9",
                    "port_t800_mlr_10k": "3c89f768a84bf9bc", "port_t800_mnm_10k": "a90102b1447c4188",
                    "port_t800_mnbd_10k": "afb80c22c59fd321", "port_t800_mpbd_10k": "976c63848baa502b",
                    "port_t800_miref_10k": "f1d525f1f879a862", "port_t800_mref_10k": "d384fa8fc8092b87",
                    "port_t800_mdp1_30k": "16d3e36551311e74", "port_t800_mdp2_30k": "b0b15456b8f97f1b",
                    "port_t800_mtail_30k": "9198b3fb48b858b0", "port_t800_mlm_30k": "05649f6937d278cc",
                    "port_t800_mlr_30k": "64c38c83856bbecb", "port_t800_mdp2_10k_half": "837d7e44f66cd96e",
                    "port_t800_mnm_10k_half": "8f87e085c4f620aa"}
        twin = ports.twin()
        for unit, (name, offset, scale) in ports.DECKS.items():
            text = ports.deck(unit)
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[unit], unit)
            drain, source = ports.ports()[name]
            self.assertEqual(ports.ports(), {name_: ports.driver.ports()[name_] for name_ in ports.INSTANCES})
            card = f"Idrive {drain} {source} SIN(0 {scale * ports.CURRENT_A[name]!r} {offset!r})"
            self.assertEqual(ports.card(unit), card)
            self.assertEqual(text.splitlines().count(card), 1, unit)
            # At the top level of the deck, where section 30 names the ports: after the subcircuit and before the control block.
            self.assertGreater(text.index(card), text.index(".ends pierce_osc_v1"))
            self.assertLess(text.index(card), text.index(".control"))
            self.assertIn(" nt=None ", text.splitlines()[1])
            # The card is the deck's whole difference from section 35's reference deck.
            self.assertEqual([line for line in text.splitlines() if line != card], twin.splitlines())
            self.assertEqual(ports.current(unit), scale * ports.driver.current(name))
        # At the pair's instances the current is a tenth of the drain current, at the network's the floor's share.
        self.assertAlmostEqual(ports.CURRENT_A["mdp2"], 0.1 * ports.driver.DRAIN_CURRENT_A["mdp2"], delta=1e-15)
        self.assertAlmostEqual(ports.CURRENT_A["mnm"], 0.1 * ports.driver.DRAIN_CURRENT_A["mnm"], delta=1e-15)
        self.assertLessEqual(ports.TIMEOUT_S + noise.KLT_RESERVE_S, ports.base.JOB_S)
        self.assertLessEqual(ports.base.JOB_S, noise.KLT_PROFILE_JOB_S[ports.PROFILE])

    def test_a_fitted_sinusoid_is_turned_onto_the_current_s_axes(self):
        ports = self.ports
        period, offset, t0, count = 41666.813893e-12, 10e3, 131.3e-6, 4000
        omega = 2.0 * math.pi * offset
        direct, shifted, base, slope = 37.5e-12, -4.3e-12, 1.0e-4, 2.0e-9
        times = [k * period for k in range(count)]
        values = [base + slope * k * period + direct * math.sin(omega * (t + t0)) + shifted * math.cos(omega * (t + t0))
                  for k, t in enumerate(times)]
        # The joint fit returns the whole sinusoid over 1.67 cycles; section 49's line-first fit leaves 7 per cent of it in the line.
        intercept, fitted_slope, cosine, sine = ports.fit(values, times, offset)
        self.assertAlmostEqual(intercept, base, delta=1e-15)
        self.assertAlmostEqual(fitted_slope, slope, delta=1e-15)
        absolute_cos, absolute_sin = ports.turn(cosine, sine, omega * (t0 + times[-1] / 2.0))
        self.assertAlmostEqual(absolute_sin, direct, delta=1e-15)
        self.assertAlmostEqual(absolute_cos, shifted, delta=1e-15)
        *_, line_first_cos, line_first_sin = ports.path.fit(values, times, offset)
        self.assertAlmostEqual(math.hypot(line_first_cos, line_first_sin) / math.hypot(direct, shifted), 0.9261, delta=0.0005)

    def test_frequency_modulation_moves_fixed_phase_crossings_with_the_predicted_sign(self):
        ports = self.ports
        offset, start, count = 10e3, 131.3e-6, 10_000
        k, ampere, carrier = -4.5079e5, 14.5404e-6, ports.CARRIER
        omega = 2.0 * math.pi * offset
        deviation_hz = k * ampere
        times = [cycle / carrier for cycle in range(count)]
        crossings = []
        for elapsed in times:
            nominal = start + elapsed
            crossing = nominal
            # Solve for a fixed phase on a clock whose instantaneous frequency
            # is carrier + deviation_hz * sin(omega*t).
            for _ in range(3):
                phase_error = carrier * (crossing - nominal) + deviation_hz * (1.0 - math.cos(omega * crossing)) / omega
                crossing -= phase_error / (carrier + deviation_hz * math.sin(omega * crossing))
            crossings.append(crossing - nominal)
        *_, cosine, sine = ports.fit(crossings, times, offset)
        shift, direct = ports.turn(cosine, sine, omega * (start + times[-1] / 2.0))
        predicted = ports.shift_ps(k, ampere, carrier, offset)
        self.assertLess(shift, 0.0)
        self.assertAlmostEqual(shift * 1e12, predicted, delta=1e-5)
        self.assertAlmostEqual(direct * 1e12, 0.0, delta=1e-5)
        self.assertAlmostEqual(ports.shift_ps(-k, ampere, carrier, offset), -predicted, delta=1e-9)
        self.assertAlmostEqual(ports.shift_ps(k, ampere, carrier, 3.0 * offset), predicted / 3.0, delta=1e-9)
        # The same path in section 30's units.
        for s in (1e-22, 3e-21):
            self.assertAlmostEqual(ports.level(1e-12 * predicted / ampere, s), ports.driver.phase_noise(k, s, offset), delta=1e-9)

    def test_a_record_is_read_in_its_direct_and_shift_parts(self):
        ports = self.ports
        count, offset, t0 = 4000, 10e3, 131.3e-6
        period, step = 41666.813893e-12, 41666.813893e-12 / 40
        omega = 2.0 * math.pi * offset
        # A clock of ``count`` periods at 40 samples a period, high from sample 10 to sample 30, whose two edges each
        # move by a direct part in phase with a sinusoid of the absolute time and a shift a quarter turn behind it.
        rising, falling, shift = 40e-12, -60e-12, 3e-12
        lines = []
        for n in range(count):
            rise_at, fall_at = t0 + n * period, t0 + (n + 0.5) * period
            rise = rising * math.sin(omega * rise_at) + shift * math.cos(omega * rise_at)
            fall = falling * math.sin(omega * fall_at) + shift * math.cos(omega * fall_at)
            top, bottom = 3.3 / (1.0 + 2.0 * rise / step), 3.3 / (1.0 - 2.0 * fall / step)
            for s in range(40):
                value = (top if s == 10 else 3.3) if 10 <= s < 30 else 0.0
                if s == 30:
                    value = bottom
                lines.append(f"{t0 + (n + s / 40) * period:17.9e} {value:18.9e}\n")
        with tempfile.TemporaryDirectory() as directory:
            record = Path(directory) / "jit.txt"
            record.write_text("".join(lines))
            found = ports.reading("port_t800_mdp2_10k", {"status": "pass", "directory": Path(directory), "files": {"jit.txt": "0" * 64},
                                                         "deck_sha256": "0" * 64, "duration_s": 1.0})
            self.assertEqual(found["periods"], str(len(ports.sequences(record)["duty"])))
            for key, expected in (("rising", rising), ("falling", falling), ("fundamental", (rising + falling) / 2.0), ("duty", (falling - rising) / 2.0)):
                self.assertAlmostEqual(float(found[f"inphase_{key}"]) * 1e-12, expected, delta=0.005e-12, msg=key)
            # The carrier's shift moves both edges together: 3 ps in each and in their mean, nothing in their half-distance,
            # but for the half a period between an edge's crossing and the time its modulation is set at (6.9e-4 of 60 ps)
            # and between the two edges' samples (6.5e-4 of the 50 ps of duty).
            for key, expected in (("rising", 3.0), ("falling", 3.0), ("fundamental", 3.0), ("duty", 0.0)):
                self.assertAlmostEqual(float(found[f"quadrature_{key}"]), expected, delta=0.05, msg=key)
            # Section 30's signed crossing-time prediction at the deck's current.
            self.assertAlmostEqual(float(found["k_shift_ps"]), ports.shift_ps(-4.5079e5, ports.current("port_t800_mdp2_10k"), ports.CARRIER, offset), delta=0.001)
            self.assertEqual((found["instance"], found["offset_hz"], found["port"]), ("mdp2", "10000", "xout x1.vtail"))

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        ports = self.ports
        with tempfile.TemporaryDirectory() as directory, patch.object(ports, "BUILD", Path(directory)):
            root = Path(directory)
            run, decks = root / ports.JOB / "run", root / ports.JOB / "decks"
            decks.mkdir(parents=True)
            name = "port_t800_mdp1_10k"
            (decks / f"{name}.spice").write_text(name)
            units = []
            for unit, status in ((name, "timeout"),):
                udir = run / unit
                udir.mkdir(parents=True)
                digests = {}
                for file in (*noise._UNIT_STREAMS, "jit.txt"):
                    (udir / file).write_text(f"{unit} {file}")
                    digests[file] = noise._sha256(udir / file)
                units.append({"id": unit, "status": status, "deck": f"{unit}.spice", "outputs": ["jit.txt"],
                              "deck_sha256": noise._sha256(decks / f"{unit}.spice"),
                              "manifest": {"version": noise._MANIFEST_VERSION, "outputs": {},
                                           "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}})
            (run / noise.KLT_SEALED_REPORT).write_text(json.dumps({"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}))
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                ports.read("klt-sim-b")
            with patch("builtins.print"):
                ports.read("klt-sim-a")

    def test_verify_requires_all_passing_sealed_units_before_comparing_rows(self):
        ports = self.ports
        archive = ports.base.recorded(ports.RECORD)
        missing = next(reversed(ports.DECKS))
        with tempfile.TemporaryDirectory() as directory, patch.object(ports, "BUILD", Path(directory)):
            run = ports.BUILD / ports.JOB / "run"
            decks = run.parent / "decks"
            decks.mkdir(parents=True)
            sealed = run / noise.KLT_SEALED_REPORT
            entries = []
            for name in ports.DECKS:
                deck = decks / f"{name}.spice"
                deck.write_text(name)
                unit_dir = run / name
                unit_dir.mkdir(parents=True)
                files = {}
                for filename in (*noise._UNIT_STREAMS, "jit.txt"):
                    output = unit_dir / filename
                    output.write_text(f"{name} {filename}")
                    files[filename] = noise._sha256(output)
                entries.append({"id": name, "status": "pass", "deck": deck.name, "outputs": ["jit.txt"],
                                "deck_sha256": noise._sha256(deck),
                                "manifest": {"version": noise._MANIFEST_VERSION, "outputs": {"jit.txt": files["jit.txt"]},
                                             "streams": {stream: files[stream] for stream in noise._UNIT_STREAMS}}})
            with patch.object(ports, "reading") as reading, patch("builtins.print") as announce:
                with self.assertRaisesRegex(SystemExit, f"no sealed result for .*{missing}"):
                    ports.verify()
                sealed.write_text(json.dumps({"units": entries[:-1]}))
                with self.assertRaisesRegex(SystemExit, f"no sealed result for {missing}"):
                    ports.verify()
                sealed.write_text(json.dumps({"units": [*entries[:-1], {**entries[-1], "status": "timeout"}]}))
                with self.assertRaisesRegex(SystemExit, f"sealed result did not pass: {missing} \\(timeout\\)"):
                    ports.verify()
                reading.assert_not_called()
                announce.assert_not_called()

                sealed.write_text(json.dumps({"units": entries}))
                reading.side_effect = lambda name, unit: {**archive[name], "unit_s": "0.1"}
                ports.verify()
                self.assertEqual(reading.call_count, len(ports.DECKS))
                announce.assert_called_once_with(f"verified {len(ports.DECKS)} units against {ports.RECORD.name}")

                first = entries[0]["id"]
                (run / first / "jit.txt").write_text("changed output")
                with self.assertRaisesRegex(ValueError, "differs from the sealed manifest"):
                    ports.verify()

    def test_band_source_model_averages_linear_power_at_each_record_s_fft_bins(self):
        ports = self.ports
        carrier = 24e6
        name = "mdp2"
        with patch.object(ports.path, "injected", side_effect=lambda _, frequency: (2e-22, 1e-17 / frequency)) as injected:
            for band, first, last in ((ports.plant.BANDS[0], 5, 13), (ports.plant.BANDS[1], 14, 40)):
                injected.reset_mock()
                source_psd, phase_power = ports.band_sources((name,), band, (carrier,))
                frequencies = [index * carrier / 16384 for index in range(first, last + 1)]
                self.assertEqual([call.args for call in injected.call_args_list], [(name, frequency) for frequency in frequencies])
                expected_psd = sum(2e-22 + 1e-17 / frequency for frequency in frequencies) / len(frequencies)
                self.assertAlmostEqual(source_psd[name] / expected_psd, 1.0, places=13)
                self.assertAlmostEqual(phase_power[name] / (expected_psd * (2.0 * math.pi * carrier) ** 2 / 2.0),
                                       1.0, places=13)
            # A different carrier moves the bins and changes the time-to-phase scale.
            injected.reset_mock()
            band = ports.plant.BANDS[0]
            second_carrier = 20e6
            source_psd, phase_power = ports.band_sources((name,), band, (carrier, second_carrier))
            expected_means = []
            expected_phase = []
            for clock, indices in ((carrier, range(5, 14)), (second_carrier, range(6, 17))):
                powers = [2e-22 + 1e-17 / (index * clock / 16384) for index in indices]
                expected_means.append(sum(powers) / len(powers))
                expected_phase.append(expected_means[-1] * (2.0 * math.pi * clock) ** 2 / 2.0)
            self.assertAlmostEqual(source_psd[name] / (sum(expected_means) / 2.0), 1.0, places=13)
            self.assertAlmostEqual(phase_power[name] / (sum(expected_phase) / 2.0), 1.0, places=13)

    def test_the_committed_tables_predict_the_records(self):
        ports = self.ports
        held = base = ports.base.recorded(ports.RECORD)
        self.assertEqual(tuple(held), tuple(ports.DECKS))
        self.assertEqual({row["status"] for row in base.values()}, {"pass"})
        self.assertEqual(hashlib.sha256(ports.twin().encode()).hexdigest()[:16], "397a9daafe864bc6")
        # The reference's two instances read alike, as the bench has their ports at vref within 1.0 dB of 1:1.
        for key in ports.SEQUENCES:
            self.assertAlmostEqual(float(base["port_t800_miref_10k"][f"inphase_{key}"]), float(base["port_t800_mref_10k"][f"inphase_{key}"]), delta=0.03, msg=key)
        close = lambda a, b, delta=0.01, msg="": [self.assertAlmostEqual(x, y, delta=delta, msg=msg) for x, y in zip(a, b)]
        # The pair's direct parts in the mean at 10 kHz, in ps, and their quadrature parts beside section 30's K.
        close([float(base[f"port_t800_{name}_10k"]["inphase_fundamental"]) for name in ports.PAIR], [16.245, -59.679, 37.167, 34.893, -40.972], 0.002)
        close([float(base[f"port_t800_{name}_10k"]["quadrature_fundamental"]) for name in ports.PAIR], [8.459, -9.214, 0.097, 8.504, -9.194], 0.002)
        close([float(base[f"port_t800_{name}_10k"]["k_shift_ps"]) for name in ports.PAIR], [-0.313, -4.347, 2.203, 3.055, -2.067], 0.002)
        close([float(base[f"port_t800_{name}_10k"]["inphase_rising"]) for name in ("mnm", "mnbd", "mpbd", "miref", "mref")], [-299.208, 197.706, -305.381, 306.972, 306.961], 0.002)
        close([float(base[f"port_t800_{name}_10k"]["inphase_falling"]) for name in ("mnm", "mnbd", "mpbd", "miref", "mref")], [321.058, -277.553, 323.657, -324.829, -324.849], 0.002)
        # The slow transfer is flat in the offset: the mean's whole amplitude from 10 to 30 kHz, the quadrature part falling to half.
        for name, whole, quadrature in (("mdp1", 1.23, 0.55), ("mdp2", 1.07, 0.48), ("mtail", 0.96, None), ("mlm", 1.11, 0.52), ("mlr", 1.11, 0.52)):
            a, b = base[f"port_t800_{name}_10k"], base[f"port_t800_{name}_30k"]
            self.assertAlmostEqual(float(b["amplitude_fundamental"]) / float(a["amplitude_fundamental"]), whole, delta=0.005, msg=name)
            if quadrature is not None:
                self.assertAlmostEqual(float(b["quadrature_fundamental"]) / float(a["quadrature_fundamental"]), quadrature, delta=0.01, msg=name)
        # The response is the current's: the half-current decks read half.
        for name, low, high in (("mdp2", 0.4959, 0.5003), ("mnm", 0.4948, 0.4993)):
            full, half = base[f"port_t800_{name}_10k"], base[f"port_t800_{name}_10k_half"]
            for key in ports.SEQUENCES:
                ratio = float(half[f"amplitude_{key}"]) / float(full[f"amplitude_{key}"])
                self.assertTrue(low <= ratio <= high, (name, key, ratio))
                self.assertAlmostEqual(float(half[f"phase_{key}"]), float(full[f"phase_{key}"]), delta=0.003, msg=(name, key))
        # The transfer of each instance is its deck's in-phase amplitude over its current, and the two fleets' mlr decks read alike.
        self.assertAlmostEqual(ports.direct("miref", 10e3, "rising"), float(base["port_t800_miref_10k"]["inphase_rising"]) * 1e-12 / ports.current("port_t800_miref_10k"), delta=1e-20)
        self.assertIsNone(ports.direct("mnm", 30e3, "rising"))
        with LEVELS.open() as handle:
            table = list(csv.DictReader(handle))
        self.assertEqual(ports.levels(), table)
        mine = {(row["set"], row["band"]): row for row in table}
        self.assertEqual(tuple(mine), (("pair", "7k"), ("pair", "20k"), ("reference", "7k"), ("nmirror", "7k"),
                                      ("leads", "7k"), ("bias", "7k"), ("stage", "7k")))
        for set_name, band, predicted, record, error in (
            ("pair", "7k", -152.95, -151.85, 1.11), ("pair", "20k", -156.26, -155.59, 0.53),
            ("reference", "7k", -173.39, -156.11, 1.48), ("nmirror", "7k", -151.18, -149.09, 1.09),
            ("leads", "7k", -151.17, -150.79, 0.78), ("bias", "7k", -151.14, -151.02, 1.16),
            ("stage", "7k", -148.94, -149.05, 0.96),
        ):
            row = mine[(set_name, band)]
            close([float(row["fundamental_direct_dbc_hz"]), float(row["fundamental_record_dbc_hz"]), float(row["fundamental_record_se"])],
                  [predicted, record, error], 0.005, (set_name, band))
        for (set_name, band), row in mine.items():
            for key in ("rising", "falling"):
                residual = float(row[f"{key}_direct_dbc_hz"]) - float(row[f"{key}_record_dbc_hz"])
                self.assertTrue(0.29 <= residual <= 2.52, (set_name, band, key, residual))
        # The records the predictions are held against are the tables of sections 48 to 52.
        close(ports.records("pair", "7k")["fundamental"], (-151.85, 1.11), 0.005)
        close(ports.records("stage", "7k")["fundamental"], (-149.05, 0.96), 0.005)
        close(ports.records("bias", "7k")["fundamental"], (-151.02, 1.16), 0.005)
        nmirror = ports.record_rows(ports.eight.tables()[2], "nmirror")
        self.assertEqual([row["unit"] for row in nmirror], [ports.eight.unit("nmirror", r) for r in range(1, 9)])
        close(ports.records("nmirror", "7k")["fundamental"], (-149.09, 1.09), 0.005)

    def test_the_section_states_the_reading(self):
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#53-" in p)
        self.assertTrue(overview.startswith("The slow transfer of each instance's port current to the two edges on the switching trajectory"), overview[:90])
        self.assertNotIn("(noise-qualification/README.md#52-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 53. "):record.index("\n## 54. ") if "\n## 54. " in record else None]
        for phrase in SECTION_53_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_53_PHRASES:
            self.assertTrue(phrase in overview, phrase)


class WhitePath(unittest.TestCase):
    """The harmonics of the impulse sensitivity on section 35's deterministic deck (noise record section 54):
    the decks are the reference with one sinusoidal card beside the carrier's first or second harmonic in a
    port, each record's four sequences are fitted at the offset and their amplitudes over the current are the
    harmonics' transfers, with which the decks' thermal PSDs predict every set's band levels beside its records
    together with section 53's direct path."""

    @classmethod
    def setUpClass(cls):
        directory = Path(noise.__file__).resolve().parents[1] / "noise-qualification"
        with patch.object(sys, "path", [str(directory), *sys.path]):
            spec = importlib.util.spec_from_file_location("white_path", directory / "white_path.py")
            cls.white = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.white)

    def test_the_decks_are_section_35_s_deck_with_one_card_beside_a_harmonic(self):
        white = self.white
        self.assertEqual((white.STEPS, white.OFFSET, white.HARMONICS, white.JOBS, white.PROFILE, white.F0),
                         (800, 30e3, (1, 2), {1: "white1", 2: "white2"}, "sim", 23_999_915.0))
        self.assertEqual((white.PAIR, white.NETWORK, white.HALF),
                         (("mdp1", "mdp2", "mtail", "mlm", "mlr"), ("mnm", "mnbd", "mpbd", "miref", "mref"), ("mdp2",)))
        self.assertEqual(len(white.DECKS), 21)
        self.assertEqual(white.unit_id("mdp2", 1, 0.5), "port_t800_mdp2_f1p30k_half")
        self.assertEqual(white.unit_id("mref", 2), "port_t800_mref_f2p30k")
        self.assertEqual(sorted(white.DECKS), sorted(white.JOB_OF))
        self.assertEqual(sum(white.JOB_OF[unit] == "white1" for unit in white.DECKS), 11)
        self.assertEqual(sum(white.JOB_OF[unit] == "white2" for unit in white.DECKS), 10)
        self.assertEqual(hashlib.sha256(white.port.twin().encode()).hexdigest()[:16], "397a9daafe864bc6")
        recorded = {"port_t800_mdp1_f1p30k": "81fe08f325f0cabb", "port_t800_mdp2_f1p30k": "3eda3db3d13cd647",
                    "port_t800_mtail_f1p30k": "51e4a03580bf6555", "port_t800_mlm_f1p30k": "052d72f5bb832331",
                    "port_t800_mlr_f1p30k": "ff0feb4496fcb84c", "port_t800_mnm_f1p30k": "d044f0755b5d9371",
                    "port_t800_mnbd_f1p30k": "a4acd021beb7c23e", "port_t800_mpbd_f1p30k": "82025b00346ff071",
                    "port_t800_miref_f1p30k": "4414d4162bcb1f9a", "port_t800_mref_f1p30k": "7c1c870eefb36ce7",
                    "port_t800_mdp2_f1p30k_half": "0a24e2b97b6a36d2",
                    "port_t800_mdp1_f2p30k": "2b6917bcb4fcdf95", "port_t800_mdp2_f2p30k": "218caaf75494698c",
                    "port_t800_mtail_f2p30k": "91d69e84c7d23663", "port_t800_mlm_f2p30k": "32e241f37efc5853",
                    "port_t800_mlr_f2p30k": "cc9c482c2a3f8318", "port_t800_mnm_f2p30k": "600a8ebfd3cf5030",
                    "port_t800_mnbd_f2p30k": "587fddb87342b3a6", "port_t800_mpbd_f2p30k": "467df90b7ed9263a",
                    "port_t800_miref_f2p30k": "310fa75b60e3f568", "port_t800_mref_f2p30k": "6be3ab647f9ea64a"}
        twin = white.port.twin()
        for unit, (name, harmonic, scale) in white.DECKS.items():
            text = white.deck(unit)
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest()[:16], recorded[unit], unit)
            drain, source = white.port.ports()[name]
            frequency = harmonic * white.F0 + white.OFFSET
            self.assertEqual(white.frequency(unit), frequency)
            card = f"Idrive {drain} {source} SIN(0 {scale * white.CURRENT_A[name]!r} {frequency!r})"
            self.assertEqual(white.card(unit), card)
            self.assertEqual(text.splitlines().count(card), 1, unit)
            # At the top level of the deck, where section 30 names the ports: after the subcircuit and before the control block.
            self.assertGreater(text.index(card), text.index(".ends pierce_osc_v1"))
            self.assertLess(text.index(card), text.index(".control"))
            self.assertIn(" nt=None ", text.splitlines()[1])
            # The card is the deck's whole difference from section 35's reference deck, and the slow decks' twin too.
            self.assertEqual([line for line in text.splitlines() if line != card], twin.splitlines())
            self.assertEqual(white.current(unit), scale * white.driver.current(name) if hasattr(white, "driver") else scale * white.port.driver.current(name))
        # The sinusoid sits 30 kHz above the carrier's first or second harmonic, at the reference deck's own carrier.
        self.assertAlmostEqual(white.frequency("port_t800_mdp2_f1p30k"), 1.0 / 41666.813893e-12 + 30e3, delta=2.0)
        self.assertEqual(white.frequency("port_t800_mref_f2p30k"), 2 * 23_999_915.0 + 30e3)
        self.assertLessEqual(white.TIMEOUT_S + noise.KLT_RESERVE_S, white.base.JOB_S)
        self.assertLessEqual(white.base.JOB_S, noise.KLT_PROFILE_JOB_S[white.PROFILE])
        # The direct path's drive: 10 kHz in the lowest band and for the network above it, the pair's 30 kHz decks above it.
        self.assertEqual([[white.drive(band, name) for band in white.BAND_TAGS] for name in ("mdp1", "mnm")],
                         [[10e3, 30e3, 30e3, 30e3, 30e3], [10e3] * 5])
        self.assertEqual((white.drives("7k", white.INSTANCES), white.drives("600k", white.PAIR), white.drives("600k", white.INSTANCES)),
                         ("10000", "30000", "30000/10000"))

    def test_a_record_is_read_in_its_harmonic_transfer(self):
        white = self.white
        count, offset, t0 = 4000, 30e3, 131.3e-6
        period, step = 41666.813893e-12, 41666.813893e-12 / 40
        omega = 2.0 * math.pi * offset
        # A clock of ``count`` periods at 40 samples a period, high from sample 10 to sample 30, whose two edges each carry a
        # modulation at the offset with an amplitude and a phase of their own, set at the period grid's index.
        planted = {"rising": (60.0e-12, 0.7), "falling": (-20.0e-12, -1.9)}
        lines = []
        for n in range(count):
            rise, fall = (amp * math.cos(omega * n * period + psi) for amp, psi in planted.values())
            top, bottom = 3.3 / (1.0 + 2.0 * rise / step), 3.3 / (1.0 - 2.0 * fall / step)
            for s in range(40):
                value = (top if s == 10 else 3.3) if 10 <= s < 30 else 0.0
                if s == 30:
                    value = bottom
                lines.append(f"{t0 + (n + s / 40) * period:17.9e} {value:18.9e}\n")
        with tempfile.TemporaryDirectory() as directory:
            record = Path(directory) / "jit.txt"
            record.write_text("".join(lines))
            unit = "port_t800_mdp2_f1p30k"
            found = white.reading(unit, {"status": "pass", "directory": Path(directory), "files": {"jit.txt": "0" * 64},
                                         "deck_sha256": "0" * 64, "duration_s": 1.0})
            self.assertEqual((found["instance"], found["harmonic"], found["offset_hz"], found["frequency_hz"], found["port"]),
                             ("mdp2", "1", "30000", "24029915.0", "xout x1.vtail"))
            self.assertEqual(found["periods"], str(len(white.port.sequences(record)["duty"])))
            mid = (count - 1) * period / 2.0
            rising_, falling_ = (amp * cmath.exp(1j * psi) for amp, psi in planted.values())
            for key, expected in (("rising", rising_), ("falling", falling_), ("fundamental", (rising_ + falling_) / 2.0),
                                  ("duty", (falling_ - rising_) / 2.0)):
                amplitude = float(found[f"amplitude_{key}"])
                self.assertAlmostEqual(amplitude, 1e12 * abs(expected), delta=0.005, msg=key)
                # The transfer is the amplitude over the sinusoid's current.
                self.assertAlmostEqual(float(found[f"transfer_{key}"]), amplitude * 1e-12 / white.current(unit), delta=1e-12, msg=key)
                # The fitted phase is minus the planted one, in the frame of the window's middle.
                self.assertAlmostEqual(float(found[f"phase_{key}"]), math.atan2(-expected.imag * math.cos(omega * mid) - expected.real * math.sin(omega * mid),
                                                                               expected.real * math.cos(omega * mid) - expected.imag * math.sin(omega * mid)),
                                       delta=0.01, msg=key)
            with self.assertRaisesRegex(ValueError, "did not pass"):
                white.reading(unit, {"status": "timeout", "directory": Path(directory), "files": {"jit.txt": "0" * 64},
                                     "deck_sha256": "0" * 64})

    def test_the_harmonic_path_counts_each_harmonic_s_two_sidebands(self):
        white = self.white
        names = ("mdp2", "mnm")
        scale = (2.0 * math.pi * white.CARRIER) ** 2 / 2.0
        with patch.object(white, "harmonic_psd", side_effect=lambda name, harmonic: {"mdp2": 1e-22, "mnm": 4e-24}[name] * harmonic) as psd:
            with patch.object(white, "transfer", side_effect=lambda name, harmonic, key: {"mdp2": 3e-6, "mnm": 5e-5}[name] / harmonic):
                power, drawn = white.harmonic_power(names, "fundamental", 1)
                self.assertEqual([call.args for call in psd.call_args_list], [("mdp2", 1), ("mnm", 1)])
                # Twice each transfer's square times its PSD, the two sidebands as one, in the row's units.
                expected = 2.0 * ((3e-6) ** 2 * 1e-22 + (5e-5) ** 2 * 4e-24)
                self.assertAlmostEqual(power / (expected * scale), 1.0, places=12)
                self.assertEqual(drawn, 1.04e-22)
                second, _ = white.harmonic_power(names, "fundamental", 2)
                self.assertAlmostEqual(second / power, 0.5, places=12)
        # The harmonic path takes the thermal PSD at the harmonic and nothing of the 1/f noise at the offset.
        thermal, flicker = white.harmonic_psd("mdp2", 1), None
        device = {d["name"]: d for d in json.loads((white.base.HERE / "switching-sources.json").read_text())["devices"]}["mdp2"]
        self.assertTrue(1.0 <= thermal / device["thermal_psd"] < 1.02, thermal / device["thermal_psd"])
        # A band's prediction: the direct path of section 53 and the harmonic path summed in power, beside the record.
        row_level = -150.0
        with patch.object(white.port, "direct", side_effect=lambda name, offset, key: 1e-6 if name == "mdp2" else 2e-6), \
                patch.object(white, "SETS", {"pair": ("mdp2", "mnm"), "bias": ("mnm",)}), \
                patch.object(white.port, "band_sources", return_value=({"mdp2": 1e-22, "mnm": 4e-24}, {"mdp2": 1e-22 * scale, "mnm": 4e-24 * scale})), \
                patch.object(white, "record_rows", return_value=[{"carrier_hz": "23999915.2"}]), \
                patch.object(white, "record_levels", return_value={key: (row_level, 0.5) for key in white.SEQUENCES}), \
                patch.object(white, "harmonic_psd", side_effect=lambda name, harmonic: {"mdp2": 1e-22, "mnm": 4e-24}[name]), \
                patch.object(white, "transfer", side_effect=lambda name, harmonic, key: {"mdp2": 3e-6, "mnm": 5e-5}[name] / harmonic):
            rows = white.levels()
            self.assertEqual([(row["set"], row["band"]) for row in rows],
                             [(set_name, tag) for set_name in ("pair", "bias") for tag in white.BAND_TAGS])
            row = rows[2]
            direct = (1e-6) ** 2 * 1e-22 * scale + (2e-6) ** 2 * 4e-24 * scale
            harmonic = sum(2.0 * ((3e-6 / h) ** 2 * 1e-22 + (5e-5 / h) ** 2 * 4e-24) * scale for h in (1, 2))
            for key in white.SEQUENCES:
                self.assertAlmostEqual(float(row[f"{key}_direct_dbc_hz"]), 10.0 * math.log10(direct), places=2)
                self.assertAlmostEqual(float(row[f"{key}_harmonic_dbc_hz"]), 10.0 * math.log10(harmonic), places=2)
                self.assertAlmostEqual(float(row[f"{key}_sum_dbc_hz"]), 10.0 * math.log10(direct + harmonic), places=2)
                # The power-mean transfer over the two harmonics' PSDs at the carrier.
                self.assertAlmostEqual(float(row[f"{key}_harmonic_s_per_a"]), math.sqrt(harmonic / (2.08e-22 * scale)), delta=1e-11)
                self.assertAlmostEqual(float(row[f"{key}_record_over_sum"]), row_level - float(row[f"{key}_sum_dbc_hz"]), delta=0.006)
            self.assertEqual(row["drive_hz"], "30000/10000")
            self.assertEqual(rows[0]["drive_hz"], "10000")
            # A set whose second-harmonic decks have not run has no row.
            with patch.object(white, "transfer", return_value=None):
                self.assertEqual(white.levels(), [])

    def test_a_sealed_run_is_read_only_under_its_own_job_id(self):
        white = self.white
        with tempfile.TemporaryDirectory() as directory, patch.object(white, "BUILD", Path(directory)):
            run, decks = Path(directory) / "white1" / "run", Path(directory) / "white1" / "decks"
            decks.mkdir(parents=True)
            name = "port_t800_mdp1_f1p30k"
            (decks / f"{name}.spice").write_text(name)
            udir = run / name
            udir.mkdir(parents=True)
            digests = {}
            for file in (*noise._UNIT_STREAMS, "jit.txt"):
                (udir / file).write_text(f"{name} {file}")
                digests[file] = noise._sha256(udir / file)
            units = [{"id": name, "status": "timeout", "deck": f"{name}.spice", "outputs": ["jit.txt"],
                      "deck_sha256": noise._sha256(decks / f"{name}.spice"),
                      "manifest": {"version": noise._MANIFEST_VERSION, "outputs": {},
                                   "streams": {f: digests[f] for f in noise._UNIT_STREAMS}}}]
            (run / noise.KLT_SEALED_REPORT).write_text(json.dumps({"units": units, "environment": {"remote": {"job_id": "klt-sim-a"}}}))
            with self.assertRaisesRegex(ValueError, "klt-sim-a, not of klt-sim-b"):
                white.read("white1", "klt-sim-b")
            with patch("builtins.print") as printed:
                white.read("white1", "klt-sim-a")
                printed.assert_called_once()
                self.assertEqual(json.loads(printed.call_args.args[0]), {"unit": name, "status": "timeout", "error": None})
            # The second harmonic's pool is another run: it holds nothing until its own job is attached.
            self.assertEqual([name for name, _ in white.collected()], [name for name in white.DECKS if white.JOB_OF[name] == "white1"])
            with patch.object(white.noise, "klt_sim", return_value={"units": units, "environment": {}}) as attach, patch("builtins.print"):
                with self.assertRaisesRegex(ValueError, "holds the run of job None, not of klt-sim-a"):
                    white.read("white2", "klt-sim-a")
                attach.assert_called_once()
            with self.assertRaisesRegex(ValueError, "no unit 'port_t800_mdp1_f1p10k'; expected"):
                white.probe("port_t800_mdp1_f1p10k")

    def test_verify_requires_all_passing_sealed_units_before_comparing_rows(self):
        white = self.white
        archive = white.base.recorded(white.RECORD)
        missing = next(reversed(white.DECKS))
        with tempfile.TemporaryDirectory() as directory, patch.object(white, "BUILD", Path(directory)):
            root = white.BUILD
            sealed, entries = {}, []
            for job in white.JOBS.values():
                (root / job / "decks").mkdir(parents=True)
                sealed[job] = root / job / "run" / noise.KLT_SEALED_REPORT
            for name in white.DECKS:
                run = root / white.JOB_OF[name] / "run"
                deck = run.parent / "decks" / f"{name}.spice"
                deck.write_text(name)
                unit_dir = run / name
                unit_dir.mkdir(parents=True)
                files = {}
                for filename in (*noise._UNIT_STREAMS, "jit.txt"):
                    output = unit_dir / filename
                    output.write_text(f"{name} {filename}")
                    files[filename] = noise._sha256(output)
                entries.append({"id": name, "status": "pass", "deck": deck.name, "outputs": ["jit.txt"],
                                "deck_sha256": noise._sha256(deck),
                                "manifest": {"version": noise._MANIFEST_VERSION, "outputs": {"jit.txt": files["jit.txt"]},
                                             "streams": {stream: files[stream] for stream in noise._UNIT_STREAMS}}})

            def seal(exclude=(), as_timeout=()):
                for job in sealed:
                    sealed[job].write_text(json.dumps({"units": [{**e, "status": "timeout"} if e["id"] in as_timeout else e
                                                                 for e in entries if white.JOB_OF[e["id"]] == job and e["id"] not in exclude]}))

            # The committed table holds every deck, all passed.
            self.assertEqual(set(archive), set(white.DECKS))
            self.assertEqual({row["status"] for row in archive.values()}, {"pass"})
            with patch.object(white, "reading") as reading, patch("builtins.print") as announce:
                seal(exclude=(missing,))
                with self.assertRaisesRegex(SystemExit, f"no sealed result for {missing}"):
                    white.verify()
                seal(as_timeout=(missing,))
                with self.assertRaisesRegex(SystemExit, f"sealed result did not pass: {missing} \\(timeout\\)"):
                    white.verify()
                reading.assert_not_called()
                announce.assert_not_called()

                seal()
                reading.side_effect = lambda name, unit: {**archive[name], "unit_s": "0.1"}
                white.verify()
                self.assertEqual(reading.call_count, len(white.DECKS))
                announce.assert_called_once_with(f"verified {len(white.DECKS)} units against {white.RECORD.name}")

                first = entries[0]["id"]
                (root / white.JOB_OF[first] / "run" / first / "jit.txt").write_text("changed output")
                with self.assertRaisesRegex(ValueError, "differs from the sealed manifest"):
                    white.verify()

    def test_the_committed_tables_predict_the_records(self):
        white = self.white
        base = white.base.recorded(white.RECORD)
        self.assertEqual(set(base), set(white.DECKS))
        self.assertEqual({row["status"] for row in base.values()}, {"pass"})
        self.assertEqual(hashlib.sha256(white.port.twin().encode()).hexdigest()[:16], "397a9daafe864bc6")
        close = lambda a, b, delta=0.01, msg="": [self.assertAlmostEqual(x, y, delta=delta, msg=msg) for x, y in zip(a, b)]
        row = lambda unit, field: float(base[unit][field])
        f1, f2 = (lambda name, harmonic=harmonic: white.unit_id(name, harmonic) for harmonic in (1, 2))
        # The reference's two instances read alike at both harmonics.
        for unit in (f1, f2):
            for key in white.SEQUENCES:
                self.assertAlmostEqual(row(unit("miref"), f"amplitude_{key}"), row(unit("mref"), f"amplitude_{key}"), delta=0.03, msg=key)
        # The mean's transfers beside the carrier are the drains at XOUT's, beside the second harmonic the mirror's side's and the tail's, in ps.
        close([row(f1(name), "amplitude_fundamental") for name in white.PAIR], [3.950, 44.879, 33.119, 20.207, 29.332], 0.002)
        close([row(f2(name), "amplitude_fundamental") for name in white.PAIR], [31.056, 4.014, 33.372, 16.552, 13.242], 0.002)
        close([row(f1(name), "amplitude_rising") for name in ("mtail", "mdp1", "mnbd")], [125.522, 91.695, 118.376], 0.002)
        close([row(f1(name), "amplitude_falling") for name in ("mtail", "mdp1", "mnbd")], [187.015, 83.803, 162.370], 0.002)
        self.assertAlmostEqual(row(f2("mdp1"), "amplitude_fundamental") / row(f1("mdp1"), "amplitude_fundamental"), 7.863, delta=0.005)
        self.assertAlmostEqual(row(f2("mdp2"), "amplitude_fundamental") / row(f1("mdp2"), "amplitude_fundamental"), 0.089, delta=0.001)
        # The response is the current's: the half-current deck reads half, in phase.
        full, half = base[f1("mdp2")], base[white.unit_id("mdp2", 1, 0.5)]
        for key, ratio in zip(white.SEQUENCES, (0.4973, 0.4989, 0.4995, 0.4986)):
            self.assertAlmostEqual(row(white.unit_id("mdp2", 1, 0.5), f"amplitude_{key}") / row(f1("mdp2"), f"amplitude_{key}"), ratio, delta=0.0001, msg=key)
            self.assertAlmostEqual(float(half[f"phase_{key}"]) - float(full[f"phase_{key}"]), 0.0, delta=0.0015, msg=key)
        # Every deck is the reference's: its period within 0.6 ppm and its half-distance within 4.7 ps of the reference's.
        for unit in white.DECKS:
            self.assertAlmostEqual(row(unit, "period_ps") / 41666.813893, 1.0, delta=7e-7, msg=unit)
            self.assertAlmostEqual(row(unit, "duty_mean_ps"), 13736.41, delta=4.7, msg=unit)
            self.assertLessEqual(row(unit, "duty_se_ps"), 1.11, msg=unit)
        # The transfer is the amplitude over the current.
        for name in white.INSTANCES:
            for harmonic in white.HARMONICS:
                for key in white.SEQUENCES:
                    self.assertAlmostEqual(white.transfer(name, harmonic, key), row(white.unit_id(name, harmonic), f"transfer_{key}"), delta=1e-17)
        self.assertIsNone(white.transfer("mdp2", 3, "rising"))
        with WHITE_LEVELS.open() as handle:
            table = list(csv.DictReader(handle))
        self.assertEqual(white.levels(), table)
        mine = {(r["set"], r["band"]): r for r in table}
        self.assertEqual(len(mine), len(white.SETS) * len(white.BAND_TAGS))
        for set_name, band, direct, harmonic, together, record, error in (
            ("pair", "7k", -152.95, -165.43, -152.72, -151.85, 1.11), ("pair", "20k", -156.26, -165.43, -155.77, -155.59, 0.53),
            ("pair", "200k", -163.05, -165.43, -161.07, -160.11, 0.18), ("pair", "600k", -164.62, -165.43, -162.00, -161.26, 0.07),
            ("stage", "7k", -148.94, -163.99, -148.81, -149.05, 0.96), ("stage", "200k", -160.75, -163.99, -159.06, -156.68, 0.13),
            ("stage", "600k", -163.03, -163.99, -160.47, -158.57, 0.11), ("bias", "600k", -168.16, -169.48, -165.76, -161.69, 0.11),
            ("reference", "600k", -184.54, -183.27, -180.85, -171.63, 0.12),
        ):
            r = mine[(set_name, band)]
            close([float(r["fundamental_direct_dbc_hz"]), float(r["fundamental_harmonic_dbc_hz"]), float(r["fundamental_sum_dbc_hz"]),
                   float(r["fundamental_record_dbc_hz"]), float(r["fundamental_record_se"])], [direct, harmonic, together, record, error], 0.005, (set_name, band))
            self.assertAlmostEqual(float(r["fundamental_record_over_sum"]), record - together, delta=0.006, msg=(set_name, band))
        # In the mean at the white bands the harmonic path is the direct path's own size for the pair and the stage,
        # and together they stand 0.74 to 2.38 dB under the records where the direct path alone stood 2.94 to 4.46 dB under them.
        for set_name, share in (("pair", (0.365, 0.455)), ("stage", (0.315, 0.455))):
            for band in ("200k", "600k"):
                r = mine[(set_name, band)]
                under = 10.0 ** ((float(r["fundamental_harmonic_dbc_hz"]) - float(r["fundamental_direct_dbc_hz"])) / 10.0)
                self.assertTrue(share[0] <= under / (1.0 + under) <= share[1], (set_name, band, under))
                self.assertTrue(0.74 <= float(r["fundamental_record_over_sum"]) <= 2.38, (set_name, band))
                self.assertTrue(2.935 <= float(r["fundamental_record_dbc_hz"]) - float(r["fundamental_direct_dbc_hz"]) <= 4.465, (set_name, band))
        # In the edges the harmonic path stands 5.0 to 8.6 dB under the pair's records and 9.3 to 13.9 dB under the stage's from 200 kHz.
        for set_name, low, high in (("pair", 5.0, 8.6), ("stage", 9.3, 13.9)):
            for band in ("200k", "600k"):
                for key in ("rising", "falling", "duty"):
                    r = mine[(set_name, band)]
                    under = float(r[f"{key}_record_dbc_hz"]) - float(r[f"{key}_harmonic_dbc_hz"])
                    self.assertTrue(low - 0.005 <= under <= high + 0.03, (set_name, band, key, under))
                    moved = abs(float(r[f"{key}_record_over_sum"]) - (float(r[f"{key}_record_dbc_hz"]) - float(r[f"{key}_direct_dbc_hz"])))
                    self.assertLessEqual(moved, 1.81 if set_name == "pair" else 0.61, (set_name, band, key, moved))
                    if (set_name, band, key) not in (("stage", "200k", "falling"), ("stage", "200k", "duty")):
                        self.assertLessEqual(abs(float(r[f"{key}_record_over_sum"])), 0.505, (set_name, band, key))
                    else:
                        self.assertAlmostEqual(float(r[f"{key}_record_over_sum"]), {"falling": 0.99, "duty": 0.71}[key], delta=0.006)
        # The network's sets gain nothing in the mean: the records stand 3.57 to 4.43 dB over both paths at the white bands.
        for set_name in ("nmirror", "leads", "bias"):
            for band in ("200k", "600k"):
                r = mine[(set_name, band)]
                self.assertTrue(3.565 <= float(r["fundamental_record_over_sum"]) <= 4.435, (set_name, band))
                under = float(r["fundamental_direct_dbc_hz"]) - float(r["fundamental_harmonic_dbc_hz"])
                self.assertTrue(1.3 <= under <= 5.1, (set_name, band, under))
        # The harmonic path alone, by harmonic, in the mean of the stage.
        for harmonic, level in ((1, -165.07), (2, -170.56)):
            self.assertAlmostEqual(10.0 * math.log10(white.harmonic_power(white.INSTANCES, "fundamental", harmonic)[0]), level, delta=0.005)
        # The records the predictions are held against are the tables of sections 48 to 52.
        close(white.records("stage", "600k")["fundamental"], (-158.57, 0.11), 0.005)
        close(white.records("pair", "200k")["fundamental"], (-160.11, 0.18), 0.005)
        close(white.records("bias", "600k")["fundamental"], (-161.69, 0.11), 0.005)

    def test_the_section_states_the_reading(self):
        white = self.white
        text = (Path(noise.__file__).resolve().parents[1] / "README.md").read_text().replace("−", "-")
        paragraphs = text.split("\n\n")
        overview = next(p for p in paragraphs if "(noise-qualification/README.md#54-" in p)
        self.assertTrue(overview.startswith("The harmonics of the impulse sensitivity on the switching trajectory, read on section 35's deterministic deck"), overview[:90])
        self.assertNotIn("(noise-qualification/README.md#53-", overview)
        record = (Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "README.md").read_text().replace("−", "-")
        section = record[record.index("\n## 54. "):]
        self.assertNotIn("\n## 55. ", section)
        self.assertIn("This list replaces that of section 53.", section)
        for phrase in SECTION_54_RECORD:
            self.assertTrue(phrase in section, phrase)
        for phrase in SECTION_54_PHRASES:
            self.assertTrue(phrase in overview, phrase)


LEVELS = Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "port-levels-20261228.csv"
WHITE_LEVELS = Path(noise.__file__).resolve().parents[1] / "noise-qualification" / "white-levels-20261228.csv"

SECTION_53_PHRASES: tuple[str, ...] = (
    "All seventeen units passed on fleet job `klt-sim-7b2235208ced`.",
    "the five pair ports were also driven at 30 kHz",
    "the in-phase prediction differs from the pair, leads, bias network and stage means by 0.11–1.10 dB",
    "The NMOS bias branch gives -151.18 against -149.09 ± 1.09 dBc/Hz from its eight records.",
    "the DC model predicts -4.35 ps of crossing-time shift",
)

SECTION_53_RECORD: tuple[str, ...] = (
    "All ten ports were measured at 10 kHz and the five pair ports were also measured at 30 kHz.",
    "The transfer of each port is held fixed within each band at the drive shown.",
    "the pair prediction is -156.26 dBc/Hz against -155.59 ± 0.53",
    "leaving a 2.09 dB deficit.",
    "section 30's `K` predicts -4.35 ps for `mdp2`",
    "**Item 2 is partly resolved.**",
    "**Item 3 remains open.**",
    "Both DUT rows remain `incomplete` against the draft at `e51a57f`.",
    "[port-path-20261228.csv](port-path-20261228.csv)",
    "[port-levels-20261228.csv](port-levels-20261228.csv)",
    "`klt-sim-7b2235208ced`",
    "This list replaces that of section 52.",
)

SECTION_54_PHRASES: tuple[str, ...] = (
    "a current beside the carrier and beside its second harmonic moves the two edges of CLK_OUT directly, the response the current's",
    "all twenty-one passed",
    "`klt-sim-25518b566dd0` and `klt-sim-d9777ae62b7e`",
    "the harmonic path gives the pair's mean -165.43 dBc/Hz and the stage's -163.99",
    "the records 0.96 and 0.74 dB over the sum for the pair and 2.38 and 1.90 dB for the stage",
    "In the edges the harmonic path stands 5.0 to 8.6 dB under the pair's records and 9.3 to 13.9 dB under the stage's",
    "The transfers are read at 30 kHz alone and held at every band, the lower sidebands taken as the upper ones.",
)

SECTION_54_RECORD: tuple[str, ...] = (
    "All ten ports were measured beside the carrier and beside its second harmonic at 30 kHz, with `mdp2` at half its current beside the carrier.",
    "the harmonic path holds 37 to 45 % of the pair's predicted power at the white bands and 32 to 45 % of the stage's",
    "the lower sidebands (`n f_0` - Δf) are taken as the upper ones",
    "**Item 1 is answered in its size.**",
    "**The transfers are read at one offset and applied at every band.**",
    "Both DUT rows remain `incomplete` against the draft at `e51a57f`.",
    "[white-path-20261228.csv](white-path-20261228.csv)",
    "[white-levels-20261228.csv](white-levels-20261228.csv)",
    "This list replaces that of section 53.",
)


if __name__ == "__main__":
    unittest.main()
