#!/usr/bin/env python3
"""Compose the six chain-grid decks of README section 19 for the batch fleet.

The decks are built from the committed source table (``switching-sources.json``)
and the committed drive (``chain-drive.json``), checked against the recorded
SHA-256 prefixes, packed under the ``simlong`` job ceiling and written as
``request-<n>.json`` under ``_build/fleet/batch-grid/decks``. Each member is then
dry-run; nothing is submitted. Run from anywhere with ``klt`` on ``PATH``:

    PDK_ROOT=$HOME/.ciel python3 sim/noise-qualification/chain_grid.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from harness import dut, noise  # noqa: E402

CYCLES = 5000
HOLD_S = {100: 2.5e-9, 200: 1.25e-9, 400: 0.625e-9}
# (steps per cycle, export samples per cycle, timeout in s, deck SHA-256 prefix)
GRID = (
    (100, 100, 400.0, "0e8428d8a2b2ff26"),
    (200, 100, 800.0, "05d16fe054400fcf"),
    (200, 200, 1500.0, "315a447bcd021c7e"),
    (400, 100, 1500.0, "30ccece29e7755e5"),
    (400, 200, 1500.0, "c0448c02ad82ac97"),
    (400, 400, 1500.0, "19b29e5c9db34e88"),
)


def decks() -> dict[str, tuple[str, float]]:
    lines, fx = dut.load_dut(), dut.FIXTURES["N"]
    table = json.loads((HERE / "switching-sources.json").read_text())
    drive = json.loads((HERE / "chain-drive.json").read_text())
    # The chain has no resistor instance, so their values do not enter a deck.
    resistances = {r["name"]: 1.0 for r in noise.dut_resistors(lines)}
    injection = noise.dut_injection(table["devices"], lines, resistances, dut.NOMINAL.temp_c, HOLD_S[100])
    records = [s for s in injection.sources if s.get("device") in noise.BUFFER_DEVICES]
    built = {}
    for steps, export, timeout_s, recorded in GRID:
        name = f"chain_t{steps}_x{export}"
        deck = noise.buffer_deck(dut.NOMINAL, fx, lines, drive["t"], drive["xout"], records, steps, HOLD_S[steps],
                                 CYCLES, export_per_cycle=export)
        digest = noise.hashlib.sha256(deck.encode()).hexdigest()[:16]
        if digest != recorded:
            raise SystemExit(f"{name}: deck SHA-256 {digest} differs from the recorded {recorded}")
        built[name] = (deck, timeout_s)
    return built


def main() -> int:
    out = HERE / "_build" / "fleet" / "batch-grid"
    units = noise.compose(out / "decks", decks())
    for k, request in enumerate(noise.klt_requests(units)):
        path = out / "decks" / f"request-{k}.json"
        path.write_text(json.dumps(request, indent=1) + "\n")
        done = subprocess.run(["klt", "sim", str(path), "--backend", "batch", "--dry-run", "-o", str(out / f"out-{k}"),
                               "--format", "json"], capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise SystemExit(f"klt sim exited {done.returncode}: {done.stderr[-2000:]}{done.stdout[-2000:]}")
        report = json.loads(done.stdout)
        print(path.relative_to(HERE), report["status"], [u["id"] for u in report["units"]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
