"""Daily fantasy sports lineup optimizer."""

from .models import Lineup, OptimizationConfig, Player, Ruleset, Slot
from .optimizer import OptimizationError, optimize_lineups
from .rules import get_ruleset

__all__ = [
    "Lineup",
    "OptimizationConfig",
    "OptimizationError",
    "Player",
    "Ruleset",
    "Slot",
    "get_ruleset",
    "optimize_lineups",
]

__version__ = "0.1.0"
