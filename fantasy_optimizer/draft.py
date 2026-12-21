"""Current-data NFL season-long draft recommendations."""

import csv
import io
import json
import math
import re
import time
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


SLEEPER_PLAYERS_URL = "https://api.sleeper.app/v1/players/nfl"
NFLVERSE_STATS_URL = (
    "https://github.com/nflverse/nflverse-data/releases/download/"
    "stats_player/stats_player_reg_{season}.csv"
)
SKILL_POSITIONS = {"QB", "RB", "WR", "TE", "K", "DEF"}
CACHE_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class DraftPlayer:
    player_id: str
    espn_id: str
    yahoo_id: str
    name: str
    position: str
    team: str
    age: Optional[int]
    years_experience: Optional[int]
    depth_chart_order: Optional[int]
    injury_status: str
    sleeper_position_rank: int
    projected_points: float
    projected_ppg: float
    replacement_points: float
    value_over_replacement: float
    overall_rank: int
    position_rank: int
    tier: int
    data_seasons: Tuple[int, ...]


@dataclass(frozen=True)
class DraftBoard:
    as_of: str
    scoring: str
    league_size: int
    latest_stat_season: int
    players: Tuple[DraftPlayer, ...]
    sources: Tuple[str, ...]


@dataclass(frozen=True)
class DraftRecommendation:
    player_id: str
    name: str
    position: str
    team: str
    projected_points: float
    value_over_replacement: float
    overall_rank: int
    position_rank: int
    tier: int
    recommendation_score: float
    marginal_roster_value: float
    availability_next_pick: float
    wait_cost: float
    confidence_score: float
    decision_label: str
    reasons: Tuple[str, ...]
    injury_status: str


@dataclass(frozen=True)
class DraftAdvice:
    current_pick: int
    current_round: int
    on_clock_slot: int
    your_upcoming_picks: Tuple[int, ...]
    picks_until_your_next_turn: Optional[int]
    recommendations: Tuple[DraftRecommendation, ...]


def _cache_dir(path: Optional[Path] = None) -> Path:
    target = path or Path.home() / ".cache" / "fantasy-optimizer"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _cached_download(
    url: str,
    path: Path,
    *,
    force: bool = False,
    max_age: int = CACHE_SECONDS,
) -> bytes:
    if (
        not force
        and path.exists()
        and time.time() - path.stat().st_mtime <= max_age
    ):
        return path.read_bytes()
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "FantasyOptimizerLocal/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            content = response.read()
    except Exception:
        if path.exists():
            return path.read_bytes()
        raise
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)
    return content


def fetch_current_draft_data(
    *,
    cache_dir: Optional[Path] = None,
    force: bool = False,
    seasons: Optional[Sequence[int]] = None,
) -> Tuple[Mapping, Mapping[int, List[Mapping]], str]:
    """Fetch current Sleeper metadata and recent completed nflverse seasons."""
    cache = _cache_dir(cache_dir)
    now = datetime.now(timezone.utc)
    stat_seasons = tuple(seasons or (now.year - 1, now.year - 2, now.year - 3))
    sleeper_path = cache / "sleeper-nfl-players.json"
    sleeper_bytes = _cached_download(
        SLEEPER_PLAYERS_URL,
        sleeper_path,
        force=force,
    )
    sleeper = json.loads(sleeper_bytes)
    stats = {}
    failures = []
    for season in stat_seasons:
        try:
            content = _cached_download(
                NFLVERSE_STATS_URL.format(season=season),
                cache / f"nflverse-player-stats-{season}.csv",
                force=force,
            )
        except Exception as exc:
            failures.append(f"{season}: {exc}")
            continue
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
        stats[season] = list(reader)
    if not stats:
        detail = "; ".join(failures)
        raise RuntimeError(f"Could not load recent nflverse player stats. {detail}")
    fetched_at = datetime.fromtimestamp(
        sleeper_path.stat().st_mtime, timezone.utc
    ).isoformat()
    return sleeper, stats, fetched_at


def _name_key(name: str) -> str:
    normalized = name.lower()
    normalized = re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", normalized)
    return re.sub(r"[^a-z0-9]", "", normalized)


def _number(row: Mapping, key: str) -> float:
    raw = row.get(key)
    if raw in (None, "", "NA"):
        return 0.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return value if math.isfinite(value) else 0.0


