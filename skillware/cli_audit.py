# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""Read-only `skillware audit` commands: inspect, verify, and summarize audit JSONL logs."""

from __future__ import annotations

import json
import sys
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from typing import (
    Any,
    Deque,
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    Optional,
    TextIO,
    Tuple,
    Union,
)

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from skillware.audit import (
    REDACTED,
    AuditVerificationReport,
    iter_audit_events,
    verify_audit_log_detailed,
)
from skillware.cli_theme import THEMES, active_theme

_DEFAULT_PALETTE = THEMES["pastel"]
TABLE_STYLE = _DEFAULT_PALETTE.heading_style
CATEGORY_STYLE = _DEFAULT_PALETTE.category_style
ID_STYLE = _DEFAULT_PALETTE.id_style
BORDER_STYLE = _DEFAULT_PALETTE.border_style
MENU_STYLE = _DEFAULT_PALETTE.menu_style
ERROR_STYLE = f"bold {_DEFAULT_PALETTE.error_color}"
REDACTED_STYLE = f"italic {_DEFAULT_PALETTE.error_color}"

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2

PathArg = Union[str, Path]
Event = Tuple[int, Dict[str, Any]]

# Fields shown in this order on an event card; anything else (future fields) follows them.
_CARD_FIELDS = (
    "skill_id",
    "action",
    "duration_ms",
    "context_mode",
    "trace_id",
    "span_id",
    "model",
    "prompt_tokens",
    "completion_tokens",
    "estimated_cost_usd",
)
_NOT_ON_CARD = {"timestamp", "status", "args", "prev_hash", "event_hash"}
_ERROR_FIELDS = ("error_type", "error_message")
_ARGS_PREVIEW_CHARS = 48


def _apply_active_theme() -> None:
    palette = active_theme()
    global TABLE_STYLE, CATEGORY_STYLE, ID_STYLE, BORDER_STYLE, MENU_STYLE
    global ERROR_STYLE, REDACTED_STYLE
    TABLE_STYLE = palette.heading_style
    CATEGORY_STYLE = palette.category_style
    ID_STYLE = palette.id_style
    BORDER_STYLE = palette.border_style
    MENU_STYLE = palette.menu_style
    ERROR_STYLE = f"bold {palette.error_color}"
    REDACTED_STYLE = f"italic {palette.error_color}"


def _write_json(payload: Mapping[str, Any], stdout: Optional[TextIO] = None) -> None:
    # Plain write, not Console.print: Rich wraps long lines, which breaks JSON parsers.
    stream = stdout if stdout is not None else sys.stdout
    stream.write(json.dumps(payload, indent=2, default=str) + "\n")


def _checked_path(path: PathArg, err: Console) -> Optional[Path]:
    log_path = Path(path)
    if not log_path.exists():
        err.print(Text(f"Audit log not found: {log_path}", style=ERROR_STYLE))
        return None
    if not log_path.is_file():
        err.print(Text(f"Not a file: {log_path}", style=ERROR_STYLE))
        return None
    return log_path


def _parse_when(value: str) -> datetime:
    """Parse an ISO-8601 timestamp; a trailing ``Z`` and naive values mean UTC."""
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _event_time(record: Mapping[str, Any]) -> Optional[datetime]:
    stamp = record.get("timestamp")
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        return _parse_when(stamp)
    except ValueError:
        return None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _fmt(value: Optional[float], places: int = 3) -> str:
    if value is None:
        return "-"
    text = f"{value:,.{places}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


@dataclass(frozen=True)
class _Filters:
    skill: Optional[str] = None
    action: Optional[str] = None
    status: Optional[str] = None
    trace_id: Optional[str] = None
    since: Optional[datetime] = None
    until: Optional[datetime] = None

    @property
    def active(self) -> bool:
        return any(
            value is not None
            for value in (
                self.skill,
                self.action,
                self.status,
                self.trace_id,
                self.since,
                self.until,
            )
        )

    def match(self, record: Mapping[str, Any]) -> bool:
        if self.skill is not None and self.skill not in str(record.get("skill_id", "")):
            return False
        if self.action is not None and record.get("action") != self.action:
            return False
        if self.status is not None and record.get("status") != self.status:
            return False
        if self.trace_id is not None and record.get("trace_id") != self.trace_id:
            return False
        if self.since is not None or self.until is not None:
            when = _event_time(record)
            if when is None:
                return False
            if self.since is not None and when < self.since:
                return False
            if self.until is not None and when > self.until:
                return False
        return True


