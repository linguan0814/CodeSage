# CodeSage Demo Script

This script is for README demos, interviews, and project walkthroughs. It focuses on the agent runtime, not on surface-level chat.

## 1. Environment

```bash
cd /home/linguan/projects/CodeSage
. .venv/bin/activate

export OPENAI_API_KEY=sk-...
export OPENAI_BASE_URL=https://api.deepseek.com
export CODESAGE_MODEL=deepseek-chat
```

Check the test baseline:

```bash
python -m pytest -q
```

Expected current baseline:

```text
91 passed
```

## 2. Streaming Runtime

Start the agent with runtime trace:

```bash
python -m codesage --trace-runtime
```

Use a prompt that naturally triggers multiple read/search tools:

```text
整理 codesage/runtime.py、codesage/agent.py、codesage/llm.py 中流式工具执行的完整链路，说明 LLM 返回、工具调用、工具结果和 message 写入的顺序。
```

What to point out:

- The startup panel shows `Runtime: streaming`.
- Text and tool lifecycle events can interleave.
- Tool calls move through ready/start/end states.
- The runtime does not need to wait for the entire assistant response before scheduling a ready tool call.

Useful commands inside the REPL:

```text
/runtime
/trace
/tokens
```

Fallback comparison:

```bash
python -m codesage --no-stream-tools
```

Benchmark command:

```bash
python -m codesage bench-runtime --iterations 3
```

Talking point:

```text
The benchmark is synthetic, but it demonstrates the runtime difference:
blocking waits for the full assistant message, while streaming starts ready tools earlier.
```

## 3. Tool System And Safety

Ask the agent to inspect tool metadata:

```text
阅读 codesage/tools/base.py、codesage/runtime.py、codesage/tools/bash.py，总结 Tool 元数据如何影响并发、安全和上下文压缩。
```

What to show:

- `read_only`
- `concurrency_safe`
- `requires_permission`
- `summary()`
- bash command classification
- dangerous and interactive command blocking

Editing demo prompt:

```text
阅读 codesage/tools/edit.py，解释为什么 search-replace 编辑比直接整文件重写更适合 code agent。
```

Talking point:

```text
The edit tool requires an exact match and returns a diff, so the model cannot silently rewrite unrelated file content.
```

## 4. Context Compression

Inspect the design:

```text
阅读 codesage/context.py 和 docs/context-compression-report.md，说明 tool_snip、summarize、hard_collapse 三层压缩策略，以及 compression report 记录了什么。
```

What to point out:

- Large tool output is compressed first.
- Tool-specific `summary()` is preferred over generic first/last-line truncation.
- Old turns can be summarized.
- Hard collapse is the last resort.
- Compression must preserve user goals, edited files, failed tests, key errors, constraints, and unfinished tasks.

Reference sample:

```text
estimated tokens: 8954 -> 1970
layer: tool_snip
summary_source: tool_policy
```

## 5. Memory Injection

Show project memory:

```bash
sed -n '1,220p' CODESAGE.md
```

Ask the agent:

```text
解释 CODESAGE.md 在 CodeSage 启动时如何被加载，它和 README 的区别是什么？
```

Talking points:

- `CODESAGE.md` is operational memory for the agent.
- README is for humans.
- Memory is injected into the system prompt.
- CodeSage supports project memory, user memory, markdown imports, depth limits, and truncation.

Important distinction:

```text
Memory is startup knowledge. Context compression is runtime history management.
```

## 6. Multi-Agent Team

Ask for a team-style task:

```text
使用 agent_team 并行完成：
1. explorer: 梳理 runtime/context/memory/agent_team 的模块关系
2. reviewer: 审查这些模块可能的可靠性风险
3. verifier: 运行相关测试并总结结果
```

Expected tool shape:

```json
{
  "task": "Analyze core agent runtime modules",
  "members": [
    {"name": "explorer", "type": "explore", "task": "Map runtime, context, memory, and team modules"},
    {"name": "reviewer", "type": "review", "task": "Review reliability risks and missing tests"},
    {"name": "verifier", "type": "verify", "task": "Run relevant tests and summarize failures"}
  ]
}
```

What to point out:

- Each member has isolated message history.
- Each profile has different tool permissions.
- `verify` can run tests but cannot edit files.
- Only one `implement` member is allowed in a team.
- Recursive `agent` / `agent_team` calls are blocked in sub-agents.
- The main agent receives structured summaries rather than full child histories.

## 7. Resume Storyline

Use this order when explaining the project:

1. Code Agent 的核心不是聊天，而是 ReAct runtime。
2. 流式工具执行解决延迟和调度问题。
3. Tool metadata 解决并发、安全、压缩和权限问题。
4. Memory 和 context compression 解决长任务可靠性。
5. Multi-agent team 解决复杂任务拆分、上下文隔离和并行验证。

Avoid this framing:

```text
I wrapped an LLM API and added some tools.
```

Use this framing:

```text
I implemented the core runtime components of a terminal coding agent:
streaming tool execution, structured tool scheduling, context economy,
project memory, and typed sub-agent coordination.
```
