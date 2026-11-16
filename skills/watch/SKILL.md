---
name: watch
description: Open a live local page that follows an orchestrated UEAIO request - its tasks and their statuses, the agents' reports, the warm editor and editor lock, and the latest steps of the orchestrator and each agent with their results. Use when the human asks to watch, follow or monitor a request's progress, or wants to see what the agents are doing.
---

# Watching a request

`scripts/watch_server.py` (standard library only, read-only, 127.0.0.1) serves a page that refreshes every 3 seconds:

- **Tasks** of the current request (the task files the orchestrator wrote or edited), with `status` and the STATUS of each agent's report.
- **Editor**: warm editor running or not, editor lock holder.
- **Latest steps**, newest first: each tool call of the orchestrator and its agents, with ✓/✗ and the result summary.

It reads the project's `Tasks/`, `Reports/tasks/`, `.ueaio/` and the newest Claude Code transcript for the project (`<CLAUDE_CONFIG_DIR or ~/.claude>/projects/<project path with non-alphanumerics as '-'>/`, including each agent's `subagents/` file). `--config-dir` uses another Claude config folder (for sessions run with a different `CLAUDE_CONFIG_DIR`); `--transcripts` points it at another folder or file, such as a `claude -p --output-format stream-json` capture. Paths may be relative to the current folder or start with `~`.

## Starting it

The script lives in this plugin at `skills/watch/scripts/watch_server.py` (resolve the absolute path from this skill's folder).

- **Claude desktop app (browser pane):** add a configuration to the project's `.claude/launch.json` (create the file if missing, keep other entries), then start it with the preview tool by name:
  ```json
  {"version": "0.0.1", "configurations": [{"name": "ueaio-watch", "runtimeExecutable": "python",
    "runtimeArgs": ["-X", "utf8", "<absolute path>/watch_server.py", "--project", "<project root>", "--port", "8765"],
    "port": 8765}]}
  ```
- **Terminal:** run it in the background and open the browser:
  `python -X utf8 "<absolute path>/watch_server.py" --project "<project root>" --open`

Tell the human the address (`http://127.0.0.1:8765`) and what the page shows. Stop it when they're done (preview stop, or end the process). Use another `--port` if 8765 is taken.
