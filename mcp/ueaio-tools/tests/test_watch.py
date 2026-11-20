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


def test_report_newer_than_task_shows_awaiting(tmp_path):
    import os
    root = project(tmp_path)
    task = root / "Tasks" / "T-002-x.md"
    report = root / "Reports" / "tasks" / "T-002.md"
    report.write_text("TASK: T-002\nSTATUS: PARTIAL\n", encoding="utf-8")
    os.utime(task, (1000, 1000))
    os.utime(report, (2000, 2000))                     # agent finished after the task was dispatched
    t = next(t for t in watch.read_tasks(root) if t["id"] == "T-002")
    assert t["status"] == "awaiting-orchestrator" and t["report"] == "PARTIAL"
    assert t["note"] == "task file still says in_progress; verifying"
    os.utime(task, (3000, 3000))                       # orchestrator updated the task file afterwards
    assert next(t for t in watch.read_tasks(root) if t["id"] == "T-002")["status"] == "in_progress"


def test_old_review_status_shows_awaiting_qa(tmp_path):
    root = project(tmp_path)
    (root / "Tasks" / "T-004-x.md").write_text(
        "---\nid: T-004\ntitle: Hit feedback\nowner: gameplay-cpp\nstatus: review   # built\n---\n", encoding="utf-8")
    assert next(t for t in watch.read_tasks(root) if t["id"] == "T-004")["status"] == "awaiting-qa"


def test_blocked_task_with_newer_report_shows_awaiting(tmp_path):
    import os
    root = project(tmp_path)
    task = root / "Tasks" / "T-003-x.md"
    task.write_text("---\nid: T-003\ntitle: Migration request\nowner: asset-integration\n"
                    "status: blocked   # waits for the human's migration decision\n---\n", encoding="utf-8")
    report = root / "Reports" / "tasks" / "T-003.md"
    report.write_text("TASK: T-003\nSTATUS: BLOCKED\n", encoding="utf-8")
    os.utime(report, (1000, 1000))                     # first pass: migration request written
    os.utime(task, (2000, 2000))                       # orchestrator set blocked afterwards
    assert next(t for t in watch.read_tasks(root) if t["id"] == "T-003")["status"] == "blocked"
    report.write_text("TASK: T-003\nSTATUS: SUCCESS\n", encoding="utf-8")
    os.utime(report, (3000, 3000))                     # verification pass after the human approved
    t = next(t for t in watch.read_tasks(root) if t["id"] == "T-003")
    assert t["status"] == "awaiting-orchestrator" and t["report"] == "SUCCESS"
    assert t["note"].startswith("task file still says blocked")


def test_redispatched_agent_shows_in_progress(tmp_path):
    import os
    root = project(tmp_path)
    task = root / "Tasks" / "T-002-x.md"
    report = root / "Reports" / "tasks" / "T-002.md"
    report.write_text("TASK: T-002\nSTATUS: PARTIAL\n", encoding="utf-8")
    os.utime(task, (1000, 1000))
    os.utime(report, (2000, 2000))
    runs = tmp_path / "runs"
    runs.mkdir()
    write_jsonl(runs / "r.jsonl", [                   # fix loop: T-002 dispatched again, no task-file edit
        assistant("a1", "Agent", {"subagent_type": "ueaio:world-builder", "description": "T-002 final review"}),
    ])
    t = next(t for t in watch.build_state(root, runs)["tasks"] if t["id"] == "T-002")
    assert t["status"] == "in_progress" and "running again" in t["note"]
    write_jsonl(runs / "r.jsonl", [                   # the agent returned: back to waiting for the orchestrator
        assistant("a1", "Agent", {"subagent_type": "ueaio:world-builder", "description": "T-002 final review"}),
        result("a1", "TASK: T-002 STATUS: SUCCESS"),
    ])
    t = next(t for t in watch.build_state(root, runs)["tasks"] if t["id"] == "T-002")
    assert t["status"] == "awaiting-orchestrator"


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


def test_tasks_of_the_current_request_only(tmp_path):
    import os
    root = project(tmp_path)
    for i in range(1, 6):
        (root / "Tasks" / f"T-00{i}-x.md").write_text(f"---\nid: T-00{i}\ntitle: t{i}\nstatus: todo\n---\n",
                                                     encoding="utf-8")
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    task = lambda n: str(root / "Tasks" / f"T-00{n}-x.md")
    runs = {
        "r1": [assistant("a", "Write", {"file_path": task(1)}), assistant("b", "Write", {"file_path": task(2)})],
        "r2": [assistant("c", "Write", {"file_path": task(3)}), assistant("d", "Write", {"file_path": task(4)})],
        "r3": [assistant("e", "Edit", {"file_path": task(4)}),
               assistant("f", "Agent", {"subagent_type": "ueaio:qa-testing", "prompt": "Task T-005: QA"})],
    }
    for i, (name, msgs) in enumerate(runs.items()):
        write_jsonl(sessions / f"{name}.jsonl", msgs)
        os.utime(sessions / f"{name}.jsonl", (1000 + i, 1000 + i))
    # r3 only continues the request planned in r2; r1 is the previous request.
    assert [t["id"] for t in watch.build_state(root, sessions)["tasks"]] == ["T-003", "T-004", "T-005"]
    os.utime(sessions / "r3.jsonl", (900, 900))  # now r2 is the newest run and it planned its request
    assert [t["id"] for t in watch.build_state(root, sessions)["tasks"]] == ["T-003", "T-004"]


def test_task_durations_from_timing_log(tmp_path):
    root = project(tmp_path)
    (root / ".ueaio" / "cache").mkdir()
    (root / ".ueaio" / "cache" / "task-times.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"event": "start", "tasks": ["T-001"], "agent": "gameplay-cpp", "t": 100},
        {"event": "end", "task": "T-001", "agent": "gameplay-cpp", "t": 400},
    ]) + "\n", encoding="utf-8")
    tasks = {t["id"]: t for t in watch.read_tasks(root)}
    assert tasks["T-001"]["seconds"] == 300 and tasks["T-002"]["seconds"] is None



def test_task_cost_from_agent_transcript(tmp_path):
    root = project(tmp_path)
    agent = tmp_path / "agent.jsonl"
    agent.write_text(json.dumps({"type": "assistant", "message": {"id": "m1", "model": "claude-sonnet-5-5",
                                 "usage": {"output_tokens": 100_000}}}) + "\n", encoding="utf-8")
    (root / ".ueaio" / "cache").mkdir()
    (root / ".ueaio" / "cache" / "task-times.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"event": "start", "tasks": ["T-001"], "agent": "gameplay-cpp", "t": 100},
        {"event": "end", "task": "T-001", "agent": "gameplay-cpp", "t": 400, "transcript": str(agent)},
    ]) + "\n", encoding="utf-8")
    t = next(t for t in watch.read_tasks(root) if t["id"] == "T-001")
    assert t["cost"] == 1.0 and t["seconds"] == 300
