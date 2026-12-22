#!/usr/bin/env python3
"""Build, verify and record the ``pierce_osc_v3`` top cell.

    python3 layout/run_checks.py                 # rerun every check and compare with the committed record
    python3 layout/run_checks.py --record DIR    # publish this run as a new record in DIR
    python3 layout/run_checks.py --build ...     # rewrite the GDS first, then verify it

Run it with the pinned ``klt`` on PATH and the Python that holds that build
(``layout/README.md``). The steps run in this order and each one stops the
run when it fails:

1. ``python3 layout/toolchain_pin.py check`` -- before anything else.
2. The build reproduces the committed GDS byte for byte (``--check``).
3. ``klt drc``, the curated deck: no violation.
4. ``klt drc --engine both``: the PDK's own deck on the same layout. Every
   finding it reports must be one of the whole-die density rules, which a
   macro cannot satisfy without chip-level dummy fill; any other rule fails
   the run. ``--skip-native-deck`` omits it and records why.
5. ``klt lvs`` against the committed netlist: ``match``, 40 devices paired
   with their parameters, the six pins paired by name, every MOS body tied.
6. Two planted defects through the same two functions, each of which must
   be reported: a Metal1 spacing error (DRC) and a via that shorts two nets
   (LVS).
7. The identity record that ties the reports to the netlist, the GDS, the
   PDK, the toolchain and the decks, and lists the SHA-256 of every report
   of the run.

A run writes its reports into a scratch directory of its own, never beside
the reports of another run. Without ``--record`` the run's identity record
is then compared with the committed one under ``layout/reports/`` and the
scratch directory is discarded, so a rerun, a run that skips a step and an
interrupted run all leave the committed record as it was. ``--record DIR``
publishes the run instead: once every step has passed, its reports and its
identity record move into ``DIR`` together. Choose a new directory outside
every earlier record. A later record says why it supersedes the earlier one
(``ROADMAP.md``).

Run the identity record's ``drc_check`` and ``lvs_check`` commands from the
checkout root. They name the published reports and their inputs explicitly.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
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
REPORTS = LAYOUT_DIR / "reports"  # the committed record
IDENTITY = f"{TOP}.identity.json"
PINS = ("VDD", "VSS", "XIN", "XOUT", "EN", "CLKOUT")
DEVICES = 40

PDK = "gf180mcuD"
DECK = "gf180mcu"
DECK_OPTIONS = {"poly_res": "1k", "mim_cap": "cap_mim_2f0_m4m5_noshield"}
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


def klt(*args, output=None, ok=(0,)):
    """Run the pinned ``klt`` and return its JSON envelope.

    ``ok`` lists the exit codes that still mean the command ran (``klt drc``
    exits 3 when it found violations); any other code is an error."""
    command = ["klt", *args, "--format", "json"]
    if output is not None:
        command += ["-o", str(output)]
    proc = run(command)
    if proc.returncode not in ok:
        raise CheckError(
            f"klt {' '.join(str(a) for a in args)} exited {proc.returncode}: {proc.stderr.strip()[:800]}"
        )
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


# -- identity ------------------------------------------------------------------------


def identity(gds_summary, drc, crosscheck, lvs, controls_found, reports, label):
    """The record of one run. ``reports`` holds that run's reports and nothing else;
    ``label`` is the directory the record is kept in, as the record names it."""
    version = klt("version")
    cell_hash = klt("cell-hash", GDS, "--cell", TOP)["cell_hash"]
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(GDS))
    box = layout.top_cell().bbox()
    return {
        "schema": "gf180-oscillator.layout.identity/1",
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
        },
        "results": {
            "drc": drc,
            "drc_native": crosscheck,
            "lvs": lvs,
            "controls": controls_found,
        },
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


def comparable(record, native_deck):
    """What two runs on one layout must agree on.

    The build message describes the selected mode. Both modes identify the
    output by gds.sha256. Report hashes are specific to each run because DRC
    records include host PDK resolution and sync times, and the native deck
    logs timestamps. A partial rerun also omits the three native-deck entries."""
    record = copy.deepcopy(record)
    record.pop("build", None)
    record.pop("reports", None)
    # These commands address a publication location. Older records only saved LVS.
    rerun = record.get("rerun")
    if isinstance(rerun, dict):
        for command in ("drc_check", "lvs_check"):
            rerun.pop(command, None)
    if not native_deck:
        record.pop("klayout_application", None)
        record.get("decks", {}).pop("drc_native", None)
        record.get("results", {}).pop("drc_native", None)
    return record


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


def run_steps(rebuild, native_deck, reports, label):
    """Steps 2 to 7. Every report is written into ``reports``; the identity record is returned."""
    summary = build(rebuild)
    print(f"build: {summary}")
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
    lvs = check_lvs(run_lvs(GDS, reports / f"{TOP}.lvs.json"))
    print(
        f"LVS: {lvs['status']}, {lvs['counts']['devices']}, pins {lvs['counts']['pins']}"
    )
    with tempfile.TemporaryDirectory(prefix=f"{TOP}_controls_") as scratch:
        found = controls(GDS, Path(scratch), reports)
    print(
        f"controls: DRC {found['drc']['status']} {found['drc']['rule_counts']}; "
        f"LVS {found['lvs']['status']}"
    )
    return identity(summary, drc, crosscheck, lvs, found, reports, label)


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
        "--record",
        metavar="DIR",
        help="publish this run in a new directory outside every existing record "
        "(default: compare with the committed record)",
    )
    args = parser.parse_args(argv)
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
    try:
        pin_check()
        print("klt pin: ok")
        committed = read_record(REPORTS) if target is None else None
        with tempfile.TemporaryDirectory(prefix=f"{TOP}_run_") as scratch:
            reports = Path(scratch) / "reports"
            reports.mkdir()
            label = record_label(REPORTS if target is None else target)
            record = run_steps(args.build, native_deck, reports, label)
            write_json(reports / IDENTITY, record)
            if target is not None:
                publish(reports, target)
                read_record(target)
                print(f"record: published as {label}")
                return 0
        found = differences(
            comparable(committed, native_deck), comparable(record, native_deck)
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
        )
    except CheckError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
