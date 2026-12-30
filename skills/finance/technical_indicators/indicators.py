# SPDX-License-Identifier: MIT

"""Deterministic Decimal technical indicator calculations."""

from __future__ import annotations

from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from .normalizer import Candle, DECIMAL_CTX, NormalizedSeries, to_decimal

DEFAULT_PRECISION = 6
MAX_INDICATOR_PERIOD = 2000
MAX_SERIES_TAIL = 500

CORE_INDICATORS = ("sma", "ema", "rsi", "macd", "bollinger", "atr")
ALL_INDICATORS = (
    "sma",
    "ema",
    "wma",
    "macd",
    "adx",
    "parabolic_sar",
    "ichimoku",
    "rsi",
    "stochastic",
    "stoch_rsi",
    "cci",
    "williams_r",
    "roc",
    "bollinger",
    "atr",
    "keltner",
    "realized_volatility",
    "max_drawdown",
    "obv",
    "vwap",
    "mfi",
    "volume_sma_ratio",
    "cmf",
    "pivots",
    "support_resistance",
    "fibonacci",
    "high_low_distance",
)

_ANNUALIZATION_BY_INTERVAL: Dict[str, int] = {
    "1m": 525600,
    "3m": 175200,
    "5m": 105120,
    "15m": 35040,
    "30m": 17520,
    "1h": 8760,
    "2h": 4380,
    "4h": 2190,
    "6h": 1460,
    "12h": 730,
    "1d": 252,
    "1w": 52,
}


def round_number(
    value: Decimal, precision: int = DEFAULT_PRECISION
) -> Union[int, float]:
    """Round Decimal deterministically for JSON output."""
    if value == 0:
        return 0
    abs_v = abs(value)
    ctx_prec = max(DECIMAL_CTX.prec, abs(value.adjusted()) + precision + 4)
    with localcontext(Context(prec=ctx_prec, rounding=ROUND_HALF_EVEN)):
        if abs_v >= Decimal(1):
            quantum = Decimal(10) ** (-precision)
            rounded = value.quantize(quantum, rounding=ROUND_HALF_EVEN)
        else:
            exp = value.adjusted() - precision + 1
            quantum = Decimal(10) ** exp
            rounded = value.quantize(quantum, rounding=ROUND_HALF_EVEN)
        if rounded == rounded.to_integral_value():
            return int(rounded)
        return float(rounded)


def format_decimal_str(value: Decimal, precision: int = 2) -> str:
    """Format Decimal as fixed-scale string for support/resistance/fib levels."""
    if value == 0:
        return "0"
    ctx_prec = max(DECIMAL_CTX.prec, abs(value.adjusted()) + max(4, precision) + 4)
    with localcontext(Context(prec=ctx_prec, rounding=ROUND_HALF_EVEN)):
        if abs(value) >= Decimal(1):
            quantum = Decimal(10) ** (-precision)
            return str(value.quantize(quantum, rounding=ROUND_HALF_EVEN))
        exp = value.adjusted() - max(4, precision) + 1
        quantum = Decimal(10) ** exp
        return str(value.quantize(quantum, rounding=ROUND_HALF_EVEN))


def _tail_values(
    series: Sequence[Optional[Decimal]],
    tail: int,
    precision: int,
) -> List[Optional[Union[int, float]]]:
    if tail <= 0:
        return []
    return [
        None if item is None else round_number(item, precision)
        for item in series[-tail:]
    ]


