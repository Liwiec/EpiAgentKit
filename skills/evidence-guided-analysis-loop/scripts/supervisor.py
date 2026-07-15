#!/usr/bin/env python3
"""Repeat bounded Codex exec turns until a run stops or requires intervention."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from run_state import (
    NORMAL_STOP_REASONS,
    apply_deadline,
    load_state,
    pause_command,
    summarize_command,
)


def git_repository(project_root: Path) -> bool:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=project_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def worker_prompt(run_dir: Path, project_root: Path) -> str:
    try:
        state_location = (run_dir / "run_state.json").relative_to(project_root).as_posix()
    except ValueError:
        state_location = str(run_dir / "run_state.json")
    return f"""Use $evidence-guided-analysis-loop.

EVIDENCE_LOOP_WORKER_MODE is active. Do not start another supervisor.
Read the project rules, Git status, and the persistent state at:
{state_location}

Execute exactly one bounded, evidence-guided cycle from the recorded next_action:
- clarify a pending requirement if required, otherwise inspect data read-only, search and verify one evidence batch, screen/register methods, or run one already-registered isolated experiment;
- never modify raw data or silently change the research question;
- update run_state.json only through the bundled run_state.py commands;
- preserve failed and negative attempts;
- run relevant code and scan complete logs for error, warning, traceback, failed, and nan;
- before ending, write a checkpoint and run validate plus check-stop.

If a user decision, permission, credential, corrupt input, or unrecoverable environment issue prevents safe progress, mark the run paused or blocked with a concrete reason. A normal completion is only deadline_reached or search_saturated.
"""


def pause_run(run_dir: Path, reason: str) -> None:
    args = argparse.Namespace(
        run_dir=str(run_dir),
        reason=reason,
        blocked=False,
        next_action="检查 supervisor 日志并解除运行环境问题。",
    )
    pause_command(args)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--codex-bin", default="codex")
    parser.add_argument("--sandbox", default="workspace-write", choices=("read-only", "workspace-write"))
    parser.add_argument("--max-turn-seconds", type=int, default=1800)
    parser.add_argument("--max-stagnant-turns", type=int, default=3)
    parser.add_argument("--max-consecutive-failures", type=int, default=2)
    parser.add_argument("--allow-non-git", action="store_true")
    args = parser.parse_args()

    if os.environ.get("EVIDENCE_LOOP_WORKER") == "1":
        raise SystemExit("refusing recursive supervisor launch in worker mode")
    if args.max_turn_seconds < 60:
        parser.error("--max-turn-seconds must be at least 60")
    if args.max_stagnant_turns < 1 or args.max_consecutive_failures < 1:
        parser.error("failure and stagnation limits must be at least 1")

    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    project_root = Path(state["project_root"])
    is_git = git_repository(project_root)
    if not is_git and not args.allow_non_git:
        raise SystemExit("project is not a Git repository; pass --allow-non-git only after explicit approval")

    logs_dir = run_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    stagnant_turns = 0
    consecutive_failures = 0
    turn_number = len(list(logs_dir.glob("turn-*.stdout.log"))) + 1

    while True:
        state = load_state(run_dir)
        if apply_deadline(run_dir, state):
            break
        state = load_state(run_dir)
        if state["status"] in NORMAL_STOP_REASONS:
            break
        if state["status"] in {"paused", "blocked"}:
            break

        before_revision = int(state.get("revision", 0))
        stdout_path = logs_dir / f"turn-{turn_number:04d}.stdout.log"
        stderr_path = logs_dir / f"turn-{turn_number:04d}.stderr.log"
        final_path = logs_dir / f"turn-{turn_number:04d}.final.md"
        command = [
            args.codex_bin,
            "exec",
            "--sandbox",
            args.sandbox,
            "-o",
            str(final_path),
        ]
        if not is_git:
            command.append("--skip-git-repo-check")
        command.append(worker_prompt(run_dir, project_root))
        environment = os.environ.copy()
        environment["EVIDENCE_LOOP_WORKER"] = "1"
        environment["PYTHONUTF8"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"

        try:
            result = subprocess.run(
                command,
                cwd=project_root,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=args.max_turn_seconds,
                check=False,
            )
            stdout_path.write_text(result.stdout, encoding="utf-8")
            stderr_path.write_text(result.stderr, encoding="utf-8")
            if result.returncode == 0:
                consecutive_failures = 0
            else:
                consecutive_failures += 1
        except subprocess.TimeoutExpired as error:
            timeout_stdout = error.stdout or ""
            timeout_stderr = error.stderr or ""
            if isinstance(timeout_stdout, bytes):
                timeout_stdout = timeout_stdout.decode("utf-8", errors="replace")
            if isinstance(timeout_stderr, bytes):
                timeout_stderr = timeout_stderr.decode("utf-8", errors="replace")
            stdout_path.write_text(timeout_stdout, encoding="utf-8")
            stderr_path.write_text(timeout_stderr + "\nTURN TIMEOUT\n", encoding="utf-8")
            consecutive_failures += 1
        except OSError as error:
            stderr_path.write_text(f"SUPERVISOR EXECUTION ERROR: {error}\n", encoding="utf-8")
            pause_run(run_dir, f"无法启动 codex exec：{error}")
            break

        after_state = load_state(run_dir)
        after_revision = int(after_state.get("revision", 0))
        if after_revision <= before_revision:
            stagnant_turns += 1
        else:
            stagnant_turns = 0

        if consecutive_failures >= args.max_consecutive_failures:
            pause_run(run_dir, f"codex exec 连续失败 {consecutive_failures} 轮；查看 {stderr_path.name}")
            break
        if stagnant_turns >= args.max_stagnant_turns:
            pause_run(run_dir, f"状态连续 {stagnant_turns} 轮未更新；查看 supervisor 日志")
            break

        turn_number += 1
        time.sleep(2)

    final_state = load_state(run_dir)
    if final_state["status"] in NORMAL_STOP_REASONS:
        summarize_command(argparse.Namespace(run_dir=str(run_dir)))
        final_state = load_state(run_dir)
    print(
        json.dumps(
            {
                "run_dir": str(run_dir),
                "status": final_state["status"],
                "normal_stop_reason": final_state.get("normal_stop_reason"),
                "logs": str(logs_dir),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
