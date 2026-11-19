"""package / run_packaged_tests / launch_test (docs/05): packaged builds and tests that run inside them.

- package: RunUAT BuildCookRun (build, cook, stage, pak, archive) into Saved/UEAIO/Packages/<platform>-<config>.
  It also builds the editor DLLs the cook needs, so the warm editor is stopped first.
- run_packaged_tests: the packaged game runs `Automation RunTests <filter>` and writes the same index.json
  as the editor runner. The game exits 0 even when tests fail, so results come from the report only.
  Only tests flagged for game context (EAutomationTestFlags::ClientContext) exist in a packaged build,
  and only maps listed in the packaging settings (MapsToCook) or the default maps are cooked.
- launch_test: start the packaged game on its default map, wait, and scan the log for crashes.
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any

from .. import engine, envelope, lock, runner, warm
from ..parsers import automation, editor_log, uat
from ..profile import Profile

PACKAGE_TIMEOUT_S = 3 * 60 * 60
CRITICAL = re.compile(r"(Fatal error|Assertion failed|Ensure condition failed|Unhandled Exception|=== Critical error ===)",
                      re.IGNORECASE)


def package_dir(profile: Profile, platform: str, config: str) -> Path:
    return profile.root / "Saved" / "UEAIO" / "Packages" / f"{platform}-{config}"


def find_exe(profile: Profile, folder: Path, platform: str = "Win64", config: str = "Development") -> Path | None:
    game = profile.data["targets"]["game"]
    for name in (f"{game}.exe", f"{game}-{platform}-{config}.exe"):
        if (folder / name).is_file():
            return folder / name
    exes = sorted(folder.glob(f"{game}*.exe"))
    return exes[0] if exes else None


def _folder_size(folder: Path) -> int:
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())


def package(profile: Profile, platform: str | None = None, config: str | None = None,
            task_id: str | None = None) -> dict[str, Any]:
    d = profile.data
    platform = platform or d["platforms"][0]
    config = config or d["buildConfigs"]["iterate"]
    holder = lock.holder_other_than(profile, task_id)
    if holder is not None:
        return envelope.make(envelope.LOCKED, f"LOCKED by {lock.describe(holder)}: can't package while another task "
                             "is changing content.", lock=holder)
    stopped = warm.stop(profile)

    out_dir = package_dir(profile, platform, config)
    run_dir = runner.new_run_dir(profile.reports_dir, "package")
    cmd = [str(engine.run_uat(profile)), "BuildCookRun", f"-project={profile.uproject}", f"-platform={platform}",
           f"-clientconfig={config}", "-build", "-cook", "-stage", "-pak", "-archive",
           f"-archivedirectory={out_dir}", "-unattended", "-utf8output", "-nop4"]
    res = runner.run(cmd, run_dir / "package.log", cwd=profile.root, timeout_s=PACKAGE_TIMEOUT_S)
    text = runner.read_text(res.log_path)
    parsed = uat.parse(text)
    for e in parsed.errors:
        if e["file"]:
            e["file"] = profile.rel(e["file"])
    exe = find_exe(profile, out_dir / platform if (out_dir / platform).is_dir() else out_dir, platform, config) \
        or find_exe(profile, out_dir, platform, config)
    ok = res.exit_code == 0 and not res.timed_out and exe is not None
    if ok:
        summary = f"Packaged {platform} {config} in {parsed.duration_s or round(res.duration_s)} s: {profile.rel(exe)}"
    elif res.timed_out:
        summary = f"Packaging timed out after {PACKAGE_TIMEOUT_S // 60} min"
    else:
        where = f" during {parsed.stage}" if parsed.stage else ""
        summary = f"Packaging failed{where}: {len(parsed.errors)} error(s)" + (f" ({parsed.exit_reason})" if parsed.exit_reason else "")
    return envelope.make(
        envelope.OK if ok else envelope.FAILED, summary,
        errors=parsed.errors, warnings_count=parsed.warnings, artifacts=[profile.rel(res.log_path)],
        duration_s=res.duration_s, log_path=profile.rel(res.log_path),
        build_path=profile.rel(exe) if exe else None,
        size_mb=round(_folder_size(out_dir) / 2**20) if ok else None,
        warm_editor_stopped=stopped or None,
        log_tail=None if ok or parsed.errors else runner.tail(text),
        hint=None if ok else ("Linker 'cannot open file' errors mean an editor is still running with the project "
                              "loaded." if "LNK1104" in text else None),
    )


def _resolve_exe(profile: Profile, build_path: str | None) -> tuple[Path | None, str | None]:
    if build_path:
        try:
            p = profile.resolve_in_project(build_path)
        except ValueError as exc:
            return None, str(exc)
        if p.is_dir():
            p = find_exe(profile, p) or p
        return (p, None) if p.is_file() else (None, f"No packaged game at {build_path}")
    platform, config = profile.data["platforms"][0], profile.data["buildConfigs"]["iterate"]
    exe = find_exe(profile, package_dir(profile, platform, config), platform, config)
    if exe is None:
        return None, f"No package found in {profile.rel(package_dir(profile, platform, config))}; run package() first."
    return exe, None


def _game_cmd(exe: Path, log_path: Path, extra: list[str]) -> list[str]:
    return [str(exe), *extra, "-unattended", "-nullrhi", "-nosound", "-nosplash", "-log", f"-abslog={log_path}"]


def _criticals(text: str) -> list[dict[str, Any]]:
    lines = [line.strip() for line in text.splitlines() if CRITICAL.search(line)]
    return [envelope.error(None, None, "CRITICAL", line) for line in lines[:10]]


def run_packaged_tests(profile: Profile, filter: str | None = None, build_path: str | None = None) -> dict[str, Any]:
    test_filter = (filter or profile.data["tests"]["functionalFilter"]).strip()
    exe, problem = _resolve_exe(profile, build_path)
    if exe is None:
        return envelope.make(envelope.FAILED, problem or "No packaged game")
    run_dir = runner.new_run_dir(profile.reports_dir, "packaged-tests")
    report_dir = run_dir / "automation"
    log_path = run_dir / "game.log"
    cmd = _game_cmd(exe, log_path, [f"-ExecCmds=Automation RunTests {test_filter}",
                                    "-TestExit=Automation Test Queue Empty", f"-ReportExportPath={report_dir}"])
    res = runner.run(cmd, run_dir / "stdout.log", cwd=exe.parent, timeout_s=profile.data["tests"]["timeoutSeconds"])
    text = runner.read_text(log_path)
    report = automation.load(report_dir)
    index = report_dir / "index.json"
    common: dict[str, Any] = dict(artifacts=[profile.rel(log_path)] + ([profile.rel(index)] if index.is_file() else []),
                                  duration_s=res.duration_s, log_path=profile.rel(log_path), filter=test_filter,
                                  build_path=profile.rel(exe),
                                  report_path=profile.rel(index) if index.is_file() else None,
                                  note=("The game log's 'Failed to load test report html template' error is expected in "
                                        "packaged builds: only the HTML view is missing; report_path has the results.")
                                  if index.is_file() else None)
    if report is None or report.total == 0:
        no_match = editor_log.find(text, r"No automation tests matched")
        return envelope.make(
            envelope.FAILED,
            f"No tests matched filter '{test_filter}' in the packaged build." if no_match
            else f"No automation report from the packaged game ({'timed out' if res.timed_out else f'exit code {res.exit_code}'}).",
            errors=_criticals(text),
            hint=("Only tests flagged EAutomationTestFlags::ClientContext exist in a packaged build; check the flags, "
                  "the filter, and that the package was rebuilt after adding the test.") if no_match else None,
            log_tail=None if no_match else runner.tail(text), **common)
    failed = [t for t in report.tests if t.state not in automation.PASSING and t.state != "NotRun"]
    errors = [envelope.error(None, None, t.name, "; ".join(t.errors) or t.state) for t in failed] + _criticals(text)
    ok = not failed and not res.timed_out
    summary = (f"{report.succeeded}/{report.total} packaged tests passed" + (f", {len(failed)} failed" if failed else "")
               + f" (filter '{test_filter}')")
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors,
                         tests=[t.as_dict() for t in report.tests][:100], **common)


def _map_package(map: str) -> str | None:
    """'/Game/Maps/L_X' or '/Game/Maps/L_X.L_X' -> '/Game/Maps/L_X'; anything that isn't a long package path -> None."""
    path = map.strip().split(".")[0]
    return path if re.fullmatch(r"/[A-Za-z0-9_]+(/[A-Za-z0-9_]+)+", path) else None


