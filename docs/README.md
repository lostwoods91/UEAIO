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

Phases 0–1 of the [roadmap](09-roadmap.md) are implemented: plugin skeleton, profile schema and loader, the `ueaio-tools` MCP server with `profile_info`, `build`, `run_tests`, cold `run_python_in_editor` and `log_excerpt`, and the first version of `ueaio:init`. Phase 2 (feasibility spikes) is done: every risky asset type has a proven approach (see [08](08-headless-content.md)), and the recipes are in the `ueaio:unreal-python` skill. Phase 3 (core loop) is done: `gameplay-cpp`, `qa-testing` and `build-integration` agents, the `ueaio:orchestrate` workflow and the enforcement hooks took "Add a Health component with tests" from request to a green report with no human help. Phase 4 (review and ADRs) is done: `architect-reviewer` reviews every plan and risky diffs against the project's ADRs, ADRs carry checkable Rules, and a hook holds implementation dispatches until the human accepts the ADRs they depend on. Phase 5 (content automation) is done: the `editor-automation` agent changes content through a warm headless editor (well under a second per script) behind an editor lock, `query_assets`, `validate_assets` (with project validators) and `capture_screenshot` (with baselines) check the result, and new modules, plugins and write scopes go through ADR-gated tools. Phases 6 and 7 (player and enemy slices) are done in the pilot. Phase 8 (world and assets) has its plugin side: `world-builder` and `asset-integration` agents, the `ueaio:level-design` skill, an asset catalog (`catalog_assets`, `templates/catalog.schema.json`) built from asset library projects without importing them, migration on demand (`NOT_MIGRATED`, `refresh_catalog_presence`), an import pipeline for loose files (`import_assets`) and `check_level_spec`. See [dev-setup.md](dev-setup.md) to run it.

## Conventions used in these docs

- `<Project>`, `<RuntimeModule>`, `<EditorModule>`, `<TestPrefix>` are placeholders filled from the target profile.
- `ueaio:<name>` is a plugin-namespaced agent or skill.
- Paths like `Tasks/` or `Reports/` are relative to the target project root unless stated otherwise; all of them are configurable in the profile.
