#!/usr/bin/env python3
"""What the two lowest records of the planted control carry beside the plant
(README section 45).

Section 44 read each of the twenty records' coefficient at +10 kHz as the
quadrature half of the plant's two sidebands at its window, at a coherence of
0.97, and left open what realizations 11 and 15 carry beside it: they stand
0.1268 and 0.0879 times that half where eighteen stand 0.0248 to 0.0537. This
reads each record on the two halves of the same sidebands at once: the
quadrature half, the upper less the lower, which is the phase of a carrier,
and the in-phase half, their sum, which is its amplitude.

* ``fit [--out DIR]`` writes ``two-halves-records-20261227.csv`` and
  ``two-halves-bins-20261227.csv`` from the two tables of section 44 in
  seconds: no record is read and nothing is run; an existing table is not
  rewritten, and ``DIR`` is the record's directory unless said.
* ``summary`` prints everything the section states from the two tables.

:func:`halves` is the least-squares fit of the records' coefficients on the
two halves, ``found ~ p * phase + a * amplitude``, and the share of the
records' power its residual keeps. :func:`least_squares` solves it for any
number of columns; the controls fit the records on halves that are not
theirs, the packed windows of the stream (``WRONG_WINDOWS``, a window of the
lattice to a record) and the halves of another bin (``WRONG_BIN``), where a
fit of two complex factors on twenty complex coefficients keeps nine tenths
of the power by chance. :func:`jackknife` refits the twenty twenty times,
each without one record, for the spread of the two factors' ratio and angle.

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/two_halves.py fit [--out DIR]
    ... two_halves.py summary
"""

from __future__ import annotations

import argparse
import cmath
import csv
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import shifted_windows as windows  # noqa: E402
from harness import noise  # noqa: E402

RECORD = HERE / "two-halves-records-20261227.csv"
BINS = HERE / "two-halves-bins-20261227.csv"
# The halves a record is fitted on besides its own: the first twenty disjoint windows of the stream's lattice,
# and those of the bin three on from a frequency's in the segment.
WRONG_WINDOWS = tuple(f"p{k:03d}" for k in range(len(windows.TWENTY)))
WRONG_BIN = 3
RECORD_FIELDS = ("unit", "realization", "l_dbc_hz", "record_share", "phase_share", "amplitude_share", "residual_share",
                 "amplitude_dbc_hz", "residual_dbc_hz")
BIN_FIELDS = ("name", "frequency_hz", "phase_re", "phase_im", "phase_f", "amplitude_re", "amplitude_im", "amplitude_f",
              "ratio_db", "angle_deg", "residual_one", "residual_both", "coherence_one", "coherence_both",
              "wrong_windows_share", "wrong_bin_share")
TWENTY = windows.TWENTY
REAL = windows.REAL


def least_squares(found: list[complex], columns: list[list[complex]]) -> list[complex]:
    """The complex weights of the least-squares fit of ``found`` on ``columns``, one weight a column, every list
    over the same windows. The normal equations are solved by elimination with pivoting; a column that is
    another's is refused by the zero pivot."""
    k = len(columns)
    n = len(found)
    if k == 0 or any(len(column) != n for column in columns):
        raise ValueError("least_squares needs one or more columns over the windows of the coefficients")
    gram = [[sum(c[i].conjugate() * d[i] for i in range(n)) for d in columns] for c in columns]
    right = [sum(found[i] * c[i].conjugate() for i in range(n)) for c in columns]
    matrix = [row + [value] for row, value in zip(gram, right)]
    for col in range(k):
        pivot = max(range(col, k), key=lambda r: abs(matrix[r][col]))
        if matrix[pivot][col] == 0.0:
            raise ValueError("least_squares needs columns that are not one another's")
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        for r in range(col + 1, k):
            factor = matrix[r][col] / matrix[col][col]
            matrix[r] = [x - factor * y for x, y in zip(matrix[r], matrix[col])]
    weights = [0j] * k
    for r in range(k - 1, -1, -1):
        weights[r] = (matrix[r][k] - sum(matrix[r][c] * weights[c] for c in range(r + 1, k))) / matrix[r][r]
    return weights


