# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Offline mocked-HTTP tests for finance/token_ohlcv_feed (#526)."""

from __future__ import annotations

import json
import os
from unittest.mock import MagicMock

import pytest
import requests
import yaml

from skills.finance.token_ohlcv_feed.skill import (
    TokenOhlcvFeedSkill,
    _decimal_str,
    _normalize_candles,
)

TOKEN = "0x4ed4E862860beD51a9570b96d89aF5E1B0Efefed"
POOL = "0xc9034c3e7f58003e6ae0c8438e7c8f4598d5acaa"
POOL_B = "0x" + "b" * 40
POOL_C = "0x" + "c" * 40
NOW = 1_800_000_000
HOUR = 3600


class FakeResponse:
    def __init__(self, status_code=200, body=None, text=None):
        self.status_code = status_code
        if text is None:
            text = json.dumps(body if body is not None else {})
        self.text = text


def _ohlcv_body(rows, base="DEGEN", quote="WETH"):
    return {
        "data": {"attributes": {"ohlcv_list": rows}},
        "meta": {"base": {"symbol": base}, "quote": {"symbol": quote}},
    }


def _pools_body(entries):
    return {
        "data": [
            {
                "attributes": {
                    "address": address,
                    "name": name,
                    "reserve_in_usd": reserve,
                    "volume_usd": {"h24": volume},
                },
                "relationships": {"dex": {"data": {"id": "uniswap_v3_base"}}},
            }
            for address, name, reserve, volume in entries
        ]
    }


def _make_skill(*responses):
    skill = TokenOhlcvFeedSkill(clock=lambda: NOW)
    session = MagicMock()
    session.get.side_effect = list(responses)
    skill._session = session
    return skill, session


def _rows(count, start=NOW - 5 * HOUR, step=HOUR):
    return [
        [start + i * step, 1.0 + i, 2.0 + i, 0.5 + i, 1.5 + i, 100.0 + i]
        for i in range(count)
    ]


@pytest.fixture
def manifest():
    path = os.path.join(os.path.dirname(__file__), "manifest.yaml")
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


# ---------------------------------------------------------------- contract


def test_manifest_contract(manifest):
    skill = TokenOhlcvFeedSkill()
    assert skill.manifest["name"] == manifest["name"] == "finance/token_ohlcv_feed"
    assert manifest["version"] == "0.1.0"
    assert manifest["shape"] == "atomic"
    assert manifest["issuer"]["github"] == "latentloop712"
    props = manifest["parameters"]["properties"]
    assert props["action"]["enum"] == ["fetch", "resolve_pool"]
    assert props["source"]["enum"] == [
        "auto",
        "geckoterminal",
        "coingecko",
        "binance",
    ]
    assert "pair" in props
    assert manifest["parameters"]["required"] == ["action"]
    assert "constitution" in manifest


def test_skill_loader_can_import():
    from skillware.core.loader import SkillLoader

    bundle = SkillLoader.load_skill("finance/token_ohlcv_feed")
    assert bundle["manifest"]["name"] == "finance/token_ohlcv_feed"
    assert bundle["class"].__name__ == "TokenOhlcvFeedSkill"
    assert callable(bundle["class"]().execute)


# -------------------------------------------------------------- normalizer


def test_decimal_str_never_scientific():
    from decimal import Decimal

    assert _decimal_str(Decimal("1E-7")) == "0.0000001"
    assert _decimal_str(Decimal("1.2300")) == "1.23"
    assert _decimal_str(Decimal("5E+3")) == "5000"
    assert _decimal_str(Decimal("-0")) == "0"


def test_normalize_sorts_dedups_and_formats_utc():
    rows = [
        [NOW - 2 * HOUR, 3, 4, 2, 3, 30],
        [NOW - 4 * HOUR, 1, 2, 1, 1, 10],
        [NOW - 3 * HOUR, 2, 3, 1, 2, 20],
        [NOW - 3 * HOUR, 9, 9, 9, 9, 99],
    ]
    candles, dropped, gaps, stale = _normalize_candles(rows, HOUR, NOW)
    assert [c["o"] for c in candles] == ["1", "2", "3"]
    assert candles[0]["t"].endswith("Z") and "T" in candles[0]["t"]
    assert candles[1]["v"] == "20"  # first occurrence wins
    assert (dropped, gaps, stale) == (0, 0, False)


def test_normalize_drops_invalid_rows_and_counts():
    nan = float("nan")
    inf = float("inf")
    rows = [
        [NOW - 4 * HOUR, 1, 2, 1, 1, 10],
        [NOW - 3 * HOUR, nan, 2, 1, 1, 10],
        [NOW - 2 * HOUR, 1, inf, 1, 1, 10],
        [NOW - 1 * HOUR, 1, 2, 1, -1, 10],
        [NOW, 1, 2, 1, 1],
        ["bad", 1, 2, 1, 1, 10],
        None,
        [NOW - 5 * HOUR, 1, 2, 1, True, 10],
    ]
    candles, dropped, gaps, stale = _normalize_candles(rows, HOUR, NOW)
    assert len(candles) == 1
    assert dropped == 7


def test_normalize_detects_gaps_and_stale():
    rows = [
        [NOW - 10 * HOUR, 1, 2, 1, 1, 1],
        [NOW - 7 * HOUR, 1, 2, 1, 1, 1],
    ]
    candles, dropped, gaps, stale = _normalize_candles(rows, HOUR, NOW)
    assert gaps == 2
    assert stale is True


def test_normalize_not_stale_within_two_intervals():
    rows = [[NOW - 2 * HOUR, 1, 2, 1, 1, 1]]
    assert _normalize_candles(rows, HOUR, NOW)[3] is False
    rows = [[NOW - 2 * HOUR - 1, 1, 2, 1, 1, 1]]
    assert _normalize_candles(rows, HOUR, NOW)[3] is True


