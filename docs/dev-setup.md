# Development setup

How to work on UEAIO itself and try it on a target project.

## Requirements

- Windows 11, Unreal Engine 5.8 (launcher or source build), Visual Studio 2022 Build Tools.
- Python 3.11+ and [uv](https://docs.astral.sh/uv/). `uv` must be on `PATH`: Claude Code starts the `ueaio-tools` MCP server with `uv run` (see `.mcp.json`). If uv was installed with `pip install --user uv`, add `%APPDATA%\Python\Python3xx\Scripts` to `PATH`.
- Git with LFS for target projects.

## Layout

```text
.claude-plugin/plugin.json      plugin manifest
.claude-plugin/marketplace.json local marketplace (install from this folder)
.mcp.json                       registers ueaio-tools (uv run --project mcp/ueaio-tools)
agents/                         gameplay-cpp, qa-testing, build-integration (phase 3), architect-reviewer (phase 4)
skills/orchestrate/             the orchestrator's request workflow
skills/init/                    ueaio:init skill + scripts/ueaio_init.py (stdlib only)
skills/ue-build, ue-testing/    how agents use build / run_tests
skills/unreal-python/           proven content recipes (phase 2)
rules/                          build and testing rules
hooks/                          hooks.json + ueaio_hook.py (enforcement, stdlib only)
mcp/ueaio-tools/                MCP server (Python, uv project)
evals/architect-reviewer/       reviewer fixtures (bad plan, good plan, bad diff) + run_eval.py
templates/                      profile schema + template, task/report/ADR templates, editor module skeleton
                                (with <EditorModule>Library Python helpers) and optional extras (editor-module-extras/statetree)
```

## Running UEAIO on a project

From the target project's folder:

```bash
claude --plugin-dir D:/Dev/UEAIO
```

Then run `/ueaio:init` once. After that, ask for builds and tests in plain language; the session uses the `ueaio-tools` MCP tools (`profile_info`, `build`, `run_tests`, `run_python_in_editor`, `log_excerpt`).

## Tests

```bash
cd mcp/ueaio-tools
uv run pytest
```

Unit tests need no engine: parsers run against saved logs in `tests/fixtures/`, profile and init-script tests use temp folders.

Integration tests run against an onboarded project:

```bash
UEAIO_PILOT=D:/Dev/UEAIOPilot uv run pytest -m engine
```

## Implementation notes (phases 0–3)

- **MCP SDK**: `mcp` 2.x, where `FastMCP` is now `mcp.server.mcpserver.MCPServer`.
- **Profile discovery** uses `UEAIO_PROJECT_DIR`, then `CLAUDE_PROJECT_DIR`, then the working directory, and walks up to `.ueaio/project.json`.
- **Stale UBT makefiles**: UBT can reuse its cached makefile and miss source files added or removed just before a build. `build` keeps a fingerprint of source file names in `.ueaio/cache/` and passes `-NoUBTMakefiles` when the set changed. Target projects should git-ignore `.ueaio/cache/`.
- **Automation runs** use `-ExecCmds="Automation RunTests <filter>"` with `-TestExit="Automation Test Queue Empty"` and read `index.json` from `-ReportExportPath`.
- **Python output**: only `LogPython` lines printed after the commandlet's "Running Python script" marker are returned, so engine start-up scripts don't pollute `output`.
- **run_python_in_editor modes** (phase 2): `commandlet` (default) or `editor` (full headless editor via `-ExecutePythonScript`, wrapped so it always quits); `rendering=true` drops `-nullrhi`. Saved packages are parsed from `LogSavePackage: Moving output files for package:` lines.
- **Hook input identifies subagents** (verified phase 3): `agent_type` is present for subagent tool calls and absent for the main session; see docs/06.
- **Agent dispatch hook input** (verified phase 4): `tool_name` is `Agent`, with `tool_input.subagent_type` (`ueaio:<name>`) and `tool_input.prompt`; `require-adr-approval` reads the task id from the prompt.
- **Reviewer evals**: `python evals/architect-reviewer/run_eval.py <fixture> --project <UE project> [--config-dir <dir>]` runs a headless `claude -p` that dispatches the reviewer on the fixture and scores its VERDICT and VIOLATIONS against `expected.json` (regexes per planted defect).
- **Template updates**: `ueaio_init.py refresh-templates <project>` replaces `.ueaio/templates/*` (plugin-owned) after the plugin's templates change.
- Hooks run with `python` from `PATH` (3.11+).
