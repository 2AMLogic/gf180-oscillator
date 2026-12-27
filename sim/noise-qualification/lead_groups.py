#!/usr/bin/env python3
"""The three leads of the bias network read in two sets on the deck of
section 49's ``leads`` records (README section 50): within the leads, whose
sources section 49 found to be the pulse-width modulation of CLK_OUT, whether
the modulation is the NMOS bias branch's or the PMOS diode's.

Section 49 read the bias and reference network's five instances in two sets
and found the three leads' sources (``mnm``, ``mnbd`` and ``mpbd``) to hold
the modulation: each edge of CLK_OUT from 7 to 20 kHz at -133.27 and
-132.28 dBc/Hz against the network's -134.21 and -132.48, three quarters of
its period jitter (0.5907 ps of 0.6760). Its AC bench puts the noise the
three give ``vref`` at +10 kHz at 1.47e-13, 1.07e-13 and 0.08e-13 V^2/Hz: the
PMOS diode's 15 dB under the other two together. Section 49's item 2 asks
whether the decks read that split. Here the three are read in two sets, each
deck being section 49's ``leads`` deck with nothing changed but which of its
instances carry their sources (:func:`seeded_pair.deck`'s ``only`` and
``crystal``): every source kept keeps its stream, shift and level, so a set's
record is the leads' twin in what it carries.

* ``nmirror``: the NMOS mirror ``mnm`` and its diode ``mnbd``, the bias branch
  that sets the current (4 sources).
* ``pdiode``: the PMOS diode ``mpbd`` the branch feeds, which mirrors the
  current into the pair's tail and load and into the reference (2 sources).

Two realizations of each, the twins of ``dbn_t800_leads_r01`` and ``r02``, on
the ``sim`` profile, one pool per set. Each record is read by the settling
check and the PERIOD-JITTER reading (``settled_records.reading``), by the
single bins around the carrier (``edge_steps.near_carrier``) and by the two
edges over the bands of section 33 (``plant_noise.edge_row``). ``summary``
pools each set beside the leads' records at the same realizations
(``leads``), beside section 48's bias network's (``bias``) and beside the
every-source ones (``every``): the share of the companion's power a set holds
in every band and bin, the remainder in quadrature, the same record by record
over the twins, the period jitter's, what section 31 computes for the set's
sources in the crystal's phase at +10 kHz (``computed``) and what section 49's
path predicts for each sequence at +10 kHz and +30 kHz (``predicted``).

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/lead_groups.py compose [job ...]
    ... lead_groups.py read <job> <job-id> [--workers N]
    ... lead_groups.py collect [--workers N]
    ... lead_groups.py verify [--workers N]
    ... lead_groups.py offsets [workers]
    ... lead_groups.py edges [workers]
    ... lead_groups.py computed
    ... lead_groups.py predicted
    ... lead_groups.py summary

and one deck of seconds on this host, a debug probe through ``klt sim``'s local backend:

    ... lead_groups.py probe <unit>
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import bias_groups as leads
import driver_noise as driver
import edge_steps as edges
import plant_noise as plant
import settled_records as base
import solver_search as solver
import source_groups as groups
import stage_groups as stage
import sustaining_noise as sustaining
import vref_path as path
from harness import dut, noise

BUILD = groups.dense.BUILD.with_name("leads")
RECORD = base.HERE / "lead-groups-20261227.csv"
STATES = base.HERE / "lead-groups-states-20261227.csv"
OFFSET = base.HERE / "lead-groups-offsets-20261227.csv"
EDGE = base.HERE / "lead-groups-edges-20261227.csv"
STEPS = groups.STEPS
REALIZATIONS = groups.REALIZATIONS
KINDS = ("nmirror", "pdiode")
CARRIER = groups.CARRIER
SETS = {"nmirror": ("mnm", "mnbd"), "pdiode": ("mpbd",)}
COMPANIONS = ("leads", "bias", "every")
SEQUENCES = plant.SEQUENCES
PREDICTED_OFFSETS = (10e3, 30e3)


def sets_of_leads() -> dict[str, tuple[str, ...]]:
    """The instances of each set, by the candidate's own names: a partition of section 49's ``leads`` set."""
    found = dict(SETS)
    if sorted(name for only in found.values() for name in only) != sorted(leads.SETS["leads"]):
        raise ValueError(f"the sets {found} do not partition the leads' instances {leads.SETS['leads']}")
    return found


def unit(kind: str, realization: int) -> str:
    return f"dld_t{STEPS}_{kind}_r{realization:02d}"


def kind_of(unit_id: str) -> str:
    return unit_id.split("_")[2]


def companion_unit(companion: str, realization: int) -> str:
    """The record a set is read beside, at a realization: section 49's ``leads`` record, section 48's ``bias``
    record or section 29's every-source record."""
    if companion not in COMPANIONS:
        raise ValueError(f"unknown companion {companion!r}")
    return {"leads": lambda r: leads.unit("leads", r), "bias": lambda r: stage.unit("bias", r),
            "every": lambda r: groups.dense.split_unit(STEPS, r)}[companion](realization)


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 29's ``split-800`` decks at
    realizations 1 and 2 with the sources of one set of the leads' instances kept and every
    other source left out, the crystal noiseless under them."""
    recorded = groups.dense.unit_options()
    out = {}
    for kind, only in sets_of_leads().items():
        for r in REALIZATIONS:
            out[unit(kind, r)] = dict(recorded[groups.dense.split_unit(STEPS, r)], only=only, crystal=False)
    return out


UNITS = tuple(unit_options())
JOBS = {f"leads-{kind}": tuple(unit(kind, r) for r in REALIZATIONS) for kind in KINDS}
# The ``sim`` profile, whose whole-job ceiling is ``base.JOB_S``: a set's deck carries two or four of the leads'
# six sources, which ran 887 to 938 s (section 49), and section 47's cost of about 60 s a source over a 750 s
# deck puts a set's at 800 to 1000 s.
PROFILE = "sim"
TIMEOUT_S = {"nmirror": 2700.0, "pdiode": 2700.0}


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
        path_ = out / "decks" / "batch.json"
        path_.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(path_, out / "dry", "--backend", "batch", "--dry-run")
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
    path_ = out / "decks" / "batch.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (deck(unit_id), TIMEOUT_S[kind_of(unit_id)])})
        path_.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(path_, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    found = noise.collected_units(report, out / "run", path_.parent)
    base.table(base.reading, [(unit_id, found[unit_id], 0.5 * dut.NOMINAL.vdd)], (*base.FIELDS, "accepted", "rejected"), 1)


def exports(found: list[tuple[str, Path]]) -> dict[str, dict]:
    """The verified units of the sealed runs ``found`` names, by id: every run directory among them is read
    from its sealed report once, each file held to the report's manifest (:func:`noise.collected_units`), and a
    unit of it that ``found`` does not name is left out."""
    wanted = dict(found)
    out = {}
    for run in dict.fromkeys(path_.parent.parent for _, path_ in found):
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
    for path_, function, fields, task in companions(rows):
        known = base.recorded(path_) if path_.is_file() else {}
        if new := [(name, record) for name, record in waveforms(units) if name not in known]:
            solver.appended(path_, rows_of(function, [task(*item) for item in new], fields, workers))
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
    tables += [(path_, rows_of(function, [task(*item) for item in waveforms(units)], fields, workers))
               for path_, function, fields, task in companions(committed)]
    differing = []
    for path_, lines in tables:
        held = base.recorded(path_)
        for row in csv.DictReader(lines):
            old = held.get(row["unit"])
            if old is None or {**old, "unit_s": ""} != {**row, "unit_s": ""}:
                differing.append(f"{path_.name}:{row['unit']}")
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
    base.table(groups.edge_row, [(name, path_, recorded[name]["jit_sha256"]) for name, path_ in waveforms(exports(collected()))
                                 if name in recorded], plant.EDGE_FIELDS, workers)


def set_of(table: dict[str, dict], kind: str) -> dict[int, dict]:
    """A set's records by realization, those the table holds; a failed run's row is no record."""
    return {r: table[unit(kind, r)] for r in REALIZATIONS
            if unit(kind, r) in table and table[unit(kind, r)].get("status", "pass") == "pass"}


def twins_of(table: dict[str, dict], kind: str, companion: str) -> dict[int, dict]:
    """The records a set is read beside, at the realizations it has: section 49's ``leads`` record, section 48's
    ``bias`` record or section 29's every-source record (``every``)."""
    if companion not in COMPANIONS:
        raise ValueError(f"unknown companion {companion!r}")
    return {r: table[companion_unit(companion, r)] for r in set_of(table, kind)}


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


