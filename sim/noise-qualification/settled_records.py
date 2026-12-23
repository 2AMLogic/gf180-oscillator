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

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/settled_records.py compose

writes ``batch.json`` per job under ``_build/fleet/settled/<job>/decks``,
prints the deck hashes and dry-runs each request; nothing is submitted.
Submit the jobs one after another: simultaneous launches count each other's
capacity reservations and can all be refused.

    ... settled_records.py read <job> <job-id> [--workers N]

collects a finished job into ``_build/fleet/settled/<job>/run`` and prints one
CSV row per unit: the settling check, the PERIOD-JITTER reading and, for a
phase record, the PHASE-NOISE estimate of its one segment. The rows of the four
jobs are ``settled-records-20261223.csv``.

    ... settled_records.py summary
    ... settled_records.py sources [--workers N]

``summary`` recomputes the step comparisons and the pooled phase noise from that
file. ``sources`` evaluates every held source over the measured segment of every
realization and prints its mean level at +10 kHz and its coherence with the
output phase, ``settled-source-levels-20261223.csv``.
"""

from __future__ import annotations

import argparse
import cmath
import csv
import json
import math
import mmap
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import seeded_pair
from harness import dut, noise

HERE = Path(__file__).resolve().parent
BUILD = HERE / "_build" / "fleet" / "settled"
RECORD = HERE / "settled-records-20261223.csv"
STATES = HERE / "settled-record-states-20261223.csv"
STEP_PAIRS = HERE / "settled-step-pairs-20261223.csv"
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
# The demodulator reads every fourth exported sample: 50 per carrier period,
# where it needs 8 (section 26 compares the two on one record).
PHASE_STRIDE = 4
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


def compose(jobs: list[str]) -> None:
    for job, members in ((job, JOBS[job]) for job in jobs):
        out = BUILD / job
        units = noise.compose(out / "decks", {name: (deck(name), UNIT_S) for name in members})
        request = noise.klt_request(units, max_workers=len(units), image_profile="sim", job_timeout_s=JOB_S)
        path = out / "decks" / "batch.json"
        path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(path, out / "dry", "--backend", "batch", "--dry-run")
        print(job, plan.get("status"), json.dumps({unit["id"]: noise._sha256(out / "decks" / unit["deck"])[:16]
                                                   for unit in units}), flush=True)
        if not plan.get("dry_run") or plan.get("status") != "valid":
            raise SystemExit(f"{job}: the dry run is not valid: {plan}")


def edge_phase(edges: list[float], start: float, stop: float, frequency: float = noise.OFFSET) -> complex:
    """Fourier coefficient at ``frequency`` of the detrended phase of the
    crossings ``edges`` between ``start`` and ``stop`` under a Hann window, in
    rad and scaled so that ``2 |c|^2 / f0`` is its one-sided PSD. The time
    origin is the deck's, so records of one noise sequence compare in phase."""
    kept = [e for e in edges if start <= e < stop]
    n = len(kept)
    period = (kept[-1] - kept[0]) / (n - 1)
    phase = noise._detrend([-2.0 * math.pi * (e - kept[0] - k * period) / period for k, e in enumerate(kept)])
    window = noise._hann(n)
    total = sum(p * w * cmath.exp(-2j * math.pi * frequency * e) for p, w, e in zip(phase, window, kept))
    return total / math.sqrt(sum(w * w for w in window))


