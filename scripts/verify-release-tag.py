"""Verify that a release tag points to the exact checked-out artifact source.

Read-only: no release creation and no tag mutation. A missing tag is reported
as 'missing' only when explicitly allowed; an existing mismatched tag fails.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys

SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")
TAG = re.compile(r"local-engine-v\d+\.\d+\.\d+\Z")


def verify(tag: str, expected: str, *, allow_missing: bool = False) -> str:
    if not TAG.fullmatch(tag) or not SHA.fullmatch(expected):
        raise ValueError("invalid release tag or commit SHA")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if head != expected:
        raise ValueError("checkout does not match verified build SHA")
    direct = f"refs/tags/{tag}"
    peeled = direct + "^{}"
    rows = subprocess.check_output(
        ["git", "ls-remote", "--tags", "origin", direct, peeled], text=True
    ).splitlines()
    values: dict[str, str] = {}
    for row in rows:
        fields = row.split()
        if len(fields) != 2:
            raise ValueError("malformed remote tag receipt")
        sha, ref = fields
        if ref not in {direct, peeled} or ref in values or not SHA.fullmatch(sha):
            raise ValueError("unexpected remote tag receipt")
        values[ref] = sha
    if not values and allow_missing:
        return "missing"
    if direct not in values or values.get(peeled, values[direct]) != expected:
        raise ValueError("remote tag does not identify verified build SHA")
    return "verified"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tag")
    ap.add_argument("expected")
    ap.add_argument("--allow-missing", action="store_true")
    args = ap.parse_args()
    try:
        print(verify(args.tag, args.expected, allow_missing=args.allow_missing))
        return 0
    except (ValueError, subprocess.CalledProcessError, OSError) as error:
        print(f"Release tag verification failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