def power(values: list[complex]) -> float:
    return sum(abs(z) ** 2 for z in values) / len(values)


def db(value: float) -> float:
    return 10.0 * math.log10(value) if value > 0.0 else -math.inf


def halves(found: list[complex], phase: list[complex], amplitude: list[complex]) -> dict:
    """The fit of the records' coefficients on the plant's two halves and what it leaves: ``phase`` and
    ``amplitude`` are the two complex factors, ``fitted`` and ``residual`` the fit's value and the rest of every
    record, ``share`` the residual's part of the records' mean power, ``coherence`` the fit's with the records,
    and ``ratio_db`` and ``angle_deg`` the amplitude factor's over the phase factor's."""
    if len(found) < 3 or len(phase) != len(found) or len(amplitude) != len(found):
        raise ValueError("halves needs three or more paired windows")
    p, a = least_squares(found, [phase, amplitude])
    fitted = [p * q + a * m for q, m in zip(phase, amplitude)]
    residual = [f - g for f, g in zip(found, fitted)]
    return {"phase": p, "amplitude": a, "fitted": fitted, "residual": residual,
            "share": power(residual) / power(found), "coherence": windows.agreement(found, fitted)["coherence"],
            "ratio_db": db(abs(a / p) ** 2), "angle_deg": math.degrees(cmath.phase(a / p))}


def halves_of(table: dict[str, dict], tables: dict[str, dict], name: str, order: tuple[str, ...] = TWENTY,
              windows_order: tuple[str, ...] = REAL) -> tuple[list[complex], list[complex], list[complex]]:
    """The records' coefficients at ``name`` and the two halves of the stream at the same windows: the quadrature
    half, the upper sideband less the lower, and the in-phase half, their sum."""
    found = windows.column(table, order, name)
    upper = windows.column(tables, windows_order, name, "up")
    lower = windows.column(tables, windows_order, name, "lo")
    return found, [u - low for u, low in zip(upper, lower)], [u + low for u, low in zip(upper, lower)]


def record_rows(table: dict[str, dict], tables: dict[str, dict]) -> list[dict]:
    """One row a record at the row's offset: its level, and the shares of the twenty's mean power of its own
    coefficient, of the phase half's and the amplitude half's in it and of the rest; the amplitude half's and the
    rest's levels in the record, in dBc/Hz on the record's own scale."""
    found, phase, amplitude = halves_of(table, tables, "offset")
    fit = halves(found, phase, amplitude)
    mean = power(found)
    rows = []
    for unit, row, z, q, m, r in zip(TWENTY, (table[u] for u in TWENTY), found, phase, amplitude, fit["residual"]):
        p_share, a_share = abs(fit["phase"] * q) ** 2 / mean, abs(fit["amplitude"] * m) ** 2 / mean
        level = float(row["l_dbc_hz"])
        own = abs(z) ** 2 / mean
        rows.append({"unit": unit, "realization": row["realization"], "l_dbc_hz": row["l_dbc_hz"],
                     "record_share": f"{own:.4f}", "phase_share": f"{p_share:.4f}", "amplitude_share": f"{a_share:.4f}",
                     "residual_share": f"{abs(r) ** 2 / mean:.4f}",
                     "amplitude_dbc_hz": f"{level + db(a_share / own):.2f}", "residual_dbc_hz": f"{level + db(abs(r) ** 2 / mean / own):.2f}"})
    return rows


