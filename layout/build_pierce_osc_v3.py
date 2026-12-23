#!/usr/bin/env python3
"""Build the ``pierce_osc_v3`` top cell from the committed netlist.

    python3 layout/build_pierce_osc_v3.py            # write layout/gds/pierce_osc_v3.gds
    python3 layout/build_pierce_osc_v3.py --check    # rebuild and compare with that file

Every device dimension comes from ``design/netlist/pierce_osc_v3.spice``
through :mod:`layout.netlist_devices`; nothing is retyped here. Every device
is a ``klt gen`` primitive generated in-process and wired on Metal1 to
Metal3 by :mod:`layout.layout_compose`. Run it in the Python environment that
holds the pinned ``klt`` (see ``layout/README.md``).

How each netlist instance is drawn
----------------------------------

* **MOS.** One ``mos_array`` unit per instance, split into identical fingers
  no wider than ``FINGER_MAX_UM``. The 40:1 gain mirror (``MN1`` 24 µm,
  ``MN2`` 96 µm, ``MGAINN`` 10 x 96 µm) shares one 24 µm x 0.5 µm finger:
  1, 4 and 40 of them. ``klt extract`` reports one transistor per finger;
  ``klt lvs`` folds them with ``options.combine_devices`` against the
  netlist card.
* **Resistor.** One ``res_array`` of equal series segments no longer than
  ``SEGMENT_MAX_UM`` at the netlist width, folded into rows by the
  generator. ``XRF`` (1000 µm) is 20 x 50 µm, the four 200 µm resistors are
  4 x 50 µm each, ``XRS`` (12 µm) is one straight body.
* **Capacitor.** One ``cap_array`` unit at the netlist plate size. Node 1
  of the card is the bottom plate (Metal4), node 2 the top (Metal5).

Floorplan (see ``layout/README.md`` for the rationale)
------------------------------------------------------

Rows are stacked bottom to top, each between routing channels. The two
load capacitors sit at the bottom with the small devices and the resistor
fold under them: the bottom plate of a MiM capacitor is Metal4, so devices
and Metal1 to Metal3 wiring beneath it are legal. Node 1 of a capacitor card
is drawn as the bottom plate, so the load capacitors' bottom plates are
``XIN`` and ``XOUT`` and their top plates ``VSS``: what lies beneath faces
the two oscillator nodes and nothing shields it from them. The gain mirror
and the remaining transistors form the top row. Nets that cross a channel,
and the six pins, run on Metal3 trunks in a spine to the right of the rows.

Placement boundary
------------------

One rectangle on ``PR_bndry`` (0/0), drawn directly in the top cell after
everything else. It encloses every shape of the macro and, on each side, the
keep-out the PDK's spacing rules ask between the macro's outermost shape of
each layer and a neighbour's (``layout_compose.KEEPOUT_RULES``).
"""

from __future__ import annotations

import argparse
import hashlib
import math
import sys
from pathlib import Path

LAYOUT_DIR = Path(__file__).resolve().parent
REPO_ROOT = LAYOUT_DIR.parent

import layout_compose as lc
from netlist_devices import Mos, Resistor, Subckt, parse_subckt

NETLIST = REPO_ROOT / "design" / "netlist" / "pierce_osc_v3.spice"
TOP = "pierce_osc_v3"
GDS = LAYOUT_DIR / "gds" / f"{TOP}.gds"

FINGER_MAX_UM = 24.0  # widest finger: the gain mirror's unit device
SEGMENT_MAX_UM = 50.0  # longest straight resistor body
UNIT_GAP = 1.2  # between MOS units (also between their wells)
CAP_GAP = 2.5  # between MiM units: mim.space.1 is 1.2 µm
STACK_GAP = 1.2  # between folded resistors stacked one above another
STACK_STAGGER = 1.4  # each stacked resistor sits this far right of the one below
SPINE_GAP = 2.0
ROW_MARGIN = 1.5
PIN_MARGIN = 1.5

