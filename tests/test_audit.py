"""Tests for SkillContext dispatch audit hook, hash-chained JSONL, redaction, and concurrency."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from skillware import SkillContext, verify_audit_log
from skillware.audit import (
    GENESIS_HASH,
    REDACTED,
    AuditDispatcher,
    AuditVerificationReport,
    iter_audit_events,
    verify_audit_log_detailed,
)


def test_zero_overhead_when_audit_disabled() -> None:
    ctx = SkillContext(skills=["optimization/prompt_rewriter"])
    assert ctx._audit is None
    res = ctx.execute(
        "optimization/prompt_rewriter",
        {"raw_text": "Summarize quarterly results", "compression_aggression": "low"},
    )
    assert isinstance(res, dict)


def test_on_dispatch_hook_success_and_error(tmp_path: Path) -> None:
    events: List[Dict[str, Any]] = []
    log_path = tmp_path / "audit" / "events.jsonl"

    ctx = SkillContext(
        skills=["optimization/prompt_rewriter"],
        on_dispatch=events.append,
        audit_log_path=log_path,
    )

    ctx.execute(
        "optimization/prompt_rewriter",
        {"raw_text": "Hello world", "compression_aggression": "low"},
        audit_meta={
            "trace_id": "trace-123",
            "model": "gpt-4o",
            "prompt_tokens": 1000,
            "completion_tokens": 500,
        },
    )

    with pytest.raises(FileNotFoundError):
        ctx.execute("nonexistent/skill", {"x": 1})

    assert len(events) == 2
    ok_ev, err_ev = events
    assert ok_ev["status"] == "ok"
    assert ok_ev["skill_id"] == "optimization/prompt_rewriter"
    assert ok_ev["trace_id"] == "trace-123"
    assert ok_ev["model"] == "gpt-4o"
    assert ok_ev["estimated_cost_usd"] == pytest.approx(0.0075)
    assert ok_ev["prev_hash"] == GENESIS_HASH
    assert len(ok_ev["event_hash"]) == 64

    assert err_ev["status"] == "error"
    assert err_ev["error_type"] == "FileNotFoundError"
    assert err_ev["prev_hash"] == ok_ev["event_hash"]
    assert verify_audit_log(log_path) is True


def test_verify_audit_log_detects_tampering(tmp_path: Path) -> None:
    log_path = tmp_path / "tamper.jsonl"
    ctx = SkillContext(
        skills=["optimization/prompt_rewriter"],
        audit_log_path=log_path,
    )
    for i in range(3):
        ctx.execute(
            "optimization/prompt_rewriter",
            {"raw_text": f"Prompt {i}", "compression_aggression": "low"},
        )
    assert verify_audit_log(log_path) is True

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3

    # Tamper with payload of line 1
    tampered = json.loads(lines[1])
    tampered["status"] = "error"
    tampered_path = tmp_path / "tampered_payload.jsonl"
    tampered_path.write_text(
        "\n".join([lines[0], json.dumps(tampered), lines[2]]) + "\n",
        encoding="utf-8",
    )
    assert verify_audit_log(tampered_path) is False

    # Delete middle line (breaks prev_hash chain)
    truncated_path = tmp_path / "truncated.jsonl"
    truncated_path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    assert verify_audit_log(truncated_path) is False


def test_append_continuity_across_context_restarts(tmp_path: Path) -> None:
    log_path = tmp_path / "restart.jsonl"
    ctx1 = SkillContext(
        skills=["optimization/prompt_rewriter"],
        audit_log_path=log_path,
    )
    ctx1.execute(
        "optimization/prompt_rewriter",
        {"raw_text": "First", "compression_aggression": "low"},
    )

    ctx2 = SkillContext(
        skills=["optimization/prompt_rewriter"],
        audit_log_path=log_path,
    )
    ctx2.execute(
        "optimization/prompt_rewriter",
        {"raw_text": "Second", "compression_aggression": "low"},
    )
    assert verify_audit_log(log_path) is True
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 2


def test_secret_and_pii_redaction(tmp_path: Path) -> None:
    events: List[Dict[str, Any]] = []
    ctx = SkillContext(
        skills=["optimization/prompt_rewriter"],
        on_dispatch=events.append,
        audit_log_path=tmp_path / "redact.jsonl",
    )
    ctx.execute(
        "optimization/prompt_rewriter",
        {
            "raw_text": "Use sk-proj-abcdefghijklmnopqrstuvwxyz123456 and Bearer my_secret_jwt_token",
            "compression_aggression": "low",
            "api_key": "super-secret-key",
            "nested": {
                "authorization": "Basic abc",
                "items": [{"token": "ghp_1234567890abcdef1234"}],
            },
        },
    )
    args = events[0]["args"]
    assert args["api_key"] == REDACTED
    assert args["nested"]["authorization"] == REDACTED
    assert args["nested"]["items"][0]["token"] == REDACTED
    assert "sk-proj-" not in args["raw_text"]
    assert "my_secret_jwt_token" not in args["raw_text"]


def test_tax_and_legal_pii_redaction_in_audit_log(tmp_path: Path) -> None:
    events: List[Dict[str, Any]] = []
    log_path = tmp_path / "pii_audit.jsonl"
    ctx = SkillContext(
        skills=["optimization/prompt_rewriter"],
        on_dispatch=events.append,
        audit_log_path=log_path,
    )
    ctx.execute(
        "optimization/prompt_rewriter",
        {
            "raw_text": "test",
            "compression_aggression": "low",
            "values": {
                "ssn_part1": "123",
                "foreign_tin": "DE987654321",
                "us_ein": "12-3456789",
                "date_of_birth": "1990-05-15",
                "gr_afm": "094123456",
            },
        },
    )
    vals = events[0]["args"]["values"]
    for key in ("ssn_part1", "foreign_tin", "us_ein", "date_of_birth", "gr_afm"):
        assert vals[key] == REDACTED
    raw_log = log_path.read_text(encoding="utf-8")
    assert "DE987654321" not in raw_log
    assert "12-3456789" not in raw_log
    assert verify_audit_log(log_path) is True


@pytest.mark.asyncio
async def test_concurrent_async_and_threaded_stress(tmp_path: Path) -> None:
    log_path = tmp_path / "stress.jsonl"
    ctx = SkillContext(
        skills=["optimization/prompt_rewriter"],
        audit_log_path=log_path,
    )

    async def _run_async(i: int) -> Any:
        return await ctx.aexecute(
            "optimization/prompt_rewriter",
            {"raw_text": f"Async {i}", "compression_aggression": "low"},
        )

    await asyncio.gather(*[_run_async(i) for i in range(30)])

    def _run_sync(i: int) -> Any:
        return ctx.execute(
            "optimization/prompt_rewriter",
            {"raw_text": f"Sync {i}", "compression_aggression": "low"},
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_run_sync, range(20)))

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 50
    assert verify_audit_log(log_path) is True


@pytest.mark.asyncio
async def test_audit_logs_canonical_skill_id_for_sanitized_tool_dispatch(
    tmp_path: Path,
) -> None:
    events: List[Dict[str, Any]] = []
    log_path = tmp_path / "sanitized_dispatch.jsonl"
    ctx = SkillContext(
        skills=["optimization/prompt_rewriter"],
        on_dispatch=events.append,
        audit_log_path=log_path,
    )

    ctx.execute(
        "optimization_prompt_rewriter",
        {"raw_text": "Sync sanitized call", "compression_aggression": "low"},
        audit_meta={"trace_id": "t-sync"},
    )
    await ctx.aexecute(
        "optimization_prompt_rewriter",
        {"raw_text": "Async sanitized call", "compression_aggression": "low"},
        audit_meta={"trace_id": "t-async"},
    )

    assert len(events) == 2
    assert all(ev["skill_id"] == "optimization/prompt_rewriter" for ev in events)
    assert all(ev["status"] == "ok" for ev in events)
    assert verify_audit_log(log_path) is True


# --- verify_audit_log_detailed / iter_audit_events (#523) ---


def _write_chain(path: Path, count: int = 3) -> List[bytes]:
    dispatcher = AuditDispatcher(audit_log_path=path)
    for i in range(count):
        dispatcher.emit(
            skill_id="optimization/prompt_rewriter",
            params={"raw_text": f"Prompt {i}"},
            status="ok",
            duration_ms=1.0 + i,
            context_mode="brief",
        )
    return path.read_bytes().splitlines(keepends=True)


def _json_line(record: Dict[str, Any]) -> bytes:
    return json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n"


def test_verify_detailed_valid_empty_and_blank_lines(tmp_path: Path) -> None:
    log_path = tmp_path / "ok.jsonl"
    lines = _write_chain(log_path)
    report = verify_audit_log_detailed(log_path)
    assert isinstance(report, AuditVerificationReport)
    assert report.valid is True and report.error is None
    assert (report.total_events, report.verified_events) == (3, 3)
    assert report.tail_hash == json.loads(lines[-1])["event_hash"]
    assert report.to_dict()["error"] is None

    empty = tmp_path / "empty.jsonl"
    empty.write_bytes(b"")
    report = verify_audit_log_detailed(empty)
    assert report.valid is True
    assert (report.total_events, report.tail_hash) == (0, GENESIS_HASH)
    assert verify_audit_log(empty) is True

    spaced = tmp_path / "spaced.jsonl"
    spaced.write_bytes(b"\n" + lines[0] + b"\n  \n" + lines[1] + lines[2])
    assert verify_audit_log_detailed(spaced).valid is True


def _tampered(lines: List[bytes], case: str) -> bytes:
    second = json.loads(lines[1])
    if case == "invalid_json":  # a crash mid-write leaves half a line
        return lines[0] + lines[1] + lines[2][:40]
    if case == "not_object":
        return lines[0] + b"[1, 2]\n" + lines[2]
    if case == "missing_hashes":
        del second["event_hash"]
        return lines[0] + _json_line(second) + lines[2]
    if case == "deleted_line":
        return lines[0] + lines[2]
    if case == "edited_line":
        second["status"] = "error"
        return lines[0] + _json_line(second) + lines[2]
    if case == "invalid_utf8":
        return lines[0] + lines[1].replace(b"Prompt 1", b"Prompt \xff") + lines[2]
    if case == "non_ascii_prev_hash":
        second["prev_hash"] = "\u00e9" * 64
        return lines[0] + _json_line(second) + lines[2]
    if case == "non_ascii_event_hash":
        second["event_hash"] = "\u00e9" * 64
        return lines[0] + _json_line(second) + lines[2]
    raise AssertionError(case)


@pytest.mark.parametrize(
    "case, line_number, reason, total",
    [
        ("invalid_json", 3, "invalid_json", 3),
        ("not_object", 2, "not_object", 3),
        ("missing_hashes", 2, "missing_hashes", 3),
        ("deleted_line", 2, "prev_hash_mismatch", 2),
        ("edited_line", 2, "event_hash_mismatch", 3),
        ("invalid_utf8", 2, "invalid_utf8", 3),
        ("non_ascii_prev_hash", 2, "prev_hash_mismatch", 3),
        ("non_ascii_event_hash", 2, "event_hash_mismatch", 3),
    ],
)
def test_verify_detailed_names_the_line_and_reason(
    tmp_path: Path, case: str, line_number: int, reason: str, total: int
) -> None:
    lines = _write_chain(tmp_path / "source.jsonl")
    log_path = tmp_path / f"{case}.jsonl"
    log_path.write_bytes(_tampered(lines, case))

    report = verify_audit_log_detailed(log_path)
    assert report.valid is False
    assert report.error is not None
    assert (report.error.line_number, report.error.reason) == (line_number, reason)
    assert report.error.message
    assert report.total_events == total
    assert report.verified_events == line_number - 1
    assert report.tail_hash == (
        json.loads(lines[line_number - 2])["event_hash"]
        if line_number > 1
        else GENESIS_HASH
    )
    # The bool wrapper says False instead of raising (UnicodeDecodeError, TypeError).
    assert verify_audit_log(log_path) is False


def test_verify_detailed_mismatch_carries_both_hashes(tmp_path: Path) -> None:
    lines = _write_chain(tmp_path / "source.jsonl")
    deleted = tmp_path / "deleted.jsonl"
    deleted.write_bytes(_tampered(lines, "deleted_line"))
    error = verify_audit_log_detailed(deleted).error
    assert error is not None
    assert error.expected_hash == json.loads(lines[0])["event_hash"]
    assert error.actual_hash == json.loads(lines[2])["prev_hash"]

    edited = tmp_path / "edited.jsonl"
    edited.write_bytes(_tampered(lines, "edited_line"))
    error = verify_audit_log_detailed(edited).error
    assert error is not None
    assert error.actual_hash == json.loads(lines[1])["event_hash"]
    assert error.expected_hash != error.actual_hash


def test_verify_detailed_line_numbers_count_blank_lines(tmp_path: Path) -> None:
    lines = _write_chain(tmp_path / "source.jsonl")
    log_path = tmp_path / "blank_then_edit.jsonl"
    log_path.write_bytes(b"\n" + lines[0] + b"\n" + b"[1]\n" + lines[2])
    error = verify_audit_log_detailed(log_path).error
    assert error is not None
    assert (error.line_number, error.reason) == (4, "not_object")


def test_cut_tail_lines_verify_but_change_the_tail_hash(tmp_path: Path) -> None:
    """Hash chaining alone cannot see lines cut from the end; an outside tail_hash can."""
    log_path = tmp_path / "audit.jsonl"
    lines = _write_chain(log_path)
    anchor = verify_audit_log_detailed(log_path).tail_hash

    log_path.write_bytes(b"".join(lines[:2]))
    report = verify_audit_log_detailed(log_path)
    assert report.valid is True
    assert report.tail_hash != anchor


def test_verify_detailed_and_iter_events_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        verify_audit_log_detailed(tmp_path / "missing.jsonl")
    with pytest.raises(FileNotFoundError):
        list(iter_audit_events(tmp_path / "missing.jsonl"))
    with pytest.raises(FileNotFoundError):
        verify_audit_log(tmp_path / "missing.jsonl")


def test_iter_audit_events_streams_records_and_bad_lines(tmp_path: Path) -> None:
    lines = _write_chain(tmp_path / "source.jsonl")
    log_path = tmp_path / "mixed.jsonl"
    log_path.write_bytes(lines[0] + b"\n" + b"{oops\n" + b"\xff\n" + b"7\n" + lines[2])
    seen = [
        (n, record["args"]["raw_text"] if record else None, reason)
        for n, record, reason in iter_audit_events(log_path)
    ]
    assert seen == [
        (1, "Prompt 0", None),
        (3, None, "invalid_json"),
        (4, None, "invalid_utf8"),
        (5, None, "not_object"),
        (6, "Prompt 2", None),
    ]
