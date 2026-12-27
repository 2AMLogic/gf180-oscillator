#!/usr/bin/env python3
"""The amplitude half of the planted control on the candidate: the frames of
section 45, and the amplitude-to-phase conversion measured by a deck that
perturbs the amplitude of the oscillation alone (README section 46).

Section 45 read each record of the draft's plant as two factors of the
plant's two halves, the quadrature half at 0.0404 and the in-phase half at
0.0111, +85.5 degrees from the first, and asked what converts amplitude into
phase at a quarter turn. Two things are read here, nothing of section 45
changed.

* ``frames``: where the two halves stand against the motional current. The
  plant's stream is demodulated in the absolute time's frame
  (:func:`shifted_windows.stream_row`); the motional current's own phase
  there is the seed's, the inductor's ``ic``: the current's phase at the
  first rising edge of each of the twenty records, from the record's own
  ``ss.txt``, beside the clock's absolute phase from its first rising edge.
  The current is read by least squares on the fine record, the clock by its
  edges. Writes ``am-pm-frames-20261227.csv``.
* ``compose``, ``read``, ``summary``: the deterministic deck of section 26 at
  ``T/800`` and ``trtol`` 1/16 with the motional resistor or inductor
  modulated sinusoidally (:class:`noise.Modulation`), over the length of a
  jitter record, in two pools of four with a control without a modulation.
  The resistor's modulation is a series voltage in phase with the current
  and perturbs the oscillation's amplitude alone; the inductor's is in
  quadrature and perturbs its phase alone, at the same envelope (``LAMBDA``).
  The clock's phase at the modulation rate is read from the edges of the
  exported clock (``jit.txt``), the current's amplitude from the simulator's
  own RMS of the motional current in every window of the deck (``meas``), and
  the ratio of the resistor deck's response to the inductor deck's is the
  amplitude-to-phase conversion against the direct path, its magnitude and
  sign. Writes ``am-pm-records-20261227.csv``.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/am_pm.py frames [--workers N]
    ... am_pm.py compose [job ...]
    ... am_pm.py read <job> <job-id> [--workers N]
    ... am_pm.py free              # the free LC of the branch with the same source, four decks of seconds on this host
    ... am_pm.py probe <unit>      # one deck on this host, through klt sim's local backend
    ... am_pm.py collect           # appends the probes' rows to the record table, once a unit
    ... am_pm.py summary

Submit the pools one after the other with ``--submit-only --wait-for-capacity 600``
(section 43); the record's ``Reproduce`` block has the commands.
"""

from __future__ import annotations

import argparse
import cmath
import csv
import json
import math
import mmap
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean, stdev
from typing import Callable

import dense_steps as dense
import draft_plant as draft
import settled_records as base
import shifted_windows as windows
import two_halves
from harness import dut, noise

HERE = base.HERE
BUILD = dense.BUILD.with_name("ampm")
FRAMES = HERE / "am-pm-frames-20261227.csv"
RECORD = HERE / "am-pm-records-20261227.csv"
FIXTURE = dut.FIXTURES["N"]
STEPS = 800
TRTOL = dense.TRTOL
FREQUENCIES = (10e3, 20e3, 40e3)
DEPTH = 0.75
HALF = DEPTH / 2.0
# The envelope of the inductor's modulation is the resistor's: l w_c L = r R at the records' carrier.
CARRIER = 23_999_915.28
LAMBDA = DEPTH * FIXTURE.r_m / (math.tau * CARRIER * FIXTURE.l_m)
CONTROL = "ampm_none"
WINDOW = dut.WINDOW_CYCLES * FIXTURE.t_cycle
EDGES = 9600
LEVEL = 0.5 * dut.NOMINAL.vdd
RECORD_S = noise.JIT_CYCLES * FIXTURE.t_cycle
# The samples of a record its first rising crossing is looked for in: five periods of the dense export.
FIRST_SAMPLES = 5 * draft.FINE_STEPS
FRAME_FIELDS = ("unit", "first_edge_s", "carrier_hz", "clock_deg", "current_deg", "terminal_deg", "chi_deg",
                "rms_deg", "irms_ma", "vpp_v")
