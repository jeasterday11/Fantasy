"""Structured live updates and slot-preserving late-swap optimization."""

import csv
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .models import Lineup, OptimizationConfig, Player, Ruleset
from .optimizer import optimize_lineups


ALLOWED_STATUSES = {
    "active",
    "available",
    "questionable",
    "limited",
    "out",
    "locked",
}


@dataclass(frozen=True)
class PlayerUpdate:
    player_id: str
    status: str
    projection_multiplier: float = 1.0
    projection_delta: float = 0.0
    ownership_multiplier: float = 1.0
    event_time: str = ""
    note: str = ""


@dataclass(frozen=True)
class LivePlayerAudit:
    player_id: str
    status: str
    original_projection: float
    adjusted_projection: float
    original_ownership: float
    adjusted_ownership: float
    update_count: int
    latest_event_time: str
    latest_note: str


@dataclass(frozen=True)
class LiveSlate:
    players: Tuple[Player, ...]
    locked_player_ids: frozenset
    excluded_player_ids: frozenset
    audits: Tuple[LivePlayerAudit, ...]


@dataclass(frozen=True)
class LateSwapResult:
    lineups: Tuple[Lineup, ...]
    locked_counts: Tuple[int, ...]
    changed_counts: Tuple[int, ...]


def _optional_float(row: Mapping[str, str], column: str, default: float) -> float:
    raw = row.get(column, "").strip()
    return default if not raw else float(raw)


def load_player_updates(path: Path) -> List[PlayerUpdate]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"id", "status"}
        missing = sorted(required - set(reader.fieldnames or []))
        if missing:
            raise ValueError(
                f"update CSV is missing required columns: {', '.join(missing)}"
            )
        updates = []
        for line_number, row in enumerate(reader, start=2):
            try:
                player_id = row["id"].strip()
                status = row["status"].strip().lower()
                projection_multiplier = _optional_float(
                    row, "projection_multiplier", 1.0
                )
                projection_delta = _optional_float(row, "projection_delta", 0.0)
                ownership_multiplier = _optional_float(
                    row, "ownership_multiplier", 1.0
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"invalid live update row {line_number}: {exc}"
                ) from exc
            if not player_id:
                raise ValueError(f"empty player ID on update row {line_number}")
            if status not in ALLOWED_STATUSES:
                raise ValueError(
                    f"invalid status {status!r} on update row {line_number}"
                )
            values = (
                projection_multiplier,
                projection_delta,
                ownership_multiplier,
            )
            if not all(math.isfinite(value) for value in values):
                raise ValueError(f"non-finite adjustment on row {line_number}")
            if projection_multiplier < 0 or ownership_multiplier < 0:
                raise ValueError(f"multipliers cannot be negative on row {line_number}")
            updates.append(
                PlayerUpdate(
                    player_id=player_id,
                    status=status,
                    projection_multiplier=projection_multiplier,
                    projection_delta=projection_delta,
                    ownership_multiplier=ownership_multiplier,
                    event_time=row.get("event_time", "").strip(),
                    note=row.get("note", "").strip(),
                )
            )
    return updates


def apply_player_updates(
    players: Sequence[Player], updates: Sequence[PlayerUpdate]
) -> LiveSlate:
    originals = {player.player_id: player for player in players}
    adjusted = dict(originals)
    statuses = {player.player_id: "active" for player in players}
    counts = {player.player_id: 0 for player in players}
    latest_time = {player.player_id: "" for player in players}
    latest_note = {player.player_id: "" for player in players}

    for update in updates:
        if update.player_id not in adjusted:
            raise ValueError(
                f"live update references unknown player {update.player_id!r}"
            )
        player = adjusted[update.player_id]
        projection = (
            player.projection * update.projection_multiplier
            + update.projection_delta
        )
        scenarios = {
            name: value * update.projection_multiplier + update.projection_delta
            for name, value in player.scenarios.items()
        }
        ownership = float(
            np.clip(player.ownership * update.ownership_multiplier, 0.0, 1.0)
        )
        adjusted[update.player_id] = replace(
            player,
            projection=projection,
            ownership=ownership,
            scenarios=scenarios,
        )
        statuses[update.player_id] = update.status
        counts[update.player_id] += 1
        latest_time[update.player_id] = update.event_time
        latest_note[update.player_id] = update.note

    ordered_players = tuple(adjusted[player.player_id] for player in players)
    audits = tuple(
        LivePlayerAudit(
            player_id=player.player_id,
            status=statuses[player.player_id],
            original_projection=originals[player.player_id].projection,
            adjusted_projection=adjusted[player.player_id].projection,
            original_ownership=originals[player.player_id].ownership,
            adjusted_ownership=adjusted[player.player_id].ownership,
            update_count=counts[player.player_id],
            latest_event_time=latest_time[player.player_id],
            latest_note=latest_note[player.player_id],
        )
        for player in players
    )
    return LiveSlate(
        players=ordered_players,
        locked_player_ids=frozenset(
            player_id for player_id, status in statuses.items() if status == "locked"
        ),
        excluded_player_ids=frozenset(
            player_id for player_id, status in statuses.items() if status == "out"
        ),
        audits=audits,
    )


