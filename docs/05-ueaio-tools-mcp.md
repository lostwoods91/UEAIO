# 05 — ueaio-tools MCP server

`ueaio-tools` is the only path from agents to the engine. It is an MCP server (Python) shipped with the plugin. It reads the target profile, runs engine tools, parses their output, and returns compact structured results.

## Why an MCP server instead of shell access

- **Access control**: each agent's `tools` list names the ueaio-tools commands it may call. A QA agent can run tests but not package; a gameplay agent can build but not touch content.
- **Structured results**: errors come back as `{file, line, code, message}` instead of megabytes of log.
- **Context hygiene**: full logs are saved to `Reports/logs/` and only excerpts enter the agent's context.
- **Statefulness**: the server owns the warm editor process and the editor lock.
- **Portability**: engine paths, targets and filters come from the profile; agents never build command lines.

## Tools

| Tool | Underlying call | Returns |
|---|---|---|
| `build(target?, config?, platform?)` | `<engine>/Engine/Build/BatchFiles/Build.bat <target> <platform> <config> -Project=<uproject> -WaitMutex` | status, compile/link/UHT errors with file+line, duration, log path |
| `run_python_in_editor(script_path \| code, args?, mode=commandlet\|editor, rendering=false)` | warm editor via remote execution (phase 5); today cold: `mode=commandlet` runs `UnrealEditor-Cmd <uproject> -run=pythonscript -script=<file>`, `mode=editor` starts the full headless editor with `-ExecutePythonScript` and quits after the script; `rendering=true` drops `-nullrhi` | script `print()` output, Python exceptions, Unreal log errors raised during the call, `saved_packages`; saves under `content.readOnlyRoots` fail the call |
| `run_tests(filter?, smoke=false, rendering=false)` (`smoke=true` uses `tests.smokeFilter`) | `UnrealEditor-Cmd <uproject> -ExecCmds="Automation RunTests <filter>" -TestExit="Automation Test Queue Empty" -unattended -nosplash -ReportExportPath=<dir>` (+ `-nullrhi` only when `rendering=false`) | per-test pass/fail, failure messages, report path |
| `validate_assets(paths?)` | `UnrealEditor-Cmd <uproject> -run=DataValidation` (+ project validators in `<EditorModule>`) | issues per asset |
| `query_assets(class?, path?, tags?)` | Asset Registry via the editor (warm) | list of assets with class, path, dependencies |
| `capture_screenshot(map?, bookmarks?)` | launch `-game` with rendering on the profile map, move to each bookmark, `HighResShot` | PNG paths in `Reports/screenshots/`, optional diff against baseline |
| `cook(platform?, config?)` | `RunUAT.bat BuildCookRun -project=<uproject> -platform=<p> -clientconfig=<c> -cook -skipstage` | status, cook errors (missing references, failed packages) |
| `package(platform?, config?)` | `RunUAT.bat BuildCookRun ... -build -cook -stage -pak -archive -archivedirectory=<dir>` | status, artifact path, size |
| `launch_test(build_path?, seconds?)` | start the packaged exe with `-unattended -log`, wait N seconds, scan log for `Fatal`, `Ensure`, crash | pass/fail, crash callstack excerpt |
| `editor_status()` / `editor_restart()` | — | warm editor state, lock holder |
| `log_excerpt(log_path, pattern?)` | — | filtered lines from a saved log |

Later: `blender_run(script)` for DCC automation, `gauntlet(test)` for richer launch tests.

For development, `ueaio-tools-cli <tool> '<json args>' --project <dir>` calls the same functions without an MCP client.

## Warm vs. cold editor

- **Warm** (default when `editor.warm` is true): one headless editor (`UnrealEditor-Cmd <uproject> -unattended -nosplash` with Python remote execution enabled, or Remote Control API) stays up. `run_python_in_editor` and `query_assets` go to it. Cuts each content operation from tens of seconds to about a second.
- **Cold**: a fresh process per call. Used for `run_tests` and `validate_assets` in CI mode, after C++ changes (hot reload is not trusted; the warm editor is restarted after any editor-target build), and when the warm editor is unhealthy.
- The server restarts the warm editor after builds that change editor modules, after crashes, and after `idleShutdownMinutes`.

## Editor lock

- Any tool that can save packages (`run_python_in_editor`, content-touching validators) acquires a lock: `{task_id, agent, since}` stored in `.ueaio/editor.lock`.
- A second caller gets `LOCKED by T-012 (editor-automation, 4 min)` immediately, so the orchestrator can reschedule.
- Builds of the editor target wait for the lock to be free (the editor binary may be loaded).
- The lock is released on task completion, on tool error, or by `editor_restart()`.

## Log parsing

- UBT/MSVC: `file(line): error Cxxxx: message`, linker `LNKxxxx`, UHT errors.
- Editor/game logs: `LogPython: Error`, `Error:`, `Warning:` categories, `Ensure condition failed`, `Fatal error`, `Assertion failed`.
- Automation: read the JSON report from `-ReportExportPath`, not the log.
- Each result includes `log_path` so an agent can request more with `log_excerpt`.

## Result envelope

```json
{
  "status": "ok | failed | locked | invalid_profile",
  "summary": "Build failed: 2 errors in 1 file",
  "errors": [{"file": "Source/<RuntimeModule>/Private/X.cpp", "line": 42, "code": "C2065", "message": "..."}],
  "warnings_count": 3,
  "artifacts": ["Reports/build/2026-11-11T1630/build.log"],
  "duration_s": 84
}
```
