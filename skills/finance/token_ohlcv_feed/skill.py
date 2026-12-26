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
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from skillware.core.base_skill import BaseSkill
from skillware.core.evm_config import resolve_chain

_GECKO_HOST = "api.geckoterminal.com"
_GECKO_BASE = f"https://{_GECKO_HOST}/api/v2"

# Hosts this skill may contact. Every request is checked against this set.
_ALLOWED_HOSTS = frozenset({_GECKO_HOST})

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
_SOURCES = ("auto", "geckoterminal")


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
    return dec if dec.is_finite() else None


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


def _to_epoch(value: Any) -> Optional[int]:
    dec = _to_decimal(value)
    if dec is None or dec <= 0 or dec != dec.to_integral_value():
        return None
    return int(dec)


def _normalize_candles(
    rows: Any, interval_s: int, now: int
) -> Tuple[List[Dict[str, str]], int, int, bool]:
    """Normalize raw ``[ts, o, h, l, c, v]`` rows.

    Returns ``(candles, dropped_rows, gaps_detected, stale)``. Candles are
    ascending by time and deduplicated (first occurrence wins). Rows with a
    bad timestamp, a non-numeric / non-finite / negative value, or the wrong
    shape are dropped and counted, never repaired.
    """
    if not isinstance(rows, list):
        raise _FeedError("malformed_payload", "OHLCV rows must be a list.")

    dropped = 0
    by_ts: Dict[int, Tuple[Decimal, ...]] = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            dropped += 1
            continue
        ts = _to_epoch(row[0])
        values = [_to_decimal(item) for item in row[1:6]]
        if ts is None or any(v is None or v < 0 for v in values):
            dropped += 1
            continue
        if ts in by_ts:
            continue
        by_ts[ts] = tuple(values)  # type: ignore[arg-type]

    ordered = sorted(by_ts)
    candles = [
        {
            "t": _iso_utc(ts),
            "o": _decimal_str(by_ts[ts][0]),
            "h": _decimal_str(by_ts[ts][1]),
            "l": _decimal_str(by_ts[ts][2]),
            "c": _decimal_str(by_ts[ts][3]),
            "v": _decimal_str(by_ts[ts][4]),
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
        payload = dict(params or {})
        payload.update(kwargs)
        try:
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
            return _error(exc.code, exc.message, exc.source)

    # -------------------------------------------------------------- routing

    @staticmethod
    def _resolve_source(payload: Dict[str, Any]) -> str:
        source = str(payload.get("source") or "auto").strip().lower()
        if source not in _SOURCES:
            raise _FeedError("invalid_params", f"Unsupported source {source!r}.")
        if source != "auto":
            return source
        if payload.get("chain") and (
            payload.get("token") or payload.get("pool_address")
        ):
            return "geckoterminal"
        raise _FeedError(
            "invalid_params",
            "source auto needs chain plus token or pool_address.",
        )

    @staticmethod
    def _resolve_network(chain: Any) -> Tuple[str, str, int]:
        """Return ``(chain, gecko_slug, chain_id)`` or fail closed."""
        name = str(chain or "").strip().lower()
        if not name:
            raise _FeedError("invalid_params", "chain is required.")
        try:
            cfg = resolve_chain(name, require_enabled=False)
        except ValueError as exc:
            raise _FeedError("unsupported_chain", str(exc), "geckoterminal") from exc
        slug = _GECKO_NETWORKS.get(name)
        if slug is None:
            mapped = ", ".join(sorted(_GECKO_NETWORKS))
            raise _FeedError(
                "unsupported_chain",
                f"Chain {name!r} has no GeckoTerminal mapping. Mapped chains: {mapped}.",
                "geckoterminal",
            )
        try:
            chain_id = int(cfg["chain_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise _FeedError(
                "unsupported_chain",
                f"Chain {name!r} has no valid chain_id in EVM config.",
                "geckoterminal",
            ) from exc
        return name, slug, chain_id

    # --------------------------------------------------------------- fetch

    def _fetch(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        source = self._resolve_source(payload)
        interval = str(payload.get("interval") or _DEFAULT_INTERVAL).strip().lower()
        if interval not in _INTERVALS:
            raise _FeedError(
                "unsupported_interval",
                f"Unsupported interval {interval!r}. Use one of: "
                + ", ".join(_INTERVALS)
                + ".",
                source,
            )
        limit = _bounded_int(
            payload.get("limit"), _DEFAULT_CANDLE_LIMIT, _MAX_CANDLE_LIMIT, "limit"
        )
        timeout = _timeout(payload.get("timeout_s"))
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
            rows, seconds, int(self._clock())
        )
        if not candles:
            raise _FeedError(
                "malformed_payload",
                "Upstream returned no valid candles.",
                "geckoterminal",
            )
        candles = candles[-limit:]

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

    # ---------------------------------------------------------- resolve_pool

    def _resolve_pool(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        source = self._resolve_source(
            {
                **payload,
                # resolve_pool is token based; pool_address is not meaningful.
                "pool_address": None,
            }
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
            volume = _to_decimal((attrs.get("volume_usd") or {}).get("h24"))
            dex = None
            rel = (item.get("relationships") or {}).get("dex") or {}
            if isinstance(rel.get("data"), dict):
                dex = rel["data"].get("id")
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
        base = (meta.get("base") or {}).get("symbol")
        quote = (meta.get("quote") or {}).get("symbol")
        if base and quote:
            return f"{base}/{quote}"
        return None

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
        if 300 <= status < 400:
            raise _FeedError(
                "upstream_error",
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
