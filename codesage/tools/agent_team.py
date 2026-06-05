"""Parallel typed sub-agent teams."""

from __future__ import annotations

import concurrent.futures
import json
import re
from dataclasses import dataclass

from .agent import format_subagent_task, get_agent_profile, tools_for_profile
from .base import Tool


@dataclass
class TeamMemberResult:
    member: str
    type: str
    status: str
    summary: str
    files: list[str]
    commands: list[str]
    findings: list[str]
    errors: list[str]
    truncated: bool = False


class AgentTeamTool(Tool):
    name = "agent_team"
    description = (
        "Run a single-round team of typed sub-agents in parallel. "
        "Use this to split exploration, review, verification, and implementation "
        "subtasks while keeping each sub-agent's context isolated."
    )
    parameters = {
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": "Overall team objective",
            },
            "members": {
                "type": "array",
                "description": "Sub-agents to run in parallel",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "type": {
                            "type": "string",
                            "description": "general, explore, review, verify, or implement",
                        },
                        "task": {"type": "string"},
                    },
                    "required": ["name", "type", "task"],
                },
            },
        },
        "required": ["task", "members"],
    }

    _parent_agent = None

    def execute(self, task: str, members: list[dict]) -> str:
        if self._parent_agent is None:
            return "Error: agent_team tool not initialized (no parent agent)"
        if not members:
            return "Error: agent_team requires at least one member"

        implement_count = sum(1 for m in members if _member_type(m) == "implement")
        if implement_count > 1:
            return "Error: agent_team allows at most one implement member to avoid write conflicts"

        for member in members:
            profile_type = _member_type(member)
            if get_agent_profile(profile_type) is None:
                return f"Error: unknown agent type '{profile_type}' for member '{member.get('name', '?')}'"

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(members))) as pool:
            futures = [
                pool.submit(self._run_member, task, member)
                for member in members
            ]
            results = [future.result() for future in futures]

        return _format_team_results(task, results)

    def _run_member(self, team_task: str, member: dict) -> TeamMemberResult:
        from ..agent import Agent

        parent = self._parent_agent
        profile_type = _member_type(member)
        profile = get_agent_profile(profile_type)
        member_name = str(member.get("name") or profile_type)
        member_task = str(member.get("task") or team_task)

        sub = Agent(
            llm=parent.llm,
            tools=tools_for_profile(parent.tools, profile_type),
            max_context_tokens=parent.context.max_tokens,
            max_rounds=20,
            stream_tools=parent.stream_tools,
            max_parallel_tools=parent.max_parallel_tools,
        )

        try:
            result = sub.chat(format_subagent_task(
                profile,
                f"Team objective:\n{team_task}\n\nYour member task:\n{member_task}",
            ))
            truncated = False
            if len(result) > 5000:
                result = result[:4500] + "\n... (member output truncated)"
                truncated = True
            return _to_member_result(member_name, profile_type, "ok", result, truncated)
        except Exception as e:
            return TeamMemberResult(
                member=member_name,
                type=profile_type,
                status="error",
                summary=f"{e}",
                files=[],
                commands=[],
                findings=[],
                errors=[str(e)],
            )


def _member_type(member: dict) -> str:
    return str(member.get("type") or "general").strip().lower()


def _to_member_result(
    member: str,
    profile_type: str,
    status: str,
    output: str,
    truncated: bool,
) -> TeamMemberResult:
    return TeamMemberResult(
        member=member,
        type=profile_type,
        status=status,
        summary=output.strip(),
        files=_extract_files(output),
        commands=_extract_commands(output),
        findings=_extract_lines(output, ("finding", "risk", "issue", "bug")),
        errors=_extract_lines(output, ("error", "failed", "failure", "exception")),
        truncated=truncated,
    )


def _extract_files(text: str) -> list[str]:
    matches = re.findall(r"[\w./-]+\.[A-Za-z0-9]{1,8}", text)
    return sorted(set(matches))[:20]


def _extract_commands(text: str) -> list[str]:
    commands = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("commands:"):
            command = stripped.split(":", 1)[1].strip()
            if command:
                commands.append(command)
            continue
        if stripped.startswith(("$ ", "`")) or any(
            stripped.startswith(prefix)
            for prefix in ("python ", "pytest", "uv ", "git ", "npm ")
        ):
            commands.append(stripped.strip("`"))
    return commands[:20]


def _extract_lines(text: str, keywords: tuple[str, ...]) -> list[str]:
    lines = []
    for line in text.splitlines():
        if any(keyword in line.lower() for keyword in keywords):
            lines.append(line.strip()[:240])
    return lines[:20]


def _format_team_results(task: str, results: list[TeamMemberResult]) -> str:
    data = {
        "task": task,
        "members": [
            {
                "member": r.member,
                "type": r.type,
                "status": r.status,
                "summary": r.summary,
                "files": r.files,
                "commands": r.commands,
                "findings": r.findings,
                "errors": r.errors,
                "truncated": r.truncated,
            }
            for r in results
        ],
    }
    return "[Agent team completed]\n" + json.dumps(data, ensure_ascii=False, indent=2)
