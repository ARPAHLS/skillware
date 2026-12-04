# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Read-only EIP-1559 / legacy gas fee preview for common agent operations."""

from __future__ import annotations

import math
import os
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Callable, Dict, Mapping, Optional
from urllib.parse import urlparse

import requests

from skillware.core.base_skill import BaseSkill
from skillware.core.evm_config import resolve_chain, resolve_rpc_url
from skillware.core.mail_config import (
    load_addressbook_yaml,
    resolve_addressbook_path,
    resolve_recipient_query,
)

# (base_fee_multiplier, priority_tip_multiplier) — medium aligns with
# defi/evm_tx_handler "normal".
_TIER_MULTIPLIERS = {
    "low": (Decimal("1.05"), Decimal("0.8")),
    "medium": (Decimal("1.25"), Decimal("1.0")),
    "high": (Decimal("1.5"), Decimal("1.5")),
}

_OPERATION_GAS_LIMIT = {
    "native_transfer": 21_000,
    "erc20_transfer": 75_000,
    "uni_v2_swap": 250_000,
}
_MAX_TEMPLATE_GAS = 500_000
_DEFAULT_TIMEOUT_S = 5.0
_MAX_TIMEOUT_S = 30.0
_GWEI = Decimal(10) ** 9
_WEI = Decimal(10) ** 18
_ONE_GWEI_WEI = 10**9

RpcCaller = Callable[[str, str, list, float], Any]


def _gwei_str(wei: int) -> str:
    value = (Decimal(wei) / _GWEI).quantize(
        Decimal("0.000000001"), rounding=ROUND_HALF_UP
    )
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _native_str(wei: int) -> str:
    value = (Decimal(wei) / _WEI).quantize(
        Decimal("0.000000000000000001"), rounding=ROUND_HALF_UP
    )
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _scale_wei(amount: int, multiplier: Decimal) -> int:
    scaled = (Decimal(amount) * multiplier).to_integral_value(rounding=ROUND_HALF_UP)
    return max(1, int(scaled))


