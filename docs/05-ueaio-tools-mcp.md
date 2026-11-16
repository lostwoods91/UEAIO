# 05 — ueaio-tools MCP server

`ueaio-tools` is the only path from agents to the engine. It is an MCP server (Python) shipped with the plugin. It reads the target profile, runs engine tools, parses their output, and returns compact structured results.

## Why an MCP server instead of shell access

- **Access control**: each agent's `tools` list names the ueaio-tools commands it may call. A QA agent can run tests but not package; a gameplay agent can build but not touch content.
- **Structured results**: errors come back as `{file, line, code, message}` instead of megabytes of log.
- **Context hygiene**: each call saves its full logs and payloads to a timestamped folder `Reports/<kind>/<timestamp>/` (git-ignored by the block `ueaio:init` writes) and only excerpts enter the agent's context. Task, request and review reports stay tracked.
- **Statefulness**: the server owns the warm editor process and the editor lock.
- **Portability**: engine paths, targets and filters come from the profile; agents never build command lines.

## Tools

| Tool | Underlying call | Returns |
|---|---|---|
| `build(target?, config?, platform?, task_id?)` | `<engine>/Engine/Build/BatchFiles/Build.bat <target> <platform> <config> -Project=<uproject> -WaitMutex` | status, compile/link/UHT errors with file+line, duration, log path. Editor target: `locked` while another task holds the editor lock; otherwise stops the warm editor first (`warm_editor_stopped`) |
| `run_python_in_editor(script_path \| code, args?, mode=warm\|commandlet\|editor, rendering=false, task_id?)` | `mode=warm` (default with `editor.warm`): the warm editor (below). Cold: `mode=commandlet` runs `UnrealEditor-Cmd <uproject> -run=pythonscript -script=<file>`, `mode=editor` starts the full headless editor with `-ExecutePythonScript` and quits after the script; `rendering=true` (cold `editor` only) drops `-nullrhi` | script `print()` output, Python exceptions, Unreal log errors raised during the call, `saved_packages`; saves under `content.readOnlyRoots` fail the call; `locked` when another task holds the editor lock; a read-only save gets a hint to call `checkout_content` |
| `run_tests(filter?, smoke=false, rendering=false)` (`smoke=true` uses `tests.smokeFilter`) | `UnrealEditor-Cmd <uproject> -ExecCmds="Automation RunTests <filter>" -TestExit="Automation Test Queue Empty" -unattended -nosplash -ReportExportPath=<dir>` (+ `-nullrhi` only when `rendering=false`) | per-test pass/fail, failure messages, report path |
| `validate_assets(paths?)` | `EditorValidatorSubsystem.is_asset_valid` per asset in the warm editor (engine validators + project validators from the `validators` editor-module extra) | invalid assets with each validator message, warnings; default paths: content roots minus read-only roots |
| `query_assets(path?, class_name?, tags?, dependencies?)` | Asset Registry via the warm editor | total count and assets with class, matching tags, package dependencies |
| `checkout_content(packages, task_id)` | `git lfs lock` per package (when `git.lockContent` and a remote exists), else clears the read-only flag locally with a warning | files made writable; takes the editor lock for the task |
| `register_module(name, module_type, adr, owner?)` / `enable_plugin(name, adr)` | typed edits of the `.uproject`, target `ExtraModuleNames` and the owner's write scope | refused unless the ADR exists with `Status: accepted` |
| `capture_screenshot(spec_path, update_baseline?, tolerance?)` | cold rendering editor: a transient `SceneCapture2D` per bookmark of the spec (`Specs/screenshots/*.json`), manual exposure | PNGs in `Reports/screenshots/<ts>/`; per image: size, not blank (grey-level spread), mean difference to `Specs/screenshots/baselines/<spec>/` within tolerance |
| `package(platform?, config?, task_id?)` | `RunUAT.bat BuildCookRun ... -build -cook -stage -pak -archive -archivedirectory=Saved/UEAIO/Packages/<platform>-<config>` (stops the warm editor: the build also relinks editor DLLs for the cook) | status, compile/cook/UAT errors, failing stage, `build_path` (exe), size; `locked` while another task holds the editor lock |
| `run_packaged_tests(filter?, build_path?)` | packaged exe `-ExecCmds="Automation RunTests <filter>" -TestExit="Automation Test Queue Empty" -ReportExportPath=<dir> -unattended -nullrhi`; default filter `tests.functionalFilter` | per-test results from the report (the game exits 0 even on failures), critical log lines; only `ClientContext` tests exist in a package |
| `launch_test(seconds?, build_path?)` | start the packaged exe with `-unattended -nullrhi -log`, wait `tests.launchTestSeconds`, scan the log | pass/fail (a map loaded, no Fatal/assert/ensure/crash), log tail |
| `editor_status()` / `editor_restart()` / `release_editor_lock(task_id)` | — | warm editor state and lock holder; restart stops the editor and clears the lock |
| `log_excerpt(log_path, pattern?)` | — | filtered lines from a saved log |
| `git_diff(slug, base?, paths?, include_reports?)` | `git diff <base>` plus `/dev/null` diffs for new files; the index isn't touched; the reports folder is left out by default | `Reports/reviews/<date>-<slug>.diff` for the diff review, changed files with status and line counts |

