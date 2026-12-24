#!/usr/bin/env python3
"""Compose and read the solver search of README section 35: the candidate
without a source at other settings of the solver.

Section 34 found the deck's own reading at +10 kHz large and not one number:
the source-free ``T/400`` deck read -134.54 dBc/Hz from 7 to 20 kHz in one
window of its run and -147.86 in the next, where section 31 computes
-151.4 dBc/Hz for the candidate. What moves that reading was untried: the
solver's tolerances, its method and the step. Every unit here is section 34's
``dnone_t400`` (``settled_records.py``'s ``series_t400_det`` at ``trtol``
1/16) with one setting of the solver changed and nothing else, so that its
record stands beside that one at the same seed, export grid and length:

* ``base``: the deck of section 34 again, as the reference of this host,
  and ``base-800``: the same at ``T/800``, with the hold and the export of
  section 28's ``T/800`` decks.
* ``reltol``: the relative bound of every step at a tenth of the engine's
  default (``reltol`` 1e-4 for 1e-3), at ``T/400`` and at ``T/800``, and at
  a hundredth (``reltol`` 1e-5) at ``T/400``.
* ``gear``: Gear's method of order 2 for the trapezoidal rule.
* ``traponly``: the trapezoidal rule without its switch to Gear.
* ``trtol``: ``trtol`` at a quarter of the reference's (1/64).
* ``*-later``: ``reltol`` and ``base-800`` over the window after the jitter
  record's, as section 34's ``lnone_t400`` is of the reference at ``T/400``.
* Section 36 (``LATER_UNITS``): the tightest ``T/400`` deck in its second
  window, the ``T/800`` deck at ``reltol`` 1e-5, and the ``T/800`` decks at
  ``reltol`` 1e-4 in a second window and at the default in a third
  (:data:`WINDOWS`: a later window is the same deck enabled for that many
  enabled intervals).
* Section 37 (``SECTION_37``): the ``T/800`` reference in its fourth, fifth and
  sixth windows, and the reference and the ``T/800`` deck at ``reltol`` 1e-4
  started from section 23's seed instead of section 26's (:data:`SEEDED`:
  ``noise.settled_seed`` without the factor ``base.SEED_FACTOR``), the
  reference in its first two windows, to ask whether the reference's rising
  reading follows its operating point's drift or its run.

Each job holds one unit and runs on the host that composed the decks:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/solver_search.py local <job>
    ... solver_search.py record [workers] > solver-search-20261224.csv
    ... solver_search.py edges [workers] > solver-edges-20261224.csv
    ... solver_search.py spectra > solver-spectra-20261224.csv
    ... solver_search.py collect [workers]
    ... solver_search.py table [unit ...]
    ... solver_search.py cost
    ... solver_search.py points
    ... solver_search.py red [unit ...]
    ... solver_search.py summary

``record`` writes the settling row of every sealed run as one table;
``edges`` writes the two edges of every collected record over the bands of
section 33, as ``amplitude_control.py edges`` does. ``spectra`` writes the
periodogram of the same four sequences from the carrier to 200 kHz at every
bin, and ``summary`` reads each record's lowest band two ways: as its level
and as its strongest lines over what is left of the band when they are taken
out, to tell a deck whose reading is a few lines from one whose reading is a
floor. ``collect`` appends the rows of the sealed runs the settling table
does not hold yet to the three tables. ``table`` prints a record as the row
of the record's table. ``cost`` is what an every-source phase record costs at
every setting, from the points its source-free deck takes and the time per
point of the every-source ``T/400`` phase records of section 28. ``points``
prints what each window of a deck takes, from the counts its runs end at,
and ``red`` the red content of a window from its committed periodogram.
"""

from __future__ import annotations

import csv
import io
import json
import math
import sys
from typing import Callable

import dense_steps as dense
import edge_steps as edges
import plant_noise as plant
import settled_records as base
from harness import noise

