"""run_python_in_editor(): run a Python script inside a headless editor.

Three modes:
- "warm" (default when editor.warm is true and rendering is off): the script runs in the long-lived
  warm editor (see warm.py). Well under a second per call after the first start; full editor world.
- "commandlet": a fresh UnrealEditor-Cmd -run=pythonscript per call. No editor world or editor-only
  start-up (e.g. no Python stub generation, limited level editing).
- "editor": a fresh full editor (-unattended, -nullrhi unless rendering) runs the script through
  -ExecutePythonScript, then quits. Needed for rendering=true.

Content changes are serialised by the editor lock: a call made while another task holds it returns
status "locked". Pass task_id to take the lock for your task.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from .. import envelope, lock, runner, warm
from ..parsers import editor_log
from ..parsers.editor_log import SCRIPT_START_MARKER
from ..profile import Profile
from .editor import STALE_HINT, run_editor

PYTHON_TIMEOUT_S = 30 * 60
MAX_OUTPUT_LINES = 200
MODES = ("warm", "commandlet", "editor")

# Runs the user's script, logs any exception as LogPython errors, then always quits the editor.
_EDITOR_WRAPPER = """\
import runpy, sys, traceback
import unreal
sys.argv = {argv}
print({marker!r})
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit:
    pass
except BaseException:
    for _line in traceback.format_exc().splitlines():
        unreal.log_error(_line)
finally:
    unreal.SystemLibrary.quit_editor()
