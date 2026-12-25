"""Hermetic checks for the pierce_osc_v3 build and its committed evidence.

Run with the Python that holds the pinned ``klayout-tools`` package.
The tests call its report-check CLI in process and need no PDK:

    python3 -m unittest discover -s layout -p 'test_pierce_osc_v3.py' -v
"""

import contextlib
import hashlib
import io
import json
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build_pierce_osc_v3 as build
import extraction
import layout_compose as lc
import measure_area
import netlist_devices as nd
import run_checks as rc
from klayout import db
from klayout_tools.cli import main as klt_main

LAYOUT = Path(__file__).resolve().parent
RECORD = LAYOUT / "reports-r4"  # the committed record
SUPERSEDED = LAYOUT / "reports-r3"
FIRST_BUT_ONE = LAYOUT / "reports-r2"
ORIGINAL = LAYOUT / "reports"

SUBCKT = nd.parse_subckt(build.NETLIST, build.TOP)
BY_NAME = {d.name: d for d in SUBCKT.mos + SUBCKT.resistors + SUBCKT.capacitors}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(name):
    return json.loads((RECORD / name).read_text())


def scratch_record(test):
    """A copy of the committed record that a test may edit."""
    scratch = Path(tempfile.mkdtemp(prefix="record_"))
    test.addCleanup(shutil.rmtree, scratch)
    shutil.copytree(RECORD, scratch / "record")
    return scratch / "record"


def rewrite(directory, name, edit):
    """Edit one report of a scratch record and list its new SHA-256 in the identity
    record, as a run that had written the edited report would. ``read_record``
    then accepts the directory, so the test reaches the check behind it."""
    path = directory / name
    path.write_text(edit(path.read_text()))
    identity = json.loads((directory / rc.IDENTITY).read_text())
    identity["reports"][name] = sha256(path)
    rc.write_json(directory / rc.IDENTITY, identity)


def klt_json(*args):
    """The pinned ``klt`` in process; these commands need no PDK."""
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        status = klt_main([*args, "--format", "json"])
    return status, json.loads(output.getvalue())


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

    def test_one_undrawn_parameter_fails_the_check_against_the_committed_gds(self):
        """``s=2`` on ``XRS`` doubles the simulated resistance and draws nothing.

        A build that read the card as if ``s`` were absent would reproduce the
        committed GDS and let LVS bind it to the edited netlist."""
        text = build.NETLIST.read_text()
        card = "XRS ns VSS VSS ppolyf_u_1k r_length=12u r_width=2u\n"
        self.assertEqual(text.count(card), 1)
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "pierce_osc_v3.spice"
            path.write_text(text)
            self.assertEqual(nd.parse_subckt(path, build.TOP), SUBCKT)
            path.write_text(text.replace(card, card.rstrip() + " s=2\n"))
            with self.assertRaisesRegex(
                ValueError, r"\(XRS\): parameter\(s\) s are not drawn"
            ):
                nd.parse_subckt(path, build.TOP)
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors):
                status = build.main(["--check", "--netlist", str(path)])
            self.assertEqual(status, 1)
            self.assertIn("(XRS): parameter(s) s are not drawn", errors.getvalue())

    def test_every_card_refuses_an_undrawn_or_a_repeated_parameter(self):
        lines = build.NETLIST.read_text().splitlines()
        cards = [i for i, line in enumerate(lines) if line[:1] in ("M", "X")]
        self.assertEqual(len(cards), SUBCKT.device_count)
        undrawn = {"M": ("nf=2", "ad=1p", "mult=2"), "X": ("s=2", "m=2", "par=2")}
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "edited.spice"
            for index in cards:
                name, *_, last = lines[index].split()
                for extra in undrawn[name[0]]:
                    edited = list(lines)
                    edited[index] += " " + extra
                    path.write_text("\n".join(edited) + "\n")
                    with self.assertRaisesRegex(
                        ValueError,
                        rf"\({name}\): parameter\(s\) {extra.split('=')[0]} are not drawn",
                        msg=edited[index],
                    ):
                        nd.parse_subckt(path, build.TOP)
                edited = list(lines)
                edited[index] += " " + last  # the card's own last assignment again
                path.write_text("\n".join(edited) + "\n")
                with self.assertRaisesRegex(
                    ValueError, rf"\({name}\): .* is assigned twice", msg=edited[index]
                ):
                    nd.parse_subckt(path, build.TOP)

    def test_a_statement_outside_the_subcircuit_block_is_refused(self):
        """A ``.model`` override beside the block changes the simulated device and no drawn one."""
        lines = build.NETLIST.read_text().splitlines()
        self.assertTrue(lines[1].startswith(".subckt pierce_osc_v3 "))
        self.assertTrue(lines[-1].startswith(".ends"))
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "edited.spice"
            for at in (1, len(lines)):  # before the block and after it
                for statement in (
                    ".model nfet_03v3 nmos level=1",
                    ".param unused=1",
                    ".option scale=2",
                    "MX a a a a nfet_03v3 w=1u l=1u",
                ):
                    edited = lines[:at] + [statement] + lines[at:]
                    path.write_text("\n".join(edited) + "\n")
                    with self.assertRaisesRegex(
                        ValueError,
                        rf"line {at + 1}: '{statement.split()[0]}' stands outside",
                        msg=statement,
                    ):
                        nd.parse_subckt(path, build.TOP)
            path.write_text("\n".join(lines[:2] + lines[1:]) + "\n")
            with self.assertRaisesRegex(
                ValueError, r"line 3: \.subckt inside \.subckt"
            ):
                nd.parse_subckt(path, build.TOP)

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

    def layers(self, path):
        layout = db.Layout()
        layout.read(str(path))
        top = layout.top_cell()
        found = {}
        for index in layout.layer_indexes():
            info = layout.get_info(index)
            found[(info.layer, info.datatype)] = db.Region(
                top.begin_shapes_rec(index)
            ).merged()
        return found

    def test_the_supply_short_control_bridges_the_two_pin_trunks_and_nothing_else(self):
        at = rc.plant_supply_short(build.GDS, self.gds)
        self.assertEqual(at, [204.8, 120.13, 206.02, 120.43])
        before, after = self.layers(build.GDS), self.layers(self.gds)
        self.assertEqual(sorted(before), sorted(after))
        for layer in before:
            added = after[layer] - before[layer]
            if layer == lc.METAL3:
                # The part of the bridge over the 0.38 µm between the trunks.
                self.assertEqual(added.bbox(), db.Box(205220, 120130, 205600, 120430))
            else:
                self.assertTrue(added.is_empty(), layer)
            self.assertTrue((before[layer] - after[layer]).is_empty(), layer)

    def test_the_removed_tie_controls_take_the_taps_implant_and_nothing_else(self):
        # Two 0.42 µm strips 7.56 µm long; the 27 substrate tap strips.
        for which, implant, area in (
            ("nwell", lc.NPLUS, 2 * 0.42 * 7.56),
            ("substrate", lc.PPLUS, 378.2184),
        ):
            with self.subTest(which=which):
                at, name = rc.plant_removed_tie(build.GDS, self.gds, which)
                self.assertEqual(name, "Nplus" if which == "nwell" else "Pplus")
                self.assertEqual(
                    at,
                    {
                        "nwell": [6.36, -1.07, 9.58, 6.49],
                        "substrate": [0.16, -1.07, 107.22, 108.43],
                    }[which],
                )
                before, after = self.layers(build.GDS), self.layers(self.gds)
                for layer in before:
                    if layer == implant:
                        removed = before[layer] - after[layer]
                        self.assertAlmostEqual(removed.area() * 1e-6, area, places=3)
                        self.assertEqual(removed.bbox(), db.Box(*(round(v * 1000) for v in at)))
                    else:
                        self.assertTrue((after[layer] ^ before[layer]).is_empty(), layer)
                    self.assertTrue((after[layer] - before[layer]).is_empty(), layer)
        with self.assertRaisesRegex(rc.CheckError, "no .* tap to remove"):
            rc.plant_removed_tie(self.gds, self.gds, "substrate")


