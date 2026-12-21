from pathlib import Path

import numpy as np
import pytest

from fantasy_optimizer.io import (
    covariance_from_scenarios,
    load_players,
    write_wide_lineups,
)
from fantasy_optimizer.models import Assignment, Lineup, Player


def test_player_csv_requires_schema(tmp_path: Path):
    path = tmp_path / "bad.csv"
    path.write_text("id,name\n1,Player\n")
    with pytest.raises(ValueError, match="missing required columns"):
        load_players(path)


def test_ownership_percent_is_normalized(tmp_path: Path):
    path = tmp_path / "players.csv"
    path.write_text(
        "id,name,position,team,opponent,projection,ownership\n"
        "1,Player,PG/SG,A,B,30,12.5%\n"
    )
    loaded = load_players(path)
    assert loaded[0].ownership == 0.125
    assert loaded[0].positions == {"PG", "SG"}


def test_player_csv_uses_projection_only_schema(tmp_path: Path):
    path = tmp_path / "players.csv"
    path.write_text(
        "id,name,position,team,opponent,projection\n"
        "1,Player,QB,BUF,MIA,25\n"
    )
    loaded = load_players(path)
    assert loaded[0].projection == 25


def test_platform_export_headers_are_accepted(tmp_path: Path):
    path = tmp_path / "dk.csv"
    path.write_text(
        "Position,Name + ID,Name,ID,Roster Position,Game Info,"
        "TeamAbbrev,AvgPointsPerGame\n"
        "WR,Player (1),Player,1,WR/FLEX,BUF@MIA 09/01/2026,BUF,14.2\n"
    )
    loaded = load_players(path)
    assert loaded[0].opponent == "MIA"
    assert loaded[0].projection == 14.2


def test_covariance_is_estimated_and_shrunk_from_scenarios():
    players = [
        Player(
            player_id="a",
            name="A",
            positions=frozenset({"X"}),
            team="A",
            opponent="B",
            projection=2,
            scenarios={"scenario_1": 1, "scenario_2": 2, "scenario_3": 3},
        ),
        Player(
            player_id="b",
            name="B",
            positions=frozenset({"X"}),
            team="B",
            opponent="A",
            projection=4,
            scenarios={"scenario_1": 2, "scenario_2": 4, "scenario_3": 6},
        ),
    ]
    covariance = covariance_from_scenarios(players, shrinkage=0.5)
    assert np.allclose(np.diag(covariance), [1, 4])
    assert covariance[0, 1] == pytest.approx(1)
    assert covariance[1, 0] == pytest.approx(1)


def test_wide_lineup_output_has_one_row_per_lineup(tmp_path: Path):
    player = Player(
        "1",
        "Player",
        frozenset({"X"}),
        "A",
        "B",
        10,
    )
    lineup = Lineup(
        assignments=(Assignment("UTIL", player),),
        projected_points=10,
        ownership_sum=0,
        covariance=0,
        minimum_scenario=None,
        solver_objective=10,
    )
    path = tmp_path / "wide.csv"
    write_wide_lineups(path, [lineup, lineup])
    rows = path.read_text().splitlines()
    assert len(rows) == 3
    assert "Player (1)" in rows[1]
