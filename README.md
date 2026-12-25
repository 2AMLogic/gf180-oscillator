# gf180-oscillator

A Pierce crystal reference oscillator on the [gf180mcu](https://github.com/google/gf180mcu-pdk) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — xschem + ngspice, with layout, DRC, and LVS through klayout-tools.

It drives an external parallel-resonant quartz crystal across XIN and XOUT to generate a low-phase-noise reference clock while bounding crystal power dissipation across process, voltage, and temperature.

## Status

```
Area (measured, post-layout): 0.0269 mm²
Design stage: layout-DRC-LVS-clean
```

<!-- The two fields above are correct as they stand for a repo where nothing is
     built yet, so there is nothing to fill in here — only to keep current. They
     are a fixed-location summary a chip-level integrator reads without parsing
     the prose below, so the keys, their spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean,
     LVS-matched layout, as a number with units (e.g. 1.059 mm²), taken from
     this repo's own committed measurement. Never a target, a plan, or an
     estimate — the ratified bound is the AREA row of the target-specification
     table below. Until a layout exists, the literal "not yet measured".

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for, never
     what it is aiming at. One token; not a range, not a hedge, not prose. -->

**Layout drawn, DRC-clean and LVS-matched; not yet verified on the extracted
netlist.** The area above is the placement boundary of the `pierce_osc_v3` top
cell, keep-outs included: 217.90 µm × 123.39 µm = 0.026887 mm², measured in the
record [`layout/reports-r4/`](layout/README.md#area-and-area-eff-on-the-top-cell).
The specification is still a draft, post-layout verification on the extracted
netlist is the next step, and nothing has been taped out.

**Not being built yet:**
- **Fractional-N PLL frequency multiplication or spread-spectrum synthesis.** This block is the standalone crystal reference oscillator (`gf180-pll` owns PLL synthesis).
- **Package-level pad ring and HBM ESD clamps** (`gf180-io-ring` owns full-pad ESD structures; this macro exposes XIN, XOUT, enable, clock output, and power/ground pins with an explicit pad-capacitance budget).

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using gf180mcu, not just this repo.

## Target specification (DRAFT — engineering to ratify, see issue #1)

| Parameter | Target | Stretch |
|---|---|---|
| Supply (`VDD`, 3.3 V CMOS domain) | 3.3 V ± 10% across `-40 °C` to `125 °C` | — |
| Reference crystal frequency range | 16 MHz – 32 MHz parallel-resonant fundamental AT-cut crystal (`ESR <= 60 ohm`, `C_L = 8–12 pF`) | 8 MHz – 48 MHz |
| Small-signal negative-resistance margin (`|-R_m| / ESR_max`) | ≥ 3.0× across all 45 PVT corners | ≥ 5.0× |
| Steady-state crystal drive level (`P_xtal`) | ≤ 100 µW across all PVT corners | ≤ 50 µW |
| Startup time to 90% steady-state swing (`Q`-verified / loss-scaled envelope) | ≤ 2.0 ms at nominal crystal `Q` | ≤ 1.0 ms |
| Output CMOS clock duty cycle (`50% VDD`) | 45% – 55% into 50 fF load | 48% – 52% |
| Active supply current (`24 MHz`, `tt`, `25 °C`, `3.3 V`) | ≤ 600 µA (standby `EN=0` ≤ 1 µA) | ≤ 300 µA |
| Area | ≤ 0.030 mm² | ≤ 0.015 mm² |

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read centrally pinned
instructions and record their reviews against the PR's current head; the
operator then ratifies, and the `2am/ratification` status turns green. The
review instructions are not stored in this repo, and a new push to the PR
starts the reviews over.

## Repo layout

```
design/        schematics (xschem)
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
sim/           analog testbenches + PVT corner results
spec/          ratified spec + decision records
WORK_LOG.md    chronological record of merged PRs and closed issues (Guide-maintained)
WORK_PLAN.md   backlog snapshot from label state (Guide-maintained)
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
