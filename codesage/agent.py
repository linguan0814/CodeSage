"""Core agent loop.

This is the heart of CodeSage.  The pattern is simple:

    user message -> LLM (with tools) -> tool calls? -> execute -> loop
                                      -> text reply? -> return to user

It keeps looping until the LLM responds with plain text (no tool calls),
which means it's done working and ready to report back.
"""

import concurrent.futures
from .llm import LLM
from .tools import ALL_TOOLS
from .tools.base import Tool
from .tools.agent import AgentTool
from .prompt import system_prompt
from .context import ContextManager
from .runtime import StreamingToolExecutor
from .memory import format_memory_for_prompt, load_memory


class Agent:
    def __init__(
        self,
        llm: LLM,
        tools: list[Tool] | None = None,
        max_context_tokens: int = 128_000,
        max_rounds: int = 50,
        stream_tools: bool = True,
        max_parallel_tools: int = 8,
    ):
        self.llm = llm
        self.tools = tools if tools is not None else ALL_TOOLS
        self.messages: list[dict] = []
        self.context = ContextManager(max_tokens=max_context_tokens, tools=self.tools)
        self.max_rounds = max_rounds
        self.stream_tools = stream_tools
        self.max_parallel_tools = max_parallel_tools
        self.memory_bundle = load_memory()
        self._system = system_prompt(self.tools, memory=format_memory_for_prompt(self.memory_bundle))
        self._tools_by_name = {t.name: t for t in self.tools}
        self.last_runtime_trace = []

        # wire up sub-agent capability
        for t in self.tools:
            if isinstance(t, AgentTool) or hasattr(t, "_parent_agent"):
                t._parent_agent = self

    def _full_messages(self) -> list[dict]:
        return [{"role": "system", "content": self._system}] + self.messages

    def _tool_schemas(self) -> list[dict]:
        return [t.schema() for t in self.tools]

    def _get_tool(self, name: str) -> Tool | None:
        return self._tools_by_name.get(name)

    def chat(self, user_input: str, on_token=None, on_tool=None, on_tool_event=None) -> str:
        """Process one user message. May involve multiple LLM/tool rounds."""
        self._repair_incomplete_tool_results()
        if not self.stream_tools:
            return self._chat_blocking(user_input, on_token=on_token, on_tool=on_tool)

        self.messages.append({"role": "user", "content": user_input})
        self.context.maybe_compress(self.messages, self.llm)

        for _ in range(self.max_rounds):
            resp = None
            with StreamingToolExecutor(
                tool_lookup=self._get_tool,
                execute_tool=self._exec_tool,
                on_tool=on_tool,
                on_tool_event=on_tool_event,
                max_workers=self.max_parallel_tools,
            ) as executor:
                for event in self.llm.stream_chat(
                    messages=self._full_messages(),
                    tools=self._tool_schemas(),
                    on_token=on_token,
                ):
                    if event.type == "tool_call_ready" and event.tool_call is not None:
                        executor.submit(event.tool_index or 0, event.tool_call)
                    elif event.type == "done":
                        resp = event.response

                if resp is None:
                    return "(empty model response)"

                # no tool calls -> LLM is done, return text
                if not resp.tool_calls:
                    self.last_runtime_trace = executor.traces
                    self.messages.append(resp.message)
                    return resp.content

                # tool calls -> append assistant message, then feed tool results back
                self.messages.append(resp.message)
                try:
                    results = executor.results_in_order(resp.tool_calls)
                except KeyboardInterrupt:
                    results = executor.interrupted_results(resp.tool_calls)
                    self._append_tool_results(results)
                    self.last_runtime_trace = executor.traces
                    raise
                self.last_runtime_trace = executor.traces
                self._append_tool_results(results)

            # compress if tool outputs are big
            self.context.maybe_compress(self.messages, self.llm)

        return "(reached maximum tool-call rounds)"

    def _append_tool_results(self, results: list[tuple]) -> None:
        """Append tool results while preserving the OpenAI message invariant."""
        self.messages.extend(
            {
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            }
            for tc, result in results
        )

    def _repair_incomplete_tool_results(self) -> None:
        """Insert placeholder tool results for interrupted tool-call turns."""
        repaired = []
        i = 0
        changed = False
        while i < len(self.messages):
            msg = self.messages[i]
            repaired.append(msg)
            tool_calls = msg.get("tool_calls") if msg.get("role") == "assistant" else None
            if not tool_calls:
                i += 1
                continue

            expected_ids = [
                tc.get("id")
                for tc in tool_calls
                if isinstance(tc, dict) and tc.get("id")
            ]
            seen_ids = set()
            j = i + 1
            while j < len(self.messages) and self.messages[j].get("role") == "tool":
                tool_msg = self.messages[j]
                seen_ids.add(tool_msg.get("tool_call_id"))
                repaired.append(tool_msg)
                j += 1

            for tool_call_id in expected_ids:
                if tool_call_id not in seen_ids:
                    repaired.append({
                        "role": "tool",
                        "tool_call_id": tool_call_id,
                        "content": "Interrupted by user before tool result was recorded.",
                    })
                    changed = True

            i = j

        if changed:
            self.messages[:] = repaired

    def _chat_blocking(self, user_input: str, on_token=None, on_tool=None) -> str:
        """Compatibility path: wait for the full model response before tools."""
        self._repair_incomplete_tool_results()
        self.messages.append({"role": "user", "content": user_input})
        self.context.maybe_compress(self.messages, self.llm)

        for _ in range(self.max_rounds):
            resp = self.llm.chat(
                messages=self._full_messages(),
                tools=self._tool_schemas(),
                on_token=on_token,
            )

            if not resp.tool_calls:
                self.last_runtime_trace = []
                self.messages.append(resp.message)
                return resp.content

            self.messages.append(resp.message)

            if len(resp.tool_calls) == 1:
                tc = resp.tool_calls[0]
                if on_tool:
                    on_tool(tc.name, tc.arguments)
                result = self._exec_tool(tc)
                self.messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
            else:
                results = self._exec_tools_parallel(resp.tool_calls, on_tool)
                for tc, result in zip(resp.tool_calls, results):
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result,
                    })

            self.context.maybe_compress(self.messages, self.llm)

        return "(reached maximum tool-call rounds)"

    def _exec_tool(self, tc) -> str:
        """Execute a single tool call, returning the result string."""
        tool = self._get_tool(tc.name)
        if tool is None:
            return f"Error: unknown tool '{tc.name}'"
        try:
            return tool.execute(**tc.arguments)
        except TypeError as e:
            return f"Error: bad arguments for {tc.name}: {e}"
        except Exception as e:
            return f"Error executing {tc.name}: {e}"

    def _exec_tools_parallel(self, tool_calls, on_tool=None) -> list[str]:
        """Run multiple tool calls concurrently using threads.

        This is inspired by Claude Code's StreamingToolExecutor which starts
        executing tools while the model is still generating.  We simplify to:
        when the model returns N tool calls at once, run them in parallel.
        """
        for tc in tool_calls:
            if on_tool:
                on_tool(tc.name, tc.arguments)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(self._exec_tool, tc) for tc in tool_calls]
            return [f.result() for f in futures]

    def reset(self):
        """Clear conversation history."""
        self.messages.clear()