FIELDS = ("unit", "status", "unit_s", "deck_sha256", "jit_sha256", "ss_sha256", "settled", "period_change_ppm",
          "swing_v", "irms_ma", "raw_rms_ps", "fm_hz", "depth", "windows", "window_rms_ppm", "amplitude_ppm", "amplitude_deg",
          "vpp_ppm", "vpp_deg", "predicted_ppm", "rising_ps", "rising_deg", "falling_ps", "falling_deg", "phase_ps",
          "phase_deg", "pulse_ps", "pulse_deg", "predicted_ps", "edges", "accepted", "rejected")


def unit(kind: str, fm: float, depth: float) -> str:
    return f"ampm_{kind}_{fm / 1e3:.0f}k_d{round(depth * 1000):03d}"


def modulation_of(unit_id: str) -> noise.Modulation | None:
    """The modulation of a unit by id, or none for the control."""
    if unit_id == CONTROL:
        return None
    kind, rate, depth = unit_id.split("_")[1:]
    fm = float(rate[:-1]) * 1e3
    d = float(depth[1:]) / 1000.0
    return noise.Modulation(fm, r=d) if kind == "r" else noise.Modulation(fm, l=LAMBDA * d / DEPTH)


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: section 26's deterministic jitter record at
    ``T/800`` with the row's solver tolerance, the deck's measured windows one ``WINDOW_CYCLES`` wide so the
    motional current's envelope is read every 256 periods, and the modulation of the unit."""
    common = dict(base.unit_options()["series_t800_det"], solver={"trtol": TRTOL}, window=WINDOW)
    units = {CONTROL: dict(common)}
    for fm in FREQUENCIES:
        for d in (DEPTH, HALF) if fm == FREQUENCIES[0] else (DEPTH,):
            for kind in "rl":
                units[unit(kind, fm, d)] = dict(common, modulation=modulation_of(unit(kind, fm, d)))
    return units


UNITS = tuple(unit_options())
POOLS = {"ampm-a": (unit("r", 10e3, DEPTH), unit("r", 20e3, DEPTH), unit("r", 40e3, DEPTH), unit("r", 10e3, HALF), CONTROL),
         "ampm-q": (unit("l", 10e3, DEPTH), unit("l", 20e3, DEPTH), unit("l", 40e3, DEPTH), unit("l", 10e3, HALF))}
assert all(u in UNITS for members in POOLS.values() for u in members)


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


def solve(matrix: list[list[float]], right: list[float]) -> list[float]:
    """A real linear system by elimination with pivoting; a singular system is refused."""
    k = len(right)
    rows = [row + [value] for row, value in zip(matrix, right)]
    for col in range(k):
        pivot = max(range(col, k), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) == 0.0:
            raise ValueError("the system is singular")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(col + 1, k):
            factor = rows[r][col] / rows[col][col]
            rows[r] = [x - factor * y for x, y in zip(rows[r], rows[col])]
    out = [0.0] * k
    for r in range(k - 1, -1, -1):
        out[r] = (rows[r][k] - sum(rows[r][c] * out[c] for c in range(r + 1, k))) / rows[r][r]
    return out


def line(times: list[float], values: list[float], fm: float) -> complex:
    """The complex amplitude of a sinusoid of ``fm`` in ``values`` at ``times``, in the modulation's own frame
    (the deck's ``cos(2 pi fm time)``): the least squares of a constant, a slope, the cosine and the sine, and the
    cosine's weight less j times the sine's. A slope is not orthogonal to the quadrature of a sinusoid over whole
    periods, so it is fitted with it and not removed before it."""
    n = len(times)
    if n < 8:
        raise ValueError("a line needs eight or more samples")
    mt = fmean(times)
    w = math.tau * fm
    columns = ([1.0] * n, [t - mt for t in times], [math.cos(w * t) for t in times], [math.sin(w * t) for t in times])
    gram = [[sum(x * y for x, y in zip(a, b)) for b in columns] for a in columns]
    right = [sum(x * v for x, v in zip(a, values)) for a in columns]
    a, _, cosine, sine = solve(gram, right)
    return cosine - 1j * sine


# The engine prints an RMS measure with its interval (``from=`` and ``to=``) and a MAX or MIN one with the time of
# its extreme (``at=``); the interval of a window is the RMS's.
_MEAS_WINDOW = re.compile(r"^(vmax|vmin|irms)_(\d+)\s*=\s*(\S+)(?:\s+from=\s*(\S+)\s+to=\s*(\S+)|\s+at=\s*(\S+))")


