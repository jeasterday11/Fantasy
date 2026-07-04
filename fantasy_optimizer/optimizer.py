"""Mixed-integer lineup optimization using SciPy's HiGHS backend."""

import math
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from .io import scenario_names
from .models import (
    Assignment,
    Lineup,
    OptimizationConfig,
    Player,
    Ruleset,
)


class OptimizationError(RuntimeError):
    """Raised when a valid lineup cannot be produced."""


@dataclass
class _Variable:
    name: str
    lower: float
    upper: float
    integer: int
    objective: float = 0.0


class _Model:
    def __init__(self) -> None:
        self.variables: List[_Variable] = []
        self.rows: List[Dict[int, float]] = []
        self.lower: List[float] = []
        self.upper: List[float] = []

    def add_variable(
        self,
        name: str,
        lower: float = 0.0,
        upper: float = 1.0,
        integer: int = 1,
        objective: float = 0.0,
    ) -> int:
        index = len(self.variables)
        self.variables.append(_Variable(name, lower, upper, integer, objective))
        return index

    def add_constraint(
        self,
        coefficients: Mapping[int, float],
        lower: float = -np.inf,
        upper: float = np.inf,
    ) -> None:
        cleaned = {
            index: value
            for index, value in coefficients.items()
            if abs(value) > 1e-12
        }
        self.rows.append(cleaned)
        self.lower.append(lower)
        self.upper.append(upper)

    def arrays(self):
        row_indices: List[int] = []
        column_indices: List[int] = []
        values: List[float] = []
        for row_index, row in enumerate(self.rows):
            for column_index, value in row.items():
                row_indices.append(row_index)
                column_indices.append(column_index)
                values.append(value)
        matrix = coo_matrix(
            (values, (row_indices, column_indices)),
            shape=(len(self.rows), len(self.variables)),
        ).tocsr()
        objective = np.array([variable.objective for variable in self.variables])
        integrality = np.array([variable.integer for variable in self.variables])
        bounds = Bounds(
            [variable.lower for variable in self.variables],
            [variable.upper for variable in self.variables],
        )
        constraints = LinearConstraint(matrix, self.lower, self.upper)
        return objective, integrality, bounds, constraints


@dataclass
class _BuiltModel:
    model: _Model
    selected: Dict[int, int]
    assigned: Dict[Tuple[int, int], int]
    pair_variables: Dict[Tuple[int, int], int]
    minimum_score: Optional[int]


def _validate(
    players: Sequence[Player],
    ruleset: Ruleset,
    config: OptimizationConfig,
    covariance: Optional[np.ndarray],
) -> Tuple[str, ...]:
    if not players:
        raise ValueError("at least one player is required")
    ids = [player.player_id for player in players]
    if len(ids) != len(set(ids)):
        raise ValueError("player IDs must be unique")
    mode = config.mode.lower()
    if mode not in {"projection", "tournament", "robust", "cash"}:
        raise ValueError("mode must be projection, tournament, robust, or cash")
    if mode == "tournament" and covariance is None:
        raise ValueError("tournament mode requires a covariance matrix")
    if covariance is not None and covariance.shape != (len(players), len(players)):
        raise ValueError("covariance shape must match the player count")
    if covariance is not None:
        if not np.all(np.isfinite(covariance)):
            raise ValueError("covariance must contain only finite values")
        if not np.allclose(covariance, covariance.T, atol=1e-8):
            raise ValueError("covariance must be symmetric")
    scenarios = scenario_names(players)
    if mode in {"robust", "cash"} and not scenarios:
        raise ValueError("robust mode requires scenario_* columns in the player CSV")
    if config.lineup_count < 1:
        raise ValueError("lineup_count must be at least 1")
    max_overlap = (
        ruleset.roster_size - 1
        if config.max_overlap is None
        else config.max_overlap
    )
    if config.lineup_count > 1 and not 0 <= max_overlap < ruleset.roster_size:
        raise ValueError(
            f"max_overlap must be between 0 and {ruleset.roster_size - 1}"
        )
    if config.nfl_qb_stack < 0 or config.nfl_bring_back < 0:
        raise ValueError("stack counts cannot be negative")
    if not 0.0 <= config.max_exposure <= 1.0:
        raise ValueError("max_exposure must be between 0 and 1")
    unknown_exposures = sorted(set(config.player_max_exposure) - set(ids))
    if unknown_exposures:
        raise ValueError(
            "exposure limits reference unknown players: "
            + ", ".join(unknown_exposures)
        )
    invalid_exposures = {
        player_id: exposure
        for player_id, exposure in config.player_max_exposure.items()
        if not 0.0 <= exposure <= 1.0
    }
    if invalid_exposures:
        raise ValueError("all player exposure limits must be between 0 and 1")
    unknown_excluded = sorted(set(config.excluded_player_ids) - set(ids))
    if unknown_excluded:
        raise ValueError(
            "excluded IDs reference unknown players: "
            + ", ".join(unknown_excluded)
        )
    slot_by_name = {slot.name: slot for slot in ruleset.slots}
    unknown_slots = sorted(set(config.locked_assignments) - set(slot_by_name))
    if unknown_slots:
        raise ValueError(
            "locked assignments reference unknown slots: "
            + ", ".join(unknown_slots)
        )
    locked_ids = list(config.locked_assignments.values())
    unknown_locked = sorted(set(locked_ids) - set(ids))
    if unknown_locked:
        raise ValueError(
            "locked assignments reference unknown players: "
            + ", ".join(unknown_locked)
        )
    if len(locked_ids) != len(set(locked_ids)):
        raise ValueError("a locked player cannot occupy multiple slots")
    if set(locked_ids).intersection(config.excluded_player_ids):
        raise ValueError("a player cannot be both locked and excluded")
    players_by_id = {player.player_id: player for player in players}
    for slot_name, player_id in config.locked_assignments.items():
        if not slot_by_name[slot_name].accepts(players_by_id[player_id]):
            raise ValueError(
                f"locked player {player_id!r} is not eligible for slot {slot_name}"
            )
    return scenarios


