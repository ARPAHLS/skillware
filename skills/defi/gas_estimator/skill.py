# SPDX-License-Identifier: MIT
"""Read-only fee budgeting for EVM transfers and Uniswap V2 swaps."""

from decimal import Decimal, localcontext
from pathlib import Path

from skillware.core.base_skill import BaseSkill
from skillware.core.evm_config import (
    get_web3,
    load_merged_evm_config,
    normalize_evm_address,
    resolve_chain,
)
from skillware.core.mail_config import (
    load_addressbook_yaml,
    resolve_addressbook_path,
    resolve_recipient_query,
)

GAS_LIMITS = {
    "native_transfer": 21_000,
    "erc20_transfer": 65_000,
    "uni_v2_swap": 250_000,
}
# Each tier selects a reward percentile and a base-fee (or legacy price) multiplier.
TIERS = {"low": (10, 100), "medium": (50, 150), "high": (90, 200)}


def _address(value, tokens):
    if value.startswith("0x"):
        address = value
    elif value.lower() in tokens:
        address = tokens[value.lower()]["address"]
    else:
        book = load_addressbook_yaml(resolve_addressbook_path())
        match = resolve_recipient_query(book, value)
        if match["status"] != "resolved":
            return match
        address = match["address"]
    return {"status": "resolved", "address": normalize_evm_address(address)}


def _transfer(params, tokens):
    """Build calldata only for the two supported transfer methods."""
    operation = params["operation"]
    if not any(key in params for key in ("recipient", "token", "sender", "amount")):
        return None, None
    if operation == "uni_v2_swap":
        raise ValueError(
            "Swap previews use the gas template and take no transfer fields."
        )
    if "recipient" not in params:
        raise ValueError("A recipient is required to simulate a transfer.")
    if operation == "native_transfer" and "token" in params:
        raise ValueError("Only ERC-20 transfers accept a token.")
    if (
        operation == "erc20_transfer"
        and not {"sender", "token", "amount"} <= params.keys()
    ):
        raise ValueError(
            "ERC-20 simulation requires sender, token, recipient and amount."
        )
    addresses = {}
    for field in ("recipient", "sender", "token"):
        if field in params:
            resolved = _address(params[field], tokens if field == "token" else {})
            if resolved["status"] != "resolved":
                return None, resolved
            addresses[field] = resolved["address"]
    amount = int(params.get("amount", 0))
    tx = {"to": addresses["recipient"], "value": amount}
    if "sender" in addresses:
        tx["from"] = addresses["sender"]
    if operation == "erc20_transfer":
        recipient_word = addresses["recipient"][2:].lower().zfill(64)
        tx.update(
            to=addresses["token"],
            value=0,
            data=f"0xa9059cbb{recipient_word}{amount:064x}",
        )
    return tx, None


class GasEstimatorSkill(BaseSkill):
    @property
    def manifest(self):
        return self.load_manifest_from_dir(Path(__file__).parent)

    def execute(self, params=None, **kwargs):
        payload = dict(params or {}, **kwargs)
        try:
            self.validate_params(payload)
            chain = payload["chain"].strip().lower()
            config = load_merged_evm_config()
            chain_cfg = resolve_chain(chain, config=config)
            symbol = chain_cfg.get("native_symbol", "eth").lower()
            if "eth_usd" in payload and symbol != "eth":
                raise ValueError(
                    "eth_usd is only valid for chains with ETH-denominated fees."
                )
            tx, issue = _transfer(payload, config.tokens.get(chain, {}))
            if issue:
                return issue
            eth = get_web3(chain, self.credential, config=config).eth
        except (ValueError, KeyError, OSError, ImportError) as exc:
            return {"status": "error", "error": str(exc)}

        operation = payload["operation"]
        tier = payload.get("gas_tier", "medium")
        percentile, multiplier = TIERS[tier]
        try:
            gas = eth.estimate_gas(tx) if tx is not None else GAS_LIMITS[operation]
            if not 0 < gas <= 1_000_000:
                return {
                    "status": "error",
                    "error": "Gas estimate outside the supported 1–1,000,000 range.",
                }
            block = eth.get_block("latest")
            if block.get("baseFeePerGas") is None:
                model = "legacy"
                price = (eth.gas_price * multiplier + 99) // 100
                priority = None
            else:
                model = "eip1559"
                history = eth.fee_history(1, block["number"], [percentile])
                base = history["baseFeePerGas"][-1]
                priority = history["reward"][0][0]
                price = (base * multiplier + 99) // 100 + priority
        except Exception:
            # Provider errors can include credentials embedded in the RPC URL.
            return {"status": "error", "error": "Read-only gas or fee query failed."}

        cost = gas * price
        with localcontext() as context:
            context.prec = 120
            native = Decimal(cost).scaleb(-int(chain_cfg.get("native_decimals", 18)))
            result = {
                "status": "ok",
                "chain": chain,
                "operation": operation,
                "tier": tier,
                "fee_model": model,
                "gas_limit": gas,
                "gas_source": "rpc" if tx is not None else "template",
                "max_fee_per_gas_wei": str(price),
                "max_fee_per_gas_gwei": format(Decimal(price).scaleb(-9), "f"),
                "estimated_cost_wei": str(cost),
                "estimated_cost_native": format(native, "f"),
                "native_symbol": symbol,
            }
            if priority is not None:
                result["max_priority_fee_gwei"] = format(
                    Decimal(priority).scaleb(-9), "f"
                )
            if "eth_usd" in payload:
                result["estimated_cost_usd"] = format(
                    native * Decimal(str(payload["eth_usd"])), "f"
                )
        return result
