---
name: ue-testing
description: How to run Unreal automation tests through ueaio-tools (run_tests, run_packaged_tests, log_excerpt), write C++ automation tests and game-context functional tests that also run in a packaged build, and judge pass/fail. Use when validating a task, when the user asks to run tests, or when adding tests.
---

# Testing with ueaio-tools

## Running

- Build the editor target first after any C++ change (`ue-build`). A stale build makes the editor refuse to start; `run_tests` then returns a `hint` saying so.
- `run_tests(smoke=true)`: fast smoke subset (`tests.smokeFilter`), after every task.
- `run_tests()`: everything under `tests.filter`, before closing a request.
- `run_tests(filter="<prefix>")`: one area, e.g. the tests a task added. Don't combine with `smoke`.

The tool reads the filters from the profile; there's no need to open `.ueaio/project.json`.
- `rendering=true` only for tests that need a GPU; the default runs with `-nullrhi`.

Each call starts a fresh headless editor (tens of seconds).

## Reading the result

- `ok`: every matched test passed. `tests` lists each test with its state.
- `failed` and `tests` present: the failing tests are in `errors` with their messages and source locations. Fix the code (or the test, if the test is wrong and the task says so) and rerun.
- `failed` with "No tests matched": the filter is wrong or the tests aren't compiled in (check `WITH_DEV_AUTOMATION_TESTS` and that the module is built).
- `failed` with "No automation report produced": the editor didn't finish. Read `hint`, `errors`, `log_tail`, then `log_excerpt(log_path, pattern="Error|Fatal|Ensure")`.

Compiling is not validation. A task is done only when its acceptance tests pass.

## Writing a simple automation test

Put tests under `Source/<Module>/Private/Tests/` and name them with the profile prefix:

```cpp
#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FHealthDamageTest, "<TestPrefix>.Health.Damage",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)

bool FHealthDamageTest::RunTest(const FString& Parameters)
{
	// Arrange, act, assert with TestEqual / TestTrue / TestNotNull.
	return true;
}

#endif
```

Use `<TestPrefix>.Smoke.` for tests that are fast and should run on every task.

**Unity builds merge .cpp files.** UBT compiles several source files of a module as one translation unit, and the grouping changes when files are added. Helpers in test files must not clash across files: put them in a namespace unique to the file, and never write a file-scope `using namespace` for it (scope the `using` inside each `RunTest` body, or qualify the calls). Otherwise adding an unrelated file can break the build with ambiguous-name errors (C2668/C2872) in old tests.

## Functional tests (game context, packaged builds)

Gameplay that needs a running game (a pawn, movement, abilities, a map) is tested with **functional tests**: automation tests flagged for game context, named under `tests.functionalFilter` (default `<Project>.Functional.`). The same test runs in the editor (`run_tests`, as a play session) and in the packaged game (`run_packaged_tests`).

```cpp
#include "Misc/AutomationTest.h"
#if WITH_DEV_AUTOMATION_TESTS
#include "Tests/AutomationCommon.h"

DEFINE_LATENT_AUTOMATION_COMMAND_ONE_PARAMETER(FCheckSomethingCommand, FAutomationTestBase*, Test);
bool FCheckSomethingCommand::Update()
{
	UWorld* World = nullptr;   // the Game or PIE world context
	for (const FWorldContext& C : GEngine->GetWorldContexts())
		if ((C.WorldType == EWorldType::Game || C.WorldType == EWorldType::PIE) && C.World()) World = C.World();
	if (!World) { Test->AddError(TEXT("No game world")); return true; }
	// Drive the pawn through its C++ API (e.g. AddMovementInput, ability activation) and assert on state.
	return true;   // false = run again next frame (poll until a condition or a timeout)
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FMoveTest, "<Project>.Functional.Player.Move",
	EAutomationTestFlags::ClientContext | EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)
bool FMoveTest::RunTest(const FString& Parameters)
{
	AutomationOpenMap(TEXT("/Game/Maps/L_PlayerTest"));
	ADD_LATENT_AUTOMATION_COMMAND(FWaitLatentCommand(1.0f));      // let the pawn spawn
	ADD_LATENT_AUTOMATION_COMMAND(FCheckSomethingCommand(this));
	return true;
}
#endif
```

Rules learned on UE 5.8:
- **Flags:** `ClientContext` makes the test exist in a packaged game; `EditorContext` lets `run_tests` run it too (in a play session). Tests flagged `EditorContext` only don't exist in a packaged build.
- **Maps must be cooked:** only the default maps and those in `[/Script/UnrealEd.ProjectPackagingSettings] +MapsToCook=(FilePath="/Game/...")` (Config/DefaultGame.ini) are in the package. A missing one logs "The map '...' does not exist" and the test fails.
- **No editor APIs** (`GEditor`, `UnrealEd`, editor subsystems) in functional tests: they don't exist in a packaged build.
- **Errors logged during the test fail it**, including engine warnings logged as errors (e.g. CommonUI without `CommonGameViewportClient`: set `[/Script/Engine.Engine] GameViewportClientClassName=/Script/CommonUI.CommonGameViewportClient`). Fix the cause; don't suppress.
- For gameplay **logic**, drive the pawn through its C++ API (movement input, ability activation by class or tag): it's deterministic headless. That proves the logic, not that a player can do it.
- For **player input** (the first key press after a map loads, a menu click, anything after a screen changed the input mode), send real input through Slate so it crosses focus, input modes and the game viewport: `FSlateApplication::Get().ProcessKeyDownEvent(FKeyEvent(EKeys::W, FModifierKeysState(), 0, bRepeat, 'w', 'W'))` every frame while held, then `ProcessKeyUpEvent`, and assert the pawn moved; clicks as in `ueaio:commonui`. These need a renderer (`run_tests(rendering=true)`, `run_packaged_tests(rendering=true)`); without one (`!FApp::CanEverRender()`) warn that they did not run. The project's **play-through** test (start map, click the first menu button, move; again after retry or play again) is one of these, and its name goes in the profile's `release.playthroughTests`.
- Wait on conditions with a latent command that returns `false` until true, with a timeout that adds an error; avoid long fixed waits.

Running packaged: `build-integration` calls `package()` (about 30–60 s incrementally), then `run_packaged_tests()` (seconds). The game exits 0 even when tests fail; trust the tool's result, which reads the automation report.
