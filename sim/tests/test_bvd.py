"""Hermetic known-answer tests for the BVD fixture and the Pierce references.

No simulator, no PDK: the models in ``sim/harness/bvd.py`` are checked
against independently derived answers -- Kirchhoff's current law solved
numerically, the natural frequency re-substituted into the loop impedance,
and the textbook limits of the Vittoz closed forms. Tolerances are 1% where
the issue demands it; the fixture's validity domain is measured here too.

Run:  python3 -m unittest discover -s sim/tests -t sim/tests
"""

from __future__ import annotations

import math
import unittest

import _fixture as fx
from harness import bvd

TOL = 0.01


def nodal_port_impedance(stage: bvd.PierceStage, w: float) -> complex:
    """Independent 2x2 nodal solve of the stage at ``j*w`` with 1 A into XIN."""
    g_f = 0.0 if stage.r_f is None else 1.0 / stage.r_f
    g_o = 0.0 if stage.r_o is None else 1.0 / stage.r_o
    a11 = complex(g_f, w * stage.c_1)
    a12 = complex(-g_f)
    a21 = complex(stage.g_m - g_f)
    a22 = complex(g_f + g_o, w * stage.c_2)
    det = a11 * a22 - a12 * a21
    v1 = (a22 - a12 * (-1.0)) / det
    v2 = (a11 * (-1.0) - a21) / det
    return v1 - v2


class BvdModelTests(unittest.TestCase):
    def test_rejects_non_physical_values(self):
        for bad in (0.0, -1.0, math.inf, math.nan):
            with self.assertRaises(ValueError):
                bvd.Bvd(bad, 1e-3, 1e-12, 1e-11)
            with self.assertRaises(ValueError):
                bvd.PierceStage(bad, 1e-11, 1e-11)

    def test_resonance_impedances(self):
        z_s = fx.XTAL.impedance(1j * fx.W_S)
        z_p = fx.XTAL.impedance(1j * bvd.TAU * fx.XTAL.f_p)
        x_c0 = 1.0 / (bvd.TAU * fx.XTAL.f_p * fx.C_0)
        self.assertLess(abs(z_s.real - fx.R_M) / fx.R_M, TOL)
        self.assertLess(abs(abs(z_p) - x_c0 * x_c0 / fx.R_M) / (x_c0 * x_c0 / fx.R_M), TOL)
        self.assertLess(abs(z_p.imag + x_c0) / x_c0, TOL)

    def test_subckt_is_parameterised(self):
        text = fx.XTAL.subckt()
        self.assertIn("params: rm=25.0", text)
        self.assertIn(f"lm={fx.L_M!r}", text)
        with self.assertRaises(TypeError):
            bvd.Bvd(True, 1e-3, 1e-12, 1e-11)
        for card in (
            "Lm xin n1 {lm} ic={i0}",
            "Cm n1 n2 {cm}",
            "Rm n2 xout {rm}",
            "C0 xin xout {c0}",
        ):
            self.assertIn(card, text)
        self.assertNotIn("Rp", text)
        self.assertIn("Rp xin xout {rp}", fx.XTAL_PORT.subckt())


class PierceClosedFormTests(unittest.TestCase):
    def test_ideal_stage_is_the_vittoz_form(self):
        stage = bvd.PierceStage(3.0 * fx.GM_CRIT, fx.C_1, fx.C_2)
        for f in (0.9 * fx.F_S, fx.F_L, fx.XTAL.f_p, 2.0 * fx.F_S):
            w = bvd.TAU * f
            expected = -stage.g_m / (w * w * fx.C_1 * fx.C_2) - 1j / (w * fx.C_LOAD)
            self.assertLess(abs(stage.impedance(1j * w) - expected), 1e-9 * abs(expected))
            self.assertLess(abs(stage.r_neg(f) - stage.g_m / (w * w * fx.C_1 * fx.C_2)), 1e-9)
            self.assertLess(abs(stage.c_eff(f) - fx.C_LOAD) / fx.C_LOAD, 1e-12)
        self.assertLess(stage.impedance(1j * bvd.TAU * fx.F_L).real, 0.0)

    def test_closed_form_agrees_with_nodal_solve(self):
        stage = fx.stage_at(fx.NOMINAL, r_f=10.0 * fx.XTAL.r_m * 36, r_o=4e3)
        for f in (0.95 * fx.F_S, fx.F_L, 1.05 * fx.F_L):
            w = bvd.TAU * f
            self.assertLess(abs(stage.impedance(1j * w) - nodal_port_impedance(stage, w)), 1e-9)

    def test_feedback_and_output_resistance_reduce_negative_resistance(self):
        ideal = bvd.PierceStage(fx.NOMINAL * fx.GM_CRIT, fx.C_1, fx.C_2).r_neg(fx.F_L)
        loaded = fx.stage_at(fx.NOMINAL, r_f=1e5, r_o=1e5).r_neg(fx.F_L)
        self.assertGreater(loaded / ideal, 0.9)
        self.assertLess(loaded / ideal, 0.999)


