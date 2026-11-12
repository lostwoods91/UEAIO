# 09 — Roadmap

Build UEAIO incrementally. Having every agent early doesn't matter. What matters is proving one full loop: **request → plan → code → build → test → fix → result**. Phases 6–11 are developed against the reference pilot project ([reference-pilot.md](reference-pilot.md)), but everything built goes into the generic plugin.

| # | Phase | Delivers | Exit criterion |
|---|---|---|---|
| 0 | Environment | Plugin repo skeleton (manifest, empty agents/skills/hooks), pilot target created as an empty C++ project with Git + LFS | Pilot compiles from the command line |
| 1 | `ueaio-tools` minimum + profile | Profile schema + loader, `build`, `run_tests`, cold `run_python_in_editor`, log parsing, result envelope; `ueaio:init` (first version) | The orchestrator builds the pilot and runs one trivial test with no Bash |
| 2 | Feasibility spikes | One day each: AnimBP from template + montage from Python; CommonUI/UMG layout from C++; BT/StateTree authoring; level placement from JSON; data-only BP creation; screenshot capture | Go/no-go per item, recorded as ADRs; [08](08-headless-content.md) updated. **Done** (UE 5.8, pilot ADR-0003…0009) |
| 3 | Core loop | `gameplay-cpp`, `build-integration`, `qa-testing` agents; hooks (`block-binary-assets`, `enforce-write-scope`, `restrict-engine-calls`, `require-report`); task and report files | "Add a Health component with tests" goes from request to a green report with no human help. **Done**: 28 turns, ~6 min, 9 tests, full suite 17/17, commit proposed not made |
| 4 | Review and ADRs | `architect-reviewer`, ADR template, `adr-approval` checkpoint | Reviewer rejects a deliberately bad plan and explains why. **Done**: bad plan rejected naming 5/5 planted defects with rule and fix, good plan approved (twice), bad diff rejected 2/2 (`evals/architect-reviewer/`, ~$0.40 each); orchestrated request needing a new module stopped at the ADR checkpoint after 2 review rounds; dispatch denied by the hook until the ADR was accepted |
| 5 | Content automation | `editor-automation`, warm editor, editor lock, `validate_assets`, `query_assets`, project validators in the editor module | A test level is generated from JSON, passes validation and a screenshot check. **Done**: orchestrated request built `L_TestArena` (11 actors) from a spec the orchestrator wrote; plan approved in round 2; level built in the warm editor in 0.24 s; validation clean; two screenshots passed and were reviewed by QA; 49 turns, ~7 min, $1.82. Warm editor: ~10 s start, 0.03–0.3 s per call (pilot ADR-0012) |
| 6 | Player slice (pilot) | Movement, camera, health, stamina, dodge, attack, death/respawn | Functional tests pass in a packaged build |
| 7 | Enemy slice (pilot) | AIController, patrol, detection, chase, attack, death | Automated tests where an AI kills the player and the player kills the AI |
| 8 | World and assets | `world-builder`, `asset-integration`, catalog, import pipeline | Pilot village and dungeon generated from specs, cooked, screenshots reviewed |
| 9 | Domain split | Split `gameplay-cpp` into combat / enemy-ai / character only where context limits demand it | Split agents finish their tasks with fewer fix loops than the merged agent |
| 10 | Presentation + parallelism | `ui-ux`, `vfx-lighting`; worktree-based parallel C++ tasks with shared DDC | HUD bound to attributes, hit feedback; two C++ tasks merged with no conflicts |
| 11 | Vertical slice | `package`, `launch_test`, release checklist | Playable pilot slice packaged for Win64, built without opening the editor by hand |

After phase 11, onboard a second, different target project with `ueaio:init` to prove the plugin is really project-agnostic. Any pilot-specific assumption found then is a bug in UEAIO.

## Spike list (phase 2)

| Spike | Question | Fallback if it fails | Result (phase 2, UE 5.8) |
|---|---|---|---|
| AnimBP | Can a usable AnimBP be created/duplicated and wired to a C++ AnimInstance headlessly? | One-time template asset kept in the plugin's templates or a sample pack | Go for flat AnimGraphs (stock Python, `BlueprintGraphEditor`); state machines not authorable |
| Montages | Can montages with sections and notifies be created from Python? | Editor-module C++ helper exposed to Python | Go with helper (sections); notifies stock Python |
| UI | Can CommonUI screens be built entirely in C++? | Slate for HUD; minimal WBP templates | Go (C++ `WidgetTree` in `Initialize()`) |
| AI assets | Can BT/StateTree assets be authored from Python or editor C++? | Pure C++ state machine | StateTree Go with helper (JSON spec); Behavior Tree no-go |
| Level from JSON | Placement, folders, data layers / World Partition, saving | Smaller sublevels per area | Go, plain and World Partition |
| Data-only BP | Create BP subclass, set defaults, compile, save | Data Assets referenced by C++ classes | Go (create-or-update scripts) |
| Screenshots | Deterministic camera, warm-up frames, consistent exposure | Fixed-exposure post-process volume in the test map | Go (SceneCapture2D, manual exposure, pixel-identical runs) |
