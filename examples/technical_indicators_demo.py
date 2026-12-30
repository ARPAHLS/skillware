# SPDX-License-Identifier: MIT
"""Offline runnable demo for finance/technical_indicators.

Demonstrates asset-agnostic OHLCV normalization, indicator calculation,
multi-timeframe resampling, and descriptive market regime analysis with
zero network calls and zero API keys.

Run offline:
    python examples/technical_indicators_demo.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from skillware.core.loader import SkillLoader  # noqa: E402


def _make_equity_records(n: int = 60):
    rows = []
    price = 210.0
    for i in range(n):
        delta = 0.45 + 0.85 * math.sin(i * 0.45)
        o = round(price, 2)
        c = round(price + delta, 2)
        hi = round(max(o, c) + 1.1, 2)
        lo = round(min(o, c) - 0.9, 2)
        rows.append(
            {
                "Date": (
                    f"2026-10-{(i % 28) + 1:02d}"
                    if i < 28
                    else (
                        f"2026-11-{i - 27:02d}" if i < 58 else f"2026-12-{i - 57:02d}"
                    )
                ),
                "Open": o,
                "High": hi,
                "Low": lo,
                "Close": c,
                "Adj Close": round(c * 0.995, 2),
                "Volume": 42_000_000 + i * 250_000,
            }
        )
        price = c
    return rows


def run_demo() -> None:
    print("=== finance/technical_indicators Offline Demo ===")
    bundle = SkillLoader.load_skill("finance/technical_indicators")
    skill = bundle["class"]()

    # 1. Equities analyze flow (yfinance-style records)
    equity_rows = _make_equity_records(60)
    eq_res = skill.execute(
        {
            "action": "analyze",
            "symbol": "AAPL",
            "candles": equity_rows,
            "indicators": [
                "rsi",
                "macd",
                "bollinger",
                "atr",
                "adx",
                "obv",
                "sma",
                "ema",
            ],
            "params": {"sma_periods": [20, 50], "ema_periods": [12, 26]},
        }
    )
    print("\n1. Equity Records Analysis (AAPL):")
    print(
        f"   status={eq_res['status']} format={eq_res['input_report']['format_detected']} interval={eq_res['interval']}"
    )
    print(
        f"   trend_regime={eq_res['analysis']['trend_regime']} confluence={eq_res['analysis']['confluence']}"
    )
    print(f"   summary: {eq_res['analysis']['summary']}")

    # 2. Crypto 1h -> 4h resample flow (CCXT-style arrays)
    hourly_crypto = [
        [
            1764720000000 + i * 3_600_000,
            round(0.012 + i * 0.0001, 6),
            round(0.0124 + i * 0.0001, 6),
            round(0.0118 + i * 0.0001, 6),
            round(0.0122 + i * 0.0001, 6),
            8_000_000 + i * 100_000,
        ]
        for i in range(80)
    ]
    res_4h = skill.execute(
        {
            "action": "compute",
            "symbol": "DEGEN/USD",
            "candles": hourly_crypto,
            "resample": "4h",
            "indicators": ["rsi", "roc", "obv"],
        }
    )
    print("\n2. Resampled Crypto 1h -> 4h (DEGEN/USD):")
    print(
        f"   interval={res_4h['interval']} candles_used={res_4h['candles_used']} "
        f"rsi={res_4h['indicators']['rsi']['value']}"
    )

    # 3. Close-only graceful degradation
    closes_only = [100.0 + i * 0.5 for i in range(25)]
    co_res = skill.execute(
        {
            "action": "compute",
            "closes": closes_only,
            "indicators": ["rsi", "atr", "obv"],
        }
    )
    print("\n3. Close-Only Graceful Degradation:")
    print(
        f"   rsi={co_res['indicators']['rsi']['value']} "
        f"atr={co_res['indicators']['atr']['status']} "
        f"obv={co_res['indicators']['obv']['status']}"
    )
    print(f"   disclaimer={co_res['disclaimer']}")
    print("\nDemo completed successfully.")


if __name__ == "__main__":
    run_demo()
