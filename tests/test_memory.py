from pathlib import Path

from codesage.memory import format_memory_for_prompt, load_memory
from codesage.prompt import system_prompt


def test_project_memory_loads_claude_and_codesage(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("Use pytest.\n")
    (tmp_path / "CODESAGE.md").write_text("Prefer small patches.\n")

    bundle = load_memory(cwd=tmp_path, user_dir=tmp_path / "missing")

    assert [source.path.name for source in bundle.sources] == ["CLAUDE.md", "CODESAGE.md"]
    assert "Use pytest." in bundle.content
    assert "Prefer small patches." in bundle.content


def test_user_and_project_memory_are_combined(tmp_path):
    user_dir = tmp_path / "user"
    project_dir = tmp_path / "project"
    user_dir.mkdir()
    project_dir.mkdir()
    (user_dir / "CLAUDE.md").write_text("Personal style.\n")
    (project_dir / "CLAUDE.md").write_text("Project workflow.\n")

    bundle = load_memory(cwd=project_dir, user_dir=user_dir)

    assert "Personal style." in bundle.content
    assert "Project workflow." in bundle.content
    assert bundle.sources[0].path == user_dir / "CLAUDE.md"


def test_memory_imports_relative_markdown(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("Main\n@notes.md\n")
    (tmp_path / "notes.md").write_text("Imported note.\n")

    bundle = load_memory(cwd=tmp_path, user_dir=tmp_path / "missing")

    assert "Main" in bundle.content
    assert "Imported note." in bundle.content


def test_memory_import_cycle_is_limited(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("@notes.md\n")
    (tmp_path / "notes.md").write_text("@CLAUDE.md\n")

    bundle = load_memory(cwd=tmp_path, user_dir=tmp_path / "missing")

    assert "Skipped circular memory import" in bundle.content


def test_memory_truncates_long_content(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("x" * 100)

    bundle = load_memory(cwd=tmp_path, user_dir=tmp_path / "missing", max_chars=20)

    assert bundle.truncated is True
    assert "memory source truncated" in bundle.sources[0].content


def test_system_prompt_includes_memory_section():
    prompt = system_prompt([], memory="Always run pytest.")

    assert "# Memory" in prompt
    assert "Always run pytest." in prompt
