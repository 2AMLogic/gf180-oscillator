"""Hermetic checks for the pierce_osc_v3 build and its committed evidence.

Run with the Python that holds the pinned ``klt`` (its ``klayout`` package
is the only dependency; no PDK and no ``klt`` executable are needed):

    python3 -m unittest discover -s layout -p 'test_pierce_osc_v3.py' -v
"""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import build_pierce_osc_v3 as build
import layout_compose as lc
import netlist_devices as nd
import run_checks as rc
from klayout import db

LAYOUT = Path(__file__).resolve().parent

SUBCKT = nd.parse_subckt(build.NETLIST, build.TOP)
BY_NAME = {d.name: d for d in SUBCKT.mos + SUBCKT.resistors + SUBCKT.capacitors}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Netlist(unittest.TestCase):
    def test_every_instance_is_read_with_its_dimension(self):
        self.assertEqual(SUBCKT.name, "pierce_osc_v3")
        self.assertEqual(SUBCKT.pins, ("VDD", "VSS", "XIN", "XOUT", "EN", "CLKOUT"))
        self.assertEqual(
            (len(SUBCKT.mos), len(SUBCKT.resistors), len(SUBCKT.capacitors)), (27, 6, 7)
        )
        gain = BY_NAME["MGAINN"]
        self.assertEqual(
            (gain.drain, gain.gate, gain.source, gain.bulk, gain.flavor),
            ("XOUT", "XIN", "VSS", "VSS", "nfet"),
        )
        self.assertEqual((gain.w_um, gain.l_um, gain.m), (96.0, 0.5, 10))
        self.assertEqual(
            (BY_NAME["XRS"].length_um, BY_NAME["XRS"].width_um, BY_NAME["XRS"].bulk),
            (12.0, 2.0, "VSS"),
        )
        self.assertEqual(
            (BY_NAME["XC1"].length_um, BY_NAME["XC1"].width_um), (63.3, 63.3)
        )
        self.assertEqual((BY_NAME["XC1"].a, BY_NAME["XC1"].b), ("XIN", "VSS"))

    def test_float_noise_is_rounded_off_the_grid(self):
        self.assertEqual(BY_NAME["XRQ"].length_um, 200.0)
        self.assertEqual(nd.micrometres("0.5u", "x"), 0.5)
        self.assertEqual(nd.micrometres("63.3u", "x"), 63.3)
        self.assertEqual(nd.micrometres("1k", "x"), 1e9)

    def test_a_card_the_build_does_not_draw_is_refused(self):
        text = (
            ".subckt t a b\nX1 a b b ppolyf_u_1k r_length=1u r_width=1u m=2\n.ends t\n"
        )
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "bad.spice"
            for card in (
                "M1 a b c d nfet_06v0 w=1u l=1u",  # not a 3.3 V model
                "M1 a b w=1u a b nfet_03v3 l=1u",  # nodes after a parameter
                "M1 a b a b w=1u nfet_03v3 l=1u",  # model after a parameter
                "M1 a b c d nfet_03v3 w=1u",  # no l
                "M1 a b c d nfet_03v3 w=1u l=1u m=0",  # m must be positive
                "X1 a b ppolyf_u_1k r_length=1u r_width=1u",  # two-terminal resistor
                "X1 a b cap_mim_1f0_m4m5_noshield c_length=1u c_width=1u",  # other density
                "R1 a b 1k",  # a plain card
            ):
                path.write_text(
                    text.replace(
                        "X1 a b b ppolyf_u_1k r_length=1u r_width=1u m=2", card
                    )
                    + "\n"
                )
                with self.assertRaises(ValueError, msg=card):
                    nd.parse_subckt(path)

    def test_an_unused_pin_or_a_lone_net_is_refused(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "pins.spice"
            path.write_text(
                ".subckt t a b\nM1 a a a VSS nfet_03v3 w=1u l=1u\n"
                "X1 VSS VSS VSS ppolyf_u_1k r_length=1u r_width=1u\n.ends t\n"
            )
            with self.assertRaisesRegex(ValueError, "pins with no terminal"):
                nd.parse_subckt(path)


class Split(unittest.TestCase):
    def test_fingers_add_up_to_the_card(self):
        self.assertEqual(build.fingers(BY_NAME["MN1"]), (1, 24.0))
        self.assertEqual(build.fingers(BY_NAME["MN2"]), (4, 24.0))
        self.assertEqual(build.fingers(BY_NAME["MGAINN"]), (40, 24.0))
        self.assertEqual(build.fingers(BY_NAME["MGAINP"]), (4, 20.0))
        self.assertEqual(build.fingers(BY_NAME["MSTART"]), (1, 0.5))
        for device in SUBCKT.mos:
            count, width = build.fingers(device)
            self.assertAlmostEqual(count * width, device.w_um * device.m)
            self.assertLessEqual(width, build.FINGER_MAX_UM)

    def test_segments_add_up_to_the_card(self):
        self.assertEqual(build.segments(BY_NAME["XRF"]), (20, 50.0))
        self.assertEqual(build.segments(BY_NAME["XRQ"]), (4, 50.0))
        self.assertEqual(build.segments(BY_NAME["XRS"]), (1, 12.0))
        for device in SUBCKT.resistors:
            count, length = build.segments(device)
            self.assertAlmostEqual(count * length, device.length_um)
            self.assertLessEqual(length, build.SEGMENT_MAX_UM)

    def test_the_floorplan_names_every_instance_once(self):
        rows = (
            build.SMALL_ROW
            + build.MIRROR_ROW
            + build.OUTPUT_ROW
            + build.LOAD_ROW
            + ("XCA", "XCD", "XRS", "XRF", "XRQ", "XRD", "XRSN", "XRSP")
        )
        self.assertEqual(sorted(rows), sorted(BY_NAME))
        self.assertEqual(len(rows), len(set(rows)))


class TapStrips(unittest.TestCase):
    """The foundry deck's minimum Comp area against the generator's tap squares."""

    def cell(self, shape):
        """A synthetic MOS core: one diffusion and 0.42 µm tap squares around it.

        ``shape`` is "tall" for a single-finger unit, with tap squares up
        each side, or "wide" for a folded unit, with them along the bottom
        edge. The diffusion is large enough to count as the device."""
        composer = lc.Composer("t")
        comp = composer.layout.layer(*lc.COMP)
        pplus = composer.layout.layer(*lc.PPLUS)
        core = composer.layout.create_cell("unit__core")
        if shape == "tall":
            core.shapes(comp).insert(db.Box(0, 0, 1500, 96000))
            squares = [
                db.Box(x, y, x + 420, y + 420)
                for x in (-1070, 2150)
                for y in (18880, 58370)
            ]
            squares += [
                db.Box(x, y, x + 420, y + 420)
                for x in (-860, 1940)
                for y in (-1070, 98070)
            ]
        else:
            core.shapes(comp).insert(db.Box(0, 820, 47400, 24820))
            squares = [db.Box(x, -1070, x + 420, -650) for x in (14320, 29300)]
            squares += [db.Box(x, -1070, x + 420, -650) for x in (-860, 44270)]
            squares += [db.Box(x, 27110, x + 420, 27530) for x in (-860, 44270)]
        for box in squares:
            core.shapes(comp).insert(box)
            core.shapes(pplus).insert(box.enlarged(160, 160))
        return composer, core

    def assert_no_small_comp(self, core):
        area = lc.DBU_UM * lc.DBU_UM
        sizes = sorted(
            p.area() * area
            for p in db.Region(core.shapes(core.layout().layer(*lc.COMP)))
            .merged()
            .each()
        )
        self.assertGreaterEqual(sizes[0], 0.2025)
        return sizes

    def test_tall_unit_gets_one_strip_per_side(self):
        composer, core = self.cell("tall")
        self.assertEqual(composer.bridge_tap_squares(), 2)
        self.assertEqual(len(self.assert_no_small_comp(core)), 3)

    def test_wide_unit_gets_one_strip_per_long_edge(self):
        composer, core = self.cell("wide")
        self.assertEqual(composer.bridge_tap_squares(), 2)
        self.assertEqual(len(self.assert_no_small_comp(core)), 3)

    def test_a_cell_without_taps_is_left_alone(self):
        composer, _ = self.cell("tall")
        plain = composer.layout.create_cell("plain__core")
        plain.shapes(composer.layout.layer(*lc.COMP)).insert(db.Box(0, 0, 1500, 96000))
        self.assertEqual(composer.bridge_tap_squares(), 2)
        self.assertEqual(plain.shapes(composer.layout.layer(*lc.COMP)).size(), 1)


class Router(unittest.TestCase):
    def test_two_columns_of_different_nets_cannot_share_a_track_region(self):
        composer = lc.Composer("t")
        channel = lc.Channel(composer, 0.0, 10.0)
        channel.add("a", 10.0, -5.0)
        channel.add("b", 10.3, -5.0)
        with self.assertRaises(lc.LayoutError):
            channel.route({})
        channel = lc.Channel(composer, 0.0, 10.0)
        channel.add("a", 10.0, -5.0)
        channel.add("a", 10.3, -5.0)  # the same net may run two columns side by side
        channel.add("b", 10.9, -5.0)
        tracks = channel.route({})
        self.assertAlmostEqual(tracks["a"], 0.21)
        self.assertAlmostEqual(tracks["b"], 0.93)

    def test_a_column_ends_inside_its_via_and_reaches_a_trunk(self):
        composer = lc.Composer("t")
        channel = lc.Channel(composer, 0.0, 10.0)
        channel.add("a", 10.0, -5.0)
        tracks = channel.route({"a": 20.0})

        def shapes(layer):
            return db.Region(
                composer.top.shapes(composer.layout.layer(*layer))
            ).merged()

        metal1, metal2 = shapes(lc.METAL1), shapes(lc.METAL2)
        via1, via2 = shapes(lc.VIA1), shapes(lc.VIA2)
        self.assertEqual(tracks, {"a": 0.21})
        self.assertEqual(via1.inside(metal1).count(), 1)
        self.assertEqual(via1.inside(metal2).count(), 1)
        self.assertEqual(via2.inside(metal2).count(), 1)
        self.assertGreater(
            metal1.bbox().top, via1.bbox().top
        )  # the column overhangs its via


class Controls(unittest.TestCase):
    """The planted defects are placed where the router leaves no via."""

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.gds = Path(cls.scratch.name) / "control.gds"

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def metal1_shapes(self, path):
        layout = db.Layout()
        layout.read(str(path))
        return layout.top_cell().shapes(layout.layer(34, 0)).size()

    def test_the_drc_control_adds_two_metal1_squares(self):
        rc.plant_drc_violation(build.GDS, self.gds)
        self.assertEqual(
            self.metal1_shapes(self.gds) - self.metal1_shapes(build.GDS), 2
        )

    def test_the_lvs_control_shorts_a_column_to_another_nets_track(self):
        at = rc.plant_lvs_mismatch(build.GDS, self.gds)
        layout = db.Layout()
        layout.read(str(self.gds))
        vias = db.Region(layout.top_cell().shapes(layout.layer(35, 0))).merged()
        x, y = round(at[0] / layout.dbu), round(at[1] / layout.dbu)
        self.assertFalse(
            vias.interacting(
                db.Region(db.Box(x - 10, y - 10, x + 10, y + 10))
            ).is_empty()
        )


class Evidence(unittest.TestCase):
    """The committed record binds the committed netlist, GDS and reports."""

    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(
            (LAYOUT / "reports" / "pierce_osc_v3.identity.json").read_text()
        )
        cls.drc = json.loads(
            (LAYOUT / "reports" / "pierce_osc_v3.drc.json").read_text()
        )
        cls.lvs = json.loads(
            (LAYOUT / "reports" / "pierce_osc_v3.lvs.json").read_text()
        )

    def test_the_record_names_the_committed_inputs(self):
        self.assertEqual(self.record["netlist"]["sha256"], sha256(build.NETLIST))
        self.assertEqual(
            self.record["netlist"]["sha256"],
            "e50d8ff15d6ff3822f883fa9b4b035c38cbbdd8f39db8f974ea8fc4f95d23d1f",
        )
        self.assertEqual(self.record["gds"]["sha256"], sha256(build.GDS))
        self.assertEqual(
            self.record["klt"]["git_commit"], "c3e630d28f19e0f309e8fe6709daf90b8f1cb6c2"
        )
        self.assertEqual(self.record["pdk"]["variant"], "gf180mcuD")

    def test_record_names_how_to_rerun_each_layout_check(self):
        commands = self.record["rerun"]
        for step in ("build", "drc", "drc_native", "lvs", "lvs_check"):
            with self.subTest(step=step):
                self.assertTrue(commands[step].strip())

    def test_drc_report_is_bound_to_the_gds_and_is_clean(self):
        self.assertEqual(
            self.drc["file"], {"path": "layout/gds/pierce_osc_v3.gds", "scope": "repo"}
        )
        self.assertEqual(
            self.drc["provenance"]["input"]["content_hash"],
            "sha256:" + sha256(build.GDS),
        )
        self.assertEqual(self.drc["status"], "clean")
        self.assertEqual(self.drc["violation_count"], 0)

    def test_lvs_report_is_bound_to_the_gds_and_the_netlist(self):
        self.assertEqual(
            self.lvs["layout"],
            {"path": "layout/gds/pierce_osc_v3.gds", "scope": "repo"},
        )
        self.assertEqual(
            self.lvs["reference"],
            {"path": "design/netlist/pierce_osc_v3.spice", "scope": "repo"},
        )
        self.assertEqual(self.lvs["environment"]["layout_sha256"], sha256(build.GDS))
        self.assertEqual(
            self.lvs["environment"]["reference_sha256"], sha256(build.NETLIST)
        )
        self.assertEqual(self.lvs["status"], "match")
        self.assertEqual(
            self.lvs["counts"]["devices"],
            {"layout": 40, "reference": 40, "matched": 40},
        )
        self.assertEqual(
            self.lvs["counts"]["pins"], {"layout": 6, "reference": 6, "matched": 6}
        )
        paired = {
            c["reference"]: c["layout"]
            for c in self.lvs["net_correspondence"]
            if c.get("pin")
        }
        self.assertEqual(
            paired, {p: p for p in ("VDD", "VSS", "XIN", "XOUT", "EN", "CLKOUT")}
        )
        self.assertEqual(self.lvs["body_verification"]["status"], "verified")
        self.assertIsNone(self.lvs["parameter_tolerance"])

    def test_both_controls_were_reported(self):
        controls = self.record["results"]["controls"]
        self.assertEqual(controls["drc"]["status"], "violations")
        self.assertIn("metal1.space.1", controls["drc"]["rule_counts"])
        self.assertEqual(controls["lvs"]["status"], "mismatch")


if __name__ == "__main__":
    unittest.main()
