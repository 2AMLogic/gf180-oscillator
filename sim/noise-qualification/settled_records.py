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

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/settled_records.py compose

writes ``batch.json`` per job under ``_build/fleet/settled/<job>/decks``,
prints the deck hashes and dry-runs each request; nothing is submitted.
Submit the jobs one after another: simultaneous launches count each other's
capacity reservations and can all be refused.

    ... settled_records.py read <job> <job-id> [--workers N]

collects a finished job into ``_build/fleet/settled/<job>/run`` and prints one
JSON line per unit: the settling check, the PERIOD-JITTER reading and, for a
phase record, the PHASE-NOISE estimate of its one segment.
"""

from __future__ import annotations

import argparse
import cmath
import json
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import seeded_pair
from harness import dut, noise

BUILD = Path(__file__).resolve().parent / "_build" / "fleet" / "settled"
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
POOL = 8
UNIT_S = 3460.0
JOB_S = 3590.0
# The demodulator reads every fourth exported sample: 50 per carrier period,
# where it needs 8 (section 26 compares the two on one record).
PHASE_STRIDE = 4
SEGMENT_S = 1.51e-3


def phase_unit(realization: int) -> str:
    return f"phase_t200_r{realization:02d}"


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
    return units


UNITS = tuple(unit_options())
JOBS = {"series": UNITS[:POOL], "phase-a": UNITS[POOL:2 * POOL], "phase-b": UNITS[2 * POOL:3 * POOL],
        "phase-c": UNITS[3 * POOL:]}


def deck(unit_id: str) -> str:
    return seeded_pair.deck(**unit_options()[unit_id])


def compose() -> None:
    for job, members in JOBS.items():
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


def reading(task: tuple[str, dict, float]) -> dict:
    name, unit, level = task
    out = {"unit": name, "status": unit["status"], "duration_s": unit.get("duration_s"),
           "deck": unit["deck_sha256"][:16], "files": {f: d[:16] for f, d in unit["files"].items()}}
    if unit["status"] != "pass":
        return out
    result = noise.settling_result(unit["log"], unit["directory"], unit["deck_text"], dut.NOMINAL, dut.FIXTURES["N"])
    jitter = result["jitter"]
    out.update(settled=result["settled"], stability=result["stability"], clock=result["clock"],
               swing_v=[w["vpp"] for w in result["trajectory"]], irms_a=[w["irms"] for w in result["trajectory"]],
               jitter={k: jitter[k] for k in ("rms_ps", "periods", "status", "unfiltered_rms_ps")},
               adjacent_ps=jitter["wander"]["adjacent_difference_rms_ps"], block_sd_ps=jitter["wander"]["block_sd_ps"])
    t, (clock,) = noise.parse_wrdata(unit["directory"] / "jit.txt")
    edges = noise.crossings(t, clock, level, rising=True)
    phase = name.startswith("phase_")
    start = T_PHASE_S - SEGMENT_S if phase else edges[0]
    c = edge_phase(edges, start, edges[-1])
    out["edge_phase"] = [c.real, c.imag]
    if phase:
        out["phase"] = noise.phase_row(t[::PHASE_STRIDE], clock[::PHASE_STRIDE], unit["deck_text"], level)
    return out


def read(job: str, job_id: str, workers: int) -> None:
    request = BUILD / job / "decks" / "batch.json"
    run = BUILD / job / "run"
    report = (json.loads((run / noise.KLT_SEALED_REPORT).read_text()) if (run / noise.KLT_SEALED_REPORT).is_file()
              else noise.klt_sim(request, run, "--backend", "batch", "--attach", job_id))
    units = noise.collected_units(report, run, request.parent)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(reading, [(name, unit, 0.5 * dut.NOMINAL.vdd) for name, unit in units.items()]):
            print(json.dumps(row), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("compose")
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=JOBS)
    reader.add_argument("job_id")
    reader.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.command == "compose":
        compose()
    else:
        read(args.job, args.job_id, args.workers)


if __name__ == "__main__":
    main()
