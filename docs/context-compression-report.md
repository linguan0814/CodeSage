# Context Compression Report

## Scenario

This report uses a synthetic long session with repeated debugging turns:

- 12 user turns mentioning a stable goal and constraint.
- 12 assistant turns.
- 12 large tool outputs containing a pytest failure and assertion error.

The goal is to verify context economics, not benchmark real model quality.

## Result

Configuration:

```text
max_tokens = 4000
snip threshold = 2000
summarize threshold = 2800
collapse threshold = 3600
```

Observed output:

```text
before:   8954 estimated tokens
after:    1970 estimated tokens
messages: 36
layer:    tool_snip
source:   tool_policy
```

Compression report:

```text
CompressionReport(
  layer='tool_snip',
  reason='token estimate 8954 > snip threshold 2000',
  before_tokens=8954,
  after_tokens=1970,
  messages_before=36,
  messages_after=36,
  summary_source='tool_policy'
)
```

## Interpretation

The first compression layer was enough to bring the session below the summarize
threshold. This is the desired behavior: cheap deterministic compression should
run before any LLM-powered summary call.

The compressed session keeps all message turns, but large tool outputs are
reduced. This preserves the agent's ability to reason over task flow while
removing the noisiest context source.

## Engineering Notes

- Tool compression is policy-driven through `Tool.summary()`.
- Old-turn summarization remains available for longer multi-task sessions.
- Hard collapse remains the emergency fallback.
- Tool-call/tool-result pairs are kept together when preserving recent context.
