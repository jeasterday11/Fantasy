"""Command-line interface for the optimizer."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .io import load_covariance, load_players, write_lineups
from .models import OptimizationConfig
from .optimizer import OptimizationError, optimize_lineups
from .rules import get_ruleset


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-optimize",
        description="Generate legal projection, tournament, or robust DFS lineups.",
    )
    parser.add_argument("--players", type=Path, required=True, help="player CSV")
    parser.add_argument("--sport", choices=("nfl", "nba", "mlb"), required=True)
    parser.add_argument(
        "--mode",
        choices=("projection", "tournament", "robust", "cash"),
        default="projection",
    )
    parser.add_argument("--covariance", type=Path, help="covariance CSV")
    parser.add_argument("--covariance-weight", type=float, default=0.0)
    parser.add_argument("--ownership-weight", type=float, default=0.0)
    parser.add_argument("--robust-mean-weight", type=float, default=0.0)
    parser.add_argument("--lineups", type=int, default=1)
    parser.add_argument("--max-overlap", type=int)
    parser.add_argument("--time-limit", type=float, default=30.0)
    parser.add_argument("--mip-gap", type=float, default=0.0)
    parser.add_argument("--nfl-qb-stack", type=int, default=0)
    parser.add_argument("--nfl-bring-back", type=int, default=0)
    parser.add_argument("--forbid-dst-vs-offense", action="store_true")
    parser.add_argument(
        "--output", type=Path, default=Path("lineups.csv"), help="output CSV"
    )
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        players = load_players(args.players)
        covariance = (
            load_covariance(args.covariance, players) if args.covariance else None
        )
        config = OptimizationConfig(
            mode=args.mode,
            covariance_weight=args.covariance_weight,
            ownership_weight=args.ownership_weight,
            robust_mean_weight=args.robust_mean_weight,
            lineup_count=args.lineups,
            max_overlap=args.max_overlap,
            time_limit=args.time_limit,
            mip_gap=args.mip_gap,
            nfl_qb_stack=args.nfl_qb_stack,
            nfl_bring_back=args.nfl_bring_back,
            forbid_dst_vs_offense=args.forbid_dst_vs_offense,
        )
        lineups = optimize_lineups(
            players=players,
            ruleset=get_ruleset(args.sport),
            config=config,
            covariance=covariance,
        )
        write_lineups(args.output, lineups)
    except (OSError, ValueError, OptimizationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for index, lineup in enumerate(lineups, start=1):
        scenario = (
            ""
            if lineup.minimum_scenario is None
            else f", floor={lineup.minimum_scenario:.2f}"
        )
        names = ", ".join(
            f"{assignment.slot}:{assignment.player.name}"
            for assignment in lineup.assignments
        )
        print(
            f"Lineup {index}: salary=${lineup.salary:,}, "
            f"projection={lineup.projected_points:.2f}, "
            f"covariance={lineup.covariance:.2f}{scenario}"
        )
        print(f"  {names}")
    print(f"Wrote {len(lineups)} lineup(s) to {args.output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
