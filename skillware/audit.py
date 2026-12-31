# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""
Zero-lock-in dispatch audit & telemetry primitives for SkillContext.

Provides:
- Recursive secret & PII redaction for tool arguments and error messages.
- Lightweight, extensible token-cost estimation.
- Thread-safe, tamper-evident SHA-256 hash-chained JSONL logging.
- Offline ``verify_audit_log(path)`` integrity verification, with
  ``verify_audit_log_detailed(path)`` naming the first bad line and why.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Mapping, Optional, Tuple, Union

GENESIS_HASH = "0" * 64
REDACTED = "[REDACTED]"

_SENSITIVE_KEY_TOKENS = (
    "api_key",
    "apikey",
    "secret",
    "token",
    "password",
    "passwd",
    "private_key",
    "authorization",
    "bearer",
    "credential",
    "client_secret",
    "access_key",
    "ssn",
    "itin",
    "ein",
    "tin",
    "tax_id",
    "giin",
    "lei",
    "afm",
    "utr",
    "nino",
    "tfn",
    "passport",
    "date_of_birth",
    "dob",
    "iban",
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{16,}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*"),
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    ),
)

# Approximate USD per 1M tokens: (input_per_1m, output_per_1m).
# Extensible by hosts; unknown models return None.
MODEL_PRICING_PER_1M: Dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-7-sonnet": (3.00, 15.00),
    "claude-3-5-haiku": (0.80, 4.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
}


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(tok in lowered for tok in _SENSITIVE_KEY_TOKENS)


def redact_string(value: str) -> str:
    """Redact raw credential patterns from a string."""
    result = value
    for pattern in _SECRET_VALUE_PATTERNS:
        result = pattern.sub(REDACTED, result)
    return result


