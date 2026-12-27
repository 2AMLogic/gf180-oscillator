#!/usr/bin/env python3
"""Independence at +10 kHz of the twenty shifted windows of the draft's planted
control (README section 44).

Sections 40 to 43 read the draft's -120 plant in twenty records of the
candidate at ``T/800`` that differ in one thing alone: the index shift of the
plant's stream, realization ``r`` starting ``r * REALIZATION_STRIDE`` holds
into it. The pooled level met the draft's count and bandwidth, and the record
left the independence of the twenty spectra at +10 kHz unverified. This reads
what decides it.

* ``records``: the twenty collected records, attached from the fleet's four
  pools, through the estimator's own demodulation (``noise.phase_segments``):
  the complex coefficient of the row's segment at +10 kHz, whose squared
  magnitude is the record's spectrum, and at six bins of the segment four
  bins apart, further than the squared Hann window's spectrum reaches. The row's
  level is recomputed from the segment (``noise._read_spectrum``) and is the
  table's.
* ``stream``: the same window of the plant's own sequence, read as the
  estimator reads a record: the held sequence (``noise.held_sample``, the
  engine's) mixed at the record's carrier, through the decimator's four poles
  and its decimation, the first 22 samples dropped and the next 152 the
  segment. A carrier's phase at an offset is the quadrature half of its two
  sidebands there (:func:`quadrature_pair`), and the window's coefficient is
  that of the pair, with the two sidebands' beside it (:func:`sidebands`).
  For the twenty windows at their records' carriers and starts and six more to
  the stream's reach at the same stride (``r01`` to ``r26``), for ``PACKED``
  disjoint windows over the reach (``p000`` to ``p159``), for the window of
  realization 1 moved ``OVERLAP`` holds on (``overlap``, a negative control:
  two windows that share 47/48 of their length), and for the first stream at
  the twenty shifts (``s01`` to ``s20``, the other control: a stream whose
  lines stand about as far apart as the row's bin, section 27).

``pair_correlation`` pools ``Z_i conj(Z_j)`` over every pair of windows and
every frequency, each frequency by its own mean power. Under independence
its real and imaginary parts each scatter with the standard deviation
``1 / sqrt(2 * pairs * frequencies)``; the 95 % contour of the two is
``CHI2_95 * sqrt(0.5 / (pairs * frequencies))`` in magnitude.
``power_statistics`` reads the scatter of the single-bin powers and their
lag-1 correlation in the order of the shifts: two-degree-of-freedom spectra
of independent windows scatter with a coefficient of variation of one, and
``cv_interval`` is that null's central 95 %, from ``DRAW`` seeded draws
(``lag_interval`` the lag's). ``agreement`` is the coherence of two paired
lists of coefficients, and ``two_sidebands`` fits a record's coefficients on
the two sidebands of its windows.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/shifted_windows.py records [--workers N]
    ... shifted_windows.py stream [--workers N]
    ... shifted_windows.py summary

``records`` writes ``shifted-windows-records-20261226.csv`` and ``stream``
``shifted-windows-stream-20261226.csv``, each once: a table that exists is
not rewritten. ``summary`` reads both.
"""

from __future__ import annotations

import argparse
import cmath
import csv
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import draft_plant as draft  # noqa: E402
import settled_records as base  # noqa: E402
from harness import dut, noise  # noqa: E402

