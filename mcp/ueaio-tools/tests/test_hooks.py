"""Enforcement hooks (hooks/ueaio_hook.py), run as Claude Code runs them: JSON on stdin, decision on stdout."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[3] / "hooks" / "ueaio_hook.py"


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".ueaio").mkdir()
    (tmp_path / ".ueaio" / "project.json").write_text(json.dumps({
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"},
        "writeScopes": {
            "gameplay-cpp": ["Source/Game/**", "Source/GameEditor/**"],
            "qa-testing": ["Tests/**", "Source/**/Tests/**", "Reports/qa/**"],
            "world-builder": ["Specs/levels/**", "Specs/screenshots/**"],
            "asset-integration": ["Catalog/**"],
        },
    }), encoding="utf-8")
    return tmp_path


def run_hook(name, data):
    proc = subprocess.run([sys.executable, str(HOOK), name], input=json.dumps(data), capture_output=True,
                          text=True, check=True)
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def write(project, path, agent=None, tool="Write"):
    data = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(project),
            "tool_input": {"file_path": str(project / path) if not Path(path).is_absolute() else path}}
    if agent:
        data["agent_type"] = agent
    return run_hook("enforce-write-scope", data)


def denied(result):
    return bool(result) and result["hookSpecificOutput"]["permissionDecision"] == "deny"


# ---------------------------------------------------------------- enforce-write-scope

def test_agent_inside_scope_allowed(project):
    assert write(project, "Source/Game/Private/Health.cpp", "ueaio:gameplay-cpp") is None
    assert write(project, "Source/Game/Private/Tests/HealthTest.cpp", "qa-testing", tool="Edit") is None


def test_agent_outside_scope_denied(project):
    r = write(project, "Config/DefaultGame.ini", "ueaio:gameplay-cpp")
    assert denied(r) and "gameplay-cpp" in r["hookSpecificOutput"]["permissionDecisionReason"]
    assert denied(write(project, "Source/Game/Private/Health.cpp", "ueaio:qa-testing"))


def test_reporting_agent_may_write_its_report(project):
    assert write(project, "Reports/tasks/T-001.md", "ueaio:gameplay-cpp") is None


def test_unknown_agent_has_no_scope(project):
    assert denied(write(project, "Source/Game/X.cpp", "general-purpose"))


def test_agent_outside_project_denied(project, tmp_path_factory):
    other = tmp_path_factory.mktemp("elsewhere") / "x.txt"
    assert denied(write(project, str(other), "ueaio:gameplay-cpp"))


def test_orchestrator_scope(project, tmp_path_factory):
    assert write(project, "Tasks/T-001-health.md") is None
    assert write(project, "Docs/ADR/ADR-0010-x.md") is None
    assert write(project, "Reports/requests/2026-11-11-health.md") is None
    assert denied(write(project, "Source/Game/Private/Health.cpp"))
    assert write(project, str(tmp_path_factory.mktemp("elsewhere") / "notes.md")) is None


def test_no_profile_no_op(tmp_path):
    assert write(tmp_path, "Source/Game/X.cpp", "ueaio:qa-testing") is None


# ---------------------------------------------------------------- block-binary-assets

def test_binary_write_denied_even_in_scope(project):
    data = {"tool_name": "Write", "cwd": str(project), "agent_type": "ueaio:gameplay-cpp",
            "tool_input": {"file_path": str(project / "Content/Maps/L_Test.umap")}}
    assert denied(run_hook("block-binary-assets", data))


@pytest.mark.parametrize("cmd,blocked", [
    ("rm Content/Foo.uasset", True),
    ("Remove-Item Content\\Bar.umap", True),
    ("git checkout -- Content/Foo.uasset", True),
    ("echo x > Content/Foo.uasset", True),
    ("git lfs ls-files | grep .uasset", False),
    ("ls Content/*.uasset", False),
    ("rm build.log", False),
])
def test_binary_shell(project, cmd, blocked):
    r = run_hook("block-binary-assets", {"tool_name": "Bash", "cwd": str(project), "tool_input": {"command": cmd}})
    assert denied(r) is blocked


# ---------------------------------------------------------------- restrict-engine-calls

@pytest.mark.parametrize("cmd,blocked", [
    ('"C:/Program Files/Epic Games/UE_5.8/Engine/Build/BatchFiles/Build.bat" GameEditor Win64 Development', True),
    ("UnrealEditor-Cmd.exe Game.uproject -run=pythonscript", True),
    ("& RunUAT.bat BuildCookRun", True),
    ("dotnet UnrealBuildTool.dll", True),
    ("git status", False),
    ("python -m pytest", False),
])
def test_engine_calls(project, cmd, blocked):
    r = run_hook("restrict-engine-calls", {"tool_name": "PowerShell", "cwd": str(project), "tool_input": {"command": cmd}})
    assert denied(r) is blocked


# ---------------------------------------------------------------- require-report

def stop(project, message, agent="ueaio:gameplay-cpp", active=False):
    return run_hook("require-report", {"hook_event_name": "SubagentStop", "cwd": str(project), "agent_type": agent,
                                       "last_assistant_message": message, "stop_hook_active": active})


def test_report_missing_blocks(project):
    r = stop(project, "TASK: T-001 — health\nSTATUS: SUCCESS")
    assert r["decision"] == "block" and "Reports/tasks/T-001.md" in r["reason"]


def test_report_without_task_line_blocks(project):
    assert stop(project, "done!")["decision"] == "block"


def test_report_incomplete_blocks(project):
    (project / "Reports/tasks").mkdir(parents=True)
    (project / "Reports/tasks/T-001.md").write_text("TASK: T-001\nSTATUS: SUCCESS\n", encoding="utf-8")
    r = stop(project, "TASK: T-001 — health")
    assert r["decision"] == "block" and "VALIDATION" in r["reason"]


def test_report_ok(project):
    (project / "Reports/tasks").mkdir(parents=True)
    (project / "Reports/tasks/T-001.md").write_text("TASK: T-001\nSTATUS: SUCCESS\nVALIDATION: build ok\n", encoding="utf-8")
    assert stop(project, "TASK:          T-001 — health\nSTATUS: SUCCESS") is None


def test_report_second_stop_does_not_loop(project):
    r = stop(project, "no report", active=True)
    assert "decision" not in r and "systemMessage" in r


def test_non_reporting_agents_ignored(project):
    assert stop(project, "anything", agent="Explore") is None


def test_reviewer_needs_verdict(project):
    r = stop(project, "Looks mostly fine to me.", agent="ueaio:architect-reviewer")
    assert r["decision"] == "block" and "VERDICT" in r["reason"]
    assert stop(project, "VERDICT:      CHANGES NEEDED\nSCOPE: plan T-001", agent="ueaio:architect-reviewer") is None
    assert stop(project, "Review done.\n**VERDICT:** APPROVE", agent="ueaio:architect-reviewer") is None
    r = stop(project, "no verdict", agent="ueaio:architect-reviewer", active=True)
    assert "decision" not in r and "systemMessage" in r


# ---------------------------------------------------------------- require-adr-approval

def with_checkpoint(project, on=True):
    path = project / ".ueaio" / "project.json"
    profile = json.loads(path.read_text(encoding="utf-8"))
    profile["humanCheckpoints"] = ["adr-approval", "commit"] if on else ["commit"]
    path.write_text(json.dumps(profile), encoding="utf-8")


def add_task(project, tid, adrs="[]"):
    (project / "Tasks").mkdir(exist_ok=True)
    (project / f"Tasks/{tid}-stamina.md").write_text(
        f"---\nid: {tid}\nowner: gameplay-cpp\nstatus: todo\ndepends_on: []\nadrs: {adrs}\n---\nNotes\n",
        encoding="utf-8")


def add_adr(project, num, status):
    (project / "Docs/ADR").mkdir(parents=True, exist_ok=True)
    (project / f"Docs/ADR/ADR-{num}-core-module.md").write_text(
        f"# ADR-{num}: Core module\n\n- Status: {status}\n- Date: 2026-11-12\n", encoding="utf-8")


def dispatch(project, prompt, subagent="ueaio:gameplay-cpp", agent=None):
    data = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": str(project),
            "tool_input": {"description": "x", "prompt": prompt, "subagent_type": subagent}}
    if agent:
        data["agent_type"] = agent
    return run_hook("require-adr-approval", data)


def test_proposed_adr_blocks_dispatch(project):
    with_checkpoint(project)
    add_adr(project, "0010", "proposed")
    add_task(project, "T-003", "[ADR-0010]")
    r = dispatch(project, "Task T-003, file Tasks/T-003-stamina.md")
    assert denied(r)
    reason = r["hookSpecificOutput"]["permissionDecisionReason"]
    assert "ADR-0010 (proposed)" in reason and "Approved by" in reason


def test_accepted_adr_allows_dispatch(project):
    with_checkpoint(project)
    add_adr(project, "0010", "accepted")
    add_task(project, "T-003", "\n  - ADR-0010")
    assert dispatch(project, "Task T-003, file Tasks/T-003-stamina.md") is None


def test_missing_adr_or_task_denied(project):
    with_checkpoint(project)
    add_task(project, "T-003", "[ADR-0042]")
    assert "doesn't exist" in dispatch(project, "Do T-003")["hookSpecificOutput"]["permissionDecisionReason"]
    assert denied(dispatch(project, "Do T-009"))


def test_dispatch_without_task_id_denied(project):
    with_checkpoint(project)
    assert denied(dispatch(project, "Add a stamina component please"))


def test_adr_gate_skips_reviewer_other_agents_and_no_checkpoint(project):
    with_checkpoint(project)
    add_adr(project, "0010", "proposed")
    add_task(project, "T-003", "[ADR-0010]")
    assert dispatch(project, "Review T-003", subagent="ueaio:architect-reviewer") is None
    assert dispatch(project, "Find files", subagent="Explore") is None
    with_checkpoint(project, on=False)
    assert dispatch(project, "Task T-003") is None


# ---------------------------------------------------------------- session-context

def test_session_context_lists_open_tasks(project):
    (project / "Tasks").mkdir()
    (project / "Tasks/T-001-a.md").write_text("---\nid: T-001\nstatus: in_progress\n---\n", encoding="utf-8")
    (project / "Tasks/T-002-b.md").write_text("---\nid: T-002\nstatus: done\n---\n", encoding="utf-8")
    r = run_hook("session-context", {"hook_event_name": "SessionStart", "cwd": str(project)})
    ctx = r["hookSpecificOutput"]["additionalContext"]
    assert "T-001-a (in_progress)" in ctx and "T-002" not in ctx and "ueaio:orchestrate" in ctx
    assert "approval" not in ctx


def test_session_context_lists_proposed_adrs(project):
    add_adr(project, "0010", "proposed")
    add_adr(project, "0011", "accepted")
    r = run_hook("session-context", {"hook_event_name": "SessionStart", "cwd": str(project)})
    ctx = r["hookSpecificOutput"]["additionalContext"]
    assert "ADR-0010-core-module" in ctx and "ADR-0011" not in ctx


def test_bad_wiring_never_fails():
    proc = subprocess.run([sys.executable, str(HOOK), "nope"], input="{}", capture_output=True, text=True)
    assert proc.returncode == 0


# ---------------------------------------------------------------- protect-profile

def profile_edit(project, tool, tool_input, agent=None):
    data = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(project),
            "tool_input": {"file_path": str(project / ".ueaio" / "project.json"), **tool_input}}
    if agent:
        data["agent_type"] = agent
    return run_hook("protect-profile", data)


def test_profile_scope_change_denied(project):
    text = (project / ".ueaio" / "project.json").read_text(encoding="utf-8")
    r = profile_edit(project, "Edit", {"old_string": '"Source/Game/**"', "new_string": '"Source/Game/**", "Config/**"'})
    assert denied(r) and "writeScopes" in r["hookSpecificOutput"]["permissionDecisionReason"]
    data = json.loads(text)
    data["humanCheckpoints"] = []
    assert denied(profile_edit(project, "Write", {"content": json.dumps(data)}))


def test_profile_other_change_allowed(project):
    data = json.loads((project / ".ueaio" / "project.json").read_text(encoding="utf-8"))
    data["editor"] = {"warm": False}
    assert profile_edit(project, "Write", {"content": json.dumps(data)}) is None
    assert profile_edit(project, "Edit", {"old_string": '"name": "Game"', "new_string": '"name": "Game2"'}) is None


def test_profile_invalid_json_denied(project):
    assert denied(profile_edit(project, "Write", {"content": "{ not json"}))


def test_other_files_ignored_by_protect_profile(project):
    r = run_hook("protect-profile", {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(project),
                                     "tool_input": {"file_path": str(project / "Tasks" / "T-001.md"), "content": "x"}})
    assert r is None


# ---------------------------------------------------------------- editor lock release

def test_report_releases_editor_lock(project):
    (project / "Reports/tasks").mkdir(parents=True)
    (project / "Reports/tasks/T-004.md").write_text("TASK: T-004\nSTATUS: SUCCESS\nVALIDATION: ok\n", encoding="utf-8")
    lock_file = project / ".ueaio" / "editor.lock"
    lock_file.write_text(json.dumps({"task_id": "T-004", "agent": "editor-automation"}), encoding="utf-8")
    assert stop(project, "TASK: T-004 — level", agent="ueaio:editor-automation") is None
    assert not lock_file.exists()


def test_report_keeps_other_tasks_lock(project):
    (project / "Reports/tasks").mkdir(parents=True)
    (project / "Reports/tasks/T-004.md").write_text("TASK: T-004\nSTATUS: SUCCESS\nVALIDATION: ok\n", encoding="utf-8")
    lock_file = project / ".ueaio" / "editor.lock"
    lock_file.write_text(json.dumps({"task_id": "T-009"}), encoding="utf-8")
    stop(project, "TASK: T-004 — level", agent="ueaio:editor-automation")
    assert lock_file.exists()


# ---------------------------------------------------------------- restrict-packaging

def mcp_call(project, tool, agent=None):
    data = {"hook_event_name": "PreToolUse", "tool_name": f"mcp__plugin_ueaio_ueaio-tools__{tool}",
            "cwd": str(project), "tool_input": {}}
    if agent:
        data["agent_type"] = agent
    return run_hook("restrict-packaging", data)


def test_packaging_callers(project):
    assert mcp_call(project, "package") is None                                   # orchestrator
    assert mcp_call(project, "package", "ueaio:build-integration") is None
    assert denied(mcp_call(project, "package", "ueaio:gameplay-cpp"))
    assert denied(mcp_call(project, "launch_test", "ueaio:qa-testing"))
    assert mcp_call(project, "run_packaged_tests", "ueaio:qa-testing") is None
    assert denied(mcp_call(project, "run_packaged_tests", "ueaio:editor-automation"))
    assert mcp_call(project, "build", "ueaio:gameplay-cpp") is None               # not a packaging tool
    assert mcp_call(project, "import_assets", "ueaio:editor-automation") is None
    assert denied(mcp_call(project, "import_assets", "ueaio:asset-integration"))
    assert mcp_call(project, "migrate_assets", "ueaio:editor-automation") is None
    assert denied(mcp_call(project, "migrate_assets", "ueaio:asset-integration"))
    assert denied(mcp_call(project, "migrate_assets", "ueaio:world-builder"))
    assert mcp_call(project, "catalog_assets", "ueaio:asset-integration") is None


def test_world_and_asset_agent_scopes(project):
    assert write(project, "Specs/levels/village.json", "ueaio:world-builder") is None
    assert write(project, "Specs/screenshots/village.json", "ueaio:world-builder") is None
    assert write(project, "Reports/tasks/T-060.md", "ueaio:world-builder") is None   # reporting agent
    assert denied(write(project, "Catalog/assets.json", "ueaio:world-builder"))
    assert denied(write(project, "Scripts/Python/levels/x.py", "ueaio:world-builder"))
    assert write(project, "Catalog/assets.json", "ueaio:asset-integration") is None
    assert write(project, "Reports/tasks/T-061.md", "ueaio:asset-integration") is None
    assert denied(write(project, "Specs/levels/village.json", "ueaio:asset-integration"))


# ---------------------------------------------------------------- guard-editor-python

def editor_python(project, code=None, script_path=None, agent="ueaio:qa-testing"):
    ti = {"code": code} if code is not None else {"script_path": script_path}
    return run_hook("guard-editor-python", {"hook_event_name": "PreToolUse", "cwd": str(project),
                                            "tool_name": "mcp__plugin_ueaio_ueaio-tools__run_python_in_editor",
                                            "tool_input": ti, "agent_type": agent})


@pytest.mark.parametrize("code,blocked", [
    ("import unreal\nunreal.EditorAssetLibrary.save_asset('/Game/A')", False),
    ("data = open('Specs/levels/a.json', encoding='utf-8').read()", False),
    ("with open(p, 'rb') as f: f.read()", False),
    ("print(unreal.EditorAssetLibrary.rename_asset('/Game/A', '/Game/B'))", False),
    ("open('Source/Game/A.cpp', 'wb').write(b'x')", True),
    ("open(p, mode='a')", True),
    ("open(p, m)", True),
    ("from pathlib import Path\nPath('Config/DefaultGame.ini').write_text('x')", True),
    ("import os\nos.remove('Source/Game/A.cpp')", True),
    ("import subprocess\nsubprocess.run(['git', 'reset'])", True),
    ("import shutil\nshutil.copy('a', 'b')", True),
    ("exec(open('x.py').read())", True),
])
def test_guard_editor_python(project, code, blocked):
    assert denied(editor_python(project, code)) == blocked


def test_guard_editor_python_reads_script_files(project):
    scripts = project / "Scripts" / "Python"
    scripts.mkdir(parents=True)
    (scripts / "ok.py").write_text("import unreal\nprint(1)\n", encoding="utf-8")
    (scripts / "bad.py").write_text("open('Source/Game/A.cpp', 'w').write('x')\n", encoding="utf-8")
    assert not denied(editor_python(project, script_path="Scripts/Python/ok.py"))
    result = editor_python(project, script_path="Scripts/Python/bad.py")
    assert denied(result) and "open(..., 'w')" in result["hookSpecificOutput"]["permissionDecisionReason"]
    assert not denied(editor_python(project, script_path="Scripts/Python/missing.py"))


def test_agent_writes_in_registered_worktree(project, tmp_path_factory):
    wt = tmp_path_factory.mktemp("Game.worktrees") / "T-100"
    wt.mkdir()
    (project / ".ueaio" / "cache").mkdir()
    (project / ".ueaio" / "cache" / "worktrees.json").write_text(json.dumps(
        {"worktrees": {"T-100": {"path": wt.as_posix(), "touches": ["Source/Game/Private/UI/**"]}}}), encoding="utf-8")
    assert write(project, str(wt / "Source/Game/Private/UI/Hud.cpp"), "ueaio:gameplay-cpp") is None
    r = write(project, str(wt / "Catalog/assets.json"), "ueaio:gameplay-cpp")
    assert denied(r) and "T-100's worktree" in r["hookSpecificOutput"]["permissionDecisionReason"]
    assert denied(write(project, str(wt / "Reports/tasks/T-100.md"), "ueaio:gameplay-cpp"))  # reports: main
    assert denied(write(project, str(wt.parent / "T-101" / "Source/Game/X.cpp"), "ueaio:gameplay-cpp"))
    assert denied(run_hook("block-binary-assets", {"hook_event_name": "PreToolUse", "tool_name": "Write",
                                                   "cwd": str(project), "agent_type": "ueaio:gameplay-cpp",
                                                   "tool_input": {"file_path": str(wt / "Content/M.umap")}}))


def test_worktree_tools_are_orchestrator_only(project):
    for tool in ("create_worktree", "integrate_worktree", "remove_worktree"):
        assert mcp_call(project, tool) is None
        assert denied(mcp_call(project, tool, "ueaio:gameplay-cpp"))
    assert mcp_call(project, "list_worktrees", "ueaio:gameplay-cpp") is None


def test_dispatch_and_stop_are_timed(project):
    (project / "Tasks").mkdir()
    (project / "Tasks" / "T-091-hit.md").write_text("---\nid: T-091\nadrs: []\n---\n", encoding="utf-8")
    run_hook("record-dispatch", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": str(project),
                                 "tool_input": {"subagent_type": "ueaio:gameplay-cpp", "description": "hit feedback",
                                                "prompt": "Task T-091, file Tasks/T-091-hit.md"}})
    run_hook("record-dispatch", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": str(project),
                                 "tool_input": {"subagent_type": "ueaio:architect-reviewer", "prompt": "Review T-091"}})
    (project / "Reports" / "tasks").mkdir(parents=True)
    (project / "Reports" / "tasks" / "T-091.md").write_text("TASK: T-091\nSTATUS: SUCCESS\nVALIDATION: ok\n",
                                                            encoding="utf-8")
    assert run_hook("require-report", {"hook_event_name": "SubagentStop", "cwd": str(project),
                                       "agent_type": "ueaio:gameplay-cpp",
                                       "last_assistant_message": "TASK: T-091\nSTATUS: SUCCESS"}) is None
    rows = [json.loads(l) for l in (project / ".ueaio" / "cache" / "task-times.jsonl").read_text().splitlines()]
    assert [(r["event"], r.get("tasks") or r.get("task"), r["agent"]) for r in rows] == [
        ("start", ["T-091"], "gameplay-cpp"), ("end", "T-091", "gameplay-cpp")]   # reviewer not timed
    assert rows[1]["status"] == "SUCCESS" and rows[1]["t"] >= rows[0]["t"]


def test_timing_records_transcript_paths(project):
    (project / "Tasks").mkdir()
    run_hook("record-dispatch", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": str(project),
                                 "transcript_path": "C:/t/proj/sess1.jsonl",
                                 "tool_input": {"subagent_type": "ueaio:ui-ux", "prompt": "Task T-092"}})
    (project / "Reports" / "tasks").mkdir(parents=True)
    (project / "Reports" / "tasks" / "T-092.md").write_text("TASK: T-092\nSTATUS: SUCCESS\nVALIDATION: ok\n",
                                                            encoding="utf-8")
    run_hook("require-report", {"hook_event_name": "SubagentStop", "cwd": str(project), "agent_type": "ueaio:ui-ux",
                                "agent_id": "abc", "session_id": "sess1", "transcript_path": "C:/t/proj/sess1.jsonl",
                                "last_assistant_message": "TASK: T-092\nSTATUS: SUCCESS"})
    rows = [json.loads(l) for l in (project / ".ueaio" / "cache" / "task-times.jsonl").read_text().splitlines()]
    assert rows[0]["transcript"] == "C:/t/proj/sess1.jsonl"
    assert rows[1]["transcript"] == "C:/t/proj/sess1/subagents/agent-abc.jsonl"


def test_commit_is_orchestrator_only(project):
    assert mcp_call(project, "commit") is None
    assert denied(mcp_call(project, "commit", "ueaio:gameplay-cpp"))
    assert mcp_call(project, "task_times", "ueaio:qa-testing") is None


def test_approve_release_is_orchestrator_only(project):
    assert mcp_call(project, "approve_release") is None
    assert denied(mcp_call(project, "approve_release", "ueaio:build-integration"))
    assert mcp_call(project, "release_check", "ueaio:build-integration") is None


def test_build_integration_writes_release_checklist(project):
    assert write(project, "Reports/release/0.1.0.md", "ueaio:build-integration") is None
    assert denied(write(project, "Reports/release/0.1.0.md", "ueaio:qa-testing"))
