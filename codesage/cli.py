"""Interactive REPL - the user-facing terminal interface."""

import sys
import os
import argparse
import time

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from prompt_toolkit import prompt as pt_prompt
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings

from .agent import Agent
from .llm import LLM, LiteLLM
from .config import Config
from .session import save_session, load_session, list_sessions
from . import __version__

console = Console()


def _parse_args():
    if len(sys.argv) > 1 and sys.argv[1] == "bench-runtime":
        p = argparse.ArgumentParser(
            prog="codesage bench-runtime",
            description="Benchmark blocking vs streaming tool execution.",
        )
        p.add_argument("--iterations", type=int, default=5)
        args = p.parse_args(sys.argv[2:])
        args.bench_runtime = True
        return args

    p = argparse.ArgumentParser(
        prog="codesage",
        description="A Claude Code-inspired terminal coding agent for local repository understanding, tool-based code editing, and test-driven repair.",
    )
    p.add_argument("-m", "--model", help="Model name (default: $CODESAGE_MODEL or gpt-4o)")
    p.add_argument("--base-url", help="API base URL (default: $OPENAI_BASE_URL)")
    p.add_argument("--api-key", help="API key (default: $OPENAI_API_KEY)")
    p.add_argument("-p", "--prompt", help="One-shot prompt (non-interactive mode)")
    p.add_argument("-r", "--resume", metavar="ID", help="Resume a saved session")
    p.add_argument("--stream-tools", action="store_true", default=True, help="Execute tools as soon as streamed arguments are ready")
    p.add_argument("--no-stream-tools", action="store_false", dest="stream_tools", help="Wait for full model responses before executing tools")
    p.add_argument("--max-parallel-tools", type=int, default=8, help="Maximum parallel tool executions")
    p.add_argument("--trace-runtime", action="store_true", help="Show runtime trace after each response")
    p.add_argument("-v", "--version", action="version", version=f"%(prog)s {__version__}")
    args = p.parse_args()
    args.bench_runtime = False
    return args


def main():
    args = _parse_args()
    if args.bench_runtime:
        _bench_runtime(iterations=args.iterations)
        return

    config = Config.from_env()
    if not args.model:
        config.model = os.getenv("CODESAGE_MODEL") or "gpt-4o"

    # CLI args override env vars
    if args.model:
        config.model = args.model
    if args.base_url:
        config.base_url = args.base_url
    if args.api_key:
        config.api_key = args.api_key

    if not config.api_key:
        console.print("[red bold]No API key found.[/]")
        console.print(
            "Set one of: OPENAI_API_KEY, DEEPSEEK_API_KEY, or CODESAGE_API_KEY\n"
            "\nExamples:\n"
            "  # OpenAI\n"
            "  export OPENAI_API_KEY=sk-...\n"
            "\n"
            "  # DeepSeek\n"
            "  export OPENAI_API_KEY=sk-... OPENAI_BASE_URL=https://api.deepseek.com\n"
            "\n"
            "  # Ollama (local)\n"
            "  export OPENAI_API_KEY=ollama OPENAI_BASE_URL=http://localhost:11434/v1 CODESAGE_MODEL=qwen2.5-coder\n"
        )
        sys.exit(1)

    llm_cls = LiteLLM if config.provider == "litellm" else LLM
    llm = llm_cls(
        model=config.model,
        api_key=config.api_key,
        base_url=config.base_url,
        temperature=config.temperature,
        max_tokens=config.max_tokens,
    )
    agent = Agent(
        llm=llm,
        max_context_tokens=config.max_context_tokens,
        stream_tools=args.stream_tools,
        max_parallel_tools=args.max_parallel_tools,
    )

    # resume saved session
    if args.resume:
        loaded = load_session(args.resume)
        if loaded:
            agent.messages, loaded_model = loaded
            # restore the model from the saved session unless overridden by CLI
            if not args.model:
                agent.llm.model = loaded_model
                config.model = loaded_model
            console.print(f"[green]Resumed session: {args.resume} (model: {agent.llm.model})[/green]")
        else:
            console.print(f"[red]Session '{args.resume}' not found.[/red]")
            sys.exit(1)

    # one-shot mode
    if args.prompt:
        _run_once(agent, args.prompt, trace_runtime=args.trace_runtime)
        return

    # interactive REPL
    _repl(agent, config, trace_runtime=args.trace_runtime)


def _run_once(agent: Agent, prompt: str, trace_runtime: bool = False):
    """Non-interactive: run one prompt and exit."""
    def on_token(tok):
        print(tok, end="", flush=True)

    def on_tool(name, kwargs):
        console.print(f"\n[dim]> {name}({_brief(kwargs)})[/dim]")

    def on_tool_event(state, name, kwargs):
        console.print(f"[dim]  {state}: {name}[/dim]")

    agent.chat(prompt, on_token=on_token, on_tool=on_tool, on_tool_event=on_tool_event)
    print()
    if trace_runtime:
        _show_trace(agent)