BUILD = dense.BUILD.with_name("solver")
RECORD = base.HERE / "solver-search-20261224.csv"
EDGE = base.HERE / "solver-edges-20261224.csv"
SPECTRUM = base.HERE / "solver-spectra-20261224.csv"
TRTOL = dense.TRTOL
# The deck SHA-256 prefix of section 34's ``dnone_t400``, the reference.
REFERENCES = {"sbase_t400": "3247b09ee60d390f"}
# (unit id, steps per cycle, the solver of the deck, the change from the reference)
SETTINGS = {
    "sbase_t400": (400, {"trtol": TRTOL}, "the reference: trtol 1/16"),
    "sreltol4_t400": (400, {"trtol": TRTOL, "reltol": 1e-4}, "reltol 1e-4"),
    "sgear_t400": (400, {"trtol": TRTOL, "method": "gear"}, "Gear's method"),
    "straponly_t400": (400, {"trtol": TRTOL, "method": "traponly"}, "the trapezoidal rule only"),
    "strtol64_t400": (400, {"trtol": TRTOL / 4.0}, "trtol 1/64"),
    "sbase_t800": (800, {"trtol": TRTOL}, "T/800, trtol 1/16"),
    "sreltol4_t800": (800, {"trtol": TRTOL, "reltol": 1e-4}, "T/800, reltol 1e-4"),
    "sreltol5_t400": (400, {"trtol": TRTOL, "reltol": 1e-5}, "reltol 1e-5"),
    "sreltol5_t800": (800, {"trtol": TRTOL, "reltol": 1e-5}, "T/800, reltol 1e-5"),
}
# The decks read over a later window of their run than the jitter record's:
# the same deck enabled for that many enabled intervals, as section 34's
# ``lnone_t400`` is of the reference at ``T/400``. The second window is the one
# after the jitter record's and the third the one after that; the windows of
# one deck are disjoint.
LATER_TIMES = 2.0
WINDOWS = {"sreltol4_t400_later": ("sreltol4_t400", 2), "sbase_t800_later": ("sbase_t800", 2),
           "sreltol5_t400_later": ("sreltol5_t400", 2), "sreltol4_t800_later": ("sreltol4_t800", 2),
           "sbase_t800_third": ("sbase_t800", 3), "sbase_t800_fourth": ("sbase_t800", 4),
           "sbase_t800_fifth": ("sbase_t800", 5), "sbase_t800_sixth": ("sbase_t800", 6)}
ORDINALS = {2: "the next window", 3: "the third window", 4: "the fourth window", 5: "the fifth window",
            6: "the sixth window"}
# The units of README section 36: the tightest ``T/400`` deck in its second
# window, the tightest ``T/800`` deck, the ``T/800`` deck at ``reltol`` 1e-4 in
# its second window and the ``T/800`` reference in its third.
LATER_UNITS = ("sreltol5_t400_later", "sreltol5_t800", "sreltol4_t800_later", "sbase_t800_third")
# The ``T/800`` reference and the ``T/800`` deck at ``reltol`` 1e-4 started from
# section 23's seed (``noise.settled_seed``, the settled peak current) instead
# of section 26's, which every other deck of the search starts from
# (``base.SEED_FACTOR`` times that): the same decks at another amplitude over
# their run (README section 37).
SEEDED = {"sseed_t800": (800, {"trtol": TRTOL}, "T/800, trtol 1/16, the settled seed"),
          "sseed4_t800": (800, {"trtol": TRTOL, "reltol": 1e-4}, "T/800, reltol 1e-4, the settled seed")}
SETTINGS.update(SEEDED)
WINDOWS["sseed_t800_later"] = ("sseed_t800", 2)
LATER = {unit: later for later, (unit, windows) in WINDOWS.items() if windows == 2}
# The units of README section 37: the reference's fourth, fifth and sixth
# windows, section 23's seed in the first two windows of the reference's deck
# and in the first window of the ``T/800`` deck at ``reltol`` 1e-4.
SECTION_37 = ("sbase_t800_fourth", "sbase_t800_fifth", "sbase_t800_sixth", "sseed_t800", "sseed_t800_later", "sseed4_t800")
# The recorded run of one window of a deck of section 35 on the host (s): a
# unit that runs more than one window of it runs that many.
RECORDED_S = {"sreltol5_t400": 1439.0, "sreltol4_t800": 1107.0, "sbase_t800": 888.0}
for _unit, (_steps, _solver, _change) in list(SETTINGS.items()):
    for _later, (_base, _windows) in WINDOWS.items():
        if _base == _unit:
            SETTINGS[_later] = (_steps, _solver, _change + ", " + ORDINALS[_windows])
