---
name: ue-testing
description: How to run Unreal automation tests through ueaio-tools (run_tests, log_excerpt), write a minimal C++ automation test under the profile's prefix, and judge pass/fail. Use when validating a task, when the user asks to run tests, or when adding tests.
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
