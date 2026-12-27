#!/usr/bin/env python3
"""The stage's own deck and the NMOS bias branch's at ``T/800`` in six more
realizations (README section 52): eight records of each, beside the three sets
of the stage and the two sets of the leads at the same realizations.

Section 51 read the pair's, the leads' and the reference's decks in eight
realizations and found the mean of the two edges to add in power across the
three sets to the every-source records from 200 kHz, and at the row's band to
stand 1.27 +- 0.83 dB under them, not resolved from addition in power. The
comparison with the stage alone had two records: the stage-only deck ran at
realizations 1 and 2, and against those the three sets' sum stood +3.37 and
-0.41 dB. Section 50 read the NMOS bias branch's deck in two realizations and
found them 4.1 dB apart in the mean. Section 51's item 1 asks for the stage's
own deck at the six other realizations and for the scatter of the branch's
record. Here realizations 3 to 8 of three decks run on the ``sim`` profile,
one pool a deck kind with a worker per deck, each deck being section 29's
``split-800`` deck at that realization with nothing changed but which sources
it carries (:func:`seeded_pair.deck`'s ``only`` and ``crystal``), as
realizations 1 and 2 are in sections 47 and 50: every source kept keeps its
stream, shift and level, so each record is the every-source record's twin in
what it carries.

* ``stage``: section 47's ``stage`` group, the fifteen instances of the
  sustaining stage and its bias (26 sources), which the three sets of
  sections 48 and 49 partition.
* ``nmirror``: section 50's NMOS bias branch, ``mnm`` and ``mnbd`` (4 sources).
* ``pdiode``: section 50's PMOS diode, ``mpbd`` (2 sources).

Each record is read by the settling check and the PERIOD-JITTER reading
(``settled_records.reading``), by the single bins around the carrier
(``edge_steps.near_carrier``) and by the two edges over the bands of section
33 (``plant_noise.edge_row``). ``summary`` reads each kind over its eight
records beside the every-source records at the same realizations, the three
sets' power sum beside the stage's own record at each realization
(:func:`summed`), the three sets' period jitter in quadrature beside the
stage's own, and the leads' two sets beside the leads' records.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/stage_eight.py compose [job ...]
    ... stage_eight.py read <job> <job-id> [--workers N]
    ... stage_eight.py collect [--workers N]
    ... stage_eight.py verify [--workers N]
    ... stage_eight.py offsets [workers]
    ... stage_eight.py edges [workers]
    ... stage_eight.py summary

and one deck of minutes on this host, a debug probe through ``klt sim``'s local backend:

    ... stage_eight.py probe <unit>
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
import more_realizations as more
import plant_noise as plant
import settled_records as base
import solver_search as solver
import source_groups as groups
import stage_groups as stage
import sustaining_noise as sustaining
from harness import dut, noise

BUILD = dense.BUILD.with_name("eight")
RECORD = base.HERE / "stage-eight-20261227.csv"
STATES = base.HERE / "stage-eight-states-20261227.csv"
OFFSET = base.HERE / "stage-eight-offsets-20261227.csv"
EDGE = base.HERE / "stage-eight-edges-20261227.csv"
STEPS = groups.STEPS
EIGHT = more.EIGHT
REALIZATIONS = more.REALIZATIONS
KINDS = ("stage", "nmirror", "pdiode")
CARRIER = groups.CARRIER
SETS = {"stage": groups.groups()["stage"], "nmirror": pool.SETS["nmirror"], "pdiode": pool.SETS["pdiode"]}
OWNERS = {"stage": groups, "nmirror": pool, "pdiode": pool, "pair": stage, "leads": leads, "reference": leads}
COMPANIONS = ("every", "chain", "stage", "leads")
SEQUENCES = plant.SEQUENCES
THREE = more.KINDS
TWO = ("nmirror", "pdiode")


def unit(kind: str, realization: int) -> str:
    """The record of ``kind`` at a realization: these three decks by their own sections' names, and the three sets
    of section 51 by theirs."""
    return OWNERS[kind].unit(kind, realization)


def kind_of(unit_id: str) -> str:
    return unit_id.split("_")[2]


def companion_unit(companion: str, realization: int) -> str:
    """The record a kind is read beside, at a realization: section 29's every-source record, section 47's
    output-chain one or stage's own, or section 49's ``leads`` record."""
    if companion not in COMPANIONS:
        raise ValueError(f"unknown companion {companion!r}")
    return {"every": lambda r: dense.split_unit(STEPS, r), "chain": lambda r: groups.unit("chain", r),
            "stage": lambda r: groups.unit("stage", r), "leads": lambda r: leads.unit("leads", r)}[companion](realization)


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 29's ``split-800`` decks at realizations 3
    to 8 with the sources of one kind kept and every other source left out, the crystal noiseless under them."""
    recorded = dense.unit_options()
    out = {}
    for kind, only in SETS.items():
        for r in REALIZATIONS:
            out[unit(kind, r)] = dict(recorded[dense.split_unit(STEPS, r)], only=only, crystal=False)
    return out


