# News edge

This module will turn timestamped source messages into validated structured
events such as availability, role, lineup, minutes, weather, or venue changes.

Acquisition, entity resolution, deduplication, and validation come before any
language model. MLX is an optional local backend for extraction or
classification on Apple Silicon. A model output must retain its source,
timestamp, confidence, and parser version; it never edits projections directly.

The event-to-projection mapping belongs to a replayable update layer so the
same pre-lock information can be reconstructed during backtests.
