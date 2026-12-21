import fantasy_optimizer.league_sync as league_sync
from fantasy_optimizer.league_sync import (
    connect_espn,
    connect_sleeper,
    connect_yahoo,
    parse_espn_profile,
)


def test_sleeper_connection_discovers_and_normalizes_leagues(monkeypatch):
    def fake_request(url, **_kwargs):
        if url.endswith("/user/user-1/leagues/nfl/2026"):
            return [
                {
                    "league_id": "league-1",
                    "draft_id": "draft-1",
                    "previous_league_id": "old-renewed",
                    "name": "Home League",
                    "season": "2026",
                    "total_rosters": 12,
                    "scoring_settings": {"rec": 0.5},
                    "roster_positions": [
                        "QB",
                        "RB",
                        "RB",
                        "WR",
                        "WR",
                        "TE",
                        "FLEX",
                        "BN",
                    ],
                }
            ]
        if url.endswith("/user/user-1/leagues/nfl/2025"):
            return [
                {
                    "league_id": "old-renewed",
                    "name": "Home League 2025",
                    "season": "2025",
                    "total_rosters": 12,
                    "scoring_settings": {"rec": 0.5},
                    "roster_positions": ["QB", "RB", "WR"],
                },
                {
                    "league_id": "unrenewed",
                    "name": "Work League",
                    "season": "2025",
                    "total_rosters": 10,
                    "scoring_settings": {"rec": 1},
                    "roster_positions": ["QB", "RB", "WR", "FLEX"],
                },
            ]
        if url.endswith("/user/tester"):
            return {
                "user_id": "user-1",
                "username": "tester",
                "display_name": "Tester",
            }
        if url.endswith("/draft/draft-1"):
            return {
                "type": "snake",
                "slot_to_roster_id": {"3": 7},
            }
        if url.endswith("/draft/draft-1/picks"):
            return [
                {
                    "player_id": "player-1",
                    "pick_no": 3,
                    "draft_slot": 3,
                    "roster_id": 7,
                    "picked_by": "user-1",
                }
            ]
        if url.endswith("/league/league-1/rosters"):
            return [{"owner_id": "user-1", "roster_id": 7}]
        if url.endswith("/league/unrenewed/rosters"):
            return [{"owner_id": "user-1", "roster_id": 3}]
        raise AssertionError(url)

    monkeypatch.setattr(league_sync, "_request", fake_request)
    profiles = connect_sleeper("tester", 2026)
    profile = profiles[0]

    assert [item.name for item in profiles] == ["Home League", "Work League"]
    assert profile.name == "Home League"
    assert profile.scoring == "half_ppr"
    assert profile.league_size == 12
    assert profile.draft_slot == 3
    assert profile.roster_targets == {
        "QB": 1,
        "RB": 2,
        "WR": 2,
        "TE": 1,
        "FLEX": 1,
    }
    assert profile.draft_picks[0]["provider_player_id"] == "player-1"
    assert profile.draft_picks[0]["is_mine"]


def test_espn_profile_uses_cookie_owner_and_custom_settings():
    profile = parse_espn_profile(
        {
            "id": 123,
            "seasonId": 2026,
            "settings": {
                "name": "ESPN Friends",
                "size": 10,
                "scoringSettings": {
                    "scoringItems": [{"statId": 53, "points": 1}]
                },
                "rosterSettings": {
                    "lineupSlotCounts": {
                        "0": 1,
                        "2": 2,
                        "4": 2,
                        "6": 1,
                        "23": 1,
                        "20": 6,
                    }
                },
                "draftSettings": {
                    "type": "SNAKE",
                    "pickOrder": [2, 4, 7],
                },
            },
            "teams": [
                {
                    "id": 4,
                    "owners": ["{ABC-123}"],
                    "name": "Cookie Monsters",
                }
            ],
            "draftDetail": {
                "picks": [
                    {
                        "playerId": 999,
                        "overallPickNumber": 2,
                        "roundPickNumber": 2,
                        "teamId": 4,
                    }
                ]
            },
        },
        season=2026,
        swid="{ABC-123}",
    )

    assert profile.scoring == "ppr"
    assert profile.draft_slot == 2
    assert profile.team_name == "Cookie Monsters"
    assert profile.roster_targets["FLEX"] == 1
    assert profile.draft_picks[0]["provider_player_id"] == "999"
    assert profile.draft_picks[0]["is_mine"]


