"""Multi-layer context compression.

Claude Code uses a 4-layer strategy:
  1. HISTORY_SNIP   - trim old tool outputs to a one-line summary
  2. Microcompact   - LLM-powered summary of old turns (cached)
  3. CONTEXT_COLLAPSE - aggressive compression when nearing hard limit
  4. Autocompact    - periodic background compaction

CodeSage implements the same idea in 3 layers:
  Layer 1 (tool_snip)   - replace verbose tool results with truncated versions
  Layer 2 (summarize)   - LLM-powered summary of old conversation
  Layer 3 (hard_collapse) - last resort: drop everything except summary + recent
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .llm import LLM
    from .tools.base import Tool


@dataclass
class CompressionReport:
    layer: str
    reason: str
    before_tokens: int
    after_tokens: int
    messages_before: int
    messages_after: int
    summary_source: str = "none"


def _approx_tokens(text: str) -> int:
    """Rough token count. ~3.5 chars/token for mixed en/zh content."""
    return len(text) // 3


def estimate_tokens(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        if m.get("content"):
            total += _approx_tokens(m["content"])
        if m.get("tool_calls"):
            total += _approx_tokens(str(m["tool_calls"]))
    return total


class ContextManager:
    def __init__(self, max_tokens: int = 128_000, tools: list[Tool] | None = None):
        self.max_tokens = max_tokens
        self.tools = tools or []
        self.reports: list[CompressionReport] = []
        # layer thresholds (fraction of max_tokens)
        self._snip_at = int(max_tokens * 0.50)    # 50% -> snip tool outputs
        self._summarize_at = int(max_tokens * 0.70)  # 70% -> LLM summarize
        self._collapse_at = int(max_tokens * 0.90)   # 90% -> hard collapse

    def maybe_compress(self, messages: list[dict], llm: LLM | None = None) -> bool:
        """Apply compression layers as needed. Returns True if any compression happened."""
        current = estimate_tokens(messages)
        compressed = False

        # Layer 1: snip verbose tool outputs
        if current > self._snip_at:
            before = estimate_tokens(messages)
            count_before = len(messages)
            if self._snip_tool_outputs(messages):
                compressed = True
                current = estimate_tokens(messages)
                self._record(
                    layer="tool_snip",
                    reason=f"token estimate {before} > snip threshold {self._snip_at}",
                    before_tokens=before,
                    after_tokens=current,
                    messages_before=count_before,
                    messages_after=len(messages),
                    summary_source="tool_policy",
                )

        # Layer 2: LLM-powered summarization of old turns
        if current > self._summarize_at and len(messages) > 10:
            before = estimate_tokens(messages)
            count_before = len(messages)
            if self._summarize_old(messages, llm, keep_recent=8):
                compressed = True
                current = estimate_tokens(messages)
                self._record(
                    layer="summarize",
                    reason=f"token estimate {before} > summarize threshold {self._summarize_at}",
                    before_tokens=before,
                    after_tokens=current,
                    messages_before=count_before,
                    messages_after=len(messages),
                    summary_source="llm" if llm else "extract",
                )

        # Layer 3: hard collapse - last resort
        if current > self._collapse_at and len(messages) > 4:
            before = estimate_tokens(messages)
            count_before = len(messages)
            self._hard_collapse(messages, llm)
            compressed = True
            self._record(
                layer="hard_collapse",
                reason=f"token estimate {before} > collapse threshold {self._collapse_at}",
                before_tokens=before,
                after_tokens=estimate_tokens(messages),
                messages_before=count_before,
                messages_after=len(messages),
                summary_source="llm" if llm else "extract",
            )

        return compressed

    def _snip_tool_outputs(self, messages: list[dict]) -> bool:
        """Layer 1: Truncate tool results over 1500 chars to their first/last lines.

        This mirrors Claude Code's HISTORY_SNIP which replaces old tool outputs
        with a one-line summary to reclaim context space.
        """
        changed = False
        for m in messages:
            if m.get("role") != "tool":
                continue
            content = m.get("content", "")
            if len(content) <= 1500:
                continue
            tool_summary = self._tool_summary_for_message(messages, m)
            if tool_summary:
                m["content"] = tool_summary
                changed = True
                continue
            lines = content.splitlines()
            if len(lines) <= 6:
                continue
            # keep first 3 + last 3 lines
            snipped = (
                "\n".join(lines[:3])
                + f"\n... ({len(lines)} lines, snipped to save context) ...\n"
                + "\n".join(lines[-3:])
            )
            m["content"] = snipped
            changed = True
        return changed

    def _summarize_old(self, messages: list[dict], llm: LLM | None,
                       keep_recent: int = 8) -> bool:
        """Layer 2: Summarize old conversation, keep recent messages intact."""
        if len(messages) <= keep_recent:
            return False

        split_at = self._safe_tail_start(messages, keep_recent)
        old = messages[:split_at]
        tail = messages[split_at:]

        summary = self._get_summary(old, llm)

        messages.clear()
        messages.append({
            "role": "user",
            "content": f"[Context compressed - conversation summary]\n{summary}",
        })
        messages.append({
            "role": "assistant",
            "content": "Got it, I have the context from our earlier conversation.",
        })
        messages.extend(tail)
        return True

    def _hard_collapse(self, messages: list[dict], llm: LLM | None):
        """Layer 3: Emergency compression. Keep only last 4 messages + summary."""
        split_at = self._safe_tail_start(messages, 4 if len(messages) > 4 else 2)
        tail = messages[split_at:]
        summary = self._get_summary(messages[:split_at], llm)

        messages.clear()
        messages.append({
            "role": "user",
            "content": f"[Hard context reset]\n{summary}",
        })
        messages.append({
            "role": "assistant",
            "content": "Context restored. Continuing from where we left off.",
        })
        messages.extend(tail)

    def _get_summary(self, messages: list[dict], llm: LLM | None) -> str:
        """Generate summary via LLM or fallback to extraction."""
        flat = self._flatten(messages)

        if llm:
            try:
                resp = llm.chat(
                    messages=[
                        {
                            "role": "system",
                            "content": (
                "Compress this conversation into a brief summary. "
                                "Preserve: user goals, file paths edited, "
                                "failed tests, key errors, user constraints, "
                                "unfinished tasks, decisions made, current task state. "
                                "Drop: verbose command output, code listings, "
                                "redundant back-and-forth."
                            ),
                        },
                        {"role": "user", "content": flat[:15000]},
                    ],
                )
                return resp.content
            except Exception:
                pass

        # fallback: extract key lines
        return self._extract_key_info(messages)

    def _tool_summary_for_message(self, messages: list[dict], tool_msg: dict) -> str | None:
        tool_call_id = tool_msg.get("tool_call_id")
        if not tool_call_id:
            return None
        call = self._find_tool_call(messages, tool_call_id)
        if not call:
            return None
        name = call.get("function", {}).get("name")
        raw_args = call.get("function", {}).get("arguments", "{}")
        tool = next((t for t in self.tools if t.name == name), None)
        if not tool:
            return None
        try:
            import json
            args = json.loads(raw_args)
        except Exception:
            args = {}
        return tool.summary(args, tool_msg.get("content", ""))

    @staticmethod
    def _find_tool_call(messages: list[dict], tool_call_id: str) -> dict | None:
        for msg in messages:
            for call in msg.get("tool_calls") or []:
                if isinstance(call, dict) and call.get("id") == tool_call_id:
                    return call
        return None

    @staticmethod
    def _safe_tail_start(messages: list[dict], keep_recent: int) -> int:
        start = max(0, len(messages) - keep_recent)
        while start > 0 and messages[start].get("role") == "tool":
            start -= 1
        return start

    def _record(
        self,
        layer: str,
        reason: str,
        before_tokens: int,
        after_tokens: int,
        messages_before: int,
        messages_after: int,
        summary_source: str,
    ) -> None:
        self.reports.append(CompressionReport(
            layer=layer,
            reason=reason,
            before_tokens=before_tokens,
            after_tokens=after_tokens,
            messages_before=messages_before,
            messages_after=messages_after,
            summary_source=summary_source,
        ))

    @staticmethod
    def _flatten(messages: list[dict]) -> str:
        parts = []
        for m in messages:
            role = m.get("role", "?")
            text = m.get("content", "") or ""
            if text:
                parts.append(f"[{role}] {text[:400]}")
        return "\n".join(parts)

    @staticmethod
    def _extract_key_info(messages: list[dict]) -> str:
        """Fallback: extract file paths, errors, and decisions without LLM."""
        import re
        files_seen = set()
        errors = []
        decisions = []

        for m in messages:
            text = m.get("content", "") or ""
            # extract file paths
            for match in re.finditer(r'[\w./\-]+\.\w{1,5}', text):
                files_seen.add(match.group())
            # extract error lines
            for line in text.splitlines():
                if 'error' in line.lower() or 'Error' in line:
                    errors.append(line.strip()[:150])

        parts = []
        if files_seen:
            parts.append(f"Files touched: {', '.join(sorted(files_seen)[:20])}")
        if errors:
            parts.append(f"Errors seen: {'; '.join(errors[:5])}")
        return "\n".join(parts) or "(no extractable context)"
