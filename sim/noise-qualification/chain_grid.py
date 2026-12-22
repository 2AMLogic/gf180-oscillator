#!/usr/bin/env python3
"""Compose the chain-grid decks of README sections 19 and 20 for the batch fleet.

The decks are built from the committed source table (``switching-sources.json``)
and the committed drive (``chain-drive.json``), checked against the recorded
SHA-256 prefixes, packed under the ``simlong`` job ceiling and written as
``request-<n>.json`` under ``_build/fleet/batch-grid/decks`` (the six cells of
section 19), ``_build/fleet/batch-grid-t800/decks`` (the two ``T/800`` cells
section 20 added), ``_build/fleet/batch-grid-hold/decks`` (its four cells
at one hold interval) and ``_build/fleet/batch-grid-quiet/decks`` (the same
steps at that hold in the cheaper form of the sources, section 21). Each
member is then dry-run and must come back ``valid``, or the script exits
non-zero; nothing is submitted. Run from anywhere with ``klt`` on ``PATH``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/chain_grid.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from harness import dut, noise  # noqa: E402

CYCLES = 5000
HOLD_S = {100: 2.5e-9, 200: 1.25e-9, 400: 0.625e-9, 800: 0.3125e-9}
# The decks of one member run side by side on its fleet instance: each is an
# isolated single-threaded ngspice, so the pool changes the wall time of the
# job and nothing in a deck. The whole-job ceiling is still assessed at the
# serial bound. Five is the pool the grid of README section 20 ran at.
WORKERS = 5
# (steps per cycle, export samples per cycle, timeout in s, deck SHA-256 prefix)
GRID = (
    (100, 100, 800.0, "0e8428d8a2b2ff26"),
    (200, 100, 1200.0, "05d16fe054400fcf"),
    (200, 200, 1500.0, "315a447bcd021c7e"),
    (400, 100, 1500.0, "30ccece29e7755e5"),
    (400, 200, 1500.0, "c0448c02ad82ac97"),
    (400, 400, 1500.0, "19b29e5c9db34e88"),
)
# The next halving of the step, at the two export spacings the T/400 cells
# agree at (README section 20). Their own request, so the six cells above keep
# the members section 19 recorded.
FINE = (
    (800, 200, 3400.0, "4579461bd253d8c5"),
    (800, 400, 3400.0, "cb5a82dc3833a489"),
)
# One hold interval at every step: the sources are then one sequence at one
# bandwidth in every cell, and only the solver's step and the export differ.
# A cell of GRID or FINE halves the hold with the step, which doubles the
# noise bandwidth and draws another realization.
SAME_HOLD_S = 2.5e-9
SAME = (
    (200, 100, 1200.0, "c69cf21a223dde92"),
    (200, 200, 1500.0, "30f47f8883cb8207"),
    (400, 200, 1500.0, "e60b12b1f28ee734"),
    (800, 200, 2400.0, "eeb00eef6c42694f"),
)
# The same one-hold series in the cheaper form of the sources (README section
# 21): the native summer, one pole per octave and sections at 1 nV
# (``noise.FLICKER_LEVEL_QUIET``), the form of the candidate's decks. At that
# level no section capacitor is above the engine's error floors, so nothing
# refines the step at a sample change and the step is the deck's own.
QUIET = dict(summer="native", poles_per_octave=noise.FLICKER_POLES_CHEAP, level=noise.FLICKER_LEVEL_QUIET)
QUIET_CELLS = (
    (100, 100, 800.0, "40440f7e22f65464"),
    (200, 200, 1500.0, "35888a80dfe1a6b3"),
    (400, 200, 1500.0, "4e951a64e5b86484"),
    (800, 200, 2400.0, "3ee1e618c1037fd7"),
)
# (directory, cells, the hold of every cell or None for HOLD_S, name suffix,
#  the form of the 1/f networks: None for the recorded behavioural decks)
GRIDS = (("batch-grid", GRID, None, "", None), ("batch-grid-t800", FINE, None, "", None),
         ("batch-grid-hold", SAME, SAME_HOLD_S, "_h2500ps", None),
         ("batch-grid-quiet", QUIET_CELLS, SAME_HOLD_S, "_q", QUIET))


def decks(grid: tuple = GRID, hold: float | None = None, suffix: str = "", form: dict | None = None) -> dict[str, tuple[str, float]]:
    lines, fx = dut.load_dut(), dut.FIXTURES["N"]
    table = json.loads((HERE / "switching-sources.json").read_text())
    drive = json.loads((HERE / "chain-drive.json").read_text())
    # The chain has no resistor instance, so their values do not enter a deck.
    resistances = {r["name"]: 1.0 for r in noise.dut_resistors(lines)}
    injection = noise.dut_injection(table["devices"], lines, resistances, dut.NOMINAL.temp_c, HOLD_S[100])
    records = [s for s in injection.sources if s.get("device") in noise.BUFFER_DEVICES]
    built = {}
    for steps, export, timeout_s, recorded in grid:
        name = f"chain_t{steps}_x{export}{suffix}"
        deck = noise.buffer_deck(dut.NOMINAL, fx, lines, drive["t"], drive["xout"], records, steps,
                                 HOLD_S[steps] if hold is None else hold, CYCLES, export_per_cycle=export, **(form or {}))
        digest = noise.hashlib.sha256(deck.encode()).hexdigest()[:16]
        if recorded and digest != recorded:
            raise SystemExit(f"{name}: deck SHA-256 {digest} differs from the recorded {recorded}")
        built[name] = (deck, timeout_s)
    return built


def main() -> int:
    for directory, grid, hold, suffix, form in GRIDS:
        out = HERE / "_build" / "fleet" / directory
        units = noise.compose(out / "decks", decks(grid, hold, suffix, form))
        for k, request in enumerate(noise.klt_requests(units, max_workers=WORKERS)):
            path = out / "decks" / f"request-{k}.json"
            path.write_text(json.dumps(request, indent=1) + "\n")
            plan = noise.klt_sim(path, out / f"out-{k}", "--backend", "batch", "--dry-run")
            print(path.relative_to(HERE), plan.get("status"), [u["id"] for u in plan.get("units", [])])
            if not plan.get("dry_run") or plan.get("status") != "valid":
                raise SystemExit(f"{path.name}: the dry run is not valid: {plan}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
