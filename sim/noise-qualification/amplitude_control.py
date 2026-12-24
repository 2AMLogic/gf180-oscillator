#!/usr/bin/env python3
"""Compose and read the amplitude control of README section 34, the ``T/400``
jitter record of the dense streams with every source at a tenth of its PSD
beside its twin at the measured level and the candidate without a source, and
of README section 38, the same control at ``T/800``.

Section 31 found the reading at +10 kHz 7 to 11 dB above everything the decks
inject, and the one candidate left with its size and its shape was the
solver's step. A reading that is the sources' falls by the scale in power,
10 dB at a tenth, and its period jitter by the square root of the scale; the
solver's own does not fall. The control is therefore the eight realizations
of section 28's ``split-400`` with nothing changed but the scale of the 48
held sources (``noise.dut_settling_deck(..., psd_scale=SCALE)``): the same
streams, shifts, hold, step, tolerance and seed, so that every record stands
beside its twin at the measured level.

* ``tenth-a``, ``tenth-b``: realizations 1 to 4 and 5 to 8, two pools of four
  on the ``sim`` profile. The profile's unit bound holds the 1541 to 1604 s
  of the twins on a c7i.4xlarge, and two asks of four fit a budget that one
  of eight does not.
* ``tenth-800-a``, ``tenth-800-b``: the same two pools at ``T/800``, the twins
  of section 29's ``split-800``, on the ``simlong`` profile: their twins ran
  3595 to 3813 s, over the ``sim`` profile's unit bound.
* ``tenth-local``: realization 1 alone as ``ltenth_t400_r01``, run on the
  host that composed the decks through the ``local`` backend while the fleet
  refused every launch. The fleet's own ``dtenth_t400_r01`` came back with
  the same deck, the same exports and the same step counts.
* ``none``, ``none-later``: ``dnone_t400`` and ``lnone_t400``, the candidate
  without a source at the step, tolerance, export and length of the others,
  over the length of a jitter record and over the next one after it: two
  disjoint windows of what the deck reads where nothing is injected.

The commands are those of ``settled_records.py``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/amplitude_control.py compose [job ...]
    ... amplitude_control.py read <job> <job-id> [--workers N]
    ... amplitude_control.py states [job ...] [--workers N]
    ... amplitude_control.py summary

and six more:

    ... amplitude_control.py offsets [workers]
    ... amplitude_control.py edges [workers]
    ... amplitude_control.py local <job>
    ... amplitude_control.py collect [workers]
    ... amplitude_control.py table [steps]
    ... amplitude_control.py red [steps] [table]

The two jobs without a source ran on the host that composed the decks, as
``tenth-local`` did.

``offsets`` writes the edge spectrum around the carrier of every collected
record (:data:`OFFSETS`), as ``dense_steps.py offsets`` does for the twins.
``edges`` writes the two edges of every collected record over the bands of
section 33 (:data:`EDGE`), as ``plant_noise.py edges`` does for its records.
``local`` runs the deck of a one-unit job (``tenth-local``, ``none``,
``none-later``) on this host and seals the run where ``read`` then finds it.
``collect`` appends to the four tables the rows of the sealed runs they do
not hold yet, as ``solver_search.py collect`` does. ``table`` prints the
record's tables at a step: the period jitter record by record and the bands
with what the control says the deck reads by itself beside the records
without a source. ``red`` writes the red departure under 6 kHz of every
record at a step (:data:`RED`), from its own export where the record is in
place: the control's, the twins' where their fleet job is attached under
``dense_steps.py``'s build, and the window without a source from the solver
search's committed periodogram; with ``table`` it prints that table.
``summary`` compares the control at each step with the twins of sections 28
and 29 at every offset, over the bands and on the period jitter, and splits
each reading into the sources' part and what does not fall with them; the
records without a source are the two windows of section 34 at ``T/400`` and
the first window of the ``T/800`` reference of section 35
(``solver_search.py``'s ``sbase_t800``) at ``T/800``.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Callable

import dense_steps as dense
import edge_steps as edges
import plant_noise as plant
import settled_records as base
import solver_search as solver
from harness import noise

BUILD = dense.BUILD.with_name("amplitude")
RECORD = base.HERE / "amplitude-control-20261224.csv"
STATES = base.HERE / "amplitude-control-states-20261224.csv"
OFFSET = base.HERE / "amplitude-control-offsets-20261224.csv"
EDGE = base.HERE / "amplitude-control-edges-20261224.csv"
RED = base.HERE / "amplitude-control-red-20261224.csv"
RED_FIELDS = ("unit", "level", "fundamental_ps", "rising_ps", "falling_ps", "duty_ps",
              *(f"bin{k}_{suffix}" for k in range(1, solver.QUOTED_BINS + 1) for suffix in ("hz", "dbc_hz")), "strongest_three")
OFFSET_FIELDS = ("unit", "segments", "carrier_hz", *(f"{name}_{offset / 1e3:.0f}k_dbc_hz" for name in ("phase", "duty")
                                                       for offset in edges.OFFSETS_HZ))
# The fraction of every source's one-sided PSD the control's decks carry.
SCALE = 0.1
# The maximum steps per cycle of the control's decks, each beside the every-source
# jitter record of that step: section 28's ``split-400`` and section 29's ``split-800``.
STEPS = (400, 800)
LOCAL = "tenth-local"
NONE = "none"
NONE_UNIT = "dnone_t400"
LATER = "none-later"
LATER_UNIT = "lnone_t400"
# The deck of the later window runs this many lengths of a jitter record
# before EN falls: its record is the next one after ``none``'s.
LATER_TIMES = 2.0
TENTH_KIND = "every source at a tenth"
MEASURED_KIND = "every source at the measured level"
# The records without a source the control stands against at each step: the two
# windows of the ``T/400`` deck in this campaign and the first window of the
# ``T/800`` reference of section 35, where the jitter record of a ``T/800`` deck lies.
BARE = {400: (NONE_UNIT, LATER_UNIT), 800: ("sbase_t800",)}
# The columns of the record that say what the candidate without a source reads.
JITTER_KEYS = ("unit", "settled", "raw_rms_ps", "filtered_rms_ps", "accepted", "rejected")


def tenth_unit(realization: int, steps: int = STEPS[0]) -> str:
    return f"dtenth_t{steps}_r{realization:02d}"


def local_unit(realization: int) -> str:
    return f"ltenth_t400_r{realization:02d}"


# The two pools of four realizations at each step, by the step they run at.
POOLS = {400: ("tenth-a", "tenth-b"), 800: ("tenth-800-a", "tenth-800-b")}
POOLS_TENTHS = tuple(job for pools in POOLS.values() for job in pools)
JOBS = {job: tuple(tenth_unit(r, steps) for r in edges.REALIZATIONS if (r > 4) == (job == pools[1]))
        for steps, pools in POOLS.items() for job in pools}
JOBS.update({LOCAL: (local_unit(1),), NONE: (NONE_UNIT,), LATER: (LATER_UNIT,)})


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of the control's units by id:
    section 28's ``split-400`` decks and section 29's ``split-800`` decks with
    every source at ``SCALE`` of its PSD and nothing else changed; the local
    unit is the first of the ``T/400`` ones, and the candidate without a
    source is the same ``T/400`` deck with none of them, over its own window
    and over the next one."""
    options = {tenth_unit(r, steps): dict(dense.unit_options()[dense.split_unit(steps, r)], psd_scale=SCALE)
               for steps in STEPS for r in edges.REALIZATIONS}
    options[local_unit(1)] = dict(options[tenth_unit(1)])
    options[NONE_UNIT] = dict(base.unit_options()["series_t400_det"], solver={"trtol": dense.TRTOL})
    options[LATER_UNIT] = dict(options[NONE_UNIT], t_en=LATER_TIMES * base.T_SERIES_S)
    return options


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


