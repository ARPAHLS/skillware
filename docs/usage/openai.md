# Integration Guide: OpenAI (ChatGPT)

Skillware supports both OpenAI wire formats via the official `openai` Python SDK:

- **Chat Completions API (`client.chat.completions.create`):** `SkillLoader.to_openai_tool(bundle)` / `ctx.tools("openai")`
- **Responses API (`client.responses.create`):** `SkillLoader.to_openai_responses_tool(bundle)` / `ctx.tools("openai_responses")` (flat `{"type": "function", "name", "description", "parameters"}` schema; optional `strict=True`)

For agent credentials, set `OPENAI_API_KEY` (see [API keys for skills](api_keys.md) for local and CI setup). Skills that call external APIs during `execute()` may require additional variables documented on each skill page.

The same adapter also works with model hosts that accept the OpenAI `tools`
schema. See [OpenAI-compatible model hosts](openai_compatible.md) for provider
base URLs, credentials, and compatibility boundaries.

---

## Quick snippet

```python
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader
from openai import OpenAI

load_env_file()

bundle = SkillLoader.load_skill("finance/wallet_screening")
tool = SkillLoader.to_openai_tool(bundle)

client = OpenAI()
# Pass bundle["instructions"] as the system message when you start the chat.
```

For a compatible host, keep the same adapter and configure the client. For
example, Groq uses a different key and base URL:

```python
import os

client = OpenAI(
    api_key=os.environ["GROQ_API_KEY"],
    base_url="https://api.groq.com/openai/v1",
)
```

---

## How it works

### 1. Schema adaptation

`manifest.yaml` stores parameters as standard JSON Schema (`type`, `properties`, `required`). `to_openai_tool()` wraps them in OpenAI's tool shape:

```json
{
  "type": "function",
  "function": {
    "name": "...",
    "description": "...",
    "parameters": { }
  }
}
```

No type-case conversion is required (unlike Gemini).

For the **Responses API**, `to_openai_responses_tool()` emits the flat shape:

```json
{
  "type": "function",
  "name": "...",
  "description": "...",
  "parameters": { }
}
```

### 2. Function name sanitization

OpenAI function names must match `[a-zA-Z0-9_-]` and are limited to 64 characters. Manifest IDs with slashes are normalized automatically (public helper: `SkillLoader.tool_name(bundle)`):

| Manifest `name` | OpenAI `function.name` |
| :--- | :--- |
| `compliance/tos_evaluator` | `compliance_tos_evaluator` |
| `finance/wallet_screening` | `finance_wallet_screening` |

In single-skill loops, compare `tool_call.function.name` to `SkillLoader.tool_name(bundle)`. In multi-skill loops with [`SkillContext`](skill_context.md), pass `tool_call.function.name` (or Responses API `item.name`) straight into `ctx.execute(name, args)` — `SkillContext` auto-resolves sanitized names.

### 3. System message (Directive)

Pass `bundle["instructions"]` as the `system` role content (or equivalent in your orchestration layer). That teaches the model when and how to invoke the skill, not only what parameters exist.

### 4. Tool calling loop

OpenAI returns `tool_calls` on the assistant message. You execute `skill.execute(...)`, append the assistant message and a `tool` role message with the result, then call `chat.completions.create` again until the model responds without tools.

See `examples/openai_tos_evaluator.py` for a full loop with `compliance/tos_evaluator`.

---

## Complete example (manual loop)

```python
import json
import os

from openai import OpenAI

from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()

bundle = SkillLoader.load_skill("compliance/tos_evaluator")
skill = bundle["class"]()
# Or: SkillClass = bundle["module"].TOSEvaluatorSkill; skill = SkillClass()

openai_tool = SkillLoader.to_openai_tool(bundle)
tool_name = openai_tool["function"]["name"]

client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
messages = [
    {"role": "system", "content": bundle["instructions"]},
    {
        "role": "user",
        "content": "Check whether automated crawling is allowed for https://example.com/docs.",
    },
]

response = client.chat.completions.create(
    model="gpt-4o",
    messages=messages,
    tools=[openai_tool],
)

while response.choices[0].message.tool_calls:
    assistant_message = response.choices[0].message
    tool_call = assistant_message.tool_calls[0]

    if tool_call.function.name != tool_name:
        break

    args = json.loads(tool_call.function.arguments)
    result = skill.execute(args)

    messages.append(assistant_message)
    messages.append(
        {
            "role": "tool",
            "tool_call_id": tool_call.id,
            "content": json.dumps(result),
        }
    )

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=messages,
        tools=[openai_tool],
    )

print(response.choices[0].message.content)
```

---

## Prompt caching (Chat Completions & Responses API)

OpenAI caches identical leading prefixes automatically. Skillware guarantees cross-worker byte determinism across `ctx.tools("openai")` / `ctx.tools("openai_responses")` and provides `system_blocks()` + `prefix_fingerprint()` for progressive disclosure and multi-tenant routing:

```python
from skillware import SkillContext

ctx = SkillContext(categories=["compliance", "security"], mode="brief")
host_sys = "You are a bounded compliance agent."

# Deterministic prefix across workers; cache=True is a safe no-op on OpenAI
tools = ctx.tools("openai_responses", cache=True)
sys_msgs = ctx.system_blocks(
    host_sys,
    provider="openai_responses",
    unlocked_skills=[selected_tool_name],  # separate trailing system message; Block 0 stays warm
)

# Namespace prompt_cache_key per tenant using Skillware's native SHA-256 prefix fingerprint
fp = ctx.prefix_fingerprint(host_sys, provider="openai_responses")
cache_key = f"tenant-acme:{fp.split(':', 1)[1][:16]}"

# Pass prompt_cache_key=cache_key (and optional prompt_cache_retention="24h")
# to client.responses.create(...) or client.chat.completions.create(...)
```

See [SkillContext — Stateless prompt caching](skill_context.md#stateless-prompt-caching).

---

## Related documents

- [SkillContext reference](skill_context.md) (multi-skill sessions & auto-healing dispatch)
- [Azure OpenAI](azure_openai.md) (same `to_openai_tool()` adapter)
- [OpenAI-compatible model hosts](openai_compatible.md)
- [API keys for skills](api_keys.md)
- [Usage: DeepSeek](deepseek.md) (separate adapter)
- [Usage: Gemini](gemini.md)
- [Usage: Claude](claude.md)
- [Usage: Ollama](ollama.md) (separate prompt-based integration)
- [Skill library](../skills/README.md)
