#!/usr/bin/env python3
"""Fail-closed CI green gate evaluator reading GitHub Actions `needs` JSON."""

import json
import os
import sys


def evaluate_needs(
    needs: dict[str, dict[str, object]],
    *,
    allow_skipped: set[str] | None = None,
) -> list[str]:
    """Return names of jobs that did not succeed (or were skipped unexpectedly)."""
    allowed = allow_skipped or set()
    failed: list[str] = []
    for name, info in sorted(needs.items()):
        result = str(info.get("result", ""))
        if result == "success" or (result == "skipped" and name in allowed):
            continue
        failed.append(f"{name}={result}")
    return failed


def main() -> int:
    """Evaluate `NEEDS_JSON` with optional comma-separated `ALLOW_SKIPPED` job names."""
    raw = os.environ.get("NEEDS_JSON", "").strip()
    if not raw:
        print("::error title=ci-green::NEEDS_JSON is empty", file=sys.stderr)
        return 1
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as error:
        print(f"::error title=ci-green::invalid NEEDS_JSON: {error}", file=sys.stderr)
        return 1
    if not isinstance(parsed, dict) or not parsed:
        print("::error title=ci-green::NEEDS_JSON must be a non-empty object", file=sys.stderr)
        return 1
    allow_raw = os.environ.get("ALLOW_SKIPPED", "")
    allow_skipped = {part.strip() for part in allow_raw.split(",") if part.strip()}
    bad = evaluate_needs(parsed, allow_skipped=allow_skipped)
    if bad:
        print(f"::error title=ci-green::blocking jobs: {' '.join(bad)}", file=sys.stderr)
        return 1
    print(f"ci-green: all {len(parsed)} jobs succeeded or were explicitly allowed to skip.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
