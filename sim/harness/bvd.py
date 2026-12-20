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
  ``impedance(...).real``.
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


def _characteristic_terms(xtal: Bvd, stage: PierceStage) -> tuple[list[float], list[float]]:
    """Coefficients of the characteristic polynomial, affine in g_m.

    Let D(s) = 1 + s*R_m*C_m + s²*L_m*C_m and C_sum = C_1 + C_2.
    Clearing the motional admittance's denominator in the two-node
    determinant gives

        D(s) * [s*C_1*(G_o + s*C_2)
                  + (G_f + G_p + s*C_0)*(g_m + G_o + s*C_sum)]
            + s*C_m*(g_m + G_o + s*C_sum).

    Return its constant and linear parts in g_m, each in ascending
    powers of s. All coefficients are nonnegative for passive elements.
    """
    g_f = 0.0 if stage.r_f is None else 1.0 / stage.r_f
    g_o = 0.0 if stage.r_o is None else 1.0 / stage.r_o
    g_p = 0.0 if xtal.r_p is None else 1.0 / xtal.r_p
    g_parallel = g_f + g_p
    c_sum = stage.c_1 + stage.c_2
    d = [1.0, xtal.r_m * xtal.c_m, xtal.l_m * xtal.c_m]
    base = _pmul(
        d,
        [
            g_parallel * g_o,
            (stage.c_1 + xtal.c_0) * g_o + g_parallel * c_sum,
            stage.c_1 * stage.c_2 + xtal.c_0 * c_sum,
        ],
    )
    base[1] += xtal.c_m * g_o
    base[2] += xtal.c_m * c_sum
    per_gain = _pmul(d, [g_parallel, xtal.c_0, 0.0])
    per_gain[1] += xtal.c_m
    return base, per_gain


def characteristic_polynomial(xtal: Bvd, stage: PierceStage) -> list[float]:
    """Nodal-admittance determinant of the linearised loop, as polynomial
    coefficients in s from the constant term up. The sign corresponds to
    the branch-equation convention of the four-unknown nodal system."""
    base, per_gain = _characteristic_terms(xtal, stage)
    return [-(b + stage.g_m * m) for b, m in zip(base, per_gain)]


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
    """First decay-to-growth crossing of the full linear model, in siemens.

    The quartic has positive coefficients (a0 may be zero for a DC pole).
    Its Routh-Hurwitz determinant H = a3*a2*a1 - a4*a1² - a3²*a0
    is negative exactly when an oscillatory pair grows. If a0 is zero,
    the same test reduces to the stability criterion for the remaining cubic.
    As the coefficients depend affinely on g_m and a4 is constant, H is
    a cubic in gain. H is positive near zero gain (zero at g_m = 0 if
    both DC paths are open), and the leading cubic coefficient is positive.
    If growth is possible, the positive local
    minimum of H is negative, bracketing the first crossing with zero gain.
    This also handles bounded growth intervals. Raise ValueError when a
    decay-to-growth threshold cannot be established. stage.g_m is ignored.
    """
    base, per_gain = _characteristic_terms(xtal, stage)
    w_s = TAU * xtal.f_s
    gain_scale = gm_crit_form(xtal, stage)
    if not math.isfinite(gain_scale) or gain_scale <= 0.0:
        raise ValueError("no reliable decay-to-growth gain scale")
    # Work in dimensionless frequency and gain to keep the products scaled.
    coefficients = [
        [b * w_s**k, m * w_s**k * gain_scale] for k, (b, m) in enumerate(zip(base, per_gain))
    ]
    scale = max(max(pair) for pair in coefficients)
    if not math.isfinite(scale) or scale <= 0.0:
        raise ValueError("no reliable decay-to-growth polynomial scale")
    coefficients = [[value / scale for value in pair] for pair in coefficients]
    a0, a1, a2, a3, a4 = coefficients
    positive = _pmul(_pmul(a3, a2), a1)
    negative1 = _pmul(_pmul(a4, a1), a1)
    negative2 = _pmul(_pmul(a3, a3), a0)
    h = [math.fsum((p, -n1, -n2)) for p, n1, n2 in zip(positive, negative1, negative2)]
    h_scale = max(abs(value) for value in h)
    if h_scale == 0.0:
        raise ValueError("no reliable decay-to-growth bracket in the characteristic polynomial")
    h0, h1, h2, h3 = (value / h_scale for value in h)
    if not ((h0 > 0.0 or (h0 == 0.0 and h1 > 0.0)) and h3 > 0.0):
        raise ValueError("no reliable decay-to-growth bracket in the characteristic polynomial")

    # Larger root of H' = 3*h3*g² + 2*h2*g + h1, using the
    # cancellation-free form when h2 is nonnegative.
    discriminant = h2 * h2 - 3.0 * h3 * h1
    if discriminant <= 0.0:
        raise ValueError("no decay-to-growth crossing")
    root = math.sqrt(discriminant)
    if h2 >= 0.0:
        hi = -h1 / (h2 + root)
    else:
        hi = (root - h2) / (3.0 * h3)

    if not math.isfinite(hi) or hi <= 0.0:
        raise ValueError("no decay-to-growth crossing")

    def hurwitz(gain: float) -> tuple[float, float]:
        # Evaluate H from the coefficients themselves, avoiding the
        # cancellation in its expanded gain polynomial near the boundary.
        values = [b + m * gain for b, m in coefficients]
        magnitude = max(values)
        c0, c1, c2, c3, c4 = (value / magnitude for value in values)
        p = c3 * c2 * c1
        n1 = c4 * c1 * c1
        n2 = c3 * c3 * c0
        return math.fsum((p, -n1, -n2)), max(p, n1, n2)

    # A tangency at H = 0 has no growing interval. Require a negative
    # minimum resolved beyond rounding error in the three products.
    minimum, product_scale = hurwitz(hi)
    if not minimum < -8.0 * math.ulp(product_scale):
        raise ValueError("no decay-to-growth crossing can be established")
    lo = 0.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if hurwitz(mid)[0] < 0.0:
            hi = mid
        else:
            lo = mid
        if hi - lo <= 1e-12 * hi:
            return 0.5 * (lo + hi) * gain_scale
    raise ValueError("no converged decay-to-growth threshold")