def redact_value(value: Any, *, _depth: int = 0) -> Any:
    """Recursively redact sensitive keys and raw credential patterns."""
    if _depth > 32:
        return REDACTED
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                out[key_str] = REDACTED
            else:
                out[key_str] = redact_value(v, _depth=_depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [redact_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_string(str(value))


def estimate_cost_usd(
    model: Optional[str],
    prompt_tokens: Optional[int],
    completion_tokens: Optional[int],
    pricing: Optional[Mapping[str, tuple[float, float]]] = None,
) -> Optional[float]:
    """Estimate USD cost for a model call when token counts and pricing are known."""
    if not model or prompt_tokens is None or completion_tokens is None:
        return None
    table = pricing or MODEL_PRICING_PER_1M
    norm = model.strip().lower()
    rates = table.get(norm)
    if rates is None:
        for prefix, candidate in table.items():
            if norm.startswith(prefix):
                rates = candidate
                break
    if rates is None:
        return None
    in_rate, out_rate = rates
    cost = (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0
    return round(cost, 8)


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def _compute_event_hash(record_without_hash: Mapping[str, Any]) -> str:
    canonical = _canonical_json(record_without_hash)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# Reasons ``verify_audit_log_detailed`` reports for the first line that fails.
INVALID_UTF8 = "invalid_utf8"
INVALID_JSON = "invalid_json"
NOT_OBJECT = "not_object"
MISSING_HASHES = "missing_hashes"
PREV_HASH_MISMATCH = "prev_hash_mismatch"
EVENT_HASH_MISMATCH = "event_hash_mismatch"


@dataclass(frozen=True)
class AuditVerificationError:
    """The first line of an audit log that fails verification, and why."""

    line_number: int
    reason: str
    message: str
    expected_hash: Optional[str] = None
    actual_hash: Optional[str] = None


@dataclass(frozen=True)
class AuditVerificationReport:
    """Result of verifying an audit log's hash chain.

    ``total_events`` counts every non-blank line in the file; ``verified_events``
    counts the lines checked before the first failure (all of them when ``valid``).
    ``tail_hash`` is the ``event_hash`` of the last verified line, or
    ``GENESIS_HASH`` when none verified.
    """

    path: str
    valid: bool
    total_events: int
    verified_events: int
    tail_hash: str
    error: Optional[AuditVerificationError] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _same_hash(actual: str, expected: str) -> bool:
    # hmac.compare_digest raises TypeError for non-ASCII str; such a value is
    # never a hex digest, so it simply does not match.
    if not (actual.isascii() and expected.isascii()):
        return False
    return hmac.compare_digest(actual, expected)


def _parse_line(raw: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str], str]:
    """Decode one raw line: (record, failure reason, message). Blank lines are skipped by callers."""
    try:
        line = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return (
            None,
            INVALID_UTF8,
            f"line is not valid UTF-8 ({exc.reason} at byte {exc.start})",
        )
    try:
        record = json.loads(line)
    except json.JSONDecodeError as exc:
        return None, INVALID_JSON, f"line is not valid JSON ({exc.msg})"
    if not isinstance(record, dict):
        return (
            None,
            NOT_OBJECT,
            f"line is a JSON {type(record).__name__}, not an object",
        )
    return record, None, ""


def _open_log(path: Union[str, Path]) -> Path:
    log_path = Path(path)
    if not log_path.exists():
        raise FileNotFoundError(f"Audit log not found: {log_path}")
    return log_path


def iter_audit_events(
    path: Union[str, Path],
) -> Iterator[Tuple[int, Optional[Dict[str, Any]], Optional[str]]]:
    """
    Stream the events of an audit JSONL file without checking the hash chain.

    Yields ``(line_number, record, None)`` for each readable record and
    ``(line_number, None, reason)`` for a line that is not valid UTF-8, not JSON,
    or not a JSON object. Line numbers are 1-based; blank lines are skipped.
    Raises ``FileNotFoundError`` if ``path`` does not exist.
    """
    log_path = _open_log(path)
    with log_path.open("rb") as fh:
        for line_number, raw in enumerate(fh, start=1):
            if not raw.strip():
                continue
            record, reason, _message = _parse_line(raw.strip())
            yield line_number, record, reason


def verify_audit_log_detailed(path: Union[str, Path]) -> AuditVerificationReport:
    """
    Verify the SHA-256 hash chain of a SkillContext audit JSONL file line by line.

    Streams the file (constant memory) and stops checking at the first failure,
    reported with its 1-based line number and one of the reasons
    ``invalid_utf8``, ``invalid_json``, ``not_object``, ``missing_hashes``,
    ``prev_hash_mismatch`` or ``event_hash_mismatch``. An empty file is valid.
    Raises ``FileNotFoundError`` if ``path`` does not exist.

    The chain shows edits, deletions and reordering anywhere before the last
    line, but lines cut from the end leave a shorter chain that still verifies.
    To catch that, keep ``tail_hash`` somewhere the log's writer cannot change
    and compare it on the next check.
    """
    log_path = _open_log(path)
    expected_prev = GENESIS_HASH
    total = 0
    verified = 0
    error: Optional[AuditVerificationError] = None
    with log_path.open("rb") as fh:
        for line_number, raw in enumerate(fh, start=1):
            line = raw.strip()
            if not line:
                continue
            total += 1
            if error is not None:
                continue  # keep counting lines after the first failure
            record, reason, message = _parse_line(line)
            if record is None:
                error = AuditVerificationError(line_number, str(reason), message)
                continue
            prev_hash = record.get("prev_hash")
            event_hash = record.get("event_hash")
            if not isinstance(prev_hash, str) or not isinstance(event_hash, str):
                missing = [
                    name
                    for name, value in (
                        ("prev_hash", prev_hash),
                        ("event_hash", event_hash),
                    )
                    if not isinstance(value, str)
                ]
                error = AuditVerificationError(
                    line_number,
                    MISSING_HASHES,
                    f"{' and '.join(missing)} missing or not a string",
                )
                continue
            if not _same_hash(prev_hash, expected_prev):
                error = AuditVerificationError(
                    line_number,
                    PREV_HASH_MISMATCH,
                    "prev_hash does not match the previous line's event_hash "
                    "(a line before it was changed, removed or moved)",
                    expected_hash=expected_prev,
                    actual_hash=prev_hash,
                )
                continue
            body = {k: v for k, v in record.items() if k != "event_hash"}
            computed = _compute_event_hash(body)
            if not _same_hash(event_hash, computed):
                error = AuditVerificationError(
                    line_number,
                    EVENT_HASH_MISMATCH,
                    "event_hash does not match the line's contents "
                    "(the line was changed after it was written)",
                    expected_hash=computed,
                    actual_hash=event_hash,
                )
                continue
            expected_prev = event_hash
            verified += 1
    return AuditVerificationReport(
        path=str(log_path),
        valid=error is None,
        total_events=total,
        verified_events=verified,
        tail_hash=expected_prev,
        error=error,
    )


def verify_audit_log(path: Union[str, Path]) -> bool:
    """
    Verify the SHA-256 hash chain of a SkillContext audit JSONL file.

    Returns ``True`` if every record's ``prev_hash`` and ``event_hash`` are valid
    (including an empty file). Returns ``False`` if any line is malformed or tampered.
    Raises ``FileNotFoundError`` if ``path`` does not exist.
    See ``verify_audit_log_detailed`` for which line failed and why.
    """
    return verify_audit_log_detailed(path).valid


class AuditDispatcher:
    """Thread-safe audit event builder, optional hash-chained JSONL writer, and callback."""

    def __init__(
        self,
        *,
        on_dispatch: Optional[Callable[[Dict[str, Any]], None]] = None,
        audit_log_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self._on_dispatch = on_dispatch
        self._log_path = Path(audit_log_path) if audit_log_path is not None else None
        self._lock = threading.Lock()
        self._prev_hash = (
            self._load_tail_hash() if self._log_path is not None else GENESIS_HASH
        )

    def _load_tail_hash(self) -> str:
        assert self._log_path is not None
        if not self._log_path.exists():
            return GENESIS_HASH
        last_hash = GENESIS_HASH
        with self._log_path.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    break
                if isinstance(record, dict) and isinstance(
                    record.get("event_hash"), str
                ):
                    last_hash = record["event_hash"]
        return last_hash

    def emit(
        self,
        *,
        skill_id: str,
        params: Mapping[str, Any],
        status: str,
        duration_ms: float,
        context_mode: str,
        error: Optional[BaseException] = None,
        audit_meta: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        meta = dict(audit_meta) if audit_meta else {}
        action = str(params.get("action") or meta.get("action") or "execute")
        event: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "trace_id": str(meta.get("trace_id") or uuid.uuid4().hex),
            "span_id": str(meta.get("span_id") or uuid.uuid4().hex[:16]),
            "skill_id": skill_id,
            "action": action,
            "status": status,
            "duration_ms": round(duration_ms, 3),
            "context_mode": context_mode,
            "args": redact_value(dict(params)),
        }
        if error is not None:
            event["error_type"] = type(error).__name__
            event["error_message"] = redact_string(str(error))

        model = meta.get("model")
        prompt_tokens = meta.get("prompt_tokens")
        completion_tokens = meta.get("completion_tokens")
        if model is not None:
            event["model"] = str(model)
        if prompt_tokens is not None:
            event["prompt_tokens"] = int(prompt_tokens)
        if completion_tokens is not None:
            event["completion_tokens"] = int(completion_tokens)
        cost = estimate_cost_usd(
            str(model) if model is not None else None,
            int(prompt_tokens) if prompt_tokens is not None else None,
            int(completion_tokens) if completion_tokens is not None else None,
        )
        if cost is not None:
            event["estimated_cost_usd"] = cost

        with self._lock:
            if self._log_path is not None:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                chained = dict(event)
                chained["prev_hash"] = self._prev_hash
                event_hash = _compute_event_hash(chained)
                chained["event_hash"] = event_hash
                with self._log_path.open("a", encoding="utf-8") as fh:
                    fh.write(_canonical_json(chained) + "\n")
                self._prev_hash = event_hash
                event_to_emit = chained
            else:
                event_to_emit = event

        if self._on_dispatch is not None:
            self._on_dispatch(dict(event_to_emit))
        return event_to_emit
