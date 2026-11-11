from pathlib import Path

from ueaio_tools.parsers import automation, editor_log, ubt

FIX = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_ubt_success():
    p = ubt.parse(read("ubt_success.log"))
    assert p.result == "Succeeded"
    assert p.errors == []


def test_ubt_compile_errors_deduplicated_and_warnings_counted():
    p = ubt.parse(read("ubt_compile_error.log"))
    assert p.result == "Failed"
    assert [(e["line"], e["code"]) for e in p.errors] == [(5, "C2065"), (12, "C1083"), (None, "C1083")]
    assert p.errors[2]["file"] == "c1xx"
    assert p.errors[0]["file"].endswith("PilotGame.cpp")
    assert p.errors[0]["message"] == "'Foo': undeclared identifier"
    assert p.warnings == 1


def test_ubt_link_errors():
    p = ubt.parse(read("ubt_link_error.log"))
    assert [e["code"] for e in p.errors] == ["LNK2019", "LNK1120"]
    assert p.errors[0]["file"] == "Module.PilotGame.cpp.obj"
    assert p.errors[0]["line"] is None


def test_ubt_uht_error():
    p = ubt.parse(read("ubt_uht_error.log"))
    assert len(p.errors) == 1
    e = p.errors[0]
    assert (e["code"], e["line"]) == ("UHT", 14)
    assert e["file"].endswith("HealthComponent.h")


def test_ubt_live_coding():
    p = ubt.parse(read("ubt_live_coding.log"))
    assert p.errors[0]["code"] == "LIVE_CODING"


def test_editor_log_python_error():
    p = editor_log.parse(read("editor_python_error.log"))
    assert p.python_output == ["hello from python"]
    assert len(p.python_errors) == 3
    assert p.errors[0]["code"] == "LogPython"
    assert "NameError" in p.errors[0]["message"]
    assert '\n  File "D:/x.py", line 3' in p.errors[0]["message"]  # traceback indentation kept
    assert any("Ensure condition failed" in e["message"] for e in p.errors)
    assert p.warnings == 2
    assert p.saved_packages == ["/Game/Spikes/Foo", "/Game/ThirdParty/Pack/Bar"]


def test_editor_log_wrapper_marker_resets_output():
    text = "LogPython: engine chatter\nLogPython: UEAIO_SCRIPT_START\nLogPython: mine\n"
    assert editor_log.parse(text).python_output == ["mine"]


def test_automation_report(tmp_path):
    (tmp_path / "index.json").write_bytes((FIX / "automation_index.json").read_bytes())
    r = automation.load(tmp_path)
    assert r is not None
    assert (r.total, r.succeeded, r.failed) == (2, 1, 1)
    broken = r.tests[1]
    assert broken.name == "PilotGame.Smoke.Broken"
    assert "to be 3" in broken.errors[0]
    assert "SmokeTest.cpp:10" in broken.errors[0]
    assert broken.warnings == 1


def test_automation_missing_report(tmp_path):
    assert automation.load(tmp_path) is None
