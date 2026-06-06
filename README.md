# CodeSage: Terminal AI Coding Agent Runtime

CodeSage is a Python terminal AI coding agent focused on the core runtime pieces behind modern code agents: streaming ReAct execution, tool scheduling, context compression, project memory, typed sub-agents, safe editing, and runtime observability.

It is designed as an engineering project you can read, run, test, and extend. The main goal is not to build another chat wrapper, but to expose the load-bearing components of an agentic coding runtime.

## Highlights

| Area | What CodeSage Implements |
|---|---|
| Streaming execution | Incrementally parses OpenAI-compatible `tool_calls`, emits `tool_call_delta` / `tool_call_ready`, and starts tools once JSON arguments are complete. |
| Tool scheduler | Runs read-only concurrency-safe tools in parallel, serializes write operations, and records ready/start/end runtime trace events. |
| Context economy | Compresses verbose tool results, summarizes old turns, performs hard collapse near context limits, and records structured compression reports. |
| Memory injection | Loads project and user memory from `CODESAGE.md` / `CLAUDE.md`, supports `@path` markdown imports, recursion limits, and truncation. |
| Multi-agent team | Provides typed sub-agent profiles (`explore`, `review`, `verify`, `implement`, `general`) and a parallel `agent_team` tool with isolated context. |
| Safe tools | Supports search-replace editing with diff output, bash command classification, dangerous command blocking, and tool-call history repair. |

Current validation baseline:

- `91 passed` in the test suite.
- Synthetic runtime benchmark: streaming tool execution reduced latency by about `33.4%` in the latest local run.
- Context compression sample: estimated tokens reduced from `8954` to `1970` with tool-result compression.

## Runtime Architecture

```mermaid
flowchart LR
    A["User task"] --> B["System prompt + Memory"]
    B --> C["LLM stream"]
    C --> D["Tool-call parser"]
    D --> E["Streaming scheduler"]
    E --> F["Tool executor"]
    F --> G["Tool result"]
    G --> H["Message history"]
    H --> I["Context manager"]
    I --> C
```

The important loop is:

1. The LLM streams assistant text and partial tool-call deltas.
2. The runtime accumulates tool name, id, and JSON arguments.
3. When a tool call becomes valid, the scheduler can execute it before the full assistant message finishes.
4. Tool results are written back with the matching `tool_call_id`.
5. The context manager compresses history when token pressure grows while preserving user goals, edited files, failed tests, key errors, constraints, and unfinished work.

This keeps the project close to the real engineering problems in code agents: latency, tool safety, context budget, recoverability, and task decomposition.

## Core Modules

| Module | Responsibility |
|---|---|
| `codesage/agent.py` | Main agent loop, streaming vs blocking execution, tool-call invariant repair, runtime trace hooks. |
| `codesage/llm.py` | OpenAI-compatible chat and streaming client, stream event generation, usage accounting. |
| `codesage/runtime.py` | Streaming tool-call event model and eager tool executor. |
| `codesage/context.py` | Three-layer compression strategy and `CompressionReport` tracking. |
| `codesage/memory.py` | Project/user memory loading, `@path` imports, depth and size limits. |
| `codesage/tools/base.py` | Tool interface metadata: safety, concurrency, permission, and summary policy. |
| `codesage/tools/agent.py` | Typed sub-agent profiles and isolated sub-agent execution. |
| `codesage/tools/agent_team.py` | Parallel team execution and structured member summaries. |

## Install

```bash
pip install -e .
```

Any OpenAI-compatible API can be used:

```bash
# DeepSeek
export OPENAI_API_KEY=sk-...
export OPENAI_BASE_URL=https://api.deepseek.com
export CODESAGE_MODEL=deepseek-chat

# OpenAI
export OPENAI_API_KEY=sk-...
export CODESAGE_MODEL=gpt-4o

# Ollama local endpoint
export OPENAI_API_KEY=ollama
export OPENAI_BASE_URL=http://localhost:11434/v1
export CODESAGE_MODEL=qwen2.5-coder
```

Run the interactive agent:

```bash
python -m codesage
```

Run one prompt:

```bash
python -m codesage -p "Read the runtime modules and summarize the tool execution loop."
```

Show streaming tool lifecycle traces:

```bash
python -m codesage --trace-runtime
```

Use the blocking fallback:

```bash
python -m codesage --no-stream-tools
```

## CLI Commands

```text
/help            Show commands
/runtime         Show runtime mode and max parallel tools
/trace           Show recent runtime trace events
/compact         Compress context manually
/tokens          Show token usage and estimated cost
/diff            Show files modified in this session
/save            Save session to disk
/sessions        List saved sessions
/reset           Clear conversation history
/model <name>    Switch model mid-conversation
quit             Exit
```

