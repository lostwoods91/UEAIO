# 08 — Headless content authoring

UEAIO never edits the editor UI by hand and never manipulates serialized assets. Each asset type has a fixed approach. The risky types were tested in roadmap phase 2 (feasibility spikes) on UE 5.8 in the reference pilot; each row says what was proven and how. Projects record their own choices as ADRs. Working recipes are in the `ueaio:unreal-python` skill.

## Binding rules

1. **No binary manipulation.** `.uasset`/`.umap` are created and modified only through Unreal APIs (Python, editor-only C++, importers).
2. **Runtime/editor split.** Gameplay in runtime modules; automation, importers, generators and validators in the editor module.
3. **Headless execution.** UnrealEditor-Cmd, UnrealBuildTool, Automation Tool, and Python run inside Unreal, all through `ueaio-tools`.
4. **C++ first.** Gameplay logic lives in C++. Blueprints, materials and Niagara may be generated or referenced, but nothing may depend on manual editor work.
5. **Visual checks are automated.** No manual looking. Use rendered screenshots; never use `-nullrhi` for tests that need rendering.

## Per asset type

| Asset | Approach | Risk |
|---|---|---|
| Gameplay logic | C++ classes and components | low |
| Blueprints | **Proven (Go).** Data-only subclasses of C++ classes: `BlueprintFactory(parent_class)` + `AssetTools.create_asset`, compile, set CDO defaults (`get_default_object(generated_class(bp))`), save. Scripts are create-or-update: deleting and recreating in one run fails. No graph logic. | low |
| Data Assets / DataTables / Curves | Primary Data Assets and DataTables filled from JSON/CSV kept in the repo (balance tables as text) | low |
| Levels | **Proven (Go).** Built from JSON specs in commandlet mode with `LevelEditorSubsystem` + `EditorActorSubsystem`; script-owned actors carry a tag so rebuilds replace only them. Plain and World Partition both work; with World Partition, load actors explicitly (`WorldPartitionBlueprintLibrary.load_actors`) before querying or rebuilding. | low |
| Materials | `MaterialEditingLibrary` for simple graphs; prefer material instances of existing parents with parameters set from Python | medium |
| Import (FBX/glTF/textures) | `AssetImportTask` with options from Python; post-import checks for collision, LODs, skeleton | low |
| Animation Blueprint | **Proven for flat graphs (Go).** Logic and state in a C++ `UAnimInstance`. `AnimBlueprintFactory` + `BlueprintGraphEditor` (UE 5.8) builds the AnimGraph from editor action names (blend spaces, Blend Poses by Enum/Bool, Slot, IK) wired to C++ property getters. State machine states/transitions can't be authored from Python; avoid them or add an editor helper. | medium |
| Montages | **Proven with helper.** `AnimMontageFactory` + `AnimationLibrary` notifies (C++ `UAnimNotify` classes); sections and links through the editor-module helper `SetMontageSections` / `SetMontageNextSection`. Played from C++ through a Slot node. | low |
| StateTree / Behavior Tree | **StateTree proven with helper.** JSON spec → `BuildStateTreeFromJson` (editor-module extra `statetree`): states, C++ tasks with properties, transitions, then compile. C++ AIController, perception, tasks and conditions. Behavior Trees can't be authored from Python (graph not exposed): not used. | medium |
| UMG / CommonUI | **Proven (Go).** `UCommonActivatableWidget` subclasses build their `WidgetTree` in C++ in an `Initialize()` override (`NativeOnInitialized` needs a player context). Bindings are C++ functions; visuals checked by rendering to PNG with `FWidgetRenderer`. No Widget Blueprint designer work. | low |
| Niagara | Reference and parameterize existing systems (FAB, samples, engine content) from C++ and Data Assets. No graph authoring. | medium |
| Lighting / post-process | Actors and volumes placed and configured from Python; validated by screenshots | medium |
| Input | **Proven (Go, phase 6).** Enhanced Input actions and mapping contexts created from Python (`map_key`, modifiers as instanced objects with the asset as outer), bound in C++ | low |
| Sound | Reference imported waves/MetaSounds from Data Assets; no graph authoring | low |

## External assets (FAB and others)

- **Acquisition is a human step.** FAB has no automated download API, and licences must be checked by a person (checkpoint `asset-acquisition`). The human adds the pack to the project or a drop folder.
- After that, `asset-integration` catalogs it (`Catalog/assets.json`), and `editor-automation` validates collision, LODs, skeleton compatibility, materials and dependencies.
- Imported packs stay under a read-only content root. Derived assets (material instances, data-only BPs) are created elsewhere.
- Duplicate and unused assets are reported, never deleted without approval.

## Visual validation

- **Proven:** in a rendering editor (`run_python_in_editor(mode="editor", rendering=true)`), a transient `SceneCapture2D` per bookmark with manual exposure, after finishing shader compilation and streaming, exported with `RenderingLibrary.export_render_target`. Two runs were pixel-identical. `capture_screenshot(spec_path)` (phase 5) wraps this: bookmarks come from `Specs/screenshots/<name>.json`; each image is checked for size, blankness and difference to a committed baseline.
- Gameplay screenshots (HUD, characters moving) launch the game (`-game` + `HighResShot`) instead.
- `qa-testing` (and `world-builder` for levels) reviews the images directly: is the level lit, are meshes missing, are there checkerboard materials or floating objects.
- Baseline comparison in `ueaio-tools`: mean per-channel difference to `Specs/screenshots/baselines/<spec>/<bookmark>.png`, within `tolerance` (default 2/255); `update_baseline=true` stores a passing run.
- Screenshots are kept in `Reports/screenshots/<timestamp>/` so changes are reviewable over time.
- **Validation** (phase 5): `validate_assets` runs the engine validators and the project validators from the `validators` editor-module extra (mesh-less StaticMeshActors, empty material slots, actors below KillZ, missing PlayerStart as a warning, Blueprints that don't compile or lost their parent). World Partition maps: only actors stored in the map package are checked.
