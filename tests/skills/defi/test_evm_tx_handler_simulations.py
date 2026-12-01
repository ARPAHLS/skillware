# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Multi-provider adapter, SkillContext audit, and multi-chain simulations for defi/evm_tx_handler v0.4.0 (#521)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

from skillware import SkillContext, verify_audit_log
from skillware.core.config import GLOBAL_CONFIG_DIR_ENV, clear_config_cache
from skillware.core.loader import SkillLoader

TEST_KEY = "0x" + "22" * 32


def test_six_provider_adapters_expose_v04_schema_without_mutation():
    """All 6 LLM provider adapters render intent.properties and setup_check without mutating manifest."""
    bundle = SkillLoader.load_skill("defi/evm_tx_handler")
    orig_version = bundle["manifest"]["version"]
    assert orig_version == "0.4.0"

    oa = SkillLoader.to_openai_tool(bundle)
    cl = SkillLoader.to_claude_tool(bundle)
    gm = SkillLoader.to_gemini_tool(bundle)
    ds = SkillLoader.to_deepseek_tool(bundle)
    br = SkillLoader.to_bedrock_tool(bundle)
    ol = SkillLoader.to_ollama_prompt(bundle)

    assert "setup_check" in oa["function"]["parameters"]["properties"]["action"]["enum"]
    assert "approval_mode" in cl["input_schema"]["properties"]["intent"]["properties"]
    assert gm is not None
    if hasattr(gm, "function_declarations"):
        assert gm.function_declarations[0].name == "defi_evm_tx_handler"
    assert ds["function"]["name"] == "defi_evm_tx_handler"
    assert "toolSpec" in br
    assert "defi/evm_tx_handler" in ol
    # Manifest was not mutated in place
    assert bundle["manifest"]["parameters"]["type"] == "object"


def test_skill_context_audit_chain_and_multichain_concurrency(tmp_path, monkeypatch):
    """End-to-end SkillContext audit trail + secret redaction + concurrent multi-chain balances."""
    clear_config_cache()
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    monkeypatch.setenv(GLOBAL_CONFIG_DIR_ENV, str(cfg_dir))
    monkeypatch.setenv("AGENT_WALLET_PRIVATE_KEY", TEST_KEY)
    monkeypatch.setenv("ETHEREUM_RPC_URL", "http://localhost:8545")
    monkeypatch.setenv("BASE_RPC_URL", "http://localhost:8546")
    monkeypatch.setenv("POLYGON_RPC_URL", "http://localhost:8547")
    monkeypatch.setenv("ARC_RPC_URL", "http://localhost:8548")

    audit_log = tmp_path / "evm_audit.jsonl"
    ctx = SkillContext(skills=["defi/evm_tx_handler"], audit_log_path=audit_log)

    try:
        setup = ctx.execute(
            "defi/evm_tx_handler", {"action": "setup_check", "intent": {}}
        )
        assert setup["status"] == "ready"
        assert setup["wallet_configured"] is True

        # Preview transfer before confirm
        w3 = MagicMock()
        w3.eth.get_block.return_value = {
            "baseFeePerGas": 50_000_000
        }  # 0.05 gwei (Base)
        w3.eth.max_priority_fee = 1_000_000  # 0.001 gwei
        w3.eth.gas_price = 51_000_000
        w3.eth.get_balance.return_value = 10**18
        w3.eth.get_transaction_count.return_value = 3
        w3.eth.estimate_gas.return_value = 21_000
        w3.to_wei.side_effect = lambda val, unit: (
            int(val * 10**9) if unit == "gwei" else val
        )
        erc20 = MagicMock()
        erc20.functions.balanceOf.side_effect = lambda _a: MagicMock(
            call=MagicMock(return_value=10_000_000)
        )
        w3.eth.contract.return_value = erc20

        skill_cls = ctx._bundles["defi/evm_tx_handler"]["class"]
        with (
            patch.object(skill_cls, "_get_web3", return_value=w3),
            patch.object(skill_cls, "_sign_and_send", return_value="0xtxhash"),
            patch.object(
                skill_cls,
                "_wait_receipt",
                return_value={"block_number": 42, "gas_used": 21000, "success": True},
            ),
        ):
            preview_res = ctx.execute(
                "defi/evm_tx_handler",
                {
                    "action": "transfer",
                    "confirmed": False,
                    "intent": {
                        "chain": "base",
                        "target_asset": "eth",
                        "amount": 0.01,
                        "recipient": "0x000000000000000000000000000000000000dEaD",
                    },
                },
            )
            assert preview_res["status"] == "needs_confirmation"
            assert preview_res["preview"]["balance_sufficient"] is True

            sent = ctx.execute(
                "defi/evm_tx_handler",
                {
                    "action": "transfer",
                    "confirmed": True,
                    "intent": {
                        "chain": "base",
                        "target_asset": "eth",
                        "amount": 0.01,
                        "recipient": "0x000000000000000000000000000000000000dEaD",
                    },
                },
            )
            assert sent["status"] == "confirmed"
            assert sent["tx_hash"] == "0xtxhash"

            # Concurrent multi-chain balance queries across 4 chains
            chains = ["ethereum", "base", "polygon", "arc"]

            def _check_chain(ch: str) -> str:
                res = ctx.execute(
                    "defi/evm_tx_handler",
                    {"action": "balances", "intent": {"chain": ch}},
                )
                assert res["status"] == "ready"
                return res["native_symbol"]

            with ThreadPoolExecutor(max_workers=4) as pool:
                native_syms = list(pool.map(_check_chain, chains))
            assert native_syms == ["eth", "eth", "pol", "usdc"]

        assert verify_audit_log(audit_log) is True
        raw_audit = audit_log.read_text(encoding="utf-8")
        assert TEST_KEY not in raw_audit
        assert TEST_KEY[2:] not in raw_audit
    finally:
        clear_config_cache()
