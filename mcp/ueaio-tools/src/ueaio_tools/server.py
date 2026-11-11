"""ueaio-tools MCP server: the only path from UEAIO agents to the engine (docs/05)."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer

from . import __version__, envelope
from .engine import EngineError
from .profile import Profile, ProfileError, load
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
async def build(target: str | None = None, config: str | None = None, platform: str | None = None) -> dict[str, Any]:
    """Compile a target with UnrealBuildTool.

    Defaults: the profile's editor target, buildConfigs.iterate and the first platform.
    Errors come back with file (relative to the project), line, compiler code and message.
    Close any running editor with Live Coding before building the editor target.
    """
    return await _with_profile(_build, target, config, platform)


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
                               args: list[str] | None = None, mode: str = "commandlet",
                               rendering: bool = False) -> dict[str, Any]:
    """Run Python inside a headless editor with the `unreal` module available.

    Pass script_path (relative to the project root) or inline code, not both. print() output is
    returned in `output`; Python exceptions come back as errors. Runs cold (a fresh editor per call,
    tens of seconds). Content changes must be saved explicitly by the script.
    mode="commandlet" (default) is fastest; mode="editor" starts the full editor headless, for scripts
    that need editor-only start-up. rendering=true keeps a real RHI (GPU) instead of -nullrhi, for
    scripts that render (scene captures, screenshots).
    """
    return await _with_profile(_run_python, script_path, code, args, mode, rendering)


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


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
