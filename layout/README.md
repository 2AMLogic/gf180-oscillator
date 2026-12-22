# layout

Physical verification (DRC/LVS) and its tooling. Where the artifacts land is decided by the flow this repo adopts.

## klt pin

`toolchain.json` pins the klayout-tools build this repo verifies against: a VCS URL at one commit plus the commands it must expose. `toolchain_pin.py` is the one shared check of that pin — the capability list, the recorded commit and the installed `klt version --format json` identity — that every DRC, extraction and LVS runner calls before doing anything:

```
python3 layout/toolchain_pin.py check          # exit 0 clean, 1 on a violation, 2 on usage
python3 layout/toolchain_pin.py install-spec   # the validated install URL, for CI
```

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
