"""The committed xschem export must be the committed reference netlist.

Run from the repository root:

    python3 -m unittest discover -s design/xschem -t design/xschem -p "test_compare_netlist.py" -v

These tests need neither xschem nor the PDK: they compare the two committed
files, exercise the comparator on the two planted controls, and keep the
committed comparison reports current.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path

import compare_netlist as cn

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
REFERENCE = ROOT / "design" / "netlist" / "pierce_osc_v3.spice"
EXPORT = HERE / "pierce_osc_v3.spice"
CONTROLS = HERE / "controls"
REPORTS = HERE / "comparison"
EXPECTED_MODELS = {
    "nfet_03v3": 14,
    "pfet_03v3": 13,
    "ppolyf_u_1k": 6,
    "cap_mim_2f0_m4m5_noshield": 7,
}


def setUpModule():
    """The comparator echoes the paths it is given; report them from the
    repository root so the committed reports carry no checkout path."""
    os.chdir(ROOT)


def run(reference: Path, export: Path) -> tuple[int, str]:
    stdout = io.StringIO()
    args = [os.path.relpath(path, ROOT) for path in (reference, export)]
    with redirect_stdout(stdout):
        code = cn.main(args)
    return code, stdout.getvalue()


def mismatch_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("MISMATCH")]


class Comparator(unittest.TestCase):
    def test_spice_values_compare_numerically(self):
        self.assertEqual(cn.spice_value("4u"), Decimal("4e-6"))
        self.assertEqual(cn.spice_value("4.0u"), cn.spice_value("4e-6"))
        self.assertEqual(cn.spice_value("1000u"), cn.spice_value("1m"))
        self.assertEqual(cn.spice_value("1meg"), 1_000_000)
        self.assertEqual(cn.spice_value("1mil"), cn.spice_value("25.4u"))
        self.assertEqual(cn.spice_value("2"), 2)
        self.assertEqual(cn.spice_value("'foo'"), "foo")

    def test_significant_digits_survive_suffix_conversion_and_reporting(self):
        width = "2.00000000000000000000000000001"
        value = cn.spice_value(width + "u")
        self.assertEqual(value, Decimal(width + "e-6"))
        self.assertEqual(cn.format_value(value), width + "u")

    def test_m_defaults_to_one(self):
        self.assertEqual(cn.spice_value("1"), 1)
        explicit = cn.parse_device("M1 d g s b nfet w=1u l=1u m=1", 1)
        implicit = cn.parse_device("M1 d g s b nfet w=1u l=1u", 1)
        self.assertEqual(explicit.params, implicit.params)

    def test_parameter_names_are_case_insensitive(self):
        base = cn.parse_device("M1 enb EN VSS VSS nfet w=1u l=1u", 1)
        same = cn.parse_device("M1 enb EN VSS VSS nfet W=1u L=1u", 1)
        self.assertEqual(base.params, same.params)

    def test_node_names_are_compared_case_sensitively(self):
        card = ".subckt s\nM1 d {} VSS VSS nfet w=1u l=1u\n.ends s\n"
        reference = cn.parse_netlist(card.format("EN"), "reference")
        self.assertEqual(cn.compare(reference, cn.parse_netlist(card.format("EN"), "export")), [])
        folded = cn.compare(reference, cn.parse_netlist(card.format("en"), "export"))
        self.assertEqual([(f.section, f.text) for f in folded], [("M1", "terminal 2: reference EN, export en")])

    def test_continuations_and_inline_comments(self):
        card = "X1 a b r\n+ w=1u l=2u $ comment\n"
        sub = cn.parse_netlist(f".subckt s\n{card}.ends s\n", "x")
        self.assertEqual(sub.devices["X1"].params, {"w": Decimal("1e-6"), "l": Decimal("2e-6"), "m": 1})

    def test_positional_token_after_an_assignment_is_refused(self):
        well_formed = cn.parse_device("M1 d g s b nfet w=1u l=1u", 7)
        self.assertEqual((well_formed.nodes, well_formed.model), (["d", "g", "s", "b"], "nfet"))
        for card, stray in (
            ("M1 d g s b w=1u l=1u nfet", "nfet"),
            ("M1 d g w=1u s b nfet l=1u", "s"),
            ("X1 a b r_length=1u r_width=1u res", "res"),
            ("X1 a r_length=1u b res r_width=1u", "b"),
        ):
            with self.subTest(card):
                with self.assertRaises(cn.NetlistError) as raised:
                    cn.parse_device(card, 7)
                message = str(raised.exception)
                self.assertIn("line 7", message)
                self.assertIn(repr(card.split()[0]), message)
                self.assertIn(repr(stray), message)


class Agreement(unittest.TestCase):
    def test_equivalent_and_changed_resistor_width(self):
        original = EXPORT.read_text()
        card = "XRS ns VSS VSS ppolyf_u_1k r_length=12u r_width="
        self.assertIn(card + "2u", original)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "export.spice"
            path.write_text(original.replace(card + "2u", card + "2000n"))
            code, report = run(REFERENCE, path)
            self.assertEqual(code, 0, report)
            self.assertIn("result: MATCH (40/40 devices equal)", report)

            path.write_text(original.replace(card + "2u", card + "2001n"))
            code, report = run(REFERENCE, path)
            self.assertEqual(code, 1, report)
            self.assertIn("r_width: reference 2u, export 2.001u", report)

    def test_extra_ends_is_a_parse_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "extra_ends.spice"
            path.write_text(EXPORT.read_text() + ".ends\n")
            errors = io.StringIO()
            with redirect_stderr(errors):
                code, report = run(REFERENCE, path)
            self.assertEqual(code, 2)
            self.assertIn(".ends", errors.getvalue())
            self.assertEqual(report, "")

    def test_model_name_after_the_assignments_is_a_parse_error(self):
        """One export card at a time gets its model or subcircuit name moved
        behind its parameters. ngspice rejects each of them, so none is a
        circuit that agrees with the reference."""
        original = EXPORT.read_text()
        cards = (
            ("MENP enb EN VDD VDD", "pfet_03v3", "w=4u l=0.5u m=1"),
            ("XRS ns VSS VSS", "ppolyf_u_1k", "r_length=12u r_width=2u m=1"),
            ("XCD gd VSS", "cap_mim_2f0_m4m5_noshield", "c_length=16u c_width=16u m=1"),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "misplaced_model.spice"
            for nodes, model, assignments in cards:
                with self.subTest(nodes):
                    card = f"{nodes} {model} {assignments}\n"
                    self.assertEqual(original.count(card), 1)
                    path.write_text(original.replace(card, f"{nodes} {assignments} {model}\n"))
                    errors = io.StringIO()
                    with redirect_stderr(errors):
                        code, report = run(REFERENCE, path)
                    self.assertEqual(code, 2)
                    self.assertIn(path.name, errors.getvalue())
                    self.assertIn(repr(nodes.split()[0]), errors.getvalue())
                    self.assertIn(repr(model), errors.getvalue())
                    self.assertEqual(report, "")

    def test_export_equals_reference(self):
        code, text = run(REFERENCE, EXPORT)
        self.assertEqual(code, 0, text)
        self.assertIn("result: MATCH (40/40 devices equal)", text)

    def test_reference_counts(self):
        counts = cn.counts(cn.parse_netlist(REFERENCE.read_text(), "reference"))
        self.assertEqual(counts, EXPECTED_MODELS)

    def test_export_counts(self):
        counts = cn.counts(cn.parse_netlist(EXPORT.read_text(), "export"))
        self.assertEqual(counts, EXPECTED_MODELS)

    def test_pin_order(self):
        export = cn.parse_netlist(EXPORT.read_text(), "export")
        self.assertEqual(export.name, "pierce_osc_v3")
        self.assertEqual(export.pins, ["VDD", "VSS", "XIN", "XOUT", "EN", "CLKOUT"])


class PlantedDifferences(unittest.TestCase):
    """Each control is the committed export with one edit; each must fail on its own."""

    def control(self, name: str) -> Path:
        return CONTROLS / name

    def test_changed_dimension_is_reported(self):
        code, text = run(REFERENCE, self.control("pierce_osc_v3_changed_dimension.spice"))
        self.assertEqual(code, 1, text)
        self.assertIn("MISMATCH MGAINN", text)
        self.assertIn("w: reference 96u, export 90u", text)
        self.assertEqual(len(mismatch_lines(text)), 1)

    def test_swapped_connection_is_reported(self):
        code, text = run(REFERENCE, self.control("pierce_osc_v3_swapped_connection.spice"))
        self.assertEqual(code, 1, text)
        self.assertIn("MISMATCH MSENSN", text)
        self.assertIn("terminal 1: reference sense, export sn; terminal 2: reference sn, export sense", text)
        self.assertEqual(len(mismatch_lines(text)), 1)

    def test_controls_differ_from_the_export_in_one_card_each(self):
        export = EXPORT.read_text().splitlines()
        for name in ("pierce_osc_v3_changed_dimension.spice", "pierce_osc_v3_swapped_connection.spice"):
            lines = self.control(name).read_text().splitlines()
            self.assertEqual(len(lines), len(export), name)
            self.assertEqual(sum(a != b for a, b in zip(export, lines)), 1, name)

    def test_repinned_subcircuit_is_reported(self):
        text = EXPORT.read_text().replace(
            ".subckt pierce_osc_v3 VDD VSS XIN XOUT EN CLKOUT", ".subckt pierce_osc_v3 VDD VSS XOUT XIN EN CLKOUT"
        )
        export = cn.parse_netlist(text, "export")
        findings = cn.compare(cn.parse_netlist(REFERENCE.read_text(), "reference"), export)
        self.assertEqual([f.section for f in findings], ["pins"])

    def test_missing_and_extra_instances_are_reported(self):
        reference = cn.parse_netlist(REFERENCE.read_text(), "reference")
        text = EXPORT.read_text().replace("MSRESET sense EN VDD VDD pfet_03v3", "MRESETX sense EN VDD VDD pfet_03v3")
        export = cn.parse_netlist(text, "export")
        findings = cn.compare(reference, export)
        self.assertEqual(sorted(f.text for f in findings), [
            "MRESETX is in the export and not in the reference",
            "MSRESET is in the reference and missing from the export",
        ])

    def test_changed_model_is_reported(self):
        text = EXPORT.read_text().replace("XCA XIN gd cap_mim_2f0_m4m5_noshield", "XCA XIN gd cap_mim_2f0fF")
        export = cn.parse_netlist(text, "export")
        findings = cn.compare(cn.parse_netlist(REFERENCE.read_text(), "reference"), export)
        self.assertEqual([f.text for f in findings], ["model: reference cap_mim_2f0_m4m5_noshield, export cap_mim_2f0fF"])


class CommittedReports(unittest.TestCase):
    """The committed reports are what the comparator prints today."""

    def report(self, export: Path) -> str:
        return run(REFERENCE, export)[1]

    def test_export_report_is_current(self):
        committed = (REPORTS / "export_vs_reference.txt").read_text()
        self.assertEqual(committed, self.report(EXPORT))

    def test_control_reports_are_current(self):
        for name, report in (
            ("pierce_osc_v3_changed_dimension.spice", "changed_dimension_vs_reference.txt"),
            ("pierce_osc_v3_swapped_connection.spice", "swapped_connection_vs_reference.txt"),
        ):
            with self.subTest(report):
                self.assertEqual((REPORTS / report).read_text(), self.report(CONTROLS / name))


if __name__ == "__main__":
    unittest.main()
