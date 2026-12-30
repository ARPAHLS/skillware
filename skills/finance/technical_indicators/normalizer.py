# SPDX-License-Identifier: MIT

"""Deterministic OHLCV candle normalizer for finance/technical_indicators."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
import io
import statistics
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

DECIMAL_CTX = Context(prec=28, rounding=ROUND_HALF_EVEN)
MAX_CANDLES_LIMIT = 20000
MAX_CSV_BYTES = MAX_CANDLES_LIMIT * 256
DISCLAIMER = "Descriptive technical state only. Not investment advice."

_TS_ALIASES = frozenset({"date", "datetime", "timestamp", "ts", "t", "time"})
_OPEN_ALIASES = frozenset({"open", "o"})
_HIGH_ALIASES = frozenset({"high", "h"})
_LOW_ALIASES = frozenset({"low", "l"})
_CLOSE_ALIASES = frozenset({"close", "c"})
_ADJ_CLOSE_ALIASES = frozenset({"adj_close", "adjclose", "adjusted_close"})
_VOL_ALIASES = frozenset({"volume", "vol", "v"})

_STANDARD_INTERVALS_MS: Tuple[Tuple[int, str], ...] = (
    (60_000, "1m"),
    (180_000, "3m"),
    (300_000, "5m"),
    (900_000, "15m"),
    (1_800_000, "30m"),
    (3_600_000, "1h"),
    (7_200_000, "2h"),
    (14_400_000, "4h"),
    (21_600_000, "6h"),
    (43_200_000, "12h"),
    (86_400_000, "1d"),
    (604_800_000, "1w"),
)


class NormalizationError(Exception):
    """Structured fail-closed normalization error."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


@dataclass(frozen=True)
class Candle:
    """Canonical internal OHLCV candle in Decimal."""

    ts_ms: int
    as_of: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Optional[Decimal]
    has_ohlc: bool = True


@dataclass(frozen=True)
class NormalizedSeries:
    """Normalized candle table plus audit metadata."""

    candles: Tuple[Candle, ...]
    interval: str
    as_of: str
    last_close: Decimal
    has_ohlc: bool
    volume_available: bool
    timestamps_synthetic: bool
    input_report: Dict[str, Any]
    warnings: Tuple[str, ...]