FIELDS = ("unit", "status", "unit_s", "deck_sha256", "jit_sha256", "ss_sha256", "settled", "period_change_ppm",
          "swing_100us_v", "swing_v", "irms_ma", "raw_rms_ps", "filtered_rms_ps", "filtered_adjacent_ps", "periods",
          "edge_phase_re", "edge_phase_im", "carrier_hz", "enbw_hz", "spectra", "s_phi", "l_dbc_hz")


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
    edges = noise.crossings(t, clock, level, rising=True)
    phase = name.startswith("phase_")
    c = edge_phase(edges, T_PHASE_S - SEGMENT_S if phase else edges[0], edges[-1])
    out.update(settled=result["settled"], period_change_ppm=f"{stable['period']['change_ppm']:.3f}",
               swing_100us_v=f"{result['trajectory'][1]['vpp']:.6f}", swing_v=f"{stable['vpp']['w2']:.6f}",
               irms_ma=f"{1e3 * stable['irms']['w2']:.6f}", raw_rms_ps=f"{jitter['unfiltered_rms_ps']:.4f}",
               filtered_rms_ps=f"{jitter['rms_ps']:.4f}", periods=jitter["periods"],
               filtered_adjacent_ps=f"{jitter['wander']['adjacent_difference_rms_ps']:.4f}",
               edge_phase_re=f"{c.real:.6e}", edge_phase_im=f"{c.imag:.6e}")
    if phase:
        row = noise.phase_row(t[::PHASE_STRIDE], clock[::PHASE_STRIDE], unit["deck_text"], level)
        out.update(carrier_hz=f"{row['carrier_hz']:.3f}", enbw_hz=f"{row['enbw_hz']:.3f}", spectra=row["spectra"],
                   s_phi=f"{row['s_phi']:.6e}", l_dbc_hz=f"{row['l_dbc_hz']:.4f}")
    return out


def read(job: str, job_id: str, workers: int) -> None:
    request, run = BUILD / job / "decks" / "batch.json", BUILD / job / "run"
    sealed = run / noise.KLT_SEALED_REPORT
    report = (json.loads(sealed.read_text()) if sealed.is_file()
              else noise.klt_sim(request, run, "--backend", "batch", "--attach", job_id))
    units = noise.collected_units(report, run, request.parent)
    writer = csv.DictWriter(sys.stdout, FIELDS, lineterminator="\n")
    writer.writeheader()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(reading, [(name, unit, 0.5 * dut.NOMINAL.vdd) for name, unit in units.items()]):
            writer.writerow(row)
            sys.stdout.flush()


def recorded(path: Path = RECORD, key: str = "unit") -> dict[str, dict]:
    with path.open() as handle:
        return {row[key]: row for row in csv.DictReader(handle)}


def steady(row: dict) -> bool:
    """Whether a phase record's raw periods stay under ``STEADY_PS`` in every
    block that reaches into its measured segment."""
    period = dut.FIXTURES["N"].t_cycle
    discarded = int((T_PHASE_S - SEGMENT_S - float(row["first_edge_s"])) / (BLOCK * period))
    return max(map(float, row["block_rms_ps"].split()[discarded:])) < STEADY_PS


def phase_records(rows: dict[str, dict]) -> dict[int, dict]:
    """The phase-noise records of the realizations that ran, by number."""
    out = {}
    for r in range(1, REALIZATIONS + 1):
        row = rows.get(phase_unit(r), {"status": "missing"})
        if row["status"] == "pass":
            out[r] = {"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(row["enbw_hz"]),
                      "spectra": int(row["spectra"]),
                      **{key: float(row[key]) for key in ("enbw_hz", "carrier_hz", "s_phi")}}
    return out


PAIRS = (("series_t200_all", "series_t400_all"), ("series_t400_all", "series_t800_all"),
         ("series_t200_all", "series_t400_all_h1250ps"),
         ("series_t200_det", "series_t400_det"), ("series_t400_det", "series_t800_det"))


def pair(rows: dict[str, dict], coarse: str, fine: str) -> dict:
    """The draft's step comparison of two recorded units, and the size of the
    difference of their phase at +10 kHz against the coarse one's."""
    records = [{"settled": rows[u]["settled"] == "True",
                "jitter": {"rms_ps": float(rows[u]["filtered_rms_ps"]), "status": "incomplete"}} for u in (coarse, fine)]
    a, b = (complex(float(rows[u]["edge_phase_re"]), float(rows[u]["edge_phase_im"])) for u in (coarse, fine))
    return {**noise.step_convergence(*records), "phase_difference_db": 20 * math.log10(abs(a - b) / abs(a))}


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
    if not STEP_PAIRS.is_file():
        return
    pairs = recorded(STEP_PAIRS, "realization").values()
    coarse, fine = ([complex(float(p[f"{tag}_re"]), float(p[f"{tag}_im"])) for p in pairs] for tag in ("t200", "t400"))
    power = [sum(abs(c) ** 2 for c in side) for side in (coarse, fine)]
    cross = abs(sum(a.conjugate() * b for a, b in zip(coarse, fine))) ** 2 / (power[0] * power[1])
    level = [10 * math.log10(p / len(pairs) * dut.FIXTURES["N"].t_cycle) for p in power]
    print(f"one noise sequence at two steps, {len(pairs)} pairs: L = {level[0]:.2f} dBc/Hz at T/200, {level[1]:.2f} at "
          f"T/400, coherence^2 {cross:.3f}")


