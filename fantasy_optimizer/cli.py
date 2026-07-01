"""Command-line interface for the optimizer."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .io import (
    covariance_from_scenarios,
    load_covariance,
    load_players,
    write_lineups,
    write_wide_lineups,
)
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
    parser.add_argument(
        "--covariance-shrinkage",
        type=float,
        default=0.1,
        help="diagonal shrinkage when covariance is estimated from scenarios",
    )
    parser.add_argument("--covariance-weight", type=float, default=0.0)
    parser.add_argument("--ownership-weight", type=float, default=0.0)
    parser.add_argument("--robust-mean-weight", type=float, default=0.0)
    parser.add_argument("--lineups", type=int, default=1)
    parser.add_argument("--max-overlap", type=int)
    parser.add_argument("--time-limit", type=float, default=30.0)
    parser.add_argument(
        "--mip-gap",
        type=float,
        default=0.01,
        help="allowed relative optimality gap (default: 0.01)",
    )
    parser.add_argument("--nfl-qb-stack", type=int, default=0)
    parser.add_argument("--nfl-bring-back", type=int, default=0)
    parser.add_argument("--forbid-dst-vs-offense", action="store_true")
    parser.add_argument(
        "--max-exposure",
        type=float,
        default=1.0,
        help="maximum fraction of generated lineups for any player",
    )
    parser.add_argument(
        "--player-max-exposure",
        action="append",
        default=[],
        metavar="ID=FRACTION",
        help="player-specific maximum exposure; may be repeated",
    )
    parser.add_argument(
        "--output", type=Path, default=Path("lineups.csv"), help="output CSV"
    )
    parser.add_argument(
        "--wide-output",
        type=Path,
        help="optional one-row-per-lineup roster CSV",
    )
    return parser


def _parse_player_exposures(values: Sequence[str]) -> dict:
    parsed = {}
    for value in values:
        try:
            player_id, raw_exposure = value.rsplit("=", 1)
            player_id = player_id.strip()
            exposure = float(raw_exposure)
        except (ValueError, TypeError) as exc:
            raise ValueError(
                f"invalid player exposure {value!r}; expected ID=FRACTION"
            ) from exc
        if not player_id:
            raise ValueError("player exposure ID cannot be empty")
        if player_id in parsed:
            raise ValueError(f"duplicate exposure limit for {player_id!r}")
        parsed[player_id] = exposure
    return parsed


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        players = load_players(args.players)
        covariance = (
            load_covariance(args.covariance, players) if args.covariance else None
        )
        covariance_source = args.covariance
        if args.mode == "tournament" and covariance is None:
            covariance = covariance_from_scenarios(
                players, shrinkage=args.covariance_shrinkage
            )
            covariance_source = "scenario columns"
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
            max_exposure=args.max_exposure,
            player_max_exposure=_parse_player_exposures(
                args.player_max_exposure
            ),
        )
        lineups = optimize_lineups(
            players=players,
            ruleset=get_ruleset(args.sport),
            config=config,
            covariance=covariance,
        )
        write_lineups(args.output, lineups)
        if args.wide_output:
            write_wide_lineups(args.wide_output, lineups)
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
    if covariance_source == "scenario columns":
        print(
            "Estimated covariance from scenario columns "
            f"(shrinkage={args.covariance_shrinkage:.3f})"
        )
    if any(not lineup.solver_optimal for lineup in lineups):
        print(
            "warning: the time limit was reached; exported the best feasible "
            "portfolio found",
            file=sys.stderr,
        )
    print(f"Wrote {len(lineups)} lineup(s) to {args.output}")
    if args.wide_output:
        print(f"Wrote wide roster export to {args.wide_output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
