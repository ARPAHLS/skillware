# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Normalized OHLCV candle feed for crypto tokens and DEX pools (#526)."""

from __future__ import annotations

import json
import math
import os
import re
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlparse

import requests

from skillware.core.base_skill import BaseSkill
from skillware.core.evm_config import resolve_chain

_GECKO_HOST = "api.geckoterminal.com"
_GECKO_BASE = f"https://{_GECKO_HOST}/api/v2"

_CG_DEMO_HOST = "api.coingecko.com"
_CG_PRO_HOST = "pro-api.coingecko.com"

_BINANCE_HOST = "api.binance.com"

# Hosts this skill may contact. Every request is checked against this set.
_ALLOWED_HOSTS = frozenset({_GECKO_HOST, _CG_DEMO_HOST, _CG_PRO_HOST, _BINANCE_HOST})

# evm_config chain name -> GeckoTerminal network slug. Chains not listed here
# fail closed; extend deliberately after verifying /api/v2/networks.
_GECKO_NETWORKS = {
    "ethereum": "eth",
    "base": "base",
    "arbitrum": "arbitrum",
    "optimism": "optimism",
    "polygon": "polygon_pos",
    "bsc": "bsc",
}

# evm_config chain name -> CoinGecko asset platform id (verified against
# /api/v3/asset_platforms). Unlisted chains fail closed for this source.
_COINGECKO_PLATFORMS = {
    "ethereum": "ethereum",
    "base": "base",
    "arbitrum": "arbitrum-one",
    "optimism": "optimistic-ethereum",
    "polygon": "polygon-pos",
    "bsc": "binance-smart-chain",
}

# CoinGecko /coins/{id}/ohlc only accepts days in 1, 7, 14, 30, 90, 180, 365,
# max (any other value is HTTP 400). Of those, 7, 14 and 30 return 4h candles
# (1 returns 30m, 90 and above return 4-day candles). 4h is the only interval it
# serves reliably without a paid plan, so every other interval is rejected,
# never approximated. (days, maximum 4h candles returned), smallest first.
_COINGECKO_INTERVALS = {"4h": 14400}
_COINGECKO_DAY_BUCKETS = ((7, 42), (14, 84), (30, 180))

# Magnitude guard for upstream numbers: anything outside this decimal exponent
# range is treated as malformed, so formatting can never build a huge string.
_MIN_ADJUSTED_EXP = -40
_MAX_ADJUSTED_EXP = 30
# Largest epoch second datetime can represent (9999-12-31T23:59:59Z).
_MAX_EPOCH = 253402300799

# interval -> (seconds, GeckoTerminal timeframe, GeckoTerminal aggregate)
_INTERVALS = {
    "1m": (60, "minute", 1),
    "5m": (300, "minute", 5),
    "15m": (900, "minute", 15),
    "1h": (3600, "hour", 1),
    "4h": (14400, "hour", 4),
    "1d": (86400, "day", 1),
}

_DEFAULT_INTERVAL = "1h"
_DEFAULT_CANDLE_LIMIT = 100
_MAX_CANDLE_LIMIT = 1000
_DEFAULT_POOL_LIMIT = 5
_MAX_POOL_LIMIT = 20
_DEFAULT_TIMEOUT_S = 10.0
_MAX_TIMEOUT_S = 30.0
_STALE_INTERVALS = 2

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_PAIR_RE = re.compile(r"^([A-Za-z0-9]{2,12})/([A-Za-z0-9]{2,12})$")
_SOURCES = ("auto", "geckoterminal", "coingecko", "binance")


