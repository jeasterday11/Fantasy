"""League-aware season-long fantasy football trade analysis."""

import itertools
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .draft import DraftBoard, DraftPlayer


@dataclass(frozen=True)
class ValuedPlayer:
    player_id: str
    name: str
    position: str
    team: str
    trade_value: float
    projected_points: float
    value_over_replacement: float
    injury_status: str


@dataclass(frozen=True)
class TradeAnalysis:
    give: Tuple[ValuedPlayer, ...]
    receive: Tuple[ValuedPlayer, ...]
    give_value: float
    receive_value: float
    value_edge_percent: float
    verdict: str
    verdict_tone: str
    my_roster_change: float
    partner_roster_change: float
    fairness_score: float
    realism_score: float
    confidence_score: float
    my_risk_change: float
    partner_risk_change: float
    negotiation_outlook: str
    my_waiver_additions: Tuple[str, ...]
    partner_waiver_additions: Tuple[str, ...]
    my_roster_cuts: Tuple[str, ...]
    partner_roster_cuts: Tuple[str, ...]
    reasons: Tuple[str, ...]


DEFAULT_TARGETS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1}


def _dynasty_multiplier(player: DraftPlayer) -> float:
    age = player.age
    if age is None:
        return 1.0
    if player.position == "QB":
        multiplier = 1.16 if age <= 28 else 1.04 if age <= 32 else 0.82
    elif player.position == "RB":
        multiplier = 1.28 if age <= 24 else 1.03 if age <= 27 else 0.68
    elif player.position == "WR":
        multiplier = 1.22 if age <= 25 else 1.05 if age <= 29 else 0.76
    elif player.position == "TE":
        multiplier = 1.16 if age <= 26 else 1.02 if age <= 30 else 0.78
    else:
        multiplier = 0.85
    if player.years_experience == 0:
        multiplier *= 1.08
    return multiplier


def player_trade_value(
    player: DraftPlayer,
    *,
    league_format: str = "redraft",
) -> float:
    if league_format not in {"redraft", "dynasty"}:
        raise ValueError("league format must be redraft or dynasty")
    value = (
        max(player.value_over_replacement, 0.0)
        + 0.12 * player.projected_points
        + 0.08 * max(150 - player.overall_rank, 0)
        + 0.9 * max(10 - player.tier, 0)
    )
    if player.position in {"K", "DEF"}:
        value *= 0.45
    injury = player.injury_status.lower()
    if injury in {"out", "ir", "pup"}:
        value *= 0.68
    elif injury == "doubtful":
        value *= 0.80
    elif injury:
        value *= 0.93
    if league_format == "dynasty":
        value *= _dynasty_multiplier(player)
    return max(round(value, 2), 1.0)


def _valued(player: DraftPlayer, league_format: str) -> ValuedPlayer:
    return ValuedPlayer(
        player_id=player.player_id,
        name=player.name,
        position=player.position,
        team=player.team,
        trade_value=player_trade_value(
            player,
            league_format=league_format,
        ),
        projected_points=player.projected_points,
        value_over_replacement=player.value_over_replacement,
        injury_status=player.injury_status,
    )


def _bundle_value(
    players: Sequence[DraftPlayer],
    league_format: str,
) -> float:
    values = sorted(
        (
            player_trade_value(player, league_format=league_format)
            for player in players
        ),
        reverse=True,
    )
    if not values:
        return 0.0
    weights = (1.0, 0.84, 0.72, 0.62)
    return round(
        sum(value * weights[min(index, len(weights) - 1)] for index, value in enumerate(values)),
        2,
    )


