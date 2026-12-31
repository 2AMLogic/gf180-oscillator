# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide role.

<!-- Maintained automatically by the Guide triage agent. Entries are appended from forge state; manual edits are fine but may be overwritten. -->

## Archives

_None yet._

## Entries

### 2026-12-31

- **PR #135**: sim: share the sealed batch attachment guard across eight noise readers
- **PR #133**: sim: complete the extracted pierce_osc_v3 feasibility grids (50/50 transients)
- **PR #132**: fix: report confirmed simulator runs in the extracted comparison
- **Issue #134** (closed): Share the sealed batch attachment guard across eight noise readers
- **Issue #97** (closed): Run the mode N and H feasibility grids on the extracted pierce_osc_v3 netlist and compare with the schematic

### 2026-12-29

- **PR #130**: sim: extracted-netlist feasibility records for pierce_osc_v3 (all margins, 32/50 transients)
- **Issue #112** (closed): Arrange a batch-capable Builder for the extracted oscillator grids
- **Issue #129** (closed): noise: check held current sources for trapezoidal ringing (seen at +10 to +15 dB on a fixed-bias device bench)

### 2026-12-28

- **PR #126**: feat(noise): measure T/800 port currents and compare band-matched edge noise

### 2026-12-27

- **PR #125**: feat(noise): read the stage's own deck and the NMOS bias branch's at T/800 in six more realizations: the three sets' edges and period jitter add in power to the stage's own records over eight, their means stand +1.94 ± 1.03 dB over them at the row's band with a record's scatter of 2.9 dB, and the branch's record scatters 3.07 dB in the mean, the estimator's own
- **PR #123**: feat(noise): read the pair's, the leads' and the reference's decks in eight realizations on the T/800 deck on the fleet: the period jitter and each edge add in power across the three sets, the mean of the edges adds in power to the stage's own records where the bands resolve it, and a record's mean scatters 2 to 4 dB at +10 kHz
- **PR #122**: feat(noise): read the three leads in two sets on the T/800 deck and the transfer of vref at four more offsets on the fleet: the pulse-width modulation of CLK_OUT is the NMOS bias branch's, the PMOS diode's sources 2.5 % of its power in each edge, and the transfer saturates by 60 kHz, the path predicting the edges to within 1 dB from 200 kHz to 1.8 MHz
- **PR #121**: feat(noise): read the bias and reference network in two sets on the T/800 deck and compute the modulation's path: the three leads' sources are the pulse-width modulation of CLK_OUT, the reference's a seventh of it, and a displacement of vref moves the two edges against each other by 5 ns/V, which predicts the records to within 0.1 to 4 dB
- **PR #120**: feat(noise): read the sustaining stage in three sets on the T/800 deck: the bias and reference network's sources are the pulse-width modulation of CLK_OUT and four fifths of the stage's period jitter, and the pair's sources are the rest
- **PR #119**: feat(noise): read the candidate's sources by groups on the T/800 deck: the output chain's sources hold five sixths of the period jitter and leave the row's quantity at the white floor, and the sustaining stage's are the rest
- **PR #118**: feat(noise): read the plant's two halves in the current's frame and the amplitude's conversion by a deck that modulates the motional resistor alone
- **PR #117**: feat(noise): name what the two lowest planted records carry beside the plant (its amplitude half) and correct section 44's two-sideband fit
- **PR #116**: feat(noise): the twenty shifted windows are independent at +10 kHz; qualify the row's check on the planted control (section 44)

### 2026-12-26

- **PR #115**: feat(noise): measure the planted control at T/800 across twenty spectra
- **PR #113**: feat(noise): read six more spectra of the draft's plant at T/800 from the fleet and a host, and record a Spot reclamation
- **PR #111**: feat(noise): read a seventh spectrum of the draft's plant at T/800 and record the pools refused again

### 2026-12-25

