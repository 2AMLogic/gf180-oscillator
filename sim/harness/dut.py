"""DUT benches for the candidate Pierce oscillator on gf180mcuD.

BLOCK-SPECIFIC. The behavioural decks of ``spice.py`` drive an ideal crystal
with an ideal stage; these decks put the transistor-level candidate
(``design/netlist/<name>.spice``, a six-pin subcircuit VDD VSS XIN XOUT EN
CLKOUT) between the same crystal fixture and the same loads, on the pinned
PDK. What is reused unchanged is the ``bvd.py`` fixture model, the XIN-XOUT
test plane and sign conventions, the seed and the extractors of ``measure.py``.

Conventions (from spec/target-spec.md, pinned draft e51a57f):

* **Boundary.** Six pins. Ideal VDD/VSS; the whole macro's supply current is
  measured at the VDD feed. Each crystal leg carries the fixed 8 pF on-die
  MIM of the DUT plus the fixture's external, pad and board capacitors.
* **Fixtures.** ``FIXTURES``: N (24 MHz, rated 10 pF, 2/2 pF pads, R_m 20 ohm,
  C_0 1.2 pF, C_m 3.4 fF) and H (rated 12 pF, 3/3 pF pads, R_m 60 ohm, C_0
  5.0 pF). f_s from the fixture's loaded 24 MHz; L_m = 1/((2 pi f_s)^2 C_m).
* **Motional-plane AC bench.** At the enabled DC bias only the series motional
  branch is removed: C_0, both load legs, pads and the buffer stay. The test
  current is injected into XIN and returns from XOUT (``spice.TEST_CURRENT``),
  so ``Z_osc = (V(XIN) - V(XOUT)) / I`` and ``R_neg = -Re(Z_osc)`` at the
  fundamental root of ``Im(Z_osc) + w L_m - 1/(w C_m) = 0``.
* **Physical-Q enable transient.** The deck starts from its EN-low operating
  point (``tran`` without ``uic``), with a seed source that holds exactly
  0.5 nA through the motional inductor XIN -> XOUT at t = 0 and releases it
  over 1 ns, and ramps EN over 10 ns from t = 0. Cycles are cut at rising
  zero crossings of the motional current. The fine record is the last
  ``SS_CYCLES`` nominal periods before EN falls; the startup envelope is the per-cycle
  extreme of the differential crystal voltage and mean square motional
  current over the whole enabled phase. The clock table keeps only the
  cycles that repeat the clock-start result (``retained_clock_rows``). EN
  then falls (10 ns). The standby window starts 10 us and ends 110 us after
  the falling half-supply crossing.
* **Grid.** ``CONDITIONS``: the nominal point plus the 24 combinations of
  ss/ff/sf/fs x -40/25/125 C x 2.97/3.63 V. ``tt`` maps to the installed
  ``typical`` MOS section; the resistor and MIM sections are the typical
  ones (the first feasibility sweep is at nominal MIM). Statistical switches
  stay at the PDK default (off).

The decks name the PDK through ``$PDK_ROOT`` so the same bytes run on the
batch fleet; ``klt_request`` builds the ``klt sim`` deck-list request.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import hashlib
import os
import json
import math
import re
import platform
from bisect import bisect_left, bisect_right
from collections import deque
from dataclasses import asdict, dataclass, replace
from itertools import pairwise
from pathlib import Path
from typing import Iterable, Iterator

from . import measure, toolchain
from .measure import clock_edges
from .report import finalize_bundle, git_provenance, reserve_record_id
from .spice import OUT_NAME, TEST_CURRENT

TAU = 2.0 * math.pi
REPO_ROOT = Path(__file__).resolve().parents[2]
DESIGN_DIR = REPO_ROOT / "design" / "netlist"
EXPERIMENT_DIR = REPO_ROOT / "sim" / "dut-feasibility"
PDK_LIB = "$PDK_ROOT/gf180mcuD/libs.tech/ngspice"
MOS_SECTIONS = {"tt": "typical", "ff": "ff", "ss": "ss", "fs": "fs", "sf": "sf"}
PASSIVE_SECTIONS = ("res_typical", "mimcap_typical")
ESR_MAX = 60.0
F_MARK = 24e6
C_LOAD_MIM = 8e-12
C_BOARD = 0.5e-12
C_LOAD_50F = 50e-15
I_SEED = 0.5e-9
T_RAMP = 10e-9
T_RELEASE = 1e-9
T_EN_FALL = 2.4e-3
T_STANDBY = 120e-6
T_END = 2.52e-3  # end of the original v1 record
T_OFF_LO, T_OFF_HI = 10e-6, 110e-6
SAMPLES_PER_CYCLE = 40
SS_CYCLES = 520  # nominal periods, enough for 512 complete cycles at T/40
WINDOW_CYCLES = 256
SUB_CYCLES = 128
HOLD_CYCLES = 32
AC_POINTS = 2401
AC_SPAN = 12e3
TMAX_PER_CYCLE = 40
LIMITS = {
    "margin": 3.0,
    "p_xtal": 100e-6,
    "pull_ppm": 100.0,
    "duty": (0.45, 0.55),
    "level": (0.1, 0.9),
    "i_act_nom": 600e-6,
    "i_act_other": 1.20e-3,
    "i_off": 1e-6,
    "clk_off": 0.1,
    "t90": 2.0e-3,
    "settle": 10e-3,
    "stability": 1e-3,
    "period_ppm": 1.0,
    "settle_band": 0.01,
}


@dataclass(frozen=True)
class Fixture:
    name: str
    c_load_rated: float
    r_m: float
    c_0: float
    c_m: float
    f_s: float
    c_pad: float

    @property
    def l_m(self) -> float:
        w_s = TAU * self.f_s
        return 1.0 / (w_s * w_s * self.c_m)

    @property
    def c_ext(self) -> float:
        """External per-leg fit of the marked load (spec: 5/9/13 pF)."""
        return {"8p": 5e-12, "10p": 9e-12, "12p": 13e-12}[
            f"{round(self.c_load_rated * 1e12):g}p"
        ]

    @property
    def t_cycle(self) -> float:
        return 1.0 / F_MARK

    @property
    def leg_pf(self) -> float:
        """Capacitance to ground on each crystal leg, in pF (both equal)."""
        return (C_LOAD_MIM + self.c_ext + self.c_pad + C_BOARD) * 1e12

    def as_dict(self) -> dict:
        out = asdict(self)
        out.update(l_m=self.l_m, c_ext=self.c_ext, leg_pf=self.leg_pf, q=TAU * self.f_s * self.l_m / self.r_m)
        return out


FIXTURES = {
    "N": Fixture("N", 10e-12, 20.0, 1.2e-12, 3.4e-15, 23996358.0, 2e-12),
    "H": Fixture("H", 12e-12, 60.0, 5.0e-12, 3.4e-15, 23997600.0, 3e-12),
}


@dataclass(frozen=True)
class Condition:
    process: str
    temp_c: float
    vdd: float

    @property
    def id(self) -> str:
        return f"{self.process}_{self.temp_c:g}c_{self.vdd:.2f}v"

    @property
    def nominal(self) -> bool:
        return self.process == "tt" and self.temp_c == 25.0 and self.vdd == 3.3

    def as_dict(self) -> dict:
        out = asdict(self)
        out.update(id=self.id, mos_section=MOS_SECTIONS[self.process], passive_sections=list(PASSIVE_SECTIONS))
        return out


NOMINAL = Condition("tt", 25.0, 3.3)
CONDITIONS = [NOMINAL] + [
    Condition(process, temp, vdd)
    for process in ("ss", "ff", "sf", "fs")
    for temp in (-40.0, 25.0, 125.0)
    for vdd in (2.97, 3.63)
]


def model_lines(condition: Condition) -> list[str]:
    lines = [f'.include "{PDK_LIB}/design.ngspice"']
    lines.append(f'.lib "{PDK_LIB}/sm141064.ngspice" {MOS_SECTIONS[condition.process]}')
    for section in PASSIVE_SECTIONS:
        lines.append(f'.lib "{PDK_LIB}/sm141064.ngspice" {section}')
    lines.append(f".temp {condition.temp_c!r}")
    return lines


def crystal_lines(fixture: Fixture, seed_a: float = I_SEED) -> list[str]:
    """Motional branch, C_0 and the seed source. The motional inductor is
    ``lm``; its current is positive XIN -> XOUT. With the harness seed
    (:data:`I_SEED`), the DC current returns through the parallel inductor
    while the series motional capacitor is open. The source ramps to zero
    by ``T_RELEASE``. Any other ``seed_a`` sets the inductor's ``ic`` directly
    for a transient run with ``uic`` (:func:`harness.noise.settled_seed`)."""
    seeded = seed_a != I_SEED
    return [
        f"Lm xin n1 {fixture.l_m!r} ic={seed_a if seeded else 0!r}",
        f"Cm n1 n2 {fixture.c_m!r}",
        f"Rm n2 xout {fixture.r_m!r}",
        f"C0 xin xout {fixture.c_0!r}",
        *([] if seeded else [f"Iseed n1 xin PWL(0 {I_SEED!r} {T_RELEASE!r} 0)"]),
    ]


def load_lines(fixture: Fixture) -> list[str]:
    leg = fixture.c_ext
    return [
        f"Cext1 xin 0 {leg!r}",
        f"Cpad1 xin 0 {fixture.c_pad!r}",
        f"Cb1 xin 0 {C_BOARD!r}",
        f"Cext2 xout 0 {leg!r}",
        f"Cpad2 xout 0 {fixture.c_pad!r}",
        f"Cb2 xout 0 {C_BOARD!r}",
        f"Cload clk 0 {C_LOAD_50F!r}",
    ]


def header(kind: str, condition: Condition, fixture: Fixture, dut: str) -> list[str]:
    return [
        f"* pierce_osc {kind} {fixture.name} {condition.id} -- GENERATED by sim/harness/dut.py",
        f"* dut={dut} mos={MOS_SECTIONS[condition.process]} passives={','.join(PASSIVE_SECTIONS)}",
        f"* temp={condition.temp_c!r} C vdd={condition.vdd!r} V",
    ]


def ac_deck(condition: Condition, fixture: Fixture, dut: str, dut_lines: list[str]) -> str:
    """Motional-plane AC sweep with the series branch removed."""
    f1, f2 = fixture.f_s, fixture.f_s + AC_SPAN
    return "\n".join(
        [
            *header("ac", condition, fixture, dut),
            *model_lines(condition),
            f".param vdd_val={condition.vdd!r}",
            *dut_lines,
            "VDD vdd 0 {vdd_val}",
            "VEN en 0 {vdd_val}",
            f"X1 vdd 0 xin xout en clk {dut}",
            f"C0 xin xout {fixture.c_0!r}",
            *load_lines(fixture),
            "Rload clk 0 1e9",
            TEST_CURRENT,
            ".control",
            "set numdgt=10",
            "set noaskquit",
            "set num_threads=1",
            "op",
            "let actual_vdd = v(vdd)",
            "print actual_vdd",
            f"ac lin {AC_POINTS} {f1!r} {f2!r}",
            f"wrdata {OUT_NAME} re(v(xin,xout)) im(v(xin,xout))",
            ".endc",
            ".end",
            "",
        ]
    )


def tran_geometry(fixture: Fixture, enabled_s: float = T_EN_FALL, step_divisor: int = TMAX_PER_CYCLE,
                  samples_per_cycle: int = SAMPLES_PER_CYCLE) -> dict:
    """Sample grid of the transient deck, shared by the deck and its reader."""
    if samples_per_cycle < SAMPLES_PER_CYCLE:
        raise ValueError(f"need at least {SAMPLES_PER_CYCLE} exported samples per cycle")
    # ngspice interp emits at most one output sample per accepted step.
    # Larger steps leave the index-based final window outside the waveform.
    if samples_per_cycle > step_divisor:
        raise ValueError("ngspice interp requires the maximum integration step to fit the export interval "
                         "(--step-divisor must be at least --samples-per-cycle)")
    tstep = fixture.t_cycle / samples_per_cycle
    if not math.isfinite(enabled_s) or enabled_s <= SS_CYCLES * fixture.t_cycle or step_divisor < 1:
        raise ValueError("need an enabled interval longer than the fine window and a positive step divisor")
    n_en = math.floor(math.nextafter(enabled_s / tstep, math.inf))
    return {
        "tstep": tstep,
        "tmax": fixture.t_cycle / step_divisor,
        "n_en": n_en,
        "ss": SS_CYCLES * samples_per_cycle,
        "n_blocks": n_en // samples_per_cycle,
    }


def record_end(enabled_s: float) -> float:
    return round(enabled_s + T_STANDBY, 15)


def enable_source(enabled_s: float) -> str:
    return (f"VEN en 0 PWL(0 0 {T_RAMP!r} {{vdd_val}} {enabled_s!r} {{vdd_val}} "
            f"{enabled_s + T_RAMP!r} 0 {record_end(enabled_s)!r} 0)")


def fine_window_lines(first: int, last: int) -> list[str]:
    """Slice the differential crystal voltage, the motional current, CLK_OUT
    and the feed current to samples ``first..last``, select that time window
    as the scale and export the four vectors to ``ss.txt``. The transient
    deck (:func:`tran_deck`) and the noise settling deck
    (:func:`harness.noise.dut_settling_deck`) share this block, and both
    readers unpack the vectors in this order."""
    window = f"[{first},{last}]"
    return [
        f"let vds = vd{window}",
        f"let ims = im{window}",
        f"let clks = v(clk){window}",
        f"let ivs = (-i(vdd)){window}",
        f"let ts = time{window}",
        "setscale ts",
        "wrdata ss.txt vds ims clks ivs",
    ]


def tran_deck(condition: Condition, fixture: Fixture, dut: str, dut_lines: list[str],
              enabled_s: float = T_EN_FALL, step_divisor: int = TMAX_PER_CYCLE,
              samples_per_cycle: int = SAMPLES_PER_CYCLE) -> str:
    """Physical-Q enable transient, standby window and the per-cycle records."""
    g = tran_geometry(fixture, enabled_s, step_divisor, samples_per_cycle)
    end_s = record_end(enabled_s)
    en_half = enabled_s + T_RAMP / 2
    lo, hi = en_half + T_OFF_LO, en_half + T_OFF_HI
    netlist = [
        *header("tran", condition, fixture, dut),
        *model_lines(condition),
        f".param vdd_val={condition.vdd!r}",
        *dut_lines,
        "VDD vdd 0 {vdd_val}",
        enable_source(enabled_s),
        f"X1 vdd 0 xin xout en clk {dut}",
        *crystal_lines(fixture),
        *load_lines(fixture),
        "Rload clk 0 1e9",
        ".options method=trap interp",
        ".control",
        "set numdgt=10",
        "set noaskquit",
        "set num_threads=1",
        "op",
        "let actual_vdd = v(vdd)",
        "print actual_vdd",
        "save v(vdd) v(xin) v(xout) v(clk) i(lm) i(vdd)",
        f"tran {g['tstep']!r} {end_s!r} 0 {g['tmax']!r}",
        "let vd = v(xin,xout)",
        "let im = i(lm)",
        *fine_window_lines(g["n_en"] - g["ss"], g["n_en"]),
        "setscale time",
        "set wr_singlescale",
        "wrdata env.txt vd im v(clk)",
        f"meas tran i_off AVG i(vdd) from={lo!r} to={hi!r}",
        f"meas tran i_off_max MAX i(vdd) from={lo!r} to={hi!r}",
        f"meas tran i_off_min MIN i(vdd) from={lo!r} to={hi!r}",
        f"meas tran clk_off_max MAX v(clk) from={lo!r} to={hi!r}",
        ".endc",
        ".end",
        "",
    ]
    return "\n".join(netlist)


def load_dut(name: str = "pierce_osc_v1", netlist: str | Path | None = None) -> list[str]:
    """The candidate subcircuit as netlist lines (composed into each deck).

    ``netlist`` reads them from another file, taken relative to the repository
    root, that defines the same subcircuit ``name`` (a parasitic extraction).
    The default is the schematic netlist ``design/netlist/<name>.spice``.
    Such a file is refused unless it defines ``.SUBCKT <name>`` with the
    schematic's pins, ``VSS`` among them: the decks instantiate it by position
    with node 0 in the ``VSS`` place."""
    path = DESIGN_DIR / f"{name}.spice" if netlist is None else REPO_ROOT / netlist
    lines = [line.rstrip("\n") for line in path.read_text().splitlines()]
    if netlist is not None:
        pins = [words[2:] for words in (line.lower().split() for line in lines)
                if words[:2] == [".subckt", name.lower()]]
        expected = ["vdd", "vss", "xin", "xout", "en", "clkout"]
        if pins != [expected]:
            raise ValueError(f"{netlist} must define .SUBCKT {name} {' '.join(expected).upper()} exactly once")
    return lines


def tran_timeout(enabled_s: float, step_divisor: int) -> int:
    effort = enabled_s / T_EN_FALL * step_divisor / TMAX_PER_CYCLE
    return max(1800, math.ceil(1800 * effort))


def compose(directory: Path, conditions: list[Condition], fixtures: dict[str, Fixture], dut: str,
            enabled_s: float = T_EN_FALL, step_divisor: int = TMAX_PER_CYCLE,
            samples_per_cycle: int = SAMPLES_PER_CYCLE, netlist: str | None = None) -> list[dict]:
    """Write the AC and transient decks of every condition x fixture; return
    the deck-list units for ``klt_request``."""
    directory.mkdir(parents=True, exist_ok=True)
    dut_lines = load_dut(dut, netlist)
    units = []
    for fixture in fixtures.values():
        for condition in conditions:
            for kind, deck in (
                ("ac", ac_deck(condition, fixture, dut, dut_lines)),
                ("tran", tran_deck(condition, fixture, dut, dut_lines, enabled_s, step_divisor, samples_per_cycle)),
            ):
                unit_id = f"{kind}_{fixture.name}_{condition.id}"
                path = directory / f"{unit_id}.spice"
                path.write_text(deck)
                outputs = [OUT_NAME] if kind == "ac" else ["ss.txt", "env.txt"]
                timing = {"enabled_s": enabled_s, "step_divisor": step_divisor, "samples_per_cycle": samples_per_cycle} if kind == "tran" else {}
                units.append(
                    {**timing, "id": unit_id, "deck": path.name, "outputs": outputs,
                     "timeout_s": tran_timeout(enabled_s, step_divisor) if timing else 1800,
                     "kind": kind, "fixture": fixture.name, "condition": condition.id}
                )
    return units


def compose_esr_control(directory: Path, ac_bundle: Path, dut: str,
                        enabled_s: float = T_EN_FALL, step_divisor: int = TMAX_PER_CYCLE,
                        samples_per_cycle: int = SAMPLES_PER_CYCLE, netlist: str | None = None) -> dict:
    """Plant twice the largest positive R_neg seen over the recorded AC sweeps."""
    metadata = json.loads((ac_bundle / "record.json").read_text())
    candidate_sha = hashlib.sha256(("\n".join(load_dut(dut, netlist)) + "\n").encode()).hexdigest()
    if metadata.get("dut_sha256") != candidate_sha:
        raise ValueError("ESR control AC evidence must come from the same candidate")
    sweeps = []
    for fixture in FIXTURES.values():
        for condition in CONDITIONS:
            path = ac_bundle / f"ac_{fixture.name}_{condition.id}.{OUT_NAME}"
            if path.is_file():
                cols = parse_columns(path.read_text(), ("re", "im"))
                sweeps.append((max(-r for r in cols["re"]), fixture, condition))
    if not sweeps:
        raise ValueError("ESR control needs recorded AC sweeps")
    r_neg, fixture, condition = max(sweeps, key=lambda item: item[0])
    if r_neg <= 0:
        raise ValueError("ESR control needs a positive measured R_neg")
    control = replace(fixture, r_m=2 * r_neg)
    tau = 2 * control.l_m / (control.r_m - r_neg)
    # Ignore the enable/bias feedthrough, then observe ten conservative decay
    # constants computed with the maximum available negative resistance.
    start = 10e-6
    end = start + 10 * tau
    if end >= enabled_s:
        raise ValueError("ESR control needs a longer enabled record")
    deck = tran_deck(condition, control, dut, load_dut(dut, netlist), enabled_s, step_divisor, samples_per_cycle)
    deck = deck.replace(".endc", f"meas tran control_clk_min MIN v(clk) from={start!r} to={end!r}\n"
                        f"meas tran control_clk_max MAX v(clk) from={start!r} to={end!r}\n.endc")
    unit_id = f"control_esr_{fixture.name}_{condition.id}"
    path = directory / f"{unit_id}.spice"
    path.write_text(deck)
    return {"id": unit_id, "deck": path.name, "outputs": ["ss.txt", "env.txt"],
            "timeout_s": tran_timeout(enabled_s, step_divisor),
            "enabled_s": enabled_s, "step_divisor": step_divisor, "samples_per_cycle": samples_per_cycle,
            "kind": "esr_control", "fixture": fixture.name, "condition": condition.id,
            "r_neg_max_ohm": r_neg, "r_m_ohm": control.r_m, "tau_s": tau,
            "start_s": start, "end_s": end, "ac_bundle": ac_bundle.name}


def klt_request(units: list[dict], backend: str = "batch", max_workers: int = 4,
                image_profile: str = "") -> dict:
    """A ``klt sim`` deck-list request: each deck runs verbatim in isolation
    and its stdout/stderr come back with the declared outputs. A batch job
    that outlasts the fleet's default whole-job ceiling names the
    ``image_profile`` whose ceiling it fits."""
    request = {
        "backend": backend,
        "models": {"pdk": "gf180mcuD"},
        "decks": [
            {k: unit[k] for k in ("id", "deck", "outputs", "timeout_s")} for unit in units
        ],
        "options": {"max_workers": max_workers, "timeout_s": 1800},
    }
    if image_profile:
        request["batch"] = {"image_profile": image_profile}
    return request


# ---------------------------------------------------------------------------
# Analysis


def motional_root(freqs: list[float], zs: list[complex], fixture: Fixture) -> tuple[float, complex] | None:
    """First root of ``Im(Z_osc) + w L_m - 1/(w C_m) = 0`` in sweep order."""
    def g(k: int) -> float:
        w = TAU * freqs[k]
        return zs[k].imag + w * fixture.l_m - 1.0 / (w * fixture.c_m)

    if freqs and g(0) == 0:
        return freqs[0], zs[0]
    for k in range(1, len(freqs)):
        if g(k - 1) < 0.0 <= g(k):
            frac = -g(k - 1) / (g(k) - g(k - 1))
            f = freqs[k - 1] + frac * (freqs[k] - freqs[k - 1])
            return f, measure.interpolate(freqs, zs, f)
    return None


def parse_columns(text: str, names: tuple[str, ...]) -> dict[str, list[float]]:
    """``wrdata`` of ``t, y1, t, y2, ...``: the shared scale and each vector."""
    cols: dict[str, list[float]] = {name: [] for name in ("t", *names)}
    for line in text.splitlines():
        if not line.strip():
            continue
        row = list(map(float, line.split()))
        if (len(row) != 2 * len(names) or not all(map(math.isfinite, row))
                or any(scale != row[0] for scale in row[2::2])):
            raise ValueError("invalid wrdata row or mismatched scales")
        if cols["t"] and row[0] <= cols["t"][-1]:
            raise ValueError("wrdata scale must increase")
        cols["t"].append(row[0])
        for name, value in zip(names, row[1::2]):
            cols[name].append(value)
    if not cols["t"]:
        raise ValueError("empty wrdata table")
    return cols


def analyze_ac(text: str, fixture: Fixture) -> dict:
    """A complete fundamental sweep fails MARGIN if its root is absent."""
    try:
        cols = parse_columns(text, ("re", "im"))
    except ValueError as exc:
        return {"status": "error", "message": str(exc)}
    step = AC_SPAN / (AC_POINTS - 1)
    if len(cols["t"]) != AC_POINTS or any(
        not math.isclose(f, fixture.f_s + k * step, rel_tol=0, abs_tol=1e-3)
        for k, f in enumerate(cols["t"])
    ):
        return {"status": "error", "message": "incomplete or unexpected AC frequency grid"}
    zs = [complex(a, b) for a, b in zip(cols["re"], cols["im"])]
    root = motional_root(cols["t"], zs, fixture)
    if root is None:
        return {"status": "no_root", "message": "no motional-plane root in the sweep", "verdict": "fail"}
    f, z = root
    r_neg = measure.neg_resistance(z)
    return {
        "status": "ok",
        "f_root_hz": f,
        "re_zosc_ohm": z.real,
        "r_neg_ohm": r_neg,
        "margin": r_neg / ESR_MAX,
        "verdict": "pass" if r_neg >= LIMITS["margin"] * ESR_MAX else "fail",
    }


_MEAS_RE = re.compile(r"^(\w+)\s*=\s*([-+0-9.eE]+)")


def parse_measures(log: str) -> dict[str, float]:
    found = {}
    for line in log.splitlines():
        match = _MEAS_RE.match(line.strip())
        if match:
            try:
                found[match.group(1)] = float(match.group(2))
            except ValueError:
                continue
    return found


def _peak(t: list[float], y: list[float], i: int, high: bool) -> float:
    """Extreme of the parabola through sample ``i`` and its neighbours: a
    peak lying between two samples is recovered to the grid's curvature
    error rather than lost to it."""
    if not 0 < i < len(y) - 1:
        return y[i]
    h0, h1 = t[i] - t[i - 1], t[i + 1] - t[i]
    if h0 <= 0.0 or h1 <= 0.0:
        return y[i]
    d0 = (y[i] - y[i - 1]) / h0
    d1 = (y[i + 1] - y[i]) / h1
    curvature = (d1 - d0) / (h0 + h1)
    if curvature == 0.0 or (curvature > 0.0) == high:
        return y[i]
    dt = -(h0 + d0 / curvature) / 2.0
    if not -h0 <= dt <= h1:
        return y[i]
    ta = dt + h0
    return y[i - 1] + d0 * ta + curvature * ta * (ta - h0)


def _extreme(t: list[float], y: list[float], k0: int, k1: int, high: bool) -> float:
    seg = y[k0:k1]
    i = k0 + (max(range(len(seg)), key=seg.__getitem__) if high else min(range(len(seg)), key=seg.__getitem__))
    return _peak(t, y, i, high)


def cycle_envelope(t: list[float], vd: list[float], im: list[float]):
    """Yield sample-interpolated swing and RMS for each complete motional cycle."""
    for k, (ta, tb, irms) in enumerate(measure.cycle_rms_windows(t, im)):
        k0, k1 = bisect_left(t, ta), bisect_right(t, tb)
        if k1 - k0 < 8:
            continue
        hi = max(_extreme(t, vd, k0, k1, True), measure.interpolate(t, vd, ta), measure.interpolate(t, vd, tb))
        lo = min(_extreme(t, vd, k0, k1, False), measure.interpolate(t, vd, ta), measure.interpolate(t, vd, tb))
        yield ta, {"k": k, "t_end": tb, "v_max": hi, "v_min": lo,
                   "vpp": hi - lo, "irms_sq": irms ** 2, "irms": irms}


def per_cycle(t: list[float], vd: list[float], im: list[float], ivdd: list[float]) -> list[dict]:
    """Complete motional cycles with swing, RMS and time-averaged feed current."""
    rows = []
    for ta, cycle in cycle_envelope(t, vd, im):
        tb = cycle["t_end"]
        period = tb - ta
        # The zero-crossing extractor has already delimited the cycle.
        # Reuse the same piecewise-linear integration as mean_over_cycles.
        idd = measure._integrate(t, ivdd, ta, tb, False) / period
        rows.append({"t_end": tb, "period": period, "vpp": cycle["vpp"],
                     "irms": cycle["irms"], "idd": idd})
    return rows


def read_enabled_waveform(path: Path, enabled_s: float = T_EN_FALL) -> tuple[list[float], list[float], list[float], list[float]]:
    """Shared-scale samples through EN fall. Older exports omit CLK_OUT."""
    t, vd, im, clk = [], [], [], []
    with path.open() as fh:
        for line in fh:
            time, voltage, current, *clock = map(float, line.split())
            if time > enabled_s:
                break
            if len(clock) > 1 or (t and bool(clk) != bool(clock)):
                raise ValueError("inconsistent CLK_OUT column in enabled waveform")
            t.append(time)
            vd.append(voltage)
            im.append(current)
            clk.extend(clock)
    return t, vd, im, clk


def clock_cycles(t: list[float], clk: list[float], vdd: float,
                 edges: tuple[list[float], list[float]] | None = None) -> list[dict]:
    """Per clock cycle (rising 0.5 VDD crossing to the next): duty, low and
    high levels; a cycle without exactly one falling crossing is flagged."""
    rises, falls = edges if edges is not None else clock_edges(t, clk, vdd)
    rows = []
    for ra, rb in pairwise(rises):
        inner = falls[bisect_right(falls, ra):bisect_left(falls, rb)]
        k0, k1 = bisect_left(t, ra), bisect_right(t, rb)
        if k1 - k0 < 2 or len(inner) != 1:
            rows.append({"t_rise": ra, "period": rb - ra, "duty": None, "low": None, "high": None})
            continue
        seg = clk[k0:k1]
        rows.append(
            {
                "t_rise": ra,
                "period": rb - ra,
                "duty": (inner[0] - ra) / (rb - ra),
                "low": min(seg),
                "high": max(seg),
            }
        )
    return rows


CLOCK_TABLE = "enabled_clock_cycles_retained.txt.gz"
CLOCK_ROW_KEYS = ("k", "t_rise", "period", "duty", "low", "high",
                  "motional_cycle", "rises", "falls")
CLOCK_COLUMNS = ("cycle", "rise_s", "period_s", "duty", "low_v", "high_v",
                 "motional_cycle", "rises_in_cycle", "falls_in_cycle")
CLOCK_STRIDE = 32
CLOCK_TAIL = 1024
CLOCK_RESULT_KEYS = ("status", "first_rise_s", "first_end_s", "hold_end_s", "longest_run_cycles")


def clock_cycle_good(row: dict, vdd: float) -> bool:
    """One rising and one falling clock edge in the cycle's motional cycle,
    duty within limits and levels beyond the limit fractions of VDD."""
    return (row["rises"] == 1 and row["falls"] == 1 and row["duty"] is not None
            and LIMITS["duty"][0] <= row["duty"] <= LIMITS["duty"][1]
            and row["low"] <= LIMITS["level"][0] * vdd and row["high"] >= LIMITS["level"][1] * vdd)


def clock_rows(t: list[float], clk: list[float], im: list[float], vdd: float,
               edges: tuple[list[float], list[float]] | None = None) -> list[dict]:
    """Every complete clock cycle with the timing, levels and motional
    crossing counts the startup gate reads, and whether it qualifies."""
    rises, falls = edges if edges is not None else clock_edges(t, clk, vdd)
    motional = measure.crossings(t, im)
    rows = []
    for k, c in enumerate(clock_cycles(t, clk, vdd, (rises, falls))):
        i = bisect_right(motional, c["t_rise"]) - 1
        counts = [None, None]
        if 0 <= i < len(motional) - 1:
            counts = [bisect_left(edges, motional[i + 1]) - bisect_left(edges, motional[i])
                      for edges in (rises, falls)]
        row = {"k": k, "t_rise": c["t_rise"], "period": c["period"], "duty": c["duty"],
               "low": c["low"], "high": c["high"], "motional_cycle": i,
               "rises": counts[0], "falls": counts[1]}
        row["good"] = clock_cycle_good(row, vdd)
        rows.append(row)
    return rows


def _continues(row: dict, previous: dict) -> bool:
    """``row`` extends the qualifying run of ``previous``: both qualify and
    lie one motional cycle per clock cycle apart."""
    return (row["good"] and previous["good"]
            and row["motional_cycle"] - previous["motional_cycle"] == row["k"] - previous["k"])


def clock_runs(rows: Iterable[dict]) -> Iterator[tuple[dict, int]]:
    """Yield each row with the length of the qualifying run that ends at it.

    The rows may be a retained table. Its omitted cycles are interior to a
    run or to a stretch of non-qualifying cycles, so a run spans a gap when
    the retained rows on both sides qualify and stay one motional cycle per
    clock cycle apart across it."""
    run, previous = 0, None
    for row in rows:
        if not row["good"]:
            run = 0
        elif previous is not None and _continues(row, previous):
            run += row["k"] - previous["k"]
        else:
            if previous is not None and previous["good"] and row["k"] > previous["k"] + 1:
                raise ValueError(f"retained clock cycles {previous['k']} and {row['k']} do not "
                                 "span one run across the omitted cycles")
            run = 1
        previous = row
        yield row, run


def clock_start_from_rows(rows: Iterable[dict]) -> dict:
    """First clock cycle of a 33-cycle qualifying run, timed from EN ramp
    start, from the complete or the retained rows of a unit. The rows have to
    carry every cycle of the first qualifying run."""
    result = {"status": "not_observed", "first_rise_s": None, "first_end_s": None,
              "hold_end_s": None, "longest_run_cycles": 0}
    recent: deque[dict] = deque(maxlen=HOLD_CYCLES + 1)
    for row, run in clock_runs(rows):
        recent.append(row)
        result["longest_run_cycles"] = max(result["longest_run_cycles"], run)
        if run >= HOLD_CYCLES + 1 and result["first_rise_s"] is None:
            first = recent[0]
            if first["k"] != row["k"] - HOLD_CYCLES:
                raise ValueError(f"retained clock cycles omit the start of the first qualifying "
                                 f"run before cycle {row['k']}")
            result.update(status="observed", first_rise_s=first["t_rise"],
                          first_end_s=first["t_rise"] + first["period"],
                          hold_end_s=row["t_rise"] + row["period"])
    return result


def _clock_start_rows(t: list[float], clk: list[float], im: list[float],
                      vdd: float) -> tuple[dict, list[dict]]:
    rows = clock_rows(t, clk, im, vdd) if clk else []
    result = clock_start_from_rows(rows)
    result["observed_until_s"] = t[-1] if clk else None
    if not clk:
        result["status"] = "unmeasured"
    return result, rows


def clock_start(t: list[float], clk: list[float], im: list[float], vdd: float) -> dict:
    """First clock cycle of a 33-cycle qualifying run, timed from EN ramp start."""
    return _clock_start_rows(t, clk, im, vdd)[0]


def retained_clock_rows(rows: list[dict]) -> list[int]:
    """Indices of the cycles a record keeps in its clock table
    (:data:`CLOCK_TABLE`, about 8 % of the bytes of every cycle).

    Every cycle up to the end of the first qualifying run (none when the
    clock never qualifies), the cycles on both sides of each start or break
    of a run, every 32nd cycle and the last 1,024. An omitted cycle is
    interior to a run or to a stretch of non-qualifying cycles, so
    :func:`clock_start_from_rows` reads the same result back from the
    retained rows alone. The records written before the table was thinned
    keep every cycle in ``enabled_clock_cycles.txt.gz``, unchanged."""
    runs = [run for _, run in clock_runs(rows)]
    first_end = next((k for k, run in enumerate(runs) if run == HOLD_CYCLES + 1), None)
    keep = [k % CLOCK_STRIDE == 0 or k >= len(rows) - CLOCK_TAIL
            or (first_end is not None and k <= first_end) for k in range(len(rows))]
    for k, run in enumerate(runs):
        if run == 1 or (k and rows[k - 1]["good"] and not rows[k]["good"]):
            keep[k] = True
            if k:
                keep[k - 1] = True
    return [k for k, yes in enumerate(keep) if yes]


def write_clock_table(path: Path, rows: list[dict], result: dict, vdd: float) -> Path:
    """Write the retained clock cycles, and refuse a table that does not
    read back to the ``clock_start`` result it is kept for."""
    with gzip.open(path, "wt", encoding="ascii") as fh:
        fh.write("# retained clock cycles, not every cycle: every cycle up to the end of the first "
                 "qualifying run, the cycles on both sides of each run start or break, every "
                 f"cycle index divisible by {CLOCK_STRIDE} and the last {CLOCK_TAIL}.\n"
                 "# read back with harness.dut.clock_start_from_rows("
                 "harness.dut.read_clock_table(path, vdd))\n")
        fh.write("# " + " ".join(CLOCK_COLUMNS) + "\n")
        for k in retained_clock_rows(rows):
            fh.write(" ".join(str(rows[k][key]) for key in CLOCK_ROW_KEYS) + "\n")
    replayed = clock_start_from_rows(read_clock_table(path, vdd))
    if replayed != {key: result[key] for key in CLOCK_RESULT_KEYS}:
        raise ValueError("retained clock table does not read back to the clock-start result")
    return path


def _cell(token: str) -> float | None:
    return None if token == "None" else float(token)


def read_clock_table(path: Path, vdd: float) -> list[dict]:
    """Rows of a committed clock table: every cycle of a record written
    before the table was thinned (eight columns, the cycle is the row
    number) or the retained cycles of a later one."""
    rows = []
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="ascii") as fh:
        for line in fh:
            cells = line.split()
            if not cells or cells[0].startswith("#"):
                continue
            if len(cells) == len(CLOCK_ROW_KEYS) - 1:
                cells.insert(0, str(len(rows)))
            if len(cells) != len(CLOCK_ROW_KEYS):
                raise ValueError(f"{path}: not a clock cycle row: {line!r}")
            cycle, rise, period, duty, low, high, motional, rises, falls = cells
            row = {"k": int(cycle), "t_rise": float(rise), "period": float(period),
                   "duty": _cell(duty), "low": _cell(low), "high": _cell(high),
                   "motional_cycle": int(motional),
                   "rises": None if rises == "None" else int(rises),
                   "falls": None if falls == "None" else int(falls)}
            row["good"] = clock_cycle_good(row, vdd)
            rows.append(row)
    return rows


def _mean(values: list[float]) -> float:
    return math.fsum(values) / len(values)


def _std(values: list[float]) -> float:
    m = _mean(values)
    return math.sqrt(max(0.0, math.fsum((v - m) ** 2 for v in values) / max(1, len(values) - 1)))


def reference_interval(values: list[float], *, reference: tuple[float, float] | None = None,
                       geometric_tail: bool = False, nonnegative: bool = True) -> dict:
    """Report the final-window value and a diagnostic remaining-drift estimate.

    A geometric extrapolation can bound a known single-mode tail, but similar
    adjacent windows alone cannot establish that all future changes decay
    geometrically. The caller must justify that assumption independently, or
    supply a separately justified steady-state interval.
    """
    values = values[-4 * SUB_CYCLES:]
    if len(values) < 4 * SUB_CYCLES - 16:
        raise ValueError("reference interval needs four whole sub-windows")
    if any(not math.isfinite(value) or (nonnegative and value < 0) for value in values):
        raise ValueError("invalid per-cycle reference samples")
    n = len(values) // 4
    values = values[-4 * n:]
    m = [_mean(values[i * n:(i + 1) * n]) for i in range(4)]
    value = _mean(values[-WINDOW_CYCLES:])
    d2, d3 = m[2] - m[1], m[3] - m[2]
    ripple = _std(values[3 * n:])
    resolved = d2 * d3 > 0.0 and abs(d3) < 0.99 * abs(d2)
    if resolved:
        q = abs(d3) / abs(d2)
        drift = abs(d3) * q / (1.0 - q)
    else:
        drift = 2.0 * max(abs(d2), abs(d3))
    half = drift + 3.0 * ripple
    lo, hi = m[3] - half, m[3] + half
    bounded = (geometric_tail and resolved and half <= LIMITS["settle_band"] * abs(m[3])
               and (not nonnegative or lo > 0.0))
    if nonnegative:
        lo = max(0.0, lo)
    if reference is not None:
        lo, hi = reference
        if not (math.isfinite(lo) and math.isfinite(hi) and lo <= hi
                and (not nonnegative or lo >= 0.0)):
            raise ValueError("invalid steady-state reference interval")
        bounded = True
    return {
        "value": value,
        "lo": lo,
        "hi": hi,
        "half_width": (hi - lo) / 2,
        "bounded": bounded,
        "source": "supplied" if reference is not None else "geometric tail" if bounded else "window estimate",
        "drift_bound": drift,
        "ripple_std": ripple,
        "d2": d2,
        "d3": d3,
        "window_means": m,
    }


def stability(cycles: list[dict], clocks: list[dict] | None = None) -> dict:
    """Adjacent-window check: the mean per-cycle swing, RMS current and period
    of the last two ``WINDOW_CYCLES`` cycles against the spec's limits."""
    cycles = cycles[-2 * WINDOW_CYCLES:]
    if len(cycles) < 2 * WINDOW_CYCLES - 16:
        raise ValueError("stability needs two whole windows")
    w = len(cycles) // 2
    a, b = cycles[-2 * w:-w], cycles[-w:]
    out = {}
    for key in ("vpp", "irms"):
        ma, mb = _mean([c[key] for c in a]), _mean([c[key] for c in b])
        out[key] = {"w1": ma, "w2": mb, "rel_change": (mb - ma) / ma if ma else math.inf}
    clock_cycles = cycles if clocks is None else clocks[-2 * WINDOW_CYCLES:]
    cw = len(clock_cycles) // 2
    pa = _mean([c["period"] for c in clock_cycles[-2 * cw:-cw]]) if cw else None
    pb = _mean([c["period"] for c in clock_cycles[-cw:]]) if cw else None
    change = (pb - pa) / pa * 1e6 if pa and pb is not None else None
    out["period"] = {"w1": pa, "w2": pb, "change_ppm": change}
    out["clock_window_cycles"] = cw
    out["window_cycles"] = w
    out["ok"] = (
        w == WINDOW_CYCLES and cw == WINDOW_CYCLES
        and abs(out["vpp"]["rel_change"]) <= LIMITS["stability"]
        and abs(out["irms"]["rel_change"]) <= LIMITS["stability"]
        and change is not None and abs(change) <= LIMITS["period_ppm"]
    )
    return out


