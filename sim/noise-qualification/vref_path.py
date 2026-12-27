#!/usr/bin/env python3
"""The path of the pulse-width modulation of CLK_OUT: ``vref`` to the two
edges, read by a deterministic deck that displaces ``vref`` (README section 49).

Section 48 located the modulation in the bias and reference network's
sources: each edge of CLK_OUT from 7 to 20 kHz at -134.21 and -132.48 dBc/Hz
against their mean at -151.02, and left the transfer uncomputed. The
candidate fixes the DC level of XOUT at ``vref`` (the loop forces XIN to it
and the feedback resistor carries it to XOUT) against the buffer's fixed
trip point, so a displacement of ``vref`` moves the two edges against each
other and leaves their mean. Here that transfer is read on the candidate's
own switching trajectory: section 35's ``T/800`` reference deck ``sbase_t800``
(no source, the settled seed, ``trtol`` 1/16, 800 samples a period, the
deterministic twin of the group records') with a current source from the ground into ``vref``, at nothing, at a
constant and as a sinusoid at 10 kHz and 30 kHz. The crossings of CLK_OUT at
half supply are read per period (:func:`settled_records.grid_edges`): the
shift of half the distance of the two edges under the constant, and the
amplitude of the sinusoid in each edge, in their mean and in half their
distance, each against the displacement of ``vref`` the AC bench gives the
current gives through the impedance of ``vref`` (the reference diode's port).

With the transfer, the levels the sets' sources should give each edge are
predicted from what the decks inject: ``transfer`` is the AC bench of the
candidate at its operating point with a unit current across the drain-source
port of each of the bias network's instances, the port the decks inject, and
the predicted level of a set at an offset is the power sum over its
instances of their period-average thermal and 1/f PSDs as the decks inject
them (``switching-sources.json``) times that transfer, in the row's own
units (:func:`plant_noise.band_level`). ``summary`` prints the transfer, the
predictions and the levels the records of sections 48 and 49 read.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/vref_path.py bench
    ... vref_path.py local <unit>
    ... vref_path.py read
    ... vref_path.py verify
    ... vref_path.py summary

``local`` runs one deterministic deck on this host through ``klt sim``'s local
backend (about 800 s); ``bench`` runs the AC benches (under a second each).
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
import stage_groups as stage
import source_groups as groups
from harness import dut, noise

BUILD = base.BUILD.with_name("vref")
RECORD = base.HERE / "vref-path-20261227.csv"
TRANSFER = base.HERE / "vref-transfer-20261227.csv"
STEPS = groups.STEPS
CURRENT_A = 0.5e-6
# (unit id, the card's current, what it displaces ``vref`` with)
DECKS = {"vref_t800_ref": ("0", "nothing"),
         "vref_t800_dc": (f"{CURRENT_A!r}", f"a constant {CURRENT_A:.1e} A"),
         "vref_t800_10k": (f"SIN(0 {CURRENT_A!r} 10e3)", f"a 10 kHz sinusoid of {CURRENT_A:.1e} A"),
         "vref_t800_30k": (f"SIN(0 {CURRENT_A!r} 30e3)", f"a 30 kHz sinusoid of {CURRENT_A:.1e} A")}
FREQUENCIES = {"vref_t800_10k": 10e3, "vref_t800_30k": 30e3}
REFERENCE, CONSTANT = "vref_t800_ref", "vref_t800_dc"
TIMEOUT_S = 2700.0
SOURCE_KEYS = ("shift", "dense", "only", "crystal", "hold", "nt", "source", "stream", "steps", "sources")
PORTS = {"miref": ("x1.vref", "vdd"), "mref": ("x1.vref", "0"), "mnm": ("x1.pbias", "x1.nbss"),
         "mnbd": ("x1.nbias", "x1.nbss"), "mpbd": ("x1.pbias", "vdd")}
AC_POINTS = 1000
AC_LOW_HZ, AC_HIGH_HZ = 1e-6, 1e6
SEQUENCES = plant.SEQUENCES
FIELDS = ("unit", "status", "unit_s", "deck_sha256", "jit_sha256", "periods", "period_ps", "duty_mean_ps", "duty_se_ps",
          "duty_rms_ps", *(f"{key}_{name}" for key in ("amplitude", "phase") for name in SEQUENCES),
          "vref_v")
TRANSFER_FIELDS = ("instance", "offset_hz", "z_vref_ohm", "transfer_v_per_a", "thermal_a2_hz", "flicker_a2_hz",
                   "s_vref_v2_hz", "edge_dbc_hz", "set_edge_dbc_hz")
OFFSET_PERIODS = edges.OFFSET_PERIODS


def displaced(current: str) -> list[str]:
    """The candidate's lines with a current source from the ground into ``vref``, inside the subcircuit."""
    lines = dut.load_dut()
    end = max(k for k, line in enumerate(lines) if line.lower().startswith(".ends"))
    return [*lines[:end], f"Idis 0 vref {current}", *lines[end:]]


