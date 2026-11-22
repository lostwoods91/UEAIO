"""package / run_packaged_tests / launch_test (docs/05): packaged builds and tests that run inside them.

- package: RunUAT BuildCookRun (build, cook, stage, pak, archive) into Saved/UEAIO/Packages/<platform>-<config>.
  It also builds the editor DLLs the cook needs, so the warm editor is stopped first.
- run_packaged_tests: the packaged game runs `Automation RunTests <filter>` and writes the same index.json
  as the editor runner. The game exits 0 even when tests fail, so results come from the report only.
  Only tests flagged for game context (EAutomationTestFlags::ClientContext) exist in a packaged build,
  and only maps listed in the packaging settings (MapsToCook) or the default maps are cooked.
- launch_test: start the packaged game on its default map, wait, and scan the log for crashes.
  A Shipping game writes no log (logging is compiled out, and an installed engine can't build the unique
  build environment `bUseLoggingInShipping` needs), so for Shipping it only checks that the game is still
  running at the end and left no new crash report; the map is proved in a non-Shipping package.
- package() writes ueaio-package.json next to the package (commit, dirty paths, config, version, cook
  warnings) so release_check can tell whether a package matches the current commit.
- run_packaged_tests writes ueaio-run.json in its run folder (the package's commit and config, the filter,
  rendering, each test's state) so release_check can find the play-through tests' latest packaged run.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import engine, envelope, ini, lock, runner, warm
from ..parsers import automation, editor_log, uat
from ..profile import Profile

PACKAGE_TIMEOUT_S = 3 * 60 * 60
RUN_RECORD = "ueaio-run.json"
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


MANIFEST = "ueaio-package.json"
# What a package is built from: a change here after packaging makes the package stale.
BUILT_FROM = ("Source", "Config", "Content", "Plugins")
GENERAL_SETTINGS = "/Script/EngineSettings.GeneralProjectSettings"


def project_version(profile: Profile) -> str | None:
    return ini.value(profile.root / "Config" / "DefaultGame.ini", GENERAL_SETTINGS, "ProjectVersion")


def git_state(profile: Profile) -> tuple[str | None, list[str]]:
    """(HEAD commit or None, changed paths under what the package is built from and the .uproject)."""
    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=profile.root, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", check=False)
    head = git("rev-parse", "HEAD")
    if head.returncode != 0:
        return None, []
    status = git("status", "--porcelain", "-z", "--untracked-files=all", "--", *BUILT_FROM, profile.uproject.name)
    dirty = [e[3:] for e in status.stdout.split("\0") if len(e) > 3]
    return head.stdout.strip(), dirty


def write_manifest(profile: Profile, folder: Path, platform: str, config: str, exe: Path,
                   warnings: int, warning_lines: list[str], size_mb: int | None) -> Path:
    head, dirty = git_state(profile)
    data = {"platform": platform, "config": config, "commit": head, "dirty": dirty,
            "version": project_version(profile), "exe": exe.relative_to(folder).as_posix(),
            "packaged_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "size_mb": size_mb, "cook_warnings": warnings, "cook_warning_lines": warning_lines}
    path = folder / MANIFEST
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def read_manifest(folder: Path) -> dict[str, Any] | None:
    try:
        return json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def exe_manifest(exe: Path) -> dict[str, Any] | None:
    """The manifest of the package a game exe belongs to, if package() wrote one."""
    for folder in (exe.parent, exe.parent.parent):
        m = read_manifest(folder)
        if m:
            return m
    return None


def exe_config(exe: Path) -> str | None:
    """The build configuration of a packaged game, from its manifest or its binaries' names."""
    m = exe_manifest(exe)
    if m and m.get("config"):
        return str(m["config"])
    for cfg in ("Shipping", "Test", "DebugGame"):
        if exe.stem.endswith(f"-{cfg}") or any(exe.parent.glob(f"*/Binaries/*/*-{cfg}.exe")):
            return cfg
    return None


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
    size_mb = round(_folder_size(out_dir) / 2**20) if ok else None
    manifest = write_manifest(profile, out_dir, platform, config, exe, parsed.warnings, parsed.warning_lines,
                              size_mb) if ok and exe is not None else None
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
        build_path=profile.rel(exe) if exe else None, config=config,
        size_mb=size_mb, cook_warnings=parsed.warning_lines or None,
        manifest=profile.rel(manifest) if manifest else None,
        warm_editor_stopped=stopped or None,
        log_tail=None if ok or parsed.errors else runner.tail(text),
        hint=None if ok else ("Linker 'cannot open file' errors mean an editor is still running with the project "
                              "loaded." if "LNK1104" in text else None),
    )


