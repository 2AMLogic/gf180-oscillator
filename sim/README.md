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

## Noise measurement flow (`harness/noise.py`)

PHASE-NOISE and PERIOD-JITTER of the buffered clock into 50 fF, against the
pinned specification draft `e51a57f` (issue #6; record under
`noise-qualification/`). ngspice-47 has no `pss` and open-source Xyce 7.10 has
no oscillator or transient noise analysis, so both rows come from the
noise-enabled transient ngspice does offer: `TRNOISE()` independent sources
(Gaussian samples of RMS `NA` spaced by `NT`, low-frequency one-sided PSD
`2 NA^2 NT`). PHASE-NOISE is the one-sided phase PSD of the CLK_OUT fundamental at
+10 kHz by demodulation (ENBW ≤ 1 kHz, ≥ 20 averaged spectra), reported as
`L = 10 log10(S_phi/2)`; PERIOD-JITTER is the sample standard deviation of the
10,000 periods between 10,001 interpolated rising half-supply crossings of the
200 MHz single-pole filtered output. A record too short, or a noiseless one,
leaves its row `incomplete`. The phase demodulator filters harmonics on the
uniform input grid before downsampling and discards anti-alias filter
initialization. Each non-overlapping Hann segment contributes one density at
exactly +10 kHz. At a 100 kHz demodulated sample rate, collect at least 30.2 ms
of usable data for 20 segments of 1.51 ms each. The planted deck uses 16 export
samples per nominal carrier period and band-limits the phase modulation to
separate it from the mixer images. The DUT deck uses 100 export samples per nominal period.
Use `phase_row(t, clk, deck, level)` for PHASE-NOISE and
`jitter_row(t, filtered_clk, deck, level)` for PERIOD-JITTER. Both return a
`status` that accounts for the effective `notrnoise` setting at the transient.
A phase trace with too few crossings to measure the carrier returns zero spectra
and an incomplete status. A short jitter trace reports the observed period count.
The generated transient controls explicitly enable TRNOISE with `unset notrnoise`.
The [phase-noise calibration and example](noise-qualification/README.md#7-phase-noise-bandwidth-calibration-and-row-correction--2026-12-21)
show how to reproduce these measurements.

## Tests

```
python3 -m unittest discover -s sim/tests -t sim/tests
```

Hermetic (stdlib Python only): `test_bvd.py`, `test_measure.py`, `test_repo_checks.py`, `test_dut.py`, `test_noise.py` (the planted phase-noise and period-jitter controls of the noise flow). The simulator benches in `test_benches.py`, including the Johnson capacitor-variance check, simulator phase controls and disabled-TRNOISE checks for both rows, run when `ngspice` is on PATH and skip otherwise; `OSC_REQUIRE_NGSPICE=1` makes that skip a failure, which is how CI runs them. Only `test_dut.py`'s `DutPdkBench` needs the GF180 PDK (one AC deck of the candidate; it skips without an install at `PDK_ROOT` or `~/.ciel`).