def _fantasy_points(row: Mapping, scoring: str) -> float:
    reception_points = {"standard": 0.0, "half_ppr": 0.5, "ppr": 1.0}[scoring]
    return (
        0.04 * _number(row, "passing_yards")
        + 4.0 * _number(row, "passing_tds")
        - 2.0 * _number(row, "interceptions")
        + 0.1 * _number(row, "rushing_yards")
        + 6.0 * _number(row, "rushing_tds")
        + reception_points * _number(row, "receptions")
        + 0.1 * _number(row, "receiving_yards")
        + 6.0 * _number(row, "receiving_tds")
        - 2.0
        * (
            _number(row, "rushing_fumbles_lost")
            + _number(row, "receiving_fumbles_lost")
            + _number(row, "sack_fumbles_lost")
        )
        + 3.0 * _number(row, "fg_made")
        + _number(row, "pat_made")
    )


def _games(row: Mapping) -> float:
    for key in ("games", "games_played", "player_games"):
        value = _number(row, key)
        if value:
            return value
    return 17.0


def _rank_prior_ppg(position: str, rank: int, scoring: str) -> float:
    ppr_bonus = 1.4 if scoring == "ppr" else 0.7 if scoring == "half_ppr" else 0
    parameters = {
        "QB": (23.5, 0.48, 10.0),
        "RB": (18.0 + ppr_bonus, 0.34, 3.5),
        "WR": (17.0 + 1.2 * ppr_bonus, 0.27, 3.5),
        "TE": (14.0 + ppr_bonus, 0.30, 2.5),
        "K": (9.0, 0.15, 4.0),
        "DEF": (9.0, 0.16, 3.0),
    }
    start, decay, floor = parameters[position]
    return max(floor, start - decay * max(rank - 1, 0))


def _availability_multiplier(metadata: Mapping, position: str) -> float:
    multiplier = 1.0
    injury = str(metadata.get("injury_status") or "").lower()
    status = str(metadata.get("status") or "").lower()
    if injury in {"out", "ir", "pup"} or status in {"inactive", "injured reserve"}:
        multiplier *= 0.72
    elif injury in {"doubtful"}:
        multiplier *= 0.82
    elif injury in {"questionable"}:
        multiplier *= 0.95
    depth = metadata.get("depth_chart_order")
    if isinstance(depth, (int, float)) and depth > 1:
        multiplier *= max(0.62, 1.0 - 0.10 * (depth - 1))
    age = metadata.get("age")
    if isinstance(age, (int, float)):
        if position == "RB" and age >= 29:
            multiplier *= 0.92 if age < 31 else 0.84
        elif position in {"WR", "TE"} and age >= 31:
            multiplier *= 0.94 if age < 33 else 0.87
    return multiplier


def _replacement_counts(league_size: int) -> Mapping[str, int]:
    return {
        "QB": max(league_size + 2, int(league_size * 1.25)),
        "RB": max(league_size * 2, int(league_size * 2.7)),
        "WR": max(league_size * 2, int(league_size * 3.4)),
        "TE": max(league_size, int(league_size * 1.25)),
        "K": league_size,
        "DEF": league_size,
    }