- **PR #108**: feat(sim): select an extracted DUT netlist and compare two DUT records (#97)
- **PR #110**: feat(layout): check the pierce_osc_v3 supplies with klt erc and publish reports-r4
- **PR #107**: feat(noise): read the draft's plant in the row's own bin at T/800 in six spectra
- **PR #105**: feat(dut): keep only the rows that repeat the clock-start result in a new record's clock table
- **PR #106**: chore(reuse): sync scripts/reuse-check.py with upstream to drop the unrunnable --fleet mode
- **PR #104**: Add a signoff manifest and CI-checked T1 verdict for pierce_osc_v3
- **PR #103**: refactor(measure): drop the test-only Verdict and check_* layer
- **Issue #98** (closed): Add a supply ERC check for pierce_osc_v3
- **Issue #109** (closed): XOUT reads an antenna ratio of 426 against the limit of 400 on Metal4 and Metal5 in the supply ERC report
- **Issue #74** (closed): Thin the per-cycle clock tables that make up most of the repository's size
- **Issue #100** (closed): Sync scripts/reuse-check.py with upstream to drop the unrunnable --fleet mode
- **Issue #99** (closed): Add a signoff block manifest and a CI-checked T1 verdict for pierce_osc_v3
- **Issue #86** (closed): Remove the test-only Verdict/check_* layer from sim/harness/measure.py
- **PR #96**: feat(noise): read the draft's planted control on the candidate at the row's length and find the plant's window in its sidebands

### 2026-12-24

- **PR #95**: feat(noise): run the amplitude control at T/800 and find the row's quantity the sources'
- **PR #94**: feat(noise): read the T/800 reference in its fourth to sixth windows and the same decks from another seed
- **PR #93**: feat(noise): read the tightest T/400 deck in its second window and price an every-source phase record at every setting
- **PR #92**: feat(noise): search the solver's settings and find the step sets the deck's own reading
- **PR #91**: docs(noise): correct one cell of section 31's per-instance table and bind the table to the record
- **Issue #85** (closed): Bind section 31's per-instance table to the record, as section 30's table is (one cell has drifted)
- **PR #89**: feat(noise): put every source at a tenth of its PSD and read what does not fall
- **PR #88**: feat(noise): read the clock's two edges apart and find the step-grid line
- **PR #87**: feat(noise): read a planted phase noise in the crystal on the DUT
- **PR #84**: feat(noise): read the sustaining stage's thermal noise at the carrier

### 2026-12-23

- **PR #83**: feat(noise): read the crystal driver's carrier shift under a constant current
- **PR #81**: feat(noise): collect the dense T/800 corner and read the killed jobs
- **PR #80**: feat(noise): read the phase noise on the dense streams at T/400 and separate the solver from the streams
- **Issue #82** (closed): File the klayout-tools friction issue for an --attach that collected every unit but refused the report
- **PR #78**: fix(noise): refuse held dense streams past the engine's turn count
- **PR #76**: feat(noise): find why the clock edges alternate and repeat the jitter pair over eight noise sequences
- **PR #75**: feat(noise): settled jitter pair, phase-noise realizations and an AC check of the sources
- **PR #73**: refactor(measure): read both clock edge lists in one crossing scan
- **PR #72**: refactor: read DUT transients only from the exported waveform
- **PR #70**: test: expect klt digests to follow a changed include in sealed rerun
- **Issue #77** (closed): Dense held noise streams overflow ngspice's turn count from realization 27 without an error
- **Issue #64** (closed): Collect rising and falling clock edges in one waveform scan
- **Issue #67** (closed): Remove the unreachable ENV-log path from the DUT analyzer and test the live ESR control
- **Issue #69** (closed): Update the sealed-rerun bench for klt reports that record include and output digests
- **PR #68**: feat(noise): measure shifted source levels at the phase-noise offset
- **PR #66**: test(noise): report a deleted checksum on a named deck row
- **Issue #63** (closed): Noise record test accepts a missing checksum on a named deck row
- **PR #62**: docs(noise): record the verified seed_t200_mot ss.txt prefix
- **Issue #60** (closed): Noise record section 23: ss.txt hash prefix for seed_t200_mot is one character short
- **PR #59**: feat(noise): start the settling decks at the settled amplitude and read the halved-step pair
- **PR #58**: feat(layout): publish extracted netlist, measure AREA and AREA-EFF
- **Issue #7** (closed): Extract the oscillator layout and measure AREA and AREA-EFF on the verified top cell
- **Issue #42** (closed): Publish the extracted pierce_osc_v3 netlist and record AREA and AREA-EFF on the verified top cell

