# CodeSage Project Memory

## Project Goal

CodeSage is a local terminal code agent focused on repository understanding,
streaming tool execution, safe code editing, context compression, and project
memory. The project is optimized around the core runtime components of code
agent development.

## Development Commands

- Run tests: `. .venv/bin/activate && python -m pytest -q`
- Run the CLI locally: `. .venv/bin/activate && python -m codesage`
- Run runtime benchmark: `. .venv/bin/activate && python -m codesage bench-runtime --iterations 3`

## Git Workflow

- Work on `feature/streaming-runtime` unless a new feature branch is explicitly requested.
- Keep commits focused by subsystem and behavior.
- Do not include AI/tool attribution in commit messages or project docs.
- Keep local-only notes out of public commits unless explicitly requested.

## Architecture Map

- `codesage/agent.py`: agent loop, message history, tool-result invariant, context/memory integration.
- `codesage/llm.py`: OpenAI-compatible streaming, tool-call event parsing, provider wrappers.
- `codesage/runtime.py`: eager tool execution, read-only concurrency, exclusive side-effect scheduling, runtime trace.
- `codesage/context.py`: token estimation, compression layers, compression reports, tool-output summaries.
- `codesage/memory.py`: project/user memory loading, markdown imports, truncation and circular-import protection.
- `codesage/tools/`: read, write, edit, grep, glob, bash, and sub-agent tools.
- `codesage/cli.py`: REPL, slash commands, runtime flags, benchmark command.

## Agent Rules

- Read files before editing them.
- Prefer `edit_file` for targeted changes and `write_file` only for new files or complete rewrites.
- Run relevant tests before committing.
- Preserve assistant tool-call/tool-result message invariants.
- Keep implementation notes focused on engineering design and behavior.
- When changing runtime, context, memory, or tool scheduling, add tests and update design docs.

## Current Core Features

- Streaming tool-call parsing emits tool-ready events while the model response is still arriving.
- The streaming runtime can execute read-only tools concurrently and side-effect tools exclusively.
- Runtime trace shows tool ready/start/end timing.
- Memory files are loaded into the system prompt under a dedicated `# Memory` section.
- Context compression records structured reports and uses tool-specific summary policies when possible.
