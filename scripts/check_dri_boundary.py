"""Apple functional DRI write-boundary and notification size-freeze verifier.

Enforces single-lane PR ownership when a DRI tag (e.g. `[DRI:Risk]`) is declared,
and checks the anti-bloat freeze on `market_data/*_alerts.py` (adding lines to
notification plumbing requires removing >= 1.5x legacy lines unless `[DRI:Release]`
explicitly overrides for an incident fix).
"""
from __future__ import annotations

import argparse
import fnmatch
import sys

DRI_ALLOWED_PATTERNS: dict[str, tuple[str, ...]] = {
    "Data": (
        "market_data/transport.py",
        "market_data/quote_validity.py",
        "market_data/providers.py",
        "time_machine/*",
        "tests/test_transport*.py",
        "tests/test_quote*.py",
    ),
    "Alpha": (
        "research_lab/*",
        "market_data/features.py",
        "tests/test_features*.py",
        "tests/test_research*.py",
        "docs/*",
    ),
    "Risk": (
        "market_data/us_watch.py",
        "market_data/catalyst_engine.py",
        "validation_kernel/*",
        "tests/test_us_watch*.py",
        "tests/test_catalyst*.py",
        "docs/*",
    ),
    "Audit": (
        "market_data/signal_audit.py",
        "failure_museum/*",
        "tests/test_signal_audit*.py",
        "docs/*",
    ),
    "Release": (
        "market_data/smoke_check.py",
        "market_data/*_alerts.py",
        "market_data/slack_drain.py",
        ".github/*",
        "scripts/*",
        "site/*",
        "AGENTS.md",
        "Makefile",
        "docs/*",
        "tests/*",
    ),
}


def check_dri_paths(dri_lane: str, changed_paths: list[str]) -> list[str]:
    """Return list of out-of-bounds file paths for `dri_lane`."""
    patterns = DRI_ALLOWED_PATTERNS.get(dri_lane)
    if patterns is None:
        raise ValueError(f"Unknown DRI lane '{dri_lane}'. Expected one of {sorted(DRI_ALLOWED_PATTERNS)}")
    violations = []
    for raw in changed_paths:
        path = raw.strip().lstrip("./")
        if not path:
            continue
        if not any(fnmatch.fnmatch(path, pat) for pat in patterns):
            violations.append(path)
    return violations


def check_alert_plumbing_freeze(added_lines: int, deleted_lines: int) -> bool:
    """Return True if notification plumbing complies with the -1.5 / +1.0 freeze rule."""
    if added_lines <= 0:
        return True
    return deleted_lines >= math_ceil_1_5(added_lines)


def math_ceil_1_5(added: int) -> int:
    return (added * 3 + 1) // 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Apple DRI file boundaries for a change set.")
    parser.add_argument("--lane", required=True, choices=sorted(DRI_ALLOWED_PATTERNS))
    parser.add_argument("paths", nargs="*", help="Changed repository-relative file paths")
    args = parser.parse_args(argv)
    violations = check_dri_paths(args.lane, args.paths)
    if violations:
        for v in violations:
            print(f"DRI_BOUNDARY_VIOLATION [{args.lane}]: {v}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