def grid_edges(path: Path, level: float, stride: int = 20) -> list[float]:
    """The rising crossings of ``noise.crossings`` read straight from the file:
    ``jit.txt`` is two ten-digit columns, so sample ``k`` sits at a fixed byte
    and only every ``stride``-th one is read until a pair brackets an edge."""
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        count = len(data) // LINE
        if len(data) != count * LINE or any(data[k * LINE - 1] != 10 for k in (1, count // 2, count)):
            raise ValueError(f"{path}: not a fixed-width export")

        def value(k: int) -> float:
            return float(data[k * LINE + LINE // 2:(k + 1) * LINE])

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


def record_edges(unit: str) -> list[float]:
    job = next(job for job, members in JOBS.items() if unit in members)
    return grid_edges(BUILD / job / "run" / unit / "jit.txt", 0.5 * dut.NOMINAL.vdd)


def state(unit: str) -> dict:
    edges = record_edges(unit)
    found = blocks(edges)
    return {"unit": unit, "first_edge_s": f"{edges[0]:.9e}", "edges": len(edges),
            "alternating_blocks": sum(lag < ALTERNATING for _, lag in found), "blocks": len(found),
            "block_rms_ps": " ".join(f"{rms:.2f}" for rms, _ in found),
            "block_lag1": " ".join(f"{lag:.2f}" for _, lag in found)}


def step_pair(realization: int) -> dict:
    """The +10 kHz phase of one noise sequence at the two steps, over the
    interval of the ``T/400`` record."""
    fine, coarse = record_edges(step_unit(realization)), record_edges(phase_unit(realization))
    out = {"realization": realization, "start_s": f"{fine[0]:.9e}", "stop_s": f"{fine[-1]:.9e}"}
    for tag, edges in (("t200", coarse), ("t400", fine)):
        c = edge_phase(edges, fine[0], fine[-1])
        out |= {f"{tag}_re": f"{c.real:.6e}", f"{tag}_im": f"{c.imag:.6e}",
                f"{tag}_l_dbc_hz": f"{10 * math.log10(abs(c) ** 2 * dut.FIXTURES['N'].t_cycle):.3f}"}
    return out


def table(function, tasks: list, workers: int) -> None:
    with ProcessPoolExecutor(max_workers=workers) as pool:
        writer = None
        for row in pool.map(function, tasks):
            if writer is None:
                writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            sys.stdout.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("compose").add_argument("jobs", nargs="*", metavar="job", help=" ".join(JOBS))
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=JOBS)
    reader.add_argument("job_id")
    commands.add_parser("summary")
    states = commands.add_parser("states")
    states.add_argument("jobs", nargs="*", metavar="job", help=" ".join(JOBS))
    for sub in (reader, states, commands.add_parser("pairs")):
        sub.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    jobs = getattr(args, "jobs", None) or list(JOBS)
    if unknown := set(jobs) - set(JOBS):
        parser.error(f"no job {sorted(unknown)}")
    if args.command == "read":
        read(args.job, args.job_id, args.workers)
    elif args.command == "states":
        table(state, [unit for job in jobs for unit in JOBS[job]], args.workers)
    elif args.command == "pairs":
        table(step_pair, list(range(1, STEP_REALIZATIONS + 1)), args.workers)
    elif args.command == "compose":
        compose(jobs)
    else:
        summary()


if __name__ == "__main__":
    main()
