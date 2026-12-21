# sim

Testbenches and PVT corner results (ngspice). harness/ carries the generic sim-harness-core scaffold (see harness/README.md); `pdk.json` and `toolchain.json` pin gf180mcuD at open_pdks `f6eeac7` and ngspice ≥ 47.

## BVD / Pierce measurement harness

`harness/bvd.py`, `harness/measure.py` and `harness/spice.py` are this block's layer over the generic core: a Butterworth-Van Dyke crystal fixture, the analytical Pierce references (the Vittoz closed forms and the exact natural frequencies of the linearised loop), the waveform and sweep extractors (`-R_neg`, `C_eff`, the loaded resonance, the startup growth rate, clock frequency and duty cycle, `I_m,rms` and `P_xtal`) and the PDK-free behavioural decks. Every convention they rely on — the XIN–XOUT test plane, the sign of the active-port resistance, the loaded and unloaded resonance definitions, the reactance-to-`C_eff` mapping and the growth-rate formula with its validity domain — is stated in the `bvd.py` module docstring.

## DUT feasibility benches (`harness/dut.py`)

The transistor-level candidate (`design/netlist/pierce_osc_v1.spice`, six pins)
between the spec's crystal fixtures and loads, on the pinned PDK. Everything the
behavioural benches established is reused unchanged: the BVD fixture, the
XIN–XOUT test plane and sign convention, the seed and the `measure.py`
extractors. The conventions the DUT decks add are in the `dut.py` docstring.

```
python3 -m harness.dut compose --fixtures N,H  # decks + klt sim request under dut-feasibility/_build/
klt sim <build>/request.json --backend batch --wait-for-capacity 600 -o <outdir> --report-out <report>
python3 -m harness.dut analyze <outdir> --decks <build> --report <report>
```

`compose` writes one AC deck and one transient deck per condition (N at the
nominal point and the 24 ss/ff/sf/fs × −40/25/125 °C × 2.97/3.63 V corners; H
at nominal unless `--full-grid`) and the `klt sim` deck-list request that runs
them verbatim on the batch fleet. The decks name the PDK through `$PDK_ROOT`.
`analyze` reads each unit back and writes an append-only record under
`dut-feasibility/records/<id>.md` with its evidence bundle in
`dut-feasibility/corners/<id>/`: the decks, a JSON summary per unit, the
per-cycle table of the fine window and the decimated envelope of the enabled
phase, both cut at rising motional-current zero crossings. The fine record
covers 520 nominal periods to leave 512 complete physical cycles available
for stability and steady-window measurements. The decks also export raw
waveforms for extraction, which are kept in scratch storage. Measurements are
compared against the proposed limits of `spec/target-spec.md` (draft `e51a57f`) with a
`pass`, `fail` or `incomplete` verdict. Simulator and collection failures are
marked `error`.

To plant the high-ESR decay control, pass `--esr-from <previous AC evidence bundle>`
to `compose`. This uses the largest measured negative resistance over the AC
sweeps of the same candidate and includes an identifiable high-ESR unit in
the request. The record also includes the known-answer DRIVE, I-ACT and I-OFF
current controls. Window-only drift estimates are diagnostic. A settled
verdict needs both the stability check and an independently justified
steady-state reference. The short first sweep cannot establish those
references.

The required KLT report binds each archived deck to the SHA-256 of the deck
KLT ran. The analyzer checks the macro supply connections, ngspice's measured
VDD, analysis temperatures and model sections for each condition. A coverage
mismatch refuses the record. A complete AC sweep without a fundamental root
fails MARGIN. A damaged or partial sweep is a collection error.

FREQ uses the final 257 half-supply rising edges. The enabled export also
contains CLK_OUT for the supplemental first cycle followed by 32 qualifying
cycles. Each compressed enabled-clock table retains the per-cycle timing,
levels and crossing counts used for this check. Standby measurements start 10 µs and end 110 µs after the falling
EN half-supply crossing. The final 256 complete motional cycles (or all available
if fewer) give observed swing, pooled RMS and mean supply current even at
points without sustained oscillation.

Before recording, `analyze` compares the run's PDK and simulator versions
against `toolchain.json`. Remote runs require worker metadata in the report.
Deliberate drift requires `--allow-toolchain-drift` and is recorded in the
environment. Supply `--supersedes <record-id> --supersession-reason <reason>`
when a new run corrects earlier evidence.

KLT supports local probes (`--backend local`) or a local worker pool
(`--backend local-parallel`) when the fleet is unavailable. Set `PDK_ROOT`
to the verified gf180mcu install for local runs.

### Revision and time-step sweeps

Select the name of the six-pin subcircuit with `--dut`. Set the enabled
interval with `--enabled-ms` and the integration ceiling with
`--step-divisor` (nominal period divided by this integer). The defaults
reproduce v1's 2.4 ms enabled interval and T/40 ceiling. The export grid
defaults to T/40. Use `--samples-per-cycle` to refine it independently of
the integration step. With ngspice's `interp` export, the integration ceiling
must fit inside one export interval (`--step-divisor >= --samples-per-cycle`).
For an integer multiple of 40 samples, the analyzer
also decimates the dense current waveform onto each possible T/40 sample
phase and integrates identical motional cycles to expose sampling sensitivity.
For example, from `sim/`, nominal H through its 10 ms deadline uses

```sh
python3 -m harness.dut compose --dut pierce_osc_v2 --fixtures H \
    --conditions nominal --enabled-ms 10.1 --step-divisor 40
```

Each new bundle includes the KLT request, execution report, unit manifest
and executed decks. The record gives commands to replay those decks.
The collector checks the embedded candidate, crystal, loads, integration
step and enable timing. The unit JSON reports the frequency interval due
to locating two half-supply edges on the export grid. Step refinement
separately tests integration error. The `observed_envelope` checkpoints
track mean swing and RMS over 256-cycle windows at increasing times.
The 90% crossing and the start of the observed 1% suffix in this object
use the last observed window as a provisional reference. The graded timing
rows require a bound on the remaining drift.

## Tests

```
python3 -m unittest discover -s sim/tests -t sim/tests
```

Hermetic (stdlib Python only): `test_bvd.py`, `test_measure.py`, `test_repo_checks.py`, `test_dut.py`. The simulator benches in `test_benches.py` run when `ngspice` is on PATH and skip otherwise; `OSC_REQUIRE_NGSPICE=1` makes that skip a failure, which is how CI runs them. Only `test_dut.py`'s `DutPdkBench` needs the GF180 PDK (one AC deck of the candidate; it skips without an install at `PDK_ROOT` or `~/.ciel`).