# The ``sim`` profile holds the ``T/400`` jobs: the control's decks cost what
# their twins do, whose wall the profile's unit bound already holds. The
# ``T/800`` pools take ``simlong``: their twins ran 3595 to 3813 s (section 29).
CAMPAIGN = base.Campaign(BUILD, JOBS, deck, (*base.FIELDS, "accepted", "rejected"), POOLS[800], base.reading)


def split(full: float, tenth: float, scale: float = SCALE) -> tuple[float, float]:
    """The sources' and the solver's part of a reading of power ``full``, from
    the same deck read at ``scale`` of every source's PSD (``tenth``): the
    sources' part falls by ``scale`` and the solver's does not, so
    ``tenth = scale * sources + solver``. The two parts add to the reading;
    neither is bounded, and a ``tenth`` above the reading or below ``scale``
    times it puts one of them under zero."""
    if not 0.0 < scale < 1.0:
        raise ValueError("the scale must be a fraction of the sources' PSD")
    solver = (tenth - scale * full) / (1.0 - scale)
    return full - solver, solver


def shares(full_db: float, tenth_db: float, scale: float = SCALE) -> dict[str, float]:
    """:func:`split` on two levels in dBc/Hz, each as a share of the reading
    at the measured level."""
    full, tenth = (10.0 ** (level / 10.0) for level in (full_db, tenth_db))
    sources, solver = split(full, tenth, scale)
    return {"sources": sources / full, "solver": solver / full}


