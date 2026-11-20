"""backfill_task_times: old agent transcripts become timing-log entries; re-runs add nothing."""

import json

import pytest

from ueaio_tools.profile import load
from ueaio_tools.tools import timing
from ueaio_tools.tools.backfill import backfill_task_times, project_slug


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def make(tmp_path):
    root = tmp_path / "Game"
    (root / ".ueaio").mkdir(parents=True)
    (root / "Game.uproject").write_text("{}", encoding="utf-8")
    (root / ".ueaio" / "project.json").write_text(json.dumps(
        {"schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"}}), encoding="utf-8")
    (root / "Reports" / "tasks").mkdir(parents=True)
    (root / "Reports" / "tasks" / "T-010.md").write_text("TASK: T-010\nSTATUS: SUCCESS\n", encoding="utf-8")
    profile = load(root)

    tdir = tmp_path / "transcripts"
    write(tdir / "s1.jsonl", [{"type": "assistant", "message": {
        "id": "o1", "model": "claude-opus-5-5", "usage": {"output_tokens": 1000}, "content": [
        {"type": "tool_use", "id": "tu1", "name": "Agent",
         "input": {"subagent_type": "ueaio:gameplay-cpp", "description": "T-010 health", "prompt": "Task T-010"}},
        {"type": "tool_use", "id": "tu2", "name": "Agent",
         "input": {"subagent_type": "ueaio:architect-reviewer", "prompt": "Review T-010"}},
        {"type": "tool_use", "id": "tu3", "name": "Agent",
         "input": {"subagent_type": "ueaio:qa-testing", "prompt": "check things"}}]}}])
    sub = tdir / "s1" / "subagents"
    write(sub / "agent-a.jsonl", [
        {"type": "user", "timestamp": "2026-11-12T10:00:00Z"},
        {"type": "assistant", "timestamp": "2026-11-12T10:15:00Z",
         "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": {"output_tokens": 100_000}}}])
    write(sub / "agent-b.jsonl", [{"type": "user", "timestamp": "2026-11-12T10:20:00Z"}])
    write(sub / "agent-c.jsonl", [{"type": "user", "timestamp": "2026-11-12T10:30:00Z"}])
    for name, tu, kind in (("a", "tu1", "ueaio:gameplay-cpp"), ("b", "tu2", "ueaio:architect-reviewer"),
                           ("c", "tu3", "ueaio:qa-testing")):
        (sub / f"agent-{name}.meta.json").write_text(json.dumps({"agentType": kind, "toolUseId": tu}), encoding="utf-8")
    return profile, tdir


def test_backfill_adds_task_runs_once(tmp_path):
    profile, tdir = make(tmp_path)
    dry = backfill_task_times(profile, str(tdir), dry_run=True)
    assert dry["runs"] == 1 and not (profile.root / ".ueaio" / "cache" / "task-times.jsonl").exists()

    r = backfill_task_times(profile, str(tdir))
    assert r["status"] == "ok" and r["runs"] == 1 and r["cost_usd"] == pytest.approx(1.0)
    assert r["skipped"]["not_timed_agent"] == 1 and r["skipped"]["no_task_id"] == 1

    t = timing.task_times(profile, ["T-010"])
    d = t["tasks"][0]["dispatches"][0]
    assert d["seconds"] == 900 and d["status"] == "SUCCESS" and d["cost_usd"] == pytest.approx(1.0)
    assert t["orchestrator"] is not None                       # main transcript recorded on the start

    again = backfill_task_times(profile, str(tdir))
    assert again["runs"] == 0 and again["skipped"]["already_logged"] == 1


def test_missing_folder_and_slug(tmp_path):
    profile, _ = make(tmp_path)
    assert backfill_task_times(profile, str(tmp_path / "nope"))["status"] == "failed"
    assert "-" in project_slug(profile.root) and ":" not in project_slug(profile.root)
