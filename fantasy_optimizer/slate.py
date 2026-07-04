"""Projection-feed merging, slate validation, and platform upload export."""

import csv
import json
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from .io import load_players, scenario_names
from .live import load_lineup_assignments, write_adjusted_players
from .models import OptimizationConfig, Player, Ruleset
from .optimizer import OptimizationError, optimize_lineups


PROJECTION_ALIASES = (
    "projection",
    "projected points",
    "projectedpoints",
    "fpts",
    "median",
)
OWNERSHIP_ALIASES = (
    "ownership",
    "projected ownership",
    "projectedownership",
    "own%",
)


@dataclass(frozen=True)
class ProjectionFeedRow:
    player_id: str
    name: str
    team: str
    projection: float
    ownership: Optional[float]
    scenarios: Mapping[str, float]


@dataclass(frozen=True)
class MergeResult:
    players: Tuple[Player, ...]
    matched_count: int
    missing_salary_ids: Tuple[str, ...]
    extra_feed_ids: Tuple[str, ...]


@dataclass(frozen=True)
class SlateValidation:
    player_count: int
    team_count: int
    scenario_count: int
    ownership_sum: float
    salary_min: int
    salary_max: int
    eligible_by_slot: Mapping[str, int]
    feasible: bool
    feasibility_error: str
    warnings: Tuple[str, ...]


def _normalized_headers(headers: Sequence[str]) -> Dict[str, str]:
    return {
        re.sub(r"\s+", " ", header.strip().lower()): header for header in headers
    }


def _first_header(
    normalized: Mapping[str, str], aliases: Sequence[str]
) -> Optional[str]:
    return next((normalized[alias] for alias in aliases if alias in normalized), None)


def _parse_optional_ownership(raw: str) -> Optional[float]:
    text = raw.strip().rstrip("%")
    if not text:
        return None
    value = float(text)
    if value > 1:
        value /= 100.0
    if not 0 <= value <= 1:
        raise ValueError("ownership must be between 0 and 1 or 0% and 100%")
    return value


def load_projection_feed(path: Path) -> List[ProjectionFeedRow]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        normalized = _normalized_headers(headers)
        id_header = _first_header(normalized, ("id", "player id", "player_id"))
        name_header = _first_header(normalized, ("name", "player name"))
        team_header = _first_header(
            normalized, ("team", "teamabbrev", "team abbrev")
        )
        projection_header = _first_header(normalized, PROJECTION_ALIASES)
        ownership_header = _first_header(normalized, OWNERSHIP_ALIASES)
        if projection_header is None:
            raise ValueError("projection feed has no recognized projection column")
        if id_header is None and name_header is None:
            raise ValueError("projection feed requires an ID or name column")
        scenario_columns = sorted(
            header
            for header in headers
            if header.strip().lower().startswith("scenario_")
        )
        rows = []
        seen_keys = set()
        for line_number, row in enumerate(reader, start=2):
            player_id = row[id_header].strip() if id_header else ""
            name = row[name_header].strip() if name_header else ""
            team = row[team_header].strip().upper() if team_header else ""
            key = ("id", player_id) if player_id else ("name", name.lower(), team)
            if key in seen_keys:
                raise ValueError(f"duplicate projection-feed key on row {line_number}")
            seen_keys.add(key)
            try:
                projection = float(row[projection_header])
                ownership = (
                    _parse_optional_ownership(row[ownership_header])
                    if ownership_header
                    else None
                )
                scenarios = {
                    column: float(row[column])
                    for column in scenario_columns
                    if row.get(column, "").strip()
                }
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"invalid projection-feed row {line_number}: {exc}"
                ) from exc
            if not math.isfinite(projection):
                raise ValueError(f"non-finite projection on row {line_number}")
            if scenarios and len(scenarios) != len(scenario_columns):
                raise ValueError(
                    f"incomplete scenario values on projection row {line_number}"
                )
            if not all(math.isfinite(value) for value in scenarios.values()):
                raise ValueError(f"non-finite scenario on row {line_number}")
            rows.append(
                ProjectionFeedRow(
                    player_id=player_id,
                    name=name,
                    team=team,
                    projection=projection,
                    ownership=ownership,
                    scenarios=scenarios,
                )
            )
    if not rows:
        raise ValueError("projection feed contains no rows")
    return rows


