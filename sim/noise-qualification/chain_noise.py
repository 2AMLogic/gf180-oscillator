"""The noise the output chain adds to the clock, with sources that follow the
switching of their instances (README section 27).

The candidate's decks give every source the period average of its device's
noise, from biases sampled at ``T/40``. The chain's own edges are shorter than
that sample. Driven by the recorded crystal node (``chain-drive.json``), the
chain is a periodically excited circuit whose noise can be measured over the
period and followed. Both commands run on this host:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/chain_noise.py profiles

measures the noise of the ten instances at 136 biases along the period, 42 ps
apart inside the clock edges, and writes ``chain-profiles.json`` (one short
transient and one noise map, about two minutes).

    ... chain_noise.py sensitivity

computes the noise of the clock without a random record: the 1/f phase noise
at +10 kHz from the shift of the edges under a constant drain current in one
instance at a time, and the period RMS and thermal phase noise from the shifts
under a short pulse at every phase of the period. It also gives the gain with
which an export grid reads a small shift (about two minutes).
``chain_deck`` is the transient with random sources that ``edge_steps.py`` runs.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Callable
from pathlib import Path

import settled_records as base
from harness import noise

BUILD = base.BUILD.with_name("chain")
PROFILES = base.HERE / "chain-profiles.json"
# The grid of the chain's bias record, per period, and the samples whose noise
# is measured: every T/40 of the older map, and closer where a node of the
# chain moves (samples 0 to 205 and 1340 to 1472).
PROFILE_GRID = 2000
PROFILE_SAMPLES = sorted({*range(0, PROFILE_GRID + 1, 50), *range(0, 90, 5), *range(90, 150, 2), *range(150, 205, 5),
                          *range(1340, 1414, 5), *range(1414, 1472, 2)})
MODES = ("cyclo", "stationary")
# Maximum steps per cycle of the chain's decks and their ``trtol``: that of the
# phase decks, and a quarter of every step.
TRTOL = {200: 0.25, 800: 0.015625}


def drive() -> tuple[list[float], list[float]]:
    recorded = json.loads((base.HERE / "chain-drive.json").read_text())
    return recorded["t"], recorded["xout"]


def period_averages() -> dict[str, dict]:
    """The source record of every instance the candidate's decks use, by name."""
    return {d["name"]: d for d in json.loads((base.HERE / "switching-sources.json").read_text())["devices"]}


def chain_deck(mode: str, realization: int, cycles: int = base.PHASE_CYCLES, steps: int = 200) -> str:
    """The output chain with the sources of the candidate's phase deck of this
    realization, stationary or following the measured profiles; the hold is
    theirs at any step."""
    dut, seeded = base.dut, base.seeded_pair
    lines = dut.load_dut()
    injection = seeded.device_injection(lines, base.HOLD_S[200], realization * noise.REALIZATION_STRIDE, dense=True)
    records = [s for s in injection.sources if s.get("device") in noise.BUFFER_DEVICES]
    profiles = None
    if mode == "cyclo":
        recorded = json.loads(PROFILES.read_text())
        profiles = {name: {"phase": recorded["phase"], **entry} for name, entry in recorded["devices"].items()}
    return noise.buffer_deck(dut.NOMINAL, dut.FIXTURES["N"], lines, *drive(), records, steps,
                             base.HOLD_S[200], cycles, profiles=profiles, export_per_cycle=steps,
                             solver={"trtol": TRTOL[steps]}, save_exports=True, drive_table=True, **seeded.QUIET)


def quiet_chain(grid: int = PROFILE_GRID, **options) -> str:
    """The output chain without a source, at ``grid`` steps and exported
    samples per period."""
    dut = base.dut
    return noise.buffer_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), *drive(), [], grid,
                             base.HOLD_S[200], 10, export_per_cycle=grid, **options)


