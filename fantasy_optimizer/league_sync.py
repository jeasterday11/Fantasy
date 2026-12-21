"""Read-only fantasy league settings connectors."""

import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple


SLEEPER_API = "https://api.sleeper.app/v1"
ESPN_API = (
    "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/"
    "seasons/{season}/segments/0/leagues/{league_id}"
)
YAHOO_API = "https://fantasysports.yahooapis.com/fantasy/v2"


@dataclass(frozen=True)
class LeagueProfile:
    provider: str
    league_id: str
    name: str
    season: int
    league_size: int
    scoring: str
    reception_points: float
    draft_type: str
    draft_type_label: str
    draft_slot: Optional[int]
    team_name: str
    roster_positions: Tuple[str, ...]
    roster_targets: Mapping[str, int]
    warnings: Tuple[str, ...] = ()
    draft_picks: Tuple[Mapping[str, object], ...] = ()


def profile_to_dict(profile: LeagueProfile) -> Dict:
    result = asdict(profile)
    result["roster_positions"] = list(profile.roster_positions)
    result["roster_targets"] = dict(profile.roster_targets)
    result["warnings"] = list(profile.warnings)
    result["draft_picks"] = [dict(pick) for pick in profile.draft_picks]
    return result


def _request(
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    expect_json: bool = True,
):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "FantasyOptimizerLocal/1.0",
            **dict(headers or {}),
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        content = response.read()
    if expect_json:
        return json.loads(content)
    return content


def _scoring(reception_points: float) -> str:
    if reception_points >= 0.75:
        return "ppr"
    if reception_points >= 0.25:
        return "half_ppr"
    return "standard"


def _draft_type(value: str, *, auction: bool = False) -> Tuple[str, str, Tuple[str, ...]]:
    normalized = str(value or "").lower()
    if auction or normalized == "auction":
        return (
            "snake",
            "Auction",
            ("Auction draft detected; pick-order tools use snake mode as a fallback.",),
        )
    if normalized in {"linear", "standard"}:
        return "linear", "Linear", ()
    return "snake", "Snake", ()


def _roster_details(positions: Sequence[str]) -> Tuple[Tuple[str, ...], Dict[str, int]]:
    cleaned = tuple(str(position).upper() for position in positions if position)
    targets: Dict[str, int] = {}
    aliases = {"D/ST": "DEF", "DST": "DEF", "W/R/T": "FLEX", "W/R": "FLEX"}
    ignored = {"BN", "BENCH", "IR", "IR+", "NA", "TAXI"}
    for raw in cleaned:
        position = aliases.get(raw, raw)
        if position in ignored:
            continue
        if position in {"QB", "RB", "WR", "TE", "K", "DEF", "FLEX", "SUPER_FLEX"}:
            targets[position] = targets.get(position, 0) + 1
    return cleaned, targets


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def connect_sleeper(username: str, season: int) -> List[LeagueProfile]:
    username = username.strip()
    if not username:
        raise ValueError("Sleeper username is required")
    user = _request(f"{SLEEPER_API}/user/{urllib.parse.quote(username)}")
    if not user or not user.get("user_id"):
        raise ValueError("Sleeper user was not found")
    user_id = str(user["user_id"])
    current_leagues = _request(
        f"{SLEEPER_API}/user/{user_id}/leagues/nfl/{season}"
    ) or []
    try:
        previous_leagues = _request(
            f"{SLEEPER_API}/user/{user_id}/leagues/nfl/{season - 1}"
        ) or []
    except Exception:
        previous_leagues = []
    renewed_previous_ids = {
        str(league.get("previous_league_id"))
        for league in current_leagues
        if league.get("previous_league_id")
    }
    current_ids = {
        str(league.get("league_id"))
        for league in current_leagues
        if league.get("league_id")
    }
    unrenewed_previous = [
        league
        for league in previous_leagues
        if str(league.get("league_id")) not in renewed_previous_ids
        and str(league.get("league_id")) not in current_ids
    ]
    leagues = [*current_leagues, *unrenewed_previous]
    profiles = []
    for league in leagues or []:
        league_id = str(league.get("league_id") or "")
        draft = {}
        draft_id = league.get("draft_id")
        if draft_id:
            try:
                draft = _request(f"{SLEEPER_API}/draft/{draft_id}")
            except Exception:
                draft = {}
        rosters = []
        try:
            rosters = _request(f"{SLEEPER_API}/league/{league_id}/rosters")
        except Exception:
            pass
        roster_id = next(
            (
                _safe_int(roster.get("roster_id"))
                for roster in rosters or []
                if str(roster.get("owner_id") or "") == user_id
            ),
            0,
        )
        slot_to_roster = (draft.get("slot_to_roster_id") or {})
        draft_slot = _safe_int((draft.get("draft_order") or {}).get(user_id)) or next(
            (
                _safe_int(slot)
                for slot, candidate in slot_to_roster.items()
                if _safe_int(candidate) == roster_id
            ),
            None,
        )
        draft_picks = []
        if draft_id:
            try:
                raw_picks = _request(f"{SLEEPER_API}/draft/{draft_id}/picks")
            except Exception:
                raw_picks = []
            for pick in raw_picks or []:
                player_id = pick.get("player_id")
                if player_id is None:
                    continue
                pick_roster_id = _safe_int(pick.get("roster_id"))
                draft_picks.append(
                    {
                        "provider_player_id": str(player_id),
                        "pick_no": _safe_int(pick.get("pick_no")),
                        "draft_slot": _safe_int(pick.get("draft_slot")),
                        "is_mine": (
                            pick_roster_id == roster_id
                            or str(pick.get("picked_by") or "") == user_id
                        ),
                    }
                )
        positions, targets = _roster_details(league.get("roster_positions") or [])
        reception_points = float((league.get("scoring_settings") or {}).get("rec", 0))
        draft_type, draft_label, warnings = _draft_type(draft.get("type", "snake"))
        profiles.append(
            LeagueProfile(
                provider="sleeper",
                league_id=league_id,
                name=str(league.get("name") or f"Sleeper {league_id}"),
                season=_safe_int(league.get("season"), season),
                league_size=_safe_int(league.get("total_rosters"), 12),
                scoring=_scoring(reception_points),
                reception_points=reception_points,
                draft_type=draft_type,
                draft_type_label=draft_label,
                draft_slot=draft_slot,
                team_name=str(user.get("display_name") or user.get("username") or username),
                roster_positions=positions,
                roster_targets=targets,
                warnings=warnings,
                draft_picks=tuple(draft_picks),
            )
        )
    return profiles


