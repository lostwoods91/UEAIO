"""Package manifest, rendering and Shipping launch tests, release_check and approve_release; no engine needed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ueaio_tools import envelope, ini
from ueaio_tools.parsers import uat
from ueaio_tools.profile import load
from ueaio_tools.tools import package, release

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git not installed")

ENGINE_INI = """[/Script/EngineSettings.GameMapsSettings]
GameDefaultMap=/Game/Maps/L_Menu.L_Menu
"""
GAME_INI = """[/Script/EngineSettings.GeneralProjectSettings]
ProjectName=Game
ProjectVersion=0.1.0

[/Script/UnrealEd.ProjectPackagingSettings]
+MapsToCook=(FilePath="/Game/Maps/L_A")
+MapsToCook=(FilePath="/Game/Test/L_T")
+MapsToCook=(FilePath="/Game/Spikes/L_S")
-MapsToCook=(FilePath="/Game/Spikes/L_S")
"""


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout


def make_repo(tmp_path, checkpoints=("commit", "package-release"), release_cfg=None):
    root = tmp_path / "Game"
    root.mkdir()
    (root / "Game.uproject").write_text("{}", encoding="utf-8")
    (root / ".ueaio").mkdir()
    rel = release_cfg if release_cfg is not None else {
        "config": "Shipping", "testConfig": "Development", "maps": ["/Game/Maps/L_Menu", "/Game/Maps/L_A"],
        "extraCookedMaps": ["/Game/Test/L_T"], "playthroughTests": ["Game.Functional.Play."]}
    (root / ".ueaio" / "project.json").write_text(json.dumps({
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"},
        "humanCheckpoints": list(checkpoints), "release": rel}), encoding="utf-8")
    (root / ".gitignore").write_text(".ueaio/cache/\nSaved/\n", encoding="utf-8")
    (root / "Config").mkdir()
    (root / "Config/DefaultEngine.ini").write_text(ENGINE_INI, encoding="utf-8")
    (root / "Config/DefaultGame.ini").write_text(GAME_INI, encoding="utf-8")
    (root / "Source/Game").mkdir(parents=True)
    (root / "Source/Game/A.cpp").write_text("int a = 1;\n", encoding="utf-8")
    (root / "Reports/requests").mkdir(parents=True)
    (root / "Reports/requests/2026-11-20-release.md").write_text("# Request\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return load(root)


def fake_package(p, config, warnings=0, lines=None):
    folder = package.package_dir(p, "Win64", config)
    (folder / "Game/Binaries/Win64").mkdir(parents=True)
    exe = folder / "Game.exe"
    exe.write_bytes(b"MZ")
    if config == "Shipping":
        (folder / "Game/Binaries/Win64/Game-Win64-Shipping.exe").write_bytes(b"MZ")
    package.write_manifest(p, folder, "Win64", config, exe, warnings, lines or [], 12)
    return folder


PLAY = [{"name": "Game.Functional.Play.StartAndMove", "state": "Success"}]


def fake_run(p, config="Development", tests=None, rendering=True, commit=None, stamp="2026-11-20T120000"):
    run_dir = p.reports_dir / "packaged-tests" / stamp
    run_dir.mkdir(parents=True)
    head = commit or git(p.root, "rev-parse", "HEAD").strip()
    package._write_run_record(run_dir, {"filter": "Game.Functional.", "config": config, "commit": head,
                                        "rendering": rendering, "ran_at": stamp,
                                        "tests": PLAY if tests is None else tests})
    return run_dir


def statuses(result):
    return {i["check"]: i["status"] for i in result["items"]}


# ---------------------------------------------------------------- helpers

def test_ini_values(tmp_path):
    path = tmp_path / "DefaultGame.ini"
    path.write_text(GAME_INI, encoding="utf-8")
    cooked = [ini.struct_path(v) for v in ini.values(path, release.PACKAGING_SETTINGS, "MapsToCook")]
    assert cooked == ["/Game/Maps/L_A", "/Game/Test/L_T"]
    assert ini.value(path, package.GENERAL_SETTINGS, "ProjectVersion") == "0.1.0"
    assert ini.value(path, package.GENERAL_SETTINGS, "Missing") is None
    assert ini.map_package("/Game/Maps/L_Menu.L_Menu") == "/Game/Maps/L_Menu"


def test_uat_warning_lines():
    text = "\n".join(["[2026.11.20-10.00.00:000][  1]LogCook: Warning: Missing thing A",
                      "[2026.11.20-10.00.01:000][  2]LogCook: Warning: Missing thing A",
                      "LogLinker: Warning: Other thing B"])
    p = uat.parse(text)
    assert p.warnings == 3 and p.warning_lines == ["LogCook: Warning: Missing thing A", "LogLinker: Warning: Other thing B"]


def test_manifest_and_exe_config(tmp_path):
    p = make_repo(tmp_path)
    folder = fake_package(p, "Shipping", warnings=2, lines=["LogCook: Warning: x"])
    m = package.read_manifest(folder)
    assert m["config"] == "Shipping" and m["version"] == "0.1.0" and m["dirty"] == [] and len(m["commit"]) == 40
    assert m["cook_warnings"] == 2 and m["exe"] == "Game.exe"
    assert package.exe_config(folder / "Game.exe") == "Shipping"
    (folder / package.MANIFEST).unlink()      # no manifest: the binaries' names tell
    assert package.exe_config(folder / "Game.exe") == "Shipping"


def test_rendering_flag():
    cmd = package._game_cmd(Path("G.exe"), Path("g.log"), ["/Game/M"], rendering=True)
    assert "-nullrhi" not in cmd and "-RenderOffscreen" in cmd and "-windowed" not in cmd and "-ResX=1280" in cmd
    assert "-nullrhi" in package._game_cmd(Path("G.exe"), Path("g.log"), [])


def test_packaged_tests_refuse_shipping(tmp_path):
    p = make_repo(tmp_path)
    fake_package(p, "Shipping")
    r = package.run_packaged_tests(p, config="Shipping")
    assert r["status"] == envelope.FAILED and r["errors"][0]["code"] == "NO_AUTOMATION"


class _Game:
    """A packaged game that keeps running (wait raises TimeoutExpired) or exits at once."""
    keeps_running = True
    crash_dir: Path | None = None

    def __init__(self, cmd, **_):
        self.pid = 1
        if _Game.crash_dir:
            (_Game.crash_dir / "UECC-Windows-1").mkdir(parents=True, exist_ok=True)

    def wait(self, timeout=None):
        if _Game.keeps_running and timeout is not None:
            raise subprocess.TimeoutExpired("game", timeout)
        return 3


def test_shipping_launch_test(tmp_path, monkeypatch):
    p = make_repo(tmp_path)
    folder = fake_package(p, "Shipping")
    monkeypatch.setattr(package.subprocess, "Popen", _Game)
    monkeypatch.setattr(package.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    _Game.keeps_running, _Game.crash_dir = True, None
    r = package.launch_test(p, seconds=1, config="Shipping", map="/Game/Maps/L_A")
    assert r["status"] == envelope.OK and r["log_checked"] is False and r["map_verified"] is False
    _Game.keeps_running = False
    r = package.launch_test(p, seconds=1, config="Shipping")
    assert r["status"] == envelope.FAILED and [e["code"] for e in r["errors"]] == ["EXITED_EARLY"]
    _Game.keeps_running, _Game.crash_dir = True, tmp_path / "local" / "Game" / "Saved" / "Crashes"
    r = package.launch_test(p, seconds=1, config="Shipping")
    assert r["status"] == envelope.FAILED and r["errors"][0]["code"] == "CRASH_REPORT"
    assert "crashed" in r["summary"]
    _Game.crash_dir = None
    assert folder.is_dir()


# ---------------------------------------------------------------- release_check

def test_release_check_ready(tmp_path):
    p = make_repo(tmp_path)
    fake_package(p, "Shipping")
    fake_package(p, "Development")
    fake_run(p)
    r = release.release_check(p)
    assert r["status"] == envelope.OK, r["items"]
    assert r["version"] == "0.1.0" and r["config"] == "Shipping" and r["test_config"] == "Development"
    assert r["build_path"] == "Saved/UEAIO/Packages/Win64-Shipping/Game.exe"
    assert r["checklist"] == "Reports/release/0.1.0.md"
    assert statuses(r)["other cooked maps"] == release.PASS   # L_S was removed with -MapsToCook
    assert "Game.Functional.Play.StartAndMove" in next(i for i in r["items"] if i["check"] == "play-through")["detail"]


def test_release_check_playthrough(tmp_path):
    p = make_repo(tmp_path)
    fake_package(p, "Shipping")
    fake_package(p, "Development")
    assert statuses(release.release_check(p))["play-through"] == release.FAIL          # no run at all
    fake_run(p, rendering=False, stamp="2026-11-20T100000")                             # headless: not proof
    fake_run(p, config="Shipping", stamp="2026-11-20T100100")                           # wrong package
    fake_run(p, commit="0" * 40, stamp="2026-11-20T100200")                             # older commit
    fake_run(p, tests=[{"name": "Game.Functional.Other", "state": "Success"}], stamp="2026-11-20T100300")
    r = release.release_check(p)
    assert statuses(r)["play-through"] == release.FAIL and r["status"] == envelope.FAILED
    fake_run(p, tests=[{"name": "Game.Functional.Play.StartAndMove", "state": "Fail"}], stamp="2026-11-20T110000")
    assert statuses(release.release_check(p))["play-through"] == release.FAIL
    fake_run(p, tests=[{"name": "Game.Functional.Play.StartAndMove", "state": "Success", "warnings": 1}],
             stamp="2026-11-20T120000")
    assert statuses(release.release_check(p))["play-through"] == release.WARN           # newest matching run wins
    fake_run(p, stamp="2026-11-20T130000")
    assert statuses(release.release_check(p))["play-through"] == release.PASS


def test_release_check_without_playthrough_tests(tmp_path):
    p = make_repo(tmp_path, release_cfg={"config": "Shipping", "testConfig": "Development",
                                         "maps": ["/Game/Maps/L_Menu", "/Game/Maps/L_A"]})
    fake_package(p, "Shipping")
    fake_package(p, "Development")
    fake_run(p)
    item = next(i for i in release.release_check(p)["items"] if i["check"] == "play-through")
    assert item["status"] == release.FAIL and "playthroughTests is empty" in item["detail"]


def test_release_check_failures(tmp_path):
    p = make_repo(tmp_path)
    fake_package(p, "Shipping", warnings=3, lines=["LogCook: Warning: bad"])
    r = release.release_check(p)
    s = statuses(r)
    assert r["status"] == envelope.FAILED
    assert s["test package (Win64 Development)"] == release.FAIL       # missing
    assert s["cook warnings (Shipping)"] == release.FAIL
    # a commit after packaging makes the package stale; an uncommitted change fails the working tree
    (p.root / "Source/Game/A.cpp").write_text("int a = 2;\n", encoding="utf-8")
    s = statuses(release.release_check(p))
    assert s["working tree"] == release.FAIL and s["release package (Win64 Shipping)"] == release.FAIL
    git(p.root, "commit", "-qam", "change")
    r = release.release_check(p)
    assert statuses(r)["working tree"] == release.PASS
    assert "package again" in next(i for i in r["items"] if i["check"].startswith("release package"))["detail"]


def test_release_check_config_and_maps(tmp_path):
    p = make_repo(tmp_path, release_cfg={"config": "Shipping", "testConfig": "Shipping",
                                         "maps": ["/Game/Maps/L_A", "/Game/Maps/L_Missing"]})
    s = statuses(release.release_check(p))
    assert s["test config"] == release.FAIL                     # Shipping has no automation
    assert s["start map"] == release.FAIL                       # GameDefaultMap is L_Menu
    assert s["release maps cooked"] == release.FAIL             # L_Missing
    assert s["other cooked maps"] == release.WARN               # L_T and L_Menu not listed


def test_release_check_without_release_section(tmp_path):
    p = make_repo(tmp_path, release_cfg={})
    r = release.release_check(p)
    assert r["status"] == envelope.FAILED and statuses(r)["release maps"] == release.FAIL


def test_release_check_without_version(tmp_path):
    p = make_repo(tmp_path)
    (p.root / "Config/DefaultGame.ini").write_text(GAME_INI.replace("ProjectVersion=0.1.0\n", ""), encoding="utf-8")
    git(p.root, "commit", "-qam", "no version")
    assert statuses(release.release_check(p))["version"] == release.FAIL


# ---------------------------------------------------------------- approve_release

def ready(tmp_path, **kw):
    p = make_repo(tmp_path, **kw)
    fake_package(p, "Shipping")
    fake_package(p, "Development")
    fake_run(p)
    (p.root / "Reports/release").mkdir(parents=True)
    (p.root / "Reports/release/0.1.0.md").write_text("# Release 0.1.0\n", encoding="utf-8")
    return p


def test_approve_release_copies_and_records(tmp_path):
    p = ready(tmp_path)
    r = release.approve_release(p, "0.1.0", approval="yes, release it", request="Reports/requests/2026-11-20-release.md")
    assert r["status"] == envelope.OK, r
    dest = p.root / "Saved/UEAIO/Releases/0.1.0-Win64-Shipping"
    assert (dest / "Game.exe").is_file() and r["build_path"] == "Saved/UEAIO/Releases/0.1.0-Win64-Shipping/Game.exe"
    rec = json.loads((dest / "release.json").read_text(encoding="utf-8"))
    assert rec["approval"] == "yes, release it" and rec["config"] == "Shipping" and rec["test_config"] == "Development"
    assert rec["checklist"] == "Reports/release/0.1.0.md"
    for f in ("Reports/requests/2026-11-20-release.md", "Reports/release/0.1.0.md"):
        assert '"yes, release it"' in (p.root / f).read_text(encoding="utf-8")
    again = release.approve_release(p, "0.1.0", approval="yes")
    assert again["status"] == envelope.FAILED and again["errors"][0]["code"] == "RELEASE_EXISTS"


def test_approve_release_refusals(tmp_path):
    p = ready(tmp_path)
    assert release.approve_release(p, "0.1.0")["errors"][0]["code"] == "NO_APPROVAL"
    assert release.approve_release(p, "0.2.0", approval="yes")["errors"][0]["code"] == "VERSION_MISMATCH"
    assert "request must be" in release.approve_release(p, "0.1.0", approval="yes", request="Tasks/x.md")["summary"]
    (p.root / "Source/Game/A.cpp").write_text("int a = 3;\n", encoding="utf-8")
    r = release.approve_release(p, "0.1.0", approval="yes")
    assert r["status"] == envelope.FAILED and "release_check fails" in r["summary"]
    assert not (p.root / "Saved/UEAIO/Releases").exists()


def test_approve_release_without_checkpoint(tmp_path):
    p = ready(tmp_path, checkpoints=("commit",))
    r = release.approve_release(p, "0.1.0")
    assert r["status"] == envelope.OK and r["approval_recorded_in"] == ["Reports/release/0.1.0.md"]
    assert "Approved by" not in (p.root / "Reports/release/0.1.0.md").read_text(encoding="utf-8")
