# Using Ollama with Skillware

Skillware supports [Ollama](https://ollama.com/) in two modes:

1. **Native tool calling (recommended for modern models):** Ollama's `ollama.chat(..., tools=[...])` accepts the OpenAI Chat Completions tool schema directly. Use `ctx.tools("ollama")` or `SkillLoader.to_tool(bundle, "ollama")` (wired to `SkillLoader.to_openai_tool()`).
2. **Universal prompt mode (fallback for models without native tool calling):** Use `SkillLoader.to_prompt(bundle)` / `ctx.prompt` (backward-compatible aliases: `to_ollama_prompt()` / `ctx.ollama_prompt`) for older checkpoints, raw `llama.cpp`, or non-tool-calling local models.

## Prerequisites

1. **Install Ollama:** Follow the instructions at [ollama.com](https://ollama.com/) to install Ollama on your machine.
2. **Pull a Model:** Use a tool-capable local model such as `qwen3.5`, `llama3.1`, or `gemma3`.
   ```bash
   ollama pull qwen3.5
   ```
3. **Install Python Client:**
   ```bash
   pip install ollama
   ```

## Native tool calling (recommended)

Modern Ollama models support structured `tools=[...]` directly via `ctx.tools("ollama")` (or `SkillLoader.to_openai_tool(bundle)` for a single skill). Pass `tool_call.function.name` straight into `ctx.execute()` — `SkillContext` auto-resolves sanitized tool names:

```python
import json
import ollama
from skillware import SkillContext
from skillware.core.env import load_env_file

load_env_file()

ctx = SkillContext(
    skills=["finance/wallet_screening", "optimization/prompt_rewriter"],
    mode="brief",
)
messages = [
    {"role": "system", "content": ctx.merge_system("You are a local security assistant.")},
    {"role": "user", "content": "Screen wallet 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045."},
]

response = ollama.chat(
    model="qwen3.5",
    messages=messages,
    tools=ctx.tools("ollama"),
)

for call in response.message.tool_calls or []:
    result = ctx.execute(call.function.name, dict(call.function.arguments))
    messages.append(response.message)
    messages.append({"role": "tool", "content": json.dumps(result)})
```

## Prompt-mode fallback (models without native tool calling)

For models or local servers without structured `tools=[...]` support, use `SkillLoader.to_prompt(bundle)` (alias: `to_ollama_prompt()`).

````python
import json
import re
import ollama
from skillware.core.loader import SkillLoader
from skillware.core.env import load_env_file

load_env_file()

SKILL_PATH = "finance/wallet_screening"
skill_bundle = SkillLoader.load_skill(SKILL_PATH)
wallet_skill = skill_bundle["class"]()

tool_description = SkillLoader.to_prompt(skill_bundle)

system_prompt = f"""You have access to specialized tools.
To use a tool, output a JSON code block in this format:
```json
{{
  "tool": "the_tool_name",
  "arguments": {{
    "param_name": "value"
  }}
}}
```
Wait for the system to return the result of the tool before proceeding.

Available skills:
{tool_description}
Instructions: {skill_bundle.get('instructions', '')}
"""

messages = [
    {"role": "system", "content": system_prompt},
    {"role": "user", "content": "Please screen this ethereum wallet: 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"},
]

model_name = "gemma3"
response = ollama.chat(model=model_name, messages=messages)
message_content = response.get("message", {}).get("content", "")

tool_match = re.search(r"```json\s*({.*?})\s*```", message_content, re.DOTALL)
if tool_match:
    tool_call = json.loads(tool_match.group(1))
    fn_name = tool_call.get("tool")
    fn_args = tool_call.get("arguments", {})

    if fn_name in {skill_bundle["manifest"]["name"], SkillLoader.tool_name(skill_bundle)}:
        api_result = wallet_skill.execute(fn_args)
        messages.append({"role": "assistant", "content": message_content})
        messages.append({
            "role": "user",
            "content": f"SYSTEM RESPONSE (Result from {fn_name}):\n```json\n{json.dumps(api_result)}\n```\nPlease continue.",
        })
        final_resp = ollama.chat(model=model_name, messages=messages)
        print(final_resp.get("message", {}).get("content", ""))
````

## Multiple skills (SkillContext)

For more than one tool, use [`SkillContext`](skill_context.md):

| Mode | Single skill | Multi-skill (`SkillContext`) |
| :--- | :--- | :--- |
| **Native tools** | `SkillLoader.to_tool(bundle, "ollama")` / `to_openai_tool(bundle)` | `ctx.tools("ollama")` |
| **Prompt fallback** | `SkillLoader.to_prompt(bundle)` (alias: `to_ollama_prompt()`) | `ctx.prompt` (alias: `ctx.ollama_prompt`) |
| **Dispatch** | `skill.execute(args)` | `ctx.execute(tool_name_or_id, args)` |

<<<<<<< HEAD
See [SkillContext reference](skill_context.md) and [Skill chaining](skill_chaining.md). Runnable prompt-mode reference: [`examples/ollama_skills_test.py`](../../examples/ollama_skills_test.py).
=======
ctx = SkillContext(
    skills=[
        "finance/wallet_screening",
        "optimization/prompt_compressor",
    ],
    mode="brief",  # one-line registry summary in system; full Directive on prepare/execute
)
system_prompt = header + ctx.ollama_prompt  # brief block + JSON tool blocks per skill
>>>>>>> 02c96e0 (#436 git rename prompt_rewriter to prompt_compressor)

**Local KV-cache prefix reuse:** `SkillContext` emits canonical, cross-worker deterministic `ctx.tools("ollama", cache=True)` and `ctx.prompt` outputs, and `ctx.system_blocks(host_sys, provider="ollama", unlocked_skills=[...])` keeps the Turn 1 system prefix untouched on Turn 2 so Ollama's KV-cache reuses the prefill instead of recomputing it. See [SkillContext — Stateless prompt caching](skill_context.md#stateless-prompt-caching).
