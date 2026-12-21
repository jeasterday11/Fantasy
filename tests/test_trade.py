from fantasy_optimizer.draft import DraftBoard, DraftPlayer
from fantasy_optimizer.trade import (
    analyze_trade,
    balance_trade,
    player_trade_value,
    suggest_trades,
)


def trade_player(
    player_id,
    position,
    projected,
    vor,
    rank,
    *,
    age=25,
):
    return DraftPlayer(
        player_id=player_id,
        espn_id="",
        yahoo_id="",
        name=player_id,
        position=position,
        team="NFL",
        age=age,
        years_experience=2,
        depth_chart_order=1,
        injury_status="",
        sleeper_position_rank=rank,
        projected_points=projected,
        projected_ppg=projected / 16,
        replacement_points=projected - vor,
        value_over_replacement=vor,
        overall_rank=rank,
        position_rank=rank,
        tier=max(1, rank // 12 + 1),
        data_seasons=(2025,),
    )


def trade_board():
    return DraftBoard(
        as_of="2026-07-05T12:00:00+00:00",
        scoring="half_ppr",
        league_size=4,
        latest_stat_season=2025,
        players=(
            trade_player("my_rb_star", "RB", 250, 80, 5),
            trade_player("my_rb_depth", "RB", 230, 65, 12),
            trade_player("my_wr_weak", "WR", 100, 5, 90),
            trade_player("their_wr_star", "WR", 250, 80, 6),
            trade_player("their_wr_depth", "WR", 230, 65, 13),
            trade_player("their_rb_weak", "RB", 100, 5, 91),
        ),
        sources=(),
    )


def test_trade_verdict_identifies_underpay_and_overpay():
    board = trade_board()
    favorable = analyze_trade(
        board,
        give_player_ids=["my_wr_weak"],
        receive_player_ids=["their_wr_star"],
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        partner_roster_ids=[
            "their_wr_star",
            "their_wr_depth",
            "their_rb_weak",
        ],
    )
    expensive = analyze_trade(
        board,
        give_player_ids=["my_rb_star"],
        receive_player_ids=["their_rb_weak"],
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        partner_roster_ids=[
            "their_wr_star",
            "their_wr_depth",
            "their_rb_weak",
        ],
    )

    assert favorable.verdict_tone == "positive"
    assert favorable.value_edge_percent > 0
    assert expensive.verdict_tone == "negative"
    assert expensive.value_edge_percent < 0


def test_dynasty_values_youth_more_aggressively_at_running_back():
    young = trade_player("young", "RB", 200, 50, 20, age=22)
    old = trade_player("old", "RB", 200, 50, 20, age=30)

    assert player_trade_value(
        young, league_format="dynasty"
    ) > player_trade_value(old, league_format="dynasty")


def test_trade_finder_identifies_mutual_roster_fit():
    board = trade_board()
    suggestions = suggest_trades(
        board,
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        opponent_rosters={
            "2": [
                "their_wr_star",
                "their_wr_depth",
                "their_rb_weak",
            ]
        },
        roster_targets={"RB": 1, "WR": 1},
        limit=5,
    )

    assert suggestions
    best = suggestions[0]["analysis"]
    assert best["my_roster_change"] >= 0
    assert best["partner_roster_change"] >= 0
    assert best["realism_score"] > 50
    assert "pareto_efficient" in suggestions[0]


def test_trade_analysis_includes_fairness_and_negotiation_outlook():
    analysis = analyze_trade(
        trade_board(),
        give_player_ids=["my_rb_star"],
        receive_player_ids=["their_wr_star"],
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        partner_roster_ids=[
            "their_wr_star",
            "their_wr_depth",
            "their_rb_weak",
        ],
        roster_targets={"RB": 1, "WR": 1},
    )

    assert 0 <= analysis.fairness_score <= 100
    assert analysis.negotiation_outlook in {
        "Strong mutual fit",
        "Negotiable",
        "Long shot",
    }


def test_balance_trade_finds_a_smaller_fairness_gap():
    board = trade_board()
    original = analyze_trade(
        board,
        give_player_ids=["my_wr_weak"],
        receive_player_ids=["their_wr_star"],
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        partner_roster_ids=[
            "their_wr_star",
            "their_wr_depth",
            "their_rb_weak",
        ],
        roster_targets={"RB": 1, "WR": 1},
    )
    counters = balance_trade(
        board,
        give_player_ids=["my_wr_weak"],
        receive_player_ids=["their_wr_star"],
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        partner_roster_ids=[
            "their_wr_star",
            "their_wr_depth",
            "their_rb_weak",
        ],
        roster_targets={"RB": 1, "WR": 1},
    )

    assert counters
    assert abs(
        counters[0]["analysis"]["value_edge_percent"]
    ) < abs(original.value_edge_percent)


def test_uneven_trade_accounts_for_waiver_replacement_and_roster_cut():
    original = trade_board()
    board = DraftBoard(
        as_of=original.as_of,
        scoring=original.scoring,
        league_size=original.league_size,
        latest_stat_season=original.latest_stat_season,
        players=(
            *original.players,
            trade_player("waiver_wr", "WR", 120, 12, 80),
        ),
        sources=(),
    )
    analysis = analyze_trade(
        board,
        give_player_ids=["my_rb_depth", "my_wr_weak"],
        receive_player_ids=["their_wr_star"],
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        partner_roster_ids=[
            "their_wr_star",
            "their_wr_depth",
            "their_rb_weak",
        ],
        roster_targets={"RB": 1, "WR": 1},
    )

    assert analysis.my_waiver_additions == ("waiver_wr",)
    assert analysis.partner_roster_cuts
    assert 35 <= analysis.confidence_score <= 98

    owned_elsewhere = analyze_trade(
        board,
        give_player_ids=["my_rb_depth", "my_wr_weak"],
        receive_player_ids=["their_wr_star"],
        my_roster_ids=["my_rb_star", "my_rb_depth", "my_wr_weak"],
        partner_roster_ids=[
            "their_wr_star",
            "their_wr_depth",
            "their_rb_weak",
        ],
        unavailable_player_ids=["waiver_wr"],
        roster_targets={"RB": 1, "WR": 1},
    )
    assert owned_elsewhere.my_waiver_additions == ()
