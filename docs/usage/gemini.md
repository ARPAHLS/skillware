# Integration Guide: Google Gemini

Skillware provides first-class support for Google's Gemini models via the `google-genai` SDK.

## Install

```bash
pip install "skillware[gemini]"
```

This installs the [`google-genai`](https://pypi.org/project/google-genai/) package. Set `GOOGLE_API_KEY` in your environment or `.env` file before running Gemini examples.

## ⚡ Quick Snippet

```python
import os
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader
import google.genai as genai
from google.genai import types

load_env_file()
# Swap models in one place (env var or default). Full list: https://aistudio.google.com/docs/models
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-helium")

# Load & Convert
skill = SkillLoader.load_skill("finance/wallet_screening")
skill_instance = skill["class"](
    config={"ETHERSCAN_API_KEY": os.environ.get("ETHERSCAN_API_KEY")}
)
# Or: skill_instance = skill["module"].WalletScreeningSkill(config={...})
tool = SkillLoader.to_gemini_tool(skill)

# Initialize the google-genai client
client = genai.Client()

response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Screen wallet 0xd8dA... for risks.",
    config=types.GenerateContentConfig(
        tools=[tool],
        system_instruction=skill["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill_instance.execute(dict(part.function_call.args))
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
                system_instruction=skill["instructions"],
            ),
        )
        print(follow_up.text)
    else:
        print(part.text)
```

## Swapping Gemini models

Every Gemini example and snippet reads its model from one variable, `GEMINI_MODEL`, so you can try another model without touching the tool loop. Set it in your shell or in `.env`:

```bash
GEMINI_MODEL=gemini-4-neon python examples/gemini_wallet_check.py
```

The defaults follow the kind of work:

| Model ID | Good for | Default in |
| :--- | :--- | :--- |
| `gemini-4-neon` | Complex reasoning, multi-turn and high-stakes analysis | Wallet screening, UK Companies House, PDF form filling, EVM transactions, deepfake checks |
| `gemini-helium` | Fast, balanced tool calling and data work | Gmail, issue resolver, novelty extraction, synthetic data, most catalog snippets |
| `gemini-3.5-flash-lite` | Cheap, high-volume checks | ToS evaluator, token limiter, MiCA, mental coach evaluator |

Current IDs, tiers and prices are on the [Gemini API Model Cards](https://aistudio.google.com/docs/models). `gemini-3.5-flash` and the `gemini-2.5-*` models are deprecated, and Google routes their requests to other models.

## 🔍 How It Works

Gemini uses `FunctionDeclaration` objects (defined in Protobuf) to describe tools to the model.

### 1. Type Conversion
The `manifest.yaml` uses standard JSON Schema types (lowercase `string`, `object`).
Gemini requires Protobuf types (uppercase `STRING`, `OBJECT`).

`SkillLoader.to_gemini_tool()` handles this conversion automatically. It recursively walks your parameter schema, sanitizes the tool name, and returns a ready-to-use `types.Tool` object compatible with Gemini's backend.

### 2. Context Injection
Gemini 3.5+ supports `system_instruction`. Pass `instructions.md` (**Directive**) there so the model knows when and how to use the tool.

Without `system_instruction`, the model knows it *has* a tool but lacks the skill's invocation guidance. Injecting `instructions.md` supplies that **Directive** layer for the session.

### 3. Function Calling Loop
The `google-genai` SDK returns model parts that can include `function_call` requests.
In a manual Skillware loop, execute the matching local skill with `skill.execute(dict(part.function_call.args))`, then send a `function_response` back to Gemini so the model can produce the final answer.
If you use an automatic-calling helper in your own app, keep the same boundary: Skillware executes locally, and the tool result is returned to the model before you show a final response.

**Canonical Dispatch**: When matching the requested `function_call.name` against your skill in a single-skill loop, compare against `SkillLoader.tool_name(bundle)` (or `tool.function_declarations[0].name`). In multi-skill loops using [`SkillContext`](skill_context.md), pass `part.function_call.name` straight into `ctx.execute(part.function_call.name, args)` — `SkillContext` auto-resolves sanitized names to canonical registry IDs.

## 🛠️ Advanced: Manual Execution Loop

If you need granular control (e.g., to sanitize inputs or show progress bars), use the manual loop:

```python
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Scan wallet 0xd8dA... for risks.",
    config=types.GenerateContentConfig(
        tools=[tool],
        system_instruction=skill["instructions"],
    ),
)

for part in response.candidates[0].content.parts:
    if fn := part.function_call:
        print(f"Model wants to call {fn.name} with {fn.args}")

        # 1. Run Effect
        result = skill_instance.execute(dict(fn.args))

        # 2. Send Result
        follow_up = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[
                "Use this tool result to answer the original request.",
                {"function_response": {"name": fn.name, "response": {"result": result}}},
            ],
            config=types.GenerateContentConfig(
                tools=[tool],
                system_instruction=skill["instructions"],
            ),
        )
```

## 🔗 Skill Chaining (Middleware)

Skillware's modular design allows treating skills as deterministic offline logic blocks. For example, you can seamlessly chain the **Prompt Token Rewriter** to optimize context before hitting the LLM:

```python
# Load the middleware skill
rewriter = SkillLoader.load_skill("optimization/prompt_rewriter")
sys_prompt = "You are a very helpful assistant serving a bank..."

# Use python logic offline before starting the chat session
optimized_ctx_result = rewriter["class"]().execute({
    "raw_text": sys_prompt,
    "compression_aggression": "high"
})
# Or: rewriter["module"].PromptRewriter().execute({...})

response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Summarize the optimized context.",
    config=types.GenerateContentConfig(
        system_instruction=optimized_ctx_result["compressed_text"],
    ),
)
```

## Prompt caching (Implicit & Explicit)

- **Implicit Caching (zero-config):** Gemini automatically caches identical leading prefixes. `SkillContext` emits canonical, cross-worker deterministic tool schemas (`ctx.tools("gemini", cache=True)` is a safe no-op) and progressive-disclosure-safe system blocks (`ctx.system_blocks(host_sys, provider="gemini", unlocked_skills=[...])`) so Turn 1's prefix stays warm on Turn 2..N.
- **Explicit Context Caching (`google-genai`):** For guaranteed TTL retention on large static toolsets, pass `ctx.tools("gemini")` and `ctx.merge_system(host_sys)` into `client.caches.create(...)`:

```python
from google.genai import types
from skillware import SkillContext

ctx = SkillContext(categories=["finance", "compliance"], mode="brief")
cache = client.caches.create(
    model=GEMINI_MODEL,
    config=types.CreateCachedContentConfig(
        tools=ctx.tools("gemini"),
        system_instruction=ctx.merge_system("You are a bounded compliance agent."),
        ttl="3600s",
    ),
)
# Reference cached_content=cache.name in subsequent GenerateContentConfig calls
```

See [SkillContext — Stateless prompt caching](skill_context.md#stateless-prompt-caching).

## Related documents

- [SkillContext reference](skill_context.md) (multi-skill sessions & auto-healing dispatch)
- [Gmail Handler](../skills/office/gmail_handler.md) — dedicated agent mailbox; interactive minimal loop: [`examples/gemini_gmail_minimal.py`](../../examples/gemini_gmail_minimal.py) (README quick start)
- [Vertex AI (Gemini)](vertex.md) (same `to_gemini_tool()` adapter)
- [Enterprise cloud overview](enterprise_cloud.md)
- [Agent loops](agent_loops.md)
- [Install extras](install_extras.md)
