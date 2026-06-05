"""Shell command execution with safety checks.

Claude Code's BashTool is 1,143 lines. This is the distilled version:
- Output capture with truncation (head+tail preserved)
- Timeout support
- Dangerous command detection
- Working directory tracking (cd awareness)
"""

import os
import re
import subprocess
from .base import Tool

# track cwd across commands (Claude Code does this too)
_cwd: str | None = None

# patterns that could wreck the filesystem or leak secrets
_DANGEROUS_PATTERNS = [
    (r"\brm\s+(-\w*)?-r\w*\s+(/|~|\$HOME)", "recursive delete on home/root"),
    (r"\brm\s+(-\w*)?-rf\s", "force recursive delete"),
    (r"\bmkfs\b", "format filesystem"),
    (r"\bdd\s+.*of=/dev/", "raw disk write"),
    (r">\s*/dev/sd[a-z]", "overwrite block device"),
    (r"\bchmod\s+(-R\s+)?777\s+/", "chmod 777 on root"),
    (r":\(\)\s*\{.*:\|:.*\}", "fork bomb"),
    (r"\bcurl\b.*\|\s*(sudo\s+)?bash", "pipe curl to bash"),
    (r"\bwget\b.*\|\s*(sudo\s+)?bash", "pipe wget to bash"),
]

_INTERACTIVE_PATTERNS = [
    (r"^\s*(vim|vi|nano|less|more|top|htop|ssh)\b", "interactive terminal command"),
    (r"^\s*python(3)?\s*$", "interactive python shell"),
    (r"^\s*node\s*$", "interactive node shell"),
]

_WRITE_PATTERNS = [
    r"\b(rm|mv|cp|chmod|chown|mkdir|touch)\b",
    r"\b(git\s+commit|git\s+push|git\s+reset|git\s+checkout)\b",
    r">\s*[^&]",
    r"\bsed\s+-i\b",
]

_READ_PATTERNS = [
    r"\b(cat|head|tail|ls|pwd|find|stat)\b",
]

_SEARCH_PATTERNS = [
    r"\b(grep|rg|ag)\b",
]


class BashTool(Tool):
    name = "bash"
    description = (
        "Execute a shell command. Returns stdout, stderr, and exit code. "
        "Use this for running tests, installing packages, git operations, etc."
    )
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to run",
            },
            "timeout": {
                "type": "integer",
                "description": "Timeout in seconds (default 120)",
            },
        },
        "required": ["command"],
    }

    def execute(self, command: str, timeout: int = 120) -> str:
        global _cwd
        # safety check
        warning = _check_dangerous(command)
        if warning:
            return f"⚠ Blocked: {warning}\nCommand: {command}\nIf intentional, modify the command to be more specific."
        if _classify_command(command) == "interactive":
            return f"Blocked: interactive command is not supported.\nCommand: {command}"

        # use tracked working directory
        cwd = _cwd or os.getcwd()

        try:
            proc = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=cwd,
            )

            # track cd commands so next command runs in the right place
            if proc.returncode == 0:
                _update_cwd(command, cwd)
            out = proc.stdout
            if proc.stderr:
                out += f"\n[stderr]\n{proc.stderr}"
            if proc.returncode != 0:
                out += f"\n[exit code: {proc.returncode}]"
            # keep head + tail to preserve the most useful info
            if len(out) > 15_000:
                out = (
                    out[:6000]
                    + f"\n\n... truncated ({len(out)} chars total) ...\n\n"
                    + out[-3000:]
                )
            return out.strip() or "(no output)"
        except subprocess.TimeoutExpired:
            return f"Error: timed out after {timeout}s"
        except Exception as e:
            return f"Error running command: {e}"


def _check_dangerous(cmd: str) -> str | None:
    """Return a warning string if the command looks destructive, else None."""
    for pattern, reason in _DANGEROUS_PATTERNS:
        if re.search(pattern, cmd):
            return reason
    return None


def _classify_command(cmd: str) -> str:
    """Classify a shell command for permission and scheduling decisions."""
    for pattern, _reason in _INTERACTIVE_PATTERNS:
        if re.search(pattern, cmd):
            return "interactive"
    if _check_dangerous(cmd):
        return "dangerous"
    if any(re.search(pattern, cmd) for pattern in _WRITE_PATTERNS):
        return "write"
    if any(re.search(pattern, cmd) for pattern in _SEARCH_PATTERNS):
        return "search"
    if any(re.search(pattern, cmd) for pattern in _READ_PATTERNS):
        return "read"
    return "unknown"


def _update_cwd(command: str, current_cwd: str):
    """Track directory changes from cd commands."""
    global _cwd
    # simple heuristic: look for cd at the end of a && chain or standalone
    parts = command.split("&&")
    for part in parts:
        part = part.strip()
        if part.startswith("cd "):
            target = part[3:].strip().strip("'\"")
            if target:
                new_dir = os.path.normpath(os.path.join(current_cwd, os.path.expanduser(target)))
                if os.path.isdir(new_dir):
                    _cwd = new_dir
