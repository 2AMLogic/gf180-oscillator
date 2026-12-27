#!/usr/bin/env python3
"""Compose the seeded halved-step decks of README section 23 for the batch fleet.

Every deck is the candidate at nominal N with the measurement filter out of the
deck (``jitter_filter="digital"``), EN held for two milliseconds and the last
10,050 CLK_OUT periods exported at the step's own grid, started by the seed
that puts the ring on its settled amplitude (``noise.settled_seed``) instead
of the harness seed it grows from for five milliseconds: the seed is the
inductor's ``ic`` and the transient runs with ``uic``. ``seed_t<n>_det`` has
no source, ``seed_t<n>_mot`` the crystal's, ``seed_t<n>_all`` every source in
the cheaper form of the networks; ``T/200`` halves the step and the hold of
``T/100`` and doubles the export. The decks are checked against the recorded
SHA-256 prefixes and packed under the ``simlong`` job ceiling as the twins'
one request and one request per every-source deck, written as ``batch.json``
under ``_build/fleet/seeded/<job>/decks``. Each request is dry-run and must
come back ``valid``, or the script exits non-zero; nothing is submitted. Run
from anywhere with ``klt`` on ``PATH``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/seeded_pair.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from harness import dut, noise  # noqa: E402

T_EN_S = 2.0e-3
WINDOW_S = 2.5e-4
# The hold of the held sources at each step: six maximum steps, as in the
# natural-start decks of README sections 20 and 21.
HOLD_S = {100: 2.5e-9, 200: 1.25e-9}
QUIET = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
# The two resistors' operating points of README section 18.
RESISTANCES = {"xrbias": 87768.778854, "xrf": 1030678.919}
# (unit id, steps per cycle, sources, timeout in s, deck SHA-256 prefix)
DECKS = (
    ("seed_t100_det", 100, None, 1500.0, "169a4bad93fdb1aa"),
    ("seed_t200_det", 200, None, 2000.0, "c2f81f308dafe512"),
    ("seed_t100_mot", 100, "crystal", 1500.0, "4b61d7052ae9426b"),
    ("seed_t200_mot", 200, "crystal", 2000.0, "17a01243cea27474"),
    ("seed_t100_all", 100, "all", 6900.0, "b3f2b4856d5b6758"),
    ("seed_t200_all", 200, "all", 6900.0, "331a38171d3cf60b"),
)
# (directory, unit ids, workers)
JOBS = (("twins", ("seed_t100_det", "seed_t200_det", "seed_t100_mot", "seed_t200_mot"), 4),
        ("all-t100", ("seed_t100_all",), 1),
        ("all-t200", ("seed_t200_all",), 1))


def device_injection(lines: list[str], hold: float, shift: int = 0, dense: bool = False,
                     psd_scale: float = 1.0, only: tuple[str, ...] | None = None) -> noise.Injection:
    """MOS and resistor sources for the seeded nominal deck, at realization
    ``shift``, on the ``dense`` streams or the recorded ones, and at ``psd_scale``
    of every source's PSD. ``only`` keeps the sources of the instances and
    resistors it names and none of the others', each where the full set has it.
    The fixture adds Rm."""
    table = json.loads((HERE / "switching-sources.json").read_text())
    return noise.dut_injection(table["devices"], lines, RESISTANCES, dut.NOMINAL.temp_c, hold, shift=shift, dense=dense,
                               psd_scale=psd_scale, only=only, **QUIET)


def deck(steps: int, sources: str | None, **overrides) -> str:
    """The seeded deck at ``steps`` per cycle with ``sources`` (None for the
    deterministic deck, ``"crystal"`` for the crystal's source alone,
    ``"all"`` for every source). ``overrides`` replace the settings of the
    section 23 decks below and pass any other ``dut_settling_deck`` option:
    ``settled_records.py`` composes the decks of section 26 with them, and
    ``psd_scale`` scales every source the deck carries (the amplitude control
    of section 32). ``only`` keeps the injected sources of the instances and
    resistors it names (``sources="all"``), and ``crystal=False`` leaves the
    crystal noiseless under them: the deck of one group of the sources."""
    if sources not in (None, "crystal", "all"):
        raise ValueError(f"unknown source set {sources!r}")
    fx, lines = dut.FIXTURES["N"], dut.load_dut()
    hold = overrides.pop("hold", None) or HOLD_S[steps]
    t_en, tail, window = (overrides.pop(key, default) for key, default in
                          (("t_en", T_EN_S), ("tail", 0.12e-3), ("window", WINDOW_S)))
    shift, dense = overrides.pop("shift", 0), overrides.pop("dense", False)
    only, crystal = overrides.pop("only", None), overrides.pop("crystal", True)
    options = dict(tmax_per_cycle=steps, jit_cycles=noise.JIT_CYCLES, jitter_filter="digital",
                   jit_per_cycle=steps, seed_a=noise.settled_seed()) | overrides
    if sources is not None:
        options["shift"] = shift
    if not crystal and (sources == "crystal" or {"nt", "source", "stream"} & overrides.keys()):
        raise ValueError("crystal=False leaves the crystal noiseless: it takes no crystal source setting")
    if sources is not None and crystal:
        options.update(nt=hold, source="held", stream=noise.DENSE_STREAMS if dense else 0)
    if sources == "all":
        options["injection"] = device_injection(lines, hold, shift, dense, options.get("psd_scale", 1.0), only)
    elif only is not None:
        raise ValueError("a subset of the sources needs every source's deck")
    return noise.dut_settling_deck(dut.NOMINAL, fx, lines, t_en, t_en + tail,
                                   noise.settling_windows(t_en, window, fx), **options)


def decks() -> dict[str, tuple[str, float]]:
    """Every deck of ``DECKS`` by unit id: ``(deck, timeout)``, refused when a
    deck's SHA-256 prefix is recorded and differs."""
    built = {}
    for unit_id, steps, sources, timeout_s, recorded in DECKS:
        text = deck(steps, sources)
        digest = noise.hashlib.sha256(text.encode()).hexdigest()
        if recorded and digest[:16] != recorded:
            raise SystemExit(f"{unit_id}: deck SHA-256 {digest[:16]} differs from the recorded {recorded}")
        built[unit_id] = (text, timeout_s)
    return built


def main() -> int:
    built = decks()
    for directory, members, workers in JOBS:
        out = HERE / "_build" / "fleet" / "seeded" / directory
        units = noise.compose(out / "decks", {name: built[name] for name in members})
        (request,) = noise.klt_requests(units, max_workers=workers)
        path = out / "decks" / "batch.json"
        path.write_text(json.dumps(request, indent=1) + "\n")
        plan = noise.klt_sim(path, out / "dry", "--backend", "batch", "--dry-run")
        print(path.relative_to(HERE), plan.get("status"), [u["id"] for u in plan.get("units", [])])
        if not plan.get("dry_run") or plan.get("status") != "valid":
            raise SystemExit(f"{path.name}: the dry run is not valid: {plan}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