def first_hold(envelope: list[dict], key: str, threshold: float, hold: int = HOLD_CYCLES) -> float | None:
    """End time of the first cycle whose ``key`` reaches ``threshold`` and
    stays there for the next ``hold`` cycles; None when the record cannot
    show it."""
    n = len(envelope)
    for k in range(n):
        if envelope[k][key] < threshold:
            continue
        if k + hold >= n:
            return None
        if all(envelope[j][key] >= threshold for j in range(k + 1, k + hold + 1)):
            return envelope[k]["t_end"]
    return None


def first_settle(envelope: list[dict], key: str, lo: float, hi: float) -> float | None:
    """End time of the first cycle from which ``key`` stays inside
    ``[lo, hi]`` for the observed suffix; None when no cycle does."""
    n = len(envelope)
    last_bad = max((k for k in range(n) if not lo <= envelope[k][key] <= hi), default=-1)
    return None if last_bad == n - 1 else envelope[last_bad + 1]["t_end"]


def trap_rule_bias_ppm(f_measured: float, fixture: Fixture, step_divisor: int = TMAX_PER_CYCLE) -> float:
    """Frequency bias of the trapezoidal rule at the deck's step: the true
    resonance ``w`` over the discrete-time one ``(2/h) atan(w h/2)``, in ppm
    of the measured value (positive: the transient period reads low)."""
    h = fixture.t_cycle / step_divisor
    w_d = TAU * f_measured
    w = (2.0 / h) * math.tan(w_d * h / 2.0)
    return (w / w_d - 1.0) * 1e6