def measured_windows(log: str) -> list[dict]:
    """The deck's measured windows from the engine's log, earliest first: ``from``, ``to``, their ``centre`` and
    width as the engine reports them, the motional current's RMS and the terminal voltage's peak-to-peak."""
    found: dict[int, dict] = {}
    for raw in log.splitlines():
        match = _MEAS_WINDOW.match(raw.strip())
        if not match:
            continue
        kind, k, value, lo, hi, at = match.groups()
        window = found.setdefault(int(k), {})
        window[kind] = float(value)
        if lo is not None:
            window.update(**{"from": float(lo), "to": float(hi)})
    out = []
    for k in sorted(found):
        window = found[k]
        if {"vmax", "vmin", "irms", "from", "to"} <= window.keys():
            out.append({"k": k, "from": window["from"], "to": window["to"], "centre": 0.5 * (window["from"] + window["to"]),
                        "irms": window["irms"], "vpp": window["vmax"] - window["vmin"]})
    return out


def amplitude_ppm(value: complex) -> tuple[str, str]:
    """A line's magnitude in ppm and its phase in degrees, as the table prints them."""
    return f"{1e6 * abs(value):.4f}", f"{math.degrees(cmath.phase(value)):.3f}"


def line_ps(value: complex) -> tuple[str, str]:
    """A line of the clock's phase in ps and its phase in degrees, as the table prints them."""
    return f"{1e12 * abs(value):.4f}", f"{math.degrees(cmath.phase(value)):.3f}"


def sinc(u: float) -> float:
    return 1.0 if u == 0.0 else math.sin(math.pi * u) / (math.pi * u)


def reading(task: tuple[str, dict, float]) -> dict:
    """One collected unit: the settling of :func:`noise.settling_result`, the current's amplitude at the
    modulation rate from the deck's measured windows (the rectangular window's ``sinc`` divided back out), the
    clock's phase at that rate from the last ``EDGES`` periods of the exported clock on the rising edge, the
    falling edge, their mean and half their distance, and the first-order response the modulation asks of the
    current (:meth:`noise.Modulation.response`)."""
    name, unit_row, level = task
    out = {"unit": name, "status": unit_row["status"], "unit_s": unit_row.get("duration_s"),
           "deck_sha256": unit_row["deck_sha256"][:16],
           **{f"{f.removesuffix('.txt')}_sha256": digest[:16] for f, digest in unit_row["files"].items()}}
    if unit_row["status"] != "pass":
        return out
    result = noise.settling_result(unit_row["log"], unit_row["directory"], unit_row["deck_text"], dut.NOMINAL, FIXTURE)
    stable, jitter = result["stability"], result["jitter"]
    out.update(settled=result["settled"], period_change_ppm=f"{stable['period']['change_ppm']:.3f}",
               swing_v=f"{stable['vpp']['w2']:.6f}", irms_ma=f"{1e3 * stable['irms']['w2']:.6f}",
               raw_rms_ps=f"{jitter['unfiltered_rms_ps']:.4f}")
    windows = measured_windows(unit_row["log"])
    t_en = base.T_SERIES_S
    inside = [w for w in windows if w["from"] >= t_en - RECORD_S - 1e-15 and w["to"] <= t_en + 1e-15]
    irms = [w["irms"] for w in inside]
    vpp = [w["vpp"] for w in inside]
    times = [w["centre"] for w in inside]
    mean_i = fmean(irms)
    x = [v / mean_i - 1.0 for v in irms]
    out.update(windows=len(inside), window_rms_ppm=f"{1e6 * math.sqrt(fmean((v - fmean(x)) ** 2 for v in x)):.3f}")
    mod = modulation_of(name)
    fm = mod.fm_hz if mod else FREQUENCIES[0]
    out.update(fm_hz=fm, depth=(mod.r or mod.l) if mod else 0.0)
    scale = sinc(fm * (inside[0]["to"] - inside[0]["from"]))
    amplitude = line(times, x, fm) / scale
    voltage = line(times, [v / fmean(vpp) - 1.0 for v in vpp], fm) / scale
    out.update(zip(("amplitude_ppm", "amplitude_deg", "vpp_ppm", "vpp_deg"), (*amplitude_ppm(amplitude), *amplitude_ppm(voltage))))
    record = unit_row["directory"] / "jit.txt"
    rising = base.grid_edges(record, level, rising=True)[-EDGES:]
    falling = base.grid_edges(record, level, rising=False)
    falling = [f for f in falling if rising[0] < f < rising[-1]][-len(rising) + 1:]
    carrier = (len(rising) - 1) / (rising[-1] - rising[0])
    t0 = rising[0]
    turns = math.tau * carrier
    # The clock's phase is the cosine's argument: an edge that arrives late is a phase that has advanced backwards,
    # the estimator's own sign (``arg`` of the mixed clock).
    tau_r = [-(t - t0 - k / carrier) * turns for k, t in enumerate(rising)]
    tau_f = [-(t - t0 - (k + 0.5) / carrier) * turns for k, t in enumerate(falling)]
    n = min(len(tau_r), len(tau_f))
    phase = [(a + b) / 2.0 for a, b in zip(tau_r[:n], tau_f[:n])]
    pulse = [(b - a) / 2.0 for a, b in zip(tau_r[:n], tau_f[:n])]
    grid = rising[:n]
    for key, values in (("rising", tau_r[:n]), ("falling", tau_f[:n]), ("phase", phase), ("pulse", pulse)):
        found = line(grid, values, fm) / turns
        out.update(zip((f"{key}_ps", f"{key}_deg"), line_ps(found)))
    out.update(edges=n, predicted_ps="0.0")
    if mod is not None:
        phi, amp = mod.response(FIXTURE, carrier)
        out.update(predicted_ppm=f"{1e6 * (amp or phi):.4f}", predicted_ps=f"{1e12 * (phi or amp) / turns:.4f}")
    if "Transient timepoints" in unit_row["log"]:
        out.update(noise.transient_points(unit_row["log"]))
    return out


