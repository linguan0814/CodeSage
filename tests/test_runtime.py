import threading
import time

from codesage.agent import Agent
from codesage.llm import LLMResponse, StreamEvent, ToolCall
from codesage.runtime import StreamingToolExecutor
from codesage.tools.base import Tool


class _ReadTool(Tool):
    name = "read_mock"
    description = "read mock"
    parameters = {"type": "object", "properties": {}, "required": []}
    read_only = True
    concurrency_safe = True

    def __init__(self, events=None):
        self.events = events if events is not None else []

    def execute(self):
        self.events.append(("read_start", time.monotonic()))
        time.sleep(0.05)
        self.events.append(("read_end", time.monotonic()))
        return "read ok"


class _WriteTool(Tool):
    name = "write_mock"
    description = "write mock"
    parameters = {"type": "object", "properties": {}, "required": []}

    def __init__(self, events=None):
        self.events = events if events is not None else []

    def execute(self):
        self.events.append(("write_start", time.monotonic()))
        return "write ok"


class _FakeStreamingLLM:
    total_prompt_tokens = 0
    total_completion_tokens = 0

    def __init__(self):
        self.tool_executed = threading.Event()
        self.executed_before_done = False
        self.calls = 0

    def stream_chat(self, messages, tools=None, on_token=None):
        self.calls += 1
        if self.calls == 1:
            tc = ToolCall(id="call_1", name="read_mock", arguments={})
            yield StreamEvent(type="tool_call_ready", tool_index=0, tool_call=tc)
            self.executed_before_done = self.tool_executed.wait(timeout=1)
            yield StreamEvent(
                type="done",
                response=LLMResponse(content="", tool_calls=[tc]),
            )
            return
        yield StreamEvent(
            type="done",
            response=LLMResponse(content="finished"),
        )

    def chat(self, messages, tools=None, on_token=None):
        final = None
        for event in self.stream_chat(messages, tools=tools, on_token=on_token):
            if event.type == "done":
                final = event.response
        return final


class _AgentReadTool(_ReadTool):
    name = "read_mock"

    def __init__(self, signal):
        super().__init__()
        self.signal = signal

    def execute(self):
        self.signal.set()
        return "read ok"


class _InterruptTool(Tool):
    name = "interrupt_mock"
    description = "interrupt mock"
    parameters = {"type": "object", "properties": {}, "required": []}

    def execute(self):
        raise KeyboardInterrupt()


class _InterruptLLM:
    total_prompt_tokens = 0
    total_completion_tokens = 0

    def stream_chat(self, messages, tools=None, on_token=None):
        tc = ToolCall(id="call_interrupt", name="interrupt_mock", arguments={})
        yield StreamEvent(type="tool_call_ready", tool_index=0, tool_call=tc)
        yield StreamEvent(
            type="done",
            response=LLMResponse(content="", tool_calls=[tc]),
        )


class _FinalLLM:
    total_prompt_tokens = 0
    total_completion_tokens = 0

    def stream_chat(self, messages, tools=None, on_token=None):
        self.messages_seen = messages
        yield StreamEvent(type="done", response=LLMResponse(content="ok"))


def test_agent_executes_ready_tool_before_stream_done():
    llm = _FakeStreamingLLM()
    agent = Agent(llm=llm, tools=[_AgentReadTool(llm.tool_executed)], max_rounds=2)

    response = agent.chat("use a tool")

    assert llm.executed_before_done is True
    assert response == "finished"
    assert agent.messages[2]["tool_call_id"] == "call_1"


def test_agent_preserves_message_invariant_when_tool_is_interrupted():
    agent = Agent(llm=_InterruptLLM(), tools=[_InterruptTool()], max_rounds=1)

    try:
        agent.chat("interrupt")
    except KeyboardInterrupt:
        pass

    assert agent.messages[1]["role"] == "assistant"
    assert agent.messages[1]["tool_calls"][0]["id"] == "call_interrupt"
    assert agent.messages[2] == {
        "role": "tool",
        "tool_call_id": "call_interrupt",
        "content": "Error executing interrupt_mock: ",
    }


def test_agent_repairs_incomplete_tool_history_before_next_request():
    llm = _FinalLLM()
    agent = Agent(llm=llm, tools=[], max_rounds=1)
    agent.messages = [
        {"role": "user", "content": "first"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_missing",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                }
            ],
        },
    ]

    response = agent.chat("next")

    assert response == "ok"
    assert agent.messages[2] == {
        "role": "tool",
        "tool_call_id": "call_missing",
        "content": "Interrupted by user before tool result was recorded.",
    }
    assert agent.messages[3] == {"role": "user", "content": "next"}


def test_streaming_executor_runs_read_tools_before_exclusive_write():
    events = []
    tools = {
        "read_mock": _ReadTool(events),
        "write_mock": _WriteTool(events),
    }

    def lookup(name):
        return tools[name]

    def execute(tc):
        return tools[tc.name].execute(**tc.arguments)

    with StreamingToolExecutor(lookup, execute, max_workers=4) as executor:
        executor.submit(0, ToolCall(id="r1", name="read_mock", arguments={}))
        executor.submit(1, ToolCall(id="w1", name="write_mock", arguments={}))
        results = executor.results_in_order([
            ToolCall(id="r1", name="read_mock", arguments={}),
            ToolCall(id="w1", name="write_mock", arguments={}),
        ])

    names = [name for name, _ in events]
    assert names == ["read_start", "read_end", "write_start"]
    assert [result for _, result in results] == ["read ok", "write ok"]


def test_streaming_executor_emits_tool_lifecycle_events():
    events = []
    tool = _ReadTool()

    def lookup(name):
        return tool

    def execute(tc):
        return tool.execute(**tc.arguments)

    with StreamingToolExecutor(
        lookup,
        execute,
        on_tool_event=lambda state, name, args: events.append((state, name)),
    ) as executor:
        call = ToolCall(id="r1", name="read_mock", arguments={})
        executor.submit(0, call)
        executor.results_in_order([call])

    assert events == [("started", "read_mock"), ("done", "read_mock")]
