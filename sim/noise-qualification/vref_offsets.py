#!/usr/bin/env python3
"""The transfer of ``vref`` to the two edges of CLK_OUT at four more offsets,
read by section 49's deterministic deck (README section 50).

Section 49 displaced ``vref`` with a sinusoid at 10 kHz and 30 kHz and read
each edge's response, 5.49 and 5.86 ns/V at 10 kHz and 5.79 and 6.61 at
30 kHz, rising with the offset as the feedback resistor's carry of XOUT's
level to XIN gives it. Its prediction of the sets' edges from the AC bench
was made at those two offsets alone and held against the records of the two
lowest bands; the three higher bands (60 kHz to 1.8 MHz) and the single bins
at +100 kHz and +1 MHz had no deck. Section 49's item 3 asks for the transfer
at more offsets. Here the same deck, section 35's ``T/800`` reference with a
0.5 µA sinusoid into ``vref`` and nothing else changed, runs at 60 kHz,
100 kHz, 350 kHz and 1 MHz, the centres of the three higher bands and the two
higher single bins, as one pool on the ``sim`` profile. Each record is read
as section 49's (:func:`vref_path.sequences`, :func:`vref_path.fit`): the
fitted amplitude and phase of the sinusoid in each edge, in their mean and in
half their distance, against the displacement of ``vref`` the AC bench gives
the current.

With the transfer at seven offsets, ``predicted`` extends section 49's
prediction to every band and single bin: a set's ``vref`` noise at the
offset from the instance rows of section 49's transfer table, through the
transfer of the deck at that offset, in the row's own units, beside the
levels the records of sections 48 and 49 read in that band.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/vref_offsets.py compose [job ...]
    ... vref_offsets.py read <job> <job-id> [--workers N]
    ... vref_offsets.py collect
    ... vref_offsets.py verify
    ... vref_offsets.py predicted
    ... vref_offsets.py summary

and one deck of seconds on this host, a debug probe through ``klt sim``'s local backend:

    ... vref_offsets.py probe <unit>
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import bias_groups as sets
import edge_steps as edges
import plant_noise as plant
import settled_records as base
import solver_search as solver
import source_groups as groups
import stage_groups as stage
import vref_path as path
from harness import dut, noise

BUILD = base.BUILD.with_name("vref-offsets")
RECORD = base.HERE / "vref-offsets-20261227.csv"
TRANSFER = base.HERE / "vref-offset-transfer-20261227.csv"
STEPS = path.STEPS
CURRENT_A = path.CURRENT_A
# (unit id, the card's current, what it displaces ``vref`` with)
DECKS = {"vref_t800_60k": (f"SIN(0 {CURRENT_A!r} 60e3)", f"a 60 kHz sinusoid of {CURRENT_A:.1e} A"),
         "vref_t800_100k": (f"SIN(0 {CURRENT_A!r} 100e3)", f"a 100 kHz sinusoid of {CURRENT_A:.1e} A"),
         "vref_t800_350k": (f"SIN(0 {CURRENT_A!r} 350e3)", f"a 350 kHz sinusoid of {CURRENT_A:.1e} A"),
         "vref_t800_1m": (f"SIN(0 {CURRENT_A!r} 1e6)", f"a 1 MHz sinusoid of {CURRENT_A:.1e} A")}
FREQUENCIES = {"vref_t800_60k": 60e3, "vref_t800_100k": 100e3, "vref_t800_350k": 350e3, "vref_t800_1m": 1e6}
JOB = "vref-offsets"
TIMEOUT_S = 2700.0
PROFILE = "sim"
SEQUENCES = path.SEQUENCES
FIELDS = path.FIELDS
# The offset each band's prediction is made at: section 49's decks for the two lowest bands, these for the rest.
BAND_OFFSETS = {"7k": 10e3, "20k": 30e3, "60k": 60e3, "200k": 350e3, "600k": 1e6}
# The sets the bench covers, with the tables their records are read from and their units: section 48's network,
# section 49's two sets and section 50's two.
RECORDS = {"bias": (stage.EDGE, lambda r: stage.unit("bias", r)), "reference": (sets.EDGE, lambda r: sets.unit("reference", r)),
           "leads": (sets.EDGE, lambda r: sets.unit("leads", r))}
TRANSFER_FIELDS = ("set", "band", "offset_hz", "s_vref_v2_hz", *(f"{key}_transfer_s_per_v" for key in SEQUENCES),
                  *(f"{key}_predicted_dbc_hz" for key in SEQUENCES), *(f"{key}_record_dbc_hz" for key in SEQUENCES))


def unit_options(unit_id: str) -> dict:
    """The ``noise.dut_settling_deck`` arguments of a unit: section 49's own (the deterministic twin of
    section 29's ``split-800`` decks with no source), the displacement its card carries."""
    return path.unit_options(unit_id)


