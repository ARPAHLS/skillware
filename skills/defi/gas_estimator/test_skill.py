# SPDX-License-Identifier: MIT
"""Exercise the loader and Web3's normal JSON-RPC decoding without a network."""

from decimal import Decimal

import pytest
from web3 import HTTPProvider

from skillware.core.evm_config import MergedEvmConfig
from skillware.core.loader import SkillLoader

from . import skill as module

WALLET = "0x" + "12" * 20
TOKEN = "0x" + "34" * 20


@pytest.fixture
def rpc(monkeypatch):
    chains = {"ethereum": 1, "base": 8453, "arbitrum": 42161}
    config = MergedEvmConfig(
        version=1,
        chains={
            c: {"rpc_url": f"https://{c}.invalid", "chain_id": n}
            for c, n in chains.items()
        },
        tokens={"ethereum": {"usdc": {"address": TOKEN}}},
        sources=(),
        resolved_config_path=None,
    )
    monkeypatch.setattr(module, "load_merged_evm_config", lambda: config)
    calls = []
    replies = {
        "eth_getBlockByNumber": {"number": "0x20", "baseFeePerGas": "0x64"},
        "eth_feeHistory": {"baseFeePerGas": ["0x64", "0xc8"], "reward": [["0xa"]]},
        "eth_gasPrice": "0x65",
        "eth_estimateGas": "0x7530",
        "eth_chainId": "0x1",
    }

    def request(provider, method, params):
        calls.append((provider.endpoint_uri, method, params))
        return {"jsonrpc": "2.0", "id": 1, "result": replies[method]}

    monkeypatch.setattr(HTTPProvider, "make_request", request)
    return replies, calls


@pytest.mark.parametrize(
    "chain,operation,gas",
    [
        ("ethereum", "native_transfer", 21_000),
        ("base", "erc20_transfer", 65_000),
        ("arbitrum", "uni_v2_swap", 250_000),
    ],
)
@pytest.mark.parametrize(
    "tier,percentile,price", [("low", 10, 210), ("medium", 50, 310), ("high", 90, 410)]
)
def test_fee_history_quote(rpc, chain, operation, gas, tier, percentile, price):
    _, calls = rpc
    skill = module.GasEstimatorSkill()
    result = skill.execute(
        action="estimate", chain=chain, operation=operation, gas_tier=tier, eth_usd=2000
    )
    assert result["status"] == "ok", result
    assert result["gas_source"] == "template" and result["gas_limit"] == gas
    assert result["fee_model"] == "eip1559"
    assert result["max_fee_per_gas_wei"] == str(price)
    assert Decimal(result["max_priority_fee_gwei"]) == Decimal("0.000000010")
    assert result["estimated_cost_wei"] == str(gas * price)
    assert Decimal(result["estimated_cost_usd"]) == Decimal(gas * price * 2000).scaleb(
        -18
    )
    assert [method for _, method, _ in calls] == [
        "eth_getBlockByNumber",
        "eth_feeHistory",
    ]
    endpoint, _, params = calls[-1]
    assert endpoint == f"https://{chain}.invalid"
    assert list(params) == ["0x1", "0x20", [percentile]]


def test_loader_entry_point():
    skill = SkillLoader.load_skill("defi/gas_estimator")["class"]()
    assert skill.manifest["name"] == "defi/gas_estimator"
    assert skill.execute({"action": "send"})["status"] == "error"


def test_legacy_transfer_uses_node_estimate(rpc):
    replies, calls = rpc
    replies["eth_getBlockByNumber"] = {"number": "0x20"}
    quote = module.GasEstimatorSkill().execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "recipient": WALLET,
            "amount": 123,
        }
    )
    assert quote["fee_model"] == "legacy" and quote["gas_source"] == "rpc"
    assert quote["gas_limit"] == 30_000 and quote["max_fee_per_gas_wei"] == "152"
    assert "max_priority_fee_gwei" not in quote
    tx = next(params[0] for _, method, params in calls if method == "eth_estimateGas")
    assert tx == {"to": WALLET, "value": "0x7b"}
    assert all(method != "eth_feeHistory" for _, method, _ in calls)


def test_simulate_token_transfer_with_contact_and_symbol(rpc, monkeypatch):
    _, calls = rpc
    monkeypatch.setattr(
        module,
        "load_addressbook_yaml",
        lambda _: {"contacts": {"alice": {"public_0x": WALLET}}},
    )
    result = module.GasEstimatorSkill().execute(
        action="estimate",
        chain="ethereum",
        operation="erc20_transfer",
        token="USDC",
        recipient="alice",
        sender=WALLET,
        amount=7,
    )
    assert result["status"] == "ok", result
    tx = next(params[0] for _, method, params in calls if method == "eth_estimateGas")
    assert tx["to"] == TOKEN and tx["from"] == WALLET
    assert tx["data"] == "0xa9059cbb" + WALLET[2:].zfill(64) + "7".zfill(64)


def test_reject_excess_gas_and_provider_failure(rpc):
    replies, _ = rpc
    args = dict(
        action="estimate", chain="base", operation="native_transfer", recipient=WALLET
    )
    replies["eth_estimateGas"] = hex(1_000_001)
    assert module.GasEstimatorSkill().execute(args)["status"] == "error"
    del replies["eth_estimateGas"]
    assert (
        module.GasEstimatorSkill().execute(args)["error"]
        == "Read-only gas or fee query failed."
    )


@pytest.mark.parametrize(
    "extra",
    [{"gas_tier": "urgent"}, {"amount": -1}, {"token": TOKEN}, {"action": "send"}],
)
def test_invalid_inputs_do_not_contact_rpc(rpc, extra):
    _, calls = rpc
    args = dict(action="estimate", chain="base", operation="native_transfer")
    args.update(extra)
    assert module.GasEstimatorSkill().execute(args)["status"] == "error"
    assert calls == []
