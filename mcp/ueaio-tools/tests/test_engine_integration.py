"""End-to-end checks against a real onboarded project. Run with: UEAIO_PILOT=<project dir> uv run pytest -m engine"""

import os
from pathlib import Path

import pytest

from ueaio_tools.profile import load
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
    r = run_python_in_editor(profile, code=code)
    assert r["status"] == "ok", r
    assert "/Game/UEAIOTest/UEAIO_TestCurve" in r["saved_packages"]


def test_python_editor_mode(profile):
    r = run_python_in_editor(profile, code="import sys, unreal\nprint('argv', sys.argv[1:])", args=["x1"], mode="editor")
    assert r["status"] == "ok", r
    assert r["output"] == ["argv ['x1']"]


def test_python_error(profile):
    r = run_python_in_editor(profile, code="raise RuntimeError('boom')")
    assert r["status"] == "failed"
    assert "boom" in r["errors"][0]["message"]
