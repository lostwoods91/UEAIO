"""task_times: how long each task's agents ran, from the hooks' timing log (the orchestrator has no clock).

hooks/ueaio_hook.py appends to <root>/.ueaio/cache/task-times.jsonl:
  {"event": "start", "tasks": ["T-091", ...], "agent": "gameplay-cpp", "t": <epoch s>, "at": "<local iso>"}
  {"event": "end", "task": "T-091", "agent": "gameplay-cpp", "status": "SUCCESS", "t": ..., "at": ...}
A start is written when the orchestrator dispatches (for every task id in the prompt), an end when the agent
stops with its report. Each end is paired with the latest unpaired start for the same task and agent before it.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .. import envelope
from ..profile import Profile
from . import worktree as _worktree

TIMES = Path(".ueaio") / "cache" / "task-times.jsonl"


def read_events(root: Path) -> list[dict[str, Any]]:
    path = root / TIMES
    if not path.is_file():
        return []
    events = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("t"), (int, float)):
            events.append(e)
    return sorted(events, key=lambda e: e["t"])


def dispatches(events: list[dict[str, Any]], task_id: str, now: float | None = None) -> list[dict[str, Any]]:
    """Runs of one task: start, end (None while running), seconds, agent, status."""
    open_starts: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    for e in events:
        if e.get("event") == "start" and task_id in (e.get("tasks") or []):
            open_starts.append(e)
        elif e.get("event") == "end" and e.get("task") == task_id:
            match = next((s for s in reversed(open_starts) if s.get("agent") == e.get("agent")), None)
            if match is None:
                continue
            # Starts before the matched one for the same agent never ended: denied or cut-off dispatches.
            open_starts = [s for s in open_starts if s["t"] > match["t"] or s.get("agent") != e.get("agent")]
            runs.append({"agent": e.get("agent"), "start": match.get("at"), "end": e.get("at"),
                         "seconds": round(e["t"] - match["t"]), "status": e.get("status"),
                         "_t0": match["t"], "_t1": e["t"]})
    if open_starts and now is not None:
        last = open_starts[-1]
        if not runs or last["t"] > runs[-1]["_t1"]:
            runs.append({"agent": last.get("agent"), "start": last.get("at"), "end": None,
                         "seconds": round(now - last["t"]), "status": "running", "_t0": last["t"], "_t1": now})
    return runs


def _overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    return sum(max(0.0, min(a1, b1) - max(a0, b0)) for a0, a1 in a for b0, b1 in b)


def _fmt(seconds: float) -> str:
    seconds = int(round(seconds))
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else f"{seconds} s"


def task_times(profile: Profile, task_ids: list[str]) -> dict[str, Any]:
    ids = list(dict.fromkeys(t for t in (task_ids or []) if t))
    if not ids:
        return envelope.make(envelope.FAILED, "Pass the task ids, e.g. [\"T-091\", \"T-092\"].")
    events = read_events(profile.root)
    now = time.time()
    worktrees = _worktree.read_registry(profile)
    rows, spans = [], {}
    for tid in ids:
        runs = dispatches(events, tid, now)
        spans[tid] = [(r["_t0"], r["_t1"]) for r in runs]
        total = sum(r["seconds"] for r in runs)
        wt = worktrees.get(tid)
        rows.append({"task": tid, "dispatches": [{k: v for k, v in r.items() if not k.startswith("_")} for r in runs],
                     "total_seconds": total, "total": _fmt(total) if runs else None,
                     "worktree": {"created": wt.get("created"), "integrated": wt.get("integrated")} if wt else None})
    overlaps = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            both = _overlap(spans[a], spans[b])
            if both > 0:
                overlaps.append({"tasks": [a, b], "seconds": round(both), "overlap": _fmt(both)})
    missing = [r["task"] for r in rows if not r["dispatches"]]
    timed = [r for r in rows if r["dispatches"]]
    summary = "; ".join(f"{r['task']} {r['total']} ({len(r['dispatches'])} dispatch"
                        f"{'es' if len(r['dispatches']) != 1 else ''})" for r in timed) or "No timings recorded"
    if overlaps:
        summary += "; ran side by side: " + ", ".join(f"{'/'.join(o['tasks'])} {o['overlap']}" for o in overlaps)
    return envelope.make(envelope.OK, summary, tasks=rows, overlaps=overlaps or None,
                         untimed=missing or None,
                         hint="Untimed tasks were dispatched before timing hooks existed or never reported."
                         if missing else None)


def total_seconds(root: Path, task_id: str) -> int | None:
    """Finished dispatch time of a task, for the watch page; None when nothing was timed."""
    runs = dispatches(read_events(root), task_id)
    return sum(r["seconds"] for r in runs) if runs else None
