#!/usr/bin/env python3
"""
reuse-check.py — enforce REUSE.md (the block-is-designed-once rule, REUSE.md, 2am#899).

  ./scripts/reuse-check.py <repo-dir> [--siblings-root DIR]
      Validate ONE consumer's reuse.lock.json. Needs no network and nothing
      from this repo, so a block repo can run a copy of it in CI.

  ./scripts/reuse-check.py --fleet [--manifest fleet.json] [--root DIR]
                           [--require-pins]
      Validate every `consumes` / `ported_from` edge in the fleet manifest and
      report each `consumes` edge as PINNED or UNPINNED. This mode — and only
      this mode — needs this repo's own scripts/lib: fleet_store.py, which
      reads and validates fleet.json (fleet-gitops' compiled fleet model,
      schema/fleet.schema.json version 1; json.load, never PyYAML — 2am#3247),
      and repos-yml.sh, whose `repos_yml_exclusions` decides which records are
      off-limits. Without --manifest, fleet.json is read from the fleet state
      store (2AMLogic/fleet-gitops), strictly: a failed fetch, or a file that is
      not a fleet.json this reader understands (a legacy repos.yml included),
      exits 1, never a check against a stale, partial or legacy manifest.

Exit 0 clean, 1 on any violation, 2 on usage error.

WHY A STAMP IS CHECKED THREE WAYS. A `vendored` entry's sha256 must equal the
local file (nobody edited the copy), and, when the sibling checkout is on disk,
the upstream file AT THE PINNED COMMIT (the stamp was not invented). Whether
upstream has MOVED since is a third, separate question and only ever a report:
a pin going stale is information the consumer acts on, not a defect in it.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

LOCK = "reuse.lock.json"
SHA1 = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
STATUSES = ("evaluate", "adopting", "kept")

# --fleet mode only. Per-repo mode is deliberately standalone (see the module
# docstring: "nothing from this repo, so a block repo can run a copy of it in
# CI"), so this path is never taken by a lone copy of this file.
REPOS_YML_LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", "repos-yml.sh")

# One bash pass over the SHARED enumerator (2am#1176). This script used to read
# `firewall`/`privileged` straight off its own yaml.safe_load, which is the
# hand-rolled predicate CLAUDE.md's "scripting bound" section names as the
# hazard: correct today only by coincidence, with nothing tying it to
# scripts/lib/repos-yml.sh when the manifest's markers next change. Same
# subprocess shape scripts/pulse-backfill.py's default_repos() already uses for
# fleet_repo_records/manifest_nwo — a Python caller cannot `source` a bash lib,
# so shelling out to it is how the predicate stays in exactly one place.
_EXCLUSIONS_SCRIPT = r"""
set -uo pipefail
manifest="$1"; lib="$2"
# shellcheck source=/dev/null
. "$lib"
repos_yml_exclusions "$manifest"
"""


class ManifestLibError(RuntimeError):
    """The shared enumerator could not be consulted — see exclusions()."""


def exclusions(manifest, lib=None):
    """{repo name: [reason, ...]} for every off-limits record in `manifest`,
    as reported by scripts/lib/repos-yml.sh's `repos_yml_exclusions`. Reasons
    are `firewall` and/or `privileged` (the flag retired into `firewall` on
    2026-09-25, ACCESS.md).

    RAISES rather than returning {} on any failure — a missing lib, a bash
    that will not run, a nonzero return from the enumerator's own hard-fail.
    An empty result reads as "no repo is off-limits", which is precisely the
    false negative the firewall exists to prevent, so degrading into one
    quietly is not an option: the caller must stop instead.
    """
    lib = lib or REPOS_YML_LIB
    if not os.path.isfile(lib):
        raise ManifestLibError(f"{lib} not found — refusing to check edges without the shared enumerator")
    try:
        out = subprocess.run(["bash", "-c", _EXCLUSIONS_SCRIPT, "_", manifest, lib],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ManifestLibError(f"could not run {lib} against {manifest}: {exc}") from exc
    if out.returncode != 0:
        detail = out.stderr.strip() or f"exit {out.returncode}"
        raise ManifestLibError(f"{lib} failed on {manifest}: {detail}")
    found = {}
    for line in out.stdout.splitlines():
        if not line.strip():
            continue
        name, _, reason = line.partition("\t")
        found.setdefault(name, []).append(reason)
    return found


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def git(repo, *args):
    """stdout bytes, or None if git fails (missing commit, not a repo, ...)."""
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def check_repo(repo, siblings_root):
    """Return (errors, notes) for one consumer's lock file."""
    errors, notes = [], []
    path = os.path.join(repo, LOCK)
    if not os.path.isfile(path):
        return [f"{LOCK} not found in {repo}"], notes
    try:
        lock = json.load(open(path))
    except ValueError as e:
        return [f"{LOCK} is not valid JSON: {e}"], notes
    if lock.get("schema") != 1:
        errors.append(f"schema must be 1, got {lock.get('schema')!r}")

    for imp in lock.get("imports", []):
        src, commit, mode = imp.get("from", ""), imp.get("commit", ""), imp.get("mode")
        tag = f"import {src or '<no from>'}"
        if not re.match(r"^[\w.-]+/[\w.-]+$", src):
            errors.append(f"{tag}: `from` must be <owner>/<repo>")
        if not SHA1.match(commit):
            errors.append(f"{tag}: `commit` must be a full 40-hex SHA, got {commit!r}")
        if mode not in ("fetched", "vendored"):
            errors.append(f"{tag}: `mode` must be fetched|vendored, got {mode!r}")
        if not imp.get("files"):
            errors.append(f"{tag}: no `files` — an import that pins no bytes pins nothing")

        upstream = os.path.join(siblings_root, src.split("/")[-1])
        have_upstream = SHA1.match(commit) and git(upstream, "cat-file", "-e", commit + "^{commit}") is not None
        if not have_upstream:
            notes.append(f"{tag}: sibling checkout or commit not on disk — upstream stamps UNVERIFIED")

        for f in imp.get("files", []):
            up, local, want = f.get("upstream", ""), f.get("local"), f.get("sha256", "")
            ftag = f"{tag}: {up or '<no upstream>'}"
            if not SHA256.match(want):
                errors.append(f"{ftag}: `sha256` must be 64 hex")
                continue
            diverged = f.get("diverged")
            if diverged and not os.path.isfile(os.path.join(repo, diverged)):
                errors.append(f"{ftag}: `diverged` names {diverged}, which does not exist")
            if mode == "vendored":
                lp = os.path.join(repo, local or "")
                if not local or not os.path.isfile(lp):
                    errors.append(f"{ftag}: vendored entry needs an existing `local` file")
                elif sha256_bytes(open(lp, "rb").read()) != want and not diverged:
                    errors.append(f"{ftag}: {local} no longer matches its stamp and records no divergence")
            if have_upstream:
                blob = git(upstream, "show", f"{commit}:{up}")
                if blob is None:
                    errors.append(f"{ftag}: not present upstream at {commit[:12]}")
                elif sha256_bytes(blob) != want:
                    errors.append(f"{ftag}: stamp does not match upstream at {commit[:12]}")
                elif subprocess.run(["git", "-C", upstream, "diff", "--quiet", commit, "origin/HEAD", "--", up],
                                    capture_output=True).returncode == 1:  # 1 = differs; 128 = no origin/HEAD
                    notes.append(f"{ftag}: upstream has changed since {commit[:12]} — pin is stale")

    for t in lock.get("in_tree", []):
        ttag = f"in_tree {t.get('block', '<no block>')}"
        if t.get("status") not in STATUSES:
            errors.append(f"{ttag}: `status` must be one of {'|'.join(STATUSES)}")
        if not t.get("sibling"):
            errors.append(f"{ttag}: `sibling` is required — name the repo that builds this block")
        if t.get("status") == "kept":
            d = t.get("decision")
            if not d or not os.path.isfile(os.path.join(repo, d)):
                errors.append(f"{ttag}: `kept` requires an existing `decision` record")
        elif t.get("status") == "evaluate":
            notes.append(f"{ttag}: undecided against {t.get('sibling')}")
    return errors, notes


