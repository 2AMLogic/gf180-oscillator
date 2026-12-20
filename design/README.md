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

### What the first feasibility sweep found

Record `sim/dut-feasibility/records/20261220-222159-9e997d8.md` is the
evidence (ngspice 47, gf180mcuD at open_pdks `f6eeac7`, batch fleet, 52
decks). Measured against the proposed limits, nothing relaxed:

- **MARGIN misses the 3× floor at 14 of the 25 N points and at H.** `R_neg` is
  170 Ω at N nominal (2.8×), 232 Ω at ff / −40 °C / 3.63 V (3.9×) and 118 Ω at
  ss / 125 °C / 2.97 V (2.0×); H nominal is 69 Ω (1.15×). Drive and margin both
  scale with `I_TAIL`, so this topology cannot buy margin with current without
  spending it on the crystal.
- **START is slow because the margin is thin.** The enable transient seeds the
  tank with about 10 nA (the output slews in 0.4 µs, slow against 24 MHz) and
  the e-folding time `(R_neg − R_m)/(2 L_m)` is about 180 µs at N nominal. The
  90 % crossing lands at 2.29–2.39 ms, past the 2 ms deadline, at the 14 points
  that reached it within the 2.4 ms record; at the other 11 the swing was still
  0.03–1.5 Vpp when EN fell. H did not sustain oscillation within the record.
- **DRIVE** is 0.3–123 µW where the amplitude had settled; 100 µW is exceeded
  at ff / −40 °C / 3.63 V (123 µW) and fs / −40 °C / 3.63 V (119 µW). The
  remaining points are `incomplete`: the amplitude was still growing at EN
  fall, so the reference interval is not a bound.
- **FREQ**: the motional-plane AC root sits +0.2…+2.1 ppm from 24 MHz at all
  25 N points, so the crystal sees its marked load. The transient period reads
  1.9–2.1 ‰ low, which is the trapezoidal rule's discrete-resonance bias at
  the T/40 step (the predicted value is tabulated per point); the CLK pulling
  cannot decide ±100 ppm at this step and is reported `incomplete`.
- **DUTY** is 56–88 %: `MB1`'s trip point is below `VREF` and XOUT's swing is
  asymmetric about it. `MB1`'s PMOS needs to be about 2.5× wider and the
  reference re-centred.
- **I-ACT** is 297–556 µA mean (417 µA at N nominal, under the 600 µA limit),
  `incomplete` wherever the amplitude was still growing. **I-OFF** fails:
  0.8–83 µA flows in the 10–110 µs standby window (largest where the swing
  was largest), while CLK_OUT stays at 0 V. The EN-low operating point is
  1.2 nA, so the standby current is the decaying tank feeding the supply
  through the stage after the enable pull-down; the next candidate needs a
  clamp on XIN as well as XOUT.

The next candidate needs an amplitude loop or a startup kick to decouple
small-signal gain from steady-state drive, a re-centred buffer, a clamp on
both crystal pins in standby, and a finer transient step (the FREQ row needs
the trap-rule bias well under 100 ppm, i.e. `tmax ≤ T/400`).
