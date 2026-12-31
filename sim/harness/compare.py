"""Schematic against extracted: compare two DUT sweep records per fixture.

Reads ``corners/<record-id>/record.json`` of a schematic baseline and of a run
on an extracted netlist, over the same 25 conditions, and writes a Markdown
table of schematic value, extracted value and change. A negative-control
directory (AC decks with the DUT switched back to the schematic netlist) is
checked against the baseline bundles before anything is written.

    python3 -m harness.compare --pair N <schematic-id> <extracted-id> \\
        --pair H <schematic-id> <extracted-id> \\
        --negative-control <dir> --out <file.md>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path

from . import dut

CORNERS = dut.EXPERIMENT_DIR / "corners"
#: The single extracted observation that preceded these grids (layout record).
OBSERVATION = dut.REPO_ROOT / "layout" / "reports-r3" / f"pex-ac_N_tt_25c_3.30v.{dut.OUT_NAME}"
ANALYZED_STATES = ("ok", "no_oscillation", "no_root")


def _finite(value) -> float | None:
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def _scaled(key: str, scale: float = 1.0):
    return lambda p: None if _finite(p.get(key)) is None else p[key] * scale


def _clock_rise_ms(p: dict) -> float | None:
    clock = p.get("clock_start") or {}
    return clock["first_rise_s"] * 1e3 if clock.get("status") == "observed" else None


#: (label, value of a point, format, badness of a value at a point: the
#: condition with the largest badness is marked as the worst)
QUANTITIES = (
    ("R_neg (ohm)", _scaled("r_neg_ohm"), ".1f", lambda v, p: -v),
    ("Margin, R_neg / 60 ohm (limit >= 3)", _scaled("margin"), ".2f", lambda v, p: -v),
    ("AC-root pull (ppm), worst = largest magnitude", _scaled("pull_ac_ppm"), "+.1f", lambda v, p: abs(v)),
    ("CLK pull (ppm), worst = largest magnitude", _scaled("pull_ppm"), "+.0f", lambda v, p: abs(v)),
    ("Swing Vpp (V), worst = smallest", _scaled("vpp_v"), ".4f", lambda v, p: -v),
    ("Motional current I_m,rms (mA), worst = largest", _scaled("irms_a", 1e3), ".4f", lambda v, p: v),
    ("P_xtal (uW), worst = largest", _scaled("p_xtal_uw"), ".2f", lambda v, p: v),
    ("t90 (ms), worst = latest", _scaled("t90_s", 1e3), ".3f", lambda v, p: v),
    ("Settle time (ms), worst = latest", _scaled("settle_s", 1e3), ".3f", lambda v, p: v),
    ("First qualifying clock rise (ms), worst = latest", _clock_rise_ms, ".4f", lambda v, p: v),
    ("Duty (%), worst = furthest from 50", _scaled("duty", 100), ".2f", lambda v, p: abs(v - 50)),
    ("CLK low, maximum (V), worst = highest", _scaled("clk_low_max_v"), ".3f", lambda v, p: v),
    ("CLK high, minimum (V), worst = lowest fraction of VDD", _scaled("clk_high_min_v"), ".3f",
     lambda v, p: -v / p["condition"]["vdd"]),
    ("I-ACT (uA), worst = largest", _scaled("i_act_uA"), ".0f", lambda v, p: v),
    ("I-OFF (nA), worst = largest magnitude", _scaled("i_off_uA", 1e3), ".2f", lambda v, p: abs(v)),
    ("CLK_OFF maximum (V), worst = largest magnitude", _scaled("clk_off_max_v"), ".4f", lambda v, p: abs(v)),
)


def worst(points: dict[str, dict], value, badness) -> str | None:
    """Condition id of the worst measured value, or ``None`` without one."""
    scored = [(badness(value(p), p), cid) for cid, p in points.items() if value(p) is not None]
    return max(scored, key=lambda item: item[0])[1] if scored else None


def load(record_id: str, fixture: str) -> tuple[dict, dict[str, dict]]:
    """A bundle's record and its points by condition id, for one fixture."""
    bundle = CORNERS / record_id
    record = json.loads((bundle / "record.json").read_text())
    points = {p["condition"]["id"]: p for p in record["points"] if p["fixture"] == fixture}
    # The flat point keeps the AC execution evidence. For a transient error
    # the simulator's exit/timeout is only in the per-unit archive.
    for cid, point in points.items():
        unit = bundle / f"tran_{fixture}_{cid}.json"
        if point["tran_status"] == "error" and unit.is_file():
            point["tran_simulation"] = json.loads(unit.read_text()).get("simulation", {})
    return record, points