ESPN_SLOT_NAMES = {
    "0": "QB",
    "2": "RB",
    "4": "WR",
    "6": "TE",
    "7": "SUPER_FLEX",
    "16": "D/ST",
    "17": "K",
    "20": "BN",
    "21": "IR",
    "23": "FLEX",
}


def parse_espn_profile(
    data: Mapping,
    *,
    season: int,
    swid: str = "",
    team_id: Optional[int] = None,
) -> LeagueProfile:
    settings = data.get("settings") or {}
    scoring_settings = settings.get("scoringSettings") or {}
    reception_points = 0.0
    for item in scoring_settings.get("scoringItems") or []:
        if _safe_int(item.get("statId")) == 53:
            reception_points = float(item.get("points") or 0)
            break
    roster_counts = (settings.get("rosterSettings") or {}).get(
        "lineupSlotCounts"
    ) or {}
    positions = []
    for slot_id, count in roster_counts.items():
        position = ESPN_SLOT_NAMES.get(str(slot_id))
        if position:
            positions.extend([position] * _safe_int(count))
    roster_positions, targets = _roster_details(positions)
    draft_settings = settings.get("draftSettings") or {}
    draft_type, draft_label, warnings = _draft_type(
        draft_settings.get("type", "snake"),
        auction=bool(draft_settings.get("auctionBudget")),
    )
    warnings = (
        *warnings,
        "ESPN draft results may not refresh until ESPN publishes draft details.",
    )
    normalized_swid = swid.strip().strip("{}").lower()
    selected_team = None
    for team in data.get("teams") or []:
        owners = [
            str(owner).strip().strip("{}").lower()
            for owner in (
                team.get("owners")
                or [team.get("primaryOwner")]
            )
            if owner
        ]
        if team_id and _safe_int(team.get("id")) == team_id:
            selected_team = team
            break
        if normalized_swid and normalized_swid in owners:
            selected_team = team
            break
    pick_order = draft_settings.get("pickOrder") or []
    selected_team_id = _safe_int((selected_team or {}).get("id"))
    draft_slot = next(
        (
            index
            for index, candidate in enumerate(pick_order, start=1)
            if _safe_int(candidate) == selected_team_id
        ),
        None,
    )
    team_name = ""
    if selected_team:
        team_name = str(
            selected_team.get("name")
            or " ".join(
                part
                for part in (
                    selected_team.get("location"),
                    selected_team.get("nickname"),
                )
                if part
            )
        )
    team_slots = {
        _safe_int(candidate): index
        for index, candidate in enumerate(pick_order, start=1)
    }
    draft_picks = []
    for pick in (data.get("draftDetail") or {}).get("picks") or []:
        player_id = pick.get("playerId")
        if player_id is None:
            continue
        pick_team_id = _safe_int(pick.get("teamId"))
        draft_picks.append(
            {
                "provider_player_id": str(player_id),
                "pick_no": _safe_int(pick.get("overallPickNumber")),
                "draft_slot": team_slots.get(
                    pick_team_id,
                    _safe_int(pick.get("roundPickNumber")),
                ),
                "is_mine": bool(
                    selected_team_id and pick_team_id == selected_team_id
                ),
            }
        )
    return LeagueProfile(
        provider="espn",
        league_id=str(data.get("id") or ""),
        name=str(settings.get("name") or f"ESPN {data.get('id', '')}"),
        season=_safe_int(data.get("seasonId"), season),
        league_size=_safe_int(settings.get("size"), len(data.get("teams") or []) or 12),
        scoring=_scoring(reception_points),
        reception_points=reception_points,
        draft_type=draft_type,
        draft_type_label=draft_label,
        draft_slot=draft_slot,
        team_name=team_name,
        roster_positions=roster_positions,
        roster_targets=targets,
        warnings=warnings,
        draft_picks=tuple(draft_picks),
    )


