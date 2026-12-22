"""Read the device list of a committed SPICE subcircuit for the layout build.

The layout build must not retype a device dimension: this module reads the
``.subckt`` block of a schematic netlist and returns every MOS, resistor and
capacitor instance with its nets and its drawn dimensions, so a netlist edit
and the layout cannot silently drift apart. It reads exactly the card shapes
``design/netlist/pierce_osc_v3.spice`` uses:

* ``M<name> d g s b <model> w=<num> l=<num> [m=<int>]``
* ``X<name> a b w <resistor model> r_length=<num> r_width=<num>``
* ``X<name> a b <capacitor model> c_length=<num> c_width=<num>``

An instance line the grammar does not know is an error, never a device the
layout silently leaves out. So is an instance parameter outside these shapes,
a parameter assigned twice, and any statement outside the ``.subckt`` blocks:
``s=2`` on a resistor card doubles the resistance the simulator sees and
changes nothing here or in the LVS compare, which reads the same lengths and
widths, so drawing the card as if the parameter were absent would bind the
layout to a different circuit. Every length is returned in micrometres.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

MOS_MODELS = {"nfet_03v3": "nfet", "pfet_03v3": "pfet"}
RESISTOR_MODELS = {"ppolyf_u_1k"}
CAPACITOR_MODELS = {"cap_mim_2f0_m4m5_noshield"}

#: Every instance parameter the build draws, by card shape. Any other
#: parameter on a card is refused.
MOS_PARAMETERS = ("w", "l", "m")
RESISTOR_PARAMETERS = ("r_length", "r_width")
CAPACITOR_PARAMETERS = ("c_length", "c_width")

_SCALE = {
    "t": 1e12,
    "g": 1e9,
    "meg": 1e6,
    "k": 1e3,
    "m": 1e-3,
    "u": 1e-6,
    "n": 1e-9,
    "p": 1e-12,
    "f": 1e-15,
}
_NUMBER = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([a-zA-Z]*)$")
_SUFFIXES = sorted(_SCALE, key=len, reverse=True)


@dataclass(frozen=True)
class Mos:
    """A four-terminal MOS card. ``m`` is the parallel multiplier (1 if absent)."""

    name: str
    drain: str
    gate: str
    source: str
    bulk: str
    flavor: str
    w_um: float
    l_um: float
    m: int
    line: int


@dataclass(frozen=True)
class Resistor:
    """A three-terminal poly resistor: ``a``, ``b`` and the substrate ``bulk``."""

    name: str
    a: str
    b: str
    bulk: str
    length_um: float
    width_um: float
    model: str
    line: int


@dataclass(frozen=True)
class Capacitor:
    """A two-terminal MiM capacitor: ``a`` is the bottom plate and ``b`` the top."""

    name: str
    a: str
    b: str
    length_um: float
    width_um: float
    model: str
    line: int


@dataclass(frozen=True)
class Subckt:
    name: str
    pins: tuple[str, ...]
    mos: tuple[Mos, ...]
    resistors: tuple[Resistor, ...]
    capacitors: tuple[Capacitor, ...]

    @property
    def device_count(self) -> int:
        return len(self.mos) + len(self.resistors) + len(self.capacitors)


def micrometres(literal: str, where: str) -> float:
    """A SPICE number such as ``96u`` or ``63.3u`` in micrometres."""
    match = _NUMBER.match(literal)
    if match is None:
        raise ValueError(f"{where}: {literal!r} is not a plain SPICE number")
    mantissa, suffix = match.groups()
    scale = 1.0
    if suffix:
        for candidate in _SUFFIXES:
            if suffix.lower().startswith(candidate):
                scale = _SCALE[candidate]
                break
        else:
            raise ValueError(f"{where}: unknown scale suffix in {literal!r}")
    return round(float(mantissa) * scale * 1e6, 6)


def _logical_lines(text: str):
    """(line number, text) with ``+`` continuations joined and comments dropped."""
    number = 0
    current = None
    for raw in text.splitlines():
        number += 1
        if raw.lstrip().startswith("+") and current is not None:
            current = (current[0], current[1] + " " + raw.lstrip()[1:])
            continue
        if current is not None:
            yield current
        stripped = raw.split("*", 1)[0].strip()
        current = (number, stripped) if stripped else None
    if current is not None:
        yield current


def _parameters(tokens, where):
    positional = []
    named = {}
    for token in tokens:
        key, sep, value = token.partition("=")
        if sep:
            if key.lower() in named:
                raise ValueError(
                    f"{where}: parameter {key.lower()!r} is assigned twice"
                )
            named[key.lower()] = value
        elif named:
            raise ValueError(f"{where}: positional token {token!r} follows a parameter assignment")
        else:
            positional.append(token)
    for key in named:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", key):
            raise ValueError(f"{where}: cannot read parameter {key!r}")
    return positional, named


def _only(named, drawn, where):
    """Refuse a card that carries a parameter the build does not draw."""
    undrawn = sorted(set(named) - set(drawn))
    if undrawn:
        raise ValueError(
            f"{where}: parameter(s) {', '.join(undrawn)} are not drawn by this build; "
            f"this card takes only {', '.join(drawn)}"
        )


def _required(named, key, where):
    if key not in named:
        raise ValueError(f"{where}: missing {key}= parameter")
    return named[key]


def parse_subckt(path: Path | str, name: str | None = None) -> Subckt:
    """Parse ``.subckt <name>`` from ``path`` (the only subckt if ``name`` is None)."""
    lines = list(_logical_lines(Path(path).read_text()))
    blocks = []
    current = None
    for number, text in lines:
        low = text.lower()
        if low.startswith(".subckt"):
            if current is not None:
                raise ValueError(f"line {number}: .subckt inside .subckt {current[0]}")
            tokens = text.split()
            current = (tokens[1], tuple(tokens[2:]), number, [])
            blocks.append(current)
        elif low.startswith(".ends"):
            if current is None:
                raise ValueError(f"line {number}: .ends without .subckt")
            current = None
        elif current is not None:
            current[3].append((number, text))
        else:
            # A .model, .param or .option here changes what the simulator reads
            # and nothing the build draws, like an undrawn instance parameter.
            raise ValueError(
                f"line {number}: {text.split()[0]!r} stands outside every .subckt "
                "block, where the build reads nothing"
            )
    if current is not None:
        raise ValueError(f"unterminated .subckt {current[0]}")
    if name is None:
        if len(blocks) != 1:
            raise ValueError(f"{path}: expected one .subckt, found {len(blocks)}")
        name = blocks[0][0]
    for block_name, pins, _, cards in blocks:
        if block_name == name:
            return _devices(name, pins, cards)
    raise ValueError(f"{path}: no .subckt {name}")


def _devices(name, pins, cards) -> Subckt:
    mos, resistors, capacitors = [], [], []
    for number, text in cards:
        element, *tokens = text.split()
        where = f"line {number} ({element})"
        if not element[0].isalpha() or element[0].upper() not in "MXRC":
            raise ValueError(f"{where}: not a device card")
        positional, named = _parameters(tokens, where)
        if element[0].upper() == "M":
            if len(positional) != 5 or positional[4] not in MOS_MODELS:
                raise ValueError(f"{where}: expected 'd g s b <3.3V MOS model>'")
            _only(named, MOS_PARAMETERS, where)
            multiplier = named.get("m", "1")
            if not re.fullmatch(r"\d+", multiplier) or int(multiplier) < 1:
                raise ValueError(f"{where}: m= must be a positive integer")
            mos.append(
                Mos(
                    element,
                    positional[0],
                    positional[1],
                    positional[2],
                    positional[3],
                    MOS_MODELS[positional[4]],
                    micrometres(_required(named, "w", where), where),
                    micrometres(_required(named, "l", where), where),
                    int(multiplier),
                    number,
                )
            )
        elif element[0].upper() == "X":
            model = positional[-1]
            nodes = positional[:-1]
            if model in RESISTOR_MODELS:
                if len(nodes) != 3:
                    raise ValueError(f"{where}: expected 'a b bulk <resistor model>'")
                _only(named, RESISTOR_PARAMETERS, where)
                resistors.append(
                    Resistor(
                        element,
                        nodes[0],
                        nodes[1],
                        nodes[2],
                        micrometres(_required(named, "r_length", where), where),
                        micrometres(_required(named, "r_width", where), where),
                        model,
                        number,
                    )
                )
            elif model in CAPACITOR_MODELS:
                if len(nodes) != 2:
                    raise ValueError(f"{where}: expected 'a b <capacitor model>'")
                _only(named, CAPACITOR_PARAMETERS, where)
                capacitors.append(
                    Capacitor(
                        element,
                        nodes[0],
                        nodes[1],
                        micrometres(_required(named, "c_length", where), where),
                        micrometres(_required(named, "c_width", where), where),
                        model,
                        number,
                    )
                )
            else:
                raise ValueError(f"{where}: unknown subcircuit model {model!r}")
        else:
            raise ValueError(
                f"{where}: plain {element[0]} cards are not drawn by this build"
            )
    subckt = Subckt(name, tuple(pins), tuple(mos), tuple(resistors), tuple(capacitors))
    _check_nets(subckt)
    return subckt


def _check_nets(subckt: Subckt) -> None:
    """Every internal net touches at least two terminals and every pin is used."""
    count = {}
    for device in subckt.mos:
        for net in (device.drain, device.gate, device.source, device.bulk):
            count[net] = count.get(net, 0) + 1
    for device in subckt.resistors:
        for net in (device.a, device.b, device.bulk):
            count[net] = count.get(net, 0) + 1
    for device in subckt.capacitors:
        for net in (device.a, device.b):
            count[net] = count.get(net, 0) + 1
    lone = sorted(net for net, uses in count.items() if uses < 2)
    unused = sorted(pin for pin in subckt.pins if pin not in count)
    if lone:
        raise ValueError(f"{subckt.name}: nets with one terminal: {lone}")
    if unused:
        raise ValueError(f"{subckt.name}: pins with no terminal: {unused}")