def _fmt_mean(cycles: list[dict], key: str) -> str:
    return f"{_mean([c[key] for c in cycles]):.3e}" if cycles else "n/a"


def ceiling_verdict(lo: float, hi: float, limit: float, bounded: bool) -> str:
    """Ceiling on an interval: pass when the upper bound is at or below the
    limit, fail when the lower bound exceeds it, else incomplete."""
    if not bounded or not (math.isfinite(lo) and math.isfinite(hi) and lo <= hi):
        return "incomplete"
    if hi <= limit:
        return "pass"
    return "fail" if lo > limit else "incomplete"


def motional_window(cycles: list[dict]) -> dict:
    """Observations over the final complete cycles, independent of settling."""
    w = cycles[-WINDOW_CYCLES:]
    elapsed = math.fsum(c["period"] for c in w)
    irms = math.sqrt(math.fsum(c["irms"] ** 2 * c["period"] for c in w) / elapsed)
    idd = math.fsum(c["idd"] * c["period"] for c in w) / elapsed
    return {"cycles": len(w), "vpp_v": _mean([c["vpp"] for c in w]),
            "irms_a": irms, "i_act_a": idd}


def current_results(cycles: list[dict], fixture: Fixture, nominal: bool, stable: bool,
                    references: dict[str, tuple[float, float]] | None = None) -> tuple[dict, dict, dict]:
    """Use the same interval extractor and ceiling checks for DUTs and controls."""
    references = references or {}
    ref_i = reference_interval([c["irms"] for c in cycles], reference=references.get("irms"))
    ref_q = reference_interval([c["idd"] for c in cycles], reference=references.get("idd"),
                               nonnegative=False)
    window = motional_window(cycles)
    irms, idd = window["irms_a"], window["i_act_a"]
    ref_i["value"], ref_q["value"] = irms, idd
    p_lo = measure.drive_power(max(0.0, ref_i["lo"]), fixture.r_m)
    p_hi = measure.drive_power(ref_i["hi"], fixture.r_m)
    limit = LIMITS["i_act_nom"] if nominal and fixture.name == "N" else LIMITS["i_act_other"]
    drive = {"lo_w": p_lo, "hi_w": p_hi, "value_w": measure.drive_power(irms, fixture.r_m),
             "bounded": ref_i["bounded"],
             "verdict": ceiling_verdict(p_lo, p_hi, LIMITS["p_xtal"], stable and ref_i["bounded"])}
    active = {"mean_a": idd, "lo_a": ref_q["lo"], "hi_a": ref_q["hi"], "limit_a": limit,
              "bounded": ref_q["bounded"],
              "verdict": ceiling_verdict(ref_q["lo"], ref_q["hi"], limit, stable and ref_q["bounded"])}
    return {"irms": ref_i, "idd": ref_q}, drive, active


