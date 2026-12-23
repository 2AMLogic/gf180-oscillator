"""Waveform and sweep extractors for Pierce oscillator verification.

BLOCK-SPECIFIC. Pure functions over plain sample lists, so every extractor is
testable without a simulator: ``t`` (or ``freqs``) is an increasing list of
floats and ``y`` the matching samples. The conventions they implement:

* **Interpolated crossings.** Every level crossing is located by linear
  interpolation between the bracketing samples, so frequency, duty cycle and
  cycle boundaries do not depend on where the simulator happened to sample.
* **Whole cycles.** An RMS value is the root of ``integral(y^2 dt) / span``
  over whole cycles cut at successive rising crossings of ``level``; a
  partial cycle at either end of the window is dropped. The integral is the
  exact one for the piecewise-linear samples. ``cycle_rms_windows()`` returns
  each cycle as ``(start, end, RMS)``; ``cycle_rms()`` returns the same
  cycles as ``(centre time, RMS)``.
* **Growth rate.** ``growth_rate()`` is the least-squares slope of
  ``ln(rms)`` against cycle-centre time over per-cycle RMS values: the signed
  startup growth rate ``sigma`` in 1/s (positive = growing, negative = decay).
  Its inverse is the e-folding time.
* **Clock.** ``clock_frequency()`` / ``clock_duty()`` measure the CMOS output
  from interpolated ``0.5*VDD`` crossings: frequency from rising-to-rising
  periods, duty cycle as the mean high-time fraction per cycle.
  ``clock_edges()`` returns the rising and the falling crossing times from
  one scan of the waveform.
* **Drive level.** ``drive_power()`` is ``I_m,rms**2 * R_m``.
* **1-port sweeps.** ``neg_resistance`` is ``-Re(Z)`` and ``c_eff`` the
  series-equivalent capacitance ``-1/(2*pi*f*Im(Z))`` (``bvd.py`` states the
  sign and reactance conventions). ``zero_reactance`` finds the interpolated
  frequencies where ``Im(Z)`` crosses zero; ``resonances`` classifies them by
  the reactance slope: rising is a series resonance (impedance minimum),
  falling a parallel resonance (impedance maximum).

Checks return a :class:`Verdict`; a planted fault must turn the matching
verdict red, which is what the negative controls assert.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise

TAU = 2.0 * math.pi


@dataclass(frozen=True)
class Verdict:
    """One check's outcome: ``ok`` plus a ``detail`` carrying the measured
    value, so a failure names what was measured."""

    name: str
    ok: bool
    detail: str


def _crossing_points(t: list[float], y: list[float], level: float) -> Iterator[tuple[float, bool]]:
    """Yield each crossing time and its direction, in sample order."""
    previous = None
    for i, value in enumerate(y):
        b = value - level
        if b == 0.0:
            continue
        if previous is not None:
            a = y[previous] - level
            if a < 0.0 < b or b < 0.0 < a:
                if i == previous + 1:
                    fraction = -a / (b - a)
                    edge = t[previous] + fraction * (t[i] - t[previous])
                else:
                    # The intervening samples are exactly on the level.
                    edge = t[previous + 1]
                yield edge, b > a
        previous = i


def crossings(
    t: list[float], y: list[float], level: float = 0.0, rising: bool = True
) -> list[float]:
    """Interpolated times where the samples straddle the level in the given
    direction. A run of exact-level samples counts once, at its first sample,
    only when the enclosing samples are on opposite sides of the level."""
    return [edge for edge, edge_rising in _crossing_points(t, y, level) if edge_rising == rising]


def _integrate(t: list[float], y: list[float], ta: float, tb: float, square: bool) -> float:
    if not t[0] <= ta < tb <= t[-1]:
        raise ValueError(f"window [{ta}, {tb}] lies outside the samples")

    def mean(u0: float, u1: float) -> float:
        return (u0 * u0 + u0 * u1 + u1 * u1) / 3.0 if square else 0.5 * (u0 + u1)

    # Integrate between the interpolated endpoints and strictly interior
    # samples. This also handles a window lying within one sample segment.
    left, u0 = ta, interpolate(t, y, ta)
    total = 0.0
    for i in range(bisect_right(t, ta), bisect_left(t, tb)):
        total += mean(u0, y[i]) * (t[i] - left)
        left, u0 = t[i], y[i]
    return total + mean(u0, interpolate(t, y, tb)) * (tb - left)


def _cycle_windows(
    t: list[float], y: list[float], level: float, t_start: float | None, t_end: float | None
) -> list[tuple[float, float]]:
    edges = crossings(t, y, level, rising=True)
    if len(edges) < 2:
        return []
    t_start = edges[0] if t_start is None else t_start
    t_end = edges[-1] if t_end is None else t_end
    return [(ta, tb) for ta, tb in pairwise(edges) if ta >= t_start and tb <= t_end]


def cycle_rms_windows(
    t: list[float],
    y: list[float],
    level: float = 0.0,
    t_start: float | None = None,
    t_end: float | None = None,
) -> list[tuple[float, float, float]]:
    """``(start, end, RMS)`` for every whole cycle between successive rising
    crossings of ``level`` that lies inside ``[t_start, t_end]``."""
    return [
        (ta, tb, math.sqrt(_integrate(t, y, ta, tb, True) / (tb - ta)))
        for ta, tb in _cycle_windows(t, y, level, t_start, t_end)
    ]


def cycle_rms(
    t: list[float],
    y: list[float],
    level: float = 0.0,
    t_start: float | None = None,
    t_end: float | None = None,
) -> list[tuple[float, float]]:
    """``(cycle-centre time, RMS)`` for every whole cycle between successive
    rising crossings of ``level`` that lies inside ``[t_start, t_end]``."""
    return [(0.5 * (ta + tb), rms) for ta, tb, rms in cycle_rms_windows(t, y, level, t_start, t_end)]


def _pooled(
    t: list[float],
    y: list[float],
    ref: list[float],
    level: float,
    t_start: float | None,
    t_end: float | None,
    square: bool,
) -> float:
    windows = _cycle_windows(t, ref, level, t_start, t_end)
    if not windows:
        raise ValueError("no whole cycle inside the window")
    integral = sum(_integrate(t, y, ta, tb, square) for ta, tb in windows)
    return integral / sum(tb - ta for ta, tb in windows)


def rms_over_cycles(
    t: list[float],
    y: list[float],
    level: float = 0.0,
    t_start: float | None = None,
    t_end: float | None = None,
) -> float:
    """RMS pooled over the whole cycles inside the window."""
    return math.sqrt(_pooled(t, y, y, level, t_start, t_end, True))


def mean_over_cycles(
    t: list[float],
    y: list[float],
    ref: list[float],
    level: float = 0.0,
    t_start: float | None = None,
    t_end: float | None = None,
) -> float:
    """Mean of ``y`` over whole cycles of the reference waveform ``ref``
    (rising crossings of ``level``) inside the window: an average power is
    the mean of a voltage-current product over cycles of the current."""
    return _pooled(t, y, ref, level, t_start, t_end, False)


def growth_rate(
    t: list[float],
    y: list[float],
    level: float = 0.0,
    t_start: float | None = None,
    t_end: float | None = None,
) -> float:
    """Signed exponential growth rate ``sigma`` (1/s) of the per-cycle RMS
    envelope: ``y(t) ~ exp(sigma*t)``. Positive means a growing oscillation,
    negative a decaying one."""
    points = [(tc, rms) for tc, rms in cycle_rms(t, y, level, t_start, t_end) if rms > 0.0]
    if len(points) < 3:
        raise ValueError("growth-rate fit needs at least three whole cycles")
    n = len(points)
    logs = [math.log(rms) for _, rms in points]
    mean_x = sum(tc for tc, _ in points) / n
    mean_y = sum(logs) / n
    sxx = sum((tc - mean_x) ** 2 for tc, _ in points)
    sxy = sum((tc - mean_x) * (ly - mean_y) for (tc, _), ly in zip(points, logs))
    return sxy / sxx


def clock_frequency(
    t: list[float],
    y: list[float],
    vdd: float,
    t_start: float | None = None,
    t_end: float | None = None,
) -> float:
    """Clock frequency from rising ``0.5*VDD`` crossings inside the window."""
    edges = crossings(t, y, 0.5 * vdd, rising=True)
    if t_start is not None or t_end is not None:
        edges = [
            e for e in edges if (t_start is None or e >= t_start) and (t_end is None or e <= t_end)
        ]
    if len(edges) < 2:
        raise ValueError("clock frequency needs two rising crossings")
    return (len(edges) - 1) / (edges[-1] - edges[0])


def clock_edges(t: list[float], y: list[float], vdd: float) -> tuple[list[float], list[float]]:
    """``(rising, falling)`` interpolated ``0.5*VDD`` crossing times, each in
    time order, both read from one scan of the samples (a run of exact-level
    samples counts once, at its first sample, as in ``crossings()``)."""
    rises: list[float] = []
    falls: list[float] = []
    for edge, rising in _crossing_points(t, y, 0.5 * vdd):
        (rises if rising else falls).append(edge)
    return rises, falls


def clock_duty(
    t: list[float],
    y: list[float],
    vdd: float,
    t_start: float | None = None,
    t_end: float | None = None,
) -> float:
    """Mean high-time fraction from rising and falling ``0.5*VDD`` crossings
    (using the first sample of any crossing plateau, as in ``crossings()``)."""
    rises, falls = clock_edges(t, y, vdd)
    duties: list[float] = []
    for ra, rb in pairwise(rises):
        if (t_start is not None and ra < t_start) or (t_end is not None and rb > t_end):
            continue
        fall = next((f for f in falls if ra < f < rb), None)
        if fall is None:
            raise ValueError("a clock cycle has no falling crossing")
        duties.append((fall - ra) / (rb - ra))
    if not duties:
        raise ValueError("duty cycle needs one whole clock cycle")
    return sum(duties) / len(duties)


def drive_power(i_rms: float, r_m: float) -> float:
    """Crystal drive level ``P_xtal = I_m,rms**2 * R_m`` in watts."""
    return i_rms * i_rms * r_m


def outside_fraction(t: list[float], y: list[float], lo: float, hi: float) -> float:
    """Fraction of the sampled span where ``y`` lies outside ``[lo, hi]``,
    with the leaving and entering times interpolated."""
    total = 0.0
    for i in range(1, len(t)):
        low, high = sorted((y[i - 1], y[i]))
        if low == high:
            outside = float(not lo <= low <= hi)
        else:
            # A linear segment spends a fraction of its duration inside
            # the window proportional to the overlap in value.
            overlap = max(0.0, min(high, hi) - max(low, lo))
            outside = 1.0 - overlap / (high - low)
        total += (t[i] - t[i - 1]) * outside
    return total / (t[-1] - t[0])


def neg_resistance(z: complex) -> float:
    """``-Re(Z)``: positive in the negative-resistance region."""
    return -z.real


def c_eff(f: float, z: complex) -> float:
    """Series-equivalent capacitance ``-1/(2*pi*f*Im(Z))``."""
    return -1.0 / (TAU * f * z.imag)


def interpolate(freqs: list[float], values: list, f: float):
    """Linear interpolation of a real or complex series at ``f``."""
    if not freqs[0] <= f <= freqs[-1]:
        raise ValueError(f"{f} lies outside the sweep")
    i = bisect_left(freqs, f)
    if i == 0 or freqs[i] == f:
        return values[i]
    fraction = (f - freqs[i - 1]) / (freqs[i] - freqs[i - 1])
    return values[i - 1] + fraction * (values[i] - values[i - 1])


def _zero_points(freqs: list[float], zs: list[complex]) -> list[tuple[float, complex, bool]]:
    return [
        (f, interpolate(freqs, zs, f), rising)
        for f, rising in _crossing_points(freqs, [z.imag for z in zs], 0.0)
    ]


def zero_reactance(freqs: list[float], zs: list[complex]) -> list[tuple[float, complex]]:
    """Interpolated frequencies where ``Im(Z)`` crosses zero, each with the
    interpolated ``Z`` there, in sweep order."""
    return [(f, z) for f, z, _ in _zero_points(freqs, zs)]


def resonances(freqs: list[float], zs: list[complex]) -> dict[str, tuple[float, float]]:
    """``{"series": (f, Re Z), "parallel": (f, Re Z)}`` from the interpolated
    zero-reactance points, classified by reactance slope; a kind with no
    crossing in the sweep is absent."""
    out: dict[str, tuple[float, float]] = {}
    for f, z, rising in _zero_points(freqs, zs):
        out.setdefault("series" if rising else "parallel", (f, z.real))
    return out


def peak_neg_resistance(freqs: list[float], zs: list[complex]) -> tuple[float, float]:
    """``(f, R_neg)`` at the sweep's largest ``-Re(Z)``."""
    best = max(range(len(freqs)), key=lambda i: neg_resistance(zs[i]))
    return freqs[best], neg_resistance(zs[best])


