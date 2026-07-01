from pathlib import Path

import pytest

from fantasy_optimizer.io import load_players


def test_player_csv_requires_schema(tmp_path: Path):
    path = tmp_path / "bad.csv"
    path.write_text("id,name\n1,Player\n")
    with pytest.raises(ValueError, match="missing required columns"):
        load_players(path)


def test_ownership_percent_is_normalized(tmp_path: Path):
    path = tmp_path / "players.csv"
    path.write_text(
        "id,name,position,salary,team,opponent,projection,ownership\n"
        "1,Player,PG/SG,5000,A,B,30,12.5%\n"
    )
    loaded = load_players(path)
    assert loaded[0].ownership == 0.125
    assert loaded[0].positions == {"PG", "SG"}


def test_draftkings_salary_export_headers_are_accepted(tmp_path: Path):
    path = tmp_path / "dk.csv"
    path.write_text(
        "Position,Name + ID,Name,ID,Roster Position,Salary,Game Info,"
        "TeamAbbrev,AvgPointsPerGame\n"
        "WR,Player (1),Player,1,WR/FLEX,5000,BUF@MIA 09/01/2026,BUF,14.2\n"
    )
    loaded = load_players(path)
    assert loaded[0].opponent == "MIA"
    assert loaded[0].projection == 14.2