def test_normalize_rejects_non_list():
    from skills.finance.token_ohlcv_feed.skill import _FeedError

    with pytest.raises(_FeedError) as exc:
        _normalize_candles({"a": 1}, HOUR, NOW)
    assert exc.value.code == "malformed_payload"


# ------------------------------------------------------------------- fetch


def test_fetch_pool_address_success_shape():
    body = _ohlcv_body(list(reversed(_rows(6))))
    skill, session = _make_skill(FakeResponse(body=body))
    out = skill.execute(
        {
            "action": "fetch",
            "chain": "base",
            "pool_address": POOL.upper().replace("0X", "0x"),
            "interval": "1h",
            "limit": 6,
        }
    )
    assert out["status"] == "ok"
    assert out["source"] == "geckoterminal"
    assert out["chain"] == "base"
    assert out["chain_id"] == 8453
    assert out["pool_address"] == POOL
    assert out["pair"] == "DEGEN/WETH"
    assert out["interval"] == "1h"
    assert out["candles_count"] == 6
    assert out["complete"] is True
    assert out["stale"] is False
    assert out["gaps_detected"] == 0
    assert out["dropped_rows"] == 0
    times = [c["t"] for c in out["candles"]]
    assert times == sorted(times)
    assert set(out["candles"][0]) == {"t", "o", "h", "l", "c", "v"}
    assert all(isinstance(v, str) for v in out["candles"][0].values())

    args, kwargs = session.get.call_args
    assert args[0].endswith(f"/networks/base/pools/{POOL}/ohlcv/hour")
    assert kwargs["allow_redirects"] is False
    assert kwargs["timeout"] == 10.0
    assert kwargs["params"]["aggregate"] == 1
    assert kwargs["params"]["limit"] == 6
    assert "token" not in kwargs["params"]


def test_fetch_token_uses_top_liquidity_pool_and_token_param():
    pools = _pools_body(
        [
            (POOL_B, "LOW / WETH", "100.5", "1"),
            (POOL, "DEGEN / WETH 0.3%", "285512.2137", "9000"),
            (POOL_C, "MID / WETH", "5000", "2"),
        ]
    )
    skill, session = _make_skill(
        FakeResponse(body=pools),
        FakeResponse(body=_ohlcv_body(_rows(3))),
    )
    out = skill.execute(
        {"action": "fetch", "chain": "base", "token": TOKEN, "limit": 3}
    )
    assert out["status"] == "ok"
    assert out["pool_address"] == POOL
    assert out["token"] == TOKEN.lower()
    first, second = session.get.call_args_list
    assert first.args[0].endswith(f"/networks/base/tokens/{TOKEN.lower()}/pools")
    assert second.args[0].endswith(f"/pools/{POOL}/ohlcv/hour")
    assert second.kwargs["params"]["token"] == TOKEN.lower()


@pytest.mark.parametrize(
    "interval,timeframe,aggregate",
    [
        ("1m", "minute", 1),
        ("5m", "minute", 5),
        ("15m", "minute", 15),
        ("1h", "hour", 1),
        ("4h", "hour", 4),
        ("1d", "day", 1),
    ],
)
def test_interval_mapping(interval, timeframe, aggregate):
    skill, session = _make_skill(FakeResponse(body=_ohlcv_body(_rows(2))))
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "interval": interval}
    )
    assert out["status"] == "ok"
    args, kwargs = session.get.call_args
    assert args[0].endswith(f"/ohlcv/{timeframe}")
    assert kwargs["params"]["aggregate"] == aggregate


def test_tiny_price_is_exact_decimal_string():
    text = (
        '{"data":{"attributes":{"ohlcv_list":'
        f"[[{NOW - HOUR},1e-7,2.5e-7,0.00000009,1.0e-7,12345678.5]]"
        '}},"meta":{}}'
    )
    skill, _ = _make_skill(FakeResponse(text=text))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    candle = out["candles"][0]
    assert candle["o"] == "0.0000001"
    assert candle["h"] == "0.00000025"
    assert candle["l"] == "0.00000009"
    assert candle["v"] == "12345678.5"
    assert out["pair"] is None


def test_nan_literal_in_upstream_json_is_dropped():
    text = (
        '{"data":{"attributes":{"ohlcv_list":['
        f"[{NOW - 2 * HOUR},1,2,1,NaN,5],"
        f"[{NOW - HOUR},1,2,1,1,5]"
        ']}},"meta":{}}'
    )
    skill, _ = _make_skill(FakeResponse(text=text))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["candles_count"] == 1
    assert out["dropped_rows"] == 1
    assert out["complete"] is False


def test_fewer_candles_than_limit_is_incomplete():
    skill, _ = _make_skill(FakeResponse(body=_ohlcv_body(_rows(3))))
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "limit": 50}
    )
    assert out["candles_count"] == 3
    assert out["complete"] is False


def test_gaps_and_stale_surface_in_output():
    rows = [
        [NOW - 20 * HOUR, 1, 2, 1, 1, 1],
        [NOW - 17 * HOUR, 1, 2, 1, 1, 1],
    ]
    skill, _ = _make_skill(FakeResponse(body=_ohlcv_body(rows)))
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "limit": 2}
    )
    assert out["gaps_detected"] == 2
    assert out["stale"] is True
    assert out["complete"] is False


def test_timeout_is_capped_at_30():
    skill, session = _make_skill(FakeResponse(body=_ohlcv_body(_rows(1))))
    skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "timeout_s": 999}
    )
    assert session.get.call_args.kwargs["timeout"] == 30.0


def test_limit_is_bounded_by_schema():
    skill, session = _make_skill()
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "limit": 1001}
    )
    assert out["status"] == "error"
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


# -------------------------------------------------------- chain + address


@pytest.mark.parametrize(
    "chain,slug",
    [
        ("ethereum", "eth"),
        ("base", "base"),
        ("arbitrum", "arbitrum"),
        ("optimism", "optimism"),
        ("polygon", "polygon_pos"),
        ("bsc", "bsc"),
    ],
)
def test_slug_map(chain, slug):
    skill, session = _make_skill(FakeResponse(body=_ohlcv_body(_rows(1))))
    out = skill.execute({"action": "fetch", "chain": chain, "pool_address": POOL})
    assert out["status"] == "ok"
    assert f"/networks/{slug}/pools/" in session.get.call_args.args[0]