def launch_test(profile: Profile, seconds: int | None = None, build_path: str | None = None,
                map: str | None = None) -> dict[str, Any]:
    seconds = seconds or profile.data["tests"]["launchTestSeconds"]
    wanted = None
    if map:
        wanted = _map_package(map)
        if wanted is None:
            return envelope.make(envelope.FAILED, f"map must be a package path like /Game/Maps/L_Name, got '{map}'",
                                 errors=[envelope.error(None, None, "BAD_MAP", map)])
    exe, problem = _resolve_exe(profile, build_path)
    if exe is None:
        return envelope.make(envelope.FAILED, problem or "No packaged game")
    run_dir = runner.new_run_dir(profile.reports_dir, "launch-test")
    log_path = run_dir / "game.log"
    start = time.monotonic()
    with (run_dir / "stdout.log").open("w", encoding="utf-8") as out:
        proc = subprocess.Popen(_game_cmd(exe, log_path, [wanted] if wanted else []), cwd=exe.parent,
                                stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            code = proc.wait(timeout=seconds)
            still_running = False
        except subprocess.TimeoutExpired:
            code, still_running = None, True
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
            proc.wait()
    text = runner.read_text(log_path)
    errors = _criticals(text)
    loaded = re.findall(r"LoadMap Load map complete (\S+)", text)
    wrong_map = bool(wanted and loaded and not any(m.lower() == wanted.lower() for m in loaded))
    if wrong_map:  # a map missing from the package makes the game fall back to its default map
        errors = errors + [envelope.error(None, None, "WRONG_MAP",
                                          f"asked for {wanted}, loaded {', '.join(loaded)}; is it in +MapsToCook?")]
    ok = not errors and (still_running or code == 0) and bool(loaded)
    if ok:
        summary = f"Game ran {seconds} s without crashing (map {loaded[-1]})"
    elif wrong_map:
        summary = f"The game loaded {loaded[-1]} instead of {wanted}"
    elif errors:
        summary = f"Game logged {len(errors)} critical error(s)"
    elif not loaded:
        summary = "The game never finished loading a map"
    else:
        summary = f"Game exited early with code {code}"
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors,
                         artifacts=[profile.rel(log_path)], duration_s=time.monotonic() - start,
                         log_path=profile.rel(log_path), build_path=profile.rel(exe), map=wanted, loaded_maps=loaded,
                         log_tail=None if ok else runner.tail(text))
