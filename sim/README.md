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
python3 -m harness.dut compose --fixtures N,H            # decks + klt sim request under dut-feasibility/_build/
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
per-cycle table of the 512-cycle steady-state window and the decimated
per-cycle envelope of the enabled phase (the raw waveforms are not committed;
the decks are deterministic and rerun them). Every measured value is reported
against the proposed limit of `spec/target-spec.md` (draft `e51a57f`) with a
`pass`, `fail` or `incomplete` verdict; a `fail` or `incomplete` is a measured
miss or an undecided row, never a relaxed limit.

The grid is never run as a local loop: single units may run locally
(`--backend local`, `PDK_ROOT` at the gf180mcu install) for a probe.

## Tests

```
python3 -m unittest discover -s sim/tests -t sim/tests
```

Hermetic (stdlib Python only): `test_bvd.py`, `test_measure.py`, `test_repo_checks.py`, `test_dut.py`. The simulator benches in `test_benches.py` run when `ngspice` is on PATH and skip otherwise; `OSC_REQUIRE_NGSPICE=1` makes that skip a failure, which is how CI runs them. Only `test_dut.py`'s `DutPdkBench` needs the GF180 PDK (one AC deck of the candidate; it skips without an install at `PDK_ROOT` or `~/.ciel`).