JOBS = {unit: (unit,) for unit in SETTINGS}
# The offsets the spectra run to, and the strongest lines a band is read by.
SPECTRUM_HZ = 200e3
LINES = 3
JITTER_KEYS = ("unit", "settled", "period_change_ppm", "swing_v", "irms_ma", "raw_rms_ps", "filtered_rms_ps",
               "accepted", "rejected", "deck_sha256", "jit_sha256")
# The windows of the ``T/800`` reference that section 36 recorded, in order.
REFERENCE = ("sbase_t800", "sbase_t800_later", "sbase_t800_third")
# The decks of the search by the units that hold a window of each: a deck's
# own reading at 7 to 20 kHz is the power mean of what its windows read.
DECKS = {"T/400, reltol 1e-3": ("sbase_t400",), "T/400, reltol 1e-4": ("sreltol4_t400", "sreltol4_t400_later"),
         "T/400, reltol 1e-5": ("sreltol5_t400", "sreltol5_t400_later"),
         "T/800, reltol 1e-3": (*REFERENCE, "sbase_t800_fourth", "sbase_t800_fifth", "sbase_t800_sixth"),
         "T/800, reltol 1e-4": ("sreltol4_t800", "sreltol4_t800_later"), "T/800, reltol 1e-5": ("sreltol5_t800",),
         "T/800, reltol 1e-3, the settled seed": ("sseed_t800", "sseed_t800_later"),
         "T/800, reltol 1e-4, the settled seed": ("sseed4_t800",)}


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 26's
    deterministic deck at the unit's step with the solver of its setting, and
    a unit of :data:`WINDOWS` over a later window of its run. A deck of
    :data:`SEEDED` starts from section 23's seed."""
    recorded = base.unit_options()
    units = {unit: dict(recorded[f"series_t{steps}_det"], solver=solver) for unit, (steps, solver, _) in SETTINGS.items()}
    for unit in SEEDED:
        units[unit]["seed_a"] = noise.settled_seed()
    for unit, (own, windows) in WINDOWS.items():
        units[unit] = dict(units[own], t_en=windows * base.T_SERIES_S)
    return units


def windows(unit_id: str) -> int:
    """The window a unit's record is read in: the first, or the one its deck
    runs reach after the jitter record's."""
    return WINDOWS[unit_id][1] if unit_id in WINDOWS else 1


def seeded(unit_id: str) -> bool:
    """Whether a unit runs a deck of :data:`SEEDED`, over the window it is
    read in."""
    return unit_id in SEEDED or WINDOWS.get(unit_id, (None,))[0] in SEEDED


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


CAMPAIGN = base.Campaign(BUILD, JOBS, deck, (*base.FIELDS, "accepted", "rejected"), (), base.reading)


def change(unit_id: str) -> str:
    return SETTINGS[unit_id][2]


def steps(unit_id: str) -> int:
    return SETTINGS[unit_id][0]


def collected() -> list[tuple[str, object]]:
    """Every unit whose run is sealed, with the path of its record."""
    return [(unit, BUILD / unit / "run" / unit / "jit.txt") for unit in JOBS
            if (BUILD / unit / "run" / noise.KLT_SEALED_REPORT).is_file()]


def local_timeout(job: str) -> float:
    """The timeout of job ``job`` on the host: one fleet unit, or half again
    the recorded cost of the windows its deck runs where that is longer
    (:data:`RECORDED_S`)."""
    own = WINDOWS[job][0] if job in WINDOWS else job
    return max(base.UNIT_S, 1.5 * windows(job) * RECORDED_S.get(own, 0.0))


def local(job: str) -> None:
    """Run the deck of job ``job`` on this host through the ``local`` backend
    and seal its run (:func:`harness.noise.klt_sim`), as ``amplitude_control.local``
    does; ``record``, ``edges`` and ``spectra`` then find its record. The
    reference deck is held to the digest of section 34."""
    if job not in JOBS:
        raise ValueError(f"no job {job!r}; expected one of {sorted(JOBS)}")
    text = deck(job)
    if job in REFERENCES and noise.hashlib.sha256(text.encode()).hexdigest()[:16] != REFERENCES[job]:
        raise ValueError(f"{job}: the reference deck is not section 34's {REFERENCES[job]}")
    out = BUILD / job
    request = out / "decks" / "local.json"
    if not request.is_file():
        units = noise.compose(out / "decks", {job: (text, local_timeout(job))})
        request.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
    report = noise.klt_sim(request, out / "run", "--backend", "local")
    for unit in report.get("units", []):
        print(unit["id"], unit["status"], unit.get("duration_s"), json.dumps(unit.get("error") or {}), flush=True)


