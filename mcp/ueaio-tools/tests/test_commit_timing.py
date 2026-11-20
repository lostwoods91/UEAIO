"""commit (gated, exact paths, per-run output left out, approval recorded) and task_times (hook timing log)."""

import json
import shutil
import subprocess

import pytest

from ueaio_tools.profile import load
from ueaio_tools.tools import timing
from ueaio_tools.tools.commit import commit, per_run_reason

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git not installed")


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout


def make_repo(tmp_path, checkpoints=("commit",)):
    root = tmp_path / "Game"
    root.mkdir()
    (root / "Game.uproject").write_text("{}", encoding="utf-8")
    (root / ".ueaio").mkdir()
    (root / ".ueaio" / "project.json").write_text(json.dumps({
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"},
        "humanCheckpoints": list(checkpoints)}), encoding="utf-8")
    (root / ".gitignore").write_text(".ueaio/cache/\n", encoding="utf-8")
    (root / "Source/Game").mkdir(parents=True)
    (root / "Source/Game/A.cpp").write_text("int a = 1;\n", encoding="utf-8")
    (root / "Reports/requests").mkdir(parents=True)
    (root / "Reports/requests/2026-11-20-x.md").write_text("# Request\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@t")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return load(root)


def test_per_run_reasons(tmp_path):
    profile = make_repo(tmp_path)
    assert per_run_reason(profile, "Reports/qa/T-1/a.png")
    assert per_run_reason(profile, "Reports/screenshots/hud/hud.png")
    assert per_run_reason(profile, "Reports/build/2026-11-20T004118/build.log")
    assert per_run_reason(profile, "Reports/tasks/T-091-fix1.tmp")
    assert per_run_reason(profile, "Reports/tasks/T-091.md") is None
    assert per_run_reason(profile, "Source/Game/A.cpp") is None


def test_commit_exact_paths_records_approval(tmp_path):
    profile = make_repo(tmp_path)
    root = profile.root
    (root / "Source/Game/A.cpp").write_text("int a = 2;\n", encoding="utf-8")
    (root / "Source/Game/New.h").write_text("#pragma once\n", encoding="utf-8")
    (root / "Source/Game/Other.cpp").write_text("int other;\n", encoding="utf-8")   # not named below
    (root / "Reports/tasks").mkdir()
    (root / "Reports/tasks/T-001.md").write_text("TASK: T-001\n", encoding="utf-8")
    (root / "Reports/tasks/T-001-fix1.tmp").write_text("tmp\n", encoding="utf-8")
    (root / "Reports/qa/T-001").mkdir(parents=True)
    (root / "Reports/qa/T-001/shot.png").write_text("png\n", encoding="utf-8")
    (root / "Untouched.txt").write_text("leave me\n", encoding="utf-8")

    r = commit(profile, "Add things", ["Source/Game/A.cpp", "Source/Game/New.h", "Reports"], "yes do that",
               request="Reports/requests/2026-11-20-x.md")
    assert r["status"] == "ok", r
    assert set(r["files"]) == {"Source/Game/A.cpp", "Source/Game/New.h", "Reports/tasks/T-001.md",
                               "Reports/requests/2026-11-20-x.md"}
    assert set(r["left_out"]) == {"Reports/tasks/T-001-fix1.tmp", "Reports/qa/T-001/shot.png"}
    committed = set(git(root, "show", "--name-only", "--format=", "HEAD").split())
    assert committed == set(r["files"])
    assert 'Approved by the human' in (root / "Reports/requests/2026-11-20-x.md").read_text(encoding="utf-8")
    assert '"yes do that"' in git(root, "show", "HEAD:Reports/requests/2026-11-20-x.md")
    status = git(root, "status", "--porcelain")
    assert "Other.cpp" in status and "Untouched.txt" in status          # left as they were
    assert git(root, "log", "--format=%s", "-1").strip() == "Add things"
    assert git(root, "branch", "--format=%(refname:short)").split() == ["main"]