def bin_rows(table: dict[str, dict], tables: dict[str, dict]) -> list[dict]:
    """One row a frequency: the two factors and the two residual shares at the offset and the six bins of
    section 44, with the two controls."""
    fs = float(table[TWENTY[0]]["fs_hz"])
    rows = []
    for index, (name, frequency) in enumerate(zip(windows.COEFFICIENTS, windows.frequencies(fs))):
        found, phase, amplitude = halves_of(table, tables, name)
        one = least_squares(found, [phase])
        fit = halves(found, phase, amplitude)
        p, a = fit["phase"], fit["amplitude"]
        wrong_phase, wrong_amplitude = halves_of(table, tables, name, windows_order=WRONG_WINDOWS)[1:]
        other = windows.COEFFICIENTS[(index + WRONG_BIN) % len(windows.COEFFICIENTS)]
        _, other_phase, other_amplitude = halves_of(table, tables, other)
        wrong = least_squares(found, [wrong_phase, wrong_amplitude])
        moved = least_squares(found, [other_phase, other_amplitude])
        one_fit = [one[0] * q for q in phase]
        rows.append({"name": name, "frequency_hz": f"{frequency:.4f}",
                     "phase_re": f"{p.real:.6e}", "phase_im": f"{p.imag:.6e}", "phase_f": f"{abs(p) * frequency:.3f}",
                     "amplitude_re": f"{a.real:.6e}", "amplitude_im": f"{a.imag:.6e}", "amplitude_f": f"{abs(a) * frequency:.3f}",
                     "ratio_db": f"{fit['ratio_db']:+.2f}", "angle_deg": f"{fit['angle_deg']:+.1f}",
                     "residual_one": f"{power([f - g for f, g in zip(found, one_fit)]) / power(found):.4f}",
                     "residual_both": f"{fit['share']:.4f}",
                     "coherence_one": f"{windows.agreement(found, one_fit)['coherence']:.4f}",
                     "coherence_both": f"{fit['coherence']:.4f}",
                     "wrong_windows_share": f"{power([f - sum(w * c for w, c in zip(wrong, cols)) for f, cols in zip(found, zip(wrong_phase, wrong_amplitude))]) / power(found):.4f}",
                     "wrong_bin_share": f"{power([f - sum(w * c for w, c in zip(moved, cols)) for f, cols in zip(found, zip(other_phase, other_amplitude))]) / power(found):.4f}"})
    return rows


def jackknife(table: dict[str, dict], tables: dict[str, dict], name: str = "offset") -> dict:
    """The fit at ``name`` on the twenty without each record in turn: the mean and the standard deviation of the
    amplitude factor's ratio to the phase factor's in dB and of their angle, and the range of each."""
    ratios, angles = [], []
    for k in range(len(TWENTY)):
        keep = tuple(u for i, u in enumerate(TWENTY) if i != k)
        real = tuple(w for i, w in enumerate(REAL) if i != k)
        found, phase, amplitude = halves_of(table, tables, name, keep, real)
        fit = halves(found, phase, amplitude)
        ratios.append(fit["ratio_db"])
        angles.append(fit["angle_deg"])
    mean_r, mean_a = sum(ratios) / len(ratios), sum(angles) / len(angles)
    sd_r = math.sqrt(sum((x - mean_r) ** 2 for x in ratios) / (len(ratios) - 1))
    sd_a = math.sqrt(sum((x - mean_a) ** 2 for x in angles) / (len(angles) - 1))
    return {"ratio_db": (mean_r, sd_r, min(ratios), max(ratios)), "angle_deg": (mean_a, sd_a, min(angles), max(angles))}


def read(path: Path, fields: tuple[str, ...]) -> dict[str, dict]:
    with path.open(newline="") as handle:
        return {row[fields[0]]: row for row in csv.DictReader(handle)}


