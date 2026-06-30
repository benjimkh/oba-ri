from __future__ import annotations

import argparse
import sys
from pathlib import Path

from oba import __version__
from oba.brain import DEFAULT_DOMAINS, initialize_brain
from oba.errors import BrainNotFoundError, ObaError, UsageError
from oba.verify import verify_fast


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "version":
            print(__version__)
            return 0

        if args.command == "init":
            return _run_init(args)

        if args.command == "verify":
            return _run_verify(args)

        raise UsageError("Unknown command")
    except ObaError as exc:
        print(f"ERROR [{exc.exit_code}]: {exc}", file=sys.stderr)
        return exc.exit_code


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oba")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("version")

    init_parser = subparsers.add_parser("init")
    init_parser.add_argument("brain_name")
    init_parser.add_argument("--path", default=".")
    init_parser.add_argument("--domains", default=",".join(DEFAULT_DOMAINS))

    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--level", choices=["fast"], default="fast")
    verify_parser.add_argument("--brain", default=".")

    return parser


def _run_init(args: argparse.Namespace) -> int:
    parent = Path(args.path).resolve()
    target = parent / args.brain_name
    if target.exists():
        raise UsageError(f"Target already exists: {target}")
    domains = [item.strip() for item in args.domains.split(",") if item.strip()]
    if not domains:
        raise UsageError("At least one domain is required")
    initialize_brain(target, args.brain_name, domains)
    report = verify_fast(target)
    if not report.passed:
        for violation in report.violations:
            print(f"FAIL {violation.code}: {violation.path} - {violation.message}", file=sys.stderr)
        return 1
    print(f"Initialized brain at {target}")
    return 0


def _run_verify(args: argparse.Namespace) -> int:
    brain = Path(args.brain).resolve()
    if not brain.exists():
        raise BrainNotFoundError(f"Brain not found: {brain}")
    report = verify_fast(brain)
    if report.passed:
        print(f"PASS: {brain}")
        return 0
    for violation in report.violations:
        print(f"FAIL {violation.code}: {violation.path} - {violation.message}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
