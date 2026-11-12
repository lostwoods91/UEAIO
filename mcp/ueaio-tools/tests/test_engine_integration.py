"""End-to-end checks against a real onboarded project. Run with: UEAIO_PILOT=<project dir> uv run pytest -m engine"""

import json
import os
import time
from pathlib import Path

import pytest

from ueaio_tools.profile import load
from ueaio_tools import lock, warm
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
    for f in leftover.glob("*.umap"):
        f.unlink()
    if leftover.is_dir() and not any(leftover.iterdir()):
        leftover.rmdir()
    assert not leftover.exists()
