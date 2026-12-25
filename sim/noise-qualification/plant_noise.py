#!/usr/bin/env python3
"""The PHASE-NOISE flow on the candidate against a plant in the crystal (README
section 32).

Sections 28 to 31 left the reading at +10 kHz above everything the decks
inject: -140.78 +- 1.41 dBc/Hz read at ``T/400``, -151.4 computed, and the part
above the white floor of the records' own jitter falling with the solver's
step. Whether the solver is its source or not, the row needs one thing shown
on the candidate itself: that the flow reads a phase noise of known level at
+10 kHz, and from what level down it stops doing so.

The plant is a held white voltage source in series with the crystal's ``Rm``
(``noise.Plant``), the crystal's own source at another level. Its phase noise
is closed form (``noise.planted_phase_psd``): beyond the resonator's half-width
the source drives the motional branch through the slope of its reactance,
``4 pi f L_m``, and half of what it drives is quadrature, so ``L(f) = S /
(16 pi^2 f^2 L_m^2 I^2)`` with ``I`` the peak motional current: white
frequency noise, a phase spectrum in ``1 / f^2``, and the ``Rm`` row of
section 31 at the crystal's own temperature. ``ac`` runs the candidate's AC
analysis with the plant as its input, and that is the closed form to the
decibel's hundredth.

* ``plant-a``, ``plant-b``: the plant alone in the candidate (with the
  crystal's own source, 47 dB under the lowest plant), at -120, -130, -140
  and -150 dBc/Hz at +10 kHz, beside the candidate with no source at all;
  several realizations each, over the length of a jitter record. ``-120`` is the draft's planted control, ``S_phi = 2e-12 rad^2/Hz``.
* ``plant-all``: the every-source deck of section 28 with the plant at -120
  and at -140: the same control where the row is read, and a plant at the
  level of the reading.

Every deck is ``T/400`` with ``trtol`` 1/16 and the dense streams, the
setting of the dense phase records, read with the edge spectrum of
``edge_steps.near_carrier`` (3.6 kHz ENBW). Each record is predicted from the
plant's own samples over the window the estimator reads, put through the same
detrend, window and bin (``planted_reading``): a dense stream's level at one
offset is a property of its window, and the prediction carries it.

The commands are those of ``settled_records.py``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/plant_noise.py compose [job ...]
    ... plant_noise.py read <job> <job-id> [--workers N]
    ... plant_noise.py summary

and two more run on this host:

    ... plant_noise.py ac

runs the AC bench at both carriers of section 31 and writes
``plant-ac-20261224.csv``;

    ... plant_noise.py probe <unit>

runs one unit through ``klt sim``'s local backend, a debug probe of one deck
where the fleet refuses the pool, and prints its row; a unit whose local run
is sealed is read back without running again.

and

    ... plant_noise.py edges [workers]

writes ``plant-edges-20261224.csv``: every collected record's two edges read
apart over bands (:func:`edge_row`), the local runs of the planted units and,
where their jobs are attached, the every-source records of sections 28 and
29; ``summary`` prints both tables.
"""

from __future__ import annotations

import cmath
import csv
import json
import math
import re
import sys
from array import array
from pathlib import Path

import dense_steps as dense
import edge_steps as edges
import settled_records as base
import sustaining_noise as sustaining
from harness import dut, noise

BUILD = base.BUILD.with_name("plant")
RECORD = base.HERE / "plant-records-20261224.csv"
AC = base.HERE / "plant-ac-20261224.csv"
STEPS = 400
TRTOL = dense.TRTOL
HOLD = base.HOLD_S[STEPS]
REALIZATIONS = edges.REALIZATIONS
# The plant's own stream, beside the crystal's source on the first dense one.
STREAM = noise.DENSE_STREAMS + 1
LEVELS = (-120.0, -130.0, -140.0, -150.0)
# The calibration tolerance of the record's section 13.
TOLERANCE_DB = 1.5
AC_FIELDS = ("carrier_hz", "offset_hz", "gain_upper", "gain_lower", "l_ac_dbc_hz", "l_closed_dbc_hz",
             "difference_db", "deck_sha256", "export_sha256")
