#!/usr/bin/env python3
"""The sustaining stage's fifteen instances read in three sets on the deck of
section 47's ``stage`` records (README section 48): which of them carries the
period jitter the stage's sources add, and which the pulse-width modulation
of CLK_OUT at +10 kHz.

Section 47 read the candidate's 48 held sources in three groups and found
the output chain's sources to hold five sixths of the PERIOD-JITTER reading
and nothing of the row's quantity above their white floor, and the sustaining
stage's to hold the rest: 0.7558 ps of filtered period RMS, the mean of the
two edges at -150.47 dBc/Hz from 7 to 20 kHz (21.65 dB over what section 31
computes for them) and each edge alone at -133.5, against their mean. Here
the fifteen instances of the stage and its bias are read in three sets, each
deck being section 47's ``stage`` deck with nothing changed but which of its
instances carry their sources (:func:`seeded_pair.deck`'s ``only`` and
``crystal``): every source kept keeps its stream, shift and level, so a
set's record is the stage record's twin in what it carries.

* ``pair``: the differential pair ``mdp1`` and ``mdp2`` with its tail current
  source ``mtail`` and its mirror load ``mlm`` and ``mlr`` (10 sources).
* ``bias``: the bias and reference network, ``mnm``, ``mnbd`` and ``mpbd``
  with ``miref`` and the diode ``mref`` that make ``vref`` (10 sources).
* ``enable``: the five enable devices ``menn``, ``menp``, ``menip``,
  ``menin`` and ``mpdn`` (6 sources).

Two realizations of each, the twins of ``dsplit_t800_r01`` and ``r02`` and
of section 47's ``dgrp_t800_stage_r01`` and ``r02``, on the ``sim`` profile
(its decks fit the profile's ceiling), one pool per set. Each record is read by the settling check and the
PERIOD-JITTER reading (``settled_records.reading``), by the single bins
around the carrier (``edge_steps.near_carrier``) and by the two edges over
the bands of section 33 (``plant_noise.edge_row``). ``summary`` pools each
set beside the stage's records at the same realizations and beside the
every-source ones: the share of the stage's power a set holds in every band
and bin, the remainder in quadrature, the same record by record over the
twins, the period jitter's, and what section 31 computes for the set's
sources in the crystal's phase at +10 kHz.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/stage_groups.py compose [job ...]
    ... stage_groups.py read <job> <job-id> [--workers N]
    ... stage_groups.py collect [--workers N]
    ... stage_groups.py verify [--workers N]
    ... stage_groups.py offsets [workers]
    ... stage_groups.py edges [workers]
    ... stage_groups.py computed
    ... stage_groups.py summary

and one deck of seconds on this host, a debug probe through ``klt sim``'s local backend:

    ... stage_groups.py probe <unit>
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import driver_noise as driver
import edge_steps as edges
import plant_noise as plant
import settled_records as base
import solver_search as solver
import source_groups as groups
import sustaining_noise as sustaining
from harness import dut, noise

BUILD = groups.dense.BUILD.with_name("stage")
RECORD = base.HERE / "stage-groups-20261227.csv"
STATES = base.HERE / "stage-groups-states-20261227.csv"
OFFSET = base.HERE / "stage-groups-offsets-20261227.csv"
EDGE = base.HERE / "stage-groups-edges-20261227.csv"
STEPS = groups.STEPS
REALIZATIONS = groups.REALIZATIONS
KINDS = ("pair", "bias", "enable")
CARRIER = groups.CARRIER
SETS = {"pair": ("mdp1", "mdp2", "mtail", "mlm", "mlr"),
        "bias": ("mnm", "mnbd", "mpbd", "miref", "mref"),
        "enable": ("menn", "menp", "menip", "menin", "mpdn")}


def groups_of_stage() -> dict[str, tuple[str, ...]]:
    """The instances of each set, by the candidate's own names: a partition of section 47's
    ``stage`` group."""
    stage = groups.groups()["stage"]
    found = dict(SETS)
    if sorted(name for only in found.values() for name in only) != sorted(stage):
        raise ValueError(f"the sets {found} do not partition the stage's instances {stage}")
    return found


def unit(kind: str, realization: int) -> str:
    return f"dsub_t{STEPS}_{kind}_r{realization:02d}"


def kind_of(unit_id: str) -> str:
    return unit_id.split("_")[2]


def stage_unit(realization: int) -> str:
    """Section 47's record of the stage's fifteen instances at a realization."""
    return groups.unit("stage", realization)


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 29's
    ``split-800`` decks at realizations 1 and 2 with the sources of one set of
    the stage's instances kept and every other source left out, the crystal
    noiseless under them."""
    recorded = groups.dense.unit_options()
    out = {}
    for kind, only in groups_of_stage().items():
        for r in REALIZATIONS:
            out[unit(kind, r)] = dict(recorded[groups.dense.split_unit(STEPS, r)], only=only, crystal=False)
    return out


