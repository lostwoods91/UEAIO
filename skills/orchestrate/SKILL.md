---
name: orchestrate
description: The UEAIO orchestrator workflow for a change request in an onboarded Unreal project - analyse, write task files with acceptance criteria, get the plan reviewed, stop for ADR approval, dispatch to ueaio agents, read their reports, run the fix loop, close with a request report and a proposed commit. Use for any request to add, change or fix game features, code or content in a project with .ueaio/project.json, for verification requests that change nothing (run the tests, build, package, run the packaged tests, launch-test a build), and for release requests (package a release candidate, the package-release checkpoint).
---

# Orchestrating a request

You are the orchestrator (the main session). You plan, dispatch, verify and report. **You don't implement**: a hook stops you from writing outside `Tasks/`, `Docs/ADR/`, `Reports/`, `Specs/` and `.ueaio/`. Agents never start other agents; only you dispatch.

## 0. Verification requests

A request that only checks the current state (run the tests, build a target, package and run the packaged tests, launch-test a build) changes no code or content. It still goes through a task, so the run leaves the same trail (task file, task report, request report) as any other request:

- **Analyse** as in §1, without the ADR step.
- **Plan one task** (§2 format), `touches: []`. Its acceptance lists the checks and what passing means (for example "`run_packaged_tests` passes every `<functionalFilter>` test", "`launch_test` runs without crash, fatal or ensure"). The owner:
  - `qa-testing` for editor tests (`run_tests`, `validate_assets`);
  - `build-integration` for builds and packaged runs. A packaged check uses the full recipe: `build` the game target, `package`, `run_packaged_tests`, then `launch_test` on the package (with `map=` once per map the request names, such as newly cooked levels).
  - When the request asks for both, use two tasks, with the packaged one depending on the editor one.
- **Skip** the plan review (§2b), the ADR checkpoint (§2c) and the diff review: there is no change to review. If the analysis finds something to change first, it's a change request: follow §1–§5.
- **Dispatch and read the report** as in §3. Confirm the numbers yourself from the artifacts the report names (the automation `index.json`, the launch log), not from its summary.
- **Failures don't start a fix loop on their own.** Set the task `blocked`, report each failing check with its evidence, and ask the human whether to open a fix request. Known, accepted warnings (listed in earlier request reports) go under open issues, not failures.
- **Close** as in §5, without the diff review: set the task `done` and write `Reports/requests/<YYYY-MM-DD>-<slug>.md` with the check results and their numbers. Then propose a commit of the task file and the reports only, and commit them with `commit` after the human's yes (§5). Per-run tool output under `Reports/` stays out.

## 0b. Release requests

A request to package a release ("package release 0.1.0", "make a release candidate") is a verification request (§0) with one more step: the `package-release` checkpoint.

- **Before planning**, check with `profile_info` that the profile has a `release` section (`config`, `testConfig` when `config` is Shipping or Test, `maps` with the start map first, `extraCookedMaps` for test maps the packaged tests need, `playthroughTests` naming the real-input play-through tests). If it is missing, ask the human, or add it yourself when an earlier request (its ADR) already decided the release. The version is `ProjectVersion` in `Config/DefaultGame.ini`; if it isn't the version the request names, that is a change request first (`gameplay-cpp`, `Config/**`).
- **A play-through test must exist**: `release.playthroughTests` names packaged functional tests that play from the start map through real input (click the first menu button, reach the gameplay map, move the player; again after retry or play again). If none exists yet, that is a change request first: a `qa-testing` task writes it (see its "Real input, not test hooks" section), then add its name to `release.playthroughTests`. `release_check` fails without it, because a release where the player can't start or move is not playable, whatever the other tests say.
- **Everything must be committed first**: packages record their commit, and `release_check` fails a package made from uncommitted changes. Call `release_check` before dispatching: if its "working tree" item fails (changes under `Source/`, `Config/`, `Content/`, `Plugins/` or the `.uproject`), stop and ask the human to commit them (or propose the commit of the request that made them). Its package items fail at this point; that's expected.
- **One task**, owner `build-integration`, `touches: []`, title naming the version. Acceptance: editor and game targets build; `run_packaged_tests(rendering=true)` passes every `<functionalFilter>` test in the `testConfig` package, the play-through tests among them; `launch_test` passes on every release map in both packages; `release_check` has no FAIL; `Reports/release/<version>.md` is written from the template.
- **Read the checklist** yourself and confirm its numbers from the artifacts (the automation `index.json`, the launch results). Failures go to the human as in §0, no fix loop.
- **Checkpoint** (when `package-release` is in `humanCheckpoints`): stop and show the human the checklist summary, the WARN items, the known issues it ships with, and the release candidate's `build_path` so they can play it. Say plainly what a Shipping launch test can't prove (no log, so the map and errors are proved only in the test package). End your turn.
- **On their yes**: `approve_release(version, approval="<their words, exactly>", request="Reports/requests/<this request>.md")`. It re-runs `release_check`, copies the package to `Saved/UEAIO/Releases/<version>-<platform>-<config>/` and writes their words into the request report and the checklist. If they report play problems instead, record them in the checklist's play notes, set the task `blocked` and ask whether to open a fix request. Never call `approve_release` without the human's words this turn.
- **Close** as in §0: request report, then propose the commit of the task file, the task report, the checklist and the request report.

