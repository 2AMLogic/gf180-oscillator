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

## 8. Full-length 24 MHz planted-phase control — 2026-12-21

This closes the "full-length 24 MHz planted run" item left by section 7. It supersedes nothing above. ngspice-47 (build dated 2026-12-07 11:16:27 UTC), single unit, local, seed 20261221, `planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, t_end)`; the transient noise is enabled, so `phase_row` can establish the row.

| Record | Samples / step | Carrier (Hz) | Spectra / ENBW (Hz) | Sφ at +10 kHz (rad²/Hz) | L (dBc/Hz) | PHASE-NOISE |
|---|---|---|---:|---:|---:|---|
| 34 ms | 13,056,001 / 2.60417 ns | 23,999,999.9876 | 22 / 993.38 | 2.96663 × 10⁻¹² | −118.28766 | fail |
| 64 ms | 24,576,001 / 2.60417 ns | 23,999,999.9944 | 42 / 993.38 | 2.79583 × 10⁻¹² | −118.54519 | fail |

Both records pass the uniform-grid and sampling guards and the row check rejects them, as required. They read 1.5 to 1.7 dB above the planted −120 dBc/Hz, at the edge of the ±1.5 dB criterion; the standard error of a 22-spectrum estimate is 0.8 dB, of 42 spectra 0.5 dB, and the earlier 1 MHz simulator runs read −119.7 to −120.8 dBc/Hz (sections 6–7). The estimator is not the cause: the same hermetic control at 24 MHz (64 ms, 16 samples per cycle, 42 spectra, `test_noise._phased_clock`) reads **−119.74526 dBc/Hz** (Sφ = 2.12082 × 10⁻¹² rad²/Hz). The offset is therefore in the simulator record (TRNOISE at `NT` = 4 ns, or the behavioural source) and is unresolved; a simulator control on the 24 MHz carrier carries this +1.5 dB uncertainty.

The exported time grid of the 34 ms record drifts from the ideal line by 4.2 ps in steps of 4.2 ps (1.2 × 10⁻¹⁰ relative) with 0.3 ps RMS per-sample jitter, which the section 6 uniform-grid check rejected at 1.7 × 10⁻³ of a step. `uniform_step` now accepts every sample within 1e-3 of a step, or 1e-9 of the record length when that is larger, of the line, and `to_grid` resamples the record onto it before demodulation (a phase-noise floor of about −200 dBc/Hz at 24 MHz).

| Run | Simulation (s) | Measurement (s) | Generated deck SHA-256 | Recorded export SHA-256 |
|---|---:|---:|---|---|
| 34 ms | 305 | 74 | `b4bfcd0de7ab018ed99e4f664739eb9dc7bb2ffba52f1af7d5d6489cf57ad4ed` | `a8ae0ff87c85c481bea419927d8ac66dce3744691274ef23b1f38a1ea4b07fbb` |
| 64 ms | 603 | 85 | `6d32b706257bc281ca58ac28284328a0afe9e15ea7f5527f717e669a5a190c77` | `6be45d7636703ac0eae341a9239bb4ffc1f081f43ce9db870a89ef87a4645a67` |

The 34 ms run was executed before `uniform_step` was relaxed and measured afterwards from the retained export; its deck is byte-identical to `planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 34e-3)`. Reproduce either record from the repository root with ngspice-47 on `PATH` (about 5 min of simulation per 34 ms on a loaded host, then about 15 s of parsing and 60–70 s of demodulation per 10⁶ samples):

```sh
PYTHONPATH=sim python3 - <<'PYCODE'
from pathlib import Path
from harness import noise

for name, stop in (("34ms", 34e-3), ("64ms", 64e-3)):
    deck = noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, stop)
    work = Path("sim/noise-qualification/_build/planted24") / name
    noise.run_deck(deck, work, "planted")
    t, (clk,) = noise.parse_wrdata(work / "pn.txt")
    row = noise.phase_row(t, clk, deck, 1.65)
    print(len(t), noise.uniform_step(t), row["spectra"], row["enbw_hz"], row["s_phi"], row["l_dbc_hz"], row["status"])
PYCODE
```

## 9. Engine behaviours found by the DUT noise decks — 2026-12-21

All observed on this ngspice-47 build with the pinned GF180 models. Each is enforced or measured by `sim/harness/noise.py` and has a hermetic regression in `test_noise.py`.

**Breakpoint coincidence aborts the transient.** With transient noise enabled, a `TRNOISE` interval boundary that meets a piecewise-linear breakpoint stops the run: the candidate deck with `NT` = 1 ns (or 0.5, 2, 5 ns) fails at the EN ramp end (10 ns) with `Timestep too small ... trouble with node "ven#branch"`, and with `NT` = 0.2 ns at the seed release (1 ns). `NT` = 0.7, 1.5, 0.3 or 4 ns, an EN source without the ramp, or `set notrnoise` run to completion. This is the "timestep too small at t = 100 ns" note of section 6. `check_noise_interval` refuses any deck whose interval divides a breakpoint (the generated decks use 8.0000005 ms, not 8 ms).

**Export grid.** The nominal settling deck exported at `TSTEP = T/40` with `tmax = T/40`. With `tmax = T/20`, the deterministic settling deck exported 777,627 rows at 2.08 ns instead of 1.44 million at 1.04 ns and its `meas` windows failed. The DUT decks now require `tmax <= TSTEP` (`check_export_grid`) to guard against missing export rows. Short nominal ngspice-47 checks confirmed the expected spacing and window indices with `tmax = TSTEP` for the deterministic and noise-enabled settling decks (`T/40`) and the expected sample count and spacing for the noise deck (`T/100`). The noise deck uses `linearize` before exporting CLK_OUT because `interp` can include the final transient time even when it falls between grid points. The exported times also drift from the ideal line (section 8).

**Aliasing.** A source is flat only to `1/(2 NT)`. Exported below twice that bandwidth, its out-of-band noise folds into the record: a white source of 4 × 10⁻²¹ A²/Hz (`NA` = 1 µA, `NT` = 2 ns, 250 MHz) exported at 50 MS/s reads 3.9 × 10⁻²⁰ A²/Hz, ten times its PSD, for a current and a voltage source alike; into 1 kΩ the reading is 3.9 × 10⁻¹⁴ V²/Hz. The device-source deck therefore senses through a 1 MHz single pole (`sense_response` divides its in-band power response back out). The DUT noise deck exports CLK_OUT and its 200 MHz filtered trace at 2.4 GS/s.

**The 1/f generator.** `TRNOISE(0 NT NALPHA NAMP)` with `NAMP` = 1 µA·Hz^½ at 100 kHz reads 5.4–9.3 × 10⁻¹⁸ A²/Hz for `NALPHA` of 0.95 and 1, at every `NT` from 2 ns to 200 ns, with a decade slope of 10–14 between 100 kHz and 1 MHz. Above 1 MHz it flattens into a white floor that grows as `NT` shrinks: at 10 MHz, 2.9 × 10⁻²⁰ (`NT` 40 ns, cutoff-limited), 8.4 × 10⁻²⁰ (10 ns) and 1.2 × 10⁻¹⁹ (2 ns) A²/Hz; the spectrum ends at `1/(2 NT)`. `NALPHA` = 0.95 and 0.9 give slopes of −0.93 and −0.90 per decade at about half and a third of the `NALPHA` = 1 level; `NALPHA` = 2 gives no output (10⁻⁴⁴ of the level). The level also varies between realizations: the same 10 ms probe (`NALPHA` 0.95, `NT` 40 ns) measured `k` = 0.458 and 0.245. The generator level is therefore measured by `flicker_gain` for each calibration; the total is compared with a ±3 dB tolerance, because a 6 ms record of the simulator test read +3.0 dB at 100 kHz (12 segments) while the 10 ms records of section 10 read −1.4 to +1.1 dB.

**Every TRNOISE sample boundary damps a high-Q ring (restart damping).** This is the finding that blocks the DUT noise rows. The growth rate of the candidate's motional current in the first 50 µs after enable (nominal N, `tt`, 25 °C, 3.30 V, RMS of `i(Lm)` over 10 µs windows, trap rule, `tmax = T/40`):

| Deck | Growth rate (s⁻¹) | Damping relative to the deterministic run (s⁻¹) |
|---|---:|---:|
| Deterministic | +5532 | — |
| Motional-resistor noise, `NT` = 4 ns | −25454 | −30986 |
| Motional-resistor noise, `NT` = 40 ns | +2437 | −3095 |
| Motional-resistor noise, `NT` = 400 ns | +5221 | −311 |
| Deterministic deck plus an unrelated `TRNOISE` RC (`NT` = 4 ns) | −25567 | −31099 |
| Motional-resistor noise, `NT` = 4 ns, `tmax = T/80` | −1709 | −7241 |
| Motional-resistor noise, `NT` = 4 ns, `tmax = T/160` | +3591 | −1941 |

The damping is proportional to `1/NT` and to the square of `tmax`: each interval boundary costs the ring a fixed fraction δ = 1.24 × 10⁻⁴ of its amplitude at `tmax = T/40`, which is (ω₀ h)²/2 for one restart step h = tmax/10 ≈ 104 ps of the 24 MHz ring. It is global: an unrelated source damps the crystal identically. For this candidate the numerical decay δ/NT exceeds the physical growth rate for `NT` below 22 ns, so the noise-enabled transient cannot start, and for any `NT` it biases the amplitude dynamics like a series resistance 2 L_m δ/NT (80 Ω at 40 ns, 8 Ω at 400 ns against a negative resistance of 170 Ω).

Consequence for the flow: an enabled transient of this candidate needs `NT` of at least about 2 µs for the growth-rate bias to stay below 1 % at `T/40`, which limits every injected noise source to a bandwidth of 250 kHz. That covers the motional resistor, whose noise the 246 Hz-wide resonance selects, but it cannot carry the wideband thermal and flicker noise of the active devices (a 200 MHz measurement bandwidth), and no deck with a small-`NT` source anywhere in it can oscillate. Active-device noise in the transient remains **unsupported on this engine**; the qualification of the DUT rows is incomplete for that reason and not only for the pending bias-dependent source of section 10.

## 10. GF180 device noise: transient sources calibrated against the AC analysis — 2026-12-21

This supersedes the "Active-device noise in the transient: not yet designed" row of section 3 as far as a fixed bias goes. `calibrate_device_noise` runs the AC `.noise` of one device at one bias (`device_noise_deck`), takes the thermal component `onoise.m1.id` (flat from 100 Hz to 10 MHz) and fits `onoise.m1.1overf` to `a f^-alpha`, measures the 1/f generator level, and injects two `TRNOISE` current sources across drain and source of the noiseless device in a transient: white `TRNOISE(NA 2e-9 0 0)` with `NA = sqrt(S_th / (2 NT))` and `TRNOISE(0 4e-08 alpha NAMP)`. The sensed supply current passes a 1 MHz low-pass and the reading is corrected for it. ngspice-47, `typical` section, 25 °C, W/L = 80/0.5 µm, 10 ms records at 50 MS/s, seed 20261221, single unit, local.

| | `nfet_03v3` | `pfet_03v3` |
|---|---:|---:|
| Bias VGS / VDS (V) | 1.0 / 1.5 | −1.0 / −1.5 |
| `gm` (S), `id` (A) | 6.4260 × 10⁻³, 1.1368 × 10⁻³ | 1.3173 × 10⁻³, 1.6376 × 10⁻⁴ |
| AC thermal PSD (A²/Hz) | 8.2206 × 10⁻²³ | 1.6204 × 10⁻²³ |
| AC flicker fit `a` (A²·Hz^(α−1)), α | 4.58698 × 10⁻¹⁶, 0.9500 | 1.27119 × 10⁻¹⁷, 1.1200 |
| Generator level `k` (probe at 100 kHz) | 0.24525 | 3.40193 |
| `NA` (A), `NAMP` (A) | 1.43358 × 10⁻⁷, 4.32474 × 10⁻⁸ | 6.36470 × 10⁻⁸, 1.93305 × 10⁻⁹ |
| White source alone against AC thermal, 100 kHz / 1 MHz (dB) | +0.10 / −0.19 | −0.38 / +0.34 |
| White source alone against AC thermal, 10 MHz (dB, aliasing diagnostic) | +0.63 | +0.51 |
| Both sources against AC total, 10 kHz / 100 kHz / 1 MHz (dB) | — / −1.37 / +1.04 | — / +1.08 / +0.53 |
| Both sources against AC total, 10 MHz (dB, flicker tail cut off) | −1.64 | +0.62 |
| Result (`thermal_db` ≤ 1 dB through 1 MHz, `flicker_db` ≤ 3 dB through 5 MHz) | 0.19 / 1.37, **ok** | 0.38 / 1.08, **ok** |

At 50 MS/s with the 1 MHz sense pole and 2 ns white-noise interval, the estimated folded power relative to the filtered in-band power is 0.11% at 100 kHz, 0.21% at 1 MHz and 11.9% at 10 MHz (+0.49 dB). The filter correction removes the in-band attenuation and leaves the folded power. The review's white-source-only control through the same sense path measured +0.66 dB at 10 MHz over 2,000 segments. The 10 MHz white reading is retained in `thermal_check` as a diagnostic. The table's `thermal_db` values are recalculated from the archived 100 kHz and 1 MHz readings.

The 10 kHz reading needs ten 5 ms segments (at least 50 ms), so it is absent from these 10 ms records. The fit exponent of the PMOS (1.12) is the slope of the model's flicker component over 100 Hz to 10 MHz at this bias; the generator was driven with it and agrees. The PMOS flicker at this bias is only three times its thermal noise, so its flicker check is weaker.

Deck and export fingerprints (SHA-256, first 16 digits): NMOS AC `386ca2f9b2b3fcdd`, generator probe `1f97d6ae1ea0772f`, white-only transient `cbadbb316e311542` (export `5825eab7cabc9e53`), both sources `74201e8fc79c1870` (export `58fb52b78055b193`); PMOS AC `63cce7983c3e63b6`, probe `eaf0b3bcddf91d96`, white-only `1a65a43dfc85caa8` (export `92171e9aa581f2ab`), both sources `cda4b853012b619e` (export `8c51c51e2a799219`). Each calibration took about 6 min on the loaded host. Reproduce from the repository root with `PDK_ROOT` set to the pinned install:

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
import json
from pathlib import Path
from harness import noise

for model, vgs, vds in (("nfet_03v3", 1.0, 1.5), ("pfet_03v3", -1.0, -1.5)):
    result = noise.calibrate_device_noise(model, 80e-6, 0.5e-6, vgs, vds, 25.0, Path("sim/noise-qualification/_build/devcal"))
    print(model, result["thermal_db"], result["flicker_db"], result["flicker_cutoff_db"], result["ok"])
    print(json.dumps({f: round(c["db"], 2) for f, c in result["total_check"].items()}))
PYCODE
```

`PYTHONPATH=sim:sim/tests OSC_REQUIRE_NGSPICE=1 PDK_ROOT=... python3 -m unittest test_benches.DeviceNoiseBenches` runs the generator level and a 6 ms NMOS calibration (100 kHz and 1 MHz). What this calibration does **not** cover: a bias-dependent source (the devices of the candidate switch through cutoff, subthreshold and triode; the period-averaged or instantaneous bias mapping is not built), the geometries other than 80/0.5 µm, the `fnoicor` switch, non-typical sections and temperatures, and — because of the restart damping of section 9 — the injection of these sources into the candidate's transient.

## 11. Candidate settling at nominal N — 2026-12-21

**Deterministic, 12 ms enabled: settled.** `dut_settling_deck(dut.NOMINAL, FIXTURES["N"], load_dut(), 12e-3, 12.12e-3, settling_windows(12e-3, 1e-3, N))` without `nt`: the feasibility transient of #3 (`tmax = T/40`, 40 samples per cycle, trap, 0.5 nA seed, 10 ns EN ramp, buffered CLK_OUT into 50 fF) with the enabled interval extended from 2.4 ms to 12 ms. Candidate `design/netlist/pierce_osc_v1.spice` at `e2578a7` (unchanged since PR #11; sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`), ngspice-47, 27 min, single unit, local. Deck SHA-256 `87f6b9c81d2e4d92d30f855559b1e11fef282646005d15dc34b584396a5c33c7` and `ss.txt` SHA-256 `60900e766e43cd19574c6bd164eebfce4c62de6984957758a20a2e792d6f7c15`. The deck is the generator's first form: its `meas` windows named `v(xin,xout)` directly and failed, since corrected to a `let` vector, so the window trajectory is not part of this evidence; the transient card and the `ss.txt` export are those of the current generator. `dut.stability` on the last 512 motional cycles:

| Quantity | Window 1 | Window 2 | Change | Limit |
|---|---:|---:|---:|---:|
| Mean swing Vpp (V) | 4.624164 | 4.624163 | −2.08 × 10⁻⁷ | 1 × 10⁻³ |
| Mean motional RMS current (A) | 2.728344 × 10⁻³ | 2.728344 × 10⁻³ | +3.10 × 10⁻⁸ | 1 × 10⁻³ |
| Mean clock period (s) | 4.17521161 × 10⁻⁸ | 4.17521174 × 10⁻⁸ | +0.031 ppm | 1 ppm |

The archived 2.4 ms record (`20261220-233207-0fb008f`) reported `NO (256/256, 1.57, 1.57, -28.2)` at the same point. The candidate therefore reaches the adjacent-window stability of the draft at nominal N between 2.4 ms and 11.99 ms. The settling time itself was not measured (the trajectory windows of this run failed); from the 1.57 % per 10.7 µs of the archived record and the saturated swing a tanh model puts the 0.1 % band at about 4 ms. Observations over the last window, for #12: CLK_OUT 23.9508 MHz (−2050 ppm, the `T/40` trap-rule bias of the archived record), duty and levels not extracted, feed current 401 µA, drive level `R_m I_m,rms²` = 149 µW against the 100 µW row.

**Noise-enabled, 8 ms enabled at `NT` = 4 ns: no oscillation.** The same deck with the motional-resistor source (`nt = 4e-9`, `tmax = T/20`, `jit_cycles = 10050`, 877 s, deck SHA-256 `765898e06fc6512302cc2775ea8a855ab5480f167ad096c8548f63aa1c1232bb`, `ss.txt` `88526b354d1d1e9bb5fad304cb2f234cb2059eefaacc9effdc7790ea728b4ce8`, `jit.txt` `a360c43c7a004c2285b8ed804f32a6daf60105709f558cb9ade9dfd3c61c1298`) kept the crystal at the thermal floor: every 256-cycle window from 1 ms to 8 ms read a swing of 3.3 × 10⁻⁸ to 8.7 × 10⁻⁸ V, CLK_OUT stayed at 3.3 V, and the 10,050-cycle jitter record is noise. Section 9 explains it: the restart damping of the 4 ns source (−31,000 s⁻¹) exceeds the growth rate. The T/40 repeats (1.5 ms, with and without the measurement filter) and the 60 µs ring records agree. The jitter row of that run is not evidence of the candidate.

**What remains for the DUT rows.** A noise-enabled transient of the candidate on this engine can carry only the motional-resistor noise at `NT` of about 2 µs or more (250 kHz of noise bandwidth, 1 % growth-rate bias at `T/40`, or less at a finer `tmax`), and cannot carry the wideband active-device noise. A PHASE-NOISE run with that single source (45 ms at about 70 s/ms, then the 30.2 ms record) and its `NT`/`tmax` pair are feasible but would be a motional-noise-only result; the PERIOD-JITTER row, which the draft measures through a 200 MHz filter, needs the wideband buffer noise. Both DUT rows stay `incomplete`; the convergence pair is unrun.

## 12. What remains unmeasured (supersedes section 5)

The DUT PHASE-NOISE and PERIOD-JITTER rows and their timestep/bandwidth convergence pair; the bias-dependent active-device source and its injection (blocked by the restart damping of section 9); the settling time and the clock duty/level rows of the settled candidate; the +1.5 dB offset of the 24 MHz simulator phase control; all non-nominal P, M and G conditions (#8); `fnoicor`, non-typical sections, other geometries and temperatures of the device calibration; resistor (bias and feedback) thermal noise in the transient. The batch fleet refused the `klt sim` submission from this host (`batch-fleet-provision.sh launch failed: cannot tell whether ... is cancelled: its status.json could not be read (S3 error or access denial)`), so every run of sections 8–11 is a single local unit.

## 13. Held behavioural noise source: no restart damping — 2026-12-21

The disconnected RC experiment extends sections 9 and 11. A held source can run at nanosecond intervals without the restart damping seen with `TRNOISE`. The connected-source experiments measure the oscillator response, hold roll-off and stream dependence separately. The DUT PHASE-NOISE and PERIOD-JITTER rows and the bias-dependent active-device source remain incomplete. The ring, Johnson and settling measurements below use ngspice-47 (build dated 2026-12-07), the pinned GF180 models and candidate `pierce_osc_v1.spice` on single local units.

### The source (`source="held"`, `held_noise_expression`)

The held B-source evaluates `NA * sqrt(3) * (sum of four u_j - 2)`, with `u_j = frac(sin(n c_j) m_j)` and `n = floor(time / NT)`. Each of four streams has its own constants. The first 200,000 samples per stream gave variance 0.996–1.003, autocorrelation of magnitude ≤ 0.007 at the tested lags through 3000, and cross-correlation ≤ 0.002. Stream 0 has a much stronger correlation at lag 939,665 (3.759 ms at 4 ns). Pearson’s r over 60,000 pairs was 0.2477 starting at index 0 and 0.2472 starting at index 1,000,000. The full-length +10 kHz check below measures the consequence for the planted control.

`trnoise_na` sets the nominal low-frequency one-sided density to `2 NA² NT` for independent unit-variance samples. The continuous-time zero-order hold multiplies the sample-sequence spectrum by `[sin(π f NT)/(π f NT)]²`. The table gives this factor in dB relative to DC, before the measurement filter. The 6 MHz phase-control filter and 200 MHz jitter filter have their own responses. These gains supersede section 9’s flat-band approximation.

| Hold interval | At +10 kHz (phase injection) | At 24 MHz (crystal) | At 200 MHz (jitter filter corner) |
|---|---:|---:|---:|
| 4 ns | < 0.000001 dB loss | −0.132 dB | −12.62 dB |
| 2.5 ns | < 0.000001 dB loss | −0.051 dB | −3.92 dB |
| 1.25 ns | < 0.000001 dB loss | −0.013 dB | −0.91 dB |

At 200 MHz halving the interval from 2.5 to 1.25 ns raises the hold power factor from 0.4053 to 0.8106. A wideband DUT measurement still needs a calibrated injected spectrum and a timestep/bandwidth convergence pair. The solver steps across held sample boundaries without a scheduled breakpoint. The sequence repeats on this simulator build and ignores both `setseed` and the `notrnoise` switch.

The 34 ms `TRNOISE` control exported a source variance of 0.695 `NA²`. Linear interpolation of independent samples predicts 2/3. At 100 MHz with `NT = 4 ns`, the measured factor was 0.35. A first-order hold predicts 0.328 at that frequency and a zero-order hold predicts 0.573. At 24 MHz and 40 ns the zero-order hold alone is 27.6 dB down, close to its first null at 25 MHz. An interval of exactly 2 µs puts a null at 24 MHz. Section 11’s narrow-band setting would therefore strongly attenuate the injected crystal noise.

The motional 4 ns `TRNOISE` ring below read −26,232 and −24,986 s⁻¹ in two runs of the same deck and seed. Sections 3 and 8 also report run-to-run differences.

### Growth of the seeded ring

`ring_growth`: `dut_settling_deck` with EN held to 60.0025 µs, `meas tran ... RMS i(lm)` over windows of 240 nominal periods ending every 10 µs from 20 to 60 µs, slope of the natural logarithm of the window RMS current against the window end, `tmax = T/40` unless stated. *Unconnected RC*: the source drives an RC that touches nothing else (the section 9 control), so a difference from the deterministic deck is numerical. *Motional*: the source in series with `Rm` at `4 k T R_m` (RMS 8.1 µV at 2.5 ns, 6.4 µV at 4 ns). Each run took 4 to 15 s.

| Deck | Growth rate (s⁻¹) | Difference from deterministic (s⁻¹, %) |
|---|---:|---:|
| Deterministic | +5443.09 | — |
| `TRNOISE`, unconnected RC, `NT` = 4 ns | −25 676.2 | −31 119.3, −572 |
| Held, unconnected RC, `NT` = 4 ns, 2.5 ns, 2 ns and 40 ns (streams 0 and 1) | +5443.09 each | 0.0, 0.00 |
| `TRNOISE`, motional, `NT` = 4 ns | −26 231.8 | −31 674.9, −582 |
| Held, motional, `NT` = 4 ns | +5760.2 | +317.1, +5.82 |
| Held, motional, `NT` = 2.5 ns, streams 0 / 1 / 2 / 3 | +5675.0 / +5616.5 / +5310.6 / +5515.7 | +231.9 / +173.4 / −132.4 / +72.6 (+4.26 / +3.19 / −2.43 / +1.33) |
| `TRNOISE`, unconnected RC, `NT` = 40 ns | +2340.1 | −3103.0, −57.0 |
| Held, unconnected RC, `NT` = 40 ns | +5443.09 | 0.0, 0.00 |
| `TRNOISE`, motional, `NT` = 40 ns | +2338.7 | −3104.4, −57.0 |
| Held, motional, `NT` = 40 ns | +5439.1 | −4.0, −0.07 |

| Deck | `tmax = T/80` (s⁻¹) | `tmax = T/100` (s⁻¹) |
|---|---:|---:|
| Deterministic | +5472.09 | +5464.72 |
| Held, unconnected RC, `NT` = 2.5 ns | +5472.09 (0.0) | +5464.72 (0.0) |
| `TRNOISE`, unconnected RC, `NT` = 4 ns | −2294.8 (−7766.9) | +495.7 (−4969.1) |
| Held, motional, `NT` = 2.5 ns, stream 0 | — | +5253.3 (−211.4, −3.87 %) |

For each disconnected held-source case tabulated above, all five window RMS currents and the fitted growth rate match the corresponding deterministic deck to printed precision. This bounds restart damping for those intervals and maximum steps. The disconnected `TRNOISE` source damps the ring by `1.245e-4 / NT` per second at `T/40`, a quarter of that at `T/80` and 0.16 of it at `T/100`. Connecting the held source to the crystal changes the window RMS currents by up to 2.1% and fitted growth by −2.4% to +5.8% across the five 2.5 and 4 ns cases at `T/40`. The 40 ns case changes growth by −0.07%, consistent with the hold attenuation near the carrier.

| Ring deck | SHA-256 (first 16) |
|---|---|
| Deterministic, `T/40` | `ae94869e0d1d554b` |
| `TRNOISE` unconnected RC, 4 ns / 40 ns | `aa92ac703a45095b` / `03e005e16c764549` |
| Held unconnected RC, 4 ns / 2.5 ns / 40 ns | `f7fe94db114c7db0` / `b803c45700761df8` / `cf7ec5165d76cfe1` |
| `TRNOISE` motional, 4 ns / 40 ns | `78a067b1fa0b1d0d` / `911ad96dd989bee9` |
| Held motional, 4 ns | `b5618175a8f9d6be` |
| Held motional, 2.5 ns, streams 0 / 1 / 2 / 3 | `3295d308697e4429` / `6c16ad601b6df627` / `c14670a86ff6e409` / `b9b608fe072c2f12` |
| `T/80`: deterministic / held unconnected RC / `TRNOISE` unconnected RC | `7859dc96d2b42741` / `c18e18c5ec0b0c9d` / `90fa06fc7922300d` |
| `T/100`: deterministic / held unconnected RC / `TRNOISE` unconnected RC / held motional | `f9f709774d461f71` / `dac8b1e22faba9ea` / `ff89e79403d42506` / `527bb37a97851bfb` |

### Calibration of the source

**Johnson `kT / C`** (the section 3 deck with `source="held"`: 1 MΩ, 1 pF, 25 °C, `NT` = `tmax` = 0.5 ns, now 2 ms, seed line 20261221, 7.98 × 10⁶ samples after the first 5 RC time constants, `linearize` export at 0.25 ns; 53 to 79 s per run).

| Source | Capacitor variance / `kT / C` (standard error) | Source PSD at 1 MHz / `4 kTR` | at 100 MHz / `4 kTR` |
|---|---:|---:|---:|
| Held, stream 0 | 0.9235 (0.025) | 1.137 | 1.018 |
| Held, stream 1 | 0.9320 (0.044) | 0.938 | 0.996 |
| Held, stream 2 | 0.9744 (0.027) | 1.022 | 1.046 |
| Held, stream 3 | 1.0275 (0.026) | 0.836 | 1.409 |
| `TRNOISE`, this session | 0.9959 (0.038) | 0.969 | 0.985 |
| `TRNOISE`, section 3 (400 µs) | 0.978 | 1.074 | 0.856 |

The four held realizations average 0.964 ± 0.024 of `kT / C` and 0.98 of the 1 MHz PSD: the held source delivers the thermal charge of its PSD. The 100 MHz reading of stream 3 and the 400 µs section 3 setting of the held source (0.9465, 1.212, 1.075) are retained as exported; the 100 MHz bin of the exported source voltage is the solver-interpolated waveform and is a diagnostic, as the 10 MHz device reading of section 10 is.

**Injected phase modulation of the planted control** (34 ms at 24 MHz, `planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 34e-3, extra_vectors=("v(nk)", "v(np4)"))`, the section 8 deck with the noise source and the phase-modulation node exported beside the clock; 13 056 001 samples at 2.60417 ns, 22 spectra, ENBW 993.38 Hz). The four-pole filter at 6 MHz bounds the planted phase variance at `2e-12 × 6 MHz × 15π/96` = 5.8889 × 10⁻⁶ rad² after the zero-order roll-off, used here as a broadband variance reference. A broadband variance alone cannot calibrate a single offset.

| Source | `var(v(np4))` (rad²) | / planted | `v(np4)` PSD at 5 / 10 / 20 / 50 / 100 kHz (10⁻¹² rad²/Hz) | Carrier (Hz) | Demodulated `S_phi` (rad²/Hz) | `L` (dBc/Hz) | PHASE-NOISE |
|---|---:|---:|---|---:|---:|---:|---|
| `TRNOISE`, third realization | 6.10393 × 10⁻⁶ | 1.037 | 1.96 / 2.38 / 2.01 / 1.82 / 2.17 | 24 000 000.0023 | 2.10199 × 10⁻¹² | −119.78399 | fail |
| Held, stream 0 | 5.88491 × 10⁻⁶ | 0.9993 | 1.12 / 1.70 / 2.03 / 1.69 / 2.01 | 24 000 000.2607 | 1.92471 × 10⁻¹² | −120.16664 | fail |

The three `TRNOISE` estimates share a 24 MHz carrier, the planted phase PSD, 4 ns interval and seed. Section 8’s clock-only 34 ms deck (`b4bfcd0d`) gave −118.29 dBc/Hz over 22 segments. Its 64 ms deck (`6d32b706`) gave −118.55 over 42. The third deck (`5cbb3972`) ran for 34 ms and exported two additional vectors. It gave −119.78 over 22 segments, with a phase variance 1.037 times the plant. The sample SD of these three readings is 0.80 dB. Different record lengths give different estimator uncertainties, and three readings cannot separate source-level variation from finite-record scatter. All three exceed the −130 dBc/Hz limit.

**Held source at +10 kHz across the planted record lengths.** The source-only calculation samples `held_sample` at its native 4 ns interval. It skips the first 220 µs and uses linearly detrended, non-overlapping 1.51 ms Hann segments (993.38 Hz ENBW), evaluating a single Fourier coefficient at exactly 10 kHz. The values below are errors in dB relative to `2 NA² NT`. The 34 ms estimate uses the first 22 segments of the same sequence whose first 42 give the 64 ms estimate. Reproduce with `PYTHONPATH=sim python3 sim/noise-qualification/held_phase_check.py`.

| Duration | Stream 0 | Stream 1 | Stream 2 | Stream 3 | Sample SD across streams |
|---|---:|---:|---:|---:|---:|
| 34 ms | −0.19 | −2.80 | −3.26 | −1.33 | 1.41 dB |
| 64 ms | +0.02 | −2.65 | −2.90 | −1.96 | 1.32 dB |

An end-to-end 34 ms ngspice-47 run with stream 2 measured a 24,000,000.246 Hz carrier and `S_phi = 9.75572 × 10⁻¹³ rad²/Hz` at +10 kHz (22 segments, 993.38 Hz ENBW). The clock read **−123.11771 dBc/Hz**, 3.12 dB below the plant and within 0.15 dB of the source-only prediction. It exceeded the −130 dBc/Hz row limit. Reproduce with `planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 34e-3, source="held", stream=2)`, export `v(out)`, and call `phase_row(t, clk, deck, 1.65)`.

Stream 0’s 34 ms source estimate agrees with its −120.17 dBc/Hz clock reading to 0.02 dB. Streams 1 and 2 exceed the ±1.5 dB calibration tolerance at both lengths, and stream 3 exceeds it at 64 ms. Extending the record leaves an across-stream spread above 1.3 dB. The 0.93 and 0.67 dB standard errors predicted for independent spectra cannot serve as calibration tolerances for this sequence. These four deterministic streams give an empirical range for the tested settings. They do not establish a confidence interval or a universal correction. The held stream remains usable for the integration diagnostic, but its phase-noise calibration across streams remains incomplete.

| Run | Simulation (s) | Generated deck SHA-256 | Recorded export SHA-256 |
|---|---:|---|---|
| `TRNOISE`, 34 ms, third realization | 279 | `5cbb3972539774f5131a45f76d0e1a1b85d32de19d56674d70481836966f83f6` | `1bbda74aec0334568f3fdce1d2283edd96dfa91690dc437edeebece5f2823a8a` |
| Held, stream 0, 34 ms | 298 | `94b0c39f0a695780da4b3c1c0cb615c1d062bd5c63b6572674678110f313c282` | `a953a8a54a7fbf4ff2e31581903233d2d49a42d75d35ddf377ba516cd04aa87b` |
| Held, stream 2, 34 ms, clock only | — | `14c6e3f1c8357c9efe95b882bfa00c82f6bb103f0b44e52d9986d819d3f70468` | `164be6553c58ed8c72ea5ba228611f344db346eb6ff65e84e0f54133f71ca184` |
| Johnson 2 ms, held streams 0 / 1 / 2 / 3 | 53 / — / — / — | `ae58f80fca7aa585` / `40b8b762e80d206a` / `935387f10583bdb8` / `dc32caed0b2c40b2` | `21968a18a69ca5fa` / `a0f9d6915bd83752` / `26d9b0e34c8c0928` / `788382ce620ab4ce` |
| Johnson 2 ms, `TRNOISE` | 79 | `0a8605d0218f2ded` | `26c15b215c9c1182` |

### Settling with 2.5 ns motional noise and the 200 MHz measurement filter

Three `dut_settling_deck(dut.NOMINAL, FIXTURES["N"], load_dut(), t_en_fall, t_en_fall + 0.12e-3, settling_windows(t_en_fall, 1e-3, N), ...)` runs at `tmax = T/40`: the deterministic deck of section 11 (12 ms, `jit_cycles` of 0; it is bit-identical to the section 11 record: `ss.txt` SHA-256 `60900e766e43cd19574c6bd164eebfce4c62de6984957758a20a2e792d6f7c15`, 1216 s); the deterministic deck with the 200 MHz measurement filter and the jitter export that the period-jitter row needs (6 ms, `jit_cycles=10050`, 670 s); and that deck with the motional noise as a held source at `NT` = 2.5 ns (12 ms, `nt=2.5e-9`, `source="held"`, `jit_cycles=10050`, 1584 s). `dut.stability` over the last 512 motional cycles:

| Quantity | Deterministic, no filter (12 ms) | Deterministic with the filter (6 ms) | Held motional noise with the filter (12 ms) | Limit |
|---|---|---|---|---|
| Mean swing Vpp (V), window 1 / window 2 | 4.624164 / 4.624163 | 4.623547 / 4.623615 | 4.623451 / 4.623522 | 1 × 10⁻³ |
| Mean motional RMS current (A) | 2.728344 × 10⁻³ / 2.728344 × 10⁻³ | 2.726287 × 10⁻³ / 2.726380 × 10⁻³ | 2.726222 × 10⁻³ / 2.726254 × 10⁻³ | 1 × 10⁻³ |
| Mean motional period (s) | 4.17521161 × 10⁻⁸ / 4.17521174 × 10⁻⁸ | 4.17442277 × 10⁻⁸ / 4.17435839 × 10⁻⁸ | 4.17449654 × 10⁻⁸ / 4.17430518 × 10⁻⁸ | 1 ppm |
| Adjacent-window change, swing / current / period | 2 × 10⁻⁷ / 3 × 10⁻⁸ / 0.03 ppm | 1.5 × 10⁻⁵ / 3.4 × 10⁻⁵ / −15.4 ppm | 1.5 × 10⁻⁵ / 1.2 × 10⁻⁵ / −45.8 ppm | 10⁻³ / 10⁻³ / 1 ppm |
| `dut.stability` | settled | **not settled** (period) | **not settled** (period) |

All three oscillate and settle in amplitude between 5 and 6 ms. Comparing the two runs with the filter, swing, motional current and period agree to 2.1 × 10⁻⁵, 2.4 × 10⁻⁵ and 18 ppm, inside or near the change that deck shows between its own adjacent windows (1.5 × 10⁻⁵, 3.4 × 10⁻⁵, 15 ppm). The filtered runs meet the amplitude and current criteria, but both exceed the adjacent-window period limit of 1 ppm. Adding the 200 MHz filter also changes the deterministic trajectory. With the filter in the deck (its 0.8 ns pole is comparable to the maximum step, and the solver's step sequence is then controlled by truncation error around the clock edges instead of by `tmax`), the deterministic swing is 0.013 % lower, the motional current 0.075 % lower and the period 189 to 204 ppm lower than without it, and the adjacent-window period criterion of the draft fails for the deterministic deck itself (15 ppm, and 46 ppm with noise), where the filterless deck meets it at 0.03 ppm. The per-cycle motional period scatter of the fine record is 0.4 ps RMS without the filter, 1.0 ps with the noise; the latter is the physical figure for `4 k T R_m` in the ring (phase diffusion `D = (w0 / I)^2 × 2 k T R_m / R_m^2` = 0.32 rad²/s at the 3.85 mA amplitude, 1.1 ps per cycle), so the physical adjacent-window change of the period would be about 1.6 ppm — itself above the 1 ppm criterion, which therefore belongs to the deterministic deck.

Over 10,000 adjacent periods, the deterministic filtered deck gave 409.0 ps RMS on the raw clock and 399.4 ps after filtering. The held motional-only deck gave 431.6 and 419.6 ps respectively. `settling_result` retains the filtered RMS in `jitter.rms_ps` and reports `jitter.status = incomplete`. The filtered runs fail period settling, and the noise-enabled run omits active-device and buffer noise. A disconnected RC also leaves the DUT rows incomplete for either source type.

Consequence for the DUT rows: a period wander of tens of ppm between windows at `T/40` corresponds, read as phase noise, to a density far above the −130 dBc/Hz row, and the draft requires the 200 MHz filter for the period-jitter row, so the DUT PHASE-NOISE row cannot be qualified from a `T/40` deck, and the halved-timestep comparison of the PERIOD-JITTER row is the check that bounds the step-pattern contribution to both. The noise deck runs at `T/100`, where the filter pole is twice the maximum step; its pair is `T/200`. The ring test supports trying 2 to 2.5 ns without restart damping. The source spectrum, device coverage, settling and convergence still require qualification.

| Run | Deck SHA-256 | `ss.txt` SHA-256 | `jit.txt` SHA-256 |
|---|---|---|---|
| Deterministic, no filter, 12 ms | `95e66019192e8fd103b42ae666dd46aa97c7cc8bfa11652f7ac22447c0db6a69` | `60900e766e43cd19574c6bd164eebfce4c62de6984957758a20a2e792d6f7c15` | — |
| Deterministic with the filter, 6 ms | `5745e6d101edeb2524a029adafd88dd9ecaaf8a9823eeb88e2504b4c02956001` | `0c59bc8564850cce654c5e5d9fa8e15845289b2e5131d45ca99b2bcaa687d65e` | `ea2304b31926eb52c53d9bcebded3809ebf6826a09015ab109fda25a1e12fcf5` |
| Held motional noise, 12 ms | `32c930a705723ea2ce282e2989367483f24090c1d3a03704f5c4331494a9ded6` | `4b84803197ce4accbda778ba5c50b6b8affe0e00f1f4010933c38800aec287f0` | `f00961edc3447d709bb388fd7d93f441999ed8029aadd9eae11705a8117be881` |

### Reproduce

From the repository root with ngspice-47 on `PATH` and `PDK_ROOT` at the pinned install. The ring table takes about 2 min, the Johnson table 5 min, each planted run 6 min.

```sh
PYTHONPATH=sim PDK_ROOT=$HOME/.ciel python3 - <<'PYCODE'
from bisect import bisect_left
from pathlib import Path
from statistics import variance
from harness import dut, noise

fixture = dut.FIXTURES["N"]
cases = {
    "det": {}, "tr_dang4": {"nt": 4e-9, "dangling": True},
    "held_dang4": {"nt": 4e-9, "source": "held", "dangling": True},
    "held_dang2p5": {"nt": 2.5e-9, "source": "held", "dangling": True},
    "tr_mot4": {"nt": 4e-9}, "held_mot4": {"nt": 4e-9, "source": "held"},
    "held_dang2p5_t100": {"nt": 2.5e-9, "source": "held", "dangling": True, "tmax_per_cycle": 100},
    "tr_dang4_t100": {"nt": 4e-9, "dangling": True, "tmax_per_cycle": 100},
}
work = Path("sim/noise-qualification/_build/ring")
for name, options in cases.items():
    row = noise.ring_growth(dut.NOMINAL, fixture, dut.load_dut(), work / name, **options)
    print(name, row["rate_per_s"], [p["irms"] for p in row["trajectory"]])

for source in ("held", "trnoise"):
    work = Path("sim/noise-qualification/_build/planted") / source
    deck = noise.planted_phase_deck(2e-12, 24e6, 3.3, 4e-9, 34e-3, source=source,
                                    extra_vectors=("v(nk)", "v(np4)"))
    noise.run_deck(deck, work, "planted")
    t, (clk, nk, np4) = noise.parse_wrdata(work / "pn.txt")
    row = noise.phase_row(t, clk, deck, 1.65)
    print(source, variance(np4), noise.voltage_psd(t, np4, [5e3, 1e4, 2e4, 5e4, 1e5], 579_988),
          row["s_phi"], row["l_dbc_hz"], row["status"])

for stream in range(4):
    work = Path("sim/noise-qualification/_build/johnson") / f"held{stream}"
    deck = noise.johnson_deck(1e6, 1e-12, 0.5e-9, 2e-3, 25.0, source="held", stream=stream)
    noise.run_deck(deck, work, "johnson")
    t, (cap, source) = noise.parse_wrdata(work / "ktc.txt")
    start = bisect_left(t, 5e-6)
    print(stream, variance(cap[start:]) / (noise.K_B * (noise.T_ABS + 25.0) / 1e-12),
          {f: p / noise.thermal_psd(1e6, 25.0) for f, p in
           noise.voltage_psd(t[start:], source[start:], [1e6, 100e6], 16000).items()})
PYCODE
```

`PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.HeldNoiseSource` runs the hermetic checks (expression, sequence statistics, deck text, fingerprints of the `TRNOISE` decks, noise detection, growth-rate arithmetic); with `OSC_REQUIRE_NGSPICE=1`, `test_benches.NoiseControlBenches.test_held_source_charges_the_capacitor_to_kt_over_c` and `test_benches.HeldNoiseRingBench` (about 30 s) run the Johnson control and the ring comparison of this section.

### What remains unmeasured (supersedes section 12)

The DUT PHASE-NOISE and PERIOD-JITTER rows with their `T/100` / `T/200` convergence pair, including wideband source calibration and a bound on stream-dependent error; the step-pattern sensitivity that the 200 MHz measurement filter introduces into the DUT transient, deterministic or not (above), and the timestep at which it is below the rows; the bias-dependent active-device source for the candidate's geometries and switching biases, its injection through held sources, and the flicker generator's own level law (section 10 uses `TRNOISE` 1/f sources, whose realization scatter this section has shown for the white source); the resistor (bias and feedback) thermal noise; the settling time and the clock duty/level rows; all non-nominal P, M and G conditions (#8); `fnoicor`, non-typical sections, other geometries and temperatures of the device calibration. A 45 ms noise record at `T/100` is about 2 h on one local unit here and belongs on the batch fleet; the noise decks are not yet part of a `klt sim` request.

## 14. Switching-bias device coverage and held-source bandwidth — 2026-12-21

This entry advances criterion 3 of the issue: the AC noise of every MOS instance of the candidate at the biases of its settled trajectory, the level of the held source in the streams, intervals and record lengths the nominal DUT decks would use, and the held white source checked at the actual geometry and bias of the sustaining input device and of the output device. Criterion 4 is not met: the deterministic `T/100` baseline with the measurement filter did not finish on this host and no noise-enabled DUT run was made, so both DUT rows stay `incomplete`. ngspice-47, `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` at `fa28397` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`), single local units on a host at a load average of about 50.

### The settled trajectory and its biases

`dut_settling_deck(dut.NOMINAL, FIXTURES["N"], load_dut(), 6.0e-3, 6.02e-3, [], node_vectors=<16 nodes>)`: the section 11 deterministic deck at `tmax = T/40`, with every node the candidate's 25 instances touch exported over the last 520 nominal periods (`nodes.txt`). 14 min. Deck SHA-256 `16790a705ab87b9c`, `ss.txt` `e53381f9bee519e0`, `nodes.txt` `be53d9444078fb86`. `dut.stability` on the last 512 motional cycles:

| Quantity | Window 1 | Window 2 | Change | Limit |
|---|---:|---:|---:|---:|
| Mean swing Vpp (V) | 4.623936435 | 4.623944716 | +1.79e-06 | 1 × 10⁻³ |
| Mean motional RMS current (A) | 2.728210e-03 | 2.728214e-03 | +1.51e-06 | 1 × 10⁻³ |
| Mean clock period (s) | 4.1752199e-08 | 4.1752389e-08 | +4.55 ppm | 1 ppm |

At 6 ms the amplitude and current are settled and the period is not (4.5 ppm between adjacent windows; 0.03 ppm at 12 ms in section 11), so this record is the trajectory of the settled swing, not a settled DUT. `switching_biases` takes the `(vgs, vds, vsb)` of each instance at the last 40 samples, one nominal period. Observations for #12: CLK_OUT 23.9508 MHz, duty 0.660 against the draft's 0.45 to 0.55, low maximum -0.048 V, high minimum 3.324 V; crystal swing 4.6239 Vpp, motional current 2.7282 mA RMS, feed current 400.1 µA.

### AC noise of every instance at its switching biases

`switching_noise_deck` puts the 25 instances, each on its own gate, drain, source and bulk bias sources with a noiseless 1 ohm transimpedance at its drain, in one deck, and one simulator process runs the AC `.noise` of each instance at each of its 40 samples (`alter`, `noise`, `wrdata`; 1,000 analyses, 3 min on this host, 0.07 s for six on an idle core). The bulk sits at 0 and the source at `vsb`, so the input pair is evaluated with its source 0.80 V above its bulk, as in the candidate. `dec 10` from 1 kHz to 100 MHz. Map deck SHA-256 `38b99519e74b4b80`. The period-stationary source of an instance (`switching_summary`) is the time-average over the period of its per-sample spectra; the peak-to-average ratio of the thermal PSD says how cyclostationary the instance is. `Other` is the share of the AC total that is neither the channel thermal (`.id`) nor the flicker (`.1overf`) component.

| Instance | Model, W/L (µm) | Thermal, period average (A²/Hz) | Peak / average | Flicker at 10 kHz (A²/Hz) | Flicker corner (Hz) | α | Other |
|---|---|---:|---:|---:|---:|---:|---:|
| `mdp1` | nfet 80/0.5 | 1.981 × 10⁻²³ | 1.83 | 5.921 × 10⁻²¹ | 4.03e+06 | 0.95 | 1e-12 |
| `mdp2` | nfet 80/0.5 | 1.091 × 10⁻²² | 3.74 | 2.195 × 10⁻²¹ | 2.36e+05 | 0.95 | 4e-12 |
| `mtail` | nfet 20/1.2 | 1.437 × 10⁻²³ | 1.01 | 3.145 × 10⁻²¹ | 2.91e+06 | 0.95 | 2e-12 |
| `mlm` | pfet 40/1.2 | 6.604 × 10⁻²⁴ | 1.60 | 1.204 × 10⁻²² | 1.34e+05 | 1.12 | 3e-12 |
| `mlr` | pfet 40/1.2 | 6.757 × 10⁻²⁴ | 1.73 | 7.031 × 10⁻²³ | 8.1e+04 | 1.12 | 2e-12 |
| `miref` | pfet 8/1.2 | 1.376 × 10⁻²⁴ | 1.01 | 1.509 × 10⁻²³ | 8.49e+04 | 1.12 | 5e-12 |
| `mref` | nfet 2/5 | 6.736 × 10⁻²⁵ | 1.01 | 1.941 × 10⁻²³ | 3.44e+05 | 0.95 | 3e-12 |
| `mpbd` | pfet 8/1.2 | 1.376 × 10⁻²⁴ | 1.01 | 1.409 × 10⁻²³ | 7.98e+04 | 1.12 | 2e-12 |
| `mnm` | nfet 2/1.2 | 1.275 × 10⁻²⁴ | 1.01 | 2.966 × 10⁻²² | 3.1e+06 | 0.95 | 6e-13 |
| `mnbd` | nfet 2/1.2 | 1.276 × 10⁻²⁴ | 1.01 | 2.700 × 10⁻²² | 2.81e+06 | 0.95 | 1e-12 |
| `menn` | nfet 5/0.5 | 3.575 × 10⁻²³ | 1.00 | 6.337 × 10⁻²³ | 1.83e+04 | 0.95 | 2e-12 |
| `menp` | pfet 2/0.5 | 2.015 × 10⁻³⁴ | 1.00 | 4.110 × 10⁻⁴³ | 0.000174 | 1.12 | 1e-12 |
| `menip` | pfet 2/0.5 | 2.120 × 10⁻³⁴ | 1.00 | 5.385 × 10⁻⁴³ | 0.000212 | 1.12 | 2e-12 |
| `menin` | nfet 2/0.5 | 1.420 × 10⁻²³ | 1.00 | 6.706 × 10⁻²⁹ | 0.0248 | 0.95 | 6e-13 |
| `mpdn` | nfet 2/0.5 | 4.046 × 10⁻³³ | 1.04 | 1.944 × 10⁻³⁹ | 0.00223 | 0.95 | 4e-12 |
| `mb1n` | nfet 1.5/0.5 | 5.513 × 10⁻²⁴ | 1.82 | 5.501 × 10⁻²² | 1.27e+06 | 0.95 | 3e-12 |
| `mb1p` | pfet 1.5/0.5 | 1.026 × 10⁻²⁴ | 2.60 | 8.734 × 10⁻²³ | 5.29e+05 | 1.12 | 2e-12 |
| `mb2n` | nfet 2/0.5 | 4.545 × 10⁻²⁴ | 3.14 | 5.176 × 10⁻²² | 1.46e+06 | 0.95 | 1e-11 |
| `mb2p` | pfet 5/0.5 | 7.428 × 10⁻²⁴ | 1.55 | 3.426 × 10⁻²³ | 3.92e+04 | 1.12 | 8e-12 |
| `mnda` | pfet 8/0.5 | 2.832 × 10⁻³² | 36.19 | 4.705 × 10⁻³⁸ | 0.0691 | 1.12 | 8e-11 |
| `mndb` | pfet 8/0.5 | 5.940 × 10⁻²⁴ | 3.27 | 1.553 × 10⁻²² | 1.84e+05 | 1.12 | 2e-12 |
| `mndc` | nfet 4/0.5 | 2.863 × 10⁻²³ | 1.00 | 1.102 × 10⁻²² | 4.13e+04 | 0.95 | 4e-12 |
| `mndd` | nfet 4/0.5 | 1.885 × 10⁻²³ | 1.53 | 3.499 × 10⁻²² | 2.16e+05 | 0.95 | 9e-12 |
| `moutn` | nfet 8/0.5 | 1.860 × 10⁻²³ | 3.18 | 1.832 × 10⁻²¹ | 1.25e+06 | 0.95 | 7e-12 |
| `moutp` | pfet 16/0.5 | 2.455 × 10⁻²³ | 1.54 | 1.073 × 10⁻²² | 3.73e+04 | 1.12 | 1e-11 |

`Other` is below 1 × 10⁻⁴ of the total for every instance: the induced-gate and terminal-resistance components of the pinned BSIM4 models are zero at these biases, so the two transient sources of section 10 (white and 1/f) are a complete decomposition of the device noise. The bias devices (`mtail`, `miref`, `mref`, `mpbd`, `mnm`, `mnbd`, `menn`, `menin`, `mndc`) have peak-to-average ratios of 1.00 to 1.01: a stationary source is exact for them. The switching devices (`mdp2` 3.74, `mb2n` 3.14, `moutn` 3.18, `mndb` 3.27, `mb1p` 2.60, `mlr` 1.73) concentrate their noise in part of the period, and the period-stationary source is an approximation for them: it injects the same power at every phase of the carrier, whereas the device conducts in part of the period. The flicker of the sustaining stage is carried by the input pair (5.9 × 10⁻²¹ and 2.2 × 10⁻²¹ A²/Hz at 10 kHz against 2.0 × 10⁻²³ and 1.1 × 10⁻²² A²/Hz of thermal noise; corners 4.0 MHz and 236 kHz), and the bias diodes `mnm` and `mnbd` put 2.7 to 3.0 × 10⁻²² A²/Hz at 10 kHz into the tail node. The output stage `moutn` and `moutp` carries 1.8 × 10⁻²¹ and 1.1 × 10⁻²² A²/Hz of flicker at 10 kHz and 1.9 and 2.5 × 10⁻²³ A²/Hz of thermal noise.

### The held source: streams, intervals and bandwidth

**Source-only** (`held_spectrum`): the sequence of each stream at its native interval over the 30 ms window from 15 ms of a 45 ms record, the measurement window of a PHASE-NOISE run; each frequency is the mean Hann periodogram of detrended segments that place it at bin 25 (12 segments at +10 kHz, with a nominal standard error of about 1.3 dB for independent periodograms). Error in dB relative to the nominal `2 NA² NT`, before the zero-order hold (`hold_power_db`, last two rows). In section 13 the simulator's realized sequence matched this calculation to 0.15 dB.

| Hold interval | Stream | +10 kHz | 1 MHz | 24 MHz | 100 MHz | 200 MHz |
|---|---:|---:|---:|---:|---:|---:|
| 2.5 ns | 0 | -4.00 | -0.69 | -0.10 | +0.01 | +0.06 |
| 2.5 ns | 1 | -1.63 | +0.02 | -0.02 | -0.07 | -0.05 |
| 2.5 ns | 2 | -2.75 | -0.04 | +0.19 | -0.03 | +0.03 |
| 2.5 ns | 3 | -2.19 | -0.52 | +0.03 | +0.03 | +0.04 |
| 2.5 ns | hold (dB) | -0.00 | -0.00 | -0.05 | -0.91 | -3.92 |
| 1.25 ns | 0 | +2.63 | +1.05 | +0.14 | -0.08 | +0.01 |
| 1.25 ns | 1 | -0.57 | +0.44 | -0.03 | +0.03 | -0.04 |
| 1.25 ns | 2 | -6.38 | +0.62 | +0.03 | -0.08 | -0.04 |
| 1.25 ns | 3 | -5.90 | +0.33 | +0.06 | -0.08 | +0.00 |
| 1.25 ns | hold (dB) | -0.00 | -0.00 | -0.01 | -0.22 | -0.91 |

From 24 MHz to 200 MHz every stream is flat within ±0.2 dB at both intervals: a wideband source, such as the buffer noise of the PERIOD-JITTER row, needs no correction beyond the hold. At +10 kHz the sequence is 1.6 to 4.0 dB low at 2.5 ns and between +2.6 and −6.4 dB at 1.25 ns, and at 1 MHz it is −0.7 to +1.1 dB. This is the spectral structure of the hash over 10⁴ to 10⁶ samples, and it changes with the stream, the interval and the window. The ±1.5 dB calibration tolerance of section 13 does not hold at the offset. A PHASE-NOISE run must read the level of its crystal source at the offset for its own stream, interval and window and report the row with that correction, or use a source that is white to the tolerance; each deck of a convergence pair carries its own correction, since the interval changes between them. The correction is exact for a deterministic sequence but is a calibration of one realization, not a confidence interval.

**End to end through the simulator**: `johnson_deck(1e6, 1e-12, nt, 1e-3, 25.0, source="held", stream, export_step = tmax = 0.25 ns)`, the section 3 deck exported at ten samples per 2.5 ns hold (five per 1.25 ns), 1 ms, `linearize`; 3,980,001 samples after the first 5 µs; 1 min per run. Capacitor variance / `kT / C`, and source PSD / `4 kTR` at 1 MHz (bin 4 of 16,000; 248 segments) and at 50, 100, 150 and 200 MHz (bins 50, 100, 150 and 200 of 4,000; 995 segments). Assuming independent periodograms, the nominal standard errors are about 0.28 and 0.14 dB, respectively.

| Interval | Stream | `kT / C` | 1 MHz | 50 MHz | 100 MHz | 150 MHz | 200 MHz | Deck / export SHA-256 (first 16) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 2.5 ns | 0 | 1.0325 | -0.30 | -0.40 | -0.99 | -1.91 | -3.64 | `68722a48dafb0d65` / `197a1974bc96705a` |
| 2.5 ns | 1 | 0.9300 | +0.02 | -0.09 | -1.02 | -1.89 | -4.13 | `dfc8eee0cf44bc5d` / `119b5d5ed10f30ee` |
| 2.5 ns | 2 | 0.9477 | +0.08 | -0.38 | -0.85 | -1.78 | -3.73 | `2562b29783d779e3` / `4061ca0430f37fbd` |
| 2.5 ns | 3 | 0.9843 | +0.18 | -0.17 | -0.81 | -2.22 | -4.01 | `44a6fbe92abecf3d` / `a19beaa227abd8ac` |
| 1.25 ns | 0 | 1.0004 | +0.39 | -0.06 | -0.18 | -0.48 | -0.91 | `2b8f37700d44d782` / `1cd93eb9522ee41c` |
| 1.25 ns | 1 | 0.9399 | -0.47 | +0.12 | -0.31 | -0.45 | -0.86 | `e59771bbe376a166` / `d11f4fc95e37ec4f` |
| 1.25 ns | 2 | 0.9807 | +0.22 | +0.10 | -0.29 | -0.77 | -0.83 | `923fce1a5f31bac2` / `eb70f619a42fdb4d` |
| 1.25 ns | 3 | 1.0514 | +0.25 | -0.03 | -0.42 | -0.36 | -0.84 | `db3a3099c9a610ea` / `a15256d3ed96fce3` |
| 2.5 ns | hold (dB) | — | −0.00 | −0.23 | −0.91 | −2.11 | −3.92 | |
| 1.25 ns | hold (dB) | — | −0.00 | −0.06 | −0.23 | −0.51 | −0.91 | |

The eight realizations average 0.98 ± 0.04 of `kT / C` and read the nominal PSD at 1 MHz within ±0.5 dB. From 50 to 200 MHz every stream follows the analytic zero-order hold within 0.3 dB (about two nominal standard errors): −3.64 to −4.13 dB against −3.92 dB at 200 MHz and 2.5 ns, −0.83 to −0.91 dB against −0.91 dB at 1.25 ns. These are deviations of the tested deterministic realizations. Statistical independence remains unverified. The hold roll-off of section 13 is therefore present in the waveform the DUT integrates, for every stream, and is bounded by `hold_power_db`. The `T/100` and `T/200` pair of the issue halves the interval from 2.5 to 1.25 ns and so raises the injected power at 200 MHz by 3.0 dB; that is the bandwidth doubling the convergence check compares.

### The held white source at the actual geometries and biases

`calibrate_device_noise(..., source="held", stream=0, record_s=20e-3)` at the cycle-mean bias of each instance in the trajectory above, `NT` = 2 ns, the 1/f source a `TRNOISE` generator at 40 ns (section 10). 1,000,001 samples at 50 MS/s give 40 segments at 100 kHz and 400 at 1 MHz (nominal standard errors for independent periodograms of about 0.69 and 0.22 dB, respectively); the 10 kHz check still needs 50 ms. The bulk is at the source in this deck, so the AC reference is that of the bias without the 0.80 V body effect of `mdp2` in the candidate; the check compares the injected sources with the AC analysis of the same deck.

| | `mdp2` | `moutp` |
|---|---:|---:|
| Model, W/L (µm) | nfet 80/0.5 | pfet 16/0.5 |
| Bias VGS / VDS (V), cycle mean | 1.0483 / 1.0499 | -2.2127 / -1.0875 |
| `gm` (S), `id` (A) | 7.0507 × 10⁻³, 1.4381 × 10⁻³ | 9.0643 × 10⁻⁴, 8.6741 × 10⁻⁴ |
| AC thermal PSD (A²/Hz) | 9.4714 × 10⁻²³ | 1.7482 × 10⁻²³ |
| AC flicker fit `a` (A²·Hz^(α−1)), α | 5.5160 × 10⁻¹⁶, 0.95 | 1.7179 × 10⁻¹⁶, 1.12 |
| `NA` (A), `NAMP` (A) | 1.5388 × 10⁻⁷, 3.868 × 10⁻⁸ | 6.6109 × 10⁻⁸, 7.194 × 10⁻⁹ |
| White source against AC thermal, 100 kHz / 1 MHz / 10 MHz (dB) | -0.76 / +1.64 / +0.14 | -0.76 / +1.64 / +0.14 |
| Both sources against AC total, 100 kHz / 1 MHz / 10 MHz (dB) | -2.51 / -0.38 / -2.17 | +1.22 / +1.36 / -0.10 |
| `thermal_db` (limit 1 dB) / `flicker_db` (limit 3 dB), `ok` | 1.64 / 2.51, **False** | 1.64 / 1.36, **False** |
| Fingerprints: AC / probe / white deck (export) / both deck (export) | `871cd73cfaf0fb55` / `248a203e935ba365` / `0ef8b2f944982e56` (`3d0ec28335feb649`) / `be480af9258ce076` (`08c85a82a29a221f`) | `b44abb371af97816` / `fec2424f38e0f53a` / `06adad2858a570b7` (`d680a62b5333e86e`) / `9e191de57ef29622` (`5f3663dd0df17a51`) |
| Duration (s) | 348 | 260 |

The white readings of the two devices are identical because both sources use the same sequence scaled by their respective `NA`. `held_spectrum(0, 2e-9, 0, 20e-3, [1e5, 1e6, 1e7])` on the sequence alone gives −0.16, +0.99 and −0.13 dB at 100 kHz, 1 MHz and 10 MHz; the end-to-end readings differ by −0.60, +0.65 and +0.27 dB, respectively. The sequence's +0.99 dB excess at 1 MHz accounts for part of the +1.64 dB reading that fails the 1 dB tolerance. The remaining 0.65 dB difference exceeds the nominal 0.22 dB standard error of the sense path alone. The estimators use different segment lengths and the simulator includes the hold and sense filter. These measurements leave their separate contributions unresolved. The flicker check passes for both geometries and biases (2.51 and 1.36 dB) with the `TRNOISE` 1/f generator. Qualification of the held white source requires a calibration per stream, interval and record, including the end-to-end tolerance.

### The `T/100` deterministic baseline with the filter: not finished

`dut_settling_deck(dut.NOMINAL, FIXTURES["N"], load_dut(), 6e-3, 6.12e-3, settling_windows(6e-3, 1e-3, N), tmax_per_cycle=100, jit_cycles=10050)` (deck SHA-256 `f41bc20a643b67c3`), the filtered deterministic baseline that was to bound the numerical period wander at the noise deck's timestep, was terminated by `SIGTERM` (`ngspice exit -15`) twice on this host: after about 10 min at 2.608 ms and after 15 min at 3.030 ms of its 6.12 ms, at about 0.2 ms per minute. No `OOM` event was recorded in the session cgroup and the cause was not identified; another sweep's ngspice was running on the host. No `ss.txt` or `jit.txt` was produced, so there is no reading. The baseline remains unrun; at the observed rate it needs about 30 min on one unit, and the 45 ms noise record and its `T/200` pair remain out of reach of a single step here.

### Reproduce

From the repository root with ngspice-47 on `PATH` and `PDK_ROOT` at the pinned install. The trajectory takes 14 min, the map 3 min, the device calibrations 10 min, the Johnson table 8 min and the source-only table 10 min on this host.

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
import json, math
from bisect import bisect_left
from pathlib import Path
from statistics import variance
from harness import dut, noise

build = Path("sim/noise-qualification/_build")
result = noise.switching_noise(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), build / "switching", 6.0e-3)
print(result["settled"]["stability"]["period"]["change_ppm"])
for dev in result["devices"]:
    print(dev["name"], dev["thermal_psd"], dev["thermal_peak_ratio"], dev["flicker_at_offset"], dev["other_fraction"])

freqs = [1e4, 1e6, 24e6, 1e8, 2e8]
for nt in (2.5e-9, 1.25e-9):
    for stream in range(noise.HELD_SOURCES):
        level = noise.held_spectrum(stream, nt, 15e-3, 30e-3, freqs)
        print(nt, stream, {f: round(10 * math.log10(p), 2) for f, p in level.items()},
              {f: round(noise.hold_power_db(f, nt), 2) for f in freqs})
    for stream in range(noise.HELD_SOURCES):
        work = build / "rolloff" / f"{nt:g}_{stream}"
        deck = noise.johnson_deck(1e6, 1e-12, nt, 1e-3, 25.0, source="held", stream=stream,
                                  export_step=0.25e-9, tmax=0.25e-9)
        noise.run_deck(deck, work, "ktc")
        t, (cap, source) = noise.parse_wrdata(work / "ktc.txt")
        start = bisect_left(t, 5e-6)
        print(nt, stream, variance(cap[start:]) / (noise.K_B * (noise.T_ABS + 25.0) / 1e-12),
              {f: round(10 * math.log10(p / noise.thermal_psd(1e6, 25.0)), 2) for f, p in
               noise.voltage_psd(t[start:], source[start:], [1e6], 16000).items()},
              {f: round(10 * math.log10(p / noise.thermal_psd(1e6, 25.0)), 2) for f, p in
               noise.voltage_psd(t[start:], source[start:], [5e7, 1e8, 1.5e8, 2e8], 4000).items()})

nodes = noise.dut_devices((build / "switching" / "trajectory" / "traj.sp").read_text())
t, columns = noise.parse_wrdata(build / "switching" / "trajectory" / "nodes.txt")
biases = noise.switching_biases(nodes, tuple(sorted({d[k] for d in nodes for k in "dgsb"} - {"0"})), t, columns)
for name in ("mdp2", "moutp"):
    dev = next(d for d in nodes if d["name"] == name)
    points = biases[nodes.index(dev)]
    vgs, vds = (sum(p[k] for p in points) / len(points) for k in (0, 1))
    r = noise.calibrate_device_noise(dev["model"], dev["w"], dev["l"], vgs, vds, 25.0, build / "devcal",
                                     record_s=20e-3, source="held", stream=0)
    print(name, r["thermal_db"], r["flicker_db"], r["ok"], {f: round(c["db"], 2) for f, c in r["thermal_check"].items()})
print({f: round(10 * math.log10(p), 2) for f, p in noise.held_spectrum(0, 2e-9, 0.0, 20e-3, [1e5, 1e6, 1e7]).items()})
PYCODE
```

`PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.SwitchingNoiseCoverage test_noise.HeldNoiseSource` runs the hermetic checks (terminal resolution, bias sampling, map deck text, period average, hold response, the sequence spectrum, the deck overrides); with `OSC_REQUIRE_NGSPICE=1`, `test_benches.DeviceNoiseBenches.test_switching_noise_deck_matches_the_single_bias_deck` (about a second) checks the multi-bias deck against the single-device AC deck and the body effect of the sampled bulk.

### What remains unmeasured (supersedes section 13)

The DUT PHASE-NOISE and PERIOD-JITTER rows and their `T/100` / `T/200` convergence pair; the filtered deterministic `T/100` baseline (terminated twice, above) and the bound on the step-pattern period wander it was to give; a flicker source that can be injected into the DUT transient: the 1/f generator is a `TRNOISE` source and restarts the integration (section 9), and no held 1/f source exists, so the flicker levels of the table above, which dominate the sustaining stage below their corners, have no qualified injection path and the PHASE-NOISE row cannot be complete without one; the injection of the period-stationary white sources into the candidate, and the cyclostationary error of that approximation for the switching devices (peak-to-average 1.5 to 3.7); a held hash whose sequence is white to the ±1.5 dB tolerance at +10 kHz, or the per-deck level correction of the crystal source; the 10 kHz transient check of the device sources (50 ms record); the resistor (bias and feedback) thermal noise; the body effect in the device calibration deck; the settling time and the clock duty/level rows (duty 0.660 at 6 ms, for #12); all non-nominal P, M and G conditions (#8); `fnoicor`, non-typical sections and other temperatures. A 45 ms noise record at `T/100` is about 2 h on one unit and belongs on the batch fleet; the noise decks are still not part of a `klt sim` request.

## 15. Held 1/f network and the `T/100` deterministic baseline — 2026-12-21

This entry takes up two items of section 14's "what remains unmeasured": a flicker source that can enter a noise-enabled transient, and the filtered deterministic baseline at the timestep of the noise deck. The DUT PHASE-NOISE and PERIOD-JITTER rows remain `incomplete`: no noise-enabled DUT run was made. ngspice-47 (build dated 2026-12-07), `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` at `fa28397` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`), single local units on a host at load averages of 15 to 55.

### The held 1/f network (`flicker="held"`)

The 1/f generator of section 10 is a `TRNOISE` source: in a deck that carries it every sample boundary restarts the integration (section 9), and the generator has no documented level law and follows `NALPHA` only to about 1 MHz. The held network replaces it. The unit-variance held sequence of one stream passes through 67 first-order ideal RC low-pass sections whose poles are log-spaced, three per octave, from 39.06 Hz (`FLICKER_FMIN / 2^8`) to 163.8 MHz (`FLICKER_FMAX × 2^5`), and a B-source sums the sections in amplitude with gains proportional to `f_k^(−alpha/2)` (`flicker_sections`, `flicker_network_lines`). The sections share their input, so their responses add coherently: in the continuum the sum is `(ln r / |J|) f^(−alpha/2) J(alpha)` with `J = (π/2)(csc(πα/4) − j sec(πα/4))`, `|J|² = π² / sin²(πα/2)` and `r` the pole ratio, so the squared gains are `a (ln r)² / |J|²` times `f_k^(−alpha)` over the input PSD at the pole. The same network follows any exponent near 1, the 0.95 of the `nfet` and the 1.12 of the `pfet` flicker components among them; no generator level is measured, and the deck holds no `TRNOISE` source. `flicker_response_db` is the analytic deviation of the network's PSD from `a f^(−alpha)`:

| Exponent | +10 kHz | 100 kHz | 1 MHz | 5 MHz | 10 MHz | 25 MHz | 50 MHz | Largest, +10 kHz to 5 MHz |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.95 | −0.22 | −0.17 | −0.35 | −0.73 | −1.01 | −1.62 | −2.42 | 0.73 |
| 1.12 | −0.41 | −0.19 | −0.20 | −0.40 | −0.57 | −0.98 | −1.57 | 0.41 |

The deviation is the tails the network lacks beyond its poles and is largest at the band edges. Above 5 MHz the network falls below the law and the white source carries the total: for the candidate's highest-corner instance (`mdp1`, 4.03 MHz, section 14) the two sources together read 0.40 dB below the AC total at 10 MHz, 0.25 dB at 25 MHz and 0.17 dB at 50 MHz. Two things the first decks got wrong are recorded because the next network will meet them. The sections must be summed in amplitude: a design that adds their powers reads +14 dB above the law. And an `.ic` line starts the 67 capacitors discharged: at the operating point they would otherwise all sit on the input, a step of 4.19 × 10⁻⁵ A per unit of it (the sum of the gains) that the 39 Hz pole takes milliseconds to forget; the first record's eighth-means ran 8.0 × 10⁻⁵, 1.6 × 10⁻⁵, 4.9 × 10⁻⁶, 1.4 × 10⁻⁶, 3.9 × 10⁻⁷ A.

**The network alone through the simulator.** `flicker_network_probe_deck(4.587e-16, 0.95, 2e-9, 2e-3, 20e-9)`: the NMOS flicker fit of section 10, stream 0, the network into 1 ohm, `NT` = `tmax` = 2 ns, 2 ms exported at 50 MS/s; 135 s. RMS 9.82 × 10⁻⁸ A against 1.020 × 10⁻⁷ A from the integral of the analytic response; eighth means within ±6 × 10⁻⁸ A of zero. Deck SHA-256 `9f8686ffa406dd55`, export `75f12660c5d9b1cb`.

| Frequency | Segments | PSD (A²/Hz) | Against the law (dB) | Analytic (dB) |
|---|---:|---:|---:|---:|
| 50 kHz | 2 | 1.671 × 10⁻²⁰ | +0.25 | −0.16 |
| 100 kHz | 4 | 7.948 × 10⁻²¹ | −0.11 | −0.17 |
| 200 kHz | 8 | 5.186 × 10⁻²¹ | +0.89 | −0.19 |
| 500 kHz | 20 | 1.536 × 10⁻²¹ | −0.61 | −0.26 |
| 1 MHz | 40 | 1.476 × 10⁻²¹ | +2.08 | −0.35 |
| 2 MHz | 80 | 5.106 × 10⁻²² | +0.33 | −0.48 |
| 5 MHz | 200 | 2.198 × 10⁻²² | +0.45 | −0.73 |
| 10 MHz | 400 | 1.320 × 10⁻²² | +1.09 | −1.01 |

The readings scatter by up to 2.4 dB about the analytic response, the scatter of a 1/f estimate over 2 to 400 segments; the 10 MHz reading also carries the network's output above 25 MHz folded by the 50 MS/s export, about 6 × 10⁻²³ A²/Hz of white floor. `test_benches.DeviceNoiseBenches.test_held_flicker_network_follows_its_law` runs this deck and holds the 1 and 2 MHz readings to the analytic values within 3 dB.

### Both device sources held: 20 ms records at the section 10 biases

`calibrate_device_noise(model, 80e-6, 0.5e-6, vgs, vds, 25.0, …, record_s=20e-3, source="held", stream=0, flicker="held")`: the white source on stream 0, the network on the stream after it (stream 1), the AC reference and the 1 MHz sense path of section 10, no generator probe. 1,000,001 samples per record; 1630 s (NMOS) and 1641 s (PMOS).

| | `nfet_03v3` | `pfet_03v3` |
|---|---:|---:|
| Bias VGS / VDS (V) | 1.0 / 1.5 | −1.0 / −1.5 |
| AC thermal PSD (A²/Hz); flicker fit `a`, α | 8.2206 × 10⁻²³; 4.5870 × 10⁻¹⁶, 0.9500 | 1.6204 × 10⁻²³; 1.2712 × 10⁻¹⁷, 1.1200 |
| AC flicker at 100 kHz / 1 MHz / 10 MHz (A²/Hz) | 8.16 × 10⁻²¹ / 9.15 × 10⁻²² / 1.03 × 10⁻²² | 3.19 × 10⁻²³ / 2.42 × 10⁻²⁴ / 1.84 × 10⁻²⁵ |
| Network deviation `flicker_ripple_db` (dB) | 0.73 | 0.41 |
| Sequence level, white stream 0: 100 kHz / 1 MHz / 10 MHz (dB) | −0.16 / +0.99 / −0.13 | −0.16 / +0.99 / −0.13 |
| White alone against AC thermal (dB) | −0.76 / +1.64 / +0.14 | −0.76 / +1.64 / +0.14 |
| Sequence level, flicker stream 1 (dB) | +1.18 / −0.35 / −0.19 | +1.18 / −0.35 / −0.19 |
| Both sources against AC total (dB) | +1.61 / −0.32 / −0.26 | +0.61 / +1.45 / +0.41 |
| `thermal_db` (limit 1 dB) / `flicker_db` (limit 3 dB) | 1.64 / 1.61, **false** | 1.64 / 1.45, **false** |
| Fingerprints: AC / white deck (export) / both deck (export) | `386ca2f9b2b3fcdd` / `7ae91f0fa502da02` (`cf81cd2f4f3dbbb8`) / `aee0ac7aef464ece` (`e746d2a81ef81428`) | `63cce7983c3e63b6` / `913fdd652c4aacab` (`5c2020ed308315d7`) / `959206c833196a1b` (`aae96f9c96e453a8`) |

The flicker of both exponents is delivered: the NMOS total, 99 % flicker at 100 kHz and 92 % at 1 MHz, reads +1.61 and −0.32 dB, and the PMOS total +0.61 and +1.45 dB. The white readings are those of section 14 once more (stream 0 is +0.99 dB at 1 MHz on its own sequence), so `ok` is false for both through the 1 dB thermal tolerance and not through the flicker. The sequence levels are `held_spectrum` over the same 20 ms window; the transient readings differ from sequence level plus analytic response by −0.6 to +0.6 dB. As in section 14, the differences include the effects of different segment lengths and the sense path, whose nominal standard error at 1 MHz is 0.22 dB.

### The +10 kHz check: the 50 ms record did not finish

The 10 kHz reading needs ten 5 ms segments. `calibrate_device_noise("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, …, record_s=50e-3, source="held", stream=2, flicker="held", flicker_stream=0)`: the white source on stream 2, whose sequence reads within ±0.3 dB of nominal from 100 kHz to 10 MHz on both windows below, and the network on stream 0, the only stream within 2 dB of nominal at +10 kHz. `held_spectrum` at 2 ns, in dB relative to nominal (a 20 ms record has fewer than ten segments at +10 kHz):

| Window | Stream | +10 kHz | 100 kHz | 1 MHz | 10 MHz |
|---|---:|---:|---:|---:|---:|
| 20 ms from 0 | 0 | — | −0.16 | +0.99 | −0.13 |
| | 1 | — | +1.18 | −0.35 | −0.19 |
| | 2 | — | −0.09 | +0.15 | −0.09 |
| | 3 | — | −1.23 | −0.48 | −0.01 |
| 50 ms from 0 | 0 | +1.53 | +0.28 | +1.08 | −0.17 |
| | 1 | −4.24 | +1.03 | −0.33 | −0.19 |
| | 2 | −4.15 | −0.27 | +0.15 | −0.06 |
| | 3 | +4.11 | −0.89 | −0.49 | −0.02 |

The white half of the calibration finished: its 50 ms record (2,500,001 samples, deck SHA-256 `37aae9e5d8cc59fb`, export `8ff70580e88a544e`) reads −0.02, −0.07 and +0.15 dB against the AC thermal at 100 kHz, 1 MHz and 10 MHz over 100, 1,000 and 10,000 segments, so stream 2 meets the thermal tolerance through that band. At +10 kHz, over ten segments, it reads −9.96 dB, 6 dB below the −4.15 dB of its own sequence: the hash's structure at the offset differs between the 2.5 ms segments of the sequence estimate and the 5 ms segments of the sense path. The record with both sources, which carries the +10 kHz reading of the total, was killed by the 1800 s limit of `run_deck` after 34 minutes (`subprocess.TimeoutExpired`); a 50 ms record of the network and the device needs about 55 minutes on one unit here, and `calibrate_device_noise` now takes `timeout` for it. The +10 kHz transient check of the device sources is therefore still unmeasured, and the level of the held streams at the offset is the open problem of the PHASE-NOISE row: three of the four streams are 4 dB off nominal there, and the white source on the whitest of them reads 10 dB low in the simulator.

### The `T/100` deterministic baseline with the filter: finished

`dut_settling_deck(dut.NOMINAL, FIXTURES["N"], load_dut(), 6e-3, 6.12e-3, settling_windows(6e-3, 1e-3, N), tmax_per_cycle=100, jit_cycles=10050)`, the deck section 14 could not finish, ran to its end in 1850 s on one unit. Deck SHA-256 `f41bc20a643b67c32ac069d731d833914483c42613f800cac1a5cf640156b310`, `ss.txt` `629c49d08d4d0b9b55e9c639c434842bf2f331314cf13517f3cf5b579c4ad282`, `jit.txt` `76c638a05b3030f1d6009d980b849b29981f63c9a2a37d327e25ac452b4eff0b`. `dut.stability(cycles, clocks)` on the last two 256-cycle windows of motional and CLK_OUT records:

| Quantity | Window 1 | Window 2 | Change | Limit |
|---|---:|---:|---:|---:|
| Mean swing Vpp (V) | 4.630969289 | 4.630929849 | −8.5 × 10⁻⁶ | 1 × 10⁻³ |
| Mean motional RMS current (A) | 2.732317649 × 10⁻³ | 2.732316506 × 10⁻³ | −4.2 × 10⁻⁷ | 1 × 10⁻³ |
| Mean CLK_OUT period (s) | 4.168063578 × 10⁻⁸ | 4.167887634 × 10⁻⁸ | −42.2 ppm | 1 ppm |

Amplitude and current are settled. The CLK_OUT period criterion fails for the deterministic deck itself at `T/100`, as it did at `T/40` (15.4 ppm, section 13, whose stability table also uses the clock-period estimator). CLK_OUT of the fine record: 23.99296 MHz (−293 ppm), duty 0.659, low maximum −0.020 V, high minimum 3.300 V; feed current 401.0 µA. The period bias of the trapezoidal rule on a harmonic at `h` per cycle is `(2πh)² / 12`: 2056 ppm at `T/40` and 329 ppm at `T/100`. That accounts for the 1760 ppm between the archived `T/40` frequency (23.9509 MHz) and this run's, and leaves a physical frequency about 36 ppm above 24 MHz for #12 to confirm at `T/200`.

**Numerical period wander.** The deck is deterministic, so every deviation among its 10,000 adjacent periods is numerical: 12.87 ps RMS on the raw clock and 4.87 ps after the 200 MHz measurement filter, against 409.0 and 399.4 ps at `T/40` (section 13). The record is stationary: the standard deviation over each block of 500 periods is 12.7 to 13.1 ps raw and 4.80 to 4.93 ps filtered, with isolated excursions to ±31.2 ps and ±12.9 ps. The deviation is a slow wander, not cycle-to-cycle noise: the RMS of adjacent period differences is 1.41 ps raw and 0.74 ps filtered, and the means of ten blocks of 1,000 periods stay within ±0.06 ps of the record mean. The step pattern that the 0.8 ns filter pole imposes on the solver (section 13) modulates the period at the 5 to 13 ps level with a correlation time of many cycles, even at `T/100`.

Consequences for the rows:

1. At `T/40`, the 399.4 ps deterministic filtered control establishes a large numerical floor relative to the 419.6 ps measured with held motional noise (section 13). The physical noise contribution remains unresolved by these controls; the `T/40` deck cannot qualify the PERIOD-JITTER row.
2. At `T/100` the numerical wander is 49 % of the 10 ps limit in amplitude and 24 % of its power, so a noise-enabled `T/100` reading is complete only with its `T/200` pair. Between `T/40` and `T/100` the wander fell by 82 for a step ratio of 2.5; if it continues to fall with the fourth power of the step, or only with its square, the `T/200` deck carries 0.3 to 1.2 ps, and the pair bounds the rest.
3. The 1 ppm adjacent-window period criterion is not met by a deck that carries the filter at either timestep (15 ppm, 46 ppm and 42 ppm against 0.03 ppm for the filterless `T/40` deck of section 11). The settling demonstration of a noise deck therefore has to come from a filterless twin at the same timestep, sources and seed, or from a timestep at which the wander is below the criterion. At `T/40` the filtered and filterless decks agree in swing to 2.1 × 10⁻⁵ and in motional current to 2.4 × 10⁻⁵ (section 13).

### Reproduce

From the repository root with ngspice-47 on `PATH` and `PDK_ROOT` at the pinned install. The network probe takes 2 min, each 20 ms calibration 27 min, the baseline 31 min and the 50 ms calibration, when its turn comes, about 60.

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
import math
from pathlib import Path
from harness import dut, noise

build = Path("sim/noise-qualification/_build")
a, alpha = 4.587e-16, 0.95
work = build / "heldflicker" / "probe"
noise.run_deck(noise.flicker_network_probe_deck(a, alpha, 2e-9, 2e-3, 20e-9), work, "probe")
t, (current,) = noise.parse_wrdata(work / "pf.txt")
for f in (5e4, 1e5, 2e5, 5e5, 1e6, 2e6, 5e6, 1e7):
    psd = noise.voltage_psd(t, current, [f], noise.segments_for(f))[f]
    print(f, 10 * math.log10(psd / (a * f ** -alpha)), noise.flicker_response_db(f, a, alpha, 2e-9))
for model, vgs, vds in (("nfet_03v3", 1.0, 1.5), ("pfet_03v3", -1.0, -1.5)):
    r = noise.calibrate_device_noise(model, 80e-6, 0.5e-6, vgs, vds, 25.0, build / "heldflicker" / "devcal",
                                     record_s=20e-3, source="held", stream=0, flicker="held")
    print(model, r["thermal_db"], r["flicker_db"], r["ok"], {f: round(c["db"], 2) for f, c in r["total_check"].items()})
print(noise.calibrate_device_noise("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, build / "heldflicker" / "devcal50",
                                   record_s=50e-3, source="held", stream=2, flicker="held", flicker_stream=0,
                                   timeout=4000.0)["total_check"])

fx = dut.FIXTURES["N"]
work = build / "t100"
deck = noise.dut_settling_deck(dut.NOMINAL, fx, dut.load_dut(), 6e-3, 6.12e-3, noise.settling_windows(6e-3, 1e-3, fx),
                               tmax_per_cycle=100, jit_cycles=10050)
path, log = noise.run_deck(deck, work, "base", 3300)
print(noise.settling_result(log, work, deck, dut.NOMINAL, fx)["jitter"])
t, (raw, filtered) = noise.parse_wrdata(work / "jit.txt")
for y in (raw, filtered):
    edges = noise.crossings(t, y, 1.65, rising=True)
    periods = [(b - a) * 1e12 for a, b in zip(edges[-10001:], edges[-10000:])]
    m = sum(periods) / len(periods)
    print(math.sqrt(sum((p - m) ** 2 for p in periods) / (len(periods) - 1)))
PYCODE
```

`PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.HeldFlickerSource` runs the hermetic checks (the law and its phase over the band, the continuum scale, the sections' time constants and the hold null, the deck lines, the calibration without a generator probe); with `OSC_REQUIRE_NGSPICE=1`, `test_benches.DeviceNoiseBenches.test_held_flicker_network_follows_its_law` runs the probe.

### What remains unmeasured (supersedes section 14)

The DUT PHASE-NOISE and PERIOD-JITTER rows and their `T/100` / `T/200` convergence pair; the `T/200` half of the deterministic baseline, which bounds the 4.87 ps wander of the `T/100` deck; the +10 kHz transient check of the device sources (the 50 ms record with both sources, above); the injection of the held white and 1/f sources into the candidate's deck (25 instances, each with its period-stationary thermal level and flicker fit from the table of section 14) and the cyclostationary error of that approximation for the switching devices (peak-to-average 1.5 to 3.7); the resistor (bias and feedback) thermal noise; a held hash whose sequence is white to the ±1.5 dB tolerance at +10 kHz in every stream (streams 1, 2 and 3 read −4.2, −4.2 and +4.1 dB there over 50 ms at 2 ns, stream 0 +1.5 dB), or the per-deck level correction of each source; the settling time and the clock duty/level rows (duty 0.659 at `T/100`, for #12); all non-nominal P, M and G conditions (#8); `fnoicor`, non-typical sections and other temperatures. The noise decks are still not part of a `klt sim` request.

## 16. Where the period wander of the deterministic decks comes from: the clock export and the measurement filter — 2026-12-22

This entry takes up two items of section 15: the `T/200` half of the deterministic baseline and the filterless twin of its note 3. It also asks where the numerical period wander comes from: the 200 MHz measurement filter in the deck, which section 13 found changing the solver's step sequence, or the export of the clock itself. The DUT PHASE-NOISE and PERIOD-JITTER rows remain `incomplete`: no noise-enabled DUT run was made and the device sources are not yet injected into the candidate. ngspice-47 (build dated 2026-12-07), `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` at `fbdb04d` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`), single local units on a host at load averages of 10 to 86.

### Two forms of the measurement filter (`jitter_filter`)

`dut_settling_deck` and `dut_noise_deck` take `jitter_filter`. `"deck"` is the filter built from ideal elements in the deck, as before. `"digital"` leaves it out of the deck, exports the raw clock alone, and `settling_result` applies `single_pole` to the exported record. The `ss.txt` of the `T/40` filterless record below is byte-identical to section 14's trajectory run (`e53381f9bee519e0`). Every jitter record carries `wander` and `unfiltered_wander` (`period_wander`: the sample standard deviation of the periods, the root mean square of their adjacent differences, and the standard deviation and mean of each block of 500 periods). Short records report their available periods. A deck-filtered record carries `filter_agreement`, the RMS, mean and largest difference between its deck-filtered crossings and those of the digital filter applied to the raw column of the same run. The comparison matches crossings by time within a quarter of the shortest observed inter-crossing interval and reports the matched count. Unavailable statistics are NaN.

### The export floor, hermetically

The crossings are interpolated between exported samples. Digital filtering of an unresolved clock edge can introduce crossing errors as the sampling phase drifts against the edges. The hermetic control (`test_noise.export_floor`) uses the same noiseless 3.3 V trapezoid at 23.9508 MHz (2050 ppm below 24 MHz) on each nominal 24 MHz sampling grid, with `single_pole` applied to the samples. The table reports the sample standard deviation in ps of the last 10,000 filtered periods.

| Edge ramp | 40 per cycle (`T/40`, the settling deck's export) | 100 per cycle (`T/100`, the noise deck's) | 200 per cycle |
|---|---:|---:|---:|
| 0.4 ns | 101.84 | 21.10 | 7.78 |
| 0.6 ns | 69.25 | 24.84 | 3.78 |
| 0.8 ns | 43.40 | 9.39 | 8.77 |
| 1.0 ns | 11.31 | 10.24 | 3.82 |

The departure varies with where the ramp's corners fall between samples. The unfiltered record at a 0.8 ns ramp reads 0.05 ps at 100 samples per nominal cycle and rounds to 0.00 ps at 200; the 1.0 ns ramp rounds to 0.00 ps at both grids. The raw crossing mostly lies on a chord whose ends are on the ramp, while the filter weighs the whole edge, including the chords across its corners. Regenerate the table and the corresponding raw values without ngspice.

```sh
PYTHONPATH=sim:sim/tests python3 - <<'PYCODE'
from test_noise import export_floor

for ramp_ns in (0.4, 0.6, 0.8, 1.0):
    values = [export_floor(ramp_ns * 1e-9, n) for n in (40, 100, 200)]
    print(ramp_ns, "raw:", [f"{raw:.2f}" for raw, _ in values],
          "filtered:", [f"{filtered:.2f}" for _, filtered in values])
PYCODE
```

### The deterministic decks at 6 ms

`dut_settling_deck(dut.NOMINAL, FIXTURES["N"], load_dut(), 6e-3, 6.12e-3, settling_windows(6e-3, 1e-3, N), tmax_per_cycle=…, jit_cycles=10050, jitter_filter=…)`: the last 10,000 adjacent CLK_OUT periods of the 40-samples-per-cycle `jit.txt`, and `dut.stability` on the last 512 motional cycles.

| Deck | Swing change | Current change | Period change | Feed current | Raw RMS (ps) | Filtered RMS (ps) | Adjacent differences, originally reported raw / filtered (ps) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `T/40`, filter in the deck (section 13) | 1.5 × 10⁻⁵ | 3.4 × 10⁻⁵ | −15.4 ppm | — | 409.0 | 399.4 | — |
| `T/40`, filterless, digital filter | 1.8 × 10⁻⁶ | 1.5 × 10⁻⁶ | +4.55 ppm | 400.1 µA | 262.88 | 259.89 | 381.64 / 375.78 |
| `T/100`, filter in the deck (section 15) | −8.5 × 10⁻⁶ | −4.2 × 10⁻⁷ | −42.2 ppm | 401.0 µA | 12.87 | 4.87 | 1.41 / 0.74 |
| `T/100`, filterless, digital filter | 1.3 × 10⁻⁵ | 9.8 × 10⁻⁷ | +8.50 ppm | 407.2 µA | 21.77 | 18.23 | 29.12 / 26.35 |
| `T/200`, filter in the deck | 1.8 × 10⁻⁶ | 5.4 × 10⁻⁷ | −2.40 ppm | 396.3 µA | 5.62 | 1.25 | 0.44 / 0.13 |

The adjacent-difference column preserves the section 15 values as originally reported. For the three runs of this entry, the original diagnostic computed sample SD after subtracting the mean of the differences. The corrected `period_wander` computes the RMS including that mean. The waveform exports are unavailable for reprocessing on the review host. For 10,000 periods with sample SD `s_p` and 9,999 differences with sample SD `s_d`, the corrected squared RMS is `(9998/9999) * s_d**2 + ((p_last - p_first)/9999)**2`. The second term lies between zero and `2 * s_p**2 / 9999`. Including rounding of the reported SDs, this bounds the corrected RMS of the new records as follows (ps, rounded outward).

| Deck | Raw RMS of adjacent differences | Filtered RMS of adjacent differences |
|---|---:|---:|
| `T/40`, filterless | 381.61–381.65 | 375.75–375.79 |
| `T/100`, filterless | 29.11–29.13 | 26.34–26.36 |
| `T/200`, filter in the deck | 0.43–0.46 | 0.12–0.14 |

Use the reproduction command below to obtain the corrected point values. The period SD and block SD fields are unaffected by the adjacent-difference correction.

The per-block standard deviations of the two filterless records are 262.45 to 263.82 ps raw and 259.61 to 260.96 ps filtered at `T/40`, and 21.06 to 22.48 ps raw and 17.72 to 18.71 ps filtered at `T/100`; their block means stay within 0.24 ps and alternate between 41679.3 and 41681.1 ps. CLK_OUT of the `T/100` filterless record: 23.9905 MHz, duty 0.659, low maximum −0.009 V, high minimum 3.309 V; crystal swing 4.6309 Vpp, motional current 2.7323 mA RMS.

* **The `T/40` export.** The filterless record carries a single sample on each clock edge (−0.030 V, 2.632 V, 3.376 V at 1.04 ns spacing around a rising crossing). Its period departures are mostly below 30 ps, with isolated single-cycle jumps close to 1 ns, consistent with chord interpolation errors. It reads 262.88 ps raw and 259.89 ps after the digital filter. The deck-filtered `T/40` record of section 13 reads 399.4 ps filtered and 409.0 ps raw, and its period is about 200 ppm lower. Comparing the two decks includes the effects of the changed solver trajectory. A same-trajectory comparison at multiple export spacings is needed to quantify how much of the wander comes from export.
* **The `T/100` export.** The solver steps are finer than the export, and the filterless raw record reads 21.77 ps; the digital filter leaves 18.23 ps (adjacent-difference RMS bounded by 26.34–26.36 ps). The deck-filtered record of section 15 reads 4.87 ps of slow wander (0.74 ps between adjacent periods as reported there). The filter smooths the edge before export. The solver trajectory also differs between these two runs.
* **Period settling at `T/100`.** With the filter in the deck the adjacent-window period changes by −42.2 ppm and the feed current is 401.0 µA; without it +8.50 ppm and 407.2 µA. The filterless deck still fails the 1 ppm period criterion at 6 ms (4.55 ppm at `T/40`, 8.50 ppm at `T/100`; 0.03 ppm at 12 ms in section 11), so settling is demonstrated only at the longer enabled interval.

* **The `T/200` baseline.** With the filter in the deck the deterministic record reads **1.247 ps** RMS of slow wander, with adjacent-difference RMS bounded by 0.12–0.14 ps, block standard deviations of 1.14 to 1.32 ps and block means of 41669.69 to 41670.33 ps, against 4.87 ps at `T/100` and 399.4 ps at `T/40`. From `T/100` to `T/200` the wander falls by 3.9 for a halved step. Extrapolating with a squared-step dependence suggests about 0.3 ps at `T/400`, a baseline still to be measured. The adjacent-window period change is −2.40 ppm (−42.2 ppm at `T/100`), the amplitude and current are settled, and the 1 ppm period criterion still fails for the deterministic deck at 6 ms. CLK_OUT 23.99974 MHz (−10.8 ppm), duty 0.657, low maximum −5 µV, high minimum 3.300 V; feed current 396.3 µA. The raw column reads 5.62 ps and the digital filter applied to it 4.80 ps. The original `filter_agreement` reported 251.44 ps RMS (largest 396.22 ps) between the two filtered crossing lists of the same run. Those differences are consistent with errors in the digitally filtered edge. The corrected same-cycle matcher is available for the next reprocessing of the exports.

Consequences for the rows:

1. Use the deck filter for the PERIOD-JITTER row at the tested export spacing. `jitter_filter="digital"` provides a diagnostic of how digital filtering behaves on the exported clock.
2. The deterministic baselines establish period wander of 4.87 ps at `T/100` and 1.247 ps at `T/200` for the deck-filtered clock. Its contribution to a settled noise-enabled run remains to be established.
3. Start the noise-enabled comparison at `T/100` and `T/200` as required by #6, doubling the simulated noise bandwidth at the finer timestep. Section 13 estimated 1.1 ps per cycle from the crystal motional resistor alone. Total buffered output jitter remains unmeasured. The deterministic wander could limit convergence if the physical jitter is of comparable magnitude. If the noise-enabled pair fails the ≤5% change criterion, refine the timestep and double the bandwidth again. A `T/400` baseline is a candidate for further measurements (about 0.3 ps by extrapolation; estimated 2 h for 6 ms deterministic and 14 h for 45 ms noise-enabled on one local unit). The 45 ms noise record at `T/100` and its `T/200` pair remain unrun.

| Run | Simulation (s) | Deck SHA-256 | `ss.txt` SHA-256 | `jit.txt` SHA-256 |
|---|---:|---|---|---|
| `T/40`, filterless, digital filter | 1222 | `46146f4a423ad9155bd9965020f3e31e8e555235def391d09293accdddf3eef8` | `e53381f9bee519e00a76626653513e0c82842039c48946f6b8d06b7d62c285a4` | `3c6dd2a0db200f5c88fbf63e9a84ff8edc8af7b79f128a7945015c5c3899f0fc` |
| `T/100`, filterless, digital filter | 1325 | `436f2ea01c1a2c0ab9404af009ce7c181001b663227673f434baac166461df7f` | `f2ab161dfe3764ddc5c8c6b324f92fddf51a714cdf083396335acd808e581aec` | `d52028d97303e5b169b4afe39b04b669f4420188c99f255e2d211ec42581f42a` |
| `T/200`, filter in the deck | 3319 | `81f625edd648990ff73fd23ca36fa37ecf730ac19a9737ef29bb34353d924f8a` | `d5a4d0a8c50dec471906e396902d11fe7d4ad932f022a8f8e814c817994bb159` | `53d189bcf941b9faae25a4ed113c3a8756b9f5ea45c130a045ee1ae87faa5fa4` |

### Reproduce

From the repository root with ngspice-47 on `PATH` and `PDK_ROOT` at the pinned install. On this host the `T/40` record took 20 min, the `T/100` 22 min and the `T/200` 55 min; the hermetic floor takes a few seconds.

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
from pathlib import Path
from harness import dut, noise

build = Path("sim/noise-qualification/_build")
fx = dut.FIXTURES["N"]
for name, per_cycle, jitter_filter in (("t40", 40, "digital"), ("t100", 100, "digital"), ("t200", 200, "deck")):
    work = build / "filter" / name
    deck = noise.dut_settling_deck(dut.NOMINAL, fx, dut.load_dut(), 6e-3, 6.12e-3, noise.settling_windows(6e-3, 1e-3, fx),
                                   tmax_per_cycle=per_cycle, jit_cycles=noise.JIT_CYCLES, jitter_filter=jitter_filter)
    path, log = noise.run_deck(deck, work, "base", 9000)
    result = noise.settling_result(log, work, deck, dut.NOMINAL, fx)
    jitter = result["jitter"]
    print(name, result["stability"]["period"]["change_ppm"], jitter["unfiltered_rms_ps"], jitter["rms_ps"],
          jitter["unfiltered_wander"]["adjacent_difference_rms_ps"], jitter["wander"]["adjacent_difference_rms_ps"],
          result.get("filter_agreement"))
PYCODE
```

`PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.MeasurementFilter` runs the hermetic checks (the two filtered records against each other, the wander views, the export floor of the digital filter); `test_noise.BreakpointCoincidence` and `test_noise.DutNoiseDeck` cover the `jitter_filter` decks and the one-column record.

### What remains unmeasured (supersedes section 15)

The DUT PHASE-NOISE and PERIOD-JITTER rows and their convergence pair, starting with `T/100` and `T/200` and doubling noise bandwidth on the finer timestep (about 7 h for a 45 ms record at `T/200` on one unit here). A `T/400` baseline and further pairs may be needed depending on the measured ≤5% jitter convergence test. The noise decks are still awaiting integration with a `klt sim` request. Other unmeasured items include the settling demonstration of a noise deck, since the deterministic deck still fails the 1 ppm adjacent-window period criterion at 6 ms with the filter (−2.40 ppm at `T/200`) and without it (8.50 ppm at `T/100`), with the 12 ms filterless result passing in section 11. An export-spacing comparison of the same solver trajectory is needed to isolate the export contribution to the wander (the digitally filtered raw column of the `T/200` trajectory reads 4.80 ps). Device-source qualification still needs injection of the held white and 1/f sources into the candidate's deck (25 instances, each with its period-stationary thermal level and flicker fit from the table of section 14) and the cyclostationary error of that approximation for the switching devices (peak-to-average 1.5 to 3.7). Also outstanding are the resistor (bias and feedback) thermal noise, a held hash whose sequence is white to the ±1.5 dB tolerance at +10 kHz in every stream (streams 1, 2 and 3 read −4.2, −4.2 and +4.1 dB there over 50 ms at 2 ns, stream 0 +1.5 dB) or the per-deck level correction of each source, the +10 kHz transient check of the device sources (the 50 ms record with both sources, section 15), the settling time and the clock duty/level rows (duty 0.657 at `T/200`, for #12), all non-nominal P, M and G conditions (#8), `fnoicor`, non-typical sections and other temperatures.

## 17. The candidate's own noise sources, and the output chain measured with them — 2026-12-22

This entry takes up the device-source injection that section 16 lists among what remains unmeasured: the held white and 1/f sources of the 25 instances and the thermal noise of the two resistors are now injected into the candidate deck (`dut_injection`), with their cost measured. The output chain alone, driven by one recorded period of the crystal node, is measured with them at `T/100` and `T/200`, stationary and cyclostationary. The DUT PHASE-NOISE and PERIOD-JITTER rows remain `incomplete`: no settled noise-enabled run of the whole candidate was made, because the deck with every source runs forty times slower than the deterministic deck (below). ngspice-47 (build dated 2026-12-07), `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` at `e32dc79` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`), single local units on a host at load averages of 2 to 6.

### The source table, committed

`sim/noise-qualification/switching-sources.json` is the period-stationary source of every instance in the form `dut_injection` consumes (`switching_source_table` of a `switching_noise` result, without the per-sample profiles). It was regenerated with the procedure of section 14 on this host: the 6 ms `T/40` trajectory (552 s with the map) and the 1,000-analyses map reproduce section 14 exactly — trajectory deck `16790a705ab87b9c`, `ss.txt` `e53381f9bee519e0`, `nodes.txt` `be53d9444078fb86`, map deck `38b99519e74b4b80`, and the stability line (swing +1.79 × 10⁻⁶, current +1.51 × 10⁻⁶, period +4.55 ppm). The thermal levels, peak ratios, flicker fits and corners of its 25 rows are those of the section 14 table.

### The resistors

`operating_point_deck` is the candidate with EN held at VDD: `v(x1.nbias)` = 1.17965 V and XIN = XOUT = 1.70088 V, so `XRBIAS` carries 24.158 µA and `XRF` no DC current. `resistor_reference_deck` drives one instance of the candidate's resistor at its bias: the body of `ppolyf_u_1k` has no voltage dependence (`r_vc1 = r_vc2 = 0`), so the voltage at 1 mA reads the resistance.

| Instance | Resistance (Ω) | Injected `4 k T R` (V²/Hz) | Instance `.noise` at 100 MHz (V²/Hz) | at +10 kHz above it (V²/Hz) | Deck / export SHA-256 (first 16) |
|---|---:|---:|---:|---:|---|
| `XRBIAS` (85 × 1 µm) | 87 768.78 | 1.4452 × 10⁻¹⁵ | 2.787 × 10⁻¹⁸ | 1.124 × 10⁻¹⁸ | `55215f5501df6840` / `4a9e653e738d87f6` |
| `XRF` (1000 × 1 µm) | 1 030 678.92 | 1.6971 × 10⁻¹⁴ | 3.745 × 10⁻²¹ | 2.896 × 10⁻¹⁸ | `2470afef9b9b3179` / `4e20dfdbbfccfb74` |

The AC `.noise` of an instance is not the noise of its resistance: it reads 26 to 38 dB below `4 k T R`. `resistor_model_probe_deck` shows why. The PDK builds the resistor from a body resistor whose `r` is an expression in its own voltage (`r_temp*r_n*(r_rsh0+r_vc1*abs(v(11,21))/r_n+…)`) between two terminal resistors, and ngspice-47's `.noise` evaluates no noise for a resistor whose value depends on a node voltage:

| Resistor of the body model, 87 768.78 Ω, 24.158 µA | +10 kHz (V²/Hz) | 100 MHz (V²/Hz) |
|---|---:|---:|
| constant `r` | 1.44517 × 10⁻¹⁵ | 1.44517 × 10⁻¹⁵ (`4 k T R`, ratio 1.0000) |
| `r` made a function of its own voltage, as in the PDK | 0 | 0 |
| terminal model, 1 µm wide (88 Ω) | 1.956 × 10⁻¹⁸ | 1.450 × 10⁻¹⁸ |

The AC reference therefore cannot validate the resistor's thermal noise: the analysis is silent where the noise is. The transient does carry it: `resistor_noise_lines` puts the candidate's resistor card on a new internal node with a held voltage source of `4 k T R` in series, `R` the measured resistance (the noiseless terminals are 0.2 % of it). The terminal resistors are noisy in the AC analysis, with a flicker term that the engine reads at 5.05 × 10⁻¹⁹ V²/Hz per terminal at +10 kHz: both together are 31.5 dB below the body's thermal noise there and would equal it only below about 7 Hz. No 1/f source is injected for the resistors; that omission is bounded by those two numbers.

### The injection (`dut_injection`)

Each of the 25 instances gets a held white current source between its top-level drain and source nodes with `NA` from its period-averaged thermal PSD, and, unless its 1/f noise at +10 kHz is below 1 % of its thermal noise, the held 1/f network of section 15 between the same nodes. Five instances have no network: `menp`, `menip`, `menin`, `mpdn` and `mnda`, whose 1/f at +10 kHz is 2.0 × 10⁻⁹, 2.5 × 10⁻⁹, 4.7 × 10⁻⁶, 4.8 × 10⁻⁷ and 1.7 × 10⁻⁶ of their thermal noise, so that it is below 1 % of it at every frequency above the offset; the lowest ratio kept is `menn` at 1.77. With the crystal source the deck carries 48 held sources — 25 white, 20 networks and 2 resistors — and no `TRNOISE` source, so nothing in it restarts the integration. The deck of the candidate has 2,765 lines of sources.

The held source has four streams. Every source of the deck has its own `(stream, shift)`: `held_noise_expression` advances the sequence index by an integer number of samples, so two sources on one stream are two windows of one realization. `device_streams` alternates the white sources of the NMOS instances on streams 0 and 1 and of the PMOS instances on 2 and 3, with each instance's network on the other pair: no instance's white and 1/f source share a stream, and the devices of one type that conduct together — the input pair, the mirror load, the NAND pull-ups and its series pull-down — alternate. The crystal source keeps stream 0, shift 0. `stream_correlation` over the first 20,000 samples of the 47 device and resistor sources: 254 pairs share a stream, with a root mean square correlation of 0.00706 (independent sequences read 1 / √N = 0.00707) and a largest of 0.0253. This is the correlation of one window of the sequences, not a bound on every window; the stream structure at +10 kHz that sections 13 to 15 measured is unchanged by a shift, and the PHASE-NOISE row still needs its per-deck level correction. For that reason, and because the stationary source of a switching instance is an approximation, a deck with every source still cannot qualify a row (`_row_excitation`).

### The ring with every source, and what the deck costs

`ring_growth` at `tmax = T/40` with `NT` = 2.5 ns and the crystal source on stream 0, once alone and once with the 47 sources of the table:

| Deck | Window RMS currents at 20 to 60 µs (µA) | Fitted growth (s⁻¹) | Duration (s) | Deck SHA-256 (first 16) |
|---|---|---:|---:|---|
| Deterministic | 6.49, 6.77, 7.17, 7.59, 8.04 | +5 443.09 | 2.8 | `ae94869e0d1d554b` |
| Held motional noise | 6.54, 6.81, 7.24, 7.68, 8.17 | +5 674.98 | 2.8 | `3295d308697e4429` |
| Motional noise and all 47 sources | 5.01, 4.99, 5.23, 6.01, 6.65 | +7 535.09 | 111.8 | `86ebf2fca6ba293b` |

The ring oscillates and grows with every source in the deck, and the two first rows are those of section 13. The third row is not a growth measurement. The sources enter the operating point at their first sample, so the turn-on transient that seeds the ring is not the deterministic one: the noisy ring starts 23 % lower, its first two windows do not grow, and its later windows grow faster than the deterministic rate. A noise floor in the RMS windows would raise the early readings and lower the fitted rate, which is not what the record shows. With every source this estimator bounds no growth bias; a deck whose sources switch on after the bias settles would. There is no restart to damp the ring: the deck holds no `TRNOISE` source.

**Cost.** The deck with 48 held sources runs 40 times slower than the deterministic deck: 1.8 s per µs of transient at `T/40`. ngspice evaluates every behavioural source by parsing its expression at each Newton iteration, and the deck has 45 four-term hash sources and 20 sums of 67 terms beside 1,340 RC sections. The consequence is the one section 16 anticipated at a larger scale: 6 ms of the candidate, the shortest interval at which its amplitude settles, is about 3 h on one unit at `T/40`, the 12 ms at which its period settles about 6 h, and a 45 ms PHASE-NOISE record about 23 h, before the `T/100` and `T/200` pair. The settled noise-enabled runs of the whole candidate need the batch fleet and a cheaper source set — a native linear summer for the networks and fewer sources — and they are not attempted here.

### The output chain alone: stationary against cyclostationary sources

`buffer_deck` isolates the part of the candidate whose noise reaches the clock without passing through the crystal: the ten instances of B1, B2, the NAND and the output inverter, on the top level with EN at VDD, CLK_OUT on the 50 fF load behind the 200 MHz measurement filter. Its input is one recorded period of the crystal node — the last 40 samples of `xout` in the section 14 trajectory, 0.696 to 3.001 V over 41.667 ns — as a repeating ideal voltage source (`drive_lines`), so the chain is a periodically excited circuit: it is settled from its first period, and its period is the drive's. The sources are those the injection gives these ten instances (19: ten white, nine networks; `mnda` has no 1/f source) with the same streams and shifts in every deck.

Two forms of the sources are compared. *Stationary* is the candidate deck's: each source at its period average. *Cyclostationary* scales each white source by the square root of its instance's thermal profile over the drive period, read by the map at each of the 40 samples, and its network by the square root of its 1/f profile at the offset (`profile_modulator`, a repeating staircase whose square is the profile; the 1/f profile at the offset is applied at every frequency). The modulation is exact for the white noise and a period is fixed, which the autonomous candidate cannot offer; here it measures what the stationary approximation costs. The record is the last 10,050 nominal periods of a transient 10 % longer, exported at `EXPORT_PER_CYCLE`; the 1/f poles above the record's lowest frequency have settled there. The pair of the issue is `T/100` and `T/200`, the sources held 2.5 and 1.25 ns; `T/400` was added when the pair did not agree.

| Deck | `T/100`, raw / filtered (ps) | `T/200`, raw / filtered (ps) | `T/400`, raw / filtered (ps) | Duration per record, `T/100` / `T/200` / `T/400` (s) |
|---|---|---|---|---|
| Deterministic | 0.0022 / 0.0034 | 0.0022 / 0.0035 | 0.0022 / 0.0035 | 56 / 74 / 102 |
| Stationary sources | 0.5512 / **3.8280** | 0.6301 / **2.1099** | 0.6181 / **2.5147** | 713 / 988 / 1561 |
| Cyclostationary sources | 0.5563 / **3.8378** | 0.6344 / **1.9831** | 0.6189 / **2.3739** | 792 / 1105 / 1740 |

The standard deviation of the filtered periods over each block of 500 is 3.55 to 4.01 ps (stationary, `T/100`), 1.97 to 2.25 (`T/200`) and 2.40 to 2.67 (`T/400`), and 3.69 to 4.08, 1.80 to 2.10 and 2.19 to 2.52 with cyclostationary sources; their block means stay within 0.03 ps of each other. `T/400` halves the step once more, with the sources held 0.625 ns.

| Sources | Filtered periods, `T/100` → `T/200` → `T/400` | Change per halved step | Raw periods | Cyclostationary against stationary, filtered |
|---|---:|---:|---:|---:|
| Stationary | 3.8280 → 2.1099 → 2.5147 ps | −44.9 %, then +16.1 % | 0.5512 → 0.6301 → 0.6181 ps: +12.5 %, then −1.9 % | — |
| Cyclostationary | 3.8378 → 1.9831 → 2.3739 ps | −48.3 %, then +16.5 % | 0.5563 → 0.6344 → 0.6189 ps: +12.3 %, then −2.4 % | +0.26 % / −6.0 % / −5.6 % |

| Deck | Deck SHA-256 | `jit.txt` SHA-256 |
|---|---|---|
| Deterministic, `T/100` / `T/200` / `T/400` | `cb130953f44204f7ea71fc0293d6b46b66a737be77215c614bbcd136422bbe7a` / `d7e2c1d88f95eb9a8fc92f88f57848da3c6eadd7bf72fb54ee7652be6c56ee40` / `9d4a00710607a8228144ac088b1abbfcb91d525b6ad65c93b221a85aeab4442` | `08be2c1af1a3d36d33e77ea1ffb19f5e9235ee005b2d469d5cf86acbae6ab79e` / `0f5a99ba14a8d74e51dd06ae8ed9fd1fcf46902d49af2d0281ddcc614993ee54` / `b1c900423d550b8ce60705edb9e4a78eca90cd11228d2959b04df2849322c1fb` |
| Stationary, `T/100` / `T/200` / `T/400` | `cebfcc045de1f21f652573b5d9c3bd2d42bf682e711c39526689028283e2db30` / `6a742721e756a30dfab9ae091a31825717a57873b11b1dda5e48ccec2de8fc3c` / `b17bbfc36cf69045c928e48d55e1078372ccdc81059f50c71caf9a10177cf5a1` | `7d59d4d0368a926b0a7a4b7d3f8e23b1900c85a7562553c3f8668af83699c64c` / `6a6b860c8ba4b24ec35588cca76bcb4c282d51b5b5e401e5ae4958f8b24457a7` / `2650177c064720d1e0923502dc35be863e8a47cc6a7168cd19ec9cbd16629c75` |
| Cyclostationary, `T/100` / `T/200` / `T/400` | `ed1b60b292036b778191e15ee0da7de27e52064c0b4e876fab9b158fda5d30ff` / `20dee2c7caa53500d04ff0c7bec47092ebc740eb05551fe718b2cf6be7c52c2b` / `6e068d82b7f3a985ffdd4dda92a1c2bd546c462cde2822af124c7e1bc4dba2db` | `61e8fe5ca7a6011d5b08eb25ba41821a2ecb4e13b69e3e3d57db6597e6fece90` / `f1e8c42ddcca8aa13a251d58c4fa7477aefb0fe41ab78baf846076b0d8935982` / `6f71252bbfc6c139af5bfe6fbd48db761ecb21786e33d00e12bd58aba6dd1fb5` |

The deck is noise-enabled and not the candidate, so `jitter_row` reports these records `pass`; they are not the DUT PERIOD-JITTER row, which stays `incomplete`. Readings:

1. **The chain's own jitter.** With stationary sources the ten instances behind the first buffer put 3.83, 2.11 and 2.51 ps RMS on the periods of the filtered clock at `T/100`, `T/200` and `T/400`, from 0.55, 0.63 and 0.62 ps on a raw clock that the export under-samples (reading 4); at this spacing the 200 MHz measurement filter, with its slower crossing, reads four to seven times the raw clock. The adjacent-period differences have an RMS of 6.63, 3.65 and 4.36 ps, √3 times the period RMS at each timestep: the periods of a driven chain are differences of independent edge jitters, whose correlation is −½. The numerical floor of this deck is 0.0034 ps at every timestep, so each reading is noise to one part in six hundred or better. Against the draft's 10 ps limit the chain alone carries 21 to 38 % of the amplitude, 4 to 15 % of the power, depending on the timestep; the crystal loop's own jitter adds in quadrature (section 13 estimated 1.1 ps per cycle from the motional resistor).
2. **The stationary approximation, measured.** Stationary and cyclostationary sources share their streams and shifts, so their difference is the modulation alone: on the filtered periods 3.8280 against 3.8378 ps at `T/100` (+0.26 %), 2.1099 against 1.9831 ps at `T/200` (−6.0 %) and 2.5147 against 2.3739 ps at `T/400` (−5.6 %); on the raw periods +0.9 %, +0.7 % and +0.1 %. For the period jitter of the output chain the period-stationary source of the candidate deck stays within 6 % of the cyclostationary one, although the chain's instances have peak-to-average ratios of 1.5 to 3.3 (section 14): a smaller difference than the change between timesteps, but none of the values is converged, so this is not yet the asymptotic bias. The phase-noise path through the sustaining stage is not measured by this deck.
3. **Convergence: the pair fails, and a third step does not settle it.** Halving the maximum step and doubling the noise bandwidth changes the filtered period jitter by −44.9 % and −48.3 % from `T/100` to `T/200`, and by +16.1 % and +16.5 % from `T/200` to `T/400`, against the ≤ 5 % the draft requires; the periods of the raw clock change by +12.5 %, then by −2 %, an agreement that reading 4 withdraws. Doubling the noise bandwidth cannot remove jitter, so the larger reading at `T/100` is not physical, and none of this is the step-pattern wander of the deterministic decks of sections 15 and 16: the deterministic chain reads 0.0034 ps at every timestep. It appears only when the edges move, which no deterministic baseline can show. So a deterministic baseline does not bound the numerical jitter of a noise-enabled deck at the same timestep, and the `T/100` setting of the issue is too coarse for the filtered PERIOD-JITTER measurement in this deck. All three decks export at the same spacing, `EXPORT_PER_CYCLE` samples per period, and the filtered edge has a 0.8 ns time constant, two export steps at 100 per period.

4. **The export spacing.** The same `T/200` stationary deck over the last 5,000 periods reads 0.633 / 2.118 ps raw / filtered at 100 samples per period and 7.108 / 2.378 ps at 200 (`export_per_cycle`; decks `05d16fe054400fcf` and `315a447bcd021c7e`, exports `c3496e00c0363d74` and `21a63c5d1457c5ae`, 491 s and 501 s). Halving the export step changes the filtered reading by 12 % and multiplies the raw reading by eleven: the raw edge is under-sampled at 100 per period, so the raw clock's agreement between timesteps above is an artifact of the export, not a converged reading, and the raw-to-filtered ratios of reading 1 are properties of the export. Neither the timestep nor the export spacing has yet given two settings of this deck within 5 % of each other.

### Reproduce

From the repository root with ngspice-47 on `PATH` and `PDK_ROOT` at the pinned install. The map takes 9 min, the resistors and the operating point seconds, the ring 2 min, each chain record 1 to 2 min deterministic and 8 to 29 min noise-enabled.

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
import json
from pathlib import Path
from harness import dut, noise

build = Path("sim/noise-qualification/_build")
table_path = Path("sim/noise-qualification/switching-sources.json")
fx = dut.FIXTURES["N"]
lines = dut.load_dut()
full = noise.switching_noise(dut.NOMINAL, fx, lines, build / "switching", 6.0e-3)
table_path.write_text(json.dumps(noise.switching_source_table(full), indent=1) + "\n")

op = noise.operating_point(dut.NOMINAL, fx, lines, ("vdd", "xin", "xout", "x1.nbias"), build / "op")
resistors = noise.dut_resistors(lines)
known = {"xrbias": 87768.778854, "xrf": 1030678.919}
bias = {r["name"]: (op["vdd"] - op["x1.nbias"]) / known[r["name"]] for r in resistors}
refs = {r["name"]: noise.resistor_reference(r, dut.NOMINAL, bias[r["name"]], build / "res" / r["name"])
        for r in resistors}
print(op, json.dumps(refs))
print(noise.resistor_model_probe(known["xrbias"], bias["xrbias"], 25.0, build / "probe"))

injection = noise.dut_injection(full["devices"], lines, {k: v["resistance"] for k, v in refs.items()}, 25.0, 2.5e-9)
print(len(injection.sources), len(injection.lines), noise.stream_correlation(injection.sources, 20_000))
for name, options in (("det", {}), ("motional", {"nt": 2.5e-9, "source": "held"}),
                      ("all", {"nt": 2.5e-9, "source": "held", "injection": injection})):
    row = noise.ring_growth(dut.NOMINAL, fx, lines, build / "ring" / name, **options)
    print(name, row["rate_per_s"], [p["irms"] for p in row["trajectory"]])

t, columns = noise.parse_wrdata(build / "switching" / "trajectory" / "nodes.txt")
names = [noise.node_alias(node) for node in full["nodes"]]
drive_t, drive_y = t[-40:], columns[names.index("n_xout")][-40:]
records = [s for s in injection.sources if s.get("device") in noise.BUFFER_DEVICES]
profiles = {d["name"]: {"thermal": d["thermal_profile"], "flicker": d["flicker_profile_at_offset"]}
            for d in full["devices"]}
level = 0.5 * dut.NOMINAL.vdd
for per_cycle in (100, 200, 400):
    for mode, recs, pro in (("det", [], None), ("stationary", records, None), ("cyclostationary", records, profiles)):
        work = build / "chain" / f"{mode}_t{per_cycle}"
        deck = noise.buffer_deck(dut.NOMINAL, fx, lines, drive_t, drive_y, recs, per_cycle, {100: 2.5e-9, 200: 1.25e-9, 400: 0.625e-9}[per_cycle],
                                 noise.JIT_CYCLES, profiles=pro)
        path, _ = noise.run_deck(deck, work, "chain", 4000)
        tj, (raw, filtered) = noise.parse_wrdata(work / "jit.txt")
        for label, y in (("raw", raw), ("filtered", filtered)):
            wander = noise.period_wander(noise.crossings(tj, y, level, rising=True))
            print(mode, per_cycle, label, noise.jitter_row(tj, y, deck, level)["rms_ps"],
                  wander["adjacent_difference_rms_ps"], noise._sha256(path)[:16])
for export in (100, 200):
    work = build / "chain" / f"stationary_t200_5000_x{export}"
    deck = noise.buffer_deck(dut.NOMINAL, fx, lines, drive_t, drive_y, records, 200, 1.25e-9, 5000,
                             export_per_cycle=export)
    path, _ = noise.run_deck(deck, work, "chain", 4000)
    tj, (raw, filtered) = noise.parse_wrdata(work / "jit.txt")
    print("stationary", 200, export, [noise.jitter_row(tj, y, deck, level)["rms_ps"] for y in (raw, filtered)],
          noise._sha256(path)[:16])
PYCODE
```

`PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.DutSourceInjection test_noise.OutputChainDeck` runs the hermetic checks (the shifted sequence, the network's return node and modulation, the resistor instances, their series source and reference decks, the model probe deck, the injection of every instance with distinct streams and shifts, the decks that carry it and their ineligibility, the chain's instances, drive, modulator and decks); the suite is 191 tests.

### What remains unmeasured (supersedes section 16)

The DUT PHASE-NOISE and PERIOD-JITTER rows: no settled noise-enabled run of the whole candidate exists, because the deck with every held source costs 1.8 s per µs at `T/40`; the settled runs need a cheaper source set and the batch fleet, then the `T/100` and `T/200` pair with the level correction of each stream at +10 kHz. The timestep and the export spacing at which the filtered period jitter of the output chain alone converges: `T/100`, `T/200` and `T/400` at 100 samples per period and `T/200` at 200 read 3.83, 2.11, 2.51 and 2.38 ps, none within 5 % of the last, and the raw clock's reading is an artifact of the export until the spacing resolves its edge. The growth-rate bias of the full source set is unmeasured (the ring estimator needs sources that switch on after the bias settles). The cyclostationary error of the stationary source is measured for the output chain's period jitter only (0.3 % at `T/100`), not for the sustaining stage's path to phase noise. The resistor's 1/f noise is omitted (31.5 dB below its thermal noise at the offset); the resistor body's thermal noise has no AC reference in this engine. The cost reduction of the source set, a held hash white to the tolerance at +10 kHz, the stream structure at other windows, the settling time and the clock duty/level rows (for #12), all non-nominal P, M and G conditions (#8), `fnoicor`, non-typical sections and other temperatures remain open. The noise decks are still not part of a `klt sim` request.

## 18. Corrected flicker modulation, resistor injection and bias probes — 2026-12-22

Both autonomous DUT rows remain `incomplete`. This entry supersedes the section 17 cyclostationary comparisons, resistor readings and full-injection ring record. Conditions were nominal N, tt, 3.30 V, 25 °C, candidate v1 (SHA-256 `e044b9693a4ae6ad`, first 16), ngspice-47 built 2026-12-07, and gf180mcuD at open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`.

### Output-chain modulation

The section 17 generator multiplied only the first of 67 flicker poles by the phase profile. This withdraws all three cyclostationary chain records (`T/100`, `T/200`, `T/400`), their raw, filtered and block statistics, and the claim that the stationary approximation stays within 6%. The error of that approximation awaits a new series. The deterministic and stationary chain runs used no modulator. The stationary filtered results of 3.8280, 2.1099 and 2.5147 ps still fail the timestep convergence test.

The corrected generator multiplies the sum of the poles by the profile. With all 67 pole voltages fixed at 1 V, the simulator measured 0 A through the sense source at 0 V modulation and −41.861996 µA at 1 V. The latter agrees with the signed sum of all pole gains. Control deck and export SHA-256 prefixes are `94074c1398a0ec36` and `27c05b5ab67cb801`.

### Resistor bias, spectra and transfer

The enabled operating point gives VDD = 3.30 V, nbias = 1.17965 V and XIN = XOUT = 1.70088 V. Each bias below uses the voltage between that instance's own pins. The section 17 recipe inadvertently used VDD − nbias for XRF. Its reported +10 kHz excess also included thermal roll-off through the pin capacitance. The corrected extraction sums the squared terminal densities for each component separately.

| Instance | Measured R (Ω) | DC bias (µA) | Injected current PSD (A²/Hz) | Terminal thermal PSD at 100 MHz (V²/Hz) | Terminal flicker PSD at 10 kHz (V²/Hz) | Deck / export SHA-256 prefixes |
|---|---:|---:|---:|---:|---:|---|
| XRBIAS | 87,768.778854 | 24.15836 | 1.87602 × 10⁻²⁵ | 2.78690 × 10⁻¹⁸ | 1.01151 × 10⁻¹⁸ | `43d35ea634950028` / `402c7b63142692ca` |
| XRF | 1,030,678.919 | 0 | 1.59755 × 10⁻²⁶ | 3.74519 × 10⁻²¹ | 0 | `3a841c9baf7ca215` / `bbfe49c901abba78` |

XRBIAS terminal flicker at the offset is 31.55 dB below its nominal open-circuit Johnson PSD. XRF's zero reading applies at its enabled **DC** bias. Neither reading establishes a flicker bound over a switching cycle. The transient still omits resistor flicker.

The standalone body/terminal model probe now selects each frequency from the exported sweep. The earlier column headed “100 MHz” sampled 10 MHz. At the XRBIAS operating current the corrected values are:

| Model | PSD at 10 kHz (V²/Hz) | PSD at 100 MHz (V²/Hz) |
|---|---:|---:|
| Constant body resistance | 1.4451668562 × 10⁻¹⁵ | 1.4451668558 × 10⁻¹⁵ |
| Voltage-dependent body | 0 | 0 |
| One terminal resistor | 1.9556593301 × 10⁻¹⁸ | 1.4499544685 × 10⁻¹⁸ |

Probe deck SHA-256 prefix `eb1a4c169dd79ce4`. The pinned engine supplies no body thermal noise in this AC analysis. The transient uses the measured pin-to-pin resistance to calculate a held Norton current of density `4 k T / R` across the two signal pins, with both original pin capacitors connected to bulk.

For the transfer control, the measured pin drives 20 pF with bulk at ground. A unit AC stimulus replaces the held sequence with the normalization for 1 V equivalent open-circuit noise. The reference drives the return of a second, identically loaded PDK instance with an ideal 1 V AC source. Only the resistive branch couples that drive to the measured pin. The check compares the **complex** voltage ratio on a 20-point-per-decade sweep from 10 kHz to 1 GHz and separately at the 200 MHz filter corner.

| Instance | Magnitude at 10 kHz | At 100 MHz | At 200 MHz | Maximum relative complex error vs reference | Deck / sweep / 200 MHz export SHA-256 prefixes |
|---|---:|---:|---:|---:|---|
| XRBIAS | 0.993970 | 9.06506 × 10⁻⁴ | 4.53253 × 10⁻⁴ | 1.02 × 10⁻¹¹ | `1d7888da3443338a` / `7993cef7b7fdc278` / `80e28c5b8246bf4a` |
| XRF | 0.610309 | 7.70434 × 10⁻⁵ | 3.85217 × 10⁻⁵ | 3.83 × 10⁻¹¹ | `579e5ae930ede577` / `c88cb14db3ab3fc4` / `2125327d337a0dc9` |

### Full-injection ring and bandwidth settings

Section 17's 60 µs full-source ring (`86ebf2fca6ba293b`), its window currents, fitted growth and runtime extrapolations used the former series voltage sources outside the three-terminal PDK models. The deterministic and motional-only controls contained neither injected resistor. The output-chain decks contained no resistor instances.

The three runs below used the same nominal fixture, seed 20261221, `tmax = T/40`, and 10 µs windows ending at 20, 30, 40, 50 and 60 µs. The simulator returns amperes. The section 17 table labelled the currents in µA, but the reproduced control values are in **nA**.

| Sources | Window RMS currents (nA) | Fitted rate (s⁻¹) | Wall time (s) | Deck SHA-256 prefix |
|---|---|---:|---:|---|
| Deterministic | 6.488, 6.765, 7.166, 7.591, 8.041 | +5,443.09 | 4.1 | `ae94869e0d1d554b` |
| Crystal only, 2.5 ns hold | 6.536, 6.811, 7.239, 7.684, 8.173 | +5,674.98 | 4.1 | `3295d308697e4429` |
| Crystal, MOS and parallel resistor sources, all at 2.5 ns | 4.990, 4.999, 5.234, 5.952, 6.507 | +7,054.50 | 230.2 | `2d895565f9a56098` |

The full-source `ss.txt` SHA-256 prefix is `d046769de85242fa`. The injected sources change the initial operating point and the measured trajectory. A fit over these five startup windows cannot establish growth-rate bias, settling, phase noise or jitter.

The deck builder rejects an injection rendered at 2.5 ns when the requested hold interval is 1.25 ns. Rebuilding it at 1.25 ns gives the same interval on every held card. A settling run can also omit the crystal source (`nt=None`) or put it in the isolated RC control. In either case the 47 connected injection sources remain active, the header reports `sources=devices,resistors` and their own `injection_nt`, and the DUT rows remain ineligible.

### Reproduce

Run the two transfer and modulation controls and the deck consistency tests from the repository root:

```sh
PDK_ROOT="$HOME/.ciel" PYTHONPATH=sim:sim/tests python3 -m unittest -v \
  test_benches.NoiseControlBenches.test_flicker_modulator_scales_every_pole \
  test_benches.DeviceNoiseBenches.test_resistor_johnson_transfer_through_jitter_band \
  test_noise.DutSourceInjection test_noise.OutputChainDeck
```

The following replaces the resistor and ring portion of section 17's recipe. It reads the committed stationary source map. The three ring runs and the bias probes produce their decks, logs and exports in separate directories.

```sh
PDK_ROOT="$HOME/.ciel" PYTHONPATH=sim python3 - <<'PY'
import json
from pathlib import Path
from harness import dut, noise

root = Path("sim/noise-qualification")
work = root / "_build" / "section18"
lines, fx = dut.load_dut(), dut.FIXTURES["N"]
op = noise.operating_point(dut.NOMINAL, fx, lines, ("vdd", "x1.nbias", "xin", "xout"), work / "op")
volts = {**op, "nbias": op["x1.nbias"]}
refs = {}
for r in noise.dut_resistors(lines):
    name = r["name"]
    resistance = noise.resistor_reference(r, dut.NOMINAL, 0.0, work / "ohms" / name)["resistance"]
    current = (volts[r["p"]] - volts[r["m"]]) / resistance
    refs[name] = noise.resistor_reference(r, dut.NOMINAL, current, work / name)
print(op, refs)
rb = refs["xrbias"]
print(noise.resistor_model_probe(rb["resistance"], rb["current"], 25.0, work / "probe"))

table = json.loads((root / "switching-sources.json").read_text())
resistances = {name: ref["resistance"] for name, ref in refs.items()}
inj = noise.dut_injection(table["devices"], lines, resistances, 25.0, 2.5e-9)
held = {"nt": 2.5e-9, "source": "held"}
for name, options in (("det", {}), ("motional", held), ("ring", {**held, "injection": inj})):
    print(name, noise.ring_growth(dut.NOMINAL, fx, lines, work / name, **options))
PY
```

## 19. The noise decks on the batch fleet: the `klt sim` deck-list path — 2026-12-22

This entry takes up the fleet path that sections 16 to 18 list among what remains unmeasured: the noise decks were not part of a `klt sim` request, and the settled noise-enabled runs of the whole candidate (hours per record) cannot be made on a shared worker. The harness now composes them for the fleet (`compose`, `klt_request`, `klt_requests`), runs and seals a request (`klt_sim`, `seal_report`) and reads it back (`collected_units`), the path is proven end to end on the local backend, the batch requests validate by dry run, and two fleet submissions were refused for capacity. The DUT PHASE-NOISE and PERIOD-JITTER rows remain `incomplete`: no noise-enabled run of the candidate was made in this entry. ngspice-47 (build dated 2026-12-07), klt 0.10.11.dev254+gbac42b3ebdb9, `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` at `c3967e2` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`), one local unit on a host at load averages of 4 to 12.

### What the fleet path is

`klt sim` runs a request carrying a `decks` list verbatim: each deck in an isolated directory under `ngspice -b`, its stdout and stderr captured, and the files it declares reported present or missing; nothing is composed, graded or rewritten, and the deck's `$PDK_ROOT/...` includes are left to the executing host (klt sim documentation, "Pre-composed decks"). That is the transport the generated decks need, since their evidence is minted from the raw exports by `settling_result`, `phase_row` and `jitter_row`. `compose` writes each deck as `<id>.spice` with the `wrdata` files it writes (`deck_outputs`) and its timeout; `klt_request` builds the request with the engine pinned to `sim/toolchain.json`'s ngspice major (`engine_version`), the worker's PDK revision graded against the submitting host's install on collection (`require_pdk_match`), and on `batch` the `simlong` profile (a 7200 s whole-job ceiling against the default profile's 3600 s), `capacity_wait_s` of 600 s and `job_ceiling_check: "enforce"`. A deck whose own timeout cannot fit under the ceiling is refused by `klt_requests` before anything is written: it cannot run on the fleet as one unit. `klt_requests` takes the ceiling from the selected `image_profile` (3600 s for `sim`, 7200 s for `simlong`) and counts the fleet's 120 s against it. A caller's `reserve_s` may add to those 120 s and is refused below them, because the fleet adds them whatever the caller budgets: two 1750 s decks are 3620 s against the 3600 s of `sim` and are two requests.

`klt_sim` runs a request and seals its report in the same step (`seal_report`). klt's report names each unit's files and not their content, and a later run into the same directory replaces those files and the runner's `unit.json` under a report that can be the same document: the same deck with a different included file reports the same `deck_sha256`, and the durations are rounded (klayout-tools#10397). So the SHA-256 of every declared output and of both engine streams is taken once, when the run returns, into a `manifest` on each unit of the report, which is also written beside klt's own as `sealed-report.json`. A passed unit is sealed only when the runner's `unit.json` names the composed deck and the reported run and its recorded output hashes match the files. An output directory takes one execution: `klt_sim` refuses one that already holds a sealed run before klt starts, and a directory is sealed once. `collected_units` reads a sealed report back and holds every file it reads to that manifest: it refuses a unit whose executed SHA-256 differs from the deck on disk, a unit that ran and whose report carries no manifest, and an output or stream whose bytes differ from the manifest, whatever the `unit.json` beside it now says. A unit that did not pass keeps its diagnostics and claims no output; one that never ran claims no log either. What the seal cannot cover is the interval before it: a report sealed by hand after another run has come back into its directory under an identical report takes that run's files, and only the runner can close that (klayout-tools#10397). `klt_sim` leaves no step of its own in that interval.

### Local backend: the same bytes as `ngspice -b`

The reference deck is the candidate at nominal N with the held motional source (`dut_noise_deck`, `NT` = 2.5 ns, 200 µs, `T/100`, 100 export samples per cycle), run once by `run_deck` and once as a one-deck request over `klt sim --backend local` on the same host.

| Run | Wall time (s) | Deck SHA-256 | `clk.txt` SHA-256 |
|---|---:|---|---|
| `run_deck` (`ngspice -b`) | 43.2 | `3901202d40a51539c9419590e00c20f2632342be840402cd2f0fd04ee5521445` | `784cb884582e468f05b5ec14f9bd170fbd3da027dba5df25c654aed4b22c9e02` |
| `klt sim --backend local` | 36.5 (unit 36.511) | `3901202d40a51539…` (reported) | `784cb884582e468f…` |

The unit reports `status: pass`, `exit_code` 0, `engine_version` 47 and no missing output; its `host_resolved` lists the four `$PDK_ROOT/gf180mcuD/libs.tech/ngspice/…` includes, the form the fleet runner expands against its own install. The report's `environment` carries `klt_version` 0.10.11.dev254+gbac42b3ebdb9, `max_workers` 1 and `engine_host: local`. The difference in wall time is the host load. The hermetic control `test_benches.KltDeckListBenches` runs the Johnson deck both ways and holds the two `ktc.txt` files byte-identical (about a second).

### Batch backend: validated by dry run, refused for capacity

The same deck as a `batch` request passes `klt sim --dry-run` with `status: valid`: one staged deck (`sha-3901202d40a51539-ref_200us_t100.spice`), the deck's 900 s timeout (a serial bound of 1020 s), `capacity: spot`, and the warning that the `engine_version` pin is compared when the job is collected. Two blocking submissions with `--wait-for-capacity 600` were refused before any instance started:

| Submission (UTC) | Job id | Result |
|---|---|---|
| 2026-12-22 10:48 | `klt-sim-38f3818192cb` | `batch_no_capacity` |
| 2026-12-22 11:01 | `klt-sim-43fbc59df73a` | `batch_no_capacity` |

Both refusals read: `288 vCPU already running + 1 instance(s) of up to 32 vCPU exceeds BATCH_MAX_VCPU=224, and only 0 type(s) fit the -64 vCPU left (floor 2) — the spot quota is shared with ci-spot (batch-fleet.md §vCPU budget) (capacity wait budget of 600s exhausted after 6 launch attempt(s))`. Nothing was computed and no output exists; the request is not changed by the refusal and is resubmitted as it stands. The fleet run of this deck, and with it the comparison of a fleet export with the local `clk.txt` above, is unmeasured.

### The whole-job ceiling and the split that does not split

The fleet assesses a deck list as one job at the sum of its deck timeouts plus the 120 s runner reserve. The chain grid below (six decks of timeouts 400, 800 and four of 1500 s; bound 7320 s) is refused before any upload with `batch_job_ceiling_exceeded`, and the refusal is the same with `batch.job_ceiling_check: "split"` in the request, with `--max-units-per-job 3` and with `--max-units-per-job 1`. The message sizes the list as `options.timeout_s 7200s x 1 units + 120s` and ends `No remote.hosts value fits: a single unit's bound exceeds the ceiling`: the assessment does not see the slices, so a list longer than one job cannot be split on this client (klt 0.10.11; filed as klayout-tools#10375). The same six decks as two request files — five decks, bound 5820 s, and one deck, bound 1620 s — each pass `--dry-run` with `status: valid`. `klt_requests` packs decks into such groups and the caller submits them with `--batch-set`, each member its own job.

### The chain grid, composed for the fleet

`check_export_grid` requires the maximum solver step to be at most the export step, so a deck cannot export finer than its own `tmax`: the export floor at each timestep is the timestep, and the "`T/100` at 200 samples per cycle" cell that section 17's reading 4 suggests is not a deck. The valid cells are `T/100` at 100, `T/200` at 100 and 200, and `T/400` at 100, 200 and 400 samples per cycle. The six stationary decks of 5,000 periods are composed from the committed source table (`switching-sources.json`), the section 18 resistances and the section 14 drive, which this entry regenerated: the `T/40` 6 ms trajectory took 552 s and reproduces sections 14 and 17 (deck `16790a705ab87b9c`, `ss.txt` `e53381f9bee519e0`, `nodes.txt` `be53d9444078fb86`); its last 40 samples of `xout` run 0.6955 to 3.0010 V over 41.667 ns. The two `T/200` decks carry section 17's deck hashes (`05d16fe054400fcf`, `315a447bcd021c7e`).

| Deck | Hold (ns) | Deck SHA-256 (first 16) | Timeout (s) | Section 17 reading at 10,050 / 5,000 periods, filtered (ps) |
|---|---:|---|---:|---|
| `chain_t100_x100` | 2.5 | `0e8428d8a2b2ff26` | 400 | 3.8280 / — |
| `chain_t200_x100` | 1.25 | `05d16fe054400fcf` | 800 | 2.1099 / 2.118 |
| `chain_t200_x200` | 1.25 | `315a447bcd021c7e` | 1500 | — / 2.378 |
| `chain_t400_x100` | 0.625 | `30ccece29e7755e5` | 1500 | 2.5147 / — |
| `chain_t400_x200` | 0.625 | `c0448c02ad82ac97` | 1500 | — |
| `chain_t400_x400` | 0.625 | `19b29e5c9db34e88` | 1500 | — |

Read together at one record length, the grid is the timestep-and-export comparison that section 17 could not settle: no two of its readings at 10,050 periods were within 5 %. The drive is committed as `chain-drive.json`, and `chain_grid.py` rebuilds the six decks from it and the source table, checks the six hashes above, writes the request members `_build/fleet/batch-grid/decks/request-0.json` (the first five decks) and `request-1.json` (`chain_t400_x400`) and dry-runs each. They were not submitted: the fleet refused the one-deck request above for capacity twice, and the grid was not run locally.

### Reproduce

From the repository root with ngspice-47 and `klt` on `PATH` and `PDK_ROOT` at the pinned install. The local reference pair takes about 80 s and the dry run seconds. Each execution writes its own directory under `_build/fleet`. The command exits non-zero, with the unit's diagnostics, unless the local unit passes, its `clk.txt` has the SHA-256 of the direct run's, and the batch request dry-runs `valid`; a failure of klt itself raises with what it printed.

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
import json, time
from pathlib import Path
from harness import dut, noise

build = Path("sim/noise-qualification/_build/fleet") / time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
unit_id = "ref_200us_t100"
deck = noise.dut_noise_deck(dut.NOMINAL, dut.FIXTURES["N"], dut.load_dut(), 2.5e-9, 200e-6, source="held")
t0 = time.time()
path, _ = noise.run_deck(deck, build / "ref", "ref", 1800)
direct = noise._sha256(build / "ref" / "clk.txt")
print("run_deck", round(time.time() - t0, 1), noise._sha256(path), direct)
units = noise.compose(build / "decks", {unit_id: (deck, 900.0)})

def request(backend):
    path = build / "decks" / f"{backend}.json"
    path.write_text(json.dumps(noise.klt_request(units, backend=backend), indent=1) + "\n")
    return path

report = noise.klt_sim(request("local"), build / "local", "--backend", "local")
unit = noise.collected_units(report, build / "local", build / "decks")[unit_id]
if unit["status"] != "pass":
    raise SystemExit(f"local unit {unit['status']}: {unit.get('diagnostics')}\n{unit['log'][-2000:]}")
print("local", report["status"], unit["duration_s"], unit["deck_sha256"], unit["files"], unit.get("host_resolved"))
if unit["files"].get("clk.txt") != direct:
    raise SystemExit(f"local clk.txt {unit['files'].get('clk.txt')} differs from the direct run's {direct}")
plan = noise.klt_sim(request("batch"), build / "batch", "--backend", "batch", "--dry-run", "--wait-for-capacity", "600")
print("batch", plan.get("status"), [f["name"] for f in plan.get("staged_files", [])])
if not plan.get("dry_run") or plan.get("status") != "valid":
    raise SystemExit(f"batch dry run is not valid: {plan}")
PYCODE
```

The batch call without `--dry-run`, into a directory of its own, is the submission of the table above. The chain grid's requests are composed and dry-run with:

```sh
PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/chain_grid.py
```

It exits non-zero unless both members dry-run `valid`, writes the two members and submits nothing; they are submitted together with `klt sim --backend batch --batch-set <dir>/request-0.json <dir>/request-1.json --wait-for-capacity 600 -o <out>`. Each member's report then comes back in its own directory (`<out>/request-0` and `<out>/request-1`; klt sim documentation, "Submitting a set of requests") and is sealed there with `seal_report` as the set returns, before anything else is run into `<out>`. The drive is the last 40 samples of `n_xout` in the section 14 `T/40` trajectory (about 10 min to regenerate with that section's recipe; `chain-drive.json` records the trajectory's deck and export hashes). `PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.KltDeckList` runs the hermetic checks (the composed units and their refusals, the request's pins and profile, the packing under the ceiling and never under less than the fleet's reserve, the seal and its refusals, a rerun into a sealed directory refused under an identical report, the runner's one execution per directory, the collected report bound to the composed bytes); `test_benches.KltDeckListBenches` runs the local control and the same rerun through klt itself: one deck run twice into one directory with only an included file changed, where klt's two unit reports differ in nothing but the duration.

### What remains unmeasured (supersedes section 18)

A fleet run of any noise deck: both submissions were refused for capacity (`batch_no_capacity`, 288 vCPU running against the 224 vCPU budget), so the fleet's engine, PDK stamp and instance speed against the local record are unmeasured, and the seal of a collected report (`klt_sim`, `seal_report`) has been taken on local-backend runs only; the one-deck request and the chain grid are composed and dry-run valid. The chain grid itself: the six stationary decks at 5,000 periods, and whether any timestep and export spacing bring its filtered period jitter within 5 % of the next. The settled noise-enabled runs of the whole candidate remain unrun: the deck with every held source costs about 1.8 s per µs at `T/40` locally (section 17), so 6 ms is about 3 h there, beyond the fleet's 7200 s ceiling as one unit — it needs the cheaper source set of section 17 before any fleet path can carry it, and the 12 ms and 45 ms records more so. A split of a deck list by the fleet client (klayout-tools#10375). The +10 kHz level correction of every stream of a real deck, the end-to-end validation of the injected sources on the settled candidate, and both DUT rows.

## 20. The noise decks run on the fleet, the chain grid read, and a cheaper source set — 2026-12-22

This entry takes up three items of section 19's list: a fleet run of a noise deck, the chain grid, and the cheaper source set that the settled noise-enabled run of the candidate needs. The reference deck ran on the fleet and returned the bytes of the local run; the six chain cells ran there, with two more at `T/800` and a series at one hold interval that separates the timestep from the realization; the cost of the full-injection deck was profiled, and a cheaper form of the same sources (`summer="native"`, one pole per octave, 1 nV sections) was built, controlled and run on the whole candidate for 6 ms. The DUT PHASE-NOISE and PERIOD-JITTER rows remain `incomplete`: the injected sources are not validated end to end on the settled candidate, and the chain's filtered period jitter has not converged in the timestep. Submitting host: ngspice-47 (build dated 2026-11-13), klt 0.10.11.dev316+g8daa2870cf2d, PDK `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`. Fleet: `m6i.4xlarge` Spot instances, runner klt 0.10.0, ngspice-47 (build dated 2026-12-07), the same PDK stamp text (stamp SHA-256 `4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67`), profile `simlong`. `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`, unchanged since section 19). Local runs are one unit at a time on a shared host at load averages of 6 to 9.

### The reference deck on the fleet: the same bytes

Section 19's one-deck request (`ref_200us_t100`: the candidate at nominal N, held motional source, `NT` = 2.5 ns, 200 µs, `T/100`) was recomposed, carries the recorded deck SHA-256 and dry-runs `valid`. It was submitted with `klt sim --backend batch --submit-only --wait-for-capacity 600` and collected with `klt_sim(request, out, "--backend", "batch", "--attach", job_id)`, which seals the report as it returns.

| Run | Engine build | Unit time (s) | Deck SHA-256 | `clk.txt` SHA-256 |
|---|---|---:|---|---|
| `run_deck` on the submitting host | 2026-11-13 | 31.3 user, 76.9 wall | `3901202d40a51539c9419590e00c20f2632342be840402cd2f0fd04ee5521445` | `784cb884582e468f05b5ec14f9bd170fbd3da027dba5df25c654aed4b22c9e02` |
| Fleet, job `klt-sim-3e7ba4dd0239` | 2026-12-07 | 34.565 | `3901202d40a51539…` (reported) | `784cb884582e468f05b5ec14f9bd170fbd3da027dba5df25c654aed4b22c9e02` |

The unit reports `status: pass` and `exit_code` 0, and the export is byte-identical to the local one and to section 19's, across two builds of ngspice-47 and two hosts: the held sources are a function of time and the deck alone, as section 3 designed them. The fleet instance ran the deck at the speed of this host's one core (34.6 s against 31.3 s of CPU). The submission's first attempt (13:48 UTC, job `klt-sim-a738dbc281ec`) ended in `batch_launch_credentials` before any instance started and stays `pending` in the fleet's listing; the second, unchanged, was accepted at 13:56 and launched at 14:00:53.

### The chain grid on the fleet

`chain_grid.py` composes the six cells of section 19 with the recorded hashes, and two more at `T/800` (sources held 0.3125 ns; export at 200 and 400 samples per cycle) that this entry added when `T/400` did not settle the timestep. Two timeouts were raised before submission (`chain_t100_x100` 400 → 800 s, `chain_t200_x100` 800 → 1200 s; a timeout is not part of a deck) and the members were given a pool of five, so that a member's decks run side by side on its 16-vCPU instance. Member 0 (five decks) ran as job `klt-sim-570603db6daa` from 13:56:16 to 14:18:25 UTC, member 1 (`chain_t400_x400`) as `klt-sim-1f762a6fc32a` from 13:51:06 to 14:12:17 and the `T/800` pair as `klt-sim-d4fbbfa65319` from 14:23:44 to 15:00:03; every unit reports `pass` and `exit_code` 0. Each record is the last 5,000 nominal periods with the stationary sources; periods are read at VDD/2 as in section 17.

| Cell | Deck SHA-256 (first 16) | `jit.txt` SHA-256 (first 16) | Unit time on the fleet (s) | Raw RMS (ps) | Filtered RMS (ps) | Filtered adjacent differences (ps) |
|---|---|---|---:|---:|---:|---:|
| `chain_t100_x100` | `0e8428d8a2b2ff26` | `ddd2783d2f86a5f6` | 554.6 | 0.5543 | **3.8375** | 6.648 |
| `chain_t200_x100` | `05d16fe054400fcf` | `c3496e00c0363d74` | 765.3 | 0.6332 | **2.1179** | 3.680 |
| `chain_t200_x200` | `315a447bcd021c7e` | `21a63c5d1457c5ae` | 775.1 | 7.1084 | **2.3782** | 4.118 |
| `chain_t400_x100` | `30ccece29e7755e5` | `8082f5e0cc9c8c41` | 1221.4 | 0.6217 | **2.4940** | 4.315 |
| `chain_t400_x200` | `c0448c02ad82ac97` | `2c7ed1774ff3dc36` | 1301.7 | 5.0429 | **2.7672** | 4.785 |
| `chain_t400_x400` | `19b29e5c9db34e88` | `d101b8ad966f1964` | 1260.4 | 3.0914 | **2.6948** | 4.652 |
| `chain_t800_x200` | `4579461bd253d8c5` | `9a3e4e58cf32a8aa` | 2129.4 | 3.8325 | **2.1747** | 3.774 |
| `chain_t800_x400` | `cb5a82dc3833a489` | `8cd59e44639014cd` | 2166.5 | 2.4502 | **2.3389** | 4.062 |

The two `T/200` exports are the files section 17 produced locally (`c3496e00c0363d74`, `21a63c5d1457c5ae`), so those two readings are section 17's reading 4 again, from another host and another build. A record of 5,000 periods is under the 10,000 of the PERIOD-JITTER row, and `jitter_row` reports each `incomplete`; they are convergence readings of the chain alone, as in section 17. The `T/100` cell took 555 s on the fleet with four neighbours: at its first timeout of 400 s it would have been lost.

| Comparison | Filtered RMS (ps) | Change |
|---|---|---:|
| Timestep at 100 samples per cycle: `T/100` → `T/200` → `T/400` | 3.8375 → 2.1179 → 2.4940 | −44.8 %, then +17.8 % |
| Timestep at 200 samples per cycle: `T/200` → `T/400` | 2.3782 → 2.7672 | +16.4 % |
| Export at `T/200`: 100 → 200 samples per cycle | 2.1179 → 2.3782 | +12.3 % |
| Export at `T/400`: 100 → 200 → 400 samples per cycle | 2.4940 → 2.7672 → 2.6948 | +11.0 %, then −2.6 % |
| Timestep at 200 samples per cycle: `T/200` → `T/400` → `T/800` | 2.3782 → 2.7672 → 2.1747 | +16.4 %, then −21.4 % |
| Timestep at 400 samples per cycle: `T/400` → `T/800` | 2.6948 → 2.3389 | −13.2 % |
| Export at `T/800`: 200 → 400 samples per cycle | 2.1747 → 2.3389 | +7.6 % |

Readings:

1. **No pair of timesteps is within 5 %, through `T/800`.** At 200 samples per cycle the filtered reading goes 2.38, 2.77, 2.17 ps from `T/200` to `T/800` (+16.4 %, then −21.4 %), and at 400 samples per cycle 2.69, 2.34 ps (−13.2 %). The changes do not shrink and they alternate in sign, so no extrapolation is made.
2. **The export spacing agrees once and not twice.** At `T/400` the reading moves 2.6 % from 200 to 400 samples per cycle, the first pair of this deck inside the draft's 5 %; at `T/800` the same pair moves 7.6 %. The raw clock does not converge in the export at any step (0.62, 5.04 and 3.09 ps at `T/400`), which is why the row reads the filtered clock.
3. **From `T/200` on the readings scatter without a trend.** The seven cells at `T/200`, `T/400` and `T/800` lie between 2.12 and 2.77 ps, 13 % either side of their mean of 2.42 ps, in no order of step or export; only `T/100` (3.84 ps) stands apart. A cell of this grid halves the hold with the step: it doubles the noise bandwidth and draws another realization of every source, so two timesteps differ by a numerical error, by the bandwidth and by the statistics of a 5,000-period record at once. Within one record the standard deviations of the nine blocks of 500 periods already spread by 5 to 8 % either side (2.01 to 2.34 ps at `chain_t800_x200`, 2.57 to 2.91 at `chain_t400_x200`). The grid as section 19 composed it therefore cannot say which of the three the 13 to 21 % are.

### One hold at every step: the step alone moves the reading

`chain_grid.py` composes a second series in which every cell holds the sources 2.5 ns, the hold of the `T/100` cell (`batch-grid-hold`, cells named `…_h2500ps`): one sequence of every source at one bandwidth, a whole number of maximum steps per hold (6, 12, 24, 48), so that the solver's step and the export are all that differ between cells. Three cells ran as job `klt-sim-6c03abb857c8` (15:05:44 to 15:20:31 UTC) and the four, with `chain_t800_x200_h2500ps` added, as job `klt-sim-0bbe5f9f76af` (15:22:53 to 15:44:48 UTC), where the three repeated cells returned the bytes of their first run; every unit `pass`:

| Cell | Deck SHA-256 (first 16) | `jit.txt` SHA-256 (first 16) | Unit time on the fleet (s) | Raw RMS (ps) | Filtered RMS (ps) | Filtered adjacent differences (ps) |
|---|---|---|---:|---:|---:|---:|
| `chain_t100_x100` (the grid's cell) | `0e8428d8a2b2ff26` | `ddd2783d2f86a5f6` | 554.6 | 0.5543 | **3.8375** | 6.648 |
| `chain_t200_x100_h2500ps` | `c69cf21a223dde92` | `bf9734e57d6e509b` | 607.9 | 0.5608 | **2.7441** | 4.756 |
| `chain_t200_x200_h2500ps` | `30f47f8883cb8207` | `08a7af09c10048c4` | 616.2 | 7.0045 | **2.9357** | 5.090 |
| `chain_t400_x200_h2500ps` | `e60b12b1f28ee734` | `1a063f817d0c5c82` | 842.1 | 6.2054 | **2.0472** | 3.550 |
| `chain_t800_x200_h2500ps` | `eeb00eef6c42694f` | `1529198e720b8f09` | 1302.1 | 2.2509 | **1.1941** | 2.079 |

| Comparison at one hold of 2.5 ns | Filtered RMS (ps) | Change |
|---|---|---:|
| Timestep at 100 samples per cycle: `T/100` → `T/200` | 3.8375 → 2.7441 | −28.5 % |
| Timestep at 200 samples per cycle: `T/200` → `T/400` → `T/800` | 2.9357 → 2.0472 → 1.1941 | −30.3 %, then −41.7 % |
| Export at `T/200`: 100 → 200 samples per cycle | 2.7441 → 2.9357 | +7.0 % |

4. **The scatter is numerical, not the statistics of the record.** With the same sequence of every source at the same bandwidth, halving the step lowers the filtered period jitter by 28.5 %, by 30.3 % and then by 41.7 %: 3.84 ps at `T/100`, 1.19 ps at `T/800`. Nothing random differs between these cells, so more than two thirds of the `T/100` reading is timestep error, and the reading is not converged at `T/800`: it is still falling, and faster. The deterministic chain reads 0.0034 ps at every step (section 17), because its step pattern repeats with the drive; with sources in the deck the engine refines the step at every sample change, the pattern no longer repeats from one period to the next, and the timing error of an edge at a given step becomes a jitter. That mechanism is a conjecture this entry does not test.
5. **The hold moves the reading as well, and not in one direction.** At `T/200` the cells held 1.25 ns read 19 and 23 % below those held 2.5 ns (2.38 against 2.94 ps at 200 samples per cycle, 2.12 against 2.74 at 100); at `T/400` the cell held 0.625 ns reads 35 % above the one held 2.5 ns (2.77 against 2.05 ps). These pairs differ in realization, in bandwidth and in the number of steps per hold at once, so they do not separate the three; they show that the halved-step, doubled-bandwidth pair the draft asks for compares two things that both move.
6. **What the row can take from this.** No setting of this deck has given a filtered period jitter that the next finer setting confirms within 5 %. The readings at `T/200` and finer lie between 1.2 and 2.9 ps, 12 to 29 % of the draft's 10 ps limit in amplitude; the direction of the step error at one hold is downward, and the finest cell at that hold is the lowest reading of this deck (1.19 ps).

### Where the cost of the full-injection deck goes

Section 17 measured 1.8 s per µs for the deck with every held source at `T/40` and attributed it to the evaluation of the behavioural sources. `rusage all` after the transient counts the solver's accepted and rejected timepoints, and it gives a different first cause. The deck is `dut_settling_deck` over a 20 µs ring at `T/40` with the sources held `T/20` (2.083 ns, two steps); the variants change only the form of the 20 networks (CPU seconds of one local run each):

| Deck | Networks | CPU (s) | Accepted timepoints | Rejected timepoints | First-window current `irms_0` (nA) | Deck SHA-256 (first 16) |
|---|---|---:|---:|---:|---:|---|
| Deterministic | — | 1.3 | 19,265 | 10 | 6.488 | `644f963cfc1862a3` |
| White sources only (27 and the crystal's) | — | 2.6 | 19,269 | 11 | 4.168 | `49c63e7d2ca06a2f` |
| Section 18's form | behavioural sum, 3 poles per octave, 1 V | 81.9 | 102,480 | 40,590 | 4.955 | `9c160ccc738943e9` |
| | behavioural sum, 1 pole per octave, 1 V | 27.8 | 96,961 | 38,310 | 4.908 | `cc32a783d2fb0024` |
| | native sum, 3 poles per octave, 1 V | 50.4 | 102,332 | 40,462 | 4.989 | `c5dd73a2d9492864` |
| | native sum, 1 pole per octave, 1 V | 22.0 | 97,008 | 38,360 | 4.945 | `c5d129278b258a25` |
| | native sum, 1 pole per octave, 1 V, summing gains set to zero | 21.8 | 97,047 | 38,396 | 4.955 | `0e3ebcb0a3c14221` |
| | native sum, 3 poles per octave, 1 nV | 10.6 | 19,269 | 11 | 4.170 | `2907584a10524081` |
| The cheaper set | native sum, 1 pole per octave, 1 nV | 4.9 | 19,269 | 11 | 4.169 | `e07e2e96f59f2b59` |

1. **The timestep, first.** With the networks in the deck the solver takes five times the timepoints of the deterministic deck and rejects 28 % of its attempts; with the white sources alone it takes the deterministic count. The networks' RC sections are driven by a 1 V held sequence, and the engine's truncation-error test, which bounds the error of every capacitor relative to its charge and current above absolute floors (`chgtol`, `abstol`), refines the step at every sample change of 1,340 section capacitors. The sections are linear, so their level is free: at 1 nV (`level=FLICKER_LEVEL_QUIET`, the summing gains divided by the level) they sit under the floors, none ever fails the test, and the timepoint count returns to 19,269 with 11 rejections.
2. **The sum, second.** A behavioural sum of 67 section voltages is re-evaluated as an expression at every iteration; one linear voltage-controlled current source per section (`summer="native"`) stamps the same sum into the matrix (81.9 → 50.4 s at three poles per octave).
3. **The sections, third.** One pole per octave (`poles_per_octave=FLICKER_POLES_CHEAP`, 23 sections for 67) follows the law as closely (below) and costs a third to a half.

Together the deck takes 4.9 s where section 18's form takes 81.9 s: 17 times cheaper, 3.8 times the deterministic deck. The profile was first taken with the sources held 2.5 ns, the setting of sections 17 and 18 (62.8 s and 85,667 + 31,903 timepoints for section 18's form, 5.0 s and 19,268 + 11 for the cheaper set), and repeated at `T/20` when the third control below ruled 2.5 ns out for the quiet form at this step.

The first-window current is a property of the seed transient (section 17), not a noise reading, and it separates the decks in two groups: 4.91 to 4.99 nA with 1 V sections, 4.17 nA with 1 nV sections or none. The seventh row decides what the 19 % between them is: with the 1 V sections in the deck and their summed current switched off (every summing gain zero, so the deck's excitation is the white sources alone) the reading is 4.955 nA, the 1 V group's, not the white-only deck's 4.168. The difference is therefore the solver's step pattern acting on the candidate's own start-up at `T/40`, not a current the networks deliver: a deck that refines to a fifth of `T/40` integrates the seed transient differently from one that does not. Within a group the forms agree, to 1.6 % at 1 V (where the step pattern still differs from form to form) and to 0.03 % at 1 nV; the 1 nV decks are within 0.05 % of the white-only deck because the networks, whose slow sections start discharged, contribute nothing visible in the first 20 µs.

### The cheaper form is the same network: three controls

**The sum and the level are algebra.** `test_benches.NoiseControlBenches.test_native_summer_and_quiet_level_give_the_behavioural_current` puts three forms of one network on one sequence in one deck — behavioural at 1 V, native at 1 V, native at 1 nV — each into 1 Ω, so that they share the solver's timepoints: the three currents agree to 10⁻⁶ of the peak over 20 µs. With a modulator (`mod`, the cyclostationary chain of section 17) the native form sums the sections into a 1 Ω node and one behavioural source multiplies it by the modulator, in place of 67 products.

**One pole per octave follows the law as closely.** `flicker_ripple_db(…, poles_per_octave=…)` evaluates the analytic response of the sections, hold included, against `A/f^α` over 10 kHz to 5 MHz:

| `NT` (ns) | `α` | Worst deviation, 3 poles per octave (dB) | Worst deviation, 1 pole per octave (dB) |
|---:|---:|---:|---:|
| 2.5 | 0.95 | 0.697 | 0.569 |
| 2.5 | 1.12 | 0.409 | 0.366 |
| 1.25 | 0.95 | 0.772 | 0.677 |
| 1.25 | 1.12 | 0.429 | 0.368 |
| 0.625 | 0.95 | 0.789 | 0.700 |
| 0.625 | 1.12 | 0.440 | 0.383 |

The deviation is set by the hold's roll-off and the band edges, not by the pole spacing: 23 sections stay inside `FLICKER_RIPPLE_DB` (0.75 dB) at the three hold intervals, where 67 exceed it by up to 0.04 dB at 1.25 and 0.625 ns over this band.

**A quiet network is integrated at the deck's step, and the hold must be a whole number of steps.** Without the engine's refinement the staircase into the sections is sampled at the solver's timepoints and nothing else, so the question is what a fixed step does to it. `flicker_step_check` runs a network alone at `tstep = tmax`, exports the solver's own timepoints (no interpolation, fifteen digits) and compares the summed current with the closed-form response of the sections to the same held sequence (`flicker_network_reference`): the ratio of the two spectra (`level`) and the spectrum of their difference over the exact one (`error`), at 10 kHz, 100 kHz, 1 MHz and 5 MHz.

| Network | `tmax` | Steps per hold | Record | Accepted / rejected timepoints | Level (dB) at 10 k / 100 k / 1 M / 5 M | Error (dB) | Export SHA-256 (first 16) |
|---|---|---:|---:|---:|---|---|---|
| 1 nV, `α` 0.95, `NT` 2.5 ns, 1 pole per octave | `T/100` | 6 | 1 ms | 2,400,008 / 0 | +0.004 / +0.040 / −0.008 / −0.003 | −44.8 / −43.4 / −47.5 / −44.4 | `7ed977fac51a362e` |
| the same, `α` 1.12 | `T/100` | 6 | 1 ms | 2,400,008 / 0 | +0.004 / +0.040 / −0.008 / −0.003 | −44.7 / −43.4 / −47.5 / −44.4 | `350626eb6ece8f2a` |
| the same, `α` 0.95, 3 poles per octave | `T/100` | 6 | 1 ms | 2,400,008 / 0 | +0.004 / +0.040 / −0.008 / −0.003 | −44.8 / −43.4 / −47.5 / −44.4 | `75790e7ec8e85f07` |
| 1 nV, `α` 0.95, `NT` `T/20` (2.083 ns) | `T/40` | 2 | 1 ms | 960,008 / 0 | +0.015 / +0.025 / −0.011 / +0.003 | −46.5 / −46.8 / −50.7 / −40.9 | `cd9768bdd9270bc4` |
| 1 nV, `α` 0.95, `NT` 1.25 ns | `T/200` | 6 | 0.5 ms | 2,400,008 / 0 | — / −0.010 / +0.002 / −0.001 | — / −50.9 / −49.8 / −45.7 | `c68302f3a585c0ee` |
| 1 nV, `α` 0.95, `NT` 2.5 ns | `T/40` | 2.4 | 1 ms | 960,008 / 0 | −1.391 / −2.267 / +0.225 / +0.318 | −13.7 / −12.4 / −13.9 / −13.0 | `e4bd7e7d5df6378c` |
| 1 V, `α` 0.95, `NT` 2.5 ns | `T/40` | 2.4 | 0.2 ms | 413,567 / 128,195 | no uniform record | — | `9240fc0887c05279` |
| 1 V, `α` 0.95, `NT` 2.5 ns | `T/100` | 6 | 0.2 ms | 559,230 / 51,727 | no uniform record | — | `113f5c31a4d62aff` |

1. **At a whole number of steps per hold the fixed step delivers the network's power.** With 6 steps per hold, and with 2, the in-band level is within 0.04 dB of the closed form and no timepoint is rejected.
2. **At 2.4 steps per hold it delivers another sequence.** A sample then lasts two steps or three, in a fixed pattern. For durations of 2 and 3 steps in the ratio 3 : 2 the departure from the sequence has a relative power of var(d)/mean(d)² = 0.24/5.76, −13.8 dB, uncorrelated with it, and the level rises by 0.18 dB; the check reads an error of −12.4 to −13.9 dB at every frequency and a level of +0.23 and +0.32 dB where the record gives 19 and 99 segments (the −1.4 and −2.3 dB at 10 and 100 kHz are two segments of one realization carrying that uncorrelated component). The spectrum is still that of a noise source near the designed level, but it is no longer the sequence whose spectrum `sequence_level` calibrates stream by stream. A 2.5 ns hold at `T/40`, the setting of section 17's ring, is therefore not a setting for the quiet form. `hold_steps(nt, tmax)` returns the whole number of steps or refuses, and `Injection.check_step` applies it in `dut_noise_deck` and `dut_settling_deck` whenever the injection's level is not 1 V; at 1 V the engine refines the changes itself and any hold is admitted, as before. The held white sources carry no capacitor and are never refined either: those of the earlier `T/40` decks held 2.5 ns were sampled the same way, which no section measured.
3. **The error floor at 1 ms is two samples of the sequence, not the integration.** The three `T/100` rows have the same level and error to the last digit for two exponents and two pole densities, which an integration error of the sections could not: the difference is in the sequence that enters them. In the time domain it is a steady 2.0 % RMS (broadband, the ramp the solver puts on each sample change) except through holds 292,893 and 385,794, where it grows over the whole hold to the size of the signal and decays afterwards, as one different sample would. Those are two of the 400,000 samples of the record at which one of the four hash terms of `held_sample` lies within 6 × 10⁻⁶ of an integer (5.6 × 10⁻⁶ and 2.2 × 10⁻⁶), where a last-digit difference between the engine's and Python's evaluation of `sin` of a large argument puts the fractional part on opposite sides; the cause was not isolated further. A 0.2 ms record, which ends before the first of them, reads a level of 0.000 dB and an error of −84.9, −64.8 and −50.9 dB at 0.1, 1 and 5 MHz at `T/100` (480,008 timepoints, none rejected, export `2db542f47dd5b29d`): the error of a constant delay. So the Python `held_sample` reproduces the engine's sequence except at a few samples per million; the decks are unaffected (a deck's sequence is the engine's own, identical across the two builds of the first subsection), and a comparison of a long record with the Python reference has this floor.
4. **At 1 V the engine refines and the record is not uniform.** A third and a tenth of the attempts are rejected, as in the cost table.

`test_benches.NoiseControlBenches.test_quiet_network_integrates_at_the_decks_step` holds the three behaviours on 50 µs records: 6 steps per hold with no rejection, level within 0.05 dB and error under −40 dB; 1 V with more than a thousand rejections in 10 µs; 2.4 steps per hold with an error above −25 dB.

### The whole candidate with the cheaper set

`dut_injection(…, summer="native", poles_per_octave=FLICKER_POLES_CHEAP, level=FLICKER_LEVEL_QUIET)` gives the same 47 sources — streams, shifts, levels, exponents — as section 18's injection in the cheaper form; the deck's metadata line records the three settings, and the defaults leave the earlier decks unchanged (the chain cells still compose to their recorded hashes, which `test_noise.OutputChainDeck` now holds). A first local run of `dut_settling_deck` with it (0.5 ms after power-up, `T/40`, `NT` = 2.5 ns, made before control 2 above and so at 2.4 steps per hold) took 176 s of CPU, 0.35 s per µs against section 17's 1.8: the windows of the motional current read 4.67, 11.4, 20.1, 37.7 and 65.3 nA at 0.1 to 0.5 ms, growing at 5,496 s⁻¹ over the last pair against the deterministic +5,443 s⁻¹. At that cost 6 ms was estimated at about 35 min at `T/40` and about 90 min at `T/100`, inside the fleet's 7200 s ceiling as one unit, where section 19 found the 3 h of the old form outside it; the next subsection measures it.

### The candidate with every source, 6 ms on the fleet

`dut_settling_deck(dut.NOMINAL, FIXTURES["N"], load_dut(), 6e-3, 6e-3 + 0.12e-3, settling_windows(6e-3, 1e-3, N), nt=…, tmax_per_cycle=…, jit_cycles=10050, source="held", jitter_filter="deck", injection=…)` with the cheaper set: the crystal's held motional source and the 47 sources of the instances and resistors, 6 ms enabled, the last 10,000 CLK_OUT periods in `jit.txt` behind the 200 MHz measurement filter. Two decks were submitted, each as a one-deck request:

| Deck | Step, hold | Deck SHA-256 | Job | Unit |
|---|---|---|---|---|
| `dut_t40_6ms_h2` | `T/40`, `T/20` (2 steps per hold) | `0408866fe3d5a16dca96fa3f30275ab932f6fa17cc7101e63b2b65a181710249` | `klt-sim-e73c28472be7`, 14:39:22 to 15:30:38 UTC | `pass`, `exit_code` 0, 3064.3 s |
| `dut_t100_6ms` | `T/100`, 2.5 ns (6 steps per hold) | `fd446cbce42419b66019e555ff4569ea2b1aa2c53f824046bda3f9fae43036e0` | `klt-sim-44e53ea9bc42`, 14:00:44 to 15:34:49 UTC | `pass`, `exit_code` 0, 5613.6 s |

The `T/40` run (`ss.txt` `19fc31ce463cc086…`, `jit.txt` `67f6ec08ea6a401b…`), read by `settling_result`, beside the deterministic `T/40` deck with the same filter (sections 13 and 16):

| Quantity | Deterministic, 6 ms (section 13) | Every source, 6 ms (this entry) |
|---|---|---|
| Swing and motional RMS current in the 1 ms windows, 1 to 6 ms | — | 0.009, 0.699, 3.647, 4.549, 4.626, 4.630 V; 0.0014, 0.396, 2.148, 2.684, 2.730, 2.732 mA |
| Mean swing Vpp (V), window 1 / window 2 | 4.623547 / 4.623615 | 4.623562 / 4.623307 |
| Mean motional RMS current (A) | 2.726287 × 10⁻³ / 2.726380 × 10⁻³ | 2.726494 × 10⁻³ / 2.726260 × 10⁻³ |
| Adjacent-window change, swing / current / period | 1.5 × 10⁻⁵ / 3.4 × 10⁻⁵ / −15.4 ppm | −5.5 × 10⁻⁵ / −8.6 × 10⁻⁵ / −16.7 ppm |
| `dut.stability` | not settled (period) | not settled (period) |
| Feed current | — | 420.5 µA |
| CLK_OUT period RMS over 10,000 periods, raw / filtered (ps) | 409.0 / 399.4 | 389.5 / 377.5 |
| Adjacent-period differences, raw / filtered (ps) | — | 693.8 / 670.8 |

1. **The candidate runs to its settled swing with every source in the deck, inside one fleet job.** The amplitude and the motional current reach the deterministic deck's values (4.6233 V against 4.6235 V, 2.7263 mA against 2.7263 mA) and their adjacent-window changes are under 10⁻⁴; the period is not settled at 6 ms, as in every 6 ms deck of this record (0.03 ppm at 12 ms, section 11). The run took 3064 s, 0.50 s per µs: the settled, large-signal candidate costs more per µs than the 0.35 s of its first 0.5 ms, and the estimate made from the start-up was 30 % low.
2. **At `T/40` the period reading is the step, not the noise.** 377.5 ps filtered is the numerical wander of the deterministic `T/40` deck (399.4 ps, section 16), over a hundred times the chain's own jitter; the reading says nothing about the candidate's jitter. This deck is a cost and settling measurement.
The `T/100` run (`ss.txt` `4a9ebc24cfb29bcc…`, `jit.txt` `b15ded591df6119a…`) beside the deterministic `T/100` deck with the same filter (sections 15 and 16):

| Quantity | Deterministic, 6 ms (section 15) | Every source, 6 ms (this entry) |
|---|---|---|
| Swing and motional RMS current in the 1 ms windows, 1 to 6 ms | — | 0.009, 0.696, 3.654, 4.553, 4.628, 4.633 V; 0.0014, 0.394, 2.155, 2.691, 2.736, 2.738 mA |
| Mean swing Vpp (V), window 1 / window 2 | — | 4.630946 / 4.631039 |
| Mean motional RMS current (A) | — | 2.732297 × 10⁻³ / 2.732339 × 10⁻³ |
| Adjacent-window change, swing / current / period | −8.5 × 10⁻⁶ / −4.2 × 10⁻⁷ / −42.2 ppm | 2.0 × 10⁻⁵ / 1.5 × 10⁻⁵ / +38.9 ppm |
| `dut.stability` | not settled (period) | not settled (period) |
| Feed current | 401.0 µA | 401.8 µA |
| CLK_OUT period RMS over 10,000 periods, raw / filtered (ps) | 12.87 / 4.87 | **93.59 / 53.81** |
| Adjacent-period differences, raw / filtered (ps) | 1.41 / 0.74 | 148.44 / 84.31 |
| Standard deviation of the filtered periods over blocks of 500 (ps) | — | 39.0 to 73.2; block means within 0.73 ps |

3. **`T/100` fits one job, narrowly.** The run took 5614 s of its 6600 s timeout, 0.92 s per µs and 1.8 times the `T/40` deck. The same record at `T/200` would be about twice that, beyond the fleet's 7200 s ceiling as one unit.
4. **The `T/100` period reading is 53.8 ps filtered, and this entry cannot say what it is.** It is eleven times the deterministic deck's wander at this step, fourteen times the output chain alone with its sources at this step (3.84 ps), and five times the draft's 10 ps limit. It is fast: the adjacent-period differences are 1.57 times the period RMS (√2 for independent periods, √3 for independent edges), the block means stay within 0.73 ps, and the block standard deviations spread from 39 to 73 ps. The deterministic deck's 4.87 ps is slow wander (0.74 ps between adjacent periods), so the two records are of different kinds. It is not a reading of the candidate's jitter, for two measured reasons and one open one:
   - *The export.* `dut_settling_deck` exports `jit.txt` at 40 samples per cycle, and the candidate's period is not the nominal one, so the export grid slides through the edge. The chain's fine record shows what that costs: `chain_t400_x400` (3.09 / 2.69 ps raw / filtered at 400 samples per cycle) resampled by linear interpolation to a grid of 41.680 ns / 40 reads 27.5 / 5.85 ps, and to exactly `T/40` 0.03 / 4.04 ps; the same resampling to exactly `T/100` reads 0.62 / 2.49 ps, the `chain_t400_x100` cell, which validates it. A sliding 40-per-cycle export alone multiplies the raw reading by nine and the filtered one by two. `filter_agreement` says the same of this record: the deck's filter and the digital filter of the raw export differ by 160 ps RMS.
   - *The step.* At one hold the chain's own reading falls from 3.84 ps at `T/100` to 1.19 ps at `T/800` (above), so more than two thirds of it at `T/100` is step error; nothing bounds the step error of the whole candidate at `T/100` once its sources break the repeating step pattern, and the deterministic baseline does not (section 17).
   - *Open.* The export and the chain's step error account for a few picoseconds of the filtered reading, not for 54. Whether the rest is a step error of the sustaining loop at `T/100`, a property of the injected sources, or jitter of the candidate is not known: it needs the same deck at a finer step and a finer export, and `T/200` does not fit one fleet job.

The rows stay `incomplete` for reasons that this entry does not remove: the injected sources are not validated end to end against the AC noise of the settled candidate (criterion 3), neither the chain's nor the candidate's period reading is converged in the timestep or the export, and the candidate's period is not settled at 6 ms. `jitter_row` reports both records `incomplete`.

### Fleet operation: what went wrong, and what it cost

1. **A credentials failure at launch.** The first submission of the reference deck failed with `batch_launch_credentials` (an instance-metadata timeout on the submitting host) before any instance started; its job record `klt-sim-a738dbc281ec` stays `pending`. Resubmitting unchanged worked.
2. **A running deck list reports no progress, and it was misread here.** `klt sim --job-status` on a deck-list job shows `running`, `executing`, and an `updated_at` three to twenty seconds after launch until the job ends (klayout-tools#9712; fleet runner 0.10.0). Twenty minutes into the two grid jobs this entry took that for a hang of the pool of five and resubmitted both members at a pool of two. It was wrong: both first jobs completed (22 min 9 s and 21 min 11 s). The five-deck resubmission (`klt-sim-b282c7727a5e`) was stopped while it waited for capacity and never launched; the one-deck resubmission (`klt-sim-9bf5ad9e8131`) had launched and was left to finish as a repeat of `chain_t400_x400` on a second instance: its `jit.txt` is byte-identical to the first run's (`d101b8ad966f1964`, 1288.8 s against 1260.4 s).
3. **A cancelled job keeps its instance.** A `T/40` candidate deck with a 2.5 ns hold was submitted (`klt-sim-fc0bee11cc51`) before control 2 showed that setting unusable, and cancelled within two minutes of its launch. `klt sim --cancel` marked the job `cancelled` and warned that it could not terminate the instance from this host; the instance kept its 16 vCPU of the `simlong` slice until the unit ended (klayout-tools#9724, a documented limit) and was still listed 33 minutes after the cancel. No output of that job is used.
4. **The `simlong` slice is 64 vCPU.** With four 16-vCPU jobs of this entry running, the next submission waited out its 600 s and was refused with `batch_no_capacity` (`64 vCPU already running in the simlong slice … exceeds the simlong slice BATCH_SIMLONG_MAX_VCPU=64`); it was refused once more and accepted on the third attempt, 32 minutes after the first, when a job ended. Four concurrent jobs is the width of this path, and the cancelled job of item 3 held one of the four throughout.

### Reproduce

From the repository root with ngspice-47 and `klt` on `PATH` and `PDK_ROOT` at the pinned install. The fleet steps submit and return; a job is collected, and sealed, by attaching to its id.

```sh
# Compose and dry-run the grid members (six cells of section 19, two at T/800, four at one hold), then submit one:
PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/chain_grid.py
PDK_ROOT=$HOME/.ciel klt sim sim/noise-qualification/_build/fleet/batch-grid/decks/request-0.json \
    --backend batch --submit-only --wait-for-capacity 600 --format json -o <receipt-dir>
```

```sh
# Collect a finished job into a new directory and read its chain cells:
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <request.json> <job-id> <out-dir> <<'PYCODE'
import sys
from pathlib import Path
from harness import dut, noise

request, job, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
report = noise.klt_sim(request, out, "--backend", "batch", "--attach", job)
level = 0.5 * dut.NOMINAL.vdd
for name, unit in noise.collected_units(report, out, request.parent).items():
    print(name, unit["status"], unit.get("duration_s"), unit["deck_sha256"], unit["files"])
    if unit["status"] != "pass" or "jit.txt" not in unit["files"] or not name.startswith("chain_"):
        continue
    deck = (request.parent / f"{name}.spice").read_text()
    t, (raw, filtered) = noise.parse_wrdata(out / name / "jit.txt")
    for label, y in (("raw", raw), ("filtered", filtered)):
        wander = noise.period_wander(noise.crossings(t, y, level, rising=True))
        print(" ", label, noise.jitter_row(t, y, deck, level)["rms_ps"], wander["adjacent_difference_rms_ps"])
PYCODE
```

```sh
# The cost table (about 4 min of CPU), the step checks (about 10 min) and the candidate decks:
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
import dataclasses, json, os, re, subprocess
from pathlib import Path
from harness import dut, noise

build = Path("sim/noise-qualification/_build/s20")
lines, fx = dut.load_dut(), dut.FIXTURES["N"]
table = json.loads(Path("sim/noise-qualification/switching-sources.json").read_text())
res = {"xrbias": 87768.778854, "xrf": 1030678.919}
cycle = fx.t_cycle
hold = cycle / 20

def injection(nt=hold, **form):
    return noise.dut_injection(table["devices"], lines, res, dut.NOMINAL.temp_c, nt, **form)

cheap = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
old, nat1 = injection(), injection(summer="native", poles_per_octave=1)
white = dataclasses.replace(old, lines=tuple(l for l in old.lines if l.startswith("Bw")))
# The 1 V sections stay in the deck and their summed current is switched off.
mute = dataclasses.replace(nat1, lines=tuple(" ".join(l.split()[:-1] + ["0"]) if l.startswith("G") else l
                                             for l in nat1.lines))
t_en = 20.0025e-6
windows = noise.settling_windows(t_en, 10e-6, fx, 240)
for name, inj in (("det", None), ("white", white), ("old", old), ("beh1", injection(poles_per_octave=1)),
                  ("nat3", injection(summer="native")), ("nat1", nat1), ("mute1", mute),
                  ("quiet3", injection(summer="native", level=noise.FLICKER_LEVEL_QUIET)), ("quiet1", injection(**cheap))):
    deck = noise.dut_settling_deck(dut.NOMINAL, fx, lines, t_en, t_en + 2.0 * dut.T_RAMP, windows,
                                   hold if inj else None, 40, 0, noise.SEED, "held" if inj else "trnoise", 0, False,
                                   injection=inj)
    deck = re.sub(r"^(tran .*)$", r"\1\nrusage all", deck, count=1, flags=re.M)
    work = build / "prof" / name
    work.mkdir(parents=True, exist_ok=True)
    (work / "ring.sp").write_text(deck)
    before = os.times()
    log = subprocess.run(["ngspice", "-b", "ring.sp"], cwd=work, capture_output=True, text=True, check=True).stdout
    print(name, round(os.times().children_user - before.children_user, 1), noise.transient_points(log),
          dut.parse_measures(log).get("irms_0"), noise.hashlib.sha256(deck.encode()).hexdigest()[:16])

for alpha, nt, per_cycle, level, poles, t_end in (
        (0.95, 2.5e-9, 100, 1e-9, 1, 1e-3), (1.12, 2.5e-9, 100, 1e-9, 1, 1e-3), (0.95, 2.5e-9, 100, 1e-9, 3, 1e-3),
        (0.95, hold, 40, 1e-9, 1, 1e-3), (0.95, 1.25e-9, 200, 1e-9, 1, 0.5e-3), (0.95, 2.5e-9, 40, 1e-9, 1, 1e-3),
        (0.95, 2.5e-9, 40, 1.0, 1, 0.2e-3), (0.95, 2.5e-9, 100, 1.0, 1, 0.2e-3), (0.95, 2.5e-9, 100, 1e-9, 1, 0.2e-3)):
    row = noise.flicker_step_check(1e-17, alpha, nt, cycle / per_cycle, t_end,
                                   build / "step" / f"{alpha}_{nt}_{per_cycle}_{level}_{poles}_{t_end}",
                                   [1e4, 1e5, 1e6, 5e6], level=level, per_octave=poles)
    print(alpha, nt, per_cycle, level, poles, t_end, row["timepoints"], row["uniform_points"],
          {f: (round(r["level_db"], 3), round(r["error_db"], 1)) for f, r in row["readings"].items()},
          row["export_sha256"][:16])

for name, per_cycle, nt, timeout in (("dut_t40_6ms_h2", 40, hold, 5400.0), ("dut_t100_6ms", 100, 2.5e-9, 6600.0)):
    # The end time is the sum as written (0.0061200000000000004), the form the submitted decks carry.
    deck = noise.dut_settling_deck(dut.NOMINAL, fx, lines, 6e-3, 6e-3 + 0.12e-3, noise.settling_windows(6e-3, 1e-3, fx),
                                   nt=nt, tmax_per_cycle=per_cycle, jit_cycles=noise.JIT_CYCLES, source="held",
                                   jitter_filter="deck", injection=injection(nt, **cheap))
    units = noise.compose(build / "dut" / name / "decks", {name: (deck, timeout)})
    (request,) = noise.klt_requests(units)
    path = build / "dut" / name / "decks" / "batch.json"
    path.write_text(json.dumps(request, indent=1) + "\n")
    plan = noise.klt_sim(path, build / "dut" / name / "dry", "--backend", "batch", "--dry-run")
    print(name, noise.hashlib.sha256(deck.encode()).hexdigest(), plan.get("status"))
PYCODE
```

The export control of the candidate's `T/100` reading resamples a collected chain record onto a coarser grid (seconds):

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <collected-dir>/chain_t400_x400/jit.txt <<'PYCODE'
import sys
from harness import dut, noise

level, cycle = 0.5 * dut.NOMINAL.vdd, dut.FIXTURES["N"].t_cycle
t, (raw, filtered) = noise.parse_wrdata(sys.argv[1])

def resample(y, step):
    out_t, out_y, k, x = [], [], 0, t[0]
    while x <= t[-1]:
        while k + 2 < len(t) and t[k + 1] < x:
            k += 1
        out_t.append(x)
        out_y.append(y[k] + (x - t[k]) / (t[k + 1] - t[k]) * (y[k + 1] - y[k]))
        x += step
    return out_t, out_y

for label, step in (("T/40", cycle / 40), ("41.680 ns / 40", 41.680e-9 / 40), ("T/100", cycle / 100)):
    print(label, [noise.period_wander(noise.crossings(*resample(y, step), level, rising=True))["rms_ps"]
                  for y in (raw, filtered)])
PYCODE
```

A collected candidate run is read with `noise.settling_result(unit["log"], out / name, deck, dut.NOMINAL, fx)`. `PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.CheaperSourceSet` runs the hermetic checks of this entry (the native summer's cards with and without a modulator, the level's scaling, the pole density, the closed-form reference against a direct integration, `hold_steps`, the solver-point export and its accounting, the cheaper injection and its step guard), and `test_benches.NoiseControlBenches` the two engine controls above.

### What remains unmeasured (supersedes section 19)

A timestep at which the filtered period jitter of the output chain is confirmed by the next finer one: at one 2.5 ns hold the step alone lowers the reading by 28.5 %, 30.3 % and 41.7 % per halving down to `T/800` (1.19 ps) without flattening, and the cells that halve the hold with the step scatter between 2.1 and 2.8 ps through `T/800`. Whether that error is the engine's step refinement at the sample changes of the 1 V sections — the chain deck with the quiet form, which `buffer_deck` does not yet compose — and the noise bandwidth beyond which the chain's own jitter stops growing are untested. What the 53.8 ps of the candidate's filtered periods at `T/100` with every source is: the same deck at a finer step and with a `jit.txt` export of at least 200 samples per cycle (the settling deck exports 40). The settled candidate with every source at `T/200`, and at 12 ms, where its period settles: 6 ms took 5614 s at `T/100`, so either is beyond the fleet's 7200 s ceiling as one unit, and the 45 ms PHASE-NOISE record more so; the harness has no way to continue one transient across jobs. The +10 kHz level correction of every stream of a real deck and the end-to-end validation of the injected sources on the settled candidate (criterion 3). The level of the held white sources in the earlier `T/40` decks held 2.5 ns (2.4 steps per hold), and the cause of the two samples in 400,000 at which the engine's sequence differs from the Python reference. A split of a deck list by the fleet client (klayout-tools#10375). Both DUT rows.

## 21. Chain and candidate period readings at a fixed noise hold — 2026-12-22

This entry takes up the first two items of section 20's list. `buffer_deck` now composes the output chain in the cheaper form of the sources, and the one-hold series of section 20 ran in that form on the fleet: a third to a quarter of the cost, half the `T/100` reading, and no convergence in the step through `T/800` either. `dut_settling_deck` exports at the step's own grid (`jit_per_cycle`), and the candidate's `T/100` record was read at that grid with the deterministic and the motional-only deck, with the measurement filter in the deck and out of it. At 100 samples per period, the deterministic deck reads 54.24 ps RMS with the filter in the deck. Its cycle-to-cycle variation drops sharply at 5.81 ms. With digital filtering the deterministic reading is 11.62 ps of slow wander. Section 20 measured 53.81 ps with every source at 40 samples per period. The contributions of numerical error and injected noise to that reading remain unresolved. The DUT PHASE-NOISE and PERIOD-JITTER rows remain `incomplete`. Submitting host: ngspice-47 (build dated 2026-12-07), klt 0.10.11.dev396+gade847473ac6, PDK `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`. Fleet: `m6i.4xlarge` and `m7i.4xlarge` Spot instances, runner klt 0.10.0 (`runner_compatibility: match`), ngspice-47, PDK stamp `match` at collection (`require_pdk_match`), profile `simlong`. `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`, unchanged since section 19).

### The chain at one hold in the cheaper form of its sources

`chain_grid.py` composes `batch-grid-quiet`: the steps and exports of section 20's one-hold series with every 1/f network in the form of the candidate's decks (`summer="native"`, `FLICKER_POLES_CHEAP`, sections at `FLICKER_LEVEL_QUIET`), so that no section capacitor is above the engine's error floors and nothing refines the step at a sample change (section 20). `hold_steps` is applied by `buffer_deck` at that level. One sequence at one bandwidth in every cell, 5,000 periods, as before. Job `klt-sim-4ba0373c646b` (launched 17:28:00 UTC, 404 s, a pool of four), every unit `pass` and `exit_code` 0:

| Cell | Deck SHA-256 (first 16) | `jit.txt` SHA-256 (first 16) | Unit time (s) | Raw RMS (ps) | Filtered RMS (ps) | Filtered adjacent differences (ps) |
|---|---|---|---:|---:|---:|---:|
| `chain_t100_x100_q` | `40440f7e22f65464` | `fc267346bfff2cb9` | 125.2 | 0.4707 | **1.9820** | 3.446 |
| `chain_t200_x200_q` | `35888a80dfe1a6b3` | `2f06fdb3aeaeea5c` | 157.6 | 5.1588 | **1.8651** | 3.243 |
| `chain_t400_x200_q` | `4e951a64e5b86484` | `07db705b1407d88f` | 234.5 | 5.2056 | **2.1903** | 3.813 |
| `chain_t800_x200_q` | `3ee1e618c1037fd7` | `41ca8d17bc327140` | 392.2 | 1.8379 | **1.1568** | 2.014 |

The same steps at the same hold in the 1 V form are section 20's `chain_t100_x100` and its `_h2500ps` cells:

| Step at the 2.5 ns hold | 1 V form, filtered RMS (ps) | Quiet form, filtered RMS (ps) | Change from the step before, 1 V form | Quiet form |
|---|---:|---:|---:|---:|
| `T/100`, 100 samples per cycle | 3.8375 | 1.9820 | | |
| `T/200`, 200 samples | 2.9357 | 1.8651 | −23.5 % | −5.9 % |
| `T/400`, 200 samples | 2.0472 | 2.1903 | −30.3 % | +17.4 % |
| `T/800`, 200 samples | 1.1941 | 1.1568 | −41.7 % | −47.1 % |

Readings:

1. At the same hold, step and export, the quiet form reads 1.9820 ps at `T/100`, 1.86 ps below the 1 V form's 3.8375 ps. The summer, pole count and section level all changed together. This comparison measures their combined effect. At `T/800` the two forms read 1.1568 and 1.1941 ps.
2. No two successive steps in the quiet series agree within 5 %. The largest change is the last halving, from 2.1903 to 1.1568 ps. Within a cell, the standard deviations of ten blocks of 500 periods span 1.92 to 2.06 ps at `T/100` and 1.12 to 1.23 ps at `T/800`. Measured against the larger extremum (`noise.relative_change`), those spreads are 6.80 % and 8.94 %.
3. The quiet configuration takes 125 s against 555 s at `T/100` and 392 s against 1,302 s at `T/800`. The raw clock readings are 0.47, 5.16, 5.21 and 1.84 ps across the four cells. The specification uses the filtered clock.
4. The observed filtered RMS range across the four quiet cells is 1.1568 to 2.1903 ps. All four readings fall below the draft's 10 ps limit. Without convergence or an error bound, the maximum observed at `T/400` gives no upper bound on the converged chain jitter.

### The step's own export grid

`dut_settling_deck(…, jit_per_cycle=N)` puts every export of the deck, `jit.txt` and `ss.txt` alike, on a grid of `N` samples per nominal period. The settling reader uses a minimum of 40 samples per period, also the default. This nominal grid slides through the candidate's edges because its period differs from the nominal one (section 20). The grid cannot be finer than the step (`check_export_grid`, unchanged): in a 120 µs probe of the settling deck with `tstep` at `T/200` and `tmax` at `T/100`, this engine's output vector carried the first half of the span at `tstep` and then one point at `tstop`, so a slice of it by index reads the wrong span. A `T/100` deck therefore reads at most 100 samples per period, the grid of `dut_noise_deck`. The defaults leave every recorded deck unchanged.

**Sampling affects the motional RMS estimator.** The fine-window estimates are about 2.7323 mA at 40 samples per period in sections 15 and 20, and 2.7370 to 2.7378 mA at 100 samples below. As a control, sampling one 24 MHz sine of 2.738 mA RMS on the two grids and running both through `dut.per_cycle` and `dut.motional_window` gives 2.732376 and 2.737099 mA, respectively (see Reproduce). Sampling alone can produce a shift of the observed size. The current estimates leave open whether the solver trajectory also changed.

### The candidate's `T/100` record at 100 samples per period with the filter in the deck

Decks at `T/100`, 6 ms, the last 10,000 CLK_OUT periods exported at 100 samples per period, EN held, held sources of 2.5 ns (six steps), `jitter_filter="deck"` as in sections 13 to 20. The deterministic and the motional-only deck ran as job `klt-sim-7e376d033d3b` (launched 17:16:02 UTC, 1468 s, a pool of two); every source as job `klt-sim-ea31258d28c4` (launched 17:15:30 UTC), the deck of section 20 at this grid. Every unit `pass` and `exit_code` 0:

| Deck | Deck SHA-256 (first 16) | `jit.txt` (first 16) | `ss.txt` (first 16) | Unit (s) | Swing w1 / w2 (V) | Current w1 / w2 (mA) | Period change (ppm) | Raw RMS (ps) | Filtered RMS (ps) | Filtered adjacent (ps) |
|---|---|---|---|---:|---|---|---:|---:|---:|---:|
| Deterministic | `7009f3c78dfd4253` | `71a268ae09d3fa79` | `84ba72bd135c6660` | 1431.2 | 4.630897 / 4.630903 | 2.737025 / 2.737029 | 0.0036 | 60.94 | **54.24** | 93.05 |
| Motional only | `e154f4ee0edf99d0` | `5787b3e4468bc04b` | `3e99cf6a7d742337` | 1456.3 | 4.630960 / 4.631067 | 2.737010 / 2.737062 | 17.6 | 83.89 | **74.62** | 127.90 |
| Every source, 40 samples (section 20) | `fd446cbce42419b6` | `b15ded591df6119a` | `4a9ebc24cfb29bcc` | 5613.6 | 4.630946 / 4.631039 | 2.732297 / 2.732339 | 38.9 | 93.59 | **53.81** | 84.31 |
| Every source, 100 samples | `e69b7c42f3193480` | `97dbbdf27dafe2e7` | `27da15685dc2415b` | 6056.1 | 4.631051 / 4.631094 | 2.737075 / 2.737086 | 21.2 | 54.13 | **46.87** | 70.78 |

Readings:

1. **The deterministic deck reads 54 ps at this grid, and its record has two regimes.** Over the first 5,500 periods of the record (5.58 to 5.81 ms) the periods leave their mean by ±20 to ±55 ps from one cycle to the next: the RMS of adjacent differences is 120 to 130 ps filtered and 131 to 150 ps raw in every block of 500, and the running standard deviation over 200 periods is 65 to 92 ps. At about period 5,500 it falls to 3 ps within 200 periods, then to 1 ps, and stays there: adjacent differences of 0.8 ps filtered and 0.6 to 0.7 ps raw to the end of the record. With all noise sources disabled, the variation measures numerical error across the simulation and its readout. Its fine record of the last 520 cycles lies in the second regime, and `dut.stability` reads the period settled (0.0036 ppm) where the 40-sample deck read −42.2 ppm (section 15).
2. The motional-only deck reads 74.62 ps filtered and 83.89 ps raw. Its block standard deviations stay between 69 and 82 ps across all twenty blocks. The RMS of adjacent differences is 127.90 ps, 1.71 times the filtered RMS. The deterministic control also shows large cycle-to-cycle variation during part of its run. The two records do not separate the motional noise from the numerical contribution.
3. At 40 samples per period the filtered deterministic and every-source decks read 4.87 ps (section 15) and 53.81 ps (section 20). At 100 samples those readings are 54.24 and 46.87 ps. The 100-sample deterministic reading is 14.1 times the output chain's 3.84 ps at the same step. It shows how large numerical variation can be in a noiseless candidate deck. Neither control isolates the contributions of sampling, integration and injected noise to the 53.81 ps reading.
4. The measurement filter's 0.8 ns pole spans about two maximum steps at `T/100`. At `T/200` it spans about four, and the deterministic deck of section 16 read 1.25 ps at 40 samples per period. The next subsection compares filter placement at a fixed step and export grid.
5. The every-source deck reads 46.87 ps filtered and 54.13 ps raw at 100 samples per period, against 53.81 and 93.59 ps at 40 samples. Its filtered block standard deviations are 42 to 55 ps across all twenty blocks, with adjacent differences of 70.78 ps RMS. Adding the device and resistor sources lowers the reading relative to the motional-only deck at this grid. The measured RMS values therefore cannot be subtracted to recover the jitter from those sources. The fine record gives 2.7371 mA motional RMS current. The unit took 6056 s of its 6900 s timeout, 8 % longer than the 40-sample run.

### Digital filtering of the candidate's exported clock

The same deterministic and motional-only decks with `jitter_filter="digital"` (section 16): no filter in the deck, the raw clock exported at 100 samples per period, the 200 MHz filter applied to the record by `settling_result`. Job `klt-sim-31c9a973476e` (launched 18:13:51 UTC, 1401 s, a pool of two), every unit `pass` and `exit_code` 0:

| Deck | Deck SHA-256 (first 16) | `jit.txt` (first 16) | `ss.txt` (first 16) | Unit (s) | Current w1 / w2 (mA) | Period change (ppm) | Raw RMS (ps) | Raw adjacent (ps) | Filtered RMS (ps) | Filtered adjacent (ps) |
|---|---|---|---|---:|---|---:|---:|---:|---:|---:|
| Deterministic | `a2a143ce571bfa1d` | `28e65caf0eaab17c` | `c4251e7a6825f392` | 1345.7 | 2.737818 / 2.737822 | 22.9 | 15.58 | 5.2 | **11.62** | 3.1 |
| Motional only | `ee4b04910ea79d7b` | `5b460b5ef9cb998e` | `80ba359b78055f86` | 1389.2 | 2.736990 / 2.737017 | −1.3 | 17.65 | 29.0 | **16.75** | 28.4 |

Readings:

6. The digitally filtered deterministic clock reads 11.62 ps RMS. The block standard deviations are 11.6 to 11.7 ps in all twenty blocks, with adjacent differences of only 3.1 ps RMS. The first periods deviate from the mean by −2.7, −0.1, +6.6, +19.3, +32.7, +40.5, +32.1 and +25.0 ps. The block means repeat every three blocks. At one rising edge the samples bracketing the crossing were 0.98 V at −132 ps and 3.11 V at +285 ps. The slow wander is consistent with crossing interpolation on the 0.42 ns grid. Section 16 observed 9 to 21 ps on sampled ramps of 0.4 to 1.0 ns.
7. Moving the filter out of the deterministic deck reduces the filtered RMS from 54.24 to 11.62 ps and the adjacent-difference RMS from 93.05 to 3.1 ps. The change of regime at 5.81 ms seen with the in-deck filter is absent from this digitally filtered record. Removing the filter changes both the circuit the solver integrates and how the filtered edges are obtained. The deterministic run time falls from 1431 to 1346 s.
8. With digital filtering, enabling the motional source gives 16.75 ps RMS and 28.4 ps between adjacent periods, against 11.62 and 3.1 ps in the deterministic control. The larger adjacent differences show a cycle-to-cycle component. These runs do not establish its physical and numerical contributions or their independence.
9. Even the lower deterministic reading of 11.62 ps exceeds the draft's 10 ps limit. To assess convergence, compare noise-enabled, digitally filtered records at `T/100` and `T/200`, doubling the noise bandwidth and the export density for the finer run, and measure the deterministic baseline there as well. The DUT PERIOD-JITTER row remains `incomplete`.

### Fleet operation

10. **The chain request waited out its capacity window once.** Submitted while the two candidate jobs held 32 vCPU of the 64 of the `simlong` slice, it came back after its 600 s without a receipt; resubmitted at 17:28:00 UTC it launched at once and ran in 404 s.
11. **`--attach` on a running job waits for its end.** The first read attached to the every-source job while it was running and was killed at its tool timeout; a job is read once its state is `done`, one job per call.
12. **The status of a running deck list does not advance** (klayout-tools#9712, section 20): `elapsed_seconds` stays at 3 and `updated_at` at launch until the job ends. The twin reported `running` for 24 minutes and ended in 1468 s.

### Reproduce

The sampling control uses the harness reader on a single sine wave at both export densities.

```sh
PYTHONPATH=sim python3 - <<'PYCODE'
import math
from harness import dut

for samples in (40, 100):
    t = [i / (24e6 * samples) for i in range(dut.SS_CYCLES * samples + 1)]
    sine = [math.sin(2 * math.pi * 24e6 * x) for x in t]
    im = [2.738e-3 * math.sqrt(2) * y for y in sine]
    cycles = dut.per_cycle(t, sine, im, [0.0] * len(t))
    print(samples, f"{1e3 * dut.motional_window(cycles)['irms_a']:.6f} mA")
PYCODE
```

From the repository root with ngspice-47 and `klt` on `PATH` and `PDK_ROOT` at the pinned install. The chain series is `chain_grid.py`'s fourth grid; the candidate decks are composed here, submitted, and collected by attaching to the job id.

```sh
# Compose and dry-run the four grids (the three recorded ones keep their hashes), then submit the quiet series:
PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/chain_grid.py
PDK_ROOT=$HOME/.ciel klt sim sim/noise-qualification/_build/fleet/batch-grid-quiet/decks/request-0.json \
    --backend batch --submit-only --wait-for-capacity 600 --format json -o <receipt-dir>
```

```sh
# Compose and dry-run the candidate decks of the two subsections above (filter in the deck: ``full`` and
# ``twin``; filter out: ``fulldig`` and ``twindig``), each as one one-job request:
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
import json
from pathlib import Path
from harness import dut, noise

build = Path("sim/noise-qualification/_build/s21")
fx, lines = dut.FIXTURES["N"], dut.load_dut()
table = json.loads(Path("sim/noise-qualification/switching-sources.json").read_text())
res = {"xrbias": 87768.778854, "xrf": 1030678.919}
cheap = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
t_en, windows, t_end = 6e-3, noise.settling_windows(6e-3, 1e-3, fx), 6e-3 + 0.12e-3
common = dict(nt=2.5e-9, tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES, source="held", jit_per_cycle=100)
decks = {}
for form, tag in (("deck", ""), ("digital", "_dig")):
    decks[f"dut_t100_6ms_x100{tag}"] = (noise.dut_settling_deck(
        dut.NOMINAL, fx, lines, t_en, t_end, windows, injection=noise.dut_injection(
            table["devices"], lines, res, dut.NOMINAL.temp_c, 2.5e-9, **cheap), jitter_filter=form, **common), 6900.0)
    decks[f"dut_t100_6ms_det_x100{tag}"] = (noise.dut_settling_deck(
        dut.NOMINAL, fx, lines, t_en, t_end, windows, tmax_per_cycle=100, jit_cycles=noise.JIT_CYCLES,
        jitter_filter=form, jit_per_cycle=100), 2400.0)
    decks[f"dut_t100_6ms_mot_x100{tag}"] = (noise.dut_settling_deck(
        dut.NOMINAL, fx, lines, t_en, t_end, windows, jitter_filter=form, **common), 2400.0)
    for group, members in ((f"full{tag}", (f"dut_t100_6ms_x100{tag}",)),
                           (f"twin{tag}", (f"dut_t100_6ms_det_x100{tag}", f"dut_t100_6ms_mot_x100{tag}"))):
        out = build / group
        units = noise.compose(out / "decks", {name: decks[name] for name in members})
        (request,) = noise.klt_requests(units, max_workers=len(members))
        path = out / "decks" / "batch.json"
        path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(path, out / "dry", "--backend", "batch", "--dry-run")
        print(group, noise.hashlib.sha256(decks[members[0]][0].encode()).hexdigest(), plan.get("status"))
PYCODE
PDK_ROOT=$HOME/.ciel klt sim sim/noise-qualification/_build/s21/full/decks/batch.json \
    --backend batch --submit-only --wait-for-capacity 600 --format json -o <receipt-dir>
```

```sh
# Collect a finished job into a new directory and read its decks (a chain cell with jitter_row and period_wander;
# a candidate deck with settling_result, whose ``jitter`` carries the filtered row, the wander of its periods and,
# for a two-column record, filter_agreement):
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <request.json> <job-id> <out-dir> <<'PYCODE'
import sys
from pathlib import Path
from harness import dut, noise

request, job, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
report = noise.klt_sim(request, out, "--backend", "batch", "--attach", job)
level = 0.5 * dut.NOMINAL.vdd
for name, unit in noise.collected_units(report, out, request.parent).items():
    print(name, unit["status"], unit.get("duration_s"), unit["deck_sha256"], unit["files"])
    if unit["status"] != "pass":
        continue
    if name.startswith("chain_"):
        t, (raw, filtered) = noise.parse_wrdata(out / name / "jit.txt")
        for label, y in (("raw", raw), ("filtered", filtered)):
            wander = noise.period_wander(noise.crossings(t, y, level, rising=True))
            print(" ", label, wander["rms_ps"], wander["adjacent_difference_rms_ps"])
    else:
        result = noise.settling_result(unit["log"], out / name, unit["deck_text"], dut.NOMINAL, dut.FIXTURES["N"])
        print(" ", result["stability"], result["jitter"])
PYCODE
```

The two regimes of the deterministic record are read block by block (seconds):

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <collected-dir>/dut_t100_6ms_det_x100/jit.txt <<'PYCODE'
import sys
from harness import dut, noise

t, (raw, filtered) = noise.parse_wrdata(sys.argv[1])
for label, y in (("raw", raw), ("filtered", filtered)):
    edges = noise.crossings(t, y, 0.5 * dut.NOMINAL.vdd, rising=True)[-10001:]
    wander = noise.period_wander(edges)
    print(label, wander["rms_ps"], [round(sd, 1) for sd in wander["block_sd_ps"]])
PYCODE
```

`PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.OutputChainDeck test_noise.BreakpointCoincidence` runs the hermetic checks of this entry (the chain deck in the cheaper form, its modulator product, the whole-number hold, the four grids at their recorded hashes, the settling deck's export grid and its refusals). The engine behaviour that keeps the grid at or above the step is the probe of the first subsection of the export grid above, not a test.

### What remains unmeasured (supersedes section 20)

A `T/200` noise-enabled record with the filter out of the deck and 200 samples per period, beside a `T/100` one read the same way. This is the halved-step, doubled-bandwidth pair the draft asks for. Its numerical baseline and the separate contributions to the 53.81 ps reading at 40 samples remain open. The filterless `T/100` deck costs 1346 s deterministic and 1389 s with the motional source for 6 ms, so `T/200` is about twice that, and with every source beyond one job again (6056 s at `T/100` with the filter at this grid). The every-source deck with the filter out of the deck at `T/100`, 100 samples per period (`dut_t100_6ms_x100_dig`, deck SHA-256 `6218ed1ee934b3fb32126746da94ab833cb7553f4ab526d40cf4f8e57b9a97d2`) was submitted as job `klt-sim-e3500a9ffa17` at 18:12:52 UTC and had not ended when this entry was written: its reading is not recorded here, and the Reproduce block above collects it. How much of the motional-only deck's cycle-to-cycle variation (reading 8) comes from injected noise and how much from numerical error. A convergence of the chain's filtered period jitter in the step: no pair within 5 % through `T/800` in either form of the sources, with the lowest reading 1.16 ps. What ends the first regime of the deterministic deck at 5.81 ms, whether a filterless deck with sources exhibits the same transition, and whether a finer step removes that regime. The continuation of one transient across jobs, still missing: a state export is not had from this engine's `linearize` with a resolution argument or `wrdata … all` (a probe left the grid at `tstep` and wrote the scale alone), so it is per-node slices of the last point. The +10 kHz level correction of every stream of a real deck and the end-to-end validation of the injected sources on the settled candidate (criterion 3), the level of the held white sources in the earlier `T/40` decks held 2.5 ns, the cause of the two samples in 400,000 at which the engine's sequence differs from the Python reference, and a split of a deck list by the fleet client (klayout-tools#10375), all as in section 20. Both DUT rows.

## 22. Fixed-bias NMOS device-source spread — 2026-12-22

The fixed-bias regression compares the sensed drain-current noise from two injected sources with the device's AC noise. This entry supersedes the interpretation of the generator-level spread in sections 9 and 10 for the tested NMOS and quantifies the effect of the seed and spectral averaging.

**Conditions.** ngspice-47 (KLU build dated 2026-12-07), gf180mcuD from open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`, typical `nfet_03v3`, W/L = 80/0.5 µm, VGS/VDS = 1.0/1.5 V, 25 °C. Every device transient ran for 6 ms at 50 MS/s with the section 10 sense pole. The AC thermal component was 8.22060 × 10⁻²³ A²/Hz and the fitted thermal-plus-flicker reference at 1 MHz was 9.97429 × 10⁻²² A²/Hz. The PSD comparisons below are signed, in dB relative to those references.

**Where the scatter enters.** On the baseline (`7170d8d`), four runs of the identical seed-20261221 generator deck produced four different export hashes and 1 MHz total errors of +2.29, +0.80, +0.54 and +0.70 dB. Across all 12 baseline runs, the 100 kHz generator gain `k` ranged from 0.114 to 0.419. Its correlation in dB with the 1 MHz total error was −0.94. A low probe reading increases the calibrated flicker amplitude because `NAMP²` is inversely proportional to `k`. Flicker supplied 92% of the 1 MHz reference at this bias. The thermal-only errors at 1 MHz ranged from −0.95 to +0.60 dB.

Re-reading the **same 6 ms probe exports** at bin 8 (75 Hann segments) instead of bin 50 (12 segments) reduced the sample standard deviation of `10 log10(k)` from 1.73 to 0.70 dB. Applying that shorter window only to the **saved total waveforms** left 1.59 dB of spread, with the old injected amplitudes still present. Fresh runs with a 30 ms probe and a single bin-8 reading reduced the gain spread to 0.39 dB. Their first 6 ms alone read about 3.3 dB lower on average than their full probe, so a prefix of a long generated record cannot stand in for a separate short run here.

**Calibration used by the bench.** The 30 ms probe now averages 375 non-overlapping 80 µs Hann segments. Within each spectrum the 75, 87.5, 100, 112.5 and 125 kHz bins measure the same fitted gain. Each density is referred to 100 kHz by multiplying it by `(f / 100 kHz)^α` before averaging in linear power. On the 6 ms thermal and combined waveforms, 75 segments measure 100 kHz and 750 measure 1 MHz at bin 8. The 10 kHz check still requires 50 ms. The bench checks both sources within ±1.5 dB at 1 MHz and ±3 dB at 100 kHz.

| 1 MHz total vs AC | Repeats at seed 20261221 (4) | One run per seed (9) | All 12, mean ± sample SD | Outside ±1.5 dB |
|---|---:|---:|---:|---:|
| Baseline | +0.54 to +2.29 dB | −1.40 to +3.25 dB | +0.21 ± 1.47 dB | 2 |
| Longer probe, one bin | −0.47 to +0.29 dB | −0.55 to +0.88 dB | +0.02 ± 0.39 dB | 0 |
| Longer probe, five bins | −0.38 to +0.32 dB | −0.53 to +0.51 dB | −0.01 ± 0.33 dB | 0 |

The nine-seed column uses run A at the default seed and one run at each seed from 20261222 through 20261229. With the five-bin probe the measured gain spread was 0.21 dB. Thermal-only errors at 1 MHz ranged from −0.49 to +0.39 dB. At 100 kHz the combined errors ranged from −1.82 to +0.80 dB. The ±1.5 dB bench limit at 1 MHz is about 4.6 times the observed sample SD. These spreads describe repeated measurements on this simulator and device bias. The individual signed readings, probe gains, same-waveform estimates and SHA-256 fingerprints are in the [run table](device-source-spread-20261222.csv).

**Wrong-level control.** Each extra 6 ms transient below uses the five-bin calibration of the named run with only the flicker amplitude changed in its source deck. Each reading uses the original 1 MHz AC reference and the same estimator. All three fell outside the bench limit.

| Run | Flicker current multiplier | 1 MHz total vs AC | Deck / export SHA-256 prefixes |
|---|---:|---:|---|
| A | 2 | +5.77 dB | `68b9a785dd6b539d` / `e52ff656be952ea0` |
| B | √2 | +2.58 dB | `ce465b4b01093a10` / `b604116e8e19751c` |
| D | 1/√2 | −2.10 dB | `cac5a8608d07152e` / `26ffcd344b24383e` |

To repeat a calibration, call `noise.calibrate_device_noise("nfet_03v3", 80e-6, 0.5e-6, 1.0, 1.5, 25.0, directory, record_s=6e-3, seed=seed)` once per CSV row in a fresh directory. Use revision `7170d8d` for the baseline. For the intermediate trial, use the 30 ms probe with only its central 100 kHz bin. For the regression, including the doubled-amplitude control, run from the repository root with the pinned PDK installed. The selected test should report `ok`.

```sh
PDK_ROOT="$HOME/.ciel" OSC_REQUIRE_NGSPICE=1 PYTHONPATH=sim:sim/tests \
  python3 -m unittest -v test_benches.DeviceNoiseBenches.test_device_sources_match_the_ac_noise
```

## 23. The every-source `T/100` record without the deck filter, and the halved-step pair from a settled start — 2026-12-23

This entry takes up the first two items of section 21's list. The every-source `T/100` record with the filter out of the deck, which section 21 submitted and could not read, gave 10.73 ps filtered RMS, compared with 11.62 ps for its deterministic control. The halved-step pair, which section 21 could not run because a 6 ms record at `T/200` with every source exceeds the fleet's whole-job ceiling as one unit, is run from a settled start: the harness seed starts the ring at the noise floor and its envelope takes five milliseconds to reach its amplitude, and a seed of the settled motional current as the inductor's `ic` under `uic` starts it there, so that two milliseconds enabled carry a settled record and every deck fits one fleet job. With every source enabled, the filtered RMS fell from 85.45 ps at `T/100` to 2.40 ps at `T/200`. The 97.2 % change exceeds the draft's 5 % convergence tolerance. The DUT PHASE-NOISE and PERIOD-JITTER rows remain `incomplete`. Submitting host: ngspice-47 (build dated 2026-11-13), klt 0.10.11.dev458+gecca3f18db03, PDK `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`. Fleet: `m6i.4xlarge` Spot instances, runner klt 0.10.0 (`runner_compatibility: match`), ngspice-47, profile `simlong`. `typical` section, 25 °C, candidate `design/netlist/pierce_osc_v1.spice` (sha256 `e044b9693a4ae6ad876e15ec12ddd07133f7338c74336ee085d1edd0c7129a74`, unchanged since section 19), source table `switching-sources.json` (sha256 `ae96cfb42c739095dd53569acdb2be72143ab5724fe655891cbd2f6e6a07c7ac`).

### The every-source `T/100` record with the filter out of the deck

Section 21's `dut_t100_6ms_x100_dig` (deck SHA-256 `6218ed1ee934b3fb32126746da94ab833cb7553f4ab526d40cf4f8e57b9a97d2`) ran as job `klt-sim-e3500a9ffa17` (18:12:58 to 19:49:03 UTC on an `m6i.4xlarge`, 5765 s), `pass` and `exit_code` 0, and was collected on 2026-12-23 with section 21's Reproduce block into a new directory. It is read beside the two controls of section 21:

| Deck | `jit.txt` (first 16) | `ss.txt` (first 16) | Unit (s) | Swing w1 / w2 (V) | Current w1 / w2 (mA) | Period change (ppm) | `dut.stability` | Feed current (µA) | Raw RMS (ps) | Raw adjacent (ps) | Filtered RMS (ps) | Filtered adjacent (ps) |
|---|---|---|---:|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| Deterministic (section 21) | `28e65caf0eaab17c` | `c4251e7a6825f392` | 1345.7 | — | 2.737818 / 2.737822 | 22.9 | not settled (period) | — | 15.58 | 5.2 | **11.62** | 3.1 |
| Motional only (section 21) | `5b460b5ef9cb998e` | `80ba359b78055f86` | 1389.2 | — | 2.736990 / 2.737017 | −1.3 | not settled (period) | — | 17.65 | 29.0 | **16.75** | 28.4 |
| Every source | `d71941c5afc3801a` | `001a89b6497904cb` | 5752.8 | 4.631372 / 4.631378 | 2.737256 / 2.737261 | 0.08 | settled | 402.2 | 14.70 | 5.9 | **10.73** | 4.1 |

Readings:

1. **The every-source deck reads 10.73 ps filtered at `T/100`, against the deterministic deck's own 11.62 ps.** Its adjacent periods differ by 4.14 ps RMS for a period RMS of 10.73 ps, as the deterministic record's 3.1 for 11.62: both records show slow wander consistent with crossing interpolation on the 0.42 ns export grid (section 21, reading 6). The standard deviation of the filtered periods lies between 10.63 and 10.87 ps in the twenty blocks of 500 and their means within 0.49 ps. The trajectory is the in-deck-filter run's (section 20): swing 0.009, 0.698, 3.656, 4.554, 4.628 and 4.632 V and motional RMS current 0.001, 0.395, 2.156, 2.691, 2.735 and 2.738 mA in the 1 ms windows from 1 to 6 ms.
2. **`dut.stability` reads this record settled, and the period limit is met by chance.** Swing and current change by 1.3 × 10⁻⁶ and 2.0 × 10⁻⁶ between the last two 256-cycle windows and the period by 0.08 ppm. The same deck with the filter in it read +38.9 ppm (section 20). With the filter out, the deterministic, motional-only and every-source decks read 22.9, −1.3 and 0.08 ppm: the block means of a 12 ps record wander by ±0.25 ps, 6 ppm of the period, so one pair of 256-cycle windows clears the 1 ppm limit and the next does not. The settled period of this deck is a reading that the 100-sample export cannot make.
3. The motional-only record reads 16.75 ps filtered RMS, with 28.4 ps RMS between adjacent periods. Enabling all 47 sources gives 10.73 ps and 4.1 ps respectively. These controls do not isolate the contribution of any one source. The pairs below measure sensitivity to the step, hold and export grid.
4. The row stays `incomplete`: at `T/100` and 100 samples per period the filtered reading of a noiseless deck is above the draft's 10 ps limit on its own.

### Three ways to start the ring at its settled amplitude

The harness seed (`dut.I_SEED`, 0.5 nA) acts through the operating point. The seed source is a current that falls to zero from `T_RELEASE` on, and an operating point takes its value at t = 0, where the motional inductor is a short: the operating point leaves 0.5 nA in the inductor and the ring grows from it at about 5,500 /s. `dut_settling_deck(…, seed_a=…)` names that current, and `noise.settled_seed()` is the settled one: √2 × 2.7370805 mA = 3.8708 mA, the peak of the settled motional RMS current of section 21's deterministic `T/100` record. The current was delivered three ways on the deterministic `T/40` deck of the submitting host, with the measurement filter out of the deck:

| Delivery | Enabled interval | Deck SHA-256 (first 16) | What the deck did |
|---|---:|---|---|
| Seed source at the settled current | 1.12 ms | `89f84c51962be283` | Swing 4.5820 V at 100 µs and 4.6195 V at 1 ms, current 2.7036 to 2.7306 mA: the ring starts 1 % under the limit cycle and closes on it |
| The same deck, enabled for 2 ms | 2.12 ms | `a8b6f928905ab74f` | The crystal voltage reaches ±994 V at 190 µs and decays to ±246 V at 2 ms while CLK_OUT keeps switching from 0 to 3.3 V: a numerical oscillation |
| `ic` on the inductor, no `uic` | 50 µs | `7e711433a3660c24` | The operating point ignores the `ic`: the ring is 6 nA and decays |
| `ic` on the inductor, `tran … uic`, no seed source | 50 µs | `d00d49a7b4b6f8f7` | Swing 5.653 V at 15 µs and 4.631 V at 50 µs |

Readings:

5. **At the DC operating point, the seed current returns through the motional inductor.** `Iseed n1 xin` is in parallel with `Lm xin n1`, and the series capacitor `Cm` is open at DC. In the nominal deterministic seed-source deck, run ngspice-47 `op` followed by `print v(xin,xout) i(lm)`. With the default 0.5 nA source and with its initial PWL current raised to 3.870816 mA, the differential voltage was −5.67 × 10⁻¹⁵ V in both cases. The inductor currents were 0.5 nA and 3.870816 mA respectively. During the 2 ms transient the crystal swing reached 1988 V at 200 µs and measured 248 V at 2 ms, with motional currents of 2.2 and 0.27 A. The cause of that excursion remains open. The 1 ms seed-source run reached a swing of 4.6195 V at 1 ms, compared with 4.6235 V for the `uic` start.
6. **The inductor's `ic` under `uic` is the start the records use.** Every node begins at 0 V and the motional branch begins with the settled current in the inductor and no voltage on its capacitor, the state of a series RLC at its current peak. The ring is at its amplitude from the first cycle: 2.695 mA RMS in the window ending at 15 µs. The first 50 µs relax an overshoot of 1 %, the sustaining stage turning on under a ring that already swings, and the envelope then closes on the limit cycle from below at the slow rate of a saturated ring: 0.79 % under at 80 µs, 0.26 % under at 400 µs (4.5870 and 4.6114 V against 4.6235 V, the natural start at 6 ms, section 13) and its current 0.20 % under at 400 µs. The deck has no seed source, its transient line ends in `uic`, and its metadata line records `seed=` and `uic`. `crystal_lines` and `crystal_noise_lines` take the seed; the recorded decks keep the default and their bytes.
7. **What the start costs.** With every source at `T/100` the first 30 µs took 123 s and the first 80 µs 163 s on the submitting host: about 120 s of turn-on and then 0.8 s per µs. On the fleet the two-millisecond decks with every source took 2336 s at `T/100` and 3742 s at `T/200` (below): 1.1 and 1.8 s per µs, where the natural start's six milliseconds at `T/200` were estimated at about 11,000 s (section 20), beyond the fleet's ceiling as one unit.

### The halved-step pair: the deterministic and the motional-only decks

`noise-qualification/seeded_pair.py` composes the decks: EN held for 2 ms, the swing and motional RMS current measured in eight windows of 256 cycles ending every 250 µs, the last 10,050 CLK_OUT periods exported at the step's own grid with the filter out of the deck, and the held sources of the `T/200` decks held half as long (1.25 ns, six maximum steps at both). The four decks without the device and resistor sources ran as job `klt-sim-bbb056a681fa` (01:00:45 to 01:15:45 UTC, 900 s, a pool of four), every unit `pass` and `exit_code` 0:

| Deck | Step, hold, export | Deck SHA-256 (first 16) | `jit.txt` (first 16) | `ss.txt` (first 16) | Unit (s) | Swing w1 / w2 (V) | Current w1 / w2 (mA) | Period change (ppm) | Raw RMS (ps) | Filtered RMS (ps) | Filtered adjacent (ps) |
|---|---|---|---|---|---:|---|---|---:|---:|---:|---:|---:|
| `seed_t100_det` | `T/100`, 2.5 ns, 100 | `169a4bad93fdb1aa` | `8dbaaeec8a4afda0` | `7302e002bb4cb4bf` | 532.0 | 4.631920 / 4.631925 | 2.737575 / 2.737579 | −12.7 | 15.24 | **11.01** | 3.06 |
| `seed_t200_det` | `T/200`, 1.25 ns, 200 | `c2f81f308dafe512` | `d72dac6ba8855dc1` | `827406d394b7658e` | 860.5 | 4.630515 / 4.630521 | 2.737443 / 2.737446 | 0.72 | 1.85 | **1.16** | 0.24 |
| `seed_t100_mot` | `T/100`, 2.5 ns, 100 | `4b61d7052ae9426b` | `3cc6ac7bed3483a4` | `881c042491f70dbd` | 544.5 | 4.631190 / 4.631196 | 2.737145 / 2.737149 | 6.6 | 15.53 | **12.72** | 3.51 |
| `seed_t200_mot` | `T/200`, 1.25 ns, 200 | `17a01243cea27474` | `1c762e2cf57c9125` | `c7515a325d595e3` | 889.4 | 4.630793 / 4.630798 | 2.737605 / 2.737608 | 0.42 | 1.54 | **1.49** | 0.38 |

| Pair, `noise.step_convergence` | Filtered RMS, `T/100` → `T/200` (ps) | Change | Within 5 % |
|---|---|---:|---|
| Deterministic | 11.01 → 1.16 | −89.4 % | no |
| Motional only | 12.72 → 1.49 | −88.3 % | no |

Readings:

8. **At `T/100` both controls show slow wander.** The deterministic deck reads 11.01 ps and the motional-only deck 12.72 ps, with 3.06 and 3.51 ps between adjacent periods and block standard deviations of 10.95 to 11.11 and 12.66 to 12.84 ps: slow wander, as in the natural-start decks (11.62 and 16.75 ps, section 21) and in the seed-source decks below (12.01 and 12.94 ps).
9. Halving the step and the hold and doubling the export reduced the deterministic RMS from 11.01 to 1.16 ps and the motional-only RMS from 12.72 to 1.49 ps. The changes of 89.4 % and 88.3 % both exceed the draft's 5 % tolerance. The 0.33 ps difference between the finer readings compares two runs. The physical contribution of motional noise remains undetermined.
10. **The deterministic RMS at a fixed step and export depends on the start.** The same four decks with the settled current in the seed source (job `klt-sim-8d309fb91adf`, 00:17:50 to 00:32:37 UTC, 887 s; the withdrawn form of reading 5) read 12.01 and 12.94 ps at `T/100` and **0.31** and **1.32** ps at `T/200`: at `T/200` the seed-source deterministic deck wanders four times less than the `uic` one, and its motional-only deck 0.17 ps less. Their `jit.txt` files are `315b371df8b82cee` and `f859c73e025d3a51` (deterministic) and `4735a94d4b2542e7` and `a693f11add3c63b3` (motional only), their decks `5a59666104aac1c7`, `db51f2d5ea02491c`, `a3bf768935fb8e71` and `6fa25dac64f5a7d2`; every trajectory closes on the same swing and current (4.6303 V and 2.7366 mA at `T/100`, 4.6305 V and 2.7373 mA at `T/200`). Section 21 watched a deterministic deck's cycle-to-cycle variation fall at 5.81 ms; here two starts of the same noiseless deck differ by a factor of four at two milliseconds. The two motional-only readings at `T/200` also depend on the start (1.32 and 1.49 ps). These comparisons do not establish the numerical error in a noise-enabled run.
11. **Two milliseconds from the seed is settled in amplitude and current.** The last two 256-cycle windows agree to 1.1 to 1.3 × 10⁻⁶ in swing and 1.0 to 1.3 × 10⁻⁶ in current in all four decks, and the swing of the deterministic `T/100` deck at 2 ms, 4.63192 V, is 0.02 % from the 4.63109 V of the natural start's deterministic `T/100` record at 6 ms (section 21). Its fine-record current, 2.73758 mA, lies between that record's 2.73708 mA and the 2.73782 mA of the natural start's record without the deck filter: the three decks differ in current by 3 × 10⁻⁴. The period check passes in the `T/200` decks (0.7 and 0.4 ppm) and fails in the `T/100` decks (−12.7 and 6.6 ppm), whose block means wander by ±0.25 ps as in reading 2. The eight windows of the deterministic `T/100` deck read 4.6021, 4.6176, 4.6251, 4.6287, 4.6305, 4.6313, 4.6317 and 4.6319 V at 250 µs intervals: 0.64 % under at 250 µs and 0.03 % under at 1 ms.
12. **The two steps read periods 240 ppm apart**, 41.6800 ns at `T/100` and 41.6700 ns at `T/200`. That is the trapezoidal rule's frequency bias (`dut.trap_rule_bias_ppm`: 329 ppm at `T/100` and 82 ppm at `T/200`). The PERIOD-JITTER row reads the variation of the period, which that bias does not enter; the FREQ row reads the period, and that is #12's.

### The halved-step pair with every source

The two decks with the crystal's source and the 47 held sources of the instances and resistors, in the cheaper form of the networks as in sections 20 and 21, ran as one job each:

| Deck | Step, hold, export | Deck SHA-256 (first 16) | `jit.txt` (first 16) | `ss.txt` (first 16) | Job | Unit (s) | Swing w1 / w2 (V) | Current w1 / w2 (mA) | Period change (ppm) | `dut.stability` | Feed current (µA) | Raw RMS (ps) | Filtered RMS (ps) | Filtered adjacent (ps) |
|---|---|---|---|---|---|---:|---|---|---:|---|---:|---:|---:|---:|---:|
| `seed_t100_all` | `T/100`, 2.5 ns, 100 | `b3f2b4856d5b6758` | `4600d9fe8f462458` | `5d5beab099f9c923` | `klt-sim-55ce814f4c0b`, 00:45:26 to 01:24:36 UTC | 2336.5 | 4.630828 / 4.630805 | 2.736931 / 2.736922 | 8.9 | not settled (period) | 379.0 | 92.88 | **85.45** | 148.4 |
| `seed_t200_all` | `T/200`, 1.25 ns, 200 | `331a38171d3cf60b` | `d3750d7611306b3c` | `0a0cbd75e273391b` | `klt-sim-c8cfab0db0de`, 00:44:42 to 01:47:14 UTC | 3741.8 | 4.630625 / 4.630449 | 2.737498 / 2.737396 | −0.9 | settled | 398.9 | 2.34 | **2.40** | 3.11 |

| Pair, `noise.step_convergence` | Filtered RMS, `T/100` → `T/200` (ps) | Change | Within 5 % |
|---|---|---:|---|
| Every source | 85.45 → 2.40 | −97.2 % | no |

Readings:

13. **The every-source deck reads 85.45 ps at `T/100` and 2.40 ps at `T/200`.** The `T/100` reading is cycle-to-cycle: 148.4 ps between adjacent periods, 1.74 times the RMS, with block standard deviations of 75.9 to 90.2 ps and block means within 0.67 ps. It is in the simulated waveform and not only in the export: the supply current of its fine record averages 408, 421, 358 and 391 µA over its four quarters, where the deterministic deck's stays at 402 µA, and its feed current reads 379 µA against 399 to 403 µA in every other deck of this entry. The natural start's every-source deck at the same step, hold and export read 10.73 ps with flat quarters (above). The different readings at the same settings show that the start affects the every-source result as well. Halving the step and the hold and doubling the export takes the reading to 2.40 ps.
14. **At `T/200` the observed filtered RMS is 2.40 ps with every source, 1.16 ps in its deterministic twin and 1.49 ps with the motional source alone.** Adjacent periods in the every-source run differ by 3.11 ps RMS. The controls do not establish independence between numerical error and injected jitter, so the physical contribution to the 2.40 ps reading remains unknown. The 97.2 % step-to-step change exceeds the 5 % tolerance. The next comparison is `T/200` against `T/400` with a 0.625 ns hold and 400 samples per period. Scaling the 3742 s run by the observed 1.6 runtime ratio gives an estimated 6000 s for that finer run.
15. **`dut.stability` reads the `T/200` deck settled.** Swing and current change by 3.8 × 10⁻⁵ between the last two 256-cycle windows, which is the scatter that the sources put in a window's mean, and the period by 0.9 ppm. The `T/100` deck fails the period check at 8.9 ppm with 85 ps of period scatter. Both decks reach the twins' swing and current at 2 ms (4.6305 to 4.6308 V, 2.7369 to 2.7375 mA), and the eight windows of the `T/200` deck read 4.6027, 4.6174, 4.6243, 4.6280, 4.6300, 4.6309, 4.6313 and 4.6311 V.
16. Both DUT rows remain `incomplete`. The every-source pair failed the PERIOD-JITTER convergence check. Validation of the injected sources on the settled candidate (criterion 3) and measurement of candidate PHASE-NOISE remain open.

### Fleet operation

1. **A cancelled job keeps its capacity.** When the local 2 ms control of the seed-source start blew up (reading 5), its two every-source jobs were cancelled with `klt sim --cancel`: both are marked cancelled, and the fleet could not terminate their instances (`i-03befb1d6c7f9386b` of `klt-sim-906e3e5f8189` and `i-01788afa58c09e900` of `klt-sim-0606d39c63bf`), which kept counting against the `simlong` slice. The `uic` twins' first submission waited out its 600 s and came back `batch_no_capacity` ("64 vCPU already running in the simlong slice"); resubmitted at 00:59:53 UTC it launched at once.
2. **`batch_launch_credentials` twice in a row** (an instance-metadata timeout on the submitting host) refused the seed-source `all-t100` submission at 00:16:27 and 00:17:55 UTC; the third, unchanged, was accepted at 00:19:26 UTC, as in section 20.
3. The status of a running deck list does not advance until the job ends (klayout-tools#9712), as before.

### Reproduce

From the repository root, set `PDK_ROOT` to the pinned installation and use a fleet-configured `klt` on `PATH`. Compose the six decks and dry-run the three requests. The script checks the recorded deck hashes before writing the requests.

```sh
PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/seeded_pair.py
```

Collect the recorded jobs into a fresh directory. Each job uses its own request and output directory. The comparison uses the filtered RMS from each sealed waveform collection.

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
from pathlib import Path
from tempfile import mkdtemp
from harness import dut, noise

root = Path("sim/noise-qualification/_build/fleet/seeded")
archive = Path(mkdtemp(prefix="collection-", dir=root))

def collect(group, job):
    request = root / group / "decks" / "batch.json"
    out = archive / job
    report = noise.klt_sim(request, out, "--backend", "batch", "--attach", job)
    if report.get("status") != "pass":
        raise SystemExit(f"{job}: {report}")
    results = {}
    for name, unit in noise.collected_units(report, out, request.parent).items():
        if unit["status"] != "pass":
            raise SystemExit(f"{job}/{name}: {unit['status']}")
        print(name, unit["duration_s"], unit["deck_sha256"], unit["files"])
        results[name] = noise.settling_result(unit["log"], unit["directory"], unit["deck_text"],
                                              dut.NOMINAL, dut.FIXTURES["N"])
    return results

def compare(source, results):
    pair = noise.step_convergence(results[f"seed_t100_{source}"], results[f"seed_t200_{source}"])
    print(f"{source}: {pair['coarse_rms_ps']:.2f} -> {pair['fine_rms_ps']:.2f} ps filtered RMS, "
          f"{pair['relative_change']:.1%} change, within tolerance: {pair['within_tolerance']}")

every_source = collect("all-t100", "klt-sim-55ce814f4c0b")
every_source.update(collect("all-t200", "klt-sim-c8cfab0db0de"))
compare("all", every_source)

twins = collect("twins", "klt-sim-bbb056a681fa")
for source in ("det", "mot"):
    compare(source, twins)
PYCODE
```

For the recorded every-source pair the comparison line reads `all: 85.45 -> 2.40 ps filtered RMS, 97.2% change, within tolerance: False`. To submit a fresh run of a request, use its `decks/batch.json` with `klt sim --backend batch --submit-only --wait-for-capacity 600`.

The separate seed-source control of reading 10 is `klt-sim-8d309fb91adf` (whose decks are not composed by the script; their SHA-256 prefixes are in the reading). Section 21's `dut_t100_6ms_x100_dig` is `klt-sim-e3500a9ffa17`, collected with section 21's Reproduce block. The three deliveries of the seed are local runs of the deterministic `T/40` deck:

```sh
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
from pathlib import Path
from harness import dut, noise

fx, lines = dut.FIXTURES["N"], dut.load_dut()
t_en = 400e-6
windows = noise.settling_windows(t_en, 40e-6, fx)
deck = noise.dut_settling_deck(dut.NOMINAL, fx, lines, t_en, t_en + 0.12e-3, windows, tmax_per_cycle=40,
                               jitter_filter="digital", seed_a=noise.settled_seed())
print("seed", noise.settled_seed(), "deck", noise.hashlib.sha256(deck.encode()).hexdigest()[:16])
_, log = noise.run_deck(deck, Path("<scratch-dir>"), "seed")
measures = dut.parse_measures(log)
for k, (_, end) in enumerate(windows):
    print(f"{end * 1e6:6.0f} us  {measures[f'vmax_{k}'] - measures[f'vmin_{k}']:.6f} V  {measures[f'irms_{k}'] * 1e3:.6f} mA")
PYCODE
```

The script runs 400 µs, the record of reading 6; the table's hash is the same deck's 50 µs run. The first two rows replace `seed_a=noise.settled_seed()` by the seed source's form of the same deck (the `Iseed` card at the settled current, `dut.crystal_lines` before this entry), the third keeps the `ic` and drops `uic` from the transient line. `PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.SeededStart` holds the seed to the inductor's `ic` under `uic`, the settled seed to its value, `step_convergence` to the draft's comparison, and the six decks to their recorded hashes.

### What remains unmeasured (supersedes section 21)

The every-source deck gave 2.40 ps filtered RMS at `T/200`. A `T/400` run with doubled bandwidth and export density is still needed to compare against the 5 % tolerance. What sets the solver's step pattern at the buffer's edges with held sources in the deck: the natural start's every-source deck reads 10.73 ps at `T/100` and the seeded one 85.45 ps at the same step, hold and export; the deterministic deck reads 0.31 or 1.16 ps at `T/200` by its start; and section 21's first regime ends at 5.81 ms. The deterministic readings show sensitivity to the start. The numerical contribution in the every-source deck remains open. The chain's filtered period jitter in the step (section 20), unchanged. Criterion 3: the +10 kHz level correction of every stream of a real deck, the end-to-end validation of the injected sources on the settled candidate, the level of the held white sources in the earlier `T/40` decks held 2.5 ns, and the resistor body's thermal noise, which has no AC reference in ngspice-47 (sections 18 and 20). The PHASE-NOISE row of the candidate, not measured: twenty independent spectra at a 1 kHz ENBW need records of tens of milliseconds (section 8's controls ran 34 ms), which the settled start shortens by the start-up alone. The two samples in 400,000 at which the engine's sequence differs from the Python reference, and the split of a deck list by the fleet client (klayout-tools#10375), as in section 20. Both DUT rows.

## 24. The corrected `ss.txt` prefix of `seed_t200_mot` in the section 23 twins table — 2026-12-23

This entry supersedes one cell of section 23. In the table "The halved-step pair: the deterministic and the motional-only decks" the `ss.txt` (first 16) prefix of `seed_t200_mot` is recorded as `c7515a325d595e3`, fifteen characters in a column of sixteen. The verified prefix is **`c7515a325d595e30`**. The fifteen recorded characters are the first fifteen of the digest, and the character lost in transcription is the sixteenth, a `0`. No reading of section 23 changes. Its text stands as written: this record is append-only, and a later entry supersedes by saying why.

### The collection

Section 23's twins job `klt-sim-bbb056a681fa` was collected again on 2026-12-23 with that section's Reproduce block, from a host with a fleet-configured `klt` on `PATH` (klt 0.10.11.dev501+g72696387378a): `seeded_pair.py` composed the six decks at their recorded SHA-256 prefixes and dry-ran the three requests `valid`, and `noise.klt_sim(…, "--backend", "batch", "--attach", "klt-sim-bbb056a681fa")` brought the job back into a fresh directory. `klt sim --job-status klt-sim-bbb056a681fa` reads `done`, 900 s, an `m6i.4xlarge` Spot instance in `us-east-1`. Every unit is `pass` with `exit_code` 0. The runner is klt 0.10.0 (`runner_compatibility: match`) on ngspice-47, and it grades the PDK revision of the job `match` (`open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`).

The SHA-256 of `seed_t200_mot/ss.txt` (9,464,091 bytes) is `c7515a325d595e305d444772593da6bc1e1b1691769623831ff6a7482a61671f`, by `sha256sum` on the collected file. Two more records carry the same digest: the `output_sha256` the runner wrote into the unit's `unit.json`, bound to the executed deck `17a01243cea27474…`, `pass`, exit 0 and 889.371 s, and the manifest `noise.seal_report` took as the report came back, against which `noise.collected_units` held the file before it was read.

The eight prefixes of section 23's table, as the collection gives them:

| Unit | Deck SHA-256 (first 16) | `jit.txt` (first 16) | `ss.txt` (first 16) | Unit (s) | Against section 23 |
|---|---|---|---|---:|---|
| `seed_t100_det` | `169a4bad93fdb1aa` | `8dbaaeec8a4afda0` | `7302e002bb4cb4bf` | 532.0 | agrees |
| `seed_t200_det` | `c2f81f308dafe512` | `d72dac6ba8855dc1` | `827406d394b7658e` | 860.5 | agrees |
| `seed_t100_mot` | `4b61d7052ae9426b` | `3cc6ac7bed3483a4` | `881c042491f70dbd` | 544.5 | agrees |
| `seed_t200_mot` | `17a01243cea27474` | `1c762e2cf57c9125` | `c7515a325d595e30` | 889.4 | `ss.txt` cell superseded by this entry |

The four units read as section 23 records them: swing 4.631920 / 4.631925, 4.630515 / 4.630521, 4.631190 / 4.631196 and 4.630793 / 4.630798 V in the last two windows, filtered RMS 11.01, 1.16, 12.72 and 1.49 ps, and the comparison lines `det: 11.01 -> 1.16 ps filtered RMS, 89.4% change, within tolerance: False` and `mot: 12.72 -> 1.49 ps filtered RMS, 88.3% change, within tolerance: False`.

### What holds the columns

`NoiseRecord` in `sim/tests/test_noise.py` reads this record and holds every table column headed `(first N)` to cells of N lowercase hex digits in backticks, `a / b` where a column carries a deck and its export, and empty only in a row that names no file; a heading that says `(first` and names no width is refused as well. A prefix that loses a character on its way into the record fails `sim/tests`, which CI runs on every pull request. The cell superseded here is the one the check accepts, and only as the first fifteen characters of the digest this entry records.

### Reproduce

From the repository root, set `PDK_ROOT` to the pinned installation and use a fleet-configured `klt` on `PATH`. Compose the six decks, which checks the recorded deck hashes, then collect the twins job into a fresh directory. The script prints each unit's files with their full SHA-256.

```sh
PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/seeded_pair.py
PDK_ROOT=$HOME/.ciel PYTHONPATH=sim python3 - <<'PYCODE'
from pathlib import Path
from tempfile import mkdtemp
from harness import noise

root = Path("sim/noise-qualification/_build/fleet/seeded")
archive = Path(mkdtemp(prefix="collection-", dir=root))
request = root / "twins" / "decks" / "batch.json"
out = archive / "klt-sim-bbb056a681fa"
report = noise.klt_sim(request, out, "--backend", "batch", "--attach", "klt-sim-bbb056a681fa")
if report.get("status") != "pass":
    raise SystemExit(report)
for name, unit in noise.collected_units(report, out, request.parent).items():
    print(name, unit["status"], unit["duration_s"], unit["deck_sha256"], unit["files"])
PYCODE
```

The `seed_t200_mot` line reads `pass 889.371 17a01243cea27474095911e28b01f54fec5eaffd028c3053541bdabfbc4071e2 {'ss.txt': 'c7515a325d595e305d444772593da6bc1e1b1691769623831ff6a7482a61671f', 'jit.txt': '1c762e2cf57c9125c8148b656fbc7e2f34c9fd40a9375b65873e440701c61265'}`. `PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.NoiseRecord` holds the record's prefix columns, and the superseded cell to this entry.

## 25. Held-source levels at +10 kHz for the nominal deck — 2026-12-23

Of the 48 sources in the nominal v1 deck, 42 at the 2.5 ns hold and 39 at the 1.25 ns hold reproduced their target input density within ±1.5 dB in a second window after fitting a gain in the first. The largest residual was 2.73 dB. A gain determined from one window therefore fails the section 13 calibration tolerance for some sources in the next window. Both DUT rows remain `incomplete` against the draft at `e51a57f`.

### Source measurements

Section 23 supplies the source assignments from the nominal N, tt, 25 °C, 3.30 V decks with the output buffer and 50 fF load. Their SHA-256 prefixes are `b3f2b4856d5b6758` at T/100 and `331a38171d3cf60b` at T/200. Section 24's correction of a `ss.txt` digest in section 23 changes no reading used here. The candidate is `pierce_osc_v1.spice` at `ff4804f`. Each hold uses the crystal motional source, 25 MOS thermal sources, the white inputs of 20 MOS flicker networks and two resistor sources. The calculation uses the actual stream and integer shift of each source, including shift zero for the crystal. [Per-source levels and gains](shifted-source-levels-20261223.csv)

We evaluated the held sequences beyond the duration of the section 23 jitter decks. Starting at 15 ms follows section 14's allowance for startup. To match the 34 ms planted-clock control of section 13, we discarded 220 µs and evaluated 22 consecutive 1.51 ms segments per window. The first window covers [15.22, 48.44) ms and the second [48.44, 81.66) ms. Each segment uses a linear detrend, a periodic Hann window (993.38 Hz ENBW) and a Fourier coefficient at exactly +10 kHz. The two windows are disjoint in time. The four deterministic base streams and their shifted copies can be correlated, so the segment count alone cannot establish statistical independence.

The CSV gives the mean one-sided periodogram in each window relative to the nominal unit-amplitude PSD of `2 NT`, including the zero-order hold power response. For a first-window level of `d` dB the fitted amplitude multiplier is `10^(-d/20)`. Applying it to the same source in the second window leaves a level of `d_second − d_first` dB. Unity gain in the second window is the reference for the raw counts below.

| Hold | First-window level range (dB) | First window within ±1.5 dB, raw | Fitted amplitude multiplier | Second window within ±1.5 dB, raw → corrected | Corrected second-window range (dB) |
|---|---:|---:|---:|---:|---:|
| 2.5 ns (T/100) | −4.31 to +0.03 | 10/48 | 0.997 to 1.642 | 13/48 → 42/48 | −2.69 to +2.28 |
| 1.25 ns (T/200) | −7.73 to +2.28 | 16/48 | 0.769 to 2.435 | 22/48 → 39/48 | −2.12 to +2.73 |

The largest second-window errors were on the bias diode `mnbd`. Its thermal stream at T/100 was 2.69 dB low and its flicker input at T/200 was 2.73 dB high after correction. The motional source alone stayed within tolerance at both holds (+0.53 and −0.60 dB). These are input levels at a single offset. A broadband gain would also change the injected noise in the jitter band. Deriving a correction for CLK_OUT requires the device and circuit transfer over frequency and switching phase.

### Planted 24 MHz clock

The sustaining pair's `mdp2` flicker input uses stream 3 and shift 4,000,012. We connected that white input to the phase modulator of an ideal 24 MHz clock. At each hold we multiplied the source amplitude by its first-window gain and kept that multiplier for the second run. The target at +10 kHz was `Sφ = 2 × 10⁻¹² rad²/Hz`, equivalent to −120 dBc/Hz. Each 34 ms deck advanced the source index by its window start minus the 220 µs estimator discard. The clock used the four 6 MHz filter poles of section 13, a 2.60417 ns export step, a 0.65104 ns maximum timestep, seed 20261221 and ngspice-47 (build 2026-12-07 11:16:27 UTC). Each export contained 13,056,001 CLK samples and gave 22 spectra at 993.38 Hz ENBW.

| Hold | Window | Deck shift | Carrier (Hz) | Sφ (10⁻¹² rad²/Hz) | L (dBc/Hz) | Predicted / measured error from plant (dB) | Deck / waveform SHA-256 (first 16) |
|---|---|---:|---:|---:|---:|---:|---|
| 2.5 ns | Fit | 10,000,012 | 23,999,999.870 | 2.08625 | −119.81665 | 0 / +0.18335 | `30c262a92f2ba6bb` / `958d54b08b166248` |
| 2.5 ns | Second | 23,288,012 | 23,999,999.853 | 2.85267 | −118.45778 | +1.55332 / +1.54222 | `3974a54746ff8717` / `09f01fc42634d33f` |
| 1.25 ns | Fit | 16,000,012 | 24,000,000.159 | 2.18857 | −119.60869 | 0 / +0.39131 | `0a98b3c0ab727684` / `21ab199b84600789` |
| 1.25 ns | Second | 42,576,012 | 24,000,000.093 | 2.76783 | −118.58891 | +1.32441 / +1.41109 | `3bdd254115384dec` / `3823cdb8f23a2d27` |

The row check rejected all four controls against −130 dBc/Hz. In the second window, the 2.5 ns clock missed the ±1.5 dB plant tolerance by 0.042 dB and the 1.25 ns clock met it. This exercises one shifted input through the phase estimator. The actual flicker shaping, noise during device switching and transfer to buffered CLK_OUT still need end-to-end validation on the settled oscillator. The T/200 to T/400 jitter convergence comparison and the long DUT phase record are also outstanding.

### Reproduce

Run from the repository root. The first command evaluates the source sequences from the recorded nominal source map. The recorded run used PyPy 8.0.1 (Python 3.11.17, Linux x86-64). CPython 3.12.3 reproduced the displayed `mdp2` flicker row at 2.5 ns. The CSV SHA-256 is `a5334aab532b4516a6bd31a7005b94c84948095f292561ce82238429972ba08c`.

```sh
record=sim/noise-qualification
mkdir -p "$record/_build"
out=$(mktemp -d "$record/_build/offset-XXXXXXXX")
python3 "$record/shifted_source_levels.py" --workers 4 > "$out/levels.csv"
cmp "$out/levels.csv" "$record/shifted-source-levels-20261223.csv"
```

With ngspice-47 on PATH, reproduce the four clock measurements from the recorded gains. Each run saves its deck, simulator log and raw `pn.txt` under the supplied directory. The JSON lines report the carrier, PSD, SSB level, verdict and full deck and export digests.

```sh
python3 "$record/shifted_source_levels.py" --planted "$out/clocks" --workers 2
PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.HeldNoiseSource test_noise.PhaseNoiseControls test_noise.SeededStart test_noise.NoiseRecord
```

## 26. The jitter pair at `T/400` and `T/800`, 24 phase-noise realizations at `T/200`, and the MOS sources against AC noise — 2026-12-23

**PERIOD-JITTER.** The every-source reading meets the draft's 5 % rule for the first time. It is 1.938 ps RMS at `T/400` and 1.884 ps at `T/800`, with the hold halved and the export rate doubled: a change of 2.8 %, against a limit of 10 ps. This is one noise realization at each step, and eight others at `T/400` spread from 1.71 to 3.26 ps. From `T/200` to `T/400` the reading changes by 20.7 %, which fails the rule.

**PHASE-NOISE.** There is still no estimate. The 24 realizations at `T/200` supply the draft's 20 spectra at 993 Hz ENBW, but the deck does not stay in one state at that step. In 11 of them the raw period RMS leaves its 2 to 4 ps level during the measured segment and reaches up to 29 ps. The pooled −119.9 dBc/Hz comes from those 11 records. It is recorded here as a failed measurement and says nothing about the −130 dBc/Hz limit. At `T/400` none of eight sequences locks into that state, though three show a weaker form of it.

**Sources.** With all 45 MOS sources running in the static candidate, the noise at four nodes is within 1.2 dB of ngspice's AC noise from 7 kHz to 30 MHz.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23. The readings are in [settled-records-20261223.csv](settled-records-20261223.csv) and the raw periods in blocks of 1000 in [settled-record-states-20261223.csv](settled-record-states-20261223.csv).

### Step comparison of the jitter record

Each record is the last 10,001 CLK_OUT edges of 0.55 ms, read through the 200 MHz digital filter. The hold is six maximum steps except where the table says otherwise.

| Deck, step, hold | Settled | Filtered RMS / adjacent (ps) | Raw RMS (ps) | Run (s) | SHA-256 deck / `jit.txt` (first 16) |
|---|---|---:|---:|---:|---|
| every source, `T/200`, 1.25 ns | yes | 2.4443 / 3.0669 | 2.1651 | 581 | `9454a8e8cdd954d7` / `ff3dbf399cb880b5` |
| every source, `T/400`, 0.625 ns | yes | 1.9382 / 3.2178 | 1.9474 | 1069 | `1516ebcad6559a73` / `3ca0a2e733027d1c` |
| every source, `T/800`, 0.3125 ns | yes | 1.8838 / 3.1973 | 1.8882 | 2043 | `4255bde62678838d` / `53b0064a328d963f` |
| every source, `T/400`, 1.25 ns | yes | 1.7368 / 2.9139 | 1.7498 | 1052 | `0924e82fc4868ebf` / `3f079ffcb4bf73a2` |
| no source, `T/200` | no | 1.3465 / 0.3553 | 1.6743 | 164 | `d4a5d45446f245c1` / `3eb8b8cd2f08bf32` |
| no source, `T/400` | yes | 0.1997 / 0.0357 | 0.1420 | 285 | `f9fcaf084c145c85` / `46063eb1b728d5a8` |
| no source, `T/800` | yes | 0.0071 / 0.0031 | 0.0118 | 545 | `ea53f57d31a53c2c` / `90c55c928223774d` |

1. Between `T/400` and `T/800` the noise sequences differ, because the hold differs. The 2.8 % is therefore a comparison of two realizations as well as of two steps.
2. The `T/200` and `T/400` decks with a 1.25 ns hold share one noise sequence. They differ by 28.9 %, so the `T/200` reading is a property of its step.
3. Without a source the pattern left by the solver falls from 1.35 ps at `T/200` to 0.20 ps at `T/400` and 0.007 ps at `T/800`. At `T/200` it is more than half of the every-source reading.

### Phase noise at `T/200`

`phase-a`, `phase-b` and `phase-c` are the every-source `T/200` deck with EN held for 1.85 ms and every source index shifted by 50,000,141 per realization (`noise.REALIZATION_STRIDE`), so that no two sources read the same samples. Each record gives one 1.51 ms segment after the 0.22 ms the demodulator discards. The deck without sources reads −170.9 dBc/Hz.

Every exported sample goes through the demodulator (4.8 GS/s, two or three samples on each clock edge). Reading every fourth one instead moved realization 23 from −137.3 to −144.9 dBc/Hz and realization 1 from −148.7 to −166.0, so a thinned export is no substitute.

| Realization | L(10 kHz) (dBc/Hz) | Carrier − 23,998,000 (Hz) | Filtered RMS (ps) | Raw RMS per 1000 periods from 0.31 ms, min to max (ps) | Alternating blocks of 41 |
|---:|---:|---:|---:|---:|---:|
| 1 | −148.7 | 60.3 | 2.41 | 2.0 to 2.2 | 0 |
| 2 | −128.1 | 59.4 | 2.47 | 2.4 to 10.6 | 0 |
| 3 | −118.7 | 75.0 | 27.70 | 3.7 to 29.3 | 16 |
| 4 | −143.7 | 60.7 | 2.45 | 2.0 to 2.7 | 3 |
| 5 | −143.6 | 60.7 | 2.10 | 2.1 to 3.5 | 0 |
| 6 | −154.5 | 60.4 | 2.10 | 2.5 to 2.8 | 0 |
| 7 | −153.4 | 60.5 | 2.19 | 2.2 to 3.0 | 0 |
| 8 | −137.1 | 67.2 | 27.45 | 24.9 to 27.9 | 41 |
| 9 | −110.7 | 69.8 | 2.93 | 2.3 to 27.9 | 23 |
| 10 | −131.7 | 60.9 | 3.74 | 3.5 to 4.0 | 0 |
| 11 | −152.0 | 60.3 | 2.46 | 2.0 to 2.2 | 0 |
| 12 | −113.4 | 64.3 | 2.46 | 2.1 to 16.3 | 0 |
| 13 | −141.1 | 60.0 | 2.31 | 2.1 to 2.8 | 0 |
| 14 | −121.4 | 60.9 | 4.51 | 3.6 to 8.3 | 0 |
| 15 | −114.5 | 68.7 | 10.91 | 2.3 to 26.2 | 1 |
| 16 | −118.5 | 67.5 | 24.98 | 2.5 to 29.1 | 27 |
| 17 | −131.0 | 61.0 | 2.31 | 2.2 to 5.9 | 0 |
| 18 | −157.1 | 60.7 | 2.38 | 2.3 to 2.9 | 0 |
| 19 | −148.7 | 60.3 | 2.24 | 2.6 to 2.8 | 0 |
| 20 | −115.2 | 81.7 | 7.51 | 2.7 to 19.3 | 0 |
| 21 | −160.1 | 60.6 | 2.46 | 2.0 to 3.8 | 0 |
| 22 | −119.1 | 64.3 | 2.53 | 2.2 to 21.1 | 0 |
| 23 | −137.3 | 62.7 | 2.41 | 2.2 to 3.0 | 2 |
| 24 | −139.0 | 61.5 | 2.40 | 2.2 to 2.9 | 0 |

`summary` calls a record steady when every block that reaches into the measured segment stays under 4 ps. That limit was chosen after seeing the records, so the split describes them and is not a selection rule for an estimate:

| Records | Spectra | L(10 kHz), pooled (dBc/Hz) | Range (dBc/Hz) |
|---|---:|---:|---:|
| all | 24 | −119.9 | −160.1 to −110.7 |
| steady | 13 | −140.3 | −160.1 to −131.7 |
| not steady | 11 | −116.5 | −137.1 to −110.7 |

1. In the disturbed stretches the CLK_OUT edges alternate between two positions from one cycle to the next. The lag-1 correlation of the periods is below −0.9 for whole blocks in 7 realizations, against −0.5 for white edge noise. Realization 8 does this for the entire record.
2. The carrier of realization 8 is 7.0 Hz above that of realization 1. A record that changes state part-way has a frequency step in it, which the estimator reads as phase noise near the carrier. Realization 8, which never leaves the alternating state, reads −137.1 dBc/Hz.
3. The state also reaches the jitter row. The filtered RMS of the 24 records runs from 2.10 to 27.70 ps, and four exceed 10 ps. The `T/200` readings in section 23 and in the table above come from records that stayed quiet, and one record cannot show that.
4. Realization 2 differs in another way: its crystal swing falls from 4.577 V at 100 µs to 4.388 V at the end, where every other record holds 4.630 to 4.631 V. It does the same at `T/400` (4.577 to 4.444 V by 0.55 ms), so this comes with its noise sequence and not with the step. It was not traced further.

### Eight noise sequences at `T/200` and `T/400`

The `step` job repeats realizations 1 to 8 at `T/400` with the same noise sequences (1.25 ns hold) over 0.55 ms. The `T/200` columns are the nine blocks of the phase records that lie in the same interval.

| Realization | Raw RMS per 1000 periods, `T/200` (ps) | `T/400` (ps) | Alternating blocks, `T/200` / `T/400` | Filtered RMS / adjacent, `T/400` (ps) | Settled | SHA-256 deck / `jit.txt` (first 16) |
|---:|---:|---:|---:|---:|---|---|
| 1 | 2.0 to 2.2 | 1.7 to 1.8 | 0 of 9 / 0 of 10 | 1.757 / 2.948 | yes | `a1ab5ff32d971692` / `2fde7fe0203a297e` |
| 2 | 2.4 to 10.6 | 2.1 to 4.7 | 0 of 9 / 0 of 10 | 3.263 / 5.801 | yes | `c2d2e3b88780d3f2` / `d1a6d8a75e8edc0a` |
| 3 | 6.0 to 15.7 | 1.6 to 1.7 | 0 of 9 / 0 of 10 | 1.710 / 2.872 | yes | `60dce29b6b312c02` / `96eb091c09e3b401` |
| 4 | 2.5 to 28.9 | 2.6 to 4.3 | 3 of 9 / 0 of 10 | 2.969 / 5.501 | yes | `7e8085fdd37d9c6b` / `2c95f884db97a794` |
| 5 | 2.1 to 5.0 | 2.0 to 2.9 | 0 of 9 / 0 of 10 | 2.518 / 4.620 | yes | `19f102054173213d` / `15cee324d405d27d` |
| 6 | 2.6 to 2.7 | 1.7 to 1.9 | 0 of 9 / 0 of 10 | 1.756 / 2.951 | yes | `0319f9ba58da7d75` / `fdd3644b7a8bb050` |
| 7 | 2.2 to 2.9 | 1.7 to 1.9 | 0 of 9 / 0 of 10 | 1.753 / 2.945 | yes | `9c984dbe6dba0348` / `09a5fd892be9898a` |
| 8 | 26.4 to 27.6 | 1.6 to 1.8 | 9 of 9 / 0 of 10 | 1.736 / 2.917 | yes | `9f42fc7d883329c5` / `f8271f3dd02c32f7` |

1. No block at `T/400` has a correlation below −0.9, where realizations 4 and 8 alternate at `T/200` in the same interval. With the noise unchanged, the locked alternation comes from the step.
2. `T/400` still shows a weaker form of it. Realizations 2, 4 and 5 rise to between 2.9 and 4.7 ps raw with a correlation down to −0.79, where the other five stay between 1.6 and 1.9 ps.
3. The filtered readings at `T/400` run from 1.71 to 3.26 ps, all inside the 10 ps limit. That spread is far wider than 5 %, so the 2.8 % between the `T/400` and `T/800` records above shows agreement for one quiet realization at each step. It does not show that every realization converges.

### The injected MOS sources against the AC noise of the whole candidate

Sections 14 and 18 checked each source against the AC noise of its own device. This check runs all 45 through the candidate's circuit. `static_injection.py` holds the candidate at its enabled operating point: EN at VDD, the harness load, and the crystal reduced to its shunt capacitance. Nothing oscillates there, so ngspice's `.noise` of the same circuit is the reference. The transient sources come from the same code as the oscillator decks (`dut_injection`, held sources, quiet 1/f networks), at each instance's AC noise at that bias. The resistor sources are left out because the resistor model has no noise in the reference (section 18).

Transient over AC in dB, with the standard error over the eight realizations of 1 ms after 0.1 ms, at a 2.5 ns hold. The AC side includes the hold's own power response.

| Band | xout | nb1 | nb2 | clk |
|---|---:|---:|---:|---:|
| 7–20 kHz | −0.76 ± 0.40 | −0.74 ± 0.41 | −1.12 ± 0.21 | −0.02 ± 0.70 |
| 20–200 kHz | +0.01 ± 0.09 | −0.01 ± 0.09 | +0.15 ± 0.15 | +0.08 ± 0.19 |
| 0.2–1 MHz | −0.39 ± 0.22 | −0.39 ± 0.22 | −0.19 ± 0.17 | +0.12 ± 0.11 |
| 1–3 MHz | −0.47 ± 0.09 | −0.46 ± 0.10 | +0.45 ± 0.12 | −0.24 ± 0.18 |
| 3–10 MHz | −0.12 ± 0.12 | −0.01 ± 0.11 | −0.17 ± 0.11 | +0.14 ± 0.13 |
| 10–30 MHz | −0.25 ± 0.16 | −0.24 ± 0.11 | −0.12 ± 0.10 | +0.09 ± 0.09 |

Readings:

1. Every band is within the ±1.5 dB calibration tolerance of section 13. Three departures exceed three standard errors: −0.47 dB at XOUT and nb1 from 1 to 3 MHz, −1.12 dB at nb2 from 7 to 20 kHz and +0.45 dB at nb2 from 1 to 3 MHz. They were not traced. Section 25 found departures of this size in single held sequences at one offset.
2. The check covers the source levels, the 1/f shaping, the connection of the sources and the circuit's transfer at one static bias. At that bias the buffer behind B1 sits at the rails. It does not test the period-stationary approximation: an oscillating device's noise varies over the period and the injected source keeps its average (section 14).

| Deck | SHA-256 deck / `tran.txt` (first 16) | Run (s) |
|---|---|---:|
| `static_r0` | `7245cfcb37cacf0f` / `6ecc5f2d52f69523` | 107 |
| `static_r1` | `ea9348a17e6281d1` / `f80d21b1fc69e553` | 111 |
| `static_r2` | `9bcf9d2b8ce79211` / `208c4ad40e97dc0e` | 109 |
| `static_r3` | `006361ae40bec41d` / `d229e78019a08d3f` | 108 |
| `static_r4` | `e92576857d1149f2` / `2396a39e9831ae89` | 108 |
| `static_r5` | `c471fdf801d447c8` / `5c2942fe3f9af03f` | 109 |
| `static_r6` | `db54599deccf6bce` / `7132530f23232837` | 106 |
| `static_r7` | `2249b03dcdbe8fdf` / `efde658a61ec2524` | 108 |

### A start that reaches the limit cycle in 100 µs

Section 23's start leaves the ring 0.8 % under its limit cycle at 80 µs and 0.03 % under at 1 ms. Raising the seed removes that tail. Three deterministic `T/200` decks of 150 µs ran locally with the seed at 1.000, 1.010 and 1.016 times `settled_seed()`. The table gives swing / motional RMS current in 256-cycle windows, relative to `seed_t200_det` at 2 ms (4.630521 V, 2.737446 mA):

| Seed factor | Deck SHA-256 (first 16) | 50 µs | 75 µs | 100 µs | 125 µs |
|---:|---|---:|---:|---:|---:|
| 1.000 | `86b9328a094719ca` | +0.267 / −1.253 % | −0.783 / −1.080 % | −0.972 / −0.982 % | −0.911 / −0.905 % |
| 1.010 | `257b334ce73a3e56` | +1.254 / −0.313 % | +0.101 / −0.200 % | −0.143 / −0.162 % | −0.140 / −0.141 % |
| 1.016 | `e08f679b0628399e` | +1.853 / +0.254 % | +0.641 / +0.330 % | +0.345 / +0.333 % | +0.313 / +0.317 % |

Interpolating the current at 125 µs between the last two rows gives zero error at 1.0118, the factor of every seeded deck in this section.

`save_exports=True` adds one `save` line with the five vectors the exports read. Without it ngspice keeps every node at every output point, about 500 vectors with every source, which is some 40 GB for two milliseconds at `T/200`. On 30 µs decks at `T/200` the exports are byte-identical with and without the line: `jit.txt` `06bbab9542570bcf` and `ss.txt` `7b8a3d6c4fcc498d` for the deterministic deck, `784b65bacca65a3a` and `9e4b7d44c2d85d68` with every source. Peak memory of the every-source deck fell from 0.63 to 0.03 GB.

### Fleet

All jobs ran on Spot instances of the `sim` profile with ngspice-47 (build 2026-12-07 11:16:27 UTC), eight decks at a time.

| Job | Id | Instance | Wall (s) |
|---|---|---|---:|
| `series` | `klt-sim-dc0755f34f0e` | c7i.4xlarge | 2058 |
| `phase-a` | `klt-sim-8488f13a3205` | c7i.4xlarge | 2079 |
| `phase-b` | `klt-sim-862e9fc2da47` | c7i.4xlarge | 2380 |
| `phase-c` | `klt-sim-4cb8bb9e346d` | c7i.4xlarge | 2160 |
| `step` | `klt-sim-101545b3d271` | m6i.4xlarge | 1632 |
| static bench | `klt-sim-4ea24eae8993` | m6i.4xlarge | 129 |

### What remains

1. Whether `T/800` is free of the alternation in several realizations, and what in the deck starts it.
2. A PHASE-NOISE record at a step that is. A `T/400` deck with one full segment (1.72 ms) would need about 3350 s by the run times above and a `T/800` deck twice that, so 20 of them need the `simlong` profile or a cheaper deck.
3. The 5 % comparison over several realizations at `T/400` and `T/800`.
4. The effect of the period-stationary approximation on the DUT rows (section 14), which the static comparison cannot test.
5. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/settled_records.py" summary                       # every pooled number above, from the CSVs
python3 "$record/settled_records.py" compose                       # the decks, checked against the CSV by the tests
klt sim "$record/_build/fleet/settled/series/decks/batch.json" --backend batch --submit-only \
    --wait-for-capacity 600 -o "$record/_build/fleet/settled/series/receipt"   # one job after another
python3 "$record/settled_records.py" read series <job-id>          # settled-records-20261223.csv
python3 "$record/settled_records.py" states                        # settled-record-states-20261223.csv
python3 "$record/static_injection.py" compose "$record/_build/static"
python3 "$record/static_injection.py" read "$record/_build/static" <job-id>
PYTHONPATH=sim:sim/tests python3 -m unittest test_noise.SettledRecords test_noise.NoiseRecord
```

The phase-noise columns were computed with a C port of `noise.phase_noise`, because the Python reader needs minutes per record on a loaded host. The committed reader gives identical rows for realizations 1 to 8, and `noise.phase_noise` the same value for realization 23.

## 27. The solver's tolerance at the clock edges, the jitter pair over eight realizations, and an output chain with switching noise — 2026-12-23

**Why the edges alternated.** At its default `trtol` of 7 ngspice takes no smaller steps through the clock edges, so an edge lands where the maximum step happens to put it. That is what started the alternating periods of section 26. With a lower `trtol` no block of periods alternates in any of the 56 records of the candidate below.

**PERIOD-JITTER.** Eight noise sequences at each step now pool to 1.819 ± 0.006 ps RMS at `T/400` and 1.886 ± 0.004 ps at `T/800`, a change of 3.6 %. That is inside the draft's 5 % rule, against a limit of 10 ps. All sixteen records settle, and single sequences stay within 3 % of each other. Section 26 had one sequence at each step.

**PHASE-NOISE.** There is still no estimate. `T/200` with `trtol` 1/4 removes the alternation and fails for another reason: a step count that varies from cycle to cycle modulates the carrier, and 24 records pool to −113.7 dBc/Hz, a property of the step and not of the oscillator. The same spectrum over eight sequences is 22 to 31 dB lower at `T/400` and falls by another 8 to 15 dB from there to `T/800`.

**Sources.** Two approximations of the earlier decks were measured. The held source of section 13 has a fixed error at +10 kHz, up to −8 dB on stream 2, that no number of realizations averages out; streams 4 to 7 replace it for phase noise. In the output chain, 1/f noise that follows the switching gives 20.5 dB more phase noise at +10 kHz than the period average used so far. It is still −152.7 dBc/Hz.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23. This section adds a correction to section 26: some of its phase-noise sources ran 5 to 8 dB low at +10 kHz.

### Why the edges alternate

ngspice accepts a step whose truncation error is up to `trtol` times its tolerance, 7 by default. At that setting the `T/200` deck takes 202 accepted steps per cycle: it runs at its maximum step of 208 ps straight through the edges of the output chain. Where the solver's points fall on an edge then sets where the edge lands, and the next cycle's points follow from this one's.

Six short decks repeat realization 8, the one that alternates for a whole record in section 26, over its first 50 µs. The clock starts at 9.1 µs (12.9 µs in the `T/100` deck). *Edge jitter* is the RMS difference of adjacent periods over √3, which equals the period RMS for white edge noise and hardly sees the ring still settling.

| Probe | Maximum step | Tolerance | Accepted / rejected steps | Accepted per cycle | Edge jitter per 200 periods (ps) | Run (s) | SHA-256 deck / `jit.txt` (first 16) |
|---|---|---|---:|---:|---|---:|---|
| `default` | `T/200` | `trtol=7` | 242,919 / 1,640 | 202 | 20.28, 17.65, 13.01, 9.39 | 44 | `f040a1f002ce09d5` / `19b8cd1411c8f9e0` |
| `chgtol` | `T/200` | `chgtol=1e-16` | 242,382 / 1,321 | 202 | 15.86, 6.76, 8.46, 14.26 | 47 | `42c7ff8d2a625482` / `1ecbd2938e2bc157` |
| `trtol-1` | `T/200` | `trtol=1` | 291,506 / 19,419 | 243 | 6.79, 2.66, 2.03, 2.45 | 51 | `9f8f40ea870e9e74` / `e52440738c9787e0` |
| `trtol-0.3` | `T/200` | `trtol=0.3` | 363,531 / 43,406 | 303 | 6.92, 2.62, 1.56, 1.87 | 65 | `518736cb784e812e` / `7c792d51da35b7a9` |
| `trtol-0.1` | `T/200` | `trtol=0.1` | 446,889 / 71,759 | 372 | 6.88, 2.49, 1.82, 1.64 | 76 | `f1750052dcbc917d` / `edd290176e3d51a1` |
| `t100` | `T/100` | `trtol=0.1` | 378,659 / 91,682 | 315 | 7.53, 4.68, 3.79, 3.74 | 68 | `967bde6dcd8f0c25` / `367a230fe862bec2` |

1. Tightening `chgtol` alone changes nothing: ngspice's tolerance is relative to the charge on the node, so the smaller floor is never the one in force.
2. `trtol=1` adds 41 steps per cycle and brings the last block from 9.4 to 2.5 ps. `trtol=0.3` and `trtol=0.1` reach 1.9 and 1.6 ps.
3. At `T/100` the same tolerance leaves 3.7 ps, so the maximum step still matters.

Realization 4, which locked into the alternation in section 26, was then run for 0.2 ms at two tolerances (the last 2,400 periods, `T/200`):

| Tolerance | Edge jitter per 200 periods (ps) | Run (s) | SHA-256 deck / `jit.txt` (first 16) |
|---|---|---:|---|
| `trtol=1` | 1.92, 2.57, 2.27, 2.36, 2.39, 4.07, 3.94, 2.59, 2.91, 2.48, 2.87 | 215 | `a13a4e19fb5a4f3d` / `97e14cf4e7aa9130` |
| `trtol=0.25` | 2.05, 2.06, 2.25, 1.92, 2.27, 1.67, 2.05, 1.78, 2.04, 2.03, 1.82 | 272 | `589f10e799ee339b` / `6239d7190cf8aab9` |

At `trtol=1` it no longer locks but still rises to 4 ps for a while. At 0.25 it stays between 1.7 and 2.3 ps, so the phase-noise decks use 0.25.

### Eight realizations at each step

The truncation error of the trapezoidal rule lets a step grow with the square root of `trtol`. Halving every step therefore takes half the maximum step and a quarter of `trtol`. The hold is halved and the export rate doubled with it. All decks are the every-source deck of section 26 with its noise sequences 1 to 8: the last 10,001 CLK_OUT edges of 0.55 ms, through the 200 MHz digital filter. The readings are in [edge-steps-20261223.csv](edge-steps-20261223.csv) and the raw periods in blocks of 1000 in [edge-step-states-20261223.csv](edge-step-states-20261223.csv).

Filtered period RMS (ps), by maximum step, `trtol` and hold:

| Realization | `T/200`, 1, 1.25 ns | `T/400`, 1/4, 0.625 ns | `T/800`, 1/16, 0.3125 ns | `T/400`, 1/16, 0.625 ns |
|---:|---:|---:|---:|---:|
| 1 | 10.626 | 1.844 | 1.895 | 1.836 |
| 2 | 7.378 | 1.820 | 1.898 | 1.816 |
| 3 | 4.483 | 1.826 | 1.898 | 1.812 |
| 4 | 6.593 | 1.833 | 1.872 | 1.824 |
| 5 | 5.583 | 1.813 | 1.890 | 1.808 |
| 6 | 6.391 | 1.791 | 1.879 | 1.782 |
| 7 | 5.998 | 1.804 | 1.890 | 1.792 |
| 8 | 4.473 | 1.819 | 1.869 | 1.806 |
| **pooled** | **6.698 ± 0.788** | **1.819 ± 0.006** | **1.886 ± 0.004** | **1.810 ± 0.006** |
| raw, pooled | 7.439 | 1.859 | 1.889 | 1.853 |
| raw, per 1000 periods | 2.98 to 13.58 | 1.74 to 1.97 | 1.78 to 2.01 | 1.74 to 1.97 |
| settled records | 4 | 8 | 8 | 8 |
| accepted steps per cycle | 237 | 504 | 975 | 604 |
| run (s) | 1413 to 1477 | 2061 to 2175 | 2424 to 2562 | 1509 to 1580 |

1. At `T/400` with `trtol` 1/4 all eight records settle and agree within 3 %, and no block of 1000 raw periods leaves 1.74 to 1.97 ps. At the default tolerance and a 1.25 ns hold, realizations 1 to 8 spread from 1.71 to 3.26 ps in section 26. That weaker form of the alternation does not appear here. The hold differs too, and with it the noise waveform, so at `T/400` the change cannot be put down to `trtol` alone. The probes above, which change nothing else, show the effect of `trtol` at `T/200`.
2. A quarter of that `trtol` at the same step and hold changes the pooled reading by 0.5 %.
3. From `T/400` to `T/800` the pooled reading rises by 0.068 ps, 3.6 % of the `T/800` value and inside the 5 % rule. The rise is nine standard errors, so it is real. The halved hold raises a reading and the denser export lowers it: for the output chain alone, computed below, by 3.7 % and 2.1 %. The rest was not traced.
4. `T/200` with `trtol` 1 never alternates, but every record is noisy: 4.5 to 10.6 ps, and four not settled. At the default tolerance the undisturbed records of section 26 read 2.1 to 2.5 ps. The probes above ran this setting for 0.05 and 0.2 ms and did not show it, so a short probe does not qualify a setting.
5. The falling swing of realization 2 (section 26) follows the noise waveform and not the solver. Three decks share that waveform, streams 0 to 3 at a 1.25 ns hold: `T/200` and `T/400` at the default tolerance and `T/200` with `trtol` 1. All three read 4.577 V at 100 µs. The two that end at 0.55 ms read 4.443 and 4.444 V there, and the longer `T/200` one 4.388 V at 1.85 ms. With a shorter hold or the dense streams the waveform is another one, and realization 2 holds 4.630 to 4.632 V like the rest. Which source does it was not traced.

### Phase noise at `T/200` with `trtol` 1/4

`phase-a`, `phase-b` and `phase-c` are the 24 realizations of section 26 with `trtol` 1/4 and every source on a dense stream. Each record gives one 1.51 ms segment at 993 Hz ENBW, read at the full export rate.

| Realization | L(10 kHz) (dBc/Hz) | Carrier − 23,998,000 (Hz) | Filtered RMS (ps) | Raw RMS per 1000 periods, min to max (ps) | Settled |
|---:|---:|---:|---:|---:|---|
| 1 | −115.8 | 157.0 | 3.28 | 2.6 to 4.7 | no |
| 2 | −112.4 | 172.0 | 1.81 | 2.6 to 4.5 | yes |
| 3 | −115.7 | 168.9 | 2.01 | 2.6 to 4.0 | yes |
| 4 | −110.7 | 171.9 | 1.96 | 2.7 to 3.9 | yes |
| 5 | −123.1 | 180.7 | 1.83 | 2.6 to 2.8 | yes |
| 6 | −114.3 | 170.0 | 1.81 | 2.6 to 3.5 | no |
| 7 | −116.1 | 168.7 | 2.40 | 2.6 to 4.1 | yes |
| 8 | −118.0 | 176.7 | 2.01 | 2.6 to 3.5 | yes |
| 9 | −116.4 | 170.4 | 2.28 | 2.6 to 4.0 | no |
| 10 | −120.0 | 183.4 | 1.83 | 2.6 to 2.9 | yes |
| 11 | −113.9 | 171.9 | 1.90 | 2.6 to 3.8 | yes |
| 12 | −127.8 | 177.8 | 1.81 | 2.6 to 2.9 | yes |
| 13 | −109.4 | 179.7 | 1.81 | 2.6 to 2.8 | no |
| 14 | −123.2 | 167.4 | 2.62 | 2.6 to 4.1 | no |
| 15 | −113.3 | 180.4 | 1.78 | 2.6 to 2.8 | yes |
| 16 | −121.3 | 180.9 | 1.80 | 2.6 to 2.9 | yes |
| 17 | −112.4 | 178.5 | 1.82 | 2.5 to 2.9 | no |
| 18 | −106.7 | 174.9 | 2.20 | 2.6 to 3.5 | yes |
| 19 | −124.3 | 179.5 | 1.78 | 2.5 to 2.8 | yes |
| 20 | −128.2 | 179.9 | 1.82 | 2.6 to 2.9 | no |
| 21 | −115.6 | 178.1 | 1.81 | 2.6 to 2.9 | yes |
| 22 | −112.6 | 180.7 | 1.78 | 2.6 to 2.8 | yes |
| 23 | −110.3 | 166.7 | 2.38 | 2.6 to 3.8 | yes |
| 24 | −113.3 | 169.0 | 1.81 | 2.6 to 7.4 | yes |

The 24 records pool to −113.7 ± 0.9 dBc/Hz, and single records read −128.2 to −106.7 dBc/Hz. They have the spectra and the bandwidth the draft asks for, which is all that `phase_ensemble` checks for its `qualified` flag, and the pooled figure would miss the −130 dBc/Hz limit by 16 dB. This is again a failed measurement of the row, for a different reason than in section 26. Nothing locks into an alternating state any more. The solver frequency-modulates the crystal instead.

The trapezoidal rule at a step `h` runs a resonance slow by `f (ω h)² / 12`: 1974 Hz of 24 MHz at `T/200`, 494 Hz at `T/400` and 123 Hz at `T/800`. The carriers show it. At the default tolerance the every-source records of section 26 differ by 1481 Hz between `T/200` and `T/400`, where the formula gives 1480 Hz. A lower `trtol` inserts shorter steps at the clock edges, and the carrier at `T/200` rises from 60 Hz to 157 to 183 Hz over 23,998,000 Hz. How many steps a cycle gets depends on the noise, so the carrier follows it from cycle to cycle.

`edge_steps.py offsets` compares the settings on realizations 1 to 8. It takes the spectrum of the edge times over 10,000 periods, at 3.6 kHz of noise bandwidth: *phase* is the mean of the two edges of each cycle, which is what the fundamental and the row see, and *duty* is half their distance. The last row is section 26's `step` job, collected again with the same hashes. [edge-step-offsets-20261223.csv](edge-step-offsets-20261223.csv) has every record.

| Maximum step, `trtol`, hold | Carrier − 23,998,000 (Hz) | Phase at 10 / 30 / 100 / 1000 kHz (dBc/Hz) | Duty at 10 / 30 / 100 / 1000 kHz (dBc/Hz) |
|---|---:|---:|---:|
| `T/200`, 1, 1.25 ns | 110 to 139 | −109.6 / −119.4 / −125.7 / −133.5 | −123.2 / −126.2 / −127.2 / −135.8 |
| `T/200`, 1/4, 1.25 ns (dense streams) | 157 to 181 | −112.2 / −128.5 / −139.9 / −145.8 | −128.9 / −132.3 / −136.8 / −141.3 |
| `T/400`, 1/4, 0.625 ns | 1558 to 1562 | −134.1 / −144.1 / −144.7 / −147.6 | −133.1 / −133.8 / −136.7 / −143.8 |
| `T/400`, 1/16, 0.625 ns | 1568 to 1569 | −140.6 / −145.7 / −149.3 / −147.9 | −132.2 / −134.4 / −136.7 / −143.5 |
| `T/800`, 1/16, 0.3125 ns | 1915 to 1916 | −148.9 / −151.1 / −150.0 / −149.3 | −133.3 / −141.9 / −141.6 / −147.2 |
| `T/400`, 7 (default), 1.25 ns | 1537 to 1542 | −136.4 / −143.3 / −144.8 / −149.8 | −132.7 / −133.9 / −134.9 / −145.5 |

1. *Phase* at 10 kHz is 22 to 31 dB lower at `T/400` than at `T/200`, and 37 to 39 dB lower at `T/800`. The sources have the same nominal levels in all rows and their streams are off by 8 dB at most (next section), so at `T/200` the reading is the solver's. With `trtol` 1/4 its excess over the `T/400` rows is 5 to 9 dB at 100 kHz and 2 dB at 1 MHz.
2. *Duty* at 10 kHz is −132 to −133 dBc/Hz in all four rows at `T/400` and `T/800`. It does not enter `L(f)`. A reading of the rising edge alone would count it.
3. The lowest phase reading is −148.9 ± 1.1 dBc/Hz, at `T/800`. It is not an estimate of the row: it is eight spectra at 3.6 kHz where the draft asks for 20 at 1 kHz, on streams 0 to 3.
4. From `T/400` to `T/800` the 10 kHz phase falls by another 8 dB with `trtol` 1/16 at both, about six standard errors, and by 15 dB for the pair in which every step is halved. The 30 kHz duty falls by 8 dB. `T/400` is therefore not converged this close to the carrier. The hold changes with the step, and with it the levels of streams 0 to 3, so these records cannot split the fall between the solver and the streams.

### The sources above 10 kHz: a level that averaging could not reach

The held source of section 13 is `frac(m sin(n c))` of the sample index `n`. Such a sequence is a set of about `2 π m` discrete lines, and a realization, which shifts `n`, changes their phases and not their amplitudes. Streams 0 to 3 have multipliers `m` between 1.5e4 and 4.4e4. That gives one line or fewer in each 1 kHz of the 400 MHz band, so the power in the +10 kHz bin is a fixed property of the stream and the hold. More realizations do not average it out.

`edge_steps.py levels` measures it. It puts each of the 48 source sequences of the phase decks through the estimator's window, detrend and bin over the segment the record measures, and pools 24 realizations. [edge-step-source-levels-20261223.csv](edge-step-source-levels-20261223.csv) has every source. By stream, relative to the nominal white level:

| Stream | Sources | Mean (dB) | Range (dB) |
|---:|---:|---:|---:|
| 0 | 12 | +1.75 | +1.32 to +2.27 |
| 1 | 12 | +1.23 | +0.87 to +1.73 |
| 2 | 13 | −6.64 | −8.10 to −4.99 |
| 3 | 11 | −2.12 | −4.14 to −0.18 |
| 4 (dense) | 12 | −0.50 | −3.10 to +0.75 |
| 5 (dense) | 12 | +0.80 | −1.94 to +1.72 |
| 6 (dense) | 13 | +1.11 | −0.63 to +2.81 |
| 7 (dense) | 11 | −0.40 | −1.41 to +1.00 |

The standard error of one source is 0.4 to 1.1 dB, and 24 independent spectra would give 0.8 dB.

1. The phase-noise decks of section 26 ran their stream 2 sources 5 to 8 dB low at +10 kHz. Those include the 1/f noise of the differential pair (`mdp1`, −7.3 dB) and of its tail (`mtail`, −5.8 dB). Section 26 makes no claim from those decks, and none can be made from them now.
2. This is also why stream 2 read 3.1 dB low in section 13's planted clock, and why section 25 found source levels that differ by stream.
3. Streams 4 to 7 (`noise.DENSE_STREAMS`) use multipliers from 5e7 to 2.6e8, which puts over a thousand lines in each kHz. Their pooled levels scatter by about the standard error. Four of the 48 are more than two standard errors from 0 dB, the worst being the thermal noise of `mnm` at −3.10 ± 0.72 dB.
4. At those multipliers the last bits of the sine matter. ngspice folds the argument of `sin` with a rounded 2π, and `noise.engine_sine` does the same. The bench `test_dense_streams_are_the_reference_sequence` compares the engine's sequence with the reference to 1e-9.
5. The dense sequences therefore belong to a build of ngspice. This host and the fleet run the same build (2026-12-07 11:16:27 UTC). The ngspice-45.2 of Ubuntu 26.04, which runs in CI, fuses the multiplication and the subtraction that fold the argument, and gives other samples from the same deck (`fused=True` in the reference). The bench accepts either sequence. The levels above were not measured for the fused one.

The period-jitter decks below keep streams 0 to 3 so that they read the sequences of section 26.

### The output chain with noise that follows the switching

The candidate's decks give each source the period average of its device's noise (section 14), from biases sampled at `T/40`, 1.04 ns apart. The edges inside the output chain take 0.13 to 0.43 ns, after a first buffer edge of 2.7 ns. `chain_noise.py profiles` measures the ten instances again at 136 biases per period, 42 ps apart where the later stages switch, along one period of the noiseless chain at `T/2000` ([chain-profiles.json](chain-profiles.json); record deck `faaf0f6afaa84fa3`, node record `61af5546ff3dae52`, noise map `04b41a853a3107f7`). PSDs are in A²/Hz, the 1/f ones at +10 kHz:

| Instance | Thermal average, decks / resolved | Peak over average | 1/f average, decks / resolved | Decks over resolved | Peak over average |
|---|---|---:|---|---:|---:|
| `mb1n` | 5.51e-24 / 5.52e-24 | 1.8 | 5.50e-22 / 5.33e-22 | 1.03 | 8 |
| `mb1p` | 1.03e-24 / 1.03e-24 | 2.6 | 8.73e-23 / 8.65e-23 | 1.01 | 7 |
| `mb2n` | 4.55e-24 / 4.59e-24 | 3.1 | 5.18e-22 / 1.97e-22 | 2.63 | 78 |
| `mb2p` | 7.43e-24 / 7.49e-24 | 1.5 | 3.43e-23 / 2.96e-23 | 1.16 | 91 |
| `mndb` | 5.94e-24 / 6.19e-24 | 3.0 | 1.55e-22 / 6.26e-23 | 2.48 | 202 |
| `mndc` | 2.86e-23 / 2.87e-23 | 1.0 | 1.10e-22 / 1.30e-22 | 0.84 | 178 |
| `mndd` | 1.89e-23 / 1.89e-23 | 1.5 | 3.50e-22 / 2.22e-22 | 1.57 | 161 |
| `moutn` | 1.86e-23 / 1.94e-23 | 3.0 | 1.83e-21 / 3.32e-22 | 5.52 | 344 |
| `moutp` | 2.46e-23 / 2.46e-23 | 1.5 | 1.07e-22 / 6.02e-23 | 1.78 | 257 |

`mnda` stays off for the whole period and its noise is negligible. The thermal averages hold within 5 %. The 1/f averages of the later stages do not: nearly all their 1/f noise flows during an edge of 100 to 200 ps, and `T/40` either misses that edge or counts it for a whole sample. The 1/f profiles that section 18 multiplied into the chain came from the same `T/40` samples, so its comparison did not resolve those edges either.

**Computed without random records.** Noise at +10 kHz is constant over a clock cycle, so its effect is the shift of the edges under a constant current. `chain_noise.py sensitivity` measures that shift for each instance, with the current constant (as the decks inject it) or following the instance's 1/f profile (deck `4d332f80843a69e1`). The phase of the clock's fundamental moves by the mean of the two edge shifts.

| 1/f source | Rising / falling edge, profile (ps/µA) | L(10 kHz), profile (dBc/Hz) | Rising / falling edge, average (ps/µA) | L(10 kHz), average (dBc/Hz) |
|---|---:|---:|---:|---:|
| `mb1n` | −71.61 / +55.59 | −153.96 | −26.07 / +27.68 | −173.90 |
| `mb1p` | −47.60 / +69.42 | −159.28 | −26.07 / +27.68 | −181.89 |
| `mb2n` | +1.85 / −4.56 | −169.66 | +1.09 / −1.21 | −196.65 |
| `mb2p` | +7.10 / −2.33 | −176.53 | +1.09 / −1.21 | −208.44 |
| `mndb` | −0.05 / +1.53 | −180.17 | −0.42 / +0.29 | −201.11 |
| `mndc` | −1.52 / +0.02 | −181.54 | −0.15 / +0.05 | −205.58 |
| `mndd` | −1.85 / +0.08 | −175.06 | −0.27 / +0.23 | −208.33 |
| `moutn` | +0.05 / −0.35 | −183.38 | +0.09 / −0.07 | −206.72 |
| `moutp` | +0.83 / −0.04 | −187.25 | +0.09 / −0.07 | −219.05 |
| all nine | | **−152.69** | | **−173.23** |

A constant current moves the two edges of a clock in opposite directions, which changes its duty cycle and hardly its phase. A current that differs between the two edges does not cancel this way. The period average therefore understates the chain's 1/f phase noise by 20.5 dB. The part of the response that is even in the current is at most 2 %.

The response to a 0.2 fC pulse at each of the 136 phases (deck `e6cf513be4999be1`) gives the rest: weighted with a source's PSD over the period, it gives the period RMS and the thermal phase noise for any hold of the source.

| Sources | Hold | Raw period RMS, thermal / 1/f / both (ps) | Thermal L(10 kHz) (dBc/Hz) |
|---|---|---:|---:|
| profile | none | 1.450 / 0.665 / 1.595 | −153.10 |
| | 0.3125 ns | 1.427 / 0.663 / 1.573 | −153.23 |
| | 0.625 ns | 1.374 / 0.658 / 1.523 | −153.54 |
| | 1.25 ns | 1.236 / 0.642 / 1.393 | −154.41 |
| average | none | 1.792 / 0.244 / 1.809 | −151.02 |
| | 0.3125 ns | 1.765 / 0.243 / 1.781 | −151.15 |
| | 0.625 ns | 1.701 / 0.242 / 1.718 | −151.45 |
| | 1.25 ns | 1.532 / 0.236 / 1.550 | −152.32 |

The first buffer, `mb1n` and `mb1p`, makes 99 % of the variance in every row, because its output edge is the slow one.

**Against the transient with random sources.** The fleet ran the chain with both forms of the sources on dense streams at the 1.25 ns hold: eight realizations at `T/200` over the length of a phase record, and four of 5,000 periods at `T/800` with `trtol` 1/64.

One property of these records has to be taken out first. The chain is driven at exactly 24 MHz, so an edge falls at the same place between two exported samples in every cycle. The interpolated crossing then moves by more or less than the edge does. `chain_noise.py sensitivity` gives that gain from a `T/16000` record (deck `dfeb5f1bfacedd01`): 1.578 for the rising edge at 200 samples per period and 0.954 at 800.

| Decks | Sources | Raw period RMS, transient (ps) | Computed × gain (ps) | Transient over computed |
|---|---|---:|---:|---:|
| 8 at `T/200`, `trtol` 1/4 | profile | 2.118 ± 0.012 | 1.393 × 1.578 = 2.198 | 0.963 |
| 8 at `T/200`, `trtol` 1/4 | average | 2.386 ± 0.010 | 1.550 × 1.578 = 2.446 | 0.976 |
| 4 at `T/800`, `trtol` 1/64 | profile | 1.254 ± 0.005 | 1.393 × 0.954 = 1.329 | 0.943 |
| 4 at `T/800`, `trtol` 1/64 | average | 1.442 ± 0.007 | 1.550 × 0.954 = 1.479 | 0.975 |

1. The transient delivers the period noise the edge shifts predict, 2 to 6 % (0.2 to 0.5 dB) below it on both grids, with nothing fitted. This is the check section 26 lacked: sources that switch with their instances, compared with an independent calculation. It covers the output chain and not the crystal's driver.
2. The period average overstates the chain's period RMS by 13 % (computed, no hold) and costs little in its total phase noise: thermal and 1/f noise together give −149.9 dBc/Hz with the profiles and −151.0 dBc/Hz with the averages. Both are about 20 dB inside the −130 dBc/Hz limit.
3. A hold of 1.25 ns lowers the period RMS by 13 to 14 %, 0.625 ns by about 5 % and 0.3125 ns by 1.5 %.
4. The candidate's edges do not stay at one place on the export grid, because its carrier is not exactly 24 MHz. Over all positions the gain has an RMS of 1.180 at 200 samples per period, 1.024 at 400 and 1.002 at 800. `T/200` readings of raw period jitter are high for this reason too.
5. The +10 kHz readings of the same `T/200` records are not usable. They pool to −144.6 ± 1.2 dBc/Hz with the profiles and −138.3 ± 1.7 dBc/Hz with the averages, where −150.5 and −152.3 are computed at that hold. Two of the eight records with averages read −134.2 and −132.6 dBc/Hz. This was not traced.

### Fleet

All jobs ran on Spot instances with ngspice-47, eight decks at a time.

| Job | Id | Profile | Instance | Decks | Wall (s) |
|---|---|---|---|---:|---:|
| `pair` | `klt-sim-0ad256c2d782` | `sim` | c7i.4xlarge | 16 | 2193 |
| `half` | `klt-sim-01c0b832ea14` | `sim` | c7i.4xlarge | 8 | 2578 |
| `fine` | `klt-sim-4c39a5ade1e2` | `sim` | c7i.4xlarge | 8 | 1595 |
| `phase-a` | `klt-sim-af9b9c56afd6` | `simlong` | m7i.4xlarge | 8 | 2950 |
| `phase-b` | `klt-sim-737a43640283` | `simlong` | m7i.4xlarge | 8 | 3040 |
| `phase-c` | `klt-sim-ed7ae236eb76` | `simlong` | m7i.4xlarge | 8 | 3002 |
| `chain-cyclo` | `klt-sim-e33f4d8f6c1e` | `sim` | c7i.4xlarge | 8 | 1910 |
| `chain-stationary` | `klt-sim-2b0bcc06337f` | `sim` | c7i.4xlarge | 8 | 1525 |
| `chain-fine` | `klt-sim-b2070e616029` | `sim` | c7i.4xlarge | 8 | 665 |

`half`, `phase-c` and `chain-fine` were first refused for capacity through a full 600 s wait and accepted on the second submission. Job `klt-sim-09042ca54554` was submitted with an earlier form of the chain decks, was stopped while it waited for capacity and never launched. The probes and the decks of `chain_noise.py` are single runs on the host.

### What remains

This list replaces that of section 26.

1. The PHASE-NOISE row. It needs 20 or more records on the dense streams at two steps that agree. By the run times above, a record with one full segment (1.72 ms) takes about 4900 s at `T/400` with `trtol` 1/16 and about 7800 s at `T/800`, so both need the `simlong` profile. The 8 dB between those two settings at 10 kHz has to be explained or shown to be the streams'.
2. Noise that follows the switching in the other 15 MOS instances. Only the output chain was measured at a resolved bias grid. The candidate's decks still give every source its period average.
3. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/edge_steps.py" summary              # every pooled number above, from the CSVs
python3 "$record/edge_steps.py" compose              # the decks, checked against the CSV by the tests
klt sim "$record/_build/fleet/edges/pair/decks/batch.json" --backend batch --submit-only \
    --wait-for-capacity 600 -o "$record/_build/fleet/edges/pair/receipt"   # one job after another
python3 "$record/edge_steps.py" read pair <job-id>   # edge-steps-20261223.csv, one job after another
python3 "$record/edge_steps.py" states               # edge-step-states-20261223.csv
python3 "$record/edge_steps.py" offsets 2            # edge-step-offsets-20261223.csv
python3 "$record/edge_steps.py" levels 2             # edge-step-source-levels-20261223.csv
python3 "$record/chain_noise.py" profiles            # chain-profiles.json and its averages
python3 "$record/chain_noise.py" sensitivity         # the output chain without random records
python3 "$record/edge_steps.py" probe trtol-1        # one short deck; PROBES lists them
cd sim/tests && python3 -m unittest test_noise.EdgeSteps test_benches.NoiseControlBenches test_benches.DeviceNoiseBenches
```

## 28. The dense streams at `T/400`: eight phase records and three corners of the solver-or-streams square — 2026-12-23

**The square, three corners of four.** Section 27 could not say whether the 8 dB between its `T/400` and `T/800` records at +10 kHz is the solver's or the sparse streams'. At `T/400` the dense streams read −141.7 dBc/Hz against −140.6 on the sparse ones, 1.2 dB apart where eight spectra scatter by about 1 dB. The reading at that step is not the streams'. The dense `T/800` corner, which decides the 8 dB, is submitted and not collected.

**PHASE-NOISE.** Eight records at `T/400` with `trtol` 1/16, on the dense streams and at the row's resolution, pool to −140.78 ± 1.41 dBc/Hz (8 spectra at 986.8 Hz ENBW). Section 27's 24 at `T/200` gave −113.7. Every record settles. Eight spectra are fewer than the draft's 20 and no two steps agree, so there is still no estimate of the row.

**PERIOD-JITTER** on the dense streams at `T/400`: 1.820 ± 0.006 ps RMS over eight sequences, where the sparse ones gave 1.810 ± 0.006 ps.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, with every source on the dense streams 4 to 7 (`noise.DENSE_STREAMS`). The sources still give every device its period average (section 27).

### The square: solver or streams

`dense_steps.py` moves the every-source deck of section 26 to the dense streams at the step and tolerance of section 27's `fine` job. Its `split-400` and `split-800` jobs are the dense twins of `fine` and `half`: the same eight noise sequences, step, hold, tolerance and length, with only the 48 held sources on other streams. A test checks that the decks differ in nothing else. With section 27's records they make a square: across a row the solver changes, across a column the streams.

| Streams, maximum step, `trtol`, hold | Carrier (Hz) | Phase at 10 / 30 / 100 / 1000 kHz (dBc/Hz) | Duty at 10 / 30 / 100 / 1000 kHz (dBc/Hz) |
|---|---:|---|---|
| Sparse, `T/400`, 1/16, 0.625 ns (section 27, `fine`) | 23999568.2 to 23999569.3 | −140.6 / −145.7 / −149.3 / −147.9 | −132.2 / −134.4 / −136.7 / −143.5 |
| Dense, `T/400`, 1/16, 0.625 ns | 23999568.2 to 23999569.5 | −141.7 / −148.1 / −146.0 / −152.4 | −130.6 / −133.8 / −137.8 / −145.9 |
| Sparse, `T/800`, 1/16, 0.3125 ns (section 27, `half`) | 23999914.9 to 23999915.5 | −148.9 / −151.1 / −150.0 / −149.3 | −133.3 / −141.9 / −141.6 / −147.2 |
| Dense, `T/800`, 1/16, 0.3125 ns | | | |

Eight records of 10,000 periods stand behind every cell, at 3.6 kHz of noise bandwidth. The dense rows are in [dense-step-offsets-20261223.csv](dense-step-offsets-20261223.csv).

| Change (dB) | Phase at 10 / 30 / 100 / 1000 kHz | Duty at 10 / 30 / 100 / 1000 kHz |
|---|---|---|
| Sparse to dense at `T/400` | −1.18 / −2.44 / +3.32 / −4.48 | +1.59 / +0.66 / −1.13 / −2.40 |
| `T/400` to `T/800`, sparse streams | −8.36 / −5.48 / −0.66 / −1.45 | −1.04 / −7.45 / −4.85 / −3.70 |
| `T/400` to `T/800`, dense streams | | |

1. At +10 kHz the streams move the `T/400` reading by −1.18 dB, inside the scatter of eight spectra. What that step reads is what the solver makes of the noise. Section 27's 8 dB is not explained at `T/400` by the streams.
2. At 100 kHz and 1 MHz the streams move it by +3.32 and −4.48 dB, more than that scatter. A sparse stream holds about one line in each kilohertz, and which of them fall in a bin is a property of the stream (section 27). Away from the carrier the dense streams are the ones to read with.
3. The sparse levels at +10 kHz were measured in sections 25 and 27 at the 2.5 ns and 1.25 ns holds, not at 0.625 ns or 0.3125 ns. The sparse row's 8.36 dB can therefore still be the streams' change of level from one hold to the other. The dense `T/800` corner settles it.
4. Duty at +10 kHz changes by −1.04 dB from `T/400` to `T/800` on the sparse streams, inside the scatter, where the phase falls by 8.36 dB. A noise that moves the crystal's frequency moves both edges of the clock together and leaves their distance alone (section 27), so the duty spectrum does not carry that fall.

### Eight phase records at `T/400`

`dense-a` is realizations 1 to 8 of the every-source deck at `T/400` with `trtol` 1/16, on the dense streams, over the length of a phase record. Each gives one 1.51 ms segment at 986.8 Hz ENBW, read by `noise.phase_noise` at the full export rate. A record is section 27's `phase_lte` deck with the maximum step, the hold and the export grid changed for `T/400`, `trtol` quartered to 1/16 and the streams replaced; a test checks that nothing else differs.

| Realization | L(10 kHz) (dBc/Hz) | Carrier (Hz) | Filtered RMS (ps) | Raw RMS per 1000 periods, min to max (ps) | Settled | Run (s) | SHA-256 deck / `jit.txt` (first 16) |
|---:|---:|---:|---:|---|---|---:|---|
| 1 | -151.4 | 23999568.0 | 1.83 | 1.74 to 1.98 | yes | 6154 | `e6656761f11a2896` / `be621f55e66b3484` |
| 2 | -139.1 | 23999568.9 | 1.83 | 1.71 to 2.00 | yes | 6224 | `fb058ed9aa7e9026` / `57aea271fc906825` |
| 3 | -142.5 | 23999567.5 | 1.84 | 1.73 to 2.00 | yes | 6014 | `b081d82d54a1349f` / `f06cd91a37004905` |
| 4 | -146.2 | 23999568.6 | 1.82 | 1.73 to 1.97 | yes | 6076 | `0781cc6db33db8c7` / `9c0bb11a51c3ba2c` |
| 5 | -135.9 | 23999567.1 | 1.80 | 1.74 to 1.97 | yes | 5770 | `11ab316f0c69b768` / `224623b8a2de9ed5` |
| 6 | -137.7 | 23999567.6 | 1.83 | 1.80 to 1.96 | yes | 5981 | `e9f25bc76f51d6ea` / `dc19c8f2f774ea53` |
| 7 | -145.6 | 23999569.0 | 1.83 | 1.78 to 2.01 | yes | 6085 | `5d3323568688c093` / `f616ca6fa8dea417` |
| 8 | -152.0 | 23999567.9 | 1.82 | 1.70 to 1.96 | yes | 6051 | `0786632570cc2882` / `59c852ac3a75fe5f` |

The readings are in [dense-steps-20261223.csv](dense-steps-20261223.csv) and the raw periods in blocks of 1000 in [dense-step-states-20261223.csv](dense-step-states-20261223.csv). The eight pool to **−140.78 ± 1.41 dBc/Hz**: `noise.phase_ensemble` weighs each record as one spectrum and takes the scatter of the record values as the standard error of their mean. Eight spectra are under the draft's 20, so its `qualified` flag is false.

1. All eight records are steady. No block of 1000 raw periods leaves 1.70 to 2.01 ps and none alternates. At `T/200` with `trtol` 1/4, section 27 had 9 of 24 records unsteady, with raw blocks to 7.4 ps.
2. From `T/200` to `T/400` the pooled reading falls by 27.1 dB, from −113.7 ± 0.9. The sparse streams fall by another 8.4 dB from `T/400` to `T/800` (table above). No two steps agree, so the row has no estimate. For the sources these decks use it reads at or below the lowest of the three, and those sources are not yet the qualified ones (section 27).
3. The same eight realizations read −141.7 dBc/Hz over a jitter record at 3.6 kHz of noise bandwidth and −140.78 over the phase records at 986.8 Hz.
4. Each record accepted 25.7 to 27.1 M steps, 579 to 611 per cycle over 44,400 cycles, and rejected 2.7 to 3.2 M. On an m7i.4xlarge it ran 5770 to 6224 s.

### Period jitter on the dense streams

`split-400` is realizations 1 to 8 over a jitter record at `T/400` with `trtol` 1/16: the last 10,001 CLK_OUT edges of 0.55 ms, through the 200 MHz digital filter. It is section 27's `fine` job on the dense streams.

| Realization | Filtered RMS (ps), `T/400` | `T/800` |
|---:|---:|---:|
| 1 | 1.799 | |
| 2 | 1.797 | |
| 3 | 1.824 | |
| 4 | 1.828 | |
| 5 | 1.839 | |
| 6 | 1.823 | |
| 7 | 1.847 | |
| 8 | 1.806 | |
| **pooled** | **1.820 ± 0.006** | |
| raw, pooled | 1.863 | |
| settled records | 8 | |

| Unit | Deck SHA-256 (first 16) | `jit.txt` (first 16) |
|---|---|---|
| `dsplit_t400_r01` | `4338535686f63d51` | `e4cad516490798bf` |
| `dsplit_t400_r02` | `b19118793cfb1164` | `27ca46a218b31e11` |
| `dsplit_t400_r03` | `018464950d1387f0` | `fe6fa823096c1158` |
| `dsplit_t400_r04` | `2bdf327e531db848` | `5bd7f4914bbafe5c` |
| `dsplit_t400_r05` | `94b544e956c42faf` | `bd51010ffb0663fa` |
| `dsplit_t400_r06` | `8aa0abcb96450c43` | `b8366adf6eb48f54` |
| `dsplit_t400_r07` | `570a84af2b3f1d6a` | `b4ff636c6460fe9d` |
| `dsplit_t400_r08` | `0ea97c804a91a60d` | `9f9bf37f1bbc6117` |

At this step and tolerance the sparse streams gave 1.810 ± 0.006 ps (section 27). The `T/800` column is the `split-800` job, not collected.

### Fleet

All jobs ran on Spot instances with ngspice-47, eight decks at a time.

| Job | Id | Profile | Instance | Decks | Wall (s) |
|---|---|---|---|---:|---:|
| `split-400` | `klt-sim-c0c4d507bbb9` | `sim` | c7i.4xlarge | 8 | 1616 |
| `dense-a` | `klt-sim-a2984eaf8efd` | `simlong` | m7i.4xlarge | 8 | 6245 |

Five more submissions did not come back.

1. `split-800` as `klt-sim-d1c02c9d8bf5` (`sim`, c7i.4xlarge) and `dense-b` as `klt-sim-c02cfe91cfc9` (`simlong`, m6i.4xlarge) were reclaimed by Spot about half an hour in.
2. `split-800` as `klt-sim-4d46c4596754` (`sim`, m6i.4xlarge) ended at 3491 s, 31 s after that profile's unit bound of 3460 s, with the aggregate status of its units an error. Its report carries no engine version, so `read` refuses it (`engine_version_unmet`). The same decks take 2424 to 2562 s on a c7i.4xlarge (section 27).
3. `dense-c` as `klt-sim-ecd753879930` (`simlong`, m6i.4xlarge) ended at 7029 s, 29 s after the `simlong` unit bound of 7000 s, with `job command exited 4`.

The per-unit statuses of the two failed jobs were not read. Their times put the unit bound at the cause, and the fleet assigns the instance: the same deck ran 5770 to 6224 s on an m7i.4xlarge and was still going at 7000 s on an m6i.4xlarge. Every job of `dense_steps.py` is therefore composed on `simlong` from now on, whose 7000 s unit bound holds the `T/800` jitter record on either instance. `split-400` ran before that change, on `sim`.

Submitted and running when this was written:

| Job | Id | Profile | Instance | Launched (UTC) | Decks |
|---|---|---|---|---|---:|
| `dense-b` | `klt-sim-25164dcde67a` | `simlong` | m6i.4xlarge | 12:39:30 | 8 |
| `split-800` | `klt-sim-ba6019dc9ad3` | `simlong` | m6i.4xlarge | 13:40:45 | 8 |

`dense-b` runs on an m6i.4xlarge as well, where `dense-c` reached the unit bound; it ends at about 14:37 UTC. The `dsplit_t800_r01` to `r08` decks hash to `f049327201f42f75`, `cf3b2ba1abbd5271`, `ea19a24a507acdfe`, `30d2d5d74faac1d5`, `7e812ddf19dc9085`, `1fad78ac847eb444`, `372d5abdbf899dd7` and `3ce2d68593af467e`.

### What remains

This list replaces that of section 27.

1. Collect `klt-sim-ba6019dc9ad3`. Its eight records complete the square and decide whether the 8 dB from `T/400` to `T/800` at +10 kHz is the solver's.
2. The other sixteen `T/400` phase records, `dense-b` and `dense-c`, for the draft's 20 spectra. `dense-c` was killed at the unit bound on an m6i.4xlarge and needs a resubmission; `dense-b` runs on one.
3. The PHASE-NOISE row needs two steps that agree at the row's length. A `T/800` record of 1.85 ms takes 2424 to 2562 s per 0.55 ms on a c7i.4xlarge, so 8200 to 8600 s as one unit, above the `simlong` ceiling of 7200 s. It needs a longer ceiling, a continuation of one transient across jobs, or a setting that costs less.
4. Noise that follows the switching in the other 15 MOS instances, the crystal's driver among them (criterion 3). These records still use the period averages.
5. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/dense_steps.py" summary              # every pooled number above, from the CSVs
python3 "$record/dense_steps.py" compose              # the decks, checked against the CSV by the tests
klt sim "$record/_build/fleet/dense/split-800/decks/batch.json" --backend batch --submit-only \
    --wait-for-capacity 600 -o "$record/_build/fleet/dense/split-800/receipt"   # one job after another
python3 "$record/dense_steps.py" read split-400 klt-sim-c0c4d507bbb9   # dense-steps-20261223.csv, one job after another
python3 "$record/dense_steps.py" states split-400 dense-a             # dense-step-states-20261223.csv
python3 "$record/dense_steps.py" offsets 2                            # dense-step-offsets-20261223.csv
cd sim/tests && python3 -m unittest test_noise.DenseSteps
```

## 29. The fourth corner of the square at `T/800`, and the two phase jobs the unit bound killed — 2026-12-23

**Most of the 8 dB is the sparse streams'.** `split-800` came back (`klt-sim-ba6019dc9ad3`): eight records at `T/800` on the dense streams, every one settled. At +10 kHz they read −144.5 dBc/Hz against −141.7 at `T/400`, a fall of 2.75 ± 1.85 dB, where the sparse streams fall by 8.36 ± 3.26 dB. The standard error of a difference here is the scatter of its records, eight per corner, carried in quadrature. The sparse streams read 1.18 dB above the dense ones at `T/400` and 4.43 dB below them at `T/800`, so 5.6 dB of the 8.4 dB is their own change of level between the 0.625 ns and the 0.3125 ns hold, which section 28 could not rule out. The 2.75 dB that is left is not resolved from zero. On the dense streams, whose level at +10 kHz averages out over realizations (section 27), the step from `T/400` to `T/800` moves that reading by no more than the scatter of eight records.

**PERIOD-JITTER** on the dense streams: 1.820 ± 0.006 ps RMS at `T/400` and 1.889 ± 0.006 ps at `T/800`, eight sequences at each step and all sixteen settled. The change is 3.62 %, inside the draft's 5 % rule, as the sparse streams' 3.6 % was (section 27).

**PHASE-NOISE** has no new estimate. Section 28's eight `T/400` phase records stand at −140.78 ± 1.41 dBc/Hz. The other sixteen did not run: `dense-b` and `dense-c` were killed at the `simlong` unit bound on an m6i.4xlarge, at 83 to 93 % of the record, and four resubmissions of `dense-b` were refused for fleet capacity. Both DUT rows remain `incomplete` against the draft at `e51a57f`.

Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, with every source on the dense streams 4 to 7 and at `trtol` 1/16.

### The square, four corners

| Streams, maximum step, `trtol`, hold | Carrier (Hz) | Phase at 10 / 30 / 100 / 1000 kHz (dBc/Hz) | Duty at 10 / 30 / 100 / 1000 kHz (dBc/Hz) |
|---|---:|---|---|
| Sparse, `T/400`, 1/16, 0.625 ns (section 27, `fine`) | 23999568.2 to 23999569.3 | −140.6 / −145.7 / −149.3 / −147.9 | −132.2 / −134.4 / −136.7 / −143.5 |
| Dense, `T/400`, 1/16, 0.625 ns | 23999568.2 to 23999569.5 | −141.7 / −148.1 / −146.0 / −152.4 | −130.6 / −133.8 / −137.8 / −145.9 |
| Sparse, `T/800`, 1/16, 0.3125 ns (section 27, `half`) | 23999914.9 to 23999915.5 | −148.9 / −151.1 / −150.0 / −149.3 | −133.3 / −141.9 / −141.6 / −147.2 |
| Dense, `T/800`, 1/16, 0.3125 ns | 23999914.9 to 23999915.6 | −144.5 / −145.7 / −150.2 / −149.9 | −131.8 / −135.1 / −138.2 / −141.8 |

Eight records of 10,000 periods stand behind every cell, at 3.6 kHz of noise bandwidth. The new row is in [dense-step-offsets-20261223.csv](dense-step-offsets-20261223.csv).

| Change | Phase at 10 / 30 / 100 / 1000 kHz (dB) | Standard error | Duty at 10 / 30 / 100 / 1000 kHz (dB) | Standard error |
|---|---|---|---|---|
| Sparse to dense at `T/400` | −1.18 / −2.44 / +3.32 / −4.48 | 2.67 / 2.71 / 3.44 / 1.53 | +1.59 / +0.66 / −1.13 / −2.40 | 2.58 / 2.28 / 1.94 / 2.11 |
| `T/400` to `T/800`, sparse streams | −8.36 / −5.48 / −0.66 / −1.45 | 3.26 / 2.24 / 3.27 / 1.45 | −1.04 / −7.45 / −4.85 / −3.70 | 2.78 / 2.17 / 4.05 / 2.52 |
| `T/400` to `T/800`, dense streams | −2.75 / +2.45 / −4.23 / +2.46 | 1.85 / 2.42 / 2.78 / 3.93 | −1.16 / −1.34 / −0.41 / +4.16 | 2.57 / 2.21 / 2.78 / 2.11 |
| Sparse to dense at `T/800` | +4.43 / +5.49 / −0.24 / −0.57 | 2.63 / 1.87 / 2.57 / 3.90 | +1.47 / +6.76 / +3.31 / +5.45 | 2.77 / 2.10 / 4.51 / 2.51 |

1. At +10 kHz the dense streams fall by 2.75 ± 1.85 dB from `T/400` to `T/800` and the sparse ones by 8.36 ± 3.26 dB. The two differ by 5.6 ± 3.7 dB. Section 27's 8 dB is therefore not shown to be the solver's: with the streams held fixed it is inside two standard errors of no change.
2. Away from the carrier no difference is resolved on the dense streams: the changes at 30 kHz, 100 kHz and 1 MHz are +2.45, −4.23 and +2.46 dB, of both signs and with standard errors of 2.4 to 3.9 dB. Of the two changes beyond the scatter in section 28, the sparse streams' 4.48 dB at 1 MHz does not recur at `T/800` (−0.57 ± 3.90 dB) and its 3.32 dB at 100 kHz is −0.24 ± 2.57 dB there.
3. Duty at +10 kHz changes by −1.16 ± 2.57 dB on the dense streams and −1.04 ± 2.78 dB on the sparse ones: by nothing at either, as section 28 found. At 30 kHz the sparse duty falls by 7.45 ± 2.17 dB where the dense duty changes by −1.34 ± 2.21 dB. That fall is the sparse streams' too.
4. The carrier is 23999914.9 to 23999915.6 Hz at `T/800` and 23999568.2 to 23999569.5 Hz at `T/400`, the same range on both kinds of stream: the period the solver returns depends on its step, by 14.4 ppm between these two, and not on the streams.

### The eight `T/800` records

`split-800` is realizations 1 to 8 of the every-source deck at `T/800` with `trtol` 1/16, on the dense streams, over the length of a jitter record: the last 10,001 CLK_OUT edges of 0.55 ms, through the 200 MHz digital filter. The decks hash as section 28 recorded before the job was launched.

| Realization | Filtered RMS (ps), `T/400` | `T/800` | Phase at +10 kHz, `T/800` (dBc/Hz) | Carrier (Hz) | Settled | Run (s) |
|---:|---:|---:|---:|---:|---|---:|
| 1 | 1.799 | 1.887 | -149.83 | 23999915.3 | yes | 3792 |
| 2 | 1.797 | 1.888 | -144.01 | 23999915.2 | yes | 3808 |
| 3 | 1.824 | 1.926 | -145.67 | 23999915.3 | yes | 3670 |
| 4 | 1.828 | 1.888 | -146.25 | 23999915.1 | yes | 3617 |
| 5 | 1.839 | 1.877 | -144.35 | 23999915.1 | yes | 3596 |
| 6 | 1.823 | 1.869 | -143.27 | 23999915.3 | yes | 3775 |
| 7 | 1.847 | 1.887 | -141.19 | 23999915.6 | yes | 3813 |
| 8 | 1.806 | 1.889 | -146.23 | 23999914.9 | yes | 3687 |
| **pooled** | **1.820 ± 0.006** | **1.889 ± 0.006** | **−144.5** | | 8 | |
| raw, pooled | 1.863 | 1.892 | | | | |

| Unit | Deck SHA-256 (first 16) | `jit.txt` (first 16) |
|---|---|---|
| `dsplit_t800_r01` | `f049327201f42f75` | `76b742de0aad903f` |
| `dsplit_t800_r02` | `cf3b2ba1abbd5271` | `e1732380b2542d35` |
| `dsplit_t800_r03` | `ea19a24a507acdfe` | `a0cdd2497205c338` |
| `dsplit_t800_r04` | `30d2d5d74faac1d5` | `2cbf791568aa9142` |
| `dsplit_t800_r05` | `7e812ddf19dc9085` | `a0e2f641fa8965c6` |
| `dsplit_t800_r06` | `1fad78ac847eb444` | `3e63b55a3372fa67` |
| `dsplit_t800_r07` | `372d5abdbf899dd7` | `60805f3dd99637ef` |
| `dsplit_t800_r08` | `3ce2d68593af467e` | `298a351cb9aae9d0` |

The readings are in [dense-steps-20261223.csv](dense-steps-20261223.csv), the raw periods in blocks of 1000 in [dense-step-states-20261223.csv](dense-step-states-20261223.csv) and the edge spectra in [dense-step-offsets-20261223.csv](dense-step-offsets-20261223.csv), each appended to the rows of its jobs.

1. All eight records are steady: ten blocks of 1000 raw periods each, 1.80 to 2.06 ps, none alternating, lag-1 correlations −0.39 to −0.49. Swing 4.6320 to 4.6323 V, motional current 2.7385 to 2.7387 mA, period change between adjacent windows −0.48 to +0.88 ppm.
2. Each record accepted 12.76 to 12.89 M steps, 966 to 976 per cycle over 13,200 cycles, and rejected 0.77 to 0.83 M. On an m6i.4xlarge it ran 3595 to 3813 s.
3. The same eight noise sequences read 1.820 ps at `T/400`. The reading rises by 3.62 % at the halved step, as the sparse streams' rose by 3.6 % (section 27).

### The two phase jobs at the unit bound

Section 28 did not read the units of the two jobs that were killed. `dense_steps.py failed` attaches to such a job and reads the runner's own `unit.json` of each unit. `klt` refuses the report of a job whose engine printed no version (`engine_version_unmet`, on stderr) after it has collected the units, and those records are what is left. Each names the composed deck by its SHA-256.

| Job | Id | Instance | Units | Killed at (s) | Last time printed (ms of 1.850) | Share of the record | Record there (s), at face value |
|---|---|---|---:|---|---|---|---|
| `dense-c` | `klt-sim-ecd753879930` | m6i.4xlarge | 8 | 7000.13 to 7000.15 | 1.537 to 1.653 | 0.831 to 0.894 | 7830 to 8420 |
| `dense-b` | `klt-sim-25164dcde67a` | m6i.4xlarge | 8 | 7000.15 to 7000.17 | 1.621 to 1.713 | 0.876 to 0.926 | 7560 to 7990 |

The sixteen rows are in [dense-failed-units-20261223.csv](dense-failed-units-20261223.csv): every unit `timeout`, every one of the composed deck.

1. All sixteen were still running at the unit bound, at 83 to 93 % of the record. Taken at face value the record needs 7560 to 8420 s on an m6i.4xlarge, 5 to 17 % above the `simlong` ceiling of 7200 s. On an m7i.4xlarge the eight `dense-a` decks took 5770 to 6224 s (section 28).
2. The last time the engine printed is a lower bound on what it had simulated, since a stream can lose its tail to buffering: by under one percent of the record for an 8 kB stream buffer, by at most seven for a full 64 kB pipe. The shares are therefore lower bounds and the times in the last column upper ones. They are not a measurement of the record.
3. `simlong` is admitted to m7i.4xlarge, m6i.4xlarge and c7i.8xlarge, and the fleet assigns the instance. Of the three phase jobs that ran, `dense-a` drew an m7i.4xlarge and finished, and `dense-b` and `dense-c` drew the m6i.4xlarge and were killed. A resubmission is a draw among three types of which one is known to be too slow.

### Fleet

| Job | Id | Profile | Instance | Decks | Wall (s) | Outcome |
|---|---|---|---|---:|---:|---|
| `split-800` | `klt-sim-ba6019dc9ad3` | `simlong` | m6i.4xlarge | 8 | 3838 | collected |
| `dense-b` | `klt-sim-25164dcde67a` | `simlong` | m6i.4xlarge | 8 | 7011 | exit 4: every unit `timeout` at the unit bound |
| `dense-c` | `klt-sim-ecd753879930` | `simlong` | m6i.4xlarge | 8 | 7029 | exit 4 (section 28); units read here |

Four resubmissions of `dense-b` were refused before any launch:

| Submitted (UTC) | Id | Refusal |
|---|---|---|
| 18:39:07 | `klt-sim-24176093259c` | `batch_no_capacity` after 6 launch attempts and 600 s: 32 vCPU running and 288 vCPU in flight against the 224 vCPU budget |
| 18:49:59 | `klt-sim-9483b8dce7c6` | the same after 6 attempts: 0 vCPU running and 288 vCPU in flight |
| 19:13 | `klt-sim-451cd793f5e9` | the same after 6 attempts: 16 vCPU running and 224 vCPU in flight, 16 vCPU over the budget |
| 19:29:12 | `klt-sim-f83b6d8550cf` | the same after 6 attempts: 32 vCPU running and 320 vCPU in flight, 128 vCPU over the budget |

`klt sim --list-jobs` showed 16 of 224 vCPU in use at 18:49 and none of this record's, so the in-flight figure is launches admitted and not yet in the inventory (2am#9936). It held through the hour of the four waits, 288 vCPU in the first two, 224 in the third and 320 in the fourth, while at most 32 vCPU ran. A `simlong` job asks for up to 32 vCPU. Nothing was cancelled: a cancelled job keeps its capacity (section 23). Nothing of this record is in flight or queued.

The third launch also printed that the fleet's `simlong` image (`ami-001472b34c8e75632`, created 2026-12-15) is behind the image pin of this worker's checkout of `infra/aws`. That is a warning and was not the refusal; it is recorded here and was not acted on.

### What remains

This list replaces that of section 28.

1. The other sixteen `T/400` phase records, `dense-b` and `dense-c`, for the draft's 20 spectra. `dense-b` was submitted four times between 18:39 and 19:40 UTC and refused for capacity each time. It needs a launch when the budget has room and a draw that is not the m6i.4xlarge, or a deck that finishes inside the ceiling on any instance.
2. The PHASE-NOISE row needs two steps that agree at the row's length. The square puts the change from `T/400` to `T/800` at +10 kHz within the scatter of eight records, but at 3.6 kHz of noise bandwidth and in the jitter record's length. At the row's length a `T/800` record takes 8200 to 8600 s as one unit on a c7i.4xlarge (section 28), above the `simlong` ceiling, and a `T/400` one 7560 to 8420 s on an m6i.4xlarge. It needs a continuation of one transient across jobs, a longer ceiling, or a deck that costs less.
3. Noise that follows the switching in the other 15 MOS instances, the crystal's driver among them (criterion 3). These records still use the period averages.
4. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/dense_steps.py" compose split-800 dense-b dense-c   # the decks, checked against the CSVs by the tests
python3 "$record/dense_steps.py" read split-800 klt-sim-ba6019dc9ad3   # dense-steps-20261223.csv
python3 "$record/dense_steps.py" states split-800                     # dense-step-states-20261223.csv
python3 "$record/dense_steps.py" offsets 2                            # dense-step-offsets-20261223.csv
python3 "$record/dense_steps.py" failed dense-b klt-sim-25164dcde67a  # dense-failed-units-20261223.csv
python3 "$record/dense_steps.py" failed dense-c klt-sim-ecd753879930
python3 "$record/dense_steps.py" summary                              # every pooled number above, with its standard error
cd sim/tests && python3 -m unittest test_noise.DenseSteps
```

## 30. The crystal's driver under a constant current: the 1/f phase noise of the fifteen other instances from the carrier's shift — 2026-12-23

**The 1/f noise of the sustaining stage is not what the phase records read.** Section 27 computed the output chain's 1/f phase noise from the shift of its edges under a constant current in one instance at a time. The same current in the drain-source port of each of the candidate's other fifteen MOS instances moves the carrier instead, and a carrier moved by `K` hertz per ampere turns the 1/f source of the decks into `L = K² S / (2 f²)` at offset `f`: the DC term of that port's impulse sensitivity, the path a noise slower than the carrier takes. With the period-average sources the decks use, the fifteen give **−172.7 dBc/Hz at +10 kHz**, `mdp2` alone −176.5. The chain gave −152.7 with its 1/f noise following the switching and −173.2 with period averages (section 27), and the eight `T/400` phase records read −140.78 ± 1.41 (section 28). The measured reading is therefore not the 1/f noise of these fifteen instances through this path, nor with the 20.5 dB that following the switching added in the chain. It is at or below the lowest of the candidates: white thermal noise of the pair, whose path is the harmonics of the same function, is the one left uncomputed.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, without a noise source.

### The measurement

`driver_noise.py run` runs the deterministic twin of the phase deck on this host: `T/400`, `trtol` 1/16, the seeded start of section 26, six thousand cycles, the last three thousand exported at the step's own grid. `T/200` is too coarse for it: the block means of a period there move by 0.06 ps between two blocks of a thousand periods, more than the shift of most instances. Into the drain-source port of one instance at a time it puts a current of a tenth of that instance's drain current at the operating point (`DRAIN_CURRENT_A`, the `op` of the enabled candidate; 1 µA where there is none), in the direction of the device's own current and against it, and reads the mean period of the last two whole blocks of 1000 rising half-supply crossings of CLK_OUT, against the same deck without a current. The two directions' moves are (ref − value)/(ref × value) per block in hertz; half their difference is `K` and their mean is kept apart as the even part, the shift a current of either sign gives. The standard error is the scatter of the two block values.

At 300 µA, twice the pair's own current, the `mdp1` port has no oscillation to read: in a `T/200` probe CLK_OUT stays at 3.300 V through the last 3000 of 6000 cycles. At a tenth of it the decks run and settle. The current is therefore not small in the sense the chain's was: it moves the settled swing by up to 1.4 % (table below), so `K` is read in a range where the pair is already leaving its linear part, and the odd part carries the cubic error of that. The two blocks of every deck agree within their scatter except where noted.

| Instance | Port (drain, source) | Current (µA) | `K` (Hz/A) | Standard error | Even part (Hz/A) | Blocks (Hz) | Swing from current (%, + / −) | L(10 kHz) (dBc/Hz) |
|---|---|---:|---:|---:|---:|---|---|---:|
| `mdp1` | `x1.ndl`, `x1.vtail` | 14.484 | −3.26e4 | 2.47e4 | −1.22e5 | −0.83 / −0.12 | −0.16 / +0.03 | −195.0 |
| `mdp2` | `xout`, `x1.vtail` | 14.540 | −4.51e5 | 0.66e5 | −1.63e5 | −7.51 / −5.60 | −1.41 / +1.24 | −176.5 |
| `mtail` | `x1.vtail`, `0` | 29.025 | +1.14e5 | 0.21e5 | −7.91e4 | +2.72 / +3.92 | +1.21 / −1.30 | −186.9 |
| `mlm` | `x1.ndl`, `vdd` | 14.484 | +3.18e5 | 0.99e5 | −1.21e5 | +6.03 / +3.18 | +0.45 / −0.62 | −192.2 |
| `mlr` | `xout`, `vdd` | 14.540 | −2.14e5 | 0.70e5 | −8.88e4 | −4.14 / −2.09 | −0.76 / +0.63 | −197.9 |
| `miref` | `x1.vref`, `vdd` | 2.457 | −4.40e5 | 1.89e5 | −8.32e5 | −1.54 / −0.62 | +0.40 / −0.46 | −198.4 |
| `mref` | `x1.vref`, `0` | 2.457 | −4.77e5 | 2.43e5 | −9.95e5 | −1.77 / −0.58 | +0.40 / −0.46 | −196.6 |
| `mpbd` | `x1.pbias`, `vdd` | 2.446 | +3.59e5 | 1.61e5 | −1.16e6 | +1.27 / +0.48 | −0.46 / +0.40 | −200.4 |
| `mnm` | `x1.pbias`, `x1.nbss` | 2.446 | +3.56e5 | 0.38e5 | −1.22e6 | +0.96 / +0.78 | −0.39 / +0.33 | −187.3 |
| `mnbd` | `x1.nbias`, `x1.nbss` | 2.416 | −1.39e6 | 5.63e5 | −3.89e5 | −4.71 / −2.00 | −0.81 / +0.60 | −175.8 |
| `menn` | `x1.nbss`, `0` | 4.861 | −2.17e5 | 1.26e5 | −6.07e4 | −1.66 / −0.44 | −0.13 / +0.13 | −198.3 |
| `menp` | `x1.pbias`, `vdd` | 1.000 | −1.03e6 | 4.09e5 | −4.32e4 | −1.43 / −0.62 | −0.18 / +0.17 | −386.7 |
| `menip` | `x1.enb`, `vdd` | 1.000 | −7.20e3 | 0.33e5 | +1.01e4 | +0.03 / −0.04 | 0.00 / 0.00 | not resolved |
| `menin` | `x1.enb`, `0` | 1.000 | −7.06e4 | 0.22e5 | −5.69e5 | −0.05 / −0.09 | 0.00 / 0.00 | −267.8 |
| `mpdn` | `xout`, `0` | 1.000 | +6.93e5 | 3.96e5 | −3.33e5 | +1.09 / +0.30 | −0.05 / +0.05 | −353.3 |

The readings are in [driver-current-20261223.csv](driver-current-20261223.csv): 31 decks, every one settled (swing 4.566 to 4.688 V, motional current 2.699 to 2.771 mA). The reference deck reads 41667.41522 and 41667.41081 ps in its two blocks, 0.1 ppm apart, and 23999570.1 Hz over both. The current line is the only difference between a deck and the reference.

1. Ten instances are resolved from zero at two standard errors or more, `mnm` (9.4) and `mdp2` (6.9) first. `mdp1`, whose 1/f level is the highest of the fifteen, is not (1.3): its two blocks give −0.83 and −0.12 Hz. Neither are `mref` (1.97), `menn` (1.7), `mpdn` (1.7) and `menip` (0.2). The bias devices at a 2.4 µA current move the carrier by 0.5 to 4.7 Hz in a block, and the four that are off at the operating point by less than 1.5 Hz.
2. The sum of the fifteen is set by `mdp2` (−176.5 dBc/Hz), `mnbd` (−175.8) and `mnm` (−187.3), and the instances that are not resolved enter it with the level their reading gives; `mdp1` at one standard error above its reading (−5.7e4 Hz/A, −190.1 dBc/Hz) would add 0.05 dB. The total is −172.7 dBc/Hz, and with every reading taken one standard error larger in magnitude −170.5.
3. Through the DC term the fifteen give 31.9 dB less than the phase records read, `mdp2` alone 35.7 dB. The chain's 1/f noise stands 20.5 dB higher with its sources following the switching than with their averages (section 27); a like rise here would put the fifteen at about −152 dBc/Hz, still 11 dB under the reading. The reading at +10 kHz is not the 1/f noise of the candidate's MOS instances by either path.
4. The even part is of the order of the odd one or larger for the bias devices: a current of either sign through `mpbd` or `mnm` lowers the carrier by 1.2 MHz/A. The even part is a shift of the operating point and is not a noise path for a source of zero mean; it is what the two directions remove.
5. A current that is a tenth of the device's own moves the swing by 1.2 to 1.4 % in the pair and the tail and by 0.4 to 0.8 % in the mirror and bias devices. The pair's current limits the oscillation (section 17), so the carrier's move at these currents is read in a state the current has changed. The linear range of `K` is below a tenth of the device current, and there the shift of all but the pair is under the 0.1 ppm of a block mean at `T/400`: a smaller current needs a longer record or a finer step, neither of which this increment had.
6. Each deck accepted 3.54 to 3.65 M steps, 591 to 609 per cycle over 6000 cycles, and rejected 0.38 to 0.43 M. On this host they ran 232 s each, two at a time, from 20:54 to 21:54 UTC.

### Fleet

`dense-b` was submitted a fifth time, at 20:11:45 UTC as `klt-sim-55f12fc68bed`, with a capacity wait of 600 s, and refused before any launch: `batch_no_capacity` after 6 launch attempts, 64 vCPU running and 192 vCPU in flight against the 224 vCPU budget, one instance of up to 32 vCPU over what was left. `klt sim --list-jobs` had shown 176 of 224 vCPU free at 20:08 UTC. The in-flight figure is the one section 29 recorded through its hour; it held for this attempt as well. Nothing of this record is in flight or queued, and the other sixteen `T/400` phase records remain unrun.

### What remains

This list replaces that of section 29.

1. The other sixteen `T/400` phase records, `dense-b` and `dense-c`, for the draft's 20 spectra: refused five times for capacity. They need a launch when the budget has room and a draw that is not the m6i.4xlarge, or a deck that finishes inside the ceiling on any instance.
2. The PHASE-NOISE row needs two steps that agree at the row's length (section 29).
3. Noise that follows the switching in the fifteen instances (criterion 3). The DC term of every port is measured here, in a range where the current already moves the swing; the harmonics of the same function, which carry the white thermal noise of the pair, are not, and that is the path the reading at +10 kHz has left. The 1/f part with the profiles of these instances instead of their averages is not either.
4. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/driver_noise.py" decks        # the SHA-256 of the reference and the thirty current decks
python3 "$record/driver_noise.py" run          # the thirty-one decks on this host, two at a time, about an hour
python3 "$record/driver_noise.py" summary      # K, its standard error and L(10 kHz) of every instance, from the CSV
cd sim/tests && python3 -m unittest test_noise.DriverNoise
```

## 31. What the reading at +10 kHz is made of: the white floor of the jitter, and a sustaining stage 39 dB under the rest — 2026-12-23

**The thermal noise of the sustaining stage is not what the records read at +10 kHz.** Section 30 left one path open for white noise: the harmonics of the impulse sensitivity of the fifteen instances, the crystal's driver among them. Near the carrier that path is the candidate's linear network, and the AC `noise` analysis of ngspice computes it: the whole candidate at its enabled operating point with the crystal complete, the motional current read through a zero-volt source. At +10 kHz it gives **−181.21 dBc/Hz**, 39 dB under the part of the records' reading that stands above the white floor of their own period jitter, and it falls by 20 dB per decade from +30 kHz. With it every source the decks inject has a computed level at +10 kHz, and together they give **−151.4 dBc/Hz**, where the eight `T/400` phase records read −140.78 ± 1.41 (section 28), the eight `T/400` jitter records −141.73 ± 1.62 and the eight `T/800` ones −144.49 ± 0.90 (section 29). The reading is 7 to 11 dB above everything the decks hold. The one candidate left with its size and its shape is the solver's step, which moves the carrier by 14.4 ppm between `T/400` and `T/800`. That is a hypothesis here; the experiment that decides it is in *What remains*.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. No transient was run for this section. The two benches are AC analyses of under a second each on this host, and the rest is read from the records of sections 26 to 29.

### The white floor of the period jitter

A clock whose rising and falling edges each carry a timing error independent from cycle to cycle, of RMS `sigma_e`, has a white phase spectrum. Its period then has RMS `sigma_p = sqrt(2) sigma_e`, and the phase of its fundamental, the mean of the two edges' shifts, reads `L = 10 log10(pi^2 f0 sigma_p^2)` in dBc/Hz at every offset where the edge errors are white (`sustaining_noise.floor`). Section 27's computation for the chain alone agrees with the formula: from its sources' period averages, 1.792 ps of period RMS and −151.02 dBc/Hz at +10 kHz, where the formula gives −151.19.

The dense records of sections 28 and 29, each read with the edge spectrum of `edge_steps.near_carrier` (the mean of each cycle's two edges, 3.6 kHz ENBW, at most four segments a record):

| Group | Offset | Records | White floor (dBc/Hz) | Read (dBc/Hz) | Standard error | Above the floor (dBc/Hz) | AC prediction (dBc/Hz) |
|---|---:|---:|---:|---:|---:|---:|---:|
| T/400 jitter record | 10 kHz | 8 | -150.85 | -141.73 | 1.62 | -142.30 | -181.21 |
| T/400 jitter record | 30 kHz | 8 | -150.85 | -148.11 | 1.67 | -151.40 | -190.74 |
| T/400 jitter record | 100 kHz | 8 | -150.85 | -145.98 | 2.35 | -147.69 | -201.20 |
| T/400 jitter record | 1000 kHz | 8 | -150.85 | -152.38 | 1.20 | under the floor | -221.16 |
| T/400 phase record | 10 kHz | 8 | -150.83 | -138.42 | 1.28 | -138.67 | -181.21 |
| T/400 phase record | 30 kHz | 8 | -150.83 | -147.25 | 0.84 | -149.76 | -190.74 |
| T/400 phase record | 100 kHz | 8 | -150.83 | -146.91 | 1.08 | -149.16 | -201.20 |
| T/400 phase record | 1000 kHz | 8 | -150.83 | -150.80 | 0.80 | -171.93 | -221.16 |
| T/800 jitter record | 10 kHz | 8 | -150.72 | -144.49 | 0.90 | -145.67 | -181.23 |
| T/800 jitter record | 30 kHz | 8 | -150.72 | -145.66 | 1.75 | -147.28 | -190.75 |
| T/800 jitter record | 100 kHz | 8 | -150.72 | -150.21 | 1.48 | -159.78 | -201.20 |
| T/800 jitter record | 1000 kHz | 8 | -150.72 | -149.92 | 3.74 | -157.66 | -221.16 |

The white floor is the formula on the group's raw period RMS, 1.8626, 1.8671 and 1.8921 ps; the reading is the power mean of the group with the scatter of its records as the standard error of their mean; the AC prediction is the next subsection at the carrier of the step. The rows are `sustaining_noise.table` over [dense-steps-20261223.csv](dense-steps-20261223.csv), [dense-step-offsets-20261223.csv](dense-step-offsets-20261223.csv) and [sustaining-noise-20261223.csv](sustaining-noise-20261223.csv).

1. The floor the records' own jitter sets stands 0.6 and 0.4 dB above the chain's computed thermal phase noise at the same hold, −151.45 and −151.15 (section 27). At +1 MHz the phase records read −150.80 ± 0.80 against a floor of −150.83, and the `T/800` jitter records −149.92 ± 3.74 against −150.72. The white spectrum of the chain's edge noise is what the records show there.
2. At +10 kHz every group reads above its floor: by 12.4 dB (the phase records, 9.7 standard errors), 9.1 dB (the `T/400` jitter records, 5.6) and 6.2 dB (`T/800`, 6.9). The part above the floor is −138.67, −142.30 and −145.67 dBc/Hz.
3. From +10 kHz to +30 kHz that part falls by 9.1 ± 2.3 dB on the `T/400` jitter records and by 11.1 ± 1.5 dB on the phase records, where a `1 / f^2` law falls by 9.5. On the `T/800` records it falls by 1.6 ± 2.0 dB.
4. At +100 kHz it does not follow that law down: the reading is 4.9 ± 2.4 and 3.9 ± 1.1 dB above the floor in the two `T/400` groups, where the law from +10 kHz puts it 8 to 11 dB under, and 0.5 ± 1.5 dB above it at `T/800`.
5. The raw period RMS is more than the chain alone computes at the same hold, 1.701 and 1.765 ps: by 0.76 ps at `T/400` and 0.68 ps at `T/800`, taken in quadrature. The export gain of section 27 and the chain's 1/f noise with its averages lower that to about 0.6 ps. The deterministic decks read 0.14 to 0.20 ps at `T/400` and 0.01 ps at `T/800` (section 26) and the thermal path below gives 0.00005 ps. No computed source fills that part of the PERIOD-JITTER row.

### The motional current's noise near the carrier

`sustaining_noise.py probe` runs the candidate at its enabled operating point with the crystal complete (the motional branch, `C_0`, both legs with their pads and the board) and a zero-volt source between XIN and the motional inductor, whose current the `noise` analysis reads across a noiseless ohm, from 3.2 MHz below to 3.2 MHz above the carrier in steps of 1 kHz. The carrier is the one the solver returns at each step, 23999569 Hz at `T/400` and 23999915 Hz at `T/800`. The current's noise peaks at that frequency, the pole the oscillation runs at, at 1.08e-21 A²/Hz, and falls by 20 dB per decade from +30 kHz on either side of it. The two sidebands of an offset give a phase PSD `S_phi = (S+ + S-) / I^2`, so `L = S_phi / 2 = (S+ + S-) / (2 I^2)`, with `I` the peak motional current, `sqrt(2)` times the 2.7386 mA RMS of the dense records: a current sideband is half amplitude and half phase. At the carrier of `T/400`:

| Part of the candidate | L(+10 kHz) (dBc/Hz) | L(+1 MHz) (dBc/Hz) |
|---|---:|---:|
| `mnm` | -188.57 | -228.51 |
| `miref` | -188.72 | -228.67 |
| `mnbd` | -188.75 | -228.70 |
| `mpbd` | -188.79 | -228.74 |
| `mref` | -191.75 | -231.70 |
| `mdp1` | -192.48 | -232.47 |
| `mdp2` | -192.72 | -232.70 |
| `mlr` | -197.68 | -237.66 |
| `mlm` | -198.16 | -238.14 |
| `menn` | -213.27 | -253.24 |
| `mtail` | -216.63 | -256.62 |
| the ten instances of the output chain, the highest `mb1n` | -259.18 | -299.17 |
| both resistors' terminal resistors and `Rm` | -200.79 | -240.79 |
| **the whole candidate** | **-181.21** | **-221.16** |

The rows are in [sustaining-noise-20261223.csv](sustaining-noise-20261223.csv), for both carriers and at +10, 30, 100, 300, 1000 and 3000 kHz. The chain's row is the highest of its ten instances, and the resistors' row is what is left of the whole when the twenty-five instances are summed in power, the remainder `sustaining_noise.summary` prints.

1. The bias network leads: `mnm`, `miref`, `mnbd` and `mpbd` are within a quarter of a decibel of one another and 4 dB over the pair. The pair's own noise, `mdp1` and `mdp2`, is at −192.5 and −192.7 and the mirror load 5 dB under that. The instances that are off at the operating point and the ten of the output chain are 78 dB or more under the whole. The twenty-five instances make 98.9 % of the whole's power at +10 kHz; the rest is the resistors' terminals and `Rm`.
2. The prediction does not follow the step: the two carriers, 14.4 ppm apart, give the same level to 0.03 dB at every offset, because the noise peaks wherever the carrier is.
3. What the bench holds still: the candidate at its DC operating point, where the pair is balanced and every instance has the small-signal noise of that bias. In the oscillation the pair switches; for the output chain a source that followed the switching gave 20.5 dB more 1/f phase noise than its average and a smaller thermal period RMS (section 27). The bench is the linear estimate of the thermal path at the period-average biases, the same approximation the decks make, and not a bound on it.

The two decks hash to `0b07e0bbd77546ff` (`T/400`) and `e1f58e300e781f9a` (`T/800`) and their `motional.txt` to `9b10b48d4c5dd08c` and `deb5a9df5119db9c`. Each is one `op` and one `noise` sweep of 6401 points; on this host's ngspice-47 each ran in under a second at 23:31 UTC.

### What is left for the reading at +10 kHz

| Source, at +10 kHz | As the decks inject it (dBc/Hz) | With the sources following the switching (dBc/Hz) | Where |
|---|---:|---:|---|
| Thermal noise at the output chain's edges, white | -151.45 | | Section 27, period averages at the 0.625 ns hold |
| 1/f noise of the output chain | -173.23 | -152.69 | Section 27 |
| 1/f noise of the fifteen other instances through the carrier's shift | -172.68 | not computed | Section 30 |
| Thermal noise of the candidate in the motional branch | -181.21 | | This section |
| **together** | **-151.38** | **-149.00** | |

1. The decks inject period averages, and their computed content at +10 kHz is −151.38 dBc/Hz. The eight `T/400` phase records read 10.6 dB above it, the eight `T/400` jitter records 9.7 dB and the eight `T/800` ones 6.9 dB. With the chain's 1/f noise following the switching, which the decks do not inject, the content is −149.00 and the reading is still 4.5 to 8.2 dB above it.
2. The reading fell by 27.1 dB from `T/200` to `T/400` (section 28), where the tolerance at the clock edges was quartered as well, and by 2.75 ± 1.85 dB from `T/400` to `T/800` on the dense streams (section 29), where the injected sources change in nothing but the hold. A source's level does not depend on the step.
3. The solver moves the carrier by 14.4 ppm between `T/400` and `T/800`, 346 Hz, with the streams held fixed (section 29). A carrier error redrawn at every step with an RMS scatter `sigma` is white frequency noise of one-sided PSD `2 sigma^2 t_step`, and its phase spectrum falls as `1 / f^2` (`sustaining_noise.scatter_hz`). The part of the reading above the floor at +10 kHz corresponds to `sigma` = 75.2 Hz at `T/400` (3.13 ppm), 72.1 Hz at `T/800` (3.00 ppm) and 114.2 Hz on the phase records (4.76 ppm): between a fifth and a third of the shift the step itself gives. From +10 kHz to +30 kHz the part falls as that law does on the `T/400` records.
4. That is the size and the shape of the solver's own phase noise, not a measurement of it. No injected source reads within 6.9 dB of the reading in the form the decks inject it, and the one the bench could not bound (the thermal noise of the switching pair) would have to be 35 to 43 dB above the whole candidate's level at the static bias to close the gap.

### Fleet

`dense-b` was submitted a sixth time, at 23:04:53 UTC as `klt-sim-0ebad0da9e5a`, with a capacity wait of 600 s, and refused before any launch: `batch_no_capacity` after 6 launch attempts, 16 vCPU running and 416 vCPU in flight against the 224 vCPU budget, so that no instance of any size fits. `klt sim --list-jobs` had shown 16 of 224 vCPU in use and 208 remaining at 23:03 UTC, with one job on a c7i.4xlarge. The in-flight figure is the one sections 29 and 30 recorded; it has grown from 192 to 416 vCPU while the inventory shows one job, and it now refuses every launch, not the `simlong` ones alone. Nothing of this record is in flight or queued.

### What remains

This list replaces that of section 30.

1. Whether the solver is the source of the reading at +10 kHz: the amplitude control. The eight realizations of `split-400` with every source at a tenth of its PSD, over the same jitter record at `T/400` (about 1600 s each on a c7i.4xlarge, `sim`). A physical reading falls by 10 dB and the solver's does not. Until it has run, the PHASE-NOISE estimate of these decks is an upper bound on the candidate at +10 kHz, −140.78 ± 1.41 dBc/Hz at `T/400`, and the computed content there is −151.4.
2. The part of the PERIOD-JITTER reading beyond the chain's computed jitter: 0.6 to 0.8 ps RMS of the 1.86 and 1.89 ps at `T/400` and `T/800`, with no computed source.
3. The other sixteen `T/400` phase records, `dense-b` and `dense-c`: refused six times for capacity. They need the in-flight holds to clear, or a deck that finishes inside the ceiling on any instance.
4. The PHASE-NOISE row at two steps that agree at the row's length (section 29).
5. Noise that follows the switching in the fifteen instances (criterion 3): the 1/f part with the profiles instead of the averages. The thermal part is computed here in the linear network at the static bias.
6. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/sustaining_noise.py" probe      # the two AC benches on this host, under a second each
python3 "$record/sustaining_noise.py" summary    # both tables above, from the CSVs
cd sim/tests && python3 -m unittest test_noise.SustainingNoise
```

## 32. A plant in the crystal: the flow reads it at the level of the reading, and under-reads the draft's planted level on the falling edge — 2026-12-24

**At the level of the every-source reading the flow reads a known phase noise on the candidate, and at the draft's planted level it does not.** A held white voltage source in series with the crystal's `Rm` has a closed-form phase noise, and the AC analysis of the whole candidate agrees with it to 0.04 dB. Planted at −140 dBc/Hz at +10 kHz, at the step, tolerance, streams and length of the dense records, it reads **−139.48 dBc/Hz against −139.26 predicted** from its own samples, with nothing above it. Planted at −120, the draft's `Sφ = 2e-12 rad²/Hz`, the rising edge of CLK_OUT reads −119.59 against −118.94, but the fundamental, the mean of the two edges that the row sees, reads **−122.68: 2.7 dB under the plant**, because the falling edge does not carry it. An under-reading is the direction that matters for a limit. Until the falling edge is traced, the flow is qualified on the candidate at −140 and not at −120.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. The fleet refused the three pools of this section three times, so the evidence is two single units run on this host through `klt sim`'s local backend. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/400`, `trtol` 1/16, the hold 0.625 ns, 400 exported samples per period and the dense streams: the setting of the dense records of sections 28 and 29. The readings are in [plant-records-20261224.csv](plant-records-20261224.csv) and the AC benches in [plant-ac-20261224.csv](plant-ac-20261224.csv).

### The plant and its closed form

The crystal's own noise is a held white voltage source in series with `Rm` (`noise.crystal_noise_lines`). `noise.Plant` adds a second one at a level of the record's choosing. Beyond the resonator's half-width (123 Hz at `Q` 97,300) such a source drives the motional branch through the slope of its reactance, `4 π f L_m`: a series resonator's reactance rises by `2 L_m` per radian per second, not `L_m`. Half of what it drives is quadrature, which the oscillation does not control, so

> `Sφ(f) = S / (8 π² f² L_m² I²)` and `L(f) = S / (16 π² f² L_m² I²)`,

with `S` the series PSD in V²/Hz and `I` the peak motional current: white frequency noise, a phase spectrum in `1 / f²` that needs the fixture and the current alone, and no device model. `plant_noise.py ac` runs the candidate at its enabled operating point with the crystal complete and the plant as the AC input, at both carriers of section 31:

| Carrier (Hz) | AC − closed form at +10 / 30 / 100 / 1000 kHz (dB) | Deck SHA-256 (first 16) |
|---:|---|---|
| 23999569 | −0.0105 / −0.0011 / −0.0001 / −0.0018 | `850ac70e565f616f` |
| 23999915 | −0.0353 / −0.0039 / −0.0004 / −0.0019 | `24aaf4e41f944485` |

The gain from a volt of plant to the motional current is `1 / (4 π f L_m)²` to one per cent at every offset (`test_noise.PlantBench`). At the crystal's own temperature the closed form is −200.81 dBc/Hz at +10 kHz, which is the `Rm` row of section 31 (−200.79) to 0.012 dB before either is rounded: that row is this source and nothing else. The −120 plant is `S = 3.965e-11 V²/Hz`, 1.2e8 times the crystal's own, 178 mV per held sample across a branch whose resistive voltage is 77 mV peak; it moves the frequency by 1.6 Hz RMS per 12 kHz of band, and its in-phase half, integrated from the resonator's half-width up, is 9e-4 of the motional current in RMS. It is in the linear range.

A dense stream's level at one offset is a property of its window (section 27). Every planted record is therefore predicted from the plant's own samples over the window the estimator reads, put through the estimator's own detrend, Hann window and bin (`plant_noise.planted_reading`): the frequency noise of the closed form, integrated and sampled at the rising edges. For the two records below that prediction stands 0.74 and 1.05 dB above the nominal plant at +10 kHz, and it does not move by 0.01 dB when the window is shifted by a sample or a period.

### Two units on this host

Each is the last 10,050 CLK_OUT periods of 0.55 ms, EN held, the settled start, read with the edge spectrum of `edge_steps.near_carrier` (3.6 kHz ENBW, one segment of 10,000 cycles). The plant-only decks carry the crystal's own source too, 47 dB under the lowest plant. ngspice-47 through `klt sim --backend local`, 553 and 620 s each, two at a time on a host at a load of 9 to 15.

| Unit | Plant at +10 kHz (dBc/Hz) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw / filtered RMS (ps) | Steps accepted / rejected | SHA-256 deck / `jit.txt` / `ss.txt` (first 16) |
|---|---:|---|---:|---:|---:|---|---|---|
| `plant_m140_r01` | −140 | yes | 0.067 | 4.631414 | 2.738139 | 0.1620 / 0.0575 | 8,055,759 / 945,355 | `6b5bb933b3800173` / `7458179bf68122b9` / `ed6843e179f0b2c5` |
| `plant_m120_r08` | −120 | yes | 0.084 | 4.627146 | 2.735597 | 0.1839 / 0.1031 | 8,020,138 / 924,154 | `5665fa7e4b33e92a` / `9af16edd6968be28` / `9db8312beb2b20f1` |

Levels in dBc/Hz at +10 / 30 / 100 / 1000 kHz. *Planted* is the prediction for the record's window, *nominal* the closed form at the stream's nominal level, *fundamental* the mean of the two edges of each cycle, *rising* the rising edge alone, *duty* half their distance.

| Unit | Planted | Nominal | Fundamental | Fundamental − planted | Rising | Rising − planted | Duty |
|---|---|---|---|---:|---|---:|---|
| `plant_m140_r01` | −139.26 / −147.06 / −163.07 / −177.42 | −140.00 / −149.54 / −160.00 / −180.00 | −139.48 / −147.89 / −162.77 / −180.05 | −0.22 / −0.83 / +0.30 / −2.63 | −139.30 / −147.65 / −162.21 / −179.73 | −0.04 / −0.59 / +0.86 / −2.31 | −160.90 / −179.15 / −173.02 / −179.43 |
| `plant_m120_r08` | −118.94 / −137.13 / −141.70 / −163.26 | −119.99 / −129.53 / −139.99 / −159.99 | −122.68 / −135.53 / −140.75 / −156.20 | −3.74 / +1.60 / +0.95 / +7.06 | −119.59 / −133.90 / −143.75 / −154.54 | −0.65 / +3.23 / −2.05 / +8.72 | −129.17 / −142.01 / −150.79 / −165.80 |

1. **At the level of the reading, the flow is right.** The −140 plant reads its prediction to 0.22 dB at +10 kHz, 0.83 dB at +30 kHz and 0.30 dB at +100 kHz, and the two edges read alike: their mean is 0.18 dB under the rising edge and their half-distance 21.6 dB under it. Nothing stands above the plant. One held source in the motional branch at the level of the every-source reading leaves no excess at this step and tolerance, so the part of that reading above everything the decks inject (section 31) is not the flow's response to a noise in the crystal, and it does not come from the solver's step and a held source alone. It comes with the 47 sources in the devices' nodes, or it is their noise by a path that is not computed.
2. **At the draft's planted level the fundamental is under-read.** The rising edge of the −120 plant reads 0.65 dB under its prediction at +10 kHz, inside the ±1.5 dB tolerance of section 13. The two-edge mean reads 3.09 dB under the rising edge and 2.7 dB under the nominal plant, outside it: the two edges no longer read alike, their half-distance being 9.6 dB under the rising edge where it is 21.6 dB at −140. The draft's control, `Sφ = 2e-12 rad²/Hz` at −120 dBc/Hz rejected by the row check, was shown on an ideal clock (sections 8, 13 and 25). On the candidate, by the quantity the row sees, it is not yet shown.
3. Beyond +10 kHz the single-bin readings of the −120 record stand up to 8.7 dB from their predictions, in both directions. The plant's own window there is under its nominal level, by 7.6 dB at +30 kHz, 1.7 dB at +100 kHz and 3.3 dB at +1 MHz, so at those offsets the plant is less above what else the record holds, and the comparison says less. At +10 kHz, the offset of the row, the plant's window stands 0.74 and 1.05 dB above nominal in the two records and the comparison is clean.
4. What separates the two records is the level of the plant and its window together: −140 in the window of realization 1 and −120 in the window of realization 8. Whether the falling edge follows the level or the window is not known. A first form of the closed form had the reactance rising by `L_m` per radian per second and read 6 dB high; the AC bench caught it before any transient ran.
5. The filtered period RMS of the two records is 0.058 and 0.103 ps, where a white period jitter alone would read −140 dBc/Hz at 0.66 ps and −120 at 6.6 ps. The plant is near the carrier, as its law says, and little of the pattern the solver leaves is left after the digital filter: the candidate without a source reads 0.20 ps filtered at this step and the default tolerance (section 26).

### Fleet

`plant-a` was submitted three times with a capacity wait of 600 s, at 02:57:12 UTC as `klt-sim-e520b525fd14`, at 03:09:21 as `klt-sim-7d100655c00e` and at 03:30:39 as `klt-sim-42c3260ed100`, and refused before any launch each time: `batch_no_capacity` after 6 launch attempts, 192 to 480 vCPU in flight against the 224 vCPU budget with 16 to 32 vCPU running. `klt sim --list-jobs` showed 16 vCPU free at 02:21 UTC, none at 02:56, 48 at 03:07:09 and none again at 03:08:07; the first submission's wait ran out at 03:07:31 and another job launched at 03:07:55. At 03:05 thirteen launch reservations held 416 vCPU, the oldest 20 h 45 min old, and refused every launch. `plant-b` and `plant-all` were not submitted. Nothing of this record is in flight or queued.

### What remains

This list replaces that of section 31.

1. The falling edge at the −120 plant: the −120 plant in the window of realization 1 and the −140 plant in the window of realization 8, two more units of ten minutes each on this host, and the two edges of the every-source records of sections 28 and 29 read apart. `edge_steps.near_carrier` reads their mean alone; `plant_noise.edge_spectrum` reads one edge.
2. The pools `plant-a`, `plant-b` and `plant-all`: composed, dry-run valid, refused three times. Five realizations at −120, two at −130, four each at −140 and −150 and the candidate without a source, beside every source with the plant at −120 and at −140, two realizations each. They need a launch when the budget has room.
3. The amplitude control of section 31 for the every-source reading, not run.
4. The PHASE-NOISE row: the other sixteen `T/400` records, two steps that agree at the row's length, and the 1/f noise of the fifteen instances with the switching profiles. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/plant_noise.py" ac          # the two AC benches on this host, under a second each
python3 "$record/plant_noise.py" compose     # the three pools, dry-run valid; nothing is submitted
klt sim "$record/_build/fleet/plant/plant-a/decks/batch.json" --backend batch --submit-only \
    --wait-for-capacity 600 -o "$record/_build/fleet/plant/plant-a/receipt"   # one job after another
python3 "$record/plant_noise.py" read plant-a <job-id>          # rows of plant-records-20261224.csv
python3 "$record/plant_noise.py" probe plant_m140_r01           # one unit on this host, about ten minutes
python3 "$record/plant_noise.py" probe plant_m120_r08
python3 "$record/plant_noise.py" summary
cd sim/tests && python3 -m unittest test_noise.PlantNoise test_noise.PlantBench
```

## 33. A line in every record at the beat of the carrier with the deck's maximum step, and the two edges of the clock read apart — 2026-12-24

**Every record carries a line that no deck injects.** At `T/400` it stands 172.8 kHz from the carrier on both edges of CLK_OUT, at −104.7 dBc/Hz on the rising edge and −101.3 on the falling; at `T/800` it stands at 67.4 kHz, at about −121.6 and −118.6. It is in the plant-only decks of section 32, in the every-source jitter records of sections 28 and 29 and in the row's eight phase records: at `T/400` in the same bin at the same level to 0.7 dB, whatever the sources, the realization or the plant's level; at `T/800`, 16 dB over the noise, to 4 dB. It is the beat of the carrier with the deck's maximum step, `steps × (24 MHz − f)`: 400 × 431 Hz = 172.4 kHz at `T/400` and 800 × 84.7 Hz = 67.8 kHz at `T/800`, each inside the 1.46 kHz bin where the record shows it.

**Read apart, the two edges of the every-source records do not carry the same noise.** In the row's eight `T/400` phase records each edge alone stands at −130 dBc/Hz from 7 to 20 kHz, their mean, which is what the row reads, at −139.29 ± 0.93, and half their distance at −130.20 ± 0.45. The noise that the sources give the clock there is a pulse-width modulation: it moves the rising and the falling edge against each other, with a correlation of −0.78 at `T/400` and −0.92 at `T/800`. The row reads what is left when the two cancel.

**At the draft's planted level the shortfall of section 32 is not resolved from chance.** With every bin of a band pooled, the fundamental of the −120 plant in realization 1 reads −0.08 ± 2.27 dB from its prediction at 7 to 20 kHz, and in realization 8 −3.51 ± 2.27 at −120 and −0.08 ± 2.27 at −140. Section 32's reading that the flow is qualified at −140 and not at −120 rested on one bin of one segment.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23. The table is [plant-edges-20261224.csv](plant-edges-20261224.csv), one row for each of the 28 collected records, and `plant_noise.py summary` prints everything below from it.

### Why bands

`edge_steps.near_carrier` reads one bin of one segment at each offset. One bin of a Hann periodogram has two degrees of freedom: its 16th to 84th percentile runs from −6.9 to +3.3 dB about its mean, and no tolerance of a decibel and a half can be judged on it. The bands here pool every bin from 6.7 kHz, where a 10,000-cycle segment first resolves the carrier, a third of a decade at a time: 7 to 20, 20 to 60, 60 to 200, 200 to 600 kHz and 600 kHz to 1.8 MHz. A segment of 10,000 cycles holds 3.7 independent bins in the first band and 11 in the second, so one record's level has a standard error of 2.27 dB in the first and 1.31 dB in the second. The four sequences of each record are the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`), each detrended and Hann-windowed as the estimator does (`plant_noise.edge_row`). For a planted record the plant's own samples over the same segment go through the same treatment (`band_planted`), and the table gives the level of each sequence less that.

### The line

| Step | Carrier (Hz) | Beat `steps × (24 MHz − f)` (Hz) | Bin of the line (Hz) | Rising edge (dBc/Hz) | Falling edge (dBc/Hz) | Records |
|---|---:|---:|---:|---:|---:|---:|
| `T/400` | 23999566.5 to 23999569.9 | 172036 to 173411 | 172848 | −104.39 to −104.93 | −101.11 to −101.72 | 20 |
| `T/800` | 23999915.0 to 23999915.8 | 67391 to 67998 | 67383 (68847 on the rising edge of `dsplit_t800_r05` and `r08`) | −120.43 to −123.95 | −117.54 to −120.06 | 8 |

1. **It is the same line wherever it is looked for.** At `T/400` the twenty records are four plant-only decks at two levels in two windows, eight every-source jitter records and the row's eight phase records; the line stands 32 to 56 dB over its neighbourhood in each, and its level moves by less than 0.7 dB between them. At `T/800` it stands 12.9 to 20.4 dB over its neighbourhood in the eight records. It does not come with the plant and it does not come with the device sources.
2. **It is where the carrier beats with the maximum step.** The decks step at `T/400` or `T/800` of the nominal 24 MHz. The clock's period is 400.0072 of those steps at the `T/400` carrier, so an edge meets the step pattern 0.0072 of a step later in every cycle and comes back to it in 139 periods: 172 kHz. At `T/800` the carrier is 84.7 Hz under the nominal frequency and the beat is 800 times that. In all 28 records the beat falls in the bin of the line or in the one next to it.
3. **It is an error of the edge's time, not of the clock's phase.** The rising edge's line is 1.5 ps RMS and the falling edge's 2.2 ps at `T/400`; at `T/800` 0.21 and 0.30 ps, about 17 dB down for half the step. The two edges do not carry it alike, so half of it is pulse width: the fundamental reads −121.32 ± 0.07 dBc/Hz in the `T/400` phase records against −120.40 on the rising edge and −117.07 on the falling.
4. **The record had not read it.** The line stands between the estimator's bins at +100 kHz and +1 MHz, and the row reads one offset. It enters the PERIOD-JITTER row little: a sine of 2.1 ps at 172 kHz moves adjacent periods by under 0.07 ps RMS, against the 1.82 ps of sections 27 to 29, which the rising edges alone measure.
5. **It is not at +10 kHz for these carriers, and it can be.** The line stands `steps × (24 MHz − f)` from the carrier, so a carrier 25 Hz under the nominal frequency puts the `T/400` line at +10 kHz, and one nearer at less. The corners of #8 are not expected to hold a carrier to 25 Hz.

### The every-source records, the two edges apart

The power mean over the eight records of each job, with the standard error of the mean from their scatter. `dense-a` is the row's eight `T/400` phase records (four segments each), `split-400` and `split-800` the every-source jitter records at `T/400` and `T/800` of sections 28 and 29. Levels in dBc/Hz.

```
every source, split-400: 8 records, 8 segments
     7k  rising  -129.76 +- 0.95   falling  -129.66 +- 0.93   fundamental  -141.66 +- 1.36   duty  -130.00 +- 0.90
    20k  rising  -135.25 +- 0.34   falling  -133.39 +- 0.18   fundamental  -147.63 +- 0.34   duty  -134.42 +- 0.26
    60k  rising  -120.35 +- 0.04   falling  -117.02 +- 0.04   fundamental  -121.26 +- 0.08   duty  -121.51 +- 0.11
   200k  rising  -139.11 +- 0.10   falling  -135.90 +- 0.12   fundamental  -146.60 +- 0.15   duty  -137.75 +- 0.10
   600k  rising  -144.42 +- 0.12   falling  -142.43 +- 0.10   fundamental  -149.71 +- 0.13   duty  -144.45 +- 0.07
every source, split-800: 8 records, 8 segments
     7k  rising  -133.05 +- 0.87   falling  -131.75 +- 0.77   fundamental  -146.53 +- 0.54   duty  -132.52 +- 0.81
    20k  rising  -135.43 +- 0.33   falling  -133.19 +- 0.42   fundamental  -147.35 +- 0.36   duty  -134.38 +- 0.38
    60k  rising  -135.32 +- 0.24   falling  -132.69 +- 0.21   fundamental  -145.91 +- 0.25   duty  -134.08 +- 0.23
   200k  rising  -142.41 +- 0.19   falling  -140.38 +- 0.18   fundamental  -150.16 +- 0.29   duty  -141.88 +- 0.17
   600k  rising  -144.60 +- 0.12   falling  -142.86 +- 0.08   fundamental  -150.47 +- 0.10   duty  -144.65 +- 0.12
every source, dense-a: 8 records, 32 segments
     7k  rising  -130.27 +- 0.40   falling  -129.19 +- 0.49   fundamental  -139.29 +- 0.93   duty  -130.20 +- 0.45
    20k  rising  -135.03 +- 0.16   falling  -132.97 +- 0.15   fundamental  -147.17 +- 0.28   duty  -134.09 +- 0.15
    60k  rising  -120.40 +- 0.02   falling  -117.07 +- 0.01   fundamental  -121.32 +- 0.07   duty  -121.56 +- 0.07
   200k  rising  -138.96 +- 0.07   falling  -135.87 +- 0.06   fundamental  -146.55 +- 0.10   duty  -137.68 +- 0.05
   600k  rising  -144.48 +- 0.04   falling  -142.51 +- 0.06   fundamental  -149.78 +- 0.05   duty  -144.52 +- 0.04
```

1. **What the sources put on the clock at +10 kHz is pulse width.** In the row's own records each edge reads −130 dBc/Hz at 7 to 20 kHz and half their distance as much; their mean reads 9 dB less. For two edges of one power the mean and the half-distance are in the ratio `(1 + ρ) : (1 − ρ)`, `ρ` the correlation of the two: here −0.78 at `T/400` and −0.92 at `T/800`. A level that moves in the output chain advances one edge of CLK_OUT and delays the other; a phase of the oscillator moves both together. The chain's device noise is the first kind.
2. **The row reads the remainder.** The fundamental, which is what the PHASE-NOISE row estimates, is −139.29 ± 0.93 dBc/Hz from 7 to 20 kHz at `T/400`, where section 28's eight records gave −140.78 ± 1.41 at +10 kHz alone, and −146.53 ± 0.54 in the `T/800` jitter records, where section 29 gave −144.5. From `T/400` to `T/800` the edges' own level falls by 2.7 dB and the remainder by 7.2 dB: it is not shown to be converged in the step, and it is not the oscillator's phase noise, which section 31 puts at −184 dBc/Hz from the sustaining stage.
3. **Each edge alone is at the draft's limit.** A measurement taken from one edge of CLK_OUT, as the PERIOD-JITTER row's crossings are, sees −130 dBc/Hz of slow pulse-width noise at `T/400`. It is slow, so it hardly enters adjacent periods; it would enter any instrument that triggers on one edge.
4. Beyond 60 kHz the line is what the records hold: at 60 to 200 kHz every sequence reads −117 to −122 at `T/400`. Nothing in sections 27 to 31 that was read at +100 kHz or +1 MHz is moved by it; anything integrated over the band would be.

### The plant at two levels in two windows

Level less the plant's own band, in dB: rising / falling / fundamental / duty. Standard error 2.27 dB in the first band and 1.31 dB in the second. The two units of section 32 were run again on this host for their exports and came back byte-identical.

| Unit | Plant, window | Carrier (Hz) | Beat (Hz) | Line, rising / falling (dBc/Hz) | 7 to 20 kHz | 20 to 60 kHz | `jit.txt` (first 16) |
|---|---|---:|---:|---|---|---|---|
| `plant_m120_r01` | −120, 1 | 23999568.9 | 172448 | −104.58 / −101.23 | +0.86 / −0.13 / −0.08 / −9.52 | −0.40 / −0.42 / −1.02 / −9.21 | `53ace9ebdb5acadc` |
| `plant_m120_r08` | −120, 8 | 23999569.5 | 172192 | −104.76 / −101.42 | −0.45 / −6.72 / −3.51 / −9.53 | +1.91 / −0.49 / +0.60 / −11.23 | `9af16edd6968be28` |
| `plant_m140_r01` | −140, 1 | 23999569.1 | 172353 | −104.78 / −101.38 | +1.72 / +0.55 / +0.81 / −9.75 | −0.29 / −0.15 / −0.87 / −8.79 | `7458179bf68122b9` |
| `plant_m140_r08` | −140, 8 | 23999569.9 | 172036 | −104.93 / −101.53 | +2.11 / −2.02 / −0.08 / −8.33 | +1.67 / +0.06 / +0.68 / −11.42 | `06335f1f412d91f7` |

1. **The falling edge's shortfall follows neither the level alone nor the window alone.** It is in realization 8's lowest band at both levels, −6.72 and −2.02 ± 2.27 dB, and not at 20 to 60 kHz, −0.49 and +0.06 ± 1.31; in realization 1 at −120 it is not there, −0.13 ± 2.27. At 20 to 60 kHz seven of the eight edges read the plant to within 0.5 dB and the eighth, the rising edge of the −120 plant in realization 8, +1.91 ± 1.31. Whether realization 8's falling edge is low at the lowest offsets, or its two bands read low by chance at the degrees of freedom they have, is not settled by two records.
2. **The fundamental reads the draft's plant in three of the four.** At −120 in realization 1, −0.08 ± 2.27 dB; at −140, +0.81 and −0.08; at −120 in realization 8, −3.51 ± 2.27, one and a half standard errors under. Section 32 read the last of these in one bin, −3.74 dB, and took it for a property of the level: the −140 plant in the same window reads −2.34 in that bin and −0.08 over the band. The flow reads the draft's `Sφ = 2e-12 rad²/Hz` on the candidate to within one standard error of a jitter record's lowest band. One jitter record cannot test the ±1.5 dB of section 13: that needs the row's length, four segments or more.
3. **A tenth of the plant reaches the clock as pulse width.** Half the distance of the edges stands 8.3 to 11.4 dB under the plant in all four records, at both levels and in both windows, where the fundamental stands within a decibel of it in three of the four. A buffer whose trip point is off the centre of its input would turn the plant's amplitude half, which the closed form leaves out, into pulse width; whether that is this path is not shown here. The row's quantity is not moved by it.
4. Beyond 60 kHz the line stands over the plant: 19 to 22 dB at −120 and 39 to 44 dB at −140, with the rest of the band on the plant's law to a few decibels at 200 kHz to 1.8 MHz.

### Where the records came from

No job was launched. The fleet at 05:01 UTC showed 16 vCPU in use and 256 reserved of the 224 vCPU budget, held by 8 launch reservations the oldest 22 h 41 min old, so every launch would have been refused as section 32's were. The three finished jobs of sections 28 and 29 were attached instead, which collects and launches nothing: `klt-sim-a2984eaf8efd` (`dense-a`, 4.8 GB), `klt-sim-c0c4d507bbb9` (`split-400`, 1.3 GB) and `klt-sim-ba6019dc9ad3` (`split-800`, 2.6 GB), all eight units of each `pass`. `edge_row` holds every file to the digest in `dense-steps-20261223.csv` or `plant-records-20261224.csv` and refuses any other.

The four planted units ran on this host through `klt sim --backend local`, 676 to 695 s each, two at a time on a host at a load of 17 to 24, all settled (period change −0.037 to +0.084 ppm, swing 4.6271 to 4.6314 V, motional RMS 2.7356 to 2.7381 mA). `plant_m140_r01` and `plant_m120_r08` are the units of section 32 again: the same decks `6b5bb933b3800173` and `5665fa7e4b33e92a`, the same exports `7458179bf68122b9` and `9af16edd6968be28`, the same 8,055,759 and 8,020,138 accepted steps. `plant_m120_r01` (deck `9a8b4bb239af6829`) and `plant_m140_r08` (deck `193ae66f9a5cff49`) are new; their rows are appended to [plant-records-20261224.csv](plant-records-20261224.csv).

### What remains

This list replaces that of section 32.

1. The line's origin: whether it is the solver's step pattern at the edge or the interpolation of the crossing between the solver's points, and a deck that keeps it out of the row's band, by a carrier or a step that puts the beat where nothing is read or by an export that resolves the crossing.
2. The PHASE-NOISE row as the remainder of two edges: what the output chain's device noise leaves in the mean of the two at +10 kHz, beside the computed paths of section 31, and why it falls by 7 dB from `T/400` to `T/800` where the edges fall by 2.7.
3. The two-edge reading at the row's length and resolution: the `T/800` phase records, which the unit bound killed (section 29), and the other sixteen at `T/400`, whose job the fleet refused six times (section 31).
4. The draft's planted control on the candidate to the ±1.5 dB of section 13: four segments or more of a planted deck at −120 in several windows, which is the `plant-a` pool of section 32.
5. Corners, supply and load for both rows.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/plant_noise.py" probe plant_m120_r01           # four units on this host, twelve minutes each, two at a time
python3 "$record/plant_noise.py" probe plant_m140_r08
python3 "$record/plant_noise.py" probe plant_m140_r01           # section 32's two units again, byte-identical
python3 "$record/plant_noise.py" probe plant_m120_r08
python3 "$record/dense_steps.py" compose dense-a split-400 split-800
python3 "$record/dense_steps.py" read dense-a klt-sim-a2984eaf8efd    # attaches three finished jobs; nothing is launched
python3 "$record/dense_steps.py" read split-400 klt-sim-c0c4d507bbb9
python3 "$record/dense_steps.py" read split-800 klt-sim-ba6019dc9ad3
python3 "$record/plant_noise.py" edges 2 > "$record/plant-edges-20261224.csv"
python3 "$record/plant_noise.py" summary
cd sim/tests && python3 -m unittest test_noise.PlantEdges test_noise.PlantNoise
```

## 34. The amplitude control: every source at a tenth of its PSD, and the candidate with no source — 2026-12-24

**At +10 kHz these decks read themselves.** Section 31 put the reading at +10 kHz 7 to 11 dB over everything the decks inject and left the solver's step as the one candidate with its size and its shape. The test is an amplitude control: the same deck with every source at a tenth of its PSD. A reading that is the sources' falls by 10 dB in power and its period jitter by the square root of the scale; the deck's own reading does not fall. The control is section 28's eight every-source `T/400` jitter records with nothing changed but the amplitude of their 48 held sources, the crystal's among them, beside the same candidate with no source at all at the step, tolerance, export and length of the others. From 7 to 20 kHz the pulse width of CLK_OUT falls by 9.93 ± 1.24 dB, and record by record, over pairs that share one noise sequence, by 9.87 ± 0.11 dB with a correlation of 0.99. The mean of the two edges, which is what the PHASE-NOISE row reads, does not fall: +1.30 ± 2.75 dB, and record by record −0.14 ± 3.11 dB with a correlation of −0.33. Each edge alone falls by 7.4 dB, to what the candidate reads with no source in it.

**The PERIOD-JITTER reading is the sources'.** The filtered period RMS pools to 1.820 ± 0.006 ps at the measured level and 0.5781 ± 0.0020 ps at a tenth of every source, where the sources alone give 0.5757 ps: 99.9 % of its variance falls with the sources. The candidate with no source reads 0.0576 and 0.0531 ps in two windows, a thousandth of the variance. The part of the reading that section 31 found beyond the chain's computed jitter, 0.6 to 0.8 ps RMS, falls with the rest: it is in what the decks inject and not in the solver.

**A deck with nothing in it reads −134.54 dBc/Hz at 7 to 20 kHz.** In the first window of its run the source-free candidate reads −134.54 dBc/Hz in the mean of its two edges, 7 dB over the eight every-source records, and in the next window −147.86. The deck's own reading at +10 kHz is therefore not one number, and in both windows it stands above the −151.4 dBc/Hz that section 31 computes for the candidate there. The row's reading of −141.66 ± 1.36 dBc/Hz is an upper bound on the candidate at +10 kHz, as section 31 said, and a deck of this kind cannot lower it: what the sources put on CLK_OUT there is pulse width, −130.00 ± 0.90 dBc/Hz, and what they leave in the mean of the edges is not resolved from zero by records whose own reading is of that size.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, at `T/400` with `trtol` 1/16 on the dense streams. The readings are in [amplitude-control-20261224.csv](amplitude-control-20261224.csv), the raw periods in blocks of 1000 in [amplitude-control-states-20261224.csv](amplitude-control-states-20261224.csv), the single bins around the carrier in [amplitude-control-offsets-20261224.csv](amplitude-control-offsets-20261224.csv) and the two edges over the bands in [amplitude-control-edges-20261224.csv](amplitude-control-edges-20261224.csv). `amplitude_control.py summary` prints everything below from them and from the records of sections 28 and 33.

### The control

`noise.dut_settling_deck(..., psd_scale=0.1)` renders a deck whose 28 white sources, the 25 devices', the crystal's and the two resistors', carry √0.1 of their amplitude and whose 1/f networks √0.1 of their output gain: a tenth of the one-sided PSD, white and 1/f alike. Streams, shifts, hold, step, tolerance, export grid, seed and every other card are those of the twin at the measured level. The header says `source_psd_scale=0.1` (`noise.source_psd_scale`), a deck whose injection was built at another scale is refused (`Injection.check_scale`), and a test holds the first and the last of the eight decks to their twins card by card. A deck at another than the measured scale is a control and never a row.

A reading of power `full` is a part that falls with the sources and the deck's own: at a tenth the first is a tenth and the second is what it was, so `tenth = scale × sources + solver` (`amplitude_control.split`). The two parts add to the reading and neither is bounded. A sources' part under zero is one the records do not resolve.

Both groups are settled at one operating point: swing 4.6315 to 4.6317 V, motional RMS current 2.7382 to 2.7383 mA, adjacent-window period change −0.455 to +0.698 ppm at the measured level and −0.124 to +0.454 ppm at a tenth, no block of 1000 raw periods alternating. Each twin accepted steps within 2.6 % of the other, so the deck costs what its twin does.

### The period jitter

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter. The measured level is section 28's `split-400`.

| Realization | Measured level (ps) | Every source at a tenth (ps) | Ratio | Over 1/√10 | Deck, tenth (first 16) | `jit.txt`, tenth (first 16) | Run (s) |
|---:|---:|---:|---:|---:|---|---|---:|
| 1 | 1.7992 | 0.5703 | 0.3170 | +0.24 % | `f64c62271b3b3c5f` | `65e4e0b44501226e` | 2317 |
| 2 | 1.7973 | 0.5718 | 0.3181 | +0.61 % | `a8f9b66db3a1fe63` | `c211d86637af5b37` | 2424 |
| 3 | 1.8243 | 0.5780 | 0.3168 | +0.19 % | `3cfd62df506827be` | `c1f6716375df8b66` | 2276 |
| 4 | 1.8276 | 0.5806 | 0.3177 | +0.46 % | `0964297c9a9716e1` | `83633d93c87c1e9a` | 2416 |
| 5 | 1.8386 | 0.5832 | 0.3172 | +0.31 % | `6fca1f4dde780dc5` | `11513aacfd765f39` | 2441 |
| 6 | 1.8228 | 0.5799 | 0.3181 | +0.60 % | `bd81cdc843854738` | `47177a601c9f5de5` | 2316 |
| 7 | 1.8474 | 0.5870 | 0.3177 | +0.48 % | `a75cfd81291b73e2` | `c4aed156b13f09f7` | 2339 |
| 8 | 1.8064 | 0.5741 | 0.3178 | +0.50 % | `6b4fec43ce5eb178` | `714ccaa07a358506` | 2502 |

1. **The reading falls by the square root of the scale.** Pooled over the eight realizations, 1.8205 ± 0.0064 ps at the measured level and 0.5781 ± 0.0020 ps at a tenth; the sources alone give 1.8205 × √0.1 = 0.5757 ps. The control reads 0.4 % above that and no twin more than 0.6 % above. The variance that does not fall is 0.09 % of the reading.
2. **The candidate without a source is a thousandth of the reading.** `dnone_t400` reads 0.0576 ps and `lnone_t400` 0.0531 ps, 0.10 % and 0.09 % of the variance at the measured level: the part the control leaves to the deck. Their raw periods move block to block with a lag-1 autocorrelation of 0.90 to 0.99 at 0.16 to 0.17 ps, a slow wander of the deck that the measurement filter removes; the records with sources read −0.27 to −0.50 at either level.
3. **What this settles for the PERIOD-JITTER row.** Section 31's part of the reading beyond the chain's computed jitter, 0.6 to 0.8 ps RMS at `T/400` and `T/800`, falls with the sources like the rest of it: it is in the injected sources, whose transfer the calculation under-counts, and not in the solver. With sections 28 and 29 the row's reading at nominal N is settled, 3.6 % between `T/400` and `T/800` over eight sequences at each, and the sources' to a thousandth. It is kept `incomplete` with the flow, whose coverage the last list names.

### The two edges over the bands

The bands and the four sequences are those of section 33: the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`). `full` is the power mean of section 28's eight records at the measured level and `tenth` that of the control's eight, each with the standard error of its mean; `change` is the second less the first, with both errors in quadrature; `sources` and `solver` are the two shares of the reading at the measured level; `twins` is the change record by record over the eight pairs, with the correlation of the two levels; `none` is the power mean of the two source-free records and `above none` what the control adds over it. Levels in dBc/Hz.

```
   7k  rising      full  -129.76 +- 0.95   tenth  -137.21 +- 0.66   change  -7.46 +- 1.15   sources   0.91   solver   0.09   twins  -7.23 +- 1.42   rho -0.56   none  -137.22   above none  +0.00
   7k  falling     full  -129.66 +- 0.93   tenth  -137.03 +- 0.70   change  -7.37 +- 1.17   sources   0.91   solver   0.09   twins  -7.12 +- 0.92   rho +0.40   none  -137.45   above none  +0.42
   7k  fundamental full  -141.66 +- 1.36   tenth  -140.35 +- 2.38   change  +1.30 +- 2.75   sources  -0.39   solver   1.39   twins  -0.14 +- 3.11   rho -0.33   none  -137.35   above none  -3.00
   7k  duty        full  -130.00 +- 0.90   tenth  -139.93 +- 0.85   change  -9.93 +- 1.24   sources   1.00   solver   0.00   twins  -9.87 +- 0.11   rho +0.99   none  -161.63   above none +21.70
  20k  rising      full  -135.25 +- 0.34   tenth  -145.36 +- 0.31   change -10.11 +- 0.46   sources   1.00   solver   0.00   twins -10.09 +- 0.07   rho +0.98   none  -159.49   above none +14.13
  20k  falling     full  -133.39 +- 0.18   tenth  -143.13 +- 0.27   change  -9.75 +- 0.32   sources   0.99   solver   0.01   twins  -9.78 +- 0.12   rho +0.92   none  -158.49   above none +15.36
  20k  fundamental full  -147.63 +- 0.34   tenth  -155.86 +- 0.45   change  -8.24 +- 0.57   sources   0.94   solver   0.06   twins  -8.32 +- 0.60   rho -0.15   none  -159.39   above none  +3.53
  20k  duty        full  -134.42 +- 0.26   tenth  -144.40 +- 0.28   change  -9.98 +- 0.39   sources   1.00   solver   0.00   twins  -9.99 +- 0.04   rho +0.99   none  -169.27   above none +24.87
  60k  rising      full  -120.35 +- 0.04   tenth  -120.42 +- 0.02   change  -0.08 +- 0.05   sources   0.02   solver   0.98   twins  -0.07 +- 0.03   rho +0.96   none  -120.46   above none  +0.04
  60k  falling     full  -117.02 +- 0.04   tenth  -117.04 +- 0.01   change  -0.02 +- 0.05   sources   0.00   solver   1.00   twins  -0.01 +- 0.03   rho +0.97   none  -117.04   above none  +0.01
  60k  fundamental full  -121.26 +- 0.08   tenth  -121.29 +- 0.03   change  -0.03 +- 0.08   sources   0.01   solver   0.99   twins  -0.03 +- 0.05   rho +0.98   none  -121.29   above none  +0.00
  60k  duty        full  -121.51 +- 0.11   tenth  -121.55 +- 0.04   change  -0.04 +- 0.12   sources   0.01   solver   0.99   twins  -0.03 +- 0.07   rho +0.97   none  -121.59   above none  +0.04
 200k  rising      full  -139.11 +- 0.10   tenth  -141.13 +- 0.04   change  -2.01 +- 0.11   sources   0.41   solver   0.59   twins  -2.01 +- 0.10   rho +0.18   none  -141.42   above none  +0.29
 200k  falling     full  -135.90 +- 0.12   tenth  -137.33 +- 0.04   change  -1.44 +- 0.13   sources   0.31   solver   0.69   twins  -1.43 +- 0.10   rho +0.63   none  -137.50   above none  +0.17
 200k  fundamental full  -146.60 +- 0.15   tenth  -149.42 +- 0.07   change  -2.82 +- 0.16   sources   0.53   solver   0.47   twins  -2.80 +- 0.13   rho +0.46   none  -149.85   above none  +0.44
 200k  duty        full  -137.75 +- 0.10   tenth  -139.23 +- 0.04   change  -1.48 +- 0.10   sources   0.32   solver   0.68   twins  -1.47 +- 0.09   rho +0.33   none  -139.41   above none  +0.18
 600k  rising      full  -144.42 +- 0.12   tenth  -153.67 +- 0.13   change  -9.25 +- 0.18   sources   0.98   solver   0.02   twins  -9.26 +- 0.06   rho +0.88   none  -161.83   above none  +8.16
 600k  falling     full  -142.43 +- 0.10   tenth  -151.77 +- 0.07   change  -9.34 +- 0.12   sources   0.98   solver   0.02   twins  -9.33 +- 0.09   rho +0.42   none  -159.51   above none  +7.74
 600k  fundamental full  -149.71 +- 0.13   tenth  -157.81 +- 0.10   change  -8.10 +- 0.16   sources   0.94   solver   0.06   twins  -8.10 +- 0.14   rho +0.29   none  -161.63   above none  +3.83
 600k  duty        full  -144.45 +- 0.07   tenth  -154.18 +- 0.08   change  -9.74 +- 0.11   sources   0.99   solver   0.01   twins  -9.74 +- 0.05   rho +0.75   none  -166.98   above none +12.80
```

1. **Pulse width is the sources'.** Half the distance of the two edges falls by 9.93 ± 1.24 dB from 7 to 20 kHz, by 9.98 ± 0.39 from 20 to 60 kHz and by 9.74 ± 0.11 from 600 kHz to 1.8 MHz; record by record by 9.87 ± 0.11, 9.99 ± 0.04 and 9.74 ± 0.05 dB, with correlations of 0.99, 0.99 and 0.75. Each twin repeats its noise sequence at the lower level. The last band falls a quarter of a decibel short of the scale, and the same quarter record by record: the source-free deck reads 12.8 dB under the control there, and the deck's reading at that distance raises the control by 0.22 dB. In the first band the source-free deck reads −161.63 dBc/Hz, 21.7 dB under the control.
2. **In the row's band each edge alone falls to the level of the source-free deck.** The rising edge falls by 7.46 ± 1.15 dB from 7 to 20 kHz and the falling edge by 7.37 ± 1.17, to −137.21 ± 0.66 and −137.03 ± 0.70 dBc/Hz; the source-free deck reads −137.22 and −137.45 over its two windows, 0.00 and 0.42 dB away. Ninety-one hundredths of each edge's power at the measured level is the sources' and nine the deck's own; at a tenth the two are of a size, so the edge falls by neither 10 dB nor nothing. Record by record the change is −7.23 ± 1.42 dB with a correlation of −0.56 on the rising edge and −7.12 ± 0.92 with 0.40 on the falling: at a tenth the deck's own reading is as large as the sources' and the pairs stop following one sequence. From 20 to 60 kHz each edge falls by 10 dB and stands 14 to 15 dB over the source-free deck, record by record by 10.09 ± 0.07 and 9.78 ± 0.12 dB with correlations of 0.98 and 0.92.
3. **The row's quantity does not fall at +10 kHz, and does from +30 kHz up.** The mean of the two edges changes by +1.30 ± 2.75 dB from 7 to 20 kHz and record by record by −0.14 ± 3.11 dB with a correlation of −0.33, where the same records' pulse width follows its sequence at 0.99. Its sources' share is −0.39: the records do not resolve it from zero. At a tenth it reads −140.35 ± 2.38 dBc/Hz, 3.00 dB under the source-free deck's −137.35. In one bin at +10 kHz it reads −141.73 ± 1.62 at the measured level and −141.81 ± 3.61 at a tenth, a change of −0.08 ± 3.95 dB whose sources' share, 0.02, is within its error of zero; at +30 kHz the change is −6.48 ± 2.86 dB, at +100 kHz −9.49 ± 3.21 and at +1 MHz −9.68 ± 1.80. Over the bands the mean falls by 8.24 ± 0.57 dB from 20 to 60 kHz and by 8.10 ± 0.16 dB from 600 kHz to 1.8 MHz. From +30 kHz up the row's quantity is the sources'; in the row's band it is not shown to be.
4. **The line is the deck's.** The line of section 33 is in every record of the control at the level it has with every source at its measured level: −104.46 to −104.98 dBc/Hz on the rising edge and −101.11 to −101.52 on the falling at a tenth, −104.73 and −101.32 in `dnone_t400` and −105.05 and −101.62 in `lnone_t400`, against −104.39 to −104.93 and −101.11 to −101.72 in section 33's twenty records. It stands at 172,848 Hz in all of them but `lnone_t400`, whose carrier, 23999566.3 Hz, is a few hertz under the others' and puts the beat at 173,466 Hz and the line in the next bin, 174,313 Hz. In its band, 60 to 200 kHz, every sequence stands within 0.15 dB of its level at a tenth and within 0.1 dB of the source-free deck. Its harmonics stand at twice and three times its offset, 344.8 and 517.3 kHz in `dnone_t400`, at −132.4 and −133.1 dBc/Hz in the mean of the edges and at −121.7 and −132.0 on the rising edge alone; in the control's first realization, at the same two offsets, at −132.5 and −132.8 and at −121.7 and −131.5. They are the two highest bins of the band from 200 to 600 kHz, where the control stands 0.17 to 0.44 dB over the source-free deck and every sequence falls by 1.4 to 2.8 dB.
5. **Section 33's question.** It asked why the mean of the edges falls by 7 dB from `T/400` to `T/800` where the edges fall by 2.7 dB. The mean at +10 kHz is the deck's reading, and that moves with the step (section 31: the solver moves the carrier by 14.4 ppm between the two); the edges are the sources', and a source's level does not.

### The candidate without a source

`none` and `none-later` run section 26's deterministic `T/400` deck at the control's tolerance, export and length: the every-source deck with no card of noise in it and the crystal's resistor back on `Rm`. `none-later` is the same deck enabled for twice the time, so that its window is the one after `none`'s. The level is the mean of the two edges, in dBc/Hz.

| Unit | Window | Filtered RMS (ps) | Raw RMS (ps) | +10 kHz, one bin | 7 to 20 kHz | 20 to 60 kHz | 60 to 200 kHz | 200 to 600 kHz | 600 kHz to 1.8 MHz | Run (s) | Deck / `jit.txt` (first 16) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| `dnone_t400` | 1 | 0.0576 | 0.1616 | -133.45 | -134.54 | -157.76 | -121.32 | -149.90 | -161.74 | 341 | `3247b09ee60d390f` / `d1261aac429db5b0` |
| `lnone_t400` | 2 | 0.0531 | 0.1618 | -156.67 | -147.86 | -162.03 | -121.26 | -149.81 | -161.53 | 669 | `1d34c99a81f4de14` / `76888e19d6f53a66` |

Both records are settled: period change +0.094 and −0.287 ppm, swing 4.6316 and 4.6321 V, motional RMS 2.7383 and 2.7385 mA.

1. **The deck's own reading at +10 kHz is large and is not one number.** It moves 13.3 dB between two windows of one run. The eight every-source records read −141.66 ± 1.36 dBc/Hz between the two and the eight at a tenth −140.35 ± 2.38. Whether the sources lower the deck's own reading there, or the two windows are two draws of a wide scatter, two windows do not say: a jitter record holds 3.7 independent bins in that band (section 33).
2. **Away from the line the deck reads under the control.** From 20 to 60 kHz the source-free deck reads −157.76 and −162.03 dBc/Hz against the control's −155.86 ± 0.45 at a tenth, and from 600 kHz to 1.8 MHz −161.7 and −161.5 against −157.81 ± 0.10; the band of the line and the band of its harmonics are the deck's at every scale. In the row's band it stands 16.8 dB and 3.5 dB above the −151.38 dBc/Hz that section 31 computes for the candidate, and the every-source records 9.7 dB above it.
3. **What this makes of the PHASE-NOISE row.** The row's estimate from decks of this kind, −141.66 ± 1.36 dBc/Hz from 7 to 20 kHz and −140.78 ± 1.41 at +10 kHz alone over the eight phase records (section 28), is the deck's own reading as far as these records can tell. It is under the draft's −130 dBc/Hz and it is not a measurement of the candidate. The row stays `incomplete`, and the estimate stays an upper bound on the candidate at +10 kHz.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `tenth-a` | `klt-sim-e63392469c0f` | `sim` | m6i.4xlarge | 4 | 01:18:26 | 2457 |
| `tenth-b` | `klt-sim-fdeda143d5ff` | `sim` | m6i.4xlarge | 4 | 01:31:12 | 2515 |

1. `tenth-b`'s first ask, `klt-sim-4e4ead3bf539` (01:18:54 UTC), was refused `batch_no_capacity` at every attempt of its 600 s wait: 64 vCPU running and 160 to 256 vCPU in flight against the 224 vCPU budget. `tenth-a` was admitted after three refusals and the second `tenth-b` after one. The units took 2276 to 2502 s each on the m6i.4xlarge, where their twins at the measured level took 1541 to 1604 s on a c7i.4xlarge (section 28). All eight `pass`.
2. `tenth-local` is the first realization under its own name, `ltenth_t400_r01`, started on this host (`loom-crew-8`) through `klt sim --backend local` at 01:17:24 UTC while the fleet's first asks were being refused; it ended at 01:40:42 UTC, 1397 s. The fleet's `dtenth_t400_r01` is the same deck `f64c62271b3b3c5f` with the same exports, `ss.txt` `6c28dbd554d08cd8` and `jit.txt` `65e4e0b44501226e`, and the same 8,068,264 accepted and 955,906 rejected steps. Its row is the fleet's.
3. `none` and `none-later` ran on the same host the same way, 07:12 to 07:32 UTC.

### What remains

This list replaces that of section 33.

1. A deck whose own reading at +10 kHz stands under the candidate's −151.4 dBc/Hz by a margin. The source-free deck reads −134.54 dBc/Hz in one window and −147.86 in the next. What moves it is untried: the solver's tolerances, its method, a finer step and an export that resolves the crossing. The harness's `solver` sets `trtol` and `chgtol` today. A source-free deck at `T/400` costs 341 s on this host, so the search needs no source in a deck and no fleet job.
2. What the sources leave in the mean of the two edges at +10 kHz, beside the computed paths of section 31. It needs the first item.
3. The other sixteen `T/400` phase records and the `T/800` ones at the row's length (sections 28, 29 and 33), to launch once the first item is met: before that they measure the deck.
4. Section 33's items 1, 4 and 5: the line's origin in the solver, the draft's planted control on the candidate to the ±1.5 dB of section 13 over four segments or more, and corners, supply and load for both rows.
5. The sources that follow the switching in the fifteen instances outside the output chain (criterion 3), the coverage the flow still lacks for both rows; and the independent calculation of the chain's jitter, which section 31 puts 0.6 to 0.8 ps under a reading now shown to fall with the injected sources.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/amplitude_control.py" compose tenth-a tenth-b
python3 "$record/amplitude_control.py" read tenth-a klt-sim-e63392469c0f   # attaches a finished job; nothing is launched
python3 "$record/amplitude_control.py" read tenth-b klt-sim-fdeda143d5ff   # the same
python3 "$record/amplitude_control.py" local tenth-local     # one deck on this host, 1397 s
python3 "$record/amplitude_control.py" local none            # 341 s
python3 "$record/amplitude_control.py" local none-later      # 669 s
python3 "$record/amplitude_control.py" read tenth-local local   # the three sealed runs of this host; the id is not read
python3 "$record/amplitude_control.py" read none local
python3 "$record/amplitude_control.py" read none-later local
python3 "$record/amplitude_control.py" states > "$record/amplitude-control-states-20261224.csv"
python3 "$record/amplitude_control.py" offsets > "$record/amplitude-control-offsets-20261224.csv"
python3 "$record/amplitude_control.py" edges 2 > "$record/amplitude-control-edges-20261224.csv"
python3 "$record/amplitude_control.py" summary
cd sim/tests && python3 -m unittest test_noise.SourceScale test_noise.AmplitudeControl
```

## 35. The solver search: the deck's own reading at +10 kHz is the truncation error of the step, and the `T/800` deck without a source stands under the candidate — 2026-12-24

**The reading is the solver's truncation error, and the step sets it.** Section 34 left the deck's own reading at +10 kHz large and not one number: the source-free `T/400` deck read −134.54 dBc/Hz from 7 to 20 kHz in one window and −147.86 in the next, over the −151.4 dBc/Hz that section 31 computes for the candidate, and what moves it untried. It is the deck's slow period wander, the 0.16 ps RMS of raw periods that section 34 saw move block to block at a lag-1 autocorrelation of 0.9 to 0.99, and it falls with the step as a truncation error does: the same candidate at `T/800`, at the engine's default tolerance and every other card unchanged, wanders 0.0206 ps and reads **−163.55 dBc/Hz** in one window and **−156.24** in the next, 12.2 and 4.8 dB under the candidate's −151.4 and −158.5 over the two in power. The relative bound of the step (`reltol`) moves it much less: at `T/400` a tenth of the default (1e-4) reads −155.82 and then −140.36 in the next window, 5.9 dB under the reference's two in power and 8.2 dB above the candidate in the second; a hundredth (1e-5) reads −161.91 in one window. `trtol` 1/64 reads −145.86; Gear's method moves the operating point (swing 4.4622 V, 3.7 % under) and reads −137.49 with four times the wander; `traponly` runs the reference's own steps and exports its record byte for byte.

**The line is the step's and none of the tolerances'.** In every record of this section the line of section 33 stands at the beat of the carrier with the deck's maximum step, `steps × (24 MHz − f)`: 172,848 Hz in the reference, 150,877 Hz at `reltol` 1e-4, 92,284 at 1e-5, 164,060 at `trtol` 1/64 and 716,255 under Gear, each the beat of that record's own carrier, and 67,383 Hz at `T/800`. Its level does not move with a tolerance: −104.56 to −104.99 dBc/Hz on the rising edge and −101.30 to −101.59 on the falling at `T/400`, against −120.78 to −121.15 and −117.82 to −118.08 at `T/800`. The band it falls in reads −120.93 to −121.32 dBc/Hz in every `T/400` deck of this section whatever its tolerance, and −147.45 to −148.17 in every `T/800` one. Two readings have two knobs: the step's truncation error at the lowest offsets, which the step and `reltol` set, and the beat of the carrier with the export grid, which only the step sets.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, with no source in it: section 26's deterministic `T/400` deck at `trtol` 1/16 (section 34's `dnone_t400`) with the solver's setting changed and nothing else, or section 26's `T/800` one. The settling rows are in [solver-search-20261224.csv](solver-search-20261224.csv), the two edges over the bands in [solver-edges-20261224.csv](solver-edges-20261224.csv) and the periodogram of every record to 200 kHz at every bin in [solver-spectra-20261224.csv](solver-spectra-20261224.csv); `solver_search.py summary` prints everything below from them.

### The search

`noise.solver_line` takes the integration rule of a deck's `solver` as `method` (`noise.SOLVER_METHODS`: `trap`, `gear` and `traponly`, the three ngspice-47 accepts; `gearonly`, `gearonly2` and `euler` are refused by the engine) and `reltol`, `abstol`, `vntol` and `maxord` beside `trtol` and `chgtol`. A deck that names no method is the deck it was: the eight recorded decks of sections 26 to 34 that a test holds to their digests are unchanged. `solver_search.py` composes each setting as a one-unit job and runs it on the host through `klt sim --backend local`, as section 34's `none` ran; the reference deck is held to section 34's `3247b09ee60d390f` and came back with its exports `d1261aac429db5b0` and `c8bb40be13e3b060` and its 8,024,331 accepted and 932,545 rejected steps: the engine runs the same deck alike on `loom-crew-8` and on `loom-crew-4`.

Levels are the mean of the two edges of CLK_OUT (`fundamental`, the row's quantity) unless said; `rest` is the mean of the six bins of the band above its three strongest; raw RMS is that of the 10,000 adjacent periods before the measurement filter.

| Unit | Setting | Window | Settled | Period change (ppm) | Swing (V) | Raw RMS (ps) | 7 to 20 kHz (dBc/Hz) | Rest | 20 to 60 kHz | 60 to 200 kHz | Run (s) | Deck / `jit.txt` (first 16) |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `sbase_t400` | the reference, `reltol` 1e-3, `trtol` 1/16 | 1 | yes | +0.094 | 4.631642 | 0.1616 | −134.54 | −147.56 | −157.76 | −121.32 | 557 | `3247b09ee60d390f` / `d1261aac429db5b0` |
| `lnone_t400` (section 34) | the reference | 2 | yes | −0.287 | 4.632061 | 0.1618 | −147.86 | — | −162.03 | −121.26 | 669 | `1d34c99a81f4de14` / `76888e19d6f53a66` |
| `straponly_t400` | `method=traponly` | 1 | yes | +0.094 | 4.631642 | 0.1616 | −134.54 | −147.56 | −157.76 | −121.32 | 523 | `3ad4fa8e5780812f` / `d1261aac429db5b0` |
| `sgear_t400` | `method=gear` | 1 | yes | +0.429 | 4.462232 | 0.6603 | −137.49 | −152.76 | −158.69 | −171.62 | 659 | `42f413253f68faad` / `5d8cf9e38c14ddc1` |
| `strtol64_t400` | `trtol` 1/64 | 1 | yes | +0.002 | 4.631724 | 0.1533 | −145.86 | −148.36 | −165.54 | −121.24 | 713 | `98364f59ba79abe8` / `b329d5aa7346ba99` |
| `sreltol4_t400` | `reltol` 1e-4 | 1 | yes | −0.007 | 4.631964 | 0.1414 | −155.82 | −160.95 | −172.96 | −121.05 | 774 | `b3c6580e1816cff7` / `dfbc1d06ac376c41` |
| `sreltol4_t400_later` | `reltol` 1e-4 | 2 | **no** | +1.454 | 4.632461 | 0.1419 | −140.36 | −143.98 | −157.57 | −120.97 | 1709 | `0115cc74bbd2bc01` / `aa0f1f44c97f29c4` |
| `sreltol5_t400` | `reltol` 1e-5 | 1 | yes | +0.000 | 4.632189 | 0.0866 | −161.91 | −165.23 | −167.14 | −120.93 | 1439 | `1add1986305da70a` / `a1a2f4e285235939` |
| `sbase_t800` | `T/800`, `reltol` 1e-3, `trtol` 1/16 | 1 | yes | +0.090 | 4.632130 | 0.0206 | −163.55 | −170.61 | −173.55 | −148.17 | 888 | `397a9daafe864bc6` / `545f145bccf174d8` |
| `sbase_t800_later` | `T/800`, `reltol` 1e-3 | 2 | yes | +0.106 | 4.632669 | 0.0317 | −156.24 | −166.77 | −169.00 | −147.45 | 1763 | `37366b329e65dbf5` / `3be7d26eb1843a71` |
| `sreltol4_t800` | `T/800`, `reltol` 1e-4 | 1 | yes | −0.050 | 4.632135 | 0.0119 | −170.83 | −183.04 | −185.95 | −148.04 | 1107 | `829baa4233454751` / `c5f4336b341be25b` |

The later windows are the same deck enabled for twice the time, as `lnone_t400` is of the reference; a jitter record is the last 10,050 periods before EN falls, so the two windows of a deck are disjoint. Runs are on `loom-crew-4` at a load of 10 to 11; section 34's reference took 341 s on `loom-crew-8`.

### What moves the reading

1. **The step, most.** Halving the maximum step from `T/400` to `T/800` lowers the deck's period wander from 0.1616 to 0.0206 ps, 7.8 times, and its reading at 7 to 20 kHz from −134.54 and −147.86 to −163.55 and −156.24: 29.0 and 8.4 dB in the two windows, −158.5 over two against −137.4. A truncation error of a second-order rule goes with the square of the step, and the wander goes with a little more than that square; a deck's reading in one window goes with less, because one window is a poor reading of a red spectrum (item 4).
2. **`reltol`, less at the same step.** At `T/400` a tenth of the default moves the wander from 0.1616 to 0.1414 ps, 1.14 times, for 1.5 times the steps; a hundredth moves it to 0.0866 ps, 1.9 times, for 2.5 times the steps. Over two windows the tenth reads −143.25 against the reference's −137.36: 5.9 dB. At `T/800` the tenth moves the wander from 0.0206 to 0.0119 ps and the one window from −163.55 to −170.83. `trtol` 1/64, which cuts the step at the edges alone, moves the wander to 0.1533 ps and one window to −145.86: the error is in the step over the whole cycle, not only at the clock's edges. The carrier moves with `reltol` as section 31 found it moves with the step: 23999568.9 Hz at the default, 23999621.3 at a tenth, 23999767.6 at a hundredth, and 23999915.2 at `T/800`.
3. **Gear's method moves the operating point.** The swing falls from 4.6316 to 4.4622 V and the motional RMS current from 2.7383 to 2.6376 mA, 3.7 % each, the wander rises four times to 0.66 ps, and the reading is 3 dB under the reference's in one window. The other settings hold the candidate's state to within 0.03 % in swing and current: 4.6316 to 4.6327 V and 2.7383 to 2.7389 mA. `traponly` is the reference: the trapezoidal rule never switches to Gear in this deck.
4. **One window is a poor reading of the reading.** The wander is red: in every record the three strongest bins of the band hold 63 to 98 % of its power, and `rest` stands 2 to 15 dB under the band. A bin of one segment has two degrees of freedom, so a deck's band level moves between its own windows by 7 to 16 dB: 13.3 for the reference, 15.5 for `reltol` 1e-4 and 7.3 at `T/800`, as much as many a setting of this section moves it in one window. The power mean of two windows is the reading to compare settings by, and the wander, which averages 10,000 periods, is the surer statistic: the two agree in order.
5. **The deck's reading is not settled at `T/400`.** With `reltol` 1e-4 the second window fails the 1 ppm settling check at +1.454 ppm, where its own first window reads −0.007 and the reference's second −0.287: at that step and tolerance the deck's period still moves between adjacent 50 µs windows by more than the flow accepts of a settled record. At `T/800` both windows pass, +0.090 and +0.106 ppm.

### What this makes of section 34's first item

A deck whose own reading at +10 kHz stands under the candidate's −151.4 dBc/Hz by a margin is the source-free `T/800` deck: −163.55 and −156.24 in two disjoint windows, −158.5 in power over the two, and −170.83 with `reltol` 1e-4 in one. No `T/400` deck of this section is shown to do so over two windows. `reltol` 1e-3 (the reference) and 1e-4 read above the computed level in at least one of their two; `reltol` 1e-5 reads −161.91, 10.5 dB under it, but in one window only, its second not run, and by item 4 one window does not settle a deck's reading. On the reference deck, the one section 34's sixteen `T/400` phase records were to use, those records would read the deck. What the `T/800` reading leaves unshown is the size of the margin: two windows of a red spectrum put it between 4.8 and 12.2 dB under the computed level in the band, and the deck's reading at +10 kHz alone, the row's offset, is one bin of each.

### Where the records came from

No job was launched. The ten decks ran on this host (`loom-crew-4`, 16 cores at a load of 10 to 11) through `klt sim --backend local`, two at a time, from 09:16 to 11:03 UTC, 523 to 1763 s each. The host rule keeps a grid of `ngspice -b` off this host; each deck is one operating point through the harness's own path, as section 34's two were.

### What remains

This list replaces that of section 34.

1. The PHASE-NOISE row at `T/800`: the eight every-source `T/800` phase records at the row's length, on the deck whose own reading stands under the candidate's. A `T/800` record ran 8200 to 8600 s as one unit (section 29), over the fleet's 7200 s ceiling: it needs the continuation of one transient across jobs, a longer ceiling, or a deck that costs less. The `T/400` phase records are not to be launched on the reference deck, which reads above the candidate there. The one cheaper candidate this section leaves open is `T/400` at `reltol` 1e-5 (1439 s for one window): its second window, `sreltol5_t400` enabled for twice the time, is to be run and to stand under −151.4 dBc/Hz and pass the settling check before any phase record is made on it.
2. The margin of the `T/800` deck's own reading, from more than two windows or a longer source-free record: two windows put it 4.8 to 12.2 dB under the candidate's −151.4 dBc/Hz in the band, and the row reads one bin.
3. What the sources leave in the mean of the two edges at +10 kHz beside the computed paths of section 31, on a deck whose own reading is under the candidate's.
4. The line at the beat of the carrier with the step: 16 dB lower at `T/800` than `T/400` and in none of the tolerances, so it is the export grid's or the maximum step's; an export that resolves the crossing, or a carrier or a step that puts the beat where nothing is read, is untried.
5. Section 33's items 4 and 5: the draft's planted control on the candidate to the ±1.5 dB of section 13 over four segments or more, and corners, supply and load for both rows; and section 34's item 5: the sources that follow the switching in the fifteen instances outside the output chain, and the independent calculation of the chain's jitter. Both rows stay `incomplete`.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/solver_search.py" local sbase_t400        # the reference, 557 s; two at a time on this host
python3 "$record/solver_search.py" local straponly_t400    # 523 s; the reference's own export
python3 "$record/solver_search.py" local sgear_t400        # 659 s
python3 "$record/solver_search.py" local sreltol4_t400     # 774 s
python3 "$record/solver_search.py" local strtol64_t400     # 713 s
python3 "$record/solver_search.py" local sreltol5_t400     # 1439 s
python3 "$record/solver_search.py" local sreltol4_t400_later  # 1709 s
python3 "$record/solver_search.py" local sbase_t800        # 888 s
python3 "$record/solver_search.py" local sreltol4_t800     # 1107 s
python3 "$record/solver_search.py" local sbase_t800_later  # 1763 s
python3 "$record/solver_search.py" record 2 > "$record/solver-search-20261224.csv"
python3 "$record/solver_search.py" edges 2 > "$record/solver-edges-20261224.csv"
python3 "$record/solver_search.py" spectra > "$record/solver-spectra-20261224.csv"
python3 "$record/solver_search.py" summary
cd sim/tests && python3 -m unittest test_noise.EdgeSteps.test_solver_options_change_the_tolerances_and_nothing_else test_noise.SolverSearch
```

## 36. The tightest `T/400` deck in its second window, the `T/800` decks at `reltol` 1e-5 and in later windows, and what an every-source phase record costs — 2026-12-24

**`T/400` at `reltol` 1e-5 stands under the candidate in both of its windows, the second by 1.6 dB.** Section 35 left one `T/400` deck open: at `reltol` 1e-5 the candidate without a source read −161.91 dBc/Hz from 7 to 20 kHz in one window, and its second window was to be run and to stand under the −151.4 that section 31 computes for the candidate. Enabled for twice the time, the deck passes the settling check (+0.004 ppm) and reads **−153.01**, 1.6 dB under the candidate; over the two windows −155.49 in power, 8.9 dB from one window to the other. Its raw periods wander 0.0880 ps in the second window against 0.0866 in the first. At +10 kHz alone the second window's bin reads −150.58 dBc/Hz, 0.8 dB above the candidate's computed level, where the six `T/800` windows of this record read 1.2 to 32.1 dB under it, the reference's third window the least. The deck is under the candidate in the band and not shown to be under it at the row's offset.

**At `T/800` the reading falls with `reltol`, and the reference's third window is −153.61.** In a third window of the reference the deck reads **−153.61 dBc/Hz** from 7 to 20 kHz against −163.55 and −156.24 in the first two, and its raw periods wander 0.0469 ps against 0.0206 and 0.0317: over the three windows −156.21 ± 2.97 in power, and in the third alone 1.6 dB under the candidate in the band and 1.2 dB under it in the bin at +10 kHz. The margin of the `T/800` reference does not hold over its run. `reltol` holds it: at `T/800` a tenth reads −170.83 and then **−179.19** in its second window, −173.25 in power over the two, and a hundredth −172.40 in one window, with raw wander of 0.0084 ps. Every deck that holds a margin over its windows costs 1.7 to 2.3 ceilings with every source.

**No setting of the search that reads under the candidate fits the fleet's ceiling with every source.** An every-source phase record at the reference took 5770 to 6225 s on the fleet for 28.4 to 30.3 M points (section 28), 0.85 of the `simlong` ceiling of 7200 s. The cost of a deck is its points: the source-free decks of this search cost 55 to 65 ns a point at every setting. By the points each setting takes, an every-source phase record at `T/400` costs 9,600 s at `reltol` 1e-4 and 15,600 s at 1e-5, and at `T/800` 9,400 s at the default, 12,200 s at `reltol` 1e-4 and 16,800 s at 1e-5: 1.3 to 2.3 ceilings, where the recorded `T/800` ones ran 8200 to 8600 s and were killed (section 29). The row's records are therefore not to be made on any deck of this search as the fleet is configured.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, with no source in it: section 26's deterministic deck at the unit's step with the solver of its setting and nothing else changed. The four new records' rows are appended to the three tables of section 35: the settling rows in [solver-search-20261224.csv](solver-search-20261224.csv), the two edges over the bands in [solver-edges-20261224.csv](solver-edges-20261224.csv) and the periodograms at every bin in [solver-spectra-20261224.csv](solver-spectra-20261224.csv). `solver_search.py collect` appends them, `cost` prints the cost table below, `table` the rows of this section's table, and `summary` every deck over the windows the record holds of it.

### The runs

Levels are the mean of the two edges of CLK_OUT (`fundamental`, the row's quantity) unless said; `rest` is the mean of the six bins of the band above its three strongest; raw RMS is that of the 10,000 adjacent periods before the measurement filter. The setting is the change from the reference of section 35 (`T/400`, `trtol` 1/16).

| Unit | Setting | Window | Settled | Period change (ppm) | Swing (V) | Raw RMS (ps) | 7 to 20 kHz (dBc/Hz) | Rest | 20 to 60 kHz | 60 to 200 kHz | Run (s) | Deck / `jit.txt` (first 16) |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `sreltol5_t400` (section 35) | `reltol 1e-5` | 1 | yes | +0.000 | 4.632189 | 0.0866 | −161.91 | −165.23 | −167.14 | −120.93 | 1439 | `1add1986305da70a` / `a1a2f4e285235939` |
| `sreltol5_t400_later` | `reltol 1e-5, the next window` | 2 | yes | +0.004 | 4.632744 | 0.0880 | −153.01 | −157.71 | −165.39 | −120.84 | 2785 | `fb6851f663782371` / `341e1c7df68909b5` |
| `sreltol5_t800` | `T/800, reltol 1e-5` | 1 | yes | −0.016 | 4.632182 | 0.0084 | −172.40 | −179.79 | −143.62 | −153.93 | 1577 | `13cf73205b47026e` / `88ab2c63040c6d13` |
| `sbase_t800` (section 35) | `T/800, trtol 1/16` | 1 | yes | +0.090 | 4.632130 | 0.0206 | −163.55 | −170.61 | −173.55 | −148.17 | 888 | `397a9daafe864bc6` / `545f145bccf174d8` |
| `sbase_t800_later` (section 35) | `T/800, trtol 1/16, the next window` | 2 | yes | +0.106 | 4.632669 | 0.0317 | −156.24 | −166.77 | −169.00 | −147.45 | 1763 | `37366b329e65dbf5` / `3be7d26eb1843a71` |
| `sbase_t800_third` | `T/800, trtol 1/16, the third window` | 3 | yes | −0.186 | 4.632781 | 0.0469 | −153.61 | −159.36 | −166.42 | −147.39 | 2485 | `b779cac5ae03da32` / `b4af5a48a62ae810` |
| `sreltol4_t800` (section 35) | `T/800, reltol 1e-4` | 1 | yes | −0.050 | 4.632135 | 0.0119 | −170.83 | −183.04 | −185.95 | −148.04 | 1107 | `829baa4233454751` / `c5f4336b341be25b` |
| `sreltol4_t800_later` | `T/800, reltol 1e-4, the next window` | 2 | yes | +0.023 | 4.632675 | 0.0227 | −179.19 | −184.79 | −184.33 | −147.66 | 2034 | `26af3d51f58f5d3e` / `77b2b1d6c12d9058` |

The −172.40 of `sreltol5_t800` is the one level of the three tables whose two edges disagree widely: read it with item 7.

The windows of one deck are disjoint: a jitter record is the last 10,050 periods before EN falls, so a later window is the same deck enabled for that many intervals. The second window is the one after the jitter record's and the third the one after that. Runs are on `loom-crew-4` at a load of 8 to 30, two at a time, through `klt sim --backend local`.

### What the windows say

1. **`T/400` at `reltol` 1e-5`: under the candidate in the band in both windows, narrowly in the second.** The deck reads −161.91 and −153.01 dBc/Hz from 7 to 20 kHz, −155.49 in power over the two with a scatter of 4.45 dB, against the reference's −134.54 and −147.86 (−137.4) and `reltol` 1e-4's −155.82 and −140.36 (−143.25, the second window unsettled). Both of its windows pass the settling check, +0.000 and +0.004 ppm, and hold the candidate's state: swing 4.6322 and 4.6327 V, motional RMS current 2.7386 and 2.7389 mA. It is the first `T/400` deck of the search that stands under −151.4 in two windows, and the second window stands 1.6 dB under it where one record's band carries a standard error of 2.27 dB.
2. **Its wander does not move between the windows; the band level does.** The raw periods wander 0.0866 and 0.0880 ps in the two windows, the surer statistic of section 35, where the band level moves 8.9 dB. In both windows the two edges read together, 1.02 and 0.03 dB apart: the deck's wander is a period wander, the same on both edges, and so in the row's quantity and not in the pulse width, which reads −169.06 and −186.90 dBc/Hz, 7 and 34 dB under the band's level. What moves between the windows is the level of the band's lowest bins, where the wander is red: the bin at 7.3 kHz reads −157.37 dBc/Hz in the first window and −147.92 in the second, and the three strongest bins hold 69 % and 77 % of the band.
3. **At the row's offset the second window reads at the candidate's level.** The bin at +10.25 kHz reads −171.70 dBc/Hz in the first window and −150.58 in the second, 0.8 dB above −151.4; the three strongest bins of the band (7.3, 8.8 and 10.3 kHz) read −147.92, −150.03 and −150.58 and hold 77 % of its power. The six `T/800` windows read −163.09, −166.75, −152.61, −171.17, −183.51 and −173.44 in that bin. By the wander the `T/400` deck at `reltol` 1e-5 is 4.2 times the `T/800` reference's in the first window and 2.8 times in the second; by the bin the row reads its second window is 12.5 dB above the `T/800` reference's first and 16.2 dB above its second.
4. **At `T/800` the reading falls with `reltol` and the wander with it.** From 7 to 20 kHz the reference reads −163.55, −156.24 and −153.61 in its three windows and `reltol` 1e-4 −170.83 and −179.19 in its two; over its windows −156.21 ± 2.97 and −173.25 ± 4.18 in power, 4.8 and 21.9 dB under the candidate. In the bin at +10.25 kHz the reference's windows read −163.09, −166.75 and −152.61, 11.7, 15.4 and 1.2 dB under −151.4; `reltol` 1e-4's read −171.17 and −183.51 and `reltol` 1e-5's −173.44. The reference deck is the one the eight every-source `T/800` phase records of section 29 were made on, at −146.53 ± 0.54 dBc/Hz: that reading stands 7.1 dB over the deck's own third window and 9.7 over its three in power, so if the two add in power the deck is 0.8 dB of it at most and 0.4 dB by the three windows' mean. The eight `T/400` records of section 28, at −141.66 ± 1.36 on a deck that reads −134.54 and −147.86, have no such separation.
5. **The step buys more wander per point than `reltol` does.** The `T/800` reference takes 24.8 M points per millisecond and wanders 0.0206 ps; the `T/400` deck at `reltol` 1e-4 takes 25.5 M and wanders 0.1414 ps: at the same cost, 6.9 times the wander from the tolerance as from the step. A tenth of `reltol` at `T/400` costs 1.6 times the reference's points for 1.14 times less wander; a hundredth 2.5 times the points for 1.9 times less; halving the step 1.5 times the points for 7.8 times less. The only knob that makes the deck quiet makes it cost what the ceiling cannot hold.
6. **The line's frequency follows the carrier alone and its level the step alone.** In `sreltol5_t800` the carrier is 23999933.3 Hz and the line stands at 52,734 Hz, the bin of the beat with the 800th harmonic of the step (53,360 Hz), in the band from 20 to 60 kHz: −130.99 dBc/Hz on the rising edge and −128.05 on the falling, where the other `T/800` records read −166 to −186 in that band. Its level is the reference's: −121.00 and −118.09 against −120.99 and −118.05 in `sbase_t800` and −121.15 and −118.08 in its next window, at `reltol` 1e-3; `reltol` 1e-4 reads −120.78 and −117.82. In `sreltol5_t400_later` the line stands at 92,284 Hz, where it stood in the first window, at −104.79 and −101.39 against −104.70 and −101.30. In every record of this section the line's level is its step's: −104.70 to −104.99 and −101.30 to −101.59 dBc/Hz on the two edges at `T/400`, −120.73 to −121.18 and −117.79 to −118.09 at `T/800`.
7. **The two edges of `sreltol5_t800` disagree, and its −172.40 is not an edge's level.** From 7 to 20 kHz its rising edge reads −173.45 dBc/Hz and its falling edge −165.66, 7.79 dB apart; the mean of the two edges, −172.40, lies between them, and the pulse width, −169.97, is above that mean. Every other record in [solver-edges-20261224.csv](solver-edges-20261224.csv) has its two edges within 7 dB and its pulse width under the mean of them. So the −172.40 is what is common to two edges that partly do not move together, in one window: it does not say what either edge reads, and it is not to be compared to a decibel with the other decks. That this deck is under the candidate's −151.4 does not rest on it: each edge alone is, the nearer by 14.3 dB, and so is the pulse width. Whether this is the deck's numerical floor is not established here. `SolverSearch` in `sim/tests` holds every other record to both checks (edges within 7 dB, pulse width under the mean) and excepts this one by name.

### What an every-source phase record costs

A phase record is the jitter record's deck with a longer enabled interval (1.85 ms for one spectrum of 993 Hz ENBW), and its cost is the points it takes. The points per millisecond are those of the setting's source-free jitter record, 0.55 ms of enabled interval. The eight every-source `T/400` phase records of section 28 (`phase_dense_t400_r01` to `r08`) took 5770 to 6225 s each for 28.4 to 30.3 M points: 204 ns a point on the fleet's instances. The source-free decks of this search take 55 to 65 ns a point on this host at every setting, so a setting's points per millisecond, read from its source-free record, scale that cost. `solver_search.py cost` prints the table from the two records.

| Unit | Setting | Points per ms | An every-source phase record (s) | Of the 7200 s ceiling | 7 to 20 kHz, source-free (dBc/Hz) |
|---|---|---:|---:|---:|---|
| `sbase_t400` | the reference, `T/400` | 16.3 | 6,148 (5,770 to 6,225 recorded) | 0.85 | −134.54 and −147.86: above the candidate |
| `straponly_t400` | `T/400`, the trapezoidal rule only | 16.3 | 6,148 | 0.85 | the reference's own record |
| `sgear_t400` | `T/400`, Gear's method | 19.5 | 7,371 | 1.02 | −137.49: above |
| `strtol64_t400` | `T/400`, `trtol` 1/64 | 21.2 | 8,006 | 1.11 | −145.86: above |
| `sbase_t800` | `T/800`, `reltol` 1e-3 | 24.8 | 9,376 (8,200 to 8,600 recorded, section 29) | 1.30 | −163.55, −156.24, −153.61: under, the third by 1.6 dB |
| `sreltol4_t400` | `T/400`, `reltol` 1e-4 | 25.5 | 9,646 | 1.34 | −155.82, −140.36: above in the second, unsettled |
| `sreltol4_t800` | `T/800`, `reltol` 1e-4 | 32.3 | 12,199 | 1.69 | −170.83, −179.19: under |
| `sreltol5_t400` | `T/400`, `reltol` 1e-5 | 41.4 | 15,620 | 2.17 | −161.91, −153.01: under in the band, at the candidate's level in the +10 kHz bin |
| `sreltol5_t800` | `T/800`, `reltol` 1e-5 | 44.4 | 16,760 | 2.33 | −172.40: under |

The reference is the one setting that fits the ceiling, and it reads the deck. Every setting that reads under the candidate takes more than one ceiling as one unit; the cheapest of them, the `T/800` reference at 8,200 to 8,600 s recorded, is 1.0 to 1.4 thousand seconds over it, and it is the one whose margin does not hold over its run.

### Where the records came from

No job was launched. The four new decks ran on this host (`loom-crew-4`, 16 cores at a load of 8 to 30) through `klt sim --backend local`, two at a time, from 13:53 to 15:20 UTC, 1577 to 2785 s each. `sreltol5_t400_later` is the deck of section 35's `sreltol5_t400` enabled for twice the time, and its 45.7 M accepted and rejected points are twice that record's 22.8 M.

### What remains

This list replaces that of section 35.

1. The PHASE-NOISE row needs a deck whose own reading stands under the candidate's and whose every-source record fits the fleet's 7200 s unit ceiling. No setting of this search is both: the reference fits and reads above the candidate; every setting that reads under takes 1.3 to 2.3 ceilings with every source, and the one that costs least, the `T/800` reference, does not hold its margin over its run. Three ways are open. A deck with fewer sources in it: the output chain's ten instances, the two resistors and the crystal, with the fifteen other instances left to the computed paths of section 31, which needs their bound under the switching profiles first (item 5) and then a record at `T/400` read against the eight every-source ones of section 28 in the jitter and in the bands where the reference deck's own reading is under the sources'. The continuation of one transient across jobs. Or a longer unit ceiling on the fleet.
2. The margin of the `T/800` deck's own reading: the reference's three windows put its own reading 12.2, 4.8 and 1.6 dB under the candidate's −151.4 dBc/Hz in the band, −156.21 ± 2.97 in power, and the third window's bin at +10 kHz 1.2 dB under it; the wander grows from window to window, 0.0206, 0.0317 and 0.0469 ps, as `reltol` 1e-4's does, 0.0119 and 0.0227 ps, while its band level falls. What makes the reference's reading rise over its run is untried: a fourth window, the operating point's slow drift (swing 4.6321 to 4.6328 V over the three) and the step pattern are the candidates.
3. What the sources leave in the mean of the two edges at +10 kHz beside the computed paths of section 31, on a deck whose own reading is under the candidate's.
4. The line at the beat of the carrier with the step: its frequency follows the carrier and its level the step at every tolerance of this search; an export that resolves the crossing, or a carrier or a step that puts the beat where nothing is read, is untried.
5. Section 33's items 4 and 5: the draft's planted control on the candidate to the ±1.5 dB of section 13 over four segments or more, and corners, supply and load for both rows; and section 34's item 5: the sources that follow the switching in the fifteen instances outside the output chain, and the independent calculation of the chain's jitter. Both rows stay `incomplete`.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/solver_search.py" local sreltol5_t400_later  # 2785 s; two at a time on this host
python3 "$record/solver_search.py" local sreltol5_t800       # 1577 s
python3 "$record/solver_search.py" local sbase_t800_third   # 2485 s
python3 "$record/solver_search.py" local sreltol4_t800_later  # 2034 s
python3 "$record/solver_search.py" collect 2      # appends the four new records to the three tables of section 35
python3 "$record/solver_search.py" table          # the rows of this section's table
python3 "$record/solver_search.py" cost           # what an every-source phase record costs at every setting
python3 "$record/solver_search.py" summary        # needs the ten records of section 35 beside these
cd sim/tests && python3 -m unittest test_noise.SolverSearch
```

## 37. The `T/800` reference in its fourth, fifth and sixth windows, and the same decks from another seed: the reading in the lowest band is the run's — 2026-12-24

**The reference's reading does not rise over its run, and from another seed the same deck reads at the candidate's level.** Section 36 left the `T/800` reference's own reading rising over its three windows, −163.55, −156.24 and −153.61 dBc/Hz from 7 to 20 kHz, and asked what made it rise: the operating point's slow drift or the step pattern. It does not rise; it moves. Enabled for a fourth, a fifth and a sixth interval, the deck reads **−165.09, −166.30 and −156.05**, and over the six windows **−157.70 ± 2.23 dBc/Hz in power**, from 2.2 to 14.9 dB under the candidate's computed −151.4, with its swing within 5 ppm of its last value from the third window on. Started from section 23's seed instead of section 26's (the settled peak current without the factor 1.0118), the same deck reads **−150.40** in its first window, 13.2 dB above the reference's first and 0.8 dB above the candidate's computed level, and **−166.44** in its second, 10.2 dB under the reference's second; the `T/800` deck at `reltol` 1e-4 from that seed reads **−152.42** where the reference's start reads −170.83 (section 35), 18.4 dB.

**What moves is a red departure of the edge, and it is the run's; the line and the cycle-to-cycle error are the setting's.** The seeded deck's line stands at the reference's level (−121.20 against −120.99 dBc/Hz on the rising edge, −117.89 against −118.05 on the falling) and its adjacent periods wander as the reference's do (0.0227 against 0.0206 ps in the first window, 0.0303 against 0.0317 in the second, and 0.0104 against 0.0119 at `reltol` 1e-4). What moves is everything under 6 kHz: the mean edge of the seeded deck's first window departs 0.830 ps RMS there, 13.8 times the reference's 0.0600 ps, and 0.706 ps against 0.0706 at `reltol` 1e-4; the three strongest bins of its lowest band hold 93 and 94 % of it, where the reference's first window holds 87 %. `reltol`, which halves the cycle-to-cycle error, leaves that departure where it is (0.706 against 0.830 ps, 1.4 dB) and the band with it (−152.42 against −150.40). Section 36's finding that `reltol` holds the margin at `T/800` is true of one start.

**It follows the amplitude while that is off by tenths of a percent.** The seeded deck's swing is 0.97 % under the reference's at 100 µs (4.589090 V against 4.633880), 0.26 % under at the end of its first window (4.620052 V, 2.731403 mA) and 0.05 % under at the end of its second (4.630250 V), and its carrier stands 1.3 Hz over the reference's in the first window and 0.2 Hz over in the second; at `reltol` 1e-4 the same start gives the same offset, 1.2 Hz. So the carrier sits about 0.2 ppm per percent of amplitude high while the amplitude is low, and as the amplitude settles the carrier drifts: the swing grows 0.7 % from 100 µs to the end of the first window and 0.2 % more to the end of the second, and the departure falls five times between the two windows (0.830 to 0.164 ps) as the band falls 16 dB (−150.40 to −166.44). In the reference the departure does not follow the swing: it is 0.0600, 0.0851, 0.0404, 0.0216, 0.0147 and 0.1345 ps over the six windows while the swing changes less and less (378 ppm from 100 µs to the first window's end, then 116, 24, 4, 2 and −1), and the sixth window, in which the swing moves 1 ppm, departs more than any before it. Below a tenth of a percent the departure is 0.015 to 0.135 ps, its spectrum is not one shape from window to window, and the band moves 12.7 dB: the third window departs less than the second under 6 kHz and reads 2.6 dB above it in the band.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, with no source in it: section 26's deterministic `T/800` deck with the solver of its setting and nothing else changed, enabled for the window's intervals; a deck of the seed is the same deck with the inductor's `ic` at `noise.settled_seed()` and differs from its twin in that line and the header's record of it. The six new records' rows are appended to the three tables of section 35: the settling rows in [solver-search-20261224.csv](solver-search-20261224.csv), the two edges over the bands in [solver-edges-20261224.csv](solver-edges-20261224.csv) and the periodograms at every bin in [solver-spectra-20261224.csv](solver-spectra-20261224.csv). `solver_search.py collect` appends them, `points` prints what each window takes, `red` the table of red content below, and `summary` every deck over the windows the record holds of it.

### The runs

Levels are the mean of the two edges of CLK_OUT (`fundamental`, the row's quantity) unless said; `rest` is the mean of the six bins of the band above its three strongest; raw RMS is that of the 10,000 adjacent periods before the measurement filter. The setting is the change from section 35's reference (`T/400`, `trtol` 1/16); a window is the deck enabled for that many intervals.

| Unit | Setting | Window | Settled | Period change (ppm) | Swing (V) | Raw RMS (ps) | 7 to 20 kHz (dBc/Hz) | Rest | 20 to 60 kHz | 60 to 200 kHz | Run (s) | Deck / `jit.txt` (first 16) |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `sbase_t800` (section 35) | `T/800, trtol 1/16` | 1 | yes | +0.090 | 4.632130 | 0.0206 | −163.55 | −170.61 | −173.55 | −148.17 | 888 | `397a9daafe864bc6` / `545f145bccf174d8` |
| `sbase_t800_later` (section 35) | `T/800, trtol 1/16, the next window` | 2 | yes | +0.106 | 4.632669 | 0.0317 | −156.24 | −166.77 | −169.00 | −147.45 | 1763 | `37366b329e65dbf5` / `3be7d26eb1843a71` |
| `sbase_t800_third` (section 36) | `T/800, trtol 1/16, the third window` | 3 | yes | −0.186 | 4.632781 | 0.0469 | −153.61 | −159.36 | −166.42 | −147.39 | 2485 | `b779cac5ae03da32` / `b4af5a48a62ae810` |
| `sbase_t800_fourth` | `T/800, trtol 1/16, the fourth window` | 4 | yes | +0.007 | 4.632798 | 0.0483 | −165.09 | −169.03 | −170.95 | −147.72 | 3220 | `51eef2b75a7f514c` / `7621a03a9f23ef92` |
| `sbase_t800_fifth` | `T/800, trtol 1/16, the fifth window` | 5 | yes | +0.140 | 4.632805 | 0.0464 | −166.30 | −168.09 | −170.43 | −147.42 | 4018 | `cc997aa59c47c936` / `d4310643e59a2c53` |
| `sbase_t800_sixth` | `T/800, trtol 1/16, the sixth window` | 6 | yes | −0.117 | 4.632802 | 0.0486 | −156.05 | −162.63 | −169.55 | −147.18 | 4764 | `4a363a2c73226985` / `2238a05e340c95ca` |
| `sseed_t800` | `T/800, trtol 1/16, the settled seed` | 1 | yes | +0.138 | 4.620052 | 0.0227 | −150.40 | −160.34 | −171.05 | −142.08 | 785 | `7d710af0fc1c7e72` / `46da01479461c2b2` |
| `sseed_t800_later` | `T/800, trtol 1/16, the settled seed, the next window` | 2 | yes | +0.128 | 4.630250 | 0.0303 | −166.44 | −169.59 | −171.96 | −148.89 | 1665 | `84fc2234487cfe34` / `9b8ab2f377d89554` |
| `sreltol4_t800` (section 35) | `T/800, reltol 1e-4` | 1 | yes | −0.050 | 4.632135 | 0.0119 | −170.83 | −183.04 | −185.95 | −148.04 | 1107 | `829baa4233454751` / `c5f4336b341be25b` |
| `sseed4_t800` | `T/800, reltol 1e-4, the settled seed` | 1 | yes | +0.090 | 4.620057 | 0.0104 | −152.42 | −162.79 | −169.64 | −141.74 | 1097 | `29717adf6e253dde` / `0d6f1f644dc0b0d8` |

The windows of one deck are disjoint: a jitter record is the last 10,050 periods before EN falls, from 0.131 to 0.550 ms in the first window and from 2.881 to 3.300 ms in the sixth. A phase record of the row (1.85 ms) is the first three. Runs are on `loom-crew-5` (16 cores at a load of 5 to 10) through `klt sim --backend local`, three or four at a time.

### The red content

`red` reads each window's committed periodogram of the mean edge three ways: the RMS departure of the edge in ps of every bin under 6 kHz, the lowest band's four lowest bins, and the share of the band its three strongest bins hold.

| Unit | Window | Departure under 6 kHz (ps) | Bin 7324 Hz | Bin 8789 Hz | Bin 10254 Hz | Bin 11719 Hz | 7 to 20 kHz | Strongest three |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `sbase_t800` | 1 | 0.0600 | −155.54 | −167.82 | −163.09 | −168.41 | −163.55 | 87 % |
| `sbase_t800_later` | 2 | 0.0851 | −148.16 | −153.87 | −166.75 | −161.30 | −156.24 | 94 % |
| `sbase_t800_third` | 3 | 0.0404 | −147.53 | −150.39 | −152.61 | −156.78 | −153.61 | 82 % |
| `sbase_t800_fourth` | 4 | 0.0216 | −158.72 | −177.95 | −168.28 | −169.37 | −165.09 | 73 % |
| `sbase_t800_fifth` | 5 | 0.0147 | −168.14 | −167.24 | −163.17 | −163.48 | −166.30 | 56 % |
| `sbase_t800_sixth` | 6 | 0.1345 | −148.84 | −153.05 | −166.89 | −162.37 | −156.05 | 85 % |
| `sseed_t800` | 1 | 0.8301 | −141.98 | −149.42 | −157.68 | −157.59 | −150.40 | 93 % |
| `sseed_t800_later` | 2 | 0.1636 | −175.04 | −179.73 | −166.24 | −169.46 | −166.44 | 68 % |
| `sreltol4_t800` | 1 | 0.0706 | −162.08 | −192.64 | −171.17 | −182.12 | −170.83 | 96 % |
| `sseed4_t800` | 1 | 0.7059 | −143.58 | −158.34 | −155.14 | −162.21 | −152.42 | 94 % |

### What the windows say

1. **The reference over six windows.** From 7 to 20 kHz it reads −163.55, −156.24, −153.61, −165.09, −166.30 and −156.05 dBc/Hz, and in the bin at +10.25 kHz −163.09, −166.75, −152.61, −168.28, −163.17 and −166.89. Every window is under the candidate's computed −151.4 in the band and in that bin: the third is the nearest, 2.2 dB under it in the band, and the fifth the farthest, 14.9 dB. In power over the six windows −157.70 ± 2.23; over the three section 36 recorded, −156.21 ± 2.97, as that section says. The rise of the first three windows is not a trend: the fourth and fifth are 11.5 and 12.7 dB under the third, and the sixth is back within 0.2 dB of the second. The swing settles through them, 4.632130, 4.632669, 4.632781, 4.632798, 4.632805 and 4.632802 V, and all six pass the settling check. In the fifth, and in the seeded deck's second, the centre of the pulse reads under its width (−165.26 and −160.59 dBc/Hz): the two edges are 2.6 dB apart and move against each other, as the edges of the every-source records do (section 33), so the row's quantity is the quieter of the three; in the other four windows, and in the other two records of the seed, the width reads under the centre. `SolverSearch` holds every record but these two and `sreltol5_t800` to a width under the centre.
2. **Two starts, one setting.** Section 35 read the deck's own reading as the truncation error of the step, which the step and `reltol` set, and took the raw RMS for its surer statistic. The seed moves neither of the two errors the setting makes: the line stands at 67,383 Hz in both decks at the reference's level, and the raw RMS reads 0.0227 against 0.0206 ps and 0.0303 against 0.0317. What the seed moves is the reading at the lowest offsets: the red departure under 6 kHz by 13.8 times between the two starts in the first window, and the band by 18.4 dB at `reltol` 1e-4. It is that reading the row has at +10 kHz: the seeded deck's first window reads −157.68 dBc/Hz in that bin, 5.4 dB above the reference's first window and 9.1 above its second.
3. **The raw RMS and the band are not one thing over a run.** The reference's adjacent periods wander 0.0206, 0.0317, 0.0469, 0.0483, 0.0464 and 0.0486 ps over its six windows, 2.4 times from the first to the sixth, and from the third on they are flat, 0.046 to 0.049 ps, while the band moves 12.7 dB between its highest and lowest windows and the departure under 6 kHz nine times (0.0147 to 0.1345 ps). Section 35's item 4 took the raw RMS for the surer statistic of a setting; from the third window on it does not track the band: it is the cycle-to-cycle error, and it does not carry the red departure.
4. **The amplitude.** Between the two starts the swing is 0.26 % apart at the end of the first window and 0.05 % at the end of the second, the carrier 1.3 and 0.2 Hz apart, the departure under 6 kHz 13.8 and 1.9 times apart, and the band 13.2 dB above and 10.2 dB under. The carrier's offset is the same at `reltol` 1e-4, 1.2 Hz for the same 0.26 %: it is the amplitude's and not the solver's tolerance. As the seeded deck's amplitude comes to the limit cycle its reading comes under the reference's own second window; in the reference, its swing within 5 ppm of its last value from the third window on and within 2 ppm from the fourth, the departure is 0.015 to 0.135 ps and does not follow the swing: what is left there is not the amplitude's drift.
5. **The step count.** The reference takes 13.66, 13.61, 13.51, 13.58, 13.61 and 13.41 M points in its six windows, 0.809, 0.792, 0.760, 0.779, 0.793 and 0.734 M of them rejected, and the seeded deck 13.72 and 13.63 M: the step pattern changes by 1.5 % from window to window, in neither direction, and does not order the band. The sixth window takes the fewest points of the run and departs the most, the third the second fewest and departs little. At `reltol` 1e-4 the two starts take 17.77 and 17.80 M. The step pattern of section 36's item 2 is not what moves the band.
6. **The line.** It stands within a bin of the beat of the carrier with the step in every new record, 67,383 Hz for the five at the default tolerance and 64,453 Hz for the seeded deck at `reltol` 1e-4, at the level of its step and of no seed: −121.20 to −120.66 and −118.15 to −117.89 dBc/Hz on the two edges.

### What this makes of the row's deck

The eight every-source `T/800` records of section 29 (−146.53 ± 0.54 dBc/Hz) ran from the reference's start over 1.85 ms, the first three windows, where the source-free deck reads −156.21 ± 2.97 in power and −163.09, −166.75 and −152.61 in the bin at +10 kHz. If the sources leave the run's drift alone, the deck is 0.8 dB of their reading at most, as section 36 says. That is a statement about a run that starts as the reference does and is read where the reference's first three windows are; beyond them the deck's reading moves as much as in them (−165.09, −166.30 and −156.05; −157.70 ± 2.23 over the six), and a longer record would not be a quieter one. A start 0.26 % from the limit cycle reads at the candidate's level in its first window at either tolerance, and the deck's own reading is not read off its setting: a transient continued across jobs restarts the run and would carry a departure of its own. No record is to be made on a continued start, or on any other, until its own source-free windows are read; and whether the sources leave the drift alone is the amplitude control of section 34 at `T/800`, not yet run: from the reference's start the mean of the two edges is to fall to about −153.6 dBc/Hz with every source at a tenth of its PSD, 7 dB and not the 10 of the sources, if the deck's own −156.2 stays.

### Where the records came from

No job was launched. The six decks ran on this host (`loom-crew-5`, 16 cores at a load of 5 to 10) through `klt sim --backend local`, at most four at a time, from 16:35 to 17:59 UTC, 785 to 4764 s each. Each is one operating point through the harness's own path, as sections 35 and 36 ran theirs; the host rule keeps a grid of `ngspice -b` off this host.

### What remains

This list replaces that of section 36.

1. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, which the fleet's 7200 s unit ceiling refuses as one unit (8200 to 8600 s, section 29). Three ways are open, as before: fewer sources in the deck (the output chain's ten instances, the two resistors and the crystal, with the fifteen other instances bounded under their switching profiles first, item 5), a longer unit ceiling on the fleet, or the continuation of one transient across jobs, which restarts the run and is to be read in its own source-free windows before any record is made on it.
2. Whether the sources leave the run's drift alone: the amplitude control of section 34 on the `T/800` deck, every source at a tenth of its PSD from the reference's start over its first window. The mean of the two edges is to fall to about −153.6 dBc/Hz if the deck's own reading stays; a fall of the full 10 dB would put the deck's own reading under the sources' tenth.
3. The red departure at the reference's level, 0.015 to 0.135 ps under 6 kHz: it follows the amplitude by tenths of a percent, and at the reference's, where the swings of the last three windows lie within 2 ppm of one another, it moves nine times between windows and does not follow the swing. What sets it there is untried: the drift of the operating point's other slow nodes (the reference's carrier moves 0.1 Hz between windows), the step pattern, and a start within 0.01 % of the limit cycle (the seed from the later windows' own current).
4. Section 36's items 3 to 5: what the sources leave in the mean of the two edges at +10 kHz beside the computed paths of section 31; the line at the beat of the carrier with the step; the draft's planted control on the candidate to the ±1.5 dB of section 13 over four segments or more; corners, supply and load for both rows; and the sources that follow the switching in the fifteen instances outside the output chain. Both rows stay `incomplete`.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/solver_search.py" local sseed_t800        # 785 s; at most four at a time on this host
python3 "$record/solver_search.py" local sseed4_t800       # 1097 s
python3 "$record/solver_search.py" local sseed_t800_later  # 1665 s
python3 "$record/solver_search.py" local sbase_t800_fourth # 3220 s
python3 "$record/solver_search.py" local sbase_t800_fifth  # 4018 s
python3 "$record/solver_search.py" local sbase_t800_sixth  # 4764 s
python3 "$record/solver_search.py" collect 2      # appends the six new records to the three tables of section 35
python3 "$record/solver_search.py" table sbase_t800_fourth sbase_t800_fifth sbase_t800_sixth sseed_t800 sseed_t800_later sseed4_t800
python3 "$record/solver_search.py" points         # what each window takes
python3 "$record/solver_search.py" red            # the red content of every window, from the committed periodograms
python3 "$record/solver_search.py" summary        # needs the ten records of section 35 beside these
cd sim/tests && python3 -m unittest test_noise.SolverSearch
```

## 38. The amplitude control at `T/800`: the row's quantity falls by the full scale, and the deck's own reading is not in it — 2026-12-24

**At `T/800` the row's quantity is the sources'.** Section 37 asked whether the sources leave the run's drift alone, and named the test: the amplitude control of section 34 on the `T/800` deck, every source at a tenth of its PSD from the reference's start over its first window. They do not leave it, because it is not there to be left. The mean of the two edges of CLK_OUT falls from −146.53 ± 0.54 to **−156.30 ± 0.50 dBc/Hz** from 7 to 20 kHz, by **9.77 ± 0.73 dB**, where the scale is 10; record by record, over the eight pairs that share one noise sequence, by −9.73 ± 0.47 dB with a correlation of 0.59 and by 8.3 to 11.6 dB in every pair. In the bin at +10 kHz alone it falls by 10.82 ± 1.55 dB, from −144.49 ± 0.90 to −155.31 ± 1.26. Section 37 put the tenth at −153.59 dBc/Hz if the deck's own −156.21 stayed and at −155.82 if the −163.55 of its first window did: the tenth reads 2.7 dB under the first and 0.5 dB under the second, 0.23 ± 0.50 dB above the full fall of the scale. What does not fall is −168.75 dBc/Hz by the control and −163.5 at one standard error of it, 2 % of the reading: the departure that the same deck without a source shows at −163.55 in this window is not resolved in the every-source deck. So the `T/800` reading at +10 kHz is the sources' to within a tenth of a decibel, where at `T/400` the row's quantity did not fall (section 34: +1.30 ± 2.75 dB) and the deck without a source reads 3.5 to 16.8 dB over the candidate's computed level.

**Every sequence falls by the scale away from the line.** Each edge alone falls from 7 to 20 kHz by 9.95 ± 1.23 and 9.80 ± 1.13 dB and their pulse width by 9.87 ± 1.16, record by record by −9.91 ± 0.10, −9.86 ± 0.14 and −9.88 ± 0.08 dB with correlations of 0.99, 0.99 and 1.00: at `T/400` each edge fell by 7.4 dB and stopped at the deck's level. From 20 to 60 kHz, from 200 to 600 kHz and from 600 kHz to 1.8 MHz all four sequences fall by 9.74 to 10.08 dB, and the pulse width at every offset from +10 kHz to +1 MHz by 10.05 ± 2.59 to 9.90 ± 2.45 dB. In the band of the line, 60 to 200 kHz, each sequence falls by 1.1 to 2.1 dB and the control stands within 0.2 dB of the deck without a source: the line is the deck's at `T/800` as it is at `T/400`, at 67,383 Hz in all eight controls.

**The PERIOD-JITTER reading is the sources', as at `T/400`.** 1.8889 ± 0.0059 ps RMS at the measured level and 0.5981 ± 0.0018 ps at a tenth, where the sources alone give 0.5973: 99.97 % of the variance falls with the sources, and no twin stands more than 0.28 % over the square root of the scale.

**Under 6 kHz the departure does not fall with the sources.** The RMS departure of the mean edge under 6 kHz reads 0.090 to 0.377 ps at the measured level, 0.033 to 0.344 ps at a tenth and 0.0600 ps without a source, and it does not follow the twin: the second pair reads 0.1300 and 0.3436 ps, the first 0.1272 and 0.0330. It is the deck's own departure of section 37, of a size with the sources' at the measured level and moving from run to run as that moves from window to window. It lies under the row's offset, and in the lowest bin of the row's band it stands in single records: −149.16 dBc/Hz at 7324 Hz in the seventh control, where its twin's tenth would be −149.24 and its twin reads −139.24.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, at `T/800` with `trtol` 1/16 on the dense streams. The eight rows are appended to the four tables of section 34, [amplitude-control-20261224.csv](amplitude-control-20261224.csv), [amplitude-control-states-20261224.csv](amplitude-control-states-20261224.csv), [amplitude-control-offsets-20261224.csv](amplitude-control-offsets-20261224.csv) and [amplitude-control-edges-20261224.csv](amplitude-control-edges-20261224.csv); the red departure of the three levels is in [amplitude-control-red-20261224.csv](amplitude-control-red-20261224.csv). `amplitude_control.py summary` prints the single bins, the period jitter and the bands at each step, `table 800` the period-jitter and band tables below and `red 800 table` the table of red content.

### The control

The decks are section 29's `split-800`, the eight realizations of the every-source jitter record at `T/800` on the dense streams (`dsplit_t800_r01` to `r08`), with nothing changed but the scale of their 48 held sources: `noise.dut_settling_deck(..., psd_scale=0.1)` as in section 34, so that the streams, shifts, hold of 0.3125 ns, step, tolerance, export grid and seed are their twins' and every record stands beside one at the measured level. They run on the fleet's `simlong` profile, since their twins took 3595 to 3813 s and the `sim` profile's unit bound is 3460 s: two pools of four with a worker each, `tenth-800-a` and `tenth-800-b`, each admitted at its first ask. The twins' own job of section 29 (`klt-sim-ba6019dc9ad3`) was attached again on this host: its decks compose to their recorded digests and its rows come back as recorded, so the two levels are read from their exports side by side. The record without a source is the `T/800` reference's first window (`sbase_t800` of section 35): a jitter record is the last 10,050 periods before EN falls, from 0.131 to 0.550 ms, which is that window.

Both groups are settled at one operating point: swing 4.632084 to 4.632171 V and motional RMS current 2.738571 to 2.738622 mA at a tenth against 4.631984 to 4.632263 V and 2.738511 to 2.738672 mA at the measured level, adjacent-window period change −0.113 to +0.311 ppm against −0.482 to +0.883 ppm, no block of 1000 raw periods alternating. Each twin accepted steps within 0.8 % of the other, so the deck costs what its twin does.

A reading at `T/800` is compared with three levels, as section 37 set them. The tenth reads −153.59 dBc/Hz in the band if the deck's own reading is what its three first windows read in power (−156.21), −155.82 if it is what its first window reads (−163.55), and −156.53 if nothing of the deck stays, the full 10 dB of the scale.

### The period jitter

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter. The measured level is section 29's `split-800`.

| Realization | Measured level (ps) | Every source at a tenth (ps) | Ratio | Over 1/√10 | Raw, tenth (ps) | Run (s) | Deck / `jit.txt` (first 16) |
|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 1.8868 | 0.5983 | 0.3171 | +0.28 % | 0.5973 | 3602 | `13aa7b655fe6c0f5` / `920a2f7e8a94e555` |
| 2 | 1.8883 | 0.5969 | 0.3161 | -0.04 % | 0.5967 | 3690 | `6501fd0a33f6178d` / `08b6ed768b34c03b` |
| 3 | 1.9260 | 0.6096 | 0.3165 | +0.09 % | 0.6112 | 3681 | `ff9a3654574ab658` / `9638641b594f339b` |
| 4 | 1.8876 | 0.5977 | 0.3166 | +0.13 % | 0.5987 | 3760 | `801a16fcea0de314` / `e7490d1c9e06f182` |
| 5 | 1.8770 | 0.5942 | 0.3166 | +0.11 % | 0.5955 | 3619 | `a018b4260209b98b` / `3fa8952a058d308a` |
| 6 | 1.8692 | 0.5925 | 0.3170 | +0.24 % | 0.5931 | 3682 | `475a52b374dc42b5` / `d16dc849831ae1b1` |
| 7 | 1.8867 | 0.5974 | 0.3166 | +0.13 % | 0.5979 | 3932 | `ea295926f2195f5e` / `2516d70e2e5ce6ec` |
| 8 | 1.8892 | 0.5977 | 0.3164 | +0.05 % | 0.5984 | 3588 | `d85538cf3302eee9` / `be53c1ef18df091f` |

1. **The reading falls by the square root of the scale.** Pooled over the eight realizations, 1.8889 ± 0.0059 ps at the measured level and 0.5981 ± 0.0018 ps at a tenth; the sources alone give 1.8889 × √0.1 = 0.5973 ps. The control reads 0.1 % above that and no twin more than 0.28 % above. The variance that does not fall is 0.03 % of the reading.
2. **The deck is a thousandth of the jitter.** The raw periods of the controls move block to block at 0.56 to 0.65 ps with a lag-1 autocorrelation of −0.39 to −0.49, white edge noise, as their twins' do: the slow wander of 0.0206 ps that the same deck shows without a source (section 35) is not in them to see. What this settles for the PERIOD-JITTER row is what section 34 settled at `T/400`: the reading at nominal N is the injected sources', settled between `T/400` and `T/800` (section 29), and kept `incomplete` with the flow, whose coverage the last list names.

### The two edges over the bands

The bands and the four sequences are those of section 33: the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`). `full` is the power mean of section 29's eight records at the measured level and `tenth` that of the control's eight, each with the standard error of its mean; `change` is the second less the first, with both errors in quadrature; `deck` is what the control says the deck reads by itself, the part that does not fall (`amplitude_control.bare`), `under 0` where it is not a decibel; `none` is the first window of the source-free reference and `above none` how far the control stands over it; `kept` is where the control would read if that window's reading stayed in the every-source deck (`amplitude_control.kept`); `twins` is the change record by record over the eight pairs, with the correlation of the two levels. Levels in dBc/Hz.

```
   7k  rising      full  -133.05 +- 0.87   tenth  -143.00 +- 0.87   change  -9.95 +- 1.23   deck  -162.12   none  -165.59   above none +22.59   kept  -143.03   twins  -9.91 +- 0.10   rho +0.99
   7k  falling     full  -131.75 +- 0.77   tenth  -141.56 +- 0.82   change  -9.80 +- 1.13   deck  -154.66   none  -158.98   above none +17.42   kept  -141.68   twins  -9.86 +- 0.14   rho +0.99
   7k  fundamental full  -146.53 +- 0.54   tenth  -156.30 +- 0.50   change  -9.77 +- 0.73   deck  -168.75   none  -163.55   above none  +7.25   kept  -155.82   twins  -9.73 +- 0.47   rho +0.59
   7k  duty        full  -132.52 +- 0.81   tenth  -142.39 +- 0.82   change  -9.87 +- 1.16   deck  -157.38   none  -164.82   above none +22.43   kept  -142.50   twins  -9.88 +- 0.08   rho +1.00
  20k  rising      full  -135.43 +- 0.33   tenth  -145.52 +- 0.33   change -10.08 +- 0.46   deck  under 0   none  -171.48   above none +25.96   twins -10.08 +- 0.04   rho +0.99
  20k  falling     full  -133.19 +- 0.42   tenth  -143.17 +- 0.45   change  -9.99 +- 0.62   deck  -168.63   none  -165.89   above none +22.72   kept  -143.17   twins -10.02 +- 0.06   rho +0.99
  20k  fundamental full  -147.35 +- 0.36   tenth  -157.10 +- 0.42   change  -9.74 +- 0.56   deck  -169.08   none  -173.55   above none +16.45   kept  -157.26   twins  -9.78 +- 0.21   rho +0.87
  20k  duty        full  -134.38 +- 0.38   tenth  -144.42 +- 0.40   change -10.04 +- 0.55   deck  under 0   none  -169.20   above none +24.78   twins -10.05 +- 0.03   rho +1.00
  60k  rising      full  -135.32 +- 0.24   tenth  -136.74 +- 0.11   change  -1.41 +- 0.27   deck  -136.92   none  -136.71   above none  -0.03   kept  -136.55   twins  -1.37 +- 0.14   rho +0.94
  60k  falling     full  -132.69 +- 0.21   tenth  -133.77 +- 0.11   change  -1.08 +- 0.24   deck  -133.91   none  -133.74   above none  -0.03   kept  -133.62   twins  -1.05 +- 0.12   rho +0.95
  60k  fundamental full  -145.91 +- 0.25   tenth  -147.97 +- 0.16   change  -2.06 +- 0.30   deck  -148.27   none  -148.17   above none  +0.20   kept  -147.88   twins  -2.03 +- 0.11   rho +0.94
  60k  duty        full  -134.08 +- 0.23   tenth  -135.23 +- 0.11   change  -1.14 +- 0.25   deck  -135.38   none  -135.19   above none  -0.04   kept  -135.07   twins  -1.11 +- 0.13   rho +0.95
 200k  rising      full  -142.41 +- 0.19   tenth  -152.22 +- 0.18   change  -9.81 +- 0.26   deck  -165.45   none  -165.96   above none +13.74   kept  -152.24   twins  -9.81 +- 0.04   rho +0.98
 200k  falling     full  -140.38 +- 0.18   tenth  -150.33 +- 0.17   change  -9.95 +- 0.25   deck  -169.34   none  -168.73   above none +18.40   kept  -150.32   twins  -9.95 +- 0.02   rho +0.99
 200k  fundamental full  -150.16 +- 0.29   tenth  -159.90 +- 0.27   change  -9.74 +- 0.40   deck  -171.85   none  -171.63   above none +11.73   kept  -159.89   twins  -9.73 +- 0.06   rho +0.98
 200k  duty        full  -141.88 +- 0.17   tenth  -151.80 +- 0.16   change  -9.92 +- 0.24   deck  -168.59   none  -169.03   above none +17.23   kept  -151.80   twins  -9.91 +- 0.03   rho +0.98
 600k  rising      full  -144.60 +- 0.12   tenth  -154.60 +- 0.12   change -10.00 +- 0.16   deck  under 0   none  -186.59   above none +31.99   twins -10.00 +- 0.01   rho +1.00
 600k  falling     full  -142.86 +- 0.08   tenth  -152.85 +- 0.08   change -10.00 +- 0.12   deck  -184.83   none  -181.24   above none +28.39   kept  -152.85   twins -10.00 +- 0.01   rho +1.00
 600k  fundamental full  -150.47 +- 0.10   tenth  -160.46 +- 0.10   change  -9.99 +- 0.14   deck  -189.09   none  -185.74   above none +25.28   kept  -160.46   twins -10.00 +- 0.01   rho +1.00
 600k  duty        full  -144.65 +- 0.12   tenth  -154.65 +- 0.12   change -10.00 +- 0.17   deck  -189.82   none  -186.60   above none +31.95   kept  -154.65   twins -10.00 +- 0.01   rho +1.00
```

1. **The row's quantity falls by the scale in its band and in its bin.** From 7 to 20 kHz the mean of the two edges changes by −9.77 ± 0.73 dB and record by record by −9.73 ± 0.47 dB: 0.23 ± 0.50 dB above the full fall, and not within its error of the −153.59 that a deck reading −156.21 would give. Its part that does not fall is −168.75 dBc/Hz, 0.6 % of the reading, and −163.5 at one standard error of the control, 2 %: 0.09 dB of the reading at most. In the bin at +10 kHz the change is −10.82 ± 1.55 dB, at +30 kHz −10.09 ± 2.80, at +100 kHz −9.50 ± 2.17 and at +1 MHz −10.13 ± 4.73, and the pulse width's at the same four offsets −10.05 ± 2.59, −9.90 ± 2.45, −10.05 ± 3.17 and −10.05 ± 1.67 dB. At `T/400` the mean of the two edges changed by +1.30 ± 2.75 dB in the same band on a deck that read −134.54 and −147.86 without a source; at `T/800` the deck reads −163.55 there and the mean falls.
2. **Each edge alone falls by the scale to the level the sources give.** The rising edge falls by 9.95 ± 1.23 dB from 7 to 20 kHz and the falling edge by 9.80 ± 1.13, record by record by −9.91 ± 0.10 dB with a correlation of 0.99 and by −9.86 ± 0.14 with 0.99, and each stands 17 to 23 dB over the source-free window afterwards. At `T/400` each edge fell by 7.4 dB and stopped where the deck without a source reads; here the deck's edges read −165.59 and −158.98 dBc/Hz, 22 and 17 dB under the control.
3. **From +20 kHz up every sequence is the sources', and the line is the deck's.** From 20 to 60 kHz the four sequences change by −10.08 ± 0.46, −9.99 ± 0.62, −9.74 ± 0.56 and −10.04 ± 0.55 dB, from 200 to 600 kHz by −9.81 ± 0.26 to −9.74 ± 0.40, and from 600 kHz to 1.8 MHz by −10.00 ± 0.16, −10.00 ± 0.12, −9.99 ± 0.14 and −10.00 ± 0.17, record by record by −10.00 ± 0.01 with correlations of 1.00. In the band of the line each sequence changes by −1.41 ± 0.27, −1.08 ± 0.24, −2.06 ± 0.30 and −1.14 ± 0.25 dB and stands within 0.2 dB of the source-free window: the sources' content of that band falls by 10 dB and the line does not move. The controls' line stands at 67,383 Hz in all eight, at −120.77 to −121.71 dBc/Hz on the rising edge and −117.79 to −118.58 on the falling, the step's level in every record of sections 35 to 37; their twins read −120.43 to −123.95 and −120.06 to −117.54 at the measured level, and two of them, `dsplit_t800_r05` and `r08`, in the next bin, 68,847 Hz.
4. **Where a `tenth` stands under the full fall the control gives no decibel for the deck.** In three cells of the table the control reads more than 10 dB under the measured level, by 0.1 to 0.3 dB within errors of 0.2 to 0.6: what does not fall is under zero there, and the record's `deck` cell says so rather than print a level the control does not measure.

### The red departure

`red 800` reads each record's own export the way `solver_search.py red` reads a committed periodogram: the RMS departure in ps of each sequence under 6 kHz, the four lowest bins of the lowest band in the mean of the two edges, and the share of that band its three strongest bins hold. The twins are read where their job is attached; the window without a source from the solver search's committed periodogram, which reads the mean of the two edges only.

| Unit | Level | Departure under 6 kHz (ps) | Rising (ps) | Falling (ps) | Pulse width (ps) | Bin 7324 Hz | Bin 8789 Hz | Bin 10254 Hz | Bin 11719 Hz | Strongest three |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `dsplit_t800_r01` | every source at the measured level | 0.1272 | 0.2762 | 0.0377 | 0.1507 | −151.51 | −150.52 | −149.96 | −148.90 | 54 % |
| `dsplit_t800_r02` | every source at the measured level | 0.1300 | 0.3138 | 0.2741 | 0.2644 | −147.20 | −148.25 | −143.44 | −142.84 | 55 % |
| `dsplit_t800_r03` | every source at the measured level | 0.1943 | 0.3109 | 0.5795 | 0.4225 | −149.19 | −144.92 | −146.27 | −153.10 | 55 % |
| `dsplit_t800_r04` | every source at the measured level | 0.3766 | 0.3342 | 0.5891 | 0.2958 | −141.80 | −144.34 | −146.40 | −148.19 | 66 % |
| `dsplit_t800_r05` | every source at the measured level | 0.1800 | 0.1341 | 0.2465 | 0.0835 | −152.66 | −150.38 | −143.72 | −142.38 | 67 % |
| `dsplit_t800_r06` | every source at the measured level | 0.2574 | 0.2721 | 0.7148 | 0.4757 | −142.60 | −152.46 | −142.89 | −145.23 | 83 % |
| `dsplit_t800_r07` | every source at the measured level | 0.1560 | 0.2793 | 0.5731 | 0.4229 | −139.24 | −139.56 | −141.64 | −144.39 | 80 % |
| `dsplit_t800_r08` | every source at the measured level | 0.0897 | 0.3069 | 0.3945 | 0.3419 | −148.08 | −146.10 | −146.57 | −150.23 | 49 % |
| `dtenth_t800_r01` | every source at a tenth | 0.0330 | 0.0502 | 0.0370 | 0.0292 | −151.11 | −155.23 | −161.94 | −161.74 | 70 % |
| `dtenth_t800_r02` | every source at a tenth | 0.3436 | 0.3796 | 0.3226 | 0.0774 | −153.05 | −155.02 | −153.16 | −154.97 | 64 % |
| `dtenth_t800_r03` | every source at a tenth | 0.1116 | 0.0897 | 0.2472 | 0.1487 | −156.51 | −157.74 | −154.92 | −158.87 | 60 % |
| `dtenth_t800_r04` | every source at a tenth | 0.1631 | 0.1532 | 0.2402 | 0.1183 | −153.54 | −162.45 | −159.78 | −162.60 | 63 % |
| `dtenth_t800_r05` | every source at a tenth | 0.0779 | 0.0372 | 0.1311 | 0.0566 | −159.43 | −154.65 | −151.54 | −151.53 | 68 % |
| `dtenth_t800_r06` | every source at a tenth | 0.0698 | 0.1048 | 0.2416 | 0.1726 | −153.83 | −161.05 | −155.10 | −155.47 | 79 % |
| `dtenth_t800_r07` | every source at a tenth | 0.1432 | 0.0491 | 0.2895 | 0.1503 | −149.16 | −150.99 | −155.20 | −154.90 | 70 % |
| `dtenth_t800_r08` | every source at a tenth | 0.1977 | 0.1567 | 0.2854 | 0.1179 | −157.74 | −166.46 | −161.15 | −158.29 | 57 % |
| `sbase_t800` | no source | 0.0600 | — | — | — | −155.54 | −167.82 | −163.09 | −168.41 | 87 % |

1. **The departure under 6 kHz is not the sources'.** In the mean of the two edges it reads 0.090 to 0.377 ps at the measured level over 0.0600 ps without a source, and at a tenth 0.033 to 0.344 ps: 0.1425 against 0.1889 ps over the eight pairs, where the sources alone would give a third of it. It does not follow the twin: the correlation of the eight pairs is −0.18, and the second control departs 2.6 times its twin. Each edge alone reads 0.134 to 0.334 and 0.038 to 0.715 ps at the measured level and 0.037 to 0.380 and 0.037 to 0.323 at a tenth.
2. **It is the deck's own departure, and it is where section 37 found it.** Without a source the same deck departs 0.0600 ps in this window and 0.015 to 0.135 in its six; with the sources at a tenth the controls depart 0.033 to 0.344. In the lowest bin of the row's band the controls read −149.16 to −159.43 dBc/Hz against the source-free window's −155.54, and the three strongest bins of the band hold 57 to 79 % of it. The sources' departure under 6 kHz at the measured level, 0.090 to 0.377 ps, is therefore of a size with the deck's, and the control cannot take the two apart there; it can in the band the row reads, where the sources stand 17 dB and more over the deck's own.
3. **What this leaves of section 37's item 3.** The deck's departure moves from run to run as it moves from window to window: the sources change the run. What sets its level where the swing is settled to ppm is untried there and is untried here.

### What this makes of the row's deck

1. **Section 34's reading is a statement about `T/400`.** There the deck reads −134.54 and −147.86 dBc/Hz without a source, 7 dB above the eight every-source records' −141.66 in one window and 6 dB under it in the next, and the row's quantity does not fall. At `T/800` the deck reads −163.55 in the same window and the row's quantity falls by the scale: the eight every-source `T/800` records of section 29 read the decks' sources to within a tenth of a decibel, −146.53 ± 0.54 dBc/Hz from 7 to 20 kHz and −144.49 ± 0.90 in the bin at +10 kHz.
2. **What the sources leave beside the computed paths (section 36's item 3).** Section 31 computes −151.4 dBc/Hz for the decks' content at +10 kHz with every path it computed. The sources leave −146.56 ± 0.54 in the band, 4.8 dB above it, and −144.49 ± 0.90 in the bin, 6.9 dB; the part above the computed content falls with the sources, record by record with the rest, so it is in what the decks inject and in its transfer to the clock and not in the solver. Section 31's hypothesis, a scatter of the carrier per solver step, is excluded at `T/800` by the control.
3. **The row's records.** That the deck's own reading is not resolved over the reference's first window does not make the row's longer record the sources' everywhere: a phase record of the row runs 1.85 ms, the reference's first three windows, and in the third the source-free deck's bin at +10.25 kHz reads −152.61 dBc/Hz, 8 dB under the sources' bin. The twelve more records at the row's length are still refused by the fleet's unit ceiling as one unit (section 29), and a start continued across jobs is still to be read in its own source-free windows before any record is made on it; the control bounds what that reading may cost, since the sources' bin is −144.49 ± 0.90 and a deck's own at −155 would be a third of a decibel of it.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `tenth-800-a` | `klt-sim-e6139a981256` | `simlong` | m6i.4xlarge | 4 | 19:36:45 | 3772 |
| `tenth-800-b` | `klt-sim-a7fb37f92fef` | `simlong` | m6i.4xlarge | 4 | 19:38:15 | 3944 |

1. Both asks were admitted at once, submitted one after the other with `--submit-only --wait-for-capacity 600`; the fleet's budget read 160 vCPU in use and 64 reserved of 224 at 19:32 UTC. The units took 3588 to 3932 s each on the m6i.4xlarge, where their twins took 3595 to 3813 s (section 29). All eight `pass`.
2. The twins' job of section 29, `klt-sim-ba6019dc9ad3`, was attached again on this host (`loom-crew-4`) with `dense_steps.py read split-800`: eight decks of their recorded digests, eight rows as recorded, read for their exports.
3. The window without a source is section 35's `sbase_t800`, from the committed tables of the solver search; no deck ran on this host.

### What remains

This list replaces that of section 37.

1. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Three ways, as before: fewer sources in the deck (the output chain's ten instances, the two resistors and the crystal, with the fifteen other instances bounded under their switching profiles first, item 4), a longer unit ceiling on the fleet, or the continuation of one transient across jobs, which restarts the run: its own source-free window at +10 kHz is to be read first and to stand under about −155 dBc/Hz there, since the sources' bin is −144.49 ± 0.90 and what does not fall with them is bounded at −163.5.
2. What the sources leave in the mean of the two edges at +10 kHz is 4.8 ± 0.5 dB above the −151.4 dBc/Hz that section 31 computes for the decks' content in the band, and 6.9 dB in the bin: where it is in the injected sources' transfer is uncomputed. The independent calculation of the chain's jitter and noise (section 31 puts it 0.6 to 0.8 ps under the reading) and the fifteen other instances under their switching profiles are where it is to be found.
3. The red departure under 6 kHz does not fall with the sources and does not follow the twin: 0.033 to 0.344 ps at a tenth against 0.090 to 0.377 at the measured level and 0.0600 without a source. It lies under the row's offset and shows in the lowest bin of the row's band in single records; what sets its level is section 37's item 3, untried.
4. Section 33's items 4 and 5 and section 34's item 5: the draft's planted control on the candidate to the ±1.5 dB of section 13 over four segments or more; corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain. Both rows stay `incomplete`.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/amplitude_control.py" compose tenth-800-a tenth-800-b
klt sim "$record/_build/fleet/amplitude/tenth-800-a/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-e6139a981256
klt sim "$record/_build/fleet/amplitude/tenth-800-b/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-a7fb37f92fef
python3 "$record/dense_steps.py" compose split-800                 # section 29's decks, at their recorded digests
python3 "$record/dense_steps.py" read split-800 klt-sim-ba6019dc9ad3   # attaches the twins; nothing is launched
python3 "$record/amplitude_control.py" read tenth-800-a klt-sim-e6139a981256   # attaches a finished job; nothing is launched
python3 "$record/amplitude_control.py" read tenth-800-b klt-sim-a7fb37f92fef
python3 "$record/amplitude_control.py" collect 2            # appends the eight records to the four tables of section 34
python3 "$record/amplitude_control.py" red 800 > "$record/amplitude-control-red-20261224.csv"
python3 "$record/amplitude_control.py" summary
python3 "$record/amplitude_control.py" table 800
python3 "$record/amplitude_control.py" red 800 table
cd sim/tests && python3 -m unittest test_noise.AmplitudeControl
```

## 39. The draft's planted control on the candidate at the row's length: the plant read within a decibel of its closed form in the row's band, and its window in the sidebands about the carrier — 2026-12-24

**At the row's length, in the row's band, the flow reads the draft's `Sφ = 2e-12 rad²/Hz` on the candidate to within the ±1.5 dB of section 13.** The plant alone in the candidate (with the crystal's own source, 81 dB under it) at −120 dBc/Hz, over the length of a phase record (1.85 ms, 41,880 cycles), in five windows: the mean of the two edges of CLK_OUT, which is what the row reads, stands **−0.66 ± 0.72 dB** from the closed form of the plant from 7 to 20 kHz and **+0.71 ± 0.43 dB** from 20 to 60 kHz, over 20 segments of 10,000 cycles, each with the standard error of its five records. In the row's own bin, one spectrum of 986.8 Hz ENBW per record, the five read **−116.28 ± 1.35 dBc/Hz**, 3.7 dB over the plant, where five spectra of a bin of two degrees of freedom scatter from 4.9 dB under to 3.1 dB over a level and the ideal clock of section 8 read 1.5 dB over: the bin is not resolved by five spectra, and the draft's twenty are what resolve it. **The row's limit rejects the plant in every record:** each of the five levels stands over −130 dBc/Hz. The candidate with no source at all, at the same step, tolerance, length and resolution, reads −136.59 dBc/Hz in the band and −141.65 in the row's bin, 15 dB under the plant.

**The plant's own samples at baseband are the plant's level in a window and not its window.** Sections 32 and 33 predicted each planted record from the plant's samples over the window the estimator reads, integrated as frequency noise, and read the −140 plant 0.22 dB from that prediction in one bin and the −120 plant −0.08 ± 2.27 dB in another. Here the baseband samples of a record put through the row's own estimator read 0.1 to 15.7 dB under the record (mean +6.94 ± 2.52 dB, record less baseband), and at every third bin from 5.2 to 39.5 kHz the record's coefficient is collinear with the baseband samples' in 26 % of the bins, the 29.5 % two independent coefficients of two degrees of freedom give. It is collinear with the **quadrature half of the plant's sidebands about the carrier** in 64 %, with the phase of their ratio within 27° of zero where they are. The frequency of the clock follows the plant's quadrature half (the closed form of section 32), whose fine structure is the sequence's content at the carrier and not at baseband: two parts of one white sequence, of the same level and uncorrelated. The closed form is therefore the prediction of a planted record, in level; a per-window prediction from the baseband samples carries the scatter of a second realization, and the record's comparisons from here are made against the closed form.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/400`, `trtol` 1/16, the dense streams and 400 exported samples per period: the setting of the planted units of sections 32 and 33 and of the row's eight `T/400` phase records. The readings are in [draft-plant-20261224.csv](draft-plant-20261224.csv), the bands in [draft-plant-edges-20261224.csv](draft-plant-edges-20261224.csv) and the two comparisons of every bin in [draft-plant-sidebands-20261224.csv](draft-plant-sidebands-20261224.csv); `draft_plant.py summary` prints everything below.

### The control

Five realizations of the −120 plant, `phase_plant_m120_r01` to `r05`, at shifts of 1 to 5 times `REALIZATION_STRIDE` on the plant's stream, and the candidate without a source, `phase_plant_det`: section 26's phase deck at `T/400` with the tolerance of the dense records, EN held for 1.85 ms and the last 41,880 CLK_OUT periods exported at the step's own grid, started from the settled seed of section 23. Each is read three ways: by the row's estimator (`noise.phase_row`, which discards 0.18 ms and reads one segment of 1.51 ms, 986.8 Hz ENBW, one bin at +10 kHz); by the edge spectrum of the first segment (`edge_steps.near_carrier`, 10,000 cycles, 3.6 kHz ENBW); and by the two edges over the bands of section 33 in all four segments (`plant_noise.edge_row`). A planted record is compared with the closed form at its own motional current (`plant_noise.nominal_level`; `nominal_band` for a band), and, as sections 32 and 33 compared it, with its baseband samples.

### The records

| Unit | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw / filtered RMS (ps) | Steps accepted / rejected | Deck / `jit.txt` / `ss.txt` (first 16) |
|---|---:|---|---:|---:|---:|---|---|---|
| `phase_plant_m120_r01` | 2081 | yes | −0.050 | 4.631949 | 2.738461 | 0.1873 / 0.1050 | 26,996,380 / 3,088,149 | `a5a6e62decb364db` / `deef6dd255dd8511` / `c7121469f5253e1f` |
| `phase_plant_m120_r02` | 2057 | yes | +0.209 | 4.634595 | 2.740034 | 0.1876 / 0.1043 | 26,702,159 / 2,986,650 | `93bab9ba0e52a751` / `5fb2b5ca2d66a91c` / `cc56d4492df74aa6` |
| `phase_plant_m120_r03` | 2009 | yes | +0.514 | 4.630746 | 2.737740 | 0.1870 / 0.1039 | 26,401,779 / 2,838,997 | `cae0bda6baabecfa` / `2855596afef6e858` / `ef6b43ec585a99c6` |
| `phase_plant_m120_r04` | 2097 | yes | −0.038 | 4.634977 | 2.740264 | 0.1866 / 0.1043 | 27,054,166 / 3,131,262 | `29f2cc0e42dd1e92` / `3cc13ceb656cd2a9` / `e640fbda6963e19a` |
| `phase_plant_m120_r05` | 2057 | yes | −0.609 | 4.627249 | 2.735660 | 0.1871 / 0.1050 | 26,701,667 / 2,989,821 | `8f6bc7c54527f11c` / `9fdc261a5ae21270` / `7a8fdb2b6c8b7a4c` |
| `phase_plant_det` | 1906 | yes | −0.107 | 4.632173 | 2.738591 | 0.1646 / 0.0619 | 26,253,422 / 2,774,230 | `056b03ffd0cf245c` / `247e356979fe36f5` / `10d0751cf33a21eb` |

1. All six are settled at one operating point: swing 4.6272 to 4.6350 V against the 4.6321 V of the deterministic deck and motional RMS current 2.7357 to 2.7403 mA against 2.7386, adjacent-window period change −0.609 to +0.514 ppm against the 1 ppm limit. The plant moves the period little: the filtered period RMS is 0.104 to 0.105 ps with it, 0.062 ps without, where a white period jitter alone would read −120 dBc/Hz at 6.6 ps. The plant is near the carrier.
2. The line of section 33 stands at 172,848 Hz in all six records, the beat of each carrier (23,999,566.8 to 23,999,570.0 Hz) with the deck's maximum step, at −104.65 to −104.95 dBc/Hz on the rising edge and −101.23 to −101.49 on the falling, 32 to 36 dB over its neighbourhood where the plant is and 54 dB where it is not.

### The row's estimator

One spectrum of 986.8 Hz ENBW per record. The row's level, the same estimator on the record's own grid with the plant's baseband samples as the clock's frequency noise (`draft_plant.planted_row`), and the closed form at the record's own current. Levels in dBc/Hz at +10 kHz.

| Realization | Carrier (Hz) | The row's estimator | The baseband samples through it | Record − baseband | Nominal | Record − nominal | Over −130 |
|---|---:|---:|---:|---:|---:|---:|---|
| 1 | 23999569.160 | −112.7652 | −128.47 | +15.70 | −120.00 | +7.23 | yes |
| 2 | 23999567.705 | −123.2930 | −130.24 | +6.95 | −120.00 | −3.29 | yes |
| 3 | 23999567.276 | −120.7304 | −127.73 | +7.00 | −120.00 | −0.73 | yes |
| 4 | 23999568.543 | −115.3463 | −120.30 | +4.95 | −120.01 | +4.66 | yes |
| 5 | 23999567.961 | −116.4768 | −116.60 | +0.12 | −119.99 | +3.51 | yes |

1. **The limit rejects the plant five times.** The draft asks that `Sφ = 2e-12 rad²/Hz` be read at −120 dBc/Hz and fail the row's check of −130. Each record's level stands 6.7 to 17.2 dB over the limit (`limit_rejects`: `noise.check_phase_noise` on the level; a candidate deck is not an eligible row deck until its sources are calibrated, section 26). Pooled over the five spectra (`noise.phase_ensemble`): −116.28 ± 1.35 dBc/Hz, 3.7 dB over the plant; record by record +2.28 ± 1.89 dB over it.
2. **Five spectra do not resolve the bin.** One bin of one segment has two degrees of freedom; the mean of five has a 95 % range of 0.33 to 2.05 of the level, −4.9 to +3.1 dB. The pooled level stands 3.7 dB over the plant, 2.2 dB over where the ideal clocks of sections 8 and 13 read it, +1.5 dB. On ideal clocks that carry the plant's own sequence through the row's estimator (the test of this section), eight windows read −118.34 dBc/Hz, 1.7 dB over the closed form, within the scatter of eight. The draft's twenty spectra at the row's step are what the bin needs.
3. **The baseband samples are not the record's window.** Through the same estimator on the same grid, the plant's baseband samples read −128.47, −130.24, −127.73, −120.30 and −116.60: 0.1 to 15.7 dB under the record, in three records 7 dB and in one 16 dB, where the record itself scatters about the plant. The last section shows what the record follows instead.

### The first segment, the four offsets

The edge spectrum of the first 10,000 cycles (3.6 kHz ENBW): the mean of the two edges, the rising edge alone and half their distance; for the five records their pooled level and, for the first two, the record less the closed form, the mean of the per-record differences with the standard error of its mean. Levels in dBc/Hz at +10 / 30 / 100 / 1000 kHz.

| Unit | Nominal | Mean of the two edges | Rising edge | Half their distance |
|---|---|---|---|---|
| `phase_plant_m120_r01` | −120.00 / −129.54 / −140.00 / −160.00 | −119.00 / −130.80 / −140.23 / −164.48 | −122.16 / −127.92 / −146.13 / −159.24 | −131.22 / −141.24 / −147.92 / −168.59 |
| `phase_plant_m120_r02` | −120.00 / −129.55 / −140.00 / −160.00 | −123.02 / −127.10 / −139.69 / −165.76 | −120.90 / −130.48 / −138.74 / −164.03 | −128.54 / −144.13 / −150.71 / −165.02 |
| `phase_plant_m120_r03` | −120.00 / −129.54 / −140.00 / −160.00 | −121.93 / −127.26 / −138.28 / −158.40 | −132.25 / −127.97 / −137.45 / −158.34 | −130.70 / −137.37 / −149.14 / −168.42 |
| `phase_plant_m120_r04` | −120.01 / −129.55 / −140.01 / −160.01 | −119.40 / −130.47 / −140.89 / −160.60 | −117.25 / −128.29 / −138.33 / −157.11 | −134.81 / −139.57 / −150.38 / −167.82 |
| `phase_plant_m120_r05` | −119.99 / −129.53 / −139.99 / −159.99 | −117.33 / −130.16 / −137.81 / −159.87 | −113.02 / −131.18 / −140.05 / −164.28 | −128.43 / −141.70 / −147.39 / −167.93 |
| pooled, the five | | −119.67 ± 1.03 / −128.85 ± 0.81 / −139.22 ± 0.58 / −161.00 ± 1.41 | −117.77 ± 3.21 / −128.96 ± 0.69 / −139.33 ± 1.55 / −159.69 ± 1.49 | −130.20 ± 1.16 / −140.22 ± 1.13 / −148.91 ± 0.65 / −167.34 ± 0.65 |
| pooled less nominal | | −0.14 ± 1.03 / +0.38 ± 0.82 / +0.62 ± 0.58 / −1.82 ± 1.41 | −1.12 ± 3.21 / +0.37 ± 0.69 / −0.14 ± 1.56 / −0.60 ± 1.49 | |
| `phase_plant_det` | | −137.70 / −154.87 / −171.81 / −183.22 | −134.49 / −154.82 / −182.61 / −187.42 | −157.01 / −170.24 / −171.39 / −183.30 |

1. **Five single bins at +10 kHz read the plant to −0.14 ± 1.03 dB**, and at +30 and +100 kHz to +0.38 ± 0.82 and +0.62 ± 0.58 dB; at +1 MHz −1.82 ± 1.41. Each record's bin is two degrees of freedom, and their scatter about the plant (1.0 dB of standard error from five) is what five such bins have.
2. **A tenth of the plant reaches the clock as pulse width**, as in section 33: half the distance of the edges reads −130.20 ± 1.16 dBc/Hz at +10 kHz, 10.2 dB under the plant, and 7.3 to 10.7 dB under it at the other offsets. The row's quantity, the mean of the two edges, is not moved by it.
3. Section 33's −3.51 ± 2.27 dB in realization 8 of the −120 plant was the baseband samples' realization in one segment, not a property of the level or of the window: the same comparison over five records at the row's length scatters about zero with the standard error it has.

### The bands, twenty segments

The power mean over the five records of every sequence, with the standard error of the mean from their scatter; the closed form of the plant over each band at the records' current; and the mean of the two edges less it, the mean of the per-record differences with the standard error of its mean. Levels in dBc/Hz.

| Band | Rising edge | Falling edge | Mean of the two edges | Half their distance | Nominal plant | Mean − nominal | Per record |
|---|---:|---:|---:|---:|---:|---:|---|
| 7 to 20 kHz | −120.83 ± 0.63 | −121.76 ± 0.78 | −121.60 ± 0.73 | −132.68 ± 0.85 | −121.18 | **−0.66 ± 0.72** | −0.91, −2.97, −0.24, −0.72, +1.55 |
| 20 to 60 kHz | −129.19 ± 0.47 | −130.08 ± 0.40 | −129.90 ± 0.43 | −141.59 ± 0.16 | −130.70 | **+0.71 ± 0.43** | +0.90, +0.59, +2.05, +0.68, −0.67 |
| 60 to 200 kHz | −120.38 ± 0.01 | −117.02 ± 0.01 | −121.27 ± 0.08 | −121.53 ± 0.08 | −140.74 | +19.47 ± 0.08 | +19.61, +19.49, +19.63, +19.21, +19.40 |
| 200 to 600 kHz | −140.67 ± 0.04 | −137.20 ± 0.01 | −146.64 ± 0.08 | −139.34 ± 0.02 | −150.79 | +4.15 ± 0.08 | +4.06, +4.05, +4.02, +4.44, +4.17 |
| 600 kHz to 1.8 MHz | −157.12 ± 0.07 | −156.35 ± 0.12 | −157.66 ± 0.10 | −163.84 ± 0.13 | −160.33 | +2.67 ± 0.10 | +2.80, +2.82, +2.59, +2.83, +2.32 |

The candidate without a source, four segments: the rising edge −136.86, −158.12, −120.48, −141.48 and −161.88; the falling edge −136.27, −157.43, −117.05, −137.50 and −159.28; the mean of the two −136.59, −158.15, −121.27, −149.78 and −161.50; half their distance −157.88, −168.41, −121.63, −139.43 and −166.84 dBc/Hz over the five bands.

1. **In the row's band the flow reads the draft's plant to −0.66 ± 0.72 dB** from 7 to 20 kHz and +0.71 ± 0.43 dB from 20 to 60 kHz: within the ±1.5 dB of section 13, over 20 segments that hold 73 and 220 independent bins. A segment of the first band has a standard error of 2.27 dB, and the five records' values (−2.97 to +1.55 dB) scatter about their mean with 1.6 dB of standard deviation, as five such values do.
2. **The candidate without a source is 15 dB under the plant where the row reads.** In the band of 7 to 20 kHz it reads −136.59 dBc/Hz; added to the plant's −121.18 in power it gives +0.12 dB, and the records read −0.66 ± 0.72. From 20 to 60 kHz it gives +0.01 dB. Nothing of the deck stands over the plant there, and the plant stands over the deck's own reading by 15 dB and more.
3. **Beyond, the records read the plant and the deck's own content together.** In the band of the line the deck reads −121.27 and the plant −140.74: together +19.52 dB over the plant, and the records read +19.47 ± 0.08. From 200 to 600 kHz together +3.54 and read +4.15 ± 0.08; from 600 kHz to 1.8 MHz together +2.47 and read +2.67 ± 0.10. The two add in power to within 0.6 dB.
4. **The mean of the two edges reads the plant and each edge alone reads it too**: in the two lowest bands the rising edge stands +0.35 and +1.51 dB over it and the falling edge −0.58 and +0.62 dB from it, and their half-distance 10.9 and 11.5 dB under it. The pulse width carries a tenth of the plant and the phase all of it.

### The plant's window is in its sidebands about the carrier

At every third bin of each record, 21 bins from 5.2 to 39.5 kHz, the squared cosine of the angle between the record's coefficient (the mean of the two edges, detrended and windowed as the estimator does) and each of two coefficients of the plant's own sequence over the same span: the baseband samples integrated as frequency noise (the prediction of sections 32 and 33), and the shift the quadrature half of its sidebands about the carrier gives (`draft_plant.frequency_shift`: the sidebands at `carrier ± offset`, their quadrature half as the frequency noise of the closed form, integrated). Two collinear coefficients give a cosine of one; two independent coefficients of two degrees of freedom give one that is uniform from zero to one, above 0.8 in 29.5 % of the bins.

| Unit | Baseband samples, above 0.8 | Sidebands about the carrier, above 0.8 | Phase of their ratio where collinear (degrees) |
|---|---:|---:|---|
| `phase_plant_m120_r01` | 4 of 21 | 12 of 21 | −25.4 to +17.9 |
| `phase_plant_m120_r02` | 4 of 21 | 13 of 21 | −20.1 to +26.1 |
| `phase_plant_m120_r03` | 9 of 21 | 16 of 21 | −21.0 to +24.2 |
| `phase_plant_m120_r04` | 4 of 21 | 15 of 21 | −178.9 to +22.8 |
| `phase_plant_m120_r05` | 6 of 21 | 11 of 21 | −26.0 to +23.8 |
| pooled | 27 of 105 (26 %) | 67 of 105 (64 %) | |

1. **The record follows the sidebands, not the baseband samples.** Collinear with the baseband samples in 26 % of 105 bins, where chance gives 29.5 %; with the quadrature half of the sidebands in 64 %, with the phase of the ratio within 27° of zero in all but one of the 67 bins (one in realization 4 stands at −179°, the opposite sign). Where the plant's passband coefficient is small the deck's own reading is what the bin holds.
2. **What it means for the closed form.** The plant is one white sequence of PSD `S`. Its content at baseband and its content about the carrier are different parts of it, of the same level and uncorrelated; the clock's frequency follows the second. The closed form `L(f) = S / (16 π² f² L_m² I²)` is the level of either, and so of a planted record: a record is predicted in level by the closed form, and in no bin by its baseband samples. Sections 32 and 33 compared their records with those samples one bin at a time, at ±2.27 dB and more: they measured the level of the plant to the scatter of two realizations, and their readings stand.
3. **What it leaves alone.** The device sources of the row's decks are injected at the nodes of the switching devices and reach the clock's phase through them, and the crystal's own source, the one other source in the motional branch, is at −200.8 dBc/Hz. The distinction is the plant's.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `draft-400-a` | `klt-sim-94788cf449f2` | `simlong` | m6i.4xlarge | 3 | 22:05:51 | 2103 |
| `draft-400-b` | `klt-sim-a66592ced94d` | `simlong` | m6i.4xlarge | 3 | 22:07:03 | 2110 |

1. Two pools of three: at 22:00 UTC the fleet's budget read 64 vCPU in use and 64 reserved of 224. `draft-400-a` was refused twice for capacity (`batch_no_capacity`: 64 vCPU running and 192 in flight against 224, then 80 and 192) and launched at its third attempt under `--wait-for-capacity 600`; `draft-400-b` at its first. All six units `pass`.
2. **What a phase record costs with the plant alone.** 2009 to 2097 s a unit on an m6i.4xlarge, and 1906 s with no source: the step's own cost at `trtol` 1/16, 26.4 to 27.1 M accepted and 2.8 to 3.1 M rejected steps over 1.85 ms. The eight every-source `T/400` phase records of section 28 took 5770 to 6224 s: the 48 held sources cost 3760 to 4130 s, 78 to 86 s a source. A deck with the output chain's ten instances, the two resistors and the crystal, some 22 sources, would take about 2000 + 22 × 80 = 3800 s at `T/400` and, with the 1.9 of `series_t800_det` over `series_t400_det` (section 26) on both terms, about 7300 s at `T/800`: under the fleet's 7000 s unit bound at the first step and over it at the second.
3. The plant's sequence was checked against the engine on this host before the readings were trusted: the `Bplant` card of realization 1 alone in ngspice-47, exported over the whole record, matched `noise.held_sample` at all 297,608 exported points.

### What this makes of the flow

1. **The draft's planted control is shown on the candidate at the row's length**, in the band the row reads and at the three offsets below the line, to the ±1.5 dB of section 13, and the limit rejects it in every record. Sections 32 and 33 had it in one segment of each of four jitter records; this is 20 segments in five windows of the row's length.
2. **The row's own bin is not resolved by five spectra**, and will not be by fewer than the draft's twenty: the bin's two degrees of freedom put ±1.4 dB on five and ±0.7 dB on twenty. At `T/400` the deck's own reading stands 15 dB under the plant in the band and 25 dB under it in the row's bin; at `T/800`, where the row's records are to be made, it stands lower still (section 35).
3. **A planted record is compared from here with the closed form alone.** `plant_noise.planted_reading` and `draft_plant.planted_row` give the plant's level in a second realization, to be used for a level and not for a window.

### What remains

This list replaces that of section 38.

1. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (item 2 of the records above); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
2. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources.
3. The draft's plant in the row's own bin at twenty spectra and at `T/800`: a phase record of the plant alone should cost about 1.6 times this section's at that step (888 s against 556 s for the source-free jitter record of section 35), 3300 s, within the unit bound.
4. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows stay `incomplete`.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/draft_plant.py" compose draft-400-a draft-400-b
klt sim "$record/_build/fleet/draft/draft-400-a/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-94788cf449f2
klt sim "$record/_build/fleet/draft/draft-400-b/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-a66592ced94d
python3 "$record/draft_plant.py" read draft-400-a klt-sim-94788cf449f2   # attaches a finished job; nothing is launched
python3 "$record/draft_plant.py" read draft-400-b klt-sim-a66592ced94d
python3 "$record/draft_plant.py" edges 3 > "$record/draft-plant-edges-20261224.csv"
python3 "$record/draft_plant.py" sidebands 3 > "$record/draft-plant-sidebands-20261224.csv"
python3 "$record/draft_plant.py" summary
cd sim/tests && python3 -m unittest test_noise.DraftPlant
```

## 40. The draft's plant in the row's own bin at `T/800`: six spectra read it at −120.01 ± 1.17 dBc/Hz, and the row's band to within a decibel of its closed form — 2026-12-25

**In the row's own bin, at the step of the row's records, six spectra of the draft's `Sφ = 2e-12 rad²/Hz` plant read −120.01 ± 1.17 dBc/Hz.** Section 39 read the plant at −116.28 ± 1.35 dBc/Hz in five spectra at `T/400`, 3.7 dB over its closed form, and said that the bin is not resolved by fewer than the draft's twenty spectra at the row's step. Here the plant is alone in the candidate at `T/800` (`trtol` 1/16, the dense streams, 800 exported samples per period), over the length of a phase record, in six realizations: five on the fleet and one on this host. Each record is one spectrum of 986.8 Hz ENBW through the row's estimator, on the last 41,880 CLK_OUT periods before EN falls. Pooled (`noise.phase_ensemble`): **−120.01 ± 1.17 dBc/Hz**, 0.01 dB from the closed form at the records' own motional current. Record by record the six stand −9.14 to +2.84 dB from it, −1.83 ± 2.05 dB in the mean: a bin of two degrees of freedom puts −2.5 dB on the mean in dB of any number of them, and six pooled lie from 0.37 to 1.94 of a level in 95 % of the cases, −4.4 to +2.9 dB. **The row's limit rejects the plant in every record:** the six levels, −129.14 to −117.16 dBc/Hz, stand 0.9 to 12.8 dB over −130, and one spectrum stands 0.9 dB over it. Six spectra leave the estimator `qualified` false against the draft's twenty; the row's check on the pooled level is `incomplete` and not `fail` until fourteen more are read.

**In the row's band, at `T/800`, the flow reads the plant to +0.94 ± 0.61 dB of its closed form, and in no band further out by more than 1.22 ± 0.36 dB.** The mean of the two edges of CLK_OUT, which the row reads, stands +0.94 ± 0.61 dB from the closed form from 7 to 20 kHz over 24 segments, +0.34 ± 0.33 dB from 20 to 60 kHz, +1.22 ± 0.36 dB in the band of the line (60 to 200 kHz), +0.10 ± 0.12 dB from 200 to 600 kHz and +0.27 ± 0.09 dB from 600 kHz to 1.8 MHz: within the ±1.5 dB of section 13 in all five, where at `T/400` the same comparison read −0.66 ± 0.72 and +0.71 ± 0.43 dB in the two lowest bands and +19.47 dB in the band of the line. In the six single bins of the records' first segment the mean of the two edges reads +0.93 ± 0.94 dB at +10 kHz, +0.84 ± 1.45 at +30 kHz, +0.46 ± 0.75 at +100 kHz and +2.32 ± 0.92 at +1 MHz, 2.5 standard errors over the plant and over it in five of the six records where the band from 600 kHz to 1.8 MHz reads +0.27 ± 0.09 dB: six records do not take the six bins' scatter from the deck's own content at that offset.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800`, `trtol` 1/16, the dense streams and 800 exported samples per period, over the length of a phase record: section 39's deck with its step halved, the hold of the plant's and the crystal's sources halved with it (0.3125 ns) and the export doubled, which is the setting of section 29's `split-800` and of the phase records the row is to be made of. The readings are in [draft-plant-800-20261225.csv](draft-plant-800-20261225.csv) and the bands in [draft-plant-800-edges-20261225.csv](draft-plant-800-edges-20261225.csv); `draft_plant.py fine summary` prints everything below.

### The control

Twenty realizations of the −120 plant, `phase_plant800_m120_r01` to `r20`, at shifts of 1 to 20 times `REALIZATION_STRIDE` on the plant's stream: the first five are section 39's sequences at half the hold. Four pools of five on the fleet's `simlong` profile, `draft-800-a` to `draft-800-d`. Six ran: the five of `draft-800-c` (realizations 11 to 15) on the fleet, and realization 1 on this host through `klt sim`'s local backend (`fine probe`: one deck, one operating point). Each is read by the row's estimator (`noise.phase_row`, which discards 0.18 ms and reads one segment of 1.51 ms, 986.8 Hz ENBW, one bin at +10 kHz) and by the edge spectrum of its first segment (`edge_steps.near_carrier`, 10,000 cycles, 3.6 kHz ENBW) and of its four segments (`fine edges`, `plant_noise.edge_row`), and is compared with the closed form at its own motional current (`plant_noise.nominal_level`; `nominal_band` for a band). The plant's baseband samples are not read: section 39 found them to be the plant's level in another realization and not the record's window.

### The records

| Unit | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw / filtered RMS (ps) | Steps accepted / rejected | Deck / `jit.txt` / `ss.txt` (first 16) |
|---|---:|---|---:|---:|---:|---|---|---|
| `phase_plant800_m120_r01` | 5296 | yes | −0.230 | 4.631339 | 2.738130 | 0.0969 / 0.0917 | 43,578,781 / 2,921,480 | `91f27e12ebbdb734` / `e7b99bc537df9e8c` / `8b3020be07e37809` |
| `phase_plant800_m120_r11` | 3248 | yes | −0.095 | 4.632443 | 2.738787 | 0.0994 / 0.0939 | 43,276,671 / 2,780,575 | `0684ee6739968ec4` / `e79cc3b16f7317ca` / `3b668cc5bf5e62fb` |
| `phase_plant800_m120_r12` | 3212 | yes | −0.241 | 4.629208 | 2.736860 | 0.0983 / 0.0917 | 42,961,595 / 2,636,766 | `b2b952618abb07b1` / `c51a2bdeb34aaf08` / `aeb5c563ba6aa5b0` |
| `phase_plant800_m120_r13` | 3258 | yes | −0.531 | 4.627667 | 2.735944 | 0.0979 / 0.0927 | 43,416,051 / 2,823,833 | `fc25b9e2dbcbda9d` / `006cb2b7821c3371` / `833962e817f664c5` |
| `phase_plant800_m120_r14` | 3210 | yes | +0.014 | 4.628925 | 2.736691 | 0.0991 / 0.0937 | 43,319,721 / 2,783,763 | `9c60cfc9e7c28f70` / `9366a7e893496a8f` / `9d6e95d266b5867f` |
| `phase_plant800_m120_r15` | 3172 | yes | +0.094 | 4.624177 | 2.733862 | 0.0975 / 0.0905 | 42,494,567 / 2,496,855 | `f846f96e5df6a4af` / `8f7b8cab7b3935ad` / `d22c03e6c6c51e05` |

1. All six are settled at one operating point: swing 4.6242 to 4.6324 V against the 4.6321 V of the deterministic deck and motional RMS current 2.7339 to 2.7388 mA against 2.7386, adjacent-window period change −0.531 to +0.094 ppm against the 1 ppm limit. The plant moves the period little: the filtered period RMS is 0.091 to 0.094 ps with it, where a white period jitter alone would read −120 dBc/Hz at 6.6 ps; the raw RMS is 0.097 to 0.099 ps against 0.187 at `T/400`, the halved export spacing of section 23.
2. The carriers stand at 23,999,914.668 to 23,999,915.643 Hz, 3.5 ppm under the nominal 24 MHz, where section 39's at `T/400` stood 18.0 ppm under: the deck's numerical frequency moves 347 Hz toward the nominal at the finer step.
3. The line of section 33 stands at the beat of each carrier with the deck's maximum step, to within a bin of the 1464.9 Hz search: the six beats are 67,100 to 68,582 Hz. On the falling edge the line's bin is 67,383 Hz in five records and 68,847 Hz in realization 11, at −117.71 to −118.35 dBc/Hz. On the rising edge it is 67,383 Hz in four records and 68,847 Hz in realization 11, at −120.65 to −122.28 dBc/Hz (11.4 to 14.5 dB over its neighbourhood); in realization 15 the rising edge's strongest bin of the search is another, 24,902 Hz at −123.15 dBc/Hz, 3.7 dB over its own. The levels are the step's of sections 35 to 38.

### The row's estimator

One spectrum of 986.8 Hz ENBW per record: the row's level and the closed form at the record's own current. Levels in dBc/Hz at +10 kHz.

| Realization | Carrier (Hz) | The row's estimator | Nominal | Record − nominal | Over −130 |
|---|---:|---:|---:|---:|---|
| 1 | 23999915.643 | −117.1576 | −120.00 | +2.84 | yes |
| 11 | 23999914.668 | −129.1368 | −120.00 | −9.14 | yes |
| 12 | 23999915.369 | −118.5467 | −119.99 | +1.45 | yes |
| 13 | 23999915.633 | −117.9238 | −119.99 | +2.07 | yes |
| 14 | 23999915.472 | −121.4587 | −119.99 | −1.46 | yes |
| 15 | 23999915.202 | −126.7312 | −119.98 | −6.75 | yes |

1. **Six spectra read the plant at −120.01 ± 1.17 dBc/Hz.** Pooled over the six (`noise.phase_ensemble`): 0.01 dB under the closed form. The standard error is the scatter of the six record values as a standard error of their mean, 1.17 dB, where two degrees of freedom alone give 1.77 dB for six and 0.97 dB for twenty; six pooled lie from 0.37 to 1.94 of a level in 95 % of the cases, −4.4 to +2.9 dB. The plant is read in the row's own bin to within a decibel, and the draft's twenty are what read it to ±0.7 dB (section 39; ±0.6 dB at the scatter of these six).
2. **The limit rejects the plant in every record.** Each record's level stands over −130 dBc/Hz (`limit_rejects`: `noise.check_phase_noise` on the level; a candidate deck is not an eligible row deck until its sources are calibrated, section 26). By 12.8, 11.5, 12.1, 8.5 and 3.3 dB in five, and by 0.9 dB in realization 11: one spectrum of two degrees of freedom reads the draft's plant within a decibel of the row's limit, which is why the draft asks for twenty and why the row's level is their pooled power and no single one of them.
3. **The estimator is not qualified on six.** `qualified` is false with fewer than `MIN_SPECTRA` spectra and the row's check on the pooled level is `incomplete` (§2 of the flow): the draft's planted control is shown at the row's step in six spectra, and its rejection by a qualified row check waits for the other fourteen.

### The first segment, the four offsets

The edge spectrum of the first 10,000 cycles (3.6 kHz ENBW): the mean of the two edges, the rising edge alone and half their distance; for the six records their pooled level and the mean of the per-record differences from the closed form with the standard error of its mean. Levels in dBc/Hz at +10 / 30 / 100 / 1000 kHz.

| Unit | Nominal | Mean of the two edges | Rising edge | Half their distance |
|---|---|---|---|---|
| `phase_plant800_m120_r01` | −120.00 / −129.54 / −140.00 / −160.00 | −116.74 / −126.25 / −141.66 / −156.37 | −113.61 / −133.33 / −141.68 / −158.14 | −136.59 / −139.24 / −146.08 / −165.06 |
| `phase_plant800_m120_r11` | −120.00 / −129.54 / −140.00 / −160.00 | −119.75 / −126.80 / −137.28 / −156.88 | −119.90 / −122.30 / −141.26 / −169.15 | −134.13 / −140.35 / −148.93 / −170.28 |
| `phase_plant800_m120_r12` | −119.99 / −129.54 / −139.99 / −159.99 | −122.41 / −126.80 / −139.52 / −155.74 | −121.60 / −123.85 / −139.33 / −155.37 | −133.69 / −138.94 / −146.45 / −169.09 |
| `phase_plant800_m120_r13` | −119.99 / −129.53 / −139.99 / −159.99 | −116.28 / −129.04 / −138.03 / −157.56 | −115.30 / −125.72 / −136.76 / −156.68 | −130.77 / −142.42 / −151.74 / −170.70 |
| `phase_plant800_m120_r14` | −119.99 / −129.54 / −139.99 / −159.99 | −120.29 / −135.66 / −141.71 / −162.05 | −119.81 / −137.00 / −141.60 / −155.60 | −136.42 / −140.69 / −153.10 / −165.71 |
| `phase_plant800_m120_r15` | −119.98 / −129.53 / −139.98 / −159.98 | −118.88 / −127.63 / −138.99 / −157.45 | −113.42 / −128.25 / −141.86 / −158.71 | −129.21 / −142.77 / −147.85 / −167.70 |
| pooled, the six | | −118.57 ± 0.94 / −127.87 ± 1.45 / −139.22 ± 0.75 / −157.29 ± 0.92 | −116.13 ± 1.46 / −126.06 ± 2.33 / −139.97 ± 0.82 / −157.44 ± 2.11 | −132.60 ± 1.22 / −140.50 ± 0.65 / −148.33 ± 1.16 / −167.56 ± 0.96 |
| pooled less nominal | | +0.93 ± 0.94 / +0.84 ± 1.45 / +0.46 ± 0.75 / +2.32 ± 0.92 | +2.72 ± 1.46 / +1.13 ± 2.33 / −0.42 ± 0.82 / +1.05 ± 2.11 | |

1. **Six single bins at +10 kHz read the plant to +0.93 ± 0.94 dB**, and at +30 and +100 kHz to +0.84 ± 1.45 and +0.46 ± 0.75 dB, within the tolerance of section 13. Each record's bin is two degrees of freedom, as the row's own bin is: the two tables scatter alike about the plant at the three offsets below the line. At +1 MHz the six stand +2.32 ± 0.92 dB over the plant, five of them over it (by 2.4 to 4.3 dB) and one 2.1 dB under, where the mean over 600 kHz to 1.8 MHz is +0.27 ± 0.09: a third of a decibel of the band's mean power in one of its 2.4 kHz bins, or six bins' scatter; the source-free deck's own reading is committed to 200 kHz (section 35) and does not decide it.
2. **A tenth of the plant reaches the clock as pulse width, as at `T/400`:** half the distance of the edges reads −132.60 ± 1.22 dBc/Hz at +10 kHz, 12.6 dB under the plant, and 7.6 to 11.0 dB under it at the other offsets. The row's quantity, the mean of the two edges, is not moved by it.

### The bands, twenty-four segments

The power mean over the six records of every sequence, with the standard error of the mean from their scatter; the closed form of the plant over each band at the records' current; and the mean of the two edges less it, the mean of the per-record differences with the standard error of its mean. Levels in dBc/Hz.

| Band | Rising edge | Falling edge | Mean of the two edges | Half their distance | Nominal plant | Mean − nominal | Per record |
|---|---:|---:|---:|---:|---:|---:|---|
| 7 to 20 kHz | −119.25 ± 0.75 | −120.44 ± 0.46 | −120.01 ± 0.62 | −133.23 ± 0.74 | −121.18 | **+0.94 ± 0.61** | +1.60, −0.45, −0.91, +3.26, +0.81, +1.34 |
| 20 to 60 kHz | −129.39 ± 0.35 | −130.53 ± 0.27 | −130.29 ± 0.33 | −140.91 ± 0.46 | −130.70 | **+0.34 ± 0.33** | +1.25, +0.50, −0.02, +0.47, −1.07, +0.93 |
| 60 to 200 kHz | −135.28 ± 0.25 | −132.66 ± 0.19 | −139.44 ± 0.36 | −135.15 ± 0.06 | −140.74 | +1.22 ± 0.36 | −0.36, +1.56, +1.06, +1.96, +1.03, +2.07 |
| 200 to 600 kHz | −149.63 ± 0.12 | −150.77 ± 0.15 | −150.68 ± 0.12 | −159.68 ± 0.23 | −150.79 | +0.10 ± 0.12 | −0.35, +0.03, +0.32, −0.13, +0.40, +0.31 |
| 600 kHz to 1.8 MHz | −159.13 ± 0.08 | −159.88 ± 0.10 | −160.05 ± 0.09 | −168.68 ± 0.07 | −160.33 | +0.27 ± 0.09 | −0.04, +0.59, +0.33, +0.21, +0.13, +0.41 |

1. **In the row's band the flow reads the draft's plant to +0.94 ± 0.61 dB** from 7 to 20 kHz and +0.34 ± 0.33 dB from 20 to 60 kHz: within the ±1.5 dB of section 13, over 24 segments that hold 22 and 66 independent bins. The six records' values (−0.91 to +3.26 dB) scatter about their mean with 1.5 dB of standard deviation, as six such values do; realization 13 stands 3.26 dB over the plant on four segments and reads its row's bin 2.07 dB over it.
2. **The candidate without a source is out of the plant's way at this step.** The source-free `T/800` deck reads −163.55, −156.24 and −153.61 dBc/Hz in the band over the row's length (section 37, the reference's first three windows; −156.21 ± 2.97 in power), 35 dB under the plant and 20 dB under the −136.59 the deck reads at `T/400` (section 39): added to the plant in power it gives +0.00 dB, and the records read +0.94 ± 0.61.
3. **In the band of the line the records read the plant and the line together.** The line stands at 67 to 69 kHz at −121 to −122 dBc/Hz on the rising edge and −118 on the falling; as the mean of the two edges the part of the band's mean that is not the plant is −145.3 dBc/Hz, a third of the plant's own power there, and the band reads +1.22 ± 0.36 dB over it. At `T/400` the line stood at 172.8 kHz at −104.9 dBc/Hz and the band read +19.47 ± 0.08 dB over the plant.
4. **The mean of the two edges reads the plant and each edge alone reads it too**: in the two lowest bands the rising edge stands +1.93 and +1.31 dB over it and the falling edge +0.74 and +0.17 dB, and their half-distance 12.0 and 10.2 dB under it. The pulse width carries a tenth of the plant and the phase all of it.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `draft-800-c` | `klt-sim-e4fa8f557d2d` | `simlong` | m6i.4xlarge | 5 | 19:03:58 | 3278 |
| `fine probe phase_plant800_m120_r01` | — | local (`klt sim --backend local`) | `loom-crew-6` | 1 | 18:47:36 | 5296 |

1. `draft-800-c` was admitted at its first submission, after two refusals under `--wait-for-capacity 600`: `batch_no_capacity` (352 vCPU in flight against the 224 vCPU budget) and then `batch_concurrency_cap` (54 instances in flight from 54 reservations against the cap of 50). Its five units took 3172 to 3258 s each on the m6i.4xlarge (8 physical cores, Xeon Platinum 8375C), 1.5 to 1.6 times section 39's 2009 to 2097 s at `T/400`, where a `T/800` window of the source-free deck is 1.59 times a `T/400` one (section 35). All five `pass`; the worker's engine is ngspice-47, its PDK revision matched the pin (`open_pdks f6eeac7d`), and the five decks compose to the digests the fleet ran.
2. **The other three pools were refused the fleet's capacity at every one of their eight asks** (18:37 to 20:04 UTC), `batch_no_capacity` at all but two, which met the instance cap: `draft-800-a` as `klt-sim-f682cac893af`, `klt-sim-5bc35091f562`, `klt-sim-49e733137121`, `klt-sim-03ddd9e6ce98`, `klt-sim-587f7d96790b`, `klt-sim-165fc1a6c8c7`, `klt-sim-f543f02e6ae9` and `klt-sim-2b8972a948e3`; `draft-800-b` as `klt-sim-8df2514163bb`, `klt-sim-2e46c5673ca5`, `klt-sim-243269845a1e`, `klt-sim-32b940f1c133`, `klt-sim-4b6cc8f7e036`, `klt-sim-0abac1a512f0`, `klt-sim-3392293b7091` and `klt-sim-c8e630acd67e`; `draft-800-d` as `klt-sim-48f0efda1021`, `klt-sim-94868abc61ec`, `klt-sim-572e18088985`, `klt-sim-cfcb7ac75f30`, `klt-sim-bdd595094966`, `klt-sim-ef735e29a43a`, `klt-sim-8f4c4b335fcd` and `klt-sim-dd4b26f23918`. Each was refused after 3 to 6 launch attempts over its 600 s with 224 to 1376 vCPU in flight against the 224 vCPU budget and 0 to 128 vCPU running. `klt sim --list-jobs` read 0 vCPU in use and 2528 vCPU reserved by 79 launch reservations at 18:31 UTC, the oldest 16 h 24 min old, and 1440 by 45 at 19:03 (2am#9936, 2am#10172); `draft-800-c` went in during the one interval in which the in-flight figure fell under 192 vCPU. Nothing of this record is in flight or queued.
3. Realization 1 ran on this host as one operating point through the harness's own path, as sections 35 to 37 ran theirs: 5296 s for the record under a load of 30 to 60 on 16 cores, against 3172 to 3258 s for one of the fleet's. Its deck composes to the digest of `draft-800-a`'s first unit, which the fleet has not run; a seeded deck is deterministic (section 20), so that unit's export is this record's, to be checked when the pool runs.

### What this makes of the flow

1. **The draft's planted control is read at the row's step, in the row's own bin and in the row's band.** Six spectra of 986.8 Hz ENBW read the `Sφ = 2e-12 rad²/Hz` plant at −120.01 ± 1.17 dBc/Hz at +10 kHz, the mean of the two edges at +0.94 ± 0.61 dB from the closed form over 24 segments in the band the row reads, and the limit rejects the plant in every record. Section 39 had it at `T/400` in five spectra and 20 segments; this is the step at which the row's records are to be made, on a deck whose own content stands 35 dB under the plant there.
2. **The bin is scattered, the band is not.** The six spectra stand −9.14 to +2.84 dB from the plant and one of them 0.9 dB over the row's limit, while the same records over the same length read the plant to a decibel in every band. The row's level is the pooled power of twenty spectra (the draft's count, ±0.7 dB), and a single spectrum, or six, is not a reading of it: fourteen more are to be made before the row's check on the pooled level is `fail`.
3. **What a record costs at the row's step.** A phase record with the plant alone takes 3172 to 3258 s at `T/800` on an m6i.4xlarge, inside the fleet's 7000 s unit bound. With the 48 sources at 78 to 86 s a source (section 39) the every-source record is about 7300 s and over it, as section 39 priced it from the `T/400` records: the row's own records are still refused by the ceiling.

### What remains

This list replaces that of section 39.

1. The other fourteen spectra of this control at `T/800`: realizations 2 to 10 and 16 to 20 (`draft-800-a`, `draft-800-b` and `draft-800-d`), refused the fleet's capacity at eight asks each. Resubmit the three requests as they stand (`fine compose`; the Reproduce block), read each with `fine read` and append its rows to the table: the bin is read to ±1.2 dB on six and to ±0.7 dB on twenty (±1.0 dB from two degrees of freedom alone), and the row's check on the pooled level turns `fail` at twenty. When `draft-800-a` runs, its first unit's export is to be held to realization 1's digest `e7b99bc537df9e8c` (section 20).
2. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (section 39); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
3. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources.
4. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows stay `incomplete`.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/draft_plant.py" fine compose   # the four pools; each request dry-runs valid
klt sim "$record/_build/fleet/draft/draft-800-c/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-e4fa8f557d2d
python3 "$record/draft_plant.py" fine read draft-800-c klt-sim-e4fa8f557d2d --workers 3 > "$record/_build/logs/fleet.csv"   # attaches a finished job; nothing is launched
python3 "$record/draft_plant.py" fine probe phase_plant800_m120_r01 > "$record/_build/logs/probe.csv"   # 5296 s on this host, one deck
{ head -1 "$record/_build/logs/fleet.csv"; tail -n +2 "$record/_build/logs/probe.csv"; tail -n +2 "$record/_build/logs/fleet.csv"; } > "$record/draft-plant-800-20261225.csv"
python3 "$record/draft_plant.py" fine edges 3 > "$record/draft-plant-800-edges-20261225.csv"
python3 "$record/draft_plant.py" fine summary
cd sim/tests && python3 -m unittest test_noise.DraftPlantFine
```

## 41. The seventh spectrum of the draft's plant at `T/800`: seven read it at −120.40 ± 1.14 dBc/Hz, and the three pools are refused the fleet's capacity again — 2026-12-26

**In the row's own bin, seven spectra of the draft's `Sφ = 2e-12 rad²/Hz` plant read −120.40 ± 1.14 dBc/Hz.** Section 40 read six at −120.01 ± 1.17 dBc/Hz and left the other three pools refused the fleet's capacity. Here realization 2 ran on this host as section 40's realization 1 did, through `klt sim`'s local backend (`fine probe`), while the three pools were refused a second time, at six, five and five asks. The record is one spectrum of 986.8 Hz ENBW through the row's estimator, on the last 41,880 CLK_OUT periods before EN falls, and its row is appended to section 40's table with the seven pooled. Pooled (`noise.phase_ensemble`): **−120.40 ± 1.14 dBc/Hz**, 0.40 dB under the closed form at the records' own motional current. Record by record the seven stand −9.14 to +2.84 dB from it, −2.15 ± 1.76 dB in the mean. **The row's limit rejects the plant in every record:** the seven levels, −129.14 to −117.16 dBc/Hz, stand 0.9 to 12.8 dB over −130. Seven spectra leave the estimator `qualified` false against the draft's twenty; the row's check on the pooled level is `incomplete` and not `fail` until thirteen more are read.

**In the row's band, over 28 segments, the mean of the two edges of CLK_OUT stands +0.98 ± 0.52 dB from the closed form from 7 to 20 kHz** and +0.43 ± 0.30 dB from 20 to 60 kHz, +1.17 ± 0.31 dB in the band of the line (60 to 200 kHz), +0.16 ± 0.12 dB from 200 to 600 kHz and +0.28 ± 0.08 dB from 600 kHz to 1.8 MHz: within the ±1.5 dB of section 13 in all five. Seven records move section 40's band means by +0.04 and +0.09 dB in the two lowest bands.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800`, `trtol` 1/16, the dense streams and 800 exported samples per period, over the length of a phase record: section 40's deck, composed to the digests its table carries (`fine compose`). Section 40's six rows are read from its tables as it recorded them and nothing of that section is changed; the new row is appended to each of the same two tables, [draft-plant-800-20261225.csv](draft-plant-800-20261225.csv) and [draft-plant-800-edges-20261225.csv](draft-plant-800-edges-20261225.csv), and this section pools every record. `draft_plant.py fine summary` prints everything below; `FINE_READ` and `FINE_REST` in that module name the realizations of each section.

### The control

Section 40's twenty realizations of the −120 plant, `phase_plant800_m120_r01` to `r20`. Seven are recorded: realization 1 on the host of section 40 and realization 2 on this one, each as one deck through `klt sim`'s local backend, and the five of `draft-800-c` on the fleet. Each is read as in section 40: by the row's estimator (`noise.phase_row`, which discards 0.18 ms and reads one segment of 1.51 ms, 986.8 Hz ENBW, one bin at +10 kHz), by the edge spectrum of its first segment (`edge_steps.near_carrier`, 10,000 cycles, 3.6 kHz ENBW) and of its four segments (`fine edges`, `plant_noise.edge_row`), and is compared with the closed form at its own motional current (`plant_noise.nominal_level`; `nominal_band` for a band). The plant's baseband samples are not read (section 39).

### The records

| Unit | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw / filtered RMS (ps) | Steps accepted / rejected | Deck / `jit.txt` / `ss.txt` (first 16) |
|---|---:|---|---:|---:|---:|---|---|---|
| `phase_plant800_m120_r02` | 5623 | yes | +0.039 | 4.630687 | 2.737735 | 0.0961 / 0.0903 | 43,462,371 / 2,866,088 | `4dbbd201494e6de3` / `56dca4695c5ff899` / `1cacd7ddbd4edc9e` |

1. All seven are settled at one operating point: swing 4.6242 to 4.6324 V against the 4.6321 V of the deterministic deck and motional RMS current 2.7339 to 2.7388 mA against 2.7386, adjacent-window period change −0.531 to +0.094 ppm against the 1 ppm limit. The plant moves the period little: the filtered period RMS is 0.090 to 0.094 ps with it, where a white period jitter alone would read −120 dBc/Hz at 6.6 ps; the raw RMS is 0.0961 to 0.0994 ps against 0.187 at `T/400`, the halved export spacing of section 23.
2. The carriers stand at 23999914.668 to 23999915.643 Hz, 3.51 to 3.56 ppm under the nominal 24 MHz: realization 2's stands 3.52 ppm under, against section 40's 3.51 to 3.56 (its six at `T/400` stood 18.0 ppm under).
3. The line of section 33 stands at the beat of each carrier with the deck's maximum step, to within a bin of the 1464.9 Hz search: the seven beats are 67,100 to 68,582 Hz. On the falling edge the line's bin is 67,383 Hz in six records and 68,847 Hz in realization 11, at −117.71 to −118.75 dBc/Hz. On the rising edge it is 67,383 Hz in five records and 68,847 Hz in realization 11, at −120.65 to −122.28 dBc/Hz (11.4 to 14.5 dB over its neighbourhood); in realization 15 the rising edge's strongest bin of the search is another, 24,902 Hz at −123.15 dBc/Hz, 3.7 dB over its own. Realization 2's line is at −121.35 dBc/Hz on the rising edge and −118.75 on the falling, the step's of sections 35 to 38.

### The row's estimator

One spectrum of 986.8 Hz ENBW a record: the row's level and the closed form at the record's own current, the seven records pooled. Levels in dBc/Hz at +10 kHz.

| Realization | Carrier (Hz) | The row's estimator | Nominal | Record − nominal | Over −130 |
|---|---:|---:|---:|---:|---|
| 1 | 23999915.643 | −117.1576 | −120.00 | +2.84 | yes |
| 2 | 23999915.448 | −124.0262 | −120.00 | −4.03 | yes |
| 11 | 23999914.668 | −129.1368 | −120.00 | −9.14 | yes |
| 12 | 23999915.369 | −118.5467 | −119.99 | +1.45 | yes |
| 13 | 23999915.633 | −117.9238 | −119.99 | +2.07 | yes |
| 14 | 23999915.472 | −121.4587 | −119.99 | −1.46 | yes |
| 15 | 23999915.202 | −126.7312 | −119.98 | −6.75 | yes |

1. **Seven spectra read the plant at −120.40 ± 1.14 dBc/Hz.** Pooled over the seven: −0.40 dB from the closed form. The standard error is the scatter of the seven record values as a standard error of their mean, 1.14 dB, where two degrees of freedom alone give 1.64 dB for seven and 0.97 dB for twenty; seven pooled lie from 0.40 to 1.87 of a level in 95 % of the cases, −4.0 to +2.7 dB; this pooled power is 0.91 of the closed form's. Section 40's six pool to −120.01 ± 1.17 dBc/Hz recomputed from their own rows; realization 2 at −124.03 moves the pooled level by −0.39 dB, inside the scatter the six already show (−9.14 to +2.84 dB).
2. **The limit rejects the plant in every record.** Each record's level stands over −130 dBc/Hz (`limit_rejects`: `noise.check_phase_noise` on the level; a candidate deck is not an eligible row deck until its sources are calibrated, section 26): by 0.9, 3.3, 6.0, 8.5, 11.5, 12.1 and 12.8 dB, realization 2 by 6.0 dB. One spectrum of two degrees of freedom, realization 11, reads the draft's plant within a decibel of the row's limit, which is why the draft asks for twenty and why the row's level is their pooled power and no single one of them.
3. **The estimator is not qualified on seven.** `qualified` is false with fewer than `MIN_SPECTRA` spectra and the row's check on the pooled level is `incomplete` (§2 of the flow): the draft's planted control is shown at the row's step in seven spectra, and its rejection by a qualified row check waits for the other thirteen.

### The first segment, the four offsets

The edge spectrum of a record's first 10,000 cycles (3.6 kHz ENBW): the mean of the two edges, the rising edge alone and half their distance, for the new record; and for the seven records their pooled level and the mean of the per-record differences from the closed form with the standard error of its mean. Levels in dBc/Hz at +10 / 30 / 100 / 1000 kHz.

| Unit | Nominal | Mean of the two edges | Rising edge | Half their distance |
|---|---|---|---|---|
| `phase_plant800_m120_r02` | −120.00 / −129.54 / −140.00 / −160.00 | −119.44 / −129.75 / −139.76 / −164.38 | −119.61 / −145.87 / −156.90 / −167.96 | −132.03 / −138.73 / −153.59 / −168.29 |
| pooled, the seven | | −118.69 ± 0.79 / −128.10 ± 1.23 / −139.29 ± 0.64 / −157.82 ± 1.23 | −116.49 ± 1.28 / −126.73 ± 3.18 / −140.62 ± 2.46 / −158.05 ± 2.20 | −132.51 ± 1.05 / −140.20 ± 0.62 / −148.79 ± 1.18 / −167.66 ± 0.81 |
| pooled less nominal | | +0.88 ± 0.79 / +0.69 ± 1.23 / +0.43 ± 0.63 / +1.36 ± 1.23 | +2.39 ± 1.28 / −1.37 ± 3.18 / −2.78 ± 2.45 / −0.24 ± 2.20 | |

1. **Seven single bins at +10 kHz read the plant to +0.88 ± 0.79 dB**, and at +30 and +100 kHz to +0.69 ± 1.23 and +0.43 ± 0.63 dB, within the tolerance of section 13. Each record's bin is two degrees of freedom, as the row's own bin is: realization 2's stands +0.56 dB from the plant at +10 kHz. At +1 MHz the seven stand +1.36 ± 1.23 dB from the plant, 5 of them over it (section 40's five of its six), where the mean over 600 kHz to 1.8 MHz is +0.28 ± 0.08: a third of a decibel of the band's mean power in one of its 2.4 kHz bins, or seven bins' scatter; the source-free deck's own reading is committed to 200 kHz (section 35) and does not decide it.
2. **A tenth of the plant reaches the clock as pulse width, as at `T/400`:** half the distance of the edges reads −132.51 ± 1.05 dBc/Hz at +10 kHz, 12.5 dB under the plant, and 7.7 to 10.7 dB under it at the other offsets. The row's quantity, the mean of the two edges, is not moved by it.

### The bands, 28 segments

The power mean over the seven records of every sequence, with the standard error of the mean from their scatter; the closed form of the plant over each band at the records' current; and the mean of the two edges less it, the mean of the per-record differences with the standard error of its mean. Levels in dBc/Hz.

| Band | Rising edge | Falling edge | Mean of the two edges | Half their distance | Nominal plant | Mean − nominal | Per record |
|---|---:|---:|---:|---:|---:|---:|---|
| 7 to 20 kHz | −119.29 ± 0.64 | −120.38 ± 0.40 | −120.00 ± 0.52 | −133.33 ± 0.63 | −121.18 | **+0.98 ± 0.52** | +1.60, +1.22, −0.45, −0.91, +3.26, +0.81, +1.34 |
| 20 to 60 kHz | −129.33 ± 0.30 | −130.38 ± 0.27 | −130.20 ± 0.30 | −140.65 ± 0.46 | −130.70 | **+0.43 ± 0.30** | +1.25, +0.97, +0.50, −0.02, +0.47, −1.07, +0.93 |
| 60 to 200 kHz | −135.20 ± 0.23 | −132.73 ± 0.18 | −139.51 ± 0.31 | −135.15 ± 0.05 | −140.74 | +1.17 ± 0.31 | −0.36, +0.85, +1.56, +1.06, +1.96, +1.03, +2.07 |
| 200 to 600 kHz | −149.56 ± 0.12 | −150.75 ± 0.13 | −150.61 ± 0.12 | −159.72 ± 0.19 | −150.79 | +0.16 ± 0.12 | −0.35, +0.53, +0.03, +0.32, −0.13, +0.40, +0.31 |
| 600 kHz to 1.8 MHz | −159.11 ± 0.07 | −159.89 ± 0.08 | −160.04 ± 0.08 | −168.67 ± 0.06 | −160.33 | +0.28 ± 0.08 | −0.04, +0.35, +0.59, +0.33, +0.21, +0.13, +0.41 |

1. **In the row's band the flow reads the draft's plant to +0.98 ± 0.52 dB** from 7 to 20 kHz and +0.43 ± 0.30 dB from 20 to 60 kHz: within the ±1.5 dB of section 13, over 28 segments that hold 103 and 308 independent bins (`plant_noise.independent`). Section 40 counted 22 and 66 for its 24 segments, one segment of each of its six records; its own standard errors of 1.13 and 0.66 dB a record are those of four segments, and the count here is of every segment. The seven records' values (−0.91 to +3.26 dB) scatter about their mean as seven such values do; realization 2 stands +1.22 dB from the plant on its four segments and reads its row's bin −4.03 dB from it.
2. **The candidate without a source is out of the plant's way at this step.** The source-free `T/800` deck reads −163.55, −156.24 and −153.61 dBc/Hz in the band over the row's length (section 37, the reference's first three windows; −156.21 ± 2.97 in power), 35 dB under the plant and 20 dB under the −136.59 the deck reads at `T/400` (section 39): added to the plant in power it gives +0.00 dB, and the seven records read +0.98 ± 0.52.
3. **In the band of the line the records read the plant and the line together.** The line stands at 67 to 69 kHz at −122.28 to −120.65 dBc/Hz on the rising edge and −118.75 to −117.71 on the falling; as the mean of the two edges the part of the band's mean that is not the plant is −145.6 dBc/Hz, 0.25 of the plant's own power there, and the band reads +1.17 ± 0.31 dB over it. At `T/400` the line stood at 172.8 kHz at −104.9 dBc/Hz and the band read +19.47 ± 0.08 dB over the plant.
4. **The mean of the two edges reads the plant and each edge alone reads it too**: in the two lowest bands the rising edge stands +1.59 and +1.30 dB over it and the falling edge +0.68 and +0.26 dB, and their half-distance 12.5 and 10.7 dB under it. The pulse width carries a tenth of the plant and the phase all of it.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Outcome |
|---|---|---|---|---:|---|---|
| `draft-800-a` | `klt-sim-d401c3bcb546` | `simlong` | — | 5 | 22:25:17 | `batch_no_capacity` at six asks, 22:36:14 |
| `draft-800-b` | `klt-sim-ae35ce3635e1` | `simlong` | — | 5 | 22:36:14 | `batch_no_capacity` at five asks, 22:47:15 |
| `draft-800-d` | `klt-sim-ae3808c41fd5` | `simlong` | — | 5 | 22:47:15 | `batch_no_capacity` at five asks, 22:58:31 |
| `fine probe phase_plant800_m120_r02` | — | local (`klt sim --backend local`) | `loom-crew-5` | 1 | 22:27:40 | 5623 s |

1. **The three pools were refused the fleet's capacity at every one of their asks**, six, five and five in turn (22:25:17 to 22:58:31 UTC), each submitted as it stands under `--wait-for-capacity 600` and refused `batch_no_capacity`, the capacity wait budget of 600 s exhausted after six, five and five launch attempts: 32 to 128 vCPU already running and 160 to 992 vCPU in flight against the 224 vCPU budget and −800 to −32 vCPU left. `klt sim --list-jobs` read 80 vCPU in use and 288 reserved by 9 launch reservations at 22:22 UTC, the oldest 20 h 16 min old, and 5 instances in flight against the cap of 50 (2am#9936, 2am#10172). The pools' decks compose to the digests of section 40's table (`fine compose` dry-runs each request valid); nothing of this record is in flight or queued.
2. Realization 2 ran on this host as one operating point through the harness's own path, as realization 1 did in section 40: 5623 s for the record under a load of 23 to 71 on 16 cores, against 3172 to 3258 s for one of the fleet's. Its deck composes to the digest of `draft-800-a`'s 2 unit (4dbbd201494e6de3), which the fleet has not run; a seeded deck is deterministic (section 20), so that unit's export is this record's, to be held to its `jit.txt` digest `56dca4695c5ff899` when the pool runs.

### What this makes of the flow

1. **The seventh spectrum is one more of the draft's twenty, read where section 40 read the first six.** Realization 2 stands −4.03 dB from the closed form in the row's bin and +1.22 dB from it over its four segments in the band the row reads; the seven pool to −120.40 ± 1.14 dBc/Hz in the bin and +0.98 ± 0.52 dB in the band, and the limit rejects the plant in every record.
2. **The bin is scattered, the band is not.** The seven spectra stand −9.14 to +2.84 dB from the plant and one of them 0.9 dB over the row's limit, while the same records over the same length read the plant to a decibel in every band. The row's level is the pooled power of twenty spectra (the draft's count, ±0.7 dB), and a single spectrum, or seven, is not a reading of it: thirteen more are to be made before the row's check on the pooled level is `fail`.
3. **What a record costs at the row's step.** A phase record with the plant alone takes 5623 s on this host under its load, 1.7 to 1.8 times the 3172 to 3258 s of one of the fleet's m6i.4xlarge (section 40), inside the fleet's 7000 s unit bound either way. With the 48 sources at 78 to 86 s a source (section 39) the every-source record is about 7300 s and over it, as sections 39 and 40 priced it: the row's own records are still refused by the ceiling.

### What remains

This list replaces that of section 40.

1. The other thirteen spectra of this control at `T/800`: realizations 3, 4, 5, 6, 7, 8, 9, 10 and 16 to 20 (`draft-800-a`, `draft-800-b` and `draft-800-d`), refused the fleet's capacity a second time, at six, five and five asks. Resubmit the three requests as they stand (`fine compose`; the Reproduce block), read each with `fine read` and append its rows to the table: the bin is read to ±1.1 dB on seven and to ±0.7 dB on twenty (±1.0 dB from two degrees of freedom alone), and the row's check on the pooled level turns `fail` at twenty. When `draft-800-a` runs, its first unit's export is to be held to realization 1's digest `e7b99bc537df9e8c` and its second to realization 2's `56dca4695c5ff899` (section 20), and neither row is appended a second time.
2. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (section 39); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
3. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources.
4. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows stay `incomplete`.

### Reproduce

```sh
export PDK_ROOT=$HOME/.ciel
record=sim/noise-qualification
python3 "$record/draft_plant.py" fine compose   # the four pools; each request dry-runs valid
klt sim "$record/_build/fleet/draft/draft-800-a/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-d401c3bcb546: batch_no_capacity, six asks
klt sim "$record/_build/fleet/draft/draft-800-b/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-ae35ce3635e1: batch_no_capacity, five asks
klt sim "$record/_build/fleet/draft/draft-800-d/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-ae3808c41fd5: batch_no_capacity, five asks
python3 "$record/draft_plant.py" fine probe phase_plant800_m120_r02 > "$record/_build/logs/probe.csv"   # 5623 s on this host, one deck
{ cat "$record/draft-plant-800-20261225.csv"; tail -n +2 "$record/_build/logs/probe.csv"; } > "$record/_build/record.csv"
mv "$record/_build/record.csv" "$record/draft-plant-800-20261225.csv"   # the row appended to the table
python3 "$record/draft_plant.py" fine edges 2 > "$record/_build/logs/edges.csv"   # the new record's row
{ cat "$record/draft-plant-800-edges-20261225.csv"; tail -n +2 "$record/_build/logs/edges.csv"; } > "$record/_build/edges.csv"
mv "$record/_build/edges.csv" "$record/draft-plant-800-edges-20261225.csv"
python3 "$record/draft_plant.py" fine summary
cd sim/tests && python3 -m unittest test_noise.DraftPlantFine test_noise.DraftPlantFineRest
```
## 42. Pool `draft-800-d` runs on the fleet and a Spot reclamation takes pool `draft-800-a`: thirteen spectra of the draft's plant at `T/800` read it at −120.55 ± 0.81 dBc/Hz — 2026-12-26

**In the row's own bin, at the step of the row's records, thirteen spectra of the draft's `Sφ = 2e-12 rad²/Hz` plant read −120.55 ± 0.81 dBc/Hz.** Section 41 read seven at −120.40 ± 1.14 dBc/Hz, two of them on a host, and left the three pools refused the fleet's capacity. Here the fleet admitted `draft-800-a` at the second ask of its third submission and `draft-800-d` at the first ask of its fourth: a Spot reclamation took the first 1745 s in, its five units at about half of what they need, and the second's five units ran on an m6i.4xlarge in 3259 s. Realization 3, which the reclaimed pool was to run, was read on this host meanwhile (`fine probe`, 5390 s), and realizations 3 and 16 to 20 are new. The plant is alone in the candidate at `T/800` (`trtol` 1/16, the dense streams, 800 exported samples per period), over the length of a phase record. Each record is one spectrum of 986.8 Hz ENBW through the row's estimator, on the last 41,880 CLK_OUT periods before EN falls. Pooled (`noise.phase_ensemble`): **−120.55 ± 0.81 dBc/Hz**, 0.55 dB under the closed form at the records' own motional current. Record by record the thirteen stand −9.98 to +2.84 dB from it, −2.02 ± 1.19 dB in the mean: a bin of two degrees of freedom puts −2.5 dB on the mean in dB of any number of them, and thirteen pooled lie from 0.53 to 1.61 of a level in 95 % of the cases, −2.7 to 2.1 dB. **The row's limit rejects the plant in every record:** the thirteen levels, −129.97 to −117.16 dBc/Hz, stand 0.03 to 12.8 dB over −130. Thirteen spectra leave the estimator `qualified` false against the draft's twenty; the row's check on the pooled level is `incomplete` and not `fail` until seven more are read.

**In the row's band, over 52 segments, the mean of the two edges of CLK_OUT stands +0.92 ± 0.34 dB from the closed form from 7 to 20 kHz** and +0.25 ± 0.24 dB from 20 to 60 kHz, +1.06 ± 0.18 dB in the band of the line (60 to 200 kHz), +0.34 ± 0.10 dB from 200 to 600 kHz and +0.35 ± 0.05 dB from 600 kHz to 1.8 MHz: within the ±1.5 dB of section 13 in all five. Six records move section 41's band means by −0.06 and −0.18 dB in the two lowest bands.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800`, `trtol` 1/16, the dense streams and 800 exported samples per period, over the length of a phase record: section 40's deck, composed to the digests its table carries (`fine compose`). Sections 40 and 41's seven rows are read from the tables as they recorded them and nothing of those sections is changed; the six new rows are appended to each of the same two tables, [draft-plant-800-20261225.csv](draft-plant-800-20261225.csv) and [draft-plant-800-edges-20261225.csv](draft-plant-800-edges-20261225.csv), and this section pools every record. `draft_plant.py fine summary` prints everything below; `fine held <job>`, which compares the export of an attached run with the rows the table holds for its units, is to hold this host's record of realization 3 to the fleet's export when `draft-800-a` runs.

### The control

Section 40's twenty realizations of the −120 plant, `phase_plant800_m120_r01` to `r20`, in four pools of five. Thirteen are recorded: realizations 1, 2 and 3 on the hosts of sections 40, 41 and this one, each as one deck through `klt sim`'s local backend; the five of `draft-800-c` on the fleet (section 40); and realizations 16 to 20 from `draft-800-d` on the fleet. The row's estimator (`noise.phase_row`) decimates the demodulated record to 100 kHz, discards its first 22 samples (0.22 ms, the filters' settling) and reads one segment of the next 152 (1.52 ms, 986.8 Hz ENBW) at +10 kHz. The separate phase and pulse-width spectra at four offsets (`edge_steps.near_carrier`) average four 10,000-cycle segments in power (3.6 kHz ENBW per segment). The rising-edge spectrum at those offsets (`plant_noise.edge_spectrum`) uses the first 10,000-cycle segment. The band spectra (`fine edges`, `plant_noise.edge_row`) use all four segments for every edge sequence. The comparison uses the closed form at each record's motional current (`plant_noise.nominal_level` and `nominal_band`). The plant's baseband samples are not read (section 39).

### The records

| Unit | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw / filtered RMS (ps) | Steps accepted / rejected | Deck / `jit.txt` / `ss.txt` (first 16) |
|---|---:|---|---:|---:|---:|---|---|---|
| `phase_plant800_m120_r03` | 5390 | yes | +0.013 | 4.635444 | 2.740576 | 0.0974 / 0.0927 | 43,388,971 / 2,813,572 | `ae2bc9bd750ea268` / `a0973f85fb1412be` / `6381c9dc0608d22a` |
| `phase_plant800_m120_r16` | 3222 | yes | +0.539 | 4.634386 | 2.739939 | 0.0984 / 0.0919 | 43,302,943 / 2,765,085 | `f5fe57f34d97ef30` / `cbf8697a14bdba6b` / `e6a8652be23068c4` |
| `phase_plant800_m120_r17` | 3235 | yes | +0.245 | 4.634559 | 2.740049 | 0.0985 / 0.0920 | 43,340,174 / 2,783,071 | `3c9b11c1ea40fd6e` / `e2b924a9dae93394` / `a19f69d7d226663b` |
| `phase_plant800_m120_r18` | 3239 | yes | +0.160 | 4.634639 | 2.740094 | 0.0982 / 0.0913 | 43,350,780 / 2,825,539 | `70bb3c976a8e54df` / `275d26155926c32d` / `c3e5f0a619adedde` |
| `phase_plant800_m120_r19` | 3234 | yes | +0.056 | 4.627221 | 2.735673 | 0.0974 / 0.0900 | 43,417,064 / 2,822,677 | `ce10677208f5f6a3` / `20792b9b248fcc52` / `2c2f0ddc61dc2f5e` |
| `phase_plant800_m120_r20` | 3237 | yes | −0.552 | 4.635653 | 2.740694 | 0.0981 / 0.0922 | 43,201,535 / 2,757,402 | `50b7c4c9a74a122d` / `3b8f7812ba6f8b7b` / `1eda33f7c2277363` |

1. All thirteen are settled at one operating point: swing 4.624177 to 4.635653 V against the 4.6321 V of the deterministic deck and motional RMS current 2.733862 to 2.740694 mA against 2.7386, adjacent-window period change −0.552 to +0.539 ppm against the 1 ppm limit. With the plant enabled, the filtered period RMS is 0.090 to 0.094 ps. The raw RMS is 0.096 to 0.099 ps against 0.187 at `T/400`, the halved export spacing of section 23. The fleet's five units took 3222 to 3239 s each, inside the 7000 s unit bound; the host's probe of realization 3 took 5390 s.
2. The carriers stand at 23999914.668 to 23999915.643 Hz, 3.51 to 3.56 ppm under the nominal 24 MHz.
3. The line of section 33 stands at the beat of each carrier with the deck's maximum step, to within a bin of the 1464.9 Hz search: the thirteen beats are 67,100 to 68,582 Hz. On the falling edge the line's bin is 67,383 Hz in 11 records and 68,847 Hz in realizations 11 and 18, at −117.71 to −118.93 dBc/Hz. On the rising edge it is 67,383 Hz in 10 records and 68,847 Hz in realizations 11 and 18, at −119.96 to −122.28 dBc/Hz (11.4 to 15.1 dB over its neighbourhood); in realization 15 the rising edge's strongest bin of the search is another, 24,902 Hz at −123.15 dBc/Hz, 3.7 dB over its own. The levels are the step's of sections 35 to 38.

At the thirteen records' mean carrier of 23,999,915.30 Hz, section 31's model of independent timing errors on the rising and falling edges gives a white floor of −120 dBc/Hz at 64.975 ps of period RMS and −140 dBc/Hz at 6.4975 ps. These values supersede the 6.6 ps comparison in sections 32, 39, 40 and 41 and the 0.66 ps comparison in section 32.

### The host's record

Realization 3 ran on this host as one operating point through the harness's own path (`fine probe`), as sections 40 and 41 ran realizations 1 and 2: 5390 s under a load of 19 to 57 on 16 cores, against 3222 to 3239 s for one of the fleet's. Its deck composes to the digest of `draft-800-a`'s third unit (`ae2bc9bd750ea268` / `a0973f85fb1412be` / `6381c9dc0608d22a`), which the fleet has not run: the pool was reclaimed before its units finished. A seeded deck is deterministic (section 20), so when the pool runs, that unit's export is this record's, to be held to its `jit.txt` digest by `fine held draft-800-a`; until then no record read on a host has been held to the fleet's export of the same deck, and `fine held` is shown by its test alone.

### The row's estimator

One spectrum of 986.8 Hz ENBW a record: the row's level and the closed form at the record's own current, the thirteen records pooled. Levels in dBc/Hz at +10 kHz.

| Realization | Carrier (Hz) | The row's estimator | Nominal | Record − nominal | Over −130 |
|---|---:|---:|---:|---:|---|
| 1 | 23999915.643 | −117.1576 | −120.00 | +2.84 | yes |
| 2 | 23999915.448 | −124.0262 | −120.00 | −4.03 | yes |
| 3 | 23999915.324 | −119.6664 | −120.01 | +0.34 | yes |
| 11 | 23999914.668 | −129.1368 | −120.00 | −9.14 | yes |
| 12 | 23999915.369 | −118.5467 | −119.99 | +1.45 | yes |
| 13 | 23999915.633 | −117.9238 | −119.99 | +2.07 | yes |
| 14 | 23999915.472 | −121.4587 | −119.99 | −1.46 | yes |
| 15 | 23999915.202 | −126.7312 | −119.98 | −6.75 | yes |
| 16 | 23999915.136 | −120.3786 | −120.00 | −0.37 | yes |
| 17 | 23999915.158 | −118.6817 | −120.00 | +1.32 | yes |
| 18 | 23999915.354 | −123.0077 | −120.00 | −3.00 | yes |
| 19 | 23999915.173 | −129.9678 | −119.99 | −9.98 | yes |
| 20 | 23999915.317 | −119.5441 | −120.01 | +0.46 | yes |

1. **Thirteen spectra read the plant at −120.55 ± 0.81 dBc/Hz.** Pooled over the thirteen: 0.55 dB under the closed form. The standard error is that of the thirteen linear powers, converted to dB by first-order propagation as for the pooled edges below, 0.81 dB, where two degrees of freedom alone give 1.20 dB for thirteen and 0.97 dB for twenty; thirteen pooled lie from 0.53 to 1.61 of a level in 95 % of the cases, −2.7 to 2.1 dB; this pooled power is 0.88 of the closed form's. Sections 40 and 41's seven pool to −120.40 ± 1.31 dBc/Hz in this first-order form, recomputed from their own rows (section 41 printed ±1.14, the upper side alone); the six new records move the pooled level by −0.15 dB, inside the scatter the seven already show (−9.14 to +2.84 dB).
2. **The limit rejects the plant in every record.** Each record's level stands over −130 dBc/Hz (`limit_rejects`: `noise.check_phase_noise` on the level; a candidate deck is not an eligible row deck until its sources are calibrated, section 26): by 0.03, 0.9, 3.3, 6.0, 7.0, 8.5, 9.6, 10.3, 10.5, 11.3, 11.5, 12.1 and 12.8 dB. Two of them stand within a decibel of the row's limit: realizations 11 and 19, which is why the draft asks for twenty and why the row's level is their pooled power and no single one of them.
3. **The estimator is not qualified on thirteen.** `qualified` is false with fewer than `MIN_SPECTRA` spectra and the row's check on the pooled level is `incomplete` (§2 of the flow): the draft's planted control is shown at the row's step in thirteen spectra, and its rejection by a qualified row check waits for the other seven.

### Edge spectra at four offsets

For each record, the mean of the two edges (phase) and half their distance (pulse width) average four 10,000-cycle periodograms in linear power. The rising-edge column uses the first of those 10,000-cycle windows. The table shows the six new records and the levels of all thirteen pooled in linear power. The pooled levels use the standard error of the linear powers, converted to dB by first-order propagation, `(10/ln(10)) × SEM(power) / mean(power)`. The pooled difference compares the pooled measured and nominal levels. The mean per-record difference averages the thirteen individual differences in dB and uses their dB-domain standard error. The offsets are +10 / 30 / 100 / 1000 kHz and the levels are in dBc/Hz. Sections 33 to 41 gave a pooled level the standard error of the mean of the dB values (`plant_noise.power_mean`) and stand as written; this section, and `fine summary` from here on, use the propagated form above, for the row's own bin too (where section 41 printed `noise.phase_ensemble`'s upper side alone, `10 log10(1 + SEM(power) / mean(power))`), so a re-run does not reproduce the error bars of sections 40 and 41.

| Unit | Nominal | Mean of the two edges (4 segments) | Rising edge (segment 1) | Half their distance (4 segments) |
|---|---|---|---|---|
| `phase_plant800_m120_r03` | −120.01 / −129.55 / −140.01 / −160.01 | −116.76 / −131.66 / −138.67 / −159.07 | −114.61 / −131.56 / −145.92 / −156.78 | −134.88 / −137.30 / −148.08 / −166.79 |
| `phase_plant800_m120_r16` | −120.00 / −129.55 / −140.00 / −160.00 | −124.78 / −126.59 / −135.53 / −155.65 | −124.82 / −124.20 / −136.51 / −151.91 | −134.61 / −139.30 / −154.48 / −169.59 |
| `phase_plant800_m120_r17` | −120.00 / −129.55 / −140.00 / −160.00 | −118.52 / −132.69 / −139.76 / −158.20 | −119.59 / −132.46 / −142.61 / −159.16 | −132.14 / −140.02 / −147.77 / −164.50 |
| `phase_plant800_m120_r18` | −120.00 / −129.55 / −140.00 / −160.00 | −123.76 / −136.55 / −139.35 / −159.34 | −128.27 / −131.07 / −138.50 / −163.70 | −132.02 / −138.52 / −150.41 / −170.37 |
| `phase_plant800_m120_r19` | −119.99 / −129.53 / −139.99 / −159.99 | −116.89 / −127.31 / −141.19 / −157.67 | −118.38 / −126.25 / −138.81 / −155.44 | −133.08 / −140.31 / −149.99 / −172.35 |
| `phase_plant800_m120_r20` | −120.01 / −129.55 / −140.01 / −160.01 | −118.14 / −130.65 / −139.28 / −160.76 | −114.07 / −128.54 / −139.68 / −156.46 | −129.87 / −142.29 / −148.98 / −167.48 |
| pooled, the thirteen | −120.00 / −129.54 / −140.00 / −160.00 | −118.75 ± 0.61 / −128.78 ± 0.70 / −138.95 ± 0.54 / −157.97 ± 0.56 | −116.97 ± 0.96 / −127.25 ± 1.15 / −140.03 ± 0.79 / −156.95 ± 0.98 | −132.47 ± 0.64 / −139.79 ± 0.44 / −149.10 ± 0.66 / −167.71 ± 0.66 |
| Pooled level − pooled nominal | | +1.24 / +0.76 / +1.05 / +2.03 | +3.03 / +2.29 / −0.03 / +3.05 | |
| Mean per-record difference | | +0.56 ± 0.76 / −0.26 ± 0.96 / +0.71 ± 0.48 / +1.45 ± 0.71 | +1.31 ± 1.25 / −0.49 ± 1.77 / −1.65 ± 1.45 / +1.15 ± 1.41 | |

1. **At +10 kHz the mean per-record difference is +0.56 ± 0.76 dB** for the mean of the two edges. At +30 and +100 kHz it is −0.26 ± 0.96 and +0.71 ± 0.48 dB. At all three offsets both differences are within ±1.5 dB. The single-periodogram rising-edge bin and the row's own bin each have two degrees of freedom for Gaussian noise. Averaging four independent periodograms gives eight degrees of freedom per phase or pulse-width bin under the same assumption. Realization 3 stands +3.25 dB from the plant at +10 kHz. At +1 MHz the pooled difference is +2.03 dB, beyond ±1.5 dB, and the mean per-record difference is +1.45 ± 0.71 dB, with 10 of the 13 records above the plant. Over the 600 kHz to 1.8 MHz band the mean per-record difference is +0.35 ± 0.05 dB. The source-free deck's reading extends to 200 kHz (section 35).
2. **A tenth of the plant reaches the clock as pulse width, as at `T/400`:** half the distance of the edges reads −132.47 ± 0.64 dBc/Hz at +10 kHz, 12.5 dB under the plant, and 7.7 to 10.3 dB under it at the other offsets. The row's quantity, the mean of the two edges, is not moved by it.

### The bands, 52 segments

The measured and nominal levels in each band pool the thirteen records in linear power. The measured levels use first-order standard errors in dB calculated from the scatter of the linear powers. The residual column gives the arithmetic mean and dB-domain standard error of the per-record differences between the mean of the two edges and the closed form at each record's current. Levels are in dBc/Hz.

| Band | Rising edge | Falling edge | Mean of the two edges | Half their distance | Pooled nominal | Mean per-record difference | Per record |
|---|---:|---:|---:|---:|---:|---:|---|
| 7 to 20 kHz | −119.44 ± 0.40 | −120.39 ± 0.30 | −120.10 ± 0.34 | −133.05 ± 0.38 | −121.18 | **+0.92 ± 0.34** | +1.60, +1.22, +1.31, −0.45, −0.91, +3.26, +0.81, +1.34, −0.65, +0.88, −0.31, +2.22, +1.58 |
| 20 to 60 kHz | −129.53 ± 0.21 | −130.49 ± 0.21 | −130.37 ± 0.21 | −140.71 ± 0.31 | −130.69 | **+0.25 ± 0.24** | +1.25, +0.97, +0.77, +0.50, −0.02, +0.47, −1.07, +0.93, +0.84, −1.78, −0.09, +0.12, +0.41 |
| 60 to 200 kHz | −135.01 ± 0.16 | −132.89 ± 0.12 | −139.63 ± 0.18 | −135.14 ± 0.05 | −140.74 | +1.06 ± 0.18 | −0.36, +0.85, +1.08, +1.56, +1.06, +1.96, +1.03, +2.07, +1.30, +1.45, +1.00, +0.65, +0.18 |
| 200 to 600 kHz | −149.41 ± 0.10 | −150.58 ± 0.10 | −150.43 ± 0.10 | −159.80 ± 0.13 | −150.79 | +0.34 ± 0.10 | −0.35, +0.53, +0.09, +0.03, +0.32, −0.13, +0.40, +0.31, +0.49, +0.65, +0.98, +0.27, +0.80 |
| 600 kHz to 1.8 MHz | −159.03 ± 0.05 | −159.87 ± 0.05 | −159.98 ± 0.05 | −168.67 ± 0.05 | −160.33 | +0.35 ± 0.05 | −0.04, +0.35, +0.33, +0.59, +0.33, +0.21, +0.13, +0.41, +0.54, +0.47, +0.33, +0.42, +0.43 |

1. **In the row's band the flow reads the draft's plant to +0.92 ± 0.34 dB** from 7 to 20 kHz and +0.25 ± 0.24 dB from 20 to 60 kHz: within the ±1.5 dB of section 13, over 52 segments that hold an estimated 190 and 571 independent bins (`plant_noise.independent`: the band's width over the Hann window's equivalent noise bandwidth, times the segments; an estimate from the window, not a measured count, and the errors quoted here are from the scatter of the records instead). The thirteen records' values (−0.91 to +3.26 dB) scatter about their mean with 1.21 dB of standard deviation, as thirteen such values do.
2. **The candidate without a source is out of the plant's way at this step.** The source-free `T/800` deck reads −163.55, −156.24 and −153.61 dBc/Hz in the band over the row's length (−156.21 dBc/Hz pooled in power over the reference's first three windows, section 37), 35 dB under the plant and 20 dB under the −136.59 the deck reads at `T/400` (section 39): added to the plant in power it gives +0.00 dB, and the thirteen records read +0.92 ± 0.34.
3. **In the band of the line the records read the plant and the line together.** The line stands at 67 to 69 kHz at −119.96 to −122.28 dBc/Hz on the rising edge and −117.71 to −118.93 on the falling; subtracting the pooled nominal power from the pooled power of the mean of the two edges leaves 0.29 times the plant's power in that band (−146.1 dBc/Hz). The mean per-record difference is +1.06 ± 0.18 dB. At `T/400` the line stood at 172.8 kHz at −104.9 dBc/Hz and the band read +19.47 ± 0.08 dB over the plant.
4. **The mean of the two edges reads the plant and each edge alone reads it too**: in the two lowest bands the rising edge stands +1.74 and +1.16 dB over it and the falling edge +0.79 and +0.21, and their half-distance 11.9 and 10.0 dB under it. The pulse width carries a tenth of the plant and the phase all of it.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Outcome |
|---|---|---|---|---:|---|---|
| `draft-800-a` | `klt-sim-04b4b434af97` | `simlong` | m6i.4xlarge | 5 | 11:19:08 | `interrupted` at 1745 s, 11:48:16: spot reclamation notice received; job did not complete |
| `draft-800-d` | `klt-sim-850d44f9ea41` | `simlong` | m6i.4xlarge | 5 | 11:29:23 | 3259 s |
| `fine probe phase_plant800_m120_r03` | — | local (`klt sim --backend local`) | `loom-crew-5` | 1 | 11:13:01 | 5390 s |
| `draft-800-b` | `klt-sim-ca50f8d28250` | `simlong` | — | 5 | 11:15:46 | `batch_no_capacity` at five asks, 11:26:29 |
| `draft-800-d` | `klt-sim-0491725fc12e` | `simlong` | — | 5 | 11:15:46 | `batch_no_capacity` at four asks, 11:25:58 |
| `draft-800-b` | `klt-sim-bdac1210c05f` | `simlong` | — | 5 | 11:27:30 | `batch_no_capacity` at four asks, 11:38:15 |
| `draft-800-b` | `klt-sim-ce9084f90c56` | `simlong` | — | 5 | 11:40:13 | `batch_no_capacity` at five asks, 11:51:10 |
| `draft-800-a` | `klt-sim-5c15f1065783` | `simlong` | — | 5 | 11:53:31 | `batch_no_capacity` at five asks, 12:04:18 |
| `draft-800-b` | `klt-sim-ac961972ef1d` | `simlong` | — | 5 | 11:52:30 | `batch_no_capacity` at four asks, 12:03:23 |
| `draft-800-a` | `klt-sim-c32c1ca0aeb5` | `simlong` | — | 5 | 12:19:38 | `batch_no_capacity` at three asks, 12:32:45 |

1. The three requests were submitted a third time as they stand at 11:15:46 UTC, each under `--wait-for-capacity 600`. `draft-800-a` was refused once (`batch_no_capacity`: 96 vCPU running, 128 in flight and 160 held by five other launches, against the 224 vCPU budget) and admitted at its second ask, at 11:19:08; `draft-800-b` (`klt-sim-ca50f8d28250`) and `draft-800-d` (`klt-sim-0491725fc12e`) were refused at five and four asks, to 11:26:29 and 11:25:58. Submitted again at 11:27:30 UTC, `draft-800-d` was admitted at its first ask (`klt-sim-850d44f9ea41`, 11:29:23) and `draft-800-b` (`klt-sim-bdac1210c05f`) refused at four asks, two of them by the `simlong` profile's own slice of 64 vCPU, in which the two admitted pools ran. After the reclamation `draft-800-a` was submitted twice more, at 11:53:31 and 12:19:38 UTC, and refused at five and three asks (`klt-sim-5c15f1065783`, `klt-sim-c32c1ca0aeb5`); `draft-800-b` twice more, at five and four (`klt-sim-ce9084f90c56`, `klt-sim-ac961972ef1d`). At every refused ask 64 to 96 vCPU were running and 128 to 160 in flight, 128 of them launches admitted but not yet in the inventory (2am#9936), with 0 to 160 held by other launches of unconfirmed admission (2am#10327), against the 224 vCPU budget. `klt sim --list-jobs` read 64 vCPU in use and 192 reserved by 6 launch reservations at 11:12 UTC, the oldest 33 h 5 min old, and 96 in use and 224 reserved by 7 at 11:57. Nothing of this record is in flight or queued.
2. **A Spot reclamation took `draft-800-a`.** The job started at 11:19:11 UTC on an m6i.4xlarge Spot instance and was reported `interrupted` at 11:48:16 UTC, 1745 s in ("spot reclamation notice received; job did not complete — re-run it"): its five units need about 3200 s each, and none finished. The pool returned no exports. Realizations 4 and 5 are unread, and the three archived host results for realizations 1 to 3 await comparison against a completed fleet run. A pool of five phase records is a 55-minute Spot job, and the row's own records, at 8200 to 8600 s a unit, would be a longer one.
3. `draft-800-d`'s five units took 3222 to 3239 s each on the m6i.4xlarge (8 physical cores, Xeon Platinum 8375C), against section 40's 3172 to 3258 s for the same instance type. All five `pass`; the worker's engine is ngspice-47, its PDK revision matched the pin (`open_pdks f6eeac7d`, `require_pdk_match`), and the decks compose to the digests the fleet ran.
4. Realization 3 ran on this host through the harness's own path, as sections 35 to 37 and 40 and 41 ran theirs: 5390 s for the record under a load of 19 to 57 on 16 cores, started at 11:13:01 UTC before the three pools were submitted, on the precedent of sections 40 and 41, whose every ask the fleet had refused, and still running when the pool was reclaimed; against 3222 to 3239 s for one of the fleet's. Its deck composes to the digest of `draft-800-a`'s third unit, which the fleet has not run. `fine held draft-800-d` reads the pool's five units held to their rows by deck and outputs, and `fine held phase_plant800_m120_r03` the probe's own run held to its row.

### What this makes of the flow

1. **Each new spectrum is one more of the draft's twenty, read where sections 40 and 41 read the first seven.** Realizations 3 and 16 to 20 stand −9.98 to +1.32 dB from the closed form in their row's bins and −0.65 to +2.22 dB from it over their segments in the band the row reads; the thirteen pool to −120.55 ± 0.81 dBc/Hz in the bin and +0.92 ± 0.34 dB in the band, and the limit rejects the plant in every record.
2. **The bin is scattered, the band is not.** The thirteen spectra stand −9.98 to +2.84 dB from the plant and two of them within a decibel of the row's limit, while the same records over the same length read the plant to +0.92 ± 0.34 dB in the band and to 1.06 at most in any band. The row's level is the pooled power of twenty spectra (the draft's count, ±0.7 dB), and thirteen are not a reading of it: seven more are to be made before the row's check on the pooled level is `fail`.
3. **Three records read on a host stand for units the fleet has not run, and are to be held to them.** Realization 3 is the third record read on a host through `fine probe`, and the pool that carries all three decks was reclaimed before its units finished. `fine held` compares a run's exports with the table by deck and outputs; no pool has yet run a unit a host had read, so the identity of section 20 over the length of a phase record is still to be shown on realizations 1 to 3.
4. **What a record costs at the row's step.** A phase record with the plant alone takes 3222 to 3239 s at `T/800` on the fleet's m6i.4xlarge (section 40: 3172 to 3258 s) and 5390 s on this host, inside the fleet's 7000 s unit bound. With the 48 sources at 78 to 86 s a source (section 39) the every-source record is about 7300 s and over it, as sections 39 to 41 priced it: the row's own records are still refused by the ceiling, and a unit of that length is a two-and-a-half-hour Spot job.

### What remains

This list replaces that of section 41.

1. The other seven spectra of this control at `T/800`: realizations 4 to 10 (`draft-800-a` and `draft-800-b`). Compose `draft-800-a` with `fine compose draft-800-a` for the next submission. After attaching the run, verify the three archived host records with `fine held draft-800-a`. The command requires all three. The `jit.txt` digests for realizations 1 and 2 are `e7b99bc537df9e8c` and `56dca4695c5ff899` (sections 40 and 41) and realization 3's is `a0973f85fb1412be`. `draft-800-b` was refused at 5, 4, 5 and 4 asks in four submissions and `draft-800-a` at 5 and 3 after the reclamation. The bin is read to ±0.81 dB on thirteen and to ±0.7 dB on twenty (±1.0 dB from two degrees of freedom alone), and the row's check on the pooled level turns `fail` at twenty.
2. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (section 39); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
3. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources.
4. Section 41's item 3 under the band of the line states the part of the band's mean that is not the plant as 0.25 of the plant's own power. Its own band mean there, +1.17 ± 0.31 dB over the plant, gives 0.33, as section 40 has it; the level it states, −145.6 dBc/Hz, stands.
5. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows stay `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`.
From the root of a fresh checkout, attach the completed `draft-800-d` job
and run the single local probe. The submission attempts above are historical.
Verify the export digests against the committed first table, then compare
the six regenerated rows with each committed table. The `unit_s` column
records wall time and can vary on a rerun, so the first table's comparison
omits it.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
mkdir -p "$record/_build"
scratch=$(mktemp -d "$record/_build/reproduce-42.XXXXXX")
python3 "$record/draft_plant.py" fine compose draft-800-d
python3 "$record/draft_plant.py" fine read draft-800-d klt-sim-850d44f9ea41 --workers 3 > "$scratch/fleet.csv"
python3 "$record/draft_plant.py" fine probe phase_plant800_m120_r03 > "$scratch/probe.csv"
python3 "$record/draft_plant.py" fine held draft-800-d
python3 "$record/draft_plant.py" fine held phase_plant800_m120_r03
python3 "$record/draft_plant.py" fine edges 2 > "$scratch/edges.csv"

units='^phase_plant800_m120_r(03|1[6-9]|20),'
grep -E "$units" "$record/draft-plant-800-20261225.csv" | cut -d, -f1,2,4- | LC_ALL=C sort > "$scratch/archived-rows.csv"
grep -hE "$units" "$scratch/fleet.csv" "$scratch/probe.csv" | cut -d, -f1,2,4- | LC_ALL=C sort > "$scratch/reproduced-rows.csv"
diff -u "$scratch/archived-rows.csv" "$scratch/reproduced-rows.csv"
grep -E "$units" "$record/draft-plant-800-edges-20261225.csv" | LC_ALL=C sort > "$scratch/archived-edges.csv"
grep -E "$units" "$scratch/edges.csv" | LC_ALL=C sort > "$scratch/reproduced-edges.csv"
diff -u "$scratch/archived-edges.csv" "$scratch/reproduced-edges.csv"

python3 "$record/draft_plant.py" fine summary
cd sim/tests
python3 -m unittest test_noise.DraftPlantFine test_noise.DraftPlantFineRest test_noise.DraftPlantFinePool
```
## 43. Twenty spectra of the planted control at `T/800` and +10 kHz — 2026-12-26

**In the row's own bin, at the step of the row's records, twenty spectra of the draft's `Sφ = 2e-12 rad²/Hz` plant read −120.12 ± 0.73 dBc/Hz.** Section 42 read thirteen at −120.55 ± 0.81 dBc/Hz and left `draft-800-a` and `draft-800-b` to be submitted again. Here both were submitted as they stand, each under `--wait-for-capacity 600`: the fleet admitted `draft-800-b` (`klt-sim-5064be08ae5d`) at the second ask of its third submission, and its five units ran on an m6i.4xlarge in 3194 to 3248 s; it refused `draft-800-a` `batch_no_capacity` at six asks in each of four submissions and admitted it at the fourth ask of its fifth (`klt-sim-2136786c0839`, 20:26:33), whose five units ran on an m6i.4xlarge in 3238 to 3409 s. Realizations 4 and 5, which the pool that carries the host records of sections 40 to 42 was to run, were read on this host meanwhile (`fine probe`, 2846 and 2804 s), as those sections read realizations 1 to 3. The plant is alone in the candidate at `T/800` (`trtol` 1/16, the dense streams, 800 exported samples per period), over the length of a phase record. Each record is one spectrum of 986.8 Hz ENBW through the row's estimator, on the last 41,880 CLK_OUT periods before EN falls. Pooled (`noise.phase_ensemble`): **−120.12 ± 0.73 dBc/Hz**, 0.12 dB under the closed form at the records' own motional current. Record by record the twenty stand −9.98 to +4.43 dB from it, −1.76 ± 0.97 dB in the mean. **The row's limit rejects the plant in every record:** the twenty levels, −129.97 to −115.57 dBc/Hz, stand 0.03 to 14.4 dB over −130. The pooled level is 9.88 dB above the limit. The records meet the draft's count and bandwidth requirements. Their independence at +10 kHz is unverified, so draft qualification remains `incomplete`.

**In the row's band, over 80 segments, the mean of the two edges of CLK_OUT stands +0.80 ± 0.27 dB from the closed form from 7 to 20 kHz** and +0.13 ± 0.17 dB from 20 to 60 kHz, +1.16 ± 0.15 dB in the band of the line (60 to 200 kHz), +0.31 ± 0.07 dB from 200 to 600 kHz and +0.31 ± 0.04 dB from 600 kHz to 1.8 MHz: within the ±1.5 dB of section 13 in all five. The seven new records move section 42's band means by −0.12 and −0.13 dB in the two lowest bands.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800`, `trtol` 1/16, the dense streams and 800 exported samples per period, over the length of a phase record: section 40's deck, composed to the digests its table carries (`fine compose`). Sections 40 to 42's thirteen rows are read from the tables as they recorded them and nothing of those sections is changed; the seven new rows are appended to each of the same two tables, [draft-plant-800-20261225.csv](draft-plant-800-20261225.csv) and [draft-plant-800-edges-20261225.csv](draft-plant-800-edges-20261225.csv), and this section pools every record. `draft_plant.py fine summary` prints everything below; `fine held draft-800-a` reads realizations 1 to 5 held to the fleet's exports of their decks and `fine held draft-800-b` the other pool's five units held to their rows, by deck and outputs; `fine held phase_plant800_m120_r04` and `fine held phase_plant800_m120_r05` read each probe's own run held to its row.

### The control

Section 40's twenty realizations of the −120 plant, `phase_plant800_m120_r01` to `r20`, in four pools of five. All twenty are recorded: realizations 1 to 5 on the hosts of sections 40 to 43, each as one deck through `klt sim`'s local backend; the five of `draft-800-c` on the fleet (section 40); realizations 16 to 20 from `draft-800-d` (section 42); and realizations 6 to 10 from `draft-800-b` on the fleet. The row's estimator (`noise.phase_row`) decimates the demodulated record to 100 kHz, discards its first 22 samples (0.22 ms, the filters' settling) and reads one segment of the next 152 (1.52 ms, 986.8 Hz ENBW) at +10 kHz. The separate phase and pulse-width spectra at four offsets (`edge_steps.near_carrier`) average four 10,000-cycle segments in power (3.6 kHz ENBW per segment). The rising-edge spectrum at those offsets (`plant_noise.edge_spectrum`) uses the first 10,000-cycle segment. The band spectra (`fine edges`, `plant_noise.edge_row`) use all four segments for every edge sequence. The comparison uses the closed form at each record's motional current (`plant_noise.nominal_level` and `nominal_band`). The plant's baseband samples are not read (section 39).

### The records

| Unit | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw / filtered RMS (ps) | Steps accepted / rejected | Deck / `jit.txt` / `ss.txt` (first 16) |
|---|---:|---|---:|---:|---:|---|---|---|
| `phase_plant800_m120_r04` | 2846 | yes | +0.446 | 4.634141 | 2.739798 | 0.0981 / 0.0971 | 43,464,162 / 2,853,173 | `2e18e885d0627e74` / `0cd3f4199642d551` / `6dd529a2a2ea3ffe` |
| `phase_plant800_m120_r05` | 2804 | yes | −0.223 | 4.634067 | 2.739752 | 0.0987 / 0.0925 | 43,150,882 / 2,692,135 | `e132dd08391f93ba` / `ad203fbf8f53b4e3` / `3cb4ca5e8618970e` |
| `phase_plant800_m120_r06` | 3248 | yes | −0.168 | 4.635182 | 2.740417 | 0.0989 / 0.0950 | 43,557,109 / 2,915,345 | `b92d905cde37c073` / `3e2a43cf51ebcf39` / `f53b08847ea9f5d0` |
| `phase_plant800_m120_r07` | 3242 | yes | +0.288 | 4.627663 | 2.735938 | 0.0995 / 0.0954 | 43,419,132 / 2,843,701 | `cae81124e8133fbb` / `0f4cc0c7c16f7a30` / `9b8ef551d1097929` |
| `phase_plant800_m120_r08` | 3240 | yes | +0.172 | 4.637081 | 2.741549 | 0.0964 / 0.0904 | 43,132,441 / 2,702,103 | `3a1688bc90a8d0c1` / `15e10ab68f940895` / `c2f992eb1089faf9` |
| `phase_plant800_m120_r09` | 3194 | yes | +0.023 | 4.626473 | 2.735229 | 0.0992 / 0.0919 | 42,718,634 / 2,495,765 | `8b1ebf62da10fbf9` / `9feb8f22b653893a` / `cebf6a3c0bbf09b6` |
| `phase_plant800_m120_r10` | 3240 | yes | +0.052 | 4.633669 | 2.739517 | 0.0981 / 0.0913 | 43,457,020 / 2,839,320 | `b9aba9b3ffaa1a4a` / `b725512c18318ac0` / `814c93a5d51a3334` |

1. All twenty are settled at one operating point: swing 4.624177 to 4.637081 V against the 4.6321 V of the deterministic deck and motional RMS current 2.733862 to 2.741549 mA against 2.7386, adjacent-window period change −0.552 to +0.539 ppm against the 1 ppm limit. With the plant enabled, the filtered period RMS is 0.090 to 0.0971 ps. The raw RMS is 0.0961 to 0.0995 ps against 0.187 at `T/400`, the halved export spacing of section 23. The fleet's ten units took 3194 to 3409 s each, inside the 7000 s unit bound; the host's probes of realizations 4 and 5 took 2846 and 2804 s.
2. The carriers stand at 23,999,914.668 to 23,999,915.643 Hz, 3.51 to 3.56 ppm under the nominal 24 MHz.
3. The line of section 33 stands at the beat of each carrier with the deck's maximum step, to within a bin of the 1464.9 Hz search: the twenty beats are 67,100 to 68,582 Hz. On the falling edge the line's bin is 67,383 Hz in 18 records, at −117.54 to −118.93 dBc/Hz, and 68,847 Hz in realizations 11 and 18, at −118.22 to −118.46 dBc/Hz. On the rising edge it is 67,383 Hz in 14 records, at −119.96 to −122.28 dBc/Hz, and 68,847 Hz in realizations 7, 8, 9, 11 and 18, at −120.99 to −122.26 dBc/Hz (11.4 to 15.1 dB over its neighbourhood); in realization 15 the rising edge's strongest bin of the search is another, 24,902 Hz at −123.15 dBc/Hz, 3.7 dB over its own. The levels are the step's of sections 35 to 38.

At the twenty records' mean carrier of 23,999,915.28 Hz, section 31's model of independent timing errors on the rising and falling edges gives a white floor of −120 dBc/Hz at 64.975 ps of period RMS and −140 dBc/Hz at 6.4975 ps. These values supersede the 6.6 ps comparison in sections 32, 39, 40 and 41 and the 0.66 ps comparison in section 32; they are section 42's own values at a mean carrier 0.02 Hz under its.

### The host's records

Realizations 4 and 5 ran on this host as one operating point at a time through the harness's own path (`fine probe`), as sections 40 to 42 ran realizations 1 to 3: 2846 s for realization 4, started at 19:39:15 UTC before the pools were submitted, under a load of 1.4 to 6.3 on 16 cores, and 2804 s for realization 5, started at 20:35:40 UTC, under a load of 1.8 to 9.2; against 3194 to 3248 s for one of the fleet's, where the probes of sections 40 to 42 took 5296 to 5623 s on their hosts. Their decks compose to the digests of `draft-800-a`'s fourth and fifth units (`2e18e885d0627e74` / `0cd3f4199642d551` / `6dd529a2a2ea3ffe` and `e132dd08391f93ba` / `ad203fbf8f53b4e3` / `3cb4ca5e8618970e`). A seeded deck is deterministic (section 20), so the fleet's exports of the same decks are these records'. `fine held draft-800-a` reads realizations 1 to 5, three of them read on other hosts in sections 40 to 42, held to the fleet's exports of their decks, by the SHA-256 of the deck and its outputs: the identity of section 20 over the length of a phase record, which no pool had shown before, on five decks.

### The row's estimator

One spectrum of 986.8 Hz ENBW a record: the row's level and the closed form at the record's own current, the twenty records pooled. Levels in dBc/Hz at +10 kHz.

| Realization | Carrier (Hz) | The row's estimator | Nominal | Record − nominal | Over −130 |
|---|---:|---:|---:|---:|---|
| 1 | 23999915.643 | −117.1576 | −120.00 | +2.84 | yes |
| 2 | 23999915.448 | −124.0262 | −120.00 | −4.03 | yes |
| 3 | 23999915.324 | −119.6664 | −120.01 | +0.34 | yes |
| 4 | 23999915.106 | −128.0889 | −120.00 | −8.09 | yes |
| 5 | 23999915.204 | −118.8970 | −120.00 | +1.11 | yes |
| 6 | 23999915.371 | −115.5748 | −120.01 | +4.43 | yes |
| 7 | 23999915.297 | −116.9791 | −119.99 | +3.01 | yes |
| 8 | 23999915.145 | −123.9727 | −120.01 | −3.96 | yes |
| 9 | 23999915.044 | −119.5436 | −119.99 | +0.45 | yes |
| 10 | 23999915.483 | −125.8016 | −120.00 | −5.80 | yes |
| 11 | 23999914.668 | −129.1368 | −120.00 | −9.14 | yes |
| 12 | 23999915.369 | −118.5467 | −119.99 | +1.45 | yes |
| 13 | 23999915.633 | −117.9238 | −119.99 | +2.07 | yes |
| 14 | 23999915.472 | −121.4587 | −119.99 | −1.46 | yes |
| 15 | 23999915.202 | −126.7312 | −119.98 | −6.75 | yes |
| 16 | 23999915.136 | −120.3786 | −120.00 | −0.37 | yes |
| 17 | 23999915.158 | −118.6817 | −120.00 | +1.32 | yes |
| 18 | 23999915.354 | −123.0077 | −120.00 | −3.00 | yes |
| 19 | 23999915.173 | −129.9678 | −119.99 | −9.98 | yes |
| 20 | 23999915.317 | −119.5441 | −120.01 | +0.46 | yes |

1. **Twenty spectra read the plant at −120.12 ± 0.73 dBc/Hz.** Pooled over the twenty: 0.12 dB under the closed form. The observed scatter of the twenty linear powers gives a first-order standard error of 0.73 dB, computed as `(10/ln(10)) × SD(power) / (√20 × mean(power))`. This estimate does not account for possible correlation between windows. For twenty independent Gaussian-noise periodograms with two degrees of freedom each, the corresponding model gives `(10/ln(10)) / √20` = 0.97 dB. The model also predicts a −2.5 dB bias when single-bin levels are averaged in dB. Under that model the central 95 % of pooled powers range from 0.61 to 1.48 of the true power (−2.1 to +1.7 dB). The observed pooled power is 0.97 of the closed form's. Sections 40 to 42's thirteen pool to −120.55 ± 0.81 dBc/Hz recomputed from their own rows; the seven new records move the pooled level by +0.43 dB, inside the scatter the thirteen already show (−9.98 to +2.84 dB).
2. **The limit rejects the plant in every record.** Each record's level stands over −130 dBc/Hz (`limit_rejects`: `noise.check_phase_noise` on the level; a candidate deck is not an eligible row deck until its sources are calibrated, section 26): by 0.03, 0.9, 1.9, 3.3, 4.2, 6.0, 6.0, 7.0, 8.5, 9.6, 10.3, 10.5, 10.5, 11.1, 11.3, 11.5, 12.1, 12.8, 13.0 and 14.4 dB. Two of them stand within a decibel of the row's limit: realizations 11 and 19, which is why the draft asks for twenty and why the row's level is their pooled power and no single one of them.
3. **Draft qualification remains `incomplete`.** The draft at `e51a57f` requires at least twenty independent spectra around the offset and ENBW ≤ 1 kHz. The `qualified` flag from `noise.phase_ensemble` checks count and ENBW. It is true for these twenty spectra of 986.8 Hz ENBW. All twenty planted decks use shifted windows of stream 5 (`fine_options`). Distinct deck and waveform digests identify the records, but independence at +10 kHz is unverified. The pooled planted control is 9.88 dB above the limit of −130 dBc/Hz. Both DUT rows remain `incomplete`.

### Edge spectra at four offsets

For each record, the mean of the two edges (phase) and half their distance (pulse width) average four 10,000-cycle periodograms in linear power. The rising-edge column uses the first of those 10,000-cycle windows. The table shows the seven new records and the levels of all twenty pooled in linear power. The pooled levels use the standard error of the linear powers, converted to dB by first-order propagation, `(10/ln(10)) × SEM(power) / mean(power)`. The pooled difference compares the pooled measured and nominal levels. The mean per-record difference averages the individual differences in dB and uses their dB-domain standard error. The offsets are +10 / 30 / 100 / 1000 kHz and the levels are in dBc/Hz.

| Unit | Nominal | Mean of the two edges (4 segments) | Rising edge (segment 1) | Half their distance (4 segments) |
|---|---|---|---|---|
| `phase_plant800_m120_r04` | −120.00 / −129.55 / −140.00 / −160.00 | −118.53 / −127.86 / −142.78 / −165.63 | −121.36 / −135.84 / −142.32 / −170.07 | −130.78 / −144.54 / −147.41 / −170.47 |
| `phase_plant800_m120_r05` | −120.00 / −129.55 / −140.00 / −160.00 | −120.22 / −129.82 / −139.74 / −164.58 | −114.70 / −129.65 / −139.51 / −165.39 | −134.56 / −139.57 / −149.87 / −169.34 |
| `phase_plant800_m120_r06` | −120.01 / −129.55 / −140.01 / −160.01 | −120.61 / −131.70 / −135.94 / −162.16 | −119.11 / −127.05 / −134.01 / −158.29 | −133.13 / −138.17 / −147.73 / −168.96 |
| `phase_plant800_m120_r07` | −119.99 / −129.53 / −139.99 / −159.99 | −115.56 / −129.54 / −138.86 / −161.69 | −112.68 / −126.52 / −136.50 / −164.91 | −131.64 / −140.43 / −150.25 / −167.81 |
| `phase_plant800_m120_r08` | −120.01 / −129.55 / −140.01 / −160.01 | −117.94 / −133.22 / −142.46 / −162.39 | −115.58 / −141.00 / −136.47 / −156.83 | −133.44 / −138.70 / −147.36 / −167.19 |
| `phase_plant800_m120_r09` | −119.99 / −129.53 / −139.99 / −159.99 | −118.52 / −132.33 / −140.63 / −160.17 | −115.63 / −126.22 / −135.55 / −160.05 | −130.26 / −139.16 / −151.65 / −169.26 |
| `phase_plant800_m120_r10` | −120.00 / −129.55 / −140.00 / −160.00 | −119.66 / −129.85 / −139.68 / −165.27 | −118.30 / −128.47 / −134.99 / −166.41 | −134.78 / −139.30 / −148.87 / −169.15 |
| pooled, the twenty | −120.00 / −129.54 / −140.00 / −160.00 | −118.63 ± 0.46 / −129.25 ± 0.55 / −139.12 ± 0.47 / −159.12 ± 0.63 | −116.59 ± 0.70 / −127.70 ± 0.88 / −138.38 ± 0.70 / −157.99 ± 0.92 | −132.43 ± 0.47 / −139.73 ± 0.34 / −148.98 ± 0.46 / −168.05 ± 0.49 |
| Pooled level − pooled nominal | | +1.37 / +0.29 / +0.88 / +0.88 | +3.41 / +1.84 / +1.62 / +2.01 | |
| Mean per-record difference | | +0.81 ± 0.54 / −0.54 ± 0.67 / +0.46 ± 0.43 / −0.15 ± 0.72 | +1.98 ± 0.91 / −0.71 ± 1.34 / −0.04 ± 1.12 / −0.35 ± 1.19 | |

1. **At +10 kHz the mean per-record difference is +0.81 ± 0.54 dB** for the mean of the two edges. At +30 and +100 kHz it is −0.54 ± 0.67 and +0.46 ± 0.43 dB. At all three offsets both differences are within ±1.5 dB. The single-periodogram rising-edge bin and the row's own bin each have two degrees of freedom for Gaussian noise. Averaging four independent periodograms gives eight degrees of freedom per phase or pulse-width bin under the same assumption. At +10 kHz the first-segment rising edge is +7.31 dB above nominal for realization 7 and +0.90 dB above nominal for realization 6. At +1 MHz the pooled difference is +0.88 dB, within ±1.5 dB, and the mean per-record difference is −0.15 ± 0.72 dB, with 10 of the twenty records above the plant. Over the 600 kHz to 1.8 MHz band the mean per-record difference is +0.31 ± 0.04 dB. The source-free deck's reading extends to 200 kHz (section 35).
2. **A tenth of the plant reaches the clock as pulse width, as at `T/400`:** half the distance of the edges reads −132.43 ± 0.47 dBc/Hz at +10 kHz, 12.4 dB under the plant, and 10.2, 9.0 and 8.1 dB under it at the other offsets. The row's quantity, the mean of the two edges, is not moved by it.

### The bands, 80 segments

The measured and nominal levels in each band pool the twenty records in linear power. The measured levels use first-order standard errors in dB calculated from the scatter of the linear powers. The residual column gives the arithmetic mean and dB-domain standard error of the per-record differences between the mean of the two edges and the closed form at each record's current. Levels are in dBc/Hz.

| Band | Rising edge | Falling edge | Mean of the two edges | Half their distance | Pooled nominal | Mean per-record difference | Per record |
|---|---:|---:|---:|---:|---:|---:|---|
| 7 to 20 kHz | −119.54 ± 0.31 | −120.52 ± 0.26 | −120.22 ± 0.28 | −133.12 ± 0.30 | −121.18 | **+0.80 ± 0.27** | +1.60, +1.22, +1.31, +1.13, −0.40, −0.24, +2.67, +0.28, +1.35, −0.74, −0.45, −0.91, +3.26, +0.81, +1.34, −0.65, +0.88, −0.31, +2.22, +1.58 |
| 20 to 60 kHz | −129.69 ± 0.16 | −130.57 ± 0.17 | −130.51 ± 0.16 | −140.67 ± 0.24 | −130.70 | **+0.13 ± 0.17** | +1.25, +0.97, +0.77, −0.29, +0.45, −0.69, −0.38, −0.72, +0.64, +0.27, +0.50, −0.02, +0.47, −1.07, +0.93, +0.84, −1.78, −0.09, +0.12, +0.41 |
| 60 to 200 kHz | −134.95 ± 0.11 | −132.86 ± 0.09 | −139.54 ± 0.14 | −135.11 ± 0.03 | −140.74 | +1.16 ± 0.15 | −0.36, +0.85, +1.08, +1.25, +0.14, +1.83, +0.96, +1.39, +1.85, +1.87, +1.56, +1.06, +1.96, +1.03, +2.07, +1.30, +1.45, +1.00, +0.65, +0.18 |
| 200 to 600 kHz | −149.43 ± 0.07 | −150.63 ± 0.08 | −150.47 ± 0.07 | −159.78 ± 0.08 | −150.79 | +0.31 ± 0.07 | −0.35, +0.53, +0.09, +0.21, +0.31, +0.51, +0.09, +0.55, +0.19, −0.04, +0.03, +0.32, −0.13, +0.40, +0.31, +0.49, +0.65, +0.98, +0.27, +0.80 |
| 600 kHz to 1.8 MHz | −159.05 ± 0.05 | −159.92 ± 0.04 | −160.02 ± 0.04 | −168.68 ± 0.04 | −160.33 | +0.31 ± 0.04 | −0.04, +0.35, +0.33, −0.04, +0.07, +0.07, +0.32, +0.25, +0.68, +0.30, +0.59, +0.33, +0.21, +0.13, +0.41, +0.54, +0.47, +0.33, +0.42, +0.43 |

1. **In the row's band the flow reads the draft's plant to +0.80 ± 0.27 dB** from 7 to 20 kHz and +0.13 ± 0.17 dB from 20 to 60 kHz: within the ±1.5 dB of section 13, over 80 segments that hold an estimated 293 and 879 independent bins (`plant_noise.independent`: the band's width over the Hann window's equivalent noise bandwidth, times the segments; an estimate from the window, not a measured count, and the errors quoted here are from the scatter of the records instead). The twenty records' values (−0.91 to +3.26 dB) scatter about their mean with 1.19 dB of standard deviation, as twenty such values do.
2. **The candidate without a source is out of the plant's way at this step.** The source-free `T/800` deck reads −163.55, −156.24 and −153.61 dBc/Hz in the band over the row's length (−156.21 dBc/Hz pooled in power over the reference's first three windows, section 37), 35 dB under the plant and 20 dB under the −136.59 the deck reads at `T/400` (section 39): added to the plant in power it gives +0.00 dB, and the twenty records read +0.80 ± 0.27.
3. **In the band of the line the records read the plant and the line together.** The line stands at 67 to 69 kHz at −119.96 to −122.28 dBc/Hz on the rising edge and −117.54 to −118.93 on the falling; subtracting the pooled nominal power from the pooled power of the mean of the two edges leaves 0.32 times the plant's power in that band (−145.7 dBc/Hz). The mean per-record difference is +1.16 ± 0.15 dB. At `T/400` the line stood at 172.8 kHz at −104.9 dBc/Hz and the band read +19.47 ± 0.08 dB over the plant.
4. **The mean of the two edges reads the plant and each edge alone reads it too**: in the two lowest bands the rising edge stands 1.64 and 1.01 dB over it and the falling edge 0.65 and 0.13, and their half-distance 11.9 and 10.0 dB under it. The pulse width carries a tenth of the plant and the phase all of it.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Outcome |
|---|---|---|---|---:|---|---|
| `draft-800-a` | `klt-sim-2136786c0839` | `simlong` | m6i.4xlarge | 5 | 20:26:33 | 3428 s |
| `draft-800-b` | `klt-sim-5064be08ae5d` | `simlong` | m6i.4xlarge | 5 | 20:03:29 | 3269 s |
| `fine probe phase_plant800_m120_r04` | — | local (`klt sim --backend local`) | `loom-crew-10` | 1 | 19:39:15 | 2846 s |
| `fine probe phase_plant800_m120_r05` | — | local (`klt sim --backend local`) | `loom-crew-10` | 1 | 20:35:40 | 2804 s |
| `draft-800-a` | `klt-sim-a6c7c5a4a48a` | `simlong` | — | 5 | 20:11:25 | `batch_no_capacity` at six asks, 20:21:48 |
| `draft-800-a` | `klt-sim-5abfadbe0082` | `simlong` | — | 5 | 20:01:00 | `batch_no_capacity` at six asks, 20:11:25 |
| `draft-800-a` | `klt-sim-749e06a8a44b` | `simlong` | — | 5 | 19:50:31 | `batch_no_capacity` at six asks, 20:01:00 |
| `draft-800-a` | `klt-sim-87781b076801` | `simlong` | — | 5 | 19:39:07 | `batch_no_capacity` at six asks, 19:49:30 |
| `draft-800-b` | `klt-sim-b19d03e96d8a` | `simlong` | — | 5 | 19:50:31 | `batch_no_capacity` at six asks, 20:01:00 |
| `draft-800-b` | `klt-sim-b710fecd9c2a` | `simlong` | — | 5 | 19:39:07 | `batch_no_capacity` at six asks, 19:49:30 |

1. The two requests were submitted a first time at 19:39:07 UTC, each under `--wait-for-capacity 600`, and refused `batch_no_capacity` at six asks each (`klt-sim-87781b076801` for `draft-800-a`, `klt-sim-b710fecd9c2a` for `draft-800-b`), to 19:49:30; a second time at 19:50:31, refused at six asks each (`klt-sim-749e06a8a44b`, `klt-sim-b19d03e96d8a`), to 20:01:00; and a third at 20:01:00: `draft-800-b` was refused once (`batch_no_capacity`: 64 vCPU running and 160 in flight, 0 vCPU left) and admitted at its second ask, at 20:03:29; `draft-800-a` (`klt-sim-5abfadbe0082`) was refused at six asks, to 20:11:25. Submitted a fourth time at 20:11:25, `draft-800-a` was refused at six asks (`klt-sim-a6c7c5a4a48a`, to 20:21:48); a fifth, at 20:21:48, it was refused three times and admitted at its fourth ask, at 20:26:33. At the refusals by the shared budget 48 to 96 vCPU were running and 128 to 192 in flight against the 224 vCPU budget; at those by the `simlong` slice's, 32 vCPU were already running in the slice with 32 more in flight, against its 64. `klt sim --list-jobs` read 80 vCPU in use and 224 reserved by 7 launch reservations at 19:38 UTC, the oldest 41 h 31 min old, and 96 in use and 128 reserved by 4 at 19:58. Nothing of this record is in flight or queued.
2. `draft-800-b`'s five units took 3194 to 3248 s each on the m6i.4xlarge (8 physical cores, Xeon Platinum 8375C), against section 40's 3172 to 3258 s and section 42's 3222 to 3239 s for the same instance type. All five `pass`; the worker's engine is ngspice-47, its PDK revision matched the pin (`open_pdks f6eeac7d`, `require_pdk_match`), and the decks compose to the digests the fleet ran. `draft-800-a`'s five units took 3238 to 3409 s in `klt-sim-2136786c0839` and pass, and the pool's decks compose to the digests of the host records' decks.
3. Realizations 4 and 5 ran on this host through the harness's own path, as sections 35 to 37 and 40 to 42 ran theirs: 2846 and 2804 s for the two records under the loads above, against 3194 to 3248 s for one of the fleet's. Their decks compose to the digests of `draft-800-a`'s fourth and fifth units, which the fleet ran in `klt-sim-2136786c0839`. `fine held draft-800-b` reads the pool's five units held to their rows by deck and outputs, and `fine held phase_plant800_m120_r04` and `fine held phase_plant800_m120_r05` each probe's own run held to its row. `fine held draft-800-a` reads realizations 1 to 5 held to the fleet's exports.

### What this makes of the flow

1. **The pooled control exceeds the limit.** Realizations 4 and 5, read on this host, and 6 to 10, from the pool the fleet admitted, stand −8.09 to +4.43 dB from the closed form in their row's bins and −0.74 to +2.67 dB from it over their segments in the band the row reads; the twenty pool to −120.12 ± 0.73 dBc/Hz in the bin and +0.80 ± 0.27 dB in the band, and every record exceeds the limit. The pooled level is 9.88 dB above the limit of −130 dBc/Hz.
2. **The single-bin estimates show more scatter than the band averages.** The twenty spectra stand −9.98 to +4.43 dB from the plant and two of them within a decibel of the row's limit, while the same records over the same length read the plant to +0.80 ± 0.27 dB in the band and to 1.16 at most in any band. At +10 kHz the observed record-to-record scatter gives 0.73 dB first-order standard error. The independent-periodogram model predicts 0.97 dB.
3. **What a record costs at the row's step.** A phase record with the plant alone takes 3194 to 3248 s at `T/800` on the fleet's m6i.4xlarge (section 40: 3172 to 3258 s; section 42: 3222 to 3239 s; `draft-800-a`: 3238 to 3409 s) and 2846 and 2804 s on this host, inside the fleet's 7000 s unit bound either way. With the 48 sources at 78 to 86 s a source (section 39) the every-source record is about 7300 s and over it, as sections 39 to 42 priced it: the row's own records are still refused by the ceiling, and a unit of that length is a two-and-a-half-hour Spot job.
4. **A record read on a host is the fleet's own for the same deck, over the length of a phase record.** Realizations 1 to 5 ran on four hosts, as single decks through `klt sim`'s local backend, and again as the five units of `draft-800-a` on an m6i.4xlarge; `fine held draft-800-a` reads each deck and its two outputs the same by SHA-256. Section 20 showed this identity on a jitter record; the ten units of the two pools read it of themselves.

### What remains

This list replaces that of section 42.

1. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (section 39); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
2. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources.
3. Section 41's item 3 under the band of the line states the part of the band's mean that is not the plant as 0.25 of the plant's own power. Its own band mean there, +1.17 ± 0.31 dB over the plant, gives 0.33, as section 40 has it; the level it states, −145.6 dBc/Hz, stands.
4. Establish independence at +10 kHz for the twenty shifted windows or repeat the control with independent realizations.
5. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows stay `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, attach the completed pool jobs and run the two local probes. The submission attempts above are historical. Hold the pools' and the probes' exports to their rows, then compare the regenerated rows with each committed table. The `unit_s` column records wall time and can vary on a rerun, so the first table's comparison omits it.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
mkdir -p "$record/_build"
scratch=$(mktemp -d "$record/_build/reproduce-43.XXXXXX")
python3 "$record/draft_plant.py" fine compose draft-800-a draft-800-b   # each request dry-runs valid
python3 "$record/draft_plant.py" fine read draft-800-b klt-sim-5064be08ae5d --workers 2 > "$scratch/fleet.csv"   # attaches the finished job; nothing is launched
python3 "$record/draft_plant.py" fine read draft-800-a klt-sim-2136786c0839 --workers 2 > "$scratch/fleet-a.csv"   # its five rows are the host records', already in the table
python3 "$record/draft_plant.py" fine held draft-800-a
python3 "$record/draft_plant.py" fine probe phase_plant800_m120_r04 > "$scratch/probe4.csv"
python3 "$record/draft_plant.py" fine probe phase_plant800_m120_r05 > "$scratch/probe5.csv"
python3 "$record/draft_plant.py" fine held draft-800-b
python3 "$record/draft_plant.py" fine held phase_plant800_m120_r04
python3 "$record/draft_plant.py" fine held phase_plant800_m120_r05
python3 "$record/draft_plant.py" fine edges 2 > "$scratch/edges.csv"
units='^phase_plant800_m120_r(04|05|0[6-9]|10),'
grep -E "$units" "$record/draft-plant-800-20261225.csv" | cut -d, -f1,2,4- | LC_ALL=C sort > "$scratch/archived-rows.csv"
grep -hE "$units" "$scratch/fleet.csv" "$scratch/probe4.csv" "$scratch/probe5.csv" | cut -d, -f1,2,4- | LC_ALL=C sort > "$scratch/reproduced-rows.csv"
diff -u "$scratch/archived-rows.csv" "$scratch/reproduced-rows.csv"
grep -E "$units" "$record/draft-plant-800-edges-20261225.csv" | LC_ALL=C sort > "$scratch/archived-edges.csv"
grep -E "$units" "$scratch/edges.csv" | LC_ALL=C sort > "$scratch/reproduced-edges.csv"
diff -u "$scratch/archived-edges.csv" "$scratch/reproduced-edges.csv"
python3 "$record/draft_plant.py" fine summary
cd sim/tests
python3 -m unittest test_noise.DraftPlantFine test_noise.DraftPlantFineRest test_noise.DraftPlantFinePool test_noise.DraftPlantFineTwenty
```

## 44. The twenty shifted windows are independent at +10 kHz: each record's coefficient is the quadrature half of the plant's two sidebands at its window, the pairs scatter to zero, and the row's check rejects the pooled control — 2026-12-26

**The twenty records of the planted control are independent spectra at +10 kHz, and the row's check rejects their pooled level.** Section 43 read the draft's −120 plant in twenty records at `T/800` that differ in one thing alone, the shift of the plant's stream, and left their independence unverified. Read through the estimator's own demodulation (`noise.phase_segments`, the record `noise.phase_noise` reads), the complex coefficient of the row's segment at +10 kHz, whose squared magnitude is the record's spectrum, pairs to R = −0.0139 + 0.0153i over the 190 pairs: |R| = 0.0207 against the 0.1256 that independent windows exceed in 5 % of the cases. At +10 kHz and six bins of the segment, four apart and bin 15 left out beside the offset, further than the squared Hann window's spectrum reaches, so each bin's coefficient is an independent spectrum's, |R| = 0.0090 against 0.0475. The twenty single-bin powers scatter with a coefficient of variation of 0.757, where independent spectra of two degrees of freedom scatter 0.65 to 1.39, and their lag-1 correlation in the order of the shifts is +0.134, against a null of −0.40 to +0.36. With the count and the bandwidth of section 43 and the independence shown here the estimator is qualified on the twenty: the pooled level is −120.12 dBc/Hz, 9.88 dB over the limit, and the row's check on the pooled level is `fail`. The draft's planted control, `Sφ = 2e-12 rad²/Hz`, is rejected by the row's check on the candidate at the step of its records. Both DUT rows remain `incomplete`.

**Each record's coefficient is the quadrature half of the plant's two sidebands at its window.** The plant's own sequence, read as the estimator reads a record (mixed at the record's carrier, through the decimator's four poles and its decimation, the first 22 samples dropped and the next 152 the segment), gives at +10 kHz the coefficient of its upper sideband and that of its lower one; a carrier's phase at an offset is half the difference of the two, where their mean is its amplitude. The twenty records' coefficients stand at a coherence of 0.9732 with that difference at the same windows, 0.9386 to 0.9827 at the six bins, and their ratio to it is one complex factor: 0.0466 in magnitude and −3.2 ± 19.1 degrees in phase over the twenty. Fitted on the two sidebands with weights of their own, the lower's stands 0.957 to 1.225 times the upper's and the fit's coherence is 0.8962 to 0.9978. With the upper sideband alone the coherence is 0.7026: half the power, the half the closed form counts as phase (`noise.planted_phase_psd`).

**In the plant's stream the windows pair to zero as well.** The stream is dense and the engine counts a sine's turns in 32 bits, so a record can read it to the index 1,349,303,771 (`noise.check_held_reach`): 26 windows a `REALIZATION_STRIDE` apart, the twenty and six more to the reach, pair to |R| = 0.0167 at the offset (325 pairs, bound 0.0960) and 0.0247 at the seven frequencies (bound 0.0363), and 160 disjoint windows over the reach pair to 0.0028 (12,720 pairs, bound 0.0153) and 0.0030 (bound 0.0058); by lag every one is within its bound (the stride's largest 0.0510 against 0.1335, the lattice's 0.0542 against 0.0624). The sequence is white where the row reads it: the upper sideband's pooled level stands within 2 dB of the sequence's own PSD through the poles at every frequency read (−95.79 against −93.87 dB at +10 kHz over the stride, −95.40 over the lattice, and within 1 dB at the bins), and the pair stands 2.1 to 4.4 dB over the upper sideband, where two sidebands give 3.01.

**Two controls read as they should.** Realization 1's window moved 100,000 holds on (31 µs, a 48th of its length) stands at a coherence of 1.0000 with it at every frequency. The first stream, whose lines stand about as far apart as the row's bin (section 27), read at the twenty shifts, pairs to |R| = 0.1039 at the seven frequencies against the 0.0475 bound and 0.3336 at lag 1 against 0.1501: dependent, where the plant's stream reads 0.0247 and 0.0435.

Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800`, `trtol` 1/16, the dense streams and 800 exported samples per period, over the length of a phase record: section 40's deck. Nothing of sections 40 to 43 is changed. The four pools are attached to `loom-crew-9` as the fleet ran them, and the twenty rows of [shifted-windows-records-20261226.csv](shifted-windows-records-20261226.csv) carry, beside the coefficients, the estimator's level, carrier and bandwidth of each record, equal to the fine table's to the printed digit: the refactored estimator (`noise.phase_segments` and `noise._read_spectrum`, which `noise.phase_noise` now reads through) is the recorded one. The 207 windows of the plant's stream and of the two controls are [shifted-windows-stream-20261226.csv](shifted-windows-stream-20261226.csv), each read on `loom-crew-9` in about 10 s. `shifted_windows.py summary` prints everything below.

### The control

The twenty realizations of section 40, `phase_plant800_m120_r01` to `r20`, as the four pools ran them: `draft-800-a` (`klt-sim-2136786c0839`), `draft-800-b` (`klt-sim-5064be08ae5d`), `draft-800-c` (`klt-sim-e4fa8f557d2d`) and `draft-800-d` (`klt-sim-850d44f9ea41`). Each record is demodulated as `noise.phase_noise` demodulates it, and the segment the row reads is kept before the window: its coefficients at +10 kHz and at the bins 7, 11, 19, 23, 27 and 31 of the 152, 4.61 to 20.39 kHz. The power of a coefficient is the spectrum the row would read at its frequency, before the two filter responses the estimator divides back out. The plant's stream is read at each record's carrier and first exported time, and at the other windows of the stream table at the nominal carrier and the export's nominal start. A window of the stream is the quadrature pair of its two sidebands (`quadrature_pair`), the quantity a record's coefficient is; the table carries the two sidebands beside it.

`pair_correlation` pools `Z_i conj(Z_j)` over every pair of windows and every frequency, each frequency by its own mean power. For independent windows of two degrees of freedom a spectrum, its real and imaginary parts each scatter with the standard deviation `1 / sqrt(2 × pairs × frequencies)`, and the two lie outside `CHI2_95` standard deviations in 5 % of the cases. `power_statistics` reads the scatter of the single-bin powers and their lag-1 correlation in the order of the shifts; `cv_interval` and `lag_interval` are the nulls of both for independent exponential powers, from 100,000 seeded draws. `two_sidebands` fits a record's coefficients on the two sidebands of its windows.

### The records

The row's level of each record, its power at +10 kHz over the twenty's mean, and its coefficient over the quadrature pair of the stream at the same window: one complex factor if the record's coefficient is the plant's own.

| Unit | The row's estimator (dBc/Hz) | Power / the twenty's mean | |record / pair| | arg(record / pair) |
|---|---:|---:|---:|---:|
| `phase_plant800_m120_r01` | −117.1576 | 1.980 | 0.0431 | +2.2 |
| `phase_plant800_m120_r02` | −124.0262 | 0.407 | 0.0290 | +13.7 |
| `phase_plant800_m120_r03` | −119.6664 | 1.111 | 0.0404 | −12.3 |
| `phase_plant800_m120_r04` | −128.0889 | 0.160 | 0.0248 | +13.7 |
| `phase_plant800_m120_r05` | −118.8970 | 1.327 | 0.0537 | −11.9 |
| `phase_plant800_m120_r06` | −115.5748 | 2.851 | 0.0405 | −11.8 |
| `phase_plant800_m120_r07` | −116.9791 | 2.063 | 0.0443 | +4.7 |
| `phase_plant800_m120_r08` | −123.9727 | 0.412 | 0.0442 | −19.4 |
| `phase_plant800_m120_r09` | −119.5436 | 1.143 | 0.0443 | −11.8 |
| `phase_plant800_m120_r10` | −125.8016 | 0.271 | 0.0378 | +5.1 |
| `phase_plant800_m120_r11` | −129.1368 | 0.126 | 0.1268 | −58.8 |
| `phase_plant800_m120_r12` | −118.5467 | 1.438 | 0.0382 | −3.1 |
| `phase_plant800_m120_r13` | −117.9238 | 1.660 | 0.0337 | −17.7 |
| `phase_plant800_m120_r14` | −121.4587 | 0.735 | 0.0354 | −0.8 |
| `phase_plant800_m120_r15` | −126.7312 | 0.218 | 0.0879 | +36.7 |
| `phase_plant800_m120_r16` | −120.3786 | 0.943 | 0.0412 | +7.5 |
| `phase_plant800_m120_r17` | −118.6817 | 1.394 | 0.0413 | +3.0 |
| `phase_plant800_m120_r18` | −123.0077 | 0.515 | 0.0381 | −19.3 |
| `phase_plant800_m120_r19` | −129.9678 | 0.104 | 0.0449 | +13.8 |
| `phase_plant800_m120_r20` | −119.5441 | 1.143 | 0.0428 | +3.2 |
| the twenty | −120.12 pooled | 1.000 | 0.0466 | −3.2 ± 19.1 |

Eighteen of the twenty stand 0.0248 to 0.0537 times the pair, within ±20 degrees of one phase; realizations 11 and 15, the two lowest powers, stand 0.1268 and 0.0879 times it. Their levels, the carriers and the windows are section 43's.

### The pairs

| Set | Windows | Pairs | R at the offset | \|R\| | Bound | R at seven frequencies | \|R\| | Bound | CV of the powers | Lag-1 |
|---|---:|---:|---|---:|---:|---|---:|---:|---:|---:|
| the twenty records | 20 | 190 | −0.0139 +0.0153i | 0.0207 | 0.1256 | +0.0088 −0.0019i | 0.0090 | 0.0475 | 0.757 | +0.134 |
| the stream's windows a stride apart | 26 | 325 | +0.0017 +0.0166i | 0.0167 | 0.0960 | +0.0153 −0.0194i | 0.0247 | 0.0363 | 0.780 | +0.131 |
| the stream's disjoint windows over its reach | 160 | 12,720 | −0.0022 +0.0018i | 0.0028 | 0.0153 | −0.0029 +0.0007i | 0.0030 | 0.0058 | 1.141 | +0.057 |
| the first stream at the twenty shifts | 20 | 190 | −0.0507 −0.0756i | 0.0910 | 0.1256 | +0.0598 −0.0849i | 0.1039 | 0.0475 | 1.072 | +0.174 |

1. **The twenty records pair to zero.** At +10 kHz |R| = 0.0207 against the 0.1256 bound, at the seven frequencies 0.0090 against 0.0475, by lag 0.0845 at most against 0.1501. Their powers scatter as two-degree-of-freedom spectra of independent windows do (CV 0.757 in 0.65 to 1.39; lag-1 +0.134 in −0.40 to +0.36).
2. **The plant's stream pairs to zero at the stride and over its reach.** The 26 windows a stride apart read 0.0247 at seven frequencies against 0.0363, the 160 disjoint windows 0.0030 against 0.0058, where a bound is 2.45 standard deviations: a correlation between two windows of the stream is below 0.0058 in magnitude at +10 kHz and the six bins, at the 95 % contour.
3. **The first stream does not pair to zero.** At the twenty shifts the first stream reads 0.1039 against 0.0475 and 0.3336 at lag 1 against 0.1501: the test reads the dependence a stream of resolved lines carries between shifted windows, which is why the dense streams were made (section 27), and reads none in the plant's.

### Where the records came from

| Job | Id | Attached (UTC) | Units | Sealed |
|---|---|---|---:|---|
| `draft-800-a` | `klt-sim-2136786c0839` | 22:56:22 | 5 | all five `pass` |
| `draft-800-b` | `klt-sim-5064be08ae5d` | 22:54:20 | 5 | all five `pass` |
| `draft-800-c` | `klt-sim-e4fa8f557d2d` | 22:59:44 | 5 | all five `pass` |
| `draft-800-d` | `klt-sim-850d44f9ea41` | 22:58:49 | 5 | all five `pass` |

1. The four pools were attached to `loom-crew-9` with `klt sim --attach` through `noise.klt_sim`, which seals each report (`noise.seal_report`); nothing was launched. The twenty decks compose to the digests of section 40's table (`draft_plant.py fine compose`), and the sealed manifests hold the `jit.txt` of each unit to its `unit.json`.
2. The twenty records were read in four processes, about 5 minutes a record; the 207 windows of the stream in six, about 10 s a window.

### What this makes of the flow

1. **The draft's planted control is qualified and rejected on the candidate.** Count (twenty), bandwidth (986.8 Hz ENBW) and independence are met, so `noise.phase_ensemble`'s `qualified` stands on the three, and `noise.check_phase_noise` on the pooled level is `fail`: −120.12 dBc/Hz, 9.88 dB over −130. Every record is over the limit (section 43). The row's check rejects a phase noise it should reject, at the step of its own records.
2. **The flow's reading at +10 kHz is the plant's, through the candidate.** A record's coefficient is the quadrature half of the plant's two sidebands in its window to a coherence of 0.97, through the engine's sequence, the candidate and the estimator: the demodulator reads the plant's content at the carrier's two sides and nothing else above a coherence of 0.97.
3. **What the independence is worth to the row.** The pooled level's scatter is its own: 0.73 dB from the twenty powers, 0.97 dB from two degrees of freedom each, and a correlation of 0.0058 between any two windows would widen the second by less than 6 %.

### What remains

This list replaces that of section 43.

1. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (section 39); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
2. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources.
3. Section 41's item 3 under the band of the line states the part of the band's mean that is not the plant as 0.25 of the plant's own power. Its own band mean there, +1.17 ± 0.31 dB over the plant, gives 0.33, as section 40 has it and section 42's item 4 notes; the level it states, −145.6 dBc/Hz, stands.
4. What the two lowest records carry beside the plant: realizations 11 and 15 stand 0.1268 and 0.0879 times the stream's pair where eighteen stand 0.0248 to 0.0537, a component about 10 dB under the plant's mean in their windows that this section does not name; the deck's own reading stands 24 dB or more under both.
5. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`.
From the root of a fresh checkout, compose the four pools, attach the
finished jobs (nothing is launched), read the twenty records and the 207
windows, and compare the regenerated tables with the committed ones. The
stream's tables carry no wall time, so the comparison is exact.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
mkdir -p "$record/_build"
scratch=$(mktemp -d "$record/_build/reproduce-44.XXXXXX")
python3 "$record/draft_plant.py" fine compose draft-800-a draft-800-b draft-800-c draft-800-d
for pair in "draft-800-a klt-sim-2136786c0839" "draft-800-b klt-sim-5064be08ae5d" "draft-800-c klt-sim-e4fa8f557d2d" "draft-800-d klt-sim-850d44f9ea41"; do
  set -- $pair
  klt sim "$record/_build/fleet/draft/$1/decks/batch.json" -o "$record/_build/fleet/draft/$1/run" --backend batch --attach "$2" --format json > /dev/null
done
python3 "$record/shifted_windows.py" records --workers 4 > "$scratch/records.csv"
python3 "$record/shifted_windows.py" stream --workers 4 > "$scratch/stream.csv"
diff -u "$record/shifted-windows-records-20261226.csv" "$scratch/records.csv"
diff -u "$record/shifted-windows-stream-20261226.csv" "$scratch/stream.csv"
python3 "$record/shifted_windows.py" summary
cd sim/tests
python3 -m unittest test_noise.ShiftedWindows test_noise.PhaseNoiseControls
```

## 45. What the two lowest records carry beside the plant: its amplitude half, an eleventh of its phase half and a quarter turn from it, in every one of the twenty records — 2026-12-27

**Realizations 11 and 15 carry the plant's amplitude half, at the factor it has in the other eighteen.** Section 44 read each record's coefficient at +10 kHz as the quadrature half of the plant's two sidebands at its window and left open what the two lowest records carry beside it: 0.1268 and 0.0879 times that half where eighteen stand 0.0248 to 0.0537, "a component about 10 dB under the plant's mean" that it did not name. Read on the two halves of the same sidebands at once, the quadrature half (the upper less the lower, the phase of a carrier) and the in-phase half (their sum, its amplitude), every record is two complex factors of the plant's own sequence: **the phase half at 0.0404 and the amplitude half at 0.0111, −11.19 ± 0.09 dB under the first and +85.5 ± 0.5 degrees from it** (jackknife over the twenty). What the two leave is 0.26 % of the records' mean power at +10 kHz (coherence 0.9987) and 0.08 to 0.91 % at the six bins of section 44, where the phase half alone leaves 3.4 to 11.9 % and halves that are not the records' leave 71 to 98 %. In realizations 11 and 15 the plant's phase half is at its two lowest draws (0.013 and 0.046 of the mean power) and its amplitude half is not (0.127 and 0.118): their coefficients are the amplitude half's, and what is left of them is 0.44 and 0.11 %. **The deck's own reading is not what they carry**: the source-free `T/800` deck reads −153.61 dBc/Hz at its highest in six windows (section 37), 20.7 dB under the amplitude half's −132.88 pooled.

**The amplitude half follows the phase half's law.** Over the offset and the six bins, 4.61 to 20.39 kHz, the phase factor times the frequency stands at 402.0 to 407.2 and the amplitude factor's at 100.6 to 135.6: both fall as `1/Δf`, the closed form's law for the plant's phase, and the amplitude factor stands −12.03 to −9.55 dB under the phase factor at +84.3 to +92.7 degrees from it. A static conversion of amplitude into timing, an offset threshold in the buffer such as section 43 reads in the pulse width, stands at 0 or 180 degrees from the amplitude; a quarter turn is what the integral of a frequency modulation is from the modulation. The reading the two factors admit, recorded as a hypothesis: the plant's in-phase component moves the amplitude of the oscillation, the amplitude moves the frequency through the sustaining stage, and the integral of that is a phase noise of the same `1/Δf` law a quarter turn from the amplitude's. Nothing here computes that conversion; the two factors are what the records read.

**Section 44's two-sideband fit is corrected.** `two_sidebands` paired the Gram matrix `Σ a_i conj(a_j)` with the right-hand side `Σ y conj(a_i)`, two conjugations that do not make the normal equations, and solved a system that is not the least-squares fit: its weights kept 0.5 to 85 % of the records' power where the least-squares ones keep 0.08 to 0.91 %, and the coherence it reported, 0.8962 to 0.9978, was that fit's. Corrected, the lower sideband's weight stands 0.951 to 1.029 times the upper's (section 44 recorded 0.957 to 1.225) at a coherence of 0.9954 to 0.9996. The ratio is the fit's own and the conclusion it carried stands with more margin. Nothing else in section 44 reads that function: the independence, the coherence with the quadrature pair and the controls are `agreement`'s and `pair_correlation`'s, which are correct.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800`, `trtol` 1/16, the dense streams and 800 exported samples per period, over the length of a phase record: the twenty records of sections 40 to 44 as the four pools ran them, and nothing is run here. The two tables of section 44 are read as they stand: each record's coefficient at +10 kHz and the six bins ([shifted-windows-records-20261226.csv](shifted-windows-records-20261226.csv)), and the plant's stream at the same windows with its two sidebands ([shifted-windows-stream-20261226.csv](shifted-windows-stream-20261226.csv)). This section appends [two-halves-records-20261227.csv](two-halves-records-20261227.csv) and [two-halves-bins-20261227.csv](two-halves-bins-20261227.csv); `two_halves.py summary` prints everything below.

### The control

Each record's coefficient at a frequency is fitted on the two halves of the plant's stream at its window: `found ~ p × (upper − lower) + a × (upper + lower)`, the complex weights of least squares (`two_halves.least_squares`, the normal equations `Σ conj(c_i) c_j w = Σ conj(c_i) y`), over the twenty records at a time. `p` is the phase factor and `a` the amplitude factor; the fit's value of a record is the two halves through them, and its rest is the record less that. A share is a power over the twenty's mean record power. The level of a component in a record is the record's own `l_dbc_hz` moved by its share of the record's power; the pooled level of a component is the pooled `l_dbc_hz` of section 43, −120.12 dBc/Hz, moved by its share of the mean power. The phase factor times the frequency is the closed form's invariant: a phase PSD that falls as `1/Δf²` is a factor that falls as `1/Δf`. Two controls fit the records on halves that are not theirs: the stream's first twenty disjoint windows of the lattice (`p000` to `p019`), and the halves of the bin three on from each frequency's. A fit of two complex factors on twenty complex coefficients keeps nine tenths of the power by chance. The jackknife refits the twenty twenty times, each without one record, and quotes the spread of the amplitude factor's ratio to the phase factor's and of their angle.

### The records

The twenty at +10 kHz: the row's level, the shares of the mean power of the record's own coefficient, of the phase half's and the amplitude half's in it and of its rest, and the amplitude half's and the rest's levels in the record. Levels in dBc/Hz.

| Unit | The row | Own | Phase half | Amplitude half | Rest | Amplitude | Rest |
|---|---:|---:|---:|---:|---:|---:|---:|
| `phase_plant800_m120_r01` | −117.1576 | 1.9800 | 1.7437 | 0.0200 | 0.0014 | −137.11 | −148.82 |
| `phase_plant800_m120_r02` | −124.0262 | 0.4072 | 0.7896 | 0.0748 | 0.0023 | −131.38 | −146.47 |
| `phase_plant800_m120_r03` | −119.6664 | 1.1112 | 1.1157 | 0.0542 | 0.0021 | −132.78 | −146.85 |
| `phase_plant800_m120_r04` | −128.0889 | 0.1598 | 0.4242 | 0.0694 | 0.0036 | −131.71 | −144.56 |
| `phase_plant800_m120_r05` | −118.8970 | 1.3265 | 0.7536 | 0.1297 | 0.0007 | −129.00 | −151.47 |
| `phase_plant800_m120_r06` | −115.5748 | 2.8507 | 2.8376 | 0.1013 | 0.0016 | −130.07 | −147.96 |
| `phase_plant800_m120_r07` | −116.9791 | 2.0631 | 1.7201 | 0.0320 | 0.0006 | −135.07 | −152.46 |
| `phase_plant800_m120_r08` | −123.9727 | 0.4122 | 0.3455 | 0.0229 | 0.0021 | −136.53 | −146.81 |
| `phase_plant800_m120_r09` | −119.5436 | 1.1431 | 0.9513 | 0.0267 | 0.0092 | −135.86 | −140.47 |
| `phase_plant800_m120_r10` | −125.8016 | 0.2706 | 0.3101 | 0.0006 | 0.0025 | −152.36 | −146.17 |
| `phase_plant800_m120_r11` | −129.1368 | 0.1255 | 0.0128 | 0.1271 | 0.0044 | −129.08 | −143.66 |
| `phase_plant800_m120_r12` | −118.5467 | 1.4380 | 1.6113 | 0.0009 | 0.0022 | −150.74 | −146.76 |
| `phase_plant800_m120_r13` | −117.9238 | 1.6598 | 2.3938 | 0.1622 | 0.0071 | −128.02 | −141.60 |
| `phase_plant800_m120_r14` | −121.4587 | 0.7355 | 0.9608 | 0.0177 | 0.0056 | −137.64 | −142.62 |
| `phase_plant800_m120_r15` | −126.7312 | 0.2184 | 0.0463 | 0.1176 | 0.0011 | −129.42 | −149.90 |
| `phase_plant800_m120_r16` | −120.3786 | 0.9431 | 0.9106 | 0.0257 | 0.0005 | −136.02 | −152.93 |
| `phase_plant800_m120_r17` | −118.6817 | 1.3940 | 1.3393 | 0.0108 | 0.0002 | −139.80 | −156.70 |
| `phase_plant800_m120_r18` | −123.0077 | 0.5148 | 0.5791 | 0.0408 | 0.0015 | −134.02 | −148.45 |
| `phase_plant800_m120_r19` | −129.9678 | 0.1037 | 0.0843 | 0.0170 | 0.0022 | −137.82 | −146.70 |
| `phase_plant800_m120_r20` | −119.5441 | 1.1429 | 1.0228 | 0.0099 | 0.0001 | −140.19 | −158.83 |

1. **Two factors and a quarter turn.** At +10 kHz the phase factor is 0.0404 at −1.7 degrees and the amplitude factor 0.0111 at +83.7 degrees: −11.19 dB under the first and +85.5 degrees from it. The jackknife over the twenty gives −11.19 ± 0.09 dB (−11.48 to −11.01) and +85.5 ± 0.5 degrees (+84.4 to +86.7): twenty records fix the two to a tenth of a decibel and half a degree. The phase half alone leaves 5.29 % of the mean power (coherence 0.9732, section 44's); the two leave 0.26 % (coherence 0.9987).
2. **The shares and the levels.** Of the twenty's mean record power the phase half is 99.76 %, the amplitude half 5.31 % and the rest 0.26 %; the two halves' shares sum to more than the record's because the halves have a chance correlation over twenty windows (−5.07 %) that the fit accounts for. On the pooled level of section 43, −120.12 dBc/Hz, the phase half alone is −120.13 and the amplitude half −132.88: the closed form's −120.00 at the records' current is met to 0.13 dB by the phase half, and the amplitude half stands 12.9 dB under it. The rest pools to −146.0 dBc/Hz.
3. **Realizations 11 and 15.** Their phase halves are the two lowest draws of the twenty, 0.0128 and 0.0463 of the mean power (−18.9 and −13.3 dB), and their amplitude halves the third and fourth highest, 0.1271 and 0.1176 (+3.8 and +3.5 dB over the twenty's mean amplitude share): the amplitude half is realization 11's coefficient to 0.1 dB, and in realization 15 it stands 2.7 dB under the record's coefficient with the phase half 6.7 dB under it. What is left of the two is 0.44 and 0.11 % of the mean power, −143.66 and −149.90 dBc/Hz in their records. Realization 19, the other record within a decibel of the limit (−9.98 dB in its bin), is a low phase draw with a low amplitude draw (0.0843 and 0.0170): its ratio to the stream's pair was the twenty's own, 0.0449. The amplitude half's own draw in the twenty records runs from −128.02 to −152.36 dBc/Hz.
4. **The rest is not the deck's reading either.** It is 0.01 to 0.92 % of the mean power in the twenty, −140.47 to −158.83 dBc/Hz in their records, and no record's rest stands out: realization 9's 0.92 % (−140.47) is the largest, realization 13's 0.71 % the next. The source-free `T/800` deck's six windows read −163.55 to −153.61 dBc/Hz (section 37), 20.7 dB or more under the amplitude half's pooled level.

### The bins

The same fit at the row's offset and the six bins of section 44 (4.61 to 20.39 kHz): each factor's magnitude times its frequency, the amplitude factor over the phase factor, the share of the mean power the phase half alone leaves and the two leave, the coherences of the two fits, and the two controls' shares.

| Bin | Frequency (kHz) | \|P\| f | \|A\| f | A over P (dB) | Angle (deg) | Left by P | Left by both | Coherence of P | Coherence of both | The lattice's windows | Another bin's halves |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| the offset | 10.00 | 404.422 | 111.473 | −11.19 | +85.5 | 5.29 % | 0.26 % | 0.9732 | 0.9987 | 90.33 % | 95.87 % |
| bin 7 | 4.61 | 407.173 | 135.562 | −9.55 | +92.7 | 11.91 % | 0.91 % | 0.9386 | 0.9954 | 87.51 % | 71.04 % |
| bin 11 | 7.24 | 404.619 | 119.741 | −10.58 | +88.5 | 7.23 % | 0.22 % | 0.9632 | 0.9989 | 93.22 % | 94.62 % |
| bin 19 | 12.50 | 403.322 | 108.853 | −11.38 | +84.3 | 3.42 % | 0.09 % | 0.9827 | 0.9995 | 89.28 % | 92.80 % |
| bin 23 | 15.13 | 405.667 | 104.674 | −11.77 | +85.0 | 6.61 % | 0.11 % | 0.9664 | 0.9995 | 74.57 % | 97.05 % |
| bin 27 | 17.76 | 402.011 | 107.319 | −11.47 | +86.0 | 8.45 % | 0.08 % | 0.9568 | 0.9996 | 94.82 % | 93.39 % |
| bin 31 | 20.39 | 402.189 | 100.628 | −12.03 | +86.7 | 4.04 % | 0.19 % | 0.9796 | 0.9990 | 93.01 % | 98.34 % |

1. **Both factors fall as `1/Δf`.** The phase factor times its frequency stands at 402.0 to 407.2 (within 0.8 % of 404.2) at −2.7 to −0.2 degrees, and the amplitude factor's at 100.6 to 135.6: the closed form's law for the plant's phase, for the plant's amplitude as well. The amplitude factor stands −12.03 to −9.55 dB under the phase factor at +84.3 to +92.7 degrees from it; at the row's offset, −11.19 dB and +85.5 degrees. Bin 7, 4.61 kHz, is the one that stands off the rest (−9.55 dB and +92.7 degrees), and it is where the phase half alone leaves the most, 11.91 %.
2. **The two halves are the records'.** The phase half alone leaves 3.42 to 11.91 % of the mean power at a coherence of 0.9386 to 0.9827; the two leave 0.08 to 0.91 % at 0.9954 to 0.9996. The stream's first twenty disjoint windows leave 74.6 to 94.8 % and the halves of the bin three on 71.0 to 98.3 %: halves that are not the records' keep the nine tenths chance gives a fit of two complex factors on twenty complex coefficients, and the records' own leave a fortieth of it at most.

### What this makes of the flow

1. **Section 44's item 4 is closed.** The two lowest records carry the plant's amplitude half, at the factor it has in the other eighteen. Nothing in the twenty stands out once the two halves are taken out: the rest is 0.01 to 0.92 % of the mean power, and the deck's own reading stands 20 dB or more under the amplitude half. Section 44's "component about 10 dB under the plant's mean" is the amplitude half at −132.88 dBc/Hz pooled, 12.9 dB under the plant.
2. **The flow reads the plant's phase to 0.13 dB.** With the amplitude half out, the phase half pools to −120.13 dBc/Hz against the closed form's −120.00; with it in, the records read −120.12 (section 43). The amplitude half is 5.31 % of the mean power and its cross term with the phase half over these twenty windows −5.07 %: the two halves are independent draws of the sequence and the records' pooled level is the plant's either way, within the ±1.5 dB of section 13.
3. **A path the closed form does not have.** The candidate turns the plant's amplitude modulation into phase at −11.19 dB and a quarter turn, in every record at the step of the row's records. It reaches a real deck the same way: the in-phase noise of the loop, the sustaining stage's and the bias network's, arrives at CLK_OUT's phase by it at −11.2 dB under its own direct path. From section 31's −184.22 dBc/Hz at +10 kHz for the sustaining stage's white noise that is −195.4 dBc/Hz, 54.6 dB under the every-source `T/400` records' −140.78 ± 1.41 (section 28) and 48.9 dB under the `T/800` ones' −146.53 ± 0.54 (section 33): it is not what section 38's item 2 asks for, and the computed content of the decks gains nothing material from it. Section 43 found a tenth of the plant in the pulse width of CLK_OUT (−132.43 ± 0.47 dBc/Hz at +10 kHz): the plant's amplitude half is that tenth, and the row's quantity carries it too, at −132.88.
4. **Section 44's fit, corrected, says what it said.** The lower sideband's weight stands 0.951 to 1.029 times the upper's (0.957 to 1.225 as recorded) at a coherence of 0.9954 to 0.9996 (0.8962 to 0.9978 as recorded): the two sidebands are the records' content at every frequency read, with weights of one magnitude and a quarter turn between their halves. Section 44's conclusions rest on `agreement` and `pair_correlation`, which are correct, and stand.

### What remains

This list replaces that of section 44.

1. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (section 39); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
2. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources. The amplitude-to-phase path of this section is bounded 48.9 dB under the `T/800` reading and is not it.
3. Section 41's item 3 under the band of the line states the part of the band's mean that is not the plant as 0.25 of the plant's own power. Its own band mean there, +1.17 ± 0.31 dB over the plant, gives 0.33, as section 40 has it and section 42's item 4 notes; the level it states, −145.6 dBc/Hz, stands.
4. What converts the plant's amplitude into phase at a quarter turn. The two factors are read, not computed: a deck that perturbs the amplitude of the oscillation alone, at a known level and rate, would give the conversion's magnitude and sign by itself, and the sustaining stage's amplitude-to-frequency gain is the reading this section admits. Not needed for either row; it is the mechanism behind item 2's bound.
5. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows remain `incomplete`.

### Reproduce

The two tables of section 44 are the input and nothing is run. From the root of a fresh checkout, regenerate this section's two tables from them into a scratch directory and compare them with the committed ones; the tables carry no wall time, so the comparison is exact.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
mkdir -p "$record/_build"
scratch=$(mktemp -d "$record/_build/reproduce-45.XXXXXX")
python3 "$record/two_halves.py" fit --out "$scratch"
diff -u "$record/two-halves-records-20261227.csv" "$scratch/two-halves-records-20261227.csv"
diff -u "$record/two-halves-bins-20261227.csv" "$scratch/two-halves-bins-20261227.csv"
python3 "$record/two_halves.py" summary
python3 "$record/shifted_windows.py" summary | tail -7
cd sim/tests
python3 -m unittest test_noise.TwoHalves test_noise.ShiftedWindows
```

## 46. The two halves in the current's frame, and the amplitude's conversion read by a deck that perturbs the amplitude alone: the quarter turn is the crystal's own and the conversion is static at −10.2 dB — 2026-12-27

**The two halves of section 45 are the motional current's own, and the quarter turn is the crystal's.** Section 45 read each of the twenty records as 0.0404∠−1.7° times the quadrature half of the plant's sidebands and 0.0111∠+83.7° times their in-phase half, +85.5° apart, and asked what converts amplitude into phase at a quarter turn. The halves are named in the frame the stream is demodulated in, and `shifted_windows.stream_row` demodulates it in the absolute time's ("the mixer's phase is the absolute time's, the stream's own frame"). In that frame the motional current's phase is the seed's: the deck starts with the inductor's `ic` at the settled peak. Read from each record's own `ss.txt` (the current and the terminal voltage by least squares on the cosine and the sine at the record's carrier, the clock by its edges), the current's absolute phase stands at **+0.010° ± 0.045° over the twenty** (−0.049° to +0.142°), the clock's from its first rising edge at **12.150° ± 0.039°** (12.087° to 12.228°) and its edges in the fine record at the same to 0.008° ± 0.003° of circular RMS, and the terminal voltage's at 88.09° ± 0.04°; the clock leads the current by 12.138° ± 0.023°. The stream's frame is the current's to a twentieth of a degree, so (upper + lower) is the plant's component in phase with the current and (upper − lower) its component in quadrature. Beyond the resonator's half-width the current's envelope is the integral of the series voltage's over the slope of the branch's reactance, `4 π f L_m` (`noise.Modulation.response`): an in-phase voltage modulates the current's *amplitude* and a quadrature one its *phase*, each a quarter turn behind the modulation. Section 45's two factors are therefore the clock's phase responding to the current's phase half at **0.0404∠+88.25°** and to its amplitude half at **0.0111∠+83.73°**: both a quarter turn behind their own envelopes, as the crystal's integral makes them, and the amplitude's **−11.19 dB under the phase's and −4.52° from it** (`am_pm.halves_in_the_current_frame`). The +85.5° of section 45 is the `j` of (upper − lower), the quarter turn both halves share; it is not an integration behind the amplitude's conversion. The record's six mixer poles turn both factors by −1.15° at +10 kHz and the ratio not at all.

**A deck that perturbs the amplitude alone reads the conversion without a frame, and it is static.** The deterministic deck of section 26 at `T/800` and `trtol` 1/16, over the length of a jitter record, with the motional resistor scaled as `Rm (1 + r cos 2 π f_m t)`: a series voltage in phase with the current, the plant's in-phase half alone, at a known level and rate. Its quadrature twin scales the motional inductor, `Lm (1 + l cos 2 π f_m t)`, at the same envelope (`l ω_c L_m = r Rm`), the plant's quadrature half alone. In the resistor decks the current's amplitude reads **9257.9, 4617.5 and 2305.1 ppm at 10, 20 and 40 kHz against the 9225.9, 4613.0 and 2306.5 ppm of the first-order response** (+0.35, +0.10 and −0.06 %), a quarter turn behind the modulation (92.4°, 91.1°, 90.5°), and the clock's phase follows it **at 18.887, 8.664 and 4.146 ps**, within 7.7°, 6.2° and 3.2° of the amplitude's own phase. In the inductor decks the clock's phase reads **61.165, 30.600 and 15.300 ps at 90.04°, 90.08° and 90.17° against the 61.18, 30.59 and 15.30 ps of the first-order response** (−0.03, +0.03 and +0.03 %), the current's amplitude at 1.9 to 4.7 ppm and the clock's pulse width at 0.02 to 0.05 ps. **The amplitude's conversion against the direct path is 0.309 at 10 kHz (−10.2 dB), 0.283 at 20 kHz (−11.0 dB) and 0.271 at 40 kHz (−11.3 dB), at −5.4°, −5.2° and −2.9° from it**, and linear in the depth (the half decks read 0.5008 and 0.5000 of the full ones). The plant's records put it at 0.276 (−11.19 dB) and −4.52° at +10 kHz and at 0.333 to 0.250 from 4.6 to 20.4 kHz: the decks read the records' factor 0.5 dB above at 10 kHz, 0.9 dB above at 20 kHz, and within a degree of its angle. **Section 45's item 4 is closed**: the plant's amplitude reaches the clock's phase by a static conversion of the motional current's amplitude, in phase with the amplitude and a tenth of the direct path, and what stands behind it is the candidate's switching, not the sustaining stage's amplitude-to-frequency gain, which would integrate and stand at a quarter turn from the amplitude. The clock's duty carries the same amplitude at 0.82, 1.04 and 1.14 times the phase (section 43's tenth of the plant in the pulse width). The control without a modulation reads 0.026 ps on the clock's phase, 2.65 ppm on the current's amplitude and 0.016 ps on the pulse width: the lines stand 160 to 2350 times over the deck's own floor. A free LC of the branch alone, with the same source in the same place and no stage, reads the inductor's units at 61.181, 30.591 and 15.295 ps at 90.000°: the candidate reads the branch's own response to its quadrature half, the gain the closed form assumes (section 43's 0.13 dB), and the free LC's to one part in 3000.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800`, `trtol` 1/16, 800 exported samples per period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms, with the deck's measured windows one `WINDOW_CYCLES` wide so the motional current's envelope is read every 256 periods. The twenty rows of the frames are [am-pm-frames-20261227.csv](am-pm-frames-20261227.csv), the nine decks' rows [am-pm-records-20261227.csv](am-pm-records-20261227.csv) and the free LC's four [am-pm-free-20261227.csv](am-pm-free-20261227.csv); `am_pm.py summary` prints everything below. Nothing of sections 40 to 45 is changed: their tables are read as they stand.

### The frames

The twenty records of sections 40 to 44, attached to `loom-crew-9` as the four pools ran them, and nothing is run. The current and the terminal voltage are `ss.txt`'s `im` and `vd` over its 520 periods; the clock's absolute phase from its first rising edge of `jit.txt` is the record's carrier turned back to the time origin, and from the fine record the mean of its 520 edges'. Phases in degrees, mod 360, in the stream's frame.

| | Mean | Standard deviation | Per record |
|---|---:|---:|---|
| The current, `i(lm)` | +0.010 | 0.045 | −0.049 to +0.142 |
| The clock, first rising edge | 12.150 | 0.039 | 12.087 to 12.228 |
| The clock, fine record | 12.152 | 0.023 | (circular RMS 0.008 ± 0.003 an edge) |
| The terminal voltage, `v(xin, xout)` | 88.09 | 0.04 | 88.04 to 88.21 |
| The current over the clock | −12.138 | 0.023 | −12.16 to −12.09 |

1. **The current's phase is the seed's.** The inductor's `ic` is the settled peak current at the time origin, a cosine's, and the ring's start up to its limit cycle turns it by 0.010° ± 0.045°: the plant's stream, demodulated in the absolute time's frame, is read in the current's own frame, and its halves are the current's.
2. **The clock leads the current by 12.138°**, 1.4 ns, and the terminal voltage leads it by 88.09°: the clock is the buffered switching of the stage's output and not the terminal voltage's crossings.

### The decks

The nine units: the control `ampm_none`, the resistor's `ampm_r_<f_m>k_d<depth>`, the inductor's `ampm_l_<f_m>k_d<depth>`; `depth` is `r` in per mille of the resistor and, for the inductor, the same per mille of `LAMBDA = 7.688e-6`, chosen so that `l ω_c L_m = r Rm` at the records' carrier. The clock's phase is the mean of its two edges' deviation from the carrier through the record's first and last rising crossings, read at `f_m` by least squares with a constant and a slope, in the estimator's sign (an edge that arrives late is a phase that has gone back), over the last 9599 periods; the rising edge, the falling edge and half their distance are read the same way. The current's amplitude is the engine's own `meas RMS` of `i(lm)` in each 256-period window of the record (38 windows, 93.75 kHz), the rectangular window's `sinc` divided back out. Levels in ps of the clock and ppm of the current; angles in degrees from the deck's own `cos(2 π f_m t)`.

| Unit | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw period RMS (ps) | Current's amplitude (ppm) | Angle | Predicted (ppm) | Rising (ps) | Falling (ps) | Mean of the two edges (ps) | Angle | Pulse width (ps) | Predicted (ps) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ampm_none` | 904.8 | yes | +0.090 | 4.632130 | 2.738598 | 0.0206 | 2.65 | 21.9 | — | 0.0124 | 0.0411 | **0.0260** | −73.6 | 0.0156 | 0 |
| `ampm_r_10k_d750` | 912.4 | no | −0.544 | 4.619878 | 2.731264 | 0.0665 | **9257.9** | 92.4 | 9225.9 | 33.43 | 8.77 | **18.887** | 84.6 | 15.51 | — |
| `ampm_r_20k_d750` | 911.4 | no | +2.265 | 4.643902 | 2.745609 | 0.0703 | **4617.5** | 91.1 | 4613.0 | 17.42 | 2.85 | **8.664** | 84.9 | 8.99 | — |
| `ampm_r_40k_d750` | 917.8 | no | +1.514 | 4.639611 | 2.743041 | 0.0701 | **2305.1** | 90.5 | 2306.5 | 8.86 | 0.92 | **4.146** | 87.3 | 4.74 | — |
| `ampm_r_10k_d375` | 913.0 | no | −0.089 | 4.626059 | 2.734962 | 0.0389 | **4629.2** | 92.4 | 4613.0 | 16.73 | 4.39 | **9.459** | 84.7 | 7.76 | — |
| `ampm_l_10k_d750` | 919.5 | no | −1.624 | 4.632130 | 2.738606 | 0.1153 | 1.87 | 161.2 | — | 61.18 | 61.15 | **61.165** | 90.04 | 0.019 | 61.18 |
| `ampm_l_20k_d750` | 915.1 | no | +4.367 | 4.632139 | 2.738596 | 0.1144 | 4.68 | −170.0 | — | 30.59 | 30.61 | **30.600** | 90.08 | 0.042 | 30.59 |
| `ampm_l_40k_d750` | 915.3 | no | +2.422 | 4.632136 | 2.738601 | 0.1151 | 3.98 | −149.3 | — | 15.29 | 15.31 | **15.300** | 90.17 | 0.049 | 15.30 |
| `ampm_l_10k_d375` | 910.5 | yes | −0.663 | 4.632124 | 2.738598 | 0.0645 | 1.12 | 57.5 | — | 30.58 | 30.58 | **30.581** | 90.00 | 0.020 | 30.59 |

1. **The resistor's modulation is the current's amplitude at the first-order response.** 9257.9, 4617.5 and 2305.1 ppm against 9225.9, 4613.0 and 2306.5: the branch takes the in-phase voltage as `r Rm / (4 π f_m L_m)`, falling as `1 / f_m`, to 0.35 % at worst, and the terminal voltage's amplitude with it (8866.7, 4017.4 and 1371.8 ppm at the same angles). The half depth reads 0.5000 of the full one. The amplitude lags the modulation by a quarter turn, 92.4°, 91.1° and 90.5°: the branch's integral.
2. **The inductor's modulation is the current's phase, and the clock's, at the first-order response.** 61.165, 30.600 and 15.300 ps at 90.04°, 90.08° and 90.17° against 61.18, 30.59 and 15.30 ps, `l ω_c / (4 π f_m)`: the clock's phase is the current's, at the gain the closed form assumes, to 0.03 %; the half depth reads 0.5000 of the full one. The current's amplitude stays at 1.1 to 4.7 ppm and the pulse width at 0.02 to 0.05 ps: the quadrature half is phase alone. The free LC of the branch, the same source in the same place and no stage, reads 61.181, 30.591 and 15.295 ps at 90.000° ([am-pm-free-20261227.csv](am-pm-free-20261227.csv)).
3. **The modulated decks are not settled by the adjacent-window check, by construction.** The check compares the last two 256-period means of the swing and the current, and the modulation at 10 to 40 kHz moves them: the swing reads 4.6199 to 4.6439 V and the period change −1.6 to +4.4 ppm against the control's 4.632130 V and 0.090 ppm. The motional RMS current over the last window stands at 2.731 to 2.746 mA against the control's 2.7386, the operating point of sections 38 to 45.
4. **The inductor's source costs the solver its quiet.** The inductor decks' raw period RMS is 0.115 ps against the control's 0.021 at 0.7 % more accepted steps, and no line: the source multiplies a 7.5 kV node voltage and the step control follows it. The lines of the resistor decks stand 160 to 730 times over the control's 0.026 ps, the inductor decks' 590 to 2350 times.
5. **The fleet's export is the host's own.** `ampm_none` and `ampm_r_10k_d750` also ran on `loom-crew-9` as single decks through `klt sim`'s local backend (805.8 and 822.7 s); their decks and both outputs are the fleet's by SHA-256 (`ce56033764785cc8` / `545f145bccf174d8` / `591485931904a0e60` and `570185b87723122b` / `345c24ed973df8b0` / `8b1924b496966295`), the identity of section 20 over a jitter record.

### The conversion

The resistor deck's mean of the two edges over the inductor deck's at the same rate and depth, the two decks' series-voltage envelopes being equal, and over the current's own amplitude; the angle of the first against the inductor deck's line and against the amplitude's own. The plant's records: section 45's amplitude factor over its phase factor in the current's frame at +10 kHz, and the like ratio of `two-halves-bins-20261227.csv` (`|A| f / |P| f`) at the bins nearest the decks' rates.

| Rate (kHz) | Resistor deck (ps) | Inductor deck (ps) | Ratio | In dB | Angle from the direct path | Angle from the amplitude | Per unit of the current's amplitude | The plant's records |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 18.887 | 61.165 | **0.309** | **−10.2** | **−5.4°** | **−7.7°** | 0.308 (−10.2 dB) | 0.276 (−11.19 dB), −4.52° |
| 10, half depth | 9.459 | 30.581 | 0.309 | −10.2 | −5.3° | −7.7° | 0.307 (−10.3 dB) | |
| 20 | 8.664 | 30.600 | **0.283** | **−11.0** | **−5.2°** | **−6.2°** | 0.283 (−11.0 dB) | 0.267 (17.8 kHz), 0.250 (20.4 kHz) |
| 40 | 4.146 | 15.300 | **0.271** | **−11.3** | **−2.9°** | **−3.2°** | 0.271 (−11.3 dB) | |

1. **The conversion is static.** The clock's phase stands within 7.7° of the current's amplitude's own phase at 10 kHz and within 3.2° at 40 kHz, where an integration of the amplitude would stand at 90° from it and a static threshold at 0° or 180°: the candidate converts the motional current's amplitude into its clock's phase through its switching, and both the clock's edges move with it (the pulse width at 0.82 to 1.14 times the phase).
2. **Its magnitude is a tenth of the direct path's and falls with the rate**: 0.309, 0.283 and 0.271 at 10, 20 and 40 kHz, −0.9 dB an octave. The plant's twenty records read 0.276 and −4.52° at +10 kHz and 0.333 to 0.250 from 4.6 to 20.4 kHz: the decks stand 0.5 and 0.9 dB above the records at 10 and 20 kHz, within a degree of their angle, and both fall with the rate.
3. **What section 45 asked is answered**: nothing converts the plant's amplitude into phase at a quarter turn. The plant's amplitude half lags its own envelope by a quarter turn because the crystal integrates it into the current's amplitude, as its phase half lags its own because the crystal integrates it into the current's phase; the conversion from the amplitude to the clock's phase is a static −10 to −11 dB on top. Section 45's hypothesis, the sustaining stage's amplitude-to-frequency gain, would put the conversion at a further quarter turn from the amplitude; the decks read it within 8° of the amplitude's own phase. Section 38's item 2 stands as section 45 left it: the path is −10.2 dB under the sustaining stage's direct path and 48 dB and more under the `T/800` reading.

### What this makes of the flow

1. **The flow's two halves are the crystal's.** The draft's plant reaches the clock as the crystal takes a series voltage: its component in phase with the current as the current's amplitude, its component in quadrature as the current's phase, each `1 / (4 π f L_m)` behind the modulation; the clock's phase is the current's phase to 0.03 % (the inductor decks) and a tenth of its amplitude (the resistor decks). The closed form `planted_phase_psd` is the second of these at the crystal's own level, and the records of sections 43 to 45 read it as such: their two factors are the two paths, in the ratio the decks measure.
2. **The stream's frame is the current's because the seed is a current.** Any deck started by `noise.settled_seed` reads its plant in the current's frame; a deck started otherwise would read it in a frame turned by the current's own start-up phase, and its halves would mix as section 45's appeared to. `am_pm.py frames` reads the frame of a record from its own exports.
3. **The deck is a control for the halves at any rate.** The resistor's and the inductor's modulation at a common envelope read the two paths frame-free in one pair of 15-minute units, at a rate of the record's choosing: the +10 kHz pair reads the plant's amplitude factor to 0.5 dB and 0.9°.

### What remains

This list replaces that of section 45.

1. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, each over the fleet's 7200 s unit ceiling as one unit (8200 to 8600 s, section 29). Fewer sources in the deck does not bring it under the ceiling at that step (section 39); a longer unit ceiling or the continuation of one transient across jobs remain, and a continued start is to be read first in its own source-free windows, which are to stand under about −155 dBc/Hz at +10 kHz.
2. Section 38's items 2 and 3: what the sources leave in the mean of the two edges at +10 kHz, 4.8 ± 0.5 dB above the −151.4 dBc/Hz computed for the decks' content; and the red departure under 6 kHz, which does not fall with the sources. The amplitude-to-phase conversion of this section is −10.2 dB under the direct path and, from section 31's −184.22 dBc/Hz for the sustaining stage's white noise, 48 dB under the `T/800` reading: it is not what leaves the 4.8 dB, as section 45 bounded; what does is still uncomputed, and the switching threshold's offset is where the conversion's magnitude and its fall with rate are to be found.
3. Section 41's item 3 under the band of the line states the part of the band's mean that is not the plant as 0.25 of the plant's own power. Its own band mean there, +1.17 ± 0.31 dB over the plant, gives 0.33, as section 40 has it and section 42's item 4 notes; the level it states, −145.6 dBc/Hz, stands.
4. The amplitude's conversion at the plant's level. The decks read it at 0.5 to 0.9 % of the current's amplitude and the plant's records at their own scatter; a planted sinusoid in series with the resistor at the plant's own level, read through the row's estimator beside the plant, would read the conversion where the row reads it.
5. Corners, supply and load for both rows; the sources that follow the switching in the fifteen instances outside the output chain (section 34's item 5). Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout with the four pools of sections 40 to 42 attached (`draft_plant.py fine read`), the frames are read and nothing is run; the free LC runs four decks of seconds on the host; the two pools are the fleet's, and the two probes the host's.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/am_pm.py" frames --workers 2 > "$record/am-pm-frames-20261227.csv"
python3 "$record/am_pm.py" free
python3 "$record/am_pm.py" compose ampm-a ampm-q                # each request dry-runs valid
klt sim "$record/_build/fleet/ampm/ampm-a/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-cee2ecd50509
klt sim "$record/_build/fleet/ampm/ampm-q/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json   # klt-sim-3bd9c2693020
python3 "$record/am_pm.py" read ampm-a klt-sim-cee2ecd50509 --workers 2 > /tmp/ampm-a.csv   # attaches a finished job; nothing is launched
python3 "$record/am_pm.py" read ampm-q klt-sim-3bd9c2693020 --workers 2 > /tmp/ampm-q.csv
{ head -1 /tmp/ampm-a.csv; tail -n +2 /tmp/ampm-a.csv; tail -n +2 /tmp/ampm-q.csv; } > /tmp/records.csv
diff -u "$record/am-pm-records-20261227.csv" /tmp/records.csv   # unit_s aside, the rows are the table's
python3 "$record/am_pm.py" probe ampm_none                     # the host's own two units, optional
python3 "$record/am_pm.py" probe ampm_r_10k_d750
python3 "$record/am_pm.py" summary
cd sim/tests
python3 -m unittest test_noise.AmplitudePhase test_noise.TwoHalves test_noise.ShiftedWindows
```

The submission attempts are historical: `ampm-q` was admitted at its first ask after the fleet's refusals of the evening and `ampm-a` at its fourth, 02:20:43 UTC.

## 47. The sources read by groups on the `T/800` deck: the output chain's sources hold five sixths of the period jitter and leave the row's quantity at the white floor, and each edge alone stands 10 dB lower without the other sources — 2026-12-27

**The output chain's sources hold five sixths of the PERIOD-JITTER reading and none of the row's quantity above its white floor.** Section 38 found the `T/800` reading at +10 kHz to be the injected sources' and 4.8 ± 0.5 dB above the −151.4 dBc/Hz section 31 computes for the decks' content, and left where it is in the sources' transfer uncomputed. The 48 held sources of section 29's `split-800` deck are read here in three groups, each deck being that deck with nothing changed but which sources it carries, so that every source kept has the stream, shift and level the every-source deck gives it and a group's record is the every-source record's twin in what it carries. With the ten instances of the output chain alone (19 sources, no crystal), the filtered period RMS over the two realizations is **1.7183 ± 0.0057 ps against the every-source twins' 1.8876 ± 0.0007 ps: 82.9 % of the variance, and 0.7812 ps left in quadrature**. Section 27's chain in its own deck computes 1.70 and 1.77 ps at the two holds; section 31's "0.6 to 0.8 ps RMS beyond the chain's computed jitter, with no computed source" is in the sources the chain's deck leaves out. The two resistors and the crystal's `Rm` (3 sources) read **0.1519 ± 0.0025 ps, 0.65 % of the variance**: 3.8 % of what the chain leaves, so **0.77 ps of the reading is the fifteen instances of the sustaining stage and its bias**.

**The row's quantity is at its white floor with the chain's sources alone.** The mean of the two edges of CLK_OUT from 7 to 20 kHz reads **−151.28 ± 0.64 dBc/Hz with the chain's sources, at the white floor of their own jitter (−151.55 from 1.7183 ps) and at the −151.1 computed for the decks' content of them (section 27's period averages at the `T/800` hold), against −147.08 ± 1.50 with every source**: the chain holds 38.1 % of the every-source power in that band, what is left is −149.16 dBc/Hz, and record by record the twins differ by −3.99 ± 2.14 dB. From 20 to 60 kHz the chain holds 53.0 % (−149.59 ± 1.75 against −146.83 ± 0.22). The chain's sources, as the decks inject them, leave nothing in the row's quantity above their white floor; **the 4.8 dB of section 38 is not theirs**. In the band of the line (60 to 200 kHz) the two decks read alike, 96.8 % of the power (−146.56 ± 0.37 against −146.42 ± 0.58), and from 200 kHz up 73.2 and 82.5 %: the line is the deck's own and the white floor is the chain's, as sections 33 and 38 found.

**Each edge alone stands 8 to 12 dB lower without the other sources, and what they add reaches the two edges in opposition.** The rising edge from 7 to 20 kHz reads **−143.73 ± 1.66 dBc/Hz with the chain's sources against −133.47 ± 0.67 with every source** (9.4 % of the power; record by record −10.52 ± 0.98 dB), the falling edge −141.02 ± 0.74 against −132.69 ± 0.68 (14.7 %; −8.34 ± 1.42), and from 20 to 60 kHz −10.09 ± 0.02 and −11.56 ± 1.13 dB; their half-distance, the duty, −142.74 ± 1.10 against −133.23 ± 0.01 (−9.64 ± 1.11 dB). What the other sources leave of each edge (−133.90 and −133.38 dBc/Hz in the band) is 15 dB over what they leave of their mean (−149.16): **at +10 kHz the sustaining stage's sources reach CLK_OUT as pulse-width modulation, each edge moving against the other, and hardly as phase**. In the bin at +10 kHz the chain's records read −162.90 and −153.56 dBc/Hz against their twins' −149.83 and −144.01 (−156.09 ± 4.67 against −146.01 ± 2.91 pooled; record by record −11.31 ± 1.76 dB), at +1 MHz −151.53 ± 0.56 against −151.76 ± 0.74.

**The passives' deck reads the deck.** With the two resistors and the crystal's `Rm` alone the fundamental reads −162.11 ± 0.94 dBc/Hz from 7 to 20 kHz (3.1 % of the every-source power) and −168.08 ± 0.08 from 20 to 60 kHz, where the source-free `T/800` deck of section 37 reads −163.55 to −153.61 in its windows: nothing of the row's quantity is measured in them above the deck's own reading, and their 0.15 ps is 3.7 % of the remainder's variance.

**The sustaining stage's sources alone read the period jitter the two other groups leave and the row's quantity at −150.47 ± 0.56 dBc/Hz, and each edge at the every-source level.** The stage's pool was reclaimed by Spot at its first submission (`klt-sim-75e5150cfcdd`, launched 04:20:11 UTC, interrupted at 04:49:04 after 1720 s before either unit finished) and returned at its second (`klt-sim-660c7dbf8f45`, launched 05:18:12 UTC: 2206 and 2109 s on an m6i.4xlarge); the first realization also ran on this host (2416.5 s), its exports the fleet's by SHA-256. The fifteen instances' sources read **0.7576 and 0.7539 ps of filtered period jitter, 0.7558 ± 0.0018 pooled, against the 0.766 ps the chain's and the passives' readings leave them; the three groups add in quadrature to 1.8833 ps against the every-source 1.8876 ± 0.0007, 99.5 % of the variance**. The mean of the two edges from 7 to 20 kHz reads **−150.47 ± 0.56 dBc/Hz against −147.08 ± 1.50 with every source** (45.8 % of its power; record by record −3.17 ± 0.94 dB), **21.65 dB over the −172.12 dBc/Hz section 31 computes for these sources**, and from 20 to 60 kHz −151.00 ± 0.69 against −146.83 ± 0.22. Each edge alone reads **−133.87 ± 1.11 and −133.25 ± 2.01 against −133.47 ± 0.67 and −132.69 ± 0.68** (91.3 and 87.8 % of the power; record by record −0.48 ± 1.78 and −0.96 ± 1.33 dB): at +10 kHz each edge of CLK_OUT is the sustaining stage's sources', moving against the other, while their mean carries 2.2 % of an edge's power. **Over these two realizations the three groups' readings of the mean add in power to −147.69 dBc/Hz from 7 to 20 kHz against the every-source records' −147.08 ± 1.50: the pooled reading puts section 38's item 2 in the sustaining stage's sources as the decks inject them, beside the output chain's white floor.** Record by record the group sum stands 1.17 dB above its every-source twin in the first realization and 1.87 dB below it in the second.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800` with `trtol` 1/16 on the dense streams, 800 exported samples per period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms: section 29's `dsplit_t800_r01` and `r02` with their sources read in groups. The settling rows are [source-groups-20261227.csv](source-groups-20261227.csv), the block states [source-groups-states-20261227.csv](source-groups-states-20261227.csv), the single bins [source-groups-offsets-20261227.csv](source-groups-offsets-20261227.csv) and the two edges over the bands [source-groups-edges-20261227.csv](source-groups-edges-20261227.csv); `source_groups.py summary` prints everything below beside the every-source records of sections 28, 29 and 33 at the same realizations. A level over two records is their power mean; the ± beside it is the standard error of the arithmetic mean of the two dB values (at +10 kHz the chain's power mean is −156.09 and its dB mean −158.23 ± 4.67).

### The groups

`noise.dut_injection` takes `only`, the names of the instances and resistors that carry their sources; `seeded_pair.deck` passes it with `crystal=False` to leave the crystal noiseless under them. Every source of the full injection keeps its place whether it is kept or not (a resistor's stream is its place's), so a kept source's card is the every-source deck's own, byte for byte, and the header names the subset (`source_only=`). The groups are the candidate's own: `chain` the ten instances of `noise.BUFFER_DEVICES` (`mb1n`, `mb1p`, `mb2n`, `mb2p`, `mnda` to `mndd`, `moutn`, `moutp`: 10 white and 9 flicker sources), `stage` the fifteen others (`mdp1`, `mdp2`, `mtail`, `mlm`, `mlr`, `miref`, `mref`, `mpbd`, `mnm`, `mnbd`, `menn`, `menp`, `menip`, `menin`, `mpdn`: 15 white and 11 flicker), and `passives` the two resistors with the crystal's `Rm`. The every-source deck of realization 1 still composes to `f049327201f42f75`.

| Unit | Group | Sources | Deck (first 16) | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw period RMS (ps) | `jit.txt` (first 16) |
|---|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `dgrp_t800_chain_r01` | chain | 19 | `cb906439444016ae` | 2013.4 | yes | −0.293 | 4.632129 | 2.738598 | 1.7121 | `80d63edf9c4ceec0` |
| `dgrp_t800_chain_r02` | chain | 19 | `f1c5dd83df190578` | 2006.7 | yes | +0.217 | 4.632127 | 2.738597 | 1.7250 | `865172518a35117c` |
| `dgrp_t800_passives_r01` | passives | 3 | `3e0f8c10c490c9f3` | 1015.4 | yes | +0.036 | 4.632138 | 2.738603 | 0.1526 | `211abf26c595834e` |
| `dgrp_t800_passives_r02` | passives | 3 | `0f5b8059ea84fe72` | 1017.6 | yes | +0.039 | 4.632134 | 2.738601 | 0.1490 | `ae8ce5bdf3448441` |
| `dgrp_t800_stage_r01` | stage | 26 | `2d25bcece6efe267` | 2205.8 | yes | +0.102 | 4.632257 | 2.738670 | 0.7595 | `d02605bf6031d8c3` |
| `dgrp_t800_stage_r02` | stage | 26 | `b376457ebfba8cca` | 2108.8 | yes | +0.006 | 4.632134 | 2.738598 | 0.7555 | `7ea511e5560bbfef` |
| `dsplit_t800_r01` (section 29) | every source | 48 | `f049327201f42f75` | 3792.2 | yes | −0.296 | 4.632260 | 2.738671 | 1.8871 | `76b742de0aad903f` |
| `dsplit_t800_r02` (section 29) | every source | 48 | `cf3b2ba1abbd5271` | 3808.1 | yes | +0.122 | 4.632139 | 2.738601 | 1.8890 | `e1732380b2542d35` |

1. **The groups' decks are settled at the every-source operating point.** Swing 4.632127 to 4.632257 V and motional RMS current 2.738597 to 2.738670 mA against 4.632139 to 4.632260 V and 2.738601 to 2.738671 mA with every source; adjacent-window period change −0.293 to +0.217 ppm, and no block of 1000 raw periods alternates in any record. The chain's decks cost 2013 and 2007 s on an m6i.4xlarge where their twins cost 3792 and 3808 s, the stage's 2206 and 2109 s and the passives' 1015 and 1018 s.
2. **The fleet's export is the host's own.** `dgrp_t800_chain_r01` and `dgrp_t800_stage_r01` also ran on this host through `klt sim`'s local backend (2638.0 and 2416.5 s): the same decks, and `jit.txt` and `ss.txt` by SHA-256 (`80d63edf9c4ceec0` / `3e627b47463e6958` and `d02605bf6031d8c3` / `9ae9818bf11eaacc`), the identity of section 20 over a group's record.
3. **The chain's sources give the solver the twins' step pattern.** 12,849,347 and 12,838,982 accepted steps against their twins' 12,883,697 and 12,869,901 (0.3 %), where the passives' decks accept 12,879,142 and 12,936,246: the chain's white sources set the step at the clock's edges, as section 27 found.

### The period jitter

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter; the twins are section 29's records at the same realizations. The share is the group's variance over its twins'; the remainder is what is left in quadrature.

| Realization | Chain (ps) | Every source (ps) | Share | Remainder (ps) | Passives (ps) | Every source (ps) | Share |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1.7126 | 1.8868 | 0.8241 | 0.792 | 0.1544 | 1.8868 | 0.0067 |
| 2 | 1.7240 | 1.8883 | 0.8355 | 0.770 | 0.1494 | 1.8883 | 0.0063 |
| **pooled** | **1.7183 ± 0.0057** | **1.8876 ± 0.0007** | **0.8287** | **0.7812** | **0.1519 ± 0.0025** | **1.8876 ± 0.0007** | **0.0065** |
| | Stage (ps) | Every source (ps) | Share | | | | |
| 1 | 0.7576 | 1.8868 | 0.1614 | | | | |
| 2 | 0.7539 | 1.8883 | 0.1595 | | | | |
| **pooled** | **0.7558 ± 0.0018** | **1.8876 ± 0.0007** | **0.1603** | | | | |

1. **The chain's sources are five sixths of the reading.** 1.7183 ± 0.0057 ps of 1.8876 ± 0.0007: the white floor of the chain's own jitter is −151.55 dBc/Hz and its twins' −150.74. Section 27's output chain in its own deck computes 1.701 and 1.765 ps at the `T/400` and `T/800` holds; in the candidate, at the `T/800` hold, the chain's sources read 1.72.
2. **What is left is the stage's, and the stage's deck reads it.** 0.7812 ps in quadrature, of which the passives hold 0.1519 (3.8 % of its variance): 0.766 ps is left for the fifteen instances of the sustaining stage and its bias, whose thermal path in the motional branch section 31 computes at 0.00005 ps of period RMS and whose 1/f noise is below the white floor at every offset of the row. Their deck reads **0.7558 ± 0.0018 ps** (0.76 in every block of both records; the white floor of it −158.69 dBc/Hz). **Over these two realizations the three groups add in quadrature to 1.8833 ps against the every-source 1.8876 ± 0.0007: 99.5 % of the variance.** Independent sources add in power through a shared transfer path as through separate ones, so the sum does not exclude one.
3. **The passives' jitter is their own.** 0.15 ps in every block of both records, 0.15 against the 0.0206 ps raw wander of the source-free `T/800` deck (section 35), white: at +1 MHz their fundamental reads −174.29 ± 0.18 dBc/Hz against the −172.62 floor of 0.1519 ps.

### The two edges over the bands

The bands and the four sequences are those of section 33: the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`). `group` is the power mean of the group's two records and `every` that of their every-source twins, each with the standard error of its mean; `share` is the group's power over the twins'; `left` is what the twins read beyond the group, in quadrature (`under 0` where the group holds the whole); `twins` is the difference record by record. Levels in dBc/Hz.

| Band | Sequence | Chain | Every source | Share | Left | Twins |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −143.73 ± 1.66 | −133.47 ± 0.67 | 9.4 % | −133.90 | −10.52 ± 0.98 |
| `7k` | falling | −141.02 ± 0.74 | −132.69 ± 0.68 | 14.7 % | −133.38 | −8.34 ± 1.42 |
| `7k` | **fundamental** | **−151.28 ± 0.64** | **−147.08 ± 1.50** | **38.1 %** | **−149.16** | **−3.99 ± 2.14** |
| `7k` | duty | −142.74 ± 1.10 | −133.23 ± 0.01 | 11.2 % | −133.75 | −9.64 ± 1.11 |
| `20k` | rising | −145.00 ± 0.06 | −134.91 ± 0.05 | 9.8 % | −135.36 | −10.09 ± 0.02 |
| `20k` | falling | −144.21 ± 0.91 | −132.74 ± 0.22 | 7.1 % | −133.06 | −11.56 ± 1.13 |
| `20k` | **fundamental** | **−149.59 ± 1.75** | **−146.83 ± 0.22** | **53.0 %** | **−150.11** | **−3.10 ± 1.54** |
| `20k` | duty | −146.24 ± 0.02 | −133.90 ± 0.13 | 5.8 % | −134.16 | −12.34 ± 0.12 |
| `60k` | rising | −136.17 ± 0.11 | −135.69 ± 0.63 | 89.7 % | −145.55 | −0.43 ± 0.52 |
| `60k` | falling | −133.78 ± 0.27 | −133.35 ± 0.08 | 90.6 % | −143.63 | −0.44 ± 0.34 |
| `60k` | fundamental | −146.56 ± 0.37 | −146.42 ± 0.58 | 96.8 % | −161.32 | −0.12 ± 0.21 |
| `60k` | duty | −135.11 ± 0.11 | −134.65 ± 0.34 | 89.9 % | −144.61 | −0.45 ± 0.45 |
| `200k` | rising | −148.06 ± 0.07 | −141.99 ± 0.11 | 24.7 % | −143.23 | −6.07 ± 0.03 |
| `200k` | falling | −147.51 ± 0.34 | −139.88 ± 0.20 | 17.3 % | −140.70 | −7.64 ± 0.14 |
| `200k` | fundamental | −151.67 ± 0.47 | −150.32 ± 0.20 | 73.2 % | −156.03 | −1.37 ± 0.27 |
| `200k` | duty | −150.06 ± 0.04 | −141.33 ± 0.16 | 13.4 % | −141.95 | −8.73 ± 0.12 |
| `600k` | rising | −148.57 ± 0.25 | −144.76 ± 0.04 | 41.6 % | −147.10 | −3.82 ± 0.21 |
| `600k` | falling | −147.56 ± 0.20 | −142.75 ± 0.08 | 33.0 % | −144.49 | −4.82 ± 0.29 |
| `600k` | fundamental | −151.29 ± 0.25 | −150.46 ± 0.28 | 82.5 % | −158.02 | −0.84 ± 0.03 |
| `600k` | duty | −150.81 ± 0.21 | −144.66 ± 0.12 | 24.2 % | −145.86 | −6.16 ± 0.33 |

The stage beside the same twins:

| Band | Sequence | Stage | Every source | Share | Twins |
|---|---|---:|---:|---:|---:|
| `7k` | rising | −133.87 ± 1.11 | −133.47 ± 0.67 | 91.3 % | −0.48 ± 1.78 |
| `7k` | falling | −133.25 ± 2.01 | −132.69 ± 0.68 | 87.8 % | −0.96 ± 1.33 |
| `7k` | **fundamental** | **−150.47 ± 0.56** | **−147.08 ± 1.50** | **45.8 %** | **−3.17 ± 0.94** |
| `7k` | duty | −133.64 ± 1.59 | −133.23 ± 0.01 | 91.1 % | −0.69 ± 1.59 |
| `20k` | rising | −135.61 ± 0.44 | −134.91 ± 0.05 | 85.2 % | −0.72 ± 0.49 |
| `20k` | falling | −133.66 ± 0.50 | −132.74 ± 0.22 | 81.0 % | −0.94 ± 0.27 |
| `20k` | **fundamental** | **−151.00 ± 0.69** | **−146.83 ± 0.22** | **38.3 %** | **−4.22 ± 0.90** |
| `20k` | duty | −134.62 ± 0.47 | −133.90 ± 0.13 | 84.7 % | −0.75 ± 0.34 |
| `60k` | fundamental | −147.77 ± 0.53 | −146.42 ± 0.58 | 73.2 % | −1.35 ± 0.05 |
| `200k` | fundamental | −156.51 ± 0.08 | −150.32 ± 0.20 | 24.0 % | −6.19 ± 0.12 |
| `600k` | fundamental | −158.35 ± 0.23 | −150.46 ± 0.28 | 16.2 % | −7.89 ± 0.52 |

The passives beside the same twins: the fundamental −162.11 ± 0.94 against −147.08 ± 1.50 from 7 to 20 kHz (3.1 %), −168.08 ± 0.08 against −146.83 ± 0.22 from 20 to 60 kHz (0.7 %), −169.87 ± 0.09 against −150.32 ± 0.20 and −173.62 ± 0.39 against −150.46 ± 0.28; each edge −155 to −166 dBc/Hz in the four bands outside the line's, and in the line's band (60 to 200 kHz) 68.5 to 92.4 % of the twins: the line at 67,383 Hz is in every record of every group, the deck's own.

The single bins of the fundamental (`edge_steps.near_carrier`, one segment of 3.6 kHz ENBW a record):

| Offset | Chain | Every source | Share | Left | Twins | Passives | Every source | Share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| +10 kHz | −156.09 ± 4.67 | −146.01 ± 2.91 | 9.8 % | −146.46 | −11.31 ± 1.76 | −162.77 ± 6.89 | −146.01 ± 2.91 | 2.1 % |
| +30 kHz | −148.82 ± 3.37 | −143.80 ± 0.23 | 31.5 % | −145.45 | −6.20 ± 3.14 | −172.31 ± 0.98 | −143.80 ± 0.23 | 0.1 % |
| +100 kHz | −156.39 ± 2.73 | −154.62 ± 1.45 | 66.5 % | −159.37 | −2.34 ± 4.19 | −175.52 ± 1.19 | −154.62 ± 1.45 | 0.8 % |
| +1 MHz | −151.53 ± 0.56 | −151.76 ± 0.74 | 105.4 % | under 0 | +0.26 ± 1.30 | −174.29 ± 0.18 | −151.76 ± 0.74 | 0.6 % |

The stage in the same bins: −147.45 ± 0.95 against −146.01 ± 2.91 at +10 kHz (71.8 %; −146.60 against −149.83 in the first realization and −148.50 against −144.01 in the second), −148.22 ± 4.08 against −143.80 ± 0.23 at +30 kHz, −156.00 ± 0.80 against −154.62 ± 1.45 at +100 kHz and −156.16 ± 7.94 against −151.76 ± 0.74 at +1 MHz.

1. **The row's quantity is the chain's white floor with the chain's sources alone.** From 7 to 20 kHz the chain's records read −150.68 and −151.97 dBc/Hz against their twins' −148.83 and −145.84: at the −151.55 floor of their own jitter and at the −151.1 computed for the decks' content (section 27's period averages at the `T/800` hold: thermal noise −151.15 with 1/f noise −173.23), within 0.3 dB pooled. Their 1/f noise as the decks inject it leaves nothing above the floor; Section 27 found −152.69 for it when it follows the switching, which the decks do not inject; added to −151.15 it would raise the computed level by 2.3 dB, so this reading says nothing about that term. What the every-source records read above the floor at +10 kHz is therefore in the other groups' sources.
2. **Each edge's noise at +10 kHz is nine tenths the other groups'.** The chain holds 9.4 and 14.7 % of the rising and the falling edge's power from 7 to 20 kHz and 5.8 to 9.8 % from 20 to 60 kHz; record by record the twins differ by 8.3 to 12.3 dB, tightly (±0.02 to ±1.4). The output chain's own sources set each edge at −142 to −146 dBc/Hz there; with every source each reads −133 to −135, the level section 33 read.
3. **What the other groups add is pulse-width modulation.** Taken in quadrature, the other groups leave −133.90 dBc/Hz in the rising edge and −133.38 in the falling one, −133.75 in their half-distance and −149.16 in their mean: 15 dB between each edge and the mean. Section 33 read the correlation of the two edges at −0.92 on the every-source `T/800` records; here it is shown to be the sustaining stage's and the passives' sources that move the edges against each other, the chain's own sources leaving a mean 8 dB under each edge (−143.73 and −141.02 against −151.28).
4. **Above the line's band the chain's share of each edge falls again**: 24.7 and 17.3 % from 200 to 600 kHz and 41.6 and 33.0 % from 600 kHz to 1.8 MHz, by 3.8 to 7.6 dB record by record, where its share of the mean is 73.2 and 82.5 %. The stage's sources are in the edges' white noise too, to 1.8 MHz.
5. **In the bin at +10 kHz one chain record stands 13 dB under its twin and the other 9.5 dB** (−162.90 against −149.83 and −153.56 against −144.01): a single bin of one segment has the two degrees of freedom section 33 notes, and the bands are the reading.

### What this makes of section 38's item 2

1. **Over these two realizations the 4.8 dB of section 38 are in the sustaining stage's sources as the decks inject them.** With the chain's sources alone the row's quantity reads its white floor in the band of the row (−151.28 ± 0.64 against a computed −151.1); with the stage's alone it reads −150.47 ± 0.56, 21.65 dB over the −172.12 computed for them; the passives' deck reads the deck (−162.11 ± 0.94). The three add in power to −147.69 dBc/Hz against the every-source records' −147.08 ± 1.50: within the every-source records' own scatter. The agreement is of the pooled levels: from 7 to 20 kHz the group sum stands 1.17 dB above its every-source twin in r01 and 1.87 dB below it in r02. Nor does it exclude a transfer path the groups share, since independent sources add in power through the same path. What the deck locates: what the sources leave in the mean of the two edges at +10 kHz above the −151.4 dBc/Hz computed for the decks' content comes with the sustaining stage's and its bias's injected sources, through a transfer section 31's bench does not compute.
2. **Section 31's computation of the stage's sources' transfer is 22 dB under what they leave in the mean and 38 to 39 dB under each edge.** The stage's 1/f noise through the carrier's shift is computed at −172.68 dBc/Hz at +10 kHz and the thermal noise of the candidate in the motional branch at −181.23 at this carrier ([sustaining-noise-20261223.csv](sustaining-noise-20261223.csv), 23,999,915 Hz), −172.12 together, against −150.47 in the mean of the edges and −133.87 and −133.25 in each edge alone. The path the bench holds still, the candidate at its DC operating point with the pair balanced and the crystal complete, does not carry the stage's sources to the output chain's edges as the switching candidate does: the stage's sources stand 8.2 dB over the white floor of their own jitter in the mean (−151.18 dBc/Hz above it) and 24.8 dB over it in each edge.
3. **The PERIOD-JITTER reading's uncomputed part is the stage's too.** 0.7558 ± 0.0018 of the 1.8876 ps is the stage's sources' (0.1603 of the variance; the chain 0.8287 and the passives 0.0065: 0.9955 together), where section 31 computes 0.00005 ps for the stage's thermal path. Section 34's amplitude control showed this part to fall with the injected sources; it is now placed in one group of them.
4. **What the chain's sources make of the reading stands.** The white floor of the period jitter, −151.55 dBc/Hz from 1.7183 ps, is the chain's sources' and agrees with section 27's chain in its own deck (1.70 and 1.77 ps at the two holds) and stands 0.4 dB under the −151.15 computed for its period averages at the `T/800` hold. The flow's PERIOD-JITTER reading at nominal N is the output chain's white noise at the edges and the sustaining stage's sources, in the variance 83 to 17.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `groups-chain` | `klt-sim-35d6bc8e9917` | `simlong` | m6i.4xlarge | 2 | 04:19:07 | 2013 to 2007 a unit |
| `groups-stage` | `klt-sim-75e5150cfcdd` | `simlong` | m6i.4xlarge | 2 | 04:20:11 | reclaimed by Spot at 04:49:04, 1720 s in |
| `groups-stage` (again) | `klt-sim-660c7dbf8f45` | `simlong` | m6i.4xlarge | 2 | 05:18:12 | 2206 to 2109 a unit |
| `groups-passives` | `klt-sim-00a3bed47208` | `simlong` | m6i.4xlarge | 2 | 04:39:27 | 1015 to 1018 a unit |

1. The three pools were first submitted together at 04:06 UTC, during the fleet's 600 s capacity wait, and refused `batch_no_capacity` before any launch: 224 vCPU running against the 224 vCPU budget with 32 to 96 vCPU held by the other two asks (2am#10327 counts a sibling ask's unconfirmed admission). Submitted one after the other from 04:17, `groups-chain` was admitted at its second ask (04:19:18 UTC), `groups-stage` at its second (04:20:22) and `groups-passives` at its seventh (04:39:39), each `--submit-only --wait-for-capacity 600`.
2. `groups-stage` was reclaimed by Spot 1720 s in, before either unit finished (`klt sim --job-status`: `interrupted`, "spot reclamation notice received; job did not complete"), and an attach to it waits on nothing that will come; it was resubmitted as `klt-sim-660c7dbf8f45` at 05:17 UTC and admitted at its first ask.
3. `dgrp_t800_chain_r01` and `dgrp_t800_stage_r01` also ran on this host through `klt sim`'s local backend, 2638.0 and 2416.5 s, their exports the fleet's by SHA-256.

### What remains

This list replaces that of section 46.

1. Where in the sustaining stage's fifteen instances the reading is: in smaller sets (the bias network's leads `mnm`, `miref`, `mnbd`, `mpbd`, which lead section 31's bench; the pair `mdp1`, `mdp2` with its tail and mirror; the enable devices), each as a group's deck at `T/800`, two realizations and 2100 to 2200 s a unit on the fleet.
2. The path by which the stage's sources become pulse-width modulation at CLK_OUT, each edge at −133.5 and their mean at −150.5 dBc/Hz, when section 31's bench computes −172.1 for them in the crystal's phase: whether the stage's noise rides the oscillation's amplitude into the buffer's threshold (section 46's conversion, a tenth of the direct path, and the buffer's offset), or the stage's output node's own noise at the buffer's input; a bench that holds the candidate on its switching trajectory, as `buffer_deck` does for the chain (section 27), is the computation to make.
3. The red departure under 6 kHz, which does not fall with the sources (section 46's item 2); this section's bands start at 7 kHz and do not read it.
4. Section 46's items 1, 3, 4 and 5: the PHASE-NOISE row at `T/800` (twelve more records at the row's length, each over the fleet's unit ceiling as one unit); section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows, and the sources that follow the switching in the fifteen instances. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the three recorded jobs are attached and every unit is read again and held to the four committed tables; nothing is launched.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/source_groups.py" compose groups-chain groups-stage groups-passives   # each request dry-runs valid
python3 "$record/source_groups.py" read groups-chain klt-sim-35d6bc8e9917 --workers 2 > /tmp/groups-chain.csv
python3 "$record/source_groups.py" read groups-stage klt-sim-660c7dbf8f45 --workers 2 > /tmp/groups-stage.csv
python3 "$record/source_groups.py" read groups-passives klt-sim-00a3bed47208 --workers 2 > /tmp/groups-passives.csv
python3 "$record/source_groups.py" verify --workers 2   # every row but the wall time, against the archive
python3 "$record/source_groups.py" summary
cd sim/tests
python3 -m unittest test_noise.SourceGroups
```

To run the decks again instead, from another fresh checkout (a directory takes one run), submit and attach the ids the submissions return:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/source_groups.py" compose groups-chain groups-stage groups-passives
for job in groups-chain groups-stage groups-passives; do
    id=$(klt sim "$record/_build/fleet/groups/$job/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json |
         python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
    echo "$job $id"
    echo "$id" > "$record/_build/fleet/groups/$job/job-id"
done
# once all three jobs report done (klt sim --job-status):
for job in groups-chain groups-stage groups-passives; do
    python3 "$record/source_groups.py" read "$job" "$(cat "$record/_build/fleet/groups/$job/job-id")" --workers 2 > "/tmp/$job.csv"
done
python3 "$record/source_groups.py" verify --workers 2
```

## 48. The sustaining stage read in three sets on the `T/800` deck: the bias and reference network's sources are the pulse-width modulation of CLK_OUT and four fifths of the stage's period jitter, and the pair's sources are the rest — 2026-12-27

**The pulse-width modulation of CLK_OUT at +10 kHz is the bias and reference network's.** Section 47 read the candidate's sources in three groups and found the sustaining stage's fifteen instances to hold the period jitter the other two groups leave (0.7558 ± 0.0018 ps), the mean of the two edges from 7 to 20 kHz at −150.47 ± 0.56 dBc/Hz and each edge alone at the every-source level, moving against the other. Here those fifteen instances are read in three sets, each deck being section 47's `stage` deck with nothing changed but which of its instances carry their sources, so that every source kept has the stream, shift and level the stage's deck gives it and a set's record is the stage record's twin in what it carries. With the five instances of the bias and reference network alone (`mnm`, `mnbd`, `mpbd`, `miref`, `mref`: 10 sources), the rising edge from 7 to 20 kHz reads **−134.21 ± 0.13 dBc/Hz against the stage's −133.87 ± 1.11, the falling edge −132.48 ± 0.11 against −133.25 ± 2.01 and their half-distance −133.34 ± 0.14 against −133.64 ± 1.59** (92.3, 119.3 and 107.2 % of the stage's power; record by record −0.21 ± 0.97, +1.22 ± 1.90 and +0.59 ± 1.45 dB), **16.8 and 18.5 dB over their mean, −151.02 ± 1.16**: the edges move against each other and their mean is quiet, the modulation section 47 found, whole. With the pair's five instances alone (`mdp1`, `mdp2`, `mtail`, `mlm`, `mlr`: 10 sources) each edge stands 7.3 to 10.4 dB under the stage's records (−144.30 ± 1.83 and −140.57 ± 2.33 against −133.87 ± 1.11 and −133.25 ± 2.01; record by record −10.67 ± 2.93 and −7.47 ± 4.34 dB), as the output chain's sources did in section 47; with the five enable devices alone (6 sources) each edge stands 26 dB under them (−160.19 ± 4.53 and −158.97 ± 3.23; record by record −28.21 ± 3.42 and −26.37 ± 1.22 dB), at the deck's own reading.

**The period jitter is four fifths the bias network's, and the sets add in quadrature.** The filtered period RMS over the two realizations is **0.6760 ± 0.0062 ps with the bias network's sources, against the stage twins' 0.7558 ± 0.0018 ps: 80.0 % of the variance; 0.3285 ± 0.0018 ps with the pair's (18.9 %) and 0.0976 ± 0.0017 ps with the enable devices' (1.7 %)**. The three add in quadrature to **0.7579 ps against the stage's 0.7558 ± 0.0018: 100.6 % of the variance**, and to 16.1 % of the every-source 1.8876 ± 0.0007. In every block of 1000 raw periods the bias network's decks read 0.64 to 0.70 ps, the pair's 0.31 to 0.34 and the enable devices' 0.09 to 0.10.

**The row's quantity stands 23 dB over what section 31 computes for the pair's and the bias network's sources alike, and does not partition in power between them over two realizations.** The mean of the two edges from 7 to 20 kHz reads **−152.80 ± 2.09 dBc/Hz with the pair's sources and −151.02 ± 1.16 with the bias network's**, against the stage's −150.47 ± 0.56 and the every-source −147.08 ± 1.50. What section 31 computes for the two sets in the crystal's phase is alike, −175.71 and −174.63 (`stage_groups.py computed`: the 1/f noise through the carrier's shift at −175.94 and −175.47 with the thermal noise of the motional branch at −188.49 and −182.20), and the readings are alike: **22.91 and 23.61 dB over it**. The pair's set holds 58.5 % of the stage's power in the mean and the bias network's 88.0 %, so together 146.5 %: the three sets add in power to −148.58 dBc/Hz, 1.9 dB above the stage records' −150.47 ± 0.56 and 1.5 dB below the every-source records' −147.08 ± 1.50. Record by record the sum stands +3.54 dB above the stage's record in the first realization and −0.04 dB in the second (+1.31 and −4.15 dB against the every-source twins). The edges do add in power: the three sets' sums from 7 to 20 kHz are −133.80, −131.85 and −132.83 dBc/Hz in the rising edge, the falling edge and their half-distance, against the every-source −133.47 ± 0.67, −132.69 ± 0.68 and −133.23 ± 0.01, record by record −0.92 to +1.75 dB from them.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800` with `trtol` 1/16 on the dense streams, 800 exported samples per period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms: section 47's `dgrp_t800_stage_r01` and `r02` with their instances read in sets. The settling rows are [stage-groups-20261227.csv](stage-groups-20261227.csv), the block states [stage-groups-states-20261227.csv](stage-groups-states-20261227.csv), the single bins [stage-groups-offsets-20261227.csv](stage-groups-offsets-20261227.csv) and the two edges over the bands [stage-groups-edges-20261227.csv](stage-groups-edges-20261227.csv); `stage_groups.py summary` prints everything below beside the stage's records of section 47 and the every-source records of sections 28, 29 and 33 at the same realizations. A level over two records is their power mean; the ± beside it is the standard error of the arithmetic mean of the two dB values.

### The sets

`noise.dut_injection` takes `only`, the names of the instances and resistors that carry their sources (section 47); `seeded_pair.deck` passes it with `crystal=False` to leave the crystal noiseless under them. Every source of the full injection keeps its place whether it is kept or not, so a kept source's card is the stage deck's own, byte for byte, and the header names the subset (`source_only=`). The sets partition the candidate's fifteen: `pair` the differential pair `mdp1` and `mdp2` with its tail current source `mtail` and its mirror load `mlm` and `mlr` (5 white and 5 flicker sources), `bias` the bias and reference network, `mnm`, `mnbd` and `mpbd` with `miref` and the diode `mref` that make `vref` (5 and 5), and `enable` the five enable devices `menn`, `menp`, `menip`, `menin` and `mpdn` (5 and 1: `menn` alone carries 1/f noise above a hundredth of its thermal noise). Section 47's item 1 named the bias network's leads `mnm`, `miref`, `mnbd` and `mpbd`; `mref` is set with them here, as the diode their current flows in. The every-source deck of realization 1 still composes to `f049327201f42f75` and the stage's to `2d25bcece6efe267`.

| Unit | Set | Sources | Deck (first 16) | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw period RMS (ps) | `jit.txt` (first 16) |
|---|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `dsub_t800_pair_r01` | pair | 10 | `ab9667f014a977dc` | 1387.4 | yes | +0.055 | 4.632198 | 2.738635 | 0.3303 | `abc0a34e0b0100bb` |
| `dsub_t800_pair_r02` | pair | 10 | `b7af3cde481fc007` | 1382.3 | yes | +0.093 | 4.632095 | 2.738580 | 0.3258 | `d1f61a485ac8cfd1` |
| `dsub_t800_bias_r01` | bias | 10 | `be3226178b051235` | 1367.8 | yes | +0.140 | 4.632188 | 2.738635 | 0.6824 | `cb7b9305100a753a` |
| `dsub_t800_bias_r02` | bias | 10 | `d06fe6a7260caf6d` | 1373.7 | yes | −0.111 | 4.632169 | 2.738621 | 0.6709 | `497b1d9505603138` |
| `dsub_t800_enable_r01` | enable | 6 | `cbb3bd37f4f45437` | 1130.2 | yes | +0.043 | 4.632129 | 2.738598 | 0.0925 | `314d762842d081ab` |
| `dsub_t800_enable_r02` | enable | 6 | `d6d39d7c76be5466` | 1122.4 | yes | +0.113 | 4.632131 | 2.738597 | 0.0938 | `69d4fc3a25ad593a` |
| `dgrp_t800_stage_r01` (section 47) | every instance of the stage | 26 | `2d25bcece6efe267` | 2205.8 | yes | +0.102 | 4.632257 | 2.738670 | 0.7595 | `d02605bf6031d8c3` |
| `dgrp_t800_stage_r02` (section 47) | every instance of the stage | 26 | `b376457ebfba8cca` | 2108.8 | yes | +0.006 | 4.632134 | 2.738598 | 0.7555 | `7ea511e5560bbfef` |

1. **The sets' decks are settled at the stage's operating point.** Swing 4.632095 to 4.632198 V and motional RMS current 2.738580 to 2.738635 mA against the stage's 4.632134 to 4.632257 V and 2.738598 to 2.738670 mA; adjacent-window period change −0.111 to +0.140 ppm, and no block of 1000 raw periods alternates in any record. The decks cost 1382 to 1387 s with the pair's ten sources, 1368 to 1374 s with the bias network's ten and 1122 to 1130 s with the enable devices' six, where the stage's twenty-six cost 2109 to 2206 s: about 60 s a source over a 750 s deck.
2. **The line of section 33 is in every record of every set**, at 67,383 Hz on both edges (−120.91 to −122.65 dBc/Hz rising, 14 to 46 dB over its neighbours), the deck's own: in its band from 60 to 200 kHz the sets' records read 87 to 92 % (pair), 99.6 % (bias) and 90.0 % (enable) of their stage twins' power in the mean, and in the two lowest bands the three sets read apart, the bias set at the stage's level in each edge and the enable set 26 dB under it.
3. **No set gives the solver a step pattern of its own.** The sets' decks accept 12,791,154 to 12,916,611 steps against their stage twins' 12,734,177 to 12,877,974 and the every-source 12,869,901 to 12,883,697: within 1 % of the every-source count, where section 47 found the chain's white sources to set the step at the clock's edges.

### The period jitter

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter; the twins are section 47's stage records at the same realizations. The share is the set's variance over its twins'; the remainder is what is left in quadrature.

| Realization | Pair (ps) | Stage (ps) | Share | Bias (ps) | Stage (ps) | Share | Enable (ps) | Stage (ps) | Share |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.3303 | 0.7576 | 0.1901 | 0.6822 | 0.7576 | 0.8109 | 0.0959 | 0.7576 | 0.0160 |
| 2 | 0.3266 | 0.7539 | 0.1877 | 0.6697 | 0.7539 | 0.7891 | 0.0993 | 0.7539 | 0.0173 |
| **pooled** | **0.3285 ± 0.0018** | **0.7558 ± 0.0018** | **0.1889** | **0.6760 ± 0.0062** | **0.7558 ± 0.0018** | **0.8000** | **0.0976 ± 0.0017** | **0.7558 ± 0.0018** | **0.0167** |

1. **The bias network's sources hold four fifths of the stage's period jitter.** 0.6760 ± 0.0062 ps of 0.7558 ± 0.0018; the white floor of the bias network's own jitter is −159.66 dBc/Hz and the stage twins' −158.69. Of the every-source reading (1.8876 ± 0.0007 ps) the set holds 12.8 % of the variance, the pair 3.0 % and the enable devices 0.3 %: section 47's 0.766 ps, what its chain and passives leave of the every-source reading, is the stage's 0.7558, of which 0.676 ps is the bias network's, 0.33 the pair's and 0.10 the enable devices', in quadrature.
2. **The three sets add in quadrature to the stage's reading**: 0.7579 ps against 0.7558 ± 0.0018, 100.6 % of the variance, where section 47's three groups added to 99.5 % of the every-source reading. The period jitter of the candidate's deck is additive in the variance down to its instances: the output chain 82.9 %, the bias network 12.8 %, the pair 3.0 %, the passives 0.7 % and the enable devices 0.3 % of the every-source variance, 99.7 % together.
3. **The enable devices' 0.0976 ps is their own and white.** The source-free `T/800` deck wanders 0.0206 to 0.0469 ps raw in its windows (sections 35 to 37) and the enable set's raw RMS is 0.0925 to 0.0938 ps, in every block 0.09 to 0.10 ps: above the deck's own wander, with a white floor of −176.46 dBc/Hz. Of the five only `menn` conducts at the enabled operating point (48.6 µA through the bias branch, section 30); the deck puts its noise current across its own drain-source port, and the set reads 26 dB under the bias network's in each edge: a switch with its gate at VDD, whose channel may take most of that current itself, is a conjecture the record does not test.

### The two edges over the bands

The bands and the four sequences are those of section 33: the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`). `set` is the power mean of the set's two records and `stage` that of section 47's stage records at the same realizations, each with the standard error of its mean; `share` is the set's power over the stage's; `left` is what the stage's records read beyond the set, in quadrature (`under 0` where the set holds the whole); `twins` is the difference record by record. Levels in dBc/Hz.

| Band | Sequence | Pair | Stage | Share | Left | Twins |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −144.30 ± 1.83 | −133.87 ± 1.11 | 9.0 % | −134.28 | −10.67 ± 2.93 |
| `7k` | falling | −140.57 ± 2.33 | −133.25 ± 2.01 | 18.5 % | −134.14 | −7.47 ± 4.34 |
| `7k` | **fundamental** | **−152.80 ± 2.09** | **−150.47 ± 0.56** | **58.5 %** | **−154.29** | **−2.78 ± 2.65** |
| `7k` | duty | −142.43 ± 2.18 | −133.64 ± 1.59 | 13.2 % | −134.25 | −9.03 ± 3.78 |
| `20k` | rising | −147.53 ± 0.63 | −135.61 ± 0.44 | 6.4 % | −135.90 | −11.95 ± 0.19 |
| `20k` | falling | −142.88 ± 0.30 | −133.66 ± 0.50 | 11.9 % | −134.21 | −9.21 ± 0.19 |
| `20k` | **fundamental** | **−154.71 ± 0.33** | **−151.00 ± 0.69** | **42.6 %** | **−153.41** | **−3.66 ± 0.35** |
| `20k` | duty | −145.07 ± 0.39 | −134.62 ± 0.47 | 9.0 % | −135.04 | −10.43 ± 0.08 |
| `200k` | fundamental | −160.41 ± 0.24 | −156.51 ± 0.08 | 40.7 % | −158.79 | −3.91 ± 0.31 |
| `600k` | fundamental | −161.32 ± 0.14 | −158.35 ± 0.23 | 50.5 % | −161.41 | −2.96 ± 0.37 |

The bias network beside the same twins:

| Band | Sequence | Bias | Stage | Share | Left | Twins |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −134.21 ± 0.13 | −133.87 ± 1.11 | 92.3 % | −145.01 | −0.21 ± 0.97 |
| `7k` | falling | −132.48 ± 0.11 | −133.25 ± 2.01 | 119.3 % | under 0 | +1.22 ± 1.90 |
| `7k` | **fundamental** | **−151.02 ± 1.16** | **−150.47 ± 0.56** | **88.0 %** | **−159.69** | **−0.67 ± 1.71** |
| `7k` | duty | −133.34 ± 0.14 | −133.64 ± 1.59 | 107.2 % | under 0 | +0.59 ± 1.45 |
| `20k` | rising | −135.93 ± 0.48 | −135.61 ± 0.44 | 92.9 % | −147.09 | −0.33 ± 0.05 |
| `20k` | falling | −134.02 ± 0.27 | −133.66 ± 0.50 | 92.0 % | −144.65 | −0.34 ± 0.23 |
| `20k` | **fundamental** | **−151.94 ± 0.42** | **−151.00 ± 0.69** | **80.6 %** | **−158.13** | **−0.90 ± 1.10** |
| `20k` | duty | −134.96 ± 0.36 | −134.62 ± 0.47 | 92.6 % | −145.92 | −0.33 ± 0.11 |
| `200k` | fundamental | −158.95 ± 0.21 | −156.51 ± 0.08 | 57.1 % | −160.19 | −2.44 ± 0.14 |
| `600k` | fundamental | −161.69 ± 0.11 | −158.35 ± 0.23 | 46.3 % | −161.06 | −3.34 ± 0.12 |

The enable devices beside the same twins: each edge −158.97 ± 3.23 to −163.91 ± 2.47 dBc/Hz from 7 to 20 kHz (0.1 to 0.3 % of the stage's power; record by record −26.37 ± 1.22 to −30.66 ± 0.88 dB under their twins) and −161.73 ± 0.58 to −167.30 ± 0.38 from 20 to 60 kHz; the mean −161.51 ± 4.74 and −168.33 ± 0.49 against the stage's −150.47 ± 0.56 and −151.00 ± 0.69 (7.9 and 1.9 %), −170.87 ± 0.08 and −176.82 ± 0.33 in the two highest bands.

The single bins of the fundamental (`edge_steps.near_carrier`, one segment of 3.6 kHz ENBW a record), beside the stage twins:

| Offset | Pair | Stage | Share | Bias | Stage | Share | Enable | Stage | Share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| +10 kHz | −153.34 ± 2.56 | −147.45 ± 0.95 | 25.7 % | −149.78 ± 5.71 | −147.45 ± 0.95 | 58.5 % | −161.92 ± 6.41 | −147.45 ± 0.95 | 3.6 % |
| +30 kHz | −155.31 ± 0.03 | −148.22 ± 4.08 | 19.5 % | −148.47 ± 4.04 | −148.22 ± 4.08 | 94.4 % | −166.17 ± 2.55 | −148.22 ± 4.08 | 1.6 % |
| +100 kHz | −161.86 ± 1.55 | −156.00 ± 0.80 | 26.0 % | −153.45 ± 0.36 | −156.00 ± 0.80 | 180.2 % | −176.28 ± 1.08 | −156.00 ± 0.80 | 0.9 % |
| +1 MHz | −163.94 ± 3.38 | −156.16 ± 7.94 | 16.7 % | −156.84 ± 2.81 | −156.16 ± 7.94 | 85.5 % | −179.78 ± 6.64 | −156.16 ± 7.94 | 0.4 % |

1. **Each edge is the bias network's at the frequencies of the row.** From 7 to 20 kHz and from 20 to 60 kHz the bias set holds 92.0 to 92.9 % of the stage's power in the rising edge and 92.0 to 119.3 % in the falling one, record by record within −0.34 ± 0.23 to +1.22 ± 1.90 dB of their twins, tightly where the band has many bins (from 20 to 60 kHz: −0.33 ± 0.05 and −0.34 ± 0.23 dB). The pair's set holds 6.4 to 18.5 % and the enable devices' 0.1 to 0.3 %. Beside the every-source records of section 29 the bias set holds 79.1 to 84.3 % of the rising edge's power and 74.5 to 104.8 % of the falling one's from 7 to 60 kHz, 65.1 to 68.2 % from 200 to 600 kHz and 50.5 to 52.4 % from 600 kHz to 1.8 MHz, and 7.5 to 13.7 % of their mean in the two highest bands.
2. **What the bias network's sources add is pulse-width modulation and nothing else.** With them alone the rising edge stands 16.81 dB and the falling edge 18.54 dB over their mean (−134.21 and −132.48 against −151.02), and from 20 to 60 kHz 16.01 and 17.92 dB (−135.93 and −134.02 against −151.94). The pair's sources leave 8.50 and 12.23 dB between each edge and their mean (−144.30 and −140.57 against −152.80), the output chain's own 7.55 and 10.26 in section 47 (−143.73 and −141.02 against −151.28).
3. **In the bin at +10 kHz the sets scatter as single bins do** (two degrees of freedom a segment, section 33): the pair's records read −151.50 and −156.61 dBc/Hz, the bias network's −147.07 and −158.49, against their stage twins' −146.60 and −148.50. The bands are the reading.
4. **At +1 MHz the bias network's set reads −156.84 ± 2.81 against the stage's −156.16 ± 7.94** (85.5 % of its power) and the pair's −163.94 ± 3.38 (16.7 %), as their shares of the jitter have them: the white floor of each set's own jitter is −159.66 and −165.93 dBc/Hz.

### What this makes of section 47's items 1 and 2

1. **Section 47's item 1 is answered at the level of the stage's three functions.** Of the stage's 0.7558 ps of period jitter the bias and reference network's five instances hold 0.6760, the pair's 0.3285 and the enable devices' 0.0976, in quadrature the whole. Of the pulse-width modulation of CLK_OUT from 7 to 60 kHz, each edge at −133 to −136 dBc/Hz, the bias and reference network holds 92 to 119 % of the power and the other two sets 0.1 to 18.5 %.
2. **The path of the pulse-width modulation is the reference's, not the crystal's.** Section 31's bench computes the bias network's sources into the crystal's phase at −174.63 dBc/Hz at +10 kHz, and their set reads −151.02 ± 1.16 in the mean of the edges and −134.21 ± 0.13 and −132.48 ± 0.11 in each edge alone: 40 and 42 dB over the computed, with the two edges 16.8 and 18.5 dB over their mean. A noise that moves the two edges against each other and leaves their mean is a displacement of the clock's duty cycle, and the reference is where the candidate sets the DC level of XOUT against the buffer's fixed trip point: `vref` is the diode `mref`'s voltage fed by `miref`, the loop forces XIN to it and the feedback resistor carries it to XOUT. That is the path to compute, and it is a computation still to make (section 47's item 2): a bench that holds the candidate on its switching trajectory and reads the shift of each edge under a slow displacement of `vref`, as `buffer_deck` does for the chain (section 27) and as section 30 read the carrier's shift under a constant current. This section locates the sources; it does not compute the transfer.
3. **The pair's sources reach the row's quantity by a path 23 dB above section 31's bench, as the bias network's do.** The two sets' computed contents in the crystal's phase are 1.07 dB apart (−175.71 and −174.63) and their readings of the mean 1.78 dB apart (−152.80 ± 2.09 and −151.02 ± 1.16): the bench under-reads both alike. Section 47's 21.65 dB between the stage's reading and its computed content is therefore not one set's transfer that the bench leaves out; it is in the path both sets share to the mean of the edges, through the oscillation. The pair's set also reaches each edge 31 and 35 dB over its computed content (−144.30 and −140.57 against −175.71), 8.5 to 12.2 dB under their mean.
4. **The mean of the edges does not add in power between the pair and the bias network over two realizations.** The sets hold 58.5 and 88.0 % of the stage's power in the mean from 7 to 20 kHz; the three add to −148.58 dBc/Hz against the stage records' −150.47 ± 0.56, record by record +3.54 dB above the stage's record in r01 and −0.04 dB in r02, and +1.31 and −4.15 dB against the every-source twins. The edges do add in power, to −0.92 to +1.75 dB of the every-source twins record by record. Either the pair's and the bias network's contributions to the phase are not independent over a realization, or the stage record's own scatter over two realizations (r01 −151.06 and r02 −149.95) is the whole of it: the pair's two records read −151.19 and −155.38 in the mean, 4.2 dB apart. Two realizations do not say which; eight would, at 1370 to 1390 s a unit.
5. **The enable devices are out of both rows' content.** 1.7 % of the stage's period jitter and 0.1 to 0.3 % of each edge's power from 7 to 60 kHz: their deck reads the deck (−161.51 ± 4.74 in the mean, within the −153.61 to −166.30 dBc/Hz the source-free `T/800` deck reads in its six windows, section 37). Their sources may stay out of a cheaper deck for the row's records; the bias network's and the pair's may not.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Launched (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `stage-pair` | `klt-sim-81af2c226475` | `sim` | m6i.4xlarge | 2 | 07:41:18 | 1400 |
| `stage-bias` | `klt-sim-1519e9cd0c93` | `sim` | m6i.4xlarge | 2 | 07:41:49 | 1385 |
| `stage-enable` | `klt-sim-6d5219af8365` | `sim` | none | 2 | 07:41:55 | refused `batch_no_capacity` at six asks over its 600 s wait |
| `stage-enable` (again) | `klt-sim-88b065a874c0` | `sim` | c6i.4xlarge | 2 | 07:52:32, admitted 07:56:31 | 1142 |

1. **The pools ran on the `sim` profile, not `simlong`.** A set's deck carries a third of the stage's 26 sources, which ran 2109 to 2206 s as one unit (section 47), and section 47's recorded times, about 60 s a source over a 750 s deck, put a set's at 1100 to 1400 s: under the `sim` profile's ceiling with its unit bound at 3000 s. The pools were first composed on `simlong`; the pair's was submitted at 07:37 UTC (`klt-sim-950b59cbf087`) and held at the launch, 64 vCPU already running in the `simlong` slice against its `BATCH_SIMLONG_MAX_VCPU=64`. That submission was withdrawn before any launch, the other two were not submitted on `simlong`, and the pools were recomposed on `sim`, whose slice had room. The units ran 1122 to 1387 s.
2. **The pair's and the bias network's pools were admitted at their first ask** (07:41:23 and 07:41:55 UTC). The enable pool, submitted at 07:41:55, was refused `batch_no_capacity` at six asks over its 600 s wait (208 to 240 vCPU running against the 224 vCPU budget, with 32 to 96 vCPU held by other launches not yet in the inventory) and was submitted again at 07:52:32 and admitted at 07:56:31, at its first ask.
3. Every record was read from the fleet's export (`read`, `collect`) and `verify` holds the four tables to the six sealed exports. No unit was repeated on this host.

### What remains

This list replaces that of section 47.

1. The path of the pulse-width modulation, now located in the bias and reference network: a bench that holds the candidate on its switching trajectory and reads the shift of each edge of CLK_OUT under a slow displacement of `vref` and of the bias currents (section 47's item 2), to hold against the bias set's −134.21 ± 0.13 and −132.48 ± 0.11 dBc/Hz in the edges and −151.02 ± 1.16 in their mean.
2. Within the bias network, the reference (`miref` and `mref`, four sources) against the leads (`mnm`, `mnbd`, `mpbd`, six): two decks at `T/800`, two realizations, about 1300 s a unit on the `sim` profile.
3. Whether the mean of the edges adds in power between the pair's and the bias network's sources: eight realizations of each at `T/800`, about 1370 to 1390 s a unit.
4. The path by which the pair's sources reach the mean of the edges 23 dB over section 31's bench, which the bias network's share: the harmonics of the impulse sensitivity that section 30 left uncomputed, on the switching trajectory.
5. Section 47's items 3 and 4: the red departure under 6 kHz; the PHASE-NOISE row at `T/800` (twelve more records at the row's length, each over the fleet's unit ceiling as one unit); section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the three recorded jobs are attached and every unit is read again and held to the four committed tables; nothing is launched.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/stage_groups.py" compose stage-pair stage-bias stage-enable   # each request dry-runs valid
python3 "$record/stage_groups.py" read stage-pair klt-sim-81af2c226475 --workers 2 > /tmp/stage-pair.csv
python3 "$record/stage_groups.py" read stage-bias klt-sim-1519e9cd0c93 --workers 2 > /tmp/stage-bias.csv
python3 "$record/stage_groups.py" read stage-enable klt-sim-88b065a874c0 --workers 2 > /tmp/stage-enable.csv
python3 "$record/stage_groups.py" collect --workers 2
python3 "$record/stage_groups.py" verify --workers 2   # every row but the wall time, against the archive
python3 "$record/stage_groups.py" computed
python3 "$record/stage_groups.py" summary
cd sim/tests
python3 -m unittest test_noise.StageGroups
```

To run the decks again instead, from another fresh checkout (a directory takes one run), submit and attach the ids the submissions return:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/stage_groups.py" compose stage-pair stage-bias stage-enable
for job in stage-pair stage-bias stage-enable; do
    id=$(klt sim "$record/_build/fleet/stage/$job/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json |
         python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
    echo "$job $id"
    echo "$id" > "$record/_build/fleet/stage/$job/job-id"
done
# once all three jobs report done (klt sim --job-status):
for job in stage-pair stage-bias stage-enable; do
    python3 "$record/stage_groups.py" read "$job" "$(cat "$record/_build/fleet/stage/$job/job-id")" --workers 2 > "/tmp/$job.csv"
done
python3 "$record/stage_groups.py" collect --workers 2
python3 "$record/stage_groups.py" verify --workers 2
```

## 49. The bias and reference network in two sets at `T/800`, and the modulation's path: the three leads' sources are the pulse-width modulation of CLK_OUT, the reference's a seventh of it, and a displacement of `vref` moves the two edges against each other by 5 ns/V, which predicts the records to within 0.1 to 4 dB — 2026-12-27

**The pulse-width modulation of CLK_OUT at +10 kHz is the three leads'.** Section 48 found the bias and reference network's five instances to hold the modulation whole and left two questions: where in the network it is (its item 2) and what path carries it to the edges (its item 1). Here the five instances are read in two sets, each deck being section 48's `bias` deck with nothing changed but which of its instances carry their sources: the reference (`miref` and the diode `mref` that make `vref`: 4 sources) and the leads (`mnm`, `mnbd` and `mpbd`: 6). With the leads' sources alone the rising edge from 7 to 20 kHz reads **−133.27 ± 1.48 dBc/Hz against the bias network's −134.21 ± 0.13 and the falling edge −132.28 ± 1.86 against −132.48 ± 0.11** (124.2 and 104.7 % of its power; record by record +0.70 ± 1.35 and −0.19 ± 1.75 dB), their half-distance −132.79 ± 1.71 against −133.34 ± 0.14, and both at the every-source level (−133.47 ± 0.67 and −132.69 ± 0.68). With the reference's sources alone each edge reads **−141.98 ± 0.61 and −142.27 ± 0.52**, 7.8 and 9.8 dB under the bias network's records (16.7 and 10.5 % of its power) and 14.1 and 13.8 dB over their own mean, −156.04 ± 2.56: a seventh of the modulation, in the same opposition. The filtered period RMS is **0.5907 ± 0.0052 ps with the leads' sources and 0.3313 ± 0.0010 ps with the reference's, against the bias network's 0.6760 ± 0.0062 (76.4 and 24.0 % of the variance); the two add in quadrature to 0.6773 ps, 100.4 % of it.**

**The path is `vref`'s, and it is computed here to within 0.1 to 4 dB.** A current source into `vref` in the deterministic `T/800` deck of section 35 (`sbase_t800`, which the deck without a current reproduces byte for byte) displaces `vref` by nothing, by a constant and by sinusoids at 10 kHz and 30 kHz. A constant 11.15 mV moves the rising edge 56.5 ps earlier and the falling edge 54.6 ps later: half the distance of the edges shifts by **55.57 ± 0.01 ps, 4.96 ns/V**, their mean by less than 1 ps. At 10 kHz (11.19 mV) the rising edge carries **61.43 ps and the falling 65.57 ps in antiphase (3.24 rad apart), 5.49 and 5.86 ns/V, their mean 3.82 ps** (24 dB under each); at 30 kHz 64.86 and 74.00 ps, 5.79 and 6.61 ns/V, their mean 4.91 ps. The AC bench of the candidate at its operating point with a unit current across each instance's drain-source port, the port the decks inject, gives the impedance of `vref` (22.39 kΩ, the reference diode's own) and each instance's transfer to it: at +10 kHz the reference's sources as the decks inject them give `vref` **1.83e-14 V²/Hz and the leads' 2.62e-13, 11.6 dB apart** (the leads' 1/f noise, 2.7e-22 to 3.0e-22 A²/Hz at the offset, fourteen to twenty times the reference's, reaches `vref` through `mpbd` and `miref`). Through the decks' transfer that is **−142.03 and −141.46 dBc/Hz for the reference's edges, against the records' −141.98 ± 0.61 and −142.27 ± 0.52; −130.48 and −129.91 for the leads', against −133.27 ± 1.48 and −132.28 ± 1.86; and −130.18 and −129.62 for the network's, against −134.21 ± 0.13 and −132.48 ± 0.11**: within 0.1 to 4.0 dB, where section 31's bench stands 22 to 30 dB under the same records in the mean of the edges. The mean is not predicted: the path gives it −166.16, −154.61 and −154.32 dBc/Hz and the records read −156.04 ± 2.56, −152.69 ± 0.19 and −151.02 ± 1.16, so the 23 dB of sections 47 and 48 are not in `vref` and remain in the path the sources share through the oscillation.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every noise deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800` with `trtol` 1/16 on the dense streams, 800 exported samples per period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms: section 48's `dsub_t800_bias_r01` and `r02` with their instances read in sets. The settling rows are [bias-groups-20261227.csv](bias-groups-20261227.csv), the block states [bias-groups-states-20261227.csv](bias-groups-states-20261227.csv), the single bins [bias-groups-offsets-20261227.csv](bias-groups-offsets-20261227.csv) and the two edges over the bands [bias-groups-edges-20261227.csv](bias-groups-edges-20261227.csv); the four deterministic decks' rows are [vref-path-20261227.csv](vref-path-20261227.csv) and the AC bench's [vref-transfer-20261227.csv](vref-transfer-20261227.csv). `bias_groups.py summary` prints the sets beside the bias network's, the stage's and the every-source records at the same realizations, and `vref_path.py summary` the decks' transfer, the bench and the prediction beside the records. A level over two records is their power mean; the ± beside it is the standard error of the arithmetic mean of the two dB values.

### The sets

`noise.dut_injection` takes `only` (section 47) and `seeded_pair.deck` passes it with `crystal=False`; the sets partition section 48's `bias` set: `reference` the PMOS current source `miref` into the diode `mref` (2 white and 2 flicker sources), `leads` the NMOS mirror `mnm` and its diode `mnbd` with the PMOS diode `mpbd` (3 and 3). Every source of the full injection keeps its place whether it is kept or not, so a kept source's card is the bias deck's own, byte for byte, and the header names the subset (`source_only=`). The bias deck of realization 1 still composes to `be3226178b051235`.

| Unit | Set | Sources | Deck (first 16) | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw period RMS (ps) | `jit.txt` (first 16) |
|---|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `dbn_t800_reference_r01` | reference | 4 | `6eb7ed06c3ede05f` | 807.4 | yes | +0.124 | 4.632137 | 2.738601 | 0.3312 | `474455539c2b8c16` |
| `dbn_t800_reference_r02` | reference | 4 | `ebda3edd4d077ec9` | 821.6 | yes | +0.086 | 4.632140 | 2.738604 | 0.3320 | `b7a97cd09f27ebac` |
| `dbn_t800_leads_r01` | leads | 6 | `dd8747a58d6f5e44` | 937.6 | yes | +0.069 | 4.632181 | 2.738630 | 0.5960 | `fd97e71bba289a82` |
| `dbn_t800_leads_r02` | leads | 6 | `7291e48fb15e51bd` | 886.6 | yes | −0.106 | 4.632158 | 2.738612 | 0.5856 | `10e47c729af29015` |
| `dsub_t800_bias_r01` (section 48) | every instance of the network | 10 | `be3226178b051235` | 1367.8 | yes | +0.140 | 4.632188 | 2.738635 | 0.6824 | `cb7b9305100a753a` |
| `dsub_t800_bias_r02` (section 48) | every instance of the network | 10 | `d06fe6a7260caf6d` | 1373.7 | yes | −0.111 | 4.632169 | 2.738621 | 0.6709 | `497b1d9505603138` |

1. **The sets' decks are settled at the network's operating point.** Swing 4.632137 to 4.632181 V and motional RMS current 2.738601 to 2.738630 mA against the bias network's 4.632169 to 4.632188 V and 2.738621 to 2.738635 mA; adjacent-window period change −0.106 to +0.124 ppm, and no block of 1000 raw periods alternates in any record. The decks cost 807 to 822 s with the reference's four sources and 887 to 938 s with the leads' six on a c7i.4xlarge, where the network's ten cost 1368 to 1374 s on an m6i.4xlarge.
2. **The line of section 33 is in every record of every set**, at 67,383 Hz on both edges (−121.06 to −122.20 dBc/Hz rising, 15 to 29 dB over its neighbours), the deck's own; the band from 60 to 200 kHz holds it and is read by neither set.
3. **No set gives the solver a step pattern of its own.** The sets' decks accept 12,787,682 to 12,895,167 steps against the bias network's 12,791,154 to 12,873,592 and the every-source 12,869,901 to 12,883,697: within 0.7 % of the every-source count.

### The period jitter

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter; the twins are section 48's bias records at the same realizations. The share is the set's variance over its twins'; the remainder is what is left in quadrature.

| Realization | Reference (ps) | Network (ps) | Share | Leads (ps) | Network (ps) | Share |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.3302 | 0.6822 | 0.2340 | 0.5959 | 0.6822 | 0.7632 |
| 2 | 0.3323 | 0.6697 | 0.2462 | 0.5854 | 0.6697 | 0.7646 |
| **pooled** | **0.3313 ± 0.0010** | **0.6760 ± 0.0062** | **0.2401** | **0.5907 ± 0.0052** | **0.6760 ± 0.0062** | **0.7635** |

1. **The leads' sources hold three quarters of the network's period jitter and the reference's the rest.** 0.5907 ± 0.0052 and 0.3313 ± 0.0010 ps of 0.6760 ± 0.0062; in quadrature 0.6773 ps, 100.4 % of the variance (99.7 % in the first realization and 101.0 % in the second). The white floor of the leads' own jitter is −160.83 dBc/Hz, the reference's −165.85 and the network's −159.66. In every block of 1000 raw periods the reference's decks read 0.32 to 0.34 ps and the leads' 0.56 to 0.62.
2. **Of the every-source reading (1.8876 ± 0.0007 ps) the leads hold 9.8 % of the variance and the reference 3.1 %**: the network's 12.8 % (section 48) is the leads' 9.8 and the reference's 3.1.

### The two edges over the bands

The bands and the four sequences are those of section 33: the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`). `set` is the power mean of the set's two records and `network` that of section 48's bias records at the same realizations, each with the standard error of its mean; `share` is the set's power over the network's; `left` is what the network's records read beyond the set, in quadrature (`under 0` where the set holds the whole); `twins` is the difference record by record. Levels in dBc/Hz.

| Band | Sequence | Reference | Network | Share | Left | Twins |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −141.98 ± 0.61 | −134.21 ± 0.13 | 16.7 % | −135.01 | −7.81 ± 0.48 |
| `7k` | falling | −142.27 ± 0.52 | −132.48 ± 0.11 | 10.5 % | −132.96 | −9.82 ± 0.40 |
| `7k` | **fundamental** | **−156.04 ± 2.56** | **−151.02 ± 1.16** | **31.5 %** | **−152.67** | **−5.58 ± 1.41** |
| `7k` | duty | −142.31 ± 0.69 | −133.34 ± 0.14 | 12.7 % | −133.93 | −9.02 ± 0.55 |
| `20k` | rising | −149.01 ± 0.33 | −135.93 ± 0.48 | 4.9 % | −136.15 | −13.07 ± 0.16 |
| `20k` | falling | −148.09 ± 0.42 | −134.02 ± 0.27 | 3.9 % | −134.19 | −14.09 ± 0.16 |
| `20k` | **fundamental** | **−167.03 ± 0.73** | **−151.94 ± 0.42** | **3.1 %** | **−152.07** | **−15.14 ± 1.15** |
| `20k` | duty | −148.59 ± 0.38 | −134.96 ± 0.36 | 4.3 % | −135.15 | −13.63 ± 0.01 |
| `200k` | fundamental | −168.29 ± 0.33 | −158.95 ± 0.21 | 11.6 % | −159.49 | −9.34 ± 0.12 |
| `600k` | fundamental | −171.67 ± 0.15 | −161.69 ± 0.11 | 10.1 % | −162.15 | −9.97 ± 0.26 |

The leads beside the same twins:

| Band | Sequence | Leads | Network | Share | Left | Twins |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −133.27 ± 1.48 | −134.21 ± 0.13 | 124.2 % | under 0 | +0.70 ± 1.35 |
| `7k` | falling | −132.28 ± 1.86 | −132.48 ± 0.11 | 104.7 % | under 0 | −0.19 ± 1.75 |
| `7k` | **fundamental** | **−152.69 ± 0.19** | **−151.02 ± 1.16** | **68.1 %** | **−155.99** | **−1.52 ± 0.96** |
| `7k` | duty | −132.79 ± 1.71 | −133.34 ± 0.14 | 113.4 % | under 0 | +0.22 ± 1.57 |
| `20k` | rising | −137.08 ± 0.40 | −135.93 ± 0.48 | 76.8 % | −142.26 | −1.14 ± 0.09 |
| `20k` | falling | −135.03 ± 0.06 | −134.02 ± 0.27 | 79.2 % | −140.84 | −1.01 ± 0.20 |
| `20k` | **fundamental** | **−152.28 ± 0.52** | **−151.94 ± 0.42** | **92.3 %** | **−163.05** | **−0.36 ± 0.10** |
| `20k` | duty | −136.03 ± 0.21 | −134.96 ± 0.36 | 78.1 % | −141.55 | −1.06 ± 0.16 |
| `200k` | rising | −144.27 ± 0.30 | −143.66 ± 0.28 | 86.7 % | −152.43 | −0.62 ± 0.02 |
| `200k` | falling | −142.27 ± 0.45 | −141.74 ± 0.38 | 88.6 % | −151.16 | −0.54 ± 0.08 |
| `200k` | **fundamental** | **−159.33 ± 0.49** | **−158.95 ± 0.21** | **91.6 %** | **−169.69** | **−0.41 ± 0.28** |
| `200k` | duty | −143.26 ± 0.39 | −142.70 ± 0.34 | 87.8 % | −151.83 | −0.57 ± 0.05 |
| `600k` | rising | −148.55 ± 0.08 | −147.57 ± 0.02 | 79.8 % | −154.52 | −0.98 ± 0.06 |
| `600k` | falling | −146.50 ± 0.13 | −145.71 ± 0.12 | 83.4 % | −153.51 | −0.79 ± 0.02 |
| `600k` | **fundamental** | **−162.00 ± 0.11** | **−161.69 ± 0.11** | **93.2 %** | **−173.38** | **−0.30 ± 0.00** |
| `600k` | duty | −147.56 ± 0.11 | −146.68 ± 0.07 | 81.8 % | −154.08 | −0.87 ± 0.04 |

The reference's edges from 200 to 600 kHz read −153.89 ± 0.05 and −152.71 ± 0.02 dBc/Hz (23.3 and 19.9 % of the network's power) and its half-distance −153.33 ± 0.03 (21.6 %); from 60 to 200 kHz −152.28 ± 0.28, −151.13 ± 0.30 and −151.77 ± 0.29 (13.7, 11.5 and 12.4 %). In the band from 60 to 200 kHz both sets read the deck's line at the network's level (the reference 88.6 to 94.4 % of its power in each edge, the leads 99.6 to 101.3 %) and the band is not the sources'.

The single bins of the fundamental (`edge_steps.near_carrier`, one segment of 3.6 kHz ENBW a record), beside the network twins:

| Offset | Reference | Network | Share | Leads | Network | Share |
|---|---:|---:|---:|---:|---:|---:|
| +10 kHz | −160.32 ± 1.02 | −149.78 ± 5.71 | 8.8 % | −148.74 ± 2.66 | −149.78 ± 5.71 | 127.0 % |
| +30 kHz | −172.78 ± 1.02 | −148.47 ± 4.04 | 0.4 % | −150.26 ± 4.79 | −148.47 ± 4.04 | 66.3 % |
| +100 kHz | −166.04 ± 0.83 | −153.45 ± 0.36 | 5.5 % | −153.70 ± 0.93 | −153.45 ± 0.36 | 94.3 % |
| +1 MHz | −180.51 ± 1.86 | −156.84 ± 2.81 | 0.4 % | −156.62 ± 3.33 | −156.84 ± 2.81 | 105.1 % |

1. **Each edge is the leads' at the frequencies of the row.** From 7 to 20 kHz the leads' set holds 104.7 to 124.2 % of the network's power in each edge, record by record within −0.19 ± 1.75 to +0.70 ± 1.35 dB of their twins, and from 20 to 60 kHz 76.8 to 79.2 %, record by record −1.14 ± 0.09 to −1.01 ± 0.20 dB. Beside the every-source records of section 29 the leads' set holds 104.7 to 109.7 % of each edge's power from 7 to 20 kHz and 59.0 to 60.7 % from 20 to 60 kHz. The reference's set holds 3.9 to 16.7 %.
2. **What the reference's sources add is the same modulation at a seventh of the power.** With them alone the rising edge stands 14.06 dB and the falling edge 13.77 dB over their mean (−141.98 and −142.27 against −156.04), and from 20 to 60 kHz 18.02 and 18.94 dB (−149.01 and −148.09 against −167.03). The leads' sources stand 19.42 and 20.41 dB over their mean (−133.27 and −132.28 against −152.69), the network's 16.81 and 18.54 in section 48.
3. **Within the network the two sets add in power.** In each edge from 7 to 20 kHz the reference's 16.7 and 10.5 % and the leads' 124.2 and 104.7 % sum to 1.49 and 0.62 dB above the network's records; from 20 to 60 kHz 0.88 and 0.80 dB under; from 200 to 600 kHz 0.02 and 0.01 dB from them. In the mean of the edges the reference holds **31.5 % of the network's power from 7 to 20 kHz and the leads 68.1 %: 99.6 % together, −151.04 against −151.02 ± 1.16 dBc/Hz**, record by record −5.58 ± 1.41 and −1.52 ± 0.96 dB under their twins; from 20 to 60 kHz 3.1 and 92.3 % (95.4 %) and from 200 to 600 kHz 11.6 and 91.6 % (103.2 %).
4. **In the single bins the sets scatter as single bins do** (section 33): the reference's records read −159.42 and −161.46 dBc/Hz at +10 kHz, the leads' −146.85 and −152.16, against their network twins' −147.07 and −158.49. The bands are the reading.

### The path: `vref` to the two edges

Four deterministic decks on this host through `klt sim`'s local backend, each section 35's `T/800` reference (`sbase_t800`: no source, `trtol` 1/16, 800 samples a period, the settled start and the 0.55 ms enabled interval of section 29's `split-800` decks) with a current source `Idis 0 vref` inside the subcircuit, `v(x1.vref)` saved and exported to `nodes.txt`, and nothing else changed: without its card a deck composes to section 35's `397a9daafe864bc6`, and the deck with no current exports the record `545f145bccf174d8`, section 35's `sbase_t800` byte for byte. The crossings of CLK_OUT at half supply are read per period over the first 10,000 (`settled_records.grid_edges`), and a sinusoid is fitted to each sequence on the uniform grid of the periods beside a line (the two in one normal system lose a 1e-11 s modulation to a 1e-4 s constant, and a sequence fitted against its own times is a straight line).

| Unit | Card | Deck (first 16) | Run (s) | `jit.txt` (first 16) | Period (ps) | Half the distance of the edges (ps) | `v(vref)` (V) |
|---|---|---|---:|---|---:|---:|---:|
| `vref_t800_ref` | nothing | `f9e4e3b7765ed55c` | 778.3 | `545f145bccf174d8` | 41666.813893 | 13736.4092 ± 0.0062 | 1.698883 |
| `vref_t800_dc` | a constant 0.5 µA | `f0ffd315c24418de` | 782.7 | `f34aa630f0d1115a` | 41666.813776 | 13791.9746 ± 0.0056 | 1.710028 |
| `vref_t800_10k` | a 10 kHz sinusoid of 0.5 µA | `b4ed833d66d5e40f` | 785.1 | `c9149a15aba3f5e6` | 41666.818707 | 13737.4956 ± 0.4535 | |
| `vref_t800_30k` | a 30 kHz sinusoid of 0.5 µA | `cdd1274ac72e21ca` | 783.3 | `52c3b306e511962b` | 41666.808717 | 13737.9544 ± 0.4911 | |

1. **A constant displacement moves the two edges against each other and not their mean.** The constant 0.5 µA raises `v(vref)` by 11.145 mV over the last 520 cycles (1.710028 against 1.698883 V), where the AC bench gives 11.194 mV at the 22.39 kΩ of the reference diode's port. The rising edge of CLK_OUT moves 56.5 ps earlier and the falling edge 54.6 ps later, each against its own deck's period: half the distance of the edges shifts by **55.57 ± 0.01 ps, 4.96 ns/V at the bench's displacement and 4.99 at the export's**, and their mean by 1.0 ps, 2 % of it. The half-distance's own RMS in these decks is 0.56 and 0.62 ps, the export's interpolation of the crossing on a 52 ps grid.
2. **At 10 kHz the displacement reaches both edges in antiphase and their mean 24 dB less.** The fitted amplitudes per 11.19 mV of `vref`: the rising edge **61.43 ps at +2.705 rad and the falling 65.57 ps at −0.538 rad**, 3.24 rad apart, **5.49 and 5.86 ns/V**; half their distance 63.42 ps (5.67 ns/V); their mean **3.82 ps (0.34 ns/V), 24.1 and 24.7 dB under the edges**. At 30 kHz (11.19 mV): 64.86 ps at −1.202 rad and 74.00 ps at +1.888 rad, 3.09 rad apart, **5.79 and 6.61 ns/V**; half their distance 69.41 ps (6.20 ns/V); their mean 4.91 ps (0.44 ns/V), 22.4 and 23.6 dB under. The transfer rises 1.16 dB from the constant to 10 kHz and 0.78 dB more to 30 kHz, as the feedback resistor's carry of XOUT's level to XIN against the 8 pF load gives it (a zero near 20 kHz: 1.12 at 10 kHz and 1.34 at 30 kHz).
3. **The AC bench puts the leads' noise at `vref` 11.6 dB over the reference's at +10 kHz.** The candidate at its enabled operating point with a unit AC current across each instance's drain-source port (`vref_path.bench_deck`, section 31's circuit): the reference diode's own port gives the impedance of `vref`, 22.39 kΩ, flat from 1 mHz to 1 MHz within 3.1 %, and the other four instances' currents reach `vref` through it within 1.0 dB of 1:1 (`miref` 22.38 kΩ, `mpbd` 22.33, `mnm` 22.18, `mnbd` 19.90 kΩ at +10 kHz). With the PSDs the decks inject, the period-average thermal and the 1/f fit of `switching-sources.json`, `vref` reads **1.83e-14 V²/Hz from the reference's sources and 2.62e-13 from the leads'** at +10 kHz (2.80e-13 together; 6.66e-15 and 9.29e-14 at +30 kHz), and of the leads' 1.47e-13 is `mnm`'s, 1.07e-13 `mnbd`'s and 0.08e-13 `mpbd`'s: the two NMOS leads' 1/f noise at the offset, 2.97e-22 and 2.70e-22 A²/Hz, is fourteen to twenty times the reference's 1.51e-23 and 1.94e-23, and `mpbd`'s, 1.41e-23, is at the reference's.

The levels the path gives (the transfer of each edge at the offset times the bench's `vref` noise, in the row's units) beside the records in the bands:

| Set | Offset | `vref` (dB V²/Hz) | Rising, predicted | Rising, record | Falling, predicted | Falling, record | Mean, predicted | Mean, record |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| reference | +10 kHz (7 to 20 kHz) | −137.37 | −142.03 | −141.98 ± 0.61 | −141.46 | −142.27 ± 0.52 | −166.16 | −156.04 ± 2.56 |
| leads | +10 kHz (7 to 20 kHz) | −125.82 | −130.48 | −133.27 ± 1.48 | −129.91 | −132.28 ± 1.86 | −154.61 | −152.69 ± 0.19 |
| network | +10 kHz (7 to 20 kHz) | −125.53 | −130.18 | −134.21 ± 0.13 | −129.62 | −132.48 ± 0.11 | −154.32 | −151.02 ± 1.16 |
| reference | +30 kHz (20 to 60 kHz) | −141.76 | −145.95 | −149.01 ± 0.33 | −144.80 | −148.09 ± 0.42 | −168.37 | −167.03 ± 0.73 |
| leads | +30 kHz (20 to 60 kHz) | −130.32 | −134.50 | −137.08 ± 0.40 | −133.36 | −135.03 ± 0.06 | −156.92 | −152.28 ± 0.52 |
| network | +30 kHz (20 to 60 kHz) | −130.02 | −134.20 | −135.93 ± 0.48 | −133.06 | −134.02 ± 0.27 | −156.62 | −151.94 ± 0.42 |

1. **The reference's edges are predicted to within 0.1 and 0.8 dB at the row's offset** (−142.03 and −141.46 against −141.98 ± 0.61 and −142.27 ± 0.52 from 7 to 20 kHz), the leads' 2.8 and 2.4 dB over their records and the network's 4.0 and 2.9 dB over its. From 20 to 60 kHz the prediction stands 1.7 to 3.3 dB over every record. The prediction is at one offset and the records are band means of spectra whose 1/f part falls across the band, by 0.6 dB from 7 to 20 kHz and 1.5 dB from 20 to 60 kHz for the leads; the rest is the bench's: the instances' currents are read at the static operating point, not over the switching trajectory, and the decks' own PSDs are period averages.
2. **The ordering and the opposition are the path's.** Each set's two edges are predicted alike, as the records read them (the reference's 0.6 dB apart in prediction and 0.3 in the records, the leads' 0.6 and 1.0), and the mean of the edges 24 dB under them, as the decks' sinusoid puts it; the leads' edges 11.6 dB over the reference's in the bench and 8.7 and 10.0 dB in the records from 7 to 20 kHz, 11.9 and 13.1 dB from 20 to 60 kHz.
3. **The mean of the edges is not the path's.** The bench gives it −166.16, −154.61 and −154.32 dBc/Hz at +10 kHz for the reference, the leads and the network, and the records read −156.04 ± 2.56, −152.69 ± 0.19 and −151.02 ± 1.16: 1.9 to 10.1 dB over. What section 31 computes for the two sets in the crystal's phase is −186.26 and −174.94 (`bias_groups.py computed`: the 1/f noise through the carrier's shift at −194.36 and −175.53, the thermal noise of the motional branch at −186.99 and −183.96), 30.22 and 22.25 dB under the records' means. The 23 dB of sections 47 and 48 between a reading of the mean and its computed content are in neither `vref` nor the carrier's shift as the benches read them.

### What this makes of section 48's items

1. **Section 48's item 2 is answered: the modulation is the leads'.** Of the network's modulation of each edge from 7 to 60 kHz the three leads' sources hold 77 to 124 % of the power and the reference's 4 to 17 %; of its period jitter 76.4 % and 24.0 %; of its mean from 7 to 20 kHz 68.1 % and 31.5 %. Within the network the two sets add in power in every sequence and band to within 1.5 dB over two realizations, where the pair's and the network's did not in section 48: the non-addition there is between the pair and the network.
2. **Section 48's item 1 is answered for the edges: the path is the reference's level at XOUT against the buffer's fixed trip point, and it is computed.** A displacement of `vref` moves the two edges against each other by 5 ns/V, with their mean 24 dB quieter, and the leads' 1/f noise mirrored into `vref` through `mpbd` and `miref` gives each edge's level to within 0.1 to 4 dB. A cheaper deck for the row's records may leave the reference's sources out of the edges but not of the mean (31.5 % of the network's power there, and 24.0 % of its period jitter).
3. **The leads' sources reach the mean 22 dB over section 31's bench and the reference's 30 dB over**, as the pair's did 23 dB over: the mean of the edges has a path through the oscillation that no bench here reads, and it is the row's quantity.
4. **The enable devices stay out** (section 48): 1.7 % of the stage's period jitter.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Admitted (UTC) | Wall (s) |
|---|---|---|---|---:|---:|---:|
| `bias-reference` | `klt-sim-588081b11e66` | `sim` | c7i.4xlarge | 2 | 10:19:50 | 833 |
| `bias-leads` | `klt-sim-4d787960ca57` | `sim` | c7i.4xlarge | 2 | 10:27:05 | 949 |

1. **Both pools were submitted at 10:16:18 UTC under `--wait-for-capacity 600` on the `sim` profile** and refused `batch_no_capacity` at three asks (the reference's: 192 to 224 vCPU running with 32 in flight and 32 held by other launches against the 224 vCPU budget) and at five (the leads': 208 to 224 vCPU running with up to 64 held) before each was admitted at its next ask. The four deterministic decks ran on this host, four at a time, 778 to 785 s each; the first attempt at them saved a node that does not exist at the top level (`vref` for `x1.vref`), exported no `nodes.txt` and was refused by the seal; those runs are not records.
2. Every record was read from the fleet's export (`read`, `collect`) and `verify` holds the four tables to the two sealed exports, and `vref_path.py verify` the decks' table to the four sealed local runs. No fleet unit was repeated on this host.

### What remains

This list replaces that of section 48.

1. The mean of the edges, the row's quantity: a path that reads it, since `vref`'s (here) and the carrier's shift (section 31) together stand 1.3 to 10.1 dB and 22 to 30 dB under the records. The harmonics of the impulse sensitivity on the switching trajectory (section 48's item 4) are the uncomputed one.
2. Within the leads, `mnm` and `mnbd` against `mpbd`: the bench puts `mpbd` 15 dB under the other two together at +10 kHz; two decks at `T/800`, two realizations, about 900 s a unit on the `sim` profile.
3. The prediction's 2 to 4 dB over the leads' records: the instances' currents over the switching trajectory rather than at the static operating point, as section 27's chain reads them, and the transfer at more offsets than 10 kHz and 30 kHz (a deck each, 780 s on a host).
4. Eight realizations of the pair's, the leads' and the reference's decks at `T/800` (section 48's item 3): whether the mean adds in power between the pair's and the network's sources, and the scatter of the leads' edges (±1.5 and ±1.9 dB over two records). About 810 to 1390 s a unit.
5. Section 47's items 3 and 4: the red departure under 6 kHz; the PHASE-NOISE row at `T/800` (twelve more records at the row's length, each over the fleet's unit ceiling as one unit); section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the two recorded jobs are attached and every unit is read again and held to the four committed tables; the four decks and the five benches run on the host; nothing is launched on the fleet.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/bias_groups.py" compose bias-reference bias-leads   # each request dry-runs valid
python3 "$record/bias_groups.py" read bias-reference klt-sim-588081b11e66 --workers 2 > /tmp/bias-reference.csv
python3 "$record/bias_groups.py" read bias-leads klt-sim-4d787960ca57 --workers 2 > /tmp/bias-leads.csv
python3 "$record/bias_groups.py" collect --workers 2
python3 "$record/bias_groups.py" verify --workers 2   # every row but the wall time, against the archive
python3 "$record/bias_groups.py" computed
python3 "$record/bias_groups.py" summary
for unit in vref_t800_ref vref_t800_dc vref_t800_10k vref_t800_30k; do python3 "$record/vref_path.py" local "$unit"; done
python3 "$record/vref_path.py" read
python3 "$record/vref_path.py" bench
python3 "$record/vref_path.py" verify
python3 "$record/vref_path.py" summary
cd sim/tests
python3 -m unittest test_noise.BiasGroups test_noise.VrefPath
```

To run the pools again instead, from another fresh checkout (a directory takes one run), submit and attach the ids the submissions return:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/bias_groups.py" compose bias-reference bias-leads
for job in bias-reference bias-leads; do
    id=$(klt sim "$record/_build/fleet/bias/$job/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json |
         python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
    echo "$job $id"
    echo "$id" > "$record/_build/fleet/bias/$job/job-id"
done
# once both jobs report done (klt sim --job-status):
for job in bias-reference bias-leads; do
    python3 "$record/bias_groups.py" read "$job" "$(cat "$record/_build/fleet/bias/$job/job-id")" --workers 2 > "/tmp/$job.csv"
done
python3 "$record/bias_groups.py" collect --workers 2
python3 "$record/bias_groups.py" verify --workers 2
```

## 50. The three leads in two sets at `T/800`, and the transfer at four more offsets: the pulse-width modulation of CLK_OUT is the NMOS bias branch's, the PMOS diode's sources 2.5 % of its power in each edge, and the transfer of `vref` to each edge saturates by 60 kHz, the path predicting the edges to within 1 dB from 200 kHz to 1.8 MHz — 2026-12-27

**The pulse-width modulation of CLK_OUT at +10 kHz is the NMOS bias branch's.** Section 49 found the three leads' sources to hold the modulation and left the leads undivided: its bench put the noise the PMOS diode `mpbd` gives `vref` 15 dB under the NMOS mirror `mnm` and its diode `mnbd` together, and its item 2 asked whether the decks read that split. Here the three are read in two sets, each deck being section 49's `leads` deck with nothing changed but which of its instances carry their sources: the NMOS bias branch (`mnm` and `mnbd`: 4 sources) and the PMOS diode (`mpbd`: 2 sources). With the branch's sources alone the rising edge from 7 to 20 kHz reads **−133.55 ± 1.53 dBc/Hz against the leads' −133.27 ± 1.48 and the falling edge −132.33 ± 1.87 against −132.28 ± 1.86** (93.8 and 99.0 % of their power; record by record −0.30 ± 0.05 and −0.05 ± 0.01 dB), and from 20 to 60 kHz −136.81 ± 0.47 and −134.70 ± 0.42 against −137.08 ± 0.40 and −135.03 ± 0.06 (106.3 and 107.8 %). With the diode's sources alone each edge reads **−149.24 ± 2.22 and −147.90 ± 3.00**, 15.7 and 15.6 dB under the branch's (2.5 and 2.7 % of the leads' power), 16.0 and 17.4 dB over their own mean, −165.28 ± 0.44: the same modulation at a fortieth of the power, in the same opposition. The filtered period RMS is **0.5250 ± 0.0043 ps with the branch's sources and 0.2670 ± 0.0006 ps with the diode's, against the leads' 0.5907 ± 0.0052 (79.0 and 20.4 % of the variance); the two add in quadrature to 0.5890 ps, 99.4 % of it.** Section 49's path, given the two sets, puts their edges 2.3 to 3.5 dB over the records at +10 kHz and 1.2 to 2.9 dB over at +30 kHz, and their ordering 15.2 dB apart where the records read 15.6 to 16.7 dB.

**The transfer of `vref` to each edge saturates by 60 kHz, and the path predicts each edge to within 1 dB from 200 kHz to 1.8 MHz.** Section 49 read the transfer on deterministic decks at 10 kHz and 30 kHz alone. Here the same deck, section 35's `T/800` reference with a 0.5 µA sinusoid into `vref`, runs at 60 kHz, 100 kHz, 350 kHz and 1 MHz on the fleet. Per 11.19 mV of `vref` the rising edge carries **65.28, 65.38, 65.05 and 62.30 ps and the falling 75.15, 75.41, 75.10 and 71.83 ps, 5.83 and 6.71 ns/V at 60 kHz, 5.84 and 6.74 at 100 kHz, 5.83 and 6.73 at 350 kHz and 5.74 and 6.62 at 1 MHz**, against 5.49 and 5.86 at 10 kHz: the transfer rises 0.5 and 1.2 dB from the row's offset to 60 kHz and holds to 350 kHz within 0.2 dB. The two edges stay in antiphase (3.07 to 3.12 rad apart) and their mean 21 to 24 dB under them. With the transfer at each band's own offset, the path predicts the three sets' edges from 200 to 600 kHz **to within 0.4 dB** (−152.40, −151.15 for the reference against its −152.28, −151.13; −143.91, −142.66 for the leads against −144.27, −142.27; −143.34, −142.09 for the network against −143.66, −141.74) **and from 600 kHz to 1.8 MHz to within 1.0 dB**, where at +10 kHz and +30 kHz it stands 0.1 to 4.0 dB over the records. The mean of the edges the path under-reads by 3.5 to 6.9 dB in those bands, as it does at the row's offset.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every noise deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800` with `trtol` 1/16 on the dense streams, 800 exported samples per period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms: section 49's `dbn_t800_leads_r01` and `r02` with their instances read in sets. The settling rows are [lead-groups-20261227.csv](lead-groups-20261227.csv), the block states [lead-groups-states-20261227.csv](lead-groups-states-20261227.csv), the single bins [lead-groups-offsets-20261227.csv](lead-groups-offsets-20261227.csv) and the two edges over the bands [lead-groups-edges-20261227.csv](lead-groups-edges-20261227.csv); the four deterministic decks' rows are [vref-offsets-20261227.csv](vref-offsets-20261227.csv) and the path's prediction in every band [vref-offset-transfer-20261227.csv](vref-offset-transfer-20261227.csv). `lead_groups.py summary` prints the sets beside the leads' records at the same realizations, the bias network's and the every-source ones, and the path's prediction for each; `vref_offsets.py summary` the transfer at every offset and the prediction beside the records in every band. A level over two records is their power mean; the ± beside it is the standard error of the arithmetic mean of the two dB values.

### The sets

`noise.dut_injection` takes `only` (section 47) and `seeded_pair.deck` passes it with `crystal=False`; the sets partition section 49's `leads` set: `nmirror` the NMOS mirror `mnm` with its diode `mnbd`, the bias branch `XRBIAS` feeds and whose current the branch sets (2 white and 2 flicker sources), `pdiode` the PMOS diode `mpbd` the branch's current flows in, which mirrors it into the pair's tail and load and into the reference (1 and 1). Every source of the full injection keeps its place whether it is kept or not, so a kept source's card is the leads deck's own, byte for byte, and the header names the subset (`source_only=`). The leads deck of realization 1 still composes to `dd8747a58d6f5e44`.

| Unit | Set | Sources | Deck (first 16) | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw period RMS (ps) | `jit.txt` (first 16) |
|---|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `dld_t800_nmirror_r01` | nmirror | 4 | `1c76bb10e6a2f448` | 1097.1 | yes | +0.020 | 4.632187 | 2.738635 | 0.5295 | `21b65de0dba0438d` |
| `dld_t800_nmirror_r02` | nmirror | 4 | `3c649fdec35ea6e9` | 1087.7 | yes | −0.074 | 4.632170 | 2.738620 | 0.5203 | `cda2a29a8d44b38b` |
| `dld_t800_pdiode_r01` | pdiode | 2 | `a5e6473e4462f62e` | 1020.4 | yes | +0.079 | 4.632119 | 2.738592 | 0.2679 | `0c8f850ecc8b90e6` |
| `dld_t800_pdiode_r02` | pdiode | 2 | `bf5041989991abaf` | 1012.7 | yes | +0.037 | 4.632118 | 2.738592 | 0.2668 | `a21e79b07d2a29c8` |
| `dbn_t800_leads_r01` (section 49) | every lead | 6 | `dd8747a58d6f5e44` | 937.6 | yes | +0.069 | 4.632181 | 2.738630 | 0.5960 | `fd97e71bba289a82` |
| `dbn_t800_leads_r02` (section 49) | every lead | 6 | `7291e48fb15e51bd` | 886.6 | yes | −0.106 | 4.632158 | 2.738612 | 0.5856 | `10e47c729af29015` |

1. **The sets' decks are settled at the leads' operating point.** Swing 4.632118 to 4.632187 V and motional RMS current 2.738592 to 2.738635 mA against the leads' 4.632158 to 4.632181 V and 2.738612 to 2.738630 mA; adjacent-window period change −0.074 to +0.079 ppm, and no block of 1000 raw periods alternates in any record. The decks cost 1088 to 1097 s with the branch's four sources and 1013 to 1020 s with the diode's two on an m6i.4xlarge, where the leads' six cost 887 to 938 s on a c7i.4xlarge: the host is the difference, not the sources, and about 35 s a source separates the two sets on the same host.
2. **The line of section 33 is in every record of every set**, at 67,383 Hz on both edges (−120.91 to −122.33 dBc/Hz rising, 14.8 to 17.6 dB over its neighbours with the branch's sources and 32.2 to 34.4 with the diode's), the deck's own, at one level in both.
3. **No set gives the solver a step pattern of its own.** The sets' decks accept 12,783,394 to 12,941,056 steps against the leads' 12,787,682 to 12,895,167 and the every-source 12,869,901 to 12,883,697: within 0.7 % of the every-source count.

### The period jitter

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter; the twins are section 49's leads records at the same realizations. The share is the set's variance over its twins'; the remainder is what is left in quadrature.

| Realization | Branch (ps) | Leads (ps) | Share | Diode (ps) | Leads (ps) | Share |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.5293 | 0.5959 | 0.7893 | 0.2676 | 0.5959 | 0.2017 |
| 2 | 0.5206 | 0.5854 | 0.7895 | 0.2663 | 0.5854 | 0.2071 |
| **pooled** | **0.5250 ± 0.0043** | **0.5907 ± 0.0052** | **0.7899** | **0.2670 ± 0.0006** | **0.5907 ± 0.0052** | **0.2043** |

1. **The NMOS bias branch's sources hold four fifths of the leads' period jitter and the PMOS diode's the rest.** 0.5250 ± 0.0043 and 0.2670 ± 0.0006 ps of 0.5907 ± 0.0052; in quadrature 0.5890 ps, 99.4 % of the variance (99.3 % in the first realization and 99.7 % in the second). The white floor of the branch's own jitter is −161.85 dBc/Hz, the diode's −167.73 and the leads' −160.83. In every block of 1000 raw periods the branch's decks read 0.49 to 0.56 ps and the diode's 0.26 to 0.28.
2. **Of the every-source reading (1.8876 ± 0.0007 ps) the branch holds 7.7 % of the variance and the diode 2.0 %**: the leads' 9.8 % (section 49) is the branch's 7.7 and the diode's 2.0.
3. **The diode's jitter is its own.** 0.2670 ps is 5 to 13 times the source-free `T/800` deck's raw wander (0.0206 to 0.0469 ps, sections 35 to 37), in every block alike, and its blocks' lag-1 autocorrelation (−0.04 to −0.14) is the branch's (−0.12 to −0.22).

### The two edges over the bands

The bands and the four sequences are those of section 33: the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`). `set` is the power mean of the set's two records and `leads` that of section 49's leads records at the same realizations, each with the standard error of its mean; `share` is the set's power over the leads'; `left` is what the leads' records read beyond the set, in quadrature (`under 0` where the set holds the whole); `twins` is the difference record by record. Levels in dBc/Hz.

| Band | Sequence | Branch | Leads | Share | Left | Twins |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −133.55 ± 1.53 | −133.27 ± 1.48 | 93.8 % | −145.37 | −0.30 ± 0.05 |
| `7k` | falling | −132.33 ± 1.87 | −132.28 ± 1.86 | 99.0 % | −152.35 | −0.05 ± 0.01 |
| `7k` | **fundamental** | **−150.88 ± 2.06** | **−152.69 ± 0.19** | **151.7 %** | **under 0** | **+1.34 ± 2.26** |
| `7k` | duty | −132.96 ± 1.71 | −132.79 ± 1.71 | 96.1 % | −146.87 | −0.17 ± 0.00 |
| `20k` | rising | −136.81 ± 0.47 | −137.08 ± 0.40 | 106.3 % | under 0 | +0.26 ± 0.07 |
| `20k` | falling | −134.70 ± 0.42 | −135.03 ± 0.06 | 107.8 % | under 0 | +0.30 ± 0.36 |
| `20k` | **fundamental** | **−152.04 ± 0.62** | **−152.28 ± 0.52** | **105.9 %** | **under 0** | **+0.24 ± 1.13** |
| `20k` | duty | −135.73 ± 0.44 | −136.03 ± 0.21 | 107.2 % | under 0 | +0.29 ± 0.23 |
| `200k` | rising | −144.67 ± 0.37 | −144.27 ± 0.30 | 91.3 % | −154.89 | −0.40 ± 0.07 |
| `200k` | falling | −142.59 ± 0.52 | −142.27 ± 0.45 | 92.9 % | −153.79 | −0.32 ± 0.06 |
| `200k` | **fundamental** | **−159.25 ± 0.50** | **−159.33 ± 0.49** | **102.0 %** | **under 0** | **+0.08 ± 0.01** |
| `200k` | duty | −143.63 ± 0.46 | −143.26 ± 0.39 | 92.0 % | −154.22 | −0.37 ± 0.07 |
| `600k` | rising | −149.34 ± 0.15 | −148.55 ± 0.08 | 83.4 % | −156.35 | −0.79 ± 0.07 |
| `600k` | falling | −147.16 ± 0.17 | −146.50 ± 0.13 | 86.0 % | −155.05 | −0.66 ± 0.04 |
| `600k` | **fundamental** | **−162.39 ± 0.02** | **−162.00 ± 0.11** | **91.4 %** | **−172.65** | **−0.39 ± 0.09** |
| `600k` | duty | −148.28 ± 0.16 | −147.56 ± 0.11 | 84.7 % | −155.70 | −0.73 ± 0.05 |

The diode beside the same twins:

| Band | Sequence | Diode | Leads | Share | Left | Twins |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −149.24 ± 2.22 | −133.27 ± 1.48 | 2.5 % | −133.38 | −16.26 ± 0.74 |
| `7k` | falling | −147.90 ± 3.00 | −132.28 ± 1.86 | 2.7 % | −132.40 | −16.19 ± 1.14 |
| `7k` | **fundamental** | **−165.28 ± 0.44** | **−152.69 ± 0.19** | **5.5 %** | **−152.94** | **−12.61 ± 0.25** |
| `7k` | duty | −148.61 ± 2.73 | −132.79 ± 1.71 | 2.6 % | −132.91 | −16.30 ± 1.02 |
| `20k` | rising | −152.72 ± 1.05 | −137.08 ± 0.40 | 2.7 % | −137.20 | −15.76 ± 0.65 |
| `20k` | falling | −151.37 ± 1.32 | −135.03 ± 0.06 | 2.3 % | −135.13 | −16.54 ± 1.26 |
| `20k` | **fundamental** | **−170.54 ± 0.74** | **−152.28 ± 0.52** | **1.5 %** | **−152.35** | **−18.29 ± 1.26** |
| `20k` | duty | −152.05 ± 1.21 | −136.03 ± 0.21 | 2.5 % | −136.14 | −16.18 ± 1.00 |
| `200k` | rising | −154.69 ± 0.05 | −144.27 ± 0.30 | 9.1 % | −144.69 | −10.41 ± 0.34 |
| `200k` | falling | −153.50 ± 0.12 | −142.27 ± 0.45 | 7.5 % | −142.61 | −11.20 ± 0.58 |
| `200k` | **fundamental** | **−169.42 ± 0.23** | **−159.33 ± 0.49** | **9.8 %** | **−159.78** | **−10.06 ± 0.72** |
| `200k` | duty | −154.19 ± 0.08 | −143.26 ± 0.39 | 8.1 % | −143.63 | −10.91 ± 0.47 |
| `600k` | rising | −156.30 ± 0.02 | −148.55 ± 0.08 | 16.8 % | −149.35 | −7.75 ± 0.09 |
| `600k` | falling | −155.18 ± 0.12 | −146.50 ± 0.13 | 13.6 % | −147.14 | −8.68 ± 0.01 |
| `600k` | **fundamental** | **−174.31 ± 0.32** | **−162.00 ± 0.11** | **5.9 %** | **−162.26** | **−12.32 ± 0.21** |
| `600k` | duty | −155.77 ± 0.06 | −147.56 ± 0.11 | 15.1 % | −148.27 | −8.21 ± 0.05 |

In the band from 60 to 200 kHz both sets read the deck's line at the leads' level: the branch 101.3 to 102.1 % of its power in each edge, in their mean and in their half-distance (−136.24 ± 0.32, −133.45 ± 0.03, −147.73 ± 1.02 and −134.84 ± 0.15), the diode 89.3 to 95.2 % (−136.78 ± 0.10, −133.75 ± 0.03, −147.98 ± 0.04 and −135.23 ± 0.07), the two together 2.8 to 3.0 dB above it; the band is not the sources', as section 49 found it for the network.

The single bins of the fundamental (`edge_steps.near_carrier`, one segment of 3.6 kHz ENBW a record), beside the leads twins:

| Offset | Branch | Leads | Share | Diode | Leads | Share |
|---|---:|---:|---:|---:|---:|---:|
| +10 kHz | −148.63 ± 1.12 | −148.74 ± 2.66 | 102.5 % | −167.74 ± 1.76 | −148.74 ± 2.66 | 1.3 % |
| +30 kHz | −148.64 ± 4.23 | −150.26 ± 4.79 | 145.0 % | −171.01 ± 3.69 | −150.26 ± 4.79 | 0.8 % |
| +100 kHz | −153.10 ± 0.53 | −153.70 ± 0.93 | 114.8 % | −174.24 ± 0.25 | −153.70 ± 0.93 | 0.9 % |
| +1 MHz | −157.96 ± 2.28 | −156.62 ± 3.33 | 73.6 % | −172.57 ± 4.90 | −156.62 ± 3.33 | 2.5 % |

1. **Each edge is the NMOS bias branch's at the frequencies of the row.** From 7 to 20 kHz the branch holds 93.8 to 99.0 % of the leads' power in each edge, record by record within −0.30 ± 0.05 and −0.05 ± 0.01 dB of their twins, and from 20 to 60 kHz 106.3 to 107.8 %. The diode's sources hold 2.5 to 2.7 % of each edge's power in the two bands, record by record 15.8 to 16.5 dB under their twins. Beside the every-source records of section 29 the branch holds 98.3 to 108.7 % of each edge's power from 7 to 20 kHz and the diode 2.7 to 3.0 %.
2. **The split is the bench's.** Section 49's AC bench puts the diode's noise at `vref` 15.18 dB under the branch's at +10 kHz and at +30 kHz alike (0.08e-13 against 2.54e-13 and 0.27e-14 against 0.90e-13 V²/Hz); the records read the diode's edges 15.69 and 15.57 dB under the branch's from 7 to 20 kHz and 15.91 and 16.67 dB from 20 to 60 kHz: within 0.4 to 1.5 dB of it, in the same ordering and the same opposition (the diode's edges 16.0 and 17.4 dB over their mean, the branch's 17.3 and 18.6 over theirs, the leads' 19.4 and 20.4 in section 49).
3. **The two sets add in power in each edge and in their half-distance, and over two realizations not in their mean.** In each edge from 7 to 60 kHz the shares sum to −0.16 to +0.42 dB of the leads' records; from 200 kHz to 1.8 MHz to −0.02 to +0.02 dB. In the mean of the edges the branch holds 151.7 % of the leads' power from 7 to 20 kHz (−150.88 ± 2.06 against −152.69 ± 0.19, record by record +1.34 ± 2.26 dB) and the diode 5.5 %, 1.96 dB together; from 20 to 60 kHz 105.9 and 1.5 % (+0.31 dB). The branch's two records read −153.42 and −149.29 in the mean, 4.1 dB apart, where the leads' read −152.69 ± 0.19: the scatter of two realizations, as section 48 found for the pair's set.
4. **The diode's mean stands at the deck's own reading.** −165.28 ± 0.44 dBc/Hz from 7 to 20 kHz, within the −153.61 to −166.30 the source-free `T/800` deck reads in its six windows (section 37), and −170.54 ± 0.74 from 20 to 60 kHz, under it; 12.6 to 18.3 dB under the leads' records. Its edges, −149.24 ± 2.22 and −147.90 ± 3.00, stand 11 dB over the enable set's (section 48), which read the deck alone. What the diode's sources add is the modulation of the edges at a fortieth of the power, and the row's quantity is not theirs to move over two records.

### The path beside the two sets

Section 49's path: the AC bench of the candidate at its operating point with a unit current across each instance's drain-source port gives the noise each set gives `vref` from the PSDs the decks inject, and the sinusoid decks' transfer of `vref` to each sequence turns it into the row's units. Given here for the two new sets at the two offsets the decks had run for:

| Set | Offset | `vref` (dB V²/Hz) | Rising, predicted | Rising, record | Falling, predicted | Falling, record | Mean, predicted | Mean, record |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| branch | +10 kHz (7 to 20 kHz) | −125.95 | −130.61 | −133.55 ± 1.53 | −130.04 | −132.33 ± 1.87 | −154.74 | −150.88 ± 2.06 |
| diode | +10 kHz (7 to 20 kHz) | −141.13 | −145.78 | −149.24 ± 2.22 | −145.22 | −147.90 ± 3.00 | −169.92 | −165.28 ± 0.44 |
| leads | +10 kHz (7 to 20 kHz) | −125.82 | −130.48 | −133.27 ± 1.48 | −129.91 | −132.28 ± 1.86 | −154.61 | −152.69 ± 0.19 |
| branch | +30 kHz (20 to 60 kHz) | −130.45 | −134.63 | −136.81 ± 0.47 | −133.49 | −134.70 ± 0.42 | −157.05 | −152.04 ± 0.62 |
| diode | +30 kHz (20 to 60 kHz) | −145.62 | −149.81 | −152.72 ± 1.05 | −148.66 | −151.37 ± 1.32 | −172.23 | −170.54 ± 0.74 |
| leads | +30 kHz (20 to 60 kHz) | −130.32 | −134.50 | −137.08 ± 0.40 | −133.36 | −135.03 ± 0.06 | −156.92 | −152.28 ± 0.52 |

1. **The prediction stands over both sets' edges as it stands over the leads'**: at +10 kHz 2.94 and 2.29 dB over the branch's records and 3.46 and 2.68 over the diode's, against the leads' 2.79 and 2.37 (section 49); at +30 kHz 2.18 and 1.21 over the branch's and 2.91 and 2.71 over the diode's, against the leads' 2.58 and 1.67. The over-prediction is not one instance's: it is 1.2 to 3.5 dB for a set of four sources, for one of two and for the six together, at the two offsets alike. The bench reads each instance's current at the static operating point, and the decks' PSDs are period averages over the switching trajectory (section 49's item 3); the two sets do not separate that.
2. **The ordering and the opposition are the path's.** The bench puts the diode's `vref` noise 15.18 dB under the branch's at both offsets, and the records read its edges 15.6 to 16.7 dB under the branch's; the path gives each set's mean 24 dB under its edges and the records 16.0 and 17.4 dB under them for the diode's, 17.3 and 18.6 for the branch's.
3. **The mean of the edges is not the path's for either set**: −154.74 and −169.92 predicted against −150.88 ± 2.06 and −165.28 ± 0.44 read at +10 kHz (3.9 and 4.6 dB under), −157.05 and −172.23 against −152.04 ± 0.62 and −170.54 ± 0.74 at +30 kHz (5.0 and 1.7 dB under). What section 31 computes for the two sets in the crystal's phase is −175.14 and −188.52 (`lead_groups.py computed`: the branch's 1/f noise through the carrier's shift at −175.54, the diode's thermal noise of the motional branch at −188.81), 24.3 and 23.2 dB under the records' means: the leads' 22.25 dB (section 49) is each set's alike.

### The transfer at four more offsets

Four deterministic decks on the fleet as one pool, each section 35's `T/800` reference (`sbase_t800`: no source, `trtol` 1/16, 800 samples a period, the settled start and the 0.55 ms enabled interval of section 29's `split-800` decks) with section 49's current source `Idis 0 vref` carrying a sinusoid and nothing else changed; through the same composition section 49's 10 kHz deck is reproduced byte for byte (`b4ed833d66d5e40f`). The crossings of CLK_OUT at half supply are read per period over the first 10,000 (`settled_records.grid_edges`) and the sinusoid fitted to each sequence on the uniform grid of the periods beside a line, as section 49 does.

| Unit | Card | Deck (first 16) | Run (s) | `jit.txt` (first 16) | Period (ps) | Half the distance of the edges (ps) |
|---|---|---|---:|---|---:|---:|
| `vref_t800_60k` | a 60 kHz sinusoid of 0.5 µA | `c1664aea81d9cacc` | 905.5 | `214b3bd2171612f8` | 41666.813678 | 13736.3111 ± 0.4967 |
| `vref_t800_100k` | a 100 kHz sinusoid of 0.5 µA | `ab2204654dd1a081` | 906.1 | `862f7e6a30f8da3f` | 41666.824591 | 13736.4594 ± 0.4985 |
| `vref_t800_350k` | a 350 kHz sinusoid of 0.5 µA | `25b8c585ec895fd3` | 892.6 | `2692c10014043422` | 41666.817429 | 13736.4116 ± 0.4954 |
| `vref_t800_1m` | a 1 MHz sinusoid of 0.5 µA | `1aeca985652155e5` | 900.6 | `fc78e824af1bb3de` | 41666.824984 | 13736.3579 ± 0.4740 |

The fitted amplitudes per the displacement of `vref` the current gives through the reference diode's impedance (11.19 mV at 60 kHz, 100 kHz and 350 kHz, 10.85 mV at 1 MHz), beside section 49's two decks:

| Offset | `vref` impedance (Ω) | Displacement (mV) | Rising (ps) | Falling (ps) | Mean (ps) | Half-distance (ps) | Rising (ns/V) | Falling (ns/V) | Mean (ns/V) | Edges apart (rad) | Mean under (dB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 kHz (section 49) | 22388 | 11.194 | 61.43 | 65.57 | 3.82 | 63.42 | 5.49 | 5.86 | 0.34 | 3.24 | 24.1 / 24.7 |
| 30 kHz (section 49) | 22388 | 11.194 | 64.86 | 74.00 | 4.91 | 69.41 | 5.79 | 6.61 | 0.44 | 3.09 | 22.4 / 23.6 |
| 60 kHz | 22386 | 11.193 | 65.28 | 75.15 | 5.05 | 70.21 | 5.83 | 6.71 | 0.45 | 3.11 | 22.2 / 23.5 |
| 100 kHz | 22382 | 11.191 | 65.38 | 75.41 | 5.08 | 70.39 | 5.84 | 6.74 | 0.45 | 3.12 | 22.2 / 23.4 |
| 350 kHz | 22313 | 11.156 | 65.05 | 75.10 | 5.13 | 70.07 | 5.83 | 6.73 | 0.46 | 3.11 | 22.1 / 23.3 |
| 1 MHz | 21696 | 10.848 | 62.30 | 71.83 | 5.33 | 67.02 | 5.74 | 6.62 | 0.49 | 3.07 | 21.4 / 22.6 |

1. **The transfer of each edge saturates by 60 kHz.** From 5.49 and 5.86 ns/V at 10 kHz it rises 0.5 and 1.2 dB to 5.83 and 6.71 at 60 kHz, holds to 350 kHz within 0.2 dB (5.84 and 6.74 at 100 kHz, 5.83 and 6.73 at 350 kHz) and falls 0.13 and 0.14 dB at 1 MHz, where the impedance of `vref` begins to fall with its capacitor (22.39 to 21.70 kΩ). The zero the feedback resistor gives the transfer (section 49) is above the row's band and below 60 kHz; in the three higher bands the transfer is a constant to the record's precision.
2. **The two edges stay in antiphase to 1 MHz and their mean under them.** The rising and the falling edge's fitted sinusoids stand 3.07 to 3.12 rad apart at the four offsets (3.24 at 10 kHz), and the mean of the edges 21.4 to 23.5 dB under them, against 24 at 10 kHz: the mean's transfer rises 2.4 dB from 10 kHz to 60 kHz where the edges' rise 0.5 to 1.2 dB.
3. **The decks are the reference's clock.** Period 41666.8137 to 41666.8250 ps against section 49's 41666.8087 to 41666.8187, and half the distance of the edges 13736.31 to 13736.46 ps against its 13736.41 to 13737.95: the sinusoid displaces the edges and not the clock. The half-distance's RMS, 47.4 to 49.9 ps, is the sinusoid's, as section 49's 10 kHz and 30 kHz decks' 45.3 and 49.1 ps.

### The path in every band

With the transfer at each band's own offset (10 kHz and 30 kHz for the two lowest, section 49's; 60 kHz, 350 kHz and 1 MHz for the three higher), the path's prediction of each set's levels from the PSDs the decks inject, beside the records of sections 48 and 49 in that band. Levels in dBc/Hz; a record is the power mean of the set's two with the standard error of its mean.

| Set | Band | At | `vref` (dB V²/Hz) | Rising, predicted | Rising, record | Falling, predicted | Falling, record | Mean, predicted | Mean, record |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| reference | `7k` | +10 kHz | −137.37 | −142.03 | −141.98 ± 0.61 | −141.46 | −142.27 ± 0.52 | −166.16 | −156.04 ± 2.56 |
| leads | `7k` | +10 kHz | −125.82 | −130.48 | −133.27 ± 1.48 | −129.91 | −132.28 ± 1.86 | −154.61 | −152.69 ± 0.19 |
| network | `7k` | +10 kHz | −125.53 | −130.18 | −134.21 ± 0.13 | −129.62 | −132.48 ± 0.11 | −154.32 | −151.02 ± 1.16 |
| reference | `20k` | +30 kHz | −141.76 | −145.95 | −149.01 ± 0.33 | −144.80 | −148.09 ± 0.42 | −168.37 | −167.03 ± 0.73 |
| leads | `20k` | +30 kHz | −130.32 | −134.50 | −137.08 ± 0.40 | −133.36 | −135.03 ± 0.06 | −156.92 | −152.28 ± 0.52 |
| network | `20k` | +30 kHz | −130.02 | −134.20 | −135.93 ± 0.48 | −133.06 | −134.02 ± 0.27 | −156.62 | −151.94 ± 0.42 |
| reference | `60k` | +60 kHz | −144.18 | −148.31 | −136.83 ± 0.28 | −147.09 | −133.77 ± 0.30 | −170.54 | −148.20 ± 0.29 |
| leads | `60k` | +60 kHz | −133.11 | −137.24 | −136.29 ± 0.23 | −136.01 | −133.54 ± 0.02 | −159.47 | −147.73 ± 0.88 |
| network | `60k` | +60 kHz | −132.78 | −136.91 | −136.30 ± 0.53 | −135.69 | −133.52 ± 0.22 | −159.14 | −147.79 ± 0.52 |
| reference | `200k` | +350 kHz | −148.27 | −152.40 | −152.28 ± 0.28 | −151.15 | −151.13 ± 0.30 | −174.47 | −168.29 ± 0.33 |
| leads | `200k` | +350 kHz | −139.78 | −143.91 | −144.27 ± 0.30 | −142.66 | −142.27 ± 0.45 | −165.98 | −159.33 ± 0.49 |
| network | `200k` | +350 kHz | −139.21 | −143.34 | −143.66 ± 0.28 | −142.09 | −141.74 ± 0.38 | −165.41 | −158.95 ± 0.21 |
| reference | `600k` | +1 MHz | −149.51 | −153.77 | −153.89 ± 0.05 | −152.53 | −152.71 ± 0.02 | −175.13 | −171.67 ± 0.15 |
| leads | `600k` | +1 MHz | −143.25 | −147.51 | −148.55 ± 0.08 | −146.27 | −146.50 ± 0.13 | −168.87 | −162.00 ± 0.11 |
| network | `600k` | +1 MHz | −142.32 | −146.58 | −147.57 ± 0.02 | −145.35 | −145.71 ± 0.12 | −167.95 | −161.69 ± 0.11 |

1. **From 200 kHz to 1.8 MHz the path predicts each edge to within 1 dB.** From 200 to 600 kHz the prediction stands −0.12 to +0.36 dB from the three sets' rising edges and −0.02 to −0.39 from their falling ones; from 600 kHz to 1.8 MHz +0.12 to +1.04 and +0.18 to +0.36. The reference's edges are predicted to within 0.2 dB in both bands and the leads' and the network's to within 0.4 and 1.0 dB, with the bench's `vref` noise from the leads falling 7.3 dB from 10 kHz to 60 kHz and 10.1 dB more to 1 MHz.
2. **The over-prediction of the edges is the two lowest bands'.** At +10 kHz the prediction stands 0.1 to 4.0 dB over the six sets' records and at +30 kHz 1.0 to 3.3 dB over them; at +350 kHz within 0.4 dB and at +1 MHz within 1.0 dB. Two things separate the bands. The prediction is at one offset and the records are band means, over which the injected 1/f noise falls: 0.6 dB across 7 to 20 kHz and 1.5 dB across 20 to 60 kHz for the leads (section 49), under 0.1 dB across the two highest bands. And the modulation is strongest at the low offsets, each edge at −130 to −137 dBc/Hz against −144 to −154: the bench reads the instances' currents at the static operating point and the decks' PSDs are period averages (section 49's item 3), and what that over-reads shows where the modulation it gives is 10 dB over the high bands' and is within the records' scatter where it is small. The bands are not divided by the noise's colour: the bench's `vref` noise from the leads is 1/f-dominated at every offset (99 % at +10 kHz, 81 % at +350 kHz, 71 % at +1 MHz).
3. **The band from 60 to 200 kHz is the deck's line's, not the sources'.** The records read each edge at −133.4 to −136.8 dBc/Hz there, whatever the set: section 33's line at 67,383 Hz, which the deck puts in every record, source or no (the source-free `T/800` deck reads it too, sections 35 to 37). The reference's records stand 11.5 and 13.7 dB over what its sources give through the path and the leads' and the network's 0.6 to 2.5 dB over theirs, all three at one level: the band is the line's and not the path's to predict.
4. **The mean of the edges stays off the path's in every band**: 1.9 to 10.1 dB under the records at +10 kHz (section 49), 1.3 to 5.0 dB at +30 kHz, 6.2 to 6.7 dB at +350 kHz and 3.5 to 6.9 dB at +1 MHz, with the transfer of the mean read at each band's own offset. The path gives the mean as the small residual of two edges that move against each other, 22 to 24 dB under them; the records read it 16 to 20 dB under the edges for the sources that modulate them and at the white floor of the chain's jitter for the rest (sections 47 to 49). The row's quantity has a path through the oscillation that `vref`'s transfer does not read, and it is the one section 48's item 4 names.

### What this makes of section 49's items

1. **Section 49's item 2 is answered: the modulation is the NMOS bias branch's.** Of the leads' modulation of each edge from 7 to 60 kHz the branch's two instances hold 94 to 108 % of the power and the PMOS diode's 2.5 to 2.7 %; of their period jitter 79.0 and 20.4 %; of their mean from 7 to 20 kHz 151.7 and 5.5 % over two realizations. The split is the AC bench's to within 0.4 to 1.5 dB: the diode's 1/f noise at `vref` is a fifteenth of the branch's and its thermal noise a third, and the deck reads the difference. A cheaper deck for the edges may leave the diode's sources out; for the period jitter it may not (a fifth of the leads', 2.0 % of the every-source reading).
2. **Section 49's item 3 is half answered: the transfer is read at seven offsets, and the prediction holds above 200 kHz.** The transfer of each edge saturates by 60 kHz at 5.83 and 6.71 ns/V and holds to 350 kHz within 0.2 dB; the path predicts the three sets' edges to within 0.4 dB from 200 to 600 kHz and 1.0 dB from 600 kHz to 1.8 MHz, and 0.1 to 4.0 dB over them at +10 kHz and +30 kHz. The other half stands: the instances' currents over the switching trajectory, an over-prediction the higher bands now locate below 200 kHz.
3. **The mean of the edges is off the path in every band**, by 1.3 to 10.1 dB under the records, with the transfer read at each band's own offset: section 49's item 1 stands as it was, for the leads' two sets alike (24.3 and 23.3 dB over section 31's bench, the leads' 22.25).
4. **The deck's line owns the band from 60 to 200 kHz in every set**: the branch's and the diode's decks read it at the leads' level, 2.8 to 3.0 dB above it together. No source set divides it; it is the deck's own (section 33).

### Where the records came from

| Job | Id | Profile | Instance | Decks | Admitted (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `leads-nmirror` | `klt-sim-3c96e0c7006c` | `sim` | m6i.4xlarge | 2 | 12:32:27 | 1109 |
| `leads-pdiode` | `klt-sim-bc2becc1ef1c` | `sim` | m6i.4xlarge | 2 | 12:33:46 | 1031 |
| `vref-offsets` | `klt-sim-771930993259` | `sim` | m6i.4xlarge | 4 | 12:39:03 | 920 |

1. **The three pools ran on the fleet, the deterministic four with the noise decks.** Section 49 ran its four deterministic decks on a host four at a time; here the four ran as one pool with a worker per deck on the `sim` profile (893 to 906 s a unit), where the worker's rules put a grid of decks. The noise pools were submitted at 12:25:50 and 12:32:21 UTC under `--wait-for-capacity 600`: the branch's was refused `batch_no_capacity` at four asks (224 vCPU running, or 208 with 32 in flight and 32 held by other launches, against the 224 vCPU budget; the client's log carries the first, third and fourth) and admitted 397 s after its submission; the diode's at one ask and admitted at its second, 70 s after its submission. The deterministic pool, submitted at 12:37:54, was refused at one ask and admitted at its second.
2. Every record was read from the fleet's export (`read`, `collect`) and `verify` holds the four tables to the two sealed exports, and `vref_offsets.py verify` the decks' table to the pool's sealed export. Nothing ran on this host but the five AC benches of section 49's circuit, under a second each.

### What remains

This list replaces that of section 49.

1. The mean of the edges, the row's quantity: a path that reads it, since `vref`'s transfer stands 1.3 to 10.1 dB under the records in every band with the transfer read at each band's own offset, and section 31's bench 22 to 30 dB under them at +10 kHz for the leads' two sets alike. The harmonics of the impulse sensitivity on the switching trajectory (section 48's item 4) are the uncomputed one.
2. Section 49's item 3's other half: the instances' currents over the switching trajectory rather than at the static operating point, which the over-prediction of 0.1 to 4.0 dB in the two lowest bands locates below 200 kHz, against the within-1 dB prediction of the two highest bands.
3. Eight realizations of the pair's, the leads' and the reference's decks at `T/800` (section 48's item 3): whether the mean adds in power between them, and the scatter of the branch's (±2.06 dB in the mean over two records). About 810 to 1390 s a unit.
4. Section 47's items 3 and 4: the red departure under 6 kHz; the PHASE-NOISE row at `T/800` (twelve more records at the row's length, each over the fleet's unit ceiling as one unit); section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the three recorded jobs are attached and every unit is read again and held to the committed tables; the five AC benches run on the host; nothing is launched on the fleet.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/lead_groups.py" compose leads-nmirror leads-pdiode   # each request dry-runs valid
python3 "$record/vref_offsets.py" compose                              # the request dry-runs valid
python3 "$record/lead_groups.py" read leads-nmirror klt-sim-3c96e0c7006c --workers 2 > /tmp/leads-nmirror.csv
python3 "$record/lead_groups.py" read leads-pdiode klt-sim-bc2becc1ef1c --workers 2 > /tmp/leads-pdiode.csv
python3 "$record/lead_groups.py" collect --workers 2
python3 "$record/lead_groups.py" verify --workers 2   # every row but the wall time, against the archive
python3 "$record/lead_groups.py" computed
python3 "$record/lead_groups.py" predicted
python3 "$record/lead_groups.py" summary
python3 "$record/vref_offsets.py" read vref-offsets klt-sim-771930993259 > /tmp/vref-offsets.jsonl
python3 "$record/vref_offsets.py" collect
python3 "$record/vref_offsets.py" verify
python3 "$record/vref_offsets.py" table
python3 "$record/vref_offsets.py" summary
cd sim/tests
python3 -m unittest test_noise.LeadGroups test_noise.VrefOffsets
```

To run the pools again instead, from another fresh checkout (a directory takes one run), submit and attach the ids the submissions return:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/lead_groups.py" compose leads-nmirror leads-pdiode
python3 "$record/vref_offsets.py" compose
for pool in leads/leads-nmirror leads/leads-pdiode vref-offsets/vref-offsets; do
    id=$(klt sim "$record/_build/fleet/$pool/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json |
         python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
    echo "$pool $id"
    echo "$id" > "$record/_build/fleet/$pool/job-id"
done
# once the three jobs report done (klt sim --job-status):
python3 "$record/lead_groups.py" read leads-nmirror "$(cat "$record/_build/fleet/leads/leads-nmirror/job-id")" --workers 2 > /tmp/leads-nmirror.csv
python3 "$record/lead_groups.py" read leads-pdiode "$(cat "$record/_build/fleet/leads/leads-pdiode/job-id")" --workers 2 > /tmp/leads-pdiode.csv
python3 "$record/vref_offsets.py" read vref-offsets "$(cat "$record/_build/fleet/vref-offsets/vref-offsets/job-id")" > /tmp/vref-offsets.jsonl
python3 "$record/lead_groups.py" collect --workers 2
python3 "$record/vref_offsets.py" collect
python3 "$record/lead_groups.py" verify --workers 2
python3 "$record/vref_offsets.py" verify
python3 "$record/vref_offsets.py" table
```

## 51. The pair's, the leads' and the reference's decks at `T/800` in eight realizations: the period jitter and each edge add in power across the three sets, the mean of the edges adds in power to the stage's own records where the bands resolve it, and a record's mean scatters 2 to 4 dB at +10 kHz — 2026-12-27

Sections 48 and 49 read the pair's, the leads' and the reference's sources in two realizations each and found the mean of the two edges not to add in power between the pair's set and the bias network's: the three sets summed to +3.54 dB above the stage's record in the first realization and −0.04 dB in the second. Section 50 read the NMOS bias branch's two records 4.1 dB apart in the mean. Section 48's item 3 and section 50's item 3 asked for eight realizations of each set: whether the mean adds in power between them, and the scatter of a record. Here realizations 3 to 8 of each set's deck run on the `sim` profile, one pool a set with a worker per deck, each deck section 29's `split-800` deck at that realization with nothing changed but which sources it carries, as realizations 1 and 2 are in sections 48 and 49: every kept source keeps its stream, shift and level, so a set's record is the every-source record's twin in what it carries. All eighteen passed and settled; each set is read below over its eight records beside the every-source records at the same realizations.

**The period jitter and each edge add in power across the three sets.** The filtered period RMS is **0.3284 ± 0.0010 ps with the pair's sources, 0.5898 ± 0.0012 with the leads' and 0.3289 ± 0.0011 with the reference's, against the every-source records' 1.8889 ± 0.0059: 3.0, 9.75 and 3.0 % of the variance**, record by record 2.9 to 3.1, 9.3 to 10.0 and 2.9 to 3.2 %; in quadrature 0.7509 ps, 99.4 % of the stage's own 0.7558 ± 0.0018 (section 47), 98.7 % of its variance. **From 7 to 20 kHz the leads' set holds 93.0 and 90.0 % of the every-source power in the rising and the falling edge, the pair's 7.2 and 13.4 % and the reference's 8.9 and 7.2 %, and the three sets' sums stand within 0.5 dB of the every-source records in each edge and in their half-distance** (record by record −0.02 ± 0.52, +0.23 ± 0.36 and +0.15 ± 0.41 dB), as from 20 to 60 kHz (−0.24 ± 0.38, −0.40 ± 0.37 and −0.25 ± 0.37 dB). From 200 kHz the sums stand 0.6 to 2.4 dB under the every-source records in each edge, which the output chain's white sources hold (section 47).

**The mean of the edges adds in power to the stage's own records where the bands resolve it, and at the row's band it is open.** From 200 to 600 kHz the three sets' means sum to −156.35 dBc/Hz against the stage's own group records' −156.51 ± 0.08 and the every-source power the chain's set leaves (−156.03), and from 600 kHz to 1.8 MHz to −158.43 against −158.35 ± 0.23 (−158.02): **additive to within 0.2 dB, record by record −6.13 ± 0.25 and −7.96 ± 0.10 dB under the every-source records, which the chain's set holds.** From 7 to 20 kHz the three sets read **−151.85 ± 1.11 (pair), −150.79 ± 0.78 (leads) and −156.11 ± 1.48 dBc/Hz (reference)**, 29.4, 37.6 and 11.0 % of the every-source power, 78 % together (−147.61 against −146.53 ± 0.54): **record by record the sum stands −1.27 ± 0.83 dB from the every-source twins, from −4.52 to +2.89 dB**, not resolved from addition in power. That comparison is with the oscillator carrying every source, the output chain's included. The stage-only deck ran at realizations 1 and 2 alone, and against those two matched records the three sets' sum stands +3.37 and −0.41 dB; the six new realizations have no stage-only record and cannot determine what caused the first one's discrepancy (section 48's +3.54 dB). From 20 to 60 kHz the sum stands 2.87 ± 0.43 dB under the every-source records in eight of eight, where the chain's set holds 53 % of the power over its two realizations: against the every-source power beyond the chain the three sets' sums stand +0.34 dB at the row's band and −0.12 dB there, pooled over the two realizations in which every group ran.

**The measured scatter of a record, beside the within-record error.** A band level's standard error within a record is 2.27 dB from 7 to 20 kHz, 1.31 dB from 20 to 60 kHz, 0.69 from 60 to 200 kHz, 0.41 from 200 to 600 kHz and 0.24 from 600 kHz to 1.8 MHz, the bands' bin counts. Across the eight realizations the mean of the edges scatters with a standard deviation of **3.13 dB with the pair's sources, 2.20 with the leads' and 4.17 with the reference's** in the first band (−156.93 to −147.39, −153.05 to −146.47 and −164.60 to −151.45 dBc/Hz), 1.49, 2.14 and 1.85 in the second and under 1.0 dB in the three higher bands; each edge alone 1.4 to 3.6 dB in the first. The within-record error is computed from the band's bin count and the across-record scatter is measured; in the first band the latter runs from 2.20 to 4.17 dB against 2.27, and these figures do not determine how much of the variation the estimator causes. Nor do they give the scatter of the NMOS bias branch alone (section 50): the eight leads decks include `mpbd`, and the branch-only deck still has two records. Eight records pool the row's band to ±0.78 to ±1.48 dB in the mean of the edges; the single bins (two degrees of freedom a segment) to ±1.0 to ±3.7 dB, their scatter across the eight 2.8 to 5.8 dB at +10 kHz and +30 kHz.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every noise deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800` with `trtol` 1/16 on the dense streams, 800 exported samples per period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms: section 29's `dsplit_t800_r03` to `r08` with each set's sources kept and every other source left out. The settling rows are [more-realizations-20261227.csv](more-realizations-20261227.csv), the block states [more-realizations-states-20261227.csv](more-realizations-states-20261227.csv), the single bins [more-realizations-offsets-20261227.csv](more-realizations-offsets-20261227.csv) and the two edges over the bands [more-realizations-edges-20261227.csv](more-realizations-edges-20261227.csv). `more_realizations.py summary` prints each set over its eight records beside the every-source records at the same realizations, and whether the three sets' means add in power. A level over eight records is their power mean; the ± beside it is the standard error of the arithmetic mean of the eight dB values.

### The sets

`seeded_pair.deck` takes `only` and `crystal=False` (sections 47 to 49); the three sets are section 48's `pair` and section 49's `leads` and `reference`, and with section 48's `enable` set they are section 47's stage. A set's deck at realizations 1 and 2 still composes to its section's own, card for card (`ab9667f014a977dc`, `b7af3cde481fc007`, `dd8747a58d6f5e44`, `7291e48fb15e51bd`, `6eb7ed06c3ede05f` and `ebda3edd4d077ec9`), and at 3 to 8 every card the set renders is the every-source deck's own and no other: the header names the subset (`source_only=`), the streams (`held_streams=dense`) and the shift (`source_shift=`), and the crystal is noiseless under the set (`nt=None`).

| Unit | Set | Sources | Deck (first 16) | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw period RMS (ps) | `jit.txt` (first 16) |
|---|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `dsub_t800_pair_r01` (section 48) | pair | 10 | `ab9667f014a977dc` | 1387.4 | yes | +0.055 | 4.632198 | 2.738635 | 0.3303 | `abc0a34e0b0100bb` |
| `dsub_t800_pair_r02` (section 48) | pair | 10 | `b7af3cde481fc007` | 1382.3 | yes | +0.093 | 4.632095 | 2.738580 | 0.3258 | `d1f61a485ac8cfd1` |
| `dsub_t800_pair_r03` | pair | 10 | `3777dbd8dab19124` | 1381.6 | yes | −0.069 | 4.632144 | 2.738606 | 0.3309 | `0621c3b9bfba64f2` |
| `dsub_t800_pair_r04` | pair | 10 | `172ac46239d87ff7` | 1382.9 | yes | +0.031 | 4.632189 | 2.738631 | 0.3286 | `ffbdf236e337a377` |
| `dsub_t800_pair_r05` | pair | 10 | `cf441de1579302ec` | 1387.1 | yes | +0.059 | 4.632096 | 2.738579 | 0.3278 | `bc4a818ab69978f3` |
| `dsub_t800_pair_r06` | pair | 10 | `e8d402214a4c2c12` | 1384.6 | yes | +0.115 | 4.632094 | 2.738577 | 0.3280 | `5e28777ac0c0312b` |
| `dsub_t800_pair_r07` | pair | 10 | `2343a27f7632cfd7` | 1378.9 | yes | +0.072 | 4.632184 | 2.738627 | 0.3309 | `ca383c9b50cfb848` |
| `dsub_t800_pair_r08` | pair | 10 | `e3ba5bc9e2275813` | 1367.6 | yes | +0.164 | 4.632157 | 2.738616 | 0.3249 | `c3c699a8b31458b7` |
| `dbn_t800_leads_r01` (section 49) | leads | 6 | `dd8747a58d6f5e44` | 937.6 | yes | +0.069 | 4.632181 | 2.738630 | 0.5960 | `fd97e71bba289a82` |
| `dbn_t800_leads_r02` (section 49) | leads | 6 | `7291e48fb15e51bd` | 886.6 | yes | −0.106 | 4.632158 | 2.738612 | 0.5856 | `10e47c729af29015` |
| `dbn_t800_leads_r03` | leads | 6 | `06ffadee986b6c5b` | 1200.1 | yes | +0.111 | 4.632113 | 2.738587 | 0.5878 | `0aeb33772c2ef3d7` |
| `dbn_t800_leads_r04` | leads | 6 | `fbf401deb1100290` | 1189.7 | yes | −0.241 | 4.632131 | 2.738598 | 0.5904 | `fef2dc51aebe4ad9` |
| `dbn_t800_leads_r05` | leads | 6 | `9bcdca44e276134b` | 1189.9 | yes | −0.144 | 4.632006 | 2.738526 | 0.5914 | `c557d6b66abeb04e` |
| `dbn_t800_leads_r06` | leads | 6 | `7c1797041cf8db29` | 1187.0 | yes | +0.301 | 4.632147 | 2.738607 | 0.5897 | `c957601309e6fce3` |
| `dbn_t800_leads_r07` | leads | 6 | `118e16f71323e192` | 1187.2 | yes | −0.238 | 4.632207 | 2.738646 | 0.5946 | `f03dd1706a57339b` |
| `dbn_t800_leads_r08` | leads | 6 | `824d12d598eb3ec3` | 1200.4 | yes | −0.059 | 4.632078 | 2.738568 | 0.5874 | `0ee6a3744917f2bc` |
| `dbn_t800_reference_r01` (section 49) | reference | 4 | `6eb7ed06c3ede05f` | 807.4 | yes | +0.124 | 4.632137 | 2.738601 | 0.3312 | `474455539c2b8c16` |
| `dbn_t800_reference_r02` (section 49) | reference | 4 | `ebda3edd4d077ec9` | 821.6 | yes | +0.086 | 4.632140 | 2.738604 | 0.3320 | `b7a97cd09f27ebac` |
| `dbn_t800_reference_r03` | reference | 4 | `31a09993a7614a43` | 1100.7 | yes | +0.033 | 4.632133 | 2.738600 | 0.3269 | `c0d0f013c14e2fbc` |
| `dbn_t800_reference_r04` | reference | 4 | `5db14a3e3ddaf9ef` | 1094.9 | yes | −0.111 | 4.632130 | 2.738598 | 0.3271 | `935952d5798a850b` |
| `dbn_t800_reference_r05` | reference | 4 | `61ac62f4744a8b1e` | 1095.0 | yes | +0.125 | 4.632140 | 2.738604 | 0.3291 | `bdb14368d23c20f6` |
| `dbn_t800_reference_r06` | reference | 4 | `e1b7f9ee6fccd666` | 1093.8 | yes | +0.100 | 4.632134 | 2.738601 | 0.3336 | `dddfa9ba5192efc3` |
| `dbn_t800_reference_r07` | reference | 4 | `6268729b7e147f7a` | 1080.3 | yes | −0.035 | 4.632125 | 2.738596 | 0.3250 | `ccd64fb431f75742` |
| `dbn_t800_reference_r08` | reference | 4 | `831773d9fa6f7aa2` | 1085.5 | yes | +0.145 | 4.632137 | 2.738602 | 0.3279 | `be839a9f83a3cd7f` |

1. **The decks are settled at the stage's operating point.** Swing 4.632006 to 4.632207 V and motional RMS current 2.738526 to 2.738646 mA over the twenty-four; adjacent-window period change −0.241 to +0.301 ppm, and no block of 1000 raw periods alternates in any record. The eighteen new decks cost 1368 to 1387 s with the pair's ten sources, 1187 to 1200 s with the leads' six and 1080 to 1101 s with the reference's four on an m6i.4xlarge, about 50 s a source over a 900 s deck, where the first two of each cost 1382 to 1387, 887 to 938 and 807 to 822 s (sections 48 and 49; the leads' and the reference's on a c7i.4xlarge).
2. **The line of section 33 is in every record of every set**, at 67,383 Hz on both edges (−120.49 to −122.50 dBc/Hz rising, 15.8 to 20.9 dB over its neighbours with the leads' sources and 26.1 to 31.7 with the pair's and the reference's; −117.40 to −119.33 falling, 16.6 to 21.0 and 25.7 to 30.9 dB over), the deck's own, at one level in all.
3. **No set gives the solver a step pattern of its own.** The eighteen decks accept 12,737,732 to 12,943,811 steps against the every-source 12,869,901 to 12,883,697: within 1.2 % of the every-source count.

### The period jitter

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter; the twins are section 29's every-source records at the same realizations. The share is the set's variance over its twins'; the pooled ± is the standard error from the scatter of the eight variances.

| Realization | Pair (ps) | Every (ps) | Share | Leads (ps) | Every (ps) | Share | Reference (ps) | Every (ps) | Share |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.3303 | 1.8868 | 0.0306 | 0.5959 | 1.8868 | 0.0997 | 0.3302 | 1.8868 | 0.0306 |
| 2 | 0.3266 | 1.8883 | 0.0299 | 0.5854 | 1.8883 | 0.0961 | 0.3323 | 1.8883 | 0.0310 |
| 3 | 0.3313 | 1.9260 | 0.0296 | 0.5875 | 1.9260 | 0.0930 | 0.3258 | 1.9260 | 0.0286 |
| 4 | 0.3273 | 1.8876 | 0.0301 | 0.5904 | 1.8876 | 0.0978 | 0.3266 | 1.8876 | 0.0299 |
| 5 | 0.3274 | 1.8770 | 0.0304 | 0.5913 | 1.8770 | 0.0992 | 0.3287 | 1.8770 | 0.0307 |
| 6 | 0.3282 | 1.8692 | 0.0308 | 0.5893 | 1.8692 | 0.0994 | 0.3339 | 1.8692 | 0.0319 |
| 7 | 0.3320 | 1.8867 | 0.0310 | 0.5925 | 1.8867 | 0.0986 | 0.3255 | 1.8867 | 0.0298 |
| 8 | 0.3237 | 1.8892 | 0.0294 | 0.5861 | 1.8892 | 0.0962 | 0.3279 | 1.8892 | 0.0301 |
| **pooled** | **0.3284 ± 0.0010** | **1.8889 ± 0.0059** | **0.0302** | **0.5898 ± 0.0012** | **1.8889 ± 0.0059** | **0.0975** | **0.3289 ± 0.0011** | **1.8889 ± 0.0059** | **0.0303** |

1. **The three sets add in quadrature to the stage's period jitter.** 0.3284, 0.5898 and 0.3289 ps: in quadrature 0.7509 ps against the stage's own 0.7558 ± 0.0018 (sections 47 and 48), 99.4 % of the stage's own RMS and 98.7 % of its variance, and 15.8 % of the every-source reading's variance, the stage's 16.0 % with the enable devices' 0.3 % (section 48). The white floor of each set's own jitter is −165.93 dBc/Hz (pair), −160.84 (leads) and −165.91 (reference), the every-source −150.73. In every block of 1000 raw periods the pair's decks read 0.30 to 0.35 ps, the leads' 0.56 to 0.62 and the reference's 0.31 to 0.34; the blocks' lag-1 autocorrelation −0.26 to −0.38, −0.07 to −0.20 and −0.02 to −0.15.
2. **A record's share is its set's, not its realization's**: the pair's eight records hold 2.9 to 3.1 % of their twins' variance, the leads' 9.3 to 10.0 % and the reference's 2.9 to 3.2 %, over twins that read 1.8692 to 1.9260 ps. The period jitter of the candidate's deck is additive in the variance down to its instances, and a set's jitter is had from one record to a percent.

### The two edges over the bands

The bands and the four sequences are those of section 33: the rising edge, the falling edge, their mean (`fundamental`, the row's quantity) and half their distance (`duty`). `set` is the power mean of the set's eight records and `every` that of section 29's every-source records at the same realizations, each with the standard error of its mean; `share` is the set's power over the every-source records'; `left` is what the every-source records read beyond the set, in quadrature (`under 0` where the set holds the whole); `twins` is the difference record by record; `scatter` the standard deviation of the set's eight dB values. Levels in dBc/Hz.

| Band | Sequence | Set | Every | Share | Left | Twins | Scatter |
|---|---|---:|---:|---:|---:|---:|---:|
| `7k` | rising | −144.46 ± 1.04 | −133.05 ± 0.87 | 7.2 % | −133.38 | −11.56 ± 0.45 | 2.94 |
| `7k` | falling | −140.48 ± 1.27 | −131.75 ± 0.77 | 13.4 % | −132.38 | −9.30 ± 1.14 | 3.60 |
| `7k` | **fundamental** | **−151.85 ± 1.11** | **−146.53 ± 0.54** | **29.4 %** | **−148.05** | **−6.10 ± 1.37** | 3.13 |
| `7k` | duty | −142.50 ± 1.19 | −132.52 ± 0.81 | 10.0 % | −132.98 | −10.40 ± 0.81 | 3.37 |
| `20k` | rising | −147.74 ± 0.38 | −135.43 ± 0.33 | 5.9 % | −135.69 | −12.35 ± 0.24 | 1.07 |
| `20k` | falling | −143.74 ± 0.69 | −133.19 ± 0.42 | 8.8 % | −133.59 | −10.76 ± 0.45 | 1.94 |
| `20k` | **fundamental** | **−155.59 ± 0.53** | **−147.35 ± 0.36** | **15.0 %** | **−148.06** | **−8.35 ± 0.37** | 1.49 |
| `20k` | duty | −145.73 ± 0.57 | −134.38 ± 0.38 | 7.3 % | −134.71 | −11.48 ± 0.33 | 1.61 |
| `60k` | rising | −136.60 ± 0.08 | −135.32 ± 0.24 | 74.5 % | −141.26 | −1.23 ± 0.24 | 0.22 |
| `60k` | falling | −133.64 ± 0.10 | −132.69 ± 0.21 | 80.3 % | −139.74 | −0.92 ± 0.22 | 0.29 |
| `60k` | **fundamental** | **−148.01 ± 0.16** | **−145.91 ± 0.25** | **61.7 %** | **−150.08** | **−2.07 ± 0.30** | 0.45 |
| `60k` | duty | −135.09 ± 0.09 | −134.08 ± 0.23 | 79.4 % | −140.94 | −0.97 ± 0.23 | 0.26 |
| `200k` | rising | −154.74 ± 0.13 | −142.41 ± 0.19 | 5.8 % | −142.67 | −12.32 ± 0.27 | 0.36 |
| `200k` | falling | −149.72 ± 0.15 | −140.38 ± 0.18 | 11.6 % | −140.91 | −9.34 ± 0.32 | 0.42 |
| `200k` | **fundamental** | **−160.11 ± 0.18** | **−150.16 ± 0.29** | **10.1 %** | **−150.62** | **−9.91 ± 0.36** | 0.52 |
| `200k` | duty | −152.20 ± 0.14 | −141.88 ± 0.17 | 9.3 % | −142.30 | −10.31 ± 0.31 | 0.40 |
| `600k` | rising | −157.82 ± 0.08 | −144.60 ± 0.12 | 4.8 % | −144.81 | −13.21 ± 0.14 | 0.22 |
| `600k` | falling | −151.53 ± 0.06 | −142.86 ± 0.08 | 13.6 % | −143.49 | −8.67 ± 0.10 | 0.16 |
| `600k` | **fundamental** | **−161.26 ± 0.07** | **−150.47 ± 0.10** | **8.3 %** | **−150.85** | **−10.79 ± 0.13** | 0.20 |
| `600k` | duty | −154.44 ± 0.07 | −144.65 ± 0.12 | 10.5 % | −145.13 | −9.78 ± 0.13 | 0.19 |

| Band | Sequence | Set | Every | Share | Left | Twins | Scatter |
|---|---|---:|---:|---:|---:|---:|---:|
| `7k` | rising | −133.36 ± 1.16 | −133.05 ± 0.87 | 93.0 % | −144.63 | −0.94 ± 0.63 | 3.29 |
| `7k` | falling | −132.21 ± 1.09 | −131.75 ± 0.77 | 90.0 % | −141.76 | −0.94 ± 0.47 | 3.09 |
| `7k` | **fundamental** | **−150.79 ± 0.78** | **−146.53 ± 0.54** | **37.6 %** | **−148.58** | **−4.61 ± 0.46** | 2.20 |
| `7k` | duty | −132.82 ± 1.13 | −132.52 ± 0.81 | 93.4 % | −144.30 | −0.85 ± 0.53 | 3.20 |
| `20k` | rising | −136.24 ± 0.38 | −135.43 ± 0.33 | 83.1 % | −143.16 | −0.83 ± 0.41 | 1.07 |
| `20k` | falling | −134.27 ± 0.43 | −133.19 ± 0.42 | 77.8 % | −139.73 | −1.11 ± 0.40 | 1.20 |
| `20k` | **fundamental** | **−151.60 ± 0.76** | **−147.35 ± 0.36** | **37.6 %** | **−149.40** | **−4.63 ± 0.55** | 2.14 |
| `20k` | duty | −135.25 ± 0.39 | −134.38 ± 0.38 | 81.9 % | −141.79 | −0.89 ± 0.40 | 1.12 |
| `60k` | rising | −135.78 ± 0.22 | −135.32 ± 0.24 | 90.0 % | −145.33 | −0.45 ± 0.13 | 0.62 |
| `60k` | falling | −132.98 ± 0.24 | −132.69 ± 0.21 | 93.5 % | −144.53 | −0.30 ± 0.13 | 0.68 |
| `60k` | **fundamental** | **−147.62 ± 0.34** | **−145.91 ± 0.25** | **67.4 %** | **−150.78** | **−1.76 ± 0.24** | 0.96 |
| `60k` | duty | −134.36 ± 0.23 | −134.08 ± 0.23 | 93.9 % | −146.21 | −0.27 ± 0.13 | 0.66 |
| `200k` | rising | −144.69 ± 0.17 | −142.41 ± 0.19 | 59.1 % | −146.29 | −2.28 ± 0.21 | 0.48 |
| `200k` | falling | −142.63 ± 0.18 | −140.38 ± 0.18 | 59.5 % | −144.31 | −2.25 ± 0.10 | 0.52 |
| `200k` | **fundamental** | **−159.23 ± 0.19** | **−150.16 ± 0.29** | **12.4 %** | **−150.73** | **−9.03 ± 0.24** | 0.54 |
| `200k` | duty | −143.66 ± 0.18 | −141.88 ± 0.17 | 66.4 % | −146.61 | −1.78 ± 0.15 | 0.50 |
| `600k` | rising | −148.55 ± 0.10 | −144.60 ± 0.12 | 40.2 % | −146.83 | −3.95 ± 0.17 | 0.27 |
| `600k` | falling | −146.46 ± 0.09 | −142.86 ± 0.08 | 43.6 % | −145.34 | −3.61 ± 0.10 | 0.25 |
| `600k` | **fundamental** | **−162.10 ± 0.10** | **−150.47 ± 0.10** | **6.9 %** | **−150.78** | **−11.63 ± 0.11** | 0.29 |
| `600k` | duty | −147.53 ± 0.09 | −144.65 ± 0.12 | 51.5 % | −147.80 | −2.87 ± 0.15 | 0.26 |

| Band | Sequence | Set | Every | Share | Left | Twins | Scatter |
|---|---|---:|---:|---:|---:|---:|---:|
| `7k` | rising | −143.56 ± 0.91 | −133.05 ± 0.87 | 8.9 % | −133.45 | −10.48 ± 1.24 | 2.58 |
| `7k` | falling | −143.18 ± 0.50 | −131.75 ± 0.77 | 7.2 % | −132.08 | −11.00 ± 1.09 | 1.42 |
| `7k` | **fundamental** | **−156.11 ± 1.48** | **−146.53 ± 0.54** | **11.0 %** | **−147.04** | **−10.95 ± 1.72** | 4.17 |
| `7k` | duty | −143.60 ± 0.68 | −132.52 ± 0.81 | 7.8 % | −132.87 | −10.79 ± 1.19 | 1.91 |
| `20k` | rising | −147.79 ± 0.47 | −135.43 ± 0.33 | 5.8 % | −135.69 | −12.46 ± 0.61 | 1.34 |
| `20k` | falling | −146.50 ± 0.51 | −133.19 ± 0.42 | 4.7 % | −133.39 | −13.41 ± 0.65 | 1.43 |
| `20k` | **fundamental** | **−164.64 ± 0.66** | **−147.35 ± 0.36** | **1.9 %** | **−147.44** | **−17.52 ± 0.93** | 1.85 |
| `20k` | duty | −147.17 ± 0.49 | −134.38 ± 0.38 | 5.3 % | −134.61 | −12.90 ± 0.63 | 1.39 |
| `60k` | rising | −136.69 ± 0.09 | −135.32 ± 0.24 | 73.1 % | −141.02 | −1.32 ± 0.18 | 0.26 |
| `60k` | falling | −133.68 ± 0.08 | −132.69 ± 0.21 | 79.5 % | −139.57 | −0.97 ± 0.17 | 0.23 |
| `60k` | **fundamental** | **−148.12 ± 0.09** | **−145.91 ± 0.25** | **60.1 %** | **−149.90** | **−2.17 ± 0.21** | 0.27 |
| `60k` | duty | −135.14 ± 0.09 | −134.08 ± 0.23 | 78.4 % | −140.73 | −1.02 ± 0.17 | 0.24 |
| `200k` | rising | −152.18 ± 0.14 | −142.41 ± 0.19 | 10.5 % | −142.89 | −9.76 ± 0.30 | 0.38 |
| `200k` | falling | −151.00 ± 0.12 | −140.38 ± 0.18 | 8.7 % | −140.77 | −10.61 ± 0.25 | 0.35 |
| `200k` | **fundamental** | **−168.32 ± 0.18** | **−150.16 ± 0.29** | **1.5 %** | **−150.22** | **−18.11 ± 0.37** | 0.50 |
| `200k` | duty | −151.65 ± 0.13 | −141.88 ± 0.17 | 10.5 % | −142.36 | −9.76 ± 0.26 | 0.36 |
| `600k` | rising | −153.77 ± 0.12 | −144.60 ± 0.12 | 12.1 % | −145.15 | −9.17 ± 0.13 | 0.33 |
| `600k` | falling | −152.56 ± 0.13 | −142.86 ± 0.08 | 10.7 % | −143.35 | −9.71 ± 0.12 | 0.38 |
| `600k` | **fundamental** | **−171.63 ± 0.12** | **−150.47 ± 0.10** | **0.8 %** | **−150.50** | **−21.16 ± 0.18** | 0.35 |
| `600k` | duty | −153.19 ± 0.13 | −144.65 ± 0.12 | 14.0 % | −145.31 | −8.54 ± 0.12 | 0.36 |

1. **Each edge is the leads' at the frequencies of the row.** From 7 to 20 kHz the leads' set holds 93.0 and 90.0 % of the every-source power in the rising and the falling edge and 93.4 % in their half-distance, record by record −0.94 ± 0.63, −0.94 ± 0.47 and −0.85 ± 0.53 dB from their twins; from 20 to 60 kHz 83.1, 77.8 and 81.9 % (−0.83 ± 0.41, −1.11 ± 0.40 and −0.89 ± 0.40 dB). The pair's set holds 6 to 13 % of each edge's power in the two bands and the reference's 5 to 9 %. From 200 to 600 kHz the leads hold 59 to 66 % in each edge and their half-distance, the pair 6 to 12 % and the reference 9 to 11 %; from 600 kHz to 1.8 MHz 40 to 52, 5 to 14 and 11 to 14 %.
2. **In each edge and in their half-distance the three sets add in power in the two lowest bands**: their sums stand +0.38, +0.44 and +0.46 dB over the every-source records' pooled level from 7 to 20 kHz and −0.23, −0.40 and −0.25 dB under it from 20 to 60 kHz, record by record −0.02 ± 0.52 to +0.23 ± 0.36 dB and −0.24 ± 0.38 to −0.40 ± 0.37 dB, every record within 2.8 dB of its twin. From 200 kHz the sums stand 0.6 to 2.4 dB under the every-source records in each sequence (record by record −0.63 ± 0.16 to −2.43 ± 0.14 dB), where the output chain's white sources hold the rest (section 47).
3. **The band from 60 to 200 kHz is the deck's line's in every set**, as sections 48 to 50 found it: each set reads 60 to 80 % of the every-source power in each edge and in their mean whatever its sources, and the three sets' sums stand +2.80 ± 0.17 to +4.06 ± 0.12 dB over the every-source records, the line counted three times. The band is not the sources', and no set divides it.
4. **The pair's and the reference's edges stand under the leads' and over their own means.** From 7 to 20 kHz the pair's edges read −144.46 ± 1.04 and −140.48 ± 1.27 and the reference's −143.56 ± 0.91 and −143.18 ± 0.50 dBc/Hz against the leads' −133.36 ± 1.16 and −132.21 ± 1.09: 8.3 to 11.1 dB under them, and 7.4 to 11.4 (the pair's) and 12.6 to 12.9 (the reference's) over their own means, where the leads' stand 17.4 and 18.6 over theirs. Section 49's ordering holds over eight; record by record the leads' share of an edge ranges 45 to 164 % at 7 to 20 kHz, a single segment's scatter.

### Whether the means add in power

The three sets' means summed record by record beside the every-source records at the same realizations, in every sequence and band (`record by record` is the sum's difference from its twin, with the standard error of its mean over the eight):

| Band | Sequence | Sum of the three | Every | Sum over every | Record by record | Least to greatest |
|---|---|---:|---:|---:|---:|---|
| `7k` | rising | −132.67 | −133.05 ± 0.87 | +0.38 | −0.02 ± 0.52 | −2.07 to +2.77 |
| `7k` | falling | −131.32 | −131.75 ± 0.77 | +0.44 | +0.23 ± 0.36 | −1.50 to +1.79 |
| `7k` | **fundamental** | **−147.61** | **−146.53 ± 0.54** | **−1.08** | **−1.27 ± 0.83** | **−4.52 to +2.89** |
| `7k` | duty | −132.06 | −132.52 ± 0.81 | +0.46 | +0.15 ± 0.41 | −1.74 to +2.38 |
| `20k` | rising | −135.66 | −135.43 ± 0.33 | −0.23 | −0.24 ± 0.38 | −2.02 to +0.80 |
| `20k` | falling | −133.58 | −133.19 ± 0.42 | −0.40 | −0.40 ± 0.37 | −1.88 to +0.95 |
| `20k` | **fundamental** | **−149.99** | **−147.35 ± 0.36** | **−2.64** | **−2.87 ± 0.43** | **−3.99 to −0.14** |
| `20k` | duty | −134.63 | −134.38 ± 0.38 | −0.25 | −0.25 ± 0.37 | −1.55 to +0.99 |
| `60k` | rising | −131.57 | −135.32 ± 0.24 | +3.76 | +3.80 ± 0.15 | +3.26 to +4.37 |
| `60k` | falling | −128.65 | −132.69 ± 0.21 | +4.04 | +4.06 ± 0.12 | +3.40 to +4.49 |
| `60k` | **fundamental** | **−143.14** | **−145.91 ± 0.25** | **+2.77** | **+2.80 ± 0.17** | **+2.08 to +3.46** |
| `60k` | duty | −130.08 | −134.08 ± 0.23 | +4.01 | +4.04 ± 0.13 | +3.37 to +4.55 |
| `200k` | rising | −143.63 | −142.41 ± 0.19 | −1.22 | −1.21 ± 0.20 | −2.26 to −0.41 |
| `200k` | falling | −141.36 | −140.38 ± 0.18 | −0.98 | −0.96 ± 0.12 | −1.45 to −0.56 |
| `200k` | **fundamental** | **−156.35** | **−150.16 ± 0.29** | **−6.20** | **−6.13 ± 0.25** | **−7.33 to −5.11** |
| `200k` | duty | −142.52 | −141.88 ± 0.17 | −0.64 | −0.63 ± 0.16 | −1.19 to −0.06 |
| `600k` | rising | −147.03 | −144.60 ± 0.12 | −2.43 | −2.43 ± 0.14 | −3.10 to −2.04 |
| `600k` | falling | −144.54 | −142.86 ± 0.08 | −1.68 | −1.68 ± 0.07 | −1.90 to −1.33 |
| `600k` | **fundamental** | **−158.43** | **−150.47 ± 0.10** | **−7.96** | **−7.96 ± 0.10** | **−8.37 to −7.67** |
| `600k` | duty | −145.84 | −144.65 ± 0.12 | −1.19 | −1.18 ± 0.12 | −1.69 to −0.83 |

The sum in the mean of the edges beside the stage's own group records of section 47, which ran at realizations 1 and 2, beside the every-source power the chain's set leaves and beside the four groups' sum. Levels in dBc/Hz.

| Band | Realization | Sum of the three | Stage's own group | Every | The chain's set | Every beyond the chain | Sum against the stage's | Sum against every beyond the chain | The four groups | Four against every |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `7k` | 1 | −147.69 | −151.06 | −148.83 | −150.68 | −153.43 | +3.37 | +5.74 | −145.92 | +2.91 |
| `7k` | 2 | −150.36 | −149.95 | −145.84 | −151.97 | −147.05 | −0.41 | −3.31 | −148.08 | −2.24 |
| `7k` | **pooled** | **−148.82** | **−150.47** | **−147.08** | **−151.28** | **−149.16** | **+1.65** | **+0.34** | | |
| `20k` | 1 | −150.04 | −151.74 | −146.62 | −148.18 | −151.82 | +1.70 | +1.78 | −146.00 | +0.62 |
| `20k` | 2 | −150.42 | −150.37 | −147.05 | −151.69 | −148.88 | −0.05 | −1.54 | −148.00 | −0.95 |
| `20k` | **pooled** | **−150.23** | **−151.00** | **−146.83** | **−149.59** | **−150.11** | **+0.77** | **−0.12** | | |
| `200k` | 1 | −156.71 | −156.59 | −150.52 | −152.16 | −155.54 | −0.12 | −1.17 | −150.85 | −0.33 |
| `200k` | 2 | −156.35 | −156.44 | −150.12 | −151.23 | −156.59 | +0.09 | +0.23 | −150.07 | +0.05 |
| `200k` | **pooled** | **−156.53** | **−156.51** | **−150.32** | **−151.67** | **−156.03** | **−0.01** | **−0.49** | | |
| `600k` | 1 | −158.45 | −158.13 | −150.75 | −151.55 | −158.49 | −0.32 | +0.04 | −150.74 | +0.01 |
| `600k` | 2 | −158.39 | −158.59 | −150.18 | −151.05 | −157.59 | +0.20 | −0.80 | −150.32 | −0.14 |
| `600k` | **pooled** | **−158.42** | **−158.35** | **−150.46** | **−151.29** | **−158.02** | **−0.07** | **−0.41** | | |

1. **From 200 kHz the three sets' means add in power to the stage's own records to within 0.2 dB**: −156.35 against the stage's group's −156.51 ± 0.08 and every beyond the chain's −156.03 from 200 to 600 kHz, −158.43 against −158.35 ± 0.23 and −158.02 from 600 kHz to 1.8 MHz; over the first two realizations record by record −0.12 and +0.09 dB, −0.32 and +0.20 dB from the stage's group. With the chain's set the four groups sum to within 0.33 dB of the every-source records there (−0.33, +0.05, +0.01 and −0.14 dB), and the every-source records' 6.1 and 8.0 dB over the three sets' sum is the chain's, at the white floor of its own jitter (section 47).
2. **At the row's band the sum is not resolved from addition in power.** The three sets hold 78.0 % of the every-source power in the mean from 7 to 20 kHz (−147.61 against −146.53 ± 0.54), record by record −1.27 ± 0.83 dB from their twins with a standard deviation of 2.35 dB, from −4.52 to +2.89 dB: the shortfall is 1.5 standard errors of the eight; about thirteen records a set would resolve a shortfall of that size. This is a comparison with the every-source deck, which carries the output chain's sources. **The comparison with the stage alone is a separate one and stays open**: the stage-only deck ran at realizations 1 and 2, and against those two matched records the sums stand +3.37 and −0.41 dB (section 48's +3.54 and −0.04 dB with the enable devices' set), +1.65 dB pooled, and against every beyond the chain +0.34 dB pooled. What the three sets leave of the every-source mean, −153.11 dBc/Hz in quadrature, stands within a record's scatter of the output chain's set's own level (−151.28 ± 0.64 in section 47). The four groups' sums stand +2.91 and −2.24 dB from the every-source records in the two realizations in which every group ran.
3. **From 20 to 60 kHz the three sets leave 45 % of the every-source power in the mean, and the chain's set holds it**: the sum stands −2.87 ± 0.43 dB from the every-source records in eight of eight (−0.14 dB in the seventh), and against every beyond the chain −0.12 dB pooled over the first two (+1.78 and −1.54 dB record by record). The chain's share of the mean rises from 38 % at the row's band to 53 % here while the three sets' falls from 78 to 55 %: the chain's set reads −151.28 to −149.59 dBc/Hz in the mean across the two bands where the three sets' sum falls 2.4 dB.
4. **Stage additivity from 7 to 20 kHz stays open.** The three sets' means add in power to the stage's own group from 200 kHz. At the row's band the eight realizations are compared with the every-source deck alone, and the six new ones cannot say what caused the +3.37 dB of the first realization's stage-only comparison. The band from 60 to 200 kHz is the line's, counted three times (+2.80 ± 0.17 dB over the every-source records).

### The single bins

The single bins of the fundamental (`edge_steps.near_carrier`, one segment of 3.6 kHz ENBW a record), beside the every-source records at the same realizations:

| Offset | Pair | Every | Share | Leads | Every | Share | Reference | Every | Share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| +10 kHz | −151.13 ± 1.70 | −144.49 ± 0.90 | 21.7 % | −149.53 ± 1.99 | −144.49 ± 0.90 | 31.3 % | −155.96 ± 1.54 | −144.49 ± 0.90 | 7.1 % |
| +30 kHz | −155.97 ± 1.01 | −145.66 ± 1.75 | 9.3 % | −150.20 ± 1.61 | −145.66 ± 1.75 | 35.1 % | −163.71 ± 2.04 | −145.66 ± 1.75 | 1.6 % |
| +100 kHz | −156.26 ± 3.67 | −150.21 ± 1.48 | 24.8 % | −154.57 ± 1.71 | −150.21 ± 1.48 | 36.6 % | −168.41 ± 2.47 | −150.21 ± 1.48 | 1.5 % |
| +1 MHz | −161.11 ± 1.43 | −149.92 ± 3.74 | 7.6 % | −160.30 ± 1.77 | −149.92 ± 3.74 | 9.1 % | −176.07 ± 3.27 | −149.92 ± 3.74 | 0.2 % |

**The single bins scatter as single bins do** (section 33): across the eight realizations the three sets' records read with a standard deviation of 4.4 to 5.6 dB at +10 kHz (the pair's −160.59 to −147.64, the leads' −163.83 to −146.16 and the reference's −163.97 to −149.47 dBc/Hz, against their twins' −149.83 to −141.19) and 2.8 to 5.8 dB at +30 kHz. Pooled over eight the bins stand within 1.4 dB of the bands for the three sets (−151.13 ± 1.70, −149.53 ± 1.99 and −155.96 ± 1.54 against −151.85 ± 1.11, −150.79 ± 0.78 and −156.11 ± 1.48 from 7 to 20 kHz). The bands are the reading.

### What this makes of section 50's items

1. **Section 50's item 3 and section 48's item 3 are answered in part.** Over eight realizations of each set the period jitter and each edge add in power across the pair's, the leads' and the reference's sources, and the mean of the edges adds in power to the stage's own group records from 200 kHz to within 0.2 dB; at the row's band the sum stands 1.27 ± 0.83 dB under the every-source twins, not resolved from addition in power. Open are stage additivity from 7 to 20 kHz, on which the stage-only deck's two records stand +3.37 and −0.41 dB from the sum, and the scatter of the NMOS bias branch alone, on which its deck still has two records.
2. **The measured scatter of a record is 2.20 to 4.17 dB at the row's band**, against a within-record standard error of 2.27 dB from the bin count; how much of it the estimator causes is open. Two records are not a reading of a set at the row's band, where eight pool to ±0.8 to ±1.5 dB in the mean of the edges.
3. **No cheaper deck for the row's records from leaving a group out.** The sustaining stage's three sets hold 78 % of the every-source power in the mean of the edges at the row's band and 15.8 % of the period jitter's variance: a deck without them would read 6.6 dB under the every-source records there if the sets add in power with the rest (a subtraction, −153.11 against −146.53 dBc/Hz, under an additivity assumption that stays open for the stage at this band), and the output chain's alone is at the white floor (section 47). Section 36's fewer sources are closed for the row's band: the row's records carry every group, and the twelve at the row's length still need the continuation of one transient across jobs or a longer unit ceiling (sections 29 and 38).
4. **The mean of the edges is still off every computed path**: −151.85 ± 1.11, −150.79 ± 0.78 and −156.11 ± 1.48 dBc/Hz at the row's band, against what section 31 computes for the sets in the crystal's phase 22 to 30 dB under them and `vref`'s path 1.9 to 10.1 dB under them (section 49). The harmonics of the impulse sensitivity on the switching trajectory (section 48's item 4) remain the uncomputed one.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Started (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `more-pair` | `klt-sim-4297724290e3` | `sim` | m6i.4xlarge | 6 | 15:15:22 | 1461 |
| `more-leads` | `klt-sim-683deba4f6db` | `sim` | m6i.4xlarge | 6 | 15:16:46 | 1214 |
| `more-reference` | `klt-sim-f74c0e898396` | `sim` | m6i.4xlarge | 6 | 15:25:02 | 1114 |

1. **The three pools ran on the `sim` profile, one worker a deck.** The decks were composed at 15:12 UTC and the pools submitted one after the other under `--wait-for-capacity 600`, each with a worker per deck, the unit bound at 3000 s for the pair's and 2700 s for the other two and the whole-job bound at the profile's ceiling (3590 s); the fleet started the pair's at 15:15:22, the leads' at 15:16:46 and the reference's at 15:25:02 UTC, and the units ran 1368 to 1387, 1187 to 1200 and 1080 to 1101 s. The step that submitted them was interrupted before it wrote this record and its client's log is not kept, so the asks each submission needed are not recorded; the submissions returned their ids at 15:15:14, 15:16:40 and 15:24:55 UTC.
2. Every record was read from the fleet's export (`read`, `collect`) and `verify` holds the four tables to the three sealed exports, run again on the host that wrote this section. Nothing ran on this host.

### What remains

This list replaces that of section 50.

1. Stage additivity from 7 to 20 kHz: the three sets' sum stands +3.37 and −0.41 dB from the stage-only deck's two records, and the cause of the first is not determined. The scatter of the NMOS bias branch alone is open too (two records).
2. The mean of the edges, the row's quantity: a path that reads it, now against eight records of each set (the pair's −151.85 ± 1.11, the leads' −150.79 ± 0.78 and the reference's −156.11 ± 1.48 dBc/Hz from 7 to 20 kHz) and their power sum 1.27 ± 0.83 dB under the every-source twins. The harmonics of the impulse sensitivity on the switching trajectory (section 48's item 4) are the uncomputed one.
3. Section 49's item 3's other half: the instances' currents over the switching trajectory rather than at the static operating point, which the over-prediction of 0.1 to 4.0 dB in the two lowest bands locates below 200 kHz, against the within-1 dB prediction of the two highest bands.
4. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, with every group's sources in the deck (the fewer sources of section 36 are closed at the row's band), each over the fleet's unit ceiling as one unit: the continuation of one transient across jobs or a longer unit ceiling.
5. Section 47's items 3 and 4: the red departure under 6 kHz; section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the three recorded jobs are attached and every unit is read again and held to the committed tables; nothing is launched on the fleet.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/more_realizations.py" compose   # each request dry-runs valid
python3 "$record/more_realizations.py" read more-pair klt-sim-4297724290e3 --workers 2 > /tmp/more-pair.csv
python3 "$record/more_realizations.py" read more-leads klt-sim-683deba4f6db --workers 2 > /tmp/more-leads.csv
python3 "$record/more_realizations.py" read more-reference klt-sim-f74c0e898396 --workers 2 > /tmp/more-reference.csv
# the untouched archive first: exact units in each table, every row but the wall time
python3 "$record/more_realizations.py" verify --workers 2
python3 "$record/more_realizations.py" summary
cd sim/tests
python3 -m unittest test_noise.MoreRealizations
```

To run the pools again instead, from another fresh checkout (a directory takes one run), submit and attach the ids the submissions return:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/more_realizations.py" compose
for job in more-pair more-leads more-reference; do
    id=$(klt sim "$record/_build/fleet/more/$job/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json |
         python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
    echo "$job $id"
    echo "$id" > "$record/_build/fleet/more/$job/job-id"
done
# once the three jobs report done (klt sim --job-status):
for job in more-pair more-leads more-reference; do
    python3 "$record/more_realizations.py" read "$job" "$(cat "$record/_build/fleet/more/$job/job-id")" --workers 2 > "/tmp/$job.csv"
done
python3 "$record/more_realizations.py" verify --workers 2   # the new exports against the untouched archive
```

## 52. The stage's own deck and the NMOS bias branch's at `T/800` in six more realizations: the three sets' edges and period jitter add in power to the stage's own records over eight, their means stand +1.94 ± 1.03 dB over them at the row's band with a record's scatter of 2.9 dB, and the branch's record scatters 3.07 dB in the mean, the estimator's own — 2026-12-27

Section 51 read the pair's, the leads' and the reference's decks in eight realizations and compared the three sets' means with the every-source records, since the stage-only deck had run at realizations 1 and 2 alone: against those two matched records the sum stood +3.37 and −0.41 dB, and what caused the first was not determined. Section 50 read the NMOS bias branch's deck in two realizations 4.1 dB apart in the mean. Section 51's item 1 asks for the stage's own deck at the six other realizations and for the scatter of the branch's record. Here realizations 3 to 8 of three decks run on the `sim` profile, one pool a kind with a worker per deck, each deck section 29's `split-800` deck at that realization with nothing changed but which sources it carries, as realizations 1 and 2 are in sections 47 and 50: section 47's `stage` deck (the fifteen instances of the sustaining stage and its bias, 26 sources), which the three sets of sections 48 and 49 partition, and section 50's two sets of the leads, the NMOS bias branch `mnm`, `mnbd` (4 sources) and the PMOS diode `mpbd` (2). All eighteen passed and settled; each kind is read below over its eight records beside its companions at the same realizations.

**The stage's own records over eight.** The filtered period RMS is **0.7545 ± 0.0010 ps, 15.95 % of the every-source records' variance** (1.8889 ± 0.0059 ps), the white floor of its own jitter −158.70 dBc/Hz; in every block of 1000 raw periods 0.72 to 0.81 ps over the eight, the blocks' lag-1 autocorrelation −0.24 to −0.10. From 7 to 20 kHz each edge reads **−133.43 ± 1.05 (rising) and −131.96 ± 1.01 dBc/Hz (falling), their half-distance −132.73 ± 1.00: 91.7, 95.5 and 95.3 % of the every-source power**, record by record −0.70 ± 0.44, −0.62 ± 0.33 and −0.56 ± 0.37 dB from the every-source twins; from 20 to 60 kHz 92 to 97 %, from 60 to 200 kHz 94 to 97 %, from 200 to 600 kHz 74 to 85 % and from 600 kHz to 1.8 MHz 56 to 74 %, the output chain's white sources holding the rest (section 47). **In the mean of the edges, the row's quantity, the stage's eight records read −149.05 ± 0.96 dBc/Hz from 7 to 20 kHz** (their standard deviation 2.72, from −152.77 to −144.03), 56.0 % of the every-source power, record by record −3.20 ± 0.57 dB from the every-source twins; **−150.37 ± 0.82 from 20 to 60 kHz** (standard deviation 2.33, 50.0 %), −147.49 ± 0.27 from 60 to 200 kHz, **−156.68 ± 0.13 from 200 to 600 kHz and −158.57 ± 0.11 from 600 kHz to 1.8 MHz**. The single bins read −146.86 ± 1.71 dBc/Hz at +10 kHz and −150.21 ± 1.88 at +30 kHz, against the every-source −144.49 ± 0.90 and −145.66 ± 1.75.

**The three sets' edges and period jitter add in power to the stage's own records over eight realizations, and their means do not resolve from addition in power at the row's band.** The three sets' power sum beside the stage's own record at each realization:

- **In each edge and in their half-distance the sum stands +0.68 ± 0.44, +0.85 ± 0.39 and +0.71 ± 0.38 dB over the stage's own records from 7 to 20 kHz**, from −1.96 to +2.02, −0.86 to +3.00 and −1.49 to +2.17 dB, the sum and the stage's record correlated 0.92 to 0.93 over the eight and every record within 3 dB of its twin; from 20 to 60 kHz −0.11 ± 0.30, −0.04 ± 0.25 and −0.08 ± 0.27 dB; **from 200 kHz to 1.8 MHz within 0.15 dB pooled** (+0.07 ± 0.14 to +0.14 ± 0.09 dB).
- **In the mean of the edges the sum stands +1.94 ± 1.03 dB over the stage's own records from 7 to 20 kHz**, −147.61 ± 0.73 against −149.05 ± 0.96 dBc/Hz, **record by record from −1.20 to +7.48 dB with a standard deviation of 2.91 dB and a correlation of 0.28**: not resolved from addition in power, as against the every-source twins it stood 1.27 ± 0.83 dB under them (section 51). From 20 to 60 kHz +0.57 ± 0.30 dB (correlation 0.95), from 200 to 600 kHz **+0.34 ± 0.15** and from 600 kHz to 1.8 MHz **+0.15 ± 0.09 dB**.
- **The period jitter adds in quadrature: 0.7509 ± 0.0013 ps against the stage's own 0.7545 ± 0.0010, 99.06 % of its variance**, record by record −0.0036 ± 0.0009 ps, no realization outside ±0.006 ps.

**What the eighth realization shows of the scatter.** The eighth's +7.48 dB is one record's: its pair's record reads −147.39 dBc/Hz in the mean at the row's band, the greatest of the pair's eight and 4.46 dB over their −151.85 ± 1.11, its falling edge −136.93, 3.55 dB over the pair's −140.48 ± 1.27, and its rising edge −143.16 within 1.3 dB of their −144.46 ± 1.04; the stage's own record at the same realization, which carries the same pair's streams, reads −152.66 in the mean and −133.61 and −132.29 in the edges, within its set's scatter. In the edges of the same realization the sum stands +0.09 and +0.78 dB from the stage's record. The first realization's +3.37 dB (section 48) is one of the same scatter, which runs from −1.20 to +7.48 dB over the eight; a band level's standard error within a record is 2.27 dB, and the sum of three records' means and a fourth's own each carry it. The mean of the edges is 17 to 19 dB under each edge (section 51) and is a remainder of two large modulations in antiphase (section 49); the edges repeat between a set's record and the stage's because the leads' sources hold 90 to 95 % of each, and the means do not because no set holds them. **The cause of a record's departure is not determined by these eight; what they determine is its size, 2.9 dB in the record by record difference, and that the stage's sources add in power everywhere the bands resolve a set's share.**

**The scatter of the NMOS bias branch's record is the estimator's own.** Over eight realizations the branch's records read **−149.09 ± 1.09 dBc/Hz in the mean of the edges from 7 to 20 kHz, standard deviation 3.07 dB, from −153.42 to −143.41**, against the within-record standard error of 2.27 dB; each edge scatters 3.34 and 3.52 dB at −133.80 ± 1.18 and −131.85 ± 1.25, their half-distance 3.48 dB at −132.82 ± 1.23; from 20 to 60 kHz the mean −151.38 ± 0.97, standard deviation 2.74; the single bin at +10 kHz −147.82 ± 1.67. **Section 50's two records, 4.13 dB apart in the mean, are one draw of it.** The PMOS diode's records scatter 4.99 dB in the mean at −160.78 ± 1.77 and 3.16 and 2.47 dB in the edges at −147.46 ± 1.12 and −147.95 ± 0.87. Beside the leads' records at the same realizations the branch holds **90.4, 108.7 and 100.1 % of the power in the rising edge, the falling edge and their half-distance** (record by record −0.38 ± 0.18, −0.01 ± 0.19 and −0.19 ± 0.16 dB) and 79.6 % of the leads' period-jitter variance (0.5264 ± 0.0010 against 0.5898 ± 0.0012 ps), the diode **3.9, 2.7 and 3.1 %** (−14.00 ± 1.49, −15.24 ± 1.33 and −14.71 ± 1.42 dB) and 20.35 % (0.2660 ± 0.0007 ps), as section 50 read its two.

**The leads' two sets add in power to the leads' records over eight.** Their sum beside the leads' record at each realization stands **−0.11 ± 0.21, +0.17 ± 0.18 and +0.03 ± 0.16 dB in the rising edge, the falling edge and their half-distance from 7 to 20 kHz**, from −0.70 to +1.02, −0.48 to +1.00 and −0.55 to +0.74 dB, correlated 0.98 to 0.99 with the leads' records; from 20 to 60 kHz within 0.17 ± 0.17 dB and from 200 kHz within 0.09 ± 0.04 dB in every sequence. **In the mean of the edges the sum stands +1.41 ± 0.59 dB over the leads' records at the row's band** (−148.81 ± 1.04 against −150.79 ± 0.78, from −0.62 to +3.70 dB, correlation 0.83), +0.09 ± 0.32 from 20 to 60 kHz, +0.31 ± 0.07 from 200 to 600 kHz and −0.03 ± 0.03 from 600 kHz to 1.8 MHz. **The period jitter adds in quadrature to 0.5898 ± 0.0010 ps against the leads' 0.5898 ± 0.0012, 99.99 % of its variance.** The band from 60 to 200 kHz is the deck's line's, counted twice: +2.60 to +2.87 dB over the leads' records in every sequence.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every noise deck is nominal N, tt, 25 °C, 3.30 V, output buffer and 50 fF load, `pierce_osc_v1.spice` as in section 23, `T/800` with `trtol` 1/16 on the dense streams, 800 exported samples per period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms: section 29's `dsplit_t800_r03` to `r08` with each kind's sources kept and every other source left out. The settling rows are [stage-eight-20261227.csv](stage-eight-20261227.csv), the block states [stage-eight-states-20261227.csv](stage-eight-states-20261227.csv), the single bins [stage-eight-offsets-20261227.csv](stage-eight-offsets-20261227.csv) and the two edges over the bands [stage-eight-edges-20261227.csv](stage-eight-edges-20261227.csv). `stage_eight.py summary` prints each kind over its eight records beside the every-source records, the output chain's, the stage's own and the leads' at the same realizations, the three sets' power sum record by record beside the stage's own records, the leads' two sets' beside the leads' records, the period jitter in quadrature and the scatter of the branch's and the diode's records. A level over eight records is their power mean; the ± beside it is the standard error of the arithmetic mean of the eight dB values.

### The decks

`seeded_pair.deck` takes `only` and `crystal=False` (sections 47 to 51); the three kinds are section 47's `stage` group and section 50's `nmirror` and `pdiode` sets. A kind's deck at realizations 1 and 2 still composes to its section's own, card for card, and at 3 to 8 every card the kind renders is the every-source deck's own and no other: the header names the subset (`source_only=`), the streams (`held_streams=dense`) and the shift (`source_shift=`), and the crystal is noiseless under the kind (`nt=None`).

| Unit | Kind | Sources | Deck (first 16) | Run (s) | Settled | Period change (ppm) | Swing (V) | Motional RMS (mA) | Raw period RMS (ps) | `jit.txt` (first 16) |
|---|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `dgrp_t800_stage_r01` (section 47) | stage | 26 | `2d25bcece6efe267` | 2205.8 | yes | +0.102 | 4.632257 | 2.738670 | 0.7595 | `d02605bf6031d8c3` |
| `dgrp_t800_stage_r02` (section 47) | stage | 26 | `b376457ebfba8cca` | 2108.8 | yes | +0.006 | 4.632134 | 2.738598 | 0.7555 | `7ea511e5560bbfef` |
| `dgrp_t800_stage_r03` | stage | 26 | `67d1f86585068a88` | 1623.7 | yes | −0.033 | 4.632130 | 2.738593 | 0.7559 | `49f57ad59c94ba51` |
| `dgrp_t800_stage_r04` | stage | 26 | `85acd394bb13027c` | 1613.4 | yes | −0.372 | 4.632198 | 2.738634 | 0.7585 | `b1a3ab94fc06dd6b` |
| `dgrp_t800_stage_r05` | stage | 26 | `9a70ef6e940e04d7` | 1622.9 | yes | −0.098 | 4.631987 | 2.738513 | 0.7538 | `b548e21c6a66d02f` |
| `dgrp_t800_stage_r06` | stage | 26 | `c455a9886985d874` | 1631.8 | yes | +0.369 | 4.632117 | 2.738589 | 0.7564 | `2979be0f122336eb` |
| `dgrp_t800_stage_r07` | stage | 26 | `374028beafa531f7` | 1637.1 | yes | −0.367 | 4.632263 | 2.738672 | 0.7580 | `67974fdb2b2a46c3` |
| `dgrp_t800_stage_r08` | stage | 26 | `a57973c8ee9a8604` | 1616.0 | yes | +0.088 | 4.632107 | 2.738583 | 0.7497 | `f690a26a818714af` |
| `dld_t800_nmirror_r01` (section 50) | nmirror | 4 | `1c76bb10e6a2f448` | 1097.1 | yes | +0.020 | 4.632187 | 2.738635 | 0.5295 | `21b65de0dba0438d` |
| `dld_t800_nmirror_r02` (section 50) | nmirror | 4 | `3c649fdec35ea6e9` | 1087.7 | yes | −0.074 | 4.632170 | 2.738620 | 0.5203 | `cda2a29a8d44b38b` |
| `dld_t800_nmirror_r03` | nmirror | 4 | `f69d0b260350aaa8` | 808.8 | yes | +0.126 | 4.632108 | 2.738585 | 0.5268 | `ad8aa03a839df586` |
| `dld_t800_nmirror_r04` | nmirror | 4 | `05eab9f1f61fe986` | 817.7 | yes | −0.221 | 4.632123 | 2.738594 | 0.5262 | `937ee52de3670082` |
| `dld_t800_nmirror_r05` | nmirror | 4 | `c36282a4fd4d1f1f` | 809.0 | yes | −0.143 | 4.632018 | 2.738532 | 0.5294 | `d9423e790a93d590` |
| `dld_t800_nmirror_r06` | nmirror | 4 | `8a0a80117dbd0c1b` | 809.7 | yes | +0.394 | 4.632125 | 2.738595 | 0.5251 | `213700db23e3f19c` |
| `dld_t800_nmirror_r07` | nmirror | 4 | `351a5b9b84b91516` | 809.8 | yes | −0.315 | 4.632206 | 2.738645 | 0.5289 | `f2fb05611dc15a56` |
| `dld_t800_nmirror_r08` | nmirror | 4 | `24513df317963f69` | 816.0 | yes | −0.041 | 4.632083 | 2.738570 | 0.5260 | `3e6c96678766f08c` |
| `dld_t800_pdiode_r01` (section 50) | pdiode | 2 | `a5e6473e4462f62e` | 1020.4 | yes | +0.079 | 4.632119 | 2.738592 | 0.2679 | `0c8f850ecc8b90e6` |
| `dld_t800_pdiode_r02` (section 50) | pdiode | 2 | `bf5041989991abaf` | 1012.7 | yes | +0.037 | 4.632118 | 2.738592 | 0.2668 | `a21e79b07d2a29c8` |
| `dld_t800_pdiode_r03` | pdiode | 2 | `7a94ed9748fc8f72` | 998.6 | yes | +0.057 | 4.632130 | 2.738599 | 0.2673 | `ecd9f5d3c5f0b84f` |
| `dld_t800_pdiode_r04` | pdiode | 2 | `7533fb41b39cb2d2` | 995.9 | yes | +0.034 | 4.632137 | 2.738602 | 0.2622 | `41b2a655f3a9c38a` |
| `dld_t800_pdiode_r05` | pdiode | 2 | `532054854a2b6a29` | 989.3 | yes | +0.047 | 4.632116 | 2.738591 | 0.2680 | `7fb77c5d0776869e` |
| `dld_t800_pdiode_r06` | pdiode | 2 | `82dfefd6efe3375a` | 1001.0 | yes | −0.055 | 4.632148 | 2.738610 | 0.2663 | `cf55be68309fd80c` |
| `dld_t800_pdiode_r07` | pdiode | 2 | `3dc1f36232533b9a` | 989.4 | yes | +0.139 | 4.632131 | 2.738598 | 0.2677 | `d39c1fbbeff69359` |
| `dld_t800_pdiode_r08` | pdiode | 2 | `d272c09efccb9841` | 986.4 | yes | +0.071 | 4.632126 | 2.738596 | 0.2641 | `13191ddb8e7db405` |

1. **The decks are settled at the stage's operating point.** Swing 4.631987 to 4.632263 V and motional RMS current 2.738513 to 2.738672 mA over the twenty-four; adjacent-window period change −0.372 to +0.394 ppm, and no block of 1000 raw periods alternates in any record. The eighteen new decks cost 1613 to 1637 s with the stage's 26 sources, 809 to 818 s with the branch's four and 986 to 1001 s with the diode's two, the first two kinds on a c7i.4xlarge and the diode's on a c6i.4xlarge; the stage's ran 2109 to 2206 s on an m6i.4xlarge in section 47.
2. **The line of section 33 is in every record of every kind**, at 67,383 Hz on both edges (−122.94 to −120.54 dBc/Hz rising and −119.74 to −117.62 falling, 15.8 to 20.8 dB over its neighbours with the stage's 26 sources, 16.4 to 21.5 with the branch's four and 30.3 to 37.2 with the diode's two), the deck's own, at one level in all.
3. **No kind gives the solver a step pattern of its own.** The eighteen decks accept 12,747,846 to 12,938,519 steps against the every-source 12,760,218 to 12,880,583 at the same realizations: within 1.2 % of their twins' counts.

### The stage's own records beside the every-source records

The bands and the four sequences are those of section 33. `set` is the power mean of the stage's eight records and `every` that of section 29's every-source records at the same realizations, each with the standard error of its mean; `share` is the set's power over the every-source records'; `twins` the difference record by record; `scatter` the standard deviation of the eight dB values. Levels in dBc/Hz.

| Band | Sequence | Set | Every | Share | Twins | Scatter |
|---|---|---:|---:|---:|---:|---:|
| `7k` | rising | −133.43 ± 1.05 | −133.05 ± 0.87 | 91.7 % | −0.70 ± 0.44 | 2.96 |
| `7k` | falling | −131.96 ± 1.01 | −131.75 ± 0.77 | 95.5 % | −0.62 ± 0.33 | 2.86 |
| `7k` | **fundamental** | **−149.05 ± 0.96** | **−146.53 ± 0.54** | **56.0 %** | **−3.20 ± 0.57** | 2.72 |
| `7k` | duty | −132.73 ± 1.00 | −132.52 ± 0.81 | 95.3 % | −0.56 ± 0.37 | 2.84 |
| `20k` | rising | −135.58 ± 0.31 | −135.43 ± 0.33 | 96.7 % | −0.14 ± 0.19 | 0.88 |
| `20k` | falling | −133.53 ± 0.43 | −133.19 ± 0.42 | 92.4 % | −0.36 ± 0.18 | 1.23 |
| `20k` | **fundamental** | **−150.37 ± 0.82** | **−147.35 ± 0.36** | **50.0 %** | **−3.43 ± 0.63** | 2.33 |
| `20k` | duty | −134.55 ± 0.38 | −134.38 ± 0.38 | 96.2 % | −0.17 ± 0.17 | 1.07 |
| `60k` | rising | −135.60 ± 0.23 | −135.32 ± 0.24 | 93.8 % | −0.27 ± 0.07 | 0.65 |
| `60k` | falling | −132.85 ± 0.22 | −132.69 ± 0.21 | 96.4 % | −0.16 ± 0.07 | 0.61 |
| `60k` | **fundamental** | **−147.49 ± 0.27** | **−145.91 ± 0.25** | **69.5 %** | **−1.59 ± 0.18** | 0.77 |
| `60k` | duty | −134.21 ± 0.22 | −134.08 ± 0.23 | 97.2 % | −0.12 ± 0.05 | 0.64 |
| `200k` | rising | −143.71 ± 0.14 | −142.41 ± 0.19 | 74.1 % | −1.29 ± 0.11 | 0.39 |
| `200k` | falling | −141.43 ± 0.16 | −140.38 ± 0.18 | 78.5 % | −1.04 ± 0.13 | 0.44 |
| `200k` | **fundamental** | **−156.68 ± 0.13** | **−150.16 ± 0.29** | **22.3 %** | **−6.47 ± 0.23** | 0.37 |
| `200k` | duty | −142.59 ± 0.15 | −141.88 ± 0.17 | 85.0 % | −0.70 ± 0.10 | 0.43 |
| `600k` | rising | −147.11 ± 0.12 | −144.60 ± 0.12 | 56.0 % | −2.52 ± 0.12 | 0.34 |
| `600k` | falling | −144.67 ± 0.12 | −142.86 ± 0.08 | 65.8 % | −1.82 ± 0.07 | 0.33 |
| `600k` | **fundamental** | **−158.57 ± 0.11** | **−150.47 ± 0.10** | **15.5 %** | **−8.10 ± 0.16** | 0.31 |
| `600k` | duty | −145.95 ± 0.12 | −144.65 ± 0.12 | 74.1 % | −1.30 ± 0.07 | 0.34 |

1. **Each edge of the stage's records is the every-source record's to within 1 dB from 7 kHz to 200 kHz**: 92 to 97 % of the every-source power in each edge and in their half-distance over the three lowest bands, record by record −0.70 ± 0.44 to −0.12 ± 0.05 dB. From 200 kHz the chain's set holds 15 to 26 % of each edge's power and 78 to 85 % of the mean's (section 47).
2. **In the mean the stage's records hold 50 to 70 % of the every-source power below 200 kHz and 16 to 22 % above it**: the stage's eight read −3.20 ± 0.57 and −3.43 ± 0.63 dB from the every-source twins in the two lowest bands, where the output chain's set reads −151.28 to −149.59 dBc/Hz of its own (section 47).
3. **The scatter of a stage record's mean is 2.72 and 2.33 dB in the two lowest bands**, against the within-record standard error of 2.27 and 1.31 dB: the estimator's, as for the three sets' records (section 51).

### The three sets' sum beside the stage's own records

The pair's, the leads' and the reference's power sum at each realization beside the stage's own record at that realization, the mean of the edges in the two lowest bands and the other three sequences from 7 to 20 kHz; `every` is the every-source record at the realization. Levels in dBc/Hz.

| Realization | Pair | Leads | Reference | Sum of the three | Stage | Sum over the stage | Every | Sum over every | Sum over the stage, rising | falling | duty |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | −151.19 | −152.50 | −154.19 | −147.69 | −151.06 | +3.37 | −148.83 | +1.14 | +1.37 | +3.00 | +2.17 |
| 2 | −155.38 | −152.89 | −159.32 | −150.36 | −149.95 | −0.41 | −145.84 | −4.52 | +1.47 | +1.42 | +1.48 |
| 3 | −156.93 | −152.40 | −160.17 | −150.58 | −149.77 | −0.81 | −147.21 | −3.37 | +1.30 | +0.69 | +0.98 |
| 4 | −150.89 | −150.60 | −164.60 | −147.64 | −150.04 | +2.40 | −146.33 | −1.31 | +0.37 | +1.00 | +0.69 |
| 5 | −155.89 | −150.73 | −155.18 | −148.52 | −149.60 | +1.08 | −146.71 | −1.81 | +2.02 | +0.81 | +1.22 |
| 6 | −152.57 | −152.53 | −160.30 | −149.19 | −152.77 | +3.58 | −147.41 | −1.78 | −1.96 | −0.86 | −1.49 |
| 7 | −152.79 | −146.47 | −156.64 | −145.23 | −144.03 | −1.20 | −143.85 | −1.38 | +0.77 | −0.04 | +0.33 |
| 8 | −147.39 | −153.05 | −151.45 | −145.18 | −152.66 | +7.48 | −148.07 | +2.89 | +0.09 | +0.78 | +0.30 |
| **pooled** | **−151.85 ± 1.11** | **−150.79 ± 0.78** | **−156.11 ± 1.48** | **−147.61 ± 0.73** | **−149.05 ± 0.96** | **+1.94 ± 1.03** | **−146.53 ± 0.54** | **−1.27 ± 0.83** | **+0.68 ± 0.44** | **+0.85 ± 0.39** | **+0.71 ± 0.38** |

The three sets' sum beside the stage's own record in every band and sequence over the eight (`record by record` is the sum's difference from the stage's record, with the standard error of its mean over the eight and their standard deviation, least and greatest values):

| Band | Sequence | Sum of the three | Stage | Record by record | Standard deviation | Least to greatest | Correlation |
|---|---|---:|---:|---:|---:|---:|---:|
| `7k` | rising | −132.67 | −133.43 ± 1.05 | +0.68 ± 0.44 | 1.24 | −1.96 to +2.02 | +0.92 |
| `7k` | falling | −131.32 | −131.96 ± 1.01 | +0.85 ± 0.39 | 1.11 | −0.86 to +3.00 | +0.92 |
| `7k` | **fundamental** | **−147.61** | **−149.05 ± 0.96** | **+1.94 ± 1.03** | **2.91** | **−1.20 to +7.48** | **+0.28** |
| `7k` | duty | −132.06 | −132.73 ± 1.00 | +0.71 ± 0.38 | 1.08 | −1.49 to +2.17 | +0.93 |
| `20k` | rising | −135.66 | −135.58 ± 0.31 | −0.11 ± 0.30 | 0.84 | −1.29 to +1.00 | +0.60 |
| `20k` | falling | −133.58 | −133.53 ± 0.43 | −0.04 ± 0.25 | 0.70 | −1.16 to +0.86 | +0.83 |
| `20k` | **fundamental** | **−149.99** | **−150.37 ± 0.82** | **+0.57 ± 0.30** | 0.85 | −0.36 to +2.00 | +0.95 |
| `20k` | duty | −134.63 | −134.55 ± 0.38 | −0.08 ± 0.27 | 0.77 | −1.26 to +0.89 | +0.74 |
| `60k` | rising | −131.57 | −135.60 ± 0.23 | +4.07 ± 0.13 | 0.38 | +3.44 to +4.75 | +0.96 |
| `60k` | falling | −128.65 | −132.85 ± 0.22 | +4.22 ± 0.12 | 0.34 | +3.56 to +4.70 | +0.96 |
| `60k` | **fundamental** | **−143.14** | **−147.49 ± 0.27** | **+4.39 ± 0.15** | 0.43 | +3.93 to +5.18 | +0.96 |
| `60k` | duty | −130.08 | −134.21 ± 0.22 | +4.16 ± 0.13 | 0.36 | +3.50 to +4.73 | +0.96 |
| `200k` | rising | −143.63 | −143.71 ± 0.14 | +0.08 ± 0.12 | 0.35 | −0.42 to +0.73 | +0.57 |
| `200k` | falling | −141.36 | −141.43 ± 0.16 | +0.08 ± 0.14 | 0.41 | −0.40 to +0.91 | +0.49 |
| `200k` | **fundamental** | **−156.35** | **−156.68 ± 0.13** | **+0.34 ± 0.15** | 0.41 | −0.15 to +0.83 | +0.09 |
| `200k` | duty | −142.52 | −142.59 ± 0.15 | +0.07 ± 0.14 | 0.39 | −0.42 to +0.84 | +0.53 |
| `600k` | rising | −147.03 | −147.11 ± 0.12 | +0.09 ± 0.08 | 0.22 | −0.21 to +0.45 | +0.77 |
| `600k` | falling | −144.54 | −144.67 ± 0.12 | +0.14 ± 0.09 | 0.26 | −0.32 to +0.45 | +0.66 |
| `600k` | **fundamental** | **−158.43** | **−158.57 ± 0.11** | **+0.15 ± 0.09** | 0.27 | −0.32 to +0.45 | +0.55 |
| `600k` | duty | −145.84 | −145.95 ± 0.12 | +0.12 ± 0.09 | 0.24 | −0.29 to +0.45 | +0.71 |

Filtered period RMS over 10,000 adjacent periods of the rising half-supply crossings of CLK_OUT, after the 200 MHz measurement filter, the three sets at each realization in quadrature beside the stage's own record:

| Realization | Pair (ps) | Leads (ps) | Reference (ps) | In quadrature (ps) | Stage (ps) | Difference (ps) | Every (ps) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.3303 | 0.5959 | 0.3302 | 0.7571 | 0.7576 | −0.0005 | 1.8868 |
| 2 | 0.3266 | 0.5854 | 0.3323 | 0.7482 | 0.7539 | −0.0057 | 1.8883 |
| 3 | 0.3313 | 0.5875 | 0.3258 | 0.7490 | 0.7530 | −0.0040 | 1.9260 |
| 4 | 0.3273 | 0.5904 | 0.3266 | 0.7499 | 0.7582 | −0.0083 | 1.8876 |
| 5 | 0.3274 | 0.5913 | 0.3287 | 0.7516 | 0.7529 | −0.0013 | 1.8770 |
| 6 | 0.3282 | 0.5893 | 0.3339 | 0.7526 | 0.7544 | −0.0018 | 1.8692 |
| 7 | 0.3320 | 0.5925 | 0.3255 | 0.7531 | 0.7565 | −0.0034 | 1.8867 |
| 8 | 0.3237 | 0.5861 | 0.3279 | 0.7455 | 0.7492 | −0.0037 | 1.8892 |
| **pooled** | **0.3284 ± 0.0010** | **0.5898 ± 0.0012** | **0.3289 ± 0.0011** | **0.7509 ± 0.0013** | **0.7545 ± 0.0010** | **−0.0036 ± 0.0009** | **1.8889 ± 0.0059** |

1. **The period jitter adds in the variance to the stage's own records**: in quadrature 0.7509 against 0.7545 ps, 99.5 % of the stage's own RMS and 99.06 % of its variance, record by record −0.0036 ± 0.0009 ps and every realization within 0.0083 ps. Section 51's comparison with the stage's first two records (0.7509 against 0.7558 ± 0.0018) stands over the eight.
2. **Each edge adds in power to the stage's own records**, with the sum and the stage's record correlated 0.92 to 0.93 at the row's band and 0.96 through the line's band, within 0.3 ± 0.3 dB at the row's band and within 0.15 dB pooled in every sequence from 200 kHz.
3. **The mean of the edges does not resolve from addition in power at the row's band**: +1.94 ± 1.03 dB over the eight, with a standard deviation of 2.91 dB and no correlation between the sum and the stage's record (0.28), where from 200 kHz the sum stands +0.34 ± 0.15 and +0.15 ± 0.09 dB. Against the every-source twins the same sum stood −1.27 ± 0.83 dB (section 51): the two comparisons bracket addition in power with the same scatter, and neither resolves from it.
4. **The band from 60 to 200 kHz is the deck's line's, counted three times in the sum and once in the stage's record**: +4.07 to +4.39 ± 0.15 dB over the eight in every sequence. The band is not the sources', and no kind divides it.

### The leads' two sets beside the leads' records

The branch's (`nmirror`) and the diode's (`pdiode`) records over eight realizations, the first two from section 50, beside section 49's `leads` records at the same realizations; `share` is the set's power over the leads' records'; `twins` the difference record by record. Levels in dBc/Hz.

| Band | Sequence | Branch | Leads | Share | Twins | Scatter | Diode | Share | Twins | Scatter |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `7k` | rising | −133.80 ± 1.18 | −133.36 ± 1.16 | 90.4 % | −0.38 ± 0.18 | 3.34 | −147.46 ± 1.12 | 3.9 % | −14.00 ± 1.49 | 3.16 |
| `7k` | falling | −131.85 ± 1.25 | −132.21 ± 1.09 | 108.7 % | −0.01 ± 0.19 | 3.52 | −147.95 ± 0.87 | 2.7 % | −15.24 ± 1.33 | 2.47 |
| `7k` | **fundamental** | **−149.09 ± 1.09** | **−150.79 ± 0.78** | **147.7 %** | **+1.01 ± 0.56** | **3.07** | **−160.78 ± 1.77** | **10.0 %** | **−12.39 ± 1.82** | **4.99** |
| `7k` | duty | −132.82 ± 1.23 | −132.82 ± 1.13 | 100.1 % | −0.19 ± 0.16 | 3.48 | −147.92 ± 0.98 | 3.1 % | −14.71 ± 1.42 | 2.76 |
| `20k` | rising | −136.23 ± 0.39 | −136.24 ± 0.38 | 100.0 % | −0.02 ± 0.15 | 1.11 | −150.82 ± 0.52 | 3.5 % | −14.66 ± 0.44 | 1.46 |
| `20k` | falling | −134.17 ± 0.50 | −134.27 ± 0.43 | 102.3 % | +0.03 ± 0.18 | 1.43 | −149.50 ± 0.52 | 3.0 % | −15.26 ± 0.57 | 1.47 |
| `20k` | **fundamental** | **−151.38 ± 0.97** | **−151.60 ± 0.76** | **105.4 %** | **−0.01 ± 0.33** | **2.74** | **−168.49 ± 0.78** | **2.0 %** | **−16.94 ± 0.67** | **2.22** |
| `20k` | duty | −135.19 ± 0.45 | −135.25 ± 0.39 | 101.4 % | +0.02 ± 0.16 | 1.27 | −150.18 ± 0.52 | 3.2 % | −14.98 ± 0.51 | 1.46 |
| `200k` | rising | −145.07 ± 0.16 | −144.69 ± 0.17 | 91.7 % | −0.38 ± 0.04 | 0.45 | −154.60 ± 0.13 | 10.2 % | −9.90 ± 0.19 | 0.36 |
| `200k` | falling | −142.93 ± 0.18 | −142.63 ± 0.18 | 93.3 % | −0.30 ± 0.04 | 0.52 | −153.52 ± 0.15 | 8.2 % | −10.88 ± 0.23 | 0.43 |
| `200k` | **fundamental** | **−159.35 ± 0.21** | **−159.23 ± 0.19** | **97.4 %** | **−0.12 ± 0.08** | **0.59** | **−169.31 ± 0.25** | **9.8 %** | **−10.10 ± 0.38** | **0.70** |
| `200k` | duty | −144.00 ± 0.17 | −143.66 ± 0.18 | 92.5 % | −0.34 ± 0.04 | 0.49 | −154.16 ± 0.14 | 8.9 % | −10.49 ± 0.21 | 0.40 |
| `600k` | rising | −149.43 ± 0.08 | −148.55 ± 0.10 | 81.6 % | −0.88 ± 0.06 | 0.22 | −156.11 ± 0.05 | 17.5 % | −7.56 ± 0.11 | 0.14 |
| `600k` | falling | −147.19 ± 0.07 | −146.46 ± 0.09 | 84.7 % | −0.72 ± 0.05 | 0.19 | −154.94 ± 0.07 | 14.2 % | −8.48 ± 0.09 | 0.20 |
| `600k` | **fundamental** | **−162.42 ± 0.08** | **−162.10 ± 0.10** | **92.7 %** | **−0.33 ± 0.03** | **0.23** | **−173.98 ± 0.15** | **6.5 %** | **−11.90 ± 0.16** | **0.42** |
| `600k` | duty | −148.33 ± 0.07 | −147.53 ± 0.09 | 83.2 % | −0.80 ± 0.06 | 0.20 | −155.55 ± 0.06 | 15.8 % | −8.02 ± 0.10 | 0.16 |

The two sets' power sum beside the leads' record at each realization over the eight:

| Band | Sequence | Sum of the two | Leads | Sum over the leads | Record by record | Least to greatest | Correlation |
|---|---|---:|---:|---:|---:|---:|---:|
| `7k` | rising | −133.62 | −133.36 ± 1.16 | −0.26 | −0.11 ± 0.21 | −0.70 to +1.02 | +0.98 |
| `7k` | falling | −131.74 | −132.21 ± 1.09 | +0.47 | +0.17 ± 0.18 | −0.48 to +1.00 | +0.99 |
| `7k` | **fundamental** | **−148.81** | **−150.79 ± 0.78** | **+1.98** | **+1.41 ± 0.59** | **−0.62 to +3.70** | **+0.83** |
| `7k` | duty | −132.68 | −132.82 ± 1.13 | +0.14 | +0.03 ± 0.16 | −0.55 to +0.74 | +0.99 |
| `20k` | rising | −136.09 | −136.24 ± 0.38 | +0.15 | +0.14 ± 0.14 | −0.61 to +0.54 | +0.93 |
| `20k` | falling | −134.05 | −134.27 ± 0.43 | +0.22 | +0.17 ± 0.17 | −0.73 to +0.78 | +0.95 |
| `20k` | **fundamental** | **−151.29** | **−151.60 ± 0.76** | **+0.31** | **+0.09 ± 0.32** | −1.50 to +1.43 | +0.96 |
| `20k` | duty | −135.05 | −135.25 ± 0.39 | +0.20 | +0.16 ± 0.15 | −0.67 to +0.63 | +0.94 |
| `60k` | rising | −133.21 | −135.78 ± 0.22 | +2.57 | +2.60 ± 0.10 | +2.31 to +2.97 | +1.00 |
| `60k` | falling | −130.31 | −132.98 ± 0.24 | +2.67 | +2.71 ± 0.11 | +2.34 to +3.18 | +0.99 |
| `60k` | **fundamental** | **−144.82** | **−147.62 ± 0.34** | **+2.80** | **+2.87 ± 0.17** | +2.30 to +3.51 | +0.98 |
| `60k` | duty | −131.73 | −134.36 ± 0.23 | +2.63 | +2.66 ± 0.11 | +2.33 to +3.09 | +0.99 |
| `200k` | rising | −144.61 | −144.69 ± 0.17 | +0.08 | +0.09 ± 0.04 | −0.02 to +0.31 | +0.98 |
| `200k` | falling | −142.57 | −142.63 ± 0.18 | +0.06 | +0.07 ± 0.04 | −0.09 to +0.26 | +0.98 |
| `200k` | **fundamental** | **−158.93** | **−159.23 ± 0.19** | **+0.30** | **+0.31 ± 0.07** | −0.04 to +0.55 | +0.92 |
| `200k` | duty | −143.60 | −143.66 ± 0.18 | +0.06 | +0.07 ± 0.04 | −0.06 to +0.26 | +0.98 |
| `600k` | rising | −148.58 | −148.55 ± 0.10 | −0.03 | −0.03 ± 0.06 | −0.28 to +0.25 | +0.81 |
| `600k` | falling | −146.51 | −146.46 ± 0.09 | −0.05 | −0.05 ± 0.05 | −0.24 to +0.20 | +0.85 |
| `600k` | **fundamental** | **−162.13** | **−162.10 ± 0.10** | **−0.03** | **−0.03 ± 0.03** | −0.19 to +0.10 | +0.96 |
| `600k` | duty | −147.58 | −147.53 ± 0.09 | −0.05 | −0.04 ± 0.05 | −0.27 to +0.22 | +0.83 |

1. **The two sets add in power to the leads' records in each edge and in their half-distance at the row's band**, −0.11 ± 0.21 to +0.17 ± 0.18 dB record by record over eight with correlations of 0.98 to 0.99, and within 0.17 ± 0.17 dB from 20 to 60 kHz and 0.09 ± 0.04 dB from 200 kHz. Section 50's reading over two stands: the pulse-width modulation of CLK_OUT is the branch's (90 to 109 % of the leads' power in each edge, 100.1 % in their half-distance), the diode's sources 3 to 4 % of it, 14 to 15 dB under.
2. **The period jitter adds in quadrature to the leads' own**: 0.5898 ± 0.0010 against 0.5898 ± 0.0012 ps, 99.99 % of its variance, record by record −0.0000 ± 0.0007 ps; the branch's 0.5264 ± 0.0010 ps hold 79.6 % of the leads' variance and the diode's 0.2660 ± 0.0007 the other 20.35 %, the white floors −161.83 and −167.76 dBc/Hz against the leads' −160.84.
3. **In the mean of the edges the sum stands +1.41 ± 0.59 dB over the leads' records at the row's band**, from −0.62 to +3.70 dB with a correlation of 0.83, +0.09 ± 0.32 from 20 to 60 kHz and −0.03 ± 0.03 from 600 kHz: the mean of a set's record is 17 to 18 dB under its edges (section 51) and scatters as the mean of a record does, 2.74 to 4.99 dB over the eight in the two sets against 2.20 in the leads' own records.
4. **The band from 60 to 200 kHz is the deck's line's, counted twice in the sum**: +2.60 to +2.87 ± 0.17 dB over the leads' records in every sequence.

### The scatter of a record

The standard deviation of the eight realizations' dB values in the mean of the edges, with each set's power mean and the standard error of that mean, beside the within-record standard error of the band (`se`, the bands' bin counts):

| Band | Within-record `se` | Pair | Leads | Reference | Stage | Branch | Diode |
|---|---:|---:|---:|---:|---:|---:|---:|
| `7k` | 2.27 | −151.85 ± 1.11, sd 3.13 | −150.79 ± 0.78, sd 2.20 | −156.11 ± 1.48, sd 4.17 | −149.05 ± 0.96, sd 2.72 | −149.09 ± 1.09, sd 3.07 | −160.78 ± 1.77, sd 4.99 |
| `20k` | 1.31 | −155.59 ± 0.53, sd 1.49 | −151.60 ± 0.76, sd 2.14 | −164.64 ± 0.66, sd 1.85 | −150.37 ± 0.82, sd 2.33 | −151.38 ± 0.97, sd 2.74 | −168.49 ± 0.78, sd 2.22 |
| `60k` | 0.69 | −148.01 ± 0.16, sd 0.45 | −147.62 ± 0.34, sd 0.96 | −148.12 ± 0.09, sd 0.27 | −147.49 ± 0.27, sd 0.77 | −147.61 ± 0.32, sd 0.92 | −148.06 ± 0.10, sd 0.29 |
| `200k` | 0.41 | −160.11 ± 0.18, sd 0.52 | −159.23 ± 0.19, sd 0.54 | −168.32 ± 0.18, sd 0.50 | −156.68 ± 0.13, sd 0.37 | −159.35 ± 0.21, sd 0.59 | −169.31 ± 0.25, sd 0.70 |
| `600k` | 0.24 | −161.26 ± 0.07, sd 0.20 | −162.10 ± 0.10, sd 0.29 | −171.63 ± 0.12, sd 0.35 | −158.57 ± 0.11, sd 0.31 | −162.42 ± 0.08, sd 0.23 | −173.98 ± 0.15, sd 0.42 |

1. **At the row's band every set's records scatter 2.20 to 4.99 dB in the mean against a within-record standard error of 2.27 dB**, and under 1.0 dB in the three highest bands against 0.69, 0.41 and 0.24: the scatter of a record's mean at the row's band is the estimator's in every set, and the branch's is not its own (3.07 dB against the three sets' 2.20 to 4.17 in section 51 and the stage's own 2.72). In the edges the scatter is 2.84 to 3.52 dB at the row's band for the stage's and the branch's records and under 0.7 dB from 200 kHz.
2. **Eight records pool the row's band to ±0.78 to ±1.77 dB in the mean of the edges** for the six columns, where the single bins at +10 kHz scatter 4.4 to 5.5 dB across the eight and pool to ±1.67 to ±1.93 (the stage's −146.86 ± 1.71 against the every-source −144.49 ± 0.90, the branch's −147.82 ± 1.67 against the leads' −149.53 ± 1.99 and the diode's −160.37 ± 1.93).

### What this makes of section 51's items

1. **Section 51's item 1 is answered in its size and open in its cause.** Over eight matched realizations the three sets' edges and their half-distance add in power to the stage's own records (+0.68 ± 0.44, +0.85 ± 0.39 and +0.71 ± 0.38 dB at the row's band, within 0.15 dB from 200 kHz) and their period jitter in quadrature to 99.06 % of its variance; in the mean of the edges the sum stands +1.94 ± 1.03 dB over the stage's own records at the row's band, record by record from −1.20 to +7.48 dB (standard deviation 2.91, correlation 0.28), not resolved from addition in power, as the every-source comparison was not (−1.27 ± 0.83 dB). The first realization's +3.37 dB is one of eight that include a +7.48; what a record's mean departs by is the estimator's scatter, and these records do not determine a cause beyond it. **The scatter of the NMOS bias branch alone is 3.07 dB in the mean over eight, the estimator's own**; section 50's two records 4.13 dB apart are one draw of it.
2. **The leads' two sets add in power to the leads' records in every sequence the bands resolve**, and the branch alone holds 90 to 109 % of each edge's power at the row's band over eight: the pulse-width modulation of CLK_OUT is the NMOS bias branch's in every realization, and its mean, like every set's, scatters 3 dB.
3. **The row's quantity is still read through a mean that no set holds.** In the mean of the edges at the row's band the stage's own records read −149.05 ± 0.96, the three sets' sum −147.61 ± 0.73 and the every-source records −146.53 ± 0.54 dBc/Hz: the output chain's set holds the 3.2 dB between the first and the last (section 47), and no partition of the stage's sources adds in it to within a record's scatter. The harmonics of the impulse sensitivity on the switching trajectory (section 48's item 4) remain the uncomputed path.
4. **No cheaper deck for the row's records from section 51's conclusion changes**: the stage's three sets hold 78 % of the every-source power in the mean at the row's band and 15.8 % of the period jitter's variance (0.7509 against 1.8889 ps in quadrature), the stage's own deck 56.0 % of the mean's power and 15.95 % of the jitter's (0.7545 ps).

### Where the records came from

| Job | Id | Profile | Instance | Decks | Started (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `eight-stage` | `klt-sim-8032669e1b35` | `sim` | c7i.4xlarge | 6 | 20:12:19 | 1651 |
| `eight-nmirror` | `klt-sim-92f4bfc5d018` | `sim` | c7i.4xlarge | 6 | 20:13:37 | 833 |
| `eight-pdiode` | `klt-sim-0e6c316e99ca` | `sim` | c6i.4xlarge | 6 | 20:14:48 | 1016 |

1. **The three pools ran on the `sim` profile, one worker a deck.** The decks were composed at 20:10 UTC and the pools submitted one after the other under `--wait-for-capacity 600`, each with a worker per deck, the unit bound at 3000 s for the stage's and 2700 s for the other two and the whole-job bound at the profile's ceiling (3590 s); each submission returned its id within 70 to 87 s of its start (20:12:13, 20:13:34 and 20:14:44 UTC) and the fleet started the jobs within 6 s of that, no refusal in the client's log. The units ran 1613 to 1637, 809 to 818 and 986 to 1001 s.
2. Every record was read from the fleet's export (`read`, `collect`) and `verify` holds the four tables to the three sealed exports, run again on the host that wrote this section. Nothing ran on this host.

### What remains

This list replaces that of section 51.

1. The cause of a record's departure in the mean of the edges at the row's band, now bounded at 2.9 dB record by record over eight matched pairs (+1.94 ± 1.03 dB over the stage's own records, −1.27 ± 0.83 under the every-source twins): whether the estimator's scatter accounts for all of it, or a record's mean carries an interaction between sets that the edges do not. Twenty records a set would resolve a shortfall of that size; none of the decks here is cheaper for it (section 36).
2. The mean of the edges, the row's quantity: a path that reads it, against the stage's own −149.05 ± 0.96, the branch's −149.09 ± 1.09 and the three sets' −151.85 ± 1.11, −150.79 ± 0.78 and −156.11 ± 1.48 dBc/Hz from 7 to 20 kHz. The harmonics of the impulse sensitivity on the switching trajectory (section 48's item 4) are the uncomputed one.
3. Section 49's item 3's other half: the instances' currents over the switching trajectory rather than at the static operating point, the over-prediction of 0.1 to 4.0 dB in the two lowest bands.
4. The PHASE-NOISE row at `T/800`: twelve more records at the row's length from the reference's start, with every group's sources in the deck, each over the fleet's unit ceiling as one unit: the continuation of one transient across jobs or a longer unit ceiling.
5. Section 47's items 3 and 4: the red departure under 6 kHz; section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the three recorded jobs are attached and every unit is read again and held to the committed tables; nothing is launched on the fleet.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/stage_eight.py" compose   # each request dry-runs valid
python3 "$record/stage_eight.py" read eight-stage klt-sim-8032669e1b35 --workers 2 > /tmp/eight-stage.csv
python3 "$record/stage_eight.py" read eight-nmirror klt-sim-92f4bfc5d018 --workers 2 > /tmp/eight-nmirror.csv
python3 "$record/stage_eight.py" read eight-pdiode klt-sim-0e6c316e99ca --workers 2 > /tmp/eight-pdiode.csv
# the untouched archive first: exact units in each table, every row but the wall time
python3 "$record/stage_eight.py" verify --workers 2
python3 "$record/stage_eight.py" summary
cd sim/tests
python3 -m unittest test_noise.StageEight
```

To run the pools again instead, from another fresh checkout (a directory takes one run), submit and attach the ids the submissions return:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/stage_eight.py" compose
for job in eight-stage eight-nmirror eight-pdiode; do
    id=$(klt sim "$record/_build/fleet/eight/$job/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json |
         python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
    echo "$job $id"
    echo "$id" > "$record/_build/fleet/eight/$job/job-id"
done
# once the three jobs report done (klt sim --job-status):
for job in eight-stage eight-nmirror eight-pdiode; do
    python3 "$record/stage_eight.py" read "$job" "$(cat "$record/_build/fleet/eight/$job/job-id")" --workers 2 > "/tmp/$job.csv"
done
python3 "$record/stage_eight.py" collect --workers 2
python3 "$record/stage_eight.py" verify --workers 2   # the new exports against the untouched archive
```

## 53. Drain-source current transfer to the clock edges at `T/800` — 2026-12-28

Sections 47 to 52 found more noise in the mean of the two clock edges than the available models predicted. The excess above the white floor falls approximately as 1/f between the two lowest offset bands, consistent with flicker current moving the edges through a direct, nearly flat transfer. Section 49 measured such a path through `vref` for the bias network. Here section 35's deterministic `T/800` reference deck `sbase_t800` adds a sinusoidal current across one drain-source port at a time. All ten ports were measured at 10 kHz and the five pair ports were also measured at 30 kHz. Two half-current runs test linearity for `mdp2` and `mnm`.

**The measured port currents move both clock edges.** The in-phase edge shifts from the network's ports are mostly in antiphase, as in the `vref` measurements of section 49. The reference devices produce about +307 and −325 ps on the two edges for 2.46 µA. The pair's mean-edge amplitudes range from 1.5 to 17.9 dB below their half-distance amplitudes. Across the pair's 10 and 30 kHz measurements, the magnitudes of the mean-edge transfers change by factors of 0.96 to 1.23 (up to 1.8 dB). The bias-network ports have only the 10 kHz measurements. Halving the current on the two control decks gives 0.4948–0.5003 times the full-current amplitudes across the four sequences, with phase differences within 0.002 rad.

**The in-phase path gives a band-matched estimate of mean-edge noise.** It is within 0.11–1.10 dB of the pair, leads, full bias network and stage records. At 20–60 kHz the pair prediction is −156.26 dBc/Hz against −155.59 ± 0.53. At the lower band the NMOS bias branch gives −151.18 against its eight-record mean of −149.09 ± 1.09 dBc/Hz, leaving a 2.09 dB deficit. Across the two bands the direct predictions for the individual edges are 0.30–2.51 dB above their records. The reference's mean-edge prediction is 17.28 dB below its record, which lies within the range measured on the source-free deck in section 37.

**The quadrature contains more than the DC sensitivity predicts.** For a sine current of amplitude `A`, the frequency perturbation `K A sin(ωt)` integrates to a cosine phase term of `−K A / ω` in cycles. A fixed-phase crossing moves by minus that phase divided by the carrier frequency, so its cosine coefficient is `+K A / (ω f₀)`. At 10 kHz, section 30's `K` predicts −4.35 ps for `mdp2`, −2.07 ps for `mlr` and −0.31 ps for `mdp1`. Their measured mean-edge values are −9.21, −9.19 and +8.46 ps. The first two agree in sign. These three measured magnitudes fall to 0.48, 0.52 and 0.55 of their 10 kHz values at 30 kHz, where the DC prediction falls to one third. The measured quadrature can include phase lag in the direct path. Its decomposition remains open.

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, with the output buffer and 50 fF load and `pierce_osc_v1.spice` as in section 23. The single card `Idrive <drain> <source> SIN(0 I f)` is inserted before the control block of `sbase_t800`. The reference deck composes to `397a9daafe864bc6`. The seventeen fitted records are in [port-path-20261228.csv](port-path-20261228.csv) and the predictions in [port-levels-20261228.csv](port-levels-20261228.csv). `port_path.py summary` prints the fits, linearity controls and prediction table. Each sequence is jointly fitted to a line, a sine and a cosine on a uniform period grid. The fitted coefficients are rotated from the sequence's own first time onto the drive's sine and cosine axes. In a planted 1.67-cycle test, the line-first fit used in section 49 takes about 7% of the sinusoid into the line.

### The decks

| Unit | Port | Current (µA) | Deck (first 16) | Run (s) | Period (ps) | Half the distance of the edges (ps) | `jit.txt` (first 16) |
|---|---|---:|---|---:|---:|---:|---|
| `port_t800_mdp1_10k` | `x1.ndl x1.vtail` | 14.48 | `4f474638d43195ca` | 1108.2 | 41666.825577 | 13743.9820 ± 1.0068 | `0625128a14421cf3` |
| `port_t800_mdp2_10k` | `xout x1.vtail` | 14.54 | `23f8378250f10db1` | 1116.8 | 41666.810137 | 13735.9445 ± 0.8193 | `a4e6d834754d50e3` |
| `port_t800_mtail_10k` | `x1.vtail 0` | 29.02 | `35d2e850b75a1c46` | 1113.7 | 41666.807053 | 13736.2526 ± 0.3093 | `8e82c4c5c5ab6aea` |
| `port_t800_mlm_10k` | `x1.ndl vdd` | 14.48 | `50bee5cbf77885a9` | 1114.9 | 41666.821348 | 13741.2269 ± 0.8453 | `4f1afb0738917353` |
| `port_t800_mlr_10k` | `xout vdd` | 14.54 | `3c89f768a84bf9bc` | 1130.4 | 41666.806859 | 13737.9823 ± 0.9778 | `2004c20a32f48524` |
| `port_t800_mnm_10k` | `x1.pbias x1.nbss` | 2.45 | `a90102b1447c4188` | 1116.3 | 41666.837687 | 13739.5641 ± 2.1873 | `07debdb4cf3c8f31` |
| `port_t800_mnbd_10k` | `x1.nbias x1.nbss` | 2.42 | `afb80c22c59fd321` | 1117.9 | 41666.797207 | 13729.7002 ± 1.6757 | `b637ed73f6da7d9a` |
| `port_t800_mpbd_10k` | `x1.pbias vdd` | 2.45 | `976c63848baa502b` | 1121.0 | 41666.838250 | 13739.6195 ± 2.2183 | `d450783c1b16c086` |
| `port_t800_miref_10k` | `x1.vref vdd` | 2.46 | `f1d525f1f879a862` | 1119.0 | 41666.788055 | 13728.1047 ± 2.2286 | `1b8a67f87c395ebf` |
| `port_t800_mref_10k` | `x1.vref 0` | 2.46 | `d384fa8fc8092b87` | 1116.3 | 41666.788047 | 13728.1084 ± 2.2286 | `754bfdd0484ae4e8` |
| `port_t800_mdp1_30k` | `x1.ndl x1.vtail` | 14.48 | `16d3e36551311e74` | 1117.8 | 41666.804813 | 13746.1879 ± 1.0898 | `59fedbf757713892` |
| `port_t800_mdp2_30k` | `xout x1.vtail` | 14.54 | `b0b15456b8f97f1b` | 1115.1 | 41666.818220 | 13735.6950 ± 0.8845 | `2c61c806cae1ea5a` |
| `port_t800_mtail_30k` | `x1.vtail 0` | 29.02 | `9198b3fb48b858b0` | 1120.0 | 41666.819220 | 13735.3668 ± 0.3351 | `48ce33b8a1bd2d62` |
| `port_t800_mlm_30k` | `x1.ndl vdd` | 14.48 | `05649f6937d278cc` | 1116.3 | 41666.807490 | 13742.9158 ± 0.9144 | `87c0ae0828b6d8db` |
| `port_t800_mlr_30k` | `xout vdd` | 14.54 | `64c38c83856bbecb` | 1115.5 | 41666.821025 | 13737.4102 ± 1.0592 | `afff0f6371976aab` |
| `port_t800_mdp2_10k_half` | `xout x1.vtail` | 7.27 | `837d7e44f66cd96e` | 1118.4 | 41666.811629 | 13735.8076 ± 0.4081 | `df8f597f064d4b84` |
| `port_t800_mnm_10k_half` | `x1.pbias x1.nbss` | 1.22 | `8f87e085c4f620aa` | 1101.5 | 41666.826069 | 13738.6185 ± 1.0918 | `004489919a3df37f` |

1. **The decks are the reference's with one card and the response is linear.** Removing its card gives section 35's `sbase_t800` byte for byte; the period is 41666.788 to 41666.838 ps over the seventeen against the reference's 41666.813893, the mean of half the distance of the edges 13728.10 to 13746.19 ps against the reference's 13736.41, and the standard error of that mean 0.31 to 2.23 ps, the export's interpolation of the crossing on a 52 ps grid. The half-current decks read 0.4959 to 0.5003 (`mdp2`) and 0.4948 to 0.4993 (`mnm`) of their full ones in the four sequences.
2. **The two pools' `mlr` decks read the same edges.** The first pool put its card inside the subcircuit with the top level's node names, and fifteen of its seventeen decks drove a dangling node: their edges read the reference's own 0.016 and 0.077 ps and the pool (`klt-sim-e5c1004cfd12`) is not a record. Its two live decks drew the current from XOUT into VDD (`mlr`) and into a dangling node (`mdp2`) and read the same four sequences to 0.01 ps; the second pool's `mlr` decks, the card at the top level, read +97.647 and −179.614 ps in phase at 10 kHz and +103.112 and −196.082 at 30 kHz: the first pool's own to three decimals.

### The two parts of each sequence's transfer at 10 kHz

The signed sine and cosine coefficients of each sequence are shown in ps. The final column gives the crossing-time cosine coefficient predicted by section 30's `K` at the same current and offset.

| Instance | Port | Current (µA) | Rising | Falling | Mean | Half-distance | `K`'s shift of the mean |
|---|---|---:|---:|---:|---:|---:|---:|
| `mdp1` | `x1.ndl x1.vtail` | 14.48 | −126.22 / −6.86 | +158.74 / +23.53 | +16.25 / +8.46 | +142.47 / +15.21 | −0.31 |
| `mdp2` | `xout x1.vtail` | 14.54 | +56.57 / +1.02 | −175.94 / −19.25 | −59.68 / −9.21 | −116.25 / −10.18 | −4.35 |
| `mtail` | `x1.vtail 0` | 29.02 | +80.86 / +6.03 | −6.54 / −5.76 | +37.17 / +0.10 | −43.70 / −5.87 | +2.20 |
| `mlm` | `x1.ndl vdd` | 14.48 | −84.88 / −3.62 | +154.69 / +20.42 | +34.89 / +8.50 | +119.78 / +12.05 | +3.05 |
| `mlr` | `xout vdd` | 14.54 | +97.65 / +4.05 | −179.61 / −22.20 | −40.97 / −9.19 | −138.62 / −13.16 | −2.07 |
| `mnm` | `x1.pbias x1.nbss` | 2.45 | −299.21 / −15.66 | +321.06 / +48.55 | +10.90 / +16.72 | +310.12 / +32.11 | +0.58 |
| `mnbd` | `x1.nbias x1.nbss` | 2.42 | +197.71 / +8.89 | −277.55 / −38.20 | −39.90 / −14.86 | −237.62 / −23.58 | −2.22 |
| `mpbd` | `x1.pbias vdd` | 2.45 | −305.38 / −16.10 | +323.66 / +49.16 | +9.11 / +16.81 | +314.50 / +32.64 | +0.58 |
| `miref` | `x1.vref vdd` | 2.46 | +306.97 / +16.15 | −324.83 / −49.53 | −8.90 / −16.95 | −315.89 / −32.85 | −0.72 |
| `mref` | `x1.vref 0` | 2.46 | +306.96 / +16.16 | −324.85 / −49.52 | −8.92 / −16.95 | −315.89 / −32.85 | −0.78 |

The pair's five at 30 kHz, the mean's in-phase and quadrature parts beside their 10 kHz values and the ratio of the whole slow transfer of each sequence between the offsets:

| Instance | Mean, in phase | Mean, quadrature | Rising × | Falling × | Mean × | Half-distance × |
|---|---:|---:|---:|---:|---:|---:|
| `mdp1` | +16.25 → +21.98 | +8.46 → +4.69 | 1.04 | 1.10 | 1.23 | 1.07 |
| `mdp2` | −59.68 → −64.29 | −9.21 → −4.44 | 1.07 | 1.07 | 1.07 | 1.07 |
| `mtail` | +37.17 → +35.53 | +0.10 → −0.61 | 1.02 | 1.41 | 0.96 | 1.08 |
| `mlm` | +34.89 → +39.72 | +8.50 → +4.38 | 1.05 | 1.08 | 1.11 | 1.07 |
| `mlr` | −40.97 → −46.47 | −9.19 → −4.78 | 1.06 | 1.09 | 1.11 | 1.08 |

1. **The network's instances drive the edges in antiphase.** Four ports produce in-phase edge magnitudes near 300–325 ps. The `mnbd` port gives +197.71 and −277.55 ps. The mean is 15.5–31.0 dB below the half-distance in this table. The rising and falling edges have quadrature-to-in-phase angles of about 3° and 8–9°, respectively. `miref` and `mref` read alike to 0.03 ps, as the bench has their ports at `vref` within 1.0 dB of 1:1.
2. **The pair's instances carry to the mean as well as to the duty.** `mdp2` and `mlr`, whose drains are XOUT, move the falling edge most (−175.94 and −179.61 ps), their means −59.68 and −40.97 ps, 5.7 and 10.4 dB under half the distance of their edges; `mtail` the rising edge +80.86 ps and the falling −6.54 with its mean +37.17 (1.5 dB under); `mdp1` and `mlm`, the mirror's side, −126.22 / +158.74 and −84.88 / +154.69 ps with their means +16.25 and +34.89 (17.9 and 10.5 dB under).
3. **The pair was swept at two offsets.** From 10 to 30 kHz the mean-edge transfer magnitude changes by factors of 0.96 to 1.23. The mean-edge quadrature magnitudes of `mdp1`, `mdp2`, `mlm` and `mlr` fall to 0.48–0.55 of their 10 kHz values. The small `mtail` quadrature changes from +0.10 to −0.61 ps.

### The levels beside the records

The calculation sums independent port powers using the injected period-average thermal and flicker current PSDs. For each archived realization it evaluates the PSDs at the FFT bins that section 33's estimator selects using the record's carrier and `plant_noise.bins_of`. It averages linear power over the 9 bins in `7k` (6.7–20 kHz) or the 27 bins in `20k` (20–60 kHz), then over the same realizations as the archive. The transfer of each port is held fixed within each band at the drive shown. The two pair measurements constrain its change between 10 and 30 kHz. The full within-band response, including the network above 10 kHz, remains unmeasured. “Together” sums the in-phase and quadrature powers before converting to dBc/Hz.

| Set | Band | Drive | Mean in phase | Mean quadrature | Mean together | Mean record | Rising in phase / record | Falling in phase / record | Half-distance in phase / record |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `pair` | `7k` | 10 kHz | −152.95 | −165.39 | −152.71 | −151.85 ± 1.11 | −143.06 / −144.46 | −139.87 / −140.48 | −141.48 / −142.50 |
| `pair` | `20k` | 30 kHz | −156.26 | −175.26 | −156.21 | −155.59 ± 0.53 | −147.14 / −147.74 | −143.44 / −143.74 | −145.24 / −145.73 |
| `reference` | `7k` | 10 kHz | −173.39 | −167.80 | −166.74 | −156.11 ± 1.48 | −142.64 / −143.56 | −142.15 / −143.18 | −142.39 / −143.60 |
| `nmirror` | `7k` | 10 kHz | −151.18 | −156.37 | −150.03 | −149.09 ± 1.09 | −132.23 / −133.80 | −130.80 / −131.85 | −131.51 / −132.82 |
| `leads` | `7k` | 10 kHz | −151.17 | −156.24 | −149.99 | −150.79 ± 0.78 | −132.07 / −133.36 | −130.67 / −132.21 | −131.36 / −132.82 |
| `bias` | `7k` | 10 kHz | −151.14 | −155.95 | −149.90 | −151.02 ± 1.16 | −131.70 / −134.21 | −130.37 / −132.48 | −131.03 / −133.34 |
| `stage` | `7k` | 10 kHz | −148.94 | −155.48 | −148.07 | −149.05 ± 0.96 | −131.40 / −133.43 | −129.91 / −131.96 | −130.66 / −132.73 |

### What this makes of section 52's items

1. **Item 2 is partly resolved.** The port measurements support a direct path to the mean of the edges through `vref` for the network and through the pair's drains. The in-phase prediction differs from the measured lower-band means by −1.10 dB for the pair, −0.38 dB for the leads, −0.12 dB for the bias network and +0.11 dB for the stage. Adding quadrature brings the NMOS bias branch within 0.94 dB of its record. The branch's in-phase deficit and the source-free contribution to the reference's mean remain open.
2. **Item 3 remains open.** The in-phase model overpredicts the individual edges by 0.61–2.51 dB in the lower band and 0.30–0.60 dB in the pair's upper band. The projected source PSDs and the fixed transfer within each band are both possible contributors to the residuals.
3. **The direct path supports the observed flicker shape.** The 1/f source PSDs pass through the measured slow transfer and produce more mean-edge noise than the carrier-shift path in section 31. The quadrature fits still need more offsets to distinguish the direct transfer's phase response from the carrier shift. The harmonics of the impulse sensitivity remain a candidate for the white path.
4. **Source coverage remains necessary.** The stage's three sets hold 78% of the every-source power in the mean at the row's band (section 52), and each of the ten measured instances has an in-phase response of its own.

### Where the records came from

| Job | Id | Profile | Instance | Decks | Started (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `port` | `klt-sim-7b2235208ced` | `sim` | c7i.4xlarge | 17 | 23:22:17 | 1150 |
| `port` (inside the subcircuit, not a record) | `klt-sim-e5c1004cfd12` | `sim` | c7i.4xlarge | 17 | 22:46:10 | 1140 |

1. **The pool ran on the `sim` profile with a worker a deck.** The decks were composed at 23:12 UTC and the pool submitted under `--wait-for-capacity 600`, refused `batch_no_capacity` at three asks (320 to 368 vCPU running with 32 to 320 in flight and 160 to 736 held by other launches against the 640 vCPU budget) and admitted at 23:22:11 UTC; the units ran 1101 to 1130 s. The first pool was submitted at 22:34 UTC, refused at four asks (144 to 208 vCPU running, 384 to 512 in flight and 32 to 480 held) and admitted at 22:46:10 UTC, its units 1109 to 1122 s.
2. The original waveform records came from the fleet export (`read`, `collect`). `verify` requires a passing sealed result for all seventeen archived units and compares each regenerated row apart from wall time.

### What remains

This list replaces that of section 52.

1. The white path: the harmonics of the impulse sensitivity on the switching trajectory, the current at `f_0` + Δf and `2f_0` + Δf in each port read as the slow current is here, to hold against the stage's white floor (−158.57 ± 0.11 dBc/Hz from 600 kHz to 1.8 MHz) and section 31's bench of the motional branch. About 20 decks at `T/800`, 1100 s a unit on the `sim` profile.
2. Section 30's `K` against the quadrature axis at more offsets (100 kHz, 350 kHz and 1 MHz, where the direct transfer has saturated and a carrier's shift would be a tenth or less of its 10 kHz size): three decks an instance for the pair's five, about 1100 s a unit.
3. Section 52's item 1 remains open. The record-to-record scatter in the mean is 2.9 dB over eight realizations. More realizations can separate estimator scatter from repeatable differences between the sets.
4. Measure the instances' source currents on the switching trajectory and the transfer across both bands to test the individual-edge residuals and the NMOS bias branch's mean-edge deficit.
5. Section 52's items 4 and 5: the PHASE-NOISE row at `T/800` (twelve more records at the row's length, each over the fleet's unit ceiling as one unit); the red departure under 6 kHz; section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the recorded job is attached and every unit is read again and held to the committed tables; nothing is launched on the fleet.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/port_path.py" compose   # the request dry-runs valid
python3 "$record/port_path.py" read klt-sim-7b2235208ced > /tmp/port.jsonl
python3 "$record/port_path.py" collect
python3 "$record/port_path.py" verify
python3 "$record/port_path.py" levels
python3 "$record/port_path.py" summary
cd sim/tests
python3 -m unittest test_noise.PortPath
```

To run the pool again instead, from another fresh checkout (a directory takes one run), submit and attach the id the submission returns:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/port_path.py" compose
id=$(klt sim "$record/_build/fleet/port/port/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json | \
     python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
echo "$id" > "$record/_build/fleet/port/port/job-id"
# once the job reports done (klt sim --job-status):
python3 "$record/port_path.py" read "$(cat "$record/_build/fleet/port/port/job-id")" > /tmp/port.jsonl
python3 "$record/port_path.py" collect
python3 "$record/port_path.py" verify
```
## 54. The harmonics of the impulse sensitivity: a current beside the carrier and its second harmonic in each port at `T/800` — 2026-12-28

Section 53 read the DC term of each port's impulse sensitivity, the transfer of a slow current to the two edges, and found it predicting every set's edges in every band and the mean of the edges in the lowest band. In the mean, from 200 kHz up, the records stood 3 to 5 dB over that path, and the harmonics of the sensitivity were the uncomputed one: a current at `f_0` + Δf mixes with the first harmonic and reads as a modulation at Δf, a current at `2f_0` + Δf with the second, and white noise reaches Δf through every harmonic at once while 1/f noise reaches it through the DC term alone. Section 31's AC bench computed the motional current's carrier shift at −181.21 dBc/Hz at +10 kHz falling 20 dB a decade, 39 dB under the reading. Here section 35's deterministic `T/800` reference deck `sbase_t800` carries a sinusoidal current across the drain-source port of one instance at a time at section 30's amplitude and names, at `f_0` + 30 kHz in the ten instances of the pair and the bias network and at `2f_0` + 30 kHz in the same ten, with `mdp2` at half its current beside the carrier. `f_0` is the reference deck's carrier, 23,999,915 Hz. Each record is read as section 53's, at the offset of 30 kHz. All ten ports were measured beside the carrier and beside its second harmonic at 30 kHz, with `mdp2` at half its current beside the carrier.

**A current beside the carrier moves the edges directly, and the response is the current's.** In every port the fitted modulation at 30 kHz stands at 4.0 to 187.0 ps over the window's own 0.05 to 1.11 ps of standard error, the half-current deck reads 0.4973 to 0.4995 of the full one in the four sequences with their phases within 0.0015 rad, and the period and the mean of half the distance of the edges are the reference's own to 0.6 ppm and 4.7 ps. Beside the carrier the edges move most through the tail and the mirror: `mtail` 125.5 and 187.0 ps in the two edges, `mdp1` 91.7 and 83.8, `mnbd` 118.4 and 162.4; in the mean of the edges through the drains at XOUT, `mdp2` 44.9 ps and `mlr` 29.3, against 3.95 in `mdp1` and 20.2 in `mlm`. Beside the second harmonic the mean moves most through the mirror's side and the tail: `mdp1` 31.1 ps (7.9 times its transfer beside the carrier), `mtail` 33.4 (1.01 times), `mlm` 16.6 and `mnbd` 30.6, where `mdp2`'s falls to 4.0 ps, 0.09 of its own beside the carrier. In the edges the second harmonic's transfer is 0.11 to 0.82 of the first's in every instance but `mlm` and `mlr`.

**In the edges the harmonic path is 5 to 25 dB under the records, and in the mean of the pair and the stage it is the direct path's own size.** With the decks' thermal PSDs at the carrier through twice each measured transfer's square (the two sidebands of a harmonic taken as one), the harmonic path gives the pair's mean −165.43 dBc/Hz at every offset and the stage's −163.99, where the direct path of section 53 gives −163.05 and −160.75 at 200 to 600 kHz and −164.62 and −163.03 from 600 kHz to 1.8 MHz. Together the two paths predict the pair's mean at −161.07 and −162.00 against its records' −160.11 ± 0.18 and −161.26 ± 0.07, and the stage's at −159.06 and −160.47 against −156.68 ± 0.13 and −158.57 ± 0.11: the records stand 0.96 and 0.74 dB over the sum for the pair and 2.38 and 1.90 dB for the stage, where the direct path alone stood 2.94 and 3.36, and 4.07 and 4.46 dB under them. In the edges the harmonic path stands 5.0 to 8.6 dB under the pair's records and 9.3 to 13.9 dB under the stage's from 200 kHz up; summed with the direct path it moves the pair's prediction by 0.7 to 1.8 dB and the stage's by 0.2 to 0.6 dB, to within 0.5 dB of the records in every edge and band but the stage's falling edge and half-distance from 200 to 600 kHz (+0.99 and +0.71 dB). The network's sets gain nothing in the mean from either harmonic: the path stands 4.9 to 5.1 dB under their direct path from 200 to 600 kHz and 1.3 to 1.5 dB under it from 600 kHz to 1.8 MHz, and their means read 3.6 to 4.4 dB over the two together, within 3 dB of the source-free deck's own reading there (section 34).

Both DUT rows remain `incomplete` against the draft at `e51a57f`. Every deck is nominal N, tt, 25 °C, 3.30 V, with the output buffer and 50 fF load and `pierce_osc_v1.spice` as in section 23, `T/800` with `trtol` 1/16, 800 samples a period and the last 10,050 CLK_OUT periods before EN falls at 0.55 ms. The single card `Idrive <drain> <source> SIN(0 I n f_0 + 30e3)` is inserted before the control block of `sbase_t800`, which composes to `397a9daafe864bc6`. The twenty-one fitted records are in [white-path-20261228.csv](white-path-20261228.csv) and the predictions in [white-levels-20261228.csv](white-levels-20261228.csv). `white_path.py summary` prints the fits, the linearity control and the prediction table. Each sequence is fitted as section 53's, to a line, a sine and a cosine on the uniform period grid. The injected sinusoid's phase relative to the carrier's is not read from CLK_OUT alone, so the amplitude over the current is the transfer's magnitude and the fitted phase is kept in the frame of the window's middle, comparable between decks and not decomposed.

### The decks

| Unit | Port | Current (µA) | Harmonic | Frequency (MHz) | Deck (first 16) | Run (s) | Period (ps) | Half the distance of the edges (ps) | `jit.txt` (first 16) |
|---|---|---:|---:|---:|---|---:|---:|---:|---|
| `port_t800_mdp1_f1p30k` | `x1.ndl x1.vtail` | 14.48 | 1 | 24.0299150 | `81fe08f325f0cabb` | 1257.7 | 41666.795580 | 13737.9667 ± 0.6207 | `01c07df55737a1c3` |
| `port_t800_mdp2_f1p30k` | `xout x1.vtail` | 14.54 | 1 | 24.0299150 | `3eda3db3d13cd647` | 1244.4 | 41666.807467 | 13736.5448 ± 0.5454 | `6ec07591bda299f4` |
| `port_t800_mtail_f1p30k` | `x1.vtail 0` | 29.02 | 1 | 24.0299150 | `51e4a03580bf6555` | 889.2 | 41666.839373 | 13741.1026 ± 1.1024 | `181a8e26b57fa3f6` |
| `port_t800_mlm_f1p30k` | `x1.ndl vdd` | 14.48 | 1 | 24.0299150 | `052d72f5bb832331` | 1253.2 | 41666.807950 | 13736.6845 ± 0.0793 | `577279eae6e30784` |
| `port_t800_mlr_f1p30k` | `xout vdd` | 14.54 | 1 | 24.0299150 | `ff0feb4496fcb84c` | 1254.7 | 41666.819724 | 13736.2189 ± 0.0538 | `66dcf7df80638d35` |
| `port_t800_mnm_f1p30k` | `x1.pbias x1.nbss` | 2.45 | 1 | 24.0299150 | `d044f0755b5d9371` | 1245.0 | 41666.817147 | 13735.6961 ± 0.2440 | `438f9dfac1bc5857` |
| `port_t800_mnbd_f1p30k` | `x1.nbias x1.nbss` | 2.42 | 1 | 24.0299150 | `a4acd021beb7c23e` | 902.8 | 41666.789957 | 13738.5629 ± 0.9825 | `3d34dbd6282d93aa` |
| `port_t800_mpbd_f1p30k` | `x1.pbias vdd` | 2.45 | 1 | 24.0299150 | `82025b00346ff071` | 1252.2 | 41666.815993 | 13735.5775 ± 0.2427 | `1e798e842dd17026` |
| `port_t800_miref_f1p30k` | `x1.vref vdd` | 2.46 | 1 | 24.0299150 | `4414d4162bcb1f9a` | 902.3 | 41666.812247 | 13737.2306 ± 0.2465 | `cb56ea20aa7be660` |
| `port_t800_mref_f1p30k` | `x1.vref 0` | 2.46 | 1 | 24.0299150 | `7c1c870eefb36ce7` | 903.6 | 41666.812338 | 13737.2302 ± 0.2465 | `3592dde4cd9ea949` |
| `port_t800_mdp2_f1p30k_half` | `xout x1.vtail` | 7.27 | 1 | 24.0299150 | `0a24e2b97b6a36d2` | 902.8 | 41666.810510 | 13736.2739 ± 0.2719 | `5fba667bbafc8441` |
| `port_t800_mdp1_f2p30k` | `x1.ndl x1.vtail` | 14.48 | 2 | 48.0298300 | `2b6917bcb4fcdf95` | 1072.1 | 41666.808705 | 13737.0222 ± 0.2424 | `e02e69624e2b48d8` |
| `port_t800_mdp2_f2p30k` | `xout x1.vtail` | 14.54 | 2 | 48.0298300 | `218caaf75494698c` | 1067.2 | 41666.814216 | 13736.4712 ± 0.0628 | `61b31912499823b3` |
| `port_t800_mtail_f2p30k` | `x1.vtail 0` | 29.02 | 2 | 48.0298300 | `91d69e84c7d23663` | 906.5 | 41666.820576 | 13735.2401 ± 0.2441 | `d6b20b65cbff4a13` |
| `port_t800_mlm_f2p30k` | `x1.ndl vdd` | 14.48 | 2 | 48.0298300 | `32e241f37efc5853` | 906.0 | 41666.812426 | 13736.6961 ± 0.1232 | `0ff8dce3a82c2f55` |
| `port_t800_mlr_f2p30k` | `xout vdd` | 14.54 | 2 | 48.0298300 | `cc9c482c2a3f8318` | 906.9 | 41666.817497 | 13736.5236 ± 0.1467 | `0cf97b58270b1bf6` |
| `port_t800_mnm_f2p30k` | `x1.pbias x1.nbss` | 2.45 | 2 | 48.0298300 | `600a8ebfd3cf5030` | 1099.3 | 41666.816875 | 13736.4585 ± 0.0856 | `88955f90d10084dd` |
| `port_t800_mnbd_f2p30k` | `x1.nbias x1.nbss` | 2.42 | 2 | 48.0298300 | `587fddb87342b3a6` | 1258.1 | 41666.807144 | 13736.0723 ± 0.2611 | `fe30322ef330f82b` |
| `port_t800_mpbd_f2p30k` | `x1.pbias vdd` | 2.45 | 2 | 48.0298300 | `467df90b7ed9263a` | 1256.8 | 41666.816621 | 13736.4692 ± 0.0748 | `5f18f296a3083da9` |
| `port_t800_miref_f2p30k` | `x1.vref vdd` | 2.46 | 2 | 48.0298300 | `310fa75b60e3f568` | 906.6 | 41666.810231 | 13736.5119 ± 0.0771 | `761cd504d2f7315c` |
| `port_t800_mref_f2p30k` | `x1.vref 0` | 2.46 | 2 | 48.0298300 | `6be3ab647f9ea64a` | 1098.6 | 41666.810369 | 13736.4958 ± 0.0771 | `9086bed355dbb97f` |

1. **The decks are the reference's with one card and the response is the current's.** Removing its card gives section 35's `sbase_t800` byte for byte; the period is 41666.789957 to 41666.839373 ps over the twenty-one against the reference's 41666.813893, the mean of half the distance of the edges 13735.24 to 13741.10 ps against the reference's 13736.41, and the standard error of that mean 0.05 to 1.11 ps. The half-current deck reads 0.4973 (rising), 0.4989 (falling), 0.4995 (mean) and 0.4986 (half-distance) of its full one.
2. **The twenty-one ran in two pools on the `sim` profile with a worker a deck**, 889 to 1258 s a unit on an m6i.4xlarge.

### The harmonics' transfers at 30 kHz

Each cell gives the fitted amplitude in ps and, in brackets, the transfer in ps/µA: the rising edge, the falling edge, their mean and half their distance.

| Instance | Current (µA) | Beside the carrier, `f_0` + 30 kHz | Beside the second harmonic, `2f_0` + 30 kHz | Second over first |
|---|---:|---|---|---|
| `mdp1` | 14.48 | 91.69 [6.33] / 83.80 [5.79] / 3.95 [0.27] / 87.75 [6.06] | 35.19 [2.43] / 55.13 [3.81] / 31.06 [2.14] / 34.27 [2.37] | 0.384 / 0.658 / 7.863 / 0.391 |
| `mdp2` | 14.54 | 32.28 [2.22] / 121.99 [8.39] / 44.88 [3.09] / 77.12 [5.30] | 4.86 [0.33] / 12.87 [0.89] / 4.01 [0.28] / 8.86 [0.61] | 0.151 / 0.106 / 0.089 / 0.115 |
| `mtail` | 29.02 | 125.52 [4.32] / 187.02 [6.44] / 33.12 [1.14] / 155.78 [5.37] | 42.63 [1.47] / 52.84 [1.82] / 33.37 [1.15] / 34.51 [1.19] | 0.340 / 0.283 / 1.008 / 0.222 |
| `mlm` | 14.48 | 29.82 [2.06] / 13.30 [0.92] / 20.21 [1.40] / 11.16 [0.77] | 14.90 [1.03] / 30.53 [2.11] / 16.55 [1.14] / 17.41 [1.20] | 0.500 / 2.296 / 0.819 / 1.559 |
| `mlr` | 14.54 | 31.67 [2.18] / 28.85 [1.98] / 29.33 [2.02] / 7.58 [0.52] | 25.58 [1.76] / 23.58 [1.62] / 13.24 [0.91] / 20.74 [1.43] | 0.808 / 0.817 / 0.451 / 2.736 |
| `mnm` | 2.45 | 40.27 [16.47] / 29.01 [11.86] / 6.31 [2.58] / 34.52 [14.12] | 17.26 [7.06] / 8.18 [3.34] / 6.01 [2.46] / 12.09 [4.95] | 0.429 / 0.282 / 0.953 / 0.350 |
| `mnbd` | 2.42 | 118.38 [49.00] / 162.37 [67.21] / 30.14 [12.48] / 138.85 [57.48] | 48.23 [19.96] / 47.71 [19.75] / 30.63 [12.68] / 36.92 [15.28] | 0.407 / 0.294 / 1.016 / 0.266 |
| `mpbd` | 2.45 | 39.83 [16.29] / 28.85 [11.80] / 5.49 [2.24] / 34.34 [14.04] | 15.62 [6.39] / 5.95 [2.43] / 5.29 [2.16] / 10.57 [4.32] | 0.392 / 0.206 / 0.965 / 0.308 |
| `miref` | 2.46 | 40.41 [16.45] / 29.34 [11.94] / 5.54 [2.25] / 34.87 [14.19] | 16.11 [6.56] / 6.16 [2.51] / 5.48 [2.23] / 10.89 [4.43] | 0.399 / 0.210 / 0.991 / 0.312 |
| `mref` | 2.46 | 40.40 [16.44] / 29.35 [11.95] / 5.53 [2.25] / 34.87 [14.19] | 16.11 [6.56] / 6.15 [2.50] / 5.50 [2.24] / 10.89 [4.43] | 0.399 / 0.209 / 0.995 / 0.312 |

1. **Beside the carrier the edges move most through the tail, the mirror's `mdp1` and the network's `mnbd`**, 84 to 187 ps at 14 to 29 µA and 118 to 162 ps at 2.4 µA, and the mean of the edges through the drains at XOUT: `mdp2` 44.88 ps and `mlr` 29.33 against 3.95 in `mdp1`, 20.21 in `mlm` and 5.5 to 6.3 in the network's four others. The network's four ports other than `mnbd` read alike in the mean (5.49 to 6.31 ps) and in the edges (28.9 to 40.3 ps).
2. **Beside the second harmonic the mean moves through the mirror's side and the tail**: `mtail` 33.37 ps, `mdp1` 31.06, `mnbd` 30.63, `mlm` 16.55, where `mdp2` reads 4.01 and `mlr` 13.24. In the edges the second harmonic's transfer is 0.11 to 0.82 of the first's in every instance but `mlm` (2.30 in the falling edge and 1.56 in the half-distance) and `mlr` (2.74 in the half-distance); in the mean 7.86 in `mdp1`, 0.09 to 0.45 in the pair's drains at XOUT, 0.82 in `mlm`, 1.01 in `mtail` and 0.95 to 1.02 in the network's.
3. **Beside the carrier the mean stands 4.7 to 26.9 dB under half the distance in every port but `mlm` and `mlr`** (5.1 and 11.7 dB over it), the drains at XOUT's partners on the mirror's side, as the slow current's direct path has the pair (section 53).

### The levels beside the records

The direct path is section 53's: the slow transfers at 10 kHz in the lowest band and for the network above it, the pair's 30 kHz decks above it, and the thermal and 1/f PSDs the decks inject averaged in linear power over each band's FFT bins. The harmonic path takes the thermal PSD and the 1/f fit at the carrier and at its second harmonic through twice each measured transfer's square, the harmonic's two sidebands taken as one and the transfers held at their 30 kHz reading in every band. Levels in dBc/Hz; `record over sum` is the record's level less the two paths' power sum.

| Set | Band | Drives (Hz) | Mean, direct | Mean, harmonic | Mean, together | Mean record | Record over sum | Rising direct / harmonic / record | Falling direct / harmonic / record | Half-distance direct / harmonic / record |
|---|---|---|---:|---:|---:|---:|---:|---|---|---|
| `pair` | `7k` | 10000 | −152.95 | −165.43 | −152.72 | −151.85 ± 1.11 | +0.87 | −143.06 / −163.31 / −144.46 | −139.87 / −156.53 / −140.48 | −141.48 / −159.76 / −142.50 |
| `pair` | `20k` | 30000 | −156.26 | −165.43 | −155.77 | −155.59 ± 0.53 | +0.18 | −147.14 / −163.31 / −147.74 | −143.44 / −156.53 / −143.74 | −145.24 / −159.76 / −145.73 |
| `pair` | `200k` | 30000 | −163.05 | −165.43 | −161.07 | −160.11 ± 0.18 | +0.96 | −155.91 / −163.31 / −154.74 | −151.32 / −156.53 / −149.72 | −153.49 / −159.76 / −152.20 |
| `pair` | `600k` | 30000 | −164.62 | −165.43 | −162.00 | −161.26 ± 0.07 | +0.74 | −159.15 / −163.31 / −157.82 | −153.64 / −156.53 / −151.53 | −156.15 / −159.76 / −154.44 |
| `reference` | `7k` | 10000 | −173.39 | −183.27 | −172.96 | −156.11 ± 1.48 | +16.85 | −142.64 / −168.33 / −143.56 | −142.15 / −171.56 / −143.18 | −142.39 / −169.84 / −143.60 |
| `reference` | `200k` | 10000 | −183.55 | −183.27 | −180.39 | −168.32 ± 0.18 | +12.07 | −152.80 / −168.33 / −152.18 | −152.31 / −171.56 / −151.00 | −152.55 / −169.84 / −151.65 |
| `reference` | `600k` | 10000 | −184.54 | −183.27 | −180.85 | −171.63 ± 0.12 | +9.22 | −153.79 / −168.33 / −153.77 | −153.30 / −171.56 / −152.56 | −153.54 / −169.84 / −153.19 |
| `nmirror` | `7k` | 10000 | −151.18 | −169.79 | −151.12 | −149.09 ± 1.09 | +2.03 | −132.23 / −159.93 / −133.80 | −130.80 / −157.82 / −131.85 | −131.51 / −159.10 / −132.82 |
| `nmirror` | `200k` | 10000 | −164.70 | −169.79 | −163.52 | −159.35 ± 0.21 | +4.17 | −145.78 / −159.93 / −145.07 | −144.34 / −157.82 / −142.93 | −145.05 / −159.10 / −144.00 |
| `nmirror` | `600k` | 10000 | −168.33 | −169.79 | −165.99 | −162.42 ± 0.08 | +3.57 | −149.45 / −159.93 / −149.43 | −148.01 / −157.82 / −147.19 | −148.72 / −159.10 / −148.33 |
| `leads` | `7k` | 10000 | −151.17 | −169.67 | −151.11 | −150.79 ± 0.78 | +0.32 | −132.07 / −159.54 / −133.36 | −130.67 / −157.70 / −132.21 | −131.36 / −158.87 / −132.82 |
| `leads` | `200k` | 10000 | −164.66 | −169.67 | −163.47 | −159.23 ± 0.19 | +4.24 | −145.33 / −159.54 / −144.69 | −143.98 / −157.70 / −142.63 | −144.64 / −158.87 / −143.66 |
| `leads` | `600k` | 10000 | −168.26 | −169.67 | −165.90 | −162.10 ± 0.10 | +3.80 | −148.56 / −159.54 / −148.55 | −147.28 / −157.70 / −146.46 | −147.92 / −158.87 / −147.53 |
| `bias` | `7k` | 10000 | −151.14 | −169.48 | −151.08 | −151.02 ± 1.16 | +0.06 | −131.70 / −159.00 / −134.21 | −130.37 / −157.53 / −132.48 | −131.03 / −158.54 / −133.34 |
| `bias` | `200k` | 10000 | −164.61 | −169.48 | −163.38 | −158.95 ± 0.21 | +4.43 | −144.61 / −159.00 / −143.66 | −143.38 / −157.53 / −141.74 | −143.99 / −158.54 / −142.70 |
| `bias` | `600k` | 10000 | −168.16 | −169.48 | −165.76 | −161.69 ± 0.11 | +4.07 | −147.42 / −159.00 / −147.57 | −146.31 / −157.53 / −145.71 | −146.87 / −158.54 / −146.68 |
| `stage` | `7k` | 10000 | −148.94 | −163.99 | −148.81 | −149.05 ± 0.96 | −0.24 | −131.40 / −157.63 / −133.43 | −129.91 / −153.99 / −131.96 | −130.66 / −156.09 / −132.73 |
| `stage` | `20k` | 30000/10000 | −152.92 | −163.99 | −152.59 | −150.37 ± 0.82 | +2.22 | −135.83 / −157.63 / −135.58 | −134.28 / −153.99 / −133.53 | −135.06 / −156.09 / −134.55 |
| `stage` | `200k` | 30000/10000 | −160.75 | −163.99 | −159.06 | −156.68 ± 0.13 | +2.38 | −144.30 / −157.63 / −143.71 | −142.73 / −153.99 / −141.43 | −143.53 / −156.09 / −142.59 |
| `stage` | `600k` | 30000/10000 | −163.03 | −163.99 | −160.47 | −158.57 ± 0.11 | +1.90 | −147.14 / −157.63 / −147.11 | −145.57 / −153.99 / −144.67 | −146.38 / −156.09 / −145.95 |

The band from 60 to 200 kHz is left out of the table: it is the deck's line's (section 52). The harmonic path alone, by harmonic, in the mean of the edges at every band: the pair −165.96 (first) and −174.89 (second), the bias network −172.42 and −172.56, the stage −165.07 and −170.56; in the half-distance the stage −156.35 and −168.47.

1. **In the edges the harmonic path is 5 to 25 dB under the records** in the three highest bands of the table: 5.0 to 8.6 dB under the pair's, 9.3 to 13.9 dB under the stage's and 11.4 to 15.8 dB under the bias network's. Summed with the direct path it moves the pair's edges' prediction by 0.7 to 1.8 dB and the stage's by 0.2 to 0.6 dB, and leaves the records within 0.5 dB of the sum in every edge and band but the stage's falling edge and half-distance from 200 to 600 kHz (+0.99 and +0.71 dB); the direct path alone stood 0.03 to 2.11 dB under them. The edges' white bands remain the direct path's, the harmonic path a correction of at most 1.8 dB.
2. **In the mean of the pair and the stage the harmonic path is the direct path's own size at the white bands**: −165.43 against −163.05 and −164.62 for the pair, −163.99 against −160.75 and −163.03 for the stage. Together they bring the pair's mean to within 0.96 and 0.74 dB of its records and the stage's to within 2.38 and 1.90 dB, where the direct path alone stood 2.94 and 3.36, and 4.07 and 4.46 dB under them. In the lowest band the harmonic path is 12.5 to 15 dB under the direct path and changes nothing there.
3. **The network's sets gain nothing in the mean from either harmonic.** Their harmonic path stands 4.9 to 5.1 dB under their direct path from 200 to 600 kHz and 1.3 to 1.5 dB under it from 600 kHz to 1.8 MHz (−169.48 to −169.79 against −164.61 to −168.33), and their means read 3.57 to 4.43 dB over the two together, where the source-free deck reads −161.7 and −161.5 dBc/Hz from 600 kHz to 1.8 MHz in its two windows (section 34): their means at the white bands are within 3 dB of the deck's own reading and 3.6 to 4.4 dB over both paths' sum. The reference's mean stands 9 to 17 dB over both paths in every band, as it does over the direct path in section 53.
4. **The first harmonic's path in the mean is XOUT's and the second's the mirror's and the tail's**: alone, `mdp2` gives −166.2 dBc/Hz through the first harmonic in the mean and −187.2 through the second, `mdp1` −194.0 and −176.4, `mtail` −183.2 and −183.4, `mlr` −182.0 and −188.9, `mlm` −185.3 and −187.1; in the network `mnbd` −172.9 and −173.0 and the other four −186.6 to −191.1. In the half-distance `mnbd` leads the network (−159.7 and −171.4) and `mdp2` the pair (−161.5 and −180.3).

### What this makes of section 53's items

1. **Item 1 is answered in its size.** The harmonics of the impulse sensitivity are measured at 30 kHz in the ten ports of the pair and the bias network, beside the carrier and its second harmonic. In the mean of the edges, the row's quantity, the harmonic path holds 37 to 45 % of the pair's predicted power at the white bands and 32 to 45 % of the stage's, and together with the direct path predicts the pair to within 1 dB and the stage to within 2.4 dB, where the direct path alone stood 3 to 4.5 dB under. In the edges it holds 18 to 30 % of the pair's direct-path power from 200 to 600 kHz and 38 to 51 % from 600 kHz to 1.8 MHz, and 5 to 14 % of the stage's, where the direct path alone predicts the records to within 2.1 dB. What remains of the stage's mean at the white bands is 1.9 to 2.4 dB over the two paths.
2. **The transfers are read at one offset and applied at every band.** A harmonic's transfer that fell as a carrier's shift (1/Δf) would stand 20 times smaller at 600 kHz than at 30 kHz, and the prediction at the white bands with it. That the two paths meet the pair's records within 1 dB with the 30 kHz reading, and the stage's within 2.4 dB, is consistent with a transfer flat in the offset and does not establish it; the lower sidebands (`n f_0` − Δf) are taken as the upper ones.
3. **Items 2 to 5 of section 53 are unchanged.**

### Where the records came from

| Job | Id | Profile | Instance | Decks | Admitted (UTC) | Wall (s) |
|---|---|---|---|---:|---|---:|
| `white1` (beside the carrier, and the half-current deck) | `klt-sim-25518b566dd0` | `sim` | m6i.4xlarge | 11 | 01:19:41 | 1274 |
| `white2` (beside the second harmonic) | `klt-sim-d9777ae62b7e` | `sim` | m6i.4xlarge | 10 | 01:34:57 | 1274 |

1. **The two pools ran on the `sim` profile with a worker a deck.** The decks were composed at 01:15 UTC and the pools submitted under `--wait-for-capacity 600`. The first was refused `batch_no_capacity` at three asks (448 to 496 vCPU running with 160 in flight and 64 to 320 held by other launches against the 640 vCPU budget) and admitted at 01:19:41 UTC; the second's first submission was refused at six asks and its wait expired at 01:31:34 UTC with nothing submitted, and its second was refused at one ask and admitted at 01:34:57 UTC. The units ran 889 to 1258 s.
2. The records were read from the fleet's export (`read`, `collect`). `verify` requires a passing sealed result for all twenty-one archived units and compares each regenerated row apart from wall time. Nothing ran on this host.

### What remains

This list replaces that of section 53.

1. The harmonic path at other offsets: the lower sidebands (`f_0` − Δf and `2f_0` − Δf) and Δf at 100 kHz, 350 kHz and 1 MHz, to read whether each harmonic's transfer is flat in the offset as the direct path is or falls as a carrier's shift, which decides the 1.9 to 2.4 dB the stage's mean stands over the two paths at the white bands and the 0.7 to 1.0 dB the pair's does. About 20 decks at `T/800`, 1100 s a unit.
2. The network's sets' means at the white bands, 3.6 to 4.4 dB over both paths and within 3 dB of the source-free deck's own reading: a source-free deck at the group decks' window in those bands decides whether the reading is the sources' or the deck's.
3. Section 53's item 2: section 30's `K` against the quadrature axis at 100 kHz, 350 kHz and 1 MHz, three decks an instance for the pair's five.
4. Section 53's items 3 and 4: the scatter of a record's mean (2.9 dB over eight realizations) and the instances' source currents on the switching trajectory.
5. Section 52's items 4 and 5: the PHASE-NOISE row at `T/800` (twelve more records at the row's length, each over the fleet's unit ceiling as one unit); the red departure under 6 kHz; section 41's item 3 as section 46 states it; the amplitude's conversion at the plant's level; corners, supply and load for both rows. Both rows remain `incomplete`.

### Reproduce

Set `KLT_BATCH_PROVISION_SCRIPT` to your fleet's `batch-fleet-provision.sh`. From the root of a fresh checkout, the two recorded jobs are attached and every unit is read again and held to the committed tables; nothing is launched on the fleet.

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/white_path.py" compose   # each request dry-runs valid
python3 "$record/white_path.py" read white1 klt-sim-25518b566dd0 --workers 2 > /tmp/white1.jsonl
python3 "$record/white_path.py" read white2 klt-sim-d9777ae62b7e --workers 2 > /tmp/white2.jsonl
python3 "$record/white_path.py" collect
python3 "$record/white_path.py" verify
python3 "$record/white_path.py" levels
python3 "$record/white_path.py" summary
cd sim/tests
python3 -m unittest test_noise.WhitePath
```

To run the pools again instead, from another fresh checkout (a directory takes one run), submit and attach the ids the submissions return:

```bash
set -euo pipefail
export PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
record=sim/noise-qualification
python3 "$record/white_path.py" compose
for job in white1 white2; do
    id=$(klt sim "$record/_build/fleet/white/$job/decks/batch.json" --backend batch --submit-only --wait-for-capacity 600 --format json |
         python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])')
    echo "$job $id"
    echo "$id" > "$record/_build/fleet/white/$job/job-id"
done
# once the two jobs report done (klt sim --job-status):
for job in white1 white2; do
    python3 "$record/white_path.py" read "$job" "$(cat "$record/_build/fleet/white/$job/job-id")" --workers 2 > "/tmp/$job.jsonl"
done
python3 "$record/white_path.py" collect
python3 "$record/white_path.py" verify
```
