# CodeSage Source Reading Notes

## Project Goal

CodeSage starts from CoreCoder's minimal Claude Code-like architecture and gradually extends it into a local repository coding agent.

## Reading Order

1. CLI entry
2. Agent loop
3. LLM client
4. Tool call protocol
5. File editing tool
6. Bash execution tool
7. Context and session management

## Initial Understanding

The core loop is:

User task -> LLM response -> tool call -> tool execution -> observation -> next LLM response -> final answer.

## Key Engineering Problems

- stable file editing
- safe command execution
- repository context management
- loop termination
- diff visibility
- test-driven repair