def check_fleet(manifest, root, require_pins):
    # fleet mode only: a block repo's CI copy never imports scripts/lib.
    lib_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
    if not os.path.isfile(os.path.join(lib_dir, "fleet_store.py")):
        raise ManifestLibError(f"{lib_dir}/fleet_store.py not found — refusing to read the fleet manifest "
                               "without the shared fleet.json reader")
    sys.path.insert(0, lib_dir)
    from fleet_store import FleetStoreError, load_fleet_json

    try:
        doc, _ = load_fleet_json(manifest, require={"repos": "records"})
    except FleetStoreError as exc:
        raise ManifestLibError(str(exc)) from exc
    repos = {r["name"]: r for r in doc["repos"]}
    off_limits = exclusions(manifest)  # scripts/lib/repos-yml.sh, never a local re-derivation
    errors, report = [], []
    for name, r in repos.items():
        for field in ("consumes", "ported_from"):
            for dep in r.get(field) or []:
                edge = f"{name} -{field}-> {dep}"
                if dep == name:
                    errors.append(f"{edge}: self-edge")
                    continue
                if dep not in repos:
                    errors.append(f"{edge}: no such record in {os.path.basename(manifest)}")
                    continue
                for end in (r, repos[dep]):
                    for reason in off_limits.get(end["name"], ()):
                        if reason == "firewall":
                            errors.append(f"{edge}: touches firewall repo {end['name']}")
                        else:
                            # `privileged:` was retired into `firewall` on
                            # 2026-09-25 (ACCESS.md). Reported rather than
                            # ignored: a record that still sets it is relying
                            # on a check nothing performs.
                            errors.append(
                                f"{edge}: {end['name']} carries the RETIRED flag `privileged:` "
                                "— set `firewall: true` instead (ACCESS.md)"
                            )
                if field == "consumes" and r.get("visibility") == "public" and repos[dep].get("visibility") != "public":
                    errors.append(f"{edge}: a public consumer may not import from a non-public repo")

    for field in ("consumes", "ported_from"):  # cycles, per edge kind
        state = {}

        def visit(n, trail):
            if state.get(n) == "done":
                return
            if state.get(n) == "open":
                errors.append(f"{field} cycle: {' -> '.join(trail[trail.index(n):] + [n])}")
                return
            state[n] = "open"
            for d in repos.get(n, {}).get(field) or []:
                if d in repos and d != n:
                    visit(d, trail + [n])
            state[n] = "done"

        for n in repos:
            visit(n, [])

    unpinned = 0
    for name, r in repos.items():
        if not r.get("consumes"):
            continue
        pinned = set()
        lock_path = os.path.join(root, r.get("dir", name), LOCK)
        if os.path.isfile(lock_path):
            try:
                pinned = {i.get("from", "").split("/")[-1] for i in json.load(open(lock_path)).get("imports", [])}
            except ValueError:
                errors.append(f"{name}: {LOCK} is not valid JSON")
        for dep in r["consumes"]:
            ok = dep in pinned
            unpinned += 0 if ok else 1
            report.append(f"{'PINNED  ' if ok else 'UNPINNED'}  {name} -> {dep}")
    print("\n".join(report))
    print(f"\n{len(report) - unpinned} pinned, {unpinned} unpinned, of {len(report)} declared edges")
    if require_pins and unpinned:
        errors.append(f"{unpinned} declared edge(s) have no pin (--require-pins)")
    return errors


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="Enforce REUSE.md: pinned, stamped reuse between block repos.")
    ap.add_argument("repo", nargs="?", help="consumer repo directory (per-repo mode)")
    ap.add_argument("--siblings-root", help="where sibling checkouts live (default: the repo's parent)")
    ap.add_argument("--fleet", action="store_true", help="check every edge in the fleet manifest (fleet.json)")
    ap.add_argument("--manifest", default=None,
                    help="--fleet: a local fleet.json (default: the fleet state store's, strict)")
    ap.add_argument("--root", default=os.path.expanduser("~/GitHub"), help="workspace root for --fleet")
    ap.add_argument("--require-pins", action="store_true", help="--fleet: an unpinned edge is fatal")
    a = ap.parse_args()
    if a.fleet == bool(a.repo):
        ap.error("give exactly one of <repo-dir> or --fleet")

    if a.fleet:
        if a.manifest is None:
            # Imported here, not at the top: per-repo mode stays standalone.
            sys.path.insert(0, os.path.join(here, "lib"))
            from fleet_store import FleetStoreError, fleet_store_path
            try:
                a.manifest = str(fleet_store_path("fleet.json"))
            except FleetStoreError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1
        try:
            errors, notes = check_fleet(a.manifest, a.root, a.require_pins), []
        except ManifestLibError as exc:
            # Being unable to ask which repos are off-limits is a failure, not
            # a pass: exit nonzero rather than report a clean manifest we never
            # actually checked (2am#1176).
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    else:
        repo = os.path.abspath(a.repo)
        errors, notes = check_repo(repo, a.siblings_root or os.path.dirname(repo))
    for n in notes:
        print(f"note: {n}")
    for e in errors:
        print(f"ERROR: {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