"""


def _editor_args(run_dir: Path, script: Path, args: list[str]) -> list[str]:
    wrapper = run_dir / "editor_wrapper.py"
    argv = [script.as_posix(), *args]
    wrapper.write_text(_EDITOR_WRAPPER.format(argv=json.dumps(argv), marker=SCRIPT_START_MARKER), encoding="utf-8")
    return [f"-ExecutePythonScript={wrapper.as_posix()}"]


def _read_only_violations(profile: Profile, packages: list[str]) -> list[str]:
    roots = [r.rstrip("/") for r in profile.data["content"]["readOnlyRoots"]]
    return [p for p in packages if any(p == r or p.startswith(r + "/") for r in roots)]


def _read_only_errors(profile: Profile, packages: list[str]) -> tuple[list[str], list[dict[str, Any]]]:
    bad = _read_only_violations(profile, packages)
    return bad, [envelope.error(None, None, "READ_ONLY_ROOT", f"Saved a package under a read-only content root: {p}")
                 for p in bad]


def _read_only_hint(log_text: str) -> str | None:
    if "because the file is read-only" in log_text:
        return ("A package file is read-only (Git LFS lockable). Call checkout_content(packages=[...], task_id=...) "
                "for the existing packages you change, then run the script again.")
    return None


def default_mode(profile: Profile, rendering: bool) -> str:
    return "warm" if profile.data["editor"]["warm"] and not rendering else "commandlet"


def locked_envelope(holder: dict[str, Any]) -> dict[str, Any]:
    return envelope.make(envelope.LOCKED, f"LOCKED by {lock.describe(holder)}", lock=holder,
                         hint="Another task holds the editor lock. Report it; the orchestrator reschedules.")


def check_lock(profile: Profile, task_id: str | None, agent: str | None = None) -> dict[str, Any] | None:
    """Take the lock for task_id (or just check it's free). Returns a 'locked' envelope if another task holds it."""
    holder = lock.acquire(profile, task_id, agent) if task_id else lock.holder_other_than(profile, None)
    return locked_envelope(holder) if holder is not None else None


def normalize_args(args: Any) -> list[str]:
    """Agents sometimes pass args as one string ("['a', 'b']", '["a"]' or "a"); accept those too."""
    if args is None:
        return []
    if isinstance(args, str):
        text = args.strip()
        if text.startswith("["):
            try:
                parsed = ast.literal_eval(text)
            except (ValueError, SyntaxError):
                parsed = None
            if isinstance(parsed, (list, tuple)):
                return [str(a) for a in parsed]
        return [text] if text else []
    return [str(a) for a in args]


def _has_bad_arg(args: list[str]) -> bool:
    return any('"' in a or " " in a for a in args)


def run_python_in_editor(profile: Profile, script_path: str | None = None, code: str | None = None,
                         args: list[str] | None = None, mode: str | None = None,
                         rendering: bool = False, task_id: str | None = None,
                         agent: str | None = None) -> dict[str, Any]:
    if bool(script_path) == bool(code):
        return envelope.make(envelope.FAILED, "Pass exactly one of script_path or code.")
    mode = mode or default_mode(profile, rendering)
    if mode not in MODES:
        return envelope.make(envelope.FAILED, f"mode must be one of {', '.join(MODES)}.")
    if mode == "warm" and rendering:
        return envelope.make(envelope.FAILED, "The warm editor has no GPU (-nullrhi); use mode='editor' with rendering=true.")
    args = normalize_args(args)
    if mode != "warm" and _has_bad_arg(args):
        return envelope.make(envelope.FAILED, "Script args may not contain spaces or quotes; pass a JSON file path instead.")
    if (locked := check_lock(profile, task_id, agent)) is not None:
        return locked

    run_dir = runner.new_run_dir(profile.reports_dir, "python")
    if code:
        script = run_dir / "inline.py"
        script.write_text(code, encoding="utf-8")
    else:
        try:
            script = profile.resolve_in_project(script_path or "")
        except ValueError as exc:
            return envelope.make(envelope.FAILED, str(exc))
        if not script.is_file():
            return envelope.make(envelope.FAILED, f"Script not found: {script_path}")

    warning = None
    if mode == "warm":
        try:
            warm.ensure(profile)
        except warm.WarmError as exc:
            warning = f"Warm editor unavailable, ran cold instead: {exc}"
            mode = "commandlet"
            if _has_bad_arg(args):
                return envelope.make(envelope.FAILED, warning + " Args with spaces can't be passed to a cold run.")
        else:
            return run_warm(profile, script, args)
    return run_cold(profile, run_dir, script, args, mode, rendering, warning)


def run_script(profile: Profile, script: Path, args: list[str], mode: str, rendering: bool = False,
               uproject: Path | None = None) -> dict[str, Any]:
    """Run a script file (anywhere on disk) warm or cold, without lock handling. Used by the content tools.
    uproject runs it cold in another project (an asset library); the warm editor belongs to the target."""
    warning = None
    if uproject is not None and mode == "warm":
        mode = "commandlet"
    if mode == "warm":
        try:
            warm.ensure(profile)
            return run_warm(profile, script, args)
        except warm.WarmError as exc:
            warning, mode = f"Warm editor unavailable, ran cold instead: {exc}", "commandlet"
    run_dir = runner.new_run_dir(profile.reports_dir, "python")
    return run_cold(profile, run_dir, script, args, mode, rendering, warning, uproject)


def run_cold(profile: Profile, run_dir: Path, script: Path, args: list[str], mode: str, rendering: bool,
             warning: str | None = None, uproject: Path | None = None) -> dict[str, Any]:
    if mode == "editor":
        editor_args = _editor_args(run_dir, script, args)
    else:
        editor_args = ["-run=pythonscript", "-script=" + " ".join([script.as_posix(), *args])]

    run = run_editor(profile, run_dir, editor_args, timeout_s=PYTHON_TIMEOUT_S, rendering=rendering, uproject=uproject)
    parsed = run.parsed
    py_failed = bool(parsed.python_errors)
    read_only, errors = _read_only_errors(profile, parsed.saved_packages)
    ok = run.result.exit_code == 0 and not py_failed and not read_only and not run.result.timed_out

    if ok:
        summary = f"Python script ran ({mode}): {profile.rel(script)}"
    elif read_only:
        summary = f"Script saved {len(read_only)} package(s) under content.readOnlyRoots"
    elif run.result.timed_out:
        summary = f"Python script timed out after {PYTHON_TIMEOUT_S // 60} min"
    elif py_failed:
        summary = "Python script raised an error"
    else:
        summary = f"Editor exited with code {run.result.exit_code}"

    return envelope.make(
        envelope.OK if ok else envelope.FAILED,
        summary,
        errors=errors + (parsed.errors if not ok else [e for e in parsed.errors if e["code"] == "LogPython"]),
        warnings_count=parsed.warnings,
        artifacts=[profile.rel(run.log_path), profile.rel(script)],
        duration_s=run.result.duration_s,
        log_path=profile.rel(run.log_path),
        output=parsed.python_output[-MAX_OUTPUT_LINES:],
        saved_packages=parsed.saved_packages,
        hint=(STALE_HINT if run.stale_binaries else _read_only_hint(run.text)) if not ok else None,
        log_tail=None if ok or parsed.errors else runner.tail(run.text),
        warning=warning,
        mode=mode,
    )


def run_warm(profile: Profile, script: Path, args: list[str]) -> dict[str, Any]:
    """Run a script in the warm editor and build the same envelope as a cold run."""
    timeout_s = int(profile.data["editor"]["commandTimeoutMinutes"]) * 60
    try:
        resp, segment, log_path = warm.exec_script(profile, script, args, timeout_s)
    except warm.WarmError as exc:
        return envelope.make(envelope.FAILED, str(exc), mode="warm")
    parsed = editor_log.parse(segment)
    read_only, errors = _read_only_errors(profile, parsed.saved_packages)
    if resp.get("error") and not parsed.python_errors:
        errors.append(envelope.error(None, None, "LogPython", resp["error"]))
    ok = bool(resp.get("ok")) and not parsed.python_errors and not read_only
    if ok:
        summary = f"Python script ran (warm, {resp.get('duration_s', 0)} s): {profile.rel(script)}"
    elif read_only:
        summary = f"Script saved {len(read_only)} package(s) under content.readOnlyRoots"
    else:
        summary = "Python script raised an error"
    output = (resp.get("output") or "").splitlines()
    return envelope.make(
        envelope.OK if ok else envelope.FAILED,
        summary,
        errors=errors + (parsed.errors if not ok else [e for e in parsed.errors if e["code"] == "LogPython"]),
        warnings_count=parsed.warnings,
        artifacts=[profile.rel(script)],
        duration_s=resp.get("duration_s"),
        log_path=profile.rel(log_path),
        output=output[-MAX_OUTPUT_LINES:],
        saved_packages=parsed.saved_packages,
        hint=None if ok else _read_only_hint(segment),
        mode="warm",
    )