## Streaming Tool Execution

Traditional blocking tool execution waits for the model to finish the entire assistant response before executing tools. CodeSage can run in streaming mode by default:

```text
LLM delta
  -> tool_call_delta
  -> JSON arguments become valid
  -> tool_call_ready
  -> scheduler starts read-only/concurrency-safe tools
  -> tool_result is appended with matching tool_call_id
```

The scheduler uses tool metadata:

- `read_only=True` and `concurrency_safe=True`: can run concurrently.
- write or permission-sensitive tools: run exclusively.
- bash commands: classified before execution to block dangerous or interactive operations.

This makes multi-tool calls useful: if the model emits several independent read/search calls, CodeSage can start each one as soon as its arguments are ready and wait for all results before the next reasoning turn.

## Context And Memory

CodeSage keeps long-running tasks reliable through two related systems.

Memory is loaded at startup:

- Project memory: `CODESAGE.md` and `CLAUDE.md`, discovered from the current directory upward.
- User memory: `~/.codesage/CODESAGE.md` and `~/.codesage/CLAUDE.md`.
- Markdown imports: `@path/to/file.md`, with recursion and total-size limits.

Context compression is applied during conversation:

- `tool_snip`: large tool results are compressed through each tool's `summary()` policy when available.
- `summarize`: older turns are summarized when context pressure grows.
- `hard_collapse`: emergency compression keeps a summary plus recent safe message pairs.

Compression reports record the layer, trigger reason, estimated before/after tokens, retained message count, and summary source. This gives the runtime an inspectable context economy instead of silent truncation.

## Multi-Agent Team

The single `agent(task)` tool remains available for isolated sub-tasks. CodeSage also provides `agent_team` for one-round parallel teams:

```json
{
  "task": "Analyze runtime changes and verify tests",
  "members": [
    {"name": "explorer", "type": "explore", "task": "Map the runtime modules"},
    {"name": "reviewer", "type": "review", "task": "Review risks in streaming executor"},
    {"name": "tester", "type": "verify", "task": "Run relevant tests and summarize failures"}
  ]
}
```

Profiles isolate tools and context:

| Type | Tool Access | Use Case |
|---|---|---|
| `explore` | read/search only | Map code structure and find relevant files. |
| `review` | read/search only | Inspect risks, regressions, and missing tests. |
| `verify` | read/search + bash | Run tests and checks without editing files. |
| `implement` | read/search + edit/write + bash | Make focused changes; only one implement member is allowed per team. |
| `general` | inherited non-recursive tools | Backward-compatible sub-agent behavior. |

`agent_team` returns only structured summaries to the main agent: status, member, type, summary, files, commands, findings, errors, and truncation state. The parent context does not receive the full child-agent histories.

## Safe Editing And Recovery

CodeSage favors deterministic editing primitives:

- `edit_file` uses exact search-replace and returns a diff.
- non-unique or missing matches fail explicitly instead of guessing.
- bash classifies commands before execution and blocks dangerous or interactive commands.
- interrupted conversations are repaired so assistant messages with tool calls are followed by the required tool-result messages.

These details matter because code agents fail less from "not chatting well" and more from broken tool state, unsafe shell execution, bad diffs, and corrupted message history.

## Benchmark And Reports

Useful project reports:

- `docs/streaming-runtime-design.md`: streaming executor design and blocking-vs-streaming comparison.
- `docs/runtime-benchmark-report.md`: synthetic runtime benchmark.
- `docs/context-memory-design.md`: memory and context design.
- `docs/context-compression-report.md`: compression sample and token estimates.
- `docs/multi-agent-team-design.md`: typed sub-agent team design.

Run the synthetic runtime benchmark:

```bash
python -m codesage bench-runtime --iterations 3
```

Run tests:

```bash
. .venv/bin/activate
python -m pytest -q
```

## Roadmap

Planned evaluation and runtime upgrades:

- two-stage permission gating for risky tool calls and file writes.
- task-level evaluation set for repo exploration, edit correctness, repair success, and tool-call accuracy.
- long-context recovery benchmark for compression quality and resume reliability.
- richer trace export for run-level debugging and resume storytelling.

## License

MIT.

## Acknowledgement

CodeSage is initially adapted from [CoreCoder](https://github.com/he-yufeng/CoreCoder), an open-source terminal coding agent.

This repository preserves the original MIT License and attribution. On top of the original implementation, CodeSage extends the project toward a Claude Code-inspired coding-agent workflow, including streaming runtime design, tool execution control, repository context management, and iterative code repair.