#!/usr/bin/env python3
"""Compose and read the settled candidate records of README section 26.

Every deck is the seeded deck of section 23 (``seeded_pair.deck``) with three
changes that let it finish inside the 3600 s ceiling of the fleet's ``sim``
profile: only the exported vectors are saved, the run ends when EN falls, and
the seed is ``SEED_FACTOR`` times the settled peak current, which puts the
ring on its limit cycle within 100 us instead of 1 ms. ``JOBS`` packs them as
pools with one worker per deck, sized by the job's stated wall bound.

* ``series``: PERIOD-JITTER at ``T/200``, ``T/400`` and ``T/800`` with the hold
  halved and the export doubled at every step, the ``T/400`` deck at the
  ``T/200`` deck's hold (one noise sequence at two steps), and the
  deterministic controls.
* ``phase-a``, ``phase-b``, ``phase-c``: realizations of the every-source
  ``T/200`` deck for the PHASE-NOISE estimate, one spectrum each.
* ``step``: the first eight of them at ``T/400`` with the same noise sequences,
  over the interval of the ``series`` decks.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/settled_records.py compose [job ...]

writes ``batch.json`` per job under ``_build/fleet/settled/<job>/decks``,
prints the deck hashes and dry-runs each request; nothing is submitted.
Submit the jobs one after another: simultaneous launches count each other's
capacity reservations and can all be refused.

    ... settled_records.py read <job> <job-id> [--workers N]
    ... settled_records.py states [job ...] [--workers N]
    ... settled_records.py summary

``read`` collects a finished job into ``_build/fleet/settled/<job>/run`` and
prints one CSV row per unit: the settling check, the PERIOD-JITTER reading and,
for a phase record, the PHASE-NOISE estimate of its one segment. ``states``
prints the raw period RMS and lag-1 correlation of the collected records in
blocks of ``BLOCK`` periods. The rows of the jobs that ran are
``settled-records-20261223.csv`` and ``settled-record-states-20261223.csv``;
``summary`` recomputes the step comparisons and the pooled phase noise from
those two files.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import mmap
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

import seeded_pair
from harness import dut, noise

HERE = Path(__file__).resolve().parent
BUILD = HERE / "_build" / "fleet" / "settled"
RECORD = HERE / "settled-records-20261223.csv"
STATES = HERE / "settled-record-states-20261223.csv"
HOLD_S = {200: 1.25e-9, 400: 0.625e-9, 800: 0.3125e-9}
# The amplitude error at 125 us is linear in the seed: -0.141 % at 1.010 and
# +0.317 % at 1.016 of the settled peak current (section 26).
SEED_FACTOR = 1.0118
# The jitter record is the last 0.419 ms of the enabled interval.
T_SERIES_S = 0.55e-3
# One 1.51 ms segment (993 Hz ENBW) after the 0.22 ms the demodulator discards.
PHASE_CYCLES = 41_880
T_PHASE_S = 1.85e-3
REALIZATIONS = 24
STEP_REALIZATIONS = 8
POOL = 8
UNIT_S = 3460.0
JOB_S = 3590.0
LONG_UNIT_S = 7000.0
LONG_JOB_S = 7190.0
SEGMENT_S = 1.51e-3
# Bytes per sample of ``jit.txt``: two numbers of ten digits and a line end.
LINE = 37
# Periods per block of the ``states`` table, and the lag-1 correlation below
# which a block's edges alternate between two positions.
BLOCK = 1000
ALTERNATING = -0.9
# The raw period RMS (ps) every block of a steady record stays under: twice the
# 2 ps of the undisturbed ones. Chosen after seeing the records.
STEADY_PS = 4.0


def phase_unit(realization: int) -> str:
    return f"phase_t200_r{realization:02d}"


def step_unit(realization: int) -> str:
    return f"step_t400_r{realization:02d}"


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id."""
    common = dict(seed_a=SEED_FACTOR * noise.settled_seed(), save_exports=True, tail=2 * dut.T_RAMP, window=5e-5)
    units = {}
    for tag, sources in (("all", "all"), ("det", None)):
        for steps, hold in HOLD_S.items():
            units[f"series_t{steps}_{tag}"] = dict(common, steps=steps, sources=sources, hold=hold, t_en=T_SERIES_S)
    units["series_t400_all_h1250ps"] = dict(units["series_t400_all"], hold=HOLD_S[200])
    phase = dict(common, steps=200, hold=HOLD_S[200], t_en=T_PHASE_S, jit_cycles=PHASE_CYCLES)
    units["phase_t200_det"] = dict(phase, sources=None)
    for r in range(1, REALIZATIONS + 1):
        units[phase_unit(r)] = dict(phase, sources="all", shift=r * noise.REALIZATION_STRIDE)
    for r in range(1, STEP_REALIZATIONS + 1):
        units[step_unit(r)] = dict(units["series_t400_all_h1250ps"], shift=r * noise.REALIZATION_STRIDE)
    return units


