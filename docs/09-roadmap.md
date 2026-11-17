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
| 6 | Player slice (pilot) | Movement, camera, health, stamina, dodge, attack, death/respawn | Functional tests pass in a packaged build. **Done**: five orchestrated requests, all in C++ on GAS (character and camera; stamina and dodge; melee; death and respawn; packaged exit check). Packaged Development Win64 22/22 `Functional.*` with no warnings, `launch_test` clean on `L_PlayerTest`, editor 76/76. The exit check ran as a verification request (orchestrate §0); it caught a regen-timing race in one functional test, fixed by a test-only fix request (pilot `f573b19`, `26599d5`) |
| 7 | Enemy slice (pilot) | AIController, patrol, detection, chase, attack, death | Automated tests where an AI kills the player and the player kills the AI. **Done**: four requests (enemy base ADR-0017; patrol and notice with a StateTree ADR-0018; chase and melee attack ADR-0019; kill tests). Packaged Development Win64 42/42 `Functional.*` including `Combat.EnemyKillsPlayer` and `Combat.PlayerKillsEnemy`, `launch_test` clean on `L_PlayerTest`, editor 120/120. Findings: a background agent is killed when a headless run ends (fixed in `orchestrate` §3); a re-run report kept a stale top `STATUS:` line (fixed in the agent report rule) |
| 8 | World and assets | `world-builder`, `asset-integration`, catalog, import pipeline | Pilot village and dungeon generated from specs, cooked, screenshots reviewed |
| 9 | Domain split | Split `gameplay-cpp` into combat / enemy-ai / character only where context limits demand it | Split agents finish their tasks with fewer fix loops than the merged agent |
| 10 | Presentation + parallelism | `ui-ux`, `vfx-lighting`; worktree-based parallel C++ tasks with shared DDC | HUD bound to attributes, hit feedback; two C++ tasks merged with no conflicts |
| 11 | Vertical slice | `package`, `launch_test`, release checklist | Playable pilot slice packaged for Win64, built without opening the editor by hand |

After phase 11, onboard a second, different target project with `ueaio:init` to prove the plugin is really project-agnostic. Any pilot-specific assumption found then is a bug in UEAIO.

## Backlog (found while building, not tied to a phase)

| Item | Why | Found in |
|---|---|---|
| **Done** (`249974c`): `git_diff(base?, paths?)` tool in ueaio-tools: writes the diff (including new untracked files) to `Reports/reviews/` and returns its path and a stat. Not yet used in a real run | Diff reviews and "only this line changed" checks depend on git; sessions without a shell (tool-only runs, the reviewer) can't produce a diff, so reviewers read whole files instead | Phase 5 and 6 exit runs |
| **Orchestrator on Sonnet** (cost experiment): rerun recorded requests (phase 5 test arena, phase 6 request 1 planning) with the main session on Sonnet and the reviewer on Opus; compare cost, turns, review rounds, fix iterations and result quality with the Opus runs. Adopt it if quality holds; record in a pilot ADR and in docs/03 | The orchestrator is the main cost: phase 6 request 1 planning was $2.26, all Opus (1.7M cache-read and 45k output tokens over 57 turns); in the phase 5 exit run the Sonnet agents cost $0.35 of $1.82. Expected 60–70% cheaper per request | Phase 6 request 1 |
| **Smaller orchestrator context** (cost experiment): the orchestrator reads report summaries (STATUS, VALIDATION, KNOWN ISSUES) instead of whole reports, re-checks with targeted tool calls instead of re-reading files, writes each task file once instead of patching it, and gives the reviewer a diff (`git_diff`) instead of whole files. Measure tokens per turn and cost against the recorded runs | Phase 6 request 1 implementation: $7.13 ($4.00 Opus orchestrator, $3.13 Sonnet agents) over 18 orchestrator turns with about 280k tokens of context per turn (5M cache reads); planning added $2.26, $9.39 in total for the request | Phase 6 request 1 |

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