def levels(table: dict[str, dict], kind: str, key: str, companion: str = "leads") -> dict:
    """One level of one set beside section 49's ``leads`` records (``companion="leads"``), section 48's ``bias``
    ones (``"bias"``) or the every-source ones (``"every"``) at the same realizations, from a table that holds
    both."""
    a, b = set_of(table, kind), twins_of(table, kind, companion)
    return against([a[r] for r in a], [b[r] for r in a], key, companion)


def jitter(table: dict[str, dict], kind: str, companion: str = "leads") -> dict | None:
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


def computed() -> dict[str, dict]:
    """What section 31 computes for the sources of each set as the decks inject them, at +10 kHz in the
    crystal's phase: the stage's fifteen instances (:func:`stage_groups.computed_instances`) summed over
    the set, beside the leads' three together."""
    instances = stage.computed_instances()
    out = {kind: stage.summed(instances, names) for kind, names in sets_of_leads().items()}
    out["leads"] = stage.summed(instances, leads.SETS["leads"])
    return out


def predicted() -> dict[tuple[str, float], dict]:
    """What section 49's path gives each set at ``PREDICTED_OFFSETS``: the set's ``vref`` noise from the AC
    bench (the instance rows of section 49's transfer table summed over the set) through the decks' transfer
    of each sequence (:func:`vref_path.edge_transfer``), in dBc/Hz; the leads' three together beside them.
    An offset whose sinusoid deck has not run is left out."""
    transfers = path.benches()
    rows = path.transfer_rows()
    out = {}
    for offset in PREDICTED_OFFSETS:
        edge = path.edge_transfer(offset, transfers)
        if edge is None:
            continue
        for kind, names in {**sets_of_leads(), "leads": leads.SETS["leads"]}.items():
            s = sum(float(rows[(name, f"{offset:.0f}")]["s_vref_v2_hz"]) for name in names)
            out[(kind, offset)] = {"s_vref_v2_hz": s, **{key: path.edge_level(edge[key], s) for key in SEQUENCES}}
    return out


