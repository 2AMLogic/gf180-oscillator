"""Butterworth-Van Dyke crystal fixture and the analytical Pierce references.

BLOCK-SPECIFIC. ``Bvd`` is the four-element crystal model (``R_m``, ``L_m``,
``C_m`` in series -- the motional branch -- shunted by ``C_0``) with its
parameterised SPICE subcircuit and its complex impedance, and ``PierceStage``
is the behavioural sustaining stage the known-answer benches drive it with
(an inverting transconductor ``g_m`` between XIN and XOUT, the load
capacitors ``C_1`` at XIN and ``C_2`` at XOUT, the bias feedback resistor
``R_f`` and the stage output resistance ``R_o``). Everything here is pure
mathematics: no simulator and no PDK. The simulator benches live in
``sim/tests/test_benches.py`` and the waveform extractors in ``measure.py``.

Conventions (the DUT verification in later work reuses them unchanged):

* **Test plane.** Every impedance is the driving-point impedance seen between
  XIN and XOUT. A test current is defined *into the active circuit at XIN*
  and out of it at XOUT, so ``Z_osc = (V(XIN) - V(XOUT)) / I``. With that
  definition an active circuit shows ``Re(Z_osc) < 0`` and

      R_neg(f) = -Re(Z_osc(j*2*pi*f))          [positive magnitude]

  ``r_neg()`` reports that positive magnitude; the signed resistance is
  ``-impedance(...).real``.
* **Reactance to C_eff.** ``C_eff(f) = -1 / (2*pi*f * Im(Z(j*2*pi*f)))``: the
  series-equivalent capacitance of a capacitive reactance. ``C_eff`` is
  positive for a capacitive port, negative for an inductive one and diverges
  at a reactance zero. For the ideal stage ``C_eff = C_1*C_2/(C_1+C_2)``, the
  series combination of the load capacitors, written ``c_load`` below.
* **BVD resonances (unloaded).** ``f_s = 1/(2*pi*sqrt(L_m*C_m))`` is the
  motional series resonance and ``f_p = f_s*sqrt(1 + C_m/C_0)`` the parallel
  (anti-)resonance. Both belong to the bare crystal: nothing but ``C_0``
  shunts the motional branch. ``impedance()`` at ``f_s`` is ``R_m`` to within
  ``(R_m*2*pi*f_s*C_0)**2``; at ``f_p`` its magnitude is
  ``1/((2*pi*f_p*C_0)**2 * R_m)`` to within the same small quantity and its
  reactance is ``-1/(2*pi*f_p*C_0)``.
* **Loaded resonance.** In the oscillator the crystal sees ``c_load`` in
  parallel with ``C_0``. ``f_L`` is the frequency where the loop reactance
  vanishes, ``Im[Z_xtal + Z_osc] = 0``, between ``f_s`` and ``f_p``, and
  ``R_eff`` is ``Re[Z_xtal]`` there: the crystal's resistance referred to the
  test plane at the operating resonance. ``loaded_resonance()`` solves both
  exactly; the closed forms are ``f_L = f_s*sqrt(1 + C_m/(C_0 + c_load))`` and
  ``R_eff = R_m*(1 + C_0/c_load)**2``.
* **Vittoz closed forms.** For an ideal transconductor with no feedback or
  output resistance (``R_f = R_o = open``) the stage impedance reduces to
  ``Z_osc = -g_m/(w*w*C_1*C_2) - j/(w*c_load)`` with ``w = 2*pi*f``, the
  Pierce negative-resistance result of Vittoz (R. J. Matthys, *Crystal
  Oscillator Circuits*, and E. A. Vittoz's low-power oscillator papers;
  restated in Microchip AN826). Hence

      R_neg(f)   = g_m / (w*w*C_1*C_2)                         (ideal stage)
      g_m,crit   = R_eff * (2*pi*f_L)**2 * C_1 * C_2           the g_m whose
                   small-signal R_neg just equals the loaded crystal resistance
      sigma      = (R_neg - R_eff) / (2*L_eff)                 startup growth
      L_eff      = L_m * (1 + C_0/c_load)**2

  ``sigma`` is the first-order growth rate of the loop's natural frequency
  (positive = growing oscillation, negative = decay): the net loop
  resistance divided by the reactance slope ``d Im[Z_loop]/dw`` at ``f_L``,
  which the loaded motional branch provides as ``2*L_eff``. It reduces to the
  textbook ``(R_neg - R_m)/(2*L_m)`` only when ``C_0 << c_load``; with a
  crystal-like ``C_0/c_load = 0.2`` the textbook form overstates ``sigma`` by
  two thirds (see ``test_bvd.py``). The closed forms assume the motional
  branch dominates the reactance slope (``C_m << c_load``) and a loss small
  against the load reactance (``Q*C_m/c_load >> 1``); ``natural_frequencies``
  and ``gm_crit_exact`` make no such assumption and are the independent
  references the closed forms are checked against.
* **Exact natural frequencies.** ``natural_frequencies()`` returns the roots
  of the nodal-admittance determinant of the linearised loop (crystal, load
  capacitors, transconductor, ``R_f``, ``R_o``) in rad/s; the upper-half-plane
  root with the largest real part (``oscillation_mode``) is the oscillation
  mode and its real part is ``sigma``.
"""

