# layout

Physical verification (DRC/LVS), the supply electrical-rule check, extraction and their tooling: the klt pin, the `pierce_osc_v3` top cell with its build, placement boundary, checks, extracted netlist and committed records, and the AREA and AREA-EFF measurement.

## klt pin

`toolchain.json` pins the klayout-tools build this repo verifies against: a VCS URL at one commit plus the commands it must expose. `toolchain_pin.py` is the one shared check of that pin — the capability list, the recorded commit and the installed `klt version --format json` identity — that every DRC, extraction and LVS runner calls before doing anything:

```
python3 layout/toolchain_pin.py check          # exit 0 clean, 1 on a violation, 2 on usage
python3 layout/toolchain_pin.py install-spec   # the validated install URL, for CI
```

## `pierce_osc_v3` top cell

`gds/pierce_osc_v3.gds` is the top cell for `design/netlist/pierce_osc_v3.spice` (SHA-256 `e50d8ff1…23d1f`, 40 devices, pins `VDD VSS XIN XOUT EN CLKOUT`). `CLKOUT` follows the netlist; the roadmap and the draft specification write `CLK_OUT` for the same pin. It is 216.42 × 121.72 µm of geometry inside a 217.90 × 123.39 µm [placement boundary](#placement-boundary), on which [AREA and AREA-EFF](#area-and-area-eff-on-the-top-cell) are measured.

The current record, `reports-r4/`, contains both DRC runs, LVS, the supply electrical-rule check, the planted controls, the extracted netlist, the instance selection and the area measurements for GDS `988f94da…4859`. It supersedes `reports-r3/` on the same GDS: every step of that record is rerun and agrees with it, and the supply check with its reports is added ([Supply electrical-rule check](#supply-electrical-rule-check)). `reports-r3/` superseded `reports-r2/` on the same GDS; that run corrected the top-metal and high-resistor spacing rules, verifies connectivity before summing resistor lengths, and measures total drawn overlap beneath each load plate. LVS and both extractions explicitly select the GF180MCU-D 11K top metal. The extracted netlist has the same SHA-256 in the three runs.

The first record, `reports/`, describes the earlier GDS (`864c557c…be19`) before the placement boundary was drawn. Each subsequent identity record gives its predecessor, the SHA-256 of that identity and the reason for supersession. CI checks the reports and hashes along this chain.

### Reproduce

Use the Python and the `klt` of the pinned build (the commands below assume that environment is first on `PATH`):

```sh
python3 layout/run_checks.py                 # rerun every step and compare with the committed record
python3 layout/run_checks.py --record DIR --supersedes OLD --reason TEXT   # publish this run as a new record
python3 layout/run_checks.py --build ...     # rewrite the GDS first, then verify it
python3 layout/run_checks.py --check-record  # no PDK: the committed GDS, netlist, supply spec and record are one revision
```

The runner does, in order, and stops at the first failure:

1. `python3 layout/toolchain_pin.py check`.
2. `build_pierce_osc_v3.py --check`: rebuild the cell in memory and compare bytes with the committed GDS.
3. The placement boundary drawn in the GDS is the one the keep-out table gives for that GDS's geometry, and every rule of the table stands in the installed PDK rule deck ([Placement boundary](#placement-boundary)).
4. `klt drc` with the curated `gf180mcu` deck: no violation (`pierce_osc_v3.drc.json`).
5. `klt drc --engine both`: the PDK's own `gf180mcu.drc` on the same layout (`pierce_osc_v3.drc-native.json`).
6. `klt lvs` against the committed netlist (`pierce_osc_v3.lvs.json`).
7. Planted defects through the same functions: a DRC violation, an LVS mismatch, and a neighbour's shapes at the boundary and one grid step inside it (`control-planted-*.json`, `control-neighbour-*.drc.json`).
8. `klt erc` against `erc-supply-spec.json` ([Supply electrical-rule check](#supply-electrical-rule-check)): `VDD` and `VSS` are each one island in the drawn conductors, they are not shorted, and every declared tap is checked and ties its well, or the substrate, to its net (`pierce_osc_v3.erc.json`). The step gates on `erc_status`. The antenna ratios of the same report are recorded and not gated. A planted supply short and two removed ties must each be reported by the same spec (`control-planted-supply-short.erc.json`, `control-removed-*-tie.erc.json`).
9. `klt extract --parasitics`: the extracted netlist and its report (`pierce_osc_v3.pex.spice`, `pierce_osc_v3.extract.json`), with every extracted device bound to its netlist card (`extraction.py`). A second `klt extract --resistance-graph` run writes no netlist and solves the terminal-to-terminal resistance on four critical nets (`pierce_osc_v3.resistance-graph.json`).
10. AREA and AREA-EFF: the instance selection that binding gives (`pierce_osc_v3.selection.json`), measured by `measure_area.py` (`pierce_osc_v3.area.json`), and the two failure controls through the same command (`control-area-*.area.json`). A failing row is recorded as failed and does not stop the run; a control that does not fail its own row does.
11. One nominal-N AC deck of `sim/harness/dut.py` in ngspice with the extracted netlist as its DUT (`pex-ac_N_tt_25c_3.30v.*`), recorded as an observation.
12. `pierce_osc_v3.identity.json`, which ties the reports to the netlist hash, the GDS hash and cell hash, the supply spec hash, the boundary, the PDK variant and revision, the `klt` commit, both KLayout versions, the deck identities and the rerun commands, names the record it supersedes, and lists every report of the run with its SHA-256.

**A run never writes into a record.** Every report of a run goes into a scratch directory of its own. Without `--record`, the runner compares the evidence with the committed record in `reports-r4/` and discards the scratch directory. It names each difference and exits 1 if any evidence differs. A rerun, a run that skips a step and an interrupted run therefore leave the record byte for byte as it was. `--record DIR` publishes a run instead: once every step has passed, its reports and its identity record move into `DIR` together, and `DIR` must be a new directory outside every existing record. `--supersedes OLD --reason TEXT` names the record the new one replaces and why. The two flags go together and only with `--record`; the earlier record must be intact, and it is read and never written. `reports-r4/` was published that way, as one run. The runner and `test_pierce_osc_v3.py` refuse a directory whose files are not exactly the reports its identity record lists, at the hashes it lists, so reports of two runs cannot stand as one record ([`ROADMAP.md`](../ROADMAP.md): a recorded result is not deleted or overwritten).

To verify a published record, run the commands saved in its identity JSON under `rerun.drc_check`, `rerun.lvs_check`, `rerun.erc_check`, `rerun.extract_check` and `rerun.record_check` from the checkout root. They use paths relative to that root and supply the layout and, for LVS, the reference netlist. This also works for archives outside the checkout, except for the ERC report: `klt erc --check` takes no input path. It reads the spec relative to the working directory and the layout relative to the repository the report sits in (klayout-tools#10218), so a copy outside every repository reports `drifted`. Run it on the committed report, as CI does; `--check-record` covers an archived copy. If you move the archive, set `archive` to its new directory and run these checks.

```sh
klt drc layout/gds/pierce_osc_v3.gds --check "$archive/pierce_osc_v3.drc.json"
klt lvs --check "$archive/pierce_osc_v3.lvs.json" --layout layout/gds/pierce_osc_v3.gds --reference design/netlist/pierce_osc_v3.spice
klt erc --check layout/reports-r4/pierce_osc_v3.erc.json
klt extract layout/gds/pierce_osc_v3.gds --check "$archive/pierce_osc_v3.extract.json"
python3 layout/run_checks.py --check-record "$archive"
```

`klt extract --check` re-hashes the layout and the deck, not the netlist the run wrote (klayout-tools#10569). `--check-record` covers that and the rest of the record without the PDK or the `klt` executable. It holds the committed GDS and reference netlist against the hashes in the identity record and in the DRC, native-deck DRC, LVS, extraction and resistance-graph reports; the committed supply spec against the hash in the ERC report, whose supply conditions are graded again on the committed report and whose summary in the identity record is derived again from it; the extracted netlist against the hash in its report; the selection against the one the extraction and LVS reports give; the area report against a fresh measurement of the committed GDS; the observation deck against the extracted netlist it must contain; and the superseded record against the hash recorded for it. It names each disagreement and exits 1.

The runner needs the GF180 PDK (`klt pdk find --pdk gf180mcuD`), for step 5 a standalone `klayout` application of at least 0.30.9, and for step 11 `ngspice`. `--skip-native-deck` omits step 5 and `--skip-observation` step 11. The runner then excludes those results from the comparison and records the caller’s choice in a partial record. The reports carry repository-relative paths. DRC reports record how the host resolved its PDK installation and when it synced it, and the native DRC report also embeds the deck's timestamped log. The runner compares the results in the identity records because report bytes can vary between runs. It compares builds by the GDS digest and cell hash, and the extracted netlist by its normalized hash, its parasitic totals and its critical nets. The recorded build message describes whether the runner wrote or checked the GDS.

CI runs without the PDK, standalone KLayout or ngspice. It re-hashes the committed DRC, LVS and extraction reports against the committed GDS and netlist (`klt drc --check`, `klt lvs --check`, `klt extract --check`) and the committed ERC report against the committed GDS, supply spec and deck (`klt erc --check`), runs `run_checks.py --check-record` and runs the hermetic tests (`test_pierce_osc_v3.py`). It therefore fails when the committed GDS, the reference netlist, the supply spec, the DRC, LVS and ERC reports, the extracted netlist and the area record no longer describe the same revision. The DRC, LVS, ERC and extraction runs are repeated only where the PDK is installed.

### How it is built

`build_pierce_osc_v3.py` reads every dimension from the netlist (`netlist_devices.py`) and draws every device with a `klt gen` primitive, generated in-process: `mos_array` for a MOS, `res_array` (`flavor: 1k`, series, folded into rows) for a resistor and `cap_array` for a MiM capacitor. Nothing is retyped; the layout_compose module adds only wiring, labels, and one fix to the MOS primitives described under DRC. The build is deterministic: the GDS is written with fixed timestamps and a rebuild under the pinned toolchain is byte-identical.

The reader takes only the instance parameters the build draws: `w`, `l` and `m` on a MOS card, `r_length` and `r_width` on a resistor card, `c_length` and `c_width` on a capacitor card. Any other parameter on a card, a parameter assigned twice, and any statement outside the `.subckt` block stop the build with the line named, before anything is drawn. The PDK's resistor subcircuit also declares `dtemp`, `par` and `s`, and the capacitor's `dtemp` and `par`: `s=2` on the `XRS` card gives 12,353.66 Ω where the committed card gives 6,176.829 Ω (ngspice-47, typical corner, 1 V, 25 °C) and changes neither the drawn body nor the LVS compare, which reads the same `L` and `W`. Read as if `s` were absent, that card would rebuild the committed GDS and LVS would bind it to a netlist that simulates as a different circuit. A `.model` line beside the block that redefines a device does the same: with the reader ignoring it, the rebuild is byte-identical and LVS still reports a match.

- **MOS**: one unit per instance, in fingers no wider than 24 µm. The 40:1 gain mirror shares one 24 µm × 0.5 µm finger: `MN1` is 1 finger, `MN2` 4, `MGAINN` 40 (the netlist's `w=96u m=10`). `MGAINP` is 4 × 20 µm and `MLIM1`, `MLIM2` 2 × 20 µm; the other 22 instances are single fingers. Each unit straps its body taps and ties them to its bulk net, so every NMOS body extracts to `VSS` and every PMOS body to the well's tap on `VDD`.
- **Resistor**: one straight body per card at the netlist width, cut into equal series segments of at most 50 µm. `XRF` is 20 × 50 µm, `XRD`, `XRQ`, `XRSN` and `XRSP` are 4 × 50 µm each, `XRS` is one 12 µm body at 2 µm. The deck extracts one device per segment at the netlist width.
- **Capacitor**: one unit at the card's `c_length` × `c_width`. Card node 1 is the bottom plate (Metal4) and node 2 the top (Metal5), which is the terminal order the deck extracts. The bottom plate leaves through a Via3 on its edge; the top plate continues on Metal5 past the plate to a Metal4 landing that clears the virtual bottom plate by the 1.2 µm of `mim.space.1`.

**Floorplan.** Two rows of devices are stacked bottom to top between routing channels. The bottom band holds the two load capacitors with the fourteen small transistors, the resistor fold and their wiring beneath them: the bottom plate of a MiM capacitor is Metal4, so Metal1 to Metal3 wiring and devices under it are legal. Nothing shields them from the oscillator nodes: node 1 of the `XC1` and `XC2` cards is `XIN` and `XOUT`, which the build draws as the Metal4 bottom plate, and node 2 (`VSS`) is the Metal5 top plate above it. The devices and wiring beneath face the `XIN` and `XOUT` plates across the inter-metal dielectric, and their coupling to those two nodes is a parasitic the extracted netlist of this record does not carry ([Extracted netlist](#extracted-netlist)). The three smaller capacitors sit to the right of the load capacitors, and `XCA`, `XCD` and `XRS` above those, outside every plate. The top row holds the gain mirror (`MN1 MN2 MGAINN MN4 MN5 MCLIN MCLOUT`), then `MGAINP`, the limiters, the detector, the output devices and `MSTART`. Wiring is one Metal2 track per net in each channel, reached by one Metal1 column per terminal, with a via only where a terminal meets its own track. Nets that cross a channel, and the six pins, run on Metal3 trunks in a spine at the right edge; the pin labels sit on the trunks' top ends.

### Instances drawn as more than one leaf device

| Instance | Netlist card | Leaf devices | How it reduces |
| --- | --- | --- | --- |
| `MGAINN` | `w=96u l=0.5u m=10` | 40 fingers, 24 µm × 0.5 µm | 40 × 24 µm = 10 × 96 µm; `klt lvs` folds the fingers and the card's `m=10` expansion |
| `MN2` | `w=96u l=0.5u` | 4 fingers, 24 µm × 0.5 µm | 4 × 24 µm = 96 µm |
| `MGAINP` | `w=80u l=1u` | 4 fingers, 20 µm × 1 µm | 4 × 20 µm = 80 µm |
| `MLIM1`, `MLIM2` | `w=40u l=0.28u` | 2 fingers, 20 µm × 0.28 µm | 2 × 20 µm = 40 µm |
| `XRF` | `r_length=1000u r_width=1u` | 20 segments, 50 µm × 1 µm | 20 × 50 µm = 1000 µm |
| `XRD`, `XRQ`, `XRSN`, `XRSP` | `r_length=200u r_width=1u` | 4 segments, 50 µm × 1 µm | 4 × 50 µm = 200 µm |

The other 30 instances are one leaf device each. A segmented resistor has a contacted head at every segment end where the card models one device, so its extracted resistance differs from a single body's; the [extracted netlist](#extracted-netlist) carries that as one card per segment.

### The matched and extracted-critical structures

The [v3 disposition](../design/README.md#v3-disposition-for-layout) names three structures.

- **Reference resistor `XRS`** (`ns` to `VSS`). It is one straight 12 µm × 2 µm body at the netlist dimensions, with no bend and no series joint, so its extracted value carries no corner or head correction beyond the one the card already describes. Both terminals leave upward to the channel above the band; the extracted critical quantity is the resistance of the `ns` node, reported under [Extracted netlist](#extracted-netlist).
- **`XCA`:`XCD` divider** (`XIN`–`gd`–`VSS`). Both are square plates from the same generator at 11 µm and 16 µm, placed side by side on the same baseline in the same orientation, with the same plate-to-landing geometry and the same Metal3 column width, so the ratio depends on the plates and not on how either is wired. `XCQ`, the filter capacitor on `gd`'s node `gq`, sits in the same band.
- **40:1 gain mirror** (`MGAINN` against `MN1`, with `MN2` the source degeneration). All three use the same 24 µm × 0.5 µm finger and lie in one row in schematic order `MN1 MN2 MGAINN`, each with its own strapped body taps. The mirror ratio is a count of identical fingers: 1, 4 and 40.

### Placement boundary

`build_pierce_osc_v3.py` draws one axis-aligned rectangle directly in `pierce_osc_v3` on `PR_bndry` (GDS `0/0`), last, after everything else is placed: (−1.200, −2.620) to (216.700, 120.770) µm, 217.90 × 123.39 µm. It encloses all geometry of the cell, which spans (0, −1.230) to (216.420, 120.490) µm, and on each side the keep-out below, so a neighbour may draw on the same layers right up to the boundary without a spacing violation against this macro. AREA is the area of this rectangle.

On each side the keep-out is the largest, over the layers the macro draws, of the layer's spacing rule less the distance from that side of the geometry to the layer's outermost shape (`KEEPOUT_RULES` and `placement_keepouts` in `layout_compose.py`). The full rule value is carried; no margin inside the neighbour is assumed.

| Side | Keep-out | Rule | Binding layer | Keeps apart | Source in the PDK's `gf180mcu.drc` rule decks |
| --- | --- | --- | --- | --- | --- |
| left | 1.200 µm | `MIMTM.1`, 1.2 µm | Metal4, at the geometry's edge | a MiM bottom plate and unrelated Metal4, either way round | `mim_b.rb`: "MIMTM.1 : Minimum MiM bottom plate spacing to the bottom plate metal" |
| bottom | 1.390 µm | `NW.2b_LV`, 1.4 µm | Nwell, 0.010 µm inside the geometry's edge | Nwell and an unrelated Nwell at a different potential | `nwell.rb`: "NW.2b_LV : Min. Nwell Space (Outside DNWELL) [Different potential]: 1.4µm." |
| right | 0.280 µm | `M2.2a`, 0.28 µm | Metal2, at the geometry's edge | unrelated Metal2 | `metal.rb`: `2 => { metal_drawn: 'metal2_drawn', min_width: 0.28, min_space: 0.28 }` |
| top | 0.280 µm | `M3.2a`, 0.28 µm | Metal3, at the geometry's edge | unrelated Metal3 | `metal.rb`: `3 => { metal_drawn: 'metal3_drawn', min_width: 0.28, min_space: 0.28 }` |

The table the four sides are taken from has one rule for each of the 18 layers with applicable spacing rules, the largest the PDK's deck requires between that layer and unrelated geometry for 3.3 V devices without DNWELL:

| Layer | Rule | Spacing | Layer | Rule | Spacing |
| --- | --- | --- | --- | --- | --- |
| Nwell | `NW.2b_LV` | 1.4 µm | Via2 | `V2.2b` | 0.36 µm |
| Comp | `PRES.3` | 0.6 µm | Metal3 | `M3.2a` | 0.28 µm |
| Poly2 | `PRES.4` | 0.6 µm | Via3 | `V3.2b` | 0.36 µm |
| Pplus | `PP.2` | 0.4 µm | Metal4 | `MIMTM.1` | 1.2 µm |
| Nplus | `NP.2` | 0.4 µm | Via4 | `V4.2b` | 0.36 µm |
| Contact | `CO.2b` | 0.28 µm | SAB | `SB.2` | 0.42 µm |
| Metal1 | `M1.2a` | 0.23 µm | FuseTop | `MIMTM.6` | 0.6 µm |
| Via1 | `V1.2b` | 0.36 µm | Metal5 (top, 81/0) | `MT.2a` | 0.46 µm |
| Metal2 | `M2.2a` | 0.28 µm | RESISTOR (62/0) | `HRES.1` | 0.4 µm |

The native deck treats layer 81/0 as top metal on this five-metal stack. All seven merged shapes on it are 0.46 µm wide. Their minimum spacing is 0.46 µm under `MT.2a` in `metaltop.rb`. The 0.60 µm wide-metal rule `MT.2b` applies when a neighbour supplies wide top metal. On 62/0, `HRES.1` in `hres.rb` requires 0.4 µm between markers that identify high-poly resistors. In scratch copies of the GDS, a 0.455 µm gap between narrow top-metal strips triggered `MT.2a`, and a 0.395 µm gap between high-resistor markers triggered `HRES.1`. At 0.460 µm and 0.400 µm respectively, both findings cleared. A 12 µm square of top metal beside a narrow strip triggered `MT.2b` at 0.595 µm.

Step 3 of the runner recomputes the boundary from the committed GDS and this table and fails if the drawn rectangle is any other. It finds each rule's sentence in the rule deck file of the installed PDK (`libs.tech/klayout/tech/drc/rule_decks/`), records the SHA-256 of the eleven files it read, and holds the seven rules the curated deck also models against the value `klt deck rules` gives. The identity record carries the table, the four sides and those hashes under `boundary`.

**Not included.** The following spacing rules can only be triggered by shapes this macro does not draw, so the block that draws them carries the spacing: a neighbour's DNWELL (`NW.3` 3.1 µm to Nwell, `DF.18` 2.5 µm and `DF.19_LV` 3.2 µm to PCOMP and NCOMP outside Nwell), a neighbour's 5 V/6 V Nwell (`NW.2b_MV` 1.7 µm, `DF.16_MV` 0.6 µm), a neighbour's Metal1 to Metal3 wider than 10 µm (`M1.2b`, `M2.2b`, `M3.2b`, 0.3 µm), a neighbour’s top metal with length and width above 10 µm (`MT.2b`, 0.6 µm), and a neighbour's `RES_MK` mark larger than 15,000 µm² (`PRES.9b`, 20 µm). The record lists them under `boundary.not_included`.

**No electrical keep-out.** No specification row and no design record of this revision asks for a keep-out beyond the PDK's spacing rules, so the boundary carries none. The extraction below is of the macro alone: coupling from a neighbour into `XIN` and `XOUT` is not bounded by this boundary.

### DRC

Two decks ran on the same GDS (`pierce_osc_v3.identity.json` carries both identities).

- **Curated `gf180mcu` deck** (`sha256:7c0dac60…848c`; `released: false` says that this deck hash ships in no released `klayout-tools` version, the pin being a development build). 81 rules checked, no violation; no rule was skipped. 47 rules were inapplicable to this layout's geometry (45 with no applicable geometry, 2 with an empty checked region), each named with its reason in the report. The deck models a subset of the rule manual: the 210 rules it does not transcribe are listed in the report's `unmodeled_rules`, and its `comp.tap_distance.*` rules are approximations the report describes. The boundary layer (`0/0`) and the two label layers (`36/10`, `42/10`) carry no rule.
- **The PDK's own `gf180mcu.drc`** (`open_pdks f6eeac7`, variant `gf180mcuD`, `run_mode: deep`, 177 rule decks started) through the standalone `klayout` application (0.30.12 here; the pin was tested with the 0.30.14 Python package). It reports seven findings, all of them waived by name: `DCF.1b`, `M1.4`, `M2.4`, `M3.4`, `M5.4`, `MT.3` and `PL.8` are coverage rules over the whole die, which dummy fill satisfies at chip assembly; a macro is measured without fill. Each of the seven covers the whole cell and nothing else. The runner fails if the native deck reports any other rule.

The `mos_array` primitive ties the body with 0.42 µm square taps, each 0.1764 µm² of Comp, under the 0.2025 µm² minimum of rule DF.9. The curated deck does not model DF.9; the native deck reports each square. The build draws one Comp strip and one implant strip along each tapped side of every MOS unit so the squares merge into one polygon, which is why the native deck reports no DF.9. Filed upstream as klayout-tools#10166.

`res_array` with `series` and an even `rows` ends on the top-left, on the top-right for an odd count; the build reads the port position and routes each end accordingly. The extracted capacitor card carries floating-point noise in `c_length` and `c_width` (`63.300001U` for a 63.3 µm plate), filed as klayout-tools#10526; LVS compares the capacitor's area and perimeter instead.

### LVS

`klt lvs` extracts the GDS with the curated deck (`poly_res: 1k`, `mim_cap: cap_mim_2f0_m4m5_noshield`, `metal_top: 11K`) and compares it with the committed netlist, which is the reference unchanged. The reference is read in the `subckt-call` form with the `gf180mcu` device map: that conversion is `klt lvs`'s own, in memory. It rewrites each `X` card to a plain element with the card's `r_length`, `r_width`, `c_length` and `c_width`, maps each `M` card's model to the deck's device class and flavour, and expands `MGAINN`'s `m=10` into ten parallel cards. No derived reference file exists and the committed netlist is not modified.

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

### Supply electrical-rule check

Step 8 runs `klt erc` on the committed GDS against `erc-supply-spec.json`, with this command (`rerun.erc` in the identity record):

```sh
klt erc layout/gds/pierce_osc_v3.gds layout/erc-supply-spec.json --top pierce_osc_v3 --deck gf180mcu --pdk gf180mcu --format json
```

The spec declares the conductors the cell routes on: Poly2 as the gate, Metal1 to Metal5, the Contact and Via1 to Via4, with net text read from `36/10` and `42/10`, the two layers the cell labels. `VDD` and `VSS` are declared as supplies, which is what makes a bridge between them an `erc.supply_short`. Two ties declare a tap and the net it must reach: `nwell_vdd_tap` is Comp under Nplus inside each drawn Nwell, the body tap of each PMOS unit, and must reach `VDD`; `substrate_vss_tap` is Comp under Pplus outside every Nwell, the body tap of each NMOS unit, and must reach `VSS`. Both reach their net through a Contact on Metal1.

- `--deck gf180mcu` lets the run take the deck's own device bodies out of the conductors: the poly resistors from Poly2 and the Via4 under a capacitor's recognised bottom plate from Via4 (`provenance.devices`), so no device body bridges two nets. The deck also names the isolation layer, without which `erc.supply_short` is `inapplicable` (`substrate_isolation_undecidable`).
- `--pdk gf180mcu` selects the antenna-ratio limit table, so the report grades antenna ratios as well (below).
- `"through": "Contact"` on both ties is required on this layout. Without it a tie joins its tap to every Metal1 shape above it, contact or no contact. A tap of a unit here is a Comp strip that lies under the Metal1 columns of other nets: the p+ strip at x 54.52 to 57.74 µm, y 3.07 to 3.49 µm is contacted to `VSS` and lies under Metal1 of `nb`, and the n+ strip at x 49.08 to 52.80 µm, y 4.07 to 4.49 µm is contacted to `VDD` and lies under Metal1 of `nb` and `pg`. With the overlap join, `VSS`, `nb` and `VDD` were one cluster in the tie graph and the report read `erc.supply_short` between `VDD` and `VSS` through the substrate, naming only `VSS` tap sites. With the join qualified by a Contact the report is clean. The declaration was wrong, not the layout: LVS binds every MOS body to its bulk net. The overlap join itself is tracked upstream as klayout-tools#6998 and #10103.
- The substrate is declared and graded. The process draws no p-substrate layer, so the spec asserts it as the complement of the Nwell layer in the cell's extent (`well_complement_of`), and the report lists that tie under `checked_by_well_assertion`.

Result on GDS `988f94da…4859` (`pierce_osc_v3.erc.json`): `erc_status: clean` with no finding. `VDD` and `VSS` are each one island (`matched_islands: 1`). `erc.supply_short` and `erc.supply_short.substrate` are in `erc_coverage.checked`, not in `inapplicable`. Both ties are in `checked`; `skipped` and `inapplicable` are empty, and `missing_tie_checked` is `true`. The substrate pass names 14 bodies: `vsubs`, reached by `substrate_vss_tap`, and the 13 drawn Nwells, each reached by `nwell_vdd_tap`. The 14 gates are each checked for a floating gate. No layer the cell conducts on is left undeclared. The runner gates on `erc_status`, not on the exit code: `klt erc` exits 3 here because of the antenna half.

The report names the GDS (`provenance.input.content_hash`) and the spec (`provenance.spec.content_hash`, `ed10f927…e744`) by SHA-256. `klt erc --check` re-hashes both and the deck, and `--check-record` fails when the GDS or the spec changes without a new report.

**Antenna ratios: graded and recorded, not gated.** The same report grades each of the 14 gate nets at Metal1 to Metal5 against the limit of 400 without a diode (`ANT.16_i_ANT.2` to `ANT.16_i_ANT.7` of the PDK's `antenna.rb` at `open_pdks f6eeac7`); all 70 gate-level pairs were graded. Thirteen gates pass every level; the largest ratio among them is 356.96 (`nb`, from Metal3 up). `XOUT` passes Metal1 to Metal3 (27.82, 40.90, 44.22) and reads **426.3 on Metal4 and 426.3 on Metal5** over a gate area of 11.2 µm². The step from Metal3 to Metal4 is the `XC2` bottom plate on `XOUT`. The report marks the gate `has_contacted_diffusion: true`: the net reaches diffusion through a Contact, so the foundry rule gives it diode credit where `klt erc` applies the limit without a diode and compares connected area per gate area where the deck measures perimeter times thickness. The ratio is therefore an approximation of the deck's own check, which has not been run. So the top-level `status` of the report is `violations` and the identity record carries the two readings under `results.erc.antenna.violations`. Whether this is a defect of the layout is not assessed here; it is filed as #109.

**What the step does not cover** (`results.erc.not_covered`):

- the spacing between a tap and a diffusion: `klt tap-distance` is not run;
- the deep N-well rail bindings: the cell draws no DNWELL and the spec declares no `rail_bindings`;
- a supply cut that leaves each supply's label on one piece: `erc.unconnected_net` counts labelled islands, and the cell labels `VDD` once and `VSS` once, so a severed rail keeps its one label on one piece;
- the substrate as more than one body: it is one asserted region, the complement of the wells, and it passes when any one contacted p+ tap in it reaches `VSS`;
- the foundry's antenna rule, as above;
- ESD, latch-up and IR drop.

### Controls

`run_checks.py` plants defects in copies of the GDS and runs them through the same `klt drc`, `klt lvs` and `klt erc` calls and the same supply spec as the real checks:

- two Metal1 squares 0.10 µm apart above the cell: reported as `metal1.space.1` (`control-planted-drc-violation.drc.json`);
- one Via1 where the Metal1 column of one net crosses the Metal2 track of another: reported as a `net.merged` mismatch (`control-planted-lvs-mismatch.lvs.json`);
- a neighbour at the boundary: a 2 µm frame of Nwell and Metal1 to Metal5 around the boundary, touching it from outside. Both decks must stay clean, the native deck outside its seven density rules (`control-neighbour-at-boundary.drc.json`);
- the same neighbour one 5 nm grid step inside the boundary: one strip per side on the layer whose rule sets that side's keep-out. The native deck reports `MIMTM.1` (left, Metal4), `NW.2b_LV` (bottom, Nwell), `M2.2a` (right, Metal2) and `M3.2a` (top, Metal3). The curated deck reports `mim.space.1`, `metal2.space.1` and `metal3.space.1`; it does not model `NW.2b_LV` (`control-neighbour-inside-boundary.drc.json`).

The last two together show that each side's keep-out is enough and is not larger than its rule by more than one grid step. The run stops unless each deck reports exactly the rules it models for the four sides on the second layout and nothing on the first.

For the supply check (`results.controls.erc`):

- a 0.30 µm Metal3 bridge at (204.8, 120.13) to (206.02, 120.43) µm across the `VDD` and `VSS` pin trunks, where their labels sit: reported as `erc.supply_short`, "shorted together", `via: metal` (`control-planted-supply-short.erc.json`);
- the Nplus of both tap strips of the leftmost Nwell removed, so that well has no tap: reported as `erc.missing_tie` on `nwell_vdd_tap` with the well's box (`control-removed-nwell-tie.erc.json`);
- the Pplus of every substrate tap strip removed, so the substrate has no tap: reported as `erc.missing_tie` on `substrate_vss_tap` with the cell's extent (`control-removed-substrate-tie.erc.json`).

Each control is one `klt erc` run with the committed spec on a scratch copy, and each must report its own finding with `erc_status: violations`; the run stops otherwise. The two removed-tie copies are checked to differ from the committed GDS in the tap's implant and in nothing else. The tests rebuild each planted layout and hold its SHA-256 to the one the record names.

### Extracted netlist

`reports-r4/pierce_osc_v3.pex.spice` (SHA-256 `7dfe8b7b…74c6`) is the parasitic-extracted netlist of the committed GDS (`988f94da…4859`), written by step 9 with this command:

```sh
klt extract layout/gds/pierce_osc_v3.gds --deck gf180mcu --pdk gf180mcuD --top pierce_osc_v3 \
    --deck-option poly_res=1k --deck-option mim_cap=cap_mim_2f0_m4m5_noshield --deck-option metal_top=11K \
    --pins VDD,VSS,XIN,XOUT,EN,CLKOUT --parasitics --critical-net-all --substrate-tie-ohms 0 \
    -o pierce_osc_v3.pex.spice
```

`klt` 0.10.8.dev201 at commit `c3e630d2…b6c2` with KLayout 0.30.14, PDK `gf180mcuD` at `open_pdks f6eeac7d…dcf7`. The deck is the curated `gf180mcu` deck LVS ran (`sha256:7c0dac60…848c`) with `poly_res: 1k`, `mim_cap: cap_mim_2f0_m4m5_noshield`, `metal_top: 11K` and `parasitic_corner: nominal` (options hash `sha256:168f67e2…2bc5`); the parasitic model is the tool's revision 4. The report is `pierce_osc_v3.extract.json`, and the identity record repeats the command, the settings, the deck and the GDS hash under `results.extraction`.

| Setting | Why |
| --- | --- |
| `--parasitics` | writes the wiring resistance and capacitance into the netlist; without it `klt extract` writes devices and connectivity only |
| `--critical-net-all` | computes same-layer coupling for every net. By default only overlap between adjacent metal levels couples two nets, which leaves out neighbouring tracks of one channel |
| `--substrate-tie-ohms 0` | ties the substrate node the ground capacitors return to onto node 0. The layout taps the substrate to `VSS` in every NMOS unit; the default leaves that node floating behind 1e12 Ω, in series with every ground capacitor |
| `--pins VDD,VSS,XIN,XOUT,EN,CLKOUT` | makes the nets carrying these six labels the ports of the subcircuit, in this order; the twelve other named nets stay internal |
| `--deck-option …` | LVS and both extractions use the same three options. The PDK’s `drc/options.rb` maps `gf180mcuD` to 11K |

Left at the default: `--distributed-rc`, which chains a net's whole resistance along the device positions. `klt extract` documents that as a proxy for the routing, and the resistance it chains is the sum of the net's fragments even where they are in parallel. No run with it is part of this record; whether the sign-off needs a distributed netlist is left to that step. `--safe-spice-names` is also unset: ngspice reads the names as written, and the netlist is not edited after extraction.

**Interface.** The subcircuit line is `.SUBCKT pierce_osc_v3 VDD VSS XIN XOUT EN CLKOUT`, the reference netlist's name and pin order, so every deck of `sim/harness/dut.py` takes it as its DUT unchanged. **It is valid only with `VSS` on node 0**, as those decks instantiate it: the ground capacitors return to node 0 through the hard substrate tie. Each port is the net that carries the Metal3 label (`42/10`) of that name in the top cell:

| Port | Position | Label at (µm) | Port | Position | Label at (µm) |
| --- | --- | --- | --- | --- | --- |
| `VDD` | 1 | (205.01, 120.28) | `XOUT` | 4 | (207.41, 120.28) |
| `VSS` | 2 | (205.81, 120.28) | `EN` | 5 | (204.21, 120.28) |
| `XIN` | 3 | (206.61, 120.28) | `CLKOUT` | 6 | (203.41, 120.28) |

**Form.** The 118 extracted leaf devices are 118 `X` cards that call the PDK device subcircuits: 58 `nfet_03v3` and 16 `pfet_03v3` as `X<n> d g s b nfet_03v3 L= W= AS= AD= PS= PD=`, 37 `ppolyf_u_1k` and 7 `cap_mim_2f0_m4m5_noshield`. That is the form `klt extract` writes with `--pdk`; no MOS is written as an `M` model card. The parasitics are 422 `R` cards (421 of wiring and the substrate tie) and 214 `C` cards (49 to the substrate node, 165 between nets). The runner checks the card counts against the report and stops on any other form.

**What it models.** Each net has one resistance, the sheet resistance of its Poly2 and Metal1 to Metal5 fragments added up, spread as a star with one leg per device terminal; a capacitance to the substrate node from each conductor's area and perimeter; and a capacitor to another net where their conductors overlap on adjacent metal levels or, with `--critical-net-all`, face each other on one level. The coefficients are the deck's nominal ones and do not depend on frequency. Totals: 49 nets, 8,971.89 Ω, 1,239.38 fF to the substrate node, 388.30 fF between nets.

**What it leaves out** (`results.extraction.leaves_out`):

- coupling between conductors that are neither on adjacent metal levels nor side by side on one level, which includes the load capacitor plates to everything beneath them (below);
- the path a current takes: a net's fragments are added whether they are in series or in parallel, and the gate poly of parallel fingers is added the same way;
- contact and via resistance: the runner checks that every net's resistance is the sum of its Poly2 and metal levels and that its legs add up to it, which leaves no element for a cut (klayout-tools#10571);
- shielding of one conductor by another in the capacitance to the substrate node;
- the substrate: one node tied to node 0, with no resistance between the taps and no well or junction element beyond those in the PDK device models;
- inductance, skin effect and any frequency dependence;
- process spread of the wiring: nominal coefficients only;
- everything outside the macro: pads, bond wires, the board and a neighbour's geometry.

The report carries 17 warnings: the twelve nets kept internal, the deck's unused 6 V flavour marker, the boundary layer `0/0` as a layer outside the deck's connectivity, and 14 on star legs that differ between like terminals of one net. It also counts 36 nets whose resistance is mostly Poly2.

#### The extracted-critical nets

| Net | Series resistance (Ω) | To substrate node (fF) | To other nets (fF) | Largest partners (fF) |
| --- | --- | --- | --- | --- |
| `ns` | 68.81 | 23.81 | 12.12 | `pg` 5.03, `nb` 4.97, `VSS` 2.02 |
| `gd` | 131.51 | 34.51 | 33.46 | `gq` 14.62, `enb` 7.88, `XOUT` 6.73 |
| `n1` | 412.93 | 60.82 | 57.62 | `gq` 17.66, `nb` 17.45, `pg` 10.53 |
| `XIN` | 2,299.63 | 126.06 | 50.24 | `VSS` 24.57, `XOUT` 23.57 |
| `XOUT` | 361.13 | 138.62 | 45.84 | `XIN` 23.57, `enb` 9.75, `gd` 6.73 |
| `VSS` | 561.92 | 225.97 | 79.78 | `VDD` 27.42, `XIN` 24.57, `enb` 9.90 |

The record gives each net by conductor level and each leg by netlist card and terminal (`results.extraction.critical_nets`). A second run, `klt extract --no-netlist --parasitics --parasitics-net ns --parasitics-net n1 --parasitics-net gd --parasitics-net XIN --resistance-graph`, solves the resistance between device terminals from the drawn conductors and adds the deck's resistance per contact and via (`pierce_osc_v3.resistance-graph.json`, `results.extraction.resistance_graph`). It is a diagnostic beside the netlist: the netlist carries the star and not these values. `VSS` and `VDD` have more terminals than the solver takes.

- **Reference resistor `XRS`.** One `ppolyf_u_1k` card at the drawn 12 µm × 2 µm. Its node `ns` has 68.81 Ω of wiring (Metal2 35.61 Ω, Metal1 31.30 Ω, Poly2 1.90 Ω), which the netlist spreads as a 34.40 Ω leg to `XRS` and 8.24 Ω to 8.97 Ω to each of the four source fingers of `MN2`. The graph run gives 80.21 Ω to 81.12 Ω from each of those fingers to `XRS`. That is above the net's whole series sum: the graph also counts the contacts and vias on the path. For one finger the star's two legs add up to 42.64 Ω to 43.37 Ω, so the netlist understates the wiring resistance in series with the 6.18 kΩ resistor.
- **`XCA`:`XCD` divider.** `XCA` extracts as 251.28 fF and `XCD` as 524.69 fF, a ratio `XCA/(XCA+XCD)` of 0.3238 from the two devices alone. The wiring of `gd` adds 34.51 fF to the substrate node and 33.46 fF to other nets; with all of it taken as a load on the divider node the ratio is 0.2977. That is arithmetic on the extracted values, not a simulation. In the graph run the capacitor plates on `gd` are not among the terminals, and of the two ports at the detector `MDET` one is reported disconnected (`terminals_disconnected`); between the other and `XRD` it gives 129.91 Ω.
- **40:1 gain mirror.** The extraction finds 1, 4 and 40 fingers for `MN1`, `MN2` and `MGAINN`, each 24 µm × 0.5 µm. On `n1`, the gate net of `MN1` and `MN2`, the series sum is 412.93 Ω (232.73 Ω of it Poly2) and the graph gives 63.77 Ω to 97.62 Ω between the two devices. On `XIN`, the gate net of `MGAINN`, the series sum is 2,299.63 Ω, of which 2,130.40 Ω is Poly2, the gate poly on the net added up fragment by fragment although the fingers are in parallel; the netlist gives `MGAINN` 40 gate legs of 10.70 Ω to 55.57 Ω. The graph gives 58.51 Ω to 772.00 Ω between the gate faces of two `MGAINN` fingers. The cause is in the drawn cell: every MOS unit has one gate poly polygon with one contact (`critical_devices.gate_poly`), so the 40 fingers of `MGAINN` are reached through a single contact on their shared comb. That is what `klt gen mos_array` draws for a folded unit (klayout-tools#10573), and it is left as drawn here: this step does not change the verified devices.

The topology-aware network that would put the graph's values into a netlist is not available for these nets with the pinned tool (klayout-tools#10572).

#### The two parasitics handed to this step

- **Load capacitor plates over devices and wiring: not carried** (`handed_over.load_capacitor_plates.carried: false`). Each of the `XC1` and `XC2` bottom plates is 4,279.78 µm² of Metal4. The measured areas below are total drawn overlap, including conductors on the plate net.

  | Bottom plate | Comp | Poly2 | Metal1 | Metal2 | Metal3 |
  | --- | ---: | ---: | ---: | ---: | ---: |
  | `XC1` (`XIN`), µm² | 79.98 | 1,041.96 | 512.15 | 168.41 | 13.83 |
  | `XC2` (`XOUT`), µm² | 20.56 | 790.94 | 94.64 | 355.84 | 13.83 |

  The device bounding boxes of 15 other netlist cards intersect the `XC1` plate and six intersect `XC2`. On Metal3 the full overlap under each plate is its own terminal, connected through Via3. Comp, Poly2, Metal1 and Metal2 lie two or more levels below Metal4, beyond the model’s adjacent-level coupling range (klayout-tools#10570). What the netlist does carry is the Metal4 of each net as capacitance to the substrate node, 51.74 fF on `XIN` and 39.90 fF on `XOUT`, computed as if nothing lay between plate and substrate. The sign-off step cannot take the coupling of `XIN` and `XOUT` into the circuits beneath the plates from this netlist.
- **Contacted heads of the segmented resistors: carried** (`handed_over.segmented_resistor_heads.carried: true`). The netlist has one `ppolyf_u_1k` card per drawn segment, 20 for `XRF`, 4 each for `XRD`, `XRQ`, `XRSN` and `XRSP` and 1 for `XRS`, each with the heads the PDK subcircuit adds to every card, and the joints' wiring as resistance on the chain's internal nets.

#### One deck on the extracted netlist: an observation

Step 11 composes the nominal-N AC deck of `sim/harness/dut.py` (fixture N, `tt`, 25 °C, 3.3 V) with the extracted netlist in place of the reference netlist and runs it once. The deck differs from the recorded `sim/dut-feasibility/corners/20261222-173835-ba0621e/ac_N_tt_25c_3.30v.spice` only in the DUT lines; the instance is `X1 vdd 0 xin xout en clk pierce_osc_v3`.

```sh
env PDK_ROOT=<root reported by klt pdk find --pdk gf180mcuD> ngspice -b layout/reports-r4/pex-ac_N_tt_25c_3.30v.spice
```

ngspice-47 exits 0. `R_neg = −Re(Z_osc)` is 592.77 Ω at the root frequency 24,000,683.6 Hz. The reference netlist in the same deck gave 636.61 Ω at 24,000,547.3 Hz, so the extracted netlist is 43.85 Ω (6.9 %) lower and 136.3 Hz (5.68 ppm) higher. The deck, the ngspice output and its log are `pex-ac_N_tt_25c_3.30v.spice`, `.out.txt` and `.ngspice.txt`.

**This is an observation and no specification row is claimed on it.** It is one unit at one corner on a netlist with the omissions listed above; the post-layout rows belong to the sign-off step.

### Area and AREA-EFF on the top cell

Step 10 measures the two geometry rows on the committed GDS with `measure_area.py`, run as it is.

**Selection.** One leaf cell per netlist card: the cell that draws the extracted devices LVS folds into that card. The leaf's box includes the unit's body taps, well and implants. `extraction.py` derives it from the LVS-matched extraction of the same GDS. It binds each of the 118 extracted leaf devices to one of the 40 netlist cards by device class, by the nets LVS paired and by the folded dimensions (parallel fingers add in W, a series chain adds in L), and holds the result against the device names in the LVS report. Starting at one external resistor terminal, the verifier follows segments to the other and requires that path to consume every segment. `klt lvs` reports which nets it paired but not which devices (klayout-tools#10568), which is why the binding is rebuilt here. Every card binds exactly one leaf instance and the run stops if the top cell instantiates a cell no card binds. The 40 selected instances are 27 MOS, 6 resistors and 7 capacitors; `pierce_osc_v3.selection.json` archives each with its `lvs_device` and its `extracted_devices`.

| | |
| --- | --- |
| Top cell | `pierce_osc_v3`, GDS SHA-256 `988f94da…4859` |
| Database unit | 0.001 µm |
| Boundary, keep-outs included | 217.90 µm × 123.39 µm on `0/0` |
| Device union, overlaps counted once | 0.013509 mm² (the 40 boxes add up to 0.016331 mm²: devices under the load capacitors overlap them) |
| Specification revision | pinned draft [`e51a57f9`](https://github.com/2AMLogic/gf180-oscillator/blob/e51a57f9da62018831ea4e4aaf22edb74a09bea8/spec/target-spec.md#physical-acceptance) |

| Row | Measured | Limit | Verdict |
| --- | --- | --- | --- |
| AREA | 0.026887 mm² | ≤ 0.030 mm² | pass; the 0.015 mm² stretch is not met |
| AREA-EFF | 50.24 % | ≥ 40 % | pass |

The report is `pierce_osc_v3.area.json`. `run_checks.py --check-record` repeats the measurement and compares it with that file, and this command prints it:

```sh
python3 layout/measure_area.py layout/gds/pierce_osc_v3.gds layout/reports-r4/pierce_osc_v3.selection.json
```

The two failure controls of `area_controls.py` go through the same command in the same run (`control-area-oversize.area.json`, `control-area-underused.area.json`). The 200 µm × 160 µm boundary fails AREA at 0.032 mm² and passes AREA-EFF at 46.875 %. The 0.025 mm² boundary with a 0.009 mm² union passes AREA and fails AREA-EFF at 36 %. A run in which either control does not fail its own row stops. A row that fails on the top cell is recorded as failed and the run goes on; the limits, the boundary rule and the selection rule are not inputs a run can change.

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
