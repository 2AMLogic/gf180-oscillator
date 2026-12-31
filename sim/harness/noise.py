"""Noise measurement flow: PHASE-NOISE and PERIOD-JITTER of CLK_OUT (issue #6).

The contract is the pinned specification draft ``e51a57f`` (``spec/target-spec.md``,
section "Noise measurements"), measured on the buffered clock into 50 fF:

PHASE-NOISE   one-sided phase PSD ``S_phi`` of the CLK_OUT fundamental at +10 kHz,
              reported as ``L = 10 log10(S_phi / 2)`` in dBc/Hz, limit -130 dBc/Hz.
              Estimated from a noise-enabled transient by phase demodulation: the
              carrier (from the interpolated half-supply crossings) is mixed to DC,
              low-pass filtered, and the PSD at the offset is averaged over at
              least 20 independent Hann-windowed spectra of at most 1 kHz
              equivalent noise bandwidth (ENBW). A record too short for either
              condition leaves the row incomplete.
PERIOD-JITTER the 50 fF output is observed through an ideal unity-DC-gain
              single-pole 200 MHz measurement filter, 10,001 successive rising
              half-supply crossings are interpolated and the sample standard
              deviation (n-1) of the 10,000 adjacent periods is reported in ps,
              limit 10 ps RMS. A noiseless record cannot establish the row.

Conventions this module fixes:

* ``crossings`` are linear interpolations between samples that straddle the
  level, as in :mod:`harness.measure`.
* The measurement filter is the exact response of ``H(s) = 1 / (1 + s / w_c)`` to
  the piecewise-linear input formed by the samples (:func:`single_pole`). The
  decks also build it from ideal elements (``filter_lines``) so the simulator
  applies it before the crossings are interpolated (``jitter_filter="deck"``,
  the default), or leave it out and export the raw clock for
  :func:`single_pole` (``jitter_filter="digital"``). The export limits the
  accuracy of filtering a sampled clock edge; including the filter in the
  deck also changes the solver trajectory (noise qualification record,
  section 16).
* The phase PSD is one-sided, in rad^2/Hz. The demodulator rejects the
  mixer images and clock harmonics on the input grid before reducing the
  sample rate. A linear trend is removed
  from each segment's phase before windowing: a carrier estimate error is a
  frequency offset, not phase noise.
* The ENBW condition is on the spectral estimate: a Hann periodogram of a
  segment of length ``T`` has ENBW ``1.5 / T``. Each segment contributes one density at the exact
  offset. The estimate compensates for the demodulator filters' power gain
  at that frequency.

Simulator facts this flow was built against (recorded under
``sim/noise-qualification``): ngspice-47 has no ``pss``, and its device noise
(BSIM4 thermal and flicker) is evaluated only by the AC ``.noise`` analysis.
Its noise-enabled transient is the ``TRNOISE(NA NT ...)`` independent source:
Gaussian samples of RMS ``NA`` spaced ``NT`` and joined linearly, with
low-frequency one-sided PSD ``2 * NA^2 * NT`` (:func:`trnoise_psd`),
calibrated by the Johnson-noise ``kT / C`` control, or the held behavioural
source with the same nominal low-frequency normalization (:func:`held_noise_expression`), which
restarts no integration. Open-source Xyce 7.10 has neither
oscillator noise nor a transient noise analysis.

A record below the conservative numerical threshold ``NUMERICAL_FLOOR``
cannot establish the phase-noise row. The anti-alias filter initialization
interval is excluded before the non-overlapping measurement segments are counted.

Engine behavior observed on ngspice-47:

* A ``TRNOISE`` interval boundary must not meet a piecewise-linear
  breakpoint; the transient aborts with ``timestep too small``
  (:func:`check_noise_interval`).
* The DUT decks require ``tmax <= TSTEP`` (:func:`check_export_grid`). At
  equality ngspice exported the requested spacing in the nominal DUT runs;
  larger solver steps can leave missing rows. The exported times still
  drift slowly from the ideal grid, which :func:`uniform_step` tolerates and
  :func:`to_grid` removes.
* The hold shapes the spectrum before export. For independent white samples
  the held source has a sinc-squared power response and the linear
  interpolation of ``TRNOISE`` has a sinc-to-the-fourth power response.
  Out-of-band noise can alias into the exported record.
* The ``1/f`` term ``TRNOISE(0 NT NALPHA NAMP)`` follows ``NALPHA`` only up to
  about 1 MHz and then flattens into a white floor that grows as ``NT``
  shrinks; ``NALPHA`` of 2 yields no output. Its level is measured
  (:func:`flicker_gain`), not derived.
* Every ``TRNOISE`` sample boundary restarts the integration and damps a
  high-Q ring by a fixed fraction of its amplitude (1.24e-4 at ``tmax = T/40``,
  proportional to ``tmax^2``): a numerical decay of ``1.24e-4 / NT`` per
  second for the N fixture, from any source in the deck. The candidate needs
  ``NT`` of about 2 us to keep the growth-rate bias under 1 %, and an
  interval near the carrier period attenuates the source at the carrier.
* The held behavioural source (``source="held"``, :func:`held_noise_expression`)
  avoids restart damping. In the disconnected-source test its ring trajectory
  matches the deterministic deck (:func:`ring_growth`). Its reproducible
  sequence has long-lag correlations (noise qualification record, section 13).
* The ``sin`` of a B-source loses count of the turns of its argument past
  ``2^31`` of them, and the deck still exits 0 on another sequence. The
  dense streams are the engine's own (:func:`engine_sine`) and end there:
  a record that would reach it is refused (:func:`check_held_reach`).

The device noise of the candidate is not evaluated by ngspice in a transient.
:func:`calibrate_device_noise` derives the transient current sources for one
GF180 device at one bias from the AC ``.noise`` components of the device at
that bias and verifies them against the AC total. The AC noise of every
instance of the candidate at the biases of its settled trajectory comes from
:func:`switching_noise`: one simulator process, one AC analysis per instance
and sample, and the period-stationary source of each instance. The level of
the held sequence is read per stream, interval and record by
:func:`held_spectrum`; its zero-order hold is :func:`hold_power_db`.
"""
from __future__ import annotations

import cmath
import hashlib
import itertools
import json
import math
import re
import subprocess
from array import array
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from . import dut, spice, toolchain
from .measure import crossings

K_B = 1.380649e-23
T_ABS = 273.15
OFFSET = 10e3
L_LIMIT = -130.0
ENBW_MAX = 1e3
MIN_SPECTRA = 20
FILTER_FC = 200e6
CROSSINGS = 10_001
JITTER_LIMIT = 10e-12
PHASE_PLANT = 2e-12
JITTER_PLANT = 20e-12
CONVERGENCE = 0.05
HANN_ENBW = 1.5
POLES = 4
FD_FILTER = 0.3
NOISELESS_PS = 1e-6
MIX_POLES = 6
MIX_FILTER = 0.125
FILTER_SETTLE_TAU = 40
PLANTED_EXPORT_PER_CYCLE = 16
EXPORT_PER_CYCLE = 100
NUMERICAL_FLOOR = -160.0
SEED = 20261221

# Held behavioural noise ("held" source): a B-source whose value is a hash of
# the index of the current NT interval, so the sample changes without a
# breakpoint and the integration is never restarted (see
# ``held_noise_expression``). Each stream sums HELD_TERMS sine hashes and
# is scaled for unit variance under the independent-uniform approximation.
HELD_TERMS = 4
# ``(c, m)`` of each term ``frac(sin(n c) m)``, ``n`` the interval index.
HELD_HASH = (
    (12.9898, 43758.5453), (7.233, 18395.5453), (3.117, 23421.731), (5.859, 29713.217),
    (9.431, 21713.771), (2.179, 31971.437), (6.023, 27109.313), (4.577, 35217.953),
    (1.9453, 14547.8992), (5.743, 14391.5373), (7.6119, 30120.3712), (8.8118, 34170.2136),
    (10.3171, 26244.6609), (4.2067, 39125.7403), (6.7442, 16833.5027), (9.8504, 22718.9365),
    # The dense streams (``DENSE_STREAMS``).
    (3, 99990001), (5, 104395301), (7, 122949823), (9, 141650939),
    (4, 160481183), (6, 179424673), (8, 86028121), (10, 67867967),
    (3, 49979687), (5, 73939133), (7, 94418953), (9, 198491317),
    (4, 217645177), (6, 236887691), (8, 256203161), (10, 122949829),
)
# ``frac(m sin(n c))`` is a sum of some ``2 pi m`` spectral lines, because
# ``n c`` modulo a turn is quasi-periodic, and a shift of ``n`` turns only
# their phases. The multipliers of the first four streams put the lines about
# as far apart as the 1 kHz bin of the PHASE-NOISE row, so the level of such a
# stream at +10 kHz is a constant of the stream and the hold, up to 7 dB off,
# that no average over shifts removes (noise qualification record, section
# 27). Streams 4 to 7 have multipliers near 1e8, which resolves how the engine
# folds a sine's argument (:func:`engine_sine`): their constants are integers,
# so that ``n c`` is exact, and at most 10, so that indices to 1.3e9 stay
# within its turn count. A source whose record passes it is refused
# (:func:`check_held_reach`).
ENGINE_TURNS = 2 ** 31
HELD_SOURCES = 4
DENSE_STREAMS = HELD_SOURCES
HELD_STREAMS = len(HELD_HASH) // HELD_TERMS
HELD_SCALE = math.sqrt(3.0)
SOURCES = ("trnoise", "held")
HELD_SOURCE_RE = re.compile(
    r"\b[vi]\s*=\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*\*\s*[+-]?(?:\d+\.?\d*|\.\d+)"
    r"(?:e[+-]?\d+)?\s*\*\s*\(+\s*sin\(\s*\(?\s*floor\(\s*time\s*/"
)
RING_WINDOW_S = 10e-6
# EN falls 2.5 ns after the last window: a TRNOISE interval of 2, 2.5, 4 or
# 40 ns then meets no PWL breakpoint of the ring deck (60 us would).
RING_END_S = 60e-6
RING_EN_FALL_S = 60.0025e-6
RING_DANGLING_NA = 1e-3


def thermal_psd(r: float, temp_c: float) -> float:
    """One-sided thermal noise PSD of a resistance, 4 k T R in V^2/Hz."""
    return 4.0 * K_B * (T_ABS + temp_c) * r


def trnoise_psd(na: float, nt: float) -> float:
    """Low-frequency one-sided PSD of ``TRNOISE(NA NT 0 0)`` in V^2/Hz (or A^2/Hz)."""
    return 2.0 * na * na * nt


def trnoise_na(psd: float, nt: float) -> float:
    """RMS amplitude of a white ``TRNOISE`` source with the given one-sided PSD."""
    return math.sqrt(psd / (2.0 * nt))


def engine_sine(x: float, fused: bool = False) -> float:
    """ngspice's ``sin(x)`` in a B-source: the argument less a 32-bit count of
    turns times the double nearest one turn. Far from zero it differs from the
    sine by some 1e-7, and beyond ``2^31`` turns the count overflows. The
    ngspice-47 of the recorded runs rounds the product before the subtraction.
    A build whose compiler fuses the two (Ubuntu 26.04's ngspice-45.2) does
    not, and its sine differs by up to some 1e-7 again."""
    turns = int(x / math.tau)
    if abs(turns) >= ENGINE_TURNS:
        raise ValueError(f"sin({x!r}) is beyond the engine's turn count")
    if fused:
        return math.sin(float(Fraction(x) - turns * Fraction(math.tau)))
    return math.sin(x - turns * math.tau)


def held_sample(n: int, stream: int = 0, shift: int = 0, fused: bool = False) -> float:
    """Python reference of sample ``n`` of :func:`held_noise_expression`. The
    dense streams are the engine's own sequences (:func:`engine_sine`), which
    are others in a build that fuses the reduction of the argument. The
    first four keep the exact sine their recorded levels were computed with:
    their multipliers turn the engine's error into some 1e-2 of a sample."""
    if not 0 <= stream < HELD_STREAMS:
        raise ValueError(f"stream {stream!r} is outside 0..{HELD_STREAMS - 1}")
    n += shift
    total = 0.0
    for c, m in HELD_HASH[stream * HELD_TERMS:(stream + 1) * HELD_TERMS]:
        x = (math.sin(n * c) if stream < DENSE_STREAMS else engine_sine(n * c, fused)) * m
        total += x - math.floor(x)
    return HELD_SCALE * (total - HELD_TERMS / 2.0)


def check_held_reach(nt: float, stream: int, shift: int = 0, t_end: float = 0.0) -> None:
    """Refuse a held source whose record leaves the sequence
    :func:`held_sample` describes. In a transient that stops at ``t_end`` the
    index ``floor(time / nt)`` ends at ``floor(t_end / nt)``, so the last
    index of the source is that many holds past its ``shift``. On a dense
    stream the engine's turn count (:func:`engine_sine`) overflows where
    that index times the stream's largest constant passes ``2^31`` turns:
    from index 1,349,303,771 on streams 5 and 7 and from 1,499,226,412 on
    streams 4 and 6. A deck past it still runs and exits 0, on a sequence
    that differed from the unrefused reference by 1.6 to 2.8 in every
    overflowed stream on ngspice-47 (issue #77). The limit is on the last
    index, so a record can start inside it and end past it. The first four
    streams are compared with the exact sine and have no such limit."""
    if not 0.0 <= t_end < math.inf:
        raise ValueError(f"the stop time {t_end!r} s of the record must be non-negative and finite")
    if stream < DENSE_STREAMS:
        return
    holds = math.floor(t_end / nt)
    last = shift + holds
    largest = max(c for c, _ in HELD_HASH[stream * HELD_TERMS:(stream + 1) * HELD_TERMS])
    if int(last * largest / math.tau) >= ENGINE_TURNS:
        raise ValueError(f"dense stream {stream} reaches index {last}, {holds} holds of {nt!r} s past its shift "
                         f"{shift}: sin({last * largest}) is beyond the engine's turn count")


def held_noise_expression(nt: float, stream: int = 0, shift: int = 0, t_end: float = 0.0) -> str:
    """A deterministic noise sequence held for ``nt`` seconds, as a B-source
    expression of ``time``: the sum of ``HELD_TERMS`` fractional hashes of
    the index of the current interval, ``floor(time / nt)``. The value is a
    pure function of time, so the sample changes do not set breakpoints and
    the integration is never restarted, unlike ``TRNOISE``. The sequence is
    reproducible for a given simulator build. The nominal low-frequency
    one-sided PSD is ``2 NA^2 NT`` for independent unit-variance samples.
    The hold multiplies the sequence spectrum by ``(sin(pi*f*nt)/(pi*f*nt))^2``.
    ``shift`` advances the sequence index by that integer number of samples:
    two sources on one stream at different shifts are two windows of the same
    realization, with the stream's spectral structure (:func:`stream_correlation`).
    ``t_end`` is the stop time of the transient that reads the source. It
    does not enter the expression: a dense stream is refused when the record
    reaches an index past the engine's turn count (:func:`check_held_reach`),
    and without a stop time only the first sample is checked. The decks of
    this module pass theirs."""
    if not nt > 0.0 or not math.isfinite(nt):
        raise ValueError("the hold interval must be positive and finite")
    if not 0 <= stream < HELD_STREAMS:
        raise ValueError(f"stream {stream!r} is outside 0..{HELD_STREAMS - 1}")
    if not isinstance(shift, int) or isinstance(shift, bool) or shift < 0:
        raise ValueError("the sequence shift must be a non-negative integer number of samples")
    check_held_reach(nt, stream, shift, t_end)
    index = "floor(time/" f"{nt!r})" if not shift else f"(floor(time/{nt!r}){shift:+d})"
    terms = []
    for c, m in HELD_HASH[stream * HELD_TERMS:(stream + 1) * HELD_TERMS]:
        x = f"sin({index}*{c!r})*{m!r}"
        terms.append(f"({x}-floor({x}))")
    return f"{HELD_SCALE!r}*({'+'.join(terms)}-{HELD_TERMS / 2.0!r})"


def white_noise(na: float, nt: float, source: str = "trnoise", stream: int = 0, shift: int = 0,
                t_end: float = 0.0) -> str:
    """White noise of RMS ``na`` held ``nt`` seconds, as the ``TRNOISE(...)``
    parameters of an independent source or as the value expression of a held
    B-source. ``t_end`` is the stop time of the deck, for the reach of a held
    source (:func:`held_noise_expression`)."""
    if source == "trnoise":
        return f"TRNOISE({na!r} {nt!r} 0 0)"
    if source == "held":
        return f"{na!r}*{held_noise_expression(nt, stream, shift, t_end)}"
    raise ValueError(f"unknown noise source {source!r}; expected one of {SOURCES}")


def single_pole(t: list[float], y: list[float], fc: float) -> list[float]:
    """Exact unity-DC-gain single-pole (corner ``fc``) response to the
    piecewise-linear input ``(t, y)``; the output starts on the input."""
    w = 2.0 * math.pi * fc
    out = [y[0]]
    x = y[0]
    for i in range(len(t) - 1):
        dt = t[i + 1] - t[i]
        e = math.exp(-w * dt)
        slope = (y[i + 1] - y[i]) / dt
        x = e * x + y[i] * (1.0 - e) + slope * (dt - (1.0 - e) / w)
        out.append(x)
    return out


def rising_crossings(t: list[float], y: list[float], level: float,
                     count: int = CROSSINGS) -> list[float]:
    """The last ``count`` successive rising crossings of ``level``. Fewer is an
    error: a missing required crossing cannot be replaced."""
    edges = crossings(t, y, level, rising=True)
    if len(edges) < count:
        raise ValueError(f"need {count} rising crossings, found {len(edges)}")
    return edges[-count:]


def period_jitter(edge_times: list[float]) -> dict:
    """Sample standard deviation of the adjacent periods, in ps."""
    periods = [b - a for a, b in itertools.pairwise(edge_times)]
    n = len(periods)
    mean = sum(periods) / n if n else float("nan")
    var = sum((p - mean) ** 2 for p in periods) / (n - 1) if n >= 2 else float("nan")
    return {"periods": n, "mean_period_s": mean, "rms_ps": math.sqrt(var) * 1e12}


WANDER_BLOCK = 500


def _sample_sd_ps(values: list[float]) -> float:
    if len(values) < 2:
        return float("nan")
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1)) * 1e12


def period_wander(edge_times: list[float], block: int = WANDER_BLOCK) -> dict:
    """Departure of the adjacent periods of a record from their mean, in ps, as
    three views of the same crossing list: the RMS about the record mean
    (:func:`period_jitter`), the RMS of the adjacent period differences (only
    the cycle-to-cycle part of the departure; a slow wander leaves little
    there) and, per consecutive ``block`` of periods, the standard deviation
    about the block mean and the block mean itself (stationarity). Short
    records retain the available periods and use NaN where a statistic
    cannot be computed."""
    if block < 2:
        raise ValueError("a wander block needs at least two periods")
    periods = [b - a for a, b in itertools.pairwise(edge_times)]
    differences = [b - a for a, b in itertools.pairwise(periods)]
    whole = len(periods) // block * block
    blocks = [periods[k:k + block] for k in range(0, whole, block)]
    return {
        "rms_ps": _sample_sd_ps(periods),
        "adjacent_difference_rms_ps": (
            math.sqrt(sum(d * d for d in differences) / len(differences)) * 1e12
            if differences else float("nan")
        ),
        "block_sd_ps": [_sample_sd_ps(b) for b in blocks],
        "block_mean_ps": [sum(b) / len(b) * 1e12 for b in blocks], "block": block,
    }


def edge_filter_agreement(t: list[float], raw: list[float], edge_times: list[float], level: float) -> dict:
    """Agreement of the two forms of the measurement filter on one run: the
    rising ``level`` crossings ``edge_times`` of the deck-filtered clock
    against those of the digital single-pole filter (:func:`single_pole`)
    applied to the raw exported clock of the same record, as RMS, mean and
    largest differences in ps over the crossings the two share. Match in time
    within a quarter of the shortest observed inter-crossing interval in
    either record. This conservative bound makes the matches one-to-one even
    when a crossing is clipped or missing, so ``edge_times`` is every
    crossing of the record, not the window of a row. If no matches can be
    established, the count is zero and the statistics are NaN."""
    deck = edge_times
    off_deck = crossings(t, single_pole(t, raw, FILTER_FC), level, rising=True)
    bound = min((b - a for edges in (deck, off_deck)
                 for a, b in itertools.pairwise(edges)), default=0.0) / 4.0
    delta = []
    i = j = 0
    while i < len(deck) and j < len(off_deck):
        difference = deck[i] - off_deck[j]
        if abs(difference) < bound:
            delta.append(difference * 1e12)
            i += 1
            j += 1
        elif difference < 0.0:
            i += 1
        else:
            j += 1
    if not delta:
        return {"rms_ps": float("nan"), "mean_ps": float("nan"),
                "max_ps": float("nan"), "crossings": 0}
    count = len(delta)
    mean = sum(delta) / len(delta)
    return {"rms_ps": math.sqrt(sum(d * d for d in delta) / len(delta)), "mean_ps": mean,
            "max_ps": max(abs(d) for d in delta), "crossings": count}


def filter_agreement(t: list[float], raw: list[float], filtered: list[float], level: float) -> dict:
    """:func:`edge_filter_agreement` of the deck-filtered clock ``filtered``,
    from every rising ``level`` crossing of that waveform."""
    return edge_filter_agreement(t, raw, crossings(t, filtered, level, rising=True), level)


def unwrap_phase(values: list[complex]) -> list[float]:
    out = [cmath.phase(values[0])]
    for value in values[1:]:
        p = cmath.phase(value)
        while p - out[-1] > math.pi:
            p -= 2.0 * math.pi
        while p - out[-1] < -math.pi:
            p += 2.0 * math.pi
        out.append(p)
    return out


GRID_RTOL = 1e-3
WANDER_RTOL = 1e-9


def uniform_step(t: list[float], rtol: float = GRID_RTOL) -> float:
    """Sample step of a uniformly sampled record. The demodulator and the PSD
    reader advance a phasor or a bin by one mean step per sample, so a record on
    an adaptive or irregular grid is rejected rather than silently mis-measured.
    Every sample must lie within ``rtol`` of a step, or ``WANDER_RTOL`` of the
    record length when that is larger, of the ideal uniform line. The wider
    line tolerance covers the rounding of exported times and the slow drift of
    this build's interpolated grid (1.2e-10 relative, in steps of 4.2 ps: 4.2 ps
    over a 34 ms export at 2.6 ns), which no demodulator response depends on;
    :func:`to_grid` then puts the samples on the line."""
    if len(t) < 2:
        raise ValueError("need at least two samples")
    step = (t[-1] - t[0]) / (len(t) - 1)
    wander = max(rtol * step, WANDER_RTOL * (t[-1] - t[0]))
    if step <= 0.0 or any(abs(x - (t[0] + i * step)) > wander for i, x in enumerate(t)):
        raise ValueError("record is not on a uniform time grid (export with .options interp or resample)")
    return step


def to_grid(t: list[float], y: list[float]) -> list[float]:
    """``y`` linearly resampled onto the ideal uniform grid of :func:`uniform_step`.
    A record already on it is returned unchanged."""
    step = (t[-1] - t[0]) / (len(t) - 1)
    if len(t) != len(y):
        raise ValueError("need equal-length time and voltage records")
    if all(x == t[0] + i * step for i, x in enumerate(t)):
        return y
    out = []
    for i, value in enumerate(y):
        target = t[0] + i * step
        j = min(max(bisect_right(t, target) - 1, 0), len(t) - 2)
        if t[j] == target or t[j + 1] == t[j]:
            out.append(y[j] if t[j] == target else value)
        else:
            out.append(y[j] + (y[j + 1] - y[j]) * (target - t[j]) / (t[j + 1] - t[j]))
    return out


