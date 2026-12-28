#!/usr/bin/env python3
"""The slow transfer of each instance's drain-source current to the two edges
of CLK_OUT on the switching trajectory (README section 53).

Section 30 measured the DC sensitivity ``K`` in hertz per ampere at each
drain-source port. Section 31 used it to estimate carrier-shift noise.
Section 52 found a 1/f excess above the white floor in the mean of the
edges, consistent with a direct transfer of flicker current. Section 49
measured a direct path through ``vref`` for the bias network. Here
section 35's ``T/800`` reference deck ``sbase_t800`` (no source, the settled
seed, ``trtol`` 1/16, 800 samples a period, the deterministic twin of the
group records') carries a sinusoidal current across the drain-source port of
one instance at a time, at the top level of the deck where section 30 names the
ports, at section 30's amplitude (a tenth of the instance's
drain current), at 10 kHz for the pair's five instances and the bias network's
five, and at 30 kHz for the pair's, with the pair's ``mdp2`` and the network's
``mnm`` at half their current besides. Each record is read as section 49's
(:func:`vref_path.sequences`, :func:`vref_path.fit`), and the fitted sinusoid
of each sequence, the rising and the falling edge, their mean and half their
distance, is turned about the first edge's own time onto the axes of the
injected sinusoid. The sine coefficient is the in-phase transfer. The cosine
coefficient is compared with the crossing-time shift predicted by section
30's ``K`` (:func:`driver_noise.sensitivity`).

``levels`` predicts each set's four sequences from the injected thermal and
1/f PSDs of ``switching-sources.json``, averaged over the same FFT bins as the
records of sections 48 to 52. Each band's calculation holds the transfer
fixed at the drive frequency measured for that band.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/port_path.py compose
    ... port_path.py read <job-id> [--workers N]
    ... port_path.py collect
    ... port_path.py verify
    ... port_path.py levels
    ... port_path.py summary

and one deck on this host, a debug probe through ``klt sim``'s local backend:

    ... port_path.py probe <unit>
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import fmean

import driver_noise as driver
import plant_noise as plant
import settled_records as base
import solver_search as solver
import stage_eight as eight
import stage_groups as stage
import vref_path as path
from harness import dut, noise

BUILD = base.BUILD.with_name("port")
RECORD = base.HERE / "port-path-20261228.csv"
LEVELS = base.HERE / "port-levels-20261228.csv"
STEPS = path.STEPS
CARRIER = path.sets.CARRIER
PAIR = ("mdp1", "mdp2", "mtail", "mlm", "mlr")
NETWORK = ("mnm", "mnbd", "mpbd", "miref", "mref")
INSTANCES = (*PAIR, *NETWORK)
OFFSETS = (10e3, 30e3)
HALF = ("mdp2", "mnm")
SHARE = driver.CURRENT_SHARE
CURRENT_A = {name: driver.current(name) for name in INSTANCES}
SEQUENCES = path.SEQUENCES
BAND_DRIVES = {"7k": 10e3, "20k": 30e3}
NMIRROR = ("mnm", "mnbd")
SETS = {"pair": PAIR, "reference": ("miref", "mref"), "nmirror": NMIRROR, "leads": (*NMIRROR, "mpbd"), "bias": NETWORK,
        "stage": INSTANCES}
FIELDS = ("unit", "status", "unit_s", "deck_sha256", "jit_sha256", "periods", "period_ps", "duty_mean_ps", "duty_se_ps",
          "duty_rms_ps", "t0_s", "instance", "current_a", "offset_hz", "port", *(f"{key}_{name}" for key in ("amplitude", "phase", "inphase", "quadrature") for name in SEQUENCES),
          "k_shift_ps")
LEVEL_FIELDS = ("set", "band", "offset_hz", "s_a2_hz", "instances",
                 *(f"{key}_transfer_s_per_a" for key in SEQUENCES),
                 *(f"{key}_direct_dbc_hz" for key in SEQUENCES), *(f"{key}_shift_dbc_hz" for key in SEQUENCES),
                 *(f"{key}_sum_dbc_hz" for key in SEQUENCES), *(f"{key}_record_dbc_hz" for key in SEQUENCES),
                 *(f"{key}_record_se" for key in SEQUENCES))


def unit_id(instance: str, offset: float, scale: float = 1.0) -> str:
    """The unit of a deck: the instance, the offset of its sinusoid and ``_half`` where the current is halved."""
    return f"port_t800_{instance}_{offset / 1e3:g}k" + ("_half" if scale != 1.0 else "")


# (unit id, the instance, the offset, the share of the instance's current)
DECKS = {unit_id(name, offset): (name, offset, 1.0) for offset in OFFSETS for name in (INSTANCES if offset == OFFSETS[0] else PAIR)}
DECKS.update({unit_id(name, OFFSETS[0], 0.5): (name, OFFSETS[0], 0.5) for name in HALF})
FREQUENCIES = {name: found[1] for name, found in DECKS.items()}
JOB = "port"
TIMEOUT_S = 2700.0
PROFILE = "sim"


def ports() -> dict[str, tuple[str, str]]:
    """The drain and source nodes of the ten instances on the top level of the candidate deck, as section 30 has them."""
    found = driver.ports()
    return {name: found[name] for name in INSTANCES}


def current(unit: str) -> float:
    """The amplitude of a unit's sinusoid: the share of the instance's section 30 current."""
    name, _, scale = DECKS[unit]
    return scale * CURRENT_A[name]


def card(unit: str) -> str:
    """The one card a deck adds to section 35's reference: a sinusoidal current source across the drain-source port
    of the deck's instance, from the drain into the source, the direction of the device's own current, at the top
    level of the deck where section 30 names the ports."""
    name, offset, _ = DECKS[unit]
    drain, source = ports()[name]
    return f"Idrive {drain} {source} SIN(0 {current(unit)!r} {offset!r})"


def unit_options() -> dict:
    """The ``noise.dut_settling_deck`` arguments of every deck: the deterministic twin of section 29's
    ``split-800`` decks (the group records' deck with no source), as section 49 composes it without a saved node."""
    recorded = dict(path.groups.dense.unit_options()[path.groups.dense.split_unit(STEPS, 1)])
    options = {key: value for key, value in recorded.items() if key not in path.SOURCE_KEYS}
    options.update(tmax_per_cycle=STEPS, jit_cycles=noise.JIT_CYCLES, jitter_filter="digital", jit_per_cycle=STEPS)
    return options


def deck(unit: str) -> str:
    """The deck of a unit: section 35's reference with its card before the control block, as section 30 adds its
    current."""
    head, rest = twin().split(".control", 1)
    return head.rstrip("\n") + f"\n{card(unit)}\n.control" + rest


def twin() -> str:
    """The decks without their card: section 35's ``sbase_t800``."""
    fx = dut.FIXTURES["N"]
    options = unit_options()
    t_en, window = options.pop("t_en"), options.pop("window")
    tail = options.pop("tail")
    return noise.dut_settling_deck(dut.NOMINAL, fx, dut.load_dut(), t_en, t_en + tail,
                                   noise.settling_windows(t_en, window, fx), **options)


def compose() -> None:
    """Write the pool's decks and its request, and dry-run it: one pool with a worker per deck on the ``sim``
    profile, its wall bound the profile's ceiling."""
    out = BUILD / JOB
    units = noise.compose(out / "decks", {name: (deck(name), TIMEOUT_S) for name in DECKS})
    request = noise.klt_request(units, max_workers=len(units), image_profile=PROFILE, job_timeout_s=base.JOB_S)
    request_path = out / "decks" / "batch.json"
    request_path.write_text(json.dumps(request, indent=1) + "\n")
    plan = noise.klt_sim(request_path, out / "dry", "--backend", "batch", "--dry-run")
    print(JOB, plan.get("status"), json.dumps({u["id"]: noise._sha256(out / "decks" / u["deck"])[:16] for u in units}), flush=True)
    if not plan.get("dry_run") or plan.get("status") != "valid":
        raise SystemExit(f"{JOB}: the dry run is not valid: {plan}")


def read(job_id: str, workers: int = 2) -> None:
    """Attach a finished job and print its units' rows. Nothing is launched, and a run already sealed here
    under another job id is refused."""
    request, run = BUILD / JOB / "decks" / "batch.json", BUILD / JOB / "run"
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
    """Every unit whose run is sealed, with the path of its record: the fleet's pool, and a probe's on this
    host where the fleet has not run the unit."""
    found = [(name, BUILD / JOB / "run" / name / "jit.txt") for name in DECKS
             if (BUILD / JOB / "run" / noise.KLT_SEALED_REPORT).is_file()]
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


def fit(values: list[float], times: list[float], frequency: float) -> tuple[float, float, float, float]:
    """The least-squares sinusoid of ``frequency`` in ``values`` against ``times`` beside a line, the four
    together in one normal system on the times about their middle and the values about their mean, the line's
    time scaled to the window: the line's value at the first time, its slope per second, and the cosine and sine
    amplitudes. Section 49's fit (:func:`vref_path.fit`) takes the line first and the sinusoid on what it leaves,
    and over a window of a non-integer number of the sinusoid's cycles the line takes part of the sinusoid: 7
    per cent of its amplitude at 1.67 cycles."""
    n = len(values)
    mid = sum(times) / n
    span = times[-1] - times[0]
    mean = sum(values) / n
    w = 2.0 * math.pi * frequency
    tau = [(t - mid) / span for t in times]
    cosine, sine = [math.cos(w * (t - mid)) for t in times], [math.sin(w * (t - mid)) for t in times]
    left = [x - mean for x in values]
    columns = ([1.0] * n, tau, cosine, sine)
    normal = [[sum(a * b for a, b in zip(column, other)) for other in columns] for column in columns]
    rhs = [sum(a * x for a, x in zip(column, left)) for column in columns]
    constant, scaled, cosine_amplitude, sine_amplitude = path.solve(normal, rhs)
    slope = scaled / span
    return mean + constant + slope * (times[0] - mid), slope, cosine_amplitude, sine_amplitude


def turn(cosine: float, sine: float, theta: float) -> tuple[float, float]:
    """A sinusoid fitted against times counted from an origin ``theta`` radians along its own cycle, turned onto
    the axes of absolute time: its cosine and sine amplitudes there."""
    return cosine * math.cos(theta) - sine * math.sin(theta), cosine * math.sin(theta) + sine * math.cos(theta)


def shift_ps(k_hz_per_a: float, ampere: float, carrier_hz: float, offset: float) -> float:
    """The cosine coefficient in ps of a fixed-phase crossing for a sine current.

    The frequency perturbation integrates to a phase term of -K A cos(ωt)/ω
    in cycles. The crossing moves by minus that phase divided by the carrier.
    """
    return 1e12 * k_hz_per_a * ampere / (2.0 * math.pi * carrier_hz * offset)


def sensitivity(instance: str) -> float:
    """``K`` of ``instance`` in Hz/A from section 30's table, the odd part of its two directions."""
    rows = driver.recorded()
    reference = [float(v) for v in rows["driver_ref"]["block_period_ps"].split()]
    plus, minus = (rows[driver.unit(instance, sign)] for sign in (1, -1))
    return driver.sensitivity(reference, [float(v) for v in plus["block_period_ps"].split()],
                              [float(v) for v in minus["block_period_ps"].split()], driver.current(instance))["k_hz_per_a"]


def sequences(record: Path, count: int = path.OFFSET_PERIODS) -> dict:
    """The four sequences of section 33 over the first ``count`` pairs of one record, the rising and the falling
    edge's time, their mean and half their distance, each with the times of its own samples: an edge's its
    crossings, the mean's and the half-distance's the middle of each pair. With them the period."""
    half = 0.5 * dut.NOMINAL.vdd
    rising, falling = (base.grid_edges(record, half, rising=r) for r in (True, False))
    pairs = list(zip(rising, falling[falling[0] < rising[0]:]))[:count]
    rise, fall = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
    middle = [(a + b) / 2.0 for a, b in pairs]
    return {"rising": rise, "falling": fall, "fundamental": [(a + b) / 2.0 for a, b in pairs],
            "duty": [(b - a) / 2.0 for a, b in pairs],
            "times": {"rising": rise, "falling": fall, "fundamental": middle, "duty": middle},
            "period": (rise[-1] - rise[0]) / (len(rise) - 1)}


def reading(unit: str, found: dict) -> dict:
    """One record's row, as section 49's (:func:`vref_path.reading`): the period, the mean of half the distance
    of the two edges with its standard error, and the fitted sinusoid of each sequence against its own times,
    turned onto the injected sinusoid's axes at the sequence's own first time: the in-phase (direct) and the
    quadrature amplitude in ps, the latter beside the crossing-time shift predicted by section 30's ``K``."""
    if found["status"] != "pass":
        raise ValueError(f"unit {unit!r} did not pass: {found['status']}")
    record = found["directory"] / "jit.txt"
    digest = found["files"]["jit.txt"][:16]
    sequences_ = sequences(record)
    duty = sequences_["duty"]
    count = len(duty)
    mean = sum(duty) / count
    rms = math.sqrt(sum((v - mean) ** 2 for v in duty) / (count - 1))
    name, offset, _ = DECKS[unit]
    row = {field: "" for field in FIELDS}
    row.update({"unit": unit, "status": found["status"], "unit_s": f"{found.get('duration_s', 0.0):.1f}",
                "deck_sha256": found["deck_sha256"][:16], "jit_sha256": digest, "periods": str(count),
                "period_ps": f"{1e12 * sequences_['period']:.6f}", "duty_mean_ps": f"{1e12 * mean:.6f}",
                "duty_se_ps": f"{1e12 * rms / math.sqrt(count):.6f}", "duty_rms_ps": f"{1e12 * rms:.6f}",
                "t0_s": f"{sequences_['times']['rising'][0]:.12e}", "instance": name, "current_a": f"{current(unit):.9e}",
                "offset_hz": f"{offset:.0f}", "port": " ".join(ports()[name]),
                "k_shift_ps": f"{shift_ps(sensitivity(name), current(unit), 1.0 / sequences_['period'], offset):.6f}"})
    for key in SEQUENCES:
        own = sequences_["times"][key]
        # The time base is the uniform grid of the periods, not a sequence's own times: an edge's time carries its
        # modulation, and fitted against itself the line's column takes it (section 49).
        times = [k * sequences_["period"] for k in range(count)]
        theta = 2.0 * math.pi * offset * (own[0] + times[-1] / 2.0)
        *_, cosine, sine = fit(sequences_[key], times, offset)
        absolute_cos, absolute_sin = turn(cosine, sine, theta)
        row[f"amplitude_{key}"] = f"{1e12 * math.hypot(cosine, sine):.6f}"
        row[f"phase_{key}"] = f"{math.atan2(sine, cosine):.6f}"
        row[f"inphase_{key}"] = f"{1e12 * absolute_sin:.6f}"
        row[f"quadrature_{key}"] = f"{1e12 * absolute_cos:.6f}"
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


def direct(instance: str, offset: float, key: str) -> float | None:
    """The direct part of an instance's transfer at ``offset`` in s/A: its deck's in-phase amplitude over the
    sinusoid's current; None where the deck has not run."""
    unit = unit_id(instance, offset)
    held = base.recorded(RECORD).get(unit) if RECORD.is_file() else None
    if held is None:
        return None
    return 1e-12 * float(held[f"inphase_{key}"]) / float(held["current_a"])


def shifted(instance: str, offset: float, key: str) -> float | None:
    """The quadrature part of an instance's transfer at ``offset`` in s/A, read in the same deck; None where
    the deck has not run."""
    unit = unit_id(instance, offset)
    held = base.recorded(RECORD).get(unit) if RECORD.is_file() else None
    if held is None:
        return None
    return 1e-12 * float(held[f"quadrature_{key}"]) / float(held["current_a"])


def level(transfer_s_per_a: float, s_a2_hz: float) -> float:
    """The level a clock edge of transfer ``transfer_s_per_a`` reads for a current noise of PSD ``s_a2_hz``, in
    dBc/Hz at ``CARRIER``, in the row's own units (:func:`vref_path.edge_level`)."""
    return path.edge_level(transfer_s_per_a, s_a2_hz)


def record_rows(table: dict[str, dict], set_name: str) -> list[dict]:
    """The merged two-edge records of a set. The bias network used two realizations."""
    if set_name != "bias":
        return list(eight.set_of(table, set_name).values())
    return [table[unit] for realization in stage.REALIZATIONS
            if (unit := stage.unit("bias", realization)) in table and table[unit].get("status", "pass") == "pass"]


def record_levels(rows_: list[dict], band: str) -> dict[str, tuple[float, float]]:
    """Each sequence's level and standard error from the power mean across realizations."""
    if not rows_:
        return {}
    return {key: plant.power_mean([float(row[f"band_{key}_{band}_dbc_hz"]) for row in rows_]) for key in SEQUENCES}


def records(set_name: str, band: str) -> dict[str, tuple[float, float]]:
    return record_levels(record_rows(eight.tables()[2], set_name), band)


def band_sources(names: tuple[str, ...], band: tuple[str, float, float],
                 carriers: tuple[float, ...]) -> tuple[dict[str, float], dict[str, float]]:
    """Mean source PSD and phase conversion per unit of squared time transfer.

    Average linear power over the FFT bins of each record, then over records,
    as in ``plant.band_level`` and ``plant.power_mean``.
    """
    source_psd = {name: [] for name in names}
    phase_power = {name: [] for name in names}
    for carrier in carriers:
        spacing = carrier / plant.PAD
        bins = plant.bins_of(band, spacing)
        phase_scale = (2.0 * math.pi * carrier) ** 2 / 2.0
        for name in names:
            mean_psd = fmean(sum(path.injected(name, index * spacing)) for index in range(bins.start, bins.stop))
            source_psd[name].append(mean_psd)
            phase_power[name].append(mean_psd * phase_scale)
    return ({name: fmean(source_psd[name]) for name in names},
            {name: fmean(phase_power[name]) for name in names})


def levels() -> list[dict]:
    """Compare predicted and recorded band powers, using each band's measured drive transfer."""
    out = []
    edge_table = eight.tables()[2]
    bands = {band[0]: band for band in plant.BANDS}
    for set_name, names in SETS.items():
        edge_rows = record_rows(edge_table, set_name)
        carriers = tuple(float(record["carrier_hz"]) for record in edge_rows) or (CARRIER,)
        for tag, offset in BAND_DRIVES.items():
            if any(direct(name, offset, "fundamental") is None for name in names):
                continue
            row = {"set": set_name, "band": tag, "offset_hz": f"{offset:.0f}", "instances": " ".join(names)}
            source_psd, phase_power = band_sources(names, bands[tag], carriers)
            total_psd = sum(source_psd.values())
            row["s_a2_hz"] = f"{total_psd:.6e}"
            for key in SEQUENCES:
                direct_sq = {name: direct(name, offset, key) ** 2 for name in names}
                direct_power = sum(direct_sq[name] * phase_power[name] for name in names)
                shift_power = sum(shifted(name, offset, key) ** 2 * phase_power[name] for name in names)
                time_psd = sum(direct_sq[name] * source_psd[name] for name in names)
                row[f"{key}_transfer_s_per_a"] = f"{math.sqrt(time_psd / total_psd):.6e}"
                row[f"{key}_direct_dbc_hz"] = f"{10.0 * math.log10(direct_power):.2f}"
                row[f"{key}_shift_dbc_hz"] = f"{10.0 * math.log10(shift_power):.2f}"
                row[f"{key}_sum_dbc_hz"] = f"{10.0 * math.log10(direct_power + shift_power):.2f}"
            for key, (mean, error) in record_levels(edge_rows, tag).items():
                row[f"{key}_record_dbc_hz"] = f"{mean:.2f}"
                row[f"{key}_record_se"] = f"{error:.2f}"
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
    """Print each deck's four sequences in their direct and shift parts beside section 30's ``K``, the
    linearity of the two half-current decks, and the prediction table."""
    held = base.recorded(RECORD) if RECORD.is_file() else {}
    print(f"reference-free: every deck is section 35's sbase_t800 with one Idrive card; K from section 30 at T/400")
    for unit, (name, offset, scale) in DECKS.items():
        if unit not in held:
            print(f"{unit:26s} not run")
            continue
        row = held[unit]
        parts = "  ".join(f"{key}: {float(row[f'amplitude_{key}']):8.3f} ps = {float(row[f'inphase_{key}']):8.3f} in phase + "
                          f"{float(row[f'quadrature_{key}']):8.3f} quadrature" for key in SEQUENCES)
        print(f"{unit:26s} {row['status']:4s} {row['unit_s']:6s} s  period {row['period_ps']}  current {float(row['current_a'])*1e6:6.2f} uA  "
              f"K-shift of the mean predicted {float(row['k_shift_ps']):8.3f} ps\n    {parts}")
    for name in HALF:
        full, half = held.get(unit_id(name, OFFSETS[0])), held.get(unit_id(name, OFFSETS[0], 0.5))
        if full is None or half is None:
            continue
        ratios = "  ".join(f"{key}: {float(half[f'amplitude_{key}']) / float(full[f'amplitude_{key}']):.4f}" for key in SEQUENCES)
        print(f"half over full, {name} at 10 kHz: {ratios} (the current's 0.5)")
    print()
    with LEVELS.open() as handle:
        for row in csv.DictReader(handle):
            print(" ".join(f"{key}={row[key]}" for key in LEVEL_FIELDS if key != "instances"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for command, args in (("compose", ()), ("read", ("job_id",)), ("probe", ("unit",)), ("collect", ()), ("verify", ()),
                          ("levels", ()), ("summary", ())):
        added = sub.add_parser(command)
        for arg in args:
            added.add_argument(arg)
        if command in ("read", "probe"):
            added.add_argument("--workers", type=int, default=2)
    found = vars(parser.parse_args())
    {"compose": compose, "read": lambda: read(found["job_id"], found["workers"]), "probe": lambda: probe(found["unit"]),
     "collect": collect, "verify": verify, "levels": table, "summary": summary}[found["command"]]()


if __name__ == "__main__":
    main()