UNITS = tuple(unit_options())
JOBS = {f"eight-{kind}": tuple(unit(kind, r) for r in REALIZATIONS) for kind in KINDS}
# The ``sim`` profile, whose whole-job ceiling is ``base.JOB_S``: the stage's 26 sources ran 2109 to 2206 s
# on an m6i.4xlarge (section 47) and the branch's four 1093 to 1097 s and the diode's two 893 to 938 s
# (section 50).
PROFILE = "sim"
TIMEOUT_S = {"stage": 3000.0, "nmirror": 2700.0, "pdiode": 2700.0}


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
    tables_ = [(RECORD, reading_rows(units, workers))]
    tables_ += [(path_, pool.rows_of(function, [task(*item) for item in waveforms(units)], fields, workers))
                for path_, function, fields, task in companions(held[RECORD])]
    differing = []
    for path_, lines in tables_:
        for row in csv.DictReader(lines):
            old = held[path_].get(row["unit"])
            if old is None or {**old, "unit_s": ""} != {**row, "unit_s": ""}:
                differing.append(f"{path_.name}:{row['unit']}")
    if differing:
        raise SystemExit("differs from the archive: " + " ".join(differing))
    print(f"verified {len(units)} units against the four tables")


def offsets(workers: int) -> None:
    """:func:`edge_steps.near_carrier` of every passed record of the kinds, from its verified export."""
    fields = companions({})[1][2]
    base.table(edges.near_carrier, [record for _, record in waveforms(exports(collected()))], fields, workers)


def edges_table(workers: int) -> None:
    """The two-edge rows of every passed record of the kinds, from its verified export."""
    recorded = base.recorded(RECORD)
    base.table(groups.edge_row, [(name, path_, recorded[name]["jit_sha256"]) for name, path_ in waveforms(exports(collected()))
                                 if name in recorded], plant.EDGE_FIELDS, workers)


def tables() -> tuple[dict[str, dict], ...]:
    """The four tables of the kinds beside those of their companions: the settling rows, the single bins and
    the two edges over the bands, each a merge of the every-source records (section 29), section 47's groups'
    (the output chain's and the stage's), section 48's sets', section 49's sets', section 50's sets', section 51's
    and these."""
    mine = tuple(archive(p) for p in (RECORD, OFFSET, EDGE))
    merged = []
    for mine_table, every, group_table, stage_table, lead_table, two_table, more_table in zip(
            mine, (base.recorded(dense.RECORD), base.recorded(dense.OFFSET), base.recorded(plant.EDGES)),
            (base.recorded(groups.RECORD), base.recorded(groups.OFFSET), base.recorded(groups.EDGE)),
            (base.recorded(stage.RECORD), base.recorded(stage.OFFSET), base.recorded(stage.EDGE)),
            (base.recorded(leads.RECORD), base.recorded(leads.OFFSET), base.recorded(leads.EDGE)),
            (base.recorded(pool.RECORD), base.recorded(pool.OFFSET), base.recorded(pool.EDGE)),
            (base.recorded(more.RECORD), base.recorded(more.OFFSET), base.recorded(more.EDGE))):
        merged.append({**every, **group_table, **stage_table, **lead_table, **two_table, **more_table, **mine_table})
    return tuple(merged)


def set_of(table: dict[str, dict], kind: str) -> dict[int, dict]:
    """A kind's records by realization over the eight, those the merged table holds; a failed run's row is no
    record."""
    return {r: table[unit(kind, r)] for r in EIGHT if unit(kind, r) in table and table[unit(kind, r)].get("status", "pass") == "pass"}


scatter = more.scatter


