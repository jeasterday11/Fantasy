from datetime import date
from pathlib import Path

import numpy as np
import pytest

from fantasy_optimizer.backtest import SlateManifestEntry
from fantasy_optimizer.io import load_players, scenario_names
from fantasy_optimizer.models import Player
from fantasy_optimizer.projection import (
    ProjectionObservation,
    build_conditional_covariance,
    fit_projection_model,
    generate_scenarios,
    load_projection_model,
    load_projection_history,
    predict_means,
    save_projection_model,
    write_projected_players,
)


ROOT = Path(__file__).resolve().parents[1]


def make_player(player_id, position, projection=10, team="A", opponent="B"):
    return Player(
        player_id=player_id,
        name=player_id,
        positions=frozenset({position}),
        team=team,
        opponent=opponent,
        projection=projection,
        ownership=0.1,
    )


def test_ridge_residual_model_corrects_systematic_projection_bias():
    observations = []
    for index in range(10):
        player = make_player(str(index), "X", projection=10 + index / 10)
        observations.append(
            ProjectionObservation(
                slate_id=f"s{index}",
                slate_date=date(2026, 1, index + 1),
                player=player,
                actual_points=player.projection + 2,
                features={"projection": player.projection},
            )
        )
    model = fit_projection_model(observations, ridge_alpha=1)
    current = [make_player("current", "X", projection=11)]
    prediction = predict_means(model, current, [{"projection": 11}])
    assert prediction[0] == pytest.approx(13, abs=0.05)


def test_learned_same_team_covariance_is_positive_and_psd():
    observations = []
    for index in range(12):
        residual = 3 if index % 2 else -3
        qb = make_player(f"qb-{index}", "QB", team="A", opponent="B")
        wr = make_player(f"wr-{index}", "WR", team="A", opponent="B")
        for player in (qb, wr):
            observations.append(
                ProjectionObservation(
                    slate_id=f"s{index}",
                    slate_date=date(2026, 1, index + 1),
                    player=player,
                    actual_points=player.projection + residual,
                    features={"projection": player.projection},
                )
            )
    model = fit_projection_model(
        observations,
        ridge_alpha=1,
        correlation_prior=0,
        variance_prior=0,
    )
    current = [
        make_player("qb", "QB", team="A", opponent="B"),
        make_player("wr", "WR", team="A", opponent="B"),
    ]
    _stddevs, covariance = build_conditional_covariance(model, current)
    assert covariance[0, 1] > 0
    assert np.linalg.eigvalsh(covariance).min() >= -1e-8


def test_scenario_generation_is_reproducible_and_optimizer_loadable(tmp_path):
    player = make_player("a", "X")
    observations = [
        ProjectionObservation(
            slate_id=f"s{index}",
            slate_date=date(2026, 1, index + 1),
            player=make_player(f"h{index}", "X"),
            actual_points=10 + (-1) ** index,
            features={"projection": 10},
        )
        for index in range(8)
    ]
    model = fit_projection_model(observations)
    first = generate_scenarios(
        model, [player], [{"projection": 10}], scenario_count=20, seed=9
    )
    second = generate_scenarios(
        model, [player], [{"projection": 10}], scenario_count=20, seed=9
    )
    assert np.array_equal(first.scenarios, second.scenarios)

    output = tmp_path / "projected.csv"
    artifact = tmp_path / "model.json"
    write_projected_players(output, [player], first)
    save_projection_model(artifact, model)
    loaded = load_players(output)
    restored = load_projection_model(artifact)
    assert len(scenario_names(loaded)) == 20
    assert '"schema_version": 1' in artifact.read_text()
    assert np.allclose(restored.coefficients, model.coefficients)


def test_history_loader_enforces_strict_target_cutoff():
    manifest = [
        SlateManifestEntry(
            "s1", date(2026, 1, 1), ROOT / "examples" / "nfl_players.csv"
        ),
        SlateManifestEntry(
            "s2", date(2026, 1, 8), ROOT / "examples" / "nfl_players.csv"
        ),
        SlateManifestEntry(
            "future", date(2026, 1, 15), ROOT / "examples" / "nfl_players.csv"
        ),
    ]
    observations = load_projection_history(
        manifest, date(2026, 1, 15), ("projection",)
    )
    assert len(observations) == 44
    assert {observation.slate_id for observation in observations} == {"s1", "s2"}
