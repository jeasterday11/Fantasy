"""CSV input and output helpers."""

import csv
import math
import re
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple

import numpy as np

from .models import Lineup, Player


PLAYER_COLUMN_ALIASES = {
    "id": ("id", "player id"),
    "name": ("name", "player name"),
    "position": ("position", "pos"),
    "salary": ("salary",),
    "team": ("team", "teamabbrev", "team abbrev"),
    "opponent": ("opponent", "opp"),
    "projection": (
        "projection",
        "projected points",
        "projectedpoints",
        "avgpointspergame",
        "fppg",
    ),
    "ownership": ("ownership", "projected ownership", "projectedownership"),
}


def _parse_positions(raw: str) -> frozenset:
    positions = {
        position.strip().upper()
        for position in re.split(r"[/,|;]+", raw)
        if position.strip()
    }
    if not positions:
        raise ValueError("position cannot be empty")
    return frozenset(positions)


def _parse_ownership(raw: str) -> float:
    text = raw.strip().rstrip("%")
    if not text:
        return 0.0
    value = float(text)
    if value > 1.0:
        value /= 100.0
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"ownership must be between 0 and 1 (or 0% and 100%): {raw}")
    return value


def _normalized_header(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _resolve_columns(headers: Sequence[str]) -> Dict[str, str]:
    normalized = {_normalized_header(header): header for header in headers}
    resolved = {}
    for canonical, aliases in PLAYER_COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                resolved[canonical] = normalized[alias]
                break
    required = {"id", "name", "position", "salary", "team", "projection"}
    missing = sorted(required - set(resolved))
    has_game_info = "game info" in normalized or "game" in normalized
    if "opponent" not in resolved and not has_game_info:
        missing.append("opponent (or Game Info)")
    if missing:
        raise ValueError(
            f"player CSV is missing required columns: {', '.join(missing)}"
        )
    if "opponent" not in resolved:
        resolved["game_info"] = (
            normalized["game info"] if "game info" in normalized else normalized["game"]
        )
    return resolved


def _opponent_from_game_info(game_info: str, team: str) -> str:
    matchup = game_info.strip().split(maxsplit=1)[0].upper()
    parts = re.split(r"[@V]", matchup)
    if len(parts) != 2 or team not in parts:
        raise ValueError(
            f"cannot derive opponent for team {team!r} from Game Info {game_info!r}"
        )
    return parts[1] if parts[0] == team else parts[0]


def load_players(path: Path) -> List[Player]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        columns = _resolve_columns(headers)
        scenario_columns = sorted(
            header
            for header in headers
            if _normalized_header(header).startswith("scenario_")
        )
        players: List[Player] = []
        seen_ids = set()
        for line_number, row in enumerate(reader, start=2):
            try:
                player_id = row[columns["id"]].strip()
                if not player_id:
                    raise ValueError("id cannot be empty")
                if player_id in seen_ids:
                    raise ValueError(f"duplicate id {player_id!r}")
                seen_ids.add(player_id)
                name = row[columns["name"]].strip()
                team = row[columns["team"]].strip().upper()
                if not name or not team:
                    raise ValueError("name and team cannot be empty")
                opponent = (
                    row[columns["opponent"]].strip().upper()
                    if "opponent" in columns
                    else _opponent_from_game_info(row[columns["game_info"]], team)
                )
                if not opponent:
                    raise ValueError("opponent cannot be empty")
                salary = int(row[columns["salary"]])
                projection = float(row[columns["projection"]])
                if salary < 0:
                    raise ValueError("salary cannot be negative")
                if not math.isfinite(projection):
                    raise ValueError("projection must be finite")
                scenarios = {
                    column: float(row[column])
                    for column in scenario_columns
                    if row.get(column, "").strip()
                }
                if scenarios and len(scenarios) != len(scenario_columns):
                    raise ValueError("every scenario column must have a value")
                if not all(math.isfinite(value) for value in scenarios.values()):
                    raise ValueError("scenario values must be finite")
                players.append(
                    Player(
                        player_id=player_id,
                        name=name,
                        positions=_parse_positions(row[columns["position"]]),
                        salary=salary,
                        team=team,
                        opponent=opponent,
                        projection=projection,
                        ownership=_parse_ownership(
                            row.get(columns.get("ownership", ""), "")
                        ),
                        scenarios=scenarios,
                    )
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"invalid player CSV row {line_number}: {exc}"
                ) from exc
    if not players:
        raise ValueError("player CSV contains no players")
    return players


def load_covariance(path: Path, players: Sequence[Player]) -> np.ndarray:
    """Load either a sparse long-form or square covariance CSV."""
    player_ids = [player.player_id for player in players]
    id_to_index = {player_id: index for index, player_id in enumerate(player_ids)}
    covariance = np.zeros((len(players), len(players)), dtype=float)

    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        if {"player_id_a", "player_id_b", "covariance"}.issubset(headers):
            for line_number, row in enumerate(reader, start=2):
                left = row["player_id_a"].strip()
                right = row["player_id_b"].strip()
                if left not in id_to_index or right not in id_to_index:
                    raise ValueError(
                        f"covariance row {line_number} references unknown player"
                    )
                value = float(row["covariance"])
                i, j = id_to_index[left], id_to_index[right]
                covariance[i, j] = value
                covariance[j, i] = value
        else:
            if not headers or headers[0] not in {"id", "player_id"}:
                raise ValueError(
                    "covariance CSV must be long-form "
                    "(player_id_a,player_id_b,covariance) or a square matrix"
                )
            matrix_columns = headers[1:]
            unknown_columns = sorted(set(matrix_columns) - set(player_ids))
            if unknown_columns:
                raise ValueError(
                    "covariance matrix has unknown player columns: "
                    + ", ".join(unknown_columns)
                )
            seen_rows = set()
            for line_number, row in enumerate(reader, start=2):
                row_id = row[headers[0]].strip()
                if row_id not in id_to_index:
                    raise ValueError(
                        f"covariance row {line_number} references unknown player {row_id}"
                    )
                seen_rows.add(row_id)
                i = id_to_index[row_id]
                for column in matrix_columns:
                    covariance[i, id_to_index[column]] = float(row[column])
            if set(matrix_columns) != seen_rows:
                raise ValueError("square covariance matrix row and column IDs differ")

    if not np.all(np.isfinite(covariance)):
        raise ValueError("covariance contains non-finite values")
    if not np.allclose(covariance, covariance.T, atol=1e-8):
        raise ValueError("covariance matrix must be symmetric")
    return covariance


def covariance_from_scenarios(
    players: Sequence[Player], shrinkage: float = 0.1
) -> np.ndarray:
    """Estimate a regularized covariance matrix from shared scenario columns."""
    names = scenario_names(players)
    if len(names) < 2:
        raise ValueError(
            "at least two scenario_* columns are required to estimate covariance"
        )
    if not 0.0 <= shrinkage <= 1.0:
        raise ValueError("covariance shrinkage must be between 0 and 1")
    outcomes = np.array(
        [[player.scenarios[name] for name in names] for player in players],
        dtype=float,
    )
    sample = np.atleast_2d(np.cov(outcomes, rowvar=True, ddof=1))
    diagonal = np.diag(np.diag(sample))
    regularized = (1.0 - shrinkage) * sample + shrinkage * diagonal
    return (regularized + regularized.T) / 2.0


def write_lineups(path: Path, lineups: Iterable[Lineup]) -> None:
    columns = [
        "lineup",
        "slot",
        "id",
        "name",
        "position",
        "salary",
        "team",
        "opponent",
        "projection",
        "ownership",
        "lineup_salary",
        "lineup_projection",
        "lineup_covariance",
        "lineup_minimum_scenario",
        "solver_optimal",
        "solver_message",
    ]
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for lineup_number, lineup in enumerate(lineups, start=1):
            for assignment in lineup.assignments:
                player = assignment.player
                writer.writerow(
                    {
                        "lineup": lineup_number,
                        "slot": assignment.slot,
                        "id": player.player_id,
                        "name": player.name,
                        "position": "/".join(sorted(player.positions)),
                        "salary": player.salary,
                        "team": player.team,
                        "opponent": player.opponent,
                        "projection": f"{player.projection:.4f}",
                        "ownership": f"{player.ownership:.6f}",
                        "lineup_salary": lineup.salary,
                        "lineup_projection": f"{lineup.projected_points:.4f}",
                        "lineup_covariance": f"{lineup.covariance:.4f}",
                        "lineup_minimum_scenario": (
                            ""
                            if lineup.minimum_scenario is None
                            else f"{lineup.minimum_scenario:.4f}"
                        ),
                        "solver_optimal": lineup.solver_optimal,
                        "solver_message": lineup.solver_message,
                    }
                )


def write_wide_lineups(path: Path, lineups: Sequence[Lineup]) -> None:
    """Write one lineup per row with a column for each roster slot."""
    if not lineups:
        raise ValueError("at least one lineup is required")
    slots = [assignment.slot for assignment in lineups[0].assignments]
    columns = [
        "lineup",
        *slots,
        "salary",
        "projection",
        "ownership_sum",
        "covariance",
        "minimum_scenario",
        "solver_optimal",
        "solver_message",
    ]
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for lineup_number, lineup in enumerate(lineups, start=1):
            assignments = {item.slot: item.player for item in lineup.assignments}
            writer.writerow(
                {
                    "lineup": lineup_number,
                    **{
                        slot: (
                            f"{assignments[slot].name} "
                            f"({assignments[slot].player_id})"
                        )
                        for slot in slots
                    },
                    "salary": lineup.salary,
                    "projection": f"{lineup.projected_points:.4f}",
                    "ownership_sum": f"{lineup.ownership_sum:.6f}",
                    "covariance": f"{lineup.covariance:.4f}",
                    "minimum_scenario": (
                        ""
                        if lineup.minimum_scenario is None
                        else f"{lineup.minimum_scenario:.4f}"
                    ),
                    "solver_optimal": lineup.solver_optimal,
                    "solver_message": lineup.solver_message,
                }
            )


def scenario_names(players: Sequence[Player]) -> Tuple[str, ...]:
    sets = [set(player.scenarios) for player in players]
    if not any(sets):
        return ()
    expected = sets[0]
    if any(names != expected for names in sets[1:]):
        raise ValueError("all players must contain the same scenario columns")
    return tuple(sorted(expected))