@pytest.mark.parametrize("chain", ["sepolia", "anvil_local", "not_a_chain"])
def test_unmapped_or_unknown_chain_fails_closed(chain):
    skill, session = _make_skill()
    out = skill.execute({"action": "fetch", "chain": chain, "pool_address": POOL})
    assert out["status"] == "error"
    assert out["error_code"] == "unsupported_chain"
    session.get.assert_not_called()


@pytest.mark.parametrize("bad", ["0x123", "not-an-address", "0x" + "g" * 40, ""])
def test_invalid_address_fails_closed(bad):
    skill, session = _make_skill()
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": bad})
    assert out["status"] == "error"
    assert out["error_code"] in {"invalid_address", "invalid_params"}
    session.get.assert_not_called()


def test_fetch_without_token_or_pool_is_invalid():
    skill, session = _make_skill()
    out = skill.execute({"action": "fetch", "chain": "base"})
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_unsupported_interval_enum_rejected():
    skill, session = _make_skill()
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "interval": "3m"}
    )
    assert out["status"] == "error"
    session.get.assert_not_called()


# ------------------------------------------------------------ http failure


@pytest.mark.parametrize(
    "status,code",
    [
        (429, "rate_limited"),
        (500, "upstream_error"),
        (503, "upstream_error"),
        (404, "not_found"),
    ],
)
def test_http_status_fails_closed(status, code):
    skill, _ = _make_skill(FakeResponse(status_code=status, body={}))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["status"] == "error"
    assert out["error_code"] == code
    assert out["source"] == "geckoterminal"
    assert "candles" not in out


def test_timeout_and_connection_errors_fail_closed():
    skill, _ = _make_skill(requests.Timeout("secret-host"))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["error_code"] == "timeout"
    assert "secret-host" not in json.dumps(out)

    skill, _ = _make_skill(requests.ConnectionError("https://x/?key=SECRET"))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["error_code"] == "upstream_error"
    assert "SECRET" not in json.dumps(out)


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(text="not json"),
        FakeResponse(body={"data": {}}),
        FakeResponse(body={"data": {"attributes": {"ohlcv_list": "nope"}}}),
        FakeResponse(body={"data": {"attributes": {"ohlcv_list": [[1, "x"]]}}}),
    ],
)
def test_malformed_payload_fails_closed(response):
    skill, _ = _make_skill(response)
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["status"] == "error"
    assert out["error_code"] == "malformed_payload"


def test_empty_candle_list_is_not_found():
    skill, _ = _make_skill(FakeResponse(body=_ohlcv_body([])))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["error_code"] == "not_found"


def test_host_allowlist_blocks_other_hosts():
    from skills.finance.token_ohlcv_feed.skill import _FeedError

    skill, session = _make_skill()
    for url in (
        "https://evil.example.com/api",
        "http://api.geckoterminal.com/api/v2/x",
        "https://api.geckoterminal.com.evil.com/x",
    ):
        with pytest.raises(_FeedError):
            skill._get_json(url, {}, None, 5.0, "geckoterminal")
    session.get.assert_not_called()


# ------------------------------------------------------------ resolve_pool


def test_resolve_pool_ranks_by_liquidity():
    pools = _pools_body(
        [
            (POOL_B, "B / WETH", "100.5", "1"),
            (POOL, "DEGEN / WETH", "285512.2137", "9000.25"),
            (POOL_C, "C / WETH", "5000", None),
        ]
    )
    skill, session = _make_skill(FakeResponse(body=pools))
    out = skill.execute(
        {"action": "resolve_pool", "chain": "base", "token": TOKEN, "limit": 2}
    )
    assert out["status"] == "ok"
    assert out["chain_id"] == 8453
    assert [p["pool_address"] for p in out["pools"]] == [POOL, POOL_C]
    assert out["pools"][0]["liquidity_usd"] == "285512.2137"
    assert out["pools"][0]["volume_24h_usd"] == "9000.25"
    assert out["pools"][0]["dex"] == "uniswap_v3_base"
    assert out["pools"][1]["volume_24h_usd"] is None
    assert session.get.call_args.kwargs["allow_redirects"] is False


def test_resolve_pool_needs_token():
    skill, session = _make_skill()
    out = skill.execute({"action": "resolve_pool", "chain": "base"})
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_resolve_pool_no_pools_is_not_found():
    skill, _ = _make_skill(FakeResponse(body={"data": []}))
    out = skill.execute({"action": "resolve_pool", "chain": "base", "token": TOKEN})
    assert out["error_code"] == "not_found"


def test_resolve_pool_unmapped_chain_fails_closed():
    skill, session = _make_skill()
    out = skill.execute({"action": "resolve_pool", "chain": "sepolia", "token": TOKEN})
    assert out["error_code"] == "unsupported_chain"
    session.get.assert_not_called()


# ------------------------------------------------------------------ source


def test_source_auto_requires_onchain_input():
    skill, session = _make_skill()
    out = skill.execute({"action": "fetch", "chain": "base", "source": "auto"})
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_source_unsupported_value_rejected():
    skill, session = _make_skill()
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "source": "kraken"}
    )
    assert out["status"] == "error"
    session.get.assert_not_called()


# --------------------------------------------------------------- coingecko

CG_COIN = {"id": "degen-base", "symbol": "degen"}
MS = 1000


def _cg_rows(count, start=NOW - 5 * 4 * HOUR, step=4 * HOUR):
    return [
        [(start + i * step) * MS, 0.0005 + i * 1e-6, 0.0006, 0.0004, 0.00055]
        for i in range(count)
    ]


