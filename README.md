# Fantasy Optimizer

A runnable, local Daily Fantasy Sports lineup optimizer for NFL, NBA, and MLB
DraftKings Classic slates. It uses SciPy's bundled HiGHS mixed-integer solver,
so projection, covariance-aware tournament, and robust scenario modes run on an
M-series Mac without a paid service.

## Local browser interface

Install once, then launch the GUI:

```bash
python3 -m pip install -e ".[dev]"
fantasy-gui
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765) if the browser does not
open automatically. The interface covers salary/projection merging, slate
validation, lineup generation and preview, audit/wide downloads, DraftKings
entry-template export, and structured late swap.

The server binds to localhost by default. Uploaded CSV content is processed in
memory and temporary directories, is never submitted automatically, and is
discarded when requests finish. Press `Ctrl-C` in the launching terminal to
stop it.

The goal is not merely to maximize projected fantasy points. The system is
intended to model joint player outcomes, contest fields, payout structures, and
uncertainty, then select a portfolio of lineups whose risk matches the contest.
No optimizer can guarantee profit or honestly call itself “the best” without
leakage-free out-of-sample evidence.

## Run it

Python 3.9+ is required. Install the package and test dependency:

```bash
python3 -m pip install -e ".[dev]"
```

Then, from this directory:

```bash
python3 -m fantasy_optimizer \
  --players examples/nfl_players.csv \
  --sport nfl \
  --mode projection \
  --lineups 3 \
  --max-overlap 7 \
  --nfl-qb-stack 1 \
  --output lineups.csv
```

Tournament mode uses the covariance file and exact binary pair interactions:

```bash
python3 -m fantasy_optimizer \
  --players examples/nfl_players.csv \
  --covariance examples/nfl_covariance.csv \
  --sport nfl \
  --mode tournament \
  --covariance-weight 0.15 \
  --ownership-weight 5 \
  --nfl-qb-stack 1 \
  --nfl-bring-back 1 \
  --forbid-dst-vs-offense \
  --output tournament-lineups.csv
```

If `--covariance` is omitted in tournament mode, covariance is estimated from
the `scenario_*` columns with configurable diagonal shrinkage:

```bash
python3 -m fantasy_optimizer \
  --players examples/nfl_players.csv \
  --sport nfl \
  --mode tournament \
  --covariance-weight 0.15 \
  --covariance-shrinkage 0.20 \
  --lineups 20 \
  --max-exposure 0.60 \
  --player-max-exposure buf_qb=0.35 \
  --wide-output rosters.csv \
  --output lineup-audit.csv
```

Robust mode maximizes the lowest lineup score across every `scenario_*` column:

```bash
python3 -m fantasy_optimizer \
  --players examples/nfl_players.csv \
  --sport nfl \
  --mode robust \
  --robust-mean-weight 0.05 \
  --output robust-lineup.csv
```

Run the test suite with:

```bash
python3 -m pytest
```

## Simulate contest payouts

After generating the long-form audit CSV, evaluate the lineups against an
ownership-weighted legal field over the same player scenarios:

```bash
python3 -m fantasy_optimizer.simulation_cli \
  --players examples/nfl_players.csv \
  --lineups lineup-audit.csv \
  --payouts examples/payouts.csv \
  --sport nfl \
  --entry-fee 5 \
  --opponents 1000 \
  --field-min-salary 47000 \
  --stack-rate 0.75 \
  --bring-back-rate 0.40 \
  --metrics-output simulation-metrics.csv
```

When installed, the equivalent command is `fantasy-simulate`. The simulator:

- samples legal field entries using projected ownership;
- optionally models NFL QB stacks, bring-backs, and DST conflicts;
- scores every entry in every `scenario_*` outcome;
- splits occupied rank payouts correctly among ties and duplicate entries;
- reports expected payout, profit, ROI, cash rate, finish rate, rank, and
  downside/upside quantiles for each lineup and the portfolio.

## Backtest historical slates

Each historical player file uses the normal pre-lock columns plus an
`actual_points` column. A manifest keeps slates chronological:

```text
slate_id,slate_date,players_file
week-01,2026-09-10,data/week-01.csv
week-02,2026-09-17,data/week-02.csv
```

Run the full optimizer/field/payout replay:

```bash
python3 -m fantasy_optimizer.backtest_cli \
  --manifest examples/backtest_manifest.csv \
  --payouts examples/payouts.csv \
  --sport nfl \
  --entry-fee 5 \
  --opponents 200 \
  --lineups 3 \
  --mode projection \
  --max-overlap 7 \
  --nfl-qb-stack 1 \
  --field-min-salary 45000 \
  --field-stack-rate 0.75 \
  --field-bring-back-rate 0.40 \
  --report-output backtest-slates.csv \
  --summary-output backtest-summary.csv
