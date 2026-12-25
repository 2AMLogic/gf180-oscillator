#!/usr/bin/env python3
"""Build, verify, extract, measure and record the ``pierce_osc_v3`` top cell.

    python3 layout/run_checks.py                 # rerun every step and compare with the committed record
    python3 layout/run_checks.py --record DIR    # publish this run as a new record in DIR
    python3 layout/run_checks.py --build ...     # rewrite the GDS first, then verify it
    python3 layout/run_checks.py --check-record  # no PDK: the committed files and record are one revision

Run it with the pinned ``klt`` on PATH and the Python that holds that build
(``layout/README.md``). The steps run in this order and each one stops the
run when it fails:

1. ``python3 layout/toolchain_pin.py check`` -- before anything else.
2. The build reproduces the committed GDS byte for byte (``--check``).
3. The placement boundary drawn in the top cell is the one the keep-out
   table of ``layout_compose.py`` gives for the geometry of that GDS, and
   every rule of the table stands in the installed PDK deck.
4. ``klt drc``, the curated deck: no violation.
5. ``klt drc --engine both``: the PDK's own deck on the same layout. Every
   finding it reports must be one of the whole-die density rules, which a
   macro cannot satisfy without chip-level dummy fill; any other rule fails
   the run. ``--skip-native-deck`` omits it and records why.
6. ``klt lvs`` against the committed netlist: ``match``, 40 devices paired
   with their parameters, the six pins paired by name, every MOS body tied.
7. Planted defects through the same functions, each of which must be
   reported: a Metal1 spacing error (DRC), a via that shorts two nets (LVS),
   and a neighbour's shapes one grid step inside the placement boundary
   (DRC), beside the same neighbour at the boundary, which must be clean.
8. ``klt erc`` against ``erc-supply-spec.json``: each supply is one island in
   the drawn conductors, the supplies are not shorted, and every declared
   tap is checked and ties its well, or the substrate, to its net
   (``erc_status``). The antenna ratios the same report grades are recorded,
   not gated. A supply short and two removed ties planted in scratch copies
   must each be reported by the same spec.
9. ``klt extract --parasitics``: the extracted netlist and its report. The
   extracted devices are bound to the netlist's cards through the LVS net
   pairing and held against the LVS report's device names (``extraction.py``).
   A second ``klt extract --resistance-graph`` run, which writes no netlist,
   solves the terminal-to-terminal resistance on the critical nets.
10. AREA and AREA-EFF: the instance selection that binding gives, measured by
    ``measure_area.py``, and its two failure controls through the same
    command. A failing row is recorded as failed; it does not stop the run.
11. One nominal-N AC deck of ``sim/harness/dut.py`` in ngspice with the
    extracted netlist as its DUT, recorded as an observation.
    ``--skip-observation`` omits it and records why.
12. The identity record that ties the reports to the netlist, the GDS, the
    supply spec, the PDK, the toolchain and the decks, and lists the SHA-256
    of every report of the run.

A run writes its reports into a scratch directory of its own, never beside
the reports of another run. Without ``--record`` the run's identity record
is then compared with the committed one under ``layout/reports-r4/`` and the
scratch directory is discarded, so a rerun, a run that skips a step and an
interrupted run all leave the committed record as it was. ``--record DIR``
publishes the run instead: once every step has passed, its reports and its
identity record move into ``DIR`` together. Choose a new directory outside
every earlier record, and name the record it supersedes and why with
``--supersedes DIR --reason TEXT`` (``ROADMAP.md``): the earlier record is
read and left as it is.

Run the identity record's ``drc_check``, ``lvs_check``, ``erc_check``,
``extract_check`` and ``record_check`` commands from the checkout root. They
name the published reports and their inputs explicitly.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parent
REPO_ROOT = LAYOUT_DIR.parent

TOP = "pierce_osc_v3"
NETLIST = REPO_ROOT / "design" / "netlist" / f"{TOP}.spice"
GDS = LAYOUT_DIR / "gds" / f"{TOP}.gds"
REPORTS = LAYOUT_DIR / "reports-r4"  # the committed record; it supersedes layout/reports-r3
IDENTITY = f"{TOP}.identity.json"
PEX = f"{TOP}.pex.spice"
PINS = ("VDD", "VSS", "XIN", "XOUT", "EN", "CLKOUT")
DEVICES = 40

#: The supply electrical-rule check: the spec beside this runner and its report.
ERC_SPEC = LAYOUT_DIR / "erc-supply-spec.json"
ERC_REPORT = f"{TOP}.erc.json"
ERC_PDK = "gf180mcu"  # the name of klt erc's antenna-ratio limit table, not the PDK variant
SUPPLIES = ("VDD", "VSS")
ERC_TIES = ("nwell_vdd_tap", "substrate_vss_tap")  # the spec's ties[], in its order
#: ``klt erc`` exits 0 (clean), 3 (a violation) or 4 (nothing graded), and all
#: three wrote the report. The exit code follows ``status``, the antenna half.
ERC_EXIT = (0, 3, 4)
#: What the supply ERC of this record does not cover.
ERC_NOT_COVERED = (
    "the spacing between a tap and a diffusion: klt tap-distance is not run",
    "the deep N-well rail bindings: the cell draws no DNWELL and the spec "
    "declares no rail_bindings",
    "a supply cut where no second label sits: erc.unconnected_net counts "
    "labelled islands, so a severed rail that leaves the VDD or the VSS label "
    "on one piece only reads as one island",
    "the substrate as more than one body: the p-substrate is the complement of "
    "the drawn Nwell in the cell's extent, one asserted region, and it passes "
    "when any one contacted p+ tap in it reaches VSS",
    "the foundry's antenna rule: klt erc compares connected conductor area per "
    "gate area with the limit without a diode, where the PDK's deck measures "
    "perimeter times thickness and gives diode credit",
    "ESD, latch-up and IR drop",
)

PDK = "gf180mcuD"
DECK = "gf180mcu"
DECK_OPTIONS = {"poly_res": "1k", "mim_cap": "cap_mim_2f0_m4m5_noshield", "metal_top": "11K"}
NATIVE_DECK_VARS = ("variant=gf180mcuD", "run_mode=deep")

#: Rules of the PDK's own deck that a macro cannot satisfy: each one measures
#: coverage over the whole die and is met by dummy fill at chip assembly.
DENSITY_RULES = {
    "DCF.1b": "global density of active layers >= 25%",
    "M1.4": "Metal1 coverage > 30%",
    "M2.4": "Metal2 coverage > 30%",
    "M3.4": "Metal3 coverage > 30%",
    "M4.4": "Metal4 coverage > 30%",
    "M5.4": "Metal5 coverage > 30%",
    "MT.3": "MetalTop coverage > 30%",
    "PL.8": "Poly2 coverage 14%",
}

#: Why each LVS option is set. Every option that narrows the compare is named.
LVS_OPTIONS = {
    "combine_devices": True,
    "compare_mos_flavour": True,
    "anchor_top_level_pins": True,
    "strict_top_level_pin_count": True,
    "compare_parameters": {
        "ppolyf_u_1k": ["L", "W"],
        "cap_mim_2f0_m4m5_noshield": ["A", "P"],
    },
}
LVS_OPTION_REASONS = {
    "combine_devices": (
        "folds the fingers of every folded MOS unit and the series segments of every "
        "folded resistor on the layout side, and the m=10 expansion of MGAINN on the "
        "reference side, so each netlist instance pairs as one device"
    ),
    "compare_mos_flavour": "compares the MOS flavour, so a 3.3 V card pairs only with a 3.3 V device",
    "anchor_top_level_pins": "asserts each of the six pins against the same-named reference pin",
    "strict_top_level_pin_count": "a pin-count difference is a mismatch",
    "compare_parameters": (
        "adds the resistor L/W and capacitor A/P to the compare; without it KLayout "
        "compares only the primary R and C, which the reference conversion leaves as "
        "placeholders"
    ),
}
#: The parasitic extraction: every flag beyond the deck, the PDK, the top cell
#: and the pin order, and why it is set.
EXTRACT_FLAGS = ("--parasitics", "--critical-net-all", "--substrate-tie-ohms", "0")
EXTRACT_SETTINGS = {
    "--pins " + ",".join(PINS): (
        "the nets carrying these six labels become the ports of the subcircuit, in "
        "this order, and the twelve other named nets stay internal"
    ),
    "--parasitics": (
        "wiring resistance and capacitance are written into the netlist: without it "
        "klt extract writes devices and connectivity only"
    ),
    "--critical-net-all": (
        "same-layer coupling is computed for every net. By default only overlap "
        "between adjacent metal levels couples two nets, which leaves out the "
        "coupling between neighbouring tracks of one channel"
    ),
    "--substrate-tie-ohms 0": (
        "the substrate node the ground capacitors return to is tied to node 0. The "
        "layout taps the substrate to VSS in every NMOS unit; the default leaves "
        "that node floating behind 1e12 ohm, in series with every ground capacitor. "
        "The netlist is therefore only valid instantiated with VSS on node 0, as "
        "every deck of sim/harness/dut.py does"
    ),
}
#: Left at their defaults, and why.
EXTRACT_NOT_SET = {
    "--distributed-rc": (
        "it chains a net's whole resistance along the device positions, which klt "
        "extract documents as a proxy for the routing, and that resistance is the "
        "sum of the net's fragments even where they are in parallel (the report's "
        "by-level table: most of XIN's is the gate poly of 40 parallel fingers). "
        "No run with it is part of this record; whether the sign-off needs a "
        "distributed netlist is left to that step"
    ),
    "--safe-spice-names": "ngspice reads the names as written; the netlist is not edited after extraction",
}
#: What the extracted netlist does not carry, beyond the model text klt extract
#: writes into the report and the netlist header.
EXTRACT_LEAVES_OUT = (
    "coupling between conductors that are not on adjacent metal levels or side by "
    "side on one level, which includes the load capacitor plates to everything "
    "beneath them",
    "the path a current takes: each net is one resistance, the sum of its conductor "
    "fragments whether they are in series or in parallel, spread over one leg per "
    "device terminal. The gate poly of parallel fingers is summed the same way",
    "contact and via resistance: a net's resistance is the sheet resistance of its "
    "Poly2 and metal fragments and nothing else (wiring_resistance_levels)",
    "shielding of one conductor by another in the capacitance to the substrate node",
    "the substrate: one node tied to node 0, with no resistance between the taps "
    "and no well or junction element beyond those inside the PDK device models",
    "inductance, skin effect and any frequency dependence",
    "process spread of the wiring: the deck's nominal coefficients only "
    "(parasitic_corner nominal)",
    "everything outside the macro: pads, bond wires, the board and a neighbour's "
    "geometry",
)

#: The nets of the three extracted-critical structures of layout/README.md.
CRITICAL_NETS = ("ns", "gd", "n1", "XIN", "XOUT", "VSS")
LOAD_CAPACITORS = ("XC1", "XC2")
#: Nets on which the terminal-to-terminal resistance is also solved from the
#: drawn conductors: the reference resistor's node, the mirror's two gate nets
#: and the divider node. VSS has more ports than the solver takes.
GRAPH_NETS = ("ns", "n1", "gd", "XIN")

#: The nominal-N AC deck of an earlier record; the observation reruns it with
#: the extracted netlist in place of the reference netlist.
OBSERVATION_UNIT = "ac_N_tt_25c_3.30v"
OBSERVATION_BASE = (
    REPO_ROOT / "sim" / "dut-feasibility" / "corners" / "20261222-173835-ba0621e"
)

#: Neighbour controls: metal and well drawn against the boundary from outside.
NEIGHBOUR_WIDTH_UM = 2.0
NEIGHBOUR_STEP_DBU = 5  # one step of the 5 nm manufacturing grid
NEIGHBOUR_LAYERS = {
    "Nwell": (21, 0),
    "Metal1": (34, 0),
    "Metal2": (36, 0),
    "Metal3": (42, 0),
    "Metal4": (46, 0),
    "Metal5": (81, 0),
}

LVS_WARNING_CATEGORIES = {
    "device.geometry_not_compared",
    "device.parameter_excluded",
    "device.placeholder_value",
    "topology",
    "topology.top_level_pins_anchored",
}


class CheckError(RuntimeError):
    pass


def run(command, **kwargs):
    return subprocess.run(
        [str(c) for c in command], capture_output=True, text=True, check=False, **kwargs
    )


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise CheckError(message)


def klt(*args, output=None, ok=(0,), stdout=None, cwd=None):
    """Run the pinned ``klt`` and return its JSON envelope.

    ``ok`` lists the exit codes that still mean the command ran (``klt drc``
    exits 3 when it found violations); any other code is an error. ``stdout``
    names a file that receives the envelope as ``klt`` printed it, for a
    command whose own ``-o`` is not the report (``klt extract``). ``cwd`` is
    the directory the command runs in."""
    command = ["klt", *args, "--format", "json"]
    if output is not None:
        command += ["-o", str(output)]
    proc = run(command, cwd=cwd)
    if proc.returncode not in ok:
        raise CheckError(
            f"klt {' '.join(str(a) for a in args)} exited {proc.returncode}: "
            f"{(proc.stderr.strip() or proc.stdout.strip())[:800]}"
        )
    if stdout is not None:
        Path(stdout).write_text(proc.stdout)
    if output is not None:
        return json.loads(Path(output).read_text())
    return json.loads(proc.stdout)


# -- steps -----------------------------------------------------------------------


def pin_check():
    proc = run([sys.executable, LAYOUT_DIR / "toolchain_pin.py", "check"])
    require(proc.returncode == 0, f"toolchain pin check failed:\n{proc.stderr.strip()}")


def build(rebuild):
    args = [sys.executable, LAYOUT_DIR / "build_pierce_osc_v3.py"]
    args += [] if rebuild else ["--check"]
    proc = run(args)
    require(
        proc.returncode == 0,
        f"build {'failed' if rebuild else 'does not reproduce the committed GDS'}:\n{proc.stderr.strip()}",
    )
    # The record carries no host path: the build names the GDS where it wrote it.
    return proc.stdout.strip().replace(str(GDS), gds_relative())


def gds_relative():
    return GDS.relative_to(REPO_ROOT).as_posix()


def netlist_relative():
    return NETLIST.relative_to(REPO_ROOT).as_posix()


def run_drc(gds, output, crosscheck=False, portable=True):
    args = ["drc", gds, "--deck", DECK, "--pdk", PDK, "--top", TOP]
    if crosscheck:
        args += ["--engine", "both", "--timeout-s", "900"]
        args += [f"--deck-var={v}" for v in NATIVE_DECK_VARS]
    if portable:
        args.append("--portable-paths")
    return klt(*args, output=output, ok=(0, 3))


def check_drc(report):
    require(
        report["status"] == "clean",
        f"curated DRC: {report['violation_count']} violation(s) {report['rule_counts']}",
    )
    coverage = report["coverage"]
    require(coverage["rules_checked"], "curated DRC checked no rule")
    require(
        not coverage["skipped"], f"curated DRC skipped rules: {coverage['skipped']}"
    )
    require(
        not coverage["unchecked_rules"],
        f"curated DRC left rules unchecked: {coverage['unchecked_rules']}",
    )
    return {
        "status": report["status"],
        "deck": report["provenance"]["deck"],
        "rules_checked": coverage["rules_checked"],
        "rules_inapplicable": {r["id"]: r["reason"] for r in coverage["inapplicable"]},
        "unmodeled_rules": coverage["unmodeled_rules"],
        "approximated_rules": coverage["approximated_rules"],
    }


def check_crosscheck(report, top_box):
    """The native deck may report only whole-die density rules; each is waived by name."""
    curated, native = report["reports"]["curated"], report["reports"]["native"]
    require(
        curated["status"] == "clean",
        f"cross-check, curated side: {curated['rule_counts']}",
    )
    selection = native["native_deck"]["deck_selection"]
    require(
        not selection["omitted"] and not selection["not_reached"],
        f"PDK-native DRC did not run every rule deck: omitted {selection['omitted']}, "
        f"not reached {selection['not_reached']}",
    )
    waived, kept = [], []
    for violation in native["violations"]:
        rule = violation["rule"]
        box = violation.get("bbox")
        whole_cell = (
            box is not None
            and [box["left"], box["bottom"], box["right"], box["top"]] == top_box
        )
        if rule in DENSITY_RULES and whole_cell:
            waived.append({"rule": rule, "rule_text": DENSITY_RULES[rule]})
        else:
            kept.append(violation)
    require(
        not kept,
        f"PDK-native DRC reports {len(kept)} finding(s) outside the waived density rules: "
        f"{[v['rule'] for v in kept][:10]}",
    )
    return {
        "status": "clean_outside_density_rules",
        "deck": report["identity"]["native_deck"],
        "deck_file": native["native_deck"]["deck_file"],
        "deck_vars": dict(var.split("=") for var in NATIVE_DECK_VARS),
        "rule_decks_started": len(selection["started"]),
        "rule_categories": len(native["coverage"]["rule_categories"]),
        "klayout_binary": native["environment"],
        "klayout_version": report["identity"]["native_klayout_version"],
        "comparison_state": report["comparison"]["state"],
        "waived": waived,
        "waiver_reason": (
            "each is a coverage rule over the whole die, met by dummy fill at chip assembly; "
            "a macro is measured without fill"
        ),
    }


def run_lvs(gds, output, portable=True):
    request = {
        "layout": {
            "file": str(Path(gds).resolve()),
            "deck": DECK,
            "top": TOP,
            "deck_options": DECK_OPTIONS,
            "declared_pins": list(PINS),
        },
        "reference": {
            "netlist": str(NETLIST.resolve()),
            "top": TOP,
            "form": "subckt-call",
            "deck": DECK,
        },
        "options": LVS_OPTIONS,
    }
    if portable:
        request["portable_paths"] = True
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(request, handle, indent=1)
        path = handle.name
    try:
        return klt("lvs", path, output=output, ok=(0, 3, 4))
    finally:
        Path(path).unlink()


def check_lvs(report):
    require(
        report["status"] == "match",
        f"LVS {report['status']}: {report['category_counts']}",
    )
    devices = report["counts"]["devices"]
    require(
        devices == {"layout": DEVICES, "reference": DEVICES, "matched": DEVICES},
        f"LVS device counts {devices}, expected {DEVICES} paired on each side",
    )
    pins = report["counts"]["pins"]
    require(
        pins == {"layout": len(PINS), "reference": len(PINS), "matched": len(PINS)},
        f"LVS pin counts {pins}",
    )
    paired = {
        c["reference"]: c["layout"]
        for c in report["net_correspondence"]
        if c.get("pin")
    }
    require(paired == {p: p for p in PINS}, f"LVS pin pairing {paired}")
    require(
        report["body_verification"]["status"] == "verified",
        f"MOS bodies: {report['body_verification']}",
    )
    unknown = sorted(
        {m["category"] for m in report["mismatches"]} - LVS_WARNING_CATEGORIES
    )
    require(not unknown, f"LVS findings outside the disclosed ones: {unknown}")
    coverage = {c["class"]: c["compared"] for c in report["device_parameter_coverage"]}
    require(
        coverage
        == {
            "cap_mim_2f0_m4m5_noshield": ["A", "P"],
            "nfet": ["L", "W"],
            "pfet": ["L", "W"],
            "ppolyf_u_1k": ["L", "W"],
        },
        f"LVS compared parameters {coverage}",
    )
    return {
        "status": report["status"],
        "counts": report["counts"],
        "request": "run_checks.py generates a temporary JSON request and passes it to klt lvs.",
        "pins_paired": {p: paired[p] for p in PINS},
        "options": report["options"],
        "option_reasons": LVS_OPTION_REASONS,
        "findings": sorted(
            f"{m['severity']} {m['category']}" for m in report["mismatches"]
        ),
        "compared_parameters": coverage,
        "body_verification": report["body_verification"]["status"],
        "deck": report["provenance"]["deck"],
    }


# -- the supply electrical-rule check --------------------------------------------------


def erc_relative(path):
    """A path as ``klt erc`` names it: relative to the checkout root, or as it is."""
    path = Path(path).resolve()
    if path.is_relative_to(REPO_ROOT):
        return path.relative_to(REPO_ROOT).as_posix()
    return str(path)


def erc_command(gds, spec):
    """The ``klt erc`` arguments of a run, the layout and the spec as the report names them."""
    return ["erc", str(gds), str(spec), "--top", TOP, "--deck", DECK, "--pdk", ERC_PDK]


def run_erc(gds, output, spec=ERC_SPEC):
    """``klt erc`` on ``gds`` against the supply spec: the report.

    The report echoes the layout and the spec as they are named here, and
    ``klt erc --check`` reads them back: the layout relative to the repository
    of the report, the spec relative to the working directory. So both are
    named relative to the checkout root and the command runs there. A layout
    outside the checkout is named by its path and reported as external.
    ``klt erc`` exits 3 when the antenna half found a violation and 4 when it
    graded nothing; what the report says is for ``check_erc``."""
    return klt(
        *erc_command(erc_relative(gds), erc_relative(spec)),
        output=output,
        ok=ERC_EXIT,
        cwd=REPO_ROOT,
    )


def erc_finding(finding):
    """The fields of one finding the record keeps."""
    keys = ("rule", "description", "net", "other_net", "layer", "via", "bbox")
    return {key: finding[key] for key in keys if key in finding}


def erc_antenna(report):
    """The antenna half of the report: what was graded, each gate, and every violation."""
    coverage = report["coverage"]
    limits = {}
    gates = []
    violations = []
    for gate in report["gates"]:
        entry = {
            "gate_id": gate["gate_id"],
            "net": gate["net"],
            "gate_area_um2": gate["gate_area_um2"],
            "antenna_verdict": gate["antenna_verdict"],
            "antenna_ratio": {},
        }
        for level in gate["levels"]:
            entry["antenna_ratio"][level["layer"]] = level["antenna_ratio"]
            if level["antenna_ratio_max"] is not None:
                limits[level["layer"]] = {
                    "max": level["antenna_ratio_max"],
                    "source": level["antenna_ratio_source"],
                }
            if level["verdict"] == "violate":
                violations.append(
                    {
                        "gate_id": gate["gate_id"],
                        "net": gate["net"],
                        "layer": level["layer"],
                        "antenna_ratio": level["antenna_ratio"],
                        "antenna_ratio_max": level["antenna_ratio_max"],
                        "gate_area_um2": gate["gate_area_um2"],
                        "has_contacted_diffusion": gate.get("has_contacted_diffusion"),
                        "remedy": level["remedy"],
                    }
                )
        gates.append(entry)
    return {
        "status": report["status"],
        "pdk": report["pdk"],
        "limits": limits,
        "checked": len(coverage["checked"]),
        "skipped": coverage["skipped"],
        "inapplicable": coverage["inapplicable"],
        "gates": gates,
        "violations": violations,
        "standing": (
            "recorded and not gated: the step gates on erc_status. The ratio is "
            "connected conductor area over gate area against the limit without "
            "a diode, an approximation of the foundry rule"
        ),
    }


def erc_summary(report):
    """What the identity record keeps of one ``klt erc`` report; a function of the report alone."""
    provenance = report["provenance"]
    coverage = report["erc_coverage"]
    return {
        "status": report["status"],
        "erc_status": report["erc_status"],
        "exit_code": {"clean": 0, "clean_partial": 0, "violations": 3, "not_checked": 4}[
            report["status"]
        ],
        "erc_finding_count": report["erc_finding_count"],
        "findings": [erc_finding(f) for f in report["erc_findings"]],
        "command": "klt "
        + shlex.join(
            str(a)
            for a in erc_command(report["file"]["path"], report["spec"])
        ),
        "file": report["file"],
        "top": report["top"],
        "spec": {"path": report["spec"], "sha256": provenance["spec"]["content_hash"]},
        "gds_sha256": provenance["input"]["content_hash"].removeprefix("sha256:"),
        "deck": provenance["deck"],
        "nets": {
            n["name"]: {
                "matched_islands": n["matched_islands"],
                "expected_islands": n["expected_islands"],
            }
            for n in report["nets"]
        },
        "coverage": {
            "checked": coverage["checked"],
            "skipped": coverage["skipped"],
            "inapplicable": coverage["inapplicable"],
            "missing_tie_checked": coverage["missing_tie_checked"],
            "checked_by_assertion": coverage["checked_by_assertion"],
            "checked_by_well_assertion": coverage["checked_by_well_assertion"],
            "well_assertion_coverage": coverage["well_assertion_coverage"],
        },
        "bodies": provenance["substrate_bodies"],
        "label_layers": provenance["label_layers"],
        "devices": provenance["devices"],
        "ties": {
            "nwell_vdd_tap": "Comp under Nplus inside each drawn Nwell, reached through a Contact on Metal1, must reach VDD",
            "substrate_vss_tap": "Comp under Pplus outside every drawn Nwell, reached through a Contact on Metal1, must reach VSS",
        },
        "antenna": erc_antenna(report),
        "not_covered": list(ERC_NOT_COVERED),
    }


def erc_problems(report):
    """Every way one ``klt erc`` report falls short of the supply conditions, as strings.

    The report must be of the committed GDS against the committed spec, with
    the deck and the antenna table this record runs; each declared supply must
    be one island; every declared tie and the substrate-path short must be in
    ``checked`` and nothing in ``skipped``; and ``erc_status`` must be clean.
    The antenna half (``status``) is not graded here."""
    found = []

    def same(what, recorded, actual):
        if recorded != actual:
            found.append(f"{what}: {str(recorded)[:90]}, expected {str(actual)[:90]}")

    try:
        committed_gds = {"path": gds_relative(), "scope": "repo"}
    except ValueError:  # the GDS is not in the checkout; the report still names one that is
        committed_gds = {"path": None, "scope": "external"}
    same("ERC report layout", report["file"], committed_gds)
    same("ERC report top", report["top"], TOP)
    same("ERC report spec path", report["spec"], erc_relative(ERC_SPEC))
    same("ERC report pdk", report["pdk"], ERC_PDK)
    same("ERC report findings_only", report["findings_only"], False)
    same("ERC report antenna_tables_omitted", report["antenna_tables_omitted"], False)
    provenance = report["provenance"]
    same(
        "ERC report input",
        provenance["input"]["content_hash"],
        "sha256:" + sha256(GDS),
    )
    same(
        "ERC report supply spec",
        provenance["spec"]["content_hash"],
        "sha256:" + sha256(ERC_SPEC),
    )
    same("ERC report deck", (provenance.get("deck") or {}).get("name"), DECK)
    nets = {n["name"]: n for n in report["nets"]}
    same("ERC graded nets", list(nets), list(SUPPLIES))
    for name in SUPPLIES:
        if name in nets:
            same(
                f"supply {name} islands",
                (nets[name]["matched_islands"], nets[name]["expected_islands"]),
                (1, 1),
            )
    coverage = report["erc_coverage"]
    checked = coverage["checked"]
    skipped = [entry["id"] for entry in coverage["skipped"]]
    inapplicable = [entry["id"] for entry in coverage["inapplicable"]]
    for tie in ERC_TIES:
        identity = f"erc.missing_tie:{json.dumps([tie])}"
        same(f"tie {tie} checked", identity in checked, True)
        same(f"tie {tie} skipped", identity in skipped, False)
    for identity in ("erc.supply_short", "erc.supply_short.substrate"):
        same(f"{identity} checked", identity in checked, True)
        same(f"{identity} inapplicable", identity in inapplicable, False)
    same("ERC skipped work", skipped, [])
    same("ERC inapplicable work", inapplicable, [])
    same("ERC missing_tie_checked", coverage["missing_tie_checked"], True)
    same("ERC erc_status", report["erc_status"], "clean")
    if report["erc_status"] != "clean":
        found.append("ERC findings: " + json.dumps(report["erc_findings"])[:600])
    return found


def check_erc(report):
    """The supply conditions on the report of the committed GDS; what the record keeps."""
    problems = erc_problems(report)
    require(not problems, "supply ERC:\n  " + "\n  ".join(problems))
    return erc_summary(report)


#: The planted supply short: a Metal3 bridge this tall across the VDD and VSS pin trunks.
SUPPLY_SHORT_HEIGHT_UM = 0.30


def plant_supply_short(source, target):
    """A Metal3 bridge across the VDD and VSS pin trunks, where their labels sit.

    The six pins leave on Metal3 trunks in the spine, 0.38 µm apart. The bridge
    runs from the VDD trunk's left edge to the VSS trunk's right edge and is
    centred on the y of the two labels, so it touches those two trunks and
    nothing else. Returns its box in µm."""
    import klayout.db as kdb
    import layout_compose as lc

    layout, top = read_top(source)
    metal3 = layout.layer(*lc.METAL3)
    trunks = kdb.Region(top.shapes(metal3)).merged()
    labels = {}
    for text in kdb.Texts(top.shapes(layout.layer(*lc.METAL3_LABEL))).each():
        if text.string in SUPPLIES:
            labels[text.string] = (text.x, text.y)
    require(
        sorted(labels) == list(SUPPLIES),
        f"the top cell does not label {SUPPLIES} on Metal3: {sorted(labels)}",
    )
    at = {}
    for name, (x, y) in labels.items():
        under = trunks.interacting(kdb.Region(kdb.Box(x - 1, y - 1, x + 1, y + 1)))
        require(
            under.count() == 1,
            f"the {name} label sits on {under.count()} Metal3 trunks, expected one",
        )
        at[name] = under.bbox()
    vdd, vss = kdb.Region(at["VDD"]), kdb.Region(at["VSS"])
    half = round(um(SUPPLY_SHORT_HEIGHT_UM) / 2)
    y = labels["VDD"][1]
    bridge = kdb.Box(at["VDD"].left, y - half, at["VSS"].right, y + half)
    require(
        labels["VSS"][1] == y
        and not (kdb.Region(bridge) & vdd).is_empty()
        and not (kdb.Region(bridge) & vss).is_empty()
        and (kdb.Region(bridge) - vdd - vss).interacting(trunks - vdd - vss).is_empty(),
        "the Metal3 bridge would not join exactly the VDD and VSS trunks",
    )
    top.shapes(metal3).insert(bridge)
    layout.end_changes()
    write_gds(layout, target)
    return box_um(bridge, layout.dbu)


#: The layers a tap is read from: the diffusion, the implant that marks it and the well.
TAP_LAYERS = {"well": (21, 0), "comp": (22, 0)}

#: Each removed-tie control: the implant layer that marks the tap, and the net it must reach.
REMOVED_TIES = {
    "nwell": {"layer": (32, 0), "implant": "Nplus", "tie": "nwell_vdd_tap", "net": "VDD"},
    "substrate": {"layer": (31, 0), "implant": "Pplus", "tie": "substrate_vss_tap", "net": "VSS"},
}


def plant_removed_tie(source, target, which):
    """Remove the implant that marks a tap, so the tap is no longer one.

    With ``which`` ``nwell``, the Nplus under both tap strips of the leftmost
    drawn Nwell: that well then has no tap at all. With ``substrate``, the
    Pplus under every tap strip outside the drawn Nwells: the substrate has
    no tap at all. Only that implant changes; every other layer is checked to
    be as it was. Returns ``(the removed region's box in µm, the implant's name)``."""
    import klayout.db as kdb

    layout, top = read_top(source)
    comp, implant = (layout.layer(*layer) for layer in (TAP_LAYERS["comp"], REMOVED_TIES[which]["layer"]))

    def flat(layer):
        return kdb.Region(top.begin_shapes_rec(layer)).merged()

    wells = flat(layout.layer(*TAP_LAYERS["well"]))
    if which == "nwell":
        leftmost = sorted(wells.each(), key=lambda p: (p.bbox().left, p.bbox().bottom))[0]
        remove = (flat(comp) & flat(implant) & kdb.Region(leftmost)).merged()
    else:
        remove = ((flat(comp) & flat(implant)) - wells).merged()
    require(not remove.is_empty(), f"no {REMOVED_TIES[which]['implant']} tap to remove")
    before = {}
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        before[(info.layer, info.datatype)] = flat(index)
    edits = {}
    iterator = kdb.RecursiveShapeIterator(layout, top, implant)
    for _ in iterator:
        cell, trans = iterator.cell(), iterator.trans()
        local = remove.transformed(trans.inverted())
        if not local.is_empty():
            edits[(cell.cell_index(), str(trans))] = (cell, local)
    for _, (cell, local) in edits.items():
        shapes = layout.cell(cell.cell_index()).shapes(implant)
        old = kdb.Region(shapes).merged()
        new = old - local
        if new.area() != old.area():
            shapes.clear()
            shapes.insert(new)
    layout.end_changes()
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        number, datatype = info.layer, info.datatype
        region, now = before[(number, datatype)], flat(index)
        if (number, datatype) == REMOVED_TIES[which]["layer"]:
            same = (now + remove) ^ region
            gone = (region - now) ^ remove
            require(
                same.is_empty() and gone.is_empty(),
                f"removing the {REMOVED_TIES[which]['implant']} changed more than the tap region",
            )
        else:
            require(
                (now ^ region).is_empty(),
                f"removing the tap changed layer {number}/{datatype}",
            )
    write_gds(layout, target)
    return box_um(remove.bbox(), layout.dbu), REMOVED_TIES[which]["implant"]


def erc_controls(gds, directory, reports):
    """The supply short and each removed tie must be reported by the same spec and the same call.

    Every copy goes through ``run_erc`` with the committed spec. A control
    that does not report its own finding, or one that reports only through the
    antenna half, stops the run."""
    short_gds = directory / "planted_supply_short.gds"
    at = plant_supply_short(gds, short_gds)
    report = run_erc(short_gds, reports / "control-planted-supply-short.erc.json")
    short = [
        f
        for f in report["erc_findings"]
        if f["rule"] == "erc.supply_short"
        and (f["net"], f["other_net"]) == SUPPLIES
    ]
    require(
        short and report["erc_status"] == "violations",
        f"the planted supply short was not reported: {report['erc_status']} "
        f"{[erc_finding(f) for f in report['erc_findings']]}",
    )
    found = {
        "supply_short": {
            "planted": (
                f"a {SUPPLY_SHORT_HEIGHT_UM:g} µm Metal3 bridge at {at} µm across the "
                "VDD and VSS pin trunks, where their labels sit"
            ),
            "control_gds_sha256": sha256(short_gds),
            "erc_status": report["erc_status"],
            "findings": [erc_finding(f) for f in report["erc_findings"]],
        },
        "removed_tie": {},
    }
    for which, expected in REMOVED_TIES.items():
        tie_gds = directory / f"removed_{which}_tie.gds"
        at, implant = plant_removed_tie(gds, tie_gds, which)
        report = run_erc(tie_gds, reports / f"control-removed-{which}-tie.erc.json")
        missing = [
            f
            for f in report["erc_findings"]
            if f["rule"] == "erc.missing_tie"
            and f["layer"] == expected["tie"]
            and f["net"] == expected["net"]
        ]
        require(
            missing and report["erc_status"] == "violations",
            f"the removed {which} tie was not reported: {report['erc_status']} "
            f"{[erc_finding(f) for f in report['erc_findings']]}",
        )
        found["removed_tie"][which] = {
            "planted": (
                f"the {implant} of "
                + ("both tap strips of the leftmost Nwell" if which == "nwell" else "every tap strip outside the drawn Nwells")
                + f" removed, the region at {at} µm"
            ),
            "control_gds_sha256": sha256(tie_gds),
            "erc_status": report["erc_status"],
            "findings": [erc_finding(f) for f in report["erc_findings"]],
        }
    return found


# -- planted defects ----------------------------------------------------------------


def plant_drc_violation(source, target):
    """Two Metal1 squares 0.10 µm apart above the cell: metal1.space.1 is 0.23 µm."""
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(source))
    top = layout.top_cell()
    box = top.bbox()
    metal1 = layout.layer(34, 0)
    y = box.top * layout.dbu + 3.0
    top.shapes(metal1).insert(kdb.Box(um(0.0), um(y), um(0.3), um(y + 0.3)))
    top.shapes(metal1).insert(kdb.Box(um(0.4), um(y), um(0.7), um(y + 0.3)))
    write_gds(layout, target)


def plant_lvs_mismatch(source, target):
    """One Via1 where a Metal1 column of one net crosses the Metal2 track of another.

    The crossing is found in the geometry: a column and a track that overlap
    and carry no via there are different nets, because the router only leaves
    a via where a terminal meets its own track. The planted via shorts them."""
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(source))
    top = layout.top_cell()
    metal1, metal2, via1 = (
        layout.layer(*layer) for layer in ((34, 0), (36, 0), (35, 0))
    )
    vias = kdb.Region(top.shapes(via1)).merged()
    tracks = [s.bbox() for s in top.shapes(metal2).each()]
    for column in (s.bbox() for s in top.shapes(metal1).each()):
        if column.width() != 280 or column.height() < 2000:
            continue
        for track in tracks:
            if track.height() != 420 or not column.overlaps(track):
                continue
            centre = kdb.Box(
                column.center().x - 130,
                track.center().y - 130,
                column.center().x + 130,
                track.center().y + 130,
            )
            if vias.interacting(kdb.Region(centre)).is_empty():
                top.shapes(via1).insert(centre)
                del vias, tracks
                layout.end_changes()
                write_gds(layout, target)
                return [
                    round(v * layout.dbu, 3)
                    for v in (centre.center().x, centre.center().y)
                ]
    raise CheckError("no column/track crossing of two nets found to plant a via on")


def um(value):
    return round(value * 1000)


def write_gds(layout, target):
    """Write a control GDS with the same fixed timestamps the build uses."""
    import klayout.db as kdb

    options = kdb.SaveLayoutOptions()
    options.gds2_write_timestamps = False
    Path(target).write_bytes(layout.write_bytes(options))


def controls(gds, directory, reports):
    """Both planted defects must be reported by the same functions as the real checks."""
    drc_gds = directory / "planted_drc_violation.gds"
    plant_drc_violation(gds, drc_gds)
    report = run_drc(
        drc_gds, reports / "control-planted-drc-violation.drc.json", portable=False
    )
    require(
        report["status"] == "violations"
        and report["rule_counts"].get("metal1.space.1", 0) >= 1,
        f"planted DRC violation was not reported: {report['status']} {report['rule_counts']}",
    )
    drc = {
        "status": report["status"],
        "rule_counts": report["rule_counts"],
        "planted": "two Metal1 squares 0.10 µm apart",
        "control_gds_sha256": sha256(drc_gds),
    }

    lvs_gds = directory / "planted_lvs_mismatch.gds"
    at = plant_lvs_mismatch(gds, lvs_gds)
    report = run_lvs(
        lvs_gds, reports / "control-planted-lvs-mismatch.lvs.json", portable=False
    )
    require(
        report["status"] == "mismatch",
        f"planted LVS mismatch was not reported: {report['status']}",
    )
    lvs = {
        "status": report["status"],
        "category_counts": report["category_counts"],
        "planted": f"one Via1 at {at} µm shorting a column to another net's track",
        "control_gds_sha256": sha256(lvs_gds),
    }
    return {"drc": drc, "lvs": lvs}


# -- the placement boundary ------------------------------------------------------------


def read_top(gds):
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(gds))
    top = layout.cell(TOP)
    require(top is not None, f"{gds}: no cell {TOP}")
    return layout, top


def box_um(box, dbu):
    return [round(v * dbu, 3) for v in (box.left, box.bottom, box.right, box.top)]


def rule_sources():
    """Hold the keep-out table against the installed PDK deck and the curated deck.

    Every rule's sentence must stand in the PDK rule deck file the table
    names, and a rule the curated deck also checks must have the same value
    there. Returns the SHA-256 of each PDK rule deck file read."""
    import layout_compose as lc

    decks = (
        Path(klt("pdk", "find", "--pdk", PDK)["assets"]["klayout"])
        / "tech"
        / "drc"
        / "rule_decks"
    )
    curated = {rule["id"]: rule for rule in klt("deck", "rules", "--deck", DECK)["rules"]}
    files = {}
    for rule in lc.KEEPOUT_RULES:
        path = decks / rule.deck_file
        require(path.is_file(), f"{rule.rule}: the PDK has no rule deck {rule.deck_file}")
        require(
            rule.cite in path.read_text(),
            f"{rule.rule}: {rule.deck_file} of the installed PDK does not state {rule.cite!r}",
        )
        files[rule.deck_file] = sha256(path)
        if rule.curated is not None:
            entry = curated.get(rule.curated)
            require(
                entry is not None and entry["value_um"] == rule.value_um,
                f"{rule.rule}: the curated deck's {rule.curated} is "
                f"{entry and entry['value_um']} µm, the keep-out table says {rule.value_um}",
            )
    return dict(sorted(files.items()))


def check_boundary(sources):
    """The drawn boundary is the one the keep-out table gives for this GDS.

    The boundary is read the way ``measure_area.py`` reads it: one rectangle
    on the boundary layer, directly in the top cell, enclosing everything.
    The keep-outs are then derived again from the geometry of the committed
    GDS, so an edit to the table, the geometry or the rectangle alone is
    reported here."""
    import layout_compose as lc
    import measure_area

    layout, top = read_top(GDS)
    layer = layout.layer(*lc.PR_BOUNDARY)
    try:
        drawn = measure_area.placement_boundary(layout, top, list(lc.PR_BOUNDARY))
    except ValueError as error:
        raise CheckError(f"placement boundary: {error}") from error
    elsewhere = sorted(
        cell.name
        for cell in layout.each_cell()
        if cell.cell_index() != top.cell_index() and not cell.shapes(layer).is_empty()
    )
    require(not elsewhere, f"cells below {TOP} draw on the boundary layer: {elsewhere}")
    geometry, keepouts = lc.placement_keepouts(layout, top)
    expected = lc.boundary_box(geometry, keepouts)
    require(
        drawn == expected,
        f"the drawn placement boundary {drawn} is not the {expected} the keep-out "
        "table gives for this geometry",
    )
    dbu = layout.dbu
    drawn_layers = set()
    for index in layout.layer_indexes():
        if index != layer and not top.bbox_per_layer(index).empty():
            info = layout.get_info(index)
            drawn_layers.add((info.layer, info.datatype))
    sides = {}
    for side in lc.SIDES:
        size, rule, inset = keepouts[side]
        require(rule is not None, f"no keep-out rule reaches the {side} side")
        sides[side] = {
            "keepout_um": round(size * dbu, 3),
            "rule": rule.rule,
            "layer": rule.name,
            "rule_value_um": rule.value_um,
            "layer_inset_um": round(inset * dbu, 3),
            "spacing_to": rule.to,
            "source": f"{rule.deck_file}: {rule.cite}",
        }
    return {
        "layer": list(lc.PR_BOUNDARY),
        "layer_name": "PR_bndry",
        "drawn_in": TOP,
        "bbox_um": box_um(drawn, dbu),
        "width_um": round(drawn.width() * dbu, 3),
        "height_um": round(drawn.height() * dbu, 3),
        "geometry_bbox_um": box_um(geometry, dbu),
        "keepouts": sides,
        "rule": (
            "on each side, the largest over the drawn layers of the layer's spacing "
            "rule less the distance from that side of the geometry to the layer's "
            "outermost shape"
        ),
        "rules": [
            {
                "layer": rule.name,
                "gds": list(rule.layer),
                "drawn": rule.layer in drawn_layers,
                "rule": rule.rule,
                "value_um": rule.value_um,
                "spacing_to": rule.to,
                "deck_file": rule.deck_file,
                "curated_rule": rule.curated,
            }
            for rule in lc.KEEPOUT_RULES
        ],
        "pdk_rule_decks_sha256": sources,
        "not_included": [
            {"rule": rule, "value_um": value, "spacing_to": what}
            for rule, value, what in lc.KEEPOUTS_NOT_INCLUDED
        ],
        "electrical_keepout": (
            "none: no specification row and no design record of this revision asks "
            "for a keep-out beyond the PDK's spacing rules, so the boundary carries "
            "none. The extraction of this record is of the macro alone; coupling "
            "from a neighbour into XIN and XOUT is not bounded by this boundary"
        ),
    }


def plant_neighbours(source, target, binding, step):
    """Draw a neighbour's shapes against the placement boundary.

    With ``step`` 0 a 2 µm frame of Nwell and of every metal surrounds the
    boundary and touches it from outside. Otherwise each side gets one strip
    on the layer whose rule sets that side's keep-out, ``step`` DBU inside
    the boundary."""
    import klayout.db as kdb
    import layout_compose as lc
    import measure_area

    layout, top = read_top(source)
    box = measure_area.placement_boundary(layout, top, list(lc.PR_BOUNDARY))
    width = um(NEIGHBOUR_WIDTH_UM)
    if step == 0:
        frame = kdb.Region(box.enlarged(width, width)) - kdb.Region(box)
        for layer in NEIGHBOUR_LAYERS.values():
            top.shapes(layout.layer(*layer)).insert(frame)
    else:
        strips = {
            "left": kdb.Box(box.left + step - width, box.bottom, box.left + step, box.top),
            "bottom": kdb.Box(box.left, box.bottom + step - width, box.right, box.bottom + step),
            "right": kdb.Box(box.right - step, box.bottom, box.right - step + width, box.top),
            "top": kdb.Box(box.left, box.top - step, box.right, box.top - step + width),
        }
        for side, rule in binding.items():
            top.shapes(layout.layer(*rule.layer)).insert(strips[side])
    layout.end_changes()
    write_gds(layout, target)


def rules_reported(report, native_deck):
    """``(curated rule counts, native rule counts outside the density rules)``."""
    if not native_deck:
        return dict(report["rule_counts"]), None
    curated, native = report["reports"]["curated"], report["reports"]["native"]
    selection = native["native_deck"]["deck_selection"]
    require(
        not selection["omitted"] and not selection["not_reached"],
        "PDK-native DRC did not run every rule deck on a neighbour control",
    )
    kept = {
        rule: count
        for rule, count in native["rule_counts"].items()
        if rule not in DENSITY_RULES
    }
    return dict(curated["rule_counts"]), kept


def neighbour_controls(gds, directory, reports, native_deck):
    """A neighbour at the boundary is clean; one grid step inside, every side is reported.

    Both layouts go through the same ``klt drc`` call as the real check. The
    second one must report exactly the rule that sets each side's keep-out,
    which shows the boundary is no larger on any side than its rule asks."""
    import layout_compose as lc

    layout, top = read_top(gds)
    _, keepouts = lc.placement_keepouts(layout, top)
    binding = {side: keepouts[side][1] for side in lc.SIDES}
    dbu = layout.dbu
    del layout, top

    at_gds = directory / "planted_neighbour_at_boundary.gds"
    plant_neighbours(gds, at_gds, binding, 0)
    curated, native = rules_reported(
        run_drc(
            at_gds,
            reports / "control-neighbour-at-boundary.drc.json",
            crosscheck=native_deck,
        ),
        native_deck,
    )
    require(
        not curated and not native,
        f"a neighbour drawn at the boundary is reported: curated {curated}, native {native}",
    )
    at = {
        "planted": (
            f"a {NEIGHBOUR_WIDTH_UM:g} µm frame of {', '.join(NEIGHBOUR_LAYERS)} around the "
            "boundary, touching it from outside"
        ),
        "control_gds_sha256": sha256(at_gds),
        "curated": {"status": "clean"},
        "native": (
            {"status": "clean_outside_density_rules"}
            if native_deck
            else {"status": "not_run"}
        ),
    }

    inside_gds = directory / "planted_neighbour_inside_boundary.gds"
    plant_neighbours(gds, inside_gds, binding, NEIGHBOUR_STEP_DBU)
    curated, native = rules_reported(
        run_drc(
            inside_gds,
            reports / "control-neighbour-inside-boundary.drc.json",
            crosscheck=native_deck,
        ),
        native_deck,
    )
    expected_curated = sorted(r.curated for r in binding.values() if r.curated)
    require(
        sorted(curated) == expected_curated,
        f"a neighbour inside the boundary: curated deck reports {curated}, "
        f"expected {expected_curated}",
    )
    expected_native = sorted(r.rule for r in binding.values())
    if native_deck:
        require(
            sorted(native) == expected_native,
            f"a neighbour inside the boundary: PDK-native deck reports {native}, "
            f"expected {expected_native}",
        )
    inside = {
        "planted": (
            "one strip per side on the layer whose rule sets that side's keep-out, "
            f"{NEIGHBOUR_STEP_DBU * dbu:g} µm inside the boundary: "
            + ", ".join(f"{side} {rule.name}" for side, rule in binding.items())
        ),
        "control_gds_sha256": sha256(inside_gds),
        "curated": {
            "rule_counts": curated,
            "not_modeled": sorted(
                r.rule for r in binding.values() if r.curated is None
            ),
        },
        "native": (
            {"rule_counts": native} if native_deck else {"status": "not_run"}
        ),
    }
    return {"at_boundary": at, "inside_boundary": inside}


# -- the extracted netlist ---------------------------------------------------------------


def pex_command(gds, netlist):
    args = ["extract", gds, "--deck", DECK, "--pdk", PDK, "--top", TOP]
    for key, value in DECK_OPTIONS.items():
        args += ["--deck-option", f"{key}={value}"]
    return [*args, "--pins", ",".join(PINS), *EXTRACT_FLAGS, "-o", netlist]


def run_extract(reports):
    """``klt extract --parasitics`` on the committed GDS: the netlist and its report."""
    netlist = reports / PEX
    report = klt(*pex_command(GDS, netlist), stdout=reports / f"{TOP}.extract.json")
    return report, netlist


def graph_command(gds):
    args = ["extract", gds, "--deck", DECK, "--pdk", PDK, "--top", TOP]
    for key, value in DECK_OPTIONS.items():
        args += ["--deck-option", f"{key}={value}"]
    args += ["--pins", ",".join(PINS), "--no-netlist", "--parasitics"]
    for net in GRAPH_NETS:
        args += ["--parasitics-net", net]
    return [*args, "--resistance-graph"]


def run_graph(reports):
    """``klt extract --resistance-graph`` on the critical nets; it writes no netlist."""
    return klt(*graph_command(GDS), stdout=reports / f"{TOP}.resistance-graph.json")


def check_graph(report, extract, bound):
    """The graph run is of the same GDS, deck and nets as the extracted netlist."""
    import extraction

    require(report["status"] == "extracted", f"klt extract --resistance-graph: {report['status']}")
    require(
        report["provenance"]["input"]["content_hash"] == "sha256:" + sha256(GDS)
        and report["provenance"]["deck"]["content_hash"]
        == extract["provenance"]["deck"]["content_hash"],
        "the resistance-graph run is not of the committed GDS and the extraction's deck",
    )
    require(
        report["netlist_sha256"] is None, "the resistance-graph run wrote a netlist"
    )
    try:
        nets = extraction.graph_report(report, extract, GRAPH_NETS, bound, GDS, TOP)
    except (KeyError, extraction.BindingError) as error:
        raise CheckError(f"resistance graph: {error!r}") from error
    star = {net["net"]: net["resistance_ohm"] for net in extract["parasitics"]["nets"]}
    for name, found in nets.items():
        require(
            found["series_sum_ohm"] == star[name],
            f"net {name}: the graph run's series sum {found['series_sum_ohm']} is not "
            f"the {star[name]} the netlist spreads",
        )
        require(
            "unresolved" not in found["ports"],
            f"net {name}: a graph port lies in no one card's cell: {found['ports']}",
        )
    return {
        "command": "klt " + shlex.join(str(a) for a in graph_command(gds_relative())),
        "standing": (
            "a diagnostic beside the netlist. The netlist carries the star of "
            "critical_nets and not these values. The graph follows the drawn "
            "conductors from terminal to terminal and adds the deck's resistance "
            "per contact and via; the star does neither"
        ),
        "nets": nets,
    }


def bind_devices(extract, lvs):
    """The leaf cell of every netlist card, agreed with the LVS report's device names."""
    import extraction
    from netlist_devices import parse_subckt

    try:
        bound = extraction.bind(extract, lvs, parse_subckt(NETLIST, TOP))
        paired = extraction.check_against_lvs(bound, lvs)
    except extraction.BindingError as error:
        raise CheckError(f"device binding: {error}") from error
    require(
        len(bound) == DEVICES and paired == DEVICES,
        f"{len(bound)} netlist cards bound and {paired} LVS devices found, expected {DEVICES}",
    )
    return bound


