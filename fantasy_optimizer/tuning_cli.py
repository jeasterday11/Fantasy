"""Command-line interface for walk-forward optimizer tuning."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .backtest import load_manifest
from .rules import get_ruleset
from .simulation import load_payouts
from .tuning import (
    build_candidate_grid,
    walk_forward_tune,
    write_recommended_config,
    write_tuning_folds,
    write_tuning_leaderboard,
)


def _csv_values(raw: str, cast):
    try:
        values = [cast(value.strip()) for value in raw.split(",") if value.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid comma-separated value: {raw}") from exc
    if not values:
        raise argparse.ArgumentTypeError("list cannot be empty")
    return values


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-tune",
        description="Select optimizer settings with expanding walk-forward folds.",
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--payouts", type=Path, required=True)
    parser.add_argument("--sport", choices=("nfl", "nba", "mlb"), required=True)
    parser.add_argument("--entry-fee", type=float, required=True)
    parser.add_argument("--opponents", type=int, default=200)
    parser.add_argument("--modes", default="projection,tournament,robust")
    parser.add_argument("--covariance-weights", default="0.01,0.05,0.1")
    parser.add_argument("--ownership-weights", default="0,2,5")
    parser.add_argument("--robust-mean-weights", default="0,0.05,0.1")
    parser.add_argument("--nfl-qb-stacks", default="0,1")
    parser.add_argument("--nfl-bring-backs", default="0,1")
    parser.add_argument("--lineups", type=int, default=1)
    parser.add_argument("--max-overlap", type=int)
    parser.add_argument("--max-exposure", type=float, default=1.0)
    parser.add_argument("--time-limit", type=float, default=30.0)
    parser.add_argument("--mip-gap", type=float, default=0.01)
    parser.add_argument("--forbid-dst-vs-offense", action="store_true")
    parser.add_argument("--min-train-slates", type=int, default=2)
    parser.add_argument("--holdout-slates", type=int, default=1)
    parser.add_argument(
        "--selection-metric",
        choices=("roi", "profit", "risk_adjusted"),
        default="roi",
    )
    parser.add_argument("--risk-aversion", type=float, default=1.0)
    parser.add_argument("--field-min-salary", type=int, default=0)
    parser.add_argument("--ownership-power", type=float, default=1.0)
    parser.add_argument("--field-stack-rate", type=float, default=0.0)
    parser.add_argument("--field-bring-back-rate", type=float, default=0.0)
    parser.add_argument("--covariance-shrinkage", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-candidates", type=int, default=100)
    parser.add_argument(
        "--folds-output", type=Path, default=Path("tuning-folds.csv")
    )
    parser.add_argument(
        "--leaderboard-output",
        type=Path,
        default=Path("tuning-leaderboard.csv"),
    )
    parser.add_argument(
        "--recommended-output",
        type=Path,
        default=Path("recommended-config.csv"),
    )
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        modes = _csv_values(args.modes, str)
        qb_stacks = (
            _csv_values(args.nfl_qb_stacks, int)
            if args.sport == "nfl"
            else [0]
        )
        bring_backs = (
            _csv_values(args.nfl_bring_backs, int)
            if args.sport == "nfl"
            else [0]
        )
        candidates = build_candidate_grid(
            modes=modes,
            covariance_weights=_csv_values(args.covariance_weights, float),
            ownership_weights=_csv_values(args.ownership_weights, float),
            robust_mean_weights=_csv_values(args.robust_mean_weights, float),
            nfl_qb_stacks=qb_stacks,
            nfl_bring_backs=bring_backs,
            lineup_count=args.lineups,
            max_overlap=args.max_overlap,
            max_exposure=args.max_exposure,
            time_limit=args.time_limit,
            mip_gap=args.mip_gap,
            forbid_dst_vs_offense=args.forbid_dst_vs_offense,
        )
        if len(candidates) > args.max_candidates:
            raise ValueError(
                f"grid creates {len(candidates)} candidates; "
                f"raise --max-candidates or narrow the grid"
            )
        result = walk_forward_tune(
            load_manifest(args.manifest),
            get_ruleset(args.sport),
            load_payouts(args.payouts),
            candidates,
            entry_fee=args.entry_fee,
            opponents=args.opponents,
            min_train_slates=args.min_train_slates,
            holdout_slates=args.holdout_slates,
            selection_metric=args.selection_metric,
            risk_aversion=args.risk_aversion,
            field_min_salary=args.field_min_salary,
            ownership_power=args.ownership_power,
            stack_rate=args.field_stack_rate,
            bring_back_rate=args.field_bring_back_rate,
            forbid_dst_vs_offense=args.forbid_dst_vs_offense,
            covariance_shrinkage=args.covariance_shrinkage,
            seed=args.seed,
        )
        write_tuning_folds(args.folds_output, result)
        write_tuning_leaderboard(args.leaderboard_output, result)
        write_recommended_config(args.recommended_output, result)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    summary = result.summary
    print(
        f"Walk-forward: {summary.fold_count} fold(s), "
        f"holdout profit=${summary.dynamic_holdout_profit:.2f}, "
        f"ROI={summary.dynamic_holdout_roi:.2%}"
    )
    print(
        f"Recommended for the next unseen slate: "
        f"{summary.recommended_candidate_id}"
    )
    print(f"Wrote fold decisions to {args.folds_output}")
    print(f"Wrote validation leaderboard to {args.leaderboard_output}")
    print(f"Wrote recommended configuration to {args.recommended_output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
