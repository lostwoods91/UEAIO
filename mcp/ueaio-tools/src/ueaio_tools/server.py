"""ueaio-tools MCP server: the only path from UEAIO agents to the engine (docs/05)."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer

from . import __version__, envelope
from .engine import EngineError
from .profile import Profile, ProfileError, load
from .tools import catalog as _catalog
from .tools import checkout as _checkout
from .tools import content as _content
from .tools import diff as _diff
from .tools import package as _package
from .tools import project as _project
from .tools import thumbnails as _thumbnails
from .tools import worktree as _worktree
from .tools import timing as _timing
from .tools import commit as _commit
from .tools import release as _release
from .tools import backfill as _backfill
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


async def _with_profile(fn: Callable[..., dict[str, Any]], *args: Any, worktree: str | None = None,
                        **kwargs: Any) -> dict[str, Any]:
    try:
        profile = _worktree.profile_for(load(), worktree)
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
                task_id: str | None = None, worktree: str | None = None) -> dict[str, Any]:
    """Compile a target with UnrealBuildTool.

    Defaults: the profile's editor target, buildConfigs.iterate and the first platform.
    Errors come back with file (relative to the project), line, compiler code and message.
    Building the editor target stops the warm editor first (it restarts on the next content call), and
    returns status "locked" while another task holds the editor lock. Pass your task_id if you hold it.
    Builds in different worktrees queue behind each other (Build.bat allows one at a time).
    worktree: your task id when the task file has a `worktree:` (a parallel C++ task); the call then runs in
    that task's worktree instead of the main checkout.
    """
    return await _with_profile(_build, target, config, platform, task_id, worktree=worktree)


@server.tool()
async def run_tests(filter: str | None = None, smoke: bool = False, rendering: bool = False,
                    worktree: str | None = None) -> dict[str, Any]:
    """Run automation tests in a fresh headless editor.

    smoke=true runs the profile's fast smoke subset (tests.smokeFilter); use it after every task.
    With no arguments, runs every project test (tests.filter). Pass filter to run tests whose
    full name starts with that prefix; don't combine filter with smoke.
    Set rendering=true only for tests that need a GPU (screenshots, rendering checks).
    Build the editor target first after C++ changes.
    worktree: your task id when the task file has a `worktree:` (a parallel C++ task); the call then runs in
    that task's worktree instead of the main checkout.
    """
    return await _with_profile(_run_tests, filter, rendering, smoke, worktree=worktree)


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
async def catalog_assets(root: str, pack: str, source: str | None = None, licence: str | None = None,
                         classes: list[str] | None = None, limit: int = 2000,
                         library: str | None = None) -> dict[str, Any]:
    """Scan a content folder (e.g. a pack added from FAB under /Game/<Pack>) and write per-asset facts to
    Catalog/scans/<pack>.json: type, path, collision, LODs, triangles, Nanite, material slots, bounds (cm),
    skeleton, texture size, and issues (no collision, single LOD on a heavy mesh, empty material slots,
    duplicates). source/licence are recorded as the human stated them. classes limits it to short class
    names ("StaticMesh"). Read-only on content. Curate Catalog/assets.json from the scan.
    library: the name of an asset library project from the profile's assetLibraries. The scan then runs in
    that project (a cold editor, about a minute), nothing is imported, and each asset records inProject
    (whether it was already migrated into this project).
    """
    return await _with_profile(_catalog.catalog_assets, root, pack, source, licence, classes, limit, library)


@server.tool()
async def plan_migration(packages: list[str]) -> dict[str, Any]:
    """What Unreal's Migrate would copy into this project for these catalogued library assets: per library,
    the requested assets, every /Game dependency (recorded by catalog_assets), packages already here from the
    same library's packs, and conflicts: packages that already exist here outside that library's packs, which
    Migrate would overwrite (e.g. /Game/Input, /Game/Characters). Fails on any conflict. Run it before
    writing a migration request; check_level_spec runs it for a spec's NOT_MIGRATED assets."""
    return await _with_profile(_catalog.plan_migration, packages)


@server.tool()
async def migrate_assets(packages: list[str], task_id: str, request: str | None = None) -> dict[str, Any]:
    """Migrate catalogued asset-library assets into this project, as Unreal's Migrate does (same /Game paths,
    dependencies included), headless: a cold commandlet on each library project calls
    IAssetTools::MigratePackages without prompts. Only for a migration the human approved at the
    asset-migration checkpoint. Refuses (copying nothing) when plan_migration reports a conflict or an
    uncatalogued asset; never overwrites project assets. Takes the editor lock for task_id. Afterwards checks
    every planned package is on disk, refreshes inProject in the catalog, rescans the warm editor if it runs,
    and notes the result in the migration request file when `request` names it (Catalog/migrations/<file>.md).
    """
    return await _with_profile(_catalog.migrate_assets, packages, task_id, request)


