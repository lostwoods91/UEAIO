"""Worktrees for parallel C++ tasks (roadmap phase 9, docs/06 Git policy).

A worktree is a detached `git worktree` of the project (no branch, no commit) under git.worktreesDir,
one per task. It starts from HEAD plus the main checkout's uncommitted text changes (Content/ excluded:
LFS files can't travel as text patches), so a task sees the code earlier tasks of the same request left
uncommitted. The snapshot is recorded as a git tree (`base_tree`), written with a temporary index so
neither checkout's index changes.

integrate_worktree diffs the worktree against base_tree and applies the patch to the main working tree.
It applies only if it applies cleanly; otherwise main is left untouched and the conflicting files are
listed. Nothing is staged or committed: the commit stays the human's decision.

The registry, <root>/.ueaio/cache/worktrees.json, maps task id -> path, base tree and touches. The hooks
read it to let an agent write in its worktree.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import envelope
from ..profile import Profile, ProfileError, load

TASK_ID = re.compile(r"^T-\d{3,}$")
REGISTRY = Path(".ueaio") / "cache" / "worktrees.json"
# Never carried between checkouts: content (LFS files can't travel as text patches) and the orchestrator's
# records (state folders, added per profile). The tools' own state (.ueaio/cache, editor.lock) is gitignored
# by ueaio:init; naming ignored paths in `git add` pathspecs makes it fail, so they aren't listed here.
ALWAYS_EXCLUDED = ["Content/**"]


class WorktreeError(Exception):
    pass


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None,
         input: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    full_env = {**os.environ, **(env or {})}
    return subprocess.run(["git", "-c", "core.quotepath=off", "-c", "core.autocrlf=false", *args], cwd=cwd,
                          capture_output=True, input=input, env=full_env, check=False)


def _out(res: subprocess.CompletedProcess[bytes]) -> str:
    return res.stdout.decode("utf-8", "replace").strip()


def _err(res: subprocess.CompletedProcess[bytes]) -> str:
    return (res.stderr or res.stdout).decode("utf-8", "replace").strip()


def worktrees_dir(profile: Profile) -> Path:
    configured = profile.data.get("git", {}).get("worktreesDir")
    if configured:
        p = Path(configured)
        return (p if p.is_absolute() else profile.root / p).resolve()
    return (profile.root.parent / f"{profile.root.resolve().name}.worktrees").resolve()


def registry_path(profile: Profile) -> Path:
    return profile.root / REGISTRY


def read_registry(profile: Profile) -> dict[str, dict[str, Any]]:
    path = registry_path(profile)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data.get("worktrees", {}) if isinstance(data, dict) else {}


def _write_registry(profile: Profile, entries: dict[str, dict[str, Any]]) -> None:
    path = registry_path(profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"worktrees": entries}, indent=1), encoding="utf-8")


def _state_excludes(profile: Profile) -> list[str]:
    """The orchestrator's folders (tasks, reports, ADRs, specs, catalog): records, not code."""
    return [f"{profile.data['paths'][k].strip('/')}/**" for k in ("tasks", "reports", "adr", "specs", "catalog")]


def _pathspec(excludes: list[str]) -> list[str]:
    return [".", *(f":(glob,exclude){e}" for e in excludes)]


def _literal_prefix(glob: str) -> str:
    """'Source/Game/Private/UI/**' -> 'Source/Game/Private/UI/'; 'Config/*.ini' -> 'Config/'."""
    glob = glob.replace("\\", "/").lstrip("./")
    cut = min((i for i, ch in enumerate(glob) if ch in "*?["), default=len(glob))
    return glob[:cut]


def touches_overlap(a: list[str], b: list[str]) -> list[tuple[str, str]]:
    """Pairs of globs that may match the same file (one literal prefix starts with the other)."""
    pairs = []
    for x in a:
        for y in b:
            px, py = _literal_prefix(x), _literal_prefix(y)
            if px.startswith(py) or py.startswith(px):
                pairs.append((x, y))
    return pairs


def _snapshot_tree(cwd: Path, excludes: list[str]) -> str:
    """Tree object of cwd's working tree (tracked + new, ignored files left out), via a temporary index."""
    fd, index = tempfile.mkstemp(prefix="ueaio-index-")
    os.close(fd)
    os.unlink(index)  # git wants to create it
    env = {"GIT_INDEX_FILE": index}
    try:
        for args in (("read-tree", "HEAD"), ("add", "-A", "--", *_pathspec(excludes))):
            res = _git(cwd, *args, env=env)
            if res.returncode != 0:
                raise WorktreeError(f"git {args[0]} failed in {cwd}: {_err(res)}")
        res = _git(cwd, "write-tree", env=env)
        if res.returncode != 0:
            raise WorktreeError(f"git write-tree failed in {cwd}: {_err(res)}")
        return _out(res)
    finally:
        if os.path.exists(index):
            os.unlink(index)


