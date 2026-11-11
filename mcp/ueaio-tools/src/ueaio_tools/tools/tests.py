"""run_tests(): run automation tests in a cold headless editor and read the JSON report."""

from __future__ import annotations

from typing import Any

from .. import envelope, runner
from ..parsers import automation, editor_log
from ..profile import Profile
from .editor import STALE_HINT, run_editor


def run_tests(profile: Profile, filter: str | None = None, rendering: bool = False,
              smoke: bool = False) -> dict[str, Any]:
    tests_cfg = profile.data["tests"]
    if smoke and filter:
        return envelope.make(envelope.FAILED, "Pass either filter or smoke=true, not both.")
    default = tests_cfg["smokeFilter"] if smoke else tests_cfg["filter"]
    test_filter = (filter or default).strip()
    if not test_filter:
        key = "tests.smokeFilter" if smoke else "tests.filter"
        return envelope.make(envelope.FAILED, f"No test filter given and {key} is empty in the profile.")

    run_dir = runner.new_run_dir(profile.reports_dir, "qa")
    report_dir = run_dir / "automation"
    args = [
        f"-ExecCmds=Automation RunTests {test_filter}",
        "-TestExit=Automation Test Queue Empty",
        f"-ReportExportPath={report_dir}",
    ]
    run = run_editor(profile, run_dir, args, timeout_s=tests_cfg["timeoutSeconds"], rendering=rendering)
    report = automation.load(report_dir)
    artifacts = [profile.rel(run.log_path)]
    if report_dir.is_dir():
        artifacts.append(profile.rel(report_dir))

    common: dict[str, Any] = dict(
        warnings_count=run.parsed.warnings,
        artifacts=artifacts,
        duration_s=run.result.duration_s,
        log_path=profile.rel(run.log_path),
        filter=test_filter,
    )

    no_match = report is None and editor_log.find(run.text, r"No automation tests matched")
    if no_match or (report is not None and report.total == 0):
        return envelope.make(
            envelope.FAILED,
            f"No tests matched filter '{test_filter}'.",
            hint="Test names are case-sensitive prefixes. Check tests.filter in the profile, that the test "
                 "is inside WITH_DEV_AUTOMATION_TESTS, and that the editor target was rebuilt.",
            **common,
        )

    if report is None:
        hint = STALE_HINT if run.stale_binaries else None
        why = "timed out" if run.result.timed_out else f"exited with code {run.result.exit_code}"
        return envelope.make(
            envelope.FAILED,
            f"No automation report produced (editor {why}).",
            errors=run.parsed.errors,
            hint=hint,
            log_tail=runner.tail(run.text),
            **common,
        )

    failed = [t for t in report.tests if t.state not in automation.PASSING and t.state != "NotRun"]
    errors = [envelope.error(None, None, t.name, "; ".join(t.errors) or t.state) for t in failed]
    ok = not failed and not run.result.timed_out
    summary = (f"{report.succeeded}/{report.total} tests passed"
               + (f", {len(failed)} failed" if failed else "")
               + (f", {report.not_run} not run" if report.not_run else "")
               + f" (filter '{test_filter}')")
    return envelope.make(
        envelope.OK if ok else envelope.FAILED,
        summary,
        errors=errors,
        tests=[t.as_dict() for t in report.tests][:100],
        **common,
    )
