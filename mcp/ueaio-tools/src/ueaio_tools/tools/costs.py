"""Token usage and estimated cost from Claude Code transcripts (JSONL), priced from templates/model-prices.json.

Each assistant message in a transcript carries `message.usage` (input, cache writes split by 5-minute and
1-hour TTL, cache reads, output) and `message.model`. A message with several content blocks is written as
several lines with the same `message.id`; each id is counted once. Costs are estimates at list prices.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..profile import plugin_root

FIELDS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")


@lru_cache(maxsize=1)
def prices() -> dict[str, Any]:
    path = plugin_root() / "templates" / "model-prices.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"models": {}}


def transcript_usage(path: str | Path | None) -> dict[str, dict[str, int]]:
    """Tokens per model in one transcript file; {} when it is missing or unreadable."""
    if not path:
        return {}
    p = Path(path)
    if not p.is_file():
        return {}
    seen: set[str] = set()
    per_model: dict[str, dict[str, int]] = {}
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("type") != "assistant":
            continue
        msg = e.get("message") or {}
        usage = msg.get("usage")
        mid = msg.get("id") or e.get("requestId")
        if not isinstance(usage, dict) or not mid or mid in seen:
            continue
        seen.add(mid)
        model = msg.get("model") or "unknown"
        if model == "<synthetic>":
            continue
        cc = usage.get("cache_creation") or {}
        write_1h = int(cc.get("ephemeral_1h_input_tokens") or 0)
        write_total = int(usage.get("cache_creation_input_tokens") or 0)
        row = per_model.setdefault(model, dict.fromkeys(FIELDS, 0))
        row["input"] += int(usage.get("input_tokens") or 0)
        row["cache_write_1h"] += write_1h
        row["cache_write_5m"] += max(0, write_total - write_1h)
        row["cache_read"] += int(usage.get("cache_read_input_tokens") or 0)
        row["output"] += int(usage.get("output_tokens") or 0)
    return per_model


def add(a: dict[str, dict[str, int]], b: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    out = {m: dict(r) for m, r in a.items()}
    for m, r in b.items():
        row = out.setdefault(m, dict.fromkeys(FIELDS, 0))
        for k in FIELDS:
            row[k] += r.get(k, 0)
    return out


def cost(usage: dict[str, dict[str, int]]) -> tuple[float | None, list[str]]:
    """Estimated USD and the models without a price (their tokens aren't counted)."""
    table = prices()
    models = table.get("models", {})
    w = table.get("cacheWriteMultiplier", {"5m": 1.25, "1h": 2.0})
    read_mult = table.get("cacheReadMultiplier", 0.1)
    total, unpriced = 0.0, []
    for model, r in usage.items():
        p = models.get(model)
        if p is None:
            unpriced.append(model)
            continue
        inp, out = p["input"], p["output"]
        read = p.get("cacheRead", inp * read_mult)
        total += (r["input"] * inp + r["cache_write_5m"] * inp * w["5m"] + r["cache_write_1h"] * inp * w["1h"]
                  + r["cache_read"] * read + r["output"] * out) / 1_000_000
    if usage and len(unpriced) == len(usage):
        return None, unpriced
    return round(total, 4), unpriced


def tokens(usage: dict[str, dict[str, int]]) -> dict[str, int]:
    """Totals across models (for short summaries)."""
    out = dict.fromkeys(FIELDS, 0)
    for r in usage.values():
        for k in FIELDS:
            out[k] += r.get(k, 0)
    return out


def subagent_transcript(transcript_path: str | None, session_id: str | None, agent_id: str | None) -> str | None:
    """Where Claude Code keeps a subagent's transcript: <project dir>/<session id>/subagents/agent-<id>.jsonl."""
    if not (transcript_path and agent_id):
        return None
    main = Path(transcript_path)
    session = session_id or main.stem
    return (main.parent / session / "subagents" / f"agent-{agent_id}.jsonl").as_posix()