```

When installed, use `fantasy-backtest`. Actual points are loaded separately
and introduced only after the optimizer and simulated field have committed
their lineups. The report includes MAE, RMSE, bias, empirical CRPS, interval
coverage, realized ROI, and regret versus a post-result oracle lineup.

## Tune on walk-forward holdouts

Grid-searching all historical results and reporting the winner is overfitting.
The tuner instead selects a candidate from past slates and freezes it before
scoring the next chronological holdout:

```bash
python3 -m fantasy_optimizer.tuning_cli \
  --manifest examples/backtest_manifest.csv \
  --payouts examples/payouts.csv \
  --sport nfl \
  --entry-fee 5 \
  --opponents 100 \
  --modes projection,tournament,robust \
  --covariance-weights 0.01,0.05 \
  --ownership-weights 0,2 \
  --robust-mean-weights 0,0.05 \
  --nfl-qb-stacks 0,1 \
  --nfl-bring-backs 0,1 \
  --min-train-slates 1 \
  --selection-metric risk_adjusted \
  --risk-aversion 0.5
```

When installed, use `fantasy-tune`. It writes:

- `tuning-folds.csv`: the candidate chosen from each past-only training window
  and its subsequent holdout result;
- `tuning-leaderboard.csv`: every candidate's out-of-sample comparison;
- `recommended-config.csv`: settings selected using all available history for
  the next unseen slate.

The field seed for a slate is held constant across candidates, reducing noise
in comparisons. Candidate grids have a safety cap to prevent accidental
combinatorial explosions.

## Calibrate projections and generate joint scenarios

The projection layer treats an existing pre-lock projection as a baseline,
learns historical residual corrections, calibrates uncertainty, and produces
joint player outcomes:

```bash
python3 -m fantasy_optimizer.projection_cli \
  --history-manifest examples/backtest_manifest.csv \
  --slate examples/nfl_players.csv \
  --target-date 2026-01-25 \
  --features salary,ownership \
  --ridge-alpha 10 \
  --scenarios 250 \
  --seed 42 \
  --minimum-points -5 \
  --output projected-players.csv \
  --model-output projection-model.json
```

When installed, use `fantasy-project`. Only manifest rows strictly before the
target date enter training. The model:

- corrects baseline bias with regularized numeric and position effects;
- partially pools position-level residual uncertainty toward the global level;
- calibrates marginal intervals using empirical residual coverage;
- learns shrunk same-team and opponent position-pair correlations;
- repairs the correlation matrix to positive-semidefinite form;
- emits reproducible joint `scenario_*` columns plus a versioned model artifact.

The resulting player CSV feeds directly into `fantasy-optimize` tournament or
robust mode.

## Apply live news and late swap

Live changes use a structured, replayable event file:

```text
id,status,projection_multiplier,projection_delta,ownership_multiplier,event_time,note
phi_qb,locked,1,0,1,2026-01-25T13:00:00-05:00,Game started
phi_rb,out,1,0,1,2026-01-25T13:05:00-05:00,Inactive
mia_wr2,limited,0.85,0,0.90,2026-01-25T13:10:00-05:00,Snap limit
```

Re-optimize an existing audit CSV:

```bash
python3 -m fantasy_optimizer.live_cli \
  --players projected-players.csv \
  --lineups lineup-audit.csv \
  --updates examples/live_updates.csv \
  --sport nfl \
  --mode tournament \
  --covariance-weight 0.05 \
  --nfl-qb-stack 1 \
  --nfl-bring-back 1 \
  --output late-swap-lineups.csv \
  --audit-output live-update-audit.csv \
  --adjusted-players-output adjusted-players.csv
