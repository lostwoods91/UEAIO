"""git_diff: unified diff of tracked and new files, reports folder excluded, index untouched."""

import json
import shutil
import subprocess

import pytest

from ueaio_tools.profile import load
from ueaio_tools.tools.diff import git_diff

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git not installed")


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root,
                          check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path):
    (tmp_path / "Game.uproject").write_text("{}", encoding="utf-8")
    (tmp_path / ".ueaio").mkdir()
    (tmp_path / ".ueaio" / "project.json").write_text(json.dumps({
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"}}),
        encoding="utf-8")
    src = tmp_path / "Source" / "Game"
    src.mkdir(parents=True)
    (src / "A.cpp").write_text("int a = 1;\n", encoding="utf-8")
    (src / "Old.cpp").write_text("int old;\n", encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "base")
    return load(tmp_path)


def test_diff_covers_modified_new_and_deleted_files(tmp_path):
    profile = make_repo(tmp_path)
    root = profile.root
    (root / "Source/Game/A.cpp").write_text("int a = 2;\n", encoding="utf-8")
    (root / "Source/Game/Old.cpp").unlink()
    (root / "Source/Game/B.h").write_text("#pragma once\nint b();\n", encoding="utf-8")
    (root / "Reports/tasks").mkdir(parents=True)
    (root / "Reports/tasks/T-001.md").write_text("report\n", encoding="utf-8")

    r = git_diff(profile, "my request!")
    assert r["status"] == "ok", r
    assert r["diff_path"].startswith("Reports/reviews/") and r["diff_path"].endswith("-my-request.diff")
    files = {f["file"]: f for f in r["files"]}
    assert set(files) == {"Source/Game/A.cpp", "Source/Game/Old.cpp", "Source/Game/B.h"}
    assert files["Source/Game/A.cpp"]["status"] == "modified"
    assert files["Source/Game/Old.cpp"]["status"] == "deleted"
    assert files["Source/Game/B.h"] == {"file": "Source/Game/B.h", "status": "added", "added": 2, "removed": 0}

    text = (root / r["diff_path"]).read_text(encoding="utf-8")
    assert "-int a = 1;" in text and "+int a = 2;" in text
    assert "+int b();" in text and "-int old;" in text
    assert "T-001" not in text
    assert git(root, "diff", "--cached", "--name-only") == ""  # index untouched

    r = git_diff(profile, "with-reports", include_reports=True)
    assert "Reports/tasks/T-001.md" in {f["file"] for f in r["files"]}


def test_diff_paths_bad_base_and_clean_tree(tmp_path):
    profile = make_repo(tmp_path)
    (profile.root / "Source/Game/A.cpp").write_text("int a = 3;\n", encoding="utf-8")
    (profile.root / "Notes.txt").write_text("x\n", encoding="utf-8")
    r = git_diff(profile, "only-source", paths=["Source"])
    assert [f["file"] for f in r["files"]] == ["Source/Game/A.cpp"]

    assert git_diff(profile, "x", base="nope")["status"] == "failed"
    assert git_diff(profile, "///")["status"] == "failed"

    git(profile.root, "add", "-A")
    git(profile.root, "commit", "-q", "-m", "more")
    r = git_diff(profile, "clean")
    assert r["status"] == "ok" and r["files"] == [] and "No changes" in r["summary"]
