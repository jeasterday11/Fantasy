"""Chronological, leakage-aware historical DFS backtesting."""

import csv
import math
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .io import covariance_from_scenarios, load_players, scenario_names
from .models import OptimizationConfig, Player, Ruleset
from .optimizer import optimize_lineups
from .simulation import PayoutBand, _payout_schedule, _rank_and_pay, sample_field_lineups


ACTUAL_COLUMN_ALIASES = (
    "actual_points",
    "actual points",
    "fantasy_points",
    "fantasy points",
    "fpts",
    "actual",
)


@dataclass(frozen=True)
class SlateManifestEntry:
    slate_id: str
    slate_date: date
    players_file: Path


@dataclass(frozen=True)
class SlateBacktest:
    slate_id: str
    slate_date: str
    player_count: int
    entries: int
    projection_mae: float
    projection_rmse: float
    projection_bias: float
    scenario_crps: Optional[float]
    scenario_coverage_80: Optional[float]
    best_lineup_score: float
    oracle_score: float
    oracle_regret: float
    best_rank: float
    total_payout: float
    total_profit: float
    roi: float


@dataclass(frozen=True)
class BacktestSummary:
    slate_count: int
    entry_count: int
    total_fees: float
    total_payout: float
    total_profit: float
    roi: float
    projection_mae: float
    projection_rmse: float
    projection_bias: float
    scenario_crps: Optional[float]
    scenario_coverage_80: Optional[float]
    average_oracle_regret: float
    profitable_slate_rate: float


@dataclass(frozen=True)
class BacktestResult:
    slates: Tuple[SlateBacktest, ...]
    summary: BacktestSummary


def load_manifest(path: Path) -> List[SlateManifestEntry]:
    manifest_path = Path(path)
    with manifest_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"slate_id", "slate_date", "players_file"}
        missing = sorted(required - set(reader.fieldnames or []))
        if missing:
            raise ValueError(
                f"manifest is missing required columns: {', '.join(missing)}"
            )
        entries = []
        seen = set()
        for line_number, row in enumerate(reader, start=2):
            slate_id = row["slate_id"].strip()
            if not slate_id:
                raise ValueError(f"empty slate_id on manifest row {line_number}")
            if slate_id in seen:
                raise ValueError(f"duplicate slate_id {slate_id!r}")
            seen.add(slate_id)
            try:
                slate_date = date.fromisoformat(row["slate_date"].strip())
            except ValueError as exc:
                raise ValueError(
                    f"invalid ISO slate_date on manifest row {line_number}"
                ) from exc
            players_file = Path(row["players_file"].strip())
            if not players_file.is_absolute():
                players_file = manifest_path.parent / players_file
            entries.append(SlateManifestEntry(slate_id, slate_date, players_file))
    if not entries:
        raise ValueError("manifest contains no slates")
    return sorted(entries, key=lambda entry: (entry.slate_date, entry.slate_id))


def load_actual_points(path: Path) -> Dict[str, float]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        normalized = {header.strip().lower(): header for header in headers}
        id_header = normalized.get("id", normalized.get("player id"))
        actual_header = next(
            (
                normalized[alias]
                for alias in ACTUAL_COLUMN_ALIASES
                if alias in normalized
            ),
            None,
        )
        if id_header is None or actual_header is None:
            raise ValueError(
                "historical player CSV requires id and actual_points columns"
            )
        actuals = {}
        for line_number, row in enumerate(reader, start=2):
            player_id = row[id_header].strip()
            if not player_id:
                raise ValueError(f"empty player ID on row {line_number}")
            if player_id in actuals:
                raise ValueError(f"duplicate player ID {player_id!r}")
            try:
                actual = float(row[actual_header])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"invalid actual points on row {line_number}"
                ) from exc
            if not math.isfinite(actual):
                raise ValueError(f"non-finite actual points on row {line_number}")
            actuals[player_id] = actual
    if not actuals:
        raise ValueError("historical player CSV contains no actual results")
    return actuals


def _lineup_score(lineup, actuals: Mapping[str, float]) -> float:
    ids = lineup.player_ids if hasattr(lineup, "player_ids") else lineup
    return float(sum(actuals[player_id] for player_id in ids))


def _empirical_crps(samples: Sequence[float], actual: float) -> float:
    values = np.asarray(samples, dtype=float)
    first = np.abs(values - actual).mean()
    second = np.abs(values[:, None] - values[None, :]).mean() / 2.0
    return float(first - second)


def _projection_diagnostics(
    players: Sequence[Player], actuals: Mapping[str, float]
) -> Tuple[np.ndarray, List[float], List[bool]]:
    errors = np.array(
        [player.projection - actuals[player.player_id] for player in players],
        dtype=float,
    )
    scenarios = scenario_names(players)
    crps_values: List[float] = []
    coverage: List[bool] = []
    if scenarios:
        for player in players:
            samples = [player.scenarios[name] for name in scenarios]
            actual = actuals[player.player_id]
            crps_values.append(_empirical_crps(samples, actual))
            low, high = np.quantile(samples, [0.1, 0.9])
            coverage.append(bool(low <= actual <= high))
    return errors, crps_values, coverage


