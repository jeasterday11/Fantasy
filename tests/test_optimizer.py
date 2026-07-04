from pathlib import Path
from collections import Counter

import numpy as np
import pytest

from fantasy_optimizer.io import load_covariance, load_players, write_lineups
from fantasy_optimizer.models import OptimizationConfig, Player, Ruleset, Slot
from fantasy_optimizer.optimizer import OptimizationError, optimize_lineups
from fantasy_optimizer.rules import get_ruleset


ROOT = Path(__file__).resolve().parents[1]


def player(
    player_id,
    projection,
    *,
    team="A",
    salary=1,
    scenarios=None,
):
    return Player(
        player_id=player_id,
        name=player_id,
        positions=frozenset({"X"}),
        salary=salary,
        team=team,
        opponent="B" if team == "A" else "A",
        projection=projection,
        scenarios=scenarios or {},
    )


def small_ruleset(slots=2):
    return Ruleset(
        name="test",
        slots=tuple(
            Slot(f"S{index}", frozenset({"X"})) for index in range(slots)
        ),
        salary_cap=100,
        min_teams=1,
    )


def test_projection_mode_selects_highest_total():
    players = [
        player("a", 10, team="A"),
        player("b", 9, team="B"),
        player("c", 5, team="B"),
    ]
    lineup = optimize_lineups(players, small_ruleset())[0]
    assert lineup.player_ids == {"a", "b"}
    assert lineup.projected_points == 19


def test_tournament_mode_uses_exact_pair_covariance():
    players = [
        player("a", 10, team="A"),
        player("b", 9.9, team="B"),
        player("c", 9.8, team="B"),
    ]
    covariance = np.zeros((3, 3))
    covariance[0, 2] = covariance[2, 0] = 20
    config = OptimizationConfig(mode="tournament", covariance_weight=1.0)
    lineup = optimize_lineups(
        players, small_ruleset(), config=config, covariance=covariance
    )[0]
    assert lineup.player_ids == {"a", "c"}
    assert lineup.covariance == 40


def test_robust_mode_maximizes_worst_scenario():
    scenarios = ("scenario_low", "scenario_high")
    players = [
        player("steady_a", 10, team="A", scenarios=dict(zip(scenarios, (10, 10)))),
        player("volatile", 20, team="B", scenarios=dict(zip(scenarios, (0, 30)))),
        player("steady_b", 9, team="B", scenarios=dict(zip(scenarios, (9, 9)))),
    ]
    lineup = optimize_lineups(
        players, small_ruleset(), OptimizationConfig(mode="robust")
    )[0]
    assert lineup.player_ids == {"steady_a", "steady_b"}
    assert lineup.minimum_scenario == 19


def test_multiple_lineups_respect_overlap():
    players = [
        player("a", 10, team="A"),
        player("b", 9, team="B"),
        player("c", 8, team="B"),
        player("d", 7, team="A"),
    ]
    lineups = optimize_lineups(
        players,
        small_ruleset(),
        OptimizationConfig(lineup_count=2, max_overlap=1),
    )
    assert len(lineups) == 2
    assert len(lineups[0].player_ids & lineups[1].player_ids) <= 1


def test_multiple_lineups_respect_global_exposure_cap():
    players = [
        player("a", 10, team="A"),
        player("b", 9, team="B"),
        player("c", 8, team="B"),
        player("d", 7, team="A"),
    ]
    lineups = optimize_lineups(
        players,
        small_ruleset(),
        OptimizationConfig(
            lineup_count=3,
            max_overlap=1,
            max_exposure=0.5,
        ),
    )
    counts = Counter(
        player_id for lineup in lineups for player_id in lineup.player_ids
    )
    assert max(counts.values()) <= 2


def test_player_specific_exposure_override():
    players = [
        player("a", 10, team="A"),
        player("b", 9, team="B"),
        player("c", 8, team="B"),
    ]
    lineups = optimize_lineups(
        players,
        small_ruleset(),
        OptimizationConfig(
            lineup_count=2,
            max_overlap=1,
            player_max_exposure={"a": 0.5},
        ),
    )
    assert sum("a" in lineup.player_ids for lineup in lineups) == 1


