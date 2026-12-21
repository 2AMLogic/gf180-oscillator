"""Noise measurement flow: PHASE-NOISE and PERIOD-JITTER of CLK_OUT (issue #6).

The contract is the pinned specification draft ``e51a57f`` (``spec/target-spec.md``,
section "Noise measurements"), measured on the buffered clock into 50 fF:

PHASE-NOISE   one-sided phase PSD ``S_phi`` of the CLK_OUT fundamental at +10 kHz,
              reported as ``L = 10 log10(S_phi / 2)`` in dBc/Hz, limit -130 dBc/Hz.
              Estimated from a noise-enabled transient by phase demodulation: the
              carrier (from the interpolated half-supply crossings) is mixed to DC,
              low-pass filtered, and the PSD at the offset is averaged over at
              least 20 independent Hann-windowed spectra of at most 1 kHz
              equivalent noise bandwidth (ENBW). A record too short for either
              condition leaves the row incomplete.
PERIOD-JITTER the 50 fF output is observed through an ideal unity-DC-gain
              single-pole 200 MHz measurement filter, 10,001 successive rising
              half-supply crossings are interpolated and the sample standard
              deviation (n-1) of the 10,000 adjacent periods is reported in ps,
              limit 10 ps RMS. A noiseless record cannot establish the row.

Conventions this module fixes:

* ``crossings`` are linear interpolations between samples that straddle the
  level, as in :mod:`harness.measure`.
* The measurement filter is the exact response of ``H(s) = 1 / (1 + s / w_c)`` to
  the piecewise-linear input formed by the samples (:func:`single_pole`). The
  decks also build it from ideal elements (``filter_lines``) so the simulator
  applies it before the crossings are interpolated.
* The phase PSD is one-sided, in rad^2/Hz. The demodulator rejects the
  mixer images and clock harmonics on the input grid before reducing the
  sample rate. A linear trend is removed
  from each segment's phase before windowing: a carrier estimate error is a
  frequency offset, not phase noise.
* The ENBW condition is on the spectral estimate: a Hann periodogram of a
  segment of length ``T`` has ENBW ``1.5 / T``. Each segment contributes one density at the exact
  offset. The estimate compensates for the demodulator filters' power gain
  at that frequency.

Simulator facts this flow was built against (recorded under
``sim/noise-qualification``): ngspice-47 has no ``pss``, and its device noise
(BSIM4 thermal and flicker) is evaluated only by the AC ``.noise`` analysis.
Its noise-enabled transient is the ``TRNOISE(NA NT ...)`` independent source:
Gaussian samples of RMS ``NA`` spaced by ``NT``, with low-frequency one-sided
PSD ``2 * NA^2 * NT`` (:func:`trnoise_psd`), calibrated by
the Johnson-noise ``kT / C`` control. Open-source Xyce 7.10 has neither
oscillator noise nor a transient noise analysis.

A record below the conservative numerical threshold ``NUMERICAL_FLOOR``
cannot establish the phase-noise row. The anti-alias filter initialization
interval is excluded before the independent measurement segments are counted.
"""
from __future__ import annotations

import cmath
import itertools
import math
import re
from pathlib import Path

from . import dut, spice
from .measure import crossings

K_B = 1.380649e-23
T_ABS = 273.15
OFFSET = 10e3
L_LIMIT = -130.0
ENBW_MAX = 1e3
MIN_SPECTRA = 20
FILTER_FC = 200e6
CROSSINGS = 10_001
JITTER_LIMIT = 10e-12
PHASE_PLANT = 2e-12
JITTER_PLANT = 20e-12
CONVERGENCE = 0.05
HANN_ENBW = 1.5
POLES = 4
FD_FILTER = 0.3
NOISELESS_PS = 1e-6
MIX_POLES = 6
MIX_FILTER = 0.125
FILTER_SETTLE_TAU = 40
PLANTED_EXPORT_PER_CYCLE = 16
EXPORT_PER_CYCLE = 100
NUMERICAL_FLOOR = -160.0
SEED = 20261221


