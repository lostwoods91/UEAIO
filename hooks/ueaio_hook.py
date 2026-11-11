#!/usr/bin/env python3
"""UEAIO enforcement hooks (docs/06). Standard library only; one subcommand per hook.

    python ueaio_hook.py <hook-name>     (hook input JSON on stdin)

Hooks:
  block-binary-assets   PreToolUse  Write/Edit/MultiEdit/NotebookEdit/Bash/PowerShell
  enforce-write-scope   PreToolUse  Write/Edit/MultiEdit/NotebookEdit
  restrict-engine-calls PreToolUse  Bash/PowerShell
  require-report        SubagentStop
  session-context       SessionStart

Every hook is a no-op when no .ueaio/project.json is found from the session's cwd upwards.
Subagent calls carry "agent_type" in the hook input (plugin agents as "ueaio:<name>"); calls from
the main session (the orchestrator) don't.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

PROFILE_REL = Path(".ueaio") / "project.json"
BINARY_EXTS = (".uasset", ".umap", ".ubulk", ".uexp", ".upk")
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}
# Agents whose completion must leave a report (docs/03). Reviewers return their review instead.
REPORTING_AGENTS = {"gameplay-cpp", "editor-automation", "build-integration", "qa-testing",
                    "world-builder", "asset-integration", "ui-ux", "vfx-lighting",
                    "combat", "enemy-ai", "character-animation"}
ORCHESTRATOR_EXTRA_SCOPES = [".ueaio/**", "CLAUDE.md"]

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
    for path in tool_paths(data):
        rel = rel_to(root, path, cwd)
        if rel is None:
            if agent is not None:
                deny(f"UEAIO: {who} may not write outside the project ({path}).")
                return
            continue
        if not matches_any(rel, allowed):
            hint = ("Dispatch the work to the owning agent instead of editing it yourself."
                    if agent is None else "Report the needed change in NEXT STEPS so the orchestrator routes it.")
            deny(f"UEAIO: {who} may not write {rel}. Allowed: {', '.join(allowed) or 'nothing'}. {hint}")
            return


def restrict_engine_calls(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    if data.get("tool_name") not in SHELL_TOOLS:
        return
    m = ENGINE_CALL.search(shell_command(data))
    if m:
        deny(f"UEAIO: don't call {m.group(0)} directly. Use the ueaio-tools MCP server: build, run_tests, "
             "run_python_in_editor, python_api_stub, log_excerpt.")


TASK_LINE = re.compile(r"^\s*TASK:\s*(?P<id>[A-Za-z]+-[\w.-]+)", re.MULTILINE)


def require_report(data: dict[str, Any], root: Path, profile: dict[str, Any]) -> None:
    agent = agent_name(data)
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
        return
    if data.get("stop_hook_active"):
        # Already asked once; don't loop. The orchestrator sees this and treats the task as unreported.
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
             "route failures, propose commits. Load the ueaio:orchestrate skill for any change request."]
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
    lock = root / ".ueaio" / "editor.lock"
    if lock.is_file():
        lines.append("Editor lock: " + lock.read_text(encoding="utf-8", errors="replace").strip())
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}}))


HOOKS = {
    "block-binary-assets": block_binary_assets,
    "enforce-write-scope": enforce_write_scope,
    "restrict-engine-calls": restrict_engine_calls,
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
