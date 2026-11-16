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
agents/                         gameplay-cpp, qa-testing, build-integration (phase 3), architect-reviewer (phase 4),
                                editor-automation (phase 5)
skills/orchestrate/             the orchestrator's request workflow
skills/init/                    ueaio:init skill + scripts/ueaio_init.py (stdlib only)
skills/ue-build, ue-testing/    how agents use build / run_tests
skills/unreal-python/           proven content recipes (phase 2)
rules/                          build and testing rules
hooks/                          hooks.json + ueaio_hook.py (enforcement, stdlib only)
mcp/ueaio-tools/                MCP server (Python, uv project); editor_scripts/ run inside the editor
                                (warm server + boot hook, query/validate/capture scripts)
evals/architect-reviewer/       reviewer fixtures (bad plan, good plan, bad diff) + run_eval.py
templates/                      profile schema + template, task/report/ADR templates, editor module skeleton
                                (with <EditorModule>Library Python helpers) and extras (editor-module-extras/validators, statetree)
```

## Running UEAIO on a project

From the target project's folder:

```bash
claude --plugin-dir D:/Dev/UEAIO
```

Then run `/ueaio:init` once. After that, ask for builds and tests in plain language; the session uses the `ueaio-tools` MCP tools (`profile_info`, `build`, `run_tests`, `run_python_in_editor`, `log_excerpt`).

**Watching headless pilot runs:** this repository's `.claude/launch.json` has a `ueaio-watch` preview for the Claude desktop app. It assumes the pilot is cloned next to UEAIO (`../UEAIOPilot`) and that headless runs use `CLAUDE_CONFIG_DIR=~/.claude-ueaio-test`; change those two arguments if your setup differs.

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
- **Template updates**: `ueaio_init.py refresh-templates <project>` replaces `.ueaio/templates/*` (plugin-owned) after the plugin's templates change, and updates the UEAIO block in `.gitignore`.
- **Warm editor** (phase 5): `warm.py` starts `UnrealEditor-Cmd -nullrhi` with `UE_PYTHONPATH=editor_scripts/warm_boot` and `UEAIO_WARM_CONFIG`; `init_unreal.py` there starts `warm_server.py` (localhost TCP, token, Slate post-tick). State in `<project>/.ueaio/cache/editor/`. `-ExecutePythonScript` quits the editor after the script, so it can't host the server. Each call's editor-log segment ends at a `UEAIO_EXEC_END <id>` marker.
- **Editor lock**: `lock.py`, `.ueaio/editor.lock`; the `require-report` hook deletes it when the holding task's agent stops.
- **Content tools** (`tools/content.py`) write a payload JSON, run an `editor_scripts/*.py` (warm, or a cold rendering editor for screenshots) and read the result JSON it writes. Image checks use Pillow.
- **LFS lockable files are read-only** in the working copy; `checkout_content` makes packages writable (`git lfs lock`, or a local chmod without a lock server).
- **Content deletion** leaves files on disk in UE 5.8 headless runs (known issue, docs/05).
- Engine tests: `UEAIO_PILOT=<project> uv run pytest -m engine` (13 tests: build, run_tests, cold and warm Python, lock, query, validate incl. a broken map, screenshots with baseline, build stopping the warm editor).
- **Packaged builds** (phase 6): `tools/package.py` (`package`, `run_packaged_tests`, `launch_test`), `parsers/uat.py`. Packages go to `<project>/Saved/UEAIO/Packages/<platform>-<config>/`. Packaged tests use the same `index.json` parser as `run_tests`.
- Hooks run with `python` from `PATH` (3.11+).