def thermal_psd(r: float, temp_c: float) -> float:
    """One-sided thermal noise PSD of a resistance, 4 k T R in V^2/Hz."""
    return 4.0 * K_B * (T_ABS + temp_c) * r


def trnoise_psd(na: float, nt: float) -> float:
    """Low-frequency one-sided PSD of ``TRNOISE(NA NT 0 0)`` in V^2/Hz (or A^2/Hz)."""
    return 2.0 * na * na * nt


def trnoise_na(psd: float, nt: float) -> float:
    """RMS amplitude of a white ``TRNOISE`` source with the given one-sided PSD."""
    return math.sqrt(psd / (2.0 * nt))


def single_pole(t: list[float], y: list[float], fc: float) -> list[float]:
    """Exact unity-DC-gain single-pole (corner ``fc``) response to the
    piecewise-linear input ``(t, y)``; the output starts on the input."""
    w = 2.0 * math.pi * fc
    out = [y[0]]
    x = y[0]
    for i in range(len(t) - 1):
        dt = t[i + 1] - t[i]
        e = math.exp(-w * dt)
        slope = (y[i + 1] - y[i]) / dt
        x = e * x + y[i] * (1.0 - e) + slope * (dt - (1.0 - e) / w)
        out.append(x)
    return out


def rising_crossings(t: list[float], y: list[float], level: float,
                     count: int = CROSSINGS) -> list[float]:
    """The last ``count`` successive rising crossings of ``level``. Fewer is an
    error: a missing required crossing cannot be replaced."""
    edges = crossings(t, y, level, rising=True)
    if len(edges) < count:
        raise ValueError(f"need {count} rising crossings, found {len(edges)}")
    return edges[-count:]


def period_jitter(edge_times: list[float]) -> dict:
    """Sample standard deviation of the adjacent periods, in ps."""
    periods = [b - a for a, b in itertools.pairwise(edge_times)]
    n = len(periods)
    mean = sum(periods) / n if n else float("nan")
    var = sum((p - mean) ** 2 for p in periods) / (n - 1) if n >= 2 else float("nan")
    return {"periods": n, "mean_period_s": mean, "rms_ps": math.sqrt(var) * 1e12}


def unwrap_phase(values: list[complex]) -> list[float]:
    out = [cmath.phase(values[0])]
    for value in values[1:]:
        p = cmath.phase(value)
        while p - out[-1] > math.pi:
            p -= 2.0 * math.pi
        while p - out[-1] < -math.pi:
            p += 2.0 * math.pi
        out.append(p)
    return out


GRID_RTOL = 1e-3


def uniform_step(t: list[float], rtol: float = GRID_RTOL) -> float:
    """Sample step of a uniformly sampled record. The demodulator and the PSD
    reader advance a phasor or a bin by one mean step per sample, so a record on
    an adaptive or irregular grid is rejected rather than silently mis-measured.
    Every sample must lie within ``rtol`` of a step from the ideal uniform line
    (so a slow timing wander is caught, not only a step-to-step change); that
    tolerance also covers the rounding of exported times."""
    if len(t) < 2:
        raise ValueError("need at least two samples")
    step = (t[-1] - t[0]) / (len(t) - 1)
    if step <= 0.0 or any(abs(x - (t[0] + i * step)) > rtol * step for i, x in enumerate(t)):
        raise ValueError("record is not on a uniform time grid (export with .options interp or resample)")
    return step


def _hann(n: int) -> list[float]:
    return [0.5 - 0.5 * math.cos(2.0 * math.pi * i / n) for i in range(n)]


def _segment_psd(detrended: list[float], window: list[float], fs: float, frequency: float) -> float:
    """One-sided Hann periodogram evaluated at a single positive frequency."""
    rot = cmath.exp(-2j * math.pi * frequency / fs)
    phasor = 1 + 0j
    acc = 0j
    for value, weight in zip(detrended, window):
        acc += value * weight * phasor
        phasor *= rot
    return 2.0 * abs(acc) ** 2 / (fs * sum(w * w for w in window))


