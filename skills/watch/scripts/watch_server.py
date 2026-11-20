#!/usr/bin/env python3
"""UEAIO run watcher: a small local page that follows an orchestrated request live.

    python watch_server.py [--project <dir>] [--config-dir <dir> | --transcripts <dir or .jsonl>]
                           [--port 8765] [--open]

Paths may be relative (to the current folder) or start with ~, so a shared launch.json needs no
machine-specific paths.

Shows the request's tasks (Tasks/*.md status and their Reports/tasks/<id>.md STATUS), the warm editor
and editor lock, and the latest steps of the orchestrator and its agents with each tool result.

Transcripts, newest file in --transcripts:
- a Claude Code session (default: <--config-dir, CLAUDE_CONFIG_DIR or ~/.claude>/projects/<project slug>/): the
  orchestrator's <session>.jsonl plus each agent's <session>/subagents/agent-*.jsonl (+ .meta.json);
- or a `claude -p --output-format stream-json` capture, where agent steps carry parent_tool_use_id.

Standard library only; read-only; binds to 127.0.0.1.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)
TOOL_PREFIX = "mcp__plugin_ueaio_ueaio-tools__"
TASK_FILE = re.compile(r"Tasks[\\/]+(T-\d{3})")
MAX_BACK = 10                # transcripts to walk back looking for the run that planned the request
TASK_ID = re.compile(r"\bT-\d{3,}\b")


# ---------------------------------------------------------------------------------------- locations

def find_project(start: Path) -> Path:
    for folder in (start.resolve(), *start.resolve().parents):
        if (folder / ".ueaio" / "project.json").is_file():
            return folder
    raise SystemExit(f"No .ueaio/project.json in {start} or its parents; pass --project.")


def project_slug(project: Path) -> str:
    """Claude Code's folder name for a project: every non-alphanumeric character becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(project.resolve()))


