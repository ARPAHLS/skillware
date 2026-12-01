# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""
EVM transaction handler — structured intent, Uni V2 quote/preview/execute,
transfer, balances, setup diagnostics, and wallet info for a dedicated agent wallet.
"""

from __future__ import annotations

import copy
import os
import re
import sys
import time
from collections.abc import Mapping
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

import requests
import yaml
from eth_account import Account
from web3 import Web3
from web3.contract import Contract

from skillware.core.base_skill import BaseSkill

_SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
if _SKILL_DIR not in sys.path:
    sys.path.insert(0, _SKILL_DIR)
from abis import ERC20_ABI, MAX_UINT256, ROUTER_V2_ABI  # noqa: E402

_COINGECKO_PLATFORM = {
    "ethereum": "ethereum",
    "base": "base",
    "arbitrum": "arbitrum-one",
    "optimism": "optimistic-ethereum",
    "polygon": "polygon-pos",
    "bsc": "binance-smart-chain",
}
_COINGECKO_NATIVE_ID = {
    "eth": "ethereum",
    "pol": "polygon-ecosystem-token",
    "matic": "polygon-ecosystem-token",
    "bnb": "binancecoin",
    "usdc": "usd-coin",
}
_PUBLIC_READ_RPCS = {
    "ethereum": "https://ethereum-rpc.publicnode.com",
    "base": "https://mainnet.base.org",
    "arbitrum": "https://arbitrum-one-rpc.publicnode.com",
    "optimism": "https://optimism-rpc.publicnode.com",
    "polygon": "https://polygon-bor-rpc.publicnode.com",
    "bsc": "https://bsc-rpc.publicnode.com",
    "sepolia": "https://ethereum-sepolia-rpc.publicnode.com",
}
_ZERO_RESET_TOKENS = frozenset(
    {
        "0xdac17f958d2ee523a2206206994597c13d831ec7",  # Ethereum mainnet USDT
    }
)

_ETH_ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_PREFERENCE_KEYS = frozenset(
    {
        "default_chain",
        "default_spend_asset",
        "gas_policy",
        "confirm_before_send",
        "slippage_bps",
        "max_trade_usd",
        "allowed_chains",
        "allowed_tokens",
        "private_key_env",
        "approval_mode",
        "allow_public_rpc_fallback",
    }
)
# (base_fee_multiplier, priority_tip_multiplier)
_GAS_MULTIPLIERS = {
    "low": (1.05, 0.8),
    "normal": (1.25, 1.0),
    "high": (1.5, 1.5),
    "aggressive": (2.0, 2.0),
}
_NATIVE_TRANSFER_GAS = 21_000
_ERC20_TRANSFER_GAS = 75_000
_SWAP_GAS_BUFFER = 250_000
_PREVIEW_DRIFT_WARNING = (
    "execute re-quotes on-chain at broadcast time; preview amounts may drift."
)
_QUOTE_BEFORE_EXECUTE_WARNING = (
    "Call quote (or preview) immediately before user confirmation and execute."
)


class _MissingRpcError(ValueError):
    """Structured missing RPC error converted to status='missing_config'."""

    def __init__(self, chain: str, env_key: str):
        self.chain = chain
        self.env_key = env_key
        super().__init__(
            f"Missing RPC URL for chain {chain!r}: set environment variable {env_key}."
        )

    def to_response(self) -> Dict[str, Any]:
        return {
            "status": "missing_config",
            "error_code": "missing_rpc_url",
            "message": str(self),
            "agent_hint": (
                f"Set {self.env_key} in your local .env file or run "
                f"`skillware evm init` and `skillware evm rpc set {self.chain} <url>`."
            ),
            "setup": {
                "chain": self.chain,
                "env_var": self.env_key,
                "cli_commands": [
                    "skillware evm init",
                    f"skillware evm rpc set {self.chain} <https-rpc-url>",
                    "skillware evm chains list",
                ],
                "public_fallback_hint": (
                    "For read-only balances/quotes without a dedicated RPC, opt in with "
                    "EVM_ALLOW_PUBLIC_RPC_FALLBACK=1 or update_preferences(allow_public_rpc_fallback=True)."
                ),
                "docs": "docs/usage/evm_operator_config.md",
            },
        }


class _UnsupportedSwapChainError(ValueError):
    """Raised when swap actions target a chain without router_v2/weth."""

    def __init__(self, chain: str, missing_key: str):
        self.chain = chain
        self.missing_key = missing_key
        super().__init__(
            f"Chain {chain!r} does not configure '{missing_key}' for Uniswap V2 swaps. "
            "Balances and transfers are still supported on this chain."
        )


class _SimulationRevertedError(ValueError):
    """Raised when pre-broadcast estimate_gas detects a contract revert."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Pre-broadcast transaction simulation reverted: {reason}")