def unit_options(unit_id: str) -> dict:
    """The ``noise.dut_settling_deck`` arguments of a unit: the deterministic twin of section 29's
    ``split-800`` decks (the group records' deck with no source), the displacement its card carries."""
    recorded = dict(groups.dense.unit_options()[groups.dense.split_unit(STEPS, 1)])
    options = {key: value for key, value in recorded.items() if key not in SOURCE_KEYS}
    options.update(tmax_per_cycle=STEPS, jit_cycles=noise.JIT_CYCLES, jitter_filter="digital", jit_per_cycle=STEPS,
                   node_vectors=("x1.vref",))
    return options


def deck(unit_id: str) -> str:
    """The deck of a unit: section 29's ``split-800`` deck with no source and the displacement of ``vref``."""
    fx = dut.FIXTURES["N"]
    options = unit_options(unit_id)
    t_en, window = options.pop("t_en"), options.pop("window")
    tail = options.pop("tail")
    return noise.dut_settling_deck(dut.NOMINAL, fx, displaced(DECKS[unit_id][0]), t_en, t_en + tail,
                                   noise.settling_windows(t_en, window, fx), **options)


def twin() -> str:
    """The units' deck without its card: section 29's ``split-800`` deck with no source, as
    :func:`seeded_pair.deck` composes it at the same settings and the settled seed."""
    recorded = dict(groups.dense.unit_options()[groups.dense.split_unit(STEPS, 1)])
    options = {key: recorded[key] for key in ("seed_a", "save_exports", "tail", "window", "steps", "t_en", "solver")}
    return base.seeded_pair.deck(**options, sources=None, hold=base.HOLD_S[STEPS])