CAMPAIGN = base.Campaign(BUILD, POOLS, deck, FIELDS, (), reading)


# --- the frames of the twenty planted records -------------------------------------------------------

def first_edge(path: Path, level: float, stride: int = 20) -> float:
    """The first rising crossing of ``level`` in a one-column ``jit.txt`` of fixed-width lines, read as
    :func:`settled_records.grid_edges` reads one and stopped at the first."""
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        def value(k: int) -> float:
            return float(data[k * base.LINE + base.LINE // 2:(k + 1) * base.LINE])

        def time(k: int) -> float:
            return float(data[k * base.LINE:k * base.LINE + base.LINE // 2])

        last = value(0)
        for k in range(stride, FIRST_SAMPLES, stride):
            here = value(k)
            if last < level <= here:
                lo, hi = k - stride, k
                while hi - lo > 1:
                    middle = (lo + hi) // 2
                    lo, hi = (middle, hi) if value(middle) < level else (lo, middle)
                t0, t1 = time(lo), time(hi)
                return t0 + (level - value(lo)) / (value(hi) - value(lo)) * (t1 - t0)
            last = here
    raise ValueError(f"{path}: no rising crossing of {level} in its first samples")


def phase_at(t: list[float], y: list[float], carrier: float) -> tuple[float, float]:
    """The phase in degrees and the amplitude of a sinusoid of ``carrier`` in ``y`` at ``t``, by least squares
    on the cosine and the sine: ``y ~ A cos(w t) + B sin(w t)`` is ``C cos(w t + phase)`` with ``phase =
    -atan2(B, A)``, the absolute frame's."""
    w = math.tau * carrier
    sc = ss = scs = a = b = 0.0
    for tk, yk in zip(t, y):
        c, s = math.cos(w * tk), math.sin(w * tk)
        sc += c * c
        ss += s * s
        scs += c * s
        a += yk * c
        b += yk * s
    det = sc * ss - scs * scs
    big = (a * ss - b * scs) / det
    small = (b * sc - a * scs) / det
    return math.degrees(-math.atan2(small, big)), math.hypot(big, small)


def frame_row(task: tuple[str, str]) -> dict:
    """One of the twenty records: the clock's absolute phase from its first rising edge with the record's
    carrier, the motional current's and the terminal voltage's from the fine record, and the current's over
    the clock's (``chi``)."""
    unit_id, path = task
    directory = Path(path).parent
    carrier = float(windows.records()[unit_id]["carrier_hz"])
    edge = first_edge(Path(path), LEVEL)
    t, (vd, im, clk, ivdd) = noise.parse_wrdata(directory / "ss.txt")
    edges = noise.crossings(t, clk, LEVEL, rising=True)
    clock = [cmath.exp(-1j * math.tau * carrier * tk) for tk in edges]
    mean_clock = sum(clock) / len(clock)
    clock_deg = math.degrees(cmath.phase(mean_clock))
    current_deg, amp = phase_at(t, im, carrier)
    terminal_deg, vpp = phase_at(t, vd, carrier)
    first_deg = math.degrees((-math.tau * carrier * edge) % math.tau)
    return {"unit": unit_id, "first_edge_s": f"{edge:.9e}", "carrier_hz": f"{carrier:.3f}",
            "clock_deg": f"{first_deg:.3f}", "current_deg": f"{current_deg:.3f}", "terminal_deg": f"{terminal_deg:.3f}",
            "chi_deg": f"{(current_deg - clock_deg) % 360.0:.3f}",
            "rms_deg": f"{math.degrees(math.sqrt(-2.0 * math.log(abs(mean_clock)))):.3f}",
            "irms_ma": f"{1e3 * amp / math.sqrt(2.0):.6f}", "vpp_v": f"{2.0 * vpp:.6f}"}


def frame_tasks() -> list[tuple[str, str]]:
    out = []
    for unit_id in windows.TWENTY:
        job = windows.pool_of(unit_id)
        path = windows.BUILD / job / "run" / unit_id / "jit.txt"
        if not path.is_file():
            raise SystemExit(f"{unit_id}: no collected record under {path}; attach {job} first")
        out.append((unit_id, str(path)))
    return out


def frames(workers: int) -> None:
    tasks = frame_tasks()
    writer = csv.DictWriter(sys.stdout, FRAME_FIELDS, lineterminator="\n")
    writer.writeheader()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(frame_row, tasks):
            writer.writerow(row)
            sys.stdout.flush()


def probe(unit_id: str) -> None:
    """Run one unit on this host through ``klt sim``'s local backend and print its row: a debug probe of one
    deck, composed and sealed as the fleet's units are (section 40's ``fine probe``). A seeded deck is
    deterministic, so the probe's export is the fleet's own for the same deck (section 20)."""
    out = BUILD / "probe" / unit_id
    path = out / "decks" / "batch.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (deck(unit_id), base.UNIT_S)})
        path.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(path, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    found = noise.collected_units(report, out / "run", path.parent)
    base.table(reading, [(unit_id, found[unit_id], LEVEL)], FIELDS, 1)


def probes_recorded(rows: dict[str, dict], path: Path = RECORD) -> None:
    """Append to ``path`` the rows of the probes under ``BUILD`` that the table does not hold, in unit order;
    an existing row is never rewritten."""
    out = []
    for unit_id in UNITS:
        sealed = BUILD / "probe" / unit_id / "run" / noise.KLT_SEALED_REPORT
        if unit_id in rows or not sealed.is_file():
            continue
        report = json.loads(sealed.read_text())
        found = noise.collected_units(report, sealed.parent, BUILD / "probe" / unit_id / "decks")
        out.append(reading((unit_id, found[unit_id], LEVEL)))
    if out:
        with path.open("a", newline="") as handle:
            writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
            for row in out:
                writer.writerow(row)
    print(f"{len(out)} probe row(s) appended to {path}")


FREE = HERE / "am-pm-free-20261227.csv"
FREE_FIELDS = ("unit", "fm_hz", "depth", "edges", "carrier_hz", "phase_ps", "phase_deg", "predicted_ps")
FREE_S = (40e-6, 80e-6)
FREE_SEED = 3.8724e-3


def free_deck(mod: noise.Modulation | None) -> str:
    """The motional branch alone, an ideal LC with no loss and no stage, started at ``FREE_SEED`` in the inductor and
    modulated as the unit is: the same source in the same place, exported at the row's grid over ``FREE_S``."""
    rate = f"{math.tau * (mod.fm_hz if mod else 10e3)!r}"
    scale = (mod.r or mod.l) if mod else 0.0
    source = f"Bmodl nmodl n1 V = {scale!r} * cos({rate} * time) * v(0, nmodl)"
    per, t_end = STEPS, FREE_S[1]
    tstep = FIXTURE.t_cycle / per
    first = int(FREE_S[0] / tstep)
    return "\n".join([
        "* free LC of the candidate's motional branch, its inductor modulated -- GENERATED by am_pm.py",
        f"Lm 0 nmodl {FIXTURE.l_m!r} ic={FREE_SEED!r}", source, f"Cm n1 0 {FIXTURE.c_m!r}",
        *noise._control([], f"{tstep!r} {t_end!r} 0 {tstep!r} uic", [f"let imj = i(lm)[{first},{int(t_end / tstep)}]",
                                                             f"let tj = time[{first},{int(t_end / tstep)}]", "setscale tj",
                                                             "wrdata im.txt imj"], noise.SEED),
    ])


def free_reading(name: str, directory: Path) -> dict:
    """The current's rising crossings of a free-LC run read as the clock's are: the line at the unit's rate over the
    last ``EDGES`` crossings, and the first-order response the modulation asks."""
    mod = modulation_of(name) if name != CONTROL else None
    t, (current,) = noise.parse_wrdata(directory / "im.txt")
    edges = noise.crossings(t, current, 0.0, rising=True)[-EDGES:]
    carrier = (len(edges) - 1) / (edges[-1] - edges[0])
    turns = math.tau * carrier
    tau = [-(e - edges[0] - k / carrier) * turns for k, e in enumerate(edges)]
    found = line(edges, tau, mod.fm_hz if mod else FREQUENCIES[0]) / turns
    phi, amp = mod.response(FIXTURE, carrier) if mod else (0.0, 0.0)
    return {"unit": name, "fm_hz": mod.fm_hz if mod else FREQUENCIES[0], "depth": (mod.r or mod.l) if mod else 0.0,
            "edges": len(edges), "carrier_hz": f"{carrier:.3f}", "phase_ps": f"{1e12 * abs(found):.4f}",
            "phase_deg": f"{math.degrees(cmath.phase(found)):.3f}", "predicted_ps": f"{1e12 * (phi or amp) / turns:.4f}"}


def freelc() -> None:
    """Run the free LC on this host: four decks of a few seconds each (an ideal LC, one operating point at a time),
    the control and the three inductor units, and append their rows to the table once a unit."""
    out = BUILD / "free"
    rows = base.recorded(FREE) if FREE.is_file() else {}
    with ProcessPoolExecutor(max_workers=2) as pool:
        for name in (CONTROL, unit("l", 10e3, DEPTH), unit("l", 20e3, DEPTH), unit("l", 40e3, DEPTH)):
            directory = out / name
            if name in rows and (directory / "im.txt").is_file():
                continue
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "free.spice").write_text(free_deck(modulation_of(name) if name != CONTROL else None))
            subprocess.run(["ngspice", "-b", "free.spice"], cwd=directory,
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            rows[name] = free_reading(name, directory)
            print(json.dumps(rows[name]), flush=True)
    with FREE.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FREE_FIELDS, lineterminator="\n")
        writer.writeheader()
        for name in (CONTROL, unit("l", 10e3, DEPTH), unit("l", 20e3, DEPTH), unit("l", 40e3, DEPTH)):
            writer.writerow(rows[name])


def recorded(path: Path = RECORD) -> dict[str, dict]:
    with path.open() as handle:
        return {row["unit"]: row for row in csv.DictReader(handle)}


def ratio(rows: dict[str, dict], fm: float, depth: float = DEPTH) -> dict:
    """The resistor deck's phase response over the inductor deck's at ``fm``: the amplitude-to-phase conversion
    against the direct path, as the two decks' mean-of-two-edges lines stand (complex), and each over the
    first-order response its modulation asks of the current."""
    r, l = rows[unit("r", fm, depth)], rows[unit("l", fm, depth)]
    def z(row: dict, key: str) -> complex:
        return float(row[key + "_ps"]) * complex(math.cos(math.radians(float(row[key + "_deg"]))),
                                                math.sin(math.radians(float(row[key + "_deg"]))))
    pr, pl = z(r, "phase"), z(l, "phase")
    quotient = pr / pl if pl else complex(math.nan, math.nan)
    return {"fm_hz": fm, "resistor_ps": round(abs(pr), 6), "resistor_deg": round(math.degrees(cmath.phase(pr)), 4),
            "inductor_ps": round(abs(pl), 6), "inductor_deg": round(math.degrees(cmath.phase(pl)), 4),
            "ratio": round(abs(quotient), 6),
            "ratio_deg": round(math.degrees(cmath.phase(quotient)), 4),
            "ratio_db": round(20.0 * math.log10(abs(quotient)), 4),
            "resistor_amplitude_ppm": float(r["amplitude_ppm"]), "resistor_predicted_ppm": float(r["predicted_ppm"]),
            "inductor_predicted_ps": float(l["predicted_ps"])}


def frames_summary(path: Path = FRAMES) -> dict:
    """The twenty records' absolute phases: the current's mean and standard deviation, the clock's from the first
    edges, the terminal voltage's, the current's over the clock's, and what the two halves of section 45 are worth
    in the current's frame once the stream's frame is turned by the current's mean phase: the amplitude factor's
    ratio to the phase factor, in magnitude, in decibels and in angle."""
    rows = base.recorded(path)
    keys = ("clock_deg", "current_deg", "terminal_deg", "chi_deg", "rms_deg")
    out = {"records": len(rows)}
    for key in keys:
        values = [float(row[key]) for row in rows.values()]
        out[key] = (fmean(values), stdev(values))
    chi = out["chi_deg"][0]
    out["chi_deg"] = ((chi + 180.0) % 360.0 - 180.0, out["chi_deg"][1])
    return out


def halves_in_the_current_frame() -> dict:
    """Section 45's two factors as responses to the current's phase half and its amplitude half: the phase
    factor times j and the amplitude factor as they stand, their ratio in magnitude, decibels and angle, from the
    two tables of section 45 (:func:`two_halves.halves`)."""
    table, tables = windows.records(), windows.stream()
    found, phase, amplitude = two_halves.halves_of(table, tables, "offset")
    fit = two_halves.halves(found, phase, amplitude)
    direct = fit["phase"] * 1j
    conversion = fit["amplitude"] / direct
    return {"phase_half": direct, "amplitude_half": fit["amplitude"], "ratio": abs(conversion), "ratio_db": 20.0 * math.log10(abs(conversion)),
            "angle_deg": math.degrees(cmath.phase(conversion)), "phase_half_deg": math.degrees(cmath.phase(direct)),
            "amplitude_half_deg": math.degrees(cmath.phase(fit["amplitude"]))}


def summary() -> None:
    print("frames", json.dumps({k: (v if not isinstance(v, tuple) else [round(v[0], 4), round(v[1], 4)]) for k, v in frames_summary().items()}))
    print("halves in the current's frame", json.dumps({k: (f"{v.real:+.5f}{v.imag:+.5f}j" if isinstance(v, complex) else round(v, 3))
                                                        for k, v in halves_in_the_current_frame().items()}))
    rows = recorded()
    for unit_id, row in rows.items():
        print(unit_id, json.dumps({k: row[k] for k in ("status", "settled", "period_change_ppm", "swing_v", "irms_ma", "raw_rms_ps", "windows",
                                                       "window_rms_ppm", "amplitude_ppm", "amplitude_deg", "vpp_ppm", "vpp_deg", "predicted_ppm",
                                                       "rising_ps", "rising_deg", "falling_ps", "falling_deg", "phase_ps", "phase_deg", "pulse_ps",
                                                       "pulse_deg", "predicted_ps", "edges", "unit_s") if k in row}))
    for fm in FREQUENCIES:
        for d in (DEPTH, HALF) if fm == FREQUENCIES[0] else (DEPTH,):
            if unit("r", fm, d) in rows and unit("l", fm, d) in rows:
                print(json.dumps(ratio(rows, fm, d)))
    control = rows.get(CONTROL)
    if control:
        print("control", json.dumps({k: control[k] for k in ("rising_ps", "falling_ps", "phase_ps", "pulse_ps", "amplitude_ppm", "vpp_ppm")}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    frames_parser = commands.add_parser("frames")
    frames_parser.add_argument("--workers", type=int, default=2)
    compose_parser = commands.add_parser("compose")
    compose_parser.add_argument("jobs", nargs="*", metavar="job")
    reader = commands.add_parser("read")
    reader.add_argument("job", choices=POOLS)
    reader.add_argument("job_id")
    reader.add_argument("--workers", type=int, default=2)
    commands.add_parser("free")
    probe_parser = commands.add_parser("probe")
    probe_parser.add_argument("unit", choices=[u for u in UNITS])
    commands.add_parser("collect")
    commands.add_parser("summary")
    args = parser.parse_args()
    if args.command == "frames":
        frames(args.workers)
    elif args.command == "free":
        freelc()
    elif args.command == "probe":
        probe(args.unit)
    elif args.command == "collect":
        probes_recorded(recorded())
    elif args.command == "compose":
        base.compose(args.jobs or list(POOLS), CAMPAIGN)
    elif args.command == "read":
        base.read(args.job, args.job_id, args.workers, CAMPAIGN)
    else:
        summary()


if __name__ == "__main__":
    main()