def load_lineup_assignments(path: Path) -> List[Dict[str, str]]:
    """Load slot-to-player mappings from the optimizer's long audit CSV."""
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"lineup", "slot", "id"}
        missing = sorted(required - set(reader.fieldnames or []))
        if missing:
            raise ValueError(
                f"lineup CSV is missing required columns: {', '.join(missing)}"
            )
        grouped: Dict[int, Dict[str, str]] = {}
        for line_number, row in enumerate(reader, start=2):
            try:
                lineup_number = int(row["lineup"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"invalid lineup number on row {line_number}"
                ) from exc
            slot = row["slot"].strip()
            player_id = row["id"].strip()
            if not slot or not player_id:
                raise ValueError(f"empty slot or player ID on row {line_number}")
            lineup = grouped.setdefault(lineup_number, {})
            if slot in lineup:
                raise ValueError(
                    f"lineup {lineup_number} contains duplicate slot {slot}"
                )
            lineup[slot] = player_id
    if not grouped:
        raise ValueError("lineup CSV contains no lineups")
    return [grouped[number] for number in sorted(grouped)]


def late_swap_lineups(
    live_slate: LiveSlate,
    ruleset: Ruleset,
    existing_lineups: Sequence[Mapping[str, str]],
    base_config: OptimizationConfig,
    covariance: Optional[np.ndarray] = None,
) -> LateSwapResult:
    if not existing_lineups:
        raise ValueError("at least one existing lineup is required")
    player_ids = {player.player_id for player in live_slate.players}
    expected_slots = {slot.name for slot in ruleset.slots}
    output = []
    locked_counts = []
    changed_counts = []

    for lineup_number, existing in enumerate(existing_lineups, start=1):
        if set(existing) != expected_slots:
            missing = sorted(expected_slots - set(existing))
            extra = sorted(set(existing) - expected_slots)
            raise ValueError(
                f"lineup {lineup_number} slot mismatch; "
                f"missing={missing}, extra={extra}"
            )
        existing_ids = list(existing.values())
        if len(existing_ids) != len(set(existing_ids)):
            raise ValueError(f"lineup {lineup_number} contains duplicate players")
        unknown = sorted(set(existing_ids) - player_ids)
        if unknown:
            raise ValueError(
                f"lineup {lineup_number} references unknown players: "
                + ", ".join(unknown)
            )
        locked_assignments = {
            slot: player_id
            for slot, player_id in existing.items()
            if player_id in live_slate.locked_player_ids
        }
        unavailable_started = live_slate.locked_player_ids - set(existing_ids)
        excluded = (
            set(base_config.excluded_player_ids)
            | set(live_slate.excluded_player_ids)
            | set(unavailable_started)
        )
        config = replace(
            base_config,
            lineup_count=1,
            locked_assignments=locked_assignments,
            excluded_player_ids=frozenset(excluded),
        )
        lineup = optimize_lineups(
            live_slate.players,
            ruleset,
            config=config,
            covariance=covariance,
        )[0]
        new_by_slot = {
            assignment.slot: assignment.player.player_id
            for assignment in lineup.assignments
        }
        output.append(lineup)
        locked_counts.append(len(locked_assignments))
        changed_counts.append(
            sum(existing[slot] != new_by_slot[slot] for slot in expected_slots)
        )
    return LateSwapResult(
        tuple(output), tuple(locked_counts), tuple(changed_counts)
    )


def write_live_audit(path: Path, live_slate: LiveSlate) -> None:
    columns = list(LivePlayerAudit.__dataclass_fields__)
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for audit in live_slate.audits:
            writer.writerow(
                {column: getattr(audit, column) for column in columns}
            )


def write_adjusted_players(path: Path, players: Sequence[Player]) -> None:
    scenario_columns = sorted(
        {name for player in players for name in player.scenarios}
    )
    columns = [
        "id",
        "name",
        "position",
        "salary",
        "team",
        "opponent",
        "projection",
        "ownership",
        *scenario_columns,
    ]
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for player in players:
            writer.writerow(
                {
                    "id": player.player_id,
                    "name": player.name,
                    "position": "/".join(sorted(player.positions)),
                    "salary": player.salary,
                    "team": player.team,
                    "opponent": player.opponent,
                    "projection": player.projection,
                    "ownership": player.ownership,
                    **player.scenarios,
                }
            )
