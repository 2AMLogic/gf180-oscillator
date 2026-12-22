# layout

Physical verification (DRC/LVS) and its tooling: the klt pin, the `pierce_osc_v3` top cell with its build, checks and committed reports, and the AREA and AREA-EFF measurement.

## klt pin

`toolchain.json` pins the klayout-tools build this repo verifies against: a VCS URL at one commit plus the commands it must expose. `toolchain_pin.py` is the one shared check of that pin — the capability list, the recorded commit and the installed `klt version --format json` identity — that every DRC, extraction and LVS runner calls before doing anything:

```
python3 layout/toolchain_pin.py check          # exit 0 clean, 1 on a violation, 2 on usage
python3 layout/toolchain_pin.py install-spec   # the validated install URL, for CI
```

## `pierce_osc_v3` top cell

`gds/pierce_osc_v3.gds` is the top cell for `design/netlist/pierce_osc_v3.spice` (SHA-256 `e50d8ff1…23d1f`, 40 devices, pins `VDD VSS XIN XOUT EN CLKOUT`). `CLKOUT` follows the netlist; the roadmap and the draft specification write `CLK_OUT` for the same pin. It is 216.42 × 121.72 µm of geometry. The AREA and AREA-EFF rows are measured on it by the next step, not here.

### Reproduce

Use the Python and the `klt` of the pinned build (the commands below assume that environment is first on `PATH`):

```sh
python3 layout/run_checks.py                 # rerun every check and compare with the committed record
python3 layout/run_checks.py --record DIR    # publish this run as a new record in DIR
python3 layout/run_checks.py --build ...     # rewrite the GDS first, then verify it
```

The runner does, in order, and stops at the first failure:

1. `python3 layout/toolchain_pin.py check`.
2. `build_pierce_osc_v3.py --check`: rebuild the cell in memory and compare bytes with the committed GDS.
3. `klt drc` with the curated `gf180mcu` deck: no violation (`reports/pierce_osc_v3.drc.json`).
4. `klt drc --engine both`: the PDK's own `gf180mcu.drc` on the same layout (`reports/pierce_osc_v3.drc-native.json`).
5. `klt lvs` against the committed netlist (`reports/pierce_osc_v3.lvs.json`).
6. Two planted defects through the same two functions (`reports/control-planted-*.json`).
7. `reports/pierce_osc_v3.identity.json`, which ties the reports to the netlist hash, the GDS hash and cell hash, the PDK variant and revision, the `klt` commit, both KLayout versions, the deck identities and the rerun commands, and lists every report of the run with its SHA-256.

**A run never writes into a record.** Every report of a run goes into a scratch directory of its own. Without `--record`, the runner compares the evidence with the committed record in `reports/` and discards the scratch directory. It names each difference and exits 1 if any evidence differs. A rerun, a run with `--skip-native-deck` and an interrupted run therefore leave `reports/` byte for byte as it was. `--record DIR` publishes a run instead: once every step has passed, its reports and its identity record move into `DIR` together, and `DIR` must be a new directory outside every existing record. For example, use `layout/reports-next` for a sibling of `layout/reports`. `reports/` was published that way, as one run. The runner and `test_pierce_osc_v3.py` refuse a directory whose files are not exactly the reports its identity record lists, at the hashes it lists, so reports of two runs cannot stand as one record. A later record goes into a new directory and states which record it supersedes and why ([`ROADMAP.md`](../ROADMAP.md): a recorded result is not deleted or overwritten).

To verify a newly published record, run the commands saved in its identity JSON under `rerun.drc_check` and `rerun.lvs_check` from the checkout root. Both commands use paths relative to that root and supply the layout and, for LVS, the reference netlist. This also works for archives outside the checkout. If you move the archive, set `archive` to its new directory and run these checks.

```sh
klt drc layout/gds/pierce_osc_v3.gds --check "$archive/pierce_osc_v3.drc.json"
klt lvs --check "$archive/pierce_osc_v3.lvs.json" --layout layout/gds/pierce_osc_v3.gds --reference design/netlist/pierce_osc_v3.spice
```