BUILD = draft.BUILD
RECORD = HERE / "shifted-windows-records-20261226.csv"
STREAM = HERE / "shifted-windows-stream-20261226.csv"
LEVEL = 0.5 * dut.NOMINAL.vdd
# The export of a phase record at ``T/800`` (``seeded_pair.deck``): its step, the cycles it holds and the mixer's
# decimation at the extractor's own settings (section 43): 400 exported samples a block, 480 blocks a sample.
PER_CYCLE, CYCLES = draft.FINE_STEPS, base.PHASE_CYCLES
DISCARD, SEGMENT = 22, 152
# The segment's bins read beside the row's offset, four apart: a white segment's coefficients at two bins covary by
# the squared Hann window's spectrum, which reaches two bins and no further, so each bin's are an independent
# spectrum's. Bin 15 is left out: the row's offset stands 0.2 bins from it.
BINS = (7, 11, 19, 23, 27, 31)
FREQUENCIES = 1 + len(BINS)
# The stream table. The plant's stream is dense, and the engine's sine counts turns in 32 bits: a record may read
# it to the index 1,349,303,771 (:func:`noise.check_held_reach`), which holds 26 windows a ``REALIZATION_STRIDE``
# apart: the twenty and six more (``STRIDE_WINDOWS``). ``PACKED`` disjoint windows cover the reach back to back,
# a window's length apart, for the pairwise correlation of any two windows of the stream (``p000`` to ``p159``).
STRIDE_WINDOWS = 26
PACKED = 160
PACK = 6_000_000
OVERLAP = 100_000
SPARSE = 0
NOMINAL_CARRIER = 1.0 / dut.FIXTURES["N"].t_cycle
# The magnitude outside which a standard two-dimensional normal lies in 5 % of the cases: sqrt of chi-square(2) at 0.95.
CHI2_95 = math.sqrt(5.991464547107979)
DRAW, SEED = 100_000, 20261226
COEFFICIENTS = ("offset", *(f"b{bin:02d}" for bin in BINS))
FIELDS = (*(f"{name}_{part}" for name in COEFFICIENTS for part in ("re", "im")),)
SIDEBANDS = (*(f"{name}_{side}_{part}" for name in COEFFICIENTS for side in ("up", "lo") for part in ("re", "im")),)
RECORD_FIELDS = ("unit", "realization", "pool", "carrier_hz", "first_s", "last_s", "samples", "fs_hz", "spectra",
                 "enbw_hz", "l_dbc_hz", "offset_dbc_hz", *FIELDS)
STREAM_FIELDS = ("window", "realization", "shift", "stream", "carrier_hz", "first_hold", "offset_dbc_hz", *FIELDS, *SIDEBANDS)


def frequencies(fs: float) -> list[float]:
    """The row's offset and the segment's bins on the decimated rate ``fs``."""
    return [noise.OFFSET, *(bin_ * fs / SEGMENT for bin_ in BINS)]


def coefficients(segments: list[list[float]], fs: float) -> list[complex]:
    """The coefficients of the first segment at :func:`frequencies`."""
    window = noise._hann(len(segments[0]))
    return [noise.segment_coefficient(segments[0], window, fs, f) for f in frequencies(fs)]


def sidebands(segment: list[complex], fs: float) -> list[tuple[complex, complex]]:
    """For each frequency, the coefficients of a complex segment at ``+f`` (the
    upper sideband's content) and at ``-f``, conjugated (the lower sideband's,
    as it enters the pair)."""
    window = noise._hann(len(segment))
    return [(noise.segment_coefficient(segment, window, fs, f), noise.segment_coefficient(segment, window, fs, -f).conjugate())
            for f in frequencies(fs)]


def quadrature_pair(upper: complex, lower: complex) -> complex:
    """The quadrature half of a pair of sidebands: what modulates the phase of a
    carrier that carries them, where their mean modulates its amplitude. The
    lower sideband enters conjugated (:func:`sidebands`)."""
    return upper - lower


def pool_of(unit: str) -> str:
    return draft.fine_job_of(unit)


def record_task(unit: str) -> tuple[str, str, str]:
    """A unit of the fine campaign with the pool it ran in and its collected ``jit.txt``; refused when the pool is not
    attached or its sealed report does not hold the unit."""
    job = draft.fine_job_of(unit)
    path = BUILD / job / "run" / unit / "jit.txt"
    if not path.is_file():
        raise SystemExit(f"{unit}: no collected record under {path}; attach {job} first")
    return unit, job, str(path)