def _detrend(values: list[float]) -> list[float]:
    n = len(values)
    sx = n * (n - 1) / 2.0
    sxx = (n - 1) * n * (2 * n - 1) / 6.0
    sp = sum(values)
    sxp = sum(i * v for i, v in enumerate(values))
    slope = (n * sxp - sx * sp) / (n * sxx - sx * sx)
    icpt = (sp - slope * sx) / n
    return [v - icpt - slope * i for i, v in enumerate(values)]


def _mix(t: list[float], y: list[float], carrier: float, t_ref: float, blocks: int) -> tuple[list[complex], float]:
    """Complex envelope filtered on the input grid, then decimated.

    The RF band-pass reduces broadband noise around the clock harmonics.
    Mixing moves the fundamental to DC and the other components to multiples
    of the carrier, including -2 f0 and +/-4 f0. Reject all of them before
    downsampling: rounding the half-period to whole samples would otherwise
    fold detuned harmonics into the phase-noise measurement band.
    """
    n = len(t)
    dt = uniform_step(t)
    if carrier * dt > 0.125 * (1.0 + 1e-9):
        raise ValueError("fewer than 8 samples per carrier cycle")
    mean = sum(y) / n
    step = cmath.exp(-2j * math.pi * carrier * dt)
    phasor = cmath.exp(-2j * math.pi * carrier * (t[0] - t_ref))
    a_lp = math.exp(-2.0 * math.pi * carrier * dt)
    a_hp = math.exp(-2.0 * math.pi * (carrier / 2.0) * dt)
    a_mix = math.exp(-2.0 * math.pi * MIX_FILTER * carrier * dt)
    hp = [0.0] * POLES
    hp_prev = [0.0] * POLES
    pre = [0.0] * POLES
    baseband = [0j] * MIX_POLES
    out: list[complex] = []
    for k, value in enumerate(y):
        v = value - mean
        for j in range(POLES):
            hp[j] = a_hp * (hp[j] + v - hp_prev[j])
            hp_prev[j] = v
            v = hp[j]
        for j in range(POLES):
            pre[j] = a_lp * pre[j] + (1.0 - a_lp) * (v if j == 0 else pre[j - 1])
        m = pre[-1] * phasor
        phasor *= step
        for j in range(MIX_POLES):
            baseband[j] = a_mix * baseband[j] + (1.0 - a_mix) * m
            m = baseband[j]
        if (k + 1) % blocks == 0:
            out.append(m)
    return out, 1.0 / (blocks * dt)