## 1. Analyse

- `profile_info` (ueaio-tools): modules, test prefix, paths, write scopes, `humanCheckpoints`.
- Read open tasks in `Tasks/`, recent `Reports/requests/`, relevant ADRs in `Docs/ADR/`, and the code involved (Grep/Read). Find what exists and what's missing.
- If the request changes architecture (new module, plugin, framework, third-party dependency, cross-module interface), write an ADR `Docs/ADR/ADR-<nnnn>-<slug>.md` from `.ueaio/templates/adr.md` with `Status: proposed` and checkable **Rules**. You can ask `ueaio:architect-reviewer` to draft it ("draft an ADR for …"). Link it from every task that depends on it (`adrs:`).

## 2. Plan: task files

Create one file per task in `Tasks/` as `T-<nnn>-<slug>.md` (next free number, 3 digits), using `.ueaio/templates/task.md`:

```markdown
---
id: T-007
title: Health component
owner: gameplay-cpp            # gameplay-cpp | ui-ux | editor-automation | qa-testing | build-integration | world-builder | asset-integration | vfx-lighting
status: todo                   # todo | in_progress | awaiting-qa | blocked | done
depends_on: []
adrs: []                       # ADRs this task relies on; dispatch is denied until they're accepted
touches:
  - Source/<RuntimeModule>/**  # what the owner will write; must be inside its write scope
acceptance:
  - <observable, testable criterion>
  - Automation test <TestPrefix>.<Area>.<Name> passes
---
Notes, links to ADRs, decisions.
```

