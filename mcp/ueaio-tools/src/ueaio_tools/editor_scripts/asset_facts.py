"""Per-asset facts and issues for the catalog (docs/03), shared by catalog_assets.py and import_assets.py.

Runs inside the editor. facts(asset_data) loads the asset and returns a catalog entry without the
curated fields (category, tags): {name, type, path, folder, ...type-specific facts, issues: [...]}.
"""

import unreal

LARGE_MESH_TRIANGLES = 5000     # a non-Nanite mesh above this with a single LOD gets an issue

_mesh_subsystem = None


def _meshes():
    global _mesh_subsystem
    if _mesh_subsystem is None:
        _mesh_subsystem = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    return _mesh_subsystem


def _bounds(b):
    """Box extent from BoxSphereBounds as full size in cm, rounded."""
    e = b.box_extent
    return [round(e.x * 2, 1), round(e.y * 2, 1), round(e.z * 2, 1)]


def _collision(mesh):
    """(simple shape count, trace flag name). Uses the editor subsystem when there is one (warm/full editor);
    a commandlet (library scans) has no editor subsystems, so read the BodySetup directly."""
    sub = _meshes()
    if sub is not None:
        return (sub.get_simple_collision_count(mesh) + sub.get_convex_collision_count(mesh),
                str(sub.get_collision_complexity(mesh)).split(".")[-1])
    body = mesh.get_editor_property("body_setup")
    if body is None:
        return 0, "CTF_USE_DEFAULT"
    geom = body.get_editor_property("agg_geom")
    count = sum(len(geom.get_editor_property(k)) for k in ("box_elems", "sphere_elems", "sphyl_elems", "convex_elems",
                                                           "tapered_capsule_elems"))
    return count, str(body.get_editor_property("collision_trace_flag")).split(".")[-1]


def _static_mesh(mesh, entry):
    sub = _meshes()
    lods = sub.get_lod_count(mesh) if sub is not None else mesh.get_num_lods()
    simple, complexity = _collision(mesh)
    nanite = bool(mesh.get_editor_property("nanite_settings").get_editor_property("enabled"))
    materials = []
    empty_slots = []
    for i, slot in enumerate(mesh.get_editor_property("static_materials")):
        mat = slot.get_editor_property("material_interface")
        name = str(slot.get_editor_property("material_slot_name"))
        if mat is None:
            empty_slots.append(name or str(i))
        materials.append(mat.get_path_name().split(".")[0] if mat else None)
    triangles = mesh.get_num_triangles(0)
    entry.update({
        "collision": simple > 0 or complexity == "CTF_USE_COMPLEX_AS_SIMPLE",
        "collisionShapes": simple,
        "collisionComplexity": complexity,
        "lods": lods,
        "triangles": triangles,
        "vertices": mesh.get_num_vertices(0),
        "nanite": nanite,
        "materials": materials,
        "bounds": _bounds(mesh.get_bounds()),
    })
    if not entry["collision"]:
        entry["issues"].append("no collision (no simple shapes, not complex-as-simple)")
    if lods <= 1 and not nanite and triangles > LARGE_MESH_TRIANGLES:
        entry["issues"].append(f"single LOD on a {triangles}-triangle non-Nanite mesh")
    if not materials:
        entry["issues"].append("no material slots")
    for name in empty_slots:
        entry["issues"].append(f"empty material slot {name}")


def _skeletal_mesh(mesh, entry):
    skeleton = mesh.get_editor_property("skeleton")
    entry.update({
        "skeleton": skeleton.get_path_name().split(".")[0] if skeleton else None,
        "lods": mesh.get_lod_num() if hasattr(mesh, "get_lod_num") else None,
        "materials": [m.get_editor_property("material_interface").get_path_name().split(".")[0]
                      if m.get_editor_property("material_interface") else None
                      for m in mesh.get_editor_property("materials")],
        "bounds": _bounds(mesh.get_bounds()),
    })
    if skeleton is None:
        entry["issues"].append("no skeleton")
    if any(m is None for m in entry["materials"]):
        entry["issues"].append("empty material slot")


def _texture(tex, entry):
    x, y = tex.blueprint_get_size_x(), tex.blueprint_get_size_y()
    entry["size"] = [x, y]
    if x & (x - 1) or y & (y - 1):
        entry["issues"].append(f"non-power-of-two size {x}x{y} (no mips, no streaming)")


def _material_instance(mi, entry):
    parent = mi.get_editor_property("parent")
    entry["parent"] = parent.get_path_name().split(".")[0] if parent else None
    if parent is None:
        entry["issues"].append("material instance without a parent")


_direct_deps = {}


def _direct(registry, package):
    if package not in _direct_deps:
        options = unreal.AssetRegistryDependencyOptions()  # hard and soft package references, like Migrate
        deps = registry.get_dependencies(unreal.Name(package), options) or []
        _direct_deps[package] = sorted({str(d) for d in deps if str(d).startswith("/Game/") and str(d) != package})
    return _direct_deps[package]


def dependency_closure(registry, package):
    """Every /Game package Migrate would copy along with `package` (recursive), sorted, without itself."""
    seen, stack = set(), list(_direct(registry, package))
    while stack:
        dep = stack.pop()
        if dep in seen or dep == package:
            continue
        seen.add(dep)
        stack.extend(_direct(registry, dep))
    return sorted(seen)


def facts(asset_data, registry=None):
    package = str(asset_data.package_name)
    cls = str(asset_data.asset_class_path.asset_name)
    entry = {"name": str(asset_data.asset_name), "type": cls, "path": package,
             "folder": package.rsplit("/", 1)[0] + "/", "issues": []}
    if registry is not None:
        try:
            entry["dependencies"] = dependency_closure(registry, package)
        except Exception as exc:
            entry["issues"].append(f"dependency scan failed: {exc}")
    try:
        asset = asset_data.get_asset()
        if asset is None:
            entry["issues"].append("failed to load")
        elif isinstance(asset, unreal.StaticMesh):
            _static_mesh(asset, entry)
        elif isinstance(asset, unreal.SkeletalMesh):
            _skeletal_mesh(asset, entry)
        elif isinstance(asset, unreal.Texture2D):
            _texture(asset, entry)
        elif isinstance(asset, unreal.MaterialInstance):
            _material_instance(asset, entry)
    except Exception as exc:  # one broken asset must not stop the scan
        entry["issues"].append(f"fact gathering failed: {exc}")
    return entry


def mark_duplicates(entries):
    """Same asset name in two folders, or two static meshes with identical geometry stats."""
    by_name, by_shape = {}, {}
    for e in entries:
        by_name.setdefault((e["type"], e["name"]), []).append(e)
        if e["type"] == "StaticMesh" and "triangles" in e:
            by_shape.setdefault((e["triangles"], e["vertices"], tuple(e["bounds"])), []).append(e)
    for group in by_name.values():
        if len(group) > 1:
            for e in group:
                others = ", ".join(o["path"] for o in group if o is not e)
                e["issues"].append(f"duplicate name: {others}")
    for group in by_shape.values():
        if len(group) > 1:
            for e in group:
                others = ", ".join(o["path"] for o in group if o is not e)
                e["issues"].append(f"possible duplicate geometry: {others}")
