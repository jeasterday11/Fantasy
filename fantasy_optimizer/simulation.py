"""Contest field generation and payout-aware scenario simulation."""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .io import scenario_names
from .models import Assignment, Lineup, Player, Ruleset


@dataclass(frozen=True)
class PayoutBand:
    rank_min: int
    rank_max: int
    payout: float


@dataclass(frozen=True)
class LineupSimulation:
    lineup_number: int
    expected_payout: float
    expected_profit: float
    expected_roi: float
    cash_probability: float
    profit_probability: float
    first_place_probability: float
    average_rank: float
    profit_p10: float
    profit_p50: float
    profit_p90: float
    duplicate_entries: int


@dataclass(frozen=True)
class PortfolioSimulation:
    expected_payout: float
    expected_profit: float
    expected_roi: float
    profitable_scenario_probability: float
    profit_p10: float
    profit_p50: float
    profit_p90: float


@dataclass(frozen=True)
class ContestSimulation:
    scenarios: Tuple[str, ...]
    lineups: Tuple[LineupSimulation, ...]
    portfolio: PortfolioSimulation


def load_payouts(path: Path) -> List[PayoutBand]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"rank_min", "rank_max", "payout"}
        missing = sorted(required - set(reader.fieldnames or []))
        if missing:
            raise ValueError(
                f"payout CSV is missing required columns: {', '.join(missing)}"
            )
        bands = []
        occupied = set()
        for line_number, row in enumerate(reader, start=2):
            try:
                rank_min = int(row["rank_min"])
                rank_max = int(row["rank_max"])
                payout = float(row["payout"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"invalid payout CSV row {line_number}: {exc}"
                ) from exc
            if rank_min < 1 or rank_max < rank_min:
                raise ValueError(f"invalid rank range on payout row {line_number}")
            if payout < 0 or not np.isfinite(payout):
                raise ValueError(f"invalid payout on row {line_number}")
            ranks = set(range(rank_min, rank_max + 1))
            if occupied.intersection(ranks):
                raise ValueError(f"overlapping rank ranges on payout row {line_number}")
            occupied.update(ranks)
            bands.append(PayoutBand(rank_min, rank_max, payout))
    if not bands:
        raise ValueError("payout CSV contains no payout bands")
    return sorted(bands, key=lambda band: band.rank_min)


def load_lineup_ids(path: Path) -> List[Tuple[str, ...]]:
    """Load the optimizer's long-form audit CSV."""
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"lineup", "id"}
        missing = sorted(required - set(reader.fieldnames or []))
        if missing:
            raise ValueError(
                f"lineup CSV is missing required columns: {', '.join(missing)}"
            )
        grouped: Dict[int, List[str]] = {}
        for line_number, row in enumerate(reader, start=2):
            try:
                lineup_number = int(row["lineup"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"invalid lineup number on row {line_number}"
                ) from exc
            player_id = row["id"].strip()
            if not player_id:
                raise ValueError(f"empty player ID on lineup row {line_number}")
            grouped.setdefault(lineup_number, []).append(player_id)
    if not grouped:
        raise ValueError("lineup CSV contains no lineups")
    lineups = []
    for lineup_number in sorted(grouped):
        ids = tuple(grouped[lineup_number])
        if len(ids) != len(set(ids)):
            raise ValueError(f"lineup {lineup_number} contains a duplicate player")
        lineups.append(ids)
    return lineups


def _weighted_choice(
    rng: np.random.Generator,
    candidate_indices: Sequence[int],
    players: Sequence[Player],
    ownership_power: float,
) -> int:
    weights = np.array(
        [max(players[index].ownership, 1e-6) for index in candidate_indices],
        dtype=float,
    )
    if ownership_power == 0:
        weights = np.ones_like(weights)
    else:
        weights = np.power(weights, ownership_power)
    weights /= weights.sum()
    return int(rng.choice(candidate_indices, p=weights))


def _passes_field_policy(
    lineup: Lineup,
    require_stack: bool,
    require_bring_back: bool,
    forbid_dst_vs_offense: bool,
) -> bool:
    players = lineup.players
    quarterbacks = [player for player in players if "QB" in player.positions]
    if require_stack or require_bring_back:
        if len(quarterbacks) != 1:
            return False
        quarterback = quarterbacks[0]
        if require_stack and not any(
            player.team == quarterback.team
            and player.positions.intersection({"WR", "TE"})
            for player in players
        ):
            return False
        if require_bring_back and not any(
            player.team == quarterback.opponent
            and player.positions.intersection({"RB", "WR", "TE"})
            for player in players
        ):
            return False
    if forbid_dst_vs_offense:
        defenses = [player for player in players if "DST" in player.positions]
        for defense in defenses:
            if any(
                player.team == defense.opponent
                and player.positions.intersection({"QB", "RB", "WR", "TE"})
                for player in players
            ):
                return False
    return True


def sample_field_lineups(
    players: Sequence[Player],
    ruleset: Ruleset,
    count: int,
    *,
    seed: int = 0,
    min_salary: int = 0,
    ownership_power: float = 1.0,
    stack_rate: float = 0.0,
    bring_back_rate: float = 0.0,
    forbid_dst_vs_offense: bool = False,
    attempts_per_lineup: int = 10_000,
) -> List[Lineup]:
    """Sample legal field entries using ownership-weighted slot selection."""
    if count < 1:
        raise ValueError("field lineup count must be at least 1")
    if not 0 <= min_salary <= ruleset.salary_cap:
        raise ValueError("minimum salary must be between 0 and the salary cap")
    if ownership_power < 0:
        raise ValueError("ownership_power cannot be negative")
    for name, rate in (("stack_rate", stack_rate), ("bring_back_rate", bring_back_rate)):
        if not 0.0 <= rate <= 1.0:
            raise ValueError(f"{name} must be between 0 and 1")

    eligible_by_slot = {
        slot_index: [
            player_index
            for player_index, player in enumerate(players)
            if slot.accepts(player)
        ]
        for slot_index, slot in enumerate(ruleset.slots)
    }
    empty_slots = [
        ruleset.slots[index].name
        for index, eligible in eligible_by_slot.items()
        if not eligible
    ]
    if empty_slots:
        raise ValueError(f"no eligible players for slots: {', '.join(empty_slots)}")
    slot_order = sorted(
        range(ruleset.roster_size),
        key=lambda index: (len(eligible_by_slot[index]), index),
    )
    rng = np.random.default_rng(seed)
    field: List[Lineup] = []

    for lineup_number in range(1, count + 1):
        require_stack = rng.random() < stack_rate
        require_bring_back = rng.random() < bring_back_rate
        for _attempt in range(attempts_per_lineup):
            chosen = set()
            assigned: Dict[int, int] = {}
            salary = 0
            failed = False
            for slot_index in slot_order:
                candidates = [
                    player_index
                    for player_index in eligible_by_slot[slot_index]
                    if player_index not in chosen
                    and salary + players[player_index].salary <= ruleset.salary_cap
                ]
                if not candidates:
                    failed = True
                    break
                player_index = _weighted_choice(
                    rng, candidates, players, ownership_power
                )
                chosen.add(player_index)
                assigned[slot_index] = player_index
                salary += players[player_index].salary
            if failed or salary < min_salary:
                continue
            selected_players = [players[index] for index in chosen]
            if len({player.team for player in selected_players}) < ruleset.min_teams:
                continue
            if ruleset.max_from_team is not None and any(
                sum(player.team == team for player in selected_players)
                > ruleset.max_from_team
                for team in {player.team for player in selected_players}
            ):
                continue
            assignments = tuple(
                Assignment(ruleset.slots[index].name, players[assigned[index]])
                for index in range(ruleset.roster_size)
            )
            scenarios = scenario_names(players)
            lineup = Lineup(
                assignments=assignments,
                salary=salary,
                projected_points=sum(player.projection for player in selected_players),
                ownership_sum=sum(player.ownership for player in selected_players),
                covariance=0.0,
                minimum_scenario=(
                    min(
                        sum(player.scenarios[name] for player in selected_players)
                        for name in scenarios
                    )
                    if scenarios
                    else None
                ),
                solver_objective=0.0,
            )
            if not _passes_field_policy(
                lineup,
                require_stack,
                require_bring_back,
                forbid_dst_vs_offense,
            ):
                continue
            field.append(lineup)
            break
        else:
            raise RuntimeError(
                f"could not sample field lineup {lineup_number}; loosen the "
                "salary or stacking policy"
            )
    return field


def _ids(lineup) -> Tuple[str, ...]:
    if isinstance(lineup, Lineup):
        return tuple(sorted(lineup.player_ids))
    return tuple(sorted(str(player_id) for player_id in lineup))


def _score_lineups(
    lineups: Sequence,
    players_by_id: Mapping[str, Player],
    scenarios: Sequence[str],
) -> np.ndarray:
    scores = np.empty((len(scenarios), len(lineups)), dtype=float)
    for lineup_index, lineup in enumerate(lineups):
        ids = _ids(lineup)
        if len(ids) != len(set(ids)):
            raise ValueError(f"lineup {lineup_index + 1} contains duplicate players")
        unknown = sorted(set(ids) - set(players_by_id))
        if unknown:
            raise ValueError(
                f"lineup {lineup_index + 1} references unknown players: "
                + ", ".join(unknown)
            )
        for scenario_index, scenario in enumerate(scenarios):
            scores[scenario_index, lineup_index] = sum(
                players_by_id[player_id].scenarios[scenario] for player_id in ids
            )
    return scores


def _payout_schedule(entry_count: int, bands: Sequence[PayoutBand]) -> np.ndarray:
    payouts = np.zeros(entry_count, dtype=float)
    for band in bands:
        start = band.rank_min - 1
        stop = min(band.rank_max, entry_count)
        if start < entry_count:
            payouts[start:stop] = band.payout
    return payouts


def _rank_and_pay(
    scores: np.ndarray, payout_schedule: np.ndarray
) -> Tuple[np.ndarray, np.ndarray]:
    order = np.argsort(-scores, kind="stable")
    sorted_scores = scores[order]
    payouts = np.zeros_like(scores, dtype=float)
    ranks = np.zeros_like(scores, dtype=float)
    start = 0
    while start < len(order):
        stop = start + 1
        while stop < len(order) and np.isclose(
            sorted_scores[stop], sorted_scores[start], rtol=1e-10, atol=1e-10
        ):
            stop += 1
        shared_payout = float(payout_schedule[start:stop].mean())
        shared_rank = (start + 1 + stop) / 2.0
        payouts[order[start:stop]] = shared_payout
        ranks[order[start:stop]] = shared_rank
        start = stop
    return payouts, ranks


def evaluate_contest(
    user_lineups: Sequence,
    field_lineups: Sequence,
    players: Sequence[Player],
    payout_bands: Sequence[PayoutBand],
    entry_fee: float,
) -> ContestSimulation:
    if not user_lineups:
        raise ValueError("at least one user lineup is required")
    if entry_fee < 0 or not np.isfinite(entry_fee):
        raise ValueError("entry fee must be a finite nonnegative number")
    scenarios = scenario_names(players)
    if not scenarios:
        raise ValueError("contest simulation requires scenario_* player columns")
    players_by_id = {player.player_id: player for player in players}
    all_lineups = list(user_lineups) + list(field_lineups)
    scores = _score_lineups(all_lineups, players_by_id, scenarios)
    payout_schedule = _payout_schedule(len(all_lineups), payout_bands)
    user_count = len(user_lineups)
    payouts = np.empty((len(scenarios), user_count), dtype=float)
    ranks = np.empty((len(scenarios), user_count), dtype=float)
    first = np.empty((len(scenarios), user_count), dtype=bool)

    for scenario_index in range(len(scenarios)):
        scenario_payouts, scenario_ranks = _rank_and_pay(
            scores[scenario_index], payout_schedule
        )
        payouts[scenario_index] = scenario_payouts[:user_count]
        ranks[scenario_index] = scenario_ranks[:user_count]
        first[scenario_index] = np.isclose(
            scores[scenario_index, :user_count],
            scores[scenario_index].max(),
        )

    profits = payouts - entry_fee
    lineup_keys = [_ids(lineup) for lineup in all_lineups]
    metrics = []
    for index in range(user_count):
        expected_profit = float(profits[:, index].mean())
        metrics.append(
            LineupSimulation(
                lineup_number=index + 1,
                expected_payout=float(payouts[:, index].mean()),
                expected_profit=expected_profit,
                expected_roi=(
                    expected_profit / entry_fee if entry_fee else float("nan")
                ),
                cash_probability=float((payouts[:, index] > 0).mean()),
                profit_probability=float((profits[:, index] > 0).mean()),
                first_place_probability=float(first[:, index].mean()),
                average_rank=float(ranks[:, index].mean()),
                profit_p10=float(np.quantile(profits[:, index], 0.10)),
                profit_p50=float(np.quantile(profits[:, index], 0.50)),
                profit_p90=float(np.quantile(profits[:, index], 0.90)),
                duplicate_entries=sum(
                    key == lineup_keys[index]
                    for other_index, key in enumerate(lineup_keys)
                    if other_index != index
                ),
            )
        )

    portfolio_profits = profits.sum(axis=1)
    expected_portfolio_profit = float(portfolio_profits.mean())
    total_fees = entry_fee * user_count
    portfolio = PortfolioSimulation(
        expected_payout=float(payouts.sum(axis=1).mean()),
        expected_profit=expected_portfolio_profit,
        expected_roi=(
            expected_portfolio_profit / total_fees if total_fees else float("nan")
        ),
        profitable_scenario_probability=float((portfolio_profits > 0).mean()),
        profit_p10=float(np.quantile(portfolio_profits, 0.10)),
        profit_p50=float(np.quantile(portfolio_profits, 0.50)),
        profit_p90=float(np.quantile(portfolio_profits, 0.90)),
    )
    return ContestSimulation(tuple(scenarios), tuple(metrics), portfolio)


def write_simulation_metrics(
    path: Path, simulation: ContestSimulation
) -> None:
    columns = list(LineupSimulation.__dataclass_fields__)
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for metric in simulation.lineups:
            writer.writerow(
                {column: getattr(metric, column) for column in columns}
            )