def _hann(n: int) -> list[float]:
    return [0.5 - 0.5 * math.cos(2.0 * math.pi * i / n) for i in range(n)]


def segment_coefficient(segment: list[float], window: list[float], fs: float, frequency: float) -> complex:
    """The discrete Fourier coefficient of one segment of :func:`phase_segments`
    at ``frequency``, in rad s: what :func:`_segment_psd` takes the squared
    magnitude of. Its squared magnitude is the complex quantity a spectrum of
    the row is read from, before the periodogram's factor."""
    rot = cmath.exp(-2j * math.pi * frequency / fs)
    phasor = 1 + 0j
    acc = 0j
    for value, weight in zip(segment, window):
        acc += value * weight * phasor
        phasor *= rot
    return acc


def _segment_psd(detrended: list[float], window: list[float], fs: float, frequency: float) -> float:
    """One-sided Hann periodogram evaluated at a single positive frequency."""
    return 2.0 * abs(segment_coefficient(detrended, window, fs, frequency)) ** 2 / (fs * sum(w * w for w in window))


def _detrend(values: list[float]) -> list[float]:
    n = len(values)
    sx = n * (n - 1) / 2.0
    sxx = (n - 1) * n * (2 * n - 1) / 6.0
    sp = sum(values)
    sxp = sum(i * v for i, v in enumerate(values))
    slope = (n * sxp - sx * sp) / (n * sxx - sx * sx)
    icpt = (sp - slope * sx) / n
    return [v - icpt - slope * i for i, v in enumerate(values)]


def _mix(t: list[float], y: list[float], carrier: float, t_ref: float, blocks: int) -> tuple[list[complex], float]:
    """Complex envelope filtered on the input grid, then decimated.

    The RF band-pass reduces broadband noise around the clock harmonics.
    Mixing moves the fundamental to DC and the other components to multiples
    of the carrier, including -2 f0 and +/-4 f0. Reject all of them before
    downsampling: rounding the half-period to whole samples would otherwise
    fold detuned harmonics into the phase-noise measurement band.
    """
    n = len(t)
    dt = uniform_step(t)
    if carrier * dt > 0.125 * (1.0 + 1e-9):
        raise ValueError("fewer than 8 samples per carrier cycle")
    mean = sum(y) / n
    step = cmath.exp(-2j * math.pi * carrier * dt)
    phasor = cmath.exp(-2j * math.pi * carrier * (t[0] - t_ref))
    a_lp = math.exp(-2.0 * math.pi * carrier * dt)
    a_hp = math.exp(-2.0 * math.pi * (carrier / 2.0) * dt)
    a_mix = math.exp(-2.0 * math.pi * MIX_FILTER * carrier * dt)
    hp = [0.0] * POLES
    hp_prev = [0.0] * POLES
    pre = [0.0] * POLES
    baseband = [0j] * MIX_POLES
    out: list[complex] = []
    for k, value in enumerate(y):
        v = value - mean
        for j in range(POLES):
            hp[j] = a_hp * (hp[j] + v - hp_prev[j])
            hp_prev[j] = v
            v = hp[j]
        for j in range(POLES):
            pre[j] = a_lp * pre[j] + (1.0 - a_lp) * (v if j == 0 else pre[j - 1])
        m = pre[-1] * phasor
        phasor *= step
        for j in range(MIX_POLES):
            baseband[j] = a_mix * baseband[j] + (1.0 - a_mix) * m
            m = baseband[j]
        if (k + 1) % blocks == 0:
            out.append(m)
    return out, 1.0 / (blocks * dt)


def phase_segments(t: list[float], y: list[float], level: float, offset: float = OFFSET,
                   enbw_max: float = ENBW_MAX, min_spectra: int = MIN_SPECTRA) -> dict:
    """The demodulated record of :func:`phase_noise` before it is read.

    The fields that function returns up to ``spectra``, ``fs_hz``, the
    decimated rate, and ``segments``: the detrended, unwrapped phase of every
    segment :func:`phase_noise` would read, in rad on that rate, before the
    window. :func:`segment_coefficient` reads one at any frequency below
    ``fs_hz / 2``. ``dt_s``, ``fb_hz`` and ``alpha`` are the grid's, for the
    two response corrections of :func:`_read_spectrum`. ``qualified`` here
    asks only the count and the ENBW, which are the record's; what the row
    asks besides is the caller's.
    """
    if len(t) != len(y):
        raise ValueError("need equal-length time and voltage records")
    result = {"carrier_hz": math.nan, "offset_hz": offset, "enbw_hz": math.nan,
              "segment_s": math.nan, "spectra": 0, "qualified": False, "fs_hz": math.nan, "segments": []}
    if len(t) < 2:
        return result
    dt = uniform_step(t)
    edges = crossings(t, y, level, rising=True)
    if len(edges) < 3:
        return result
    carrier = (len(edges) - 1) / (edges[-1] - edges[0])
    blocks = max(1, round(0.5 / (carrier * dt)))
    mixed, fb = _mix(t, to_grid(t, y), carrier, edges[0], blocks)
    fd = 10.0 * offset
    dec = max(1, round(fb / fd))
    fs = fb / dec
    # Pre-decimation low-pass: POLES identical poles at FD_FILTER * f_d. It only
    # has to keep the images above f_d / 2 out of the band; its known response at
    # the offset is divided back out, so it does not shape the estimate.
    fc = FD_FILTER * fs
    alpha = math.exp(-2.0 * math.pi * fc / fb)
    state = [0j] * POLES
    decimated: list[complex] = []
    for k, value in enumerate(mixed):
        for j in range(POLES):
            state[j] = alpha * state[j] + (1.0 - alpha) * (value if j == 0 else state[j - 1])
        if (k + 1) % dec == 0:
            decimated.append(state[-1])
    # Exclude the initialization transient of both cascaded anti-alias
    # filters. Forty time constants per stage settle even the six-pole mixer
    # filter below the numerical phase floor.
    settle_s = FILTER_SETTLE_TAU / (2.0 * math.pi) * (1.0 / (MIX_FILTER * carrier) + 1.0 / fc)
    decimated = decimated[math.ceil(settle_s * fs):]
    # Leave one sample of bandwidth margin for the measured demodulator response.
    n_seg = max(3, math.ceil(HANN_ENBW * fs / enbw_max) + 1)
    spectra = len(decimated) // n_seg
    result.update(carrier_hz=carrier, enbw_hz=HANN_ENBW * fs / n_seg,
                  segment_s=n_seg / fs, spectra=spectra, fs_hz=fs, dt_s=dt, fb_hz=fb, alpha=alpha)
    if spectra < 1 or offset >= fs / 2:
        return result
    result["segments"] = [_detrend(unwrap_phase(decimated[s * n_seg:(s + 1) * n_seg])) for s in range(spectra)]
    result["qualified"] = result["enbw_hz"] <= enbw_max * (1.0 + 1e-9) and spectra >= min_spectra
    return result


def _read_spectrum(record: dict, offset: float) -> tuple[float, float]:
    """``s_phi`` and ``l_dbc_hz``, the spectrum of :func:`phase_noise` at ``offset`` of a record of :func:`phase_segments` that holds segments."""
    fs = record["fs_hz"]
    window = _hann(len(record["segments"][0]))
    total = 0.0
    for seg in record["segments"]:
        total += _segment_psd(seg, window, fs, offset)
    s_phi = total / len(record["segments"])
    # Correct the discrete one-pole power response for each anti-alias stage.
    a_mix = math.exp(-2.0 * math.pi * MIX_FILTER * record["carrier_hz"] * record["dt_s"])
    alpha, fb = record["alpha"], record["fb_hz"]
    s_phi *= (1.0 + 4.0 * a_mix * (math.sin(math.pi * offset * record["dt_s"]) / (1.0 - a_mix)) ** 2) ** MIX_POLES
    s_phi *= (1.0 + 4.0 * alpha * (math.sin(math.pi * offset / fb) / (1.0 - alpha)) ** 2) ** POLES
    return s_phi, 10.0 * math.log10(s_phi / 2.0) if s_phi > 0.0 else -math.inf


def phase_noise(t: list[float], y: list[float], level: float, offset: float = OFFSET,
                enbw_max: float = ENBW_MAX, min_spectra: int = MIN_SPECTRA) -> dict:
    """One-sided phase PSD of the fundamental at ``offset`` by demodulation.

    ``spectra`` counts non-overlapping segments. Their statistical independence
    depends on the source. ``qualified`` is false when the ENBW exceeds ``enbw_max`` or
    fewer than ``min_spectra`` segments fit; the row then stays incomplete.
    """
    record = phase_segments(t, y, level, offset, enbw_max, min_spectra)
    result = {
        **{key: record[key] for key in ("carrier_hz", "offset_hz", "enbw_hz", "segment_s", "spectra")},
        "qualified": False, "s_phi": math.nan, "l_dbc_hz": math.nan, "bins": 0,
    }
    if not record["segments"]:
        return result
    result.update(zip(("s_phi", "l_dbc_hz"), _read_spectrum(record, offset)))
    result.update(bins=1, qualified=record["qualified"])
    return result


def phase_ensemble(records: list[dict], min_spectra: int = MIN_SPECTRA) -> dict:
    """One :func:`phase_noise` estimate from several records of one deck, each
    with its own noise realization: ``s_phi`` is the mean over every segment of
    every record, so a record weighs as many spectra as it holds. All records
    need the offset and segment length of the first; ``qualified`` asks the
    pooled count for ``min_spectra`` and every record for the ENBW limit. The
    caller answers for the independence of the realizations.
    ``standard_error_db`` is the scatter of the record values as a standard
    error of their mean, in dB of the estimate."""
    if len(records) < 2 or any(r["spectra"] < 1 or not math.isfinite(r["s_phi"]) for r in records):
        raise ValueError("an ensemble needs at least two records with a measured spectrum each")
    first = records[0]
    for r in records:
        if r["offset_hz"] != first["offset_hz"] or not math.isclose(r["segment_s"], first["segment_s"], rel_tol=1e-3):
            raise ValueError("the records of an ensemble need one offset and one segment length")
    spectra = sum(r["spectra"] for r in records)
    s_phi = sum(r["s_phi"] * r["spectra"] for r in records) / spectra
    enbw = max(r["enbw_hz"] for r in records)
    spread = sum(((r["s_phi"] - s_phi) * r["spectra"]) ** 2 for r in records)
    error = math.sqrt(spread * len(records) / (len(records) - 1)) / spectra
    return {"records": len(records), "spectra": spectra, "offset_hz": first["offset_hz"], "enbw_hz": enbw,
            "carrier_hz": sum(r["carrier_hz"] for r in records) / len(records), "s_phi": s_phi,
            "l_dbc_hz": 10.0 * math.log10(s_phi / 2.0) if s_phi > 0.0 else -math.inf,
            "standard_error_db": 10.0 * math.log10(1.0 + error / s_phi) if s_phi > 0.0 else math.nan,
            "qualified": spectra >= min_spectra and enbw <= ENBW_MAX * (1.0 + 1e-9)}


def voltage_psd(t: list[float], y: list[float], freqs: list[float], n_seg: int) -> dict[float, float]:
    """Average Hann periodograms of non-overlapping, uniformly sampled segments.
    Map each frequency to the nearest bin, with bin 1 as the minimum."""
    if n_seg < 2 or len(t) != len(y) or len(y) < n_seg:
        raise ValueError("need equal-length time and voltage records with a full segment of at least two samples")
    fs = 1.0 / uniform_step(t)
    y = to_grid(t, y)
    window = _hann(n_seg)
    bins = {f: max(1, round(f * n_seg / fs)) for f in freqs}
    total = dict.fromkeys(bins.values(), 0.0)
    count = len(y) // n_seg
    for s in range(count):
        seg = _detrend(y[s * n_seg:(s + 1) * n_seg])
        for b in total:
            total[b] += _segment_psd(seg, window, fs, b * fs / n_seg)
    return {f: total[b] / count for f, b in bins.items()}


def check_phase_noise(l_dbc_hz: float, qualified: bool, limit: float = L_LIMIT,
                      numerical_floor: float = NUMERICAL_FLOOR, *, enabled: bool = False) -> str:
    """A transient requires affirmative noise-enable evidence to establish the row."""
    if not enabled or not qualified or not math.isfinite(l_dbc_hz) or l_dbc_hz < numerical_floor:
        return "incomplete"
    return "pass" if l_dbc_hz <= limit else "fail"


def _row_excitation(deck: str) -> tuple[bool, bool]:
    """Return (noise enabled on measured circuit, eligible for a row).

    Generated decks explicitly unset ngspice's global notrnoise flag before
    executing tran. A set/unset in the control block takes effect in command
    order; commands after the transient cannot retroactively change its noise.
    """
    trnoise_sources: set[str] = set()
    held_sources: set[str] = set()
    disabled = False
    transient_disabled = None
    in_control = False
    has_dut = False
    for raw in deck.splitlines():
        line = re.split(r";|\s\$", raw, maxsplit=1)[0].strip().lower()
        if not line or line.startswith("*"):
            continue
        fields = line.split()
        command = fields[0]
        if command == ".control":
            in_control = True
        elif command == ".endc":
            in_control = False
        elif in_control:
            if command == "set" and re.search(r"\snotrnoise(?:\s|=|$)", line):
                disabled = True
            elif command == "unset" and ("notrnoise" in fields[1:] or "*" in fields[1:]):
                disabled = False
            elif command in ("tran", "run"):
                transient_disabled = disabled
        elif command.startswith("x") and fields[-1] == "pierce_osc_v1":
            has_dut = True
        elif command in ("vnrc", "bnrc") and fields[1:3] == ["nrc", "0"]:
            # dangling_noise_lines drives an isolated RC used to measure solver damping.
            continue
        elif command[0] in "vi":
            # SPICE scale factors are positive, so the numeric part alone
            # determines whether the white (first) or 1/f (fourth) amplitude
            # is above zero.
            for match in re.finditer(r"\btrnoise\(([^)]*)\)", line):
                values = [re.match(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?", token)
                          for token in match[1].split()]
                if len(values) >= 4 and values[3] and float(values[3][0]) > 0.0:
                    trnoise_sources.add(command)
                elif values and values[0] and float(values[0][0]) > 0.0:
                    trnoise_sources.add(command)
        elif command[0] == "b":
            held = HELD_SOURCE_RE.search(line)
            if held and float(held[1]) > 0.0:
                held_sources.add(command)
    effective_disabled = disabled if transient_disabled is None else transient_disabled
    sources = held_sources if effective_disabled else held_sources | trnoise_sources
    # The isolated RC control was excluded above. Injected devices and
    # resistors also excite the DUT when the crystal source is absent.
    # A DUT deck still lacks end-to-end source calibration.
    return bool(sources), bool(sources) and not has_dut


def noise_enabled(deck: str) -> bool:
    """Whether the measured circuit has active noise excitation."""
    return _row_excitation(deck)[0]


def phase_row(t: list[float], y: list[float], deck: str, level: float, limit: float = L_LIMIT) -> dict:
    """PHASE-NOISE of a clock exported by the supplied straight-line transient deck."""
    result = phase_noise(t, y, level)
    result["spectra_qualified"] = result.pop("qualified")
    result["noise_enabled"], eligible = _row_excitation(deck)
    result["status"] = check_phase_noise(
        result["l_dbc_hz"], result["spectra_qualified"], limit, enabled=eligible,
    )
    return result


def check_period_jitter(rms_ps: float, periods: int, enabled: bool, limit: float = JITTER_LIMIT * 1e12) -> str:
    """Row status. Only a noise-enabled run with the full ``CROSSINGS - 1`` adjacent
    periods can establish the row: interpolation error alone gives a nonzero RMS
    on a noiseless periodic clock."""
    if not enabled or periods < CROSSINGS - 1 or not math.isfinite(rms_ps) or rms_ps < NOISELESS_PS:
        return "incomplete"
    return "pass" if rms_ps <= limit else "fail"


def edge_jitter_row(edge_times: list[float], deck: str, limit: float = JITTER_LIMIT * 1e12) -> dict:
    """PERIOD-JITTER of the filtered clock of a straight-line transient deck
    from its successive rising crossings ``edge_times``.

    Use the last 10,001 crossings when available, so a list already cut to
    that window reads the same. Shorter records report their observed period
    count and remain incomplete.
    """
    result = period_jitter(edge_times[-CROSSINGS:])
    result["noise_enabled"], eligible = _row_excitation(deck)
    result["status"] = check_period_jitter(result["rms_ps"], result["periods"], eligible, limit)
    return result


def jitter_row(t: list[float], y: list[float], deck: str, level: float, limit: float = JITTER_LIMIT * 1e12) -> dict:
    """PERIOD-JITTER of the filtered clock from a straight-line transient deck.

    Use the last 10,001 rising crossings when available. Shorter records
    report their observed period count and remain incomplete.
    """
    return edge_jitter_row(crossings(t, y, level, rising=True), deck, limit)


def relative_change(a: float, b: float) -> float:
    """Absolute change as a fraction of the larger magnitude, zero for two zeros."""
    if a == b == 0.0:
        return 0.0
    return abs(b - a) / max(abs(a), abs(b))


def filter_lines(inp: str = "clk", out: str = "clkf") -> list[str]:
    """Ideal unity-DC-gain single-pole measurement filter from ideal elements."""
    c = 1.0 / (2.0 * math.pi * FILTER_FC)
    return [
        f"Ein nin 0 {inp} 0 1",
        "Rf nin nf 1",
        f"Cf nf 0 {c!r}",
        f"E{out} {out} 0 nf 0 1",
    ]


COINCIDENCE_ATOL = 1e-15


def coincident_breakpoint(nt: float, corner: float) -> bool:
    """True when a ``TRNOISE`` interval boundary falls on a piecewise-linear
    source breakpoint. This ngspice build aborts the transient there with
    ``timestep too small`` while transient noise is enabled: the EN ramp end at
    10 ns with ``NT`` of 1, 0.5 or 2 ns, and the seed release at 1 ns with
    ``NT`` of 0.2 ns. The same deck runs to completion with an interval that
    does not divide the breakpoint. The engine compares the two times, so the
    test is an exact one (1 fs)."""
    if nt <= 0.0 or corner <= 0.0:
        raise ValueError("the noise interval and the breakpoints must be positive")
    return abs(corner - round(corner / nt) * nt) <= COINCIDENCE_ATOL


def check_noise_interval(nt: float, corners: list[float]) -> None:
    """Refuse a ``TRNOISE`` interval that meets any PWL breakpoint of the deck
    (:func:`coincident_breakpoint`); the measurement then has no record."""
    for corner in corners:
        if coincident_breakpoint(nt, corner):
            raise ValueError(
                f"TRNOISE interval {nt!r} s meets PWL breakpoint {corner!r} s; "
                "choose an interval that does not divide it"
            )


HOLD_STEPS_RTOL = 1e-9


def hold_steps(nt: float, tmax: float) -> int:
    """The whole number of maximum solver steps in the hold interval ``nt``;
    refused when it is not one. A held source changes value without a
    breakpoint, so a deck integrated at its maximum step meets every sample
    change at the same place within a step only when the hold is a whole
    number of steps: the changes then act as the sequence delayed by a
    constant fraction of a step. Otherwise a sample lasts a varying number
    of steps and the integrated source is another sequence: at 2.4 steps per
    hold a sample lasts two steps or three, which puts a component 13.8 dB
    under the sequence, uncorrelated with it, in the band and raises the level
    by 0.18 dB (:func:`flicker_step_check` reads -12 to -14 dB there, and a
    level within 0.04 dB of the closed form at 2 and at 6 steps per hold)."""
    if not nt > 0.0 or not tmax > 0.0:
        raise ValueError("the hold interval and the maximum step must be positive")
    ratio = nt / tmax
    steps = round(ratio)
    if steps < 1 or abs(ratio - steps) > HOLD_STEPS_RTOL * steps:
        raise ValueError(f"the hold interval {nt!r} s is {ratio:.6g} maximum steps of {tmax!r} s: "
                         "a deck integrated at its maximum step needs a whole number")
    return steps


def check_export_grid(tstep: float, tmax: float) -> None:
    """Require the tested timestep limit for DUT decks using ``interp``: the
    export step is at least the solver's maximum step. A finer export step is
    not a finer record: with ``tstep`` under ``tmax`` this engine returns
    an output vector that stops early and ends in one point at ``tstop``,
    and a slice of it by index reads the wrong span."""
    if not 0.0 < tmax <= tstep < math.inf:
        raise ValueError(f"maximum timestep {tmax!r} s must be positive and at most the export step {tstep!r} s")


def crystal_noise_lines(fixture: dut.Fixture, temp_c: float, nt: float, source: str = "trnoise",
                        stream: int = 0, seed_a: float = dut.I_SEED, shift: int = 0,
                        t_end: float = 0.0, psd_scale: float = 1.0) -> list[str]:
    """The harness crystal with the motional resistor's thermal noise: a white
    source of one-sided PSD ``4 k T R_m`` and RMS :func:`trnoise_na` in series
    with ``Rm``, as a ``TRNOISE`` voltage source or a held B-source. ``seed_a``
    is the seed current of :func:`harness.dut.crystal_lines`, ``shift`` the
    index shift of a held source and ``t_end`` the stop time of the deck that
    reads it (:func:`held_noise_expression`). ``psd_scale`` multiplies the
    source's PSD, as it does every source of the deck (:func:`dut_settling_deck`)."""
    if shift and source != "held":
        raise ValueError("only a held source has an index shift")
    _check_psd_scale(psd_scale)
    na = trnoise_na(psd_scale * thermal_psd(fixture.r_m, temp_c), nt)
    noise = white_noise(na, nt, source, stream, shift, t_end)
    card = f"Vnrm n2 nrm DC 0 {noise}" if source == "trnoise" else f"Bnrm n2 nrm V = {noise}"
    seeded = seed_a != dut.I_SEED
    return [
        f"Lm xin n1 {fixture.l_m!r} ic={seed_a if seeded else 0!r}",
        f"Cm n1 n2 {fixture.c_m!r}",
        card,
        f"Rm nrm xout {fixture.r_m!r}",
        f"C0 xin xout {fixture.c_0!r}",
        *([] if seeded else [f"Iseed n1 xin PWL(0 {dut.I_SEED!r} {dut.T_RELEASE!r} 0)"]),
    ]


def dangling_noise_lines(na: float, nt: float, source: str = "trnoise", stream: int = 0,
                         t_end: float = 0.0) -> list[str]:
    """A white noise source of RMS ``na`` into an RC that is connected to
    nothing else: the noise of a deck that leaves the crystal noiseless.
    ``t_end`` is the stop time of the deck (:func:`held_noise_expression`)."""
    noise = white_noise(na, nt, source, stream, t_end=t_end)
    card = f"Vnrc nrc 0 DC 0 {noise}" if source == "trnoise" else f"Bnrc nrc 0 V = {noise}"
    return [card, "Rnrc nrc nrcf 1e3", "Cnrc nrcf 0 1e-9"]


@dataclass(frozen=True)
class Plant:
    """A planted white voltage source in series with the motional branch of
    the crystal, the ``plant`` of the DUT decks: ``psd`` is its one-sided
    low-frequency PSD in V^2/Hz, on the held ``stream`` at the index
    ``shift``. It is the source of the crystal's own ``Rm``
    (:func:`crystal_noise_lines`) at a level of the record's choosing. Near
    the carrier a current sideband of such a source is half amplitude and
    half phase; the amplitude half is rejected by the oscillation and the
    phase half is :func:`planted_phase_psd`, which needs the fixture and the
    motional current alone."""

    psd: float
    stream: int = 0
    shift: int = 0

    def __post_init__(self) -> None:
        if not math.isfinite(self.psd) or self.psd <= 0.0:
            raise ValueError(f"the plant needs a positive finite PSD, not {self.psd!r} V^2/Hz")
        if not 0 <= self.stream < HELD_STREAMS or isinstance(self.stream, bool):
            raise ValueError(f"stream {self.stream!r} is outside 0..{HELD_STREAMS - 1}")
        if not isinstance(self.shift, int) or isinstance(self.shift, bool) or self.shift < 0:
            raise ValueError("the plant's sequence shift must be a non-negative integer number of samples")


def planted_phase_psd(psd: float, offset: float, fixture: dut.Fixture, i_peak: float) -> float:
    """One-sided phase PSD in rad^2/Hz at ``offset`` from the carrier, of a
    series voltage source of one-sided PSD ``psd`` (V^2/Hz) in the motional
    branch of a crystal whose peak motional current is ``i_peak``. Beyond the
    resonator's half-width the source drives the branch through the slope of
    its reactance, ``4 pi f L_m``, and half of what it drives is quadrature:
    ``S / (8 pi^2 f^2 L_m^2 I^2)``, white frequency noise, whose phase
    spectrum falls as ``1 / f^2``. The crystal's own source is the ``Rm``
    row of the record's section 31, and the AC bench there agrees with this
    to 0.01 dB."""
    if not offset > 0.0 or not math.isfinite(offset):
        raise ValueError(f"the offset {offset!r} Hz must be positive and finite")
    if not i_peak > 0.0 or not math.isfinite(i_peak):
        raise ValueError(f"the peak motional current {i_peak!r} A must be positive and finite")
    return psd / (8.0 * math.pi ** 2 * offset ** 2 * fixture.l_m ** 2 * i_peak ** 2)


def plant_psd(s_phi: float, offset: float, fixture: dut.Fixture, i_peak: float) -> float:
    """The series PSD of a :class:`Plant` whose phase PSD is ``s_phi`` at
    ``offset`` (:func:`planted_phase_psd` inverted)."""
    if not s_phi > 0.0 or not math.isfinite(s_phi):
        raise ValueError(f"the planted phase PSD {s_phi!r} rad^2/Hz must be positive and finite")
    return s_phi * 8.0 * math.pi ** 2 * offset ** 2 * fixture.l_m ** 2 * i_peak ** 2


def plant_lines(crystal: list[str], plant: Plant, nt: float, t_end: float = 0.0) -> list[str]:
    """The crystal lines of a deck with the plant in series with ``Rm``, as a
    held white B-source across the new node ``npl``. ``nt`` is the hold of
    the deck and ``t_end`` its stop time (:func:`held_noise_expression`)."""
    out: list[str] = []
    for line in crystal:
        fields = line.split()
        if fields[0] != "Rm":
            out.append(line)
            continue
        noise = white_noise(trnoise_na(plant.psd, nt), nt, "held", plant.stream, plant.shift, t_end)
        out += [f"Bplant {fields[1]} npl V = {noise}", f"Rm npl {' '.join(fields[2:])}"]
    if sum(line.startswith("Bplant ") for line in out) != 1:
        raise ValueError("the crystal lines need exactly one motional resistor to put the plant in series with")
    return out


@dataclass(frozen=True)
class Modulation:
    """A sinusoidal modulation of the motional branch's own impedance, the
    known perturbation of a deterministic deck: at ``fm_hz`` the motional
    resistor is ``Rm (1 + r cos 2 pi fm t)`` or the motional inductor
    ``Lm (1 + l cos 2 pi fm t)``, never both. Each is a series voltage of the
    branch in step with the motional current: ``r cos(2 pi fm t) Rm i``, in
    phase with it, and ``l cos(2 pi fm t) Lm di/dt``, in quadrature. Beyond
    the resonator's half-width the current's envelope is the integral of the
    voltage's (:func:`response`): the resistor's modulation is the
    oscillation's amplitude perturbed alone, the inductor's its phase, and
    each is one half of the plant of :class:`Plant` at a known level and rate."""

    fm_hz: float
    r: float = 0.0
    l: float = 0.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.fm_hz) or self.fm_hz <= 0.0:
            raise ValueError(f"the modulation needs a positive finite rate, not {self.fm_hz!r} Hz")
        for name, depth in (("r", self.r), ("l", self.l)):
            if not math.isfinite(depth) or not (depth == 0.0 or 0.0 < abs(depth) < 1.0):
                raise ValueError(f"the modulation's {name} = {depth!r} must be zero or a fraction of the element within (-1, 1)")
        if (self.r == 0.0) == (self.l == 0.0):
            raise ValueError("a modulation scales the motional resistor or its inductor, one of them")

    def response(self, fixture: dut.Fixture, carrier: float) -> tuple[float, float]:
        """The first-order response of the motional current to the modulation beyond the resonator's half-width:
        through the slope of the branch's reactance, ``4 pi f L_m`` (:func:`planted_phase_psd`), the envelope of
        the current is the integral of the voltage's, so an in-phase voltage modulates its *amplitude* and a
        quadrature one its *phase*, each by the voltage's peak over the slope, a quarter turn behind the
        modulation. The peak fractional amplitude modulation when the resistor is modulated, or the peak phase
        modulation in rad when the inductor is, at a carrier of ``carrier``; the other is zero."""
        slope = 4.0 * math.pi * self.fm_hz * fixture.l_m
        if self.r:
            return 0.0, self.r * fixture.r_m / slope
        return self.l * math.tau * carrier / (4.0 * math.pi * self.fm_hz), 0.0


