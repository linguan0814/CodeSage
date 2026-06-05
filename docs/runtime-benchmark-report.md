# Runtime Benchmark Report

## Setup

Command:

```bash
python -m codesage bench-runtime --iterations 3
```

The benchmark uses a synthetic read-heavy workload:

- Model generation time: 200 ms.
- Three read-only tools: 100 ms each.
- Blocking mode: tools start after model generation completes.
- Streaming mode: tools start while model generation is still in progress.

## Result

```text
Runtime benchmark
Iterations: 3
Blocking average:  301.5ms
Streaming average: 201.0ms
Latency reduction: 33.3%
```

## Interpretation

The result matches the intended runtime behavior. In blocking mode, user-visible
latency is roughly model generation plus tool execution. In streaming mode,
read-only tool execution overlaps with model generation, so the total latency is
closer to the slower of the two phases.

This benchmark is intentionally small and deterministic. It is meant to verify
the execution model, not to claim real-world repair success rates.
