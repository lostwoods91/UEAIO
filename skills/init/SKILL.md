---
name: init
description: Onboard an Unreal Engine project to UEAIO - detect the .uproject and engine, write .ueaio/project.json, create the state folders and ADR-0001, optionally add an editor-only module and the required engine plugins, then prove the loop with a build and a smoke test through ueaio-tools. Use when the user asks to set up, onboard or initialize UEAIO in a project, or when a ueaio-tools call returns invalid_profile.
---

# ueaio:init

Onboards the Unreal project in the current working directory. All file work is done by `scripts/ueaio_init.py` (in this skill's base directory; standard library only). Run it with `python`, pass the project folder, and read its JSON output. Never hand-write the profile or the editor module.

The script never overwrites files. Re-running init on an onboarded project is safe and reports what already exists.

## Steps

1. **Detect.** Run `python <skill dir>/scripts/ueaio_init.py detect <project dir>`.
   - Several `.uproject` files: stop and ask which project folder to onboard.
   - `hasProfile: true`: tell the user the project is already onboarded, call `profile_info` from ueaio-tools, and only fill in what's missing (steps 4–6).

2. **Confirm the engine with the user.** Show the `engines` list and preselect the one with `matchesAssociation: true` (prefer the launcher install when a launcher and a source build both match by version). Ask before continuing. If none is found, ask for the engine root path.

3. **Write the profile and state folders.** Run:
   ```
   python <skill dir>/scripts/ueaio_init.py scaffold <project dir> --engine-root "<root>" --engine-version <major.minor> [--source-build] --editor-module <Name>
   ```
   Pass `--editor-module` with the existing editor module, or with the module you'll create in step 4 if the user agrees to it. Pass `--test-prefix` only if the project's tests already use a prefix other than the project name.

4. **Editor-only module (ask first).** If `editorModules` is empty, propose creating `suggestedEditorModule` from the UEAIO template: it hosts data validators and C++ helpers exposed to Python. On yes, run `add-editor-module <project dir> --name <Name>`. It also registers the module in the `.uproject` and the editor target, and includes `<EditorModule>Library` (Python helpers such as montage sections; see the `unreal-python` skill). If it returns a `warning`, show it to the user.
   - Recommended extra: `add-editor-extra <project dir> --name <EditorModule> --extra validators` adds the project data validators (map and Blueprint rules) that `validate_assets` runs, plus their automation test.
   - Optional extras, only when the project needs them (ask first): `add-editor-extra <project dir> --name <EditorModule> --extra statetree` adds the StateTree-from-JSON helper, its module dependencies and the StateTree plugin.

5. **Engine plugins (ask first).** If `missingPlugins` is not empty, explain that UEAIO needs Python Editor Script Plugin and Editor Scripting Utilities, and on yes run `enable-plugins <project dir>`.

6. **Prove the loop with ueaio-tools** (never call engine executables from Bash):
   - `profile_info`: must be `ok`.
   - `build`: editor target. On failure, show the errors; fix only problems caused by init (for example the generated editor module), otherwise report them.
   - `run_tests(smoke=true)`. If no tests match, say so: it isn't a failure of init, but the project needs at least one smoke test under that prefix before UEAIO can validate tasks.

7. **Report.** Write `Reports/tasks/INIT.md` using the report format in `.ueaio/templates/report.md` (TASK `INIT — onboard <Project> to UEAIO`, with the VALIDATION section listing the build and test results). Then summarize for the user: files created, modules or plugins added, build and test status, and that nothing was committed. Offer to commit only if the user wants it, and follow the profile's `commit` checkpoint.

## Notes

- Write scopes in the generated profile cover the runtime modules and the editor module. Review them with the user if the project has an unusual layout.
- `scaffold` (and `refresh-templates`) keep a marked UEAIO block in the project's `.gitignore`: the editor lock, the cache, logs, and the tools' timestamped run folders `Reports/<kind>/<timestamp>/`. Task, request and review reports stay tracked. Mention it in the summary; lines outside the markers are never touched.
- The profile has no `release` section at onboarding: it is added (by the orchestrator, from an accepted ADR or the human's answer) in the request that defines what the project ships. Release requests need it (orchestrate §0b).