def _name_key(name: str, team: str) -> Tuple[str, str]:
    normalized_name = re.sub(r"[^a-z0-9]", "", name.lower())
    return normalized_name, team.upper()


def merge_projection_feed(
    salary_players: Sequence[Player],
    feed_rows: Sequence[ProjectionFeedRow],
    *,
    allow_missing: bool = False,
) -> MergeResult:
    by_id = {
        row.player_id: row for row in feed_rows if row.player_id
    }
    by_name = {
        _name_key(row.name, row.team): row
        for row in feed_rows
        if row.name
    }
    rows_by_name: Dict[str, List[ProjectionFeedRow]] = {}
    for row in feed_rows:
        if row.name:
            rows_by_name.setdefault(_name_key(row.name, "")[0], []).append(row)
    unique_name = {
        name: rows[0] for name, rows in rows_by_name.items() if len(rows) == 1
    }
    used = set()
    merged = []
    missing = []
    for player in salary_players:
        row = by_id.get(player.player_id)
        if row is None:
            row = by_name.get(_name_key(player.name, player.team))
        if row is None:
            row = unique_name.get(_name_key(player.name, "")[0])
        if row is None:
            missing.append(player.player_id)
            merged.append(player)
            continue
        used.add(id(row))
        merged.append(
            replace(
                player,
                projection=row.projection,
                ownership=(
                    player.ownership if row.ownership is None else row.ownership
                ),
                scenarios=(
                    dict(player.scenarios)
                    if not row.scenarios
                    else dict(row.scenarios)
                ),
            )
        )
    if missing and not allow_missing:
        raise ValueError(
            "projection feed is missing salary-pool players: "
            + ", ".join(sorted(missing))
        )
    extra = tuple(
        sorted(
            row.player_id or f"{row.name}|{row.team}"
            for row in feed_rows
            if id(row) not in used
        )
    )
    return MergeResult(
        players=tuple(merged),
        matched_count=len(salary_players) - len(missing),
        missing_salary_ids=tuple(sorted(missing)),
        extra_feed_ids=extra,
    )


def validate_player_pool(
    players: Sequence[Player], ruleset: Ruleset
) -> SlateValidation:
    warnings = []
    eligible_by_slot = {
        slot.name: sum(slot.accepts(player) for player in players)
        for slot in ruleset.slots
    }
    empty_slots = [
        slot for slot, count in eligible_by_slot.items() if count == 0
    ]
    if empty_slots:
        warnings.append("no eligible players for slots: " + ", ".join(empty_slots))
    try:
        scenarios = scenario_names(players)
    except ValueError as exc:
        scenarios = ()
        warnings.append(str(exc))
    ownership_sum = float(sum(player.ownership for player in players))
    if ownership_sum == 0:
        warnings.append("all ownership values are zero")
    elif ownership_sum < ruleset.roster_size * 0.5:
        warnings.append("ownership sum is unusually low for the roster size")
    feasible = False
    feasibility_error = ""
    try:
        optimize_lineups(
            players,
            ruleset,
            config=OptimizationConfig(mode="projection", lineup_count=1),
        )
        feasible = True
    except (OptimizationError, ValueError) as exc:
        feasibility_error = str(exc)
    if not feasible:
        warnings.append("no legal salary-cap lineup could be generated")
    salaries = [player.salary for player in players]
    return SlateValidation(
        player_count=len(players),
        team_count=len({player.team for player in players}),
        scenario_count=len(scenarios),
        ownership_sum=ownership_sum,
        salary_min=min(salaries) if salaries else 0,
        salary_max=max(salaries) if salaries else 0,
        eligible_by_slot=eligible_by_slot,
        feasible=feasible,
        feasibility_error=feasibility_error,
        warnings=tuple(warnings),
    )