The runner needs the GF180 PDK (`klt pdk find --pdk gf180mcuD`) and, for step 4, a standalone `klayout` application of at least 0.30.9. Passing `--skip-native-deck` omits step 4. The runner excludes native-deck results from the comparison and records the caller’s choice in a partial record. The reports carry repository-relative paths. DRC reports record how the host resolved its PDK installation and when it synced it, and the native DRC report also embeds the deck's timestamped log. The runner compares the results in the identity records because report bytes can vary between runs. It compares builds by the GDS digest and cell hash. The recorded build message describes whether the runner wrote or checked the GDS. CI runs without the PDK or standalone KLayout. It re-hashes the committed DRC and LVS reports against the committed GDS and netlist (`klt drc --check`, `klt lvs --check`) and runs the hermetic tests (`test_pierce_osc_v3.py`); the DRC and LVS runs are repeated only where the PDK is installed.

### How it is built

`build_pierce_osc_v3.py` reads every dimension from the netlist (`netlist_devices.py`) and draws every device with a `klt gen` primitive, generated in-process: `mos_array` for a MOS, `res_array` (`flavor: 1k`, series, folded into rows) for a resistor and `cap_array` for a MiM capacitor. Nothing is retyped; the layout_compose module adds only wiring, labels, and one fix to the MOS primitives described under DRC. The build is deterministic: the GDS is written with fixed timestamps and a rebuild under the pinned toolchain is byte-identical.

The reader takes only the instance parameters the build draws: `w`, `l` and `m` on a MOS card, `r_length` and `r_width` on a resistor card, `c_length` and `c_width` on a capacitor card. Any other parameter on a card, a parameter assigned twice, and any statement outside the `.subckt` block stop the build with the line named, before anything is drawn. The PDK's resistor subcircuit also declares `dtemp`, `par` and `s`, and the capacitor's `dtemp` and `par`: `s=2` on the `XRS` card gives 12,353.66 Ω where the committed card gives 6,176.829 Ω (ngspice-47, typical corner, 1 V, 25 °C) and changes neither the drawn body nor the LVS compare, which reads the same `L` and `W`. Read as if `s` were absent, that card would rebuild the committed GDS and LVS would bind it to a netlist that simulates as a different circuit. A `.model` line beside the block that redefines a device does the same: with the reader ignoring it, the rebuild is byte-identical and LVS still reports a match.

