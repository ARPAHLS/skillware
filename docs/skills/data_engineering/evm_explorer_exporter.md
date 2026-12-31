# EVM Explorer Exporter

**ID**: `data_engineering/evm_explorer_exporter`  
**Issuer**: [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.0` — 23 Dec 2026
- **Tier**: `core`
- **Shape**: `workflow`
- **Target**: `software`
- **Tags**: `web3`, `explorer`, `normalization`, `transactions`, `evm`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Turn explorer API pages or operator CSV exports into canonical EVM transaction rows for screening hosts.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** `ETHERSCAN_API_KEY` via `self.credential` for live fetch; offline CSV needs no key. Mock HTTP in CI.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[data_engineering_evm_explorer_exporter]"`. See [Install extras](../../usage/install_extras.md).

[Skill Library](../README.md) · [Data Engineering hub](README.md) · [Glossary](../../glossary.md) · [Testing](../../TESTING.md)

Paginate Etherscan-class **`txlist` / `tokentx` / `internal`** APIs or parse a local CSV into **canonical rows** (`hash`, `from`, `to`, `value`, `token`, `timestamp`, `direction`). Sets **`truncated`** when page caps stop early. Feeds `finance/wallet_screening` v2 — **no forensic scoring** in this skill.

## Capabilities

| Action | Description |
|--------|-------------|
| `fetch_address_txs` | Paginate explorer `account.txlist` / `tokentx` / `txlistinternal` for an address |
| `parse_csv` | Map a local Etherscan CSV via `kb/explorers/etherscan_csv.json` |

## Environment

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `ETHERSCAN_API_KEY` | For `fetch_address_txs` on ethereum | Explorer API key (host config or env) |
| `BASESCAN_API_KEY` | No (v0.2) | Reserved for Base live fetch |

See [API keys for skills](../../usage/api_keys.md).

## Agent notes

- **`status` other than `ok`**: halt automated screening that depends on this export; do not invent rows.
- **`truncated: true`**: history is incomplete — do not claim exhaustive coverage.
- **Chaining (host-side):** `data_engineering/evm_explorer_exporter` → `finance/wallet_screening` (host passes rows / CSV path as its policy allows).
- v0.1 live fetch is **ethereum** only; CSV parse works air-gapped.

## Bundle layout

The skill lives in `skills/data_engineering/evm_explorer_exporter/`. Roles: [Skill anatomy](../../introduction.md#skill-anatomy). **Contract** — `manifest.yaml`. **Assurance** — `test_skill.py` (mocked explorer HTTP + fixture CSV; no live API in CI).

### Effect (`skill.py`)

Explorer pagination over `requests`, CSV via stdlib `csv`, column maps under `kb/explorers/`.

### Directive (`instructions.md`)

When to fetch vs parse, how to gate on `status` / `truncated`, hand-off to wallet screening.

### Corpus

`kb/explorers/etherscan.json` (API endpoints) and `kb/explorers/etherscan_csv.json` (CSV aliases).

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).

Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].EvmExplorerExporterSkill()` also works.

Sample user message: *Fetch recent ERC-20 transfers for this Ethereum wallet into canonical rows.*

```python
USER_MESSAGE = (
    "Fetch tokentx history for 0x742d35Cc6634C0532925a3b844Bc9e7595f0bEb0 "
    "on ethereum with action fetch_address_txs and mode tokentx."
)
```

### Gemini

```python
import os
import google.genai as genai
from google.genai import types
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
# Swap models in one place (env var or default). Full list: https://aistudio.google.com/docs/models
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
bundle = SkillLoader.load_skill("data_engineering/evm_explorer_exporter")
skill = bundle["class"]()
client = genai.Client()
gemini_tool = SkillLoader.to_gemini_tool(bundle)
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents=USER_MESSAGE,
    config=types.GenerateContentConfig(
        tools=[gemini_tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        print(result["status"], result.get("row_count"), result.get("truncated"))
```

### Claude

```python
import os

import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("data_engineering/evm_explorer_exporter")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": USER_MESSAGE}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["status"], result.get("row_count"), result.get("truncated"))
```

### OpenAI

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("data_engineering/evm_explorer_exporter")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tools = [SkillLoader.to_openai_tool(bundle)]
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": USER_MESSAGE},
    ],
    tools=tools,
)
msg = response.choices[0].message
if msg.tool_calls:
    args = json.loads(msg.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"], result.get("row_count"), result.get("truncated"))
```

### DeepSeek

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("data_engineering/evm_explorer_exporter")
skill = bundle["class"]()
client = OpenAI(
    api_key=os.environ.get("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com",
)
tools = [SkillLoader.to_openai_tool(bundle)]
response = client.chat.completions.create(
    model="deepseek-chat",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": USER_MESSAGE},
    ],
    tools=tools,
)
msg = response.choices[0].message
if msg.tool_calls:
    args = json.loads(msg.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"], result.get("row_count"), result.get("truncated"))
```

### Ollama

```python
import json
from pathlib import Path

from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("data_engineering/evm_explorer_exporter")
skill = bundle["class"]()
# Offline path: parse a local Etherscan CSV (no API key).
csv_path = Path("skills/data_engineering/evm_explorer_exporter/fixtures/sample_etherscan.csv")
args = {
    "action": "parse_csv",
    "path": str(csv_path),
    "address": "0x742d35Cc6634C0532925a3b844Bc9e7595f0bEb0",
}
result = skill.execute(args)
print(json.dumps({k: result[k] for k in ("status", "row_count", "truncated", "source")}, indent=2))
```

## Data Schema

```json
{
  "status": "ok",
  "rows": [
    {
      "hash": "0x…",
      "from": "0x…",
      "to": "0x…",
      "value": "1.5",
      "token": "ETH",
      "timestamp": "2024-01-01T00:00:00Z",
      "direction": "out"
    }
  ],
  "row_count": 1,
  "truncated": false,
  "pages_fetched": 1,
  "source": "explorer",
  "chain": "ethereum",
  "mode": "txlist",
  "provenance": {
    "report_hash": "…",
    "generator": "skillware/data_engineering/evm_explorer_exporter v0.1.0"
  }
}
```

## Limitations

- Live fetch is Ethereum mainnet only in v0.1 (Base reserved for v0.2).
- No graph / fund-flow analytics (`finance/evm_fund_flow_tracer` is separate).
- No sanctions or risk scoring — hand off to `finance/wallet_screening`.
- No live explorer calls in CI; assurance uses injectable HTTP mocks and fixture CSV.

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`data_engineering/evm_explorer_exporter`](https://github.com/ARPAHLS/skillware/tree/main/skills/data_engineering/evm_explorer_exporter)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`53cde7c`](https://github.com/ARPAHLS/skillware/commit/53cde7c67be7706f6f39174009d0427e2c314e00) | feat(data_engineering): add evm_explorer_exporter v0.1 ([#518](https://github.com/ARPAHLS/skillware/issues/518), [#527](https://github.com/ARPAHLS/skillware/pull/527)) | 23 Dec 2026 | `0.1.0` | [@Hendobox](https://github.com/Hendobox) |
<!-- skill-history:end -->