def phase_noise(t: list[float], y: list[float], level: float, offset: float = OFFSET,
                enbw_max: float = ENBW_MAX, min_spectra: int = MIN_SPECTRA) -> dict:
    """One-sided phase PSD of the fundamental at ``offset`` by demodulation.

    ``spectra`` is the number of independent (non-overlapping) segments
    averaged. ``qualified`` is false when the ENBW exceeds ``enbw_max`` or
    fewer than ``min_spectra`` segments fit; the row then stays incomplete.
    """
    if len(t) != len(y):
        raise ValueError("need equal-length time and voltage records")
    result = {
        "carrier_hz": math.nan, "offset_hz": offset, "enbw_hz": math.nan,
        "segment_s": math.nan, "spectra": 0, "qualified": False,
        "s_phi": math.nan, "l_dbc_hz": math.nan, "bins": 0,
    }
    if len(t) < 2:
        return result
    dt = uniform_step(t)
    edges = crossings(t, y, level, rising=True)
    if len(edges) < 3:
        return result
    carrier = (len(edges) - 1) / (edges[-1] - edges[0])
    blocks = max(1, round(0.5 / (carrier * dt)))
    mixed, fb = _mix(t, y, carrier, edges[0], blocks)
    fd = 10.0 * offset
    dec = max(1, round(fb / fd))
    fs = fb / dec
    # Pre-decimation low-pass: POLES identical poles at FD_FILTER * f_d. It only
    # has to keep the images above f_d / 2 out of the band; its known response at
    # the offset is divided back out, so it does not shape the estimate.
    fc = FD_FILTER * fs
    alpha = math.exp(-2.0 * math.pi * fc / fb)
    state = [0j] * POLES
    decimated: list[complex] = []
    for k, value in enumerate(mixed):
        for j in range(POLES):
            state[j] = alpha * state[j] + (1.0 - alpha) * (value if j == 0 else state[j - 1])
        if (k + 1) % dec == 0:
            decimated.append(state[-1])
    # Exclude the initialization transient of both cascaded anti-alias
    # filters. Forty time constants per stage settle even the six-pole mixer
    # filter below the numerical phase floor.
    settle_s = FILTER_SETTLE_TAU / (2.0 * math.pi) * (1.0 / (MIX_FILTER * carrier) + 1.0 / fc)
    decimated = decimated[math.ceil(settle_s * fs):]
    # Leave one sample of bandwidth margin for the measured demodulator response.
    n_seg = max(3, math.ceil(HANN_ENBW * fs / enbw_max) + 1)
    spectra = len(decimated) // n_seg
    result.update(carrier_hz=carrier, enbw_hz=HANN_ENBW * fs / n_seg,
                  segment_s=n_seg / fs, spectra=spectra)
    if spectra < 1 or offset >= fs / 2:
        return result
    window = _hann(n_seg)
    total = 0.0
    for s in range(spectra):
        seg = decimated[s * n_seg:(s + 1) * n_seg]
        total += _segment_psd(_detrend(unwrap_phase(seg)), window, fs, offset)
    s_phi = total / spectra
    # Correct the discrete one-pole power response for each anti-alias stage.
    a_mix = math.exp(-2.0 * math.pi * MIX_FILTER * carrier * dt)
    s_phi *= (1.0 + 4.0 * a_mix * (math.sin(math.pi * offset * dt) / (1.0 - a_mix)) ** 2) ** MIX_POLES
    s_phi *= (1.0 + 4.0 * alpha * (math.sin(math.pi * offset / fb) / (1.0 - alpha)) ** 2) ** POLES
    result.update(
        s_phi=s_phi, l_dbc_hz=10.0 * math.log10(s_phi / 2.0) if s_phi > 0.0 else -math.inf, bins=1,
        qualified=result["enbw_hz"] <= enbw_max * (1.0 + 1e-9) and spectra >= min_spectra,
    )
    return result


def voltage_psd(t: list[float], y: list[float], freqs: list[float], n_seg: int) -> dict[float, float]:
    """Average Hann periodograms of non-overlapping, uniformly sampled segments.
    Map each frequency to the nearest bin, with bin 1 as the minimum."""
    if n_seg < 2 or len(t) != len(y) or len(y) < n_seg:
        raise ValueError("need equal-length time and voltage records with a full segment of at least two samples")
    fs = 1.0 / uniform_step(t)
    window = _hann(n_seg)
    bins = {f: max(1, round(f * n_seg / fs)) for f in freqs}
    total = dict.fromkeys(bins.values(), 0.0)
    count = len(y) // n_seg
    for s in range(count):
        seg = _detrend(y[s * n_seg:(s + 1) * n_seg])
        for b in total:
            total[b] += _segment_psd(seg, window, fs, b * fs / n_seg)
    return {f: total[b] / count for f, b in bins.items()}


def check_phase_noise(l_dbc_hz: float, qualified: bool, limit: float = L_LIMIT,
                      numerical_floor: float = NUMERICAL_FLOOR, *, enabled: bool = False) -> str:
    """A transient requires affirmative noise-enable evidence to establish the row."""
    if not enabled or not qualified or not math.isfinite(l_dbc_hz) or l_dbc_hz < numerical_floor:
        return "incomplete"
    return "pass" if l_dbc_hz <= limit else "fail"


