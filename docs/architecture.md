# Architecture

## Primary outcome

The system produces an auditable portfolio of legal lineups for a particular
platform, contest, slate, and information cutoff. It does not treat one
high-projection lineup as the final product.

## Component boundaries

### 1. Ingestion and validation

Inputs carry source, event time, ingestion time, slate identifier, and schema
version. The salary export supplies the authoritative player pool, eligibility,
teams, games, salaries, and roster slots. Invalid or stale inputs fail closed.

Historical training rows must be reconstructable using only information that
was available at the simulated lock time. Closing ownership, confirmed lineups,
and late news cannot leak into earlier snapshots.

### 2. Projection distributions

The projection layer returns more than a point estimate:

- probability of playing and role/minutes/opportunity distributions;
- conditional fantasy-point outcomes;
- calibrated uncertainty and quantiles;
- scenario identifiers that preserve cross-player dependence.

Partial pooling or shrinkage is preferred to raw sample covariance. Scenarios
should condition on shared drivers such as pace, weather, team totals, batting
order, injuries, and game script. Covariance matrices used directly by a solver
must be symmetric and regularized.

### 3. Candidate generation

The canonical decision variables assign players to actual roster slots, not
just positions. This handles multi-position eligibility without double
counting. Hard constraints include salary, uniqueness, slate eligibility, and
the ruleset loaded for the contest.

The implemented solver is SciPy's HiGHS MILP backend. For binary player
variables, `y_ij = x_i x_j` is represented exactly by:

```text
y_ij <= x_i
y_ij <= x_j
y_ij >= x_i + x_j - 1
```

This permits covariance and interaction terms in a linear objective. Sparse
pair creation should be benchmarked before constructing all possible pairs.
The model layer must expose solver status, objective bounds, time limits, and
random seeds.

Candidate modes:

- projection baseline;
- tournament surrogate with ownership and player interactions;
- max-min score across explicitly defined plausible scenarios;
- lower-tail/CVaR-style risk control;
- late swap with already locked roster assignments.

Strategy preferences such as stacks belong in a policy configuration. They
must not be confused with platform legality constraints.

### 4. Contest and field simulation

Tournament value depends on opponents, duplication, and the payout curve.
Given joint outcome scenarios and a simulated field, evaluate each candidate
using:

- expected payout and expected net return;
- probability of cashing and reaching target finish bands;
- duplication-adjusted payout;
- downside quantiles and drawdown;
- sensitivity to ownership and projection error.

A covariance bonus alone is not a tournament objective: it can reward volatile
but unprofitable combinations.

### 5. Portfolio selection

Select lineups jointly, with controls for player/team/game exposure, lineup
overlap, scenario concentration, and the number of entries. Candidate
generation and portfolio selection remain separate so each can be tested and
replaced independently.

### 6. News and local inference

News adapters normalize source events into a small, versioned schema. Entity
resolution, source reliability, deduplication, and timestamps are deterministic
where possible. A local MLX model may extract structured claims from text, but
it must retain the source and confidence and must not directly mutate a player
projection. Projection updates consume validated events through an explicit
mapping that can be replayed in backtests.

### 7. Training

Cloud training exports versioned, portable artifacts plus feature schemas and
metrics. PyTorch is sufficient for neural experiments. Ray/RLlib is added only
if distributed reinforcement learning is justified by measured scale; it is
not a default dependency.

## Evaluation contract

All model comparisons use walk-forward folds. The first baseline is simple
enough to audit: public or historical point projections, a legality-only
optimizer, and no learned field model. Each added feature is evaluated by
ablation against the same slates and information cutoffs.

Report uncertainty around returns because DFS outcomes are heavy-tailed.
Backtests record fees and the actual payout table. “Winning lineup hit rate”
and in-sample fantasy points are not sufficient metrics.
