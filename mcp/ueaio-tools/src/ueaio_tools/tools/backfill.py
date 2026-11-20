"""backfill_task_times: add timing-log entries for agent runs from before the timing hooks existed.

Claude Code keeps each session's transcript at <config>/projects/<project slug>/<session>.jsonl and each
subagent's at <session>/subagents/agent-<id>.jsonl, with agent-<id>.meta.json naming the Agent tool call
(`toolUseId`) that started it. That call's description and prompt name the task ids, the transcript's
first and last timestamps give the run's start and end, and the report's STATUS is read from the project.
Entries are marked "backfilled"; agent transcripts already in the log are skipped, so it is safe to re-run.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import envelope
from ..profile import Profile
from . import costs
from .timing import TIMES, read_events

TASK_ID = re.compile(r"\bT-\d{3,}\b")
IDLE_GAP_S = 30 * 60
TIMED_AGENTS = {"gameplay-cpp", "editor-automation", "build-integration", "qa-testing", "world-builder",
                "asset-integration", "ui-ux", "vfx-lighting"}


def project_slug(root: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))


def default_transcripts(root: Path) -> Path:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    return config / "projects" / project_slug(root)


def _lines(path: Path) -> list[dict[str, Any]]:
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def _epoch(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _agent_calls(main: Path) -> dict[str, dict[str, Any]]:
    calls = {}
    for e in _lines(main):
        if e.get("type") != "assistant":
            continue
        for c in (e.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") in ("Agent", "Task"):
                calls[c.get("id")] = c.get("input") or {}
    return calls


def _status(profile: Profile, task_id: str) -> str | None:
    report = profile.reports_dir / "tasks" / f"{task_id}.md"
    if not report.is_file():
        return None
    m = re.search(r"^\s*STATUS:\s*(\S+)", report.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
    return m.group(1) if m else None


def backfill_task_times(profile: Profile, transcripts_dir: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    folder = Path(transcripts_dir).expanduser() if transcripts_dir else default_transcripts(profile.root)
    if not folder.is_dir():
        return envelope.make(envelope.FAILED, f"No Claude Code transcripts for this project at {folder.as_posix()}. "
                             "Pass transcripts_dir (<config dir>/projects/<project slug>).")
    known = {str(Path(e["transcript"])) for e in read_events(profile.root)
             if e.get("event") == "end" and e.get("transcript")}
    new_events: list[dict[str, Any]] = []
    skipped = {"already_logged": 0, "no_task_id": 0, "not_timed_agent": 0, "no_timestamps": 0}
    per_task: dict[str, float] = {}
    for main in sorted(folder.glob("*.jsonl")):
        sub = folder / main.stem / "subagents"
        if not sub.is_dir():
            continue
        calls = None
        for f in sorted(sub.glob("agent-*.jsonl")):
            if str(f) in known:
                skipped["already_logged"] += 1
                continue
            meta_file = f.with_name(f.stem + ".meta.json")
            meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}
            agent = str(meta.get("agentType") or "")
            agent = agent.split(":", 1)[1] if agent.startswith("ueaio:") else agent
            if agent not in TIMED_AGENTS:
                skipped["not_timed_agent"] += 1
                continue
            if calls is None:
                calls = _agent_calls(main)
            call = calls.get(meta.get("toolUseId"), {})
            described = TASK_ID.findall(str(call.get("description") or ""))
            ids = list(dict.fromkeys(described + TASK_ID.findall(str(call.get("prompt") or ""))))
            if not ids:
                skipped["no_task_id"] += 1
                continue
            stamps = [t for t in (_epoch(e.get("timestamp")) for e in _lines(f)) if t is not None]
            if not stamps:
                skipped["no_timestamps"] += 1
                continue
            stamps.sort()
            # Active time: an agent resumed hours later (SendMessage) keeps one transcript; gaps over
            # IDLE_GAP_S are left out so the run's length is the time it actually worked.
            active = sum(min(b - a, IDLE_GAP_S) for a, b in zip(stamps, stamps[1:]) if b - a <= IDLE_GAP_S)
            t0, t1 = stamps[0], stamps[0] + active
            task = ids[0]
            fmt = lambda t: datetime.fromtimestamp(t).strftime("%Y-%m-%dT%H:%M:%S")
            new_events.append({"event": "start", "task": task, "tasks": ids, "agent": agent, "t": round(t0, 1), "at": fmt(t0),
                               "transcript": main.as_posix(), "backfilled": True})
            new_events.append({"event": "end", "task": task, "agent": agent, "status": _status(profile, task),
                               "t": round(t1, 1), "at": fmt(t1), "transcript": f.as_posix(), "backfilled": True})
            usd, _ = costs.cost(costs.transcript_usage(f))
            per_task[task] = round(per_task.get(task, 0.0) + (usd or 0.0), 4)

    runs = len(new_events) // 2
    total = round(sum(per_task.values()), 2)
    if not dry_run and new_events:
        path = profile.root / TIMES
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for e in new_events:
                fh.write(json.dumps(e) + "\n")
    top = sorted(per_task.items(), key=lambda kv: -kv[1])[:10]
    return envelope.make(envelope.OK, f"{'Would add' if dry_run else 'Added'} {runs} agent runs for {len(per_task)} "
                         f"tasks (estimated ${total:.2f}) from {folder.as_posix()}",
                         runs=runs, tasks=len(per_task), cost_usd=total, skipped=skipped,
                         top_tasks=[{"task": t, "cost_usd": c} for t, c in top], dry_run=dry_run or None,
                         hint="task_times(task_ids) now reports these tasks' time and cost.")
