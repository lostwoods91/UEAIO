"""costs: usage from Claude Code transcripts (each message id once), list-price estimates, task_times costs."""

import json

import pytest

from ueaio_tools.profile import load
from ueaio_tools.tools import costs, timing


def msg(mid, model, inp=0, w5=0, w1h=0, read=0, out=0):
    return {"type": "assistant", "message": {"id": mid, "model": model, "usage": {
        "input_tokens": inp, "cache_creation_input_tokens": w5 + w1h, "cache_read_input_tokens": read,
        "output_tokens": out, "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1h}}}}


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_usage_counts_each_message_once_and_splits_cache_writes(tmp_path):
    t = tmp_path / "a.jsonl"
    write(t, [
        msg("m1", "claude-sonnet-5-5", inp=10, w5=1000, out=50),
        msg("m1", "claude-sonnet-5-5", inp=10, w5=1000, out=50),        # same message, second content block
        msg("m2", "claude-sonnet-5-5", w1h=200, read=5000, out=100),
        msg("m3", "claude-opus-5-5", inp=1_000_000),
        {"type": "user", "message": {"content": "x"}}, "not json",
        msg("m4", "<synthetic>", inp=99),
    ])
    u = costs.transcript_usage(t)
    assert u["claude-sonnet-5-5"] == {"input": 10, "cache_write_5m": 1000, "cache_write_1h": 200,
                                      "cache_read": 5000, "output": 150}
    assert set(u) == {"claude-sonnet-5-5", "claude-opus-5-5"}
    usd, unpriced = costs.cost(u)
    sonnet = (10 * 2 + 1000 * 2 * 1.25 + 200 * 2 * 2 + 5000 * 0.10 + 150 * 10) / 1e6
    assert usd == pytest.approx(round(sonnet + 4.0, 4)) and unpriced == []
    assert costs.transcript_usage(tmp_path / "missing.jsonl") == {}


def test_unpriced_models_are_reported(tmp_path):
    t = tmp_path / "b.jsonl"
    write(t, [msg("m1", "claude-future-9", inp=10), msg("m2", "claude-haiku-5-5", out=1_000_000)])
    usd, unpriced = costs.cost(costs.transcript_usage(t))
    assert usd == pytest.approx(0.5) and unpriced == ["claude-future-9"]
    assert costs.cost(costs.transcript_usage(tmp_path / "missing.jsonl")) == (0.0, [])


def test_subagent_transcript_path():
    assert costs.subagent_transcript("C:/p/proj/abc.jsonl", None, "a12") == "C:/p/proj/abc/subagents/agent-a12.jsonl"
    assert costs.subagent_transcript(None, None, "a12") is None


def test_task_times_reports_costs(tmp_path):
    root = tmp_path / "Game"
    (root / ".ueaio").mkdir(parents=True)
    (root / "Game.uproject").write_text("{}", encoding="utf-8")
    (root / ".ueaio" / "project.json").write_text(json.dumps(
        {"schemaVersion": 1, "name": "Game", "uproject": "Game.uproject", "engine": {"root": "C:/UE"}}), encoding="utf-8")
    profile = load(root)
    main, agent = tmp_path / "main.jsonl", tmp_path / "agent.jsonl"
    write(main, [msg("o1", "claude-opus-5-5", out=100_000)])          # $2.00
    write(agent, [msg("s1", "claude-sonnet-5-5", out=50_000)])        # $0.50
    write(root / ".ueaio" / "cache" / "task-times.jsonl", [
        {"event": "start", "tasks": ["T-091"], "agent": "gameplay-cpp", "t": 1000, "at": "a", "transcript": str(main)},
        {"event": "end", "task": "T-091", "agent": "gameplay-cpp", "status": "SUCCESS", "t": 1600, "at": "b",
         "transcript": str(agent)},
    ])
    r = timing.task_times(profile, ["T-091"])
    row = r["tasks"][0]
    assert row["cost_usd"] == pytest.approx(0.5) and row["dispatches"][0]["tokens"]["output"] == 50_000
    assert r["agents_cost_usd"] == pytest.approx(0.5)
    assert r["orchestrator"]["cost_usd"] == pytest.approx(2.0)
    assert "$0.50" in r["summary"] and "orchestrator session(s) $2.00" in r["summary"]
    assert r["prices_as_of"]