def standby_result(meas: dict, vdd: float, settled: bool) -> dict:
    """Grade the measured whole-macro standby feed and clock clamp."""
    i_off = -meas["i_off"]
    i_off_max = max(-meas.get("i_off_min", 0.0), meas.get("i_off_max", 0.0))
    clk_off = meas.get("clk_off_max")
    verdict = "incomplete"
    if settled and clk_off is not None:
        verdict = "pass" if i_off <= LIMITS["i_off"] and clk_off <= LIMITS["clk_off"] * vdd else "fail"
    return {"mean_a": i_off, "max_a": i_off_max, "clk_max_v": clk_off, "verdict": verdict}


def startup_result(envelope: list[dict], ref: dict, fixture: Fixture, stable: bool) -> dict:
    deadline = LIMITS["t90"] if fixture.name == "N" else LIMITS["settle"]
    result = {"verdict": "incomplete", "deadline_s": deadline,
              "at_0p9_hi_s": None, "at_0p9_lo_s": None}
    if not (stable and ref["bounded"] and ref["lo"] > 0 and envelope):
        return result
    hi, lo = 0.9 * ref["hi"], 0.9 * ref["lo"]
    t_hi = first_hold(envelope, "vpp", hi)
    t_lo = first_hold(envelope, "vpp", lo)
    # All cycles ending by the deadline must have their 32-cycle hold observable.
    last_candidate = bisect_right([e["t_end"] for e in envelope], deadline) - 1
    covered = last_candidate >= 0 and last_candidate + HOLD_CYCLES < len(envelope)
    if t_hi is not None and t_hi <= deadline:
        verdict = "pass"
    elif covered and (t_lo is None or t_lo > deadline):
        verdict = "fail"
    else:
        verdict = "incomplete"
    return {**result, "verdict": verdict, "at_0p9_hi_s": t_hi, "at_0p9_lo_s": t_lo,
            "threshold_hi_v": hi, "threshold_lo_v": lo}


def compatible_settling_reference(envelope: list[dict]) -> dict | None:
    """References for which every measured sample since the 10 ms deadline
    is in band. A reversed interval means no such reference exists.
    """
    deadline = LIMITS["settle"]
    if not envelope or envelope[-1]["t_end"] < deadline:
        return None
    start = bisect_right([row["t_end"] for row in envelope], deadline) - 1
    if start < 0:
        return None
    suffix = envelope[start:]
    band = LIMITS["settle_band"]
    bounds = {"first_end_s": suffix[0]["t_end"], "last_end_s": suffix[-1]["t_end"], "cycles": len(suffix)}
    for key, exponent in (("vpp", 1), ("irms_sq", 0.5)):
        samples = [row[key] ** exponent for row in suffix]
        bounds["vpp_v" if key == "vpp" else "irms_a"] = [max(samples) / (1 + band), min(samples) / (1 - band)]
    return bounds


def settling_result(envelope: list[dict], ref_v: dict, ref_i: dict, stable: bool,
                    *, tail_bounded: bool = False) -> dict:
    """Intersect the acceptable sample bands for every admissible reference.

    A compatible suffix alone is insufficient for a pass: the unobserved tail
    must also stay in band. A miss can be proved by disjoint suffix/reference
    intervals at the deadline.
    """
    result = {"verdict": "incomplete", "t_s": None}
    if not (stable and envelope and ref_v["bounded"] and ref_i["bounded"]
            and ref_v["lo"] > 0.0 and ref_i["lo"] > 0.0):
        return result
    band = LIMITS["settle_band"]
    times = []
    compatible = compatible_settling_reference(envelope)
    for key, ref, exponent in (("vpp", ref_v, 1), ("irms_sq", ref_i, 2)):
        lo, hi = ref["lo"], ref["hi"]
        # For every R in [L,U], (1-band)*R <= sample <= (1+band)*R.
        times.append(first_settle(envelope, key, ((1 - band) * hi) ** exponent,
                                  ((1 + band) * lo) ** exponent))
        if compatible is not None:
            compatible_lo, compatible_hi = compatible["vpp_v" if key == "vpp" else "irms_a"]
            if max(lo, compatible_lo) > min(hi, compatible_hi):
                return {**result, "verdict": "fail"}
    if tail_bounded and all(t is not None for t in times):
        t_settle = max(times)
        if t_settle <= LIMITS["settle"]:
            return {"verdict": "pass", "t_s": t_settle}
    return result


def observed_envelope(envelope: list[dict], window: dict) -> dict:
    """Finite-record startup and drift diagnostics relative to the last window.

    These observations can falsify a proposed reference but cannot bound
    how the oscillator would evolve under continued enable.
    """
    ends = [row["t_end"] for row in envelope]
    checkpoints = []
    targets = (1e-3, 2e-3, 2.4e-3, 3.2e-3, 5e-3, 10e-3)
    for target in [t for t in targets if t < ends[-1]] + [ends[-1]]:
        end = bisect_right(ends, target)
        if end < WINDOW_CYCLES:
            continue
        rows = envelope[end - WINDOW_CYCLES:end]
        checkpoints.append({"first_end_s": rows[0]["t_end"], "last_end_s": rows[-1]["t_end"],
                            "cycles": len(rows), "mean_vpp_v": _mean([r["vpp"] for r in rows]),
                            "mean_irms_a": _mean([math.sqrt(r["irms_sq"]) for r in rows])})
    band = LIMITS["settle_band"]
    vpp, irms = window["vpp_v"], window["irms_a"]
    times = (first_settle(envelope, "vpp", (1 - band) * vpp, (1 + band) * vpp),
             first_settle(envelope, "irms_sq", ((1 - band) * irms) ** 2, ((1 + band) * irms) ** 2))
    return {"checkpoints": checkpoints, "compatible_since_deadline": compatible_settling_reference(envelope),
            "reference_source": "observed final motional window only",
            "t90_s": first_hold(envelope, "vpp", 0.9 * vpp),
            "in_band_observed_suffix_s": max(times) if None not in times else None}


@dataclass
class FineWindow:
    cycles: list[dict]
    clocks: list[dict]
    edges: tuple[list[float], list[float]]
    times: list[float]
    supply_current: list[float]

    @classmethod
    def from_text(cls, text: str, vdd: float) -> FineWindow:
        cols = parse_columns(text, ("vd", "im", "clk", "idd"))
        cycles = per_cycle(cols["t"], cols["vd"], cols["im"], cols["idd"])
        edges = clock_edges(cols["t"], cols["clk"], vdd)
        return cls(cycles, clock_cycles(cols["t"], cols["clk"], vdd, edges), edges, cols["t"], cols["idd"])


def current_export_phases(fine: FineWindow, samples_per_cycle: int) -> dict | None:
    """Decimate a dense export at every phase onto the original T/40 grid.
    Integrate the same 256 complete motional cycles at every phase.
    """
    stride, remainder = divmod(samples_per_cycle, SAMPLES_PER_CYCLE)
    if stride < 2 or remainder or len(fine.times) < stride:
        return None
    t, idd = fine.times, fine.supply_current
    common = [c for c in fine.cycles if t[stride - 1] <= c["t_end"] - c["period"]
              and c["t_end"] <= t[-stride]][-WINDOW_CYCLES:]
    if len(common) < WINDOW_CYCLES:
        return None
    start = common[0]["t_end"] - common[0]["period"]
    end = common[-1]["t_end"]
    def average(times, current):
        return measure._integrate(times, current, start, end, False) / (end - start)
    return {"start_s": start, "end_s": end, "cycles": len(common), "dense_mean_a": average(t, idd),
            "t_over_40_mean_a_by_phase": [average(t[k::stride], idd[k::stride]) for k in range(stride)]}


def clock_frequency(fine: FineWindow, fixture: Fixture, step_divisor: int) -> dict:
    """256-period estimate and its endpoint sampling uncertainty at 0.5 VDD.

    Provided the resolved crossings are genuine, each endpoint is inside
    its two exported samples. This interval accounts only for locating the
    edges on the export grid, independent of simulator time-discretization.
    """
    rises = fine.edges[0]
    result = {"detail": f"fixed-step trapezoidal estimate at T/{step_divisor}; adaptive steps can be smaller",
              "periods_used": 0, "f_out_hz": None, "pull_ppm": None,
              "sample_pull_interval_ppm": None, "trap_bias_ppm": None, "verdict": "incomplete"}
    if len(rises) <= WINDOW_CYCLES:
        return result
    first, last = rises[-WINDOW_CYCLES - 1], rises[-1]
    t = fine.times
    a, b = bisect_left(t, first), bisect_left(t, last)
    f = WINDOW_CYCLES / (last - first)
    bounds = [WINDOW_CYCLES / dt for dt in (t[b] - t[max(0, a - 1)], t[max(0, b - 1)] - t[a])]
    result.update(periods_used=WINDOW_CYCLES, f_out_hz=f, pull_ppm=(f / F_MARK - 1) * 1e6,
                  sample_pull_interval_ppm=[(bound / F_MARK - 1) * 1e6 for bound in bounds],
                  trap_bias_ppm=trap_rule_bias_ppm(f, fixture, step_divisor))
    return result


def analyze_tran(log: str, ss_text: str | FineWindow, fixture: Fixture, vdd: float, nominal: bool,
                 *, envelope: list[dict], references: dict[str, tuple[float, float]] | None = None,
                 tail_bounded: bool = False, enabled_s: float = T_EN_FALL,
                 step_divisor: int = TMAX_PER_CYCLE) -> dict:
    """Everything the transient record shows, with its verdicts."""
    meas = parse_measures(log)
    out: dict = {"envelope_cycles": len(envelope)}
    if "i_off" not in meas:
        out["status"] = "error"
        out["message"] = "no standby measurement in the log"
        return out
    out["i_off"] = standby_result(meas, vdd, settled=False)
    try:
        fine = ss_text if isinstance(ss_text, FineWindow) else FineWindow.from_text(ss_text, vdd)
    except ValueError as exc:
        out["status"] = "error"
        out["message"] = f"steady-state record unreadable: {exc}"
        return out
    cycles, clocks = fine.cycles, fine.clocks
    rises, falls = fine.edges
    out["record_s"] = record_end(enabled_s)
    out["envelope_vpp_last"] = envelope[-1]["v_max"] - envelope[-1]["v_min"] if envelope else None
    if cycles:
        out["motional_window"] = motional_window(cycles)
    sustained = (
        len(cycles) >= 2 * WINDOW_CYCLES - 8
        and 0.9 * fixture.t_cycle < _mean([c["period"] for c in cycles]) < 1.1 * fixture.t_cycle
        and _mean([c["vpp"] for c in cycles]) > 1e-3
    )
    if not sustained:
        out["status"] = "no_oscillation"
        out["message"] = (
            f"{len(cycles)} motional cycles in the last {SS_CYCLES}-cycle window, "
            f"mean period {_fmt_mean(cycles, 'period')}, mean swing {_fmt_mean(cycles, 'vpp')}"
        )
        out["t90"] = {"verdict": "incomplete",
                      "deadline_s": LIMITS["t90"] if fixture.name == "N" else LIMITS["settle"],
                      "detail": "no sustained oscillation or steady-state reference within the enabled record"}
        return out
    out["status"] = "ok"
    if envelope:
        out["observed_envelope"] = observed_envelope(envelope, out["motional_window"])
    references = references or {}
    ref_v = reference_interval([c["vpp"] for c in cycles], reference=references.get("vpp"))
    # Each motional cycle must contain one rising and one falling output edge.
    one_to_one = all(
        bisect_left(edges, c["t_end"]) - bisect_left(edges, c["t_end"] - c["period"]) == 1
        for c in cycles[-2 * WINDOW_CYCLES:] for edges in (rises, falls)
    )
    stab = stability(cycles, clocks)
    stab["one_to_one"] = one_to_one
    stab["ok"] = stab["ok"] and one_to_one
    refs, drive, active = current_results(cycles, fixture, nominal, stab["ok"], references)
    ref_i = refs["irms"]
    w = clocks[-WINDOW_CYCLES:]
    duties = [c["duty"] for c in w if c["duty"] is not None]
    startup = startup_result(envelope, ref_v, fixture, stab["ok"])
    settle = settling_result(envelope, ref_v, ref_i, stab["ok"], tail_bounded=tail_bounded)
    out["i_off"] = standby_result(meas, vdd, settled=settle["verdict"] == "pass")
    duty_lo, duty_hi = LIMITS["duty"]
    lev_lo, lev_hi = LIMITS["level"]
    lows = [c["low"] for c in w if c["low"] is not None]
    highs = [c["high"] for c in w if c["high"] is not None]
    bad_cycles = sum(1 for c in w if c["duty"] is None)
    out.update(
        {
            "reference": {"vpp": ref_v, **refs},
            "stability": stab,
            "freq": clock_frequency(fine, fixture, step_divisor),
            "p_xtal": drive,
            "t90": startup,
            "settle": settle,
            "duty": {"mean": _mean(duties) if duties else None,
                     "min": min(duties) if duties else None, "max": max(duties) if duties else None,
                     "cycles_without_crossing": bad_cycles, "one_to_one": one_to_one,
                     "verdict": "pass" if (duties and bad_cycles == 0 and duty_lo <= _mean(duties) <= duty_hi
                                           and duty_lo <= min(duties) and max(duties) <= duty_hi
                                           and one_to_one) else "fail"},
            "level": {"low_max_v": max(lows) if lows else None, "high_min_v": min(highs) if highs else None,
                      "verdict": "pass" if (lows and highs and max(lows) <= lev_lo * vdd
                                            and min(highs) >= lev_hi * vdd and one_to_one) else "fail"},
            "i_act": active,
        }
    )
    if not (stab["ok"] and ref_v["bounded"] and ref_i["bounded"]):
        for key in ("duty", "level"):
            out[key]["verdict"] = "incomplete"
    return out


