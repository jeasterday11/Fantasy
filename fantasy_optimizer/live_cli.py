"""Command-line interface for structured updates and late swap."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .io import covariance_from_scenarios, load_covariance, load_players, write_lineups
from .live import (
    apply_player_updates,
    late_swap_lineups,
    load_lineup_assignments,
    load_player_updates,
    write_adjusted_players,
    write_live_audit,
)
from .models import OptimizationConfig
from .rules import get_ruleset


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-late-swap",
        description="Apply live updates and re-optimize only unlocked roster slots.",
    )
    parser.add_argument("--players", type=Path, required=True)
    parser.add_argument("--lineups", type=Path, required=True)
    parser.add_argument("--updates", type=Path, required=True)
    parser.add_argument("--sport", choices=("nfl", "nba", "mlb"), required=True)
    parser.add_argument(
        "--mode",
        choices=("projection", "tournament", "robust", "cash"),
        default="projection",
    )
    parser.add_argument("--covariance", type=Path)
    parser.add_argument("--covariance-shrinkage", type=float, default=0.1)
    parser.add_argument("--covariance-weight", type=float, default=0.0)
    parser.add_argument("--ownership-weight", type=float, default=0.0)
    parser.add_argument("--robust-mean-weight", type=float, default=0.0)
    parser.add_argument("--nfl-qb-stack", type=int, default=0)
    parser.add_argument("--nfl-bring-back", type=int, default=0)
    parser.add_argument("--forbid-dst-vs-offense", action="store_true")
    parser.add_argument("--time-limit", type=float, default=30.0)
    parser.add_argument("--mip-gap", type=float, default=0.01)
    parser.add_argument(
        "--output", type=Path, default=Path("late-swap-lineups.csv")
    )
    parser.add_argument(
        "--audit-output", type=Path, default=Path("live-update-audit.csv")
    )
    parser.add_argument("--adjusted-players-output", type=Path)
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        players = load_players(args.players)
        live_slate = apply_player_updates(
            players, load_player_updates(args.updates)
        )
        covariance = None
        if args.mode == "tournament":
            covariance = (
                load_covariance(args.covariance, live_slate.players)
                if args.covariance
                else covariance_from_scenarios(
                    live_slate.players,
                    shrinkage=args.covariance_shrinkage,
                )
            )
        config = OptimizationConfig(
            mode=args.mode,
            covariance_weight=args.covariance_weight,
            ownership_weight=args.ownership_weight,
            robust_mean_weight=args.robust_mean_weight,
            time_limit=args.time_limit,
            mip_gap=args.mip_gap,
            nfl_qb_stack=args.nfl_qb_stack,
            nfl_bring_back=args.nfl_bring_back,
            forbid_dst_vs_offense=args.forbid_dst_vs_offense,
        )
        result = late_swap_lineups(
            live_slate,
            get_ruleset(args.sport),
            load_lineup_assignments(args.lineups),
            config,
            covariance,
        )
        write_lineups(args.output, result.lineups)
        write_live_audit(args.audit_output, live_slate)
        if args.adjusted_players_output:
            write_adjusted_players(
                args.adjusted_players_output, live_slate.players
            )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for index, (locked, changed) in enumerate(
        zip(result.locked_counts, result.changed_counts), start=1
    ):
        print(f"Lineup {index}: {locked} locked slot(s), {changed} change(s)")
    print(f"Wrote {len(result.lineups)} late-swap lineup(s) to {args.output}")
    print(f"Wrote live update audit to {args.audit_output}")
    if args.adjusted_players_output:
        print(f"Wrote adjusted player pool to {args.adjusted_players_output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
