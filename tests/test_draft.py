import json

from fantasy_optimizer.draft import (
    build_draft_board,
    draft_slot_for_pick,
    fetch_current_draft_data,
    recommend_draft_picks,
    upcoming_picks,
)


def sample_players():
    return {
        "qb1": {
            "player_id": "qb1",
            "espn_id": 101,
            "yahoo_id": 201,
            "full_name": "Ace Quarterback",
            "position": "QB",
            "team": "BUF",
            "active": True,
            "search_rank": 1,
            "depth_chart_order": 1,
        },
        "rb1": {
            "player_id": "rb1",
            "full_name": "Prime Runner",
            "position": "RB",
            "team": "ATL",
            "active": True,
            "search_rank": 1,
            "depth_chart_order": 1,
        },
        "rb2": {
            "player_id": "rb2",
            "full_name": "Second Runner",
            "position": "RB",
            "team": "SEA",
            "active": True,
            "search_rank": 2,
            "depth_chart_order": 1,
        },
        "wr1": {
            "player_id": "wr1",
            "full_name": "Volume Receiver",
            "position": "WR",
            "team": "MIN",
            "active": True,
            "search_rank": 1,
            "depth_chart_order": 1,
        },
        "wr2": {
            "player_id": "wr2",
            "full_name": "Injured Receiver",
            "position": "WR",
            "team": "NYJ",
            "active": True,
            "search_rank": 2,
            "depth_chart_order": 1,
            "injury_status": "Out",
        },
        "te1": {
            "player_id": "te1",
            "full_name": "Top Tight End",
            "position": "TE",
            "team": "DET",
            "active": True,
            "search_rank": 1,
            "depth_chart_order": 1,
        },
    }


def sample_stats():
    return {
        2025: [
            {
                "player_display_name": "Ace Quarterback",
                "games": "17",
                "passing_yards": "4500",
                "passing_tds": "35",
                "interceptions": "10",
                "rushing_yards": "500",
                "rushing_tds": "6",
            },
            {
                "player_display_name": "Prime Runner",
                "games": "17",
                "rushing_yards": "1500",
                "rushing_tds": "14",
                "receptions": "70",
                "receiving_yards": "600",
                "receiving_tds": "4",
            },
            {
                "player_display_name": "Second Runner",
                "games": "17",
                "rushing_yards": "900",
                "rushing_tds": "7",
                "receptions": "35",
                "receiving_yards": "250",
                "receiving_tds": "1",
            },
            {
                "player_display_name": "Volume Receiver",
                "games": "17",
                "receptions": "110",
                "receiving_yards": "1400",
                "receiving_tds": "10",
            },
            {
                "player_display_name": "Injured Receiver",
                "games": "17",
                "receptions": "110",
                "receiving_yards": "1400",
                "receiving_tds": "10",
            },
            {
                "player_display_name": "Top Tight End",
                "games": "17",
                "receptions": "90",
                "receiving_yards": "1000",
                "receiving_tds": "8",
            },
        ]
    }


def test_scoring_and_current_availability_change_the_board():
    standard = build_draft_board(
        sample_players(), sample_stats(), scoring="standard", league_size=4
    )
    ppr = build_draft_board(
        sample_players(), sample_stats(), scoring="ppr", league_size=4
    )
    standard_by_id = {player.player_id: player for player in standard.players}
    ppr_by_id = {player.player_id: player for player in ppr.players}

    assert ppr_by_id["wr1"].projected_points > standard_by_id["wr1"].projected_points
    assert ppr_by_id["wr1"].projected_points > ppr_by_id["wr2"].projected_points
    assert ppr_by_id["wr1"].data_seasons == (2025,)
    assert ppr_by_id["qb1"].espn_id == "101"
    assert ppr_by_id["qb1"].yahoo_id == "201"


def test_current_data_loader_uses_daily_local_cache(tmp_path):
    (tmp_path / "sleeper-nfl-players.json").write_text(
        json.dumps(sample_players())
    )
    rows = sample_stats()[2025]
    columns = sorted({key for row in rows for key in row})
    csv_text = ",".join(columns) + "\n"
    csv_text += "\n".join(
        ",".join(str(row.get(column, "")) for column in columns)
        for row in rows
    )
    (tmp_path / "nflverse-player-stats-2025.csv").write_text(csv_text)

    sleeper, stats, fetched_at = fetch_current_draft_data(
        cache_dir=tmp_path, seasons=[2025]
    )

    assert sleeper["qb1"]["full_name"] == "Ace Quarterback"
    assert stats[2025][0]
    assert fetched_at


def test_snake_and_linear_pick_math():
    assert upcoming_picks(3, 12, 1, "snake") == (3, 22, 27, 46)
    assert draft_slot_for_pick(22, 12, "snake") == 3
    assert draft_slot_for_pick(15, 12, "linear") == 3


def test_recommendations_track_drafted_players_and_roster_needs():
    board = build_draft_board(
        sample_players(), sample_stats(), scoring="half_ppr", league_size=4
    )
    first = recommend_draft_picks(
        board,
        draft_type="snake",
        draft_slot=1,
        current_pick=1,
        recommendation_count=6,
    )
    taken = first.recommendations[0].player_id
    second = recommend_draft_picks(
        board,
        draft_type="snake",
        draft_slot=1,
        current_pick=2,
        drafted_player_ids=[taken],
        my_player_ids=[taken],
        recommendation_count=6,
    )

    assert taken not in {player.player_id for player in second.recommendations}
    assert second.current_round == 1
    assert second.on_clock_slot == 2
    assert second.your_upcoming_picks[:2] == (8, 9)


def test_recommendations_price_the_cost_of_waiting_until_next_turn():
    board = build_draft_board(
        sample_players(), sample_stats(), scoring="half_ppr", league_size=4
    )
    long_wait = recommend_draft_picks(
        board,
        draft_type="snake",
        draft_slot=1,
        current_pick=1,
        league_rosters={"1": [], "2": [], "3": [], "4": []},
        recommendation_count=6,
    )
    short_wait = recommend_draft_picks(
        board,
        draft_type="snake",
        draft_slot=4,
        current_pick=4,
        league_rosters={"1": [], "2": [], "3": [], "4": []},
        recommendation_count=6,
    )
    long_by_id = {
        player.player_id: player for player in long_wait.recommendations
    }
    short_by_id = {
        player.player_id: player for player in short_wait.recommendations
    }
    shared_id = next(iter(set(long_by_id) & set(short_by_id)))

    assert (
        long_by_id[shared_id].availability_next_pick
        < short_by_id[shared_id].availability_next_pick
    )
    assert long_by_id[shared_id].wait_cost >= 0
    assert 40 <= long_by_id[shared_id].confidence_score <= 98
    assert long_by_id[shared_id].decision_label in {
        "TAKE NOW",
        "CAN WAIT",
        "ROSTER FIT",
        "BEST VALUE",
    }