def esr_control_result(unit: dict, t: list[float], im: list[float], meas: dict, vdd: float) -> dict:
    """Require decay to the seed/noise scale and no clock crossings for 10 tau."""
    start, end = unit["start_s"], unit["end_s"]
    lo, hi = meas.get("control_clk_min"), meas.get("control_clk_max")
    result = {"early_rms_a": None, "late_rms_a": None, "clock_min_v": lo, "clock_max_v": hi,
              "verdict": "incomplete"}
    if lo is None or hi is None or not t or t[0] > start or t[-1] < end:
        return result
    duration = 32 / F_MARK
    # Measure over fixed time windows because a decayed seed may no longer
    # have complete zero-crossing cycles.
    initial = math.sqrt(measure._integrate(t, im, start, start + duration, True) / duration)
    final = math.sqrt(measure._integrate(t, im, end - duration, end, True) / duration)
    no_clock = hi < 0.5 * vdd or lo > 0.5 * vdd
    # Ten e-folds should suppress even the enable-induced seed to the noise
    # scale; allow a factor of two for the finite 32-cycle sampling windows.
    decay = final <= max(I_SEED, 2 * initial * math.exp(-10)) and final < initial
    return {**result, "early_rms_a": initial, "late_rms_a": final,
            "observed_s": end - start, "verdict": "pass" if decay and no_clock else "fail"}


def planted_current_controls() -> dict:
    """Run the spec's exact and slow-drift currents through the DUT extractors."""
    n, h = FIXTURES["N"], FIXTURES["H"]
    def cycles(irms: float, idd: float) -> list[dict]:
        return [{"irms": irms, "idd": idd, "vpp": 1.0, "period": n.t_cycle}
                for _ in range(2 * WINDOW_CYCLES)]

    results = {}
    # Exercise the actual waveform RMS extractor as well as exact RMS readings.
    ts = [k * n.t_cycle / 400 for k in range(1201)]
    sine = [math.sqrt(2) * 2e-3 * math.sin(TAU * t / n.t_cycle) for t in ts]
    sine_rms = measure.rms_over_cycles(ts, sine, t_start=ts[0], t_end=ts[-1])
    for name, fixture, irms, idd in (
        ("profile_N", n, 2e-3, 100e-6),
        ("profile_H", h, 1.4e-3, 100e-6),
        ("drive_240uW", h, sine_rms, 100e-6),
        ("active_N", n, 1e-3, 650e-6),
        ("active_H", h, 1e-3, 1.3e-3),
    ):
        data = cycles(irms, idd)
        _, drive, active = current_results(data, fixture, True, stability(data)["ok"],
                                          {"irms": (2e-3, 2e-3) if name == "drive_240uW" else (irms, irms),
                                           "idd": (idd, idd)})
        results[name] = {"drive": drive, "active": active}
    # A(t) is known for every cycle; only the final 512 are needed by these
    # extractors, and evaluation starts at the same index as the full 10 ms trace.
    count = round(0.010 / n.t_cycle)
    rms_inf = math.sqrt(101e-6 / n.r_m)
    slow = []
    for k in range(count - 2 * WINDOW_CYCLES, count):
        t_ms = (k + 1) * n.t_cycle * 1e3
        amp = (1 - math.exp(-t_ms / 0.1)) * (1 - 0.01 * math.exp(-t_ms / 20))
        slow.append({"vpp": amp, "irms": rms_inf * amp, "idd": 603e-6 * amp,
                     "period": n.t_cycle})
    stable = stability(slow)["ok"]
    for name, refs in (
        ("slow_drift_windows", None),
        ("slow_drift_exact", {"irms": (rms_inf, rms_inf), "idd": (603e-6, 603e-6)}),
        ("slow_drift_spanning", {"irms": (math.sqrt(99e-6 / n.r_m), math.sqrt(102e-6 / n.r_m)),
                                 "idd": (599e-6, 604e-6)}),
    ):
        _, drive, active = current_results(slow, n, True, stable, refs)
        results[name] = {"stability_ok": stable, "drive": drive, "active": active}
    results["standby_leakage"] = standby_result({"i_off": -2e-6, "i_off_min": -2e-6,
                                                   "i_off_max": -2e-6, "clk_off_max": 0}, 3.3, settled=True)
    return results


# ---------------------------------------------------------------------------
# Evidence record


ROWS = ("margin", "freq", "p_xtal", "t90", "settle", "duty", "level", "i_act", "i_off")


def point_summary(ac: dict, tran: dict, fixture: Fixture, condition: Condition) -> dict:
    """One flat, JSON-safe record per condition x fixture."""
    ref = tran.get("reference", {})
    window = tran.get("motional_window", {})
    ac_verdict = ac.get("verdict", "error")
    tran_default = "error" if not tran or tran.get("status") == "error" else "incomplete"
    return {
        "fixture": fixture.name,
        "condition": condition.as_dict(),
        "ac": ac,
        "tran_status": tran.get("status"),
        "tran_message": tran.get("message", ""),
        "r_neg_ohm": ac.get("r_neg_ohm"),
        "margin": ac.get("margin"),
        "f_root_hz": ac.get("f_root_hz"),
        "f_out_hz": tran.get("freq", {}).get("f_out_hz"),
        "pull_ppm": tran.get("pull_ppm", tran.get("freq", {}).get("pull_ppm")),
        "pull_ac_ppm": (ac["f_root_hz"] / F_MARK - 1.0) * 1e6 if ac.get("f_root_hz") else None,
        "trap_bias_ppm": tran.get("freq", {}).get("trap_bias_ppm"),
        "vpp_v": window.get("vpp_v"),
        "vpp_interval_v": [ref.get("vpp", {}).get("lo"), ref.get("vpp", {}).get("hi")],
        "irms_a": window.get("irms_a"),
        "motional_window_cycles": window.get("cycles"),
        "clock_start": tran.get("clock_start"),
        "observed_envelope": tran.get("observed_envelope"),
        "p_xtal_uw": measure.drive_power(window["irms_a"], fixture.r_m) * 1e6 if window else None,
        "p_xtal_interval_uw": ([tran["p_xtal"]["lo_w"] * 1e6, tran["p_xtal"]["hi_w"] * 1e6]
                               if tran.get("p_xtal") else None),
        "t90_s": tran.get("t90", {}).get("at_0p9_hi_s"),
        "settle_s": tran.get("settle", {}).get("t_s"),
        "duty": tran.get("duty", {}).get("mean"),
        "duty_range": [tran.get("duty", {}).get("min"), tran.get("duty", {}).get("max")],
        "clk_low_max_v": tran.get("level", {}).get("low_max_v"),
        "clk_high_min_v": tran.get("level", {}).get("high_min_v"),
        "i_act_uA": window["i_act_a"] * 1e6 if window else None,
        "i_off_uA": tran.get("i_off", {}).get("mean_a", float("nan")) * 1e6 if tran.get("i_off") else None,
        "clk_off_max_v": tran.get("i_off", {}).get("clk_max_v"),
        "stability_ok": tran.get("stability", {}).get("ok"),
        "stability": tran.get("stability"),
        "verdicts": {
            "margin": ac_verdict,
            "freq": tran.get("freq", {}).get("verdict", tran_default),
            "p_xtal": tran.get("p_xtal", {}).get("verdict", tran_default),
            "t90": tran.get("t90", {}).get("verdict", tran_default),
            "settle": tran.get("settle", {}).get("verdict", tran_default),
            "duty": tran.get("duty", {}).get("verdict", tran_default),
            "level": tran.get("level", {}).get("verdict", tran_default),
            "i_act": tran.get("i_act", {}).get("verdict", tran_default),
            "i_off": tran.get("i_off", {}).get("verdict", tran_default),
        },
    }


def _fmt(value, spec=".3f", scale=1.0, unit=""):
    if value is None or value != value:
        return "n/a"
    return f"{value * scale:{spec}}{unit}"


#: The backends ``klt sim`` implements (its ``SUPPORTED_BACKENDS``).
KLT_BACKENDS = ("local", "local-parallel", "remote", "batch")
#: What can name the backend a run is recorded on, in order of precedence.
BACKEND_NAMED_BY = {
    "report": "the execution report",
    "argument": "`--backend` given to `analyze`",
    "request": "the `backend` field of the archived request",
}


def supported_backend(value: object, named_by: str = "the record") -> str:
    """``value`` if it is one of ``KLT_BACKENDS``, else ``ValueError``.

    A record prints its backend inside a shell command that readers are told
    to run. Any other text could carry further arguments into that command,
    so it never reaches a record."""
    if not isinstance(value, str) or value not in KLT_BACKENDS:
        raise ValueError(f"{named_by} names an unsupported backend {value!r}; "
                         f"klt sim implements {', '.join(KLT_BACKENDS)}")
    return value


def recorded_backend(report: dict, argument: str | None, request: bytes | None) -> tuple[str, str]:
    """The backend a run is recorded on and what named it, a key of
    ``BACKEND_NAMED_BY``.

    The execution report is KLT's own account of the run, so its ``backend``
    field decides, also against a request that names another backend:
    ``klt sim --backend`` overrides the request's field. For a report that
    names none, ``analyze --backend`` states where the run went. Failing
    that, the archived request's ``backend`` field is used, which is what
    ``klt sim`` resolves when it is given no flag. No default stands in for
    a run that none of the three identifies, and the first one that names a
    backend must name a supported one."""
    requested = None
    if request is not None:
        try:
            parsed = json.loads(request)
        except ValueError:
            parsed = None
        requested = parsed.get("backend") if isinstance(parsed, dict) else None
    for source, value in (("report", report.get("backend")), ("argument", argument), ("request", requested)):
        if value is not None:
            return supported_backend(value, BACKEND_NAMED_BY[source]), source
    raise ValueError("neither the execution report nor an archived request names the backend the run used; "
                     "pass --backend")


def replay_lines(record_id: str, backend: str) -> list[str]:
    """The record's instructions for rerunning its archived bundle.

    ``klt sim`` resolves ``--backend`` ahead of the request's own ``backend``
    field, so the command names the backend the record ran on. No other flag
    selects what runs: the deck list and the backend's settings, such as a
    batch image profile, stay those of the archived request. A batch submit
    waits out a fleet capacity refusal instead of failing on it. A record
    that ran off-host offers the local worker pool only as a labelled
    departure, never as the command. Only a supported backend name is
    printed."""
    backend = supported_backend(backend)
    local = backend in ("local", "local-parallel")
    flags = f"--backend {backend}" + (" --wait-for-capacity 600" if backend == "batch" else "")
    lines = [
        *(["- Rerun the archived decks from `sim/` with `PDK_ROOT` set to the pinned installation."] if local else
          [f"- Rerun the archived decks from `sim/` on the recorded backend, `{backend}`. The archived request",
           "  supplies the deck list and the backend's settings."]),
        f"  Set `bundle=dut-feasibility/corners/{record_id}`, then run",
        f'  `klt sim "$bundle/request.json" {flags} -o "$out" --report-out "$out.json"`',
        '  and `python3 -m harness.dut analyze "$out" --decks "$bundle" --report "$out.json"`',
        "  with a fresh scratch output path in `out`.",
    ]
    if not local:
        lines += [
            f"- Departure from the recorded backend: where `{backend}` is unavailable, pass `--backend local-parallel`",
            f"  in place of `{flags}` and set `PDK_ROOT` to the pinned installation.",
            "  Every deck of the request then runs on the host that issues the command, and `analyze` records",
            "  `local-parallel` as the backend.",
        ]
    return lines


def netlist_source_lines(record: dict) -> list[str]:
    """What a run of a netlist other than the schematic export states about
    its DUT and its coverage."""
    return [
        "## Netlist under test and scope",
        "",
        f"- DUT netlist: `{record['dut_netlist']}`, sha256 `{record['dut_sha256']}`. It replaces",
        f"  `design/netlist/{record['dut']}.spice` in the same decks. `VSS` is on node 0.",
        *([f"- Layout: `{record['gds']}`, sha256 `{record['gds_sha256']}`."] if record.get("gds") else []),
        "- **Not covered:** MIM capacitor corners, device mismatch and noise.",
        "- **No specification row is claimed.** The verdict columns are the harness's comparison",
        "  with the proposed limits and do not sign off any row.",
        "",
    ]


