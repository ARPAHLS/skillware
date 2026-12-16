# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Offline fixtures for data_engineering/evm_explorer_exporter (#518)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from skills.data_engineering.evm_explorer_exporter.skill import (
    EvmExplorerExporterSkill,
)

_WALLET = "0x742d35Cc6634C0532925a3b844Bc9e7595f0bEb0"
_OTHER = "0x1111111111111111111111111111111111111111"
_FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def manifest():
    path = os.path.join(os.path.dirname(__file__), "manifest.yaml")
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@pytest.fixture
def skill():
    return EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        page_interval_s=0.0,
    )


def test_manifest_contract(skill, manifest):
    assert (
        skill.manifest["name"]
        == manifest["name"]
        == "data_engineering/evm_explorer_exporter"
    )
    assert skill.manifest["version"] == "0.1.0"
    assert skill.manifest["shape"] == "workflow"
    assert skill.manifest["tier"] == "core"
    actions = skill.manifest["parameters"]["properties"]["action"]["enum"]
    assert "fetch_address_txs" in actions
    assert "parse_csv" in actions
    assert "constitution" in skill.manifest
    assert skill.manifest["issuer"]["github"] == "Hendobox"


def test_skill_loader_can_import():
    from skillware.core.loader import SkillLoader

    bundle = SkillLoader.load_skill("data_engineering/evm_explorer_exporter")
    assert bundle["manifest"]["name"] == "data_engineering/evm_explorer_exporter"
    assert bundle["class"].__name__ == "EvmExplorerExporterSkill"
    assert callable(bundle["class"]().execute)


def _tx(
    *,
    hash_: str,
    from_: str,
    to: str,
    value_wei: str,
    ts: str = "1704067200",
    contract: str | None = None,
    token_decimal: str = "18",
    token_symbol: str = "USDC",
):
    row = {
        "hash": hash_,
        "from": from_,
        "to": to,
        "value": value_wei,
        "timeStamp": ts,
    }
    if contract is not None:
        row["contractAddress"] = contract
        row["tokenDecimal"] = token_decimal
        row["tokenSymbol"] = token_symbol
    return row


def test_fetch_txlist_ok(skill):
    pages = {
        1: {
            "status": "1",
            "message": "OK",
            "result": [
                _tx(
                    hash_="0xaaa",
                    from_=_WALLET,
                    to=_OTHER,
                    value_wei=str(15 * 10**17),
                )
            ],
        }
    }

    def http_get(url, params, timeout_s):
        del url, timeout_s
        assert params["action"] == "txlist"
        assert params["apikey"] == "test-key"
        return pages[int(params["page"])]

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {
            "action": "fetch_address_txs",
            "chain": "ethereum",
            "address": _WALLET,
            "mode": "txlist",
        }
    )
    assert result["status"] == "ok"
    assert result["truncated"] is False
    assert result["pages_fetched"] == 1
    assert result["row_count"] == 1
    assert result["source"] == "explorer"
    row = result["rows"][0]
    assert row["hash"] == "0xaaa"
    assert row["value"] == "1.5"
    assert row["token"] == "ETH"
    assert row["direction"] == "out"
    assert row["timestamp"] == "2024-01-01T00:00:00Z"
    assert EvmExplorerExporterSkill.verify_report_hash(result) is True
    assert result["provenance"]["report_hash"]
    assert "evm_explorer_exporter" in result["provenance"]["generator"]


def test_fetch_tokentx_and_internal_modes():
    calls: list[str] = []

    def http_get(url, params, timeout_s):
        del url, timeout_s
        calls.append(params["action"])
        if params["action"] == "tokentx":
            return {
                "status": "1",
                "result": [
                    _tx(
                        hash_="0xtoken",
                        from_=_OTHER,
                        to=_WALLET,
                        value_wei=str(2 * 10**6),
                        contract="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
                        token_decimal="6",
                    )
                ],
            }
        return {
            "status": "1",
            "result": [
                _tx(
                    hash_="0xint",
                    from_=_WALLET,
                    to=_OTHER,
                    value_wei=str(10**15),
                )
            ],
        }

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        http_get=http_get,
        page_interval_s=0.0,
    )
    token = skill.execute(
        {
            "action": "fetch_address_txs",
            "address": _WALLET,
            "mode": "tokentx",
        }
    )
    assert token["status"] == "ok"
    assert token["rows"][0]["value"] == "2"
    assert token["rows"][0]["direction"] == "in"
    assert token["rows"][0]["token"].startswith("0xa0b8")

    internal = skill.execute(
        {
            "action": "fetch_address_txs",
            "address": _WALLET,
            "mode": "internal",
        }
    )
    assert internal["status"] == "ok"
    assert internal["rows"][0]["value"] == "0.001"
    assert calls == ["tokentx", "txlistinternal"]