def check_startup(name: str, r_neg: float, r_eff: float, margin: float = 3.0) -> Verdict:
    """Small-signal start-up: ``R_neg`` at the loaded resonance must reach
    ``margin`` times the loaded crystal resistance."""
    ok = r_neg >= margin * r_eff
    return Verdict(
        name,
        ok,
        f"R_neg/R_eff={r_neg / r_eff:.2f} "
        f"(R_neg={r_neg:.3f} ohm, R_eff={r_eff:.3f} ohm, required >= {margin:g})",
    )


def check_growth(name: str, sigma: float) -> Verdict:
    """Transient start-up: the measured growth rate must be positive."""
    tau = math.inf if sigma == 0.0 else 1.0 / sigma
    return Verdict(name, sigma > 0.0, f"sigma={sigma:.1f} 1/s (e-folding time {tau:.3e} s)")


def check_drive_level(p_xtal: float, p_max: float) -> Verdict:
    """Steady-state crystal drive ``P_xtal <= p_max`` watts."""
    return Verdict("drive_level", p_xtal <= p_max, f"P_xtal={p_xtal:.3e} W vs max {p_max:.3e} W")


def check_swing(
    name: str, t: list[float], y: list[float], lo: float, hi: float, max_fraction: float = 0.0
) -> Verdict:
    """Clipping: the waveform must stay inside ``[lo, hi]`` for all but
    ``max_fraction`` of the time."""
    fraction = outside_fraction(t, y, lo, hi)
    return Verdict(
        name,
        fraction <= max_fraction,
        f"{100 * fraction:.2f}% of the time outside [{lo:g}, {hi:g}] (max {100 * max_fraction:.2f}%)",
    )


def check_duty(duty: float, lo: float, hi: float) -> Verdict:
    """Output clock duty cycle inside ``[lo, hi]`` (fraction)."""
    return Verdict(
        "duty", lo <= duty <= hi, f"duty={100 * duty:.3f}% (allowed {100 * lo:g}% to {100 * hi:g}%)"
    )
