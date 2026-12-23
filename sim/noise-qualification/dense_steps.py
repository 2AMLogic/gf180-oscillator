#!/usr/bin/env python3
"""Compose and read the PHASE-NOISE records of README section 28: the dense
streams at ``T/400`` and ``T/800``.

Section 27 left the row without an estimate. At ``T/200`` the solver's step
count varies with the noise and modulates the carrier, and the sparse streams
0 to 3 carry a level at +10 kHz that is a property of the stream and the hold.
Its ``T/400`` and ``T/800`` records therefore could not say whether the 8 dB
between them at that offset is the solver's or the streams'. The dense streams
(``noise.DENSE_STREAMS``) average that level out. These decks put them on the
candidate at the step and tolerance of section 27's ``fine`` job.

* ``split-400``, ``split-800``: realizations 1 to 8 over the length of a
  jitter record, the dense twins of section 27's ``fine`` and ``half`` jobs.
  With those two they make a square, sparse or dense streams at ``T/400`` or
  ``T/800`` and nothing else different. Across a row of it the solver changes
  and across a column the streams, read with the edge spectrum of
  ``edge_steps.near_carrier`` at one resolution.
* ``dense-a``, ``dense-b``, ``dense-c``: 24 realizations at ``T/400`` over the
  length of a phase record, one segment of 993 Hz ENBW each: the row's
  estimate on the dense streams.

Every job takes the fleet's ``simlong`` profile, whose unit bound holds the
slowest instance (:data:`CAMPAIGN`).

The commands are those of ``settled_records.py``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/dense_steps.py compose [job ...]
    ... dense_steps.py read <job> <job-id> [--workers N]
    ... dense_steps.py states [job ...] [--workers N]
    ... dense_steps.py summary

and one more runs on this host:

    ... dense_steps.py offsets [workers]

writes the noise around the carrier of every collected record (``OFFSETS``):
a jitter record whole and the first four segments of a phase record.
"""

from __future__ import annotations

import json
import math
import sys

import edge_steps as edges
import settled_records as base
from harness import noise

BUILD = base.BUILD.with_name("dense")
RECORD = base.HERE / "dense-steps-20261223.csv"
STATES = base.HERE / "dense-step-states-20261223.csv"
OFFSET = base.HERE / "dense-step-offsets-20261223.csv"
TRTOL = edges.FINE_TRTOL
REALIZATIONS = edges.REALIZATIONS
SPLITS = (400, 800)
PHASES = {"dense-a": range(1, 9), "dense-b": range(9, 17), "dense-c": range(17, 25)}


def split_unit(steps: int, realization: int) -> str:
    return f"dsplit_t{steps}_r{realization:02d}"