def sequences(record: object, digest: str) -> dict:
    """The four sequences of section 33 over the first segment of one record,
    held to the digest its table carries, and its period."""
    if noise._sha256(record)[:16] != digest:
        raise ValueError(f"{record} is not the recorded export {digest}")
    half = 0.5 * base.dut.NOMINAL.vdd
    rising, falling = (base.grid_edges(record, half, rising=r) for r in (True, False))
    pairs = list(zip(rising, falling[falling[0] < rising[0]:]))
    count = edges.OFFSET_PERIODS
    rise = [pair[0] for pair in pairs[:count]]
    fall = [pair[1] for pair in pairs[:count]]
    period = (rise[-1] - rise[0]) / (count - 1)
    return {"rising": rise, "falling": fall, "fundamental": [(a + b) / 2.0 for a, b in zip(rise, fall)],
            "duty": [(b - a) / 2.0 for a, b in zip(rise, fall)], "period": period}


def decibels(power: float, period: float) -> float:
    """``S / 2`` of a bin in dBc/Hz, as :func:`plant_noise.band_level` and
    :func:`plant_noise.line` print it."""
    return 10.0 * math.log10((2.0 * math.pi / period) ** 2 / 2.0 * power)


def edge_tasks() -> list[tuple]:
    """:func:`plant_noise.edge_tasks` for this search: every collected record
    with the digest its row carries."""
    recorded = base.recorded(RECORD) if RECORD.is_file() else {}
    return [(unit, path, None, 0.0, recorded[unit]["jit_sha256"]) for unit, path in collected() if unit in recorded]


def edge_row(task: tuple) -> dict:
    """:func:`plant_noise.edge_row` of a record of the search with its kind.
    ``plant_noise.steps_of`` reads the step from a ``_t<n>_`` in the unit's
    id, which a ``T/800`` unit of this search has no trailing part for, so
    the step and the beat are the setting's."""
    row = plant.edge_row(task)
    per_cycle = steps(task[0])
    row.update(kind="no source", level_dbc_hz="", realization="", steps=str(per_cycle),
               beat_hz=f"{per_cycle * abs(1.0 / base.dut.FIXTURES['N'].t_cycle - float(row['carrier_hz'])):.0f}")
    return row


def spectrum_row(task: tuple) -> dict:
    """The periodogram of the four sequences of one record from the carrier
    to ``SPECTRUM_HZ``: one row per bin, with the setting of the record."""
    unit, path, digest = task
    found = sequences(path, digest)
    period = found.pop("period")
    spacing = 1.0 / (period * plant.PAD)
    powers = {key: plant.band_powers(part, period)[1] for key, part in found.items()}
    return {"unit": unit, "change": change(unit), "steps": str(steps(unit)), "spacing_hz": f"{spacing:.2f}",
            "rows": [{"offset_hz": f"{k * spacing:.0f}", **{key: f"{decibels(values[k], period):.2f}" for key, values in powers.items()}}
                     for k in range(math.floor(SPECTRUM_HZ / spacing) + 1)]}


def spectrum_rows(task: tuple) -> list[dict]:
    row = spectrum_row(task)
    return [{key: value for key, value in row.items() if key != "rows"} | part for part in row["rows"]]


def spectra() -> None:
    """Write the periodograms of every collected record to stdout as CSV."""
    recorded = base.recorded(RECORD) if RECORD.is_file() else {}
    tasks = [(unit, path, recorded[unit]["jit_sha256"]) for unit, path in collected() if unit in recorded]
    if not tasks:
        raise SystemExit("no collected record has a row; run read first")
    fields = ("unit", "change", "steps", "spacing_hz", "offset_hz", *plant.SEQUENCES)
    writer = csv.DictWriter(sys.stdout, fields, lineterminator="\n")
    writer.writeheader()
    for task in tasks:
        writer.writerows(spectrum_rows(task))
        sys.stdout.flush()


