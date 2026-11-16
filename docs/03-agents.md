# 03 — Agents

## Design rules

- An agent exists to get a **separate context** and a **restricted tool set**. If neither is needed, use a skill instead of a new agent.
- Agents never start other agents and never change global priorities. Only the orchestrator dispatches.
- Each agent's write scope comes from the target profile (`writeScopes.<agent>`), enforced by hooks.
- Each agent ends with the standard report (below) and writes it to `Reports/tasks/<task-id>.md`.
- Agents read before they write: existing code, ADRs, the task file and relevant reports.

## Core roster (phases 1–5)

| Agent | Model | Tools | Default write scope | Responsibility |
|---|---|---|---|---|
| **orchestrator** (main session) | Opus | all, filtered by hooks | `Tasks/`, `Docs/ADR/`, `Reports/` | Plan, dispatch, integrate, decide routing, talk to the human |
| `ueaio:architect-reviewer` | Opus | Read, Grep, Glob, `ueaio-tools.profile_info` | none (returns a review) | Check every plan and risky diffs against ADRs, module boundaries, write scopes, conventions; flag risks; draft ADR text |
| `ueaio:gameplay-cpp` | Sonnet (Opus for design-heavy tasks) | Read, Edit, Write, Grep, Glob, `ueaio-tools.build` | `Source/<RuntimeModule>/**`, `Source/<EditorModule>/**`, C++ tests | All runtime C++: components, attributes, movement, interaction, combat, AI controllers, AnimInstance logic, UI widgets in C++ |
| `ueaio:editor-automation` | Sonnet | Read, Write (scripts), `ueaio-tools.run_python_in_editor`, `query_assets`, `validate_assets`, `checkout_content`, `release_editor_lock`, `editor_status`, `python_api_stub` | `Scripts/Python/**`, `Content/**` **only via ueaio-tools** | Create/modify levels, actors, Data Assets, data-only Blueprints, materials, imports; save and validate content |
| `ueaio:build-integration` | Sonnet | `ueaio-tools.build`, `cook`, `package`, `launch_test`, Read | `Reports/build/**` | Official builds, UBT/UHT error triage, module dependency checks, cook/package, artifacts |
| `ueaio:qa-testing` | Sonnet | Read, Write (tests), `ueaio-tools.run_tests`, `build`, `run_python_in_editor` (read-only checks), `validate_assets`, `query_assets`, `capture_screenshot`, `launch_test` (later) | `Tests/**`, test C++ in `Source/**/Tests/`, `Reports/qa/**` | Automated and functional tests, data validation, log scanning, screenshot review, regression checks, pass/fail reports |

`gameplay-cpp` loads domain skills on demand: `ueaio:combat`, `ueaio:enemy-ai`, `ueaio:animation-cpp`, `ueaio:ui-cpp`, `ueaio:gas`.

### Notes per agent

**architect-reviewer** does not implement or touch assets, and writes no files. Its final message is the review: `VERDICT: APPROVE | CHANGES NEEDED`, `SCOPE`, `VIOLATIONS` (rule or ADR, location, why, fix; one per line), `RISKS`, `TASK CHANGES`, `ADR DRAFT`. A hook blocks it from stopping without the VERDICT line. Accepted ADRs (their **Rules** sections) are binding; without an ADR on a subject it applies default rules: no unconditional editor modules in runtime modules, no gameplay logic in presentation, `*_API` on types used across files/modules, content only via Unreal APIs, no unrequested dependencies. It drafts ADRs as text when the orchestrator asks; the orchestrator writes them. Evaluation fixtures (a bad plan, a good plan, a bad diff) are in `evals/architect-reviewer/`.

**gameplay-cpp** registers new modules and enables plugins only with `register_module` / `enable_plugin`, which require an accepted ADR. It respects the module layout and interfaces in the ADRs. It keeps combat logic separate from presentation, and AI decision-making separate from behavior and animation. It must never write `.uasset`/`.umap`. It may run an editor-target build to check its work, but official builds belong to `build-integration`.

**editor-automation** is the only agent allowed to change content, and only through Unreal APIs: Python (`EditorAssetLibrary`, `AssetTools`, `EditorActorSubsystem`, `LevelEditorSubsystem`, Asset Registry) or editor-only C++ exposed to Python. It passes its task id to every content call (editor lock), checks out existing packages before changing them, writes create-or-update scripts, and runs `validate_assets` on what it saved before reporting. QA then validates again and captures and looks at screenshots.

**build-integration** is the only agent allowed to produce shared/official builds and packages.

**qa-testing** never accepts "it compiles" as done. Every task must have verifiable acceptance criteria; if a task doesn't, QA reports it as BLOCKED back to the orchestrator.

## Later agents (added when the core loop is proven)

| Agent | Phase | Role | Writes |
|---|---|---|---|
| `ueaio:world-builder` | 8 | Decides *what* to build: level layouts, POIs, paths, combat zones, lighting intent | `Specs/levels/*.json` only. `editor-automation` executes the spec. |
| `ueaio:asset-integration` | 8 | Catalogs available assets, checks collision/LODs/skeletons/materials, dependencies, licences, duplicates | `Catalog/assets.json`, import requests |
| `ueaio:combat`, `ueaio:enemy-ai`, `ueaio:character-animation` | 9+ | Split from `gameplay-cpp` only if one context can't hold the domain | Subsets of `Source/**` agreed in an ADR |
| `ueaio:ui-ux` | 10 | HUD, menus, CommonUI setup, input navigation | UI C++ + UI data assets |
| `ueaio:vfx-lighting` | 10 | Niagara integration, impact feedback, lights, post-process, GPU cost | Via `editor-automation` requests and specs |

Asset catalog entry format:

```json
{
  "name": "SM_House_01",
  "type": "StaticMesh",
  "category": "Architecture",
  "source": "FAB",
  "licence": "FAB Standard",
  "path": "/Game/Environment/Buildings/",
  "tags": ["house", "village"],
  "collision": true,
  "lods": 4
}
```

## Responsibility matrix

| Area | Owner | Collaborators |
|---|---|---|
| Architecture | orchestrator (decides) + architect-reviewer (checks) | all |
| Gameplay C++ (incl. combat, AI, anim logic, UI code) | gameplay-cpp | architect-reviewer |
| Content changes | editor-automation | gameplay-cpp, world-builder, asset-integration |
| Level design | world-builder (later) | editor-automation, asset-integration |
| Assets | asset-integration (later) | editor-automation |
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
