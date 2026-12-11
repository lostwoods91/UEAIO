# UEAIO design documentation

**UEAIO (Unreal Engine AI Orchestrator)** turns Claude Code into the coordinator of a small team of specialized agents that develop an Unreal Engine project end to end: request → plan → code → content → build → test → fix → report. All Unreal work is headless, done through UnrealBuildTool, UnrealEditor-Cmd, the Unreal Python API and the Automation Tool, never by editing serialized assets directly.

UEAIO is distributed as a **Claude Code plugin** and does not know about any particular game. Each target Unreal project declares what UEAIO needs (engine path, `.uproject`, modules, test prefix, write scopes) in a profile file, `.ueaio/project.json`. The first target is a reference pilot project used to validate the pipeline; it is described separately and nothing in the plugin depends on it.

## Reading order

| # | Document | What it covers |
|---|---|---|
| 01 | [Overview](01-overview.md) | Goals, principles and key design choices |
| 02 | [Architecture](02-architecture.md) | Layers, plugin/profile split, data flow |
| 03 | [Agents](03-agents.md) | Agent roster, tools, write scopes, report contract |
| 04 | [Target project profile](04-target-project-profile.md) | The agnostic contract: `.ueaio/project.json` schema and project conventions |
| 05 | [ueaio-tools MCP server](05-ueaio-tools-mcp.md) | Typed tool layer over UBT, UnrealEditor-Cmd, UAT; warm editor; editor lock |
| 06 | [Enforcement](06-enforcement.md) | Hooks, permissions, git and LFS policy |
| 07 | [Workflow](07-workflow.md) | Phases of a request, task files, reports, the fix loop |
| 08 | [Headless content authoring](08-headless-content.md) | How each asset type is produced without the editor UI |
| 09 | [Roadmap](09-roadmap.md) | Incremental phases, spikes, exit criteria |
| 10 | [Open decisions](10-open-decisions.md) | Choices each target project must make |
| — | [Development setup](dev-setup.md) | Requirements, running the plugin and its tests, implementation notes |
| — | [Reference pilot project](reference-pilot.md) | Reference target used to validate UEAIO |

## Status

**Version 0.1.0: every phase of the [roadmap](09-roadmap.md) (0–10) is done.** The pilot's vertical slice was built without opening the editor by hand and released as 0.1.0: a playable Win64 Shipping build (main menu, village, dungeon, win and game-over), 56/56 packaged tests with a real-input play-through, approved by the human after playing it. Open items are in the roadmap's backlog.

By phase:

- **0–1, foundation:** plugin skeleton, profile schema and loader, the `ueaio-tools` MCP server (`profile_info`, `build`, `run_tests`, cold `run_python_in_editor`, `log_excerpt`) and the first version of `ueaio:init`.
- **2, feasibility spikes:** every risky asset type has a proven approach (see [08](08-headless-content.md)); the recipes are in the `ueaio:unreal-python` skill.
- **3, core loop:** `gameplay-cpp`, `qa-testing` and `build-integration` agents, the `ueaio:orchestrate` workflow and the enforcement hooks took "Add a Health component with tests" from request to a green report with no human help.
- **4, review and ADRs:** `architect-reviewer` reviews every plan and risky diffs against the project's ADRs, ADRs carry checkable Rules, and a hook holds implementation dispatches until the human accepts the ADRs they depend on.
- **5, content automation:** the `editor-automation` agent changes content through a warm headless editor (well under a second per script) behind an editor lock; `query_assets`, `validate_assets` (with project validators) and `capture_screenshot` (with baselines) check the result; new modules, plugins and write scopes go through ADR-gated tools.
- **6–7, player and enemy slices (pilot):** movement, camera, stamina, dodge, melee, death and respawn on GAS; enemies with patrol, notice, chase and attack on a StateTree. Packaged 42/42 functional tests, including an AI killing the player and the player killing an AI.
- **8, world and assets:** `world-builder` and `asset-integration` agents, the `ueaio:level-design` skill, an asset catalog (`catalog_assets`, `templates/catalog.schema.json`) built from asset library projects without importing them, migration on demand (`migrate_assets`, `NOT_MIGRATED`, `refresh_catalog_presence`), an import pipeline for loose files (`import_assets`) and `check_level_spec`. The pilot's village and dungeon were designed as specs, built, cooked and reviewed from screenshots.
- **9, presentation and parallelism:** `ui-ux` and `vfx-lighting` agents, the `ueaio:commonui` skill, git worktrees for parallel C++ tasks (two ran side by side and merged cleanly), hook-measured task times and costs (`task_times`), and a gated `commit` tool.
- **10, vertical slice:** `package`, `launch_test`, `run_packaged_tests`, `release_check`, `approve_release` and the release checklist; packaged tests run offscreen with a renderer, and a real-input play-through must pass before a human plays.

See [dev-setup.md](dev-setup.md) to run it.

## Conventions used in these docs

- `<Project>`, `<RuntimeModule>`, `<EditorModule>`, `<TestPrefix>` are placeholders filled from the target profile.
- `ueaio:<name>` is a plugin-namespaced agent or skill.
- Paths like `Tasks/` or `Reports/` are relative to the target project root unless stated otherwise; all of them are configurable in the profile.