def deck(unit_id: str) -> str:
    """The deck of a unit: section 29's ``split-800`` deck with no source and the displacement of ``vref``,
    as section 49 composes it with its own cards."""
    fx = dut.FIXTURES["N"]
    options = unit_options(unit_id)
    t_en, window = options.pop("t_en"), options.pop("window")
    tail = options.pop("tail")
    return noise.dut_settling_deck(dut.NOMINAL, fx, path.displaced(DECKS[unit_id][0]), t_en, t_en + tail,
                                   noise.settling_windows(t_en, window, fx), **options)


def compose(jobs: list[str]) -> None:
    """Write every job's decks and its request, and dry-run it: one pool with
    a worker per deck on the ``sim`` profile, its wall bound the profile's ceiling."""
    for job in jobs:
        out = BUILD / job
        units = noise.compose(out / "decks", {name: (deck(name), TIMEOUT_S) for name in DECKS})
        request = noise.klt_request(units, max_workers=len(units), image_profile=PROFILE, job_timeout_s=base.JOB_S)
        request_path = out / "decks" / "batch.json"
        request_path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(request_path, out / "dry", "--backend", "batch", "--dry-run")
        print(job, plan.get("status"), json.dumps({u["id"]: noise._sha256(out / "decks" / u["deck"])[:16] for u in units}),
              flush=True)
        if not plan.get("dry_run") or plan.get("status") != "valid":
            raise SystemExit(f"{job}: the dry run is not valid: {plan}")


def read(job: str, job_id: str) -> None:
    """Attach a finished job and print its units' rows. Nothing is launched, and a run already sealed here
    under another job id is refused."""
    request, run = BUILD / job / "decks" / "batch.json", BUILD / job / "run"
    sealed = run / noise.KLT_SEALED_REPORT
    report = (json.loads(sealed.read_text()) if sealed.is_file()
              else noise.klt_sim(request, run, "--backend", "batch", "--attach", job_id))
    held = report.get("environment", {}).get("remote", {}).get("job_id")
    if held != job_id:
        raise ValueError(f"{run} holds the run of job {held}, not of {job_id}: move it aside to attach another")
    units = noise.collected_units(report, run, request.parent)
    for name, unit in units.items():
        print(json.dumps(reading(name, unit)), flush=True)