def with_control(deck: str, sources: list[str], control: list[str], digits: int) -> str:
    """``deck`` with more ``sources`` and the ``control`` block replaced."""
    return "\n".join([deck[:deck.index(".control")].rstrip("\n"), *sources, ".control", f"set numdgt={digits}",
                      "set noaskquit", "set num_threads=1", "set wr_singlescale", *control, ".endc", ".end", ""])


def digest(text: str) -> str:
    return noise.hashlib.sha256(text.encode()).hexdigest()[:16]


def profile_decks() -> tuple[str, Callable[[list[float], list[list[float]]], str]]:
    """The noiseless chain whose last period the biases are read from, and
    the noise map of its instances as a function of that record."""
    devices = noise.buffer_devices(base.dut.load_dut())
    nodes = tuple(sorted({dev[key] for dev in devices for key in "dgsb"} - {"0"}))
    record = quiet_chain(solver={"trtol": TRTOL[200]}, export_nodes=nodes)

    def noise_map(t: list[float], columns: list[list[float]]) -> str:
        biases = noise.switching_biases(devices, nodes, t, columns, PROFILE_GRID + 1)
        sampled = [[points[k] for k in PROFILE_SAMPLES] for points in biases]
        return noise.switching_noise_deck(devices, sampled, base.dut.NOMINAL.temp_c,
                                          fmin=noise.OFFSET, fmax=100 * noise.OFFSET, per_decade=1)
    return record, noise_map


def profiles() -> None:
    """Measure and write ``PROFILES``, and print the period averages of the
    profiles against those the decks of the candidate use."""
    out = BUILD / "profiles"
    out.mkdir(parents=True, exist_ok=True)
    record, noise_map = profile_decks()
    noise.run_deck(record, out, "record", timeout=120.0)
    text = noise_map(*noise.parse_wrdata(out / "nodes.txt"))
    noise.run_deck(text, out, "map", timeout=900.0)
    names = [dev["name"] for dev in noise.buffer_devices(base.dut.load_dut())]
    found = {}
    for i, name in enumerate(names):
        spectra = [noise.read_device_noise(out / f"devn_{i}_{k}.txt") for k in range(len(PROFILE_SAMPLES))]
        found[name] = {kind: [float(f"{s[kind][0]:.6e}") for s in spectra] for kind in ("thermal", "flicker")}
    phase = [k / PROFILE_GRID for k in PROFILE_SAMPLES]
    head = {"description": "Thermal and 1/f PSD at +10 kHz (A^2/Hz) of the output chain's instances over the phase "
                           "of the crystal period (README section 27).",
            "record_deck_sha256": digest(record),
            "nodes_sha256": noise._sha256(out / "nodes.txt")[:16],
            "map_deck_sha256": digest(text), "phase": phase}
    body = ",\n".join(f"  {json.dumps(name)}: {json.dumps(entry)}" for name, entry in found.items())
    PROFILES.write_text("{\n" + "".join(f" {json.dumps(k)}: {json.dumps(v)},\n" for k, v in head.items())
                        + ' "devices": {\n' + body + "\n }\n}\n")
    profile_table()


def period_average(phase: list[float], values: list[float]) -> float:
    return sum((b - a) * (x + y) / 2.0 for a, b, x, y in zip(phase, phase[1:], values, values[1:]))


def profile_table() -> None:
    recorded, used = json.loads(PROFILES.read_text()), period_averages()
    phase = recorded["phase"]
    for name, entry in recorded["devices"].items():
        for kind, key in (("thermal", "thermal_psd"), ("flicker", "flicker_at_offset")):
            mean, peak, given = period_average(phase, entry[kind]), max(entry[kind]), used[name][key]
            half = period_average(phase[::2], entry[kind][::2])
            print(f"{name} {kind}: average {mean:.3e} ({half:.3e} from every second bias), in the decks {given:.3e} "
                  f"({given / mean:.2f} of it), peak/average {peak / mean:.1f} at phase {phase[entry[kind].index(peak)]}")