def tables() -> tuple[dict[str, dict], ...]:
    """The four tables of the sets beside those of their companions: the settling rows, the single bins and
    the two edges over the bands, each a merge of the every-source records (section 29), section 47's groups',
    section 48's sets', section 49's sets' and the sets' own."""
    mine = tuple(base.recorded(p) if p.is_file() else {} for p in (RECORD, OFFSET, EDGE))
    merged = []
    for mine_table, dense, group, subset, lead in zip(
            mine, (base.recorded(groups.dense.RECORD), base.recorded(groups.dense.OFFSET), base.recorded(plant.EDGES)),
            (base.recorded(groups.RECORD), base.recorded(groups.OFFSET), base.recorded(groups.EDGE)),
            (base.recorded(stage.RECORD), base.recorded(stage.OFFSET), base.recorded(stage.EDGE)),
            (base.recorded(leads.RECORD), base.recorded(leads.OFFSET), base.recorded(leads.EDGE))):
        merged.append({**dense, **group, **subset, **lead, **mine_table})
    return tuple(merged)


def summary() -> None:
    rows, near, bands = tables()
    if not rows:
        raise SystemExit("no record of the sets yet")
    for kind in KINDS:
        found = set_of(rows, kind)
        if not found:
            print(f"{kind}: no record")
            continue
        print(f"{kind}: {len(found)} record(s), " + "; ".join(
            f"r{r}: settled {row['settled']}, period change {row['period_change_ppm']} ppm, swing {row['swing_v']} V, "
            f"motional {row['irms_ma']} mA, raw {row['raw_rms_ps']} ps, filtered {row['filtered_rms_ps']} ps, {row['unit_s']} s"
            for r, row in found.items()))
        for companion in COMPANIONS:
            if (j := jitter(rows, kind, companion)):
                print(f"   period jitter beside {companion}: set {j['group']['rms_ps']:.4f} +- {j['group']['standard_error_ps']:.4f} ps, "
                      f"{companion} {j[companion]['rms_ps']:.4f} +- {j[companion]['standard_error_ps']:.4f} ps; share of the variance "
                      f"{j['share']:.4f}, remainder {j['remainder_ps']:.4f} ps; white floor {j['floor_db']['group']:.2f} and "
                      f"{j['floor_db'][companion]:.2f} dBc/Hz")
        for offset in edges.OFFSETS_HZ:
            for companion in COMPANIONS:
                if (l := levels(near, kind, f"phase_{offset / 1e3:.0f}k_dbc_hz", companion)) and "group" in l:
                    print(f"   +{offset / 1e3:.0f} kHz beside {companion}: set {l['group'][0]:.2f} +- {l['group'][1]:.2f}, "
                          f"{companion} {l[companion][0]:.2f} +- {l[companion][1]:.2f} dBc/Hz; share {l['share']:.3f}, remainder "
                          f"{groups.remainder_text(l['remainder_db'])}, twins {l['twins']['change_db']:+.2f} +- {l['twins']['change_error_db']:.2f}")
        for band, _, _ in plant.BANDS:
            for key in SEQUENCES:
                name = f"band_{key}_{band}_dbc_hz"
                for companion in COMPANIONS:
                    if (l := levels(bands, kind, name, companion)) and "group" in l:
                        line = (f"   {band:>5} {key:11s} beside {companion:9s} set {l['group'][0]:8.2f} +- {l['group'][1]:4.2f}   "
                                f"{companion} {l[companion][0]:8.2f} +- {l[companion][1]:4.2f}   share {l['share']:.3f}   remainder "
                                f"{groups.remainder_text(l['remainder_db']):>8s}")
                        if "twins" in l:
                            line += f"   twins {l['twins']['change_db']:+6.2f} +- {l['twins']['change_error_db']:4.2f}"
                        if key == "fundamental" and band == "7k" and companion == "leads":
                            c = computed()[kind]["together_dbc_hz"]
                            line += f"   computed {c:.2f}, set over computed {l['group'][0] - c:+.2f}"
                        print(line)
    path_table = predicted()
    for (kind, offset), found in path_table.items():
        band = "7k" if offset == 10e3 else "20k"
        for key in SEQUENCES:
            l = levels(bands, kind, f"band_{key}_{band}_dbc_hz", "leads")
            record = f"{l['group'][0]:.2f} +- {l['group'][1]:.2f}" if "group" in l else "no record"
            print(f"   the path at +{offset / 1e3:.0f} kHz, {kind:9s} {key:11s}: S_vref {10 * math.log10(found['s_vref_v2_hz']):.2f} dB V^2/Hz, "
                  f"predicted {found[key]:8.2f}   record {record}")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    composer = commands.add_parser("compose")
    composer.add_argument("jobs", nargs="*", default=list(JOBS))
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=tuple(JOBS))
    reader.add_argument("job_id")
    reader.add_argument("--workers", type=int, default=2)
    for name in ("collect", "verify"):
        commands.add_parser(name).add_argument("--workers", type=int, default=2)
    for name in ("offsets", "edges"):
        commands.add_parser(name).add_argument("workers", type=int, nargs="?", default=2)
    for name in ("computed", "predicted", "summary"):
        commands.add_parser(name)
    commands.add_parser("probe").add_argument("unit_id", choices=UNITS)
    args = parser.parse_args()
    if args.command == "compose":
        compose(args.jobs)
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
        for kind, found in computed().items():
            print(kind, json.dumps(found))
    elif args.command == "predicted":
        for (kind, offset), found in predicted().items():
            print(kind, f"+{offset / 1e3:.0f} kHz", json.dumps(found))
    elif args.command == "probe":
        probe(args.unit_id)
    else:
        summary()


if __name__ == "__main__":
    main()