def _roster_utility(
    players: Sequence[DraftPlayer],
    targets: Mapping[str, int],
) -> float:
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
    flex_count = max(int(targets.get("FLEX", 0)), 0)
    flex = sorted(
        (
            player
            for player in remaining
            if player.position in {"RB", "WR", "TE"}
        ),
        key=lambda player: player.projected_points,
        reverse=True,
    )[:flex_count]
    score += sum(
        player.projected_points + 0.08 * player.value_over_replacement
        for player in flex
    )
    flex_ids = {player.player_id for player in flex}
    remaining = [
        player for player in remaining if player.player_id not in flex_ids
    ]
    super_flex_count = max(int(targets.get("SUPER_FLEX", 0)), 0)
    super_flex = sorted(
        (
            player
            for player in remaining
            if player.position in {"QB", "RB", "WR", "TE"}
        ),
        key=lambda player: player.projected_points,
        reverse=True,
    )[:super_flex_count]
    score += sum(
        player.projected_points + 0.08 * player.value_over_replacement
        for player in super_flex
    )
    selected_ids = {player.player_id for player in super_flex}
    bench = [
        player for player in remaining if player.player_id not in selected_ids
    ]
    score += 0.035 * sum(max(player.projected_points, 0.0) for player in bench)
    return score


def _replace_players(
    roster: Sequence[DraftPlayer],
    remove: Iterable[str],
    add: Sequence[DraftPlayer],
) -> List[DraftPlayer]:
    removed = set(remove)
    result = [player for player in roster if player.player_id not in removed]
    present = {player.player_id for player in result}
    result.extend(player for player in add if player.player_id not in present)
    return result


def _normalize_roster(
    roster: Sequence[DraftPlayer],
    *,
    target_size: int,
    board: DraftBoard,
    unavailable_ids: Iterable[str],
    targets: Mapping[str, int],
    league_format: str,
) -> Tuple[List[DraftPlayer], Tuple[str, ...], Tuple[str, ...]]:
    """Apply realistic cuts and waiver replacements after an uneven trade."""
    result = list(roster)
    additions = []
    cuts = []
    while len(result) > target_size:
        base = _roster_utility(result, targets)
        cut = min(
            result,
            key=lambda player: (
                base
                - _roster_utility(
                    [
                        candidate
                        for candidate in result
                        if candidate.player_id != player.player_id
                    ],
                    targets,
                ),
                player_trade_value(player, league_format=league_format),
            ),
        )
        result = [
            player for player in result if player.player_id != cut.player_id
        ]
        cuts.append(cut.name)

    blocked = set(unavailable_ids)
    blocked.update(player.player_id for player in result)
    free_agents = sorted(
        (
            player
            for player in board.players
            if player.player_id not in blocked
        ),
        key=lambda player: (
            player.value_over_replacement,
            player.projected_points,
        ),
        reverse=True,
    )
    short_list = []
    by_position: Dict[str, int] = {}
    for player in free_agents:
        count = by_position.get(player.position, 0)
        if count >= 2:
            continue
        by_position[player.position] = count + 1
        short_list.append(player)
        if len(short_list) >= 12:
            break
    while len(result) < target_size and short_list:
        base = _roster_utility(result, targets)
        addition = max(
            short_list,
            key=lambda player: (
                _roster_utility([*result, player], targets) - base,
                player.value_over_replacement,
            ),
        )
        result.append(addition)
        additions.append(addition.name)
        short_list = [
            player
            for player in short_list
            if player.player_id != addition.player_id
        ]
    return result, tuple(additions), tuple(cuts)


def _player_risk(player: DraftPlayer, league_format: str) -> float:
    risk = 0.0
    injury = player.injury_status.lower()
    if injury in {"out", "ir", "pup"}:
        risk += 3.0
    elif injury == "doubtful":
        risk += 2.0
    elif injury:
        risk += 1.0
    if not player.data_seasons:
        risk += 1.2
    if player.depth_chart_order and player.depth_chart_order > 1:
        risk += min(1.5, 0.35 * (player.depth_chart_order - 1))
    if league_format == "dynasty" and player.age is None:
        risk += 0.6
    return risk


def _roster_risk(
    players: Sequence[DraftPlayer],
    league_format: str,
) -> float:
    if not players:
        return 0.0
    weighted = sum(
        _player_risk(player, league_format)
        * max(player.projected_points, 1.0)
        for player in players
    )
    projection = sum(max(player.projected_points, 1.0) for player in players)
    return weighted / projection


def _trade_confidence(
    players: Sequence[DraftPlayer],
    league_format: str,
) -> float:
    if not players:
        return 40.0
    scores = []
    for player in players:
        score = 70.0 + 8.0 * min(len(player.data_seasons), 3)
        if player.depth_chart_order is None:
            score -= 4.0
        if league_format == "dynasty" and player.age is None:
            score -= 8.0
        if not player.team or player.team == "FA":
            score -= 8.0
        scores.append(max(35.0, min(98.0, score)))
    return sum(scores) / len(scores)


