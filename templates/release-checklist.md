# Release {{version}} — {{project}} {{platform}} {{config}}

Written by build-integration for task {{task id}} from `release_check` and the packaged runs. Every line names
the tool call it comes from. The orchestrator shows this file to the human at the `package-release` checkpoint;
`approve_release` appends the approval at the end.

## Package

| | Release candidate | Test package |
|---|---|---|
| Configuration | {{release.config}} | {{release.testConfig}} |
| build_path | {{exe}} | {{exe}} |
| Commit | {{commit}} | {{commit}} |
| Size | {{MB}} | {{MB}} |
| Cook warnings | {{n, first lines}} | {{n}} |

## release_check

| Check | Status | Detail |
|---|---|---|
| {{check}} | PASS / WARN / FAIL | {{detail}} |

## Builds

- `build` editor target: {{result}}
- `build` game target: {{result}}

## Packaged tests ({{release.testConfig}})

- `run_packaged_tests(rendering=true)`: {{passed}}/{{total}} `{{functionalFilter}}`, report {{report_path}}
- Skipped or warning tests: {{list, or none}}
- Play-through (`release.playthroughTests`, real input from the start map): {{tests and result, from release_check's play-through item}}

## Launch tests

| Map | Test package | Release candidate |
|---|---|---|
| {{map}} | {{ok, loaded_maps}} | {{ok; for Shipping: alive, no crash report, map not verified}} |

## Known issues accepted

{{issues listed in earlier request reports that this release ships with, or none}}

## Play notes (the human)

{{what the human checked by playing the release candidate, filled from their answer, or "not played"}}
