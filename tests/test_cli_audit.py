# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""Tests for skillware.cli_audit and the detailed audit verifier (Issue #523)."""

from __future__ import annotations

import json
import sys
from io import StringIO
from pathlib import Path
from typing import Any, Callable, List

import pytest
from rich.console import Console

from skillware import cli
from skillware.audit import (
    GENESIS_HASH,
    AuditDispatcher,
    verify_audit_log,
    verify_audit_log_detailed,
)
from skillware.cli_audit import cmd_audit_inspect, cmd_audit_summary, cmd_audit_verify
from skillware.cli_theme import THEMES


@pytest.fixture
def log(tmp_path: Path) -> Path:
    """Four events: two skills, one error, one with token counts."""
    path = tmp_path / "audit.jsonl"
    dispatcher = AuditDispatcher(audit_log_path=path)
    common = {"context_mode": "brief", "duration_ms": 10.0}
    dispatcher.emit(
        skill_id="defi/evm_tx_handler",
        params={"action": "send", "intent": {"to": "0xabc"}, "api_key": "hidden"},
        status="ok",
        audit_meta={
            "trace_id": "t-1",
            "model": "gpt-4o",
            "prompt_tokens": 1000,
            "completion_tokens": 500,
        },
        **common,
    )
    dispatcher.emit(
        skill_id="defi/evm_tx_handler",
        params={"action": "send"},
        status="error",
        error=ValueError("no [bold] gas"),
        audit_meta={"trace_id": "t-2"},
        **{**common, "duration_ms": 30.0},
    )
    for number in (3, 4):
        dispatcher.emit(
            skill_id="office/gmail_handler",
            params={"action": "read", "note": "x" * 200},
            status="ok",
            audit_meta={"trace_id": f"t-{number}"},
            **common,
        )
    return path


def _edit(path: Path, change: Callable[[List[bytes]], Any]) -> None:
    lines = path.read_bytes().splitlines()
    change(lines)
    path.write_bytes(b"\n".join(lines) + b"\n")


def _replace(index: int, line: bytes) -> Callable[[List[bytes]], Any]:
    return lambda lines: lines.__setitem__(index, line)


