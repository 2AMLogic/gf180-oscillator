# Roadmap

`gf180-oscillator` is a standalone 3.3 V Pierce crystal reference oscillator
macro on the open gf180mcu PDK, designed and verified by AI agents with the
open-source flow (xschem, ngspice, klayout-tools). It is driving toward a
six-pin macro (`VDD VSS XIN XOUT EN CLK_OUT`) whose every row of the
[target specification](README.md#target-specification-draft--engineering-to-ratify-see-issue-1)
(negative-resistance margin, crystal drive level, startup, duty cycle, supply
current, area) is ratified and then shown to pass on a DRC-clean, LVS-matched,
parasitic-extracted layout across the PVT and mismatch campaigns, with recorded
evidence for each claim. It is also a canary for the tooling: every gap found
in klayout-tools is filed against that tool ([`CLAUDE.md`](CLAUDE.md)).

Status as of 2026-12-21, `main` @ `3793536`. This file orders the work. It is
not evidence and it sets no limits: the limits are the specification
(a draft in [`README.md`](README.md) until #1 lands `spec/target-spec.md`), and
the evidence of record is the append-only records under
[`sim/`](sim/README.md), [`design/README.md`](design/README.md) and, later,
`layout/` and `measurements/`.

## Where it stands

The README's fixed status fields read `Design stage: spec` and
`Area (measured, post-layout): not yet measured`. The stage ladder is
`spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon`
([`README.md`](README.md#status)).

Done and on `main`:

- **Measurement harness and CI** (#2, closed). A Butterworth-Van Dyke crystal
  fixture, analytical Pierce references, waveform and sweep extractors, and
  behavioural known-answer benches ([`sim/README.md`](sim/README.md)); the
  klayout-tools pin and its check ([`layout/README.md`](layout/README.md));
  four CI jobs ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).
- **Candidate v1** (#3, closed): `design/netlist/pierce_osc_v1.spice`, a
  differential-pair sustaining stage with on-die 8 pF loads, with its topology
  and sizing rationale in [`design/README.md`](design/README.md).
- **First feasibility sweep** of that candidate, 26 operating points, record
  [`20261220-233207-0fb008f`](sim/dut-feasibility/records/20261220-233207-0fb008f.md).
  It is a record of misses, not a pass: MARGIN is below the 3× floor at 17 of
  the 25 N points and at H (2.83× at N nominal, 1.15× at H nominal); observed
  drive reaches 122.8 µW against the 100 µW row; duty reads 56–88 %; START,
  SETTLE, DRIVE, FREQ, DUTY, I-ACT and I-OFF verdicts are `incomplete`.
- **Noise-flow groundwork** (#6, in progress): the estimators, their planted
  controls and the Johnson-noise calibration are recorded in
  [`sim/noise-qualification/README.md`](sim/noise-qualification/README.md).
  That record states that qualification is incomplete.

Not done:

- **No ratified specification.** `spec/` holds only a README; the proposed
  `spec/target-spec.md` and DR-0001 are in open PR #4. Work measures against
  the pinned draft at `e51a57f`, which the operator's ruling on PR #4
  (`r45-d06`) permits for #3 and #6.
- **No candidate that meets the draft rows**, no xschem schematic, no layout,
  no extracted netlist, no measured area, no mismatch run, no silicon.
- **No DUT phase-noise or period-jitter result.** Both rows are `incomplete`
  (noise record, section 12).

## Now

- **#12 Iterate the schematic against the measured feasibility misses.** A
  revision-identified candidate that keeps the six-pin boundary, rerun at the
  nominal and 24 N corners and nominal H. [`design/README.md`](design/README.md)
  names what the next candidate needs: an amplitude loop or startup kick to
  decouple small-signal gain from steady-state drive, a re-centred buffer, a
  clamp on both crystal pins in standby, and a finer transient step
  (`tmax ≤ T/400`) for the FREQ row.
- **#6 Validate the phase-noise and period-jitter measurement flow** at the
  nominal N fixture. PR #16 is open against it. The remaining items are the DUT
  rows, their convergence pair and the active-device noise source in the
  transient (noise record, sections 11 and 12).
- **#1 Land the target specification and DR-0001** (PR #4). The contract was
  approved as a measurement contract; the EE review asks for evidence from the
  oscillator itself (findings F1 to F6, each mapped to #3, #6, #7 or #8 in the
  PR). The PR stays open for ratification under the ruling above.

## Next

- **#7 Lay out and extract the macro**, then measure AREA and AREA-EFF on the
  verified top cell, with the geometry failure controls. This also draws the
  candidate in xschem and netlists it with `klt netlist`
  ([`design/README.md`](design/README.md)). It moves the stage to
  `layout-DRC-LVS-clean`.

## Later

- **#8 Full extracted qualification**: the deterministic campaign (45 die
  conditions × 3 MIM settings), the 200-seed paired mismatch campaign on the
  nominal and high-loss crystals, and the noise rows over both, published as an
  append-only manifest with every pass, fail and incomplete result. This is
  what `extracted-verified` means for this block.
- **Silicon characterization.** [`measurements/`](measurements/README.md) is
  empty until tape-out. Nothing in this repository schedules one.

## Blocked and waiting

| Item | Blocker |
|---|---|
| #7 layout and extraction | #1 (reviewed physical acceptance rules) and a candidate fit for layout from #12. Its other dependency, #3, has closed. |
| #8 full qualification | #1, #6 and #7. Its other dependencies, #2 and #3, have closed. It also needs the revision #12 names as suitable for qualification. |
| #1 ratification (PR #4) | The EE review's evidence, which arrives through #6, #7, #8 and #12, then fresh EE and market reviews on the new head and the operator's ratification ([`CLAUDE.md`](CLAUDE.md)). PR #4 carries `loom:operator`. |
| #6 DUT noise rows | A settled candidate (the v1 nominal point settles between 2.4 ms and 11.99 ms and over-drives the crystal, so the revision from #12 is the intended subject) and a way to carry wideband active-device noise in an ngspice transient (noise record, sections 9 and 11). |

## Not planned

From [`README.md`](README.md) and [`CLAUDE.md`](CLAUDE.md):

- **PLL frequency multiplication or spread-spectrum synthesis.** This block is
  the standalone crystal reference; `gf180-pll` owns PLL synthesis.
- **Package-level pad ring and HBM ESD clamps.** `gf180-io-ring` owns full-pad
  ESD; this macro exposes its six pins with an explicit pad-capacitance budget.
- **Relaxing the specification to make a result pass.** Spec changes go through
  `spec/` with a decision record.
- **Low-`Q` startup shortcuts as verification.** A shortcut must be paired with
  small-signal negative-resistance sweeps, analytical BVD envelope verification
  and a high-ESR non-oscillating negative control.
- **Deleting or overwriting a recorded result.** A result is superseded only by
  a later record that says why.

## Open direction questions

1. #7 and #8 list #1 (the landed specification) as a dependency, while PR #4's ratification waits on the evidence #7 and #8 produce. The ruling on PR #4 lets #3 and #6 build against the pinned draft at `e51a57f`. Does that permission extend to #7, #8 and #12, or must #1 land first by another route?
2. The README still reads `Design stage: spec` and "Nothing is designed yet", while candidate v1 and its feasibility record are on `main`. Should the stage move to `schematic-sim` now, or only once a candidate passes its feasibility rows, or only after #1 is ratified?
3. The noise record finds that the pinned ngspice cannot carry wideband active-device noise in a transient of this oscillator, and that Xyce 7.10 cannot supply either noise row. If #6 cannot qualify PHASE-NOISE and PERIOD-JITTER on the open-source simulators, should those rows stay `incomplete` in the qualification, be measured by a different method through a decision record, or be changed in the specification?
4. The stage ladder ends at `silicon` and `measurements/` waits for tape-out, but no tape-out is planned anywhere in this repository. Is silicon in scope for this block, and what would trigger it?
5. The draft table carries stretch targets (for example 8–48 MHz crystals, ≥ 5.0× margin, ≤ 0.015 mm²). Should the #12 candidate be sized for the target column only, or should any stretch row steer the design?
