"""Daily fantasy sports lineup optimizer."""

from .backtest import BacktestResult, run_backtest
from .models import Lineup, OptimizationConfig, Player, Ruleset, Slot
from .optimizer import OptimizationError, optimize_lineups
from .rules import get_ruleset
from .simulation import PayoutBand, evaluate_contest, sample_field_lineups
from .tuning import TuningResult, build_candidate_grid, walk_forward_tune

__all__ = [
    "BacktestResult",
    "Lineup",
    "OptimizationConfig",
    "OptimizationError",
    "PayoutBand",
    "Player",
    "Ruleset",
    "Slot",
    "TuningResult",
    "build_candidate_grid",
    "evaluate_contest",
    "get_ruleset",
    "optimize_lineups",
    "run_backtest",
    "sample_field_lineups",
    "walk_forward_tune",
]

__version__ = "0.1.0"