def modulation_lines(crystal: list[str], mod: Modulation) -> list[str]:
    """The crystal lines of a deck with the motional resistor or inductor modulated: the element keeps its own
    first node and a B-source in series with it adds ``depth * cos(2 pi fm t)`` times the element's own voltage,
    read across the element, so the branch sees the element scaled by ``1 + depth cos(2 pi fm t)``."""
    out: list[str] = []
    placed = 0
    rate = f"{math.tau * mod.fm_hz!r}"
    for line in crystal:
        fields = line.split()
        element, a, b = fields[0], fields[1], fields[2]
        depth = {"Rm": mod.r, "Lm": mod.l}.get(element, 0.0)
        if not depth:
            out.append(line)
            continue
        inner = f"nmod{element[0].lower()}"
        placed += 1
        out += [f"{element} {a} {inner} {' '.join(fields[3:])}",
                f"Bmod{element[0].lower()} {inner} {b} V = {depth!r} * cos({rate} * time) * v({a}, {inner})"]
    if placed != 1 or sum(line.startswith(("Bmodr ", "Bmodl ")) for line in out) != 1:
        raise ValueError("the crystal lines need the motional resistor or inductor the modulation scales")
    return out


def _control(extra: list[str], tran: str, exports: list[str], seed: int, digits: int = 10) -> list[str]:
    return [
        ".control", f"set numdgt={digits}", "set noaskquit", "set num_threads=1",
        "set wr_singlescale", f"setseed {seed}", "unset notrnoise", *extra, f"tran {tran}", *exports, ".endc", ".end", "",
    ]


def johnson_deck(r: float, c: float, nt: float, t_end: float, temp_c: float, seed: int = SEED,
                 source: str = "trnoise", stream: int = 0, export_step: float | None = None,
                 tmax: float | None = None) -> str:
    """``kT / C`` known answer: the white source calibrated to ``4 k T R`` must
    charge ``C`` to variance ``k T / C`` and show that PSD at low frequency.
    ``export_step`` (default ``nt / 2``) and ``tmax`` (default ``nt``) set the
    ``linearize`` grid and the solver step: a held source exported well inside
    its interval shows the zero-order hold's spectral roll-off on the source
    node."""
    na = trnoise_na(thermal_psd(r, temp_c), nt)
    noise = white_noise(na, nt, source, stream, t_end=t_end)
    card = f"Vn n1 0 DC 0 {noise}" if source == "trnoise" else f"Bn n1 0 V = {noise}"
    return "\n".join([
        "* Johnson noise of R in C via TRNOISE -- GENERATED by sim/harness/noise.py",
        card,
        f"Rn n1 n3 {r!r}",
        f"Cn n3 0 {c!r}",
        f".temp {temp_c!r}",
        *_control([], f"{nt / 2 if export_step is None else export_step!r} {t_end!r} 0 {nt if tmax is None else tmax!r} uic",
                  ["linearize v(n3) v(n1)", "wrdata ktc.txt v(n3) v(n1)"], seed),
    ])


def planted_phase_deck(s_phi: float, f0: float, vdd: float, nt: float, t_end: float, seed: int = SEED,
                       source: str = "trnoise", stream: int = 0,
                       extra_vectors: tuple[str, ...] = (), *, shift: int = 0) -> str:
    """The specification's planted PHASE-NOISE control: an ideal clock whose
    phase has one-sided PSD ``s_phi`` well below the carrier. As in the hermetic
    control, four poles at f0/4 band-limit the phase modulation before mixing,
    so noise around twice the carrier cannot masquerade as baseband phase noise.
    ``extra_vectors`` are exported beside the clock (the noise source ``nk``
    and the phase modulation ``np4`` diagnose the injected noise itself).
    For a held source, ``shift`` selects its starting index as in the DUT."""
    na = math.sqrt(s_phi / (2.0 * nt))
    if shift and source != "held":
        raise ValueError("an index shift requires a held source")
    noise = white_noise(na, nt, source, stream, shift, t_end)
    card = f"Vwn nk 0 DC 0 {noise}" if source == "trnoise" else f"Bwn nk 0 V = {noise}"
    # Buffered unity-gain RC sections keep the planted phase PSD flat around
    # the measurement offset without injecting wideband phase modulation.
    c = 1.0 / (2.0 * math.pi * (f0 / 4.0))
    phase_filter = []
    for i in range(POLES):
        inp = "nk" if i == 0 else f"np{i}"
        phase_filter.extend([
            f"Epn{i} nb{i} 0 {inp} 0 1",
            f"Rpn{i} nb{i} np{i + 1} 1",
            f"Cpn{i} np{i + 1} 0 {c!r}",
        ])
    # Leave margin for the carrier estimated from noisy, interpolated edges.
    tstep = 1.0 / (PLANTED_EXPORT_PER_CYCLE * f0)
    return "\n".join([
        "* Planted white phase noise on an ideal clock -- GENERATED by sim/harness/noise.py",
        card,
        *phase_filter,
        f"Bosc out 0 V = {vdd / 2!r} + {vdd / 2!r}*sin(2*pi*{f0!r}*time + V(np{POLES}))",
        ".options interp",
        *_control([], f"{tstep!r} {t_end!r} 0 {min(nt, tstep / 4.0)!r}",
                  ["wrdata pn.txt " + " ".join(["v(out)", *extra_vectors])], seed),
    ])


def dut_noise_deck(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str], nt: float,
                   t_end: float, tmax_per_cycle: int = EXPORT_PER_CYCLE, seed: int = SEED,
                   source: str = "trnoise", stream: int = 0, jitter_filter: str = "deck",
                   injection: Injection | None = None) -> str:
    """Noise-enabled transient of the candidate: the harness DUT deck of
    ``sim/harness/dut.py`` with EN held high, the motional-resistor noise source
    (a ``TRNOISE`` source, or a held B-source with ``source="held"``) and the
    200 MHz measurement filter on CLK_OUT (50 fF). The export grid is
    ``EXPORT_PER_CYCLE`` samples per nominal period. ``jitter_filter`` is
    ``"deck"`` for that filter, or ``"digital"`` to leave it out of the deck
    and export the raw clock alone, for :func:`single_pole` to filter.
    ``injection`` (:func:`dut_injection`) adds the transient noise sources of
    the candidate's own MOS instances and resistors. A held source is refused
    when the record to ``t_end`` takes it past the engine's turn count
    (:func:`check_held_reach`)."""
    _check_filter(jitter_filter)
    tstep = fixture.t_cycle / EXPORT_PER_CYCLE
    tmax = fixture.t_cycle / tmax_per_cycle
    check_export_grid(tstep, tmax)
    if source == "trnoise":
        check_noise_interval(nt, [dut.T_RELEASE, dut.T_RAMP, t_end])
    sources = injection.deck_metadata(dut_lines, condition.temp_c, nt, crystal=True) if injection else ""
    if injection is not None:
        injection.check_scale(1.0)
        injection.check_step(tmax)
        injection.check_reach(t_end)
    return "\n".join([
        f"* pierce_osc noise {fixture.name} {condition.id} -- GENERATED by sim/harness/noise.py",
        (
            f"* dut=pierce_osc_v1 mos={dut.MOS_SECTIONS[condition.process]} "
            f"passives={','.join(dut.PASSIVE_SECTIONS)} nt={nt!r}"
            + ("" if source == "trnoise" else f" source={source}")
            + ("" if jitter_filter == "deck" else f" jitter_filter={jitter_filter}")
            + sources
        ),
        *dut.model_lines(condition),
        f".param vdd_val={condition.vdd!r}",
        *(dut_lines if injection is None else injection.dut_lines),
        "VDD vdd 0 {vdd_val}",
        f"VEN en 0 PWL(0 0 {dut.T_RAMP!r} {{vdd_val}} {t_end!r} {{vdd_val}})",
        "X1 vdd 0 xin xout en clk pierce_osc_v1",
        *crystal_noise_lines(fixture, condition.temp_c, nt, source, stream, t_end=t_end),
        *(() if injection is None else injection.lines),
        *dut.load_lines(fixture),
        "Rload clk 0 1e9",
        *(filter_lines() if jitter_filter == "deck" else []),
        ".options method=trap interp",
        *_control(["op", "print v(vdd)"],
                  f"{tstep!r} {t_end!r} 0 {tmax!r}",
                  # interp writes TSTOP even when it lies between grid points.
                  ["linearize " + ("v(clk) v(clkf)" if jitter_filter == "deck" else "v(clk)"),
                   "wrdata clk.txt " + ("v(clk) v(clkf)" if jitter_filter == "deck" else "v(clk)")],
                  seed),
    ])


def settling_windows(t_en_fall: float, step: float, fixture: dut.Fixture,
                     cycles: int = dut.WINDOW_CYCLES) -> list[tuple[float, float]]:
    """``(from, to)`` intervals of ``cycles`` nominal periods ending at each
    multiple of ``step`` before ``t_en_fall``, earliest first."""
    width = cycles * fixture.t_cycle
    return [(k * step - width, k * step) for k in range(1, int(t_en_fall / step) + 1)
            if k * step - width > 0.0]


JIT_CYCLES = 10_050
# Where the 200 MHz measurement filter of the PERIOD-JITTER row acts. "deck"
# builds it from ideal elements in the simulator deck: it smooths the clock
# edge before the export, which is what lets the 40-samples-per-cycle record
# resolve the crossing, and it perturbs the solver's step pattern (noise
# qualification record, sections 13 and 15). "digital" leaves it out of the
# deck: the raw clock is exported alone and the exact single-pole response
# (:func:`single_pole`) is applied afterwards, which separates that
# perturbation from digital filtering of the exported waveform. Digital
# filtering cannot recover the shape of an unresolved edge (section 16).
FILTERS = ("deck", "digital")


def _check_filter(jitter_filter: str) -> None:
    if jitter_filter not in FILTERS:
        raise ValueError(f"unknown measurement filter {jitter_filter!r}; expected one of {FILTERS}")


# The seed that puts the candidate on its settled limit cycle at once. The
# harness seed (``dut.I_SEED``, 0.5 nA) starts the ring at the noise floor,
# and the envelope then grows at the deterministic rate of about 5,500 /s:
# the swing passes 0.7 V at 1 ms, 3.6 V at 2 ms and is within 0.1 % of its
# final 4.631 V at 5 ms (noise qualification record, sections 11 and 20). A
# seed of the settled peak motional current starts it at the amplitude it
# would have reached: a series RLC at resonance carries its whole energy in
# the inductor when its current peaks and the capacitor voltages cross zero.
# ``SETTLED_IRMS_A`` is the mean motional RMS current of the last two windows
# of the settled deterministic ``T/100`` deck at nominal N, 2.737075 and
# 2.737086 mA (section 21); the seed is its peak, sqrt(2) times the RMS. It
# sets the inductor's ``ic`` under ``uic``. Section 23 compares this start
# with the seed-source transient that developed a high crystal voltage.
SETTLED_IRMS_A = 2.7370805e-3
SETTLED_SEED_A = math.sqrt(2.0) * SETTLED_IRMS_A


def settled_seed() -> float:
    """The seed current that starts the candidate at its settled amplitude
    (:data:`SETTLED_SEED_A`)."""
    return SETTLED_SEED_A


# The tolerances the ``solver`` of a DUT deck can set: ``trtol``, the factor
# (7 by default) by which ngspice lets a step exceed its truncation-error
# estimate, and ``chgtol``, the charge under which that estimate stops being
# relative to the charge (1e-14 C by default, 3 fF at 3.3 V); ``reltol``,
# ``abstol`` and ``vntol``, the relative bound of every step (1e-3 by default)
# and its floors in A (1e-12) and in V (1e-6); and ``maxord``, the order of
# the Gear method (2 by default).
SOLVER_OPTIONS = ("chgtol", "trtol", "reltol", "abstol", "vntol", "maxord")
# The integration rules ngspice-47 accepts in ``method``: the trapezoidal rule
# (the default), Gear's method of order up to ``maxord``, and the trapezoidal
# rule without its switch to Gear.
SOLVER_METHODS = ("trap", "gear", "traponly")


def solver_line(solver: dict[str, float] | None) -> str:
    """The ``.options`` line of a DUT deck: the integration method of
    ``solver`` (the trapezoidal rule unless it says otherwise), exports
    interpolated onto the output grid, and the tolerances of ``solver``."""
    if unknown := set(solver or {}) - {*SOLVER_OPTIONS, "method"}:
        raise ValueError(f"unknown solver options {sorted(unknown)}; expected {(*SOLVER_OPTIONS, 'method')}")
    method = (solver or {}).get("method", "trap")
    if method not in SOLVER_METHODS:
        raise ValueError(f"unknown integration method {method!r}; expected one of {SOLVER_METHODS}")
    return (f".options method={method} interp"
            + "".join(f" {name}={value!r}" for name, value in (solver or {}).items() if name != "method"))


# What the exports and measurements of a settling deck read.
SETTLING_VECTORS = ("v(xin)", "v(xout)", "v(clk)", "i(lm)", "i(vdd)")


def dut_settling_deck(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str],
                      t_en_fall: float, t_end: float, windows: list[tuple[float, float]],
                      nt: float | None = None, tmax_per_cycle: int = 40, jit_cycles: int = 0,
                      seed: int = SEED, source: str = "trnoise", stream: int = 0,
                      dangling: bool = False, node_vectors: tuple[str, ...] = (),
                      jitter_filter: str = "deck", injection: Injection | None = None,
                      jit_per_cycle: int | None = None, seed_a: float = dut.I_SEED,
                      shift: int = 0, save_exports: bool = False,
                      solver: dict[str, float] | None = None, plant: Plant | None = None,
                      psd_scale: float = 1.0, modulation: Modulation | None = None) -> str:
    """Physical-Q enable transient of the candidate with EN held until
    ``t_en_fall``: the feasibility deck of :mod:`harness.dut` at a longer
    enabled interval. The simulator measures the swing and motional RMS current
    in each ``windows`` interval, so a long record exports only the fine record
    of the last ``SS_CYCLES`` nominal periods before EN falls (``ss.txt``:
    differential crystal voltage, motional current, CLK_OUT, feed current; the
    block of :func:`harness.dut.fine_window_lines` the feasibility deck uses).
    ``nt`` adds the motional-resistor thermal noise; without it the crystal is
    noiseless. Device and resistor injection is independent of the crystal.
    ``source`` selects the ``TRNOISE`` source or the held B-source (:func:`held_noise_expression`). ``dangling`` puts that source
    into an RC connected to nothing else instead of the crystal, so the
    numerical effect of the noise alone can be measured. ``jit_cycles`` adds
    the 200 MHz measurement filter on CLK_OUT and exports the last
    ``jit_cycles`` nominal periods of CLK_OUT and the filtered clock
    (``jit.txt``) for the period-jitter row. ``jitter_filter`` is ``"deck"``
    for that filter, or ``"digital"`` to leave the filter out of the deck and
    export the raw clock alone: :func:`settling_result` then filters the
    exported record. ``jit_per_cycle`` is the export grid in samples per
    nominal period. Its minimum and default is ``dut.SAMPLES_PER_CYCLE`` (40).
    Every export, including ``jit.txt`` and ``ss.txt``, uses that grid. The
    solver's step is ``tmax_per_cycle`` either way; the grid is what the
    exported edges are read from, and it cannot be finer than the step
    (:func:`check_export_grid`), so the finest grid of a ``T/100`` deck is
    100 samples per period. ``node_vectors`` are node voltages of the same
    ``ss.txt`` interval exported to ``nodes.txt`` (the settled trajectory the
    switching biases of :func:`switching_noise` are sampled from).
    ``injection`` (:func:`dut_injection`) adds the transient noise sources of
    the candidate's own MOS instances and resistors. ``seed_a`` is the seed
    current of the motional inductor: the harness default leaves the deck as
    it was, and any other value (:func:`settled_seed` is one that starts the
    ring at its settled amplitude) is the inductor's ``ic`` for a transient
    run with ``uic`` (:func:`harness.dut.crystal_lines`); the deck's metadata
    line records such a seed. ``shift`` is the realization of the held sources:
    the index shift of the crystal's, and the one ``injection`` was built at.
    A held source is refused when the record to ``t_end`` takes it past the
    engine's turn count (:func:`check_held_reach`).
    ``save_exports`` keeps only the vectors the exports read. Without it the
    engine holds every node of the deck at every output point: some 500
    vectors with every source, 40 GB for two milliseconds at ``T/200``.
    ``solver`` sets simulator tolerances (:data:`SOLVER_OPTIONS`) beside the
    integration method and prints the accepted and rejected step counts after
    the run; without it the engine's defaults hold. ``plant`` (:class:`Plant`)
    puts a held white voltage source of a known PSD in series with the
    crystal's ``Rm``: a phase noise of :func:`planted_phase_psd`, for the
    planted control of the row on the candidate. It needs ``nt``, and the
    deck's metadata line records it. ``psd_scale`` multiplies the one-sided
    PSD of every noise source of the deck, the crystal's and each injected
    one (:func:`dut_injection` builds the injection at the same scale, or the
    deck is refused), and the header records it (:func:`source_psd_scale`):
    the same deck at a fraction of its sources' level is the amplitude
    control of a reading, and never a row. A ``plant`` is a known source the
    scale does not reach, so the two together are refused. ``modulation``
    (:class:`Modulation`) scales the motional resistor or inductor sinusoidally
    at a known rate, the known perturbation of a deterministic deck; the
    deck's metadata line records it."""
    _check_filter(jitter_filter)
    _check_psd_scale(psd_scale)
    if psd_scale != 1.0 and (nt is None or dangling):
        raise ValueError("the source PSD scale needs the crystal's source in the deck")
    if psd_scale != 1.0 and plant is not None:
        raise ValueError("the source PSD scale does not reach a planted source; a deck carries one or the other")
    if not math.isfinite(seed_a) or seed_a <= 0.0:
        raise ValueError(f"the seed current {seed_a!r} A must be positive and finite")
    if jit_per_cycle is not None and jit_cycles <= 0:
        raise ValueError("an export grid of its own needs a positive jit_cycles")
    per_cycle = dut.SAMPLES_PER_CYCLE if jit_per_cycle is None else jit_per_cycle
    if per_cycle < dut.SAMPLES_PER_CYCLE:
        raise ValueError(f"need at least {dut.SAMPLES_PER_CYCLE} exported samples per cycle")
    tstep = fixture.t_cycle / per_cycle
    tmax = fixture.t_cycle / tmax_per_cycle
    check_export_grid(tstep, tmax)
    n_en = round(t_en_fall / tstep)
    first = n_en - dut.SS_CYCLES * per_cycle
    if plant is not None and (nt is None or source != "held"):
        raise ValueError("a plant is a held source and needs the deck's hold interval `nt` with source 'held'")
    if nt is None:
        crystal = dut.crystal_lines(fixture, seed_a)
        extra: list[str] = []
    elif dangling:
        crystal = dut.crystal_lines(fixture, seed_a)
        extra = dangling_noise_lines(RING_DANGLING_NA, nt, source, stream, t_end=t_end)
    else:
        crystal = crystal_noise_lines(fixture, condition.temp_c, nt, source, stream, seed_a, shift, t_end=t_end,
                                      psd_scale=psd_scale)
        extra = []
    if plant is not None:
        crystal = plant_lines(crystal, plant, nt, t_end)
    if modulation is not None:
        crystal = modulation_lines(crystal, modulation)
    if nt is not None and source == "trnoise":
        check_noise_interval(nt, [dut.T_RELEASE, dut.T_RAMP, t_en_fall, t_en_fall + dut.T_RAMP, t_end])
    measures = [
        f"meas tran {name}_{k} {function} vd_or_im from={lo!r} to={hi!r}".replace("vd_or_im", signal)
        for k, (lo, hi) in enumerate(windows)
        for name, function, signal in (("vmax", "MAX", "vd"), ("vmin", "MIN", "vd"),
                                       ("irms", "RMS", "im"))
    ]
    jit = []
    if jit_cycles:
        nj = n_en - jit_cycles * per_cycle
        deck_filter = jitter_filter == "deck"
        jit = [f"let clkj = v(clk)[{nj},{n_en}]",
               *([f"let clkfj = v(clkf)[{nj},{n_en}]"] if deck_filter else []),
               f"let tj = time[{nj},{n_en}]", "setscale tj",
               "wrdata jit.txt clkj" + (" clkfj" if deck_filter else ""), "setscale ts"]
    sources = ""
    if injection is not None:
        injection.check_scale(psd_scale)
        sources = injection.deck_metadata(dut_lines, condition.temp_c, nt, crystal=nt is not None and not dangling,
                                          shift=shift)
        injection.check_step(tmax)
        injection.check_reach(t_end)
    aliases = [node_alias(node) for node in node_vectors]
    if len(set(aliases)) != len(aliases):
        raise ValueError("node vectors need distinct aliases")
    nodes = [line for node, alias in zip(node_vectors, aliases)
             for line in (f"let {alias} = v({node})[{first},{n_en}]",)]
    if node_vectors:
        nodes.append("wrdata nodes.txt " + " ".join(aliases))
    saved = []
    if save_exports:
        filtered = ["v(clkf)"] if jit_cycles and jitter_filter == "deck" else []
        saved = [" ".join(["save", *SETTLING_VECTORS, *filtered, *(f"v({node})" for node in node_vectors)])]
    return "\n".join([
        f"* pierce_osc settling {fixture.name} {condition.id} -- GENERATED by sim/harness/noise.py",
        f"* dut=pierce_osc_v1 mos={dut.MOS_SECTIONS[condition.process]} "
        f"passives={','.join(dut.PASSIVE_SECTIONS)} nt={nt!r}"
        + ("" if source == "trnoise" else f" source={source}{' dangling' if dangling else ''}")
        + ("" if jitter_filter == "deck" else f" jitter_filter={jitter_filter}")
        + ("" if seed_a == dut.I_SEED else f" seed={seed_a!r} uic")
        + ("" if jit_per_cycle is None else f" jit_per_cycle={per_cycle}")
        + (f" source_shift={shift}" if shift else "")
        + (f" plant_psd={plant.psd!r} plant_stream={plant.stream} plant_shift={plant.shift}" if plant is not None else "")
        + (f" modulation_fm={modulation.fm_hz!r} modulation_r={modulation.r!r} modulation_l={modulation.l!r}"
           if modulation is not None else "")
        + (f" source_psd_scale={psd_scale!r}" if psd_scale != 1.0 else "") + sources,
        *dut.model_lines(condition),
        f".param vdd_val={condition.vdd!r}",
        *(dut_lines if injection is None else injection.dut_lines),
        "VDD vdd 0 {vdd_val}",
        f"VEN en 0 PWL(0 0 {dut.T_RAMP!r} {{vdd_val}} {t_en_fall!r} {{vdd_val}} "
        f"{t_en_fall + dut.T_RAMP!r} 0 {t_end!r} 0)",
        "X1 vdd 0 xin xout en clk pierce_osc_v1",
        *crystal,
        *extra,
        *(() if injection is None else injection.lines),
        *dut.load_lines(fixture),
        "Rload clk 0 1e9",
        *(filter_lines() if jit_cycles and jitter_filter == "deck" else []),
        solver_line(solver),
        *_control(["op", "print v(vdd)", *saved],
                  f"{tstep!r} {t_end!r} 0 {tmax!r}" + ("" if seed_a == dut.I_SEED else " uic"),
                  [*(["rusage all"] if solver else []), "let vd = v(xin,xout)", "let im = i(lm)", *measures,
                   *dut.fine_window_lines(first, n_en), *jit, *nodes],
                  seed),
    ])


