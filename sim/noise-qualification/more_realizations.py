#!/usr/bin/env python3
"""Six more realizations of the pair's, the leads' and the reference's decks
at ``T/800`` (README section 51): eight records of each set, beside the
every-source records at the same realizations.

Section 48 read the pair's sources and the bias network's in two realizations
each and found the mean of the edges not to add in power between them; section
49 split the network into the leads and the reference, and section 50 found
the branch's two records 4.1 dB apart in the mean where the leads' two agreed
within 0.2 dB. Section 50's item 3 asks for eight realizations of the three
sets: whether the mean adds in power between them, and the scatter of a
record. Here realizations 3 to 8 of each set's deck run on the ``sim``
profile, one pool per set, each deck being section 29's ``split-800`` deck at
that realization with nothing changed but which sources it carries
(:func:`seeded_pair.deck`'s ``only`` and ``crystal``), as realizations 1 and 2
are in sections 48 and 49: every source kept keeps its stream, shift and
level, so a set's record is the every-source record's twin in what it carries.

Each record is read by the settling check and the PERIOD-JITTER reading
(``settled_records.reading``), by the single bins around the carrier
(``edge_steps.near_carrier``) and by the two edges over the bands of section
33 (``plant_noise.edge_row``). ``summary`` pools each set over its eight
realizations, the two of sections 48 and 49 and these six, beside the
every-source records at the same realizations: the share of the every-source
power a set holds in every band and bin, the remainder in quadrature, the
same record by record over the eight twins, the scatter of a record, and
whether the three sets' means add in power.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/more_realizations.py compose [job ...]
    ... more_realizations.py read <job> <job-id> [--workers N]
    ... more_realizations.py collect [--workers N]
    ... more_realizations.py verify [--workers N]
    ... more_realizations.py offsets [workers]
    ... more_realizations.py edges [workers]
    ... more_realizations.py summary

and one deck of minutes on this host, a debug probe through ``klt sim``'s local backend:

    ... more_realizations.py probe <unit>
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import bias_groups as leads
import dense_steps as dense
import edge_steps as edges
import lead_groups as pool
import plant_noise as plant
import settled_records as base
import solver_search as solver
import source_groups as groups
import stage_groups as stage
import sustaining_noise as sustaining
from harness import dut, noise

BUILD = dense.BUILD.with_name("more")
RECORD = base.HERE / "more-realizations-20261227.csv"
STATES = base.HERE / "more-realizations-states-20261227.csv"
OFFSET = base.HERE / "more-realizations-offsets-20261227.csv"
EDGE = base.HERE / "more-realizations-edges-20261227.csv"
STEPS = groups.STEPS
EIGHT = tuple(dense.REALIZATIONS)
# The realizations sections 48 and 49 hold (1 and 2) and these (3 to 8), of the eight section 29's every-source decks ran.
REALIZATIONS = tuple(r for r in EIGHT if r not in groups.REALIZATIONS)
KINDS = ("pair", "leads", "reference")
CARRIER = groups.CARRIER
# The sets by the candidate's own names: section 48's pair and section 49's two sets of the bias network.
SETS = {"pair": stage.SETS["pair"], "leads": leads.SETS["leads"], "reference": leads.SETS["reference"]}
OWNERS = {"pair": stage, "leads": leads, "reference": leads}
COMPANIONS = ("every", "chain")
SEQUENCES = plant.SEQUENCES


def unit(kind: str, realization: int) -> str:
    return OWNERS[kind].unit(kind, realization)


def kind_of(unit_id: str) -> str:
    return unit_id.split("_")[2]


def companion_unit(companion: str, realization: int) -> str:
    """The record a set is read beside, at a realization: section 29's every-source record or section 47's
    output-chain one."""
    if companion not in COMPANIONS:
        raise ValueError(f"unknown companion {companion!r}")
    return {"every": lambda r: dense.split_unit(STEPS, r), "chain": lambda r: groups.unit("chain", r)}[companion](realization)


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 29's ``split-800`` decks at realizations 3
    to 8 with the sources of one set kept and every other source left out, the crystal noiseless under them."""
    recorded = dense.unit_options()
    out = {}
    for kind, only in SETS.items():
        for r in REALIZATIONS:
            out[unit(kind, r)] = dict(recorded[dense.split_unit(STEPS, r)], only=only, crystal=False)
    return out