def default_transcripts(project: Path, config_dir: str | None = None) -> Path:
    config = Path(config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    return config / "projects" / project_slug(project)


def user_path(value: str) -> Path:
    """A command-line path: ~ expanded, relative paths taken from the current folder."""
    return Path(value).expanduser().resolve()


def transcript_files(location: Path) -> list[Path]:
    if location.is_file():
        return [location]
    return sorted((p for p in location.glob("*.jsonl") if p.is_file()), key=lambda p: p.stat().st_mtime)


# ------------------------------------------------------------------------------------------- tasks

def _field(fm: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.*)$", fm, re.MULTILINE)
    return m.group(1).strip() if m else ""


PRICES = Path(__file__).resolve().parents[3] / "templates" / "model-prices.json"
_usage_cache: dict[str, tuple[float, float | None]] = {}


def transcript_cost(path: str | None) -> float | None:
    """Estimated USD of one agent transcript at list prices (same rules as ueaio-tools costs.py), cached by mtime."""
    if not path or not os.path.isfile(path):
        return None
    mtime = os.path.getmtime(path)
    hit = _usage_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        table = json.loads(PRICES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    w, read_mult = table.get("cacheWriteMultiplier", {"5m": 1.25, "1h": 2.0}), table.get("cacheReadMultiplier", 0.1)
    total, seen, priced = 0.0, set(), False
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        msg = e.get("message") if isinstance(e, dict) and e.get("type") == "assistant" else None
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict) or msg.get("id") in seen:
            continue
        seen.add(msg.get("id"))
        p = table.get("models", {}).get(msg.get("model"))
        if p is None:
            continue
        u = msg["usage"]
        w1h = int((u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
        w5m = max(0, int(u.get("cache_creation_input_tokens") or 0) - w1h)
        inp = p["input"]
        total += (int(u.get("input_tokens") or 0) * inp + w5m * inp * w["5m"] + w1h * inp * w["1h"]
                  + int(u.get("cache_read_input_tokens") or 0) * p.get("cacheRead", inp * read_mult)
                  + int(u.get("output_tokens") or 0) * p["output"]) / 1_000_000
        priced = True
    value = round(total, 2) if priced else None
    _usage_cache[path] = (mtime, value)
    return value


def task_costs(project: Path) -> dict[str, float]:
    """Estimated agent cost per task: the transcripts named by the timing log's end entries."""
    path = project / ".ueaio" / "cache" / "task-times.jsonl"
    if not path.is_file():
        return {}
    out: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("event") == "end" and e.get("task"):
            c = transcript_cost(e.get("transcript"))
            if c is not None:
                out[e["task"]] = round(out.get(e["task"], 0.0) + c, 2)
    return out


def task_seconds(project: Path) -> dict[str, int]:
    """Finished agent time per task from the hooks' timing log (.ueaio/cache/task-times.jsonl): each stop is
    paired with the latest start for that task and agent (same rule as ueaio-tools task_times)."""
    path = project / ".ueaio" / "cache" / "task-times.jsonl"
    if not path.is_file():
        return {}
    events = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("t"), (int, float)):
            events.append(e)
    starts: dict[tuple[str, str], float] = {}
    totals: dict[str, int] = {}
    for e in sorted(events, key=lambda e: e["t"]):
        if e.get("event") == "start":
            tid = e.get("task") or (e.get("tasks") or [None])[0]
            starts[(tid, e.get("agent"))] = e["t"]
        elif e.get("event") == "end":
            t0 = starts.pop((e.get("task"), e.get("agent")), None)
            if t0 is not None:
                totals[e["task"]] = totals.get(e["task"], 0) + round(e["t"] - t0)
    return totals


def read_tasks(project: Path) -> list[dict[str, Any]]:
    out = []
    seconds = task_seconds(project)
    task_cost = task_costs(project)
    for f in sorted((project / "Tasks").glob("T-*.md")):
        fm = FRONTMATTER.match(f.read_text(encoding="utf-8", errors="replace"))
        if not fm:
            continue
        fm_text = fm.group(1)
        tid = _field(fm_text, "id") or f.stem[:5]
        status, _, note = _field(fm_text, "status").partition("#")
        report = project / "Reports" / "tasks" / f"{tid}.md"
        report_status = ""
        status = status.strip()
        if status == "review":  # the old name of awaiting-qa, still in older task files
            status = "awaiting-qa"
        if report.is_file():
            m = re.search(r"^\s*STATUS:\s*(\S+)", report.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
            report_status = m.group(1) if m else "?"
            # The agent wrote its report after the orchestrator last touched the task file: the task is finished
            # on the agent's side and waits for the orchestrator to read the report and set its status.
            # `blocked` counts too: a task blocked on the human (a migration) is dispatched again after the
            # human's answer, often without a task-file edit.
            if status in ("todo", "in_progress", "blocked") and report.stat().st_mtime > f.stat().st_mtime:
                note = (f"task file still says {status}; " + note.strip()).rstrip("; ")
                status = "awaiting-orchestrator"
        out.append({"id": tid, "title": _field(fm_text, "title"), "owner": _field(fm_text, "owner"),
                    "status": status, "note": note.strip(), "report": report_status,
                    "worktree": _field(fm_text, "worktree") or None, "seconds": seconds.get(tid), "cost": task_cost.get(tid)})
    return out


# -------------------------------------------------------------------------------------- transcripts

def _short(value: Any, n: int = 140) -> str:
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _describe(name: str, inp: dict[str, Any]) -> str:
    if name in ("Agent", "Task"):
        return f"{str(inp.get('subagent_type', '')).replace('ueaio:', '')}: {inp.get('description', '')}"
    if name == "SendMessage":
        return inp.get("summary") or _short(inp.get("message", ""), 80)
    for key in ("script_path", "file_path", "filter", "spec_path", "path", "paths", "pattern", "skill", "packages",
                "target", "code", "command"):
        if inp.get(key):
            return f"{key}={_short(inp[key], 90)}"
    return _short({k: v for k, v in inp.items() if k not in ("content", "new_string", "old_string")}, 90)


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return " ".join(x.get("text", "") for x in content or [] if isinstance(x, dict))


class Run:
    """Events of one transcript (and its agents' files), in order."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.calls: dict[str, dict[str, Any]] = {}
        self.agent_of_call: dict[str, str] = {}
        self.task_ids: set[str] = set()
        self.agent_tasks: dict[str, set[str]] = {}   # open Agent call id -> task ids in its description/prompt
        self.planned = False     # the orchestrator created task files: this run started a request
        self.finished: dict[str, Any] | None = None

    def running_tasks(self) -> set[str]:
        """Task ids an agent is working on right now (its Agent call has no result yet)."""
        return set().union(*self.agent_tasks.values()) if self.agent_tasks else set()

    def add_message(self, m: dict[str, Any], who: str, ts: str) -> None:
        kind = m.get("type")
        if kind == "assistant":
            for c in (m.get("message") or {}).get("content") or []:
                if c.get("type") == "tool_use":
                    name = str(c.get("name", "")).replace(TOOL_PREFIX, "")
                    inp = c.get("input") or {}
                    ev = {"who": who, "kind": "call", "tool": name, "text": _describe(name, inp),
                          "result": None, "ok": None, "ts": ts}
                    self.calls[c["id"]] = ev
                    self.events.append(ev)
                    if name in ("Agent", "Task"):
                        self.agent_of_call[c["id"]] = str(inp.get("subagent_type", "agent")).replace("ueaio:", "")
                        if who == "orchestrator":
                            ids = set(TASK_ID.findall(str(inp.get("prompt", ""))[:200]))
                            self.task_ids.update(ids)
                            self.agent_tasks[c["id"]] = ids | set(TASK_ID.findall(str(inp.get("description", ""))))
                    if name in ("Write", "Edit", "MultiEdit") and who == "orchestrator":
                        found = TASK_FILE.findall(str(inp.get("file_path", "")))
                        self.task_ids.update(found)
                        self.planned |= bool(found) and name == "Write"
                elif c.get("type") == "text" and who == "orchestrator" and c.get("text", "").strip():
                    self.events.append({"who": who, "kind": "say", "tool": "", "text": _short(c["text"], 300),
                                        "result": None, "ok": None, "ts": ts})
        elif kind == "user":
            content = (m.get("message") or {}).get("content")
            for c in content if isinstance(content, list) else []:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("tool_use_id") in self.calls:
                    ev = self.calls[c["tool_use_id"]]
                    self.agent_tasks.pop(c["tool_use_id"], None)       # that agent has returned
                    text = _result_text(c.get("content"))
                    status, summary = None, text
                    try:
                        parsed = json.loads(text)
                        status, summary = parsed.get("status"), parsed.get("summary", text)
                    except (ValueError, AttributeError):
                        pass
                    ev["ok"] = not c.get("is_error") and status in (None, "ok")
                    ev["result"] = _short(summary, 160)
        elif kind == "result":
            self.finished = {"turns": m.get("num_turns"), "cost": m.get("total_cost_usd"),
                             "minutes": round((m.get("duration_ms") or 0) / 60000, 1)}


def _lines(path: Path):
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            continue


def load_run(path: Path) -> Run:
    run = Run()
    entries: list[tuple[str, int, dict[str, Any], str]] = []
    for i, m in enumerate(_lines(path)):
        parent = m.get("parent_tool_use_id")          # stream-json: agent steps are inline
        who = run.agent_of_call.get(parent, "agent") if parent else "orchestrator"
        if parent is None and m.get("isSidechain"):
            continue
        entries.append((m.get("timestamp", ""), i, m, who))
        if m.get("type") == "assistant" and not parent:   # learn agent names as we go (stream order)
            for c in (m.get("message") or {}).get("content") or []:
                if c.get("type") == "tool_use" and c.get("name") in ("Agent", "Task"):
                    run.agent_of_call[c["id"]] = str((c.get("input") or {}).get("subagent_type", "agent")).replace("ueaio:", "")
    agents_dir = path.with_suffix("") / "subagents"   # saved session: one file per agent
    if agents_dir.is_dir():
        for f in sorted(agents_dir.glob("agent-*.jsonl")):
            meta_file = f.with_suffix(".meta.json")
            who = "agent"
            if meta_file.is_file():
                try:
                    who = str(json.loads(meta_file.read_text(encoding="utf-8")).get("agentType", "agent")).replace("ueaio:", "")
                except ValueError:
                    pass
            for i, m in enumerate(_lines(f)):
                entries.append((m.get("timestamp", ""), i, m, who))
    if any(e[0] for e in entries):
        entries.sort(key=lambda e: (e[0], e[1]))
    for ts, _, m, who in entries:
        run.add_message(m, who, ts)
    return run


# -------------------------------------------------------------------------------------------- state

def build_state(project: Path, location: Path, limit: int = 60) -> dict[str, Any]:
    files = transcript_files(location)
    newest = files[-1] if files else None
    run = load_run(newest) if newest else Run()
    # The current request: the newest run, plus earlier runs back to the one that wrote its task files
    # (a recovery run that resumes or continues a request only edits and dispatches existing tasks).
    task_ids = set(run.task_ids)
    planned = run.planned
    for f in reversed(files[:-1][-MAX_BACK:]):
        if planned:
            break
        older = load_run(f)
        task_ids |= older.task_ids
        planned = older.planned
    tasks = read_tasks(project)
    running = run.running_tasks() if not run.finished else set()
    for t in tasks:
        # Re-dispatched without a task-file edit (a fix loop): the agent is at work again, not waiting.
        if t["status"] == "awaiting-orchestrator" and t["id"] in running:
            t["status"], t["note"] = "in_progress", "agent running again (report shown is from its previous pass)"
    shown = [t for t in tasks if t["id"] in task_ids] or tasks[-6:]
    lock = None
    lock_file = project / ".ueaio" / "editor.lock"
    if lock_file.is_file():
        try:
            lock = json.loads(lock_file.read_text(encoding="utf-8"))
        except ValueError:
            pass
    age = round(time.time() - newest.stat().st_mtime) if newest else None
    return {"project": project.name, "run": newest.name if newest else None, "updated_s_ago": age,
            "finished": run.finished, "events": run.events[-limit:], "tasks": shown, "lock": lock,
            "warm_editor": (project / ".ueaio" / "cache" / "editor" / "state.json").is_file()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", help="onboarded Unreal project (default: found from the current folder)")
    ap.add_argument("--config-dir", help="Claude config folder whose projects/<project slug>/ holds the transcripts "
                    "(default: CLAUDE_CONFIG_DIR or ~/.claude)")
    ap.add_argument("--transcripts", help="folder of *.jsonl transcripts, or one file (overrides --config-dir)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--open", action="store_true", help="open the page in the default browser")
    args = ap.parse_args()
    project = find_project(user_path(args.project) if args.project else Path.cwd())
    location = user_path(args.transcripts) if args.transcripts else default_transcripts(project, args.config_dir)
    page = (HERE / "watch.html").read_text(encoding="utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/api/state"):
                body, ctype = json.dumps(build_state(project, location)).encode("utf-8"), "application/json"
            else:
                body, ctype = page.encode("utf-8"), "text/html; charset=utf-8"
            try:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass        # the page reloaded or closed mid-poll; nothing to do

        def log_message(self, *args: Any) -> None:
            pass

    url = f"http://127.0.0.1:{args.port}"
    print(f"UEAIO watch for {project} on {url} (transcripts: {location})", flush=True)
    if args.open:
        webbrowser.open(url)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