def _clean_secret(value: str, label: str) -> str:
    if "\r" in value or "\n" in value:
        raise ValueError(f"{label} contains invalid characters")
    return value.strip()


def connect_espn(
    league_id: str,
    season: int,
    *,
    espn_s2: str = "",
    swid: str = "",
    team_id: Optional[int] = None,
) -> List[LeagueProfile]:
    league_ids = list(
        dict.fromkeys(
            item
            for item in re.split(r"[\s,;]+", league_id.strip())
            if item
        )
    )
    if not league_ids or any(not item.isdigit() for item in league_ids):
        raise ValueError("ESPN league IDs must be numeric and comma-separated")
    espn_s2 = _clean_secret(espn_s2, "espn_s2")
    swid = _clean_secret(swid, "SWID")
    headers = {}
    if espn_s2 or swid:
        headers["Cookie"] = f"espn_s2={espn_s2}; SWID={swid}"
    profiles = []
    failures = []
    for candidate_id in league_ids:
        connected = False
        for candidate_season in (season, season - 1):
            url = ESPN_API.format(
                season=candidate_season,
                league_id=candidate_id,
            )
            url += "?view=mSettings&view=mTeam&view=mDraftDetail"
            try:
                data = _request(url, headers=headers)
            except Exception as exc:
                failures.append(
                    f"{candidate_id}/{candidate_season}: {exc}"
                )
                continue
            profiles.append(
                parse_espn_profile(
                    data,
                    season=candidate_season,
                    swid=swid,
                    team_id=team_id,
                )
            )
            connected = True
            break
        if not connected:
            continue
    if not profiles:
        raise ValueError(
            "No ESPN leagues could be loaded. " + "; ".join(failures)
        )
    return profiles


def _local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _child_text(element: ET.Element, name: str, default: str = "") -> str:
    for child in element:
        if _local_name(child) == name:
            return (child.text or default).strip()
    return default


def _descendants(element: ET.Element, name: str):
    return [item for item in element.iter() if _local_name(item) == name]


def _yahoo_league_elements(content: bytes) -> Sequence[ET.Element]:
    root = ET.fromstring(content)
    return _descendants(root, "league")


def _yahoo_user_teams(
    token: str,
    seasons: Sequence[int],
) -> Mapping[str, Mapping[str, str]]:
    teams = {}
    for season in seasons:
        content = _request(
            f"{YAHOO_API}/users;use_login=1/games;"
            f"game_codes=nfl;seasons={season}/teams",
            headers={"Authorization": f"Bearer {token}"},
            expect_json=False,
        )
        for team in _descendants(ET.fromstring(content), "team"):
            team_key = _child_text(team, "team_key")
            league_key = ".".join(team_key.split(".")[:3])
            teams[league_key] = {
                "name": _child_text(team, "name"),
                "draft_position": _child_text(team, "draft_position"),
                "team_key": team_key,
            }
    return teams


