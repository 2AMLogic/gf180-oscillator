# Noise-flow qualification record — 2026-12-21

**Qualification is incomplete.** The planted estimator controls and the simulator Johnson-noise calibration have been demonstrated. The simulator phase control, active-device noise coverage and DUT measurements are pending. Section 3 preserves the initial calibration result and the run that supersedes it.

Contract: specification draft `e51a57f9da62018831ea4e4aaf22edb74a09bea8` (`spec/target-spec.md`, "Noise measurements" and the PHASE-NOISE / PERIOD-JITTER rows), permitted for #6 by operator ruling r45-d06 revision 2. Candidate: `design/netlist/pierce_osc_v1.spice` at `9485823` (the #3 candidate, PR #11). PDK: open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`, gf180mcuD, `sm141064.ngspice` section `typical` for `tt`, `res_typical`, `mimcap_typical`.

This record is append-only. Later records supersede rows by saying why; nothing here is deleted.

## 1. Simulator capability survey (tool pins)

Observed on this host (`loom-crew-6`) on 2026-12-21 with the fleet provisioner's installs.

| Tool | Build | Autonomous oscillator noise | Noise-enabled transient | Device thermal / flicker noise | Verdict |
|---|---|---|---|---|---|
| ngspice | 47, created 2026-11-13, KLU, `~/.local/opt/ngspice-47p1` | none: `pss` is "no such command available" (EE review of #4); there is no `.trnoise` dot card either (`unimplemented dot command '.trnoise'`) | **yes**: `TRNOISE(NA NT NALPHA NAMP ...)` on independent V and I sources (manual §4.1.7, §11.3.11); Gaussian samples of RMS `NA` held `NT`, reproducible with `setseed` | BSIM4 (`level=54`, `version=4.5`, `tnoimod=0`, `noia/noib/noic`, `ef=0.95`) carries thermal and unified flicker noise, evaluated by the AC `.noise` analysis only — **not** in transient | selected for the transient flow |
| Xyce | 7.10.0 serial open-source, `~/.local/opt/xyce-7.10.0` | none: `.NOISE` is the small-signal AC noise (Reference Guide `NOISE_Command.tex`); `src/AnalysisPKG` at `Release-7.10.0` has only `N_ANP_NOISE`, `N_ANP_HB`, `N_ANP_MPDE` | none (no transient-noise analysis in the 7.10 sources or User Guide) | BSIM4 stationary noise in AC `.NOISE` only | cannot supply either row |

Consequence for the contract: neither installed engine has a periodic steady-state oscillator noise analysis, so PHASE-NOISE is measured by the alternative the draft allows, "a validated noise-enabled transient with phase demodulation", and PERIOD-JITTER from the same kind of transient. The simulator pin is the existing `ngspice_min_major` floor of 47 (`sim/toolchain.json`), mechanism `TRNOISE()`.

Device-noise coverage in the transient is the open item. ngspice cannot inject BSIM4 noise in a transient, so the active devices need explicit calibrated sources (bias-dependent channel thermal and flicker noise derived from the models' AC noise). That calibration is **not** part of this record.

### Engine behaviours the decks must respect (observed)

* `TRNOISE` is a source type, not an analysis card. `setseed <n>` in the control block makes the sequence reproducible; `set notrnoise` switches all of them off.
* This build refuses batch `.print noise` (`can't parse 'inoise'`) and a control-line `noise` whose plot is not selected; the sweep runs with `noise v(out) src dec ... 1`, and the spectrum is exported after `setplot noise1` (the integrated plot is left current otherwise).
* `.temp` is honoured by ngspice. Xyce ignores it (`.options device temp=` instead) — relevant only if Xyce is ever added as a cross-check.
* With `.options interp` the exported grid of this build is `TSTEP/50` (observed 1e-11 s for `TSTEP` = 5e-10 s), not `TSTEP`. `sim/harness/noise.py` exports through `interp`; the reading code must take the grid from the data, never from the card.

## 2. Measurement flow (`sim/harness/noise.py`)

| Step | Implementation | Known answer |
|---|---|---|
| PHASE-NOISE | crossings → carrier; RF band-pass (`f0/2` to `f0`, four poles each) → mix to DC → average over half a carrier period (block rate and first null ≈ `2 f0`) → four-pole low-pass → decimate to 100 kHz → Hann periodograms of 1.5 ms (ENBW 1.000 kHz) → mean over the ±1 kHz bins and all segments; `L = 10 log10(S_phi/2)` | planted `S_phi = 2e-12 rad^2/Hz` on an ideal clock reads −120 dBc/Hz within the test tolerance and the row check fails it |
| PERIOD-JITTER | exact single-pole 200 MHz response to the sampled CLK_OUT (also built from ideal elements in the deck) → 10,001 successive rising half-supply crossings → sample standard deviation (n−1) of the 10,000 adjacent periods, in ps | periods alternating ±20 ps about the mean read 20.0 ps and fail; ±2 ps passes; a noiseless record is incomplete |
| qualification gate | the row stays `incomplete` unless ENBW ≤ 1 kHz with ≥ 20 independent spectra, or the record is noiseless (PSD below the demodulator floor) | a 3 ms record is incomplete |
| convergence | `relative_change` between the (timestep, bandwidth) settings; ≤ 5 % required | unit-tested on the arithmetic only |

Tests: `python3 -m unittest discover -s sim/tests -t sim/tests` — 112 tests, 18 of them `test_noise.py` (hermetic, stdlib only, 7 s).

Limits of the flow recorded here:

* Demodulator numerical floor ≈ −167 dBc/Hz (double precision in the unwrap/detrend path). A record below −160 dBc/Hz is reported incomplete; the −130 dBc/Hz row has 37 dB of headroom.
* The planted phase-noise control in the tests is carrier-independent and runs at 1 MHz with phase noise band-limited to `f0/4`. A phase-modulated clock whose phase-noise bandwidth approaches the carrier cannot be demodulated by any mixer (the lower sideband folds onto baseband, +3 dB); the real candidate is nowhere near that regime.
* One boxcar decimation stage folds about 10 % of white phase noise from above its Nyquist into the band. This is inside the test tolerance and is noted for the campaign, where the record is long enough to use a sharper decimator if the bias matters.

## 3. Simulator-run controls

**Initial entry.** No simulator results were recorded in this step. The decks exist (`johnson_deck`, `planted_phase_deck`, `device_noise_deck`, `dut_noise_deck`) and are unit-tested at the card level; the runs below must be executed and their outputs appended before any row is claimed.

| Control | Deck | Pass criterion | Status |
|---|---|---|---|
| TRNOISE calibration (Johnson noise) | `johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25)` | capacitor variance `kT/C` = 4.11e-9 V²; source PSD `4kTR` = 1.655e-14 V²/Hz at 1 MHz and 100 MHz | **pending** — first attempt exported the random source correctly (samples within a few `NA`) but read 0 V on the capacitor node; deck to be corrected before recording |
| Planted PHASE-NOISE through the simulator | `planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 32e-3)` | −120 dBc/Hz ± 1.5 dB, row check fails | pending |
| GF180 device noise in AC | `device_noise_deck(model, w, l, vgs, vds, 25)` | component table shows `id` (thermal) and `1/f` (flicker) for `nfet_03v3` and `pfet_03v3` | pending |
| Active-device noise in the transient | not yet designed | calibrated sources agree with the AC `.noise` of the same device at the same bias (thermal and flicker) | **open** — required for coverage; a missing required noise source leaves qualification incomplete |

### Johnson calibration — measured 2026-12-21

The first deck left one terminal of the source floating. Grounding its return and connecting its positive terminal to the resistor closed the RC loop. This run supersedes the pending Johnson row above. It uses only ideal R, C and a transient noise source.

| Quantity | Measured | Thermal prediction at 298.15 K | Measured / predicted |
|---|---:|---:|---:|
| Capacitor sample variance | 4.02768 × 10⁻⁹ V² | 4.11640 × 10⁻⁹ V² (`kT/C`) | 0.978 |
| Source PSD at 1 MHz | 1.76808 × 10⁻¹⁴ V²/Hz | 1.64656 × 10⁻¹⁴ V²/Hz (`4kTR`) | 1.074 |
| Source PSD at 100 MHz | 1.40989 × 10⁻¹⁴ V²/Hz | 1.64656 × 10⁻¹⁴ V²/Hz (`4kTR`) | 0.856 |

The run used ngspice-47 (build dated 2026-12-07 11:16:27 UTC), 1 MΩ, 1 pF, 25 °C, a 0.5 ns noise interval and 0.5 ns maximum timestep. The deck exported capacitor and source voltages on a uniform 0.25 ns grid with `linearize`. After discarding the first 5 RC time constants, the 5–400 µs window contained 1,580,001 samples. The variance was 2.2% below theory over 395 RC time constants. Both PSD frequencies fell on bin centers (250 kHz spacing). Across 98 non-overlapping Hann segments, the standard errors of the mean source PSD were 0.180 and 0.128 × 10⁻¹⁴ V²/Hz, respectively. Both readings were within two standard errors of `4kTR`.

The segment record contains sample counts, capacitor means and sample variances, and the two source periodogram values. The last 12,001 samples enter the capacitor variance only. [Recorded segment measurements](johnson-20261221.csv)

From the repository root, run the following with ngspice-47 on `PATH`. The deck sets seed 20261221. A second run with the identical deck and seed on this build measured 4.51079 × 10⁻⁹ V² on the capacitor and 1.46753 and 1.54656 × 10⁻¹⁴ V²/Hz at the two source frequencies. The waveform changed between runs. For this build the statistical agreement supersedes the sample-replay claim in section 1.

```sh
PYTHONPATH=sim python3 - <<'PYTHON'
from bisect import bisect_left
from pathlib import Path
from statistics import variance
from harness import noise

work = Path("sim/noise-qualification/_build/johnson")
deck = noise.johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0, seed=20261221)
noise.run_deck(deck, work, "johnson")  # ngspice -b johnson.sp
t, (capacitor, source) = noise.parse_wrdata(work / "ktc.txt")
start = bisect_left(t, 5e-6)
print(variance(capacitor[start:]))
print(noise.voltage_psd(t[start:], source[start:], [1e6, 100e6], n_seg=16000))
PYTHON
```

Generated `johnson.sp` SHA-256 `00b40e2a51057c7096e8cd9c232b675153d20631ec05f7aa818db6c4dd674a91`. Recorded `ktc.txt` SHA-256 `ce0b90f2ee06043c453d64a1f60c4edc5de1daf65a095f76b40c2415fd5a28e1`.

### Review follow-up — 2026-12-21 (supersedes the corresponding statements above)

Section 2's PHASE-NOISE row and the "pending" device-noise entry in the table above are superseded as follows; nothing above was deleted.

* **Mixer image.** The block average rounds to whole samples, so on a fixed grid it nulls `-2 f0` only for a carrier that happens to fit. The demodulator now applies a three-tap notch `1 - 2cos(w) z^-1 + z^-2` (`w = 4 pi f0 dt`, divided by its DC gain) to the mixed signal, which places zeros exactly on the image for any grid. Regression: a 1.005 MHz carrier on the 20 MS/s grid reads within 1.5 dB of the 1.000 MHz carrier under the same planted phase noise, and a pure 1.005 MHz sine is `incomplete`.
* **Uniform grid.** `phase_noise` and `voltage_psd` reject a record whose samples deviate from the ideal uniform line by more than 1e-3 of a step (this tolerates rounded exported times, not a timing wander). `planted_phase_deck` now sets `.options interp`; ngspice-47 then exports a uniform 5.208 ns grid for a 200 us run of the 24 MHz planted deck (38,401 samples, accepted by the check).
* **Jitter row.** `check_period_jitter(rms_ps, periods, enabled)` is `incomplete` unless the deck carries a nonzero `TRNOISE` source and all 10,000 adjacent periods are present (`jitter_row`). Regressions: a noiseless 24.001 MHz sine at 2.4 GS/s through the 200 MHz filter (interpolation RMS above the old 1e-6 ps threshold) is `incomplete`; the planted +-2 ps and +-20 ps controls now run the full 10,001 crossings and read pass and fail.
* **Device noise.** The drain bias source clamped `v(d)`, so the old output was zero. The deck senses the drain current through a noiseless 1 ohm transimpedance (`Hs out 0 Vd 1`) and exports total, thermal (`onoise.m1.id`) and flicker (`onoise.m1.1overf`). Smoke run on the pinned GF180 models (W/L 80/0.5 um, VGS/VDS = 1/1.5 V NMOS, -1/-1.5 V PMOS, ngspice-47, single unit): the NMOS total is 2.40e-9 at 100 Hz and the PMOS total is 2.70e-10 at 100 Hz (1 ohm, so A/sqrt(Hz)); both are nonzero at the 100 Hz and 10 MHz ends of the sweep (PMOS: 4.05e-12 at 10 MHz). Comparison of the thermal and flicker components against the transient sources remains **open**.

The planted-phase simulator run, the DUT run and the timestep-too-small note at `t_end = 100 ns` are unchanged and still pending under #6.

## 4. DUT run — pending

Nominal N fixture, `tt`, 25 °C, 3.30 V, buffered CLK_OUT into 50 fF, EN held at VDD, motional-resistor thermal noise as a `TRNOISE` source of PSD `4 k T R_m` in series with `R_m`, measurement filter on CLK_OUT. Deck: `noise.dut_noise_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), nt, t_end)`.

No run is recorded. Two things must be shown before either row is reported from the DUT:

1. **Settling.** The archived nominal N row (`sim/dut-feasibility/records/20261220-233207-0fb008f.md`) reports stability `NO (256/256, 1.57, 1.57, -28.2)` and incomplete settling at 2.4 ms enabled. The noise record needs a justified steady-state interval first (longer enabled interval and finer timestep, or the #12 candidate), and the netlist revision used must be written here.
2. **Noise-source coverage.** Motional-resistor noise alone is not the contract: the active devices' thermal and flicker noise (sustaining stage and buffer) must be in the transient (section 3, last row).

Phase-noise qualification additionally needs a 30 ms noise record (20 × 1.5 ms); the period-jitter record needs 10,001 crossings (≈ 417 µs at 24 MHz). Record bandwidth (`NT`), maximum timestep and the seed for each run, and the halved-timestep / doubled-bandwidth pair with its ≤ 5 % change.

## 5. What remains unmeasured

The pending controls in section 3 and the DUT run in section 4; all non-nominal P, M and G conditions (out of scope here, #8); the flicker-noise corner switch `fnoicor` (left at its default 0, as-extracted); buffer and bias-device noise in the transient.


## 6. Harmonic rejection and simulator control verification — 2026-12-21

This entry supersedes the mixer, planted phase export and jitter gate described in sections 2–3. Qualification of the nominal DUT remains incomplete (sections 4–5).

The RF band-pass is followed by mixing to baseband, six cascaded low-pass poles at `f0/8` on the original uniform grid, and decimation to approximately two samples per carrier cycle. This suppresses detuned harmonics before they can alias into the +10 kHz measurement band. The four-pole second-stage anti-alias filter and decimation to approximately 100 kHz follow. The discrete filter power gains at the measurement offset are divided out. The estimator discards 40 time constants per low-pass stage before counting the independent spectra, so the 30 ms minimum is the usable duration after filter initialization. Harmonics that already alias onto the fundamental on the input grid cannot be separated by digital filtering; the input sample rate and the DUT convergence check still matter.

The following deterministic controls use the same seeded phase modulation (`S_phi = 2e-14 rad²/Hz`, seed 11, four 250 kHz poles), a 1.0025 MHz carrier sampled at 20 MS/s for 32 ms, and 21 independent spectra at 1 kHz ENBW. The negative third and positive fifth harmonics mix to ±4f₀, which previously could fold to ±10 kHz.

| Clock harmonics (relative to the fundamental) | L at +10 kHz (dBc/Hz) | PHASE-NOISE status |
|---|---:|---|
| Fundamental only | −140.73313 | pass |
| Third 0.1 | −140.73310 | pass |
| Third 0.1, fifth 0.03 | −140.73310 | pass |
| Third 0.1, fifth 0.03, zero phase modulation | −239.20902 | incomplete |

Reproduce with `PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.PhaseNoiseControls.test_detuned_harmonics_do_not_fold_to_measurement_offset`.

### Generated planted-phase deck

The export now uses `TSTEP = 1/(16*f0)` with maximum internal step `min(NT, TSTEP/4)` to leave margin for the estimated carrier. The phase injection uses four buffered RC poles at `f0/4` (matching the hermetic planted control). The injected low-offset PSD stays approximately `2e-12 rad²/Hz`; the RC attenuation at 10 kHz is about 0.028 dB at the 1 MHz carrier. Band-limiting avoids the wideband image contribution noted in section 2.

Measured with ngspice-47, build dated 2026-12-07 11:16:27 UTC, single unit, seed 20261221.

| Nominal carrier | NT | Run length | Export samples / step | Estimated carrier | Spectra / ENBW | Sφ at +10 kHz (rad²/Hz) | L (dBc/Hz) | Status |
|---|---:|---:|---|---:|---|---:|---:|---|
| 24 MHz | 4 ns | 200 µs | 76,801 / 2.60417 ns | 24,000,002.28 Hz | 0 / 1 kHz | — | — | incomplete |
| 1 MHz | 96 ns | 32 ms | 512,001 / 62.5 ns | 1,000,000.0012 Hz | 21 / 1 kHz | 1.67338 × 10⁻¹² | −120.77436 | fail |

Both exports passed the uniform-grid and eight-samples-per-estimated-cycle guards. The 24 MHz run is a sampling smoke test. The 1 MHz full-length run demonstrates the carrier-independent simulator control within the ±1.5 dB criterion and fails the −130 dBc/Hz row as required. An earlier run of the same 1 MHz deck measured −119.67588 dBc/Hz. Because the noise waveform can vary even with the same seed, the simulator regression tolerates ±3 dB and checks the row status; the deterministic control retains the ±1.5 dB tolerance. The full-length 24 MHz planted run is still pending.

Run from the repository root with ngspice-47 on PATH.

```sh
PYTHONPATH=sim python3 - <<'PYCODE'
from pathlib import Path
from harness import noise

for name, f0, nt, stop in (
    ("24mhz", 24e6, 4e-9, 200e-6),
    ("1mhz", 1e6, 96e-9, 32e-3),
):
    work = Path("sim/noise-qualification/_build/review") / name
    noise.run_deck(noise.planted_phase_deck(2e-12, f0, 3.3, nt, stop), work, "planted")
    t, (clk,) = noise.parse_wrdata(work / "pn.txt")
    row = noise.phase_noise(t, clk, 1.65)
    print(len(t), noise.uniform_step(t), row)
    print(noise.check_phase_noise(row["l_dbc_hz"], row["qualified"]))
PYCODE
```

| Run | Generated deck SHA-256 | Recorded export SHA-256 |
|---|---|---|
| 24 MHz | `2603182790d6789bb2a5d3d2689743efbbbef0b62691975674c2a125651f3cd1` | `7b8e10e4689f3cecb27b4dc5bff7741a9cbc88844bdc6ffc35a99b9446703795` |
| 1 MHz | `601f47f77c1bec3ba6e4b6955be3c597db0af0718716e53607b152461a34ab7a` | `a88ba9185b381b9b01fa2931bfd8b1c95f96f965d1dae5fe108eebc1fdbf2811` |

### Disabled and short jitter records

Generated transient controls explicitly unset ngspice's `notrnoise` flag. The jitter gate examines executable `set` and `unset` commands as of the transient in the straight-line control block, along with the nonzero TRNOISE source card. A short trace reports the available adjacent periods and `incomplete`; with fewer than two periods the sample standard deviation is undefined (NaN).

The simulator negative control used the review's 24.001 MHz sine, series `TRNOISE(1e-3 4e-9 0 0)`, ideal 200 MHz measurement filter, `set notrnoise`, and `tran 1n 430u 0 0.5n` with `.options interp`. The export contained 430,001 samples, and the measured voltage across the noise source was exactly zero at every sample.

| Record | Adjacent periods | Sample RMS jitter (ps) | Effective noise enabled | PERIOD-JITTER status |
|---|---:|---:|---|---|
| Full disabled trace | 10,000 | 0.45466 | false | incomplete |
| First 1,000 samples | 22 | 0.47692 | false | incomplete |

Deck SHA-256 `ab399060abe6af0a8e73dddb042d7509cb0d2b58e9d10663a048a72ceb773954`. Export SHA-256 `52e5e4e91261432377e5c9c064a6875d5169ed9945f3b383a50753750c74fbaa`.

The simulator deck and both checks are reproduced by `PYTHONPATH=sim:sim/tests OSC_REQUIRE_NGSPICE=1 python3 -m unittest test_benches.NoiseControlBenches.test_disabled_transient_noise_cannot_pass_jitter`. The remaining jitter controls also exercise `jitter_row` with short, empty and single-period records and with the full planted ±2 ps and ±20 ps traces.

### Johnson deck fingerprint supersession

Commit `7ce64aa` added `unset notrnoise` to the shared `_control()` block, changing the deck text (and hence the SHA-256) of every generated transient deck, including the Johnson calibration, planted-phase control and DUT deck. The AC device-noise deck has its own control block and is unaffected by this change. For the Johnson deck, this is the sole text difference from the deck used for the section 3 measurements at `e1f2211`. It explicitly enables transient noise before `tran`; the original calibration already had transient noise enabled, so its measured variance, PSD values and retained export fingerprint remain valid.

Regenerating `johnson_deck(1e6, 1e-12, 0.5e-9, 400e-6, 25.0, seed=20261221)` yields the following fingerprints (UTF-8 deck text, including the trailing newline):

| Generator revision | Generated `johnson.sp` SHA-256 |
|---|---|
| `e1f2211` (section 3 run) | `00b40e2a51057c7096e8cd9c232b675153d20631ec05f7aa818db6c4dd674a91` |
| `7ce64aa` (noise explicitly enabled) | `e2b7c19e1aea2be20ea604ab762efe6e7e9768d19c1ed60f8d852da804c7674a` |

The latter supersedes the section 3 deck fingerprint for reruns using the updated generator. The two planted-phase deck fingerprints above were generated at `7ce64aa` and already reflect the updated control block. The Johnson export hash identifies the original measured waveform; reruns retain the statistical calibration criterion because exact sample replay is not guaranteed on this build.

## 7. PHASE-NOISE bandwidth calibration and row correction — 2026-12-21

The section 6 phase-noise densities and their 1 kHz bandwidth claim are superseded. At revision `19acf65`, each segment contributed the mean of three neighboring Hann bins. A 10 kHz phase tone of amplitude 10⁻⁴ rad has power 5 × 10⁻⁹ rad². Dividing that power by the old measured density on a 1 MHz carrier (32 ms at 20 MS/s) gave **2,000.14 Hz** of effective bandwidth.

Each segment now contributes one Fourier coefficient centered at exactly +10 kHz. The average runs over non-overlapping segments after filter initialization. At a 100 kHz baseband sample rate, the periodic Hann window spans 151 samples (1.51 ms), giving a nominal ENBW of 993.38 Hz. The same calibration tone produced 5.03304 × 10⁻¹² rad²/Hz over 21 segments, for a measured bandwidth of **993.43 Hz**.

### Planted controls

Reprocessing the section 6 seeded harmonic waveforms with the single-frequency estimator gives the following results. The 128 ms regression retains the same seed, grid, harmonics and ±1.5 dB tolerance. Its 84 independent samples of the density reduce the variance of the white-noise estimate.

| Harmonics on the 1.0025 MHz clock | 32 ms, 21 spectra (dBc/Hz) | 128 ms, 84 spectra (dBc/Hz) | Control status |
|---|---:|---:|---|
| Fundamental only | −141.96908 | −139.99374 | pass |
| Third 0.1 | −141.96899 | −139.99369 | pass |
| Third 0.1, fifth 0.03 | −141.96900 | −139.99369 | pass |
| Third 0.1, fifth 0.03, zero phase modulation | −240.55516 | −240.62392 | incomplete |

For the seeded `S_phi = 2e-12 rad²/Hz` control, the original 46 ms gave −122.05 dBc/Hz with 30 spectra. Extending the same waveform to 128 ms gave **−120.61 dBc/Hz** with 84 spectra, within the ±1.5 dB calibration tolerance. Both records fail the −130 dBc/Hz row limit.

### Simulator reruns and effective noise setting

The section 6 planted decks were rerun on the same ngspice-47 build with seed 20261221 and the same export settings. The disabled control adds a deterministic 10 kHz phase tone (10⁻⁵ rad), sets `notrnoise` before `tran`, and exports the noise-source voltage. All 512,001 samples of that voltage were zero. The phase tone is still measurable. Its density would satisfy the numerical row limit, but the run has no enabled noise and its status is `incomplete`.

| Control | Carrier estimate (Hz) | Spectra | Sφ at +10 kHz (rad²/Hz) | L (dBc/Hz) | PHASE-NOISE |
|---|---:|---:|---:|---:|---|
| 24 MHz, 200 µs, enabled | 24,000,002.91 | 0 | — | — | incomplete |
| 1 MHz, 32 ms, enabled | 999,999.9987 | 21 | 1.87098 × 10⁻¹² | −120.28960 | fail |
| 1 MHz, 32 ms, disabled | 999,999.99998 | 21 | 5.03303 × 10⁻¹⁴ | −135.99200 | incomplete |

The enabled deck hashes match section 6. The disabled deck SHA-256 is `a820f70b3234e106066e4b0851de18183113ad37570c55c08cd6e92d8d0ec9f5`. Export SHA-256 fingerprints for these reruns follow.

| Control | pn.txt SHA-256 |
|---|---|
| 24 MHz | `c9d8769ba09699a5dc3ce9edbde198c885f5d341bb4f5556e3005a9e164930ed` |
| 1 MHz, enabled | `f42571ecd27b0579d416c6f217d73e9e6a21190190816b2fbe605c44908d3b71` |
| 1 MHz, disabled | `0a6e78198f6107bf63fa07c3f134106a203a83f5f5c1dd870d0e11b24598c9ab` |

For enabled runs, use the inputs in the section 6 reproduction loop and the following measurement call inside the loop. Pass the deck that produced the export. The `status` includes the effective transient noise setting. A 40-sample trace of a 1 MHz sine at 20 MS/s with one rising crossing reports an undefined carrier, zero spectra and `incomplete`.

```python
deck = noise.planted_phase_deck(2e-12, f0, 3.3, nt, stop)
noise.run_deck(deck, work, "planted")
t, (clk,) = noise.parse_wrdata(work / "pn.txt")
row = noise.phase_row(t, clk, deck, 1.65)
print(len(t), row["noise_enabled"], row["s_phi"], row["l_dbc_hz"], row["status"])
```

Run the tone bandwidth, planted PSD, harmonic and short-trace controls with `PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.PhaseNoiseControls`. Run the ngspice controls with `PYTHONPATH=sim:sim/tests OSC_REQUIRE_NGSPICE=1 python3 -m unittest test_benches.NoiseControlBenches`. The automated enabled 1 MHz check uses 64 ms to reduce sampling variance. The full-length 24 MHz planted run, active-device transient calibration and DUT qualification remain pending under #6.
