"""Command-line interface for calibrated projections and joint scenarios."""

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

from .backtest import load_manifest
from .io import load_players
from .projection import (
    fit_projection_model,
    generate_scenarios,
    load_feature_rows,
    load_projection_history,
    save_projection_model,
    write_projected_players,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fantasy-project",
        description="Fit cutoff-safe projections and generate joint scenarios.",
    )
    parser.add_argument("--history-manifest", type=Path, required=True)
    parser.add_argument("--slate", type=Path, required=True)
    parser.add_argument("--target-date", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--features",
        default="projection",
        help="comma-separated numeric residual-model features",
    )
    parser.add_argument("--ridge-alpha", type=float, default=10.0)
    parser.add_argument("--variance-prior", type=float, default=20.0)
    parser.add_argument("--correlation-prior", type=float, default=30.0)
    parser.add_argument("--minimum-stddev", type=float, default=1.0)
    parser.add_argument("--scenarios", type=int, default=250)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--minimum-points", type=float)
    parser.add_argument(
        "--output", type=Path, default=Path("projected-players.csv")
    )
    parser.add_argument(
        "--model-output", type=Path, default=Path("projection-model.json")
    )
    return parser


def run(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        features = tuple(
            feature.strip()
            for feature in args.features.split(",")
            if feature.strip()
        )
        players = load_players(args.slate)
        current_features = load_feature_rows(args.slate, players, features)
        feature_rows = [current_features[player.player_id] for player in players]
        observations = load_projection_history(
            load_manifest(args.history_manifest),
            args.target_date,
            features,
        )
        model = fit_projection_model(
            observations,
            features,
            ridge_alpha=args.ridge_alpha,
            variance_prior=args.variance_prior,
            correlation_prior=args.correlation_prior,
            minimum_stddev=args.minimum_stddev,
        )
        projected = generate_scenarios(
            model,
            players,
            feature_rows,
            scenario_count=args.scenarios,
            seed=args.seed,
            minimum_points=args.minimum_points,
        )
        write_projected_players(args.output, players, projected)
        save_projection_model(args.model_output, model)
    except (OSError, ValueError, np.linalg.LinAlgError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(
        f"Fit {model.training_rows} rows from {model.training_slates} slate(s) "
        f"through {model.training_end}"
    )
    print(
        f"Generated {args.scenarios} joint scenarios for {len(players)} players"
    )
    print(f"Wrote projected player pool to {args.output}")
    print(f"Wrote model artifact to {args.model_output}")
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