def test_locked_slot_and_excluded_player_are_enforced():
    players = [
        player("a", 10, team="A"),
        player("b", 9, team="B"),
        player("c", 8, team="B"),
        player("d", 7, team="A"),
    ]
    config = OptimizationConfig(
        locked_assignments={"S0": "c"},
        excluded_player_ids=frozenset({"a"}),
    )
    lineup = optimize_lineups(players, small_ruleset(), config)[0]
    assignments = {item.slot: item.player.player_id for item in lineup.assignments}
    assert assignments["S0"] == "c"
    assert "a" not in lineup.player_ids


def test_invalid_locked_assignment_is_rejected():
    players = [player("a", 10, team="A"), player("b", 9, team="B")]
    with pytest.raises(ValueError, match="unknown slots"):
        optimize_lineups(
            players,
            small_ruleset(),
            OptimizationConfig(locked_assignments={"NOPE": "a"}),
        )


def test_example_nfl_input_generates_legal_stacked_lineup(tmp_path):
    players = load_players(ROOT / "examples" / "nfl_players.csv")
    covariance = load_covariance(
        ROOT / "examples" / "nfl_covariance.csv", players
    )
    config = OptimizationConfig(
        mode="tournament",
        covariance_weight=0.1,
        lineup_count=2,
        max_overlap=7,
        nfl_qb_stack=1,
        nfl_bring_back=1,
        forbid_dst_vs_offense=True,
    )
    lineups = optimize_lineups(
        players, get_ruleset("nfl"), config=config, covariance=covariance
    )
    assert len(lineups) == 2
    for lineup in lineups:
        assert len(lineup.player_ids) == 9
        assert lineup.salary <= 50_000
        assert len({player.team for player in lineup.players}) >= 2
        quarterback = next(
            player for player in lineup.players if "QB" in player.positions
        )
        assert any(
            player.team == quarterback.team
            and player.positions.intersection({"WR", "TE"})
            for player in lineup.players
        )
        assert any(
            player.team == quarterback.opponent
            and player.positions.intersection({"RB", "WR", "TE"})
            for player in lineup.players
        )

    output = tmp_path / "lineups.csv"
    write_lineups(output, lineups)
    assert output.read_text().count("\n") == 19


def test_infeasible_salary_cap_has_clear_error():
    ruleset = Ruleset(
        name="impossible",
        slots=(Slot("S", frozenset({"X"})),),
        salary_cap=0,
        min_teams=1,
    )
    with pytest.raises(OptimizationError, match="could not be generated"):
        optimize_lineups([player("a", 1, salary=1)], ruleset)


@pytest.mark.parametrize(
    ("sport", "positions"),
    [
        (
            "nba",
            ["PG", "PG", "SG", "SG", "SF", "SF", "PF", "PF", "C", "C"],
        ),
        (
            "mlb",
            [
                "P",
                "P",
                "P",
                "C",
                "1B",
                "2B",
                "3B",
                "SS",
                "OF",
                "OF",
                "OF",
                "OF",
            ],
        ),
    ],
)
def test_builtin_rulesets_assign_every_slot_legally(sport, positions):
    players = [
        Player(
            player_id=f"{position}-{index}",
            name=f"{position}-{index}",
            positions=frozenset({position}),
            salary=4_000,
            team="A" if index % 2 else "B",
            opponent="B" if index % 2 else "A",
            projection=30 - index,
        )
        for index, position in enumerate(positions)
    ]
    ruleset = get_ruleset(sport)
    lineup = optimize_lineups(players, ruleset)[0]
    assert len(lineup.player_ids) == ruleset.roster_size
    for slot, assignment in zip(ruleset.slots, lineup.assignments):
        assert slot.name == assignment.slot
        assert slot.accepts(assignment.player)