def _tree_diff(cwd: Path, a: str, b: str, excludes: list[str]) -> bytes:
    res = _git(cwd, "diff", "--binary", "--no-color", "--no-ext-diff", "--no-renames", a, b, "--",
               *_pathspec(excludes))
    if res.returncode != 0:
        raise WorktreeError(f"git diff failed: {_err(res)}")
    return res.stdout


def _changed_files(cwd: Path, a: str, b: str, excludes: list[str]) -> list[dict[str, str]]:
    res = _git(cwd, "diff", "--name-status", "--no-renames", a, b, "--", *_pathspec(excludes))
    kinds = {"A": "added", "D": "deleted", "M": "modified", "T": "modified"}
    files = []
    for line in _out(res).splitlines():
        code, _, name = line.partition("\t")
        files.append({"file": name, "status": kinds.get(code[:1], code)})
    return files


def entry(profile: Profile, task_id: str) -> dict[str, Any] | None:
    return read_registry(profile).get(task_id)


def profile_for(profile: Profile, worktree: str | None) -> Profile:
    """The profile to run a tool in: the main project, or the registered worktree of task `worktree`."""
    if not worktree:
        return profile
    e = entry(profile, worktree)
    if e is None:
        raise ProfileError(f"invalid_worktree: no worktree registered for {worktree} "
                           "(the orchestrator creates it with create_worktree).")
    path = Path(e["path"])
    if not path.is_dir():
        raise ProfileError(f"invalid_worktree: the worktree folder of {worktree} is missing: {path.as_posix()}")
    return load(path)


def create_worktree(profile: Profile, task_id: str, touches: list[str]) -> dict[str, Any]:
    if not TASK_ID.match(task_id or ""):
        return envelope.make(envelope.FAILED, f"task_id must look like T-123, got {task_id!r}")
    touches = [t for t in (touches or []) if t.strip()]
    if not touches:
        return envelope.make(envelope.FAILED, "Pass the task's `touches` globs: they decide which tasks may run "
                             "side by side.")
    entries = read_registry(profile)
    if task_id in entries:
        e = entries[task_id]
        return envelope.make(envelope.OK, f"{task_id} already has a worktree", path=e["path"], **_public(e))
    for other, e in entries.items():
        clash = touches_overlap(touches, e.get("touches", []))
        if clash:
            return envelope.make(envelope.FAILED,
                                 f"OVERLAP: {task_id}'s touches overlap {other}'s live worktree "
                                 f"({clash[0][0]} vs {clash[0][1]}). Run these tasks one after the other.",
                                 overlaps=[{"task": other, "globs": list(c)} for c in clash])
    if any(_literal_prefix(t) == "" for t in touches):
        return envelope.make(envelope.FAILED, "A touches glob matches the whole project; list the folders "
                             "the task writes.")

    root = profile.root
    head = _git(root, "rev-parse", "HEAD")
    if head.returncode != 0:
        return envelope.make(envelope.FAILED, f"The project has no commit to start a worktree from: {_err(head)}")
    excludes = ALWAYS_EXCLUDED + _state_excludes(profile)
    try:
        main_tree = _snapshot_tree(root, excludes)
    except WorktreeError as exc:
        return envelope.make(envelope.FAILED, str(exc))
    head_tree = _out(_git(root, "rev-parse", "HEAD^{tree}"))
    carried = _changed_files(root, head_tree, main_tree, excludes)
    # Content and state folders are excluded from the snapshot but present in HEAD's tree; the
    # snapshot keeps HEAD's version of them, so they don't show up as deletions.

    path = worktrees_dir(profile) / task_id
    if path.exists():
        return envelope.make(envelope.FAILED, f"{path.as_posix()} already exists but isn't registered; remove "
                             "it (git worktree remove) or pick another task id.")
    path.parent.mkdir(parents=True, exist_ok=True)
    res = _git(root, "worktree", "add", "--detach", str(path), "HEAD")
    if res.returncode != 0:
        return envelope.make(envelope.FAILED, f"git worktree add failed: {_err(res)}")

    if carried:
        patch = _tree_diff(root, head_tree, main_tree, excludes)
        res = _git(path, "apply", "--binary", "--whitespace=nowarn", "-", input=patch)
        if res.returncode != 0:
            _git(root, "worktree", "remove", "--force", str(path))
            return envelope.make(envelope.FAILED, f"Couldn't carry the main checkout's uncommitted changes into "
                                 f"the worktree: {_err(res)}")

    e = {"path": path.as_posix(), "base_commit": _out(head), "base_tree": main_tree, "touches": touches,
         "created": datetime.now().isoformat(timespec="seconds")}
    entries[task_id] = e
    _write_registry(profile, entries)
    return envelope.make(envelope.OK, f"Worktree for {task_id} at {path.as_posix()} (detached, from HEAD"
                         + (f" + {len(carried)} uncommitted files" if carried else "") + ")",
                         path=path.as_posix(), carried=carried or None, **_public(e))


