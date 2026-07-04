"""Calibrated residual projections and conditional joint scenario generation."""

import csv
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .backtest import SlateManifestEntry, load_actual_points
from .io import load_players
from .models import Player


@dataclass(frozen=True)
class ProjectionObservation:
    slate_id: str
    slate_date: date
    player: Player
    actual_points: float
    features: Mapping[str, float]


@dataclass(frozen=True)
class ProjectionModel:
    feature_names: Tuple[str, ...]
    position_categories: Tuple[str, ...]
    feature_means: np.ndarray
    feature_scales: np.ndarray
    coefficients: np.ndarray
    global_stddev: float
    position_stddevs: Mapping[str, float]
    correlations: Mapping[str, float]
    correlation_counts: Mapping[str, int]
    calibration_factor: float
    ridge_alpha: float
    training_rows: int
    training_slates: int
    training_end: str


@dataclass(frozen=True)
class ProjectionScenarios:
    means: np.ndarray
    stddevs: np.ndarray
    covariance: np.ndarray
    scenarios: np.ndarray


def _position_key(player: Player) -> str:
    return "/".join(sorted(player.positions))


def _feature_value(player: Player, name: str) -> Optional[float]:
    builtins = {
        "salary": float(player.salary),
        "projection": float(player.projection),
        "ownership": float(player.ownership),
    }
    return builtins.get(name)


def load_feature_rows(
    path: Path, players: Sequence[Player], feature_names: Sequence[str]
) -> Dict[str, Dict[str, float]]:
    """Load requested numeric features, including built-in player attributes."""
    by_id = {player.player_id: player for player in players}
    result = {
        player.player_id: {
            name: value
            for name in feature_names
            if (value := _feature_value(player, name)) is not None
        }
        for player in players
    }
    extra_names = [
        name
        for name in feature_names
        if name not in {"salary", "projection", "ownership"}
    ]
    if not extra_names:
        return result

    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        normalized = {
            header.strip().lower(): header for header in (reader.fieldnames or [])
        }
        id_header = normalized.get("id", normalized.get("player id"))
        if id_header is None:
            raise ValueError("feature CSV requires an id column")
        missing = [name for name in extra_names if name.lower() not in normalized]
        if missing:
            raise ValueError(
                "feature CSV is missing numeric columns: " + ", ".join(missing)
            )
        for line_number, row in enumerate(reader, start=2):
            player_id = row[id_header].strip()
            if player_id not in by_id:
                continue
            for name in extra_names:
                try:
                    value = float(row[normalized[name.lower()]])
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"invalid feature {name!r} on row {line_number}"
                    ) from exc
                if not math.isfinite(value):
                    raise ValueError(
                        f"non-finite feature {name!r} on row {line_number}"
                    )
                result[player_id][name] = value

    incomplete = [
        player_id
        for player_id, values in result.items()
        if set(values) != set(feature_names)
    ]
    if incomplete:
        raise ValueError(
            "missing feature values for players: " + ", ".join(sorted(incomplete))
        )
    return result


def load_projection_history(
    manifest: Sequence[SlateManifestEntry],
    target_date: date,
    feature_names: Sequence[str],
) -> List[ProjectionObservation]:
    """Load only observations strictly before the target slate date."""
    observations = []
    for entry in sorted(manifest, key=lambda item: (item.slate_date, item.slate_id)):
        if entry.slate_date >= target_date:
            continue
        players = load_players(entry.players_file)
        actuals = load_actual_points(entry.players_file)
        features = load_feature_rows(entry.players_file, players, feature_names)
        for player in players:
            if player.player_id not in actuals:
                raise ValueError(
                    f"slate {entry.slate_id} has no result for {player.player_id}"
                )
            observations.append(
                ProjectionObservation(
                    slate_id=entry.slate_id,
                    slate_date=entry.slate_date,
                    player=player,
                    actual_points=actuals[player.player_id],
                    features=features[player.player_id],
                )
            )
    if not observations:
        raise ValueError("no historical observations exist before the target date")
    return observations


