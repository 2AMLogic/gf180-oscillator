# signoff

T1 verdict for `pierce_osc_v3`, graded by `klt signoff`. The committed verdict is **not T1: 2 of 11 items met** (3 DRC, 4 LVS). No specification row is graded or claimed: nothing is ratified in `spec/`.

| File | What it is |
| --- | --- |
| `block-manifest.json` | the evidence cited, each report pinned to the SHA-256 of its input GDS |
| `tier-report.json` | the grader's report |
| `evidence.sha256` | the bytes of each cited report file |
| `run_signoff.py` | regenerates the last two, or checks them |
| `test_signoff.py` | negative controls on scratch copies: a one-byte change to each cited report, and to the GDS, fails the check |

## Regenerate and check

The grader version is the `klayout-tools` commit pinned in `layout/toolchain.json`; the script refuses any other build. No PDK is needed.

```sh
python3 -m venv /tmp/klt-pin
/tmp/klt-pin/bin/pip install "$(python3 layout/toolchain_pin.py install-spec)"
export PATH=/tmp/klt-pin/bin:$PATH

python3 signoff/run_signoff.py          # rewrite tier-report.json and evidence.sha256
python3 signoff/run_signoff.py --check  # what CI runs
python3 -m unittest discover -s signoff -p "test_signoff.py" -v
```

`evidence.sha256` exists because `klt signoff --check` can read `match` after a cited report file is edited ([klayout-tools#11151](https://github.com/2AMLogic/klayout-tools/issues/11151)). Use `--check`, not a plain render, to detect drift.

## Unmet items

Open issues as of 2026-12-25. The reason is the grader's; `no_evidence` means the manifest cites nothing for the item, not that no related file exists.

| T1 item | Grader reason | Open issue |
| --- | --- | --- |
| 1 Design sources | `no_evidence` | none |
| 2 Layout | `no_evidence` | none |
| 5 Full corner verification vs a ratified spec | `no_evidence` | #1 (ratification, PR #4), #8 (campaign) |
| 6 Statistical claims carry Monte Carlo evidence | `no_evidence` | #8 |
| 7 Post-layout verification | `no_evidence` | #8. #97 runs extracted-netlist grids, which are not `klt pex` evidence |
| 8 Characterization report | `no_evidence` | none |
| 9 Testbenches shipped | `no_evidence` | none |
| 10 Repo hygiene | `no_evidence` | none |
| 11 Power delivery (structural) | `no_evidence` | #98 |

The extraction report `layout/reports-r3/pierce_osc_v3.extract.json` is not cited: no item here accepts it (item 7 takes `klt pex`).

## What "met" does not say

### Item 3, DRC

The cited report is the **curated** `gf180mcu` deck's, `status: clean`. Its limits:

- The deck is `released: false` (`sha256:7c0dac60…848c`): its hash ships in no released `klayout-tools` version.
- It transcribes a subset of the rule manual. The report lists 210 `unmodeled_rules`.
- 47 of its rules did not apply to this geometry (`coverage.rules_skipped`, `coverage.inapplicable`); 81 were checked.
- Drawn layers with no rule: `0/0`, `36/10`, `42/10` (boundary and labels).
- Four `comp.tap_distance.*` rules are approximations (`coverage.approximated_rules`).

The full `coverage` block is quoted in `tier-report.json` under item 3's citation.

The PDK's own deck (`layout/reports-r3/pierce_osc_v3.drc-native.json`) is **not cited**, and its status is `violations`, not clean. It reports seven whole-die coverage rules, `DCF.1b`, `M1.4`, `M2.4`, `M3.4`, `M5.4`, `MT.3` and `PL.8`, waived by name because dummy fill satisfies them at chip assembly; see [`layout/README.md`](../layout/README.md#drc).

### Item 4, LVS

The match covers what [`layout/README.md`](../layout/README.md#lvs) lists: for example, MOS `AS`/`AD`/`PS`/`PD` and resistor and capacitor values are not compared. The report's `power_connectivity` is `unchecked` because the check does not apply to a SPICE reference.
