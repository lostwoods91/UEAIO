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
| Import (FBX/glTF/textures) | **Built (phase 8).** `import_assets` (ueaio-tools): automated `AssetImportTask` per file (Interchange), sub-folders kept, saved; post-import checks for collision, LODs, materials, skeleton. Engine test: a glTF cube imports with 12 triangles and 100 cm bounds | low |
| Animation Blueprint | **Proven for flat graphs (Go).** Logic and state in a C++ `UAnimInstance`. `AnimBlueprintFactory` + `BlueprintGraphEditor` (UE 5.8) builds the AnimGraph from editor action names (blend spaces, Blend Poses by Enum/Bool, Slot, IK) wired to C++ property getters. State machine states/transitions can't be authored from Python; avoid them or add an editor helper. | medium |
| Montages | **Proven with helper.** `AnimMontageFactory` + `AnimationLibrary` notifies (C++ `UAnimNotify` classes); sections and links through the editor-module helper `SetMontageSections` / `SetMontageNextSection`. Played from C++ through a Slot node. | low |
| StateTree / Behavior Tree | **StateTree proven with helper.** JSON spec → `BuildStateTreeFromJson` (editor-module extra `statetree`): states, C++ tasks with properties, transitions, then compile. C++ AIController, perception, tasks and conditions. Behavior Trees can't be authored from Python (graph not exposed): not used. | medium |
| UMG / CommonUI | **Proven (Go).** `UCommonActivatableWidget` subclasses build their `WidgetTree` in C++ in an `Initialize()` override (`NativeOnInitialized` needs a player context). Bindings are C++ functions; visuals checked by rendering to PNG with `FWidgetRenderer`. No Widget Blueprint designer work. | low |
| Niagara | Reference and parameterize existing systems (FAB, samples, engine content) from C++ and Data Assets. No graph authoring. | medium |
| Lighting / post-process | Actors and volumes placed and configured from Python; validated by screenshots | medium |
| Input | **Proven (Go, phase 6).** Enhanced Input actions and mapping contexts created from Python (`map_key`, modifiers as instanced objects with the asset as outer), bound in C++ | low |
| Sound | Reference imported waves/MetaSounds from Data Assets; no graph authoring | low |

## External assets (FAB and others)

- **Acquisition is a human step.** FAB has no automated download API, and licences must be checked by a person (checkpoint `asset-acquisition`). The human adds the pack to an **asset library project** (a separate, content-only UE project on the same engine version, listed in the profile's `assetLibraries`), or to the target or a drop folder.
- **Libraries keep the target small.** `asset-integration` catalogs library packs from the target (`catalog_assets(..., library=)`, a cold editor on the library) without importing anything; only the catalog is stored in the target. When a level spec uses library assets (`check_level_spec` reports them `NOT_MIGRATED`), the orchestrator stops and asks the human to approve migrating exactly those. On approval `editor-automation` runs `migrate_assets`: Unreal's Migrate (`IAssetTools::MigratePackages`, no prompts, existing files skipped) in a cold commandlet on the library, same `/Game/<Pack>/` path, dependencies included, then a check that every planned package arrived. The human can still migrate by hand instead; `asset-integration` verifies with `refresh_catalog_presence` and `validate_assets`. Two libraries must not use the same pack folder name. The catalog refers to a library by name only; its `.uproject` path lives in one place, the profile's `assetLibraries`, so a moved library is a one-line edit there. Before a migration, `plan_migration` expands the request to everything Migrate copies (the `/Game` dependencies recorded at scan time) and refuses it when a package already exists in the target outside that library's packs: library projects made from engine templates carry `/Game/Characters`, `/Game/Input` and the like, and migrating anything that references them would overwrite the target's own copies (found on the pilot: one template Blueprint would have overwritten 46 mannequin packages).
- Loose files (FBX/glTF/OBJ/textures in a drop folder) are imported by `editor-automation` with `import_assets` into a new pack folder. Packs added from FAB as Unreal content need no import.
- Then `asset-integration` runs `catalog_assets` (raw facts and issues in `Catalog/scans/<pack>.json`) and curates `Catalog/assets.json` (format: `templates/catalog.schema.json`; category, tags, snap grid, `use`). Fixes it asks for (collision, LODs, material instances) are `editor-automation` tasks.
- Level specs may only use catalogued `/Game` meshes: `check_level_spec` enforces it.
- **Assets are identified by `path`** (the package path, e.g. `/Game/Village/Meshes/SM_House_01`), never by `name`: names repeat across folders and packs (the pilot catalog has three such pairs). Specs, migration plans and presence checks all key on `path`; thumbnail files get a `__2` suffix on a name clash.
- **Seeing the assets.** Names and sizes aren't enough (a dungeon kit exported from Blender names its meshes `Cube_012`). `render_thumbnails` renders each static and skeletal mesh (characters in their reference pose) to `Catalog/thumbnails/<pack>/` and tiles labelled contact sheets of 16; `asset-integration` reads them and writes a one-line `description` per asset (assets without a thumbnail, such as animations and materials, are described from their names and tagged `unverified`), and `world-builder` chooses by description and opens thumbnails when unsure. The same pass records each mesh's `pivot` and `boundsOrigin`: on the pilot's dungeon kit every origin is metres away from its mesh (Blender world offsets), which a spec has to compensate.
- Imported and migrated packs stay under a read-only content root. Derived assets (material instances, data-only BPs) are created elsewhere.
- Duplicate and unused assets are reported, never deleted without approval.

## Visual validation

- **Proven:** in a rendering editor (`run_python_in_editor(mode="editor", rendering=true)`), a transient `SceneCapture2D` per bookmark with manual exposure, after finishing shader compilation and streaming, exported with `RenderingLibrary.export_render_target`. Two runs were pixel-identical. `capture_screenshot(spec_path)` (phase 5) wraps this: bookmarks come from `Specs/screenshots/<name>.json`; each image is checked for size, blankness and difference to a committed baseline.
- Gameplay screenshots (HUD, characters moving) launch the game (`-game` + `HighResShot`) instead.
- `qa-testing` (and `world-builder` for levels) reviews the images directly: is the level lit, are meshes missing, are there checkerboard materials or floating objects.
- Baseline comparison in `ueaio-tools`: mean per-channel difference to `Specs/screenshots/baselines/<spec>/<bookmark>.png`, within `tolerance` (default 2/255); `update_baseline=true` stores a passing run.
- Screenshots are kept in `Reports/screenshots/<timestamp>/` so changes are reviewable over time.
- **Validation** (phase 5): `validate_assets` runs the engine validators and the project validators from the `validators` editor-module extra (mesh-less StaticMeshActors, empty material slots, actors below KillZ, missing PlayerStart as a warning, Blueprints that don't compile or lost their parent). World Partition maps: only actors stored in the map package are checked.
