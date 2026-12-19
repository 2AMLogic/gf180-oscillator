"""The analytical fixture shared by the hermetic and the simulator tests.

Explicit parameters of its own, independent of the product target and its
crystal corners:

    f_s = 10 MHz,  Q = 2000,  R_m = 25 ohm          (L_m and C_m follow)
    C_0 = 20*C_m,  C_L = 100*C_m,  C_1 = C_2 = 2*C_L

so ``C_0/C_L = 0.2`` and ``Q*C_m/C_L = 20``: inside the domain where the
Vittoz closed forms of ``bvd.py`` hold well inside 1% (``test_bvd.py``
measures how close). ``R_DC = 1 Gohm`` is the DC path the decks need; it is
about 1e7 times the negative resistance and its effect on the references is
below 1e-4. The stage's linear range ``V_LIN`` and the drive-level limit
``P_MAX`` are bench parameters, not spec rows.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))

from harness import bvd

F_S = 10e6
Q = 2000.0
R_M = 25.0
W_S = bvd.TAU * F_S
L_M = Q * R_M / W_S
C_M = 1.0 / (W_S * W_S * L_M)
C_0 = 20.0 * C_M
C_LOAD = 100.0 * C_M
C_1 = C_2 = 2.0 * C_LOAD
R_DC = 1e9
V_DD = 3.3
V_LIN = 0.05
P_MAX = 3e-5
#: Small-signal margins over ``g_m,crit`` the benches run at. The nominal
#: point clears the 3.0 start-up margin of ``measure.check_startup``.
NOMINAL = 3.5
UNDER_GAIN = 0.5
OVER_DRIVE = 10.0
#: Allowed XIN swing of the fixture's stage: the nominal steady state stays
#: inside it, the over-driven one leaves it (``V_WIN`` is half the window).
V_WIN = 0.35

XTAL = bvd.Bvd(r_m=R_M, l_m=L_M, c_m=C_M, c_0=C_0)
#: The bare crystal as a 1-port: the shunt resistance is its DC path.
XTAL_PORT = bvd.Bvd(r_m=R_M, l_m=L_M, c_m=C_M, c_0=C_0, r_p=1e12)
GM_CRIT = bvd.gm_crit_form(XTAL, bvd.PierceStage(1.0, C_1, C_2))
F_L = bvd.f_load_form(XTAL, C_LOAD)
T_L = 1.0 / F_L


def stage(g_m: float, **overrides) -> bvd.PierceStage:
    """Sustaining stage of the fixture with its DC-path resistors."""
    fields = {"r_f": R_DC, "r_o": R_DC}
    fields.update(overrides)
    return bvd.PierceStage(g_m, C_1, C_2, **fields)


def stage_at(margin: float, **overrides) -> bvd.PierceStage:
    """Stage whose small-signal ``R_neg`` is ``margin`` times ``g_m,crit``'s."""
    return stage(margin * GM_CRIT, **overrides)


def sigma_ref(margin: float, xtal: bvd.Bvd = XTAL) -> float:
    """Closed-form growth rate for a stage at ``margin * g_m,crit``."""
    g_m = margin * GM_CRIT
    r_neg = bvd.PierceStage(g_m, C_1, C_2).r_neg(bvd.f_load_form(xtal, C_LOAD))
    return bvd.growth_rate_form(r_neg, xtal, C_LOAD)


def v_peak(margin: float) -> float:
    """XIN amplitude a tanh stage at ``margin * g_m,crit`` settles at, from
    its describing function: the fundamental gain ``4/(pi*a)`` has to fall
    to ``1/margin``."""
    return 4.0 / math.pi * V_LIN * margin


def i_peak(margin: float) -> float:
    """Motional current that XIN amplitude drives through ``C_1`` and
    ``C_0``: the describing-function estimate of the steady-state crystal
    current (within ten percent of the simulated limit cycle)."""
    return W_S * C_1 * (1.0 + C_0 / C_LOAD) * v_peak(margin)


def within(actual: float, reference: float, tol: float = 0.01) -> bool:
    return abs(actual - reference) <= tol * abs(reference)