def dense_unit(realization: int) -> str:
    return f"phase_dense_t400_r{realization:02d}"


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: the every-source
    deck of section 26 on the dense streams and at ``trtol`` 1/16, over a
    jitter record at ``steps``, or over a phase record at ``T/400``."""
    recorded = base.unit_options()
    units = {split_unit(steps, r): dict(recorded[f"series_t{steps}_all"], shift=r * noise.REALIZATION_STRIDE,
                                        solver={"trtol": TRTOL}, dense=True)
             for steps in SPLITS for r in REALIZATIONS}
    units.update({dense_unit(r): dict(recorded[base.phase_unit(r)], steps=400, hold=base.HOLD_S[400],
                                     solver={"trtol": TRTOL}, dense=True)
                  for members in PHASES.values() for r in members})
    return units


JOBS = {"split-400": tuple(split_unit(400, r) for r in REALIZATIONS),
        "split-800": tuple(split_unit(800, r) for r in REALIZATIONS),
        **{job: tuple(dense_unit(r) for r in members) for job, members in PHASES.items()}}


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


# The square: (streams, maximum steps per cycle) and the unit of a realization
# in it. The sparse corners are section 27's ``fine`` and ``half`` jobs.
SQUARE = {("sparse", 400): edges.fine_unit, ("dense", 400): lambda r: split_unit(400, r),
          ("sparse", 800): lambda r: edges.pair_unit(800, r), ("dense", 800): lambda r: split_unit(800, r)}

# Every job takes the ``simlong`` profile. A ``T/800`` jitter record runs in
# 2424 to 2562 s on a c7i.4xlarge and was killed at the ``sim`` profile's 3460 s
# unit bound on an m6i.4xlarge (``klt-sim-4d46c4596754``), so the bounds hold
# the slowest instance the fleet assigns.
CAMPAIGN = base.Campaign(BUILD, JOBS, deck, (*base.FIELDS, "accepted", "rejected"), tuple(JOBS), base.reading)


def offsets(workers: int) -> None:
    """:func:`edge_steps.near_carrier` of every collected record."""
    records = [BUILD / job / "run" / unit / "jit.txt" for job, units in JOBS.items() for unit in units]
    fields = ("unit", "segments", "carrier_hz", *(f"{name}_{offset / 1e3:.0f}k_dbc_hz" for name in ("phase", "duty")
                                                   for offset in edges.OFFSETS_HZ))
    base.table(edges.near_carrier, [record for record in records if record.is_file()], fields, workers)


def around(rows: dict[str, dict], unit) -> dict | None:
    """The edge spectrum around the carrier of a group, from the realizations
    that have a record: their number, the range of their carriers and the
    power mean of every level."""
    found = [rows[unit(r)] for r in REALIZATIONS if unit(r) in rows]
    if not found:
        return None
    carriers = [float(row["carrier_hz"]) for row in found]
    powers = {key: sum(10 ** (float(row[key]) / 10) for row in found) / len(found)
              for key in found[0] if key.endswith("_dbc_hz")}
    return {"records": len(found), "carrier_hz": (min(carriers), max(carriers)),
            "dbc_hz": {key: 10 * math.log10(power) for key, power in powers.items()}}


def square(sparse: dict[str, dict], dense: dict[str, dict]) -> dict:
    """The four corners of the square and, in dB, the change from ``T/400`` to
    ``T/800`` on each kind of stream (``solver``) and the change from the
    sparse to the dense streams at each step (``streams``), for every level
    both corners report. A corner without a record leaves its differences
    out."""
    corners = {name: around(sparse if name[0] == "sparse" else dense, unit) for name, unit in SQUARE.items()}
    change = {}
    for streams in ("sparse", "dense"):
        pair = [corners[(streams, steps)] for steps in SPLITS]
        if all(pair):
            change[f"solver on {streams} streams"] = {k: pair[1]["dbc_hz"][k] - pair[0]["dbc_hz"][k]
                                                     for k in pair[0]["dbc_hz"]}
    for steps in SPLITS:
        pair = [corners[(streams, steps)] for streams in ("sparse", "dense")]
        if all(pair):
            change[f"streams at T/{steps}"] = {k: pair[1]["dbc_hz"][k] - pair[0]["dbc_hz"][k]
                                               for k in pair[0]["dbc_hz"]}
    return {"corners": corners, "change": change}


def present(rows: dict[str, dict], unit) -> dict[str, dict]:
    return {unit(r): rows[unit(r)] for r in REALIZATIONS if unit(r) in rows}


def summary() -> None:
    rows, states, near = base.recorded(RECORD), base.recorded(STATES), base.recorded(OFFSET)
    for streams, steps in SQUARE:
        if (found := present(near, SQUARE[(streams, steps)]) if streams == "dense" else
                present(base.recorded(edges.OFFSETS), SQUARE[(streams, steps)]) if edges.OFFSETS.is_file() else {}):
            print(f"around the carrier, {streams} streams at T/{steps}: "
                  f"{json.dumps(around(found, SQUARE[(streams, steps)]))}")
    for steps in SPLITS:
        if found := present(rows, lambda r, n=steps: split_unit(n, r)):
            print(f"period jitter, dense streams at T/{steps}: {json.dumps(edges.pooled_jitter(rows, found))}")
    if edges.OFFSETS.is_file():
        found = square(base.recorded(edges.OFFSETS), near)
        for name, levels in found["change"].items():
            print(f"{name}, T/400 to T/800 or sparse to dense (dB): {json.dumps({k: round(v, 2) for k, v in levels.items()})}")
    records = base.phase_records(rows, dense_unit)
    if len(records) > 1:
        pooled = noise.phase_ensemble(list(records.values()))
        units = [dense_unit(r) for r in records]
        jitter = edges.pooled_jitter({u: {"settled": "True", **rows[u]} for u in units}, units)
        settled = sum(base.steady(states[dense_unit(r)]) for r in records)
        print(f"phase noise, dense at T/400: {json.dumps(pooled)}, {settled} of {len(records)} records steady, by "
              f"realization { {r: round(10 * math.log10(x['s_phi'] / 2.0), 1) for r, x in records.items()} }; "
              f"filtered period RMS {json.dumps(jitter)}")
        earlier = base.phase_records(base.recorded(edges.RECORD), edges.phase_unit)
        if len(earlier) > 1:
            coarse = noise.phase_ensemble(list(earlier.values()))
            print(f"from T/200 (section 27) to T/400: {pooled['l_dbc_hz'] - coarse['l_dbc_hz']:.2f} dB")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "offsets":
        offsets(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    else:
        base.main(CAMPAIGN, summary, __doc__)
