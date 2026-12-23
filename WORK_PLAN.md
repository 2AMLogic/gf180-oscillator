# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-23T05:04:42Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#6**: Validate a GF180 oscillator phase-noise and period-jitter measurement flow

## Important

`loom:important`; taken before unlabelled work.

- **#8**: Publish full extracted oscillator qualification across MIM corners and paired mismatch draws *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#1**: Draft evidence-backed Pierce crystal oscillator target specification and BVD testbench boundary (spec/target-spec.md + DR-0001)
- **#6**: Validate a GF180 oscillator phase-noise and period-jitter measurement flow
- **#64**: Collect rising and falling clock edges in one waveform scan
- **#67**: Remove the unreachable ENV-log path from the DUT analyzer and test the live ESR control
- **#69**: Update the sealed-rerun bench for klt reports that record include and output digests

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#1**: Draft evidence-backed Pierce crystal oscillator target specification and BVD testbench boundary (spec/target-spec.md + DR-0001) *(curated)*
- **#6**: Validate a GF180 oscillator phase-noise and period-jitter measurement flow *(curated)*
- **#69**: Update the sealed-rerun bench for klt reports that record include and output digests *(curated)*

## Proposed (Architect / Hermit)

- **#20**: Remove the unused tb.json testbench/CLI flow from sim/harness *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 1 |
| Important | 1 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 5 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 3 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
