# SPDX-License-Identifier: MIT

"""Deterministic interpretation, regime classification, and confluence layer."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .indicators import (
    _validate_period,
    compute_atr_series,
    compute_bollinger_series,
    compute_ema_series,
    compute_fibonacci_retracement,
    compute_macd_series,
    compute_rsi_series,
    compute_sma_series,
    compute_support_resistance,
    format_decimal_str,
)
from .normalizer import NormalizedSeries

DEFAULT_THRESHOLDS: Dict[str, float] = {
    "rsi_overbought": 70.0,
    "rsi_near_overbought": 65.0,
    "rsi_oversold": 30.0,
    "rsi_near_oversold": 35.0,
    "rsi_bullish_mid": 50.0,
    "adx_strong_trend": 25.0,
    "adx_weak_trend": 20.0,
    "stoch_overbought": 80.0,
    "stoch_oversold": 20.0,
    "cci_overbought": 100.0,
    "cci_oversold": -100.0,
    "williams_overbought": -20.0,
    "williams_oversold": -80.0,
    "mfi_overbought": 80.0,
    "mfi_oversold": 20.0,
    "vol_high_pct": 75.0,
    "vol_low_pct": 25.0,
    "vol_ratio_above": 1.2,
    "vol_ratio_below": 0.8,
}


def _resolve_thresholds(params: Mapping[str, Any]) -> Dict[str, float]:
    merged = dict(DEFAULT_THRESHOLDS)
    custom = params.get("thresholds")
    if isinstance(custom, Mapping):
        for key, val in custom.items():
            if (
                key in merged
                and isinstance(val, (int, float))
                and not isinstance(val, bool)
            ):
                merged[key] = float(val)
    return merged


def _find_swings(
    values: Sequence[Decimal], wing: int = 2
) -> Tuple[List[int], List[int]]:
    highs: List[int] = []
    lows: List[int] = []
    for i in range(wing, len(values) - wing):
        v = values[i]
        if all(v >= values[j] for j in range(i - wing, i + wing + 1) if j != i) and any(
            v > values[j] for j in range(i - wing, i + wing + 1) if j != i
        ):
            highs.append(i)
        if all(v <= values[j] for j in range(i - wing, i + wing + 1) if j != i) and any(
            v < values[j] for j in range(i - wing, i + wing + 1) if j != i
        ):
            lows.append(i)
    return highs, lows


def _detect_divergences(
    closes: Sequence[Decimal],
    rsi_series: Sequence[Optional[Decimal]],
    macd_hist: Sequence[Optional[Decimal]],
) -> List[Dict[str, Any]]:
    divergences: List[Dict[str, Any]] = []
    if len(closes) < 15:
        return divergences

    lookback = min(len(closes), 60)
    offset = len(closes) - lookback
    window_closes = closes[offset:]
    hi_swings, lo_swings = _find_swings(window_closes, wing=2)

    for ind_name, series in (("rsi", rsi_series), ("macd_histogram", macd_hist)):
        if len(hi_swings) >= 2:
            i1 = offset + hi_swings[-2]
            i2 = offset + hi_swings[-1]
            v1, v2 = series[i1], series[i2]
            if (
                v1 is not None
                and v2 is not None
                and closes[i2] > closes[i1]
                and v2 < v1
            ):
                divergences.append(
                    {
                        "indicator": ind_name,
                        "type": "bearish_divergence",
                        "bars_apart": i2 - i1,
                    }
                )
        if len(lo_swings) >= 2:
            i1 = offset + lo_swings[-2]
            i2 = offset + lo_swings[-1]
            v1, v2 = series[i1], series[i2]
            if (
                v1 is not None
                and v2 is not None
                and closes[i2] < closes[i1]
                and v2 > v1
            ):
                divergences.append(
                    {
                        "indicator": ind_name,
                        "type": "bullish_divergence",
                        "bars_apart": i2 - i1,
                    }
                )

    return divergences


def _detect_ma_cross(
    fast_series: Sequence[Optional[Decimal]],
    slow_series: Sequence[Optional[Decimal]],
    pair_label: str,
) -> Dict[str, Any]:
    n = len(fast_series)
    for i in range(n - 1, 0, -1):
        f_cur, s_cur = fast_series[i], slow_series[i]
        f_prev, s_prev = fast_series[i - 1], slow_series[i - 1]
        if None in (f_cur, s_cur, f_prev, s_prev):
            continue
        assert f_cur is not None and s_cur is not None
        assert f_prev is not None and s_prev is not None
        if f_prev <= s_prev and f_cur > s_cur:
            return {"type": "golden_cross", "bars_ago": n - 1 - i, "pair": pair_label}
        if f_prev >= s_prev and f_cur < s_cur:
            return {"type": "death_cross", "bars_ago": n - 1 - i, "pair": pair_label}
    return {"type": "none", "bars_ago": None, "pair": pair_label}


def _volatility_percentile(
    series: NormalizedSeries,
    computed: Mapping[str, Any],
    thresholds: Mapping[str, float],
) -> Dict[str, Any]:
    candles = series.candles
    closes = [c.close for c in candles]
    pct_values: List[Decimal] = []
    if series.has_ohlc and len(candles) >= 15:
        _, pct_s = compute_atr_series(candles, 14)
        pct_values = [v for v in pct_s if v is not None]
    if not pct_values and len(closes) >= 20:
        _, _, _, _, bw_s = compute_bollinger_series(closes, 20)
        pct_values = [v for v in bw_s if v is not None]

    if len(pct_values) < 2:
        bb = computed.get("bollinger")
        if isinstance(bb, dict) and "bandwidth" in bb:
            return {"state": "normal", "percentile": 50}
        return {"state": "unknown", "percentile": None}

    cur = pct_values[-1]
    below_or_eq = sum(1 for x in pct_values if x <= cur)
    percentile = int(round((below_or_eq / len(pct_values)) * 100))
    if percentile >= thresholds["vol_high_pct"]:
        state = "high"
    elif percentile <= thresholds["vol_low_pct"]:
        state = "low"
    else:
        state = "normal"
    return {"state": state, "percentile": percentile}


def build_readings_and_analysis(
    series: NormalizedSeries,
    computed: Mapping[str, Any],
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """Build deterministic per-indicator readings and high-level analysis summary."""
    cfg = dict(params or {})
    th = _resolve_thresholds(cfg)
    candles = series.candles
    closes = [c.close for c in candles]
    n = len(candles)
    last_close = candles[-1].close

    readings: Dict[str, str] = {}
    votes: List[str] = []  # "bullish" | "bearish" | "neutral"

    # 1. RSI reading
    rsi_period = _validate_period("rsi_period", cfg.get("rsi_period", 14), minimum=1)
    rsi_series = compute_rsi_series(closes, rsi_period)
    rsi_entry = computed.get("rsi")
    if isinstance(rsi_entry, dict) and isinstance(rsi_entry.get("value"), (int, float)):
        rv = float(rsi_entry["value"])
        if rv >= th["rsi_overbought"]:
            readings["rsi"] = "overbought"
            votes.append("bullish")
        elif rv >= th["rsi_near_overbought"]:
            readings["rsi"] = "bullish_momentum_near_overbought"
            votes.append("bullish")
        elif rv <= th["rsi_oversold"]:
            readings["rsi"] = "oversold"
            votes.append("bearish")
        elif rv <= th["rsi_near_oversold"]:
            readings["rsi"] = "bearish_momentum_near_oversold"
            votes.append("bearish")
        elif rv > th["rsi_bullish_mid"]:
            readings["rsi"] = "bullish_momentum"
            votes.append("bullish")
        elif rv < th["rsi_bullish_mid"]:
            readings["rsi"] = "bearish_momentum"
            votes.append("bearish")
        else:
            readings["rsi"] = "neutral"
            votes.append("neutral")

    # 2. MACD reading
    macd_fast = _validate_period("macd_fast", cfg.get("macd_fast", 12), minimum=1)
    macd_slow = _validate_period("macd_slow", cfg.get("macd_slow", 26), minimum=2)
    macd_sig = _validate_period("macd_signal", cfg.get("macd_signal", 9), minimum=1)
    if macd_fast >= macd_slow:
        raise ValueError("macd_fast must be strictly less than macd_slow")
    _, _, macd_hist = compute_macd_series(closes, macd_fast, macd_slow, macd_sig)
    macd_entry = computed.get("macd")
    if isinstance(macd_entry, dict) and "line" in macd_entry:
        recent_cross = None
        valid_hist = [h for h in macd_hist if h is not None]
        if len(valid_hist) >= 2:
            tail_h = valid_hist[-4:]
            for idx in range(1, len(tail_h)):
                if tail_h[idx - 1] <= 0 and tail_h[idx] > 0:
                    recent_cross = "bullish_cross_recent"
                elif tail_h[idx - 1] >= 0 and tail_h[idx] < 0:
                    recent_cross = "bearish_cross_recent"
        if recent_cross:
            readings["macd"] = recent_cross
            votes.append("bullish" if recent_cross.startswith("bullish") else "bearish")
        elif macd_entry["line"] > macd_entry["signal_line"]:
            readings["macd"] = "bullish_above_signal"
            votes.append("bullish")
        elif macd_entry["line"] < macd_entry["signal_line"]:
            readings["macd"] = "bearish_below_signal"
            votes.append("bearish")
        else:
            readings["macd"] = "neutral"
            votes.append("neutral")

    # 3. Bollinger reading
    bb = computed.get("bollinger")
    if isinstance(bb, dict) and "upper" in bb:
        lc = float(last_close)
        if lc > bb["upper"]:
            readings["bollinger"] = "above_upper_band"
            votes.append("bullish")
        elif lc < bb["lower"]:
            readings["bollinger"] = "below_lower_band"
            votes.append("bearish")
        elif lc > bb["middle"]:
            readings["bollinger"] = "upper_half_of_band"
            votes.append("bullish")
        elif lc < bb["middle"]:
            readings["bollinger"] = "lower_half_of_band"
            votes.append("bearish")
        else:
            readings["bollinger"] = "at_middle_band"
            votes.append("neutral")

    # 4. ADX reading
    adx_entry = computed.get("adx")
    adx_strong = False
    if isinstance(adx_entry, dict) and "adx" in adx_entry:
        av = float(adx_entry["adx"])
        if av >= th["adx_strong_trend"]:
            readings["adx"] = "strong_trend"
            adx_strong = True
        elif av >= th["adx_weak_trend"]:
            readings["adx"] = "moderate_trend"
        else:
            readings["adx"] = "weak_or_ranging"
        if adx_entry["plus_di"] > adx_entry["minus_di"]:
            votes.append("bullish")
        elif adx_entry["minus_di"] > adx_entry["plus_di"]:
            votes.append("bearish")
        else:
            votes.append("neutral")

    # 5. MA stack reading
    sma_entry = computed.get("sma")
    ma_bull = False
    ma_bear = False
    if isinstance(sma_entry, dict):
        num_keys = sorted((int(k) for k in sma_entry.keys() if k.isdigit()))
        if len(num_keys) >= 2:
            vals = [float(sma_entry[str(k)]) for k in num_keys]
            suffix = "_".join(str(k) for k in num_keys)
            if all(vals[i] > vals[i + 1] for i in range(len(vals) - 1)):
                readings["ma_stack"] = f"bullish_alignment_{suffix}"
                ma_bull = True
                votes.append("bullish")
            elif all(vals[i] < vals[i + 1] for i in range(len(vals) - 1)):
                readings["ma_stack"] = f"bearish_alignment_{suffix}"
                ma_bear = True
                votes.append("bearish")
            else:
                readings["ma_stack"] = f"mixed_alignment_{suffix}"
                votes.append("neutral")

    # 6. EMA directional vote
    ema_entry = computed.get("ema")
    if isinstance(ema_entry, dict):
        ekeys = sorted(int(k) for k in ema_entry.keys() if k.isdigit())
        if len(ekeys) >= 2:
            fast_v = float(ema_entry[str(ekeys[0])])
            slow_v = float(ema_entry[str(ekeys[1])])
            if fast_v > slow_v:
                readings["ema"] = f"bullish_{ekeys[0]}_above_{ekeys[1]}"
                votes.append("bullish")
            elif fast_v < slow_v:
                readings["ema"] = f"bearish_{ekeys[0]}_below_{ekeys[1]}"
                votes.append("bearish")
            else:
                readings["ema"] = "neutral"
                votes.append("neutral")

    # 7. OBV reading
    obv_entry = computed.get("obv")
    if isinstance(obv_entry, dict) and obv_entry.get("status") != "not_available":
        slope_key = next((k for k in obv_entry if k.startswith("slope_")), None)
        slope = obv_entry.get(slope_key) if slope_key else "flat"
        price_up = n >= 2 and closes[-1] > closes[max(0, n - 21)]
        price_dn = n >= 2 and closes[-1] < closes[max(0, n - 21)]
        if slope == "rising" and price_up:
            readings["obv"] = "confirming_uptrend"
            votes.append("bullish")
        elif slope == "falling" and price_dn:
            readings["obv"] = "confirming_downtrend"
            votes.append("bearish")
        elif slope == "rising":
            readings["obv"] = "accumulation_divergence"
            votes.append("neutral")
        elif slope == "falling":
            readings["obv"] = "distribution_divergence"
            votes.append("neutral")
        else:
            readings["obv"] = "flat"
            votes.append("neutral")

    # 8. Parabolic SAR / Stochastic / CCI / Williams / MFI / CMF readings
    sar_entry = computed.get("parabolic_sar")
    if isinstance(sar_entry, dict) and sar_entry.get("trend") in ("bullish", "bearish"):
        readings["parabolic_sar"] = f"{sar_entry['trend']}_trend"
        votes.append(sar_entry["trend"])

    stoch_entry = computed.get("stochastic")
    if isinstance(stoch_entry, dict) and "k" in stoch_entry:
        kv = float(stoch_entry["k"])
        if kv >= th["stoch_overbought"]:
            readings["stochastic"] = "overbought"
        elif kv <= th["stoch_oversold"]:
            readings["stochastic"] = "oversold"
        else:
            readings["stochastic"] = "neutral"

    cci_entry = computed.get("cci")
    if isinstance(cci_entry, dict) and "value" in cci_entry:
        cv = float(cci_entry["value"])
        if cv >= th["cci_overbought"]:
            readings["cci"] = "overbought"
        elif cv <= th["cci_oversold"]:
            readings["cci"] = "oversold"
        else:
            readings["cci"] = "neutral"

    wr_entry = computed.get("williams_r")
    if isinstance(wr_entry, dict) and "value" in wr_entry:
        wv = float(wr_entry["value"])
        if wv >= th["williams_overbought"]:
            readings["williams_r"] = "overbought"
        elif wv <= th["williams_oversold"]:
            readings["williams_r"] = "oversold"
        else:
            readings["williams_r"] = "neutral"

    mfi_entry = computed.get("mfi")
    if isinstance(mfi_entry, dict) and "value" in mfi_entry:
        mv = float(mfi_entry["value"])
        if mv >= th["mfi_overbought"]:
            readings["mfi"] = "overbought"
        elif mv <= th["mfi_oversold"]:
            readings["mfi"] = "oversold"
        else:
            readings["mfi"] = "neutral"

    # Regime classification
    bull_votes = votes.count("bullish")
    bear_votes = votes.count("bearish")
    neutral_votes = votes.count("neutral")
    total_votes = len(votes)
    confluence_score = (
        round((bull_votes - bear_votes) / total_votes, 4) if total_votes else 0.0
    )

    # Trend regime
    if ma_bull or (
        isinstance(adx_entry, dict)
        and "plus_di" in adx_entry
        and adx_strong
        and adx_entry["plus_di"] > adx_entry["minus_di"]
    ):
        trend_regime = "uptrend"
    elif ma_bear or (
        isinstance(adx_entry, dict)
        and "plus_di" in adx_entry
        and adx_strong
        and adx_entry["minus_di"] > adx_entry["plus_di"]
    ):
        trend_regime = "downtrend"
    elif bull_votes > bear_votes + 1:
        trend_regime = "uptrend"
    elif bear_votes > bull_votes + 1:
        trend_regime = "downtrend"
    else:
        trend_regime = "range"

    # Momentum regime
    rsi_last = rsi_series[-1]
    macd_last = macd_hist[-1]
    if (
        rsi_last is not None
        and float(rsi_last) >= 60
        and (macd_last is None or macd_last > 0)
    ):
        momentum_regime = "strong"
    elif (
        rsi_last is not None
        and float(rsi_last) <= 40
        and (macd_last is None or macd_last < 0)
    ):
        momentum_regime = "weak"
    elif (rsi_last is not None and float(rsi_last) > 50) or (
        macd_last is not None and macd_last > 0
    ):
        momentum_regime = "positive"
    elif (rsi_last is not None and float(rsi_last) < 50) or (
        macd_last is not None and macd_last < 0
    ):
        momentum_regime = "negative"
    else:
        momentum_regime = "neutral"

    # Volatility regime
    vol_regime = _volatility_percentile(series, computed, th)

    # Volume regime
    if not series.volume_available:
        volume_regime = "not_available"
    else:
        vsr = computed.get("volume_sma_ratio")
        if isinstance(vsr, dict) and "ratio" in vsr:
            ratio = float(vsr["ratio"])
        else:
            vols = [c.volume or Decimal(0) for c in candles]
            if len(vols) >= 20:
                sma_v = compute_sma_series(vols, 20)[-1]
                ratio = float(vols[-1] / sma_v) if sma_v and sma_v > 0 else 1.0
            else:
                ratio = 1.0
        if ratio >= th["vol_ratio_above"]:
            volume_regime = "above_average"
        elif ratio <= th["vol_ratio_below"]:
            volume_regime = "below_average"
        else:
            volume_regime = "normal"

    # MA golden/death cross recency
    if n >= 200:
        ma_cross = _detect_ma_cross(
            compute_sma_series(closes, 50),
            compute_sma_series(closes, 200),
            "sma_50_200",
        )
    elif n >= 26:
        ma_cross = _detect_ma_cross(
            compute_ema_series(closes, 12),
            compute_ema_series(closes, 26),
            "ema_12_26",
        )
    else:
        ma_cross = {"type": "none", "bars_ago": None, "pair": None}

    # Support/Resistance and Fibonacci levels
    if series.has_ohlc and n >= 7:
        sr = compute_support_resistance(candles)
        support_levels = [format_decimal_str(x) for x in sr["support"]]
        resistance_levels = [format_decimal_str(x) for x in sr["resistance"]]
    else:
        support_levels = []
        resistance_levels = []

    if series.has_ohlc and n >= 5:
        fib_raw = compute_fibonacci_retracement(candles)
        fib_out: Dict[str, Any] = {
            "direction": fib_raw["direction"],
            "swing_low": format_decimal_str(fib_raw["swing_low"]),
            "swing_high": format_decimal_str(fib_raw["swing_high"]),
            "retrace_382": format_decimal_str(fib_raw["retrace_382"]),
            "retrace_618": format_decimal_str(fib_raw["retrace_618"]),
        }
    else:
        fib_out = {}

    divergences = _detect_divergences(closes, rsi_series, macd_hist)

    # Deterministic template summary (descriptive only; never buy/sell)
    parts: List[str] = []
    if trend_regime == "uptrend":
        parts.append("Uptrend with strong ADX" if adx_strong else "Uptrend structure")
    elif trend_regime == "downtrend":
        parts.append(
            "Downtrend with strong ADX" if adx_strong else "Downtrend structure"
        )
    else:
        parts.append("Range-bound price structure")

    rsi_label = readings.get("rsi")
    if rsi_label:
        parts.append(f"momentum {momentum_regime} (RSI: {rsi_label.replace('_', ' ')})")
    else:
        parts.append(f"momentum {momentum_regime}")

    bb_label = readings.get("bollinger")
    if bb_label:
        parts.append(f"price in {bb_label.replace('_', ' ')}")

    if volume_regime == "above_average":
        parts.append("volume above average")
    elif volume_regime == "below_average":
        parts.append("volume below average")
    elif volume_regime == "not_available":
        parts.append("volume data unavailable")

    summary = "; ".join(parts) + "."

    analysis = {
        "trend_regime": trend_regime,
        "momentum_regime": momentum_regime,
        "volatility_regime": vol_regime,
        "volume_regime": volume_regime,
        "divergences": divergences,
        "ma_cross": ma_cross,
        "support_levels": support_levels,
        "resistance_levels": resistance_levels,
        "fibonacci": fib_out,
        "confluence": {
            "bullish": bull_votes,
            "bearish": bear_votes,
            "neutral": neutral_votes,
            "score": confluence_score,
        },
        "summary": summary,
    }
    return readings, analysis
