#!/usr/bin/env python3
"""The draft's planted control on the candidate at the row's length (README
section 39).

The draft plants ``S_phi = 2e-12 rad^2/Hz``, -120 dBc/Hz at +10 kHz, and asks
that the flow read it and that the row reject it. On an ideal clock that was
shown in sections 8, 13 and 25. On the candidate, section 33 read it in four
jitter records of one segment each: the mean of the two edges of CLK_OUT
stood -0.08 +- 2.27 dB from the plant's own samples in three of the four and
-3.51 +- 2.27 in the fourth. One segment of one record has 3.7 independent
bins from 7 to 20 kHz, and the +-1.5 dB of section 13 cannot be judged on
it. This is the same control over the length of a phase record
(:data:`settled_records.T_PHASE_S`, 41,880 cycles): four segments of the edge
spectrum and the one segment of 993 Hz ENBW that the row's own estimator
reads, in five windows.

* ``draft-400-a``, ``draft-400-b``: realizations 1 to 5 of the -120 plant
  alone in the candidate (with the crystal's own source, 81 dB under it) and
  the candidate with no source at all, at ``T/400``, ``trtol`` 1/16, the
  dense streams and 400 exported samples per period: the setting of the
  planted units of sections 32 and 33 and of the row's ``T/400`` records.
  Two pools of three.

Every deck is read three ways: by the row's estimator (``noise.phase_row``,
one spectrum of 986.8 Hz ENBW at +10 kHz), by the edge spectra at four
offsets (phase and pulse width across up to four segments and rising edge
alone from the first segment) and, from ``edges``, over the bands of
section 33 by all four segments (:func:`plant_noise.edge_row`). A planted
record is compared with the nominal plant, the closed form at the record's own
motional current, and, as sections 32 and 33 compared it, with the plant's own
baseband samples. The row's estimator reads the baseband samples as an ideal
clock on the record's grid (:func:`planted_clock`, :func:`planted_row`).
``plant_noise.planted_reading`` reads the first segment at four offsets
and ``plant_noise.edge_row`` reads all four segments over the bands.

Those baseband samples are the plant's *level* in the window and not its
window: the phase of the clock follows the quadrature half of the plant's
sidebands about the carrier, whose fine structure is the sequence's content
at the carrier and not at baseband. ``sidebands`` shows it: at every third
bin of a record from 5 to 40 kHz, the squared cosine of the angle between the
record's coefficient and each of the two (:data:`SIDEBANDS`).

The commands are those of ``settled_records.py``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/draft_plant.py compose [job ...]
    ... draft_plant.py read <job> <job-id> [--workers N]
    ... draft_plant.py summary

and two more run on this host:

    ... draft_plant.py edges [workers]
    ... draft_plant.py sidebands [workers]

``edges`` writes ``draft-plant-edges-20261224.csv``, the two-edge rows of
every collected record (:func:`plant_noise.edge_row`, four segments of a phase
record); ``sidebands`` writes ``draft-plant-sidebands-20261224.csv``.

``fine`` is the same control at the step the row's records are to be made at
(README section 40): the -120 plant alone in the candidate at ``T/800``, over
the row's length and with 800 exported samples per period, in twenty
realizations, ``draft-800-a`` to ``draft-800-d``. The twenty spectra meet the
count and ENBW requirements. The planted source uses shifted windows of one
stream. Independence of the spectra at +10 kHz remains unverified. Each
record gives the row estimator's level, the closed form at the record's own
motional current (section 39) and the limit comparison. ``fine edges``
writes the bands of every sequence over the four segments of every record to
``draft-plant-800-edges-20261225.csv``. Sections 40 to 43 record the twenty:
the last seven from the two pools the fleet ran at last and two units read on a
host, which ``fine held`` then holds to the fleet's exports of their decks.

The two tables carry every record of the campaign as it is read, and
``fine summary`` pools them all: section 40 read six (``FINE_READ``), section
41 the next, on a host, and section 42 a pool the fleet admitted at last
(``FINE_REST`` is every realization outside section 40's six, those the fleet
still refuses among them). A row is appended once a record is read, and never
twice for one unit. A record read on a host is held to the fleet's export of
the same deck when its pool runs: ``fine held <job>`` compares the digests of
every archived member of the named pool with its attached run. Use
``fine held <unit>`` to compare a single archived probe with its local run.
The command exits with status 1 for missing or differing results, or if
the table has no rows for the pool or probe.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/draft_plant.py fine compose [job ...]
    ... draft_plant.py fine read <job> <job-id> [--workers N]
    ... draft_plant.py fine summary
    ... draft_plant.py fine edges [workers]
    ... draft_plant.py fine held <job>
"""

from __future__ import annotations

import cmath
import csv
import json
import math
import sys
from pathlib import Path
from statistics import fmean, stdev
from typing import Callable

import dense_steps as dense
import edge_steps as edges
import plant_noise as plant
import settled_records as base
from harness import dut, noise