NEAR = (*(f"{name}_{offset / 1e3:.0f}k_dbc_hz" for name in ("phase", "duty") for offset in edges.OFFSETS_HZ),)
# The rising edge of CLK_OUT alone, beside the mean of the two edges that
# the row sees: the two came apart at the -120 plant.
RISING = (*(f"rising_{offset / 1e3:.0f}k_dbc_hz" for offset in edges.OFFSETS_HZ),)
PLANTED = (*(f"{name}_{offset / 1e3:.0f}k_dbc_hz" for name in ("planted", "nominal") for offset in edges.OFFSETS_HZ),)
FIELDS = (*base.FIELDS, "accepted", "rejected", "near_segments", "near_carrier_hz", *NEAR, *RISING, *PLANTED)


def det_unit(realization: int) -> str:
    return f"plant_det_r{realization:02d}" if realization > 1 else "plant_det"


def plant_unit(level: float, realization: int) -> str:
    return f"plant_m{abs(level):.0f}_r{realization:02d}"


def all_unit(level: float, realization: int) -> str:
    return f"all_m{abs(level):.0f}_r{realization:02d}"


JOBS = {
    "plant-a": (det_unit(1), *(plant_unit(-120.0, r) for r in REALIZATIONS[:5]),
                plant_unit(-140.0, 1), plant_unit(-140.0, 2)),
    "plant-b": (plant_unit(-130.0, 1), plant_unit(-130.0, 2), plant_unit(-140.0, 3), plant_unit(-140.0, 4),
                *(plant_unit(-150.0, r) for r in REALIZATIONS[:4])),
    "plant-all": (all_unit(-120.0, 1), all_unit(-120.0, 2), all_unit(-140.0, 1), all_unit(-140.0, 2)),
}

# The groups of the summary: the units of each planted level, and of no
# source, by the name the record gives them.
GROUPS = {"no source": (det_unit(1),),
          **{f"plant {level:.0f}": tuple(plant_unit(level, r) for r in REALIZATIONS) for level in LEVELS},
          **{f"every source, plant {level:.0f}": tuple(all_unit(level, r) for r in (1, 2)) for level in (-120.0, -140.0)}}


def series_psd(level_dbc_hz: float, offset: float = noise.OFFSET, fixture: dut.Fixture = dut.FIXTURES["N"]) -> float:
    """The series PSD in V^2/Hz of a plant of ``level_dbc_hz`` at ``offset``."""
    return noise.plant_psd(2.0 * 10.0 ** (level_dbc_hz / 10.0), offset, fixture, math.sqrt(2.0) * sustaining.IRMS_A)


def unit_options() -> dict[str, dict]:
    """The ``seeded_pair.deck`` arguments of every unit by id: the section 26
    deck at ``T/400``, ``trtol`` 1/16 and the dense streams, with no source,
    the crystal's own source and the plant, or every source and the plant."""
    recorded = base.unit_options()
    quiet = dict(recorded["series_t400_det"], solver={"trtol": TRTOL})
    # The candidate without a source has no realization: one deck serves.
    units = {det_unit(1): dict(quiet)}
    for level in LEVELS:
        for r in REALIZATIONS:
            shift = r * noise.REALIZATION_STRIDE
            plant = noise.Plant(series_psd(level), STREAM, shift)
            units[plant_unit(level, r)] = dict(quiet, sources="crystal", shift=shift, dense=True, plant=plant)
            units[all_unit(level, r)] = dict(recorded["series_t400_all"], shift=shift, solver={"trtol": TRTOL},
                                             dense=True, plant=plant)
    return units


def deck(unit_id: str) -> str:
    return base.seeded_pair.deck(**unit_options()[unit_id])


def plant_of(unit_id: str) -> noise.Plant | None:
    return unit_options()[unit_id].get("plant")


def samples(plant: noise.Plant, nt: float, start_s: float, end_s: float) -> tuple[int, array]:
    """The plant's sequence from the hold that contains ``start_s`` to the
    one before ``end_s``: its first index and its values."""
    first, last = math.floor(start_s / nt), math.floor(end_s / nt)
    return first, array("d", (noise.held_sample(k, plant.stream, plant.shift) for k in range(first, max(first + 1, last))))


