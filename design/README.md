# design

Schematics (xschem) and the committed candidate netlists. The candidates are
hand-written SPICE subcircuits that the DUT benches of `sim/` compose into
their decks, and the committed netlist is the reference. Candidate v3 is also
drawn as an xschem schematic, [`xschem/pierce_osc_v3.sch`](xschem/pierce_osc_v3.sch);
its headless `klt netlist` export is compared device for device with the
reference netlist in [`xschem/README.md`](xschem/README.md), and CI reruns that
comparison on every change.

## Candidate v1: `netlist/pierce_osc_v1.spice`

Six pins at the macro boundary of the spec: `VDD VSS XIN XOUT EN CLKOUT`.
Only native gf180mcuD 3.3 V devices: `nfet_03v3`, `pfet_03v3`, the unsilicided
1 kΩ/square poly resistor `ppolyf_u_1k` and the 2 fF/µm² MIM of the 6-layer
stack `cap_mim_2f0_m4m5_noshield`. Every gate is at most 100 µm wide because
the model bins stop there (`m=` makes wider devices). All models are resolved
by the simulator from the PDK library sections; the netlist carries no
`.lib`, `.include` or `.model`.

### Topology and why

| Block | Devices | Role |
|---|---|---|
| Sustaining stage | `MDP1`, `MDP2` (80/0.5 µm), `MLM`, `MLR` (40/1.2 µm) | NMOS differential pair (gates `vref` and `XIN`) with a 1:1 PMOS current-mirror load; output at `XOUT`. Inverter-like transconductor from XIN to XOUT. |
| Tail and bias | `MTAIL` (20/1.2 µm), `XRBIAS` 85 squares of 1 kΩ/sq, `MNBD`, `MNM` (2/1.2 µm), `MPBD` (8/1.2 µm) | `XRBIAS` and the diode `MNBD` set `I_REF = (VDD − V_GS)/R`; `MNM` mirrors it into the PMOS diode `MPBD`; `MTAIL` and the mirror devices are ratioed replicas. |
| Reference | `MIREF` (8/1.2 µm), `MREF` (2/5 µm), `XCREF` 1.8 pF MIM | `MREF` fixes `VREF ≈ 1.7 V`, the DC level the loop gain forces on XIN and XOUT. `XCREF` keeps `vref` an AC ground: without it the gate-source capacitance of `MDP1` moves the reference and `R_neg` drops from 230 Ω to 186 Ω on a 16 pF-leg fixture. |
| Enable | `MENP`, `MENN`, `MENIP`/`MENIN`, `MPDN` | EN low: `pbias` pulled to VDD (head off), both bias branches cut at `nbss`, `ENB` high so `MPDN` pulls XOUT to VSS. |
| Feedback | `XRF`, 1000 squares of 1 kΩ/sq (≈1.03 MΩ) | Biases XIN at the DC operating point of XOUT; loads the N tank by about 2 % at 24 MHz. |
| On-die loads | `XC1`, `XC2` 63.3 × 63.3 µm MIM | The fixed 8 pF of each leg (8.00 pF nominal including the perimeter term). |
| Buffer | `MB1` (1.5/0.5, 1.5/0.5 µm), `MB2` (2/0.5, 5/0.5 µm), NAND `MNDA..MNDD`, `MOUT` | B1 senses XOUT, B2 squares it, the NAND with EN and the inverter hold `CLKOUT` low when EN is low. |

**Why a differential pair and not a current-starved inverter.** The spec's DRIVE
row caps the crystal power at 100 µW while MARGIN needs a small-signal
`R_neg ≥ 180 Ω` at the motional plane. A Pierce inverter between the rails is
far too linear for that pair: the ratio of its saturated output current to its
`g_m` is several volts, so the current that gives the margin over-drives the
crystal by an order of magnitude. A current-starved inverter keeps the bias
current low but its series current sources degenerate the devices: on the
first probe the head source cut the PMOS `g_m` from 1.06 mS to a few µS and
the tail source cut the NMOS `g_m` by 85 %, leaving `R_neg = 20 Ω`. The
differential pair in weak inversion has the tanh-like transfer the two rows
need together: a differential `g_m` of about `I_TAIL/(2 n v_T)` and an output
current that cannot exceed `±I_TAIL/2`, so the crystal sees a current source
whose fundamental is at most `(4/π) I_TAIL/2` whatever the tank impedance.
That is the amplitude regulation; the cost is that drive and margin both scale
with `I_TAIL`.

**Sizing.** `I_TAIL ≈ 290 µA` (nominal, 3.3 V). With 80 µm-wide input devices
each carries 1.8 µA/µm and sits in weak inversion (`g_m/I_D ≈ 14 /V`,
measured 1.82 mS per side at 254 µA), which is the most `g_m` per ampere the
process gives; wider devices only add gate capacitance to XIN. The mirror
devices are five times the reference diode so each carries the same current
density as `MPBD` and the mirror ratio holds. `MREF` is a long narrow diode
so `VREF` sits where the output can swing about equally either way
(XOUT low limit `v_tail + V_dsat ≈ 0.9 V`, high limit `VDD − V_dsat ≈ 3.0 V`).
`XRF` is poly, as the spec asks, and not a pseudo-resistor. The buffer's first
stage is minimum-size so its Miller capacitance at XOUT stays far below the
0.5 pF intrinsic allowance.

### What the feasibility sweeps found

