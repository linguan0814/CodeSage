"""Tests for core modules: config, context, session, imports."""

import os
import pathlib

from codesage import Agent, LLM, Config, ALL_TOOLS, __version__
from codesage.context import ContextManager, estimate_tokens
from codesage.session import save_session, load_session, list_sessions
from codesage.tools import get_tool
from codesage.tools.base import Tool


def test_version():
    assert __version__ == "0.3.0"


def test_public_api_exports():
    """Users should be able to import key classes from the top-level package."""
    assert Agent is not None
    assert LLM is not None
    assert Config is not None
    assert len(ALL_TOOLS) == 8


def test_config_from_env():
    os.environ["CODESAGE_MODEL"] = "test-model"
    c = Config.from_env()
    assert c.model == "test-model"
    del os.environ["CODESAGE_MODEL"]


def test_config_defaults(monkeypatch):
    import codesage.config as config_module

    monkeypatch.setattr(config_module, "_load_dotenv", lambda: None)
    # temporarily clear relevant env vars
    saved = {}
    for k in ["CODESAGE_MODEL", "CODESAGE_MAX_TOKENS"]:
        if k in os.environ:
            saved[k] = os.environ.pop(k)

    c = Config.from_env()
    assert c.model == "gpt-4o"
    assert c.max_tokens == 4096
    assert c.temperature == 0.0

    os.environ.update(saved)


# --- Context ---

def test_estimate_tokens():
    msgs = [{"role": "user", "content": "hello world"}]
    t = estimate_tokens(msgs)
    assert t > 0
    assert t < 100


def test_context_snip():
    ctx = ContextManager(max_tokens=3000)
    msgs = [
        {"role": "tool", "tool_call_id": "t1", "content": "x\n" * 1000},
    ]
    before = estimate_tokens(msgs)
    ctx._snip_tool_outputs(msgs)
    after = estimate_tokens(msgs)
    assert after < before


def test_context_compress():
    ctx = ContextManager(max_tokens=2000)
    msgs = []
    for i in range(20):
        msgs.append({"role": "user", "content": f"msg {i} " + "a" * 200})
        msgs.append({"role": "tool", "tool_call_id": f"t{i}", "content": "b" * 2000})
    before = estimate_tokens(msgs)
    ctx.maybe_compress(msgs, None)
    after = estimate_tokens(msgs)
    assert after < before
    assert len(msgs) < 40  # should be compressed


class SummaryTool(Tool):
    name = "summary_tool"
    description = "summary test tool"
    parameters = {"type": "object", "properties": {}, "required": []}

    def execute(self):
        return "unused"

    def summary(self, input_args: dict, output: str) -> str:
        return f"summary_tool summarized {input_args.get('target')}: {len(output)} chars"


def test_context_records_compression_report():
    ctx = ContextManager(max_tokens=1000)
    msgs = [{"role": "tool", "tool_call_id": "t1", "content": "x\n" * 1000}]

    assert ctx.maybe_compress(msgs, None) is True
    assert ctx.reports
    report = ctx.reports[-1]
    assert report.layer == "tool_snip"
    assert report.before_tokens > report.after_tokens
    assert report.summary_source == "tool_policy"


def test_context_uses_tool_summary_policy():
    ctx = ContextManager(max_tokens=1000, tools=[SummaryTool()])
    msgs = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "summary_tool",
                        "arguments": "{\"target\": \"tests\"}",
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "x" * 3000},
    ]

    ctx.maybe_compress(msgs, None)

    assert msgs[1]["content"].startswith("summary_tool summarized tests")


def test_context_keeps_tool_call_pair_in_recent_tail():
    ctx = ContextManager(max_tokens=2000)
    msgs = []
    for i in range(8):
        msgs.append({"role": "user", "content": f"constraint {i} " + "a" * 300})
    msgs.extend([
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_tail",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_tail", "content": "result"},
    ])

    ctx.maybe_compress(msgs, None)

    assistant_index = next(i for i, m in enumerate(msgs) if m.get("tool_calls"))
    assert msgs[assistant_index + 1]["tool_call_id"] == "call_tail"


# --- Session ---

def test_session_save_load():
    msgs = [{"role": "user", "content": "test message"}]
    sid = save_session(msgs, "test-model", "pytest_test_session")
    loaded = load_session("pytest_test_session")
    assert loaded is not None
    assert loaded[0] == msgs
    assert loaded[1] == "test-model"
    # cleanup
    pathlib.Path.home().joinpath(".codesage/sessions/pytest_test_session.json").unlink()


def test_session_name_is_sanitized():
    msgs = [{"role": "user", "content": "test message"}]
    sid = save_session(msgs, "test-model", "../Research Notes!")

    assert sid == "Research-Notes"
    path = pathlib.Path.home().joinpath(".codesage/sessions/Research-Notes.json")
    assert path.exists()
    assert load_session("../Research Notes!") is not None
    path.unlink()


def test_session_not_found():
    assert load_session("nonexistent_session_id") is None


def test_list_sessions():
    sessions = list_sessions()
    assert isinstance(sessions, list)


# --- Cost estimation ---

def test_cost_estimation_known_model():
    from codesage.llm import LLM
    llm = LLM.__new__(LLM)
    llm.model = "gpt-5.4"
    llm.total_prompt_tokens = 1_000_000
    llm.total_completion_tokens = 500_000
    cost = llm.estimated_cost
    assert cost is not None
    assert cost == 2.5 + 7.5  # $2.5/M in + $15/M out * 0.5M

def test_cost_estimation_unknown_model():
    from codesage.llm import LLM
    llm = LLM.__new__(LLM)
    llm.model = "some-custom-model"
    llm.total_prompt_tokens = 1000
    llm.total_completion_tokens = 500
    assert llm.estimated_cost is None


# --- Changed files tracking ---

def test_edit_tracks_changed_files(tmp_path):
    from codesage.tools.edit import _changed_files
    _changed_files.clear()
    edit = get_tool("edit_file")
    path = tmp_path / "sample.py"
    path.write_text("aaa\nbbb\n")
    edit.execute(file_path=str(path), old_string="aaa", new_string="zzz")
    assert any(str(path) in p for p in _changed_files)
    _changed_files.clear()


def test_write_tracks_changed_files(tmp_path):
    from codesage.tools.edit import _changed_files
    _changed_files.clear()
    write = get_tool("write_file")
    path = tmp_path / "tracked.txt"
    write.execute(file_path=str(path), content="tracked\n")
    assert any("tracked" not in p and path.name in p for p in _changed_files) or len(_changed_files) > 0
    _changed_files.clear()
