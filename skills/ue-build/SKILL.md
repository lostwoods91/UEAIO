---
name: ue-build
description: How to compile an Unreal project through ueaio-tools (build, log_excerpt) and act on the structured errors. Use whenever C++ was changed, before running tests, or when the user asks to build or compile the project.
---

# Building with ueaio-tools

Never run `Build.bat`, `UnrealBuildTool`, `RunUAT.bat` or `UnrealEditor*.exe` from a shell. Use the `ueaio-tools` MCP server.

## Calls

- `build()`: builds the profile's editor target in `buildConfigs.iterate` for the first platform. This is the normal check after C++ changes.
- `build(target=<game target>)`: when the change affects the packaged game (runtime-only code paths, `#if WITH_EDITOR` guards, module rules).
- Builds take from under a minute (incremental) to tens of minutes (clean). Don't retry a build that is still running; wait for the result.

## Reading the result

The envelope has `status`, `summary`, `errors[{file, line, code, message}]`, `warnings_count`, `log_path`.

- `ok`: done. Mention new warnings only if `warnings_count` grew and the task touched those files.
- `failed` with errors: fix the **first** error of each file first. Later errors are often follow-ons. MSVC codes (C2065, C2039, C4430, …) point at the line; `LNK2019` usually means a missing module in `Build.cs` (`PublicDependencyModuleNames` / `PrivateDependencyModuleNames`) or a missing `*_API` export; `UHT` errors are reflection-macro problems in headers.
- `LIVE_CODING` error: an editor with Live Coding is running. Ask the user to close it; don't kill processes.
- `failed` with no errors: read `log_tail`, then `log_excerpt(log_path, pattern="error|failed")`.
- `invalid_profile`: run the `ueaio:init` skill.

After a successful editor build, run tests with a fresh editor (see `ue-testing`). Hot reload is not trusted.
