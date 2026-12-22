"""Measure AREA and AREA-EFF from a GDS and its LVS placement selection."""

import argparse
import hashlib
import json
import sys
from fractions import Fraction
from itertools import islice
from pathlib import Path

from klayout import db

SPEC_REVISION = "e51a57f9da62018831ea4e4aaf22edb74a09bea8"
AREA_LIMIT_UM2 = 30_000
AREA_STRETCH_UM2 = 15_000
MIN_UTILIZATION_PCT = 40
FUNCTIONAL = {"mos", "resistor", "capacitor"}
EXCLUDED = {"dummy", "filler", "routing", "isolation"}


def coordinates(box):
    return [box.left, box.bottom, box.right, box.top]


def index_pair(value):
    return (
        isinstance(value, list)
        and len(value) == 2
        and all(type(index) is int and index >= 0 for index in value)
    )


def geometry_box(cell, transform):
    """Tight top-coordinate box when a rotated local bbox is only an upper bound."""
    copy = cell.dup()
    copy.transform(transform)
    copy.flatten(-1, False)
    box = copy.bbox()
    copy.delete()
    return box


def placement_boundary(layout, top, layer):
    if not index_pair(layer):
        raise ValueError("boundary_layer must be [layer, datatype]")
    index = layout.find_layer(*layer)
    shapes = list(top.shapes(index).each()) if index is not None else []
    if len(shapes) != 1:
        raise ValueError(
            "boundary_layer must contain a single rectangle directly in the top cell"
        )
    shape = shapes[0]
    if not (shape.is_box() or (shape.is_polygon() and shape.polygon.is_box())):
        raise ValueError("placement boundary must be an axis-aligned rectangle")
    box = shape.bbox()
    if box.area() <= 0:
        raise ValueError("empty placement boundary")
    if not top.bbox().inside(box):
        # At non-Manhattan angles the hierarchical bbox may include empty corners.
        actual = geometry_box(top, db.ICplxTrans())
        if not actual.inside(box):
            raise ValueError(
                f"boundary {box} does not enclose top-cell geometry {actual}"
            )
    return box


def placed_box(top, path, master, functional):
    cell = top
    transform = db.ICplxTrans()
    for inst_index, element_index in path:
        inst = next(islice(cell.each_inst(), inst_index, None), None)
        if inst is None:
            raise ValueError(f"path {path}: no instance {inst_index} in {cell.name}")
        members = inst.cell_inst.each_cplx_trans()
        member = next(islice(members, element_index, None), None)
        if member is None:
            raise ValueError(
                f"path {path}: no element {element_index} of instance {inst_index}"
            )
        transform = transform * member
        cell = inst.cell
    if cell.name != master:
        raise ValueError(
            f"path {path}: expected master {master!r}, found {cell.name!r}"
        )
    if functional and not cell.is_leaf():
        raise ValueError(f"path {path}: functional master {master!r} must be a leaf")
    box = (
        transform * cell.bbox()
        if transform.is_ortho()
        else geometry_box(cell, transform)
    )
    if box.empty():
        raise ValueError(f"path {path}: master {master!r} has no geometry")
    return box


def footprint_union(boundary, boxes):
    """Area in square DBU of the clipped union of placed device boxes."""
    region = db.Region()
    for box in boxes:
        region.insert(box & boundary)
    return region.merged().area()


def selected_footprints(top, entries):
    if not isinstance(entries, list):
        raise TypeError("instances must be a list")
    records, boxes = [], []
    seen = set()
    for entry in entries:
        path = entry["path"]
        if not isinstance(path, list) or not path or not all(map(index_pair, path)):
            raise ValueError(f"invalid instance path {path!r}")
        address = tuple(map(tuple, path))
        if address in seen:
            raise ValueError(f"repeated instance path {path}")
        seen.add(address)
        device_class = entry["device_class"]
        if device_class not in FUNCTIONAL | EXCLUDED:
            raise ValueError(f"path {path}: unknown device class {device_class!r}")
        included = device_class in FUNCTIONAL
        box = placed_box(top, path, entry["master"], included)
        record = {
            "path": path,
            "master": entry["master"],
            "device_class": device_class,
            "bbox_dbu": coordinates(box),
            "included": included,
        }
        if "lvs_device" in entry:
            if (
                not isinstance(entry["lvs_device"], str)
                or not entry["lvs_device"].strip()
            ):
                raise ValueError(
                    f"path {path}: lvs_device must name the corresponding LVS device"
                )
            record["lvs_device"] = entry["lvs_device"]
        records.append(record)
        if included:
            boxes.append(box)
    return records, boxes


def measure(gds, selection):
    stream = gds.read_bytes()
    digest = hashlib.sha256(stream).hexdigest()
    if selection["gds_sha256"] != digest:
        raise ValueError("selection gds_sha256 differs from the input GDS")
    if selection["kind"] not in ("control", "dut"):
        raise ValueError("kind must be 'control' or 'dut'")
    if not isinstance(selection["top"], str) or not selection["top"]:
        raise ValueError("top must name the GDS top cell")
    layout = db.Layout()
    layout.read_bytes(stream)
    top = layout.cell(selection["top"])
    if top is None or not top.is_top():
        raise ValueError(f"{selection['top']!r} is not a GDS top cell")
    boundary = placement_boundary(layout, top, selection["boundary_layer"])
    records, boxes = selected_footprints(top, selection["instances"])
    area = boundary.area()
    union = footprint_union(boundary, boxes)
    # GDS real-to-double decoding can return e.g. 0.09999999999999999 µm.
    # Recover the decimal grid once, then compare both limits exactly.
    dbu = Fraction(format(layout.dbu, ".15g"))
    area_um2 = area * dbu**2
    return {
        "kind": selection["kind"],
        "gds_sha256": digest,
        "spec_revision": SPEC_REVISION,
        "top": top.name,
        "dbu_um": float(dbu),
        "boundary": {
            "layer": selection["boundary_layer"],
            "bbox_dbu": coordinates(boundary),
            "width_um": float(boundary.width() * dbu),
            "height_um": float(boundary.height() * dbu),
        },
        "area": {
            "dbu2": area,
            "mm2": float(area_um2 / 1_000_000),
            "limit_mm2": AREA_LIMIT_UM2 / 1_000_000,
            "verdict": "pass" if area_um2 <= AREA_LIMIT_UM2 else "fail",
            "stretch_limit_mm2": AREA_STRETCH_UM2 / 1_000_000,
            "meets_stretch": area_um2 <= AREA_STRETCH_UM2,
        },
        "instances": records,
        "area_eff": {
            "union_dbu2": union,
            "union_mm2": float(union * dbu**2 / 1_000_000),
            "utilization_pct": 100 * union / area,
            "min_pct": MIN_UTILIZATION_PCT,
            "verdict": "pass" if 100 * union >= MIN_UTILIZATION_PCT * area else "fail",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gds", type=Path)
    parser.add_argument("selection", type=Path)
    args = parser.parse_args()
    try:
        report = measure(args.gds, json.loads(args.selection.read_text()))
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"measurement error: {exc}\n")
    print(json.dumps(report, indent=2))
    return int(any(report[row]["verdict"] == "fail" for row in ("area", "area_eff")))


if __name__ == "__main__":
    sys.exit(main())