def settling_result(log: str, directory: Path, deck: str, condition: dut.Condition,
                    fixture: dut.Fixture) -> dict:
    """Read back a :func:`dut_settling_deck` run from ``directory``: the
    swing and motional RMS current of every measured window (``trajectory``),
    the adjacent-window stability (:func:`harness.dut.stability`) of the fine
    record, the clock of the last window (duty, levels, frequency, feed
    current) and, when ``jit.txt`` is present, the PERIOD-JITTER row of the
    filtered clock (:func:`jitter_row`) and the wander of its periods
    (:func:`period_wander`). A two-column ``jit.txt`` carries the
    deck-filtered clock beside the raw one, and ``filter_agreement`` compares
    it with the digital filter of the raw record; a one-column record
    (``jitter_filter="digital"``) is filtered digitally. The rising crossings
    of the filtered clock are interpolated once: the agreement matches every
    one of them, and the row and its wander share the last 10,001, or all of
    a shorter record."""
    measures = dut.parse_measures(log)
    trajectory = []
    k = 0
    while f"vmax_{k}" in measures and f"vmin_{k}" in measures and f"irms_{k}" in measures:
        trajectory.append({"window": k, "vpp": measures[f"vmax_{k}"] - measures[f"vmin_{k}"],
                           "irms": measures[f"irms_{k}"]})
        k += 1
    t, columns = parse_wrdata(directory / "ss.txt")
    vd, im, clk, ivdd = columns
    cycles = dut.per_cycle(t, vd, im, ivdd)
    clocks = dut.clock_cycles(t, clk, condition.vdd)
    stability = dut.stability(cycles, clocks)
    window = dut.motional_window(cycles)
    last = clocks[-dut.WINDOW_CYCLES:]
    rises = [c["t_rise"] for c in last]
    result = {
        "condition": condition.as_dict(), "fixture": fixture.name, "trajectory": trajectory,
        "stability": stability, "settled": bool(stability["ok"]),
        "fine_record": {"first_s": t[0], "last_s": t[-1], "cycles": len(cycles)},
        "clock": {"mean_period_s": (rises[-1] - rises[0]) / (len(rises) - 1),
                  "duty": sum(c["duty"] for c in last) / len(last),
                  "low_max": max(c["low"] for c in last), "high_min": min(c["high"] for c in last)},
        "motional": window,
        "noise_enabled": noise_enabled(deck),
        "sources": deck_sources(deck),
    }
    if (directory / "jit.txt").is_file():
        tj, jit_columns = parse_wrdata(directory / "jit.txt")
        level = 0.5 * condition.vdd
        raw = jit_columns[0]
        deck_filtered = len(jit_columns) > 1
        filtered = jit_columns[1] if deck_filtered else single_pole(tj, raw, FILTER_FC)
        filtered_edges = crossings(tj, filtered, level, rising=True)
        if deck_filtered:
            result["filter_agreement"] = edge_filter_agreement(tj, raw, filtered_edges, level)
        raw_edges = crossings(tj, raw, level, rising=True)[-CROSSINGS:]
        edges = filtered_edges[-CROSSINGS:]
        result["jitter"] = edge_jitter_row(edges, deck)
        if not result["settled"]:
            result["jitter"]["status"] = "incomplete"
        result["jitter"]["export_samples"] = len(tj)
        result["jitter"]["unfiltered_rms_ps"] = period_jitter(raw_edges)["rms_ps"]
        result["jitter"]["wander"] = period_wander(edges)
        result["jitter"]["unfiltered_wander"] = period_wander(raw_edges)
    return result


STEP_TOLERANCE = 0.05


def step_convergence(coarse: dict, fine: dict, tolerance: float = STEP_TOLERANCE) -> dict:
    """The draft's halved-timestep, doubled-bandwidth comparison of two
    :func:`settling_result` records of one deck: ``fine`` is ``coarse`` at
    half the maximum step with the held sources held half as long. The
    filtered PERIOD-JITTER RMS of the two is compared as a fraction of the
    larger (:func:`relative_change`), and the pair is within ``tolerance``
    when that fraction is. The result is a reading of convergence only: it
    carries each record's own ``settled`` and row ``status``, and claims
    nothing for a record that is not settled."""
    a, b = coarse["jitter"], fine["jitter"]
    if not 0.0 < tolerance < 1.0:
        raise ValueError(f"the tolerance {tolerance!r} is not a fraction")
    change = relative_change(a["rms_ps"], b["rms_ps"])
    return {"coarse_rms_ps": a["rms_ps"], "fine_rms_ps": b["rms_ps"], "relative_change": change,
            "tolerance": tolerance, "within_tolerance": change <= tolerance,
            "settled": [coarse["settled"], fine["settled"]], "status": [a["status"], b["status"]]}


def growth_rate(trajectory: list[dict], windows: list[tuple[float, float]]) -> float:
    """Least-squares rate of exponential growth of the motional RMS current
    over the settling ``windows`` (slope of its natural logarithm against the
    window end). The RMS of an exponentially growing ring over a window is the
    growing amplitude times a constant, so the slope is the growth rate."""
    if len(trajectory) < 2 or len(trajectory) > len(windows) or any(p["irms"] <= 0.0 for p in trajectory):
        raise ValueError("a growth rate needs two windows of positive motional RMS current")
    xs = [hi for _, hi in windows[:len(trajectory)]]
    ys = [math.log(p["irms"]) for p in trajectory]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)


def ring_growth(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str], directory: Path,
                nt: float | None = None, source: str = "trnoise", stream: int = 0, dangling: bool = False,
                t_en_fall: float = RING_EN_FALL_S, step: float = RING_WINDOW_S, window_cycles: int = 240,
                tmax_per_cycle: int = 40, seed: int = SEED, injection: Injection | None = None) -> dict:
    """Growth rate of the candidate's motional ring in ``dut_settling_deck``
    windows of ``window_cycles`` nominal periods ending every ``step`` until
    ``t_en_fall``: the numerical bias of a noise source on a high-Q ring is the
    difference from the deterministic deck (both ``nt`` and ``injection`` absent). ``injection``
    adds the candidate's own device and resistor sources."""
    windows = settling_windows(t_en_fall, step, fixture, window_cycles)
    deck = dut_settling_deck(condition, fixture, dut_lines, t_en_fall, t_en_fall + 2.0 * dut.T_RAMP, windows,
                             nt, tmax_per_cycle, 0, seed, source, stream, dangling, injection=injection)
    _, log = run_deck(deck, directory, "ring")
    measures = dut.parse_measures(log)
    trajectory = []
    k = 0
    while f"irms_{k}" in measures:
        trajectory.append({"window": k, "irms": measures[f"irms_{k}"]})
        k += 1
    return {"rate_per_s": growth_rate(trajectory, windows), "trajectory": trajectory,
            "deck_sha256": _sha256(directory / "ring.sp"), "nt": nt, "source": source, "stream": stream,
            "dangling": dangling, "tmax_per_cycle": tmax_per_cycle, "sources": deck_sources(deck)}


def device_noise_deck(model: str, w: float, length: float, vgs: float, vds: float, temp_c: float,
                      section: str = "typical", seed: int = SEED) -> str:
    """AC ``.noise`` of one GF180 device at one bias. The drain bias source clamps
    the drain voltage, so the output is the drain *current* through a noiseless
    1 ohm transimpedance (``Hs``): ``onoise`` is then A/sqrt(Hz) numerically. The
    export carries the total and the thermal (``id``) and flicker (``1overf``)
    components."""
    return "\n".join([
        f"* GF180 {model} AC noise at one bias -- GENERATED by sim/harness/noise.py",
        f'.include "{dut.PDK_LIB}/design.ngspice"',
        f'.lib "{dut.PDK_LIB}/sm141064.ngspice" {section}',
        f".temp {temp_c!r}",
        "Vg g 0 {vgs_val}",
        "Vd d 0 {vds_val} AC 1",
        "Hs out 0 Vd 1",
        f"M1 d g 0 0 {model} w={w!r} l={length!r}",
        ".param vgs_val=" + repr(vgs) + " vds_val=" + repr(vds),
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale",
        "op", "print @m1[gm] @m1[id] @m1[vdsat]",
        "noise v(out) vd dec 4 1e2 1e7 1", "setplot noise1",
        "wrdata devn.txt onoise_spectrum onoise.m1.id onoise.m1.1overf",
        ".endc", ".end", "",
    ])


def flicker_probe_deck(nalpha: float, namp: float, nt: float, t_end: float, tstep: float,
                       seed: int = SEED) -> str:
    """A flicker-only ``TRNOISE`` current source of amplitude ``namp`` and
    exponent ``nalpha`` into 1 ohm: the exported voltage equals the source
    current, so its PSD is in A^2/Hz. This build's 1/f generator has no
    documented level law (``NALPHA`` of 2 yields no output; 0.95 and 0.9 give
    the requested slope at a lower level than 1), so the level is measured."""
    return "\n".join([
        "* TRNOISE 1/f generator level -- GENERATED by sim/harness/noise.py",
        f"Iprobe 0 n TRNOISE(0.0 {nt!r} {nalpha!r} {namp!r})",
        "Rn n 0 1",
        ".options interp",
        *_control([], f"{tstep!r} {t_end!r} 0 {min(nt, tstep / 4.0)!r}", ["wrdata pn.txt v(n)"], seed),
    ])


DEVICE_THERMAL_TOL_DB = 1.0
# The 1/f generator's level varies between realizations (2.8 dB between two
# 10 ms probes of the same settings), so the total is held to 3 dB.
DEVICE_FLICKER_TOL_DB = 3.0
DEVICE_F_REF = 100e3
# Source intervals of the calibrated device sources. The white source is flat
# to 1 / (2 NT) = 250 MHz. The 1/f generator of this build follows 1/f only up
# to about 1 MHz and then flattens into a white floor that grows as NT
# shrinks, so the flicker source uses a longer interval: its floor stays below
# the 1/f line to about 5 MHz (measured, sim/noise-qualification/README.md)
# and its spectrum ends at 1 / (2 NT) = 12.5 MHz.
DEVICE_NT = 2e-9
DEVICE_FLICKER_NT = 40e-9
DEVICE_FLICKER_FMAX = 5e6
# The sensed current passes a single-pole low-pass before it is exported at
# 50 MS/s. With the default 2 ns white source, folded power relative to the
# filtered in-band power is about 0.11 % at 100 kHz, 0.21 % at 1 MHz and 11.9 %
# at 10 MHz. The sense correction divides out the in-band power response.
DEVICE_SENSE_FC = 1e6
DEVICE_EXPORT_STEP = 20e-9
DEVICE_RECORD = 10e-3
DEVICE_CHECKS = (1e4, 1e5, 1e6, 1e7)
DEVICE_THERMAL_FMAX = 1e6  # Keep the aliased 10 MHz reading diagnostic only.
# The fixed-bias TRNOISE calibration reads a smooth spectrum. Shorter Hann
# segments give more averages at the same check frequency (record section 22).
DEVICE_TRNOISE_BIN = 8
DEVICE_PROBE_RECORD = 30e-3


def segments_for(frequency: float, fs: float = 1.0 / DEVICE_EXPORT_STEP, bin_index: int = 50) -> int:
    """Segment length that places ``frequency`` at about ``bin_index`` at sample rate ``fs``."""
    return max(16, round(bin_index * fs / frequency))


def device_psd(t: list[float], y: list[float], frequencies: list[float],
               fs: float | None = None, *, bin_index: int = 50) -> dict[float, float]:
    """One-sided PSD at the check frequencies, each from the segment length
    (:func:`segments_for`) that keeps its bin away from the window's
    low-frequency roll-off. A record too short for ten segments of that
    length at bin 50 leaves the frequency out, even when using shorter
    segments for additional averaging."""
    if fs is None:
        fs = 1.0 / uniform_step(t)
    out: dict[float, float] = {}
    for frequency in frequencies:
        n_seg = segments_for(frequency, fs, bin_index)
        if len(y) >= 10 * max(n_seg, segments_for(frequency, fs)):
            out.update(voltage_psd(t, y, [frequency], n_seg))
    return out


