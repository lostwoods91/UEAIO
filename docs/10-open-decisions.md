# 10 — Open decisions

UEAIO doesn't make these choices for a project. Each target decides them, ideally during `ueaio:init` or its first planning request, and records them as ADRs in `Docs/ADR/`. The orchestrator and agents follow those ADRs.

| Decision | Options | Default suggestion | Notes |
|---|---|---|---|
| Ability/attribute framework | Gameplay Ability System (GAS) / custom components | GAS for combat-heavy games | GAS maps directly to attributes, costs, cooldowns and status effects and has well-known patterns; the cost is setup weight. Custom is lighter for simple games. UEAIO ships a `ueaio:gas` skill either way. |
| Engine build | Launcher / source build | Launcher to start; source if spikes need engine patches | A source build lets you fix Python exposure gaps but costs disk and build time. Recorded in `engine.sourceBuild`. |
| Strictness of "headless" | Strict (generate everything, including templates, from code) / one-off manual templates allowed | Allow one-off templates, versioned and documented | The AnimBP and UI spikes passed without templates. One-off *content* (e.g. the engine's template Mannequin copied into a read-only root) is still useful; it's acceptable only if copied once, committed, and never hand-edited afterwards. |
| Human checkpoints | Any subset of `adr-approval`, `asset-acquisition`, `commit`, `package-release` | All four | Set in `humanCheckpoints`. Removing `commit` gives agents more autonomy but makes review harder. |
| AI decision framework | StateTree / Behavior Tree / C++ state machine | StateTree | Authored from JSON specs through the `statetree` editor-module extra (`ueaio_init.py add-editor-extra`); tasks and conditions in C++. Behavior Trees can't be authored headlessly. |
| UI framework | CommonUI / plain UMG / Slate | CommonUI, widget trees built in C++ | Proven in phase 2; Widget Blueprints aren't authored headlessly. Built by `ui-ux` in the runtime module's `UI/` folders (`ueaio:commonui`). |
| World structure | World Partition / level streaming / single maps | Per project scale | Affects how `editor-automation` saves and how specs are split. |
| Multiplayer | Single player / listen server / dedicated server | Per project | Changes testing (server target, multi-client automation) and C++ conventions (replication, authority). |
| Parallelism | Content and C++ serialized / C++ in worktrees | C++ in worktrees for independent tasks with non-overlapping `touches`; content always serialized | Measured on the pilot (UE 5.8): a worktree costs 13 s and 404 MB to create and 46 s for its first editor build; builds queue machine-wide (one `Build.bat` at a time), so the gain is the agents' own time running side by side. Detached worktrees, no branches; integration is a clean patch apply or nothing. Small projects gain little when tasks are short. |
| Models per agent | Opus / Sonnet / Haiku per role | As in [03](03-agents.md) | Tune per project for cost vs. quality. |
