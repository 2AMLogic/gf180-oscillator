#!/usr/bin/env python3
"""Compose and read the settled records of README section 27, whose solver
refines its step at the clock edges.

With ngspice's defaults the settled decks of section 26 run at their maximum
step through every edge of the output chain, and the edges can lock into two
alternating positions. ``trtol``, the factor by which the engine lets a step
exceed its truncation-error estimate, brings the refinement back. The step
that estimate allows goes with the square root of ``trtol`` under the
trapezoidal rule, so halving every step takes half the maximum step and a
quarter of ``trtol``.

* ``pair``: realizations 1 to 8 of the every-source deck at ``T/200`` with
  ``trtol`` 1 and at ``T/400`` with ``trtol`` 0.25, hold halved and export
  doubled: the draft's PERIOD-JITTER comparison over eight noise sequences.
  The ``T/200`` decks read the noise sequences of section 26's ``phase-a`` and
  ``step`` decks.
* ``half``: the same eight at ``T/800`` with ``trtol`` 1/16, half of every step
  and of the hold of the ``T/400`` decks again.
* ``fine``: the same eight at ``T/400`` with ``trtol`` 1/16, which halves the
  truncation-limited steps of the phase decks.
* ``phase-a``, ``phase-b``, ``phase-c``: 24 PHASE-NOISE realizations at
  ``T/200`` with ``trtol`` 0.25, on the ``simlong`` profile. They are the
  records of section 26 with every source on a dense stream
  (``noise.DENSE_STREAMS``), whose level at +10 kHz averages out.
* ``chain-cyclo``, ``chain-stationary``: the output chain alone behind the
  recorded crystal node, realizations 1 to 8 at the step, tolerance and length
  of the phase decks. In the first every source follows the noise of its
  instance over the period, measured with 42 ps between the biases inside the
  clock edges (``chain_noise.py``); in the second the same sequences have
  the period averages the candidate's decks use.
* ``chain-fine``: 5,000 periods of both, realizations 1 to 4, at ``T/800`` with
  ``trtol`` 1/64 and the same hold, where the solver adds little of its own.

The commands are those of ``settled_records.py``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/edge_steps.py compose [job ...]
    ... edge_steps.py read <job> <job-id> [--workers N]
    ... edge_steps.py states [job ...] [--workers N]
    ... edge_steps.py summary

and two more run on this host:

    ... edge_steps.py levels [workers]

writes the level at +10 kHz of every source, pooled over the measured segments
of the 24 realizations, on the streams of section 26's phase decks and on the
dense ones (``LEVELS``), and

    ... edge_steps.py probe <name>

prints the solver's accepted and rejected steps and the edge jitter over the
first 50 us of realization 8, the one that alternates for a whole record at
the defaults, or 200 us of realization 4, at another step or tolerance
(``PROBES``), or over 400 periods of the output chain (``CHAIN_PROBES``).
"""

from __future__ import annotations

import csv
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor

import chain_noise
import settled_records as base
from harness import noise

BUILD = base.BUILD.with_name("edges")
RECORD = base.HERE / "edge-steps-20261223.csv"
STATES = base.HERE / "edge-step-states-20261223.csv"
LEVELS = base.HERE / "edge-step-source-levels-20261223.csv"
# ``trtol`` of the decks at each step in ``pair``, of the phase decks and of ``fine``.
TRTOL = {200: 1.0, 400: 0.25, 800: 0.0625}
PHASE_TRTOL = 0.25
FINE_TRTOL = 0.0625
REALIZATIONS = range(1, 9)
PHASES = {"phase-a": range(1, 9), "phase-b": range(9, 17), "phase-c": range(17, 25)}

# Realization, maximum steps per cycle, tolerances, EN interval and exported
# periods of the local decks. 7 is ngspice's default ``trtol``, stated so that
# the deck prints its step counts.
PROBES = {"default": (8, 200, {"trtol": 7.0}, 5e-5, 1000), "chgtol": (8, 200, {"chgtol": 1e-16}, 5e-5, 1000),
          "trtol-1": (8, 200, {"trtol": 1.0}, 5e-5, 1000), "trtol-0.3": (8, 200, {"trtol": 0.3}, 5e-5, 1000),
          "trtol-0.1": (8, 200, {"trtol": 0.1}, 5e-5, 1000), "t100": (8, 100, {"trtol": 0.1}, 5e-5, 1000),
          "r4-trtol-1": (4, 200, {"trtol": 1.0}, 2e-4, 2400), "r4-trtol-0.25": (4, 200, {"trtol": 0.25}, 2e-4, 2400)}
