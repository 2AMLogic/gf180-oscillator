#!/usr/bin/env python3
"""The one shared klt capability pin check for layout/toolchain.json.

Every layout/ runner imports this module (or runs it) before doing anything
with klayout-tools, so they cannot drift apart on what "the pinned klt" means.
The pin is a CAPABILITY list, not a version number (see the ``_comment`` in
``layout/toolchain.json``): ``klt --version`` reports klayout-tools' own
static version, which can lag behind what commands an install actually has.

What is checked, and why each item:

* ``klt_install`` is a VCS URL pinned with ``@<40-hex commit>``. A branch or
  tag reference floats, so a later install would silently be a different tool.
* ``klt_last_verified_commit`` equals the commit in ``klt_install``: the
  commit recorded as verified is the one the install URL resolves to.
* ``klt_required_commands`` is a non-empty list of distinct command names, and
  the installed ``klt`` exposes every one of them.
* The installed build reports the pinned ``git_commit`` and is not a dirty
  checkout: the install and the recorded commit agree.

The installed identity is ``klt version --format json`` (``git_commit``,
``dirty``, ``commands``). A missing command or a different commit fails with
the install command that fixes it.

Usage:

    python3 layout/toolchain_pin.py check [--pin FILE] [--klt PATH]
    python3 layout/toolchain_pin.py install-spec [--pin FILE]

``check`` verifies the installed ``klt``; ``install-spec`` prints the
validated ``klt_install`` URL, so CI installs the pin from one source of
truth. Exit 0 clean, 1 on any violation, 2 on usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PIN_KEYS = (
    "klt_install",
    "klt_required_commands",
    "klt_last_verified_commit",
    "klayout_package_min",
)
_SHA1 = re.compile(r"^[0-9a-f]{40}$")
_INSTALL = re.compile(
    r"^git\+https?://[A-Za-z0-9_.-]+/(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+@([0-9a-f]{40})$"
)
_SPECIFIER = re.compile(r"^[A-Za-z0-9_.-]+\s*(==|>=|<=|~=|!=|>|<)\s*[0-9][0-9A-Za-z.*]*$")
DEFAULT_PIN = Path(__file__).resolve().parent / "toolchain.json"


class PinError(ValueError):
    """The pin file exists but cannot be used."""


def _no_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise PinError(f"duplicate key {key!r}")
        seen[key] = value
    return seen


def load_pin(path: Path | str = DEFAULT_PIN) -> dict:
    """Read and validate the pin file; every problem names the file and field."""
    path = Path(path)
    try:
        pin = json.loads(path.read_text(), object_pairs_hook=_no_duplicate_keys)
    except ValueError as exc:
        raise PinError(f"{path} is not valid JSON: {exc}") from exc
    except OSError as exc:
        raise PinError(f"{path} cannot be read: {exc}") from exc
    if type(pin) is not dict:
        raise PinError(f"{path} must contain a JSON object")
    missing = [key for key in PIN_KEYS if key not in pin]
    if missing:
        raise PinError(f"{path}: missing pin field(s) {', '.join(missing)}")
    install = pin["klt_install"]
    if not isinstance(install, str) or not _INSTALL.match(install):
        raise PinError(
            f"{path}: field 'klt_install' must be a git+http VCS URL pinned with "
            f"'@<40-hex commit>' (never a branch or tag), got {install!r}"
        )
    verified = pin["klt_last_verified_commit"]
    if not isinstance(verified, str) or not _SHA1.match(verified):
        raise PinError(
            f"{path}: field 'klt_last_verified_commit' must be a full 40-hex commit, got {verified!r}"
        )
    if verified != _INSTALL.match(install).group(1):
        raise PinError(
            f"{path}: 'klt_install' resolves to {_INSTALL.match(install).group(1)} but "
            f"'klt_last_verified_commit' records {verified}: update both together"
        )
    commands = pin["klt_required_commands"]
    if (
        not isinstance(commands, list)
        or not commands
        or any(not isinstance(c, str) or not c.strip() for c in commands)
    ):
        raise PinError(
            f"{path}: field 'klt_required_commands' must be a non-empty list of command names, "
            f"got {commands!r}"
        )
    if len(set(commands)) != len(commands):
        raise PinError(f"{path}: field 'klt_required_commands' repeats a command: {commands!r}")
    floor = pin["klayout_package_min"]
    if not isinstance(floor, str) or not _SPECIFIER.match(floor):
        raise PinError(
            f"{path}: field 'klayout_package_min' must be a requirement such as "
            f"'klayout>=0.30', got {floor!r}"
        )
    return pin


def installed_identity(klt: str = "klt") -> dict:
    """``klt version --format json`` as a dict; ``OSError``/``ValueError`` if
    the tool is missing or does not speak that format."""
    proc = subprocess.run(
        [klt, "version", "--format", "json"], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise OSError(
            f"'{klt} version --format json' exited {proc.returncode}: "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    identity = json.loads(proc.stdout)
    if type(identity) is not dict or type(identity.get("commands")) is not list:
        raise ValueError(f"'{klt} version --format json' did not report a command list")
    return identity


def check(pin: dict, identity: dict) -> list[str]:
    """Violations of ``pin`` by the installed ``identity``; empty is clean."""
    errors = []
    commit = identity.get("git_commit")
    if commit != pin["klt_last_verified_commit"]:
        errors.append(
            f"installed klt reports git_commit {commit!r}, pin requires "
            f"{pin['klt_last_verified_commit']}"
        )
    if identity.get("dirty"):
        errors.append("installed klt is a dirty checkout, not the pinned build")
    names = {c.get("name") if isinstance(c, dict) else None for c in identity["commands"]}
    for command in pin["klt_required_commands"]:
        if command not in names:
            errors.append(f"installed klt does not expose the pinned command '{command}'")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the installed klt against layout/toolchain.json."
    )
    parser.add_argument("command", nargs="?", default="check", choices=["check", "install-spec"])
    parser.add_argument(
        "--pin", default=str(DEFAULT_PIN), help="pin file (default: layout/toolchain.json)"
    )
    parser.add_argument(
        "--klt", default="klt", help="klt executable to check (default: klt on PATH)"
    )
    args = parser.parse_args(argv)
    try:
        pin = load_pin(args.pin)
        try:
            identity = installed_identity(args.klt)
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            print(f'install the pinned build: pip install "{pin["klt_install"]}"', file=sys.stderr)
            return 1
    except PinError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.command == "install-spec":
        print(pin["klt_install"])
        return 0
    errors = check(pin, identity)
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        print(f'install the pinned build: pip install "{pin["klt_install"]}"', file=sys.stderr)
        return 1
    commands = ", ".join(pin["klt_required_commands"])
    print(f"klt {identity.get('version', '?')} at {identity['git_commit']}: exposes {commands}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
