#!/usr/bin/env python3
"""Compose and read the amplitude control of README section 34: the ``T/400``
jitter record of the dense streams with every source at a tenth of its PSD,
beside its twin at the measured level and the candidate without a source.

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

and four more:

    ... amplitude_control.py offsets [workers]
    ... amplitude_control.py edges [workers]
    ... amplitude_control.py local <job>

The two jobs without a source ran on the host that composed the decks, as
``tenth-local`` did.

``offsets`` writes the edge spectrum around the carrier of every collected
record (:data:`OFFSETS`), as ``dense_steps.py offsets`` does for the twins.
``edges`` writes the two edges of every collected record over the bands of
section 33 (:data:`EDGE`), as ``plant_noise.py edges`` does for its records.
``local`` runs the deck of a one-unit job (``tenth-local``, ``none``,
``none-later``) on this host and seals the run where ``read`` then finds it. ``summary``
compares the control with the twins of section 28 at every offset, over the
bands and on the period jitter, and splits each reading into the sources'
part and what does not fall with them.
"""

from __future__ import annotations

import json
import math
import sys

import dense_steps as dense
import edge_steps as edges
import plant_noise as plant
import settled_records as base
from harness import noise

BUILD = dense.BUILD.with_name("amplitude")
RECORD = base.HERE / "amplitude-control-20261224.csv"
STATES = base.HERE / "amplitude-control-states-20261224.csv"
OFFSET = base.HERE / "amplitude-control-offsets-20261224.csv"
EDGE = base.HERE / "amplitude-control-edges-20261224.csv"
# The fraction of every source's one-sided PSD the control's decks carry.
SCALE = 0.1
LOCAL = "tenth-local"
NONE = "none"
NONE_UNIT = "dnone_t400"
LATER = "none-later"
LATER_UNIT = "lnone_t400"
# The deck of the later window runs this many lengths of a jitter record
# before EN falls: its record is the next one after ``none``'s.
LATER_TIMES = 2.0
TENTH_KIND = "every source at a tenth"
# The columns of the record that say what the candidate without a source reads.
JITTER_KEYS = ("unit", "settled", "raw_rms_ps", "filtered_rms_ps", "accepted", "rejected")


def tenth_unit(realization: int) -> str:
    return f"dtenth_t400_r{realization:02d}"


def local_unit(realization: int) -> str:
    return f"ltenth_t400_r{realization:02d}"


