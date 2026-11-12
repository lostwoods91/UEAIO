"""package / run_packaged_tests / launch_test helpers and the UAT log parser; no engine needed."""

import json
from pathlib import Path

from ueaio_tools import envelope
from ueaio_tools.parsers import uat
from ueaio_tools.profile import load
from ueaio_tools.tools import package

FIXTURES = Path(__file__).parent / "fixtures"


def make_project(tmp_path):
    (tmp_path / "Game.uproject").write_text("{}", encoding="utf-8")
    (tmp_path / ".ueaio").mkdir()
    (tmp_path / ".ueaio" / "project.json").write_text(json.dumps({
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"}}), encoding="utf-8")
    return load(tmp_path)


def test_uat_success():
    p = uat.parse((FIXTURES / "uat_success.log").read_text(encoding="utf-8"))
    assert p.errors == [] and p.exit_code == 0 and p.duration_s == 53.22 and p.stage == "archive"


def test_uat_link_locked():
    p = uat.parse((FIXTURES / "uat_link_locked.log").read_text(encoding="utf-8"))
    codes = [e["code"] for e in p.errors]
    assert codes.count("LNK1104") == 2 and p.exit_code == 6 and p.stage == "build"
    assert any(e["code"] in ("UAT", "UBT") and "Command failed" in e["message"] for e in p.errors)


def test_uat_cook_error():
    p = uat.parse((FIXTURES / "uat_cook_error.log").read_text(encoding="utf-8"))
    assert [e["code"] for e in p.errors] == ["LogCook"] and "L_Missing" in p.errors[0]["message"]
    assert p.stage == "cook" and p.warnings == 1 and p.exit_code == 25


def test_functional_filter_default(tmp_path):
    assert make_project(tmp_path).data["tests"]["functionalFilter"] == "Game.Functional."


def test_find_exe_and_missing_package(tmp_path):
    p = make_project(tmp_path)
    r = package.run_packaged_tests(p)
    assert r["status"] == envelope.FAILED and "run package() first" in r["summary"]
    assert "run package() first" in package.launch_test(p)["summary"]
    folder = package.package_dir(p, "Win64", "Development")
    folder.mkdir(parents=True)
    (folder / "Game.exe").write_bytes(b"MZ")
    assert package.find_exe(p, folder) == folder / "Game.exe"
    assert package._resolve_exe(p, None)[0] == folder / "Game.exe"
    assert package._resolve_exe(p, "../elsewhere.exe")[0] is None


def test_criticals():
    text = "LogWindows: Error: === Critical error ===\nLogTemp: fine\nLogOutputDevice: Error: Ensure condition failed: x"
    assert [e["code"] for e in package._criticals(text)] == ["CRITICAL", "CRITICAL"]
