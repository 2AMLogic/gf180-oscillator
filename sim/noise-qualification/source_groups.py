#!/usr/bin/env python3
"""The candidate's noise sources read by groups on the deck of the row's
``T/800`` records (README section 47): what each group of the injected
sources leaves in the mean of the two edges of CLK_OUT and in the period
jitter, beside the every-source records of section 29 that share their
sequences.

Section 38 found the ``T/800`` reading at +10 kHz to be the injected
sources' and 4.8 +- 0.5 dB above the -151.4 dBc/Hz section 31 computes for
the decks' content, and left where it is in the sources' transfer uncomputed.
Here the 48 held sources of the every-source deck are read in three groups,
each deck being section 29's ``split-800`` deck with nothing changed but
which sources it carries (:func:`seeded_pair.deck`'s ``only`` and
``crystal``): every source kept keeps its stream, shift and level, so a
group's record is the every-source record's twin in what it carries.

* ``chain``: the ten instances of the output chain, and no crystal source.
* ``stage``: the fifteen instances of the sustaining stage and its bias, and
  no crystal source.
* ``passives``: the two resistors and the crystal's own ``Rm``.

Two realizations of each, the twins of ``dsplit_t800_r01`` and ``r02``, on the
``simlong`` profile, one pool per group. Each record is read by the settling
check and the PERIOD-JITTER reading (``settled_records.reading``), by the
single bins around the carrier (``edge_steps.near_carrier``) and by the two
edges over the bands of section 33 (``plant_noise.edge_row``). ``summary``
pools each group beside the every-source records at the same realizations:
the share of the every-source power a group holds in every band and bin, the
remainder in quadrature, the same record by record over the twins, and the
period jitter's.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/source_groups.py compose [job ...]
    ... source_groups.py read <job> <job-id> [--workers N]
    ... source_groups.py collect [--workers N]
    ... source_groups.py verify [--workers N]
    ... source_groups.py offsets [workers]
    ... source_groups.py edges [workers]
    ... source_groups.py summary

and one deck of seconds on this host, a debug probe through ``klt sim``'s local backend:

    ... source_groups.py probe <unit>
"""

from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path
from typing import Callable

import amplitude_control as amplitude
import dense_steps as dense
import edge_steps as edges
import plant_noise as plant
import settled_records as base
import solver_search as solver
import sustaining_noise as sustaining
from harness import dut, noise

BUILD = dense.BUILD.with_name("groups")
RECORD = base.HERE / "source-groups-20261227.csv"
STATES = base.HERE / "source-groups-states-20261227.csv"
OFFSET = base.HERE / "source-groups-offsets-20261227.csv"
EDGE = base.HERE / "source-groups-edges-20261227.csv"
STEPS = 800
REALIZATIONS = (1, 2)
KINDS = ("chain", "stage", "passives")
# What section 31 computes for each group's sources as the decks inject them, at +10 kHz in dBc/Hz:
# the chain's white thermal noise at the edges with its 1/f noise at the period averages, the
# fifteen instances' 1/f noise through the carrier's shift with the thermal noise of the candidate
# in the motional branch, and the resistors' terminals with ``Rm``.
COMPUTED_DB = {"chain": -151.1, "stage": -172.12, "passives": -200.8}
CARRIER = 23_999_915.0


def groups() -> dict[str, tuple[str, ...]]:
    """The instances and resistors of each group, by the candidate's own names."""
    lines = dut.load_dut()
    chain = tuple(device["name"] for device in noise.buffer_devices(lines))
    stage = tuple(device["name"] for device in noise.dut_devices("\n".join([*lines, noise.X1_CARD]))
                  if device["name"] not in chain)
    return {"chain": chain, "stage": stage, "passives": ("xrbias", "xrf")}


def unit(kind: str, realization: int) -> str:
    return f"dgrp_t{STEPS}_{kind}_r{realization:02d}"


