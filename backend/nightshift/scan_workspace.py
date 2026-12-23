"""Scan one proposed source file using the trusted CORTEX scanner.

This intentionally runs from the CORTEX orchestrator checkout, not from the
target repository, so unrelated target repositories need not install CORTEX.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from backend.scripts.scan_secrets import scan_paths


def scan_candidate(candidate: Path) -> int:
    path = candidate.absolute()
    if not path.is_file() or path.is_symlink():
        return 2
    findings, scanned = scan_paths([path])
    if scanned != 1:
        return 2
    return 1 if findings else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Fail-closed secret check for one isolated candidate file")
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    rc = scan_candidate(args.candidate)
    print("candidate_secret_scan=" + ("PASS" if rc == 0 else "FAIL"))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
