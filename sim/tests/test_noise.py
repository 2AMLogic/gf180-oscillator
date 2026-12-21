"""Noise measurement flow (sim/harness/noise.py): the planted controls of the
pinned specification draft must come out at their known answers, and each row
check must reject the control it was designed to reject."""
import math
import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import _fixture as fx  # noqa: F401  (puts sim/ on sys.path)
from harness import dut, noise, spice


def _square_wave(f0: float, shifts: list[float], vdd: float, h: float) -> tuple[list[float], list[float]]:
    """Trapezoidal clock whose k-th rising edge is at ``k / f0 + shifts[k]``.
    The ramps are linear, so interpolating the half-supply crossing is exact.
    Edge shifts of +A and -A on alternate edges make the periods alternate by
    2A about the mean; A = 10 ps is the specification's planted record."""
    period = 1.0 / f0
    ramp = 0.4e-9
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


class PeriodJitterControls(unittest.TestCase):
    def measure(self, amplitude: float, count: int = 1001) -> dict:
        f0 = 24e6
        shifts = [amplitude / 2.0 * (1 if k % 2 == 0 else -1) for k in range(count + 2)]
        t, y = _square_wave(f0, shifts, 3.3, 0.1e-9)
        edges = noise.rising_crossings(t, y, 1.65, count)
        return noise.period_jitter(edges)

    def test_alternating_twenty_ps_record_fails(self):
        result = self.measure(20e-12)
        self.assertEqual(result["periods"], 1000)
        self.assertAlmostEqual(result["rms_ps"], 20.0, delta=0.5)
        self.assertEqual(noise.check_period_jitter(result["rms_ps"]), "fail")

    def test_two_ps_record_passes(self):
        result = self.measure(2e-12)
        self.assertAlmostEqual(result["rms_ps"], 2.0, delta=0.2)
        self.assertEqual(noise.check_period_jitter(result["rms_ps"]), "pass")

    def test_noiseless_record_is_incomplete(self):
        result = self.measure(0.0)
        self.assertLess(result["rms_ps"], noise.NOISELESS_PS)
        self.assertEqual(noise.check_period_jitter(result["rms_ps"]), "incomplete")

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
        self.assertEqual(noise.check_period_jitter(result["rms_ps"]), "fail")


class PhaseNoiseControls(unittest.TestCase):
    def test_planted_sphi_2e12_gives_minus_120_dbc_and_fails(self):
        t, y = _phased_clock(1e6, 2e-12, 46e-3, 3.3, seed=7)
        result = noise.phase_noise(t, y, 1.65)
        self.assertTrue(result["qualified"], result)
        self.assertGreaterEqual(result["spectra"], 30)
        self.assertEqual(result["bins"], 3)
        self.assertLessEqual(result["enbw_hz"], 1e3 + 1e-6)
        self.assertAlmostEqual(result["carrier_hz"], 1e6, delta=20.0)
        self.assertAlmostEqual(result["l_dbc_hz"], -120.0, delta=1.5)
        self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"]), "fail")

    def test_noiseless_clock_is_incomplete(self):
        t, y = _phased_clock(1e6, 0.0, 31e-3, 3.3, seed=7, noiseless=True)
        result = noise.phase_noise(t, y, 1.65)
        self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"]), "incomplete")

    def test_short_record_stays_incomplete(self):
        t, y = _phased_clock(1e6, 2e-12, 3e-3, 3.3, seed=7)
        result = noise.phase_noise(t, y, 1.65)
        self.assertFalse(result["qualified"])
        self.assertLess(result["spectra"], 20)
        self.assertEqual(noise.check_phase_noise(result["l_dbc_hz"], result["qualified"]), "incomplete")

    def test_passing_level_passes(self):
        self.assertEqual(noise.check_phase_noise(-135.0, True), "pass")
        self.assertEqual(noise.check_phase_noise(-125.0, True), "fail")
        self.assertEqual(noise.check_phase_noise(-135.0, False), "incomplete")

    def test_planted_phase_deck_amplitude(self):
        deck = noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 32e-3)
        na = math.sqrt(2e-12 / (2.0 * 4e-9))
        self.assertIn(f"TRNOISE({na!r} 4e-09 0 0)", deck)
        self.assertIn("sin(2*pi*24000000.0*time + V(nk))", deck)


class DutNoiseDeck(unittest.TestCase):
    def test_deck_holds_en_adds_noise_and_filter(self):
        deck = noise.dut_noise_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 1e-9, 1.3e-3)
        self.assertIn("VDD vdd 0 {vdd_val}", deck)
        self.assertIn("PWL(0 0 1e-08 {vdd_val} 0.0013 {vdd_val})", deck)
        self.assertIn("Cload clk 0 5e-14", deck)
        self.assertIn("Vnrm n2 nrm DC 0 TRNOISE(", deck)
        self.assertIn("Eclkf clkf 0 nf 0 1", deck)
        self.assertIn('.lib "' + dut.PDK_LIB + '/sm141064.ngspice" typical', deck)
        self.assertIn("wrdata clk.txt v(clk) v(clkf)", deck)
        self.assertNotIn("pss", deck)

    def test_device_noise_deck_loads_pinned_section(self):
        deck = noise.device_noise_deck("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0)
        self.assertIn("M1 d g 0 0 nfet_03v3 w=8e-05 l=5e-07", deck)
        self.assertIn("noise v(d) vd dec 4 1e2 1e7 1", deck)
        self.assertIn(".temp 25.0", deck)

    def test_relative_change(self):
        self.assertAlmostEqual(noise.relative_change(10.0, 9.6), 0.04)
        self.assertLess(noise.relative_change(10.0, 9.6), noise.CONVERGENCE)


if __name__ == "__main__":
    unittest.main()