def confirmed_run(state: str | None, simulation: dict) -> bool:
    """An analyzed waveform/sweep, or a deck-bound simulator exit or timeout."""
    return state in ANALYZED_STATES or (
        bool(simulation.get("deck_sha256"))
        and (simulation.get("exit_code") is not None or simulation.get("status") == "timeout")
    )


def status(point: dict | None) -> str:
    """Which of the two runs of a condition produced a result."""
    if point is None:
        return "**missing from the record**"
    parts = []
    ac = point["ac"]
    for kind, state, message, sim in (
        ("AC", ac.get("status"), ac.get("message"), ac.get("simulation", {})),
        ("transient", point["tran_status"], point["tran_message"], point.get("tran_simulation", {})),
    ):
        if state in ANALYZED_STATES:
            parts.append(f"{kind} done")
        else:
            label = "ran with error" if confirmed_run(state, sim) else "execution unconfirmed"
            parts.append(f"**{kind} {label}** ({message or state or 'no result'})")
    return ", ".join(parts)


def quantity_table(label: str, value, spec: str, badness, pairs: dict) -> list[str]:
    head, rule = ["Condition"], ["---"]
    for fixture in pairs:
        head += [f"{fixture} schematic", f"{fixture} extracted", f"{fixture} change"]
        rule += ["---:"] * 3
    lines = [f"### {label}", "", "| " + " | ".join(head) + " |", "|" + "|".join(rule) + "|"]
    marks = {(f, side): worst(points, value, badness)
             for f, sides in pairs.items() for side, points in enumerate(sides)}
    for condition in dut.CONDITIONS:
        cells = [condition.id]
        for fixture, sides in pairs.items():
            values = []
            for side, points in enumerate(sides):
                point = points.get(condition.id)
                v = value(point) if point else None
                values.append(v)
                text = "n/a" if v is None else format(v, spec)
                cells.append(f"**{text}**" if marks[fixture, side] == condition.id else text)
            sch, ext = values
            sign = spec if spec.startswith("+") else "+" + spec
            cells.append("n/a" if sch is None or ext is None else format(ext - sch, sign))
        lines.append("| " + " | ".join(cells) + " |")
    return lines + [""]


def negative_control(directory: Path, pairs: dict, ids: dict) -> list[str]:
    """Check the schematic-netlist AC decks against the baseline bundles."""
    manifest = json.loads((directory / "units.json").read_text())
    report = {u["id"]: u for u in json.loads((directory / "report.json").read_text())["units"]}
    lines = [("| Unit | Deck identical to the baseline's | R_neg, control (ohm) | R_neg, schematic record (ohm) "
              "| R_neg, extracted (ohm) |"), "|---|---|---:|---:|---:|"]
    for unit in manifest["units"]:
        deck = (directory / unit["deck"]).read_bytes()
        baseline = (CORNERS / ids[unit["fixture"]][0] / unit["deck"]).read_bytes()
        if report[unit["id"]]["status"] != "pass" or report[unit["id"]]["deck_sha256"] != hashlib.sha256(deck).hexdigest():
            raise ValueError(f"negative control {unit['id']} did not run the archived deck")
        r_neg = dut.analyze_ac((directory / f"{unit['id']}.{dut.OUT_NAME}").read_text(),
                               dut.FIXTURES[unit["fixture"]]).get("r_neg_ohm")
        sch, ext = (side.get(unit["condition"], {}).get("r_neg_ohm") for side in pairs[unit["fixture"]])
        if deck != baseline or r_neg is None or sch is None or not math.isclose(r_neg, sch, rel_tol=1e-6):
            raise ValueError(f"negative control {unit['id']} does not reproduce the schematic baseline")
        lines.append(f"| {unit['id']} | yes | {r_neg:.2f} | {sch:.2f} | {'n/a' if ext is None else format(ext, '.2f')} |")
    return lines