def to_decimal(value: Any, *, field: str = "number") -> Decimal:
    """Parse numeric or string value into a finite Decimal, rejecting bool/NaN/Inf."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} cannot be boolean or null")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, float):
        dec = Decimal(str(value))
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{field} is empty")
        dec = Decimal(text)
    else:
        raise ValueError(f"{field} has unsupported type {type(value).__name__}")

    if not dec.is_finite():
        raise ValueError(f"{field} is not finite")
    return dec


def _epoch_to_utc_iso(ts_ms: int) -> str:
    try:
        dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
    except (OSError, OverflowError, ValueError) as exc:
        raise ValueError(f"epoch timestamp out of range: {ts_ms}") from exc
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_timestamp_ms(raw: Any) -> Tuple[int, str, bool]:
    """Parse ISO-8601, epoch seconds, or epoch ms -> (ts_ms, canonical_str, date_only)."""
    if isinstance(raw, bool) or raw is None:
        raise ValueError("missing or boolean timestamp")

    if isinstance(raw, (int, float, Decimal)):
        num = to_decimal(raw, field="timestamp")
        ts_ms = (
            int(num * Decimal(1000)) if abs(num) < Decimal("10000000000") else int(num)
        )
        return ts_ms, _epoch_to_utc_iso(ts_ms), False

    if not isinstance(raw, str):
        raise ValueError(f"unsupported timestamp type {type(raw).__name__}")

    text = raw.strip()
    if not text:
        raise ValueError("empty timestamp")

    # Numeric string epoch
    try:
        num = to_decimal(text, field="timestamp")
        ts_ms = (
            int(num * Decimal(1000)) if abs(num) < Decimal("10000000000") else int(num)
        )
        return ts_ms, _epoch_to_utc_iso(ts_ms), False
    except (ValueError, InvalidOperation):
        pass

    # ISO-8601 date or datetime
    date_only = len(text) == 10 and text[4] == "-" and text[7] == "-"
    iso_text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(iso_text)
    except ValueError as exc:
        raise ValueError(f"unparseable timestamp {raw!r}") from exc

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    ts_ms = int(dt.timestamp() * 1000)
    as_of = dt.strftime("%Y-%m-%d") if date_only else dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return ts_ms, as_of, date_only


def _normalize_key(key: Any) -> str:
    return str(key or "").strip().lower().replace(" ", "_").replace("-", "_")


def _find_alias(row: Mapping[str, Any], aliases: frozenset[str]) -> Optional[Any]:
    for key, val in row.items():
        if _normalize_key(key) in aliases:
            return val
    return None


def _has_alias(row: Mapping[str, Any], aliases: frozenset[str]) -> bool:
    return any(_normalize_key(key) in aliases for key in row.keys())


def _infer_interval(deltas_ms: Sequence[int]) -> str:
    if not deltas_ms:
        return "unknown"
    med = statistics.median(deltas_ms)
    if med <= 0:
        return "unknown"
    best_diff = None
    best_label = None
    for target_ms, label in _STANDARD_INTERVALS_MS:
        diff = abs(med - target_ms)
        if diff <= target_ms * 0.15 and (best_diff is None or diff < best_diff):
            best_diff = diff
            best_label = label
    if best_label is not None:
        return best_label
    secs = int(round(med / 1000))
    if secs < 60:
        return f"{max(1, secs)}s"
    if secs % 86400 == 0:
        return f"{secs // 86400}d"
    if secs % 3600 == 0:
        return f"{secs // 3600}h"
    if secs % 60 == 0:
        return f"{secs // 60}m"
    return f"{secs}s"


def _parse_csv_rows(csv_text: str, max_candles: int) -> List[Dict[str, Any]]:
    raw_text = csv_text.strip()
    if not raw_text:
        raise NormalizationError("no_candles", "CSV input is empty.")
    if len(raw_text.encode("utf-8")) > MAX_CSV_BYTES:
        raise NormalizationError(
            "input_too_large",
            f"CSV payload exceeds maximum allowed size ({MAX_CSV_BYTES} bytes).",
        )
    reader = csv.DictReader(io.StringIO(raw_text))
    if not reader.fieldnames:
        raise NormalizationError(
            "unparseable_candles", "CSV input is missing a header row."
        )
    rows: List[Dict[str, Any]] = []
    for row in reader:
        if len(rows) >= max_candles:
            raise NormalizationError(
                "input_too_large",
                f"Input exceeds max_candles limit of {max_candles}.",
            )
        # Skip completely blank lines
        if row and any(v is not None and str(v).strip() != "" for v in row.values()):
            rows.append(dict(row))
    if not rows:
        raise NormalizationError("no_candles", "CSV input contains no data rows.")
    return rows


def _extract_raw_input(
    *,
    candles: Any,
    closes: Any,
    csv_text: Any,
    max_candles: int,
) -> Tuple[str, List[Any], bool]:
    """Detect input shape and return (format_detected, raw_rows, synthetic_ts)."""
    if csv_text is not None:
        if not isinstance(csv_text, str):
            raise NormalizationError(
                "unparseable_candles", "csv parameter must be a string."
            )
        rows = _parse_csv_rows(csv_text, max_candles)
        return "csv_text", rows, False

    if closes is not None:
        if not isinstance(closes, list):
            raise NormalizationError(
                "unparseable_candles", "closes parameter must be an array."
            )
        if not closes:
            raise NormalizationError("no_candles", "closes array is empty.")
        if len(closes) > max_candles:
            raise NormalizationError(
                "input_too_large",
                f"Input has {len(closes)} items; exceeds max_candles={max_candles}.",
            )
        return "close_only", list(closes), True

    if candles is None:
        raise NormalizationError(
            "no_candles",
            "Provide candles, closes, or csv input.",
        )

    if isinstance(candles, str):
        rows = _parse_csv_rows(candles, max_candles)
        return "csv_text", rows, False

    if isinstance(candles, dict):
        if "closes" in candles and isinstance(candles["closes"], list):
            raw_closes = candles["closes"]
            if not raw_closes:
                raise NormalizationError("no_candles", "closes array is empty.")
            if len(raw_closes) > max_candles:
                raise NormalizationError(
                    "input_too_large",
                    f"Input exceeds max_candles={max_candles}.",
                )
            return "close_only", list(raw_closes), True
        raise NormalizationError(
            "unparseable_candles",
            "candles dict must contain a 'closes' array.",
        )

    if not isinstance(candles, list):
        raise NormalizationError(
            "unparseable_candles",
            f"candles must be an array, got {type(candles).__name__}.",
        )

    if not candles:
        raise NormalizationError("no_candles", "candles array is empty.")

    if len(candles) > max_candles:
        raise NormalizationError(
            "input_too_large",
            f"Input has {len(candles)} candles; exceeds max_candles={max_candles}.",
        )

    for item in candles:
        if isinstance(item, dict):
            has_ohl = (
                _has_alias(item, _OPEN_ALIASES)
                and _has_alias(item, _HIGH_ALIASES)
                and _has_alias(item, _LOW_ALIASES)
            )
            if not has_ohl and _has_alias(item, _CLOSE_ALIASES):
                return (
                    "close_only_records",
                    list(candles),
                    not _has_alias(item, _TS_ALIASES),
                )
            if {"t", "o", "h", "l", "c"}.issubset(
                {_normalize_key(k) for k in item.keys()}
            ):
                return "compact_ohlcv", list(candles), False
            return "records_ohlcv", list(candles), False

        if isinstance(item, (list, tuple)):
            if len(item) == 5:
                return "coingecko_ohlc", list(candles), False
            if len(item) >= 6:
                return "array_ohlcv", list(candles), False
            if len(item) == 2:
                return "close_only_pairs", list(candles), False

        if isinstance(item, (int, float, Decimal, str)) and not isinstance(item, bool):
            return "close_only", list(candles), True

    raise NormalizationError(
        "unparseable_candles",
        "No valid candle element shape found in candles array.",
    )


def _parse_single_row(
    idx: int,
    raw: Any,
    format_detected: str,
    price_field: str,
) -> Tuple[Candle, bool, bool]:
    """Parse one raw item -> (Candle, adj_requested_missing, zero_volume).

    Raises ValueError on invalid row.
    """
    adj_missing = False
    if format_detected == "close_only":
        close_val = to_decimal(raw, field="close")
        if close_val <= 0:
            raise ValueError("close must be positive")
        return (
            Candle(
                ts_ms=idx,
                as_of=str(idx),
                open=close_val,
                high=close_val,
                low=close_val,
                close=close_val,
                volume=None,
                has_ohlc=False,
            ),
            False,
            False,
        )

    if format_detected == "close_only_pairs":
        if not isinstance(raw, (list, tuple)) or len(raw) < 2:
            raise ValueError("expected [ts, close]")
        ts_ms, as_of, _ = _parse_timestamp_ms(raw[0])
        close_val = to_decimal(raw[1], field="close")
        if close_val <= 0:
            raise ValueError("close must be positive")
        return (
            Candle(
                ts_ms=ts_ms,
                as_of=as_of,
                open=close_val,
                high=close_val,
                low=close_val,
                close=close_val,
                volume=None,
                has_ohlc=False,
            ),
            False,
            False,
        )

    if format_detected in ("array_ohlcv", "coingecko_ohlc"):
        if not isinstance(raw, (list, tuple)) or len(raw) < 5:
            raise ValueError("array row must have at least 5 items")
        ts_ms, as_of, _ = _parse_timestamp_ms(raw[0])
        op = to_decimal(raw[1], field="open")
        hi = to_decimal(raw[2], field="high")
        lo = to_decimal(raw[3], field="low")
        cl = to_decimal(raw[4], field="close")
        vol: Optional[Decimal] = None
        if len(raw) >= 6 and raw[5] is not None and str(raw[5]).strip() != "":
            vol = to_decimal(raw[5], field="volume")
            if vol < 0:
                raise ValueError("volume cannot be negative")
        _validate_ohlc_prices(op, hi, lo, cl)
        return (
            Candle(
                ts_ms=ts_ms,
                as_of=as_of,
                open=op,
                high=hi,
                low=lo,
                close=cl,
                volume=vol,
                has_ohlc=True,
            ),
            False,
            vol == 0,
        )

    # Dict-based formats: records_ohlcv, compact_ohlcv, csv_text, close_only_records
    if not isinstance(raw, Mapping):
        raise ValueError("expected mapping candle row")

    raw_ts = _find_alias(raw, _TS_ALIASES)
    if format_detected == "close_only_records":
        if raw_ts is not None and str(raw_ts).strip() != "":
            ts_ms, as_of, _ = _parse_timestamp_ms(raw_ts)
        else:
            ts_ms, as_of = idx, str(idx)
        raw_close = _find_alias(raw, _CLOSE_ALIASES)
        if price_field == "adj_close":
            raw_adj = _find_alias(raw, _ADJ_CLOSE_ALIASES)
            if raw_adj is not None and str(raw_adj).strip() != "":
                raw_close = raw_adj
            else:
                adj_missing = True
        cl = to_decimal(raw_close, field="close")
        if cl <= 0:
            raise ValueError("close must be positive")
        return (
            Candle(
                ts_ms=ts_ms,
                as_of=as_of,
                open=cl,
                high=cl,
                low=cl,
                close=cl,
                volume=None,
                has_ohlc=False,
            ),
            adj_missing,
            False,
        )

    if raw_ts is None:
        raise ValueError("missing timestamp")
    ts_ms, as_of, _ = _parse_timestamp_ms(raw_ts)
    op = to_decimal(_find_alias(raw, _OPEN_ALIASES), field="open")
    hi = to_decimal(_find_alias(raw, _HIGH_ALIASES), field="high")
    lo = to_decimal(_find_alias(raw, _LOW_ALIASES), field="low")
    cl = to_decimal(_find_alias(raw, _CLOSE_ALIASES), field="close")
    _validate_ohlc_prices(op, hi, lo, cl)

    if price_field == "adj_close":
        raw_adj = _find_alias(raw, _ADJ_CLOSE_ALIASES)
        if raw_adj is not None and str(raw_adj).strip() != "":
            adj = to_decimal(raw_adj, field="adj_close")
            if adj <= 0:
                raise ValueError("adj_close must be positive")
            if cl > 0 and adj != cl:
                with localcontext(DECIMAL_CTX):
                    factor = adj / cl
                    op = op * factor
                    hi = hi * factor
                    lo = lo * factor
                    cl = adj
                    hi = max(hi, op, cl)
                    lo = min(lo, op, cl)
        else:
            adj_missing = True

    raw_vol = _find_alias(raw, _VOL_ALIASES)
    vol = None
    if raw_vol is not None and str(raw_vol).strip() != "":
        vol = to_decimal(raw_vol, field="volume")
        if vol < 0:
            raise ValueError("volume cannot be negative")

    return (
        Candle(
            ts_ms=ts_ms,
            as_of=as_of,
            open=op,
            high=hi,
            low=lo,
            close=cl,
            volume=vol,
            has_ohlc=True,
        ),
        adj_missing,
        vol == 0,
    )


def _validate_ohlc_prices(op: Decimal, hi: Decimal, lo: Decimal, cl: Decimal) -> None:
    if op <= 0 or hi <= 0 or lo <= 0 or cl <= 0:
        raise ValueError("prices must be strictly positive")
    if hi < lo:
        raise ValueError("high < low")
    if cl < lo or cl > hi:
        raise ValueError("close outside [low, high]")
    if op < lo or op > hi:
        raise ValueError("open outside [low, high]")


def normalize_candles(
    *,
    candles: Any = None,
    closes: Any = None,
    csv_text: Any = None,
    price_field: str = "close",
    strict: bool = False,
    interval: Optional[str] = None,
    max_candles: int = MAX_CANDLES_LIMIT,
) -> NormalizedSeries:
    """Normalize heterogeneous OHLCV inputs into a sorted, validated Candle tuple."""
    if (
        isinstance(max_candles, bool)
        or not isinstance(max_candles, int)
        or max_candles < 1
        or max_candles > MAX_CANDLES_LIMIT
    ):
        raise NormalizationError(
            "invalid_params",
            f"max_candles must be an integer between 1 and {MAX_CANDLES_LIMIT}.",
        )

    pf = str(price_field or "close").strip().lower()
    if pf not in ("close", "adj_close"):
        raise NormalizationError(
            "invalid_params",
            f"Unsupported price_field {price_field!r}; use 'close' or 'adj_close'.",
        )

    format_detected, raw_rows, synthetic_ts = _extract_raw_input(
        candles=candles,
        closes=closes,
        csv_text=csv_text,
        max_candles=max_candles,
    )

    parsed: List[Tuple[int, Candle]] = []
    invalid_rows_dropped = 0
    adj_missing_count = 0
    zero_volume_count = 0

    for idx, raw in enumerate(raw_rows):
        try:
            candle, adj_missing, zero_vol = _parse_single_row(
                idx, raw, format_detected, pf
            )
        except (ValueError, InvalidOperation, TypeError) as exc:
            if strict:
                raise NormalizationError(
                    "invalid_row",
                    f"Invalid candle at index {idx} in strict mode: {exc}",
                ) from exc
            invalid_rows_dropped += 1
            continue

        if adj_missing:
            adj_missing_count += 1
        if zero_vol:
            zero_volume_count += 1
        parsed.append((idx, candle))

    if not parsed:
        raise NormalizationError(
            "all_rows_invalid",
            "All candle rows were invalid or unparseable.",
        )

    # Check ordering / duplicates on valid rows
    out_of_order_fixed = 0
    if not synthetic_ts:
        prev_ts = parsed[0][1].ts_ms
        for _, c in parsed[1:]:
            if c.ts_ms < prev_ts:
                if strict:
                    raise NormalizationError(
                        "non_monotonic_time",
                        "Candle timestamps are out of order in strict mode.",
                    )
                out_of_order_fixed += 1
            elif c.ts_ms == prev_ts and strict:
                raise NormalizationError(
                    "non_monotonic_time",
                    "Duplicate candle timestamps encountered in strict mode.",
                )
            prev_ts = c.ts_ms

    # Sort ascending by timestamp, preserving insertion order for ties
    parsed.sort(key=lambda item: (item[1].ts_ms, item[0]))

    # Deduplicate timestamps (last wins)
    deduped: List[Candle] = []
    duplicates_dropped = 0
    for _, c in parsed:
        if deduped and deduped[-1].ts_ms == c.ts_ms:
            deduped[-1] = c
            duplicates_dropped += 1
        else:
            deduped.append(c)

    # Gap & interval inference
    gaps_detected = 0
    largest_gap_s: Optional[int] = None
    if synthetic_ts or len(deduped) < 2:
        resolved_interval = str(interval).strip() if interval else "unknown"
    else:
        deltas = [
            deduped[i].ts_ms - deduped[i - 1].ts_ms for i in range(1, len(deduped))
        ]
        positive_deltas = [d for d in deltas if d > 0]
        resolved_interval = (
            str(interval).strip() if interval else _infer_interval(positive_deltas)
        )
        if positive_deltas:
            med_dt = statistics.median(positive_deltas)
            gap_threshold = med_dt * 1.5
            gap_deltas = [d for d in positive_deltas if d > gap_threshold]
            gaps_detected = len(gap_deltas)
            if gap_deltas:
                largest_gap_s = int(round(max(gap_deltas) / 1000))

    has_ohlc = all(c.has_ohlc for c in deduped)
    volumes_present = [c.volume for c in deduped if c.volume is not None]
    volume_available = bool(
        len(volumes_present) == len(deduped) and any(v > 0 for v in volumes_present)
    )

    warnings: List[str] = []
    if invalid_rows_dropped:
        warnings.append(
            f"Dropped {invalid_rows_dropped} invalid candle row(s) during normalization."
        )
    if duplicates_dropped:
        warnings.append(
            f"Deduplicated {duplicates_dropped} duplicate timestamp(s) (kept last)."
        )
    if out_of_order_fixed:
        warnings.append(f"Sorted {out_of_order_fixed} out-of-order candle(s).")
    if adj_missing_count:
        warnings.append(
            "price_field='adj_close' requested, but Adj Close was missing on "
            f"{adj_missing_count} row(s); used close instead."
        )
    if gaps_detected and largest_gap_s is not None:
        warnings.append(
            f"Detected {gaps_detected} timestamp gap(s) (largest: {largest_gap_s}s); "
            "gaps are not interpolated."
        )
    if not volume_available:
        warnings.append(
            "insufficient_volume_data: volume is absent or all-zero; "
            "volume indicators are marked not_available."
        )
    elif zero_volume_count > 0:
        warnings.append(
            f"Observed {zero_volume_count} zero-volume candle(s); "
            "verify liquidity before relying on volume metrics."
        )
    if not has_ohlc:
        warnings.append(
            "Close-only input detected; high/low indicators (e.g., ATR) "
            "are marked not_available."
        )

    last_candle = deduped[-1]
    input_report: Dict[str, Any] = {
        "format_detected": format_detected,
        "price_field": pf,
        "duplicates_dropped": duplicates_dropped,
        "out_of_order_fixed": out_of_order_fixed,
        "invalid_rows_dropped": invalid_rows_dropped,
        "gaps_detected": gaps_detected,
        "largest_gap_seconds": largest_gap_s or 0,
        "volume_available": volume_available,
        "ohlc_available": has_ohlc,
    }

    return NormalizedSeries(
        candles=tuple(deduped),
        interval=resolved_interval,
        as_of=last_candle.as_of,
        last_close=last_candle.close,
        has_ohlc=has_ohlc,
        volume_available=volume_available,
        timestamps_synthetic=synthetic_ts,
        input_report=input_report,
        warnings=tuple(warnings),
    )