#: Rows of small devices under the load capacitors, left to right.
SMALL_ROW = (
    "MENP",
    "MENN",
    "MP1",
    "MP2",
    "MRESET",
    "MPF",
    "MPG",
    "MRESETG",
    "MPB3",
    "MNB",
    "MSENSN",
    "MSENSP",
    "MOUTN",
    "MSRESET",
)
MIRROR_ROW = ("MN1", "MN2", "MGAINN", "MN4", "MN5", "MCLIN", "MCLOUT")
OUTPUT_ROW = ("MGAINP", "MLIM1", "MLIM2", "MDET", "MOUTP", "MSTART")
LOAD_ROW = ("XC1", "XC2", "XCSN", "XCSP", "XCQ")


def fingers(device: Mos):
    """(finger count, finger width) so the fingers add up to ``w x m`` exactly."""
    total = device.w_um * device.m
    for count in range(1, 1000):
        width = total / count
        if width <= FINGER_MAX_UM + 1e-9 and abs(round(width, 3) - width) < 1e-9:
            return count, round(width, 3)
    raise ValueError(f"{device.name}: cannot split {total} µm into equal fingers")


def segments(device: Resistor):
    """(segment count, segment length) so the segments add up to ``r_length``."""
    count = max(1, math.ceil(device.length_um / SEGMENT_MAX_UM - 1e-9))
    length = device.length_um / count
    if abs(round(length, 3) - length) > 1e-9:
        raise ValueError(
            f"{device.name}: cannot split {device.length_um} µm into equal segments"
        )
    return count, round(length, 3)


def mos_params(device: Mos):
    count, width = fingers(device)
    return {
        "w_um": width,
        "l_um": device.l_um,
        "fingers": count,
        "rows": 1,
        "cols": 1,
        "dummy": 0,
        "flavor": device.flavor,
        "gate_contact": True,
    }


