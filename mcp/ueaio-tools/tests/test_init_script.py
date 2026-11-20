"""Tests for skills/init/scripts/ueaio_init.py (stdlib script, loaded by path)."""

import importlib.util
import json
from pathlib import Path

from ueaio_tools.profile import load

SCRIPT = Path(__file__).resolve().parents[3] / "skills" / "init" / "scripts" / "ueaio_init.py"
spec = importlib.util.spec_from_file_location("ueaio_init", SCRIPT)
ueaio_init = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ueaio_init)

EDITOR_TARGET = """using UnrealBuildTool;

public class GameEditorTarget : TargetRules
{
	public GameEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		ExtraModuleNames.Add("Game");
	}
}
"""


def fake_project(tmp_path: Path) -> Path:
    (tmp_path / "Game.uproject").write_text(json.dumps({
        "FileVersion": 3, "EngineAssociation": "5.8",
        "Modules": [{"Name": "Game", "Type": "Runtime", "LoadingPhase": "Default"}],
        "Plugins": [{"Name": "PythonScriptPlugin", "Enabled": True}],
    }), encoding="utf-8")
    (tmp_path / "Source").mkdir()
    (tmp_path / "Source" / "GameEditor.Target.cs").write_text(EDITOR_TARGET, encoding="utf-8")
    return tmp_path


def run(capsys, *argv):
    assert ueaio_init.main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)


def test_detect(tmp_path, capsys):
    root = fake_project(tmp_path)
    r = run(capsys, "detect", str(root))
    assert r["name"] == "Game"
    assert r["engineAssociation"] == "5.8"
    assert r["runtimeModules"] == ["Game"]
    assert r["editorModules"] == []
    assert r["missingPlugins"] == ["EditorScriptingUtilities"]
    assert r["suggestedEditorModule"] == "GameEditor"
    assert r["hasProfile"] is False


def test_full_onboarding_produces_valid_profile(tmp_path, capsys):
    root = fake_project(tmp_path)
    r = run(capsys, "enable-plugins", str(root))
    assert r["enabled"] == ["EditorScriptingUtilities"]

    r = run(capsys, "add-editor-module", str(root), "--name", "GameEditor")
    assert r["uprojectUpdated"] is True
    build_cs = root / "Source/GameEditor/GameEditor.Build.cs"
    assert '"Game"' in build_cs.read_text(encoding="utf-8")
    assert "public class GameEditor : ModuleRules" in build_cs.read_text(encoding="utf-8")
    assert (root / "Source/GameEditor/Private/GameEditor.cpp").is_file()
    lib_h = (root / "Source/GameEditor/Public/GameEditorLibrary.h").read_text(encoding="utf-8")
    assert "class GAMEEDITOR_API UGameEditorLibrary" in lib_h
    assert "SetMontageSections" in lib_h and "{{" not in lib_h
    assert "{{" not in (root / "Source/GameEditor/Private/GameEditorLibrary.cpp").read_text(encoding="utf-8")
    target = (root / "Source/GameEditor.Target.cs").read_text(encoding="utf-8")
    assert 'ExtraModuleNames.Add("GameEditor");' in target
    up = json.loads((root / "Game.uproject").read_text(encoding="utf-8"))
    assert {"Name": "GameEditor", "Type": "Editor", "LoadingPhase": "Default"} in up["Modules"]

    r = run(capsys, "scaffold", str(root), "--engine-root", "C:/UE", "--engine-version", "5.8",
            "--editor-module", "GameEditor")
    assert any(p.endswith(".ueaio/project.json") for p in r["created"])
    for d in ("Tasks", "Reports/tasks", "Docs/ADR", "Specs", "Catalog", "Scripts/Python"):
        assert (root / d).is_dir()
    assert "Game" in (root / "Docs/ADR/ADR-0001-adopt-ueaio.md").read_text(encoding="utf-8")

    profile = load(root)
    assert profile.data["modules"] == {"runtime": ["Game"], "editor": "GameEditor"}
    assert profile.data["writeScopes"]["gameplay-cpp"] == ["Source/Game/**", "Source/GameEditor/**"]
    assert profile.data["writeScopes"]["ui-ux"] == ["Source/Game/Public/UI/**", "Source/Game/Private/UI/**",
                                                    "Source/Game/Private/Tests/UI/**"]
    assert profile.data["writeScopes"]["vfx-lighting"] == ["Specs/vfx/**"]
    assert profile.data["tests"]["smokeFilter"] == "Game.Smoke."


def test_add_statetree_extra(tmp_path, capsys):
    root = fake_project(tmp_path)
    run(capsys, "add-editor-module", str(root), "--name", "GameEditor")
    r = run(capsys, "add-editor-extra", str(root), "--name", "GameEditor", "--extra", "statetree")
    assert r["pluginsEnabled"] == ["StateTree"]
    assert "StateTreeEditorModule" in r["modulesAdded"]
    h = (root / "Source/GameEditor/Public/GameEditorStateTreeLibrary.h").read_text(encoding="utf-8")
    assert "class GAMEEDITOR_API UGameEditorStateTreeLibrary" in h
    cpp = (root / "Source/GameEditor/Private/GameEditorStateTreeLibrary.cpp").read_text(encoding="utf-8")
    assert "UGameEditorStateTreeLibrary::BuildStateTreeFromJson" in cpp and "{{" not in cpp
    build_cs = (root / "Source/GameEditor/GameEditor.Build.cs").read_text(encoding="utf-8")
    assert 'PrivateDependencyModuleNames.Add("PropertyBindingUtils");' in build_cs

    r = run(capsys, "add-editor-extra", str(root), "--name", "GameEditor", "--extra", "statetree")
    assert "modulesAdded" not in r and r["pluginsEnabled"] == []