def amplitude(full: dict[str, dict], tenth: dict[str, dict], steps: int = STEPS[0],
              unit: Callable[[int], str] | None = None) -> dict | None:
    """The control at every level of the edge spectrum: the realizations at
    the measured level (``full``, the offset rows of section 28 at ``T/400``
    or of section 29 at ``T/800``, keyed by their unit names) and at
    ``SCALE`` (``tenth``, keyed by ``unit`` of a realization), each as
    :func:`dense_steps.around` reads a group; the change from the first to
    the second in dB with the standard error of the difference in quadrature;
    and the share of the reading at the measured level that is the sources'
    and the solver's (:func:`shares`). None where either group has no record."""
    unit = unit or (lambda r: tenth_unit(r, steps))
    a, b = dense.around(full, lambda r: dense.split_unit(steps, r)), dense.around(tenth, unit)
    if not a or not b:
        return None
    change = {key: b["dbc_hz"][key] - a["dbc_hz"][key] for key in a["dbc_hz"]}
    return {"full": a, "tenth": b, "change_db": change,
            "change_error_db": {key: math.hypot(a["standard_error_db"][key], b["standard_error_db"][key]) for key in change},
            "shares": {key: shares(a["dbc_hz"][key], b["dbc_hz"][key]) for key in change}}


def pooled_jitter(rows: dict[str, dict], unit) -> dict | None:
    """:func:`edge_steps.pooled_jitter` of the realizations of a group that
    have a record, or None where none does. One record alone, as the local
    unit, is its own pool and has no scatter."""
    found = dense.present(rows, unit)
    if not found:
        return None
    if len(found) > 1:
        return edges.pooled_jitter(found, list(found))
    (row,) = found.values()
    rms = float(row["filtered_rms_ps"])
    return {"records": 1, "rms_ps": rms, "standard_error_ps": 0.0, "range_ps": [rms, rms], "settled": row["settled"] == "True"}


def jitter(full: dict[str, dict], tenth: dict[str, dict], steps: int = STEPS[0],
            unit: Callable[[int], str] | None = None) -> dict | None:
    """The control on the PERIOD-JITTER reading: the filtered period RMS
    pooled over the realizations at the measured level (``full``, the rows of
    section 28 at ``T/400`` or of section 29 at ``T/800``) and at ``SCALE``
    (``tenth``), what the sources alone read at ``SCALE``, the change as a
    fraction of the reading at the measured level, and the share of its
    variance that is the sources' and the solver's. None where the control
    has no record."""
    unit = unit or (lambda r: tenth_unit(r, steps))
    a, b = pooled_jitter(full, lambda r: dense.split_unit(steps, r)), pooled_jitter(tenth, unit)
    if not a or not b:
        return None
    sources, solver = split(a["rms_ps"] ** 2, b["rms_ps"] ** 2)
    return {"full": a, "tenth": b, "expected_rms_ps": a["rms_ps"] * math.sqrt(SCALE),
            "change_fraction": b["rms_ps"] / a["rms_ps"] - 1.0, "settled": a["settled"] and b["settled"],
            "shares": {"sources": sources / a["rms_ps"] ** 2, "solver": solver / a["rms_ps"] ** 2}}


def pooled(rows: list[dict], key: str) -> tuple[float, float] | None:
    """The power mean in dBc/Hz of one band level of a group of two-edge
    rows and the standard error of their mean, or None for an empty group."""
    return plant.power_mean([float(row[key]) for row in rows]) if rows else None


def twins(pairs: list[tuple[float, float]]) -> dict:
    """The control record by record: ``pairs`` are the levels of one band of
    a record at the measured level and of its twin, the same noise sequence
    at ``SCALE``. The change is the mean of their differences with the
    standard error of that mean, and ``correlation`` the correlation of the
    two levels over the pairs. A reading that is the sources' through a
    linear path repeats in the twin and the differences are tight; one that
    is not does not. One pair has no scatter to report."""
    count = len(pairs)
    differences = [y - x for x, y in pairs]
    mean = sum(differences) / count
    error = math.sqrt(sum((d - mean) ** 2 for d in differences) / (count - 1) / count) if count > 1 else 0.0
    xs, ys = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
    mx, my = sum(xs) / count, sum(ys) / count
    xx, yy = sum((x - mx) ** 2 for x in xs), sum((y - my) ** 2 for y in ys)
    correlation = sum((x - mx) * (y - my) for x, y in pairs) / math.sqrt(xx * yy) if xx > 0.0 and yy > 0.0 else float("nan")
    return {"records": count, "change_db": mean, "change_error_db": error, "correlation": correlation}