class Boundary(unittest.TestCase):
    """The placement boundary and the keep-outs it carries."""

    @classmethod
    def setUpClass(cls):
        cls.layout = db.Layout()
        cls.layout.read(str(build.GDS))
        cls.top = cls.layout.cell(build.TOP)
        cls.record = load(rc.IDENTITY)["boundary"]

    def cell(self, shapes):
        composer = lc.Composer("t")
        for layer, box in shapes:
            composer.top.shapes(composer.layout.layer(*layer)).insert(db.Box(*box))
        return composer

    def test_one_rectangle_directly_in_the_top_cell_encloses_everything(self):
        layer = self.layout.layer(*lc.PR_BOUNDARY)
        shapes = list(self.top.shapes(layer).each())
        self.assertEqual(len(shapes), 1)
        self.assertTrue(shapes[0].is_box())
        box = shapes[0].bbox()
        self.assertEqual(
            [box.left, box.bottom, box.right, box.top], [-1200, -2620, 216700, 120770]
        )
        self.assertEqual(self.top.bbox(), box)
        for cell in self.layout.each_cell():
            if cell.cell_index() != self.top.cell_index():
                self.assertTrue(cell.shapes(layer).is_empty(), cell.name)
        self.assertEqual(
            measure_area.placement_boundary(
                self.layout, self.top, list(lc.PR_BOUNDARY)
            ),
            box,
        )

    def test_each_side_carries_the_keepout_of_its_binding_rule(self):
        geometry, keepouts = lc.placement_keepouts(self.layout, self.top)
        self.assertEqual(
            [geometry.left, geometry.bottom, geometry.right, geometry.top],
            [0, -1230, 216420, 120490],
        )
        self.assertEqual(
            {side: (k[0], k[1].rule, k[2]) for side, k in keepouts.items()},
            {
                "left": (1200, "MIMTM.1", 0),
                "bottom": (1390, "NW.2b_LV", 10),
                "right": (280, "M2.2a", 0),
                "top": (280, "M3.2a", 0),
            },
        )
        self.assertEqual(
            {side: entry["keepout_um"] for side, entry in self.record["keepouts"].items()},
            {"left": 1.2, "bottom": 1.39, "right": 0.28, "top": 0.28},
        )
        for side, entry in self.record["keepouts"].items():
            with self.subTest(side=side):
                self.assertEqual(entry["rule"], keepouts[side][1].rule)
                self.assertIn(keepouts[side][1].cite, entry["source"])
        self.assertEqual((self.record["width_um"], self.record["height_um"]), (217.9, 123.39))

    def test_the_runner_derives_the_recorded_boundary_from_the_committed_gds(self):
        self.assertEqual(
            rc.check_boundary(self.record["pdk_rule_decks_sha256"]), self.record
        )

    def test_a_boundary_other_than_the_derived_one_is_refused(self):
        layer = self.layout.layer(*lc.PR_BOUNDARY)
        with tempfile.TemporaryDirectory() as scratch:
            gds = Path(scratch) / "edited.gds"
            for name, edit, message in (
                # One grid step short of the Nwell keep-out on the bottom side.
                ("short", lambda b: db.Box(b.left, b.bottom + 5, b.right, b.top), "is not the"),
                ("wide", lambda b: b.enlarged(1000, 1000), "is not the"),
                ("absent", None, "placement boundary: boundary_layer must contain"),
            ):
                with self.subTest(name=name):
                    layout = db.Layout()
                    layout.read(str(build.GDS))
                    shapes = layout.cell(build.TOP).shapes(layer)
                    box = next(shapes.each()).bbox()
                    shapes.clear()
                    if edit is not None:
                        shapes.insert(edit(box))
                    rc.write_gds(layout, gds)
                    with (
                        mock.patch.object(rc, "GDS", gds),
                        self.assertRaisesRegex(rc.CheckError, message),
                    ):
                        rc.check_boundary({})

    def test_the_boundary_is_drawn_once_and_last(self):
        composer = self.cell([(lc.METAL1, (0, 0, 1000, 1000))])
        box = composer.draw_placement_boundary()
        self.assertEqual(
            [box.left, box.bottom, box.right, box.top], [-230, -230, 1230, 1230]
        )
        with self.assertRaisesRegex(lc.LayoutError, "already has a placement boundary"):
            composer.draw_placement_boundary()
        with self.assertRaisesRegex(lc.LayoutError, "no geometry"):
            lc.Composer("empty").draw_placement_boundary()

    def test_a_keepout_is_the_rule_less_the_layers_inset(self):
        # Metal2 reaches the edge; the Nwell stops 1.0 µm short of it on the left
        # and 1.3 µm short on the right, where Metal2's own 0.28 µm is larger.
        composer = self.cell(
            [(lc.METAL2, (0, 0, 20000, 1000)), ((21, 0), (1000, 0, 18700, 1000))]
        )
        _, keepouts = lc.placement_keepouts(composer.layout, composer.top)
        self.assertEqual(
            {side: (k[0], k[1].rule, k[2]) for side, k in keepouts.items()},
            {
                "left": (400, "NW.2b_LV", 1000),
                "bottom": (1400, "NW.2b_LV", 0),
                "right": (280, "M2.2a", 0),
                "top": (1400, "NW.2b_LV", 0),
            },
        )

    def test_top_metal_and_high_resistor_keepouts(self):
        # MT.2a applies to the narrow rails on 81/0. The MiM plate width
        # on another layer does not trigger the wide top-metal rule.
        rails = db.Region(self.top.begin_shapes_rec(self.layout.layer(*lc.METAL5))).merged()
        self.assertEqual(rails.count(), 7)
        for rail in rails.each():
            self.assertTrue(rail.is_box())
            self.assertEqual(min(rail.bbox().width(), rail.bbox().height()), lc.um(0.46))
        for layer, rule, clearance in ((lc.METAL5, "MT.2a", 460), ((62, 0), "HRES.1", 400)):
            with self.subTest(layer=layer):
                cell = self.cell([(layer, (0, 0, 460, 2000))])
                _, sides = lc.placement_keepouts(cell.layout, cell.top)
                for size, binding, inset in sides.values():
                    self.assertEqual((size, binding.rule, inset), (clearance, rule, 0))

    def test_the_table_covers_the_drawn_layers_and_agrees_with_the_curated_deck(self):
        status, deck = klt_json("deck", "rules", "--deck", rc.DECK)
        self.assertEqual(status, 0)
        curated = {rule["id"]: rule for rule in deck["rules"]}
        checked = 0
        for rule in lc.KEEPOUT_RULES:
            if rule.curated is not None:
                with self.subTest(rule=rule.rule):
                    self.assertEqual(curated[rule.curated]["value_um"], rule.value_um)
                    checked += 1
        self.assertEqual(checked, 7)
        self.assertEqual(
            len({rule.layer for rule in lc.KEEPOUT_RULES}), len(lc.KEEPOUT_RULES)
        )
        # Labels and the remaining device identification marks do not set a
        # keep-out for this geometry. The RESISTOR marker on 62/0 does.
        marks = {(36, 10), (42, 10), (110, 5), (117, 5), (117, 10)}
        drawn = set()
        for index in self.layout.layer_indexes():
            if not self.top.bbox_per_layer(index).empty():
                info = self.layout.get_info(index)
                drawn.add((info.layer, info.datatype))
        self.assertEqual(
            drawn - {rule.layer for rule in lc.KEEPOUT_RULES} - {lc.PR_BOUNDARY}, marks
        )
        self.assertEqual(
            {entry["layer"] for entry in self.record["rules"] if not entry["drawn"]},
            set(),
        )

    def test_the_neighbour_controls_stand_at_the_boundary_and_one_step_inside(self):
        _, keepouts = lc.placement_keepouts(self.layout, self.top)
        binding = {side: keepouts[side][1] for side in lc.SIDES}
        boundary = next(
            self.top.shapes(self.layout.layer(*lc.PR_BOUNDARY)).each()
        ).bbox()
        with tempfile.TemporaryDirectory() as scratch:
            gds = Path(scratch) / "neighbour.gds"
            rc.plant_neighbours(build.GDS, gds, binding, 0)
            layout = db.Layout()
            layout.read(str(gds))
            top = layout.cell(build.TOP)
            for name, layer in rc.NEIGHBOUR_LAYERS.items():
                with self.subTest(at="boundary", layer=name):
                    index = layout.layer(*layer)
                    added = db.Region(top.shapes(index)) - db.Region(
                        self.top.shapes(self.layout.layer(*layer))
                    )
                    self.assertEqual(added.bbox(), boundary.enlarged(2000, 2000))
                    self.assertTrue((added & db.Region(boundary)).is_empty())
                    self.assertEqual(added.area(), boundary.enlarged(2000, 2000).area() - boundary.area())
            rc.plant_neighbours(build.GDS, gds, binding, rc.NEIGHBOUR_STEP_DBU)
            layout = db.Layout()
            layout.read(str(gds))
            top = layout.cell(build.TOP)
            for side, rule in binding.items():
                with self.subTest(at="inside", side=side):
                    added = db.Region(top.shapes(layout.layer(*rule.layer))) - db.Region(
                        self.top.shapes(self.layout.layer(*rule.layer))
                    )
                    inside = added & db.Region(boundary)
                    depth = (
                        inside.bbox().width()
                        if side in ("left", "right")
                        else inside.bbox().height()
                    )
                    self.assertEqual(depth, 5)

    def test_the_recorded_neighbour_controls_report_each_sides_rule(self):
        controls = load(rc.IDENTITY)["results"]["controls"]["neighbour"]
        self.assertEqual(controls["at_boundary"]["curated"], {"status": "clean"})
        self.assertEqual(
            controls["at_boundary"]["native"], {"status": "clean_outside_density_rules"}
        )
        at = load("control-neighbour-at-boundary.drc.json")
        self.assertEqual(at["reports"]["curated"]["rule_counts"], {})
        self.assertEqual(
            set(at["reports"]["native"]["rule_counts"]) - set(rc.DENSITY_RULES), set()
        )
        inside = load("control-neighbour-inside-boundary.drc.json")
        self.assertEqual(
            sorted(set(inside["reports"]["native"]["rule_counts"]) - set(rc.DENSITY_RULES)),
            ["M2.2a", "M3.2a", "MIMTM.1", "NW.2b_LV"],
        )
        self.assertEqual(
            sorted(inside["reports"]["curated"]["rule_counts"]),
            ["metal2.space.1", "metal3.space.1", "mim.space.1"],
        )
        self.assertEqual(
            controls["inside_boundary"]["native"]["rule_counts"],
            {"M2.2a": 2, "M3.2a": 6, "MIMTM.1": 1, "NW.2b_LV": 10},
        )
        self.assertEqual(controls["inside_boundary"]["curated"]["not_modeled"], ["NW.2b_LV"])


class Binding(unittest.TestCase):
    """Which leaf cell draws which netlist card, from the extraction and the LVS result."""

    @classmethod
    def setUpClass(cls):
        cls.extract = load("pierce_osc_v3.extract.json")
        cls.lvs = load("pierce_osc_v3.lvs.json")
        cls.bound = extraction.bind(cls.extract, cls.lvs, SUBCKT)

    def edited(self, edit):
        report = json.loads(json.dumps(self.extract))
        edit(report)
        return report

    def device(self, report, card):
        names = next(b.devices for b in self.bound if b.card == card)
        return [d for d in report["devices"] if d["name"] in names]

    def test_every_card_is_bound_to_one_leaf_and_every_leaf_device_to_a_card(self):
        self.assertEqual([b.card for b in self.bound], list(BY_NAME))
        self.assertEqual(len({b.leaf for b in self.bound}), 40)
        counts = {b.card: len(b.devices) for b in self.bound}
        self.assertEqual(sum(counts.values()), 118)
        self.assertEqual(len(self.extract["devices"]), 118)
        self.assertEqual(
            {card: n for card, n in counts.items() if n > 1},
            {
                "MN2": 4,
                "MGAINN": 40,
                "MGAINP": 4,
                "MLIM1": 2,
                "MLIM2": 2,
                "XRD": 4,
                "XRQ": 4,
                "XRF": 20,
                "XRSN": 4,
                "XRSP": 4,
            },
        )
        for b in self.bound:
            with self.subTest(card=b.card):
                # The build names each wrapper cell after the card it draws; the
                # binding reads the nets and dimensions and never the name.
                self.assertEqual(b.wrapper.rsplit("_g", 1)[0], b.card)
                self.assertEqual(b.leaf, b.wrapper + "__core")
                kind = "mos" if b.card[0] == "M" else {"R": "resistor", "C": "capacitor"}[b.card[1]]
                self.assertEqual(b.kind, kind)

    def test_the_binding_agrees_with_the_device_names_lvs_reports(self):
        self.assertEqual(extraction.check_against_lvs(self.bound, self.lvs), 40)
        self.assertEqual(self.lvs["counts"]["devices"]["matched"], 40)
        swapped = list(self.bound)
        i = next(n for n, b in enumerate(swapped) if b.card == "MP1")
        j = next(n for n, b in enumerate(swapped) if b.card == "MP2")
        a, b = swapped[i], swapped[j]
        swapped[i] = extraction.Bound(b.card, a.kind, a.wrapper, a.leaf, a.devices)
        swapped[j] = extraction.Bound(a.card, b.kind, b.wrapper, b.leaf, b.devices)
        with self.assertRaisesRegex(extraction.BindingError, "the bound leaves give"):
            extraction.check_against_lvs(swapped, self.lvs)

    def test_an_extraction_that_is_not_the_matched_layout_is_refused(self):
        def rewire(report):
            self.device(report, "MN1")[0]["nets"]["g"] = "pg"

        def narrower(report):
            self.device(report, "MGAINN")[0]["params"]["w_um"] = 23.0

        def lost_finger(report):
            report["devices"].remove(self.device(report, "MGAINN")[0])

        def lost_card(report):
            for device in self.device(report, "XCQ"):
                report["devices"].remove(device)

        def open_chain(report):
            self.device(report, "XRF")[3]["nets"]["a"] = "XOUT"

        def foreign(report):
            self.device(report, "XC1")[0]["class"] = "cap_mim_1f0_m4m5_noshield"

        def deeper(report):
            self.device(report, "MN1")[0]["instance_path"].append(
                {"cell": "x", "array_index": None}
            )

        for edit, message in (
            (rewire, "leaf cell MN1_g28__core: 0 netlist cards"),
            (narrower, "leaf cell MGAINN_g30__core: 0 netlist cards"),
            (lost_finger, "leaf cell MGAINN_g30__core: 0 netlist cards"),
            (lost_card, r"no leaf cell draws netlist card\(s\) \['XCQ'\]"),
            (open_chain, "series joint\\(s\\) \\['XOUT'\\] also reach another device"),
            (foreign, "is not one the netlist uses"),
            (deeper, "expected one wrapper and one leaf cell"),
        ):
            with self.subTest(edit=edit.__name__):
                with self.assertRaisesRegex(extraction.BindingError, message):
                    extraction.bind(self.edited(edit), self.lvs, SUBCKT)
        mismatch = dict(self.lvs, status="mismatch")
        with self.assertRaisesRegex(extraction.BindingError, "not a match"):
            extraction.bind(self.extract, mismatch, SUBCKT)
        unpaired = json.loads(json.dumps(self.lvs))
        unpaired["net_correspondence"] = [
            row for row in unpaired["net_correspondence"] if row["layout"] != "gq"
        ]
        with self.assertRaisesRegex(extraction.BindingError, "LVS paired no netlist net"):
            extraction.bind(self.extract, unpaired, SUBCKT)

    def test_the_selection_is_the_committed_one_and_leaves_no_instance_out(self):
        selected = extraction.selection(build.GDS, build.TOP, lc.PR_BOUNDARY, self.bound)
        self.assertEqual(selected, load("pierce_osc_v3.selection.json"))
        self.assertEqual(selected["gds_sha256"], sha256(build.GDS))
        self.assertEqual(selected["kind"], "dut")
        self.assertEqual(selected["boundary_layer"], [0, 0])
        self.assertEqual(len(selected["instances"]), 40)
        self.assertEqual(
            sorted(entry["lvs_device"] for entry in selected["instances"]), sorted(BY_NAME)
        )
        layout = db.Layout()
        layout.read(str(build.GDS))
        top = layout.cell(build.TOP)
        placed = list(top.each_inst())
        self.assertEqual(len(placed), 40)
        self.assertEqual(
            sorted(entry["path"][0][0] for entry in selected["instances"]), list(range(40))
        )
        for entry in selected["instances"]:
            wrapper = placed[entry["path"][0][0]].cell
            self.assertEqual(entry["path"][1], [0, 0])
            self.assertEqual(wrapper.child_instances(), 1)
            self.assertEqual(next(wrapper.each_inst()).cell.name, entry["master"])
        with self.assertRaisesRegex(extraction.BindingError, "which no netlist card binds"):
            extraction.selection(build.GDS, build.TOP, lc.PR_BOUNDARY, self.bound[1:])

    def test_the_extracted_netlist_is_read_by_its_card_forms(self):
        text = (
            "* c\n.SUBCKT other a\nM1 a a a a nfet_03v3\n.ENDS other\n"
            ".SUBCKT t a b\nX$1 a b a a nfet_03v3 L=1U\n+ W=2U\nM2 a b a a nfet_03v3\n"
            "R$1 a b 1\nCc a b 1f\nX$2 a b cap_mim_2f0_m4m5_noshield c_length=1U\n.ENDS t\n"
        )
        self.assertEqual(
            extraction.netlist_cards(text, "t"),
            {
                "subckt_line": ".SUBCKT t a b",
                "cards": {
                    "C": 1,
                    "M": 1,
                    "R": 1,
                    "X cap_mim_2f0_m4m5_noshield": 1,
                    "X nfet_03v3": 1,
                },
            },
        )
        with self.assertRaisesRegex(extraction.BindingError, "no .SUBCKT missing"):
            extraction.netlist_cards(text, "missing")

    def test_the_wiring_resistance_is_sheet_resistance_with_nothing_for_a_cut(self):
        self.assertEqual(
            extraction.resistance_levels(self.extract),
            ["Metal1", "Metal2", "Metal3", "Metal4", "Metal5", "Poly2"],
        )
        ns = next(i for i, n in enumerate(self.extract["parasitics"]["nets"]) if n["net"] == "ns")

        def with_a_cut(report):
            net = report["parasitics"]["nets"][ns]
            net["by_layer"].append({"layer": "via1", "resistance_ohm": 4.5, "capacitance_ff": 0.0})
            net["resistance_ohm"] += 4.5

        def heavier(report):
            report["parasitics"]["nets"][ns]["resistance_ohm"] += 4.5

        def heavier_leg(report):
            report["parasitics"]["nets"][ns]["terminals"][0]["resistance_ohm"] += 4.5

        for edit, message in (
            (with_a_cut, r"net ns: resistance on \['via1'\], not a conductor level"),
            (heavier, "net ns: .* is not the .* of its conductor levels"),
            (heavier_leg, "net ns: its legs add up to"),
        ):
            with self.subTest(edit=edit.__name__):
                with self.assertRaisesRegex(extraction.BindingError, message):
                    extraction.resistance_levels(self.edited(edit))

    def test_every_mos_unit_has_one_gate_polygon_and_the_contacts_counted_on_it(self):
        found = extraction.gate_contacts(build.GDS, build.TOP, self.bound)
        self.assertEqual(list(found), [d.name for d in SUBCKT.mos])
        self.assertEqual(
            {card: f["fingers"] for card, f in found.items() if f["fingers"] > 1},
            {"MN2": 4, "MGAINN": 40, "MGAINP": 4, "MLIM1": 2, "MLIM2": 2},
        )
        for card, unit in found.items():
            with self.subTest(card=card):
                self.assertEqual(unit["gate_poly_polygons"], 1)
                self.assertGreaterEqual(unit["gate_contacts"], 1)


