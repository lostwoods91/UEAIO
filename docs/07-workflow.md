# 07 — Workflow

Every request follows the same repeatable process. State lives in files in the target repo, so a new session (or a compacted one) can resume from `Tasks/` and `Reports/`.

## Phases

### 1. Analysis (orchestrator)

- Load the profile; read `git status`, open tasks, last build/test reports, relevant ADRs.
- Look at existing code and content for the systems involved (`query_assets`, grep).
- Identify what is already implemented, what depends on what, and which assets exist.

### 2. Planning (orchestrator + architect-reviewer)

- Write a plan: tasks, owner agent, dependencies, acceptance criteria, files/packages each task will touch.
- If architecture changes, draft an ADR (`Status: proposed`, with checkable **Rules**) and link it from the tasks (`adrs:`).
- `architect-reviewer` checks every plan; the review is saved to `Reports/reviews/`. On CHANGES NEEDED the orchestrator revises, at most twice, then escalates to the human.
- At the `adr-approval` checkpoint the orchestrator stops and asks; on a yes it records the human's words under **Approved by** and sets `accepted`. A hook denies implementation dispatches for tasks whose ADRs aren't accepted.

### 3. Implementation (agents)

- C++ tasks without open dependencies and with non-overlapping `touches` may run in parallel, each in a detached worktree (`create_worktree`; orchestrate §3b). Everything else runs one at a time.
- Content tasks run one at a time behind the editor lock; `editor-automation` changes content only through ueaio-tools, from specs in `Specs/levels/` and `Specs/screenshots/`: `world-builder` writes them for designed levels (and reviews the screenshots after QA), the orchestrator for small test levels. Asset packs are added by the human (`asset-acquisition`), usually to an asset library project (profile `assetLibraries`), and catalogued there by `asset-integration` in the target's `Catalog/assets.json` without importing them. When a spec uses library assets, the orchestrator stops and asks the human to approve migrating exactly those into the target, then `editor-automation` migrates them headless (`migrate_assets`), or the human migrates by hand; `asset-integration` verifies the migration before the level is built. Loose files are imported by `editor-automation` (`import_assets`).
- Each agent works only within its scope and ends with a report.
- Agents are dispatched in the foreground, and the orchestrator doesn't end a turn while one is running. In headless runs (`claude -p`, CI) a background agent is killed when the run stops, so its report is never written.

### 4. Integration (build-integration)

- Check that changes from parallel tasks fit together: module dependencies (`Build.cs`), includes, interface changes.
- Integrate worktrees, if used, with `integrate_worktree` (a clean apply or nothing), then build the editor target in the main checkout.

### 5. Build (build-integration)

- `ueaio-tools.build` for the editor target; game target and cook when the task affects runtime packaging.

### 6. Testing (qa-testing)

Validation can include: compilation, C++ automation tests (`tests.filter` / `smokeFilter`), functional tests in a map, `validate_assets`, missing reference checks, launch test, screenshot review, log scan for new errors and ensures.

### 7. Fix loop

1. QA reports failures with evidence.
2. The orchestrator identifies the responsible agent (by file ownership and error type).
3. That agent fixes the issue.
4. Build and tests run again.

The loop continues until acceptance criteria pass or the task is reported BLOCKED. Default limit: 3 fix iterations per task before the orchestrator escalates to the human with a summary.

### 8. Close (orchestrator)

- Risky diffs (`Build.cs`, `.uproject`/`.uplugin`, public headers, more than one module) get a diff review by `architect-reviewer`; CHANGES NEEDED goes through the fix loop.
- Update the task status, ADRs, known issues list.
- Write the request summary report.
- Propose a commit (checkpoint `commit`).

## Verification requests

A request that only checks the current state (run the tests, build, package and run the packaged tests, launch-test) changes nothing. It skips the plan review, the ADR checkpoint and the diff review. It is still one task (`touches: []`), owned by `qa-testing` for editor tests or `build-integration` for builds and packaged runs, and it closes with a task report and a request report. A failing check is reported to the human, who decides whether to open a fix request; there is no automatic fix loop.

## Release requests

A request to package a release is a verification request with one more step. The profile's `release` section names the release configuration, the configuration the packaged tests run in (Development when the release is Shipping, which strips automation), and the maps, start map first. Everything must be committed first. One `build-integration` task builds both targets, packages both configurations, runs the functional tests with a renderer in the test package (the play-through tests named in `release.playthroughTests` among them: real input from the start map, so a release where the player can't click Start or move fails `release_check`), launch-tests every release map in both packages, runs `release_check` and writes the checklist `Reports/release/<version>.md`. The orchestrator stops at the `package-release` checkpoint; on the human's yes, `approve_release` copies the release candidate to `Saved/UEAIO/Releases/<version>-<platform>-<config>/` and records their words.

## Dependencies

Tasks declare dependencies explicitly. Typical order:

```text
Architecture (ADR)
    |
    v
Gameplay interfaces (C++)
    |
    +--> Combat system
    +--> Enemy AI
    +--> Character animation logic
    |
    v
Content (data assets, level placement)
    |
    v
Integration build
    |
    v
QA
```

The orchestrator reads a task's report before starting anything that depends on it.

## Task file

`Tasks/T-<nnn>-<slug>.md`:

```markdown
---
id: T-014
title: Stamina cost for dodge
owner: gameplay-cpp
status: todo | in_progress | awaiting-qa | blocked | done
depends_on: [T-011]
adrs: [ADR-0012]          # ADRs the task relies on; must be accepted before dispatch
touches:
  - Source/<RuntimeModule>/Combat/**
acceptance:
  - Dodge consumes stamina from the profile-defined data asset
  - Dodge is refused when stamina < cost
  - Automation test <TestPrefix>.Combat.DodgeStamina passes
---

Notes, links to ADRs, decisions made during the task.
```

## Reports

- Per task: `Reports/tasks/<task-id>.md` (format in [03](03-agents.md#report-contract)).
- Build: `Reports/build/<timestamp>/` (summary + logs).
- QA: `Reports/qa/<timestamp>/` (automation JSON, screenshots, summary).
- Per request: `Reports/requests/<date>-<slug>.md`: what was asked, tasks, final status, open issues.