def bands(full: dict[str, dict], tenth: dict[str, dict], none: dict[str, dict] | None = None,
          steps: int = STEPS[0], unit: Callable[[int], str] | None = None) -> dict[str, dict[str, dict]]:
    """The control over the bands of section 33 (``plant_noise.BANDS``) for
    each of its four sequences: the power mean of the records at the measured
    level (``full``, the two-edge rows of section 33 keyed by the unit names
    of sections 28 and 29) and of the control's (``tenth``, keyed by ``unit``), each
    with the standard error of its mean; the change from the first to the
    second in dB with the standard error of the difference in quadrature; the
    share of the reading at the measured level that falls with the sources
    and the share that does not (:func:`shares`); the level the control says
    the deck reads by itself (:func:`bare`), under zero where the control
    reads below ``SCALE`` of the measured level; the same change record by
    record over the twins (:func:`twins`) where a realization has both; and,
    where the records without a source (``none``) are given, their level and
    how far the control stands above it. A sequence of a band that either
    side does not report is left out."""
    unit = unit or (lambda r: tenth_unit(r, steps))
    a = {r: full[name] for r in edges.REALIZATIONS if (name := dense.split_unit(steps, r)) in full}
    b = {r: tenth[unit(r)] for r in edges.REALIZATIONS if unit(r) in tenth}
    out: dict[str, dict[str, dict]] = {}
    for band, _, _ in plant.BANDS:
        cells: dict[str, dict] = {}
        for key in plant.SEQUENCES:
            name = f"band_{key}_{band}_dbc_hz"
            if not (x := pooled([row for row in a.values() if name in row], name)):
                continue
            if not (y := pooled([row for row in b.values() if name in row], name)):
                continue
            cell = {"full": x, "tenth": y, "change_db": y[0] - x[0], "change_error_db": math.hypot(x[1], y[1]),
                    "shares": shares(x[0], y[0]), "bare": bare(x[0], y[0])}
            if found := [(float(a[r][name]), float(b[r][name])) for r in edges.REALIZATIONS
                         if r in a and r in b and name in a[r] and name in b[r]]:
                cell["twins"] = twins(found)
            if none and (z := pooled([row for row in none.values() if name in row], name)):
                cell.update(none=z, above_none_db=y[0] - z[0])
            cells[key] = cell
        if cells:
            out[band] = cells
    return out


def band_table(found: dict[str, dict[str, dict]]) -> str:
    """:func:`bands` as the lines of the record's table: one per band and
    sequence, the two levels with the standard error of their means, the
    change with its own, the two shares rounded to their printed hundredths
    (so that one under zero in the last place prints as zero, as does the
    distance from the records without a source), the change
    record by record over the twins with their correlation, and the records
    without a source with what the control adds over them."""
    lines = []
    for band, cells in found.items():
        for key, cell in cells.items():
            sources, solver = (round(cell["shares"][name], 2) + 0.0 for name in ("sources", "solver"))
            line = (f"{band:>5}  {key:11s} full {cell['full'][0]:8.2f} +- {cell['full'][1]:4.2f}   tenth {cell['tenth'][0]:8.2f} "
                    f"+- {cell['tenth'][1]:4.2f}   change {cell['change_db']:+6.2f} +- {cell['change_error_db']:4.2f}   "
                    f"sources {sources:6.2f}   solver {solver:6.2f}")
            if "twins" in cell:
                pair = cell["twins"]
                line += f"   twins {pair['change_db']:+6.2f} +- {pair['change_error_db']:4.2f}   rho {pair['correlation']:+5.2f}"
            if "none" in cell:
                line += f"   none {cell['none'][0]:8.2f}   above none {round(cell['above_none_db'], 2) + 0.0:+6.2f}"
            lines.append(line)
    return "\n".join(lines)


def edge_tasks() -> list[tuple]:
    """Every collected record of the control with the digest its table
    carries: the fleet's eight, the local unit beside its row and the two
    windows of the candidate without a source."""
    recorded = base.recorded(RECORD)
    return [(unit, path, None, 0.0, recorded[unit]["jit_sha256"])
            for job, units in JOBS.items() for unit in units
            if unit in recorded and (path := BUILD / job / "run" / unit / "jit.txt").is_file()]


def bare(full_db: float, tenth_db: float, scale: float = SCALE) -> float:
    """The part of a reading of power ``full`` that does not fall with the
    sources, as the same deck at ``scale`` reads it (:func:`split`), in
    dBc/Hz: what the control says the deck reads by itself. Under zero, and
    so not a decibel, where the control reads below ``scale`` times the
    measured level."""
    _, solver = split(10.0 ** (full_db / 10.0), 10.0 ** (tenth_db / 10.0), scale)
    return 10.0 * math.log10(solver) if solver > 0.0 else -math.inf