def kind_of(unit_id: str) -> str:
    return unit_id.split("_")[2]


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 29's
    ``split-800`` decks at realizations 1 and 2 with the sources of one group
    kept and the others' left out; the passives' deck keeps the crystal's
    source, the other two leave the crystal noiseless."""
    recorded = dense.unit_options()
    out = {}
    for kind, only in groups().items():
        for r in REALIZATIONS:
            out[unit(kind, r)] = dict(recorded[dense.split_unit(STEPS, r)], only=only, crystal=kind == "passives")
    return out


UNITS = tuple(unit_options())
JOBS = {f"groups-{kind}": tuple(unit(kind, r) for r in REALIZATIONS) for kind in KINDS}
TIMEOUT_S = {"chain": 3200.0, "stage": 3600.0, "passives": 1600.0}


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


def compose(jobs: list[str]) -> None:
    """Write every job's decks and its request, and dry-run it: one pool with
    a worker per deck on the ``simlong`` profile, each deck's timeout holding
    the every-source record's share of its sources on the slowest instance."""
    for job in jobs:
        out = BUILD / job
        members = JOBS[job]
        kind = members[0].split("_")[2]
        units = noise.compose(out / "decks", {name: (deck(name), TIMEOUT_S[kind]) for name in members})
        request = noise.klt_request(units, max_workers=len(units), image_profile=noise.KLT_IMAGE_PROFILE,
                                    job_timeout_s=base.LONG_JOB_S)
        path = out / "decks" / "batch.json"
        path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(path, out / "dry", "--backend", "batch", "--dry-run")
        print(job, plan.get("status"), json.dumps({u["id"]: noise._sha256(out / "decks" / u["deck"])[:16] for u in units}),
              flush=True)
        if not plan.get("dry_run") or plan.get("status") != "valid":
            raise SystemExit(f"{job}: the dry run is not valid: {plan}")


def read(job: str, job_id: str, workers: int = 2) -> None:
    """Attach a finished job and print its units' rows: the settling check, the
    PERIOD-JITTER reading and, for a phase record, the row's estimate. Nothing
    is launched, and a run already sealed here under another job id is refused."""
    request, run = BUILD / job / "decks" / "batch.json", BUILD / job / "run"
    sealed = run / noise.KLT_SEALED_REPORT
    report = (json.loads(sealed.read_text()) if sealed.is_file()
              else noise.klt_sim(request, run, "--backend", "batch", "--attach", job_id))
    held = report.get("environment", {}).get("remote", {}).get("job_id")
    if held != job_id:
        raise ValueError(f"{run} holds the run of job {held}, not of {job_id}: move it aside to attach another")
    units = noise.collected_units(report, run, request.parent)
    base.table(base.reading, [(name, unit, 0.5 * dut.NOMINAL.vdd) for name, unit in units.items()],
               (*base.FIELDS, "accepted", "rejected"), workers)


def edge_row(task: tuple) -> dict:
    """:func:`plant_noise.edge_row` of one record with its kind the group it carries and its step ``STEPS``."""
    name, record, digest = task
    row = plant.edge_row((name, record, None, 0.0, digest), base.HOLD_S[STEPS], STEPS)
    row["kind"] = kind_of(name)
    return row


def collected() -> list[tuple[str, Path]]:
    """Every unit of the pools whose run is sealed, with the path of its record: the fleet's, and a probe's
    on this host (``probe``) where the fleet has not run the unit."""
    found = [(name, BUILD / job / "run" / name / "jit.txt") for job in JOBS for name in JOBS[job]
             if (BUILD / job / "run" / noise.KLT_SEALED_REPORT).is_file()]
    return found + [(name, BUILD / "probe" / name / "run" / name / "jit.txt") for name in UNITS if name not in dict(found)
                    and (BUILD / "probe" / name / "run" / noise.KLT_SEALED_REPORT).is_file()]