# Drain current that measures the edge shift of one instance, and the nominal
# periods of each of its transients, the last of which is read.
SENSE_A = 1e-6
SENSE_CYCLES = 3


def sensitivity_deck() -> tuple[str, list[tuple[str, str, int]], dict[str, float]]:
    """The noiseless output chain with a source from drain to source of every
    instance that carries 1/f noise in ``chain_deck``, transients of three
    periods with one source at ``+-SENSE_A`` at a time, constant or following
    the profile of its instance as the modulated 1/f source does, and the
    ``(mode, device, sign)`` of each run after the first, which has none. Also
    the 1/f PSD at +10 kHz each instance's source stands for."""
    lines, recorded = base.dut.load_dut(), json.loads(PROFILES.read_text())
    injection = base.seeded_pair.device_injection(lines, base.HOLD_S[200])
    psd = {s["device"]: s["psd"] for s in injection.sources
           if s["kind"] == "flicker" and s["device"] in noise.BUFFER_DEVICES}
    period, step = noise.drive_period(*drive()), base.dut.FIXTURES["N"].t_cycle / PROFILE_GRID
    sources, runs, control = [], [], []
    for dev in noise.buffer_devices(lines):
        if (name := dev["name"]) in psd:
            flicker = recorded["devices"][name]["flicker"]
            sources += [*noise.phase_modulator(f"m{name}", recorded["phase"], flicker, psd[name], period),
                        f"Vc{name} c{name} 0 0", f"Vp{name} p{name} 0 0",
                        f"Bs{name} {dev['d']} {dev['s']} I = v(c{name}) + v(p{name})*v(m{name})"]
            runs += [(mode, name, sign) for mode in MODES for sign in (1, -1)]
    first, last = (SENSE_CYCLES - 1) * PROFILE_GRID, SENSE_CYCLES * PROFILE_GRID
    tran = f"tran {step!r} {last * step!r} 0 {step!r}"
    for k, run in enumerate((None, *runs)):
        source = run and f"v{'p' if run[0] == 'cyclo' else 'c'}{run[1]}"
        control += [*([f"alter {source} = {run[2] * SENSE_A!r}"] if run else []), tran,
                    f"let clkj = v(clk)[{first},{last}]", f"let tj = time[{first},{last}]",
                    "setscale tj", f"wrdata edge_{k}.txt clkj", *([f"alter {source} = 0"] if run else []), "destroy all"]
    return with_control(quiet_chain(drive_table=True), sources, control, 12), runs, psd


def edge_shifts(out: Path) -> dict[tuple[str, str], tuple[float, float, float, float]]:
    """Run :func:`sensitivity_deck` in ``out``. By mode and device: the shift
    of the rising and of the falling edge (s/A), the part of the response that
    does not change sign with the current, and ``S_phi`` at +10 kHz (rad^2/Hz).
    The fundamental of a clock moves by the mean of the shifts of its two
    edges; the period reading uses the rising one."""
    text, runs, psd = sensitivity_deck()
    noise.run_deck(text, out, "sensitivity", timeout=300.0)
    level, omega = 0.5 * base.dut.NOMINAL.vdd, 2.0 * math.pi / base.dut.FIXTURES["N"].t_cycle
    edges = []
    for k in range(len(runs) + 1):
        t, (clock,) = noise.parse_wrdata(out / f"edge_{k}.txt")
        edges.append([noise.crossings(t, clock, level, rising=rising)[0] for rising in (True, False)])
    shift = {run: [a - b for a, b in zip(edges[k + 1], edges[0])] for k, run in enumerate(runs)}
    found = {}
    for mode in MODES:
        for name, value in psd.items():
            both = list(zip(shift[mode, name, 1], shift[mode, name, -1]))
            rise, fall = ((up - down) / (2.0 * SENSE_A) for up, down in both)
            even = max(abs(up + down) for up, down in both) / max(abs(up - down) for up, down in both)
            found[mode, name] = rise, fall, even, (omega * (rise + fall) / 2.0) ** 2 * value
    return found