def twins_of(table: dict[str, dict], kind: str, companion: str) -> dict[int, dict]:
    """The records a kind is read beside, at the realizations it has a record and the companion one too."""
    if companion not in COMPANIONS:
        raise ValueError(f"unknown companion {companion!r}")
    return {r: table[companion_unit(companion, r)] for r in set_of(table, kind)
            if companion_unit(companion, r) in table and table[companion_unit(companion, r)].get("status", "pass") == "pass"}


against = more.against


def levels(table: dict[str, dict], kind: str, key: str, companion: str = "every") -> dict:
    """One level of one kind beside a companion's records at the same realizations, from a table that holds both."""
    a, b = set_of(table, kind), twins_of(table, kind, companion)
    return against([a[r] for r in b], [b[r] for r in b], key, companion)


def jitter(table: dict[str, dict], kind: str, companion: str = "every") -> dict | None:
    """The PERIOD-JITTER reading of a kind beside its companion's records at the same realizations, both sides
    pooled over those they share: the pooled filtered period RMS of each with its standard error, the kind's share
    of the companion's variance, the remainder in quadrature, and the white floor each implies
    (:func:`sustaining_noise.floor`) at ``CARRIER``."""
    a, b = set_of(table, kind), twins_of(table, kind, companion)
    a = {r: a[r] for r in b}
    if not b:
        return None
    x, y = edges.pooled_jitter(a, list(a)), edges.pooled_jitter(b, list(b))
    variance = y["rms_ps"] ** 2 - x["rms_ps"] ** 2
    return {"group": x, companion: y, "share": x["rms_ps"] ** 2 / y["rms_ps"] ** 2,
            "remainder_ps": math.sqrt(variance) if variance > 0.0 else 0.0,
            "floor_db": {"group": sustaining.floor(x["rms_ps"], CARRIER), companion: sustaining.floor(y["rms_ps"], CARRIER)}}


def power_sum(levels_db: list[float]) -> float:
    """The level of powers added, in dB."""
    return 10.0 * math.log10(sum(10.0 ** (x / 10.0) for x in levels_db))


def shared(table: dict[str, dict], kinds: tuple[str, ...], beside_unit) -> list[int]:
    """The realizations in which every one of ``kinds`` and the companion ``beside_unit`` names hold a record."""
    found = {kind: set_of(table, kind) for kind in kinds}
    common = set.intersection(*(set(found[kind]) for kind in kinds)) if kinds else set()
    return sorted(r for r in common if beside_unit(r) in table and table[beside_unit(r)].get("status", "pass") == "pass")


def summed(table: dict[str, dict], kinds: tuple[str, ...], key: str, companion: str) -> dict:
    """Whether the ``kinds``' records add in power to a companion's records at the same realizations, in ``key``:
    over the realizations they all share, each realization's power sum beside its companion's record; the sum and
    the companion pooled, the sum's difference record by record (the mean of the differences with the standard
    error of that mean, their standard deviation, least and greatest value, and the correlation of the sum with
    the companion's record over the realizations)."""
    common = shared(table, kinds, lambda r: companion_unit(companion, r))
    out = {"realizations": common}
    if not common:
        return out
    sums = [power_sum([float(table[unit(kind, r)][key]) for kind in kinds]) for r in common]
    beside = [float(table[companion_unit(companion, r)][key]) for r in common]
    out.update(sum=plant.power_mean(sums), **{companion: plant.power_mean(beside)}, twins=groups.twins(list(zip(beside, sums))))
    differences = [a - b for a, b in zip(sums, beside)]
    out["difference_db"] = out["sum"][0] - out[companion][0]
    out.update(scatter(differences))
    return out


