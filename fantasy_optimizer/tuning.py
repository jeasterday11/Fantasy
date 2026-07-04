"""Leakage-safe walk-forward tuning for optimizer configurations."""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .backtest import SlateBacktest, SlateManifestEntry, run_backtest
from .io import load_players
from .models import OptimizationConfig, Ruleset
from .simulation import PayoutBand, sample_field_lineups


@dataclass(frozen=True)
class TuningCandidate:
    candidate_id: str
    config: OptimizationConfig


@dataclass(frozen=True)
class WalkForwardFold:
    fold: int
    train_start: str
    train_end: str
    holdout_start: str
    holdout_end: str
    candidate_id: str
    mode: str
    covariance_weight: float
    ownership_weight: float
    robust_mean_weight: float
    nfl_qb_stack: int
    nfl_bring_back: int
    training_score: float
    holdout_entries: int
    holdout_profit: float
    holdout_roi: float
    holdout_oracle_regret: float


@dataclass(frozen=True)
class CandidateLeaderboard:
    candidate_id: str
    mode: str
    covariance_weight: float
    ownership_weight: float
    robust_mean_weight: float
    nfl_qb_stack: int
    nfl_bring_back: int
    selected_folds: int
    validation_profit: float
    validation_roi: float
    validation_oracle_regret: float
    all_history_score: float


@dataclass(frozen=True)
class TuningSummary:
    fold_count: int
    dynamic_holdout_profit: float
    dynamic_holdout_roi: float
    recommended_candidate_id: str
    selection_metric: str


@dataclass(frozen=True)
class TuningResult:
    folds: Tuple[WalkForwardFold, ...]
    leaderboard: Tuple[CandidateLeaderboard, ...]
    recommended: TuningCandidate
    summary: TuningSummary


def build_candidate_grid(
    *,
    modes: Sequence[str],
    covariance_weights: Sequence[float] = (0.0,),
    ownership_weights: Sequence[float] = (0.0,),
    robust_mean_weights: Sequence[float] = (0.0,),
    nfl_qb_stacks: Sequence[int] = (0,),
    nfl_bring_backs: Sequence[int] = (0,),
    lineup_count: int = 1,
    max_overlap: Optional[int] = None,
    max_exposure: float = 1.0,
    time_limit: float = 30.0,
    mip_gap: float = 0.01,
    forbid_dst_vs_offense: bool = False,
) -> List[TuningCandidate]:
    valid_modes = {"projection", "tournament", "robust", "cash"}
    normalized_modes = [mode.strip().lower() for mode in modes]
    invalid = sorted(set(normalized_modes) - valid_modes)
    if invalid:
        raise ValueError("invalid tuning modes: " + ", ".join(invalid))
    candidates = []
    seen = set()
    for mode in normalized_modes:
        covariance_values = covariance_weights if mode == "tournament" else (0.0,)
        robust_values = (
            robust_mean_weights if mode in {"robust", "cash"} else (0.0,)
        )
        ownership_values = (
            ownership_weights
            if mode in {"projection", "tournament"}
            else (0.0,)
        )
        for covariance_weight in covariance_values:
            for ownership_weight in ownership_values:
                for robust_mean_weight in robust_values:
                    for qb_stack in nfl_qb_stacks:
                        for bring_back in nfl_bring_backs:
                            key = (
                                mode,
                                float(covariance_weight),
                                float(ownership_weight),
                                float(robust_mean_weight),
                                int(qb_stack),
                                int(bring_back),
                            )
                            if key in seen:
                                continue
                            seen.add(key)
                            candidate_id = (
                                f"{mode}-cov{float(covariance_weight):g}"
                                f"-own{float(ownership_weight):g}"
                                f"-rob{float(robust_mean_weight):g}"
                                f"-stack{int(qb_stack)}"
                                f"-bring{int(bring_back)}"
                            )
                            candidates.append(
                                TuningCandidate(
                                    candidate_id=candidate_id,
                                    config=OptimizationConfig(
                                        mode=mode,
                                        covariance_weight=float(covariance_weight),
                                        ownership_weight=float(ownership_weight),
                                        robust_mean_weight=float(
                                            robust_mean_weight
                                        ),
                                        lineup_count=lineup_count,
                                        max_overlap=max_overlap,
                                        max_exposure=max_exposure,
                                        time_limit=time_limit,
                                        mip_gap=mip_gap,
                                        nfl_qb_stack=int(qb_stack),
                                        nfl_bring_back=int(bring_back),
                                        forbid_dst_vs_offense=forbid_dst_vs_offense,
                                    ),
                                )
                            )
    if not candidates:
        raise ValueError("candidate grid is empty")
    return candidates