@server.tool()
async def render_thumbnails(root: str, pack: str, library: str | None = None, size: int = 256,
                            limit: int = 600, exposure_bias: float = 0.0) -> dict[str, Any]:
    """Render one image per static mesh under a pack root (in the asset library project when `library` is
    given) to Catalog/thumbnails/<pack>/, and tile them into labelled contact sheets of 16
    (Catalog/thumbnails/<pack>/sheets/sheet_NN.png: name, size in cm, pivot per cell). Also works out each
    mesh's pivot (bottom-center, bottom-corner, center, ...) and adds pivot, boundsOrigin and thumbnail to
    Catalog/scans/<pack>.json. A fresh rendering editor: about a minute to start, then well under a second
    per mesh. Read the sheets to describe the assets. Raise exposure_bias if the images are too dark."""
    return await _with_profile(_thumbnails.render_thumbnails, root, pack, library, size, limit, exposure_bias)


@server.tool()
async def validate_catalog() -> dict[str, Any]:
    """Check Catalog/assets.json against the catalog schema (templates/catalog.schema.json in the plugin) and
    for consistency: unique asset paths, every asset's pack in packs[], pack libraries in the profile's
    assetLibraries, asset and pack library agree. Errors give the JSON path and the asset. Run it after every
    change to the catalog; it must pass before reporting."""
    return await _with_profile(_catalog.validate_catalog)


@server.tool()
async def refresh_catalog_presence() -> dict[str, Any]:
    """Re-check inProject for every /Game asset in Catalog/assets.json against this project's Content files
    (after the human migrated assets from a library) and save the catalog. Lists what arrived or disappeared."""
    return await _with_profile(_catalog.refresh_catalog_presence)


@server.tool()
async def import_assets(source_dir: str, dest_path: str, task_id: str, replace: bool = False) -> dict[str, Any]:
    """Import FBX / glTF / GLB / OBJ meshes and textures from a folder (absolute or project-relative) into a
    content folder, keeping sub-folders, and save them. Textures next to a mesh file come in with its
    materials. Takes the editor lock for task_id. dest_path must be under the content roots and not under a
    read-only root. Returns the imported packages and post-import issues (collision, LODs, materials).
    replace=true re-imports over existing assets.
    """
    return await _with_profile(_catalog.import_assets, source_dir, dest_path, task_id, replace)


@server.tool()
async def search_catalog(pack: str | None = None, category: str | None = None, tags: list[str] | None = None,
                         text: str | None = None, type: str | None = None, in_project: bool | None = None,
                         fields: list[str] | None = None, limit: int = 60, offset: int = 0) -> dict[str, Any]:
    """Find assets in Catalog/assets.json without reading the file (it is large). Filters combine: pack
    (exact), category (exact or a parent, e.g. "Props" matches "Props/Wall"), tags (all must match), text
    (every word must appear in name, path, description or tags), type (StaticMesh, Blueprint, ...),
    in_project (migrated or not). Returns short rows (default fields: path, description, category, bounds,
    pivot, boundsOrigin, snap, inProject, use; add "tags", "type", "collision" or "thumbnail" via fields),
    the category counts of all matches, and paging (limit up to 200, offset). Start broad (pack only) to see
    the categories, then narrow."""
    return await _with_profile(_catalog.search_catalog, pack, category, tags, text, type, in_project, fields,
                               limit, offset)


