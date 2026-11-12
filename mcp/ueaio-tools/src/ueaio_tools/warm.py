"""The warm editor (docs/05): one headless editor kept running so content calls take seconds, not minutes.

ueaio-tools starts `UnrealEditor-Cmd <uproject> -unattended -nullrhi …` with UE_PYTHONPATH pointing at
editor_scripts/warm_boot, whose init_unreal.py starts editor_scripts/warm_server.py inside the editor.
The server listens on 127.0.0.1 and runs one script per request on the game thread.

State lives in .ueaio/cache/editor/: config.json (token, written here), state.json (port and pid,
written by the server once it listens) and meta.json (log path, start time). A restarted MCP server
reconnects through these files. The editor quits itself after editor.idleShutdownMinutes.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import engine, runner
from .profile import Profile
from .tools.editor import COMMON_ARGS

SCRIPTS_DIR = Path(__file__).resolve().parent / "editor_scripts"
BOOT_DIR = SCRIPTS_DIR / "warm_boot"
START_TIMEOUT_S = 15 * 60          # first start may compile shaders
PING_TIMEOUT_S = 3.0
END_MARKER = "UEAIO_EXEC_END"
_exec_mutex = threading.Lock()


class WarmError(Exception):
    """The warm editor couldn't start, died, or timed out. The message is shown to the agent."""


def state_dir(profile: Profile) -> Path:
    return profile.root / ".ueaio" / "cache" / "editor"


def _read_json(p: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _info(profile: Profile) -> dict[str, Any] | None:
    d = state_dir(profile)
    config, state, meta = _read_json(d / "config.json"), _read_json(d / "state.json"), _read_json(d / "meta.json")
    if not (config and state and meta):
        return None
    return {**meta, "token": config["token"], "port": state["port"], "pid": state["pid"]}


def _request(info: dict[str, Any], req: dict[str, Any], timeout_s: float) -> dict[str, Any]:
    payload = (json.dumps({"token": info["token"], **req}) + "\n").encode("utf-8")
    with socket.create_connection(("127.0.0.1", int(info["port"])), timeout=timeout_s) as s:
        s.settimeout(timeout_s)
        s.sendall(payload)
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(1 << 16)
            if not chunk:
                break
            buf += chunk
    if not buf:
        raise ConnectionError("empty response")
    return json.loads(buf.decode("utf-8"))


def ping(profile: Profile) -> dict[str, Any] | None:
    """Connection info if a warm editor answers, else None."""
    info = _info(profile)
    if info is None:
        return None
    try:
        resp = _request(info, {"op": "ping"}, PING_TIMEOUT_S)
    except (OSError, ValueError):
        return None
    return info if resp.get("ok") else None


def status(profile: Profile) -> dict[str, Any]:
    info = ping(profile)
    if info is None:
        return {"running": False}
    return {"running": True, "pid": info["pid"], "port": info["port"], "log_path": info.get("log_path"),
            "uptime_s": round(time.time() - float(info.get("started", time.time())))}


def _clear_state(profile: Profile) -> None:
    for name in ("state.json", "meta.json", "config.json"):
        (state_dir(profile) / name).unlink(missing_ok=True)


def _kill(pid: int | None) -> None:
    if pid:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)


def start(profile: Profile) -> dict[str, Any]:
    d = state_dir(profile)
    d.mkdir(parents=True, exist_ok=True)
    _clear_state(profile)
    token = secrets.token_hex(16)
    (d / "config.json").write_text(json.dumps({
        "token": token,
        "state_path": str(d / "state.json"),
        "idle_shutdown_s": int(profile.data["editor"]["idleShutdownMinutes"]) * 60,
    }), encoding="utf-8")
    run_dir = runner.new_run_dir(profile.reports_dir, "editor")
    log_path = run_dir / "editor.log"
    cmd = [str(engine.editor_cmd(profile)), str(profile.uproject), *COMMON_ARGS, "-nullrhi", f"-abslog={log_path}"]
    env = dict(os.environ, UE_PYTHONPATH=str(BOOT_DIR), UEAIO_WARM_CONFIG=str(d / "config.json"))
    with (run_dir / "stdout.log").open("w", encoding="utf-8") as out:
        proc = subprocess.Popen(cmd, cwd=profile.root, env=env, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    (d / "meta.json").write_text(json.dumps({"log_path": str(log_path), "started": time.time(),
                                             "launcher_pid": proc.pid}), encoding="utf-8")
    t0 = time.monotonic()
    while time.monotonic() - t0 < START_TIMEOUT_S:
        if proc.poll() is not None:
            _clear_state(profile)
            raise WarmError(f"The warm editor exited during start-up (code {proc.returncode}); "
                            f"see {profile.rel(log_path)}. A missing or stale editor build is the usual cause: "
                            "run build() for the editor target.")
        info = ping(profile)
        if info:
            return info
        time.sleep(0.5)
    _kill(proc.pid)
    _clear_state(profile)
    raise WarmError(f"The warm editor didn't start within {START_TIMEOUT_S // 60} min; see {profile.rel(log_path)}.")


def ensure(profile: Profile) -> dict[str, Any]:
    info = ping(profile)
    if info:
        return info
    stale = _info(profile) or _read_json(state_dir(profile) / "state.json")
    if stale:
        _kill(stale.get("pid"))
    return start(profile)


def stop(profile: Profile, timeout_s: float = 60) -> bool:
    """Ask the warm editor to quit; kill it if it doesn't. Returns True if one was running."""
    info = _info(profile)
    if info is None:
        _clear_state(profile)
        return False
    try:
        _request(info, {"op": "quit"}, PING_TIMEOUT_S)
    except (OSError, ValueError):
        pass
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        if not _pid_alive(info["pid"]):
            break
        time.sleep(0.5)
    else:
        _kill(info["pid"])
    _clear_state(profile)
    return True


def _pid_alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False)
    return str(pid) in out.stdout


def _log_size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def _read_from(p: Path, offset: int) -> str:
    try:
        with p.open("rb") as f:
            f.seek(offset)
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def exec_script(profile: Profile, script: Path, args: list[str], timeout_s: float) -> tuple[dict[str, Any], str, str]:
    """Run a script in the warm editor. Returns (response, editor-log lines written during the call, log path)."""
    with _exec_mutex:
        info = ensure(profile)
        log_path = Path(info["log_path"])
        offset = _log_size(log_path)
        req_id = uuid.uuid4().hex[:12]
        try:
            resp = _request(info, {"op": "exec", "id": req_id, "script": script.as_posix(), "args": args}, timeout_s)
        except socket.timeout as exc:
            _kill(info["pid"])
            _clear_state(profile)
            raise WarmError(f"The script didn't finish within {int(timeout_s // 60)} min; the warm editor was "
                            "killed and will restart on the next call.") from exc
        except (OSError, ValueError) as exc:
            _clear_state(profile)
            raise WarmError(f"Lost the warm editor during the call ({exc}); it may have crashed. "
                            f"See {profile.rel(log_path)}.") from exc
        # The log is written asynchronously: wait for this request's end marker.
        marker = f"{END_MARKER} {req_id}"
        t0 = time.monotonic()
        segment = _read_from(log_path, offset)
        while marker not in segment and time.monotonic() - t0 < 10:
            time.sleep(0.1)
            segment = _read_from(log_path, offset)
        return resp, segment, str(log_path)