def band_lines(task: tuple, band: tuple = plant.BANDS[0]) -> dict:
    """The lowest band of one record read two ways: its level as the record's
    table prints it, and its ``LINES`` strongest bins with the level of the
    band once they are taken out."""
    unit, path, digest = task
    found = sequences(path, digest)
    period = found.pop("period")
    spacing = 1.0 / (period * plant.PAD)
    out = {"unit": unit, "change": change(unit), "steps": steps(unit)}
    for key in plant.SEQUENCES:
        powers = plant.band_powers(found[key], period)[1]
        bins = plant.bins_of(band, spacing)
        level, _ = plant.band_level(powers, period, bins, edges.OFFSET_PERIODS, 1)
        inside = list(range(bins.start, bins.stop))
        top = sorted(inside, key=lambda k: powers[k], reverse=True)[:LINES]
        rest = [powers[k] for k in inside if k not in top]
        out[key] = {"dbc_hz": level, "bins": len(inside),
                    "lines": [(round(k * spacing), decibels(powers[k], period)) for k in top],
                    "share": sum(powers[k] for k in top) / sum(powers[k] for k in inside),
                    "rest_dbc_hz": decibels(sum(rest) / len(rest), period) if rest else float("nan")}
    return out


def record(workers: int = 2) -> None:
    """The rows of every sealed run as one table, in the order of the
    settings: what ``solver-search-20261224.csv`` holds."""
    tasks = []
    for unit, path in collected():
        report = json.loads((path.parent.parent / noise.KLT_SEALED_REPORT).read_text())
        units = noise.collected_units(report, path.parent.parent, BUILD / unit / "decks")
        tasks += [(name, found, 0.5 * base.dut.NOMINAL.vdd) for name, found in units.items()]
    base.table(CAMPAIGN.reading, tasks, CAMPAIGN.fields, workers)


def deck_rows() -> list[dict]:
    """The decks of :data:`DECKS` over the windows the record holds of each:
    the power mean of their reading at 7 to 20 kHz with the scatter of its
    windows in dB, and the raw wander of each window."""
    rows, table = base.recorded(RECORD), base.recorded(EDGE)
    out = []
    for name, units in DECKS.items():
        held = [unit for unit in units if unit in rows and unit in table]
        if not held:
            continue
        levels = [float(table[unit]["band_fundamental_7k_dbc_hz"]) for unit in held]
        mean, error = plant.power_mean(levels)
        out.append({"deck": name, "windows": len(held), "units": held, "mean_dbc_hz": mean, "scatter_db": error,
                    "levels_dbc_hz": levels, "raw_rms_ps": [float(rows[unit]["raw_rms_ps"]) for unit in held],
                    "settled": [rows[unit]["settled"] == "True" for unit in held]})
    return out


def deck_summary() -> None:
    """:func:`deck_rows` as one line per deck."""
    for row in deck_rows():
        print(f"{row['deck']}: {row['windows']} window(s), 7 to 20 kHz {row['mean_dbc_hz']:.2f} dBc/Hz in power "
              f"({row['scatter_db']:.2f} dB scatter); by window " + ", ".join(f"{x:.2f}" for x in row["levels_dbc_hz"])
              + "; raw wander " + ", ".join(f"{x:.4f}" for x in row["raw_rms_ps"]) + " ps; settled "
              + ", ".join(str(x) for x in row["settled"]))


def window_points(units: tuple[str, ...]) -> list[tuple[str, int, int]]:
    """The accepted and the rejected points each window of a deck's run takes,
    from the counts its runs end at: a window's run is the same deck enabled
    for that many intervals, so what a window takes is the difference of two
    consecutive runs' counts, and the first window's is its own run's."""
    rows = base.recorded(RECORD)
    out, taken = [], (0, 0)
    if [windows(unit) for unit in units] != list(range(1, len(units) + 1)):
        raise ValueError(f"not the consecutive windows of a run from its first: {units}")
    for unit in units:
        here = (int(rows[unit]["accepted"]), int(rows[unit]["rejected"]))
        out.append((unit, here[0] - taken[0], here[1] - taken[1]))
        taken = here
    return out