def _build_model(
    players: Sequence[Player],
    ruleset: Ruleset,
    config: OptimizationConfig,
    covariance: Optional[np.ndarray],
    scenarios: Sequence[str],
    previous_lineups: Sequence[frozenset],
    exposure_counts: Optional[Mapping[str, int]] = None,
) -> _BuiltModel:
    model = _Model()
    mode = config.mode.lower()
    selected: Dict[int, int] = {}
    assigned: Dict[Tuple[int, int], int] = {}
    pair_variables: Dict[Tuple[int, int], int] = {}

    for player_index, player in enumerate(players):
        objective = 0.0
        if mode in {"projection", "tournament"}:
            value = player.projection - config.ownership_weight * player.ownership
            if mode == "tournament" and covariance is not None:
                value += config.covariance_weight * covariance[
                    player_index, player_index
                ]
            objective = -value
        elif mode in {"robust", "cash"}:
            objective = -config.robust_mean_weight * player.projection
        selected[player_index] = model.add_variable(
            f"selected[{player.player_id}]", objective=objective
        )

    for slot_index, slot in enumerate(ruleset.slots):
        eligible = []
        for player_index, player in enumerate(players):
            if slot.accepts(player):
                variable = model.add_variable(
                    f"assigned[{player.player_id},{slot.name}]"
                )
                assigned[player_index, slot_index] = variable
                eligible.append(variable)
        if not eligible:
            raise OptimizationError(f"no player is eligible for slot {slot.name}")
        model.add_constraint({variable: 1.0 for variable in eligible}, 1.0, 1.0)

    for player_index in range(len(players)):
        coefficients = {selected[player_index]: 1.0}
        for (candidate_index, _slot_index), variable in assigned.items():
            if candidate_index == player_index:
                coefficients[variable] = -1.0
        model.add_constraint(coefficients, 0.0, 0.0)

    player_index_by_id = {
        player.player_id: index for index, player in enumerate(players)
    }
    slot_index_by_name = {
        slot.name: index for index, slot in enumerate(ruleset.slots)
    }
    for slot_name, player_id in config.locked_assignments.items():
        assignment_key = (
            player_index_by_id[player_id],
            slot_index_by_name[slot_name],
        )
        variable = assigned.get(assignment_key)
        if variable is None:
            raise OptimizationError(
                f"locked player {player_id!r} cannot fill slot {slot_name}"
            )
        model.add_constraint({variable: 1.0}, 1.0, 1.0)
    for player_id in config.excluded_player_ids:
        model.add_constraint(
            {selected[player_index_by_id[player_id]]: 1.0},
            0.0,
            0.0,
        )

    model.add_constraint(
        {
            selected[index]: float(player.salary)
            for index, player in enumerate(players)
        },
        float(ruleset.min_salary),
        float(ruleset.salary_cap),
    )

    teams = sorted({player.team for player in players})
    if ruleset.min_teams:
        team_used = {
            team: model.add_variable(f"team_used[{team}]") for team in teams
        }
        model.add_constraint(
            {variable: 1.0 for variable in team_used.values()},
            float(ruleset.min_teams),
            np.inf,
        )
        for team, team_variable in team_used.items():
            team_players = [
                index for index, player in enumerate(players) if player.team == team
            ]
            coefficients = {team_variable: 1.0}
            coefficients.update({selected[index]: -1.0 for index in team_players})
            model.add_constraint(coefficients, -np.inf, 0.0)
            for index in team_players:
                model.add_constraint(
                    {selected[index]: 1.0, team_variable: -1.0},
                    -np.inf,
                    0.0,
                )

    if ruleset.max_from_team is not None:
        for team in teams:
            model.add_constraint(
                {
                    selected[index]: 1.0
                    for index, player in enumerate(players)
                    if player.team == team
                },
                -np.inf,
                float(ruleset.max_from_team),
            )

    max_overlap = (
        ruleset.roster_size - 1
        if config.max_overlap is None
        else config.max_overlap
    )
    for previous in previous_lineups:
        model.add_constraint(
            {
                selected[index]: 1.0
                for index, player in enumerate(players)
                if player.player_id in previous
            },
            -np.inf,
            float(max_overlap),
        )

    if exposure_counts is not None:
        for index, player in enumerate(players):
            exposure = config.player_max_exposure.get(
                player.player_id, config.max_exposure
            )
            maximum_count = math.ceil(exposure * config.lineup_count - 1e-12)
            if exposure_counts.get(player.player_id, 0) >= maximum_count:
                model.add_constraint(
                    {selected[index]: 1.0},
                    -np.inf,
                    0.0,
                )

    if mode == "tournament" and covariance is not None:
        for left in range(len(players)):
            for right in range(left + 1, len(players)):
                value = float(covariance[left, right])
                if abs(value) <= 1e-12:
                    continue
                pair = model.add_variable(
                    f"pair[{players[left].player_id},{players[right].player_id}]",
                    objective=-2.0 * config.covariance_weight * value,
                )
                pair_variables[left, right] = pair
                model.add_constraint(
                    {pair: 1.0, selected[left]: -1.0}, -np.inf, 0.0
                )
                model.add_constraint(
                    {pair: 1.0, selected[right]: -1.0}, -np.inf, 0.0
                )
                model.add_constraint(
                    {
                        pair: 1.0,
                        selected[left]: -1.0,
                        selected[right]: -1.0,
                    },
                    -1.0,
                    np.inf,
                )

    minimum_score = None
    if mode in {"robust", "cash"}:
        minimum_score = model.add_variable(
            "minimum_scenario_score",
            lower=-np.inf,
            upper=np.inf,
            integer=0,
            objective=-1.0,
        )
        for scenario in scenarios:
            coefficients = {minimum_score: 1.0}
            coefficients.update(
                {
                    selected[index]: -player.scenarios[scenario]
                    for index, player in enumerate(players)
                }
            )
            model.add_constraint(coefficients, -np.inf, 0.0)

    if (
        config.nfl_qb_stack
        or config.nfl_bring_back
        or config.forbid_dst_vs_offense
    ):
        _add_nfl_strategy_constraints(model, players, selected, config)

    return _BuiltModel(
        model=model,
        selected=selected,
        assigned=assigned,
        pair_variables=pair_variables,
        minimum_score=minimum_score,
    )