def check_extract(report, netlist, lvs, bound):
    """The extraction is of the committed GDS, with the settings and the form recorded."""
    import extraction

    require(report["status"] == "extracted", f"klt extract: {report['status']}")
    require(
        report["file"] == {"path": gds_relative(), "scope": "repo"},
        f"extraction input {report['file']}",
    )
    provenance = report["provenance"]
    require(
        provenance["input"]["content_hash"] == "sha256:" + sha256(GDS),
        "the extraction report does not name the committed GDS",
    )
    require(
        provenance["deck"]["content_hash"] == lvs["provenance"]["deck"]["content_hash"],
        "extraction and LVS ran different decks",
    )
    require(
        report["netlist_sha256"] == sha256(netlist),
        "the extraction report does not name the netlist beside it",
    )
    require(
        report["pin_count"] == len(PINS) and report["declared_pins"] == sorted(PINS),
        f"extracted ports {report['declared_pins']}",
    )
    form = extraction.netlist_cards(netlist.read_text(), TOP)
    require(
        form["subckt_line"] == f".SUBCKT {TOP} {' '.join(PINS)}",
        f"extracted subcircuit line {form['subckt_line']!r}",
    )
    counts = report["device_counts"]
    models = {"nfet": "nfet_03v3", "pfet": "pfet_03v3"}
    expected = {f"X {models.get(cls, cls)}": count for cls, count in counts.items()}
    cards = form["cards"]
    require(
        {form: n for form, n in cards.items() if form.startswith("X ")} == expected,
        f"device cards {cards}, extracted devices {counts}",
    )
    parasitics = report["parasitics"]
    tie = parasitics["substrate_dc_tie"]
    require(tie["mode"] == "hard", f"substrate tie {tie}")
    require(
        parasitics["critical_net_all"] and parasitics["lateral_coupling"] == "computed",
        "same-layer coupling was not computed for every net",
    )
    require(not parasitics["distributed_rc"], "the netlist is not the lumped one")
    require(
        cards.get("R") == parasitics["r_count"] + len(tie["nets"])
        and cards.get("C") == parasitics["c_count"] + parasitics["cc_count"]
        and set(cards) == set(expected) | {"R", "C"},
        f"netlist elements {cards} against the report's parasitic counts",
    )
    require(
        not parasitics["metals_without_coefficient"]
        and not parasitics["overlap_pairs_without_coefficient"],
        "the deck has no coefficient for a drawn conductor",
    )
    integrity = parasitics["integrity"]
    faults = {
        key: integrity[key]
        for key in (
            "open_nets",
            "island_components",
            "orphan_nodes",
            "short_candidates",
            "capacitance_mismatches",
        )
        if integrity[key]
    }
    require(not faults, f"parasitic network integrity: {faults}")
    for field in (
        "unmodelled_poly",
        "unsupported_devices",
        "dead_metal",
        "single_terminal_nets",
        "unbiased_pmos_body_nets",
        "resistor_bend_approximations",
        "split_net_labels",
        "merged_net_labels",
    ):
        require(not report[field], f"extraction reports {field}: {report[field]}")
    require(
        report["ignored_layers"] == [{"layer": 0, "datatype": 0, "shapes": 1}],
        f"layers outside the deck's connectivity: {report['ignored_layers']}",
    )
    by_name = {device["name"]: device for device in report["devices"]}
    segments = {
        b.card: len(b.devices) for b in bound if b.kind == "resistor"
    }
    capacitors = {
        b.card: by_name[b.devices[0]]["params"]["c_f"] for b in bound if b.kind == "capacitor"
    }
    try:
        nets = extraction.net_report(report, CRITICAL_NETS, bound)
        beneath = extraction.beneath_plates(GDS, TOP, bound, LOAD_CAPACITORS)
        pins = extraction.pin_labels(GDS, TOP, report, PINS)
        levels = extraction.resistance_levels(report)
        gates = extraction.gate_contacts(GDS, TOP, bound)
    except extraction.BindingError as error:
        raise CheckError(f"extraction: {error}") from error
    require(
        all(found["all_metal3_is_terminal"] for found in beneath.values()),
        f"another net's Metal3 lies under a load capacitor plate: {beneath}",
    )
    # Every Metal3-to-Metal4 coupling of the two plate nets, wherever it is drawn.
    plate_pairs = {
        net: extraction.adjacent_level_partners(report, net, (2, 3))
        for net in ("XIN", "XOUT")
    }
    return {
        "status": report["status"],
        "command": "klt " + shlex.join(str(a) for a in pex_command(gds_relative(), PEX)),
        "settings": EXTRACT_SETTINGS,
        "left_at_default": EXTRACT_NOT_SET,
        "deck": provenance["deck"],
        "gds_sha256": sha256(GDS),
        "netlist": PEX,
        "netlist_sha256": report["netlist_sha256"],
        "netlist_normalized_sha256": report["netlist_normalized_sha256"],
        "subckt_line": form["subckt_line"],
        "pins": pins,
        "pin_source": (
            "each port is the net carrying the Metal3 label (42/10) of that name in "
            "the top cell; --pins fixes which nets are ports and their order"
        ),
        "devices": {"leaf": report["device_count"], "by_class": counts},
        "cards": cards,
        "mos_card_form": (
            "X<n> d g s b nfet_03v3|pfet_03v3 L= W= AS= AD= PS= PD=: a call of the "
            "PDK device subcircuit, the form klt extract writes with --pdk; no MOS is "
            "written as an M model card"
        ),
        "instantiate_with": "VSS on node 0: the ground capacitors return to node 0 through the hard substrate tie",
        "model": parasitics["model"],
        "model_revision": parasitics["model_revision"],
        "leaves_out": list(EXTRACT_LEAVES_OUT),
        "wiring_resistance_levels": levels,
        "substrate_dc_tie": {"mode": tie["mode"], "resistance_ohm": tie["resistance_ohm"]},
        "totals": {
            "nets": report["net_count"],
            "resistors": parasitics["r_count"],
            "ground_capacitors": parasitics["c_count"],
            "coupling_capacitors": parasitics["cc_count"],
            "resistance_ohm": parasitics["total_resistance_ohm"],
            "ground_capacitance_ff": parasitics["total_capacitance_ff"],
            "coupling_capacitance_ff": parasitics["total_coupling_capacitance_ff"],
        },
        "warnings": {
            "count": len(report["warnings"]),
            "leg_resistance_spread": len(parasitics["leg_resistance_spread"]),
            "poly_dominant_nets": integrity["poly_dominant_nets"],
            "ignored_layers": report["ignored_layers"],
        },
        "critical_nets": nets,
        "critical_devices": {
            "XRS": {"cards": segments["XRS"], "form": "one ppolyf_u_1k card at the drawn 12 µm x 2 µm"},
            "divider": {
                "XCA_f": capacitors["XCA"],
                "XCD_f": capacitors["XCD"],
                "ratio_devices": capacitors["XCA"] / (capacitors["XCA"] + capacitors["XCD"]),
                "ratio_with_gd_wiring": capacitors["XCA"]
                / (
                    capacitors["XCA"]
                    + capacitors["XCD"]
                    + 1e-15
                    * (
                        nets["gd"]["substrate_capacitance_ff"]
                        + nets["gd"]["coupling_capacitance_ff"]
                    )
                ),
                "note": (
                    "arithmetic on the extracted values, taking all of gd's wiring "
                    "capacitance as a load on the divider node; not a simulation"
                ),
            },
            "mirror_fingers": {
                b.card: len(b.devices) for b in bound if b.card in ("MN1", "MN2", "MGAINN")
            },
            "gate_poly": gates,
        },
        "handed_over": {
            "load_capacitor_plates": {
                "carried": False,
                "what_is_carried": (
                    "the Metal4 bottom plates as capacitance to the substrate node "
                    "(by_level Metal4 of XIN and XOUT), computed as if nothing lay "
                    "between plate and substrate"
                ),
                "what_is_left_out": (
                    "coupling from either plate to the devices and wiring beneath it: "
                    "the model couples two nets only where their conductors overlap on "
                    "adjacent metal levels, and what lies beneath the plates is on "
                    "Comp, Poly2, Metal1 and Metal2, two or more levels below Metal4. "
                    "The only Metal3 under either plate is that plate's own terminal"
                ),
                "beneath": beneath,
                "metal3_metal4_coupling_partners_of_net": plate_pairs,
            },
            "segmented_resistor_heads": {
                "carried": True,
                "how": (
                    "one ppolyf_u_1k card per drawn segment, each with the two contacted "
                    "heads the PDK subcircuit adds to every card, and the joints' wiring "
                    "as parasitic resistance on the chain's internal nets"
                ),
                "cards_per_instance": segments,
            },
        },
    }


