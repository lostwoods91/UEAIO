"""Editor lock, warm-editor client (against a fake server), content tool envelopes, image checks,
register_module / enable_plugin. No engine needed."""

import json
import socket
import threading
import time

import pytest
from PIL import Image

from ueaio_tools import envelope, lock, warm
from ueaio_tools.profile import load
from ueaio_tools.tools import content, project
from ueaio_tools.tools import python as py_tool


def make_project(tmp_path, **extra):
    (tmp_path / "Game.uproject").write_text(json.dumps({
        "FileVersion": 3, "Modules": [{"Name": "Game", "Type": "Runtime", "LoadingPhase": "Default"}], "Plugins": []}),
        encoding="utf-8")
    (tmp_path / ".ueaio").mkdir()
    data = {"schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"},
            "writeScopes": {"gameplay-cpp": ["Source/Game/**"]}, **extra}
    (tmp_path / ".ueaio" / "project.json").write_text(json.dumps(data), encoding="utf-8")
    return load(tmp_path)


# ------------------------------------------------------------------------------------------ lock

def test_lock_acquire_refresh_and_contention(tmp_path):
    p = make_project(tmp_path)
    assert lock.acquire(p, "T-001", "editor-automation") is None
    first = lock.read(p)
    assert first["task_id"] == "T-001" and first["agent"] == "editor-automation"
    assert lock.acquire(p, "T-001") is None                      # same task: refresh, keep agent and since
    assert lock.read(p)["since"] == first["since"] and lock.read(p)["agent"] == "editor-automation"
    holder = lock.acquire(p, "T-002")
    assert holder["task_id"] == "T-001"
    assert "T-001 (editor-automation, 0 min)" == lock.describe(holder)
    assert lock.holder_other_than(p, "T-001") is None and lock.holder_other_than(p, None)["task_id"] == "T-001"
    assert lock.release(p, "T-002") is False and lock.release(p, "T-001") is True
    assert lock.read(p) is None


def test_stale_lock_is_taken_over(tmp_path):
    p = make_project(tmp_path, editor={"idleShutdownMinutes": 1})
    lock.acquire(p, "T-001")
    data = lock.read(p)
    data["last_used"] = time.time() - 120
    lock.path(p).write_text(json.dumps(data), encoding="utf-8")
    assert lock.acquire(p, "T-002") is None and lock.read(p)["task_id"] == "T-002"


def test_python_tool_returns_locked(tmp_path):
    p = make_project(tmp_path)
    lock.acquire(p, "T-001", "editor-automation")
    r = py_tool.run_python_in_editor(p, code="print(1)", task_id="T-002")
    assert r["status"] == envelope.LOCKED and "LOCKED by T-001" in r["summary"]
    assert py_tool.run_python_in_editor(p, code="print(1)")["status"] == envelope.LOCKED


# --------------------------------------------------------------------------- warm client, fake server

class FakeServer:
    """Speaks the warm_server protocol and appends to a fake editor log."""

    def __init__(self, profile, log_path, response):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.log_path, self.response = log_path, response
        self.requests = []
        d = warm.state_dir(profile)
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.json").write_text(json.dumps({"token": "tok"}), encoding="utf-8")
        (d / "state.json").write_text(json.dumps({"port": self.sock.getsockname()[1], "pid": 1}), encoding="utf-8")
        (d / "meta.json").write_text(json.dumps({"log_path": str(log_path), "started": time.time()}), encoding="utf-8")
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                buf = b""
                while not buf.endswith(b"\n"):
                    buf += conn.recv(65536)
                req = json.loads(buf)
                self.requests.append(req)
                if req["op"] == "exec":
                    with open(self.log_path, "a", encoding="utf-8") as f:
                        f.write("[2026.11.12-10.00.00:000][ 10]LogSavePackage: Moving output files for package: /Game/Test/L_A\n")
                        f.write(f"[2026.11.12-10.00.00:000][ 10]LogTemp: Warning: something\n")
                        f.write(f"[2026.11.12-10.00.00:000][ 10]LogPython: UEAIO_EXEC_END {req['id']}\n")
                    resp = self.response
                else:
                    resp = {"ok": True, "pid": 1}
                conn.sendall((json.dumps(resp) + "\n").encode())


