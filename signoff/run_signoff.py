#!/usr/bin/env python3
"""Grade ``signoff/block-manifest.json`` with the pinned ``klt signoff``.

    python3 signoff/run_signoff.py          # regenerate the committed record
    python3 signoff/run_signoff.py --check  # fail if the record has drifted

The grader is the build ``layout/toolchain.json`` pins; no PDK is needed.
The record is ``tier-report.json`` plus ``evidence.sha256``. The manifest's
``content_hash`` binds each cited report's *input* (the GDS); ``klt signoff
--check`` can still read ``match`` after the report file itself is edited, so
``evidence.sha256`` binds the report bytes and both modes are held to it.

Exit status: 0 clean, 1 on a violation or a drifted record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "signoff/block-manifest.json"
REPORT = "signoff/tier-report.json"
HASHES = "signoff/evidence.sha256"

sys.path.insert(0, str(ROOT / "layout"))
import toolchain_pin  # noqa: E402


class SignoffError(Exception):
    pass


def cited_evidence() -> dict[str, str]:
    """Item key to cited report path, for every entry of the manifest.

    Only the single-file, input-pinned form is accepted: a command-backed or
    list entry would cite bytes that ``evidence.sha256`` does not bind.
    """
    manifest = json.loads((ROOT / MANIFEST).read_text())
    cited = {}
    for key, entry in manifest["evidence"].items():
        if not (
            isinstance(entry, dict)
            and isinstance(entry.get("file"), str)
            and str(entry.get("content_hash", "")).startswith("sha256:")
        ):
            raise SignoffError(f"{MANIFEST}: evidence {key!r} needs 'file' and 'content_hash'")
        cited[key] = entry["file"]
    return cited


def hash_lines(cited: dict[str, str]) -> str:
    """``sha256sum`` format, one line per cited report."""
    return "".join(
        f"{hashlib.sha256((ROOT / path).read_bytes()).hexdigest()}  {path}\n"
        for path in sorted(set(cited.values()))
    )


def require_met(report: dict, cited: dict[str, str]) -> None:
    """Every cited report must be credited, with its input re-hashed."""
    for key in cited:
        item = int(key.split(".")[0])
        rows = [row for row in report["items"] if row["tier"] == "T1" and row["id"] == item]
        for row in rows:
            if row["status"] != "met" or row["citation"].get("input_verified") is not True:
                raise SignoffError(
                    f"item {key}: cited evidence grades {row['status']!r} "
                    f"(reason {row['reason']!r}) or its input was not verified"
                )
        if not rows:
            raise SignoffError(f"item {key}: no such T1 row in the report")


def signoff(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["klt", "signoff", "--manifest", MANIFEST, "--format", "json", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def require_pinned_klt() -> None:
    pin = toolchain_pin.load_pin(ROOT / "layout" / "toolchain.json")
    errors = toolchain_pin.check(pin, toolchain_pin.installed_identity())
    if errors:
        raise SignoffError("; ".join(errors) + f' -- pip install "{pin["klt_install"]}"')


def regenerate() -> None:
    cited = cited_evidence()
    proc = signoff()
    # 3 is a rendered verdict below T1, not a failure.
    if proc.returncode not in (0, 3):
        raise SignoffError(f"klt signoff exited {proc.returncode}: {proc.stderr.strip()}")
    report = json.loads(proc.stdout)
    require_met(report, cited)
    (ROOT / REPORT).write_text(proc.stdout)
    (ROOT / HASHES).write_text(hash_lines(cited))
    print(f"wrote {REPORT} and {HASHES}: {report['t1_met_count']}/{report['t1_item_count']} T1 items met")


def check() -> None:
    cited = cited_evidence()
    if (ROOT / HASHES).read_text() != hash_lines(cited):
        raise SignoffError(f"cited report bytes or the cited set differ from {HASHES}")
    require_met(json.loads((ROOT / REPORT).read_text()), cited)
    proc = signoff("--check", REPORT)
    if proc.returncode != 0:
        raise SignoffError(
            f"{REPORT} does not reproduce (klt exit {proc.returncode}):\n"
            f"{_drift(proc.stdout) or proc.stderr.strip()}"
        )
    print(f"{REPORT} matches the manifest, the evidence and {HASHES}")


def _drift(stdout: str) -> str:
    """The moved fields of a ``klt signoff --check`` result, one per line."""
    try:
        drift = json.loads(stdout)["drift"]
    except (ValueError, KeyError):
        return stdout.strip()
    return "\n".join(
        f"  {d['field']}: {json.dumps(d.get('committed'))[:200]} -> {json.dumps(d.get('fresh'))[:200]}"
        for d in drift
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade the block against the T1 checklist.")
    parser.add_argument("--check", action="store_true", help="verify the committed record")
    args = parser.parse_args(argv)
    try:
        require_pinned_klt()
        check() if args.check else regenerate()
    except (SignoffError, toolchain_pin.PinError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
