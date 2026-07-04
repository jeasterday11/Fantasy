from datetime import date
from pathlib import Path

from fantasy_optimizer.backtest import SlateManifestEntry
from fantasy_optimizer.models import Ruleset, Slot
from fantasy_optimizer.simulation import PayoutBand
from fantasy_optimizer.tuning import (
    build_candidate_grid,
    walk_forward_tune,
    write_recommended_config,
    write_tuning_folds,
    write_tuning_leaderboard,
)


def write_slate(path: Path, actuals):
    path.write_text(
        "id,name,position,salary,team,opponent,projection,ownership,"
        "scenario_low,scenario_high,actual_points\n"
        f"a,A,X,1,A,B,10,60%,8,12,{actuals[0]}\n"
        f"b,B,X,1,B,A,9,40%,7,11,{actuals[1]}\n"
        f"c,C,X,1,C,D,8,20%,6,10,{actuals[2]}\n"
        f"d,D,X,1,D,C,7,10%,5,9,{actuals[3]}\n"
    )


def test_candidate_grid_avoids_irrelevant_cross_products():
    candidates = build_candidate_grid(
        modes=["projection", "tournament", "robust"],
        covariance_weights=[0.1, 0.2],
        ownership_weights=[0, 5],
        robust_mean_weights=[0, 0.1],
    )
    assert len(candidates) == 8
    assert len({candidate.candidate_id for candidate in candidates}) == 8


def test_walk_forward_tuning_uses_past_folds_and_writes_outputs(tmp_path):
    files = []
    for index, actuals in enumerate(
        [(12, 10, 4, 3), (4, 5, 12, 10), (11, 9, 6, 5)]
    ):
        path = tmp_path / f"slate-{index}.csv"
        write_slate(path, actuals)
        files.append(path)
    manifest = [
        SlateManifestEntry(f"s{index}", date(2026, 1, index + 1), path)
        for index, path in enumerate(files)
    ]
    ruleset = Ruleset(
        name="test",
        slots=(
            Slot("S1", frozenset({"X"})),
            Slot("S2", frozenset({"X"})),
        ),
        salary_cap=100,
        min_teams=1,
    )
    candidates = build_candidate_grid(
        modes=["projection"],
        ownership_weights=[0, 20],
    )
    result = walk_forward_tune(
        manifest,
        ruleset,
        [PayoutBand(1, 1, 10), PayoutBand(2, 5, 3)],
        candidates,
        entry_fee=1,
        opponents=10,
        min_train_slates=1,
        holdout_slates=1,
        seed=3,
    )
    assert len(result.folds) == 2
    assert all(fold.train_end < fold.holdout_start for fold in result.folds)
    assert sum(row.selected_folds for row in result.leaderboard) == 2
    assert result.recommended.candidate_id in {
        candidate.candidate_id for candidate in candidates
    }

    folds = tmp_path / "folds.csv"
    leaderboard = tmp_path / "leaderboard.csv"
    recommendation = tmp_path / "recommendation.csv"
    write_tuning_folds(folds, result)
    write_tuning_leaderboard(leaderboard, result)
    write_recommended_config(recommendation, result)
    assert folds.read_text().count("\n") == 3
    assert leaderboard.read_text().count("\n") == 3
    assert recommendation.read_text().count("\n") == 2
