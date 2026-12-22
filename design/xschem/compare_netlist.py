#!/usr/bin/env python3
"""Compare two SPICE subcircuit netlists device for device.

The reference netlist is the design of record; this tool answers whether a
second netlist, typically the headless ``klt netlist`` export of the xschem
schematic, is the same circuit: the same ``.subckt`` name and pin order, the
same instances, and for every instance the same model, the same nodes in the
same terminal order and the same dimensions.

What counts as the same, and why:

* Instance, node and model names are compared as written, so ``enb`` and
  ``EN`` are different names here. That is the check's own rule, not a
  claim about the simulator: the reference is the netlist of record and
  the export has to reproduce it as written, so a name that differs in
  letter case only is reported as a difference to be looked at.
* Instance parameter names are compared case-insensitively (``l=`` and
  ``L=`` are one parameter in every SPICE dialect) and their values
  numerically, with the SPICE scale suffixes (``u``, ``meg``, ``m``, ...)
  resolved, so ``4u`` equals ``4.0e-6``. A value that is not a number is
  compared as lower-case text.
* ``m`` defaults to 1 where it is absent, as it does in the simulator, so an
  explicit ``m=1`` equals a card that omits it.
* Device order inside the subcircuit is ignored; it has no meaning.
* A device card is read as ``name node... model name=value...``, the form of
  the ``M`` and ``X`` cards compared here. A node or a model name after the
  first assignment is a parse error, not a device: ngspice rejects the card,
  so the file holds no circuit that could agree.

The comparison is positional and symmetric-device-agnostic on purpose: a
resistor's two terminals swapped is reported, not excused, because the
terminal order is part of what the reference fixes.

Usage:

    python3 compare_netlist.py REFERENCE EXPORT [--report FILE]

Exit 0 when the netlists agree, 1 on any mismatch, 2 on a usage or parse
error. Stdlib only, so CI can run it without xschem or the PDK.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, DecimalException, Inexact

_SCALE = {
    "t": Decimal("1e12"),
    "g": Decimal("1e9"),
    "meg": Decimal("1e6"),
    "k": Decimal("1e3"),
    "": Decimal(1),
    "m": Decimal("1e-3"),
    "u": Decimal("1e-6"),
    "n": Decimal("1e-9"),
    "p": Decimal("1e-12"),
    "f": Decimal("1e-15"),
    "a": Decimal("1e-18"),
    "mil": Decimal("25.4e-6"),
}
_ENGINEERING_SUFFIX = {scale.adjusted(): suffix for suffix, scale in _SCALE.items() if suffix != "mil"}
_NUMBER = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([a-zA-Z]*)$")


class NetlistError(ValueError):
    """A file that is not one plain SPICE subcircuit."""


@dataclass
class Device:
    name: str
    model: str
    nodes: list[str]
    params: dict[str, object]
    line: int


@dataclass
class Subcircuit:
    name: str
    pins: list[str]
    devices: dict[str, Device]


@dataclass
class Finding:
    section: str
    text: str


def spice_value(text: str) -> object:
    """``'4u'`` -> 4e-06, ``'1e-6'`` -> 1e-06, ``'foo'`` -> ``'foo'``."""
    text = text.strip().strip("'\"")
    match = _NUMBER.match(text)
    if not match:
        return text.lower()
    mantissa, suffix = match.groups()
    scale = _SCALE.get(suffix.lower())
    if scale is None:
        return text.lower()
    try:
        number = Decimal(mantissa)
        # The product needs at most the sum of the two coefficient lengths.
        precision = len(number.as_tuple().digits) + len(scale.as_tuple().digits)
        context = Context(prec=precision, Emin=MIN_EMIN, Emax=MAX_EMAX)
        context.traps[Inexact] = True
        return context.multiply(number, scale).normalize(context)
    except DecimalException as exc:
        raise NetlistError(f"numeric parameter out of range: {text}") from exc


def format_value(value: object) -> str:
    """``4e-06`` -> ``4u``, ``1e-03`` -> ``1m``, ``10.0`` -> ``10``."""
    if not isinstance(value, Decimal):
        return str(value)
    if value == 0:
        return "0"
    power = (value.adjusted() // 3) * 3
    if power not in _ENGINEERING_SUFFIX:
        return str(value)
    sign, digits, exponent = value.as_tuple()
    scaled = Decimal((sign, digits, exponent - power))
    return f"{scaled:f}{_ENGINEERING_SUFFIX[power]}"


def tokenize(text: str) -> list[str]:
    """Split on whitespace, keeping quoted runs (``'int(...) * W'``) intact."""
    tokens: list[str] = []
    current: list[str] = []
    quote: str | None = None
    for char in text:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
            current.append(char)
        elif char.isspace():
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(char)
    if quote:
        raise NetlistError(f"unterminated quote in {text!r}")
    if current:
        tokens.append("".join(current))
    return tokens


def logical_lines(text: str):
    """Yield ``(line_number, text)`` with ``+`` continuations folded in and
    blank lines, full-line ``*`` comments and inline ``$``/``;`` comments
    dropped."""
    number = 0
    pending: tuple[int, str] | None = None
    for raw in text.splitlines():
        number += 1
        stripped = raw.split("$", 1)[0].split(";", 1)[0].strip()
        if not stripped or stripped.startswith("*"):
            continue
        if stripped.startswith("+"):
            if pending is None:
                raise NetlistError(f"line {number}: continuation without a card")
            pending = (pending[0], pending[1] + " " + stripped[1:])
            continue
        if pending is not None:
            yield pending
        pending = (number, stripped)
    if pending is not None:
        yield pending


def parse_device(text: str, number: int) -> Device:
    """Read one ``name node... model name=value...`` card.

    The nodes and the model or subcircuit name come first and the assignments
    last, the order an ``M`` or ``X`` card has in the simulator. A positional
    token after an assignment is refused, not moved back into place: ngspice
    rejects such a card, so it describes no device to compare.
    """
    tokens = tokenize(text)
    name, rest = tokens[0], tokens[1:]
    nodes: list[str] = []
    params: dict[str, object] = {}
    model: str | None = None
    assignment: str | None = None
    for token in rest:
        if "=" in token:
            key, value = token.split("=", 1)
            params[key.lower()] = spice_value(value)
            assignment = token
        elif assignment is not None:
            raise NetlistError(
                f"line {number}: {name!r} has {token!r} after the assignment {assignment!r}; "
                "the nodes and the model or subcircuit name must come before the assignments"
            )
        else:
            if model is not None:
                nodes.append(model)
            model = token
    if model is None:
        raise NetlistError(f"line {number}: {name!r} has no model or subcircuit name")
    params.setdefault("m", Decimal(1))
    return Device(name, model, nodes, params, number)


def parse_netlist(text: str, label: str) -> Subcircuit:
    sub: Subcircuit | None = None
    ended = False
    for number, line in logical_lines(text):
        if line.startswith("."):
            parts = tokenize(line)
            keyword = parts[0].lower()
            if keyword == ".subckt":
                if sub is not None:
                    raise NetlistError(f"{label} line {number}: nested .subckt")
                if len(parts) < 2:
                    raise NetlistError(f"{label} line {number}: .subckt without a name")
                sub = Subcircuit(parts[1], parts[2:], {})
            elif keyword == ".ends":
                if sub is None or ended:
                    raise NetlistError(f"{label} line {number}: .ends without an open .subckt")
                ended = True
            else:
                raise NetlistError(f"{label} line {number}: {keyword} is not allowed in a subcircuit block")
            continue
        if sub is None or ended:
            raise NetlistError(f"{label} line {number}: device outside .subckt/.ends")
        try:
            device = parse_device(line, number)
        except NetlistError as exc:
            # Two files are read; say which one holds the unusable card.
            raise NetlistError(f"{label} {exc}") from exc
        if device.name in sub.devices:
            raise NetlistError(f"{label} line {number}: duplicate instance {device.name}")
        sub.devices[device.name] = device
    if sub is None or not ended:
        raise NetlistError(f"{label}: no complete .subckt/.ends block")
    return sub


def describe(device: Device) -> str:
    order = ("w", "l", "r_length", "r_width", "c_length", "c_width", "m")
    keys = sorted(device.params, key=lambda k: (order.index(k) if k in order else len(order), k))
    params = " ".join(f"{key}={format_value(device.params[key])}" for key in keys)
    return f"{device.name} {device.model} {' '.join(device.nodes)} {params}".rstrip()


def compare(reference: Subcircuit, export: Subcircuit) -> list[Finding]:
    """Every difference between ``export`` and ``reference``; empty is agreement."""
    findings: list[Finding] = []
    if export.name != reference.name:
        findings.append(Finding("subcircuit", f"name: reference {reference.name}, export {export.name}"))
    if export.pins != reference.pins:
        findings.append(
            Finding("pins", f"pin order: reference {' '.join(reference.pins)}, export {' '.join(export.pins)}")
        )
    for name in sorted(reference.devices.keys() - export.devices.keys()):
        findings.append(Finding("instances", f"{name} is in the reference and missing from the export"))
    for name in sorted(export.devices.keys() - reference.devices.keys()):
        findings.append(Finding("instances", f"{name} is in the export and not in the reference"))
    for name in reference.devices:
        if name not in export.devices:
            continue
        ref, exp = reference.devices[name], export.devices[name]
        if ref.model != exp.model:
            findings.append(Finding(name, f"model: reference {ref.model}, export {exp.model}"))
        if ref.nodes != exp.nodes:
            pairs = [
                f"terminal {i + 1}: reference {a}, export {b}"
                for i, (a, b) in enumerate(zip(ref.nodes, exp.nodes))
                if a != b
            ]
            if len(ref.nodes) != len(exp.nodes):
                pairs.append(f"terminal count: reference {len(ref.nodes)}, export {len(exp.nodes)}")
            findings.append(Finding(name, "; ".join(pairs) or "terminal order differs"))
        for key in sorted(ref.params.keys() | exp.params.keys()):
            if key not in ref.params:
                findings.append(Finding(name, f"{key}: only in the export ({format_value(exp.params[key])})"))
            elif key not in exp.params:
                findings.append(Finding(name, f"{key}: only in the reference ({format_value(ref.params[key])})"))
            elif ref.params[key] != exp.params[key]:
                findings.append(
                    Finding(
                        name,
                        f"{key}: reference {format_value(ref.params[key])}, export {format_value(exp.params[key])}",
                    )
                )
    return findings


def counts(sub: Subcircuit) -> dict[str, int]:
    tally: dict[str, int] = {}
    for device in sub.devices.values():
        tally[device.model] = tally.get(device.model, 0) + 1
    return tally


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def report(reference_path: str, export_path: str, reference: Subcircuit, export: Subcircuit,
           reference_bytes: bytes, export_bytes: bytes, findings: list[Finding]) -> str:
    ref_counts, exp_counts = counts(reference), counts(export)
    lines = [
        f"reference: {reference_path}",
        f"  sha256 {sha256(reference_bytes)}",
        f"  .subckt {reference.name} {' '.join(reference.pins)}",
        f"  {len(reference.devices)} devices: "
        + ", ".join(f"{ref_counts[m]} {m}" for m in sorted(ref_counts)),
        f"export: {export_path}",
        f"  sha256 {sha256(export_bytes)}",
        f"  .subckt {export.name} {' '.join(export.pins)}",
        f"  {len(export.devices)} devices: "
        + ", ".join(f"{exp_counts[m]} {m}" for m in sorted(exp_counts)),
        "",
        "Devices in reference order. MATCH means model, every terminal and every",
        "parameter (w, l, m; r_length, r_width; c_length, c_width) are equal.",
        "",
    ]
    by_name = {f.section: [] for f in findings if f.section in reference.devices}
    for finding in findings:
        by_name.setdefault(finding.section, []).append(finding.text)
    for name, device in reference.devices.items():
        problems = by_name.get(name)
        if name not in export.devices:
            lines.append(f"MISSING  {describe(device)}")
        elif problems:
            lines.append(f"MISMATCH {describe(device)}")
            for problem in problems:
                lines.append(f"         {problem}")
        else:
            lines.append(f"MATCH    {describe(device)}")
    for section in ("subcircuit", "pins", "instances"):
        for finding in findings:
            if finding.section == section:
                lines.append(f"MISMATCH [{section}] {finding.text}")
    matched = sum(
        1
        for name, device in reference.devices.items()
        if name in export.devices and not by_name.get(name)
    )
    verdict = "MATCH" if not findings else "MISMATCH"
    lines += ["", f"result: {verdict} ({matched}/{len(reference.devices)} devices equal)"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare two SPICE subcircuit netlists device for device.")
    parser.add_argument("reference", help="the netlist of record")
    parser.add_argument("export", help="the netlist to check against it")
    parser.add_argument("--report", help="also write the comparison to this file")
    args = parser.parse_args(argv)
    try:
        with open(args.reference, "rb") as handle:
            reference_bytes = handle.read()
        with open(args.export, "rb") as handle:
            export_bytes = handle.read()
        reference = parse_netlist(reference_bytes.decode("utf-8"), args.reference)
        export = parse_netlist(export_bytes.decode("utf-8"), args.export)
    except (OSError, UnicodeDecodeError, NetlistError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    findings = compare(reference, export)
    text = report(args.reference, args.export, reference, export, reference_bytes, export_bytes, findings)
    sys.stdout.write(text)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as handle:
            handle.write(text)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
