# Cloud training

Optional reproducible training jobs belong here. Kaggle and Colab are execution
targets, not required services and not assumed to provide a fixed accelerator
or weekly quota.

Each future job must declare:

- immutable input dataset versions and information cutoffs;
- feature and target schemas;
- random seeds and package lock;
- time-based train/validation/test partitions;
- metrics, calibration diagnostics, and baseline comparison;
- portable output artifacts and a manifest with checksums.

Start with CPU/tabular and ordinary PyTorch baselines. Add Ray/RLlib only if a
defined sequential decision problem and a benchmark justify their complexity.