PROBE_BLOCK = 200
MODES = chain_noise.MODES
CHAINS = {f"chain-{mode}": tuple((mode, r) for r in REALIZATIONS) for mode in MODES}
CHAIN_FINE = tuple((mode, r) for r in range(1, 5) for mode in MODES)
CHAIN_FINE_PERIODS = 5000


def pair_unit(steps: int, realization: int) -> str:
    return f"lte_t{steps}_r{realization:02d}"


def fine_unit(realization: int) -> str:
    return f"fine_t400_r{realization:02d}"


def phase_unit(realization: int) -> str:
    return f"phase_lte_r{realization:02d}"


def chain_unit(mode: str, realization: int, steps: int = 200) -> str:
    return f"chain_{mode}{'' if steps == 200 else f'_t{steps}'}_r{realization:02d}"


JOBS = {"pair": tuple(pair_unit(steps, r) for steps in (400, 200) for r in REALIZATIONS),
        "half": tuple(pair_unit(800, r) for r in REALIZATIONS),
        "fine": tuple(fine_unit(r) for r in REALIZATIONS),
        **{job: tuple(phase_unit(r) for r in members) for job, members in PHASES.items()},
        **{job: tuple(chain_unit(*member) for member in members) for job, members in CHAINS.items()},
        "chain-fine": tuple(chain_unit(*member, 800) for member in CHAIN_FINE)}


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit of the candidate by id."""
    recorded = base.unit_options()
    units = {pair_unit(steps, r): dict(recorded[f"series_t{steps}_all"], shift=r * noise.REALIZATION_STRIDE,
                                       solver={"trtol": TRTOL[steps]})
             for steps in TRTOL for r in REALIZATIONS}
    units.update({fine_unit(r): dict(units[pair_unit(400, r)], solver={"trtol": FINE_TRTOL}) for r in REALIZATIONS})
    units.update({phase_unit(r): dict(recorded[base.phase_unit(r)], solver={"trtol": PHASE_TRTOL}, dense=True)
                  for members in PHASES.values() for r in members})
    return units


def deck(unit_id: str) -> str:
    for mode in MODES:
        if unit_id.startswith(f"chain_{mode}_r"):
            return chain_noise.chain_deck(mode, int(unit_id[-2:]))
        if unit_id.startswith(f"chain_{mode}_t800_r"):
            return chain_noise.chain_deck(mode, int(unit_id[-2:]), CHAIN_FINE_PERIODS, 800)
    return base.seeded_pair.deck(**unit_options()[unit_id])


CHAIN_PROBES = {f"chain-{mode}-t{steps}": (mode, steps) for mode in MODES for steps in chain_noise.TRTOL}
CHAIN_PROBE_PERIODS = 400


def probe_deck(name: str) -> str:
    if name in CHAIN_PROBES:
        mode, steps = CHAIN_PROBES[name]
        return chain_noise.chain_deck(mode, 1, CHAIN_PROBE_PERIODS, steps)
    realization, steps, solver, t_en, cycles = PROBES[name]
    return base.seeded_pair.deck(**dict(base.unit_options()[base.phase_unit(realization)], steps=steps, solver=solver,
                                        t_en=t_en, jit_cycles=cycles, window=2e-5))


def edge_jitter(periods: list[float]) -> float:
    """The period RMS of a clock with white edge noise and the adjacent-period
    differences of ``periods``: their RMS over the square root of 3. A slow
    drift, such as the ring still settling, hardly enters it."""
    steps = [(b - a) ** 2 for a, b in zip(periods, periods[1:])]
    return math.sqrt(sum(steps) / len(steps) / 3.0)


def probe(name: str) -> None:
    text, out = probe_deck(name), BUILD / "probe" / name
    out.mkdir(parents=True, exist_ok=True)
    _, log = noise.run_deck(text, out, "probe", timeout=600.0)
    edges = base.grid_edges(out / "jit.txt", 0.5 * base.dut.NOMINAL.vdd)
    periods = [1e12 * (b - a) for a, b in zip(edges, edges[1:])]
    print(name, noise.hashlib.sha256(text.encode()).hexdigest()[:16], noise._sha256(out / "jit.txt")[:16],
          noise.transient_points(log), len(edges), f"edges, raw period RMS {noise.period_jitter(edges)['rms_ps']:.3f} ps,"
          f" edge jitter (ps) per {PROBE_BLOCK} periods:",
          " ".join(f"{edge_jitter(periods[k:k + PROBE_BLOCK]):.2f}"
                   for k in range(0, len(periods) - PROBE_BLOCK + 1, PROBE_BLOCK)))


def reading(task: tuple[str, dict, float]) -> dict:
    """:func:`settled_records.reading`, and for the output chain, which has
    no crystal to settle, the same jitter and phase-noise columns read from its raw
    clock the same way."""
    name, unit, level = task
    if not name.startswith("chain_") or unit["status"] != "pass":
        return base.reading(task)
    t, (clock, _) = noise.parse_wrdata(unit["directory"] / "jit.txt")
    edges = noise.crossings(t, noise.single_pole(t, clock, noise.FILTER_FC), level, rising=True)[-noise.CROSSINGS:]
    raw = noise.crossings(t, clock, level, rising=True)[-noise.CROSSINGS:]
    wander = noise.period_wander(edges)
    phase = {}
    if t[-1] - t[0] > base.SEGMENT_S:
        row = noise.phase_noise(t, clock, level)
        phase = {"carrier_hz": f"{row['carrier_hz']:.3f}", "enbw_hz": f"{row['enbw_hz']:.3f}", "spectra": row["spectra"],
                 "s_phi": f"{row['s_phi']:.6e}", "l_dbc_hz": f"{row['l_dbc_hz']:.4f}"}
    return {"unit": name, "status": unit["status"], "unit_s": unit.get("duration_s"),
            "deck_sha256": unit["deck_sha256"][:16], "jit_sha256": unit["files"]["jit.txt"][:16],
            "raw_rms_ps": f"{noise.period_jitter(raw)['rms_ps']:.4f}",
            "filtered_rms_ps": f"{noise.period_jitter(edges)['rms_ps']:.4f}", "periods": len(edges) - 1,
            "filtered_adjacent_ps": f"{wander['adjacent_difference_rms_ps']:.4f}", **phase,
            **noise.transient_points(unit["log"])}


CAMPAIGN = base.Campaign(BUILD, JOBS, deck, (*base.FIELDS, "accepted", "rejected"), tuple(PHASES), reading)


def phase_sources(dense: bool = True) -> list[dict]:
    """Every held source of the phase decks at realization 0, or with
    ``dense`` false of those of section 26."""
    injection = base.seeded_pair.device_injection(base.dut.load_dut(), base.HOLD_S[200], dense=dense)
    crystal = {"kind": "motional", "device": "Rm", "stream": noise.DENSE_STREAMS if dense else 0, "shift": 0}
    return [crystal, *injection.sources]


def held_level(task: tuple[int, int]) -> float:
    """Power of one held sequence at +10 kHz over the segment a phase record
    measures, relative to its nominal white level: the estimator's window,
    detrend and bin. The export starts ``PHASE_CYCLES`` before EN falls and
    the demodulator discards what does not fill the segment."""
    stream, shift = task
    hold = base.HOLD_S[200]
    count = round(base.SEGMENT_S / hold)
    first = round(base.T_PHASE_S / hold) - count
    values = [noise.held_sample(k, stream, shift) for k in range(first, first + count)]
    return noise._segment_psd(noise._detrend(values), noise._hann(count), 1.0 / hold, noise.OFFSET) / (2.0 * hold)


def levels(workers: int) -> None:
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("device", "source", "stream", "realizations", "level_db", "standard_error_db"))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for s in (*phase_sources(dense=False), *phase_sources()):
            found = list(pool.map(held_level, [(s["stream"], s["shift"] + r * noise.REALIZATION_STRIDE)
                                               for members in PHASES.values() for r in members]))
            mean = sum(found) / len(found)
            error = math.sqrt(sum((x - mean) ** 2 for x in found) / (len(found) - 1) / len(found))
            writer.writerow((s["device"], s["kind"], s["stream"], len(found), f"{10 * math.log10(mean):.3f}",
                             f"{10 * math.log10(1.0 + error / mean):.3f}"))
            sys.stdout.flush()


def pooled_jitter(rows: dict[str, dict], units: list[str]) -> dict:
    """The filtered PERIOD-JITTER of several noise sequences: the root of the
    mean variance, with the scatter of the variances as its standard error."""
    variances = [float(rows[u]["filtered_rms_ps"]) ** 2 for u in units]
    n, mean = len(variances), sum(variances) / len(variances)
    error = math.sqrt(sum((v - mean) ** 2 for v in variances) / (n - 1) / n)
    rms = math.sqrt(mean)
    return {"records": n, "rms_ps": rms, "standard_error_ps": error / (2.0 * rms),
            "range_ps": [math.sqrt(min(variances)), math.sqrt(max(variances))],
            "settled": all(rows[u]["settled"] == "True" for u in units)}


GROUPS = {**{f"T/{steps}, trtol {TRTOL[steps]}": (lambda r, n=steps: pair_unit(n, r)) for steps in TRTOL},
          f"T/200, trtol {PHASE_TRTOL} (phase decks)": phase_unit,
          f"T/400, trtol {FINE_TRTOL}": fine_unit}
# Every step of the second is half the first's, at half the hold; in the last
# pair only the truncation-limited steps are.
COMPARED = ((0, 1), (1, 2), (3, 4), (1, 4))


def summary() -> None:
    rows, states = base.recorded(RECORD), base.recorded(STATES)
    pools = {}
    for name, unit in GROUPS.items():
        if units := [unit(r) for r in REALIZATIONS if unit(r) in rows]:
            pools[name] = pooled_jitter(rows, units)
            blocks = [float(x) for u in units for x in states[u]["block_rms_ps"].split()]
            print(f"{name}: {json.dumps(pools[name])}; raw blocks {min(blocks)} to {max(blocks)} ps")
    for pair in COMPARED:
        names = [list(GROUPS)[k] for k in pair]
        if all(name in pools for name in names):
            records = [{"settled": pools[n]["settled"], "jitter": {"rms_ps": pools[n]["rms_ps"], "status": "incomplete"}}
                       for n in names]
            print(" -> ".join(names), json.dumps(noise.step_convergence(*records)))
    fine = {mode: [chain_unit(mode, r, 800) for m, r in CHAIN_FINE if m == mode and chain_unit(mode, r, 800) in rows]
            for mode in MODES}
    for mode, units in fine.items():
        if len(units) > 1:
            variances = [float(rows[u]["raw_rms_ps"]) ** 2 for u in units]
            mean = sum(variances) / len(units)
            error = math.sqrt(sum((v - mean) ** 2 for v in variances) / (len(units) - 1) / len(units))
            print(f"chain at T/800, {mode}: raw period RMS {math.sqrt(mean):.4f} +- {error / (2.0 * math.sqrt(mean)):.4f} ps")
    ensembles = {"candidate": phase_unit, **{f"chain, {mode}": (lambda r, m=mode: chain_unit(m, r)) for mode in MODES}}
    for name, unit in ensembles.items():
        records = base.phase_records(rows, unit)
        if len(records) > 1:
            jitter = pooled_jitter({u: {"settled": "True", **rows[u]} for u in map(unit, records)}, list(map(unit, records)))
            print(f"phase noise, {name}: {json.dumps(noise.phase_ensemble(list(records.values())))}, by realization "
                  f"{ {r: round(10 * math.log10(x['s_phi'] / 2.0), 1) for r, x in records.items()} }; "
                  f"filtered period RMS {json.dumps(jitter)}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "probe" and sys.argv[2] in {**PROBES, **CHAIN_PROBES}:
        probe(sys.argv[2])
    elif sys.argv[1:2] == ["levels"]:
        levels(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    else:
        base.main(CAMPAIGN, summary, __doc__)
