"""Daily fantasy sports lineup optimizer."""

from .models import Lineup, OptimizationConfig, Player, Ruleset, Slot
from .optimizer import OptimizationError, optimize_lineups
from .rules import get_ruleset
from .simulation import PayoutBand, evaluate_contest, sample_field_lineups

__all__ = [
    "Lineup",
    "OptimizationConfig",
    "OptimizationError",
    "PayoutBand",
    "Player",
    "Ruleset",
    "Slot",
    "evaluate_contest",
    "get_ruleset",
    "optimize_lineups",
    "sample_field_lineups",
]

__version__ = "0.1.0"
