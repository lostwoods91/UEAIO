# 03 — Agents

## Design rules

- An agent exists to get a **separate context** and a **restricted tool set**. If neither is needed, use a skill instead of a new agent.
- Agents never start other agents and never change global priorities. Only the orchestrator dispatches.
- Each agent's write scope comes from the target profile (`writeScopes.<agent>`), enforced by hooks.
- Each agent ends with the standard report (below) and writes it to `Reports/tasks/<task-id>.md`.
- Agents read before they write: existing code, ADRs, the task file and relevant reports.

## Roster (core from phases 1–5, world and assets from phase 8, presentation from phase 9)

| Agent | Model | Tools | Default write scope | Responsibility |
|---|---|---|---|---|
| **orchestrator** (main session) | Opus | all, filtered by hooks | `Tasks/`, `Docs/ADR/`, `Reports/` | Plan, dispatch, integrate, decide routing, talk to the human |
| `ueaio:architect-reviewer` | Opus | Read, Grep, Glob, `ueaio-tools.profile_info` | none (returns a review) | Check every plan and risky diffs against ADRs, module boundaries, write scopes, conventions; flag risks; draft ADR text |
| `ueaio:gameplay-cpp` | Sonnet (Opus for design-heavy tasks) | Read, Edit, Write, Grep, Glob, `ueaio-tools.build` | `Source/<RuntimeModule>/**`, `Source/<EditorModule>/**`, C++ tests | All runtime C++: components, attributes, movement, interaction, combat, AI controllers, AnimInstance logic (UI goes to `ui-ux`) |
| `ueaio:editor-automation` | Sonnet | Read, Write (scripts), `ueaio-tools.run_python_in_editor`, `query_assets`, `validate_assets`, `checkout_content`, `import_assets`, `migrate_assets`, `release_editor_lock`, `editor_status`, `python_api_stub` | `Scripts/Python/**`, `Content/**` **only via ueaio-tools** | Create/modify levels (from world-builder or orchestrator specs), actors, Data Assets, data-only Blueprints, materials, imports (`import_assets`); save and validate content |
| `ueaio:build-integration` | Sonnet | `ueaio-tools.build`, `package`, `run_packaged_tests`, `launch_test`, `release_check`, Read | `Reports/build/**`, `Reports/release/**` | Official builds, UBT/UHT error triage, module dependency checks, cook/package, release checks and the release checklist |
| `ueaio:world-builder` (phase 8) | Opus | Read, Write, Edit (specs), `ueaio-tools.profile_info`, `query_assets`, `search_catalog`, `check_level_spec` | `Specs/levels/**`, `Specs/screenshots/**` | Decides *what* to build: level layouts, areas, POIs, paths, combat zones, lighting intent, screenshot bookmarks, from catalogued assets only; reviews the rendered screenshots of a built level. `editor-automation` builds the spec |
| `ueaio:asset-integration` (phase 8) | Sonnet | Read, Write, Edit (catalog), `ueaio-tools.profile_info`, `query_assets`, `catalog_assets`, `search_catalog`, `plan_migration`, `validate_catalog`, `refresh_catalog_presence`, `check_level_spec`, `validate_assets` | `Catalog/**` | Catalogs packs in `Catalog/assets.json`, usually from asset library projects without importing them: collision, LODs, triangles, materials, skeletons, duplicates, source and licence as the human stated them; writes migration requests for library assets a task needs and verifies them after the human migrates; requests imports and fixes from `editor-automation`; never changes or deletes content |
| `ueaio:ui-ux` (phase 9) | Sonnet | Read, Edit, Write, Grep, Glob, `ueaio-tools.build`, `run_tests`, `log_excerpt`, `profile_info` | `Source/<RuntimeModule>/Public/UI/**`, `Private/UI/**`, `Private/Tests/UI/**` | HUD, menus, CommonUI setup and input navigation as C++ widget trees (`ueaio:commonui`), bound to game state through events; presentation only; render-to-PNG tests |
| `ueaio:vfx-lighting` (phase 9) | Opus | Read, Write, Edit (specs), `ueaio-tools.profile_info`, `query_assets`, `search_catalog`, `plan_migration` | `Specs/vfx/**` | Decides which catalogued Niagara system plays for which gameplay event (impacts, hits), scale, attachment, light flashes, lighting and post-process intent; reviews captures of the result. `gameplay-cpp` plays effects from its spec, `editor-automation` builds any content |
| `ueaio:qa-testing` | Sonnet | Read, Write (tests), `ueaio-tools.run_tests`, `build`, `run_python_in_editor` (read-only checks), `validate_assets`, `query_assets`, `capture_screenshot`, `launch_test` (later) | `Tests/**`, test C++ in `Source/**/Tests/`, `Reports/qa/**` | Automated and functional tests, data validation, log scanning, screenshot review, regression checks, pass/fail reports |

`gameplay-cpp` loads engine-level skills on demand: `ueaio:gameplay-cpp-patterns`, `ueaio:gas`, `ueaio:ue-build`, `ueaio:ue-testing`. UEAIO ships no genre skills (combat, enemy AI, inventory, ...): what a game's mechanics are comes from the target project's ADRs and code, not from the plugin.

### Notes per agent

**architect-reviewer** does not implement or touch assets, and writes no files. Its final message is the review: `VERDICT: APPROVE | CHANGES NEEDED`, `SCOPE`, `VIOLATIONS` (rule or ADR, location, why, fix; one per line), `RISKS`, `TASK CHANGES`, `ADR DRAFT`. A hook blocks it from stopping without the VERDICT line. Accepted ADRs (their **Rules** sections) are binding; without an ADR on a subject it applies default rules: no unconditional editor modules in runtime modules, no gameplay logic in presentation, `*_API` on types used across files/modules, content only via Unreal APIs, no unrequested dependencies. It drafts ADRs as text when the orchestrator asks; the orchestrator writes them. Evaluation fixtures (a bad plan, a good plan, a bad diff) are in `evals/architect-reviewer/`.