def _yahoo_key_from_renew(value: str) -> str:
    parts = value.strip().split("_", 1)
    if len(parts) != 2:
        return ""
    return f"{parts[0]}.l.{parts[1]}"


def connect_yahoo(access_token: str, season: int) -> List[LeagueProfile]:
    token = _clean_secret(access_token, "Yahoo access token")
    if not token:
        raise ValueError("Yahoo OAuth access token is required")
    headers = {"Authorization": f"Bearer {token}"}
    seasons = (season, season - 1)
    user_teams = _yahoo_user_teams(token, seasons)
    league_by_key = {}
    for candidate_season in seasons:
        leagues_content = _request(
            f"{YAHOO_API}/users;use_login=1/games;"
            f"game_codes=nfl;seasons={candidate_season}/leagues",
            headers=headers,
            expect_json=False,
        )
        for league in _yahoo_league_elements(leagues_content):
            key = _child_text(league, "league_key")
            if key:
                league_by_key[key] = league
    league_elements = list(league_by_key.values())
    renewed_previous_keys = {
        key
        for league in league_elements
        for key in [_yahoo_key_from_renew(_child_text(league, "renew"))]
        if key
    }
    profiles = []
    for league in league_elements:
        league_key = _child_text(league, "league_key")
        if not league_key or league_key in renewed_previous_keys:
            continue
        settings_content = _request(
            f"{YAHOO_API}/league/{urllib.parse.quote(league_key)}/settings",
            headers=headers,
            expect_json=False,
        )
        root = ET.fromstring(settings_content)
        settings_nodes = _descendants(root, "settings")
        settings = settings_nodes[0] if settings_nodes else root
        positions = [
            _child_text(item, "position")
            for item in _descendants(settings, "roster_position")
        ]
        roster_positions, targets = _roster_details(positions)
        reception_points = 0.0
        for stat in _descendants(settings, "stat"):
            if _safe_int(_child_text(stat, "stat_id")) == 11:
                reception_points = float(_child_text(stat, "value", "0") or 0)
                break
        is_auction = _child_text(settings, "is_auction_draft") == "1"
        draft_type, draft_label, warnings = _draft_type(
            _child_text(settings, "draft_type"),
            auction=is_auction,
        )
        team = user_teams.get(league_key, {})
        draft_picks = []
        try:
            draft_content = _request(
                f"{YAHOO_API}/league/{urllib.parse.quote(league_key)}/draftresults",
                headers=headers,
                expect_json=False,
            )
        except Exception:
            draft_content = b""
        if draft_content:
            for result in _descendants(
                ET.fromstring(draft_content),
                "draft_result",
            ):
                player_key = _child_text(result, "player_key")
                provider_player_id = player_key.rsplit(".", 1)[-1]
                pick_no = _safe_int(_child_text(result, "pick"))
                round_number = _safe_int(_child_text(result, "round"), 1)
                within_round = (pick_no - 1) % max(
                    _safe_int(_child_text(league, "num_teams"), 12),
                    1,
                ) + 1
                draft_slot_for_pick = (
                    _safe_int(_child_text(league, "num_teams"), 12)
                    - within_round
                    + 1
                    if round_number % 2 == 0
                    else within_round
                )
                draft_picks.append(
                    {
                        "provider_player_id": provider_player_id,
                        "pick_no": pick_no,
                        "draft_slot": draft_slot_for_pick,
                        "is_mine": (
                            _child_text(result, "team_key")
                            == team.get("team_key")
                        ),
                    }
                )
        profiles.append(
            LeagueProfile(
                provider="yahoo",
                league_id=league_key,
                name=_child_text(league, "name", f"Yahoo {league_key}"),
                season=_safe_int(_child_text(league, "season")),
                league_size=_safe_int(_child_text(league, "num_teams"), 12),
                scoring=_scoring(reception_points),
                reception_points=reception_points,
                draft_type=draft_type,
                draft_type_label=draft_label,
                draft_slot=_safe_int(team.get("draft_position")) or None,
                team_name=str(team.get("name") or ""),
                roster_positions=roster_positions,
                roster_targets=targets,
                warnings=warnings,
                draft_picks=tuple(draft_picks),
            )
        )
    return profiles
