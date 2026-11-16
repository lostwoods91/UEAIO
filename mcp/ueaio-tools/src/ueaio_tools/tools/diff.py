"""git_diff: write the project's uncommitted changes as one unified diff, for the diff review (docs/03).

Tracked changes come from `git diff <base>`; new (untracked, not ignored) files are added as
`/dev/null -> file` diffs, without touching the index. The reports folder is left out by default:
it holds the request's records, not the change under review. Binary files (content) show as
"Binary files differ", so the reviewer sees they changed.
"""

from __future__ import annotations

import re
import subprocess
from datetime import date
from typing import Any

from .. import envelope
from ..profile import Profile

SLUG = re.compile(r"[^A-Za-z0-9._-]+")


def _git(profile: Profile, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=profile.root, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=False)


def git_diff(profile: Profile, slug: str, base: str = "HEAD", paths: list[str] | None = None,
             include_reports: bool = False) -> dict[str, Any]:
    """Write Reports/reviews/<date>-<slug>.diff and return the changed files with line counts."""
    slug = SLUG.sub("-", slug).strip("-")
    if not slug:
        return envelope.make(envelope.FAILED, "Pass a slug for the request, e.g. 'death-respawn'.")
    if _git(profile, "rev-parse", "--verify", "--quiet", base).returncode != 0:
        return envelope.make(envelope.FAILED, f"'{base}' is not a commit in this repository.")

    reports = profile.rel(profile.reports_dir).rstrip("/")
    spec = list(paths or ["."])
    if not include_reports:
        spec.append(f":(exclude){reports}/**")

    tracked = _git(profile, "diff", "--no-color", "--no-ext-diff", "--no-renames", base, "--", *spec)
    if tracked.returncode != 0:
        return envelope.make(envelope.FAILED, "git diff failed",
                             errors=[envelope.error(None, None, "GIT", tracked.stderr)])
    kinds = {"A": "added", "D": "deleted", "M": "modified", "T": "modified"}
    status_of: dict[str, str] = {}
    for line in _git(profile, "diff", "--name-status", "--no-renames", base, "--", *spec).stdout.splitlines():
        code, _, name = line.partition("\t")
        status_of[name] = kinds.get(code[:1], code)
    stats: list[dict[str, Any]] = []
    for line in _git(profile, "diff", "--numstat", "--no-renames", base, "--", *spec).stdout.splitlines():
        added, removed, name = line.split("\t", 2)
        stats.append({"file": name, "status": status_of.get(name, "modified"),
                      "added": None if added == "-" else int(added),
                      "removed": None if removed == "-" else int(removed)})

    parts = [tracked.stdout]
    untracked = _git(profile, "ls-files", "--others", "--exclude-standard", "--", *spec).stdout.splitlines()
    for name in untracked:
        # --no-index exits 1 when the files differ, which they always do here.
        new = _git(profile, "diff", "--no-color", "--no-index", "--", "/dev/null", name)
        parts.append(new.stdout)
        numstat = _git(profile, "diff", "--numstat", "--no-index", "--", "/dev/null", name).stdout.split("\t")
        added = numstat[0] if numstat and numstat[0] else "-"
        stats.append({"file": name, "status": "added", "added": None if added == "-" else int(added), "removed": 0})

    out = profile.reports_dir / "reviews" / f"{date.today().isoformat()}-{slug}.diff"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(p if p.endswith("\n") or not p else p + "\n" for p in parts)
    out.write_text(text, encoding="utf-8", newline="\n")

    if not stats:
        return envelope.make(envelope.OK, f"No changes against {base}", artifacts=[profile.rel(out)],
                             diff_path=profile.rel(out), files=[])
    lines = sum(1 for _ in text.splitlines())
    return envelope.make(envelope.OK, f"{len(stats)} changed files against {base} ({lines} diff lines)",
                         artifacts=[profile.rel(out)], diff_path=profile.rel(out), files=stats)
