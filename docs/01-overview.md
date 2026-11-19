# 01 — Overview

## Goal

Build a development system, orchestrated by Claude Code, that can drive the main phases of producing an Unreal Engine game with limited human intervention. The point is not to have one AI write C++, but to have a production pipeline: specialized agents, shared automated tools and verification at every step.

The system must be able to:

- Analyze requirements and turn them into technical tasks.
- Design the game's architecture and keep it consistent.
- Implement gameplay in C++.
- Create and modify levels through Unreal APIs.
- Integrate assets from FAB and other sources.
- Generate procedural content.
- Implement the game's mechanics, AI, UI and animation logic.
- Build, cook and package the project.
- Run automated tests.
- Diagnose failures and fix them.
- Report on the state of the project.

The user talks mainly to the orchestrator, not to individual agents. Humans keep creative direction and the decisions that need judgment.

## Scope: agnostic by design

UEAIO is a reusable tool, not part of any game. It ships as a Claude Code plugin; everything project-specific (engine install, `.uproject`, module names, maps, test prefixes, which folders each agent may write) lives in the target project's profile. See [04 — Target project profile](04-target-project-profile.md).

## Principles

1. **The orchestrator coordinates; agents implement.**
2. Each agent has a narrow responsibility and a narrow write scope.
3. Architecture is decided before implementation and recorded in ADRs.
4. C++ is the foundation of gameplay logic.
5. Unreal content is created only through supported APIs (Python, editor-only C++, importers). Never by editing `.uasset` / `.umap` bytes.
6. Headless tools (UnrealBuildTool, UnrealEditor-Cmd, Automation Tool) are the only way the system touches the engine.
7. No task is done without validation. Compiling is not validation.
8. Build and QA are part of every task, not a final phase.
9. Concurrent changes are isolated. Binary content is never edited in parallel.
10. Every result is reproducible and documented in the target repo.
11. Rules are enforced by hooks and tool design, not by trusting agent prompts.

## Key design choices

| Choice | Why |
|---|---|
| **Few agents, split on demand** | A Claude Code subagent provides context isolation and tool restriction, not a job title. All runtime C++ starts in one agent with engine-level skills (GAS, C++ patterns, build, testing); the plugin ships no genre skills (no combat, enemy AI, inventory). An agent is split only on evidence that one context can't hold the work, along the target project's own module boundaries, in an ADR the human approves. |
| **The orchestrator plans; the architect reviews** | Subagents cannot start other subagents, so planning, dispatch and integration must live in the main session. The architect becomes a read-only reviewer that checks plans and diffs against ADRs. |
| **Tools behind an MCP server (`ueaio-tools`)** | Typed commands (`build`, `run_tests`, `run_python_in_editor`, …) give real access control, structured results, and keep huge UBT/editor logs out of agent context. |
| **Content work is serialized** | `.uasset`/`.umap` can't be merged, and every worktree of a UE project needs its own Intermediate/Binaries and a full recompile. Parallelism is for C++, specs and scripts; content goes through one editor lock. |
| **Warm editor** | Cold-starting UnrealEditor-Cmd costs 30–90 s per operation. One long-running headless editor accepts Python remotely; cold runs are kept for clean CI-style checks. |
| **Feasibility spikes first** | Some asset types (AnimGraphs, Behavior Tree/StateTree assets, UMG widget trees, Niagara graphs) are hard or impossible to author from Python. They are tested in the first week, not discovered late. |
| **Agnostic plugin + profile** | The orchestrator must serve any Unreal project. Game-specific work is validated on a separate reference pilot project. |

## Success criteria

UEAIO works when, for a target project, it can:

- Take a natural-language request.
- Analyze the project's code, content and docs.
- Choose the agents needed and produce a plan with acceptance criteria.
- Generate C++ and create Unreal content headlessly.
- Integrate external assets.
- Build, run automated tests, find and fix failures.
- Produce a verifiable report.

The final criterion: a playable vertical slice of the reference pilot project, built without opening the Unreal Editor by hand.
