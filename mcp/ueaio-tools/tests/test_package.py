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


class _FakeGame:
    """Stands in for the packaged exe: writes a log that loads `loads`, then exits 0."""
    loads = "/Game/Test/L_Default"
    last_cmd = None

    def __init__(self, cmd, **_):
        _FakeGame.last_cmd = cmd
        log = next(a for a in cmd if a.startswith("-abslog=")).split("=", 1)[1]
        Path(log).write_text(f"LogGlobalStatus: UEngine::LoadMap Load map complete {_FakeGame.loads}\n", encoding="utf-8")
        self.pid = 1

    def wait(self, timeout=None):
        return 0


def test_launch_test_map(tmp_path, monkeypatch):
    p = make_project(tmp_path)
    folder = package.package_dir(p, "Win64", "Development")
    folder.mkdir(parents=True)
    (folder / "Game.exe").write_bytes(b"MZ")
    monkeypatch.setattr(package.subprocess, "Popen", _FakeGame)
    r = package.launch_test(p, seconds=1)
    assert r["status"] == envelope.OK and "map" not in r and _FakeGame.last_cmd[1] == "-unattended"
    _FakeGame.loads = "/Game/Maps/L_Dungeon"
    r = package.launch_test(p, seconds=1, map="/Game/Maps/L_Dungeon.L_Dungeon")
    assert r["status"] == envelope.OK and _FakeGame.last_cmd[1] == "/Game/Maps/L_Dungeon"
    assert r["loaded_maps"] == ["/Game/Maps/L_Dungeon"]
    _FakeGame.loads = "/Game/Test/L_Default"  # map not cooked: the game falls back to its default map
    r = package.launch_test(p, seconds=1, map="/Game/Maps/L_Village")
    assert r["status"] == envelope.FAILED and [e["code"] for e in r["errors"]] == ["WRONG_MAP"]
    assert "instead of /Game/Maps/L_Village" in r["summary"]
    assert [e["code"] for e in package.launch_test(p, map="L_Village")["errors"]] == ["BAD_MAP"]


def test_packaged_tests_write_run_record(tmp_path, monkeypatch):
    p = make_project(tmp_path)
    folder = package.package_dir(p, "Win64", "Development")
    folder.mkdir(parents=True)
    exe = folder / "Game.exe"
    exe.write_bytes(b"MZ")
    (folder / package.MANIFEST).write_text(json.dumps({"config": "Development", "commit": "abc", "dirty": []}),
                                           encoding="utf-8")

    def fake_run(cmd, log_path, *, cwd, timeout_s):
        report = Path(next(a for a in cmd if a.startswith("-ReportExportPath=")).split("=", 1)[1])
        report.mkdir(parents=True)
        (report / "index.json").write_text(json.dumps({"tests": [
            {"fullTestPath": "Game.Functional.Play.StartAndMove", "state": "Success", "entries": []}]}),
            encoding="utf-8")
        return package.runner.RunResult(0, False, 1.0, log_path)

    monkeypatch.setattr(package.runner, "run", fake_run)
    r = package.run_packaged_tests(p, rendering=True)
    assert r["status"] == envelope.OK, r
    [(run_dir, rec)] = package.packaged_test_runs(p)
    assert rec["commit"] == "abc" and rec["config"] == "Development" and rec["rendering"] is True
    assert rec["tests"] == [{"name": "Game.Functional.Play.StartAndMove", "state": "Success"}]