def _add_nfl_strategy_constraints(
    model: _Model,
    players: Sequence[Player],
    selected: Mapping[int, int],
    config: OptimizationConfig,
) -> None:
    quarterbacks = [
        (index, player)
        for index, player in enumerate(players)
        if "QB" in player.positions
    ]
    for quarterback_index, quarterback in quarterbacks:
        if config.nfl_qb_stack:
            pass_catchers = {
                selected[index]: 1.0
                for index, player in enumerate(players)
                if player.team == quarterback.team
                and player.positions.intersection({"WR", "TE"})
            }
            pass_catchers[selected[quarterback_index]] = -float(config.nfl_qb_stack)
            model.add_constraint(pass_catchers, 0.0, np.inf)
        if config.nfl_bring_back:
            opponents = {
                selected[index]: 1.0
                for index, player in enumerate(players)
                if player.team == quarterback.opponent
                and player.positions.intersection({"RB", "WR", "TE"})
            }
            opponents[selected[quarterback_index]] = -float(config.nfl_bring_back)
            model.add_constraint(opponents, 0.0, np.inf)

    if config.forbid_dst_vs_offense:
        for defense_index, defense in enumerate(players):
            if "DST" not in defense.positions:
                continue
            for offense_index, offense in enumerate(players):
                if (
                    offense.team == defense.opponent
                    and offense.positions.intersection({"QB", "RB", "WR", "TE"})
                ):
                    model.add_constraint(
                        {
                            selected[defense_index]: 1.0,
                            selected[offense_index]: 1.0,
                        },
                        -np.inf,
                        1.0,
                    )