# -- the geometry rows ------------------------------------------------------------------


def run_measure(gds, selection, output):
    """``measure_area.py`` as the command it is; its stdout is the report.

    Exit 0 (both rows pass) and exit 1 (a row failed) are both completed
    measurements and both are recorded."""
    proc = run([sys.executable, LAYOUT_DIR / "measure_area.py", gds, selection])
    require(
        proc.returncode in (0, 1),
        f"measure_area.py exited {proc.returncode}: {proc.stderr.strip()}",
    )
    Path(output).write_text(proc.stdout)
    return json.loads(proc.stdout)


def area_summary(report):
    return {
        "top": report["top"],
        "dbu_um": report["dbu_um"],
        "spec_revision": report["spec_revision"],
        "boundary_width_um": report["boundary"]["width_um"],
        "boundary_height_um": report["boundary"]["height_um"],
        "AREA": {
            "mm2": report["area"]["mm2"],
            "limit_mm2": report["area"]["limit_mm2"],
            "verdict": report["area"]["verdict"],
            "stretch_limit_mm2": report["area"]["stretch_limit_mm2"],
            "meets_stretch": report["area"]["meets_stretch"],
        },
        "AREA-EFF": {
            "union_mm2": report["area_eff"]["union_mm2"],
            "utilization_pct": report["area_eff"]["utilization_pct"],
            "min_pct": report["area_eff"]["min_pct"],
            "verdict": report["area_eff"]["verdict"],
        },
        "instances_selected": len(report["instances"]),
    }


