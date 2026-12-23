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
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import seeded_pair
from harness import dut, noise

HERE = Path(__file__).resolve().parent
BUILD = HERE / "_build" / "fleet" / "settled"
RECORD = HERE / "settled-records-20261223.csv"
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


def recorded() -> dict[str, dict]:
    with RECORD.open() as handle:
        return {row["unit"]: row for row in csv.DictReader(handle)}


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
    rows = recorded()
    for coarse, fine in PAIRS:
        if rows.get(coarse, {}).get("status") == rows.get(fine, {}).get("status") == "pass":
            print(coarse, fine, json.dumps(pair(rows, coarse, fine)))
    print("phase noise", json.dumps(noise.phase_ensemble(list(phase_records(rows).values()))))
    readings = [float(rows[phase_unit(r)]["filtered_rms_ps"]) for r in phase_records(rows)]
    mean = sum(readings) / len(readings)
    print("filtered period jitter of the realizations (ps): mean", round(mean, 4), "standard deviation",
          round(math.sqrt(sum((x - mean) ** 2 for x in readings) / (len(readings) - 1)), 4),
          "range", min(readings), max(readings))


def source_coefficient(task: tuple[int, int]) -> complex:
    """Fourier coefficient at the offset of one held source over the measured
    segment, scaled so that its mean square is 1 at the nominal ``2 NT``."""
    stream, shift = task
    hold, first = HOLD_S[200], round((T_PHASE_S - SEGMENT_S) / HOLD_S[200])
    count = round(SEGMENT_S / hold)
    samples = noise._detrend([noise.held_sample(k, stream, shift) for k in range(first, first + count)])
    rotation, phasor, total, energy = cmath.exp(-2j * math.pi * noise.OFFSET * hold), 1 + 0j, 0j, 0.0
    for sample, weight in zip(samples, noise._hann(count)):
        total += sample * weight * phasor
        energy += weight * weight
        phasor *= rotation
    return total / math.sqrt(energy)


def sources(workers: int) -> None:
    rows, lines = recorded(), dut.load_dut()
    output = {r: complex(float(rows[phase_unit(r)]["edge_phase_re"]), float(rows[phase_unit(r)]["edge_phase_im"]))
              for r in phase_records(rows)}
    listed, tasks = [], []
    for r in output:
        shift = r * noise.REALIZATION_STRIDE
        held = [{"device": "Rm", "kind": "motional", "stream": 0, "shift": shift},
                *seeded_pair.device_injection(lines, HOLD_S[200], shift).sources]
        listed = [(s["device"], s["kind"], s["stream"]) for s in held]
        tasks += [(s["stream"], s["shift"]) for s in held]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        values = list(pool.map(source_coefficient, tasks, chunksize=4))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("device", "source", "stream", "mean_level_db", "coherence_with_output"))
    total = sum(abs(c) ** 2 for c in output.values())
    for k, name in enumerate(listed):
        own = values[k::len(listed)]
        power = sum(abs(v) ** 2 for v in own)
        cross = sum(c * v.conjugate() for c, v in zip(output.values(), own))
        writer.writerow((*name, f"{10 * math.log10(power / len(own)):.3f}", f"{abs(cross) ** 2 / (total * power):.4f}"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("compose")
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=JOBS)
    reader.add_argument("job_id")
    commands.add_parser("summary")
    for sub in (reader, commands.add_parser("sources")):
        sub.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.command == "read":
        read(args.job, args.job_id, args.workers)
    elif args.command == "sources":
        sources(args.workers)
    else:
        {"compose": compose, "summary": summary}[args.command]()


if __name__ == "__main__":
    main()