def _resolve_exe(profile: Profile, build_path: str | None,
                 config: str | None = None) -> tuple[Path | None, str | None]:
    if build_path:
        try:
            p = profile.resolve_in_project(build_path)
        except ValueError as exc:
            return None, str(exc)
        if p.is_dir():
            p = find_exe(profile, p) or p
        return (p, None) if p.is_file() else (None, f"No packaged game at {build_path}")
    platform, config = profile.data["platforms"][0], config or profile.data["buildConfigs"]["iterate"]
    exe = find_exe(profile, package_dir(profile, platform, config), platform, config)
    if exe is None:
        arg = "" if config == profile.data["buildConfigs"]["iterate"] else f"config={config}"
        return None, f"No package found in {profile.rel(package_dir(profile, platform, config))}; run package({arg}) first."
    return exe, None


def _game_cmd(exe: Path, log_path: Path, extra: list[str], rendering: bool = False) -> list[str]:
    # -RenderOffscreen: a real GPU renderer with no window on the desktop, so a person using the machine can't
    # steal focus from or move the mouse over real-input tests (they failed at random in a visible window)
    display = ["-RenderOffscreen", "-ResX=1280", "-ResY=720"] if rendering else ["-nullrhi"]
    return [str(exe), *extra, "-unattended", *display, "-nosound", "-nosplash", "-log", f"-abslog={log_path}"]


def crash_dirs(profile: Profile, exe: Path) -> list[Path]:
    """Where the packaged game writes crash reports: next to the package, or the user folder (Shipping)."""
    project = profile.uproject.stem
    dirs = [exe.parent / project / "Saved" / "Crashes"]
    if local := os.environ.get("LOCALAPPDATA"):
        dirs.append(Path(local) / project / "Saved" / "Crashes")
    return dirs


def _crash_reports(dirs: list[Path], since: float) -> list[Path]:
    return [d for folder in dirs if folder.is_dir() for d in folder.iterdir() if d.stat().st_mtime >= since]


def _criticals(text: str) -> list[dict[str, Any]]:
    lines = [line.strip() for line in text.splitlines() if CRITICAL.search(line)]
    return [envelope.error(None, None, "CRITICAL", line) for line in lines[:10]]


