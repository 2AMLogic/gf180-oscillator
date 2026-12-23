#!/usr/bin/env python3
"""The crystal's driver under a constant current (README section 30).

Section 27 computed the output chain's phase noise from the shift of its
edges under a constant current in one instance at a time. This script does
the same for the candidate's other fifteen MOS instances, the sustaining
stage and its bias among them, whose noise reaches the clock through the
oscillation itself. A current that is constant over a cycle is the slow limit
of a device's 1/f noise, and at +10 kHz it moves the carrier: by ``K``
hertz per ampere, read here from the period of the deterministic deck with
the current in the drain-source port of one instance. ``K`` is the DC term
of that port's impulse sensitivity, and the one-sided current PSD ``S`` of a
period-stationary source becomes ``L = K^2 S / (2 f^2)`` at offset ``f``.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/driver_noise.py run [--workers 2]

runs, on this host, the deterministic twin of the phase deck (``T/400``
with ``trtol`` 1/16, where a block mean is steady to 0.1 ppm; the seeded
start of section 26; six thousand cycles) with ``CURRENT_SHARE`` of
the instance's operating-point drain current in each direction and once
without a current, and writes ``driver-current-20261223.csv``: the mean
period of each of the two whole blocks of ``BLOCK`` periods in the export.

    ... driver_noise.py summary

reads the CSV, gives ``K`` of every instance from its two directions and the
1/f phase noise at +10 kHz it predicts for the period-average source of the
candidate's decks (``switching-sources.json``), each instance alone and all
of them together. The thermal part of the same sources needs the whole
impulse sensitivity function, not its DC term, and is not computed here.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import seeded_pair as seeded
import settled_records as base
from harness import dut, noise

BUILD = base.HERE / "_build" / "driver"
RECORD = base.HERE / "driver-current-20261223.csv"
STEPS = 400
TRTOL = 0.0625
CYCLES = 6000
EXPORT = 3000
BLOCK = 1000
CURRENT_SHARE = 0.1
CURRENT_FLOOR_A = 1e-6
# Drain current of each instance at the enabled operating point, in A
# (``operating_point_deck`` with the instance currents printed).
DRAIN_CURRENT_A = {"mdp1": 144.843e-6, "mdp2": 145.404e-6, "mtail": 290.247e-6, "mlm": 144.843e-6,
                   "mlr": 145.404e-6, "miref": 24.568e-6, "mref": 24.568e-6, "mpbd": 24.456e-6,
                   "mnm": 24.456e-6, "mnbd": 24.158e-6, "menn": 48.614e-6, "menp": 0.0, "menip": 0.0,
                   "menin": 0.0, "mpdn": 0.0}
FIELDS = ("unit", "status", "deck_sha256", "jit_sha256", "settled", "swing_v", "irms_ma",
          "block_period_ps", "mean_period_ps", "accepted", "rejected")


def ports(dut_lines: list[str] | None = None) -> dict[str, tuple[str, str]]:
    """The drain and source nodes of every MOS instance of the candidate
    outside the output chain, on the top level of the candidate deck: the
    port each deck puts the instance's noise current through."""
    lines = dut_lines if dut_lines is not None else dut.load_dut()
    found = {dev["name"]: (dev["d"], dev["s"]) for dev in noise.dut_devices("\n".join([*lines, noise.X1_CARD]))
             if dev["name"] not in noise.BUFFER_DEVICES}
    if set(found) != set(DRAIN_CURRENT_A):
        raise ValueError("the candidate's instances outside the output chain are not those of DRAIN_CURRENT_A")
    return found


def current(name: str) -> float:
    """The current put through an instance's port: ``CURRENT_SHARE`` of its
    operating-point drain current, and the floor where there is none."""
    return max(CURRENT_SHARE * DRAIN_CURRENT_A[name], CURRENT_FLOOR_A)


def unit(name: str, direction: int) -> str:
    return f"driver_{name}_{'plus' if direction > 0 else 'minus'}"


def twin() -> str:
    """The deterministic phase deck at ``STEPS``: section 26's seeded start,
    six thousand cycles, the last ``EXPORT`` exported at the step's own grid."""
    fx = dut.FIXTURES["N"]
    return seeded.deck(STEPS, None, hold=base.HOLD_S[STEPS], t_en=CYCLES * fx.t_cycle, tail=2 * dut.T_RAMP,
                       window=5e-5, jit_cycles=EXPORT, jit_per_cycle=STEPS,
                       seed_a=base.SEED_FACTOR * noise.settled_seed(), solver={"trtol": TRTOL})


def deck(name: str | None = None, direction: int = 1) -> str:
    """``twin`` with ``current(name)`` amperes through the drain-source port
    of instance ``name``, in the direction of the device's own drain current
    (``direction``), or without a current (``name`` None)."""
    text = twin()
    if name is None:
        return text
    found = ports()
    if direction not in (-1, 1) or name not in found:
        raise ValueError("need an instance outside the output chain and a direction of +1 or -1")
    drain, source = found[name]
    head, rest = text.split(".control", 1)
    return head.rstrip("\n") + f"\nIdrive {drain} {source} {direction * current(name)!r}\n.control" + rest


def decks() -> dict[str, str]:
    return {"driver_ref": deck(), **{unit(name, sign): deck(name, sign) for name in ports() for sign in (1, -1)}}


def blocks(edge_times: list[float]) -> list[float]:
    """Mean period (ps) of every whole ``BLOCK`` of adjacent periods."""
    periods = [1e12 * (b - a) for a, b in zip(edge_times, edge_times[1:])]
    return [sum(periods[k:k + BLOCK]) / BLOCK
            for k in range(0, len(periods) - BLOCK + 1, BLOCK)]