def build_draft_board(
    sleeper_players: Mapping,
    stats_by_season: Mapping[int, Sequence[Mapping]],
    *,
    scoring: str = "half_ppr",
    league_size: int = 12,
    as_of: Optional[str] = None,
) -> DraftBoard:
    if scoring not in {"standard", "half_ppr", "ppr"}:
        raise ValueError("scoring must be standard, half_ppr, or ppr")
    if not 4 <= league_size <= 20:
        raise ValueError("league size must be between 4 and 20")
    seasons = tuple(sorted(stats_by_season, reverse=True))
    season_weights = {season: weight for season, weight in zip(seasons, (0.55, 0.30, 0.15))}
    stats_lookup: Dict[int, Dict[str, Mapping]] = {}
    for season, rows in stats_by_season.items():
        lookup = {}
        for row in rows:
            name = (
                row.get("player_display_name")
                or row.get("player_name")
                or row.get("name")
                or ""
            )
            if name:
                lookup[_name_key(str(name))] = row
        stats_lookup[season] = lookup

    provisional = []
    for raw_id, metadata in sleeper_players.items():
        if not isinstance(metadata, Mapping):
            continue
        position = str(metadata.get("position") or "").upper()
        if position == "D/ST":
            position = "DEF"
        fantasy_positions = metadata.get("fantasy_positions") or []
        if position not in SKILL_POSITIONS and "DEF" not in fantasy_positions:
            continue
        if not metadata.get("active", True) and position not in {"DEF"}:
            continue
        name = str(
            metadata.get("full_name")
            or " ".join(
                part
                for part in (
                    metadata.get("first_name"),
                    metadata.get("last_name"),
                )
                if part
            )
            or raw_id
        )
        rank = metadata.get("search_rank")
        rank = int(rank) if isinstance(rank, (int, float)) and rank > 0 else 999
        yearly = []
        used_seasons = []
        for season in seasons:
            row = stats_lookup.get(season, {}).get(_name_key(name))
            if row is None:
                continue
            yearly.append((_fantasy_points(row, scoring) / max(_games(row), 1.0), season_weights[season]))
            used_seasons.append(season)
        if yearly:
            total_weight = sum(weight for _value, weight in yearly)
            recent_ppg = sum(value * weight for value, weight in yearly) / total_weight
            prior = _rank_prior_ppg(position, rank, scoring)
            ppg = 0.72 * recent_ppg + 0.28 * prior
        else:
            ppg = _rank_prior_ppg(position, rank, scoring)
        ppg *= _availability_multiplier(metadata, position)
        projected = ppg * 16.0
        provisional.append(
            {
                "player_id": str(metadata.get("player_id") or raw_id),
                "espn_id": str(metadata.get("espn_id") or ""),
                "yahoo_id": str(metadata.get("yahoo_id") or ""),
                "name": name,
                "position": position,
                "team": str(metadata.get("team") or "FA"),
                "age": metadata.get("age"),
                "years_experience": metadata.get("years_exp"),
                "depth_chart_order": metadata.get("depth_chart_order"),
                "injury_status": str(metadata.get("injury_status") or ""),
                "sleeper_position_rank": rank,
                "projected_points": projected,
                "projected_ppg": ppg,
                "data_seasons": tuple(used_seasons),
            }
        )

    by_position: Dict[str, List[Dict]] = {}
    for player in provisional:
        by_position.setdefault(player["position"], []).append(player)
    replacement_counts = _replacement_counts(league_size)
    for position, players in by_position.items():
        players.sort(key=lambda item: item["projected_points"], reverse=True)
        replacement_index = min(
            replacement_counts.get(position, league_size) - 1,
            len(players) - 1,
        )
        replacement = players[replacement_index]["projected_points"]
        for position_rank, player in enumerate(players, start=1):
            player["replacement_points"] = replacement
            player["value_over_replacement"] = player["projected_points"] - replacement
            player["position_rank"] = position_rank
        drops = [
            players[index - 1]["value_over_replacement"]
            - players[index]["value_over_replacement"]
            for index in range(1, len(players))
        ]
        meaningful_drop = 2.5
        if drops:
            ordered_drops = sorted(drops)
            meaningful_drop = max(
                meaningful_drop,
                ordered_drops[int(0.75 * (len(ordered_drops) - 1))],
            )
        tier = 1
        tier_start = 0
        max_tier_size = 8 if position in {"RB", "WR"} else 6
        for index, player in enumerate(players):
            if index:
                drop = (
                    players[index - 1]["value_over_replacement"]
                    - player["value_over_replacement"]
                )
                if drop >= meaningful_drop or index - tier_start >= max_tier_size:
                    tier += 1
                    tier_start = index
            player["tier"] = tier

    provisional.sort(
        key=lambda item: (
            item["value_over_replacement"],
            item["projected_points"],
        ),
        reverse=True,
    )
    players = []
    for overall_rank, item in enumerate(provisional, start=1):
        players.append(
            DraftPlayer(
                **item,
                overall_rank=overall_rank,
            )
        )
    latest = max(seasons) if seasons else datetime.now(timezone.utc).year - 1
    return DraftBoard(
        as_of=as_of or datetime.now(timezone.utc).isoformat(),
        scoring=scoring,
        league_size=league_size,
        latest_stat_season=latest,
        players=tuple(players),
        sources=(
            SLEEPER_PLAYERS_URL,
            *(NFLVERSE_STATS_URL.format(season=season) for season in seasons),
        ),
    )