def flicker_gain(nalpha: float, nt: float, directory: Path, namp: float = 1e-6,
                 f_ref: float = DEVICE_F_REF, t_end: float = DEVICE_RECORD,
                 tstep: float = DEVICE_EXPORT_STEP, seed: int = SEED) -> dict:
    """Level of this build's 1/f generator: the measured PSD at ``f_ref`` of a
    flicker-only ``TRNOISE`` source of amplitude ``namp`` and exponent
    ``nalpha``, and ``k`` of ``S(f) = k namp^2 (1 Hz / f)^nalpha``. The
    density at the reference is estimated over nearby Hann bins using the
    given power-law exponent. See :func:`flicker_probe_deck`."""
    fs = 1.0 / tstep
    if not 0 < f_ref < fs / 2:
        raise ValueError("flicker reference must be positive and below the export Nyquist frequency")
    work = directory / f"flicker_a{nalpha:g}_nt{nt:g}"
    deck = flicker_probe_deck(nalpha, namp, nt, t_end, tstep, seed)
    run_deck(deck, work, "probe")
    t, (current,) = parse_wrdata(work / "pn.txt")
    if len(current) < 10 * segments_for(f_ref, fs):
        raise ValueError(f"probe record of {t_end!r} s is too short for ten segments at {f_ref!r} Hz")
    n_seg = segments_for(f_ref, fs, DEVICE_TRNOISE_BIN)
    df = fs / n_seg
    center = round(f_ref / df)
    # Estimate one generator gain from the neighboring bins of the fitted
    # power law. Refer each measured density back to f_ref before averaging.
    bins = range(max(1, center - 2), min((n_seg - 1) // 2, center + 2) + 1)
    frequencies = [b * df for b in bins]
    band = voltage_psd(t, current, frequencies, n_seg)
    psd = sum(power * (f / f_ref) ** nalpha for f, power in band.items()) / len(band)
    return {"nalpha": nalpha, "namp": namp, "nt": nt, "f_ref": f_ref, "psd": psd, "band_hz": frequencies,
            "k": psd / (namp * namp) * f_ref ** nalpha, "samples": len(t),
            "deck_sha256": _sha256(work / "probe.sp"), "export_sha256": _sha256(work / "pn.txt")}


def flicker_namp(psd: float, frequency: float, nalpha: float, k: float) -> float:
    """``NAMP`` of a ``TRNOISE`` 1/f source of one-sided PSD ``psd`` at
    ``frequency`` for a generator of measured level ``k``."""
    return math.sqrt(psd * frequency ** nalpha / k)


# Held 1/f source ("held" flicker): the held white sequence of a stream
# through a sum of first-order low-pass sections with log-spaced poles. All
# the sections share the input, so they add in amplitude: with a pole density
# of 1 / ln(r) per e-fold and gains proportional to f_k^(-alpha/2), the sum
# tends to (ln r / |J(alpha)|) f^(-alpha/2) J(alpha) with
# J(alpha) = (pi/2) (csc(pi alpha/4) - j sec(pi alpha/4)), |J|^2 being
# pi^2 / sin^2(pi alpha/2), for any exponent near 1: the GF180 flicker
# components follow 0.95 (nfet) and 1.12 (pfet). Every section is an ideal
# RC, so the deck carries no TRNOISE 1/f generator and the integration is
# never restarted.
FLICKER_SOURCES = ("trnoise", "held")
# Band over which the network follows a f^-alpha within FLICKER_RIPPLE_DB:
# from the PHASE-NOISE offset to the top of the device total check; its top
# generated pole stays below the Nyquist frequency of holds shorter than 3 ns.
FLICKER_FMIN = OFFSET
FLICKER_FMAX = DEVICE_FLICKER_FMAX
FLICKER_POLES_PER_OCTAVE = 3
# The pole density of the cheaper source set. The deviation of the network
# from f^-alpha over the band is set by the tails beyond its outermost
# poles, not by the density: one pole per octave follows the target as
# closely as three (:func:`flicker_ripple_db`) with a third of the sections.
FLICKER_POLES_CHEAP = 1
# Octaves of poles beyond each band edge; the tails the network lacks
# beyond them set its deviation at the edges.
FLICKER_LOW_OCTAVES = 8
FLICKER_HIGH_OCTAVES = 5
FLICKER_CAPACITANCE = 1e-9
FLICKER_RIPPLE_DB = 0.75
# How the sections of a held 1/f network are summed into its output current
# (:func:`flicker_network_lines`): one behavioural source of every section
# voltage, or one linear controlled source per section.
FLICKER_SUMMERS = ("behavioural", "native")
# Amplitude in volts of the sequence the sections of the cheaper source set
# filter. ngspice bounds the step by the third divided difference of every
# capacitor's charge against ``trtol * reltol * max(|q|, chgtol) / step``
# (``CKTterr``): a 1 nF section at 1 V swings 1e-9 C at each sample change and
# is refined at every one, a section at 1e-9 V swings 1e-18 C, four decades
# below ``chgtol`` (1e-14 C), and never bounds the step.
FLICKER_LEVEL_QUIET = 1e-9


def held_input_psd(frequency: float, nt: float) -> float:
    """One-sided PSD of the unit-variance held sequence at ``frequency``: the
    nominal ``2 nt`` under the zero-order hold of interval ``nt``."""
    return trnoise_psd(1.0, nt) * 10.0 ** (hold_power_db(frequency, nt) / 10.0)


def flicker_sections(a: float, alpha: float, nt: float, fmin: float = FLICKER_FMIN,
                     fmax: float = FLICKER_FMAX, per_octave: int = FLICKER_POLES_PER_OCTAVE,
                     low_octaves: int = FLICKER_LOW_OCTAVES, high_octaves: int = FLICKER_HIGH_OCTAVES
                     ) -> list[tuple[float, float, float, float]]:
    """Pole (Hz), gain, resistance (ohm) and capacitance (F) of the low-pass
    sections that turn the unit-variance held sequence of interval ``nt``
    into the one-sided PSD ``a f^-alpha`` from ``fmin`` to ``fmax``. The
    poles span approximately ``fmin / 2^low_octaves`` to
    ``fmax * 2^high_octaves`` and must stay below the Nyquist frequency
    ``1 / (2 nt)`` of the held sequence."""
    if not a > 0.0 or not 0.0 < alpha < 2.0 or not 0.0 < fmin < fmax:
        raise ValueError("the flicker network needs a > 0, 0 < alpha < 2 and 0 < fmin < fmax")
    if per_octave < 1 or low_octaves < 0 or high_octaves < 0:
        raise ValueError("the flicker network needs at least one pole per octave and non-negative margins")
    low, high = fmin * 2.0 ** -low_octaves, fmax * 2.0 ** high_octaves
    count = round(math.log2(high / low) * per_octave) + 1
    highest = low * 2.0 ** ((count - 1) / per_octave)
    if highest * nt >= 0.5:
        raise ValueError(f"pole {highest:g} Hz reaches or exceeds the Nyquist frequency of the {nt!r} s hold")
    ln_r = math.log(2.0) / per_octave
    shape = math.pi ** 2 / math.sin(math.pi * alpha / 2.0) ** 2
    sections = []
    for k in range(count):
        pole = low * 2.0 ** (k / per_octave)
        gain = math.sqrt(a * ln_r ** 2 / shape * pole ** -alpha / held_input_psd(pole, nt))
        sections.append((pole, gain, 1.0 / (2.0 * math.pi * pole * FLICKER_CAPACITANCE), FLICKER_CAPACITANCE))
    return sections


def flicker_response(frequency: float, a: float, alpha: float, nt: float, **band: float) -> complex:
    """Response of the summed sections to the input sequence at ``frequency``."""
    return sum(gain / (1.0 + 1j * frequency / pole) for pole, gain, _, _ in flicker_sections(a, alpha, nt, **band))


def flicker_response_db(frequency: float, a: float, alpha: float, nt: float, **band: float) -> float:
    """Deviation in dB of the network's one-sided PSD at ``frequency``, for an
    input at its nominal held-spectrum level, from the target ``a f^-alpha``."""
    total = held_input_psd(frequency, nt) * abs(flicker_response(frequency, a, alpha, nt, **band)) ** 2
    return 10.0 * math.log10(total / (a * frequency ** -alpha))


def flicker_ripple_db(a: float, alpha: float, nt: float, per_octave: int = 8,
                      poles_per_octave: int | None = None, **band: float) -> float:
    """Largest absolute :func:`flicker_response_db` over the band, at eight
    points per octave. ``poles_per_octave`` is the pole density of the
    network (``FLICKER_POLES_PER_OCTAVE`` when absent); ``per_octave`` is the
    density of the points the response is read at."""
    fmin, fmax = band.get("fmin", FLICKER_FMIN), band.get("fmax", FLICKER_FMAX)
    points = round(math.log2(fmax / fmin) * per_octave) + 1
    if poles_per_octave is not None:
        band = {**band, "per_octave": poles_per_octave}
    return max(abs(flicker_response_db(fmin * 2.0 ** (k / per_octave), a, alpha, nt, **band))
               for k in range(points))


def _check_summer(summer: str) -> None:
    if summer not in FLICKER_SUMMERS:
        raise ValueError(f"unknown flicker summer {summer!r}; expected one of {FLICKER_SUMMERS}")


def flicker_network_lines(prefix: str, out: str, a: float, alpha: float, nt: float, stream: int = 0,
                          ref: str = "0", shift: int = 0, mod: str | None = None,
                          summer: str = "behavioural", level: float = 1.0, t_end: float = 0.0,
                          **band: float) -> list[str]:
    """The held 1/f source as SPICE lines: a B-source of the unit-variance
    held sequence of ``stream``, one low-pass section per pole and a current
    source ``B<prefix>`` from ``out`` to ``ref`` that sums the sections with
    their gains, scaled by ``v(mod)`` when ``mod`` names a node (the
    cyclostationary modulation of a periodically driven instance).
    ``stream`` is independent of the white source it
    complements when the two differ. An ``.ic`` line starts every section
    discharged: at the operating point the sections would otherwise all sit
    on the input, a step of the sum of the gains that the slowest pole takes
    milliseconds to forget. ``t_end`` is the stop time of the deck, for the
    reach of the held sequence (:func:`held_noise_expression`).

    ``summer`` selects how the sections are summed. ``"behavioural"`` is the
    one B-source above, an expression of every section voltage that the
    engine evaluates and differentiates at each iteration. ``"native"`` is
    the same sum from linear elements: one voltage-controlled current source
    ``G<prefix><k>`` per section from ``out`` to ``ref`` with the section's
    gain as its transconductance, which the engine stamps without evaluating
    an expression. With ``mod`` the native sections sum into the 1 ohm node
    ``<prefix>s`` and ``B<prefix>`` is the two-factor product
    ``v(mod)*v(<prefix>s)``. Both forms are the same linear transfer from
    the held sequence to the output current (:func:`flicker_response`).

    ``level`` is the amplitude in volts of the sequence the sections filter;
    the summing gains are divided by it, so the output current does not
    depend on it. At 1 V the section capacitors carry charges and currents
    far above the engine's truncation-error floors, and it refines the
    timestep at every sample change to resolve sections that are linear and
    that the trapezoidal rule integrates at the deck's own step
    (:func:`flicker_step_check`). At ``FLICKER_LEVEL_QUIET`` they stay
    below those floors and the step is set by the circuit under test alone."""
    _check_summer(summer)
    if not level > 0.0 or not math.isfinite(level):
        raise ValueError("the section level must be positive and finite")
    sections = [(pole, gain / level, resistance, capacitance)
                for pole, gain, resistance, capacitance in flicker_sections(a, alpha, nt, **band)]
    wide = f"{prefix}w"
    if summer == "native":
        node = f"{prefix}s"
        if mod:
            output = [*(f"G{prefix}{k} 0 {node} {prefix}{k} 0 {gain!r}" for k, (_, gain, _, _) in enumerate(sections)),
                      f"R{node} {node} 0 1", f"B{prefix} {out} {ref} I = v({mod})*v({node})"]
        else:
            output = [f"G{prefix}{k} {out} {ref} {prefix}{k} 0 {gain!r}" for k, (_, gain, _, _) in enumerate(sections)]
    else:
        summed = "+".join(f"{gain!r}*v({prefix}{k})" for k, (_, gain, _, _) in enumerate(sections))
        output = [f"B{prefix} {out} {ref} I = " + (f"v({mod})*({summed})" if mod else summed)]
    return [
        f"B{wide} {wide} 0 V = {white_noise(level, nt, 'held', stream, shift, t_end)}",
        *(line for k, (pole, gain, resistance, capacitance) in enumerate(sections)
          for line in (f"R{prefix}{k} {wide} {prefix}{k} {resistance!r}", f"C{prefix}{k} {prefix}{k} 0 {capacitance!r}")),
        *output,
        ".ic " + " ".join(f"V({prefix}{k})=0" for k in range(len(sections))),
    ]


def flicker_network_probe_deck(a: float, alpha: float, nt: float, t_end: float, tstep: float,
                               stream: int = 0, seed: int = SEED, tmax: float | None = None,
                               account: bool = False, interp: bool = True, digits: int = 10, **network) -> str:
    """The held 1/f source of PSD ``a f^-alpha`` into 1 ohm: the exported
    voltage is minus the source current (the source draws it from the
    node), so its PSD is in A^2/Hz. ``network`` are the options of
    :func:`flicker_network_lines` (``summer``, ``level``, the band).
    ``tmax`` is the maximum solver step, a quarter of the export step and at
    most the hold when absent; ``account`` prints the engine's resource
    accounting after the transient (:func:`transient_points`). Without
    ``interp`` the export is the solver's own timepoints instead of the
    ``tstep`` grid, and ``digits`` is the number of digits it prints."""
    if tmax is None:
        tmax = min(nt, tstep / 4.0)
    check_export_grid(tstep, tmax)
    return "\n".join([
        "* Held 1/f source level -- GENERATED by sim/harness/noise.py",
        *flicker_network_lines("fl", "n", a, alpha, nt, stream, t_end=t_end, **network),
        "Rn n 0 1",
        *([".options interp"] if interp else []),
        *_control([], f"{tstep!r} {t_end!r} 0 {tmax!r}",
                  [*(["rusage all"] if account else []), "wrdata pf.txt v(n)"], seed, digits),
    ])


def transient_points(log: str) -> dict[str, int]:
    """Accepted and rejected timepoints of a transient from the engine's
    resource accounting (``rusage all`` after the ``tran``)."""
    accepted = re.search(r"Transient timepoints\s*=\s*(\d+)", log)
    rejected = re.search(r"Rejected timepoints\s*=\s*(\d+)", log)
    if not accepted or not rejected:
        raise ValueError("the log carries no transient accounting: run the deck with `rusage all`")
    return {"accepted": int(accepted[1]), "rejected": int(rejected[1])}


def flicker_network_reference(a: float, alpha: float, nt: float, times: list[float], stream: int = 0,
                              shift: int = 0, **band: float) -> list[float]:
    """The output current of the held 1/f network at ascending ``times``,
    in closed form: between two sample changes every section relaxes
    exponentially towards the held sample, from the discharged state of the
    deck's ``.ic`` at time zero. No timestep enters it, so a transient of the
    network at a given step is held against it (:func:`flicker_step_check`)."""
    sections = flicker_sections(a, alpha, nt, **band)
    rates = [2.0 * math.pi * pole for pole, _, _, _ in sections]
    gains = [gain for _, gain, _, _ in sections]
    decay = [math.exp(-rate * nt) for rate in rates]
    state = [0.0] * len(sections)
    index, sample = 0, held_sample(0, stream, shift)
    out = []
    previous = 0.0
    for t in times:
        if t < previous:
            raise ValueError("the reference needs ascending non-negative times")
        previous = t
        target = math.floor(t / nt)
        while index < target:
            state = [sample + (v - sample) * d for v, d in zip(state, decay)]
            index += 1
            sample = held_sample(index, stream, shift)
        dt = t - index * nt
        out.append(sum(gain * (sample + (v - sample) * math.exp(-rate * dt))
                       for gain, rate, v in zip(gains, rates, state)))
    return out


def uniform_span(t: list[float], rtol: float = GRID_RTOL) -> tuple[int, int]:
    """``(first, last)`` indices of the latest run of ``t`` that advances by
    its median step to ``rtol`` (the export prints ten digits): the solver's
    own timepoints once its start-up steps have grown to the maximum step and
    before the shortened step that lands on the end of the transient."""
    if len(t) < 3:
        raise ValueError("a uniform span needs three timepoints")
    steps = [b - a for a, b in zip(t, t[1:])]
    step = sorted(steps)[len(steps) // 2]
    last = len(steps)
    while last > 0 and abs(steps[last - 1] - step) > rtol * step:
        last -= 1
    first = last
    while first > 0 and abs(steps[first - 1] - step) <= rtol * step:
        first -= 1
    return first, last


def flicker_step_check(a: float, alpha: float, nt: float, tmax: float, t_end: float, directory: Path,
                       frequencies: list[float], stream: int = 0, summer: str = "native",
                       level: float | None = None, timeout: float = 1800.0, **band: float) -> dict:
    """The held 1/f network alone, integrated by the engine at the maximum
    step ``tmax``, against its closed form (:func:`flicker_network_reference`)
    for the same sequence at the solver's own timepoints, which are what a
    circuit integrated with it receives: per frequency the level of the
    simulated current over the exact one (``level_db``) and of their
    difference over the exact one (``error_db``), from the same Hann
    periodograms over the uniform part of the record, and the accepted and
    rejected timepoints of the transient. ``level`` defaults to
    ``FLICKER_LEVEL_QUIET``. A frequency the record is too short to read at
    its fourth bin is left out."""
    if level is None:
        level = FLICKER_LEVEL_QUIET
    # Fifteen digits: at ten the printed time is rounded by up to 1e-4 of a
    # step a millisecond into the record, and the closed form evaluated there
    # is off by that much of the fastest section's slope.
    deck = flicker_network_probe_deck(a, alpha, nt, t_end, tmax, stream, tmax=tmax, account=True, interp=False,
                                      digits=15, summer=summer, level=level, **band)
    path, log = run_deck(deck, directory, "probe", timeout)
    t, (voltage,) = parse_wrdata(directory / "pf.txt")
    exact = flicker_network_reference(a, alpha, nt, t, stream, **band)
    first, last = uniform_span(t)
    t, exact, simulated = t[first:last + 1], exact[first:last + 1], [-v for v in voltage[first:last + 1]]
    difference = [x - y for x, y in zip(simulated, exact)]
    fs = 1.0 / (t[-1] - t[-2])
    readings = {}
    for frequency in frequencies:
        # A transient the engine refined has no uniform record to read.
        n_seg = min(segments_for(frequency, fs), len(t) // 2)
        if round(frequency * n_seg / fs) < 4:
            continue
        ref, sim, err = (voltage_psd(t, y, [frequency], n_seg)[frequency] for y in (exact, simulated, difference))
        readings[frequency] = {"level_db": 10.0 * math.log10(sim / ref), "error_db": 10.0 * math.log10(err / ref),
                               "segments": len(t) // n_seg}
    return {"nt": nt, "tmax": tmax, "t_end": t_end, "summer": summer, "level": level, "alpha": alpha,
            "sections": len(flicker_sections(a, alpha, nt, **band)), "timepoints": transient_points(log),
            "uniform_points": len(t), "readings": readings, "deck_sha256": _sha256(path),
            "export_sha256": _sha256(directory / "pf.txt")}


def read_device_noise(path: Path | str) -> dict[str, list[float]]:
    """The AC ``.noise`` export of :func:`device_noise_deck` as one-sided
    drain-current PSDs in A^2/Hz (the transimpedance is 1 ohm, so the exported
    amplitudes are A/sqrt(Hz)): frequency, total, thermal (``id``) and
    flicker (``1overf``)."""
    out: dict[str, list[float]] = {"f": [], "total": [], "thermal": [], "flicker": []}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) != 4:
                continue
            out["f"].append(float(parts[0]))
            for key, token in zip(("total", "thermal", "flicker"), parts[1:]):
                out[key].append(float(token) ** 2)
    if len(out["f"]) < 3:
        raise ValueError("device noise export needs at least three frequencies")
    return out


def fit_flicker(freqs: list[float], psd: list[float]) -> dict:
    """Least-squares ``S(f) = a f^-alpha`` of a flicker PSD in log-log."""
    if len(freqs) != len(psd) or len(freqs) < 2 or min(psd) <= 0.0 or min(freqs) <= 0.0:
        raise ValueError("flicker fit needs matching positive values at two or more frequencies")
    x = [math.log(f) for f in freqs]
    y = [math.log(p) for p in psd]
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sxx = sum((xi - mx) ** 2 for xi in x)
    slope = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y)) / sxx
    icpt = my - slope * mx
    residual = math.sqrt(sum((yi - icpt - slope * xi) ** 2 for xi, yi in zip(x, y)) / len(y))
    return {"a": math.exp(icpt), "alpha": -slope, "log_residual": residual}


def device_source_deck(model: str, w: float, length: float, vgs: float, vds: float, temp_c: float,
                       nt: float, na: float, nalpha: float, namp: float | None, flicker_nt: float,
                       t_end: float = DEVICE_RECORD, tstep: float = DEVICE_EXPORT_STEP,
                       section: str = "typical", seed: int = SEED, source: str = "trnoise",
                       stream: int = 0, flicker: str = "trnoise", flicker_a: float | None = None,
                       flicker_stream: int | None = None) -> str:
    """Noise-enabled transient of one GF180 device at a fixed bias with its
    noise injected by current sources across drain and source: a white source
    (``TRNOISE(NA NT 0 0)``, or the held B-source with ``source="held"``) for
    the channel thermal noise and, when ``namp`` is nonzero, a 1/f source
    ``TRNOISE(0 flicker_nt NALPHA NAMP)`` for the flicker noise, or with
    ``flicker="held"`` the held 1/f network of coefficient ``flicker_a`` and
    exponent ``nalpha``, on the stream after ``stream`` unless
    ``flicker_stream`` is given. ngspice evaluates the device's own noise only in the
    AC analysis, so the supply current through the 1 ohm transimpedance is
    the injected current on the device's DC drain current. Same bias and
    sensing as :func:`device_noise_deck`, followed by the ``DEVICE_SENSE_FC``
    low-pass that reduces aliasing into the sampled band."""
    if flicker == "trnoise":
        flicker_lines = [] if not namp else [
            f"Ifl d 0 TRNOISE(0.0 {flicker_nt!r} {nalpha!r} {namp!r})"]
    elif flicker == "held":
        if flicker_a is None:
            raise ValueError('the held flicker source needs its coefficient "flicker_a"')
        flicker_lines = [] if flicker_a == 0.0 else flicker_network_lines(
            "fl", "d", flicker_a, nalpha, nt, (stream + 1) % HELD_SOURCES if flicker_stream is None else flicker_stream,
            t_end=t_end)
    else:
        raise ValueError(f"unknown flicker source {flicker!r}; expected one of {FLICKER_SOURCES}")
    if source == "trnoise":
        white = f"Ind d 0 TRNOISE({na!r} {nt!r} 0 0)"
    elif source == "held":
        white = f"Bnd d 0 I = {white_noise(na, nt, source, stream, t_end=t_end)}"
    else:
        raise ValueError(f"unknown noise source {source!r}; expected one of {SOURCES}")
    return "\n".join([
        f"* GF180 {model} transient noise sources at one bias -- GENERATED by sim/harness/noise.py",
        f'.include "{dut.PDK_LIB}/design.ngspice"',
        f'.lib "{dut.PDK_LIB}/sm141064.ngspice" {section}',
        f".temp {temp_c!r}",
        "Vg g 0 {vgs_val}",
        "Vd d 0 {vds_val}",
        "Hs out 0 Vd 1",
        "Rf out nf 1",
        f"Cf nf 0 {1.0 / (2.0 * math.pi * DEVICE_SENSE_FC)!r}",
        f"M1 d g 0 0 {model} w={w!r} l={length!r}",
        white,
        *flicker_lines,
        ".param vgs_val=" + repr(vgs) + " vds_val=" + repr(vds),
        ".options interp",
        *_control([], f"{tstep!r} {t_end!r} 0 {min(nt, tstep / 4.0)!r}", ["wrdata devt.txt v(nf)"], seed),
    ])


def sense_response(frequency: float, fc: float = DEVICE_SENSE_FC) -> float:
    """Inverse in-band power gain of the single-pole sense filter.

    Multiplying by this factor corrects attenuation and leaves any folded
    power in the measured PSD.
    """
    return 1.0 + (frequency / fc) ** 2


def measure_device_transient(deck: str, directory: Path, timeout: float = 1800.0, *,
                             bin_index: int = 50) -> tuple[dict[float, float], dict]:
    """Run the fixed-bias source deck and return sense-corrected PSDs and export provenance."""
    run_deck(deck, directory, "devt", timeout)
    t, (sensed,) = parse_wrdata(directory / "devt.txt")
    psd = device_psd(t, sensed, sorted(DEVICE_CHECKS), bin_index=bin_index)
    return {f: p * sense_response(f) for f, p in psd.items()}, {
        "deck_sha256": _sha256(directory / "devt.sp"), "export_sha256": _sha256(directory / "devt.txt"),
        "samples": len(t)}


def calibrate_device_noise(model: str, w: float, length: float, vgs: float, vds: float, temp_c: float,
                           directory: Path, nt: float = DEVICE_NT, f_ref: float = DEVICE_F_REF,
                           flicker_nt: float = DEVICE_FLICKER_NT, section: str = "typical",
                           record_s: float = DEVICE_RECORD, seed: int = SEED, source: str = "trnoise",
                           stream: int = 0, flicker: str = "trnoise", flicker_stream: int | None = None,
                           timeout: float = 1800.0) -> dict:
    """Calibration of the transient noise sources of one GF180 device at one
    bias. The AC ``.noise`` components of the device at that bias give the
    white amplitude and the 1/f amplitude and exponent; the ``TRNOISE`` 1/f
    source level is fixed by the measured generator level
    (:func:`flicker_gain`, using at least 30 ms), the held 1/f network by
    the fitted coefficient itself. Two transients with the sources in parallel
    with the noiseless device are compared with the AC analysis at available
    check frequencies from 10 kHz to 10 MHz. The 10 kHz check requires a
    record of at least 50 ms. The maximum deviation of the white source from AC thermal
    through ``DEVICE_THERMAL_FMAX`` is ``thermal_db``. The 10 MHz
    white-source reading remains in ``thermal_check`` as a diagnostic because
    of residual aliasing. The maximum deviation of both sources from the AC
    total up to ``DEVICE_FLICKER_FMAX`` is ``flicker_db``. The reading above
    that band is reported as ``flicker_cutoff_db``, where the generator
    misses the device's flicker tail. ``ok`` requires both in-band
    tolerances. ``source`` selects the white source and ``flicker`` the 1/f
    source (``TRNOISE`` or the held B-source; the held network is built at
    ``nt``, and ``flicker_nt`` is unused with it); ``flicker_ripple_db`` is the
    analytic deviation of the held network from the fitted flicker law over
    its band, and ``sequence_level`` the level of each held stream at the
    check frequencies over the record, relative to nominal. ``timeout`` is the
    wall-clock limit of each simulator run: a 50 ms record of the network
    and the device needs more than the default half hour on one unit."""
    if flicker not in FLICKER_SOURCES:
        raise ValueError(f"unknown flicker source {flicker!r}; expected one of {FLICKER_SOURCES}")
    work = directory / (f"{model}_{section}_{temp_c:g}c_vgs{vgs:g}_vds{vds:g}"
                        + ("" if source == "trnoise" else f"_held{stream}")
                        + ("" if flicker == "trnoise" else "_heldflicker"))
    ac_path, ac_log = run_deck(device_noise_deck(model, w, length, vgs, vds, temp_c, section, seed),
                               work / "ac", "devac")
    noise_psd = read_device_noise(work / "ac" / "devn.txt")
    thermal = sum(noise_psd["thermal"]) / len(noise_psd["thermal"])
    fit = fit_flicker(noise_psd["f"], noise_psd["flicker"])
    at_ref = fit["a"] * f_ref ** -fit["alpha"]
    na = trnoise_na(thermal, nt)
    if flicker == "trnoise":
        gain = flicker_gain(fit["alpha"], flicker_nt, work / "gain", f_ref=f_ref,
                            t_end=max(record_s, DEVICE_PROBE_RECORD), seed=seed)
        namp, flicker_a, ripple = flicker_namp(at_ref, f_ref, fit["alpha"], gain["k"]), None, None
    else:
        gain, namp = None, None
        flicker_a = fit["a"]
        ripple = flicker_ripple_db(flicker_a, fit["alpha"], nt)
    bin_index = DEVICE_TRNOISE_BIN if source == "trnoise" and flicker == "trnoise" else 50
    thermal_only, thermal_run = measure_device_transient(
        device_source_deck(model, w, length, vgs, vds, temp_c, nt, na, fit["alpha"], 0.0, flicker_nt,
                           t_end=record_s, section=section, seed=seed, source=source, stream=stream),
        work / "thermal", timeout, bin_index=bin_index)
    total, total_run = measure_device_transient(
        device_source_deck(model, w, length, vgs, vds, temp_c, nt, na, fit["alpha"], namp, flicker_nt,
                           t_end=record_s, section=section, seed=seed, source=source, stream=stream,
                           flicker=flicker, flicker_a=flicker_a, flicker_stream=flicker_stream),
        work / "total", timeout, bin_index=bin_index)
    db = lambda measured, expected: 10.0 * math.log10(measured / expected)  # noqa: E731
    sequence_level = None
    if source == "held" or flicker == "held":
        checks = sorted(DEVICE_CHECKS)
        level_of = lambda on: {f: db(level, 1.0) for f, level in held_spectrum(on, nt, 0.0, record_s, checks).items()}  # noqa: E731
        sequence_level = {}
        if source == "held":
            sequence_level["white"] = level_of(stream)
        if flicker == "held":
            sequence_level["flicker"] = level_of((stream + 1) % HELD_SOURCES if flicker_stream is None else flicker_stream)
    expected_total = {f: fit["a"] * f ** -fit["alpha"] + thermal for f in total}
    thermal_db = max(abs(db(psd, thermal)) for f, psd in thermal_only.items() if f <= DEVICE_THERMAL_FMAX)
    band = [f for f in total if f <= DEVICE_FLICKER_FMAX]
    cutoff = [f for f in total if f > DEVICE_FLICKER_FMAX]
    return {
        "model": model, "section": section, "w": w, "l": length, "vgs": vgs, "vds": vds,
        "temp_c": temp_c, "nt": nt, "flicker_nt": flicker_nt, "f_ref": f_ref, "seed": seed,
        "source": source, "stream": stream, "flicker": flicker, "flicker_stream": flicker_stream,
        "flicker_ripple_db": ripple, "sequence_level": sequence_level,
        "gm": _operating_point(ac_log, "gm"), "id": _operating_point(ac_log, "id"),
        "thermal_psd": thermal, "flicker_fit": fit, "flicker_at_ref": at_ref,
        "na": na, "nalpha": fit["alpha"], "namp": namp, "generator": gain,
        "ac_deck_sha256": _sha256(ac_path), "thermal_run": thermal_run, "total_run": total_run,
        "thermal_check": {f: {"ac": thermal, "transient": thermal_only[f], "db": db(thermal_only[f], thermal)}
                          for f in thermal_only},
        "total_check": {f: {"ac": expected_total[f], "transient": total[f], "db": db(total[f], expected_total[f])}
                        for f in total},
        "thermal_db": thermal_db, "flicker_db": max(abs(db(total[f], expected_total[f])) for f in band),
        "flicker_cutoff_db": max((abs(db(total[f], expected_total[f])) for f in cutoff), default=math.nan),
        "ok": thermal_db <= DEVICE_THERMAL_TOL_DB
        and max(abs(db(total[f], expected_total[f])) for f in band) <= DEVICE_FLICKER_TOL_DB,
    }


# Switching-bias noise coverage of the candidate: the AC ``.noise`` of every
# MOS instance at the biases of its settled trajectory, in one simulator
# process. The period-stationary source of an instance is the time-average of
# its cyclostationary noise over one period of that trajectory.
SWEEP_FMIN = 1e3
SWEEP_FMAX = 1e8
SWEEP_PER_DECADE = 10
_MOS_RE = re.compile(
    r"^(?P<name>[Mm]\w+)\s+(?P<d>\S+)\s+(?P<g>\S+)\s+(?P<s>\S+)\s+(?P<b>\S+)\s+(?P<model>\S+)(?P<params>.*)$")
_SCALES = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
# Held-sequence spectrum: each frequency is read at this bin of its Hann
# segment, from at least this many segments.
HELD_BIN = 25
HELD_MIN_SEGMENTS = 10


def _spice_value(token: str) -> float:
    """A number with the SPICE scale factors the candidate netlist uses."""
    match = re.fullmatch(r"([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([A-Za-z]*)", token)
    if not match or (match[2] and match[2].lower() != "mil" and match[2].lower() not in _SCALES):
        raise ValueError(f"{token!r} is not a SPICE number")
    suffix = match[2].lower()
    return float(match[1]) * (25.4e-6 if suffix == "mil" else _SCALES.get(suffix, 1.0))


def node_alias(node: str) -> str:
    """Vector name of a node voltage in the ``nodes.txt`` export."""
    return "n_" + re.sub(r"[^a-z0-9_]", "_", node.lower())


def dut_devices(deck: str) -> list[dict]:
    """The MOS instances of the candidate's subcircuit body, their terminals
    on the top-level nodes of ``deck``: the ``X1`` card maps the formal pins
    (``VSS`` to ``0``), every other node is the instance's own (``x1.vtail``)."""
    formal, pins, body = None, None, False
    devices = []
    for raw in deck.splitlines():
        line = re.split(r";|\s\$", raw, maxsplit=1)[0].strip()
        fields = line.split()
        if not fields:
            continue
        if fields[0].lower() == ".subckt":
            formal = [p.lower() for p in fields[2:] if "=" not in p]
            body = True
            continue
        if fields[0].lower() == ".ends":
            body = False
            continue
        if fields[0].lower() == "x1" and fields[-1].lower() == "pierce_osc_v1":
            pins = [p.lower() for p in fields[1:-1]]
        match = _MOS_RE.match(line) if body else None
        if match:
            params = dict(p.lower().split("=") for p in match["params"].split())
            devices.append({
                "name": match["name"].lower(), "model": match["model"].lower(),
                **{key: match[key].lower() for key in ("d", "g", "s", "b")},
                "w": _spice_value(params["w"]), "l": _spice_value(params["l"]),
                "m": _spice_value(params.get("m", "1")),
            })
    if formal is None or pins is None or len(formal) != len(pins) or not devices:
        raise ValueError("the deck needs the candidate subcircuit, its X1 card and MOS instances")
    for dev in devices:
        for key in ("d", "g", "s", "b"):
            dev[key] = pins[formal.index(dev[key])] if dev[key] in formal else f"x1.{dev[key]}"
    return devices


def switching_biases(devices: list[dict], node_vectors: tuple[str, ...], t: list[float],
                     columns: list[list[float]], samples: int = dut.SAMPLES_PER_CYCLE
                     ) -> list[list[tuple[float, float, float]]]:
    """``(vgs, vds, vsb)`` of every instance at each of the last ``samples``
    samples of the exported node record: one nominal period of the settled
    trajectory."""
    if len(node_vectors) != len(columns) or len(t) < samples:
        raise ValueError("need one column per node vector and at least a period of samples")
    voltage = {node_alias(node): column[-samples:] for node, column in zip(node_vectors, columns)}
    ground = [0.0] * samples
    biases = []
    for dev in devices:
        nodes = {}
        for key in ("d", "g", "s", "b"):
            node = dev[key]
            if node == "0":
                nodes[key] = ground
            elif node_alias(node) not in voltage:
                raise ValueError(f"node {node!r} of {dev['name']} is not exported")
            else:
                nodes[key] = voltage[node_alias(node)]
        biases.append([(nodes["g"][k] - nodes["s"][k], nodes["d"][k] - nodes["s"][k], nodes["s"][k] - nodes["b"][k])
                       for k in range(samples)])
    return biases


def switching_noise_deck(devices: list[dict], biases: list[list[tuple[float, float, float]]], temp_c: float,
                         section: str = "typical", fmin: float = SWEEP_FMIN, fmax: float = SWEEP_FMAX,
                         per_decade: int = SWEEP_PER_DECADE) -> str:
    """One deck, one simulator process: every instance on its own bias sources
    with a noiseless 1 ohm transimpedance at its drain, and the AC ``.noise``
    of each instance at each of its sampled biases (``alter``, ``noise``,
    ``wrdata`` per sample). Each instance's loop touches only ground, so the
    output noise of one is that instance's own; the bulk is at 0 and the
    source sits at ``vsb``."""
    if not devices or len(devices) != len(biases) or any(not points for points in biases):
        raise ValueError("need the biases of every device")
    netlist, control = [], []
    # Each ``noise`` command leaves two new plots: its spectrum (odd) and its
    # integrated noise (even).
    plot = 0
    for i, (dev, points) in enumerate(zip(devices, biases)):
        netlist += [f"Vg{i} g{i} 0 0", f"Vd{i} d{i} 0 0 AC 1", f"Vs{i} s{i} 0 0", f"Hs{i} out{i} 0 Vd{i} 1",
                    f"M{i} d{i} g{i} s{i} 0 {dev['model']} w={dev['w']!r} l={dev['l']!r} m={dev['m']!r}"]
        for k, (vgs, vds, vsb) in enumerate(points):
            plot += 2
            control += [
                f"alter vs{i} = {vsb!r}", f"alter vg{i} = {vgs + vsb!r}", f"alter vd{i} = {vds + vsb!r}",
                f"noise v(out{i}) vd{i} dec {per_decade} {fmin!r} {fmax!r} 1", f"setplot noise{plot - 1}",
                f"wrdata devn_{i}_{k}.txt onoise_spectrum onoise.m{i}.id onoise.m{i}.1overf",
            ]
    return "\n".join([
        "* GF180 candidate devices at their settled switching biases -- GENERATED by sim/harness/noise.py",
        f'.include "{dut.PDK_LIB}/design.ngspice"',
        f'.lib "{dut.PDK_LIB}/sm141064.ngspice" {section}',
        f".temp {temp_c!r}",
        *netlist,
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale",
        *control, ".endc", ".end", "",
    ])


def read_switching_noise(directory: Path, devices: list[dict],
                         biases: list[list[tuple[float, float, float]]]) -> list[list[dict]]:
    """The per-sample spectra of :func:`switching_noise_deck` as
    :func:`read_device_noise` dictionaries."""
    return [[read_device_noise(directory / f"devn_{i}_{k}.txt") for k in range(len(points))]
            for i, points in enumerate(biases)]


def _log_log(spectrum: dict, key: str, frequency: float) -> float:
    """PSD of ``key`` at ``frequency``, interpolated in log-log between the
    sweep points on either side."""
    fs, psds = spectrum["f"], spectrum[key]
    if not fs[0] <= frequency <= fs[-1]:
        raise ValueError(f"{frequency!r} Hz is outside the sweep {fs[0]!r} to {fs[-1]!r} Hz")
    j = min(bisect_right(fs, frequency) - 1, len(fs) - 2)
    if psds[j] == 0.0 and psds[j + 1] == 0.0:
        return 0.0
    if psds[j] <= 0.0 or psds[j + 1] <= 0.0:
        raise ValueError("a log-log interpolation needs positive PSDs")
    if fs[j] == frequency or fs[j] == fs[j + 1]:
        return psds[j]
    weight = (math.log(frequency) - math.log(fs[j])) / (math.log(fs[j + 1]) - math.log(fs[j]))
    return math.exp(math.log(psds[j]) + weight * (math.log(psds[j + 1]) - math.log(psds[j])))


def switching_summary(spectra: list[dict], offset: float = OFFSET) -> dict:
    """Period-stationary source of one switching instance from its per-sample
    AC noise: the time-average over the samples of the thermal PSD (flat in
    frequency) and of the flicker PSD at ``offset``, the fit of the
    period-averaged flicker spectrum, and the ratio of the peak to the average
    thermal PSD. A ratio near 1 belongs to a device at a steady bias, for
    which a stationary source is exact; a large one belongs to a switching
    device whose noise is concentrated in part of the period, for which the
    stationary source is an approximation."""
    if not spectra:
        raise ValueError("a switching summary needs at least one bias sample")
    f = spectra[0]["f"]
    thermal_profile = [sum(s["thermal"]) / len(s["thermal"]) for s in spectra]
    thermal = sum(thermal_profile) / len(thermal_profile)
    peak = max(thermal_profile)
    flicker_spectrum = [sum(s["flicker"][j] for s in spectra) / len(spectra) for j in range(len(f))]
    total = sum(sum(s["total"]) / len(s["total"]) for s in spectra) / len(spectra)
    pairs = [(fi, pi) for fi, pi in zip(f, flicker_spectrum) if pi > 0.0]
    fit = fit_flicker([p[0] for p in pairs], [p[1] for p in pairs]) if len(pairs) >= 2 else {
        "a": 0.0, "alpha": math.nan, "log_residual": math.nan}
    at_offset = fit["a"] * offset ** -fit["alpha"] if fit["a"] > 0.0 else 0.0
    flicker_total = sum(flicker_spectrum) / len(flicker_spectrum)
    return {
        "samples": len(spectra), "thermal_psd": thermal, "thermal_peak_psd": peak,
        "thermal_peak_ratio": peak / thermal if thermal > 0.0 else math.inf,
        "thermal_profile": thermal_profile, "flicker_fit": fit, "flicker_at_offset": at_offset,
        "flicker_profile_at_offset": [_log_log(s, "flicker", offset) for s in spectra],
        "flicker_corner_hz": (fit["a"] / thermal) ** (1.0 / fit["alpha"]) if thermal > 0.0 and fit["a"] > 0.0
        else math.nan,
        # Share of the AC total that is neither channel thermal nor flicker
        # (induced gate noise, terminal resistances): the part the two
        # transient sources of calibrate_device_noise do not carry.
        "other_fraction": (total - thermal - flicker_total) / total if total > 0.0 else math.nan,
    }


def switching_noise(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str], directory: Path,
                    t_en_fall: float, tmax_per_cycle: int = 40, seed: int = SEED, offset: float = OFFSET,
                    timeout: float = 1800.0, run: bool = True) -> dict:
    """Switching-bias noise coverage of the candidate at ``condition``. The
    settled deterministic transient of :func:`dut_settling_deck` (EN held to
    ``t_en_fall``) exports every node the candidate's MOS instances touch; each
    instance's ``(vgs, vds, vsb)`` is sampled over the last nominal period and
    one simulator process evaluates the AC ``.noise`` of every instance at
    every sample. ``devices`` carries the period-stationary source of each
    (:func:`switching_summary``); ``settled`` is the adjacent-window stability
    of the trajectory record. ``timeout`` bounds the trajectory transient.
    ``run`` of false reuses an existing successful trajectory run in
    ``directory`` only when its saved deck matches the requested deck."""
    t_end = t_en_fall + 2.0 * dut.T_RAMP
    devices = dut_devices(dut_settling_deck(condition, fixture, dut_lines, t_en_fall, t_end, []))
    nodes = sorted({dev[key] for dev in devices for key in ("d", "g", "s", "b")} - {"0"})
    deck = dut_settling_deck(condition, fixture, dut_lines, t_en_fall, t_end, [], tmax_per_cycle=tmax_per_cycle,
                             seed=seed, node_vectors=tuple(nodes))
    trajectory = directory / "trajectory"
    path = trajectory / "traj.sp"
    incomplete = trajectory / "traj.incomplete"
    if run:
        trajectory.mkdir(parents=True, exist_ok=True)
        # A failed or interrupted rerun may leave the new deck beside old
        # or partial exports. Invalidate reuse until run_deck succeeds.
        incomplete.touch()
        _, log = run_deck(deck, trajectory, "traj", timeout)
        (trajectory / "traj.log").write_text(log)
        incomplete.unlink()
    elif incomplete.exists():
        raise ValueError("saved trajectory run is incomplete; rerun with run=True")
    elif path.read_bytes() != deck.encode("utf-8"):
        raise ValueError("saved trajectory deck differs from the requested deck; rerun with run=True")
    log = (trajectory / "traj.log").read_text()
    settled = settling_result(log, trajectory, deck, condition, fixture)
    t, columns = parse_wrdata(trajectory / "nodes.txt")
    biases = switching_biases(devices, tuple(nodes), t, columns)
    sweep = switching_noise_deck(devices, biases, condition.temp_c, dut.MOS_SECTIONS[condition.process])
    map_path, _ = run_deck(sweep, directory / "map", "map")
    spectra = read_switching_noise(directory / "map", devices, biases)
    return {
        "condition": condition.as_dict(), "fixture": fixture.name, "t_en_fall": t_en_fall,
        "tmax_per_cycle": tmax_per_cycle, "offset_hz": offset, "nodes": nodes, "settled": settled,
        "devices": [{**{key: dev[key] for key in ("name", "model", "w", "l", "m", "d", "g", "s", "b")},
                     **switching_summary(s, offset)} for dev, s in zip(devices, spectra)],
        "trajectory_deck_sha256": _sha256(path), "ss_sha256": _sha256(trajectory / "ss.txt"),
        "nodes_sha256": _sha256(trajectory / "nodes.txt"), "map_deck_sha256": _sha256(map_path),
    }


# --------------------------------------------------------------------------
# Transient noise sources of the candidate's own devices. ngspice-47 evaluates
# the BSIM4 and the resistor noise of the pinned models only in the AC
# ``.noise`` analysis, so a DUT transient carries them as explicit held
# sources (:func:`dut_injection`): a white current source across drain and
# source of every MOS instance at its period-stationary thermal level
# (:func:`switching_summary`), the held 1/f network of its fitted flicker law
# between the same nodes, and the thermal current source across the resistive path
# of each resistor instance. The stationary source is exact for a
# device at a steady bias and an approximation for a switching one, whose
# noise it spreads over the whole period: its power is right and its
# phase is not, which the peak-to-average ratio of the instance bounds.
X1_CARD = "X1 vdd 0 xin xout en clk pierce_osc_v1"
RESISTOR_MODELS = ("ppolyf_u_1k",)
# A 1/f source below this share of its instance's thermal PSD at the
# PHASE-NOISE offset is below it at every frequency above the offset and is
# left out of the deck.
FLICKER_SHARE_MIN = 1e-2
# Sequence shifts of the sources of the candidate, in samples of their
# stream: the crystal source keeps shift 0.
SOURCE_SHIFT_STRIDE = 1_000_003
# Sequence shift between two realizations of a whole deck: past the last of
# its 47 shifted sources by 3 million samples, 3.7 ms at the 1.25 ns hold.
REALIZATION_STRIDE = 50_000_141
# Probe current for pin-to-pin resistance and frequency for terminal thermal PSD.
RESISTOR_PROBE_CURRENT = 1e-3
RESISTOR_THERMAL_F = 1e8
_RESISTOR_RE = re.compile(
    r"^(?P<name>[Xx]\w+)\s+(?P<p>\S+)\s+(?P<m>\S+)\s+(?P<b>\S+)\s+(?P<model>\S+)(?P<params>.*)$")


@dataclass(frozen=True)
class Injection:
    """Transient noise sources of the candidate's own devices and resistors,
    for the ``injection`` argument of the DUT decks: ``lines`` are the
    top-level current sources of the MOS instances, ``dut_lines`` the
    candidate body with a noise source across each resistor, ``sources`` one
    record per source. The rendering is specific to the input netlist,
    resistor temperature and hold interval."""
    lines: tuple[str, ...]
    dut_lines: tuple[str, ...]
    sources: tuple[dict, ...]
    candidate: tuple[str, ...]
    temp_c: float
    nt: float
    summer: str = "behavioural"
    poles_per_octave: int = FLICKER_POLES_PER_OCTAVE
    level: float = 1.0
    shift: int = 0
    dense: bool = False
    psd_scale: float = 1.0
    only: tuple[str, ...] | None = None

    def deck_metadata(self, dut_lines: list[str], temp_c: float, nt: float | None, *, crystal: bool,
                      shift: int = 0) -> str:
        """Check the rendered cards and describe the sources connected in this
        deck. ``shift`` is the realization of the deck's crystal source. An
        injection of a named subset of the sources names them."""
        if self.shift != shift:
            raise ValueError("injection realization differs from the deck's source shift")
        if nt is not None and self.nt != nt:
            raise ValueError("injection hold interval differs from the deck; rebuild the injection")
        if self.temp_c != temp_c or self.candidate != tuple(dut_lines):
            raise ValueError("injection temperature or candidate differs from the deck")
        groups = ["crystal"] if crystal else []
        kinds = {record["kind"] for record in self.sources}
        if kinds & {"white", "flicker"}:
            groups.append("devices")
        if "resistor" in kinds:
            groups.append("resistors")
        network = ""
        if (self.summer, self.poles_per_octave, self.level) != ("behavioural", FLICKER_POLES_PER_OCTAVE, 1.0):
            network = (f" flicker_summer={self.summer} flicker_poles_per_octave={self.poles_per_octave}"
                       f" flicker_level={self.level!r}")
        if self.dense:
            network += " held_streams=dense"
        if self.only is not None:
            network += f" source_only={','.join(self.only)}"
        return f" injection_source=held injection_nt={self.nt!r}{network} sources={','.join(groups)}"

    def check_scale(self, psd_scale: float) -> None:
        """Refuse a deck whose source scale is not the one every source of
        the injection was rendered at: the crystal's source and the injected
        ones scale together or the deck is not the control it says."""
        if self.psd_scale != psd_scale:
            raise ValueError("injection source scale differs from the deck; rebuild the injection")

    def check_step(self, tmax: float) -> None:
        """Refuse a deck whose maximum step does not divide the hold of an
        injection at a quiet section level (:func:`hold_steps`): nothing in
        such a deck refines the step at a sample change. At the 1 V level of
        the recorded decks the engine refines every change and the step is
        not the deck's to set."""
        if self.level != 1.0:
            hold_steps(self.nt, tmax)

    def check_reach(self, t_end: float) -> None:
        """Refuse a deck whose transient stops at ``t_end`` past the engine's
        turn count on the dense stream of any source
        (:func:`check_held_reach`). The sources were rendered before the deck
        set its length, so this is where a long record is caught."""
        for source in self.sources:
            check_held_reach(self.nt, source["stream"], source["shift"], t_end)


def deck_sources(deck: str) -> tuple[str, ...]:
    """The noise sources a generated deck declares in its header
    (``sources=``); empty for a deck that declares none."""
    match = re.search(r"^\* .*\bsources=([\w,]+)", deck, re.MULTILINE)
    return tuple(match[1].split(",")) if match else ()


def source_psd_scale(deck: str) -> float:
    """The factor every noise source's one-sided PSD carries in a generated
    deck (``source_psd_scale=`` in its header; :func:`dut_settling_deck`): one
    for a deck whose sources are at their measured level, and the amplitude
    control's scale otherwise. A deck that scales nothing reads as one."""
    match = re.search(r"^\* .*\bsource_psd_scale=([0-9.e+-]+)", deck, re.MULTILINE)
    return float(match[1]) if match else 1.0


def _check_psd_scale(psd_scale: float) -> None:
    if not psd_scale > 0.0 or not math.isfinite(psd_scale):
        raise ValueError("the source PSD scale must be positive and finite")


def dut_resistors(dut_lines: list[str]) -> list[dict]:
    """The thin-film resistor instances of the candidate's subcircuit body:
    the card as written (``line``), its name and its plus, minus and bulk
    nodes as the body names them, the model and ``r_length`` / ``r_width``."""
    out = []
    for raw in dut_lines:
        line = re.split(r";|\s\$", raw, maxsplit=1)[0].strip()
        match = _RESISTOR_RE.match(line)
        if match and match["model"].lower() in RESISTOR_MODELS:
            params = dict(p.lower().split("=") for p in match["params"].split())
            out.append({
                "line": line, "name": match["name"].lower(), "model": match["model"].lower(),
                **{key: match[key].lower() for key in ("p", "m", "b")},
                "r_length": _spice_value(params["r_length"]), "r_width": _spice_value(params["r_width"]),
            })
    return out


def resistor_reference_deck(resistor: dict, condition: dut.Condition, current: float,
                            probe_current: float = RESISTOR_PROBE_CURRENT) -> str:
    """One resistor instance of the candidate driven by ``probe_current`` at
    the operating point and by ``current`` in the AC ``.noise``: the thermal
    and flicker noise of the pinned model as one-sided voltage PSDs across
    the resistor, and the voltage that reads its resistance."""
    return "\n".join([
        "* GF180 resistor at its bias -- GENERATED by sim/harness/noise.py",
        *dut.model_lines(condition),
        f"X1 p n 0 {resistor['model']} r_length={resistor['r_length']!r} r_width={resistor['r_width']!r}",
        "Vm n 0 0",
        f"Ib 0 p dc {probe_current!r} ac 1",
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale",
        "op", "print v(p) v(n)",
        f"alter ib = {current!r}",
        "noise v(p,n) ib dec 10 1e3 1e8 1", "setplot noise1",
        ("wrdata resn.txt onoise_spectrum onoise_r.x1.rt1_thermal onoise_r.x1.rt2_thermal "
         "onoise_r.x1.rt1_1overf onoise_r.x1.rt2_1overf"),
        ".endc", ".end", "",
    ])


def _frequency_index(frequencies: list[float], target: float) -> int:
    """Locate a measured frequency, allowing for rounding in the SPICE export."""
    for index, frequency in enumerate(frequencies):
        if math.isclose(frequency, target, rel_tol=1e-8):
            return index
    raise ValueError(f"resistor noise sweep lacks a sample at {target:g} Hz")


def resistor_reference(resistor: dict, condition: dut.Condition, current: float,
                       directory: Path) -> dict:
    """Read the pin-to-pin resistance and sum the terminal resistors' output
    noise powers at the applied DC bias: thermal PSD at ``RESISTOR_THERMAL_F``
    and flicker PSD at the PHASE-NOISE offset (both in V²/Hz)."""
    path, log = run_deck(resistor_reference_deck(resistor, condition, current), directory, "res")
    probe = {node: float(value) for node, value in re.findall(r"^v\((\w+)\)\s*=\s*([-+0-9.eE]+)", log, re.MULTILINE)}
    frequencies, (_, thermal1, thermal2, flicker1, flicker2) = parse_wrdata(directory / "resn.txt")
    high = _frequency_index(frequencies, RESISTOR_THERMAL_F)
    offset = _frequency_index(frequencies, OFFSET)
    return {
        "name": resistor["name"], "resistance": (probe["p"] - probe["n"]) / RESISTOR_PROBE_CURRENT,
        "current": current, "thermal_psd": thermal1[high]**2 + thermal2[high]**2,
        "flicker_psd": flicker1[offset]**2 + flicker2[offset]**2,
        "deck_sha256": _sha256(path), "export_sha256": _sha256(directory / "resn.txt"),
    }


def resistor_model_probe_deck(resistance: float, current: float, temp_c: float) -> str:
    """Three resistors of the pinned resistor models at one bias current, each
    behind its own source, for the AC ``.noise``: the body model of
    ``ppolyf_u_1k`` with a constant ``r`` (``lin``), the same made dependent
    on its own voltage as the PDK's body resistor is (`` beh``), and the
    terminal model at its sheet resistance (``term``). The models are copied
    from the PDK's subcircuit, where they are local to it."""
    return "\n".join([
        "* GF180 resistor models: body, voltage-dependent body, terminal -- GENERATED by sim/harness/noise.py",
        ".model probe_body r af=1 kf=2.62e-26 noise=1",
        ".model probe_term r af=1 kf=2.62e-26 rsh=85.45 tnom=25",
        f".temp {temp_c!r}",
        f"Ilin 0 lin dc {current!r} ac 1",
        f"Rlin lin 0 probe_body r={resistance!r}",
        f"Ibeh 0 beh dc {current!r} ac 1",
        f"Rbeh beh 0 probe_body r='{resistance!r}*(1+0*abs(v(beh)))'",
        f"Iterm 0 term dc {current!r} ac 1",
        "Rterm term 0 probe_term l=1u w=0.9704u",
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1",
        "set wr_singlescale",
        *(line for name, plot in (("lin", "noise1"), ("beh", "noise3"), ("term", "noise5"))
          for line in (f"noise v({name}) i{name} dec 10 1e3 1e8 1", f"setplot {plot}",
                       f"wrdata {name}.txt onoise_spectrum")),
        ".endc", ".end", "",
    ])


def resistor_model_probe(resistance: float, current: float, temp_c: float, directory: Path) -> dict:
    """:func:`resistor_model_probe_deck` read back: the one-sided noise PSD
    of each resistor at the PHASE-NOISE offset and at ``RESISTOR_THERMAL_F``
    (V^2/Hz)."""
    run_deck(resistor_model_probe_deck(resistance, current, temp_c), directory, "probe")
    result = {}
    for name in ("lin", "beh", "term"):
        frequencies, (density,) = parse_wrdata(directory / f"{name}.txt")
        result[name] = {"offset": density[_frequency_index(frequencies, OFFSET)]**2,
                        "thermal": density[_frequency_index(frequencies, RESISTOR_THERMAL_F)]**2}
    return result


def operating_point_deck(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str],
                         nodes: tuple[str, ...]) -> str:
    """The candidate with EN held at VDD and the harness crystal and load, at
    the operating point only: the enabled DC operating point the resistor
    currents of the bias network are read from."""
    return "\n".join([
        "* pierce_osc operating point -- GENERATED by sim/harness/noise.py",
        *dut.model_lines(condition),
        f".param vdd_val={condition.vdd!r}",
        *dut_lines,
        "VDD vdd 0 {vdd_val}",
        "VEN en 0 {vdd_val}",
        X1_CARD,
        *dut.crystal_lines(fixture),
        *dut.load_lines(fixture),
        "Rload clk 0 1e9",
        ".control", "set noaskquit", "set num_threads=1",
        "op", "print " + " ".join(f"v({node})" for node in nodes),
        ".endc", ".end", "",
    ])