def measure_rows(bound, reports):
    """The selection the LVS-matched extraction gives, and AREA and AREA-EFF on it."""
    import extraction
    import layout_compose as lc

    try:
        selected = extraction.selection(GDS, TOP, lc.PR_BOUNDARY, bound)
    except extraction.BindingError as error:
        raise CheckError(f"selection: {error}") from error
    path = reports / f"{TOP}.selection.json"
    write_json(path, selected)
    report = run_measure(GDS, path, reports / f"{TOP}.area.json")
    summary = area_summary(report)
    summary["selection"] = {
        "file": path.name,
        "rule": (
            "one leaf cell per netlist card: the cell that draws the extracted "
            "devices LVS folds into that card. The leaf's box includes the unit's "
            "body taps, well and implants"
        ),
        "by_class": {
            kind: sum(1 for b in bound if b.kind == kind)
            for kind in ("mos", "resistor", "capacitor")
        },
        "leaf_devices": sum(len(b.devices) for b in bound),
    }
    return summary


AREA_CONTROLS = {
    "oversize": {"area": "fail", "area_eff": "pass"},
    "underused": {"area": "pass", "area_eff": "fail"},
}


def area_controls(directory, reports):
    """Both failure controls through ``measure_area.py``, each failing its own row."""
    proc = run([sys.executable, LAYOUT_DIR / "area_controls.py", directory])
    require(proc.returncode == 0, f"area_controls.py failed: {proc.stderr.strip()}")
    found = {}
    for name, expected in AREA_CONTROLS.items():
        report = run_measure(
            directory / f"{name}.gds",
            directory / f"{name}.json",
            reports / f"control-area-{name}.area.json",
        )
        verdicts = {row: report[row]["verdict"] for row in ("area", "area_eff")}
        require(
            report["kind"] == "control" and verdicts == expected,
            f"area control {name}: {verdicts}, expected {expected}",
        )
        found[name] = dict(
            area_summary(report), control_gds_sha256=report["gds_sha256"]
        )
    return found


