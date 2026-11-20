# 06 — Enforcement

Rules that matter are enforced mechanically. Agent prompts state the rules too, but the hooks and the tool layer are what make them hold.

## Hooks (shipped with the plugin)

All hooks are subcommands of one standard-library script, `hooks/ueaio_hook.py`, wired in `hooks/hooks.json`. Each locates the target profile from the session's cwd first; without a profile it does nothing. A wiring mistake never fails the session (the script exits 0).

**Who is calling.** Claude Code adds `agent_type` (and `agent_id`) to hook input for tool calls made inside a subagent; plugin agents appear as `ueaio:<name>`. Calls from the main session have no `agent_type`: that's the orchestrator. SubagentStop input also carries `agent_type` and `last_assistant_message`. An Agent dispatch arrives as `tool_name: "Agent"` with `tool_input.subagent_type` and `tool_input.prompt`. (Verified on Claude Code 2.1.)

| Hook | Trigger | Rule | Status |
|---|---|---|---|
| `block-binary-assets` | PreToolUse on Write, Edit, MultiEdit, NotebookEdit, Bash, PowerShell | Deny writing `*.uasset`, `*.umap`, `*.ubulk`, `*.uexp`, `*.upk`, and shell commands that mention those extensions together with a write-like verb (rm, mv, cp, Remove-Item, `>`, `git checkout/restore`, …). Reading and listing are allowed. | phase 3 |
| `enforce-write-scope` | PreToolUse on Write, Edit, MultiEdit, NotebookEdit | A subagent may only write paths matching `writeScopes.<agent>` (globs, `**` for any depth); agents that must report may also write `Reports/tasks/**`, and `build-integration` writes the release checklist in `Reports/release/**`; agents without a scope write nothing in the project, and nothing outside it except inside a task worktree registered by `create_worktree` (`.ueaio/cache/worktrees.json`), where the same scope applies relative to the worktree root (reports stay in the main checkout). The orchestrator may write `Tasks/`, `Docs/ADR/`, `Reports/`, `Specs/`, `.ueaio/`, `CLAUDE.md` and `.claude/launch.json` (to start `ueaio:watch`) inside the project. | phase 3 |
| `restrict-engine-calls` | PreToolUse on Bash, PowerShell | Deny direct calls to `UnrealEditor*`, `Build.bat`, `RunUAT`, `UnrealBuildTool`; point to the ueaio-tools equivalent. | phase 3 |
| `restrict-packaging` | PreToolUse on ueaio-tools `package`, `launch_test`, `run_packaged_tests`, `import_assets`, `migrate_assets`, `create_worktree`, `integrate_worktree`, `remove_worktree`, `commit`, `approve_release` | Only `build-integration` (or the orchestrator) may package or launch; `qa-testing` may also run tests in an existing package. Only `editor-automation` (or the orchestrator) may import or migrate assets (phase 8). Only the orchestrator creates, integrates and removes worktrees and commits (phase 9), and approves releases (phase 10). | phase 6 |
| `guard-editor-python` | PreToolUse on ueaio-tools `run_python_in_editor` | Editor Python changes content through Unreal APIs only. The inline `code` (or the `script_path` file) is parsed; writing files (`open` with a write mode, `write_text`/`write_bytes`, `os.remove`/`rename`/`replace`, …), importing `subprocess`/`shutil`/`ctypes`/`importlib`, and `exec`/`eval` are denied, because they would get around `enforce-write-scope`. Reading files is allowed. A guard against shortcuts, not a sandbox. | phase 6 |
| `protect-profile` | PreToolUse on Write, Edit, MultiEdit | Deny any change to `writeScopes` or `humanCheckpoints` in `.ueaio/project.json`, from the orchestrator or an agent (the parsed JSON before and after is compared; other profile fields may change). Only the human edits these; a new module's write scope is added by `register_module` under an accepted ADR. | phase 5 |
| `record-dispatch` | PreToolUse on Agent/Task (main session) | Appends a start entry (task ids from the dispatch prompt, agent, the orchestrator's transcript path) to `.ueaio/cache/task-times.jsonl`; `require-report` appends the end entry with the report's STATUS and the agent's transcript path when the agent stops. `task_times` (ueaio-tools) and the watch page read it for time and estimated cost: the orchestrator has no clock or meter. Never denies. | phase 9 |
| `require-adr-approval` | PreToolUse on Agent/Task (main session) | With `adr-approval` in `humanCheckpoints`: a dispatch to an implementation agent must name its task id (`T-nnn`) in the prompt, and every ADR the task links in `adrs:` must exist with `Status: accepted`. Otherwise it's denied and the orchestrator is told to ask the human. The orchestrator still edits the status itself, so this guards against skipping the question, not against a dishonest orchestrator. | phase 4 |
| `require-report` | SubagentStop | For `architect-reviewer`: the final message must have a `VERDICT: APPROVE` or `VERDICT: CHANGES NEEDED` line. For reporting agents: the final message must contain `TASK: <id>` and `Reports/tasks/<id>.md` must exist with `STATUS:` and `VALIDATION:`. Otherwise the agent is told to write it and continue. On a second stop it isn't blocked again (no loops); a system message flags the missing report to the orchestrator. When the agent stops, the editor lock held by its task is released (phase 5). | phase 3 |
| `protect-readonly-content` | — | Saves under `content.readOnlyRoots` are refused server-side: `run_python_in_editor` parses the packages actually saved and fails the call. No separate hook needed. | phase 2 |
| `session-context` | SessionStart | Inject the profile name, the orchestrator role (load `ueaio:orchestrate`), open tasks, ADRs still `proposed` (phase 4) and the editor lock. | phase 3 |

## Permissions

- Agents' `tools` frontmatter lists only what they need (see [03](03-agents.md)).
- Plugin settings deny network tools to implementation agents by default; research (docs lookup) is done by the orchestrator.
- Destructive git operations (`reset --hard`, `push --force`, branch deletion) are denied to all agents.

## Git policy

- **LFS** for `*.uasset`, `*.umap` and other binaries; **LFS locking** on when `git.lockContent` is true: lockable files are checked out read-only, and `editor-automation` calls `checkout_content` (which runs `git lfs lock`) for packages it will modify. Without an LFS lock server (no remote) the tool only clears the read-only flag and warns. Locks are released when the human commits and unlocks.
- **Commits**: agents never commit. The orchestrator proposes one commit per request (message + paths) and, when `commit` is a checkpoint, waits for the human's yes; then it calls the ueaio-tools `commit` tool (orchestrator only, hook) with the human's words. The tool commits only those paths, leaves per-run output out, records the approval in the request report inside the same commit, refuses a detached HEAD or a merge in progress, and never amends, pushes or branches. Like the ADR checkpoint, this guards against skipping the question, not against a dishonest orchestrator.
- **Worktrees** (phase 9): C++ tasks with non-overlapping `touches` may run side by side, each in a **detached** git worktree made by `create_worktree` (orchestrator only). No branch is created and nothing is committed: `integrate_worktree` applies the worktree's changes to the main working tree, only if they apply cleanly, and the human commits the request as usual. Content tasks always run in the main working copy behind the editor lock. Each worktree builds its own `Intermediate/` and `Binaries/` (46 s cold on the pilot), and builds queue machine-wide (one `Build.bat` at a time), so the gain is the agents' work overlapping, not compile time.
- **Shared DDC**: a launcher engine already uses the machine-wide Zen DDC for every checkout (checked in a worktree on UE 5.8). A team or a source build may add a shared network DDC in the project's `DefaultEngine.ini`; UEAIO needs no setting for it.

## What a human must still do

Some steps can't or shouldn't be automated; they are `humanCheckpoints` in the profile:

- Approving ADRs that change architecture.
- Acquiring assets (FAB has no automated download API; licences must be checked by a person).
- Approving commits and merges.
- Approving release packages: the orchestrator stops at `package-release` with the release checklist (`Reports/release/<version>.md`) and the release candidate's path so the human can play it; only on their yes does it call `approve_release` with their words, which re-checks the release and copies the package to `Saved/UEAIO/Releases/`. Like the commit checkpoint, this guards against skipping the question, not against a dishonest orchestrator.
