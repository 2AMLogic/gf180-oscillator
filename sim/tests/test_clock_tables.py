"""The committed clock tables read back to the clock-start result of their unit.

Each transient unit's JSON carries ``clock_start``; its clock table is the
evidence. A record written before the table was thinned (#74) keeps every
complete clock cycle in ``<unit>.enabled_clock_cycles.txt.gz``. Each of those
is read in full, and its retained rows alone, the selection a new record
applies, have to read back to the same result. A record since keeps the
retained rows only, in ``<unit>.enabled_clock_cycles_retained.txt.gz``; as
records accumulate, at most ``RETAINED_SAMPLE`` of them are read, evenly
spaced. The full tables are about 270 MB of text, so this takes about half a
minute.
"""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

import _fixture as fx  # noqa: F401  (puts sim/ on sys.path)
from harness import dut

BUNDLES = fx.SIM_DIR / "dut-feasibility" / "corners"
FULL_TABLE = "enabled_clock_cycles.txt.gz"
RETAINED_SAMPLE = 200


def clock_tables(basename: str) -> list[Path]:
    return sorted(BUNDLES.glob(f"*/*.{basename}"))


def recorded_start(table: Path, basename: str) -> tuple[dict, float]:
    """The unit's recorded ``clock_start`` and the VDD its levels were judged at."""
    unit = json.loads(table.with_name(f"{table.name[: -(len(basename) + 1)]}.json").read_text())
    return {key: unit["clock_start"][key] for key in dut.CLOCK_RESULT_KEYS}, unit["observed_condition"]["vdd_v"]


class CommittedClockTables(unittest.TestCase):
    def test_full_tables_read_back_whole_and_thinned(self):
        tables = clock_tables(FULL_TABLE)
        self.assertTrue(tables, "no record keeps a full clock table")
        failures, all_rows, kept_rows = [], 0, 0
        for table in tables:
            recorded, vdd = recorded_start(table, FULL_TABLE)
            rows = dut.read_clock_table(table, vdd)
            keep = dut.retained_clock_rows(rows)
            all_rows, kept_rows = all_rows + len(rows), kept_rows + len(keep)
            if dut.clock_start_from_rows(rows) != recorded:
                failures.append(f"{table.name}: the full table does not read back to its unit")
            if dut.clock_start_from_rows([rows[k] for k in keep]) != recorded:
                failures.append(f"{table.name}: the retained rows do not read back to its unit")
        self.assertEqual(failures, [])
        self.assertLess(kept_rows / all_rows, 0.10)

    def test_retained_tables_read_back(self):
        tables = clock_tables(dut.CLOCK_TABLE)
        if not tables:
            self.skipTest("no record has been written with a retained clock table yet")
        step = math.ceil(len(tables) / RETAINED_SAMPLE)
        failures = []
        for table in tables[::step]:
            recorded, vdd = recorded_start(table, dut.CLOCK_TABLE)
            if dut.clock_start_from_rows(dut.read_clock_table(table, vdd)) != recorded:
                failures.append(f"{table.name}: the retained rows do not read back to its unit")
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