UNITS = tuple(unit_options())
JOBS = {"series": UNITS[:POOL], "phase-a": UNITS[POOL:2 * POOL], "phase-b": UNITS[2 * POOL:3 * POOL],
        "phase-c": UNITS[3 * POOL:4 * POOL], "step": UNITS[4 * POOL:]}


def deck(unit_id: str) -> str:
    return seeded_pair.deck(**unit_options()[unit_id])


FIELDS = ("unit", "status", "unit_s", "deck_sha256", "jit_sha256", "ss_sha256", "settled", "period_change_ppm",
          "swing_100us_v", "swing_v", "irms_ma", "raw_rms_ps", "filtered_rms_ps", "filtered_adjacent_ps", "periods",
          "carrier_hz", "enbw_hz", "spectra", "s_phi", "l_dbc_hz")


class Campaign(NamedTuple):
    """The fleet jobs of one record section: the directory they are composed
    in, the units of each job, the deck of a unit, the CSV columns of its
    reading, the jobs that need the ``simlong`` profile and, when it is not
    :func:`reading`, the reader of a unit. ``edge_steps.py`` runs its own
    through the commands below."""
    build: Path
    jobs: dict[str, tuple[str, ...]]
    deck: Callable[[str], str]
    fields: tuple[str, ...] = FIELDS
    long: tuple[str, ...] = ()
    reading: Callable[[tuple[str, dict, float]], dict] | None = None


CAMPAIGN = Campaign(BUILD, JOBS, deck)


def compose(jobs: list[str], campaign: Campaign = CAMPAIGN) -> None:
    for job, members in ((job, campaign.jobs[job]) for job in jobs):
        out = campaign.build / job
        profile, unit_s, job_s = (("simlong", LONG_UNIT_S, LONG_JOB_S) if job in campaign.long
                                  else ("sim", UNIT_S, JOB_S))
        units = noise.compose(out / "decks", {name: (campaign.deck(name), unit_s) for name in members})
        request = noise.klt_request(units, max_workers=len(units), image_profile=profile, job_timeout_s=job_s)
        path = out / "decks" / "batch.json"
        path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(path, out / "dry", "--backend", "batch", "--dry-run")
        print(job, plan.get("status"), json.dumps({unit["id"]: noise._sha256(out / "decks" / unit["deck"])[:16]
                                                   for unit in units}), flush=True)
        if not plan.get("dry_run") or plan.get("status") != "valid":
            raise SystemExit(f"{job}: the dry run is not valid: {plan}")


def reading(task: tuple[str, dict, float]) -> dict:
    name, unit, level = task
    out = {"unit": name, "status": unit["status"], "unit_s": unit.get("duration_s"),
           "deck_sha256": unit["deck_sha256"][:16],
           **{f"{f.removesuffix('.txt')}_sha256": digest[:16] for f, digest in unit["files"].items()}}
    if unit["status"] != "pass":
        return out
    result = noise.settling_result(unit["log"], unit["directory"], unit["deck_text"], dut.NOMINAL, dut.FIXTURES["N"])
    jitter, stable = result["jitter"], result["stability"]
    t, (clock,) = noise.parse_wrdata(unit["directory"] / "jit.txt")
    out.update(settled=result["settled"], period_change_ppm=f"{stable['period']['change_ppm']:.3f}",
               swing_100us_v=f"{result['trajectory'][1]['vpp']:.6f}", swing_v=f"{stable['vpp']['w2']:.6f}",
               irms_ma=f"{1e3 * stable['irms']['w2']:.6f}", raw_rms_ps=f"{jitter['unfiltered_rms_ps']:.4f}",
               filtered_rms_ps=f"{jitter['rms_ps']:.4f}", periods=jitter["periods"],
               filtered_adjacent_ps=f"{jitter['wander']['adjacent_difference_rms_ps']:.4f}")
    if name.startswith("phase_"):
        row = noise.phase_row(t, clock, unit["deck_text"], level)
        out.update(carrier_hz=f"{row['carrier_hz']:.3f}", enbw_hz=f"{row['enbw_hz']:.3f}", spectra=row["spectra"],
                   s_phi=f"{row['s_phi']:.6e}", l_dbc_hz=f"{row['l_dbc_hz']:.4f}")
    if "Transient timepoints" in unit["log"]:
        out.update(noise.transient_points(unit["log"]))
    return out


