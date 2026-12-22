# design/xschem

The xschem drawing of candidate v3 and the evidence that it is the committed
netlist. The reference is [`../netlist/pierce_osc_v3.spice`](../netlist/pierce_osc_v3.spice)
(SHA-256 `e50d8ff15d6ff3822f883fa9b4b035c38cbbdd8f39db8f974ea8fc4f95d23d1f`);
this directory only shows that the drawing netlists to it.

| File | What it is |
|---|---|
| [`pierce_osc_v3.sch`](pierce_osc_v3.sch) | The schematic, drawn with the gf180mcuD xschem symbols `nfet_03v3`, `pfet_03v3`, `ppolyf_u_1k` and `cap_mim_2f0fF`. Six ports in the order `VDD VSS XIN XOUT EN CLKOUT`. |
| [`pierce_osc_v3.sym`](pierce_osc_v3.sym) | Block symbol of the six-pin cell, for instantiating it in a testbench. |
| [`pierce_osc_v3.spice`](pierce_osc_v3.spice) | The committed headless export, an includable `.subckt` block. |
| [`compare_netlist.py`](compare_netlist.py) | The comparison: two SPICE subcircuits device for device. Stdlib only. |
| [`test_compare_netlist.py`](test_compare_netlist.py) | What CI runs: the agreement, the two planted controls, and that the committed reports are current. |
| [`comparison/`](comparison) | The committed comparison reports. |
| [`controls/`](controls) | Two copies of the export, each with one planted difference, and their reports. |

## Export

Recorded 2026-12-22 from the repository root, with the pinned `klt`
(`layout/toolchain.json`, commit `c3e630d28f19e0f309e8fe6709daf90b8f1cb6c2`,
klayout 0.30.14), xschem 3.4.7 and gf180mcuD at open_pdks
`f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`:

```sh
export PDK_ROOT="$HOME/.ciel"  # parent of gf180mcuD/ on the recorded host
klt netlist design/xschem/pierce_osc_v3.sch --pdk gf180mcuD \
  --rcfile "$PDK_ROOT/gf180mcuD/libs.tech/xschem/xschemrc" \
  --block --relative-paths --canonical-wrap --erc \
  -o design/xschem/pierce_osc_v3.spice
```

`--block` keeps the `.subckt`/`.ends` pair and drops the trailing `.end` so the
file can be `.include`d; `--relative-paths` and `--canonical-wrap` make the
bytes independent of the checkout path and of the host's line wrapping. The
committed file is byte-identical to a fresh run
(SHA-256 `6555f383639c20e6a096c1d88ad8cd7b934a9af8f777adb0bb885a33315b4435`).
To check the committed export, add `--check` to the command above and keep
`-o design/xschem/pierce_osc_v3.spice`. With `--erc` enabled, the check
reported `status: match` on 2026-12-22.

The installed `klt` on a shared host is not necessarily the pin. Check it with
`python3 layout/toolchain_pin.py check`, or run the pinned build in a
throwaway environment:

```sh
uv run --no-project --with "$(python3 layout/toolchain_pin.py install-spec)" \
  klt netlist design/xschem/pierce_osc_v3.sch ...
```

## How the drawing netlists to the reference

- **Devices.** The PDK symbols netlist `X` subcircuit calls with `nf`, `ad`,
  `as`, `pd`, `ps` parameters by default; the reference uses plain `M`
  devices with `w`, `l`, `m`, and `X` devices for the resistors and capacitors.
  Every instance therefore carries its own `format`: `@name @@D @@G @@S @@B
  @model w=@W l=@L m=@m` for the FETs, `@name @@P @@M @@B @model
  r_length=@L r_width=@W m=@m` for the resistors and `@name @@G @@B @model
  c_length=@L c_width=@W m=@m` for the capacitors. The `@@pin` form names the
  terminals in the reference's order, so the comparison is positional.
- **Models.** `model=` is set on every instance. The capacitors set
  `model=cap_mim_2f0_m4m5_noshield`, the reference's MIM, where the stock
  symbol defaults to `cap_mim_2f0fF`.
- **Pins.** The sheet and block symbol declare `VDD VSS XIN XOUT` bidirectional
  (`iopin`), `EN` input (`ipin`), and `CLKOUT` output (`opin`). The sheet
  lists those six ports in the exported `.subckt` order.
- **Nets.** Every node is a named net: ports, `lab_wire` labels on the
  cross-block signals and `VDD`/`VSS` labels on the supply pins. No
  xschem-generated `netN` name appears in the export. The power symbols
  `devices/vdd.sym` and `devices/gnd.sym` are not used: they are `global=true`
  and would add `.GLOBAL VDD` and `.GLOBAL VSS` cards the reference lacks.

## Comparison

```sh
python3 design/xschem/compare_netlist.py \
  design/netlist/pierce_osc_v3.spice design/xschem/pierce_osc_v3.spice
```

`compare_netlist.py` reads one `.subckt` from each file and compares the
name and pin order, the set of instances, and per instance the model, every
terminal in order and every parameter. Parameter names are case-insensitive
and values numeric with SPICE scale suffixes; `m` defaults to 1; device order
is ignored. Exit 0 is agreement, 1 a mismatch, 2 a file that is not one
subcircuit. A device card is read as `name node... model name=value...`; a
node or a model name placed after an assignment is also exit 2, because
ngspice rejects that card and there is then no circuit to compare.

The committed report is [`comparison/export_vs_reference.txt`](comparison/export_vs_reference.txt):
**`MATCH (40/40 devices equal)`**, with 14 `nfet_03v3`, 13 `pfet_03v3`, 6
`ppolyf_u_1k` and 7 `cap_mim_2f0_m4m5_noshield` on both sides and the pin order
`VDD VSS XIN XOUT EN CLKOUT`. The reference was not edited.

Two differences between the files are not circuit differences and are
reported here rather than hidden: the export states `m=1` on the 39 single
devices where the reference omits it, and it lists the devices in sheet order
rather than in the reference's order. Sorted and with `m=1` removed, the 40
device cards are textually identical.

## Planted differences

Each control is the committed export with one card changed, and each goes
through the same comparison on its own, so a caught size error cannot hide a
missed wiring error.

| Control | Planted difference | Report |
|---|---|---|
| [`controls/pierce_osc_v3_changed_dimension.spice`](controls/pierce_osc_v3_changed_dimension.spice) | `MGAINN` `w=96u` becomes `w=90u` | [`changed_dimension_vs_reference.txt`](comparison/changed_dimension_vs_reference.txt): `MISMATCH`, `w: reference 96u, export 90u` |
| [`controls/pierce_osc_v3_swapped_connection.spice`](controls/pierce_osc_v3_swapped_connection.spice) | `MSENSN sense sn VSS VSS` becomes `MSENSN sn sense VSS VSS`, the drain and gate of the NMOS sense device on the distinct nets `sense` and `sn` | [`swapped_connection_vs_reference.txt`](comparison/swapped_connection_vs_reference.txt): `MISMATCH`, terminals 1 and 2 differ |

Each control differs from the export in exactly one line and scores 39/40.
`test_compare_netlist.py` asserts both outcomes, and also that a reordered pin
list, a missing instance, an extra instance and a changed model are reported.

## CI

The `netlist-agreement` job in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)
runs the comparison and the tests on the two committed files. CI has no xschem
and no PDK, so it does not regenerate the export; a schematic edit without a
fresh export is caught by `klt netlist --check` on a host that has them.