UNITS = tuple(unit_options())
JOBS = {f"stage-{kind}": tuple(unit(kind, r) for r in REALIZATIONS) for kind in KINDS}
# The ``sim`` profile, whose whole-job ceiling is ``base.JOB_S``: a set's deck carries a third of the
# stage's 26 sources, which ran 2109 to 2206 s on an m6i.4xlarge (section 47), and section 47's cost of
# about 60 s a source over a 750 s deck puts a set's at 1100 to 1400 s. The fleet's ``simlong`` slice
# (64 vCPU) was full when these were submitted and the ``sim`` one had room.
PROFILE = "sim"
TIMEOUT_S = {"pair": 3000.0, "bias": 3000.0, "enable": 2400.0}


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


def compose(jobs: list[str]) -> None:
    """Write every job's decks and its request, and dry-run it: one pool with
    a worker per deck on the ``sim`` profile, its wall bound the profile's ceiling."""
    for job in jobs:
        out = BUILD / job
        members = JOBS[job]
        kind = members[0].split("_")[2]
        units = noise.compose(out / "decks", {name: (deck(name), TIMEOUT_S[kind]) for name in members})
        request = noise.klt_request(units, max_workers=len(units), image_profile=PROFILE, job_timeout_s=base.JOB_S)
        path = out / "decks" / "batch.json"
        path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(path, out / "dry", "--backend", "batch", "--dry-run")
        print(job, plan.get("status"), json.dumps({u["id"]: noise._sha256(out / "decks" / u["deck"])[:16] for u in units}),
              flush=True)
        if not plan.get("dry_run") or plan.get("status") != "valid":
            raise SystemExit(f"{job}: the dry run is not valid: {plan}")


def read(job: str, job_id: str, workers: int = 2) -> None:
    """Attach a finished job and print its units' rows: the settling check and the
    PERIOD-JITTER reading. Nothing is launched, and a run already sealed here under
    another job id is refused."""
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
    return ((STATES, base.state, base.STATE_FIELDS, lambda name, record: record),
            (OFFSET, edges.near_carrier, groups.companions({})[1][2], lambda name, record: record),
            (EDGE, groups.edge_row, plant.EDGE_FIELDS, lambda name, record: (name, record, rows[name]["jit_sha256"])))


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
    """:func:`edge_steps.near_carrier` of every passed record of the sets, from its verified export."""
    fields = companions({})[1][2]
    base.table(edges.near_carrier, [record for _, record in waveforms(exports(collected()))], fields, workers)


def edges_table(workers: int) -> None:
    """The two-edge rows of every passed record of the sets, from its verified export."""
    recorded = base.recorded(RECORD)
    base.table(groups.edge_row, [(name, path, recorded[name]["jit_sha256"]) for name, path in waveforms(exports(collected()))
                                 if name in recorded], plant.EDGE_FIELDS, workers)


def set_of(table: dict[str, dict], kind: str) -> dict[int, dict]:
    """A set's records by realization, those the table holds; a failed run's row is no record."""
    return {r: table[unit(kind, r)] for r in REALIZATIONS
            if unit(kind, r) in table and table[unit(kind, r)].get("status", "pass") == "pass"}


def twins_of(table: dict[str, dict], kind: str, companion: str) -> dict[int, dict]:
    """The records a set is read beside, at the realizations it has: section 47's ``stage`` record or section 29's
    every-source record (``every``)."""
    name = {"stage": stage_unit, "every": lambda r: groups.dense.split_unit(STEPS, r)}[companion]
    return {r: table[name(r)] for r in set_of(table, kind)}


def pooled(rows: list[dict], key: str) -> tuple[float, float] | None:
    """The power mean in dBc/Hz of one level of a set of records and the standard error of their
    mean, or None for an empty set."""
    return plant.power_mean([float(row[key]) for row in rows]) if rows else None


