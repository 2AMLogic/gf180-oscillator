"""PDK-free physical acceptance checks on serialized GDS."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from klayout import db

HERE = Path(__file__).resolve().parent


class AreaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    def run_cli(self, name):
        return subprocess.run(
            [
                sys.executable,
                HERE / "measure_area.py",
                self.directory / f"{name}.gds",
                self.directory / f"{name}.json",
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_published_controls(self):
        subprocess.run(
            [sys.executable, HERE / "area_controls.py", self.directory], check=True
        )
        for name, width, height, area, area_verdict, union, pct, eff_verdict in [
            ("oversize", 200, 160, 0.032, "fail", 0.015, 46.875, "pass"),
            ("underused", 250, 100, 0.025, "pass", 0.009, 36, "fail"),
        ]:
            with self.subTest(name=name):
                run = self.run_cli(name)
                self.assertEqual(run.returncode, 1, run.stderr)
                report = json.loads(run.stdout)
                digest = hashlib.sha256((self.directory / f"{name}.gds").read_bytes())
                self.assertEqual(report["gds_sha256"], digest.hexdigest())
                self.assertEqual(
                    report["spec_revision"], "e51a57f9da62018831ea4e4aaf22edb74a09bea8"
                )
                self.assertEqual(
                    (report["kind"], report["top"], report["dbu_um"]),
                    ("control", "TOP", 0.001),
                )
                self.assertEqual(report["boundary"]["width_um"], width)
                self.assertEqual(report["boundary"]["height_um"], height)
                self.assertEqual(report["area"]["mm2"], area)
                self.assertEqual(report["area"]["verdict"], area_verdict)
                self.assertIs(report["area"]["meets_stretch"], False)
                self.assertEqual(report["area_eff"]["union_mm2"], union)
                self.assertEqual(report["area_eff"]["utilization_pct"], pct)
                self.assertEqual(report["area_eff"]["verdict"], eff_verdict)

    def write_hierarchy(self, *, outside=False, boundary_width=20000):
        layout = db.Layout()
        layout.dbu = 0.01
        top = layout.create_cell("TOP")
        top.shapes(layout.layer(100, 0)).insert(db.Box(0, 0, boundary_width, 15000))
        layer = layout.layer(1, 0)
        leaf = layout.create_cell("DEVICE")
        leaf.shapes(layer).insert(db.Box(0, 0, 10000, 8000))
        group = layout.create_cell("PAIR")
        # Two copies overlap by half. A third shares the same master and is excluded.
        group.insert(
            db.CellInstArray(leaf, db.Trans(), db.Vector(0, 4000), db.Vector(), 3, 1)
        )
        top.insert(db.CellInstArray(group, db.Trans(db.Trans.M45, 100, 1000)))
        if outside:
            # Unselected geometry two hierarchy levels down, on a separate layer.
            leaf.shapes(layout.layer(9, 0)).insert(db.Box(20000, 0, 20100, 100))
        stream = layout.write_bytes(db.SaveLayoutOptions())
        (self.directory / "macro.gds").write_bytes(stream)
        instances = [
            {"path": [[0, 0], [0, i]], "master": "DEVICE", "device_class": cls}
            for i, cls in enumerate(["resistor", "capacitor", "dummy"])
        ]
        instances[1]["lvs_device"] = "C7"
        selection = {
            "kind": "dut",
            "gds_sha256": hashlib.sha256(stream).hexdigest(),
            "top": "TOP",
            "boundary_layer": [100, 0],
            "instances": instances,
        }
        self.selection_file = self.directory / "macro.json"
        self.selection_file.write_text(json.dumps(selection))
        return selection

    def test_nested_array_overlap_and_inclusive_limits(self):
        selection = self.write_hierarchy()
        for excluded in ("dummy", "filler", "isolation", "routing"):
            with self.subTest(excluded=excluded):
                selection["instances"][2]["device_class"] = excluded
                self.selection_file.write_text(json.dumps(selection))
                run = self.run_cli("macro")
                self.assertEqual(run.returncode, 0, run.stderr)
                report = json.loads(run.stdout)
                self.assertEqual(report["kind"], "dut")
                self.assertEqual(report["area"]["mm2"], 0.030)
                self.assertEqual(report["area_eff"]["union_dbu2"], 120000000)
                self.assertEqual(report["area_eff"]["utilization_pct"], 40)
                self.assertEqual(
                    [report[key]["verdict"] for key in ("area", "area_eff")],
                    ["pass", "pass"],
                )
                instances = report["instances"]
                self.assertEqual(instances[0]["bbox_dbu"], [100, 1000, 8100, 11000])
                self.assertEqual(instances[1]["bbox_dbu"], [4100, 1000, 12100, 11000])
                self.assertEqual(instances[1]["lvs_device"], "C7")
                self.assertEqual(instances[1]["path"], [[0, 0], [0, 1]])
                self.assertEqual(instances[1]["device_class"], "capacitor")
                self.assertFalse(instances[2]["included"])

    def test_unselected_outlier_invalidates_boundary_even_without_selection(self):
        selection = self.write_hierarchy(outside=True)
        selection["instances"] = []
        self.selection_file.write_text(json.dumps(selection))
        run = self.run_cli("macro")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("enclose", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_one_dbu_above_area_limit(self):
        self.write_hierarchy(boundary_width=20001)
        run = self.run_cli("macro")
        self.assertEqual(run.returncode, 1, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["area"]["verdict"], "fail")
        self.assertEqual(report["area_eff"]["verdict"], "fail")

    def test_stale_or_unresolved_selections_are_errors(self):
        selection = self.write_hierarchy()
        for change in [
            {"gds_sha256": "wrong"},
            {"top": "PAIR"},
            {"boundary_layer": [91, 0]},
            {"instances": [dict(selection["instances"][0], master="WRONG")]},
            {"instances": [dict(selection["instances"][0], path=[[0, 0], [0, 3]])]},
            {
                "instances": [
                    dict(selection["instances"][0], path=[[0, 0]], master="PAIR")
                ]
            },
        ]:
            with self.subTest(change=change):
                self.selection_file.write_text(json.dumps(selection | change))
                run = self.run_cli("macro")
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertEqual(run.stdout, "")

    def test_rotated_sparse_geometry_fits_inside_boundary(self):
        layout = db.Layout()
        layout.dbu = 0.1
        top = layout.create_cell("TOP")
        top.shapes(layout.layer(100, 0)).insert(db.Box(0, 0, 500, 3000))
        leaf = layout.create_cell("DEVICE")
        for offset in (0, 190):
            leaf.shapes(layout.layer(1, 0)).insert(
                db.Box(offset, offset, offset + 10, offset + 10)
            )
        top.insert(db.CellInstArray(leaf, db.ICplxTrans(1, 45, False, 20, 20)))
        stream = layout.write_bytes(db.SaveLayoutOptions())
        (self.directory / "tilted.gds").write_bytes(stream)
        selection = {
            "kind": "dut",
            "gds_sha256": hashlib.sha256(stream).hexdigest(),
            "top": "TOP",
            "boundary_layer": [100, 0],
            "instances": [
                {"path": [[0, 0]], "master": "DEVICE", "device_class": "mos"}
            ],
        }
        (self.directory / "tilted.json").write_text(json.dumps(selection))
        run = self.run_cli("tilted")
        self.assertEqual(run.returncode, 1, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["area"]["mm2"], 0.015)
        self.assertTrue(report["area"]["meets_stretch"])
        self.assertEqual(report["instances"][0]["bbox_dbu"], [13, 20, 27, 303])
        self.assertEqual(report["area_eff"]["union_dbu2"], 14 * 283)

    def test_clipped_footprint_at_boundary(self):
        from measure_area import footprint_union

        boundary = db.Box(10, 10, 30, 30)
        boxes = [db.Box(0, 12, 15, 22), db.Box(35, 0, 40, 40)]
        self.assertEqual(footprint_union(boundary, boxes), 50)


if __name__ == "__main__":
    unittest.main()