class _Totals:
    """Running totals over audit events (constant memory)."""

    def __init__(self) -> None:
        self.calls = 0
        self.ok = 0
        self.errors = 0
        self.duration_sum = 0.0
        self.duration_count = 0
        self.duration_max: Optional[float] = None
        self.prompt_tokens: Optional[int] = None
        self.completion_tokens: Optional[int] = None
        self.cost_usd: Optional[float] = None
        self.first: Optional[Tuple[datetime, str]] = None
        self.last: Optional[Tuple[datetime, str]] = None

    def add(self, record: Mapping[str, Any]) -> None:
        self.calls += 1
        status = record.get("status")
        if status == "ok":
            self.ok += 1
        elif status == "error":
            self.errors += 1
        duration = _number(record.get("duration_ms"))
        if duration is not None:
            self.duration_sum += duration
            self.duration_count += 1
            if self.duration_max is None or duration > self.duration_max:
                self.duration_max = duration
        prompt = _number(record.get("prompt_tokens"))
        if prompt is not None:
            self.prompt_tokens = (self.prompt_tokens or 0) + int(prompt)
        completion = _number(record.get("completion_tokens"))
        if completion is not None:
            self.completion_tokens = (self.completion_tokens or 0) + int(completion)
        cost = _number(record.get("estimated_cost_usd"))
        if cost is not None:
            self.cost_usd = (self.cost_usd or 0.0) + cost
        when = _event_time(record)
        if when is not None:
            stamp = str(record.get("timestamp"))
            if self.first is None or when < self.first[0]:
                self.first = (when, stamp)
            if self.last is None or when > self.last[0]:
                self.last = (when, stamp)

    @property
    def avg_duration_ms(self) -> Optional[float]:
        if not self.duration_count:
            return None
        return self.duration_sum / self.duration_count

    def to_dict(self) -> Dict[str, Any]:
        return {
            "calls": self.calls,
            "ok": self.ok,
            "errors": self.errors,
            "total_duration_ms": round(self.duration_sum, 3),
            "avg_duration_ms": (
                round(self.avg_duration_ms, 3)
                if self.avg_duration_ms is not None
                else None
            ),
            "max_duration_ms": self.duration_max,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "estimated_cost_usd": (
                round(self.cost_usd, 8) if self.cost_usd is not None else None
            ),
        }


def _verification_json(report: Optional[AuditVerificationReport]) -> Dict[str, Any]:
    if report is None:
        return {"status": "skipped"}
    status = "verified" if report.valid else "tampered"
    return {"status": status, **report.to_dict()}


def _chain_text(report: Optional[AuditVerificationReport]) -> Text:
    if report is None:
        return Text("SKIPPED (--no-verify)", style="dim")
    if report.valid:
        return Text("VERIFIED", style=ID_STYLE)
    error = report.error
    assert error is not None
    return Text(
        f"TAMPERED (line {error.line_number}: {error.reason})", style=ERROR_STYLE
    )


def _short_hash(value: Any, raw: bool) -> str:
    text = str(value) if value is not None else "-"
    if raw or len(text) <= 16:
        return text
    return f"{text[:8]}...{text[-5:]}"


def _scalar_text(value: Any, indent: str = "") -> Text:
    if isinstance(value, str):
        if not value:
            return Text('""', style="dim")
        text = Text(value.replace("\n", "\n" + indent))
        text.highlight_words([REDACTED], style=REDACTED_STYLE)
        return text
    return Text(json.dumps(value, ensure_ascii=False, default=str))


def _append_item(text: Text, item: Any, depth: int) -> None:
    if isinstance(item, Mapping) and item:
        text.append("\n")
        _append_mapping(text, item, depth + 1)
    elif isinstance(item, list) and item:
        text.append("\n")
        _append_list(text, item, depth + 1)
    else:
        text.append(" ")
        text.append_text(_scalar_text(item, "  " * (depth + 1)))
        text.append("\n")


def _append_mapping(text: Text, mapping: Mapping[str, Any], depth: int) -> None:
    for key, item in mapping.items():
        text.append("  " * depth)
        text.append(f"{key}:", style=CATEGORY_STYLE)
        _append_item(text, item, depth)


def _append_list(text: Text, items: List[Any], depth: int) -> None:
    for item in items:
        text.append("  " * depth)
        text.append("-", style=CATEGORY_STYLE)
        _append_item(text, item, depth)