### 2026-12-22

- **PR #55**: perf(noise): hash verified outputs in 256 KiB blocks
- **PR #50**: feat: build the DRC-clean, LVS-matched pierce_osc_v3 top cell
- **Issue #54** (closed): Stream waveform checksums during noise report verification
- **Issue #41** (closed): Build the DRC-clean, LVS-matched pierce_osc_v3 top cell from a committed layout script
- **PR #52**: fix(noise): stabilize the fixed-bias device noise calibration
- **Issue #26** (closed): Stabilize the flaky device-source AC noise bench (TRNOISE 1/f run-to-run scatter)
- **PR #49**: refactor(noise): reuse one filtered-clock crossing scan in settling_result
- **PR #48**: fix: restate compare_netlist's exact-name rule and pin it
- **PR #45**: feat: add pierce_osc_v3 xschem schematic with netlist agreement check
- **PR #44**: feat(noise): cheaper-form chain series and the step's own export grid, with the step-pattern reading recorded
- **PR #43**: feat: measure GDS placement area and device footprint utilization
- **PR #37**: fix: replay feasibility records on the backend they ran on
- **Issue #46** (closed): Reuse filtered clock crossings in the jitter collector
- **Issue #47** (closed): compare_netlist.py justifies case-sensitive node comparison with a false claim about ngspice
- **Issue #40** (closed): Draw pierce_osc_v3 in xschem and show its klt netlist export matches the committed netlist
- **Issue #39** (closed): Add the AREA and AREA-EFF geometry measurement with its two must-fail controls
- **Issue #36** (closed): Preserve the recorded batch backend in feasibility replay commands
- **PR #35**: feat: add amplitude-regulated v3 oscillator candidate with evidence
- **PR #34**: feat(noise): cheaper injected sources, fleet runs and the chain grid
- **PR #33**: refactor(dut): build the cycle envelope from one crossing scan
- **Issue #30** (closed): Reduce high-loss crystal drive and nominal supply current from the v2 schematic baseline
- **Issue #32** (closed): Use the same motional-cycle boundaries for envelope timing and RMS
- **PR #28**: feat(noise): route the noise decks through klt sim deck-list requests
- **PR #29**: feat: add differential-limited Pierce candidate v2 and feasibility comparison
- **Issue #12** (closed): Iterate Pierce oscillator schematic against measured feasibility misses
- **PR #25**: feat(noise): inject the candidate's own noise sources and measure the output chain
- **PR #24**: feat(noise): separate the export floor from the deck filter in the jitter record
- **PR #23**: refactor(sim): share the fine-window export between the DUT decks
- **PR #19**: feat(noise): add a held 1/f network and record the T/100 baseline
- **Issue #22** (closed): Share the fine-window waveform export between the feasibility and noise decks

### 2026-12-21

- **PR #17**: docs: write the roadmap
- **PR #16**: feat(noise): add a held behavioural noise source with no restart damping
- **PR #15**: feat(noise): record 24 MHz phase control, device-noise calibration and settling
- **PR #14**: feat: add noise measurement flow with planted phase-noise and jitter controls
- **PR #11**: feat: add Pierce oscillator candidate and DUT feasibility benches
- **Issue #3** (closed): Design candidate 3.3 V GF180MCU Pierce oscillator schematic (inverter core, feedback bias, amplitude regulation, CMOS buffer) and nominal/PVT benches

### 2026-12-20

- **PR #9**: feat: add BVD Pierce harness extractors and headless CI
- **Issue #2** (closed): Bootstrap ngspice BVD negative-resistance, drive-level, and startup verification harness and klt signoff CI