def points_table() -> None:
    """:func:`window_points` of every deck the record holds more than one
    window of, one line per window."""
    recorded = base.recorded(RECORD) if RECORD.is_file() else {}
    for held in ([unit for unit in units if unit in recorded] for units in DECKS.values()):
        if len(held) < 2:
            continue
        for unit, accepted, rejected in window_points(held):
            print(f"{unit:18s} window {windows(unit)}: {accepted / 1e6:6.3f} M accepted, {rejected / 1e6:5.3f} M rejected, "
                  f"{(accepted + rejected) / 1e6:6.3f} M points")


def captured_table(table: Callable[[], None]) -> list[str]:
    """The lines ``table`` writes to stdout, its header first."""
    out, buffer = sys.stdout, io.StringIO()
    sys.stdout = buffer
    try:
        table()
    finally:
        sys.stdout = out
    return buffer.getvalue().splitlines()


def appended(path: Path, lines: list[str]) -> None:
    """Add ``lines`` to the table at ``path``, its header once."""
    held = path.read_text().splitlines() if path.is_file() else []
    path.write_text("\n".join([*held, *(line for line in lines if line not in held[:1])]) + "\n")


def collect(workers: int = 2) -> None:
    """Add to the three tables of the record the rows of every sealed run the
    settling table does not hold yet: the search of section 35 was recorded
    before the windows of section 36 ran, and a row is written once. What was
    added is printed."""
    recorded = base.recorded(RECORD) if RECORD.is_file() else {}
    fresh = [(unit, path) for unit, path in collected() if unit not in recorded]
    if not fresh:
        raise SystemExit("nothing to collect: every sealed run has its row")
    tasks = []
    for unit, path in fresh:
        report = json.loads((path.parent.parent / noise.KLT_SEALED_REPORT).read_text())
        units = noise.collected_units(report, path.parent.parent, BUILD / unit / "decks")
        tasks += [(name, found, 0.5 * base.dut.NOMINAL.vdd) for name, found in units.items()]
    appended(RECORD, captured_table(lambda: base.table(CAMPAIGN.reading, tasks, CAMPAIGN.fields, workers)))
    rows = base.recorded(RECORD)
    held = [(unit, path) for unit, path in fresh if unit in rows]
    appended(EDGE, captured_table(lambda: base.table(
        edge_row, [(unit, path, None, 0.0, rows[unit]["jit_sha256"]) for unit, path in held], plant.EDGE_FIELDS, workers)))

    def spectra_of_fresh() -> None:
        writer = csv.DictWriter(sys.stdout, ("unit", "change", "steps", "spacing_hz", "offset_hz", *plant.SEQUENCES), lineterminator="\n")
        for unit, path in held:
            writer.writerows(spectrum_rows((unit, path, rows[unit]["jit_sha256"])))

    appended(SPECTRUM, captured_table(spectra_of_fresh))
    print("collected", *(unit for unit, _ in held))


# The every-source phase records of section 28 at ``T/400`` on the dense
# streams (``dense_steps.py``'s ``phase_dense_t400_r01`` to ``r08``): the time
# they took per point is what the row's deck costs on the fleet, and the deck
# of a phase record is the jitter record's with a longer enabled interval.
EVERY_SOURCE = dense.RECORD
PHASE_MS = 1e3 * (base.T_PHASE_S + 2 * base.dut.T_RAMP)
CEILING_S = noise.KLT_SIMLONG_JOB_S


def phase_costs() -> dict[str, tuple[float, float]]:
    """By unit: the points per millisecond its source-free deck takes and what
    an every-source phase record costs at its setting, the time per point of
    the eight ``T/400`` records of section 28 times those points over the
    length of a phase record. A ``WINDOWS`` unit is its own deck's; a deck of
    :data:`SEEDED` is not a setting and is left out."""
    every = [row for row in base.recorded(EVERY_SOURCE).values() if row["unit"].startswith("phase_dense_t400_")]
    if not every:
        raise SystemExit("no every-source phase record; dense_steps.py read first")
    points = lambda row: int(row["accepted"]) + int(row["rejected"])
    ms = 1e3 * (base.T_SERIES_S + 2 * base.dut.T_RAMP)
    per_point = sum(float(row["unit_s"]) / points(row) for row in every) / len(every)
    recorded = base.recorded(RECORD)
    return {unit: (points(recorded[unit]) / ms, per_point * points(recorded[unit]) / ms * PHASE_MS)
            for unit in SETTINGS if unit not in WINDOWS and unit not in SEEDED and unit in recorded}


