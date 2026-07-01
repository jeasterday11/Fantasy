"""Command-line interface for payout-aware contest simulation."""

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .io import load_players, write_lineups
from .rules import get_ruleset
from .simulation import (
    evaluate_contest,
    load_lineup_ids,
    load_payouts,
    sample_field_lineups,
    write_simulation_metrics,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-simulate",
        description="Evaluate generated lineups against a simulated contest field.",
    )
    parser.add_argument("--players", type=Path, required=True)
    parser.add_argument("--lineups", type=Path, required=True)
    parser.add_argument("--payouts", type=Path, required=True)
    parser.add_argument("--sport", choices=("nfl", "nba", "mlb"), required=True)
    parser.add_argument("--entry-fee", type=float, required=True)
    parser.add_argument(
        "--opponents",
        type=int,
        default=1000,
        help="number of simulated opposing entries",
    )
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--field-min-salary", type=int, default=0)
    parser.add_argument("--ownership-power", type=float, default=1.0)
    parser.add_argument("--stack-rate", type=float, default=0.0)
    parser.add_argument("--bring-back-rate", type=float, default=0.0)
    parser.add_argument("--forbid-dst-vs-offense", action="store_true")
    parser.add_argument(
        "--metrics-output",
        type=Path,
        default=Path("simulation-metrics.csv"),
    )
    parser.add_argument("--field-output", type=Path)
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        players = load_players(args.players)
        ruleset = get_ruleset(args.sport)
        user_lineups = load_lineup_ids(args.lineups)
        for lineup_number, lineup in enumerate(user_lineups, start=1):
            if len(lineup) != ruleset.roster_size:
                raise ValueError(
                    f"lineup {lineup_number} has {len(lineup)} players; "
                    f"expected {ruleset.roster_size}"
                )
        payouts = load_payouts(args.payouts)
        field = sample_field_lineups(
            players,
            ruleset,
            args.opponents,
            seed=args.seed,
            min_salary=args.field_min_salary,
            ownership_power=args.ownership_power,
            stack_rate=args.stack_rate,
            bring_back_rate=args.bring_back_rate,
            forbid_dst_vs_offense=args.forbid_dst_vs_offense,
        )
        simulation = evaluate_contest(
            user_lineups,
            field,
            players,
            payouts,
            args.entry_fee,
        )
        write_simulation_metrics(args.metrics_output, simulation)
        if args.field_output:
            write_lineups(args.field_output, field)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    portfolio = simulation.portfolio
    print(
        f"Portfolio: expected payout=${portfolio.expected_payout:.2f}, "
        f"profit=${portfolio.expected_profit:.2f}, "
        f"ROI={portfolio.expected_roi:.2%}, "
        f"P(profit)={portfolio.profitable_scenario_probability:.2%}"
    )
    print(
        f"Profit percentiles: p10=${portfolio.profit_p10:.2f}, "
        f"p50=${portfolio.profit_p50:.2f}, "
        f"p90=${portfolio.profit_p90:.2f}"
    )
    print(
        f"Evaluated {len(user_lineups)} lineup(s) against "
        f"{len(field)} opponents over {len(simulation.scenarios)} scenarios"
    )
    print(f"Wrote lineup metrics to {args.metrics_output}")
    if args.field_output:
        print(f"Wrote simulated field to {args.field_output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
