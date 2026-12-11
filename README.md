# UEAIO — Unreal Engine AI Orchestrator

UEAIO is a [Claude Code](https://claude.com/claude-code) plugin that develops Unreal Engine projects headlessly. You describe a feature in plain language; an orchestrator plans it, dispatches specialized agents, and brings back a verified result: C++ written, content created through Unreal's own APIs, the project built, automated tests run, failures fixed, and a report you can check. Nobody opens the editor by hand.

It is project-agnostic: a target Unreal project only adds a small profile file, `.ueaio/project.json`.

> **Status: 0.1.0, experimental.** Built and validated on one reference pilot project, with Unreal Engine 5.8 on Windows. Expect rough edges on other setups.

## What it has done

The pilot is a small third-person action game: player with movement, dodge, attack, health and stamina; enemies that patrol, detect, chase and attack; a village and a dungeon; a CommonUI HUD and menus. UEAIO built it request by request, with a human approving architecture decisions, commits and the final release:

- **Release 0.1.0 of the pilot**, a playable Win64 Shipping build: main menu, village, dungeon, win and game-over screens.
- **56/56 automated tests** passing in the packaged build, plus a play-through check driven by real input (click Start, reach the map, move) that must pass before a human is asked to play.
- **Two C++ tasks run in parallel** in separate git worktrees and merged with no conflicts.
- **Cost tracking from the transcripts**: each agent run is timed and priced. The whole vertical slice cost about $8 in agent time (2 h 9 min over 26 dispatches).

The full history, with the problems found along the way and how they were fixed, is in the [roadmap](docs/09-roadmap.md).

## How it works

```text
request ─► orchestrator ─► plan + acceptance criteria ─► architect-reviewer (checks against ADRs)
                │
                ├─► gameplay-cpp / ui-ux ............ C++ in the project's modules
                ├─► editor-automation ............... levels, assets, Blueprints via Unreal Python
                ├─► world-builder / vfx-lighting .... JSON specs for levels and effects
                ├─► asset-integration ............... asset catalog, imports, migration
                ├─► build-integration ............... builds, UBT/linker triage, packaging
                └─► qa-testing ...................... automation tests, evidence, pass/fail
                │
                ▼
          fix loop until green ─► report ─► human approves commit / release
```

- **9 agents**, each with a narrow job and a narrow write scope.
- **`ueaio-tools`, an MCP server with 37 typed tools** over UnrealBuildTool, UnrealEditor-Cmd and the Automation Tool: `build`, `run_tests`, `run_python_in_editor`, `package`, `launch_test`, `release_check` and more. Agents get structured results instead of reading thousands of lines of build logs.
- **A warm headless editor** that runs Python scripts in well under a second, instead of 30–90 s per cold start, behind an editor lock so binary content is never edited in parallel.
- **Hooks that enforce the rules** instead of trusting prompts: no direct edits to `.uasset`/`.umap` files, writes only inside an agent's scope, no implementation before the human accepts the ADRs it depends on, no agent finishing without a report.
- **Skills** with proven recipes for GAS, CommonUI, gameplay C++ patterns, Unreal Python, level design, building and testing.

## Design principles

1. The orchestrator coordinates; agents implement.
2. Architecture is decided before implementation and recorded in ADRs.
3. Unreal content is created only through supported APIs, never by editing serialized assets.
4. No task is done without validation. Compiling is not validation.
5. Rules are enforced by hooks and tool design, not by trusting agent prompts.
6. Humans keep creative direction and the decisions that need judgment.

## Try it

Requirements: Windows 11, Unreal Engine 5.8, Visual Studio 2022 Build Tools, Python 3.11+, [uv](https://docs.astral.sh/uv/) on `PATH`, Git with LFS, and Claude Code.

From your Unreal project's folder:

```bash
claude --plugin-dir <path-to>/UEAIO
```

Then run `/ueaio:init` once to create the profile, and ask for features in plain language. See [docs/dev-setup.md](docs/dev-setup.md) for details and for running the plugin's own tests (`cd mcp/ueaio-tools && uv run pytest`).

## Documentation

The design documentation starts at [docs/README.md](docs/README.md): architecture, agents, the MCP tool layer, enforcement, the request workflow, how each asset type is authored headlessly, and the roadmap.

## License

[MIT](LICENSE)

## Author

Loris De Marchi, Unreal Engine developer — [LinkedIn](https://www.linkedin.com/in/loris-de-marchi)
