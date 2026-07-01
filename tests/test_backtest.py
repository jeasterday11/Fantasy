from datetime import date
from pathlib import Path

import pytest

from fantasy_optimizer.backtest import (
    SlateManifestEntry,
    load_actual_points,
    load_manifest,
    run_backtest,
    write_backtest_report,
    write_backtest_summary,
)
from fantasy_optimizer.models import OptimizationConfig, Ruleset, Slot
from fantasy_optimizer.simulation import PayoutBand


def write_historical_players(path: Path):
    path.write_text(
        "id,name,position,salary,team,opponent,projection,ownership,"
        "scenario_low,scenario_high,actual_points\n"
        "a,A,X,1,A,B,10,40%,8,12,12\n"
        "b,B,X,1,B,A,9,30%,7,11,8\n"
        "c,C,X,1,C,D,8,20%,6,10,9\n"
        "d,D,X,1,D,C,7,10%,5,9,6\n"
    )


def test_manifest_is_resolved_and_sorted(tmp_path):
    write_historical_players(tmp_path / "players.csv")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "slate_id,slate_date,players_file\n"
        "later,2026-02-01,players.csv\n"
        "earlier,2026-01-01,players.csv\n"
    )
    loaded = load_manifest(manifest)
    assert [entry.slate_id for entry in loaded] == ["earlier", "later"]
    assert loaded[0].players_file == tmp_path / "players.csv"


def test_actual_points_are_loaded_separately(tmp_path):
    path = tmp_path / "players.csv"
    write_historical_players(path)
    actuals = load_actual_points(path)
    assert actuals == {"a": 12, "b": 8, "c": 9, "d": 6}


def test_backtest_reports_projection_error_oracle_regret_and_roi(tmp_path):
    players_file = tmp_path / "players.csv"
    write_historical_players(players_file)
    manifest = [
        SlateManifestEntry("test", date(2026, 1, 1), players_file),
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
    result = run_backtest(
        manifest,
        ruleset,
        [PayoutBand(1, 1, 20), PayoutBand(2, 5, 5)],
        entry_fee=2,
        opponents=20,
        optimization_config=OptimizationConfig(mode="projection"),
        seed=7,
    )
    slate = result.slates[0]
    assert slate.projection_mae == 1.25
    assert slate.projection_bias == -0.25
    assert slate.projection_rmse == pytest.approx((7 / 4) ** 0.5)
    assert slate.best_lineup_score == 20
    assert slate.oracle_score == 21
    assert slate.oracle_regret == 1
    assert result.summary.entry_count == 1
    assert result.summary.average_oracle_regret == 1
    assert result.summary.scenario_crps is not None

    report = tmp_path / "report.csv"
    summary = tmp_path / "summary.csv"
    write_backtest_report(report, result)
    write_backtest_summary(summary, result)
    assert report.read_text().count("\n") == 2
    assert summary.read_text().count("\n") == 2