Record `sim/dut-feasibility/records/20261220-233207-0fb008f.md` supersedes
`20261220-230457-c617ec4`. The same candidate and 26 operating points ran on
ngspice 47 and gf180mcuD at open_pdks `f6eeac7` with KLT's local-parallel backend
(53 decks including the planted high-ESR control). All 26 AC outputs reproduce
the original sweep byte for byte. Each archived deck matches its KLT execution hash,
and the observed supply and die temperature match the manifest. The extraction
uses complete motional cycles and requires a justified steady-state reference plus the
adjacent-window stability check.

- **MARGIN misses the 3× floor at 17 of the 25 N points and at H.**
  `R_neg` is 170 Ω at N nominal (2.83×), up to
  232 Ω at ff / −40 °C / 3.63 V and down to
  118 Ω at ss / 125 °C / 2.97 V. H nominal is
  69 Ω (1.15×). Drive and margin both scale with
  `I_TAIL`, so increasing current also increases crystal drive.
- **START and SETTLE remain incomplete.** The nominal small-signal prediction
  gives an e-folding time of about 180 µs, `2 L_m / (R_neg − R_m)`. None of
  the 25 N points meets the final stability check or has a justified settled
  reference in the 2.4 ms enabled record. The original analysis reported 16
  provisional 90 % crossings at 2.29–2.39 ms. The nine points without such a
  crossing had the largest measured swings (1.32–4.21 Vpp), because the
  growing envelope missed the 32-cycle hold. Those provisional timings and
  three premature settling passes are superseded. H showed no sustained
  oscillation in 2.4 ms. Its 10 ms startup and settling deadlines remain
  undecided. The final 256 H motional cycles measured 396.55 µA of supply
  current, 8.89 µVpp differential swing and 8.06 nA motional RMS.
  The planted 463.9 Ω ESR control validated decay
  over ten predicted time constants (motional RMS 7.4 nA to
  0.000355 nA, without a clock crossing in the observation window).
- **DRIVE** has measured last-window values of 0.0–122.8 µW.
  The observations exceed 100 µW at ff_-40c_3.63v (123 µW), fs_-40c_3.63v (118 µW). Every steady-state DRIVE
  verdict is incomplete because the amplitude and its remaining drift
  are unresolved. Nonnegative RMS endpoints and the shared power extractor
  remove the four spurious low-drive failures of the original analysis.
- **FREQ**: the motional-plane AC root sits +0.2…+2.1 ppm from 24 MHz at all
  25 N points. The transient frequency reads about 2 ‰ low due to the
  trapezoidal rule's discrete-resonance bias at T/40 and cannot decide the
  ±100 ppm target. Nominal N measured −1,946.225 ppm over its final 256 clock
  periods. FREQ is incomplete.
- **DUTY** was measured at 56–88 % where clock crossings
  were present. `MB1`'s trip point is below `VREF` and XOUT's swing is
  asymmetric about it. `MB1`'s PMOS needs to be about 2.5× wider and the
  reference re-centred. Settled duty and level remain incomplete. No point
  produced 33 consecutive CLK_OUT cycles meeting duty, level and 1:1 crossing
  requirements during enable.
- **I-ACT** last-window mean current is 297–556 µA
  (418 µA at N nominal). **I-OFF** measured
  0.8–82.7 µA from 10 µs through 110 µs after EN crossed half-supply on its
  falling ramp, with CLK_OUT held low. The enabled state was still unresolved at EN fall, leaving
  the settled I-ACT and I-OFF verdicts incomplete. The previous EN-low
  operating point alone was 1.2 nA, consistent with a significant
  contribution from the decaying tank after the enable pull-down.

The next candidate needs an amplitude loop or a startup kick to decouple
small-signal gain from steady-state drive, a re-centred buffer, a clamp on
both crystal pins in standby, and a finer transient step (the FREQ row needs
the trap-rule bias well under 100 ppm, i.e. `tmax ≤ T/400`).

## Candidate v2

`netlist/pierce_osc_v2.spice` retains the six-pin interface, the nominal
8 pF MIM on each leg and the 1 MΩ poly feedback resistor. The only
models it instantiates are the same four gf180mcuD device types as v1.

| Block | Sizing and tradeoff |
|---|---|
| Sustaining gain | The NMOS is 96/0.5 µm. Two 96/0.5 µm PMOS devices in parallel add transconductance. A 12/0.5 µm diode-connected PMOS and 96-square poly bias resistor supply the PMOS gate bias through 100 squares. The 40 × 40 µm MIM couples XIN to that gate. Separate DC biases allow both devices to contribute AC gain at lower current than a rail-to-rail inverter self-biased at its trip point. The extra input capacitance and phase shift are included in the AC bench. |
| Drive limiting | Opposing 40/0.28 µm diode-connected NMOS devices bridge the crystal pins. Their gate-source voltages are zero at the enabled DC bias. As the differential swing grows, one channel conducts on each polarity and dissipates tank energy. This gives startup gain and large-signal damping separate sizing controls. The added devices also load the motional port capacitively. |
| Clock sensing | A 6/0.5 µm NMOS and 12/0.5 µm PMOS share the two gain-stage gate biases, each at 1/16 of its gain-stage width. The intended sense threshold thus tracks the bias established through the feedback resistor. The final 5/12 µm inverter supplies the 50 fF clock load. Drain voltage, slew and waveform asymmetry still affect the half-supply duty. |
| Disable | EN opens the bias return and resets both the PMOS bias and the sense output to VDD. Two 24/0.28 µm NMOS devices discharge XIN and XOUT independently. The tank can continue delivering energy after disable. Standby therefore uses the VDD feed and clock measured during the EN-referenced interval. |

