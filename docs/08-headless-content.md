# 08 — Headless content authoring

UEAIO never edits the editor UI by hand and never manipulates serialized assets. Each asset type has a fixed approach. Items marked **spike** must be proven in roadmap phase 2 before anything depends on them; their outcome is recorded as an ADR in the target project (the defaults below are what the spikes start from).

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
| Blueprints | Data-only subclasses of C++ classes, created via `AssetTools` + `BlueprintFactory`, defaults set from Python. No graph logic. | low |
| Data Assets / DataTables / Curves | Primary Data Assets and DataTables filled from JSON/CSV kept in the repo (balance tables as text) | low |
| Levels | Created and populated from Python (`LevelEditorSubsystem`, `EditorActorSubsystem`) from JSON specs; World Partition settings per project ADR | medium |
| Materials | `MaterialEditingLibrary` for simple graphs; prefer material instances of existing parents with parameters set from Python | medium |
| Import (FBX/glTF/textures) | `AssetImportTask` with options from Python; post-import checks for collision, LODs, skeleton | low |
| Animation Blueprint | **spike**. Logic in a C++ `UAnimInstance`; the AnimGraph comes from a template (a sample or starter AnimBP imported once, or a minimal graph built by an editor-module helper). Montages created from Python and played from C++. | high |
| Behavior Tree / StateTree | **spike**. Default: C++ AIController + perception, decisions as a C++ state machine or StateTree with C++ tasks/conditions. Asset-authored trees only if the spike shows reliable Python/C++ authoring. | high |
| UMG / CommonUI | **spike**. Widgets with layout built in C++ (`WidgetTree` in `NativeConstruct`) or Slate; styling from Data Assets. Widget Blueprint designer trees are not authored headlessly unless the spike proves it. | high |
| Niagara | Reference and parameterize existing systems (FAB, samples, engine content) from C++ and Data Assets. No graph authoring. | medium |
| Lighting / post-process | Actors and volumes placed and configured from Python; validated by screenshots | medium |
| Input | Enhanced Input actions and mapping contexts created from Python, bound in C++ | low |
| Sound | Reference imported waves/MetaSounds from Data Assets; no graph authoring | low |

## External assets (FAB and others)

- **Acquisition is a human step.** FAB has no automated download API, and licences must be checked by a person (checkpoint `asset-acquisition`). The human adds the pack to the project or a drop folder.
- After that, `asset-integration` catalogs it (`Catalog/assets.json`), and `editor-automation` validates collision, LODs, skeleton compatibility, materials and dependencies.
- Imported packs stay under a read-only content root. Derived assets (material instances, data-only BPs) are created elsewhere.
- Duplicate and unused assets are reported, never deleted without approval.

## Visual validation

- `capture_screenshot` launches the game with rendering on the profile's screenshot map, moves to each bookmark, and saves PNGs.
- `qa-testing` (and `world-builder` for levels) reviews the images directly: is the level lit, are meshes missing, are there checkerboard materials or floating objects.
- Optional baseline comparison: Unreal's screenshot functional tests or an image diff in `ueaio-tools`, with per-bookmark tolerance.
- Screenshots are kept in `Reports/qa/<timestamp>/` so changes are reviewable over time.