def _public(e: dict[str, Any]) -> dict[str, Any]:
    return {"base_commit": e.get("base_commit"), "touches": e.get("touches")}


def integrate_worktree(profile: Profile, task_id: str) -> dict[str, Any]:
    e = entry(profile, task_id)
    if e is None:
        return envelope.make(envelope.FAILED, f"No worktree registered for {task_id}")
    path = Path(e["path"])
    if not path.is_dir():
        return envelope.make(envelope.FAILED, f"The worktree folder is missing: {path.as_posix()}")
    excludes = ALWAYS_EXCLUDED + _state_excludes(profile)
    try:
        tree = _snapshot_tree(path, excludes)
        files = _changed_files(path, e["base_tree"], tree, excludes)
        if not files:
            return envelope.make(envelope.OK, f"{task_id}'s worktree has no changes to integrate", files=[])
        patch = _tree_diff(path, e["base_tree"], tree, excludes)
    except WorktreeError as exc:
        return envelope.make(envelope.FAILED, str(exc))

    out_of_scope = [f["file"] for f in files
                    if not any(_matches(f["file"], t) for t in e.get("touches", []))]
    check = _git(profile.root, "apply", "--check", "--binary", "--whitespace=nowarn", "-", input=patch)
    if check.returncode != 0:
        msg = _err(check)
        conflicted = sorted(set(re.findall(r"(?:patch failed|already exists in working directory|does not exist "
                                           r"in index|No such file or directory): ?([^\s:]+)", msg)))
        return envelope.make(envelope.FAILED, f"CONFLICT: {task_id}'s changes don't apply cleanly to the main "
                             "checkout; nothing was changed there.",
                             errors=[envelope.error(None, None, "CONFLICT", msg)], conflicts=conflicted or None,
                             files=files)
    res = _git(profile.root, "apply", "--binary", "--whitespace=nowarn", "-", input=patch)
    if res.returncode != 0:
        return envelope.make(envelope.FAILED, f"git apply failed after a clean check: {_err(res)}", files=files)
    e["integrated"] = datetime.now().isoformat(timespec="seconds")
    entries = read_registry(profile)
    entries[task_id] = e
    _write_registry(profile, entries)
    return envelope.make(envelope.OK, f"Integrated {len(files)} files from {task_id} into the main checkout "
                         "(working tree only; nothing staged or committed)", files=files,
                         outside_touches=out_of_scope or None)


def _matches(path: str, glob: str) -> bool:
    rx = re.escape(glob.replace("\\", "/")).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*") \
        .replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return re.fullmatch(rx, path) is not None


def remove_worktree(profile: Profile, task_id: str, force: bool = False) -> dict[str, Any]:
    entries = read_registry(profile)
    e = entries.get(task_id)
    if e is None:
        return envelope.make(envelope.FAILED, f"No worktree registered for {task_id}")
    if not e.get("integrated") and not force:
        return envelope.make(envelope.FAILED, f"{task_id}'s worktree hasn't been integrated. Integrate it first, "
                             "or pass force=true to drop its changes.")
    path = Path(e["path"])
    if path.is_dir():
        # --force: the build leaves untracked, ignored output (Binaries/, Intermediate/) behind.
        res = _git(profile.root, "worktree", "remove", "--force", str(path))
        if res.returncode != 0:
            return envelope.make(envelope.FAILED, f"git worktree remove failed: {_err(res)}")
    _git(profile.root, "worktree", "prune")
    del entries[task_id]
    _write_registry(profile, entries)
    return envelope.make(envelope.OK, f"Removed {task_id}'s worktree" + ("" if e.get("integrated")
                                                                        else " (its changes were dropped)"))


def list_worktrees(profile: Profile) -> dict[str, Any]:
    entries = read_registry(profile)
    rows = [{"task": t, "path": e["path"], "touches": e.get("touches"), "integrated": e.get("integrated"),
             "exists": Path(e["path"]).is_dir()} for t, e in sorted(entries.items())]
    return envelope.make(envelope.OK, f"{len(rows)} task worktrees", worktrees=rows)