def _score_slates(
    slates: Sequence[SlateBacktest],
    metric: str,
    risk_aversion: float,
    entry_fee: float,
) -> float:
    if not slates:
        raise ValueError("cannot score an empty slate set")
    profits = np.array([slate.total_profit for slate in slates], dtype=float)
    if metric == "profit":
        return float(profits.sum())
    if metric == "roi":
        fees = entry_fee * sum(slate.entries for slate in slates)
        return float(profits.sum() / fees) if fees else float("-inf")
    if metric == "risk_adjusted":
        return float(profits.mean() - risk_aversion * profits.std(ddof=0))
    raise ValueError("selection metric must be roi, profit, or risk_adjusted")


def _aggregate_validation(
    slates: Sequence[SlateBacktest], entry_fee: float
) -> Tuple[float, float, float]:
    profit = float(sum(slate.total_profit for slate in slates))
    fees = entry_fee * sum(slate.entries for slate in slates)
    roi = profit / fees if fees else float("nan")
    regret = float(np.mean([slate.oracle_regret for slate in slates]))
    return profit, roi, regret


def walk_forward_tune(
    manifest: Sequence[SlateManifestEntry],
    ruleset: Ruleset,
    payout_bands: Sequence[PayoutBand],
    candidates: Sequence[TuningCandidate],
    *,
    entry_fee: float,
    opponents: int,
    min_train_slates: int = 2,
    holdout_slates: int = 1,
    selection_metric: str = "roi",
    risk_aversion: float = 1.0,
    field_min_salary: int = 0,
    ownership_power: float = 1.0,
    stack_rate: float = 0.0,
    bring_back_rate: float = 0.0,
    forbid_dst_vs_offense: bool = False,
    covariance_shrinkage: float = 0.1,
    seed: int = 0,
) -> TuningResult:
    ordered = sorted(manifest, key=lambda item: (item.slate_date, item.slate_id))
    if min_train_slates < 1:
        raise ValueError("min_train_slates must be at least 1")
    if holdout_slates < 1:
        raise ValueError("holdout_slates must be at least 1")
    if len(ordered) <= min_train_slates:
        raise ValueError("manifest needs at least one slate after the training window")
    if not candidates:
        raise ValueError("at least one tuning candidate is required")
    if risk_aversion < 0:
        raise ValueError("risk_aversion cannot be negative")

    # Every candidate sees the same cached ownership-sampled field for a slate.
    # Field construction uses pre-lock inputs only.
    field_cache = {}
    for slate_index, slate in enumerate(ordered):
        field_cache[slate.slate_id] = sample_field_lineups(
            load_players(slate.players_file),
            ruleset,
            opponents,
            seed=seed + slate_index,
            min_salary=field_min_salary,
            ownership_power=ownership_power,
            stack_rate=stack_rate,
            bring_back_rate=bring_back_rate,
            forbid_dst_vs_offense=forbid_dst_vs_offense,
        )

    # Candidate results are cached once, but fold selection below reads
    # training indices only; holdout outcomes never participate in choice.
    cache: Dict[Tuple[str, int], SlateBacktest] = {}
    for candidate in candidates:
        for slate_index, slate in enumerate(ordered):
            result = run_backtest(
                [slate],
                ruleset,
                payout_bands,
                entry_fee=entry_fee,
                opponents=opponents,
                optimization_config=candidate.config,
                field_min_salary=field_min_salary,
                ownership_power=ownership_power,
                stack_rate=stack_rate,
                bring_back_rate=bring_back_rate,
                forbid_dst_vs_offense=forbid_dst_vs_offense,
                covariance_shrinkage=covariance_shrinkage,
                seed=seed + slate_index,
                field_lineups_by_slate={
                    slate.slate_id: field_cache[slate.slate_id]
                },
            )
            cache[candidate.candidate_id, slate_index] = result.slates[0]

    folds = []
    selected_counts = {candidate.candidate_id: 0 for candidate in candidates}
    holdout_indices = []
    fold_number = 1
    for holdout_start in range(
        min_train_slates, len(ordered), holdout_slates
    ):
        holdout_stop = min(holdout_start + holdout_slates, len(ordered))
        train_indices = range(0, holdout_start)
        current_holdout = range(holdout_start, holdout_stop)
        candidate_scores = []
        for candidate_index, candidate in enumerate(candidates):
            training_slates = [
                cache[candidate.candidate_id, index] for index in train_indices
            ]
            score = _score_slates(
                training_slates, selection_metric, risk_aversion, entry_fee
            )
            candidate_scores.append((score, -candidate_index, candidate))
        training_score, _tie_break, selected = max(candidate_scores)
        selected_counts[selected.candidate_id] += 1
        holdout_results = [
            cache[selected.candidate_id, index] for index in current_holdout
        ]
        holdout_profit, holdout_roi, holdout_regret = _aggregate_validation(
            holdout_results, entry_fee
        )
        config = selected.config
        folds.append(
            WalkForwardFold(
                fold=fold_number,
                train_start=ordered[0].slate_date.isoformat(),
                train_end=ordered[holdout_start - 1].slate_date.isoformat(),
                holdout_start=ordered[holdout_start].slate_date.isoformat(),
                holdout_end=ordered[holdout_stop - 1].slate_date.isoformat(),
                candidate_id=selected.candidate_id,
                mode=config.mode,
                covariance_weight=config.covariance_weight,
                ownership_weight=config.ownership_weight,
                robust_mean_weight=config.robust_mean_weight,
                nfl_qb_stack=config.nfl_qb_stack,
                nfl_bring_back=config.nfl_bring_back,
                training_score=training_score,
                holdout_entries=sum(result.entries for result in holdout_results),
                holdout_profit=holdout_profit,
                holdout_roi=holdout_roi,
                holdout_oracle_regret=holdout_regret,
            )
        )
        holdout_indices.extend(current_holdout)
        fold_number += 1

    leaderboard = []
    for candidate in candidates:
        validation_slates = [
            cache[candidate.candidate_id, index] for index in holdout_indices
        ]
        validation_profit, validation_roi, validation_regret = (
            _aggregate_validation(validation_slates, entry_fee)
        )
        all_history = [
            cache[candidate.candidate_id, index] for index in range(len(ordered))
        ]
        leaderboard.append(
            CandidateLeaderboard(
                candidate_id=candidate.candidate_id,
                mode=candidate.config.mode,
                covariance_weight=candidate.config.covariance_weight,
                ownership_weight=candidate.config.ownership_weight,
                robust_mean_weight=candidate.config.robust_mean_weight,
                nfl_qb_stack=candidate.config.nfl_qb_stack,
                nfl_bring_back=candidate.config.nfl_bring_back,
                selected_folds=selected_counts[candidate.candidate_id],
                validation_profit=validation_profit,
                validation_roi=validation_roi,
                validation_oracle_regret=validation_regret,
                all_history_score=_score_slates(
                    all_history, selection_metric, risk_aversion, entry_fee
                ),
            )
        )
    leaderboard.sort(
        key=lambda row: (row.validation_roi, row.validation_profit),
        reverse=True,
    )

    recommendation_scores = []
    for candidate_index, candidate in enumerate(candidates):
        history = [
            cache[candidate.candidate_id, index] for index in range(len(ordered))
        ]
        recommendation_scores.append(
            (
                _score_slates(
                    history, selection_metric, risk_aversion, entry_fee
                ),
                -candidate_index,
                candidate,
            )
        )
    recommended = max(recommendation_scores)[2]
    dynamic_profit = float(sum(fold.holdout_profit for fold in folds))
    dynamic_entries = sum(fold.holdout_entries for fold in folds)
    dynamic_fees = entry_fee * dynamic_entries
    summary = TuningSummary(
        fold_count=len(folds),
        dynamic_holdout_profit=dynamic_profit,
        dynamic_holdout_roi=(
            dynamic_profit / dynamic_fees if dynamic_fees else float("nan")
        ),
        recommended_candidate_id=recommended.candidate_id,
        selection_metric=selection_metric,
    )
    return TuningResult(
        tuple(folds), tuple(leaderboard), recommended, summary
    )


def _write_dataclasses(path: Path, rows: Iterable, row_type) -> None:
    columns = list(row_type.__dataclass_fields__)
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: getattr(row, column) for column in columns})


def write_tuning_folds(path: Path, result: TuningResult) -> None:
    _write_dataclasses(path, result.folds, WalkForwardFold)


def write_tuning_leaderboard(path: Path, result: TuningResult) -> None:
    _write_dataclasses(path, result.leaderboard, CandidateLeaderboard)


def write_recommended_config(path: Path, result: TuningResult) -> None:
    candidate = result.recommended
    config = candidate.config
    row = {
        "candidate_id": candidate.candidate_id,
        "mode": config.mode,
        "covariance_weight": config.covariance_weight,
        "ownership_weight": config.ownership_weight,
        "robust_mean_weight": config.robust_mean_weight,
        "lineup_count": config.lineup_count,
        "max_overlap": "" if config.max_overlap is None else config.max_overlap,
        "max_exposure": config.max_exposure,
        "nfl_qb_stack": config.nfl_qb_stack,
        "nfl_bring_back": config.nfl_bring_back,
        "forbid_dst_vs_offense": config.forbid_dst_vs_offense,
    }
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