def _design_matrix(
    players: Sequence[Player],
    feature_rows: Sequence[Mapping[str, float]],
    feature_names: Sequence[str],
    positions: Sequence[str],
    means: np.ndarray,
    scales: np.ndarray,
) -> np.ndarray:
    numeric = np.array(
        [[row[name] for name in feature_names] for row in feature_rows],
        dtype=float,
    )
    if feature_names:
        numeric = (numeric - means) / scales
    else:
        numeric = np.empty((len(players), 0), dtype=float)
    position_index = {position: index for index, position in enumerate(positions)}
    dummies = np.zeros((len(players), len(positions)), dtype=float)
    for row_index, player in enumerate(players):
        index = position_index.get(_position_key(player))
        if index is not None:
            dummies[row_index, index] = 1.0
    return np.column_stack([np.ones(len(players)), numeric, dummies])


def _relationship(left: Player, right: Player) -> Optional[str]:
    position_pair = ":".join(sorted((_position_key(left), _position_key(right))))
    if left.team == right.team:
        return f"same_team:{position_pair}"
    if left.team == right.opponent or right.team == left.opponent:
        return f"opponents:{position_pair}"
    return None


def fit_projection_model(
    observations: Sequence[ProjectionObservation],
    feature_names: Sequence[str] = ("salary",),
    *,
    ridge_alpha: float = 10.0,
    variance_prior: float = 20.0,
    correlation_prior: float = 30.0,
    minimum_stddev: float = 1.0,
) -> ProjectionModel:
    if not observations:
        raise ValueError("at least one projection observation is required")
    if ridge_alpha < 0 or variance_prior < 0 or correlation_prior < 0:
        raise ValueError("regularization values cannot be negative")
    if minimum_stddev <= 0:
        raise ValueError("minimum_stddev must be positive")
    feature_names = tuple(feature_names)
    players = [observation.player for observation in observations]
    feature_rows = [observation.features for observation in observations]
    positions = tuple(sorted({_position_key(player) for player in players}))

    if feature_names:
        numeric = np.array(
            [[row[name] for name in feature_names] for row in feature_rows],
            dtype=float,
        )
        means = numeric.mean(axis=0)
        scales = numeric.std(axis=0, ddof=0)
        scales[scales < 1e-9] = 1.0
    else:
        means = np.empty(0, dtype=float)
        scales = np.empty(0, dtype=float)
    design = _design_matrix(
        players, feature_rows, feature_names, positions, means, scales
    )
    baseline = np.array([player.projection for player in players], dtype=float)
    actual = np.array(
        [observation.actual_points for observation in observations], dtype=float
    )
    target_residual = actual - baseline
    penalty = np.eye(design.shape[1]) * ridge_alpha
    penalty[0, 0] = 0.0
    coefficients = np.linalg.pinv(design.T @ design + penalty) @ (
        design.T @ target_residual
    )
    fitted_residuals = actual - (baseline + design @ coefficients)
    global_variance = float(np.mean(np.square(fitted_residuals)))
    global_stddev = max(math.sqrt(global_variance), minimum_stddev)

    position_stddevs = {}
    for position in positions:
        values = np.array(
            [
                residual
                for residual, player in zip(fitted_residuals, players)
                if _position_key(player) == position
            ],
            dtype=float,
        )
        local_variance = (
            float(np.mean(np.square(values))) if len(values) else global_variance
        )
        weight = len(values) / (len(values) + variance_prior)
        variance = weight * local_variance + (1.0 - weight) * global_variance
        position_stddevs[position] = max(math.sqrt(variance), minimum_stddev)

    standardized = np.array(
        [
            residual / position_stddevs[_position_key(player)]
            for residual, player in zip(fitted_residuals, players)
        ]
    )
    calibration_quantile = float(np.quantile(np.abs(standardized), 0.8))
    calibration_factor = float(
        np.clip(calibration_quantile / 1.2815515655446004, 0.5, 3.0)
    )
    position_stddevs = {
        position: stddev * calibration_factor
        for position, stddev in position_stddevs.items()
    }
    global_stddev *= calibration_factor

    grouped: Dict[str, List[int]] = {}
    for index, observation in enumerate(observations):
        grouped.setdefault(observation.slate_id, []).append(index)
    products: Dict[str, List[float]] = {}
    for indices in grouped.values():
        for left_offset, left_index in enumerate(indices):
            for right_index in indices[left_offset + 1 :]:
                relation = _relationship(players[left_index], players[right_index])
                if relation is None:
                    continue
                product = standardized[left_index] * standardized[right_index]
                products.setdefault(relation, []).append(float(product))
                generic = relation.split(":", 1)[0]
                products.setdefault(generic, []).append(float(product))

    correlations = {}
    counts = {}
    for relationship, values in products.items():
        count = len(values)
        raw = float(np.mean(values))
        shrunk = raw * count / (count + correlation_prior)
        correlations[relationship] = float(np.clip(shrunk, -0.6, 0.8))
        counts[relationship] = count

    training_dates = [observation.slate_date for observation in observations]
    return ProjectionModel(
        feature_names=feature_names,
        position_categories=positions,
        feature_means=means,
        feature_scales=scales,
        coefficients=coefficients,
        global_stddev=global_stddev,
        position_stddevs=position_stddevs,
        correlations=correlations,
        correlation_counts=counts,
        calibration_factor=calibration_factor,
        ridge_alpha=ridge_alpha,
        training_rows=len(observations),
        training_slates=len(grouped),
        training_end=max(training_dates).isoformat(),
    )


