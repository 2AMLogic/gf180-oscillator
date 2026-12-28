#!/usr/bin/env python3
"""The harmonics of the impulse sensitivity on the switching trajectory: a sinusoidal
current at ``f0 + df`` and ``2 f0 + df`` in each instance's port, read as section 53 reads
the slow current (README section 54).

Section 53 read the DC term of each port's impulse sensitivity, the transfer of a slow
current to the two edges of CLK_OUT, and found the direct path predicting every set's
edges in every band and the mean of the edges in the two lowest ones. In the mean, from
200 kHz up, the records stand 4 to 5 dB over that path. A current at ``n f0 + df`` mixes
with the ``n``-th harmonic of the sensitivity and reads as a modulation at ``df``, and white
noise reaches ``df`` through every harmonic at once while 1/f noise reaches it through the
DC term alone. Here section 35's ``T/800`` reference deck ``sbase_t800`` carries a sinusoidal
current across the drain-source port of one instance at a time, at section 30's amplitude and
names (``port_path``), at ``f0 + 30 kHz`` for the ten instances of the pair and the bias
network and at ``2 f0 + 30 kHz`` for the same ten, with ``mdp2`` at half its current at
``f0 + 30 kHz``. ``f0`` is the reference deck's carrier, ``CARRIER``. Each record is read as
section 53's (:func:`port_path.sequences`, :func:`port_path.fit`) at the offset ``df``: the
fitted amplitude of each sequence over the sinusoid's current is the magnitude of that
harmonic's transfer, in s/A. The injected sinusoid's phase relative to the carrier's is not
read from CLK_OUT alone, so the amplitude is reported and the fitted phase in absolute time.

``levels`` predicts each set's four sequences in every band from what the decks inject: the
direct path of section 53 (the slow transfers at their measured drives, the 1/f and thermal
PSDs averaged over the band's FFT bins) and the harmonic path (the thermal PSDs at ``f0`` and
``2 f0`` through twice each measured harmonic's squared transfer, the two sidebands of a
harmonic taken as one), beside the records of sections 48 to 52.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/white_path.py compose
    ... white_path.py read <job> <job-id> [--workers N]
    ... white_path.py collect
    ... white_path.py verify
    ... white_path.py levels
    ... white_path.py summary

and one deck on this host, a debug probe through ``klt sim``'s local backend:

    ... white_path.py probe <unit>
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

import port_path as port
import settled_records as base
import solver_search as solver
import stage_eight as eight
from harness import noise

BUILD = base.BUILD.with_name("white")
RECORD = base.HERE / "white-path-20261228.csv"
LEVELS = base.HERE / "white-levels-20261228.csv"
STEPS = port.STEPS
CARRIER = port.CARRIER
F0 = CARRIER
PAIR, NETWORK, INSTANCES = port.PAIR, port.NETWORK, port.INSTANCES
SETS = port.SETS
OFFSET = 30e3
HARMONICS = (1, 2)
JOBS = {1: "white1", 2: "white2"}
HALF = ("mdp2",)
CURRENT_A = port.CURRENT_A
SEQUENCES = port.SEQUENCES
BANDS = {band[0]: band for band in port.plant.BANDS}
BAND_TAGS = ("7k", "20k", "60k", "200k", "600k")
FIELDS = ("unit", "status", "unit_s", "deck_sha256", "jit_sha256", "periods", "period_ps", "duty_mean_ps", "duty_se_ps",
          "duty_rms_ps", "t0_s", "instance", "current_a", "harmonic", "offset_hz", "frequency_hz", "port",
          *(f"{key}_{name}" for key in ("amplitude", "phase", "transfer") for name in SEQUENCES))
LEVEL_FIELDS = ("set", "band", "drive_hz", "instances", "s_a2_hz",
                *(f"{name}_{key}_s_per_a" for key in ("direct", "harmonic") for name in SEQUENCES),
                *(f"{name}_{key}_dbc_hz" for key in ("direct", "harmonic", "sum") for name in SEQUENCES),
                *(f"{name}_{key}" for key in ("record_dbc_hz", "record_se", "record_over_sum") for name in SEQUENCES))
TIMEOUT_S = 2700.0
PROFILE = "sim"


def unit_id(instance: str, harmonic: int, scale: float = 1.0) -> str:
    """The unit of a deck: the instance, the harmonic of the carrier the sinusoid sits beside and ``_half``
    where the current is halved; the offset is ``OFFSET`` in every deck."""
    return f"port_t800_{instance}_f{harmonic}p{OFFSET / 1e3:g}k" + ("_half" if scale != 1.0 else "")


# (unit id, the instance, the harmonic beside which the sinusoid sits, the share of the instance's current)
DECKS = {unit_id(name, harmonic): (name, harmonic, 1.0) for harmonic in HARMONICS for name in INSTANCES}
DECKS.update({unit_id(name, 1, 0.5): (name, 1, 0.5) for name in HALF})
JOB_OF = {unit: JOBS[harmonic] for unit, (_, harmonic, _) in DECKS.items()}


def current(unit: str) -> float:
    """The amplitude of a unit's sinusoid: the share of the instance's section 30 current."""
    name, _, scale = DECKS[unit]
    return scale * CURRENT_A[name]


def frequency(unit: str) -> float:
    """The frequency of a unit's sinusoid: ``OFFSET`` beside the ``n``-th harmonic of the reference deck's carrier."""
    _, harmonic, _ = DECKS[unit]
    return harmonic * F0 + OFFSET


def card(unit: str) -> str:
    """The one card a deck adds to section 35's reference: a sinusoidal current source across the drain-source port
    of the deck's instance, from the drain into the source, at :func:`frequency`."""
    name, _, _ = DECKS[unit]
    drain, source = port.ports()[name]
    return f"Idrive {drain} {source} SIN(0 {current(unit)!r} {frequency(unit)!r})"


