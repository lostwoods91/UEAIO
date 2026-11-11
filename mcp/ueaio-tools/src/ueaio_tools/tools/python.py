"""run_python_in_editor(): run a Python script inside a cold headless editor (warm editor comes in phase 5)."""

from __future__ import annotations

from typing import Any

from .. import envelope, runner
from ..profile import Profile
from .editor import STALE_HINT, run_editor

PYTHON_TIMEOUT_S = 30 * 60
MAX_OUTPUT_LINES = 200


def run_python_in_editor(profile: Profile, script_path: str | None = None, code: str | None = None,
                         args: list[str] | None = None) -> dict[str, Any]:
    if bool(script_path) == bool(code):
        return envelope.make(envelope.FAILED, "Pass exactly one of script_path or code.")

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

    script_arg = script.as_posix()
    if args:
        if any('"' in a or " " in a for a in args):
            return envelope.make(envelope.FAILED, "Script args may not contain spaces or quotes; pass a JSON file path instead.")
        script_arg += " " + " ".join(args)

    run = run_editor(profile, run_dir, ["-run=pythonscript", f"-script={script_arg}"], timeout_s=PYTHON_TIMEOUT_S)
    parsed = run.parsed
    py_failed = bool(parsed.python_errors)
    ok = run.result.exit_code == 0 and not py_failed and not run.result.timed_out

    if ok:
        summary = f"Python script ran: {profile.rel(script)}"
    elif run.result.timed_out:
        summary = f"Python script timed out after {PYTHON_TIMEOUT_S // 60} min"
    elif py_failed:
        summary = "Python script raised an error"
    else:
        summary = f"Editor exited with code {run.result.exit_code}"

    return envelope.make(
        envelope.OK if ok else envelope.FAILED,
        summary,
        errors=parsed.errors if not ok else [e for e in parsed.errors if e["code"] == "LogPython"],
        warnings_count=parsed.warnings,
        artifacts=[profile.rel(run.log_path), profile.rel(script)],
        duration_s=run.result.duration_s,
        log_path=profile.rel(run.log_path),
        output=parsed.python_output[-MAX_OUTPUT_LINES:],
        hint=STALE_HINT if (not ok and run.stale_binaries) else None,
        log_tail=None if ok or parsed.errors else runner.tail(run.text),
    )
