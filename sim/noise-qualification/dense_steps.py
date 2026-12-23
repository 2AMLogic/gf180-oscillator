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

and two more run on this host:

    ... dense_steps.py offsets [workers]
    ... dense_steps.py failed <job> <job-id> [--workers N]

``offsets`` writes the noise around the carrier of every collected record
(:data:`OFFSETS`): a jitter record whole and the first four segments of a
phase record. ``failed`` attaches to a job the fleet ended at a unit bound
and writes one row per unit from the runner's own record of it
(:data:`FAILED`): ``klt`` refuses the report of a job whose engine printed no
version, and the unit directories it collected before that are what is left
to read.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import edge_steps as edges
import settled_records as base
from harness import noise

BUILD = base.BUILD.with_name("dense")
RECORD = base.HERE / "dense-steps-20261223.csv"
STATES = base.HERE / "dense-step-states-20261223.csv"
OFFSET = base.HERE / "dense-step-offsets-20261223.csv"
FAILED = base.HERE / "dense-failed-units-20261223.csv"
TRTOL = edges.FINE_TRTOL
REALIZATIONS = edges.REALIZATIONS
SPLITS = (400, 800)
PHASES = {"dense-a": range(1, 9), "dense-b": range(9, 17), "dense-c": range(17, 25)}
# The last time ngspice printed in a killed unit's output stream. A stream
# can lose its tail to buffering, so that time is a lower bound.
REFERENCE = re.compile(r"Reference value :\s+([\d.e+-]+)")
FAILED_FIELDS = ("unit", "status", "timed_out", "unit_s", "deck_sha256", "reached_s", "share")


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
    that have a record: their number, the range of their carriers, the power
    mean of every level and, in dB, the scatter of the record values as the
    standard error of their mean (``standard_error_db``; zero for one
    record, which has none to scatter)."""
    found = [rows[unit(r)] for r in REALIZATIONS if unit(r) in rows]
    if not found:
        return None
    carriers = [float(row["carrier_hz"]) for row in found]
    keys = [key for key in found[0] if key.endswith("_dbc_hz")]
    powers = {key: sum(10 ** (float(row[key]) / 10) for row in found) / len(found) for key in keys}
    error = {}
    for key in keys:
        levels = [float(row[key]) for row in found]
        mean = sum(levels) / len(levels)
        error[key] = math.sqrt(sum((x - mean) ** 2 for x in levels) / (len(levels) - 1) / len(levels)) if len(levels) > 1 else 0.0
    return {"records": len(found), "carrier_hz": (min(carriers), max(carriers)),
            "dbc_hz": {key: 10 * math.log10(power) for key, power in powers.items()}, "standard_error_db": error}


def square(sparse: dict[str, dict], dense: dict[str, dict]) -> dict:
    """The four corners of the square and, in dB, the change from ``T/400`` to
    ``T/800`` on each kind of stream (``solver``) and the change from the
    sparse to the dense streams at each step (``streams``), for every level
    both corners report, each with the standard error of its difference
    (``change_error_db``, the two corners' in quadrature). A corner without a
    record leaves its differences out."""
    corners = {name: around(sparse if name[0] == "sparse" else dense, unit) for name, unit in SQUARE.items()}
    change, error = {}, {}
    for streams in ("sparse", "dense"):
        pair = [corners[(streams, steps)] for steps in SPLITS]
        if all(pair):
            name = f"solver on {streams} streams"
            change[name] = {k: pair[1]["dbc_hz"][k] - pair[0]["dbc_hz"][k] for k in pair[0]["dbc_hz"]}
            error[name] = {k: math.hypot(*(p["standard_error_db"][k] for p in pair)) for k in change[name]}
    for steps in SPLITS:
        pair = [corners[(streams, steps)] for streams in ("sparse", "dense")]
        if all(pair):
            name = f"streams at T/{steps}"
            change[name] = {k: pair[1]["dbc_hz"][k] - pair[0]["dbc_hz"][k] for k in pair[0]["dbc_hz"]}
            error[name] = {k: math.hypot(*(p["standard_error_db"][k] for p in pair)) for k in change[name]}
    return {"corners": corners, "change": change, "change_error_db": error}


def present(rows: dict[str, dict], unit) -> dict[str, dict]:
    return {unit(r): rows[unit(r)] for r in REALIZATIONS if unit(r) in rows}


def pair(rows: dict[str, dict], steps: tuple[int, int] = SPLITS) -> dict | None:
    """The draft's halved-step comparison (:func:`noise.step_convergence`) of
    the PERIOD-JITTER readings on the dense streams pooled at two steps, or
    none where a step has no record."""
    pooled = [edges.pooled_jitter(found, list(found)) if (found := present(rows, lambda r, n=s: split_unit(n, r))) else None
              for s in steps]
    if not all(pooled):
        return None
    return noise.step_convergence(*[{"settled": p["settled"], "jitter": {"rms_ps": p["rms_ps"], "status": "incomplete"}}
                                    for p in pooled])


def failed_unit(task: tuple[str, Path, str]) -> dict:
    """The ``failed`` row of one unit a failed job came back into, from the
    runner's own ``unit.json``: its status and time, the SHA-256 of the deck
    it ran (refused unless that is the composed deck) and, from what the
    engine printed before it was killed, the last time it reached and its
    share of the deck's transient."""
    name, directory, composed = task
    result = json.loads((directory / "unit.json").read_text())["result"]
    digest = result["deck_sha256"]
    if digest[:16] != composed[:16]:
        raise ValueError(f"unit {name!r}: ran deck {digest[:16]}, not the composed {composed[:16]}")
    deck = (directory / result["deck"]).read_text()
    tstop = float(re.search(r"^tran\s+\S+\s+(\S+)", deck, flags=re.M).group(1))
    row = {"unit": name, "status": result["status"], "timed_out": str(result["timed_out"]), "unit_s": result["duration_s"],
           "deck_sha256": digest[:16], "reached_s": "", "share": ""}
    stream = directory / Path(result.get("stdout") or "stdout.bin").name
    values = REFERENCE.findall(stream.read_text(errors="replace")) if stream.is_file() else []
    if values:
        row.update(reached_s=f"{float(values[-1]):.6g}", share=f"{float(values[-1]) / tstop:.4f}")
    return row


def failed(job: str, job_id: str, workers: int = 2) -> None:
    """Attach to ``job_id`` once, into ``failed-<job id>`` beside the job, and
    print its units' rows. ``klt`` collects a job's units and then exits with
    ``engine_version_unmet`` for one whose engine printed no version to pin,
    its refusal on stderr; a job it reads whole is ``read``'s."""
    request, out = BUILD / job / "decks" / "batch.json", BUILD / job / f"failed-{job_id}"
    if not out.is_dir():
        done = subprocess.run([noise.KLT, "sim", str(request), "--backend", "batch", "--attach", job_id, "-o", str(out),
                               "--format", "json"], capture_output=True, text=True, check=False)
        document = done.stdout if done.stdout.lstrip().startswith("{") else done.stderr
        error = json.loads(document).get("error") if document.lstrip().startswith("{") else None
        if done.returncode == 0:
            raise SystemExit(f"{job_id} is read whole; use `read {job} {job_id}`")
        if not out.is_dir() or not error or error.get("code") != "engine_version_unmet":
            raise SystemExit(f"{job_id}: klt sim --attach exited {done.returncode}: "
                             f"{done.stdout[-800:]}{done.stderr[-800:]}")
    base.table(failed_unit, [(name, out / name, hashlib.sha256(deck(name).encode()).hexdigest()) for name in JOBS[job]],
               FAILED_FIELDS, workers)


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
    if compared := pair(rows):
        print(f"period jitter, dense streams, T/{SPLITS[0]} to T/{SPLITS[-1]}: {json.dumps(compared)}")
    if edges.OFFSETS.is_file():
        found = square(base.recorded(edges.OFFSETS), near)
        for name, levels in found["change"].items():
            print(f"{name}, T/400 to T/800 or sparse to dense (dB): {json.dumps({k: round(v, 2) for k, v in levels.items()})} "
                  f"+- {json.dumps({k: round(v, 2) for k, v in found['change_error_db'][name].items()})}")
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
    elif len(sys.argv) == 4 and sys.argv[1] == "failed" and sys.argv[2] in JOBS:
        failed(sys.argv[2], sys.argv[3])
    else:
        base.main(CAMPAIGN, summary, __doc__)