def render(ids: dict[str, tuple[str, str]], control: Path, output_dir: Path | None = None) -> str:
    output_dir = control if output_dir is None else output_dir
    records_dir = os.path.relpath(dut.EXPERIMENT_DIR / "records", output_dir)
    control_link = os.path.relpath(control / "negative-control", output_dir)
    records, pairs = {}, {}
    for fixture, (sch, ext) in ids.items():
        (rs, ps), (re_, pe) = load(sch, fixture), load(ext, fixture)
        records[fixture] = (rs, re_)
        pairs[fixture] = (ps, pe)
    observed = dut.analyze_ac(OBSERVATION.read_text(), dut.FIXTURES["N"])["r_neg_ohm"]
    lines = [
        "# pierce_osc_v3 feasibility grids: schematic against extracted netlist",
        "",
        "Generated by `python3 -m harness.compare` from the records below.",
        "MIM capacitor corners, mismatch and noise are not covered. No specification row is claimed.",
        "",
        "| Mode | Schematic record | Extracted record | Extracted netlist sha256 | GDS sha256 |",
        "|---|---|---|---|---|",
    ]
    for fixture, (sch, ext) in ids.items():
        record = records[fixture][1]
        lines.append(f"| {fixture} | [`{sch}`]({records_dir}/{sch}.md) | [`{ext}`]({records_dir}/{ext}.md) | "
                     f"`{record['dut_sha256']}` | `{record.get('gds_sha256', 'not recorded')}` |")
    lines += ["", "## Margin against the feasibility limit of 3", "",
              ("| Mode | Smallest, schematic | Smallest, extracted | Extracted conditions below 3 | "
               "Change in margin over the grid (%) |"), "|---|---|---|---|---|"]
    for fixture, (ps, pe) in pairs.items():
        cells = [fixture]
        for points in (ps, pe):
            cid = worst(points, _scaled("margin"), lambda v, p: -v)
            cells.append("n/a" if cid is None else f"{points[cid]['margin']:.2f} at {cid}")
        missing = [c.id for c in dut.CONDITIONS if _finite(pe.get(c.id, {}).get("margin")) is None]
        below = [c for c, p in pe.items() if _finite(p.get("margin")) is not None and p["margin"] < 3]
        cells.append((", ".join(below) or "none") + (f"; no margin measured at {', '.join(missing)}" if missing else ""))
        change = [100 * (pe[c]["margin"] / ps[c]["margin"] - 1) for c in pe
                  if c in ps and _finite(pe[c].get("margin")) is not None and _finite(ps[c].get("margin"))]
        cells.append(f"{min(change):+.2f} to {max(change):+.2f}" if change else "n/a")
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "## Nominal N against the earlier observation", ""]
    nominal = pairs["N"][1].get(dut.NOMINAL.id, {}).get("r_neg_ohm")
    lines += [f"The committed observation (`{OBSERVATION.relative_to(dut.REPO_ROOT)}`) gives R_neg "
              f"{observed:.2f} ohm. The grid's nominal N point gives "
              f"{'n/a' if nominal is None else format(nominal, '.2f')} ohm"
              + ("." if nominal is None else f", a difference of {nominal - observed:+.4f} ohm."),
              "", "## Negative control: DUT switched back to the schematic netlist", "",
              ("AC decks composed with `--dut-netlist design/netlist/pierce_osc_v3.spice` and run locally "
               f"([evidence]({control_link}/)). Each equals the baseline's deck byte for byte "
               "and reproduces its R_neg, so the netlist selection takes effect."), ""]
    lines += negative_control(control / "negative-control", pairs, ids)
    lines += ["", "## Completion", ""]
    expected = {c.id for c in dut.CONDITIONS}
    for fixture, (_, points) in pairs.items():
        count = sum(confirmed_run(p["tran_status"], p.get("tran_simulation", {}))
                    for cid, p in points.items() if cid in expected)
        lines.append(f"- {fixture} has confirmed transient runs at {count} of {len(expected)} conditions.")
    lines += ["", "| Condition | " + " | ".join(f"{f} extracted" for f in pairs) + " |",
              "|---|" + "---|" * len(pairs)]
    for condition in dut.CONDITIONS:
        lines.append(f"| {condition.id} | " + " | ".join(status(pe.get(condition.id)) for _, pe in pairs.values()) + " |")
    lines += ["", "## Every quantity at every condition", "",
              ("Bold marks the worst condition of each column. `n/a` is a value the run did not yield. Change is "
               "extracted minus schematic. The transient row verdicts of both baselines are `incomplete`, so these "
               "are measured values, not verdicts."), ""]
    for label, value, spec, badness in QUANTITIES:
        lines += quantity_table(label, value, spec, badness, pairs)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness.compare", description=__doc__.split("\n\n")[0])
    parser.add_argument("--pair", nargs=3, action="append", required=True,
                        metavar=("FIXTURE", "SCHEMATIC_ID", "EXTRACTED_ID"))
    parser.add_argument("--negative-control", type=Path, required=True,
                        help="directory holding negative-control/")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    text = render({f: (sch, ext) for f, sch, ext in args.pair}, args.negative_control.resolve(),
                  args.out.resolve().parent)
    with open(args.out, "x", encoding="utf-8") as fh:
        fh.write(text)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