def _args_text(value: Any) -> Text:
    """Nested ``args`` as an indented key/value tree, ``[REDACTED]`` set apart."""
    text = Text(overflow="fold")
    if isinstance(value, Mapping) and value:
        _append_mapping(text, value, 0)
    elif isinstance(value, list) and value:
        _append_list(text, value, 0)
    else:
        text.append_text(_scalar_text(value))
    text.rstrip()
    return text


def _event_card(line_number: int, record: Mapping[str, Any], raw_hashes: bool) -> Panel:
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style=MENU_STYLE, no_wrap=True)
    grid.add_column(overflow="fold")
    status = str(record.get("status", "-"))
    grid.add_row(
        "status", Text(status, style=ERROR_STYLE if status == "error" else ID_STYLE)
    )
    for key in _CARD_FIELDS:
        if key in record:
            grid.add_row(key, _scalar_text(record[key]))
    for key in _ERROR_FIELDS:
        if key in record:
            grid.add_row(key, Text(str(record[key]), style=ERROR_STYLE))
    for key, value in record.items():
        if (
            key not in _NOT_ON_CARD
            and key not in _CARD_FIELDS
            and key not in _ERROR_FIELDS
        ):
            grid.add_row(key, _args_text(value))
    if "args" in record:
        grid.add_row("args", _args_text(record["args"]))
    hashes = (
        f"{_short_hash(record.get('prev_hash'), raw_hashes)} -> "
        f"{_short_hash(record.get('event_hash'), raw_hashes)}"
    )
    grid.add_row("hash", Text(hashes, style="dim", overflow="fold"))
    title = Text(f"#{line_number}  {record.get('timestamp', '-')}", style=TABLE_STYLE)
    return Panel(
        grid,
        title=title,
        title_align="left",
        border_style=BORDER_STYLE,
        box=box.ROUNDED,
    )


def _args_preview(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) > _ARGS_PREVIEW_CHARS:
        return text[: _ARGS_PREVIEW_CHARS - 3] + "..."
    return text


def _events_table(events: Iterable[Event]) -> Table:
    table = Table(
        box=box.SIMPLE_HEAD,
        border_style=BORDER_STYLE,
        header_style=TABLE_STYLE,
    )
    # One row per event. On a narrow terminal the skill and args columns give way
    # first; numbers, status and time are never cut.
    table.add_column("#", justify="right", no_wrap=True)
    table.add_column("Time (UTC)", no_wrap=True)
    table.add_column("Skill", overflow="fold")
    table.add_column("Action", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("ms", justify="right", no_wrap=True)
    table.add_column("Trace", no_wrap=True)
    table.add_column("Args preview")
    for line_number, record in events:
        status = str(record.get("status", "-"))
        when = _event_time(record)
        stamp = (
            when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            if when is not None
            else str(record.get("timestamp", "-"))
        )
        table.add_row(
            str(line_number),
            stamp,
            Text(str(record.get("skill_id", "-")), style=ID_STYLE),
            str(record.get("action", "-")),
            Text(status, style=ERROR_STYLE if status == "error" else ID_STYLE),
            _fmt(_number(record.get("duration_ms"))),
            str(record.get("trace_id", "-"))[:12],
            Text(
                _args_preview(record.get("args", {})),
                no_wrap=True,
                overflow="ellipsis",
            ),
        )
    return table


def _header_panel(
    log_path: Path,
    report: Optional[AuditVerificationReport],
    total_events: int,
    totals: _Totals,
    filtered: bool,
) -> Panel:
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style=MENU_STYLE, no_wrap=True)
    grid.add_column(overflow="fold")
    grid.add_row("file", str(log_path))
    events = f"{total_events}"
    if filtered:
        events += f" ({totals.calls} match the filters)"
    grid.add_row("events", events)
    grid.add_row("chain", _chain_text(report))
    if totals.first is not None and totals.last is not None:
        grid.add_row("time range (UTC)", f"{totals.first[1]} -> {totals.last[1]}")
    grid.add_row("status", f"{totals.ok} ok, {totals.errors} error")
    grid.add_row("duration_ms", _fmt(totals.duration_sum))
    if totals.cost_usd is not None:
        grid.add_row("estimated_cost_usd", _fmt(totals.cost_usd, 8))
    return Panel(
        grid,
        title=Text("skillware audit", style=TABLE_STYLE),
        title_align="left",
        border_style=BORDER_STYLE,
        box=box.ROUNDED,
    )


