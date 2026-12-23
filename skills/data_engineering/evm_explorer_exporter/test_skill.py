# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Offline fixtures for data_engineering/evm_explorer_exporter (#518)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import requests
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


def test_http_error_never_leaks_api_key_or_address():
    secret = "SUPERSECRETKEY123"

    def http_get(url, params, timeout_s):
        del timeout_s
        response = requests.Response()
        response.status_code = 403
        response.reason = "Forbidden"
        response.url = (
            f"{url}?module=account&address={params['address']}"
            f"&apikey={params['apikey']}"
        )
        raise requests.HTTPError(
            f"403 Client Error: Forbidden for url: {response.url}",
            response=response,
        )

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": secret},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "txlist"}
    )
    assert result["status"] == "error"
    assert "403" in result["error"]
    blob = json.dumps(result)
    assert secret not in blob
    assert _WALLET.lower() not in blob.lower()


def test_transport_exception_never_leaks_api_key():
    secret = "SUPERSECRETKEY123"

    def http_get(url, params, timeout_s):
        del timeout_s
        raise requests.ConnectionError(f"failed {url}?apikey={params['apikey']}")

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": secret},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "txlist"}
    )
    assert result["status"] == "error"
    assert secret not in json.dumps(result)


def test_no_transactions_on_later_page_keeps_rows():
    def http_get(url, params, timeout_s):
        del url, timeout_s
        if int(params["page"]) == 1:
            return {
                "status": "1",
                "result": [
                    _tx(hash_=f"0x{i}", from_=_WALLET, to=_OTHER, value_wei="1")
                    for i in range(int(params["offset"]))
                ],
            }
        return {"status": "0", "message": "No transactions found", "result": []}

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
            "page_offset": 2,
        }
    )
    assert result["status"] == "ok"
    assert result["truncated"] is False
    assert result["pages_fetched"] == 2
    assert result["row_count"] == 2


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "sNaN"])
def test_non_finite_explorer_values_become_zero(bad):
    def http_get(url, params, timeout_s):
        del url, params, timeout_s
        return {
            "status": "1",
            "result": [_tx(hash_="0xbad", from_=_WALLET, to=_OTHER, value_wei=bad)],
        }

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "txlist"}
    )
    assert result["status"] == "ok"
    assert result["rows"][0]["value"] == "0"


def test_huge_token_decimal_is_clamped():
    def http_get(url, params, timeout_s):
        del url, params, timeout_s
        return {
            "status": "1",
            "result": [
                _tx(
                    hash_="0xhuge",
                    from_=_OTHER,
                    to=_WALLET,
                    value_wei="1000",
                    contract="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
                    token_decimal="999999999",
                )
            ],
        }

    skill = EvmExplorerExporterSkill(
        config={"ETHERSCAN_API_KEY": "test-key"},
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "tokentx"}
    )
    assert result["status"] == "ok"
    assert result["rows"][0]["value"] == "0"


def test_parse_csv_non_finite_values(tmp_path):
    csv_path = tmp_path / "bad.csv"
    csv_path.write_text(
        "Txhash,UnixTimestamp,From,To,Value,TokenDecimal\n"
        f"0x1,1704067200,{_WALLET},{_OTHER},Infinity,18\n"
        f"0x2,1704067200,{_WALLET},{_OTHER},NaN,18\n"
        f"0x3,1704067200,{_WALLET},{_OTHER},1000000000000000000,999999\n",
        encoding="utf-8",
    )
    skill = EvmExplorerExporterSkill(page_interval_s=0.0)
    result = skill.execute(
        {"action": "parse_csv", "path": str(csv_path), "address": _WALLET}
    )
    assert result["status"] == "ok"
    assert [row["value"] for row in result["rows"]] == ["0", "0", "0"]
    assert "NaN" not in json.dumps(result)


@pytest.mark.parametrize("params", ["fetch", ["action"], 42])
def test_non_dict_params_return_error(skill, params):
    result = skill.execute(params)
    assert result["status"] == "error"
    assert "params must be an object" in result["error"]


def test_credential_fn_is_forwarded():
    seen = []

    def credential_fn(key):
        seen.append(key)
        return "from-fn" if key == "ETHERSCAN_API_KEY" else None

    def http_get(url, params, timeout_s):
        del url, timeout_s
        assert params["apikey"] == "from-fn"
        return {"status": "1", "result": []}

    skill = EvmExplorerExporterSkill(
        credential_fn=credential_fn,
        http_get=http_get,
        page_interval_s=0.0,
    )
    result = skill.execute(
        {"action": "fetch_address_txs", "address": _WALLET, "mode": "txlist"}
    )
    assert result["status"] == "ok"
    assert "ETHERSCAN_API_KEY" in seen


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
