#!/usr/bin/env python3
"""UEAIO enforcement hooks (docs/06). Standard library only; one subcommand per hook.

    python ueaio_hook.py <hook-name>     (hook input JSON on stdin)

Hooks:
  block-binary-assets   PreToolUse  Write/Edit/MultiEdit/NotebookEdit/Bash/PowerShell
  enforce-write-scope   PreToolUse  Write/Edit/MultiEdit/NotebookEdit
  restrict-engine-calls PreToolUse  Bash/PowerShell
  restrict-packaging    PreToolUse  ueaio-tools package / launch_test / run_packaged_tests / import_assets / migrate_assets / approve_release
                                    / create_worktree / integrate_worktree / remove_worktree / commit
                                    (tools only certain agents may call; the name predates import_assets)
  guard-editor-python   PreToolUse  ueaio-tools run_python_in_editor (no direct file writes or processes)
  protect-profile       PreToolUse  Write/Edit/MultiEdit on .ueaio/project.json (writeScopes, humanCheckpoints)
  require-adr-approval  PreToolUse  Agent/Task (main session dispatching an implementation agent)
  record-dispatch       PreToolUse  Agent/Task (dispatch start per task id and transcripts, for task_times)
  require-report        SubagentStop (reports; the architect-reviewer's VERDICT line; frees the editor lock)
  session-context       SessionStart

Every hook is a no-op when no .ueaio/project.json is found from the session's cwd upwards.
Subagent calls carry "agent_type" in the hook input (plugin agents as "ueaio:<name>"); calls from
the main session (the orchestrator) don't.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

PROFILE_REL = Path(".ueaio") / "project.json"
LOCK_REL = Path(".ueaio") / "editor.lock"
WORKTREES_REL = Path(".ueaio") / "cache" / "worktrees.json"  # written by ueaio-tools create_worktree
TIMES_REL = Path(".ueaio") / "cache" / "task-times.jsonl"   # dispatch starts and agent stops (task_times)
BINARY_EXTS = (".uasset", ".umap", ".ubulk", ".uexp", ".upk")
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}
# Agents whose completion must leave a report (docs/03). Reviewers return their review instead.
REPORTING_AGENTS = {"gameplay-cpp", "editor-automation", "build-integration", "qa-testing",
                    "world-builder", "asset-integration", "ui-ux", "vfx-lighting"}
ORCHESTRATOR_EXTRA_SCOPES = [".ueaio/**", "CLAUDE.md", ".claude/launch.json"]
DISPATCH_TOOLS = {"Agent", "Task"}
REVIEWER = "architect-reviewer"

ENGINE_CALL = re.compile(
    r"(UnrealEditor(-Cmd)?(\.exe)?\b|\bBuild\.bat\b|\bRunUAT\.(bat|sh)\b|\bUnrealBuildTool(\.exe|\.dll)?\b|\bUBT\.exe\b)",
    re.IGNORECASE)
SHELL_WRITE_VERB = re.compile(
    r"(\b(rm|del|erase|mv|move|cp|copy|xcopy|robocopy|ren|rename|touch|truncate|tee|dd)\b"
    r"|Remove-Item|Move-Item|Copy-Item|Rename-Item|Set-Content|Add-Content|Out-File|New-Item|Clear-Content"
    r"|\bgit\s+(checkout|restore|rm|mv|clean|reset)\b|>)",
    re.IGNORECASE)


# ------------------------------------------------------------------------------------------- helpers

def find_profile(start: Path) -> tuple[Path, dict[str, Any]] | None:
    start = start.resolve()
    for folder in (start, *start.parents):
        candidate = folder / PROFILE_REL
        if candidate.is_file():
            try:
                return folder, json.loads(candidate.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                return folder, {}
    return None


def agent_name(data: dict[str, Any]) -> str | None:
    agent = data.get("agent_type")
    if not agent:
        return None
    return agent.split(":", 1)[1] if agent.startswith("ueaio:") else agent


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """'**' matches any depth (including none), '*' one path segment, '?' one char. Case-insensitive."""
    out, i = [], 0
    pattern = pattern.replace("\\", "/")
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?"); i += 3
        elif pattern.startswith("**", i):
            out.append(".*"); i += 2
        elif c == "*":
            out.append("[^/]*"); i += 1
        elif c == "?":
            out.append("[^/]"); i += 1
        else:
            out.append(re.escape(c)); i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE)


def matches_any(rel: str, patterns: list[str]) -> bool:
    return any(glob_to_regex(p).match(rel) for p in patterns)


def rel_to(root: Path, path_str: str, cwd: Path) -> str | None:
    """Project-relative POSIX path, or None if the path is outside the project."""
    p = Path(path_str)
    if not p.is_absolute():
        p = cwd / p
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def task_worktrees(root: Path) -> dict[str, Path]:
    """Registered task worktrees (task id -> folder), from ueaio-tools' registry."""
    try:
        data = json.loads((root / WORKTREES_REL).read_text(encoding="utf-8"))
        return {t: Path(e["path"]) for t, e in (data.get("worktrees") or {}).items()}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}


