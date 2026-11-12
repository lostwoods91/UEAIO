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
    assert [Path(p).name for p in r["unchanged"]] == ["task.md"]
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