class LoadedResonanceTests(unittest.TestCase):
    def test_closed_forms_hold_for_the_fixture(self):
        f_l, r_eff = bvd.loaded_resonance(fx.XTAL, fx.stage_at(fx.NOMINAL))
        self.assertTrue(fx.within(f_l, bvd.f_load_form(fx.XTAL, fx.C_LOAD), TOL))
        self.assertTrue(fx.within(r_eff, bvd.r_eff_form(fx.XTAL, fx.C_LOAD), TOL))
        self.assertLess(fx.XTAL.f_s, f_l)
        self.assertLess(f_l, fx.XTAL.f_p)

    def test_critical_transconductance_closed_form_vs_exact(self):
        exact = bvd.gm_crit_exact(fx.XTAL, fx.stage(1.0))
        self.assertTrue(fx.within(fx.GM_CRIT, exact, TOL), (fx.GM_CRIT, exact))

    def test_growth_rate_closed_form_vs_exact(self):
        for margin in (fx.UNDER_GAIN, fx.NOMINAL):
            mode = bvd.oscillation_mode(bvd.natural_frequencies(fx.XTAL, fx.stage_at(margin)))
            self.assertTrue(
                fx.within(fx.sigma_ref(margin), mode.real, TOL),
                (margin, fx.sigma_ref(margin), mode.real),
            )
            self.assertEqual(mode.real > 0.0, margin > 1.0)
            self.assertTrue(
                fx.within(mode.imag / bvd.TAU, bvd.f_load_form(fx.XTAL, fx.C_LOAD), TOL)
            )

    def test_exact_root_satisfies_loop_impedance_zero(self):
        for xtal, stage in (
            (fx.XTAL, fx.stage_at(fx.NOMINAL)),
            (fx.XTAL_PORT, fx.stage(0.0087, r_f=1044.0, r_o=100e3)),
        ):
            mode = bvd.oscillation_mode(bvd.natural_frequencies(xtal, stage))
            scale = abs(xtal.impedance(1j * mode.imag))
            self.assertLess(abs(bvd.loop_impedance(xtal, stage, mode)), 1e-9 * scale)

    def test_dc_path_resistors_do_not_move_the_references(self):
        ideal = bvd.oscillation_mode(
            bvd.natural_frequencies(
                fx.XTAL, bvd.PierceStage(fx.NOMINAL * fx.GM_CRIT, fx.C_1, fx.C_2)
            )
        )
        with_dc = bvd.oscillation_mode(bvd.natural_frequencies(fx.XTAL, fx.stage_at(fx.NOMINAL)))
        self.assertLess(abs(ideal - with_dc) / abs(ideal), 1e-5)

    def test_exact_critical_transconductance_brackets_growth(self):
        for r_f, r_o in ((fx.R_DC, fx.R_DC), (None, None)):
            exact = bvd.gm_crit_exact(fx.XTAL, fx.stage(1.0, r_f=r_f, r_o=r_o))
            for factor, grows in ((0.99, False), (1.01, True)):
                stage = fx.stage(factor * exact, r_f=r_f, r_o=r_o)
                mode = bvd.oscillation_mode(bvd.natural_frequencies(fx.XTAL, stage))
                self.assertEqual(mode.real > 0.0, grows)

    def test_exact_critical_transconductance_with_finite_feedback(self):
        # Growth is confined to a narrow interval that a doubling search skips.
        stage = fx.stage(1.0, r_f=1044.0)
        exact = bvd.gm_crit_exact(fx.XTAL, stage)
        # Independent bisection of the signed natural-mode growth between
        # 8.0 and 8.7 mS gives this lower boundary.
        self.assertTrue(fx.within(exact, 0.008114052362629198, 1e-8), exact)
        for gm, grows in ((0.999 * exact, False), (1.001 * exact, True), (0.0092928, False)):
            mode = bvd.oscillation_mode(
                bvd.natural_frequencies(fx.XTAL, fx.stage(gm, r_f=stage.r_f))
            )
            self.assertEqual(mode.real > 0.0, grows, (gm, mode))

    def test_exact_critical_transconductance_without_growth(self):
        # Stronger feedback eliminates the unstable interval altogether.
        with self.assertRaisesRegex(ValueError, "no.*decay-to-growth"):
            bvd.gm_crit_exact(fx.XTAL, fx.stage(1.0, r_f=1000.0))

    def test_passive_loop_only_decays(self):
        mode = bvd.oscillation_mode(bvd.natural_frequencies(fx.XTAL, fx.stage(1e-12)))
        self.assertTrue(fx.within(-mode.real, fx.R_M / (2.0 * fx.L_M), TOL))

    def test_textbook_growth_form_needs_a_small_c0(self):
        r_neg = bvd.PierceStage(fx.NOMINAL * fx.GM_CRIT, fx.C_1, fx.C_2).r_neg(fx.F_L)
        textbook = (r_neg - fx.R_M) / (2.0 * fx.L_M)
        exact = bvd.oscillation_mode(bvd.natural_frequencies(fx.XTAL, fx.stage_at(fx.NOMINAL))).real
        self.assertGreater(abs(textbook / exact - 1.0), 0.3)
        small_c0 = bvd.Bvd(fx.R_M, fx.L_M, fx.C_M, 0.001 * fx.C_LOAD, r_p=fx.XTAL_PORT.r_p)
        gm = 3.0 * bvd.gm_crit_form(small_c0, bvd.PierceStage(1.0, fx.C_1, fx.C_2))
        r_neg2 = bvd.PierceStage(gm, fx.C_1, fx.C_2).r_neg(bvd.f_load_form(small_c0, fx.C_LOAD))
        textbook2 = (r_neg2 - fx.R_M) / (2.0 * fx.L_M)
        exact2 = bvd.oscillation_mode(
            bvd.natural_frequencies(small_c0, bvd.PierceStage(gm, fx.C_1, fx.C_2, fx.R_DC, fx.R_DC))
        ).real
        self.assertTrue(fx.within(textbook2, exact2, TOL), (textbook2, exact2))


if __name__ == "__main__":
    unittest.main()