A nominal DC sizing sweep with 80, 96 and 120 squares in the bias resistor
gave H margin of 3.97×, 3.68× and 3.32× and enabled operating-point
supply current of 552, 466 and 378 µA, respectively. The 96-square choice
keeps headroom against both the H margin floor and the N current limit
before switching losses. The transient records measure actual enabled power.

### V2 evidence and layout disposition

*This v2 disposition is superseded by [the v3 disposition](#v3-disposition-for-layout) below; it stays as the record of what v2 showed.*

**Hold layout (#7) and extracted qualification (#8).** The schematic baseline for further iteration is `pierce_osc_v2` at source commit `1b3b820`, SHA-256 `6774efc31e9a59bdb20eecfd5c4c40a9ba0696b3be16a64ae287868bc9d7c13c`. V2 recovers every margin miss. H drive and nominal N supply current still exceed their targets in the measured windows.

The campaign used the fixture and limits from draft `e51a57f` (operator ruling r45-d06). Issue #1 was open when the decks were submitted. KLT `c3e630d28f19` ran ngspice 47 on the pinned gf180mcuD open_pdks `f6eeac7` via local-parallel. The primary and extended runs are [N nominal and 24 extremes](../sim/dut-feasibility/records/20261221-022028-a2c2c62.md), [H nominal through 10.1 ms](../sim/dut-feasibility/records/20261221-021800-ec97bff.md), [N nominal and the lowest-margin N corner through 10.1 ms](../sim/dut-feasibility/records/20261221-022027-a2c2c62.md). The [v1 reference](../sim/dut-feasibility/records/20261220-233207-0fb008f.md) supplies the comparison values.

### Signed margin at the motional plane

All 26 v2 roots pass the 3.0× floor, up from 8/26 in v1. Each entry gives v1 → v2 (change), computed as −Re(Zosc)/60 Ω at that revision’s fundamental root. Differences use unrounded values.

At 25 °C and 3.30 V, typical N is **2.83 → 9.44 (+6.61)** and typical H is **1.15 → 3.68 (+2.53)**. The corresponding v2 real impedances are −566.25 Ω and −220.60 Ω. H has the least headroom.

| N process | Temperature | 2.97 V | 3.63 V |
|---|---:|---:|---:|
| ss | -40 °C | 2.68 → 8.77 (+6.10) | 3.33 → 10.42 (+7.09) |
| ss | 25 °C | 2.33 → 7.94 (+5.61) | 2.88 → 9.37 (+6.49) |
| ss | 125 °C | 1.96 → 7.04 (+5.08) | 2.40 → 8.22 (+5.82) |
| ff | -40 °C | 3.16 → 10.44 (+7.27) | 3.86 → 12.17 (+8.31) |
| ff | 25 °C | 2.76 → 9.44 (+6.69) | 3.35 → 10.95 (+7.60) |
| ff | 125 °C | 2.32 → 8.36 (+6.04) | 2.80 → 9.61 (+6.81) |
| sf | -40 °C | 2.77 → 9.83 (+7.06) | 3.43 → 11.47 (+8.04) |
| sf | 25 °C | 2.41 → 8.88 (+6.47) | 2.97 → 10.31 (+7.34) |
| sf | 125 °C | 2.03 → 7.86 (+5.83) | 2.48 → 9.05 (+6.56) |
| fs | -40 °C | 3.06 → 9.32 (+6.26) | 3.76 → 11.07 (+7.31) |
| fs | 25 °C | 2.67 → 8.45 (+5.78) | 3.25 → 9.96 (+6.71) |
| fs | 125 °C | 2.24 → 7.50 (+5.26) | 2.71 → 8.75 (+6.03) |

### Enabled waveform and standby

The 3.2 ms N sweep produced a 1:1 clock at every point in the fine window.
Mean duty ranged from 47.36% to 52.21% (v1 measured 56–88% where a clock was
present). Individual cycles in the final 256 ranged from 47.24% to 52.30%
and reached the 0.1/0.9 VDD levels. Observed N drive ranged from 7.27 to
21.43 µW, compared with a v1 maximum of 122.8 µW. N active current on
this grid ranged from 577 to 922 µA. The 10–110 µs EN-referenced standby
window gave signed mean N supply currents of −0.066 to +13.47 nA and a
maximum clock voltage below 0.000001 VDD. Negative values denote net
charge returned to VDD over the window. V1’s largest standby mean was
82.7 µA.

H now sustains oscillation. Its first run of 33 qualifying clock cycles
began at 1.949 ms. At 10.1 ms the window measured 48.77% duty, 790 µA
active current and 0.115 nA standby current. Its 1.450 mA motional RMS
in 60 Ω gives **126.1 µW**, above the 100 µW target. A passing drive
requires at most 1.291 mA. From the last cycle ending before 10 ms
through EN fall, the 2,397 observed cycles permit a 1%-settled reference
of 1.435–1.464 mA and 2.007–2.046 Vpp. Even the bottom of that measured
current range is too high for DRIVE if H has settled by its deadline.
Integration error and future drift at H remain unbounded.

**Reference and timing.** At nominal N, final-window references give a
provisional 90% crossing at 0.649 ms and a 1% swing-and-RMS suffix from
0.694 ms through 3.2 ms. Across the 25 N points these provisional
times span 0.497–0.890 ms and 0.534–0.947 ms respectively. The
corresponding H times are 2.351 and 2.433 ms through 10.1 ms. A linear
fit to ln(RMS current) across every archived decimated cycle between
0.1 and 5 µA after 25 µs of enable gives e-folding times of 47.67 µs
on nominal N and 162.10 µs on H. The independent small-signal estimates
`2 Lm / (Rneg − Rm)` are 47.37 and 161.10 µs.

The 256-cycle checkpoints expose changes on a longer time scale than
the adjacent-window test. For example, H mean swing is approximately 2.0332 Vpp at
3.2 and 5 ms, then 2.02644 Vpp at 10.1 ms. RMS drops from 1.45390 to
1.44958 mA. The two final H swing and RMS windows differ by less than
0.001% while the clock period changes by −47.84 ppm (limit 1 ppm).
Four of 25 N records pass the complete adjacent-window check. The
others include nominal N at +15.14 ppm. Extending nominal N and
slow-slow / 125 °C / 2.97 V to 10.1 ms gives final period changes
of −4.53 and −4.86 ppm. A reference compatible with 1% settling over
the observed 10–10.1 ms nominal N suffix lies in 2.069–2.104 Vpp and
0.817–0.832 mA. The four short sub-window drift estimates cannot bound an enabled nonlinear orbit, especially
across different integration steps. START, SETTLE, DRIVE, DUTY/LEVEL,
I-ACT and I-OFF retain incomplete verdicts. I-OFF specifically requires
the preceding enabled state to have settled.

### Nominal N frequency and current refinement

The first four runs use the same physical-Q start, 3.2 ms enable, T/40 export and final 256 clock periods. Two 1.2 ms runs sample the established clock more densely. Period brackets use the samples enclosing the first and last crossing. Their endpoints include sampling uncertainty only. The AC fundamental root gives +23.41 ppm at nominal N.

| Run | Maximum step | Export interval | Clock pull (ppm) | Crossing bracket (ppm) | Adjacent period change (ppm) | Mean supply (µA) |
|---|---:|---:|---:|---:|---:|---:|
| [3.2 ms](../sim/dut-feasibility/records/20261221-022028-a2c2c62.md) | T/40 | T/40 | -1919.53 | -2046.59 to -1852.03 | +15.14 | 750.76 |
| [3.2 ms](../sim/dut-feasibility/records/20261221-021047-0f2febb.md) | T/80 | T/40 | -413.10 | -488.04 to -292.89 | -23.09 | 742.24 |
| [3.2 ms](../sim/dut-feasibility/records/20261221-021628-ec97bff.md) | T/160 | T/40 | -81.50 | -195.27 to +0.01 | +61.06 | 3281.02 |
| [3.2 ms](../sim/dut-feasibility/records/20261221-022642-f47e426.md) | T/320 | T/40 | +13.22 | -97.64 to +97.67 | +62.77 | 1448.42 |
| [1.2 ms](../sim/dut-feasibility/records/20261221-022806-f47e426.md) | T/160 | T/160 | -50.80 | -73.24 to -24.42 | +0.17 | 747.83 |
| [1.2 ms](../sim/dut-feasibility/records/20261221-022632-f47e426.md) | T/320 | T/320 | +45.09 | +36.62 to +61.03 | +0.33 | 747.82 |

At 1.2 ms the last halving moves the measured pull by +95.90 ppm. Under a leading second-order step error, the estimated residual at T/320 is 31.97 ppm and the zero-step estimate is +77.06 ppm. Propagating both crossing brackets through the same extrapolation gives [+56.96, +105.79] ppm. This is a conditional estimate. Adaptive integration and nonlinear switching leave the higher-order residual unbounded at the ±100 ppm target. The 24 N extremes and H have only the primary T/40 step. FREQ remains incomplete.

At 1.2 ms the T/320 export integrates 747.82 µA. Taking every eighth sample of that same waveform at the eight possible offsets and integrating identical 256 motional cycles gives 209.51–1285.67 µA. Supply-current aliasing makes the coarse-grid I-ACT numbers unreliable. Both successful dense exports still exceed 600 µA.

One supplemental T/160 integration requested a T/320 export. Ngspice wrote 5,069,030 rows and clipped both final-window indices to the last row, even though KLT returned success. The collector recorded the transient as an error. The replacement uses matching T/160 integration and export. [Rejected export and executed deck](../sim/dut-feasibility/records/20261221-022226-13e7d9d.md).

## Candidate v3

[`netlist/pierce_osc_v3.spice`](netlist/pierce_osc_v3.spice) keeps the
six-pin interface, the nominal 8 pF
MIM on each leg, the 1 MΩ poly feedback resistor, both standby clamps and the
limiter pair of v2, and instantiates the same four gf180mcuD device types.
Its SHA-256 is `e50d8ff15d6ff3822f883fa9b4b035c38cbbdd8f39db8f974ea8fc4f95d23d1f`
(source commit `1c1d6d0`). Every record below embeds that netlist in its
decks, and the collector checks the hash.

### Schematic and export

[`xschem/pierce_osc_v3.sch`](xschem/pierce_osc_v3.sch) draws the candidate
with the gf180mcuD xschem symbols, and
[`xschem/pierce_osc_v3.sym`](xschem/pierce_osc_v3.sym) is its six-pin block
symbol. The headless `klt netlist` export of the drawing,
[`xschem/pierce_osc_v3.spice`](xschem/pierce_osc_v3.spice), is the same
circuit as the reference netlist: `xschem/compare_netlist.py` finds the same
`.subckt` pin order and all 40 instances equal in model, terminals and
dimensions ([report](xschem/comparison/export_vs_reference.txt)). The
reference netlist stays what the records embed and what the layout is matched
against; the export is evidence about the drawing, not a second reference.
The export command, tool revisions and the planted-difference controls are
recorded in [`xschem/README.md`](xschem/README.md).

### What changed from v2 and why

V2 missed two rows, each for a structural reason. Its PMOS gain devices
take the XIN signal on their gates, so the stage is class AB and nothing
fixes its mean current: 747.8 µA at nominal N against a 466 µA sizing
operating point. Its only amplitude control is the diode-connected pair
across the crystal pins, which holds the differential swing near 2 Vpp
whatever the crystal loss. Into 60 Ω that is 126 µW.

| Block | v2 | v3 | Reason |
|---|---|---|---|
| Sustaining gain | `MGAINN` 96/0.5 µm. `MGAINP` 2 × 96/0.5 µm, driven from XIN through a 40 × 40 µm MIM and biased through 100 squares. | `MGAINN` 10 × 96/0.5 µm. `MGAINP` is one 80/1 µm mirror output with no signal on its gate. | The mirror sets the mean stage current, so it cannot grow with swing. The wider NMOS supplies all the transconductance at a lower current density. |
| Bias | Diode-connected `MBIAS` 12/0.5 µm into 96 squares of poly. | Constant-gm reference: `MP1`, `MP2` 2/1 µm, `MN1` 24/0.5 µm, `MN2` 96/0.5 µm on `XRS` (6 squares, 2 µm wide). `MSTART` 0.5/40 µm starts it when `enb` is low. | The gain transconductance follows a resistor instead of `VDD − V_SG`. The N margins at 125 °C rise from 7.04–9.61× to 9.64–12.02×. |
| Amplitude regulator | None. | `XCA` (11 × 11 µm) and `XCD` (16 × 16 µm) divide the XIN swing onto the gate of `MDET` 12/0.5 µm, which `XRD` (200 squares) biases from the reference diode. `MPF` 3/1 µm sources 1.5 reference units and `MDET` sinks 0.5 at rest. The difference flows in `MN4` 24/0.5 µm, is filtered by `XRQ` (200 squares) and `XCQ` (22 × 22 µm), and is mirrored by `MN5` and `MPG` 2/1 µm into `MGAINP` at 40:1. | At rest the stage has the full 40 reference units, which sets the small-signal margin. As XIN swings, the detector's mean current rises and the gain current falls until the loop gain is one. Margin and settled drive get separate controls: `XRS` and the mirror ratio set margin, the `XCA`:`XCD` ratio sets amplitude. |
| Limiter | `MLIM1`, `MLIM2` 40/0.28 µm across the pins. | Unchanged. | A backstop only. The regulated swing is 0.68–1.37 Vpp over the 50 recorded points, below the 2.0–2.1 Vpp at which the pair held v2. |
| Clock sense | `MSENSN` 6/0.5 µm and `MSENSP` 12/0.5 µm share the gain-stage gate biases. | `MSENSN`, `MSENSP` 3/0.5 µm. Each gate is coupled from XIN through a 16 × 16 µm MIM and biased through 200 squares from its own replica (`MNB` 1/0.5 µm fed by `MPB3` 2/1 µm, and the reference gate). | The regulator moves the DC level of XIN with the gain current. A DC-coupled sense would move its trip point with it. The 12/5 µm output inverter is unchanged. |
| Disable | Bias return opened, PMOS bias and sense output reset, both pins clamped. | `MRESET`, `MRESETG` and `MSRESET` pull the reference gate, the gain mirror gate and the sense output to VDD. `MSTART` is off. Both pin clamps are unchanged. | Same standby contract. |

The detector divider was chosen from three unarchived nominal probes with
`XCA` at 8, 11 and 14 µm. They gave H drive of 71, 38 and 24 µW, N supply
current of 205, 128 and 125 µA and N duty of 49.9, 49.1 and 48.4 %. The
11 µm value keeps nominal H under the 50 µW stretch value without giving
up more swing at the sense input. Only the 11 µm netlist has recorded
evidence. V3 adds 1,373 µm² of MIM and removes v2's 1,600 µm² coupling
capacitor. It adds 806 squares of poly and removes 196. AREA stays
unmeasured until layout.

### V3 evidence

The contract is v2's: the fixtures and limits of draft `e51a57f` (operator
ruling r45-d06), a physical-Q start, and the harness's deck generator and
extractors as merged on `main` at `4f02a65`. The runs differ from v2's in
where they ran: on the batch fleet (KLT 0.10.0, ngspice 47, gf180mcuD at
open_pdks `f6eeac7` as stamped by the worker), where v2 ran
local-parallel. Each record's bundle holds the request, the
execution report and the decks. The replay command printed in each of the
eight records passes `--backend local-parallel`, which overrides the
recorded batch backend and runs the request's decks on the reader's host.
The [correction](../sim/dut-feasibility/README.md#2026-12-22-replay-backend-of-eight-v3-records)
lists the records and gives the command that reproduces the recorded
settings.

| Record | Points | Enabled | Maximum step and export |
|---|---|---:|---|
| [`20261222-172041-6ddc170`](../sim/dut-feasibility/records/20261222-172041-6ddc170.md) | N nominal and 24 extremes | 3.2 ms | T/40 |
| [`20261222-173309-759d4e2`](../sim/dut-feasibility/records/20261222-173309-759d4e2.md) | H nominal and 24 extremes | 5 ms | T/40 |
| [`20261222-170329-0f2a656`](../sim/dut-feasibility/records/20261222-170329-0f2a656.md) | H nominal | 10.1 ms | T/40 |
| [`20261222-171525-5f81036`](../sim/dut-feasibility/records/20261222-171525-5f81036.md) | H nominal | 5 ms | T/160 |
| [`20261222-173835-ba0621e`](../sim/dut-feasibility/records/20261222-173835-ba0621e.md) | N nominal, with the high-ESR control | 1.2 ms | T/40 |
| [`20261222-164810-40c66dc`](../sim/dut-feasibility/records/20261222-164810-40c66dc.md) | N nominal | 1.2 ms | T/160 |
| [`20261222-165610-e70d778`](../sim/dut-feasibility/records/20261222-165610-e70d778.md) | N nominal | 1.2 ms | T/320 |
| [`20261222-171442-801ca2b`](../sim/dut-feasibility/records/20261222-171442-801ca2b.md) | N nominal | 1.2 ms | T/640 |

The collector certifies a transient row only against an independent bounded
reference, and none is supplied, so every transient verdict field in these
records reads `incomplete`. No v3 point carries a `fail` or `error`
verdict. The readings below are this section's window measurements from
the archived runs, with the step refinement and the in-record spread that
were observed. None comes with a justified bound on the change remaining
after its record ends, which the contract's steady-state reference
requires for the full enabled circuit, bias and amplitude loop included.
The settled rows therefore stay incomplete here as they do in the records.

### Nominal H drive

Motional RMS current over the final 256 complete motional cycles, and
`60 Ω × I_rms²`:

| Run | Step | Window ends | Motional RMS (mA) | Drive (µW) | Swing (Vpp) |
|---|---:|---:|---:|---:|---:|
| [v2](../sim/dut-feasibility/records/20261221-021800-ec97bff.md) | T/40 | 10.1 ms | 1.4496 | 126.08 | 2.026 |
| [v3](../sim/dut-feasibility/records/20261222-170329-0f2a656.md) | T/40 | 10.1 ms | 0.7973 | 38.14 | 0.871 |
| [v3](../sim/dut-feasibility/records/20261222-173309-759d4e2.md) | T/40 | 5 ms | 0.7969 | 38.10 | 0.870 |
| [v3](../sim/dut-feasibility/records/20261222-171525-5f81036.md) | T/160 | 5 ms | 0.8005 | 38.45 | 0.873 |

The archived 10.1 ms window gives **38.14 µW**, 30 % of v2's 126.1 µW and
below the 100 µW limit, which needs at most 1.291 mA.

- **Timestep error.** The matched 5 ms windows differ by +0.458 % in
  current from T/40 to T/160 (unrounded values). Under a leading
  second-order step error the T/160 residual is 0.03 % and the zero-step
  current is 0.80078 mA (38.48 µW). Nominal N is consistent with that
  order: its motional RMS reads 0.64030, 0.64268, 0.64281 and 0.64286 mA
  at T/40, T/160, T/320 and T/640.
- **Spread inside the record.** The T/40 checkpoints at 3.2, 5, 10 and
  10.1 ms read 0.79803, 0.79688, 0.79734 and 0.79729 mA, a band of
  0.144 %. The checkpoints understate the record. Its archived per-cycle
  envelope carries a slow modulation: a crest of 0.79825 mA at 2.91 ms, a
  trough of 0.79685 mA at 5.33 ms, a second crest of 0.79930 mA at
  8.03 ms, and 0.79727 mA and still falling when the record ends. That is
  a band of 0.31 % after the first crest, and the second crest is higher
  than the first, so the record does not show the modulation decaying.
  The T/160 run ends at 5 ms, before the second crest. Its 3.2 and 5 ms
  checkpoints agree within 0.001 %, which two samples cannot turn into a
  statement about the modulation.
- **Adjacent windows.** The final two 256-cycle windows of the 10.1 ms
  record change by −0.0006 % in swing and in motional RMS and by
  −4.70 ppm in mean output period. The period change misses the 1 ppm
  stability check of the contract.
- **Verdict: incomplete.** The archived window reads 38.14 µW. The
  highest per-cycle value anywhere in the record, scaled by the step
  correction, is 0.8032 mA or 38.7 µW. Both describe the 10.1 ms that
  were simulated. Nothing here bounds the envelope after the record ends:
  the modulation is not shown to decay, and neither its cause (the
  amplitude loop or the T/40 integration) nor its limit is established.
  Nominal H DRIVE stays incomplete under the steady-state reference rule.
  What the record does show is that the v3 window is under the limit
  where v2's was over it. The limit would need the current to grow
  another 61 % over the largest value recorded.

### Nominal N supply current and clock pull

All five runs use the final 256 complete motional cycles for the supply
current and the final 256 CLK_OUT periods for the pull. The crossing
bracket comes from the samples enclosing the first and last crossing.

| Run | Step and export | Clock pull (ppm) | Crossing bracket (ppm) | Adjacent period change (ppm) | Mean supply (µA) |
|---|---:|---:|---:|---:|---:|
| [v2, 1.2 ms](../sim/dut-feasibility/records/20261221-022806-f47e426.md) | T/160 | -50.80 | -73.24 to -24.42 | +0.17 | 747.83 |
| [v2, 1.2 ms](../sim/dut-feasibility/records/20261221-022632-f47e426.md) | T/320 | +45.09 | +36.62 to +61.03 | +0.33 | 747.82 |
| [v3, 3.2 ms](../sim/dut-feasibility/records/20261222-172041-6ddc170.md) | T/40 | -2049.94 | -2143.84 to -1949.32 | -3.01 | 127.81 |
| [v3, 1.2 ms](../sim/dut-feasibility/records/20261222-173835-ba0621e.md) | T/40 | -2051.47 | -2143.84 to -1949.32 | +1.55 | 127.86 |
| [v3, 1.2 ms](../sim/dut-feasibility/records/20261222-164810-40c66dc.md) | T/160 | -136.60 | -170.87 to -122.06 | +2.12 | 127.40 |
| [v3, 1.2 ms](../sim/dut-feasibility/records/20261222-165610-e70d778.md) | T/320 | -39.02 | -48.83 to -24.42 | +0.07 | 127.37 |
| [v3, 1.2 ms](../sim/dut-feasibility/records/20261222-171442-801ca2b.md) | T/640 | -14.95 | -18.31 to -6.11 | -0.04 | 127.34 |

**Supply current.** The three dense exports integrate 127.40, 127.37 and
127.34 µA, against v2's 747.83 and 747.82 µA (−83 %) and the 600 µA limit.
Their per-cycle means stay within 0.1 µA across the whole fine window and
the four 128-cycle sub-windows of each run agree within 0.012 µA. The two
T/40 runs read 127.86 µA at 1.2 ms and 127.81 µA at 3.2 ms. That 0.05 µA
difference is change that had already happened by 3.2 ms. It does not
bound later drift of the enabled bias and amplitude loop, and no N record
runs past 3.2 ms. Nominal N I-ACT stays incomplete. The window readings
are a factor of 4.7 under the 600 µA limit and 2.3 under the 300 µA
stretch value, where v2's windows were over the limit. Taking every
fourth, eighth or sixteenth sample of the dense waveforms still gives
−393 to +648 µA depending on the offset, so a coarse export of this supply
current cannot be read sample by sample.

**Clock pull.** The two step halvings move the pull by +97.58 and
+24.07 ppm, a ratio of 4.05, which is second-order convergence. The
zero-step estimates from the two pairs are −6.49 and −6.93 ppm.
Propagating the T/320 and T/640 crossing brackets through the same
extrapolation gives [−16.28, +8.13] ppm. The T/640 pull is itself
−14.95 ppm with 8.02 ppm of estimated step residual. Every one of these
values is more than 80 ppm inside ±100 ppm. That interval belongs to the
1.2 ms window, not to the settled orbit: it carries the crossing brackets
through a second-order extrapolation in step size and says nothing about
later drift. The envelope is still creeping when these windows are taken:
motional RMS grows 0.07 % between the 1.0 and 1.2 ms checkpoints and
0.13 % from 1.0 to 3.2 ms in the T/40 run. The small-signal root is at
+22.80 ppm, so the large-signal waveform at 1.2 ms sits about 30 ppm
below it. No run here measures how the frequency moves with amplitude,
bias or regulator state, so that shift gives no bound on the drift still
to come, and the dense-step runs all end at 1.2 ms. Nominal N FREQ stays
incomplete.

### Signed margin at the motional plane, v2 to v3

All 26 v3 roots pass the 3.0× floor. Each entry gives v2 → v3 (change),
computed as −Re(Zosc)/60 Ω at that revision's fundamental root.

At 25 °C and 3.30 V, typical N is **9.44 → 10.61 (+1.17)** and typical H
is **3.68 → 4.21 (+0.53)**. The v3 real impedances are −636.61 Ω and
−252.61 Ω. H still has the least headroom.

| N process | Temperature | 2.97 V | 3.63 V |
|---|---:|---:|---:|
| ss | -40 °C | 8.77 → 8.91 (+0.13) | 10.42 → 10.16 (-0.26) |
| ss | 25 °C | 7.94 → 9.32 (+1.38) | 9.37 → 10.41 (+1.04) |
| ss | 125 °C | 7.04 → 9.64 (+2.60) | 8.22 → 10.54 (+2.32) |
| ff | -40 °C | 10.44 → 10.48 (+0.05) | 12.17 → 11.88 (-0.29) |
| ff | 25 °C | 9.44 → 10.82 (+1.37) | 10.95 → 12.02 (+1.08) |
| ff | 125 °C | 8.36 → 11.03 (+2.67) | 9.61 → 12.02 (+2.41) |
| sf | -40 °C | 9.83 → 9.53 (-0.29) | 11.47 → 10.81 (-0.66) |
| sf | 25 °C | 8.88 → 9.91 (+1.03) | 10.31 → 11.01 (+0.70) |
| sf | 125 °C | 7.86 → 10.18 (+2.32) | 9.05 → 11.09 (+2.05) |
| fs | -40 °C | 9.32 → 9.79 (+0.46) | 11.07 → 11.16 (+0.10) |
| fs | 25 °C | 8.45 → 10.16 (+1.71) | 9.96 → 11.35 (+1.39) |
| fs | 125 °C | 7.50 → 10.43 (+2.93) | 8.75 → 11.41 (+2.66) |

The H sweep, which v2 did not run, gives 3.61× at ss / −40 °C / 2.97 V up
to 4.68× at ff / 125 °C / 3.63 V, so all 50 recorded v3 roots pass.

### Startup, envelope and the other rows

- **Startup against the small-signal prediction.** A linear fit to
  ln(RMS current) between 0.1 and 5 µA gives e-folding times of 41.99 µs
  on nominal N (T/160) and 134.39 µs on nominal H (T/160). The independent
  estimates `2 Lm / (Rneg − Rm)` from the AC roots are 41.96 and 134.33 µs.
- **High-ESR control.** With `R_m` raised to 1,443 Ω, twice the largest
  `R_neg` in the N sweep, the motional RMS decays from 2.63 nA to 0.13 pA
  over ten predicted time constants and CLK_OUT never crosses. The control
  passes.
- **Timing.** With the final window as reference, the provisional 90 %
  crossing is at 0.464–0.701 ms over the 25 N points (2 ms deadline) and
  1.645–2.434 ms over the 25 H points. The 1 % swing and RMS band holds
  from 0.585–0.915 ms on N and from 1.850–2.769 ms on H (10 ms deadline)
  to the end of each record.
- **Duty and levels.** A 1:1 clock at all 50 points. Mean duty is
  47.38–50.58 % on N and 47.45–50.59 % on H, and no single cycle of the
  final 256 leaves 46.91–51.43 %. Every cycle reaches the 0.1/0.9 VDD
  levels.
- **Drive away from nominal.** 4.78–14.53 µW over the N points (v2:
  7.27–21.43 µW). Over the H points 23.3–26.2 µW at −40 °C, 35.9–40.7 µW
  at 25 °C and 52.1–70.8 µW at 125 °C, the highest at ss / 125 °C / 3.63 V.
  The 3.2 and 5 ms checkpoints of every H point agree within 0.15 %.
  With the nominal step correction the highest value is about 71.5 µW.
- **Standby.** 4.8–15.0 nA on N and 4.7–15.0 nA on H over the 10–110 µs
  EN-referenced window, with CLK_OUT below 0.2 µV.

### Rows this evidence leaves incomplete

No recorded v3 window fails a row. These stay incomplete:

- **DRIVE at nominal H, I-ACT and FREQ at nominal N.** The windows read
  38.14 µW, 127.4 µA and −14.95 ppm (zero-step estimate −6.9 ppm), each
  inside its limit. None has a justified bound on the change remaining
  in the full enabled circuit. The H envelope carries a 0.31 % slow
  modulation that the record does not show decaying, and its last two
  windows miss the 1 ppm period check. The dense-step N runs end at
  1.2 ms with the envelope still creeping. Deciding these rows needs a
  bounded steady-state reference: an independently solved periodic orbit,
  or a longer physical-Q record with a justified bound on its tail.
- **I-ACT away from nominal N.** The T/40 supply-current export is steady
  cycle to cycle at 14 N points (96–375 µA) and 15 H points (288–512 µA,
  nominal H 319.8 µA against v2's 790 µA). At the other 11 N and 10 H
  points the per-cycle means have a standard deviation above 13 µA and at
  13 of them change sign, which the mean supply current of a dissipating
  macro cannot do. The T/40 grid does not resolve the supply waveform at
  those points, as the decimation of the dense nominal N waveforms shows
  it need not. Their 256-cycle means (−9 to +612 µA) do not decide the
  row. The T/160 nominal H export has the same per-cycle spread
  (314.2 µA mean). None of these readings is near the 1.2 mA
  limit, but the row needs a dense or damped export at those points.
- **FREQ away from nominal N.** The 24 N extremes and the 24 H extremes
  have only T/40 transients, whose pull (−2091 to −1907 ppm) is the step
  bias. Nominal H has one T/160 run at −131.04 ppm, close to nominal N's
  −136.60 ppm at that step, and none finer. The small-signal roots are at
  +14.5 to +31.2 ppm (N) and +9.4 to +20.9 ppm (H).
- **DRIVE away from nominal H**, **START**, **SETTLE**, **DUTY/LEVEL** and
  **I-OFF** as certified rows. The windows above are observations at one
  step size. The adjacent-window check passes at 3 of 25 N and 6 of 25 H
  points at T/40, and in the T/320, T/640 and H T/160 runs.
- **Passive process sections, mismatch and extraction.** Every run uses
  the typical resistor and MIM sections. `XRS` sets the reference current,
  so the slow and fast resistor sections move the margin, and the lowest H
  point has 20 % of headroom. One unarchived AC probe of that point read
  3.16× with the slow resistor section and 4.20× with the fast one. It is
  not recorded evidence. Those sections, the 200-run mismatch set and
  layout parasitics belong to #8.
- **Noise.** PHASE-NOISE and PERIOD-JITTER are not measured on v3 (#6).

### V3 disposition for layout

**The evidence supports `pierce_osc_v3`, in place of v2, as the revision
to take into layout (#7) and extracted qualification (#8), with nominal H
DRIVE and nominal N I-ACT and FREQ carried as incomplete rows, not as met
ones.** V2 was held because its measured windows were over two limits.
V3's windows on the same fixtures are under them: nominal H drive reads
38.1 µW against 100 µW and nominal N supply current 127.4 µA against
600 µA. The nominal N clock pull converges under step refinement to an
interval inside ±100 ppm for its 1.2 ms window, and the margin floor holds
at all 26 required points and at the 24 further H points. That removes
the reason for the v2 hold. It does not decide the three rows: none has a
justified bound on its settled value, so each can still fail. The layout
decision therefore rests on window headroom (2.6× in drive power, 4.7× in
supply current), not on a certified pass, and #8 has to close these rows
against a bounded steady-state reference before any of them is reported
as met. What a schematic-level decision still lacks is that reference,
not another sizing change. Layout should treat the reference
resistor `XRS`, the `XCA`:`XCD` divider and the 40:1 gain mirror as the
matched and extracted-critical structures, and #8 should run the lowest H
margin point (ss / −40 °C / 2.97 V) with the slow resistor section first.