def local(unit_id: str) -> None:
    """Run the deck of ``unit_id`` on this host through ``klt sim``'s local backend and seal its run, as
    ``solver_search.local`` does; ``read`` then finds its record."""
    if unit_id not in DECKS:
        raise ValueError(f"no unit {unit_id!r}; expected one of {sorted(DECKS)}")
    out = BUILD / unit_id
    request = out / "decks" / "local.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (deck(unit_id), TIMEOUT_S)})
        request.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(request, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    for unit in report.get("units", []):
        print(unit["id"], unit["status"], unit.get("duration_s"), json.dumps(unit.get("error") or {}), flush=True)


def collected() -> list[tuple[str, Path]]:
    """Every unit whose run is sealed, with the path of its record."""
    return [(unit_id, BUILD / unit_id / "run" / unit_id / "jit.txt") for unit_id in DECKS
            if (BUILD / unit_id / "run" / noise.KLT_SEALED_REPORT).is_file()]


def sealed(unit_id: str) -> dict:
    """The sealed report's entry of a unit that passed."""
    report = json.loads((BUILD / unit_id / "run" / noise.KLT_SEALED_REPORT).read_text())
    unit = noise.collected_units(report, BUILD / unit_id / "run", BUILD / unit_id / "decks")[unit_id]
    if unit["status"] != "pass":
        raise ValueError(f"unit {unit_id!r} did not pass: {unit['status']}")
    return unit


def fit(values: list[float], times: list[float], frequency: float) -> tuple[float, float, float, float]:
    """The least-squares sinusoid of ``frequency`` in ``values`` against ``times`` beside a line: the line's value
    at the first time, its slope per second, and the cosine and sine amplitudes. The line is fitted first and the sinusoid on what
    it leaves: the two together in one normal system lose the sinusoid to the constant's scale, an edge's time
    being some 1e-4 s and its modulation some 1e-11 s."""
    n = len(values)
    mid_t, mean = sum(times) / n, sum(values) / n
    spread = sum((t - mid_t) ** 2 for t in times)
    slope = sum((t - mid_t) * (x - mean) for t, x in zip(times, values)) / spread
    left = [x - mean - slope * (t - mid_t) for t, x in zip(times, values)]
    w = 2.0 * math.pi * frequency
    cosine, sine = [math.cos(w * t) for t in times], [math.sin(w * t) for t in times]
    cc, ss = sum(c * c for c in cosine), sum(s * s for s in sine)
    cs = sum(c * s for c, s in zip(cosine, sine))
    rc, rs = sum(c * x for c, x in zip(cosine, left)), sum(s * x for s, x in zip(sine, left))
    c, s = solve([[cc, cs], [cs, ss]], [rc, rs])
    return mean - slope * mid_t, slope, c, s


def solve(normal: list[list[float]], rhs: list[float]) -> tuple[float, ...]:
    """The solution of a small linear system by Gaussian elimination with partial pivoting."""
    n = len(rhs)
    rows = [list(row) + [value] for row, value in zip(normal, rhs)]
    for k in range(n):
        top = max(range(k, n), key=lambda i: abs(rows[i][k]))
        rows[k], rows[top] = rows[top], rows[k]
        for i in range(k + 1, n):
            factor = rows[i][k] / rows[k][k]
            rows[i] = [a - factor * b for a, b in zip(rows[i], rows[k])]
    out = [0.0] * n
    for i in reversed(range(n)):
        out[i] = (rows[i][n] - sum(rows[i][j] * out[j] for j in range(i + 1, n))) / rows[i][i]
    return tuple(out)


def sequences(record: Path, count: int = OFFSET_PERIODS) -> dict:
    """The four sequences of section 33 over the first ``count`` pairs of one record: the rising and the
    falling edge's time, their mean and half their distance, with the times of the periods and the period."""
    half = 0.5 * dut.NOMINAL.vdd
    rising, falling = (base.grid_edges(record, half, rising=r) for r in (True, False))
    pairs = list(zip(rising, falling[falling[0] < rising[0]:]))[:count]
    rise, fall = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
    return {"rising": rise, "falling": fall, "fundamental": [(a + b) / 2.0 for a, b in zip(rise, fall)],
            "duty": [(b - a) / 2.0 for a, b in zip(rise, fall)], "times": rise, "period": (rise[-1] - rise[0]) / (len(rise) - 1)}


def reading(unit_id: str) -> dict:
    """One record's row: the period, the mean of half the distance of the two edges with its standard error,
    and, for a sinusoid, the fitted amplitude and phase of it in each sequence against the period grid."""
    record = BUILD / unit_id / "run" / unit_id / "jit.txt"
    digest = noise._sha256(record)[:16]
    unit = sealed(unit_id)
    if unit["files"]["jit.txt"][:16] != digest:
        raise ValueError(f"unit {unit_id!r}: {record} is not the sealed export")
    found = sequences(record)
    duty = found["duty"]
    count = len(duty)
    mean = sum(duty) / count
    rms = math.sqrt(sum((v - mean) ** 2 for v in duty) / (count - 1))
    row = {field: "" for field in FIELDS}
    row.update({"unit": unit_id, "status": unit["status"], "unit_s": f"{unit.get('duration_s', 0.0):.1f}",
                "deck_sha256": unit["deck_sha256"][:16], "jit_sha256": digest, "periods": str(count),
                "period_ps": f"{1e12 * found['period']:.6f}", "duty_mean_ps": f"{1e12 * mean:.6f}",
                "duty_se_ps": f"{1e12 * rms / math.sqrt(count):.6f}", "duty_rms_ps": f"{1e12 * rms:.6f}"})
    # The time base is the uniform grid of the periods, not an edge's own times: a sequence fitted against
    # itself is a straight line and its modulation is the line's.
    times = [k * found["period"] for k in range(count)]
    if unit_id in FREQUENCIES:
        for key in SEQUENCES:
            *_, cosine, sine = fit(found[key], times, FREQUENCIES[unit_id])
            row[f"amplitude_{key}"] = f"{1e12 * math.hypot(cosine, sine):.6f}"
            row[f"phase_{key}"] = f"{math.atan2(sine, cosine):.6f}"
    if unit_id in (REFERENCE, CONSTANT):
        row["vref_v"] = f"{nodes_mean(unit_id):.9f}"
    return row


def nodes_mean(unit_id: str) -> float:
    """The mean of ``v(vref)`` over the ``nodes.txt`` export of a deck that saves it."""
    path = BUILD / unit_id / "run" / unit_id / "nodes.txt"
    if not path.is_file():
        return float("nan")
    _, values = noise.parse_wrdata(path)
    return sum(values[0]) / len(values[0])


def rows(workers: int = 2) -> list[dict]:
    """Every sealed unit's row."""
    return [reading(unit_id) for unit_id, _ in collected()]


def read() -> None:
    """Write the table of every sealed unit's row, in the decks' order."""
    table = rows()
    with RECORD.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(table)
    for row in table:
        print(json.dumps(row), flush=True)


def verify() -> None:
    """Hold the committed table to the sealed records."""
    held = base.recorded(RECORD)
    differing = []
    for row in rows():
        old = held.get(row["unit"])
        if old is None or {**old, "unit_s": ""} != {**row, "unit_s": ""}:
            differing.append(row["unit"])
    if differing:
        raise SystemExit("differs from the archive: " + " ".join(differing))
    print(f"verified {len(held)} units against {RECORD.name}")


def bench_deck(port: tuple[str, str]) -> str:
    """The candidate at its enabled operating point, the crystal complete as in section 31's bench, with a
    unit AC current across ``port`` (from its source node into its drain node, the port the decks inject a
    device's noise current across), and the AC sweep of the subcircuit's ``vref`` node from ``AC_LOW_HZ`` to ``AC_HIGH_HZ``."""
    drain, source = port
    fx = dut.FIXTURES["N"]
    return "\n".join([
        "* pierce_osc vref transfer bench -- GENERATED by sim/noise-qualification/vref_path.py",
        f"* port=({drain}, {source}) points={AC_POINTS} low={AC_LOW_HZ!r} high={AC_HIGH_HZ!r}",
        *dut.model_lines(dut.NOMINAL), f".param vdd_val={dut.NOMINAL.vdd!r}", *dut.load_dut(),
        "VDD vdd 0 DC {vdd_val} AC 0", "VEN en 0 {vdd_val}", noise.X1_CARD,
        f"Lm x1 n1 {fx.l_m!r}", f"Cm n1 n2 {fx.c_m!r}", f"Rm n2 xout {fx.r_m!r}",
        "Vsen xin x1 DC 0", f"C0 xin xout {fx.c_0!r}", *dut.load_lines(fx), "Rload clk 0 1e9",
        f"Iinj {source} {drain} DC 0 AC 1",
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale", "op",
        f"ac dec {AC_POINTS} {AC_LOW_HZ!r} {AC_HIGH_HZ!r}", "wrdata transfer.txt v(x1.vref)", ".endc", ".end", "",
    ])


def sweep(port: tuple[str, str]) -> tuple[list[float], list[float]]:
    """``|v(vref)|`` in V per A of the port's current over the sweep, from one run of the bench on this host."""
    run, _ = noise.run_deck(bench_deck(port), BUILD / "ac", f"{port[0]}_{port[1]}".replace(".", "_"))
    freqs, values = noise.parse_wrdata(run.parent / "transfer.txt")
    return freqs, [math.hypot(re, im) for re, im in zip(values[0], values[1])]


def at(freqs: list[float], magnitudes: list[float], offset: float) -> float:
    """The sweep's magnitude nearest ``offset`` in the logarithm."""
    return magnitudes[min(range(len(freqs)), key=lambda k: abs(math.log(freqs[k] / offset)))]


def injected(instance: str, offset: float) -> tuple[float, float]:
    """The thermal and the 1/f noise current PSD of ``instance`` as the decks inject it, in A^2/Hz at
    ``offset`` from the carrier: the period-average thermal PSD and the 1/f fit of
    ``switching-sources.json``."""
    device = {d["name"]: d for d in json.loads((base.HERE / "switching-sources.json").read_text())["devices"]}[instance]
    fit = device["flicker_fit"]
    return device["thermal_psd"], fit["a"] / offset ** fit["alpha"]


OFFSETS = (1e-3, *edges.OFFSETS_HZ)
SETS = {"reference": sets.SETS["reference"], "leads": sets.SETS["leads"], "bias": tuple(PORTS)}


def benches() -> dict[tuple[str, float], float]:
    """``|v(x1.vref)|`` in V per A of the port's current, per instance of the bias network at each of
    ``OFFSETS``, from one run of the AC bench per instance on this host (under a second each)."""
    found = {}
    for instance, port in PORTS.items():
        freqs, magnitudes = sweep(port)
        found.update({(instance, offset): at(freqs, magnitudes, offset) for offset in OFFSETS})
    return found


def transfer(transfers: dict[tuple[str, float], float]) -> list[dict]:
    """The table of the AC bench: for each instance of the bias network at each offset of the row, the
    impedance of ``vref`` (the reference diode's own port), the transfer of the instance's port current to
    ``vref``, the PSDs the decks inject, the noise they give ``vref`` through it, and the level each
    instance alone gives the rising edge of the transfer the decks read, where they have run; then each
    set's ``vref`` noise and the level it gives each sequence."""
    edge = {offset: found for offset in FREQUENCIES.values() if (found := edge_transfer(offset, transfers)) is not None}
    out = []
    for instance, port in PORTS.items():
        for offset in edges.OFFSETS_HZ:
            h = transfers[(instance, offset)]
            thermal, flicker = injected(instance, offset)
            s = (thermal + flicker) * h * h
            out.append({"instance": instance, "offset_hz": f"{offset:.0f}", "z_vref_ohm": f"{transfers[('mref', offset)]:.3f}",
                        "transfer_v_per_a": f"{h:.6e}", "thermal_a2_hz": f"{thermal:.6e}", "flicker_a2_hz": f"{flicker:.6e}",
                        "s_vref_v2_hz": f"{s:.6e}",
                        "rising_dbc_hz": f"{edge_level(edge[offset]['rising'], s):.2f}" if offset in edge else ""})
    for offset in edges.OFFSETS_HZ:
        for kind, names in SETS.items():
            s = sum(float(r["s_vref_v2_hz"]) for r in out if r["offset_hz"] == f"{offset:.0f}" and r["instance"] in names)
            row = {"instance": kind, "offset_hz": f"{offset:.0f}", "z_vref_ohm": "", "transfer_v_per_a": "",
                   "thermal_a2_hz": "", "flicker_a2_hz": "", "s_vref_v2_hz": f"{s:.6e}"}
            if offset in edge:
                row.update({f"{key}_dbc_hz": f"{edge_level(edge[offset][key], s):.2f}" for key in SEQUENCES})
            out.append(row)
    return out


def edge_transfer(offset: float, transfers: dict[tuple[str, float], float]) -> dict[str, float] | None:
    """The transfer of ``vref`` to each sequence at ``offset`` in s/V, from the sinusoid's deck: the fitted
    amplitude of the sequence over the displacement of ``vref`` the current gives through the reference
    diode's impedance; None before the deck has run."""
    unit_id = next((name for name, f in FREQUENCIES.items() if f == offset), None)
    table = base.recorded(RECORD) if RECORD.is_file() else {}
    if unit_id not in table or f"amplitude_duty" not in table[unit_id]:
        return None
    displacement = CURRENT_A * transfers[("mref", offset)]
    return {key: 1e-12 * float(table[unit_id][f"amplitude_{key}"]) / displacement for key in SEQUENCES}


def edge_level(transfer_s_per_v: float, s_vref: float) -> float:
    """The level a clock edge of transfer ``transfer_s_per_v`` reads for a ``vref`` noise of PSD ``s_vref``
    in V^2/Hz, in dBc/Hz at ``CARRIER``, in the row's own units (:func:`plant_noise.band_level`)."""
    return 10.0 * math.log10((2.0 * math.pi * sets.CARRIER) ** 2 / 2.0 * transfer_s_per_v ** 2 * s_vref)


TRANSFER_LEVELS = (*(f"{key}_dbc_hz" for key in SEQUENCES),)


def bench() -> None:
    """Run the AC benches and write the transfer table; the decks' transfer is read where their records exist."""
    transfers = benches()
    table = transfer(transfers)
    with TRANSFER.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, (*TRANSFER_FIELDS, *TRANSFER_LEVELS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(table)
    print(f"wrote {len(table)} rows to {TRANSFER.name} from {len(PORTS)} benches")


def transfer_rows(path: Path = TRANSFER) -> dict[tuple[str, str], dict]:
    """The transfer table's rows by instance (a device's name, or a set's) and offset in Hz."""
    with path.open() as handle:
        return {(row["instance"], row["offset_hz"]): row for row in csv.DictReader(handle)}


def records() -> dict[tuple[str, str, str], tuple[float, float]]:
    """The levels the records read in the bands, each set's two records pooled: (set, band, sequence) to
    the power mean and its standard error in dBc/Hz. Section 48's ``bias`` records and section 49's
    ``reference`` and ``leads`` ones, each from its two-edge table, and the every-source records beside them."""
    found = {}
    for kind, table, units in (("bias", stage.EDGE, (stage.unit("bias", r) for r in stage.REALIZATIONS)),
                               ("reference", sets.EDGE, (sets.unit("reference", r) for r in sets.REALIZATIONS)),
                               ("leads", sets.EDGE, (sets.unit("leads", r) for r in sets.REALIZATIONS)),
                               ("every", plant.EDGES, (groups.dense.split_unit(sets.STEPS, r) for r in sets.REALIZATIONS))):
        if not table.is_file():
            continue
        rows = base.recorded(table)
        mine = [rows[u] for u in units if u in rows]
        if not mine:
            continue
        for band, _, _ in plant.BANDS[:2]:
            for key in SEQUENCES:
                found[(kind, band, key)] = plant.power_mean([float(r[f"band_{key}_{band}_dbc_hz"]) for r in mine])
    return found


def summary() -> None:
    table = base.recorded(RECORD) if RECORD.is_file() else {}
    if not table:
        raise SystemExit("no record of the decks yet")
    transfers = benches()
    print("the decks:")
    for unit_id, row in table.items():
        line = (f"   {unit_id}, {DECKS[unit_id][1]}: {row['status']}, {row['unit_s']} s, period {row['period_ps']} ps, "
                f"half the distance of the edges {row['duty_mean_ps']} +- {row['duty_se_ps']} ps (RMS {row['duty_rms_ps']} ps)")
        if row.get("vref_v"):
            line += f", v(vref) {row['vref_v']} V"
        print(line)
    z = transfers[("mref", 1e-3)]
    if REFERENCE in table and CONSTANT in table:
        shift = 1e-12 * (float(table[CONSTANT]["duty_mean_ps"]) - float(table[REFERENCE]["duty_mean_ps"]))
        error = 1e-12 * math.hypot(float(table[CONSTANT]["duty_se_ps"]), float(table[REFERENCE]["duty_se_ps"]))
        print(f"the constant {CURRENT_A:.1e} A: {CURRENT_A * z * 1e3:.4f} mV of vref at {z:.1f} ohm; half the distance of the "
              f"edges shifts by {1e12 * shift:.4f} +- {1e12 * error:.4f} ps: {1e9 * shift / (CURRENT_A * z):.4f} ns/V "
              f"(+- {1e9 * error / (CURRENT_A * z):.4f})")
        a, b = nodes_mean(CONSTANT), nodes_mean(REFERENCE)
        if not (math.isnan(a) or math.isnan(b)):
            print(f"   v(vref) over the last 520 cycles: {a:.6f} V against {b:.6f} V, a shift of {1e3 * (a - b):.4f} mV")
    for unit_id, offset in FREQUENCIES.items():
        if unit_id not in table or "amplitude_duty" not in table[unit_id]:
            continue
        z = transfers[("mref", offset)]
        print(f"{DECKS[unit_id][1]}: {CURRENT_A * z * 1e3:.4f} mV of vref at {z:.1f} ohm")
        for key in SEQUENCES:
            amplitude = 1e-12 * float(table[unit_id][f"amplitude_{key}"])
            print(f"   {key:8s} {1e12 * amplitude:9.4f} ps at {float(table[unit_id][f'phase_{key}']):+.4f} rad, "
                  f"{1e9 * amplitude / (CURRENT_A * z):9.4f} ns/V")
    if not TRANSFER.is_file():
        return
    rows = transfer_rows()
    read = records()
    print("vref's noise from the decks' sources through the AC bench, and the levels it gives (dBc/Hz):")
    for offset in (10e3, 30e3):
        for kind in SETS:
            row = rows.get((kind, f"{offset:.0f}"))
            if row is None or "rising_dbc_hz" not in row:
                continue
            print(f"   {kind:9s} +{offset / 1e3:.0f} kHz: S_vref {10 * math.log10(float(row['s_vref_v2_hz'])):.2f} dB V^2/Hz; "
                  + "  ".join(f"{key} {float(row[f'{key}_dbc_hz']):.2f}" for key in SEQUENCES))
    print("the records in the 7 to 20 kHz band beside the prediction at +10 kHz (and 20 to 60 kHz beside +30 kHz):")
    for kind, band, offset in (("reference", "7k", 10e3), ("leads", "7k", 10e3), ("bias", "7k", 10e3), ("every", "7k", 10e3),
                               ("reference", "20k", 30e3), ("leads", "20k", 30e3), ("bias", "20k", 30e3), ("every", "20k", 30e3)):
        line = f"   {kind:9s} {band:>4s}"
        for key in SEQUENCES:
            if (found := read.get((kind, band, key))) is not None:
                line += f"   {key} {found[0]:8.2f} +- {found[1]:4.2f}"
            else:
                line += f"   {key} {'':8s}         "
        row = rows.get((kind, f"{offset:.0f}"))
        if row is not None and "rising_dbc_hz" in row:
            line += "   predicted " + "  ".join(f"{float(row[f'{key}_dbc_hz']):.2f}" for key in SEQUENCES)
        print(line)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("local")
    runner.add_argument("unit_id", choices=tuple(DECKS))
    commands.add_parser("read")
    commands.add_parser("verify")
    commands.add_parser("bench")
    commands.add_parser("summary")
    args = parser.parse_args()
    if args.command == "local":
        local(args.unit_id)
    elif args.command == "read":
        read()
    elif args.command == "bench":
        bench()
    elif args.command == "summary":
        summary()
    else:
        verify()


if __name__ == "__main__":
    main()
