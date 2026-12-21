import json
import threading
import urllib.request
from pathlib import Path

import pytest

import fantasy_optimizer.webapp as webapp
from fantasy_optimizer.league_sync import LeagueProfile
from fantasy_optimizer.webapp import (
    create_server,
    draft_recommend_request,
    draft_refresh_request,
    export_request,
    late_swap_request,
    league_connect_request,
    optimize_request,
    prepare_request,
    trade_analyze_request,
    trade_balance_request,
    trade_suggest_request,
)


ROOT = Path(__file__).resolve().parents[1]


def read_example(name):
    return (ROOT / "examples" / name).read_text()


def test_gui_business_workflow_prepare_optimize_and_export():
    prepared = prepare_request(
        {
            "sport": "nfl",
            "player_pool_csv": read_example("nfl_players.csv"),
            "projections_csv": read_example("projection_feed.csv"),
        }
    )
    assert prepared["validation"]["feasible"]
    assert prepared["merge"]["matched_count"] == 22

    optimized = optimize_request(
        {
            "sport": "nfl",
            "players_csv": prepared["players_csv"],
            "mode": "projection",
            "lineups": 2,
            "max_overlap": 7,
            "nfl_qb_stack": 1,
        }
    )
    assert len(optimized["lineups"]) == 2
    assert "lineup,slot,id" in optimized["lineups_csv"]

    exported = export_request(
        {
            "sport": "nfl",
            "players_csv": prepared["players_csv"],
            "lineups_csv": optimized["lineups_csv"],
            "entry_template_csv": read_example("dk_entries_template.csv"),
        }
    )
    assert "Entry ID,Contest Name" in exported["upload_csv"]
    assert "1001,Example Contest" in exported["upload_csv"]


def test_gui_late_swap_preserves_a_rostered_lock():
    players_csv = read_example("nfl_players.csv")
    optimized = optimize_request(
        {
            "sport": "nfl",
            "players_csv": players_csv,
            "mode": "projection",
            "lineups": 1,
        }
    )
    quarterback = next(
        assignment
        for assignment in optimized["lineups"][0]["assignments"]
        if assignment["slot"] == "QB"
    )
    updates = (
        "id,status,projection_multiplier,projection_delta,"
        "ownership_multiplier,event_time,note\n"
        f"{quarterback['id']},locked,1,0,1,2026-01-01T13:00:00Z,start\n"
    )
    swapped = late_swap_request(
        {
            "sport": "nfl",
            "players_csv": players_csv,
            "lineups_csv": optimized["lineups_csv"],
            "updates_csv": updates,
            "mode": "projection",
        }
    )
    swapped_qb = next(
        assignment
        for assignment in swapped["lineups"][0]["assignments"]
        if assignment["slot"] == "QB"
    )
    assert swapped_qb["id"] == quarterback["id"]
    assert swapped["locked_counts"] == [1]


def test_gui_optimizes_a_player_pool():
    optimized = optimize_request(
        {
            "sport": "nfl",
            "players_csv": read_example("nfl_players.csv"),
            "mode": "projection",
            "lineups": 1,
        }
    )
    lineup = optimized["lineups"][0]
    assert lineup["projection"] > 0
    assert len(lineup["assignments"]) == 9


def test_gui_assets_include_regular_draft_autopick_controls():
    html = (ROOT / "fantasy_optimizer" / "static" / "index.html").read_text()
    javascript = (
        ROOT / "fantasy_optimizer" / "static" / "app.js"
    ).read_text()
    assert 'id="draft-auto-button"' in html
    assert 'id="draft-sim-button"' in html
    assert 'id="draft-sync-button"' in html
    assert 'id="draft-pick-history"' in html
    assert 'id="draft-grid"' in html
    assert 'id="draft-team-view"' in html
    assert 'id="trade-analyze-button"' in html
    assert 'id="trade-balance-button"' in html
    assert 'id="trade-suggest-button"' in html
    assert "async function autoPickBest()" in javascript
    assert "async function simulateToMyPick()" in javascript
    assert "async function syncConnectedDraft()" in javascript
    assert "rosterForDraftSlot(onClock)" in javascript
    assert "function renderDraftGrid()" in javascript
    assert "function renderDraftTeamRoster()" in javascript
    assert "league_rosters: leagueRosters" in javascript
    assert "player.availability_next_pick" in javascript
    assert "async function analyzeSelectedTrade()" in javascript
    assert "async function balanceSelectedTrade()" in javascript
    assert "async function findRealisticTrades()" in javascript