def draft_slot_for_pick(pick: int, league_size: int, draft_type: str) -> int:
    if pick < 1:
        raise ValueError("pick must be positive")
    if draft_type not in {"snake", "linear"}:
        raise ValueError("draft type must be snake or linear")
    round_number = (pick - 1) // league_size + 1
    within_round = (pick - 1) % league_size + 1
    if draft_type == "snake" and round_number % 2 == 0:
        return league_size - within_round + 1
    return within_round


def upcoming_picks(
    draft_slot: int,
    league_size: int,
    current_pick: int,
    draft_type: str,
    *,
    count: int = 4,
    max_rounds: int = 20,
) -> Tuple[int, ...]:
    if not 1 <= draft_slot <= league_size:
        raise ValueError("draft slot must be within the league size")
    picks = []
    for pick in range(current_pick, league_size * max_rounds + 1):
        if draft_slot_for_pick(pick, league_size, draft_type) == draft_slot:
            picks.append(pick)
            if len(picks) == count:
                break
    return tuple(picks)


def _roster_counts(players: Iterable[DraftPlayer]) -> Dict[str, int]:
    counts = {position: 0 for position in SKILL_POSITIONS}
    for player in players:
        counts[player.position] = counts.get(player.position, 0) + 1
    return counts


def _roster_utility(
    players: Sequence[DraftPlayer],
    targets: Mapping[str, int],
) -> float:
    """Score starters, flexible slots, and useful depth in season points."""
    remaining = list(players)
    score = 0.0
    for position in ("QB", "RB", "WR", "TE", "K", "DEF"):
        count = max(int(targets.get(position, 0)), 0)
        candidates = sorted(
            (player for player in remaining if player.position == position),
            key=lambda player: player.projected_points,
            reverse=True,
        )
        selected = candidates[:count]
        score += sum(
            player.projected_points + 0.10 * player.value_over_replacement
            for player in selected
        )
        selected_ids = {player.player_id for player in selected}
        remaining = [
            player for player in remaining if player.player_id not in selected_ids
        ]
    for slot, eligible in (
        ("FLEX", {"RB", "WR", "TE"}),
        ("SUPER_FLEX", {"QB", "RB", "WR", "TE"}),
    ):
        count = max(int(targets.get(slot, 0)), 0)
        candidates = sorted(
            (player for player in remaining if player.position in eligible),
            key=lambda player: player.projected_points,
            reverse=True,
        )
        selected = candidates[:count]
        score += sum(
            player.projected_points + 0.08 * player.value_over_replacement
            for player in selected
        )
        selected_ids = {player.player_id for player in selected}
        remaining = [
            player for player in remaining if player.player_id not in selected_ids
        ]
    score += 0.06 * sum(
        max(player.value_over_replacement, 0.0) for player in remaining
    )
    return score


def _intervening_slots(
    current_pick: int,
    next_turn: Optional[int],
    league_size: int,
    draft_type: str,
) -> Tuple[int, ...]:
    if next_turn is None:
        return ()
    return tuple(
        draft_slot_for_pick(pick, league_size, draft_type)
        for pick in range(current_pick + 1, next_turn)
    )


def _position_demand(
    position: str,
    slots: Sequence[int],
    league_rosters: Mapping[str, Sequence[str]],
    by_id: Mapping[str, DraftPlayer],
    targets: Mapping[str, int],
) -> float:
    demand = 0.0
    for slot in slots:
        roster_ids = league_rosters.get(str(slot), ())
        roster = [by_id[player_id] for player_id in roster_ids if player_id in by_id]
        counts = _roster_counts(roster)
        target = max(int(targets.get(position, 0)), 0)
        current = counts.get(position, 0)
        if current < target:
            demand += 1.20
        elif position in {"RB", "WR"} and current < target + 2:
            demand += 0.58
        elif position in {"QB", "TE"} and current < target + 1:
            demand += 0.24
        elif position in {"K", "DEF"} and current < max(target, 1):
            demand += 0.12
        else:
            demand += 0.08
    return demand


def _confidence_score(player: DraftPlayer) -> float:
    score = 72.0 + 8.0 * min(len(player.data_seasons), 3)
    if player.depth_chart_order is None:
        score -= 4.0
    if player.injury_status:
        score -= 8.0
    if not player.team or player.team == "FA":
        score -= 8.0
    return max(40.0, min(98.0, score))