def deck(unit: str) -> str:
    """The deck of a unit: section 35's reference with its card before the control block, as section 53 composes it."""
    head, rest = port.twin().split(".control", 1)
    return head.rstrip("\n") + f"\n{card(unit)}\n.control" + rest


def compose() -> None:
    """Write the two pools' decks and requests, one pool a harmonic with a worker per deck on the ``sim``
    profile, its wall bound the profile's ceiling, and dry-run each."""
    for harmonic, job in JOBS.items():
        out = BUILD / job
        units = noise.compose(out / "decks", {name: (deck(name), TIMEOUT_S) for name in DECKS if JOB_OF[name] == job})
        request = noise.klt_request(units, max_workers=len(units), image_profile=PROFILE, job_timeout_s=base.JOB_S)
        request_path = out / "decks" / "batch.json"
        request_path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(request_path, out / "dry", "--backend", "batch", "--dry-run")
        print(job, plan.get("status"), json.dumps({u["id"]: noise._sha256(out / "decks" / u["deck"])[:16] for u in units}), flush=True)
        if not plan.get("dry_run") or plan.get("status") != "valid":
            raise SystemExit(f"{job}: the dry run is not valid: {plan}")


def read(job: str, job_id: str, workers: int = 2) -> None:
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
        printed = reading(name, unit) if unit["status"] == "pass" else {"unit": name, "status": unit["status"], "error": unit.get("error")}
        print(json.dumps(printed), flush=True)


