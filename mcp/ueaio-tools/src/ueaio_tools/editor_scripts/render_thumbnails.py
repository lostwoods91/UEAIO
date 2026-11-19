"""render_thumbnails: one PNG per static or skeletal mesh under a content root, for the catalog (roadmap phase 8).

Needs a rendering editor (ueaio-tools runs it with mode="editor", rendering=true, often in an asset library
project). argv[1] = payload JSON: {root, limit, size, out_dir, level_name, result_path}. In a scratch level, each
mesh is placed alone at the origin under fixed lighting (key and fill directional lights, a sky light with
the engine's daylight cubemap, manual exposure) and captured from a three-quarter view fitted to its bounds.
Also works out where the mesh origin (pivot) sits relative to its bounds. Saves no content; the scratch
level lands in Saved/ as /Temp/<level_name> and the tool removes it.
Skeletal meshes render in their reference pose.
Writes {"thumbs": [{path, name, type, file, pivot, boundsOrigin, bounds}], "failed": [{path, error}]} to result_path.
"""

import json
import math
import os
import re
import sys

import unreal

payload = json.load(open(sys.argv[1], encoding="utf-8"))
out_dir = payload["out_dir"]
size = int(payload.get("size") or 256)
limit = int(payload.get("limit") or 600)
os.makedirs(out_dir, exist_ok=True)

MESH_CLASSES = ("StaticMesh", "SkeletalMesh")
registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.wait_for_completion()
meshes = [a for a in (registry.get_assets_by_path(payload["root"].rstrip("/"), recursive=True) or [])
          if str(a.asset_class_path.asset_name) in MESH_CLASSES]
meshes.sort(key=lambda a: str(a.package_name))

levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
# /Temp maps to the project's Saved/ folder; the tool deletes this level file after the run.
level_name = payload.get("level_name") or "UEAIO_Thumbnails"
if not levels.new_level(f"/Temp/{level_name}", False):
    raise RuntimeError(f"new_level failed for the thumbnail scratch level /Temp/{level_name}")
world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

key = actors.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(0, 0, 0),
                                    unreal.Rotator(roll=0, pitch=-45, yaw=-30), transient=True)
key.light_component.set_editor_property("intensity", 6.0)
fill = actors.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(0, 0, 0),
                                     unreal.Rotator(roll=0, pitch=-20, yaw=150), transient=True)
fill.light_component.set_editor_property("intensity", 2.0)
fill.light_component.set_editor_property("cast_shadows", False)
sky = actors.spawn_actor_from_class(unreal.SkyLight, unreal.Vector(0, 0, 0), transient=True)
cubemap = unreal.EditorAssetLibrary.load_asset("/Engine/MapTemplates/Sky/DaylightAmbientCubemap")
sky_comp = sky.light_component
sky_comp.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
if cubemap:
    sky_comp.set_editor_property("cubemap", cubemap)
sky_comp.set_editor_property("intensity", 1.0)
sky_comp.recapture_sky()