def _verdict(edge: float) -> Tuple[str, str]:
    if edge >= 18:
        return "Strong underpay — excellent value for you", "positive"
    if edge >= 8:
        return "Slight underpay — favorable for you", "positive"
    if edge <= -18:
        return "Major overpay — too expensive", "negative"
    if edge <= -8:
        return "Slight overpay — partner-favored", "negative"
    return "Fair trade", "neutral"


def _negotiation_outlook(realism: float) -> str:
    if realism >= 78:
        return "Strong mutual fit"
    if realism >= 58:
        return "Negotiable"
    return "Long shot"


def analyze_trade(
    board: DraftBoard,
    *,
    give_player_ids: Sequence[str],
    receive_player_ids: Sequence[str],
    my_roster_ids: Sequence[str],
    partner_roster_ids: Sequence[str],
    unavailable_player_ids: Sequence[str] = (),
    roster_targets: Optional[Mapping[str, int]] = None,
    league_format: str = "redraft",
) -> TradeAnalysis:
    if not give_player_ids or not receive_player_ids:
        raise ValueError("select at least one player on each side")
    if len(give_player_ids) > 4 or len(receive_player_ids) > 4:
        raise ValueError("trade analysis supports up to four players per side")
    by_id = {player.player_id: player for player in board.players}
    unknown = (
        set(give_player_ids)
        | set(receive_player_ids)
        | set(my_roster_ids)
        | set(partner_roster_ids)
        | set(unavailable_player_ids)
    ) - set(by_id)
    if unknown:
        raise ValueError("trade references unknown player IDs")
    if set(give_player_ids).intersection(receive_player_ids):
        raise ValueError("a player cannot appear on both sides of a trade")
    if not set(give_player_ids).issubset(my_roster_ids):
        raise ValueError("you can only offer players on your roster")
    if not set(receive_player_ids).issubset(partner_roster_ids):
        raise ValueError("you can only receive players on the partner roster")
    give = [by_id[player_id] for player_id in give_player_ids]
    receive = [by_id[player_id] for player_id in receive_player_ids]
    my_roster = [by_id[player_id] for player_id in my_roster_ids]
    partner_roster = [by_id[player_id] for player_id in partner_roster_ids]
    targets = dict(roster_targets or DEFAULT_TARGETS)

    give_value = _bundle_value(give, league_format)
    receive_value = _bundle_value(receive, league_format)
    average = max((give_value + receive_value) / 2.0, 1.0)
    edge = 100.0 * (receive_value - give_value) / average
    verdict, tone = _verdict(edge)

    my_after = _replace_players(my_roster, give_player_ids, receive)
    partner_after = _replace_players(
        partner_roster,
        receive_player_ids,
        give,
    )
    occupied_ids = (
        set(my_roster_ids)
        | set(partner_roster_ids)
        | set(unavailable_player_ids)
    )
    my_after, my_additions, my_cuts = _normalize_roster(
        my_after,
        target_size=len(my_roster),
        board=board,
        unavailable_ids=occupied_ids,
        targets=targets,
        league_format=league_format,
    )
    partner_after, partner_additions, partner_cuts = _normalize_roster(
        partner_after,
        target_size=len(partner_roster),
        board=board,
        unavailable_ids=occupied_ids,
        targets=targets,
        league_format=league_format,
    )
    my_change = (
        _roster_utility(my_after, targets)
        - _roster_utility(my_roster, targets)
    ) / 16.0
    partner_change = (
        _roster_utility(partner_after, targets)
        - _roster_utility(partner_roster, targets)
    ) / 16.0
    my_risk_change = _roster_risk(
        my_after,
        league_format,
    ) - _roster_risk(my_roster, league_format)
    partner_risk_change = _roster_risk(
        partner_after,
        league_format,
    ) - _roster_risk(partner_roster, league_format)
    confidence = _trade_confidence([*give, *receive], league_format)
    balance_penalty = min(abs(edge) * 1.25, 75.0)
    rejection_penalty = 4.0 * max(-partner_change, 0.0)
    rejection_penalty += 5.0 * max(partner_risk_change, 0.0)
    realism = max(
        0.0,
        min(
            100.0,
            100.0 - balance_penalty - rejection_penalty + min(my_change, partner_change, 4.0),
        ),
    )
    fairness = max(0.0, min(100.0, 100.0 - 2.0 * abs(edge)))
    reasons = []
    if len(give) != len(receive):
        better_side = receive if len(receive) < len(give) else give
        if better_side:
            reasons.append("includes a consolidation premium for the side receiving fewer players")
    if my_additions:
        reasons.append("your open roster spot adds " + ", ".join(my_additions))
    if partner_additions:
        reasons.append(
            "the partner can replace the open spot with "
            + ", ".join(partner_additions)
        )
    if my_cuts:
        reasons.append("you would need to cut " + ", ".join(my_cuts))
    if partner_cuts:
        reasons.append(
            "the partner would need to cut " + ", ".join(partner_cuts)
        )
    if my_change > 1:
        reasons.append(f"improves your projected starting roster by {my_change:.1f} points")
    elif my_change < -1:
        reasons.append(f"reduces your projected starting roster by {abs(my_change):.1f} points")
    if partner_change > 1:
        reasons.append(f"improves the partner roster by {partner_change:.1f} points")
    elif partner_change < -1:
        reasons.append(f"costs the partner roster {abs(partner_change):.1f} points")
    if my_risk_change <= -0.20:
        reasons.append("reduces your injury and role uncertainty")
    elif my_risk_change >= 0.20:
        reasons.append("adds injury or role uncertainty to your roster")
    injury_names = [
        player.name for player in (*give, *receive) if player.injury_status
    ]
    if injury_names:
        reasons.append("injury adjustment applied to " + ", ".join(injury_names))
    if not reasons:
        reasons.append("market value and projected roster impact are closely balanced")
    return TradeAnalysis(
        give=tuple(_valued(player, league_format) for player in give),
        receive=tuple(_valued(player, league_format) for player in receive),
        give_value=give_value,
        receive_value=receive_value,
        value_edge_percent=round(edge, 1),
        verdict=verdict,
        verdict_tone=tone,
        my_roster_change=round(my_change, 2),
        partner_roster_change=round(partner_change, 2),
        fairness_score=round(fairness, 1),
        realism_score=round(realism, 1),
        confidence_score=round(confidence, 1),
        my_risk_change=round(my_risk_change, 2),
        partner_risk_change=round(partner_risk_change, 2),
        negotiation_outlook=_negotiation_outlook(realism),
        my_waiver_additions=my_additions,
        partner_waiver_additions=partner_additions,
        my_roster_cuts=my_cuts,
        partner_roster_cuts=partner_cuts,
        reasons=tuple(reasons),
    )