BUILD = dense.BUILD.with_name("draft")
RECORD = base.HERE / "draft-plant-20261224.csv"
EDGE = base.HERE / "draft-plant-edges-20261224.csv"
STEPS = plant.STEPS
HOLD = base.HOLD_S[STEPS]
LEVEL = -120.0
REALIZATIONS = range(1, 6)
POOLS = {"draft-400-a": tuple(range(1, 4)), "draft-400-b": (4, 5, None)}
DET_UNIT = "phase_plant_det"
ROW = ("row_dbc_hz", "baseband_dbc_hz", "row_minus_baseband_db", "nominal_dbc_hz", "row_minus_nominal_db", "limit_rejects")
FIELDS = (*plant.FIELDS, *ROW)
# The bins of a record the two coefficients of its fundamental are compared
# at: every third bin from the ninth, 5.2 to 39.5 kHz, and the squared cosine
# above which two coefficients are called collinear. For two independent
# coefficients of two degrees of freedom that cosine is uniform, and stands
# above it in 29.5 % of the bins.
SIDEBANDS = base.HERE / "draft-plant-sidebands-20261224.csv"
FIRST_BIN, LAST_BIN, BIN_STRIDE = 9, 70, 3
COHERENT = 0.8
SIDE_FIELDS = ("unit", "bins", "baseband_above", "passband_above", "fm_hz", "baseband_cos2", "passband_cos2", "passband_phase_deg")


def phase_unit(realization: int) -> str:
    return f"phase_plant_m120_r{realization:02d}"


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 26's
    phase deck at ``T/400``, ``trtol`` 1/16 and the dense streams, over the
    length of a phase record, with the crystal's own source and the plant at
    ``LEVEL`` or with no source at all."""
    recorded = base.unit_options()
    quiet = dict(recorded["phase_t200_det"], steps=STEPS, hold=HOLD, solver={"trtol": dense.TRTOL})
    units = {DET_UNIT: dict(quiet)}
    for r in REALIZATIONS:
        shift = r * noise.REALIZATION_STRIDE
        units[phase_unit(r)] = dict(quiet, sources="crystal", shift=shift, dense=True,
                                    plant=noise.Plant(plant.series_psd(LEVEL), plant.STREAM, shift))
    return units


JOBS = {job: tuple(DET_UNIT if r is None else phase_unit(r) for r in members) for job, members in POOLS.items()}
PLANTED = tuple(phase_unit(r) for r in REALIZATIONS)


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


def plant_of(unit_id: str) -> noise.Plant | None:
    return unit_options()[unit_id].get("plant")


def reading(task: tuple[str, dict, float]) -> dict:
    """:func:`settled_records.reading`, which for a ``phase_`` unit is the
    row's estimator on the record, then the edge spectrum of its first segment
    and the rising edge alone (:func:`plant_noise.reading`), and for a planted
    record what the plant alone should read: over that first segment as
    ``plant_noise.planted_reading`` gives it, and over the row's own window
    through the row's own estimator (:func:`planted_row`; the baseband
    samples, the plant's level in another realization). The row's level less
    each of the two and less the nominal plant, and whether the row's limit
    rejects the level."""
    name, unit, level = task
    row = base.reading(task)
    if unit["status"] != "pass":
        return row
    record = unit["directory"] / "jit.txt"
    near = edges.near_carrier(record)
    row.update(near_segments=near["segments"], near_carrier_hz=near["carrier_hz"], **{key: near[key] for key in plant.NEAR})
    rising = base.grid_edges(record, 0.5 * dut.NOMINAL.vdd)
    row.update({f"rising_{offset / 1e3:.0f}k_dbc_hz": f"{plant.edge_spectrum(rising, offset):.2f}" for offset in edges.OFFSETS_HZ})
    source = plant_of(name)
    if source is None:
        return row
    i_peak = math.sqrt(2.0) * float(row["irms_ma"]) * 1e-3
    carrier = float(near["carrier_hz"])
    expected, nominal = plant.planted_reading(source, HOLD, rising, carrier, i_peak), plant.nominal_level(source, i_peak)
    row.update({f"planted_{offset / 1e3:.0f}k_dbc_hz": f"{expected[offset]:.2f}" for offset in edges.OFFSETS_HZ})
    row.update({f"nominal_{offset / 1e3:.0f}k_dbc_hz": f"{nominal[offset]:.2f}" for offset in edges.OFFSETS_HZ})
    t, _ = noise.parse_wrdata(record)
    baseband = planted_row(t, source, float(row["carrier_hz"]), i_peak, level)
    read = float(row["l_dbc_hz"])
    row.update(row_dbc_hz=f"{read:.2f}", baseband_dbc_hz=f"{baseband:.2f}", row_minus_baseband_db=f"{read - baseband:+.2f}",
               nominal_dbc_hz=f"{nominal[noise.OFFSET]:.2f}", row_minus_nominal_db=f"{read - nominal[noise.OFFSET]:+.2f}",
               limit_rejects=noise.check_phase_noise(read, True, enabled=True) == "fail")
    return row


CAMPAIGN = base.Campaign(BUILD, JOBS, deck, FIELDS, tuple(POOLS), reading)


# The same plant at the step of the row's records: ``T/800`` halves the step
# and the hold of ``T/400`` and doubles the export, and the draft's twenty
# spectra are one record each, in four pools.
FINE_STEPS = 800
FINE_HOLD = base.HOLD_S[FINE_STEPS]
FINE_REALIZATIONS = range(1, noise.MIN_SPECTRA + 1)
FINE_POOL = 5
FINE_POOLS = {f"draft-800-{letter}": tuple(range(1 + i * FINE_POOL, 1 + (i + 1) * FINE_POOL))
              for i, letter in enumerate("abcd"[:len(FINE_REALIZATIONS) // FINE_POOL])}
# A realization without a pool would never be submitted.
assert [r for members in FINE_POOLS.values() for r in members] == list(FINE_REALIZATIONS)
FINE_RECORD = base.HERE / "draft-plant-800-20261225.csv"
FINE_EDGE = base.HERE / "draft-plant-800-edges-20261225.csv"
FINE_ROW = (*(f"nominal_{offset / 1e3:.0f}k_dbc_hz" for offset in edges.OFFSETS_HZ), "nominal_dbc_hz", "row_minus_nominal_db", "limit_rejects")
# ``plant.FIELDS`` without the plant's baseband samples through the first segment.
FINE_FIELDS = (*plant.FIELDS[:len(plant.FIELDS) - len(plant.PLANTED)], *FINE_ROW)


def fine_unit(realization: int) -> str:
    return f"phase_plant{FINE_STEPS}_m120_r{realization:02d}"


def fine_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of the twenty units by id: section
    26's phase deck at ``T/800``, ``trtol`` 1/16 and the dense streams, over
    the length of a phase record, with the crystal's own source and the plant
    at ``LEVEL``."""
    recorded = base.unit_options()
    planted = dict(recorded["phase_t200_det"], steps=FINE_STEPS, hold=FINE_HOLD, solver={"trtol": dense.TRTOL},
                   sources="crystal", dense=True)
    units = {}
    for r in FINE_REALIZATIONS:
        shift = r * noise.REALIZATION_STRIDE
        units[fine_unit(r)] = dict(planted, shift=shift, plant=noise.Plant(plant.series_psd(LEVEL), plant.STREAM, shift))
    return units


