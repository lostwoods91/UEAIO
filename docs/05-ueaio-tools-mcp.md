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
| `build(target?, config?, platform?, task_id?, worktree?)` | `<engine>/Engine/Build/BatchFiles/Build.bat <target> <platform> <config> -Project=<uproject> -WaitMutex` | status, compile/link/UHT errors with file+line, duration, log path. Editor target: `locked` while another task holds the editor lock; otherwise stops the warm editor first (`warm_editor_stopped`) |
| `run_python_in_editor(script_path \| code, args?, mode=warm\|commandlet\|editor, rendering=false, task_id?)` | `mode=warm` (default with `editor.warm`): the warm editor (below). Cold: `mode=commandlet` runs `UnrealEditor-Cmd <uproject> -run=pythonscript -script=<file>`, `mode=editor` starts the full headless editor with `-ExecutePythonScript` and quits after the script; `rendering=true` (cold `editor` only) drops `-nullrhi` | script `print()` output, Python exceptions, Unreal log errors raised during the call, `saved_packages`; saves under `content.readOnlyRoots` fail the call; `locked` when another task holds the editor lock; a read-only save gets a hint to call `checkout_content` |
| `run_tests(filter?, smoke=false, rendering=false, worktree?)` (`smoke=true` uses `tests.smokeFilter`) | `UnrealEditor-Cmd <uproject> -ExecCmds="Automation RunTests <filter>" -TestExit="Automation Test Queue Empty" -unattended -nosplash -ReportExportPath=<dir>` (+ `-nullrhi` only when `rendering=false`) | per-test pass/fail, failure messages, report path |
| `validate_assets(paths?)` | `EditorValidatorSubsystem.is_asset_valid` per asset in the warm editor (engine validators + project validators from the `validators` editor-module extra) | invalid assets with each validator message, warnings; default paths: content roots minus read-only roots |
| `query_assets(path?, class_name?, tags?, dependencies?)` | Asset Registry via the warm editor | total count and assets with class, matching tags, package dependencies |
| `catalog_assets(root, pack, source?, licence?, classes?, limit?, library?)` | `editor_scripts/catalog_assets.py` in the warm editor, or with `library` in a cold commandlet on that `assetLibraries` project (engine version checked against the profile; no lock, nothing imported): Asset Registry under `root`, loads each asset, `StaticMeshEditorSubsystem` for collision/LODs, `StaticMesh` triangles/bounds/Nanite/material slots, skeleton for skeletal meshes, size for textures | `Catalog/scans/<pack>.json` (raw facts per asset, with `pack`, `source`, `licence`, `library`, `inProject`, `dependencies`); counts per class; issues (no collision, single LOD on a heavy non-Nanite mesh, empty material slots, duplicate names or geometry, non-power-of-two textures). Read-only on content |
| `import_assets(source_dir, dest_path, task_id, replace?)` | `editor_scripts/import_assets.py`: one automated `AssetImportTask` per FBX/glTF/GLB/OBJ/texture (Interchange in UE 5.x), sub-folders kept, textures next to a mesh file left to the mesh importer; each imported package saved | imported packages, per-file errors, post-import issues (same checks as `catalog_assets`); takes the editor lock; `dest_path` must be under `content.roots` and not under a read-only root; only `editor-automation` (or the orchestrator) may call it (hook) |
| `plan_migration(packages)` | pure Python, no editor; uses the `dependencies` (recursive `/Game` package references, hard and soft, as Migrate follows them) recorded by `catalog_assets` | per library: requested assets, packages Migrate copies, packages already here from that library's packs, and conflicts (packages already in the target outside that library's packs, which Migrate would overwrite); fails on any conflict; warns when two libraries share a folder |
| `render_thumbnails(root, pack, library?, size?, limit?, exposure_bias?)` | `editor_scripts/render_thumbnails.py` in a cold rendering editor (on the library project when `library` is given): unsaved `/Temp` level, key and fill lights, a sky light with the engine's daylight cubemap, manual exposure; each static or skeletal mesh (reference pose) alone, captured from a three-quarter view fitted to its bounds | `Catalog/thumbnails/<pack>/<asset>.png`, labelled contact sheets of 16 (`sheets/sheet_NN.png`, `sheets/index.json`); per mesh `pivot` (where the origin sits in the bounds) and `boundsOrigin`, merged into `Catalog/scans/<pack>.json`. Measured: 57 s for 16 meshes including editor start |
| `validate_catalog()` | pure Python, no editor; `templates/catalog.schema.json` from the plugin | schema errors with JSON path and asset, duplicate paths, assets whose pack isn't in `packs[]`, pack libraries missing from `assetLibraries`, asset/pack library mismatches; counts per failing field |
| `migrate_assets(packages, task_id, request?)` | `editor_scripts/migrate_assets.py` in a cold commandlet on each library project (editor lock on the target): `IAssetTools::MigratePackages` with `bPrompt` off and conflicts set to Skip (not Cancel, which aborts everything); no migrate commandlet exists, but this call is `BlueprintCallable` | refuses and copies nothing when `plan_migration` reports a conflict or an uncatalogued asset; afterwards every planned package must be a file in the target (`MIGRATE_MISSING` otherwise), `inProject` is refreshed, the warm editor rescans the pack roots (`editor_scripts/rescan_paths.py`), and the request file in `Catalog/migrations/` gets a line. Only `editor-automation` may call it (hook), and only for a migration the human approved |
| `refresh_catalog_presence()` | pure Python, no editor | sets `inProject` on every `/Game` catalog entry from the target's Content files after a migration; lists what arrived, what disappeared, how many are library-only |
| `search_catalog(pack?, category?, tags?, text?, type?, in_project?, fields?, limit?, offset?)` | pure Python, no editor | filters `Catalog/assets.json` (category matches its parents, every tag and every text word must match) and returns short rows: path, description, category, bounds, pivot, boundsOrigin, snap, inProject, use by default; the category counts of all matches; paging up to 200 rows. Agents use it instead of reading the catalog, which passed a megabyte in the pilot and cost world-builder a 200k-token context (phase 8 village, T-073) |
| `check_level_spec(spec_path)` | pure Python, no editor | spec shape (map, actors with label/class/location, 3-number vectors), unique labels, `/Game` meshes and Blueprints exist as files, `/Game` meshes listed in `Catalog/assets.json` (once a catalog exists); catalogued assets missing from the target give one `NOT_MIGRATED` error per library, the packages listed once per library in `to_migrate` and the plan's totals in `migration`; its conflicts are `MIGRATION_CONFLICT` errors; warnings for no light, no PlayerStart, catalog entries marked `avoid`/`needs-fix` or without collision |
| `checkout_content(packages, task_id)` | `git lfs lock` per package (when `git.lockContent` and a remote exists), else clears the read-only flag locally with a warning | files made writable; takes the editor lock for the task |
| `register_module(name, module_type, adr, owner?)` / `enable_plugin(name, adr, worktree?)` | typed edits of the `.uproject`, target `ExtraModuleNames` and the owner's write scope | refused unless the ADR exists with `Status: accepted` |
| `capture_screenshot(spec_path, update_baseline?, tolerance?)` | cold rendering editor: a transient `SceneCapture2D` per bookmark of the spec (`Specs/screenshots/*.json`), manual exposure | PNGs in `Reports/screenshots/<ts>/`; per image: size, not blank (grey-level spread), mean difference to `Specs/screenshots/baselines/<spec>/` within tolerance |
| `package(platform?, config?, task_id?)` | `RunUAT.bat BuildCookRun ... -build -cook -stage -pak -archive -archivedirectory=Saved/UEAIO/Packages/<platform>-<config>` (stops the warm editor: the build also relinks editor DLLs for the cook) | status, compile/cook/UAT errors, failing stage, `build_path` (exe), size; `locked` while another task holds the editor lock |
| `run_packaged_tests(filter?, build_path?)` | packaged exe `-ExecCmds="Automation RunTests <filter>" -TestExit="Automation Test Queue Empty" -ReportExportPath=<dir> -unattended -nullrhi`; default filter `tests.functionalFilter` | per-test results from the report (the game exits 0 even on failures), critical log lines; only `ClientContext` tests exist in a package |
| `launch_test(seconds?, build_path?, map?)` | start the packaged exe with `-unattended -nullrhi -log` (on `map` when given, else the default map), wait `tests.launchTestSeconds`, scan the log | pass/fail (a map loaded, the requested one when `map` is given, else `WRONG_MAP`; no Fatal/assert/ensure/crash), loaded maps, log tail |
| `editor_status()` / `editor_restart()` / `release_editor_lock(task_id)` | — | warm editor state and lock holder; restart stops the editor and clears the lock |
| `log_excerpt(log_path, pattern?, worktree?)` | — | filtered lines from a saved log |
| `git_diff(slug, base?, paths?, include_reports?, worktree?)` | `git diff <base>` plus `/dev/null` diffs for new files; the index isn't touched; the reports folder is left out by default | `Reports/reviews/<date>-<slug>.diff` for the diff review, changed files with status and line counts |
| `create_worktree(task_id, touches)` | `git worktree add --detach <git.worktreesDir>/<task id> HEAD` (default `../<project>.worktrees/`), then this checkout's uncommitted changes applied as a patch, except `Content/` (LFS) and the state folders; the start state is recorded as a git tree written with a temporary index | path, base commit, carried files; refused when `touches` overlap a live worktree's (literal glob prefixes) or match the whole project. Orchestrator only (hook) |
| `integrate_worktree(task_id)` | diff of the worktree's tree against its start tree (same exclusions), `git apply --check`, then `git apply` on this checkout's working tree | changed files, `outside_touches`; `CONFLICT` with git's message and nothing changed when any hunk fails. Nothing staged or committed. Orchestrator only |
| `task_times(task_ids)` | pure Python; reads `.ueaio/cache/task-times.jsonl` written by the hooks (dispatch start with the orchestrator's transcript path, agent stop with the agent's transcript path) and the worktree registry; tokens from each transcript's `message.usage` (each message id once), priced from `templates/model-prices.json` (list prices, cache writes 1.25×/2× for 5 min/1 h, reads at the model's cache-read price) | per task: each dispatch (agent, start, end, seconds, report status, tokens, estimated USD; a running one is marked), the totals, worktree created/integrated times; pairwise side-by-side time; the orchestrator session cost; `prices_as_of`, unpriced models. Checked against two pilot runs: the estimate matched Claude Code's reported `total_cost_usd` ($8.00 and $0.42). The orchestrator has no clock or meter, so request reports use these numbers |
| `backfill_task_times(transcripts_dir?, dry_run?)` | pure Python; Claude Code's saved transcripts (`<CLAUDE_CONFIG_DIR or ~/.claude>/projects/<project slug>/`): each subagent's `agent-<id>.meta.json` names its Agent call, whose description or prompt gives the task id (the first id is the task, others are context); start and end from the transcript's timestamps with idle gaps over 30 min left out | timing-log entries marked `backfilled` for agent runs from before the hooks, so `task_times` and the watch page cover old tasks; runs already logged are skipped. Pilot: 136 runs for 95 tasks (T-001..T-098), $61.37 of agent cost plus $30.64 of orchestrator sessions; architect reviews ($18.91) are not tied to tasks |
| `commit(message, paths, approval, request?)` | `git status --porcelain` under the paths, per-run output skipped, approval appended to the request report (or `Reports/commits.md`), `git add -A -- <files>`, `git commit -F <msg> --only -- <files>`; `git lfs unlock` for committed content when `git.lockContent` and a remote exist | hash, files, `left_out`, where the approval was recorded; refuses with nothing committed on a missing approval (when `commit` is a checkpoint), a per-run or outside path named explicitly, a detached HEAD, a merge/rebase/cherry-pick in progress, or a failing git hook. Never amends, pushes or branches. Orchestrator only (hook) |
| `remove_worktree(task_id, force?)` / `list_worktrees()` | `git worktree remove --force` (build output is untracked) and `prune`; registry `.ueaio/cache/worktrees.json` | refused for a worktree not yet integrated unless `force` |

