"""Manual memory-dream CLI.

Default is a dry-run: read facts and session transcripts, ask the model for a
verdict, print the proposed verify/correct/deprecate actions, and write nothing.
Pass `--apply` to persist the actions and an audit log under `memory/dreams/`.

Usage:
    python -m my_coding_agent.memory_dream_cli --workspace . --max-facts 10
    python -m my_coding_agent.memory_dream_cli --workspace . --apply
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

from my_agent_core.memory import MemoryStore
from my_agent_core.memory_dream import MemoryDreamer
from my_agent_core.session.store import SessionStore
from my_agent_llm.auth.manager import AuthManager
from my_coding_agent.model_catalog import resolve_initial_llm
from my_coding_agent.paths import AgentPaths
from my_coding_agent.settings import load_settings


def _resolve_dir(value: str | None, workspace: Path, default: Path) -> Path:
    if not value:
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else workspace / path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m my_coding_agent.memory_dream_cli",
        description=(
            "Audit active long-term memory facts against session transcripts. "
            "Dry-run by default; use --apply to write corrections and an audit log."
        ),
    )
    parser.add_argument("--workspace", default=".", help="Workspace root (default: current directory).")
    parser.add_argument("--memory-dir", default=None, help="Memory directory; defaults to workspace/.my-agent-harness/memory or AgentPaths().memory_dir.")
    parser.add_argument("--sessions-dir", default=None, help="Session directory; defaults to AgentPaths().project_session_dir(workspace).")
    parser.add_argument("--model", default=None, help="Optional model id, e.g. deepseek/deepseek-chat.")
    parser.add_argument("--subject", default=None, help="Only audit facts with this subject.")
    parser.add_argument("--key", default=None, help="Only audit facts with this key.")
    parser.add_argument("--max-facts", type=int, default=20, help="Maximum facts to audit (default: 20).")
    parser.add_argument("--max-sessions", type=int, default=20, help="Maximum recent sessions to read (default: 20).")
    parser.add_argument("--max-evidence-chars", type=int, default=6000, help="Evidence character budget per fact (default: 6000).")
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-fact model timeout in seconds (default: 30).")
    parser.add_argument("--include-verified", action="store_true", help="Also audit facts that were already verified.")
    parser.add_argument("--apply", action="store_true", help="Persist actions and write memory/dreams/<timestamp>.json.")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON instead of text.")
    return parser


def _write_audit_log(
    memory_dir: Path,
    workspace: Path,
    sessions_dir: Path,
    report: dict,
) -> Path:
    log_dir = memory_dir / "dreams"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = log_dir / f"{stamp}.json"
    payload = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "workspace": str(workspace),
        "memory_dir": str(memory_dir),
        "sessions_dir": str(sessions_dir),
        "report": report,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


async def _run(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).expanduser().resolve()
    paths = AgentPaths()

    default_memory = workspace / ".my-agent-harness" / "memory"
    if not default_memory.is_dir():
        default_memory = paths.memory_dir
    memory_dir = _resolve_dir(args.memory_dir, workspace, default_memory)
    sessions_dir = _resolve_dir(args.sessions_dir, workspace, paths.project_session_dir(workspace))

    memory_dir.mkdir(parents=True, exist_ok=True)
    sessions_dir.mkdir(parents=True, exist_ok=True)

    settings = load_settings(paths, workspace)
    auth_mgr = AuthManager(auth_path=paths.auth_path)
    llm = resolve_initial_llm(workspace, args.model, settings, auth_mgr)
    if llm is None:
        print(
            "No usable model credentials. Use `/login <provider> <key>` in the TUI, "
            "set OPENAI_API_KEY/DEEPSEEK_API_KEY/ANTHROPIC_API_KEY, or pass --model provider/model.",
            file=sys.stderr,
        )
        return 1

    store = MemoryStore(memory_dir)
    store.load_from_disk()
    sessions = SessionStore(root=sessions_dir, workspace=workspace)
    dreamer = MemoryDreamer(
        store,
        llm,
        sessions,
        model=None,
        max_facts=max(0, args.max_facts),
        max_sessions=max(0, args.max_sessions),
        max_evidence_chars=max(0, args.max_evidence_chars),
        timeout=args.timeout,
    )

    print(
        f"Memory dream: {'APPLY' if args.apply else 'dry-run'} | workspace={workspace} | "
        f"memory={memory_dir} | sessions={sessions_dir}",
        file=sys.stderr,
    )
    report = await dreamer.run(
        dry_run=not args.apply,
        subject=args.subject,
        key=args.key,
        include_verified=args.include_verified,
        max_facts=max(0, args.max_facts),
    )

    if args.apply:
        log_path = _write_audit_log(memory_dir, workspace, sessions_dir, report.to_dict())
        print(f"Audit log: {log_path}", file=sys.stderr)

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.render_text())

    return 1 if report.errors else 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Memory dream failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