# -- the nominal observation ------------------------------------------------------------


def harness_dut():
    """``sim/harness/dut.py``, the composer of every DUT deck in this repo."""
    sim = str(REPO_ROOT / "sim")
    if sim not in sys.path:
        sys.path.insert(0, sim)
    from harness import dut

    return dut


def simulate(deck, pdk_root):
    """One ``ngspice -b`` on ``deck``: ``(exit code, wrdata text, log, version)``.

    The deck names the PDK through ``$PDK_ROOT`` and writes its sweep beside
    itself, so it runs in a scratch directory of its own."""
    dut = harness_dut()
    banner = re.search(r"ngspice-\d+", run(["ngspice", "--version"]).stdout)
    version = banner.group(0) if banner else "unknown"
    with tempfile.TemporaryDirectory(prefix=f"{TOP}_ngspice_") as scratch:
        shutil.copy(deck, scratch)
        proc = run(
            ["ngspice", "-b", Path(deck).name],
            cwd=scratch,
            env=dict(os.environ, PDK_ROOT=str(pdk_root)),
        )
        out = Path(scratch) / dut.OUT_NAME
        data = out.read_text() if out.is_file() else ""
        log = (proc.stdout + proc.stderr).replace(str(pdk_root), "$PDK_ROOT")
        return proc.returncode, data, log.replace(scratch, "."), version