def operating_point(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str],
                    nodes: tuple[str, ...], directory: Path) -> dict[str, float]:
    """Node voltages of the enabled operating point (:func:`operating_point_deck`)."""
    _, log = run_deck(operating_point_deck(condition, fixture, dut_lines, nodes), directory, "op")
    return {node: float(value) for node, value in re.findall(r"^v\(([\w.]+)\)\s*=\s*([-+0-9.eE]+)", log, re.MULTILINE)}


def resistor_current_psd(resistance: float, temp_c: float) -> float:
    """One-sided Johnson current PSD in A²/Hz across the measured resistance."""
    if not math.isfinite(resistance) or resistance <= 0:
        raise ValueError("resistor injection needs a positive finite resistance")
    return 4.0 * K_B * (T_ABS + temp_c) / resistance


def resistor_noise_lines(resistor: dict, resistance: float, temp_c: float, nt: float,
                         stream: int, shift: int, t_end: float = 0.0, psd_scale: float = 1.0) -> list[str]:
    """Keep both pin-to-bulk capacitors on their pins and put a Norton
    current source of one-sided PSD ``4 k T / R`` across the resistive path.
    Positive current raises the plus-terminal voltage at open circuit.
    ``t_end`` is the stop time of the deck (:func:`held_noise_expression`) and
    ``psd_scale`` the factor the source's PSD carries."""
    _check_psd_scale(psd_scale)
    na = trnoise_na(psd_scale * resistor_current_psd(resistance, temp_c), nt)
    return [
        resistor["line"],
        f"Bn{resistor['name'][1:]} {resistor['m']} {resistor['p']} I = {white_noise(na, nt, 'held', stream, shift, t_end)}",
    ]


