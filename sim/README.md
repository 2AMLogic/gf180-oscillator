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
per-cycle table of the fine window, the decimated envelope of the enabled
phase and the retained clock cycles; the first two are cut at rising
motional-current zero crossings. The fine record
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
cycles. Each unit's compressed clock table (`<unit>.enabled_clock_cycles_retained.txt.gz`)
keeps the rows that repeat this check: every cycle up to the end of the first
qualifying run, the cycles on both sides of each run start or break, every
32nd cycle and the last 1,024, about 8 % of the bytes of every cycle. An
omitted cycle lies inside a run or a stretch of non-qualifying cycles, so the
retained rows alone read the recorded `clock_start` back: from `sim/`,
`harness.dut.clock_start_from_rows(harness.dut.read_clock_table(path, vdd))`
with the unit's `observed_condition.vdd_v`. Another duty or level limit cannot
be tested on every cycle without rerunning the deck. Records written before
the table was thinned keep every cycle in
`<unit>.enabled_clock_cycles.txt.gz`, unchanged, and read back the same way.

Standby measurements start 10 µs and end 110 µs after the falling
EN half-supply crossing. The final 256 complete motional cycles (or all
available if fewer) give observed swing, pooled RMS and mean supply current
even at points without sustained oscillation.

Before recording, `analyze` compares the run's PDK and simulator versions
against `toolchain.json`. Remote runs require worker metadata in the report.
Deliberate drift requires `--allow-toolchain-drift` and is recorded in the
environment. Supply `--supersedes <record-id> --supersession-reason <reason>`
when a new run corrects earlier evidence.

KLT supports local probes (`--backend local`) or a local worker pool
(`--backend local-parallel`) when the fleet is unavailable. Set `PDK_ROOT`
to the verified gf180mcu install for local runs.

### Extracted netlists

`--dut-netlist <file>` reads the `--dut` subcircuit from another file, relative
to the repository root, and `--gds <file>` records the layout it came from by
path and sha256. The decks are otherwise unchanged, and the record names both
digests and states what such a run does not cover. The parasitic-extracted
`pierce_osc_v3` takes several times longer to simulate than its schematic, so
raise the per-deck timeout with `--tran-timeout-s` and split the request with
`--max-units-per-job` and `--job-timeout-s` (the decks of one job run
concurrently). For mode N, from `sim/` (mode H: `--fixtures H --enabled-ms 5.0`):

```sh
python3 -m harness.dut compose --dut pierce_osc_v3 \
    --dut-netlist layout/reports-r3/pierce_osc_v3.pex.spice --gds layout/gds/pierce_osc_v3.gds \
    --fixtures N --full-grid --enabled-ms 3.2 --step-divisor 40 --image-profile simlong \
    --max-workers 8 --tran-timeout-s 6800 --max-units-per-job 13 --job-timeout-s 7200
```

The split relies on a 13-deck job holding at most 7 transients, so that 8
workers run them all in one wave and the job's wall time stays within one
6800 s deck timeout, under the 7200 s bound. Recheck this if the grid size,
job size or worker count changes.

A grid collected across several submissions of one composed request (for
example, finished jobs re-attached and the rest submitted later) is analyzed as
one record: give `harness.dut analyze` every `-o` directory and repeat
`--report`. The reports must agree on the backend and simulator, and no unit
may have run in two of them (an entry for a unit that did not run gives way to
one that did). Each report is archived in the record's bundle.

`python3 -m harness.compare` writes the schematic, extracted and change table
of two records per mode to `dut-feasibility/comparisons/`.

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

A batch request whose decks cannot finish inside the fleet's default
whole-job ceiling adds `--image-profile simlong`, which the request carries
as `batch.image_profile`. The collector takes a fleet run's PDK stamp from
the worker's own report (`pdk.version`, or the first line of
`pdk.stamp_text`), and only when the worker reports `stamp_scope`
`executed` with no staged models. A stamp that describes the image tree
instead of the models that ran is recorded as `unknown`, which the pin
check refuses as drift.

