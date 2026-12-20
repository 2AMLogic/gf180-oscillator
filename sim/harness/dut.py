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
  ``SS_CYCLES`` cycles before EN falls; the startup envelope is the per-cycle
  extreme of the differential crystal voltage and mean square motional
  current over the whole enabled phase. EN then falls (10 ns) and the standby
  window is measured 10-110 us later.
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
import os
import json
import math
import re
import subprocess
from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path

from . import measure
from .report import RECORD_ID_RE, finalize_bundle, format_record_id, git_provenance, reserve_record_id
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
T_END = 2.52e-3
T_OFF_LO, T_OFF_HI = 10e-6, 110e-6
SAMPLES_PER_CYCLE = 40
SS_CYCLES = 512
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


def crystal_lines(fixture: Fixture) -> list[str]:
    """Motional branch, C_0 and the seed source. The motional inductor is
    ``lm``; its current is positive XIN -> XOUT."""
    return [
        f"Lm xin n1 {fixture.l_m!r} ic=0",
        f"Cm n1 n2 {fixture.c_m!r}",
        f"Rm n2 xout {fixture.r_m!r}",
        f"C0 xin xout {fixture.c_0!r}",
        f"Iseed n1 xin PWL(0 {I_SEED!r} {T_RELEASE!r} 0)",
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
            "X1 vdd 0 xin xout en clk pierce_osc_v1",
            f"C0 xin xout {fixture.c_0!r}",
            *load_lines(fixture),
            "Rload clk 0 1e9",
            TEST_CURRENT,
            ".control",
            "set numdgt=10",
            "set noaskquit",
            "set num_threads=1",
            f"ac lin {AC_POINTS} {f1!r} {f2!r}",
            f"wrdata {OUT_NAME} re(v(xin,xout)) im(v(xin,xout))",
            ".endc",
            ".end",
            "",
        ]
    )


def tran_geometry(fixture: Fixture) -> dict:
    """Sample grid of the transient deck, shared by the deck and its reader."""
    tstep = fixture.t_cycle / SAMPLES_PER_CYCLE
    n_en = round(T_EN_FALL / tstep)
    return {
        "tstep": tstep,
        "tmax": fixture.t_cycle / TMAX_PER_CYCLE,
        "n_en": n_en,
        "ss": SS_CYCLES * SAMPLES_PER_CYCLE,
        "n_blocks": n_en // SAMPLES_PER_CYCLE,
    }


def tran_deck(condition: Condition, fixture: Fixture, dut: str, dut_lines: list[str]) -> str:
    """Physical-Q enable transient, standby window and the per-cycle records."""
    g = tran_geometry(fixture)
    lo, hi = T_EN_FALL + T_OFF_LO, T_EN_FALL + T_OFF_HI
    netlist = [
        *header("tran", condition, fixture, dut),
        *model_lines(condition),
        f".param vdd_val={condition.vdd!r}",
        *dut_lines,
        "VDD vdd 0 {vdd_val}",
        f"VEN en 0 PWL(0 0 {T_RAMP!r} {{vdd_val}} {T_EN_FALL!r} {{vdd_val}} "
        f"{T_EN_FALL + T_RAMP!r} 0 {T_END!r} 0)",
        "X1 vdd 0 xin xout en clk pierce_osc_v1",
        *crystal_lines(fixture),
        *load_lines(fixture),
        "Rload clk 0 1e9",
        ".options method=trap interp",
        ".control",
        "set numdgt=10",
        "set noaskquit",
        "set num_threads=1",
        f"tran {g['tstep']!r} {T_END!r} 0 {g['tmax']!r}",
        "let vd = v(xin,xout)",
        "let im = i(lm)",
        f"let vds = vd[{g['n_en'] - g['ss']},{g['n_en']}]",
        f"let ims = im[{g['n_en'] - g['ss']},{g['n_en']}]",
        f"let clks = v(clk)[{g['n_en'] - g['ss']},{g['n_en']}]",
        f"let ivs = (-i(vdd))[{g['n_en'] - g['ss']},{g['n_en']}]",
        f"let ts = time[{g['n_en'] - g['ss']},{g['n_en']}]",
        "setscale ts",
        "wrdata ss.txt vds ims clks ivs",
        "setscale time",
        f"let nb = {g['n_blocks']}",
        "let k = 0",
        "dowhile k lt nb",
        f"  let j0 = k*{SAMPLES_PER_CYCLE}",
        f"  let b = vd[j0,j0+{SAMPLES_PER_CYCLE - 1}]",
        "  let vmax = vecmax(b)",
        "  let vmin = vecmin(b)",
        f"  let c = im[j0,j0+{SAMPLES_PER_CYCLE - 1}]",
        "  let i2 = mean(c*c)",
        "  echo ENV $&k $&vmax $&vmin $&i2",
        "  let k = k + 1",
        "end",
        f"meas tran i_off AVG i(vdd) from={lo!r} to={hi!r}",
        f"meas tran i_off_max MAX i(vdd) from={lo!r} to={hi!r}",
        f"meas tran i_off_min MIN i(vdd) from={lo!r} to={hi!r}",
        f"meas tran clk_off_max MAX v(clk) from={lo!r} to={hi!r}",
        ".endc",
        ".end",
        "",
    ]
    return "\n".join(netlist)