def test_league_connection_api_does_not_return_credentials(monkeypatch):
    profile = LeagueProfile(
        provider="sleeper",
        league_id="123",
        name="Test League",
        season=2026,
        league_size=12,
        scoring="half_ppr",
        reception_points=0.5,
        draft_type="snake",
        draft_type_label="Snake",
        draft_slot=4,
        team_name="My Team",
        roster_positions=("QB", "RB", "WR"),
        roster_targets={"QB": 1, "RB": 1, "WR": 1},
    )
    monkeypatch.setattr(
        webapp,
        "connect_sleeper",
        lambda username, season: [profile],
    )
    result = league_connect_request(
        {
            "provider": "sleeper",
            "username": "private-user",
            "season": 2026,
        }
    )

    assert result["credentials_stored"] is False
    assert result["leagues"][0]["draft_slot"] == 4
    assert "private-user" not in json.dumps(result)


def test_trade_analysis_and_suggestion_api():
    from test_trade import trade_board

    board = trade_board()
    webapp._DRAFT_BOARDS[("half_ppr", 4)] = board
    common = {
        "scoring": "half_ppr",
        "league_size": 4,
        "league_format": "redraft",
        "my_roster_ids": [
            "my_rb_star",
            "my_rb_depth",
            "my_wr_weak",
        ],
    }
    analysis = trade_analyze_request(
        {
            **common,
            "partner_roster_ids": [
                "their_wr_star",
                "their_wr_depth",
                "their_rb_weak",
            ],
            "give_player_ids": ["my_rb_star"],
            "receive_player_ids": ["their_wr_star"],
        }
    )
    suggestions = trade_suggest_request(
        {
            **common,
            "opponent_rosters": {
                "2": [
                    "their_wr_star",
                    "their_wr_depth",
                    "their_rb_weak",
                ]
            },
            "roster_targets": {"RB": 1, "WR": 1},
        }
    )
    counters = trade_balance_request(
        {
            **common,
            "partner_roster_ids": [
                "their_wr_star",
                "their_wr_depth",
                "their_rb_weak",
            ],
            "give_player_ids": ["my_wr_weak"],
            "receive_player_ids": ["their_wr_star"],
            "roster_targets": {"RB": 1, "WR": 1},
        }
    )

    assert analysis["verdict"]
    assert analysis["fairness_score"] >= 0
    assert analysis["confidence_score"] >= 35
    assert "my_risk_change" in analysis
    assert suggestions["suggestions"]
    assert "pareto_efficient" in suggestions["suggestions"][0]
    assert counters["counteroffers"]


def test_local_server_serves_health_and_gui():
    try:
        server = create_server(port=0)
    except PermissionError:
        pytest.skip("environment forbids binding a localhost test socket")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with urllib.request.urlopen(f"{base}/api/health") as response:
            health = json.loads(response.read())
        assert health == {"status": "ok", "local": True}
        with urllib.request.urlopen(base) as response:
            html = response.read().decode()
        assert "Fantasy Optimizer" in html
        assert "Prepare your slate" in html
        assert "Draft with today’s player data" in html
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_draft_api_refreshes_and_recommends_without_live_network(monkeypatch):
    from test_draft import sample_players, sample_stats

    monkeypatch.setattr(
        webapp,
        "fetch_current_draft_data",
        lambda force=False: (
            sample_players(),
            sample_stats(),
            "2026-07-04T12:00:00+00:00",
        ),
    )
    webapp._DRAFT_BOARDS.clear()
    board = draft_refresh_request(
        {"scoring": "ppr", "league_size": 4}
    )
    advice = draft_recommend_request(
        {
            "scoring": "ppr",
            "league_size": 4,
            "draft_type": "snake",
            "draft_slot": 1,
            "current_pick": 1,
            "drafted_player_ids": [],
            "my_player_ids": [],
        }
    )

    assert board["as_of"] == "2026-07-04T12:00:00+00:00"
    assert board["players"]
    assert advice["recommendations"]
    assert "wait_cost" in advice["recommendations"][0]
    assert "availability_next_pick" in advice["recommendations"][0]
