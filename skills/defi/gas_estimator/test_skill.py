# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Mocked JSON-RPC tests for defi/gas_estimator (#474)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest
import requests
import yaml

from skillware.core.config import GLOBAL_CONFIG_DIR_ENV, clear_config_cache
from skillware.core.evm_config import clear_evm_config_cache
from skills.defi.gas_estimator.skill import GasEstimatorSkill

_CHAINS = {
    "base": 8453,
    "ethereum": 1,
    "arbitrum": 42161,
}


@pytest.fixture
def manifest():
    path = os.path.join(os.path.dirname(__file__), "manifest.yaml")
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@pytest.fixture
def skill():
    return GasEstimatorSkill()


def test_manifest_contract(skill, manifest):
    assert skill.manifest["name"] == manifest["name"] == "defi/gas_estimator"
    assert skill.manifest["version"] == "0.1.0"
    assert skill.manifest["shape"] == "atomic"
    assert "estimate" in skill.manifest["parameters"]["properties"]["action"]["enum"]
    assert "constitution" in skill.manifest
    assert skill.manifest["issuer"]["github"] == "Hendobox"


def test_skill_loader_can_import():
    from skillware.core.loader import SkillLoader

    bundle = SkillLoader.load_skill("defi/gas_estimator")
    assert bundle["manifest"]["name"] == "defi/gas_estimator"
    assert bundle["class"].__name__ == "GasEstimatorSkill"
    assert callable(bundle["class"]().execute)


def _hex(value: int) -> str:
    return hex(value)


def _make_rpc(
    *,
    base_fee: int | None,
    priority: int = 10**9,
    gas_price: int = 2 * 10**9,
    priority_error: bool = False,
):
    def rpc_call(url, method, params, timeout_s):
        del url, params, timeout_s
        if method == "eth_getBlockByNumber":
            block = {"number": "0x10"}
            if base_fee is not None:
                block["baseFeePerGas"] = _hex(base_fee)
            return block
        if method == "eth_maxPriorityFeePerGas":
            if priority_error or base_fee is None:
                raise ValueError("priority unsupported")
            return _hex(priority)
        if method == "eth_gasPrice":
            return _hex(gas_price)
        raise ValueError(f"unexpected method {method}")

    return rpc_call


def _chain_cfg(chain_id: int, symbol: str = "eth") -> dict:
    return {
        "chain_id": chain_id,
        "rpc_env": "X_RPC_URL",
        "native_symbol": symbol,
    }


@pytest.mark.parametrize("chain,chain_id", list(_CHAINS.items()))
@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_eip1559_estimate_per_chain(mock_resolve, _mock_url, chain, chain_id):
    mock_resolve.return_value = _chain_cfg(chain_id)
    skill = GasEstimatorSkill(
        rpc_call=_make_rpc(base_fee=100_000_000, priority=1_000_000)
    )
    result = skill.execute(
        {
            "action": "estimate",
            "chain": chain,
            "operation": "uni_v2_swap",
            "gas_tier": "medium",
        }
    )
    assert result["status"] == "ok"
    assert result["chain"] == chain
    assert result["chain_id"] == chain_id
    assert result["native_symbol"] == "ETH"
    assert result["fee_type"] == "eip1559"
    assert result["gas_limit"] == 250_000
    assert result["tier"] == "medium"
    assert "max_fee_per_gas_gwei" in result
    assert "max_priority_fee_gwei" in result
    assert float(result["estimated_cost_native"]) > 0


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_legacy_when_no_base_fee(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(1)
    skill = GasEstimatorSkill(rpc_call=_make_rpc(base_fee=None, gas_price=3 * 10**9))
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "ethereum",
            "operation": "native_transfer",
            "gas_tier": "low",
        }
    )
    assert result["status"] == "ok"
    assert result["fee_type"] == "legacy"
    assert result["gas_limit"] == 21_000
    assert "gas_price_gwei" in result
    assert "max_fee_per_gas_gwei" not in result


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_tier_multipliers_increase_fees(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(
        rpc_call=_make_rpc(base_fee=100_000_000, priority=1_000_000)
    )
    fees = []
    for tier in ("low", "medium", "high"):
        row = skill.execute(
            {
                "action": "estimate",
                "chain": "base",
                "operation": "erc20_transfer",
                "gas_tier": tier,
            }
        )
        assert row["status"] == "ok"
        assert row["gas_limit"] == 75_000
        fees.append(int(row["max_fee_per_gas_wei"]))
    assert fees[0] < fees[1] < fees[2]


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_optional_usd_cost(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(
        rpc_call=_make_rpc(base_fee=1_000_000_000, priority=100_000_000)
    )
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "gas_tier": "medium",
            "eth_usd": 3000,
        }
    )
    assert result["status"] == "ok"
    assert result["estimated_cost_usd"] > 0


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1, "nope"])
def test_eth_usd_rejects_non_finite(mock_resolve, _mock_url, bad):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(
        rpc_call=_make_rpc(base_fee=100_000_000, priority=1_000_000)
    )
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "eth_usd": bad,
        }
    )
    assert result["status"] == "error"
    assert "estimated_cost_usd" not in result


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_eth_usd_zero_ok(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(
        rpc_call=_make_rpc(base_fee=100_000_000, priority=1_000_000)
    )
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "eth_usd": 0,
        }
    )
    assert result["status"] == "ok"
    assert result["estimated_cost_usd"] == 0.0