def write(path: Path, fields: tuple[str, ...], rows: list[dict]) -> None:
    if path.is_file():
        raise SystemExit(f"{path.name} exists and is not rewritten")
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def summary(record: Path = RECORD, bins: Path = BINS) -> None:
    table, tables = windows.records(), windows.stream()
    records = read(record, RECORD_FIELDS)
    every = read(bins, BIN_FIELDS)
    found, phase, amplitude = halves_of(table, tables, "offset")
    fit = halves(found, phase, amplitude)
    one = least_squares(found, [phase])
    mean = power(found)
    levels = {unit: float(row["l_dbc_hz"]) for unit, row in table.items()}
    pooled = noise.phase_ensemble([{"offset_hz": noise.OFFSET, "segment_s": noise.HANN_ENBW / float(table[u]["enbw_hz"]),
                                    "spectra": int(table[u]["spectra"]), **{key: float(table[u][key]) for key in ("enbw_hz", "carrier_hz")},
                                    "s_phi": 2.0 * 10.0 ** (levels[u] / 10.0)} for u in TWENTY])
    print(f"the twenty records at +{noise.OFFSET / 1e3:g} kHz: pooled {pooled['l_dbc_hz']:.2f} dBc/Hz")
    print(f"  on the phase half alone: residual {power([f - one[0] * q for f, q in zip(found, phase)]) / mean * 100:.2f} % of the mean power, "
          f"coherence {windows.agreement(found, [one[0] * q for q in phase])['coherence']:.4f}")
    print(f"  on the two halves: phase {fit['phase']:.5f} ({abs(fit['phase']):.4f} at {math.degrees(cmath.phase(fit['phase'])):+.1f} deg), "
          f"amplitude {fit['amplitude']:.5f} ({abs(fit['amplitude']):.4f} at {math.degrees(cmath.phase(fit['amplitude'])):+.1f} deg)")
    print(f"  amplitude over phase: {fit['ratio_db']:+.2f} dB, {fit['angle_deg']:+.1f} deg; residual {fit['share'] * 100:.2f} % of the mean power, "
          f"coherence {fit['coherence']:.4f}")
    phase_share = power([fit["phase"] * q for q in phase]) / mean
    amplitude_share = power([fit["amplitude"] * m for m in amplitude]) / mean
    print(f"  shares of the mean power: phase half {phase_share * 100:.2f} %, amplitude half {amplitude_share * 100:.2f} %")
    print(f"  levels: the phase half alone {pooled['l_dbc_hz'] + db(phase_share):.2f} dBc/Hz, the amplitude half "
          f"{pooled['l_dbc_hz'] + db(amplitude_share):.2f} dBc/Hz")
    spread = jackknife(table, tables)
    print(f"  jackknife over the twenty: ratio {spread['ratio_db'][0]:+.2f} +- {spread['ratio_db'][1]:.2f} dB ({spread['ratio_db'][2]:+.2f} to "
          f"{spread['ratio_db'][3]:+.2f}), angle {spread['angle_deg'][0]:+.1f} +- {spread['angle_deg'][1]:.1f} deg ({spread['angle_deg'][2]:+.1f} to "
          f"{spread['angle_deg'][3]:+.1f})")
    print("the records: unit, level, shares of the mean power (own, phase half, amplitude half, rest), amplitude and rest levels")
    for row in records.values():
        print(f"  {row['unit']} {float(row['l_dbc_hz']):8.2f} {float(row['record_share']):.4f} {float(row['phase_share']):.4f} "
              f"{float(row['amplitude_share']):.4f} {float(row['residual_share']):.4f} {float(row['amplitude_dbc_hz']):8.2f} {float(row['residual_dbc_hz']):8.2f}")
    print("the bins: frequency, |P| f, |A| f, A over P (dB, deg), residual on the phase half alone and on both, coherences, the controls")
    for row in every.values():
        print(f"  {row['name']} {float(row['frequency_hz']) / 1e3:6.2f} kHz {row['phase_f']} {row['amplitude_f']} {row['ratio_db']} {row['angle_deg']} "
              f"{float(row['residual_one']) * 100:.2f} % {float(row['residual_both']) * 100:.2f} % {row['coherence_one']} {row['coherence_both']} "
              f"{float(row['wrong_windows_share']) * 100:.1f} % {float(row['wrong_bin_share']) * 100:.1f} %")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    fit = commands.add_parser("fit", help="write the two tables; an existing one is not rewritten")
    fit.add_argument("--out", type=Path, default=HERE, help="the directory to write the two tables in (the record's)")
    commands.add_parser("summary")
    args = parser.parse_args()
    if args.command == "fit":
        table, tables = windows.records(), windows.stream()
        write(args.out / RECORD.name, RECORD_FIELDS, record_rows(table, tables))
        write(args.out / BINS.name, BIN_FIELDS, bin_rows(table, tables))
    else:
        summary()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
