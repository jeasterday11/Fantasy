# Local solver

The working implementation now lives in `fantasy_optimizer/`. This directory
retains design notes for later solver extensions.

The current zero-cost backend is SciPy/HiGHS, which is installed on the target
Mac and supports the mixed-integer baseline. Solver-independent domain objects
keep SCIP or another backend possible after comparative benchmarks.

Planned responsibilities:

- slot-based roster assignment and salary/platform constraints;
- exact binary interaction linearization for sparse covariance terms;
- projection, tournament-surrogate, scenario-floor, and lower-tail modes;
- ownership, stacking, exposure, overlap, and late-swap policies;
- joint portfolio selection;
- feasibility explanations, bounds, time limits, and deterministic audit logs.

Numerical scaling, covariance regularization, and benchmark fixtures are part
of correctness, not afterthoughts.
