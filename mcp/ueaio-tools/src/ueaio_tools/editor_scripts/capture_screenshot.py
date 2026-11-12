"""capture_screenshot: deterministic screenshots from fixed camera bookmarks (proven in roadmap phase 2).

Needs a rendering editor (ueaio-tools runs it with mode="editor", rendering=true).
argv[1] = payload JSON: {spec: {map, resolution, exposure, bookmarks: [{name, location, rotation}]},
out_dir, result_path}. Writes <out_dir>/<bookmark>.png per bookmark and {"images": [...]} to result_path.
Rotation is [pitch, yaw, roll]. Exposure is fixed (manual, no eye adaptation) so runs are comparable.
"""

import json
import os
import sys

import unreal

payload = json.load(open(sys.argv[1], encoding="utf-8"))
spec = payload["spec"]
out_dir = payload["out_dir"]
os.makedirs(out_dir, exist_ok=True)

levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
if not levels.load_level(spec["map"]):
    raise RuntimeError(f"load_level failed: {spec['map']}")
world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
try:  # World Partition: spatial actors aren't loaded by load_level
    descs = unreal.WorldPartitionBlueprintLibrary.get_actor_descs()
    if descs:
        unreal.WorldPartitionBlueprintLibrary.load_actors([d.guid for d in descs])
except Exception as exc:  # plain maps
    unreal.log(f"capture_screenshot: no World Partition actors to load ({exc})")
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

w, h = spec.get("resolution", [1280, 720])
rt = unreal.RenderingLibrary.create_render_target2d(world, w, h, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)

exposure = spec.get("exposure", {})
pp = unreal.PostProcessSettings()
pp.set_editor_property("override_auto_exposure_method", True)
pp.set_editor_property("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL)
pp.set_editor_property("override_auto_exposure_bias", True)
pp.set_editor_property("auto_exposure_bias", float(exposure.get("bias", 0.0)))
pp.set_editor_property("override_auto_exposure_apply_physical_camera_exposure", True)
pp.set_editor_property("auto_exposure_apply_physical_camera_exposure", False)

unreal.AutomationLibrary.finish_loading_before_screenshot()

images = []
for bookmark in spec["bookmarks"]:
    location = unreal.Vector(*[float(v) for v in bookmark["location"]])
    pitch, yaw, roll = (list(bookmark.get("rotation", [0, 0, 0])) + [0, 0, 0])[:3]
    camera = actors.spawn_actor_from_class(unreal.SceneCapture2D, location,
                                           unreal.Rotator(roll=roll, pitch=pitch, yaw=yaw), transient=True)
    comp = camera.capture_component2d
    comp.set_editor_property("texture_target", rt)
    comp.set_editor_property("capture_source", unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR)
    comp.set_editor_property("capture_every_frame", False)
    comp.set_editor_property("capture_on_movement", False)
    comp.set_editor_property("post_process_blend_weight", 1.0)
    comp.set_editor_property("post_process_settings", pp)
    if "fov" in bookmark:
        comp.set_editor_property("fov_angle", float(bookmark["fov"]))
    # The first capture can trigger shader compilation; finish it, then capture for real.
    comp.capture_scene()
    unreal.AutomationUtilsBlueprintLibrary.finish_all_asset_compilation()
    unreal.AutomationLibrary.finish_loading_before_screenshot()
    comp.capture_scene()
    name = f"{bookmark['name']}.png"
    unreal.RenderingLibrary.export_render_target(world, rt, out_dir, name)
    actors.destroy_actor(camera)
    images.append(os.path.join(out_dir, name))

with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"images": images}, f)
print(f"capture_screenshot: {len(images)} image(s)")
