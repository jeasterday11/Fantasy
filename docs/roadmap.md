# Roadmap

## Milestone 1: one honest vertical slice (implemented baseline)

Choose one platform, one sport, and one contest style. Define salary-export,
projection, result, payout, and lineup schemas. Implement a legality-only
solver and synthetic tests for every roster constraint.

Exit condition: a historical slate can be replayed deterministically from an
information cutoff, and the generated lineups validate against that slate.

Current code implements CSV ingestion, three Classic roster templates,
projection/tournament/robust objectives, NFL stack policies, overlap-controlled
lineup generation, and solver tests. Historical result and payout ingestion
remain for the full exit condition.

## Milestone 2: probabilistic baseline

Build calibrated marginal projections and conditional joint scenarios. Add
walk-forward backtesting, scoring-rule metrics, covariance diagnostics, and
artifact versioning.

Exit condition: uncertainty is calibrated out of sample and every feature is
available at the declared lock-time snapshot.

## Milestone 3: contest-aware optimization

Add ownership uncertainty, field generation, payout tables, duplication, fast
candidate generation, and portfolio selection. Compare projection-only,
covariance-surrogate, robust-risk, and simulated-payout approaches.

Exit condition: the chosen objective improves payout-aware out-of-sample
metrics with uncertainty intervals and acceptable runtime on the target M4.

## Milestone 4: operations

Add timestamped news events, late-swap state, stale-data alerts, audit logs,
and safe manual export. MLX is introduced only where a local text model beats a
deterministic parser on a labeled extraction set.

## Milestone 5: optional research

Evaluate learned field models, neural joint distributions, and reinforcement
learning. Kaggle or Colab can run reproducible GPU jobs when local training is
too slow. Promote an experiment only after a time-split ablation shows a stable
gain over Milestone 3.

## Expansion

After the first vertical slice is stable, add another sport by supplying a
new ruleset and sport-specific scenario model. The solver and evaluation
contracts should not require a rewrite.