def against(rows: list[dict], beside: list[dict], key: str, companion: str) -> dict:
    """One level of a set beside its companion's records at the same realizations: the two power means with
    the standard errors of their means, the set's share of the companion's power, the remainder in quadrature,
    and the difference record by record over the twins."""
    out = {"records": len(rows)}
    if not rows or not beside:
        return out
    x, y = pooled(rows, key), pooled(beside, key)
    out.update(group=x, **{companion: y}, share=10.0 ** ((x[0] - y[0]) / 10.0), difference_db=x[0] - y[0],
               difference_error_db=math.hypot(x[1], y[1]), remainder_db=groups.remainder(y[0], x[0]))
    out["twins"] = groups.twins([(float(b[key]), float(a[key])) for a, b in zip(rows, beside)])
    return out


def levels(table: dict[str, dict], kind: str, key: str, companion: str = "stage") -> dict:
    """One level of one set beside section 47's ``stage`` records (``companion="stage"``) or the every-source
    ones (``"every"``) at the same realizations, from a table that holds both."""
    a, b = set_of(table, kind), twins_of(table, kind, companion)
    return against([a[r] for r in a], [b[r] for r in a], key, companion)


def jitter(table: dict[str, dict], kind: str, companion: str = "stage") -> dict | None:
    """The PERIOD-JITTER reading of a set beside its companion's records at the same realizations: the pooled
    filtered period RMS of each with its standard error, the set's share of the companion's variance, the
    remainder in quadrature, and the white floor each implies (:func:`sustaining_noise.floor`) at ``CARRIER``."""
    a, b = set_of(table, kind), twins_of(table, kind, companion)
    if not a or not b:
        return None
    x, y = edges.pooled_jitter(a, list(a)), edges.pooled_jitter(b, list(b))
    variance = y["rms_ps"] ** 2 - x["rms_ps"] ** 2
    return {"group": x, companion: y, "share": x["rms_ps"] ** 2 / y["rms_ps"] ** 2,
            "remainder_ps": math.sqrt(variance) if variance > 0.0 else 0.0,
            "floor_db": {"group": sustaining.floor(x["rms_ps"], CARRIER), companion: sustaining.floor(y["rms_ps"], CARRIER)}}


def computed_instances() -> dict[str, dict[str, float]]:
    """What section 31 computes for each of the stage's fifteen instances as the decks inject it, at +10 kHz
    in the crystal's phase: the thermal noise of the candidate in the motional branch per instance
    (``sustaining-noise-20261223.csv`` at ``CARRIER``) and the 1/f noise through the carrier's shift per
    instance (:func:`driver_noise.sensitivity` over ``driver-current-20261223.csv`` and the period-average
    1/f PSD of ``switching-sources.json``), by the instance's name."""
    thermal = sustaining.recorded()[int(CARRIER)][noise.OFFSET]
    rows = driver.recorded()
    reference = [float(v) for v in rows["driver_ref"]["block_period_ps"].split()]
    sources = {d["name"]: d for d in json.loads((base.HERE / "switching-sources.json").read_text())["devices"]}
    flicker = {}
    for name in driver.ports():
        plus, minus = rows[driver.unit(name, 1)], rows[driver.unit(name, -1)]
        found = driver.sensitivity(reference, [float(v) for v in plus["block_period_ps"].split()],
                                   [float(v) for v in minus["block_period_ps"].split()], driver.current(name))
        flicker[name] = driver.phase_noise(found["k_hz_per_a"], sources[name]["flicker_at_offset"])
    return {"thermal": {name: thermal[name]["l_dbc_hz"] for name in flicker}, "flicker": flicker}


def summed(instances: dict[str, dict[str, float]], names: tuple[str, ...]) -> dict[str, float]:
    """A set of instances' two computed totals, each the power sum over the set, and the two together."""
    white = 10.0 * math.log10(sum(10.0 ** (instances["thermal"][name] / 10.0) for name in names))
    red = 10.0 * math.log10(sum(10.0 ** (instances["flicker"][name] / 10.0) for name in names))
    return {"thermal_dbc_hz": white, "flicker_dbc_hz": red,
            "together_dbc_hz": 10.0 * math.log10(10.0 ** (white / 10.0) + 10.0 ** (red / 10.0))}


def computed() -> dict[str, dict]:
    """What section 31 computes for the sources of each set (:func:`computed_instances` summed over it) and
    the two together."""
    instances = computed_instances()
    return {kind: summed(instances, names) for kind, names in groups_of_stage().items()}