def load_dut(name: str = "pierce_osc_v1") -> list[str]:
    """The candidate subcircuit as netlist lines (composed into each deck)."""
    path = DESIGN_DIR / f"{name}.spice"
    return [line.rstrip("\n") for line in path.read_text().splitlines()]


def compose(directory: Path, conditions: list[Condition], fixtures: dict[str, Fixture], dut: str) -> list[dict]:
    """Write the AC and transient decks of every condition x fixture; return
    the deck-list units for ``klt_request``."""
    directory.mkdir(parents=True, exist_ok=True)
    dut_lines = load_dut(dut)
    units = []
    for fixture in fixtures.values():
        for condition in conditions:
            for kind, deck in (
                ("ac", ac_deck(condition, fixture, dut, dut_lines)),
                ("tran", tran_deck(condition, fixture, dut, dut_lines)),
            ):
                unit_id = f"{kind}_{fixture.name}_{condition.id}"
                path = directory / f"{unit_id}.spice"
                path.write_text(deck)
                outputs = [OUT_NAME] if kind == "ac" else ["ss.txt"]
                units.append(
                    {"id": unit_id, "deck": path.name, "outputs": outputs, "timeout_s": 1800,
                     "kind": kind, "fixture": fixture.name, "condition": condition.id}
                )
    return units


def klt_request(units: list[dict], backend: str = "batch", max_workers: int = 4) -> dict:
    """A ``klt sim`` deck-list request: each deck runs verbatim in isolation
    and its stdout/stderr come back with the declared outputs."""
    return {
        "backend": backend,
        "models": {"pdk": "gf180mcuD"},
        "decks": [
            {k: unit[k] for k in ("id", "deck", "outputs", "timeout_s")} for unit in units
        ],
        "options": {"max_workers": max_workers, "timeout_s": 1800},
    }


# ---------------------------------------------------------------------------
# Analysis


def motional_root(freqs: list[float], zs: list[complex], fixture: Fixture) -> tuple[float, complex] | None:
    """First root of ``Im(Z_osc) + w L_m - 1/(w C_m) = 0`` in sweep order."""
    def g(k: int) -> float:
        w = TAU * freqs[k]
        return zs[k].imag + w * fixture.l_m - 1.0 / (w * fixture.c_m)

    for k in range(1, len(freqs)):
        if g(k - 1) < 0.0 <= g(k):
            frac = -g(k - 1) / (g(k) - g(k - 1))
            f = freqs[k - 1] + frac * (freqs[k] - freqs[k - 1])
            return f, measure.interpolate(freqs, zs, f)
    return None