def rel_in_worktree(root: Path, path_str: str, cwd: Path) -> tuple[str, str] | None:
    """(task id, worktree-relative path) when the path is inside a registered task worktree."""
    p = Path(path_str)
    if not p.is_absolute():
        p = cwd / p
    p = p.resolve()
    for task, folder in task_worktrees(root).items():
        try:
            return task, p.relative_to(folder.resolve()).as_posix()
        except ValueError:
            continue
    return None


def record_time(root: Path, entry: dict[str, Any]) -> None:
    """Append one timing event. The orchestrator has no clock; hooks do (ueaio-tools task_times reads this)."""
    now = time.time()
    entry = {**entry, "t": round(now, 1), "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))}
    try:
        path = root / TIMES_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # timing is a convenience; never fail the hook over it


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}))


def tool_paths(data: dict[str, Any]) -> list[str]:
    ti = data.get("tool_input") or {}
    return [ti[k] for k in ("file_path", "notebook_path", "path") if isinstance(ti.get(k), str)]


def shell_command(data: dict[str, Any]) -> str:
    return str((data.get("tool_input") or {}).get("command", ""))


def default_paths(profile: dict[str, Any]) -> dict[str, str]:
    paths = {"tasks": "Tasks", "reports": "Reports", "adr": "Docs/ADR", "specs": "Specs"}
    paths.update(profile.get("paths") or {})
    return paths


# --------------------------------------------------------------------------------------------- hooks