def _cg_skill(*responses, config=None):
    skill = TokenOhlcvFeedSkill(config=config, clock=lambda: NOW)
    session = MagicMock()
    session.get.side_effect = list(responses)
    skill._session = session
    return skill, session


def test_coingecko_fetch_success_without_volume():
    skill, session = _cg_skill(
        FakeResponse(body=CG_COIN), FakeResponse(body=_cg_rows(6))
    )
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "arbitrum",
            "token": TOKEN,
            "interval": "4h",
            "limit": 6,
        }
    )
    assert out["status"] == "ok"
    assert out["source"] == "coingecko"
    assert out["chain_id"] == 42161
    assert out["coin_id"] == "degen-base"
    assert out["pair"] == "DEGEN/USD"
    assert out["candles_count"] == 6
    assert out["complete"] is True
    assert all(c["v"] is None for c in out["candles"])
    assert out["candles"][0]["o"] == "0.0005"
    assert "pool_address" not in out

    contract, ohlc = session.get.call_args_list
    assert f"/coins/arbitrum-one/contract/{TOKEN.lower()}" in contract.args[0]
    assert ohlc.args[0].endswith("/coins/degen-base/ohlc")
    assert ohlc.kwargs["params"] == {"vs_currency": "usd", "days": 7}
    assert ohlc.kwargs["allow_redirects"] is False
    assert ohlc.args[0].startswith("https://api.coingecko.com/")


@pytest.mark.parametrize("interval", ["1m", "5m", "15m", "1h", "1d"])
def test_coingecko_rejects_unsupported_intervals(interval):
    skill, session = _cg_skill()
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": interval,
        }
    )
    assert out["status"] == "error"
    assert out["error_code"] == "unsupported_interval"
    assert out["source"] == "coingecko"
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "limit,days",
    [
        (1, 7),
        (42, 7),
        (43, 14),
        (84, 14),
        (85, 30),
        (100, 30),
        (180, 30),
        (1000, 30),
    ],
)
def test_coingecko_days_snaps_to_valid_4h_bucket(limit, days):
    # CoinGecko /ohlc only accepts days in 1, 7, 14, 30, 90, 180, 365, max;
    # 7, 14 and 30 are the buckets that return 4h candles.
    assert days in (7, 14, 30)
    skill, session = _cg_skill(
        FakeResponse(body=CG_COIN), FakeResponse(body=_cg_rows(6))
    )
    skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
            "limit": limit,
        }
    )
    assert session.get.call_args_list[1].kwargs["params"]["days"] == days


def test_coingecko_requires_token_not_pool():
    skill, session = _cg_skill()
    for extra in ({"pool_address": POOL}, {}):
        out = skill.execute(
            {
                "action": "fetch",
                "source": "coingecko",
                "chain": "base",
                "interval": "4h",
                **extra,
            }
        )
        assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_coingecko_unmapped_chain_fails_closed():
    skill, session = _cg_skill()
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "sepolia",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out["error_code"] == "unsupported_chain"
    session.get.assert_not_called()


def test_coingecko_demo_key_header_and_host():
    skill, session = _cg_skill(
        FakeResponse(body=CG_COIN),
        FakeResponse(body=_cg_rows(2)),
        config={"COINGECKO_API_KEY": "demo-secret"},
    )
    skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    for call in session.get.call_args_list:
        assert call.args[0].startswith("https://api.coingecko.com/")
        assert call.kwargs["headers"]["x-cg-demo-api-key"] == "demo-secret"
        assert "demo-secret" not in call.args[0]
        assert "demo-secret" not in json.dumps(call.kwargs["params"])


def test_coingecko_pro_plan_uses_pro_host_and_header():
    skill, session = _cg_skill(
        FakeResponse(body=CG_COIN),
        FakeResponse(body=_cg_rows(2)),
        config={"COINGECKO_API_KEY": "pro-secret", "COINGECKO_API_PLAN": "pro"},
    )
    skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    for call in session.get.call_args_list:
        assert call.args[0].startswith("https://pro-api.coingecko.com/")
        assert call.kwargs["headers"]["x-cg-pro-api-key"] == "pro-secret"


def test_coingecko_invalid_plan_fails_closed():
    skill, session = _cg_skill(
        config={"COINGECKO_API_KEY": "k", "COINGECKO_API_PLAN": "enterprise"}
    )
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_coingecko_no_key_sends_no_auth_header():
    skill, session = _cg_skill(
        FakeResponse(body=CG_COIN), FakeResponse(body=_cg_rows(2))
    )
    skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    headers = session.get.call_args.kwargs["headers"]
    assert not any(k.lower().startswith("x-cg") for k in headers)


def test_coingecko_rate_limited_error_shape_and_no_key_leak():
    skill, _ = _cg_skill(
        FakeResponse(status_code=429, body={}),
        config={"COINGECKO_API_KEY": "leak-me-not"},
    )
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out == {
        "status": "error",
        "error_code": "rate_limited",
        "error": "Upstream API returned HTTP 429; retry after backoff.",
        "source": "coingecko",
    }


def test_coingecko_key_redacted_from_upstream_exception():
    skill, _ = _cg_skill(
        requests.ConnectionError("https://x/?x-cg-demo-api-key=leak-me-not"),
        config={"COINGECKO_API_KEY": "leak-me-not"},
    )
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out["error_code"] == "upstream_error"
    assert "leak-me-not" not in json.dumps(out)


def test_coingecko_key_redaction_applies_to_any_message():
    from skills.finance.token_ohlcv_feed.skill import _FeedError

    skill = TokenOhlcvFeedSkill(config={"COINGECKO_API_KEY": "sekrit"})
    skill._fetch = MagicMock(side_effect=_FeedError("upstream_error", "bad sekrit"))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert "sekrit" not in out["error"]
    assert "[redacted]" in out["error"]


def test_coingecko_ms_timestamps_to_utc_iso():
    skill, _ = _cg_skill(
        FakeResponse(body=CG_COIN),
        FakeResponse(body=[[1798207200000, 1, 2, 0.5, 1.5]]),
    )
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
            "limit": 1,
        }
    )
    assert out["candles"][0]["t"] == "2026-12-25T14:00:00Z"