class Builder:
    """Place every device and register its terminals; routing comes last."""

    def __init__(self, subckt: Subckt):
        self.subckt = subckt
        self.c = lc.Composer(TOP)
        self.channels = []
        self.devices = {
            d.name: d for d in subckt.mos + subckt.resistors + subckt.capacitors
        }
        self.placed = {}

    def channel(self, y0, reserve):
        ch = lc.Channel(self.c, y0, reserve)
        self.channels.append(ch)
        return ch

    # -- MOS ---------------------------------------------------------------------

    def mos(self, lower, upper, name, x, y):
        device = self.devices[name]
        count, _ = fingers(device)
        cell, ports = self.c.generate("mos_array", mos_params(device), name)
        p = self.c.place(cell, ports, x, y)
        s, d, g = p.ports["U0_S"], p.ports["U0_D"], p.ports["U0_G"]
        down = None
        if count > 1:
            # Folded unit: the source rail is at the bottom edge, under the drain rail.
            down = s[0]
            lower.add(device.source, s[0], s[1] + 0.1, up=False)
            upper.add(device.drain, d[0], d[1], up=True)
            upper.add(device.gate, g[0], g[1], up=True)
        elif device.l_um > device.w_um:
            # Long gate drawn along x: both diffusion ends leave straight up.
            upper.add(device.source, s[0], s[1] + device.w_um / 2, up=True)
            upper.add(device.drain, d[0], d[1] + device.w_um / 2, up=True)
            upper.add(device.gate, g[0], g[1], up=True)
        else:
            # Vertical unit: S and D columns hug the outer edge of their pads so
            # they pass the gate landing pad with 0.26 µm to spare.
            source_x = min(s[0] + 0.21, g[0] - 0.47) - 0.14
            drain_x = max(d[0] - 0.21, g[0] + 0.47) + 0.14
            upper.add(device.source, source_x, s[1] + device.w_um / 2 - 0.2, up=True)
            upper.add(device.drain, drain_x, d[1] + device.w_um / 2 - 0.2, up=True)
            upper.add(device.gate, g[0], g[1], up=True)
        self.strap_taps(upper, device.bulk, p, down)
        self.placed[name] = p
        return p

    def strap_taps(self, upper, net, p, down):
        """Strap every body tap of a placed MOS unit and leave in one column per strap.

        Taps along each perimeter side are joined by a Metal1 bar from the
        bottom corner to the top corner, and the bar leaves upward from the
        top corner. On a unit drawn wider than tall (a folded unit or the
        long-gate device) the bottom taps further along the bottom edge are
        joined by a bottom bar, and a tap on the top edge leaves in its own
        column. ``down`` is the x of the unit's source column when one
        descends through the bottom edge; the bottom bar stops short of it."""
        taps = sorted(
            ((v[0], v[1]) for k, v in p.ports.items() if k.startswith("TAP")),
            key=lambda t: (t[0], t[1]),
        )
        width, height = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
        wide = width > height
        centre = p.x0 + (p.bbox[0] + p.bbox[2]) / 2
        sides = {"left": [], "right": []}
        bottom, loose = [], []
        for x, y in taps:
            if wide and y >= p.y0 and abs(x - centre) < width / 2 - 1.6:
                loose.append((x, y))
            elif (
                y < p.y0
                and wide
                and x > (down if down is not None else -math.inf) + 0.5
            ):
                bottom.append((x, y))
            else:
                sides["left" if x < centre else "right"].append((x, y))
        straps = list(sides.values()) + [bottom]
        for members in straps:
            if len(members) < 2:
                continue
            self.c.box(
                lc.METAL1,
                min(x for x, _ in members) - 0.21,
                min(y for _, y in members) - 0.21,
                max(x for x, _ in members) + 0.21,
                max(y for _, y in members) + 0.21,
            )
        covered = set(loose) | set(bottom)
        for members in sides.values():
            if not members:
                continue
            top = max(members, key=lambda t: t[1])
            upper.add(net, top[0], top[1], up=True)
            covered.update(members)
        for x, y in loose:
            upper.add(net, x, y, up=True)
        if covered != set(taps):
            raise lc.LayoutError(
                f"{p.cell.name}: taps {set(taps) - covered} are left unstrapped"
            )

    # -- resistors ------------------------------------------------------------------

    def resistor_fold(self, channel, names, x, y):
        """Stack folded resistors, each 1.2 µm right of the one below; both terminals leave upward.

        The generator's boustrophedon ends on the right for an odd row count
        and on the left for an even one, so terminal B is on either side of
        the top row; it leaves straight up from its pad. Terminal A is always
        the bottom-left pad: it stubs 0.45 µm further left, clear of every
        left-end pad and bridge of its own cell, and leaves upward from
        there. With every cell offset to the right of the one below it, each
        column passes the cells above it on their left and no stub or column
        of one cell reaches another's."""
        for i, name in enumerate(names):
            device = self.devices[name]
            count, length = segments(device)
            cell, ports = self.c.generate(
                "res_array",
                {
                    "length_um": length,
                    "width_um": device.width_um,
                    "num": count,
                    "dummy": 0,
                    "flavor": "1k",
                    "series": True,
                    "rows": count,
                },
                name,
            )
            p = self.c.place(cell, ports, x + STACK_STAGGER * i, y)
            self.placed[name] = p
            a, b = p.ports["R0_A"], p.ports[f"R{count - 1}_B"]
            self.stub(channel, device.a, a, p.x0 + p.bbox[0] - 0.45)
            channel.add(device.b, b[0], b[1], up=True)
            y += (p.bbox[3] - p.bbox[1]) + STACK_GAP
        return y - STACK_GAP

    def stub(self, channel, net, port, column_x):
        x, y, _ = port
        self.c.box(lc.METAL1, column_x - 0.14, y - 0.14, x + 0.14, y + 0.14)
        channel.add(net, column_x, y, up=True)

    def resistor_straight(self, channel, name, x, y):
        """A one-segment resistor: both head pads leave straight up."""
        device = self.devices[name]
        cell, ports = self.c.generate(
            "res_array",
            {
                "length_um": device.length_um,
                "width_um": device.width_um,
                "num": 1,
                "dummy": 0,
                "flavor": "1k",
            },
            name,
        )
        p = self.c.place(cell, ports, x, y)
        self.placed[name] = p
        a, b = p.ports["R0_A"], p.ports["R0_B"]
        channel.add(device.a, a[0], a[1], up=True)
        channel.add(device.b, b[0], b[1], up=True)
        return p

    # -- capacitors -------------------------------------------------------------------

    def capacitor(self, channel, name, x, y):
        """A MiM unit. The bottom plate leaves through a Via3 on its edge; the top
        plate continues on Metal5 past the plate and lands on a Metal4 pad that
        clears the virtual bottom plate by the 1.2 µm of mim.space.1."""
        device = self.devices[name]
        cell, ports = self.c.generate(
            "cap_array",
            {
                "plate_w_um": device.length_um,
                "plate_h_um": device.width_um,
                "num": 1,
                "connect": "independent",
            },
            name,
        )
        p = self.c.place(cell, ports, x, y)
        self.placed[name] = p
        bot, top = p.ports["C0_BOT"], p.ports["C0_TOP"]
        plate_top = y + max(v[1] for v in p.ports.values()) - top[1] + p.bbox[3] - 0.6
        landing = plate_top + 1.2 + 0.5
        self.c.square(lc.VIA3, bot[0], bot[1], lc.VIA_SIZE)
        channel.add(
            device.a,
            bot[0],
            bot[1] - lc.VIA_SIZE / 2 - 0.08,
            up=True,
            layer=lc.METAL3,
            width=lc.TRUNK_WIDTH,
            via=lc.VIA2,
        )
        self.c.box(lc.METAL5, top[0] - 0.23, top[1], top[0] + 0.23, landing)
        self.c.box(
            lc.METAL4,
            top[0] - 0.3,
            landing - lc.PAD,
            top[0] + 0.55 + lc.PAD / 2,
            landing,
        )
        self.c.square(lc.VIA4, top[0], landing - lc.PAD / 2, lc.VIA_SIZE)
        column_x = top[0] + 0.55
        self.c.square(lc.VIA3, column_x, landing - lc.PAD / 2, lc.VIA_SIZE)
        channel.add(
            device.b,
            column_x,
            landing - lc.PAD,
            up=True,
            layer=lc.METAL3,
            width=lc.TRUNK_WIDTH,
            via=lc.VIA2,
        )
        return p