```

When installed, use `fantasy-late-swap`. A `locked` player already rostered is
fixed in that exact slot. Locked players not present in a lineup are excluded
because their games have started. `out` players are removed, while multipliers
and deltas update both the mean projection and every scenario. Events are
applied in file order and preserved in the audit output.

## Test with your own data

Install the local package:

```bash
python3 -m pip install -e ".[dev]"
python3 -m pytest
```

Merge your downloaded salary CSV with a projection feed. The feed needs an
`id` (preferred) or `name`/`team`, plus a recognized projection column such as
`projection`, `projected points`, `fpts`, or `median`. Ownership and
`scenario_*` columns are optional:

```bash
fantasy-prepare \
  --salaries ~/Downloads/DKSalaries.csv \
  --projections /path/to/my-projections.csv \
  --sport nfl \
  --output my-slate.csv \
  --report-output my-slate-validation.json
```

The command fails closed when salary-pool players lack projections. Use
`--allow-missing` only if falling back to the salary export's FPPG is
intentional. It also runs the actual solver to prove at least one legal lineup
exists.

Generate lineups:

```bash
fantasy-optimize \
  --players my-slate.csv \
  --sport nfl \
  --mode projection \
  --lineups 20 \
  --max-overlap 7 \
  --nfl-qb-stack 1 \
  --output my-lineups.csv
```

Finally, download the entry-template CSV for those entries from DraftKings and
fill it without disturbing its metadata columns:

```bash
fantasy-export-dk \
  --players my-slate.csv \
  --lineups my-lineups.csv \
  --sport nfl \
  --entry-template ~/Downloads/DKEntries.csv \
  --output draftkings-upload.csv
```

The template must contain exactly as many entry rows as generated lineups.
Inspect the finished CSV before uploading; platform rules and templates can
change.

## Player CSV

Required columns:

```text
id,name,position,salary,team,opponent,projection
```

Optional columns are `ownership` and any number of consistently populated
`scenario_*` columns. Position eligibility can use `/`, comma, pipe, or
semicolon separators. Ownership accepts either `0.125` or `12.5%`.
The standard DraftKings salary-export headers are also accepted; when no custom
projection column exists, `AvgPointsPerGame` is used as a fallback baseline.

Covariance accepts a sparse long-form CSV:

```text
player_id_a,player_id_b,covariance
player-1,player-2,8.5
```

or a square matrix whose first column is `id` or `player_id`. Sparse files
default unspecified pairs and variances to zero.

## What works

- Slot-aware NFL, NBA, and MLB Classic roster construction.
- Salary cap, player uniqueness, and minimum-team constraints.
- Multi-position NBA/MLB eligibility.
- Projection maximization.
- Exact covariance and ownership-adjusted tournament objectives.
- Max-min robust optimization over user-provided scenarios.
- Multiple lineups with maximum-overlap limits.
- Joint portfolio optimization for global/per-player exposure and overlap caps.
- Optional NFL QB stacks, bring-backs, and DST/opposing-offense exclusions.
- Square, sparse, and scenario-estimated covariance.
- Validated CSV input plus detailed audit and wide roster CSV outputs.
- Payout-aware field simulation with tie and duplication handling.
- Chronological historical backtesting with leakage boundaries and oracle
  regret.
- Walk-forward hyperparameter selection with out-of-sample leaderboards.
- Cutoff-safe residual projection calibration and joint scenario generation.
- Auditable live updates and exact-slot late-swap optimization.
- Salary/projection feed merging, feasibility validation, and template-based
  DraftKings export.

Multi-lineup exposure portfolios are solved as one MILP. The default 30-second
limit and 1% relative optimality gap keep local runs bounded; if the time limit
is reached after a feasible portfolio is found, that portfolio is exported and
clearly marked `solver_optimal=false`.

## Architecture decisions

The original blueprint had the right modular instinct, but this foundation
changes several implementation choices:

| Area | Decision |
| --- | --- |
| Optimization | Use SciPy/HiGHS for the working baseline because it is already available locally. Keep the model layer isolated so SCIP can be benchmarked later. |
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
             candidate lineup generation (SciPy/HiGHS MILP)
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
├── fantasy_optimizer/ # Runnable Python package and CLI
├── tests/            # Solver, ingestion, and integration tests
├── examples/         # Immediately runnable synthetic NFL slate
├── local_solver/     # Design notes for future solver extensions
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
