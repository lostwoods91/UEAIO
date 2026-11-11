# Testing rules

1. Compiling is not validation. Every task has acceptance criteria that a test or a ueaio-tools check can verify.
2. Tests run through `ueaio-tools.run_tests`, always in a fresh editor after a build.
3. Test names start with the profile's `tests.filter`; fast tests that run on every task use `tests.smokeFilter`.
4. Run the smoke subset after every task and the full project filter before closing a request.
5. A failing test is fixed or the task is reported BLOCKED/FAILED. Tests are not deleted or weakened to pass unless the task says the test is wrong.
6. The VALIDATION section of the task report lists each ueaio-tools call and its result.