def sensitivity() -> None:
    out = BUILD / "sensitivity"
    out.mkdir(parents=True, exist_ok=True)
    found = edge_shifts(out)
    print("deck", digest(sensitivity_deck()[0]))
    for (mode, name), (rise, fall, even, s_phi) in found.items():
        print(f"{mode} {name}: rising {1e6 * rise:.4f}, falling {1e6 * fall:.4f} ps/uA, "
              f"L(10 kHz) {10 * math.log10(s_phi / 2.0):.2f} dBc/Hz, even part {even:.3f}")
    for mode in MODES:
        total = sum(s_phi for (kind, _), (*_, s_phi) in found.items() if kind == mode)
        print(f"{mode}: 1/f of the output chain, L(10 kHz) {10 * math.log10(total / 2.0):.2f} dBc/Hz")


# Charge of the pulses that measure the impulse sensitivity of the clock
# edges, and the cycles before the first pulse and between pulses.
PULSE_C = 0.2e-15
PULSE_CYCLES = 2


def pulse_deck() -> tuple[str, list[tuple[str, str]]]:
    """The noiseless output chain with one triangular current pulse of
    ``PULSE_C`` in every second cycle, at each phase of ``PROFILE_SAMPLES`` in
    turn. The first transient has none; each of the others drives them through
    one ``(drain, source)`` node pair of the chain's instances, a supply rail
    counting as ground."""
    step = noise.drive_period(*drive()) / PROFILE_GRID
    pairs = list(dict.fromkeys(signal_pair(dev) for dev in noise.buffer_devices(base.dut.load_dut())))
    centres = [(PULSE_CYCLES * (j + 1) * PROFILE_GRID + k) * step for j, k in enumerate(PROFILE_SAMPLES)]
    points = " ".join(f"{at + shift * step!r} {value}" for at in centres
                      for shift, value in ((-0.9, 0), (0, 1), (0.9, 0)))
    count = PULSE_CYCLES * (len(PROFILE_SAMPLES) + 2) * PROFILE_GRID
    sources, control = [f"Vpulse pulse 0 PWL(0 0 {points})"], []
    for i, (drain, source) in enumerate(pairs):
        sources += [f"Vg{i} gate{i} 0 0", f"Bq{i} {drain} {source} I = v(gate{i})*v(pulse)"]
    for i in range(len(pairs) + 1):
        control += [*([f"alter vg{i - 1} = {PULSE_C / (0.9 * step)!r}"] if i else []), "save v(clk)",
                    f"tran {step!r} {count * step!r} 0 {step!r}", f"wrdata pulse_{i}.txt v(clk)",
                    *([f"alter vg{i - 1} = 0"] if i else []), "destroy all"]
    return with_control(quiet_chain(drive_table=True), sources, control, 10), pairs


def signal_pair(device: dict) -> tuple[str, str]:
    return tuple("0" if device[key] == "vdd" else device[key] for key in "ds")


def impulse_sensitivity(out: Path) -> dict[tuple[str, str], list[tuple[float, float]]]:
    """Run :func:`pulse_deck` in ``out``: by node pair, the shift of the
    rising and of the falling edge per charge (s/C) at every phase of
    ``PROFILE_SAMPLES``, summed over the cycle of the pulse and the next."""
    text, pairs = pulse_deck()
    noise.run_deck(text, out, "pulse", timeout=300.0)
    level, period = 0.5 * base.dut.NOMINAL.vdd, base.dut.FIXTURES["N"].t_cycle
    records = []
    for i in range(len(pairs) + 1):
        t, (clock,) = noise.parse_wrdata(out / f"pulse_{i}.txt")
        records.append([noise.crossings(t, clock, level, rising=rising) for rising in (True, False)])
    found = {}
    for pair, record in zip(pairs, records[1:]):
        columns = []
        for quiet, edges in zip(records[0], record):
            column = [0.0] * len(PROFILE_SAMPLES)
            for at, moved in zip(quiet, edges, strict=True):
                pulse = math.floor(at / period / PULSE_CYCLES) - 1
                if 0 <= pulse < len(column):
                    column[pulse] += (moved - at) / PULSE_C
            columns.append(column)
        found[pair] = list(zip(*columns))
    return found


