#!/usr/bin/env python3
"""Reject missing, malformed, or non-passing RG28XX verification reports."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def validate_verification_report(path: Path) -> dict[str, object]:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid verification report: {path}: {error}") from error
    if not isinstance(report, dict) or report.get("status") != "PASS":
        raise ValueError("verification report is not a passing JSON object")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        validate_verification_report(args.report)
    except ValueError as error:
        parser.exit(2, f"ERROR: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