rt = unreal.RenderingLibrary.create_render_target2d(world, size, size, unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)
pp = unreal.PostProcessSettings()
pp.set_editor_property("override_auto_exposure_method", True)
pp.set_editor_property("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL)
pp.set_editor_property("override_auto_exposure_bias", True)
pp.set_editor_property("auto_exposure_bias", float(payload.get("exposure_bias", 0.0)))
pp.set_editor_property("override_auto_exposure_apply_physical_camera_exposure", True)
pp.set_editor_property("auto_exposure_apply_physical_camera_exposure", False)

FOV = 35.0
VIEW = unreal.Rotator(roll=0, pitch=-25, yaw=35)      # looking down at the front-left three-quarter


def classify_pivot(origin, extent):
    """Where the asset's origin (0,0,0) sits in its bounding box: e.g. bottom-center, bottom-corner, center."""
    def axis(o, e):
        tol = max(1.0, 0.05 * e)
        if abs(o) <= tol:
            return "mid"
        if abs(abs(o) - e) <= tol:
            return "edge"
        return "off"
    zo = origin.z - extent.z          # bounds bottom relative to the pivot
    tol_z = max(1.0, 0.05 * extent.z)
    z = "bottom" if abs(zo) <= tol_z else ("center" if abs(origin.z) <= tol_z else
                                          ("top" if abs(origin.z + extent.z) <= tol_z else "offset"))
    ax, ay = axis(origin.x, extent.x), axis(origin.y, extent.y)
    if ax == "mid" and ay == "mid":
        xy = "center"
    elif ax == "edge" and ay == "edge":
        xy = "corner"
    elif "off" in (ax, ay):
        xy = "offset"
    else:
        xy = "edge"
    if z == "center" and xy == "center":
        return "center"
    return f"{z}-{xy}"


def safe(name, used):
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
    out, n = base, 2
    while out.lower() in used:
        out, n = f"{base}__{n}", n + 1
    used.add(out.lower())
    return out + ".png"


# Imported characters face +Y (yaw 90). Turn skeletal meshes so their front faces the camera (yaw VIEW.yaw + 180).
SKELETAL_YAW = VIEW.yaw + 180.0 - 90.0


def spawn_skeletal(mesh):
    """A SkeletalMeshActor showing mesh in its reference pose (no animation is assigned), front to camera."""
    actor = actors.spawn_actor_from_class(unreal.SkeletalMeshActor, unreal.Vector(0, 0, 0),
                                          unreal.Rotator(roll=0, pitch=0, yaw=SKELETAL_YAW), transient=True)
    comp = actor.skeletal_mesh_component
    for setter in ("set_skinned_asset_and_update", "set_skeletal_mesh_asset", "set_skeletal_mesh"):
        if hasattr(comp, setter):
            getattr(comp, setter)(mesh)
            break
    else:
        comp.set_editor_property("skeletal_mesh_asset", mesh)
    return actor


camera = actors.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(0, 0, 0), VIEW, transient=True)
comp = camera.capture_component2d
comp.set_editor_property("texture_target", rt)
comp.set_editor_property("capture_source", unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR)
comp.set_editor_property("capture_every_frame", False)
comp.set_editor_property("capture_on_movement", False)
comp.set_editor_property("post_process_blend_weight", 1.0)
comp.set_editor_property("post_process_settings", pp)
comp.set_editor_property("fov_angle", FOV)
forward = VIEW.get_forward_vector()

thumbs, failed, used = [], [], set()
unreal.AutomationLibrary.finish_loading_before_screenshot()
for data in meshes[:limit]:
    path = str(data.package_name)
    actor = None
    try:
        mesh = data.get_asset()
        kind = str(data.asset_class_path.asset_name)
        b = mesh.get_bounds()
        origin, extent = b.origin, b.box_extent
        if kind == "SkeletalMesh":
            actor = spawn_skeletal(mesh)
        else:
            actor = actors.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0), transient=True)
            actor.static_mesh_component.set_static_mesh(mesh)
        radius = max(1.0, math.sqrt(extent.x ** 2 + extent.y ** 2 + extent.z ** 2))
        dist = radius / math.sin(math.radians(FOV / 2)) * 1.05
        center = origin
        if kind == "SkeletalMesh":                              # the bounds centre turns with the actor
            yaw = math.radians(SKELETAL_YAW)
            center = unreal.Vector(origin.x * math.cos(yaw) - origin.y * math.sin(yaw),
                                   origin.x * math.sin(yaw) + origin.y * math.cos(yaw), origin.z)
        camera.set_actor_location(unreal.Vector(center.x - forward.x * dist, center.y - forward.y * dist,
                                                center.z - forward.z * dist), False, False)
        comp.capture_scene()                                    # may start shader/Nanite builds
        unreal.AutomationUtilsBlueprintLibrary.finish_all_asset_compilation()
        unreal.AutomationLibrary.finish_loading_before_screenshot()
        comp.capture_scene()
        name = safe(str(data.asset_name), used)
        unreal.RenderingLibrary.export_render_target(world, rt, out_dir, name)
        thumbs.append({"path": path, "name": str(data.asset_name), "type": kind, "file": name,
                       "pivot": classify_pivot(origin, extent),
                       "boundsOrigin": [round(origin.x, 1), round(origin.y, 1), round(origin.z, 1)],
                       "bounds": [round(extent.x * 2, 1), round(extent.y * 2, 1), round(extent.z * 2, 1)]})
    except Exception as exc:
        failed.append({"path": path, "error": str(exc)})
    finally:
        if actor is not None:
            actors.destroy_actor(actor)

with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"thumbs": thumbs, "failed": failed, "total": len(meshes)}, f)
print(f"render_thumbnails: {len(thumbs)} rendered, {len(failed)} failed, {len(meshes)} static/skeletal meshes under {payload['root']}")