Later: `blender_run(script)` for DCC automation, `gauntlet(test)` for richer launch tests.

For development, `ueaio-tools-cli <tool> '<json args>' --project <dir>` calls the same functions without an MCP client.

## Worktrees (parallel C++ tasks)

`worktree=<task id>` on `build`, `run_tests`, `log_excerpt`, `git_diff` and `enable_plugin` loads the profile from that task's registered worktree, so the call runs there: its own `Intermediate/` and `Binaries/`, logs under the worktree's `Reports/`. An unknown task id gives `invalid_profile` with `invalid_worktree` in the summary.

Measured on the pilot (UE 5.8, 2026-11-20): creating a worktree 13 s and 404 MB (LFS content included); a cold editor-target build 46 s; a one-file rebuild 12 s; smoke tests 19 s. `Build.bat` lets one build run at a time on the machine ("Build.bat is already running, waiting"), so two worktree builds queue; the agents' work still runs in parallel. Derived data comes from the machine-wide Zen DDC (`%LOCALAPPDATA%/UnrealEngine/Common/Zen/Data`), the same for every checkout, so no DDC setting is needed for a launcher engine.

## Warm vs. cold editor

- **Warm** (default when `editor.warm` is true): one headless editor (`UnrealEditor-Cmd <uproject> -unattended -nosplash -nullrhi`) stays up. `run_python_in_editor`, `query_assets`, `validate_assets`, `catalog_assets` and `import_assets` go to it. Measured on the pilot (UE 5.8): about 10 s to start (cached), then 0.1–0.3 s per script, including loading, rebuilding and saving a 7-actor level; a cold run is 30–60 s.
- **Transport** (roadmap phase 5 spike, pilot ADR-0012): ueaio-tools starts the editor with `UE_PYTHONPATH` pointing at `editor_scripts/warm_boot/`, whose `init_unreal.py` starts `warm_server.py` when `UEAIO_WARM_CONFIG` is set. The server listens on `127.0.0.1` (random port, token) and serves one JSON request at a time from a Slate post-tick callback, so scripts run on the game thread. Output is captured per call; the call's editor-log segment (up to an end marker) is parsed for errors and saved packages. `-ExecutePythonScript` can't be used: the editor quits after the script. The engine's remote execution (UDP multicast) wasn't needed.
- State: `.ueaio/cache/editor/` (config with the token, the server's port and pid, log path), so a restarted MCP server reconnects. Per-call timeout `editor.commandTimeoutMinutes` (kills a hung editor); idle shutdown after `editor.idleShutdownMinutes`.
- **Cold**: a fresh process per call. Used for `run_tests` and `validate_assets` in CI mode, after C++ changes (hot reload is not trusted; the warm editor is restarted after any editor-target build), and when the warm editor is unhealthy.
- The server restarts the warm editor after builds that change editor modules, after crashes, and after `idleShutdownMinutes`.

## Editor lock

- Tools that can save packages (`run_python_in_editor`, `checkout_content`, `import_assets`) take the lock when given a `task_id`: `{task_id, agent, since, last_used}` in `.ueaio/editor.lock`. Calls without a task id run only while the lock is free; read-only tools (`query_assets`, `validate_assets`, `catalog_assets`, `capture_screenshot`) don't need it.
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