def in_quadrature(table: dict[str, dict], kinds: tuple[str, ...], companion: str) -> dict:
    """The ``kinds``' period jitter added in quadrature beside a companion's records at the shared realizations:
    the pooled filtered period RMS of the quadrature sum and of the companion with their standard errors, the
    sum's share of the companion's variance and the difference record by record in ps."""
    common = shared(table, kinds, lambda r: companion_unit(companion, r))
    if not common:
        return None
    variances = {kind: [float(table[unit(kind, r)]["filtered_rms_ps"]) ** 2 for r in common] for kind in kinds}
    beside = [float(table[companion_unit(companion, r)]["filtered_rms_ps"]) ** 2 for r in common]
    roots = [math.sqrt(sum(variances[kind][i] for kind in kinds)) for i in range(len(common))]
    x, y = ({"rms_ps": rms, "standard_error_ps": error} for rms, error in (edges.root_mean([root ** 2 for root in roots]), edges.root_mean(beside)))
    differences = [root - math.sqrt(value) for root, value in zip(roots, beside)]
    mean = sum(differences) / len(differences)
    error = math.sqrt(sum((d - mean) ** 2 for d in differences) / (len(differences) - 1) / len(differences)) if len(differences) > 1 else 0.0
    return {"realizations": common, "sum": x, companion: y, "share": x["rms_ps"] ** 2 / y["rms_ps"] ** 2, "difference_ps": mean,
            "difference_error_ps": error,
            "each": {kind: edges.pooled_jitter({r: table[unit(kind, r)] for r in common}, list(common)) for kind in kinds}}


def branch_scatter(table: dict[str, dict], key: str) -> dict:
    """The scatter of the NMOS bias branch's records in ``key`` over the eight, beside the leads' and the PMOS
    diode's at the same realizations: each kind's power mean with the standard error of its mean, the standard
    deviation of its dB values and their least and greatest."""
    out = {}
    for kind in TWO:
        found = set_of(table, kind)
        values = [float(found[r][key]) for r in sorted(found)]
        out[kind] = {"records": len(values), **scatter(values), "level": plant.power_mean(values)} if values else {"records": 0}
    return out


def summary() -> None:
    rows, near, bands = tables()
    if not rows:
        raise SystemExit("no record of the kinds yet")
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
                        line = (f"   {band:>5} {key:11s} beside {companion:9s} set {l['group'][0]:8.2f} +- {l['group'][1]:4.2f} (sd {l['group_scatter_db']['sd_db']:4.2f}, "
                                f"{l['group_scatter_db']['least_db']:7.2f} to {l['group_scatter_db']['greatest_db']:7.2f})   "
                                f"{companion} {l[companion][0]:8.2f} +- {l[companion][1]:4.2f}   share {l['share']:.3f}   remainder "
                                f"{groups.remainder_text(l['remainder_db']):>8s}   twins {l['twins']['change_db']:+6.2f} +- {l['twins']['change_error_db']:4.2f}")
                        print(line)
    for kinds, companion, title in ((THREE, "stage", "the three sets' sum beside the stage's own records"),
                                    (TWO, "leads", "the leads' two sets' sum beside the leads' records")):
        print(title)
        for band, _, _ in plant.BANDS:
            for key in SEQUENCES:
                if (s := summed(bands, kinds, f"band_{key}_{band}_dbc_hz", companion)) and s["realizations"]:
                    print(f"   {band:>5} {key:11s} over {s['realizations']}: sum {s['sum'][0]:8.2f} +- {s['sum'][1]:4.2f}, {companion} "
                          f"{s[companion][0]:8.2f} +- {s[companion][1]:4.2f}; record by record {s['twins']['change_db']:+6.2f} +- "
                          f"{s['twins']['change_error_db']:4.2f} dB, {s['least_db']:+6.2f} to {s['greatest_db']:+6.2f}, correlation "
                          f"{s['twins']['correlation']:+.2f}")
        if (q := in_quadrature(rows, kinds, companion)):
            print(f"   period jitter over {q['realizations']}: in quadrature {q['sum']['rms_ps']:.4f} +- {q['sum']['standard_error_ps']:.4f} ps, "
                  f"{companion} {q[companion]['rms_ps']:.4f} +- {q[companion]['standard_error_ps']:.4f} ps; share of the variance "
                  f"{q['share']:.4f}, record by record {q['difference_ps']:+.4f} +- {q['difference_error_ps']:.4f} ps")
    print("the scatter of the branch's record")
    for band, _, _ in plant.BANDS:
        for key in SEQUENCES:
            found = branch_scatter(bands, f"band_{key}_{band}_dbc_hz")
            print(f"   {band:>5} {key:11s} " + "; ".join(
                f"{kind} {found[kind]['level'][0]:8.2f} +- {found[kind]['level'][1]:4.2f}, sd {found[kind]['sd_db']:4.2f} "
                f"({found[kind]['least_db']:7.2f} to {found[kind]['greatest_db']:7.2f})" if found[kind]["records"] else f"{kind} no record"
                for kind in ("nmirror", "pdiode")))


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