FINE_JOBS = {job: tuple(fine_unit(r) for r in members) for job, members in FINE_POOLS.items()}
FINE_PLANTED = tuple(fine_unit(r) for r in FINE_REALIZATIONS)
# The realizations section 40 read: realization 1 on its host and the five of
# ``draft-800-c`` on the fleet, while the other three pools were refused the
# fleet's capacity. The rest are every realization outside those six: those
# sections 41 and 42 read since, on a host or from a pool the fleet admitted
# at last, and those it still refuses.
FINE_READ = (1, 11, 12, 13, 14, 15)
FINE_REST = tuple(r for r in FINE_REALIZATIONS if r not in FINE_READ)


def fine_deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**fine_options()[unit_id])


def fine_plant_of(unit_id: str) -> noise.Plant | None:
    return fine_options()[unit_id].get("plant")


def fine_reading(task: tuple[str, dict, float]) -> dict:
    """:func:`settled_records.reading` (the row's estimator on the record),
    phase and pulse-width spectra averaged over up to four segments, and
    the rising-edge spectrum from the first segment. Compare the row's level
    with the closed form at the record's own motional current and check it
    against the row's limit. The plant's baseband samples describe another
    realization (section 39)."""
    name, unit, level = task
    row = base.reading(task)
    if unit["status"] != "pass":
        return row
    record = unit["directory"] / "jit.txt"
    near = edges.near_carrier(record)
    row.update(near_segments=near["segments"], near_carrier_hz=near["carrier_hz"], **{key: near[key] for key in plant.NEAR})
    rising = base.grid_edges(record, 0.5 * dut.NOMINAL.vdd)
    row.update({f"rising_{offset / 1e3:.0f}k_dbc_hz": f"{plant.edge_spectrum(rising, offset):.2f}" for offset in edges.OFFSETS_HZ})
    i_peak = math.sqrt(2.0) * float(row["irms_ma"]) * 1e-3
    nominal = plant.nominal_level(fine_plant_of(name), i_peak)
    row.update({f"nominal_{offset / 1e3:.0f}k_dbc_hz": f"{nominal[offset]:.2f}" for offset in edges.OFFSETS_HZ})
    read = float(row["l_dbc_hz"])
    row.update(nominal_dbc_hz=f"{nominal[noise.OFFSET]:.2f}", row_minus_nominal_db=f"{read - nominal[noise.OFFSET]:+.2f}",
               limit_rejects=noise.check_phase_noise(read, True, enabled=True) == "fail")
    return row


FINE_CAMPAIGN = base.Campaign(BUILD, FINE_JOBS, fine_deck, FINE_FIELDS, tuple(FINE_POOLS), fine_reading)


