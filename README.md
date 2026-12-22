# gf180-oscillator

A Pierce crystal reference oscillator on the [gf180mcu](https://github.com/google/gf180mcu-pdk) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — xschem + ngspice, with layout, DRC, and LVS through klayout-tools.

It drives an external parallel-resonant quartz crystal across XIN and XOUT to generate a low-phase-noise reference clock while bounding crystal power dissipation across process, voltage, and temperature.

## Status

```
Area (measured, post-layout): not yet measured
Design stage: spec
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

The oscillator targets are proposed for review. Schematic, layout and silicon
measurements are pending.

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

## Proposed target specification

The six-pin macro supplies its own bias, sustaining stage, two 8 pF load
capacitors and a CMOS buffer. The board supplies the crystal and two additional
capacitors selected for its rated load. Allow 1–3 pF for pad plus ESD per
crystal pin. The limits below are design targets. The full specification gives
the 24 MHz nominal and high-ESR fixtures, 45-point PVT matrix with independent
MIM corners, 200-draw mismatch campaign and required failure controls.
Frequency pulling and crystal drive qualify only at fixtures measured in
large-signal transients. Drive and active-current ceilings apply to bounded
steady-state values. [Target specification](spec/target-spec.md)
and [DR-0001](spec/decision-records/DR-0001-target-spec.md).

| Parameter | Target | Stretch |
|---|---|---|
| Supply (`VDD`, 3.3 V CMOS domain) | 3.3 V ± 10% across `-40 °C` to `125 °C` | — |
| Crystal and clock frequency | 16–32 MHz fundamental AT-cut, ESR ≤60 Ω, rated load 8–12 pF. Clock within ±100 ppm of the loaded fixture frequency | 8–48 MHz |
| Small-signal motional-plane margin (`R_neg / ESR_max`) | ≥3.0× with 60 Ω maximum ESR | ≥5.0× |
| Steady-state crystal drive | ≤100 µW in the motional resistance | ≤50 µW |
| Startup to 90% of settled crystal swing | ≤2.0 ms on the nominal 24 MHz fixture. Other qualification fixtures start and settle to within 1% of both error-bounded steady-state references (differential swing and motional RMS current) by 10 ms. Use physical-Q transients or a shortcut calibrated for both timings. If the bounds do not establish the verdict, report it as incomplete. | ≤1.0 ms on nominal fixture |
| Output duty and levels | 45–55% at 0.5 VDD into 50 fF, low ≤0.1 VDD and high ≥0.9 VDD | 48–52% |
| Active supply current | ≤600 µA at nominal 24 MHz, tt, 25 °C, 3.30 V. Other enabled points ≤1.20 mA | ≤300 µA at nominal |
| Standby, EN low | ≤1 µA and CLK_OUT ≤0.1 VDD | — |
| SSB phase noise, nominal 24 MHz crystal | ≤−130 dBc/Hz at +10 kHz offset | — |
| RMS period jitter, nominal 24 MHz crystal | ≤10 ps at CLK_OUT into 50 fF | — |
| AREA, assembled macro boundary | ≤0.030 mm² | ≤0.015 mm² |
| AREA-EFF, functional device footprint union / AREA | ≥40% | — |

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