def record_row(task: tuple[str, str, str]) -> dict:
    """One collected record through the estimator's demodulation: its carrier, grid and spectrum, and the complex
    coefficients of the row's segment at the row's offset and the bins. The phase is the estimator's own, in the
    frame of the record's first rising edge."""
    unit, job, path = task
    t, (clock,) = noise.parse_wrdata(path)
    record = noise.phase_segments(t, clock, LEVEL)
    if record["spectra"] != 1 or not 0 < noise.OFFSET < 0.5 * record["fs_hz"]:
        raise SystemExit(f"{unit}: {record['spectra']} segment(s) of {record['fs_hz']:.1f} Hz, not one phase record")
    fs = record["fs_hz"]
    _, level = noise._read_spectrum(record, noise.OFFSET)
    found = coefficients(record["segments"], fs)
    # The offset's level from the coefficient alone, before the two filter responses the estimator divides back out.
    psd = 2.0 * abs(found[0]) ** 2 / (fs * sum(w * w for w in noise._hann(SEGMENT)))
    row = {"unit": unit, "realization": int(unit[-2:]), "pool": job, "carrier_hz": f"{record['carrier_hz']:.3f}",
           "first_s": f"{t[0]:.9e}", "last_s": f"{t[-1]:.9e}", "samples": len(t), "fs_hz": f"{fs:.3f}",
           "spectra": record["spectra"], "enbw_hz": f"{record['enbw_hz']:.3f}", "l_dbc_hz": f"{level:.4f}",
           "offset_dbc_hz": f"{10.0 * math.log10(psd / 2.0):.2f}"}
    for name, z in zip(COEFFICIENTS, found):
        row.update({f"{name}_re": f"{z.real:.9e}", f"{name}_im": f"{z.imag:.9e}"})
    return row


def stream_task(window: str, realization: int | None, shift: int, stream: int, carrier: float, t0: float,
                dt: float) -> tuple:
    return window, realization, shift, stream, carrier, t0, dt


def held(n: int, terms: tuple, dense: bool) -> float:
    """Sample ``n`` of a held stream of :data:`noise.HELD_HASH` terms, as
    :func:`noise.held_sample` gives it, unrolled for the loop of :func:`stream_row`:
    the dense streams through the engine's own sine (:func:`noise.engine_sine`
    without ``fused``), the first four through the exact one."""
    total, tau = 0.0, math.tau
    if dense:
        for c, m in terms:
            x = n * c
            turns = int(x / tau)
            if abs(turns) >= noise.ENGINE_TURNS:
                raise ValueError(f"sin({x!r}) is beyond the engine's turn count")
            x = math.sin(x - turns * tau) * m
            total += x - math.floor(x)
    else:
        for c, m in terms:
            x = math.sin(n * c) * m
            total += x - math.floor(x)
    return noise.HELD_SCALE * (total - noise.HELD_TERMS / 2.0)