class Evidence(unittest.TestCase):
    """The committed record binds the committed netlist, GDS and reports."""

    @classmethod
    def setUpClass(cls):
        cls.record = json.loads((RECORD / "pierce_osc_v3.identity.json").read_text())
        cls.drc = json.loads((RECORD / "pierce_osc_v3.drc.json").read_text())
        cls.lvs = json.loads((RECORD / "pierce_osc_v3.lvs.json").read_text())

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
        for step in (
            "build",
            "drc",
            "drc_native",
            "lvs",
            "lvs_check",
            "erc",
            "erc_check",
            "extract",
            "extract_check",
            "resistance_graph",
            "area",
            "observation",
            "record_check",
        ):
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

    def test_the_committed_reports_are_one_runs_complete_set(self):
        record = rc.read_record(RECORD)
        self.assertEqual(record, self.record)
        self.assertEqual(
            sorted(record["reports"]),
            [
                "control-area-oversize.area.json",
                "control-area-underused.area.json",
                "control-neighbour-at-boundary.drc.json",
                "control-neighbour-inside-boundary.drc.json",
                "control-planted-drc-violation.drc.json",
                "control-planted-lvs-mismatch.lvs.json",
                "control-planted-supply-short.erc.json",
                "control-removed-nwell-tie.erc.json",
                "control-removed-substrate-tie.erc.json",
                "pex-ac_N_tt_25c_3.30v.ngspice.txt",
                "pex-ac_N_tt_25c_3.30v.out.txt",
                "pex-ac_N_tt_25c_3.30v.spice",
                "pierce_osc_v3.area.json",
                "pierce_osc_v3.drc-native.json",
                "pierce_osc_v3.drc.json",
                "pierce_osc_v3.erc.json",
                "pierce_osc_v3.extract.json",
                "pierce_osc_v3.lvs.json",
                "pierce_osc_v3.pex.spice",
                "pierce_osc_v3.resistance-graph.json",
                "pierce_osc_v3.selection.json",
            ],
        )
        self.assertEqual(
            record["results"]["drc_native"]["status"], "clean_outside_density_rules"
        )

    def test_the_superseded_record_is_named_and_stands_as_it_was(self):
        third = "dee569ad50aaf55e187e6822f87dcdb326a39ff2838056028b7dfbd0fb01d26b"
        second = "4847c3374eb740208f44288772c5786b8dab548e788725f797cf0cb6cee69982"
        first = "6af48df9e6aab1acf5ffe0d5ef7b26bd3d85a79cba75c3af434715c5221a0da3"
        chain = ((RECORD, SUPERSEDED, third), (SUPERSEDED, FIRST_BUT_ONE, second), (FIRST_BUT_ONE, ORIGINAL, first))
        for later, earlier, earlier_identity in chain:
            with self.subTest(record=earlier.name):
                record, prior = rc.read_record(later), rc.read_record(earlier)
                entry = record["supersedes"]
                self.assertEqual(entry["record"], rc.record_label(earlier))
                # The identity record lists the SHA-256 of every other file of
                # that record, so this one hash and read_record pin the whole
                # directory.
                self.assertEqual(entry["identity_sha256"], earlier_identity)
                self.assertEqual(sha256(earlier / rc.IDENTITY), entry["identity_sha256"])
                self.assertEqual(entry["gds_sha256"], prior["gds"]["sha256"])
                self.assertEqual(entry["netlist_sha256"], prior["netlist"]["sha256"])
                self.assertTrue(entry["reason"].strip())
        entry = self.record["supersedes"]
        self.assertIn("supply electrical-rule check", entry["reason"])
        self.assertEqual(
            self.record["reports"][rc.PEX], rc.read_record(SUPERSEDED)["reports"][rc.PEX]
        )
        rc.check_superseded(self.record)
        earlier = rc.read_record(ORIGINAL)
        self.assertEqual(
            sorted(p.name for p in ORIGINAL.iterdir()),
            [
                "control-planted-drc-violation.drc.json",
                "control-planted-lvs-mismatch.lvs.json",
                "pierce_osc_v3.drc-native.json",
                "pierce_osc_v3.drc.json",
                "pierce_osc_v3.identity.json",
                "pierce_osc_v3.lvs.json",
            ],
        )
        self.assertEqual(
            earlier["gds"]["sha256"],
            "864c557cab4aef3f4c2c2e3471b08882434736125e0408326948b8981b5fbe19",
        )
        self.assertNotEqual(self.record["gds"]["sha256"], earlier["gds"]["sha256"])
        self.assertEqual(self.record["netlist"]["sha256"], earlier["netlist"]["sha256"])
        # The extracted netlist is the same file in every record of this GDS.
        for record in (RECORD, SUPERSEDED, FIRST_BUT_ONE):
            self.assertEqual(
                record.joinpath(rc.PEX).read_bytes(),
                (FIRST_BUT_ONE / rc.PEX).read_bytes(),
            )
        self.assertNotIn(rc.ERC_REPORT, rc.read_record(SUPERSEDED)["reports"])

    def test_the_extracted_netlist_is_bound_to_the_gds_and_has_the_recorded_form(self):
        report = load("pierce_osc_v3.extract.json")
        found = self.record["results"]["extraction"]
        self.assertEqual(
            report["file"], {"path": "layout/gds/pierce_osc_v3.gds", "scope": "repo"}
        )
        self.assertEqual(
            report["provenance"]["input"]["content_hash"], "sha256:" + sha256(build.GDS)
        )
        self.assertEqual(report["netlist_sha256"], sha256(RECORD / rc.PEX))
        self.assertEqual(found["netlist_sha256"], sha256(RECORD / rc.PEX))
        self.assertEqual(found["gds_sha256"], sha256(build.GDS))
        self.assertEqual(
            report["provenance"]["deck"]["content_hash"],
            self.lvs["provenance"]["deck"]["content_hash"],
        )
        self.assertEqual(found["deck"], report["provenance"]["deck"])
        self.assertEqual(
            report["provenance"]["klt_git_commit"], self.record["klt"]["git_commit"]
        )
        self.assertEqual(
            report["provenance"]["klayout_version"], self.record["klt"]["klayout_version"]
        )
        self.assertEqual(
            report["provenance"]["pdk"]["version"], self.record["pdk"]["open_pdks"]
        )
        text = (RECORD / rc.PEX).read_text()
        cards = extraction.netlist_cards(text, build.TOP)
        self.assertEqual(
            cards["subckt_line"], ".SUBCKT pierce_osc_v3 VDD VSS XIN XOUT EN CLKOUT"
        )
        self.assertEqual(found["subckt_line"], cards["subckt_line"])
        self.assertEqual(
            cards["cards"],
            {
                "C": 214,
                "R": 422,
                "X cap_mim_2f0_m4m5_noshield": 7,
                "X nfet_03v3": 58,
                "X pfet_03v3": 16,
                "X ppolyf_u_1k": 37,
            },
        )
        self.assertEqual(found["cards"], cards["cards"])
        self.assertNotIn("M", cards["cards"])
        self.assertNotIn(".model", text.lower())
        self.assertEqual(
            {pin: entry["subckt_position"] for pin, entry in found["pins"].items()},
            {"VDD": 1, "VSS": 2, "XIN": 3, "XOUT": 4, "EN": 5, "CLKOUT": 6},
        )
        self.assertEqual(
            found["pins"], extraction.pin_labels(build.GDS, build.TOP, report, rc.PINS)
        )
        for entry in found["pins"].values():
            self.assertEqual([label["layer"] for label in entry["labels"]], [[42, 10]])
        self.assertIn("--parasitics --critical-net-all --substrate-tie-ohms 0", found["command"])
        for file in ("extract", "resistance-graph", "lvs"):
            deck = load(f"pierce_osc_v3.{file}.json")["provenance"]["deck"]
            self.assertEqual(deck["options"]["metal_top"], "11K")
            self.assertTrue(deck["options_explicit"]["metal_top"])
        self.assertEqual(found["substrate_dc_tie"]["mode"], "hard")
        self.assertEqual(report["parasitics"]["lateral_coupling"], "computed")
        self.assertFalse(report["parasitics"]["distributed_rc"])

    def test_the_record_reports_the_critical_nets_and_the_two_handed_over_parasitics(self):
        report = load("pierce_osc_v3.extract.json")
        bound = extraction.bind(report, self.lvs, SUBCKT)
        found = self.record["results"]["extraction"]
        self.assertEqual(
            found["critical_nets"], extraction.net_report(report, rc.CRITICAL_NETS, bound)
        )
        self.assertEqual(sorted(found["critical_nets"]), sorted(rc.CRITICAL_NETS))
        ns = found["critical_nets"]["ns"]
        self.assertEqual(sorted(ns["leg_resistance_ohm"]), ["MN2.channel", "XRS.end"])
        self.assertEqual(ns["leg_resistance_ohm"]["MN2.channel"]["legs"], 4)
        self.assertEqual(
            found["critical_nets"]["XIN"]["leg_resistance_ohm"]["MGAINN.gate"]["legs"], 40
        )
        self.assertEqual(found["critical_devices"]["XRS"]["cards"], 1)
        self.assertEqual(
            found["critical_devices"]["mirror_fingers"], {"MN1": 1, "MN2": 4, "MGAINN": 40}
        )
        self.assertEqual(
            sorted(found["critical_nets"]["gd"]["leg_resistance_ohm"]),
            ["MDET.gate", "XCA.top", "XCD.bottom", "XRD.end"],
        )
        plates = found["handed_over"]["load_capacitor_plates"]
        self.assertIs(plates["carried"], False)
        self.assertEqual(
            plates["beneath"],
            extraction.beneath_plates(build.GDS, build.TOP, bound, rc.LOAD_CAPACITORS),
        )
        for card in rc.LOAD_CAPACITORS:
            with self.subTest(card=card):
                beneath = plates["beneath"][card]
                self.assertTrue(beneath["all_metal3_is_terminal"])
                self.assertEqual(beneath["metal3_terminal_beneath_um2"], 13.83)
                self.assertEqual(beneath["total_drawn_beneath_um2"]["Metal3"], 13.83)
                self.assertEqual(
                    beneath["total_drawn_beneath_um2"]["Metal1"],
                    {"XC1": 512.15, "XC2": 94.64}[card],
                )
                self.assertGreater(len(beneath["cards_beneath"]), 5)
        self.assertEqual(len(found["leaves_out"]), 8)
        self.assertIn("beneath", found["leaves_out"][0])
        self.assertIn("contact and via resistance", found["leaves_out"][2])
        self.assertEqual(
            found["wiring_resistance_levels"], extraction.resistance_levels(report)
        )
        gates = found["critical_devices"]["gate_poly"]
        self.assertEqual(gates, extraction.gate_contacts(build.GDS, build.TOP, bound))
        # The 40 fingers of the gain device are reached through one contact.
        self.assertEqual(
            gates["MGAINN"], {"fingers": 40, "gate_poly_polygons": 1, "gate_contacts": 1}
        )
        heads = found["handed_over"]["segmented_resistor_heads"]
        self.assertIs(heads["carried"], True)
        self.assertEqual(
            heads["cards_per_instance"],
            {"XRS": 1, "XRD": 4, "XRQ": 4, "XRF": 20, "XRSN": 4, "XRSP": 4},
        )

    def test_the_graph_resistance_is_recorded_beside_the_star_it_differs_from(self):
        report = load("pierce_osc_v3.extract.json")
        graph = load("pierce_osc_v3.resistance-graph.json")
        bound = extraction.bind(report, self.lvs, SUBCKT)
        found = self.record["results"]["extraction"]["resistance_graph"]
        self.assertEqual(
            graph["provenance"]["input"]["content_hash"], "sha256:" + sha256(build.GDS)
        )
        self.assertIsNone(graph["netlist_sha256"])
        self.assertEqual(
            found["nets"],
            extraction.graph_report(
                graph, report, rc.GRAPH_NETS, bound, build.GDS, build.TOP
            ),
        )
        self.assertIn("--no-netlist", found["command"])
        self.assertIn("the star does neither", found["standing"])
        star = self.record["results"]["extraction"]["critical_nets"]
        for name in rc.GRAPH_NETS:
            with self.subTest(net=name):
                self.assertEqual(found["nets"][name]["status"], "ok")
                self.assertEqual(
                    found["nets"][name]["series_sum_ohm"], star[name]["series_resistance_ohm"]
                )
        ns = found["nets"]["ns"]
        self.assertEqual(ns["ports"], {"MN2": 4, "XRS": 1})
        pair = ns["between_cards_ohm"]["MN2 - XRS"]
        self.assertEqual((pair["pairs"], pair["disconnected"]), (4, 0))
        # The star joins the same two cards through one leg each: less than
        # the drawn path, which the record says in so many words.
        legs = star["ns"]["leg_resistance_ohm"]
        self.assertLess(legs["XRS.end"]["max"] + legs["MN2.channel"]["max"], pair["min"])
        self.assertEqual(found["nets"]["XIN"]["ports"]["MGAINN"], 40)
        self.assertEqual(found["nets"]["gd"]["diagnostics"], ["terminals_disconnected"])

    def test_the_area_rows_are_the_measurement_of_the_committed_gds(self):
        selection = load("pierce_osc_v3.selection.json")
        report = load("pierce_osc_v3.area.json")
        self.assertEqual(report, measure_area.measure(build.GDS, selection))
        self.assertEqual(report["spec_revision"], "e51a57f9da62018831ea4e4aaf22edb74a09bea8")
        self.assertEqual((report["top"], report["dbu_um"]), ("pierce_osc_v3", 0.001))
        self.assertEqual(
            (report["boundary"]["width_um"], report["boundary"]["height_um"]),
            (217.9, 123.39),
        )
        self.assertEqual(report["area"]["mm2"], 0.026886681)
        self.assertEqual(
            (report["area"]["verdict"], report["area"]["meets_stretch"]), ("pass", False)
        )
        self.assertEqual(report["area_eff"]["union_mm2"], 0.0135088214)
        self.assertAlmostEqual(report["area_eff"]["utilization_pct"], 50.2435440, places=6)
        self.assertEqual(report["area_eff"]["verdict"], "pass")
        self.assertEqual(len(report["instances"]), 40)
        self.assertTrue(all(entry["included"] for entry in report["instances"]))
        self.assertEqual(self.record["results"]["area"], dict(
            rc.area_summary(report), selection=self.record["results"]["area"]["selection"]
        ))
        self.assertEqual(
            self.record["results"]["area"]["selection"]["by_class"],
            {"mos": 27, "resistor": 6, "capacitor": 7},
        )

    def test_both_area_controls_fail_their_own_row_through_the_same_measurement(self):
        controls = self.record["results"]["controls"]["area"]
        oversize = load("control-area-oversize.area.json")
        underused = load("control-area-underused.area.json")
        self.assertEqual(
            (oversize["boundary"]["width_um"], oversize["boundary"]["height_um"]),
            (200.0, 160.0),
        )
        self.assertEqual(
            (oversize["area"]["mm2"], oversize["area"]["verdict"]), (0.032, "fail")
        )
        self.assertEqual(oversize["area_eff"]["verdict"], "pass")
        self.assertEqual(
            (underused["area"]["mm2"], underused["area"]["verdict"]), (0.025, "pass")
        )
        self.assertEqual(
            (
                underused["area_eff"]["union_mm2"],
                underused["area_eff"]["utilization_pct"],
                underused["area_eff"]["verdict"],
            ),
            (0.009, 36.0, "fail"),
        )
        for name, report in (("oversize", oversize), ("underused", underused)):
            self.assertEqual(report["kind"], "control")
            self.assertEqual(
                controls[name],
                dict(rc.area_summary(report), control_gds_sha256=report["gds_sha256"]),
            )
        with tempfile.TemporaryDirectory() as scratch:
            found = rc.area_controls(Path(scratch) / "gds", Path(scratch))
            self.assertEqual(found, controls)
            for name, report in (("oversize", oversize), ("underused", underused)):
                self.assertEqual(
                    json.loads(
                        (Path(scratch) / f"control-area-{name}.area.json").read_text()
                    ),
                    report,
                )

    def test_the_observation_is_the_harness_deck_with_the_extracted_netlist(self):
        observed = self.record["results"]["pex_observation"]
        self.assertEqual(observed["status"], "ran")
        self.assertIn("No specification row is claimed", observed["standing"])
        deck = (RECORD / observed["deck"]["file"]).read_text()
        base = (rc.REPO_ROOT / observed["deck"]["base_deck"]["path"]).read_text()
        pex = (RECORD / rc.PEX).read_text()
        reference = build.NETLIST.read_text()
        self.assertIn(reference, base)
        self.assertEqual(deck, base.replace(reference, pex))
        self.assertIn("\nX1 vdd 0 xin xout en clk pierce_osc_v3\n", deck)
        self.assertEqual(observed["deck"]["sha256"], sha256(RECORD / observed["deck"]["file"]))
        self.assertEqual(observed["dut"]["sha256"], sha256(RECORD / rc.PEX))
        self.assertEqual(observed["exit_code"], 0)
        self.assertNotIn("verdict", observed["measured"])
        dut = rc.harness_dut()
        found = dut.analyze_ac(
            (RECORD / f"pex-{rc.OBSERVATION_UNIT}.out.txt").read_text(), dut.FIXTURES["N"]
        )
        self.assertEqual(found["r_neg_ohm"], observed["measured"]["r_neg_ohm"])
        self.assertEqual(found["f_root_hz"], observed["measured"]["f_root_hz"])
        self.assertAlmostEqual(observed["measured"]["r_neg_ohm"], 592.766, places=3)
        self.assertAlmostEqual(observed["reference_netlist"]["r_neg_ohm"], 636.614, places=3)

    def test_the_readme_status_gives_the_measured_area_and_the_stage(self):
        report = load("pierce_osc_v3.area.json")
        lines = (rc.REPO_ROOT / "README.md").read_text().splitlines()
        start = lines.index("## Status")
        self.assertEqual(
            lines[start + 2 : start + 6],
            [
                "```",
                f"Area (measured, post-layout): {report['area']['mm2']:.4f} mm²",
                "Design stage: layout-DRC-LVS-clean",
                "```",
            ],
        )


