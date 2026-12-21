# Roadmap

`gf180-oscillator` is a standalone 3.3 V Pierce crystal reference oscillator
macro on the open gf180mcu PDK, designed and verified by AI agents with the
open-source flow (xschem, ngspice, klayout-tools). It is driving toward a
six-pin macro (`VDD VSS XIN XOUT EN CLK_OUT`) whose every row of the
[target specification](README.md#target-specification-draft--engineering-to-ratify-see-issue-1)
(negative-resistance margin, crystal drive level, startup, duty cycle, supply
current, area) is shown to pass on a DRC-clean, LVS-matched,
parasitic-extracted layout across the PVT and mismatch campaigns, with recorded
evidence for each claim, and is then ratified on that evidence. It is also a
canary for the tooling: every gap found in klayout-tools is filed against that
tool ([`CLAUDE.md`](CLAUDE.md)).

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
  `spec/target-spec.md` and DR-0001 are in open PR #4, which the operator has
  parked on #8 (ruling `r46-w26`). Work measures against the pinned draft at
  `e51a57f`, which the operator's earlier ruling on PR #4 (`r45-d06`) permits
  for #3 and #6.
- **No candidate that meets the draft rows**, no xschem schematic, no layout,
  no extracted netlist, no measured area, no mismatch run, no silicon.
- **No DUT phase-noise or period-jitter result.** Both rows are `incomplete`
  (noise record, section 12).

## Now

- **#12 Iterate the schematic against the measured feasibility misses.** Keep
  the six-pin boundary, record the candidate revision and compare it with v1 at
  nominal N, all 24 N corners and nominal H. The approved [#12 feasibility comparison](https://github.com/2AMLogic/gf180-oscillator/issues/12)
  uses the pinned draft at `e51a57f` while #1 is open. [`design/README.md`](design/README.md)
  names what the next candidate needs: an amplitude loop or startup kick to
  decouple small-signal gain from steady-state drive, a re-centred buffer, a
  clamp on both crystal pins in standby, and a finer transient step
  (`tmax ≤ T/400`) for the FREQ row.
- **#6 Validate the phase-noise and period-jitter measurement flow** at nominal
  N using v1. In the [noise record](sim/noise-qualification/README.md)
  (sections 9 and 11), fast `TRNOISE` updates in ngspice-47 damped the crystal
  oscillation. On the same simulator, a held source avoided restart damping
  in the tested ring. Its streams showed correlations that limited phase-noise
  calibration, and its hold response attenuated noise at 200 MHz.
  [PR #16 ring test and calibration review](https://github.com/2AMLogic/gf180-oscillator/pull/16#issuecomment-7918388251)

## Next

- **#7 Lay out and extract the macro**, then measure AREA and AREA-EFF on the
  verified top cell, with the geometry failure controls. This also draws the
  candidate in xschem and netlists it with `klt netlist`
  ([`design/README.md`](design/README.md)). It moves the stage to
  `layout-DRC-LVS-clean`.

## Later

- **#8 Full extracted qualification**: the deterministic campaign (45 die
  conditions × 3 MIM settings), the 200-seed paired mismatch campaign on the
  nominal and high-loss crystals, and the nominal-fixture noise rows in both
  campaigns. Publish every pass, fail and incomplete result in the append-only
  manifest. Claim
  `extracted-verified` only when every applicable row passes at every required
  condition, including both fixtures for all 200 paired mismatch draws.
  [Issue #8 coverage and pass rule](https://github.com/2AMLogic/gf180-oscillator/issues/8)
- **#1 Ratify and land the target specification and DR-0001** (PR #4), after
  #8 closes. The contract was approved as a measurement contract; the EE review
  asks for evidence from the oscillator itself (findings F1 to F6, each mapped
  to #3, #6, #7 or #8 in the PR). The operator parked PR #4 on #8 as the last
  evidence gate, and the PR stays open as the measurement contract at
  `e51a57f`. When #8 closes, fresh EE and market reviews run on that head, and
  the owner signs off before the merge.
  [Operator ruling `r46-w26`](https://github.com/2AMLogic/gf180-oscillator/pull/4#issuecomment-7917911149)
- **Silicon characterization.** [`measurements/`](measurements/README.md) is
  empty until tape-out. Nothing in this repository schedules one.

## Blocked and waiting

| Item | Blocker |
|---|---|
| #7 layout and extraction | A candidate fit for layout from #12. Its dependency #3 has closed. The issue also still lists #1 and carries a park record naming it. That entry predates the ruling that puts #8, and with it #7, ahead of ratification, so it is a tracker discrepancy to clear (question 1) and no reason to land #1 first. The physical acceptance rules #7 cites are in the pinned contract at `e51a57f`. |
| #8 full qualification | #6 and #7, and the revision #12 names as suitable for qualification. Its dependencies #2 and #3 have closed. The issue also still lists #1 and carries a park record naming it. The operator has set #8 ahead of ratification, so that entry is the same tracker discrepancy (question 1). |
| #1 ratification (PR #4) | #8. The operator parked PR #4 on #8, the last evidence gate, which depends on #6 and #7. No operator step comes before ratification, so PR #4 does not go back to the operator while that work is outstanding. It carries `loom:blocked` and stays open as the measurement contract at `e51a57f`. When #8 closes, fresh EE and market reviews run on that head, and the owner signs off before merge ([`CLAUDE.md`](CLAUDE.md)). [Operator ruling `r46-w26`](https://github.com/2AMLogic/gf180-oscillator/pull/4#issuecomment-7917911149) |
| #6 DUT noise rows | Demonstrate settled, noise-enabled operation at nominal N on buffered CLK_OUT with 50 fF. Cover thermal and flicker noise in the switching devices and output buffer, plus thermal noise from the crystal motional resistance. Record calibrated, converged PHASE-NOISE and PERIOD-JITTER, including ≤5% jitter change when halving the timestep and doubling noise bandwidth. If v1 cannot settle, a revision from #12 can serve as the DUT. The product drive target belongs to the feasibility comparison. [Issue #6 acceptance criteria](https://github.com/2AMLogic/gf180-oscillator/issues/6) |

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

1. The order is decided: #8 closes before #1 is ratified (operator ruling `r46-w26`), so #7 and #8 do not wait for #1 to land. What remains is a tracker discrepancy. Issues #7 and #8 still list #1 (the landed specification) as an open dependency and carry park records naming it. Should those entries be replaced with the pinned contract at `e51a57f`, as `r45-d06` did by name for #3 and #6?
2. The README still reads `Design stage: spec` and "Nothing is designed yet", while candidate v1 and its feasibility record are on `main`. Should the stage move to `schematic-sim` now, or only once a candidate passes its feasibility rows, or only after #1 is ratified, which now follows #8?
3. PR #16's held source avoids the restart damping seen with `TRNOISE` in the ngspice ring test. Wideband switching-device and buffer noise coverage and both converged DUT rows remain open. The noise record finds that Xyce 7.10 cannot supply either row. If #6 still cannot qualify PHASE-NOISE and PERIOD-JITTER, should qualification report those rows as `incomplete`, pursue a different measurement method through a decision record, or propose a specification change?
4. The stage ladder ends at `silicon` and `measurements/` waits for tape-out, but no tape-out is planned anywhere in this repository. Is silicon in scope for this block, and what would trigger it?
5. The draft table carries stretch targets (for example 8–48 MHz crystals, ≥ 5.0× margin, ≤ 0.015 mm²). Should the #12 candidate be sized for the target column only, or should any stretch row steer the design?
