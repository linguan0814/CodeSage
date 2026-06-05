# Multi-Agent Team Design

## Motivation

The original single `agent(task)` tool creates one fresh-context sub-agent. That
is useful, but it does not model the more important production patterns in
Claude Code's AgentTool and coordinator work: typed sub-agents, tool isolation,
parallel execution, and compact structured results.

CodeSage now keeps the simple `agent` tool and adds a separate `agent_team`
tool for one-round parallel teams.

## Agent Profiles

Built-in profiles define what each child agent can do:

- `explore`: read-only codebase exploration with `read_file`, `grep`, `glob`.
- `review`: read-only bug/risk/test review with `read_file`, `grep`, `glob`.
- `verify`: read/search plus `bash` for test and check commands.
- `implement`: read/search plus `edit_file`, `write_file`, and `bash`.
- `general`: inherited non-recursive tools for compatibility.

All profiles remove recursive tools (`agent`, `agent_team`) before creating a
child agent. This avoids recursive agent trees and keeps cost/debugging bounded.

## Team Execution

`agent_team` accepts an overall task and a list of members. Each member has a
name, type, and task. Members run in parallel with independent message history
and context managers. The parent only receives the compact final summaries.

Results are returned in input order and include:

- `status`
- `member`
- `type`
- `summary`
- `files`
- `commands`
- `findings`
- `errors`
- `truncated`

This gives the parent agent enough information to integrate conclusions without
polluting its context with every child-agent tool call.

## Write Conflict Policy

The first team version allows at most one `implement` member. Explore, review,
and verify agents can safely run in parallel because they do not write files.
Multiple implementers are rejected to avoid concurrent edits to the same working
tree.

Future work could add git worktree isolation for multiple implementers, but that
is intentionally outside this version.

## Limitations

This is a single-round team, not a full coordinator:

- Child agents do not message each other.
- No background/resume mode.
- No worktree isolation.
- No team memory beyond the final structured result.

These constraints keep the feature small enough to test while adding the core
multi-agent architecture concepts needed for a portfolio-grade code agent.