def test_coingecko_malformed_and_empty_payloads_fail_closed():
    for second, code in (
        (FakeResponse(body=[]), "not_found"),
        (FakeResponse(body={"status": {"error_code": 400}}), "malformed_payload"),
        (FakeResponse(body=[[1, 2]]), "malformed_payload"),
    ):
        skill, _ = _cg_skill(FakeResponse(body=CG_COIN), second)
        out = skill.execute(
            {
                "action": "fetch",
                "source": "coingecko",
                "chain": "base",
                "token": TOKEN,
                "interval": "4h",
            }
        )
        assert out["error_code"] == code, second.text


def test_coingecko_bad_coin_id_fails_closed():
    for coin in ({}, {"id": "../admin"}, {"id": 5}):
        skill, session = _cg_skill(FakeResponse(body=coin))
        out = skill.execute(
            {
                "action": "fetch",
                "source": "coingecko",
                "chain": "base",
                "token": TOKEN,
                "interval": "4h",
            }
        )
        assert out["error_code"] == "malformed_payload"
        assert session.get.call_count == 1


def test_coingecko_unknown_token_404_is_not_found():
    skill, _ = _cg_skill(FakeResponse(status_code=404, body={}))
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out["error_code"] == "not_found"


def test_resolve_pool_rejects_coingecko_source():
    skill, session = _cg_skill()
    out = skill.execute(
        {
            "action": "resolve_pool",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
        }
    )
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_allowlist_covers_exactly_the_documented_hosts():
    from skills.finance.token_ohlcv_feed.skill import _ALLOWED_HOSTS

    assert _ALLOWED_HOSTS == {
        "api.geckoterminal.com",
        "api.coingecko.com",
        "pro-api.coingecko.com",
        "api.binance.com",
    }


# ----------------------------------------------------------------- binance


def _bn_rows(count, start_s=NOW - 5 * HOUR, step=HOUR):
    return [
        [
            (start_s + i * step) * MS,
            "49282.85000000",
            "49363.63000000",
            "49192.29000000",
            "49260.01000000",
            "344.50825000",
            (start_s + (i + 1) * step) * MS - 1,
            "16970570.84728660",
            54440,
            "207.71022000",
            "10230902.64560830",
            "0",
        ]
        for i in range(count)
    ]


def test_binance_fetch_success_and_request_shape():
    skill, session = _make_skill(FakeResponse(body=_bn_rows(6)))
    out = skill.execute(
        {"action": "fetch", "pair": "btc/usdt", "interval": "1h", "limit": 6}
    )
    assert out["status"] == "ok"
    assert out["source"] == "binance"
    assert out["pair"] == "BTC/USDT"
    assert out["symbol"] == "BTCUSDT"
    assert out["candles_count"] == 6
    assert out["complete"] is True
    assert "chain" not in out and "pool_address" not in out
    assert out["candles"][0]["o"] == "49282.85"
    assert out["candles"][0]["v"] == "344.50825"
    assert set(out["candles"][0]) == {"t", "o", "h", "l", "c", "v"}

    args, kwargs = session.get.call_args
    assert args[0] == "https://api.binance.com/api/v3/klines"
    assert kwargs["params"] == {"symbol": "BTCUSDT", "interval": "1h", "limit": 6}
    assert kwargs["allow_redirects"] is False
    assert kwargs["timeout"] == 10.0


@pytest.mark.parametrize("interval", ["1m", "5m", "15m", "1h", "4h", "1d"])
def test_binance_supports_all_intervals(interval):
    skill, session = _make_skill(FakeResponse(body=_bn_rows(2)))
    out = skill.execute({"action": "fetch", "pair": "ETH/USDC", "interval": interval})
    assert out["status"] == "ok"
    assert session.get.call_args.kwargs["params"]["interval"] == interval


def test_auto_routes_pair_to_binance_and_onchain_to_gecko():
    skill, session = _make_skill(FakeResponse(body=_bn_rows(2)))
    out = skill.execute({"action": "fetch", "pair": "BTC/USDT", "source": "auto"})
    assert out["source"] == "binance"
    assert session.get.call_args.args[0].startswith("https://api.binance.com/")

    skill, session = _make_skill(FakeResponse(body=_ohlcv_body(_rows(2))))
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "source": "auto"}
    )
    assert out["source"] == "geckoterminal"


def test_auto_rejects_pair_mixed_with_onchain_input():
    skill, session = _make_skill()
    out = skill.execute(
        {"action": "fetch", "pair": "BTC/USDT", "chain": "base", "token": TOKEN}
    )
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_explicit_binance_rejects_onchain_params():
    skill, session = _make_skill()
    out = skill.execute(
        {"action": "fetch", "source": "binance", "pair": "BTC/USDT", "chain": "base"}
    )
    assert out["error_code"] == "invalid_params"
    assert out["source"] == "binance"
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "pair", ["BTCUSDT", "BTC-USDT", "BTC/", "/USDT", "BTC/USDT/EUR", "A/B", "BTC/US DT"]
)
def test_binance_invalid_pair_fails_closed(pair):
    skill, session = _make_skill()
    out = skill.execute({"action": "fetch", "source": "binance", "pair": pair})
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_binance_missing_pair_fails_closed():
    skill, session = _make_skill()
    out = skill.execute({"action": "fetch", "source": "binance"})
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_binance_unknown_symbol_is_not_found():
    skill, _ = _make_skill(
        FakeResponse(status_code=400, text='{"code":-1121,"msg":"Invalid symbol."}')
    )
    out = skill.execute({"action": "fetch", "pair": "NOPE/USDT"})
    assert out["error_code"] == "not_found"
    assert out["source"] == "binance"