def stream_row(task: tuple) -> dict:
    """One window of a held stream read as the estimator reads a record whose export starts at ``t0`` on the step
    ``dt``: the sequence mixed at ``carrier``, through the decimator's four poles (:data:`noise.FD_FILTER` at the
    decimated rate) on the sequence's own grid, decimated a sample every ``stride`` holds from the hold of ``t0``,
    the first ``DISCARD`` samples dropped and the next ``SEGMENT`` the segment, its mean removed as the phase's
    detrending removes the frequency's. The mixer's phase is the absolute time's, the stream's own frame."""
    window, realization, shift, stream, carrier, t0, dt = task
    nt = draft.FINE_HOLD
    blocks = max(1, round(0.5 / (carrier * dt)))
    fb = 1.0 / (blocks * dt)
    dec = max(1, round(fb / (10.0 * noise.OFFSET)))
    fs = fb / dec
    stride = dec * blocks * dt / nt
    if abs(stride - round(stride)) > 1e-6:
        raise SystemExit(f"{window}: {stride} holds a decimated sample is not an integer")
    stride = round(stride)
    first, count = math.floor(t0 / nt), (DISCARD + SEGMENT) * stride
    noise.check_held_reach(nt, stream, shift, (first + count) * nt)
    alpha = math.exp(-2.0 * math.pi * noise.FD_FILTER * fs * nt)
    beta = 1.0 - alpha
    turn = cmath.exp(-2j * math.pi * carrier * nt)
    phasor = cmath.exp(-2j * math.pi * carrier * first * nt)
    terms = noise.HELD_HASH[stream * noise.HELD_TERMS:(stream + 1) * noise.HELD_TERMS]
    dense = stream >= noise.DENSE_STREAMS
    s0 = s1 = s2 = s3 = 0j
    out: list[complex] = []
    for h in range(first, first + count):
        value = held(h + shift, terms, dense) * phasor
        phasor *= turn
        s0 = alpha * s0 + beta * value
        s1 = alpha * s1 + beta * s0
        s2 = alpha * s2 + beta * s1
        s3 = alpha * s3 + beta * s2
        if (h + 1 - first) % stride == 0:
            out.append(s3)
    segment = out[DISCARD:]
    mean = sum(segment) / SEGMENT
    pairs = sidebands([z - mean for z in segment], fs)
    psd = 2.0 * abs(pairs[0][0]) ** 2 / (fs * sum(w * w for w in noise._hann(SEGMENT)))
    row = {"window": window, "realization": realization, "shift": shift, "stream": stream,
           "carrier_hz": f"{carrier:.3f}", "first_hold": first, "offset_dbc_hz": f"{10.0 * math.log10(psd):.2f}"}
    for name, (upper, lower) in zip(COEFFICIENTS, pairs):
        z = quadrature_pair(upper, lower)
        row.update({f"{name}_re": f"{z.real:.9e}", f"{name}_im": f"{z.imag:.9e}",
                    f"{name}_up_re": f"{upper.real:.9e}", f"{name}_up_im": f"{upper.imag:.9e}",
                    f"{name}_lo_re": f"{lower.real:.9e}", f"{name}_lo_im": f"{lower.imag:.9e}"})
    return row


def read(path: Path, fields: tuple[str, ...]) -> dict[str, dict]:
    with path.open(newline="") as handle:
        return {row[fields[0]]: row for row in csv.DictReader(handle)}


def column(rows: dict[str, dict], order: tuple[str, ...], name: str, side: str = "") -> list[complex]:
    """The coefficients of ``name`` for ``order`` from a table: the record's
    coefficient or the stream's quadrature pair, or with ``side`` one of the
    stream's sidebands (``up`` or ``lo``)."""
    key = f"{name}_{side}" if side else name
    return [complex(float(rows[w][f"{key}_re"]), float(rows[w][f"{key}_im"])) for w in order]


def pair_correlation(columns: list[list[complex]]) -> dict:
    """The pairwise cross-correlation of ``columns``: one list of complex coefficients per frequency, each over the
    same windows in one order. Every pair's ``Z_i conj(Z_j)`` is summed over the pairs and the frequencies, each
    frequency by its own mean power. Under independence of the windows the sum's real and imaginary parts each have
    the standard deviation ``sd``; ``bound`` is the magnitude outside which they lie in 5 % of the cases."""
    if not columns:
        raise ValueError("pair_correlation needs at least one frequency")
    n, k = len(columns[0]), len(columns)
    if n < 2 or any(len(column) != n for column in columns):
        raise ValueError("pair_correlation needs two or more windows and one coefficient a window a frequency")
    re = im = 0.0
    for col in columns:
        power = sum(abs(z) ** 2 for z in col) / n
        if not power > 0.0:
            raise ValueError("pair_correlation needs a window set with power at every frequency")
        for i in range(n):
            for j in range(i + 1, n):
                product = col[i] * col[j].conjugate() / power
                re += product.real
                im += product.imag
    pairs = n * (n - 1) // 2
    re, im = re / (pairs * k), im / (pairs * k)
    sd = math.sqrt(0.5 / (pairs * k))
    return {"windows": n, "frequencies": k, "pairs": pairs, "re": re, "im": im, "magnitude": math.hypot(re, im),
            "sd": sd, "bound": CHI2_95 * sd, "independent": math.hypot(re, im) <= CHI2_95 * sd}