@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_missing_rpc_is_missing_config(mock_resolve):
    mock_resolve.return_value = _chain_cfg(8453)

    def _boom(chain, credential_fn=None):
        raise ValueError("Missing RPC URL for chain 'base'")

    with patch("skills.defi.gas_estimator.skill.resolve_rpc_url", side_effect=_boom):
        skill = GasEstimatorSkill()
        result = skill.execute(
            {
                "action": "estimate",
                "chain": "base",
                "operation": "native_transfer",
            }
        )
    assert result["status"] == "missing_config"


def test_unknown_operation(skill):
    with patch(
        "skills.defi.gas_estimator.skill.resolve_chain",
        return_value=_chain_cfg(1),
    ):
        result = skill.execute(
            {"action": "estimate", "chain": "ethereum", "operation": "bridge"}
        )
    assert result["status"] == "error"


@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_unknown_or_disabled_chain_fail_closed(mock_resolve):
    mock_resolve.side_effect = ValueError("Unknown chain 'nope'.")
    skill = GasEstimatorSkill()
    result = skill.execute(
        {"action": "estimate", "chain": "nope", "operation": "native_transfer"}
    )
    assert result["status"] == "error"


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_literal_to_address(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(
        rpc_call=_make_rpc(base_fee=100_000_000, priority=1_000_000)
    )
    to_addr = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "to": to_addr,
        }
    )
    assert result["status"] == "ok"
    assert result["to"] == to_addr
    assert result["to_source"] == "literal"


def test_addressbook_to_resolution(tmp_path, monkeypatch):
    clear_config_cache()
    clear_evm_config_cache()
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    monkeypatch.setenv(GLOBAL_CONFIG_DIR_ENV, str(config_dir))
    book = {
        "version": 1,
        "contacts": {
            "alice": {
                "display_name": "Alice",
                "public_0x": "0x1111111111111111111111111111111111111111",
            }
        },
    }
    (config_dir / "addressbook.yaml").write_text(yaml.safe_dump(book), encoding="utf-8")
    try:
        with (
            patch(
                "skills.defi.gas_estimator.skill.resolve_chain",
                return_value=_chain_cfg(8453),
            ),
            patch(
                "skills.defi.gas_estimator.skill.resolve_rpc_url",
                return_value="https://rpc.test",
            ),
        ):
            skill = GasEstimatorSkill(
                rpc_call=_make_rpc(base_fee=100_000_000, priority=1_000_000)
            )
            result = skill.execute(
                {
                    "action": "estimate",
                    "chain": "base",
                    "operation": "erc20_transfer",
                    "to": "Alice",
                }
            )
        assert result["status"] == "ok"
        assert result["to"].lower() == "0x1111111111111111111111111111111111111111"
        assert "addressbook" in result["to_source"]
    finally:
        clear_config_cache()
        clear_evm_config_cache()