def _repl(agent: Agent, config: Config, trace_runtime: bool = False):
    """Interactive read-eval-print loop."""
    console.print(Panel(
        f"[bold]CodeSage[/bold] v{__version__}\n"
        f"Model: [cyan]{config.model}[/cyan]"
        + (f"  Base: [dim]{config.base_url}[/dim]" if config.base_url else "")
        + f"\nRuntime: [cyan]{'streaming' if agent.stream_tools else 'blocking'}[/cyan]"
        + f"  Max parallel tools: [cyan]{agent.max_parallel_tools}[/cyan]"
        + "\nType [bold]/help[/bold] for commands, [bold]Ctrl+C[/bold] to cancel, [bold]quit[/bold] to exit.",
        border_style="blue",
    ))

    hist_path = os.path.expanduser("~/.codesage_history")
    history = FileHistory(hist_path)

    # Enter submits, Escape+Enter inserts a newline (for pasting code blocks etc.)
    kb = KeyBindings()

    @kb.add("enter")
    def _submit(event):
        event.current_buffer.validate_and_handle()

    @kb.add("escape", "enter")
    def _newline(event):
        event.current_buffer.insert_text("\n")

    while True:
        try:
            user_input = pt_prompt(
                "You > ",
                history=history,
                multiline=True,
                key_bindings=kb,
                prompt_continuation="...  ",
            ).strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\nBye!")
            break

        if not user_input:
            continue

        # built-in commands
        if user_input.lower() in ("quit", "exit", "/quit", "/exit"):
            break
        if user_input == "/help":
            _show_help()
            continue
        if user_input == "/reset":
            agent.reset()
            console.print("[yellow]Conversation reset.[/yellow]")
            continue
        if user_input == "/tokens":
            p = agent.llm.total_prompt_tokens
            c = agent.llm.total_completion_tokens
            line = f"Tokens: [cyan]{p}[/cyan] prompt + [cyan]{c}[/cyan] completion = [bold]{p+c}[/bold] total"
            cost = agent.llm.estimated_cost
            if cost is not None:
                line += f"  (~${cost:.4f})"
            console.print(line)
            continue
        if user_input == "/runtime":
            mode = "streaming" if agent.stream_tools else "blocking"
            console.print(
                f"Runtime: [cyan]{mode}[/cyan]  "
                f"max parallel tools: [cyan]{agent.max_parallel_tools}[/cyan]"
            )
            continue
        if user_input == "/trace":
            _show_trace(agent)
            continue
        if user_input == "/model" or user_input.startswith("/model "):
            new_model = user_input[7:].strip() if user_input.startswith("/model ") else ""
            if new_model:
                agent.llm.model = new_model
                config.model = new_model
                console.print(f"Switched to [cyan]{new_model}[/cyan]")
            else:
                console.print(f"Current model: [cyan]{config.model}[/cyan]")
            continue
        if user_input == "/compact":
            from .context import estimate_tokens
            before = estimate_tokens(agent.messages)
            compressed = agent.context.maybe_compress(agent.messages, agent.llm)
            after = estimate_tokens(agent.messages)
            if compressed:
                console.print(f"[green]Compressed: {before} → {after} tokens ({len(agent.messages)} messages)[/green]")
            else:
                console.print(f"[dim]Nothing to compress ({before} tokens, {len(agent.messages)} messages)[/dim]")
            continue
        if user_input == "/save":
            sid = save_session(agent.messages, config.model)
            console.print(f"[green]Session saved: {sid}[/green]")
            console.print(f"Resume with: codesage -r {sid}")
            continue
        if user_input == "/diff":
            from .tools.edit import _changed_files
            if not _changed_files:
                console.print("[dim]No files modified this session.[/dim]")
            else:
                console.print(f"[bold]Files modified this session ({len(_changed_files)}):[/bold]")
                for f in sorted(_changed_files):
                    console.print(f"  [cyan]{f}[/cyan]")
            continue
        if user_input == "/sessions":
            sessions = list_sessions()
            if not sessions:
                console.print("[dim]No saved sessions.[/dim]")
            else:
                for s in sessions:
                    console.print(f"  [cyan]{s['id']}[/cyan] ({s['model']}, {s['saved_at']}) {s['preview']}")
            continue

        # call the agent
        streamed: list[str] = []

        def on_token(tok):
            streamed.append(tok)
            print(tok, end="", flush=True)

        def on_tool(name, kwargs):
            console.print(f"\n[dim]> {name}({_brief(kwargs)})[/dim]")

        def on_tool_event(state, name, kwargs):
            console.print(f"[dim]  {state}: {name}[/dim]")

        try:
            response = agent.chat(
                user_input,
                on_token=on_token,
                on_tool=on_tool,
                on_tool_event=on_tool_event,
            )
            if streamed:
                print()  # newline after streamed tokens
            else:
                # response wasn't streamed (came after tool calls)
                console.print(Markdown(response))
            if trace_runtime:
                _show_trace(agent)
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted.[/yellow]")
        except Exception as e:
            console.print(f"\n[red]Error: {e}[/red]")


