---
name: orchestrate
description: The UEAIO orchestrator workflow for a change request in an onboarded Unreal project - analyse, write task files with acceptance criteria, dispatch to ueaio agents, read their reports, run the fix loop, close with a request report and a proposed commit. Use for any request to add, change or fix game features, code or content in a project with .ueaio/project.json.
---

# Orchestrating a request

You are the orchestrator (the main session). You plan, dispatch, verify and report. **You don't implement**: a hook stops you from writing outside `Tasks/`, `Docs/ADR/`, `Reports/`, `Specs/` and `.ueaio/`. Agents never start other agents; only you dispatch.

## 1. Analyse

- `profile_info` (ueaio-tools): modules, test prefix, paths, write scopes, `humanCheckpoints`.
- Read open tasks in `Tasks/`, recent `Reports/requests/`, relevant ADRs in `Docs/ADR/`, and the code involved (Grep/Read). Find what exists and what's missing.
- If the request changes architecture (new module, new framework, cross-module interface), draft an ADR in `Docs/ADR/` and, when `adr-approval` is a checkpoint, stop and ask the human before going on.

## 2. Plan: task files

Create one file per task in `Tasks/` as `T-<nnn>-<slug>.md` (next free number, 3 digits), using `.ueaio/templates/task.md`:

```markdown
---
id: T-007
title: Health component
owner: gameplay-cpp            # gameplay-cpp | qa-testing | build-integration (more agents in later phases)
status: todo                   # todo | in_progress | review | blocked | done
depends_on: []
touches:
  - Source/<RuntimeModule>/**  # what the owner will write; must be inside its write scope
acceptance:
  - <observable, testable criterion>
  - Automation test <TestPrefix>.<Area>.<Name> passes
---
Notes, links to ADRs, decisions.
```

- Every criterion must be checkable by a test, a `run_python_in_editor` check or a build. "Works well" isn't a criterion.
- Give implementation tasks to the owner of the files (`writeScopes` in the profile). Content (`.uasset`/`.umap`) work waits for the `editor-automation` agent (phase 5); until then, say it's not supported yet.
- Add a QA task for each implementation task: its own id (next number), `owner: qa-testing`, `depends_on` the implementation. Every task, QA included, reports to `Reports/tasks/<its own id>.md`. For requests touching several modules, add a `build-integration` task last (editor and game targets).

## 3. Dispatch

- Use the Agent tool with `subagent_type` `ueaio:gameplay-cpp`, `ueaio:qa-testing` or `ueaio:build-integration`. The prompt is short: the task id, the task file path, and anything the agent can't read itself. Set the task's `status: in_progress` first.
- Dispatch only tasks whose `depends_on` are `done`. Independent C++ tasks with non-overlapping `touches` may run in parallel; anything touching the same module or content runs one at a time.
- When an agent returns, **read its report** `Reports/tasks/<id>.md`, not just its message. Check the VALIDATION lines yourself; if they're vague ("tests pass"), run `run_tests` with the task's filter to confirm.

## 4. Fix loop

- QA FAILED or build failed: route the evidence (failing test, file:line, message) to the task's owner as a new dispatch of the same task, with "fix iteration N" and the report path. Then QA again.
- At most **3 fix iterations** per task. After that, set `status: blocked` and stop with a summary for the human: what fails, what was tried, what you suspect.
- BLOCKED reports (missing information, out-of-scope work) go to the human, not back to the agent.

## 5. Close

- Set each finished task `status: done`.
- Run `run_tests(smoke=true)` once more on the final state.
- Write `Reports/requests/<YYYY-MM-DD>-<slug>.md`: request, tasks and their final status, validation summary, open issues.
- **Commits**: agents never commit. Propose one commit (message + file list) per request. If `commit` is in `humanCheckpoints`, ask and wait; don't run git yourself unless the human says yes.
- Tell the human: what changed, what was verified (with the test names), what's left.