@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_rpc_exception_redacts_api_key(mock_resolve):
    mock_resolve.return_value = _chain_cfg(8453)
    secret_url = "https://base-mainnet.g.alchemy.com/v2/SECRETKEY123"

    def _leaky(url, method, params, timeout_s):
        del method, params, timeout_s
        raise requests.ConnectionError(f"Failed to connect to {url}")

    with patch(
        "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value=secret_url
    ):
        skill = GasEstimatorSkill(rpc_call=_leaky)
        result = skill.execute(
            {
                "action": "estimate",
                "chain": "base",
                "operation": "native_transfer",
            }
        )
    assert result["status"] == "error"
    blob = str(result)
    assert "SECRETKEY123" not in blob
    assert "/v2/SECRETKEY123" not in blob
    assert result["endpoint"] == "https://base-mainnet.g.alchemy.com"


@patch("skills.defi.gas_estimator.skill.resolve_chain")
@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/rpc",
        "not-a-url",
        "http://",
    ],
)
def test_invalid_rpc_url_scheme_rejected(mock_resolve, bad_url):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(rpc_call=_make_rpc(base_fee=100_000_000))
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "rpc_url": bad_url,
        }
    )
    assert result["status"] == "error"


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
@pytest.mark.parametrize("bad_timeout", [float("nan"), float("inf")])
def test_timeout_rejects_non_finite(mock_resolve, _mock_url, bad_timeout):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(rpc_call=_make_rpc(base_fee=100_000_000))
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "timeout_s": bad_timeout,
        }
    )
    assert result["status"] == "error"


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_priority_fee_failure_falls_back(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(8453)
    base_fee = 50_000_000_000  # 50 gwei
    skill = GasEstimatorSkill(
        rpc_call=_make_rpc(base_fee=base_fee, priority_error=True)
    )
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "gas_tier": "medium",
        }
    )
    assert result["status"] == "ok"
    assert result["fee_type"] == "eip1559"
    # fallback tip = min(max(base_fee // 10, 1), 1 gwei) = 1 gwei, then * 1.0
    assert int(result["max_priority_fee_wei"]) == 10**9


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url", return_value="https://rpc.test"
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_zero_priority_tip_still_ok(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill(rpc_call=_make_rpc(base_fee=100_000_000, priority=0))
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "base",
            "operation": "native_transfer",
            "gas_tier": "medium",
        }
    )
    assert result["status"] == "ok"
    assert int(result["max_priority_fee_wei"]) >= 1


@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_default_rpc_call_http_errors(mock_resolve):
    mock_resolve.return_value = _chain_cfg(8453)
    skill = GasEstimatorSkill()

    class _Resp:
        def __init__(self, status_code=200, payload=None):
            self.status_code = status_code
            self._payload = payload or {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(f"{self.status_code} Server Error")

        def json(self):
            return self._payload

    with patch(
        "skills.defi.gas_estimator.skill.resolve_rpc_url",
        return_value="https://rpc.test/v2/KEY",
    ):
        skill._session.post = MagicMock(return_value=_Resp(status_code=500))
        result = skill.execute(
            {
                "action": "estimate",
                "chain": "base",
                "operation": "native_transfer",
            }
        )
        assert result["status"] == "error"
        assert "KEY" not in str(result)

        skill._session.post = MagicMock(
            return_value=_Resp(
                status_code=200,
                payload={"jsonrpc": "2.0", "id": 1, "error": {"message": "boom"}},
            )
        )
        result2 = skill.execute(
            {
                "action": "estimate",
                "chain": "base",
                "operation": "native_transfer",
            }
        )
        assert result2["status"] == "error"
        assert "boom" in result2["error"]

        skill._session.post = MagicMock(side_effect=requests.Timeout("timed out"))
        result3 = skill.execute(
            {
                "action": "estimate",
                "chain": "base",
                "operation": "native_transfer",
            }
        )
        assert result3["status"] == "error"


@patch(
    "skills.defi.gas_estimator.skill.resolve_rpc_url",
    return_value="https://polygon-rpc.example",
)
@patch("skills.defi.gas_estimator.skill.resolve_chain")
def test_native_symbol_from_chain_cfg(mock_resolve, _mock_url):
    mock_resolve.return_value = _chain_cfg(137, symbol="pol")
    skill = GasEstimatorSkill(rpc_call=_make_rpc(base_fee=100_000_000, priority=1))
    result = skill.execute(
        {
            "action": "estimate",
            "chain": "polygon",
            "operation": "native_transfer",
        }
    )
    assert result["status"] == "ok"
    assert result["native_symbol"] == "POL"
