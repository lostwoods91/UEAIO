"""ueaio-tools MCP server: the only path from UEAIO agents to the engine (docs/05)."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer

from . import __version__, envelope
from .engine import EngineError
from .profile import Profile, ProfileError, load
from .tools import checkout as _checkout
from .tools import content as _content
from .tools import diff as _diff
from .tools import package as _package
from .tools import project as _project
from .tools.build import build as _build
from .tools.logs import log_excerpt as _log_excerpt
from .tools.python import run_python_in_editor as _run_python
from .tools.stub import python_api_stub as _python_api_stub
from .tools.tests import run_tests as _run_tests

INSTRUCTIONS = """\
Typed access to Unreal Engine for the target project described by .ueaio/project.json.
Use these tools instead of calling Build.bat, UnrealEditor*.exe, RunUAT.bat or UnrealBuildTool directly.
Every tool returns an envelope: status (ok | failed | locked | invalid_profile), summary, errors
[{file, line, code, message}], warnings_count, artifacts, duration_s, log_path. Full logs are saved
under the project's Reports/ folder; use log_excerpt to read more of a log instead of opening it.
If status is invalid_profile, run the ueaio:init skill.
"""

server = MCPServer(name="ueaio-tools", version=__version__, instructions=INSTRUCTIONS)


async def _with_profile(fn: Callable[..., dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        profile = load()
    except ProfileError as exc:
        return envelope.make(envelope.INVALID_PROFILE, str(exc))
    try:
        return await asyncio.to_thread(fn, profile, *args, **kwargs)
    except EngineError as exc:
        return envelope.make(envelope.FAILED, str(exc))


def _profile_info(profile: Profile) -> dict[str, Any]:
    return envelope.make(envelope.OK, f"Profile for {profile.name} is valid", profile=profile.summary())


@server.tool()
async def profile_info() -> dict[str, Any]:
    """Validate the target profile and return its resolved values (engine, targets, test filters, paths)."""
    return await _with_profile(_profile_info)


@server.tool()
async def build(target: str | None = None, config: str | None = None, platform: str | None = None,
                task_id: str | None = None) -> dict[str, Any]:
    """Compile a target with UnrealBuildTool.

    Defaults: the profile's editor target, buildConfigs.iterate and the first platform.
    Errors come back with file (relative to the project), line, compiler code and message.
    Building the editor target stops the warm editor first (it restarts on the next content call), and
    returns status "locked" while another task holds the editor lock. Pass your task_id if you hold it.
    """
    return await _with_profile(_build, target, config, platform, task_id)


@server.tool()
async def run_tests(filter: str | None = None, smoke: bool = False, rendering: bool = False) -> dict[str, Any]:
    """Run automation tests in a fresh headless editor.

    smoke=true runs the profile's fast smoke subset (tests.smokeFilter); use it after every task.
    With no arguments, runs every project test (tests.filter). Pass filter to run tests whose
    full name starts with that prefix; don't combine filter with smoke.
    Set rendering=true only for tests that need a GPU (screenshots, rendering checks).
    Build the editor target first after C++ changes.
    """
    return await _with_profile(_run_tests, filter, rendering, smoke)


@server.tool()
async def run_python_in_editor(script_path: str | None = None, code: str | None = None,
                               args: list[str] | None = None, mode: str | None = None,
                               rendering: bool = False, task_id: str | None = None) -> dict[str, Any]:
    """Run Python inside a headless editor with the `unreal` module available.

    Pass script_path (relative to the project root) or inline code, not both. print() output is
    returned in `output`; Python exceptions come back as errors; `saved_packages` lists what was written.
    Content changes must be saved explicitly by the script.
    Default mode "warm": a long-lived headless editor, under a second per call after its first start
    (when the profile has editor.warm). mode="commandlet" / "editor" run a fresh editor per call (tens of
    seconds); rendering=true (GPU, for captures) needs mode="editor".
    Pass task_id when the script changes content: it takes the editor lock for your task. If another task
    holds the lock, the call returns status "locked" without running.
    """
    return await _with_profile(_run_python, script_path, code, args, mode, rendering, task_id)


@server.tool()
async def query_assets(path: str | None = None, class_name: str | None = None,
                       tags: dict[str, str] | None = None, dependencies: bool = False,
                       limit: int = 200) -> dict[str, Any]:
    """List assets from the Asset Registry: under path (default: the profile's content roots), optionally
    of one class (short name like "StaticMesh" or "/Script/Engine.StaticMesh"), with asset tags containing
    the given values, and with their package dependencies. Use it before creating content, to reuse what exists.
    """
    return await _with_profile(_content.query_assets, path, class_name, tags, dependencies, limit)


@server.tool()
async def validate_assets(paths: list[str] | None = None, limit: int = 1000) -> dict[str, Any]:
    """Run data validation (engine validators + the project's validators in its editor module) on assets.

    paths: folders (recursive) or packages like /Game/Maps/L_Arena. Default: content roots minus
    read-only roots. Fails if any asset is invalid; errors name the asset and the validator's message.
    Run it on everything you saved before reporting a content task done.
    """
    return await _with_profile(_content.validate_assets, paths, limit)


@server.tool()
async def capture_screenshot(spec_path: str, update_baseline: bool = False, tolerance: float = 2.0) -> dict[str, Any]:
    """Render screenshots of a map from fixed camera bookmarks (a fresh rendering editor, about a minute).

    spec_path: JSON in the project, e.g. Specs/screenshots/<name>.json:
      {"map": "/Game/Maps/L_X", "resolution": [1280, 720], "exposure": {"bias": 0},
       "bookmarks": [{"name": "overview", "location": [x, y, z], "rotation": [pitch, yaw, roll]}]}
    Each image is checked: right size, not blank, and within `tolerance` of the baseline in
    Specs/screenshots/baselines/<spec name>/ if one exists. update_baseline=true stores this run as the
    baseline (only when the checks pass). Open the PNGs (Read) to look at them.
    """
    return await _with_profile(_content.capture_screenshot, spec_path, update_baseline, tolerance)


@server.tool()
async def editor_status() -> dict[str, Any]:
    """Whether the warm editor is running, and who holds the editor lock."""
    return await _with_profile(_content.editor_status)


@server.tool()
async def editor_restart() -> dict[str, Any]:
    """Stop the warm editor and clear the editor lock. The next content call starts a fresh editor."""
    return await _with_profile(_content.editor_restart)


@server.tool()
async def release_editor_lock(task_id: str) -> dict[str, Any]:
    """Release the editor lock held by your task (also released automatically when your task ends)."""
    return await _with_profile(_content.release_editor_lock, task_id)


@server.tool()
async def checkout_content(packages: list[str], task_id: str) -> dict[str, Any]:
    """Make existing content packages writable before your script changes them (takes the Git LFS lock
    when the project locks content; new packages need nothing). Also takes the editor lock for task_id.
    packages: package paths like /Game/Maps/L_Arena.
    """
    return await _with_profile(_checkout.checkout_content, packages, task_id)


@server.tool()
async def package(platform: str | None = None, config: str | None = None, task_id: str | None = None) -> dict[str, Any]:
    """Build, cook, stage, pak and archive the game (RunUAT BuildCookRun) into Saved/UEAIO/Packages/<platform>-<config>.

    Defaults: the first platform and buildConfigs.iterate. Stops the warm editor first; returns "locked" while
    another task holds the editor lock. Only maps in the packaging settings (MapsToCook) and the default maps
    are cooked. Returns build_path (the game exe) for run_packaged_tests and launch_test.
    """
    return await _with_profile(_package.package, platform, config, task_id)


@server.tool()
async def run_packaged_tests(filter: str | None = None, build_path: str | None = None) -> dict[str, Any]:
    """Run automation tests inside the packaged game (default filter: tests.functionalFilter).

    Only tests flagged EAutomationTestFlags::ClientContext exist in a packaged build. Uses the latest package
    unless build_path is given. Results come from the automation report (the game exits 0 even on failures).
    """
    return await _with_profile(_package.run_packaged_tests, filter, build_path)


@server.tool()
async def launch_test(seconds: int | None = None, build_path: str | None = None) -> dict[str, Any]:
    """Start the packaged game on its default map for `seconds` (default tests.launchTestSeconds) and check
    it loads a map and doesn't log fatal errors, assertions, ensures or crashes."""
    return await _with_profile(_package.launch_test, seconds, build_path)


@server.tool()
async def register_module(name: str, module_type: str, adr: str, owner: str = "gameplay-cpp") -> dict[str, Any]:
    """Register a new C++ module: adds it to the .uproject, to the targets' ExtraModuleNames, and
    Source/<name>/** to the owner agent's write scope. Refused unless `adr` (ADR-nnnn) is accepted.
    module_type: Runtime | Editor | UncookedOnly | DeveloperTool. Write the module's files afterwards.
    """
    return await _with_profile(_project.register_module, name, module_type, adr, owner)


@server.tool()
async def enable_plugin(name: str, adr: str) -> dict[str, Any]:
    """Enable an engine or project plugin in the .uproject. Refused unless `adr` (ADR-nnnn) is accepted."""
    return await _with_profile(_project.enable_plugin, name, adr)


@server.tool()
async def python_api_stub(regenerate: bool = False) -> dict[str, Any]:
    """Make sure Intermediate/PythonStub/unreal.py exists (the full `unreal` Python API, ~30 MB) and return its path.

    Grep it for '^class <Name>(' before writing editor Python, instead of guessing APIs.
    Generation takes a few minutes; pass regenerate=true after engine or plugin changes.
    """
    return await _with_profile(_python_api_stub, regenerate)


@server.tool()
async def log_excerpt(log_path: str, pattern: str | None = None, max_lines: int = 200) -> dict[str, Any]:
    """Return lines from a saved log under the project: lines matching the regex pattern, or the tail."""
    return await _with_profile(_log_excerpt, log_path, pattern, max_lines)


@server.tool()
async def git_diff(slug: str, base: str = "HEAD", paths: list[str] | None = None,
                   include_reports: bool = False) -> dict[str, Any]:
    """Write the uncommitted changes (tracked and new files, against base) as one unified diff to
    Reports/reviews/<date>-<slug>.diff for the diff review, and list the changed files with line counts.
    paths limits it to pathspecs; the reports folder is left out unless include_reports. Read-only on git.
    """
    return await _with_profile(_diff.git_diff, slug, base, paths, include_reports)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
