# Token OHLCV Feed

**ID**: `finance/token_ohlcv_feed`  
**Issuer**: [@latentloop712](https://github.com/latentloop712)
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.0` — 26 Dec 2026
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `ohlcv`, `candles`, `market_data`, `dex`, `crypto`, `normalization`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Fetch clean, uniform OHLCV candles for tokens, DEX pools, and CEX pairs, ready for downstream analysis.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Public HTTP APIs (GeckoTerminal, CoinGecko, Binance) behind a host allowlist. Offline mocked HTTP in CI.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[finance_token_ohlcv_feed]"`. See [Install extras](../../usage/install_extras.md).

[Skill Library](../README.md) · [Finance hub](README.md) · [Glossary](../../glossary.md) · [Testing](../../TESTING.md)

Normalized **OHLCV candle feed** for crypto tokens, DEX pools, and CEX spot pairs. Every source is converted to one schema: UTC ISO-8601 timestamps, decimal-string prices, ascending and deduplicated, with completeness metadata. **Acquisition and normalization only** - no indicators, signals, or predictions. No wallet keys, no trading.

## Capabilities

| Action | Description |
|--------|-------------|
| `fetch` | Return normalized candles for a token, pool, or CEX pair |
| `resolve_pool` | Rank the highest-liquidity DEX pools for a chain and token (GeckoTerminal) |

### Sources

| `source` | Input | Intervals | Volume | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `auto` (default) | `pair`, or `chain` + `token` / `pool_address` | per routed source | per routed source | `pair` goes to `binance`; on-chain input goes to `geckoterminal`. Mixing them fails closed. |
| `geckoterminal` | `chain` + `token` or `pool_address` | `1m` `5m` `15m` `1h` `4h` `1d` | yes | With `token`, the top-liquidity pool is used. |
| `coingecko` | `chain` + `token` | `4h` only | no (`v` is `null`) | Never chosen by `auto`. Other intervals return `unsupported_interval`. |
| `binance` | `pair` (e.g. `BTC/USDT`) | `1m` `5m` `15m` `1h` `4h` `1d` | yes (base asset) | The newest candle may still be forming. |

Chains map to GeckoTerminal networks and CoinGecko platforms through small explicit tables in `skill.py` (`ethereum`, `base`, `arbitrum`, `optimism`, `polygon`, `bsc`). Any other chain fails closed with `unsupported_chain`. Chain ids come from the operator EVM config; the skill makes no RPC calls.

## Environment

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `COINGECKO_API_KEY` | No | Raises CoinGecko rate limits for `source: coingecko`. Sent as a header, never in a URL, and redacted from errors. |
| `COINGECKO_API_PLAN` | No | `demo` (default) or `pro`; selects the CoinGecko host and header for the key. |

GeckoTerminal and Binance need no key. Keys are read with `self.credential(...)`. See [API keys for skills](../../usage/api_keys.md).

## Agent notes

- **`status: error`**: halt and report `error_code`. On `rate_limited`, back off; do not switch sources silently.
- **`complete: false`**: fewer candles than requested, gaps, or dropped rows. Say so before concluding anything.
- **`stale: true`**: the newest candle is more than 2 intervals old.
- **`gaps_detected`**: missing candle slots (no trades) within the returned window. Never filled or interpolated.
- **`dropped_rows`**: upstream rows discarded as invalid, including OHLC values that contradict each other (for example high below low) and out-of-range timestamps. Rows are never repaired.
- **Prices are strings**: keep them as decimal strings; tiny prices such as `0.0000001` never use scientific notation.
- **Chaining (host-side):** `resolve_pool` -> `fetch` -> downstream analysis such as `finance/technical_indicators` once available.

## Bundle layout

The skill lives in `skills/finance/token_ohlcv_feed/`. Roles: [Skill anatomy](../../introduction.md#skill-anatomy). **Contract** - `manifest.yaml`. **Assurance** - `test_skill.py` (mocked HTTP; no network in CI).

### Effect (`skill.py`)

Source adapters, the shared normalizer, host allowlist, and fail-closed error mapping. Requests use `allow_redirects=False` (any 3xx returns `unexpected_redirect`) and a bounded timeout (default 10s, max 30s).

### Directive (`instructions.md`)

When to use each source, how to read `complete` / `stale` / `gaps_detected` / `v: null`, and what to do on errors.

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).

Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].TokenOhlcvFeedSkill()` also works.

Sample user message: *Get the last 24 hourly candles for DEGEN on Base.*

```python
USER_MESSAGE = (
    "Fetch 24 hourly candles for token 0x4ed4E862860beD51a9570b96d89aF5E1B0Efefed "
    "on base. Use action fetch with chain base, token, interval 1h, limit 24."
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

bundle = SkillLoader.load_skill("finance/token_ohlcv_feed")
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
        print(result["status"], result.get("candles_count"))
```

### Claude

```python
import os

import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/token_ohlcv_feed")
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
        print(result["status"], result.get("candles_count"))
```

### OpenAI

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/token_ohlcv_feed")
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
    print(result["status"], result.get("candles_count"))
```

### DeepSeek

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/token_ohlcv_feed")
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
    print(result["status"], result.get("candles_count"))
```

### Ollama

```python
import json

from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/token_ohlcv_feed")
skill = bundle["class"]()
args = {
    "action": "fetch",
    "chain": "base",
    "token": "0x4ed4E862860beD51a9570b96d89aF5E1B0Efefed",
    "interval": "1h",
    "limit": 24,
}
result = skill.execute(args)
print(json.dumps(result, indent=2))
```

## Data Schema

```json
{
  "status": "ok",
  "source": "geckoterminal",
  "chain": "base",
  "chain_id": 8453,
  "pool_address": "0xc9034c3e7f58003e6ae0c8438e7c8f4598d5acaa",
  "pair": "DEGEN/WETH",
  "interval": "1h",
  "candles_count": 168,
  "complete": true,
  "stale": false,
  "gaps_detected": 0,
  "dropped_rows": 0,
  "candles": [
    {
      "t": "2026-12-10T10:00:00Z",
      "o": "0.0121",
      "h": "0.0129",
      "l": "0.0118",
      "c": "0.0126",
      "v": "8420000"
    }
  ]
}
```

Errors fail closed:

```json
{
  "status": "error",
  "error_code": "rate_limited",
  "error": "Upstream API returned HTTP 429; retry after backoff.",
  "source": "coingecko"
}
```

`error_code` is one of `invalid_params`, `unsupported_chain`, `invalid_address`, `unsupported_interval`, `rate_limited`, `unexpected_redirect`, `timeout`, `upstream_error`, `malformed_payload`, `not_found`, `internal_error`.

## Limitations

- Public, unauthenticated endpoints have their own rate limits; no retry or caching is built in.
- CoinGecko serves `4h` only, has no volume, and returns at most 180 candles (its `days` parameter only accepts discrete values, so the skill snaps to the smallest 4h bucket of 7, 14, or 30 days that covers `limit`).
- Binance may block some regions (HTTP 451); this surfaces as `upstream_error`.
- Out of scope: order-book depth, WebSockets, trade execution, indicators, ML predictions.
- No live HTTP in CI; assurance uses mocked responses.

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`finance/token_ohlcv_feed`](https://github.com/ARPAHLS/skillware/tree/main/skills/finance/token_ohlcv_feed)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| `TBD` | feat(finance): add token_ohlcv_feed v0.1 normalized OHLCV feed (#526) | 26 Dec 2026 | `0.1.0` | [@latentloop712](https://github.com/latentloop712) |
<!-- skill-history:end -->