def predict_means(
    model: ProjectionModel,
    players: Sequence[Player],
    feature_rows: Sequence[Mapping[str, float]],
) -> np.ndarray:
    if len(players) != len(feature_rows):
        raise ValueError("players and feature rows must have equal length")
    design = _design_matrix(
        players,
        feature_rows,
        model.feature_names,
        model.position_categories,
        model.feature_means,
        model.feature_scales,
    )
    baseline = np.array([player.projection for player in players], dtype=float)
    return baseline + design @ model.coefficients


def build_conditional_covariance(
    model: ProjectionModel, players: Sequence[Player]
) -> Tuple[np.ndarray, np.ndarray]:
    stddevs = np.array(
        [
            model.position_stddevs.get(
                _position_key(player), model.global_stddev
            )
            for player in players
        ],
        dtype=float,
    )
    correlation = np.eye(len(players), dtype=float)
    for left in range(len(players)):
        for right in range(left + 1, len(players)):
            relation = _relationship(players[left], players[right])
            if relation is None:
                value = 0.0
            else:
                value = model.correlations.get(
                    relation,
                    model.correlations.get(relation.split(":", 1)[0], 0.0),
                )
            correlation[left, right] = value
            correlation[right, left] = value

    eigenvalues, eigenvectors = np.linalg.eigh(correlation)
    eigenvalues = np.maximum(eigenvalues, 1e-8)
    positive = (eigenvectors * eigenvalues) @ eigenvectors.T
    diagonal = np.sqrt(np.maximum(np.diag(positive), 1e-12))
    correlation = positive / np.outer(diagonal, diagonal)
    correlation = (correlation + correlation.T) / 2.0
    covariance = np.outer(stddevs, stddevs) * correlation
    return stddevs, covariance


def generate_scenarios(
    model: ProjectionModel,
    players: Sequence[Player],
    feature_rows: Sequence[Mapping[str, float]],
    *,
    scenario_count: int = 250,
    seed: int = 0,
    minimum_points: Optional[float] = None,
) -> ProjectionScenarios:
    if scenario_count < 2:
        raise ValueError("scenario_count must be at least 2")
    means = predict_means(model, players, feature_rows)
    stddevs, covariance = build_conditional_covariance(model, players)
    rng = np.random.default_rng(seed)
    scenarios = rng.multivariate_normal(
        means, covariance, size=scenario_count, check_valid="raise"
    ).T
    if minimum_points is not None:
        scenarios = np.maximum(scenarios, minimum_points)
        means = np.maximum(means, minimum_points)
    return ProjectionScenarios(means, stddevs, covariance, scenarios)


