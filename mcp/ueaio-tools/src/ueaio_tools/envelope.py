"""Result envelope shared by every ueaio-tools command (docs/05)."""

from __future__ import annotations

from typing import Any

OK = "ok"
FAILED = "failed"
LOCKED = "locked"
INVALID_PROFILE = "invalid_profile"

MAX_ERRORS = 25


def make(
    status: str,
    summary: str,
    *,
    errors: list[dict[str, Any]] | None = None,
    warnings_count: int = 0,
    artifacts: list[str] | None = None,
    duration_s: float | None = None,
    **extra: Any,
) -> dict[str, Any]:
    errors = errors or []
    result: dict[str, Any] = {
        "status": status,
        "summary": summary,
        "errors": errors[:MAX_ERRORS],
        "warnings_count": warnings_count,
        "artifacts": artifacts or [],
        "duration_s": round(duration_s, 1) if duration_s is not None else None,
    }
    if len(errors) > MAX_ERRORS:
        result["errors_truncated"] = len(errors) - MAX_ERRORS
    result.update({k: v for k, v in extra.items() if v is not None})
    return result


def error(file: str | None, line: int | None, code: str | None, message: str) -> dict[str, Any]:
    return {"file": file, "line": line, "code": code, "message": message.strip("\r\n").rstrip()}
