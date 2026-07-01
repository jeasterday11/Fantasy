# Fantasy

A local-first, zero-subscription research platform for building and evaluating
Daily Fantasy Sports (DFS) lineups on Apple Silicon.

The goal is not merely to maximize projected fantasy points. The system is
intended to model joint player outcomes, contest fields, payout structures, and
uncertainty, then select a portfolio of lineups whose risk matches the contest.
No optimizer can guarantee profit or honestly call itself “the best” without
leakage-free out-of-sample evidence.

## Status

This repository is an architecture scaffold. It intentionally contains no
solver, training, scraping, or automated-entry code yet. The next milestone is
an end-to-end, reproducible baseline for one platform, sport, and contest type.

## Decisions

The original blueprint had the right modular instinct, but this foundation
changes several implementation choices:

| Area | Decision |
| --- | --- |
| Optimization | Use SCIP through PySCIPOpt as the primary free solver. It supports the mixed-integer models needed here and ships Apple Silicon wheels. Keep the model layer backend-neutral. |
| Tournament objective | Optimize simulated payout/utility when field and payout data are available. Covariance is a useful candidate-generation feature, not a substitute for expected ROI. |
| Cash objective | Support scenario max-min and lower-tail risk such as CVaR. An unconstrained “absolute worst case” is usually too pessimistic. |
| Joint outcomes | Generate conditional scenarios and estimate regularized covariance. Raw multi-season covariance confounds role, team, and game-environment changes. |
| Machine learning | Establish projection, simulation, and optimization baselines before trying reinforcement learning. RL remains an experiment only if it wins a time-split ablation. |
| Cloud compute | Make Kaggle/Colab optional accelerators rather than architectural dependencies or promised quotas. Most solving and baseline modeling should run on the M4. |
| News | Use timestamped structured events and deterministic validation first. MLX is an optional local extraction/classification backend, not the news source or probability model. |
| Rules | Version rules by platform, game style, and effective date. The platform salary export is authoritative for each slate. |

## System flow

```text
salary export + historical results + contest data + timestamped news
                              |
                    validated data contracts
                              |
              projections + conditional joint scenarios
                              |
            candidate lineup generation (SCIP/PySCIPOpt)
                              |
             field simulation + payout-aware evaluation
                              |
         portfolio selection, exposures, and late-swap plan
                              |
                  immutable audit/backtest record
```

## Repository layout

```text
Fantasy/
├── cloud_training/   # Optional reproducible training jobs and exports
├── local_solver/     # Candidate, robust-risk, and portfolio optimization
├── nlp_edge/         # Structured news events; optional MLX inference
├── rulesets/         # Platform/game-style rules and strategy policy notes
├── docs/             # Architecture and staged delivery plan
├── .gitignore
└── README.md
```

The module READMEs define boundaries before code is introduced.

## Mathematical direction

Let `x_i` indicate whether player `i` is selected. A fast tournament surrogate
can include projected score, ownership leverage, and the exact binary pair
terms from a regularized covariance matrix:

```text
maximize  μᵀx + λ ∑ qᵢⱼ yᵢⱼ - ownership_penalty(x)
where     yᵢⱼ = xᵢxⱼ
```

The products are represented with linear constraints, so the model remains a
mixed-integer linear program. The production tournament ranking should instead
estimate expected payout from joint player scenarios, simulated opponents, and
the actual prize table.

For risk-sensitive contests, candidate generation will support scenario floors
and lower-tail objectives. Portfolio selection is a separate optimization step
with exposure, overlap, and diversification controls.

See [docs/architecture.md](docs/architecture.md) for the model boundaries and
[docs/roadmap.md](docs/roadmap.md) for the build order.

## Success criteria

- Every decision is reproducible from timestamped inputs and configuration.
- Validation uses walk-forward time splits and prevents news, ownership, and
  result leakage.
- Projection distributions are calibrated, not judged only by point error.
- Lineups are evaluated on payout, risk, duplication, and drawdown as well as
  fantasy points.
- Every advanced component must beat a documented simpler baseline out of
  sample before it becomes the default.
- Platform terms, contest rules, and applicable law are respected. This
  project does not automate contest entry.

## Data and secrets

Raw data, exports, model weights, generated artifacts, and environment files
are intentionally excluded from Git. Commit only synthetic fixtures or small
sanitized examples in explicitly allow-listed test directories.