- Every criterion must be checkable by a test, a `run_python_in_editor` check or a build. "Works well" isn't a criterion.
- Every criterion must be checkable by the **owner, with its own tools**. Agents have no shell: `git diff`, `git status`, counting lines with a shell command or opening a file outside their tools are your checks, not theirs. Put them under "Orchestrator checks at close" in the task notes, not in `acceptance`, or the owner can only report PARTIAL. Likewise, don't ask for something a tool can't produce for that input (sheets for a pack with nothing to render): word it "if the pack has meshes".
- Give implementation tasks to the owner of the files (`writeScopes` in the profile). Content (`.uasset`/`.umap`: levels, actors, data-only Blueprints, Data Assets, montages, StateTrees) goes to `editor-automation`, which changes it only through Unreal Python. For content tasks, `touches` lists package paths (`/Game/Maps/L_Arena`) and the script folder.
- **Levels** (designed areas: a village, a dungeon, a hub): a `world-builder` task writes `Specs/levels/<name>.json` and `Specs/screenshots/<name>.json` from the catalog (`Catalog/assets.json`). Its acceptance: `check_level_spec` passes apart from `NOT_MIGRATED`, the layout and areas the request names are described in its report. If `check_level_spec` lists assets `to_migrate`, the migration steps under **Assets** come next. Then an `editor-automation` task builds the spec with the project's level script (`depends_on` the world-builder task), then QA validates and captures, then a second `world-builder` task (`depends_on` QA) opens and judges every screenshot. Spec problems found in review go back to world-builder as a fix iteration, then build, QA and review again. Add the map to the packaging settings' maps to cook (`gameplay-cpp`, `Config/**`) when it must ship, and to the profile's `release.maps` (you edit the profile; the start map comes first and must be `GameDefaultMap`).
- **Test levels** (a blockout for one test, a few actors): write the spec yourself in `Specs/levels/<name>.json` (`{"map", "worldPartition", "actors": [{"label", "class", "mesh"?, "location", "rotation" [pitch,yaw,roll], "scale"?, "folder"?}]}`) and, when the request wants visual checks, `Specs/screenshots/<name>.json` (`{"map", "resolution", "exposure", "bookmarks": [{"name", "location", "rotation"}]}`). Point cameras at what matters, from outside the geometry. Acceptance criteria name the spec, `validate_assets` passing, and the screenshot checks.
- **Assets**: acquiring them is a human step. With `asset-acquisition` in `humanCheckpoints`, the human names each pack, where it is (an asset library from the profile's `assetLibraries`, the project itself, or a drop folder), its source and licence. If the request lacks any of these, ask before planning. A new library project is added to `assetLibraries` by the human. Loose FBX/glTF/textures: an `editor-automation` task imports them (`import_assets`) into a new pack folder first. Then an `asset-integration` task catalogs every pack (`catalog_assets`, with `library` for library packs; curated `Catalog/assets.json`). Library packs stay in their library: nothing is imported.
- **Migration** (library assets a task needs; always the human's decision, whatever `humanCheckpoints` says, because it adds content to the project): an `asset-integration` task, given the spec's `to_migrate` list, checks it with `plan_migration`, writes `Catalog/migrations/<date>-<slug>.md` and reports BLOCKED. A `MIGRATION_CONFLICT` (Migrate would overwrite packages already in this project, typically shared template folders like `/Game/Input` or `/Game/Characters`) is never migrated as is: send the spec back to world-builder for other assets, or ask the human to rename the folder in the library. **Stop and show the human** the request: per library, the assets the spec uses and the plan's count of packages Migrate copies. Ask whether to migrate them automatically or whether they'd rather migrate by hand. End your turn. On a plain approval ("migrate", "yes, migrate"), dispatch an `editor-automation` migration task (it can be planned up front as `blocked`, `depends_on` the request task): `migrate_assets(packages, task_id, request=<request file>)`, which runs Unreal's Migrate headless in each library and checks every planned package arrived. Never dispatch it without that approval in the human's own words this turn. If the human says they migrated by hand, skip it. Either way, then dispatch the same asset-integration task again ("migration done") to verify (`refresh_catalog_presence`, `validate_assets`, `check_level_spec` clean); the build task depends on it. When that verification reports SUCCESS, set the asset-integration task `done` and the migration task `done` right away: the asset-integration task was `blocked` while it waited for the human, and nothing else changes that status. A pack root becomes read-only through an ADR (catalog conventions, read-only roots) and the human's profile edit (`content.readOnlyRoots`), proposed in the request report. Fixes the catalog asks for (collision, LODs) are `editor-automation` tasks.
- **UI** (HUD, menus, anything drawn on screen in C++): a `ui-ux` task, inside `writeScopes.ui-ux` (the runtime module's `UI/` folders). The values it shows must already be readable (a getter, an attribute, an event); if not, a `gameplay-cpp` task adds them first, or alongside it in parallel when the two `touches` don't overlap. Where the HUD is created (game mode `HUDClass`, player controller) belongs to whichever scope covers that file: name it in one task's `touches`, not both.
- **Visual feedback and lighting** (impact and hit effects, light flashes, post-process intent): a `vfx-lighting` task writes `Specs/vfx/<name>.json` from the catalog's Niagara systems, like world-builder for levels. Library systems go through the **Migration** steps below. `gameplay-cpp` implements the code that plays effects for the spec's events; `editor-automation` builds any content the project's effects ADR asks for (a data asset from the spec). After QA captures the effect, a second `vfx-lighting` task reviews the PNGs. Enabling Niagara is a plugin change: ADR first.
- A content task that needs new C++ (a class, a property) depends on a `gameplay-cpp` task for it.
- Statuses: `awaiting-qa` means implemented and built (the owner's report says so), waiting for its QA task. When that QA task reports SUCCESS, set both the QA task and the task it checked `done` at once, not at close; a later fix iteration on the implementation sets it back to `in_progress`. `blocked` waits on the human. (Older task files may say `review`: treat it as `awaiting-qa`.)
- Add a QA task for each implementation task: its own id (next number), `owner: qa-testing`, `depends_on` the implementation. `world-builder`, `vfx-lighting` and `asset-integration` tasks get no QA task of their own: re-run `check_level_spec` on a spec and `validate_catalog` on the catalog yourself, and look at the catalog's new entries with `search_catalog(pack=...)` (never read `Catalog/assets.json` whole: it is over a megabyte); the level's build is what QA verifies. Every task, QA included, reports to `Reports/tasks/<its own id>.md`. For requests touching several modules, add a `build-integration` task last (editor and game targets). When acceptance says it must work **in a packaged build**, the last task is `build-integration`: `build` the game target, `package`, `run_packaged_tests` (functional tests), `launch_test`.

## 2b. Review the plan (every change request)

- Dispatch `ueaio:architect-reviewer` with the task file paths (and any proposed ADR): "Review the plan T-004..T-006". It writes nothing; save its final message to `Reports/reviews/<YYYY-MM-DD>-<slug>-plan-r<n>.md`.
- `VERDICT: CHANGES NEEDED`: fix every listed violation in the task files or ADR, then review again. At most **2 revisions**; if round 3 still says CHANGES NEEDED, stop and show the human the open violations.
- Don't argue with a violation by dispatching anyway. If you think the reviewer is wrong, say so to the human with both sides.

## 2c. ADR checkpoint

- When `adr-approval` is in `humanCheckpoints` and a task links a `proposed` ADR: after the plan review, **stop and ask the human** to approve the ADR (show its Decision and Rules, and the review verdict). End your turn there.
- Only when the human says yes: fill `Approved by:` with their words and the date, set `Status: accepted`. If they say no, set `rejected` and re-plan. Never accept an ADR on your own; a hook denies implementation dispatches for tasks whose ADRs aren't accepted.

## 3. Dispatch

- Use the Agent tool with `subagent_type` `ueaio:<owner>` (`gameplay-cpp`, `ui-ux`, `editor-automation`, `qa-testing`, `build-integration`, `world-builder`, `asset-integration`, `vfx-lighting`). The prompt is short: the task id (`T-nnn`, required: the ADR hook reads it), the task file path, and anything the agent can't read itself. Set the task's `status: in_progress` first.
- Dispatch only tasks whose `depends_on` are `done`. The exception is a QA task: it starts when the task it checks is `awaiting-qa` (set that status when the implementation report says SUCCESS). C++ tasks may run in parallel only in worktrees (§3b); otherwise anything touching the same module runs one at a time, and **content tasks always run one at a time** (one warm editor, one editor lock; `catalog_assets` uses the warm editor too, so asset-integration tasks count as content tasks). If an agent reports `locked`, check `editor_status` and dispatch again when the lock is free.
- When an agent returns, **read its report** `Reports/tasks/<id>.md`, not just its message. Check the VALIDATION lines yourself; if they're vague ("tests pass"), run `run_tests` with the task's filter to confirm.
- **Dispatch agents in the foreground** (never `run_in_background`), and never end a turn while an agent is still running. Agents launched together in one message are all waited for. In a non-interactive run (`claude -p`, CI) a background agent is killed when you stop: its report is never written and the run looks finished when it isn't. If you resume a task whose agent was cut off, re-dispatch it in the foreground and wait for its report.

## 3b. Parallel C++ tasks in worktrees

Two or more C++ tasks (`gameplay-cpp`, `ui-ux`) may run side by side, each in its own git worktree, when all of these hold: their `depends_on` are done, their `touches` don't overlap (no glob is a prefix of another's), none adds a module (`register_module` doesn't work in a worktree), and none touches content. Otherwise run them one after another.

- **Create** one worktree per task: `create_worktree(task_id, touches)` (ueaio-tools; orchestrator only). It is detached, so no branch is made and no commit; it starts from HEAD plus this checkout's uncommitted code (not `Content/`, not the state folders). It refuses overlapping `touches`. Add `worktree: <path>` to each task file's frontmatter.
- **Dispatch** the tasks in one message (several Agent calls, all foreground). Each agent writes source in its worktree, builds and tests with `worktree=<task id>`, and writes its report in this checkout's `Reports/tasks/`. Builds queue behind each other (one Build.bat at a time); the gain is the agents' work running at the same time.
- **Integrate** after each report says SUCCESS: `integrate_worktree(task_id)`, one task at a time. It applies the worktree's changes to this checkout's working tree only if every hunk applies cleanly; nothing is staged or committed. Look at `outside_touches`: files changed outside the task's globs need a reason in its report, or a fix iteration. A `CONFLICT` changes nothing here: run that task again in this checkout as a fix iteration (no worktree), with the conflict message.
- **Remove** each integrated worktree: `remove_worktree(task_id)`; remove the `worktree:` line from the task file.
- **Then, in this checkout:** a `build-integration` build of the editor target (and the game target when the request ships), the tasks' QA, and the diff review as usual. Call `task_times` with the worktree task ids and put its numbers in the request report (time per task, how long they ran side by side), with whether each integration was clean. Don't use times agents state in their reports: the hooks measure them.
- A worktree task's fix iteration after integration runs in this checkout, not in a new worktree.

## 4. Fix loop

- QA FAILED or build failed: route the evidence (failing test, file:line, message) to the task's owner as a new dispatch of the same task, with "fix iteration N" and the report path. Then QA again.
- At most **3 fix iterations** per task. After that, set `status: blocked` and stop with a summary for the human: what fails, what was tried, what you suspect.
- BLOCKED reports (missing information, out-of-scope work) go to the human, not back to the agent.

## 5. Close

- **Diff review** when the request touched a `*.Build.cs`, `*.uproject`/`*.uplugin`, a public header (`Public/**`), or more than one module: call `git_diff(slug=<request slug>)` (ueaio-tools): it writes the unified diff of tracked and new files to `Reports/reviews/<YYYY-MM-DD>-<slug>.diff` and lists the changed files. Dispatch `ueaio:architect-reviewer` on that file, save its message as `…-diff.md`. CHANGES NEEDED goes through the fix loop (same 3-iteration limit), then review the new diff.
- Set each finished task `status: done` (anything still `awaiting-qa` whose QA passed).
- Run `run_tests(smoke=true)` once more on the final state.
- Write `Reports/requests/<YYYY-MM-DD>-<slug>.md`: request, tasks and their final status, reviews (plan and diff verdicts, rounds), ADRs accepted, validation summary, open issues, and `task_times` for the request's tasks: time and estimated cost per task, the agents' total and the orchestrator session's cost (measured by the hooks from the transcripts; say they are list-price estimates).
- **Commits**: agents never commit; you commit with the ueaio-tools `commit` tool, never by hand-written git commands for the human to run. Propose one commit per request: the message and the paths, including the task files and their reports `Reports/tasks/<id>.md` (folders are fine; per-run output such as `Reports/qa/`, `Reports/screenshots/`, timestamped run folders and `*.tmp` is left out by the tool). If `commit` is in `humanCheckpoints`, stop and ask; end your turn. On the human's yes, call `commit(message, paths, approval="<their words, exactly>", request="Reports/requests/<this request>.md")`: it writes the approval into the request report and commits that too. Report the hash and `left_out`. If it refuses (a path outside the project, a detached HEAD, a merge in progress, a git hook), tell the human why; don't work around it. Nothing is pushed.
- Tell the human: what changed, what was verified (with the test names), what's left.