from __future__ import annotations

import cmath
import itertools
import math
from dataclasses import dataclass

TAU = 2.0 * math.pi


def _positive(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite number > 0, got {value!r}")
    return float(value)


def series_capacitance(c_1: float, c_2: float) -> float:
    """Series combination of the two load capacitors (the Pierce ``C_L``)."""
    return c_1 * c_2 / (c_1 + c_2)


@dataclass(frozen=True)
class Bvd:
    """Butterworth-Van Dyke crystal: ``R_m`` + ``L_m`` + ``C_m`` in series,
    shunted by ``C_0`` and optionally by a parallel loss resistance ``r_p``
    (``None`` = open; a bench uses it to give a floating crystal a DC path)."""

    r_m: float
    l_m: float
    c_m: float
    c_0: float
    r_p: float | None = None

    def __post_init__(self) -> None:
        _positive("r_m", self.r_m)
        _positive("l_m", self.l_m)
        _positive("c_m", self.c_m)
        _positive("c_0", self.c_0)
        if self.r_p is not None:
            _positive("r_p", self.r_p)

    @classmethod
    def from_q(cls, f_s: float, q: float, r_m: float, c_0: float) -> Bvd:
        """Crystal of motional series resonance ``f_s`` (Hz), quality factor
        ``q`` and ESR ``r_m``: ``L_m = q*r_m/(2*pi*f_s)``, ``C_m`` from ``f_s``."""
        _positive("f_s", f_s)
        _positive("q", q)
        _positive("r_m", r_m)
        w_s = TAU * f_s
        l_m = q * r_m / w_s
        return cls(r_m=r_m, l_m=l_m, c_m=1.0 / (w_s * w_s * l_m), c_0=c_0)

    @property
    def f_s(self) -> float:
        """Motional series resonance, Hz (unloaded)."""
        return 1.0 / (TAU * math.sqrt(self.l_m * self.c_m))

    @property
    def f_p(self) -> float:
        """Parallel (anti-)resonance, Hz (unloaded: only ``C_0`` shunts)."""
        return self.f_s * math.sqrt(1.0 + self.c_m / self.c_0)

    @property
    def q(self) -> float:
        return TAU * self.f_s * self.l_m / self.r_m

    def impedance(self, s: complex) -> complex:
        """Driving-point impedance at complex frequency ``s`` (rad/s)."""
        z_m = self.r_m + s * self.l_m + 1.0 / (s * self.c_m)
        y = 1.0 / z_m + s * self.c_0
        if self.r_p is not None:
            y += 1.0 / self.r_p
        return 1.0 / y

    def subckt(self, name: str = "xtal", a: str = "xin", b: str = "xout") -> str:
        """Parameterised SPICE subcircuit. ``i0`` is the motional inductor's
        initial current (``ic=``, read by decks that run with ``uic``): the
        seed a steady-state bench starts its limit cycle from. The inductor
        is ``lm``: with instance ``X1`` ngspice names its current vector
        ``i(l.x1.lm)``."""
        rp = "" if self.r_p is None else f"\nRp {a} {b} {{rp}}"
        return (
            f".subckt {name} {a} {b} params: rm={self.r_m!r} lm={self.l_m!r} "
            f"cm={self.c_m!r} c0={self.c_0!r} i0=0.0"
            + ("" if self.r_p is None else f" rp={self.r_p!r}")
            + f"\nLm {a} n1 {{lm}} ic={{i0}}\nCm n1 n2 {{cm}}\nRm n2 {b} {{rm}}\n"
            f"C0 {a} {b} {{c0}}{rp}\n.ends {name}\n"
        )


@dataclass(frozen=True)
class PierceStage:
    """Behavioural Pierce sustaining stage between XIN and XOUT.

    ``g_m`` is the inverting transconductance (current ``g_m*v(XIN)`` leaves
    XOUT), ``c_1`` the capacitor at XIN, ``c_2`` the one at XOUT. ``r_f``
    (bias feedback across XIN-XOUT) and ``r_o`` (output resistance at XOUT)
    are ``None`` for an ideal stage. ``v_lin`` (volts) turns the linear
    transconductor into a saturating one, ``I = I_sat*tanh(v(XIN)/v_lin)`` with
    ``I_sat = g_m*v_lin``: the same small-signal ``g_m``, but the output
    current clips at ``I_sat`` once the input swing exceeds ``v_lin``, which
    is what bounds a steady-state amplitude. ``impedance()`` is the exact
    small-signal closed form for the linear stage:

        Z_osc(s) = 1 / [ 1/R_f + s*C_1*(1/R_o + s*C_2) / (g_m + 1/R_o + s*(C_1+C_2)) ]

    obtained by Kirchhoff's current law at the two nodes with the test
    current of the module docstring; with ``R_f`` and ``R_o`` open it is the
    Vittoz form ``(g_m + s*(C_1+C_2)) / (s*s*C_1*C_2)``."""

    g_m: float
    c_1: float
    c_2: float
    r_f: float | None = None
    r_o: float | None = None
    v_lin: float | None = None

    def __post_init__(self) -> None:
        for name in ("g_m", "c_1", "c_2"):
            _positive(name, getattr(self, name))
        for name in ("r_f", "r_o", "v_lin"):
            value = getattr(self, name)
            if value is not None:
                _positive(name, value)

    @property
    def c_load(self) -> float:
        return series_capacitance(self.c_1, self.c_2)

    @property
    def i_sat(self) -> float | None:
        """Saturation current of a saturating stage (``None`` if linear)."""
        return None if self.v_lin is None else self.g_m * self.v_lin

    def impedance(self, s: complex) -> complex:
        g_f = 0.0 if self.r_f is None else 1.0 / self.r_f
        g_o = 0.0 if self.r_o is None else 1.0 / self.r_o
        z_rest = (self.g_m + g_o + s * (self.c_1 + self.c_2)) / (
            s * self.c_1 * (g_o + s * self.c_2)
        )
        return 1.0 / (g_f + 1.0 / z_rest)

    def r_neg(self, f: float) -> float:
        """Negative-resistance magnitude ``-Re(Z_osc)`` at ``f`` (Hz)."""
        return -self.impedance(1j * TAU * f).real

    def c_eff(self, f: float) -> float:
        """Series-equivalent capacitance of the stage's reactance at ``f``."""
        return -1.0 / (TAU * f * self.impedance(1j * TAU * f).imag)

    def netlist(self, xin: str = "xin", xout: str = "xout") -> list[str]:
        """The transconductor (linear ``G`` source, or a saturating ``B``
        source behind a 0 V sense source whose current is ``i(vsen)``), both
        capacitors and whichever of ``R_f`` / ``R_o`` is finite, as SPICE
        cards."""
        if self.v_lin is None:
            core = [f"Gm {xout} 0 {xin} 0 {self.g_m!r}"]
        else:
            core = [
                f"Vsen {xout} xg dc 0",
                f"Bgm xg 0 I = {self.i_sat!r}*tanh(V({xin})/{self.v_lin!r})",
            ]
        lines = [*core, f"C1 {xin} 0 {self.c_1!r}", f"C2 {xout} 0 {self.c_2!r}"]
        if self.r_f is not None:
            lines.append(f"Rf {xin} {xout} {self.r_f!r}")
        if self.r_o is not None:
            lines.append(f"Ro {xout} 0 {self.r_o!r}")
        return lines


def loop_impedance(xtal: Bvd, stage: PierceStage, s: complex) -> complex:
    """``Z_xtal + Z_osc``: crystal and active port in the one-mesh loop."""
    return xtal.impedance(s) + stage.impedance(s)


def f_load_form(xtal: Bvd, c_load: float) -> float:
    """Closed form of the loaded resonance ``f_L`` (see module docstring)."""
    return xtal.f_s * math.sqrt(1.0 + xtal.c_m / (xtal.c_0 + c_load))


def r_eff_form(xtal: Bvd, c_load: float) -> float:
    """Closed form of the loaded crystal resistance ``R_eff``."""
    return xtal.r_m * (1.0 + xtal.c_0 / c_load) ** 2


def l_eff_form(xtal: Bvd, c_load: float) -> float:
    """Closed form of the loaded motional inductance ``L_eff``."""
    return xtal.l_m * (1.0 + xtal.c_0 / c_load) ** 2


def gm_crit_form(xtal: Bvd, stage: PierceStage) -> float:
    """Vittoz closed-form critical transconductance
    ``R_eff * (2*pi*f_L)**2 * C_1 * C_2``."""
    return (
        r_eff_form(xtal, stage.c_load)
        * (TAU * f_load_form(xtal, stage.c_load)) ** 2
        * stage.c_1
        * stage.c_2
    )


def growth_rate_form(r_neg: float, xtal: Bvd, c_load: float) -> float:
    """Closed-form startup growth rate ``(R_neg - R_eff) / (2*L_eff)`` in
    1/s, signed: positive grows, negative decays. ``r_neg`` is the active
    port's negative-resistance magnitude at the loaded resonance (measured
    or closed form)."""
    return (r_neg - r_eff_form(xtal, c_load)) / (2.0 * l_eff_form(xtal, c_load))


def loaded_resonance(xtal: Bvd, stage: PierceStage) -> tuple[float, float]:
    """Exact ``(f_L, R_eff)``: the first zero of the loop reactance above
    ``f_s`` and ``Re[Z_xtal]`` there, by bracketing and bisection."""

    def reactance(f: float) -> float:
        return loop_impedance(xtal, stage, 1j * TAU * f).imag

    lo = xtal.f_s * (1.0 + 1e-12)
    if reactance(lo) >= 0:
        raise ValueError("loop reactance is already positive at f_s")
    step = (xtal.f_p - xtal.f_s) / 200.0
    hi = lo
    for _ in range(4000):
        hi += step
        if hi >= xtal.f_p:
            raise ValueError("no loaded resonance below f_p")
        if reactance(hi) > 0:
            break
    else:
        raise ValueError("no loaded resonance below f_p")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if reactance(mid) > 0:
            hi = mid
        else:
            lo = mid
    f_l = 0.5 * (lo + hi)
    return f_l, xtal.impedance(1j * TAU * f_l).real


def _pmul(a: list[float], b: list[float]) -> list[float]:
    out = [0.0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def characteristic_polynomial(xtal: Bvd, stage: PierceStage) -> list[float]:
    """det of the nodal-admittance matrix of the linearised loop, as
    polynomial coefficients in ``s`` from the constant term up. Unknowns are
    ``v(XIN)``, ``v(XOUT)``, the ``L_m``-``C_m`` junction voltage and the
    motional current; the inductor enters as a branch equation."""
    g_f = 0.0 if stage.r_f is None else 1.0 / stage.r_f
    g_o = 0.0 if stage.r_o is None else 1.0 / stage.r_o
    g_p = 0.0 if xtal.r_p is None else 1.0 / xtal.r_p
    c0, cm = xtal.c_0, xtal.c_m
    rows = (
        ([g_f + g_p, stage.c_1 + c0], [-g_f - g_p, -c0], [0.0], [1.0]),
        ([stage.g_m - g_f - g_p, -c0], [g_f + g_o + g_p, c0 + stage.c_2 + cm], [0.0, -cm], [0.0]),
        ([0.0], [0.0, -cm], [0.0, cm], [-1.0]),
        ([1.0], [0.0], [-1.0], [-xtal.r_m, -xtal.l_m]),
    )
    det = [0.0]
    for perm in itertools.permutations(range(4)):
        term = [1.0]
        for i in range(4):
            term = _pmul(term, rows[i][perm[i]])
        inversions = sum(1 for i in range(4) for j in range(i + 1, 4) if perm[i] > perm[j])
        sign = -1.0 if inversions % 2 else 1.0
        padded = [0.0] * max(len(det), len(term))
        for k, value in enumerate(det):
            padded[k] += value
        for k, value in enumerate(term):
            padded[k] += sign * value
        det = padded
    return det


def _poly_roots(coeffs: list[float]) -> list[complex]:
    """Durand-Kerner roots of ``sum(coeffs[k] * p**k)``."""
    while len(coeffs) > 1 and coeffs[-1] == 0.0:
        coeffs = coeffs[:-1]
    n = len(coeffs) - 1
    if n == 0:
        return []
    a = [complex(c) / coeffs[-1] for c in reversed(coeffs)]
    radius = 1.0 + max(abs(c) for c in a[1:])
    roots = [radius * cmath.exp(0.4j + TAU * 1j * k / n) for k in range(n)]
    for _ in range(2000):
        new = []
        for k in range(n):
            value = 0j
            for c in a:
                value = value * roots[k] + c
            denom = 1.0 + 0j
            for j in range(n):
                if j != k:
                    denom *= roots[k] - roots[j]
            new.append(roots[k] - value / denom)
        shift = max(abs(new[k] - roots[k]) for k in range(n))
        roots = new
        if shift <= 1e-14 * radius:
            break
    return roots


def oscillation_mode(roots: list[complex]) -> complex:
    """The upper-half-plane natural frequency with the largest real part:
    the oscillation mode whose real part is ``sigma``. Roots with no
    imaginary part to speak of (the loop's real poles) are not candidates."""
    largest = max(abs(z.imag) for z in roots)
    if largest == 0.0:
        raise ValueError("no oscillatory natural frequency in the list")
    modes = [z for z in roots if z.imag > 1e-6 * largest]
    return max(modes, key=lambda z: z.real)


def natural_frequencies(xtal: Bvd, stage: PierceStage) -> list[complex]:
    """Natural frequencies of the linearised loop in rad/s, sorted by
    decreasing real part. The oscillation mode (``oscillation_mode``) has
    the exact startup growth rate ``sigma`` as its real part and
    ``2*pi*f`` as its imaginary part."""
    w_s = TAU * xtal.f_s
    coeffs = characteristic_polynomial(xtal, stage)
    scaled = [c * w_s**k for k, c in enumerate(coeffs)]
    roots = [p * w_s for p in _poly_roots(scaled)]
    roots.sort(key=lambda p: p.real, reverse=True)
    return roots


def gm_crit_exact(xtal: Bvd, stage: PierceStage) -> float:
    """The ``g_m`` at which the oscillation mode's real part crosses zero
    (the stability boundary of the full linear model), by bisection on the
    dominant natural frequency. ``stage.g_m`` is ignored."""

    def dominant(g_m: float) -> float:
        return oscillation_mode(
            natural_frequencies(xtal, PierceStage(g_m, stage.c_1, stage.c_2, stage.r_f, stage.r_o))
        ).real

    hi = 2.0 * gm_crit_form(xtal, stage)
    for _ in range(60):
        if dominant(hi) > 0:
            break
        hi *= 2.0
    lo = 0.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if dominant(mid) > 0:
            hi = mid
        else:
            lo = mid
        if hi - lo <= 1e-12 * hi:
            break
    return 0.5 * (lo + hi)