def probe(unit_id: str) -> None:
    """Run the deck of ``unit_id`` on this host through ``klt sim``'s local backend and seal its run, as
    ``vref_path.local`` does; ``collect`` then finds its record."""
    if unit_id not in DECKS:
        raise ValueError(f"no unit {unit_id!r}; expected one of {sorted(DECKS)}")
    out = BUILD / "probe" / unit_id
    request = out / "decks" / "local.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (deck(unit_id), TIMEOUT_S)})
        request.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(request, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    for unit in report.get("units", []):
        print(unit["id"], unit["status"], unit.get("duration_s"), json.dumps(unit.get("error") or {}), flush=True)


def collected() -> list[tuple[str, Path]]:
    """Every unit whose run is sealed, with the path of its record: the fleet's pool, and a probe's on this
    host where the fleet has not run the unit."""
    found = [(name, BUILD / JOB / "run" / name / "jit.txt") for name in DECKS
             if (BUILD / JOB / "run" / noise.KLT_SEALED_REPORT).is_file()]
    return found + [(name, BUILD / "probe" / name / "run" / name / "jit.txt") for name in DECKS if name not in dict(found)
                    and (BUILD / "probe" / name / "run" / noise.KLT_SEALED_REPORT).is_file()]


def exports(found: list[tuple[str, Path]]) -> dict[str, dict]:
    """The verified units of the sealed runs ``found`` names, by id, each file held to its report's manifest."""
    wanted = dict(found)
    out = {}
    for run in dict.fromkeys(record.parent.parent for _, record in found):
        units = noise.collected_units(json.loads((run / noise.KLT_SEALED_REPORT).read_text()), run, run.parent / "decks")
        out.update((name, unit) for name, unit in units.items() if name in wanted)
    return out


def reading(unit_id: str, unit: dict) -> dict:
    """One record's row, as section 49's (:func:`vref_path.reading`): the period, the mean of half the distance
    of the two edges with its standard error, and the fitted amplitude and phase of the sinusoid in each
    sequence against the period grid, from the unit's verified export."""
    if unit["status"] != "pass":
        raise ValueError(f"unit {unit_id!r} did not pass: {unit['status']}")
    record = unit["directory"] / "jit.txt"
    digest = unit["files"]["jit.txt"][:16]
    found = path.sequences(record)
    duty = found["duty"]
    count = len(duty)
    mean = sum(duty) / count
    rms = math.sqrt(sum((v - mean) ** 2 for v in duty) / (count - 1))
    row = {field: "" for field in FIELDS}
    row.update({"unit": unit_id, "status": unit["status"], "unit_s": f"{unit.get('duration_s', 0.0):.1f}",
                "deck_sha256": unit["deck_sha256"][:16], "jit_sha256": digest, "periods": str(count),
                "period_ps": f"{1e12 * found['period']:.6f}", "duty_mean_ps": f"{1e12 * mean:.6f}",
                "duty_se_ps": f"{1e12 * rms / math.sqrt(count):.6f}", "duty_rms_ps": f"{1e12 * rms:.6f}"})
    times = [k * found["period"] for k in range(count)]
    for key in SEQUENCES:
        *_, cosine, sine = path.fit(found[key], times, FREQUENCIES[unit_id])
        row[f"amplitude_{key}"] = f"{1e12 * math.hypot(cosine, sine):.6f}"
        row[f"phase_{key}"] = f"{math.atan2(sine, cosine):.6f}"
    return row


def rows() -> list[dict]:
    """Every sealed unit that passed's row, in the decks' order; a failed unit has no record to read."""
    units = exports(collected())
    return [reading(unit_id, units[unit_id]) for unit_id in DECKS
            if unit_id in units and units[unit_id]["status"] == "pass"]


def collect() -> None:
    """Add to the table the rows it does not hold yet, of every sealed unit that passed; a failed unit has no
    row. What was added is printed."""
    known = base.recorded(RECORD) if RECORD.is_file() else {}
    table = [row for row in rows() if row["unit"] not in known]
    if table:
        lines = [",".join(FIELDS), *((",".join(row[field] for field in FIELDS)) for row in table)]
        solver.appended(RECORD, lines)
    print(*(("collected", *(row["unit"] for row in table)) if table else ("nothing to collect: every sealed run has its row",)))


def verify() -> None:
    """Hold the committed table to the sealed records, every column but the unit's wall time."""
    held = base.recorded(RECORD) if RECORD.is_file() else {}
    differing = []
    for row in rows():
        old = held.get(row["unit"])
        if old is None or {**old, "unit_s": ""} != {**row, "unit_s": ""}:
            differing.append(row["unit"])
    if differing:
        raise SystemExit("differs from the archive: " + " ".join(differing))
    if missing := [unit_id for unit_id in DECKS if unit_id not in held]:
        raise SystemExit(f"no record of {' '.join(missing)}")
    print(f"verified {len(held)} units against {RECORD.name}")


OFFSETS = tuple(sorted({*path.OFFSETS, *FREQUENCIES.values()}))


def benches() -> dict[tuple[str, float], float]:
    """``|v(x1.vref)|`` in V per A of the port's current, per instance of the bias network at each of ``OFFSETS``,
    section 49's and these, from one run of the AC bench per instance on this host (under a second each)."""
    found = {}
    for instance, port in path.PORTS.items():
        freqs, magnitudes = path.sweep(port)
        found.update({(instance, offset): path.at(freqs, magnitudes, offset) for offset in OFFSETS})
    return found


def transfers() -> dict[float, dict[str, float]]:
    """The transfer of ``vref`` to each sequence at every offset a sinusoid deck has run for, in s/V: section 49's
    decks at 10 kHz and 30 kHz and these at the four higher offsets, each the fitted amplitude of the sequence
    over the displacement of ``vref`` the current gives through the reference diode's impedance."""
    bench = benches()
    found = {offset: found for offset in (10e3, 30e3) if (found := path.edge_transfer(offset, bench)) is not None}
    held = base.recorded(RECORD) if RECORD.is_file() else {}
    for unit_id, offset in FREQUENCIES.items():
        if unit_id not in held or "amplitude_duty" not in held[unit_id]:
            continue
        displacement = CURRENT_A * bench[("mref", offset)]
        found[offset] = {key: 1e-12 * float(held[unit_id][f"amplitude_{key}"]) / displacement for key in SEQUENCES}
    return found


def records() -> dict[tuple[str, str, str], tuple[float, float]]:
    """The levels the records read in every band, each set's records pooled: (set, band, sequence) to the power
    mean and its standard error in dBc/Hz, from the two-edge tables of sections 48, 49 and 50."""
    found = {}
    for kind, (table, unit_of) in RECORDS.items():
        if not table.is_file():
            continue
        rows_ = base.recorded(table)
        mine = [rows_[unit_of(r)] for r in sets.REALIZATIONS if unit_of(r) in rows_]
        if not mine:
            continue
        for band, _, _ in plant.BANDS:
            for key in SEQUENCES:
                found[(kind, band, key)] = plant.power_mean([float(r[f"band_{key}_{band}_dbc_hz"]) for r in mine])
    return found


def s_vref(names: tuple[str, ...], offset: float, bench: dict[tuple[str, float], float]) -> float:
    """A set's ``vref`` noise at ``offset`` in V^2/Hz, as section 49's bench gives it: over the set's instances the
    PSDs the decks inject (:func:`vref_path.injected`) through each one's transfer to ``vref``, summed."""
    return sum(sum(path.injected(name, offset)) * bench[(name, offset)] ** 2 for name in names)


def predicted() -> list[dict]:
    """The transfer table: for each set of section 49 the bench covers and each band, the offset the prediction
    is made at, the set's ``vref`` noise there (section 49's transfer table summed over the set), the transfer
    of each sequence at that offset, the level it gives each sequence in the row's own units, and what the set's
    records read in the band, each set's two records pooled."""
    edge = transfers()
    bench = benches()
    read = records()
    out = []
    for set_name, names in path.SETS.items():
        for band, _, _ in plant.BANDS:
            offset = BAND_OFFSETS[band]
            if offset not in edge:
                continue
            s = s_vref(names, offset, bench)
            row = {"set": set_name, "band": band, "offset_hz": f"{offset:.0f}", "s_vref_v2_hz": f"{s:.6e}"}
            row.update({f"{key}_transfer_s_per_v": f"{edge[offset][key]:.6e}" for key in SEQUENCES})
            row.update({f"{key}_predicted_dbc_hz": f"{path.edge_level(edge[offset][key], s):.2f}" for key in SEQUENCES})
            for key in SEQUENCES:
                found = read.get((set_name, band, key))
                row[f"{key}_record_dbc_hz"] = f"{found[0]:.2f}" if found is not None else ""
            out.append(row)
    return out


def table() -> None:
    """Write the transfer table of the predictions beside the records."""
    rows_ = predicted()
    with TRANSFER.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, TRANSFER_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows_)
    print(f"wrote {len(rows_)} rows to {TRANSFER.name}")


