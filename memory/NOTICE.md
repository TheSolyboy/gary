# Gary's memory engine

This directory is a fork of [Hindsight](https://github.com/vectorize-io/hindsight) by Vectorize AI,
taken from the `hindsight-api-slim` package at tag `v1.2.3` (MIT License, see `LICENSE`, which must
stay with this code). Gary owns and maintains it from here; upstream changes are not pulled in
automatically.

## What changed from upstream

- The package is `gary_memory` (was `hindsight_api`), the command is `gary-memory` (was
  `hindsight-api`), and environment variables start with `GARY_MEMORY_` (was `HINDSIGHT_API_`).
- Gary installs it with the `gary` extra: embeddings and reranking run on ONNX Runtime instead of
  PyTorch, so there is no torch, torchvision, triton or CUDA in its environment.
- The database schema is unchanged, so a bank made by Hindsight 1.2.3 opens as it is.

Later trims are listed here as they happen.

- The graph view of a big request (2,000 memories or more, Gary's whole-bank pictures) picks the
  links per memory: each memory's 4 strongest semantic links inside the view, either direction,
  plus every causal link, instead of the 10,000 strongest in the whole view; observations copy at
  most 4 of their sources' links, and the stored-link budget grows to 4 per memory. Upstream's
  global cap left about half of a 21,600-memory bank with no link at all (8,831 memories); now 8
  have none, and the answer carries ~43k linked pairs. Smaller requests are unchanged.
  (`GRAPH_PER_NODE_FROM`, `GRAPH_LINKS_PER_NODE` in `engine/memories/base.py`;
  `_graph_links_per_node` in `engine/memories/pg/graph.py`; `_assemble_graph_data`.)
