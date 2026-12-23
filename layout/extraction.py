"""Read the extraction of the ``pierce_osc_v3`` top cell against its LVS result.

``klt extract`` writes one device per drawn finger, segment and plate, each
with the cell that draws it; ``klt lvs`` folds those into the 40 devices it
pairs with the netlist and reports which layout net is which netlist net. It
does not report which layout device is which netlist card. This module derives
that pairing from the two reports of one GDS:

* :func:`bind` groups the extracted devices by the leaf cell that draws them,
  folds each group the way LVS does (fingers in parallel, segments in series)
  and matches it with the one netlist card of the same device class, the same
  nets under the LVS net pairing and the same dimensions. A group no card
  matches, a card no group matches and a group two cards match are errors.
* :func:`check_against_lvs` then compares the pairing with the LVS report's
  own device names: on every net the comparer paired, the layout devices it
  lists must be the leaves bound to the netlist devices it lists.
* :func:`selection` writes the pairing as the instance selection
  ``measure_area.py`` reads, one leaf cell per netlist card.

The rest reads what the extraction says: the form of the written netlist
(:func:`netlist_cards`), the pin labels (:func:`pin_labels`), the parasitics
on named nets (:func:`net_report`), the terminal-to-terminal resistance
``--resistance-graph`` solves on them (:func:`graph_report`) and what lies
beneath the two load capacitor plates (:func:`beneath_plates`).
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from netlist_devices import CAPACITOR_MODELS, MOS_MODELS, RESISTOR_MODELS, Subckt

MOS_CLASSES = set(MOS_MODELS.values())

#: The deck's conductor levels as the PDK names them (``klt extract`` reports
#: ``metal0`` for the level the contact lands on).
LEVELS = {
    "poly": "Poly2",
    "metal0": "Metal1",
    "metal1": "Metal2",
    "metal2": "Metal3",
    "metal3": "Metal4",
    "metal4": "Metal5",
}

#: Layers whose overlap with a load capacitor's bottom plate is reported.
BENEATH = (
    ("Comp", (22, 0)),
    ("Poly2", (30, 0)),
    ("Metal1", (34, 0)),
    ("Metal2", (36, 0)),
    ("Metal3", (42, 0)),
)
METAL3 = (42, 0)
VIA3 = (40, 0)
METAL4 = (46, 0)


class BindingError(ValueError):
    """The extraction and the LVS result do not give one leaf cell per netlist card."""


@dataclass(frozen=True)
class Bound:
    """One netlist card and the leaf cell that draws it."""

    card: str  # the netlist instance
    kind: str  # mos | resistor | capacitor
    wrapper: str  # the cell the top cell instances
    leaf: str  # the cell under it that holds the device geometry
    devices: tuple  # the extraction's names for the leaf devices drawn there


def _close(a, b):
    return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)


def _one(values, what, where):
    found = set(values)
    if len(found) != 1:
        raise BindingError(
            f"{where}: {what} differs across its leaf devices: {sorted(map(str, found))}"
        )
    return found.pop()


def reference_nets(lvs):
    """``{layout net: netlist net in lower case}`` from the LVS net pairing."""
    paired = {}
    for row in lvs["net_correspondence"]:
        if row.get("layout") is None or row.get("reference") is None:
            raise BindingError(f"LVS paired a net with nothing: {row}")
        if row["layout"] in paired:
            raise BindingError(f"LVS lists layout net {row['layout']!r} twice")
        paired[row["layout"]] = row["reference"].lower()
    if len(set(paired.values())) != len(paired):
        raise BindingError("LVS pairs two layout nets with one netlist net")
    return paired


def leaf_groups(extract):
    """``{(wrapper cell, leaf cell): [extracted device, ...]}`` in report order."""
    groups = {}
    for device in extract["devices"]:
        path = device["instance_path"]
        if len(path) != 2 or any(step["array_index"] is not None for step in path):
            raise BindingError(
                f"device {device['name']}: expected one wrapper and one leaf cell "
                f"above it, found {path}"
            )
        groups.setdefault((path[0]["cell"], path[1]["cell"]), []).append(device)
    return groups


def fold(where, devices, attachments):
    """One group of leaf devices as the single device LVS makes of it.

    ``attachments`` counts every terminal of the whole extraction per net: a
    net inside a resistor chain may carry the two segment ends and nothing
    else."""
    cls = _one((d["class"] for d in devices), "the device class", where)
    if cls in MOS_CLASSES:
        return {
            "kind": "mos",
            "flavor": cls,
            "gate": _one((d["nets"]["g"] for d in devices), "the gate net", where),
            "bulk": _one((d["nets"]["b"] for d in devices), "the bulk net", where),
            "channel": _one(
                (frozenset((d["nets"]["s"], d["nets"]["d"])) for d in devices),
                "the source/drain pair",
                where,
            ),
            "l_um": _one((d["params"]["l_um"] for d in devices), "L", where),
            "w_um": sum(d["params"]["w_um"] for d in devices),
        }
    if cls in RESISTOR_MODELS:
        neighbours = defaultdict(list)
        for device in devices:
            a, b = device["nets"]["a"], device["nets"]["b"]
            neighbours[a].append(b)
            neighbours[b].append(a)
        outer = sorted(net for net, adjacent in neighbours.items() if len(adjacent) == 1)
        inner = sorted(net for net, adjacent in neighbours.items() if len(adjacent) == 2)
        if len(outer) != 2 or len(outer) + len(inner) != len(neighbours):
            raise BindingError(f"{where}: {len(devices)} segments are not one series chain")
        shared = [net for net in inner if attachments[net] != 2]
        if shared:
            raise BindingError(
                f"{where}: series joint(s) {shared} also reach another device"
            )
        # Degree counts alone also accept a path plus a disconnected cycle.
        net = outer[0]
        walked = 0
        while neighbours[net]:
            other = neighbours[net].pop()
            neighbours[other].remove(net)
            net = other
            walked += 1
        if net != outer[1] or walked != len(devices):
            raise BindingError(
                f"{where}: series path connects {walked} of {len(devices)} segments"
            )
        return {
            "kind": "resistor",
            "model": cls,
            "ends": frozenset(outer),
            "bulk": _one((d["nets"]["w"] for d in devices), "the bulk net", where),
            "width_um": _one((d["params"]["w_um"] for d in devices), "W", where),
            "length_um": sum(d["params"]["l_um"] for d in devices),
        }
    if cls in CAPACITOR_MODELS:
        if len(devices) != 1:
            raise BindingError(f"{where}: {len(devices)} capacitors in one leaf cell")
        (device,) = devices
        return {
            "kind": "capacitor",
            "model": cls,
            "plates": frozenset((device["nets"]["a"], device["nets"]["b"])),
            "area_um2": device["params"]["area_um2"],
            "perimeter_um": device["params"]["perimeter_um"],
        }
    raise BindingError(f"{where}: device class {cls!r} is not one the netlist uses")


def _cards(subckt: Subckt):
    """Every card as ``(name, kind, the fields a folded group is compared on)``."""
    for m in subckt.mos:
        yield (
            m.name,
            "mos",
            {
                "flavor": m.flavor,
                "gate": m.gate.lower(),
                "bulk": m.bulk.lower(),
                "channel": frozenset((m.source.lower(), m.drain.lower())),
                "l_um": m.l_um,
                "w_um": m.w_um * m.m,
            },
        )
    for r in subckt.resistors:
        yield (
            r.name,
            "resistor",
            {
                "model": r.model,
                "ends": frozenset((r.a.lower(), r.b.lower())),
                "bulk": r.bulk.lower(),
                "width_um": r.width_um,
                "length_um": r.length_um,
            },
        )
    for c in subckt.capacitors:
        yield (
            c.name,
            "capacitor",
            {
                "model": c.model,
                "plates": frozenset((c.a.lower(), c.b.lower())),
                "area_um2": c.length_um * c.width_um,
                "perimeter_um": 2 * (c.length_um + c.width_um),
            },
        )


def _translated(folded, nets, where):
    """The folded group with every net spelled as the netlist spells it."""

    def ref(net):
        if net not in nets:
            raise BindingError(f"{where}: LVS paired no netlist net with {net!r}")
        return nets[net]

    out = {}
    for key, value in folded.items():
        if key in ("gate", "bulk"):
            out[key] = ref(value)
        elif key in ("channel", "ends", "plates"):
            out[key] = frozenset(ref(net) for net in value)
        else:
            out[key] = value
    return out


def _same_device(folded, fields):
    for key, value in fields.items():
        other = folded[key]
        if isinstance(value, float) or isinstance(other, float):
            if not _close(value, other):
                return False
        elif value != other:
            return False
    return True


def bind(extract, lvs, subckt: Subckt):
    """The leaf cell of every netlist card, in netlist order.

    ``extract`` and ``lvs`` are the two reports of one GDS. Every extracted
    device lies in exactly one bound leaf and every card is bound once."""
    if lvs["status"] != "match":
        raise BindingError(f"the LVS result is {lvs['status']!r}, not a match")
    nets = reference_nets(lvs)
    attachments = Counter(
        net for device in extract["devices"] for net in device["nets"].values()
    )
    cards = list(_cards(subckt))
    claimed = {}
    for (wrapper, leaf), devices in leaf_groups(extract).items():
        where = f"leaf cell {leaf}"
        folded = _translated(fold(where, devices, attachments), nets, where)
        matches = [
            name
            for name, kind, fields in cards
            if kind == folded["kind"] and _same_device(folded, fields)
        ]
        if len(matches) != 1:
            raise BindingError(
                f"{where}: {len(matches)} netlist cards have its class, nets and "
                f"dimensions ({matches}); the pairing must be unique"
            )
        (card,) = matches
        if card in claimed:
            raise BindingError(
                f"netlist card {card} is drawn by both {claimed[card].leaf} and {leaf}"
            )
        claimed[card] = Bound(
            card, folded["kind"], wrapper, leaf, tuple(d["name"] for d in devices)
        )
    missing = [name for name, _, _ in cards if name not in claimed]
    if missing:
        raise BindingError(f"no leaf cell draws netlist card(s) {missing}")
    return [claimed[name] for name, _, _ in cards]


# -- agreement with the comparer's own device names -----------------------------

_TERMINAL_CLASS = {
    "mos": {"g": "g", "b": "b", "s": "sd", "d": "sd"},
    "resistor": {"a": "ab", "b": "ab", "w": "w"},
    "capacitor": {"a": "ab", "b": "ab"},
}


#: How a leg of a net's star is named in :func:`net_report`. The extraction
#: calls the two channel ends of a finger and the two ends of a resistor
#: segment ``s``/``d`` and ``a``/``b`` as it meets them, not as the card does,
#: so they are reported as one terminal. A capacitor's ``a`` is the Metal4
#: bottom plate and its ``b`` the Metal5 top plate, as on the card.
LEG_NAMES = {
    "mos": {"g": "gate", "b": "bulk", "s": "channel", "d": "channel"},
    "resistor": {"a": "end", "b": "end", "w": "bulk"},
    "capacitor": {"a": "bottom", "b": "top"},
}


def lvs_name(card, kind):
    """The name ``klt lvs`` reports a netlist card under.

    It reads an ``M`` card as the element it is and an ``X`` resistor or
    capacitor card as an ``R`` or ``C`` element of the same name without the
    ``X``, and the SPICE reader then drops the element letter: ``MGAINN`` is
    ``GAINN``, ``XRS`` is ``S`` and ``XC1`` is ``1``."""
    letter = {"mos": "M", "resistor": "XR", "capacitor": "XC"}[kind]
    if not card.upper().startswith(letter):
        raise BindingError(
            f"card {card}: cannot tell the name klt lvs reports a {kind} card under"
        )
    return card[len(letter) :].upper()


def check_against_lvs(bound, lvs):
    """Compare the pairing with the device names in the LVS report's net rows.

    Each row of ``net_correspondence`` names the layout devices on the layout
    net (the extraction's own names, one per folded device) and the netlist
    devices on the netlist net. Through ``bound`` the two lists must be the
    same devices on every net. Source and drain, and the two ends of a
    resistor or a capacitor, are interchangeable in the compare and are
    compared as one terminal class. Returns the number of LVS layout devices
    found, each in a different bound leaf."""
    leaf_of = {name: b for b in bound for name in b.devices}
    kinds = {}
    for b in bound:
        kinds.setdefault(lvs_name(b.card, b.kind), set()).add(
            "mos" if b.kind == "mos" else "passive"
        )
    mixed = sorted(name for name, found in kinds.items() if len(found) > 1)
    if mixed:
        raise BindingError(f"LVS reports a MOS and a passive both as {mixed}")
    leaves = {}
    for row in lvs["net_correspondence"]:
        layout, reference = Counter(), Counter()
        for token in row["layout_structural_id"].split(","):
            name, _, terminal = token.rpartition(".")
            if name not in leaf_of:
                raise BindingError(
                    f"LVS device {name} on net {row['layout']} is not an extracted device"
                )
            b = leaf_of[name]
            leaves.setdefault(name, b.leaf)
            layout[(lvs_name(b.card, b.kind), _TERMINAL_CLASS[b.kind][terminal])] += 1
        for token in row["reference_structural_id"].split(","):
            name, _, terminal = token.rpartition(".")
            if name not in kinds:
                raise BindingError(f"LVS names a netlist device {name} no card gives")
            if "mos" in kinds[name]:
                cls = _TERMINAL_CLASS["mos"][terminal]
            else:
                cls = "w" if terminal == "w" else "ab"
            reference[(name, cls)] += 1
        if layout != reference:
            raise BindingError(
                f"net {row['layout']}: the bound leaves give {sorted(layout.items())}, "
                f"LVS paired {sorted(reference.items())}"
            )
    if len(set(leaves.values())) != len(leaves) or len(leaves) != len(bound):
        raise BindingError(
            f"LVS names {len(leaves)} layout devices in {len(set(leaves.values()))} "
            f"leaf cells; the netlist has {len(bound)} cards"
        )
    return len(leaves)


# -- the selection measure_area.py reads ------------------------------------------


def selection(gds, top_name, boundary_layer, bound):
    """The instance selection for ``measure_area.py``: one leaf cell per card.

    The path of an entry is the top cell's instance of the wrapper, then the
    wrapper's one instance of the leaf. The top cell may instance nothing
    else, so no drawn device is left out of the selection."""
    from klayout import db

    stream = Path(gds).read_bytes()
    layout = db.Layout()
    layout.read_bytes(stream)
    top = layout.cell(top_name)
    if top is None:
        raise BindingError(f"{gds}: no cell {top_name}")
    placed = [inst.cell.name for inst in top.each_inst()]
    if len(set(placed)) != len(placed):
        raise BindingError(f"{top_name} instances a cell more than once")
    instances = []
    for b in bound:
        if b.wrapper not in placed:
            raise BindingError(f"{top_name} does not instance {b.wrapper}")
        wrapper = layout.cell(b.wrapper)
        children = [inst.cell.name for inst in wrapper.each_inst()]
        if children != [b.leaf] or not layout.cell(b.leaf).is_leaf():
            raise BindingError(
                f"{b.wrapper}: expected the one leaf {b.leaf}, found {children}"
            )
        instances.append(
            {
                "path": [[placed.index(b.wrapper), 0], [0, 0]],
                "master": b.leaf,
                "device_class": b.kind,
                "lvs_device": b.card,
                "extracted_devices": list(b.devices),
            }
        )
    unbound = sorted(set(placed) - {b.wrapper for b in bound})
    if unbound:
        raise BindingError(f"{top_name} instances {unbound}, which no netlist card binds")
    return {
        "kind": "dut",
        "gds_sha256": hashlib.sha256(stream).hexdigest(),
        "top": top_name,
        "boundary_layer": list(boundary_layer),
        "instances": instances,
    }


# -- what the extraction wrote -------------------------------------------------------


def netlist_cards(text, top):
    """The ``.SUBCKT`` line of ``top`` and a count of its cards by form.

    A device card is ``X<name> <nodes> <subcircuit> <parameters>``; the count
    is keyed ``X <subcircuit>``. Wiring parasitics are plain ``R`` and ``C``
    elements. Any other first letter is counted under itself, so a MOS written
    as an ``M`` model card would show as ``M``."""
    lines = []
    for raw in text.splitlines():
        if raw.startswith("+") and lines:
            lines[-1] += " " + raw[1:].strip()
        elif raw.strip() and not raw.lstrip().startswith("*"):
            lines.append(raw.strip())
    inside, header, forms = False, None, Counter()
    for line in lines:
        low = line.lower()
        if low.startswith(".subckt"):
            inside = line.split()[1] == top
            if inside:
                header = " ".join(line.split())
        elif low.startswith(".ends"):
            inside = False
        elif inside:
            tokens = line.split()
            letter = tokens[0][0].upper()
            if letter == "X":
                model = next(t for t in reversed(tokens) if "=" not in t)
                forms[f"X {model}"] += 1
            else:
                forms[letter] += 1
    if header is None:
        raise BindingError(f"the extracted netlist has no .SUBCKT {top}")
    return {"subckt_line": header, "cards": dict(sorted(forms.items()))}


def pin_labels(gds, top_name, extract, pins):
    """Where each pin's name is drawn, and the label the extraction read it from.

    ``klt extract`` names a net from a text on a label layer and promotes the
    nets named in ``--pins`` to ports. For each pin this returns its place in
    the ``.SUBCKT`` line and every text of that name in the top cell with its
    layer; the position the extraction reports must be one of them."""
    from klayout import db

    layout = db.Layout()
    layout.read(str(gds))
    top = layout.cell(top_name)
    texts = {}
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        for shape in top.shapes(index).each():
            if shape.is_text():
                at = shape.text.trans.disp
                texts.setdefault(shape.text.string, []).append(
                    {
                        "layer": [info.layer, info.datatype],
                        "at_um": [round(at.x * layout.dbu, 3), round(at.y * layout.dbu, 3)],
                    }
                )
    nets = {net["name"]: net for net in extract["nets"]}
    mapping = {}
    for position, pin in enumerate(pins, start=1):
        net = nets.get(pin)
        if net is None or not net["pin"]:
            raise BindingError(f"the extraction has no port {pin}")
        read = [
            [label["x_um"], label["y_um"]]
            for label in net["label_positions_um"]
            if label["text"] == pin
        ]
        drawn = sorted(texts.get(pin, []), key=lambda t: (t["layer"], t["at_um"]))
        if not read or any(at not in [t["at_um"] for t in drawn] for at in read):
            raise BindingError(
                f"pin {pin}: the extraction read its name at {read}, the top cell "
                f"draws it at {drawn}"
            )
        mapping[pin] = {
            "subckt_position": position,
            "labels": [t for t in drawn if t["at_um"] in read],
        }
    return mapping


def net_report(extract, names, bound):
    """What ``--parasitics`` put on each named net.

    Per net: the series resistance (the sum of the net's conductor fragments,
    which the netlist spreads over one leg per device terminal), the
    capacitance to the substrate node, the same two by conductor level, the
    capacitance to other nets with the largest partners, and the leg
    resistances grouped by netlist card and terminal (:data:`LEG_NAMES`)."""
    card_of = {name: b for b in bound for name in b.devices}
    nets = {net["net"]: net for net in extract["parasitics"]["nets"]}
    report = {}
    for name in names:
        net = nets[name]
        coupled = sorted(net["coupled"], key=lambda c: (-c["capacitance_ff"], c["net"]))
        legs = {}
        for terminal in net["terminals"]:
            b = card_of[terminal["device"]]
            key = f"{b.card}.{LEG_NAMES[b.kind][terminal['terminal'].lower()]}"
            legs.setdefault(key, []).append(terminal["resistance_ohm"])
        report[name] = {
            "series_resistance_ohm": net["resistance_ohm"],
            "substrate_capacitance_ff": net["capacitance_ff"],
            "by_level": {
                LEVELS[level["layer"]]: {
                    "resistance_ohm": level["resistance_ohm"],
                    "capacitance_ff": level["capacitance_ff"],
                }
                for level in net["by_layer"]
            },
            "coupling_capacitance_ff": round(
                sum(c["capacitance_ff"] for c in coupled), 6
            ),
            "largest_coupling_ff": {
                c["net"]: c["capacitance_ff"] for c in coupled[:4]
            },
            "leg_resistance_ohm": {
                key: {"legs": len(values), "min": min(values), "max": max(values)}
                for key, values in sorted(legs.items())
            },
        }
    return report


def resistance_levels(extract, tolerance_ohm=1e-3):
    """The conductor levels whose sheet resistance makes up the netlist's wiring resistance.

    Each net's resistance must be the sum of its per-level entries, every
    level a drawn conductor of :data:`LEVELS`, and the legs the netlist
    spreads it over must add up to it again. That leaves no element for a
    contact or a via: the netlist carries none of their resistance."""
    levels = set()
    for net in extract["parasitics"]["nets"]:
        unknown = sorted({level["layer"] for level in net["by_layer"]} - set(LEVELS))
        if unknown:
            raise BindingError(f"net {net['net']}: resistance on {unknown}, not a conductor level")
        by_level = sum(level["resistance_ohm"] for level in net["by_layer"])
        legs = sum(terminal["resistance_ohm"] for terminal in net["terminals"])
        if abs(by_level - net["resistance_ohm"]) > tolerance_ohm:
            raise BindingError(
                f"net {net['net']}: {net['resistance_ohm']} ohm is not the {by_level:.4f} "
                "of its conductor levels"
            )
        if net["terminals"] and abs(legs - net["resistance_ohm"]) > tolerance_ohm:
            raise BindingError(
                f"net {net['net']}: its legs add up to {legs:.4f} ohm, not {net['resistance_ohm']}"
            )
        levels.update(
            LEVELS[level["layer"]] for level in net["by_layer"] if level["resistance_ohm"]
        )
    return sorted(levels)


def gate_contacts(gds, top_name, bound, layers=((30, 0), (22, 0), (33, 0))):
    """Per MOS card: its fingers, the polygons its gate poly merges into, the contacts on them.

    Counted on the drawn Poly2, Comp and Contact inside the card's leaf cell
    as placed in the top cell. One polygon with one contact means the gate
    current of every finger enters through that cut and runs along the strap."""
    from klayout import db

    boxes, _ = leaf_boxes(gds, top_name, bound)
    layout = db.Layout()
    layout.read(str(gds))
    top = layout.cell(top_name)

    def drawn(layer, box):
        region = db.Region(top.begin_shapes_rec_overlapping(layout.find_layer(*layer), box))
        return region.merged() & db.Region(box)

    found = {}
    for b in bound:
        if b.kind != "mos":
            continue
        poly, comp, contact = (drawn(layer, boxes[b.card]) for layer in layers)
        gate_poly = poly.interacting(poly & comp)
        found[b.card] = {
            "fingers": len(b.devices),
            "gate_poly_polygons": gate_poly.count(),
            "gate_contacts": ((contact & gate_poly) - comp).count(),
        }
    return found


def leaf_boxes(gds, top_name, bound):
    """``({card: box of its leaf cell in the top cell, DBU}, database unit in µm)``."""
    from klayout import db

    layout = db.Layout()
    layout.read(str(gds))
    top = layout.cell(top_name)
    placed = {inst.cell.name: inst for inst in top.each_inst()}
    boxes = {}
    for b in bound:
        inst = placed[b.wrapper]
        trans = inst.cplx_trans * next(inst.cell.each_inst()).cplx_trans
        boxes[b.card] = trans * layout.cell(b.leaf).bbox()
    return boxes, layout.dbu


_PORT = re.compile(r"^(device|via)@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)$")


def graph_report(graph_extract, extract, names, bound, gds, top_name):
    """What ``klt extract --resistance-graph`` solved on each named net.

    The graph is built from the drawn conductors of one net and solved for
    the resistance between each two of its ports, so unlike the star of
    :func:`net_report` it tells a shared trunk from parallel branches. A port
    is where a device body cuts the conductor; it is given to the netlist
    card whose leaf cell holds that point, among the cards with a terminal on
    the net (a capacitor only when no other card's cell holds it, since
    devices lie under capacitor plates). Per net: the solver's status and
    diagnostics, the ports per card, the series sum the netlist's star
    spreads, and the least and greatest resistance between the ports of each
    two cards. ``disconnected`` counts port pairs the graph does not join."""
    from klayout import db

    boxes, dbu = leaf_boxes(gds, top_name, bound)
    card_of = {name: b for b in bound for name in b.devices}
    on_net = {}
    for device in extract["devices"]:
        b = card_of[device["name"]]
        for net in device["nets"].values():
            on_net.setdefault(net, {})[b.card] = b.kind
    nets = {net["net"]: net for net in graph_extract["parasitics"]["nets"]}
    found = {}
    for name in names:
        graph = nets[name]["resistance_graph"]
        owners = []
        for port in graph["terminals"]:
            match = _PORT.match(port)
            if match is None:
                owners.append(port.split("@")[0])
                continue
            point = db.Point(
                round(float(match.group(2)) / dbu), round(float(match.group(3)) / dbu)
            )
            inside = sorted(c for c in on_net[name] if boxes[c].contains(point))
            if len(inside) > 1:
                others = [c for c in inside if on_net[name][c] != "capacitor"]
                inside = others if len(others) == 1 else inside
            owners.append(inside[0] if len(inside) == 1 else "unresolved")
        between = {}
        matrix = graph["pair_resistance_ohm"]
        for i, first in enumerate(owners):
            for j in range(i + 1, len(owners)):
                entry = between.setdefault(
                    " - ".join(sorted((first, owners[j]))),
                    {"pairs": 0, "disconnected": 0, "min": None, "max": None},
                )
                value = matrix[i][j]
                if value is None:
                    entry["disconnected"] += 1
                    continue
                value = round(value, 4)
                entry["pairs"] += 1
                entry["min"] = value if entry["min"] is None else min(entry["min"], value)
                entry["max"] = value if entry["max"] is None else max(entry["max"], value)
        found[name] = {
            "status": graph["status"],
            "diagnostics": sorted(d["code"] for d in graph["diagnostics"]),
            "ports": dict(sorted(Counter(owners).items())),
            "series_sum_ohm": graph["legacy_resistance_ohm"],
            "between_cards_ohm": dict(sorted(between.items())),
        }
    return found


def adjacent_level_partners(extract, name, pair):
    """The nets ``name`` is coupled to across one pair of conductor levels."""
    net = next(n for n in extract["parasitics"]["nets"] if n["net"] == name)
    return sorted(c["net"] for c in net["coupled"] if list(pair) in c["levels"])


def beneath_plates(gds, top_name, bound, cards):
    """What the layout draws under the Metal4 bottom plate of each named capacitor.

    Per capacitor: the plate area, the area of every lower conductor layer
    drawn under it, the plate's own terminal there (the Metal3 a Via3 under
    the plate joins to it, which is the same net and is included in the total), and
    the netlist cards whose leaf cell reaches under it. These are drawn
    areas, not capacitances."""
    from klayout import db

    layout = db.Layout()
    layout.read(str(gds))
    top = layout.cell(top_name)
    square_um = layout.dbu * layout.dbu
    boxes = {}
    for inst in top.each_inst():
        boxes[inst.cell.name] = inst
    leaf_boxes = {
        b.card: boxes[b.wrapper].cplx_trans
        * next(boxes[b.wrapper].cell.each_inst()).cplx_trans
        * layout.cell(b.leaf).bbox()
        for b in bound
    }
    found = {}
    for b in bound:
        if b.card not in cards:
            continue
        inst = boxes[b.wrapper]
        trans = inst.cplx_trans * next(inst.cell.each_inst()).cplx_trans
        plate = (
            db.Region(layout.cell(b.leaf).begin_shapes_rec(layout.layer(*METAL4)))
            .transformed(trans)
            .merged()
        )
        # The plate's own terminal: Metal3 joined to it by a Via3 under the plate.
        landing = db.Region(top.begin_shapes_rec(layout.layer(*VIA3))).merged() & plate
        under = {}
        for name, layer in BENEATH:
            drawn = db.Region(top.begin_shapes_rec(layout.layer(*layer))).merged()
            overlap = drawn & plate
            under[name] = round(overlap.area() * square_um, 2)
            if layer == METAL3:
                terminal = drawn.interacting(landing) & plate
                terminal_um2 = round(terminal.area() * square_um, 2)
                all_metal3_is_terminal = (overlap - terminal).is_empty()
        found[b.card] = {
            "plate_metal4_um2": round(plate.area() * square_um, 2),
            "total_drawn_beneath_um2": under,
            "metal3_terminal_beneath_um2": terminal_um2,
            "all_metal3_is_terminal": all_metal3_is_terminal,
            "cards_beneath": sorted(
                card
                for card, box in leaf_boxes.items()
                if card != b.card
                and not (db.Region(box) & plate).is_empty()
            ),
        }
    missing = sorted(set(cards) - set(found))
    if missing:
        raise BindingError(f"no bound leaf for capacitor card(s) {missing}")
    return found