def analysis_to_dict(analysis: TradeAnalysis) -> Dict:
    return {
        **asdict(analysis),
        "give": [asdict(player) for player in analysis.give],
        "receive": [asdict(player) for player in analysis.receive],
        "reasons": list(analysis.reasons),
    }


def suggest_trades(
    board: DraftBoard,
    *,
    my_roster_ids: Sequence[str],
    opponent_rosters: Mapping[str, Sequence[str]],
    roster_targets: Optional[Mapping[str, int]] = None,
    league_format: str = "redraft",
    limit: int = 10,
) -> List[Dict]:
    if not my_roster_ids:
        raise ValueError("your roster is empty")
    by_id = {player.player_id: player for player in board.players}
    my_candidates = sorted(
        (
            by_id[player_id]
            for player_id in my_roster_ids
            if player_id in by_id
            and by_id[player_id].position not in {"K", "DEF"}
        ),
        key=lambda player: player_trade_value(
            player, league_format=league_format
        ),
        reverse=True,
    )[:12]
    my_bundles = [
        *itertools.combinations(my_candidates, 1),
        *itertools.combinations(my_candidates, 2),
    ]
    league_owned_ids = set(my_roster_ids)
    for roster_ids in opponent_rosters.values():
        league_owned_ids.update(roster_ids)
    suggestions = []
    for opponent_slot, roster_ids in opponent_rosters.items():
        their_candidates = sorted(
            (
                by_id[player_id]
                for player_id in roster_ids
                if player_id in by_id
                and by_id[player_id].position not in {"K", "DEF"}
            ),
            key=lambda player: player_trade_value(
                player, league_format=league_format
            ),
            reverse=True,
        )[:12]
        their_bundles = [
            *itertools.combinations(their_candidates, 1),
            *itertools.combinations(their_candidates, 2),
        ]
        for give in my_bundles:
            for receive in their_bundles:
                if len(give) == 2 and len(receive) == 2:
                    continue
                analysis = analyze_trade(
                    board,
                    give_player_ids=[player.player_id for player in give],
                    receive_player_ids=[
                        player.player_id for player in receive
                    ],
                    my_roster_ids=my_roster_ids,
                    partner_roster_ids=roster_ids,
                    unavailable_player_ids=tuple(league_owned_ids),
                    roster_targets=roster_targets,
                    league_format=league_format,
                )
                if abs(analysis.value_edge_percent) > 24:
                    continue
                if analysis.my_roster_change < -2.5:
                    continue
                if analysis.partner_roster_change < -2.5:
                    continue
                if (
                    analysis.my_roster_change <= 0
                    and analysis.partner_roster_change <= 0
                ):
                    continue
                rank_score = (
                    analysis.realism_score
                    + 2.2 * analysis.my_roster_change
                    + 1.2 * analysis.partner_roster_change
                    + 0.15 * analysis.value_edge_percent
                    + 0.05 * analysis.confidence_score
                    - 2.0 * max(analysis.my_risk_change, 0.0)
                    - 1.0 * max(analysis.partner_risk_change, 0.0)
                )
                suggestions.append(
                    {
                        "partner_slot": str(opponent_slot),
                        "rank_score": round(rank_score, 2),
                        "analysis": analysis_to_dict(analysis),
                    }
                )
    suggestions.sort(
        key=lambda item: (
            item["rank_score"],
            item["analysis"]["realism_score"],
            item["analysis"]["my_roster_change"],
        ),
        reverse=True,
    )
    suggestions = suggestions[: max(limit * 12, 60)]
    for candidate in suggestions:
        analysis = candidate["analysis"]
        dominated = any(
            other is not candidate
            and other["partner_slot"] == candidate["partner_slot"]
            and other["analysis"]["my_roster_change"]
            >= analysis["my_roster_change"]
            and other["analysis"]["partner_roster_change"]
            >= analysis["partner_roster_change"]
            and other["analysis"]["fairness_score"]
            >= analysis["fairness_score"]
            and (
                other["analysis"]["my_roster_change"]
                > analysis["my_roster_change"]
                or other["analysis"]["partner_roster_change"]
                > analysis["partner_roster_change"]
                or other["analysis"]["fairness_score"]
                > analysis["fairness_score"]
            )
            for other in suggestions
        )
        candidate["pareto_efficient"] = not dominated
        if not dominated:
            candidate["rank_score"] += 5.0
    suggestions.sort(
        key=lambda item: (
            item["pareto_efficient"],
            item["rank_score"],
            item["analysis"]["realism_score"],
        ),
        reverse=True,
    )
    unique = []
    signatures = set()
    for suggestion in suggestions:
        analysis = suggestion["analysis"]
        signature = (
            suggestion["partner_slot"],
            tuple(player["player_id"] for player in analysis["give"]),
            tuple(player["player_id"] for player in analysis["receive"]),
        )
        if signature in signatures:
            continue
        signatures.add(signature)
        unique.append(suggestion)
        if len(unique) >= limit:
            break
    return unique


