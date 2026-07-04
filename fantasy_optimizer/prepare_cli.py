"""Command-line interface for salary/projection merging and validation."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .rules import get_ruleset
from .slate import (
    prepare_player_pool,
    write_prepared_players,
    write_validation_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-prepare",
        description="Merge a salary export with projections and validate the slate.",
    )
    parser.add_argument("--salaries", type=Path, required=True)
    parser.add_argument("--projections", type=Path, required=True)
    parser.add_argument("--sport", choices=("nfl", "nba", "mlb"), required=True)
    parser.add_argument("--allow-missing", action="store_true")
    parser.add_argument(
        "--output", type=Path, default=Path("prepared-players.csv")
    )
    parser.add_argument(
        "--report-output", type=Path, default=Path("slate-validation.json")
    )
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        merged, validation = prepare_player_pool(
            args.salaries,
            args.projections,
            get_ruleset(args.sport),
            allow_missing=args.allow_missing,
        )
        write_prepared_players(args.output, merged)
        write_validation_report(args.report_output, validation)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(
        f"Matched {merged.matched_count}/{len(merged.players)} salary players; "
        f"{len(merged.extra_feed_ids)} extra feed row(s)"
    )
    print(
        f"Slate validation: {'FEASIBLE' if validation.feasible else 'INVALID'}, "
        f"{validation.player_count} players, "
        f"{validation.scenario_count} scenarios"
    )
    for warning in validation.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"Wrote normalized player pool to {args.output}")
    print(f"Wrote validation report to {args.report_output}")
    return 0 if validation.feasible else 2


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