def observe(netlist, reports):
    """The harness's nominal-N AC deck with the extracted netlist as its DUT.

    The deck is the one an earlier record ran on the reference netlist, with
    the DUT lines replaced and nothing else changed. What it gives is recorded
    as an observation; it is no verdict on any specification row."""
    dut = harness_dut()
    fixture = dut.FIXTURES["N"]
    base = OBSERVATION_BASE / f"{OBSERVATION_UNIT}.spice"
    reference = [line.rstrip("\n") for line in NETLIST.read_text().splitlines()]
    require(
        dut.ac_deck(dut.NOMINAL, fixture, TOP, reference) == base.read_text(),
        f"sim/harness/dut.py no longer composes {base.relative_to(REPO_ROOT)}",
    )
    deck = reports / f"pex-{OBSERVATION_UNIT}.spice"
    deck.write_text(
        dut.ac_deck(dut.NOMINAL, fixture, TOP, netlist.read_text().splitlines())
    )
    code, data, log, version = simulate(deck, klt("pdk", "find", "--pdk", PDK)["root"])
    (reports / f"pex-{OBSERVATION_UNIT}.ngspice.txt").write_text(log)
    require(code == 0, f"ngspice exited {code} on the extracted netlist:\n{log[-800:]}")
    (reports / f"pex-{OBSERVATION_UNIT}.out.txt").write_text(data)
    found = dut.analyze_ac(data, fixture)
    require(found["status"] == "ok", f"nominal-N AC observation: {found}")
    supply = dut.parse_measures(log).get("actual_vdd")
    require(supply == dut.NOMINAL.vdd, f"the deck ran at VDD {supply}")
    before = json.loads((OBSERVATION_BASE / f"{OBSERVATION_UNIT}.json").read_text())
    return {
        "status": "ran",
        "standing": (
            "an observation. No specification row is claimed on it: the post-layout "
            "rows belong to the sign-off step"
        ),
        "deck": {
            "file": deck.name,
            "sha256": sha256(deck),
            "composed_by": "sim/harness/dut.py ac_deck: fixture N, tt, 25 °C, 3.3 V",
            "base_deck": {
                "path": base.relative_to(REPO_ROOT).as_posix(),
                "sha256": sha256(base),
            },
            "differs_from_base_in": "the DUT lines: the extracted netlist replaces the reference netlist",
            "instance": f"X1 vdd 0 xin xout en clk {TOP}",
        },
        "dut": {"file": netlist.name, "sha256": sha256(netlist)},
        "ngspice": version,
        "exit_code": code,
        "measured": {
            "vdd_v": supply,
            "f_root_hz": found["f_root_hz"],
            "re_zosc_ohm": found["re_zosc_ohm"],
            "r_neg_ohm": found["r_neg_ohm"],
        },
        "reference_netlist": {
            "record": (OBSERVATION_BASE / f"{OBSERVATION_UNIT}.json")
            .relative_to(REPO_ROOT)
            .as_posix(),
            "f_root_hz": before["f_root_hz"],
            "re_zosc_ohm": before["re_zosc_ohm"],
            "r_neg_ohm": before["r_neg_ohm"],
        },
        "change_from_reference": {
            "r_neg_ohm": found["r_neg_ohm"] - before["r_neg_ohm"],
            "r_neg_pct": 100 * (found["r_neg_ohm"] / before["r_neg_ohm"] - 1),
            "f_root_hz": found["f_root_hz"] - before["f_root_hz"],
            "f_root_ppm": 1e6 * (found["f_root_hz"] / before["f_root_hz"] - 1),
        },
    }