def phase_cost() -> None:
    """:func:`phase_costs` as the record's cost table: the time per point of
    the eight ``T/400`` records of section 28 times the points a source-free
    deck of each setting takes per millisecond, over the length of a phase
    record, and its share of the fleet's ``simlong`` ceiling."""
    for unit, (per_ms, seconds) in phase_costs().items():
        print(f"{unit:16s} {change(unit):22s} T/{steps(unit)}: {per_ms / 1e6:5.2f} M points per ms, "
              f"an every-source phase record {seconds:6.0f} s ({seconds / CEILING_S:.2f} of the ceiling)")


TABLE_FIELDS = ("unit", "change", "window", "settled", "period_change_ppm", "swing_v", "raw_rms_ps", "band_7k", "rest",
                "band_20k", "band_60k", "unit_s", "deck_sha256", "jit_sha256")


def table_row(unit: str) -> dict:
    """One record as the table of sections 35 and 36 prints it: its setting,
    its window, its settling row, the mean of its two edges in the three
    lowest bands and the level of the lowest once its three strongest bins are
    taken out."""
    rows, table = base.recorded(RECORD), base.recorded(EDGE)
    row, edge = rows[unit], table[unit]
    cell = band_lines((unit, BUILD / unit / "run" / unit / "jit.txt", row["jit_sha256"]))["fundamental"]
    ppm = float(row["period_change_ppm"])
    return {"unit": unit, "change": change(unit), "window": str(windows(unit)), "settled": row["settled"],
            "period_change_ppm": f"\u2212{abs(ppm):.3f}" if ppm < 0.0 else f"+{ppm:.3f}", "swing_v": f"{float(row['swing_v']):.6f}",
            "raw_rms_ps": f"{float(row['raw_rms_ps']):.4f}", "band_7k": edge["band_fundamental_7k_dbc_hz"],
            "rest": f"{cell['rest_dbc_hz']:.2f}", "band_20k": edge["band_fundamental_20k_dbc_hz"],
            "band_60k": edge["band_fundamental_60k_dbc_hz"], "unit_s": f"{float(row['unit_s']):.0f}",
            "deck_sha256": row["deck_sha256"], "jit_sha256": row["jit_sha256"]}


def minus(value: float) -> str:
    """``value`` in the record's decimals with its sign as the minus sign the
    record prints."""
    return f"\u2212{abs(value):.2f}" if value < 0.0 else f"{value:.2f}"


def markdown(unit: str) -> str:
    """:func:`table_row` as the line of the record's table; the unit's record
    is read for its ``Rest`` cell, so the unit must have run on this host."""
    row = table_row(unit)
    values = [f"`{row['unit']}`", f"`{row['change']}`", row["window"], "yes" if row["settled"] == "True" else "**no**",
              row["period_change_ppm"], row["swing_v"], row["raw_rms_ps"],
              *(minus(float(row[key])) for key in ("band_7k", "rest", "band_20k", "band_60k")), row["unit_s"],
              f"`{row['deck_sha256']}` / `{row['jit_sha256']}`"]
    return "| " + " | ".join(values) + " |"


# The offset under which a record's red content is summed, and how many of the
# lowest band's bins the record quotes beside it (README section 37).
RED_HZ = 6e3
QUOTED_BINS = 4


def departure_ps(levels: list[float], spacing: float, carrier: float) -> float:
    """The RMS time in ps that bins of ``levels`` dBc/Hz, ``spacing`` Hz apart,
    hold of a clock of ``carrier`` Hz: the inverse of :func:`decibels`, whose
    ``S`` is one-sided, so ``S = 2 * 10^(L / 10) / (2 pi carrier)^2``."""
    variance = 2.0 * sum(10.0 ** (level / 10.0) for level in levels) * spacing
    return math.sqrt(variance) / (2.0 * math.pi * carrier) * 1e12