def _run(monkeypatch: pytest.MonkeyPatch, *args: Any) -> int:
    monkeypatch.setattr(sys, "argv", ["skillware", "audit", *map(str, args)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    return int(exc.value.code or 0)


def _console(width: int = 100) -> Console:
    return Console(file=StringIO(), width=width, force_terminal=False)


def test_detailed_report_on_a_valid_and_an_empty_log(log: Path, tmp_path: Path) -> None:
    report = verify_audit_log_detailed(log)
    last = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert (report.valid, report.total_events, report.verified_events) == (True, 4, 4)
    assert report.tail_hash == last["event_hash"]
    assert report.error is None

    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n\n", encoding="utf-8")
    report = verify_audit_log_detailed(empty)
    assert (report.valid, report.total_events, report.tail_hash) == (
        True,
        0,
        GENESIS_HASH,
    )
    with pytest.raises(FileNotFoundError):
        verify_audit_log_detailed(tmp_path / "missing.jsonl")


@pytest.mark.parametrize(
    ("change", "line_number", "reason"),
    [
        (lambda lines: lines.__setitem__(3, lines[3][:40]), 4, "invalid_json"),
        (_replace(1, b'{"a": "\xff"}'), 2, "invalid_json"),
        (_replace(1, b"[1]"), 2, "not_object"),
        (_replace(1, b"{}"), 2, "missing_hashes"),
        (
            _replace(1, '{"prev_hash": "é", "event_hash": "é"}'.encode()),
            2,
            "prev_hash_mismatch",
        ),
        (lambda lines: lines.pop(1), 2, "prev_hash_mismatch"),
        (lambda lines: lines.insert(1, b""), 0, ""),
        (
            lambda lines: lines.__setitem__(1, lines[1].replace(b"30.0", b"31.0")),
            2,
            "event_hash_mismatch",
        ),
    ],
    ids=[
        "cut_off",
        "not_utf8",
        "not_object",
        "no_hashes",
        "non_ascii_hash",
        "removed_line",
        "blank_line_is_fine",
        "changed",
    ],
)
def test_detailed_report_names_the_line_and_the_reason(
    log: Path, change: Callable[[List[bytes]], Any], line_number: int, reason: str
) -> None:
    _edit(log, change)
    report = verify_audit_log_detailed(log)
    assert verify_audit_log(log) is report.valid is (not reason)
    if reason:
        assert report.error is not None
        assert (report.error.line_number, report.error.reason) == (line_number, reason)
        assert report.verified_events == line_number - 1


def test_verify_exit_codes(
    log: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    before = log.read_bytes()
    assert _run(monkeypatch, "verify", log) == 0
    assert "VERIFIED" in capsys.readouterr().out
    assert log.read_bytes() == before

    assert _run(monkeypatch, "verify", tmp_path / "missing.jsonl", "--json") == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "not found" in captured.err
    assert _run(monkeypatch, "verify", tmp_path) == 2
    assert _run(monkeypatch) == 2
    capsys.readouterr()

    _edit(log, lambda lines: lines.pop(1))
    assert _run(monkeypatch, "verify", log, "--json") == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is False
    assert payload["error"]["line_number"] == 2
    assert payload["error"]["expected_hash"] != payload["error"]["actual_hash"]


@pytest.mark.parametrize(
    ("options", "lines"),
    [
        ([], [1, 2, 3, 4]),
        (["--skill", "defi/"], [1, 2]),
        (["--action", "read"], [3, 4]),
        (["--status", "error"], [2]),
        (["--trace-id", "t-3"], [3]),
        (["--tail", "1"], [4]),
        (["--limit", "2"], [1, 2]),
        (["--skill", "defi/", "--tail", "1"], [2]),
        (["--since", "2000-01-01"], [1, 2, 3, 4]),
        (["--since", "2999-01-01T00:00:00Z"], []),
        (["--until", "2000-01-01T00:00:00+02:00"], []),
    ],
)
def test_inspect_filters_still_verify_the_whole_file(
    log: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
    options: List[str],
    lines: List[int],
) -> None:
    assert _run(monkeypatch, "inspect", log, "--json", *options) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [event["line_number"] for event in payload["events"]] == lines
    assert payload["total_events"] == 4
    assert payload["verification"]["valid"] is True


def test_inspect_rejects_bad_arguments(
    log: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    assert _run(monkeypatch, "inspect", log, "--since", "yesterday") == 2
    assert "--since" in capsys.readouterr().err
    assert _run(monkeypatch, "inspect", log, "--tail", "0") == 2


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_inspect_cards(log: Path, monkeypatch: pytest.MonkeyPatch, theme: str) -> None:
    monkeypatch.setattr("skillware.cli_audit.active_theme", lambda: THEMES[theme])
    console = _console(width=60)
    assert cmd_audit_inspect(log, console=console) == 0
    out = console.file.getvalue()
    assert "VERIFIED" in out
    assert '"to": "0xabc"' in out
    assert "[REDACTED]" in out
    assert "no [bold] gas" in out
    assert max(len(line) for line in out.splitlines()) <= 60


def test_inspect_table_and_raw_hashes(log: Path) -> None:
    console = _console(width=200)
    assert cmd_audit_inspect(log, table=True, console=console) == 0
    assert "Args preview" in console.file.getvalue()

    tail_hash = verify_audit_log_detailed(log).tail_hash
    for raw_hashes in (False, True):
        console = _console(width=200)
        cmd_audit_inspect(log, raw_hashes=raw_hashes, console=console)
        assert (tail_hash in console.file.getvalue()) is raw_hashes


def test_inspect_shows_good_events_before_a_cut_off_line(log: Path) -> None:
    _edit(log, lambda lines: lines.__setitem__(3, lines[3][:40]))
    console = _console()
    assert cmd_audit_inspect(log, console=console) == 1
    out = console.file.getvalue()
    assert "#3 office/gmail_handler" in out
    assert "Line 4: invalid_json" in out
    console = _console()
    assert cmd_audit_inspect(log, verify=False, console=console) == 0
    assert "SKIPPED" in console.file.getvalue()


def test_inspect_says_when_it_stops_early(
    log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("skillware.cli_audit.DEFAULT_CARD_LIMIT", 2)
    console = _console()
    cmd_audit_inspect(log, console=console)
    assert "Showing 2 of 4 matching events." in console.file.getvalue()


def test_summary_totals(
    log: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    assert _run(monkeypatch, "summary", log, "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    defi, office = payload["groups"]
    assert (defi["skill_id"], defi["calls"], defi["errors"]) == (
        "defi/evm_tx_handler",
        2,
        1,
    )
    assert (defi["avg_duration_ms"], defi["max_duration_ms"]) == (20.0, 30.0)
    assert defi["estimated_cost_usd"] == pytest.approx(0.0075)
    assert office["estimated_cost_usd"] is None
    assert payload["totals"]["calls"] == 4

    console = _console(width=160)
    assert cmd_audit_summary(log, console=console) == 0
    assert "Total" in console.file.getvalue()


def test_empty_log_says_so(tmp_path: Path) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.touch()
    for command in (cmd_audit_verify, cmd_audit_inspect, cmd_audit_summary):
        console = _console()
        assert command(empty, console=console) == 0
        assert "0 events (empty audit log)" in console.file.getvalue()