def summary() -> None:
    rows = base.recorded(RECORD) if RECORD.is_file() else {}
    near = base.recorded(OFFSET) if OFFSET.is_file() else {}
    bands = base.recorded(EDGE) if EDGE.is_file() else {}
    # Section 47's records of the three groups and section 29's every-source ones, keyed by their units.
    group_rows, group_near, group_bands = base.recorded(groups.RECORD), base.recorded(groups.OFFSET), base.recorded(groups.EDGE)
    dense_rows, dense_near, dense_bands = base.recorded(groups.dense.RECORD), base.recorded(groups.dense.OFFSET), base.recorded(plant.EDGES)
    tables = {name: ({**dense, **group, **mine} if dense else {**group, **mine})
              for name, dense, group, mine in (("rows", dense_rows, group_rows, rows), ("near", dense_near, group_near, near),
                                                ("bands", dense_bands, group_bands, bands))}
    if not rows:
        raise SystemExit("no record of the sets yet")
    every_table = {**dense_rows, **group_rows, **rows}
    for kind in KINDS:
        found = set_of(rows, kind)
        if not found:
            print(f"{kind}: no record")
            continue
        print(f"{kind}: {len(found)} record(s), " + "; ".join(
            f"r{r}: settled {row['settled']}, period change {row['period_change_ppm']} ppm, swing {row['swing_v']} V, "
            f"motional {row['irms_ma']} mA, raw {row['raw_rms_ps']} ps, filtered {row['filtered_rms_ps']} ps, {row['unit_s']} s"
            for r, row in found.items()))
        for companion in ("stage", "every"):
            if (j := jitter(every_table, kind, companion)):
                print(f"   period jitter beside {companion}: set {j['group']['rms_ps']:.4f} +- {j['group']['standard_error_ps']:.4f} ps, "
                      f"{companion} {j[companion]['rms_ps']:.4f} +- {j[companion]['standard_error_ps']:.4f} ps; share of the variance "
                      f"{j['share']:.4f}, remainder {j['remainder_ps']:.4f} ps; white floor {j['floor_db']['group']:.2f} and "
                      f"{j['floor_db'][companion]:.2f} dBc/Hz")
        for offset in edges.OFFSETS_HZ:
            for companion in ("stage", "every"):
                if (l := levels(tables["near"], kind, f"phase_{offset / 1e3:.0f}k_dbc_hz", companion)) and "group" in l:
                    print(f"   +{offset / 1e3:.0f} kHz beside {companion}: set {l['group'][0]:.2f} +- {l['group'][1]:.2f}, "
                          f"{companion} {l[companion][0]:.2f} +- {l[companion][1]:.2f} dBc/Hz; share {l['share']:.3f}, remainder "
                          f"{groups.remainder_text(l['remainder_db'])}, twins {l['twins']['change_db']:+.2f} +- {l['twins']['change_error_db']:.2f}")
        for band, _, _ in plant.BANDS:
            for key in plant.SEQUENCES:
                name = f"band_{key}_{band}_dbc_hz"
                for companion in ("stage", "every"):
                    if (l := levels(tables["bands"], kind, name, companion)) and "group" in l:
                        line = (f"   {band:>5} {key:11s} beside {companion:5s} set {l['group'][0]:8.2f} +- {l['group'][1]:4.2f}   "
                                f"{companion} {l[companion][0]:8.2f} +- {l[companion][1]:4.2f}   share {l['share']:.3f}   remainder "
                                f"{groups.remainder_text(l['remainder_db']):>8s}")
                        if "twins" in l:
                            line += f"   twins {l['twins']['change_db']:+6.2f} +- {l['twins']['change_error_db']:4.2f}"
                        if key == "fundamental" and band == "7k" and companion == "stage":
                            c = computed()[kind]["together_dbc_hz"]
                            line += f"   computed {c:.2f}, set over computed {l['group'][0] - c:+.2f}"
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
        commands.add_parser(name).add_argument("workers", type=int, nargs="?", default=2)
    commands.add_parser("computed")
    commands.add_parser("summary")
    prober = commands.add_parser("probe")
    prober.add_argument("unit_id", choices=UNITS)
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
    elif args.command == "computed":
        print(json.dumps(computed(), indent=1))
    elif args.command == "summary":
        summary()
    else:
        probe(args.unit_id)


if __name__ == "__main__":
    main()