class SupplyErc(unittest.TestCase):
    """The supply electrical-rule check: its spec, its report and its controls."""

    @classmethod
    def setUpClass(cls):
        cls.spec = json.loads(rc.ERC_SPEC.read_text())
        cls.report = load(rc.ERC_REPORT)
        cls.found = load(rc.IDENTITY)["results"]["erc"]

    def edited(self, edit):
        report = json.loads(json.dumps(self.report))
        edit(report)
        return report

    def test_the_spec_declares_the_conductors_the_two_supplies_and_a_tap_for_each_body(self):
        status, validated = klt_json("erc", "--validate-spec", str(rc.ERC_SPEC))
        self.assertEqual(status, 0)
        self.assertEqual(validated["status"], "valid")
        self.assertEqual(
            validated["counts"], {"stackup": 6, "vias": 5, "nets": 2, "ties": 2, "devices": 0}
        )
        self.assertEqual(
            self.spec["stackup"],
            [
                {"name": "Poly2", "layer": "30/0", "role": "gate", "active_layer": "22/0"},
                {"name": "Metal1", "layer": "34/0"},
                {"name": "Metal2", "layer": "36/0", "label_layer": "36/10"},
                {"name": "Metal3", "layer": "42/0", "label_layer": "42/10"},
                {"name": "Metal4", "layer": "46/0"},
                {"name": "Metal5", "layer": "81/0"},
            ],
        )
        self.assertEqual(
            [(v["name"], v["layer"], v["between"]) for v in self.spec["vias"]],
            [
                ("Contact", "33/0", ["Poly2", "Metal1"]),
                ("Via1", "35/0", ["Metal1", "Metal2"]),
                ("Via2", "38/0", ["Metal2", "Metal3"]),
                ("Via3", "40/0", ["Metal3", "Metal4"]),
                ("Via4", "41/0", ["Metal4", "Metal5"]),
            ],
        )
        self.assertEqual(
            self.spec["nets"],
            [
                {"name": "VDD", "kind": "supply"},
                {"name": "VSS", "kind": "supply"},
            ],
        )
        self.assertEqual([t["name"] for t in self.spec["ties"]], list(rc.ERC_TIES))
        nwell, substrate = self.spec["ties"]
        self.assertEqual(
            (nwell["well_layer"], nwell["tap_layer"], nwell["tap_requires"], nwell["net"]),
            ("21/0", "22/0", ["32/0"], "VDD"),
        )
        self.assertEqual(
            (
                substrate["well_layer"],
                substrate["well_complement_of"],
                substrate["tap_layer"],
                substrate["tap_requires"],
                substrate["net"],
            ),
            (None, "21/0", "22/0", ["31/0"], "VSS"),
        )
        # Both taps reach their net through a contact: without it a tap is
        # joined to every Metal1 shape above it, and the supplies read shorted.
        for tie in self.spec["ties"]:
            self.assertEqual((tie["through"], tie["connect_to"]), ("Contact", "Metal1"))
        self.assertEqual(set(self.spec) - {"_comment"}, {"stackup", "vias", "nets", "ties"})

    def test_the_report_is_bound_to_the_gds_the_spec_and_the_deck(self):
        report = self.report
        self.assertEqual(
            report["file"], {"path": "layout/gds/pierce_osc_v3.gds", "scope": "repo"}
        )
        self.assertEqual(report["spec"], "layout/erc-supply-spec.json")
        self.assertEqual((report["top"], report["pdk"]), ("pierce_osc_v3", "gf180mcu"))
        self.assertEqual(
            report["provenance"]["input"]["content_hash"], "sha256:" + sha256(build.GDS)
        )
        self.assertEqual(
            report["provenance"]["spec"]["content_hash"], "sha256:" + sha256(rc.ERC_SPEC)
        )
        self.assertEqual(
            report["provenance"]["spec"]["content_hash"], self.found["spec"]["sha256"]
        )
        self.assertEqual(
            report["provenance"]["deck"],
            load("pierce_osc_v3.drc.json")["provenance"]["deck"],
        )
        self.assertEqual(
            report["provenance"]["klt_git_commit"], "c3e630d28f19e0f309e8fe6709daf90b8f1cb6c2"
        )
        self.assertFalse(report["findings_only"])
        self.assertEqual(report["erc_status"], "clean")
        self.assertEqual(report["erc_findings"], [])
        self.assertEqual(
            [(n["name"], n["matched_islands"], n["expected_islands"]) for n in report["nets"]],
            [("VDD", 1, 1), ("VSS", 1, 1)],
        )
        coverage = report["erc_coverage"]
        for identity in (
            "erc.supply_short",
            "erc.supply_short.substrate",
            'erc.net_connectivity:["VDD"]',
            'erc.net_connectivity:["VSS"]',
            'erc.missing_tie:["nwell_vdd_tap"]',
            'erc.missing_tie:["substrate_vss_tap"]',
        ):
            with self.subTest(identity=identity):
                self.assertIn(identity, coverage["checked"])
                self.assertNotIn(identity, [e["id"] for e in coverage["inapplicable"]])
        self.assertEqual(
            sorted(c for c in coverage["checked"] if c.startswith("erc.floating_gate")),
            sorted(f'erc.floating_gate:["gate{i}"]' for i in range(14)),
        )
        self.assertEqual((coverage["skipped"], coverage["inapplicable"]), ([], []))
        self.assertIs(coverage["missing_tie_checked"], True)
        self.assertEqual(
            coverage["checked_by_well_assertion"], ['erc.missing_tie:["substrate_vss_tap"]']
        )
        self.assertEqual(coverage["checked_by_assertion"], [])
        self.assertEqual(coverage["layers_in_stream_without_declaration"], [])
        self.assertEqual(rc.erc_problems(report), [])
        self.assertEqual(self.found, rc.erc_summary(report))
        self.assertEqual(
            self.found["command"],
            "klt erc layout/gds/pierce_osc_v3.gds layout/erc-supply-spec.json "
            "--top pierce_osc_v3 --deck gf180mcu --pdk gf180mcu",
        )

    def test_every_well_and_the_substrate_is_tied_by_a_reached_tap(self):
        layout = db.Layout()
        layout.read(str(build.GDS))
        top = layout.top_cell()

        def drawn(*layer):
            return db.Region(top.begin_shapes_rec(layout.layer(*layer))).merged()

        wells = drawn(21, 0)
        self.assertEqual(wells.count(), 13)
        self.assertEqual((drawn(22, 0) & drawn(32, 0) & wells).count(), 26)
        self.assertEqual(((drawn(22, 0) & drawn(31, 0)) - wells).count(), 27)
        bodies = self.report["provenance"]["substrate_bodies"]
        boxes = (
            f"{p.bbox().left},{p.bbox().bottom},{p.bbox().right},{p.bbox().top}"
            for p in wells.each()
        )
        self.assertEqual(
            sorted(b["id"] for b in bodies if b["kind"] == "well"), sorted(boxes)
        )
        tied = [b["ties"] for b in bodies if b["kind"] == "well"]
        self.assertTrue(all(t == ["nwell_vdd_tap"] for t in tied))
        self.assertEqual(
            [b for b in bodies if b["kind"] == "substrate"],
            [{"kind": "substrate", "id": "vsubs", "ties": ["substrate_vss_tap"]}],
        )
        self.assertEqual(self.found["bodies"], bodies)
        # The deck's device bodies are cut out of the conductors: the poly
        # resistors from Poly2 and the Via4 under each MiM's recognised
        # bottom plate from Via4; the top plate's own layer matches no role.
        self.assertEqual(
            [(d["name"], d["on"], d["source"]) for d in self.report["provenance"]["devices"]],
            [
                ("ppolyf_u_1k", "Poly2", "deck"),
                ("cap_mim_2f0_m4m5_noshield", None, "deck"),
                ("cap_mim_2f0_m4m5_noshield", "Via4", "deck"),
            ],
        )
        self.assertGreater(self.report["provenance"]["devices"][0]["body_area_um2"], 0)
        self.assertGreater(self.report["provenance"]["devices"][2]["body_area_um2"], 0)
        self.assertEqual(
            [
                (entry["name"], entry["label_layer"], entry["label_text_count"])
                for entry in self.report["provenance"]["label_layers"]
            ],
            [("Metal2", "36/10", 1), ("Metal3", "42/10", 17)],
        )

    def test_the_antenna_ratios_are_graded_and_recorded_not_gated(self):
        antenna = self.found["antenna"]
        self.assertEqual((self.found["status"], self.found["exit_code"]), ("violations", 3))
        self.assertEqual(self.found["erc_status"], "clean")
        self.assertEqual(antenna["status"], "violations")
        self.assertEqual(antenna["checked"], 14 * 5)
        self.assertEqual(antenna["skipped"], [])
        self.assertEqual(
            antenna["inapplicable"],
            [
                {
                    "id": 'antenna:["gate_reference_levels"]',
                    "reason": "gate_reference_level",
                    "count": 14,
                }
            ],
        )
        self.assertEqual(
            {layer: limit["max"] for layer, limit in antenna["limits"].items()},
            {f"Metal{i}": 400.0 for i in range(1, 6)},
        )
        sources = [limit["source"] for limit in antenna["limits"].values()]
        self.assertTrue(all("antenna.rb" in source for source in sources))
        self.assertEqual(len(antenna["gates"]), 14)
        failing = [g["net"] for g in antenna["gates"] if g["antenna_verdict"] != "pass"]
        self.assertEqual(failing, ["XOUT"])
        self.assertEqual(
            [
                (v["net"], v["layer"], v["antenna_ratio"], v["antenna_ratio_max"])
                for v in antenna["violations"]
            ],
            [("XOUT", "Metal4", 426.338839, 400.0), ("XOUT", "Metal5", 426.338839, 400.0)],
        )
        self.assertTrue(all(v["has_contacted_diffusion"] for v in antenna["violations"]))
        xout = next(g for g in antenna["gates"] if g["net"] == "XOUT")
        self.assertLess(max(xout["antenna_ratio"][f"Metal{i}"] for i in (1, 2, 3)), 400)
        self.assertIn("not gated", antenna["standing"])
        # The largest ratio of any other gate, nb's, is below the limit.
        others = [max(g["antenna_ratio"].values()) for g in antenna["gates"] if g["net"] != "XOUT"]
        self.assertEqual(max(others), 356.9616)

    def test_a_planted_short_and_each_removed_tie_are_reported_by_the_same_spec(self):
        controls = load(rc.IDENTITY)["results"]["controls"]["erc"]
        short = load("control-planted-supply-short.erc.json")
        removed = [load(f"control-removed-{w}-tie.erc.json") for w in rc.REMOVED_TIES]
        for report in (short, *removed):
            self.assertEqual(report["spec"], "layout/erc-supply-spec.json")
            self.assertEqual(report["file"], {"path": None, "scope": "external"})
            self.assertEqual(
                report["provenance"]["spec"]["content_hash"], "sha256:" + sha256(rc.ERC_SPEC)
            )
            self.assertNotEqual(
                report["provenance"]["input"]["content_hash"], "sha256:" + sha256(build.GDS)
            )
            self.assertEqual(report["erc_status"], "violations")
        self.assertEqual(short["status"], "violations")
        self.assertEqual(
            [(f["rule"], f["net"], f["other_net"], f["via"]) for f in short["erc_findings"]],
            [("erc.supply_short", "VDD", "VSS", "metal")],
        )
        self.assertEqual(
            [(n["name"], n["matched_islands"]) for n in short["nets"]], [("VDD", 1), ("VSS", 1)]
        )
        for which, expected in rc.REMOVED_TIES.items():
            report = load(f"control-removed-{which}-tie.erc.json")
            with self.subTest(which=which):
                self.assertEqual(
                    [(f["rule"], f["net"], f["layer"]) for f in report["erc_findings"]],
                    [("erc.missing_tie", expected["net"], expected["tie"])],
                )
                self.assertEqual(
                    report["erc_findings"][0]["description"],
                    f"well/tub region has no '{expected['tie']}' tap contact drawn inside it",
                )
                self.assertNotIn(
                    "erc.supply_short", [f["rule"] for f in report["erc_findings"]]
                )
        recorded = {"supply_short": controls["supply_short"]}
        recorded.update(controls["removed_tie"])
        for name, report in [("supply_short", short), *(
            (which, load(f"control-removed-{which}-tie.erc.json")) for which in rc.REMOVED_TIES
        )]:
            with self.subTest(control=name):
                self.assertEqual(
                    recorded[name]["findings"], [rc.erc_finding(f) for f in report["erc_findings"]]
                )
                self.assertEqual(recorded[name]["erc_status"], "violations")
        self.assertIn("bridge", controls["supply_short"]["planted"])
        # Each planted layout, built again here, is the file the report names.
        with tempfile.TemporaryDirectory() as scratch:
            gds = Path(scratch) / "control.gds"
            at = rc.plant_supply_short(build.GDS, gds)
            self.assertEqual(sha256(gds), controls["supply_short"]["control_gds_sha256"])
            self.assertIn(str(at), controls["supply_short"]["planted"])
            self.assertIsNone(short["erc_findings"][0]["bbox"])
            for which in rc.REMOVED_TIES:
                at, implant = rc.plant_removed_tie(build.GDS, gds, which)
                with self.subTest(rebuilt=which):
                    self.assertEqual(
                        sha256(gds), controls["removed_tie"][which]["control_gds_sha256"]
                    )
                    self.assertIn(f"the {implant} of", controls["removed_tie"][which]["planted"])
                    self.assertIn(str(at), controls["removed_tie"][which]["planted"])

    def test_every_way_a_report_falls_short_of_the_supply_conditions_is_named(self):
        def split(report):
            report["nets"][0]["matched_islands"] = 2

        def untied(report):
            report["erc_findings"] = [
                {
                    "rule": "erc.missing_tie",
                    "net": "VDD",
                    "other_net": None,
                    "layer": "nwell_vdd_tap",
                }
            ]
            report["erc_finding_count"] = 1
            report["erc_status"] = "violations"

        def skipped_tie(report):
            report["erc_coverage"]["checked"].remove('erc.missing_tie:["nwell_vdd_tap"]')
            report["erc_coverage"]["skipped"].append(
                {"id": 'erc.missing_tie:["nwell_vdd_tap"]', "reason": "degenerate_tap_declaration"}
            )
            report["erc_status"] = "clean_partial"

        def short_not_computed(report):
            checked = report["erc_coverage"]["checked"]
            checked.remove("erc.supply_short")
            checked.remove("erc.supply_short.substrate")
            report["erc_coverage"]["inapplicable"].append(
                {
                    "id": "erc.supply_short",
                    "reason": "substrate_isolation_undecidable",
                    "missing": ["--deck"],
                }
            )

        def other_gds(report):
            report["provenance"]["input"]["content_hash"] = "sha256:" + "0" * 64

        def other_spec(report):
            report["provenance"]["spec"]["content_hash"] = "sha256:" + "0" * 64

        def other_deck(report):
            report["provenance"]["deck"] = None

        def findings_only(report):
            report["findings_only"] = True

        for edit, messages in (
            (split, ["supply VDD islands: (2, 1), expected (1, 1)"]),
            (untied, ["ERC erc_status: violations, expected clean", "ERC findings:"]),
            (
                skipped_tie,
                [
                    "tie nwell_vdd_tap checked: False, expected True",
                    "tie nwell_vdd_tap skipped: True, expected False",
                    "ERC skipped work: ['erc.missing_tie:[\"nwell_vdd_tap\"]'], expected []",
                    "ERC erc_status: clean_partial, expected clean",
                ],
            ),
            (
                short_not_computed,
                [
                    "erc.supply_short checked: False, expected True",
                    "erc.supply_short.substrate checked: False, expected True",
                    "erc.supply_short inapplicable: True, expected False",
                    "ERC inapplicable work: ['erc.supply_short'], expected []",
                ],
            ),
            (other_gds, ["ERC report input: sha256:0000"]),
            (other_spec, ["ERC report supply spec: sha256:0000"]),
            (other_deck, ["ERC report deck: None, expected gf180mcu"]),
            (findings_only, ["ERC report findings_only: True, expected False"]),
        ):
            with self.subTest(edit=edit.__name__):
                found = "\n".join(rc.erc_problems(self.edited(edit)))
                for message in messages:
                    self.assertIn(message, found)
                with self.assertRaisesRegex(rc.CheckError, "supply ERC"):
                    rc.check_erc(self.edited(edit))

    def test_the_check_mode_rehashes_the_gds_the_spec_and_the_deck(self):
        with contextlib.chdir(rc.REPO_ROOT):
            status, check = klt_json("erc", "--check", str(RECORD / rc.ERC_REPORT))
        self.assertEqual(status, 0)
        self.assertEqual(check["status"], "match")
        self.assertEqual(
            {c["field"]: c["match"] for c in check["checks"]},
            {
                "provenance.input.content_hash": True,
                "provenance.spec.content_hash": True,
                "provenance.deck.content_hash": True,
            },
        )
        self.assertEqual(
            {c["field"]: c["expected"] for c in check["checks"]},
            {
                "provenance.input.content_hash": "sha256:" + sha256(build.GDS),
                "provenance.spec.content_hash": "sha256:" + sha256(rc.ERC_SPEC),
                "provenance.deck.content_hash": self.found["deck"]["content_hash"],
            },
        )
        for part in ("input", "spec"):
            field = f"provenance.{part}.content_hash"
            with self.subTest(changed=part), tempfile.TemporaryDirectory() as scratch:

                def other_hash(report):
                    report["provenance"][part]["content_hash"] = "sha256:" + "0" * 64

                report = self.edited(other_hash)
                edited = Path(scratch) / rc.ERC_REPORT
                edited.write_text(json.dumps(report))
                with contextlib.chdir(rc.REPO_ROOT):
                    status, check = klt_json("erc", "--check", str(edited))
                self.assertEqual(status, 3)
                self.assertEqual(check["status"], "drifted")
                # A copy outside every repository cannot resolve its layout,
                # so the input field is among the drifted ones in both cases.
                self.assertIn(field, [c["field"] for c in check["checks"] if not c["match"]])

    def test_the_readme_lists_the_step_and_what_it_does_not_cover(self):
        text = (LAYOUT / "README.md").read_text()
        self.assertIn("klt erc", text)
        self.assertIn("pierce_osc_v3.erc.json", text)
        self.assertIn("erc-supply-spec.json", text)
        self.assertIn("426.3", text)
        self.assertNotIn("reports-r3/`, contains", text)


