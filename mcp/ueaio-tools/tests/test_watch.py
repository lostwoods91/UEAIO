"""skills/watch/scripts/watch_server.py: task table, both transcript formats, state; no engine or server."""

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "skills" / "watch" / "scripts" / "watch_server.py"
spec = importlib.util.spec_from_file_location("watch_server", SCRIPT)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)

P = "mcp__plugin_ueaio_ueaio-tools__"


def project(tmp_path):
    (tmp_path / ".ueaio").mkdir()
    (tmp_path / ".ueaio" / "project.json").write_text("{}", encoding="utf-8")
    (tmp_path / "Tasks").mkdir()
    (tmp_path / "Reports" / "tasks").mkdir(parents=True)
    for tid, status in (("T-001", "done"), ("T-002", "in_progress   # verifying")):
        (tmp_path / "Tasks" / f"{tid}-x.md").write_text(
            f"---\nid: {tid}\ntitle: Task {tid}\nowner: gameplay-cpp\nstatus: {status}\n---\n", encoding="utf-8")
    (tmp_path / "Reports" / "tasks" / "T-001.md").write_text("TASK: T-001\nSTATUS: SUCCESS\n", encoding="utf-8")
    return tmp_path


def assistant(tool_id, name, inp, **extra):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tool_id, "name": name, "input": inp}]}, **extra}


def result(tool_id, text, **extra):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "content": text}]}, **extra}


def write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_tasks_and_slug(tmp_path):
    root = project(tmp_path)
    tasks = watch.read_tasks(root)
    assert [(t["id"], t["status"], t["note"], t["report"]) for t in tasks] == [
        ("T-001", "done", "", "SUCCESS"), ("T-002", "in_progress", "verifying", "")]
    assert watch.project_slug(Path("D:/Dev/UEAIOPilot")).endswith("Dev-UEAIOPilot")


def test_stream_json_transcript(tmp_path):
    root = project(tmp_path)
    runs = tmp_path / "runs"
    runs.mkdir()
    write_jsonl(runs / "r.jsonl", [
        assistant("w1", "Write", {"file_path": str(root / "Tasks" / "T-002-x.md"), "content": "..."}),
        assistant("a1", "Agent", {"subagent_type": "ueaio:gameplay-cpp", "description": "T-002 build"}),
        assistant("b1", P + "build", {}, parent_tool_use_id="a1"),
        result("b1", json.dumps({"status": "failed", "summary": "Build failed: 1 error"}), parent_tool_use_id="a1"),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Fixing the build."}]}},
        {"type": "result", "num_turns": 7, "total_cost_usd": 1.5, "duration_ms": 120000},
    ])
    st = watch.build_state(root, runs)
    assert [t["id"] for t in st["tasks"]] == ["T-002"]
    calls = [e for e in st["events"] if e["kind"] == "call"]
    build = next(e for e in calls if e["tool"] == "build")
    assert build["who"] == "gameplay-cpp" and build["ok"] is False and "1 error" in build["result"]
    assert any(e["kind"] == "say" and "Fixing" in e["text"] for e in st["events"])
    assert st["finished"] == {"turns": 7, "cost": 1.5, "minutes": 2.0}


def test_saved_session_with_subagent_files(tmp_path):
    root = project(tmp_path)
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    write_jsonl(sessions / "s1.jsonl", [
        assistant("w1", "Edit", {"file_path": str(root / "Tasks" / "T-001-x.md")}, timestamp="2026-11-14T10:00:00Z"),
        assistant("a1", "Agent", {"subagent_type": "ueaio:qa-testing", "description": "T-001 QA"}, timestamp="2026-11-14T10:00:01Z"),
        result("a1", "TASK: T-001 STATUS: SUCCESS", timestamp="2026-11-14T10:05:00Z"),
    ])
    agents = sessions / "s1" / "subagents"
    agents.mkdir(parents=True)
    (agents / "agent-x.meta.json").write_text(json.dumps({"agentType": "ueaio:qa-testing"}), encoding="utf-8")
    write_jsonl(agents / "agent-x.jsonl", [
        assistant("t1", P + "run_tests", {"filter": "Game.Health."}, isSidechain=True, timestamp="2026-11-14T10:01:00Z"),
        result("t1", json.dumps({"status": "ok", "summary": "9/9 tests passed"}), isSidechain=True, timestamp="2026-11-14T10:02:00Z"),
    ])
    st = watch.build_state(root, sessions)
    order = [(e["who"], e["tool"]) for e in st["events"]]
    assert order == [("orchestrator", "Edit"), ("orchestrator", "Agent"), ("qa-testing", "run_tests")]
    assert st["events"][2]["ok"] is True and st["finished"] is None
    assert [t["id"] for t in st["tasks"]] == ["T-001"]


def test_config_dir_and_user_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    project = Path("D:/Dev/UEAIOPilot")
    got = watch.default_transcripts(project, "~/.claude-test")
    assert got == tmp_path / ".claude-test" / "projects" / watch.project_slug(project)
    assert watch.default_transcripts(project) == tmp_path / ".claude" / "projects" / watch.project_slug(project)
    monkeypatch.chdir(tmp_path)
    assert watch.user_path("../x") == (tmp_path.parent / "x").resolve()
