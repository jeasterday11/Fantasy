# Daily Fantasy Sports Optimizer
## Zero-Cost, Mathematically Optimal Solver Running on M4 Apple Silicon

A cutting-edge Daily Fantasy Sports (DFS) optimizer that combines cloud-based Deep Reinforcement Learning with local robust optimization mathematics to generate tournament-winning lineups.

### Project Objective

To build a **de facto best optimizer** running cost-free on a 16GB M4 Mac by leveraging:
- **Kaggle GPU Cloud** for deep reinforcement learning (30 hrs/week free compute)
- **Mathematical Robustness** through covariance matrices and worst-case optimization
- **Apple MLX Edge Computing** for real-time injury/news processing on Apple Silicon
- **Modular Rulesets** for instant expansion to NFL, NBA, and MLB sports

### Architecture Overview

#### Phase 1: Cloud Training Environment
- **Platform:** Kaggle Notebooks (with Google Colab fallback)
- **Engine:** PyTorch + Ray RLlib
- **Output:** Lightweight `.pt` tensor weight files (AI "instincts")
- **Location:** `cloud_training/`

#### Phase 2: Local Optimization Solver
- **Library:** PuLP mathematical programming
- **Upgrade A:** Covariance matrices for tournament strategy (ceiling maximization)
- **Upgrade B:** Robust optimization for cash games (floor maximization)
- **Location:** `local_solver/`

#### Phase 3: Apple MLX Real-Time Edge Processing
- **Purpose:** Read breaking news from Twitter/Sleeper
- **Advantage:** Native Apple Silicon optimization with minimal memory footprint
- **Updates:** Dynamic Bayesian probability adjustments pre-lineup lock
- **Location:** `nlp_edge/`

#### Phase 4: Modular Rulesets
- **NFL Ruleset:** QB/WR stacking, heavy covariance constraints
- **NBA Ruleset:** Guard/Forward optimization, late-scratch injury handling
- **MLB Ruleset:** Pitcher/hitter stacks, stadium physics integration
- **Location:** `rulesets/`

### Directory Structure

```
Fantasy/
├── cloud_training/        # Kaggle GPU training scripts
│   ├── drl_model.py      # Deep reinforcement learning agent
│   ├── data_prep.py      # Historical data preprocessing
│   └── export_weights.py # Export .pt tensor files
├── local_solver/         # M4 mathematical optimization engine
│   ├── covariance.py     # Covariance matrix construction
│   ├── robust_solver.py  # Robust optimization implementation
│   └── lineup_generator.py
├── nlp_edge/             # Apple MLX real-time processing
│   ├── news_parser.py    # Twitter/Sleeper feed parsing
│   └── bayesian_updater.py
├── rulesets/             # Sport-specific constraints
│   ├── nfl.txt           # NFL constraints and stacking rules
│   ├── nba.txt           # NBA constraints and rules
│   └── mlb.txt           # MLB constraints and rules
├── .gitignore            # Excludes data, models, and secrets
└── README.md             # This file
```

### Mathematical Framework

**Expected Value Maximization (Traditional):**
$$\max \sum_{i=1}^{n} E[V_i]$$

**Tournament Optimization (Covariance-Aware):**
$$\max E[V] + \lambda \cdot \text{Cov}(V_i, V_j) \text{ for } i \in \text{stack}$$

**Robust Optimization (Worst-Case Safety):**
$$\max_x \min_u Z_u = \max_x \sum_i V_i(u) \text{ subject to } u \in U_{\text{uncertainty}}$$

### Technology Stack

| Component | Technology | Purpose |
|-----------|-----------|---------|
| Cloud ML | PyTorch, Ray RLlib | Deep reinforcement learning |
| Local Solver | PuLP, NumPy, SciPy | Mathematical optimization |
| Edge ML | Apple MLX | Real-time inference on Apple Silicon |
| Data | Pandas, Polars | Data processing and analysis |
| ML Weights | PyTorch `.pt` format | Model serialization |

### Getting Started

1. **Set up Python environment:**
   ```bash
   python -m venv venv
   source venv/bin/activate
   ```

2. **Install dependencies (local development):**
   ```bash
   pip install pulp numpy scipy pandas mlx-core
   ```

3. **For cloud training setup:** See `cloud_training/README.md` for Kaggle notebook instructions.

4. **For live solver execution:** See `local_solver/README.md` for daily lineup generation.

### Key Innovations

✅ **Zero-cost training** via Kaggle free GPU tier (30 hrs/week)  
✅ **Covariance-aware stacking** for tournament ceilings  
✅ **Robust worst-case optimization** for cash game floors  
✅ **Native Apple Silicon** with MLX for memory efficiency  
✅ **Real-time injury/news integration** via Bayesian updates  
✅ **Modular architecture** for multi-sport expansion  

### Performance Goals

- **Cloud Training:** Process 1M+ simulated slates weekly
- **Local Solver:** Generate optimal lineups in <5 seconds
- **Edge Processing:** Update player probabilities in <500ms post-news
- **Accuracy:** Beat 80th percentile of all DFS players long-term

### License

This project is optimized for personal use and research. Consult DFS platform rules for bot submission policies.

---

**Built for:** M4 Mac, 16GB RAM  
**Cloud Infrastructure:** Kaggle + Google Colab  
**Deployment:** Lightweight, zero-subscription model
