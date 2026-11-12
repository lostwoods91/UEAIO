"""run_python_in_editor argument handling, editor-mode wrapper and read-only roots; no engine needed."""

import json

from ueaio_tools import cli, envelope
from ueaio_tools.profile import load
from ueaio_tools.tools import python as py_tool


def make_project(tmp_path, read_only=None):
    (tmp_path / "Game.uproject").write_text("{}", encoding="utf-8")
    (tmp_path / ".ueaio").mkdir()
    (tmp_path / ".ueaio" / "project.json").write_text(json.dumps({
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"},
        "content": {"readOnlyRoots": read_only or []},
    }), encoding="utf-8")
    return load(tmp_path)


def test_rejects_bad_arguments(tmp_path):
    p = make_project(tmp_path)
    assert "exactly one" in py_tool.run_python_in_editor(p)["summary"]
    assert "exactly one" in py_tool.run_python_in_editor(p, script_path="a.py", code="x")["summary"]
    assert "mode must be" in py_tool.run_python_in_editor(p, code="x", mode="bogus")["summary"]
    assert "no GPU" in py_tool.run_python_in_editor(p, code="x", mode="warm", rendering=True)["summary"]
    assert "spaces or quotes" in py_tool.run_python_in_editor(p, code="x", mode="commandlet", args=["a b"])["summary"]
    assert "outside" in py_tool.run_python_in_editor(p, script_path="../x.py")["summary"]


def test_editor_wrapper_runs_script_with_args_and_quits(tmp_path):
    script = tmp_path / "s.py"
    args = py_tool._editor_args(tmp_path, script, ["a1", "a2"])
    assert args == [f"-ExecutePythonScript={(tmp_path / 'editor_wrapper.py').as_posix()}"]
    wrapper = (tmp_path / "editor_wrapper.py").read_text(encoding="utf-8")
    assert json.dumps([script.as_posix(), "a1", "a2"]) in wrapper
    assert "UEAIO_SCRIPT_START" in wrapper
    assert "quit_editor()" in wrapper.split("finally:")[1]
    compile(wrapper, "editor_wrapper.py", "exec")


def test_read_only_roots(tmp_path):
    p = make_project(tmp_path, ["/Game/ThirdParty", "/Game/Characters/Mannequins/"])
    saved = ["/Game/Spikes/A", "/Game/ThirdParty/Pack/B", "/Game/ThirdPartyX/C", "/Game/Characters/Mannequins/D"]
    assert py_tool._read_only_violations(p, saved) == ["/Game/ThirdParty/Pack/B", "/Game/Characters/Mannequins/D"]


def test_cli_invalid_profile(tmp_path, capsys):
    assert cli.main(["profile_info", "--project", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == envelope.INVALID_PROFILE


def test_cli_profile_info(tmp_path, capsys):
    make_project(tmp_path)
    assert cli.main(["profile_info", "{}", "--project", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["profile"]["name"] == "Game"


def test_normalize_args():
    assert py_tool.normalize_args(None) == []
    assert py_tool.normalize_args(["a", 1]) == ["a", "1"]
    assert py_tool.normalize_args("['Reports/a.png', 'b c']") == ["Reports/a.png", "b c"]
    assert py_tool.normalize_args('["x"]') == ["x"]
    assert py_tool.normalize_args("Specs/levels/a.json") == ["Specs/levels/a.json"]