Each new bundle includes the KLT request, execution report, unit manifest
and executed decks. The record gives commands to replay those decks on the
backend it ran on. For a fleet record, a local rerun is offered only as a
labelled departure. That backend is the one the KLT report names. For a
report that names none, `analyze` takes `--backend` if it is given and
otherwise the `backend` field of the archived request, and the record says
which. It refuses a run that none of the three identifies, and any name
other than KLT's `local`, `local-parallel`, `remote` and `batch`.
Corrections to the text of finished records are in
[`dut-feasibility/README.md`](dut-feasibility/README.md#corrections).
The collector checks the embedded candidate, crystal, loads, integration
step and enable timing. The unit JSON reports the frequency interval due
to locating two half-supply edges on the export grid. Step refinement
separately tests integration error. The `observed_envelope` checkpoints
track mean swing and RMS over 256-cycle windows at increasing times.
The 90% crossing and the start of the observed 1% suffix in this object
use the last observed window as a provisional reference. The graded timing
rows require a bound on the remaining drift.

## Noise measurement flow (`harness/noise.py`)

PHASE-NOISE and PERIOD-JITTER of the buffered clock into 50 fF, against the
pinned specification draft `e51a57f` (issue #6; record under
`noise-qualification/`). ngspice-47 has no `pss` and open-source Xyce 7.10 has
no oscillator or transient noise analysis, so both rows come from the
noise-enabled transient ngspice does offer: `TRNOISE()` independent sources
(Gaussian samples of RMS `NA` spaced `NT` and joined linearly), or the held
behavioural source selected with `source="held"`. Both use the nominal
low-frequency one-sided normalization `2 NA^2 NT`. The held B-source hashes
`floor(time / NT)` and repeats on this simulator build. Its zero-order hold
multiplies the sequence PSD by `(sin(π f NT)/(π f NT))²`. At 200 MHz the
hold alone costs 3.92 dB at `NT = 2.5 ns` and 0.91 dB at `1.25 ns`.
Section 13 of the qualification record measures the stream dependence at
+10 kHz. PHASE-NOISE is the one-sided phase PSD of
the CLK_OUT fundamental at +10 kHz by demodulation (ENBW ≤ 1 kHz, ≥ 20 averaged
spectra), reported as `L = 10 log10(S_phi/2)`; PERIOD-JITTER is the sample
standard deviation of the 10,000 periods between 10,001 interpolated rising
half-supply crossings of the 200 MHz single-pole filtered output. A record too
short, or a noiseless one, leaves its row `incomplete`. The phase demodulator
filters harmonics on the uniform input grid before downsampling and discards
anti-alias filter initialization. Each non-overlapping Hann segment contributes
one density at exactly +10 kHz. At a 100 kHz demodulated sample rate, collect
at least 30.2 ms of usable data for 20 segments of 1.51 ms each. The planted
deck uses 16 export samples per nominal carrier period and band-limits the
phase modulation to separate it from the mixer images. The DUT deck uses 100
export samples per nominal period. An exported record is accepted when every
sample lies on the ideal uniform grid to within 1e-3 of a step or 1e-9 of the
record (the rounded export times and this build's slow grid drift) and is put
on that grid before it is demodulated. Use `phase_row(t, clk, deck, level)` for
PHASE-NOISE and `jitter_row(t, filtered_clk, deck, level)` for PERIOD-JITTER.
Both return a `status` that excludes the disconnected RC control and keeps
motional-only DUT measurements `incomplete`, with the measured values available
for diagnosis. The effective `notrnoise` setting disables only `TRNOISE`.
A phase trace with too few crossings to measure the carrier
returns zero spectra and an incomplete status. A short jitter trace reports the
observed period count. The generated transient controls explicitly enable
TRNOISE with `unset notrnoise`. The [phase-noise calibration and example](noise-qualification/README.md#7-phase-noise-bandwidth-calibration-and-row-correction--2026-12-21)
show how to reproduce these measurements.

Engine behavior observed on ngspice-47 and recorded under
`noise-qualification/`:

* A `TRNOISE` interval boundary must not meet a piecewise-linear breakpoint
  (EN ramp, seed release): the transient aborts with `timestep too small`.
  `check_noise_interval` refuses such a deck; choose an interval that does not
  divide the breakpoints.
* For the DUT decks, `check_export_grid` requires `tmax <= TSTEP`. The nominal
  DUT runs exported at the requested spacing with equal steps, while larger
  solver steps can leave missing rows. The noise deck defaults to `T/100`
  for both steps and linearizes the exported clock signals onto that grid.
  The settling deck defaults to `T/40` for both steps.
* Export at more than twice the noise bandwidth after any measurement filter,
  or the out-of-band noise aliases into the record (a 250 MHz-wide source
  exported at 50 MS/s reads ten times its PSD).
* The `1/f` term `TRNOISE(0 NT NALPHA NAMP)` follows `NALPHA` only up to about
  1 MHz and then flattens into a white floor that grows as `NT` shrinks;
  `NALPHA` of 2 yields no output. Its level is measured (`flicker_gain`), not
  derived.
* Every `TRNOISE` sample boundary restarts the integration and costs a
  high-Q ring a fixed fraction of its amplitude (1.24e-4 at `tmax = T/40`,
  scaling with `tmax^2`): a numerical decay of `1.24e-4 / NT` per second for
  the N fixture, whatever deck the source is in. The candidate cannot start
  with `NT` below 22 ns and needs `NT` of about 2 µs to keep the growth-rate
  bias under 1 %, so only narrow-band noise (the motional resistor's) can be
  injected into its transient on this engine — and an interval near the
  carrier period puts a hold null on the carrier: a source held 40 ns shows
  strong attenuation at 24 MHz (−28 dB for the zero-order hold). In the
  disconnected RC control (`dangling=True`), `ring_growth` with the held
  source reproduces deterministic growth at `NT` of 2.5 and 4 ns
  (`tmax = T/40`). With `TRNOISE` at 4 ns the same control decays.
* The 200 MHz measurement filter (the period-jitter row's, built by
  `filter_lines`) changes the solver's step sequence and with it the
  numerically biased steady state of the candidate: at `T/40` a deterministic
  deck with the filter settles 0.013 % lower in swing and about 200 ppm lower
  in period than without it, at `T/100` its adjacent-window period changes by
  −42 ppm against +8.5 ppm without it, and at `T/200` by −2.4 ppm. Applying
  the filter before export smooths the clock edge. Applying it digitally
  (`jitter_filter="digital"`) to a sparsely sampled edge can introduce
  crossing errors, as demonstrated by the noiseless trapezoid control.
  The filterless deterministic decks read 260 ps of digitally filtered
  period wander at `T/40` and 18 ps at `T/100`, while the deck-filtered
  baselines read 4.87 ps at `T/100` and 1.25 ps at `T/200` (noise
  qualification record, section 16). Differences between the decks include
  changes in the solver trajectory. Start the noise-enabled convergence
  comparison at `T/100` and `T/200`, doubling noise bandwidth at the finer
  step. Refine further if the measured jitter change exceeds 5%.

Device noise: ngspice evaluates the BSIM4 thermal and flicker noise of the
GF180 devices only in the AC `.noise` analysis. `calibrate_device_noise`
derives the transient sources of one device at one bias from that analysis —
a white `TRNOISE` current source (`NA` from the thermal component, `NT` of
2 ns) and a 1/f one (`NAMP` and `NALPHA` from the flicker fit at `DEVICE_NT`
and `DEVICE_FLICKER_NT`) across drain and source — and compares the transient
with the AC analysis through a 1 MHz sense filter. The fixed-bias NMOS bench
calibrates the flicker gain on a separate 30 ms probe. At 1 MHz it averages
750 Hann spectra from the 6 ms device waveform and checks the result against
the AC total within ±1.5 dB. The 10 kHz check requires at least 50 ms.
[Measured spread and wrong-level control](noise-qualification/README.md#22-fixed-bias-nmos-device-source-spread--2026-12-22).

The thermal tolerance applies through 1 MHz and the AC total tolerance
through 5 MHz. The 10 MHz readings are
diagnostic because of residual thermal aliasing and the flicker cutoff.
The calibration covers one bias; `source="held"` selects the held white
source and `flicker="held"` the held 1/f network, so that no `TRNOISE`
source remains in the deck. Its white readings are those of the sequence on
the record, so they are the same for every device.

The held 1/f network (`flicker_network_lines`, `flicker_sections`): the unit
variance held sequence of another stream through 67 first-order RC low-pass
sections whose poles run from 39 Hz to 164 MHz, summed in amplitude with
gains proportional to `f^-alpha/2`. The sum of such sections follows any
`a f^-alpha` with alpha near 1 (the GF180 flicker exponents are 0.95 and
1.12) without a measured generator level; `flicker_response_db` is its
analytic deviation from the law and `flicker_ripple_db` the largest one over
the band from +10 kHz to 5 MHz (within `FLICKER_RIPPLE_DB`, reached at the
band edges; the law is held to 0.4 dB from +10 kHz to 1 MHz). The level of
a held stream is not white at every offset (`held_spectrum`), so the
calibration reports the level of each of its streams at the check
frequencies over the record (`sequence_level`) and `flicker_stream` selects
the network's. An `.ic` line starts the sections
discharged, since the operating point would otherwise place the input on
every capacitor. Above 5 MHz the network falls below the law and the white
source carries the total.

Switching-bias coverage: `switching_noise` exports every node the candidate's
instances touch from a settled `dut_settling_deck` (`node_vectors`), samples
the `(vgs, vds, vsb)` of each of the 25 instances over the last nominal
period (`dut_devices`, `switching_biases`) and evaluates the AC `.noise` of
each instance at each sample in one simulator process (`switching_noise_deck`).
`switching_summary` gives the period-stationary source of an instance (the
time-average of its cyclostationary noise), its peak-to-average thermal ratio
and the share of the AC total that the two transient sources do not carry.
The held source's level is read per stream, interval and record with
`held_spectrum` (the sequence alone, relative to `2 NA^2 NT`) and
`hold_power_db` (the zero-order hold); it is flat within ±0.2 dB from 24 MHz
to 200 MHz and departs from nominal by up to −6.4 dB at +10 kHz.

Candidate settling: `dut_settling_deck` holds EN until `t_en_fall`, measures
the swing and motional RMS current in each window of `settling_windows` inside
the simulator and exports the fine record of the last 520 nominal periods
(`ss.txt`); with `jit_cycles` it exports the last cycles of CLK_OUT and the
filtered clock (`jit.txt`). `jitter_filter` selects where the 200 MHz
measurement filter acts: `"deck"` (default) builds it from ideal elements in
the deck and exports the filtered clock beside the raw one; `"digital"` leaves
it out of the deck, exports the raw clock alone and `settling_result` applies
`single_pole` to it. `settling_result` reads a run back: trajectory,
`dut.stability`, the clock of the last window and the jitter row with
`period_wander` (the sample standard deviation of the periods and each
500-period block, RMS of adjacent period differences, and block means) and,
for a deck-filtered record, `filter_agreement` (the deck-filtered crossings
matched by time to the digital filter of the raw record of the same run,
within a quarter of the shortest observed inter-crossing interval).
It interpolates the rising crossings of the filtered clock once: the
agreement matches every one of them, and the row and its wander share the
last 10,001, or all of a shorter record. `edge_jitter_row` and
`edge_filter_agreement` are the row and the agreement from crossings already
measured; `jitter_row` and `filter_agreement` take the waveform.
Short jitter records report the available periods, and unavailable
statistics are NaN. Export spacing limits the accuracy of digital filtering
of an unresolved edge (noise qualification record, section 16).

The candidate's own noise in its deck: `dut_injection(summary, dut_lines,
resistances, temp_c, nt)` builds the transient sources of every instance from
a `switching_noise` result (the committed form is
`noise-qualification/switching-sources.json`) and from the measured resistance
of each resistor instance (`dut_resistors`, `resistor_reference`): a held
white current source across drain and source at the period-averaged thermal
PSD, the held 1/f network of the fitted flicker law between the same nodes
unless it is below 1 % of the thermal noise at the offset, and a held current
source of `4 k T / R` across each resistor. Its pin-to-bulk capacitors stay
on the original pins. The `injection` argument of
`dut_noise_deck`, `dut_settling_deck` and `ring_growth` adds them; the deck
header lists the connected source groups (`deck_sources`) and the held
injection interval (`injection_nt`). Rebuild the injection when changing the
hold interval for a bandwidth comparison. In a settling deck, `nt=None`
omits crystal noise and still permits device and resistor excitation.
Every source has its own `(stream, shift)` — `held_noise_expression` advances
the sequence by an integer number of samples and `device_streams` alternates
the NMOS white sources on streams 0 and 1, the PMOS ones on 2 and 3, with
each 1/f network on the other pair — and `stream_correlation` reads their
mutual correlation over a window. ngspice-47's `.noise` evaluates no noise
for a resistor whose value depends on a node voltage, so the body of the
PDK's `ppolyf_u_1k` is silent in the AC analysis (`resistor_model_probe`);
the transient source carries the Johnson noise of the measured resistance
instead. The deck is still ineligible for both rows: the level of the held
streams at +10 kHz needs its per-deck correction, and the stationary source
of a switching instance is an approximation. Section 18 of the noise
qualification record gives the short full-injection ring run and resistor
transfer controls.

The cheaper form of the same sources, for runs of the settled candidate:
`dut_injection(..., summer="native", poles_per_octave=FLICKER_POLES_CHEAP,
level=FLICKER_LEVEL_QUIET)`. `summer="native"` sums a network's sections with
one linear voltage-controlled current source each in place of one behavioural
sum; one pole per octave (23 sections for 67) follows `a f^-alpha` as closely
(`flicker_ripple_db(..., poles_per_octave=1)`); and `level` drives the linear
sections at 1 nV with the summing gains divided by it, which keeps them under
the absolute floors of the engine's truncation-error test, so the solver no
longer refines its step at every sample change of every section. The defaults
(`"behavioural"`, three poles per octave, 1 V) compose the earlier decks byte
for byte, and the deck header records any other setting. Without the engine's
refinement the held sequence is sampled at the solver's own timepoints, which
is exact in band only when the hold interval is a whole number of maximum
steps: `hold_steps(nt, tmax)` returns that number or refuses, and a deck with
a quiet injection is refused at any other hold (`Injection.check_step`).
`flicker_step_check` is the control: a network alone at `tstep = tmax`,
exported at the solver's timepoints (`flicker_network_probe_deck(...,
interp=False, digits=15, account=True)`; `transient_points` reads the accepted
and rejected timepoints of `rusage all`) and compared with the closed-form
response of its sections to the same sequence (`flicker_network_reference`).
Section 20 of the noise qualification record gives the cost profile, the three
controls and the fleet runs of the candidate with this set.

The output chain alone: `buffer_deck` puts the ten instances behind the first
buffer on the top level, EN at VDD, CLK_OUT on the 50 fF load behind the
measurement filter, and drives their input with one recorded period of the
crystal node (`drive_lines`, a repeating PWL source), so the chain is
periodically excited and settled from its first period. With the injection's
source records its sources are period-stationary; with their `thermal` and
`flicker` profiles as well, each source is scaled by the square root of its
profile over the drive period (`profile_modulator`), the cyclostationary
source of a periodically driven instance. The last `cycles` periods of CLK_OUT
and the filtered clock are exported to `jit.txt` at `export_per_cycle` samples
per period (100 by default). The deck is not the candidate: its `jitter_row`
status measures the chain, not the DUT row (noise qualification record,
section 17). The stationary chain measurements did not converge across
`T/100`, `T/200` and `T/400`, nor between 100 and 200 export samples per period; at 100
per period the raw clock's edge is under-sampled. Section 18 withdraws the
section 17 cyclostationary comparisons after correcting the flicker modulator.
Section 20 reads the grid of `noise-qualification/chain_grid.py` on the fleet
through `T/800`, and a series at one hold interval (one sequence of every
source at one bandwidth, only the step and the export differing): the step
alone lowers the filtered reading by 28 to 42 % per halving down to `T/800`
(3.84 to 1.19 ps), so the scatter is a timestep error and not the statistics
of the record, and no setting has yet been confirmed within 5 % by the next
finer one. `buffer_deck` takes the form of the 1/f networks as `dut_injection`
does (`summer`, `poles_per_octave`, `level`); at a level other than 1 V the
hold must be a whole number of maximum steps. In the fourth grid of
`chain_grid.py`, the cheaper configuration reads 1.1568 to 2.1903 ps across
four cells at the same hold. No successive step agrees within 5 %. At `T/100`
it reads 1.86 ps below the 1 V configuration. The summer, pole count and
section level change together in that comparison (section 21).

The settling deck exports `jit_per_cycle` samples per nominal period, with a
minimum and default of 40. The export interval must be at least the solver's
maximum step (`check_export_grid`). At `T/100` with the filter in the deck,
the deterministic and every-source readings are 4.87 and 53.81 ps RMS at
40 samples per period, and 54.24 and 46.87 ps at 100 samples. The 100-sample
deterministic trace shows large cycle-to-cycle variation until 5.81 ms.
Sampling the same sine at the two densities also reproduces the observed
shift in estimated motional RMS current. The controls leave the numerical
and injected-noise contributions to the every-source readings unresolved.
With digital filtering at 100 samples per period, the deterministic and
motional-only readings are 11.62 and 16.75 ps. Both DUT noise rows remain
`incomplete` (section 21).

Section 23 collects that every-source record (10.73 ps filtered RMS, compared
with 11.62 ps for the deterministic control) and gives `dut_settling_deck`
a settled start. The parameter `seed_a` names the motional inductor's seed current, and
`noise.settled_seed()` is the settled one, delivered as the inductor's `ic`
under `uic` with no seed source, so that two milliseconds enabled carry a
settled record and a `T/200` deck with every source fits one fleet job. From
that start the deterministic and motional-only decks read 11.01 and 12.72 ps
at `T/100` and 1.16 and 1.49 ps at `T/200` (halved step and hold, doubled
export). With every source enabled, the observed filtered RMS falls from
85.45 to 2.40 ps, a 97.2 % change against the 5 % tolerance. The physical
contribution to the finer reading remains undetermined. `noise.step_convergence`
makes the draft's comparison of two steps, and `noise-qualification/seeded_pair.py`
composes the six decks at their recorded hashes. Both DUT noise rows remain
`incomplete` ([section 23](noise-qualification/README.md#23-the-every-source-t100-record-without-the-deck-filter-and-the-halved-step-pair-from-a-settled-start--2026-12-23)).

Section 24 corrects one cell of that entry's twins table: the `ss.txt` prefix
of `seed_t200_mot`, recorded with fifteen characters, is `c7515a325d595e30`
from the collected job. `NoiseRecord` in `test_noise.py` reads the record and
holds every table column headed `(first N)` to N lowercase hex digits, so a
prefix that loses a character on its way into the record fails the hermetic
tests ([section 24](noise-qualification/README.md#24-the-corrected-sstxt-prefix-of-seed_t200_mot-in-the-section-23-twins-table--2026-12-23)).

Section 25 measures each of the 48 held sources of the nominal deck at
its own stream and integer shift at +10 kHz, in two disjoint 33 ms windows,
with `noise.held_spectrum(..., shift=)`: a gain fitted in the first window
keeps 42 of 48 sources at the 2.5 ns hold and 39 of 48 at 1.25 ns within
the ±1.5 dB calibration tolerance in the second; the largest residual is
2.73 dB. The `mdp2` flicker input planted on an ideal 24 MHz clock
(`noise.planted_phase_deck(..., shift=)`) reads −118.46 and −118.59 dBc/Hz in
the second windows against −118.45 and −118.68 predicted from the fitted
gains, and all four controls fail the −130 dBc/Hz row. The levels are
measured at the source and at one offset; their transfer to the buffered
output is not yet shown. Both DUT noise rows remain `incomplete`
([section 25](noise-qualification/README.md#25-held-source-levels-at-10-khz-for-the-nominal-deck--2026-12-23)).

Section 26 starts the every-source deck on its limit cycle within 100 µs
(`seed_a=`), saves only the exported vectors (`save_exports=True`) and gives
each run its own noise realization (`shift=`), so a deck fits the fleet's
`sim` profile. The filtered period RMS is 1.938 ps at `T/400` and 1.884 ps at
`T/800`, inside the draft's 5 % rule, for one realization at each step; eight
others at `T/400` spread from 1.71 to 3.26 ps. At `T/200` the clock falls in
and out of a state whose edges alternate from cycle to cycle, so the 24
phase-noise realizations pooled by `noise.phase_ensemble` are recorded as a
failed measurement. `static_injection.py` compares the MOS sources with ngspice's AC
noise of the whole candidate at a static bias. Both DUT noise rows remain
`incomplete`
([section 26](noise-qualification/README.md#26-the-jitter-pair-at-t400-and-t800-24-phase-noise-realizations-at-t200-and-the-mos-sources-against-ac-noise--2026-12-23)).

Section 27 traces the alternating edges to ngspice's `trtol`: at its default of
7 the solver takes no smaller steps through the clock edges
(`solver={"trtol": …}` in `dut_settling_deck` and `buffer_deck` lowers it).
With a lower `trtol` the jitter pair agrees within the draft's 5 % over eight
noise sequences at each step: 1.819 ps RMS at `T/400` and 1.886 ps at `T/800`.
`held` streams 4 to 7 (`noise.DENSE_STREAMS`) have a level at +10 kHz that
averages out over realizations, which streams 0 to 3 do not. They end where
ngspice loses count of the turns of a sine's argument: from index
1,349,303,771 of a stream of constant 10 (1,499,226,412 of constant 9) on, the
deck still exits 0 on another sequence. `held_noise_expression` refuses a
dense source whose shift plus the holds to the deck's stop time reaches that
index. Every deck of `harness.noise` passes its stop time (`t_end`); the
recorded decks leave 1.0e8 holds or more to it.
PHASE-NOISE still has no estimate: at `T/200` a step count that varies from cycle
to cycle modulates the carrier (24 records pool to −113.7 dBc/Hz), so it needs
`T/400` or finer.
`chain_noise.py sensitivity` computes the noise of the output chain from
deterministic edge shifts: with 1/f sources that follow the switching instead
of their period average its 1/f phase noise at +10 kHz is −152.7 dBc/Hz, 20.5 dB
higher. Both DUT noise rows remain `incomplete`
([section 27](noise-qualification/README.md#27-the-solvers-tolerance-at-the-clock-edges-the-jitter-pair-over-eight-realizations-and-an-output-chain-with-switching-noise--2026-12-23)).

Section 28 moves the phase records to the dense streams at `T/400` with
`trtol` 1/16 (`dense_steps.py`): eight full records pool to −140.78 ± 1.41
dBc/Hz at 986.8 Hz ENBW, 27 dB below section 27's `T/200` reading. All settle,
and eight spectra are fewer than the draft's 20. At `T/400` the sparse and the
dense streams read within 1.2 dB at +10 kHz, so that reading is not the
streams'. The dense `T/800` corner that decides the 8 dB to `T/800`, and the
other sixteen records, are submitted and not collected. Two jobs were killed at
their unit bound on an m6i.4xlarge, a `T/800` jitter record at the `sim`
profile's 3460 s and a `T/400` phase record at `simlong`'s 7000 s, so every job
of that script is composed on `simlong`. Both DUT noise rows remain `incomplete`
 ([section 28](noise-qualification/README.md#28-the-dense-streams-at-t400-eight-phase-records-and-three-corners-of-the-solver-or-streams-square--2026-12-23)).

Section 29 collects the fourth corner of that square: on the dense streams
`T/800` reads −144.5 dBc/Hz at +10 kHz against −141.7 at `T/400`, 2.75 ± 1.85 dB
where the sparse streams fall by 8.36 ± 3.26 dB, so most of section 27's 8 dB
is the sparse streams' own change of level between holds. The dense jitter
pair is 1.820 to 1.889 ps, 3.62 %, inside the 5 % rule. `dense_steps.py failed`
reads the units of a job the unit bound killed from the runner's `unit.json`:
the sixteen remaining phase records were at 83 to 93 % of the record in 7000 s
on an m6i.4xlarge, and four resubmissions were refused for capacity. Both DUT
noise rows remain `incomplete`
([section 29](noise-qualification/README.md#29-the-fourth-corner-of-the-square-at-t800-and-the-two-phase-jobs-the-unit-bound-killed--2026-12-23)).

Section 34 is the amplitude control of that reading: `dut_settling_deck(..., psd_scale=0.1)`
renders the every-source `T/400` deck with every white source at √0.1 of its
amplitude and every 1/f section at √0.1 of its gain, the streams, shifts, hold,
step and tolerance unchanged, and its header says `source_psd_scale=0.1`
(`noise.source_psd_scale`); an injection built at another scale is refused
(`Injection.check_scale`), and a deck at another than the measured scale is a
control, never a row. With every source at a tenth the period jitter falls to
0.5781 ± 0.0020 ps from 1.820 ± 0.006, the square root of the scale, and the
pulse width of CLK_OUT from 7 to 20 kHz by 9.87 ± 0.11 dB record by record; the
mean of the two edges, which the PHASE-NOISE row reads, does not fall, and the
candidate with no source in it reads −134.54 dBc/Hz there in one window and
−147.86 in the next. The reading at +10 kHz is the deck's own. Both DUT noise
rows remain `incomplete`
([section 34](noise-qualification/README.md#34-the-amplitude-control-every-source-at-a-tenth-of-its-psd-and-the-candidate-with-no-source--2026-12-24)).

That reading is the solver's truncation error, and the step sets it
([section 35](noise-qualification/README.md#35-the-solver-search-the-decks-own-reading-at-10-khz-is-the-truncation-error-of-the-step-and-the-t800-deck-without-a-source-stands-under-the-candidate--2026-12-24)).
The same source-free candidate at `T/800` reads −163.55 dBc/Hz from 7 to
20 kHz in one window and −156.24 in the next, against −134.54 and −147.86 at
`T/400`, and its raw periods wander 0.0206 ps against 0.1616: `T/800` is the
deck whose own reading stands under the candidate's computed −151.4. `reltol`
moves it less (`solver={"reltol": 1e-4}`, with `method` for `trap`, `gear` or
`traponly`, are the other cards `noise.solver_line` takes): at `T/400` a tenth
of the default reads −155.82 and then −140.36 in the next window, which also
fails the settling check. The line of section 33 stands at the beat of the
carrier with the maximum step in every record and in none of the tolerances.
`T/400` phase records on the reference deck would read the deck, not the
candidate. The row's records are the `T/800` ones unless `T/400` at `reltol`
1e-5, which reads −161.91 in its one window, also stands under the candidate
in its second, not yet run.

It does, narrowly
([section 36](noise-qualification/README.md#36-the-tightest-t400-deck-in-its-second-window-the-t800-decks-at-reltol-1e-5-and-in-later-windows-and-what-an-every-source-phase-record-costs--2026-12-24)):
`T/400` at `reltol` 1e-5 passes the settling check in its second window and
reads −153.01 dBc/Hz from 7 to 20 kHz, 1.6 dB under the candidate's computed
−151.4, −155.49 in power over its two windows; at +10 kHz alone the second
window's bin reads −150.58, at the candidate's level, where every `T/800`
window reads under it. What every setting costs is the points it takes, and
`solver_search.py cost` prices an every-source phase record from them: 6,148 s
at the reference, 0.85 of the fleet's 7200 s unit ceiling, and 1.3 to 2.3
ceilings at every setting that reads under the candidate. No deck of the
search is both quiet and within the ceiling: the PHASE-NOISE row needs a deck
with fewer sources, a transient continued across jobs, or a longer ceiling.

The deck's own reading in the lowest band is the run's
([section 37](noise-qualification/README.md#37-the-t800-reference-in-its-fourth-fifth-and-sixth-windows-and-the-same-decks-from-another-seed-the-reading-in-the-lowest-band-is-the-runs--2026-12-24)):
the `T/800` reference does not rise over its run; it moves. Its fourth, fifth
and sixth windows read −165.09, −166.30 and −156.05 dBc/Hz from 7 to 20 kHz
against −163.55, −156.24 and −153.61 in its first three, −157.70 ± 2.23 in
power over the six, every window and every bin at +10 kHz under the
candidate's computed −151.4, with the swing settled to ppm. Started from
section 23's seed instead of section 26's, the same deck reads −150.40 in its
first window, at the candidate's level, and the deck at `reltol` 1e-4 reads
−152.42 where the reference's start gives −170.83. The line and the adjacent
periods are each twin's own; what moves is a red departure of the edge under
6 kHz (0.830 against 0.0600 ps), which follows the amplitude while that is off
by tenths of a percent and at the reference's level moves nine times between
windows. A record carries the departure of its own start: the eight `T/800`
records of section 29 ran from the reference's start over its first three
windows, and no record is to be made on a continued or another start until its
source-free windows are read. Whether the sources leave the drift alone is the
amplitude control of section 34 at `T/800`, not yet run.

They do not leave it, because it is not there to be left
([section 38](noise-qualification/README.md#38-the-amplitude-control-at-t800-the-rows-quantity-falls-by-the-full-scale-and-the-decks-own-reading-is-not-in-it--2026-12-24)):
the amplitude control at `T/800` (`amplitude_control.py`'s `tenth-800-a` and
`tenth-800-b`, the twins of section 29's `split-800` with every source at a
tenth of its PSD, two pools of four on the `simlong` profile) reads the mean
of the two edges at −156.30 ± 0.50 dBc/Hz from 7 to 20 kHz against −146.53 ±
0.54 at the measured level, a fall of 9.77 ± 0.73 dB where the scale is 10,
record by record −9.73 ± 0.47 dB, and in the bin at +10 kHz a fall of 10.82 ±
1.55 dB. What does not fall is −168.75 dBc/Hz by the control and −163.5 at one
standard error: the departure the deck shows without a source (−163.55 in this
window) is not resolved in the every-source deck, so the `T/800` reading at
+10 kHz is the sources' to within a tenth of a decibel, 4.8 dB above the decks'
computed content of section 31. The period jitter falls from 1.8889 ± 0.0059 to
0.5981 ± 0.0018 ps, where the sources alone give 0.5973. Under 6 kHz the
departure does not fall with the sources (0.033 to 0.344 ps at a tenth against
0.090 to 0.377 at the measured level and 0.0600 without a source): it is the
deck's own, below the row's offset. `amplitude_control.py` takes the step in
`STEPS` (`tenth_unit(r, steps)`), reads the control at either step beside the
twins of that step (`amplitude`, `jitter`, `bands` and `summary`; `bare` and
`kept` for what the control says the deck reads by itself), appends sealed runs
to its four tables once each (`collect`, `reading_tasks`) and writes the red
departure of every record to `amplitude-control-red-20261224.csv` (`red`, with
`red_content`, `red_tasks` and `red_table`).

The draft's planted control is shown on the candidate at the row's length
([section 39](noise-qualification/README.md#39-the-drafts-planted-control-on-the-candidate-at-the-rows-length-the-plant-read-within-a-decibel-of-its-closed-form-in-the-rows-band-and-its-window-in-the-sidebands-about-the-carrier--2026-12-24)):
the −120 dBc/Hz plant alone in the candidate, `T/400`, `trtol` 1/16, the dense
streams, over 1.85 ms, in five windows (`draft_plant.py`'s `draft-400-a` and
`draft-400-b`, two pools of three on the `simlong` profile beside the candidate
with no source), reads −0.66 ± 0.72 dB from its closed form from 7 to 20 kHz
and +0.71 ± 0.43 dB from 20 to 60 kHz in the mean of the two edges over 20
segments, and −0.14 ± 1.03, +0.38 ± 0.82 and +0.62 ± 0.58 dB at +10, +30 and
+100 kHz in five single bins of the first segment: within the ±1.5 dB of
section 13, and over the −130 limit in every record. In the row's own bin one
spectrum of 986.8 Hz ENBW a record reads −116.28 ± 1.35 dBc/Hz, 3.7 dB over the
plant, which five spectra of two degrees of freedom do not resolve. The
candidate with no source reads −136.59 dBc/Hz in the band. The plant's
baseband samples are its level in a window and not its window: through the
same estimator they read 0.1 to 15.7 dB under the records, and at 105 bins the
record's coefficient is collinear with them in 26 %, the 29.5 % of chance, and
with the quadrature half of the plant's sidebands about the carrier in 64 %.
A planted record is compared from here with the closed form alone
(`draft_plant.py`: `planted_clock` and `planted_row` for the baseband samples
through the row's estimator, `nominal_band` and `band_rows` for the bands
against the closed form, `sidebands`, `quadrature` and `frequency_shift` for
the two comparisons of a bin; `edges` and `sidebands` write the two tables).

The draft's plant at the step of the row's records
([section 40](noise-qualification/README.md#40-the-drafts-plant-in-the-rows-own-bin-at-t800-six-spectra-read-it-at-12001--117-dbchz-and-the-rows-band-to-within-a-decibel-of-its-closed-form--2026-12-25)):
the −120 dBc/Hz plant alone in the candidate at `T/800`, `trtol` 1/16, the dense
streams and 800 exported samples per period, over 1.85 ms, in twenty
realizations (`draft_plant.py fine`'s `draft-800-a` to `draft-800-d`, four
pools of five on the `simlong` profile), of which six ran: the five of
`draft-800-c` on the fleet (`klt-sim-e4fa8f557d2d`; 3172 to 3258 s a unit on
an m6i.4xlarge, admitted at its first submission after two refusals) and
realization 1 on this host (`fine probe`, 5296 s); the other three pools
were refused the fleet's capacity at eight asks each. In the row's own bin
the six spectra of 986.8 Hz ENBW read the plant at −120.01 ± 1.17 dBc/Hz,
the records −9.14 to +2.84 dB from the closed form, and the limit rejects
it in every record, one by 0.9 dB; six spectra leave the estimator
unqualified against the draft's twenty. In the row's band the mean of the
two edges reads +0.94 ± 0.61 dB from the closed form over 24 segments, and
within the ±1.5 dB of section 13 in all five bands. A record is compared
with the closed form alone (`fine_reading`: `noise.phase_row`, the first
segment's edge spectrum and `plant_noise.nominal_level`; `fine edges` for
the bands, through `edge_row`, which now takes the hold of the plant's
samples and the deck's step; `fine summary`, `fine probe`).

The other spectra of the draft's plant at the step of the row's records
([section 41](noise-qualification/README.md#41-the-seventh-spectrum-of-the-drafts-plant-at-t800-seven-read-it-at-12040--114-dbchz-and-the-three-pools-are-refused-the-fleets-capacity-again--2026-12-26)):
the three pools that section 40 left refused were submitted again as they
stand, each under `--wait-for-capacity 600`, and refused `batch_no_capacity` a
second time at six, five and five asks (`klt-sim-d401c3bcb546`,
`klt-sim-ae35ce3635e1`, `klt-sim-ae3808c41fd5`); realization 2 ran on this
host as section 40's realization 1 did (`fine probe`, 5623 s), and its row is
appended to the two tables of section 40, whose own rows are unchanged. In the
row's own bin the seven spectra of 986.8 Hz ENBW read the plant at
−120.40 ± 1.14 dBc/Hz, the records −9.14 to +2.84 dB from the closed form, and
the limit rejects it in every record; seven spectra leave the estimator
unqualified against the draft's twenty. In the row's band the mean of the two
edges reads +0.98 ± 0.52 dB from the closed form over 28 segments, and within
the ±1.5 dB of section 13 in all five bands. `draft_plant.py` names the
realizations of each section (`FINE_READ`, `FINE_REST`) and `fine summary`
pools every record; section 40's tests read its section alone.

The pool of the draft's plant at the step of the row's records that the fleet
ran, the one a Spot reclamation took, and the unit read on a host meanwhile
([section 42](noise-qualification/README.md#42-pool-draft-800-d-runs-on-the-fleet-and-a-spot-reclamation-takes-pool-draft-800-a-thirteen-spectra-of-the-drafts-plant-at-t800-read-it-at-12055--081-dbchz--2026-12-26)):
the three pools that section 41 left refused were submitted again as they stand,
each under `--wait-for-capacity 600`: `draft-800-a` (`klt-sim-04b4b434af97`) was
admitted at the second ask of its third submission and reported `interrupted`
1745 s in, a Spot reclamation ("job did not complete — re-run it");
`draft-800-d` (`klt-sim-850d44f9ea41`) was admitted at the first ask of its
fourth and ran its five units in 3259 s; `draft-800-b` was refused
`batch_no_capacity` at five, four, five and four asks in four submissions, and
`draft-800-a` at five and three in its fourth and fifth. Realization 3, which
the reclaimed pool was to run, ran on this host as sections 40 and 41's did
(`fine probe`, 5390 s), and its row and the fleet's five are appended to the two
tables of section 40, whose own rows are unchanged. In the row's own bin the
thirteen spectra of 986.8 Hz ENBW read the plant at −120.55 ± 0.81 dBc/Hz
(first-order standard error of the linear powers), the
records −9.98 to +2.84 dB from the closed form, and the limit rejects it in
every record; thirteen spectra leave the estimator unqualified against the
draft's twenty. In the row's band the mean of the two edges reads +0.92 ± 0.34
dB from the closed form over 52 segments, and within the ±1.5 dB of section 13
in all five bands. `draft_plant.py fine held <job | unit>` holds a record to
another run's export of the same deck, deck and outputs by SHA-256, and is to
hold the three host records to `draft-800-a` when it runs; sections 40 and 41's
tests read their sections alone.

Twenty spectra of the planted control at `T/800`, each with 986.8 Hz ENBW, meet the draft's count and bandwidth requirements. At +10 kHz their pooled level is −120.12 ± 0.73 dBc/Hz, 9.88 dB above the limit of −130 dBc/Hz. The 0.73 dB comes from the scatter of the archived powers. The independent-periodogram model predicts 0.97 dB. The twenty records use shifted windows of stream 5. Their independence at +10 kHz is unverified, so draft qualification remains `incomplete`. [Section 43](noise-qualification/README.md#43-twenty-spectra-of-the-planted-control-at-t800-and-10-khz--2026-12-26)

The twenty records of the planted control are independent spectra at +10 kHz. Read through the estimator's own demodulation, the coefficient of each record's row segment at +10 kHz pairs to |R| = 0.0207 over the 190 pairs (independent windows exceed 0.1256 in 5 % of the cases) and to 0.0090 at seven frequencies of the segment against a 0.0475 bound, and the twenty powers scatter as spectra of two degrees of freedom do (coefficient of variation 0.757 in 0.65 to 1.39, lag-1 +0.134 in −0.40 to +0.36). Each record's coefficient is the quadrature half of the plant's two sidebands at its window (coherence 0.9732 at +10 kHz, 0.9386 to 0.9827 at six bins): the plant's own stream, read as the estimator reads a record, pairs to zero over 26 windows a stride apart (0.0247 against 0.0363) and 160 disjoint windows over the engine's reach (0.0030 against 0.0058), where the first stream of resolved lines reads 0.1039 against 0.0475 and a window moved 31 µs on reads 1.0000. With count, bandwidth and independence met, the estimator is qualified on the twenty: the pooled level is −120.12 dBc/Hz, 9.88 dB above the limit, and the row's check on the pooled level is `fail`. The draft's planted control is rejected by the row's check on the candidate at the step of its records. Both DUT rows remain `incomplete`. `noise.phase_segments` exposes the demodulated record `noise.phase_noise` reads, and `noise.segment_coefficient` reads a segment at any frequency (`noise-qualification/shifted_windows.py`: `records`, `stream` and `summary` write and read the two tables). [Section 44](noise-qualification/README.md#44-the-twenty-shifted-windows-are-independent-at-10-khz-each-records-coefficient-is-the-quadrature-half-of-the-plants-two-sidebands-at-its-window-the-pairs-scatter-to-zero-and-the-rows-check-rejects-the-pooled-control--2026-12-26)

What the two lowest records of the planted control carry beside the plant (noise record, section 45): its amplitude half, at the factor it has in the other eighteen. Fitted on the two halves of the plant's sidebands at once, the quadrature half (phase) and the in-phase half (amplitude), every one of the twenty records is two complex factors of the plant's own sequence: 0.0404 for the phase half and 0.0111 for the amplitude half, −11.19 ± 0.09 dB under the first and +85.5 ± 0.5 degrees from it (jackknife over the twenty), leaving 0.26 % of the mean power at +10 kHz and 0.08 to 0.91 % at six bins, where the phase half alone leaves 3.4 to 11.9 % and halves that are not the records' leave 71 to 98 %. Both factors fall as `1/Δf`. In realizations 11 and 15 the phase half is at its two lowest draws and the amplitude half is not: they carry the plant's amplitude half, and the deck's own reading (−153.61 dBc/Hz at its highest in six windows) is 20.7 dB under it. With the amplitude half out the phase half pools to −120.13 dBc/Hz against the closed form's −120.00. Section 44's two-sideband fit paired two conjugations that do not make the normal equations; `shifted_windows.two_sidebands` is corrected (the lower weight stands 0.951 to 1.029 times the upper's at a coherence of 0.9954 to 0.9996, not 0.957 to 1.225 at 0.8962 to 0.9978) and its conclusions stand. The amplitude-to-phase path is bounded 48.9 dB under the `T/800` every-source reading and is not section 38's item 2. `noise-qualification/two_halves.py`: `fit [--out DIR]` writes the two tables from those of section 44 without running anything, and `summary` reads them. [Section 45](noise-qualification/README.md#45-what-the-two-lowest-records-carry-beside-the-plant-its-amplitude-half-an-eleventh-of-its-phase-half-and-a-quarter-turn-from-it-in-every-one-of-the-twenty-records--2026-12-27)

Where the two halves of the planted control stand and what converts its amplitude into phase (noise record, section 46): in the current's frame, by a static conversion a tenth of the direct path. The plant's stream is demodulated in the absolute time's frame, and the motional current's phase there is the seed's: read from the twenty records' own `ss.txt`, the current stands at +0.010° ± 0.045°, the clock at 12.150° ± 0.039° and the terminal voltage at 88.09°, so (upper + lower) is the plant's component in phase with the current, its amplitude half, and (upper − lower) the one in quadrature, its phase half. Beyond the resonator's half-width the crystal integrates each into the current (the amplitude from the first, the phase from the second), a quarter turn behind the modulation: section 45's two factors are 0.0404∠+88.25° on the phase half and 0.0111∠+83.73° on the amplitude half, both a quarter turn behind their own envelopes, the amplitude's −11.19 dB under the phase's and −4.52° from it. The +85.5° of section 45 is the `j` of the quadrature half, not an integration behind the amplitude's conversion. A deterministic deck with the motional resistor modulated as `Rm (1 + r cos 2 π f_m t)`, a series voltage in phase with the current and the plant's in-phase half alone, reads the current's amplitude at the first-order response `r Rm / (4 π f_m L_m)` to 0.35 % at 10, 20 and 40 kHz and the clock's phase within 7.7° of the amplitude's own phase; its twin with the inductor modulated at the same envelope reads the current's phase, and the clock's, at the first-order `l ω_c / (4 π f_m)` to 0.03 %, the free LC of the branch's own response to one part in 3000. The amplitude's conversion against the direct path is 0.309 at 10 kHz (−10.2 dB), 0.283 at 20 kHz and 0.271 at 40 kHz, at −5.4°, −5.2° and −2.9° from it, linear in the depth; the plant's twenty records read 0.276 and −4.52° at +10 kHz. Section 45's item 4 is closed: the candidate converts the current's amplitude into its clock's phase statically, through its switching, at a tenth of the direct path; section 38's item 2 stands as section 45 left it. Both DUT rows remain `incomplete`. `noise-qualification/am_pm.py`: `frames` reads the twenty records' frames from their attached exports, `free` runs the branch's free LC on the host, `compose`, `read` and `probe` run the nine deterministic units on the fleet or the host, and `summary` reads the three tables. [Section 46](noise-qualification/README.md#46-the-two-halves-in-the-currents-frame-and-the-amplitudes-conversion-read-by-a-deck-that-perturbs-the-amplitude-alone-the-quarter-turn-is-the-crystals-own-and-the-conversion-is-static-at-102-db--2026-12-27)

The candidate's noise sources read by groups on the `T/800` deck of section 29's records (noise record, section 47): the output chain's sources hold five sixths of the period jitter and leave the row's quantity at the white floor. `noise.dut_injection` takes `only`, the names of the instances and resistors that carry their sources, and `seeded_pair.deck` passes it with `crystal=False`: every kept source keeps the stream, shift and level the every-source deck gives it, so a group's record is the every-source record's twin in what it carries. Three groups at realizations 1 and 2 of `split-800`: the ten instances of the output chain (19 sources), the fifteen of the sustaining stage and its bias, and the two resistors with the crystal's `Rm`. With the chain's sources alone the filtered period RMS is 1.7183 ± 0.0057 ps against the every-source twins' 1.8876 ± 0.0007 (82.9 % of the variance; 0.7812 ps left in quadrature), where section 27's chain in its own deck computes 1.70 and 1.77 ps; the passives read 0.1519 ± 0.0025 ps (0.65 %), so 0.77 ps of the reading is the sustaining stage's sources, whose thermal path section 31 computes at 0.00005 ps. The mean of the two edges from 7 to 20 kHz reads −151.28 ± 0.64 dBc/Hz with the chain's sources, at the white floor of their own jitter (−151.55) and at the −151.1 computed for them at the `T/800` hold, against −147.08 ± 1.50 with every source: the 4.8 dB of section 38 are not the chain's. Each edge alone reads 8 to 12 dB lower without the other sources (record by record −10.52 ± 0.98 dB on the rising edge from 7 to 20 kHz), and what they add reaches the two edges in opposition: −133.9 and −133.4 dBc/Hz in the edges against −149.16 in their mean, pulse-width modulation at +10 kHz. The stage's pool was reclaimed by Spot before either unit finished (`klt-sim-75e5150cfcdd`) and returned at its second submission (`klt-sim-660c7dbf8f45`): the fifteen instances' sources alone read 0.7558 ± 0.0018 ps of period jitter, as the other two groups' readings leave them, and the mean of the two edges at −150.47 ± 0.56 dBc/Hz from 7 to 20 kHz, 21.65 dB over the −172.12 computed for them, each edge alone at the every-source level (−133.87 ± 1.11 and −133.25 ± 2.01 against −133.47 and −132.69). Over these two realizations the three groups add in quadrature to 1.8833 ps against 1.8876 ± 0.0007 and in power to −147.69 dBc/Hz against −147.08 ± 1.50: the pooled reading puts section 38's item 2 in the stage's sources. Record by record the group sum from 7 to 20 kHz is 1.17 dB above its twin in r01 and 1.87 dB below it in r02, and power addition does not exclude a transfer path the groups share. Both DUT rows remain `incomplete`. `noise-qualification/source_groups.py`: `compose`, `read`, `collect`, `probe` and `summary`, with `verify` holding the tables to the sealed exports; `summary` reading the four tables beside the every-source records at the same realizations. [Section 47](noise-qualification/README.md#47-the-sources-read-by-groups-on-the-t800-deck-the-output-chains-sources-hold-five-sixths-of-the-period-jitter-and-leave-the-rows-quantity-at-the-white-floor-and-each-edge-alone-stands-10-db-lower-without-the-other-sources--2026-12-27)

The sustaining stage's fifteen instances read in three sets on section 47's `stage` deck (noise record, section 48): the bias and reference network's sources are the pulse-width modulation of CLK_OUT and four fifths of the stage's period jitter, and the pair's sources are the rest. The same `only` subset of the injection as section 47, with `crystal=False`: the pair `mdp1`, `mdp2`, `mtail`, `mlm`, `mlr` (10 sources), the bias and reference network `mnm`, `mnbd`, `mpbd`, `miref`, `mref` (10) and the enable devices (6), each at realizations 1 and 2 of `split-800` on the `sim` profile, whose ceiling the sets' decks fit (1122 to 1387 s a unit against the stage's 2109 to 2206). With the bias network's sources alone each edge of CLK_OUT from 7 to 20 kHz reads the stage's own level, −134.21 ± 0.13 and −132.48 ± 0.11 dBc/Hz against −133.87 ± 1.11 and −133.25 ± 2.01, 16.8 and 18.5 dB over their mean (−151.02 ± 1.16): the modulation section 47 found, whole. With the pair's sources alone each edge stands 7.3 to 10.4 dB under the stage's records and with the enable devices' 26 dB under, at the deck's own reading. The filtered period RMS is 0.6760 ± 0.0062 ps with the bias network's sources, 0.3285 ± 0.0018 with the pair's and 0.0976 ± 0.0017 with the enable devices', against the stage twins' 0.7558 ± 0.0018 (80.0, 18.9 and 1.7 % of the variance); the three add in quadrature to 0.7579 ps, 100.6 % of it. The mean of the two edges from 7 to 20 kHz reads −152.80 ± 2.09 dBc/Hz with the pair's sources and −151.02 ± 1.16 with the bias network's, 22.91 and 23.61 dB over the −175.71 and −174.63 section 31 computes for the two sets alike: the bench under-reads both alike, and section 47's 21.65 dB is in the path they share to the phase, not in one set's transfer. Over two realizations the mean does not add in power between them: the sets hold 58.5 and 88.0 % of the stage's power and the three add to −148.58 dBc/Hz, 1.9 dB above the stage records' −150.47 ± 0.56, record by record +3.54 dB in r01 and −0.04 dB in r02; the edges do add, to −0.92 to +1.75 dB of the every-source twins record by record. The first `simlong` submission was held at the launch by the full `simlong` slice and withdrawn; the enable pool was refused capacity once over its 600 s wait and admitted at its resubmission. Both DUT rows remain `incomplete`. `noise-qualification/stage_groups.py`: `compose`, `read`, `collect`, `probe`, `computed` and `summary`, with `verify` holding the tables to the sealed exports; `summary` reading the four tables beside the stage's records of section 47 and the every-source records at the same realizations. [Section 48](noise-qualification/README.md#48-the-sustaining-stage-read-in-three-sets-on-the-t800-deck-the-bias-and-reference-networks-sources-are-the-pulse-width-modulation-of-clk_out-and-four-fifths-of-the-stages-period-jitter-and-the-pairs-sources-are-the-rest--2026-12-27)

The bias and reference network's five instances read in two sets on section 48's `bias` deck, and the modulation's path computed (noise record, section 49): the three leads' sources are the pulse-width modulation of CLK_OUT, the reference's a seventh of it, and a displacement of `vref` moves the two edges against each other by 5 ns/V, which predicts the records to within 0.1 to 4 dB. The same `only` subset of the injection as sections 47 and 48, with `crystal=False`: the reference `miref`, `mref` (4 sources) and the leads `mnm`, `mnbd`, `mpbd` (6), each at realizations 1 and 2 of `split-800` on the `sim` profile (807 to 938 s a unit on a c7i.4xlarge). With the leads' sources alone each edge of CLK_OUT from 7 to 20 kHz reads the network's own level, −133.27 ± 1.48 and −132.28 ± 1.86 dBc/Hz against −134.21 ± 0.13 and −132.48 ± 0.11 (124.2 and 104.7 % of its power; record by record +0.70 ± 1.35 and −0.19 ± 1.75 dB), and with the reference's alone −141.98 ± 0.61 and −142.27 ± 0.52, 7.8 and 9.8 dB under them and 14 dB over their own mean (−156.04 ± 2.56). The filtered period RMS is 0.5907 ± 0.0052 ps with the leads' sources and 0.3313 ± 0.0010 with the reference's, against the network's 0.6760 ± 0.0062 (76.4 and 24.0 % of the variance); the two add in quadrature to 0.6773 ps, 100.4 % of it. The mean of the edges from 7 to 20 kHz reads −152.69 ± 0.19 with the leads' sources and −156.04 ± 2.56 with the reference's, 68.1 and 31.5 % of the network's power, 99.6 % together (−151.04 against −151.02 ± 1.16): within the network the sets add in power, where the pair's and the network's did not in section 48. The path: four deterministic decks on a host, section 35's `T/800` reference (which the deck without a current reproduces byte for byte, record `545f145bccf174d8`) with a current source into `vref`. A constant 11.15 mV moves the rising edge 56.5 ps earlier and the falling edge 54.6 ps later (half the distance of the edges 55.57 ± 0.01 ps, 4.96 ns/V, their mean 1.0 ps); at 10 kHz the rising edge carries 61.43 ps and the falling 65.57 ps in antiphase (5.49 and 5.86 ns/V) and their mean 3.82 ps, 24 dB under; at 30 kHz 5.79 and 6.61 ns/V. The AC bench of the candidate at its operating point with a unit current across each instance's drain-source port gives the impedance of `vref` (22.39 kΩ) and, with the PSDs the decks inject, `vref`'s noise at +10 kHz: 1.83e-14 V²/Hz from the reference's sources and 2.62e-13 from the leads' (the two NMOS leads' 1/f noise through `mpbd` and `miref`), 11.6 dB apart. Through the decks' transfer that is −142.03 and −141.46 dBc/Hz for the reference's edges against the records' −141.98 ± 0.61 and −142.27 ± 0.52, −130.48 and −129.91 for the leads' against −133.27 ± 1.48 and −132.28 ± 1.86, and −130.18 and −129.62 for the network's against −134.21 ± 0.13 and −132.48 ± 0.11: within 0.1 to 4.0 dB, where section 31's bench stands 22 to 30 dB under the same records in the mean of the edges. The mean is not the path's (−166.16, −154.61 and −154.32 predicted against −156.04 ± 2.56, −152.69 ± 0.19 and −151.02 ± 1.16 read): the 23 dB of sections 47 and 48 remain in the path the sources share through the oscillation. Both pools were refused capacity three and five times under `--wait-for-capacity 600` before admission. Both DUT rows remain `incomplete`. `noise-qualification/bias_groups.py`: `compose`, `read`, `collect`, `probe`, `computed` and `summary`, with `verify` holding the tables to the sealed exports; `noise-qualification/vref_path.py`: `local`, `read`, `bench`, `verify` and `summary`. [Section 49](noise-qualification/README.md#49-the-bias-and-reference-network-in-two-sets-at-t800-and-the-modulations-path-the-three-leads-sources-are-the-pulse-width-modulation-of-clk_out-the-references-a-seventh-of-it-and-a-displacement-of-vref-moves-the-two-edges-against-each-other-by-5-nsv-which-predicts-the-records-to-within-01-to-4-db--2026-12-27)

The three leads of the bias network read in two sets on section 49's `leads` deck, and the transfer of `vref` read at four more offsets on the fleet (noise record, section 50): the pulse-width modulation of CLK_OUT is the NMOS bias branch's, the PMOS diode's sources 2.5 % of its power in each edge, and the transfer of `vref` to each edge saturates by 60 kHz, the path predicting the edges to within 1 dB from 200 kHz to 1.8 MHz. The same `only` subset of the injection as sections 47 to 49, with `crystal=False`: the NMOS bias branch `mnm`, `mnbd` (4 sources) and the PMOS diode `mpbd` (2), each at realizations 1 and 2 of `split-800` on the `sim` profile (1013 to 1097 s a unit on an m6i.4xlarge). With the branch's sources alone each edge of CLK_OUT from 7 to 20 kHz reads the leads' own level, −133.55 ± 1.53 and −132.33 ± 1.87 dBc/Hz against −133.27 ± 1.48 and −132.28 ± 1.86 (93.8 and 99.0 % of its power; record by record −0.30 ± 0.05 and −0.05 ± 0.01 dB), and with the diode's alone −149.24 ± 2.22 and −147.90 ± 3.00, 15.7 and 15.6 dB under them and 16.0 and 17.4 dB over their own mean (−165.28 ± 0.44), as the AC bench's split of 15.18 dB at `vref` has them. The filtered period RMS is 0.5250 ± 0.0043 ps with the branch's sources and 0.2670 ± 0.0006 with the diode's, against the leads' 0.5907 ± 0.0052 (79.0 and 20.4 % of the variance); the two add in quadrature to 0.5890 ps, 99.4 % of it. The path, given the two sets, stands 1.2 to 3.5 dB over their edges at +10 kHz and +30 kHz, as over the leads'. The transfer: section 49's deterministic deck with its 0.5 µA sinusoid into `vref` at 60 kHz, 100 kHz, 350 kHz and 1 MHz, four decks as one pool on the `sim` profile (893 to 906 s a unit), reproducing section 49's 10 kHz deck byte for byte through the same composition. Per 11.19 mV of `vref` the rising edge carries 65.28, 65.38, 65.05 and 62.30 ps and the falling 75.15, 75.41, 75.10 and 71.83 (5.83 and 6.71 ns/V at 60 kHz, 5.83 and 6.73 at 350 kHz, 5.74 and 6.62 at 1 MHz) against 5.49 and 5.86 at 10 kHz: the transfer saturates by 60 kHz and holds to 350 kHz within 0.2 dB, the edges in antiphase to 1 MHz and their mean 21 to 24 dB under them. With the transfer at each band's own offset the path predicts the three sets' edges to within 0.4 dB from 200 to 600 kHz and within 1.0 dB from 600 kHz to 1.8 MHz, where at +10 kHz and +30 kHz it stands 0.1 to 4.0 dB over the records, and the mean of the edges 1.3 to 10.1 dB under them in every band. The band from 60 to 200 kHz is the deck's line's in every set. The three pools were submitted under `--wait-for-capacity 600` and each admitted within its wait (the branch's at its fifth ask). Both DUT rows remain `incomplete`. `noise-qualification/lead_groups.py`: `compose`, `read`, `collect`, `probe`, `computed`, `predicted` and `summary`, with `verify` holding the tables to the sealed exports; `noise-qualification/vref_offsets.py`: `compose`, `read`, `collect`, `probe`, `table`, `predicted` and `summary`, with `verify`. [Section 50](noise-qualification/README.md#50-the-three-leads-in-two-sets-at-t800-and-the-transfer-at-four-more-offsets-the-pulse-width-modulation-of-clk_out-is-the-nmos-bias-branchs-the-pmos-diodes-sources-25--of-its-power-in-each-edge-and-the-transfer-of-vref-to-each-edge-saturates-by-60-khz-the-path-predicting-the-edges-to-within-1-db-from-200-khz-to-18-mhz--2026-12-27)

The pair's, the leads' and the reference's decks at `T/800` in eight realizations, realizations 3 to 8 beside sections 48 and 49's two (noise record, section 51): the period jitter and each edge add in power across the three sets, the mean of the edges adds in power to the stage's own records where the bands resolve it, and a record's mean scatters 2 to 4 dB at +10 kHz. The same `only` subset of the injection as sections 47 to 49, with `crystal=False`, each deck section 29's `split-800` deck at its realization with nothing changed but which sources it carries; one pool a set with a worker per deck on the `sim` profile (1080 to 1387 s a unit on an m6i.4xlarge), all eighteen settled. The filtered period RMS over eight realizations is 0.3284 ± 0.0010 ps with the pair's sources, 0.5898 ± 0.0012 with the leads' and 0.3289 ± 0.0011 with the reference's, against the every-source records' 1.8889 ± 0.0059 (3.0, 9.75 and 3.0 % of the variance; in quadrature 0.7509 ps, 99.4 % of the stage's own 0.7558 ± 0.0018, 98.7 % of its variance). From 7 to 20 kHz the leads' set holds 93.0 and 90.0 % of the every-source power in the rising and the falling edge, the pair's 7.2 and 13.4 % and the reference's 8.9 and 7.2 %, and the three sets' sums stand within 0.5 dB of the every-source records in each edge and in their half-distance, record by record −0.02 ± 0.52 to +0.23 ± 0.36 dB. In the mean of the edges, the row's quantity, the three sets read −151.85 ± 1.11 (pair), −150.79 ± 0.78 (leads) and −156.11 ± 1.48 dBc/Hz (reference), 78 % of the every-source power together (−147.61 against −146.53 ± 0.54), record by record −1.27 ± 0.83 dB from the every-source twins, from −4.52 to +2.89 dB: not resolved from addition in power. That is the oscillator with every source, the output chain's included: against the stage-only deck's two matched records the sum stands +3.37 and −0.41 dB, the six new realizations cannot determine what caused the first, and stage additivity from 7 to 20 kHz stays open. From 200 kHz the three sets' means add in power to the stage's own group records to within 0.2 dB (−156.35 against −156.51 ± 0.08 and −158.43 against −158.35 ± 0.23), and from 20 to 60 kHz the sum stands 2.87 ± 0.43 dB under the every-source records in eight of eight, the chain's set's share. A band level's standard error within a record is 2.27 dB from 7 to 20 kHz, against a measured scatter of the eight realizations' means of 3.13, 2.20 and 4.17 dB: how much of it the estimator causes is open, as is the scatter of the NMOS bias branch alone. The sustaining stage's three sets hold 78 % of the every-source power in the mean at the row's band, so no cheaper deck for the row's records leaves a group out (section 36's fewer sources are closed there; a deck without the three would read 6.6 dB low by subtraction, assuming additivity). Both DUT rows remain `incomplete`. `noise-qualification/more_realizations.py`: `compose`, `read`, `collect`, `probe`, `offsets`, `edges` and `summary`, with `verify` holding the four tables to the sealed exports. [Section 51](noise-qualification/README.md#51-the-pairs-the-leads-and-the-references-decks-at-t800-in-eight-realizations-the-period-jitter-and-each-edge-add-in-power-across-the-three-sets-the-mean-of-the-edges-adds-in-power-to-the-stages-own-records-where-the-bands-resolve-it-and-a-records-mean-scatters-2-to-4-db-at-10-khz--2026-12-27)

The stage's own deck and the NMOS bias branch's at `T/800` in six more realizations, realizations 3 to 8 beside sections 47 and 50's two (noise record, section 52): the three sets' edges and period jitter add in power to the stage's own records over eight realizations, their means stand +1.94 ± 1.03 dB over them at the row's band with a record's scatter of 2.9 dB, and the branch's record scatters 3.07 dB in the mean, the estimator's own. The same `only` subset of the injection as sections 47 to 51, with `crystal=False`, each deck section 29's `split-800` deck at its realization with nothing changed but which sources it carries; one pool a kind with a worker per deck on the `sim` profile (809 to 1637 s a unit on a c7i.4xlarge and a c6i.4xlarge), all eighteen settled. The stage's own eight records read 0.7545 ± 0.0010 ps of filtered period RMS (15.95 % of the every-source variance) and −133.43 ± 1.05 and −131.96 ± 1.01 dBc/Hz in the two edges from 7 to 20 kHz (92 to 96 % of the every-source power), and −149.05 ± 0.96 dBc/Hz in the mean of the edges (56 %). Beside them at each realization the pair's, the leads' and the reference's power sum stands +0.68 ± 0.44, +0.85 ± 0.39 and +0.71 ± 0.38 dB in the rising edge, the falling edge and their half-distance at the row's band, within 0.15 dB from 200 kHz, and the period jitter in quadrature 0.7509 against 0.7545 ps (99.06 % of the variance); in the mean of the edges the sum stands +1.94 ± 1.03 dB over the stage's own records, record by record from −1.20 to +7.48 dB with a standard deviation of 2.91 dB and no correlation (0.28), not resolved from addition in power as against the every-source twins it stood 1.27 ± 0.83 dB under them, and +0.34 ± 0.15 and +0.15 ± 0.09 dB from 200 kHz. The eighth realization's +7.48 dB is one record's: its pair's record reads −147.39 in the mean, 4.46 dB over the pair's eight, where the stage's own record at the same realization, carrying the same pair's streams, reads −152.66. The NMOS bias branch's eight records read −149.09 ± 1.09 dBc/Hz in the mean from 7 to 20 kHz with a standard deviation of 3.07 dB against the within-record standard error of 2.27 dB, and hold 90 to 109 % of the leads' power in each edge (0.5264 ± 0.0010 ps of 0.5898 ± 0.0012); the PMOS diode's 3 to 4 % (0.2660 ± 0.0007 ps), and the two add in power to the leads' records in each edge and in their half-distance (−0.11 ± 0.21 to +0.17 ± 0.18 dB record by record) and in quadrature to 0.5898 ps. The cause of a record's departure in the mean is bounded at 2.9 dB and stays open; the mean of the edges is still off every computed path. Both DUT rows remain `incomplete`. `noise-qualification/stage_eight.py`: `compose`, `read`, `collect`, `probe`, `offsets`, `edges` and `summary`, with `verify` holding the four tables to the sealed exports. [Section 52](noise-qualification/README.md#52-the-stages-own-deck-and-the-nmos-bias-branchs-at-t800-in-six-more-realizations-the-three-sets-edges-and-period-jitter-add-in-power-to-the-stages-own-records-over-eight-their-means-stand-194--103-db-over-them-at-the-rows-band-with-a-records-scatter-of-29-db-and-the-branchs-record-scatters-307-db-in-the-mean-the-estimators-own--2026-12-27)

The slow transfer of each instance's port current to the two edges on the switching trajectory was measured on section 35's deterministic `T/800` deck. All seventeen units passed on fleet job `klt-sim-7b2235208ced`. The ten sustaining-stage ports were driven at 10 kHz, the five pair ports were also driven at 30 kHz, and half-current controls on `mdp2` and `mnm` were linear to about 1%. The pair's mean-edge transfer magnitude at 30 kHz is 0.96–1.23 times its value at 10 kHz. With the measured transfer held fixed within each band and the injected PSD averaged at the archive's FFT bins, the in-phase prediction differs from the pair, leads, bias network and stage means by 0.11–1.10 dB. The NMOS bias branch gives −151.18 against −149.09 ± 1.09 dBc/Hz from its eight records. Adding the measured quadrature brings the branch within 0.94 dB. For `mdp2` at 10 kHz, the measured mean-edge quadrature is −9.21 ps and the DC model predicts −4.35 ps of crossing-time shift. The individual-edge residuals and the quadrature decomposition remain open. Both DUT rows remain `incomplete`. `port_path.py verify` requires all seventeen passing sealed records. [Section 53](noise-qualification/README.md#53-drain-source-current-transfer-to-the-clock-edges-at-t800--2026-12-28)

The harmonics of the impulse sensitivity on the switching trajectory, read on section 35's deterministic deck (noise record, section 54): a current beside the carrier and beside its second harmonic moves the two edges of CLK_OUT directly, the response the current's, and in the mean of the edges the harmonic path is the direct path's own size at the white bands, where in the edges it stands 5 to 14 dB under the records. Section 35's `T/800` reference `sbase_t800` with one card, a sinusoidal current across the drain-source port of one instance at a time at section 30's amplitude and names, at `f0` + 30 kHz in the ten instances of the pair and the bias network and at `2f0` + 30 kHz in the same ten, with `mdp2` at half its current beside the carrier; two pools with a worker a deck on the `sim` profile (`klt-sim-25518b566dd0` and `klt-sim-d9777ae62b7e`, 889 to 1258 s a unit on an m6i.4xlarge), all twenty-one passed, the response linear to 0.3 per cent. Beside the carrier the edges move most through `mtail` (125.5 and 187.0 ps), `mdp1` (91.7 and 83.8) and `mnbd` (118.4 and 162.4) and the mean through the drains at XOUT (`mdp2` 44.9 ps and `mlr` 29.3 against 3.95 in `mdp1`); beside the second harmonic the mean moves through the mirror's side and the tail (`mdp1` 31.1 ps, 7.9 times its transfer beside the carrier, `mtail` 33.4, `mlm` 16.6, `mnbd` 30.6, where `mdp2`'s falls to 4.0). With the decks' thermal PSDs at the carrier through twice each transfer's square, the harmonic path gives the pair's mean -165.43 dBc/Hz and the stage's -163.99 at every offset, where the direct path gives -163.05 and -160.75 at 200 to 600 kHz and -164.62 and -163.03 from 600 kHz to 1.8 MHz; together they predict the pair's mean at -161.07 and -162.00 against its records' -160.11 ± 0.18 and -161.26 ± 0.07 and the stage's at -159.06 and -160.47 against -156.68 ± 0.13 and -158.57 ± 0.11, the records 0.96 and 0.74 dB over the sum for the pair and 2.38 and 1.90 dB for the stage where the direct path alone stood 2.94 and 3.36, and 4.07 and 4.46 dB under them. In the edges the harmonic path stands 5.0 to 8.6 dB under the pair's records and 9.3 to 13.9 dB under the stage's; summed with the direct path it moves the pair's prediction by 0.7 to 1.8 dB and the stage's by 0.2 to 0.6 dB, to within 0.5 dB of the records in every edge and band but the stage's falling edge and half-distance from 200 to 600 kHz. The network's sets gain nothing in the mean from either harmonic (their harmonic path 4.9 to 5.1 dB under their direct path from 200 to 600 kHz and 1.3 to 1.5 dB under it from 600 kHz to 1.8 MHz) and their means read 3.6 to 4.4 dB over both paths at the white bands, within 3 dB of the source-free deck's own reading there. The transfers are read at 30 kHz alone and held at every band, the lower sidebands taken as the upper ones. Both DUT rows remain `incomplete`. `noise-qualification/white_path.py`: `compose`, `read`, `probe`, `collect`, `verify`, `levels` and `summary`, with `verify` holding the table to the sealed export. [Section 54](noise-qualification/README.md#54-the-harmonics-of-the-impulse-sensitivity-a-current-beside-the-carrier-and-its-second-harmonic-in-each-port-at-t800--2026-12-28)

The two pools that section 42 left to resubmit were submitted again as they stand, each under `--wait-for-capacity 600`. The fleet refused `draft-800-a` at six asks in each of four submissions (`klt-sim-87781b076801`, `klt-sim-749e06a8a44b`, `klt-sim-5abfadbe0082`, `klt-sim-a6c7c5a4a48a`) and admitted it at the fourth ask of its fifth (`klt-sim-2136786c0839`, which ran its five units in 3428 s and holds the five host records to the fleet's exports); `draft-800-b` (`klt-sim-5064be08ae5d`) was admitted at the second ask of its third and ran its five units in 3194 to 3248 s on an m6i.4xlarge. Realizations 4 and 5, of the pool that carries the host records of sections 40 to 42, ran on this host (`fine probe`, 2846 and 2804 s), and their rows and the fleet's five are appended to the two tables of section 40, whose own rows are unchanged. The individual levels range from −9.98 to +4.43 dB relative to the closed form, and each exceeds the limit. In the row's band the mean of the two edges reads +0.80 ± 0.27 dB from the closed form over 80 segments, and within the ±1.5 dB of section 13 in all five bands. `draft_plant.py fine held <job | unit>` reads pool `draft-800-b`'s five units and each probe's own run held to their rows; `fine held draft-800-a` reads the five host records of realizations 1 to 5 held to the fleet's exports of their decks. Sections 40 to 42's tests read their sections alone.

On the batch fleet: `compose` writes generated decks for `klt_request`, a
`klt sim` deck-list request that runs each deck verbatim in isolation and
returns its engine streams and declared outputs (`deck_outputs`). The request
pins the engine to the recorded ngspice major (`sim/toolchain.json`), grades
the worker's PDK revision against the submitting host's install on
collection, and on `batch` takes the fleet's `simlong` profile (7200 s
whole-job ceiling), waits out a capacity refusal and refuses an over-ceiling
list before any launch. The fleet sizes a deck list as one job at the sum of
its deck timeouts and (klt 0.10.11, klayout-tools#10375) ignores the split
flags, so `klt_requests` packs decks into requests whose bounds each fit the
selected profile's ceiling and
the caller submits them with `--batch-set`; a deck that cannot finish inside
the ceiling cannot run on the fleet as one unit. The bound counts the fleet's
120 s: `reserve_s` may add to it and is refused below it. A run longer than a
session is submitted with `--submit-only` and collected with `--attach <job id>`
(attaching to a running job waits for its end: read a job once its state is
`done`). `klt_sim` runs a request and seals its report as it returns (`seal_report`):
klt's report names a unit's files and not their content, and a later run into
the same directory replaces them under a report that can be identical
(klayout-tools#10397), so the SHA-256 of each output and stream is taken once
into the report and written beside it as `sealed-report.json`. An output
directory takes one execution; a sealed one is refused before klt starts.
`collected_units` reads a sealed report back (refuses an executed deck whose
SHA-256 differs, a unit that ran without a manifest, and any output or stream
whose bytes differ from it) and returns each unit's log, output
directory and output hashes for `settling_result`, `phase_row` and
`jitter_row`. A single unit also runs on `--backend local`, byte-identical to
`run_deck` (noise qualification record, section 19). On the fleet the
reference deck returned the same bytes from another host and another build of
ngspice-47, and `noise-qualification/chain_grid.py` composes the chain cells
of the record with their recorded hashes and dry-runs their requests; a
running deck list reports no progress until it ends (klayout-tools#9712), a
cancelled job keeps its instance until its unit ends (klayout-tools#9724), and
the `simlong` slice carries four 16-vCPU jobs at once (section 20).

## Tests

```
python3 -m unittest discover -s sim/tests -t sim/tests
```

Hermetic (stdlib Python only): `test_bvd.py`, `test_measure.py`, `test_repo_checks.py`, `test_dut.py`, `test_noise.py` (the planted phase-noise and period-jitter controls of the noise flow, the breakpoint guard and the device-source parameter derivation). The simulator benches in `test_benches.py`, including the Johnson capacitor-variance check, simulator phase controls and disabled-TRNOISE checks for both rows, run when `ngspice` is on PATH and skip otherwise; `OSC_REQUIRE_NGSPICE=1` makes that skip a failure, which is how CI runs them. `KltDeckListBenches` also needs `klt` on PATH (one-deck `klt sim` requests over the local backend, a few seconds). The GF180 PDK is needed by `test_dut.py`'s `DutPdkBench` (one AC deck of the candidate) and `test_benches.py`'s `DeviceNoiseBenches` (the 1/f generator level and the device-source calibration, about a minute); both skip without an install at `PDK_ROOT` or `~/.ciel`.
