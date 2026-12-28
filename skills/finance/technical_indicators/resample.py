# SPDX-License-Identifier: MIT

"""Deterministic multi-timeframe OHLCV resampling for finance/technical_indicators."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from .normalizer import Candle, NormalizationError, NormalizedSeries

TIMEFRAME_SECONDS: Dict[str, int] = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "4h": 14400,
    "6h": 21600,
    "12h": 43200,
    "1d": 86400,
    "1w": 604800,
}


def _bucket_key(ts_ms: int, target_tf: str) -> int:
    if target_tf == "1w":
        dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        monday = dt.date() - timedelta(days=dt.weekday())
        start = datetime(monday.year, monday.month, monday.day, tzinfo=timezone.utc)
        return int(start.timestamp() * 1000)
    bucket_ms = TIMEFRAME_SECONDS[target_tf] * 1000
    return (ts_ms // bucket_ms) * bucket_ms


def resample_series(
    series: NormalizedSeries, target_timeframe: str
) -> NormalizedSeries:
    """Aggregate normalized candles into a higher timeframe bucket."""
    tf = str(target_timeframe or "").strip().lower()
    if tf not in TIMEFRAME_SECONDS:
        supported = ", ".join(TIMEFRAME_SECONDS.keys())
        raise NormalizationError(
            "invalid_params",
            f"Unsupported resample timeframe {target_timeframe!r}. Supported: {supported}.",
        )

    if series.timestamps_synthetic:
        raise NormalizationError(
            "invalid_params",
            "Cannot resample close-only series without real timestamps.",
        )

    source_tf = series.interval.lower()
    if source_tf in TIMEFRAME_SECONDS:
        if TIMEFRAME_SECONDS[tf] < TIMEFRAME_SECONDS[source_tf]:
            raise NormalizationError(
                "invalid_params",
                f"Cannot resample from {source_tf!r} down to smaller timeframe {tf!r}.",
            )
        if TIMEFRAME_SECONDS[tf] == TIMEFRAME_SECONDS[source_tf]:
            return series

    buckets: Dict[int, List[Candle]] = {}
    for candle in series.candles:
        key = _bucket_key(candle.ts_ms, tf)
        buckets.setdefault(key, []).append(candle)

    aggregated: List[Candle] = []
    bucket_counts: List[int] = []
    for key in sorted(buckets.keys()):
        group = buckets[key]
        bucket_counts.append(len(group))
        op = group[0].open
        hi = max(c.high for c in group)
        lo = min(c.low for c in group)
        cl = group[-1].close
        vol: Optional[Decimal]
        if all(c.volume is not None for c in group):
            vol = sum((c.volume for c in group if c.volume is not None), Decimal(0))
        else:
            vol = None
        aggregated.append(
            Candle(
                ts_ms=group[-1].ts_ms,
                as_of=group[-1].as_of,
                open=op,
                high=hi,
                low=lo,
                close=cl,
                volume=vol,
                has_ohlc=series.has_ohlc,
            )
        )

    warnings = list(series.warnings)
    if len(bucket_counts) >= 2:
        expected_bars = max(bucket_counts[:-1])
        if expected_bars > 1 and bucket_counts[-1] < expected_bars:
            warnings.append(
                f"Trailing {tf} resampled bucket is partial "
                f"({bucket_counts[-1]}/{expected_bars} source bars)."
            )

    report = dict(series.input_report)
    report["resampled_from"] = series.interval
    report["resampled_to"] = tf
    report["resampled_candles"] = len(aggregated)

    volumes_present = [c.volume for c in aggregated if c.volume is not None]
    vol_avail = bool(
        len(volumes_present) == len(aggregated) and any(v > 0 for v in volumes_present)
    )

    last = aggregated[-1]
    return NormalizedSeries(
        candles=tuple(aggregated),
        interval=tf,
        as_of=last.as_of,
        last_close=last.close,
        has_ohlc=series.has_ohlc,
        volume_available=vol_avail,
        timestamps_synthetic=False,
        input_report=report,
        warnings=tuple(warnings),
    )
