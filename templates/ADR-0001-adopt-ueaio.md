# ADR-0001: Adopt UEAIO

- Status: accepted
- Date: {{Date}}

## Context

{{Project}} is developed with help from UEAIO (Unreal Engine AI Orchestrator), a Claude Code plugin that coordinates specialized agents and runs all engine work headlessly through the `ueaio-tools` MCP server.

## Decision

- The project profile lives in `.ueaio/project.json`; UEAIO state lives in `Tasks/`, `Reports/`, `Docs/ADR/`, `Specs/` and `Catalog/`, all committed.
- Engine work (build, tests, editor Python, cook, package) goes through `ueaio-tools`, not direct calls to engine executables.
- `.uasset` / `.umap` files are changed only through Unreal APIs, never edited as bytes.
- Architectural decisions are recorded as ADRs in `Docs/ADR/`.

## Consequences

- Each task ends with a report in `Reports/tasks/` that includes what was validated.
- Choices listed in UEAIO's "open decisions" (ability framework, UI framework, AI framework, world structure, multiplayer) are made here as later ADRs.
