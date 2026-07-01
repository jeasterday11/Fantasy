from pathlib import Path

import numpy as np
import pytest

from fantasy_optimizer.io import load_players
from fantasy_optimizer.models import Player
from fantasy_optimizer.rules import get_ruleset
from fantasy_optimizer.simulation import (
    PayoutBand,
    _rank_and_pay,
    evaluate_contest,
    load_payouts,
    sample_field_lineups,
)


ROOT = Path(__file__).resolve().parents[1]


def scenario_player(player_id, low, high):
    return Player(
        player_id=player_id,
        name=player_id,
        positions=frozenset({"X"}),
        salary=1,
        team=player_id,
        opponent="OPP",
        projection=(low + high) / 2,
        ownership=0.2,
        scenarios={"scenario_low": low, "scenario_high": high},
    )


def test_tied_entries_split_occupied_rank_payouts():
    payouts, ranks = _rank_and_pay(
        np.array([10.0, 10.0, 5.0]),
        np.array([100.0, 50.0, 0.0]),
    )
    assert payouts.tolist() == [75.0, 75.0, 0.0]
    assert ranks.tolist() == [1.5, 1.5, 3.0]


def test_contest_evaluation_calculates_lineup_and_portfolio_roi():
    players = [
        scenario_player("a", 10, 0),
        scenario_player("b", 0, 10),
        scenario_player("c", 5, 5),
    ]
    simulation = evaluate_contest(
        user_lineups=[("a",), ("c",)],
        field_lineups=[("b",)],
        players=players,
        payout_bands=[PayoutBand(1, 1, 10), PayoutBand(2, 2, 4)],
        entry_fee=2,
    )
    first, steady = simulation.lineups
    assert first.expected_payout == 5
    assert first.expected_profit == 3
    assert first.expected_roi == 1.5
    assert steady.expected_payout == 4
    assert steady.expected_profit == 2
    assert simulation.portfolio.expected_profit == 5
    assert simulation.portfolio.profitable_scenario_probability == 0.5


def test_duplicate_entries_are_counted():
    players = [scenario_player("a", 10, 10), scenario_player("b", 5, 5)]
    simulation = evaluate_contest(
        user_lineups=[("a",)],
        field_lineups=[("a",), ("b",)],
        players=players,
        payout_bands=[PayoutBand(1, 1, 10)],
        entry_fee=1,
    )
    assert simulation.lineups[0].duplicate_entries == 1
    assert simulation.lineups[0].expected_payout == 5


def test_field_sampler_is_legal_stacked_and_reproducible():
    players = load_players(ROOT / "examples" / "nfl_players.csv")
    ruleset = get_ruleset("nfl")
    first = sample_field_lineups(
        players,
        ruleset,
        10,
        seed=42,
        stack_rate=1,
        bring_back_rate=1,
    )
    second = sample_field_lineups(
        players,
        ruleset,
        10,
        seed=42,
        stack_rate=1,
        bring_back_rate=1,
    )
    assert [lineup.player_ids for lineup in first] == [
        lineup.player_ids for lineup in second
    ]
    for lineup in first:
        assert len(lineup.player_ids) == 9
        assert lineup.salary <= 50_000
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


def test_payout_csv_validation(tmp_path):
    path = tmp_path / "payouts.csv"
    path.write_text("rank_min,rank_max,payout\n1,1,100\n2,5,10\n")
    assert load_payouts(path) == [
        PayoutBand(1, 1, 100),
        PayoutBand(2, 5, 10),
    ]

    path.write_text("rank_min,rank_max,payout\n1,2,100\n2,5,10\n")
    with pytest.raises(ValueError, match="overlapping"):
        load_payouts(path)