def run(task: tuple[str, str]) -> dict:
    """The ``run`` row of one deck, run on this host."""
    name, text = task
    path, log = noise.run_deck(text, BUILD / name, name, timeout=1800.0)
    directory = path.parent
    row = {"unit": name, "status": "pass", "deck_sha256": noise.hashlib.sha256(text.encode()).hexdigest()[:16],
           "jit_sha256": noise._sha256(directory / "jit.txt")[:16]}
    t, (clock,) = noise.parse_wrdata(directory / "jit.txt")
    found = blocks(noise.crossings(t, clock, 0.5 * dut.NOMINAL.vdd, rising=True))
    result = noise.settling_result(log, directory, text, dut.NOMINAL, dut.FIXTURES["N"])
    row.update(block_period_ps=" ".join(f"{value:.5f}" for value in found),
               mean_period_ps=f"{sum(found) / len(found):.5f}", settled=result["settled"],
               swing_v=f"{result['stability']['vpp']['w2']:.6f}", irms_ma=f"{1e3 * result['stability']['irms']['w2']:.6f}",
               **noise.transient_points(log))
    return row


def write(decks_by_name: dict[str, str], workers: int) -> None:
    """Run every deck and write ``RECORD``."""
    rows = [run(("driver_ref", decks_by_name["driver_ref"]))]
    print("driver_ref", rows[0]["mean_period_ps"], flush=True)
    rest = [(name, text) for name, text in decks_by_name.items() if name != "driver_ref"]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(run, rest):
            rows.append(row)
            print(row["unit"], row["mean_period_ps"], flush=True)
    with RECORD.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["unit"]))


def recorded(path: Path = RECORD) -> dict[str, dict]:
    with path.open() as handle:
        return {row["unit"]: row for row in csv.DictReader(handle)}


def sensitivity(reference: list[float], plus: list[float], minus: list[float], ampere: float) -> dict:
    """``K`` in Hz/A from the mean period in ps of the reference deck and of
    the two directions: the frequency each direction moves by, over the
    current. The odd part (half their difference) is ``K``; the even part
    (their mean, the shift a current of either sign gives) is kept apart. The
    standard error of ``K`` is the scatter of its block values."""
    if not (len(reference) == len(plus) == len(minus) and len(reference) >= 2):
        raise ValueError("need the same number of at least two blocks in the three decks")
    moves = [[(ref - value) / (ref * value) for ref, value in zip(reference, values)] for values in (plus, minus)]
    odd = [1e12 * (a - b) / 2.0 for a, b in zip(*moves)]
    even = [1e12 * (a + b) / 2.0 for a, b in zip(*moves)]
    mean = sum(odd) / len(odd)
    error = math.sqrt(sum((x - mean) ** 2 for x in odd) / (len(odd) - 1) / len(odd))
    return {"k_hz_per_a": mean / ampere, "k_error_hz_per_a": error / ampere, "even_hz_per_a": sum(even) / len(even) / ampere,
            "blocks_hz": odd}


def phase_noise(k_hz_per_a: float, psd: float, offset: float = noise.OFFSET) -> float:
    """``L`` in dBc/Hz at ``offset`` of a current of one-sided PSD ``psd``
    (A^2/Hz) that moves the carrier by ``k_hz_per_a`` hertz per ampere."""
    if k_hz_per_a == 0.0 or psd <= 0.0 or offset <= 0.0:
        return -math.inf
    return 10.0 * math.log10(k_hz_per_a ** 2 * psd / (2.0 * offset ** 2))


def summary(path: Path = RECORD) -> None:
    rows, sources = recorded(path), {d["name"]: d for d in json.loads((base.HERE / "switching-sources.json").read_text())["devices"]}
    reference = [float(v) for v in rows["driver_ref"]["block_period_ps"].split()]
    total = 0.0
    print(f"reference period {sum(reference) / len(reference):.5f} ps, blocks {rows['driver_ref']['block_period_ps']}")
    for name in ports():
        plus, minus = rows.get(unit(name, 1)), rows.get(unit(name, -1))
        if plus is None or minus is None or plus["status"] != "pass" or minus["status"] != "pass":
            print(f"{name:6s} not run")
            continue
        found = sensitivity(reference, [float(v) for v in plus["block_period_ps"].split()],
                            [float(v) for v in minus["block_period_ps"].split()], current(name))
        level = phase_noise(found["k_hz_per_a"], sources[name]["flicker_at_offset"])
        total += 10 ** (level / 10.0)
        blocks = " / ".join(f"{b:.3e}" for b in found["blocks_hz"])
        print(f"{name:6s} {current(name) * 1e6:7.3f} uA  K = {found['k_hz_per_a']:9.3e} "
              f"+- {found['k_error_hz_per_a']:9.3e} Hz/A (even {found['even_hz_per_a']:9.3e})  "
              f"L(10 kHz) = {level:7.2f} dBc/Hz  blocks {blocks}")
    print(f"all fifteen, 1/f at +10 kHz: {10.0 * math.log10(total):.2f} dBc/Hz")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run")
    runner.add_argument("--workers", type=int, default=2)
    commands.add_parser("summary")
    commands.add_parser("decks")
    args = parser.parse_args()
    if args.command == "decks":
        for name, text in decks().items():
            print(name, noise.hashlib.sha256(text.encode()).hexdigest()[:16])
    elif args.command == "run":
        write(decks(), max(1, args.workers))
    else:
        summary()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
