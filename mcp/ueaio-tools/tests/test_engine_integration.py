"""End-to-end checks against a real onboarded project. Run with: UEAIO_PILOT=<project dir> uv run pytest -m engine"""

import json
import os
import shutil
import time
from pathlib import Path

import pytest

from ueaio_tools.profile import load
from ueaio_tools import lock, warm
from ueaio_tools.tools import catalog as content_catalog
from ueaio_tools.tools import content
from ueaio_tools.tools import package as pkg
from ueaio_tools.tools.build import build
from ueaio_tools.tools.python import run_python_in_editor
from ueaio_tools.tools.tests import run_tests

PILOT = os.environ.get("UEAIO_PILOT")
pytestmark = [
    pytest.mark.engine,
    pytest.mark.skipif(not PILOT, reason="UEAIO_PILOT not set"),
]


@pytest.fixture(scope="module")
def profile():
    return load(Path(PILOT))


def test_build_editor(profile):
    r = build(profile)
    assert r["status"] == "ok", r


def test_smoke_tests(profile):
    r = run_tests(profile, smoke=True)
    assert r["status"] == "ok", r
    assert r["filter"] == profile.data["tests"]["smokeFilter"]
    assert any(t["state"] == "Success" for t in r["tests"])


def test_no_matching_tests(profile):
    r = run_tests(profile, "UEAIO.NoSuchTest.")
    assert r["status"] == "failed"
    assert r["summary"].startswith("No tests matched")


def test_python_inline(profile):
    r = run_python_in_editor(profile, code="import unreal\nprint('engine', unreal.SystemLibrary.get_engine_version())")
    assert r["status"] == "ok", r
    assert len(r["output"]) == 1 and r["output"][0].startswith("engine "), r["output"]


def test_python_reports_saved_packages(profile):
    code = (
        "import unreal\n"
        "path = '/Game/UEAIOTest/UEAIO_TestCurve'\n"
        "tools = unreal.AssetToolsHelpers.get_asset_tools()\n"
        "if not unreal.EditorAssetLibrary.does_asset_exist(path):\n"
        "    tools.create_asset('UEAIO_TestCurve', '/Game/UEAIOTest', unreal.CurveFloat, unreal.CurveFloatFactory())\n"
        "assert unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False)\n"
        "unreal.EditorAssetLibrary.delete_directory('/Game/UEAIOTest')\n"
    )
    r = run_python_in_editor(profile, code=code, mode="commandlet")
    assert r["status"] == "ok", r
    assert "/Game/UEAIOTest/UEAIO_TestCurve" in r["saved_packages"]


def test_python_editor_mode(profile):
    r = run_python_in_editor(profile, code="import sys, unreal\nprint('argv', sys.argv[1:])", args=["x1"], mode="editor")
    assert r["status"] == "ok", r
    assert r["output"] == ["argv ['x1']"]


def test_python_error(profile):
    r = run_python_in_editor(profile, code="raise RuntimeError('boom')", mode="commandlet")
    assert r["status"] == "failed"
    assert "boom" in r["errors"][0]["message"]


# ------------------------------------------------------------------------------ warm editor (phase 5)

TEST_MAP = "/Game/UEAIOTest/L_EngineTest"
LEVEL_CODE = """
import unreal, sys
mesh = unreal.EditorAssetLibrary.load_asset('/Engine/BasicShapes/Cube')
lv = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
acts = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
path = '%s'
if unreal.EditorAssetLibrary.does_asset_exist(path):
    lv.load_level(path)
    acts.destroy_actors(acts.get_all_level_actors())
else:
    lv.new_level(path, False)
acts.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(0, 0, 500), unreal.Rotator(pitch=-45, yaw=30, roll=0))
acts.spawn_actor_from_class(unreal.SkyLight, unreal.Vector(0, 0, 600))
floor = acts.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0))
floor.static_mesh_component.set_static_mesh(mesh)
floor.set_actor_scale3d(unreal.Vector(10, 10, 0.2))
acts.spawn_actor_from_class(unreal.PlayerStart, unreal.Vector(0, 0, 150))
if sys.argv[1:] == ['broken']:
    acts.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(300, 0, 50)).set_actor_label('NoMeshBlock')
assert lv.save_current_level()
print('level saved')
""" % TEST_MAP


def test_warm_inline_is_fast(profile):
    r = run_python_in_editor(profile, code="import unreal\nprint('warm', unreal.SystemLibrary.get_engine_version())")
    assert r["status"] == "ok" and r["mode"] == "warm", r
    t0 = time.monotonic()
    r = run_python_in_editor(profile, code="print('again')")
    assert r["output"] == ["again"] and time.monotonic() - t0 < 5, r
    assert warm.status(profile)["running"]


def test_warm_lock_and_saved_packages(profile):
    try:
        r = run_python_in_editor(profile, code=LEVEL_CODE, args=["good"], task_id="T-ENGINE")
        assert r["status"] == "ok", r
        assert TEST_MAP in r["saved_packages"]
        other = run_python_in_editor(profile, code="print(1)", task_id="T-OTHER")
        assert other["status"] == "locked" and "T-ENGINE" in other["summary"]
        assert build(profile)["status"] == "locked"
    finally:
        lock.release(profile, "T-ENGINE")


