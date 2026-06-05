"""Sub-agent spawning (inspired by Claude Code's AgentTool, 1397 lines).

The idea: for complex sub-tasks, spawn an independent agent with its own
conversation history and tool access. This lets the main agent delegate
work like "go research this codebase and report back" without polluting
its own context window.

The sub-agent runs to completion and returns a text summary.
"""

from dataclasses import dataclass

from .base import Tool


READ_ONLY_TOOLS = {"read_file", "grep", "glob"}
VERIFY_TOOLS = READ_ONLY_TOOLS | {"bash"}
IMPLEMENT_TOOLS = READ_ONLY_TOOLS | {"edit_file", "write_file", "bash"}
RECURSIVE_TOOLS = {"agent", "agent_team"}


@dataclass(frozen=True)
class AgentProfile:
    name: str
    description: str
    allowed_tools: set[str] | None
    prompt: str


AGENT_PROFILES = {
    "explore": AgentProfile(
        name="explore",
        description="Read-only codebase exploration.",
        allowed_tools=READ_ONLY_TOOLS,
        prompt=(
            "You are an exploration sub-agent. Inspect the codebase using only "
            "read/search tools. Do not propose edits as completed work. Return "
            "a concise summary with relevant files and findings."
        ),
    ),
    "review": AgentProfile(
        name="review",
        description="Read-only review and risk analysis.",
        allowed_tools=READ_ONLY_TOOLS,
        prompt=(
            "You are a review sub-agent. Look for bugs, regressions, missing "
            "tests, and risky assumptions. Return findings with file paths and "
            "severity when possible."
        ),
    ),
    "verify": AgentProfile(
        name="verify",
        description="Verification with read/search tools and shell commands.",
        allowed_tools=VERIFY_TOOLS,
        prompt=(
            "You are a verification sub-agent. Run relevant checks and tests, "
            "inspect failures, and report commands, exit status, and errors. "
            "Do not modify files."
        ),
    ),
    "implement": AgentProfile(
        name="implement",
        description="Implementation with editing and test commands.",
        allowed_tools=IMPLEMENT_TOOLS,
        prompt=(
            "You are an implementation sub-agent. Make focused code changes, "
            "then verify them with relevant commands. Keep changes small and "
            "summarize edited files."
        ),
    ),
    "general": AgentProfile(
        name="general",
        description="General-purpose sub-agent with inherited non-recursive tools.",
        allowed_tools=None,
        prompt=(
            "You are a general-purpose sub-agent. Complete the delegated task "
            "independently and return a concise structured summary."
        ),
    ),
}


def get_agent_profile(profile_type: str | None) -> AgentProfile | None:
    return AGENT_PROFILES.get((profile_type or "general").strip().lower())


def tools_for_profile(parent_tools: list[Tool], profile_type: str | None) -> list[Tool]:
    profile = get_agent_profile(profile_type)
    if profile is None:
        return []

    tools = [t for t in parent_tools if t.name not in RECURSIVE_TOOLS]
    if profile.allowed_tools is None:
        return tools
    return [t for t in tools if t.name in profile.allowed_tools]


def format_subagent_task(profile: AgentProfile, task: str) -> str:
    return (
        f"{profile.prompt}\n\n"
        "Return your final answer with these sections when applicable:\n"
        "- summary\n"
        "- files\n"
        "- commands\n"
        "- findings\n"
        "- errors\n\n"
        f"Task:\n{task}"
    )


class AgentTool(Tool):
    name = "agent"
    description = (
        "Spawn a sub-agent to handle a complex sub-task independently. "
        "The sub-agent has its own context and tool access. Use this for: "
        "researching a codebase, implementing a multi-step change in isolation, "
        "or any task that would benefit from a fresh context window."
    )
    parameters = {
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": "What the sub-agent should accomplish",
            },
            "type": {
                "type": "string",
                "description": "Sub-agent type: general, explore, review, verify, or implement",
            },
        },
        "required": ["task"],
    }

    # set by Agent.__init__ after construction
    _parent_agent = None

    def execute(self, task: str, type: str = "general") -> str:
        if self._parent_agent is None:
            return "Error: agent tool not initialized (no parent agent)"
        profile = get_agent_profile(type)
        if profile is None:
            return f"Error: unknown agent type '{type}'"

        # import here to avoid circular dep
        from ..agent import Agent

        parent = self._parent_agent
        sub = Agent(
            llm=parent.llm,
            tools=tools_for_profile(parent.tools, type),
            max_context_tokens=parent.context.max_tokens,
            max_rounds=20,
            stream_tools=parent.stream_tools,
            max_parallel_tools=parent.max_parallel_tools,
        )

        try:
            result = sub.chat(format_subagent_task(profile, task))
            # trim long results to avoid blowing up parent's context
            if len(result) > 5000:
                result = result[:4500] + "\n... (sub-agent output truncated)"
            return f"[Sub-agent completed type={profile.name}]\n{result}"
        except Exception as e:
            return f"Sub-agent error: {e}"
