"""log_excerpt(): filtered lines from a saved log, so agents never read whole logs."""

from __future__ import annotations

import re
from typing import Any

from .. import envelope, runner
from ..profile import Profile

HARD_MAX_LINES = 500


def log_excerpt(profile: Profile, log_path: str, pattern: str | None = None, max_lines: int = 200) -> dict[str, Any]:
    try:
        path = profile.resolve_in_project(log_path)
    except ValueError as exc:
        return envelope.make(envelope.FAILED, str(exc))
    if not path.is_file():
        return envelope.make(envelope.FAILED, f"Log not found: {log_path}")

    max_lines = max(1, min(max_lines, HARD_MAX_LINES))
    lines = runner.read_text(path).splitlines()
    if pattern:
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            return envelope.make(envelope.FAILED, f"Invalid regex: {exc}")
        matched = [f"{i + 1}: {l}" for i, l in enumerate(lines) if rx.search(l)]
        selected = matched[:max_lines]
        summary = f"{len(matched)} matching lines" + (f", first {len(selected)} shown" if len(matched) > len(selected) else "")
    else:
        start = max(0, len(lines) - max_lines)
        selected = [f"{i + 1}: {l}" for i, l in enumerate(lines[start:], start)]
        summary = f"Last {len(selected)} of {len(lines)} lines"
    return envelope.make(envelope.OK, summary, artifacts=[profile.rel(path)], lines=selected)