def device_streams(devices: list[dict]) -> list[tuple[int, int]]:
    """``(white stream, 1/f stream)`` of every instance in order. The white
    sources of the NMOS instances alternate on streams 0 and 1 and those of
    the PMOS instances on streams 2 and 3, and each instance's 1/f network
    takes the other pair: no instance's white and 1/f source share a stream,
    and the devices of one type that conduct together (the input pair, the
    mirror load, the NAND pull-ups, its series pull-down) alternate."""
    seen = {model: 0 for model in sorted({dev["model"] for dev in devices})}
    out = []
    for dev in devices:
        k = seen[dev["model"]]
        seen[dev["model"]] = k + 1
        nmos = dev["model"].startswith("nfet")
        out.append((k % 2 if nmos else 2 + k % 2, 2 + k % 2 if nmos else k % 2))
    return out


def device_noise_lines(device: dict, white: dict, flicker: dict | None, nt: float,
                       modulators: tuple[str | None, str | None] = (None, None),
                       summer: str = "behavioural", level: float = 1.0, t_end: float = 0.0,
                       **band: float) -> list[str]:
    """The transient noise sources of one MOS instance on its top-level
    drain and source nodes: the held white current source of the record
    ``white``, and the held 1/f network of the record ``flicker`` between the
    same nodes. ``modulators`` name the nodes whose voltage scales each
    source (:func:`profile_modulator`): a stationary source without one.
    ``summer``, ``level`` and ``band`` are those of :func:`flicker_network_lines`.
    ``t_end`` is the stop time of the deck, for the reach of the held
    sequences (:func:`held_noise_expression`); without it a source is
    checked at its first sample alone."""
    suffix = device["name"][1:]
    na = trnoise_na(white["psd"], nt)
    white_mod, flicker_mod = modulators
    lines = [f"Bw{suffix} {device['d']} {device['s']} I = {white_noise(na, nt, 'held', white['stream'], white['shift'], t_end)}"
             + (f"*v({white_mod})" if white_mod else "")]
    if flicker is not None:
        lines += flicker_network_lines(f"f{suffix}", device["d"], flicker["a"], flicker["alpha"], nt,
                                       flicker["stream"], device["s"], flicker["shift"], flicker_mod,
                                       summer, level, t_end=t_end, **band)
    return lines


def dut_injection(summary: list[dict], dut_lines: list[str], resistances: dict[str, float],
                  temp_c: float, nt: float, summer: str = "behavioural",
                  poles_per_octave: int = FLICKER_POLES_PER_OCTAVE, level: float = 1.0,
                  shift: int = 0, dense: bool = False, psd_scale: float = 1.0,
                  only: Iterable[str] | None = None) -> Injection:
    """The transient noise sources of the candidate for the DUT decks.
    ``summary`` is the ``devices`` list of :func:`switching_noise` (the AC
    noise of every instance at the biases of its settled trajectory, one
    entry per instance of ``dut_lines``): each instance gets its white
    source of period-stationary PSD and, unless its 1/f noise at the
    PHASE-NOISE offset is below ``FLICKER_SHARE_MIN`` of its thermal noise,
    its 1/f network. ``resistances`` maps the name of each resistor instance
    of the candidate to the measured resistance of :func:`resistor_reference`
    whose parallel source carries ``4 k T / R`` (A²/Hz). Every source has its own
    ``(stream, shift)`` (:func:`device_streams`, ``SOURCE_SHIFT_STRIDE``).
    ``summer``, ``poles_per_octave`` and ``level`` select the form of every
    1/f network (:func:`flicker_network_lines`, :func:`flicker_sections`):
    the defaults are the networks of the recorded decks, and the cheaper
    source set is ``summer="native"`` with
    ``poles_per_octave=FLICKER_POLES_CHEAP`` and ``level=FLICKER_LEVEL_QUIET``,
    the same sources, streams and shifts through the same band response
    within ``FLICKER_RIPPLE_DB`` (:func:`flicker_ripple_db`). ``shift``
    advances every source by that many samples: decks at shifts further apart
    than their sources and records reach (:data:`REALIZATION_STRIDE`) read
    disjoint spans of the sequences. ``dense`` moves every source to the dense
    stream of its number (:data:`DENSE_STREAMS`), which ends at the engine's
    turn count: a dense source past it at its first sample is refused here,
    and one a deck's record reaches past is refused by the deck
    (:meth:`Injection.check_reach`). ``psd_scale`` multiplies the one-sided
    PSD of every source, white and 1/f alike, leaving each instance's streams,
    shift and hold where they are: a deck's sources at a fraction of their
    measured level are its amplitude control. ``only`` names the instances
    and resistors that carry their sources; one that is not named carries
    none, and every source kept keeps the stream and shift the full injection
    gives it, so the deck of a subset is the every-source deck's twin in the
    sources it keeps. ``None`` keeps every source: the recorded decks.
    Every source of the full injection has its place whether it is kept or
    not, since a resistor's stream is its place's."""
    _check_summer(summer)
    _check_psd_scale(psd_scale)
    devices = dut_devices("\n".join([*dut_lines, X1_CARD]))
    by_name = {entry["name"]: entry for entry in summary}
    if len(by_name) != len(summary) or not {dev["name"] for dev in devices} <= by_name.keys():
        raise ValueError("the switching summary needs exactly one entry per candidate instance")
    resistors = dut_resistors(dut_lines)
    if set(resistances) != {r["name"] for r in resistors}:
        raise ValueError("every resistor instance of the candidate needs its measured resistance")
    names = {dev["name"] for dev in devices} | {r["name"] for r in resistors}
    if only is not None:
        only = tuple(only)
        if not only or len(set(only)) != len(only) or not set(only) <= names:
            raise ValueError(f"the kept sources {only!r} need distinct names among the candidate's {sorted(names)}")

    def keep(name: str) -> bool:
        return only is None or name in only

    # ``placed`` counts the sources the full injection has placed, kept or not: a source's stream and
    # shift are its place's in that count, so the full injection's and the subset's agree on them.
    shifts = itertools.count(1)
    offset = DENSE_STREAMS if dense else 0
    sources: list[dict] = []
    lines: list[str] = []
    placed = 0
    for dev, (white_stream, flicker_stream) in zip(devices, device_streams(devices)):
        entry = by_name[dev["name"]]
        white = {"kind": "white", "device": dev["name"], "psd": psd_scale * entry["thermal_psd"],
                 "stream": offset + white_stream, "shift": shift + SOURCE_SHIFT_STRIDE * next(shifts)}
        placed += 1
        fit = entry["flicker_fit"]
        flicker = None
        if fit["a"] > 0.0 and entry["flicker_at_offset"] >= FLICKER_SHARE_MIN * entry["thermal_psd"]:
            flicker = {"kind": "flicker", "device": dev["name"], "a": psd_scale * fit["a"], "alpha": fit["alpha"],
                       "psd": psd_scale * entry["flicker_at_offset"], "stream": offset + flicker_stream,
                       "shift": shift + SOURCE_SHIFT_STRIDE * next(shifts)}
            placed += 1
        if not keep(dev["name"]):
            continue
        if flicker is not None:
            sources.append(flicker)
        sources.append(white)
        lines += device_noise_lines(dev, white, flicker, nt, summer=summer, level=level,
                                    per_octave=poles_per_octave)
    body = []
    for raw in dut_lines:
        found = next((r for r in resistors if r["line"] == re.split(r";|\s\$", raw, maxsplit=1)[0].strip()), None)
        if found is None:
            body.append(raw)
            continue
        stream, index = offset + placed % HELD_SOURCES, shift + SOURCE_SHIFT_STRIDE * next(shifts)
        placed += 1
        if not keep(found["name"]):
            body.append(raw)
            continue
        psd = psd_scale * resistor_current_psd(resistances[found["name"]], temp_c)
        sources.append({"kind": "resistor", "device": found["name"], "resistance": resistances[found["name"]],
                        "psd": psd, "stream": stream, "shift": index})
        body += resistor_noise_lines(found, resistances[found["name"]], temp_c, nt, stream, index, psd_scale=psd_scale)
    return Injection(tuple(lines), tuple(body), tuple(sources), tuple(dut_lines), temp_c, nt, summer,
                     poles_per_octave, level, shift, dense, psd_scale, only)


# The output chain of the candidate behind the first buffer: B1, B2, the
# NAND with EN and the output inverter. Driven by one recorded period of the
# crystal node it is a periodically excited circuit, so its instances can
# carry their true cyclostationary noise: the white source of an instance is
# scaled by the square root of its thermal profile over the period
# (:func:`profile_modulator`), where the candidate deck itself, whose period
# is its own to find, has to use the period-stationary source.
BUFFER_DEVICES = ("mb1n", "mb1p", "mb2n", "mb2p", "mnda", "mndb", "mndc", "mndd", "moutn", "moutp")


def buffer_devices(dut_lines: list[str]) -> list[dict]:
    """The MOS instances of the output chain (:func:`dut_devices` of the
    candidate), their nodes on the top level of the candidate deck."""
    devices = [dev for dev in dut_devices("\n".join([*dut_lines, X1_CARD])) if dev["name"] in BUFFER_DEVICES]
    if {dev["name"] for dev in devices} != set(BUFFER_DEVICES):
        raise ValueError("the candidate needs every instance of the output chain")
    return devices


def drive_period(t: list[float], y: list[float]) -> float:
    """The period of :func:`drive_lines`: ``len(y)`` sample intervals of the
    record."""
    if len(t) != len(y) or len(y) < 3 or any(b <= a for a, b in itertools.pairwise(t)):
        raise ValueError("the drive needs an increasing record of at least three samples")
    return (t[-1] - t[0]) / (len(t) - 1) * len(y)


def phase_table(period: float, points: Iterable[tuple[float, float]]) -> str:
    """A behavioural expression that is piecewise linear in the phase of
    ``period``, through ``points`` of phase (0 to 1) and value. Unlike a PWL
    source it gives the deck no breakpoints."""
    turns = f"time/{period!r}"
    return f"pwl({turns} - floor({turns}), " + ", ".join(f"{at:.6g}, {value:.9g}" for at, value in points) + ")"


def drive_lines(t: list[float], y: list[float], table: bool = False) -> list[str]:
    """One recorded period of the crystal node as ``Vdrive``, a repeating
    ideal voltage source on ``xout``: the ``len(y)`` samples of the record
    from ``t`` and ``y``, closed by the first sample one spacing later, so
    the drive repeats every :func:`drive_period`. With ``table`` the same
    waveform is a :func:`phase_table`."""
    spacing = drive_period(t, y) / len(y)
    points = [(k * spacing, value) for k, value in enumerate(y)] + [(len(y) * spacing, y[0])]
    if table:
        closed = ((k / len(y), value) for k, value in enumerate([*y, y[0]]))
        return ["Bdrive xout 0 V = " + phase_table(drive_period(t, y), closed)]
    return ["Vdrive xout 0 PWL(" + " ".join(f"{at!r} {value!r}" for at, value in points) + ") r=0"]


def profile_modulator(name: str, profile: list[float], period: float) -> list[str]:
    """A repeating voltage source of one period whose square is the
    ``profile`` relative to its mean: a staircase of ``len(profile)`` steps,
    the square root of ``profile[k]`` over the mean on step ``k``. A white
    source it scales has the thermal PSD of its instance at that phase of
    the period, and the period average of its square is one."""
    if len(profile) < 2 or sum(profile) <= 0.0 or period <= 0.0:
        raise ValueError("the modulator needs a positive profile and a period")
    mean = sum(profile) / len(profile)
    width = period / len(profile)
    points = [(at, math.sqrt(value / mean)) for k, value in enumerate(profile) for at in (k * width, (k + 1) * width)]
    return [f"V{name} {name} 0 PWL(" + " ".join(f"{at!r} {value!r}" for at, value in points) + ") r=0"]


def phase_modulator(name: str, phases: list[float], values: list[float], psd: float, period: float) -> list[str]:
    """A voltage over the phase of the period, between ``values`` of a PSD
    measured at ``phases`` (fractions of the period from 0 to 1, denser where
    the instance switches): the square root of the PSD over ``psd``, the level
    of the source it scales. The scaled source has the measured PSD at every
    phase, whatever the average it was given."""
    if (len(phases) != len(values) or len(phases) < 2 or phases[0] != 0.0 or phases[-1] != 1.0
            or any(b <= a for a, b in itertools.pairwise(phases))):
        raise ValueError("the modulator needs one value per phase, increasing from 0 to 1")
    if min(values) < 0.0 or psd <= 0.0 or period <= 0.0:
        raise ValueError("the modulator needs PSDs, the level of its source and a period")
    table = phase_table(period, ((phase, math.sqrt(value / psd)) for phase, value in zip(phases, values)))
    return [f"B{name} {name} 0 V = {table}"]


def buffer_deck(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str], drive_t: list[float],
                drive_y: list[float], records: list[dict], tmax_per_cycle: int, nt: float, cycles: int,
                seed: int = SEED, profiles: dict[str, dict] | None = None,
                export_per_cycle: int = EXPORT_PER_CYCLE, summer: str = "behavioural",
                poles_per_octave: int = FLICKER_POLES_PER_OCTAVE, level: float = 1.0,
                solver: dict[str, float] | None = None, save_exports: bool = False,
                export_nodes: tuple[str, ...] = (), drive_table: bool = False) -> str:
    """Noise-enabled transient of the output chain (:func:`buffer_devices`)
    with EN at VDD, CLK_OUT on the 50 fF load behind the 200 MHz measurement
    filter, and one recorded period of the crystal node (``drive_t``,
    ``drive_y``, :func:`drive_lines`) on its input. ``records`` are
    the ``injection`` source records of the chain's instances: without
    ``profiles`` each source is period-stationary; with ``profiles`` (per
    instance its ``thermal`` and ``flicker`` profiles over the drive period)
    every source is scaled by the square root of its profile
    (:func:`profile_modulator`), the cyclostationary source of an instance
    whose bias is periodic with the drive; the 1/f profile is the one read
    at the PHASE-NOISE offset, applied at every frequency. An instance whose
    profile also has a ``phase`` list gets the PSDs measured at those phases
    instead (:func:`phase_modulator`), and not only their shape. An empty ``records`` is the
    deterministic deck. The transient runs ten ``cycles`` longer (the 1/f
    sources' poles above the record's lowest frequency settle there); the
    last ``cycles`` nominal periods of CLK_OUT and the filtered clock are
    exported to ``jit.txt`` at ``export_per_cycle`` samples per period
    (``EXPORT_PER_CYCLE`` by default). ``summer``, ``poles_per_octave`` and
    ``level`` select the form of every 1/f network as in :func:`dut_injection`;
    the defaults are the networks of the recorded chain cells, and at a
    section level other than 1 V the hold must be a whole number of maximum
    steps (:func:`hold_steps`), since nothing in the deck then refines the
    step at a sample change. ``solver`` and ``save_exports`` are those of
    :func:`dut_settling_deck`. A held source is refused when the transient
    takes it past the engine's turn count (:func:`check_held_reach`).
    ``export_nodes`` are written over the last
    period to ``nodes.txt``, both ends included. ``drive_table`` drives the
    chain without breakpoints (:func:`drive_lines`): the 40 of the PWL source
    take a fifth of the solver's steps at ``T/200`` and ``trtol`` 0.25."""
    _check_summer(summer)
    if export_nodes and save_exports:
        raise ValueError("a deck that saves only its exports has no other nodes")
    tstep = fixture.t_cycle / export_per_cycle
    tmax = fixture.t_cycle / tmax_per_cycle
    check_export_grid(tstep, tmax)
    if level != 1.0:
        hold_steps(nt, tmax)
    devices = {dev["name"]: dev for dev in buffer_devices(dut_lines)}
    n_end = round(cycles * 1.1) * export_per_cycle
    t_end = n_end * tstep
    first = n_end - cycles * export_per_cycle
    body = [f"{dev['name'].upper()} {dev['d']} {dev['g']} {dev['s']} {dev['b']} {dev['model']} "
            f"w={dev['w']!r} l={dev['l']!r} m={dev['m']!r}" for dev in devices.values()]
    by_kind = {(r["kind"], r["device"]): r for r in records}
    if not {r["device"] for r in records} <= devices.keys() or len(by_kind) != len(records):
        raise ValueError("the records must name the chain's instances once per kind")
    lines: list[str] = []
    for name, dev in devices.items():
        white, flicker = by_kind.get(("white", name)), by_kind.get(("flicker", name))
        if white is None and flicker is not None:
            raise ValueError("a 1/f record needs the white record of its instance")
        if white is None:
            continue
        modulators = (None, None)
        if profiles is not None and "phase" in profiles[name]:
            period, phases = drive_period(drive_t, drive_y), profiles[name]["phase"]
            lines += phase_modulator(f"mw{name[1:]}", phases, profiles[name]["thermal"], white["psd"], period)
            modulators = (f"mw{name[1:]}", None)
            if flicker is not None:
                lines += phase_modulator(f"mf{name[1:]}", phases, profiles[name]["flicker"], flicker["psd"], period)
                modulators = (modulators[0], f"mf{name[1:]}")
        elif profiles is not None:
            period = drive_period(drive_t, drive_y)
            thermal = profiles[name]["thermal"]
            lines += profile_modulator(f"mw{name[1:]}", thermal, period)
            modulators = (f"mw{name[1:]}", None)
            if flicker is not None:
                lines += profile_modulator(f"mf{name[1:]}", profiles[name]["flicker"], period)
                modulators = (modulators[0], f"mf{name[1:]}")
        lines += device_noise_lines(dev, white, flicker, nt, modulators, summer=summer, level=level, t_end=t_end,
                                    per_octave=poles_per_octave)
    node_exports = []
    if export_nodes:
        last = f"[{n_end - export_per_cycle},{n_end}]"
        node_exports = [*(f"let node{i} = v({node}){last}" for i, node in enumerate(export_nodes)),
                        f"let tnode = time{last}", "setscale tnode",
                        "wrdata nodes.txt " + " ".join(f"node{i}" for i in range(len(export_nodes)))]
    network = ""
    if (summer, poles_per_octave, level) != ("behavioural", FLICKER_POLES_PER_OCTAVE, 1.0):
        network = f" flicker_summer={summer} flicker_poles_per_octave={poles_per_octave} flicker_level={level!r}"
    return "\n".join([
        f"* pierce_osc output chain {fixture.name} {condition.id} -- GENERATED by sim/harness/noise.py",
        f"* dut=pierce_osc_v1 mos={dut.MOS_SECTIONS[condition.process]} "
        f"passives={','.join(dut.PASSIVE_SECTIONS)} nt={nt!r}"
        + (" sources=chain" if records else "") + (" modulated" if profiles is not None else "") + network,
        *dut.model_lines(condition),
        f".param vdd_val={condition.vdd!r}",
        *body,
        "VDD vdd 0 {vdd_val}",
        "VEN en 0 {vdd_val}",
        *drive_lines(drive_t, drive_y, drive_table),
        *dut.load_lines(fixture)[-1:],
        "Rload clk 0 1e9",
        *filter_lines(),
        *lines,
        solver_line(solver),
        *_control(["op", "print v(vdd)", *(["save v(clk) v(clkf)"] if save_exports else [])],
                  f"{tstep!r} {t_end!r} 0 {tmax!r}",
                  [*(["rusage all"] if solver else []),
                   f"let clkj = v(clk)[{first},{n_end}]", f"let clkfj = v(clkf)[{first},{n_end}]",
                   f"let tj = time[{first},{n_end}]", "setscale tj", "wrdata jit.txt clkj clkfj",
                   *node_exports],
                  seed),
    ])


