"""Domain models shared by ingestion, optimization, and output."""

from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Optional, Sequence, Tuple


@dataclass(frozen=True)
class Player:
    player_id: str
    name: str
    positions: FrozenSet[str]
    salary: int
    team: str
    opponent: str
    projection: float
    ownership: float = 0.0
    scenarios: Dict[str, float] = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class Slot:
    name: str
    eligible_positions: FrozenSet[str]

    def accepts(self, player: Player) -> bool:
        return "*" in self.eligible_positions or bool(
            self.eligible_positions.intersection(player.positions)
        )


@dataclass(frozen=True)
class Ruleset:
    name: str
    slots: Tuple[Slot, ...]
    salary_cap: int = 50_000
    min_salary: int = 0
    min_teams: int = 2
    max_from_team: Optional[int] = None

    @property
    def roster_size(self) -> int:
        return len(self.slots)


@dataclass(frozen=True)
class OptimizationConfig:
    mode: str = "projection"
    covariance_weight: float = 0.0
    ownership_weight: float = 0.0
    robust_mean_weight: float = 0.0
    lineup_count: int = 1
    max_overlap: Optional[int] = None
    time_limit: Optional[float] = 30.0
    mip_gap: Optional[float] = 0.01
    nfl_qb_stack: int = 0
    nfl_bring_back: int = 0
    forbid_dst_vs_offense: bool = False
    max_exposure: float = 1.0
    player_max_exposure: Dict[str, float] = field(default_factory=dict, compare=False)
    locked_assignments: Dict[str, str] = field(default_factory=dict, compare=False)
    excluded_player_ids: FrozenSet[str] = field(
        default_factory=frozenset, compare=False
    )


@dataclass(frozen=True)
class Assignment:
    slot: str
    player: Player


@dataclass(frozen=True)
class Lineup:
    assignments: Tuple[Assignment, ...]
    salary: int
    projected_points: float
    ownership_sum: float
    covariance: float
    minimum_scenario: Optional[float]
    solver_objective: float
    solver_optimal: bool = True
    solver_message: str = ""

    @property
    def player_ids(self) -> FrozenSet[str]:
        return frozenset(assignment.player.player_id for assignment in self.assignments)

    @property
    def players(self) -> Sequence[Player]:
        return tuple(assignment.player for assignment in self.assignments)
