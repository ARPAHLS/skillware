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
    assert props["source"]["enum"] == ["auto", "geckoterminal"]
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
        (302, "upstream_error"),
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
        {"action": "fetch", "chain": "base", "pool_address": POOL, "source": "binance"}
    )
    assert out["status"] == "error"
    session.get.assert_not_called()