def _print_chain_failure(console: Console, report: AuditVerificationReport) -> None:
    error = report.error
    assert error is not None
    console.print(
        Text(
            f"Chain check failed at line {error.line_number} ({error.reason}): "
            f"{error.message}",
            style=ERROR_STYLE,
        )
    )
    if error.expected_hash is not None:
        console.print(f"  expected  {error.expected_hash}", style="dim")
        console.print(f"  actual    {error.actual_hash}", style="dim")


def _matching(log_path: Path, filters: _Filters) -> Iterator[Event]:
    for line_number, record, _reason in iter_audit_events(log_path):
        if record is not None and filters.match(record):
            yield line_number, record


def _usage_error(err: Console, message: str) -> int:
    err.print(Text(message, style=ERROR_STYLE))
    return EXIT_USAGE


def cmd_audit_verify(
    path: PathArg,
    *,
    as_json: bool = False,
    console: Optional[Console] = None,
    err_console: Optional[Console] = None,
    stdout: Optional[TextIO] = None,
) -> int:
    """Verify an audit log's hash chain. Exit 0 valid, 1 tampered or malformed, 2 unreadable."""
    _apply_active_theme()
    err = err_console or Console(stderr=True)
    log_path = _checked_path(path, err)
    if log_path is None:
        return EXIT_USAGE
    try:
        report = verify_audit_log_detailed(log_path)
    except OSError as exc:
        return _usage_error(err, f"Cannot read {log_path}: {exc}")

    if as_json:
        _write_json(report.to_dict(), stdout)
        return EXIT_OK if report.valid else EXIT_INVALID

    console = console or Console()
    if report.valid:
        if report.total_events == 0:
            detail = "0 events (empty audit log)"
        else:
            detail = f"{report.total_events} events"
        line = Text("VERIFIED", style=f"bold {ID_STYLE}")
        line.append(f"  {detail}", style=MENU_STYLE)
        console.print(line)
        console.print(f"  tail hash  {report.tail_hash}", style="dim")
        console.print(f"  file       {log_path}", style="dim")
        return EXIT_OK

    error = report.error
    assert error is not None
    line = Text("TAMPERED", style=ERROR_STYLE)
    line.append(f"  line {error.line_number}: {error.reason}", style=ERROR_STYLE)
    console.print(line)
    console.print(f"  {error.message}", style=MENU_STYLE)
    if error.expected_hash is not None:
        console.print(f"  expected   {error.expected_hash}", style="dim")
        console.print(f"  actual     {error.actual_hash}", style="dim")
    console.print(
        f"  verified   {report.verified_events} of {report.total_events} events "
        f"before line {error.line_number}",
        style="dim",
    )
    console.print(f"  file       {log_path}", style="dim")
    return EXIT_INVALID