def on_grid(values: list[float]) -> list[float]:
    """``values`` at ``PROFILE_SAMPLES``, interpolated onto ``PROFILE_GRID``."""
    return [x + (y - x) * j / (b - a) for a, b, x, y in zip(PROFILE_SAMPLES, PROFILE_SAMPLES[1:], values, values[1:])
            for j in range(b - a)]


def white_variance(weights: list[float], hold_s: float) -> float:
    """Variance of the integral over time of a white current of unit one-sided
    PSD times ``weights`` (per ``PROFILE_SAMPLES``, interpolated), for the
    ideal source or, with ``hold_s``, for one held that long at a random phase
    against the clock."""
    step, uniform = base.dut.FIXTURES["N"].t_cycle / PROFILE_GRID, on_grid(weights)
    reach = math.ceil(hold_s / step)
    total = sum(w * w for w in uniform) * step if not reach else 0.0
    for lag in range(-reach, reach + 1) if reach else ():
        overlap = max(0.0, 1.0 - abs(lag) * step / hold_s) / hold_s
        total += overlap * step * step * sum(w * uniform[(i + lag) % PROFILE_GRID] for i, w in enumerate(uniform))
    return total / 2.0


def flicker_variance(weights: list[float], a: float, alpha: float, hold_s: float) -> float:
    """Variance of one period from a 1/f current ``a f^-alpha`` held
    ``hold_s``, as the difference of its integrals over time with ``weights``
    in two successive cycles, up to 800 MHz."""
    period = base.dut.FIXTURES["N"].t_cycle
    step = period / PROFILE_GRID
    points = [(k * step, w * step) for k, w in enumerate(on_grid(weights)) if w]
    df, total = 1e6, 0.0
    for k in range(800):
        f = (k + 0.5) * df
        psd = a * f ** -alpha * (10.0 ** (noise.hold_power_db(f, hold_s) / 10.0) if hold_s else 1.0)
        turn = -2.0 * math.pi * f
        re, im = sum(w * math.cos(turn * t) for t, w in points), sum(w * math.sin(turn * t) for t, w in points)
        total += psd * 2.0 * (1.0 - math.cos(turn * period)) * (re * re + im * im) * df
    return total