def power_statistics(powers: list[float]) -> dict:
    """The mean, the standard deviation and the coefficient of variation of single-bin powers, and the lag-1
    correlation of the list in its order (its last value less the first)."""
    n = len(powers)
    mean = sum(powers) / n
    sd = math.sqrt(sum((p - mean) ** 2 for p in powers) / (n - 1))
    lag = sum((a - mean) * (b - mean) for a, b in zip(powers, powers[1:])) / sum((p - mean) ** 2 for p in powers)
    return {"mean": mean, "sd": sd, "cv": sd / mean, "lag1": lag}


def cv_interval(n: int, draws: int = DRAW, seed: int = SEED) -> tuple[float, float]:
    """The central 95 % of the coefficient of variation of ``n`` independent exponential variates, from ``draws``
    seeded draws: the null of ``power_statistics`` for two-degree-of-freedom spectra of independent windows."""
    generator = random.Random(seed)
    cv = []
    for _ in range(draws):
        values = [generator.expovariate(1.0) for _ in range(n)]
        mean = sum(values) / n
        cv.append(math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1)) / mean)
    cv.sort()
    return cv[int(0.025 * draws)], cv[int(0.975 * draws)]


def lag_interval(n: int, draws: int = DRAW, seed: int = SEED) -> tuple[float, float]:
    """The central 95 % of the lag-1 correlation of ``n`` independent exponential variates in list order."""
    generator = random.Random(seed)
    lag = []
    for _ in range(draws):
        values = [generator.expovariate(1.0) for _ in range(n)]
        mean = sum(values) / n
        lag.append(sum((a - mean) * (b - mean) for a, b in zip(values, values[1:]))
                   / sum((p - mean) ** 2 for p in values))
    lag.sort()
    return lag[int(0.025 * draws)], lag[int(0.975 * draws)]


def agreement(found: list[complex], expected: list[complex]) -> dict:
    """The coherence of two paired lists of coefficients: the magnitude of their complex correlation, and the mean
    and the circular standard deviation of the phase of ``found * conj(expected)``. One complex factor carries one
    list to the other when the coherence is near one and the phases keep together."""
    if len(found) != len(expected) or not found:
        raise ValueError("agreement needs two paired lists of coefficients")
    cross = sum(f * e.conjugate() for f, e in zip(found, expected))
    power = math.sqrt(sum(abs(f) ** 2 for f in found) * sum(abs(e) ** 2 for e in expected))
    if not power > 0.0:
        raise ValueError("agreement needs power in both lists")
    phases = [cmath.phase(f * e.conjugate()) for f, e in zip(found, expected)]
    mean = cmath.phase(sum(cmath.exp(1j * p) for p in phases))
    circular = math.sqrt(-2.0 * math.log(abs(sum(cmath.exp(1j * p) for p in phases)) / len(phases)))
    return {"coherence": abs(cross) / power, "phase": math.degrees(mean), "circular_sd": math.degrees(circular)}


