"""Task worktrees: create (with the main checkout's uncommitted changes), overlap refusal, integrate, conflict,
remove; tools run in a worktree through profile_for."""

import json
import shutil
import subprocess

import pytest

from ueaio_tools.profile import ProfileError, load
from ueaio_tools.tools import worktree as wt

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git not installed")


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *args],
                          cwd=root, check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path):
    root = tmp_path / "Game"
    root.mkdir()
    (root / "Game.uproject").write_text("{}", encoding="utf-8")
    (root / ".ueaio").mkdir()
    (root / ".ueaio" / "project.json").write_text(json.dumps({
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"}}),
        encoding="utf-8")
    (root / ".gitignore").write_text(".ueaio/cache/\nBinaries/\n", encoding="utf-8")
    for rel, text in {"Source/Game/Private/UI/Hud.cpp": "int hud = 1;\n",
                      "Source/Game/Private/Fx/Hit.cpp": "int hit = 1;\n",
                      "Source/Game/Game.Build.cs": "line1\nline2\nline3\nline4\nline5\nline6\nline7\n",
                      "Content/Map.umap": "binary\n"}.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return load(root)


def test_overlap_is_by_literal_prefix():
    assert wt.touches_overlap(["Source/Game/**"], ["Source/Game/Private/UI/**"])
    assert not wt.touches_overlap(["Source/Game/Private/UI/**"], ["Source/Game/Private/Fx/**"])
    assert wt.touches_overlap(["Config/*.ini"], ["Config/DefaultGame.ini"])


def test_parallel_tasks_integrate_without_conflict(tmp_path):
    profile = make_repo(tmp_path)
    root = profile.root
    # Uncommitted code from an earlier task travels into the worktree; content and records don't.
    (root / "Source/Game/Private/Shared.h").write_text("#pragma once\n", encoding="utf-8")
    (root / "Tasks").mkdir()
    (root / "Tasks/T-010-hud.md").write_text("task\n", encoding="utf-8")
    (root / "Content/Map.umap").write_text("changed binary\n", encoding="utf-8")

    a = wt.create_worktree(profile, "T-010", ["Source/Game/Private/UI/**"])
    assert a["status"] == "ok", a
    assert [f["file"] for f in a["carried"]] == ["Source/Game/Private/Shared.h"]
    pa = tmp_path / "Game.worktrees" / "T-010"
    assert a["path"] == pa.as_posix() and (pa / "Source/Game/Private/Shared.h").is_file()
    assert not (pa / "Tasks").exists()
    assert (pa / "Content/Map.umap").read_text(encoding="utf-8") == "binary\n"
    assert git(pa, "branch").startswith("* (no branch)")  # detached: no branch was created

    refused = wt.create_worktree(profile, "T-011", ["Source/Game/**"])
    assert refused["status"] == "failed" and refused["summary"].startswith("OVERLAP")
    b = wt.create_worktree(profile, "T-011", ["Source/Game/Private/Fx/**", "Source/Game/Game.Build.cs"])
    assert b["status"] == "ok", b
    pb = tmp_path / "Game.worktrees" / "T-011"

    # profile_for: tools run in the worktree.
    assert wt.profile_for(profile, "T-010").root == pa
    with pytest.raises(ProfileError):
        wt.profile_for(profile, "T-999")

    (pa / "Source/Game/Private/UI/Hud.cpp").write_text("int hud = 2;\n", encoding="utf-8")
    (pa / "Source/Game/Private/UI/HudBar.h").write_text("#pragma once\nstruct Bar {};\n", encoding="utf-8")
    (pa / "Binaries").mkdir()
    (pa / "Binaries/x.dll").write_text("ignored\n", encoding="utf-8")
    (pb / "Source/Game/Private/Fx/Hit.cpp").write_text("int hit = 2;\n", encoding="utf-8")
    (pb / "Source/Game/Game.Build.cs").write_text("line1\nline2\nline3\nline4\nline5\nline6\nline7 Niagara\n",
                                                  encoding="utf-8")

    ra = wt.integrate_worktree(profile, "T-010")
    assert ra["status"] == "ok", ra
    assert {f["file"] for f in ra["files"]} == {"Source/Game/Private/UI/Hud.cpp", "Source/Game/Private/UI/HudBar.h"}
    assert "outside_touches" not in ra
    rb = wt.integrate_worktree(profile, "T-011")
    assert rb["status"] == "ok", rb

    assert (root / "Source/Game/Private/UI/Hud.cpp").read_text(encoding="utf-8") == "int hud = 2;\n"
    assert (root / "Source/Game/Private/UI/HudBar.h").is_file()
    assert (root / "Source/Game/Private/Fx/Hit.cpp").read_text(encoding="utf-8") == "int hit = 2;\n"
    assert "Niagara" in (root / "Source/Game/Game.Build.cs").read_text(encoding="utf-8")
    assert not (root / "Binaries").exists()
    assert (root / "Content/Map.umap").read_text(encoding="utf-8") == "changed binary\n"  # untouched
    assert git(root, "diff", "--cached", "--name-only") == ""  # nothing staged

    for task in ("T-010", "T-011"):
        assert wt.remove_worktree(profile, task)["status"] == "ok"
    assert not pa.exists() and not pb.exists()
    assert wt.read_registry(profile) == {}
    assert "worktrees" not in git(root, "worktree", "list")


def test_conflict_leaves_main_untouched(tmp_path):
    profile = make_repo(tmp_path)
    root = profile.root
    assert wt.create_worktree(profile, "T-020", ["Source/Game/Game.Build.cs"])["status"] == "ok"
    p = tmp_path / "Game.worktrees" / "T-020"
    (p / "Source/Game/Game.Build.cs").write_text("line1\nline2\nline3\nline4\nline5\nline6\nworktree\n",
                                                 encoding="utf-8")
    (p / "Source/Game/Private/Fx/Hit.cpp").write_text("int hit = 9;\n", encoding="utf-8")  # outside touches
    (root / "Source/Game/Game.Build.cs").write_text("line1\nline2\nline3\nline4\nline5\nline6\nmain\n",
                                                    encoding="utf-8")
    r = wt.integrate_worktree(profile, "T-020")
    assert r["status"] == "failed" and r["summary"].startswith("CONFLICT"), r
    assert (root / "Source/Game/Game.Build.cs").read_text(encoding="utf-8").endswith("main\n")
    assert (root / "Source/Game/Private/Fx/Hit.cpp").read_text(encoding="utf-8") == "int hit = 1;\n"

    assert wt.remove_worktree(profile, "T-020")["status"] == "failed"  # not integrated
    assert wt.remove_worktree(profile, "T-020", force=True)["status"] == "ok"


def test_outside_touches_reported(tmp_path):
    profile = make_repo(tmp_path)
    assert wt.create_worktree(profile, "T-030", ["Source/Game/Private/UI/**"])["status"] == "ok"
    p = tmp_path / "Game.worktrees" / "T-030"
    (p / "Source/Game/Private/Fx/Hit.cpp").write_text("int hit = 3;\n", encoding="utf-8")
    r = wt.integrate_worktree(profile, "T-030")
    assert r["status"] == "ok" and r["outside_touches"] == ["Source/Game/Private/Fx/Hit.cpp"]


def test_bad_arguments(tmp_path):
    profile = make_repo(tmp_path)
    assert wt.create_worktree(profile, "hud", ["Source/**"])["status"] == "failed"
    assert wt.create_worktree(profile, "T-040", [])["status"] == "failed"
    assert wt.create_worktree(profile, "T-040", ["**"])["status"] == "failed"
    assert wt.integrate_worktree(profile, "T-041")["status"] == "failed"
