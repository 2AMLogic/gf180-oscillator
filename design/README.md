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