def test_fetch_truncation_flag():
    def http_get(url, params, timeout_s):
        del url, timeout_s
        page = int(params["page"])
        offset = int(params["offset"])
        # Always return a full page so the skill hits max_pages.
        batch = [
            _tx(
                hash_=f"0x{page:064x}",
                from_=_WALLET,
                to=_OTHER,
                value_wei="1",
            )
            for _ in range(offset)
        ]
        return {"status": "1", "result": batch}

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {
            "action": "fetch_address_txs",
            "address": _WALLET,
            "mode": "txlist",
            "max_pages": 2,
            "page_offset": 2,
        }
    )
    assert result["status"] == "ok"
    assert result["truncated"] is True
    assert result["pages_fetched"] == 2
    assert result["row_count"] == 4


def test_fetch_empty_history_ok():
    def http_get(url, params, timeout_s):
        del url, params, timeout_s
        return {"status": "0", "message": "No transactions found", "result": []}

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "txlist"}
    )
    assert result["status"] == "ok"
    assert result["rows"] == []
    assert result["truncated"] is False


def test_fetch_missing_api_key(monkeypatch):
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)
    skill = EvmExplorerExporterSkill(config={}, page_interval_s=0.0)
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "txlist"}
    )
    assert result["status"] == "missing_config"
    assert "ETHERSCAN_API_KEY" in result["error"]


def test_fetch_invalid_address(skill):
    result = skill.execute(
        {
            "action": "fetch_address_txs",
            "address": "not-an-address",
            "mode": "txlist",
        }
    )
    assert result["status"] == "error"
    assert "Invalid EVM address" in result["error"]


def test_fetch_unsupported_chain(skill):
    result = skill.execute(
        {
            "action": "fetch_address_txs",
            "chain": "base",
            "address": _WALLET,
            "mode": "txlist",
        }
    )
    assert result["status"] == "error"
    assert "v0.1" in result["error"]


def test_parse_csv_offline():
    skill = EvmExplorerExporterSkill(page_interval_s=0.0)
    csv_path = _FIXTURES / "sample_etherscan.csv"
    result = skill.execute(
        {
            "action": "parse_csv",
            "path": str(csv_path),
            "address": _WALLET,
        }
    )
    assert result["status"] == "ok"
    assert result["source"] == "csv"
    assert result["truncated"] is False
    assert result["pages_fetched"] == 0
    assert result["row_count"] == 2
    assert result["rows"][0]["direction"] == "out"
    assert result["rows"][0]["value"] == "1.5"
    assert result["rows"][1]["direction"] == "in"
    assert result["rows"][1]["value"] == "0.25"
    assert result["rows"][0]["timestamp"] == "2024-01-01T00:00:00Z"
    assert EvmExplorerExporterSkill.verify_report_hash(result) is True


def test_parse_csv_missing_file():
    skill = EvmExplorerExporterSkill(page_interval_s=0.0)
    result = skill.execute(
        {"action": "parse_csv", "path": str(_FIXTURES / "missing.csv")}
    )
    assert result["status"] == "error"
    assert "not found" in result["error"].lower()


def test_unsupported_action(skill):
    result = skill.execute({"action": "score_risk"})
    assert result["status"] == "error"
    assert "parameter validation failed" in result["error"]


def test_verify_report_hash_detects_tamper(skill):
    def http_get(url, params, timeout_s):
        del url, params, timeout_s
        return {"status": "1", "result": []}

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "txlist"}
    )
    assert EvmExplorerExporterSkill.verify_report_hash(result) is True
    result["row_count"] = 999
    assert EvmExplorerExporterSkill.verify_report_hash(result) is False
