# Context and Memory Design

## Motivation

Code agents need two kinds of long-lived context:

- Project memory: stable instructions such as architecture notes, test commands,
  coding style, and workflow constraints.
- Conversation memory: task state accumulated during a session, including files
  inspected, edits made, failed tests, and user constraints.

Claude Code treats these as first-class runtime inputs. It loads markdown memory
files and compresses long conversations instead of simply dropping old messages.
CodeSage now follows the same design direction with a smaller Python
implementation.

## Memory Loading

CodeSage loads markdown memory before building the system prompt:

- User memory: `~/.codesage/CLAUDE.md`, `~/.codesage/CODESAGE.md`.
- Project memory: `CLAUDE.md`, `CODESAGE.md`, searched from parent directories
  down to the current working directory.
- Imports: memory files may include `@relative/file.md`.
- Safety limits: circular imports are skipped and total memory is capped.

The system prompt gets a dedicated `# Memory` section so durable project
instructions do not mix with tool descriptions or transient environment data.

## Context Compression

The context manager keeps the existing three layers but records structured
reports for each compression event:

- `tool_snip`: compress large tool outputs first.
- `summarize`: summarize older turns while preserving recent context.
- `hard_collapse`: emergency replacement of old context with a compact state.

Tool output compression now prefers each tool's `summary()` method. This lets
tools decide what matters in their own output, instead of relying only on a
generic first-lines/last-lines truncation.

Compression summaries are instructed to preserve:

- user goals and explicit constraints
- edited files and inspected files
- failed tests and key errors
- unfinished tasks and decisions made

## Reliability

The previous streaming-runtime work introduced a strict message invariant:
assistant tool calls must always be followed by matching tool results. Context
compression preserves that invariant by keeping tool-result blocks attached to
their assistant tool-call messages when choosing the recent tail.

This makes context compression safe to run before the next LLM request, even
after long tool-heavy sessions or user interruptions.