def probe(unit: str) -> None:
    """Run the deck of ``unit`` on this host through ``klt sim``'s local backend and seal its run; ``collect``
    then finds its record."""
    if unit not in DECKS:
        raise ValueError(f"no unit {unit!r}; expected one of {sorted(DECKS)}")
    out = BUILD / "probe" / unit
    request = out / "decks" / "local.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit: (deck(unit), TIMEOUT_S)})
        request.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(request, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    for unit_ in report.get("units", []):
        print(unit_["id"], unit_["status"], unit_.get("duration_s"), json.dumps(unit_.get("error") or {}), flush=True)


def collected() -> list[tuple[str, Path]]:
    """Every unit whose run is sealed, with the path of its record: its pool's on the fleet, and a probe's on
    this host where the fleet has not run the unit."""
    found = [(name, BUILD / JOB_OF[name] / "run" / name / "jit.txt") for name in DECKS
             if (BUILD / JOB_OF[name] / "run" / noise.KLT_SEALED_REPORT).is_file()]
    return found + [(name, BUILD / "probe" / name / "run" / name / "jit.txt") for name in DECKS if name not in dict(found)
                    and (BUILD / "probe" / name / "run" / noise.KLT_SEALED_REPORT).is_file()]


def exports(found: list[tuple[str, Path]]) -> dict[str, dict]:
    """The verified units of the sealed runs ``found`` names, by id, each file held to its report's manifest."""
    wanted = {name: record.parent.parent for name, record in found}
    out = {}
    for run in dict.fromkeys(wanted.values()):
        units = noise.collected_units(json.loads((run / noise.KLT_SEALED_REPORT).read_text()), run, run.parent / "decks")
        out.update((name, unit) for name, unit in units.items() if wanted.get(name) == run)
    return out


def reading(unit: str, found: dict) -> dict:
    """One record's row, as section 53's (:func:`port_path.reading`) without the turn onto the current's axes:
    the period, the mean of half the distance of the two edges with its standard error and RMS, and the fitted
    sinusoid of each sequence at ``OFFSET`` against the period grid: its amplitude in ps, its phase in the
    frame of the window's middle, and the amplitude over the sinusoid's current, the harmonic's transfer in s/A."""
    if found["status"] != "pass":
        raise ValueError(f"unit {unit!r} did not pass: {found['status']}")
    record = found["directory"] / "jit.txt"
    digest = found["files"]["jit.txt"][:16]
    sequences_ = port.sequences(record)
    duty = sequences_["duty"]
    count = len(duty)
    mean = sum(duty) / count
    rms = math.sqrt(sum((v - mean) ** 2 for v in duty) / (count - 1))
    name, harmonic, _ = DECKS[unit]
    row = {field: "" for field in FIELDS}
    row.update({"unit": unit, "status": found["status"], "unit_s": f"{found.get('duration_s', 0.0):.1f}",
                "deck_sha256": found["deck_sha256"][:16], "jit_sha256": digest, "periods": str(count),
                "period_ps": f"{1e12 * sequences_['period']:.6f}", "duty_mean_ps": f"{1e12 * mean:.6f}",
                "duty_se_ps": f"{1e12 * rms / math.sqrt(count):.6f}", "duty_rms_ps": f"{1e12 * rms:.6f}",
                "t0_s": f"{sequences_['times']['rising'][0]:.12e}", "instance": name, "current_a": f"{current(unit):.9e}",
                "harmonic": str(harmonic), "offset_hz": f"{OFFSET:.0f}", "frequency_hz": f"{frequency(unit):.1f}",
                "port": " ".join(port.ports()[name])})
    times = [k * sequences_["period"] for k in range(count)]
    for key in SEQUENCES:
        *_, cosine, sine = port.fit(sequences_[key], times, OFFSET)
        amplitude = math.hypot(cosine, sine)
        row[f"amplitude_{key}"] = f"{1e12 * amplitude:.6f}"
        row[f"phase_{key}"] = f"{math.atan2(sine, cosine):.6f}"
        row[f"transfer_{key}"] = f"{amplitude / current(unit):.6e}"
    return row


def rows() -> list[dict]:
    """Every sealed unit that passed's row, in the decks' order; a failed unit has no record to read."""
    units = exports(collected())
    return [reading(unit, units[unit]) for unit in DECKS if unit in units and units[unit]["status"] == "pass"]


def collect() -> None:
    """Add to the table the rows it does not hold yet, of every sealed unit that passed; a failed unit has no
    row. What was added is printed."""
    known = base.recorded(RECORD) if RECORD.is_file() else {}
    table = [row for row in rows() if row["unit"] not in known]
    if table:
        lines = [",".join(FIELDS), *((",".join(row[field] for field in FIELDS)) for row in table)]
        solver.appended(RECORD, lines)
    print(*(("collected", *(row["unit"] for row in table)) if table else ("nothing to collect: every sealed run has its row"),))


def verify() -> None:
    """Hold the committed table to the sealed records, every column but the unit's wall time."""
    held = {}
    if RECORD.is_file():
        with RECORD.open(newline="") as handle:
            for row in csv.DictReader(handle):
                name = row["unit"]
                if name in held:
                    raise SystemExit(f"{RECORD.name}: duplicate archive row for {name}")
                held[name] = row
    expected = set(DECKS)
    if held.keys() != expected:
        missing = " ".join(sorted(expected - held.keys())) or "none"
        extra = " ".join(sorted(held.keys() - expected)) or "none"
        raise SystemExit(f"{RECORD.name}: missing archive rows: {missing}; unexpected archive rows: {extra}")

    units = exports(collected())
    if missing := expected - units.keys():
        raise SystemExit("no sealed result for " + " ".join(sorted(missing)))
    if failed := [f"{name} ({units[name]['status']})" for name in DECKS if units[name]["status"] != "pass"]:
        raise SystemExit("sealed result did not pass: " + " ".join(failed))

    differing = []
    for name in DECKS:
        row = reading(name, units[name])
        if {**held[name], "unit_s": ""} != {**row, "unit_s": ""}:
            differing.append(name)
    if differing:
        raise SystemExit("differs from the archive: " + " ".join(differing))
    print(f"verified {len(DECKS)} units against {RECORD.name}")


def transfer(instance: str, harmonic: int, key: str) -> float | None:
    """The magnitude of an instance's transfer at ``harmonic`` in s/A: its deck's fitted amplitude over the
    sinusoid's current; None where the deck has not run."""
    held = base.recorded(RECORD).get(unit_id(instance, harmonic)) if RECORD.is_file() else None
    if held is None:
        return None
    return float(held[f"transfer_{key}"])


def drive(band: str, instance: str) -> float:
    """The offset of the slow deck section 53's direct transfer of ``instance`` is read at for ``band``: 10 kHz
    in the lowest band for every instance, above it the pair's 30 kHz decks where they ran and the network's
    10 kHz ones, the direct part flat from 10 to 30 kHz."""
    return 10e3 if band == "7k" or instance not in PAIR else 30e3


def drives(band: str, names: tuple[str, ...]) -> str:
    """The drives of a set's instances at ``band`` as the table states them: the one offset where they agree,
    the pair's beside the network's where they do not."""
    found = sorted({drive(band, name) for name in names}, reverse=True)
    return "/".join(f"{offset:.0f}" for offset in found)


def direct(instance: str, band: str, key: str) -> float | None:
    """Section 53's direct transfer of ``instance`` at the drive of ``band``, in s/A; None where that deck has
    not run."""
    return port.direct(instance, drive(band, instance), key)


def record_rows(table: dict[str, dict], set_name: str) -> list[dict]:
    """The merged two-edge records of a set, as section 53's (:func:`port_path.record_rows`)."""
    return port.record_rows(table, set_name)


def record_levels(rows_: list[dict], band: str) -> dict[str, tuple[float, float]]:
    return port.record_levels(rows_, band)


def records(set_name: str, band: str) -> dict[str, tuple[float, float]]:
    return record_levels(record_rows(eight.tables()[2], set_name), band)


def level(transfer_s_per_a: float, s_a2_hz: float) -> float:
    """The level a sequence of transfer ``transfer_s_per_a`` reads for a current noise of PSD ``s_a2_hz``, in
    dBc/Hz at ``CARRIER``, in the row's own units (:func:`port_path.level`)."""
    return port.level(transfer_s_per_a, s_a2_hz)


def harmonic_psd(name: str, harmonic: int) -> float:
    """The PSD the decks inject in ``name``'s port at ``harmonic`` times the carrier: the thermal PSD and the
    1/f fit at that offset (:func:`vref_path.injected`)."""
    thermal, flicker = port.path.injected(name, harmonic * F0)
    return thermal + flicker


def harmonic_power(names: tuple[str, ...], key: str, harmonic: int) -> tuple[float, float]:
    """The power the harmonic path gives a sequence in one harmonic, in the row's units before the logarithm,
    and the PSD it draws it from: each instance's PSD at ``harmonic`` times the carrier (:func:`harmonic_psd`)
    through twice its measured transfer's square, the harmonic's two sidebands taken as one, in the row's own
    units (:func:`vref_path.edge_level`)."""
    scale = (2.0 * math.pi * CARRIER) ** 2 / 2.0
    psds = {name: harmonic_psd(name, harmonic) for name in names}
    power = sum(2.0 * (transfer(name, harmonic, key) or 0.0) ** 2 * psds[name] for name in names)
    return power * scale, sum(psds.values())


def levels() -> list[dict]:
    """Predict each set's four sequences in every band from what the decks inject, beside the records: the
    direct path through section 53's slow transfers at :func:`drive` (:func:`port_path.band_sources`), and the
    harmonic path through the measured transfers at ``f0 + df`` and ``2 f0 + df``, each harmonic's two
    sidebands taken as one. A set whose harmonic decks have not run has no harmonic row."""
    out = []
    edge_table = eight.tables()[2]
    for set_name, names in SETS.items():
        edge_rows = record_rows(edge_table, set_name)
        carriers = tuple(float(record["carrier_hz"]) for record in edge_rows) or (CARRIER,)
        for tag in BAND_TAGS:
            if any(direct(name, tag, "fundamental") is None or transfer(name, HARMONICS[-1], "fundamental") is None
                   for name in names):
                continue
            row = {"set": set_name, "band": tag, "drive_hz": drives(tag, names), "instances": " ".join(names)}
            source_psd, phase_power = port.band_sources(names, BANDS[tag], carriers)
            total_psd = sum(source_psd.values())
            row["s_a2_hz"] = f"{total_psd:.6e}"
            for key in SEQUENCES:
                time_psd = sum(direct(name, tag, key) ** 2 * source_psd[name] for name in names)
                direct_power = sum(direct(name, tag, key) ** 2 * phase_power[name] for name in names)
                harmonics = [harmonic_power(names, key, harmonic) for harmonic in HARMONICS]
                harmonic = sum(power for power, _ in harmonics)
                drawn = sum(psd for _, psd in harmonics)
                row[f"{key}_direct_s_per_a"] = f"{math.sqrt(time_psd / total_psd):.6e}"
                row[f"{key}_harmonic_s_per_a"] = f"{math.sqrt(harmonic / (drawn * (2.0 * math.pi * CARRIER) ** 2 / 2.0)):.6e}"
                row[f"{key}_direct_dbc_hz"] = f"{10.0 * math.log10(direct_power):.2f}"
                row[f"{key}_harmonic_dbc_hz"] = f"{10.0 * math.log10(harmonic):.2f}"
                row[f"{key}_sum_dbc_hz"] = f"{10.0 * math.log10(direct_power + harmonic):.2f}"
            for key, (mean, error) in record_levels(edge_rows, tag).items():
                row[f"{key}_record_dbc_hz"] = f"{mean:.2f}"
                row[f"{key}_record_se"] = f"{error:.2f}"
                row[f"{key}_record_over_sum"] = f"{mean - float(row[f'{key}_sum_dbc_hz']):+.2f}"
            out.append(row)
    return out


def table() -> None:
    """Write the prediction table beside the records."""
    rows_ = levels()
    with LEVELS.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, LEVEL_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows_)
    print(f"wrote {len(rows_)} rows to {LEVELS.name}")