def cmd_audit_inspect(
    path: PathArg,
    *,
    skill: Optional[str] = None,
    action: Optional[str] = None,
    status: Optional[str] = None,
    trace_id: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    tail: Optional[int] = None,
    limit: Optional[int] = None,
    table: bool = False,
    as_json: bool = False,
    verify: bool = True,
    raw_hashes: bool = False,
    console: Optional[Console] = None,
    err_console: Optional[Console] = None,
    stdout: Optional[TextIO] = None,
) -> int:
    """Readable view of audit events; the whole chain is verified unless ``verify`` is False."""
    _apply_active_theme()
    err = err_console or Console(stderr=True)
    log_path = _checked_path(path, err)
    if log_path is None:
        return EXIT_USAGE
    for flag, value in (("--tail", tail), ("--limit", limit)):
        if value is not None and value < 1:
            return _usage_error(err, f"{flag} must be 1 or more (got {value})")
    if status is not None and status not in ("ok", "error"):
        return _usage_error(err, f"--status must be ok or error (got {status!r})")
    try:
        when_from = _parse_when(since) if since else None
        when_to = _parse_when(until) if until else None
    except ValueError as exc:
        return _usage_error(err, f"Invalid --since/--until timestamp: {exc}")
    filters = _Filters(skill, action, status, trace_id, when_from, when_to)

    try:
        # Verification always reads the whole file in order, whatever the filters.
        report = verify_audit_log_detailed(log_path) if verify else None
        totals = _Totals()
        total_events = 0
        unreadable: List[Tuple[int, str]] = []
        window: Optional[Deque[Event]] = deque(maxlen=tail) if tail else None
        for line_number, record, reason in iter_audit_events(log_path):
            total_events += 1
            if record is None:
                unreadable.append((line_number, str(reason)))
                continue
            if not filters.match(record):
                continue
            totals.add(record)
            if window is not None:
                window.append((line_number, record))
        events: Iterable[Event]
        if window is not None:
            events = list(window)[:limit] if limit else list(window)
        else:
            # Second streaming pass, so a large log is never held in memory.
            events = islice(_matching(log_path, filters), limit)

        if as_json:
            payload = {
                "path": str(log_path),
                "verification": _verification_json(report),
                "total_events": total_events,
                "matched_events": totals.calls,
                "events": [
                    {"line": line_number, "event": record}
                    for line_number, record in events
                ],
                "unreadable_lines": [
                    {"line": line_number, "reason": reason}
                    for line_number, reason in unreadable
                ],
            }
            _write_json(payload, stdout)
        else:
            console = console or Console()
            console.print(
                _header_panel(log_path, report, total_events, totals, filters.active)
            )
            shown = 0
            if total_events == 0:
                console.print("0 events (empty audit log)", style=MENU_STYLE)
            elif totals.calls == 0:
                console.print("No events match the filters.", style=MENU_STYLE)
            elif table:
                rows = list(events)
                shown = len(rows)
                console.print(_events_table(rows))
            else:
                for line_number, record in events:
                    console.print(_event_card(line_number, record, raw_hashes))
                    shown += 1
            if 0 < shown < totals.calls:
                console.print(
                    f"Showing {shown} of {totals.calls} matching events "
                    "(--tail / --limit).",
                    style="dim",
                )
            failed_line = (
                report.error.line_number
                if report is not None and report.error is not None
                else None
            )
            for line_number, reason in unreadable:
                if line_number != failed_line:  # that one is in the failure below
                    console.print(
                        Text(
                            f"Skipped unreadable line {line_number} ({reason})",
                            style=ERROR_STYLE,
                        )
                    )
            if report is not None and not report.valid:
                _print_chain_failure(console, report)
    except OSError as exc:
        return _usage_error(err, f"Cannot read {log_path}: {exc}")

    if report is not None and not report.valid:
        return EXIT_INVALID
    return EXIT_OK


_SUMMARY_TABLE_MIN_WIDTH = 100
_SUMMARY_COLUMNS = (
    "Calls",
    "OK",
    "Errors",
    "Avg\nms",
    "Max\nms",
    "Prompt\ntokens",
    "Completion\ntokens",
    "Est.\nUSD",
)


def _summary_cells(totals: _Totals) -> List[Text]:
    return [
        Text(str(totals.calls)),
        Text(str(totals.ok)),
        Text(str(totals.errors), style=ERROR_STYLE if totals.errors else ""),
        Text(_fmt(totals.avg_duration_ms)),
        Text(_fmt(totals.duration_max)),
        Text(_fmt(totals.prompt_tokens, 0)),
        Text(_fmt(totals.completion_tokens, 0)),
        Text(_fmt(totals.cost_usd, 8)),
    ]


def _summary_table(
    log_path: Path, groups: Mapping[Tuple[str, str], _Totals], overall: _Totals
) -> Table:
    table = Table(
        box=box.SIMPLE_HEAD,
        border_style=BORDER_STYLE,
        header_style=TABLE_STYLE,
        padding=(0, 1),
        title=Text(f"skillware audit summary: {log_path}", style=TABLE_STYLE),
    )
    # Skill and action share a column that folds when space is short; the
    # numbers are never cut.
    table.add_column("Skill\n  action", overflow="fold")
    for header in _SUMMARY_COLUMNS:
        table.add_column(header, justify="right", no_wrap=True)
    for (skill_id, action), totals in sorted(groups.items()):
        label = Text(skill_id, style=ID_STYLE)
        label.append(f"\n  {action}", style=MENU_STYLE)
        table.add_row(label, *_summary_cells(totals))
    table.add_section()
    table.add_row(Text("Total", style=TABLE_STYLE), *_summary_cells(overall))
    return table


