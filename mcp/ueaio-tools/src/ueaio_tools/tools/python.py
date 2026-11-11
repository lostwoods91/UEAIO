"""run_python_in_editor(): run a Python script inside a cold headless editor (warm editor comes in phase 5).

Two modes:
- "commandlet" (default): UnrealEditor-Cmd -run=pythonscript. Fastest; no editor world or editor-only
  start-up (e.g. no Python stub generation, limited level editing).
- "editor": the full editor starts headless (-nullrhi -unattended), runs the script through
  -ExecutePythonScript, then quits. Slower, but behaves like the editor UI (editor world, subsystems).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import envelope, runner
from ..parsers.editor_log import SCRIPT_START_MARKER
from ..profile import Profile
from .editor import STALE_HINT, run_editor

PYTHON_TIMEOUT_S = 30 * 60
MAX_OUTPUT_LINES = 200
MODES = ("commandlet", "editor")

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


def run_python_in_editor(profile: Profile, script_path: str | None = None, code: str | None = None,
                         args: list[str] | None = None, mode: str = "commandlet",
                         rendering: bool = False) -> dict[str, Any]:
    if bool(script_path) == bool(code):
        return envelope.make(envelope.FAILED, "Pass exactly one of script_path or code.")
    if mode not in MODES:
        return envelope.make(envelope.FAILED, f"mode must be one of {', '.join(MODES)}.")
    args = args or []
    if any('"' in a or " " in a for a in args):
        return envelope.make(envelope.FAILED, "Script args may not contain spaces or quotes; pass a JSON file path instead.")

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

    if mode == "editor":
        editor_args = _editor_args(run_dir, script, args)
    else:
        editor_args = ["-run=pythonscript", "-script=" + " ".join([script.as_posix(), *args])]

    run = run_editor(profile, run_dir, editor_args, timeout_s=PYTHON_TIMEOUT_S, rendering=rendering)
    parsed = run.parsed
    py_failed = bool(parsed.python_errors)
    read_only = _read_only_violations(profile, parsed.saved_packages)
    errors = [envelope.error(None, None, "READ_ONLY_ROOT", f"Saved a package under a read-only content root: {p}")
              for p in read_only]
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
        hint=STALE_HINT if (not ok and run.stale_binaries) else None,
        log_tail=None if ok or parsed.errors else runner.tail(run.text),
    )