def kept(full_db: float, deck_db: float, scale: float = SCALE) -> float:
    """The level the control reads at ``scale`` of every source if the deck's
    own reading ``deck_db`` stays as it is with every source: ``scale`` of
    the sources' part and all of the deck's."""
    return 10.0 * math.log10(scale * 10.0 ** (full_db / 10.0) + (1.0 - scale) * 10.0 ** (deck_db / 10.0))


def deck_table(found: dict[str, dict[str, dict]]) -> str:
    """:func:`bands` as the lines of section 38's table: one per band and
    sequence, as :func:`band_table` prints them and without the shares, with
    the deck's own reading the control implies (``bare``, ``under 0`` where it
    is not a decibel), the records without a source and, where both are
    decibels, the level the control would read if that reading stayed
    (:func:`kept`)."""
    lines = []
    for band, cells in found.items():
        for key, cell in cells.items():
            line = (f"{band:>5}  {key:11s} full {cell['full'][0]:8.2f} +- {cell['full'][1]:4.2f}   tenth {cell['tenth'][0]:8.2f} "
                    f"+- {cell['tenth'][1]:4.2f}   change {cell['change_db']:+6.2f} +- {cell['change_error_db']:4.2f}   "
                    f"deck {cell['bare']:8.2f}" if math.isfinite(cell["bare"]) else
                    f"{band:>5}  {key:11s} full {cell['full'][0]:8.2f} +- {cell['full'][1]:4.2f}   tenth {cell['tenth'][0]:8.2f} "
                    f"+- {cell['tenth'][1]:4.2f}   change {cell['change_db']:+6.2f} +- {cell['change_error_db']:4.2f}   "
                    f"deck  under 0")
            if "none" in cell:
                line += f"   none {cell['none'][0]:8.2f}   above none {round(cell['above_none_db'], 2) + 0.0:+6.2f}"
                if math.isfinite(cell["bare"]):
                    line += f"   kept {kept(cell['full'][0], cell['none'][0]):8.2f}"
            if "twins" in cell:
                pair = cell["twins"]
                line += f"   twins {pair['change_db']:+6.2f} +- {pair['change_error_db']:4.2f}   rho {pair['correlation']:+5.2f}"
            lines.append(line)
    return "\n".join(lines)


def jitter_rows(steps: int) -> list[dict]:
    """The period-jitter control at ``steps`` record by record, from the
    realizations that have a record at both levels: the filtered period RMS
    at the measured level and at ``SCALE``, their ratio, how far that stands
    over the square root of the scale, the control's run and the digest
    prefixes of its deck and its record."""
    full, tenth = base.recorded(dense.RECORD), base.recorded(RECORD) if RECORD.is_file() else {}
    rows = []
    for r in edges.REALIZATIONS:
        a, b = full.get(dense.split_unit(steps, r)), tenth.get(tenth_unit(r, steps))
        if not a or not b:
            continue
        ratio = float(b["filtered_rms_ps"]) / float(a["filtered_rms_ps"])
        rows.append({"realization": r, "full_ps": float(a["filtered_rms_ps"]), "tenth_ps": float(b["filtered_rms_ps"]),
                     "ratio": ratio, "over": ratio / math.sqrt(SCALE) - 1.0, "settled": a["settled"] == b["settled"] == "True",
                     "raw_ps": float(b["raw_rms_ps"]), "run_s": float(b["unit_s"]), "deck": b["deck_sha256"], "jit": b["jit_sha256"]})
    return rows


def jitter_table(rows: list[dict]) -> str:
    """:func:`jitter_rows` as the lines of the record's table."""
    out = ["| Realization | Measured level (ps) | Every source at a tenth (ps) | Ratio | Over 1/√10 | Raw, tenth (ps) | Run (s) | Deck / `jit.txt` (first 16) |",
           "|---:|---:|---:|---:|---:|---:|---:|---|"]
    for row in rows:
        out.append(f"| {row['realization']} | {row['full_ps']:.4f} | {row['tenth_ps']:.4f} | {row['ratio']:.4f} | {100 * row['over']:+.2f} % | "
                   f"{row['raw_ps']:.4f} | {row['run_s']:.0f} | `{row['deck']}` / `{row['jit']}` |")
    return "\n".join(out)


