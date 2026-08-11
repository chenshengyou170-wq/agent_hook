# Version-controlled integration fixtures

This directory contains the smallest sanitized inputs required by the
integration-style test suite and the technical-report builder.

- `demo_run/` preserves the fixed July provenance demo counts used by the
  normalization, enrichment, graph, and report assertions. The large protocol
  schema bundle, generated HTML, stderr log, and other rebuildable outputs are
  intentionally excluded. The recorded repository path is a placeholder; the
  test creates and commits a fresh temporary Git repository before replay.
- `lifecycle_hook_showcase/` contains the standalone showcase builder exercised
  by the privacy and lifecycle-pairing test.
- `unified_showcase/` contains the standalone multi-dataset builder, its runtime
  function-call snapshot, and a three-row representative excerpt of canonical
  Linux OS events covering process, file, and network categories. The excerpt
  is test data, not a benchmark or a complete causal trace.

All absolute user paths and the nonessential app-server configuration response
have been replaced with fixture-safe values. No credentials, nested Git
repository, generated report, or binary artifact belongs here.
