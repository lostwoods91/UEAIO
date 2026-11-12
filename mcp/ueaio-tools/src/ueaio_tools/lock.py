"""Editor lock (docs/05): one task at a time may change content.

The lock is a JSON file, .ueaio/editor.lock: {task_id, agent, since, last_used} (epoch seconds).
A task that holds it can call content tools again; any other task gets status "locked". The lock is
released by release(), by the require-report hook when the holding task's agent stops, by
editor_restart(), or treated as stale after editor.idleShutdownMinutes without use.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from .profile import Profile

LOCK_REL = Path(".ueaio") / "editor.lock"
_mutex = threading.Lock()


def path(profile: Profile) -> Path:
    return profile.root / LOCK_REL


def read(profile: Profile) -> dict[str, Any] | None:
    try:
        data = json.loads(path(profile).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("task_id") else None


def stale_after_s(profile: Profile) -> float:
    return float(profile.data["editor"]["idleShutdownMinutes"]) * 60


def is_stale(profile: Profile, lock: dict[str, Any], now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return now - float(lock.get("last_used") or lock.get("since") or 0) > stale_after_s(profile)


def describe(lock: dict[str, Any], now: float | None = None) -> str:
    now = time.time() if now is None else now
    minutes = max(0, int((now - float(lock.get("since") or now)) // 60))
    who = lock.get("agent") or "unknown agent"
    return f"{lock['task_id']} ({who}, {minutes} min)"


def _write(profile: Profile, data: dict[str, Any]) -> None:
    p = path(profile)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, p)


def holder_other_than(profile: Profile, task_id: str | None) -> dict[str, Any] | None:
    """The live lock held by a different task, or None."""
    lock = read(profile)
    if lock is None or is_stale(profile, lock) or (task_id and lock["task_id"] == task_id):
        return None
    return lock


def acquire(profile: Profile, task_id: str, agent: str | None = None) -> dict[str, Any] | None:
    """Take or refresh the lock for task_id. Returns the other holder's lock if it's taken, else None."""
    with _mutex:
        lock = read(profile)
        now = time.time()
        if lock and not is_stale(profile, lock, now) and lock["task_id"] != task_id:
            return lock
        same = lock is not None and lock["task_id"] == task_id and not is_stale(profile, lock, now)
        _write(profile, {
            "task_id": task_id,
            "agent": agent or (lock.get("agent") if same and lock else None),
            "since": lock["since"] if same and lock else now,
            "last_used": now,
        })
        return None


def release(profile: Profile, task_id: str | None = None) -> bool:
    """Release the lock (only if task_id holds it, when given). Returns True if a lock was removed."""
    with _mutex:
        lock = read(profile)
        if lock is None:
            path(profile).unlink(missing_ok=True)
            return False
        if task_id and lock["task_id"] != task_id:
            return False
        path(profile).unlink(missing_ok=True)
        return True