def recommend_draft_picks(
    board: DraftBoard,
    *,
    draft_type: str,
    draft_slot: int,
    current_pick: int,
    drafted_player_ids: Sequence[str] = (),
    my_player_ids: Sequence[str] = (),
    recommendation_count: int = 10,
    starter_targets: Optional[Mapping[str, int]] = None,
    league_rosters: Optional[Mapping[str, Sequence[str]]] = None,
) -> DraftAdvice:
    league_size = board.league_size
    if recommendation_count < 1 or recommendation_count > 50:
        raise ValueError("recommendation count must be between 1 and 50")
    round_number = (current_pick - 1) // league_size + 1
    on_clock = draft_slot_for_pick(current_pick, league_size, draft_type)
    upcoming = upcoming_picks(
        draft_slot, league_size, current_pick, draft_type, count=4
    )
    if upcoming and upcoming[0] == current_pick:
        next_turn = upcoming[1] if len(upcoming) > 1 else None
    else:
        next_turn = upcoming[0] if upcoming else None
    picks_until = None if next_turn is None else next_turn - current_pick
    drafted = set(drafted_player_ids)
    my_ids = set(my_player_ids)
    by_id = {player.player_id: player for player in board.players}
    roster = [by_id[player_id] for player_id in my_ids if player_id in by_id]
    counts = _roster_counts(roster)
    targets = dict(
        starter_targets or {"QB": 1, "RB": 2, "WR": 2, "TE": 1}
    )
    flex_target = targets.get("FLEX", 0)
    super_flex_target = targets.get("SUPER_FLEX", 0)
    skill_count = sum(counts.get(position, 0) for position in ("RB", "WR", "TE"))
    skill_target = sum(targets.get(position, 0) for position in ("RB", "WR", "TE"))
    super_flex_count = sum(
        counts.get(position, 0) for position in ("QB", "RB", "WR", "TE")
    )
    super_flex_base = skill_target + targets.get("QB", 0) + flex_target
    available = [player for player in board.players if player.player_id not in drafted]
    available_rank = {
        player.player_id: rank for rank, player in enumerate(available, start=1)
    }
    position_available: Dict[str, List[DraftPlayer]] = {}
    for candidate in available:
        position_available.setdefault(candidate.position, []).append(candidate)
    rosters = {
        str(slot): tuple(player_ids)
        for slot, player_ids in (league_rosters or {}).items()
    }
    between_slots = _intervening_slots(
        current_pick,
        next_turn,
        league_size,
        draft_type,
    )
    base_utility = _roster_utility(roster, targets)
    scored = []
    for player in available:
        reasons = []
        marginal = _roster_utility([*roster, player], targets) - base_utility
        position_pool = position_available[player.position]
        position_index = next(
            index
            for index, candidate in enumerate(position_pool)
            if candidate.player_id == player.player_id
        )
        demand = _position_demand(
            player.position,
            between_slots,
            rosters,
            by_id,
            targets,
        )
        if not rosters and picks_until:
            top_pool = available[: min(60, len(available))]
            share = sum(
                candidate.position == player.position for candidate in top_pool
            ) / max(len(top_pool), 1)
            demand = max(demand, picks_until * share)
        if picks_until:
            market_survival = math.exp(
                -0.82 * picks_until / max(available_rank[player.player_id], 1)
            )
            position_survival = math.exp(
                -demand / max(position_index + 1, 1)
            )
            survival = math.sqrt(market_survival * position_survival)
        else:
            survival = 0.0
        survival = max(0.0, min(1.0, survival))
        fallback_offset = max(1, int(math.ceil(demand)))
        fallback = position_pool[
            min(position_index + fallback_offset, len(position_pool) - 1)
        ]
        fallback_marginal = (
            _roster_utility([*roster, fallback], targets) - base_utility
        )
        wait_cost = max(0.0, marginal - fallback_marginal) * (1.0 - survival)
        tier_drop = max(
            player.value_over_replacement - fallback.value_over_replacement,
            0.0,
        )
        score = marginal + wait_cost + 0.18 * tier_drop
        target = targets.get(player.position, 0)
        if target and counts.get(player.position, 0) < target:
            need_bonus = 4.0 if current_pick > league_size else 2.0
            score += need_bonus
            reasons.append(f"fills starting {player.position} need")
        elif (
            player.position in {"RB", "WR", "TE"}
            and flex_target
            and skill_count < skill_target + flex_target
        ):
            score += 2.0
            reasons.append("fills a FLEX need")
        elif (
            player.position in {"QB", "RB", "WR", "TE"}
            and super_flex_target
            and super_flex_count < super_flex_base + super_flex_target
        ):
            score += 2.0
            reasons.append("fills a SUPER FLEX need")
        if player.position in {"K", "DEF"} and round_number < 10:
            score -= 24.0
            reasons.append(f"better to wait on {player.position}")
        if player.position in {"K", "DEF"} and counts.get(player.position, 0):
            score -= 30.0
            reasons.append(f"you already roster a {player.position}")
        if (
            player.position in {"QB", "TE"}
            and counts.get(player.position, 0)
            and round_number < 9
        ):
            score -= 10.0
            reasons.append(f"second {player.position} can wait")
        if player.value_over_replacement > 0:
            reasons.append(
                f"{player.value_over_replacement:.1f} pts over replacement"
            )
        if picks_until is not None:
            reasons.append(
                f"{survival:.0%} chance to reach pick {next_turn}"
            )
        if wait_cost >= 1.0:
            reasons.append(
                f"waiting risks {wait_cost:.1f} projected points"
            )
        if demand >= 1.5:
            reasons.append(
                f"{player.position} demand is elevated before your next turn"
            )
        if tier_drop >= 5.0:
            reasons.append(f"{tier_drop:.1f}-point tier cliff")
        if player.injury_status:
            reasons.append(f"injury tag: {player.injury_status}")
            score -= 2.0
        confidence = _confidence_score(player)
        if confidence < 70:
            reasons.append("projection confidence is limited")
        if not reasons:
            reasons.append(f"{player.position}{player.position_rank}, tier {player.tier}")
        if survival <= 0.25 and wait_cost >= 1.0:
            decision_label = "TAKE NOW"
        elif survival >= 0.68:
            decision_label = "CAN WAIT"
        elif target and counts.get(player.position, 0) < target:
            decision_label = "ROSTER FIT"
        else:
            decision_label = "BEST VALUE"
        scored.append(
            (
                score,
                player,
                marginal,
                survival,
                wait_cost,
                confidence,
                decision_label,
                tuple(reasons),
            )
        )
    scored.sort(
        key=lambda item: (
            item[0],
            item[1].value_over_replacement,
            item[1].projected_points,
        ),
        reverse=True,
    )
    recommendations = tuple(
        DraftRecommendation(
            player_id=player.player_id,
            name=player.name,
            position=player.position,
            team=player.team,
            projected_points=player.projected_points,
            value_over_replacement=player.value_over_replacement,
            overall_rank=player.overall_rank,
            position_rank=player.position_rank,
            tier=player.tier,
            recommendation_score=score,
            marginal_roster_value=round(marginal, 2),
            availability_next_pick=round(survival, 3),
            wait_cost=round(wait_cost, 2),
            confidence_score=round(confidence, 1),
            decision_label=decision_label,
            reasons=reasons,
            injury_status=player.injury_status,
        )
        for (
            score,
            player,
            marginal,
            survival,
            wait_cost,
            confidence,
            decision_label,
            reasons,
        ) in scored[:recommendation_count]
    )
    return DraftAdvice(
        current_pick=current_pick,
        current_round=round_number,
        on_clock_slot=on_clock,
        your_upcoming_picks=upcoming,
        picks_until_your_next_turn=picks_until,
        recommendations=recommendations,
    )


def board_to_dict(board: DraftBoard) -> Dict:
    return {
        "as_of": board.as_of,
        "scoring": board.scoring,
        "league_size": board.league_size,
        "latest_stat_season": board.latest_stat_season,
        "sources": list(board.sources),
        "players": [asdict(player) for player in board.players],
    }


def advice_to_dict(advice: DraftAdvice) -> Dict:
    return {
        "current_pick": advice.current_pick,
        "current_round": advice.current_round,
        "on_clock_slot": advice.on_clock_slot,
        "your_upcoming_picks": list(advice.your_upcoming_picks),
        "picks_until_your_next_turn": advice.picks_until_your_next_turn,
        "recommendations": [
            {
                **asdict(recommendation),
                "reasons": list(recommendation.reasons),
            }
            for recommendation in advice.recommendations
        ],
    }