def build(subckt: Subckt) -> lc.Composer:
    b = Builder(subckt)
    assert sorted(SMALL_ROW + MIRROR_ROW + OUTPUT_ROW) == sorted(
        d.name for d in subckt.mos
    )
    assert sorted(LOAD_ROW + ("XCA", "XCD")) == sorted(
        d.name for d in subckt.capacitors
    )

    ch_u = b.channel(24.5, 12.0)  # up-exits of the bottom row
    ch1 = b.channel(
        68.4, 11.0
    )  # the capacitors, the resistor fold and the top row's lower exits
    ch2 = b.channel(None, math.inf)  # the top row's upper exits and the pins

    # -- bottom row: small devices under the load capacitors ---------------------
    x = 6.0
    for name in SMALL_ROW:
        p = b.mos(None, ch_u, name, x, 0.0)
        x = p.x0 + p.bbox[2] + UNIT_GAP  # the bbox already includes the pfet well

    # -- resistor fold, still under the capacitors -----------------------------------
    y = ch_u.y0 + ch_u.reserve + ROW_MARGIN
    p = b.resistor_fold(ch1, ("XRF",), 8.5, y)
    fold_top = b.resistor_fold(ch1, ("XRQ", "XRD", "XRSN", "XRSP"), 64.0, y)

    # -- load capacitors, then the small capacitors and XRS above the small ones ----
    x = 0.0
    for name in LOAD_ROW:
        p = b.capacitor(ch1, name, x, 0.0)
        x = p.x0 + p.bbox[2] + CAP_GAP
        if name == "XC2":
            side = x
    right = x - CAP_GAP
    x = side
    for name in ("XCA", "XCD"):
        p = b.capacitor(ch1, name, x, 28.0)
        x = p.x0 + p.bbox[2] + CAP_GAP
    p = b.resistor_straight(ch1, "XRS", x, 34.0)
    right = max(right, p.x0 + p.bbox[2])

    # -- top row: the gain mirror and the remaining transistors ------------------------
    y = max(ch1.y0 + ch1.reserve, fold_top + ROW_MARGIN, 67.4 + 1.0) + ROW_MARGIN
    x = 0.0
    for name in MIRROR_ROW + OUTPUT_ROW:
        if name == OUTPUT_ROW[0]:
            x += 0.8
        p = b.mos(ch1, ch2, name, x, y)
        x = p.x0 + p.bbox[2] + UNIT_GAP
    right = max(right, x - UNIT_GAP)
    ch2.y0 = max(t.y_from for t in ch2.terminals if t.up) + ROW_MARGIN

    # -- routing ----------------------------------------------------------------------------
    strips = b.c.bridge_tap_squares()
    spans = {}
    for ch in b.channels:
        for net in {t.net for t in ch.terminals}:
            spans[net] = spans.get(net, 0) + 1
    trunk_nets = sorted(n for n, k in spans.items() if k > 1 or n in subckt.pins)
    spine_x = right + SPINE_GAP
    trunks = {
        net: spine_x + lc.TRUNK_WIDTH / 2 + i * lc.TRUNK_PITCH
        for i, net in enumerate(trunk_nets)
    }
    for ch in b.channels:
        if ch.top > ch.y0 + ch.reserve:
            raise lc.LayoutError(
                f"channel at y={ch.y0}: needs {ch.top - ch.y0:.2f} µm, reserved {ch.reserve}"
            )
    tracks = [ch.route(trunks) for ch in b.channels]
    spine = lc.Spine(b.c, spine_x)
    for ys in tracks:
        for net, y in ys.items():
            if net in trunks:
                spine.register(net, y)
    spine.route(trunk_nets, {p: ch2.top + PIN_MARGIN for p in subckt.pins})
    b.c.taps_bridged = strips
    # Last, so the boundary encloses everything drawn above.
    b.c.boundary = b.c.draw_placement_boundary()
    return b.c


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the pierce_osc_v3 top cell from the netlist."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="rebuild and compare with the committed GDS",
    )
    parser.add_argument("--netlist", default=str(NETLIST))
    parser.add_argument("--output", default=str(GDS))
    args = parser.parse_args(argv)
    try:
        subckt = parse_subckt(args.netlist, TOP)
    except ValueError as error:
        # A netlist this build cannot draw card for card is refused, not drawn in part.
        print(f"ERROR: {args.netlist}: {error}", file=sys.stderr)
        return 1
    composer = build(subckt)
    stream = composer.to_bytes()
    digest = hashlib.sha256(stream).hexdigest()
    if args.check:
        committed = Path(args.output).read_bytes()
        if stream == committed:
            print(f"{args.output}: rebuild is byte-identical (sha256 {digest})")
            return 0
        print(
            f"ERROR: {args.output} differs from a rebuild under this toolchain",
            file=sys.stderr,
        )
        return 1
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_bytes(stream)
    box = composer.boundary
    print(
        f"wrote {args.output}: sha256 {digest}, "
        f"placement boundary {box.width() * lc.DBU_UM:.2f} x {box.height() * lc.DBU_UM:.2f} µm, "
        f"{composer.taps_bridged} tap strips"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
