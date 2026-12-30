# SPDX-License-Identifier: MIT

"""Bundle assurance tests for finance/technical_indicators (Commit 1 core)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import random
import pytest
import yaml

from skillware.core.base_skill import BaseSkill, SkillwareParamValidationError
from skillware.core.loader import SkillLoader
from .skill import TechnicalIndicatorsSkill

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def skill():
    return TechnicalIndicatorsSkill()


@pytest.fixture
def manifest():
    path = Path(__file__).resolve().parent / "manifest.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture
def parity_data():
    return json.loads((FIXTURES_DIR / "core_parity.json").read_text(encoding="utf-8"))


def _make_ohlcv_records(n: int = 40, start_price: float = 100.0):
    rows = []
    p = start_price
    for i in range(n):
        c = round(p + 0.3 + 0.5 * math.sin(i * 0.4), 4)
        o = round(p, 4)
        hi = round(max(o, c) + 0.6, 4)
        lo = round(min(o, c) - 0.5, 4)
        rows.append(
            {
                "Date": (
                    f"2026-10-{(i % 28) + 1:02d}" if i < 28 else f"2026-11-{i - 27:02d}"
                ),
                "Open": o,
                "High": hi,
                "Low": lo,
                "Close": c,
                "Adj Close": round(c * 0.99, 4),
                "Volume": 1_000_000 + i * 10_000,
            }
        )
        p = c
    return rows


def test_manifest_consistency_and_loader(skill, manifest):
    assert skill.manifest["name"] == manifest["name"] == "finance/technical_indicators"
    assert skill.manifest["requirements"] == []
    bundle = SkillLoader.load_skill("finance/technical_indicators")
    assert bundle["manifest"]["name"] == "finance/technical_indicators"
    assert issubclass(bundle["class"], BaseSkill)
    assert isinstance(bundle["instructions"], str) and bundle["instructions"].strip()
    assert isinstance(bundle["card"], dict)


@pytest.mark.parametrize(
    "dataset_name",
    ["trending_equity", "choppy_range", "volatile_crypto"],
)
def test_core_indicator_numeric_parity(skill, parity_data, dataset_name):
    ds = parity_data[dataset_name]
    out = skill.execute(
        {
            "action": "compute",
            "symbol": dataset_name,
            "candles": ds["candles"],
            "indicators": ["sma", "ema", "rsi", "macd", "bollinger", "atr"],
            "params": {"sma_periods": [20, 50], "ema_periods": [12, 26]},
            "precision": 8,
        }
    )
    assert out["status"] == "ok"
    assert out["candles_used"] == 50
    ind = out["indicators"]
    exp = ds["expected"]

    for key in ("20", "50"):
        assert math.isclose(ind["sma"][key], exp["sma"][key], rel_tol=1e-6)
    for key in ("12", "26"):
        assert math.isclose(ind["ema"][key], exp["ema"][key], rel_tol=1e-6)
    assert math.isclose(ind["rsi"]["value"], exp["rsi"], rel_tol=1e-6)
    for field in ("line", "signal_line", "histogram"):
        assert math.isclose(ind["macd"][field], exp["macd"][field], rel_tol=1e-6)
    for field in ("upper", "middle", "lower", "percent_b", "bandwidth"):
        assert math.isclose(
            ind["bollinger"][field], exp["bollinger"][field], rel_tol=1e-6
        )
    for field in ("value", "percent_of_price"):
        assert math.isclose(ind["atr"][field], exp["atr"][field], rel_tol=1e-6)


def test_input_shapes_all_six_normalized(skill):
    # 1. yfinance records + adj_close
    records = _make_ohlcv_records(35)
    r1 = skill.execute(
        {
            "action": "validate_input",
            "candles": records,
            "price_field": "adj_close",
        }
    )
    assert r1["status"] == "ok"
    assert r1["input_report"]["format_detected"] == "records_ohlcv"
    assert r1["input_report"]["price_field"] == "adj_close"
    assert r1["input_report"]["volume_available"] is True
    assert r1["as_of"] == "2026-11-07"

    # 2. compact JSON {t, o, h, l, c, v} with string numbers & epoch seconds
    compact = [
        {
            "t": 1762128000 + i * 3600,
            "o": str(100 + i * 0.1),
            "h": str(101 + i * 0.1),
            "l": str(99 + i * 0.1),
            "c": str(100.5 + i * 0.1),
            "v": str(5000 + i),
        }
        for i in range(25)
    ]
    r2 = skill.execute({"action": "validate_input", "candles": compact})
    assert r2["status"] == "ok"
    assert r2["input_report"]["format_detected"] == "compact_ohlcv"
    assert r2["interval"] == "1h"

    # 3. CCXT / Binance arrays (extra columns ignored)
    binance = [
        [
            1764720000000 + i * 3_600_000,
            "10.0",
            "10.5",
            "9.8",
            "10.2",
            "5000",
            0,
            "ignored",
        ]
        for i in range(25)
    ]
    r3 = skill.execute(
        {
            "action": "compute",
            "candles": binance,
            "indicators": ["sma"],
            "params": {"sma_periods": [20]},
        }
    )
    assert r3["status"] == "ok"
    assert r3["input_report"]["format_detected"] == "array_ohlcv"

    # 4. CoinGecko 5-element OHLC (no volume)
    cg = [
        [1764720000000 + i * 86_400_000, 100.0, 102.0, 99.0, 101.0] for i in range(25)
    ]
    r4 = skill.execute({"action": "validate_input", "candles": cg})
    assert r4["status"] == "ok"
    assert r4["input_report"]["format_detected"] == "coingecko_ohlc"
    assert r4["input_report"]["volume_available"] is False

    # 5. Close-only array (ATR degrades cleanly to not_available)
    closes = [100.0 + i * 0.5 for i in range(25)]
    r5 = skill.execute(
        {
            "action": "compute",
            "closes": closes,
            "indicators": ["rsi", "atr"],
        }
    )
    assert r5["status"] == "ok"
    assert r5["input_report"]["format_detected"] == "close_only"
    assert r5["indicators"]["atr"]["status"] == "not_available"
    assert "value" in r5["indicators"]["rsi"]

    # 6. CSV string with tz-aware timestamps
    csv_lines = ["Datetime,Open,High,Low,Close,Volume"]
    for i in range(25):
        csv_lines.append(
            f"2026-11-{(i % 28) + 1:02d}T10:00:00+02:00,100,102,99,101,1000"
        )
    r6 = skill.execute({"action": "validate_input", "csv": "\n".join(csv_lines)})
    assert r6["status"] == "ok"
    assert r6["input_report"]["format_detected"] == "csv_text"
    assert r6["as_of"].endswith("Z")


def test_sorting_dedupe_gaps_and_strict_mode(skill):
    rows = [
        [1764720000000 + 3 * 3600_000, 10, 11, 9, 10.5, 100],
        [1764720000000 + 0 * 3600_000, 10, 11, 9, 10.1, 100],
        [1764720000000 + 1 * 3600_000, 10, 11, 9, 10.2, 100],
        [1764720000000 + 1 * 3600_000, 10, 11, 9, 10.9, 200],  # duplicate: last wins
        [1764720000000 + 2 * 3600_000, 10, 11, 9, 10.3, 100],
        # gap before bar at +10h
        [1764720000000 + 10 * 3600_000, 10, 11, 9, 10.8, 100],
    ]
    res = skill.execute({"action": "validate_input", "candles": rows})
    assert res["status"] == "ok"
    assert res["candles_used"] == 5
    assert res["input_report"]["duplicates_dropped"] == 1
    assert res["input_report"]["out_of_order_fixed"] >= 1
    assert res["input_report"]["gaps_detected"] == 1
    assert res["input_report"]["largest_gap_seconds"] == 7 * 3600

    strict_res = skill.execute(
        {"action": "validate_input", "candles": rows, "strict": True}
    )
    assert strict_res["status"] == "error"
    assert strict_res["error_code"] == "non_monotonic_time"


def test_hostile_and_messy_inputs(skill):
    # Empty
    assert (
        skill.execute({"action": "validate_input", "candles": []})["error_code"]
        == "no_candles"
    )
    # None supplied
    assert skill.execute({"action": "validate_input"})["error_code"] == "no_candles"
    # Too large cap
    big = [100.0] * 15
    cap_err = skill.execute(
        {"action": "validate_input", "closes": big, "max_candles": 10}
    )
    assert cap_err["status"] == "error"
    assert cap_err["error_code"] == "input_too_large"

    # Bad rows dropped in default mode, fails in strict mode
    messy = [
        [1764720000000, "NaN", 10, 9, 9.5, 100],
        [1764720003600, 10, "inf", 9, 9.5, 100],
        [1764720007200, 10, 11, -1, 9.5, 100],
        [1764720010800, 10, 9, 11, 9.5, 100],  # high < low
        [1764720014400, 10, 11, 9, 12, 100],  # close > high
        [1764720018000, True, 11, 9, 10, 100],  # bool
        [1764720021600, 10, 11, 9, 10.5, 0],  # valid zero-volume row
        [1764720025200, 10.5, 11.5, 10, 11.0, 0],
    ]
    clean = skill.execute({"action": "validate_input", "candles": messy})
    assert clean["status"] == "ok"
    assert clean["candles_used"] == 2
    assert clean["input_report"]["invalid_rows_dropped"] == 6
    assert clean["input_report"]["volume_available"] is False

    # All invalid
    all_bad = skill.execute({"action": "validate_input", "candles": messy[:4]})
    assert all_bad["status"] == "error"
    assert all_bad["error_code"] == "all_rows_invalid"

    # Schema rejection: direct validate_params raises; execute() fails closed
    with pytest.raises(SkillwareParamValidationError):
        skill.validate_params({"action": "compute", "candles": "not-a-list"})
    schema_err = skill.execute({"action": "compute", "candles": "not-a-list"})
    assert schema_err["status"] == "error"
    assert schema_err["error_code"] == "invalid_params"

    non_dict_err = skill.execute(["not", "a", "dict"])  # type: ignore[arg-type]
    assert non_dict_err["status"] == "error"
    assert non_dict_err["error_code"] == "invalid_params"


def test_insufficient_data_boundaries_and_partial_status(skill):
    # n = 14 -> rsi(14) needs 15, sma(20) needs 20, ema(12) needs 12
    closes_14 = [100.0 + i for i in range(14)]
    res = skill.execute(
        {
            "action": "compute",
            "closes": closes_14,
            "indicators": ["ema", "rsi", "sma"],
            "params": {"ema_periods": [12], "sma_periods": [14, 20], "rsi_period": 14},
        }
    )
    assert res["status"] == "partial"
    assert "12" in res["indicators"]["ema"]
    assert "14" in res["indicators"]["sma"]
    missing_names = {row["indicator"] for row in res["insufficient_data"]}
    assert missing_names == {"rsi", "sma_20"}

    # Exact boundary n = 15 -> rsi(14) succeeds
    closes_15 = [100.0 + i for i in range(15)]
    res15 = skill.execute(
        {"action": "compute", "closes": closes_15, "indicators": ["rsi"]}
    )
    assert res15["status"] == "ok"
    assert res15["indicators"]["rsi"]["value"] == 100

    # Too few for any indicator
    too_short = skill.execute(
        {"action": "compute", "closes": [100.0, 101.0], "indicators": ["rsi", "macd"]}
    )
    assert too_short["status"] == "error"
    assert too_short["error_code"] == "insufficient_for_any_indicator"


def test_determinism_and_shuffled_order(skill, parity_data):
    candles = list(parity_data["trending_equity"]["candles"])
    shuffled = list(candles)
    random.Random(42).shuffle(shuffled)

    args1 = {
        "action": "compute",
        "candles": candles,
        "indicators": ["all"],
        "series_tail": 3,
    }
    args2 = {
        "action": "compute",
        "candles": shuffled,
        "indicators": ["all"],
        "series_tail": 3,
    }

    out1 = skill.execute(args1)
    out2 = skill.execute(args2)
    assert out1["indicators"] == out2["indicators"]
    assert out1["as_of"] == out2["as_of"]
    assert out1["last_close"] == out2["last_close"]
    assert json.dumps(out1, sort_keys=True) == json.dumps(
        skill.execute(args1), sort_keys=True
    )


def test_extended_indicators_parity_and_coverage(skill):
    ext = json.loads(
        (FIXTURES_DIR / "extended_parity.json").read_text(encoding="utf-8")
    )
    out = skill.execute(
        {
            "action": "compute",
            "candles": ext["candles"],
            "indicators": ["all"],
            "precision": 8,
        }
    )
    # sma_200 lacks 200 bars so status is partial while all other indicators succeed
    assert out["status"] == "partial"
    assert any(row["indicator"] == "sma_200" for row in out["insufficient_data"])

    ind = out["indicators"]
    exp = ext["expected"]
    assert math.isclose(ind["wma"]["20"], exp["wma_20"], rel_tol=1e-6)
    assert math.isclose(ind["roc"]["value"], exp["roc_12"], rel_tol=1e-6)
    assert math.isclose(ind["cci"]["value"], exp["cci_20"], rel_tol=1e-6)
    assert math.isclose(ind["williams_r"]["value"], exp["williams_r_14"], rel_tol=1e-6)
    assert math.isclose(ind["stochastic"]["k"], exp["stochastic"]["k"], rel_tol=1e-6)
    assert math.isclose(ind["stochastic"]["d"], exp["stochastic"]["d"], rel_tol=1e-6)
    for k in ("adx", "plus_di", "minus_di"):
        assert math.isclose(ind["adx"][k], exp["adx"][k], rel_tol=1e-6)
    assert math.isclose(ind["obv"]["value"], exp["obv"], rel_tol=1e-6)
    assert math.isclose(ind["cmf"]["value"], exp["cmf_20"], rel_tol=1e-6)
    assert math.isclose(ind["mfi"]["value"], exp["mfi_14"], rel_tol=1e-6)
    assert math.isclose(
        ind["realized_volatility"]["annualized_pct"],
        exp["realized_volatility_20"],
        rel_tol=1e-6,
    )

    for key in (
        "parabolic_sar",
        "ichimoku",
        "stoch_rsi",
        "keltner",
        "max_drawdown",
        "vwap",
        "volume_sma_ratio",
        "pivots",
        "support_resistance",
        "fibonacci",
        "high_low_distance",
    ):
        assert key in ind, f"Missing indicator {key}"


def test_volume_indicators_degrade_on_no_volume_coingecko(skill):
    cg = [
        [1764720000000 + i * 86_400_000, 100.0, 103.0, 98.0, 101.0 + i * 0.1]
        for i in range(30)
    ]
    out = skill.execute(
        {
            "action": "compute",
            "candles": cg,
            "indicators": ["obv", "vwap", "mfi", "volume_sma_ratio", "cmf", "rsi"],
        }
    )
    assert out["status"] == "ok"
    for v_ind in ("obv", "vwap", "mfi", "volume_sma_ratio", "cmf"):
        assert out["indicators"][v_ind]["status"] == "not_available"
        assert out["indicators"][v_ind]["reason"] == "insufficient_volume_data"
    assert "value" in out["indicators"]["rsi"]


def test_resample_multitimeframe_and_partial_trailing_bucket(skill):
    # 10 hours of 1h candles -> 2 full 4h buckets (4+4) + 1 partial trailing bucket (2)
    base_ts = 1764720000000  # divisible by 4h (14_400_000)
    hourly = [
        [
            base_ts + i * 3_600_000,
            100 + i,
            105 + i,
            95 + i,
            101 + i,
            1000 + i * 10,
        ]
        for i in range(10)
    ]
    res = skill.execute(
        {
            "action": "validate_input",
            "candles": hourly,
            "resample": "4h",
        }
    )
    assert res["status"] == "ok"
    assert res["interval"] == "4h"
    assert res["candles_used"] == 3
    assert res["input_report"]["resampled_from"] == "1h"
    assert res["input_report"]["resampled_to"] == "4h"
    assert any("partial" in w.lower() for w in res["warnings"])

    # 1d -> 1w resample on 21 daily bars
    daily = [
        [
            1730678400000 + i * 86_400_000,  # Monday 2024-11-04 UTC
            100 + i,
            104 + i,
            98 + i,
            102 + i,
            5000,
        ]
        for i in range(21)
    ]
    wk = skill.execute(
        {
            "action": "compute",
            "candles": daily,
            "resample": "1w",
            "indicators": ["roc"],
            "params": {"roc_period": 1},
        }
    )
    assert wk["status"] == "ok"
    assert wk["interval"] == "1w"
    assert wk["candles_used"] == 3

    # Cannot downsample 1d -> 1h
    bad_tf = skill.execute(
        {"action": "validate_input", "candles": daily, "resample": "1h"}
    )
    assert bad_tf["status"] == "error"
    assert bad_tf["error_code"] == "invalid_params"


def test_analyze_readings_regimes_confluence_and_disclaimer(skill):
    ext = json.loads(
        (FIXTURES_DIR / "extended_parity.json").read_text(encoding="utf-8")
    )
    out = skill.execute(
        {
            "action": "analyze",
            "symbol": "AAPL",
            "candles": ext["candles"],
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
    assert out["status"] == "ok"
    assert "readings" in out
    assert "analysis" in out
    analysis = out["analysis"]
    assert analysis["trend_regime"] == "uptrend"
    assert analysis["momentum_regime"] in ("strong", "positive")
    assert analysis["volatility_regime"]["state"] in ("low", "normal", "high")
    assert analysis["volume_regime"] in ("above_average", "normal", "below_average")
    assert isinstance(analysis["support_levels"], list)
    assert isinstance(analysis["resistance_levels"], list)
    assert "retrace_382" in analysis["fibonacci"]
    conf = analysis["confluence"]
    total = conf["bullish"] + conf["bearish"] + conf["neutral"]
    assert total > 0
    assert math.isclose(
        conf["score"], (conf["bullish"] - conf["bearish"]) / total, abs_tol=1e-4
    )
    summary_lower = analysis["summary"].lower()
    for forbidden in ("buy", "sell", "target price"):
        assert forbidden not in summary_lower
    assert (
        out["disclaimer"] == "Descriptive technical state only. Not investment advice."
    )


def test_threshold_boundaries_and_divergence_detection(skill):
    # Custom threshold override: rsi_overbought=55 on choppy range
    ext = json.loads(
        (FIXTURES_DIR / "extended_parity.json").read_text(encoding="utf-8")
    )
    out_custom = skill.execute(
        {
            "action": "analyze",
            "candles": ext["candles"],
            "indicators": ["rsi", "adx"],
            "params": {"thresholds": {"rsi_overbought": 55, "adx_strong_trend": 70}},
        }
    )
    assert out_custom["readings"]["rsi"] == "overbought"
    assert out_custom["readings"]["adx"] == "moderate_trend"

    # Constructed bearish divergence: two price peaks where 2nd peak > 1st peak,
    # while upward momentum slows so RSI at 2nd peak < RSI at 1st peak.
    closes = [100.0 + i * 0.2 for i in range(15)]  # warm-up
    # Peak 1: sharp surge to 120 then pullback to 108
    closes += [105.0, 110.0, 116.0, 120.0, 114.0, 109.0, 108.0]
    # Peak 2: slower grind to 122 then dip to 118
    closes += [110.0, 113.0, 116.0, 119.0, 121.0, 122.0, 120.0, 118.0]
    div_res = skill.execute(
        {
            "action": "analyze",
            "closes": closes,
            "indicators": ["rsi", "macd"],
        }
    )
    assert any(
        d["indicator"] == "rsi" and d["type"] == "bearish_divergence"
        for d in div_res["analysis"]["divergences"]
    )


def test_skill_context_audit_and_stress_20k_and_threads(tmp_path):
    import concurrent.futures
    import time
    from skillware import SkillContext, verify_audit_log

    log_path = tmp_path / "audit.jsonl"
    ctx = SkillContext(
        skills=["finance/technical_indicators"],
        audit_log_path=log_path,
    )
    candles_100 = [
        [
            1730419200000 + i * 86_400_000,
            100 + i * 0.2,
            102 + i * 0.2,
            99 + i * 0.2,
            101 + i * 0.2,
            1_000_000 + i * 1000,
        ]
        for i in range(100)
    ]
    res = ctx.execute(
        "finance/technical_indicators",
        {"action": "analyze", "symbol": "TEST", "candles": candles_100},
    )
    assert res["status"] == "partial"
    assert any(row["indicator"] == "sma_200" for row in res["insufficient_data"])
    assert verify_audit_log(log_path) is True

    # 20,000-candle performance + thread-safety check
    skill = TechnicalIndicatorsSkill()
    big = [
        [
            1700000000000 + i * 3_600_000,
            100.0 + (i % 50) * 0.1,
            102.0 + (i % 50) * 0.1,
            99.0 + (i % 50) * 0.1,
            101.0 + (i % 50) * 0.1,
            10000 + i,
        ]
        for i in range(20000)
    ]
    t0 = time.perf_counter()
    big_out = skill.execute(
        {"action": "analyze", "candles": big, "indicators": ["all"]}
    )
    elapsed = time.perf_counter() - t0
    assert big_out["status"] == "ok"
    assert big_out["candles_used"] == 20000
    assert elapsed < 15.0, f"20k run took too long: {elapsed:.2f}s"

    # Concurrent execution determinism
    small_payload = {
        "action": "analyze",
        "candles": candles_100,
        "indicators": ["all"],
    }
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        outs = list(pool.map(lambda _: skill.execute(small_payload), range(4)))
    baseline = json.dumps(outs[0], sort_keys=True)
    assert all(json.dumps(o, sort_keys=True) == baseline for o in outs[1:])

    # SkillContext accepts ["all"] cleanly
    ctx_all = ctx.execute(
        "finance/technical_indicators",
        {"action": "analyze", "candles": candles_100, "indicators": ["all"]},
    )
    assert ctx_all["status"] == "partial"


def test_review_regressions_large_volume_bad_epochs_and_invalid_params(skill):
    # 1. Meme-token volume 1e24 on OBV must not raise decimal.InvalidOperation
    meme_candles = [
        [
            1764720000000 + i * 3_600_000,
            1.0,
            1.1,
            0.9,
            1.0 + i * 0.01,
            1e24 + i * 1e20,
        ]
        for i in range(10)
    ]
    meme_out = skill.execute(
        {"action": "analyze", "candles": meme_candles, "indicators": ["obv", "vwap"]}
    )
    assert meme_out["status"] == "ok"
    assert meme_out["indicators"]["obv"]["value"] > 0

    # 2. Bogus huge epoch & leading None row drop cleanly in non-strict mode
    mixed = [
        None,
        [9999999999999999999, 10, 11, 9, 10.5, 100],
        [1764720000000, 10, 11, 9, 10.2, 100],
        [1764723600000, 10.2, 11.2, 9.8, 10.8, 150],
    ]
    dropped = skill.execute({"action": "validate_input", "candles": mixed})
    assert dropped["status"] == "ok"
    assert dropped["candles_used"] == 2
    assert dropped["input_report"]["invalid_rows_dropped"] == 2

    strict_bad = skill.execute(
        {"action": "validate_input", "candles": mixed[1:], "strict": True}
    )
    assert strict_bad["status"] == "error"
    assert strict_bad["error_code"] == "invalid_row"

    # 3. Invalid params (None, 0, bad types) fail closed with invalid_params
    for bad_req in (
        {
            "action": "compute",
            "candles": meme_candles,
            "indicators": ["stochastic"],
            "params": {"stoch_k_period": None},
        },
        {
            "action": "compute",
            "candles": meme_candles,
            "indicators": ["ichimoku"],
            "params": {"ichimoku_tenkan": None},
        },
        {
            "action": "analyze",
            "candles": meme_candles,
            "indicators": ["sma"],
            "params": {"sma_periods": [5], "rsi_period": 0},
        },
        {
            "action": "compute",
            "candles": meme_candles,
            "indicators": ["support_resistance"],
            "params": {"sr_wing": "bad"},
        },
    ):
        err = skill.execute(bad_req)
        assert err["status"] == "error"
        assert err["error_code"] == "invalid_params"

    # 4. Standalone path load works cleanly via _load_local_submodule
    bundle = SkillLoader.load_skill(str(Path(__file__).resolve().parent))
    assert bundle["manifest"]["name"] == "finance/technical_indicators"