def summary() -> None:
    """Print each deck's four sequences' fitted amplitude and transfer, the linearity of the half-current deck,
    and the prediction table."""
    held = base.recorded(RECORD) if RECORD.is_file() else {}
    print(f"reference-free: every deck is section 35's sbase_t800 with one Idrive card at n*f0 + {OFFSET / 1e3:g} kHz, f0 = {F0:.1f} Hz")
    for unit, (name, harmonic, scale) in DECKS.items():
        if unit not in held:
            print(f"{unit:28s} not run")
            continue
        row = held[unit]
        parts = "  ".join(f"{key}: {float(row[f'amplitude_{key}']):8.3f} ps ({float(row[f'transfer_{key}']) * 1e6:7.3f} ps/uA)"
                          for key in SEQUENCES)
        print(f"{unit:28s} {row['status']:4s} {row['unit_s']:6s} s  period {row['period_ps']}  current {float(row['current_a']) * 1e6:6.2f} uA  "
              f"f {float(row['frequency_hz']) / 1e6:.7f} MHz\n    {parts}")
    for name in HALF:
        full, half = held.get(unit_id(name, 1)), held.get(unit_id(name, 1, 0.5))
        if full is None or half is None:
            continue
        ratios = "  ".join(f"{key}: {float(half[f'amplitude_{key}']) / float(full[f'amplitude_{key}']):.4f}" for key in SEQUENCES)
        print(f"half over full, {name} at f0 + {OFFSET / 1e3:g} kHz: {ratios} (the current's 0.5)")
    print()
    with LEVELS.open() as handle:
        for row in csv.DictReader(handle):
            print(" ".join(f"{key}={row[key]}" for key in LEVEL_FIELDS if key != "instances"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for command, args in (("compose", ()), ("read", ("job", "job_id")), ("probe", ("unit",)), ("collect", ()), ("verify", ()),
                          ("levels", ()), ("summary", ())):
        added = sub.add_parser(command)
        for arg in args:
            added.add_argument(arg)
        if command in ("read", "probe"):
            added.add_argument("--workers", type=int, default=2)
    found = vars(parser.parse_args())
    {"compose": compose, "read": lambda: read(found["job"], found["job_id"], found["workers"]),
     "probe": lambda: probe(found["unit"]), "collect": collect, "verify": verify, "levels": table, "summary": summary}[found["command"]]()


if __name__ == "__main__":
    main()
