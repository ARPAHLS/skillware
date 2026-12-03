# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Read-only EIP-1559 / legacy gas fee preview for common agent operations."""

from __future__ import annotations

import os
from decimal import Decimal, ROUND_HALF_UP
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
    "low": (1.05, 0.8),
    "medium": (1.25, 1.0),
    "high": (1.5, 1.5),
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

        rpc_url_override = str(payload.get("rpc_url") or "").strip() or None
        try:
            rpc_url = rpc_url_override or resolve_rpc_url(
                chain, credential_fn=self.credential
            )
        except Exception as exc:
            return {
                "status": "missing_config",
                "error": str(exc),
                "chain": chain,
            }

        timeout_s = self._as_float(payload.get("timeout_s"), _DEFAULT_TIMEOUT_S)
        timeout_s = max(0.1, min(timeout_s, _MAX_TIMEOUT_S))

        try:
            fees = self._compute_fees(rpc_url=rpc_url, tier=tier, timeout_s=timeout_s)
        except Exception as exc:
            return {
                "status": "error",
                "error": str(exc),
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
            try:
                price = float(eth_usd)
                if price < 0:
                    raise ValueError("eth_usd must be >= 0")
                result["estimated_cost_usd"] = float(
                    (Decimal(cost_wei) / _WEI * Decimal(str(price))).quantize(
                        Decimal("0.000001"), rounding=ROUND_HALF_UP
                    )
                )
                result["eth_usd"] = price
            except (TypeError, ValueError) as exc:
                return {"status": "error", "error": f"Invalid eth_usd: {exc}"}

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
            priced = max(1, int(gas_price * base_mult))
            return {
                "fee_type": "legacy",
                "fee_per_gas_wei": priced,
                "gas_price_wei": priced,
            }

        priority_raw = self._read_priority_fee(rpc_url, timeout_s, base_fee=base_fee)
        priority = max(1, int(priority_raw * tip_mult))
        max_fee = max(int(base_fee * base_mult) + priority, priority)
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
            return value
        except Exception:
            one_gwei = 10**9
            return min(max(base_fee // 10, 1), one_gwei)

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
    def _as_float(raw: Any, default: float) -> float:
        if raw is None or raw == "":
            return default
        return float(raw)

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
