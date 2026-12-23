"""Measure the section 23 source realizations at +10 kHz in two adjacent windows.

The default calculation writes one CSV row per source and hold using Python's
standard library. --planted checks one fitted source on a clock in ngspice.
See section 25 of README.md for the measurement settings.
"""

import argparse
import csv
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import seeded_pair
from harness import dut, noise

# Section 13's 34 ms planted clock discards 220 us, then measures 22
# segments of 1.51 ms. Allow 15 ms for DUT startup as in section 14.
FIRST_S = 0.01522
SEGMENT_S = 1.51e-3
WINDOW_S = 22 * SEGMENT_S
RECORD = Path(__file__).with_name("shifted-source-levels-20261223.csv")


def levels(task: tuple[int, float, dict]) -> tuple:
    steps, hold, source = task
    # Include the hold response in the source level before solving for gain.
    errors = []
    for start in (FIRST_S, FIRST_S + WINDOW_S):
        ratio = noise.held_spectrum(source["stream"], hold, start, WINDOW_S, [noise.OFFSET],
                                    bin_target=noise.OFFSET * SEGMENT_S, shift=source["shift"])[noise.OFFSET]
        errors.append(10 * math.log10(ratio) + noise.hold_power_db(noise.OFFSET, hold))
    fit_db, holdout_db = errors
    return (steps, hold, source["device"], source["kind"], source["stream"], source["shift"],
            f"{fit_db:.5f}", f"{holdout_db:.5f}", f"{10 ** (-fit_db / 20):.7f}", f"{holdout_db - fit_db:.5f}")


def planted_clock(task: tuple[dict, str, Path]) -> dict:
    row, window, root = task
    hold = float(row["hold_s"])
    # Start the sequence 220 us before the estimator's measurement window.
    start = FIRST_S - 220e-6 + (WINDOW_S if window == "holdout" else 0)
    shift = int(row["shift_samples"]) + round(start / hold)
    plant = noise.PHASE_PLANT * float(row["amplitude_gain"]) ** 2
    deck = noise.planted_phase_deck(plant, 24e6, 3.3, hold, 0.034, source="held",
                                    stream=int(row["stream"]), shift=shift)
    directory = root / f"t{row['steps_per_cycle']}-{window}"
    path, _ = noise.run_deck(deck, directory, "phase")
    export = directory / "pn.txt"
    t, (clock,) = noise.parse_wrdata(export)
    return dict(steps_per_cycle=int(row["steps_per_cycle"]), window=window, shift=shift, samples=len(t),
                deck_sha256=noise._sha256(path), export_sha256=noise._sha256(export),
                **noise.phase_row(t, clock, deck, 1.65))


def write_levels(pool: ProcessPoolExecutor) -> None:
    tasks = []
    crystal = {"kind": "motional", "device": "Rm", "stream": 0, "shift": 0}
    lines = dut.load_dut()
    for steps in (100, 200):
        hold = seeded_pair.HOLD_S[steps]
        injection = seeded_pair.device_injection(lines, hold)
        tasks.extend((steps, hold, source) for source in (crystal, *injection.sources))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("steps_per_cycle", "hold_s", "device", "source", "stream", "shift_samples",
                     "fit_level_db", "holdout_level_db", "amplitude_gain", "corrected_holdout_db"))
    writer.writerows(pool.map(levels, tasks))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1, help="maximum concurrent calculations")
    parser.add_argument("--planted", type=Path, metavar="DIR",
                        help="run the four ngspice mdp2 controls using the recorded gains and write waveforms under DIR")
    args = parser.parse_args()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        if args.planted is None:
            write_levels(pool)
            return
        with RECORD.open() as f:
            rows = [r for r in csv.DictReader(f) if (r["device"], r["source"]) == ("mdp2", "flicker")]
        if sorted(r["steps_per_cycle"] for r in rows) != ["100", "200"]:
            raise ValueError("expected one recorded mdp2 flicker source at each hold")
        tasks = [(row, window, args.planted) for row in rows for window in ("fit", "holdout")]
        for record in pool.map(planted_clock, tasks):
            print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
