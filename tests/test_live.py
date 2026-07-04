from pathlib import Path

import pytest

from fantasy_optimizer.io import load_players
from fantasy_optimizer.live import (
    PlayerUpdate,
    apply_player_updates,
    late_swap_lineups,
    load_player_updates,
    write_adjusted_players,
    write_live_audit,
)
from fantasy_optimizer.models import OptimizationConfig, Player, Ruleset, Slot


def make_player(player_id, projection, team):
    return Player(
        player_id=player_id,
        name=player_id,
        positions=frozenset({"X"}),
        salary=1,
        team=team,
        opponent="Z",
        projection=projection,
        ownership=0.2,
        scenarios={"scenario_1": projection - 1, "scenario_2": projection + 1},
    )


def test_live_updates_adjust_projection_scenarios_and_status():
    players = [make_player("a", 10, "A"), make_player("b", 9, "B")]
    live = apply_player_updates(
        players,
        [
            PlayerUpdate(
                "a",
                "limited",
                projection_multiplier=0.5,
                projection_delta=1,
                ownership_multiplier=0.5,
                note="limited",
            ),
            PlayerUpdate("b", "out"),
        ],
    )
    adjusted = {player.player_id: player for player in live.players}
    assert adjusted["a"].projection == 6
    assert adjusted["a"].scenarios == {"scenario_1": 5.5, "scenario_2": 6.5}
    assert adjusted["a"].ownership == 0.1
    assert live.excluded_player_ids == {"b"}
    assert live.audits[0].update_count == 1


def test_late_swap_preserves_locked_slot_and_excludes_unrostered_starts():
    players = [
        make_player("a", 10, "A"),
        make_player("b", 9, "B"),
        make_player("c", 20, "C"),
        make_player("d", 8, "D"),
    ]
    live = apply_player_updates(
        players,
        [
            PlayerUpdate("a", "locked"),
            PlayerUpdate("b", "out"),
            PlayerUpdate("c", "locked"),
        ],
    )
    ruleset = Ruleset(
        name="test",
        slots=(
            Slot("S0", frozenset({"X"})),
            Slot("S1", frozenset({"X"})),
        ),
        salary_cap=100,
        min_teams=1,
    )
    result = late_swap_lineups(
        live,
        ruleset,
        [{"S0": "a", "S1": "b"}],
        OptimizationConfig(),
    )
    assignments = {
        item.slot: item.player.player_id for item in result.lineups[0].assignments
    }
    assert assignments == {"S0": "a", "S1": "d"}
    assert result.locked_counts == (1,)
    assert result.changed_counts == (1,)


def test_update_files_and_adjusted_outputs_are_auditable(tmp_path: Path):
    updates_path = tmp_path / "updates.csv"
    updates_path.write_text(
        "id,status,projection_multiplier,projection_delta,"
        "ownership_multiplier,event_time,note\n"
        "a,questionable,0.9,1,0.8,2026-01-01T12:00:00Z,news\n"
    )
    updates = load_player_updates(updates_path)
    live = apply_player_updates([make_player("a", 10, "A")], updates)
    audit = tmp_path / "audit.csv"
    adjusted = tmp_path / "adjusted.csv"
    write_live_audit(audit, live)
    write_adjusted_players(adjusted, live.players)
    assert "questionable" in audit.read_text()
    reloaded = load_players(adjusted)
    assert reloaded[0].projection == 10
    assert reloaded[0].ownership == pytest.approx(0.16)