- **MOS**: one unit per instance, in fingers no wider than 24 µm. The 40:1 gain mirror shares one 24 µm × 0.5 µm finger: `MN1` is 1 finger, `MN2` 4, `MGAINN` 40 (the netlist's `w=96u m=10`). `MGAINP` is 4 × 20 µm and `MLIM1`, `MLIM2` 2 × 20 µm; the other 22 instances are single fingers. Each unit straps its body taps and ties them to its bulk net, so every NMOS body extracts to `VSS` and every PMOS body to the well's tap on `VDD`.
- **Resistor**: one straight body per card at the netlist width, cut into equal series segments of at most 50 µm. `XRF` is 20 × 50 µm, `XRD`, `XRQ`, `XRSN` and `XRSP` are 4 × 50 µm each, `XRS` is one 12 µm body at 2 µm. The deck extracts one device per segment at the netlist width.
- **Capacitor**: one unit at the card's `c_length` × `c_width`. Card node 1 is the bottom plate (Metal4) and node 2 the top (Metal5), which is the terminal order the deck extracts. The bottom plate leaves through a Via3 on its edge; the top plate continues on Metal5 past the plate to a Metal4 landing that clears the virtual bottom plate by the 1.2 µm of `mim.space.1`.

**Floorplan.** Two rows of devices are stacked bottom to top between routing channels. The bottom band holds the two load capacitors with the fourteen small transistors, the resistor fold and their wiring beneath them: the bottom plate of a MiM capacitor is Metal4, so Metal1 to Metal3 wiring and devices under it are legal. Nothing shields them from the oscillator nodes: node 1 of the `XC1` and `XC2` cards is `XIN` and `XOUT`, which the build draws as the Metal4 bottom plate, and node 2 (`VSS`) is the Metal5 top plate above it. The devices and wiring beneath face the `XIN` and `XOUT` plates across the inter-metal dielectric, and their coupling to those two nodes is a parasitic the next step's extraction has to carry. The three smaller capacitors sit to the right of the load capacitors, and `XCA`, `XCD` and `XRS` above those, outside every plate. The top row holds the gain mirror (`MN1 MN2 MGAINN MN4 MN5 MCLIN MCLOUT`), then `MGAINP`, the limiters, the detector, the output devices and `MSTART`. Wiring is one Metal2 track per net in each channel, reached by one Metal1 column per terminal, with a via only where a terminal meets its own track. Nets that cross a channel, and the six pins, run on Metal3 trunks in a spine at the right edge; the pin labels sit on the trunks' top ends.

### Instances drawn as more than one leaf device

| Instance | Netlist card | Leaf devices | How it reduces |
| --- | --- | --- | --- |
| `MGAINN` | `w=96u l=0.5u m=10` | 40 fingers, 24 µm × 0.5 µm | 40 × 24 µm = 10 × 96 µm; `klt lvs` folds the fingers and the card's `m=10` expansion |
| `MN2` | `w=96u l=0.5u` | 4 fingers, 24 µm × 0.5 µm | 4 × 24 µm = 96 µm |
| `MGAINP` | `w=80u l=1u` | 4 fingers, 20 µm × 1 µm | 4 × 20 µm = 80 µm |
| `MLIM1`, `MLIM2` | `w=40u l=0.28u` | 2 fingers, 20 µm × 0.28 µm | 2 × 20 µm = 40 µm |
| `XRF` | `r_length=1000u r_width=1u` | 20 segments, 50 µm × 1 µm | 20 × 50 µm = 1000 µm |
| `XRD`, `XRQ`, `XRSN`, `XRSP` | `r_length=200u r_width=1u` | 4 segments, 50 µm × 1 µm | 4 × 50 µm = 200 µm |

The other 30 instances are one leaf device each. A segmented resistor has a contacted head at every segment end where the card models one device, so its extracted resistance differs from a single body's; the next step's extracted netlist carries that.

### The matched and extracted-critical structures

The [v3 disposition](../design/README.md#v3-disposition-for-layout) names three structures.

- **Reference resistor `XRS`** (`ns` to `VSS`). It is one straight 12 µm × 2 µm body at the netlist dimensions, with no bend and no series joint, so its extracted value carries no corner or head correction beyond the one the card already describes. Both terminals leave upward to the channel above the band; the extracted critical quantity is the resistance of the `ns` node, which the next step's extraction measures.
- **`XCA`:`XCD` divider** (`XIN`–`gd`–`VSS`). Both are square plates from the same generator at 11 µm and 16 µm, placed side by side on the same baseline in the same orientation, with the same plate-to-landing geometry and the same Metal3 column width, so the ratio depends on the plates and not on how either is wired. `XCQ`, the filter capacitor on `gd`'s node `gq`, sits in the same band.
- **40:1 gain mirror** (`MGAINN` against `MN1`, with `MN2` the source degeneration). All three use the same 24 µm × 0.5 µm finger and lie in one row in schematic order `MN1 MN2 MGAINN`, each with its own strapped body taps. The mirror ratio is a count of identical fingers: 1, 4 and 40.

### DRC

Two decks ran on the same GDS (`reports/pierce_osc_v3.identity.json` carries both identities).

- **Curated `gf180mcu` deck** (`sha256:7c0dac60…848c`; `released: false` says that this deck hash ships in no released `klayout-tools` version, the pin being a development build). 81 rules checked, no violation; no rule was skipped. 47 rules were inapplicable to this layout's geometry (45 with no applicable geometry, 2 with an empty checked region), each named with its reason in the report. The deck models a subset of the rule manual: the 210 rules it does not transcribe are listed in the report's `unmodeled_rules`, and its `comp.tap_distance.*` rules are approximations the report describes. The two label layers (`36/10`, `42/10`) carry no rule.
- **The PDK's own `gf180mcu.drc`** (`open_pdks f6eeac7`, variant `gf180mcuD`, `run_mode: deep`, 177 rule decks started) through the standalone `klayout` application (0.30.12 here; the pin was tested with the 0.30.14 Python package). It reports seven findings, all of them waived by name: `DCF.1b`, `M1.4`, `M2.4`, `M3.4`, `M5.4`, `MT.3` and `PL.8` are coverage rules over the whole die, which dummy fill satisfies at chip assembly; a macro is measured without fill. Each of the seven covers the whole cell and nothing else. The runner fails if the native deck reports any other rule.

The `mos_array` primitive ties the body with 0.42 µm square taps, each 0.1764 µm² of Comp, under the 0.2025 µm² minimum of rule DF.9. The curated deck does not model DF.9; the native deck reports each square. The build draws one Comp strip and one implant strip along each tapped side of every MOS unit so the squares merge into one polygon, which is why the native deck reports no DF.9. Filed upstream as klayout-tools#10166.

`res_array` with `series` and an even `rows` ends on the top-left, on the top-right for an odd count; the build reads the port position and routes each end accordingly. The extracted capacitor card carries floating-point noise in `c_length` and `c_width` (`63.300001U` for a 63.3 µm plate), filed as klayout-tools#10526; LVS compares the capacitor's area and perimeter instead.

### LVS

`klt lvs` extracts the GDS with the curated deck (`poly_res: 1k`, `mim_cap: cap_mim_2f0_m4m5_noshield`, both the deck defaults) and compares it with the committed netlist, which is the reference unchanged. The reference is read in the `subckt-call` form with the `gf180mcu` device map: that conversion is `klt lvs`'s own, in memory. It rewrites each `X` card to a plain element with the card's `r_length`, `r_width`, `c_length` and `c_width`, maps each `M` card's model to the deck's device class and flavour, and expands `MGAINN`'s `m=10` into ten parallel cards. No derived reference file exists and the committed netlist is not modified.

Result: `status: match`, 40 devices on each side and 40 matched, 18 nets on each side and 18 matched, 6 pins on each side and 6 paired by name (`VDD VSS XIN XOUT EN CLKOUT`), every MOS body verified against drawn taps. The options in force and why each is set:

| Option | Value | Reason |
| --- | --- | --- |
| `combine_devices` | `true` | folds the fingers of the folded MOS units and the segments of the folded resistors on the layout side, and the `m=10` expansion on the reference side, so each netlist instance pairs as one device |
| `compare_mos_flavour` | `true` | a 3.3 V card pairs only with a 3.3 V device |
| `anchor_top_level_pins` | `true` | each pin is asserted against the same-named reference pin |
| `strict_top_level_pin_count` | `true` | a pin-count difference is a mismatch |
| `compare_parameters` | resistor `L, W`; capacitor `A, P` | adds the resistor and capacitor geometry to the compare; by default KLayout compares only the primary `R` and `C` |
| `parameter_tolerance` | none | exact compare |

What the match does and does not show:

- MOS `L` and `W` are compared exactly for all 27 instances. `AS`, `AD`, `PS`, `PD` are secondary parameters and are not compared.
- Resistor `L` and `W` and capacitor `A` and `P` are compared exactly for all 13 instances. The resistance and capacitance are not compared: the reference conversion has no sheet-resistance or cap-density data and leaves `R` and `C` as zero placeholders (`device.placeholder_value`, `device.parameter_excluded`). They are functions of the compared geometry under the deck's flavour constants. The resistor's derived `A` and `P` are secondary and not compared (`device.geometry_not_compared`).
- An instance parameter the reference conversion does not map is dropped from the reference with no finding: `s=2`, `par=2` and a name no model defines each leave the report unchanged, while `m=2` on a resistor card is refused (klayout-tools#10538). The match alone therefore does not show that a card carries no such parameter. `netlist_devices.py` refuses every one of them, and the runner's build step reads the netlist with it before LVS runs.
- `topology`: the deck registers a `bjt` class that neither side uses. `topology.top_level_pins_anchored` records the six anchored pins.
- The report's `net_correspondence` lists the six pins with `pin: true`, `layout` and `reference` names equal.

### Controls

`run_checks.py` plants two defects in copies of the GDS and runs them through the same `klt drc` and `klt lvs` calls as the real checks:

- two Metal1 squares 0.10 µm apart above the cell: reported as `metal1.space.1` (`reports/control-planted-drc-violation.drc.json`);
- one Via1 where the Metal1 column of one net crosses the Metal2 track of another: reported as a `net.merged` mismatch (`reports/control-planted-lvs-mismatch.lvs.json`).

## Measure AREA and AREA-EFF

Run the measurement in the Python environment containing the pinned toolchain
and its `klayout.db` package. From the repository root, use

```sh
python3 layout/toolchain_pin.py check
python3 layout/measure_area.py macro.gds selection.json
```

The selection binds the device mapping to the bytes of one GDS revision.
Populate it from the LVS correspondence for the verified top cell. The
following example selects one MOS. Replace the digest with the SHA-256 of
the GDS file.

```json
{
  "kind": "dut",
  "gds_sha256": "<64 hex digits>",
  "top": "OSC",
  "boundary_layer": [100, 0],
  "instances": [
    {"path": [[2, 0], [0, 1]], "master": "NFET", "device_class": "mos", "lvs_device": "M7"}
  ]
}
```

- **Placement boundary.** Supply the GDS layer and datatype of a single
  axis-aligned rectangle drawn directly in the top cell. Choose its edges to
  include the required keep-outs and draw any keep-out geometry needed for
  the enclosure check in the GDS. The command checks geometry on every
  layer, including unselected hierarchy, before measuring width × height.
- **Placement path.** Starting in the named top, each pair gives the
  zero-based index in the parent cell’s KLayout `each_inst()` iterator and
  the zero-based member in that instance’s `cell_inst.each_cplx_trans()`.
  Use member 0 for a single reference. The example follows the third
  reference in OSC and takes the second array member of its first child
  reference. Resolve paths on the archived GDS using the same reader.
  Each path must be unique and end at the named master.
- **Device selection.** List LVS-corresponding functional leaves as `mos`,
  `resistor` or `capacitor`. Use `lvs_device` to archive the optional LVS
  name. Unselected instances contribute zero. Explicit entries classed as
  `dummy`, `filler`, `routing` or `isolation` appear in the report with
  `included: false`. The measurement clips each functional device's placed
  bounding box to the boundary, merges overlaps and divides the union area by AREA.

The JSON report on stdout includes the GDS digest, spec revision, boundary
dimensions and each placement’s box in top-cell DBU, ordered
`[left, bottom, right, top]`. AREA and AREA-EFF each have a verdict. Exit 0
means both rows pass, exit 1 means a completed measurement failed at least
one row, and exit 2 reports an input or geometry error on stderr with no
measurement. Archive the report with its GDS and selection. The proposed
limits are ≤ 0.030 mm² (stretch ≤ 0.015 mm²) and ≥ 40% utilization.
[Pinned physical acceptance rows](https://github.com/2AMLogic/gf180-oscillator/blob/e51a57f9da62018831ea4e4aaf22edb74a09bea8/spec/target-spec.md#physical-acceptance)

### Reproduce the failure controls

The generator writes synthetic GDS files and matching selections marked
`"kind": "control"`. Run the same measurement on each pair. Both measurement
commands should exit 1.

```sh
controls=$(mktemp -d)
python3 layout/area_controls.py "$controls"
python3 layout/measure_area.py "$controls/oversize.gds" "$controls/oversize.json"
python3 layout/measure_area.py "$controls/underused.gds" "$controls/underused.json"
```

| Control | Boundary (µm) | AREA (mm²) | Device union (mm²) | AREA-EFF |
| --- | --- | --- | --- | --- |
| oversize | 200 × 160 | 0.032, fail | 0.015 | 46.875%, pass |
| underused | 250 × 100 | 0.025, pass | 0.009 | 36%, fail |

Run `python3 -m unittest discover -s layout -p 'test_measure_area.py' -v`
for the PDK-free control and edge-case assertions used in CI.