def noise_enabled(deck: str) -> bool:
    """Effective TRNOISE setting for the transient in a straight-line deck.

    Generated decks explicitly unset ngspice's global notrnoise flag before
    executing tran. A set/unset in the control block takes effect in command
    order; commands after the transient cannot retroactively change its noise.
    """
    has_source = False
    disabled = False
    transient_disabled = None
    in_control = False
    for raw in deck.splitlines():
        line = re.split(r";|\s\$", raw, maxsplit=1)[0].strip().lower()
        if not line or line.startswith("*"):
            continue
        fields = line.split()
        command = fields[0]
        if command == ".control":
            in_control = True
        elif command == ".endc":
            in_control = False
        elif in_control:
            if command == "set" and re.search(r"\snotrnoise(?:\s|=|$)", line):
                disabled = True
            elif command == "unset" and ("notrnoise" in fields[1:] or "*" in fields[1:]):
                disabled = False
            elif command in ("tran", "run"):
                transient_disabled = disabled
        elif command.startswith(("v", "i")):
            # SPICE scale factors are positive, so the numeric part alone
            # determines whether the white-noise amplitude is above zero.
            match = re.search(r"\btrnoise\(\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)[a-z]*(?=[\s,)])", line)
            if match and float(match[1]) > 0.0:
                has_source = True
    effective_disabled = disabled if transient_disabled is None else transient_disabled
    return has_source and not effective_disabled


def phase_row(t: list[float], y: list[float], deck: str, level: float, limit: float = L_LIMIT) -> dict:
    """PHASE-NOISE of a clock exported by the supplied straight-line transient deck."""
    result = phase_noise(t, y, level)
    result["spectra_qualified"] = result.pop("qualified")
    result["noise_enabled"] = noise_enabled(deck)
    result["status"] = check_phase_noise(
        result["l_dbc_hz"], result["spectra_qualified"], limit, enabled=result["noise_enabled"],
    )
    return result


def check_period_jitter(rms_ps: float, periods: int, enabled: bool, limit: float = JITTER_LIMIT * 1e12) -> str:
    """Row status. Only a noise-enabled run with the full ``CROSSINGS - 1`` adjacent
    periods can establish the row: interpolation error alone gives a nonzero RMS
    on a noiseless periodic clock."""
    if not enabled or periods < CROSSINGS - 1 or not math.isfinite(rms_ps) or rms_ps < NOISELESS_PS:
        return "incomplete"
    return "pass" if rms_ps <= limit else "fail"


def jitter_row(t: list[float], y: list[float], deck: str, level: float, limit: float = JITTER_LIMIT * 1e12) -> dict:
    """PERIOD-JITTER of the filtered clock from a straight-line transient deck.

    Use the last 10,001 rising crossings when available. Shorter records
    report their observed period count and remain incomplete.
    """
    edges = crossings(t, y, level, rising=True)
    result = period_jitter(edges[-CROSSINGS:])
    result["noise_enabled"] = noise_enabled(deck)
    result["status"] = check_period_jitter(result["rms_ps"], result["periods"], result["noise_enabled"], limit)
    return result


def relative_change(a: float, b: float) -> float:
    """Change between two settings as a fraction of the larger."""
    return abs(b - a) / max(abs(a), abs(b))


def filter_lines(inp: str = "clk", out: str = "clkf") -> list[str]:
    """Ideal unity-DC-gain single-pole measurement filter from ideal elements."""
    c = 1.0 / (2.0 * math.pi * FILTER_FC)
    return [
        f"Ein nin 0 {inp} 0 1",
        "Rf nin nf 1",
        f"Cf nf 0 {c!r}",
        f"E{out} {out} 0 nf 0 1",
    ]