def test_query_and_validate(profile):
    q = content.query_assets(profile, path="/Game/UEAIOTest", class_name="World")
    assert q["status"] == "ok" and any(a["path"].startswith(TEST_MAP) for a in q["assets"]), q
    assert content.validate_assets(profile, [TEST_MAP])["status"] == "ok"
    try:
        r = run_python_in_editor(profile, code=LEVEL_CODE, args=["broken"], task_id="T-ENGINE")
        assert r["status"] == "ok", r
        v = content.validate_assets(profile, [TEST_MAP])
        assert v["status"] == "failed" and "NoMeshBlock (StaticMeshActor) has no static mesh" in v["errors"][0]["message"], v
        r = run_python_in_editor(profile, code=LEVEL_CODE, args=["good"], task_id="T-ENGINE")
        assert content.validate_assets(profile, [TEST_MAP])["status"] == "ok"
    finally:
        lock.release(profile, "T-ENGINE")


def test_capture_screenshot_reproducible(profile):
    spec = profile.root / "Specs" / "screenshots" / "_engine_test.json"
    baselines = content.baseline_dir_for(profile, spec)
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text(json.dumps({"map": TEST_MAP, "resolution": [320, 180], "exposure": {"bias": 0},
                                "bookmarks": [{"name": "top", "location": [-600, -600, 500], "rotation": [-35, 45, 0]}]}),
                    encoding="utf-8")
    try:
        first = content.capture_screenshot(profile, profile.rel(spec), update_baseline=True)
        assert first["status"] == "ok", first
        second = content.capture_screenshot(profile, profile.rel(spec))
        assert second["status"] == "ok" and second["images"][0]["baseline_diff"] <= 2.0, second
    finally:
        spec.unlink(missing_ok=True)
        for f in baselines.glob("*.png"):
            f.unlink()
        if baselines.is_dir():
            baselines.rmdir()


KIT_PATH = "/Game/UEAIOTest/Kit"


def _write_cube_gltf(folder: Path) -> Path:
    """A 100 cm cube as a self-contained glTF (positions + indices, embedded buffer). glTF units are metres."""
    import base64
    import struct
    s = 0.5
    verts = [(x, y, z) for x in (-s, s) for y in (-s, s) for z in (0.0, 2 * s)]
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
             (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    pos = b"".join(struct.pack("<3f", *v) for v in verts)
    idx = b"".join(struct.pack("<3H", *f) for f in faces)
    buf = pos + idx
    gltf = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "SM_TestCube"}],
        "meshes": [{"name": "SM_TestCube", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "buffers": [{"byteLength": len(buf), "uri": "data:application/octet-stream;base64," + base64.b64encode(buf).decode()}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos), "target": 34962},
                        {"buffer": 0, "byteOffset": len(pos), "byteLength": len(idx), "target": 34963}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3",
                       "min": [-s, -s, 0.0], "max": [s, s, 2 * s]},
                      {"bufferView": 1, "componentType": 5123, "count": 36, "type": "SCALAR"}],
    }
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SM_TestCube.gltf"
    path.write_text(json.dumps(gltf), encoding="utf-8")
    return path


def test_import_and_catalog(profile, tmp_path):
    _write_cube_gltf(tmp_path / "Drop" / "Props")
    try:
        r = content_catalog.import_assets(profile, str(tmp_path / "Drop"), KIT_PATH, "T-ENGINE", replace=True)
        assert r["status"] == "ok" and any(p.startswith(KIT_PATH + "/Props/") for p in r["imported"]), r
        assert content.validate_assets(profile, [KIT_PATH])["status"] == "ok"
        c = content_catalog.catalog_assets(profile, KIT_PATH, "EngineTestKit", source="test", licence="none")
        assert c["status"] == "ok" and c["counts"].get("StaticMesh", 0) >= 1, c
        scan = json.loads((profile.root / c["scan_path"]).read_text(encoding="utf-8"))
        mesh = next(a for a in scan["assets"] if a["type"] == "StaticMesh")
        assert mesh["triangles"] == 12 and mesh["lods"] >= 1 and mesh["pack"] == "EngineTestKit", mesh
        assert all(abs(b - 100) < 1 for b in mesh["bounds"]), mesh
    finally:
        lock.release(profile, "T-ENGINE")
        (profile.state_dir("catalog") / "scans" / "EngineTestKit.json").unlink(missing_ok=True)


