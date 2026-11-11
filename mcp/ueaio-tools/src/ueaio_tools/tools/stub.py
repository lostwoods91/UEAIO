"""python_api_stub(): generate the `unreal` Python API stub so agents can grep it instead of guessing."""

from __future__ import annotations

from typing import Any

from .. import envelope, runner
from ..profile import Profile
from .editor import run_editor

STUB_TIMEOUT_S = 20 * 60


def python_api_stub(profile: Profile, regenerate: bool = False) -> dict[str, Any]:
    stub = profile.root / "Intermediate" / "PythonStub" / "unreal.py"
    if stub.is_file() and not regenerate:
        return envelope.make(envelope.OK, f"Stub exists: {profile.rel(stub)} (pass regenerate=true after engine "
                             "or plugin changes)", artifacts=[profile.rel(stub)], stub_path=profile.rel(stub))
    run_dir = runner.new_run_dir(profile.reports_dir, "python")
    run = run_editor(profile, run_dir, ["-run=PythonOnlineDocs"], timeout_s=STUB_TIMEOUT_S)
    if not stub.is_file():
        return envelope.make(envelope.FAILED, "Stub generation failed", errors=run.parsed.errors,
                             log_path=profile.rel(run.log_path), log_tail=runner.tail(run.text),
                             duration_s=run.result.duration_s)
    size_mb = stub.stat().st_size / 1e6
    return envelope.make(envelope.OK, f"Generated {profile.rel(stub)} ({size_mb:.0f} MB). Grep it for "
                         "'^class <Name>(' and read the defs and editor properties.",
                         artifacts=[profile.rel(stub)], stub_path=profile.rel(stub),
                         duration_s=run.result.duration_s, log_path=profile.rel(run.log_path))