def test_rerun_never_overwrites(tmp_path, capsys):
    root = fake_project(tmp_path)
    run(capsys, "scaffold", str(root), "--engine-root", "C:/UE")
    (root / ".ueaio/project.json").write_text('{"edited": true}', encoding="utf-8")
    r = run(capsys, "scaffold", str(root), "--engine-root", "C:/Other")
    assert "created" not in r
    assert (root / ".ueaio/project.json").read_text(encoding="utf-8") == '{"edited": true}'

    run(capsys, "add-editor-module", str(root), "--name", "GameEditor")
    r = run(capsys, "add-editor-module", str(root), "--name", "GameEditor")
    assert "uprojectUpdated" not in r
    target = (root / "Source/GameEditor.Target.cs").read_text(encoding="utf-8")
    assert target.count('"GameEditor"') == 1


def test_refresh_templates_replaces_only_templates(tmp_path, capsys):
    root = fake_project(tmp_path)
    run(capsys, "scaffold", str(root), "--engine-root", "C:/UE")
    profile_before = (root / ".ueaio/project.json").read_text(encoding="utf-8")
    (root / ".ueaio/templates/adr.md").write_text("old adr", encoding="utf-8")
    (root / ".ueaio/templates/report.md").unlink()

    r = run(capsys, "refresh-templates", str(root))
    assert [Path(p).name for p in r["updated"]] == ["adr.md"]
    assert [Path(p).name for p in r["created"]] == ["report.md"]
    assert [Path(p).name for p in r["unchanged"]] == ["task.md", "release-checklist.md", ".gitignore"]
    assert "## Rules" in (root / ".ueaio/templates/adr.md").read_text(encoding="utf-8")
    assert "adrs: []" in (root / ".ueaio/templates/task.md").read_text(encoding="utf-8")
    assert (root / ".ueaio/project.json").read_text(encoding="utf-8") == profile_before

    assert "updated" not in run(capsys, "refresh-templates", str(root))


def test_add_validators_extra_uses_profile_test_prefix(tmp_path, capsys):
    root = fake_project(tmp_path)
    run(capsys, "scaffold", str(root), "--engine-root", "C:/UE", "--test-prefix", "MyGame.")
    run(capsys, "add-editor-module", str(root), "--name", "GameEditor")
    r = run(capsys, "add-editor-extra", str(root), "--name", "GameEditor", "--extra", "validators")
    assert r["pluginsEnabled"] == ["DataValidation"]
    h = (root / "Source/GameEditor/Public/GameEditorValidators.h").read_text(encoding="utf-8")
    assert "class GAMEEDITOR_API UGameEditorMapValidator : public UEditorValidatorBase" in h
    test = (root / "Source/GameEditor/Private/Tests/GameEditorValidatorsTest.cpp").read_text(encoding="utf-8")
    assert '"MyGame.Editor.Validators.Map"' in test and "{{" not in test


def test_gitignore_block_is_added_once_and_replaced(tmp_path, capsys):
    root = fake_project(tmp_path)
    (root / ".gitignore").write_text("Binaries/\nSaved/", encoding="utf-8")
    r = run(capsys, "scaffold", str(root), "--engine-root", "C:/UE")
    assert any(p.endswith(".gitignore") for p in r["updated"])
    text = (root / ".gitignore").read_text(encoding="utf-8")
    assert text.startswith("Binaries/\nSaved/\n\n# >>> UEAIO")
    assert "Reports/*/20??-??-??T*/" in text

    # A stale block is replaced in place; lines around it are kept.
    stale = text.replace("Reports/*/20??-??-??T*/\n", "") + "MyStuff/\n"
    (root / ".gitignore").write_text(stale, encoding="utf-8")
    run(capsys, "refresh-templates", str(root))
    text = (root / ".gitignore").read_text(encoding="utf-8")
    assert text.count("# >>> UEAIO") == 1 and text.count("Reports/*/20??-??-??T*/") == 1
    assert text.startswith("Binaries/\nSaved/\n") and text.endswith("# <<< UEAIO\nMyStuff/\n")
    assert ".gitignore" in " ".join(run(capsys, "refresh-templates", str(root))["unchanged"])


def test_gitignore_block_ignores_run_folders_not_records(tmp_path):
    import shutil
    import subprocess

    import pytest
    if not shutil.which("git"):
        pytest.skip("git not installed")
    root = tmp_path / "p"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text(ueaio_init.gitignore_block(), encoding="utf-8")
    paths = {
        "Reports/qa/2026-11-14T163011/index.json": True,
        "Reports/python/2026-11-12T092057-2/result.json": True,
        "Reports/screenshots/2026-11-12T005431/shot.png": True,
        "Reports/build/2026-11-14T162732/build.log": True,
        "Reports/tasks/T-026.md": False,
        "Reports/requests/2026-11-14-death-respawn.md": False,
        "Reports/reviews/2026-11-14-death-respawn-plan-r1.md": False,
        "Reports/screenshots/run1/shot.png": False,
    }
    for rel in paths:
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x", encoding="utf-8")
    out = subprocess.run(["git", "-C", str(root), "check-ignore", *paths], capture_output=True, text=True).stdout
    assert set(out.split()) == {p for p, want in paths.items() if want}