def planted_times(plant: noise.Plant, nt: float, start_s: float, times: list[float], carrier: float,
                  i_peak: float) -> list[float]:
    """The shift of the clock's edges, in seconds, that the plant gives the
    times in ``times``: its sequence over the window as white frequency noise
    of the closed-form PSD, integrated from ``start_s`` and sampled at each
    edge. The frequency noise is ``S / (8 pi^2 L_m^2 I^2)`` in Hz^2/Hz for a
    series PSD ``S``, the square of ``noise.planted_phase_psd`` at any
    offset over the offset; a held sequence of RMS ``v`` has ``2 v^2 NT`` of
    it, so ``v = NA / (2 sqrt(2) pi L_m I)`` for the source's own RMS ``NA``.
    The integral is exact between two sample changes, where it is linear in
    time; an edge moves by the phase in turns over the carrier."""
    fixture = dut.FIXTURES["N"]
    first, values = samples(plant, nt, start_s, times[-1])
    hz = noise.trnoise_na(plant.psd, nt) / (2.0 * math.sqrt(2.0) * math.pi * fixture.l_m * i_peak)
    reached = [0.0]
    for k, value in enumerate(values):
        reached.append(reached[-1] + value * hz * nt)
    out = []
    for t in times:
        k = min(len(values) - 1, math.floor(t / nt) - first)
        t0 = (first + k) * nt
        out.append(-(reached[k] + values[k] * hz * (t - t0)) / carrier)
    return out


def planted_reading(plant: noise.Plant, nt: float, rising: list[float], carrier: float,
                    i_peak: float) -> dict[float, float]:
    """What ``edge_steps.near_carrier`` reads of the plant alone in a record
    whose rising edges are ``rising``: its sequence over the first segment
    the estimator reads (``edges.OFFSET_PERIODS`` cycles from the first
    rising edge), through the same detrend, Hann window and bin, as the
    plant's level in dBc/Hz at every offset the estimator reports."""
    part = rising[:edges.OFFSET_PERIODS]
    shifts = planted_times(plant, nt, part[0], part, carrier, i_peak)
    period = 1.0 / carrier
    window = noise._hann(len(part))
    detrended = noise._detrend(shifts)
    scale = (2.0 * math.pi / period) ** 2 / 2.0
    return {offset: 10.0 * math.log10(scale * noise._segment_psd(detrended, window, carrier, offset))
            for offset in edges.OFFSETS_HZ}


def edge_spectrum(times: list[float], offset: float) -> float:
    """What ``edge_steps.near_carrier`` reads of one edge of the clock alone
    at ``offset``, in dBc/Hz: its first ``edges.OFFSET_PERIODS`` times through
    the same detrend, Hann window and bin, as the phase of a clock with that
    one edge."""
    part = times[:edges.OFFSET_PERIODS]
    period = (part[-1] - part[0]) / (len(part) - 1)
    psd = noise._segment_psd(noise._detrend(part), noise._hann(len(part)), 1.0 / period, offset)
    return 10.0 * math.log10((2.0 * math.pi / period) ** 2 / 2.0 * psd)


def nominal_level(plant: noise.Plant, i_peak: float) -> dict[float, float]:
    """The closed form at the nominal white level of the sequence, in
    dBc/Hz, at every offset the estimator reports."""
    fixture = dut.FIXTURES["N"]
    return {offset: 10.0 * math.log10(noise.planted_phase_psd(plant.psd, offset, fixture, i_peak) / 2.0)
            for offset in edges.OFFSETS_HZ}


def reading(task: tuple[str, dict, float]) -> dict:
    """:func:`settled_records.reading`, the edge spectrum around the carrier
    of the record, and for a planted deck what the plant alone should read
    there, from its own samples over the window the estimator reads."""
    name, unit, level = task
    row = base.reading(task)
    if unit["status"] != "pass":
        return row
    record = unit["directory"] / "jit.txt"
    near = edges.near_carrier(record)
    row.update(near_segments=near["segments"], near_carrier_hz=near["carrier_hz"],
               **{key: near[key] for key in NEAR})
    rising = base.grid_edges(record, 0.5 * dut.NOMINAL.vdd)
    row.update({f"rising_{offset / 1e3:.0f}k_dbc_hz": f"{edge_spectrum(rising, offset):.2f}" for offset in edges.OFFSETS_HZ})
    plant = plant_of(name)
    if plant is not None:
        i_peak = math.sqrt(2.0) * float(row["irms_ma"]) * 1e-3
        carrier = float(near["carrier_hz"])
        expected, nominal = planted_reading(plant, HOLD, rising, carrier, i_peak), nominal_level(plant, i_peak)
        row.update({f"planted_{offset / 1e3:.0f}k_dbc_hz": f"{expected[offset]:.2f}" for offset in edges.OFFSETS_HZ})
        row.update({f"nominal_{offset / 1e3:.0f}k_dbc_hz": f"{nominal[offset]:.2f}" for offset in edges.OFFSETS_HZ})
    return row