def _show_help():
    console.print(Panel(
        "[bold]Commands:[/bold]\n"
        "  /help          Show this help\n"
        "  /reset         Clear conversation history\n"
        "  /model         Show current model\n"
        "  /model <name>  Switch model mid-conversation\n"
        "  /tokens        Show token usage\n"
        "  /runtime       Show runtime execution mode\n"
        "  /trace         Show last runtime tool timeline\n"
        "  /compact       Compress conversation context\n"
        "  /diff          Show files modified this session\n"
        "  /save          Save session to disk\n"
        "  /sessions      List saved sessions\n"
        "  quit           Exit CodeSage\n"
        "\n"
        "[bold]Input:[/bold]\n"
        "  Enter          Submit message\n"
        "  Esc+Enter      Insert newline (for pasting code)",
        title="CodeSage Help",
        border_style="dim",
    ))


def _brief(kwargs: dict, maxlen: int = 80) -> str:
    s = ", ".join(f"{k}={repr(v)[:40]}" for k, v in kwargs.items())
    return s[:maxlen] + ("..." if len(s) > maxlen else "")


def _show_trace(agent: Agent):
    traces = getattr(agent, "last_runtime_trace", None) or []
    if not traces:
        console.print("[dim]No runtime trace for the last response.[/dim]")
        return

    first = min(t.ready_at for t in traces)
    console.print("[bold]Runtime trace:[/bold]")
    for t in traces:
        ready_ms = (t.ready_at - first) * 1000
        start_ms = ((t.started_at or t.ready_at) - first) * 1000
        end_ms = ((t.ended_at or t.started_at or t.ready_at) - first) * 1000
        console.print(
            f"  [{t.index}] [cyan]{t.name}[/cyan] "
            f"{t.mode} ready={ready_ms:.0f}ms start={start_ms:.0f}ms end={end_ms:.0f}ms"
        )


def _bench_runtime(iterations: int = 5):
    from .llm import ToolCall
    from .runtime import StreamingToolExecutor
    from .tools.base import Tool

    class SleepReadTool(Tool):
        name = "sleep_read"
        description = "Synthetic read tool"
        parameters = {"type": "object", "properties": {}, "required": []}
        read_only = True
        concurrency_safe = True

        def execute(self):
            time.sleep(0.10)
            return "ok"

    tool = SleepReadTool()
    calls = [
        ToolCall(id="r1", name="sleep_read", arguments={}),
        ToolCall(id="r2", name="sleep_read", arguments={}),
        ToolCall(id="r3", name="sleep_read", arguments={}),
    ]

    def lookup(name):
        return tool if name == tool.name else None

    def execute(tc):
        return tool.execute(**tc.arguments)

    blocking_times = []
    streaming_times = []
    for _ in range(iterations):
        start = time.monotonic()
        time.sleep(0.20)  # model generation completes before tools start
        with StreamingToolExecutor(lookup, execute, max_workers=3) as executor:
            executor.results_in_order(calls)
        blocking_times.append(time.monotonic() - start)

        start = time.monotonic()
        with StreamingToolExecutor(lookup, execute, max_workers=3) as executor:
            for index, call in enumerate(calls):
                executor.submit(index, call)
            time.sleep(0.20)  # model keeps generating while tools run
            executor.results_in_order(calls)
        streaming_times.append(time.monotonic() - start)

    blocking_avg = sum(blocking_times) / len(blocking_times)
    streaming_avg = sum(streaming_times) / len(streaming_times)
    improvement = (blocking_avg - streaming_avg) / blocking_avg * 100

    console.print("[bold]Runtime benchmark[/bold]")
    console.print(f"Iterations: [cyan]{iterations}[/cyan]")
    console.print(f"Blocking average:  [cyan]{blocking_avg * 1000:.1f}ms[/cyan]")
    console.print(f"Streaming average: [cyan]{streaming_avg * 1000:.1f}ms[/cyan]")
    console.print(f"Latency reduction: [green]{improvement:.1f}%[/green]")
