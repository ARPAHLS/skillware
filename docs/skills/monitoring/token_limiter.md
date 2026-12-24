# Token Limiter

**Domain:** `monitoring`
**Skill ID:** `monitoring/token_limiter`
**Issuer:** [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `1.0.1` — 23 Dec 2026
- **Tier**: `core`
- **Shape**: `middleware`
- **Target**: `software`
- **Tags**: `rate_limit`, `token_bucket`, `cost_control`, `quota`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Enforce a token budget on long-running agent loops (`CONTINUE`, `WARN`, `FORCE_TERMINATE`).
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Offline. No API keys.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[monitoring_token_limiter]"`. See [Install extras](../../usage/install_extras.md).
[Skill Library](../README.md) · [Monitoring](README.md) · [Testing](../../TESTING.md)

A deterministic **token budget gate** for autonomous agent loops. After each model turn, the host passes cumulative token usage; the skill returns `CONTINUE`, `WARN`, or `FORCE_TERMINATE`. The host loop must stop when the action is `FORCE_TERMINATE`.

This skill does **not** kill processes, cancel provider sessions, or call billing APIs. It returns a structured decision the orchestrator acts on.

> **Skill chains:** Often a second step after `security/prompt_injection_firewall` (see **`scan_then_gate`** in [Skill chaining](../../usage/skill_chaining.md)).

> **Budget disclaimer:** This skill provides an operational budget signal only. It is not billing authority, financial advice, or a guarantee that spend is within budget. A `CONTINUE` result does not approve further spend; the host loop must track token usage from your provider or tokenizer and act on `FORCE_TERMINATE`. Cost estimates use bundled list prices and may differ from invoices.

## Capabilities

- **Hard token ceiling**: Terminates (signals termination) when cumulative tokens reach `max_allowed_tokens`.
- **Soft warning threshold**: Default 80% utilization returns `WARN` before the hard limit.
- **Indicative cost estimates**: Optional `model_id` maps to bundled list prices in `data/model_pricing.json`.
- **Idempotent retries**: Optional `turn_id` caches the decision for the same turn metrics.
- **ROI scaffold (v2)**: Accepts `roi_value_usd`, `expected_outcome`, and `outcome_delivered` for future outcome-aware gates. **Not enforced in v1.**

## Bundle layout

The skill lives in `skills/monitoring/token_limiter/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — see Manifest Details above. **Assurance** — `test_skill.py` in the bundle.

### Effect (`skill.py` + `budget.py`)

Pure Python evaluation. Loads pricing data at init, tracks an in-memory turn cache for idempotent retries, and returns JSON-serializable payloads. No network calls.

| action | Purpose |
|--------|---------|
| `check` (default) | Evaluate cumulative token usage against limits |
| `reset` | Clear cached turn results for a `task_id` |

### Directive (`instructions.md`)

Tells the host agent when to call the tool, that cumulative counts are required, and that `FORCE_TERMINATE` means stop the loop immediately.

## Integration Guide

### Environment

No skill-specific environment variables. The host loop supplies token counts from provider usage metadata.

Configure agent keys per [API keys for skills](../../usage/api_keys.md) when running provider loop examples.

## Cost metrics

Indicative USD rates live in `skills/monitoring/token_limiter/data/model_pricing.json`. They are **not** invoice-grade. Refresh the file when public list prices change.

| Model ID | Input USD / 1M | Output USD / 1M |
| :--- | ---: | ---: |
| `gpt-4o` | 2.50 | 10.00 |
| `gpt-4o-mini` | 0.15 | 0.60 |
| `claude-3-5-sonnet-latest` | 3.00 | 15.00 |
| `claude-haiku-4-5-20251001` | 0.80 | 4.00 |
| `gemini-4-neon` | 3.00 | 15.00 |
| `gemini-helium` | 1.50 | 7.50 |
| `gemini-3.5-flash-lite` | 0.30 | 2.50 |
| `gemini-3.5-flash` (deprecated) | 1.50 | 9.00 |
| `deepseek-chat` | 0.27 | 1.10 |
| Unknown models | Fallback blended 5.00 USD / 1M | |

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md). No skill-specific API keys.


Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

Sample user message: *Check whether task `scrape_amazon_listings_101` should continue; it has used 125000 tokens with a 100000 limit.*

### Runnable examples

| Script | Provider | Env vars |
| :--- | :--- | :--- |
| [`token_limiter_loop.py`](../../../examples/token_limiter_loop.py) | Local execute | None |
| [`gemini_token_limiter.py`](../../../examples/gemini_token_limiter.py) | Gemini | Optional `GOOGLE_API_KEY` for Phase 2 |
| [`claude_token_limiter.py`](../../../examples/claude_token_limiter.py) | Claude | Optional `ANTHROPIC_API_KEY` for Phase 2 |

Phase 1 in the provider scripts runs the deterministic local loop without API keys. Phase 2 calls the live model when the provider key is set.

See [examples/README.md](../../../examples/README.md) and [Agent loops](../../usage/agent_loops.md).

### Direct execute

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("monitoring/token_limiter")
skill = bundle["class"]()
result = skill.execute({
    "task_id": "scrape_amazon_listings_101",
    "current_token_count": 125_000,
    "max_allowed_tokens": 100_000,
    "model_id": "gpt-4o",
})
# result["action"] == "FORCE_TERMINATE"
print(result["reason"])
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
bundle = SkillLoader.load_skill("monitoring/token_limiter")
skill = bundle["class"]()
client = genai.Client()
gemini_tool = SkillLoader.to_gemini_tool(bundle)
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents=(
        "Check task scrape_amazon_listings_101: 125000 tokens used, limit 100000."
    ),
    config=types.GenerateContentConfig(
        tools=[gemini_tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        print(result["action"], result["reason"])
```

### Claude

```python
import os
import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("monitoring/token_limiter")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{
        "role": "user",
        "content": (
            "Check task scrape_amazon_listings_101: 125000 tokens used, limit 100000."
        ),
    }],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["action"], result["reason"])
```

### OpenAI

```python
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("monitoring/token_limiter")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {
            "role": "user",
            "content": (
                "Check task scrape_amazon_listings_101: 125000 tokens used, limit 100000."
            ),
        },
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    import json
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["action"], result["reason"])
```

### DeepSeek

```python
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("monitoring/token_limiter")
skill = bundle["class"]()
client = OpenAI(
    api_key=os.environ.get("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com",
)
tool = SkillLoader.to_deepseek_tool(bundle)
response = client.chat.completions.create(
    model="deepseek-chat",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {
            "role": "user",
            "content": (
                "Check task scrape_amazon_listings_101: 125000 tokens used, limit 100000."
            ),
        },
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    import json
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["action"], result["reason"])
```

### Ollama (prompt mode)

```python
import json
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("monitoring/token_limiter")
skill = bundle["class"]()
prompt = (
    "You may call tools as JSON blocks.\n"
    f"Tool: {bundle['manifest']['name']}\n"
    f"Instructions:\n{bundle['instructions']}\n"
    "User: Check task scrape_amazon_listings_101 with 125000 tokens and limit 100000."
)
print(prompt)
# When the model emits JSON tool args, pass them to execute:
result = skill.execute({
    "task_id": "scrape_amazon_listings_101",
    "current_token_count": 125_000,
    "max_allowed_tokens": 100_000,
})
print(json.dumps(result, indent=2))
```

## Limitations

- **Provider-agnostic integration**: Works with any agent loop (local Ollama, cloud APIs, custom orchestrators) as long as the host passes cumulative `current_token_count`; the skill does not read provider usage APIs.
- **Not billing authority**: Budget decisions are heuristic signals based on counts you supply and optional indicative pricing. They do not replace provider dashboards, invoices, or finance controls.
- Cost figures are estimates from bundled list prices, not billing records.
- ROI fields are scaffold-only in v1; only token limits trigger `FORCE_TERMINATE`.
- Turn cache is in-memory per skill instance; restart the process to clear all cache.

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`monitoring/token_limiter`](https://github.com/ARPAHLS/skillware/tree/main/skills/monitoring/token_limiter)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| `TBD` | Bundle `gemini-4-neon` and `gemini-helium` prices and read `GEMINI_MODEL` in the usage example ([#530](https://github.com/ARPAHLS/skillware/issues/530)) | 23 Dec 2026 | `1.0.1` | [@abhishek-pandey7](https://github.com/abhishek-pandey7) |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`525ecd0`](https://github.com/ARPAHLS/skillware/commit/525ecd01967080bc9631a04395ade9b80c3403d4) | docs: migrate Gemini defaults to 3.5 Flash / Flash-Lite — `model_pricing.json` (#265) (#345) | 9 Sep 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`bca8181`](https://github.com/ARPAHLS/skillware/commit/bca8181) | Add category and per-skill pip extras with manifest sync (#236). (#256) | 16 Jul 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4814478`](https://github.com/ARPAHLS/skillware/commit/4814478) | Fix: to_gemini_tool to return types.Tool object. Fixes #223 (#229) | 10 Jul 2026 | `1.0.0` | [@Areen-09](https://github.com/Areen-09) |
| [`0d550d0`](https://github.com/ARPAHLS/skillware/commit/0d550d0) | docs: sweep vision, bundle class usage, and README Mermaid | 8 Jul 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
| [`f959510`](https://github.com/ARPAHLS/skillware/commit/f959510) | feat(monitoring): add token_limiter skill for agent loop budgets (#207) | 30 Jun 2026 | `1.0.0` | [@rosspeili](https://github.com/rosspeili) |
<!-- skill-history:end -->

## Enterprise disclaimer

This skill is provided for demonstration and integration purposes. It is intended as a starting point that you can adapt to your own budgets, token accounting, and operational requirements. For an enterprise-grade version of this skill with dedicated support, SLAs, and customization, contact skills@arpacorp.net.
