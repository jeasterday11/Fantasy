"""Command-line interface for chronological historical backtesting."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .backtest import (
    load_manifest,
    run_backtest,
    write_backtest_report,
    write_backtest_summary,
)
from .models import OptimizationConfig
from .rules import get_ruleset
from .simulation import load_payouts


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-backtest",
        description="Backtest optimizer settings over chronological DFS slates.",
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--payouts", type=Path, required=True)
    parser.add_argument("--sport", choices=("nfl", "nba", "mlb"), required=True)
    parser.add_argument("--entry-fee", type=float, required=True)
    parser.add_argument("--opponents", type=int, default=1000)
    parser.add_argument(
        "--mode",
        choices=("projection", "tournament", "robust", "cash"),
        default="projection",
    )
    parser.add_argument("--lineups", type=int, default=1)
    parser.add_argument("--max-overlap", type=int)
    parser.add_argument("--max-exposure", type=float, default=1.0)
    parser.add_argument("--covariance-weight", type=float, default=0.0)
    parser.add_argument("--covariance-shrinkage", type=float, default=0.1)
    parser.add_argument("--ownership-weight", type=float, default=0.0)
    parser.add_argument("--robust-mean-weight", type=float, default=0.0)
    parser.add_argument("--time-limit", type=float, default=30.0)
    parser.add_argument("--mip-gap", type=float, default=0.01)
    parser.add_argument("--nfl-qb-stack", type=int, default=0)
    parser.add_argument("--nfl-bring-back", type=int, default=0)
    parser.add_argument("--forbid-dst-vs-offense", action="store_true")
    parser.add_argument("--field-min-salary", type=int, default=0)
    parser.add_argument("--ownership-power", type=float, default=1.0)
    parser.add_argument("--field-stack-rate", type=float, default=0.0)
    parser.add_argument("--field-bring-back-rate", type=float, default=0.0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("backtest-slates.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("backtest-summary.csv"),
    )
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        payouts = load_payouts(args.payouts)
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
        )
        result = run_backtest(
            manifest,
            get_ruleset(args.sport),
            payouts,
            entry_fee=args.entry_fee,
            opponents=args.opponents,
            optimization_config=config,
            field_min_salary=args.field_min_salary,
            ownership_power=args.ownership_power,
            stack_rate=args.field_stack_rate,
            bring_back_rate=args.field_bring_back_rate,
            forbid_dst_vs_offense=args.forbid_dst_vs_offense,
            covariance_shrinkage=args.covariance_shrinkage,
            seed=args.seed,
        )
        write_backtest_report(args.report_output, result)
        write_backtest_summary(args.summary_output, result)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    summary = result.summary
    print(
        f"Backtest: {summary.slate_count} slate(s), {summary.entry_count} entries, "
        f"profit=${summary.total_profit:.2f}, ROI={summary.roi:.2%}"
    )
    print(
        f"Projection MAE={summary.projection_mae:.3f}, "
        f"RMSE={summary.projection_rmse:.3f}, "
        f"bias={summary.projection_bias:+.3f}, "
        f"oracle regret={summary.average_oracle_regret:.3f}"
    )
    if summary.scenario_crps is not None:
        print(
            f"Scenario CRPS={summary.scenario_crps:.3f}, "
            f"80% coverage={summary.scenario_coverage_80:.2%}"
        )
    print(f"Wrote slate report to {args.report_output}")
    print(f"Wrote aggregate summary to {args.summary_output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
