"""UEAIO warm-editor server. Runs inside a headless Unreal Editor started by ueaio-tools.

Started through -ExecutePythonScript with sys.argv = [this file, <config.json>]. It listens on a
127.0.0.1 TCP port and serves one request at a time from the editor's Slate post-tick callback, so
scripts run on the game thread like any editor Python. Protocol: one JSON line per request, one JSON
line per response; every request carries the token from the config.

  {"token", "op": "ping"}                               -> {"ok": true, "pid"}
  {"token", "op": "exec", "id", "script", "args": [...]} -> {"ok", "output", "error", "duration_s"}
                                                           (then logs "UEAIO_EXEC_END <id>")
  {"token", "op": "quit"}                               -> {"ok": true}, then the editor quits

Standard library + unreal only. The editor quits by itself after idle_shutdown_s without requests.
"""

import contextlib
import io
import json
import os
import runpy
import socket
import sys
import time
import traceback

import unreal

CONFIG_PATH = sys.argv[1]
with open(CONFIG_PATH, encoding="utf-8") as _f:
    CONFIG = json.load(_f)
TOKEN = CONFIG["token"]
IDLE_S = float(CONFIG.get("idle_shutdown_s", 1800))
STATE_PATH = CONFIG["state_path"]

_server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
_server.bind(("127.0.0.1", 0))
_server.listen(4)
_server.setblocking(False)
_last_request = time.monotonic()
_quitting = False


def _write_state(**extra):
    state = {"pid": os.getpid(), "port": _server.getsockname()[1], "ready": True, "started": time.time()}
    state.update(extra)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_PATH)


def _read_request(conn):
    conn.settimeout(30)
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = conn.recv(1 << 16)
        if not chunk:
            break
        buf += chunk
    return json.loads(buf.decode("utf-8"))


def _exec(req):
    script = req["script"]
    out = io.StringIO()
    error = None
    start = time.monotonic()
    old_argv = sys.argv
    sys.argv = [script, *req.get("args", [])]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            runpy.run_path(script, run_name="__main__")
    except SystemExit:
        pass
    except BaseException:  # report every failure to the caller, never kill the server
        error = traceback.format_exc()
        for line in error.splitlines():
            unreal.log_error(line)
    finally:
        sys.argv = old_argv
    return {"ok": error is None, "output": out.getvalue(), "error": error,
            "duration_s": round(time.monotonic() - start, 3)}


def _handle(conn):
    global _quitting
    try:
        req = _read_request(conn)
        if req.get("token") != TOKEN:
            resp = {"ok": False, "error": "bad token"}
        elif req.get("op") == "ping":
            resp = {"ok": True, "pid": os.getpid()}
        elif req.get("op") == "exec":
            resp = _exec(req)
            # Lets the client find the end of this request's lines in the editor log.
            unreal.log(f"UEAIO_EXEC_END {req.get('id', '')}")
        elif req.get("op") == "quit":
            resp, _quitting = {"ok": True}, True
        else:
            resp = {"ok": False, "error": f"unknown op {req.get('op')!r}"}
    except BaseException:
        resp = {"ok": False, "error": traceback.format_exc()}
    try:
        conn.settimeout(30)
        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
    finally:
        conn.close()


def _tick(_delta):
    global _last_request
    if _quitting:
        return
    try:
        conn, _addr = _server.accept()
    except (BlockingIOError, socket.timeout):
        if time.monotonic() - _last_request > IDLE_S:
            _shutdown("idle")
        return
    except OSError:
        return
    _last_request = time.monotonic()
    _handle(conn)
    _last_request = time.monotonic()
    if _quitting:
        _shutdown("quit request")


def _shutdown(reason):
    global _quitting
    _quitting = True
    unreal.log(f"UEAIO warm editor shutting down ({reason})")
    try:
        _server.close()
        os.remove(STATE_PATH)
    except OSError:
        pass
    unreal.SystemLibrary.quit_editor()


unreal.register_slate_post_tick_callback(_tick)
_write_state()
unreal.log(f"UEAIO warm editor listening on 127.0.0.1:{_server.getsockname()[1]}")