def red_content(task: tuple) -> dict:
    """The red content of one record from its own export, as
    ``solver_search.red`` reads a committed periodogram: the RMS departure in
    ps of each of the four sequences under ``solver_search.RED_HZ``, the
    ``solver_search.QUOTED_BINS`` lowest bins of the lowest band of the mean
    of the two edges, and the share of that band its ``solver_search.LINES``
    strongest bins hold. The file is held to the digest its row carries."""
    unit, path, digest = task
    found = solver.sequences(path, digest)
    period = found.pop("period")
    spacing = 1.0 / (period * plant.PAD)
    levels = {key: [solver.decibels(value, period) for value in plant.band_powers(part, period)[1]] for key, part in found.items()}
    under = range(math.ceil(solver.RED_HZ / spacing))
    bins = plant.bins_of(plant.BANDS[0], spacing)
    powers = [10.0 ** (levels["fundamental"][k] / 10.0) for k in range(bins.start, bins.stop)]
    return {"unit": unit, "departure_ps": {key: solver.departure_ps([values[k] for k in under], spacing, 1.0 / period)
                                           for key, values in levels.items()},
            "bins": [(round(k * spacing), levels["fundamental"][k]) for k in range(bins.start, bins.start + solver.QUOTED_BINS)],
            "share": sum(sorted(powers, reverse=True)[:solver.LINES]) / sum(powers)}


def red_tasks(steps: int) -> list[tuple]:
    """The records at ``steps`` whose red content :data:`RED` holds, in the
    order the record's table reads them, each with its level: the twins at
    the measured level from their fleet job where it is attached, the
    control's from this campaign, and the window without a source, the
    ``T/400`` ones from this campaign's sealed runs and the ``T/800`` one
    from the solver search's committed periodogram (no path and no digest)."""
    held = base.recorded(RECORD) if RECORD.is_file() else {}
    twins = base.recorded(dense.RECORD) if dense.RECORD.is_file() else {}
    tasks = [(unit, path, twins[unit]["jit_sha256"], MEASURED_KIND)
             for job in dense.JOBS for unit in dense.JOBS[job] if plant.steps_of(unit) == steps and unit in twins
             and (path := dense.BUILD / job / "run" / unit / "jit.txt").is_file()]
    tasks += [(unit, path, held[unit]["jit_sha256"], TENTH_KIND) for job in POOLS[steps] for unit in JOBS[job]
              if unit in held and (path := BUILD / job / "run" / unit / "jit.txt").is_file()]
    if steps == STEPS[0]:
        return tasks + [(unit, path, held[unit]["jit_sha256"], "no source") for job in (NONE, LATER) for unit in JOBS[job]
                        if unit in held and (path := BUILD / job / "run" / unit / "jit.txt").is_file()]
    # The solver search reads the mean of the two edges only: its row has that
    # departure and no other.
    return tasks + [(BARE[steps][0], None, None, "no source")]


def red(task: tuple) -> dict:
    """One :data:`RED_FIELDS` row: a record's red content from its export
    (:func:`red_content`), or, without a path, the window without a source
    from the solver search's committed periodogram."""
    unit, path, digest, level = task
    if path is None:
        found = solver.red(unit)
        return {"unit": unit, "level": level, "fundamental_ps": f"{found['wander_ps']:.4f}",
                **{f"bin{k}_{suffix}": (f"{hz}" if suffix == "hz" else f"{value:.2f}")
                   for k, (hz, value) in enumerate(found["bins"], 1) for suffix in ("hz", "dbc_hz")},
                "strongest_three": f"{found['share']:.2f}"}
    found = red_content((unit, path, digest))
    return {"unit": unit, "level": level,
            **{f"{key}_ps": f"{found['departure_ps'][key]:.4f}" for key in ("fundamental", "rising", "falling", "duty")},
            **{f"bin{k}_{suffix}": (f"{hz}" if suffix == "hz" else f"{value:.2f}")
               for k, (hz, value) in enumerate(found["bins"], 1) for suffix in ("hz", "dbc_hz")},
            "strongest_three": f"{found['share']:.2f}"}


def red_rows(steps: int, path: Path | None = None) -> dict[str, dict]:
    """The committed red content (:data:`RED`) of the records at ``steps`` and
    of the windows without a source at it, by unit and in the table's order;
    empty where the table is not."""
    path = path if path is not None else RED
    if not path.is_file():
        return {}
    # A record's step is in its id; a window without a source is named by its step's.
    return {row["unit"]: row for row in base.recorded(path).values()
            if row["unit"] in BARE[steps]
            or (row["level"] != "no source" and plant.steps_of(row["unit"]) == steps)}


def ps(value: float) -> str:
    """A departure in ps at the record's four decimals, its sign the minus
    sign the record prints."""
    return f"\u2212{abs(value):.4f}" if value < 0.0 else f"{value:.4f}"


