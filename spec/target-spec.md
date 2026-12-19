# Pierce crystal oscillator target specification

Status: proposed

This six-pin macro sustains the fundamental mode of an external, parallel-load-rated AT-cut quartz crystal. All limits below are proposed acceptance criteria. The [founding decision record](decision-records/DR-0001-target-spec.md) gives their sources, allocations and review status.

## Block and board boundary

| Pin | Connection at the macro boundary |
|---|---|
| VDD, VSS | Single 3.3 V CMOS supply, 2.97–3.63 V relative to VSS. Use an ideal DC source and VSS = 0 V in the reference benches. Measure the entire macro at this feed. |
| XIN, XOUT | High-impedance amplifier input and sustaining-stage output. Connect one crystal directly between them. Bias feedback, sustaining stage, amplitude control, load capacitors and output buffer are on die. |
| EN | Active high, referenced to VSS/VDD. Drive rail to rail with a 10 ns linear edge. Low shuts down the sustaining stage and clamps the clock low. |
| CLK_OUT | Buffered CMOS output, loaded with 50 fF to VSS in addition to its intrinsic capacitance. It drives an on-chip receiver. |

Use one fixed 8 pF nominal MIM load from each crystal pin to VSS. Each board capacitor from pin to VSS supplements that leg. At the crystal terminals the passive load estimate is
`C_L,applied = C1 C2 / (C1 + C2) + C_bridge`, with `Ci = C_MIM,i + C_ext,i + C_pad,i + C_board,i + C_pin,i`.
`C_pad` budgets the **pad and ESD together**, 1–3 pF per pin, 2 pF nominal. `C_board = 0.5 pF` per pin includes package/trace to ground. Use zero direct board coupling (`C_bridge`) in the reference fixture. Crystal shunt capacitance `C₀` belongs inside the crystal model.