Later: `blender_run(script)` for DCC automation, `gauntlet(test)` for richer launch tests.

For development, `ueaio-tools-cli <tool> '<json args>' --project <dir>` calls the same functions without an MCP client.

## Warm vs. cold editor

- **Warm** (default when `editor.warm` is true): one headless editor (`UnrealEditor-Cmd <uproject> -unattended -nosplash -nullrhi`) stays up. `run_python_in_editor`, `query_assets` and `validate_assets` go to it. Measured on the pilot (UE 5.8): about 10 s to start (cached), then 0.1–0.3 s per script, including loading, rebuilding and saving a 7-actor level; a cold run is 30–60 s.
- **Transport** (roadmap phase 5 spike, pilot ADR-0012): ueaio-tools starts the editor with `UE_PYTHONPATH` pointing at `editor_scripts/warm_boot/`, whose `init_unreal.py` starts `warm_server.py` when `UEAIO_WARM_CONFIG` is set. The server listens on `127.0.0.1` (random port, token) and serves one JSON request at a time from a Slate post-tick callback, so scripts run on the game thread. Output is captured per call; the call's editor-log segment (up to an end marker) is parsed for errors and saved packages. `-ExecutePythonScript` can't be used: the editor quits after the script. The engine's remote execution (UDP multicast) wasn't needed.
- State: `.ueaio/cache/editor/` (config with the token, the server's port and pid, log path), so a restarted MCP server reconnects. Per-call timeout `editor.commandTimeoutMinutes` (kills a hung editor); idle shutdown after `editor.idleShutdownMinutes`.
- **Cold**: a fresh process per call. Used for `run_tests` and `validate_assets` in CI mode, after C++ changes (hot reload is not trusted; the warm editor is restarted after any editor-target build), and when the warm editor is unhealthy.
- The server restarts the warm editor after builds that change editor modules, after crashes, and after `idleShutdownMinutes`.

## Editor lock

- Tools that can save packages (`run_python_in_editor`, `checkout_content`) take the lock when given a `task_id`: `{task_id, agent, since, last_used}` in `.ueaio/editor.lock`. Calls without a task id run only while the lock is free; read-only tools (`query_assets`, `validate_assets`, `capture_screenshot`) don't need it.
- A caller from another task gets `LOCKED by T-012 (editor-automation, 4 min)` immediately, so the orchestrator can reschedule.
- `build()` of the editor target returns `locked` while another task holds the lock, and otherwise stops the warm editor (its DLLs are loaded).
- The lock is released by `release_editor_lock(task_id)`, by the `require-report` hook when the holding task's agent stops, by `editor_restart()`, or treated as stale after `editor.idleShutdownMinutes` without use.

## Known issues

- **Deleting content** (UE 5.8 headless, revision control off): `EditorAssetLibrary.delete_asset` / `delete_directory` remove the asset from the editor and the registry ("Force Deleting 1 Package(s)") but leave the `.umap` on disk, warm or cold. Not investigated further yet. Agents prefer create-or-update; deletions are reported to the human.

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