def red_table(steps: int, path: Path | None = None) -> None:
    """:data:`RED` at ``steps`` as the lines of the record's table of red
    content, in the order the writer wrote them."""
    path = path if path is not None else RED
    rows = list(red_rows(steps, path).values())
    if not rows:
        raise SystemExit(f"no committed red content at T/{steps}; run red first")
    bins = [key for key in RED_FIELDS if key.startswith("bin") and key.count("_") == 1]
    if any(row[key] != rows[0][key] for row in rows[1:] for key in bins):
        raise SystemExit("the records do not share their bins")
    print("| Unit | Level | Departure under 6 kHz (ps) | Rising (ps) | Falling (ps) | Pulse width (ps) | "
          + " | ".join(f"Bin {rows[0][key]} Hz" for key in bins) + " | Strongest three |")
    print("|---|---|---:|---:|---:|---:|" + "---:|" * len(bins) + "---:|")
    for row in rows:
        print(f"| `{row['unit']}` | {row['level']} | {ps(float(row['fundamental_ps']))} | "
              + " | ".join(ps(float(row[key])) if row.get(key) else "—" for key in ("rising_ps", "falling_ps", "duty_ps"))
              + " | " + " | ".join(solver.minus(float(row[key])) for key in (key.replace("_hz", "_dbc_hz") for key in bins))
              + f" | {100 * float(row['strongest_three']):.0f} % |")


def table(steps: int = STEPS[1]) -> None:
    """The record's tables at ``steps``: the period jitter record by record
    and the bands beside the records without a source."""
    print(jitter_table(jitter_rows(steps)))
    print()
    full_edges = base.recorded(plant.EDGES) if plant.EDGES.is_file() else {}
    mine = base.recorded(EDGE) if EDGE.is_file() else {}
    if found := bands(full_edges, mine, source_free(steps), steps):
        print(deck_table(found))


def source_free(steps: int) -> dict[str, dict]:
    """The records without a source the control at ``steps`` stands against
    (:data:`BARE`), their two-edge rows: the ``T/400`` ones are this
    campaign's own; the ``T/800`` one is the first window of the reference of
    section 35 in the solver search's table. Empty where the table is not."""
    if steps == STEPS[0]:
        table = base.recorded(EDGE) if EDGE.is_file() else {}
    else:
        table = base.recorded(solver.EDGE) if solver.EDGE.is_file() else {}
    return {unit: row for unit, row in table.items() if unit in BARE[steps]}


def collected() -> list[tuple[str, Path]]:
    """Every unit of the fleet's pools whose run is sealed, with the path of
    its record."""
    return [(unit, BUILD / job / "run" / unit / "jit.txt") for job in POOLS_TENTHS for unit in JOBS[job]
            if (BUILD / job / "run" / noise.KLT_SEALED_REPORT).is_file()]


def reading_tasks(fresh: list[tuple[str, Path]]) -> list[tuple]:
    """The reading tasks (:func:`settled_records.reading`'s arguments) of the
    sealed runs ``fresh`` names, each with the path of its record: every job
    among them is read from its sealed report once, and a unit of it that
    ``fresh`` does not name is left out."""
    wanted = dict(fresh)
    tasks = []
    for job in dict.fromkeys(path.parents[2].name for _, path in fresh):
        run = BUILD / job / "run"
        units = noise.collected_units(json.loads((run / noise.KLT_SEALED_REPORT).read_text()), run, run.parent / "decks")
        tasks += [(name, found, 0.5 * base.dut.NOMINAL.vdd) for name, found in units.items() if name in wanted]
    return tasks


def collect(workers: int = 2) -> None:
    """Add to the four tables of the record the rows of every sealed run the
    settling table does not hold yet: section 34's tables were written before
    the ``T/800`` pools of section 38 ran, and a row is written once, each
    job's units read from its sealed report once. What was added is
    printed."""
    recorded = base.recorded(RECORD) if RECORD.is_file() else {}
    fresh = [(unit, path) for unit, path in collected() if unit not in recorded]
    if not fresh:
        raise SystemExit("nothing to collect: every sealed run has its row")
    solver.appended(RECORD, solver.captured_table(lambda: base.table(CAMPAIGN.reading, reading_tasks(fresh), CAMPAIGN.fields, workers)))
    rows = base.recorded(RECORD)
    held = [(unit, path) for unit, path in fresh if unit in rows]
    for path, function, fields, task in ((STATES, base.state, base.STATE_FIELDS, lambda unit, record: record),
                                         (OFFSET, edges.near_carrier, OFFSET_FIELDS, lambda unit, record: record),
                                         (EDGE, edge_row, plant.EDGE_FIELDS,
                                          lambda unit, record: (unit, record, None, 0.0, rows[unit]["jit_sha256"]))):
        known = base.recorded(path) if path.is_file() else {}
        if new := [(unit, record) for unit, record in held if unit not in known]:
            solver.appended(path, solver.captured_table(
                lambda: base.table(function, [task(unit, record) for unit, record in new], fields, workers)))
    print("collected", *(unit for unit, _ in held))