CAMPAIGN = base.Campaign(BUILD, JOBS, deck, FIELDS, (), reading)


def bench(carrier: int) -> str:
    """The candidate at its enabled operating point with the crystal complete
    (:mod:`sustaining_noise`), the motional current read through a zero-volt
    source, and the plant as the AC input of one volt: the current at the two
    sidebands of every offset the estimator reports. Each sweep has three
    points, of which the first and the last are the sidebands: this engine
    writes one row for ``lin 2``."""
    fixture = dut.FIXTURES["N"]
    return "\n".join([
        "* pierce_osc plant bench -- GENERATED by sim/noise-qualification/plant_noise.py",
        f"* carrier={carrier!r}",
        *dut.model_lines(dut.NOMINAL), f".param vdd_val={dut.NOMINAL.vdd!r}", *dut.load_dut(),
        "VDD vdd 0 DC {vdd_val}", "VEN en 0 {vdd_val}", noise.X1_CARD,
        f"Lm x1 n1 {fixture.l_m!r}", f"Cm n1 n2 {fixture.c_m!r}", "Vsen xin x1 DC 0", "Hm mson 0 Vsen 1",
        "Vplant n2 npl DC 0 AC 1", f"Rm npl xout {fixture.r_m!r}", f"C0 xin xout {fixture.c_0!r}",
        *dut.load_lines(fixture), "Rload clk 0 1e9",
        ".control", "set numdgt=10", "set noaskquit", "set num_threads=1", "set wr_singlescale", "op",
        *(line for offset in edges.OFFSETS_HZ
          for line in (f"ac lin 3 {carrier - offset!r} {carrier + offset!r}", f"wrdata m{offset / 1e3:.0f}k.txt v(mson)")),
        ".endc", ".end", "",
    ])


def gain(frequencies: list[float], target: float, columns: list[list[float]]) -> float:
    """``|H|^2`` of the motional current per volt of the plant at ``target``,
    from the real and imaginary columns of one ``wrdata`` of the bench."""
    k = min(range(len(frequencies)), key=lambda j: abs(frequencies[j] - target))
    if abs(frequencies[k] - target) > 1e-3:
        raise ValueError(f"the bench has no point at {target!r} Hz")
    return columns[0][k] ** 2 + columns[1][k] ** 2