def planted_clock(t: list[float], source: noise.Plant, carrier: float, i_peak: float, level: float,
                  nt: float = HOLD, amplitude: float = 1.0) -> list[float]:
    """An ideal clock on the grid ``t`` that carries the plant's own sequence:
    a sine of ``amplitude`` about ``level`` whose rising crossings are the
    ideal edges shifted by the plant (``plant_noise.planted_times``), the
    frequency noise of the closed form integrated from the first sample."""
    first, values = plant.samples(source, nt, t[0], t[-1])
    hz = noise.trnoise_na(source.psd, nt) / (2.0 * math.sqrt(2.0) * math.pi * dut.FIXTURES["N"].l_m * i_peak)
    reached = [0.0]
    for value in values:
        reached.append(reached[-1] + value * hz * nt)
    last = len(values) - 1
    turns = 2.0 * math.pi * carrier
    out = []
    for tk in t:
        k = min(last, math.floor(tk / nt) - first)
        cycles = reached[k] + values[k] * hz * (tk - (first + k) * nt)
        out.append(level + amplitude * math.sin(turns * (tk + cycles / carrier)))
    return out


def planted_row(t: list[float], source: noise.Plant, carrier: float, i_peak: float, level: float,
                offset: float = noise.OFFSET) -> float:
    """What the row's estimator (:func:`noise.phase_noise`) reads of the plant
    alone on the grid ``t``, in dBc/Hz at ``offset``."""
    return noise.phase_noise(t, planted_clock(t, source, carrier, i_peak, level), level, offset)["l_dbc_hz"]


def coefficient(values: list[float], window: list[float], fs: float, frequency: float) -> complex:
    """The discrete Fourier coefficient of ``values`` at ``frequency``:
    what :func:`noise._segment_psd` takes the squared magnitude of."""
    rot = cmath.exp(-2j * math.pi * frequency / fs)
    phasor, acc = 1 + 0j, 0j
    for value, weight in zip(values, window):
        acc += value * weight * phasor
        phasor *= rot
    return acc


def cosine(found: complex, expected: complex) -> float:
    """The squared cosine of the angle between two coefficients: one for
    two that are collinear, and for two independent coefficients of two
    degrees of freedom uniform from zero to one."""
    if abs(found) == 0.0 or abs(expected) == 0.0:
        return 0.0
    return (found.real * expected.real + found.imag * expected.imag) ** 2 / (abs(found) ** 2 * abs(expected) ** 2)


def chance(level: float = COHERENT) -> float:
    """The share of the bins in which two independent coefficients stand
    above ``level`` by chance."""
    return 2.0 * math.acos(math.sqrt(level)) / math.pi


def sidebands(samples: list[float], window: list[float], nt: float, carrier: float, offset: float) -> tuple[complex, complex]:
    """The plant's coefficients at the two sidebands ``carrier +- offset``
    of a record: the discrete Fourier coefficients (:func:`coefficient`) of
    its samples, each held ``nt`` and windowed as the record's edges are, at
    the two frequencies, in V s."""
    upper, lower = cmath.exp(-2j * math.pi * (carrier + offset) * nt), cmath.exp(-2j * math.pi * (carrier - offset) * nt)
    phasors, acc = (1 + 0j, 1 + 0j), [0j, 0j]
    for value, weight in zip(samples, window):
        product = value * weight
        acc[0] += product * phasors[0]
        acc[1] += product * phasors[1]
        phasors = (phasors[0] * upper, phasors[1] * lower)
    return acc[0] * nt, acc[1] * nt


def quadrature(upper: complex, lower: complex) -> complex:
    """The quadrature half of a pair of sidebands: what drives the
    frequency, where their mean drives the amplitude."""
    return -(upper - lower.conjugate()) / (2j)


def frequency_shift(upper: complex, lower: complex, carrier: float, offset: float, i_peak: float,
                   fixture: dut.Fixture = dut.FIXTURES["N"]) -> complex:
    """The coefficient at ``offset`` of the clock's time shift that a pair
    of the plant's sidebands about ``carrier`` gives: the quadrature half as
    frequency noise of the closed form (``plant_noise.planted_times``),
    integrated to phase, as a shift of the edges."""
    per_volt = 1.0 / (2.0 * math.sqrt(2.0) * math.pi * fixture.l_m * i_peak)
    return -per_volt * quadrature(upper, lower) / (1j * 2.0 * math.pi * offset * 2.0 * math.pi * carrier)


