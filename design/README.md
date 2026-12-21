# design

Schematics (xschem) and the committed candidate netlists. The first candidate
is a hand-written SPICE subcircuit that the DUT benches of `sim/` compose
into their decks; drawing it as an xschem schematic and netlisting it with
`klt netlist` is left to the layout issue (#7), which needs the symbols anyway.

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