def _realized_payouts(
    user_lineups: Sequence,
    field_lineups: Sequence,
    actuals: Mapping[str, float],
    payout_bands: Sequence[PayoutBand],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    all_lineups = list(user_lineups) + list(field_lineups)
    scores = np.array(
        [_lineup_score(lineup, actuals) for lineup in all_lineups], dtype=float
    )
    payout_schedule = _payout_schedule(len(all_lineups), payout_bands)
    payouts, ranks = _rank_and_pay(scores, payout_schedule)
    user_count = len(user_lineups)
    return scores[:user_count], payouts[:user_count], ranks[:user_count]


def run_backtest(
    manifest: Sequence[SlateManifestEntry],
    ruleset: Ruleset,
    payout_bands: Sequence[PayoutBand],
    *,
    entry_fee: float,
    opponents: int,
    optimization_config: OptimizationConfig,
    field_min_salary: int = 0,
    ownership_power: float = 1.0,
    stack_rate: float = 0.0,
    bring_back_rate: float = 0.0,
    forbid_dst_vs_offense: bool = False,
    covariance_shrinkage: float = 0.1,
    seed: int = 0,
    field_lineups_by_slate: Optional[Mapping[str, Sequence]] = None,
) -> BacktestResult:
    if not manifest:
        raise ValueError("at least one historical slate is required")
    if entry_fee < 0:
        raise ValueError("entry fee cannot be negative")

    slate_results = []
    all_errors = []
    all_crps = []
    all_coverage = []
    total_payout = 0.0
    profitable_slates = 0

    for slate_index, entry in enumerate(
        sorted(manifest, key=lambda item: (item.slate_date, item.slate_id))
    ):
        players = load_players(entry.players_file)
        actuals = load_actual_points(entry.players_file)
        player_ids = {player.player_id for player in players}
        if player_ids != set(actuals):
            missing = sorted(player_ids.symmetric_difference(actuals))
            raise ValueError(
                f"slate {entry.slate_id} projection/result IDs differ: "
                + ", ".join(missing)
            )

        covariance = None
        if optimization_config.mode.lower() == "tournament":
            covariance = covariance_from_scenarios(
                players, shrinkage=covariance_shrinkage
            )
        user_lineups = optimize_lineups(
            players,
            ruleset,
            config=optimization_config,
            covariance=covariance,
        )
        if (
            field_lineups_by_slate is not None
            and entry.slate_id in field_lineups_by_slate
        ):
            field_lineups = list(field_lineups_by_slate[entry.slate_id])
        else:
            field_lineups = sample_field_lineups(
                players,
                ruleset,
                opponents,
                seed=seed + slate_index,
                min_salary=field_min_salary,
                ownership_power=ownership_power,
                stack_rate=stack_rate,
                bring_back_rate=bring_back_rate,
                forbid_dst_vs_offense=forbid_dst_vs_offense,
            )
        user_scores, payouts, ranks = _realized_payouts(
            user_lineups, field_lineups, actuals, payout_bands
        )

        # Actual results are introduced only after lineup and field generation.
        # This oracle is an evaluation ceiling, never an optimizer input.
        oracle_players = [
            replace(player, projection=actuals[player.player_id])
            for player in players
        ]
        oracle = optimize_lineups(
            oracle_players,
            ruleset,
            config=OptimizationConfig(mode="projection", lineup_count=1),
        )[0]
        oracle_score = _lineup_score(oracle, actuals)

        errors, crps_values, coverage = _projection_diagnostics(players, actuals)
        all_errors.extend(errors.tolist())
        all_crps.extend(crps_values)
        all_coverage.extend(coverage)
        slate_payout = float(payouts.sum())
        fees = entry_fee * len(user_lineups)
        profit = slate_payout - fees
        total_payout += slate_payout
        if profit > 0:
            profitable_slates += 1
        best_score = float(user_scores.max())
        slate_results.append(
            SlateBacktest(
                slate_id=entry.slate_id,
                slate_date=entry.slate_date.isoformat(),
                player_count=len(players),
                entries=len(user_lineups),
                projection_mae=float(np.abs(errors).mean()),
                projection_rmse=float(np.sqrt(np.square(errors).mean())),
                projection_bias=float(errors.mean()),
                scenario_crps=(
                    float(np.mean(crps_values)) if crps_values else None
                ),
                scenario_coverage_80=(
                    float(np.mean(coverage)) if coverage else None
                ),
                best_lineup_score=best_score,
                oracle_score=oracle_score,
                oracle_regret=oracle_score - best_score,
                best_rank=float(ranks.min()),
                total_payout=slate_payout,
                total_profit=profit,
                roi=profit / fees if fees else float("nan"),
            )
        )

    errors_array = np.asarray(all_errors)
    total_entries = sum(result.entries for result in slate_results)
    total_fees = entry_fee * total_entries
    total_profit = total_payout - total_fees
    summary = BacktestSummary(
        slate_count=len(slate_results),
        entry_count=total_entries,
        total_fees=total_fees,
        total_payout=total_payout,
        total_profit=total_profit,
        roi=total_profit / total_fees if total_fees else float("nan"),
        projection_mae=float(np.abs(errors_array).mean()),
        projection_rmse=float(np.sqrt(np.square(errors_array).mean())),
        projection_bias=float(errors_array.mean()),
        scenario_crps=float(np.mean(all_crps)) if all_crps else None,
        scenario_coverage_80=(
            float(np.mean(all_coverage)) if all_coverage else None
        ),
        average_oracle_regret=float(
            np.mean([result.oracle_regret for result in slate_results])
        ),
        profitable_slate_rate=profitable_slates / len(slate_results),
    )
    return BacktestResult(tuple(slate_results), summary)


def write_backtest_report(path: Path, result: BacktestResult) -> None:
    columns = list(SlateBacktest.__dataclass_fields__)
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for slate in result.slates:
            writer.writerow({column: getattr(slate, column) for column in columns})


def write_backtest_summary(path: Path, result: BacktestResult) -> None:
    columns = list(BacktestSummary.__dataclass_fields__)
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerow(
            {column: getattr(result.summary, column) for column in columns}
        )