def sideband_row(task: tuple[str, Path, noise.Plant, float]) -> dict:
    """The fundamental of one collected planted record against the plant
    in both of its forms: at every third bin (:data:`FIRST_BIN` to
    ``LAST_BIN``) the squared cosine between the record's coefficient and the
    coefficient of its baseband samples integrated as ``plant_noise.planted_times``
    integrates them (``baseband``), and between the record's and the shift its
    sidebands about the carrier give (:func:`frequency_shift`; ``passband``),
    with the phase of their ratio in degrees where the two are collinear."""
    name, record, source, irms_a = task
    half = 0.5 * dut.NOMINAL.vdd
    rising, falling = (base.grid_edges(record, half, rising=r) for r in (True, False))
    pairs = list(zip(rising, falling[falling[0] < rising[0]:]))
    period = (pairs[-1][0] - pairs[0][0]) / (len(pairs) - 1)
    carrier, window = 1.0 / period, noise._hann(len(pairs))
    fundamental = noise._detrend([(a + b) / 2.0 for a, b in pairs])
    first, last = math.floor(pairs[0][0] / HOLD), math.floor(pairs[-1][0] / HOLD) + 1
    samples = [noise.held_sample(k + source.shift, source.stream) for k in range(first, last)]
    sown_window = noise._hann(len(samples))
    baseband = noise._detrend(plant.planted_times(source, HOLD, rising[0], rising, carrier, math.sqrt(2.0) * irms_a))
    frequencies, cos_base, cos_pass, phases = [], [], [], []
    for k in range(FIRST_BIN, LAST_BIN, BIN_STRIDE):
        offset = k * carrier / len(pairs)
        found = coefficient(fundamental, window, carrier, offset)
        expected = frequency_shift(*sidebands(samples, sown_window, HOLD, carrier, offset), carrier, offset,
                                   math.sqrt(2.0) * irms_a)
        frequencies.append(offset)
        cos_base.append(cosine(found, coefficient(baseband, window, carrier, offset)))
        cos_pass.append(cosine(found, expected))
        phases.append(math.degrees(cmath.phase(found / expected)) if cos_pass[-1] >= COHERENT else math.nan)
    return {"unit": name, "bins": len(frequencies), "baseband_above": sum(c >= COHERENT for c in cos_base),
            "passband_above": sum(c >= COHERENT for c in cos_pass),
            "fm_hz": " ".join(f"{f:.1f}" for f in frequencies), "baseband_cos2": " ".join(f"{c:.3f}" for c in cos_base),
            "passband_cos2": " ".join(f"{c:.3f}" for c in cos_pass),
            "passband_phase_deg": " ".join("nan" if math.isnan(p) else f"{p:+.1f}" for p in phases)}


def sideband_tasks() -> list[tuple]:
    """Every collected planted record with its measured motional current."""
    recorded = base.recorded(RECORD)
    return [(unit, path, plant_of(unit), 1e-3 * float(recorded[unit]["irms_ma"]))
            for unit in PLANTED if unit in recorded and recorded[unit]["status"] == "pass"
            and (path := BUILD / job_of(unit) / "run" / unit / "jit.txt").is_file()]


def sideband_table(path: Path = SIDEBANDS) -> None:
    """The two comparisons of every record, pooled against the chance share."""
    if not path.is_file():
        return
    rows = base.recorded(path)
    base_bins = sum(int(row["baseband_above"]) for row in rows.values())
    pass_bins = sum(int(row["passband_above"]) for row in rows.values())
    bins = sum(int(row["bins"]) for row in rows.values())
    print(f"the record's fundamental against the plant: {len(rows)} records, {bins} bins")
    for unit, row in rows.items():
        phases = [float(p) for p in row["passband_phase_deg"].split() if p != "nan"]
        print(f"  {unit}: baseband {row['baseband_above']} of {row['bins']} above {COHERENT}, passband {row['passband_above']} of "
              f"{row['bins']}; passband phase where collinear {min(phases):+.1f} to {max(phases):+.1f} degrees")
    print(f"  pooled: baseband {base_bins} of {bins} ({100 * base_bins / bins:.0f} %), passband {pass_bins} of {bins} "
          f"({100 * pass_bins / bins:.0f} %); two independent coefficients {100 * chance():.1f} %")


def job_of(unit_id: str) -> str:
    """The pool a unit runs in."""
    return next(job for job, members in JOBS.items() if unit_id in members)


def fine_job_of(unit_id: str) -> str:
    """The pool a unit of the fine campaign runs in."""
    return next(job for job, members in FINE_JOBS.items() if unit_id in members)


def edge_row(task: tuple[str, Path, noise.Plant | None, float, str], hold: float = plant.HOLD, steps: int | None = None) -> dict:
    """:func:`plant_noise.edge_row` at the hold of the plant's own samples
    and at the deck's maximum step (``None`` reads it from the unit's id),
    with the plant's level and the window of the unit's id."""
    name, record, source, irms_a, digest = task
    row = plant.edge_row(task, hold=hold, steps=steps)
    if source is not None:
        row.update(level_dbc_hz=f"{LEVEL:.0f}", realization=int(name[-2:]))
    return row


def edge_tasks(record: Path = RECORD, units: tuple[str, ...] = (), source_of: Callable[[str], noise.Plant | None] = plant_of,
               job_of: Callable[[str], str] = job_of) -> list[tuple]:
    """Every collected record of ``units`` (of every unit of section 39 when
    none are named) with the digest its table ``record`` carries: a unit's
    export from its pool's run, or from its probe on this host."""
    recorded = base.recorded(record)
    tasks = []
    for unit in units or unit_options():
        if unit not in recorded:
            continue
        for path in (BUILD / job_of(unit) / "run" / unit / "jit.txt", BUILD / "probe" / unit / "run" / unit / "jit.txt"):
            if path.is_file():
                tasks.append((unit, path, source_of(unit), 1e-3 * float(recorded[unit]["irms_ma"]), recorded[unit]["jit_sha256"]))
                break
    return tasks


