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
"""

from __future__ import annotations

import csv
import json
import math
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
    else:
        base.main(CAMPAIGN, summary, __doc__)
