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
import layout_compose as lc
import netlist_devices as nd
import run_checks as rc
from klayout import db
from klayout_tools.cli import main as klt_main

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

    def test_the_committed_reports_are_one_runs_complete_set(self):
        record = rc.read_record(LAYOUT / "reports")
        self.assertEqual(record, self.record)
        self.assertEqual(
            sorted(record["reports"]),
            [
                "control-planted-drc-violation.drc.json",
                "control-planted-lvs-mismatch.lvs.json",
                "pierce_osc_v3.drc-native.json",
                "pierce_osc_v3.drc.json",
                "pierce_osc_v3.lvs.json",
            ],
        )
        self.assertEqual(
            record["results"]["drc_native"]["status"], "clean_outside_density_rules"
        )


class Runner(unittest.TestCase):
    """A run never writes into a record, and a record is published whole or not at all.

    The steps run for real except the three that need the PDK or the ``klt``
    executable: the pin check, the build and ``klt`` itself, which answers
    here with the committed reports. A scratch copy of the committed record
    lets the tests detect writes without touching the checkout."""

    COMMITTED = LAYOUT / "reports"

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
        ):
            patcher = mock.patch.object(rc, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def build(self, rebuild):
        self.calls.append("build")
        gds = self.record["gds"]
        if rebuild:
            return f"wrote {gds['path']}: sha256 {gds['sha256']}, 216.42 x 121.72 µm, 56 tap strips"
        return f"{gds['path']}: rebuild is byte-identical (sha256 {gds['sha256']})"

    def klt(self, *args, output=None, ok=(0,)):
        command = args[0]
        if command == "drc":
            planted = "planted" in Path(args[1]).name
            native = "--engine" in args
            command = "drc-native" if native else "drc"
            name = (
                "control-planted-drc-violation.drc.json"
                if planted
                else f"{rc.TOP}.{command}.json"
            )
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
            return {"version": self.record["pdk"]["open_pdks"]}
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
        for step in ("drc", "drc-native", "lvs", "cell-hash"):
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
        for kind in ("lvs", "drc"):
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