def read(job: str, job_id: str, workers: int, campaign: Campaign = CAMPAIGN) -> None:
    request, run = campaign.build / job / "decks" / "batch.json", campaign.build / job / "run"
    sealed = run / noise.KLT_SEALED_REPORT
    report = (json.loads(sealed.read_text()) if sealed.is_file()
              else noise.klt_sim(request, run, "--backend", "batch", "--attach", job_id))
    units = noise.collected_units(report, run, request.parent)
    table(campaign.reading or reading, [(name, unit, 0.5 * dut.NOMINAL.vdd) for name, unit in units.items()], campaign.fields, workers)


def recorded(path: Path = RECORD) -> dict[str, dict]:
    with path.open() as handle:
        return {row["unit"]: row for row in csv.DictReader(handle)}


def steady(row: dict) -> bool:
    """Whether a phase record's raw periods stay under ``STEADY_PS`` in every
    block that reaches into its measured segment."""
    period = dut.FIXTURES["N"].t_cycle
    discarded = int((T_PHASE_S - SEGMENT_S - float(row["first_edge_s"])) / (BLOCK * period))
    return max(map(float, row["block_rms_ps"].split()[discarded:])) < STEADY_PS


def phase_records(rows: dict[str, dict], unit: Callable[[int], str] = phase_unit) -> dict[int, dict]:
    """The phase-noise records of the realizations that ran, by number;
    ``unit`` names the unit of a realization."""
    out = {}
    for r in range(1, REALIZATIONS + 1):
        row = rows.get(unit(r), {"status": "missing"})
        if row["status"] == "pass":
            out[r] = {"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(row["enbw_hz"]),
                      "spectra": int(row["spectra"]),
                      **{key: float(row[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")}}
    return out


PAIRS = (("series_t200_all", "series_t400_all"), ("series_t400_all", "series_t800_all"),
         ("series_t200_all", "series_t400_all_h1250ps"),
         ("series_t200_det", "series_t400_det"), ("series_t400_det", "series_t800_det"))


def pair(rows: dict[str, dict], coarse: str, fine: str) -> dict:
    """The draft's step comparison of two recorded units."""
    records = [{"settled": rows[u]["settled"] == "True",
                "jitter": {"rms_ps": float(rows[u]["filtered_rms_ps"]), "status": "incomplete"}} for u in (coarse, fine)]
    return noise.step_convergence(*records)


def summary() -> None:
    rows, states = recorded(), recorded(STATES)
    for coarse, fine in PAIRS:
        print(coarse, fine, json.dumps(pair(rows, coarse, fine)))
    records = phase_records(rows)
    groups = {True: {}, False: {}}
    for r, record in records.items():
        groups[steady(states[phase_unit(r)])][r] = record
    for name, group in (("all", records), ("steady", groups[True]), ("not steady", groups[False])):
        pooled = noise.phase_ensemble(list(group.values()))
        levels = {r: round(10 * math.log10(record["s_phi"] / 2.0), 1) for r, record in group.items()}
        jitter = [float(rows[phase_unit(r)]["filtered_rms_ps"]) for r in group]
        print(f"phase noise at T/200, {name}: L = {pooled['l_dbc_hz']:.2f} dBc/Hz from {pooled['spectra']} spectra, "
              f"by realization {levels}; filtered period RMS {min(jitter)} to {max(jitter)} ps")


def grid_edges(path: Path, level: float, stride: int = 20, rising: bool = True) -> list[float]:
    """The crossings of ``noise.crossings`` read straight from the file:
    ``jit.txt`` is two ten-digit columns, so sample ``k`` sits at a fixed byte
    and only every ``stride``-th one is read until a pair brackets an edge."""
    sign = 1.0 if rising else -1.0
    level *= sign
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        count = len(data) // LINE
        if len(data) != count * LINE or any(data[k * LINE - 1] != 10 for k in (1, count // 2, count)):
            raise ValueError(f"{path}: not a fixed-width export")

        def value(k: int) -> float:
            return sign * float(data[k * LINE + LINE // 2:(k + 1) * LINE])

        edges, last = [], value(0)
        for k in range(stride, count, stride):
            here = value(k)
            if last < level <= here:
                lo, hi = k - stride, k
                while hi - lo > 1:
                    middle = (lo + hi) // 2
                    lo, hi = (middle, hi) if value(middle) < level else (lo, middle)
                t0, t1 = (float(data[j * LINE:j * LINE + LINE // 2]) for j in (lo, hi))
                edges.append(t0 + (level - value(lo)) / (value(hi) - value(lo)) * (t1 - t0))
            last = here
    return edges


def blocks(edges: list[float]) -> list[tuple[float, float]]:
    """RMS deviation (ps) and lag-1 correlation of the raw periods in every
    ``BLOCK`` periods. A clock whose edges alternate between two positions has
    a correlation of -1; white edge noise has -0.5."""
    periods = [1e12 * (b - a) for a, b in zip(edges, edges[1:])]
    out = []
    for first in range(0, len(periods) - BLOCK + 1, BLOCK):
        part = periods[first:first + BLOCK]
        mean = sum(part) / BLOCK
        energy = sum((x - mean) ** 2 for x in part)
        out.append((math.sqrt(energy / BLOCK),
                    sum((x - mean) * (y - mean) for x, y in zip(part, part[1:])) / energy))
    return out


STATE_FIELDS = ("unit", "first_edge_s", "edges", "alternating_blocks", "blocks", "block_rms_ps", "block_lag1")


def state(record: Path) -> dict:
    """The ``states`` row of one collected ``jit.txt``."""
    unit = record.parent.name
    edges = grid_edges(record, 0.5 * dut.NOMINAL.vdd)
    found = blocks(edges)
    return {"unit": unit, "first_edge_s": f"{edges[0]:.9e}", "edges": len(edges),
            "alternating_blocks": sum(lag < ALTERNATING for _, lag in found), "blocks": len(found),
            "block_rms_ps": " ".join(f"{rms:.2f}" for rms, _ in found),
            "block_lag1": " ".join(f"{lag:.2f}" for _, lag in found)}


def table(function, tasks: list, fields: tuple[str, ...], workers: int) -> None:
    writer = csv.DictWriter(sys.stdout, fields, lineterminator="\n")
    writer.writeheader()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(function, tasks):
            writer.writerow(row)
            sys.stdout.flush()


def main(campaign: Campaign = CAMPAIGN, summarize: Callable[[], None] = summary, about: str | None = __doc__) -> None:
    parser = argparse.ArgumentParser(description=about, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("compose").add_argument("jobs", nargs="*", metavar="job", help=" ".join(campaign.jobs))
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=campaign.jobs)
    reader.add_argument("job_id")
    commands.add_parser("summary")
    states = commands.add_parser("states")
    states.add_argument("jobs", nargs="*", metavar="job", help=" ".join(campaign.jobs))
    for sub in (reader, states):
        sub.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    jobs = getattr(args, "jobs", None) or list(campaign.jobs)
    if unknown := set(jobs) - set(campaign.jobs):
        parser.error(f"no job {sorted(unknown)}")
    if args.command == "read":
        read(args.job, args.job_id, args.workers, campaign)
    elif args.command == "states":
        table(state, [campaign.build / job / "run" / unit / "jit.txt" for job in jobs for unit in campaign.jobs[job]],
              STATE_FIELDS, args.workers)
    elif args.command == "compose":
        compose(jobs, campaign)
    else:
        summarize()


if __name__ == "__main__":
    main()