def transfer_rows(path_: Path = TRANSFER) -> dict[tuple[str, str], dict]:
    """The transfer table's rows by set and band."""
    with path_.open() as handle:
        return {(row["set"], row["band"]): row for row in csv.DictReader(handle)}


def summary() -> None:
    held = base.recorded(RECORD) if RECORD.is_file() else {}
    if not held:
        raise SystemExit("no record of the decks yet")
    bench = benches()
    print("the decks:")
    for unit_id, row in held.items():
        print(f"   {unit_id}, {DECKS[unit_id][1]}: {row['status']}, {row['unit_s']} s, period {row['period_ps']} ps, "
              f"half the distance of the edges {row['duty_mean_ps']} +- {row['duty_se_ps']} ps (RMS {row['duty_rms_ps']} ps)")
    print("the transfer of vref to each sequence, in ns/V:")
    for offset, found in sorted(transfers().items()):
        z = bench[("mref", offset)]
        print(f"   +{offset / 1e3:>5.0f} kHz: {CURRENT_A * z * 1e3:.4f} mV of vref at {z:.1f} ohm; " + "  ".join(
            f"{key} {1e9 * found[key]:.4f}" for key in SEQUENCES))
    if not TRANSFER.is_file():
        return
    print("the sets' levels from the path at each band's offset, beside the records (dBc/Hz):")
    for row in predicted():
        line = f"   {row['set']:9s} {row['band']:>5s} at +{float(row['offset_hz']) / 1e3:>5.0f} kHz: S_vref {10 * math.log10(float(row['s_vref_v2_hz'])):7.2f}"
        for key in SEQUENCES:
            line += f"   {key} {float(row[f'{key}_predicted_dbc_hz']):8.2f}"
            if row[f"{key}_record_dbc_hz"]:
                line += f" against {float(row[f'{key}_record_dbc_hz']):8.2f}"
        print(line)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("compose").add_argument("jobs", nargs="*", default=[JOB])
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=(JOB,))
    reader.add_argument("job_id")
    for name in ("collect", "verify", "table", "predicted", "summary"):
        commands.add_parser(name)
    commands.add_parser("probe").add_argument("unit_id", choices=tuple(DECKS))
    args = parser.parse_args()
    if args.command == "compose":
        compose(args.jobs)
    elif args.command == "read":
        read(args.job, args.job_id)
    elif args.command == "collect":
        collect()
    elif args.command == "verify":
        verify()
    elif args.command == "table":
        table()
    elif args.command == "predicted":
        for row in predicted():
            print(json.dumps(row))
    elif args.command == "probe":
        probe(args.unit_id)
    else:
        summary()


if __name__ == "__main__":
    main()
