"""Shared helpers for cold UnrealEditor-Cmd runs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import engine, runner
from ..parsers import editor_log
from ..profile import Profile

COMMON_ARGS = ["-unattended", "-nosplash", "-nopause", "-nosound", "-NoLiveCoding"]

_STALE_BINARIES = (
    r"modules are missing or built with a different engine version"
    r"|Incompatible or missing module"
    r"|could not be found\. Please ensure the plugin is properly installed"
)


@dataclass
class EditorRun:
    result: runner.RunResult
    log_path: Path          # the editor's own log (-abslog)
    stdout_path: Path       # process stdout/stderr
    text: str               # editor log text (falls back to stdout)
    parsed: editor_log.LogParse

    @property
    def stale_binaries(self) -> bool:
        return editor_log.find(self.text, _STALE_BINARIES)


def run_editor(profile: Profile, run_dir: Path, extra_args: list[str], *, timeout_s: int,
               rendering: bool = False, uproject: Path | None = None) -> EditorRun:
    """Run the profile's engine on the target project, or on another project (an asset library) when given."""
    log_path = run_dir / "editor.log"
    cmd = [str(engine.editor_cmd(profile)), str(uproject or profile.uproject), *extra_args, *COMMON_ARGS,
           f"-abslog={log_path}"]
    if not rendering:
        cmd.append("-nullrhi")
    res = runner.run(cmd, run_dir / "stdout.log", cwd=profile.root, timeout_s=timeout_s)
    text = runner.read_text(log_path) or runner.read_text(res.log_path)
    return EditorRun(res, log_path, res.log_path, text, editor_log.parse(text))


STALE_HINT = ("The editor reports missing or out-of-date project modules. "
              "Run build() for the editor target first, then retry.")