def write_projected_players(
    path: Path,
    players: Sequence[Player],
    projected: ProjectionScenarios,
) -> None:
    if projected.scenarios.shape[0] != len(players):
        raise ValueError("scenario player dimension does not match players")
    scenario_columns = [
        f"scenario_{index + 1:04d}"
        for index in range(projected.scenarios.shape[1])
    ]
    columns = [
        "id",
        "name",
        "position",
        "salary",
        "team",
        "opponent",
        "projection",
        "ownership",
        "model_stddev",
        *scenario_columns,
    ]
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for player_index, player in enumerate(players):
            writer.writerow(
                {
                    "id": player.player_id,
                    "name": player.name,
                    "position": "/".join(sorted(player.positions)),
                    "salary": player.salary,
                    "team": player.team,
                    "opponent": player.opponent,
                    "projection": projected.means[player_index],
                    "ownership": player.ownership,
                    "model_stddev": projected.stddevs[player_index],
                    **{
                        column: projected.scenarios[player_index, scenario_index]
                        for scenario_index, column in enumerate(scenario_columns)
                    },
                }
            )


def save_projection_model(path: Path, model: ProjectionModel) -> None:
    artifact = {
        "schema_version": 1,
        "feature_names": list(model.feature_names),
        "position_categories": list(model.position_categories),
        "feature_means": model.feature_means.tolist(),
        "feature_scales": model.feature_scales.tolist(),
        "coefficients": model.coefficients.tolist(),
        "global_stddev": model.global_stddev,
        "position_stddevs": dict(model.position_stddevs),
        "correlations": dict(model.correlations),
        "correlation_counts": dict(model.correlation_counts),
        "calibration_factor": model.calibration_factor,
        "ridge_alpha": model.ridge_alpha,
        "training_rows": model.training_rows,
        "training_slates": model.training_slates,
        "training_end": model.training_end,
    }
    with Path(path).open("w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, sort_keys=True)
        handle.write("\n")


def load_projection_model(path: Path) -> ProjectionModel:
    with Path(path).open(encoding="utf-8") as handle:
        artifact = json.load(handle)
    if artifact.get("schema_version") != 1:
        raise ValueError("unsupported projection model schema")
    required = {
        "feature_names",
        "position_categories",
        "feature_means",
        "feature_scales",
        "coefficients",
        "global_stddev",
        "position_stddevs",
        "correlations",
        "correlation_counts",
        "calibration_factor",
        "ridge_alpha",
        "training_rows",
        "training_slates",
        "training_end",
    }
    missing = sorted(required - set(artifact))
    if missing:
        raise ValueError(
            "projection model is missing fields: " + ", ".join(missing)
        )
    feature_names = tuple(str(value) for value in artifact["feature_names"])
    positions = tuple(str(value) for value in artifact["position_categories"])
    means = np.asarray(artifact["feature_means"], dtype=float)
    scales = np.asarray(artifact["feature_scales"], dtype=float)
    coefficients = np.asarray(artifact["coefficients"], dtype=float)
    if means.shape != (len(feature_names),) or scales.shape != (
        len(feature_names),
    ):
        raise ValueError("projection model feature dimensions are inconsistent")
    expected_coefficients = 1 + len(feature_names) + len(positions)
    if coefficients.shape != (expected_coefficients,):
        raise ValueError("projection model coefficient dimensions are inconsistent")
    return ProjectionModel(
        feature_names=feature_names,
        position_categories=positions,
        feature_means=means,
        feature_scales=scales,
        coefficients=coefficients,
        global_stddev=float(artifact["global_stddev"]),
        position_stddevs={
            str(key): float(value)
            for key, value in artifact["position_stddevs"].items()
        },
        correlations={
            str(key): float(value)
            for key, value in artifact["correlations"].items()
        },
        correlation_counts={
            str(key): int(value)
            for key, value in artifact["correlation_counts"].items()
        },
        calibration_factor=float(artifact["calibration_factor"]),
        ridge_alpha=float(artifact["ridge_alpha"]),
        training_rows=int(artifact["training_rows"]),
        training_slates=int(artifact["training_slates"]),
        training_end=str(artifact["training_end"]),
    )