def run_packaged_tests(profile: Profile, filter: str | None = None, build_path: str | None = None,
                       rendering: bool = False, config: str | None = None) -> dict[str, Any]:
    test_filter = (filter or profile.data["tests"]["functionalFilter"]).strip()
    exe, problem = _resolve_exe(profile, build_path, config)
    if exe is None:
        return envelope.make(envelope.FAILED, problem or "No packaged game")
    built = exe_config(exe)
    if built in ("Shipping", "Test"):
        return envelope.make(envelope.FAILED, f"{profile.rel(exe)} is a {built} build: automation tests are compiled "
                             "out of it. Run the packaged tests in a Development package.",
                             errors=[envelope.error(None, None, "NO_AUTOMATION", profile.rel(exe))])
    run_dir = runner.new_run_dir(profile.reports_dir, "packaged-tests")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report_dir = run_dir / "automation"
    log_path = run_dir / "game.log"
    cmd = _game_cmd(exe, log_path, [f"-ExecCmds=Automation RunTests {test_filter}",
                                    "-TestExit=Automation Test Queue Empty", f"-ReportExportPath={report_dir}"],
                    rendering)
    res = runner.run(cmd, run_dir / "stdout.log", cwd=exe.parent, timeout_s=profile.data["tests"]["timeoutSeconds"])
    text = runner.read_text(log_path)
    report = automation.load(report_dir)
    manifest = exe_manifest(exe) or {}
    _write_run_record(run_dir, {
        "filter": test_filter, "build_path": profile.rel(exe), "config": built or manifest.get("config"),
        "commit": manifest.get("commit"), "dirty": manifest.get("dirty") or [], "rendering": rendering,
        "ran_at": started, "timed_out": res.timed_out,
        "tests": [t.as_dict() for t in report.tests] if report else []})
    index = report_dir / "index.json"
    common: dict[str, Any] = dict(artifacts=[profile.rel(log_path)] + ([profile.rel(index)] if index.is_file() else []),
                                  duration_s=res.duration_s, log_path=profile.rel(log_path), filter=test_filter,
                                  build_path=profile.rel(exe), rendering=rendering,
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


def _write_run_record(run_dir: Path, record: dict[str, Any]) -> None:
    (run_dir / RUN_RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def packaged_test_runs(profile: Profile) -> list[tuple[Path, dict[str, Any]]]:
    """(run folder, ueaio-run.json) for every recorded packaged test run, newest first."""
    runs = []
    for path in (profile.reports_dir / "packaged-tests").glob(f"*/{RUN_RECORD}"):
        try:
            runs.append((path.parent, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return sorted(runs, key=lambda r: (str(r[1].get("ran_at") or ""), r[0].name), reverse=True)


def _map_package(map: str) -> str | None:
    """'/Game/Maps/L_X' or '/Game/Maps/L_X.L_X' -> '/Game/Maps/L_X'; anything that isn't a long package path -> None."""
    path = map.strip().split(".")[0]
    return path if re.fullmatch(r"/[A-Za-z0-9_]+(/[A-Za-z0-9_]+)+", path) else None


def launch_test(profile: Profile, seconds: int | None = None, build_path: str | None = None,
                map: str | None = None, rendering: bool = False, config: str | None = None) -> dict[str, Any]:
    seconds = seconds or profile.data["tests"]["launchTestSeconds"]
    wanted = None
    if map:
        wanted = _map_package(map)
        if wanted is None:
            return envelope.make(envelope.FAILED, f"map must be a package path like /Game/Maps/L_Name, got '{map}'",
                                 errors=[envelope.error(None, None, "BAD_MAP", map)])
    exe, problem = _resolve_exe(profile, build_path, config)
    if exe is None:
        return envelope.make(envelope.FAILED, problem or "No packaged game")
    shipping = exe_config(exe) == "Shipping"
    run_dir = runner.new_run_dir(profile.reports_dir, "launch-test")
    log_path = run_dir / "game.log"
    dirs = crash_dirs(profile, exe)
    started_at = time.time() - 1
    start = time.monotonic()
    with (run_dir / "stdout.log").open("w", encoding="utf-8") as out:
        proc = subprocess.Popen(_game_cmd(exe, log_path, [wanted] if wanted else [], rendering), cwd=exe.parent,
                                stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            code = proc.wait(timeout=seconds)
            still_running = False
        except subprocess.TimeoutExpired:
            code, still_running = None, True
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
            proc.wait()
    crashes = _crash_reports(dirs, started_at)
    if shipping:
        return _shipping_result(profile, exe, seconds, wanted, still_running, code, crashes, start)
    text = runner.read_text(log_path)
    errors = _criticals(text) + [envelope.error(None, None, "CRASH_REPORT", str(c)) for c in crashes]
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
                         rendering=rendering, log_tail=None if ok else runner.tail(text))


def _shipping_result(profile: Profile, exe: Path, seconds: int, wanted: str | None, still_running: bool,
                     code: int | None, crashes: list[Path], start: float) -> dict[str, Any]:
    """A Shipping game writes no log: pass when it was still running at the end and left no crash report."""
    errors = [envelope.error(None, None, "CRASH_REPORT", str(c)) for c in crashes]
    if not still_running:
        errors.append(envelope.error(None, None, "EXITED_EARLY", f"exit code {code} before {seconds} s"))
    ok = not errors
    if ok:
        summary = f"Shipping game ran {seconds} s without crashing"
    elif crashes:
        summary = "Shipping game crashed (crash report written)"
    else:
        summary = f"Shipping game exited after {round(time.monotonic() - start)} s with code {code}"
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors,
                         duration_s=time.monotonic() - start, build_path=profile.rel(exe), map=wanted,
                         config="Shipping", log_checked=False, map_verified=False,
                         note=("Shipping builds write no log on an installed engine, so the map and log were not "
                               "checked; prove them in a non-Shipping package built from the same commit."))