def _lineup_from_solution(
    result,
    built: _BuiltModel,
    players: Sequence[Player],
    ruleset: Ruleset,
    config: OptimizationConfig,
    covariance: Optional[np.ndarray],
    scenarios: Sequence[str],
) -> Lineup:
    assignments = []
    selected_indices = []
    for slot_index, slot in enumerate(ruleset.slots):
        matches = [
            player_index
            for (player_index, candidate_slot), variable in built.assigned.items()
            if candidate_slot == slot_index and result.x[variable] > 0.5
        ]
        if len(matches) != 1:
            raise OptimizationError(
                f"solver returned an invalid assignment for slot {slot.name}"
            )
        player_index = matches[0]
        selected_indices.append(player_index)
        assignments.append(Assignment(slot=slot.name, player=players[player_index]))

    chosen = [players[index] for index in selected_indices]
    lineup_covariance = 0.0
    if covariance is not None:
        lineup_covariance = float(
            covariance[np.ix_(selected_indices, selected_indices)].sum()
        )
    minimum_scenario = None
    if scenarios:
        minimum_scenario = min(
            sum(player.scenarios[scenario] for player in chosen)
            for scenario in scenarios
        )
    mode = config.mode.lower()
    if mode in {"robust", "cash"}:
        solver_objective = (
            float(minimum_scenario)
            + config.robust_mean_weight * sum(player.projection for player in chosen)
        )
    else:
        solver_objective = (
            sum(player.projection for player in chosen)
            - config.ownership_weight * sum(player.ownership for player in chosen)
            + (
                config.covariance_weight * lineup_covariance
                if mode == "tournament"
                else 0.0
            )
        )
    return Lineup(
        assignments=tuple(assignments),
        salary=sum(player.salary for player in chosen),
        projected_points=sum(player.projection for player in chosen),
        ownership_sum=sum(player.ownership for player in chosen),
        covariance=lineup_covariance,
        minimum_scenario=minimum_scenario,
        solver_objective=solver_objective,
        solver_optimal=bool(result.success),
        solver_message=str(result.message or ""),
    )


def _solve_model(model: _Model, config: OptimizationConfig):
    objective, integrality, bounds, constraints = model.arrays()
    options = {"disp": False}
    if config.time_limit is not None:
        options["time_limit"] = float(config.time_limit)
    if config.mip_gap is not None:
        options["mip_rel_gap"] = float(config.mip_gap)
    return milp(
        c=objective,
        integrality=integrality,
        bounds=bounds,
        constraints=constraints,
        options=options,
    )


def _merge_lineup_model(
    portfolio: _Model, built: _BuiltModel, lineup_number: int
) -> _BuiltModel:
    offset = len(portfolio.variables)
    portfolio.variables.extend(
        _Variable(
            name=f"lineup[{lineup_number}].{variable.name}",
            lower=variable.lower,
            upper=variable.upper,
            integer=variable.integer,
            objective=variable.objective,
        )
        for variable in built.model.variables
    )
    for row, lower, upper in zip(
        built.model.rows, built.model.lower, built.model.upper
    ):
        portfolio.add_constraint(
            {index + offset: value for index, value in row.items()},
            lower,
            upper,
        )
    return _BuiltModel(
        model=portfolio,
        selected={key: value + offset for key, value in built.selected.items()},
        assigned={key: value + offset for key, value in built.assigned.items()},
        pair_variables={
            key: value + offset for key, value in built.pair_variables.items()
        },
        minimum_score=(
            None
            if built.minimum_score is None
            else built.minimum_score + offset
        ),
    )


