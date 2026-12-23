"""Compose a cell out of ``klt gen`` primitives and route it on Metal1 to Metal3.

Every device is a ``klt gen`` primitive (``mos_array``, ``res_array``,
``cap_array``) generated in-process by the same entry point the ``klt gen``
command calls, imported into one KLayout layout and instanced into the top
cell. Hand-drawn geometry is limited to what the primitives leave to the
composer: interconnect, the pin and net labels, the one fix the foundry
deck needs for the MOS primitives (:meth:`Composer.bridge_tap_squares`) and
the placement boundary (:meth:`Composer.draw_placement_boundary`), whose
keep-outs come from the spacing rules in :data:`KEEPOUT_RULES`.

Routing discipline (:class:`Channel`): one horizontal Metal2 track per net in
each channel between two device rows, reached by one vertical column per
terminal on the layer the terminal sits on. A column crosses tracks of other
nets without a via, so any track order is legal, and two columns of different
nets never share an x. Nets that appear in more than one channel, and the
pins, continue on a vertical Metal3 trunk in the spine beside the rows.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from itertools import pairwise

import klayout.db as kdb
import klayout_tools.gen as ktgen

DBU_UM = 0.001
PDK = "gf180mcuD"

COMP = (22, 0)
POLY = (30, 0)
PPLUS = (31, 0)
NPLUS = (32, 0)
CONTACT = (33, 0)
METAL1 = (34, 0)
VIA1 = (35, 0)
METAL2 = (36, 0)
METAL2_LABEL = (36, 10)
VIA2 = (38, 0)
VIA3 = (40, 0)
VIA4 = (41, 0)
METAL3 = (42, 0)
METAL3_LABEL = (42, 10)
METAL4 = (46, 0)
METAL5 = (81, 0)
PR_BOUNDARY = (0, 0)  # PR_bndry in the PDK's gf180mcu.lyp


@dataclass(frozen=True)
class SpacingRule:
    """The largest spacing the PDK asks between one drawn layer and unrelated geometry."""

    layer: tuple
    name: str
    rule: str  # the PDK's own rule id
    value_um: float
    to: str  # the unrelated geometry the spacing is measured to
    deck_file: str  # under libs.tech/klayout/tech/drc/rule_decks of the PDK
    cite: str  # the sentence in that file which states the value
    curated: str | None = None  # the same rule in the curated ``klt drc`` deck


def _metal(index, layer):
    return SpacingRule(
        layer,
        f"Metal{index}",
        f"M{index}.2a",
        0.23 if index == 1 else 0.28,
        f"unrelated Metal{index}",
        "metal.rb",
        f"{index} => {{ metal_drawn: 'metal{index}_drawn', min_width: "
        f"{0.23 if index == 1 else 0.28}, min_space: {0.23 if index == 1 else 0.28} }}",
        f"metal{index}.space.1",
    )


def _via(index, layer):
    return SpacingRule(
        layer,
        f"Via{index}",
        f"V{index}.2b",
        0.36,
        f"Via{index} of an unrelated 4x4 or larger array",
        "via.rb",
        "Space in 4x4 or larger #{METAL_MAP[idx][:via]} array : 0.36µm",
    )


#: Placement keep-outs. For every layer the macro draws, the largest spacing
#: the PDK's own DRC deck (``gf180mcu.drc``) requires between that layer and
#: unrelated geometry on a layer the macro draws, for the rules the macro's
#: geometry is subject to as drawn: 3.3 V devices, no DNWELL. On each side the
#: boundary lies this far beyond the macro's outermost shape of the layer, so
#: a neighbour may draw on the same layers right up to the boundary. The full
#: value is carried here; no margin inside the neighbour is assumed.
#: :data:`KEEPOUTS_NOT_INCLUDED` lists the rules a neighbour's own geometry
#: triggers, which the block that draws that geometry carries.
KEEPOUT_RULES = (
    SpacingRule(
        (21, 0),
        "Nwell",
        "NW.2b_LV",
        1.4,
        "an unrelated Nwell at a different potential",
        "nwell.rb",
        "NW.2b_LV : Min. Nwell Space (Outside DNWELL) [Different potential]: 1.4µm.",
    ),
    SpacingRule(
        (22, 0),
        "Comp",
        "PRES.3",
        0.6,
        "an unrelated Poly2 resistor",
        "pres.rb",
        "PRES.3 : Minimum space from Poly2 resistor to COMP: 0.6.um",
    ),
    SpacingRule(
        (30, 0),
        "Poly2",
        "PRES.4",
        0.6,
        "an unrelated Poly2 resistor, or unrelated Poly2 from this macro's resistors",
        "pres.rb",
        "PRES.4 : Minimum space from Poly2 resistor to unrelated Poly2: 0.6µm",
    ),
    SpacingRule(
        (31, 0),
        "Pplus",
        "PP.2",
        0.4,
        "unrelated Pplus",
        "pplus.rb",
        "PP.2 : min. pplus spacing : 0.4µm",
        "pplus.space.1",
    ),
    SpacingRule(
        (32, 0),
        "Nplus",
        "NP.2",
        0.4,
        "unrelated Nplus",
        "nplus.rb",
        "NP.2 : min. nplus spacing : 0.4µm",
        "nplus.space.1",
    ),
    SpacingRule(
        (33, 0),
        "Contact",
        "CO.2b",
        0.28,
        "a contact of an unrelated 4x4 or larger array",
        "contact.rb",
        "CO.2b : Space in 4x4 or larger contact array. : 0.28µm",
    ),
    _metal(1, METAL1),
    _via(1, VIA1),
    _metal(2, METAL2),
    _via(2, VIA2),
    _metal(3, METAL3),
    _via(3, VIA3),
    SpacingRule(
        METAL4,
        "Metal4",
        "MIMTM.1",
        1.2,
        "unrelated Metal4: a MiM bottom plate to routing or to another plate, either way round",
        "mim_b.rb",
        "MIMTM.1 : Minimum MiM bottom plate spacing to the bottom plate metal",
        "mim.space.1",
    ),
    _via(4, VIA4),
    SpacingRule(
        (49, 0),
        "SAB",
        "SB.2",
        0.42,
        "unrelated SAB",
        "sab.rb",
        "SB.2 : min. sab spacing : 0.42µm",
        "sab.space.1",
    ),
    SpacingRule(
        (62, 0),
        "RESISTOR",
        "HRES.1",
        0.4,
        "another high-poly-resistor marker",
        "hres.rb",
        "HRES.1 : Minimum space: 0.4µm",
    ),
    SpacingRule(
        (75, 0),
        "FuseTop",
        "MIMTM.6",
        0.6,
        "an unrelated MiM top plate",
        "mim_b.rb",
        "MIMTM.6 : Minimum spacing between unrelated top plates: 0.6µm",
    ),
    SpacingRule(
        METAL5,
        "Metal5",
        "MT.2a",
        0.46,
        "unrelated top metal on the gf180mcuD five-metal stack (11K)",
        "metaltop.rb",
        "MT.2a : min. metaltop spacing : 0.46µm",
    ),
)

#: Spacing rules that only a neighbour's geometry can trigger. The macro draws
#: none of these shapes, so its boundary does not carry them.
KEEPOUTS_NOT_INCLUDED = (
    ("NW.3", 3.1, "a neighbour's DNWELL to Nwell"),
    ("DF.18", 2.5, "a neighbour's DNWELL to PCOMP outside Nwell"),
    ("DF.19_LV", 3.2, "a neighbour's DNWELL to NCOMP outside Nwell"),
    ("NW.2b_MV", 1.7, "a neighbour's 5 V/6 V Nwell to Nwell"),
    ("DF.16_MV", 0.6, "a neighbour's 5 V/6 V Nwell to NCOMP outside Nwell"),
    ("M1.2b, M2.2b, M3.2b", 0.3, "a neighbour's Metal1 to Metal3 wider than 10 µm"),
    ("MT.2b", 0.6, "a neighbour's top metal with length and width over 10 µm"),
    ("PRES.9b", 20.0, "a neighbour's RES_MK mark larger than 15,000 µm² to RES_MK"),
)

SIDES = ("left", "bottom", "right", "top")


def side_values(box):
    """The four edges of a box as distances that grow outward, in ``SIDES`` order."""
    return (-box.left, -box.bottom, box.right, box.top)


def placement_keepouts(layout, top):
    """Per side, the keep-out :data:`KEEPOUT_RULES` requires beyond ``top``'s geometry.

    Returns ``(geometry box, {side: (keep-out in DBU, binding rule, inset in DBU)})``.
    The geometry box is every shape under ``top`` except the placement
    boundary itself. A rule's keep-out on a side is its value less the
    distance from that side of the geometry box to the layer's outermost
    shape; the side takes the largest. A side no rule reaches gets zero."""
    boundary = layout.find_layer(*PR_BOUNDARY)
    extents = {}
    geometry = kdb.Box()
    for index in layout.layer_indexes():
        if index == boundary:
            continue
        box = top.bbox_per_layer(index)
        if box.empty():
            continue
        info = layout.get_info(index)
        extents[(info.layer, info.datatype)] = box
        geometry += box
    if geometry.empty():
        raise LayoutError(f"{top.name} has no geometry to draw a boundary around")
    outer = side_values(geometry)
    keepouts = {}
    for i, side in enumerate(SIDES):
        best = (0, None, None)
        for rule in KEEPOUT_RULES:
            if rule.layer not in extents:
                continue
            inset = outer[i] - side_values(extents[rule.layer])[i]
            need = um(rule.value_um) - inset
            if need > best[0]:
                best = (need, rule, inset)
        keepouts[side] = best
    return geometry, keepouts


def boundary_box(geometry, keepouts):
    left, bottom, right, top = (keepouts[side][0] for side in SIDES)
    return kdb.Box(
        geometry.left - left,
        geometry.bottom - bottom,
        geometry.right + right,
        geometry.top + top,
    )

#: gf180mcu design rules this module's own geometry is sized against (the
#: ``klt drc`` decks remain the authority; these are the values it enforces).
M1_MIN = 0.23  # metal1.width.1 / metal1.space.1
M2_MIN = 0.28  # metal2..5 width and space
VIA_SIZE = 0.26  # via1..via4.width.1

COLUMN_WIDTH = 0.28  # Metal1 terminal column: 0.54 µm S/G/D pitch fits three
COLUMN_PITCH = 0.55  # two columns of different nets, centre to centre (gap 0.27)
TRACK_WIDTH = 0.42
TRACK_PITCH = 0.72  # track gap 0.30 µm against metal2.space.1 (0.28)
TRUNK_WIDTH = 0.42
TRUNK_PITCH = 0.8
PAD = 0.6  # Metal3 / Metal4 landing pad around a via


def um(value):
    """A micrometre value in database units, rounded to the nearest unit."""
    return round(value / DBU_UM)


class LayoutError(ValueError):
    """The floorplan cannot be routed as specified."""


@dataclass
class Placed:
    """One generated cell instanced into the top cell at its origin."""

    cell: kdb.Cell
    x0: float
    y0: float
    bbox: tuple  # x0, y0, x1, y1 relative to the cell origin, in µm
    ports: dict  # name -> (x, y, width) in top-cell micrometres


class Composer:
    """One top cell built from generated primitives plus drawn wiring."""

    def __init__(self, top_name: str, pdk: str = PDK):
        self.pdk = pdk
        self.layout = kdb.Layout()
        self.layout.dbu = DBU_UM
        self.top = self.layout.create_cell(top_name)
        self._serial = 0
        self.generated = 0

    # -- device generation ------------------------------------------------------

    def generate(self, generator: str, params: dict, tag: str):
        """Run ``klt gen`` for ``params`` and import the cell.

        Returns ``(cell_name, ports)`` with ``ports`` as ``name -> (x, y, width)``
        in the cell's own frame, exactly as the ``klt gen`` response reports them."""
        self._serial += 1
        name = f"{tag}_g{self._serial}"
        with tempfile.TemporaryDirectory(prefix="klt_gen_") as scratch:
            path = os.path.join(scratch, f"{name}.gds")
            response = ktgen.generate(
                {
                    "generator": generator,
                    "params": params,
                    "pdk": {"variant": self.pdk},
                    "options": {"cell_name": name, "output": path},
                }
            )
            self.layout.read(path)
        self.generated += 1
        ports = {
            p["name"]: (p["x_um"], p["y_um"], p["width_um"]) for p in response["ports"]
        }
        return name, ports

    def place(self, cell_name: str, ports: dict, left: float, y0: float) -> Placed:
        """Instance an imported cell with its bounding-box left edge at ``left``.

        ``ports`` are ``name -> (x, y, width)`` in the cell's own frame, as the
        ``klt gen`` response reports them; the returned ports are in top-cell
        micrometres. The cell origin lands wherever the primitive puts it
        relative to its own bounding box (a pfet's well pushes it negative)."""
        cell = self.layout.cell(cell_name)
        if cell is None:
            raise LayoutError(f"{cell_name} was not generated")
        box = cell.bbox()
        x0 = left - box.left * DBU_UM
        self.top.insert(kdb.CellInstArray(cell.cell_index(), kdb.Trans(um(x0), um(y0))))
        bbox = (
            box.left * DBU_UM,
            box.bottom * DBU_UM,
            box.right * DBU_UM,
            box.top * DBU_UM,
        )
        absolute = {key: (x0 + x, y0 + y, w) for key, (x, y, w) in ports.items()}
        return Placed(cell, x0, y0, bbox, absolute)

    # -- foundry-deck fix for the MOS primitives -------------------------------

    def bridge_tap_squares(self) -> int:
        """Join each MOS primitive's tap squares into continuous Comp strips.

        ``mos_array`` ties the body with 0.42 µm square taps spaced along the
        unit's perimeter. Each square is 0.1764 µm² of Comp, below the 0.2025
        µm² minimum Comp area of the PDK's own DRC deck (rule DF.9), which the
        curated ``klt drc`` deck does not model. For every perimeter side this
        draws one Comp strip spanning that side's squares, so they merge into
        one polygon, and one implant strip over the squares' implants. The
        strips only fill the gaps between squares the generator already drew:
        every strip edge is an edge an existing square already has, so no
        spacing to the device changes. Returns the number of strips drawn."""
        comp = self.layout.find_layer(*COMP)
        implants = [self.layout.find_layer(*layer) for layer in (PPLUS, NPLUS)]
        strips = 0
        for cell in self.layout.each_cell():
            if comp is None or not cell.shapes(comp).size():
                continue
            boxes = [shape.bbox() for shape in cell.shapes(comp).each()]
            area = DBU_UM * DBU_UM
            small = [b for b in boxes if b.area() * area < 0.2]
            large = [b for b in boxes if b.area() * area >= 0.2]
            if not small or not large:
                continue
            diffusion = kdb.Box()
            for box in large:
                diffusion += box
            tall = diffusion.height() > diffusion.width()
            long_axis = ("left", "right") if tall else ("bottom", "top")
            clusters = {}
            for box in small:
                on = {
                    "left": box.right <= diffusion.left,
                    "right": box.left >= diffusion.right,
                    "bottom": box.top <= diffusion.bottom,
                    "top": box.bottom >= diffusion.top,
                }
                sides = [side for side, yes in on.items() if yes]
                if not sides:
                    raise LayoutError(
                        f"{cell.name}: tap square {box} is not on the perimeter"
                    )
                for side in sides:
                    clusters.setdefault(side, []).append((box, len(sides) == 1))
            clusters = {
                side: [box for box, _ in members]
                for side, members in clusters.items()
                if side in long_axis or any(alone for _, alone in members)
            }
            for members in clusters.values():
                strip = kdb.Box()
                for box in members:
                    strip += box
                cell.shapes(comp).insert(strip)
                for implant in implants:
                    if implant is None:
                        continue
                    taps = [
                        shape.bbox()
                        for shape in cell.shapes(implant).each()
                        if shape.bbox().area() * area < 1.0
                        and any(shape.bbox().overlaps(member) for member in members)
                    ]
                    if taps:
                        cover = kdb.Box()
                        for box in taps:
                            cover += box
                        cell.shapes(implant).insert(cover)
                strips += 1
        return strips

    # -- drawing on the top cell --------------------------------------------------

    def _layer(self, layer):
        index = self.layout.find_layer(*layer)
        return index if index is not None else self.layout.layer(*layer)

    def box(self, layer, x0, y0, x1, y1):
        self.top.shapes(self._layer(layer)).insert(
            kdb.Box(um(x0), um(y0), um(x1), um(y1))
        )

    def square(self, layer, x, y, size):
        self.box(layer, x - size / 2, y - size / 2, x + size / 2, y + size / 2)

    def label(self, layer, x, y, text):
        self.top.shapes(self._layer(layer)).insert(
            kdb.Text(text, kdb.Trans(um(x), um(y)))
        )

    def draw_placement_boundary(self):
        """Draw the placement boundary directly in the top cell; call it last.

        One rectangle on ``PR_BOUNDARY`` around every shape under the top
        cell, grown on each side by the keep-out of :func:`placement_keepouts`.
        Returns the rectangle."""
        layer = self._layer(PR_BOUNDARY)
        if self.top.shapes(layer).size():
            raise LayoutError(f"{self.top.name} already has a placement boundary")
        box = boundary_box(*placement_keepouts(self.layout, self.top))
        self.top.shapes(layer).insert(box)
        return box

    # -- output -------------------------------------------------------------------

    def to_bytes(self) -> bytes:
        """The GDS stream with the timestamp fields fixed, so a rebuild is comparable."""
        options = kdb.SaveLayoutOptions()
        options.gds2_write_timestamps = False
        return self.layout.write_bytes(options)