def edge_row(task: tuple) -> dict:
    """:func:`plant_noise.edge_row` of a record of the control, its kind
    naming what the record carries: a tenth of every source, or none, and its
    step the one in its id. The local unit is the fleet's first realization
    under another name and its row is the same."""
    row = plant.edge_row(task)
    row.update(kind="no source" if row["unit"] in JOBS[NONE] + JOBS[LATER] else TENTH_KIND)
    return row


def offsets(workers: int) -> None:
    """:func:`edge_steps.near_carrier` of every collected record of the control."""
    records = [BUILD / job / "run" / unit / "jit.txt" for job, units in JOBS.items() for unit in units]
    base.table(edges.near_carrier, [record for record in records if record.is_file()], OFFSET_FIELDS, workers)


def local(job: str) -> None:
    """Run the decks of the one-unit job ``job`` on this host through the
    ``local`` backend and seal its run (:func:`harness.noise.klt_sim`):
    ``read``, ``offsets`` and ``edges`` then find its record where they find
    a fleet job's. The request is the job's deck under the ``local`` backend,
    which takes no PDK match (the host's install is the one the decks were
    composed against) and no fleet profile."""
    if len(JOBS[job]) != 1:
        raise ValueError(f"{job!r} is a pool; only a job of one deck runs on this host")
    out = BUILD / job
    request = out / "decks" / "local.json"
    if not request.is_file():
        units = noise.compose(out / "decks", {unit: (deck(unit), base.UNIT_S) for unit in JOBS[job]})
        request.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
    report = noise.klt_sim(request, out / "run", "--backend", "local")
    for unit in report.get("units", []):
        print(unit["id"], unit["status"], unit.get("duration_s"), json.dumps(unit.get("error") or {}), flush=True)


def summary() -> None:
    """The single bins around the carrier, the period jitter and the bands
    of the control, each beside its twin at the measured level."""
    full_rows, full_near = base.recorded(dense.RECORD), base.recorded(dense.OFFSET)
    full_edges, rows = base.recorded(plant.EDGES), base.recorded(RECORD)
    near = base.recorded(OFFSET) if OFFSET.is_file() else {}
    table = base.recorded(EDGE) if EDGE.is_file() else {}
    # The local unit is the ``T/400`` control's first realization under its own name.
    for name, unit, steps in (("the fleet's pools at T/400", None, STEPS[0]), ("the local unit", local_unit, STEPS[0]),
                              ("the fleet's pools at T/800", None, STEPS[1])):
        if found := amplitude(full_near, near, steps, unit):
            print(f"the edge spectrum, {name}: {json.dumps(found)}")
        if found := jitter(full_rows, rows, steps, unit):
            print(f"the period jitter, {name}: {json.dumps(found)}")
    for row in rows.values():
        if row["unit"] in JOBS[NONE] + JOBS[LATER]:
            print(f"the period jitter without a source: {json.dumps({key: row[key] for key in JITTER_KEYS})}")
    for steps in STEPS:
        if found := bands(full_edges, table, source_free(steps), steps):
            mine = [row for row in table.values() if row["kind"] == TENTH_KIND and row["steps"] == str(steps)]
            print(f"the bands at T/{steps}, {len(mine)} records at a tenth and {len(source_free(steps))} "
                  "without a source; levels in dBc/Hz, shares of the reading at the measured level")
            print(band_table(found) if steps == STEPS[0] else deck_table(found))


if __name__ == "__main__":
    if sys.argv[1:2] == ["collect"]:
        collect(int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    elif sys.argv[1:2] == ["table"]:
        table(int(sys.argv[2]) if len(sys.argv) > 2 else STEPS[1])
    elif sys.argv[1:2] == ["red"]:
        if len(sys.argv) > 3 and sys.argv[3] == "table":
            red_table(int(sys.argv[2]))
        else:
            base.table(red, red_tasks(int(sys.argv[2]) if len(sys.argv) > 2 else STEPS[1]), RED_FIELDS, 1)
    elif len(sys.argv) > 1 and sys.argv[1] == "offsets":
        offsets(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    elif len(sys.argv) > 1 and sys.argv[1] == "edges":
        base.table(edge_row, edge_tasks(), plant.EDGE_FIELDS, int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    elif sys.argv[1:2] == ["local"]:
        local(sys.argv[2])
    else:
        base.main(CAMPAIGN, summary, __doc__)
