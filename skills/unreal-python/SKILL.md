---
name: unreal-python
description: Proven recipes for creating Unreal content headlessly with Python through ueaio-tools (data-only Blueprints, levels from JSON specs, screenshots, AnimBlueprints, montages, StateTrees, C++-built CommonUI widgets), plus how to look up the Python API. Use before writing any script for run_python_in_editor, or when a content task asks for a new asset type.
---

# Unreal Python recipes (UE 5.8, proven in UEAIO phase 2)

All scripts run through `ueaio-tools.run_python_in_editor`. Never edit `.uasset`/`.umap` files directly.

## Before writing a script

- **Look the API up, don't guess.** Generate the stub once per engine version, then grep it:
  `UnrealEditor-Cmd <uproject> -run=PythonOnlineDocs -unattended -nullrhi` writes `Intermediate/PythonStub/unreal.py` (about 30 MB; this one engine call is allowed outside ueaio-tools, it changes no content). Grep for `^class <Name>(` and read its `def`s and `Editor Properties`.
- **Pick the mode.** `mode="commandlet"` (default, fastest) handles assets, levels, World Partition and graph editing. Use `mode="editor"` for scripts that need full editor start-up, and add `rendering=true` for anything that renders (captures). C++ changes need `build` first.
- **Write create-or-update scripts.** Load the asset if it exists and reset what the script owns. Deleting and recreating an asset in the same run fails: the deleted object stays in memory and an unattended editor won't overwrite it.
- **Save explicitly** (`EditorAssetLibrary.save_asset(path, only_if_is_dirty=False)` or `LevelEditorSubsystem.save_current_level()`). The result's `saved_packages` lists what was written; saving under `content.readOnlyRoots` fails the call.
- Pass inputs as a spec file path in `args` (args may not contain spaces), and read it relative to `unreal.Paths.project_dir()`.

## Data-only Blueprint

```python
factory = unreal.BlueprintFactory(); factory.set_editor_property("parent_class", unreal.load_class(None, "/Script/Module.MyActor"))
bp = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, folder, unreal.Blueprint, factory)   # or load_asset if it exists
unreal.BlueprintEditorLibrary.compile_blueprint(bp)
cdo = unreal.get_default_object(unreal.BlueprintEditorLibrary.generated_class(bp))
cdo.set_editor_property("max_health", 250.0)          # snake_case of the C++ UPROPERTY
unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False)
```

## Level from a JSON spec

- `LevelEditorSubsystem.new_level(path, is_partitioned_world)` or `load_level(path)`; `EditorActorSubsystem.spawn_actor_from_class(cls, location, rotation)`; `set_actor_label`, `set_folder_path`, `set_actor_scale3d`, `static_mesh_component.set_static_mesh(...)`; `save_current_level()`.
- Tag spawned actors (e.g. `ueaio.spec`); on rebuild, destroy only tagged actors.
- **World Partition:** after `load_level`, spatial actors aren't loaded. Call `WorldPartitionBlueprintLibrary.load_actors([d.guid for d in WorldPartitionBlueprintLibrary.get_actor_descs()])` before querying or rebuilding, or you'll miss actors and duplicate them.
- `unreal.Rotator(roll=, pitch=, yaw=)`: use keywords, the positional order is easy to get wrong.

## Screenshots from bookmarks (`mode="editor"`, `rendering=true`)

Per bookmark: spawn a transient `SceneCapture2D`; `capture_source = SCS_FINAL_COLOR_LDR`; no per-frame capture; post-process with `auto_exposure_method = AEM_MANUAL` and physical camera exposure off; render target `RTF_RGBA8_SRGB`. Capture once, then `AutomationUtilsBlueprintLibrary.finish_all_asset_compilation()` and `AutomationLibrary.finish_loading_before_screenshot()`, capture again, `RenderingLibrary.export_render_target(world, rt, dir, name)`. Runs are pixel-identical.

## Blueprint and AnimBlueprint graphs (`BlueprintGraphEditor`)

- `editor = unreal.BlueprintGraphEditor.get_graph_editor(unreal.BlueprintEditorLibrary.find_graph(bp, "AnimGraph"))`
- Nodes come from the editor's right-click action names: `editor.list_available_nodes([])` lists them (dump to a file and grep; about 32k), and `editor.create_node_from_name("Animation|BlendSpaces|Blendspace'BS_X'", unreal.Vector2D(x, y), [])` creates one. C++ property getters are `"Variables|<Category>|Get<Name>"`.
- Pins: `BlueprintEditorLibrary.find_output_pin(node, "Pose")` / `find_input_pin(node, "Result")`, then `out.try_create_connection(in_)`. Print `list_all_pins(node)` to learn pin names.
- Compile, then check `editor.list_nodes_with_errors()` is empty.
- AnimBP: `AnimBlueprintFactory` with `target_skeleton` and `parent_class` = the C++ `UAnimInstance`. Keep all logic and state in C++; graphs stay flat (blend spaces, Blend Poses by Enum/Bool, `Slot'DefaultSlot'`, IK). Read the blend space's axes first (`blend_parameters`): wiring Speed to the wrong axis silently gives an idle pose.
- Not possible from Python: state machine states and transitions (no actions inside state machine graphs), Behavior Tree graphs.

## Montages

- `AnimMontageFactory(source_animation=seq)` + `create_asset`. Notifies: `AnimationLibrary.add_animation_notify_track` / `add_animation_notify_event(montage, track, time, notify_class)` with C++ `UAnimNotify` classes.
- Sections need the editor-module helper: `unreal.<EditorModule>Library.set_montage_sections(montage, names, start_times)` and `set_montage_next_section(montage, section, next)`.

## StateTree

Python can't create StateTrees or add states. Add the helper with `ueaio_init.py add-editor-extra <project> --name <EditorModule> --extra statetree`, then:

```python
lib = unreal.<EditorModule>StateTreeLibrary
tree = lib.create_state_tree_asset("/Game/AI", "ST_Enemy", unreal.load_class(None, "/Script/Module.MySchema"))
error = lib.build_state_tree_from_json(tree, spec_text)   # "" on success, else the reason (incl. compiler messages)
```

Spec: `{"states": [{"name", "tasks": [{"struct": "/Script/Module.MyTask", "props": {"Prop": "text value"}}], "transitions": [{"trigger": "OnStateCompleted", "type": "GotoState", "target": "Other"}], "children": [...]}]}`. Struct paths drop the C++ `F` prefix. Tasks, conditions and schemas are C++.

## UI (CommonUI) — C++, not Python

Build the widget tree in C++ in an `Initialize()` override of a `UCommonActivatableWidget` subclass (`WidgetTree->ConstructWidget<...>`, set `WidgetTree->RootWidget`). Don't use `NativeOnInitialized`: it doesn't run without a player context. Check visuals by rendering with `FWidgetRenderer` in a `rendering=true` test.

## Headless test pitfalls (C++ automation tests)

- Animation in an editor-world test: set `VisibilityBasedAnimTickOption = AlwaysTickPoseAndRefreshBones` (unrendered meshes stop refreshing bones), disable `a.ParallelAnimEvaluation`, and tick with `TickAnimation` + `RefreshBoneTransforms`.
- Runtime-module tests that use `GEditor` need `UnrealEd` in `PrivateDependencyModuleNames` only when `Target.bBuildEditor`, and `#if WITH_EDITOR`.
