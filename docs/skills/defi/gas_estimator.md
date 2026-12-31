# Gas Estimator

**ID**: `defi/gas_estimator`  
**Issuer**: [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.0` — 4 Dec 2026
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `gas`, `eip1559`, `fees`, `estimation`, `evm`, `web3`, `defi`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Preview gas limits and EIP-1559 / legacy fees for common agent operations before spend.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Operator RPC via `evm.yaml` / env (`skillware.core.evm_config`). Offline mock JSON-RPC in CI.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[defi_gas_estimator]"`. See [Install extras](../../usage/install_extras.md).

[Skill Library](../README.md) · [DeFi hub](README.md) · [Glossary](../../glossary.md) · [Testing](../../TESTING.md)

Read-only **EIP-1559 fee + gas-limit preview** for `native_transfer`, `erc20_transfer`, and `uni_v2_swap`. Returns structured gwei / native cost (optional USD). **No keys. No broadcast.** Hosts should run this after `monitoring/rpc_health_probe` and before `defi/evm_tx_handler` preview/execute.

## Capabilities

| Action | Description |
|--------|-------------|
| `estimate` | Resolve chain RPC, apply tier multipliers, return capped template `gas_limit` + fees |

## Environment

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| Chain `rpc_env` from operator EVM config (e.g. `BASE_RPC_URL`) | For configured chains | JSON-RPC URL when `rpc_url` is omitted |

Optional `rpc_url` override is intended for tests. See [API keys for skills](../../usage/api_keys.md) and [EVM operator config](../../usage/evm_operator_config.md).

## Agent notes

- **`status` other than `ok`**: halt automated spend; do not invent gwei from prompts.
- **`fee_type`**: `eip1559` when `baseFeePerGas` is present; otherwise `legacy` via `eth_gasPrice`.
- **Templates**: v0.1 uses constitution-capped gas limits (21k / 75k / 250k), not live `eth_estimateGas`.
- **Chaining (host-side):** `monitoring/rpc_health_probe` → `defi/gas_estimator` → `defi/evm_tx_handler` preview/execute.
- Optional `to`: `0x…` or address-book contact (`public_0x`); does not change template gas in v0.1.

## Bundle layout

The skill lives in `skills/defi/gas_estimator/`. Roles: [Skill anatomy](../../introduction.md#skill-anatomy). **Contract** — `manifest.yaml`. **Assurance** — `test_skill.py` (mocked JSON-RPC; no live RPC in CI).

### Effect (`skill.py`)

JSON-RPC fee probe over `requests`, chain config via `skillware.core.evm_config`.

### Directive (`instructions.md`)

When to estimate, how to gate on `status` / `fee_type`, soft honesty about broadcast drift.

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).

Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].GasEstimatorSkill()` also works.

Sample user message: *Estimate medium gas for a Uni V2 swap on Base.*

```python
USER_MESSAGE = (
    "Estimate gas for a Uni V2 swap on Base at medium tier. "
    "Use action estimate with chain base and operation uni_v2_swap."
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
bundle = SkillLoader.load_skill("defi/gas_estimator")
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
        print(result["status"], result.get("estimated_cost_native"))
```

### Claude

```python
import os

import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/gas_estimator")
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
        print(result["status"], result.get("estimated_cost_native"))
```

### OpenAI

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/gas_estimator")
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
    print(result["status"], result.get("estimated_cost_native"))
```

### DeepSeek

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/gas_estimator")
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
    print(result["status"], result.get("estimated_cost_native"))
```

### Ollama

```python
import json

from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/gas_estimator")
skill = bundle["class"]()
args = {
    "action": "estimate",
    "chain": "base",
    "operation": "uni_v2_swap",
    "gas_tier": "medium",
}
result = skill.execute(args)
print(json.dumps(result, indent=2))
```

## Data Schema

```json
{
  "status": "ok",
  "chain": "base",
  "chain_id": 8453,
  "operation": "uni_v2_swap",
  "tier": "medium",
  "gas_limit": 250000,
  "fee_type": "eip1559",
  "max_fee_per_gas_gwei": "0.126",
  "max_priority_fee_gwei": "0.001",
  "estimated_cost_native": "0.0000315",
  "endpoint": "https://mainnet.base.org"
}
```

## Limitations

- Fixed operation templates only (no live `eth_estimateGas` simulation in v0.1).
- No L2 L1/blob data-fee breakdown (reserved for v0.2).
- No live RPC calls in CI; assurance uses injectable mock JSON-RPC.
- Inclusion cost at broadcast may differ — re-check near execute.

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`defi/gas_estimator`](https://github.com/ARPAHLS/skillware/tree/main/skills/defi/gas_estimator)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`cb3af30`](https://github.com/ARPAHLS/skillware/commit/cb3af30fca38ff953b3d82652f0b6a66bd38855c) | feat(defi): add gas_estimator v0.1 EIP-1559 fee preview (#474) (#524) | 4 Dec 2026 | `0.1.0` | [@Hendobox](https://github.com/Hendobox) |
<!-- skill-history:end -->
