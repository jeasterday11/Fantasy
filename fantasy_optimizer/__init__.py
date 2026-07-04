"""Daily fantasy sports lineup optimizer."""

from .backtest import BacktestResult, run_backtest
from .live import LiveSlate, PlayerUpdate, apply_player_updates, late_swap_lineups
from .models import Lineup, OptimizationConfig, Player, Ruleset, Slot
from .optimizer import OptimizationError, optimize_lineups
from .projection import (
    ProjectionModel,
    fit_projection_model,
    generate_scenarios,
    load_projection_model,
)
from .rules import get_ruleset
from .simulation import PayoutBand, evaluate_contest, sample_field_lineups
from .slate import (
    SlateValidation,
    merge_projection_feed,
    validate_player_pool,
    write_draftkings_upload,
)
from .tuning import TuningResult, build_candidate_grid, walk_forward_tune

__all__ = [
    "BacktestResult",
    "Lineup",
    "LiveSlate",
    "OptimizationConfig",
    "OptimizationError",
    "PayoutBand",
    "Player",
    "PlayerUpdate",
    "ProjectionModel",
    "Ruleset",
    "Slot",
    "SlateValidation",
    "TuningResult",
    "apply_player_updates",
    "build_candidate_grid",
    "evaluate_contest",
    "fit_projection_model",
    "generate_scenarios",
    "load_projection_model",
    "late_swap_lineups",
    "merge_projection_feed",
    "get_ruleset",
    "optimize_lineups",
    "run_backtest",
    "sample_field_lineups",
    "validate_player_pool",
    "walk_forward_tune",
    "write_draftkings_upload",
]

__version__ = "0.1.0"