# -- identity ------------------------------------------------------------------------


def identity(gds_summary, boundary, results, reports, label):
    """The record of one run. ``reports`` holds that run's reports and nothing else;
    ``label`` is the directory the record is kept in, as the record names it."""
    drc, crosscheck, lvs = results["drc"], results["drc_native"], results["lvs"]
    erc = results["erc"]
    extraction = results["extraction"]
    observation = results["pex_observation"]
    version = klt("version")
    cell_hash = klt("cell-hash", GDS, "--cell", TOP)["cell_hash"]
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(GDS))
    box = layout.top_cell().bbox()
    return {
        "schema": "gf180-oscillator.layout.identity/2",
        "top": TOP,
        "netlist": {
            "path": netlist_relative(),
            "sha256": sha256(NETLIST),
            "devices": DEVICES,
            "pins": list(PINS),
        },
        "gds": {
            "path": gds_relative(),
            "sha256": sha256(GDS),
            "cell_hash": cell_hash,
            "bbox_um": [
                round(v * layout.dbu, 3)
                for v in (box.left, box.bottom, box.right, box.top)
            ],
            "cells": layout.cells(),
        },
        "boundary": boundary,
        "pdk": {
            "variant": PDK,
            "open_pdks": drc_pdk_version(),
            "deck_options": DECK_OPTIONS,
        },
        "klt": {
            "version": version["version"],
            "git_commit": version["git_commit"],
            "klayout_version": version["klayout_version"],
        },
        "klayout_application": (
            {
                "binary": crosscheck["klayout_binary"],
                "version": crosscheck["klayout_version"],
            }
            if "klayout_binary" in crosscheck
            else None
        ),
        "decks": {
            "drc_curated": drc["deck"],
            "drc_native": crosscheck.get("deck"),
            "lvs_extraction": lvs["deck"],
            "erc": erc["deck"],
            "parasitic_extraction": extraction["deck"],
        },
        "results": results,
        "build": gds_summary,
        "reports": {path.name: sha256(path) for path in sorted(reports.iterdir())},
        "rerun": {
            "pin_check": "python3 layout/toolchain_pin.py check",
            "build": "python3 layout/build_pierce_osc_v3.py",
            "build_check": "python3 layout/build_pierce_osc_v3.py --check",
            "drc": f"klt drc {gds_relative()} --deck {DECK} --pdk {PDK} --top {TOP} --portable-paths",
            "drc_check": shlex.join(
                ["klt", "drc", gds_relative(), "--check", f"./{label}/{TOP}.drc.json"]
            ),
            "drc_native": f"klt drc {gds_relative()} --engine both --deck {DECK} --pdk {PDK} --top {TOP} "
            + " ".join(f"--deck-var {v}" for v in NATIVE_DECK_VARS),
            "lvs": "python3 layout/run_checks.py",
            "lvs_check": shlex.join(
                [
                    "klt",
                    "lvs",
                    "--check",
                    f"./{label}/{TOP}.lvs.json",
                    "--layout",
                    gds_relative(),
                    "--reference",
                    netlist_relative(),
                ]
            ),
            "cell_hash": f"klt cell-hash {gds_relative()} --cell {TOP}",
            "erc": erc["command"],
            "erc_check": shlex.join(
                ["klt", "erc", "--check", f"./{label}/{ERC_REPORT}"]
            ),
            "extract": extraction["command"],
            "resistance_graph": extraction["resistance_graph"]["command"],
            "extract_check": shlex.join(
                [
                    "klt",
                    "extract",
                    gds_relative(),
                    "--check",
                    f"./{label}/{TOP}.extract.json",
                ]
            ),
            "area": shlex.join(
                [
                    "python3",
                    "layout/measure_area.py",
                    gds_relative(),
                    f"./{label}/{TOP}.selection.json",
                ]
            ),
            "area_controls": (
                "python3 layout/area_controls.py DIR, then python3 layout/measure_area.py "
                "DIR/oversize.gds DIR/oversize.json and the same for underused"
            ),
            **(
                {
                    "observation": shlex.join(
                        [
                            "env",
                            f"PDK_ROOT=<root reported by klt pdk find --pdk {PDK}>",
                            "ngspice",
                            "-b",
                            f"./{label}/{observation['deck']['file']}",
                        ]
                    )
                }
                if observation["status"] == "ran"
                else {}
            ),
            "record_check": shlex.join(
                ["python3", "layout/run_checks.py", "--check-record", f"./{label}"]
            ),
            "all": "python3 layout/run_checks.py",
        },
    }


def drc_pdk_version():
    return klt("pdk", "find", "--pdk", PDK)["version"]


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


# -- the record ----------------------------------------------------------------------


def record_label(directory):
    """Path from the checkout root to the record, including external archives."""
    return os.path.relpath(Path(directory).resolve(), REPO_ROOT)


def read_record(directory):
    """The identity record in ``directory``, once the directory is shown to be one run's set.

    Every report the record lists must be there with the SHA-256 the record
    gives it, and the directory must hold nothing else. A report rewritten
    by a later run, one left behind by a run that did not produce it, and a
    record without one of its reports all fail here."""
    directory = Path(directory)
    label = record_label(directory)
    require((directory / IDENTITY).is_file(), f"{label}: no identity record {IDENTITY}")
    record = json.loads((directory / IDENTITY).read_text())
    listed = record.get("reports")
    require(
        isinstance(listed, dict) and listed,
        f"{label}: the identity record lists no report",
    )
    present = sorted(p.name for p in directory.iterdir() if p.name != IDENTITY)
    require(
        present == sorted(listed),
        f"{label}: holds {present}, but its identity record lists {sorted(listed)}",
    )
    changed = sorted(n for n in listed if sha256(directory / n) != listed[n])
    require(
        not changed,
        f"{label}: {changed} do(es) not have the SHA-256 the identity record gives, "
        "so the reports are not the ones that record was written for",
    )
    return record


#: Rerun commands that address the place a record is published in.
LOCATED_COMMANDS = (
    "drc_check",
    "lvs_check",
    "erc_check",
    "extract_check",
    "area",
    "observation",
    "record_check",
)


def comparable(record, native_deck, observation=True):
    """What two runs on one layout must agree on.

    The build message describes the selected mode. Both modes identify the
    output by gds.sha256. Report hashes are specific to each run because DRC
    records include host PDK resolution and sync times, and the native deck
    logs timestamps. What a record supersedes is said once, when it is
    published. The extracted netlist is compared by its normalized hash, its
    parasitic totals and its critical nets: ``klt extract`` does not promise
    the numbering of unnamed nets across hosts, which the hash of the file
    follows. A partial rerun also omits the native-deck entries, and the
    observation when it was skipped."""
    record = copy.deepcopy(record)
    record.pop("build", None)
    record.pop("reports", None)
    record.pop("supersedes", None)
    # These commands address a publication location. Older records only saved LVS.
    rerun = record.get("rerun")
    if isinstance(rerun, dict):
        for command in LOCATED_COMMANDS:
            rerun.pop(command, None)
    results = record.get("results", {})
    results.get("extraction", {}).pop("netlist_sha256", None)
    results.get("pex_observation", {}).get("dut", {}).pop("sha256", None)
    results.get("pex_observation", {}).get("deck", {}).pop("sha256", None)
    if not native_deck:
        record.pop("klayout_application", None)
        record.get("decks", {}).pop("drc_native", None)
        results.pop("drc_native", None)
        for control in results.get("controls", {}).get("neighbour", {}).values():
            control.pop("native", None)
    if not observation:
        results.pop("pex_observation", None)
    return record


def superseded(directory, reason):
    """What a new record says of the one it replaces. That record is read, never written."""
    earlier = read_record(directory)
    return {
        "record": record_label(directory),
        "identity_sha256": sha256(Path(directory) / IDENTITY),
        "gds_sha256": earlier["gds"]["sha256"],
        "netlist_sha256": earlier["netlist"]["sha256"],
        "reason": reason,
    }


def check_superseded(record):
    """Each predecessor in the supersession chain still has its recorded contents."""
    seen = set()
    while entry := record.get("supersedes"):
        directory = (REPO_ROOT / entry["record"]).resolve()
        require(directory not in seen, f"cycle in superseded records at {directory}")
        seen.add(directory)
        record = read_record(directory)
        require(
            sha256(directory / IDENTITY) == entry["identity_sha256"],
            f"{entry['record']} is not the record this one superseded: its identity "
            "record has changed",
        )


def check_revision(directory):
    """Every way the committed files and the record in ``directory`` describe different revisions.

    The committed GDS and netlist are hashed and held against the identity
    record and against the input each report names; the supply spec against
    the hash the ERC report names, whose supply conditions are graded again
    on the committed report; the extracted netlist against the extraction
    report; the selection against the binding the extraction and LVS reports
    give; the area report against a fresh measurement of the committed GDS;
    the observation deck against the extracted netlist it must contain. Needs
    no PDK and no ``klt`` executable. Returns the disagreements, an empty
    list when there is none."""
    import extraction
    import layout_compose as lc
    import measure_area
    from netlist_devices import parse_subckt

    directory = Path(directory)
    record = read_record(directory)
    found = []

    def same(what, recorded, actual):
        if recorded != actual:
            found.append(f"{what}: {str(recorded)[:90]}, expected {str(actual)[:90]}")

    def load(name):
        return json.loads((directory / name).read_text())

    gds, netlist = sha256(GDS), sha256(NETLIST)
    same("identity record gds.sha256", record["gds"]["sha256"], gds)
    same("identity record netlist.sha256", record["netlist"]["sha256"], netlist)
    drc = load(f"{TOP}.drc.json")
    same("DRC report input", drc["provenance"]["input"]["content_hash"], f"sha256:{gds}")
    if f"{TOP}.drc-native.json" in record["reports"]:
        native = load(f"{TOP}.drc-native.json")
        same(
            "PDK-native DRC report input",
            native["identity"]["layout_content_hash"],
            f"sha256:{gds}",
        )
    lvs = load(f"{TOP}.lvs.json")
    same("LVS report layout", lvs["environment"]["layout_sha256"], gds)
    same("LVS report reference", lvs["environment"]["reference_sha256"], netlist)
    # Records before the supply ERC step hold no report of it.
    if ERC_REPORT in record["reports"]:
        erc = load(ERC_REPORT)
        found += erc_problems(erc)
        same("identity record ERC", record["results"]["erc"], erc_summary(erc))
    extract = load(f"{TOP}.extract.json")
    same(
        "extraction report input",
        extract["provenance"]["input"]["content_hash"],
        f"sha256:{gds}",
    )
    same("extraction report netlist", extract["netlist_sha256"], sha256(directory / PEX))
    same(
        "extraction deck",
        extract["provenance"]["deck"]["content_hash"],
        lvs["provenance"]["deck"]["content_hash"],
    )
    same(
        "identity record extraction netlist",
        record["results"]["extraction"]["netlist_sha256"],
        sha256(directory / PEX),
    )
    same(
        "resistance-graph report input",
        load(f"{TOP}.resistance-graph.json")["provenance"]["input"]["content_hash"],
        f"sha256:{gds}",
    )
    selected = load(f"{TOP}.selection.json")
    area = load(f"{TOP}.area.json")
    same("selection gds_sha256", selected["gds_sha256"], gds)
    same("area report gds_sha256", area["gds_sha256"], gds)
    same("area report spec_revision", area["spec_revision"], measure_area.SPEC_REVISION)
    same("identity record area", record["results"]["area"]["AREA"]["mm2"], area["area"]["mm2"])
    same(
        "identity record utilization",
        record["results"]["area"]["AREA-EFF"]["utilization_pct"],
        area["area_eff"]["utilization_pct"],
    )
    try:
        bound = extraction.bind(extract, lvs, parse_subckt(NETLIST, TOP))
        extraction.check_against_lvs(bound, lvs)
        same(
            "selection",
            selected,
            extraction.selection(GDS, TOP, lc.PR_BOUNDARY, bound),
        )
        same("area report", area, measure_area.measure(GDS, selected))
    except (ValueError, KeyError, TypeError, RuntimeError) as error:
        found.append(f"selection and area: {error}")
    observation = record["results"]["pex_observation"]
    if observation["status"] == "ran":
        deck = directory / observation["deck"]["file"]
        same("observation deck", observation["deck"]["sha256"], sha256(deck))
        if (directory / PEX).read_text() not in deck.read_text():
            found.append("observation deck: it does not contain the extracted netlist")
    try:
        check_superseded(record)
    except CheckError as error:
        found.append(str(error))
    return found