def two_sidebands(found: list[complex], upper: list[complex], lower: list[complex]) -> dict:
    """The least-squares fit of ``found`` on the two sideband coefficients of
    its windows, ``found ~ a * upper + b * lower``, and the coherence of the
    fit with ``found``. ``a`` and ``b`` are the fit's; ``ratio`` is ``|b / a|``.
    A carrier's phase at one offset is the quadrature half of its sidebands
    there, so a record's coefficient is one combination of the two with weights
    of one magnitude. The normal equations pair ``conj(a_i) a_j`` with
    ``conj(a_i) y``; section 44's fit paired the first with ``y conj(a_i)``,
    a system of two conjugations that is not the least-squares one (section 45)."""
    n = len(found)
    if n < 2 or len(upper) != n or len(lower) != n:
        raise ValueError("two_sidebands needs two or more paired windows")
    gram = [[sum(c[i].conjugate() * d[i] for i in range(n)) for d in (upper, lower)] for c in (upper, lower)]
    right = [sum(found[i] * c[i].conjugate() for i in range(n)) for c in (upper, lower)]
    matrix = [row + [value] for row, value in zip(gram, right)]
    for col in range(2):
        pivot = max(range(col, 2), key=lambda r: abs(matrix[r][col]))
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        for r in range(2):
            if r != col:
                factor = matrix[r][col] / matrix[col][col]
                matrix[r] = [x - factor * y for x, y in zip(matrix[r], matrix[col])]
    a, b = (matrix[k][2] / matrix[k][k] for k in range(2))
    fit = [a * u + b * low for u, low in zip(upper, lower)]
    return {"a": a, "b": b, "ratio": abs(b / a), "coherence": agreement(found, fit)["coherence"]}


def records() -> dict[str, dict]:
    return read(RECORD, RECORD_FIELDS)


def stream() -> dict[str, dict]:
    return read(STREAM, STREAM_FIELDS)


TWENTY = tuple(draft.fine_unit(r) for r in draft.FINE_REALIZATIONS)
REAL = tuple(f"r{r:02d}" for r in draft.FINE_REALIZATIONS)
STRIDE = tuple(f"r{r:02d}" for r in range(1, STRIDE_WINDOWS + 1))
LATTICE = tuple(f"p{k:03d}" for k in range(PACKED))


def record_start(unit: str) -> float:
    """The time of the first exported sample of a collected record: the first time of its ``jit.txt``."""
    with (BUILD / draft.fine_job_of(unit) / "run" / unit / "jit.txt").open() as handle:
        return float(handle.readline().split()[0])


def record_start(unit: str) -> float:
    """The time of the first exported sample of a collected record: the first time of its ``jit.txt``."""
    with (BUILD / draft.fine_job_of(unit) / "run" / unit / "jit.txt").open() as handle:
        return float(handle.readline().split()[0])


def stream_tasks() -> list[tuple]:
    """The windows of the stream table: the twenty at their records' carriers (the fine table's) and first
    exported times and six more at the stride, ``PACKED`` disjoint windows over the stream's reach, the overlap
    and the twenty of the first stream."""
    stride, dt = noise.REALIZATION_STRIDE, dut.FIXTURES["N"].t_cycle / PER_CYCLE
    t0 = (round(base.T_PHASE_S / dt) - CYCLES * PER_CYCLE) * dt
    table = base.recorded(draft.FINE_RECORD)
    tasks = [stream_task(f"r{r:02d}", r, r * stride, draft.plant.STREAM, float(table[unit]["carrier_hz"]), record_start(unit), dt)
             for r, unit in enumerate(TWENTY, 1)]
    tasks += [stream_task(f"r{r:02d}", r, r * stride, draft.plant.STREAM, NOMINAL_CARRIER, t0, dt)
              for r in range(draft.FINE_REALIZATIONS.stop, STRIDE_WINDOWS + 1)]
    tasks += [stream_task(name, None, k * PACK, draft.plant.STREAM, NOMINAL_CARRIER, t0, dt) for k, name in enumerate(LATTICE)]
    tasks.append(stream_task("overlap", 1, stride + OVERLAP, draft.plant.STREAM, float(table[TWENTY[0]]["carrier_hz"]),
                             record_start(TWENTY[0]), dt))
    tasks += [stream_task(f"s{r:02d}", r, r * stride, SPARSE, NOMINAL_CARRIER, t0, dt) for r in draft.FINE_REALIZATIONS]
    return tasks