@dataclass
class Terminal:
    net: str
    x: float
    y_from: float
    up: bool
    layer: tuple = METAL1
    width: float = COLUMN_WIDTH
    via: tuple = VIA1


@dataclass
class Channel:
    """The Metal2 tracks of one channel and the columns that reach them.

    ``y0`` is the channel's bottom edge. A terminal with ``up=True`` rises
    from a row below the channel; ``up=False`` descends from a row above."""

    composer: Composer
    y0: float | None  # bottom edge; None until the caller fixes it
    reserve: float  # height the floorplan left for this channel's tracks
    terminals: list = field(default_factory=list)
    track_y: dict = field(default_factory=dict)

    def add(self, net, x, y_from, up=True, **kwargs):
        self.terminals.append(Terminal(net, x, y_from, up, **kwargs))

    @property
    def top(self):
        nets = {t.net for t in self.terminals}
        return self.y0 + TRACK_WIDTH + TRACK_PITCH * max(len(nets) - 1, 0)

    def route(self, trunks: dict):
        """Draw every column, track and via; ``trunks`` maps a net to its spine x."""
        nets = sorted({t.net for t in self.terminals})
        self.track_y = {
            net: self.y0 + TRACK_WIDTH / 2 + i * TRACK_PITCH
            for i, net in enumerate(nets)
        }
        metal1 = sorted(
            (t for t in self.terminals if t.layer == METAL1), key=lambda t: t.x
        )
        for a, b in pairwise(metal1):
            if a.net != b.net and b.x - a.x < COLUMN_PITCH - 1e-9:
                raise LayoutError(
                    f"channel at y={self.y0:.2f}: columns {a.net}@{a.x:.3f} and {b.net}@{b.x:.3f} "
                    f"are closer than {COLUMN_PITCH} µm"
                )
        c = self.composer
        overhang = VIA_SIZE / 2 + 0.08  # the via sits inside the column it ends
        for t in self.terminals:
            y = self.track_y[t.net]
            if t.up:
                lo, hi = t.y_from, y + overhang
            else:
                lo, hi = y - overhang, t.y_from
            c.box(t.layer, t.x - t.width / 2, lo, t.x + t.width / 2, hi)
            c.square(t.via, t.x, y, VIA_SIZE)
        for net in nets:
            y = self.track_y[net]
            xs = [t.x for t in self.terminals if t.net == net]
            right = max(xs)
            if net in trunks:
                right = max(right, trunks[net])
                c.square(VIA2, trunks[net], y, VIA_SIZE)
            c.box(
                METAL2,
                min(xs) - TRACK_WIDTH / 2,
                y - TRACK_WIDTH / 2,
                right + TRACK_WIDTH / 2,
                y + TRACK_WIDTH / 2,
            )
            if net not in trunks:
                c.label(METAL2_LABEL, right - 0.25, y, net)
        return self.track_y


@dataclass
class Spine:
    """Vertical Metal3 trunks, one per net that spans channels or is a pin."""

    composer: Composer
    x0: float
    tracks: dict = field(default_factory=dict)  # net -> [track y, ...]
    pins: dict = field(default_factory=dict)  # net -> (x, y) of the pin label

    def register(self, net, y):
        self.tracks.setdefault(net, []).append(y)

    def route(self, order, pin_y):
        """Draw one trunk per net in ``order``; a net named in ``pin_y`` also gets a pad."""
        c = self.composer
        x = {}
        for i, net in enumerate(order):
            x[net] = self.x0 + TRUNK_WIDTH / 2 + i * TRUNK_PITCH
            ys = self.tracks[net]
            top = max(ys)
            if net in pin_y:
                top = max(top, pin_y[net])
                c.label(METAL3_LABEL, x[net], pin_y[net], net)
            else:
                c.label(METAL3_LABEL, x[net], top, net)
            c.box(
                METAL3,
                x[net] - TRUNK_WIDTH / 2,
                min(ys) - TRUNK_WIDTH / 2,
                x[net] + TRUNK_WIDTH / 2,
                top + TRUNK_WIDTH / 2,
            )
        return x
