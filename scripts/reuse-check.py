#!/usr/bin/env python3
"""
reuse-check.py — enforce REUSE.md (the block-is-designed-once rule, REUSE.md, 2am#899).

  ./scripts/reuse-check.py <repo-dir> [--siblings-root DIR]
      Validate ONE consumer's reuse.lock.json. Needs no network and nothing
      from this repo, so a block repo can run a verbatim copy of it in CI.
      The fleet-wide check is this repo's own scripts/reuse-check-fleet.py.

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


def main():
    ap = argparse.ArgumentParser(description="Enforce REUSE.md: pinned, stamped reuse between block repos.")
    ap.add_argument("repo", help="consumer repo directory")
    ap.add_argument("--siblings-root", help="where sibling checkouts live (default: the repo's parent)")
    a = ap.parse_args()
    repo = os.path.abspath(a.repo)
    errors, notes = check_repo(repo, a.siblings_root or os.path.dirname(repo))
    for n in notes:
        print(f"note: {n}")
    for e in errors:
        print(f"ERROR: {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