def lag_correlations(columns: list[list[complex]], lags: tuple[int, ...]) -> dict[int, dict]:
    """The pairwise cross-correlation of windows ``lag`` apart in the order of ``columns`` (:func:`pair_correlation`
    over those pairs alone), by lag."""
    out = {}
    for lag in lags:
        re = im = 0.0
        for col in columns:
            power = sum(abs(z) ** 2 for z in col) / len(col)
            for i in range(len(col) - lag):
                product = col[i] * col[i + lag].conjugate() / power
                re += product.real
                im += product.imag
        pairs = len(columns[0]) - lag
        re, im = re / (pairs * len(columns)), im / (pairs * len(columns))
        sd = math.sqrt(0.5 / (pairs * len(columns)))
        out[lag] = {"re": re, "im": im, "magnitude": math.hypot(re, im), "sd": sd, "bound": CHI2_95 * sd}
    return out


def group(table: dict[str, dict], order: tuple[str, ...]) -> list[list[complex]]:
    return [column(table, order, name) for name in COEFFICIENTS]


def show(name: str, columns: list[list[complex]]) -> dict:
    """Print a window set's correlations and power scatter; return the correlations at every frequency."""
    one, every = pair_correlation(columns[:1]), pair_correlation(columns)
    stats = power_statistics([abs(z) ** 2 for z in columns[0]])
    print(f"{name}: {one['windows']} windows, {one['pairs']} pairs")
    print(f"  at the offset: R = {one['re']:+.4f} {one['im']:+.4f}i, |R| = {one['magnitude']:.4f}, bound {one['bound']:.4f}: "
          f"{'independent' if one['independent'] else 'NOT independent'}")
    print(f"  at {every['frequencies']} frequencies: R = {every['re']:+.4f} {every['im']:+.4f}i, |R| = {every['magnitude']:.4f}, "
          f"bound {every['bound']:.4f}: {'independent' if every['independent'] else 'NOT independent'}")
    print(f"  single-bin powers at the offset: CV {stats['cv']:.3f}, lag-1 {stats['lag1']:+.3f}")
    return {"offset": one, "every": every, "powers": stats}