@pytest.mark.parametrize(
    "status,code",
    [(429, "rate_limited"), (418, "upstream_error"), (451, "upstream_error")],
)
def test_binance_http_errors_fail_closed(status, code):
    skill, _ = _make_skill(FakeResponse(status_code=status, body={}))
    out = skill.execute({"action": "fetch", "pair": "BTC/USDT"})
    assert out["error_code"] == code
    assert out["source"] == "binance"


def test_binance_drops_invalid_rows_and_flags_incomplete():
    rows = _bn_rows(4)
    rows[1][4] = "NaN"
    rows[2][2] = "-5"
    skill, _ = _make_skill(FakeResponse(body=rows))
    out = skill.execute({"action": "fetch", "pair": "BTC/USDT", "limit": 4})
    assert out["candles_count"] == 2
    assert out["dropped_rows"] == 2
    assert out["complete"] is False


def test_binance_malformed_and_empty_payloads_fail_closed():
    for body, code in (
        ([], "not_found"),
        ({"code": -1100}, "malformed_payload"),
        ([[1, 2, 3]], "malformed_payload"),
        ([None, "x"], "malformed_payload"),
    ):
        skill, _ = _make_skill(FakeResponse(body=body))
        out = skill.execute({"action": "fetch", "pair": "BTC/USDT"})
        assert out["error_code"] == code, body


def test_gecko_still_requires_chain():
    skill, session = _make_skill()
    out = skill.execute({"action": "fetch", "source": "geckoterminal", "token": TOKEN})
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


# --------------------------------------------------------------- redirects


class RedirectResponse(FakeResponse):
    """3xx reply; a Location header is present or absent."""

    def __init__(self, status_code, location=None):
        super().__init__(status_code=status_code, text="")
        self.headers = {"Location": location} if location else {}


_REDIRECT_CASES = [
    (
        {"action": "fetch", "chain": "base", "pool_address": POOL},
        "geckoterminal",
        1,
    ),
    (
        {"action": "resolve_pool", "chain": "base", "token": TOKEN},
        "geckoterminal",
        1,
    ),
    (
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        },
        "coingecko",
        1,
    ),
    ({"action": "fetch", "pair": "BTC/USDT"}, "binance", 1),
]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("params,source,calls", _REDIRECT_CASES)
def test_redirect_returns_structured_error_and_is_not_followed(
    params, source, calls, status
):
    skill, session = _make_skill(
        RedirectResponse(status, "https://evil.example.com/steal")
    )
    out = skill.execute(params)
    assert out == {
        "status": "error",
        "error_code": "unexpected_redirect",
        "error": f"Upstream returned HTTP {status} redirect; refusing to follow.",
        "source": source,
    }
    assert session.get.call_count == calls
    assert session.get.call_args.kwargs["allow_redirects"] is False
    assert "evil.example.com" not in json.dumps(out)


def test_redirect_without_location_header_does_not_crash():
    skill, _ = _make_skill(RedirectResponse(302))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["status"] == "error"
    assert out["error_code"] == "unexpected_redirect"
    assert "candles" not in out


def test_redirect_on_second_call_still_fails_closed():
    skill, session = _make_skill(
        FakeResponse(body=CG_COIN), RedirectResponse(301, "https://x.test/")
    )
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out["error_code"] == "unexpected_redirect"
    assert session.get.call_count == 2


# --------------------------------------------------------- null volume (v)


def test_manifest_declares_nullable_candle_volume(manifest):
    items = manifest["outputs"]["candles"]["items"]
    assert set(items["properties"]) == {"t", "o", "h", "l", "c", "v"}
    assert "null" in items["properties"]["v"]["type"]
    assert "string" in items["properties"]["v"]["type"]


def test_coingecko_output_validates_against_manifest_candle_schema(manifest):
    import jsonschema

    skill, _ = _cg_skill(FakeResponse(body=CG_COIN), FakeResponse(body=_cg_rows(4)))
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
            "limit": 4,
        }
    )
    assert out["status"] == "ok"
    schema = manifest["outputs"]["candles"]["items"]
    for candle in out["candles"]:
        assert candle["v"] is None
        jsonschema.validate(candle, schema)


def test_binance_output_validates_against_manifest_candle_schema(manifest):
    import jsonschema

    skill, _ = _make_skill(FakeResponse(body=_bn_rows(3)))
    out = skill.execute({"action": "fetch", "pair": "BTC/USDT", "limit": 3})
    schema = manifest["outputs"]["candles"]["items"]
    for candle in out["candles"]:
        jsonschema.validate(candle, schema)


# ------------------------------------------------- review hardening (#539)

VALID_COINGECKO_DAYS = {1, 7, 14, 30, 90, 180, 365}


def test_coingecko_only_ever_sends_valid_days_values():
    seen = set()
    for limit in (1, 5, 42, 43, 84, 85, 100, 180, 1000):
        skill, session = _cg_skill(
            FakeResponse(body=CG_COIN), FakeResponse(body=_cg_rows(2))
        )
        skill.execute(
            {
                "action": "fetch",
                "source": "coingecko",
                "chain": "base",
                "token": TOKEN,
                "interval": "4h",
                "limit": limit,
            }
        )
        seen.add(session.get.call_args_list[1].kwargs["params"]["days"])
    assert seen <= VALID_COINGECKO_DAYS
    assert seen == {7, 14, 30}


def test_default_limit_100_uses_30_days():
    skill, session = _cg_skill(
        FakeResponse(body=CG_COIN), FakeResponse(body=_cg_rows(2))
    )
    skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert session.get.call_args_list[1].kwargs["params"]["days"] == 30


# OHLC rows that contradict themselves must never reach downstream indicators.
_BAD_OHLC = [
    ("high below low", [1, 0.5, 1, 1, 10]),
    ("high below open", [2, 1.5, 1, 1.2, 10]),
    ("high below close", [1, 1.5, 1, 2, 10]),
    ("low above open", [1, 3, 2, 2.5, 10]),
    ("low above close", [3, 3.5, 2, 1, 10]),
]


