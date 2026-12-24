# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""CLI commands to review and verify SkillContext audit logs. Never writes to a log."""

from __future__ import annotations

import json
import sys
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, Iterator, List, Mapping, Optional, Tuple, Union

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from skillware.audit import (
    GENESIS_HASH,
    REDACTED,
    AuditChainVerifier,
    AuditVerificationReport,
    iter_audit_events,
)
from skillware.cli_theme import ThemePalette, active_theme

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2

# Without --limit or --tail, cards stop here so a large log is not held in memory.
DEFAULT_CARD_LIMIT = 50

_HASH_KEYS = ("prev_hash", "event_hash")
_TELEMETRY_KEYS = (
    "trace_id",
    "span_id",
    "model",
    "prompt_tokens",
    "completion_tokens",
    "estimated_cost_usd",
)

Event = Tuple[int, Dict[str, Any]]


class AuditUsageError(ValueError):
    """An argument that cannot be used, or a log that cannot be read."""


def _write_json(payload: Mapping[str, Any]) -> None:
    # Not Console.print: Rich wraps long lines, which breaks JSON parsers.
    # ASCII only, so a narrow stdout encoding on Windows cannot fail.
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")


def _number(value: Any) -> float:
    """Numbers come from a file that may have been edited, so check the type."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return 0


def _parse_timestamp(value: str) -> datetime:
    text = value.strip()
    if text[-1:] in ("Z", "z"):  # fromisoformat() reads "Z" only from Python 3.11
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _event_time(record: Mapping[str, Any]) -> Optional[datetime]:
    try:
        return _parse_timestamp(str(record.get("timestamp", "")))
    except (ValueError, OverflowError):
        return None


@dataclass
class AuditFilters:
    """The filters of ``skillware audit inspect``. An event must pass all of them."""

    skill: Optional[str] = None
    action: Optional[str] = None
    status: Optional[str] = None
    trace_id: Optional[str] = None
    since: Optional[str] = None
    until: Optional[str] = None

    def __post_init__(self) -> None:
        self._since = self._bound("--since", self.since)
        self._until = self._bound("--until", self.until)

    @staticmethod
    def _bound(flag: str, value: Optional[str]) -> Optional[datetime]:
        if value is None:
            return None
        try:
            return _parse_timestamp(value)
        except (ValueError, OverflowError):
            raise AuditUsageError(
                f"{flag} is not an ISO-8601 timestamp: {value}"
            ) from None

    def match(self, record: Mapping[str, Any]) -> bool:
        if self.skill and self.skill not in str(record.get("skill_id", "")):
            return False
        for wanted, key in (
            (self.action, "action"),
            (self.status, "status"),
            (self.trace_id, "trace_id"),
        ):
            if wanted is not None and record.get(key) != wanted:
                return False
        if self._since is None and self._until is None:
            return True
        when = _event_time(record)
        if when is None:
            return False
        return (self._since is None or when >= self._since) and (
            self._until is None or when <= self._until
        )


@dataclass
class _Totals:
    calls: int = 0
    ok: int = 0
    errors: int = 0
    duration_ms: float = 0.0
    max_duration_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: Optional[float] = None
    first: Optional[datetime] = field(default=None, repr=False)
    last: Optional[datetime] = field(default=None, repr=False)

    def add(self, record: Mapping[str, Any]) -> None:
        self.calls += 1
        if record.get("status") == "error":
            self.errors += 1
        elif record.get("status") == "ok":
            self.ok += 1
        duration = _number(record.get("duration_ms"))
        self.duration_ms += duration
        self.max_duration_ms = max(self.max_duration_ms, duration)
        self.prompt_tokens += int(_number(record.get("prompt_tokens")))
        self.completion_tokens += int(_number(record.get("completion_tokens")))
        if record.get("estimated_cost_usd") is not None:
            self.estimated_cost_usd = (self.estimated_cost_usd or 0.0) + _number(
                record["estimated_cost_usd"]
            )
        when = _event_time(record)
        if when is not None:
            self.first = min(self.first or when, when)
            self.last = max(self.last or when, when)

    def as_dict(self) -> Dict[str, Any]:
        cost = self.estimated_cost_usd
        return {
            "calls": self.calls,
            "ok": self.ok,
            "errors": self.errors,
            "avg_duration_ms": (
                round(self.duration_ms / self.calls, 3) if self.calls else 0.0
            ),
            "max_duration_ms": round(self.max_duration_ms, 3),
            "total_duration_ms": round(self.duration_ms, 3),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "estimated_cost_usd": None if cost is None else round(cost, 8),
        }


def _read(
    path: Union[str, Path], verifier: AuditChainVerifier, *, verify: bool = True
) -> Iterator[Event]:
    """Yield the readable events. Every line is verified, whatever the caller filters."""
    try:
        for line_number, record, problem in iter_audit_events(path):
            if verify:
                verifier.feed(line_number, record, problem)
            else:
                verifier.total_events += 1
            if record is not None:
                yield line_number, record
    except OSError as exc:
        reason = "not found" if isinstance(exc, FileNotFoundError) else exc.strerror
        raise AuditUsageError(f"Cannot read audit log {path}: {reason}") from exc


def _verification_dict(report: AuditVerificationReport) -> Dict[str, Any]:
    return asdict(report)


def _short_hash(value: Any, *, raw: bool) -> str:
    text = str(value)
    return text if raw or len(text) <= 16 else f"{text[:8]}...{text[-5:]}"


def _cost(value: Optional[float]) -> str:
    return "-" if value is None else f"${value:.6f}"


def _error_style(palette: ThemePalette) -> str:
    return f"bold {palette.error_color}"


def _status_text(
    report: Optional[AuditVerificationReport], palette: ThemePalette
) -> Text:
    if report is None:
        return Text("SKIPPED (--no-verify)", style="dim")
    if report.error is None:
        return Text("VERIFIED", style=f"bold {palette.id_style}")
    return Text(
        f"TAMPERED (line {report.error.line_number}: {report.error.reason})",
        style=_error_style(palette),
    )


def _error_lines(report: AuditVerificationReport, palette: ThemePalette) -> Text:
    error = report.error
    assert error is not None
    text = Text(
        f"Line {error.line_number}: {error.reason}\n", style=_error_style(palette)
    )
    text.append(error.message, style=palette.error_color)
    if error.expected_hash is not None:
        text.append(f"\nexpected  {error.expected_hash}", style="dim")
        text.append(f"\nactual    {error.actual_hash}", style="dim")
    return text


def _args_text(args: Any, palette: ThemePalette) -> Text:
    text = Text(json.dumps(args, indent=2, ensure_ascii=False, default=str))
    text.highlight_words([REDACTED], style=_error_style(palette))
    return text


def _event_card(event: Event, palette: ThemePalette, *, raw_hashes: bool) -> Panel:
    line_number, record = event
    failed = record.get("status") == "error"
    parts: List[Text] = [
        Text.assemble(
            (
                str(record.get("status", "-")),
                _error_style(palette) if failed else palette.id_style,
            ),
            (
                f"  {record.get('action', '-')}  {record.get('duration_ms', '-')} ms"
                f"  {record.get('context_mode', '-')}",
                "",
            ),
        ),
        Text(str(record.get("timestamp", "-")), style="dim"),
    ]
    telemetry = [f"{k}={record[k]}" for k in _TELEMETRY_KEYS if k in record]
    if telemetry:
        parts.append(Text("  ".join(telemetry), style="dim"))
    if failed:
        parts.append(
            Text(
                f"{record.get('error_type', 'Error')}: {record.get('error_message', '')}",
                style=_error_style(palette),
            )
        )
    parts.append(Text("args", style=palette.category_style))
    parts.append(_args_text(record.get("args"), palette))
    if any(k in record for k in _HASH_KEYS):
        hashes = " -> ".join(
            _short_hash(record.get(k, "-"), raw=raw_hashes) for k in _HASH_KEYS
        )
        parts.append(Text(hashes, style="dim"))
    return Panel(
        Group(*parts),
        title=Text(
            f"#{line_number} {record.get('skill_id', '-')}", style=palette.heading_style
        ),
        title_align="left",
        border_style=palette.error_color if failed else palette.border_style,
        box=box.ROUNDED,
    )


def _event_table(events: List[Event], palette: ThemePalette) -> Table:
    table = Table(box=box.SIMPLE, header_style=palette.heading_style, pad_edge=False)
    # min_width: on a narrow terminal the arguments shrink first, not these.
    table.add_column("#", no_wrap=True, min_width=3)
    table.add_column("Time (UTC)", no_wrap=True, min_width=14)
    table.add_column("Skill", overflow="fold", min_width=12)
    table.add_column("Action", overflow="fold", min_width=7)
    table.add_column("Status", no_wrap=True, min_width=6)
    table.add_column("ms", justify="right", no_wrap=True, min_width=7)
    table.add_column("Trace", no_wrap=True, overflow="ellipsis", max_width=9)
    table.add_column("Args preview", no_wrap=True, overflow="ellipsis", max_width=40)
    for line_number, record in events:
        when = _event_time(record)
        cells = [
            str(line_number),
            f"{when:%m-%d %H:%M:%S}" if when else "-",
            str(record.get("skill_id", "-")),
            str(record.get("action", "-")),
            str(record.get("status", "-")),
            f"{_number(record.get('duration_ms')):.1f}",
            str(record.get("trace_id", "-")),
            json.dumps(record.get("args"), ensure_ascii=False, default=str),
        ]
        # Text, not str: values from a log must not be read as Rich markup.
        table.add_row(
            *(Text(cell) for cell in cells),
            style=palette.error_color if record.get("status") == "error" else None,
        )
    return table


def _header(
    path: Union[str, Path],
    report: Optional[AuditVerificationReport],
    total_events: int,
    matched: _Totals,
    palette: ThemePalette,
) -> Panel:
    totals = matched.as_dict()
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style=palette.category_style)
    grid.add_column(overflow="fold")
    grid.add_row("File", Text(str(path)))
    count = str(total_events) + (
        f" ({matched.calls} matched)" if matched.calls != total_events else ""
    )
    grid.add_row("Events", count)
    grid.add_row("Hash chain", _status_text(report, palette))
    if matched.first and matched.last:
        span = (
            f"{matched.first:%Y-%m-%d %H:%M:%S} to {matched.last:%Y-%m-%d %H:%M:%S} UTC"
        )
        grid.add_row("Time range", span)
    grid.add_row("Status", f"{matched.ok} ok, {matched.errors} error")
    grid.add_row("Duration", f"{totals['total_duration_ms']} ms")
    if matched.estimated_cost_usd is not None:
        grid.add_row("Estimated cost", _cost(matched.estimated_cost_usd))
    return Panel(
        grid,
        title=Text("Audit log", style=palette.heading_style),
        title_align="left",
        border_style=palette.border_style,
        box=box.ROUNDED,
    )


def cmd_audit_verify(
    path: Union[str, Path], *, as_json: bool = False, console: Optional[Console] = None
) -> int:
    """Verify the hash chain. Exit 0 when valid, 1 when not."""
    verifier = AuditChainVerifier()
    for _event in _read(path, verifier):
        pass
    report = verifier.report(path)
    if as_json:
        _write_json(_verification_dict(report))
        return EXIT_OK if report.valid else EXIT_INVALID

    console = console or Console()
    palette = active_theme()
    console.print(_status_text(report, palette), Text(str(path)))
    if report.error is not None:
        console.print(_error_lines(report, palette))
        console.print(
            f"{report.verified_events} of {report.total_events} events verified before it.",
            style="dim",
        )
        return EXIT_INVALID
    if report.total_events == 0:
        console.print("0 events (empty audit log)", style="dim")
        return EXIT_OK
    console.print(f"{report.total_events} events")
    console.print(f"genesis  {GENESIS_HASH}", style="dim")
    console.print(f"tail     {report.tail_hash}", style="dim")
    return EXIT_OK


def cmd_audit_inspect(
    path: Union[str, Path],
    *,
    filters: Optional[AuditFilters] = None,
    tail: Optional[int] = None,
    limit: Optional[int] = None,
    table: bool = False,
    as_json: bool = False,
    verify: bool = True,
    raw_hashes: bool = False,
    console: Optional[Console] = None,
) -> int:
    """Show events. Filters choose what is shown; the whole file is still verified."""
    filters = filters or AuditFilters()
    if tail is None and limit is None and not as_json:
        limit = DEFAULT_CARD_LIMIT
        defaulted = True
    else:
        defaulted = False

    verifier = AuditChainVerifier()
    matched = _Totals()
    last: Deque[Event] = deque(maxlen=tail)
    events: List[Event] = []
    for event in _read(path, verifier, verify=verify):
        if not filters.match(event[1]):
            continue
        matched.add(event[1])
        if tail is not None:
            last.append(event)
        elif limit is None or len(events) < limit:
            events.append(event)
    if tail is not None:
        events = list(last)[:limit]

    report = verifier.report(path) if verify else None
    code = EXIT_INVALID if report is not None and not report.valid else EXIT_OK

    if as_json:
        _write_json(
            {
                "path": str(path),
                "verification": _verification_dict(report) if report else None,
                "total_events": verifier.total_events,
                "matched_events": matched.calls,
                "events": [{"line_number": n, **record} for n, record in events],
            }
        )
        return code

    console = console or Console()
    palette = active_theme()
    console.print(_header(path, report, verifier.total_events, matched, palette))
    if verifier.total_events == 0:
        console.print("0 events (empty audit log)", style="dim")
        return code
    if not events:
        console.print("No matching events.", style="dim")
    elif table:
        console.print(_event_table(events, palette))
    else:
        for event in events:
            console.print(_event_card(event, palette, raw_hashes=raw_hashes))
    if len(events) < matched.calls:
        hint = " Use --limit or --tail to choose others." if defaulted else ""
        console.print(
            f"Showing {len(events)} of {matched.calls} matching events.{hint}",
            style="dim",
        )
    if report is not None and report.error is not None:
        console.print(_error_lines(report, palette))
    return code


def cmd_audit_summary(
    path: Union[str, Path], *, as_json: bool = False, console: Optional[Console] = None
) -> int:
    """Totals per skill and action, with the hash-chain status."""
    verifier = AuditChainVerifier()
    totals = _Totals()
    groups: Dict[Tuple[str, str], _Totals] = {}
    for _line_number, record in _read(path, verifier):
        key = (str(record.get("skill_id", "-")), str(record.get("action", "-")))
        groups.setdefault(key, _Totals()).add(record)
        totals.add(record)
    report = verifier.report(path)
    code = EXIT_OK if report.valid else EXIT_INVALID

    if as_json:
        _write_json(
            {
                "path": str(path),
                "verification": _verification_dict(report),
                "groups": [
                    {
                        "skill_id": skill,
                        "action": action,
                        **groups[skill, action].as_dict(),
                    }
                    for skill, action in sorted(groups)
                ],
                "totals": totals.as_dict(),
            }
        )
        return code

    console = console or Console()
    palette = active_theme()
    console.print(_status_text(report, palette), Text(str(path)))
    if report.error is not None:
        console.print(_error_lines(report, palette))
    if not groups:
        if report.valid:
            console.print("0 events (empty audit log)", style="dim")
        return code
    table = Table(box=box.SIMPLE, header_style=palette.heading_style, pad_edge=False)
    table.add_column("Skill / action", overflow="fold")
    for name in ("Calls", "OK", "Err", "Avg ms", "Max ms", "Tokens in/out", "Cost"):
        table.add_column(name, justify="right", no_wrap=True)

    def add_row(label: str, group: _Totals) -> None:
        row = group.as_dict()
        table.add_row(
            Text(label),
            str(group.calls),
            str(group.ok),
            str(group.errors),
            f"{row['avg_duration_ms']:.1f}",
            f"{row['max_duration_ms']:.1f}",
            f"{group.prompt_tokens}/{group.completion_tokens}",
            _cost(group.estimated_cost_usd),
        )

    for skill, action in sorted(groups):
        add_row(f"{skill} / {action}", groups[skill, action])
    table.add_section()
    add_row("Total", totals)
    console.print(table)
    return code


def cmd_audit_dispatch(action: str, **kwargs: Any) -> int:
    """Run one audit subcommand. Usage and file errors go to stderr with exit 2."""
    commands = {
        "inspect": cmd_audit_inspect,
        "verify": cmd_audit_verify,
        "summary": cmd_audit_summary,
    }
    try:
        if action == "inspect":
            kwargs["filters"] = AuditFilters(**kwargs.pop("filters", {}))
        return commands[action](**kwargs)
    except AuditUsageError as exc:
        Console(stderr=True).print(
            Text(str(exc), style=_error_style(active_theme())), soft_wrap=True
        )
        return EXIT_USAGE