def block_binary_assets(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    tool = data.get("tool_name")
    if tool in WRITE_TOOLS:
        bad = [p for p in tool_paths(data) if p.lower().endswith(BINARY_EXTS)]
        if bad:
            deny(f"UEAIO: {bad[0]} is a binary Unreal asset. Change content only through Unreal APIs "
                 "(ueaio-tools run_python_in_editor), never by writing the file.")
    elif tool in SHELL_TOOLS:
        cmd = shell_command(data)
        if any(ext in cmd.lower() for ext in BINARY_EXTS) and SHELL_WRITE_VERB.search(cmd):
            deny("UEAIO: shell commands may not create, move, delete or overwrite .uasset/.umap files. "
                 "Use ueaio-tools run_python_in_editor (EditorAssetLibrary rename/duplicate/delete).")


def enforce_write_scope(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    if data.get("tool_name") not in WRITE_TOOLS:
        return
    cwd = Path(data.get("cwd") or os.getcwd())
    agent = agent_name(data)
    paths = default_paths(profile)
    if agent is None:
        who = "the orchestrator"
        allowed = [f"{paths['tasks']}/**", f"{paths['adr']}/**", f"{paths['reports']}/**", f"{paths['specs']}/**",
                   *ORCHESTRATOR_EXTRA_SCOPES]
    else:
        who = f"agent '{agent}'"
        allowed = list((profile.get("writeScopes") or {}).get(agent, []))
        if agent in REPORTING_AGENTS:
            allowed.append(f"{paths['reports']}/tasks/**")
        if agent == "build-integration":  # the release checklist (orchestrate §0b)
            allowed.append(f"{paths['reports']}/release/**")
    for path in tool_paths(data):
        rel = rel_to(root, path, cwd)
        if rel is None:
            if agent is None:
                continue
            # A parallel C++ task writes in its worktree (create_worktree): the same scope applies,
            # relative to the worktree root. Reports and other records stay in the main checkout.
            in_wt = rel_in_worktree(root, path, cwd)
            if in_wt is None:
                deny(f"UEAIO: {who} may not write outside the project ({path}).")
                return
            task, wt_rel = in_wt
            scope = [p for p in allowed if not p.startswith(f"{paths['reports']}/")]
            if not matches_any(wt_rel, scope):
                deny(f"UEAIO: {who} may not write {wt_rel} in {task}'s worktree. Allowed: "
                     f"{', '.join(scope) or 'nothing'}. Reports go to the main checkout's {paths['reports']}/tasks/.")
                return
            continue
        if not matches_any(rel, allowed):
            hint = ("Dispatch the work to the owning agent instead of editing it yourself."
                    if agent is None else "Report the needed change in NEXT STEPS so the orchestrator routes it.")
            deny(f"UEAIO: {who} may not write {rel}. Allowed: {', '.join(allowed) or 'nothing'}. {hint}")
            return


MCP_PREFIX = "mcp__plugin_ueaio_ueaio-tools__"
# Who may call these tools besides the orchestrator (docs/06).
PACKAGING_CALLERS = {
    "package": {"build-integration"},
    "launch_test": {"build-integration"},
    "run_packaged_tests": {"build-integration", "qa-testing"},
    "import_assets": {"editor-automation"},
    "migrate_assets": {"editor-automation"},
    # Worktrees for parallel C++ tasks: only the orchestrator creates, integrates and removes them.
    "create_worktree": set(),
    "integrate_worktree": set(),
    "remove_worktree": set(),
    # Commits after the human's yes at the commit checkpoint: the orchestrator only.
    "commit": set(),
    # Keeping a release after the human's yes at the package-release checkpoint: the orchestrator only.
    "approve_release": set(),
}


def restrict_packaging(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    tool = str(data.get("tool_name") or "")
    if not tool.startswith(MCP_PREFIX):
        return
    allowed = PACKAGING_CALLERS.get(tool[len(MCP_PREFIX):])
    agent = agent_name(data)
    if allowed is None or agent is None or agent in allowed:
        return
    deny(f"UEAIO: agent '{agent}' may not call {tool[len(MCP_PREFIX):]}; only {', '.join(sorted(allowed))} "
         "(or the orchestrator) may. Report the need in NEXT STEPS.")


def restrict_engine_calls(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    if data.get("tool_name") not in SHELL_TOOLS:
        return
    m = ENGINE_CALL.search(shell_command(data))
    if m:
        deny(f"UEAIO: don't call {m.group(0)} directly. Use the ueaio-tools MCP server: build, run_tests, "
             "run_python_in_editor, python_api_stub, log_excerpt.")


# Editor Python is for Unreal APIs. Files go through Write/Edit, where enforce-write-scope applies;
# a script that writes or deletes files itself, or starts processes, would get around it.
PY_WRITE_FUNCS = {"os.remove", "os.unlink", "os.rename", "os.replace", "os.rmdir", "os.removedirs",
                  "os.truncate", "os.open", "os.system", "os.popen", "os.startfile", "os.execv", "os.spawnv",
                  "exec", "eval", "compile", "__import__"}
PY_WRITE_METHODS = {"write_text", "write_bytes", "unlink", "rmdir", "touch", "symlink_to", "hardlink_to"}
PY_BLOCKED_MODULES = {"subprocess", "shutil", "ctypes", "importlib", "multiprocessing", "pty"}
OPEN_FUNCS = {"open", "io.open", "codecs.open", "os.fdopen"}


def _dotted(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _open_mode(call: ast.Call) -> str | None:
    mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mode"), None)
    if mode is None:
        return "r"
    return mode.value if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else None


def python_file_writes(code: str) -> list[str]:
    """What in this editor script writes files or starts processes (empty list = nothing found)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []  # the editor reports the syntax error itself
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            found += [f"import {n}" for n in names if n.split(".")[0] in PY_BLOCKED_MODULES]
        elif isinstance(node, ast.Call):
            name = _dotted(node.func)
            if name in OPEN_FUNCS or name.endswith(".open") and name.split(".")[0] in {"io", "codecs"}:
                mode = _open_mode(node)
                if mode is None or any(c in mode for c in "wax+"):
                    found.append(f"{name}(..., {mode!r})" if mode else f"{name}() with a computed mode")
            elif name in PY_WRITE_FUNCS:
                found.append(f"{name}()")
            elif isinstance(node.func, ast.Attribute) and node.func.attr in PY_WRITE_METHODS:
                found.append(f".{node.func.attr}()")
    return sorted(set(found))


def guard_editor_python(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    if not str(data.get("tool_name") or "").endswith("run_python_in_editor"):
        return
    ti = data.get("tool_input") or {}
    code = ti.get("code")
    if not isinstance(code, str) or not code.strip():
        script = ti.get("script_path")
        if not isinstance(script, str) or not script:
            return
        path = Path(script) if Path(script).is_absolute() else root / script
        try:
            code = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return  # the tool reports the missing script
    found = python_file_writes(code)
    if found:
        deny("UEAIO: editor Python may only change content through Unreal APIs; it may not write or delete "
             f"files or start processes ({', '.join(found)}). Use Write/Edit for text files (your write scope "
             "applies), print() results instead of writing them, and the ueaio-tools for builds and tests. "
             "Reading files is fine.")


TASK_ID = re.compile(r"\bT-\d{3,}\b")
ADR_ID = re.compile(r"\bADR-\d+\b", re.IGNORECASE)
ADR_STATUS = re.compile(r"^\s*-?\s*\**Status:?\**:?\s*([A-Za-z]+)", re.IGNORECASE | re.MULTILINE)
ADRS_FIELD = re.compile(r"^adrs:(.*(?:\n[ \t]+-.*)*)", re.MULTILINE)


def find_one(folder: Path, ident: str) -> Path | None:
    if not folder.is_dir():
        return None
    for f in sorted(folder.glob("*.md")):
        if f.stem.upper() == ident.upper() or f.stem.upper().startswith(ident.upper() + "-"):
            return f
    return None


def adr_status(path: Path) -> str:
    m = ADR_STATUS.search(path.read_text(encoding="utf-8", errors="replace"))
    return m.group(1).lower() if m else "unknown"


def task_adrs(task_file: Path) -> list[str]:
    fm = FRONTMATTER.match(task_file.read_text(encoding="utf-8", errors="replace"))
    field = ADRS_FIELD.search(fm.group(1)) if fm else None
    return [a.upper() for a in ADR_ID.findall(field.group(1))] if field else []


def require_adr_approval(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    """adr-approval checkpoint: no implementation dispatch while a linked ADR isn't accepted."""
    if data.get("tool_name") not in DISPATCH_TOOLS or agent_name(data) is not None:
        return  # only the orchestrator dispatches
    if "adr-approval" not in (profile.get("humanCheckpoints") or []):
        return
    ti = data.get("tool_input") or {}
    target = str(ti.get("subagent_type") or "")
    target = target.split(":", 1)[1] if target.startswith("ueaio:") else target
    if target not in REPORTING_AGENTS:
        return  # reviewers and non-UEAIO agents don't implement
    paths = default_paths(profile)
    ids = sorted(set(TASK_ID.findall(str(ti.get("prompt") or ""))))
    if not ids:
        deny(f"UEAIO: dispatches to {target} must name the task id (T-nnn) so the adr-approval checkpoint "
             "can be checked. Put the task id and its file path in the prompt.")
        return
    problems = []
    for tid in ids:
        task_file = find_one(root / paths["tasks"], tid)
        if task_file is None:
            problems.append(f"{paths['tasks']}/{tid}-*.md doesn't exist")
            continue
        for adr in task_adrs(task_file):
            adr_file = find_one(root / paths["adr"], adr)
            if adr_file is None:
                problems.append(f"{tid} links {adr}, which doesn't exist in {paths['adr']}/")
            elif (status := adr_status(adr_file)) != "accepted":
                problems.append(f"{tid} depends on {adr} ({status})")
    if problems:
        deny("UEAIO adr-approval checkpoint: " + "; ".join(problems) + ". Ask the human to approve the ADR; "
             "on a yes, record their words under 'Approved by', set 'Status: accepted', then dispatch. "
             "Never accept an ADR without the human.")


TASK_LINE = re.compile(r"^\s*TASK:\s*(?P<id>[A-Za-z]+-[\w.-]+)", re.MULTILINE)


VERDICT_LINE = re.compile(r"^\s*\**VERDICT:?\**:?\s*(APPROVE|CHANGES NEEDED)\b", re.MULTILINE)


def record_dispatch(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    """The orchestrator dispatches a UEAIO agent: note the start for every task id the prompt names.
    A dispatch another hook denies leaves a start with no end; task_times pairs each end with the latest
    start before it, so such a start is ignored."""
    if data.get("tool_name") not in DISPATCH_TOOLS or agent_name(data) is not None:
        return
    ti = data.get("tool_input") or {}
    target = str(ti.get("subagent_type") or "")
    target = target.split(":", 1)[1] if target.startswith("ueaio:") else target
    if target not in REPORTING_AGENTS:
        return
    described = TASK_ID.findall(str(ti.get("description") or ""))
    ids = list(dict.fromkeys(described + TASK_ID.findall(str(ti.get("prompt") or ""))))
    if ids:
        # The dispatched task is the first id in the description, else in the prompt; other ids are context
        # (a QA prompt naming the task it checks) and must not open a run of their own.
        record_time(root, {"event": "start", "task": ids[0], "tasks": ids, "agent": target,
                           "transcript": data.get("transcript_path")})


def require_verdict(data: dict[str, Any]) -> None:
    if VERDICT_LINE.search(data.get("last_assistant_message") or ""):
        return
    if data.get("stop_hook_active"):
        print(json.dumps({"systemMessage": f"UEAIO: {REVIEWER} finished without a VERDICT line."}))
        return
    print(json.dumps({"decision": "block", "reason":
        "UEAIO review contract: end with the review block, starting with 'VERDICT: APPROVE' or "
        "'VERDICT: CHANGES NEEDED', then SCOPE, VIOLATIONS, RISKS, TASK CHANGES, ADR DRAFT."}))


def release_editor_lock(root: Path, task_id: str | None) -> None:
    """The task's agent has stopped: free the editor lock if that task holds it (docs/05)."""
    if not task_id:
        return
    lock_file = root / LOCK_REL
    try:
        holder = json.loads(lock_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(holder, dict) and holder.get("task_id") == task_id:
        lock_file.unlink(missing_ok=True)


PROTECTED_PROFILE_KEYS = ("writeScopes", "humanCheckpoints")


def _apply_edits(text: str, edits: list[dict[str, Any]]) -> str | None:
    for e in edits:
        old, new = str(e.get("old_string", "")), str(e.get("new_string", ""))
        if old not in text:
            return None
        text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
    return text


def protect_profile(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    """Only the human changes write scopes and human checkpoints in the profile."""
    tool = data.get("tool_name")
    if tool not in WRITE_TOOLS:
        return
    cwd = Path(data.get("cwd") or os.getcwd())
    if not any(rel_to(root, p, cwd) == PROFILE_REL.as_posix() for p in tool_paths(data)):
        return
    current = (root / PROFILE_REL).read_text(encoding="utf-8-sig")
    ti = data.get("tool_input") or {}
    if tool == "Write":
        new_text = str(ti.get("content", ""))
    elif tool == "Edit":
        new_text = _apply_edits(current, [ti])
    elif tool == "MultiEdit":
        new_text = _apply_edits(current, list(ti.get("edits") or []))
    else:
        return
    if new_text is None:
        return  # the edit won't apply; the tool itself reports that
    try:
        before, after = json.loads(current), json.loads(new_text)
    except ValueError:
        deny("UEAIO: the edit would leave .ueaio/project.json as invalid JSON.")
        return
    changed = [k for k in PROTECTED_PROFILE_KEYS if before.get(k) != after.get(k)]
    if changed:
        deny(f"UEAIO: only the human changes {' and '.join(changed)} in .ueaio/project.json. "
             "Ask them; for a new module's write scope use ueaio-tools register_module with an accepted ADR.")


def agent_transcript(data: dict[str, Any]) -> str | None:
    """The stopping subagent's transcript: given by Claude Code, or where it keeps them
    (<project dir>/<session id>/subagents/agent-<agent id>.jsonl)."""
    if data.get("agent_transcript_path"):
        return str(data["agent_transcript_path"])
    main, agent_id = data.get("transcript_path"), data.get("agent_id")
    if not (main and agent_id):
        return None
    main_path = Path(main)
    session = data.get("session_id") or main_path.stem
    return (main_path.parent / session / "subagents" / f"agent-{agent_id}.jsonl").as_posix()


def record_stop(root: Path, agent: str, task_id: str, reports: Path, data: dict[str, Any] | None = None) -> None:
    status = None
    report = reports / f"{task_id}.md"
    if report.is_file():
        sm = re.search(r"^\s*STATUS:\s*(\S+)", report.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
        status = sm.group(1) if sm else None
    record_time(root, {"event": "end", "task": task_id, "agent": agent, "status": status,
                       "transcript": agent_transcript(data or {})})


def require_report(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    agent = agent_name(data)
    if agent == REVIEWER:
        require_verdict(data)
        return
    if agent not in REPORTING_AGENTS:
        return
    message = data.get("last_assistant_message") or ""
    m = TASK_LINE.search(message)
    reports = root / default_paths(profile)["reports"] / "tasks"
    problem = None
    if not m:
        problem = "The final message has no 'TASK: <task id>' line."
    else:
        report = reports / f"{m['id']}.md"
        if not report.is_file():
            problem = f"{report.relative_to(root).as_posix()} doesn't exist."
        else:
            text = report.read_text(encoding="utf-8", errors="replace")
            missing = [k for k in ("STATUS:", "VALIDATION:") if not re.search(rf"^\s*{k}", text, re.MULTILINE)]
            if missing:
                problem = f"{report.relative_to(root).as_posix()} lacks {', '.join(missing)}."
    if problem is None:
        release_editor_lock(root, m["id"] if m else None)
        record_stop(root, agent, m["id"], reports, data)
        return
    if data.get("stop_hook_active"):
        # Already asked once; don't loop. The orchestrator sees this and treats the task as unreported.
        release_editor_lock(root, m["id"] if m else None)
        if m:
            record_stop(root, agent, m["id"], reports, data)
        print(json.dumps({"systemMessage": f"UEAIO: {agent} finished without a valid report. {problem}"}))
        return
    print(json.dumps({"decision": "block", "reason":
        f"UEAIO report contract: {problem} Write Reports/tasks/<task id>.md in the standard format "
        "(TASK, STATUS, CHANGES, IMPLEMENTATION, DEPENDENCIES, VALIDATION, KNOWN ISSUES, NEXT STEPS) "
        "and end with the same report as your final message."}))


FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)


def session_context(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    paths = default_paths(profile)
    lines = [f"UEAIO is active for {profile.get('name', root.name)} (profile: {PROFILE_REL.as_posix()}).",
             "You are the orchestrator: plan, write task files, dispatch to ueaio agents, read their reports, "
             "route failures, propose commits. Load the ueaio:orchestrate skill for any change request, and for verification requests "
             "(run tests, build, package, packaged tests, launch test): those go through a task too."]
    open_tasks = []
    tasks_dir = root / paths["tasks"]
    if tasks_dir.is_dir():
        for f in sorted(tasks_dir.glob("T-*.md")):
            fm = FRONTMATTER.match(f.read_text(encoding="utf-8", errors="replace"))
            status = re.search(r"^status:\s*(\S+)", fm.group(1), re.MULTILINE) if fm else None
            state = status.group(1) if status else "?"
            if state != "done":
                open_tasks.append(f"{f.stem} ({state})")
    lines.append("Open tasks: " + (", ".join(open_tasks) if open_tasks else "none"))
    adr_dir = root / paths["adr"]
    pending = [f.stem for f in sorted(adr_dir.glob("ADR-*.md")) if adr_status(f) == "proposed"] if adr_dir.is_dir() else []
    if pending:
        lines.append("ADRs waiting for human approval (ask before dispatching tasks that link them): " + ", ".join(pending))
    lock = root / ".ueaio" / "editor.lock"
    if lock.is_file():
        lines.append("Editor lock: " + lock.read_text(encoding="utf-8", errors="replace").strip())
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}}))


HOOKS = {
    "block-binary-assets": block_binary_assets,
    "enforce-write-scope": enforce_write_scope,
    "restrict-engine-calls": restrict_engine_calls,
    "restrict-packaging": restrict_packaging,
    "guard-editor-python": guard_editor_python,
    "protect-profile": protect_profile,
    "require-adr-approval": require_adr_approval,
    "record-dispatch": record_dispatch,
    "require-report": require_report,
    "session-context": session_context,
}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in HOOKS:
        print(f"usage: ueaio_hook.py <{'|'.join(HOOKS)}>", file=sys.stderr)
        return 0  # never break the session because of a wiring mistake
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    found = find_profile(Path(data.get("cwd") or os.getcwd()))
    if found is None:
        return 0
    root, profile = found
    HOOKS[argv[1]](data, root, profile)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