def render_markdown(record: dict) -> str:
    points = record["points"]
    timings = record.get("transient_settings", [{"enabled_s": T_EN_FALL, "step_divisor": TMAX_PER_CYCLE}])
    lines = [
        f"# DUT feasibility sweep -- {record['title']}",
        "",
        f"Record id: `{record['record_id']}`  ",
        f"Date (UTC): {record['date']}  ",
        f"Candidate: `{record['dut']}` at {record['dut_sha256']} (sha256 of the netlist)  ",
        f"PDK: gf180mcuD, {record['pdk_version']}  ",
        f"Simulator: ngspice {record['ngspice_version']}  ",
        f"Git: {record['git']['commit']} ({'dirty' if record['git']['dirty'] else 'clean'})  ",
        f"Backend: {record['backend']}",
        "",
        "Append-only evidence. Measured values are compared with the proposed limits of",
        "spec/target-spec.md at draft e51a57f (operator ruling r45-d06); nothing was relaxed.",
        "A verdict is `pass`, `fail`, `incomplete` (the record cannot decide the row), or `error` (simulation or collection failure).",
        "",
        "## Method",
        "",
        "- **MARGIN** (AC): at the enabled bias with only the series motional branch removed,",
        "  `Z_osc = (V(XIN) - V(XOUT)) / I_test` for a floating test current into XIN returning",
        "  from XOUT, C_0 retained. `R_neg = -Re(Z_osc)` at the root of",
        "  `Im(Z_osc) + w L_m - 1/(w C_m) = 0`; limit `R_neg / 60 ohm >= 3`.",
        f"- **Transient**: EN-low operating point, 0.5 nA seed in the motional inductor, 10 ns EN",
        "  ramp at t = 0, physical Q.",
        *[f"  {timing.get('samples_per_cycle', SAMPLES_PER_CYCLE)} exported samples per nominal period. "
          f"Maximum integration step T/{timing['step_divisor']}. EN falls at {timing['enabled_s'] * 1e3:g} ms. "
          f"Standby is averaged at {(timing['enabled_s'] + T_RAMP/2 + T_OFF_LO) * 1e3:.6f}–"
          f"{(timing['enabled_s'] + T_RAMP/2 + T_OFF_HI) * 1e3:.6f} ms "
          "(10–110 µs after EN crosses half-supply on its falling ramp)."
          for timing in timings],
        f"  Fine record: the last {SS_CYCLES} nominal periods",
        f"  before EN falls (two adjacent {WINDOW_CYCLES}-cycle windows must agree within 0.1 %",
        "  in swing and RMS current and 1 ppm in period). The actual available complete",
        "  cycles per window and the stability outcome are reported below. Four 128-cycle",
        "  sub-windows give a diagnostic estimate of drift and ripple. A window estimate",
        "  alone cannot certify the full circuit's remaining drift, so the DUT reference",
        "  intervals are unbounded unless a justified independent interval is supplied.",
        "  DRIVE, START, SETTLE, DUTY/LEVEL and I-ACT require a bounded reference and",
        "  stability as applicable. I-OFF requires a settled enabled run.",
        "- **START**: 90 % of the reference swing held for 32 cycles; pass on the upper",
        "  reference, fail on the lower with enough record to test the hold, else incomplete.",
        "  N has a 2 ms startup deadline; H has 10 ms for startup and settling. SETTLE",
        "  requires both swing and RMS to stay within 1 % for every reference value, including",
        "  the unobserved tail. Both startup and fine records use interpolated rising",
        "  motional-current zero crossings. No timing verdict is certified",
        "  from the enabled record without a justified reference.",
        "- **FREQ** uses the last 257 rising CLK_OUT crossings at half-supply (256 periods).",
        "  Each unit reports the interval from the two crossing brackets on the export grid.",
        "  The fixed-step trapezoidal bias estimate at the maximum step is diagnostic. Adaptive",
        "  integration and circuit settling also affect the measured pull. See the comparison",
        "  across steps before drawing conclusions about the ±100 ppm target.",
        "- **DRIVE**: `R_m I_m,rms^2` on the motional RMS interval. **I-ACT**: mean current of",
        "  the whole macro at the VDD feed over whole cycles. **DUTY / LEVEL**: per-cycle",
        "  0.5 VDD crossings of CLK_OUT into 50 fF. **I-OFF**: standby mean and CLK_OUT maximum.",
        "",
        "The collector verifies each archived deck against KLT’s executed SHA-256 and checks",
        "ngspice’s operating-point VDD and analysis temperatures against the manifest.",
        "VSS is SPICE ground at the macro instance. Each unit records the observed condition.",
        "",
        "## Fixtures",
        "",
        "| Fixture | R_m (ohm) | C_0 (pF) | C_m (fF) | f_s (Hz) | L_m (H) | Q | rated C_L (pF) | C_ext/leg (pF) | pad/leg (pF) | leg to ground (pF) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if record.get("dut_netlist"):
        lines[lines.index("## Method"):lines.index("## Method")] = netlist_source_lines(record)
    if record.get("supersedes"):
        lines[lines.index("## Method"):lines.index("## Method")] = [
            f"Supersedes record `{record['supersedes']}`.",
            record["supersession_reason"],
            "",
        ]
    for f in record["fixtures"].values():
        lines.append(
            f"| {f['name']} | {f['r_m']:g} | {f['c_0'] * 1e12:g} | {f['c_m'] * 1e15:g} | {f['f_s']:.0f} | "
            f"{f['l_m']:.5f} | {f['q']:.0f} | {f['c_load_rated'] * 1e12:g} | {f['c_ext'] * 1e12:g} | "
            f"{f['c_pad'] * 1e12:g} | {f['leg_pf']:g} |"
        )
    lines += [
        "",
        f"Crystal marked at 24.000 MHz loaded; `C_L,applied` differs from the rated load by the",
        f"spec's pad, board and on-die allowances, so the measured pulling is that of the fixture.",
        "",
        "## Results per point",
        "",
    ]
    for fname in record["fixtures"]:
        rows = [p for p in points if p["fixture"] == fname]
        lines += [
            f"### Fixture {fname}",
            "",
            "| Condition | MOS | R_neg (ohm) | margin | AC-root pull (ppm) | CLK pull (ppm) | swing Vpp (V) | I_m,rms (mA) | P_xtal (uW) | t90 (ms) | settle (ms) | first qualifying clock rise (ms) | duty % | CLK low/high (V) | I-ACT (uA) | I-OFF (nA) | CLK_OFF max (V) | Stability (cycles/window, ΔVpp %, ΔRMS %, Δperiod ppm) | Verdicts |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---|---|",
        ]
        for p in rows:
            v = p["verdicts"]
            symbols = {"pass": "P", "fail": "F", "incomplete": "I", "error": "E"}
            marks = " ".join(f"{k}:{symbols.get(v.get(k), '-')}" for k in ROWS)
            stability_label = "n/a"
            if p["stability"] is not None:
                st = p["stability"]
                stability_label = (
                    f"{'OK' if p['stability_ok'] else 'NO'} "
                    f"({st['window_cycles']}/{st['clock_window_cycles']}, "
                    f"{_fmt(st['vpp']['rel_change'], '.2f', 100)}, "
                    f"{_fmt(st['irms']['rel_change'], '.2f', 100)}, "
                    f"{_fmt(st['period']['change_ppm'], '.1f')})"
                )
            clock = p.get("clock_start") or {}
            clock_value = (_fmt(clock["first_rise_s"], ".6f", 1e3) if clock.get("status") == "observed"
                           else "none observed" if clock.get("status") == "not_observed" else "unmeasured")
            lines.append(
                f"| {p['condition']['id']} | {p['condition']['mos_section']} | {_fmt(p['r_neg_ohm'], '.1f')} | "
                f"{_fmt(p['margin'], '.2f')} | {_fmt(p['pull_ac_ppm'], '+.1f')} | {_fmt(p['pull_ppm'], '+.0f')} | {_fmt(p['vpp_v'], '.4g')} | "
                f"{_fmt(p['irms_a'], '.4g', 1e3)} | {_fmt(p['p_xtal_uw'], '.1f')} | {_fmt(p['t90_s'], '.3f', 1e3)} | "
                f"{_fmt(p['settle_s'], '.3f', 1e3)} | {clock_value} | {_fmt(p['duty'], '.2f', 100)} | "
                f"{_fmt(p['clk_low_max_v'], '.3f')}/{_fmt(p['clk_high_min_v'], '.3f')} | {_fmt(p['i_act_uA'], '.0f')} | "
                f"{_fmt(p['i_off_uA'], '.1f', 1e3)} | {_fmt(p['clk_off_max_v'], '.3f')} | {stability_label} | {marks} |"
            )
        lines.append("")
    failed = [f"- {p['fixture']} {p['condition']['id']} {kind}: {message or 'no reason reported'}"
              for p in points for kind, status, message in
              (("AC", p["ac"].get("status"), p["ac"].get("message")),
               ("transient", p["tran_status"], p["tran_message"]))
              if status in (None, "error")]
    lines += ["## Units without a result", "", *(failed or ["None."]), ""]
    stability_passes = sum(p["stability_ok"] is True for p in points)
    lines += [
        f"Stability: {stability_passes}/{len(points)} points meet the adjacent-window check.",
        "Swing, pooled RMS current and mean supply current are observations over up to the last",
        "256 complete motional cycles, including sub-millivolt signals at points without sustained oscillation.",
        "The supplemental clock time starts at enable and identifies the first rising edge of 33",
        "consecutive complete cycles meeting duty, levels and 1:1 motional crossing requirements.",
        f"The `{CLOCK_TABLE}` tables keep the cycles that repeat this check, not every",
        "cycle: every cycle up to the end of the first qualifying run, the cycles on both",
        f"sides of each run start or break, every cycle index divisible by {CLOCK_STRIDE} and the",
        f"last {CLOCK_TAIL}, each with its motional crossing counts. The omitted cycles lie",
        "inside a run or a stretch of non-qualifying cycles, so the retained rows read the",
        "recorded result back, but another duty or level limit cannot be tested on every",
        "cycle without rerunning the deck.",
        "Cycle counts in the stability column are motional/clock; changes are from window 1 to window 2.",
        "",
        "Verdict keys: MARGIN, FREQ, P_xtal (DRIVE), T90 (START 90 %), SETTLE, DUTY, LEVEL,",
        "I-ACT, I-OFF. `P` pass, `F` fail, `I` incomplete, `E` simulator/collection error, `-` not applicable.",
        "",
        "## Worst cases and misses",
        "",
    ]
    for key, label in (
        ("margin", "smallest margin"), ("pull_ac_ppm", "largest |AC-root pulling|"),
        ("p_xtal_uw", "largest measured P_xtal"), ("i_act_uA", "largest measured I-ACT"),
        ("t90_s", "latest t90"), ("duty", "duty furthest from 50 %"),
    ):
        vals = [(abs(p[key] - 0.5) if key == "duty" else abs(p[key]) if key == "pull_ac_ppm" else p[key], p) for p in points if p.get(key) is not None and math.isfinite(p[key])]
        if not vals:
            continue
        _, p = (max(vals, key=lambda x: x[0]) if key != "margin" else min(vals, key=lambda x: x[0]))
        scale, unit = {"duty": (100, "%"), "t90_s": (1000, " ms"), "p_xtal_uw": (1, " uW"),
                       "i_act_uA": (1, " uA"), "pull_ac_ppm": (1, " ppm")}.get(key, (1, ""))
        lines.append(f"- {label}: {_fmt(p[key], '.3g', scale, unit)} at {p['fixture']} {p['condition']['id']}")
    misses = {}
    for p in points:
        for row, verdict in p["verdicts"].items():
            if verdict in ("fail", "incomplete", "error") or verdict is None:
                misses.setdefault(verdict, []).append(f"{p['fixture']} {p['condition']['id']}: {row}")
    for verdict in ("fail", "incomplete", "error"):
        if verdict in misses:
            lines.append(f"- **{verdict}** ({len(misses[verdict])}): " + "; ".join(misses[verdict]))
    lines += ["", "## Planted controls", "",
              "The current controls use the DUT's extractors and ceiling checks. Their verdicts",
              "are the measured row outcomes (a planted violation must fail).", "",
              "| Control | Measured drive (uW) | Drive interval (uW) | DRIVE | Measured I-ACT (uA) | I-ACT interval (uA) | I-ACT |",
              "|---|---:|---:|---|---:|---:|---|"]
    for name, control in record["current_controls"].items():
        if name == "standby_leakage":
            continue
        drive, active = control["drive"], control["active"]
        lines.append(f"| {name} | {drive['value_w'] * 1e6:.3f} | "
                     f"[{drive['lo_w'] * 1e6:.3f}, {drive['hi_w'] * 1e6:.3f}] | {drive['verdict']} | "
                     f"{active['mean_a'] * 1e6:.3f} | [{active['lo_a'] * 1e6:.3f}, "
                     f"{active['hi_a'] * 1e6:.3f}] | {active['verdict']} |")
    profiles = record["current_controls"]
    higher = max(("profile_N", "profile_H"), key=lambda key: profiles[key]["drive"]["value_w"])
    lines += ["", f"Higher drive across the two profile controls: {higher}.",
              "The slow-drift windows meet stability, but the window-only interval is an",
              "unbounded estimate. Exact analytic and outcome-spanning references use the same extractor."]
    off = record["current_controls"]["standby_leakage"]
    lines += ["", f"- Standby leakage: {off['mean_a'] * 1e6:g} uA, I-OFF {off['verdict']}."]
    for c in record["esr_controls"]:
        lines += [
            f"- High-ESR control ({c['unit']}): R_m = {c['r_m_ohm']:.3f} ohm, twice the",
            f"  largest swept R_neg ({c['r_neg_max_ohm']:.3f} ohm, from {c['ac_bundle']}).",
            f"  Available gain/loss ratio at most {c['r_neg_max_ohm'] / c['r_m_ohm']:.2f}.",
            f"  Predicted decay constant {c['tau_s'] * 1e6:.1f} us. Start after {c['start_s'] * 1e6:g} us",
            f"  of enable feedthrough and observe {c['end_s'] * 1e3 - c['start_s'] * 1e3:.3f} ms.",
            f"  Motional RMS {_fmt(c.get('early_rms_a'), '.3g', 1e9, ' nA')} to "
            f"{_fmt(c.get('late_rms_a'), '.3g', 1e9, ' nA')}; clock range "
            f"{_fmt(c.get('clock_min_v'), '.3g')} to {_fmt(c.get('clock_max_v'), '.3g')} V.",
            f"  Decay/no-clock control: **{c.get('verdict', 'error')}**.",
        ]
    if not record["esr_controls"]:
        lines.append("- High-ESR control omitted; startup evidence is incomplete.")
    lines += [
        "",
        "## Environment",
        "",
        f"- Toolchain pins conform: {record['toolchain']['conforms']}; "
        f"drift override: {record['toolchain']['drift_allowed']}.",
        f"- KLT version: {record['simulation_environment'].get('klt_version', 'unknown')}.",
        f"- Decks and per-point evidence: `corners/{record['record_id']}/`.",
        *([f"- The execution report names no backend. `{record['backend']}` is "
           f"{BACKEND_NAMED_BY[record['backend_source']]}."]
          if record.get("backend_source", "report") != "report" else []),
        *replay_lines(record["record_id"], record["backend"]),
        f"- Model sections: MOS `{dict(MOS_SECTIONS)}` (typical / ff / ss / fs / sf), passives",
        f"  {list(PASSIVE_SECTIONS)}; statistical switches off (design.ngspice defaults).",
        f"- Raw waveforms are not committed; each point keeps its deck, log, the {SS_CYCLES}-nominal-period",
        "  steady-state record, the per-cycle envelope and the JSON summary.",
        "",
    ]
    for drift in record["toolchain"]["drift"]:
        lines.append(f"- Toolchain drift: {drift['tool']}, pinned {drift['pinned']}, found {drift['found']}.")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Collection and the command line


def _read(path: Path) -> str:
    return path.read_text(errors="replace") if path.is_file() else ""


def verify_run(sim: dict, deck: bytes, log: str, condition: Condition, dut: str,
               candidate: bytes, unit: dict) -> dict:
    """Bind coverage to the submitted bytes and ngspice's actual bias and temperature."""
    if sim.get("deck_sha256") != hashlib.sha256(deck).hexdigest():
        raise ValueError("deck SHA-256 differs from the KLT execution report")
    if b"\n" + candidate not in deck:
        raise ValueError("executed deck differs from the identified candidate netlist")
    # VSS on this macro is SPICE ground. The ideal DC source holds the
    # observed OP voltage at the same VDD pin throughout AC and transient.
    lines = [line.strip().lower() for line in deck.decode().splitlines()]
    if (f"x1 vdd 0 xin xout en clk {dut.lower()}" not in lines
            or "vdd vdd 0 {vdd_val}" not in lines):
        raise ValueError("unexpected macro supply connections")
    fixture = FIXTURES[unit["fixture"]]
    if unit["kind"] == "esr_control":
        fixture = replace(fixture, r_m=unit["r_m_ohm"])
    crystal = ([f"C0 xin xout {fixture.c_0!r}", TEST_CURRENT] if unit["kind"] == "ac"
               else crystal_lines(fixture))
    if any(line.lower() not in lines for line in [*load_lines(fixture), *crystal]):
        raise ValueError("executed crystal or loads differ from manifest")
    if unit["kind"] != "ac":
        enabled_s = unit.get("enabled_s", T_EN_FALL)
        # Verify the settings that actually ran, including historical jobs
        # whose output grid cannot cover the requested interval.
        step = fixture.t_cycle / unit.get("samples_per_cycle", SAMPLES_PER_CYCLE)
        tmax = fixture.t_cycle / unit.get("step_divisor", TMAX_PER_CYCLE)
        command = f"tran {step!r} {record_end(enabled_s)!r} 0 {tmax!r}"
        if command not in lines or enable_source(enabled_s).lower() not in lines:
            raise ValueError("executed transient timing differs from manifest")
    if sim.get("status") != "pass":
        return {}
    actual_vdd = parse_measures(log).get("actual_vdd")
    temps = [float(t) for t in re.findall(r"^Doing analysis at TEMP = (\S+)", log, re.MULTILINE)]
    if actual_vdd is None or not math.isclose(actual_vdd, condition.vdd, rel_tol=0, abs_tol=1e-6):
        raise ValueError(f"simulated VDD {actual_vdd} V differs from manifest {condition.vdd} V")
    if not temps or any(t != condition.temp_c for t in temps):
        raise ValueError(f"simulated temperatures {temps} differ from manifest {condition.temp_c} C")
    libs = [line for line in lines if line.startswith(".lib ")]
    if libs != [line.lower() for line in model_lines(condition) if line.startswith(".lib ")]:
        raise ValueError("executed model sections differ from manifest")
    return {"vdd_v": actual_vdd, "vss_v": 0.0, "temp_c": temps[-1]}


def collect_unit(unit: dict, outdir: Path, fixtures: dict[str, Fixture], log: str) -> tuple[dict, list[Path]]:
    """Read one unit's evidence back: ``(summary or error, files to keep)``."""
    condition = next(c for c in CONDITIONS if c.id == unit["condition"])
    fixture = fixtures[unit["fixture"]]
    udir = outdir / unit["id"]
    log_path = udir / "log_summary.txt"
    if udir.is_dir():
        log_path.write_text("\n".join(log.splitlines()) + "\n")
    logs = [log_path] if log_path.is_file() else []
    if re.search(r"^\s*(Error|ERROR|Fatal|fatal error|doAnalyses:)", log, re.MULTILINE):
        return {"unit": unit["id"], "status": "error", "message": next(
            (l.strip() for l in log.splitlines() if re.match(r"^\s*(Error|ERROR|Fatal)", l)), "simulator error")}, logs
    if unit["kind"] == "ac":
        out = _read(udir / OUT_NAME)
        if not out:
            return {"unit": unit["id"], "status": "error", "message": "no AC output"}, logs
        return {"unit": unit["id"], "kind": "ac", **analyze_ac(out, fixture)}, [udir / OUT_NAME, *logs]
    ss = _read(udir / "ss.txt")
    if unit["kind"] == "esr_control":
        fixture = replace(fixture, r_m=unit["r_m_ohm"])
    waveform_path = udir / "env.txt"
    if not waveform_path.is_file():
        return {"unit": unit["id"], "status": "error", "message": "missing enabled waveform"}, logs
    enabled_s = unit.get("enabled_s", T_EN_FALL)
    step_divisor = unit.get("step_divisor", TMAX_PER_CYCLE)
    fine = FineWindow.from_text(ss, condition.vdd) if ss else None
    t, vd, im, clk = read_enabled_waveform(waveform_path, enabled_s)
    if "enabled_s" in unit:
        step = fixture.t_cycle / unit.get("samples_per_cycle", SAMPLES_PER_CYCLE)
        if not t or t[0] > step or t[-1] < enabled_s - 1.01 * step:
            raise ValueError("enabled waveform does not cover the requested measurement interval")
        if fine is not None:
            start = enabled_s - SS_CYCLES * fixture.t_cycle
            if abs(fine.times[0] - start) > 1.01 * step or abs(fine.times[-1] - enabled_s) > 1.01 * step:
                raise ValueError("fine waveform differs from the requested final window")
    envelope = [cycle for _, cycle in cycle_envelope(t, vd, im)]
    result = {"unit": unit["id"], "kind": "tran", "fixture": fixture.name, "condition": condition.id,
              **analyze_tran(log, fine or ss, fixture, condition.vdd, condition.nominal,
                             envelope=envelope, enabled_s=enabled_s, step_divisor=step_divisor)}
    if fine is not None and unit.get("samples_per_cycle", SAMPLES_PER_CYCLE) > SAMPLES_PER_CYCLE:
        result["current_export_phases"] = current_export_phases(fine, unit["samples_per_cycle"])
    result["clock_start"], rows = _clock_start_rows(t, clk, im, condition.vdd)
    keep = [*logs, write_clock_table(udir / CLOCK_TABLE, rows, result["clock_start"], condition.vdd)]
    if unit["kind"] == "esr_control":
        control = esr_control_result(unit, t, im, parse_measures(log), condition.vdd)
        result.update({k: v for k, v in unit.items() if k not in ("_deck_dir", "id", "outputs", "deck")})
        result.update(control)
        tab = udir / "control_windows.txt"
        duration = 32 * fixture.t_cycle
        with tab.open("w") as fh:
            fh.write("# time differential_voltage motional_current; samples bracketing both RMS windows\n")
            for start, end in ((unit["start_s"], unit["start_s"] + duration),
                               (unit["end_s"] - duration, unit["end_s"])):
                left = max(0, bisect_left(t, start) - 1)
                right = min(len(t), bisect_right(t, end) + 1)
                for k in range(left, right):
                    fh.write(f"{t[k]!r} {vd[k]!r} {im[k]!r}\n")
        keep.append(tab)
    env_path = udir / "envelope_decimated.txt"
    with env_path.open("w") as fh:
        fh.write("# per-cycle envelope every 32nd cycle and the last 1024 cycles: k t_end v_max v_min i_sq_mean\n")
        for k, e in enumerate(envelope):
            control_window = unit["kind"] == "esr_control" and (
                unit["start_s"] <= e["t_end"] < unit["start_s"] + 32 * fixture.t_cycle
                or unit["end_s"] - 32 * fixture.t_cycle <= e["t_end"] <= unit["end_s"]
            )
            if k % 32 == 0 or k >= len(envelope) - 1024 or control_window:
                fh.write(f"{e['k']} {e['t_end']!r} {e['v_max']!r} {e['v_min']!r} {e['irms_sq']!r}\n")
    keep.append(env_path)
    if fine is not None:
        cycles, clocks = fine.cycles, fine.clocks
        tab = udir / "steady_cycles.txt"
        with tab.open("w") as fh:
            fh.write("# cycle end, period, differential Vpp, motional RMS, mean I_VDD; then per clock cycle: rise, period, duty, low, high\n")
            for c in cycles:
                fh.write(f"c {c['t_end']!r} {c['period']!r} {c['vpp']!r} {c['irms']!r} {c['idd']!r}\n")
            for c in clocks:
                fh.write(f"k {c['t_rise']!r} {c['period']!r} {c['duty']!r} {c['low']!r} {c['high']!r}\n")
        keep.append(tab)
    return result, keep


def write_record(results: list[dict], units: list[dict], fixtures: dict[str, Fixture], dut: str,
                 backend: str, pdk_version: str, ngspice: str, toolchain_summary: dict,
                 *, decks: dict[str, bytes], supersedes: str = "", supersession_reason: str = "",
                 report: dict | None = None, candidate: bytes | None = None,
                 backend_source: str = "report", netlist_source: dict | None = None) -> Path:
    """Append-only record: reserve an id, copy the kept evidence into the
    bundle, write the Markdown exclusively, finalize the bundle. An
    unsupported backend is refused before an id is reserved."""
    backend = supported_backend(backend)
    if backend_source not in BACKEND_NAMED_BY:
        raise ValueError(f"unknown backend source {backend_source!r}")
    if candidate is None:
        candidate = ("\n".join(load_dut(dut)) + "\n").encode()
    git = git_provenance(REPO_ROOT)
    record_id, bundle = reserve_record_id(REPO_ROOT, EXPERIMENT_DIR, git=git)
    by_unit = {r["unit"]: r for r in results}
    report = report or {}
    sim_units = {unit["id"]: unit for unit in report.get("units", [])}
    points = []
    for unit in units:
        r = by_unit.get(unit["id"], {"unit": unit["id"], "status": "error", "message": "unit missing from the report"})
        keep = r.pop("_keep", [])
        if unit["id"] in sim_units:
            sim = sim_units[unit["id"]]
            r["simulation"] = {key: sim.get(key) for key in ("status", "exit_code", "duration_s",
                                                             "deck_sha256", "engine_version")}
        (bundle / f"{unit['id']}.json").write_text(json.dumps(r, indent=1, sort_keys=True, default=str) + "\n")
        for src in keep:
            dst = bundle / f"{unit['id']}.{src.name}"
            dst.write_bytes(src.read_bytes())
    for fixture in fixtures.values():
        for condition in CONDITIONS:
            if not any(u["kind"] in ("ac", "tran") and u["fixture"] == fixture.name and u["condition"] == condition.id for u in units):
                continue
            ac = by_unit.get(f"ac_{fixture.name}_{condition.id}", {})
            tran = by_unit.get(f"tran_{fixture.name}_{condition.id}", {})
            summary = point_summary(ac, tran, fixture, condition)
            points.append(summary)
    record = {
        "record_id": record_id,
        "title": f"{dut}, {' and '.join(fixtures)} fixture{'s' if len(fixtures) > 1 else ''}, "
                 f"{len(points)} condition{'s' if len(points) != 1 else ''}",
        "date": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "dut": dut,
        "dut_sha256": hashlib.sha256(candidate).hexdigest(),
        **(netlist_source or {}),
        "transient_settings": [dict(enabled_s=t, step_divisor=d, samples_per_cycle=n) for t, d, n in sorted({
            (u.get("enabled_s", T_EN_FALL), u.get("step_divisor", TMAX_PER_CYCLE),
             u.get("samples_per_cycle", SAMPLES_PER_CYCLE))
            for u in units if u["kind"] == "tran"})],
        "pdk_version": pdk_version,
        "ngspice_version": ngspice,
        "git": git,
        "backend": backend,
        "backend_source": backend_source,
        "toolchain": toolchain_summary,
        "simulation_environment": {key: report.get("environment", {}).get(key)
                                   for key in ("engine", "engine_version", "klt_version", "max_workers", "engine_host")},
        "supersedes": supersedes,
        "supersession_reason": supersession_reason,
        "current_controls": planted_current_controls(),
        "esr_controls": [{**{k: u[k] for k in ("r_neg_max_ohm", "r_m_ohm", "tau_s", "start_s", "end_s", "ac_bundle")},
                          **by_unit.get(u["id"], {"unit": u["id"], "verdict": "error"})}
                         for u in units if u["kind"] == "esr_control"],
        "fixtures": {k: f.as_dict() for k, f in fixtures.items()},
        "points": points,
    }
    (bundle / "record.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    for filename, data in decks.items():
        (bundle / filename).write_bytes(data)
    if "units.json" not in decks:
        (bundle / "units.json").write_text(json.dumps({"dut": dut, **(netlist_source or {}), "units": units}, indent=1) + "\n")
    if "request.json" not in decks:
        # Older hand-composed runs may supply only the unit manifest.
        request = klt_request(units, backend=backend)
        (bundle / "request.json").write_text(json.dumps(request, indent=1) + "\n")
    text = render_markdown(record)
    path = EXPERIMENT_DIR / "records" / f"{record_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as fh:
        fh.write(text)
    finalize_bundle(bundle)
    return path


def pdk_stamp() -> str:
    root = os.environ.get("PDK_ROOT", str(Path.home() / ".ciel"))
    sources = Path(root) / "gf180mcuD" / "SOURCES"
    lines = sources.read_text().splitlines() if sources.is_file() else []
    return lines[0].strip() if lines and lines[0].strip() else "unknown"


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="harness.dut", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("compose", help="write the decks and the klt sim deck-list request")
    p.add_argument("--out", default=str(EXPERIMENT_DIR / "_build"))
    p.add_argument("--dut", default="pierce_osc_v1")
    p.add_argument("--dut-netlist",
                   help="read the --dut subcircuit from this file (relative to the repository root) "
                        "instead of design/netlist/, e.g. a parasitic extraction")
    p.add_argument("--gds", help="layout the --dut-netlist was extracted from, recorded by path and sha256")
    p.add_argument("--tran-timeout-s", type=int, help="per-deck timeout of the transient units (default: scaled from the timing)")
    p.add_argument("--max-units-per-job", type=int, help="split a batch request into jobs of at most this many decks")
    p.add_argument("--job-timeout-s", type=int,
                   help="stated wall bound of one batch job, whose decks run concurrently")
    p.add_argument("--enabled-ms", type=float, default=T_EN_FALL * 1e3, help="time from enable ramp start to falling ramp start (ms)")
    p.add_argument("--samples-per-cycle", type=int, default=SAMPLES_PER_CYCLE, help="samples per nominal period on the export grid")
    p.add_argument("--step-divisor", type=int, default=TMAX_PER_CYCLE, help="maximum integration step is one nominal period divided by this value")
    p.add_argument("--fixtures", default="N,H")
    p.add_argument("--conditions", default="nominal+24", help="nominal+24, nominal, or <mos>_<t>c_<v>v ids")
    p.add_argument("--backend", default="batch", choices=KLT_BACKENDS)
    p.add_argument("--max-workers", type=int, default=4)
    p.add_argument("--image-profile", default="",
                   help="batch fleet image profile for a job longer than the default whole-job ceiling (e.g. simlong)")
    p.add_argument("--esr-from", type=Path, help="add a high-ESR control derived from a prior AC evidence bundle")
    p.add_argument("--full-grid", action="store_true",
                   help="N and H at every condition (default: N at every condition, H at nominal only)")
    a = sub.add_parser("analyze", help="collect a klt sim outdir into an append-only record")
    a.add_argument("outdir", nargs="+", help="klt sim -o directory; one per --report when the grid was "
                                             "collected across several submissions")
    a.add_argument("--decks", required=True, help="the compose --out directory holding the request")
    a.add_argument("--report", required=True, action="append",
                   help="KLT execution report with per-deck SHA-256 and toolchain; repeat for a grid "
                        "collected across several submissions")
    a.add_argument("--backend", choices=KLT_BACKENDS,
                   help="the backend the run used, read only when the report names none "
                        "(default: the backend field of the request under --decks)")
    a.add_argument("--allow-toolchain-drift", action="store_true")
    a.add_argument("--refused-report", type=Path,
                   help="KLT report of a submission that was refused; it gives the failure reason of the "
                        "units that --report does not hold")
    a.add_argument("--supersedes", default="")
    a.add_argument("--supersession-reason", default="")
    args = parser.parse_args(argv)
    if args.command == "compose":
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = Path(args.out) / stamp
        names = args.fixtures.split(",")
        fixtures = {n: FIXTURES[n] for n in names}
        if args.conditions == "nominal+24":
            conditions = list(CONDITIONS)
        elif args.conditions == "nominal":
            conditions = [NOMINAL]
        else:
            wanted = args.conditions.split(",")
            conditions = [c for c in CONDITIONS if c.id in wanted]
        enabled_s = args.enabled_ms * 1e-3
        try:
            tran_geometry(next(iter(fixtures.values())), enabled_s, args.step_divisor, args.samples_per_cycle)
        except ValueError as exc:
            parser.error(str(exc))
        timing = (enabled_s, args.step_divisor, args.samples_per_cycle)
        netlist = args.dut_netlist
        if args.gds and not netlist:
            parser.error("--gds records the source of a --dut-netlist")
        source = {}
        if netlist:
            source["dut_netlist"] = netlist
            if args.gds:
                source.update(gds=args.gds, gds_sha256=hashlib.sha256((REPO_ROOT / args.gds).read_bytes()).hexdigest())
        if not args.full_grid and "H" in fixtures:
            units = (compose(out, conditions, {"N": fixtures["N"]}, args.dut, *timing, netlist=netlist)
                     if "N" in fixtures else [])
            units += compose(out, [NOMINAL], {"H": fixtures["H"]}, args.dut, *timing, netlist=netlist)
        else:
            units = compose(out, conditions, fixtures, args.dut, *timing, netlist=netlist)
        if args.esr_from:
            units.append(compose_esr_control(out, args.esr_from, args.dut, *timing, netlist=netlist))
        if args.tran_timeout_s:
            for unit in units:
                if unit["kind"] != "ac":
                    unit["timeout_s"] = args.tran_timeout_s
        request = klt_request(units, backend=args.backend, max_workers=args.max_workers,
                              image_profile=args.image_profile)
        if args.max_units_per_job:
            request.setdefault("batch", {})["max_units_per_job"] = args.max_units_per_job
        if args.job_timeout_s:
            request.setdefault("batch", {})["job_timeout_s"] = args.job_timeout_s
        request_path = out / "request.json"
        request_path.write_text(json.dumps(request, indent=1) + "\n")
        (out / "units.json").write_text(json.dumps({"dut": args.dut, **source, "units": units}, indent=1) + "\n")
        print(f"wrote {len(units)} decks and {request_path}")
        return 0
    build = Path(args.decks)
    manifest_bytes = (build / "units.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    units, dut = manifest["units"], manifest["dut"]
    source = {key: manifest[key] for key in ("dut_netlist", "gds", "gds_sha256") if key in manifest}
    names = sorted({u["fixture"] for u in units})
    fixtures = {n: FIXTURES[n] for n in names}
    if bool(args.supersedes) != bool(args.supersession_reason):
        parser.error("--supersedes and --supersession-reason must be provided together")
    report_bytes = [Path(path).read_bytes() for path in args.report]
    try:
        reports = [json.loads(data) for data in report_bytes]
        report = reports[0] if len(reports) == 1 else merge_reports(reports)
    except ValueError as exc:
        print(f"record refused: {exc}", file=sys.stderr)
        return 2
    request_bytes = (build / "request.json").read_bytes() if (build / "request.json").is_file() else None
    try:
        backend, backend_source = recorded_backend(report, args.backend, request_bytes)
    except ValueError as exc:
        print(f"record refused: {exc}", file=sys.stderr)
        return 2
    stamp, ngspice = reported_toolchain(report, backend)
    try:
        pins = toolchain.load_pins()
        banner = f"ngspice-{ngspice}" if ngspice.isdecimal() else ngspice
        drifts = toolchain.check(stamp, banner, platform.python_version(), pins)
    except toolchain.PinsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    if drifts:
        for drift in drifts:
            print(f"toolchain drift: {drift}", file=sys.stderr)
        if not args.allow_toolchain_drift:
            print("record refused; use --allow-toolchain-drift to record deliberate drift", file=sys.stderr)
            return 3
    tc = toolchain.summary(drifts, pins, allowed=args.allow_toolchain_drift)
    results = []
    sim_units = {u["id"]: u for u in report.get("units", [])}
    # Each report is archived as collected; the merged view is not evidence.
    names = (["klt-report.json"] if len(report_bytes) == 1
             else [f"klt-report-{n}.json" for n in range(1, len(report_bytes) + 1)])
    decks = {"units.json": manifest_bytes, **dict(zip(names, report_bytes))}
    if request_bytes is not None:
        decks["request.json"] = request_bytes
    candidate = ("\n".join(load_dut(dut, source.get("dut_netlist"))) + "\n").encode()
    refused = {}
    if args.refused_report:
        decks["klt-report-refused.json"] = args.refused_report.read_bytes()
        refused = {u["id"]: u for u in json.loads(decks["klt-report-refused.json"]).get("units", [])}
    for unit in units:
        sim = sim_units.get(unit["id"])
        outdir = next((Path(o) for o in args.outdir if (Path(o) / unit["id"]).is_dir()), Path(args.outdir[0]))
        udir = outdir / unit["id"]
        log = _read(udir / "stdout.bin") + "\n" + _read(udir / "stderr.bin")
        try:
            deck = (Path(args.decks) / unit["deck"]).read_bytes()
            if sim is not None and (sim.get("status") == "pass" or sim.get("deck_sha256")):
                if sim.get("deck") != unit["deck"]:
                    raise ValueError("KLT deck filename differs from manifest")
                condition = next(c for c in CONDITIONS if c.id == unit["condition"])
                observed = verify_run(sim, deck, log, condition, dut, candidate, unit)
        except (OSError, ValueError) as exc:
            print(f"{unit['id']}: coverage record refused: {exc}", file=sys.stderr)
            return 2
        decks[unit["deck"]] = deck
        if sim is None or sim.get("status") != "pass":
            result = {"unit": unit["id"], "status": "error",
                      "message": unit_failure(sim or refused.get(unit["id"]))}
            keep = []
        else:
            try:
                result, keep = collect_unit(unit, outdir, fixtures, log)
                result["observed_condition"] = observed
            except (OSError, ValueError) as exc:
                result = {"unit": unit["id"], "status": "error", "message": str(exc)}
                keep = [p for p in (udir / "log_summary.txt", udir / "ss.txt") if p.is_file()]
        result["_keep"] = keep
        results.append(result)
        print(f"{unit['id']}: {result.get('status')} {result.get('message', '')}")
    path = write_record(results, units, fixtures, dut, backend=backend, pdk_version=stamp,
                        ngspice=ngspice, toolchain_summary=tc, supersedes=args.supersedes,
                        supersession_reason=args.supersession_reason, report=report, decks=decks, candidate=candidate,
                        backend_source=backend_source, netlist_source=source)
    print(f"wrote {path}")
    return 0


def unit_failure(sim: dict | None) -> str:
    """Why a unit of a KLT report has no result, with its first diagnostic."""
    if sim is None:
        return "KLT unit status: missing"
    found = (sim.get("diagnostics") or [None])[0]
    reason = f": {found.get('code')}: {' '.join(str(found.get('message')).split())[:300]}" if found else ""
    return f"KLT unit status: {sim.get('status')}{reason}"


def worker_pdk_stamp(pdk: dict) -> str:
    """The PDK revision a fleet worker's report establishes for the models
    that ran, or ``""`` when it establishes none.

    The worker's ``stamp_text`` is its PDK tree's SOURCES file, whose first
    line is what the pin records. That stamp identifies the executed models
    only when the worker reports ``stamp_scope == "executed"``. With staged
    models, or a deck that executes a declared input, the scope is ``image``:
    the stamp then describes the image tree, not the files that ran, whatever
    the staged-input comparison says. This harness stages no models and pins
    no staged-input digest, so such a run establishes no revision here."""
    scope = pdk.get("stamp_scope")
    if pdk.get("models_staged") is True or scope not in (None, "executed"):
        return ""
    if pdk.get("version"):
        return str(pdk["version"]).strip()
    if scope != "executed":
        return ""
    lines = str(pdk.get("stamp_text") or "").splitlines()
    return lines[0].strip() if lines else ""


def merge_reports(reports: list[dict]) -> dict:
    """One report view over several KLT submissions of one composed request
    (a grid collected across more than one run).

    A unit ran when its report names the SHA-256 of the deck it executed. An
    entry for a unit that did not run gives way to one for a unit that did; two
    runs of one unit are refused. The submissions must agree on the backend and
    the simulator. KLT version and worker count may differ between jobs, and
    every value is kept. The worker of every job that ran a unit is kept, so
    the toolchain check needs all of them to establish one PDK revision."""
    units: dict[str, dict] = {}
    for report in reports:
        for unit in report.get("units", []):
            held = units.get(unit["id"])
            if held is not None and held.get("deck_sha256") and unit.get("deck_sha256"):
                raise ValueError(f"unit ran in more than one report: {unit['id']}")
            if held is None or unit.get("deck_sha256"):
                units[unit["id"]] = unit
    envs = [report.get("environment", {}) for report in reports]
    for name, values in [("backend", [r.get("backend") for r in reports]),
                         *((key, [env.get(key) for env in envs]) for key in ("engine", "engine_version"))]:
        if any(value != values[0] for value in values):
            raise ValueError(f"reports differ in {name}: {values}")
    shards = []
    for report, env in zip(reports, envs):
        ran = {unit["id"] for unit in report.get("units", []) if unit.get("deck_sha256")}
        remote = env.get("remote") or {}
        shards += [shard for shard in remote.get("shards") or [{"remote": remote}]
                   if ran.intersection(shard.get("unit_ids", ran))]
    environment = {**envs[0], "remote": {"shards": shards}}
    for key in ("klt_version", "max_workers"):
        values = sorted({env[key] for env in envs if env.get(key) is not None}, key=str)
        environment[key] = values[0] if len(values) == 1 else ", ".join(map(str, values)) or None
    return {**reports[0], "units": list(units.values()), "environment": environment}


def reported_toolchain(report: dict, backend: str) -> tuple[str, str]:
    """Use the simulator worker's own stamp; a remote run cannot be verified
    against the local install by proxy. A worker stamp that does not describe
    the executed models is reported as ``unknown``, which the pin check
    refuses as drift."""
    env = report.get("environment", {})
    remote = env.get("remote") or {}
    local = backend in ("local", "local-parallel")
    # A deck list split over several jobs reports one worker per shard. They
    # establish a revision only when every shard establishes the same one.
    # Host sharding (``remote.fleet[]``) is deliberately not read: such a
    # report yields "unknown", which the pin check refuses.
    workers = [(shard.get("remote") or {}).get("worker_environment") or {}
               for shard in remote.get("shards") or []] or [remote.get("worker_environment") or {}]
    pdks = [worker.get("pdk") or {} for worker in workers]
    stamps = {worker_pdk_stamp(pdk) for pdk in pdks}
    stamp = ((stamps.pop() if len(stamps) == 1 else "")
             or (pdk_stamp() if local and not any(pdks) else "unknown"))
    version = env.get("engine_version") or (ngspice_version_safe() if local else "unknown")
    return str(stamp), str(version)


def ngspice_version_safe() -> str:
    try:
        from .runner import ngspice_version

        return ngspice_version()
    except Exception:  # pragma: no cover - simulator optional for analysis
        return "unknown"


if __name__ == "__main__":
    raise SystemExit(main())