def test_warm_exec_parses_log_segment(tmp_path):
    p = make_project(tmp_path)
    log = tmp_path / "editor.log"
    log.write_text("[2026.11.12-09.00.00:000][  0]LogSavePackage: Moving output files for package: /Game/Old\n",
                   encoding="utf-8")
    server = FakeServer(p, log, {"ok": True, "output": "built 7 actors\n", "error": None, "duration_s": 0.4})
    script = tmp_path / "s.py"
    script.write_text("pass", encoding="utf-8")
    r = py_tool.run_warm(p, script, ["Specs/levels/a b.json"])
    assert r["status"] == envelope.OK and r["mode"] == "warm"
    assert r["output"] == ["built 7 actors"]
    assert r["saved_packages"] == ["/Game/Test/L_A"]           # only this call's segment
    assert r["warnings_count"] == 1
    assert server.requests[-1]["args"] == ["Specs/levels/a b.json"] and server.requests[-1]["token"] == "tok"
    assert warm.status(p)["running"] is True


def test_warm_exec_reports_traceback(tmp_path):
    p = make_project(tmp_path)
    log = tmp_path / "editor.log"
    log.write_text("", encoding="utf-8")
    FakeServer(p, log, {"ok": False, "output": "", "error": "Traceback...\nValueError: boom", "duration_s": 0.1})
    script = tmp_path / "s.py"
    script.write_text("pass", encoding="utf-8")
    r = py_tool.run_warm(p, script, [])
    assert r["status"] == envelope.FAILED and "ValueError: boom" in r["errors"][0]["message"]


def test_warm_status_without_editor(tmp_path):
    p = make_project(tmp_path)
    assert warm.status(p) == {"running": False}
    assert warm.ping(p) is None


# ------------------------------------------------------------------------------- content envelopes

def fake_script(result):
    def run(profile, name, payload, *, mode, rendering=False):
        run_dir = profile.reports_dir / name / "x"
        run_dir.mkdir(parents=True, exist_ok=True)
        return {"status": "ok", "summary": "ran", "duration_s": 0.5}, result, run_dir
    return run


def test_validate_assets_envelope(tmp_path, monkeypatch):
    p = make_project(tmp_path, content={"roots": ["/Game"], "readOnlyRoots": ["/Game/Vendor"]})
    seen = {}

    def run(profile, name, payload, *, mode, rendering=False):
        seen.update(payload)
        return fake_script({"checked": 5, "skipped": 0, "assets": [
            {"path": "/Game/Maps/L_A", "class": "World", "result": "INVALID",
             "errors": ["Floor (StaticMeshActor) has no static mesh"], "warnings": []},
            {"path": "/Game/BP_X", "class": "Blueprint", "result": "VALID", "errors": [], "warnings": ["unused var"]},
        ]})(profile, name, payload, mode=mode)

    monkeypatch.setattr(content, "_run_editor_script", run)
    r = content.validate_assets(p)
    assert seen["paths"] == ["/Game"] and seen["exclude"] == ["/Game/Vendor"]
    assert r["status"] == envelope.FAILED and "1 of 5" in r["summary"] and r["warnings_count"] == 1
    assert r["errors"][0]["file"] == "/Game/Maps/L_A" and "no static mesh" in r["errors"][0]["message"]


def test_validate_assets_script_failure(tmp_path, monkeypatch):
    p = make_project(tmp_path)
    monkeypatch.setattr(content, "_run_editor_script",
                        lambda *a, **k: ({"status": "failed", "summary": "Python script raised an error"}, None, tmp_path))
    r = content.validate_assets(p, ["/Game/X"])
    assert r["status"] == envelope.FAILED and r["summary"].startswith("validate_assets failed")


def test_query_assets_envelope(tmp_path, monkeypatch):
    p = make_project(tmp_path)
    monkeypatch.setattr(content, "_run_editor_script", fake_script(
        {"total": 3, "assets": [{"path": "/Game/A.A", "class": "StaticMesh"}]}))
    r = content.query_assets(p, class_name="StaticMesh", limit=1)
    assert r["status"] == envelope.OK and r["total"] == 3 and "first 1 shown" in r["summary"]


# ------------------------------------------------------------------------------------ image checks