def write_validation_report(path: Path, validation: SlateValidation) -> None:
    report = {
        "player_count": validation.player_count,
        "team_count": validation.team_count,
        "scenario_count": validation.scenario_count,
        "ownership_sum": validation.ownership_sum,
        "salary_min": validation.salary_min,
        "salary_max": validation.salary_max,
        "eligible_by_slot": dict(validation.eligible_by_slot),
        "feasible": validation.feasible,
        "feasibility_error": validation.feasibility_error,
        "warnings": list(validation.warnings),
    }
    with Path(path).open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")


def prepare_player_pool(
    salary_path: Path,
    projection_path: Path,
    ruleset: Ruleset,
    *,
    allow_missing: bool = False,
) -> Tuple[MergeResult, SlateValidation]:
    salaries = load_players(salary_path)
    feed = load_projection_feed(projection_path)
    merged = merge_projection_feed(salaries, feed, allow_missing=allow_missing)
    validation = validate_player_pool(merged.players, ruleset)
    return merged, validation


def write_prepared_players(path: Path, result: MergeResult) -> None:
    write_adjusted_players(path, result.players)


def _platform_slot_names(ruleset: Ruleset) -> List[str]:
    return [re.sub(r"\d+$", "", slot.name) for slot in ruleset.slots]


def _lineup_values(
    lineup: Mapping[str, str],
    ruleset: Ruleset,
    players_by_id: Mapping[str, Player],
) -> List[str]:
    values = []
    for slot in ruleset.slots:
        player_id = lineup[slot.name]
        if player_id not in players_by_id:
            raise ValueError(f"lineup references unknown player {player_id!r}")
        player = players_by_id[player_id]
        if not slot.accepts(player):
            raise ValueError(
                f"player {player_id!r} is not eligible for slot {slot.name}"
            )
        values.append(f"{player.name} ({player.player_id})")
    return values


def write_draftkings_upload(
    path: Path,
    lineup_file: Path,
    players: Sequence[Player],
    ruleset: Ruleset,
    *,
    entry_template: Optional[Path] = None,
) -> None:
    lineups = load_lineup_assignments(lineup_file)
    players_by_id = {player.player_id: player for player in players}
    expected_slots = {slot.name for slot in ruleset.slots}
    for lineup_number, lineup in enumerate(lineups, start=1):
        if set(lineup) != expected_slots:
            raise ValueError(f"lineup {lineup_number} does not match the ruleset slots")
    roster_headers = _platform_slot_names(ruleset)
    roster_values = [
        _lineup_values(lineup, ruleset, players_by_id) for lineup in lineups
    ]

    if entry_template is None:
        with Path(path).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(roster_headers)
            writer.writerows(roster_values)
        return

    with Path(entry_template).open(newline="", encoding="utf-8-sig") as handle:
        template_rows = list(csv.reader(handle))
    if not template_rows:
        raise ValueError("entry template is empty")
    header = template_rows[0]
    data_rows = template_rows[1:]
    if len(data_rows) != len(lineups):
        raise ValueError(
            f"entry template has {len(data_rows)} rows but {len(lineups)} "
            "lineups were generated"
        )
    used = set()
    roster_indices = []
    for roster_header in roster_headers:
        index = next(
            (
                candidate
                for candidate, value in enumerate(header)
                if candidate not in used
                and value.strip().upper() == roster_header.upper()
            ),
            None,
        )
        if index is None:
            raise ValueError(
                f"entry template is missing roster column {roster_header!r}"
            )
        used.add(index)
        roster_indices.append(index)

    for row_index, (row, values) in enumerate(
        zip(data_rows, roster_values), start=2
    ):
        if len(row) < len(header):
            row.extend([""] * (len(header) - len(row)))
        for column_index, value in zip(roster_indices, values):
            row[column_index] = value
        if len(row) != len(header):
            raise ValueError(f"template row {row_index} has too many columns")

    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(data_rows)
