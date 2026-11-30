# Gas Estimator

**ID**: `defi/gas_estimator`
**Issuer**: [@AkilLabs](https://github.com/AkilLabs)
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.0`
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `gas`, `eip1559`, `fees`, `estimation`, `evm`, `defi`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Budget for EVM execution fees before sending a transfer or swap.
**Works with:** Gemini, Claude, OpenAI, DeepSeek and Ollama.
**Runtime:** Operator-configured EVM RPC and the Web3 optional dependency.
<!-- skill-intent:end -->

Install with `pip install "skillware[defi_gas_estimator]"` and configure the
chain's RPC endpoint in the shared EVM configuration.

## Fee calculation

[Skill library](../README.md) · [DeFi skills](README.md) · [Glossary](../../glossary.md)

Supply `action="estimate"`, a chain name and an operation. The fixed gas budgets
are 21,000 for a native transfer, 65,000 for an ERC-20 transfer and 250,000 for
a Uniswap V2 swap. The result identifies a template quote with
`gas_source="template"`. Actual contract execution can use more or less gas.

For a native transfer, supplying a recipient enables `eth_estimateGas`.
Supply the amount in base units and optionally the sender. For an ERC-20
transfer, also supply the sender and token. The skill resolves configured
token symbols and address book contacts with a `public_0x` address.
Swap quotes use the template and do not require a router or a token pair.

On EIP-1559 chains the quote uses the next base fee from the latest block's fee
history. Low, medium and high tiers budget 1, 1.5 and 2 times that base fee,
respectively, plus the 10th, 50th or 90th percentile priority fee from that block.
For legacy blocks, the same multipliers apply to the node's suggested gas price.
The fee budget is gas limit times tier price, returned in wei and native units.
Pass `eth_usd` to convert an ETH budget to USD. Rollup L1 data fees are outside
the estimate.

Run this skill after [RPC Health Probe](../monitoring/rpc_health_probe.md)
and before [EVM Transaction Handler](evm_tx_handler.md).

## Usage Examples

### Gemini

```python
import google.genai as genai
from google.genai import types
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/gas_estimator")
skill = bundle["class"]()
client = genai.Client()
gemini_tool = SkillLoader.to_gemini_tool(bundle)
response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents="Estimate a medium-tier native transfer fee on Base using the gas template.",
    config=types.GenerateContentConfig(
        tools=[gemini_tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        print(result)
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
    messages=[{"role": "user", "content": "Estimate a medium-tier native transfer fee on Base using the gas template."}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result)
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
        {"role": "user", "content": "Estimate a medium-tier native transfer fee on Base using the gas template."},
    ],
    tools=tools,
)
msg = response.choices[0].message
if msg.tool_calls:
    args = json.loads(msg.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result)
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
        {"role": "user", "content": "Estimate a medium-tier native transfer fee on Base using the gas template."},
    ],
    tools=tools,
)
msg = response.choices[0].message
if msg.tool_calls:
    args = json.loads(msg.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result)
```

### Ollama

```python
import requests
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/gas_estimator")
skill = bundle["class"]()
quote = skill.execute(action="estimate", chain="base", operation="native_transfer")
response = requests.post(
    "http://localhost:11434/api/generate",
    json={"model": "llama3.2", "prompt": f"Summarize this gas preview: {quote}", "stream": False},
    timeout=60,
)
response.raise_for_status()
print(response.json()["response"])
```

<!-- skill-history:begin -->
## Skill history

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| TBD | Add read-only gas estimator ([#474](https://github.com/ARPAHLS/skillware/issues/474)). | 30 Nov 2026 | `0.1.0` | [@AkilLabs](https://github.com/AkilLabs) |
<!-- skill-history:end -->