def _validate_period(
    name: str, value: Any, *, minimum: int = 1, maximum: int = MAX_INDICATOR_PERIOD
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def _not_available(reason: str) -> Dict[str, Any]:
    return {"status": "not_available", "reason": reason}


# ---------------------------------------------------------------------------
# Trend Indicators
# ---------------------------------------------------------------------------


def compute_sma_series(
    values: Sequence[Decimal], period: int
) -> List[Optional[Decimal]]:
    _validate_period("sma_period", period, minimum=1)
    n = len(values)
    out: List[Optional[Decimal]] = [None] * n
    if n < period:
        return out
    with localcontext(DECIMAL_CTX):
        p_dec = Decimal(period)
        window_sum = sum(values[:period], Decimal(0))
        out[period - 1] = window_sum / p_dec
        for i in range(period, n):
            window_sum += values[i] - values[i - period]
            out[i] = window_sum / p_dec
    return out


def compute_ema_series(
    values: Sequence[Decimal], period: int
) -> List[Optional[Decimal]]:
    _validate_period("ema_period", period, minimum=1)
    n = len(values)
    out: List[Optional[Decimal]] = [None] * n
    if n < period:
        return out
    with localcontext(DECIMAL_CTX):
        p_dec = Decimal(period)
        k = Decimal(2) / (p_dec + Decimal(1))
        one_minus_k = Decimal(1) - k
        seed = sum(values[:period], Decimal(0)) / p_dec
        out[period - 1] = seed
        prev = seed
        for i in range(period, n):
            prev = values[i] * k + prev * one_minus_k
            out[i] = prev
    return out


def compute_wma_series(
    values: Sequence[Decimal], period: int
) -> List[Optional[Decimal]]:
    _validate_period("wma_period", period, minimum=1)
    n = len(values)
    out: List[Optional[Decimal]] = [None] * n
    if n < period:
        return out
    with localcontext(DECIMAL_CTX):
        denom = Decimal(period * (period + 1) // 2)
        weights = [Decimal(w) for w in range(1, period + 1)]
        for i in range(period - 1, n):
            window = values[i - period + 1 : i + 1]
            weighted_sum = sum((w * v for w, v in zip(weights, window)), Decimal(0))
            out[i] = weighted_sum / denom
    return out


def compute_macd_series(
    closes: Sequence[Decimal],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Tuple[List[Optional[Decimal]], List[Optional[Decimal]], List[Optional[Decimal]]]:
    _validate_period("macd_fast", fast, minimum=1)
    _validate_period("macd_slow", slow, minimum=2)
    _validate_period("macd_signal", signal, minimum=1)
    if fast >= slow:
        raise ValueError("macd_fast must be strictly less than macd_slow")

    n = len(closes)
    line: List[Optional[Decimal]] = [None] * n
    sig_out: List[Optional[Decimal]] = [None] * n
    hist_out: List[Optional[Decimal]] = [None] * n

    ema_fast = compute_ema_series(closes, fast)
    ema_slow = compute_ema_series(closes, slow)

    with localcontext(DECIMAL_CTX):
        valid_macd: List[Decimal] = []
        valid_indices: List[int] = []
        for i in range(n):
            ef = ema_fast[i]
            es = ema_slow[i]
            if ef is not None and es is not None:
                val = ef - es
                line[i] = val
                valid_macd.append(val)
                valid_indices.append(i)

        if len(valid_macd) < signal:
            return line, sig_out, hist_out

        sig_vals = compute_ema_series(valid_macd, signal)
        for pos, idx in enumerate(valid_indices):
            sv = sig_vals[pos]
            lv = line[idx]
            if sv is not None and lv is not None:
                sig_out[idx] = sv
                hist_out[idx] = lv - sv

    return line, sig_out, hist_out


def compute_adx_series(
    candles: Sequence[Candle], period: int = 14
) -> Tuple[List[Optional[Decimal]], List[Optional[Decimal]], List[Optional[Decimal]]]:
    """Wilder's ADX, +DI, -DI. Requires `2 * period` OHLC candles."""
    _validate_period("adx_period", period, minimum=2)
    n = len(candles)
    adx_out: List[Optional[Decimal]] = [None] * n
    plus_di_out: List[Optional[Decimal]] = [None] * n
    minus_di_out: List[Optional[Decimal]] = [None] * n
    if n < 2 * period:
        return adx_out, plus_di_out, minus_di_out

    with localcontext(DECIMAL_CTX):
        p_dec = Decimal(period)
        p_minus_1 = Decimal(period - 1)
        trs: List[Decimal] = [Decimal(0)]
        plus_dms: List[Decimal] = [Decimal(0)]
        minus_dms: List[Decimal] = [Decimal(0)]

        for i in range(1, n):
            cur = candles[i]
            prev = candles[i - 1]
            tr = max(
                cur.high - cur.low,
                abs(cur.high - prev.close),
                abs(cur.low - prev.close),
            )
            up_move = cur.high - prev.high
            down_move = prev.low - cur.low
            pdm = up_move if (up_move > down_move and up_move > 0) else Decimal(0)
            mdm = down_move if (down_move > up_move and down_move > 0) else Decimal(0)
            trs.append(tr)
            plus_dms.append(pdm)
            minus_dms.append(mdm)

        sm_tr = sum(trs[1 : period + 1], Decimal(0))
        sm_pdm = sum(plus_dms[1 : period + 1], Decimal(0))
        sm_mdm = sum(minus_dms[1 : period + 1], Decimal(0))

        dx_vals: List[Decimal] = []

        def _di_and_dx(
            tr_s: Decimal, pdm_s: Decimal, mdm_s: Decimal
        ) -> Tuple[Decimal, Decimal, Decimal]:
            pdi = (Decimal(100) * pdm_s / tr_s) if tr_s > 0 else Decimal(0)
            mdi = (Decimal(100) * mdm_s / tr_s) if tr_s > 0 else Decimal(0)
            denom = pdi + mdi
            dx = (Decimal(100) * abs(pdi - mdi) / denom) if denom > 0 else Decimal(0)
            return pdi, mdi, dx

        pdi0, mdi0, dx0 = _di_and_dx(sm_tr, sm_pdm, sm_mdm)
        plus_di_out[period] = pdi0
        minus_di_out[period] = mdi0
        dx_vals.append(dx0)

        for i in range(period + 1, n):
            sm_tr = sm_tr - (sm_tr / p_dec) + trs[i]
            sm_pdm = sm_pdm - (sm_pdm / p_dec) + plus_dms[i]
            sm_mdm = sm_mdm - (sm_mdm / p_dec) + minus_dms[i]
            pdi, mdi, dx = _di_and_dx(sm_tr, sm_pdm, sm_mdm)
            plus_di_out[i] = pdi
            minus_di_out[i] = mdi
            dx_vals.append(dx)
            if len(dx_vals) == period:
                adx_seed = sum(dx_vals, Decimal(0)) / p_dec
                adx_out[i] = adx_seed
            elif len(dx_vals) > period:
                prev_adx = adx_out[i - 1]
                assert prev_adx is not None
                adx_out[i] = (prev_adx * p_minus_1 + dx) / p_dec

    return adx_out, plus_di_out, minus_di_out


def compute_parabolic_sar(
    candles: Sequence[Candle],
    step: Decimal = Decimal("0.02"),
    max_af: Decimal = Decimal("0.2"),
) -> Tuple[List[Optional[Decimal]], str, Decimal]:
    """Wilder Parabolic SAR. Returns (sar_series, last_trend, last_af)."""
    if step <= 0 or max_af <= 0 or step > max_af:
        raise ValueError("Require 0 < sar_step <= sar_max")
    n = len(candles)
    out: List[Optional[Decimal]] = [None] * n
    if n < 2:
        return out, "neutral", step

    with localcontext(DECIMAL_CTX):
        bullish = candles[1].close >= candles[0].close
        af = step
        if bullish:
            sar = candles[0].low
            ep = candles[1].high
        else:
            sar = candles[0].high
            ep = candles[1].low
        out[1] = sar

        for i in range(2, n):
            cur = candles[i]
            sar = sar + af * (ep - sar)
            if bullish:
                sar = min(sar, candles[i - 1].low, candles[i - 2].low)
                if cur.low < sar:
                    bullish = False
                    sar = max(ep, cur.high, candles[i - 1].high)
                    ep = cur.low
                    af = step
                else:
                    if cur.high > ep:
                        ep = cur.high
                        af = min(max_af, af + step)
            else:
                sar = max(sar, candles[i - 1].high, candles[i - 2].high)
                if cur.high > sar:
                    bullish = True
                    sar = min(ep, cur.low, candles[i - 1].low)
                    ep = cur.high
                    af = step
                else:
                    if cur.low < ep:
                        ep = cur.low
                        af = min(max_af, af + step)
            out[i] = sar

    return out, ("bullish" if bullish else "bearish"), af


def compute_ichimoku(
    candles: Sequence[Candle],
    tenkan: int = 9,
    kijun: int = 26,
    senkou_b: int = 52,
    displacement: int = 26,
) -> Dict[str, Any]:
    _validate_period("ichimoku_tenkan", tenkan, minimum=1)
    _validate_period("ichimoku_kijun", kijun, minimum=1)
    _validate_period("ichimoku_senkou_b", senkou_b, minimum=1)
    _validate_period("ichimoku_displacement", displacement, minimum=1)

    with localcontext(DECIMAL_CTX):

        def _mid(period: int) -> Decimal:
            window = candles[-period:]
            return (max(c.high for c in window) + min(c.low for c in window)) / Decimal(
                2
            )

        tenkan_val = _mid(tenkan)
        kijun_val = _mid(kijun)
        senkou_a = (tenkan_val + kijun_val) / Decimal(2)
        senkou_b_val = _mid(senkou_b)
        chikou_val = candles[-1].close
        out: Dict[str, Any] = {
            "tenkan_sen": tenkan_val,
            "kijun_sen": kijun_val,
            "senkou_span_a": senkou_a,
            "senkou_span_b": senkou_b_val,
            "chikou_span": chikou_val,
        }
        if len(candles) > displacement:
            out["chikou_ref_close"] = candles[-1 - displacement].close
        return out


# ---------------------------------------------------------------------------
# Momentum Indicators
# ---------------------------------------------------------------------------


def compute_rsi_series(
    closes: Sequence[Decimal], period: int = 14
) -> List[Optional[Decimal]]:
    _validate_period("rsi_period", period, minimum=1)
    n = len(closes)
    out: List[Optional[Decimal]] = [None] * n
    if n < period + 1:
        return out
    with localcontext(DECIMAL_CTX):
        p_dec = Decimal(period)
        p_minus_1 = Decimal(period - 1)
        gains: List[Decimal] = []
        losses: List[Decimal] = []
        for i in range(1, period + 1):
            diff = closes[i] - closes[i - 1]
            gains.append(diff if diff > 0 else Decimal(0))
            losses.append(-diff if diff < 0 else Decimal(0))

        avg_gain = sum(gains, Decimal(0)) / p_dec
        avg_loss = sum(losses, Decimal(0)) / p_dec

        def _rsi(ag: Decimal, al: Decimal) -> Decimal:
            if al == 0 and ag == 0:
                return Decimal(50)
            if al == 0:
                return Decimal(100)
            rs = ag / al
            return Decimal(100) - (Decimal(100) / (Decimal(1) + rs))

        out[period] = _rsi(avg_gain, avg_loss)
        for i in range(period + 1, n):
            diff = closes[i] - closes[i - 1]
            gain = diff if diff > 0 else Decimal(0)
            loss = -diff if diff < 0 else Decimal(0)
            avg_gain = (avg_gain * p_minus_1 + gain) / p_dec
            avg_loss = (avg_loss * p_minus_1 + loss) / p_dec
            out[i] = _rsi(avg_gain, avg_loss)
    return out


def compute_stochastic_series(
    candles: Sequence[Candle],
    k_period: int = 14,
    k_smooth: int = 3,
    d_period: int = 3,
) -> Tuple[List[Optional[Decimal]], List[Optional[Decimal]]]:
    _validate_period("stoch_k_period", k_period, minimum=1)
    _validate_period("stoch_k_smooth", k_smooth, minimum=1)
    _validate_period("stoch_d_period", d_period, minimum=1)

    n = len(candles)
    k_out: List[Optional[Decimal]] = [None] * n
    d_out: List[Optional[Decimal]] = [None] * n
    req = k_period + k_smooth + d_period - 2
    if n < req:
        return k_out, d_out

    with localcontext(DECIMAL_CTX):
        raw_k: List[Decimal] = []
        raw_indices: List[int] = []
        for i in range(k_period - 1, n):
            window = candles[i - k_period + 1 : i + 1]
            hh = max(c.high for c in window)
            ll = min(c.low for c in window)
            span = hh - ll
            val = (
                (candles[i].close - ll) / span * Decimal(100)
                if span > 0
                else Decimal(50)
            )
            raw_k.append(val)
            raw_indices.append(i)

        smooth_k = compute_sma_series(raw_k, k_smooth)
        valid_k: List[Decimal] = []
        valid_k_indices: List[int] = []
        for pos, idx in enumerate(raw_indices):
            kv = smooth_k[pos]
            if kv is not None:
                k_out[idx] = kv
                valid_k.append(kv)
                valid_k_indices.append(idx)

        d_vals = compute_sma_series(valid_k, d_period)
        for pos, idx in enumerate(valid_k_indices):
            if d_vals[pos] is not None:
                d_out[idx] = d_vals[pos]

    return k_out, d_out


def compute_stoch_rsi_series(
    closes: Sequence[Decimal],
    rsi_period: int = 14,
    stoch_period: int = 14,
    k_smooth: int = 3,
    d_period: int = 3,
) -> Tuple[List[Optional[Decimal]], List[Optional[Decimal]]]:
    _validate_period("stoch_rsi_period", rsi_period, minimum=1)
    _validate_period("stoch_period", stoch_period, minimum=1)
    _validate_period("stoch_k_smooth", k_smooth, minimum=1)
    _validate_period("stoch_d_period", d_period, minimum=1)

    n = len(closes)
    k_out: List[Optional[Decimal]] = [None] * n
    d_out: List[Optional[Decimal]] = [None] * n
    rsi_series = compute_rsi_series(closes, rsi_period)
    valid_rsi = [v for v in rsi_series if v is not None]
    valid_indices = [i for i, v in enumerate(rsi_series) if v is not None]

    if len(valid_rsi) < stoch_period + k_smooth + d_period - 2:
        return k_out, d_out

    with localcontext(DECIMAL_CTX):
        raw_sr: List[Decimal] = []
        raw_idx: List[int] = []
        for pos in range(stoch_period - 1, len(valid_rsi)):
            w = valid_rsi[pos - stoch_period + 1 : pos + 1]
            hi = max(w)
            lo = min(w)
            span = hi - lo
            val = (
                (valid_rsi[pos] - lo) / span * Decimal(100) if span > 0 else Decimal(50)
            )
            raw_sr.append(val)
            raw_idx.append(valid_indices[pos])

        smooth_k = compute_sma_series(raw_sr, k_smooth)
        vk: List[Decimal] = []
        vk_idx: List[int] = []
        for pos, idx in enumerate(raw_idx):
            kv = smooth_k[pos]
            if kv is not None:
                k_out[idx] = kv
                vk.append(kv)
                vk_idx.append(idx)

        d_vals = compute_sma_series(vk, d_period)
        for pos, idx in enumerate(vk_idx):
            if d_vals[pos] is not None:
                d_out[idx] = d_vals[pos]

    return k_out, d_out


def compute_cci_series(
    candles: Sequence[Candle], period: int = 20
) -> List[Optional[Decimal]]:
    _validate_period("cci_period", period, minimum=1)
    n = len(candles)
    out: List[Optional[Decimal]] = [None] * n
    if n < period:
        return out
    with localcontext(DECIMAL_CTX):
        p_dec = Decimal(period)
        const = Decimal("0.015")
        tps = [(c.high + c.low + c.close) / Decimal(3) for c in candles]
        sma_tp = compute_sma_series(tps, period)
        for i in range(period - 1, n):
            mid = sma_tp[i]
            assert mid is not None
            window = tps[i - period + 1 : i + 1]
            md = sum((abs(x - mid) for x in window), Decimal(0)) / p_dec
            out[i] = (tps[i] - mid) / (const * md) if md > 0 else Decimal(0)
    return out


def compute_williams_r_series(
    candles: Sequence[Candle], period: int = 14
) -> List[Optional[Decimal]]:
    _validate_period("williams_period", period, minimum=1)
    n = len(candles)
    out: List[Optional[Decimal]] = [None] * n
    if n < period:
        return out
    with localcontext(DECIMAL_CTX):
        for i in range(period - 1, n):
            window = candles[i - period + 1 : i + 1]
            hh = max(c.high for c in window)
            ll = min(c.low for c in window)
            span = hh - ll
            out[i] = (
                ((hh - candles[i].close) / span) * Decimal(-100)
                if span > 0
                else Decimal(-50)
            )
    return out


def compute_roc_series(
    closes: Sequence[Decimal], period: int = 12
) -> List[Optional[Decimal]]:
    _validate_period("roc_period", period, minimum=1)
    n = len(closes)
    out: List[Optional[Decimal]] = [None] * n
    if n < period + 1:
        return out
    with localcontext(DECIMAL_CTX):
        for i in range(period, n):
            prev = closes[i - period]
            out[i] = (
                ((closes[i] - prev) / prev) * Decimal(100) if prev > 0 else Decimal(0)
            )
    return out


# ---------------------------------------------------------------------------
# Volatility Indicators
# ---------------------------------------------------------------------------


def compute_bollinger_series(
    closes: Sequence[Decimal],
    period: int = 20,
    std_mult: Decimal = Decimal(2),
) -> Tuple[
    List[Optional[Decimal]],
    List[Optional[Decimal]],
    List[Optional[Decimal]],
    List[Optional[Decimal]],
    List[Optional[Decimal]],
]:
    _validate_period("bollinger_period", period, minimum=2)
    if std_mult <= 0:
        raise ValueError("bollinger_std must be positive")
    n = len(closes)
    upper: List[Optional[Decimal]] = [None] * n
    middle: List[Optional[Decimal]] = [None] * n
    lower: List[Optional[Decimal]] = [None] * n
    pct_b: List[Optional[Decimal]] = [None] * n
    bw: List[Optional[Decimal]] = [None] * n
    if n < period:
        return upper, middle, lower, pct_b, bw

    with localcontext(DECIMAL_CTX):
        p_dec = Decimal(period)
        sma = compute_sma_series(closes, period)
        for i in range(period - 1, n):
            mid = sma[i]
            assert mid is not None
            window = closes[i - period + 1 : i + 1]
            var = sum((x - mid) * (x - mid) for x in window) / p_dec
            sd = var.sqrt() if var > 0 else Decimal(0)
            up = mid + std_mult * sd
            lo = mid - std_mult * sd
            upper[i] = up
            middle[i] = mid
            lower[i] = lo
            span = up - lo
            pct_b[i] = (closes[i] - lo) / span if span > 0 else Decimal("0.5")
            bw[i] = span / mid if mid > 0 else Decimal(0)
    return upper, middle, lower, pct_b, bw


def compute_atr_series(
    candles: Sequence[Candle],
    period: int = 14,
) -> Tuple[List[Optional[Decimal]], List[Optional[Decimal]]]:
    _validate_period("atr_period", period, minimum=1)
    n = len(candles)
    atr_out: List[Optional[Decimal]] = [None] * n
    pct_out: List[Optional[Decimal]] = [None] * n
    if n < period + 1:
        return atr_out, pct_out

    with localcontext(DECIMAL_CTX):
        p_dec = Decimal(period)
        p_minus_1 = Decimal(period - 1)
        trs: List[Decimal] = [Decimal(0)]
        for i in range(1, n):
            prev_c = candles[i - 1].close
            c = candles[i]
            tr = max(c.high - c.low, abs(c.high - prev_c), abs(c.low - prev_c))
            trs.append(tr)

        seed = sum(trs[1 : period + 1], Decimal(0)) / p_dec
        atr_out[period] = seed
        if candles[period].close > 0:
            pct_out[period] = (seed / candles[period].close) * Decimal(100)
        prev = seed
        for i in range(period + 1, n):
            prev = (prev * p_minus_1 + trs[i]) / p_dec
            atr_out[i] = prev
            if candles[i].close > 0:
                pct_out[i] = (prev / candles[i].close) * Decimal(100)
    return atr_out, pct_out


def compute_keltner_series(
    candles: Sequence[Candle],
    ema_period: int = 20,
    atr_period: int = 14,
    multiplier: Decimal = Decimal(2),
) -> Tuple[List[Optional[Decimal]], List[Optional[Decimal]], List[Optional[Decimal]]]:
    _validate_period("keltner_ema_period", ema_period, minimum=1)
    _validate_period("keltner_atr_period", atr_period, minimum=1)
    if multiplier <= 0:
        raise ValueError("keltner_multiplier must be positive")
    closes = [c.close for c in candles]
    mid_s = compute_ema_series(closes, ema_period)
    atr_s, _ = compute_atr_series(candles, atr_period)
    n = len(candles)
    upper: List[Optional[Decimal]] = [None] * n
    lower: List[Optional[Decimal]] = [None] * n
    with localcontext(DECIMAL_CTX):
        for i in range(n):
            if mid_s[i] is not None and atr_s[i] is not None:
                upper[i] = mid_s[i] + multiplier * atr_s[i]  # type: ignore[operator]
                lower[i] = mid_s[i] - multiplier * atr_s[i]  # type: ignore[operator]
    return upper, mid_s, lower


def compute_realized_volatility_series(
    closes: Sequence[Decimal],
    period: int = 20,
    annualization_periods: int = 252,
) -> List[Optional[Decimal]]:
    """Annualized log-return volatility (%) using sample std dev (ddof=1)."""
    _validate_period("vol_period", period, minimum=2)
    if annualization_periods < 1:
        raise ValueError("annualization_periods must be >= 1")
    n = len(closes)
    out: List[Optional[Decimal]] = [None] * n
    if n < period + 1:
        return out
    with localcontext(DECIMAL_CTX):
        returns: List[Decimal] = [Decimal(0)]
        for i in range(1, n):
            ratio = closes[i] / closes[i - 1]
            returns.append(ratio.ln())
        p_dec = Decimal(period)
        denom = Decimal(period - 1)
        ann_factor = Decimal(annualization_periods).sqrt() * Decimal(100)
        for i in range(period, n):
            window = returns[i - period + 1 : i + 1]
            mean_r = sum(window, Decimal(0)) / p_dec
            var = sum((r - mean_r) * (r - mean_r) for r in window) / denom
            sd = var.sqrt() if var > 0 else Decimal(0)
            out[i] = sd * ann_factor
    return out


def compute_max_drawdown(
    closes: Sequence[Decimal], period: Optional[int] = None
) -> Dict[str, Decimal]:
    if period is not None:
        _validate_period("drawdown_period", period, minimum=2)
        window = closes[-period:]
    else:
        window = closes
    with localcontext(DECIMAL_CTX):
        peak = window[0]
        max_dd = Decimal(0)
        max_peak = peak
        max_trough = peak
        for price in window:
            if price > peak:
                peak = price
            dd = ((peak - price) / peak) * Decimal(100) if peak > 0 else Decimal(0)
            if dd > max_dd:
                max_dd = dd
                max_peak = peak
                max_trough = price
        cur_dd = ((peak - window[-1]) / peak) * Decimal(100) if peak > 0 else Decimal(0)
        return {
            "max_drawdown_pct": max_dd,
            "current_drawdown_pct": cur_dd,
            "peak_price": max_peak,
            "trough_price": max_trough,
        }


# ---------------------------------------------------------------------------
# Volume Indicators
# ---------------------------------------------------------------------------


def compute_obv_series(candles: Sequence[Candle]) -> List[Decimal]:
    with localcontext(DECIMAL_CTX):
        out: List[Decimal] = [Decimal(0)]
        cur = Decimal(0)
        for i in range(1, len(candles)):
            vol = candles[i].volume or Decimal(0)
            if candles[i].close > candles[i - 1].close:
                cur += vol
            elif candles[i].close < candles[i - 1].close:
                cur -= vol
            out.append(cur)
        return out


def compute_vwap_series(
    candles: Sequence[Candle], period: Optional[int] = None
) -> List[Optional[Decimal]]:
    n = len(candles)
    if period is not None:
        _validate_period("vwap_period", period, minimum=1)
    out: List[Optional[Decimal]] = [None] * n
    with localcontext(DECIMAL_CTX):
        tp_vols: List[Decimal] = []
        vols: List[Decimal] = []
        run_num = Decimal(0)
        run_den = Decimal(0)
        for i, c in enumerate(candles):
            vol = c.volume or Decimal(0)
            tp = (c.high + c.low + c.close) / Decimal(3) if c.has_ohlc else c.close
            tp_v = tp * vol
            tp_vols.append(tp_v)
            vols.append(vol)
            run_num += tp_v
            run_den += vol
            if period is not None:
                if i >= period:
                    run_num -= tp_vols[i - period]
                    run_den -= vols[i - period]
                if i + 1 < period:
                    continue
            out[i] = (run_num / run_den) if run_den > 0 else None
    return out


def compute_mfi_series(
    candles: Sequence[Candle], period: int = 14
) -> List[Optional[Decimal]]:
    _validate_period("mfi_period", period, minimum=1)
    n = len(candles)
    out: List[Optional[Decimal]] = [None] * n
    if n < period + 1:
        return out
    with localcontext(DECIMAL_CTX):
        tps = [(c.high + c.low + c.close) / Decimal(3) for c in candles]
        pos_flows: List[Decimal] = [Decimal(0)]
        neg_flows: List[Decimal] = [Decimal(0)]
        for i in range(1, n):
            rmf = tps[i] * (candles[i].volume or Decimal(0))
            if tps[i] > tps[i - 1]:
                pos_flows.append(rmf)
                neg_flows.append(Decimal(0))
            elif tps[i] < tps[i - 1]:
                pos_flows.append(Decimal(0))
                neg_flows.append(rmf)
            else:
                pos_flows.append(Decimal(0))
                neg_flows.append(Decimal(0))

        for i in range(period, n):
            pf = sum(pos_flows[i - period + 1 : i + 1], Decimal(0))
            nf = sum(neg_flows[i - period + 1 : i + 1], Decimal(0))
            if pf == 0 and nf == 0:
                out[i] = Decimal(50)
            elif nf == 0:
                out[i] = Decimal(100)
            else:
                mr = pf / nf
                out[i] = Decimal(100) - (Decimal(100) / (Decimal(1) + mr))
    return out


def compute_cmf_series(
    candles: Sequence[Candle], period: int = 20
) -> List[Optional[Decimal]]:
    _validate_period("cmf_period", period, minimum=1)
    n = len(candles)
    out: List[Optional[Decimal]] = [None] * n
    if n < period:
        return out
    with localcontext(DECIMAL_CTX):
        mfvs: List[Decimal] = []
        vols: List[Decimal] = []
        for c in candles:
            span = c.high - c.low
            mfm = (
                ((c.close - c.low) - (c.high - c.close)) / span
                if span > 0
                else Decimal(0)
            )
            vol = c.volume or Decimal(0)
            mfvs.append(mfm * vol)
            vols.append(vol)
        for i in range(period - 1, n):
            v_sum = sum(vols[i - period + 1 : i + 1], Decimal(0))
            mfv_sum = sum(mfvs[i - period + 1 : i + 1], Decimal(0))
            out[i] = (mfv_sum / v_sum) if v_sum > 0 else Decimal(0)
    return out


# ---------------------------------------------------------------------------
# Structure Indicators
# ---------------------------------------------------------------------------


def compute_pivots(candles: Sequence[Candle]) -> Dict[str, Dict[str, Decimal]]:
    ref = candles[-2]
    with localcontext(DECIMAL_CTX):
        hi, lo, cl = ref.high, ref.low, ref.close
        rng = hi - lo
        pp = (hi + lo + cl) / Decimal(3)
        classic = {
            "pp": pp,
            "r1": Decimal(2) * pp - lo,
            "s1": Decimal(2) * pp - hi,
            "r2": pp + rng,
            "s2": pp - rng,
            "r3": hi + Decimal(2) * (pp - lo),
            "s3": lo - Decimal(2) * (hi - pp),
        }
        fib = {
            "pp": pp,
            "r1": pp + Decimal("0.382") * rng,
            "r2": pp + Decimal("0.618") * rng,
            "r3": pp + rng,
            "s1": pp - Decimal("0.382") * rng,
            "s2": pp - Decimal("0.618") * rng,
            "s3": pp - rng,
        }
        return {"classic": classic, "fibonacci": fib}


def _cluster_levels(
    levels: Sequence[Decimal], tol: Decimal = Decimal("0.005")
) -> List[Decimal]:
    if not levels:
        return []
    ordered = sorted(levels)
    clusters: List[List[Decimal]] = [[ordered[0]]]
    for lvl in ordered[1:]:
        anchor = sum(clusters[-1], Decimal(0)) / Decimal(len(clusters[-1]))
        if anchor > 0 and abs(lvl - anchor) / anchor <= tol:
            clusters[-1].append(lvl)
        else:
            clusters.append([lvl])
    # Rank by cluster size desc, return representative mean
    clusters.sort(key=lambda grp: len(grp), reverse=True)
    return [sum(grp, Decimal(0)) / Decimal(len(grp)) for grp in clusters]


def compute_support_resistance(
    candles: Sequence[Candle],
    *,
    lookback: int = 100,
    wing: int = 3,
    max_levels: int = 3,
) -> Dict[str, List[Decimal]]:
    _validate_period("sr_lookback", lookback, minimum=7)
    _validate_period("sr_wing", wing, minimum=1)
    window = candles[-lookback:]
    last_close = window[-1].close
    highs_raw: List[Decimal] = []
    lows_raw: List[Decimal] = []
    for i in range(wing, len(window) - wing):
        hi = window[i].high
        lo = window[i].low
        if all(hi >= window[j].high for j in range(i - wing, i + wing + 1) if j != i):
            highs_raw.append(hi)
        if all(lo <= window[j].low for j in range(i - wing, i + wing + 1) if j != i):
            lows_raw.append(lo)

    with localcontext(DECIMAL_CTX):
        supports = [
            lvl
            for lvl in _cluster_levels([x for x in lows_raw if x < last_close])
            if lvl < last_close
        ]
        resistances = [
            lvl
            for lvl in _cluster_levels([x for x in highs_raw if x > last_close])
            if lvl > last_close
        ]
        supports = sorted(supports, reverse=True)[:max_levels]
        resistances = sorted(resistances)[:max_levels]
        return {"support": supports, "resistance": resistances}


def compute_fibonacci_retracement(
    candles: Sequence[Candle], lookback: int = 50
) -> Dict[str, Any]:
    _validate_period("fib_lookback", lookback, minimum=5)
    window = candles[-lookback:]
    hi_idx = max(range(len(window)), key=lambda i: window[i].high)
    lo_idx = min(range(len(window)), key=lambda i: window[i].low)
    swing_high = window[hi_idx].high
    swing_low = window[lo_idx].low
    with localcontext(DECIMAL_CTX):
        diff = swing_high - swing_low
        if hi_idx >= lo_idx:
            direction = "upswing"
            levels = {
                "retrace_236": swing_high - Decimal("0.236") * diff,
                "retrace_382": swing_high - Decimal("0.382") * diff,
                "retrace_500": swing_high - Decimal("0.500") * diff,
                "retrace_618": swing_high - Decimal("0.618") * diff,
                "retrace_786": swing_high - Decimal("0.786") * diff,
            }
        else:
            direction = "downswing"
            levels = {
                "retrace_236": swing_low + Decimal("0.236") * diff,
                "retrace_382": swing_low + Decimal("0.382") * diff,
                "retrace_500": swing_low + Decimal("0.500") * diff,
                "retrace_618": swing_low + Decimal("0.618") * diff,
                "retrace_786": swing_low + Decimal("0.786") * diff,
            }
        return {
            "direction": direction,
            "swing_low": swing_low,
            "swing_high": swing_high,
            **levels,
        }


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------


def compute_indicators(
    series: NormalizedSeries,
    requested: Sequence[str],
    params: Optional[Dict[str, Any]] = None,
    *,
    precision: int = DEFAULT_PRECISION,
    series_tail: int = 0,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    """Compute requested indicators for a NormalizedSeries."""
    cfg = dict(params or {})
    candles = series.candles
    closes = [c.close for c in candles]
    n = len(candles)

    results: Dict[str, Any] = {}
    insufficient: List[Dict[str, Any]] = []
    warnings: List[str] = []

    def _add_insufficient(ind: str, req: int) -> None:
        insufficient.append({"indicator": ind, "required_candles": req, "available": n})

    for raw_name in requested:
        name = str(raw_name).strip().lower()

        if name in ("sma", "ema", "wma"):
            default_map = {"sma": [20, 50, 200], "ema": [12, 26], "wma": [20]}
            periods = cfg.get(f"{name}_periods", default_map[name])
            if isinstance(periods, int):
                periods = [periods]
            if not isinstance(periods, list) or not periods:
                raise ValueError(f"{name}_periods must be a non-empty list of integers")
            fn = {
                "sma": compute_sma_series,
                "ema": compute_ema_series,
                "wma": compute_wma_series,
            }[name]
            ma_out: Dict[str, Any] = {}
            ma_tails: Dict[str, Any] = {}
            for p in periods:
                _validate_period(f"{name}_period", p, minimum=1)
                if n < p:
                    _add_insufficient(f"{name}_{p}", p)
                    continue
                if n == p:
                    warnings.append(
                        f"{name}_{p} computed on exactly {p} candles; "
                        "value has minimal warm-up history"
                    )
                s = fn(closes, p)
                assert s[-1] is not None
                ma_out[str(p)] = round_number(s[-1], precision)
                if series_tail > 0:
                    ma_tails[str(p)] = _tail_values(s, series_tail, precision)
            if ma_out:
                if series_tail > 0:
                    ma_out["series"] = ma_tails
                results[name] = ma_out

        elif name == "rsi":
            period = cfg.get("rsi_period", 14)
            _validate_period("rsi_period", period, minimum=1)
            if n < period + 1:
                _add_insufficient("rsi", period + 1)
                continue
            s = compute_rsi_series(closes, period)
            assert s[-1] is not None
            entry: Dict[str, Any] = {
                "period": period,
                "value": round_number(s[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["rsi"] = entry

        elif name == "macd":
            fast = cfg.get("macd_fast", 12)
            slow = cfg.get("macd_slow", 26)
            signal = cfg.get("macd_signal", 9)
            _validate_period("macd_fast", fast, minimum=1)
            _validate_period("macd_slow", slow, minimum=2)
            _validate_period("macd_signal", signal, minimum=1)
            if fast >= slow:
                raise ValueError("macd_fast must be strictly less than macd_slow")
            req = slow + signal - 1
            if n < req:
                _add_insufficient("macd", req)
                continue
            line, sig_s, hist_s = compute_macd_series(closes, fast, slow, signal)
            assert (
                line[-1] is not None
                and sig_s[-1] is not None
                and hist_s[-1] is not None
            )
            entry = {
                "fast": fast,
                "slow": slow,
                "signal": signal,
                "line": round_number(line[-1], precision),
                "signal_line": round_number(sig_s[-1], precision),
                "histogram": round_number(hist_s[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = {
                    "line": _tail_values(line, series_tail, precision),
                    "signal_line": _tail_values(sig_s, series_tail, precision),
                    "histogram": _tail_values(hist_s, series_tail, precision),
                }
            results["macd"] = entry

        elif name == "adx":
            period = cfg.get("adx_period", 14)
            _validate_period("adx_period", period, minimum=2)
            if not series.has_ohlc:
                results["adx"] = _not_available("close_only_input")
                continue
            req = 2 * period
            if n < req:
                _add_insufficient("adx", req)
                continue
            adx_s, pdi_s, mdi_s = compute_adx_series(candles, period)
            assert (
                adx_s[-1] is not None
                and pdi_s[-1] is not None
                and mdi_s[-1] is not None
            )
            entry = {
                "period": period,
                "adx": round_number(adx_s[-1], precision),
                "plus_di": round_number(pdi_s[-1], precision),
                "minus_di": round_number(mdi_s[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = {
                    "adx": _tail_values(adx_s, series_tail, precision),
                    "plus_di": _tail_values(pdi_s, series_tail, precision),
                    "minus_di": _tail_values(mdi_s, series_tail, precision),
                }
            results["adx"] = entry

        elif name == "parabolic_sar":
            if not series.has_ohlc:
                results["parabolic_sar"] = _not_available("close_only_input")
                continue
            if n < 2:
                _add_insufficient("parabolic_sar", 2)
                continue
            step = to_decimal(cfg.get("sar_step", "0.02"), field="sar_step")
            max_af = to_decimal(cfg.get("sar_max", "0.2"), field="sar_max")
            sar_s, trend, af = compute_parabolic_sar(candles, step=step, max_af=max_af)
            assert sar_s[-1] is not None
            entry = {
                "value": round_number(sar_s[-1], precision),
                "trend": trend,
                "af": round_number(af, precision),
            }
            if series_tail > 0:
                entry["series"] = _tail_values(sar_s, series_tail, precision)
            results["parabolic_sar"] = entry

        elif name == "ichimoku":
            if not series.has_ohlc:
                results["ichimoku"] = _not_available("close_only_input")
                continue
            tenkan = _validate_period(
                "ichimoku_tenkan", cfg.get("ichimoku_tenkan", 9), minimum=1
            )
            kijun = _validate_period(
                "ichimoku_kijun", cfg.get("ichimoku_kijun", 26), minimum=1
            )
            senkou_b = _validate_period(
                "ichimoku_senkou_b", cfg.get("ichimoku_senkou_b", 52), minimum=1
            )
            disp = _validate_period(
                "ichimoku_displacement", cfg.get("ichimoku_displacement", 26), minimum=1
            )
            req = max(tenkan, kijun, senkou_b)
            if n < req:
                _add_insufficient("ichimoku", req)
                continue
            ichi = compute_ichimoku(candles, tenkan, kijun, senkou_b, disp)
            results["ichimoku"] = {
                k: round_number(v, precision) for k, v in ichi.items()
            }

        elif name == "stochastic":
            if not series.has_ohlc:
                results["stochastic"] = _not_available("close_only_input")
                continue
            kp = _validate_period(
                "stoch_k_period", cfg.get("stoch_k_period", 14), minimum=1
            )
            ks = _validate_period(
                "stoch_k_smooth", cfg.get("stoch_k_smooth", 3), minimum=1
            )
            dp = _validate_period(
                "stoch_d_period", cfg.get("stoch_d_period", 3), minimum=1
            )
            req = kp + ks + dp - 2
            if n < req:
                _add_insufficient("stochastic", req)
                continue
            k_s, d_s = compute_stochastic_series(candles, kp, ks, dp)
            assert k_s[-1] is not None and d_s[-1] is not None
            entry = {
                "k_period": kp,
                "k_smooth": ks,
                "d_period": dp,
                "k": round_number(k_s[-1], precision),
                "d": round_number(d_s[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = {
                    "k": _tail_values(k_s, series_tail, precision),
                    "d": _tail_values(d_s, series_tail, precision),
                }
            results["stochastic"] = entry

        elif name == "stoch_rsi":
            rp = _validate_period("rsi_period", cfg.get("rsi_period", 14), minimum=1)
            sp = _validate_period(
                "stoch_period", cfg.get("stoch_period", 14), minimum=1
            )
            ks = _validate_period(
                "stoch_k_smooth", cfg.get("stoch_k_smooth", 3), minimum=1
            )
            dp = _validate_period(
                "stoch_d_period", cfg.get("stoch_d_period", 3), minimum=1
            )
            req = rp + sp + ks + dp - 2
            if n < req:
                _add_insufficient("stoch_rsi", req)
                continue
            k_s, d_s = compute_stoch_rsi_series(closes, rp, sp, ks, dp)
            assert k_s[-1] is not None and d_s[-1] is not None
            entry = {
                "rsi_period": rp,
                "stoch_period": sp,
                "k": round_number(k_s[-1], precision),
                "d": round_number(d_s[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = {
                    "k": _tail_values(k_s, series_tail, precision),
                    "d": _tail_values(d_s, series_tail, precision),
                }
            results["stoch_rsi"] = entry

        elif name == "cci":
            if not series.has_ohlc:
                results["cci"] = _not_available("close_only_input")
                continue
            period = cfg.get("cci_period", 20)
            _validate_period("cci_period", period, minimum=1)
            if n < period:
                _add_insufficient("cci", period)
                continue
            s = compute_cci_series(candles, period)
            assert s[-1] is not None
            entry = {"period": period, "value": round_number(s[-1], precision)}
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["cci"] = entry

        elif name == "williams_r":
            if not series.has_ohlc:
                results["williams_r"] = _not_available("close_only_input")
                continue
            period = cfg.get("williams_period", 14)
            _validate_period("williams_period", period, minimum=1)
            if n < period:
                _add_insufficient("williams_r", period)
                continue
            s = compute_williams_r_series(candles, period)
            assert s[-1] is not None
            entry = {"period": period, "value": round_number(s[-1], precision)}
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["williams_r"] = entry

        elif name == "roc":
            period = cfg.get("roc_period", 12)
            _validate_period("roc_period", period, minimum=1)
            if n < period + 1:
                _add_insufficient("roc", period + 1)
                continue
            s = compute_roc_series(closes, period)
            assert s[-1] is not None
            entry = {"period": period, "value": round_number(s[-1], precision)}
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["roc"] = entry

        elif name == "bollinger":
            period = cfg.get("bollinger_period", 20)
            std_mult = to_decimal(cfg.get("bollinger_std", 2), field="bollinger_std")
            _validate_period("bollinger_period", period, minimum=2)
            if n < period:
                _add_insufficient("bollinger", period)
                continue
            up, mid, lo, pb, bw = compute_bollinger_series(closes, period, std_mult)
            assert (
                up[-1] is not None
                and mid[-1] is not None
                and lo[-1] is not None
                and pb[-1] is not None
                and bw[-1] is not None
            )
            entry = {
                "period": period,
                "std": round_number(std_mult, precision),
                "upper": round_number(up[-1], precision),
                "middle": round_number(mid[-1], precision),
                "lower": round_number(lo[-1], precision),
                "percent_b": round_number(pb[-1], precision),
                "bandwidth": round_number(bw[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = {
                    "upper": _tail_values(up, series_tail, precision),
                    "middle": _tail_values(mid, series_tail, precision),
                    "lower": _tail_values(lo, series_tail, precision),
                }
            results["bollinger"] = entry

        elif name == "atr":
            if not series.has_ohlc:
                results["atr"] = _not_available("close_only_input")
                continue
            period = cfg.get("atr_period", 14)
            _validate_period("atr_period", period, minimum=1)
            if n < period + 1:
                _add_insufficient("atr", period + 1)
                continue
            atr_s, pct_s = compute_atr_series(candles, period)
            assert atr_s[-1] is not None and pct_s[-1] is not None
            entry = {
                "period": period,
                "value": round_number(atr_s[-1], precision),
                "percent_of_price": round_number(pct_s[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = _tail_values(atr_s, series_tail, precision)
            results["atr"] = entry

        elif name == "keltner":
            if not series.has_ohlc:
                results["keltner"] = _not_available("close_only_input")
                continue
            ep = _validate_period(
                "keltner_ema_period", cfg.get("keltner_ema_period", 20), minimum=1
            )
            ap = _validate_period(
                "keltner_atr_period", cfg.get("keltner_atr_period", 14), minimum=1
            )
            mult = to_decimal(
                cfg.get("keltner_multiplier", 2), field="keltner_multiplier"
            )
            req = max(ep, ap + 1)
            if n < req:
                _add_insufficient("keltner", req)
                continue
            up, mid, lo = compute_keltner_series(candles, ep, ap, mult)
            assert up[-1] is not None and mid[-1] is not None and lo[-1] is not None
            results["keltner"] = {
                "ema_period": ep,
                "atr_period": ap,
                "multiplier": round_number(mult, precision),
                "upper": round_number(up[-1], precision),
                "middle": round_number(mid[-1], precision),
                "lower": round_number(lo[-1], precision),
            }

        elif name == "realized_volatility":
            period = _validate_period(
                "vol_period", cfg.get("vol_period", 20), minimum=2
            )
            ann = _validate_period(
                "annualization_periods",
                cfg.get(
                    "annualization_periods",
                    _ANNUALIZATION_BY_INTERVAL.get(series.interval.lower(), 252),
                ),
                minimum=1,
                maximum=1_000_000,
            )
            if n < period + 1:
                _add_insufficient("realized_volatility", period + 1)
                continue
            s = compute_realized_volatility_series(closes, period, ann)
            assert s[-1] is not None
            entry = {
                "period": period,
                "annualization_periods": ann,
                "annualized_pct": round_number(s[-1], precision),
            }
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["realized_volatility"] = entry

        elif name == "max_drawdown":
            dd_period_raw = cfg.get("drawdown_period")
            dd_period = (
                _validate_period("drawdown_period", dd_period_raw, minimum=2)
                if dd_period_raw is not None
                else None
            )
            req = dd_period if dd_period is not None else 2
            if n < req:
                _add_insufficient("max_drawdown", req)
                continue
            dd = compute_max_drawdown(closes, dd_period)
            results["max_drawdown"] = {
                k: round_number(v, precision) for k, v in dd.items()
            }

        elif name == "obv":
            if not series.volume_available:
                results["obv"] = _not_available("insufficient_volume_data")
                continue
            if n < 2:
                _add_insufficient("obv", 2)
                continue
            s = compute_obv_series(candles)
            slope_w = min(20, n - 1)
            diff = s[-1] - s[-1 - slope_w]
            slope = "rising" if diff > 0 else ("falling" if diff < 0 else "flat")
            entry = {
                "value": round_number(s[-1], precision),
                f"slope_{slope_w}": slope,
            }
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["obv"] = entry

        elif name == "vwap":
            if not series.volume_available:
                results["vwap"] = _not_available("insufficient_volume_data")
                continue
            vp_raw = cfg.get("vwap_period")
            vp = (
                _validate_period("vwap_period", vp_raw, minimum=1)
                if vp_raw is not None
                else None
            )
            req = vp if vp is not None else 1
            if n < req:
                _add_insufficient("vwap", req)
                continue
            s = compute_vwap_series(candles, vp)
            if s[-1] is None:
                results["vwap"] = _not_available("insufficient_volume_data")
                continue
            entry = {"period": vp, "value": round_number(s[-1], precision)}
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["vwap"] = entry

        elif name == "mfi":
            if not series.has_ohlc:
                results["mfi"] = _not_available("close_only_input")
                continue
            if not series.volume_available:
                results["mfi"] = _not_available("insufficient_volume_data")
                continue
            period = _validate_period(
                "mfi_period", cfg.get("mfi_period", 14), minimum=1
            )
            if n < period + 1:
                _add_insufficient("mfi", period + 1)
                continue
            s = compute_mfi_series(candles, period)
            assert s[-1] is not None
            entry = {"period": period, "value": round_number(s[-1], precision)}
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["mfi"] = entry

        elif name == "volume_sma_ratio":
            if not series.volume_available:
                results["volume_sma_ratio"] = _not_available("insufficient_volume_data")
                continue
            period = _validate_period(
                "vol_sma_period", cfg.get("vol_sma_period", 20), minimum=1
            )
            if n < period:
                _add_insufficient("volume_sma_ratio", period)
                continue
            vols = [c.volume or Decimal(0) for c in candles]
            vsma = compute_sma_series(vols, period)
            assert vsma[-1] is not None
            ratio = (vols[-1] / vsma[-1]) if vsma[-1] > 0 else Decimal(0)
            results["volume_sma_ratio"] = {
                "period": period,
                "volume": round_number(vols[-1], precision),
                "volume_sma": round_number(vsma[-1], precision),
                "ratio": round_number(ratio, precision),
            }

        elif name == "cmf":
            if not series.has_ohlc:
                results["cmf"] = _not_available("close_only_input")
                continue
            if not series.volume_available:
                results["cmf"] = _not_available("insufficient_volume_data")
                continue
            period = _validate_period(
                "cmf_period", cfg.get("cmf_period", 20), minimum=1
            )
            if n < period:
                _add_insufficient("cmf", period)
                continue
            s = compute_cmf_series(candles, period)
            assert s[-1] is not None
            entry = {"period": period, "value": round_number(s[-1], precision)}
            if series_tail > 0:
                entry["series"] = _tail_values(s, series_tail, precision)
            results["cmf"] = entry

        elif name == "pivots":
            if not series.has_ohlc:
                results["pivots"] = _not_available("close_only_input")
                continue
            if n < 2:
                _add_insufficient("pivots", 2)
                continue
            piv = compute_pivots(candles)
            results["pivots"] = {
                kind: {k: round_number(v, precision) for k, v in table.items()}
                for kind, table in piv.items()
            }

        elif name == "support_resistance":
            if not series.has_ohlc:
                results["support_resistance"] = _not_available("close_only_input")
                continue
            lookback = _validate_period(
                "sr_lookback", cfg.get("sr_lookback", 100), minimum=7
            )
            wing = _validate_period("sr_wing", cfg.get("sr_wing", 3), minimum=1)
            req = 2 * wing + 1
            if n < req:
                _add_insufficient("support_resistance", req)
                continue
            sr = compute_support_resistance(candles, lookback=lookback, wing=wing)
            results["support_resistance"] = {
                "support_levels": [round_number(x, precision) for x in sr["support"]],
                "resistance_levels": [
                    round_number(x, precision) for x in sr["resistance"]
                ],
            }

        elif name == "fibonacci":
            if not series.has_ohlc:
                results["fibonacci"] = _not_available("close_only_input")
                continue
            lookback = cfg.get("fib_lookback", 50)
            _validate_period("fib_lookback", lookback, minimum=5)
            if n < 5:
                _add_insufficient("fibonacci", 5)
                continue
            fib = compute_fibonacci_retracement(candles, lookback=lookback)
            results["fibonacci"] = {
                k: (v if isinstance(v, str) else round_number(v, precision))
                for k, v in fib.items()
            }

        elif name == "high_low_distance":
            period = cfg.get("hl_period", 252)
            _validate_period("hl_period", period, minimum=2)
            if n < 2:
                _add_insufficient("high_low_distance", 2)
                continue
            w = candles[-min(period, n) :]
            hi = max(c.high for c in w)
            lo = min(c.low for c in w)
            last_c = candles[-1].close
            with localcontext(DECIMAL_CTX):
                pct_hi = ((last_c - hi) / hi) * Decimal(100) if hi > 0 else Decimal(0)
                pct_lo = ((last_c - lo) / lo) * Decimal(100) if lo > 0 else Decimal(0)
            results["high_low_distance"] = {
                "lookback_bars": len(w),
                "high": round_number(hi, precision),
                "low": round_number(lo, precision),
                "pct_from_high": round_number(pct_hi, precision),
                "pct_from_low": round_number(pct_lo, precision),
            }

        else:
            raise ValueError(
                f"Unknown indicator {raw_name!r}. Supported: {', '.join(ALL_INDICATORS)}."
            )

    return results, insufficient, warnings