def parse_columns(text: str, names: tuple[str, ...]) -> dict[str, list[float]]:
    """``wrdata`` of ``t, y1, t, y2, ...``: the shared scale and each vector."""
    scale: list[float] = []
    vectors: list[list[float]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        scale.append(float(parts[0]))
        while len(vectors) < len(parts) // 2:
            vectors.append([])
        for k in range(len(parts) // 2):
            vectors[k].append(float(parts[2 * k + 1]))
    if len(vectors) != len(names):
        raise ValueError(f"expected {len(names)} columns, found {len(vectors)}")
    return {"t": scale, **dict(zip(names, vectors))}


def analyze_ac(text: str, fixture: Fixture) -> dict:
    """``f_root, Re(Z_osc), R_neg`` and the MARGIN verdict from the sweep."""
    cols = parse_columns(text, ("re", "im"))
    zs = [complex(a, b) for a, b in zip(cols["re"], cols["im"])]
    root = motional_root(cols["t"], zs, fixture)
    if root is None:
        return {"status": "error", "message": "no motional-plane root in the sweep"}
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


def parse_envelope(log: str, tstep: float) -> list[dict]:
    """Per-cycle extremes of the enabled phase from the ``ENV`` echo lines:
    ``block, v_max, v_min, i_sq_mean``; time is the cycle's end."""
    rows = []
    for line in log.splitlines():
        parts = line.split()
        if len(parts) == 5 and parts[0] == "ENV":
            rows.append(
                {
                    "k": int(parts[1]),
                    "t_end": (int(parts[1]) + 1) * SAMPLES_PER_CYCLE * tstep,
                    "v_max": float(parts[2]),
                    "v_min": float(parts[3]),
                    "vpp": float(parts[2]) - float(parts[3]),
                    "irms_sq": float(parts[4]),
                }
            )
    return rows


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


def per_cycle(t: list[float], vd: list[float], im: list[float], ivdd: list[float]) -> list[dict]:
    """One record per whole cycle cut at rising zero crossings of the motional
    current: end time, differential peak-to-peak, motional RMS and the mean
    supply current over the cycle."""
    rows = []
    for ta, tb in pairwise(measure.crossings(t, im, 0.0, rising=True)):
        k0, k1 = bisect_left(t, ta), bisect_right(t, tb)
        if k1 - k0 < 8:
            continue
        try:
            irms = measure.rms_over_cycles(t, im, t_start=ta, t_end=tb)
            idd = measure.mean_over_cycles(t, ivdd, im, t_start=ta, t_end=tb)
        except ValueError:
            continue
        hi = max(_extreme(t, vd, k0, k1, True), measure.interpolate(t, vd, ta), measure.interpolate(t, vd, tb))
        lo = min(_extreme(t, vd, k0, k1, False), measure.interpolate(t, vd, ta), measure.interpolate(t, vd, tb))
        rows.append({"t_end": tb, "period": tb - ta, "vpp": hi - lo, "irms": irms, "idd": idd})
    return rows


def clock_cycles(t: list[float], clk: list[float], vdd: float) -> list[dict]:
    """Per clock cycle (rising 0.5 VDD crossing to the next): duty, low and
    high levels; a cycle without exactly one falling crossing is flagged."""
    rises = measure.crossings(t, clk, 0.5 * vdd, rising=True)
    falls = measure.crossings(t, clk, 0.5 * vdd, rising=False)
    rows = []
    for ra, rb in pairwise(rises):
        inner = [f for f in falls if ra < f < rb]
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


def _mean(values: list[float]) -> float:
    return math.fsum(values) / len(values)


def _std(values: list[float]) -> float:
    m = _mean(values)
    return math.sqrt(max(0.0, math.fsum((v - m) ** 2 for v in values) / max(1, len(values) - 1)))


def reference_interval(values: list[float]) -> dict:
    """Steady-state reference interval from a per-cycle sequence ending at the
    record end (``4 x SUB_CYCLES`` values). The change between the last two
    ``SUB_CYCLES`` windows is ``D3``; when it is smaller than the previous
    change ``D2`` and of the same sign, the remaining change is bounded by
    ``D3 q/(1 - q)`` with ``q = |D3/D2|`` (the spec's ``D q^j`` bound). The
    numerical ripple of the last window is added. ``bounded`` is False when the
    drift does not resolve that way (sign change or no decay)."""
    values = values[-4 * SUB_CYCLES:]
    if len(values) < 4 * SUB_CYCLES - 16:
        raise ValueError("reference interval needs four whole sub-windows")
    n = len(values) // 4
    m = [_mean(values[i * n:(i + 1) * n]) for i in range(4)]
    d2, d3 = m[2] - m[1], m[3] - m[2]
    ripple = _std(values[3 * n:])
    resolved = d2 * d3 > 0.0 and abs(d3) < abs(d2)
    if resolved and abs(d3) / abs(d2) > 0.999:
        resolved = False
    if resolved:
        q = abs(d3) / abs(d2)
        drift = abs(d3) * q / (1.0 - q)
    else:
        drift = 2.0 * max(abs(d2), abs(d3))
    half = drift + 3.0 * ripple
    return {
        "value": m[3],
        "lo": m[3] - half,
        "hi": m[3] + half,
        "half_width": half,
        "bounded": resolved,
        "drift_bound": drift,
        "ripple_std": ripple,
        "d2": d2,
        "d3": d3,
        "window_means": m,
    }


def stability(cycles: list[dict]) -> dict:
    """Adjacent-window check: the mean per-cycle swing, RMS current and period
    of the last two ``WINDOW_CYCLES`` cycles against the spec's limits."""
    cycles = cycles[-2 * WINDOW_CYCLES:]
    if len(cycles) < 2 * WINDOW_CYCLES - 16:
        raise ValueError("stability needs two whole windows")
    w = len(cycles) // 2
    a, b = cycles[:w], cycles[w:]
    out = {}
    for key in ("vpp", "irms"):
        ma, mb = _mean([c[key] for c in a]), _mean([c[key] for c in b])
        out[key] = {"w1": ma, "w2": mb, "rel_change": (mb - ma) / ma if ma else math.inf}
    pa, pb = _mean([c["period"] for c in a]), _mean([c["period"] for c in b])
    out["period"] = {"w1": pa, "w2": pb, "change_ppm": (pb - pa) / pa * 1e6 if pa else math.inf}
    out["ok"] = (
        abs(out["vpp"]["rel_change"]) <= LIMITS["stability"]
        and abs(out["irms"]["rel_change"]) <= LIMITS["stability"]
        and abs(out["period"]["change_ppm"]) <= LIMITS["period_ppm"]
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


def trap_rule_bias_ppm(f_measured: float, fixture: Fixture) -> float:
    """Frequency bias of the trapezoidal rule at the deck's step: the true
    resonance ``w`` over the discrete-time one ``(2/h) atan(w h/2)``, in ppm
    of the measured value (positive: the transient period reads low)."""
    h = fixture.t_cycle / TMAX_PER_CYCLE
    w_d = TAU * f_measured
    w = (2.0 / h) * math.tan(w_d * h / 2.0)
    return (w / w_d - 1.0) * 1e6


def _fmt_mean(cycles: list[dict], key: str) -> str:
    return f"{_mean([c[key] for c in cycles]):.3e}" if cycles else "n/a"


def ceiling_verdict(lo: float, hi: float, limit: float, bounded: bool) -> str:
    """Ceiling on an interval: pass when the upper bound is at or below the
    limit, fail when the lower bound exceeds it, else incomplete."""
    if not bounded:
        return "incomplete"
    if hi <= limit:
        return "pass"
    return "fail" if lo > limit else "incomplete"


def analyze_tran(log: str, ss_text: str, fixture: Fixture, vdd: float, nominal: bool) -> dict:
    """Everything the transient record shows, with its verdicts."""
    g = tran_geometry(fixture)
    envelope = parse_envelope(log, g["tstep"])
    meas = parse_measures(log)
    out: dict = {"envelope_cycles": len(envelope)}
    if "i_off" not in meas:
        out["status"] = "error"
        out["message"] = "no standby measurement in the log"
        return out
    i_off = -meas["i_off"]
    i_off_max = max(-meas.get("i_off_min", 0.0), meas.get("i_off_max", 0.0))
    clk_off = meas.get("clk_off_max")
    out["i_off"] = {"mean_a": i_off, "max_a": i_off_max, "clk_max_v": clk_off,
                    "verdict": "pass" if (i_off <= LIMITS["i_off"] and clk_off is not None
                                          and clk_off <= LIMITS["clk_off"] * vdd) else "fail"}
    try:
        cols = parse_columns(ss_text, ("vd", "im", "clk", "idd"))
    except ValueError as exc:
        out["status"] = "error"
        out["message"] = f"steady-state record unreadable: {exc}"
        return out
    cycles = per_cycle(cols["t"], cols["vd"], cols["im"], cols["idd"])
    clocks = clock_cycles(cols["t"], cols["clk"], vdd)
    out["record_s"] = T_END
    out["envelope_vpp_last"] = envelope[-1]["v_max"] - envelope[-1]["v_min"] if envelope else None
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
        out["t90"] = {"verdict": "fail" if nominal else "incomplete",
                      "detail": "no sustained oscillation within the 2.4 ms record"}
        return out
    out["status"] = "ok"
    ref_v = reference_interval([c["vpp"] for c in cycles])
    ref_i = reference_interval([c["irms"] for c in cycles])
    ref_q = reference_interval([c["idd"] for c in cycles])
    stab = stability(cycles)
    w = clocks[-WINDOW_CYCLES:]
    duties = [c["duty"] for c in w if c["duty"] is not None]
    t0, t1 = cols["t"][0], cols["t"][-1]
    try:
        f_out = measure.clock_frequency(cols["t"], cols["clk"], vdd, t_start=t0, t_end=t1)
    except ValueError:
        f_out = float("nan")
    pull = (f_out / F_MARK - 1.0) * 1e6
    i_act_limit = LIMITS["i_act_nom"] if (nominal and fixture.name == "N") else LIMITS["i_act_other"]
    p_lo, p_hi = fixture.r_m * ref_i["lo"] ** 2, fixture.r_m * ref_i["hi"] ** 2
    t90_hi = first_hold(envelope, "vpp", 0.9 * ref_v["hi"])
    t90_lo = first_hold(envelope, "vpp", 0.9 * ref_v["lo"])
    if fixture.name != "N":
        t90 = "informational"
    elif not ref_v["bounded"]:
        t90 = "incomplete"
    elif t90_hi is not None and t90_hi <= LIMITS["t90"]:
        t90 = "pass"
    elif t90_lo is None or t90_lo > LIMITS["t90"]:
        t90 = "fail"
    else:
        t90 = "incomplete"
    settled = {"vpp": None, "irms": None}
    if ref_v["bounded"] and ref_i["bounded"]:
        settled["vpp"] = first_settle(envelope, "vpp", ref_v["lo"] / 1.01, ref_v["hi"] / 0.99)
        settled["irms"] = first_settle(envelope, "irms_sq", ref_i["lo"] ** 2 / 1.01 ** 2, ref_i["hi"] ** 2 / 0.99 ** 2)
    t_settle = max((v for v in settled.values() if v is not None), default=None)
    if t_settle is None or not (ref_v["bounded"] and ref_i["bounded"]):
        settle = "incomplete"
    else:
        settle = "pass" if t_settle <= LIMITS["settle"] else "fail"
    duty_lo, duty_hi = LIMITS["duty"]
    lev_lo, lev_hi = LIMITS["level"]
    lows = [c["low"] for c in w if c["low"] is not None]
    highs = [c["high"] for c in w if c["high"] is not None]
    bad_cycles = sum(1 for c in w if c["duty"] is None)
    out.update(
        {
            "reference": {"vpp": ref_v, "irms": ref_i, "idd": ref_q},
            "stability": stab,
            "freq": {"f_out_hz": f_out, "pull_ppm": pull, "verdict": "incomplete",
                     "trap_bias_ppm": trap_rule_bias_ppm(f_out, fixture),
                     "detail": "the transient period carries the trapezoidal-rule bias of the "
                               "T/40 step; the unbiased indicator is the AC motional-plane root "
                               "(pull_ac_ppm)"},
            "p_xtal": {"lo_w": p_lo, "hi_w": p_hi, "value_w": fixture.r_m * ref_i["value"] ** 2,
                       "verdict": ceiling_verdict(p_lo, p_hi, LIMITS["p_xtal"], ref_i["bounded"])},
            "t90": {"verdict": t90, "at_0p9_hi_s": t90_hi, "at_0p9_lo_s": t90_lo,
                    "threshold_hi_v": 0.9 * ref_v["hi"], "threshold_lo_v": 0.9 * ref_v["lo"]},
            "settle": {"verdict": settle, "t_s": t_settle,
                       "detail": f"observed within the {T_END * 1e3:g} ms record"},
            "duty": {"mean": _mean(duties) if duties else None,
                     "min": min(duties) if duties else None, "max": max(duties) if duties else None,
                     "cycles_without_crossing": bad_cycles,
                     "verdict": "pass" if (duties and bad_cycles == 0 and duty_lo <= _mean(duties) <= duty_hi
                                           and duty_lo <= min(duties) and max(duties) <= duty_hi) else "fail"},
            "level": {"low_max_v": max(lows) if lows else None, "high_min_v": min(highs) if highs else None,
                      "verdict": "pass" if (lows and highs and max(lows) <= lev_lo * vdd
                                            and min(highs) >= lev_hi * vdd) else "fail"},
            "i_act": {"mean_a": ref_q["value"], "lo_a": ref_q["lo"], "hi_a": ref_q["hi"], "limit_a": i_act_limit,
                      "verdict": ceiling_verdict(ref_q["lo"], ref_q["hi"], i_act_limit, ref_q["bounded"])},
        }
    )
    return out


# ---------------------------------------------------------------------------
# Evidence record


ROWS = ("margin", "freq", "p_xtal", "t90", "settle", "duty", "level", "i_act", "i_off")


def point_summary(ac: dict, tran: dict, fixture: Fixture, condition: Condition) -> dict:
    """One flat, JSON-safe record per condition x fixture."""
    ref = tran.get("reference", {})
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
        "vpp_v": ref.get("vpp", {}).get("value"),
        "vpp_interval_v": [ref.get("vpp", {}).get("lo"), ref.get("vpp", {}).get("hi")],
        "irms_a": ref.get("irms", {}).get("value"),
        "p_xtal_uw": tran.get("p_xtal", {}).get("value_w", float("nan")) * 1e6 if tran.get("p_xtal") else None,
        "p_xtal_interval_uw": ([tran["p_xtal"]["lo_w"] * 1e6, tran["p_xtal"]["hi_w"] * 1e6]
                               if tran.get("p_xtal") else None),
        "t90_s": tran.get("t90", {}).get("at_0p9_hi_s"),
        "settle_s": tran.get("settle", {}).get("t_s"),
        "duty": tran.get("duty", {}).get("mean"),
        "duty_range": [tran.get("duty", {}).get("min"), tran.get("duty", {}).get("max")],
        "clk_low_max_v": tran.get("level", {}).get("low_max_v"),
        "clk_high_min_v": tran.get("level", {}).get("high_min_v"),
        "i_act_uA": tran.get("i_act", {}).get("mean_a", float("nan")) * 1e6 if tran.get("i_act") else None,
        "i_off_uA": tran.get("i_off", {}).get("mean_a", float("nan")) * 1e6 if tran.get("i_off") else None,
        "clk_off_max_v": tran.get("i_off", {}).get("clk_max_v"),
        "stability_ok": tran.get("stability", {}).get("ok"),
        "verdicts": {
            "margin": ac.get("verdict"),
            "freq": tran.get("freq", {}).get("verdict"),
            "p_xtal": tran.get("p_xtal", {}).get("verdict"),
            "t90": tran.get("t90", {}).get("verdict"),
            "settle": tran.get("settle", {}).get("verdict"),
            "duty": tran.get("duty", {}).get("verdict"),
            "level": tran.get("level", {}).get("verdict"),
            "i_act": tran.get("i_act", {}).get("verdict"),
            "i_off": tran.get("i_off", {}).get("verdict"),
        },
    }


def _fmt(value, spec=".3f", scale=1.0, unit=""):
    if value is None or value != value:
        return "n/a"
    return f"{value * scale:{spec}}{unit}"


def render_markdown(record: dict) -> str:
    points = record["points"]
    lines = [
        f"# DUT feasibility sweep -- {record['title']}",
        "",
        f"Record id: `{record['record_id']}`  ",
        f"Date (UTC): {record['date']}  ",
        f"Candidate: `{record['dut']}` at {record['dut_sha256']} (sha256 of the netlist)  ",
        f"PDK: gf180mcuD, open_pdks {record['pdk_version']}  ",
        f"Simulator: ngspice {record['ngspice_version']}  ",
        f"Git: {record['git']['commit']} ({'dirty' if record['git']['dirty'] else 'clean'})  ",
        f"Backend: {record['backend']}",
        "",
        "Append-only evidence. Measured values are compared with the proposed limits of",
        "spec/target-spec.md at draft e51a57f (operator ruling r45-d06); nothing was relaxed.",
        "A verdict is `pass`, `fail` or `incomplete` (the record cannot decide the row).",
        "",
        "## Method",
        "",
        "- **MARGIN** (AC): at the enabled bias with only the series motional branch removed,",
        "  `Z_osc = (V(XIN) - V(XOUT)) / I_test` for a floating test current into XIN returning",
        "  from XOUT, C_0 retained. `R_neg = -Re(Z_osc)` at the root of",
        "  `Im(Z_osc) + w L_m - 1/(w C_m) = 0`; limit `R_neg / 60 ohm >= 3`.",
        f"- **Transient**: EN-low operating point, 0.5 nA seed in the motional inductor, 10 ns EN",
        f"  ramp at t = 0, physical Q, {SAMPLES_PER_CYCLE} samples per cycle, trap rule with",
        f"  `tmax = T/{TMAX_PER_CYCLE}`. EN falls at {T_EN_FALL * 1e3:g} ms; standby window",
        f"  {T_OFF_LO * 1e6:g}-{T_OFF_HI * 1e6:g} us later. Steady state: the last {SS_CYCLES} cycles",
        f"  before EN falls (two adjacent {WINDOW_CYCLES}-cycle windows must agree within 0.1 %",
        "  in swing and RMS current and 1 ppm in period). The reference interval bounds the",
        "  remaining drift by the geometric decay of the last two 128-cycle window changes",
        "  plus three standard deviations of the last window's ripple; when the drift does not",
        "  resolve that way the interval is marked unbounded and its rows are `incomplete`.",
        "- **START**: 90 % of the reference swing held for 32 cycles; pass on the upper",
        "  reference, fail on the lower, else incomplete. Settling is reported within the",
        f"  {T_END * 1e3:g} ms record; the 10 ms criterion is `incomplete` when the record is too short.",
        "- **FREQ**: the CLK_OUT period of the transient reads low by the trapezoidal rule's",
        "  discrete-resonance bias of the T/40 step (about -2000 ppm; the trap-rule value is",
        "  tabulated per point as `trap_bias_ppm`), so the CLK pulling cannot decide the",
        "  +/-100 ppm row at this step and is `incomplete`; the AC motional-plane root",
        "  (`pull_ac_ppm`) is the unbiased indicator of the load pulling. The amplitude rows",
        "  carry the same rule's damping, about 0.2 % of the growth rate at this step.",
        "- **DRIVE**: `R_m I_m,rms^2` on the motional RMS interval. **I-ACT**: mean current of",
        "  the whole macro at the VDD feed over whole cycles. **DUTY / LEVEL**: per-cycle",
        "  0.5 VDD crossings of CLK_OUT into 50 fF. **I-OFF**: standby mean and CLK_OUT maximum.",
        "",
        "## Fixtures",
        "",
        "| Fixture | R_m (ohm) | C_0 (pF) | C_m (fF) | f_s (Hz) | L_m (H) | Q | rated C_L (pF) | C_ext/leg (pF) | pad/leg (pF) | leg to ground (pF) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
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
            "| Condition | MOS | R_neg (ohm) | margin | AC-root pull (ppm) | CLK pull (ppm) | swing Vpp (V) | I_m,rms (mA) | P_xtal (uW) | t90 (ms) | settle (ms) | duty % | CLK low/high (V) | I-ACT (uA) | I-OFF (nA) | CLK_OFF max (V) | Verdicts |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---|",
        ]
        for p in rows:
            v = p["verdicts"]
            marks = " ".join(f"{k}:{'P' if v.get(k) == 'pass' else 'F' if v.get(k) == 'fail' else 'I' if v.get(k) == 'incomplete' else '-'}" for k in ROWS)
            lines.append(
                f"| {p['condition']['id']} | {p['condition']['mos_section']} | {_fmt(p['r_neg_ohm'], '.1f')} | "
                f"{_fmt(p['margin'], '.2f')} | {_fmt(p['pull_ac_ppm'], '+.1f')} | {_fmt(p['pull_ppm'], '+.0f')} | {_fmt(p['vpp_v'], '.3f')} | "
                f"{_fmt(p['irms_a'], '.3f', 1e3)} | {_fmt(p['p_xtal_uw'], '.1f')} | {_fmt(p['t90_s'], '.3f', 1e3)} | "
                f"{_fmt(p['settle_s'], '.3f', 1e3)} | {_fmt(p['duty'], '.2f', 100)} | "
                f"{_fmt(p['clk_low_max_v'], '.3f')}/{_fmt(p['clk_high_min_v'], '.3f')} | {_fmt(p['i_act_uA'], '.0f')} | "
                f"{_fmt(p['i_off_uA'], '.1f', 1e3)} | {_fmt(p['clk_off_max_v'], '.3f')} | {marks} |"
            )
        lines.append("")
    lines += [
        "Verdict keys: MARGIN, FREQ, P_xtal (DRIVE), T90 (START 90 %), SETTLE, DUTY, LEVEL,",
        "I-ACT, I-OFF. `P` pass, `F` fail, `I` incomplete (the record cannot decide), `-` not applicable.",
        "",
        "## Worst cases and misses",
        "",
    ]
    for key, label, better in (
        ("margin", "smallest margin", min), ("pull_ac_ppm", "largest |AC-root pulling|", None),
        ("p_xtal_uw", "largest P_xtal", max), ("i_act_uA", "largest I-ACT", max),
        ("t90_s", "latest t90", max), ("duty", "duty furthest from 50 %", None),
    ):
        vals = [(abs(p[key] - 50) if key == "duty" else abs(p[key]) if key == "pull_ac_ppm" else p[key], p) for p in points if p.get(key) is not None]
        if not vals:
            continue
        val, p = (max(vals, key=lambda x: x[0]) if key != "margin" else min(vals, key=lambda x: x[0]))
        shown = p[key]
        lines.append(f"- {label}: {_fmt(shown, '.3g')} at {p['fixture']} {p['condition']['id']}")
    misses = {}
    for p in points:
        for row, verdict in p["verdicts"].items():
            if verdict in ("fail", "incomplete", "error") or verdict is None:
                misses.setdefault(verdict, []).append(f"{p['fixture']} {p['condition']['id']}: {row}")
    for verdict in ("fail", "incomplete", "error"):
        if verdict in misses:
            lines.append(f"- **{verdict}** ({len(misses[verdict])}): " + "; ".join(misses[verdict]))
    lines += [
        "",
        "## Environment",
        "",
        f"- Decks and per-point evidence: `corners/{record['record_id']}/`.",
        f"- Rerun: `python3 -m harness.dut compose` then `klt sim <request> --backend batch --wait-for-capacity 600`",
        "  (or `--backend local` with `PDK_ROOT` pointing at the gf180mcu install), then",
        "  `python3 -m harness.dut analyze <outdir> --decks <build dir>`.",
        f"- Model sections: MOS `{dict(MOS_SECTIONS)}` (typical / ff / ss / fs / sf), passives",
        f"  {list(PASSIVE_SECTIONS)}; statistical switches off (design.ngspice defaults).",
        f"- Raw waveforms are not committed; each point keeps its deck, log, the {SS_CYCLES}-cycle",
        "  steady-state record, the per-cycle envelope and the JSON summary.",
        "",
    ]
    return "\n".join(lines) + "\n"



# ---------------------------------------------------------------------------
# Collection and the command line


def _read(path: Path) -> str:
    return path.read_text(errors="replace") if path.is_file() else ""


def collect_unit(unit: dict, outdir: Path, fixtures: dict[str, Fixture]) -> tuple[dict, list[str]]:
    """Read one unit's evidence back: ``(summary or error, files to keep)``."""
    condition = next(c for c in CONDITIONS if c.id == unit["condition"])
    fixture = fixtures[unit["fixture"]]
    udir = outdir / unit["id"]
    log = _read(udir / "stdout.bin") + "\n" + _read(udir / "stderr.bin")
    if re.search(r"^\s*(Error|ERROR|Fatal|fatal error|doAnalyses:)", log, re.MULTILINE):
        return {"unit": unit["id"], "status": "error", "message": next(
            (l.strip() for l in log.splitlines() if re.match(r"^\s*(Error|ERROR|Fatal)", l)), "simulator error")}, []
    if unit["kind"] == "ac":
        out = _read(udir / OUT_NAME)
        if not out:
            return {"unit": unit["id"], "status": "error", "message": "no AC output"}, []
        return {"unit": unit["id"], "kind": "ac", **analyze_ac(out, fixture)}, [udir / OUT_NAME]
    ss = _read(udir / "ss.txt")
    result = {"unit": unit["id"], "kind": "tran", "fixture": fixture.name, "condition": condition.id,
              **analyze_tran(log, ss, fixture, condition.vdd, condition.nominal)}
    g = tran_geometry(fixture)
    envelope = parse_envelope(log, g["tstep"])
    keep = []
    env_path = udir / "envelope_decimated.txt"
    with env_path.open("w") as fh:
        fh.write("# per-cycle envelope every 32nd cycle and the last 1024 cycles: k t_end v_max v_min i_sq_mean\n")
        for k, e in enumerate(envelope):
            if k % 32 == 0 or k >= len(envelope) - 1024:
                fh.write(f"{e['k']} {e['t_end']!r} {e['v_max']!r} {e['v_min']!r} {e['irms_sq']!r}\n")
    keep.append(env_path)
    if ss:
        cols = parse_columns(ss, ("vd", "im", "clk", "idd"))
        cycles = per_cycle(cols["t"], cols["vd"], cols["im"], cols["idd"])
        clocks = clock_cycles(cols["t"], cols["clk"], condition.vdd)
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
                 backend: str, pdk_version: str, ngspice: str) -> Path:
    """Append-only record: reserve an id, copy the kept evidence into the
    bundle, write the Markdown exclusively, finalize the bundle."""
    import hashlib

    dut_text = "\n".join(load_dut(dut)) + "\n"
    git = git_provenance(REPO_ROOT)
    record_id, bundle = reserve_record_id(REPO_ROOT, EXPERIMENT_DIR, git=git)
    by_unit = {r["unit"]: r for r in results}
    points = []
    kept_paths = []
    for unit in units:
        r = by_unit.get(unit["id"], {"unit": unit["id"], "status": "error", "message": "unit missing from the report"})
        keep = r.pop("_keep", [])
        (bundle / f"{unit['id']}.json").write_text(json.dumps(r, indent=1, sort_keys=True, default=str) + "\n")
        for src in keep:
            dst = bundle / f"{unit['id']}.{src.name}"
            dst.write_bytes(src.read_bytes())
            kept_paths.append(dst.name)
    for fixture in fixtures.values():
        for condition in CONDITIONS:
            if not any(u["fixture"] == fixture.name and u["condition"] == condition.id for u in units):
                continue
            ac = by_unit.get(f"ac_{fixture.name}_{condition.id}", {})
            tran = by_unit.get(f"tran_{fixture.name}_{condition.id}", {})
            summary = point_summary(ac, tran, fixture, condition)
            summary["verdicts"] = {k: (v if v is not None else "error") for k, v in summary["verdicts"].items()}
            if ac.get("status") == "error":
                summary["verdicts"]["margin"] = "error"
            if tran.get("status") == "error":
                for row in summary["verdicts"]:
                    if row != "margin" and summary["verdicts"][row] is None:
                        summary["verdicts"][row] = "error"
            points.append(summary)
    record = {
        "record_id": record_id,
        "title": f"{dut}, {' and '.join(fixtures)} fixture{'s' if len(fixtures) > 1 else ''}, "
                 f"{len(units) // 2} condition{'s' if len(units) // 2 != 1 else ''}",
        "date": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "dut": dut,
        "dut_sha256": hashlib.sha256(dut_text.encode()).hexdigest(),
        "pdk_version": pdk_version,
        "ngspice_version": ngspice,
        "git": git,
        "backend": backend,
        "fixtures": {k: f.as_dict() for k, f in fixtures.items()},
        "points": points,
    }
    (bundle / "record.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    for unit in units:
        (bundle / unit["deck"]).write_text(Path(unit["_deck_dir"], unit["deck"]).read_text())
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
    return sources.read_text().splitlines()[0].strip() if sources.is_file() else "unknown"


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os

    parser = argparse.ArgumentParser(prog="harness.dut", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("compose", help="write the decks and the klt sim deck-list request")
    p.add_argument("--out", default=str(EXPERIMENT_DIR / "_build"))
    p.add_argument("--dut", default="pierce_osc_v1")
    p.add_argument("--fixtures", default="N,H")
    p.add_argument("--conditions", default="nominal+24", help="nominal+24, nominal, or <mos>_<t>c_<v>v ids")
    p.add_argument("--backend", default="batch")
    p.add_argument("--max-workers", type=int, default=4)
    p.add_argument("--full-grid", action="store_true",
                   help="N and H at every condition (default: N at every condition, H at nominal only)")
    a = sub.add_parser("analyze", help="collect a klt sim outdir into an append-only record")
    a.add_argument("outdir")
    a.add_argument("--decks", required=True, help="the compose --out directory holding the request")
    a.add_argument("--report", default="", help="the klt report.json (for the environment block)")
    a.add_argument("--backend", default="batch")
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
        if not args.full_grid and "H" in fixtures:
            units = compose(out, conditions, {"N": fixtures["N"]}, args.dut) if "N" in fixtures else []
            units += compose(out, [NOMINAL], {"H": fixtures["H"]}, args.dut)
        else:
            units = compose(out, conditions, fixtures, args.dut)
        request = klt_request(units, backend=args.backend, max_workers=args.max_workers)
        for unit in units:
            unit["_deck_dir"] = str(out)
        request_path = out / "request.json"
        request_path.write_text(json.dumps(request, indent=1) + "\n")
        (out / "units.json").write_text(json.dumps({"dut": args.dut, "units": units}, indent=1) + "\n")
        print(f"wrote {len(units)} decks and {request_path}")
        return 0
    manifest = json.loads((Path(args.decks) / "units.json").read_text())
    units, dut = manifest["units"], manifest["dut"]
    names = sorted({u["fixture"] for u in units})
    fixtures = {n: FIXTURES[n] for n in names}
    report = json.loads(Path(args.report).read_text()) if args.report and Path(args.report).is_file() else {}
    results = []
    for unit in units:
        result, keep = collect_unit(unit, Path(args.outdir), fixtures)
        result["_keep"] = keep
        results.append(result)
        print(f"{unit['id']}: {result.get('status')} {result.get('message', '')}")
    env = report.get("environment", {}) if report else {}
    remote = env.get("remote", {}) if isinstance(env, dict) else {}
    stamp = ((remote.get("worker_environment") or {}).get("pdk") or {}).get("version") or pdk_stamp()
    path = write_record(results, units, fixtures, dut, backend=args.backend, pdk_version=stamp,
                        ngspice=env.get("engine_version") or ngspice_version_safe())
    print(f"wrote {path}")
    return 0


def ngspice_version_safe() -> str:
    try:
        from .runner import ngspice_version

        return ngspice_version()
    except Exception:  # pragma: no cover - simulator optional for analysis
        return "unknown"


if __name__ == "__main__":
    raise SystemExit(main())
