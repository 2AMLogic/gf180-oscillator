# sim

Testbenches and PVT corner results (ngspice). harness/ carries the generic sim-harness-core scaffold (see harness/README.md); testbenches and results are empty until there is something to simulate.

## BVD / Pierce measurement harness

`harness/bvd.py`, `harness/measure.py` and `harness/spice.py` are this block's layer over the generic core: a Butterworth-Van Dyke crystal fixture, the analytical Pierce references (the Vittoz closed forms and the exact natural frequencies of the linearised loop), the waveform and sweep extractors (`-R_neg`, `C_eff`, the loaded resonance, the startup growth rate, clock frequency and duty cycle, `I_m,rms` and `P_xtal`) and the PDK-free behavioural decks. Every convention they rely on — the XIN–XOUT test plane, the sign of the active-port resistance, the loaded and unloaded resonance definitions, the reactance-to-`C_eff` mapping and the growth-rate formula with its validity domain — is stated in the `bvd.py` module docstring.

## Tests

```
python3 -m unittest discover -s sim/tests -t sim/tests
```

Hermetic (stdlib Python only): `test_bvd.py`, `test_measure.py`, `test_repo_checks.py`. The simulator benches in `test_benches.py` run when `ngspice` is on PATH and skip otherwise; `OSC_REQUIRE_NGSPICE=1` makes that skip a failure, which is how CI runs them. No test needs the GF180 PDK.