JOBS = {"tenth-a": tuple(tenth_unit(r) for r in edges.REALIZATIONS if r <= 4),
        "tenth-b": tuple(tenth_unit(r) for r in edges.REALIZATIONS if r > 4),
        LOCAL: (local_unit(1),), NONE: (NONE_UNIT,), LATER: (LATER_UNIT,)}


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of the control's units by id:
    section 28's ``split-400`` decks with every source at ``SCALE`` of its
    PSD and nothing else changed; the local unit is the first of them, and
    the candidate without a source is the same deck with none of them, over
    its own window and over the next one."""
    options = {tenth_unit(r): dict(dense.unit_options()[dense.split_unit(400, r)], psd_scale=SCALE) for r in edges.REALIZATIONS}
    options[local_unit(1)] = dict(options[tenth_unit(1)])
    options[NONE_UNIT] = dict(base.unit_options()["series_t400_det"], solver={"trtol": dense.TRTOL})
    options[LATER_UNIT] = dict(options[NONE_UNIT], t_en=LATER_TIMES * base.T_SERIES_S)
    return options


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


# The ``sim`` profile holds every job: the control's decks cost what their
# twins do, whose wall the profile's unit bound already holds.
CAMPAIGN = base.Campaign(BUILD, JOBS, deck, (*base.FIELDS, "accepted", "rejected"), (), base.reading)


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


def amplitude(full: dict[str, dict], tenth: dict[str, dict], unit=tenth_unit) -> dict | None:
    """The control at every level of the edge spectrum: the realizations at
    the measured level (``full``, the offset rows of section 28 keyed by its
    unit names) and at ``SCALE`` (``tenth``, keyed by ``unit`` of a
    realization), each as :func:`dense_steps.around` reads a group; the change
    from the first to the second in dB with the standard error of the
    difference in quadrature; and the share of the reading at the measured
    level that is the sources' and the solver's (:func:`shares`). None where
    either group has no record."""
    a, b = dense.around(full, lambda r: dense.split_unit(400, r)), dense.around(tenth, unit)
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


def jitter(full: dict[str, dict], tenth: dict[str, dict], unit=tenth_unit) -> dict | None:
    """The control on the PERIOD-JITTER reading: the filtered period RMS
    pooled over the realizations at the measured level (``full``, the rows of
    section 28) and at ``SCALE`` (``tenth``), what the sources alone read at
    ``SCALE``, the change as a fraction of the reading at the measured level,
    and the share of its variance that is the sources' and the solver's.
    None where the control has no record."""
    a, b = pooled_jitter(full, lambda r: dense.split_unit(400, r)), pooled_jitter(tenth, unit)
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
          unit=tenth_unit) -> dict[str, dict[str, dict]]:
    """The control over the bands of section 33 (``plant_noise.BANDS``) for
    each of its four sequences: the power mean of the records at the measured
    level (``full``, the two-edge rows of section 33 keyed by the unit names
    of section 28) and of the control's (``tenth``, keyed by ``unit``), each
    with the standard error of its mean; the change from the first to the
    second in dB with the standard error of the difference in quadrature; the
    share of the reading at the measured level that falls with the sources
    and the share that does not (:func:`shares`); the same change record by
    record over the twins (:func:`twins`) where a realization has both; and,
    where the records without a source (``none``) are given, their level and
    how far the control stands above it. A sequence of a band that either
    side does not report is left out."""
    a = {r: full[name] for r in edges.REALIZATIONS if (name := dense.split_unit(400, r)) in full}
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
                    "shares": shares(x[0], y[0])}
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


def edge_row(task: tuple) -> dict:
    """:func:`plant_noise.edge_row` of a record of the control, its kind
    naming what the record carries: a tenth of every source, or none. The
    local unit is the fleet's first realization under another name and its
    row is the same."""
    row = plant.edge_row(task)
    row.update(kind="no source" if row["unit"] in JOBS[NONE] + JOBS[LATER] else TENTH_KIND, steps="400")
    return row


def offsets(workers: int) -> None:
    """:func:`edge_steps.near_carrier` of every collected record of the control."""
    records = [BUILD / job / "run" / unit / "jit.txt" for job, units in JOBS.items() for unit in units]
    fields = ("unit", "segments", "carrier_hz", *(f"{name}_{offset / 1e3:.0f}k_dbc_hz" for name in ("phase", "duty")
                                                   for offset in edges.OFFSETS_HZ))
    base.table(edges.near_carrier, [record for record in records if record.is_file()], fields, workers)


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
    for name, unit in (("the fleet's pools", tenth_unit), ("the local unit", local_unit)):
        if found := amplitude(full_near, near, unit):
            print(f"the edge spectrum, {name}: {json.dumps(found)}")
        if found := jitter(full_rows, rows, unit):
            print(f"the period jitter, {name}: {json.dumps(found)}")
    for row in rows.values():
        if row["unit"] in JOBS[NONE] + JOBS[LATER]:
            print(f"the period jitter without a source: {json.dumps({key: row[key] for key in JITTER_KEYS})}")
    if found := bands(full_edges, table, {unit: row for unit, row in table.items() if row["kind"] == "no source"}):
        bare = sum(row["kind"] == "no source" for row in table.values())
        print(f"the bands, {len(table) - bare} records at a tenth and {bare} "
              "without a source; levels in dBc/Hz, shares of the reading at the measured level")
        print(band_table(found))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "offsets":
        offsets(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    elif len(sys.argv) > 1 and sys.argv[1] == "edges":
        base.table(edge_row, edge_tasks(), plant.EDGE_FIELDS, int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    elif sys.argv[1:2] == ["local"]:
        local(sys.argv[2])
    else:
        base.main(CAMPAIGN, summary, __doc__)