def test_espn_connects_multiple_ids_and_falls_back_for_unrenewed(monkeypatch):
    def fake_request(url, **_kwargs):
        if "/2026/" in url and "/222?" in url:
            raise OSError("not renewed")
        league_id = 111 if "/111?" in url else 222
        season = 2026 if "/2026/" in url else 2025
        return {
            "id": league_id,
            "seasonId": season,
            "settings": {
                "name": f"League {league_id}",
                "size": 10,
                "rosterSettings": {"lineupSlotCounts": {"0": 1}},
                "draftSettings": {"type": "SNAKE"},
            },
            "teams": [],
        }

    monkeypatch.setattr(league_sync, "_request", fake_request)
    profiles = connect_espn("111, 222", 2026)

    assert [(item.league_id, item.season) for item in profiles] == [
        ("111", 2026),
        ("222", 2025),
    ]


def test_yahoo_oauth_connection_parses_league_settings(monkeypatch):
    leagues_xml = b"""
    <fantasy_content>
      <users><user><games><game><leagues><league>
        <league_key>449.l.100</league_key>
        <league_id>100</league_id>
        <name>Yahoo Family</name>
        <season>2026</season>
        <num_teams>10</num_teams>
        <renew>448_90</renew>
      </league></leagues></game></games></user></users>
      <league>
        <league_key>448.l.90</league_key>
        <league_id>90</league_id>
        <name>Yahoo Family 2025</name>
        <season>2025</season>
        <num_teams>10</num_teams>
      </league>
    </fantasy_content>
    """
    teams_xml = b"""
    <fantasy_content><team>
      <team_key>449.l.100.t.5</team_key>
      <name>Local Team</name>
      <draft_position>6</draft_position>
    </team></fantasy_content>
    """
    settings_xml = b"""
    <fantasy_content><league><settings>
      <draft_type>live</draft_type>
      <is_auction_draft>0</is_auction_draft>
      <roster_positions>
        <roster_position><position>QB</position></roster_position>
        <roster_position><position>RB</position></roster_position>
        <roster_position><position>WR</position></roster_position>
        <roster_position><position>W/R/T</position></roster_position>
      </roster_positions>
      <stat_modifiers><stats><stat>
        <stat_id>11</stat_id><value>0.5</value>
      </stat></stats></stat_modifiers>
    </settings></league></fantasy_content>
    """
    draft_xml = b"""
    <fantasy_content><league><draft_results><draft_result>
      <pick>6</pick><round>1</round>
      <team_key>449.l.100.t.5</team_key>
      <player_key>449.p.777</player_key>
    </draft_result></draft_results></league></fantasy_content>
    """

    def fake_request(url, **_kwargs):
        if url.endswith("/teams"):
            return teams_xml
        if url.endswith("/draftresults"):
            return draft_xml
        if "/league/" in url:
            return settings_xml
        return leagues_xml

    monkeypatch.setattr(league_sync, "_request", fake_request)
    profiles = connect_yahoo("oauth-token", 2026)
    profile = profiles[0]

    assert len(profiles) == 1
    assert profile.name == "Yahoo Family"
    assert profile.scoring == "half_ppr"
    assert profile.draft_slot == 6
    assert profile.team_name == "Local Team"
    assert profile.roster_targets["FLEX"] == 1
    assert profile.draft_picks[0]["provider_player_id"] == "777"
    assert profile.draft_picks[0]["is_mine"]
