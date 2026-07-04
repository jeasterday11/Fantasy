"""Command-line interface for DraftKings entry-template export."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .io import load_players
from .rules import get_ruleset
from .slate import write_draftkings_upload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-export-dk",
        description="Fill a DraftKings entry-template CSV with generated lineups.",
    )
    parser.add_argument("--players", type=Path, required=True)
    parser.add_argument("--lineups", type=Path, required=True)
    parser.add_argument("--sport", choices=("nfl", "nba", "mlb"), required=True)
    parser.add_argument("--entry-template", type=Path)
    parser.add_argument(
        "--output", type=Path, default=Path("draftkings-upload.csv")
    )
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        write_draftkings_upload(
            args.output,
            args.lineups,
            load_players(args.players),
            get_ruleset(args.sport),
            entry_template=args.entry_template,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote DraftKings upload CSV to {args.output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
