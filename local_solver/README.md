# Local solver

This module will own legal candidate generation, risk-aware objectives,
late-swap constraints, and portfolio selection.

The primary zero-cost backend is SCIP through PySCIPOpt. It supports Apple
Silicon and avoids tying the design to PuLP/CBC. Solver-independent domain
objects should keep alternative backends possible.

Planned responsibilities:

- slot-based roster assignment and salary/platform constraints;
- exact binary interaction linearization for sparse covariance terms;
- projection, tournament-surrogate, scenario-floor, and lower-tail modes;
- ownership, stacking, exposure, overlap, and late-swap policies;
- joint portfolio selection;
- feasibility explanations, bounds, time limits, and deterministic audit logs.

Numerical scaling, covariance regularization, and benchmark fixtures are part
of correctness, not afterthoughts.