**gameplay-cpp** registers new modules and enables plugins only with `register_module` / `enable_plugin`, which require an accepted ADR. It respects the module layout and interfaces in the ADRs. It keeps combat logic separate from presentation, and AI decision-making separate from behavior and animation. It must never write `.uasset`/`.umap`. It may run an editor-target build to check its work, but official builds belong to `build-integration`.

**editor-automation** is the only agent allowed to change content, and only through Unreal APIs: Python (`EditorAssetLibrary`, `AssetTools`, `EditorActorSubsystem`, `LevelEditorSubsystem`, Asset Registry) or editor-only C++ exposed to Python. It passes its task id to every content call (editor lock), checks out existing packages before changing them, writes create-or-update scripts, and runs `validate_assets` on what it saved before reporting. QA then validates again and captures and looks at screenshots.

**build-integration** is the only agent allowed to produce shared/official builds and packages.

**qa-testing** never accepts "it compiles" as done. Every task must have verifiable acceptance criteria; if a task doesn't, QA reports it as BLOCKED back to the orchestrator.

**ui-ux** writes UI only: widgets read state and react to events and never change gameplay state. A value the UI needs that gameplay code doesn't expose is a `gameplay-cpp` task. In a parallel task it works in its worktree like `gameplay-cpp`.

**vfx-lighting** writes JSON only (`Specs/vfx/<name>.json`, format from the project's effects ADR) and, in a second dispatch, reviews QA's captures of the effect. Its library choices go through the migration checkpoint like world-builder's.

**world-builder** writes JSON only (level and screenshot specs) and runs `check_level_spec` until it passes; it uses the `ueaio:level-design` skill. A second dispatch reviews QA's screenshots and judges each PNG against the layout. No QA task of its own: the build of its spec is what QA verifies.

**asset-integration** writes only `Catalog/**`. Acquisition is the human's (`asset-acquisition`): the task must state each pack's library (or the target), root, source and licence, or the agent reports BLOCKED. Packs normally live in **asset library projects** (profile `assetLibraries`: same engine version, content-only), so the target holds only what it uses. `catalog_assets(..., library=)` scans a library with a cold editor and writes raw scans to `Catalog/scans/<pack>.json`; the agent curates `Catalog/assets.json`. When a spec uses library assets, it writes a migration request (`Catalog/migrations/`), the orchestrator stops for the human to migrate them, and the agent verifies the result (`refresh_catalog_presence`).

Asset catalog (`Catalog/assets.json`, schema `templates/catalog.schema.json`):

```json
{
  "schemaVersion": 1,
  "packs": [{ "name": "MedievalVillage", "root": "/Game/MedievalVillage", "library": "Scratch", "source": "FAB", "licence": "FAB Standard", "acquired": "2026-11-17" }],
  "assets": [{
    "name": "SM_House_01",
    "type": "StaticMesh",
    "path": "/Game/MedievalVillage/Meshes/SM_House_01",
    "pack": "MedievalVillage",
    "library": "Scratch",
    "inProject": false,
    "category": "Architecture",
    "tags": ["house", "village"],
    "source": "FAB",
    "licence": "FAB Standard",
    "collision": true,
    "lods": 4,
    "triangles": 5120,
    "nanite": false,
    "bounds": [820, 640, 710],
    "pivot": "bottom-center",
    "issues": [],
    "use": "ok"
  }]
}
```

## Responsibility matrix

| Area | Owner | Collaborators |
|---|---|---|
| Architecture | orchestrator (decides) + architect-reviewer (checks) | all |
| Gameplay C++ (all runtime code: mechanics, AI, animation logic) | gameplay-cpp | architect-reviewer |
| UI C++ (HUD, menus) | ui-ux | gameplay-cpp (getters, events) |
| Visual feedback and lighting intent | vfx-lighting | gameplay-cpp, editor-automation, qa-testing |
| Content changes | editor-automation | gameplay-cpp, world-builder, asset-integration |
| Level design | world-builder | editor-automation, asset-integration, qa-testing |
| Assets | asset-integration | editor-automation |
| Builds and packaging | build-integration | gameplay-cpp |
| Quality | qa-testing | all |

## Report contract

Every agent ends its task with this report, as its final message and in `Reports/tasks/<task-id>.md`:

```text
TASK:          <task id> — goal in one line
STATUS:        SUCCESS | PARTIAL | BLOCKED | FAILED
CHANGES:       files created or modified (content assets listed by package path)
IMPLEMENTATION: short description of what was done
DEPENDENCIES:  new module/plugin/asset dependencies
VALIDATION:    what was run (ueaio-tools calls) and the results
KNOWN ISSUES:  what still doesn't work
NEXT STEPS:    follow-up work, if any
```

If the report already exists (a re-run, a fix iteration or a second dispatch of the same task), rewrite it as a whole: the first `STATUS:` line must show the current result, and earlier results go under KNOWN ISSUES as history. Never leave an old `STATUS:` at the top and append the new one below it; the watch page and the orchestrator read the first one.

The orchestrator reads the report before dispatching dependent tasks. A report without a VALIDATION section is rejected by a hook (see [06](06-enforcement.md)).

## Agent file contents

Each `agents/<name>.md` contains frontmatter (`name`, `description`, `tools`, `model`) and a body with: role, responsibilities, allowed tools, how to resolve its write scope from the profile, implementation rules, which skills to load, completion criteria, and the report format. Procedures (how to build, how to run Python in the editor, how to write an automation test) live in skills.