class EvmTxHandlerSkill(BaseSkill):
    """Structured EVM buy/sell quotes and transfers for a dedicated agent wallet."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config or {})
        self._skill_dir = os.path.dirname(os.path.abspath(__file__))
        self._data_dir = os.path.join(self._skill_dir, "data")
        self._legacy_addressbook = self._load_yaml("addressbook.yaml")
        self.chains = self._build_chain_registry()
        self.tokens = self._build_token_registry()
        self.user_config = self._load_user_config()
        self._web3_cache: Dict[str, Web3] = {}
        self._rpc_source_cache: Dict[str, str] = {}

    @property
    def manifest(self) -> Dict[str, Any]:
        path = os.path.join(self._skill_dir, "manifest.yaml")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(params, dict):
            return self._error("params must be an object")
        action = (params.get("action") or "").strip().lower()
        intent = params.get("intent") or {}
        if not isinstance(intent, dict):
            return self._error("intent must be an object")

        handlers = {
            "setup_check": self._action_setup_check,
            "resolve": self._action_resolve,
            "quote": self._action_quote,
            "preview": self._action_preview,
            "execute": self._action_execute,
            "transfer": self._action_transfer,
            "balances": self._action_balances,
            "wallet_info": self._action_wallet_info,
            "update_preferences": self._action_update_preferences,
        }
        if action not in handlers:
            return self._error(
                f"Unknown action {action!r}. "
                f"Use one of: {', '.join(sorted(handlers))}."
            )

        try:
            return handlers[action](intent, params)
        except _MissingRpcError as exc:
            return exc.to_response()
        except _UnsupportedSwapChainError as exc:
            return {
                "status": "error",
                "error_code": "unsupported_swap_chain",
                "message": str(exc),
                "agent_hint": (
                    f"Uniswap V2 swaps require 'router_v2' and 'weth' in evm.yaml for "
                    f"{exc.chain!r}. Use 'ethereum' or 'base' for swaps, or configure a router."
                ),
            }
        except _SimulationRevertedError as exc:
            return {
                "status": "error",
                "error_code": "simulation_reverted",
                "message": self._safe_error_message(exc),
                "agent_hint": (
                    "Pre-broadcast gas estimation reverted. Check token allowance, slippage, "
                    "liquidity, and balance before retrying."
                ),
            }
        except ValueError as exc:
            return self._error(self._safe_error_message(exc))
        except Exception as exc:
            return self._error(self._safe_error_message(exc))

    # --- Config & registry ---

    def _load_yaml(self, name: str) -> Dict[str, Any]:
        path = os.path.join(self._data_dir, name)
        if not os.path.exists(path):
            return {}
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return data if isinstance(data, dict) else {}

    def _build_chain_registry(self) -> Dict[str, Any]:
        bundle = self._load_yaml("chains.yaml")
        try:
            from skillware.core.evm_config import load_merged_evm_config

            merged = load_merged_evm_config()
            result = copy.deepcopy(bundle)
            for name, cfg in merged.chains.items():
                if not isinstance(cfg, dict):
                    continue
                if cfg.get("enabled") is False:
                    result.pop(name, None)
                    continue
                overlay = {k: v for k, v in cfg.items() if k != "enabled"}
                if name in result:
                    result[name].update(overlay)
                else:
                    result[name] = overlay
            return result
        except Exception:
            return bundle

    def _build_token_registry(self) -> Dict[str, Any]:
        bundle = self._load_yaml("tokens.yaml")
        try:
            from skillware.core.evm_config import load_merged_evm_config

            merged = load_merged_evm_config()
            result = copy.deepcopy(bundle)
            for chain, chain_tokens in merged.tokens.items():
                if not isinstance(chain_tokens, dict):
                    continue
                result.setdefault(chain, {})
                result[chain].update(chain_tokens)
            return result
        except Exception:
            return bundle

    def _user_config_path(self) -> Path:
        try:
            from skillware.core.config import global_config_dir

            return global_config_dir() / "evm_tx_handler.yaml"
        except Exception:
            return Path.home() / ".config" / "skillware" / "evm_tx_handler.yaml"

    def _load_user_config(self) -> Dict[str, Any]:
        defaults: Dict[str, Any] = {
            "default_chain": "ethereum",
            "default_spend_asset": "usdc",
            "gas_policy": "normal",
            "confirm_before_send": True,
            "slippage_bps": 50,
            "approval_mode": "exact",
            "allow_public_rpc_fallback": False,
            "private_key_env": "AGENT_WALLET_PRIVATE_KEY",
        }
        # Legacy bundled config.yaml fallback (read-only)
        legacy_path = os.path.join(self._skill_dir, "config.yaml")
        if os.path.exists(legacy_path):
            with open(legacy_path, "r", encoding="utf-8") as f:
                loaded = yaml.safe_load(f) or {}
            if isinstance(loaded, dict):
                defaults.update(loaded)
        # User-level config takes precedence (survives pip upgrades)
        user_path = self._user_config_path()
        if user_path.is_file():
            with open(user_path, "r", encoding="utf-8") as f:
                loaded_user = yaml.safe_load(f) or {}
            if isinstance(loaded_user, dict):
                defaults.update(loaded_user)
        return defaults

    def _save_user_config(self, updates: Dict[str, Any]) -> Path:
        merged = copy.deepcopy(self.user_config)
        merged.update(updates)
        target = self._user_config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.parent / f"{target.name}.{uuid4().hex[:8]}.tmp"
        try:
            tmp.write_text(
                yaml.safe_dump(merged, default_flow_style=False, sort_keys=False),
                encoding="utf-8",
            )
            for attempt in range(6):
                try:
                    os.replace(tmp, target)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.015 * (attempt + 1))
        except Exception:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
            raise
        self.user_config = merged
        return target

    def _native_meta(self, chain: str) -> Tuple[str, int]:
        cfg = self.chains.get(chain) or {}
        sym = str(cfg.get("native_symbol") or "eth").strip().lower()
        try:
            dec = int(cfg.get("native_decimals") or 18)
        except (TypeError, ValueError):
            dec = 18
        return sym, dec

    def _chain_key(self, chain: Optional[str]) -> str:
        key = (
            (chain or self.user_config.get("default_chain") or "ethereum")
            .strip()
            .lower()
        )
        if key not in self.chains:
            raise ValueError(
                f"Unknown chain {key!r}. Supported: {', '.join(self.chains)}."
            )
        allowed = self.user_config.get("allowed_chains")
        if allowed and key not in [c.lower() for c in allowed]:
            raise ValueError(f"Chain {key!r} is not in allowed_chains.")
        return key

    def _token_allowed(self, symbol: str) -> None:
        allowed = self.user_config.get("allowed_tokens")
        if allowed and symbol.lower() not in [t.lower() for t in allowed]:
            raise ValueError(f"Token {symbol!r} is not in allowed_tokens.")

    def _resolve_token_meta(
        self, chain: str, symbol: str, *, w3: Optional[Web3] = None
    ) -> Dict[str, Any]:
        raw = symbol.strip()
        sym = raw.lower()
        native_sym, native_dec = self._native_meta(chain)
        if sym == native_sym:
            self._token_allowed(sym)
            return {
                "symbol": native_sym,
                "chain": chain,
                "native": True,
                "address": None,
                "decimals": native_dec,
            }

        chain_tokens = self.tokens.get(chain) or {}
        if _ETH_ADDRESS_RE.match(raw):
            checksum = Web3.to_checksum_address(raw)
            for reg_sym, reg_meta in chain_tokens.items():
                if (
                    isinstance(reg_meta, dict)
                    and reg_meta.get("address")
                    and str(reg_meta["address"]).lower() == checksum.lower()
                ):
                    self._token_allowed(reg_sym)
                    meta = dict(reg_meta)
                    meta["symbol"] = reg_sym
                    meta["chain"] = chain
                    meta["address"] = checksum
                    return meta
            self._token_allowed(checksum.lower())
            resolved_sym = checksum[:10].lower()
            resolved_dec = 18
            if w3 is not None:
                contract = w3.eth.contract(address=checksum, abi=ERC20_ABI)
                try:
                    resolved_dec = int(contract.functions.decimals().call())
                except Exception as exc:
                    raise ValueError(
                        f"Could not read ERC-20 decimals() for {checksum} on {chain!r}: {exc}"
                    ) from exc
                try:
                    onchain_sym = contract.functions.symbol().call()
                    if isinstance(onchain_sym, str) and onchain_sym.strip():
                        resolved_sym = onchain_sym.strip().lower()
                except Exception:
                    pass
            return {
                "symbol": resolved_sym,
                "chain": chain,
                "native": False,
                "address": checksum,
                "decimals": resolved_dec,
            }

        self._token_allowed(sym)
        if sym not in chain_tokens:
            raise ValueError(
                f"Token {sym!r} not in tokens.yaml for chain {chain!r}. "
                "Add it via `skillware evm token add` or pass an ERC-20 0x address."
            )
        meta = dict(chain_tokens[sym])
        meta["symbol"] = sym
        meta["chain"] = chain
        if meta.get("native"):
            meta["address"] = None
        elif meta.get("address"):
            meta["address"] = Web3.to_checksum_address(meta["address"])
        return meta

    def _resolve_recipient_detail(self, recipient: str) -> Dict[str, Any]:
        raw = recipient.strip()
        if _ETH_ADDRESS_RE.match(raw):
            return {
                "status": "resolved",
                "address": Web3.to_checksum_address(raw),
                "recipient_source": "explicit",
            }

        label = raw.lower()
        legacy = self._legacy_addressbook.get(label)
        if legacy:
            return {
                "status": "resolved",
                "address": Web3.to_checksum_address(str(legacy)),
                "recipient_source": f"legacy:{label}",
            }

        from skillware.core.mail_config import (
            load_addressbook_yaml,
            resolve_addressbook_path,
            resolve_recipient_query,
        )

        path = resolve_addressbook_path(skill_data_dir=Path(self._data_dir))
        data = load_addressbook_yaml(path)
        result = resolve_recipient_query(data, raw)
        if result.get("status") == "resolved":
            return result
        return result

    def _resolve_recipient(self, recipient: str) -> str:
        detail = self._resolve_recipient_detail(recipient)
        if detail.get("status") == "resolved":
            return str(detail["address"])
        message = (
            detail.get("message")
            or detail.get("agent_hint")
            or (f"Recipient {recipient!r} could not be resolved.")
        )
        raise ValueError(message)

    def _allow_public_rpc_fallback(self) -> bool:
        if bool(self.user_config.get("allow_public_rpc_fallback")):
            return True
        raw = (
            str(self.credential("EVM_ALLOW_PUBLIC_RPC_FALLBACK") or "").strip().lower()
        )
        return raw in ("1", "true", "yes")

    def _rpc_url_with_source(
        self, chain: str, *, read_only: bool = False
    ) -> Tuple[str, str]:
        try:
            from skillware.core.evm_config import resolve_rpc_url

            return resolve_rpc_url(chain, credential_fn=self.credential), "configured"
        except Exception:
            chain_cfg = self.chains.get(chain) or {}
            inline_url = chain_cfg.get("rpc_url")
            if isinstance(inline_url, str) and inline_url.strip():
                return inline_url.strip(), "configured"
            env_key = str(chain_cfg.get("rpc_env") or f"{chain.upper()}_RPC_URL")
            url = self.credential(env_key)
            if url and str(url).strip():
                return str(url).strip(), "configured"
            if (
                read_only
                and self._allow_public_rpc_fallback()
                and chain in _PUBLIC_READ_RPCS
            ):
                return _PUBLIC_READ_RPCS[chain], "public_fallback"
            raise _MissingRpcError(chain, env_key)

    def _rpc_url(self, chain: str, *, read_only: bool = False) -> str:
        url, _source = self._rpc_url_with_source(chain, read_only=read_only)
        return url

    def _get_web3(self, chain: str, *, read_only: bool = False) -> Web3:
        cache_key = f"{chain}:{'ro' if read_only else 'rw'}"
        if cache_key not in self._web3_cache:
            url, source = self._rpc_url_with_source(chain, read_only=read_only)
            self._web3_cache[cache_key] = Web3(Web3.HTTPProvider(url))
            self._rpc_source_cache[cache_key] = source
        return self._web3_cache[cache_key]

    def _rpc_source(self, chain: str, *, read_only: bool = False) -> str:
        return self._rpc_source_cache.get(
            f"{chain}:{'ro' if read_only else 'rw'}", "configured"
        )

    def _private_key_env(self) -> str:
        return str(
            self.user_config.get("private_key_env") or "AGENT_WALLET_PRIVATE_KEY"
        )

    def _wallet_env_names(self) -> List[str]:
        primary = self._private_key_env()
        names = [primary]
        for alias in ("AGENT_WALLET_PRIVATE_KEY", "AGENT_PRIVATE_KEY"):
            if alias not in names:
                names.append(alias)
        return names

    def _resolve_wallet_key(self) -> Tuple[Optional[str], str]:
        for env_name in self._wallet_env_names():
            key = self.credential(env_name)
            if key and str(key).strip():
                return str(key).strip(), env_name
        return None, self._private_key_env()

    def _wallet_key_configured(self) -> bool:
        key, _env = self._resolve_wallet_key()
        return bool(key)

    def _missing_wallet_key_response(self) -> Dict[str, Any]:
        env_name = self._private_key_env()
        return {
            "status": "missing_config",
            "message": f"Dedicated agent wallet key is not configured ({env_name}).",
            "agent_hint": (
                "Create or fund a disposable agent-only wallet, add its private key to "
                f"{env_name} in a local .env file, then retry. Never use a personal, "
                "treasury, or exchange hot wallet."
            ),
            "setup": {
                "env_var": env_name,
                "where": "Project-root .env (loaded via skillware.core.env.load_env_file)",
                "never": "Do not pass private keys in tool arguments, YAML, or chat.",
                "wallet_policy": (
                    "Use a dedicated agent wallet with limited funds for automated trades only."
                ),
                "docs": "docs/skills/defi/evm_tx_handler.md#environment",
                "api_keys_guide": "docs/usage/api_keys.md",
            },
        }

    def _require_wallet_key(self) -> Optional[Dict[str, Any]]:
        if self._wallet_key_configured():
            return None
        return self._missing_wallet_key_response()

    def _account(self):
        missing = self._require_wallet_key()
        if missing:
            raise ValueError(missing["message"])
        key, _env = self._resolve_wallet_key()
        if not key:
            raise ValueError(missing["message"] if missing else "Wallet key missing.")
        if key.startswith("0x"):
            key = key[2:]
        return Account.from_key(key)

    def _wallet_address(self) -> str:
        return self._account().address

    def _estimate_gas_buffer_wei(
        self, w3: Web3, policy: str, *, gas_units: int = _SWAP_GAS_BUFFER
    ) -> int:
        fee_info = self._fee_params(w3, policy)
        unit_price = int(fee_info.get("maxFeePerGas") or fee_info.get("gasPrice") or 1)
        return unit_price * int(gas_units)

    def _token_balance_wei(
        self, w3: Web3, chain: str, token: Dict[str, Any], address: str
    ) -> int:
        if token.get("native"):
            return w3.eth.get_balance(address)
        contract = w3.eth.contract(address=token["address"], abi=ERC20_ABI)
        return contract.functions.balanceOf(address).call()

    def _preflight_spend_balance(
        self,
        w3: Web3,
        chain: str,
        token: Dict[str, Any],
        amount_wei: int,
        address: str,
        policy: str,
        *,
        needs_gas: bool,
        gas_units: int = _SWAP_GAS_BUFFER,
    ) -> Optional[Dict[str, Any]]:
        balance = self._token_balance_wei(w3, chain, token, address)
        if balance < amount_wei:
            return {
                "status": "insufficient_balance",
                "message": (
                    f"Insufficient {token['symbol']} balance for this operation."
                ),
                "agent_hint": (
                    f"Wallet holds {self._from_wei(balance, token['decimals'])} "
                    f"{token['symbol']} but needs at least "
                    f"{self._from_wei(amount_wei, token['decimals'])}."
                ),
                "balance": {
                    "asset": token["symbol"],
                    "available": self._from_wei(balance, token["decimals"]),
                    "required": self._from_wei(amount_wei, token["decimals"]),
                },
            }

        if needs_gas and not token.get("native"):
            native_sym, native_dec = self._native_meta(chain)
            gas_buffer = self._estimate_gas_buffer_wei(w3, policy, gas_units=gas_units)
            native_bal = w3.eth.get_balance(address)
            if native_bal < gas_buffer:
                return {
                    "status": "insufficient_balance",
                    "message": f"Insufficient native {native_sym.upper()} for gas.",
                    "agent_hint": (
                        f"ERC20 swaps and transfers also require {native_sym.upper()} on {chain} for gas. "
                        f"Top up the agent wallet with a small {native_sym.upper()} balance and retry."
                    ),
                    "balance": {
                        "asset": native_sym,
                        "available": self._from_wei(native_bal, native_dec),
                        f"required_gas_buffer_{native_sym}": self._from_wei(
                            gas_buffer, native_dec
                        ),
                    },
                }
        return None

    # --- Intent merge / resolve ---

    def _merge_intent(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        merged: Dict[str, Any] = {}
        chain = self._chain_key(intent.get("chain"))
        merged["chain"] = chain
        merged["gas_policy"] = (
            intent.get("gas_policy") or self.user_config.get("gas_policy") or "normal"
        ).lower()
        if merged["gas_policy"] not in _GAS_MULTIPLIERS:
            raise ValueError(f"Invalid gas_policy {merged['gas_policy']!r}.")

        side = (intent.get("side") or "").strip().lower()
        if side:
            merged["side"] = side

        for key in (
            "target_asset",
            "spend_asset",
            "amount",
            "amount_kind",
            "recipient",
            "slippage_bps",
            "approval_mode",
        ):
            if intent.get(key) is not None:
                merged[key] = intent[key]

        if merged.get("approval_mode") is not None:
            amode = str(merged["approval_mode"]).strip().lower()
            if amode not in ("exact", "unlimited"):
                raise ValueError(
                    f"Invalid approval_mode {amode!r}; use 'exact' or 'unlimited'."
                )
            merged["approval_mode"] = amode

        if (
            intent.get("slippage_bps") is None
            and self.user_config.get("slippage_bps") is not None
        ):
            merged.setdefault("slippage_bps", self.user_config["slippage_bps"])

        if side in ("buy", "sell"):
            if not merged.get("target_asset"):
                raise ValueError("target_asset is required for buy/sell.")
            merged["target_asset"] = str(merged["target_asset"]).lower()
            if merged.get("spend_asset"):
                merged["spend_asset"] = str(merged["spend_asset"]).lower()
            if not merged.get("amount_kind"):
                merged["amount_kind"] = "target_out" if side == "buy" else "spend_in"
        elif merged.get("target_asset"):
            merged["target_asset"] = str(merged["target_asset"]).lower()
        if merged.get("recipient"):
            merged["recipient"] = str(merged["recipient"]).strip()

        return merged

    def _missing_for_trade(self, resolved: Dict[str, Any]) -> List[str]:
        missing = []
        if not resolved.get("spend_asset"):
            missing.append("spend_asset")
        if resolved.get("amount") is None:
            missing.append("amount")
        return missing

    def _suggested_defaults(
        self, resolved: Dict[str, Any], missing: List[str]
    ) -> Dict[str, Any]:
        suggestions: Dict[str, Any] = {}
        if "spend_asset" in missing:
            side = resolved.get("side")
            if side == "buy":
                suggestions["spend_asset"] = self.user_config.get(
                    "default_spend_asset", "usdc"
                )
            elif side == "sell":
                suggestions["spend_asset"] = self.user_config.get(
                    "default_spend_asset", "usdc"
                )
        return suggestions

    def _action_resolve(
        self, intent: Dict[str, Any], _params: Dict[str, Any]
    ) -> Dict[str, Any]:
        resolved = self._merge_intent(intent)
        side = resolved.get("side")

        if side in ("buy", "sell"):
            missing = self._missing_for_trade(resolved)
            if missing:
                return {
                    "status": "needs_input",
                    "resolved": resolved,
                    "missing_fields": missing,
                    "suggested_defaults": self._suggested_defaults(resolved, missing),
                    "agent_hint": (
                        f"Ask which token to pay with; suggest "
                        f"{self._suggested_defaults(resolved, missing).get('spend_asset', 'usdc').upper()} "
                        f"from config."
                        if "spend_asset" in missing
                        else "Ask for the trade amount."
                    ),
                }
            self._resolve_token_meta(resolved["chain"], resolved["target_asset"])
            self._resolve_token_meta(resolved["chain"], resolved["spend_asset"])
            return {"status": "ready", "resolved": resolved}

        if (
            side == "send"
            or intent.get("recipient")
            or _params.get("action") == "transfer"
        ):
            missing = []
            if not resolved.get("target_asset"):
                missing.append("target_asset")
            if resolved.get("amount") is None:
                missing.append("amount")
            if not resolved.get("recipient") and not intent.get("recipient"):
                missing.append("recipient")
            if missing:
                return {
                    "status": "needs_input",
                    "resolved": resolved,
                    "missing_fields": missing,
                    "suggested_defaults": {},
                    "agent_hint": "Ask for token, amount, and recipient (address or addressbook label).",
                }
            return {"status": "ready", "resolved": resolved}

        return self._error(
            "intent.side must be buy, sell, or use transfer action for sends."
        )

    # --- Quote / preview ---

    def _require_swap_chain_field(self, chain: str, field: str) -> str:
        val = (self.chains.get(chain) or {}).get(field)
        if not val:
            raise _UnsupportedSwapChainError(chain, field)
        return Web3.to_checksum_address(str(val))

    def _swap_path(
        self, chain: str, token_in: Dict[str, Any], token_out: Dict[str, Any]
    ) -> List[str]:
        weth = self._require_swap_chain_field(chain, "weth")

        def addr(meta: Dict[str, Any]) -> str:
            if meta.get("native"):
                return weth
            return meta["address"]

        a_in, a_out = addr(token_in), addr(token_out)
        if a_in == a_out:
            raise ValueError("Cannot swap an asset into itself.")
        if a_in == weth or a_out == weth:
            return [a_in, a_out]
        return [a_in, weth, a_out]

    def _to_wei(self, amount: float, decimals: int) -> int:
        quant = Decimal(str(amount)).quantize(
            Decimal(10) ** -decimals, rounding=ROUND_DOWN
        )
        return int(quant * (10**decimals))

    def _from_wei(self, wei: int, decimals: int) -> str:
        value = Decimal(wei) / Decimal(10**decimals)
        return format(value.normalize(), "f")

    def _router(self, w3: Web3, chain: str) -> Contract:
        router_addr = self._require_swap_chain_field(chain, "router_v2")
        return w3.eth.contract(address=router_addr, abi=ROUTER_V2_ABI)

    def _trade_assets(
        self, resolved: Dict[str, Any], *, w3: Optional[Web3] = None
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        chain = resolved["chain"]
        side = resolved["side"]
        target = self._resolve_token_meta(chain, resolved["target_asset"], w3=w3)
        spend = self._resolve_token_meta(chain, resolved["spend_asset"], w3=w3)
        if side == "buy":
            return spend, target
        return target, spend

    def _build_quote(
        self, resolved: Dict[str, Any], *, read_only: bool = True
    ) -> Dict[str, Any]:
        chain = resolved["chain"]
        # Validate swap router support before touching RPC
        self._require_swap_chain_field(chain, "router_v2")
        self._require_swap_chain_field(chain, "weth")
        w3 = (
            self._get_web3(chain, read_only=read_only)
            if read_only
            else self._get_web3(chain)
        )
        token_in, token_out = self._trade_assets(resolved, w3=w3)
        path = self._swap_path(chain, token_in, token_out)
        router = self._router(w3, chain)
        amount_kind = (resolved.get("amount_kind") or "target_out").lower()
        amount = float(resolved["amount"])
        slippage_bps = int(
            resolved.get("slippage_bps") or self.user_config.get("slippage_bps") or 50
        )

        if amount_kind == "target_out":
            amount_out_wei = self._to_wei(amount, token_out["decimals"])
            amounts = router.functions.getAmountsIn(amount_out_wei, path).call()
            amount_in_wei = amounts[0]
            amount_out_wei = amounts[-1]
        elif amount_kind == "spend_in":
            amount_in_wei = self._to_wei(amount, token_in["decimals"])
            amounts = router.functions.getAmountsOut(amount_in_wei, path).call()
            amount_out_wei = amounts[-1]
        else:
            raise ValueError("amount_kind must be target_out or spend_in.")

        min_out_wei = amount_out_wei * (10_000 - slippage_bps) // 10_000
        deadline = int(time.time()) + 1200
        gas = self._estimate_gas(w3, resolved.get("gas_policy", "normal"))

        return {
            "path": path,
            "token_in": token_in,
            "token_out": token_out,
            "amount_in_wei": str(amount_in_wei),
            "amount_out_wei": str(amount_out_wei),
            "min_out_wei": str(min_out_wei),
            "deadline": deadline,
            "slippage_bps": slippage_bps,
            "gas_estimate": gas,
            "side": resolved["side"],
            "chain": chain,
            "amount_kind": amount_kind,
            "rpc_source": self._rpc_source(chain, read_only=read_only),
        }

    @staticmethod
    def _quote_api_payload(quote: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "path": quote["path"],
            "amount_in_wei": quote["amount_in_wei"],
            "amount_out_wei": quote["amount_out_wei"],
            "min_out_wei": quote["min_out_wei"],
            "deadline": quote["deadline"],
        }

    def _coingecko_headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {"Accept": "application/json"}
        api_key = self.credential("COINGECKO_API_KEY")
        if api_key:
            headers["x-cg-pro-api-key"] = str(api_key)
        return headers

    def _coingecko_usd_unit_price(
        self, chain: str, token: Dict[str, Any]
    ) -> Optional[float]:
        if chain not in _COINGECKO_PLATFORM:
            return None
        try:
            if token.get("native"):
                native_sym = str(token.get("symbol") or "eth").lower()
                cg_id = _COINGECKO_NATIVE_ID.get(native_sym)
                if not cg_id:
                    return None
                response = requests.get(
                    "https://api.coingecko.com/api/v3/simple/price",
                    params={"ids": cg_id, "vs_currencies": "usd"},
                    headers=self._coingecko_headers(),
                    timeout=10,
                )
                response.raise_for_status()
                return float(response.json()[cg_id]["usd"])

            platform = _COINGECKO_PLATFORM[chain]
            address = token["address"].lower()
            response = requests.get(
                f"https://api.coingecko.com/api/v3/simple/token_price/{platform}",
                params={"contract_addresses": address, "vs_currencies": "usd"},
                headers=self._coingecko_headers(),
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()
            for key, value in data.items():
                if key.lower() == address:
                    return float(value["usd"])
            return None
        except (requests.RequestException, KeyError, TypeError, ValueError):
            return None

    def _usd_for_token_amount(
        self, chain: str, token: Dict[str, Any], amount_wei: int
    ) -> Optional[float]:
        unit = self._coingecko_usd_unit_price(chain, token)
        if unit is None:
            return None
        human = Decimal(amount_wei) / Decimal(10 ** int(token["decimals"]))
        return float(human * Decimal(str(unit)))

    def _enforce_max_trade_usd(self, quote: Dict[str, Any]) -> None:
        cap = self.user_config.get("max_trade_usd")
        if cap is None:
            return
        pay_usd = self._usd_for_token_amount(
            quote["chain"], quote["token_in"], int(quote["amount_in_wei"])
        )
        if pay_usd is None:
            raise ValueError(
                "max_trade_usd is configured but USD price for the pay asset is unavailable. "
                "Set COINGECKO_API_KEY or retry later."
            )
        if pay_usd > float(cap):
            raise ValueError(
                f"Trade pay amount ${pay_usd:.2f} exceeds max_trade_usd ${float(cap):.2f}."
            )

    def _preview_usd(self, quote: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        pay = self._usd_for_token_amount(
            quote["chain"], quote["token_in"], int(quote["amount_in_wei"])
        )
        receive = self._usd_for_token_amount(
            quote["chain"], quote["token_out"], int(quote["amount_out_wei"])
        )
        if pay is None and receive is None:
            return None
        return {"pay": pay, "receive": receive}

    def _preview_from_quote(self, quote: Dict[str, Any]) -> Dict[str, Any]:
        tin, tout = quote["token_in"], quote["token_out"]
        pay_amt = self._from_wei(int(quote["amount_in_wei"]), tin["decimals"])
        recv_amt = self._from_wei(int(quote["amount_out_wei"]), tout["decimals"])
        rate = ""
        if Decimal(pay_amt) > 0:
            rate = (
                f"1 {tin['symbol']} = "
                f"{format(Decimal(recv_amt) / Decimal(pay_amt), 'f')} {tout['symbol']}"
            )

        preview: Dict[str, Any] = {
            "side": quote["side"],
            "chain": quote["chain"],
            "you_pay": {"asset": tin["symbol"], "amount": pay_amt},
            "you_receive": {"asset": tout["symbol"], "amount": recv_amt},
            "rate": rate,
            "gas_estimate": quote["gas_estimate"],
            "router": "uniswap_v2",
            "warnings": [
                "Rates are indicative; slippage may apply.",
                _PREVIEW_DRIFT_WARNING,
                _QUOTE_BEFORE_EXECUTE_WARNING,
            ],
        }
        usd = self._preview_usd(quote)
        if usd is not None:
            preview["usd"] = usd
        return preview

    def _action_quote(
        self, intent: Dict[str, Any], _params: Dict[str, Any]
    ) -> Dict[str, Any]:
        resolved = self._merge_intent(intent)
        if resolved.get("side") not in ("buy", "sell"):
            return self._error("quote requires intent.side buy or sell.")
        missing = self._missing_for_trade(resolved)
        if missing:
            return self._error(f"Cannot quote; missing fields: {', '.join(missing)}.")

        quote = self._build_quote(resolved, read_only=True)
        self._enforce_max_trade_usd(quote)
        preview = self._preview_from_quote(quote)
        confirm = bool(self.user_config.get("confirm_before_send", True))
        resp: Dict[str, Any] = {
            "status": "ready",
            "preview": preview,
            "quote": self._quote_api_payload(quote),
            "requires_confirmation": confirm,
        }
        if quote.get("rpc_source") == "public_fallback":
            resp["rpc_source"] = "public_fallback"
            preview["warnings"].append(
                "Using read-only public RPC fallback. Configure a dedicated RPC via "
                "`skillware evm rpc set` before executing transactions."
            )
        return resp

    def _action_preview(
        self, intent: Dict[str, Any], params: Dict[str, Any]
    ) -> Dict[str, Any]:
        result = self._action_quote(intent, params)
        if result.get("status") != "ready":
            return result
        return {
            "status": "ready",
            "preview": result["preview"],
            "requires_confirmation": result.get("requires_confirmation", True),
        }

    @staticmethod
    def _get_pending_nonce(w3: Web3, from_address: str) -> int:
        try:
            return int(w3.eth.get_transaction_count(from_address, "pending"))
        except TypeError:
            return int(w3.eth.get_transaction_count(from_address))

    def _base_tx_params(
        self, w3: Web3, chain: str, policy: str, from_address: str
    ) -> Dict[str, Any]:
        fees = self._fee_params(w3, policy)
        return {
            "from": from_address,
            "chainId": int(self.chains[chain]["chain_id"]),
            "nonce": self._get_pending_nonce(w3, from_address),
            **fees,
        }

    def _simulate_tx(self, w3: Web3, tx: Dict[str, Any]) -> Optional[int]:
        """Run pre-broadcast estimate_gas to fail closed on contract reverts."""
        est_fn = getattr(getattr(w3, "eth", None), "estimate_gas", None)
        if not callable(est_fn):
            return None
        try:
            sim_tx = {
                k: v
                for k, v in tx.items()
                if k in ("from", "to", "value", "data") and v is not None
            }
            if not sim_tx.get("to"):
                return None
            estimated = est_fn(sim_tx)
            if isinstance(estimated, int) and estimated > 0:
                return estimated
            return None
        except Exception as exc:
            msg = str(exc).lower()
            if any(
                tok in msg
                for tok in (
                    "revert",
                    "execution reverted",
                    "insufficient funds",
                    "out of gas",
                    "invalid opcode",
                )
            ):
                raise _SimulationRevertedError(str(exc)) from exc
            return None

    def _approve_router_if_needed(
        self,
        w3: Web3,
        chain: str,
        token_address: str,
        router_address: str,
        amount_wei: int,
        policy: str,
        owner: str,
        *,
        approval_mode: str = "exact",
    ) -> Optional[str]:
        erc20 = w3.eth.contract(address=token_address, abi=ERC20_ABI)
        allowance = erc20.functions.allowance(owner, router_address).call()
        if allowance >= amount_wei:
            return None
        target_allowance = MAX_UINT256 if approval_mode == "unlimited" else amount_wei
        if allowance > 0 and token_address.lower() in _ZERO_RESET_TOKENS:
            reset_base = self._base_tx_params(w3, chain, policy, owner)
            reset_tx = erc20.functions.approve(router_address, 0).build_transaction(
                reset_base
            )
            reset_hash = self._sign_and_send(w3, reset_tx)
            reset_receipt = self._wait_receipt(w3, reset_hash)
            if not reset_receipt.get("success"):
                raise ValueError(
                    "ERC-20 allowance zero-reset transaction failed before approve."
                )
        base = self._base_tx_params(w3, chain, policy, owner)
        tx = erc20.functions.approve(
            router_address, target_allowance
        ).build_transaction(base)
        self._simulate_tx(w3, tx)
        return self._sign_and_send(w3, tx)

    def _build_swap_transaction(
        self,
        w3: Web3,
        chain: str,
        quote: Dict[str, Any],
        to_address: str,
        policy: str,
        from_address: str,
    ) -> Dict[str, Any]:
        router = self._router(w3, chain)
        token_in = quote["token_in"]
        token_out = quote["token_out"]
        amount_in = int(quote["amount_in_wei"])
        amount_out = int(quote["amount_out_wei"])
        min_out = int(quote["min_out_wei"])
        path = quote["path"]
        deadline = quote["deadline"]
        amount_kind = quote.get("amount_kind", "target_out")
        base = self._base_tx_params(w3, chain, policy, from_address)

        if token_in.get("native"):
            if amount_kind == "target_out":
                return router.functions.swapETHForExactTokens(
                    amount_out, path, to_address, deadline
                ).build_transaction({**base, "value": amount_in})
            return router.functions.swapExactETHForTokens(
                min_out, path, to_address, deadline
            ).build_transaction({**base, "value": amount_in})

        if token_out.get("native"):
            return router.functions.swapExactTokensForETH(
                amount_in, min_out, path, to_address, deadline
            ).build_transaction(base)

        if amount_kind == "target_out":
            return router.functions.swapTokensForExactTokens(
                amount_out, amount_in, path, to_address, deadline
            ).build_transaction(base)

        return router.functions.swapExactTokensForTokens(
            amount_in, min_out, path, to_address, deadline
        ).build_transaction(base)

    def _action_execute(
        self, intent: Dict[str, Any], params: Dict[str, Any]
    ) -> Dict[str, Any]:
        need_confirm = self._require_confirmed(params)
        if need_confirm:
            need_confirm["agent_hint"] = (
                "Show the latest quote/preview to the user, obtain explicit approval, "
                "then call execute with confirmed: true. ERC20 swaps may require an "
                "on-chain approve transaction before the swap when allowance is low."
            )
            return need_confirm

        missing_key = self._require_wallet_key()
        if missing_key:
            return missing_key

        resolved = self._merge_intent(intent)
        if resolved.get("side") not in ("buy", "sell"):
            return self._error("execute requires intent.side buy or sell.")
        missing = self._missing_for_trade(resolved)
        if missing:
            return self._error(f"Cannot execute; missing fields: {', '.join(missing)}.")

        quote = self._build_quote(resolved, read_only=False)
        self._enforce_max_trade_usd(quote)

        chain = quote["chain"]
        w3 = self._get_web3(chain)
        account = self._account()
        router_address = self._require_swap_chain_field(chain, "router_v2")
        policy = resolved.get("gas_policy", "normal")
        approval_mode = str(
            resolved.get("approval_mode")
            or self.user_config.get("approval_mode")
            or "exact"
        ).lower()
        amount_in = int(quote["amount_in_wei"])
        token_in = quote["token_in"]

        balance_issue = self._preflight_spend_balance(
            w3,
            chain,
            token_in,
            amount_in,
            account.address,
            policy,
            needs_gas=True,
            gas_units=_SWAP_GAS_BUFFER,
        )
        if balance_issue:
            return balance_issue
        if token_in.get("native"):
            native_sym, native_dec = self._native_meta(chain)
            gas_buffer = self._estimate_gas_buffer_wei(
                w3, policy, gas_units=_SWAP_GAS_BUFFER
            )
            native_bal = self._token_balance_wei(w3, chain, token_in, account.address)
            if native_bal < amount_in + gas_buffer:
                return {
                    "status": "insufficient_balance",
                    "message": (
                        f"Insufficient native {native_sym.upper()} for swap amount and gas."
                    ),
                    "agent_hint": (
                        f"The agent wallet needs enough {native_sym.upper()} to cover the swap input "
                        f"and estimated gas. Re-quote after topping up {native_sym.upper()}."
                    ),
                    "balance": {
                        "asset": native_sym,
                        "available": self._from_wei(native_bal, native_dec),
                        "required": self._from_wei(amount_in + gas_buffer, native_dec),
                    },
                }

        approve_tx_hash: Optional[str] = None
        if not token_in.get("native"):
            approve_tx_hash = self._approve_router_if_needed(
                w3,
                chain,
                token_in["address"],
                router_address,
                amount_in,
                policy,
                account.address,
                approval_mode=approval_mode,
            )
            if approve_tx_hash:
                approve_receipt = self._wait_receipt(w3, approve_tx_hash)
                if not approve_receipt.get("success"):
                    return self._error("Router approve transaction failed.")

        swap_tx = self._build_swap_transaction(
            w3, chain, quote, account.address, policy, account.address
        )
        self._simulate_tx(w3, swap_tx)
        tx_hash = self._sign_and_send(w3, swap_tx)
        receipt = self._wait_receipt(w3, tx_hash)

        result: Dict[str, Any] = {
            "status": "confirmed",
            "tx_hash": tx_hash,
            "explorer_url": self._explorer_url(chain, tx_hash),
            "receipt": receipt,
            "quote": self._quote_api_payload(quote),
        }
        if approve_tx_hash:
            result["approve_tx_hash"] = approve_tx_hash
            result["approve_explorer_url"] = self._explorer_url(chain, approve_tx_hash)
            result["agent_hint"] = (
                "Two-step ERC20 swap: approve transaction confirmed; swap broadcast "
                "follows in this response. When confirm_before_send is enabled, each "
                "step should be shown to the user before signing."
            )
        else:
            result["agent_hint"] = (
                "Swap broadcast uses a fresh on-chain quote at execute time; amounts "
                "may differ slightly from the last preview."
            )
        return result

    # --- Transfer ---

    def _require_confirmed(self, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if self.user_config.get("confirm_before_send", True) and not params.get(
            "confirmed"
        ):
            return {
                "status": "needs_confirmation",
                "message": "Set confirmed: true after the user approves this transaction.",
            }
        return None

    def _fee_params(self, w3: Web3, policy: str) -> Dict[str, int]:
        """Compute EIP-1559 fee dict (maxFeePerGas >= maxPriorityFeePerGas) or legacy gasPrice."""
        policy = policy if policy in _GAS_MULTIPLIERS else "normal"
        base_mult, tip_mult = _GAS_MULTIPLIERS[policy]

        base_fee: Optional[int] = None
        explicit_legacy = False
        try:
            latest = w3.eth.get_block("latest")
            if isinstance(latest, Mapping):
                raw_bf = latest.get("baseFeePerGas")
                if (
                    isinstance(raw_bf, int)
                    and not isinstance(raw_bf, bool)
                    and raw_bf > 0
                ):
                    base_fee = raw_bf
                else:
                    explicit_legacy = True
        except Exception:
            base_fee = None

        if explicit_legacy:
            gas_price = int(w3.eth.gas_price)
            return {"gasPrice": max(1, int(gas_price * base_mult))}

        if base_fee is not None:
            priority_raw: Optional[int] = None
            try:
                mpf = w3.eth.max_priority_fee
                if isinstance(mpf, int) and not isinstance(mpf, bool) and mpf >= 0:
                    priority_raw = mpf
            except Exception:
                priority_raw = None
            if priority_raw is None:
                one_gwei = int(w3.to_wei(1, "gwei"))
                priority_raw = min(max(base_fee // 10, 1), one_gwei)
            priority = max(1, int(priority_raw * tip_mult))
            max_fee = max(int(base_fee * base_mult) + priority, priority)
            return {
                "maxFeePerGas": max_fee,
                "maxPriorityFeePerGas": priority,
            }

        # Fallback when RPC/mock does not expose latest block dict
        gas_price = int(w3.eth.gas_price)
        one_gwei = int(w3.to_wei(1, "gwei"))
        raw_tip = min(max(gas_price // 10, 1), one_gwei)
        priority = max(1, int(raw_tip * tip_mult))
        max_fee = max(int(gas_price * base_mult) + priority, priority)
        return {
            "maxFeePerGas": max_fee,
            "maxPriorityFeePerGas": priority,
        }

    def _estimate_gas(self, w3: Web3, policy: str) -> Dict[str, Any]:
        policy = policy if policy in _GAS_MULTIPLIERS else "normal"
        fees = self._fee_params(w3, policy)
        if "gasPrice" in fees:
            return {
                "policy": policy,
                "type": "legacy",
                "gas_price_gwei": str(Decimal(fees["gasPrice"]) / Decimal(10**9)),
            }
        return {
            "policy": policy,
            "type": "eip1559",
            "max_fee_gwei": str(Decimal(fees["maxFeePerGas"]) / Decimal(10**9)),
            "max_priority_fee_gwei": str(
                Decimal(fees["maxPriorityFeePerGas"]) / Decimal(10**9)
            ),
        }

    def _eip1559_fees(self, w3: Web3, policy: str) -> Tuple[int, int]:
        fees = self._fee_params(w3, policy)
        if "gasPrice" in fees:
            gp = fees["gasPrice"]
            return gp, gp
        return fees["maxFeePerGas"], fees["maxPriorityFeePerGas"]

    def _sign_and_send(self, w3: Web3, tx: Dict[str, Any]) -> str:
        signed = self._account().sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        return tx_hash.hex()

    def _wait_receipt(
        self, w3: Web3, tx_hash: str, timeout: int = 120
    ) -> Dict[str, Any]:
        try:
            receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=timeout)
            return {
                "block_number": receipt["blockNumber"],
                "gas_used": receipt["gasUsed"],
                "success": receipt["status"] == 1,
            }
        except Exception:
            return {"success": None, "note": "Receipt not confirmed within timeout."}

    def _explorer_url(self, chain: str, tx_hash: str) -> str:
        template = self.chains[chain].get("explorer_tx_url", "")
        return template.format(tx_hash=tx_hash)

    def _action_transfer(
        self, intent: Dict[str, Any], params: Dict[str, Any]
    ) -> Dict[str, Any]:
        need_confirm = self._require_confirmed(params)
        if need_confirm:
            need_confirm["agent_hint"] = (
                "Confirm recipient, asset, amount, and chain with the user before "
                "calling transfer with confirmed: true."
            )
            # Build a rich transfer preview when intent fields are present
            try:
                resolved = self._merge_intent({**intent, "side": "send"})
                chain = resolved["chain"]
                if (
                    resolved.get("target_asset")
                    and resolved.get("amount") is not None
                    and resolved.get("recipient")
                ):
                    recipient_detail = self._resolve_recipient_detail(
                        str(resolved["recipient"])
                    )
                    if recipient_detail.get("status") != "resolved":
                        resp = dict(recipient_detail)
                        resp["action"] = "transfer"
                        if resp.get("status") == "error":
                            resp["message"] = resp.get("message") or resp.get(
                                "agent_hint"
                            )
                        return resp
                    preview: Dict[str, Any] = {
                        "chain": chain,
                        "asset": str(resolved["target_asset"]),
                        "amount": str(resolved["amount"]),
                        "recipient_resolved": str(recipient_detail["address"]),
                        "recipient_source": recipient_detail.get("recipient_source"),
                        "recipient_name": recipient_detail.get("recipient_name"),
                    }
                    try:
                        w3 = self._get_web3(chain, read_only=True)
                        token = self._resolve_token_meta(
                            chain, str(resolved["target_asset"]), w3=w3
                        )
                        preview["asset"] = token["symbol"]
                        policy = resolved.get("gas_policy", "normal")
                        preview["gas_estimate"] = self._estimate_gas(w3, policy)
                        if self._wallet_key_configured():
                            acct = self._account()
                            amt_wei = self._to_wei(
                                float(resolved["amount"]), token["decimals"]
                            )
                            gas_u = (
                                _NATIVE_TRANSFER_GAS
                                if token.get("native")
                                else _ERC20_TRANSFER_GAS
                            )
                            bal_err = self._preflight_spend_balance(
                                w3,
                                chain,
                                token,
                                amt_wei,
                                acct.address,
                                policy,
                                needs_gas=not token.get("native"),
                                gas_units=gas_u,
                            )
                            preview["balance_sufficient"] = bal_err is None
                    except Exception:
                        pass
                    need_confirm["preview"] = preview
            except Exception:
                pass
            return need_confirm

        missing_key = self._require_wallet_key()
        if missing_key:
            return missing_key

        resolved = self._merge_intent({**intent, "side": "send"})
        chain = resolved["chain"]
        if not resolved.get("target_asset"):
            return self._error("target_asset is required for transfer.")
        if resolved.get("amount") is None:
            return self._error("amount is required for transfer.")
        if not resolved.get("recipient"):
            return self._error("recipient is required for transfer.")

        recipient_detail = self._resolve_recipient_detail(str(resolved["recipient"]))
        if recipient_detail.get("status") != "resolved":
            response = dict(recipient_detail)
            response["action"] = "transfer"
            if response.get("status") == "error":
                response["message"] = response.get("message") or response.get(
                    "agent_hint"
                )
            return response

        recipient = str(recipient_detail["address"])
        w3 = self._get_web3(chain)
        token = self._resolve_token_meta(chain, str(resolved["target_asset"]), w3=w3)
        amount_wei = self._to_wei(float(resolved["amount"]), token["decimals"])
        policy = resolved.get("gas_policy", "normal")

        account = self._account()
        gas_units = _NATIVE_TRANSFER_GAS if token.get("native") else _ERC20_TRANSFER_GAS
        balance_issue = self._preflight_spend_balance(
            w3,
            chain,
            token,
            amount_wei,
            account.address,
            policy,
            needs_gas=not token.get("native"),
            gas_units=gas_units,
        )
        if balance_issue:
            return balance_issue
        if token.get("native"):
            native_sym, native_dec = self._native_meta(chain)
            gas_buffer = self._estimate_gas_buffer_wei(
                w3, policy, gas_units=_NATIVE_TRANSFER_GAS
            )
            native_bal = w3.eth.get_balance(account.address)
            if native_bal < amount_wei + gas_buffer:
                return {
                    "status": "insufficient_balance",
                    "message": (
                        f"Insufficient native {native_sym.upper()} for transfer amount and gas."
                    ),
                    "agent_hint": (
                        f"Top up the agent wallet with {native_sym.upper()} on {chain} and retry."
                    ),
                    "balance": {
                        "asset": native_sym,
                        "available": self._from_wei(native_bal, native_dec),
                        "required": self._from_wei(amount_wei + gas_buffer, native_dec),
                    },
                }

        base_tx = self._base_tx_params(w3, chain, policy, account.address)

        if token.get("native"):
            tx = {
                **base_tx,
                "to": recipient,
                "value": amount_wei,
                "gas": _NATIVE_TRANSFER_GAS,
            }
        else:
            contract = w3.eth.contract(address=token["address"], abi=ERC20_ABI)
            tx = contract.functions.transfer(recipient, amount_wei).build_transaction(
                base_tx
            )
            self._simulate_tx(w3, tx)

        tx_hash = self._sign_and_send(w3, tx)
        receipt = self._wait_receipt(w3, tx_hash)
        return {
            "status": "confirmed",
            "tx_hash": tx_hash,
            "explorer_url": self._explorer_url(chain, tx_hash),
            "recipient_resolved": recipient,
            "recipient_source": recipient_detail.get("recipient_source"),
            "recipient_name": recipient_detail.get("recipient_name"),
            "receipt": receipt,
        }

    # --- Read-only & diagnostics ---

    def _action_setup_check(
        self, intent: Dict[str, Any], params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Self-diagnose wallet key, RPC config, optional live ping, and address book."""
        wallet_ok = self._wallet_key_configured()
        wallet_addr = self._wallet_address() if wallet_ok else None
        ping = bool(intent.get("ping") or params.get("ping") or False)

        requested_chain = intent.get("chain")
        if requested_chain:
            check_chains = [self._chain_key(str(requested_chain))]
        else:
            default_ch = str(
                self.user_config.get("default_chain") or "ethereum"
            ).lower()
            check_chains = [default_ch]
            for c in ("ethereum", "base"):
                if c in self.chains and c not in check_chains:
                    check_chains.append(c)

        missing_items: List[str] = []
        cli_commands: List[str] = []
        if not wallet_ok:
            env_name = self._private_key_env()
            missing_items.append(f"wallet_key:{env_name}")
            cli_commands.append(f"# Add {env_name}=0x... to your local .env file")

        chains_status: Dict[str, Any] = {}
        for ch in check_chains:
            cfg = self.chains.get(ch) or {}
            env_key = str(cfg.get("rpc_env") or f"{ch.upper()}_RPC_URL")
            native_sym, native_dec = self._native_meta(ch)
            entry: Dict[str, Any] = {
                "chain_id": cfg.get("chain_id"),
                "native_symbol": native_sym,
                "swap_supported": bool(cfg.get("router_v2") and cfg.get("weth")),
                "rpc_env": env_key,
            }
            try:
                _url, source = self._rpc_url_with_source(ch, read_only=True)
                entry["rpc_status"] = source
                if ping:
                    w3 = self._get_web3(ch, read_only=True)
                    entry["live_chain_id"] = int(w3.eth.chain_id)
                    entry["rpc_reachable"] = True
                    if wallet_addr:
                        bal = w3.eth.get_balance(wallet_addr)
                        entry["native_balance"] = self._from_wei(bal, native_dec)
            except _MissingRpcError:
                entry["rpc_status"] = "missing"
                missing_items.append(f"rpc:{ch}:{env_key}")
                cli_commands.append(f"skillware evm rpc set {ch} <https-rpc-url>")
            except Exception as exc:
                entry["rpc_reachable"] = False
                entry["rpc_error"] = self._safe_error_message(exc)
            chains_status[ch] = entry

        ab_exists = False
        ab_path_str = ""
        try:
            from skillware.core.mail_config import resolve_addressbook_path

            ab_path = resolve_addressbook_path(skill_data_dir=Path(self._data_dir))
            ab_path_str = str(ab_path)
            ab_exists = ab_path.is_file()
        except Exception:
            pass

        if any(item.startswith("rpc:") for item in missing_items):
            cli_commands.insert(0, "skillware evm init")

        status = "ready" if not missing_items else "needs_setup"
        return {
            "status": status,
            "wallet_configured": wallet_ok,
            "wallet_address": wallet_addr,
            "default_chain": self.user_config.get("default_chain", "ethereum"),
            "approval_mode": self.user_config.get("approval_mode", "exact"),
            "allow_public_rpc_fallback": self._allow_public_rpc_fallback(),
            "preferences_path": str(self._user_config_path()),
            "addressbook": {"path": ab_path_str, "exists": ab_exists},
            "chains": chains_status,
            "missing_items": missing_items,
            "setup": {
                "cli_commands": cli_commands,
                "docs": "docs/skills/defi/evm_tx_handler.md",
                "evm_config_docs": "docs/usage/evm_operator_config.md",
            },
        }

    def _action_balances(
        self, intent: Dict[str, Any], _params: Dict[str, Any]
    ) -> Dict[str, Any]:
        missing_key = self._require_wallet_key()
        if missing_key:
            return missing_key

        chain = self._chain_key(intent.get("chain"))
        w3 = self._get_web3(chain, read_only=True)
        address = self._wallet_address()
        chain_tokens = self.tokens.get(chain) or {}
        balances: Dict[str, str] = {}

        native_sym, native_dec = self._native_meta(chain)
        native_bal = w3.eth.get_balance(address)
        balances[native_sym] = self._from_wei(native_bal, native_dec)

        for symbol, meta in chain_tokens.items():
            if not isinstance(meta, dict) or meta.get("native"):
                continue
            if not meta.get("address"):
                continue
            contract = w3.eth.contract(
                address=Web3.to_checksum_address(meta["address"]), abi=ERC20_ABI
            )
            raw = contract.functions.balanceOf(address).call()
            balances[symbol] = self._from_wei(raw, int(meta["decimals"]))

        resp: Dict[str, Any] = {
            "status": "ready",
            "chain": chain,
            "native_symbol": native_sym,
            "address": address,
            "balances": balances,
        }
        if self._rpc_source(chain, read_only=True) == "public_fallback":
            resp["rpc_source"] = "public_fallback"
        return resp

    def _action_wallet_info(
        self, _intent: Dict[str, Any], _params: Dict[str, Any]
    ) -> Dict[str, Any]:
        missing_key = self._require_wallet_key()
        if missing_key:
            return missing_key

        address = self._wallet_address()

        prefs = {
            k: self.user_config[k]
            for k in (
                "default_chain",
                "default_spend_asset",
                "gas_policy",
                "confirm_before_send",
                "slippage_bps",
                "max_trade_usd",
                "approval_mode",
                "allow_public_rpc_fallback",
            )
            if k in self.user_config
        }
        swap_chains = [
            name
            for name, cfg in self.chains.items()
            if isinstance(cfg, dict) and cfg.get("router_v2") and cfg.get("weth")
        ]
        return {
            "status": "ready",
            "address": address,
            "supported_chains": list(self.chains.keys()),
            "swap_supported_chains": swap_chains,
            "preferences": prefs,
            "preferences_path": str(self._user_config_path()),
            "capabilities": {
                "setup_check": True,
                "resolve": True,
                "quote": True,
                "preview": True,
                "transfer": True,
                "balances": True,
                "execute": True,
            },
        }

    def _action_update_preferences(
        self, intent: Dict[str, Any], params: Dict[str, Any]
    ) -> Dict[str, Any]:
        updates = params.get("preferences") or intent.get("preferences") or {}
        if not isinstance(updates, dict) or not updates:
            return self._error("preferences object with fields to update is required.")

        invalid = [k for k in updates if k not in _PREFERENCE_KEYS]
        if invalid:
            return self._error(
                f"Cannot update unknown preference keys: {', '.join(invalid)}."
            )

        if "gas_policy" in updates and updates["gas_policy"] not in _GAS_MULTIPLIERS:
            return self._error("Invalid gas_policy in preferences.")

        if "approval_mode" in updates:
            amode = str(updates["approval_mode"]).strip().lower()
            if amode not in ("exact", "unlimited"):
                return self._error(
                    "Invalid approval_mode in preferences; use 'exact' or 'unlimited'."
                )
            updates = dict(updates)
            updates["approval_mode"] = amode

        saved_path = self._save_user_config(updates)
        return {
            "status": "updated",
            "preferences": copy.deepcopy(self.user_config),
            "preferences_path": str(saved_path),
        }

    # --- Helpers ---

    @staticmethod
    def _error(message: str) -> Dict[str, Any]:
        return {"status": "error", "message": message}

    def _safe_error_message(self, exc: Exception) -> str:
        text = str(exc)
        secret_keys: List[str] = list(self._wallet_env_names()) + ["COINGECKO_API_KEY"]
        for cfg in self.chains.values():
            if isinstance(cfg, dict) and cfg.get("rpc_env"):
                secret_keys.append(str(cfg["rpc_env"]))
        for key in secret_keys:
            val = self.credential(key)
            if not val or len(str(val)) < 8:
                continue
            sval = str(val)
            text = text.replace(sval, "[REDACTED]")
            if sval.startswith("0x"):
                text = text.replace(sval[2:], "[REDACTED]")
        cfg_key = (self.config or {}).get(self._private_key_env())
        if cfg_key and len(str(cfg_key)) >= 8:
            text = text.replace(str(cfg_key), "[REDACTED]")
        if len(text) > 500:
            text = text[:500] + "..."
        return text