def probe(unit_id: str) -> None:
    """Run one unit on this host through ``klt sim``'s local backend and print its row: a debug probe of
    one deck, composed and sealed as the fleet's units are. A seeded deck's record is the fleet's own for
    the same deck and the same engine (section 20), and ``collect`` reads it where the fleet has not
    run the unit."""
    out = BUILD / "probe" / unit_id
    path = out / "decks" / "batch.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (deck(unit_id), TIMEOUT_S[kind_of(unit_id)])})
        path.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(path, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    found = noise.collected_units(report, out / "run", path.parent)
    base.table(base.reading, [(unit_id, found[unit_id], 0.5 * dut.NOMINAL.vdd)], (*base.FIELDS, "accepted", "rejected"), 1)


def exports(found: list[tuple[str, Path]]) -> dict[str, dict]:
    """The verified units of the sealed runs ``found`` names, by id: every run directory among them is read
    from its sealed report once, each file held to the report's manifest (:func:`noise.collected_units`), and a
    unit of it that ``found`` does not name is left out."""
    wanted = dict(found)
    out = {}
    for run in dict.fromkeys(path.parent.parent for _, path in found):
        units = noise.collected_units(json.loads((run / noise.KLT_SEALED_REPORT).read_text()), run, run.parent / "decks")
        out.update((name, unit) for name, unit in units.items() if name in wanted)
    return out


def waveforms(units: dict[str, dict]) -> list[tuple[str, Path]]:
    """The units that passed, each with the path of its verified ``jit.txt``; a failed unit has no record to read."""
    return [(name, unit["directory"] / "jit.txt") for name, unit in units.items() if unit["status"] == "pass"]


def rows_of(function, tasks: list, fields: tuple[str, ...], workers: int) -> list[str]:
    """The CSV lines of ``function`` over ``tasks``, header first."""
    return solver.captured_table(lambda: base.table(function, tasks, fields, workers))


def reading_rows(units: dict[str, dict], workers: int) -> list[str]:
    tasks = [(name, unit, 0.5 * dut.NOMINAL.vdd) for name, unit in units.items()]
    return rows_of(base.reading, tasks, (*base.FIELDS, "accepted", "rejected"), workers)


def companions(rows: dict[str, dict]) -> tuple:
    """The three waveform tables: the path, the function, its fields and the task of one record."""
    offset_fields = ("unit", "segments", "carrier_hz", *(f"{name}_{offset / 1e3:.0f}k_dbc_hz" for name in ("phase", "duty")
                                                       for offset in edges.OFFSETS_HZ))
    return ((STATES, base.state, base.STATE_FIELDS, lambda name, record: record),
            (OFFSET, edges.near_carrier, offset_fields, lambda name, record: record),
            (EDGE, edge_row, plant.EDGE_FIELDS, lambda name, record: (name, record, rows[name]["jit_sha256"])))


def collect(workers: int = 2) -> None:
    """Add to the four tables the rows they do not hold yet: the settling row of every unit of a sealed run,
    failed ones included, and the waveform tables' rows of every passed one. Each table is completed on its own,
    so a retry after an interruption fills what is missing and writes no row twice. What was added is printed."""
    units = exports(collected())
    recorded = base.recorded(RECORD) if RECORD.is_file() else {}
    added = set()
    if fresh := {name: unit for name, unit in units.items() if name not in recorded}:
        solver.appended(RECORD, reading_rows(fresh, workers))
        added.update(fresh)
    rows = base.recorded(RECORD) if RECORD.is_file() else {}
    for name, unit in units.items():
        row = rows[name]
        if row["status"] != unit["status"] or (unit["status"] == "pass" and row["jit_sha256"] != unit["files"]["jit.txt"][:16]):
            raise ValueError(f"unit {name!r}: its recorded row is of another run than the sealed one")
    for path, function, fields, task in companions(rows):
        known = base.recorded(path) if path.is_file() else {}
        if new := [(name, record) for name, record in waveforms(units) if name not in known]:
            solver.appended(path, rows_of(function, [task(*item) for item in new], fields, workers))
            added.update(name for name, _ in new)
    print(*(("collected", *sorted(added)) if added else ("nothing to collect: every sealed run has its rows",)))


def verify(workers: int = 2) -> None:
    """Read every unit again from its verified export and hold the rows to the four committed tables, every
    column but the unit's wall time. Nothing is written; a missing unit or a differing row is an error."""
    units = exports(collected())
    if missing := [name for name in UNITS if name not in units]:
        raise SystemExit(f"no sealed run of {' '.join(missing)}")
    committed = base.recorded(RECORD)
    tables = [(RECORD, reading_rows(units, workers))]
    tables += [(path, rows_of(function, [task(*item) for item in waveforms(units)], fields, workers))
               for path, function, fields, task in companions(committed)]
    differing = []
    for path, lines in tables:
        held = base.recorded(path)
        for row in csv.DictReader(lines):
            old = held.get(row["unit"])
            if old is None or {**old, "unit_s": ""} != {**row, "unit_s": ""}:
                differing.append(f"{path.name}:{row['unit']}")
    if differing:
        raise SystemExit("differs from the archive: " + " ".join(differing))
    print(f"verified {len(units)} units against the four tables")


def offsets(workers: int) -> None:
    """:func:`edge_steps.near_carrier` of every passed record of the groups, from its verified export."""
    fields = companions({})[1][2]
    base.table(edges.near_carrier, [record for _, record in waveforms(exports(collected()))], fields, workers)


def edges_table(workers: int) -> None:
    """The two-edge rows of every passed record of the groups, from its verified export."""
    recorded = base.recorded(RECORD)
    base.table(edge_row, [(name, path, recorded[name]["jit_sha256"]) for name, path in waveforms(exports(collected()))
                          if name in recorded], plant.EDGE_FIELDS, workers)


def group(table: dict[str, dict], kind: str) -> dict[int, dict]:
    """A group's records by realization, those the table holds; a failed run's row is no record."""
    return {r: table[unit(kind, r)] for r in REALIZATIONS
            if unit(kind, r) in table and table[unit(kind, r)].get("status", "pass") == "pass"}


def every(table: dict[str, dict], kind: str) -> dict[int, dict]:
    """The every-source records of section 29 at the realizations a group has, by realization."""
    return {r: table[dense.split_unit(STEPS, r)] for r in group(table, kind)}


def pooled(rows: list[dict], key: str) -> tuple[float, float] | None:
    """The power mean in dBc/Hz of one level of a group of records and the standard error of their
    mean, or None for an empty group."""
    return plant.power_mean([float(row[key]) for row in rows]) if rows else None


def remainder_text(level: float) -> str:
    """A remainder in dBc/Hz as the record prints it: under zero where the group holds the whole."""
    return f"{level:8.2f}" if math.isfinite(level) else "under 0"


def remainder(total: float, part: float) -> float:
    """The level of what is left of a reading ``total`` in dBc/Hz once a group's ``part`` is taken out
    in power; minus infinity where the part is the whole."""
    power = 10.0 ** (total / 10.0) - 10.0 ** (part / 10.0)
    return 10.0 * math.log10(power) if power > 0.0 else -math.inf


def twins(pairs: list[tuple[float, float]]) -> dict:
    """The comparison record by record over the twins (:func:`amplitude_control.twins`)."""
    return amplitude.twins(pairs)


def levels(table: dict[str, dict], kind: str, key: str) -> dict:
    """One level of one group beside the every-source records at the same realizations, from a table that
    holds both (the group's rows keyed by its units and the every-source twins' by section 29's): the two
    power means with the standard errors of their means, the group's share of the every-source power, the
    remainder in quadrature, and the difference record by record over the twins."""
    a, b = group(table, kind), every(table, kind)
    x, y = pooled(list(a.values()), key), pooled(list(b.values()), key)
    out = {"records": len(a)}
    if not x or not y:
        return out
    out.update(group=x, every=y, share=10.0 ** ((x[0] - y[0]) / 10.0), difference_db=x[0] - y[0],
               difference_error_db=math.hypot(x[1], y[1]), remainder_db=remainder(y[0], x[0]))
    # Record by record, the group's level less its every-source twin's, as ``difference_db`` is.
    if pairs := [(float(b[r][key]), float(a[r][key])) for r in a]:
        out["twins"] = twins(pairs)
    return out


def jitter(table: dict[str, dict], kind: str) -> dict | None:
    """The PERIOD-JITTER reading of a group beside the every-source records at the same
    realizations: the pooled filtered period RMS of each with its standard error, the share of
    the every-source variance the group holds, the remainder in quadrature, and the white floor
    each implies (:func:`sustaining_noise.floor`) at ``CARRIER``."""
    a, b = group(table, kind), every(table, kind)
    if not a or not b:
        return None
    x, y = edges.pooled_jitter(a, list(a)), edges.pooled_jitter(b, list(b))
    variance = y["rms_ps"] ** 2 - x["rms_ps"] ** 2
    return {"group": x, "every": y, "share": x["rms_ps"] ** 2 / y["rms_ps"] ** 2,
            "remainder_ps": math.sqrt(variance) if variance > 0.0 else 0.0,
            "floor_db": {"group": sustaining.floor(x["rms_ps"], CARRIER), "every": sustaining.floor(y["rms_ps"], CARRIER)}}


def summary() -> None:
    rows = base.recorded(RECORD) if RECORD.is_file() else {}
    near = base.recorded(OFFSET) if OFFSET.is_file() else {}
    bands = base.recorded(EDGE) if EDGE.is_file() else {}
    dense_rows = base.recorded(dense.RECORD)
    dense_near = base.recorded(dense.OFFSET) if dense.OFFSET.is_file() else {}
    dense_bands = base.recorded(plant.EDGES) if plant.EDGES.is_file() else {}
    if not rows:
        raise SystemExit("no record of the groups yet")
    for kind in KINDS:
        found = group(rows, kind)
        if not found:
            print(f"{kind}: no record")
            continue
        print(f"{kind}: {len(found)} record(s), " + "; ".join(
            f"r{r}: settled {row['settled']}, period change {row['period_change_ppm']} ppm, swing {row['swing_v']} V, "
            f"motional {row['irms_ma']} mA, raw {row['raw_rms_ps']} ps, filtered {row['filtered_rms_ps']} ps, {row['unit_s']} s"
            for r, row in found.items()))
        if (j := jitter({**dense_rows, **rows}, kind)):
            print(f"   period jitter: group {j['group']['rms_ps']:.4f} +- {j['group']['standard_error_ps']:.4f} ps, every source "
                  f"{j['every']['rms_ps']:.4f} +- {j['every']['standard_error_ps']:.4f} ps; share of the variance "
                  f"{j['share']:.4f}, remainder {j['remainder_ps']:.4f} ps; white floor {j['floor_db']['group']:.2f} and "
                  f"{j['floor_db']['every']:.2f} dBc/Hz")
        for offset in edges.OFFSETS_HZ:
            if (l := levels({**dense_near, **near}, kind, f"phase_{offset / 1e3:.0f}k_dbc_hz")) and "group" in l:
                print(f"   +{offset / 1e3:.0f} kHz: group {l['group'][0]:.2f} +- {l['group'][1]:.2f}, every {l['every'][0]:.2f} +- "
                      f"{l['every'][1]:.2f} dBc/Hz; share {l['share']:.3f}, remainder {remainder_text(l['remainder_db'])}")
        for band, _, _ in plant.BANDS:
            for key in plant.SEQUENCES:
                name = f"band_{key}_{band}_dbc_hz"
                if (l := levels({**dense_bands, **bands}, kind, name)) and "group" in l:
                    line = (f"   {band:>5} {key:11s} group {l['group'][0]:8.2f} +- {l['group'][1]:4.2f}   every {l['every'][0]:8.2f} +- "
                            f"{l['every'][1]:4.2f}   share {l['share']:.3f}   remainder {remainder_text(l['remainder_db']):>8s}")
                    if "twins" in l:
                        line += f"   twins {l['twins']['change_db']:+6.2f} +- {l['twins']['change_error_db']:4.2f}"
                    if key == "fundamental" and band == "7k":
                        line += f"   computed {COMPUTED_DB[kind]:.1f}, group over computed {l['group'][0] - COMPUTED_DB[kind]:+.2f}"
                    print(line)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("compose").add_argument("jobs", nargs="*", metavar="job", help=" ".join(JOBS))
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=JOBS)
    reader.add_argument("job_id")
    reader.add_argument("--workers", type=int, default=2)
    for name in ("collect", "verify"):
        commands.add_parser(name).add_argument("--workers", type=int, default=2)
    for name in ("offsets", "edges"):
        commands.add_parser(name).add_argument("workers", nargs="?", type=int, default=2)
    prober = commands.add_parser("probe")
    prober.add_argument("unit", choices=UNITS)
    commands.add_parser("summary")
    args = parser.parse_args()
    if args.command == "compose":
        compose(args.jobs or list(JOBS))
    elif args.command == "read":
        read(args.job, args.job_id, args.workers)
    elif args.command == "collect":
        collect(args.workers)
    elif args.command == "verify":
        verify(args.workers)
    elif args.command == "offsets":
        offsets(args.workers)
    elif args.command == "edges":
        edges_table(args.workers)
    elif args.command == "probe":
        probe(args.unit)
    else:
        summary()


if __name__ == "__main__":
    main()
