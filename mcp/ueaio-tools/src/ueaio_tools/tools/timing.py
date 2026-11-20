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
from . import costs as _costs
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
        # Starts name their task in "task"; older entries only had "tasks" (the first one is the task).
        primary = e.get("task") or (e.get("tasks") or [None])[0]
        if e.get("event") == "start" and primary == task_id:
            open_starts.append(e)
        elif e.get("event") == "end" and e.get("task") == task_id:
            match = next((s for s in reversed(open_starts) if s.get("agent") == e.get("agent")), None)
            if match is None:
                continue
            # Starts before the matched one for the same agent never ended: denied or cut-off dispatches.
            open_starts = [s for s in open_starts if s["t"] > match["t"] or s.get("agent") != e.get("agent")]
            runs.append({"agent": e.get("agent"), "start": match.get("at"), "end": e.get("at"),
                         "seconds": round(e["t"] - match["t"]), "status": e.get("status"),
                         "_t0": match["t"], "_t1": e["t"], "_agent_transcript": e.get("transcript"),
                         "_orchestrator_transcript": match.get("transcript")})
    if open_starts and now is not None:
        last = open_starts[-1]
        if not runs or last["t"] > runs[-1]["_t1"]:
            runs.append({"agent": last.get("agent"), "start": last.get("at"), "end": None,
                         "seconds": round(now - last["t"]), "status": "running", "_t0": last["t"], "_t1": now,
                         "_orchestrator_transcript": last.get("transcript")})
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
    rows, spans, orchestrator_transcripts, unpriced = [], {}, [], set()
    agents_cost = 0.0
    for tid in ids:
        runs = dispatches(events, tid, now)
        spans[tid] = [(r["_t0"], r["_t1"]) for r in runs]
        total = sum(r["seconds"] for r in runs)
        task_cost = None
        for r in runs:
            usage = _costs.transcript_usage(r.get("_agent_transcript"))
            r["cost_usd"], missing = _costs.cost(usage) if usage else (None, [])
            r["tokens"] = _costs.tokens(usage) if usage else None
            unpriced.update(missing)
            if r["cost_usd"] is not None:
                task_cost = (task_cost or 0.0) + r["cost_usd"]
            t = r.get("_orchestrator_transcript")
            if t and t not in orchestrator_transcripts:
                orchestrator_transcripts.append(t)
        agents_cost += task_cost or 0.0
        wt = worktrees.get(tid)
        rows.append({"task": tid, "dispatches": [{k: v for k, v in r.items() if not k.startswith("_")} for r in runs],
                     "total_seconds": total, "total": _fmt(total) if runs else None,
                     "cost_usd": round(task_cost, 4) if task_cost is not None else None,
                     "worktree": {"created": wt.get("created"), "integrated": wt.get("integrated")} if wt else None})
    orch_usage: dict[str, dict[str, int]] = {}
    for t in orchestrator_transcripts:
        orch_usage = _costs.add(orch_usage, _costs.transcript_usage(t))
    orch_cost, missing = _costs.cost(orch_usage) if orch_usage else (None, [])
    unpriced.update(missing)
    overlaps = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            both = _overlap(spans[a], spans[b])
            if both > 0:
                overlaps.append({"tasks": [a, b], "seconds": round(both), "overlap": _fmt(both)})
    missing = [r["task"] for r in rows if not r["dispatches"]]
    timed = [r for r in rows if r["dispatches"]]
    summary = "; ".join(f"{r['task']} {r['total']}" + (f" ${r['cost_usd']:.2f}" if r["cost_usd"] is not None else "")
                        + f" ({len(r['dispatches'])} dispatch{'es' if len(r['dispatches']) != 1 else ''})"
                        for r in timed) or "No timings recorded"
    if overlaps:
        summary += "; ran side by side: " + ", ".join(f"{'/'.join(o['tasks'])} {o['overlap']}" for o in overlaps)
    if orch_cost is not None:
        summary += f"; orchestrator session(s) ${orch_cost:.2f}, agents above ${agents_cost:.2f}"
    return envelope.make(envelope.OK, summary, tasks=rows, overlaps=overlaps or None,
                         agents_cost_usd=round(agents_cost, 4) if timed else None,
                         orchestrator={"cost_usd": orch_cost, "tokens": _costs.tokens(orch_usage),
                                       "transcripts": len(orchestrator_transcripts),
                                       "note": "Whole orchestrator session(s) that dispatched these tasks, so far; "
                                               "a session that handled several requests counts all of them."}
                         if orch_usage else None,
                         prices_as_of=_costs.prices().get("asOf"), unpriced_models=sorted(unpriced) or None,
                         untimed=missing or None,
                         hint="Untimed tasks were dispatched before timing hooks existed or never reported."
                         if missing else None)


def total_seconds(root: Path, task_id: str) -> int | None:
    """Finished dispatch time of a task, for the watch page; None when nothing was timed."""
    runs = dispatches(read_events(root), task_id)
    return sum(r["seconds"] for r in runs) if runs else None