def fine_edge_row(task: tuple[str, Path, noise.Plant | None, float, str]) -> dict:
    """:func:`edge_row` at ``T/800``."""
    return edge_row(task, FINE_HOLD, FINE_STEPS)


def fine_edge_tasks() -> list[tuple]:
    """Every collected record of the fine campaign with the digest its
    table carries."""
    return edge_tasks(FINE_RECORD, FINE_PLANTED, fine_plant_of, fine_job_of)


def mean_with_standard_error(values: list[float]) -> tuple[float, float]:
    """Arithmetic mean and sample standard error in the units of the inputs."""
    error = stdev(values) / math.sqrt(len(values)) if len(values) > 1 else 0.0
    return fmean(values), error


def pooled_level(levels: list[float]) -> tuple[float, float]:
    """Mean of the linear powers in dBc/Hz, with a first-order SEM in dB."""
    power, error = mean_with_standard_error([10.0 ** (level / 10.0) for level in levels])
    return 10.0 * math.log10(power), (10.0 / math.log(10.0)) * error / power


def row_table(rows: dict[str, dict], path: Path, planted: tuple[str, ...] = PLANTED, steps: int = STEPS) -> None:
    """The row's estimator on the planted records: each record's level, the
    nominal plant and, where the record carries it, the plant's own baseband
    window through the same estimator; the three pooled with the standard
    error of their mean; the mean of the per-record differences from each with
    its own; and whether the row's limit rejects every record."""
    found = [rows[u] for u in planted if u in rows and rows[u]["status"] == "pass"]
    if not found:
        return
    print(f"the row's estimator on the -120 plant at the row's length, T/{steps}: {len(found)} of {len(planted)} records, "
          f"{sum(r['limit_rejects'] == 'True' for r in found)} rejected by the limit of {noise.L_LIMIT:.0f} dBc/Hz")
    baseband = "baseband_dbc_hz" in found[0]
    for row in found:
        print(f"  {row['unit']}: L {row['l_dbc_hz']} dBc/Hz at {noise.OFFSET / 1e3:.0f} kHz from {row['spectra']} spectrum of "
              f"{float(row['enbw_hz']):.1f} Hz; nominal {row['nominal_dbc_hz']}"
              + (f", the baseband samples in its window {row['baseband_dbc_hz']}" if baseband else "")
              + f": read - nominal {row['row_minus_nominal_db']}"
              + (f", read - baseband {row['row_minus_baseband_db']}" if baseband else ""))
    ensemble = noise.phase_ensemble([{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(r["enbw_hz"]),
                                      "spectra": int(r["spectra"]),
                                      **{key: float(r[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")}} for r in found])
    # One spectrum a record; the error is first-order, as for every pooled level here, not the ensemble's upper side.
    _, error = pooled_level([10.0 * math.log10(float(r["s_phi"]) / 2.0) for r in found])
    print(f"  pooled: L = {ensemble['l_dbc_hz']:.2f} +- {error:.2f} dBc/Hz from {ensemble['spectra']} spectra, "
          f"carrier {ensemble['carrier_hz']:.1f} Hz")
    print(f"  L - limit = {ensemble['l_dbc_hz'] - noise.L_LIMIT:+.2f} dB, count and ENBW met: {ensemble['qualified']}, "
          f"independence at +{noise.OFFSET / 1e3:g} kHz unverified")
    for key in (("baseband_dbc_hz",) if baseband else ()) + ("nominal_dbc_hz",):
        mean, error = pooled_level([float(r[key]) for r in found])
        print(f"  pooled {key}: {mean:.2f} +- {error:.2f}")
    for key in (("row_minus_baseband_db",) if baseband else ()) + ("row_minus_nominal_db",):
        differences = [float(r[key]) for r in found]
        mean, error = mean_with_standard_error(differences)
        print(f"  {key}: {mean:+.2f} +- {error:.2f} (within {plant.TOLERANCE_DB}: {abs(mean) <= plant.TOLERANCE_DB})")


def near_table(rows: dict[str, dict], members: tuple[str, ...], name: str, planted: bool) -> None:
    """Pool each sequence in linear power at each offset. For a planted group,
    report its difference from the pooled nominal level and the arithmetic
    mean of the per-record differences in dB."""
    found = [rows[u] for u in members if u in rows and rows[u]["status"] == "pass"]
    if not found:
        return
    print(f"edge spectra, {name}, {len(found)} records; pooled levels in dBc/Hz with first-order standard errors")
    print(f"  phase and pulse width (duty): up to four {edges.OFFSET_PERIODS:,}-cycle segments averaged in power")
    print(f"  rising edge: first {edges.OFFSET_PERIODS:,}-cycle segment")
    for offset in edges.OFFSETS_HZ:
        tag = f"{offset / 1e3:.0f}k"
        nominal = [float(r[f"nominal_{tag}_dbc_hz"]) for r in found] if planted else []
        for key in ("phase", "rising", "duty"):
            levels = [float(r[f"{key}_{tag}_dbc_hz"]) for r in found]
            read, error = pooled_level(levels)
            line = f"  {key:12s} {offset / 1e3:7.0f} kHz  pooled {read:8.2f} +- {error:4.2f}"
            if nominal and key != "duty":
                pooled_nominal, _ = pooled_level(nominal)
                differences = [level - reference for level, reference in zip(levels, nominal)]
                mean, mean_error = mean_with_standard_error(differences)
                line += (f"  pooled nominal {pooled_nominal:8.2f}  pooled difference {read - pooled_nominal:+6.2f}"
                         f"  mean per-record difference {mean:+6.2f} +- {mean_error:4.2f}")
            print(line)


def nominal_band(source: noise.Plant, irms_a: float, period: float, band: tuple[str, float, float],
                 fixture: dut.Fixture = dut.FIXTURES["N"]) -> float:
    """The closed form of the plant over ``band``: the mean over the band's
    bins of a segment of ``period * PAD`` cycles (``plant_noise.bins_of``) of
    ``S / 2`` in dBc/Hz, at the motional RMS current ``irms_a`` of the record.
    What the record reads there is compared with this, and not with the
    baseband samples' own band (``band_planted``), which is one realization
    of the level."""
    spacing = 1.0 / (period * plant.PAD)
    bins = plant.bins_of(band, spacing)
    i_peak = math.sqrt(2.0) * irms_a
    return 10.0 * math.log10(sum(noise.planted_phase_psd(source.psd, k * spacing, fixture, i_peak) / 2.0
                                 for k in range(bins.start, bins.stop)) / (bins.stop - bins.start))


def band_rows(path: Path = EDGE, records: dict[str, dict] | None = None, planted: tuple[str, ...] = PLANTED,
              source_of: Callable[[str], noise.Plant | None] = plant_of, record: Path = RECORD) -> dict[str, dict]:
    """The band comparison of every collected record read back from the
    two-edge table: each sequence's level in every band, the plant's nominal
    band level of that record, their difference for each sequence, and for
    the candidate without a source the level alone."""
    table = base.recorded(path)
    rows = {name: base.recorded(record)[name] if records is None else records[name] for name in table}
    out = {}
    for unit, row in table.items():
        period = 1.0 / float(row["carrier_hz"])
        entry = {"segments": int(row["segments"])}
        for band in plant.BANDS:
            tag = band[0]
            for key in plant.SEQUENCES:
                entry[f"{key}_{tag}"] = float(row[f"band_{key}_{tag}_dbc_hz"])
                entry[f"se_{tag}"] = float(row[f"band_fundamental_{tag}_se_db"])
            if unit in planted:
                nominal = nominal_band(source_of(unit), 1e-3 * float(rows[unit]["irms_ma"]), period, band)
                entry[f"nominal_{tag}"] = nominal
                entry[f"baseband_{tag}"] = float(row[f"band_planted_{tag}_dbc_hz"])
                for key in plant.SEQUENCES:
                    entry[f"{key}_{tag}_minus_nominal"] = entry[f"{key}_{tag}"] - nominal
        out[unit] = entry
    return out


def band_table(path: Path = EDGE, planted: tuple[str, ...] = PLANTED, det: str | None = DET_UNIT,
              source_of: Callable[[str], noise.Plant | None] = plant_of, record: Path = RECORD) -> None:
    """The bands of section 33 over every collected record: each sequence's
    power mean with its first-order standard error in dB. For the planted
    records, also report the pooled nominal level and the arithmetic mean
    and standard error of the per-record fundamental residuals in dB.
    When available, show the candidate without a source and the power sum
    of its level and the plant."""
    if not path.is_file():
        return
    rows = band_rows(path, planted=planted, source_of=source_of, record=record)
    for name, members in (("the -120 plant", planted), ("no source", (det,) if det else ())):
        found = [rows[u] for u in members if u in rows]
        if not found:
            continue
        print(f"{name}, {len(found)} records, {sum(r['segments'] for r in found)} segments; "
              "pooled levels in dBc/Hz with first-order standard errors")
        for band in plant.BANDS:
            tag = band[0]
            print(f" {tag:>5}  " + "   ".join(
                f"{key} {mean:8.2f} +- {error:4.2f}" for key in plant.SEQUENCES
                for mean, error in (pooled_level([r[f"{key}_{tag}"] for r in found]),)))
            if name == "the -120 plant":
                nominal, _ = pooled_level([r[f"nominal_{tag}"] for r in found])
                differences = [r[f"fundamental_{tag}_minus_nominal"] for r in found]
                mean, error = mean_with_standard_error(differences)
                print(f"        pooled nominal {nominal:8.2f}   mean per-record difference (fundamental) {mean:+6.2f} +- {error:4.2f}"
                      f" (within {plant.TOLERANCE_DB}: {abs(mean) <= plant.TOLERANCE_DB})")
    if det and all(u in rows for u in (*planted, det)):
        print("the plant and the candidate without a source, added in power:")
        for band in plant.BANDS:
            tag = band[0]
            plant_level = rows[planted[0]][f"nominal_{tag}"]
            bare = rows[det][f"fundamental_{tag}"]
            together = plant.additive(plant_level, bare)
            mean = sum(r[f"fundamental_{tag}_minus_nominal"] for r in (rows[u] for u in planted if u in rows)) / len(planted)
            print(f" {tag:>5}  plant {plant_level:8.2f} + no source {bare:8.2f} = {together:8.2f}, +{together - plant_level:5.2f} dB over the plant; read {mean:+6.2f}")


def summary(path: Path = RECORD) -> None:
    """The row's estimator, edge spectra and band levels for the five planted
    records and the candidate without a source at the same resolution."""
    rows = base.recorded(path)
    row_table(rows, path)
    near_table(rows, PLANTED, "the -120 plant", True)
    near_table(rows, (DET_UNIT,), "no source", False)
    band_table()
    sideband_table()


def fine_probe(unit_id: str) -> None:
    """Run one unit of the fine campaign on this host through ``klt sim``'s
    local backend and print its row: a debug probe of one deck, composed and
    sealed as the fleet's units are. A seeded deck is deterministic, so the
    probe's export is the fleet's own for the same deck (section 20)."""
    out = BUILD / "probe" / unit_id
    path = out / "decks" / "batch.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (fine_deck(unit_id), base.LONG_UNIT_S)})
        path.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(path, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    found = noise.collected_units(report, out / "run", path.parent)
    base.table(fine_reading, [(unit_id, found[unit_id], 0.5 * dut.NOMINAL.vdd)], FINE_FIELDS, 1)


# What of a unit an attached pool's export is compared by with the row the
# table holds for it: the deck it ran and its two outputs.
HELD = ("deck", "jit", "ss")


def fine_held(name: str) -> list[tuple[str, bool]]:
    """Check the attached export of every archived member of the named pool
    or probe. Report missing units and check each present unit's deck and
    outputs against the archived SHA-256 prefixes."""
    if name in FINE_JOBS:
        members, out = FINE_JOBS[name], BUILD / name
    elif name in FINE_PLANTED:
        members, out = (name,), BUILD / "probe" / name
    else:
        raise SystemExit(f"{name}: neither a pool nor a unit of the fine campaign")
    run = out / "run"
    sealed = run / noise.KLT_SEALED_REPORT
    if not sealed.is_file():
        raise SystemExit(f"{name}: no attached run under {run}")

    table = {}
    with FINE_RECORD.open(newline="") as handle:
        for row in csv.DictReader(handle):
            unit_id = row["unit"]
            if unit_id in table:
                raise SystemExit(f"{FINE_RECORD.name}: duplicate archived unit {unit_id}")
            table[unit_id] = row
    expected = [unit_id for unit_id in members if unit_id in table]
    if not expected:
        raise SystemExit(f"{name}: none of its units is in the table")

    units = noise.collected_units(json.loads(sealed.read_text()), run, out / "decks")
    held = []
    for unit_id in expected:
        unit = units.get(unit_id)
        if unit is None:
            print(f"{unit_id}: missing from the attached run", flush=True)
            held.append((unit_id, False))
            continue
        row = table[unit_id]
        found = {
            "deck": (unit.get("deck_sha256") or "")[:16],
            "jit": unit["files"].get("jit.txt", "")[:16],
            "ss": unit["files"].get("ss.txt", "")[:16],
        }
        same = unit["status"] == "pass" and all(found[key] and row[f"{key}_sha256"] == found[key] for key in HELD)
        held.append((unit_id, same))
        print(f"{unit_id}: {'held to' if same else 'differs from'} the table's row, {unit['status']} in the run; "
              + " ".join(f"{key} {row[f'{key}_sha256']} {found[key] or '-'}" for key in HELD), flush=True)
    return held


def fine_summary(path: Path = FINE_RECORD) -> None:
    """The row's estimator and the edge spectra of collected ``T/800`` records.
    Include the band levels from ``fine edges`` over their four segments."""
    rows = base.recorded(path)
    row_table(rows, path, FINE_PLANTED, FINE_STEPS)
    near_table(rows, FINE_PLANTED, "the -120 plant", True)
    band_table(FINE_EDGE, FINE_PLANTED, None, fine_plant_of, FINE_RECORD)


def main() -> int:
    if sys.argv[1:2] == ["fine"]:
        sys.argv.pop(1)
        if sys.argv[1:2] == ["edges"]:
            base.table(fine_edge_row, fine_edge_tasks(), plant.EDGE_FIELDS, int(sys.argv[2]) if len(sys.argv) > 2 else 2)
        elif len(sys.argv) == 3 and sys.argv[1] == "held":
            held = fine_held(sys.argv[2])
            return 0 if held and all(same for _, same in held) else 1
        elif len(sys.argv) == 3 and sys.argv[1] == "probe" and sys.argv[2] in FINE_PLANTED:
            fine_probe(sys.argv[2])
        else:
            base.main(FINE_CAMPAIGN, fine_summary, __doc__)
    elif sys.argv[1:2] == ["edges"]:
        base.table(edge_row, edge_tasks(), plant.EDGE_FIELDS, int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    elif sys.argv[1:2] == ["sidebands"]:
        base.table(sideband_row, sideband_tasks(), SIDE_FIELDS, int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    else:
        base.main(CAMPAIGN, summary, __doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
