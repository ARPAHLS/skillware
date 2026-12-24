# Wallet Screening Skill

**ID**: `finance/wallet_screening`
**Issuer**: [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `2.1.0` — 1 Nov 2026
- **Tier**: `core`
- **Shape**: `workflow`
- **Target**: `software`
- **Tags**: `aml`, `sanctions`, `forensics`, `web3`, `compliance`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Screen Ethereum wallets against OFAC / FBI sanctions lists and known mixer or scam contracts before a host agent acts; emit schema v2 verdicts hosts can gate on.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** `ETHERSCAN_API_KEY` optional (offline-direct without it); CoinGecko, Chainalysis, and TRM optional.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[finance_wallet_screening]"`. See [Install extras](../../usage/install_extras.md).
[Skill Library](../README.md) · [Finance](README.md) · [Testing](../../TESTING.md)

A rigorous compliance and risk assessment tool for Ethereum wallets. This skill ports logic from professional forensic tools into the modular Skillware format.

## Capabilities

*   **Sanctions Check**: Screens Ethereum addresses against bundled OFAC SDN, FBI Lazarus, Israel NBCTF, Uniswap TRM, and OpenSanctions `il_mod_crypto` snapshots.
*   **Malicious Contract Detection**: Identifies interactions with known bad actors (Tornado Cash, Drainers).
*   **Financial Forensic Analysis**:
    *   Calculates total Inflows/Outflows/Gas.
    *   Computes PnL (Profit and Loss) in ETH, USD, and EUR.
    *   Identifies top counterparties and "most interacted" wallets.
*   **Risk Scoring**: Deterministic tiers (`critical` / `high` / `medium` / `low`) with `ALLOW` / `REVIEW` / `DENY` verdicts, hop-1 sanctions exposure, and structured `risk_factors[]`.

## Bundle layout

The skill is self-contained in `skills/finance/wallet_screening/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — see Manifest Details above. **Assurance** — `test_skill.py` in the bundle.

### Directive (`instructions.md`)

The skill context teaches the host model to:
*   ACT as a Senior Compliance Officer.
*   Read `verdict.decision` / `verdict.risk_level` first, then evidence in `risk_factors` and `risk_details`.
*   Keep `summary.risk_flag` only as a v1 compatibility alias.

### Effect (`skill.py`)

The Python implementation has been engineered for speed and depth:
*   **Dynamic Loading**: It scans the `data/` directory for *any* `.json` file, automatically indexing it as a sanctions source.
*   **API Integration**: Uses Etherscan for live transaction history and CoinGecko for real-time pricing.
*   **Forensic Engine**: Replays the wallet's entire history to build a counterparty graph.

### Corpus (`data/`)
Contains localized JSON snapshots of global sanctions lists.
*   `entities.ftm.json`: OpenSanctions FollowTheMoney extract (`il_mod_crypto`).
*   `malicious_scs_2025.json`: Known malicious smart contracts.
*   `normalized_ofac_sdn.json`: Full OFAC SDN digital-currency snapshot. Only `ETH` identifiers are Ethereum match keys. `ofac_sdn_manifest.json` and `ofac_sdn_quarantine.json` are metadata and are not screened.
*   `normalized_fbi_lazarus_*.json`, `normalized_israel_nbctf_*.json`, `normalized_uniswap_trm.json`: Other bundled lists.

### Corpus tooling (`maintenance/`)
Offline tools to refresh Corpus (not loaded by `execute()`).
*   `normalization_tool.py`: Ingests raw CSVs from authorities (FBI, Israel NBCTF) and converts them to the Skillware JSON schema.
*   `normalize_ofac_sdn.py`: Projects a full OFAC `SDN.CSV` publication into `normalized_ofac_sdn.json` plus a manifest. Re-run this instead of editing the JSON.
*   `normalize_uniswap_trm.py`: Converts Uniswap's blocked address list into our risk format.

## Integration Guide

### Environment

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `ETHERSCAN_API_KEY` | No | Etherscan history for `full_forensics`. If unset, skill runs `offline_direct_only` against bundled lists |
| `COINGECKO_API_KEY` | No | CoinGecko pricing (free tier if unset; unused in offline-direct) |
| `CHAINALYSIS_API_KEY` | No | Optional Chainalysis public sanctions screening (`X-API-Key`) |
| `TRM_SANCTIONS_API_KEY` | No | Optional TRM Labs sanctions screening (HTTP Basic `key:key`) |

Configure values per [API keys for skills](../../usage/api_keys.md). This skill reads the names declared in `skills/finance/wallet_screening/manifest.yaml`.

Agent loops also need a provider API key (for example `GOOGLE_API_KEY` with Gemini); see [Gemini usage](../../usage/gemini.md).

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).


Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

Sample user message: *Screen wallet `0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045` for sanctions and malicious contract interactions.*

### Runnable examples

See [examples/README.md](../../../examples/README.md) for the current runnable-script inventory. This page includes provider snippets, but the dedicated runnable flows today are `examples/gemini_wallet_check.py`, `examples/claude_wallet_check.py`, and the multi-skill Ollama harness `examples/ollama_skills_test.py`.

| Provider | Reference script |
| :--- | :--- |
| Gemini | `examples/gemini_wallet_check.py` |
| Claude | `examples/claude_wallet_check.py` |
| Ollama (multi-skill harness) | `examples/ollama_skills_test.py` |

### Gemini

```python
import os
import google.genai as genai
from google.genai import types
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
# Swap models in one place (env var or default). Full list: https://aistudio.google.com/docs/models
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-4-neon")
bundle = SkillLoader.load_skill("finance/wallet_screening")
skill = bundle["class"](
    config={"ETHERSCAN_API_KEY": os.environ.get("ETHERSCAN_API_KEY")}
)
client = genai.Client()
tool = SkillLoader.to_gemini_tool(bundle)
# Use the manifest name so the match stays correct if the name ever changes
tool_name = SkillLoader._sanitize_gemini_tool_name(bundle["manifest"]["name"])
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Screen wallet 0xd8dA... for sanctions and malicious contract interactions.",
    config=types.GenerateContentConfig(
        tools=[tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call and part.function_call.name == tool_name:
        result = skill.execute(dict(part.function_call.args))
        follow_up = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[
                "Use this tool result to answer the original request.",
                {
                    "function_response": {
                        "name": part.function_call.name,
                        "response": {"result": result},
                    }
                },
            ],
            config=types.GenerateContentConfig(
                tools=[tool],
                system_instruction=bundle["instructions"],
            ),
        )
        print(follow_up.text)
```

### Claude

```python
import os
import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/wallet_screening")
skill = bundle["class"](
    config={"ETHERSCAN_API_KEY": os.environ.get("ETHERSCAN_API_KEY")}
)
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": "Screen wallet 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045 for sanctions risk."}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["risk_level"])
```

### OpenAI

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/wallet_screening")
skill = bundle["class"](
    config={"ETHERSCAN_API_KEY": os.environ.get("ETHERSCAN_API_KEY")}
)
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "Screen wallet 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045 for sanctions risk."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["risk_level"])
```
### DeepSeek

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/wallet_screening")
skill = bundle["class"](
    config={"ETHERSCAN_API_KEY": os.environ.get("ETHERSCAN_API_KEY")}
)
client = OpenAI(
    api_key=os.environ.get("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com",
)
tool = SkillLoader.to_deepseek_tool(bundle)
response = client.chat.completions.create(
    model="deepseek-chat",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "Screen wallet 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045 for sanctions risk."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["risk_level"])
```
### Ollama (prompt mode)

```python
import json
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("finance/wallet_screening")
skill = bundle["class"](
    config={"ETHERSCAN_API_KEY": os.environ.get("ETHERSCAN_API_KEY")}
)
prompt = (
    "You may call tools as JSON blocks.\n"
    f"Tool: {bundle['manifest']['name']}\n"
    f"Instructions:\n{bundle['instructions']}\n"
    f"User: Screen wallet 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045 for sanctions risk."
)
print(prompt)
result = skill.execute({
    "wallet_address": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045",
})
print(json.dumps(result, indent=2))
```
## Data Schema

Report schema **v2** (`schema_version: "2.0"`). Hosts should gate on `verdict.decision` / `summary.risk_level`. `summary.risk_flag` and `summary.total_transactions` remain v1 aliases. `metadata.warnings` is optional — present when Etherscan history is truncated or partially unavailable (see Limitations).

| Risk level | Typical trigger | Host action |
| :--- | :--- | :--- |
| `critical` | Direct sanctions hit on the screened address | `DENY` |
| `high` | Malicious / mixer interaction or hop-1 sanctioned counterparty | `DENY` |
| `medium` | Phishing / scam interaction only (no sanctions exposure) | `REVIEW` |
| `low` | Clean record | `ALLOW` |

```json
{
  "schema_version": "2.0",
  "metadata": {
    "screening_time": "2026-10-20T00:00:00",
    "wallet_address": "0xd8dA...",
    "chain": "ethereum",
    "mode": "full_forensics",
    "data_sources_count": 3,
    "warnings": ["etherscan_txlist_truncated"]
  },
  "verdict": {
    "decision": "DENY",
    "risk_level": "high",
    "reason_code": "MALICIOUS_OR_INDIRECT_EXPOSURE",
    "summary_statement": "Direct malicious-contract interaction or hop-1 sanctioned counterparty detected."
  },
  "summary": {
    "risk_level": "high",
    "risk_flag": true,
    "sanctioned_entity_match": false,
    "malicious_interaction_count": 1,
    "indirect_exposure_count": 1,
    "balance_eth": 1.5,
    "balance_usd": 3000.0,
    "total_transactions": 42,
    "total_token_txs": 10,
    "total_internal_txs": 2
  },
  "financial_analysis": {
    "value_in_eth": 10.0,
    "value_in_usd": 20000.0,
    "value_out_eth": 8.5,
    "value_out_usd": 17000.0,
    "gas_paid_eth": 0.02,
    "pnl_eth": -1.52,
    "pnl_usd": -3040.0,
    "pnl_percent": -15.2,
    "token_flow": {"usdt_volume": 2500.0}
  },
  "risk_details": {
    "sanctions_hits": [],
    "malicious_interactions": [
      {
        "tx_hash": "0xabc...",
        "contract_name": "Tornado Cash",
        "severity": "high",
        "transfer_kind": "erc20"
      }
    ],
    "indirect_exposures": [
      {
        "counterparty": "0xc8fe...",
        "tx_count": 1,
        "label": "Sanctioned cluster"
      }
    ]
  },
  "risk_factors": [
    {
      "code": "MALICIOUS_CONTRACT_INTERACTION",
      "severity": "high",
      "evidence": {"other_party": "0x910c..."}
    }
  ],
  "network_analysis": {
    "most_interacted_wallet": ["0x123...", 45],
    "top_10_counterparties": [["0x123...", 45]],
    "risky_counterparties": [{"address": "0xc8fe...", "tx_count": 1}]
  },
  "provenance": {
    "report_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "generator": "skillware/finance/wallet_screening v2.1.0"
  }
}
```

`provenance.report_hash` is the SHA-256 of the report JSON with sorted keys, compact separators, and the `provenance` object omitted. Hosts can recompute and compare.

## Limitations

- **Ethereum only**: The skill screens Ethereum (EVM) addresses exclusively. Bitcoin, Solana, or other chain addresses are not supported and will fail address validation.
- **Etherscan transaction cap**: Normal ETH (`txlist`), ERC-20 (`tokentx`), and internal (`txlistinternal`) histories are each paginated (1,000 rows per page, max 10 pages → **10,000 rows per action**). Cap / failure warnings use prefixes `etherscan_txlist_*`, `etherscan_tokentx_*`, and `etherscan_txlistinternal_*`. Treat PnL and counterparty stats as incomplete when warnings are present.
- **Point-in-time sanctions data**: Bundled lists are snapshots, not a live OFAC feed. `ofac_sdn_manifest.json` records the SDN.CSV sha256, download time, and source `Last-Modified`. A wallet missing from a newer snapshot was not observed in that file. That is not a delisting or legal clearance.
- **ETH identifiers only**: Screening matches currency code `ETH` with a 40-hex address. USDT, USDC, TRON, Bitcoin, and other SDN identifiers are stored but are not Ethereum hits, even when the identifier looks like `0x`.
- **Entity-only designations**: Aban Tether is designated without a digital-currency identifier in SDN remarks, so address screening cannot hit it.
- **Deferred peer lists**: OpenSanctions `il_mod_crypto` (`entities.ftm.json`), FBI Lazarus, Israel NBCTF, and Uniswap TRM stay at their 22 Jul 2025 snapshots. UK OFSI, the EU 20th package, and MEW darklist had no public address file in this bundle to ingest.
- **ERC-20 and internal coverage**: `tokentx` and `txlistinternal` are screened against the malicious / TRM risk index. Major-token volumes (USDT, USDC, DAI, WETH) come from operator `evm.tokens` on ethereum. NFT transfers are still out of scope.
- **Hop-1 only**: `indirect_exposures` screens direct counterparties against the sanctions index. Deeper multi-hop graph analysis is out of scope.
- **Offline-direct**: Without `ETHERSCAN_API_KEY`, balances and tx history are omitted (`metadata.mode: offline_direct_only`). Live providers still run when their keys are set.
- **Live providers**: Chainalysis/TRM failures or rate limits add `metadata.warnings` and do not erase offline findings. A live sanctions hit elevates to `critical` / `DENY`.
- **Provenance**: `report_hash` covers the report body only (not the `provenance` block). Changing any scored field invalidates the digest. `screening_time` is part of the hashed body, so two screens of the same address at different times differ.
- **Not legal advice**: Risk flags are derived from open-source sanctions data and pattern heuristics. A clean result does not constitute legal clearance.

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`finance/wallet_screening`](https://github.com/ARPAHLS/skillware/tree/main/skills/finance/wallet_screening)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`d58132f`](https://github.com/ARPAHLS/skillware/commit/d58132f1e2) | feat(wallet_screening): provenance report_hash and slice-4 polish (#439) (#465) | 1 Nov 2026 | `2.1.0` | [@Hendobox](https://github.com/Hendobox) |
| [`055697e`](https://github.com/ARPAHLS/skillware/commit/055697ea73) | feat(wallet_screening): offline-direct mode and optional live providers (#439) (#461) | 1 Nov 2026 | `2.1.0` | [@Hendobox](https://github.com/Hendobox) |
| [`ec30a64`](https://github.com/ARPAHLS/skillware/commit/ec30a6444c) | feat(wallet_screening): schema v2 verdicts and hop-1 exposures (#439) (#447) | 20 Oct 2026 | `2.0.0` | [@Hendobox](https://github.com/Hendobox) |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `1.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`3204c82`](https://github.com/ARPAHLS/skillware/commit/3204c82249e0004ff475b8e992bfe1d0c4b6ea33) | feat(wallet_screening): ingest tokentx and txlistinternal (#439) | 17 Oct 2026 | `1.1.0` | [@Hendobox](https://github.com/Hendobox) |
| [`30b7b2e`](https://github.com/ARPAHLS/skillware/commit/30b7b2e82cdb71c8932468df57679ac45e457b20) | feat(wallet_screening): refresh OFAC SDN snapshot for Ethereum screening | 14 Oct 2026 | `1.0.2` | [@Hendobox](https://github.com/Hendobox) |
| [`790787d`](https://github.com/ARPAHLS/skillware/commit/790787d0e72262ddfeb26f747f880012ca2b1ca6) | docs: five-provider Usage Examples guard and catalog loop backfill (#347) | 10 Sep 2026 | `1.0.1` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `1.0.1` | [@rosspeili](https://github.com/rosspeili) |
| [`0b308d3`](https://github.com/ARPAHLS/skillware/commit/0b308d3) | feat(wallet_screening): paginate Etherscan txlist and surface warnings (#214) (#215) | 23 Jul 2026 | `1.0.1` | [@Hendobox](https://github.com/Hendobox) |
| [`bca8181`](https://github.com/ARPAHLS/skillware/commit/bca8181) | Add category and per-skill pip extras with manifest sync (#236). (#256) | 16 Jul 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`f301088`](https://github.com/ARPAHLS/skillware/commit/f301088) | Implement manifest param validation and standardize outputs key. (#253) | 12 Jul 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4814478`](https://github.com/ARPAHLS/skillware/commit/4814478) | Fix: to_gemini_tool to return types.Tool object. Fixes #223 (#229) | 10 Jul 2026 | `1.0.0` | [@Areen-09](https://github.com/Areen-09) |
| [`0d550d0`](https://github.com/ARPAHLS/skillware/commit/0d550d0) | docs: sweep vision, bundle class usage, and README Mermaid | 8 Jul 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`a941a92`](https://github.com/ARPAHLS/skillware/commit/a941a92) | docs(wallet_screening): align examples and docs with finance/wallet_s… (#175) | 20 Jun 2026 | `1.0.0` | [@Akanksha-H](https://github.com/Akanksha-H) |
| [`280ff40`](https://github.com/ARPAHLS/skillware/commit/280ff40) | fix(wallet_screening): address #165 review — bundle test, CHANGELOG, manifest name | 15 Jun 2026 | `1.0.0` | [@Hendobox](https://github.com/Hendobox) |
| [`904e18b`](https://github.com/ARPAHLS/skillware/commit/904e18b) | fix(wallet_screening): load manifest.yaml in skill.manifest property | 13 Jun 2026 | `1.0.0` | [@Hendobox](https://github.com/Hendobox) |
| [`0f81d1f`](https://github.com/ARPAHLS/skillware/commit/0f81d1f) | Backfill bundle tests for six registry skills missing test_skill.py. | 10 Jun 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`2c7c2b9`](https://github.com/ARPAHLS/skillware/commit/2c7c2b9) | feat(wallet_screening): unify TRM/scam tx risk index for analysis (#140) | 29 May 2026 | `1.0.0` | [@Hendobox](https://github.com/Hendobox) |
| [`5b68b78`](https://github.com/ARPAHLS/skillware/commit/5b68b78) | Feat/issue 93 cli visual redesign (#129) | 26 May 2026 | `1.0.0` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`9f17292`](https://github.com/ARPAHLS/skillware/commit/9f17292) | feat(wallet_screening): FTM publicKey matching and ETH sanctions index (#128) | 26 May 2026 | `1.0.0` | [@Hendobox](https://github.com/Hendobox) |
| [`52cce29`](https://github.com/ARPAHLS/skillware/commit/52cce29) | docs: clarify runnable examples across skill pages (#121) | 24 May 2026 | `1.0.0` | [@narutamaaurum](https://github.com/narutamaaurum) |
| [`a3a7ac8`](https://github.com/ARPAHLS/skillware/commit/a3a7ac8) | docs: update Gemini snippets to google-genai (#92) | 23 May 2026 | `1.0.0` | [@kunal-9090](https://github.com/kunal-9090) |
| [`cca7334`](https://github.com/ARPAHLS/skillware/commit/cca7334) | docs: skill docs revamp — remove emojis, add breadcrumbs, fix index, add missing sections (closes #52) (#82) | 21 May 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`e465dc4`](https://github.com/ARPAHLS/skillware/commit/e465dc4) | Fix skill path resolution and PyPI skill packaging. (#79) | 18 May 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`5b18e21`](https://github.com/ARPAHLS/skillware/commit/5b18e21) | Document per-skill usage examples across providers. | 17 May 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`39487f8`](https://github.com/ARPAHLS/skillware/commit/39487f8) | Add generic API keys guide for skills requiring external calls. | 17 May 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`f800f41`](https://github.com/ARPAHLS/skillware/commit/f800f41) | Add skill issuer attribution across registry and docs. | 17 May 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`e658e7e`](https://github.com/ARPAHLS/skillware/commit/e658e7e) | docs: update enterprise disclaimer heading and scope to ARPA catalog skills only | 16 May 2026 | `1.0.0` | [@shaansatsangi](https://github.com/shaansatsangi) |
| [`891f5cc`](https://github.com/ARPAHLS/skillware/commit/891f5cc) | docs: add standard enterprise disclaimer to all skill documentation pages (#59) | 16 May 2026 | `1.0.0` | [@shaansatsangi](https://github.com/shaansatsangi) |
| [`3838724`](https://github.com/ARPAHLS/skillware/commit/3838724) | feat: Add automated testing and strict linting (closes #8) | 15 Feb 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`6b2e357`](https://github.com/ARPAHLS/skillware/commit/6b2e357) | Refactor: Move skills and templates to root to decouple content from framework | 23 Jan 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`cc327c8`](https://github.com/ARPAHLS/skillware/commit/cc327c8) | Initial commit: Skillware Framework v1.0 | 20 Jan 2026 | `—` | [@rosspeili](https://github.com/rosspeili) |
<!-- skill-history:end -->

## Enterprise disclaimer

This skill is provided for demonstration and integration purposes. It is intended as a starting point that you can adapt to your own data, schemas, and operational requirements. For an enterprise-grade version of this skill with dedicated support, SLAs, and customization, contact skills@arpacorp.net.