def stream_correlation(sources: list[dict], samples: int) -> dict:
    """The largest Pearson correlation, over the first ``samples`` of their
    unit sequences, between any two sources that share a stream, and the
    root mean square over those pairs. Two sources at one shift would read
    1; independent sequences read about ``1 / sqrt(samples)``."""
    groups: dict[int, list[dict]] = {}
    for source in sources:
        groups.setdefault(source["stream"], []).append(source)
    worst, squares, pairs = 0.0, 0.0, 0
    for stream, group in groups.items():
        columns = [[held_sample(n, stream, s["shift"]) for n in range(samples)] for s in group]
        means = [sum(c) / samples for c in columns]
        for i, j in itertools.combinations(range(len(group)), 2):
            num = sum((a - means[i]) * (b - means[j]) for a, b in zip(columns[i], columns[j]))
            den = math.sqrt(sum((a - means[i]) ** 2 for a in columns[i])
                            * sum((b - means[j]) ** 2 for b in columns[j]))
            r = num / den
            squares += r * r
            pairs += 1
            if abs(r) > abs(worst):
                worst = r
    return {"worst_r": worst, "rms_r": math.sqrt(squares / pairs) if pairs else math.nan, "pairs": pairs,
            "samples": samples}


def switching_source_table(result: dict) -> dict:
    """The committed form of a :func:`switching_noise` result: its provenance
    and, per instance, the period-stationary source ``dut_injection`` builds
    the transient sources from, without the per-sample profiles."""
    keys = ("name", "model", "w", "l", "m", "d", "g", "s", "b", "samples", "thermal_psd", "thermal_peak_psd",
            "thermal_peak_ratio", "flicker_fit", "flicker_at_offset", "flicker_corner_hz", "other_fraction")
    return {
        "condition": result["condition"], "fixture": result["fixture"], "t_en_fall": result["t_en_fall"],
        "tmax_per_cycle": result["tmax_per_cycle"], "offset_hz": result["offset_hz"],
        "trajectory_deck_sha256": result["trajectory_deck_sha256"], "ss_sha256": result["ss_sha256"],
        "nodes_sha256": result["nodes_sha256"], "map_deck_sha256": result["map_deck_sha256"],
        "stability": result["settled"]["stability"],
        "devices": [{key: dev[key] for key in keys} for dev in result["devices"]],
    }


def hold_power_db(frequency: float, nt: float) -> float:
    """Power response in dB of the zero-order hold of interval ``nt``:
    ``(sin(pi f nt) / (pi f nt))^2``."""
    x = math.pi * frequency * nt
    if x == 0.0:
        return 0.0
    response = math.sin(x) / x
    return -math.inf if response == 0.0 else 20.0 * math.log10(abs(response))


def held_spectrum(stream: int, nt: float, start_s: float, duration_s: float, freqs: list[float],
                  bin_target: float = HELD_BIN, *, shift: int = 0) -> dict[float, float]:
    """One-sided PSD of the held sequence of ``stream``, over ``duration_s``
    from ``start_s`` of its native grid, relative to the nominal ``2 NT`` of
    :func:`trnoise_psd` at ``NA`` of 1: the level a deck injects, before the
    hold (:func:`hold_power_db`). ``shift`` is the source's deck index shift.
    Each frequency is the mean Hann periodogram
    of detrended segments that place it at bin ``bin_target``; a record too
    short for ``HELD_MIN_SEGMENTS`` such segments leaves the frequency out."""
    first, count = round(start_s / nt), round(duration_s / nt)
    samples = array("d", (held_sample(k, stream, shift) for k in range(first, first + count)))
    out: dict[float, float] = {}
    for frequency in freqs:
        n_seg = max(16, round(bin_target / (frequency * nt)))
        segments = count // n_seg
        if segments < HELD_MIN_SEGMENTS:
            continue
        window = _hann(n_seg)
        total = 0.0
        for s in range(segments):
            total += _segment_psd(_detrend(samples[s * n_seg:(s + 1) * n_seg]), window, 1.0 / nt, frequency)
        out[frequency] = total / segments / (2.0 * nt)
    return out


_DIGEST_BLOCK_BYTES = 256 * 1024


def _sha256(path: Path | str) -> str:
    """Digest of the file's bytes, read in blocks: a waveform export is tens
    of megabytes and is verified at sealing and again at collection."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(_DIGEST_BLOCK_BYTES):
            digest.update(block)
    return digest.hexdigest()


def _operating_point(log: str, parameter: str) -> float | None:
    match = re.search(rf"@m1\[{parameter}\]\s*=\s*([-+0-9.eE]+)", log)
    return float(match[1]) if match else None


def parse_wrdata(path: Path | str) -> tuple[list[float], list[list[float]]]:
    """Read one shared scale followed by all voltages. The behavioural benches
    in :mod:`harness.spice` export a separate scale before each voltage."""
    scale: list[float] = []
    cols: list[list[float]] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) < 2:
                continue
            scale.append(float(parts[0]))
            for i, token in enumerate(parts[1:]):
                if i >= len(cols):
                    cols.append([])
                cols[i].append(float(token))
    return scale, cols


def deck_outputs(deck: str) -> list[str]:
    """The ``wrdata`` files a generated deck writes, in deck order."""
    return [fields[1] for line in deck.splitlines()
            if len(fields := line.split()) >= 2 and fields[0].lower() == "wrdata"]


def run_deck(deck: str, directory: Path, name: str, timeout: float = 1800.0) -> tuple[Path, str]:
    """Write ``name.sp`` and run it with ``ngspice -b`` in ``directory`` (one
    unit, local); returns the deck path and log. Raises ``spice.BenchError``
    on a failed run or a missing wrdata export."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.sp"
    path.write_text(deck)
    return path, spice.run_batch(path, [directory / name for name in deck_outputs(deck)], timeout)


# The noise decks on the batch fleet: a ``klt sim`` deck-list request runs
# each generated deck verbatim in isolation and returns its engine streams
# and declared outputs, so a run longer than a Builder step is submitted
# with ``--submit-only`` and collected later with ``--attach`` (klt sim
# documentation, "Pre-composed decks" and "Asynchronous submit"). The fleet
# bounds one job by its whole-job ceiling: 3600 s on the default sim profile
# and 7200 s on ``simlong``; a deck that cannot finish inside it is refused
# here before any launch rather than killed at the ceiling.
KLT = "klt"
KLT_TIMEOUT_S = 1800
KLT_CAPACITY_WAIT_S = 600
KLT_IMAGE_PROFILE = "simlong"
KLT_SIMLONG_JOB_S = 7200
KLT_PROFILE_JOB_S = {"sim": 3600, "simlong": KLT_SIMLONG_JOB_S}
KLT_RESERVE_S = 120
KLT_CEILING_CHECK = "enforce"
_UNIT_ID = re.compile(r"[^/\\]+")
_UNIT_STREAMS = ("stdout.bin", "stderr.bin")
_RESERVED_UNIT_FILES = (*_UNIT_STREAMS, "unit.json", ".spiceinit")
_UNIT_RECORD_VERSION = 1
# A run is sealed where it came back: klt leaves a file of the output
# directory that is not a unit's directory alone, so the sealed report
# outlives a later run into the same place.
KLT_SEALED_REPORT = "sealed-report.json"
_MANIFEST_VERSION = 1


def compose(directory: Path, decks: dict[str, tuple[str, float]]) -> list[dict]:
    """Write generated decks for :func:`klt_request`: ``decks`` maps a unit
    id to its deck and its timeout in seconds. Each deck is written as
    ``<id>.spice`` and declared with the files it writes
    (:func:`deck_outputs``), which the runner reports present or missing.
    Returns the deck-list units."""
    units = []
    for unit_id, (deck, timeout_s) in decks.items():
        if not _UNIT_ID.fullmatch(unit_id) or unit_id in (".", ".."):
            raise ValueError(f"unit id {unit_id!r} is not a single path segment")
        if unit_id == KLT_SEALED_REPORT:
            raise ValueError(f"unit id {unit_id!r} is the name of the sealed report in the output directory")
        if not timeout_s > 0.0 or not math.isfinite(timeout_s):
            raise ValueError(f"unit {unit_id!r} needs a positive finite timeout")
        outputs = deck_outputs(deck)
        if not outputs:
            raise ValueError(f"unit {unit_id!r} writes no wrdata output")
        if any(name in _RESERVED_UNIT_FILES for name in outputs):
            raise ValueError(f"unit {unit_id!r} writes a file the runner reserves")
        units.append({"id": unit_id, "deck": f"{unit_id}.spice", "outputs": outputs, "timeout_s": timeout_s})
    directory.mkdir(parents=True, exist_ok=True)
    for unit in units:
        (directory / unit["deck"]).write_text(decks[unit["id"]][0])
    return units


def klt_request(units: list[dict], *, backend: str = "batch", max_workers: int = 1,
                image_profile: str = KLT_IMAGE_PROFILE, capacity_wait_s: float = KLT_CAPACITY_WAIT_S,
                ceiling_check: str = KLT_CEILING_CHECK, job_timeout_s: float | None = None) -> dict:
    """A ``klt sim`` deck-list request for the noise decks. The engine is
    pinned to the major version of the records (``sim/toolchain.json``). On
    ``batch`` the worker's PDK revision is graded against the submitting
    host's install when the run is collected, the job takes the fleet's
    ``simlong`` profile, waits out a capacity refusal and is refused before
    any launch when its serial bound (the sum of the deck timeouts plus the
    runner's reserve) exceeds the profile's whole-job ceiling. A pool with a
    worker for every deck ends with its longest deck and not after their sum:
    ``job_timeout_s`` states that wall bound instead (klt's
    ``batch.job_timeout_s``), and is refused above the ceiling, below the
    longest deck timeout with the reserve, or for a pool that queues."""
    if job_timeout_s is not None:
        longest = max(unit["timeout_s"] for unit in units) + KLT_RESERVE_S
        if backend != "batch" or max_workers < len(units):
            raise ValueError("a stated job bound needs a batch pool with a worker for every deck")
        if not longest <= job_timeout_s <= KLT_PROFILE_JOB_S.get(image_profile, 0.0):
            raise ValueError(f"job_timeout_s {job_timeout_s} s must hold the longest deck and its reserve "
                             f"({longest} s) within the {image_profile!r} profile's ceiling")
    pins = toolchain.load_pins()
    request = dut.klt_request(units, backend=backend, max_workers=max_workers)
    request["engine_version"] = str(pins["ngspice_min_major"])
    request["options"]["timeout_s"] = max(unit["timeout_s"] for unit in units)
    if backend == "batch":
        request["options"]["require_pdk_match"] = True
        request["batch"] = {"image_profile": image_profile, "capacity_wait_s": capacity_wait_s,
                            "job_ceiling_check": ceiling_check}
        if job_timeout_s is not None:
            request["batch"]["job_timeout_s"] = job_timeout_s
    return request


def klt_requests(units: list[dict], *, max_job_s: float | None = None, reserve_s: float = KLT_RESERVE_S,
                 image_profile: str = KLT_IMAGE_PROFILE, **options) -> list[dict]:
    """Consecutive :func:`klt_request` groups whose serial bounds each fit the
    whole-job ceiling of ``image_profile``; ``max_job_s`` may lower that
    ceiling and never raise it. The fleet assesses a deck list as one job at
    the sum of its deck timeouts plus its own 120 s, whatever the caller
    budgets: ``reserve_s`` may add to that reserve and never go below it, or
    a group that fits here is refused there. On ngspice-47's fleet client that
    assessment ignores ``--max-units-per-job`` and ``job_ceiling_check:
    "split"`` (klt 0.10.11: a six-deck list is refused as one unit however it
    is capped; klayout-tools#10375), so a set longer than one job is several
    requests, submitted with ``--batch-set``. A deck whose own timeout
    exceeds the ceiling is refused: it cannot run on the fleet as one unit."""
    ceiling = KLT_PROFILE_JOB_S.get(image_profile)
    if ceiling is None:
        raise ValueError(f"image profile {image_profile!r} has no known job ceiling")
    if max_job_s is None:
        max_job_s = ceiling
    elif not max_job_s <= ceiling:
        raise ValueError(f"max_job_s {max_job_s} s exceeds the {image_profile!r} profile's {ceiling} s job ceiling")
    if not reserve_s >= KLT_RESERVE_S:
        raise ValueError(f"reserve_s {reserve_s} s is below the {KLT_RESERVE_S} s the fleet adds to every job's bound")
    options["image_profile"] = image_profile
    requests: list[dict] = []
    group: list[dict] = []
    bound = 0.0
    for unit in units:
        if unit["timeout_s"] + reserve_s > max_job_s:
            raise ValueError(f"unit {unit['id']!r}: timeout {unit['timeout_s']} s exceeds the fleet's "
                             f"{max_job_s} s job ceiling with the {reserve_s} s reserve")
        if group and bound + unit["timeout_s"] + reserve_s > max_job_s:
            requests.append(klt_request(group, **options))
            group, bound = [], 0.0
        group.append(unit)
        bound += unit["timeout_s"]
    if group:
        requests.append(klt_request(group, **options))
    return requests


def _verify_unit_record(unit: dict, udir: Path, deck_sha256: str) -> dict[str, str]:
    """The output hashes of a passed ``unit``, taken from the runner's own
    ``unit.json`` beside them. Refused unless that record is of the composed
    deck (``deck_sha256``) and the reported run, and every declared output and
    both streams are present with the recorded hashes: a directory reused by a
    later run otherwise hands its waveform to an earlier report."""
    def refuse(why: str) -> ValueError:
        return ValueError(f"unit {unit['id']!r}: {why}")

    if unit.get("deck_sha256") != deck_sha256:
        raise refuse("passed without the composed deck's SHA-256")
    try:
        record = json.loads((udir / "unit.json").read_text())
        version, result, hashes = record["record_version"], record["result"], dict(record["output_sha256"])
        recorded_deck = record["key"]["deck_sha256"]
        run = [result.get(key) for key in ("id", "status", "exit_code", "duration_s", "deck_sha256", "outputs")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise refuse(f"no readable unit record in {udir}") from exc
    if version != _UNIT_RECORD_VERSION or recorded_deck != deck_sha256:
        raise refuse("the unit record is of a different deck or version")
    if run != [unit.get(key) for key in ("id", "status", "exit_code", "duration_s", "deck_sha256", "outputs")]:
        raise refuse("the unit record is of a different run than the report")
    if unit.get("missing_outputs") or sorted(hashes) != sorted(unit.get("outputs", [])):
        raise refuse("the unit record does not cover the declared outputs")
    for name, digest in hashes.items():
        if not (udir / name).is_file() or _sha256(udir / name) != digest:
            raise refuse(f"output {name!r} differs from the unit record")
    if not all((udir / stream).is_file() for stream in _UNIT_STREAMS):
        raise refuse("an engine stream is missing")
    return hashes


def _composed_deck(unit: dict, decks: Path) -> tuple[bytes, bool]:
    """The deck composed for ``unit`` under ``decks``, and whether the runner
    executed one; refused when it executed other bytes."""
    deck = (Path(decks) / unit["deck"]).read_bytes()
    executed = unit.get("deck_sha256")
    if executed is not None and executed != hashlib.sha256(deck).hexdigest():
        raise ValueError(f"unit {unit['id']!r}: KLT executed a different deck")
    return deck, executed is not None


def _refuse_sealed(outdir: Path) -> None:
    if (Path(outdir) / KLT_SEALED_REPORT).exists():
        raise ValueError(f"{outdir} already holds a sealed run: one execution, one directory")


def seal_report(report: dict, outdir: Path, decks: Path) -> dict:
    """Seal the report of the ``klt sim`` deck-list run that has just come
    back into ``outdir``: a copy in which every unit carries a ``manifest``,
    the SHA-256 of the engine streams it left and, for a passed unit, of each
    declared output, written to ``<outdir>/sealed-report.json`` as well. klt's
    report names a unit's files and not their content, and a later run into
    the same directory replaces them, and the runner's ``unit.json``, under a
    report that can be identical (the same deck with another included file,
    the same rounded duration), so the hashes are taken once, with the report
    they belong to. A passed unit is sealed only when the runner's
    ``unit.json`` binds its files to the composed deck and the reported run
    (:func:`_verify_unit_record`). The file is created exclusively: a
    directory is sealed once, and a second execution needs its own."""
    outdir = Path(outdir)
    _refuse_sealed(outdir)
    sealed = json.loads(json.dumps(report))
    for unit in sealed.get("units", []):
        if "manifest" in unit:
            raise ValueError(f"unit {unit['id']!r}: the report is already sealed")
        deck, ran = _composed_deck(unit, decks)
        udir = outdir / unit["id"]
        outputs = (_verify_unit_record(unit, udir, hashlib.sha256(deck).hexdigest())
                   if unit.get("status") == "pass" else {})
        streams = {name: _sha256(udir / name) for name in _UNIT_STREAMS if ran and (udir / name).is_file()}
        unit["manifest"] = {"version": _MANIFEST_VERSION, "outputs": outputs, "streams": streams}
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        with open(outdir / KLT_SEALED_REPORT, "x", encoding="utf-8") as handle:
            handle.write(json.dumps(sealed, indent=1) + "\n")
    except FileExistsError:
        _refuse_sealed(outdir)
        raise
    return sealed


def klt_sim(request: Path, outdir: Path, *flags: str, decks: Path | None = None) -> dict:
    """Run ``klt sim`` on the deck-list ``request`` into ``outdir`` and return
    its report, sealed in the same step (:func:`seal_report`) when units were
    executed; ``decks`` is where they were composed (the request's directory
    by default). ``outdir`` takes one execution: klt replaces every unit's
    directory, so one that already holds a sealed run is refused before klt
    starts. A ``--dry-run`` plan and a ``--submit-only`` receipt execute
    nothing and are returned as printed. The report is on stdout for exit
    codes 0 and 4 alike (gate on its ``status``, and on each unit's); any
    other exit is the tool's own failure and raises with what it printed."""
    request, outdir = Path(request), Path(outdir)
    _refuse_sealed(outdir)
    done = subprocess.run([KLT, "sim", str(request), "-o", str(outdir), "--format", "json", *flags],
                          capture_output=True, text=True, check=False)
    if done.returncode not in (0, 4):
        raise RuntimeError(f"klt sim exited {done.returncode}: {done.stderr[-2000:]}{done.stdout[-2000:]}")
    report = json.loads(done.stdout)
    units = report.get("units")
    if report.get("dry_run") or not isinstance(units, list) or not all("status" in unit for unit in units):
        return report
    return seal_report(report, outdir, request.parent if decks is None else decks)


def _sealed_manifest(unit: dict) -> tuple[dict[str, str], dict[str, str]]:
    """The output and stream hashes sealed into the report entry of a
    ``unit`` the runner executed; refused when the report carries none, or a
    passed unit's does not cover its declared outputs and both streams."""
    def refuse(why: str) -> ValueError:
        return ValueError(f"unit {unit['id']!r}: {why}")

    try:
        manifest = unit["manifest"]
        version, outputs, streams = manifest["version"], dict(manifest["outputs"]), dict(manifest["streams"])
    except (KeyError, TypeError, ValueError) as exc:
        raise refuse("the report is not sealed: it carries no manifest of this run's files") from exc
    if version != _MANIFEST_VERSION:
        raise refuse("the manifest is of a different version")
    if unit.get("status") != "pass":
        return {}, streams
    if (unit.get("missing_outputs") or sorted(outputs) != sorted(unit.get("outputs", []))
            or sorted(streams) != sorted(_UNIT_STREAMS)):
        raise refuse("the manifest does not cover the declared outputs and both engine streams")
    return outputs, streams


def collected_units(report: dict, outdir: Path, decks: Path) -> dict[str, dict]:
    """Read a sealed ``klt sim`` deck-list report (:func:`klt_sim`,
    :func:`seal_report`) back, one record per unit keyed by id: the report's
    entry (diagnostics included), ``deck_text`` (the deck composed under
    ``decks``, refused when the executed SHA-256 differs from it), ``log``
    (the engine's stdout and stderr streams), ``directory`` (where its outputs
    came back) and ``files`` (the SHA-256 of each output). Every file read is
    held to the report's own ``manifest``: a unit whose report carries none,
    or whose directory no longer has those bytes (another run came back into
    it), is refused, whatever the ``unit.json`` there now says. A unit that
    did not pass claims no ``files``, and one the runner never executed no
    ``log`` either: what is in its directory then is not this run's."""
    units = {}
    for unit in report.get("units", []):
        deck, ran = _composed_deck(unit, decks)
        udir = Path(outdir) / unit["id"]
        if unit.get("status") == "pass" and not ran:
            raise ValueError(f"unit {unit['id']!r}: passed without the composed deck's SHA-256")
        files, streams = _sealed_manifest(unit) if ran else ({}, {})
        for name, digest in {**streams, **files}.items():
            if not (udir / name).is_file() or _sha256(udir / name) != digest:
                raise ValueError(f"unit {unit['id']!r}: {name!r} differs from the sealed manifest: "
                                 "the directory holds another run")
        log = "".join((udir / stream).read_text(errors="replace") + "\n" for stream in _UNIT_STREAMS if stream in streams)
        units[unit["id"]] = {**unit, "deck_text": deck.decode(), "log": log, "directory": udir, "files": files}
    return units


def attached_units(request: Path, run: Path, job_id: str) -> dict[str, dict]:
    """The verified units (:func:`collected_units`) of the finished batch job
    ``job_id`` of the deck-list ``request``, whose decks are beside it. A
    report already sealed in ``run`` is read back and nothing is invoked;
    otherwise the job is attached and sealed there (:func:`klt_sim`). A
    report of another job, or one that names none, is refused before any unit
    is collected."""
    sealed = run / KLT_SEALED_REPORT
    report = (json.loads(sealed.read_text()) if sealed.is_file()
              else klt_sim(request, run, "--backend", "batch", "--attach", job_id))
    held = report.get("environment", {}).get("remote", {}).get("job_id")
    if held != job_id:
        raise ValueError(f"{run} holds the run of job {held}, not of {job_id}: move it aside to attach another")
    return collected_units(report, run, request.parent)