def png(path, size=(64, 32), checker=True, shift=0):
    img = Image.new("RGB", size, (20, 20, 20))
    if checker:
        for x in range(size[0]):
            for y in range(size[1]):
                if ((x // 8) + (y // 8)) % 2:
                    img.putpixel((x, y), (200 + shift, 180, 160))
    img.save(path)
    return path


def test_image_checks(tmp_path):
    good = png(tmp_path / "overview.png")
    flat = png(tmp_path / "flat.png", checker=False)
    small = png(tmp_path / "small.png", size=(32, 32))
    base = tmp_path / "baselines"
    base.mkdir()
    png(base / "overview.png", shift=1)                       # tiny difference: passes
    png(base / "flat.png", checker=True)                      # flat vs pattern: fails
    rows, errors = content.check_images([good, flat, small, tmp_path / "missing.png"], (64, 32), base, 2.0)
    codes = sorted((e["file"], e["code"]) for e in errors)
    assert codes == [("flat.png", "BASELINE"), ("flat.png", "BLANK"), ("missing.png", "MISSING"), ("small.png", "SIZE")]
    assert rows[0]["baseline_diff"] < 2.0 and rows[2]["baseline_diff"] == "no baseline"


def test_capture_screenshot_spec_errors(tmp_path):
    p = make_project(tmp_path)
    assert "not found" in content.capture_screenshot(p, "Specs/screenshots/none.json")["summary"]
    (tmp_path / "bad.json").write_text(json.dumps({"map": "/Game/L"}), encoding="utf-8")
    assert "bookmark" in content.capture_screenshot(p, "bad.json")["summary"]


# ------------------------------------------------------------------------- register_module / plugin

def add_adr(p, status):
    adr_dir = p.root / "Docs" / "ADR"
    adr_dir.mkdir(parents=True, exist_ok=True)
    (adr_dir / "ADR-0012-core-module.md").write_text(f"# ADR-0012\n\n- Status: {status}\n", encoding="utf-8")


TARGET = 'public class GameTarget : TargetRules { public GameTarget(TargetInfo T) : base(T) { ExtraModuleNames.Add("Game"); } }'


def test_register_module_needs_accepted_adr(tmp_path):
    p = make_project(tmp_path)
    assert "doesn't exist" in project.register_module(p, "GameCore", "Runtime", "ADR-0012")["summary"]
    add_adr(p, "proposed")
    r = project.register_module(p, "GameCore", "Runtime", "ADR-0012")
    assert r["status"] == envelope.FAILED and "proposed" in r["summary"]
    assert "GameCore" not in (tmp_path / "Game.uproject").read_text(encoding="utf-8")


def test_register_module_edits_uproject_targets_and_scope(tmp_path):
    p = make_project(tmp_path)
    add_adr(p, "accepted")
    (tmp_path / "Source").mkdir()
    (tmp_path / "Source" / "Game.Target.cs").write_text(TARGET, encoding="utf-8")
    (tmp_path / "Source" / "GameEditor.Target.cs").write_text(TARGET.replace("GameTarget", "GameEditorTarget"), encoding="utf-8")
    r = project.register_module(p, "GameCore", "Runtime", "ADR-0012")
    assert r["status"] == envelope.OK and len(r["changes"]) == 4
    up = json.loads((tmp_path / "Game.uproject").read_text(encoding="utf-8"))
    assert {"Name": "GameCore", "Type": "Runtime", "LoadingPhase": "Default"} in up["Modules"]
    assert '"GameCore"' in (tmp_path / "Source/Game.Target.cs").read_text(encoding="utf-8")
    assert '"GameCore"' in (tmp_path / "Source/GameEditor.Target.cs").read_text(encoding="utf-8")
    prof = json.loads((tmp_path / ".ueaio/project.json").read_text(encoding="utf-8"))
    assert "Source/GameCore/**" in prof["writeScopes"]["gameplay-cpp"]
    again = project.register_module(p, "GameCore", "Runtime", "ADR-0012")
    assert again["changes"] == [] and "already" in again["summary"]


def test_enable_plugin(tmp_path):
    p = make_project(tmp_path)
    assert project.enable_plugin(p, "Niagara", "ADR-0012")["status"] == envelope.FAILED
    add_adr(p, "accepted")
    assert project.enable_plugin(p, "Niagara", "ADR-0012")["status"] == envelope.OK
    up = json.loads((tmp_path / "Game.uproject").read_text(encoding="utf-8"))
    assert {"Name": "Niagara", "Enabled": True} in up["Plugins"]
    assert "already" in project.enable_plugin(p, "Niagara", "ADR-0012")["summary"]
