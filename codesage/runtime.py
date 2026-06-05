"""Streaming tool execution for the agent loop."""

from __future__ import annotations

import concurrent.futures
import time
from dataclasses import dataclass
from typing import Callable

from .llm import ToolCall
from .tools.base import Tool


@dataclass
class ToolTrace:
    index: int
    name: str
    ready_at: float
    started_at: float | None = None
    ended_at: float | None = None
    mode: str = "exclusive"


class StreamingToolExecutor:
    """Schedule tools while the model stream is still arriving."""

    def __init__(
        self,
        tool_lookup: Callable[[str], Tool | None],
        execute_tool: Callable[[ToolCall], str],
        on_tool=None,
        on_tool_event=None,
        max_workers: int = 8,
    ):
        self.tool_lookup = tool_lookup
        self.execute_tool = execute_tool
        self.on_tool = on_tool
        self.on_tool_event = on_tool_event
        self.max_workers = max_workers
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
        self._futures: dict[int, concurrent.futures.Future[str]] = {}
        self._tool_calls: dict[int, ToolCall] = {}
        self._traces: dict[int, ToolTrace] = {}
        self._closed = False

    @property
    def traces(self) -> list[ToolTrace]:
        return [self._traces[i] for i in sorted(self._traces)]

    def submit(self, index: int, tool_call: ToolCall):
        """Submit a ready tool call if it has not already been scheduled."""
        if index in self._futures:
            return

        tool = self.tool_lookup(tool_call.name)
        is_concurrent = bool(tool and tool.concurrency_safe)
        prior_futures = list(self._futures.values())
        mode = "concurrent" if is_concurrent else "exclusive"
        self._tool_calls[index] = tool_call
        self._traces[index] = ToolTrace(
            index=index,
            name=tool_call.name,
            ready_at=time.monotonic(),
            mode=mode,
        )

        if self.on_tool:
            self.on_tool(tool_call.name, tool_call.arguments)

        if is_concurrent:
            future = self._pool.submit(self._run_traced, index, tool_call)
        else:
            future = self._pool.submit(self._run_after, prior_futures, index, tool_call)
        self._futures[index] = future

    def ensure_submitted(self, tool_calls: list[ToolCall]):
        """Submit calls that were not emitted early by the stream parser."""
        for index, tool_call in enumerate(tool_calls):
            self.submit(index, tool_call)

    def results_in_order(self, tool_calls: list[ToolCall]) -> list[tuple[ToolCall, str]]:
        """Wait for all submitted calls and return results in message order."""
        self.ensure_submitted(tool_calls)
        results = []
        for index, tool_call in enumerate(tool_calls):
            result = self._futures[index].result()
            results.append((tool_call, result))
        return results

    def interrupted_results(self, tool_calls: list[ToolCall]) -> list[tuple[ToolCall, str]]:
        """Return completed results and interruption placeholders for the rest."""
        results = []
        for index, tool_call in enumerate(tool_calls):
            future = self._futures.get(index)
            if future is None:
                results.append((tool_call, "Interrupted by user before tool execution started."))
                continue
            if future.done():
                try:
                    result = future.result()
                except BaseException as e:
                    result = f"Error executing {tool_call.name}: {e}"
            else:
                future.cancel()
                result = "Interrupted by user before tool execution completed."
            results.append((tool_call, result))
        return results

    def close(self, wait: bool = True, cancel_futures: bool = False):
        if not self._closed:
            self._pool.shutdown(wait=wait, cancel_futures=cancel_futures)
            self._closed = True

    def _run_after(
        self,
        prior_futures: list[concurrent.futures.Future[str]],
        index: int,
        tool_call: ToolCall,
    ) -> str:
        concurrent.futures.wait(prior_futures)
        return self._run_traced(index, tool_call)

    def _run_traced(self, index: int, tool_call: ToolCall) -> str:
        trace = self._traces[index]
        trace.started_at = time.monotonic()
        if self.on_tool_event:
            self.on_tool_event("started", tool_call.name, tool_call.arguments)
        try:
            return self.execute_tool(tool_call)
        finally:
            trace.ended_at = time.monotonic()
            if self.on_tool_event:
                self.on_tool_event("done", tool_call.name, tool_call.arguments)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is KeyboardInterrupt:
            self.close(wait=False, cancel_futures=True)
        else:
            self.close()