@pytest.mark.parametrize("name,vals", _BAD_OHLC, ids=[b[0] for b in _BAD_OHLC])
def test_normalizer_drops_ohlc_inconsistent_rows(name, vals):
    o, h, low, c, v = vals
    good = [NOW - 2 * HOUR, 1, 2, 1, 1.5, 10]
    bad = [NOW - HOUR, o, h, low, c, v]
    candles, dropped, gaps, stale = _normalize_candles([good, bad], HOUR, NOW)
    assert len(candles) == 1
    assert dropped == 1


def test_normalizer_keeps_flat_and_boundary_candles():
    rows = [
        [NOW - 3 * HOUR, 1, 1, 1, 1, 0],
        [NOW - 2 * HOUR, 1, 2, 1, 2, 5],
        [NOW - HOUR, 2, 2, 1, 1, 5],
    ]
    candles, dropped, _, _ = _normalize_candles(rows, HOUR, NOW)
    assert len(candles) == 3 and dropped == 0


def test_inconsistent_rows_counted_in_dropped_rows_end_to_end():
    rows = [
        [NOW - 3 * HOUR, 1, 2, 1, 1.5, 10],
        [NOW - 2 * HOUR, 1, 0.5, 1, 1, 10],
        [NOW - HOUR, 1, 2, 1, 1.5, 10],
    ]
    skill, _ = _make_skill(FakeResponse(body=_ohlcv_body(rows)))
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "limit": 3}
    )
    assert out["candles_count"] == 2
    assert out["dropped_rows"] == 1
    assert out["complete"] is False


_HUGE_TS = [
    10**30,
    253402300800,
    10**18,
    float("1e300"),
    "1e999999",
]


@pytest.mark.parametrize("ts", _HUGE_TS, ids=[str(t)[:12] for t in _HUGE_TS])
def test_out_of_range_timestamps_are_dropped_not_crashes(ts):
    candles, dropped, gaps, stale = _normalize_candles(
        [[NOW - HOUR, 1, 2, 1, 1.5, 1], [ts, 1, 2, 1, 1.5, 1]], HOUR, NOW
    )
    assert len(candles) == 1
    assert dropped == 1


def test_out_of_range_timestamps_end_to_end_all_sources():
    from decimal import Decimal

    huge = Decimal("1E+25")
    skill, _ = _make_skill(
        FakeResponse(
            text=(
                '{"data":{"attributes":{"ohlcv_list":['
                f"[{NOW - HOUR},1,2,1,1.5,1],[1e25,1,2,1,1.5,1]"
                ']}},"meta":{}}'
            )
        )
    )
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["status"] == "ok" and out["dropped_rows"] == 1

    rows = _bn_rows(2) + [[huge * 1000, "1", "2", "1", "1.5", "1"]]
    skill, _ = _make_skill(FakeResponse(body=json.loads(json.dumps(rows, default=str))))
    out = skill.execute({"action": "fetch", "pair": "BTC/USDT"})
    assert out["status"] == "ok" and out["dropped_rows"] == 1


def test_absurd_decimal_magnitudes_are_dropped():
    text = (
        '{"data":{"attributes":{"ohlcv_list":['
        f"[{NOW - 2 * HOUR},1,2,1,1.5,1],"
        f"[{NOW - HOUR},1e999999999,2,1,1.5,1],"
        f"[{NOW},1,2,1e-999999,1.5,1]"
        ']}},"meta":{}}'
    )
    skill, _ = _make_skill(FakeResponse(text=text))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out["status"] == "ok"
    assert out["candles_count"] == 1 and out["dropped_rows"] == 2
    assert len(json.dumps(out)) < 2000


def test_gaps_and_complete_are_computed_after_slicing_to_limit():
    old_gap = [
        [NOW - 30 * HOUR, 1, 2, 1, 1, 1],
        [NOW - 20 * HOUR, 1, 2, 1, 1, 1],
    ]
    window = [[NOW - (3 - i) * HOUR, 1, 2, 1, 1, 1] for i in range(3)]
    skill, _ = _make_skill(FakeResponse(body=_ohlcv_body(old_gap + window)))
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "limit": 3}
    )
    assert out["candles_count"] == 3
    assert out["gaps_detected"] == 0
    assert out["complete"] is True


def test_gaps_inside_returned_window_still_counted():
    rows = [
        [NOW - 6 * HOUR, 1, 2, 1, 1, 1],
        [NOW - 3 * HOUR, 1, 2, 1, 1, 1],
        [NOW - 2 * HOUR, 1, 2, 1, 1, 1],
    ]
    skill, _ = _make_skill(FakeResponse(body=_ohlcv_body(rows)))
    out = skill.execute(
        {"action": "fetch", "chain": "base", "pool_address": POOL, "limit": 3}
    )
    assert out["gaps_detected"] == 2
    assert out["complete"] is False


def test_coingecko_gaps_ignore_discarded_older_candles():
    older = _cg_rows(2, start=NOW - 100 * 4 * HOUR)
    window = _cg_rows(3, start=NOW - 3 * 4 * HOUR)
    skill, _ = _cg_skill(FakeResponse(body=CG_COIN), FakeResponse(body=older + window))
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
            "limit": 3,
        }
    )
    assert out["gaps_detected"] == 0
    assert out["complete"] is True


def test_binance_gaps_ignore_discarded_older_candles():
    rows = _bn_rows(2, start_s=NOW - 50 * HOUR) + _bn_rows(3, start_s=NOW - 3 * HOUR)
    skill, _ = _make_skill(FakeResponse(body=rows))
    out = skill.execute({"action": "fetch", "pair": "BTC/USDT", "limit": 3})
    assert out["gaps_detected"] == 0
    assert out["complete"] is True


# ----------------------------------------------------------- fail-closed


