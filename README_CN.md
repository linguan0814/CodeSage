# CodeSage：终端 AI 编程 Agent 核心运行时

CodeSage 是一个基于 Python 的终端 AI 编程 Agent 项目，重点实现现代 Code Agent 的核心运行时部件：流式 ReAct 循环、工具调度、上下文压缩、项目记忆、多 Agent 协同、安全编辑和运行时可观测性。

这个项目的重点不是再做一个聊天壳，而是把 Code Agent 真正容易出问题、也最能体现工程能力的部分拆开实现：LLM 如何边流式返回边触发工具，工具如何并发和门控，长上下文如何压缩，项目记忆如何注入，复杂任务如何拆给隔离的子 Agent。

## 核心能力

| 模块 | 能力 |
|---|---|
| 流式执行 | 增量解析 OpenAI-compatible `tool_calls`，在 JSON 参数完整后发出 `tool_call_ready` 并提前调度工具。 |
| 工具调度 | 只读且并发安全的工具并行执行，写操作串行执行，并记录 ready/start/end trace。 |
| 上下文经济 | 支持 tool snip、old-turn summary、hard collapse 三层压缩，并生成结构化 compression report。 |
| 项目记忆 | 启动时加载 `CODESAGE.md` / `CLAUDE.md` 和用户级 memory，支持 `@path` markdown import。 |
| 多 Agent 团队 | 支持 `explore`、`review`、`verify`、`implement`、`general` 五类子 Agent profile。 |
| 安全工具系统 | 支持 search-replace 编辑、diff 输出、bash 风险分类、危险命令阻断和消息历史修复。 |

当前验证基线：

- 测试基线：`91 passed`。
- 合成 benchmark：流式工具执行相比阻塞式执行延迟降低约 `33.4%`。
- 压缩样例：上下文 estimated tokens 从 `8954` 降至 `1970`。

## 运行时架构

```mermaid
flowchart LR
    A["用户任务"] --> B["System Prompt + Memory"]
    B --> C["LLM Stream"]
    C --> D["Tool-call Parser"]
    D --> E["Streaming Scheduler"]
    E --> F["Tool Executor"]
    F --> G["Tool Result"]
    G --> H["Message History"]
    H --> I["Context Manager"]
    I --> C
```

核心循环：

1. LLM 流式返回 assistant 文本和 partial tool-call delta。
2. Runtime 累积 tool id、name 和 JSON arguments。
3. 当某个工具调用参数完整后，调度器可以在完整 assistant message 结束前启动工具。
4. 工具结果按 `tool_call_id` 写回 message history。
5. 上下文管理器在 token 压力增长时压缩历史，同时保留用户目标、已修改文件、失败测试、关键错误、约束和未完成事项。

## 快速开始

```bash
pip install -e .
```

配置任意 OpenAI-compatible API：

```bash
export OPENAI_API_KEY=sk-...
export OPENAI_BASE_URL=https://api.deepseek.com
export CODESAGE_MODEL=deepseek-chat
```

启动交互模式：

```bash
python -m codesage
```

显示流式工具 trace：

```bash
python -m codesage --trace-runtime
```

运行 benchmark：

```bash
python -m codesage bench-runtime --iterations 3
```

运行测试：

```bash
. .venv/bin/activate
python -m pytest -q
```

## 常用命令

```text
/runtime         查看 runtime 模式和并行工具数量
/trace           查看最近 runtime trace
/compact         手动压缩上下文
/tokens          查看 token 使用和成本估算
/diff            查看本轮会话修改的文件
/save            保存 session
/sessions        查看已保存 session
/reset           清空对话历史
/model <name>    切换模型
quit             退出
```

## 设计文档

- `docs/streaming-runtime-design.md`：流式工具执行设计。
- `docs/runtime-benchmark-report.md`：阻塞式 vs 流式 runtime benchmark。
- `docs/context-memory-design.md`：memory 和 context 设计。
- `docs/context-compression-report.md`：上下文压缩样例。
- `docs/multi-agent-team-design.md`：typed multi-agent team 设计。

## 后续方向

- 两阶段权限门控：对风险工具调用和写文件操作增加更明确的 confirm / execute 流程。
- 任务级评测集：覆盖 repo 探索、工具调用准确率、bug 修复、测试修复和恢复可靠性。
- 长上下文恢复评测：衡量压缩后目标、错误、文件和用户约束的保留率。
- Trace 导出：支持 run-level 复盘和更完整的 Agent 调试报告。

## License

MIT.
