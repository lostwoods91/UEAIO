# Build rules

1. All builds go through `ueaio-tools.build`. No direct calls to `Build.bat`, `UnrealBuildTool`, `RunUAT.bat` or editor executables.
2. Build the editor target after every C++ change and before running tests.
3. A task that changes runtime-only code paths also builds the game target.
4. Fix errors in order, first error per file first. Don't suppress warnings to get a green build.
5. New module dependencies go in `Build.cs` and are listed under DEPENDENCIES in the task report.
6. Official builds, cooks and packages belong to `build-integration` (from roadmap phase 3).