For a crystal marked `C_L = 8 / 10 / 12 pF`, fit **5 / 9 / 13 pF** external per leg respectively. At nominal pad load and a 0.5 pF allowance per leg for intrinsic device/wiring capacitance, this gives 16 / 20 / 24 pF to ground on each side. Use the actual device and extracted parasitics once available. Keep the board capacitors fixed through PVT and mismatch. The macro area excludes the external crystal, board capacitors, package, pad ring and its ESD cells. If the pad model already includes its protection capacitance, use its value once. [TI SN74LVC1GX04, §9.2](https://www.ti.com/lit/ds/symlink/sn74lvc1gx04.pdf) and [ST AN2867, §§3.1–3.3](https://www.st.com/resource/en/application_note/an2867-oscillator-design-guide-for-stm8afals-stm32-mcus-and-mpus-stmicroelectronics.pdf).

## Crystal fixtures

Place `R_m`, `L_m` and `C_m` in series, in parallel with `C₀`, across XIN–XOUT. Here ESR means the crystal's **series-resonance motional resistance**. Use `ESR_max = 60 Ω` for qualification. If a part specifies resistance at load resonance, convert it to the motional plane first. The fixture represents the rated fundamental, with crystal manufacturing tolerance, aging and temperature drift set to zero so that the macro's pulling can be measured independently. Select a physical crystal order code rated for the intended temperature, load and drive.

For the lossless frequency convention, `f_s = 1/(2π√(L_m C_m))` is series resonance and `f_a = f_s √(1 + C_m/C₀)` is unloaded antiresonance. The marked frequency is **loaded**, `f_L = f_s √(1 + C_m/(C₀ + C_L))`. Given the table inputs, solve for `f_s`, then set `L_m = 1/((2π f_s)² C_m)`. Keep finite `R_m` in every run. Motional `Q = 2π f_s L_m/R_m`. [TI SWRA495, §§1.1–1.4 and Table 1-1](https://www.ti.com/lit/an/swra495/swra495.pdf).

| Fixture at 24 MHz loaded | Rated C_L | R_m | C₀ | C_m | f_s | L_m | Q |
|---|---:|---:|---:|---:|---:|---:|---:|
| N, nominal | 10 pF | 20 Ω | 1.2 pF | 3.4 fF | 23.996358 MHz | 12.93811 mH | 97,536 |
| H, high ESR and shunt capacitance | 12 pF | 60 Ω | 5.0 pF | 3.4 fF | 23.997600 MHz | 12.93677 mH | 32,510 |

N takes its motional resistance, capacitance and shunt capacitance from TI's 24 MHz characterization crystal and recenters the load at 10 pF. H combines the draft ESR ceiling with a commercial shunt-capacitance bound. It stresses startup gain. A lower-loss crystal can draw more motional current. For the range tests below, change the marked frequency or load and **recompute** `L_m` using the unrounded equations. Keep that crystal fixed while varying pads, temperature or supply. [Abracon ABM8G, standard specifications](https://abracon.com/Resonators/ABM8G.pdf) and [ECS ECX-53, ESR table](https://ecsxtal.com/store/pdf/ECX-53.pdf).

## Coverage and pass rule

| Campaign | Required conditions |
|---|---|
| P, deterministic | Full Cartesian product of gf180mcuD 3.3 V MOS `tt, ff, ss, fs, sf` × VDD `2.97, 3.30, 3.63 V` × die temperature `−40, 25, 125 °C` = **45 distinct die conditions**. Disable random variation. Map `tt` to the installed typical section (upstream `typical`). Use the passive sections paired with each MOS corner where provided, and typical for independently selectable passive sections. Record the resolved sections. |
| M, mismatch | **200 distinct die draws**, seeds 1 through 200, at typical global process, 3.30 V, 25 °C. Enable the PDK local device mismatch models, disable global statistical variation, record enabled families and any fixed passives. Run N and H on the same sampled die, with 2/2 and 3/3 pF pads respectively. Reuse each draw for the on, off, AC and noise benches. Keep noise seeds independent of mismatch. |
| G, geometry | One assembled DRC-clean, LVS-matched top cell at the same revision as the extracted electrical benches. Measure both geometry rows once. |

At each P point, run **N** with 2/2 pF pads, and run **both** crystal profiles (N and H values of `R_m, C₀, C_m`) at **16, 24 and 32 MHz**, rated **8 and 12 pF**, with (XIN, XOUT) pad pairs **(1,1), (1,3), (3,1), (3,3) pF**. These are the large-signal qualification fixtures. Screen the intervening range in AC at 1 MHz spacing, including 10 pF rated load, with the same profiles and pad pairs. Add any interior local minimum of margin to the physical startup/drive tests. Report sampled frequencies and the limiting combination. For a new crystal with different motional parameters, repeat qualification with its fitted BVD model.

Every applicable target must pass at every required point (200/200 draws for M). A missing required crossing or a missed deadline fails that case. A convergence failure, absent noise model, duplicated seed or omitted condition leaves the campaign incomplete. Require each planted control to be rejected by the same check used for the passing case. Keep control output identifiable. Record per-case values, worst case and coordinates, netlist/layout and PDK revisions, simulator version, seeds, decks and measurement windows. [GF180MCU public model sections and mismatch switches](https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_pr/blob/9f992d5a9186d1f7820c58f039c484ad35b2edea/models/ngspice/sm141064.ngspice).

## Electrical acceptance

In the enabled benches, hold EN at VDD after turn-on. For settled measurements use two adjacent windows of 256 complete crystal cycles. Require the mean per-cycle differential XIN–XOUT peak-to-peak swing and motional RMS current each to change by ≤0.1% between windows and the mean output period by ≤1 ppm. Use the last window unless a longer record is specified. Require one rising and one falling clock crossing per crystal cycle. A flat trace cannot qualify as steady oscillation.

| Row | Proposed limit and measurement | Required failure control |
|---|---|---|
| SUPPLY / EN | P, M. Verify actual VDD/VSS and die temperature against the campaign manifest. Require enabled operation below and, from 10 µs through 110 µs after EN falls through half-supply, CLK_OUT ≤ 0.1 VDD into 50 fF. | Substitute 3.30 V for the 2.97 V deck and reject the coverage record. Hold CLK_OUT high in standby and reject the interface result. |
| LOAD | P, M. Check external component values against the marked C_L, pad budget and connection map above. Recover each of 8, 10 and 12 pF to within 0.01 pF in the nominal passive fixture before adding active gain. Record actual extracted pin capacitances and output pulling. | A 4 pF pad on either pin or a duplicated C₀ fails the fixture check. |
| FREQ | P, M. Sustain a 1:1 clock on the selected fundamental. Measure `f_out = 256/(t_rise,256 − t_rise,0)` at 0.5 VDD. Require `abs(f_out/f_L − 1) ≤ 100 ppm` with the ideal-frequency crystal above. Range target 16–32 MHz, stretch 8–48 MHz using the same method. | A doubled clock or a loaded frequency shifted by +200 ppm fails. |
| MARGIN | P (including interior AC points), M. At the motional plane defined below require positive `R_neg/ESR_max ≥ 3.0` (≥180 Ω, stretch ≥5.0). Use 60 Ω in the denominator even for N. | Remove sustaining gain. Require the signed resistance check to fail. Raise motional ESR above the available negative resistance and verify decay as described below. |
| DRIVE | P, M. Integrate `I_m,rms² = mean(i_m(t)²)` through the **series branch** over the settled window. Require `P_xtal = R_m I_m,rms² ≤ 100 µW` (stretch ≤50 µW). Use a crystal rated for at least the applied drive. | Feed the extractor a 2 mA RMS motional sine in 60 Ω. It must flag 240 µW. |
| START | P, M. N at 24 MHz, 10 pF rated load and nominal pads must reach 90% of settled crystal swing in ≤2.0 ms (stretch ≤1.0 ms). All other qualification fixtures must start and settle within a 10 ms observation. Use the physical-Q procedure below. | Increasing ESR past the oscillation threshold must give a decaying seed and no sustained 90% crossing. A 2.1 ms N trace must miss the timing limit. |
| DUTY / LEVEL | P, M. For **each** settled cycle use interpolated 0.5 VDD crossings at CLK_OUT. Require high time/period = 45–55% (stretch 48–52%), minimum ≤0.1 VDD and maximum ≥0.9 VDD into 50 fF. | A rail-to-rail 60% clock fails duty. A 50% clock limited to 0.2–0.8 VDD fails level. |
| I-ACT | P, M. Average current from VDD including bias, sustaining amplifier, and buffer driving 50 fF. At N, 24 MHz, typical, 3.30 V, 25 °C and nominal pads require ≤600 µA (stretch ≤300 µA). At every other enabled point require ≤1.20 mA. | Add 650 µA DC at the measured feed on N, or 1.3 mA on H. The corresponding ceiling must fail. |
| I-OFF | P, M. After a settled enabled run, drive EN low. Average total VDD current over the same 10–110 µs standby window used for CLK_OUT. Require ≤1 µA. | Add a 2 µA VDD-to-VSS leakage path in standby and reject it. |
| PHASE-NOISE | At N in all P and M conditions, measure SSB phase noise of the CLK_OUT fundamental at +10 kHz offset. Require `L(10 kHz) ≤ −130 dBc/Hz` into 50 fF. Use the noise procedure below. | Inject calibrated phase noise with one-sided `Sφ = 2 × 10⁻¹² rad²/Hz` at the offset. It alone gives −120 dBc/Hz and must fail. |
| PERIOD-JITTER | At N in all P and M conditions, require ≤10 ps RMS single-period jitter of rising CLK_OUT edges at 0.5 VDD into 50 fF. Use the noisy edge record below. | A record with periods alternating 20 ps above/below the mean must fail. |

### Motional-plane AC and physical startup

1. At the enabled DC bias remove only the series motional branch. Keep C₀, both load legs, pad models and buffer connected. Inject floating AC current **into XIN**, returning from XOUT. Compute `Z_osc = (V_XIN − V_XOUT)/I_test`. At the fundamental root of `Im(Z_osc) + ωL_m − 1/(ωC_m) = 0` near the marked load resonance, report frequency, signed `Re(Z_osc)` and `R_neg = −Re(Z_osc)`. Reject a missing root or nonpositive R_neg. A bare-pin sweep can be converted with `Z_osc = 1/(1/Z_bare + jωC₀)`. This convention puts the available gain and the series loss in ohms at the same plane.
2. With physical components restored and VDD stable, initialize at the EN-low operating point with zero excess capacitor voltages and a 0.5 nA motional-inductor current directed XIN to XOUT. Start the 10 ns EN ramp at **t = 0**. This deterministic seed is comparable to `√(kT/L_m) ≈ 0.56 nA` on N at 25 °C. Preserve the enable transient and record the seed. Use the cycle-by-cycle peak-to-peak value of the differential crystal voltage, with cycles delimited by positive-going motional-current zero crossings. The reference swing is the mean of the final settled window. Report the time from zero to the end of the **first** cycle reaching 90% that stays above threshold for the next 32 cycles. Require subsequent settling.
3. For an independent small-signal check, start at the enabled bias with the same seed. Fit the slope of log motional-current envelope over at least one e-fold below 10% of settled amplitude. For a high-Q branch with motional reactance dominating the slope, `σ ≈ (R_neg − R_m)/(2L_m)`. More generally use the local slope `d Im(Z_osc + Z_m)/dω` in the denominator or solve for the full linearized pole. Require the fitted rate to agree with the linear prediction within 10% in the small-signal region. The critical transconductance is the enabling-stage transconductance at which R_neg equals R_m. As amplitude grows, gain compression changes the slope. An envelope solver must integrate the amplitude-dependent growth rate through 90%, including enable/bias settling and the approach to limiting. [Vittoz, Degrauwe & Bitz, IEEE JSSC 23 (1988), 774–783](https://doi.org/10.1109/4.318).
4. A reduced-Q or envelope shortcut qualifies only after paired full physical-Q transients at typical N and H and the predicted slowest P and M cases for each profile. Match early growth rate and time to 90% separately to within 10% of each physical result, with identical seed, enable and load. Use the upper timing bound (predicted time divided by 0.90 for a 10% error relative to physical time), or use a direct physical run. Repeat validation for a changed model or extrapolation outside the validated conditions. Run the negative control with physical Q parameters except for `R_m` raised to twice the largest positive R_neg in the fundamental sweep. Require decay toward the noise floor at enabled bias and no sustained clock after enable feedthrough for at least ten predicted decay constants. A low-Q trace or a linear extrapolation through clipping alone provides no timing evidence.

### Noise measurements

Use a settled autonomous oscillator, quiet supplies and enable, and thermal and flicker device noise plus the motional resistor's thermal noise at the run temperature. Include the output buffer. For phase noise use periodic steady-state oscillator noise analysis or a validated noise-enabled transient with phase demodulation. Report the carrier, offset, one-sided phase spectral density and `L = 10 log₁₀(Sφ/2)` in dBc/Hz. For transient estimation use ≤1 kHz equivalent noise bandwidth and average at least 20 independent spectra around the offset. Check the calibration with the planted noise floor.

For period jitter, observe the 50 fF output through an ideal unity-DC-gain single-pole 200 MHz measurement filter. Interpolate 10,001 successive rising crossings from a noise-enabled transient. Compute the sample standard deviation of the 10,000 adjacent periods about their mean, in ps. Halve the maximum timestep and double the simulated noise bandwidth until RMS jitter changes by ≤5%. Record bandwidth, timestep, and noise seed. A noiseless periodic transient or an integrated phase-jitter number cannot establish this row. [TI SNAA285, time-domain jitter measurement](https://www.ti.com/lit/an/snaa285/snaa285.pdf).

## Physical acceptance

| Row | Proposed limit and measurement (G) | Required failure control |
|---|---|---|
| AREA | ≤0.030 mm² (stretch ≤0.015 mm²). In the signed-off GDS measure width × height of the top-level rectangular placement boundary enclosing all macro geometry and required keep-outs. Include MIMs, feedback, buffers, switches, contacts, wells, taps, guard rings, wiring and internal whitespace. Record cell, database units, dimensions and GDS revision. | A 200 µm × 160 µm boundary measures 0.032 mm² and must fail even if the devices fit inside 0.030 mm². |
| AREA-EFF | ≥40% device-footprint utilization. Divide the planar **union** area of the bounding boxes of LVS-corresponding functional MOS, resistor and capacitor devices by AREA, then multiply by 100. Use leaf device footprints at their placed transforms, clipped to the boundary. Count overlaps once. Exclude filler, dummy-only cells, routing and isolation from the numerator. Archive the selected instances and union area. | A 0.025 mm² macro with 0.009 mm² of qualifying union area passes AREA but must fail AREA-EFF at 36%. |
