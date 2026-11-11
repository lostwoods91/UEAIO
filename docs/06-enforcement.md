# 06 — Enforcement

Rules that matter are enforced mechanically. Agent prompts state the rules too, but the hooks and the tool layer are what make them hold.

## Hooks (shipped with the plugin)

All hook scripts locate the target profile first. Without a profile they do nothing.

| Hook | Trigger | Rule |
|---|---|---|
| `block-binary-assets` | PreToolUse on Write, Edit, Bash | Deny any direct write, move or delete of `*.uasset`, `*.umap`, `*.ubulk`, `*.uexp` (Bash commands are scanned for these extensions with write-like verbs). Content changes go through `ueaio-tools`. |
| `enforce-write-scope` | PreToolUse on Write, Edit | The calling agent may only write paths matching `writeScopes.<agent>` in the profile. The orchestrator may write `Tasks/`, `Docs/ADR/`, `Reports/`. |
| `restrict-engine-calls` | PreToolUse on Bash | Deny direct calls to `UnrealEditor*.exe`, `Build.bat`, `RunUAT.bat`, `UnrealBuildTool.exe`; point to the ueaio-tools equivalent. |
| `restrict-packaging` | PreToolUse on `ueaio-tools.package` / `cook` | Only `build-integration` (or the orchestrator) may package. |
| `require-report` | SubagentStop | Reject completion if `Reports/tasks/<task-id>.md` is missing or lacks `STATUS` and `VALIDATION`. |
| `protect-readonly-content` | PreToolUse on `ueaio-tools.run_python_in_editor` | Scripts declaring writes under `content.readOnlyRoots` are refused. (Implemented server-side in phase 2: `run_python_in_editor` parses the packages actually saved and fails the call if any is under a read-only root. The hook adds a pre-check in phase 3.) |
| `session-context` | SessionStart | Inject a summary of the profile, open tasks, current editor lock and last build/test status. |

## Permissions

- Agents' `tools` frontmatter lists only what they need (see [03](03-agents.md)).
- Plugin settings deny network tools to implementation agents by default; research (docs lookup) is done by the orchestrator.
- Destructive git operations (`reset --hard`, `push --force`, branch deletion) are denied to all agents.

## Git policy

- **LFS** for `*.uasset`, `*.umap` and other binaries; **LFS locking** on when `git.lockContent` is true. `editor-automation` takes LFS locks on packages it will modify and releases them on commit.
- **Commits**: agents never commit. The orchestrator proposes one commit per completed task (message + file list) and waits for the human when `commit` is a checkpoint.
- **Branches/worktrees**: C++-only tasks with non-overlapping scopes may run in separate git worktrees. Each worktree needs its own build, so this is used only when the speed-up beats the extra compile (see roadmap phase 10). Content tasks always run in the main working copy behind the editor lock.
- **Shared DDC** (local or network path) is recommended so worktrees and cold editor runs don't rebuild derived data.

## What a human must still do

Some steps can't or shouldn't be automated; they are `humanCheckpoints` in the profile:

- Approving ADRs that change architecture.
- Acquiring assets (FAB has no automated download API; licences must be checked by a person).
- Approving commits and merges.
- Approving release packages.