def test_commit_refusals(tmp_path):
    profile = make_repo(tmp_path)
    root = profile.root
    (root / "Source/Game/A.cpp").write_text("int a = 3;\n", encoding="utf-8")
    head = git(root, "rev-parse", "HEAD")
    assert commit(profile, "x", ["Source"], "")["status"] == "failed"                 # no approval
    assert commit(profile, "", ["Source"], "yes")["status"] == "failed"               # no message
    assert commit(profile, "x", [], "yes")["status"] == "failed"                      # no paths
    assert commit(profile, "x", [str(tmp_path)], "yes")["errors"][0]["code"] == "OUTSIDE_PROJECT"
    (root / "Reports/qa").mkdir()
    (root / "Reports/qa/a.png").write_text("png\n", encoding="utf-8")
    assert commit(profile, "x", ["Reports/qa/a.png"], "yes")["errors"][0]["code"] == "PER_RUN"
    assert commit(profile, "x", ["Docs"], "yes")["status"] == "failed"                # no changes there
    git(root, "checkout", "-q", "--detach")
    assert "detached" in commit(profile, "x", ["Source"], "yes")["summary"]
    git(root, "checkout", "-q", "main")
    assert git(root, "rev-parse", "HEAD") == head                                     # nothing committed


def test_commit_without_checkpoint_needs_no_approval(tmp_path):
    profile = make_repo(tmp_path, checkpoints=())
    (profile.root / "Source/Game/A.cpp").write_text("int a = 4;\n", encoding="utf-8")
    r = commit(profile, "x", ["Source"], "")
    assert r["status"] == "ok" and r["files"] == ["Source/Game/A.cpp"] and "approval_recorded_in" not in r


def test_commit_approval_without_request_goes_to_commits_md(tmp_path):
    profile = make_repo(tmp_path)
    (profile.root / "Source/Game/A.cpp").write_text("int a = 5;\n", encoding="utf-8")
    r = commit(profile, "Verify", ["Source"], "go ahead")
    assert r["status"] == "ok" and r["approval_recorded_in"] == "Reports/commits.md"
    assert '"go ahead"' in (profile.root / "Reports/commits.md").read_text(encoding="utf-8")


def write_times(root, rows):
    path = root / ".ueaio" / "cache" / "task-times.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_task_times_pairs_and_overlap(tmp_path):
    profile = make_repo(tmp_path)
    write_times(profile.root, [
        {"event": "start", "tasks": ["T-091"], "agent": "gameplay-cpp", "t": 1000, "at": "a"},   # denied dispatch
        {"event": "start", "tasks": ["T-091"], "agent": "gameplay-cpp", "t": 1010, "at": "b"},
        {"event": "start", "tasks": ["T-092", "T-090"], "agent": "ui-ux", "t": 1020, "at": "c"},
        {"event": "end", "task": "T-091", "agent": "gameplay-cpp", "status": "SUCCESS", "t": 1910, "at": "d"},
        {"event": "end", "task": "T-092", "agent": "ui-ux", "status": "SUCCESS", "t": 2220, "at": "e"},
        {"event": "start", "tasks": ["T-091"], "agent": "gameplay-cpp", "t": 3000, "at": "f"},   # fix iteration
        {"event": "end", "task": "T-091", "agent": "gameplay-cpp", "status": "SUCCESS", "t": 3060, "at": "g"},
        "not json",
    ])
    r = timing.task_times(profile, ["T-091", "T-092", "T-099"])
    assert r["status"] == "ok", r
    rows = {row["task"]: row for row in r["tasks"]}
    assert [d["seconds"] for d in rows["T-091"]["dispatches"]] == [900, 60]
    assert rows["T-091"]["total_seconds"] == 960
    assert rows["T-092"]["total"] == "20 min 00 s"
    assert r["overlaps"] == [{"tasks": ["T-091", "T-092"], "seconds": 890, "overlap": "14 min 50 s"}]
    assert r["untimed"] == ["T-099"]
    assert timing.total_seconds(profile.root, "T-091") == 960


def test_task_times_shows_running_dispatch(tmp_path):
    profile = make_repo(tmp_path)
    write_times(profile.root, [{"event": "start", "tasks": ["T-100"], "agent": "qa-testing", "t": 1000, "at": "a"}])
    runs = timing.dispatches(timing.read_events(profile.root), "T-100", now=1100)
    assert runs[-1]["status"] == "running" and runs[-1]["seconds"] == 100


def test_context_task_ids_do_not_open_runs(tmp_path):
    profile = make_repo(tmp_path)
    write_times(profile.root, [
        {"event": "start", "task": "T-095", "tasks": ["T-095", "T-093"], "agent": "qa-testing", "t": 1000, "at": "a"},
        {"event": "end", "task": "T-095", "agent": "qa-testing", "status": "SUCCESS", "t": 1300, "at": "b"},
    ])
    r = timing.task_times(profile, ["T-093", "T-095"])
    rows = {row["task"]: row for row in r["tasks"]}
    assert rows["T-093"]["dispatches"] == []             # named only as context: no run, no "running"
    assert rows["T-095"]["total_seconds"] == 300