def budget(holds: tuple[float, ...] = (1.25e-9, 0.625e-9, 0.3125e-9, 0.0)) -> None:
    """The phase noise and the raw period RMS that the noise of the output
    chain amounts to, for each hold of the sources (0 for ideal ones)."""
    out = BUILD / "sensitivity"
    out.mkdir(parents=True, exist_ok=True)
    found = impulse_sensitivity(out)
    print("deck", digest(pulse_deck()[0]))
    recorded, used = json.loads(PROFILES.read_text())["devices"], period_averages()
    devices, period = noise.buffer_devices(base.dut.load_dut()), base.dut.FIXTURES["N"].t_cycle
    flat = [1.0] * len(PROFILE_SAMPLES)
    for mode in MODES:
        for hold_s in holds:
            thermal, flicker, s_phi = {}, {}, 0.0
            for dev in devices:
                name, response = dev["name"], found[signal_pair(dev)]
                psd, shape = [used[name]["thermal_psd"] * x for x in flat], flat
                if mode == "cyclo":
                    psd = recorded[name]["thermal"]
                    shape = [x / used[name]["flicker_at_offset"] for x in recorded[name]["flicker"]]
                rising = [rise * math.sqrt(value) for (rise, _), value in zip(response, psd)]
                phase = [math.pi / period * (rise + fall) * math.sqrt(value)
                         for (rise, fall), value in zip(response, psd)]
                # The thermal edges of different cycles are independent: a period is
                # the difference of two, and their phase is white up to half the clock.
                thermal[name] = 2.0 * white_variance(rising, hold_s)
                s_phi += 2.0 * period * white_variance(phase, hold_s)
                if name != "mnda":  # Its 1/f noise is left out of the decks.
                    fit, weights = used[name]["flicker_fit"], [r * math.sqrt(x) for (r, _), x in zip(response, shape)]
                    flicker[name] = flicker_variance(weights, fit["a"], fit["alpha"], hold_s)
            white, pink = sum(thermal.values()), sum(flicker.values())
            share = (thermal["mb1n"] + thermal["mb1p"] + flicker["mb1n"] + flicker["mb1p"]) / (white + pink)
            print(f"{mode}, hold {1e9 * hold_s:g} ns: raw period RMS thermal {1e12 * math.sqrt(white):.3f}, "
                  f"1/f {1e12 * math.sqrt(pink):.3f}, both {1e12 * math.sqrt(white + pink):.3f} ps, "
                  f"{100 * share:.1f} % of the variance from the first buffer; "
                  f"thermal L(10 kHz) {10 * math.log10(s_phi / 2.0):.2f} dBc/Hz")


GAIN_GRID = 16_000


def edge_gain(clock: list[float], grid: int, rising: bool, offset: float = 0.0, shift_s: float = 1.5e-12) -> float:
    """How far the interpolated crossing moves on an export of ``grid``
    samples per period when an edge of ``clock``, one period on
    ``GAIN_GRID``, moves by ``shift_s``, as a fraction of that. ``offset`` (in
    export samples) moves the clock against the grid; the chain's period is a
    whole number of samples, so in its records an edge keeps one offset."""
    n, sign, level = len(clock), 1.0 if rising else -1.0, 0.5 * base.dut.NOMINAL.vdd
    step, delta = n // grid, shift_s / base.dut.FIXTURES["N"].t_cycle * n

    def crossing(shift: float) -> float:
        samples = []
        for k in range(grid + 1):
            at = k * step - shift
            low = math.floor(at)
            samples.append(sign * (clock[low % n] + (at - low) * (clock[(low + 1) % n] - clock[low % n])))
        return next(k + (sign * level - a) / (b - a) for k, (a, b) in enumerate(zip(samples, samples[1:]))
                    if a < sign * level <= b) * step

    return (crossing(offset * step + delta) - crossing(offset * step - delta)) / (2.0 * delta)


def gains() -> None:
    """:func:`edge_gain` of the chain's clock at the export grids of its decks."""
    out = BUILD / "gain"
    out.mkdir(parents=True, exist_ok=True)
    text = quiet_chain(GAIN_GRID, drive_table=True, export_nodes=("clk",))
    noise.run_deck(text, out, "gain", timeout=120.0)
    _, (clock,) = noise.parse_wrdata(out / "nodes.txt")
    print("deck", digest(text))
    for grid in (200, 400, 800):
        own = [edge_gain(clock[:GAIN_GRID], grid, rising) for rising in (True, False)]
        sliding = [edge_gain(clock[:GAIN_GRID], grid, True, k / 20) for k in range(20)]
        rms = math.sqrt(sum(gain * gain for gain in sliding) / len(sliding))
        print(f"{grid} samples per period: gain {own[0]:.3f} at the rising edge, {own[1]:.3f} at the falling one;"
              f" over all positions {min(sliding):.3f} to {max(sliding):.3f}, RMS {rms:.3f}")


if __name__ == "__main__":
    if sys.argv[1:] == ["profiles"]:
        profiles()
    elif sys.argv[1:] == ["sensitivity"]:
        sensitivity()
        gains()
        budget()
    else:
        raise SystemExit(__doc__)