UNITS = tuple(unit_options())
JOBS = {f"more-{kind}": tuple(unit(kind, r) for r in REALIZATIONS) for kind in KINDS}
# The ``sim`` profile, whose whole-job ceiling is ``base.JOB_S``: the pair's ten sources ran 1382 to 1387 s
# (section 48) and the leads' six 887 to 938 s and the reference's four 807 to 822 s (section 49).
PROFILE = "sim"
TIMEOUT_S = {"pair": 3000.0, "leads": 2700.0, "reference": 2700.0}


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
    one deck, composed and sealed as the fleet's units are."""
    out = BUILD / "probe" / unit_id
    path_ = out / "decks" / "batch.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (deck(unit_id), TIMEOUT_S[kind_of(unit_id)])})
        path_.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(path_, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    found = noise.collected_units(report, out / "run", path_.parent)
    base.table(base.reading, [(unit_id, found[unit_id], 0.5 * dut.NOMINAL.vdd)], (*base.FIELDS, "accepted", "rejected"), 1)


exports, waveforms = pool.exports, pool.waveforms


def reading_rows(units: dict[str, dict], workers: int) -> list[str]:
    tasks = [(name, unit, 0.5 * dut.NOMINAL.vdd) for name, unit in units.items()]
    return pool.rows_of(base.reading, tasks, (*base.FIELDS, "accepted", "rejected"), workers)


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
            solver.appended(path_, pool.rows_of(function, [task(*item) for item in new], fields, workers))
            added.update(name for name, _ in new)
    print(*(("collected", *sorted(added)) if added else ("nothing to collect: every sealed run has its rows",)))


def archive(path_: Path) -> dict[str, dict]:
    """A committed table of these pools by unit, holding each unit once and no unit but theirs: a repeated row, or
    one of another section's records, is an error, since :func:`tables` lays these rows over the earlier sections'.
    A table not written yet is empty."""
    if not path_.is_file():
        return {}
    with path_.open() as handle:
        names = [row["unit"] for row in csv.DictReader(handle)]
    if repeated := sorted({name for name in names if names.count(name) > 1}):
        raise SystemExit(f"{path_.name}: repeated rows of {' '.join(repeated)}")
    if outside := sorted(set(names) - set(UNITS)):
        raise SystemExit(f"{path_.name}: rows of units outside these pools: {' '.join(outside)}")
    return base.recorded(path_)


def verify(workers: int = 2) -> None:
    """Read every unit again from its verified export and hold the four committed tables to them: the settling table
    holds every sealed unit once and each waveform table every passed unit once, with no other row, and every row is
    the export's in every column but the unit's wall time. Nothing is written."""
    units = exports(collected())
    if missing := [name for name in UNITS if name not in units]:
        raise SystemExit(f"no sealed run of {' '.join(missing)}")
    passed = {name for name, _ in waveforms(units)}
    held = {path_: archive(path_) for path_ in (RECORD, STATES, OFFSET, EDGE)}
    for path_, rows in held.items():
        expected = set(units) if path_ == RECORD else passed
        if set(rows) != expected:
            raise SystemExit(f"{path_.name}: missing {' '.join(sorted(expected - set(rows))) or 'none'}, "
                             f"not passed {' '.join(sorted(set(rows) - expected)) or 'none'}")
    tables = [(RECORD, reading_rows(units, workers))]
    tables += [(path_, pool.rows_of(function, [task(*item) for item in waveforms(units)], fields, workers))
               for path_, function, fields, task in companions(held[RECORD])]
    differing = []
    for path_, lines in tables:
        for row in csv.DictReader(lines):
            old = held[path_].get(row["unit"])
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


def tables() -> tuple[dict[str, dict], ...]:
    """The four tables of the sets beside those of their companions: the settling rows, the single bins and
    the two edges over the bands, each a merge of the every-source records (section 29), section 47's groups'
    (the output chain's and the stage's), section 48's sets', section 49's sets' and these."""
    mine = tuple(archive(p) for p in (RECORD, OFFSET, EDGE))
    merged = []
    for mine_table, every, stage_table, lead_table, chain in zip(
            mine, (base.recorded(dense.RECORD), base.recorded(dense.OFFSET), base.recorded(plant.EDGES)),
            (base.recorded(stage.RECORD), base.recorded(stage.OFFSET), base.recorded(stage.EDGE)),
            (base.recorded(leads.RECORD), base.recorded(leads.OFFSET), base.recorded(leads.EDGE)),
            (base.recorded(groups.RECORD), base.recorded(groups.OFFSET), base.recorded(groups.EDGE))):
        merged.append({**every, **stage_table, **lead_table, **chain, **mine_table})
    return tuple(merged)


def set_of(table: dict[str, dict], kind: str) -> dict[int, dict]:
    """A set's records by realization over the eight, those the merged table holds; a failed run's row is no
    record."""
    return {r: table[unit(kind, r)] for r in EIGHT
            if unit(kind, r) in table and table[unit(kind, r)].get("status", "pass") == "pass"}


def twins_of(table: dict[str, dict], kind: str, companion: str = "every") -> dict[int, dict]:
    """The records a set is read beside, at the realizations it has: section 29's every-source record (``every``)
    or section 47's output-chain one (``chain``)."""
    if companion not in COMPANIONS:
        raise ValueError(f"unknown companion {companion!r}")
    return {r: table[companion_unit(companion, r)] for r in set_of(table, kind) if companion_unit(companion, r) in table}


def scatter(levels: list[float]) -> dict:
    """The scatter of records' dB values: their standard deviation and their least and greatest."""
    count = len(levels)
    mean = sum(levels) / count
    return {"sd_db": math.sqrt(sum((x - mean) ** 2 for x in levels) / (count - 1)) if count > 1 else 0.0,
            "least_db": min(levels), "greatest_db": max(levels)}


def against(rows: list[dict], beside: list[dict], key: str, companion: str) -> dict:
    """One level of a set beside its companion's records at the same realizations: the two power means with
    the standard errors of their means and the scatter of a record, the set's share of the companion's power,
    the remainder in quadrature, and the difference record by record over the twins with its own scatter."""
    out = {"records": len(rows)}
    if not rows or not beside:
        return out
    x, y = plant.power_mean([float(row[key]) for row in rows]), plant.power_mean([float(row[key]) for row in beside])
    out.update(group=x, **{companion: y}, share=10.0 ** ((x[0] - y[0]) / 10.0), difference_db=x[0] - y[0],
               difference_error_db=math.hypot(x[1], y[1]), remainder_db=groups.remainder(y[0], x[0]),
               group_scatter_db=scatter([float(row[key]) for row in rows]),
               companion_scatter_db=scatter([float(row[key]) for row in beside]))
    out["twins"] = groups.twins([(float(b[key]), float(a[key])) for a, b in zip(rows, beside)])
    return out


def levels(table: dict[str, dict], kind: str, key: str, companion: str = "every") -> dict:
    """One level of one set beside the every-source records (``companion="every"``) or section 47's output-chain
    ones (``"chain"``) at the same realizations, from a table that holds both."""
    a, b = set_of(table, kind), twins_of(table, kind, companion)
    return against([a[r] for r in b], [b[r] for r in b], key, companion)


def jitter(table: dict[str, dict], kind: str, companion: str = "every") -> dict | None:
    """The PERIOD-JITTER reading of a set beside its companion's records at the same realizations, both sides
    pooled over those the two share: the pooled
    filtered period RMS of each with its standard error, the set's share of the companion's variance, the
    remainder in quadrature, and the white floor each implies (:func:`sustaining_noise.floor`) at ``CARRIER``."""
    a, b = set_of(table, kind), twins_of(table, kind, companion)
    a = {r: a[r] for r in b}
    if not b:
        return None
    x, y = edges.pooled_jitter(a, list(a)), edges.pooled_jitter(b, list(b))
    variance = y["rms_ps"] ** 2 - x["rms_ps"] ** 2
    return {"group": x, companion: y, "share": x["rms_ps"] ** 2 / y["rms_ps"] ** 2,
            "remainder_ps": math.sqrt(variance) if variance > 0.0 else 0.0,
            "floor_db": {"group": sustaining.floor(x["rms_ps"], CARRIER), companion: sustaining.floor(y["rms_ps"], CARRIER)}}


def added(table: dict[str, dict], band: str) -> dict:
    """Whether the three sets' means add in power in ``band``: each set's pooled mean of the edges over the
    realizations the three share, their power sum, the every-source records' pooled mean over the same
    realizations, and over those of them where section 47's groups ran (1 and 2) the every-source power the
    output chain's set leaves and the stage's own group record."""
    key = f"band_fundamental_{band}_dbc_hz"
    found = {kind: set_of(table, kind) for kind in KINDS}
    common = sorted(set.intersection(*(set(found[kind]) for kind in KINDS)))
    out = {"realizations": common}
    if not common:
        return out
    pooled = {kind: plant.power_mean([float(table[unit(kind, r)][key]) for r in common]) for kind in KINDS}
    every = plant.power_mean([float(table[companion_unit("every", r)][key]) for r in common])
    out.update(power_sum_db=10.0 * math.log10(sum(10.0 ** (pooled[kind][0] / 10.0) for kind in KINDS)),
               sets=pooled, every=every, sum_over_every_db=10.0 * math.log10(
                   sum(10.0 ** (pooled[kind][0] / 10.0) for kind in KINDS) / 10.0 ** (every[0] / 10.0)))
    groups_ran = [r for r in common if companion_unit("chain", r) in table and groups.unit("stage", r) in table]
    if groups_ran:
        two = plant.power_mean([float(table[companion_unit("every", r)][key]) for r in groups_ran])
        chain = plant.power_mean([float(table[companion_unit("chain", r)][key]) for r in groups_ran])
        out.update(groups_realizations=groups_ran, every_where_groups_ran=two, chain=chain,
                   every_beyond_chain_db=groups.remainder(two[0], chain[0]),
                   stage_group=plant.power_mean([float(table[groups.unit("stage", r)][key]) for r in groups_ran]))
    return out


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
        if (j := jitter(rows, kind)):
            print(f"   period jitter: set {j['group']['rms_ps']:.4f} +- {j['group']['standard_error_ps']:.4f} ps, "
                  f"every {j['every']['rms_ps']:.4f} +- {j['every']['standard_error_ps']:.4f} ps; share of the variance "
                  f"{j['share']:.4f}, remainder {j['remainder_ps']:.4f} ps; white floor {j['floor_db']['group']:.2f} and "
                  f"{j['floor_db']['every']:.2f} dBc/Hz")
        for offset in edges.OFFSETS_HZ:
            if (l := levels(near, kind, f"phase_{offset / 1e3:.0f}k_dbc_hz")) and "group" in l:
                print(f"   +{offset / 1e3:.0f} kHz: set {l['group'][0]:.2f} +- {l['group'][1]:.2f}, every {l['every'][0]:.2f} +- "
                      f"{l['every'][1]:.2f} dBc/Hz; share {l['share']:.3f}, remainder {groups.remainder_text(l['remainder_db'])}, "
                      f"twins {l['twins']['change_db']:+.2f} +- {l['twins']['change_error_db']:.2f}")
        for band, _, _ in plant.BANDS:
            for key in SEQUENCES:
                name = f"band_{key}_{band}_dbc_hz"
                if (l := levels(bands, kind, name)) and "group" in l:
                    print(f"   {band:>5} {key:11s} set {l['group'][0]:8.2f} +- {l['group'][1]:4.2f} (sd {l['group_scatter_db']['sd_db']:4.2f}, "
                          f"{l['group_scatter_db']['least_db']:7.2f} to {l['group_scatter_db']['greatest_db']:7.2f})   every "
                          f"{l['every'][0]:8.2f} +- {l['every'][1]:4.2f}   share {l['share']:.3f}   remainder "
                          f"{groups.remainder_text(l['remainder_db']):>8s}   twins {l['twins']['change_db']:+6.2f} +- "
                          f"{l['twins']['change_error_db']:4.2f}")
    for band, _, _ in plant.BANDS:
        if (a := added(bands, band)) and a["realizations"]:
            line = (f"{band:>5} the mean of the edges: " + ", ".join(f"{kind} {a['sets'][kind][0]:.2f} +- {a['sets'][kind][1]:.2f}" for kind in KINDS)
                    + f"; power sum {a['power_sum_db']:.2f}, every {a['every'][0]:.2f} +- {a['every'][1]:.2f} over {a['realizations']}, "
                      f"sum over every {a['sum_over_every_db']:+.2f} dB")
            if "stage_group" in a:
                line += (f"; over {a['groups_realizations']} every {a['every_where_groups_ran'][0]:.2f}, the chain {a['chain'][0]:.2f}, every beyond "
                         f"the chain {a['every_beyond_chain_db']:.2f}, the stage's group {a['stage_group'][0]:.2f} +- {a['stage_group'][1]:.2f}")
            print(line)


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
    commands.add_parser("summary")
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
    elif args.command == "probe":
        probe(args.unit_id)
    else:
        summary()


if __name__ == "__main__":
    main()