@pytest.mark.parametrize("bad", ["fetch", ["action", "fetch"], 5, 1.5, b"x", True])
def test_non_mapping_params_fail_closed(bad):
    skill, session = _make_skill()
    out = skill.execute(bad)
    assert out["status"] == "error"
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_unexpected_exception_is_caught_without_leaking_details():
    skill = TokenOhlcvFeedSkill(config={"COINGECKO_API_KEY": "sekrit-key"})
    skill._fetch = MagicMock(side_effect=RuntimeError("boom sekrit-key /etc/passwd"))
    out = skill.execute({"action": "fetch", "chain": "base", "pool_address": POOL})
    assert out == {
        "status": "error",
        "error_code": "internal_error",
        "error": "Unexpected RuntimeError while processing the request.",
    }


@pytest.mark.parametrize("coin_id", ["..", ".", "../admin", "-x", ".hidden", "a/b", ""])
def test_coingecko_rejects_unsafe_coin_ids(coin_id):
    skill, session = _cg_skill(FakeResponse(body={"id": coin_id, "symbol": "x"}))
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out["error_code"] == "malformed_payload"
    assert session.get.call_count == 1


@pytest.mark.parametrize("coin_id", ["degen-base", "wrapped-bitcoin", "x.y_z-1"])
def test_coingecko_accepts_normal_coin_ids(coin_id):
    skill, session = _cg_skill(
        FakeResponse(body={"id": coin_id, "symbol": "x"}),
        FakeResponse(body=_cg_rows(2)),
    )
    out = skill.execute(
        {
            "action": "fetch",
            "source": "coingecko",
            "chain": "base",
            "token": TOKEN,
            "interval": "4h",
        }
    )
    assert out["status"] == "ok"
    assert session.get.call_args_list[1].args[0].endswith(f"/coins/{coin_id}/ohlc")


def test_gecko_pools_tolerates_non_dict_nested_fields_and_negative_volume():
    items = [
        {
            "attributes": {
                "address": POOL,
                "name": "A",
                "reserve_in_usd": "300",
                "volume_usd": "not-a-dict",
            },
            "relationships": ["not", "a", "dict"],
        },
        {
            "attributes": {
                "address": POOL_B,
                "name": "B",
                "reserve_in_usd": "200",
                "volume_usd": {"h24": "-5"},
            },
            "relationships": {"dex": "oops"},
        },
        {
            "attributes": {
                "address": POOL_C,
                "name": "C",
                "reserve_in_usd": "100",
                "volume_usd": ["x"],
            },
            "relationships": {"dex": {"data": ["x"]}},
        },
        {
            "attributes": {
                "address": "0x" + "d" * 40,
                "name": "D",
                "reserve_in_usd": "50",
                "volume_usd": {"h24": "7"},
            },
            "relationships": {"dex": {"data": {"id": 123}}},
        },
        "not-a-dict",
        {"attributes": "nope"},
    ]
    skill, _ = _make_skill(FakeResponse(body={"data": items}))
    out = skill.execute({"action": "resolve_pool", "chain": "base", "token": TOKEN})
    assert out["status"] == "ok"
    pools = out["pools"]
    assert [p["name"] for p in pools] == ["A", "B", "C", "D"]
    assert all(p["dex"] is None for p in pools)
    assert pools[0]["volume_24h_usd"] is None
    assert pools[1]["volume_24h_usd"] is None  # negative dropped
    assert pools[3]["volume_24h_usd"] == "7"


@pytest.mark.parametrize(
    "meta",
    [
        None,
        "str",
        [],
        {"base": "x", "quote": "y"},
        {"base": {"symbol": 5}, "quote": {"symbol": "W"}},
        {"base": {"symbol": "D"}, "quote": None},
        {"base": {}, "quote": {}},
    ],
)
def test_pair_label_tolerates_malformed_meta(meta):
    assert TokenOhlcvFeedSkill._pair_label(meta) is None


def test_pair_label_happy_path():
    assert (
        TokenOhlcvFeedSkill._pair_label(
            {"base": {"symbol": "DEGEN"}, "quote": {"symbol": "WETH"}}
        )
        == "DEGEN/WETH"
    )


@pytest.mark.parametrize("source", ["geckoterminal", "coingecko"])
def test_pair_rejected_on_explicit_onchain_sources(source):
    skill, session = _make_skill()
    out = skill.execute(
        {
            "action": "fetch",
            "source": source,
            "chain": "base",
            "token": TOKEN,
            "pair": "BTC/USDT",
            "interval": "4h",
        }
    )
    assert out["status"] == "error"
    assert out["error_code"] == "invalid_params"
    assert out["source"] == source
    session.get.assert_not_called()


@pytest.mark.parametrize(
    "extra",
    [
        {"pair": "BTC/USDT"},
        {"pair": "BTC/USDT", "source": "auto"},
        {"pair": "BTC/USDT", "source": "geckoterminal"},
        {"pair": "BTC/USDT", "source": "binance"},
    ],
)
def test_resolve_pool_rejects_pair(extra):
    skill, session = _make_skill()
    out = skill.execute(
        {"action": "resolve_pool", "chain": "base", "token": TOKEN, **extra}
    )
    assert out["error_code"] == "invalid_params"
    session.get.assert_not_called()


def test_binance_unknown_symbol_parsed_from_json_code():
    skill, _ = _make_skill(
        FakeResponse(status_code=400, body={"code": -1121, "msg": "Invalid symbol."})
    )
    out = skill.execute({"action": "fetch", "pair": "NOPE/USDT"})
    assert out["error_code"] == "not_found"


@pytest.mark.parametrize(
    "text",
    [
        '{"code":-1100,"msg":"Illegal characters"}',
        '{"msg":"see \\"code\\":-1121 in docs"}',
        '{"code":"-1121"}',
        '{"code":true}',
        "not json at all code:-1121",
        '["code", -1121]',
    ],
)
def test_binance_400_only_not_found_on_real_1121_code(text):
    skill, _ = _make_skill(FakeResponse(status_code=400, text=text))
    out = skill.execute({"action": "fetch", "pair": "BTC/USDT"})
    assert out["error_code"] == "upstream_error"
