import json
import time

from codesage.agent import Agent
from codesage.llm import LLMResponse, StreamEvent
from codesage.tools import ALL_TOOLS, get_tool
from codesage.tools.agent_team import AgentTeamTool


class FakeTeamLLM:
    total_prompt_tokens = 0
    total_completion_tokens = 0

    def __init__(self, delay=0):
        self.delay = delay
        self.calls = []

    def stream_chat(self, messages, tools=None, on_token=None):
        self.calls.append({
            "messages": messages,
            "tools": [t["function"]["name"] for t in (tools or [])],
            "started": time.monotonic(),
        })
        if self.delay:
            time.sleep(self.delay)
        user = messages[-1]["content"]
        content = (
            "summary: completed member task\n"
            "files: codesage/runtime.py tests/test_runtime.py\n"
            "commands: pytest tests/test_runtime.py -q\n"
            f"findings: reviewed {user[:30]}\n"
            "errors: none\n"
        )
        self.calls[-1]["ended"] = time.monotonic()
        yield StreamEvent(type="done", response=LLMResponse(content=content))

    def chat(self, messages, tools=None, on_token=None):
        final = None
        for event in self.stream_chat(messages, tools=tools, on_token=on_token):
            if event.type == "done":
                final = event.response
        return final


def _team_tool(parent):
    tool = AgentTeamTool()
    tool._parent_agent = parent
    return tool


def test_agent_team_tool_schema_is_registered():
    team = get_tool("agent_team")
    assert team is not None
    schema = team.schema()
    assert schema["function"]["name"] == "agent_team"
    assert "members" in schema["function"]["parameters"]["properties"]


def test_agent_team_returns_structured_results_in_member_order():
    llm = FakeTeamLLM()
    parent = Agent(llm=llm, tools=ALL_TOOLS)
    result = _team_tool(parent).execute(
        task="inspect runtime",
        members=[
            {"name": "explorer", "type": "explore", "task": "map files"},
            {"name": "tester", "type": "verify", "task": "run tests"},
        ],
    )

    data = json.loads(result.split("\n", 1)[1])
    assert [m["member"] for m in data["members"]] == ["explorer", "tester"]
    assert data["members"][0]["type"] == "explore"
    assert data["members"][1]["type"] == "verify"
    assert "codesage/runtime.py" in data["members"][0]["files"]
    assert "pytest tests/test_runtime.py -q" in data["members"][1]["commands"]


def test_agent_team_filters_tools_by_member_type():
    llm = FakeTeamLLM()
    parent = Agent(llm=llm, tools=ALL_TOOLS)
    _team_tool(parent).execute(
        task="inspect runtime",
        members=[
            {"name": "explorer", "type": "explore", "task": "map files"},
            {"name": "tester", "type": "verify", "task": "run tests"},
            {"name": "coder", "type": "implement", "task": "edit code"},
        ],
    )

    tool_sets = [set(call["tools"]) for call in llm.calls]

    assert {"read_file", "grep", "glob"} in tool_sets
    assert {"read_file", "grep", "glob", "bash"} in tool_sets
    assert {
        "read_file",
        "grep",
        "glob",
        "edit_file",
        "write_file",
        "bash",
    } in tool_sets
    for tool_set in tool_sets:
        assert "agent" not in tool_set
        assert "agent_team" not in tool_set


def test_agent_team_rejects_multiple_implementers():
    parent = Agent(llm=FakeTeamLLM(), tools=ALL_TOOLS)
    result = _team_tool(parent).execute(
        task="implement twice",
        members=[
            {"name": "a", "type": "implement", "task": "edit a"},
            {"name": "b", "type": "implement", "task": "edit b"},
        ],
    )

    assert "at most one implement member" in result


def test_agent_team_runs_members_in_parallel():
    llm = FakeTeamLLM(delay=0.15)
    parent = Agent(llm=llm, tools=ALL_TOOLS)
    start = time.monotonic()
    _team_tool(parent).execute(
        task="parallel",
        members=[
            {"name": "a", "type": "explore", "task": "a"},
            {"name": "b", "type": "review", "task": "b"},
            {"name": "c", "type": "verify", "task": "c"},
        ],
    )
    elapsed = time.monotonic() - start

    assert elapsed < 0.35
    assert len(llm.calls) == 3