class Revision(unittest.TestCase):
    """CI's check that the committed files and the record describe one revision."""

    def setUp(self):
        self.record = scratch_record(self)

    def found(self):
        return "\n".join(rc.check_revision(self.record))

    def test_the_committed_record_describes_the_committed_files(self):
        self.assertEqual(rc.check_revision(RECORD), [])
        self.assertEqual(rc.check_revision(self.record), [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rc.main(["--check-record"]), 0)
            self.assertEqual(rc.main(["--check-record", str(self.record)]), 0)
        self.assertIn("record layout/reports-r4: it describes the committed", out.getvalue())

    def test_a_changed_gds_is_reported_against_every_report_of_it(self):
        layout = db.Layout()
        layout.read(str(build.GDS))
        layout.cell(build.TOP).shapes(layout.layer(*lc.METAL5)).insert(
            db.Box(1000, 1000, 2000, 2000)
        )
        gds = self.record.parent / "edited.gds"
        rc.write_gds(layout, gds)
        with mock.patch.object(rc, "GDS", gds):
            found = self.found()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(rc.main(["--check-record", str(self.record)]), 1)
        self.assertIn("describe different revisions", err.getvalue())
        for what in (
            "identity record gds.sha256",
            "DRC report input",
            "PDK-native DRC report input",
            "LVS report layout",
            "ERC report input",
            "extraction report input",
            "selection gds_sha256",
            "area report gds_sha256",
        ):
            with self.subTest(what=what):
                self.assertIn(what, found)

    def test_a_changed_supply_spec_is_reported_without_a_new_erc_report(self):
        spec = self.record.parent / "erc-supply-spec.json"
        spec.write_text(rc.ERC_SPEC.read_text().replace('"kind": "supply"', '"kind": "signal"', 1))
        with mock.patch.object(rc, "ERC_SPEC", spec):
            found = self.found()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(rc.main(["--check-record", str(self.record)]), 1)
        self.assertIn("ERC report supply spec: sha256:ed10f927", found)
        self.assertIn("ERC report spec path", found)
        self.assertIn("ERC report supply spec", err.getvalue())

    def test_an_erc_report_that_is_not_the_recorded_one_is_reported(self):
        def split(text):
            report = json.loads(text)
            report["nets"][0]["matched_islands"] = 2
            return json.dumps(report)

        rewrite(self.record, rc.ERC_REPORT, split)
        found = self.found()
        self.assertIn("supply VDD islands: (2, 1), expected (1, 1)", found)
        self.assertIn("identity record ERC", found)

        other = scratch_record(self)
        identity = json.loads((other / rc.IDENTITY).read_text())
        identity["results"]["erc"]["nets"]["VDD"]["matched_islands"] = 2
        rc.write_json(other / rc.IDENTITY, identity)
        self.assertIn("identity record ERC", "\n".join(rc.check_revision(other)))

    def test_a_record_from_before_the_supply_check_holds_no_erc_report(self):
        older = scratch_record(self)
        for name in (*(
            n for n in rc.read_record(older)["reports"] if n.endswith(".erc.json")
        ),):
            (older / name).unlink()
        identity = json.loads((older / rc.IDENTITY).read_text())
        for name in list(identity["reports"]):
            if name.endswith(".erc.json"):
                del identity["reports"][name]
        del identity["results"]["erc"]
        del identity["results"]["controls"]["erc"]
        del identity["decks"]["erc"]
        for key in ("erc", "erc_check"):
            del identity["rerun"][key]
        rc.write_json(older / rc.IDENTITY, identity)
        self.assertEqual(rc.check_revision(older), [])
        for record in (SUPERSEDED, FIRST_BUT_ONE):
            with self.subTest(record=record.name):
                self.assertEqual(rc.check_revision(record), [])

    def test_a_changed_netlist_is_reported(self):
        netlist = self.record.parent / "pierce_osc_v3.spice"
        text = build.NETLIST.read_text()
        self.assertEqual(text.count("pfet_03v3 w=4u l=0.5u"), 1)
        netlist.write_text(text.replace("pfet_03v3 w=4u l=0.5u", "pfet_03v3 w=5u l=0.5u"))
        with mock.patch.object(rc, "NETLIST", netlist):
            found = self.found()
        self.assertIn("identity record netlist.sha256", found)
        self.assertIn("LVS report reference", found)
        self.assertIn("selection and area: leaf cell MENP_g1__core: 0 netlist cards", found)

    def test_an_extracted_netlist_other_than_the_reports_is_reported(self):
        rewrite(self.record, rc.PEX, lambda text: text.replace("W=2U", "W=3U", 1))
        found = self.found()
        self.assertIn("extraction report netlist", found)
        self.assertIn("identity record extraction netlist", found)
        self.assertIn("observation deck: it does not contain the extracted netlist", found)

    def test_a_series_path_plus_a_disconnected_cycle_is_refused(self):
        def disconnect(text):
            report = json.loads(text)
            segments = [
                device for device in report["devices"]
                if device["instance_path"][0]["cell"].startswith("XRD_")
            ]
            # Reuse all three original joint names and both external terminals.
            nets = {device["nets"][end] for device in segments for end in ("a", "b")}
            i, j, k = sorted(nets - {"gd", "n1"})
            edges = [("gd", i), (i, "n1"), (j, k), (j, k)]
            for device, (a, b) in zip(segments, edges, strict=True):
                device["nets"].update(a=a, b=b)
            return json.dumps(report)

        rewrite(self.record, "pierce_osc_v3.extract.json", disconnect)
        self.assertIn("series path connects 2 of 4 segments", self.found())

    def test_an_extraction_report_of_another_gds_is_reported(self):
        digest = sha256(build.GDS)
        rewrite(
            self.record,
            "pierce_osc_v3.extract.json",
            lambda text: text.replace(f"sha256:{digest}", "sha256:" + "0" * 64),
        )
        self.assertIn("extraction report input", self.found())
        status, check = klt_json(
            "extract",
            str(build.GDS),
            "--check",
            str(self.record / "pierce_osc_v3.extract.json"),
        )
        self.assertNotEqual(status, 0)
        self.assertEqual(check["status"], "drifted")

    def test_an_area_record_that_is_not_the_measurement_is_reported(self):
        rewrite(
            self.record,
            "pierce_osc_v3.area.json",
            lambda text: text.replace('"mm2": 0.026886681', '"mm2": 0.016886681'),
        )
        found = self.found()
        self.assertIn("identity record area", found)
        self.assertIn("area report:", found)

    def test_a_selection_that_is_not_the_lvs_matched_one_is_reported(self):
        def drop(text):
            selection = json.loads(text)
            selection["instances"] = [
                entry for entry in selection["instances"] if entry["lvs_device"] != "XC1"
            ]
            return json.dumps(selection)

        rewrite(self.record, "pierce_osc_v3.selection.json", drop)
        found = self.found()
        self.assertIn("selection:", found)
        self.assertIn("area report:", found)

        def reclass(text):
            selection = json.loads(text)
            for entry in selection["instances"]:
                if entry["lvs_device"] == "XC2":
                    entry["device_class"] = "routing"
            return json.dumps(selection)

        other = scratch_record(self)
        rewrite(other, "pierce_osc_v3.selection.json", reclass)
        self.assertIn("selection:", "\n".join(rc.check_revision(other)))

    def test_a_report_changed_after_the_record_was_written_is_refused(self):
        path = self.record / "pierce_osc_v3.area.json"
        path.write_text(path.read_text().replace("0.026886681", "0.016886681"))
        with self.assertRaisesRegex(rc.CheckError, "area.json.*SHA-256"):
            rc.check_revision(self.record)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(rc.main(["--check-record", str(self.record)]), 1)
        self.assertIn("SHA-256", err.getvalue())

    def test_a_changed_superseded_record_is_reported(self):
        earlier = self.record.parent / "earlier"
        shutil.copytree(SUPERSEDED, earlier)
        identity = json.loads((self.record / rc.IDENTITY).read_text())
        identity["supersedes"]["record"] = str(earlier)
        rc.write_json(self.record / rc.IDENTITY, identity)
        self.assertEqual(rc.check_revision(self.record), [])
        kept = (earlier / rc.IDENTITY).read_bytes()
        (earlier / rc.IDENTITY).write_bytes(kept.replace(b"217.9", b"217.8", 1))
        self.assertIn("is not the record this one superseded", self.found())
        (earlier / rc.IDENTITY).write_bytes(kept)
        (earlier / "pierce_osc_v3.drc.json").unlink()
        self.assertIn("but its identity record lists", self.found())


class Runner(unittest.TestCase):
    """A run never writes into a record, and a record is published whole or not at all.

    The steps run for real except those that need the PDK, the ``klt``
    executable or ngspice: the pin check, the build, the lookup of the
    keep-out rules in the installed PDK deck, ``klt`` itself and the one
    ngspice run, which answer here with the committed reports. The boundary
    check, the device binding, the selection, the area measurement with its
    controls and the composition of the observation deck run as they do on
    a host with the PDK. A scratch copy of the committed record lets the
    tests detect writes without touching the checkout."""

    COMMITTED = RECORD

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="runner_"))
        self.addCleanup(shutil.rmtree, self.scratch)
        self.reports = self.scratch / "reports"
        shutil.copytree(self.COMMITTED, self.reports)
        self.record = json.loads((self.COMMITTED / rc.IDENTITY).read_text())
        self.calls = []
        self.fail_at = None
        self.klt_commit = self.record["klt"]["git_commit"]
        for name, fake in (
            ("REPORTS", self.reports),
            ("pin_check", lambda: self.calls.append("pin")),
            ("build", self.build),
            ("klt", self.klt),
            ("rule_sources", self.rule_sources),
            ("simulate", self.simulate),
        ):
            patcher = mock.patch.object(rc, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def build(self, rebuild):
        self.calls.append("build")
        gds = self.record["gds"]
        if rebuild:
            return (
                f"wrote {gds['path']}: sha256 {gds['sha256']}, placement boundary "
                "217.90 x 123.39 µm, 56 tap strips"
            )
        return f"{gds['path']}: rebuild is byte-identical (sha256 {gds['sha256']})"

    def rule_sources(self):
        self.calls.append("rules")
        return self.record["boundary"]["pdk_rule_decks_sha256"]

    def simulate(self, deck, pdk_root):
        self.calls.append("ngspice")
        if self.fail_at == "ngspice":
            raise rc.CheckError("ngspice was interrupted")
        unit = f"pex-{rc.OBSERVATION_UNIT}"
        return (
            0,
            (self.COMMITTED / f"{unit}.out.txt").read_text(),
            (self.COMMITTED / f"{unit}.ngspice.txt").read_text(),
            self.record["results"]["pex_observation"]["ngspice"],
        )

    CONTROL_DRC = {
        "planted_drc_violation.gds": "control-planted-drc-violation.drc.json",
        "planted_neighbour_at_boundary.gds": "control-neighbour-at-boundary.drc.json",
        "planted_neighbour_inside_boundary.gds": "control-neighbour-inside-boundary.drc.json",
    }
    CONTROL_ERC = {
        "planted_supply_short.gds": "control-planted-supply-short.erc.json",
        "removed_nwell_tie.gds": "control-removed-nwell-tie.erc.json",
        "removed_substrate_tie.gds": "control-removed-substrate-tie.erc.json",
    }

    def klt(self, *args, output=None, ok=(0,), stdout=None, cwd=None):
        command = args[0]
        curated_side = False
        if command == "erc":
            self.assertEqual(cwd, rc.REPO_ROOT)
            name = self.CONTROL_ERC.get(Path(args[1]).name, rc.ERC_REPORT)
            self.assertEqual(Path(args[2]).name, rc.ERC_SPEC.name)
        elif command == "drc":
            native = "--engine" in args
            command = "drc-native" if native else "drc"
            name = self.CONTROL_DRC.get(
                Path(args[1]).name, f"{rc.TOP}.{command}.json"
            )
            # The committed neighbour reports hold both decks' results.
            curated_side = "neighbour" in name and not native
        elif command == "extract":
            graph = "--resistance-graph" in args
            command = "resistance-graph" if graph else "extract"
            self.calls.append(command)
            if command == self.fail_at:
                raise rc.CheckError(f"klt {command} was interrupted")
            if not graph:
                netlist = Path(args[args.index("-o") + 1])
                netlist.write_bytes((self.COMMITTED / rc.PEX).read_bytes())
            report = (self.COMMITTED / f"{rc.TOP}.{command}.json").read_bytes()
            Path(stdout).write_bytes(report)
            return json.loads(report)
        elif command == "lvs":
            request = json.loads(Path(args[1]).read_text())
            planted = "planted" in Path(request["layout"]["file"]).name
            name = (
                "control-planted-lvs-mismatch.lvs.json"
                if planted
                else f"{rc.TOP}.lvs.json"
            )
        self.calls.append(command)
        if command == self.fail_at:
            raise rc.CheckError(f"klt {command} was interrupted")
        if command == "version":
            return dict(self.record["klt"], git_commit=self.klt_commit)
        if command == "cell-hash":
            return {"cell_hash": self.record["gds"]["cell_hash"]}
        if command == "pdk":
            return {"version": self.record["pdk"]["open_pdks"], "root": "/no/pdk/here"}
        if curated_side:
            report = json.loads((self.COMMITTED / name).read_text())["reports"]["curated"]
            Path(output).write_text(json.dumps(report))
            return report
        Path(output).write_bytes((self.COMMITTED / name).read_bytes())
        return json.loads(Path(output).read_text())

    def run_checks(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = rc.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    def files(self, directory):
        return {p.name: p.read_bytes() for p in sorted(Path(directory).iterdir())}

    def assert_record_untouched(self):
        self.assertEqual(self.files(self.reports), self.files(self.COMMITTED))

    def test_a_rerun_is_compared_with_the_record_and_writes_nothing_into_it(self):
        status, out, _ = self.run_checks()
        self.assertEqual(status, 0)
        self.assertIn("this run agrees with it", out)
        self.assertIn("drc-native", self.calls)
        self.assert_record_untouched()

    def test_a_run_without_the_native_deck_leaves_the_complete_record(self):
        status, out, _ = self.run_checks("--skip-native-deck")
        self.assertEqual(status, 0)
        self.assertIn("not rerun and not compared", out)
        self.assertNotIn("drc-native", self.calls)
        self.assert_record_untouched()
        self.assertEqual(
            rc.read_record(self.reports)["results"]["drc_native"]["status"],
            "clean_outside_density_rules",
        )

    def test_build_and_check_compare_the_gds_in_both_modes(self):
        for flags, message in (
            (["--build"], "wrote "),
            ([], "rebuild is byte-identical"),
        ):
            with self.subTest(flags=flags):
                status, out, err = self.run_checks("--skip-native-deck", *flags)
                self.assertEqual(status, 0, err)
                self.assertIn(message, out)
                self.assertIn("this run agrees with it", out)
                self.assert_record_untouched()

        recorded = rc.read_record(self.reports)
        recorded["gds"]["sha256"] = "0" * 64
        rc.write_json(self.reports / rc.IDENTITY, recorded)
        status, _, err = self.run_checks("--build", "--skip-native-deck")
        self.assertEqual(status, 1)
        self.assertIn("gds.sha256: record", err)

    def test_an_interrupted_run_leaves_the_record_and_publishes_nothing(self):
        for step in (
            "drc",
            "drc-native",
            "lvs",
            "erc",
            "extract",
            "resistance-graph",
            "ngspice",
            "cell-hash",
        ):
            with self.subTest(step=step):
                self.fail_at = step
                status, _, err = self.run_checks()
                self.assertEqual(status, 1)
                self.assertIn("was interrupted", err)
                self.assert_record_untouched()
                target = self.scratch / "new"
                status, _, _ = self.run_checks("--record", str(target))
                self.assertEqual(status, 1)
                self.assertEqual(
                    sorted(p.name for p in self.scratch.iterdir()), ["reports"]
                )

    def test_a_run_that_differs_from_the_record_fails_and_leaves_it(self):
        self.klt_commit = "0" * 40
        status, _, err = self.run_checks()
        self.assertEqual(status, 1)
        self.assertIn("klt.git_commit: record", err)
        self.assertIn(f"{rc.record_label(self.reports)} was left as it is", err)
        self.assert_record_untouched()

    def test_a_record_is_published_whole_into_a_new_directory(self):
        target = self.scratch / "new"
        status, out, _ = self.run_checks("--record", str(target))
        self.assertEqual(status, 0)
        self.assertIn(f"published as {rc.record_label(target)}", out)
        record = rc.read_record(target)
        self.assertEqual(
            sorted(p.name for p in target.iterdir()),
            sorted([*record["reports"], rc.IDENTITY]),
        )
        self.assertEqual(
            {name: sha256(target / name) for name in record["reports"]},
            record["reports"],
        )
        self.assertEqual(
            rc.comparable(record, True),
            rc.comparable(self.record, True),
        )
        self.assert_record_untouched()

    def test_published_checks_verify_external_reports_from_the_checkout(self):
        target = self.scratch / "archive" / "reader's copy"
        status, _, err = self.run_checks("--skip-native-deck", "--record", str(target))
        self.assertEqual(status, 0, err)
        commands = rc.read_record(target)["rerun"]
        # klt erc is not among them: its --check takes no input path, so a
        # report outside the repository cannot name its layout.
        for kind in ("lvs", "drc", "extract"):
            with self.subTest(kind=kind), contextlib.chdir(rc.REPO_ROOT):
                exe, *args = shlex.split(commands[f"{kind}_check"])
                self.assertEqual((exe, args[0]), ("klt", kind))
                report = Path(args[args.index("--check") + 1]).resolve()
                self.assertEqual(report, target / f"{rc.TOP}.{kind}.json")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    status = klt_main([*args, "--format", "json"])
                self.assertEqual(status, 0, output.getvalue())
                self.assertEqual(json.loads(output.getvalue())["status"], "match")

    def test_a_record_without_the_native_deck_holds_no_native_report(self):
        target = self.scratch / "new"
        status, _, _ = self.run_checks("--record", str(target), "--skip-native-deck")
        self.assertEqual(status, 0)
        record = rc.read_record(target)
        self.assertEqual(
            record["results"]["drc_native"],
            {"status": "not_run", "reason": "caller selected --skip-native-deck"},
        )
        self.assertNotIn("pierce_osc_v3.drc-native.json", record["reports"])
        self.assertFalse((target / "pierce_osc_v3.drc-native.json").exists())
        # The reported defect: that record beside the earlier run's native report.
        shutil.copy(self.COMMITTED / "pierce_osc_v3.drc-native.json", target)
        with self.assertRaisesRegex(rc.CheckError, "but its identity record lists"):
            rc.read_record(target)

    def test_a_record_names_the_one_it_supersedes_and_leaves_it(self):
        earlier = self.scratch / "earlier"
        shutil.copytree(ORIGINAL, earlier)
        before = self.files(earlier)
        target = self.scratch / "new"
        status, _, err = self.run_checks(
            "--record", str(target), "--supersedes", str(earlier), "--reason", "the GDS changed"
        )
        self.assertEqual(status, 0, err)
        record = rc.read_record(target)
        self.assertEqual(
            record["supersedes"],
            {
                "record": rc.record_label(earlier),
                "identity_sha256": sha256(earlier / rc.IDENTITY),
                "gds_sha256": "864c557cab4aef3f4c2c2e3471b08882434736125e0408326948b8981b5fbe19",
                "netlist_sha256": sha256(build.NETLIST),
                "reason": "the GDS changed",
            },
        )
        self.assertEqual(self.files(earlier), before)
        self.assertEqual(rc.comparable(record, True), rc.comparable(self.record, True))
        # A record that supersedes nothing says nothing.
        status, _, _ = self.run_checks("--record", str(self.scratch / "plain"))
        self.assertEqual(status, 0)
        self.assertNotIn("supersedes", rc.read_record(self.scratch / "plain"))

    def test_superseding_needs_a_record_a_reason_and_an_intact_earlier_record(self):
        for flags in (
            ["--supersedes", str(SUPERSEDED)],
            ["--reason", "why"],
            ["--supersedes", str(SUPERSEDED), "--reason", "why"],  # without --record
        ):
            with self.subTest(flags=flags), self.assertRaises(SystemExit) as raised:
                self.run_checks(*flags)
            self.assertEqual(raised.exception.code, 2)
        self.assertEqual(self.calls, [])
        earlier = self.scratch / "earlier"
        shutil.copytree(SUPERSEDED, earlier)
        (earlier / "pierce_osc_v3.lvs.json").unlink()
        status, _, err = self.run_checks(
            "--record", str(self.scratch / "new"), "--supersedes", str(earlier), "--reason", "why"
        )
        self.assertEqual(status, 1)
        self.assertIn("but its identity record lists", err)
        self.assertFalse((self.scratch / "new").exists())

    def test_a_run_without_the_observation_says_so_and_holds_no_ngspice_file(self):
        status, out, err = self.run_checks("--skip-observation")
        self.assertEqual(status, 0, err)
        self.assertIn("its ngspice observation was not rerun and not compared", out)
        self.assertNotIn("ngspice", self.calls)
        self.assert_record_untouched()
        target = self.scratch / "new"
        status, _, err = self.run_checks("--record", str(target), "--skip-observation")
        self.assertEqual(status, 0, err)
        record = rc.read_record(target)
        self.assertEqual(
            record["results"]["pex_observation"],
            {"status": "not_run", "reason": "caller selected --skip-observation"},
        )
        self.assertEqual([name for name in record["reports"] if name.startswith("pex-")], [])
        self.assertNotIn("observation", record["rerun"])
        self.assertEqual(rc.check_revision(target), [])

    def test_a_failing_row_is_recorded_as_failed_and_the_run_goes_on(self):
        measure = rc.run_measure

        def over_the_limit(gds, selection, output):
            report = measure(gds, selection, output)
            if report["kind"] == "dut":
                report["area"]["verdict"] = "fail"
                report["area_eff"]["verdict"] = "fail"
            return report

        target = self.scratch / "new"
        with mock.patch.object(rc, "run_measure", over_the_limit):
            status, out, err = self.run_checks("--record", str(target))
        self.assertEqual(status, 0, err)
        self.assertIn("mm² fail", out)
        area = rc.read_record(target)["results"]["area"]
        self.assertEqual((area["AREA"]["verdict"], area["AREA-EFF"]["verdict"]), ("fail", "fail"))
        self.assertEqual((area["AREA"]["limit_mm2"], area["AREA-EFF"]["min_pct"]), (0.03, 40))

    def test_an_area_control_that_does_not_fail_its_row_stops_the_run(self):
        measure = rc.run_measure

        def lenient(gds, selection, output):
            report = measure(gds, selection, output)
            if report["kind"] == "control":
                report["area"]["verdict"] = "pass"
            return report

        with mock.patch.object(rc, "run_measure", lenient):
            status, _, err = self.run_checks("--record", str(self.scratch / "new"))
        self.assertEqual(status, 1)
        self.assertIn("area control oversize", err)
        self.assertFalse((self.scratch / "new").exists())

    def test_an_erc_control_that_is_not_reported_stops_the_run(self):
        klt = self.klt

        def blind(*args, **kwargs):
            report = klt(*args, **kwargs)
            if args[0] == "erc" and Path(args[1]).name in self.CONTROL_ERC:
                report = json.loads((self.COMMITTED / rc.ERC_REPORT).read_text())
            return report

        with mock.patch.object(rc, "klt", blind):
            status, _, err = self.run_checks("--record", str(self.scratch / "new"))
        self.assertEqual(status, 1)
        self.assertIn("the planted supply short was not reported", err)
        self.assertFalse((self.scratch / "new").exists())

        def clean(*args, **kwargs):
            report = klt(*args, **kwargs)
            if args[0] == "erc" and Path(args[1]).name not in self.CONTROL_ERC:
                report["erc_status"] = "clean_partial"
            return report

        self.calls.clear()
        with mock.patch.object(rc, "klt", clean):
            status, _, err = self.run_checks("--record", str(self.scratch / "new"))
        self.assertEqual(status, 1)
        self.assertIn("ERC erc_status: clean_partial, expected clean", err)
        self.assertEqual(self.calls.count("erc"), 1)
        self.assertEqual(self.calls[self.calls.index("erc") + 1 :], [])
        self.assertFalse((self.scratch / "new").exists())

    def test_a_neighbour_control_that_reports_nothing_inside_stops_the_run(self):
        klt = self.klt

        def blind(*args, **kwargs):
            report = klt(*args, **kwargs)
            if args[0] == "drc" and "inside_boundary" in Path(args[1]).name:
                report = json.loads(
                    (self.COMMITTED / "control-neighbour-at-boundary.drc.json").read_text()
                )
            return report

        with mock.patch.object(rc, "klt", blind):
            status, _, err = self.run_checks("--record", str(self.scratch / "new"))
        self.assertEqual(status, 1)
        self.assertIn("a neighbour inside the boundary", err)

    def test_an_extraction_of_other_bytes_or_another_form_stops_the_run(self):
        klt = self.klt

        def edited(edit):
            def fake(*args, **kwargs):
                report = klt(*args, **kwargs)
                if args[0] == "extract":
                    edit(report, Path(args[args.index("-o") + 1]))
                return report

            return fake

        def other_gds(report, netlist):
            report["provenance"]["input"]["content_hash"] = "sha256:" + "0" * 64

        def model_card(report, netlist):
            text = netlist.read_text().replace("X$1 ", "M$1 ", 1)
            netlist.write_text(text)
            report["netlist_sha256"] = hashlib.sha256(text.encode()).hexdigest()

        def pin_order(report, netlist):
            text = netlist.read_text().replace(
                "VDD VSS XIN XOUT EN CLKOUT", "VSS VDD XIN XOUT EN CLKOUT"
            )
            netlist.write_text(text)
            report["netlist_sha256"] = hashlib.sha256(text.encode()).hexdigest()

        def soft_tie(report, netlist):
            report["parasitics"]["substrate_dc_tie"]["mode"] = "soft"

        def stale_netlist(report, netlist):
            netlist.write_text(netlist.read_text() + "* edited\n")

        for edit, message in (
            (other_gds, "does not name the committed GDS"),
            (model_card, "device cards"),
            (pin_order, "extracted subcircuit line"),
            (soft_tie, "substrate tie"),
            (stale_netlist, "does not name the netlist beside it"),
        ):
            with self.subTest(edit=edit.__name__):
                with mock.patch.object(rc, "klt", edited(edit)):
                    status, _, err = self.run_checks("--record", str(self.scratch / "new"))
                self.assertEqual(status, 1)
                self.assertIn(message, err)
                self.assertFalse((self.scratch / "new").exists())

    def test_a_record_is_never_written_over(self):
        empty = self.scratch / "empty"
        empty.mkdir()
        for target in (self.reports, empty):
            with self.subTest(target=target.name):
                status, _, err = self.run_checks("--record", str(target))
                self.assertEqual(status, 2)
                self.assertIn("never written over", err)
                self.assertEqual(self.calls, [])
        self.assert_record_untouched()
        self.assertEqual(list(empty.iterdir()), [])

    def test_nested_publication_leaves_the_prior_record_readable(self):
        alias = self.scratch / "alias"
        alias.symlink_to(self.reports, target_is_directory=True)
        for target in (self.reports / "next", alias / "missing" / "next"):
            with self.subTest(target=target):
                status, _, err = self.run_checks(
                    "--skip-native-deck", "--record", str(target)
                )
                self.assertEqual(status, 2, err)
                self.assertIn("inside", err)
                self.assertEqual(self.calls, [])
        status, _, err = self.run_checks("--skip-native-deck")
        self.assertEqual(status, 0, err)
        self.assert_record_untouched()

        sibling = self.scratch / "archive" / "next"
        status, _, err = self.run_checks("--skip-native-deck", "--record", str(sibling))
        self.assertEqual(status, 0, err)
        record = rc.read_record(sibling)
        status, _, _ = self.run_checks("--record", str(sibling / "later"))
        self.assertEqual(status, 2)
        self.assertEqual(rc.read_record(sibling), record)

    def test_concurrent_publication_at_a_missing_parent_preserves_that_record(self):
        parent = self.scratch / "archive"
        rename = Path.rename

        def publish_parent_first(staged, destination):
            rename(self.reports, parent)
            return rename(staged, destination)

        with (
            mock.patch.object(Path, "rename", publish_parent_first),
            self.assertRaisesRegex(rc.CheckError, "cannot publish"),
        ):
            rc.publish(self.COMMITTED, parent / "subdir" / "next")
        self.assertEqual(rc.read_record(parent), self.record)

    def test_reports_of_two_runs_are_not_read_as_one_record(self):
        native = self.reports / "pierce_osc_v3.drc-native.json"
        kept = native.read_bytes()
        native.write_bytes(kept.replace(b"2026", b"2027", 1))
        with self.assertRaisesRegex(rc.CheckError, "drc-native.json.*SHA-256"):
            rc.read_record(self.reports)
        status, _, err = self.run_checks("--skip-native-deck")
        self.assertEqual(status, 1)
        self.assertIn("SHA-256", err)
        self.assertEqual(self.calls, ["pin"])
        native.unlink()
        with self.assertRaisesRegex(rc.CheckError, "but its identity record lists"):
            rc.read_record(self.reports)
        native.write_bytes(kept)
        self.assert_record_untouched()


if __name__ == "__main__":
    unittest.main()
