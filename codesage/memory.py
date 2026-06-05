"""Project and user memory loading."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

MEMORY_FILENAMES = ("CLAUDE.md", "CODESAGE.md")
USER_MEMORY_DIR = Path.home() / ".codesage"
_IMPORT_RE = re.compile(r"^@(.+\.md)\s*$", re.MULTILINE)


@dataclass
class MemorySource:
    path: Path
    content: str
    truncated: bool = False


@dataclass
class MemoryBundle:
    sources: list[MemorySource]
    max_chars: int
    truncated: bool = False

    @property
    def content(self) -> str:
        parts = []
        for source in self.sources:
            parts.append(f"## {source.path}\n{source.content}")
        text = "\n\n".join(parts).strip()
        if len(text) <= self.max_chars:
            return text
        return text[: self.max_chars] + "\n... (memory truncated)"


def load_memory(
    cwd: str | Path | None = None,
    user_dir: str | Path | None = None,
    max_chars: int = 12_000,
    max_import_depth: int = 3,
) -> MemoryBundle:
    """Load user and project memory files."""
    root = Path(cwd or Path.cwd()).expanduser().resolve()
    user_root = Path(user_dir).expanduser().resolve() if user_dir else USER_MEMORY_DIR

    files = []
    files.extend(_existing_memory_files(user_root))
    for directory in reversed(_project_dirs(root)):
        files.extend(_existing_memory_files(directory))

    sources = []
    total = 0
    truncated = False
    seen: set[Path] = set()
    for path in files:
        content = _read_with_imports(path, seen=seen, max_depth=max_import_depth)
        remaining = max_chars - total
        source_truncated = False
        if remaining <= 0:
            truncated = True
            break
        if len(content) > remaining:
            content = content[:remaining] + "\n... (memory source truncated)"
            source_truncated = True
            truncated = True
        total += len(content)
        sources.append(MemorySource(path=path, content=content, truncated=source_truncated))

    return MemoryBundle(sources=sources, max_chars=max_chars, truncated=truncated)


def format_memory_for_prompt(bundle: MemoryBundle) -> str:
    """Format memory for insertion into the system prompt."""
    if not bundle.sources:
        return ""
    return bundle.content


def _existing_memory_files(directory: Path) -> list[Path]:
    return [directory / name for name in MEMORY_FILENAMES if (directory / name).is_file()]


def _project_dirs(cwd: Path) -> list[Path]:
    dirs = [cwd]
    for parent in cwd.parents:
        dirs.append(parent)
        if parent == Path.home():
            break
    return dirs


def _read_with_imports(path: Path, seen: set[Path], max_depth: int) -> str:
    path = path.resolve()
    if path in seen:
        return f"[Skipped circular memory import: {path}]"
    seen.add(path)

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return f"[Unable to read memory file {path}: {e}]"

    if max_depth <= 0:
        return text

    def replace_import(match: re.Match) -> str:
        target = (path.parent / match.group(1).strip()).resolve()
        if not target.is_file():
            return f"[Missing memory import: {target}]"
        return _read_with_imports(target, seen=seen, max_depth=max_depth - 1)

    return _IMPORT_RE.sub(replace_import, text)