def differences(recorded, rerun, path=""):
    """Every entry on which two identity records differ, as ``a.b.c: record …, this run …``."""
    if isinstance(recorded, dict) and isinstance(rerun, dict):
        found = []
        for key in sorted(set(recorded) | set(rerun)):
            found += differences(
                recorded.get(key, "<absent>"),
                rerun.get(key, "<absent>"),
                f"{path}.{key}" if path else key,
            )
        return found
    if recorded == rerun:
        return []
    old, new = (json.dumps(value, sort_keys=True) for value in (recorded, rerun))
    return [f"{path}: record {old[:160]}, this run {new[:160]}"]


def publication_root(target):
    """Find the first new directory on the path to this record."""
    for parent in reversed(target.parents):
        if not parent.exists():
            return parent
        require(parent.is_dir(), f"{parent} is not a directory")
        if (parent / IDENTITY).is_file():
            raise CheckError(
                f"{target} is inside the record at {parent}. Choose a sibling directory."
            )
    if target.exists() or target.is_symlink():
        raise CheckError(
            f"{target} exists. A record is never written over: publish into a new directory."
        )
    return target


def publish(reports, target):
    """Publish the record and any missing parents in one rename.

    If another run publishes a record at a missing ancestor first, the
    rename fails because that directory is now nonempty."""
    root = publication_root(target)
    try:
        with tempfile.TemporaryDirectory(
            prefix=f".{root.name}.", dir=root.parent
        ) as staging:
            staged_root = Path(staging) / root.name
            staged_record = staged_root / target.relative_to(root)
            staged_record.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(reports, staged_record)
            staged_record.chmod(0o755)
            staged_root.rename(root)
    except OSError as error:
        raise CheckError(f"cannot publish the record as {target}: {error}") from error


def run_steps(rebuild, native_deck, reports, label, observation=True):
    """Steps 2 to 12. Every report is written into ``reports``; the identity record is returned."""
    summary = build(rebuild)
    print(f"build: {summary}")
    boundary = check_boundary(rule_sources())
    print(
        f"placement boundary: {boundary['width_um']} x {boundary['height_um']} µm, keep-outs "
        + ", ".join(
            f"{side} {entry['keepout_um']} µm ({entry['rule']})"
            for side, entry in boundary["keepouts"].items()
        )
    )
    drc = check_drc(run_drc(GDS, reports / f"{TOP}.drc.json"))
    print(
        f"DRC (curated deck {drc['deck']['content_hash']}): {drc['status']}, "
        f"{len(drc['rules_checked'])} rules checked"
    )
    if native_deck:
        import klayout.db as kdb

        layout = kdb.Layout()
        layout.read(str(GDS))
        box = layout.top_cell().bbox()
        crosscheck = check_crosscheck(
            run_drc(GDS, reports / f"{TOP}.drc-native.json", crosscheck=True),
            [box.left, box.bottom, box.right, box.top],
        )
        print(
            f"DRC (PDK-native deck): {crosscheck['status']}, {len(crosscheck['waived'])} "
            f"density rule(s) waived, {crosscheck['rule_decks_started']} rule decks started"
        )
    else:
        crosscheck = {
            "status": "not_run",
            "reason": "caller selected --skip-native-deck",
        }
        print("DRC (PDK-native deck): not run (--skip-native-deck)")
    lvs_report = run_lvs(GDS, reports / f"{TOP}.lvs.json")
    lvs = check_lvs(lvs_report)
    print(
        f"LVS: {lvs['status']}, {lvs['counts']['devices']}, pins {lvs['counts']['pins']}"
    )
    with tempfile.TemporaryDirectory(prefix=f"{TOP}_controls_") as scratch:
        found = controls(GDS, Path(scratch), reports)
        found["neighbour"] = neighbour_controls(GDS, Path(scratch), reports, native_deck)
    print(
        f"controls: DRC {found['drc']['status']} {found['drc']['rule_counts']}; "
        f"LVS {found['lvs']['status']}; neighbour at the boundary clean, inside it "
        f"{found['neighbour']['inside_boundary']['native'].get('rule_counts', found['neighbour']['inside_boundary']['curated']['rule_counts'])}"
    )
    erc = check_erc(run_erc(GDS, reports / ERC_REPORT))
    antenna = erc["antenna"]
    print(
        f"supply ERC: {erc['erc_status']}, "
        + ", ".join(
            f"{name} {n['matched_islands']} island" for name, n in erc["nets"].items()
        )
        + f", {len(ERC_TIES)} ties checked; antenna {antenna['status']}: "
        f"{len(antenna['violations'])} violation(s) on "
        + ", ".join(sorted({v["net"] for v in antenna["violations"]}) or ["no net"])
    )
    with tempfile.TemporaryDirectory(prefix=f"{TOP}_erc_") as scratch:
        found["erc"] = erc_controls(GDS, Path(scratch), reports)
    print(
        "ERC controls: supply short "
        + ", ".join(f["rule"] for f in found["erc"]["supply_short"]["findings"])
        + "; removed tie "
        + "; ".join(
            f"{which} {', '.join(f['rule'] for f in c['findings'])}"
            for which, c in found["erc"]["removed_tie"].items()
        )
    )
    extract_report, netlist = run_extract(reports)
    bound = bind_devices(extract_report, lvs_report)
    extracted = check_extract(extract_report, netlist, lvs_report, bound)
    extracted["resistance_graph"] = check_graph(run_graph(reports), extract_report, bound)
    totals = extracted["totals"]
    print(
        f"extraction: {extracted['devices']['leaf']} leaf devices bound to {len(bound)} "
        f"netlist cards, {totals['resistors']} R, {totals['ground_capacitors']} C to "
        f"substrate, {totals['coupling_capacitors']} C between nets"
    )
    area = measure_rows(bound, reports)
    print(
        f"AREA: {area['AREA']['mm2']:.6f} mm² {area['AREA']['verdict']} "
        f"(limit {area['AREA']['limit_mm2']}); AREA-EFF: "
        f"{area['AREA-EFF']['utilization_pct']:.2f} % {area['AREA-EFF']['verdict']} "
        f"(minimum {area['AREA-EFF']['min_pct']})"
    )
    with tempfile.TemporaryDirectory(prefix=f"{TOP}_area_") as scratch:
        found["area"] = area_controls(Path(scratch), reports)
    print(
        "area controls: "
        + "; ".join(
            f"{name} AREA {c['AREA']['verdict']}, AREA-EFF {c['AREA-EFF']['verdict']} "
            f"at {c['AREA-EFF']['utilization_pct']:g} %"
            for name, c in found["area"].items()
        )
    )
    if observation:
        observed = observe(netlist, reports)
        print(
            f"nominal-N AC observation ({observed['ngspice']}): "
            f"-Re(Zosc) {observed['measured']['r_neg_ohm']:.3f} ohm at "
            f"{observed['measured']['f_root_hz']:.1f} Hz; no row is claimed on it"
        )
    else:
        observed = {
            "status": "not_run",
            "reason": "caller selected --skip-observation",
        }
        print("nominal-N AC observation: not run (--skip-observation)")
    results = {
        "drc": drc,
        "drc_native": crosscheck,
        "lvs": lvs,
        "erc": erc,
        "controls": found,
        "extraction": extracted,
        "area": area,
        "pex_observation": observed,
    }
    return identity(summary, boundary, results, reports, label)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build, verify and record the pierce_osc_v3 top cell."
    )
    parser.add_argument(
        "--build", action="store_true", help="rewrite the GDS before verifying it"
    )
    parser.add_argument(
        "--skip-native-deck",
        action="store_true",
        help="do not run the PDK's own DRC deck; the omission is recorded",
    )
    parser.add_argument(
        "--skip-observation",
        action="store_true",
        help="do not run the nominal-N AC observation in ngspice; the omission is recorded",
    )
    parser.add_argument(
        "--record",
        metavar="DIR",
        help="publish this run in a new directory outside every existing record "
        "(default: compare with the committed record)",
    )
    parser.add_argument(
        "--supersedes",
        metavar="DIR",
        help="with --record: the earlier record this one supersedes; needs --reason",
    )
    parser.add_argument(
        "--reason",
        help="with --supersedes: why the earlier record is superseded",
    )
    parser.add_argument(
        "--check-record",
        metavar="DIR",
        nargs="?",
        const=str(REPORTS),
        help="run nothing: check that the committed GDS, netlist, supply spec and the record "
        "in DIR (default: the committed record) describe one revision",
    )
    args = parser.parse_args(argv)
    if args.check_record is not None:
        try:
            found = check_revision(args.check_record)
        except CheckError as error:
            found = [str(error)]
        label = record_label(args.check_record)
        if found:
            print(
                f"ERROR: {label} and the committed files describe different revisions:\n  "
                + "\n  ".join(found),
                file=sys.stderr,
            )
            return 1
        print(f"record {label}: it describes the committed GDS, netlist and supply spec")
        return 0
    if (args.supersedes is None) != (args.reason is None) or (
        args.supersedes is not None and args.record is None
    ):
        parser.error("--supersedes and --reason go together, with --record")
    target = None
    if args.record is not None:
        requested = Path(args.record)
        target = requested.parent.resolve() / requested.name
        try:
            publication_root(target)
        except CheckError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
    native_deck = not args.skip_native_deck
    observation = not args.skip_observation
    try:
        pin_check()
        print("klt pin: ok")
        committed = read_record(REPORTS) if target is None else None
        if committed is not None:
            check_superseded(committed)
        earlier = (
            superseded(args.supersedes, args.reason)
            if args.supersedes is not None
            else None
        )
        with tempfile.TemporaryDirectory(prefix=f"{TOP}_run_") as scratch:
            reports = Path(scratch) / "reports"
            reports.mkdir()
            label = record_label(REPORTS if target is None else target)
            record = run_steps(args.build, native_deck, reports, label, observation)
            if earlier is not None:
                record["supersedes"] = earlier
            write_json(reports / IDENTITY, record)
            if target is not None:
                publish(reports, target)
                read_record(target)
                print(f"record: published as {label}")
                return 0
        found = differences(
            comparable(committed, native_deck, observation),
            comparable(record, native_deck, observation),
        )
        require(
            not found,
            f"every check passed, but this run differs from the record in {label}:\n  "
            + "\n  ".join(found)
            + f"\n{label} was left as it is; --record DIR publishes this run as a new record",
        )
        print(
            f"record {label}: this run agrees with it"
            + (
                ""
                if native_deck
                else "; its PDK-native deck result was not rerun and not compared"
            )
            + (
                ""
                if observation
                else "; its ngspice observation was not rerun and not compared"
            )
        )
    except CheckError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