def test_catalog_from_asset_library(profile, tmp_path):
    """A content-only library project next to the target: import a cube there (cold editor on the library),
    then catalog it from the target with library=...; nothing lands in the target."""
    import dataclasses
    lib = tmp_path / "TestLib"
    (lib / "Content").mkdir(parents=True)
    uproject = lib / "TestLib.uproject"
    uproject.write_text(json.dumps({"FileVersion": 3, "EngineAssociation": profile.data["engine"]["version"],
                                    "Category": "", "Description": ""}), encoding="utf-8")
    gltf = _write_cube_gltf(tmp_path / "Drop")
    lib_profile = dataclasses.replace(profile, data={**profile.data,
                                                     "assetLibraries": [{"name": "TestLib", "uproject": uproject.as_posix()}]})
    env, result, _ = content._run_editor_script(
        lib_profile, "import_assets", {"files": [str(gltf)], "dest_path": "/Game/LibKit", "replace": True, "subdirs": {}},
        mode="commandlet", uproject=uproject)
    assert result and result["imported"], (env, result)
    assert any((lib / "Content" / "LibKit").rglob("*.uasset"))
    try:
        c = content_catalog.catalog_assets(lib_profile, "/Game/LibKit", "LibKit", source="test", licence="none",
                                           library="TestLib")
        assert c["status"] == "ok" and "in library 'TestLib'" in c["summary"], c
        scan = json.loads((profile.root / c["scan_path"]).read_text(encoding="utf-8"))
        mesh = next(a for a in scan["assets"] if a["type"] == "StaticMesh")
        assert mesh["triangles"] == 12 and mesh["inProject"] is False and mesh["library"] == "TestLib", mesh
        assert isinstance(mesh.get("dependencies"), list), mesh           # /Game closure recorded for migration plans
        assert not (profile.root / "Content" / "LibKit").exists()
        _migrate_from_library(lib_profile, scan)
    finally:
        (profile.state_dir("catalog") / "scans" / "LibKit.json").unlink(missing_ok=True)


def _migrate_from_library(profile, scan):
    """migrate_assets end to end: put the scanned cube in the catalog, migrate it headless from the library,
    check the mesh and its dependencies are files in the target and inProject flips. Restores the catalog and
    removes the migrated folder afterwards."""
    cat_file = content_catalog.catalog_file(profile)
    backup = cat_file.read_bytes() if cat_file.is_file() else None
    target = profile.root / "Content" / "LibKit"
    try:
        data = json.loads(backup) if backup else {"schemaVersion": 1, "packs": [], "assets": []}
        data["assets"] += [{**a, "pack": "LibKit"} for a in scan["assets"] if a["type"] == "StaticMesh"]
        cat_file.parent.mkdir(parents=True, exist_ok=True)
        cat_file.write_text(content_catalog.dump_catalog(data), encoding="utf-8")
        mesh = next(a for a in scan["assets"] if a["type"] == "StaticMesh")
        r = content_catalog.migrate_assets(profile, [mesh["path"]], "T-TEST-MIGRATE")
        assert r["status"] == "ok" and r["copied"] >= 1 and not r.get("missing"), r
        assert (target / (content_catalog._package(mesh["path"])[len("/Game/LibKit/"):] + ".uasset")).is_file()
        for dep in mesh.get("dependencies") or []:
            assert content_catalog._game_file(profile, dep) is not None, dep
        after = json.loads(cat_file.read_text(encoding="utf-8"))
        assert next(a for a in after["assets"] if a["path"] == mesh["path"])["inProject"] is True
        v = content.validate_assets(profile, paths=["/Game/LibKit"])
        assert v["status"] == "ok", v
    finally:
        lock.release(profile, "T-TEST-MIGRATE")
        if backup is None:
            cat_file.unlink(missing_ok=True)
        else:
            cat_file.write_bytes(backup)
        warm.stop(profile)          # let go of the migrated files before deleting them
        if target.is_dir():
            shutil.rmtree(target)


def test_build_stops_warm_editor(profile):
    run_python_in_editor(profile, code="print(1)")
    r = build(profile)
    assert r["status"] == "ok" and r.get("warm_editor_stopped"), r
    assert not warm.status(profile)["running"]


def test_package_and_packaged_tests(profile):
    """Needs at least one ClientContext test under tests.functionalFilter whose map is in MapsToCook."""
    r = pkg.package(profile)
    assert r["status"] == "ok" and r["build_path"].endswith(".exe"), r
    t = pkg.run_packaged_tests(profile)
    assert t["status"] == "ok" and t["tests"], t
    none = pkg.run_packaged_tests(profile, "UEAIO.NoSuchTest.")
    assert none["status"] == "failed" and "No tests matched" in none["summary"]
    launch = pkg.launch_test(profile, seconds=10)
    assert launch["status"] == "ok", launch


def test_zz_cleanup_test_map(profile):
    """Remove the test map. EditorAssetLibrary deletion leaves the file on disk in UE 5.8 headless runs
    (known issue, docs/05), so the test removes its own untracked leftover after the editor stopped."""
    warm.stop(profile)
    leftover = profile.root / "Content" / "UEAIOTest"
    for f in sorted(leftover.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        if f.is_file() and f.suffix in (".umap", ".uasset"):
            f.unlink()
        elif f.is_dir() and not any(f.iterdir()):
            f.rmdir()
    if leftover.is_dir() and not any(leftover.iterdir()):
        leftover.rmdir()
    assert not leftover.exists()