@server.tool()
async def check_level_spec(spec_path: str) -> dict[str, Any]:
    """Check a level spec (Specs/levels/<name>.json) without the editor: map path, actors with label, class
    and location, unique labels, every /Game mesh and Blueprint exists, and every /Game mesh is in
    Catalog/assets.json. Catalogued assets that are still only in an asset library give one NOT_MIGRATED
    error per library; the packages are listed once, per library, in `to_migrate`, and `migration` has the
    totals Migrate would copy (plan_migration lists them). Warns about no lights, no PlayerStart and meshes
    without collision. Run it before handing a spec to editor-automation.
    """
    return await _with_profile(_catalog.check_level_spec, spec_path)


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
    are cooked. Returns build_path (the game exe) for run_packaged_tests and launch_test, the first distinct
    cook warnings, and writes ueaio-package.json (commit, uncommitted changes, version) that release_check reads.
    """
    return await _with_profile(_package.package, platform, config, task_id)


@server.tool()
async def run_packaged_tests(filter: str | None = None, build_path: str | None = None, rendering: bool = False,
                             config: str | None = None) -> dict[str, Any]:
    """Run automation tests inside the packaged game (default filter: tests.functionalFilter).

    Only tests flagged EAutomationTestFlags::ClientContext exist in a packaged build, and none in Shipping or
    Test packages (refused). Uses the latest package of `config` (default buildConfigs.iterate) unless
    build_path is given. rendering=true runs with a real renderer offscreen (-RenderOffscreen, 1280x720, no window) instead of
    -nullrhi (rendered components such as Niagara, real-input tests). Results come from the automation report.
    """
    return await _with_profile(_package.run_packaged_tests, filter, build_path, rendering, config)


@server.tool()
async def launch_test(seconds: int | None = None, build_path: str | None = None, map: str | None = None,
                      rendering: bool = False, config: str | None = None) -> dict[str, Any]:
    """Start the packaged game for `seconds` (default tests.launchTestSeconds) and check it loads a map and
    doesn't log fatal errors, assertions, ensures or crashes, and wrote no crash report. `map` (a package path
    like /Game/Maps/L_Name) starts on that map instead of the default one; loading any other map fails with
    WRONG_MAP (usually the map isn't in +MapsToCook). `config` picks the latest package of that configuration.
    A Shipping game writes no log: it passes when still running at the end with no crash report
    (log_checked and map_verified are false). rendering=true uses a real renderer in a window."""
    return await _with_profile(_package.launch_test, seconds, build_path, map, rendering, config)


@server.tool()
async def release_check(platform: str | None = None) -> dict[str, Any]:
    """Check that the release is ready to approve, without running anything: the profile's release.config and
    release.testConfig packages exist and were made from the current commit with nothing changed since,
    ProjectVersion is set and matches, GameDefaultMap is release.maps[0], every release map is cooked, other
    cooked maps are listed in release.extraCookedMaps (else a warning), cook warnings and size are within
    release.maxCookWarnings / maxSizeMB. Returns PASS/WARN/FAIL items for the release checklist."""
    return await _with_profile(_release.release_check, platform)


@server.tool()
async def approve_release(version: str, approval: str, request: str | None = None,
                          platform: str | None = None) -> dict[str, Any]:
    """Orchestrator only, after the human approved the release at the package-release checkpoint. `approval`
    is the human's own words, quoted exactly. Re-runs release_check (refuses on any failure) and checks
    `version` is ProjectVersion, then copies the release package to Saved/UEAIO/Releases/<version>-<platform>-
    <config>/ with release.json, and writes the approval into `request` (Reports/requests/<file>.md) and the
    release checklist. Never overwrites a release; never tags, pushes or uploads."""
    return await _with_profile(_release.approve_release, version, approval, request, platform)


@server.tool()
async def register_module(name: str, module_type: str, adr: str, owner: str = "gameplay-cpp") -> dict[str, Any]:
    """Register a new C++ module: adds it to the .uproject, to the targets' ExtraModuleNames, and
    Source/<name>/** to the owner agent's write scope. Refused unless `adr` (ADR-nnnn) is accepted.
    module_type: Runtime | Editor | UncookedOnly | DeveloperTool. Write the module's files afterwards.
    """
    return await _with_profile(_project.register_module, name, module_type, adr, owner)


@server.tool()
async def enable_plugin(name: str, adr: str, worktree: str | None = None) -> dict[str, Any]:
    """Enable an engine or project plugin in the .uproject. Refused unless `adr` (ADR-nnnn) is accepted.
    worktree: your task id when the task file has a `worktree:` (a parallel C++ task); the call then runs in
    that task's worktree instead of the main checkout.
    """
    return await _with_profile(_project.enable_plugin, name, adr, worktree=worktree)


@server.tool()
async def python_api_stub(regenerate: bool = False) -> dict[str, Any]:
    """Make sure Intermediate/PythonStub/unreal.py exists (the full `unreal` Python API, ~30 MB) and return its path.

    Grep it for '^class <Name>(' before writing editor Python, instead of guessing APIs.
    Generation takes a few minutes; pass regenerate=true after engine or plugin changes.
    """
    return await _with_profile(_python_api_stub, regenerate)


@server.tool()
async def log_excerpt(log_path: str, pattern: str | None = None, max_lines: int = 200,
                      worktree: str | None = None) -> dict[str, Any]:
    """Return lines from a saved log under the project: lines matching the regex pattern, or the tail.
    Pass the same `worktree` as the call that wrote the log."""
    return await _with_profile(_log_excerpt, log_path, pattern, max_lines, worktree=worktree)


@server.tool()
async def git_diff(slug: str, base: str = "HEAD", paths: list[str] | None = None,
                   include_reports: bool = False, worktree: str | None = None) -> dict[str, Any]:
    """Write the uncommitted changes (tracked and new files, against base) as one unified diff to
    Reports/reviews/<date>-<slug>.diff for the diff review, and list the changed files with line counts.
    paths limits it to pathspecs; the reports folder is left out unless include_reports. Read-only on git.
    """
    return await _with_profile(_diff.git_diff, slug, base, paths, include_reports, worktree=worktree)


@server.tool()
async def create_worktree(task_id: str, touches: list[str]) -> dict[str, Any]:
    """Orchestrator only. Create a detached git worktree (no branch) for a parallel C++ task, under
    git.worktreesDir (default ../<project>.worktrees/<task id>). It starts from HEAD plus the main checkout's
    uncommitted changes, except Content/ and the Tasks/Reports/ADR/Specs/Catalog folders. Refused when
    `touches` (the task's globs) overlap another live worktree's. Write `worktree: <path>` in the task file;
    the agent then builds and tests with worktree=<task id>. One cold build there takes about as long as a
    clean build of the project's modules; the shared Zen DDC is used as in the main checkout."""
    return await _with_profile(_worktree.create_worktree, task_id, touches)


@server.tool()
async def integrate_worktree(task_id: str) -> dict[str, Any]:
    """Orchestrator only. Apply a task worktree's changes (against the state it started from) to the main
    checkout's working tree. Applies only if every hunk applies cleanly; otherwise returns CONFLICT with git's
    message and changes nothing. Nothing is staged or committed. `outside_touches` lists changed files the
    task's touches don't cover: check them before going on."""
    return await _with_profile(_worktree.integrate_worktree, task_id)


@server.tool()
async def remove_worktree(task_id: str, force: bool = False) -> dict[str, Any]:
    """Orchestrator only. Delete a task's worktree after integrate_worktree (force=true drops changes that were
    never integrated). No branch exists to delete."""
    return await _with_profile(_worktree.remove_worktree, task_id, force)


@server.tool()
async def task_times(task_ids: list[str]) -> dict[str, Any]:
    """How long each task's agents ran and what they cost, measured by the hooks (dispatch to report): per
    dispatch (fix iterations are separate) its time, tokens and estimated USD from the agent's transcript; the
    total per task; worktree created/integrated times; how long tasks ran side by side; and the estimated cost
    of the orchestrator session(s) that dispatched them. Costs are list-price estimates (templates/
    model-prices.json, `prices_as_of`). Use these numbers in request reports instead of times or costs agents
    state themselves."""
    return await _with_profile(_timing.task_times, task_ids)


@server.tool()
async def backfill_task_times(transcripts_dir: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    """Add timing-log entries for agent runs from before the timing hooks existed, from Claude Code's saved
    transcripts (default <CLAUDE_CONFIG_DIR or ~/.claude>/projects/<project slug>): each UEAIO agent run whose
    Agent call named a task id gets a start and end (marked backfilled) with its transcript, so task_times and
    the watch page report its time and estimated cost. Runs already in the log are skipped; safe to re-run.
    dry_run=true only counts."""
    return await _with_profile(_backfill.backfill_task_times, transcripts_dir, dry_run)


@server.tool()
async def commit(message: str, paths: list[str], approval: str, request: str | None = None) -> dict[str, Any]:
    """Orchestrator only. Commit exactly `paths` (files or folders in the project) with `message`, after the
    human approved this commit. `approval` is the human's own words from this conversation, quoted exactly;
    it is written into `request` (the request report, Reports/requests/<file>.md) or else Reports/commits.md
    before committing, and that file goes into the commit. Other changes stay uncommitted. Per-run output
    (Reports/qa, Reports/screenshots, timestamped run folders, *.tmp) is refused when named and skipped
    inside folders (`left_out`). Refuses paths outside the project, a detached HEAD and a merge or rebase in
    progress. Never amends, pushes or creates a branch. Releases the LFS locks of
    committed content when the project locks content."""
    return await _with_profile(_commit.commit, message, paths, approval, request)


@server.tool()
async def list_worktrees() -> dict[str, Any]:
    """The live task worktrees: task id, path, touches, and when each was integrated."""
    return await _with_profile(_worktree.list_worktrees)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
