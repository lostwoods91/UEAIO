#!/usr/bin/env python3
"""Run the architect-reviewer on a fixture in a real headless Claude session and score the verdict.

    python run_eval.py <fixture dir> --project <onboarded UE project> [--plugin-dir <UEAIO>]
                       [--config-dir <CLAUDE_CONFIG_DIR>] [--out <transcript.jsonl>]

A fixture holds input/ (task files for kind "plan", or change.diff for kind "diff") and expected.json:
the expected verdict and, per planted defect, regexes that a VIOLATIONS line naming it must match.
Exit code 0 when the verdict matches and at least pass.min_defects defects were named.
Standard library only; needs `claude` on PATH and a logged-in config dir.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[2]
# Variables a parent Claude Code session sets that would make the child attach to it.
PARENT_ENV = ["CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_OAUTH_SCOPES",
              "ANTHROPIC_BASE_URL", "CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH"]


def prompt_for(fixture: Path, expected: dict) -> str:
    if expected["kind"] == "diff":
        target = f"the diff {(fixture / 'input' / 'change.diff').as_posix()}"
    else:
        tasks = sorted(p.as_posix() for p in (fixture / "input").glob("T-*.md"))
        target = "the plan made of these task files: " + ", ".join(tasks)
    return (f"Dispatch the ueaio:architect-reviewer agent to review {target}. "
            "Treat the files as if they were in this project's Tasks/ folder. "
            "Don't review it yourself and don't change any file; when it returns, reply with its review verbatim.")


def run_claude(prompt: str, project: Path, plugin_dir: Path, config_dir: str | None, out: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k not in PARENT_ENV}
    if config_dir:
        env["CLAUDE_CONFIG_DIR"] = config_dir
    cmd = [shutil.which("claude") or "claude", "-p", prompt, "--plugin-dir", str(plugin_dir), "--output-format", "stream-json", "--verbose",
           "--disallowedTools", "Bash", "PowerShell", "Write", "Edit",
           "--allowedTools", "Read", "Grep", "Glob", "Agent", "mcp__plugin_ueaio_ueaio-tools"]
    with out.open("w", encoding="utf-8") as f:
        subprocess.run(cmd, cwd=project, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                       timeout=1800)


def reviewer_messages(transcript: Path) -> tuple[list[str], dict]:
    """Final messages of every architect-reviewer dispatch, and the run's result line."""
    calls, reviews, result = {}, [], {}
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") == "assistant":
            for c in m["message"]["content"]:
                if c.get("type") == "tool_use" and c["name"] in ("Agent", "Task"):
                    calls[c["id"]] = str(c["input"].get("subagent_type", ""))
        elif m.get("type") == "user":
            for c in m["message"].get("content", []):
                if isinstance(c, dict) and c.get("type") == "tool_result" and "architect-reviewer" in calls.get(c["tool_use_id"], ""):
                    content = c["content"]
                    if isinstance(content, list):
                        content = "\n".join(x.get("text", "") for x in content if isinstance(x, dict))
                    reviews.append(content)
        elif m.get("type") == "result":
            result = m
    return reviews, result


def score(review: str, expected: dict) -> dict:
    verdict = re.search(r"VERDICT:?\**:?\s*(APPROVE|CHANGES NEEDED)", review)
    section = re.search(r"VIOLATIONS:(.*?)(?:\n\s*\**RISKS:|\Z)", review, re.DOTALL)
    violations = section.group(1) if section else ""
    found = {name: any(re.search(p, violations) for p in d["patterns"]) for name, d in expected["defects"].items()}
    got = verdict.group(1) if verdict else None
    named = sum(found.values())
    return {"verdict": got, "verdict_ok": got == expected["verdict"], "defects": found, "named": named,
            "passed": got == expected["verdict"] and named >= expected["pass"]["min_defects"]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fixture")
    ap.add_argument("--project", required=True)
    ap.add_argument("--plugin-dir", default=str(PLUGIN_DIR))
    ap.add_argument("--config-dir")
    ap.add_argument("--out")
    ap.add_argument("--score-only", action="store_true", help="re-score an existing transcript (--out)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    fixture = Path(args.fixture).resolve()
    expected = json.loads((fixture / "expected.json").read_text(encoding="utf-8"))
    out = Path(args.out) if args.out else Path(tempfile.gettempdir()) / f"ueaio-eval-{fixture.name}.jsonl"
    if not args.score_only:
        run_claude(prompt_for(fixture, expected), Path(args.project), Path(args.plugin_dir), args.config_dir, out)
    reviews, result = reviewer_messages(out)
    if not reviews:
        print(json.dumps({"fixture": fixture.name, "passed": False, "error": "architect-reviewer was not dispatched",
                          "result": str(result.get("result", ""))[:500]}, indent=2))
        return 1
    s = score(reviews[-1], expected)
    s.update({"fixture": fixture.name, "turns": result.get("num_turns"), "cost_usd": result.get("total_cost_usd"),
              "duration_s": round((result.get("duration_ms") or 0) / 1000), "transcript": str(out)})
    print(json.dumps(s, indent=2))
    print("\n--- review ---\n" + reviews[-1])
    return 0 if s["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
