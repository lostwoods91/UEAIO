"""checkout_content: make existing content packages writable before a script changes them.

With git.lockContent, the target marks .uasset/.umap as LFS "lockable", so Git checks them out
read-only and the editor can't save them ("the file is read-only"). This tool takes the LFS lock for
each package (git lfs lock), which also makes it writable. Without an LFS lock server (no remote, or a
host without locking), it clears the read-only flag locally and says so: nothing then stops another
clone from editing the same file. New packages don't need a checkout.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from typing import Any

from .. import envelope
from ..profile import Profile
from .python import check_lock

CONTENT_EXTS = (".umap", ".uasset")


def package_file(profile: Profile, package: str) -> Path | None:
    """/Game/Maps/L_A (or /Game/Maps/L_A.L_A) -> Content/Maps/L_A.umap|.uasset, if it exists."""
    package = package.split(".")[0].rstrip("/")
    if not package.startswith("/Game/"):
        return None
    base = profile.root / "Content" / package[len("/Game/"):]
    for ext in CONTENT_EXTS:
        candidate = base.with_suffix(ext)
        if candidate.is_file():
            return candidate
    return None


def _git(profile: Profile, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=profile.root, capture_output=True, text=True, check=False)


def _make_writable(path: Path) -> None:
    os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)


def checkout_content(profile: Profile, packages: list[str], task_id: str, agent: str | None = None) -> dict[str, Any]:
    if not packages:
        return envelope.make(envelope.FAILED, "Pass the package paths you will change, e.g. ['/Game/Maps/L_Arena'].")
    if (locked := check_lock(profile, task_id, agent)) is not None:
        return locked
    read_only_roots = [r.rstrip("/") for r in profile.data["content"]["readOnlyRoots"]]
    use_lfs = bool(profile.data["git"]["lockContent"])
    lfs_available = use_lfs and bool(_git(profile, "remote").stdout.strip())

    done, errors, local_only = [], [], []
    for package in packages:
        name = package.split(".")[0]
        if any(name == r or name.startswith(r + "/") for r in read_only_roots):
            errors.append(envelope.error(name, None, "READ_ONLY_ROOT", "Under content.readOnlyRoots; never changed"))
            continue
        path = package_file(profile, name)
        if path is None:
            errors.append(envelope.error(name, None, "NOT_FOUND", "No .umap/.uasset for this package (new packages need no checkout)"))
            continue
        rel = profile.rel(path)
        if lfs_available:
            res = _git(profile, "lfs", "lock", rel)
            if res.returncode != 0 and "already locked" not in (res.stderr + res.stdout).lower():
                errors.append(envelope.error(name, None, "LFS_LOCK", (res.stderr or res.stdout).strip()))
                continue
        else:
            local_only.append(rel)
        _make_writable(path)
        done.append(rel)

    ok = not errors
    summary = f"{len(done)} package(s) checked out" + ("" if ok else f", {len(errors)} failed")
    warning = None
    if local_only and use_lfs:
        warning = ("No LFS lock server (no git remote): files were made writable locally only; "
                   "nothing stops another clone from editing them.")
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors, files=done, warning=warning)