def crystal_noise_lines(fixture: dut.Fixture, temp_c: float, nt: float) -> list[str]:
    """The harness crystal with the motional resistor's thermal noise: a white
    ``TRNOISE`` voltage source of one-sided PSD ``4 k T R_m`` in series with ``Rm``."""
    na = trnoise_na(thermal_psd(fixture.r_m, temp_c), nt)
    return [
        f"Lm xin n1 {fixture.l_m!r} ic=0",
        f"Cm n1 n2 {fixture.c_m!r}",
        f"Vnrm n2 nrm DC 0 TRNOISE({na!r} {nt!r} 0 0)",
        f"Rm nrm xout {fixture.r_m!r}",
        f"C0 xin xout {fixture.c_0!r}",
        f"Iseed n1 xin PWL(0 {dut.I_SEED!r} {dut.T_RELEASE!r} 0)",
    ]


def _control(extra: list[str], tran: str, exports: list[str], seed: int) -> list[str]:
    return [
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1",
        "set wr_singlescale", f"setseed {seed}", "unset notrnoise", *extra, f"tran {tran}", *exports, ".endc", ".end", "",
    ]


def johnson_deck(r: float, c: float, nt: float, t_end: float, temp_c: float, seed: int = SEED) -> str:
    """``kT / C`` known answer: the TRNOISE source calibrated to ``4 k T R`` must
    charge ``C`` to variance ``k T / C`` and show that PSD at low frequency."""
    na = trnoise_na(thermal_psd(r, temp_c), nt)
    return "\n".join([
        "* Johnson noise of R in C via TRNOISE -- GENERATED by sim/harness/noise.py",
        f"Vn n1 0 DC 0 TRNOISE({na!r} {nt!r} 0 0)",
        f"Rn n1 n3 {r!r}",
        f"Cn n3 0 {c!r}",
        f".temp {temp_c!r}",
        *_control([], f"{nt / 2!r} {t_end!r} 0 {nt!r} uic",
                  ["linearize v(n3) v(n1)", "wrdata ktc.txt v(n3) v(n1)"], seed),
    ])


def planted_phase_deck(s_phi: float, f0: float, vdd: float, nt: float, t_end: float, seed: int = SEED) -> str:
    """The specification's planted PHASE-NOISE control: an ideal clock whose
    phase has one-sided PSD ``s_phi`` well below the carrier. As in the hermetic
    control, four poles at f0/4 band-limit the phase modulation before mixing,
    so noise around twice the carrier cannot masquerade as baseband phase noise."""
    na = math.sqrt(s_phi / (2.0 * nt))
    # Buffered unity-gain RC sections keep the planted phase PSD flat around
    # the measurement offset without injecting wideband phase modulation.
    c = 1.0 / (2.0 * math.pi * (f0 / 4.0))
    phase_filter = []
    for i in range(POLES):
        inp = "nk" if i == 0 else f"np{i}"
        phase_filter.extend([
            f"Epn{i} nb{i} 0 {inp} 0 1",
            f"Rpn{i} nb{i} np{i + 1} 1",
            f"Cpn{i} np{i + 1} 0 {c!r}",
        ])
    # Leave margin for the carrier estimated from noisy, interpolated edges.
    tstep = 1.0 / (PLANTED_EXPORT_PER_CYCLE * f0)
    return "\n".join([
        "* Planted white phase noise on an ideal clock -- GENERATED by sim/harness/noise.py",
        f"Vwn nk 0 DC 0 TRNOISE({na!r} {nt!r} 0 0)",
        *phase_filter,
        f"Bosc out 0 V = {vdd / 2!r} + {vdd / 2!r}*sin(2*pi*{f0!r}*time + V(np{POLES}))",
        ".options interp",
        *_control([], f"{tstep!r} {t_end!r} 0 {min(nt, tstep / 4.0)!r}",
                  ["wrdata pn.txt v(out)"], seed),
    ])