def red(unit: str) -> dict:
    """The red content of one recorded window, from the committed periodogram
    of the mean of its two edges: the RMS departure of the edge in ps of
    everything under ``RED_HZ``, the levels of the ``QUOTED_BINS`` lowest bins
    of the lowest band and the share of the band its three strongest bins
    hold, beside the band's recorded level."""
    with SPECTRUM.open(newline="") as handle:
        mine = [row for row in csv.DictReader(handle) if row["unit"] == unit]
    if not mine:
        raise SystemExit(f"no committed spectrum for {unit}; run collect first")
    spacing = float(mine[0]["spacing_hz"])
    level = lambda row: float(row["fundamental"].replace("\u2212", "-"))
    edge = base.recorded(EDGE)[unit]
    carrier = float(edge["carrier_hz"])
    bins = plant.bins_of(plant.BANDS[0], spacing)
    powers = [10.0 ** (level(mine[k]) / 10.0) for k in range(bins.start, bins.stop)]
    return {"unit": unit, "window": windows(unit), "wander_ps": departure_ps([level(row) for row in mine if float(row["offset_hz"]) < RED_HZ], spacing, carrier),
            "bins": [(round((bins.start + k) * spacing), level(mine[bins.start + k])) for k in range(QUOTED_BINS)],
            "band_dbc_hz": float(edge["band_fundamental_7k_dbc_hz"]),
            "share": sum(sorted(powers, reverse=True)[:LINES]) / sum(powers)}


def red_table(units: tuple[str, ...]) -> None:
    """:func:`red` of every unit as the rows of the record's table of red
    content."""
    rows = [red(unit) for unit in units]
    print("| Unit | Window | Departure under 6 kHz (ps) | " + " | ".join(f"Bin {hz} Hz" for hz, _ in rows[0]["bins"])
          + " | 7 to 20 kHz | Strongest three |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for unit, row in zip(units, rows):
        if [hz for hz, _ in row["bins"]] != [hz for hz, _ in rows[0]["bins"]]:
            raise SystemExit(f"{unit} has other bin offsets than {units[0]}")
        print(f"| `{unit}` | {row['window']} | {row['wander_ps']:.4f} | "
              + " | ".join(minus(value) for _, value in row["bins"])
              + f" | {minus(row['band_dbc_hz'])} | {100 * row['share']:.0f} % |")


def summary() -> None:
    """Every collected record: its settling, its step counts, the band levels
    of its four sequences, its lowest band read two ways, and every deck over
    the windows the record holds of it."""
    if not RECORD.is_file():
        raise SystemExit("no record; run read first")
    rows, table = base.recorded(RECORD), base.recorded(EDGE) if EDGE.is_file() else {}
    for unit, row in rows.items():
        print(f"{unit}: {change(unit)}; T/{steps(unit)}; {json.dumps({key: row[key] for key in JITTER_KEYS})}")
        if unit in table:
            print("   bands: " + "   ".join(
                f"{band:>5} " + " ".join(f"{key[:4]} {table[unit][f'band_{key}_{band}_dbc_hz']:>8}" for key in plant.SEQUENCES)
                for band, _, _ in plant.BANDS))
        found = band_lines((unit, BUILD / unit / "run" / unit / "jit.txt", row["jit_sha256"]))
        for key in ("rising", "falling", "fundamental"):
            cell = found[key]
            print(f"   7 to 20 kHz, {key:11s} {cell['dbc_hz']:8.2f} dBc/Hz over {cell['bins']} bins; "
                  f"strongest {LINES} at " + ", ".join(f"{hz} Hz {level:.2f}" for hz, level in cell["lines"])
                  + f" ({100 * cell['share']:.0f} % of the band); rest {cell['rest_dbc_hz']:.2f}")
    deck_summary()


if __name__ == "__main__":
    if sys.argv[1:2] == ["local"]:
        local(sys.argv[2])
    elif sys.argv[1:2] == ["record"]:
        record(int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    elif sys.argv[1:2] == ["edges"]:
        base.table(edge_row, edge_tasks(), plant.EDGE_FIELDS, int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    elif sys.argv[1:2] == ["spectra"]:
        spectra()
    elif sys.argv[1:2] == ["cost"]:
        phase_cost()
    elif sys.argv[1:2] == ["points"]:
        points_table()
    elif sys.argv[1:2] == ["red"]:
        red_table(tuple(sys.argv[2:]) or SECTION_37)
    elif sys.argv[1:2] == ["collect"]:
        collect(int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    elif sys.argv[1:2] == ["table"]:
        print("\n".join(markdown(unit) for unit in (sys.argv[2:] or LATER_UNITS) if unit in dict(collected())))
    else:
        base.main(CAMPAIGN, summary, __doc__)