class _FeedError(Exception):
    """Fail-closed error carrying a stable error_code."""

    def __init__(self, code: str, message: str, source: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.source = source


def _error(code: str, message: str, source: Optional[str] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"status": "error", "error_code": code, "error": message}
    if source:
        out["source"] = source
    return out


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Return a finite Decimal or None. Floats keep their shortest repr."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        if isinstance(value, Decimal):
            dec = value
        elif isinstance(value, int):
            dec = Decimal(value)
        elif isinstance(value, float):
            dec = Decimal(repr(value))
        elif isinstance(value, str):
            dec = Decimal(value.strip())
        else:
            return None
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    if dec.is_zero():
        return Decimal(0)
    if not _MIN_ADJUSTED_EXP <= dec.adjusted() <= _MAX_ADJUSTED_EXP:
        return None
    return dec


def _decimal_str(value: Decimal) -> str:
    """Plain positional notation, never scientific (1E-7 -> 0.0000001)."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def _iso_utc(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_epoch(value: Any, scale: int = 1) -> Optional[int]:
    """Epoch seconds from a timestamp expressed in ``1/scale`` second units.

    Returns None for anything non-positive, non-integral, non-finite, or beyond
    what ``datetime`` can represent, so a hostile payload can never raise.
    """
    dec = _to_decimal(value)
    if dec is None or dec <= 0:
        return None
    try:
        secs = dec / scale
        if secs != secs.to_integral_value() or secs > _MAX_EPOCH:
            return None
        return int(secs)
    except (ArithmeticError, ValueError, OverflowError):
        return None


def _normalize_candles(
    rows: Any,
    interval_s: int,
    now: int,
    *,
    ts_scale: int = 1,
    has_volume: bool = True,
    limit: Optional[int] = None,
) -> Tuple[List[Dict[str, Optional[str]]], int, int, bool]:
    """Normalize raw ``[ts, o, h, l, c, v]`` rows.

    Returns ``(candles, dropped_rows, gaps_detected, stale)``. Candles are
    ascending by time and deduplicated (first occurrence wins). Rows with a
    bad or out-of-range timestamp, a non-numeric / non-finite / negative value,
    OHLC values that contradict each other (high below low, open or close, or
    low above open or close), or the wrong shape are dropped and counted, never
    repaired. ``ts_scale`` is the number of timestamp units per second (1000 for
    millisecond timestamps). With ``has_volume=False`` rows are
    ``[ts, o, h, l, c]`` and ``v`` is ``None``. When ``limit`` is given, only the
    newest ``limit`` candles are kept and ``gaps_detected`` is computed over
    that returned window, not over discarded older candles.
    """
    if not isinstance(rows, list):
        raise _FeedError("malformed_payload", "OHLCV rows must be a list.")

    dropped = 0
    width = 6 if has_volume else 5
    by_ts: Dict[int, Tuple[Decimal, ...]] = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < width:
            dropped += 1
            continue
        ts = _to_epoch(row[0], ts_scale)
        values = [_to_decimal(item) for item in row[1:width]]
        if ts is None or any(v is None or v < 0 for v in values):
            dropped += 1
            continue
        o, h, low, c = values[0], values[1], values[2], values[3]
        if h < low or h < max(o, c) or low > min(o, c):  # type: ignore[operator]
            dropped += 1
            continue
        if ts in by_ts:
            continue
        by_ts[ts] = tuple(values)  # type: ignore[arg-type]

    ordered = sorted(by_ts)
    if limit is not None:
        ordered = ordered[-limit:]
    candles: List[Dict[str, Optional[str]]] = [
        {
            "t": _iso_utc(ts),
            "o": _decimal_str(by_ts[ts][0]),
            "h": _decimal_str(by_ts[ts][1]),
            "l": _decimal_str(by_ts[ts][2]),
            "c": _decimal_str(by_ts[ts][3]),
            "v": _decimal_str(by_ts[ts][4]) if has_volume else None,
        }
        for ts in ordered
    ]

    gaps = 0
    for prev, cur in zip(ordered, ordered[1:]):
        gaps += max(0, (cur - prev) // interval_s - 1)

    stale = bool(ordered) and (now - ordered[-1]) > _STALE_INTERVALS * interval_s
    return candles, dropped, gaps, stale


def _parse_address(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not _ADDRESS_RE.match(text):
        raise _FeedError(
            "invalid_address", f"{field} must be 0x plus 40 hex characters."
        )
    return text.lower()


def _bounded_int(value: Any, default: int, maximum: int, field: str) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise _FeedError("invalid_params", f"{field} must be an integer.")
    if value < 1 or value > maximum:
        raise _FeedError("invalid_params", f"{field} must be between 1 and {maximum}.")
    return value


def _timeout(value: Any) -> float:
    if value is None:
        return _DEFAULT_TIMEOUT_S
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _FeedError("invalid_params", "timeout_s must be a number.")
    if not math.isfinite(value) or value <= 0:
        raise _FeedError("invalid_params", "timeout_s must be a positive number.")
    return min(float(value), _MAX_TIMEOUT_S)


class TokenOhlcvFeedSkill(BaseSkill):
    """Fetch and normalize OHLCV candles; rank pools by liquidity."""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        *,
        clock: Optional[Callable[[], float]] = None,
        **kwargs: Any,
    ):
        super().__init__(config=config, **kwargs)
        self._session = requests.Session()
        self._clock = clock or time.time

    @property
    def manifest(self) -> Dict[str, Any]:
        return self.load_manifest_from_dir(os.path.dirname(__file__))

    # ------------------------------------------------------------------ API

    def execute(
        self,
        params: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        if params is not None and not isinstance(params, Mapping):
            return _error("invalid_params", "params must be a JSON object.")
        try:
            payload = dict(params or {})
            payload.update(kwargs)
            self.validate_params(payload)
        except Exception as exc:
            return _error("invalid_params", str(exc))

        try:
            action = str(payload.get("action") or "").strip().lower()
            if action == "fetch":
                return self._fetch(payload)
            if action == "resolve_pool":
                return self._resolve_pool(payload)
            raise _FeedError("invalid_params", f"Unsupported action {action!r}.")
        except _FeedError as exc:
            message = exc.message
            key = self.credential("COINGECKO_API_KEY")
            if key:
                message = message.replace(key, "[redacted]")
            return _error(exc.code, message, exc.source)
        except Exception as exc:  # fail closed; never leak internals or secrets
            return _error(
                "internal_error",
                f"Unexpected {type(exc).__name__} while processing the request.",
            )

    # -------------------------------------------------------------- routing

    @staticmethod
    def _resolve_source(payload: Dict[str, Any]) -> str:
        source = str(payload.get("source") or "auto").strip().lower()
        if source not in _SOURCES:
            raise _FeedError("invalid_params", f"Unsupported source {source!r}.")
        pair = payload.get("pair")
        if source in ("geckoterminal", "coingecko") and pair:
            raise _FeedError(
                "invalid_params",
                f"pair is only used with binance or auto, not {source}.",
                source,
            )
        if source != "auto":
            return source
        onchain = bool(
            payload.get("chain") or payload.get("token") or payload.get("pool_address")
        )
        if pair and onchain:
            raise _FeedError(
                "invalid_params",
                "Give either pair (CEX) or chain plus token / pool_address, not both.",
            )
        if pair:
            return "binance"
        if payload.get("chain") and (
            payload.get("token") or payload.get("pool_address")
        ):
            return "geckoterminal"
        raise _FeedError(
            "invalid_params",
            "source auto needs pair, or chain plus token or pool_address.",
        )

    @staticmethod
    def _resolve_network(
        chain: Any,
        mapping: Optional[Dict[str, str]] = None,
        source: str = "geckoterminal",
    ) -> Tuple[str, str, int]:
        """Return ``(chain, source_slug, chain_id)`` or fail closed."""
        table = _GECKO_NETWORKS if mapping is None else mapping
        name = str(chain or "").strip().lower()
        if not name:
            raise _FeedError("invalid_params", "chain is required.")
        try:
            cfg = resolve_chain(name, require_enabled=False)
        except ValueError as exc:
            raise _FeedError("unsupported_chain", str(exc), source) from exc
        slug = table.get(name)
        if slug is None:
            mapped = ", ".join(sorted(table))
            raise _FeedError(
                "unsupported_chain",
                f"Chain {name!r} has no {source} mapping. Mapped chains: {mapped}.",
                source,
            )
        try:
            chain_id = int(cfg["chain_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise _FeedError(
                "unsupported_chain",
                f"Chain {name!r} has no valid chain_id in EVM config.",
                source,
            ) from exc
        return name, slug, chain_id

    # --------------------------------------------------------------- fetch

    def _fetch(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        source = self._resolve_source(payload)
        interval = str(payload.get("interval") or _DEFAULT_INTERVAL).strip().lower()
        supported = _COINGECKO_INTERVALS if source == "coingecko" else _INTERVALS
        if interval not in supported:
            raise _FeedError(
                "unsupported_interval",
                f"Source {source} does not support interval {interval!r}. "
                "Use one of: " + ", ".join(supported) + ".",
                source,
            )
        limit = _bounded_int(
            payload.get("limit"), _DEFAULT_CANDLE_LIMIT, _MAX_CANDLE_LIMIT, "limit"
        )
        timeout = _timeout(payload.get("timeout_s"))
        if source == "coingecko":
            return self._fetch_coingecko(payload, interval, limit, timeout)
        if source == "binance":
            return self._fetch_binance(payload, interval, limit, timeout)
        return self._fetch_geckoterminal(payload, interval, limit, timeout)

    def _fetch_geckoterminal(
        self, payload: Dict[str, Any], interval: str, limit: int, timeout: float
    ) -> Dict[str, Any]:
        chain, slug, chain_id = self._resolve_network(payload.get("chain"))
        token = (
            _parse_address(payload["token"], "token") if payload.get("token") else None
        )
        pool = (
            _parse_address(payload["pool_address"], "pool_address")
            if payload.get("pool_address")
            else None
        )
        if pool is None and token is None:
            raise _FeedError(
                "invalid_params", "fetch needs token or pool_address.", "geckoterminal"
            )

        if pool is None:
            pools = self._gecko_pools(slug, token, timeout)  # type: ignore[arg-type]
            pool = pools[0]["pool_address"]

        seconds, timeframe, aggregate = _INTERVALS[interval]
        query = {
            "aggregate": aggregate,
            "limit": limit,
            "currency": "usd",
        }
        if token is not None:
            query["token"] = token
        body = self._get_json(
            f"{_GECKO_BASE}/networks/{slug}/pools/{pool}/ohlcv/{timeframe}",
            query,
            None,
            timeout,
            "geckoterminal",
        )
        rows = self._dig(body, "data", "attributes", "ohlcv_list")
        if not rows:
            raise _FeedError(
                "not_found", "No candles returned for this pool.", "geckoterminal"
            )
        candles, dropped, gaps, stale = _normalize_candles(
            rows, seconds, int(self._clock()), limit=limit
        )
        if not candles:
            raise _FeedError(
                "malformed_payload",
                "Upstream returned no valid candles.",
                "geckoterminal",
            )

        meta = body.get("meta") if isinstance(body, dict) else None
        out: Dict[str, Any] = {
            "status": "ok",
            "source": "geckoterminal",
            "chain": chain,
            "chain_id": chain_id,
            "pool_address": pool,
            "pair": self._pair_label(meta),
            "interval": interval,
            "candles_count": len(candles),
            "complete": len(candles) >= limit and gaps == 0 and dropped == 0,
            "stale": stale,
            "gaps_detected": gaps,
            "dropped_rows": dropped,
            "candles": candles,
        }
        if token is not None:
            out["token"] = token
        return out

    # --------------------------------------------------------------- binance

    def _fetch_binance(
        self, payload: Dict[str, Any], interval: str, limit: int, timeout: float
    ) -> Dict[str, Any]:
        if payload.get("chain") or payload.get("token") or payload.get("pool_address"):
            raise _FeedError(
                "invalid_params",
                "binance takes pair only (chain, token, pool_address are not used).",
                "binance",
            )
        match = _PAIR_RE.match(str(payload.get("pair") or "").strip())
        if not match:
            raise _FeedError(
                "invalid_params",
                "binance needs pair like BTC/USDT (BASE/QUOTE, letters and digits).",
                "binance",
            )
        base, quote = match.group(1).upper(), match.group(2).upper()
        seconds = _INTERVALS[interval][0]
        rows = self._get_json(
            f"https://{_BINANCE_HOST}/api/v3/klines",
            {"symbol": f"{base}{quote}", "interval": interval, "limit": limit},
            None,
            timeout,
            "binance",
        )
        if isinstance(rows, list) and not rows:
            raise _FeedError(
                "not_found", "No candles returned for this pair.", "binance"
            )
        # Binance rows: [open_ms, o, h, l, c, base_volume, close_ms, ...]; the
        # newest row is the candle still forming.
        if isinstance(rows, list):
            rows = [row[:6] if isinstance(row, list) else row for row in rows]
        candles, dropped, gaps, stale = _normalize_candles(
            rows, seconds, int(self._clock()), ts_scale=1000, limit=limit
        )
        if not candles:
            raise _FeedError(
                "malformed_payload", "Upstream returned no valid candles.", "binance"
            )
        return {
            "status": "ok",
            "source": "binance",
            "pair": f"{base}/{quote}",
            "symbol": f"{base}{quote}",
            "interval": interval,
            "candles_count": len(candles),
            "complete": len(candles) >= limit and gaps == 0 and dropped == 0,
            "stale": stale,
            "gaps_detected": gaps,
            "dropped_rows": dropped,
            "candles": candles,
        }

    # ------------------------------------------------------------- coingecko

    def _coingecko_request(
        self, path: str, params: Dict[str, Any], timeout: float
    ) -> Any:
        key = self.credential("COINGECKO_API_KEY")
        headers: Dict[str, str] = {"accept": "application/json"}
        host = _CG_DEMO_HOST
        if key:
            plan = (self.credential("COINGECKO_API_PLAN") or "demo").strip().lower()
            if plan == "pro":
                host = _CG_PRO_HOST
                headers["x-cg-pro-api-key"] = key
            elif plan == "demo":
                headers["x-cg-demo-api-key"] = key
            else:
                raise _FeedError(
                    "invalid_params",
                    "COINGECKO_API_PLAN must be demo or pro.",
                    "coingecko",
                )
        return self._get_json(
            f"https://{host}/api/v3{path}", params, headers, timeout, "coingecko"
        )

    def _fetch_coingecko(
        self, payload: Dict[str, Any], interval: str, limit: int, timeout: float
    ) -> Dict[str, Any]:
        if payload.get("pool_address") or not payload.get("token"):
            raise _FeedError(
                "invalid_params",
                "coingecko fetch needs token (pool_address is not supported).",
                "coingecko",
            )
        chain, platform, chain_id = self._resolve_network(
            payload.get("chain"), _COINGECKO_PLATFORMS, "coingecko"
        )
        token = _parse_address(payload["token"], "token")

        coin = self._coingecko_request(
            f"/coins/{platform}/contract/{token}", {}, timeout
        )
        coin_id = coin.get("id") if isinstance(coin, dict) else None
        if not isinstance(coin_id, str) or not re.match(
            r"^[a-z0-9][a-z0-9._-]*$", coin_id
        ):
            raise _FeedError(
                "malformed_payload", "Upstream returned no valid coin id.", "coingecko"
            )
        symbol = coin.get("symbol")

        # Smallest valid 4h bucket (7, 14 or 30 days) that covers the limit.
        days = next(
            (d for d, max_candles in _COINGECKO_DAY_BUCKETS if limit <= max_candles),
            _COINGECKO_DAY_BUCKETS[-1][0],
        )
        rows = self._coingecko_request(
            f"/coins/{coin_id}/ohlc", {"vs_currency": "usd", "days": days}, timeout
        )
        if isinstance(rows, list) and not rows:
            raise _FeedError(
                "not_found", "No candles returned for this token.", "coingecko"
            )
        candles, dropped, gaps, stale = _normalize_candles(
            rows,
            _COINGECKO_INTERVALS[interval],
            int(self._clock()),
            ts_scale=1000,
            has_volume=False,
            limit=limit,
        )
        if not candles:
            raise _FeedError(
                "malformed_payload", "Upstream returned no valid candles.", "coingecko"
            )
        return {
            "status": "ok",
            "source": "coingecko",
            "chain": chain,
            "chain_id": chain_id,
            "token": token,
            "coin_id": coin_id,
            "pair": (
                f"{symbol.upper()}/USD" if isinstance(symbol, str) and symbol else None
            ),
            "interval": interval,
            "candles_count": len(candles),
            "complete": len(candles) >= limit and gaps == 0 and dropped == 0,
            "stale": stale,
            "gaps_detected": gaps,
            "dropped_rows": dropped,
            "candles": candles,
        }

    # ---------------------------------------------------------- resolve_pool

    def _resolve_pool(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if payload.get("pair"):
            raise _FeedError(
                "invalid_params",
                "resolve_pool takes chain and token, not pair.",
                "geckoterminal",
            )
        source = self._resolve_source(
            {
                **payload,
                # resolve_pool is token based; pool_address is not meaningful.
                "pool_address": None,
            }
        )
        if source != "geckoterminal":
            raise _FeedError(
                "invalid_params",
                "resolve_pool is only available on geckoterminal.",
                source,
            )
        if not payload.get("token"):
            raise _FeedError("invalid_params", "resolve_pool needs token.", source)
        chain, slug, chain_id = self._resolve_network(payload.get("chain"))
        token = _parse_address(payload["token"], "token")
        limit = _bounded_int(
            payload.get("limit"), _DEFAULT_POOL_LIMIT, _MAX_POOL_LIMIT, "limit"
        )
        timeout = _timeout(payload.get("timeout_s"))
        pools = self._gecko_pools(slug, token, timeout)[:limit]
        return {
            "status": "ok",
            "source": "geckoterminal",
            "chain": chain,
            "chain_id": chain_id,
            "token": token,
            "pools": pools,
        }

    def _gecko_pools(
        self, slug: str, token: str, timeout: float
    ) -> List[Dict[str, Any]]:
        """Pools for a token, ranked by liquidity (reserve_in_usd) descending."""
        body = self._get_json(
            f"{_GECKO_BASE}/networks/{slug}/tokens/{token}/pools",
            {"page": 1},
            None,
            timeout,
            "geckoterminal",
        )
        items = body.get("data") if isinstance(body, dict) else None
        if not isinstance(items, list) or not items:
            raise _FeedError(
                "not_found", "No pools found for this token.", "geckoterminal"
            )
        ranked: List[Tuple[Decimal, str, Dict[str, Any]]] = []
        for item in items:
            attrs = item.get("attributes") if isinstance(item, dict) else None
            if not isinstance(attrs, dict):
                continue
            try:
                address = _parse_address(attrs.get("address"), "pool address")
            except _FeedError:
                continue
            liquidity = _to_decimal(attrs.get("reserve_in_usd"))
            if liquidity is None or liquidity < 0:
                continue
            volume_info = attrs.get("volume_usd")
            volume = _to_decimal(
                volume_info.get("h24") if isinstance(volume_info, dict) else None
            )
            if volume is not None and volume < 0:
                volume = None
            relationships = item.get("relationships")
            dex_rel = (
                relationships.get("dex") if isinstance(relationships, dict) else None
            )
            dex_data = dex_rel.get("data") if isinstance(dex_rel, dict) else None
            dex = dex_data.get("id") if isinstance(dex_data, dict) else None
            if not isinstance(dex, str):
                dex = None
            entry = {
                "pool_address": address,
                "name": str(attrs.get("name") or ""),
                "dex": dex,
                "liquidity_usd": _decimal_str(liquidity),
                "volume_24h_usd": _decimal_str(volume) if volume is not None else None,
            }
            ranked.append((liquidity, address, entry))
        if not ranked:
            raise _FeedError(
                "malformed_payload",
                "Upstream returned no usable pools.",
                "geckoterminal",
            )
        ranked.sort(key=lambda row: (-row[0], row[1]))
        return [row[2] for row in ranked]

    # ------------------------------------------------------------------ http

    @staticmethod
    def _dig(body: Any, *path: str) -> Any:
        cur = body
        for key in path:
            if not isinstance(cur, dict) or key not in cur:
                raise _FeedError(
                    "malformed_payload",
                    f"Upstream payload is missing {'.'.join(path)}.",
                )
            cur = cur[key]
        return cur

    @staticmethod
    def _pair_label(meta: Any) -> Optional[str]:
        if not isinstance(meta, dict):
            return None
        base_info = meta.get("base")
        quote_info = meta.get("quote")
        base = base_info.get("symbol") if isinstance(base_info, dict) else None
        quote = quote_info.get("symbol") if isinstance(quote_info, dict) else None
        if isinstance(base, str) and base and isinstance(quote, str) and quote:
            return f"{base}/{quote}"
        return None

    @staticmethod
    def _binance_code(resp: Any) -> Optional[int]:
        """Binance error code from a JSON body such as {"code": -1121, ...}."""
        try:
            body = json.loads(resp.text)
        except (ValueError, TypeError):
            return None
        code = body.get("code") if isinstance(body, dict) else None
        if isinstance(code, bool) or not isinstance(code, int):
            return None
        return code

    def _get_json(
        self,
        url: str,
        params: Dict[str, Any],
        headers: Optional[Dict[str, str]],
        timeout: float,
        source: str,
    ) -> Any:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_HOSTS:
            raise _FeedError(
                "invalid_params", "Request host is not on the allowlist.", source
            )
        try:
            resp = self._session.get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
                allow_redirects=False,
            )
        except requests.Timeout as exc:
            raise _FeedError(
                "timeout", f"Upstream request timed out after {timeout}s.", source
            ) from exc
        except requests.RequestException as exc:
            raise _FeedError(
                "upstream_error",
                f"Upstream request failed ({type(exc).__name__}).",
                source,
            ) from exc

        status = resp.status_code
        if status == 429:
            raise _FeedError(
                "rate_limited",
                "Upstream API returned HTTP 429; retry after backoff.",
                source,
            )
        if status == 404:
            raise _FeedError("not_found", "Upstream returned HTTP 404.", source)
        if status == 400 and source == "binance" and self._binance_code(resp) == -1121:
            raise _FeedError("not_found", "Unknown trading pair.", source)
        if 300 <= status < 400:
            raise _FeedError(
                "unexpected_redirect",
                f"Upstream returned HTTP {status} redirect; refusing to follow.",
                source,
            )
        if status >= 400:
            raise _FeedError(
                "upstream_error", f"Upstream returned HTTP {status}.", source
            )
        try:
            # parse_float keeps full precision: tiny prices stay exact text.
            return json.loads(resp.text, parse_float=Decimal)
        except (ValueError, TypeError) as exc:
            raise _FeedError(
                "malformed_payload", "Upstream returned invalid JSON.", source
            ) from exc