def dut_noise_deck(condition: dut.Condition, fixture: dut.Fixture, dut_lines: list[str], nt: float,
                   t_end: float, tmax_per_cycle: int = 40, seed: int = SEED) -> str:
    """Noise-enabled transient of the candidate: the harness DUT deck of
    ``sim/harness/dut.py`` with EN held high, the motional-resistor noise source
    and the 200 MHz measurement filter on CLK_OUT (50 fF). The export grid is
    ``EXPORT_PER_CYCLE`` samples per nominal period."""
    tstep = fixture.t_cycle / EXPORT_PER_CYCLE
    return "\n".join([
        f"* pierce_osc noise {fixture.name} {condition.id} -- GENERATED by sim/harness/noise.py",
        (
            f"* dut=pierce_osc_v1 mos={dut.MOS_SECTIONS[condition.process]} "
            f"passives={','.join(dut.PASSIVE_SECTIONS)} nt={nt!r}"
        ),
        *dut.model_lines(condition),
        f".param vdd_val={condition.vdd!r}",
        *dut_lines,
        "VDD vdd 0 {vdd_val}",
        f"VEN en 0 PWL(0 0 {dut.T_RAMP!r} {{vdd_val}} {t_end!r} {{vdd_val}})",
        "X1 vdd 0 xin xout en clk pierce_osc_v1",
        *crystal_noise_lines(fixture, condition.temp_c, nt),
        *dut.load_lines(fixture),
        "Rload clk 0 1e9",
        *filter_lines(),
        ".options method=trap interp",
        *_control(["op", "print v(vdd)"],
                  f"{tstep!r} {t_end!r} 0 {fixture.t_cycle / tmax_per_cycle!r}",
                  ["wrdata clk.txt v(clk) v(clkf)"], seed),
    ])


def device_noise_deck(model: str, w: float, length: float, vgs: float, vds: float, temp_c: float,
                      section: str = "typical", seed: int = SEED) -> str:
    """AC ``.noise`` of one GF180 device at one bias. The drain bias source clamps
    the drain voltage, so the output is the drain *current* through a noiseless
    1 ohm transimpedance (``Hs``): ``onoise`` is then A/sqrt(Hz) numerically. The
    export carries the total and the thermal (``id``) and flicker (``1overf``)
    components."""
    return "\n".join([
        f"* GF180 {model} AC noise at one bias -- GENERATED by sim/harness/noise.py",
        f'.include "{dut.PDK_LIB}/design.ngspice"',
        f'.lib "{dut.PDK_LIB}/sm141064.ngspice" {section}',
        f".temp {temp_c!r}",
        "Vg g 0 {vgs_val}",
        "Vd d 0 {vds_val} AC 1",
        "Hs out 0 Vd 1",
        f"M1 d g 0 0 {model} w={w!r} l={length!r}",
        ".param vgs_val=" + repr(vgs) + " vds_val=" + repr(vds),
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale",
        "op", "print @m1[gm] @m1[id] @m1[vdsat]",
        "noise v(out) vd dec 4 1e2 1e7 1", "setplot noise1",
        "wrdata devn.txt onoise_spectrum onoise.m1.id onoise.m1.1overf",
        ".endc", ".end", "",
    ])


def parse_wrdata(path: Path | str) -> tuple[list[float], list[list[float]]]:
    """Read one shared scale followed by all voltages. The behavioural benches
    in :mod:`harness.spice` export a separate scale before each voltage."""
    scale: list[float] = []
    cols: list[list[float]] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) < 2:
                continue
            scale.append(float(parts[0]))
            for i, token in enumerate(parts[1:]):
                if i >= len(cols):
                    cols.append([])
                cols[i].append(float(token))
    return scale, cols


def run_deck(deck: str, directory: Path, name: str, timeout: float = 1800.0) -> tuple[Path, str]:
    """Write ``name.sp`` and run it with ``ngspice -b`` in ``directory`` (one
    unit, local); returns the deck path and log. Raises ``spice.BenchError``
    on a failed run or a missing wrdata export."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.sp"
    path.write_text(deck)
    outputs = []
    for line in deck.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0].lower() == "wrdata":
            outputs.append(directory / fields[1])
    return path, spice.run_batch(path, outputs, timeout)
