import csv
from pathlib import Path

import pytest

from fantasy_optimizer.io import load_players, write_lineups
from fantasy_optimizer.models import Player, Ruleset, Slot
from fantasy_optimizer.optimizer import optimize_lineups
from fantasy_optimizer.rules import get_ruleset
from fantasy_optimizer.slate import (
    ProjectionFeedRow,
    merge_projection_feed,
    prepare_player_pool,
    validate_player_pool,
    write_draftkings_upload,
    write_validation_report,
)


ROOT = Path(__file__).resolve().parents[1]


def player(player_id, name, team, projection=1):
    return Player(
        player_id=player_id,
        name=name,
        positions=frozenset({"X"}),
        salary=1,
        team=team,
        opponent="Z",
        projection=projection,
    )


def test_projection_feed_merges_by_id_then_name_and_team():
    salaries = [player("1", "Alpha", "A"), player("2", "Beta", "B")]
    feed = [
        ProjectionFeedRow("1", "", "", 20, 0.2, {"scenario_1": 18}),
        ProjectionFeedRow("", "Beta", "B", 15, 0.1, {"scenario_1": 14}),
    ]
    merged = merge_projection_feed(salaries, feed)
    assert [item.projection for item in merged.players] == [20, 15]
    assert [item.ownership for item in merged.players] == [0.2, 0.1]
    assert merged.matched_count == 2


def test_unique_name_fallback_works_without_feed_team():
    salaries = [player("salary-id", "Alpha Player", "A")]
    feed = [ProjectionFeedRow("", "Alpha Player", "", 20, 0.2, {})]
    merged = merge_projection_feed(salaries, feed)
    assert merged.players[0].projection == 20


def test_projection_feed_missing_players_fails_closed():
    salaries = [player("1", "Alpha", "A"), player("2", "Beta", "B")]
    feed = [ProjectionFeedRow("1", "", "", 20, None, {})]
    with pytest.raises(ValueError, match="missing salary-pool players"):
        merge_projection_feed(salaries, feed)
    merged = merge_projection_feed(salaries, feed, allow_missing=True)
    assert merged.missing_salary_ids == ("2",)
    assert merged.players[1].projection == 1


def test_slate_validation_checks_actual_solver_feasibility(tmp_path):
    ruleset = Ruleset(
        name="test",
        slots=(
            Slot("S1", frozenset({"X"})),
            Slot("S2", frozenset({"X"})),
        ),
        salary_cap=10,
        min_teams=1,
    )
    validation = validate_player_pool(
        [player("1", "Alpha", "A"), player("2", "Beta", "B")], ruleset
    )
    assert validation.feasible
    assert validation.eligible_by_slot == {"S1": 2, "S2": 2}
    report = tmp_path / "validation.json"
    write_validation_report(report, validation)
    assert '"feasible": true' in report.read_text()


def test_prepare_accepts_separate_projection_feed(tmp_path):
    salary_path = tmp_path / "salary.csv"
    salary_path.write_text(
        "id,name,position,salary,team,opponent,projection\n"
        "1,Alpha,X,1,A,B,2\n"
        "2,Beta,X,1,B,A,3\n"
    )
    feed_path = tmp_path / "feed.csv"
    feed_path.write_text(
        "player_id,projected points,projected ownership\n"
        "1,10,20%\n"
        "2,11,30%\n"
    )
    ruleset = Ruleset(
        name="test",
        slots=(Slot("S", frozenset({"X"})),),
        salary_cap=10,
        min_teams=1,
    )
    merged, validation = prepare_player_pool(
        salary_path, feed_path, ruleset
    )
    assert validation.feasible
    assert [item.projection for item in merged.players] == [10, 11]


def test_draftkings_template_export_preserves_metadata_and_duplicate_slots(
    tmp_path,
):
    players = load_players(ROOT / "examples" / "nfl_players.csv")
    ruleset = get_ruleset("nfl")
    lineup = optimize_lineups(players, ruleset)[0]
    audit = tmp_path / "lineups.csv"
    write_lineups(audit, [lineup])
    template = tmp_path / "entries.csv"
    with template.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "Entry ID",
                "Contest Name",
                "QB",
                "RB",
                "RB",
                "WR",
                "WR",
                "WR",
                "TE",
                "FLEX",
                "DST",
            ]
        )
        writer.writerow(["123", "Contest", "", "", "", "", "", "", "", "", ""])
    output = tmp_path / "upload.csv"
    write_draftkings_upload(
        output, audit, players, ruleset, entry_template=template
    )
    with output.open(newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[1][0:2] == ["123", "Contest"]
    assert all(rows[1][index] for index in range(2, 11))
    assert rows[0].count("RB") == 2
    assert rows[0].count("WR") == 3
