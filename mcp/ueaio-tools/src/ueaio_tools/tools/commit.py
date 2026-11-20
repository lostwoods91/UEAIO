"""commit: the orchestrator commits a finished request after the human said yes (docs/06 Git policy).

Headless runs have no shell, so without this the commit always went back to a person. The tool does only
what the `commit` checkpoint allows:
- commits exactly the given paths (files, or folders whose changed files are expanded), never everything;
  other changes stay as they are, staged or not;
- leaves per-run output out (Reports/qa, Reports/screenshots, timestamped run folders, *.tmp, the tools'
  cache): named explicitly, it is refused; inside a folder, it is skipped and listed;
- requires the human's words when `commit` is a checkpoint, and writes them into the request report (or
  Reports/commits.md) before committing, so the approval is part of the commit;
- never amends, pushes, creates branches or skips git hooks; refuses on a detached HEAD and during a merge,
  rebase, cherry-pick or revert;
- releases the LFS locks checkout_content took for committed content (when the project locks content).
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from .. import envelope
from ..profile import Profile

TIMESTAMP_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{4,6}$")
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


def _git(profile: Profile, *args: str, check_input: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=profile.root, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", input=check_input, check=False)


def per_run_reason(profile: Profile, rel: str) -> str | None:
    """Why a project-relative path is per-run output that never goes in a commit, or None."""
    reports = profile.data["paths"]["reports"].strip("/")
    parts = rel.split("/")
    if rel.lower().endswith(".tmp"):
        return "temporary file"
    if rel.startswith(".ueaio/cache/") or rel == ".ueaio/editor.lock":
        return "ueaio-tools state"
    if rel.startswith(f"{reports}/qa/") or rel.startswith(f"{reports}/screenshots/"):
        return "per-run captures and QA output"
    if rel.startswith(f"{reports}/") and any(TIMESTAMP_DIR.match(p) for p in parts):
        return "timestamped tool run folder"
    return None


def _changed_files(profile: Profile, specs: list[str]) -> list[str]:
    """Changed files (modified, deleted, new) under the pathspecs, one per file."""
    res = _git(profile, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames", "--", *specs)
    out = []
    for entry in res.stdout.split("\0"):
        if len(entry) > 3:
            out.append(entry[3:])
    return out


def _record_approval(profile: Profile, request: str | None, message: str, approval: str) -> tuple[Path | None, str | None]:
    """Write the approval line into the request report (or Reports/commits.md); returns (path, error)."""
    reports = profile.reports_dir
    if request:
        try:
            path = profile.resolve_in_project(request)
        except ValueError as exc:
            return None, str(exc)
        if not path.is_file() or not path.is_relative_to((reports / "requests").resolve()):
            return None, f"request must be an existing report under {profile.rel(reports / 'requests')}/: {request}"
        text = path.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            text += "\n"
        text += f"\n## Commit\n\nApproved by the human, {date.today().isoformat()}: \"{approval}\"\n\nMessage: {message.splitlines()[0]}\n"
    else:
        path = reports / "commits.md"
        text = path.read_text(encoding="utf-8") if path.is_file() else "# Commits approved through ueaio-tools\n"
        if not text.endswith("\n"):
            text += "\n"
        text += f"\n- {date.today().isoformat()}: {message.splitlines()[0]} — approved: \"{approval}\"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path, None


def _release_locks(profile: Profile, files: list[str]) -> tuple[list[str], str | None]:
    if not profile.data["git"].get("lockContent") or not _git(profile, "remote").stdout.strip():
        return [], None
    content = [f for f in files if f.lower().endswith((".uasset", ".umap"))]
    released, failed = [], []
    for f in content:
        res = _git(profile, "lfs", "unlock", f)
        text = (res.stdout + res.stderr).lower()
        if res.returncode == 0:
            released.append(f)
        elif "no lock" not in text and "not locked" not in text:
            failed.append(f)
    return released, (f"Couldn't release the LFS lock on {len(failed)} file(s): {', '.join(failed[:5])}"
                      if failed else None)


def commit(profile: Profile, message: str, paths: list[str], approval: str = "",
           request: str | None = None) -> dict[str, Any]:
    message = (message or "").strip()
    approval = (approval or "").strip()
    if not message:
        return envelope.make(envelope.FAILED, "Pass a commit message.")
    if not paths:
        return envelope.make(envelope.FAILED, "Pass the paths to commit (files or folders); nothing is committed "
                             "by default.")
    if "commit" in profile.data.get("humanCheckpoints", []) and not approval:
        return envelope.make(envelope.FAILED, "commit is a human checkpoint: propose the message and paths, wait for "
                             "the human's yes, and pass their words as `approval`.")

    if _git(profile, "symbolic-ref", "-q", "HEAD").returncode != 0:
        return envelope.make(envelope.FAILED, "HEAD is detached: commit on a branch. Ask the human.")
    for marker in IN_PROGRESS:
        if Path(profile.root, _git(profile, "rev-parse", "--git-path", marker).stdout.strip()).exists():
            return envelope.make(envelope.FAILED, f"A git operation is in progress ({marker}); the human finishes it first.")

    specs, refused = [], []
    for p in paths:
        try:
            full = profile.resolve_in_project(p)
        except ValueError as exc:
            refused.append(envelope.error(p, None, "OUTSIDE_PROJECT", str(exc)))
            continue
        rel = profile.rel(full)
        if full.is_file() and (reason := per_run_reason(profile, rel)):
            refused.append(envelope.error(rel, None, "PER_RUN", f"Not committed: {reason}."))
            continue
        specs.append(rel if rel != "." else ".")
    if refused:
        return envelope.make(envelope.FAILED, f"Refused {len(refused)} path(s); nothing was committed.", errors=refused)

    candidates = _changed_files(profile, specs)
    left_out = sorted(f for f in candidates if per_run_reason(profile, f))
    files = [f for f in candidates if f not in left_out]
    if not files:
        return envelope.make(envelope.FAILED, "No changes under those paths.", left_out=left_out or None)

    recorded = None
    if approval:
        recorded, problem = _record_approval(profile, request, message, approval)
        if problem:
            return envelope.make(envelope.FAILED, problem)
        rel = profile.rel(recorded)
        if rel not in files:
            files.append(rel)

    add = _git(profile, "add", "-A", "--", *files)
    if add.returncode != 0:
        return envelope.make(envelope.FAILED, "git add failed; nothing was committed.",
                             errors=[envelope.error(None, None, "GIT", add.stderr)])
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
        f.write(message + "\n")
        msg_file = f.name
    try:
        res = _git(profile, "commit", "-F", msg_file, "--only", "--", *files)
    finally:
        Path(msg_file).unlink(missing_ok=True)
    if res.returncode != 0:
        return envelope.make(envelope.FAILED, "git commit failed (a git hook may have refused it); see errors.",
                             errors=[envelope.error(None, None, "GIT", (res.stderr or res.stdout))],
                             approval_recorded_in=profile.rel(recorded) if recorded else None)

    sha = _git(profile, "rev-parse", "--short", "HEAD").stdout.strip()
    stat = _git(profile, "show", "--stat", "--format=", "HEAD").stdout.strip().splitlines()
    released, lock_warning = _release_locks(profile, files)
    return envelope.make(envelope.OK, f"Committed {sha}: {len(files)} files ({stat[-1].strip() if stat else ''})",
                         commit=sha, files=files, left_out=left_out or None,
                         approval_recorded_in=profile.rel(recorded) if recorded else None,
                         lfs_unlocked=released or None, warning=lock_warning,
                         hint="Nothing was pushed.")
