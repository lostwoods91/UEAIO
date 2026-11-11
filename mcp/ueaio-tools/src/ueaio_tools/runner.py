"""Runs engine processes, streaming all output to a log file instead of agent context."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class RunResult:
    exit_code: int | None
    timed_out: bool
    duration_s: float
    log_path: Path


def timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H%M%S")


def new_run_dir(base: Path, kind: str) -> Path:
    stamp = timestamp()
    path = base / kind / stamp
    suffix = 1
    while path.exists():
        suffix += 1
        path = base / kind / f"{stamp}-{suffix}"
    path.mkdir(parents=True)
    return path


def run(cmd: list[str], log_path: Path, *, cwd: Path, timeout_s: int) -> RunResult:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        log.write("> " + subprocess.list2cmdline(cmd) + "\n\n")
        log.flush()
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            code: int | None = proc.wait(timeout=timeout_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            code, timed_out = None, True
    return RunResult(code, timed_out, time.monotonic() - start, log_path)


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
    except OSError:
        proc.kill()
    proc.wait()


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def tail(text: str, lines: int = 40) -> list[str]:
    return [line for line in text.splitlines() if line.strip()][-lines:]
