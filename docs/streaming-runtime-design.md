# Streaming Runtime Design

## Problem

The current agent loop streams text to the terminal, but tool execution still
waits for the full LLM response. The model can emit a complete tool call early
in the stream, continue generating more text, and CodeSage will not execute the
tool until the stream ends.

Claude Code's runtime avoids that wait by scheduling a tool as soon as its
arguments are complete. CodeSage keeps the same goal, adapted to
OpenAI-compatible streams where tool call arguments arrive as incremental
`delta.tool_calls` fragments.

## V1 Approach

CodeSage adds a provider-neutral stream event layer:

- `text_delta`: text token output for the terminal.
- `tool_call_delta`: a tool call fragment was received.
- `tool_call_ready`: a tool call has an id, name, and valid JSON arguments.
- `usage`: token usage arrived from the provider.
- `done`: the final `LLMResponse` is available.

The eager parser does not need provider-specific `content_block_stop` events.
It incrementally joins argument fragments by tool-call index and emits
`tool_call_ready` when `json.loads()` succeeds. Providers that delay tool call
data until the end still work; they simply get less latency benefit.

## Execution Model

The agent loop consumes these events with `StreamingToolExecutor`:

- Read-only tools run concurrently as soon as they are ready.
- Side-effect tools wait for earlier tools and then run exclusively.
- Tool results are appended to conversation history in original tool-call order.
- Tool errors are returned as tool results so the agent can recover.
- Runtime traces record tool ready/start/end times for benchmarks.

This keeps the implementation small while preserving the important runtime
idea: overlap model generation with useful local work.

## Tool Safety

Tools expose scheduling metadata on the base interface. File reads, grep, and
glob are marked read-only and concurrency-safe. Bash remains exclusive and adds
a command classifier for search/read/write/dangerous/interactive operations.
Interactive commands are rejected before execution; dangerous commands continue
to be blocked and returned as tool results.

## Compatibility

The legacy `chat()` API remains available. It now consumes `stream_chat()` and
returns the final `LLMResponse`, so existing callers keep working. The eager
path is used by `Agent.chat()`, which means terminal sessions get early tool
execution without changing the public library API.

For experiments, the CLI exposes both paths:

- `--no-stream-tools` uses the blocking compatibility loop.
- `--max-parallel-tools N` controls the executor pool.
- `--trace-runtime` prints the latest ready/start/end timeline.
- `/runtime` and `/trace` inspect the active runtime from the REPL.