def _optimize_joint_portfolio(
    players: Sequence[Player],
    ruleset: Ruleset,
    config: OptimizationConfig,
    covariance: Optional[np.ndarray],
    scenarios: Sequence[str],
) -> List[Lineup]:
    portfolio = _Model()
    built_lineups = []
    for lineup_number in range(config.lineup_count):
        local = _build_model(
            players,
            ruleset,
            config,
            covariance,
            scenarios,
            previous_lineups=(),
        )
        built_lineups.append(
            _merge_lineup_model(portfolio, local, lineup_number)
        )

    # Lineup labels are interchangeable. Ordering an arbitrary player-index
    # signature removes most of that portfolio symmetry without excluding any
    # set of lineups.
    for left, right in zip(built_lineups, built_lineups[1:]):
        signature = {}
        for player_index in range(len(players)):
            weight = float(player_index + 1)
            signature[left.selected[player_index]] = weight
            signature[right.selected[player_index]] = -weight
        portfolio.add_constraint(signature, -np.inf, 0.0)

    for player_index, player in enumerate(players):
        exposure = config.player_max_exposure.get(
            player.player_id, config.max_exposure
        )
        maximum_count = math.ceil(exposure * config.lineup_count - 1e-12)
        portfolio.add_constraint(
            {
                built.selected[player_index]: 1.0
                for built in built_lineups
            },
            -np.inf,
            float(maximum_count),
        )

    max_overlap = (
        ruleset.roster_size - 1
        if config.max_overlap is None
        else config.max_overlap
    )
    for left in range(config.lineup_count):
        for right in range(left + 1, config.lineup_count):
            overlap_variables = {}
            for player_index, player in enumerate(players):
                overlap = portfolio.add_variable(
                    f"overlap[{left},{right},{player.player_id}]"
                )
                overlap_variables[overlap] = 1.0
                left_selected = built_lineups[left].selected[player_index]
                right_selected = built_lineups[right].selected[player_index]
                portfolio.add_constraint(
                    {overlap: 1.0, left_selected: -1.0},
                    -np.inf,
                    0.0,
                )
                portfolio.add_constraint(
                    {overlap: 1.0, right_selected: -1.0},
                    -np.inf,
                    0.0,
                )
                portfolio.add_constraint(
                    {
                        overlap: 1.0,
                        left_selected: -1.0,
                        right_selected: -1.0,
                    },
                    -1.0,
                    np.inf,
                )
            portfolio.add_constraint(
                overlap_variables,
                -np.inf,
                float(max_overlap),
            )

    result = _solve_model(portfolio, config)
    if result.x is None:
        message = result.message or "no feasible solution"
        raise OptimizationError(f"portfolio could not be generated: {message}")
    lineups = [
        _lineup_from_solution(
            result,
            built,
            players,
            ruleset,
            config,
            covariance,
            scenarios,
        )
        for built in built_lineups
    ]
    return sorted(lineups, key=lambda lineup: lineup.solver_objective, reverse=True)


def optimize_lineups(
    players: Sequence[Player],
    ruleset: Ruleset,
    config: OptimizationConfig = OptimizationConfig(),
    covariance: Optional[np.ndarray] = None,
) -> List[Lineup]:
    """Generate one or more valid, overlap-constrained lineups."""
    scenarios = _validate(players, ruleset, config, covariance)
    exposure_is_active = config.max_exposure < 1.0 or any(
        exposure < 1.0 for exposure in config.player_max_exposure.values()
    )
    if config.lineup_count > 1 and exposure_is_active:
        return _optimize_joint_portfolio(
            players, ruleset, config, covariance, scenarios
        )

    lineups: List[Lineup] = []
    previous: List[frozenset] = []

    for lineup_number in range(1, config.lineup_count + 1):
        built = _build_model(
            players,
            ruleset,
            config,
            covariance,
            scenarios,
            previous,
        )
        result = _solve_model(built.model, config)
        if result.x is None:
            message = result.message or "no feasible solution"
            raise OptimizationError(
                f"lineup {lineup_number} could not be generated: {message}"
            )
        lineup = _lineup_from_solution(
            result, built, players, ruleset, config, covariance, scenarios
        )
        lineups.append(lineup)
        previous.append(lineup.player_ids)
    return lineups