def ac(directory: Path = BUILD, path: Path = AC) -> None:
    """Run the bench at both carriers and write ``path``: the AC level of the
    plant at -120 dBc/Hz, the closed form at the same current, and their
    difference, at every offset."""
    fixture = dut.FIXTURES["N"]
    i_peak = math.sqrt(2.0) * sustaining.IRMS_A
    psd = series_psd(-120.0)
    rows = []
    for carrier in sustaining.CARRIERS.values():
        run, _ = noise.run_deck(bench(carrier), directory / f"c{carrier}", f"c{carrier}")
        digest = noise._sha256(run)
        for offset in edges.OFFSETS_HZ:
            freqs, columns = noise.parse_wrdata(run.parent / f"m{offset / 1e3:.0f}k.txt")
            upper, lower = (gain(freqs, carrier + sign * offset, columns) for sign in (1.0, -1.0))
            found = 10.0 * math.log10(psd * (upper + lower) / (2.0 * i_peak ** 2))
            closed = 10.0 * math.log10(noise.planted_phase_psd(psd, offset, fixture, i_peak) / 2.0)
            rows.append({"carrier_hz": carrier, "offset_hz": f"{offset:.0f}", "gain_upper": f"{upper:.9e}",
                         "gain_lower": f"{lower:.9e}", "l_ac_dbc_hz": f"{found:.4f}", "l_closed_dbc_hz": f"{closed:.4f}",
                         "difference_db": f"{found - closed:.4f}", "deck_sha256": digest[:16],
                         "export_sha256": noise._sha256(run.parent / f"m{offset / 1e3:.0f}k.txt")[:16]})
        print(carrier, " ".join(f"{r['offset_hz']}: {r['difference_db']}" for r in rows if r["carrier_hz"] == carrier), flush=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, AC_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def power_mean(levels: list[float]) -> tuple[float, float]:
    """The power mean of levels in dBc/Hz and, in dB, the standard error of
    their mean from their scatter."""
    mean = sum(10.0 ** (x / 10.0) for x in levels) / len(levels)
    average = sum(levels) / len(levels)
    error = math.sqrt(sum((x - average) ** 2 for x in levels) / (len(levels) - 1) / len(levels)) if len(levels) > 1 else 0.0
    return 10.0 * math.log10(mean), error


def group(rows: dict[str, dict], units: tuple[str, ...]) -> dict | None:
    """The records of ``units`` that ran: their number, and at every offset
    the power mean of what they read with the standard error of its mean,
    the power mean of what the plant alone should read (planted decks), and
    the difference of the two in dB with its own standard error (the mean of
    the per-record differences)."""
    found = [rows[u] for u in units if u in rows and rows[u]["status"] == "pass"]
    if not found:
        return None
    out: dict = {"records": len(found), "settled": sum(r["settled"] == "True" for r in found), "offsets": {}}
    for offset in edges.OFFSETS_HZ:
        key = f"phase_{offset / 1e3:.0f}k_dbc_hz"
        read, error = power_mean([float(r[key]) for r in found])
        entry = {"read_dbc_hz": read, "read_error_db": error}
        if all(f"planted_{offset / 1e3:.0f}k_dbc_hz" in r for r in found):
            planted, _ = power_mean([float(r[f"planted_{offset / 1e3:.0f}k_dbc_hz"]) for r in found])
            differences = [float(r[key]) - float(r[f"planted_{offset / 1e3:.0f}k_dbc_hz"]) for r in found]
            entry.update(planted_dbc_hz=planted, excess_db=sum(differences) / len(differences),
                         excess_error_db=power_mean(differences)[1], calibrated=abs(sum(differences) / len(differences)) <= TOLERANCE_DB)
        out["offsets"][offset] = entry
    return out


def additive(planted_dbc_hz: float, floor_dbc_hz: float) -> float:
    """The level of two uncorrelated parts, in dBc/Hz."""
    return 10.0 * math.log10(10.0 ** (planted_dbc_hz / 10.0) + 10.0 ** (floor_dbc_hz / 10.0))


def summary(path: Path = RECORD) -> None:
    """Every group at every offset, and the reading of the every-source
    records beside what a plant at its level reads in the same deck."""
    rows = base.recorded(path)
    unplanted = unplanted_level()
    for name, units in GROUPS.items():
        found = group(rows, units)
        if found is None:
            continue
        print(f"{name}: {found['records']} records, {found['settled']} settled")
        for offset, entry in found["offsets"].items():
            line = (f"  {offset / 1e3:7.0f} kHz  read {entry['read_dbc_hz']:8.2f} +- {entry['read_error_db']:4.2f}")
            if "planted_dbc_hz" in entry:
                line += (f"  planted {entry['planted_dbc_hz']:8.2f}  read - planted {entry['excess_db']:+6.2f} "
                         f"+- {entry['excess_error_db']:4.2f}  within {TOLERANCE_DB}: {entry['calibrated']}")
                if unplanted is not None and name.startswith("every source"):
                    line += f"  planted + unplanted reading {additive(entry['planted_dbc_hz'], unplanted):8.2f}"
            print(line)
    if EDGES.is_file():
        edge_summary()


def unplanted_level() -> float | None:
    """The power mean at +10 kHz of the eight every-source records of
    section 28 on the dense streams at ``T/400``, when their offsets are
    committed."""
    if not dense.OFFSET.is_file():
        return None
    near = base.recorded(dense.OFFSET)
    found = [near[dense.split_unit(STEPS, r)][f"phase_{noise.OFFSET / 1e3:.0f}k_dbc_hz"]
             for r in REALIZATIONS if dense.split_unit(STEPS, r) in near]
    return power_mean([float(x) for x in found])[0] if found else None


# The two edges over bands (README section 33). One bin of one segment has two
# degrees of freedom: its 16th to 84th percentile runs from -6.9 to +3.3 dB
# about its mean. A band pools every bin it holds instead. The bands are a
# third of a decade wide from where a 10,000-cycle segment resolves the
# carrier.
PAD = 16_384
BANDS = (("7k", 6.7e3, 20e3), ("20k", 20e3, 60e3), ("60k", 60e3, 200e3), ("200k", 200e3, 600e3),
         ("600k", 600e3, 1.8e6))
# The offsets a record's strongest line is looked for between: from where the
# carrier is resolved to the cycle rate of a decimated record.
LINE = (20e3, 2e6)
# The equivalent noise bandwidth of the Hann window in bins of a segment of
# ``samples`` cycles: a band's bins are correlated over it, and zero-padding
# to ``PAD`` points oversamples them by ``PAD / samples``, so a band of ``n``
# bins holds ``n / ENBW_BINS * samples / PAD`` independent ones.
ENBW_BINS = 1.5
SEGMENTS = 4
EDGES = base.HERE / "plant-edges-20261224.csv"
TWIDDLES = tuple(cmath.exp(-2j * math.pi * k / PAD) for k in range(PAD // 2))
SEQUENCES = ("rising", "falling", "fundamental", "duty")
EDGE_FIELDS = ("unit", "kind", "level_dbc_hz", "realization", "segments", "cycles", "jit_sha256", "carrier_hz",
               "steps", "beat_hz", *(f"line_{name}_{suffix}" for name in ("rising", "falling")
                                     for suffix in ("hz", "dbc_hz", "excess_db")),
               *(f"band_{name}_{band}_dbc_hz" for band, _, _ in BANDS for name in (*SEQUENCES, "planted")),
               *(f"band_{name}_{band}_se_db" for band, _, _ in BANDS for name in SEQUENCES))


def fft(values: list[complex]) -> list[complex]:
    """The discrete Fourier transform of ``PAD`` values, in place (iterative
    radix 2): ``fft(values)[k]`` is the sum of ``values[n] e**(-2j pi k n /
    PAD)``, what :func:`noise._segment_psd` evaluates at one ``k``."""
    n = len(values)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            values[i], values[j] = values[j], values[i]
    length = 2
    while length <= n:
        half, span = length // 2, n // length
        for first in range(0, n, length):
            for k in range(first, first + half):
                a = values[k]
                b = values[k + half] * TWIDDLES[(k - first) * span]
                values[k] = a + b
                values[k + half] = a - b
        length <<= 1
    return values


def band_powers(part: list[float], clock: float | None = None) -> tuple[float, list[float], list[complex]]:
    """The Hann periodogram of one segment of a clock-edge sequence, detrended
    as the estimator detrends it, at the ``PAD / 2 + 1`` bins from zero to the
    cycle rate: the bin spacing in Hz, the one-sided PSD of the time in s^2/Hz at each
    (the single bin of :func:`noise._segment_psd` at that frequency), and the
    coefficients they are the squared magnitudes of. The samples are a cycle
    apart: ``clock`` is the clock's period, which a sequence that is not an
    edge's own times (half the distance of the two) cannot give."""
    count = len(part)
    period = clock if clock is not None else (part[-1] - part[0]) / (count - 1)
    window = noise._hann(count)
    padded = [v * w for v, w in zip(noise._detrend(part), window)] + [0.0] * (PAD - count)
    root = math.sqrt(2.0 * period / sum(w * w for w in window))
    fourier = [root * z for z in fft([complex(v) for v in padded])[: PAD // 2 + 1]]
    return 1.0 / (period * PAD), [abs(z) ** 2 for z in fourier], fourier


def bins_of(band: tuple[str, float, float], spacing: float) -> slice:
    """The bins from the lower to the upper offset of ``band``."""
    return slice(math.ceil(band[1] / spacing), math.floor(band[2] / spacing) + 1)


def independent(bins: slice, samples: int, segments: int) -> float:
    """The independent bins of a band in ``segments`` pooled records of
    ``samples`` cycles each."""
    return segments * (bins.stop - bins.start) * samples / (ENBW_BINS * PAD)


def band_level(powers: list[float], period: float, bins: slice, samples: int, segments: int) -> tuple[float, float]:
    """The mean ``S / 2`` of a band in dBc/Hz, of a clock of ``period`` whose
    spectra ``powers`` are the mean over ``segments`` records, and the
    standard error in dB of that mean from the independent bins it holds."""
    mean = sum(powers[bins]) / (bins.stop - bins.start)
    return (10.0 * math.log10((2.0 * math.pi / period) ** 2 / 2.0 * mean),
            4.343 / math.sqrt(independent(bins, samples, segments)))


def planted_unit(name: str) -> tuple[float, int] | None:
    """The level at +10 kHz in dBc/Hz and the realization in the id of a
    planted unit, or none for any other unit."""
    found = re.fullmatch(r"plant_m(\d+)_r(\d+)", name)
    return (-float(found[1]), int(found[2])) if found else None


def steps_of(name: str) -> int:
    """The maximum steps per cycle of a unit's deck from its id; the planted
    units' decks are ``T/400``."""
    found = re.search(r"_t(\d+)_", name)
    return int(found[1]) if found else STEPS


def line(powers: list[float], period: float, spacing: float) -> tuple[float, float, float]:
    """The strongest bin of a spectrum between the offsets of ``LINE``: its
    frequency, its ``S / 2`` in dBc/Hz, and how far it stands over the median
    of the forty bins around it."""
    def decibels(power: float) -> float:
        return 10.0 * math.log10((2.0 * math.pi / period) ** 2 / 2.0 * power)

    first, last = math.ceil(LINE[0] / spacing), math.floor(LINE[1] / spacing)
    top = max(range(first, last + 1), key=lambda k: powers[k])
    near = sorted(decibels(powers[k]) for k in range(max(1, top - 20), top + 21))
    return top * spacing, decibels(powers[top]), decibels(powers[top]) - near[len(near) // 2]


def edge_row(task: tuple[str, Path, noise.Plant | None, float, str], hold: float = HOLD, steps: int | None = None) -> dict:
    """The two-edge row of one collected record: the strongest line of each
    edge of CLK_OUT beside the beat of the carrier with the deck's maximum
    step (``steps / t_cycle - f``, read from the unit's id when ``steps`` is
    not given), and the band level of each edge, of the mean of the two
    (``fundamental``, what the row reads) and of half their distance
    (``duty``); for a planted record, what the plant alone should read in the
    same bins, its samples held ``hold``. The file is held to the digest its
    record's table carries."""
    name, record, plant, irms_a, digest = task
    if noise._sha256(record)[:16] != digest:
        raise ValueError(f"unit {name!r}: {record.name} is not the recorded export {digest}")
    half = 0.5 * dut.NOMINAL.vdd
    rising, falling = (base.grid_edges(record, half, rising=r) for r in (True, False))
    pairs = list(zip(rising, falling[falling[0] < rising[0]:]))
    count = edges.OFFSET_PERIODS
    starts = range(0, len(pairs) - count + 1, count)[:SEGMENTS]
    keys = (*SEQUENCES, "planted") if plant is not None else SEQUENCES
    total = {key: [0.0] * (PAD // 2 + 1) for key in keys}
    period = spacing = 0.0
    for start in starts:
        rise = [pair[0] for pair in pairs[start:start + count]]
        fall = [pair[1] for pair in pairs[start:start + count]]
        period = (rise[-1] - rise[0]) / (count - 1)
        parts = {"rising": rise, "falling": fall, "fundamental": [(a + b) / 2.0 for a, b in zip(rise, fall)],
                 "duty": [(b - a) / 2.0 for a, b in zip(rise, fall)]}
        if plant is not None:
            parts["planted"] = planted_times(plant, hold, rise[0], rise, 1.0 / period, math.sqrt(2.0) * irms_a)
        spacing = 1.0 / (period * PAD)
        for key, part in parts.items():
            total[key] = [a + b for a, b in zip(total[key], band_powers(part, period)[1])]
    total = {key: [v / len(starts) for v in values] for key, values in total.items()}
    kind = "planted" if plant is not None else ("no source" if name == det_unit(1) else "every source")
    carrier = 1.0 / period
    steps = steps_of(name) if steps is None else steps
    row = {"unit": name, "kind": kind, "segments": len(starts), "cycles": len(pairs), "jit_sha256": digest,
           "carrier_hz": f"{carrier:.1f}", "steps": steps,
           "beat_hz": f"{steps * abs(1.0 / dut.FIXTURES['N'].t_cycle - carrier):.0f}"}
    if (found := planted_unit(name)) is not None:
        row.update(level_dbc_hz=f"{found[0]:.0f}", realization=found[1])
    for edge in ("rising", "falling"):
        hz, level, excess = line(total[edge], period, spacing)
        row.update({f"line_{edge}_hz": f"{hz:.0f}", f"line_{edge}_dbc_hz": f"{level:.2f}",
                    f"line_{edge}_excess_db": f"{excess:.2f}"})
    for band in BANDS:
        bins, tag = bins_of(band, spacing), band[0]
        for key in keys:
            level, error = band_level(total[key], period, bins, count, len(starts))
            row[f"band_{key}_{tag}_dbc_hz"] = f"{level:.2f}"
            if key in SEQUENCES:
                row[f"band_{key}_{tag}_se_db"] = f"{error:.2f}"
    return row


def edge_tasks() -> list[tuple]:
    """Every collected record with the digest its table carries: the local
    runs of the planted units beside their rows in ``RECORD``, and the
    every-source records of sections 28 and 29 where their fleet jobs are
    attached under ``dense_steps.py``'s build."""
    planted, recorded = base.recorded(RECORD), base.recorded(dense.RECORD)
    tasks = [(unit, path, plant_of(unit), 1e-3 * float(planted[unit]["irms_ma"]), planted[unit]["jit_sha256"])
             for unit in unit_options() if unit in planted and (path := BUILD / unit / "run" / unit / "jit.txt").is_file()]
    tasks += [(unit, path, None, 0.0, recorded[unit]["jit_sha256"])
              for job, units in dense.JOBS.items() for unit in units
              if unit in recorded and (path := dense.BUILD / job / "run" / unit / "jit.txt").is_file()]
    return tasks


def edge_summary(path: Path = EDGES) -> None:
    """The two-edge rows of ``path``: the line of every record against its
    beat, every planted record's levels against its plant's in every band,
    and the every-source records of each fleet job pooled."""
    rows = base.recorded(path)
    for name, row in rows.items():
        print(f"{name}: carrier {row['carrier_hz']} Hz, T/{row['steps']}, beat {row['beat_hz']} Hz; line of the rising "
              f"edge {row['line_rising_hz']} Hz at {row['line_rising_dbc_hz']} dBc/Hz (+{row['line_rising_excess_db']} dB), "
              f"of the falling edge {row['line_falling_hz']} Hz at {row['line_falling_dbc_hz']} "
              f"(+{row['line_falling_excess_db']} dB)")
        if row["kind"] != "planted":
            continue
        print(f"   plant {float(row['level_dbc_hz']):.0f} dBc/Hz at +10 kHz, realization {row['realization']}, "
              f"{row['segments']} segment(s); level minus the plant's own [standard error]")
        for band, _, _ in BANDS:
            plant = float(row[f"band_planted_{band}_dbc_hz"])
            print(f"     {band:>5}  plant {plant:8.2f}  " + "   ".join(
                f"{key} {float(row[f'band_{key}_{band}_dbc_hz']) - plant:+6.2f} [{row[f'band_{key}_{band}_se_db']}]"
                for key in SEQUENCES))
    for job, units in dense.JOBS.items():
        found = [rows[unit] for unit in units if unit in rows]
        if not found:
            continue
        print(f"every source, {job}: {len(found)} records, {sum(int(r['segments']) for r in found)} segments")
        for band, _, _ in BANDS:
            print(f"  {band:>5}  " + "   ".join(
                f"{key} {mean:8.2f} +- {error:4.2f}" for key in SEQUENCES
                for mean, error in (power_mean([float(r[f"band_{key}_{band}_dbc_hz"]) for r in found]),)))


def probe(unit_id: str) -> None:
    """Run one unit on this host through ``klt sim``'s local backend and
    print its row: a debug probe of one deck, composed and sealed as the
    fleet's units are."""
    out = BUILD / unit_id
    path = out / "decks" / "batch.json"
    if not (out / "run" / noise.KLT_SEALED_REPORT).is_file():
        units = noise.compose(out / "decks", {unit_id: (deck(unit_id), base.UNIT_S)})
        path.write_text(json.dumps(noise.klt_request(units, backend="local"), indent=1) + "\n")
        noise.klt_sim(path, out / "run", "--backend", "local")
    report = json.loads((out / "run" / noise.KLT_SEALED_REPORT).read_text())
    found = noise.collected_units(report, out / "run", path.parent)
    base.table(reading, [(unit_id, found[unit_id], 0.5 * dut.NOMINAL.vdd)], FIELDS, 1)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "probe" and sys.argv[2] in unit_options():
        probe(sys.argv[2])
    elif sys.argv[1:2] == ["ac"]:
        ac()
    elif sys.argv[1:2] == ["edges"]:
        base.table(edge_row, edge_tasks(), EDGE_FIELDS, int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    else:
        base.main(CAMPAIGN, summary, __doc__)