def balance_trade(
    board: DraftBoard,
    *,
    give_player_ids: Sequence[str],
    receive_player_ids: Sequence[str],
    my_roster_ids: Sequence[str],
    partner_roster_ids: Sequence[str],
    unavailable_player_ids: Sequence[str] = (),
    roster_targets: Optional[Mapping[str, int]] = None,
    league_format: str = "redraft",
    limit: int = 5,
) -> List[Dict]:
    """Find small edits that move a proposed trade closer to fair value."""
    original = analyze_trade(
        board,
        give_player_ids=give_player_ids,
        receive_player_ids=receive_player_ids,
        my_roster_ids=my_roster_ids,
        partner_roster_ids=partner_roster_ids,
        unavailable_player_ids=unavailable_player_ids,
        roster_targets=roster_targets,
        league_format=league_format,
    )
    if abs(original.value_edge_percent) < 8:
        return []

    by_id = {player.player_id: player for player in board.players}

    def ranked_pool(
        roster_ids: Sequence[str],
        excluded: Sequence[str],
    ) -> List[str]:
        excluded_ids = set(excluded)
        return [
            player.player_id
            for player in sorted(
                (
                    by_id[player_id]
                    for player_id in roster_ids
                    if player_id in by_id
                    and player_id not in excluded_ids
                    and by_id[player_id].position not in {"K", "DEF"}
                ),
                key=lambda player: player_trade_value(
                    player,
                    league_format=league_format,
                ),
                reverse=True,
            )[:12]
        ]

    give_variants = {tuple(give_player_ids)}
    receive_variants = {tuple(receive_player_ids)}
    if original.value_edge_percent > 0:
        # The user is getting the better value: offer an additional piece or
        # ask for fewer players.
        room = max(4 - len(give_player_ids), 0)
        pool = ranked_pool(my_roster_ids, give_player_ids)
        for count in range(1, min(room, 2) + 1):
            for additions in itertools.combinations(pool, count):
                give_variants.add(tuple(give_player_ids) + additions)
        if len(receive_player_ids) > 1:
            for removed in receive_player_ids:
                receive_variants.add(
                    tuple(
                        player_id
                        for player_id in receive_player_ids
                        if player_id != removed
                    )
                )
    else:
        # The user is overpaying: request an additional piece or remove one
        # of the players being offered.
        room = max(4 - len(receive_player_ids), 0)
        pool = ranked_pool(partner_roster_ids, receive_player_ids)
        for count in range(1, min(room, 2) + 1):
            for additions in itertools.combinations(pool, count):
                receive_variants.add(tuple(receive_player_ids) + additions)
        if len(give_player_ids) > 1:
            for removed in give_player_ids:
                give_variants.add(
                    tuple(
                        player_id
                        for player_id in give_player_ids
                        if player_id != removed
                    )
                )

    candidates = []
    original_signature = (tuple(give_player_ids), tuple(receive_player_ids))
    for give in give_variants:
        for receive in receive_variants:
            if not give or not receive or (give, receive) == original_signature:
                continue
            analysis = analyze_trade(
                board,
                give_player_ids=give,
                receive_player_ids=receive,
                my_roster_ids=my_roster_ids,
                partner_roster_ids=partner_roster_ids,
                unavailable_player_ids=unavailable_player_ids,
                roster_targets=roster_targets,
                league_format=league_format,
            )
            if abs(analysis.value_edge_percent) >= abs(
                original.value_edge_percent
            ) - 2:
                continue
            if analysis.my_roster_change < -3.5:
                continue
            if analysis.partner_roster_change < -3.5:
                continue
            edits = len(set(give).symmetric_difference(give_player_ids))
            edits += len(
                set(receive).symmetric_difference(receive_player_ids)
            )
            rank_score = (
                analysis.fairness_score
                + 0.35 * analysis.realism_score
                - 7.5 * edits
            )
            candidates.append(
                {
                    "rank_score": round(rank_score, 2),
                    "edits": edits,
                    "analysis": analysis_to_dict(analysis),
                }
            )
    candidates.sort(
        key=lambda item: (
            item["rank_score"],
            item["analysis"]["fairness_score"],
            item["analysis"]["realism_score"],
        ),
        reverse=True,
    )
    unique = []
    signatures = set()
    for candidate in candidates:
        analysis = candidate["analysis"]
        signature = (
            tuple(player["player_id"] for player in analysis["give"]),
            tuple(player["player_id"] for player in analysis["receive"]),
        )
        if signature in signatures:
            continue
        signatures.add(signature)
        unique.append(candidate)
        if len(unique) >= max(1, min(limit, 10)):
            break
    return unique