def _print_summary_blocks(
    console: Console,
    log_path: Path,
    groups: Mapping[Tuple[str, str], _Totals],
    overall: _Totals,
) -> None:
    """Narrow terminals: one short block per (skill_id, action) instead of a wide table."""
    console.print(Text(f"skillware audit summary: {log_path}", style=TABLE_STYLE))
    rows = [
        (Text(f"{skill_id}  ", style=ID_STYLE) + Text(action, style=MENU_STYLE), totals)
        for (skill_id, action), totals in sorted(groups.items())
    ]
    rows.append((Text("Total", style=TABLE_STYLE), overall))
    for label, totals in rows:
        calls, ok, errors, avg, peak, prompt, completion, cost = _summary_cells(totals)
        console.print(label, overflow="fold")
        for pairs in (
            (("calls", calls), ("ok", ok), ("errors", errors)),
            (("avg ms", avg), ("max ms", peak)),
            (("prompt tokens", prompt), ("completion tokens", completion)),
            (("est. USD", cost),),
        ):
            line = Text("  ")
            for name, cell in pairs:
                line.append(f"{name} ", style="dim")
                line.append_text(cell)
                line.append("   ")
            line.rstrip()
            console.print(line)


def cmd_audit_summary(
    path: PathArg,
    *,
    as_json: bool = False,
    console: Optional[Console] = None,
    err_console: Optional[Console] = None,
    stdout: Optional[TextIO] = None,
) -> int:
    """Calls, errors, latency, tokens, and cost per (skill_id, action), plus chain status."""
    _apply_active_theme()
    err = err_console or Console(stderr=True)
    log_path = _checked_path(path, err)
    if log_path is None:
        return EXIT_USAGE
    try:
        report = verify_audit_log_detailed(log_path)
        groups: Dict[Tuple[str, str], _Totals] = {}
        overall = _Totals()
        total_events = 0
        for _line_number, record, _reason in iter_audit_events(log_path):
            total_events += 1
            if record is None:
                continue
            key = (str(record.get("skill_id", "-")), str(record.get("action", "-")))
            groups.setdefault(key, _Totals()).add(record)
            overall.add(record)
    except OSError as exc:
        return _usage_error(err, f"Cannot read {log_path}: {exc}")
    code = EXIT_OK if report.valid else EXIT_INVALID

    if as_json:
        _write_json(
            {
                "path": str(log_path),
                "verification": _verification_json(report),
                "total_events": total_events,
                "groups": [
                    {"skill_id": skill_id, "action": action, **totals.to_dict()}
                    for (skill_id, action), totals in sorted(groups.items())
                ],
                "totals": overall.to_dict(),
            },
            stdout,
        )
        return code

    console = console or Console()
    if total_events == 0:
        console.print("0 events (empty audit log)", style=MENU_STYLE)
    elif console.width >= _SUMMARY_TABLE_MIN_WIDTH:
        console.print(_summary_table(log_path, groups, overall))
    else:
        _print_summary_blocks(console, log_path, groups, overall)
    chain = Text("chain  ", style=MENU_STYLE)
    chain.append_text(_chain_text(report))
    console.print(chain)
    if not report.valid:
        _print_chain_failure(console, report)
    return code


def cmd_audit_dispatch(
    area: Optional[str],
    *,
    console: Optional[Console] = None,
    **kwargs: Any,
) -> int:
    """Dispatch `skillware audit <inspect|verify|summary>` invocations."""
    path = kwargs.get("path")
    if area not in ("inspect", "verify", "summary") or not path:
        err = Console(stderr=True)
        err.print(
            Text(
                "Usage: skillware audit <inspect|verify|summary> <path>",
                style=ERROR_STYLE,
            )
        )
        return EXIT_USAGE
    as_json = bool(kwargs.get("as_json", False))
    if area == "verify":
        return cmd_audit_verify(path, as_json=as_json, console=console)
    if area == "summary":
        return cmd_audit_summary(path, as_json=as_json, console=console)
    return cmd_audit_inspect(
        path,
        skill=kwargs.get("skill"),
        action=kwargs.get("action"),
        status=kwargs.get("status"),
        trace_id=kwargs.get("trace_id"),
        since=kwargs.get("since"),
        until=kwargs.get("until"),
        tail=kwargs.get("tail"),
        limit=kwargs.get("limit"),
        table=bool(kwargs.get("table", False)),
        as_json=as_json,
        verify=bool(kwargs.get("verify", True)),
        raw_hashes=bool(kwargs.get("raw_hashes", False)),
        console=console,
    )