def summary() -> None:
    table, tables = records(), stream()
    fs = float(table[TWENTY[0]]["fs_hz"])
    print(f"the twenty records at +{noise.OFFSET / 1e3:g} kHz and the bins {', '.join(f'{f / 1e3:.2f}' for f in frequencies(fs)[1:])} kHz")
    levels = {unit: float(row["l_dbc_hz"]) for unit, row in table.items()}
    pooled = noise.phase_ensemble([{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(table[u]["enbw_hz"]),
                                    "spectra": int(table[u]["spectra"]), **{key: float(table[u][key]) for key in ("enbw_hz", "carrier_hz")},
                                    "s_phi": 2.0 * 10.0 ** (levels[u] / 10.0)} for u in TWENTY])
    low, high = cv_interval(len(TWENTY))
    lag_low, lag_high = lag_interval(len(TWENTY))
    print(f"  pooled L = {pooled['l_dbc_hz']:.2f} dBc/Hz from {pooled['spectra']} spectra, {pooled['enbw_hz']:.1f} Hz ENBW, "
          f"{pooled['l_dbc_hz'] - noise.L_LIMIT:+.2f} dB over the limit")
    found = show("the twenty records", group(table, TWENTY))
    print(f"  the null of independent two-degree-of-freedom spectra: CV {low:.2f} to {high:.2f}, lag-1 {lag_low:+.2f} to {lag_high:+.2f}")
    stride = show("the stream's windows a stride apart", group(tables, STRIDE))
    print("  by lag in the stride: " + ", ".join(f"{lag}: |R| {c['magnitude']:.4f} (bound {c['bound']:.4f})"
                                                   for lag, c in lag_correlations(group(tables, STRIDE), (1, 2, 3, 5, 10)).items()))
    packed = show("the stream's disjoint windows over its reach", group(tables, LATTICE))
    print("  by lag in the lattice: " + ", ".join(f"{lag}: |R| {c['magnitude']:.4f} (bound {c['bound']:.4f})"
                                                   for lag, c in lag_correlations(group(tables, LATTICE), (1, 2, 10, 50)).items()))
    sparse = show("the first stream at the twenty shifts", group(tables, tuple(f"s{r:02d}" for r in draft.FINE_REALIZATIONS)))
    # The pooled level of a window set against the sequence's own: a held unit-variance white sequence has the
    # two-sided PSD NT, which is what the mixer leaves at one sideband, through the decimator's four poles, and the
    # periodogram's factor two doubles it (the complex baseband has no negative-frequency half). The quadrature pair
    # carries both sidebands, twice that.
    window = noise._hann(SEGMENT)
    alpha = math.exp(-2.0 * math.pi * noise.FD_FILTER * fs * draft.FINE_HOLD)
    for name, order in (("stride", STRIDE), ("lattice", LATTICE)):
        rows = [tables[w] for w in order]
        for frequency, tag in zip(frequencies(fs), COEFFICIENTS):
            upper = [complex(float(r[f"{tag}_up_re"]), float(r[f"{tag}_up_im"])) for r in rows]
            pair = [complex(float(r[f"{tag}_re"]), float(r[f"{tag}_im"])) for r in rows]
            scale = len(upper) * fs * sum(w * w for w in window)
            response = abs((1.0 - alpha) / (1.0 - alpha * cmath.exp(-2j * math.pi * frequency * draft.FINE_HOLD))) ** (2 * noise.POLES)
            own = 10.0 * math.log10(2.0 * draft.FINE_HOLD * response)
            print(f"  {name}: {len(order)} windows pool to {10.0 * math.log10(sum(2.0 * abs(z) ** 2 for z in upper) / scale):.2f} dB in the upper "
                  f"sideband at {frequency / 1e3:.2f} kHz, the sequence's own {own:.2f} dB; the pair "
                  f"{10.0 * math.log10(sum(2.0 * abs(z) ** 2 for z in pair) / scale):.2f} dB, two sidebands {own + 10.0 * math.log10(2.0):.2f} dB")
    every = [agreement(column(tables, ("r01",), n), column(tables, ("overlap",), n))["coherence"] for n in COEFFICIENTS]
    print(f"realization 1's window and the same moved {OVERLAP:,} holds on: coherence {every[0]:.4f} at the offset, "
          f"{min(every[1:]):.4f} to {max(every[1:]):.4f} at the bins")
    for n in COEFFICIENTS:
        got = agreement(column(table, TWENTY, n), column(tables, REAL, n))
        fit = two_sidebands(column(table, TWENTY, n), column(tables, REAL, n, "up"), column(tables, REAL, n, "lo"))
        print(f"the records against the stream at {n}: coherence {got['coherence']:.4f}, phase {got['phase']:+.1f} +- "
              f"{got['circular_sd']:.1f} degrees; against its two sidebands, |b / a| = {fit['ratio']:.3f}, coherence {fit['coherence']:.4f}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("records", "stream"):
        commands.add_parser(name).add_argument("--workers", type=int, default=2)
    commands.add_parser("summary")
    args = parser.parse_args()
    if args.command == "records":
        if RECORD.is_file():
            raise SystemExit(f"{RECORD.name} exists and is not rewritten")
        base.table(record_row, [record_task(unit) for unit in TWENTY], RECORD_FIELDS, args.workers)
    elif args.command == "stream":
        if STREAM.is_file():
            raise SystemExit(f"{STREAM.name} exists and is not rewritten")
        base.table(stream_row, stream_tasks(), STREAM_FIELDS, args.workers)
    else:
        summary()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