class GasEstimatorSkill(BaseSkill):
    """Estimate gas units and EIP-1559 / legacy fees for fixed operation templates."""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        *,
        rpc_call: Optional[RpcCaller] = None,
    ):
        super().__init__(config=config)
        self._session = requests.Session()
        self._rpc_call = rpc_call or self._default_rpc_call

    @property
    def manifest(self) -> Dict[str, Any]:
        return self.load_manifest_from_dir(os.path.dirname(__file__))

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
            return {"status": "error", "error": str(exc)}

        action = str(payload.get("action") or "").strip().lower()
        if action != "estimate":
            return {
                "status": "error",
                "error": f"Unsupported action {action!r}; only 'estimate' is available.",
            }

        chain = str(payload.get("chain") or "").strip().lower()
        if not chain:
            return {"status": "error", "error": "chain is required."}

        operation = str(payload.get("operation") or "").strip().lower()
        if operation not in _OPERATION_GAS_LIMIT:
            return {
                "status": "error",
                "error": (
                    f"Unknown operation {operation!r}. "
                    "Use native_transfer, erc20_transfer, or uni_v2_swap."
                ),
            }

        tier = str(payload.get("gas_tier") or "medium").strip().lower()
        if tier not in _TIER_MULTIPLIERS:
            return {
                "status": "error",
                "error": f"Unknown gas_tier {tier!r}. Use low, medium, or high.",
            }

        gas_limit = int(_OPERATION_GAS_LIMIT[operation])
        if gas_limit <= 0 or gas_limit > _MAX_TEMPLATE_GAS:
            return {
                "status": "error",
                "error": f"gas_limit {gas_limit} outside constitution cap.",
            }

        try:
            chain_cfg = resolve_chain(chain, require_enabled=True)
            chain_id = int(chain_cfg["chain_id"])
        except Exception as exc:
            return {"status": "error", "error": str(exc), "chain": chain}

        native_symbol = str(chain_cfg.get("native_symbol") or "eth").upper()

        rpc_url_override = str(payload.get("rpc_url") or "").strip() or None
        if rpc_url_override is not None:
            validated = self._validate_rpc_url(rpc_url_override)
            if validated.get("status") != "ok":
                return validated
            rpc_url = validated["url"]
        else:
            try:
                rpc_url = resolve_rpc_url(chain, credential_fn=self.credential)
            except Exception as exc:
                return {
                    "status": "missing_config",
                    "error": str(exc),
                    "chain": chain,
                }

        timeout_raw = payload.get("timeout_s")
        try:
            timeout_s = self._as_finite_float(
                timeout_raw, _DEFAULT_TIMEOUT_S, field="timeout_s"
            )
        except ValueError as exc:
            return {"status": "error", "error": str(exc), "chain": chain}
        timeout_s = max(0.1, min(timeout_s, _MAX_TIMEOUT_S))

        try:
            fees = self._compute_fees(rpc_url=rpc_url, tier=tier, timeout_s=timeout_s)
        except Exception as exc:
            return {
                "status": "error",
                "error": self._redact_error(str(exc), rpc_url),
                "chain": chain,
                "endpoint": self._safe_host(rpc_url),
            }

        fee_per_gas = int(fees["fee_per_gas_wei"])
        if fee_per_gas <= 0:
            return {
                "status": "error",
                "error": "Resolved fee per gas was non-positive.",
                "chain": chain,
            }

        cost_wei = gas_limit * fee_per_gas
        result: Dict[str, Any] = {
            "status": "ok",
            "chain": chain,
            "chain_id": chain_id,
            "native_symbol": native_symbol,
            "operation": operation,
            "tier": tier,
            "gas_limit": gas_limit,
            "fee_type": fees["fee_type"],
            "estimated_cost_native": _native_str(cost_wei),
            "estimated_cost_wei": str(cost_wei),
            "endpoint": self._safe_host(rpc_url),
        }
        if fees["fee_type"] == "eip1559":
            result["max_fee_per_gas_gwei"] = _gwei_str(fees["max_fee_wei"])
            result["max_priority_fee_gwei"] = _gwei_str(fees["priority_wei"])
            result["max_fee_per_gas_wei"] = str(fees["max_fee_wei"])
            result["max_priority_fee_wei"] = str(fees["priority_wei"])
        else:
            result["gas_price_gwei"] = _gwei_str(fees["gas_price_wei"])
            result["gas_price_wei"] = str(fees["gas_price_wei"])

        eth_usd = payload.get("eth_usd")
        if eth_usd is not None:
            usd = self._parse_eth_usd(eth_usd, cost_wei=cost_wei)
            if usd.get("status") != "ok":
                return usd
            result["estimated_cost_usd"] = usd["estimated_cost_usd"]
            result["eth_usd"] = usd["eth_usd"]

        to_raw = payload.get("to")
        if to_raw is not None and str(to_raw).strip():
            resolved = self._resolve_to(str(to_raw).strip())
            if resolved.get("status") != "ok":
                return resolved
            result["to"] = resolved["address"]
            if resolved.get("to_source"):
                result["to_source"] = resolved["to_source"]

        return result

    def _compute_fees(
        self, *, rpc_url: str, tier: str, timeout_s: float
    ) -> Dict[str, Any]:
        base_mult, tip_mult = _TIER_MULTIPLIERS[tier]
        base_fee = self._read_base_fee(rpc_url, timeout_s)

        if base_fee is None:
            gas_price = self._read_gas_price(rpc_url, timeout_s)
            if gas_price <= 0:
                raise ValueError("eth_gasPrice returned a non-positive value.")
            priced = _scale_wei(gas_price, base_mult)
            return {
                "fee_type": "legacy",
                "fee_per_gas_wei": priced,
                "gas_price_wei": priced,
            }

        priority_raw = self._read_priority_fee(rpc_url, timeout_s, base_fee=base_fee)
        priority = _scale_wei(priority_raw, tip_mult)
        max_fee = max(_scale_wei(base_fee, base_mult) + priority, priority)
        return {
            "fee_type": "eip1559",
            "fee_per_gas_wei": max_fee,
            "max_fee_wei": max_fee,
            "priority_wei": priority,
            "base_fee_wei": base_fee,
        }

    def _read_base_fee(self, rpc_url: str, timeout_s: float) -> Optional[int]:
        block = self._rpc_call(
            rpc_url, "eth_getBlockByNumber", ["latest", False], timeout_s
        )
        if not isinstance(block, Mapping):
            return None
        raw = block.get("baseFeePerGas")
        if raw is None:
            return None
        try:
            value = self._parse_hex_int(raw)
        except Exception:
            return None
        if isinstance(value, bool) or value <= 0:
            return None
        return value

    def _read_gas_price(self, rpc_url: str, timeout_s: float) -> int:
        raw = self._rpc_call(rpc_url, "eth_gasPrice", [], timeout_s)
        return self._parse_hex_int(raw)

    def _read_priority_fee(
        self, rpc_url: str, timeout_s: float, *, base_fee: int
    ) -> int:
        try:
            raw = self._rpc_call(rpc_url, "eth_maxPriorityFeePerGas", [], timeout_s)
            value = self._parse_hex_int(raw)
            if isinstance(value, bool) or value < 0:
                raise ValueError("invalid priority fee")
            # 0x0 tip is valid from RPC; still apply a floor of 1 wei after scaling.
            return value
        except Exception:
            return min(max(base_fee // 10, 1), _ONE_GWEI_WEI)

    def _resolve_to(self, raw: str) -> Dict[str, Any]:
        text = raw.strip()
        if text.startswith("0x") or text.startswith("0X"):
            if len(text) != 42:
                return {
                    "status": "error",
                    "error": f"Invalid EVM address for to: {raw!r}.",
                }
            try:
                int(text[2:], 16)
            except ValueError:
                return {
                    "status": "error",
                    "error": f"Invalid EVM address for to: {raw!r}.",
                }
            return {"status": "ok", "address": text, "to_source": "literal"}

        try:
            path = resolve_addressbook_path()
            data = load_addressbook_yaml(path)
            match = resolve_recipient_query(data, text)
        except Exception as exc:
            return {
                "status": "error",
                "error": f"Address book lookup failed: {exc}",
            }
        status = str(match.get("status") or "")
        if status == "resolved":
            address = match.get("address")
            if not address:
                return {
                    "status": "error",
                    "error": f"Contact {text!r} has no public_0x.",
                }
            return {
                "status": "ok",
                "address": str(address),
                "to_source": str(match.get("recipient_source") or "addressbook"),
            }
        if status == "needs_input":
            return {
                "status": "error",
                "error": match.get("agent_hint")
                or f"Ambiguous address-book match for {text!r}.",
            }
        if status == "missing_config":
            return {
                "status": "missing_config",
                "error": match.get("message")
                or match.get("agent_hint")
                or f"Contact {text!r} has no public_0x.",
            }
        return {
            "status": "error",
            "error": match.get("message")
            or match.get("agent_hint")
            or f"No address-book contact matched {text!r}.",
        }

    def _default_rpc_call(
        self, url: str, method: str, params: list, timeout_s: float
    ) -> Any:
        response = self._session.post(
            url,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            timeout=timeout_s,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError(f"Invalid JSON-RPC response for {method}.")
        if payload.get("error"):
            err = payload["error"]
            if isinstance(err, dict):
                raise ValueError(err.get("message") or str(err))
            raise ValueError(str(err))
        return payload.get("result")

    def _parse_eth_usd(self, eth_usd: Any, *, cost_wei: int) -> Dict[str, Any]:
        try:
            price = float(eth_usd)
        except (TypeError, ValueError) as exc:
            return {"status": "error", "error": f"Invalid eth_usd: {exc}"}
        if not math.isfinite(price) or price < 0:
            return {
                "status": "error",
                "error": "eth_usd must be a finite number >= 0.",
            }
        try:
            usd = float(
                (Decimal(cost_wei) / _WEI * Decimal(str(price))).quantize(
                    Decimal("0.000001"), rounding=ROUND_HALF_UP
                )
            )
        except (InvalidOperation, ValueError) as exc:
            return {"status": "error", "error": f"Invalid eth_usd: {exc}"}
        if not math.isfinite(usd):
            return {
                "status": "error",
                "error": "eth_usd produced a non-finite estimated_cost_usd.",
            }
        return {
            "status": "ok",
            "estimated_cost_usd": usd,
            "eth_usd": price,
        }

    def _validate_rpc_url(self, url: str) -> Dict[str, Any]:
        try:
            parsed = urlparse(url)
        except Exception:
            return {"status": "error", "error": f"Invalid rpc_url: {url!r}."}
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return {
                "status": "error",
                "error": (
                    "rpc_url must be an http(s) URL with a hostname "
                    "(file:// and other schemes are rejected)."
                ),
            }
        return {"status": "ok", "url": url}

    def _redact_error(self, message: str, rpc_url: str) -> str:
        text = str(message or "")
        safe = self._safe_host(rpc_url)
        if rpc_url and rpc_url in text:
            text = text.replace(rpc_url, safe)
        # Also scrub common embedded-key path patterns if the host leaked alone.
        try:
            parsed = urlparse(rpc_url)
            if parsed.path and len(parsed.path) > 1 and parsed.path in text:
                text = text.replace(parsed.path, "/")
        except Exception:
            pass
        return text

    @staticmethod
    def _parse_hex_int(raw: Any) -> int:
        if isinstance(raw, bool):
            raise ValueError("boolean is not a valid integer quantity")
        if isinstance(raw, int):
            return raw
        text = str(raw).strip().lower()
        if text.startswith("0x"):
            return int(text, 16)
        return int(text)

    @staticmethod
    def _as_finite_float(raw: Any, default: float, *, field: str) -> float:
        if raw is None or raw == "":
            return default
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(f"{field} must be a finite number.")
        return value

    @staticmethod
    def _safe_host(url: str) -> str:
        try:
            parsed = urlparse(url)
            if parsed.scheme and parsed.hostname:
                netloc = parsed.hostname
                if parsed.port:
                    netloc = f"{netloc}:{parsed.port}"
                return f"{parsed.scheme}://{netloc}"
        except Exception:
            pass
        return "redacted"
