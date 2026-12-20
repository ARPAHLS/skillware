# Integration Guide: Anthropic Claude

Skillware integrates with Anthropic Claude via the `anthropic` Python SDK. Catalog snippets and Haiku-oriented examples default to **`claude-haiku-4-5-20251001`**; override with `ANTHROPIC_MODEL` when needed. Sonnet or Opus IDs remain valid for heavier agent loops.

## ⚡ Quick Snippet

```python
import os
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader
import anthropic

load_env_file()
client = anthropic.Anthropic()
skill = SkillLoader.load_skill("finance/wallet_screening")

# Convert to Claude Format
claude_tool = SkillLoader.to_claude_tool(skill)

message = client.messages.create(
    model=os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001"),
    max_tokens=1024,
    system=skill['instructions'],  # Directive
    tools=[claude_tool],           # Interface
    messages=[
        {"role": "user", "content": "Check wallet 0x123..."}
    ]
)
```

## 🔍 How It Works

Claude uses a specific JSON structure for tools:
```json
{
  "name": "my_function",
  "description": "...",
  "input_schema": { ... }
}
```

### 1. Schema Adaptation
Skillware's `manifest.yaml` uses standard JSON Schema for `parameters`.
`SkillLoader.to_claude_tool()` maps `manifest['parameters']` directly to `input_schema`, wrapping it in the correct dictionary structure that the Anthropic API expects.

### 2. System Prompt Engineering
Claude excels at following complex instructions. Pass `instructions.md` (**Directive**) directly to the `system` parameter of `messages.create()` so the model knows when and how to invoke the skill—not to replace the host agent's persona.

## 🛠️ Handling Tool Use

Claude stops generating when it wants to call a tool. You must execute and reply.

```python
if message.stop_reason == "tool_use":
    tool_use = next(b for b in message.content if b.type == "tool_use")

    # 1. Execute
    print(f"Calling {tool_use.name}...")
    result = my_skill.execute(tool_use.input)

    # 2. Reply with Result
    response = client.messages.create(
        model=os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001"),
        max_tokens=1024,
        system=skill['instructions'],
        tools=[claude_tool],
        messages=[
            {"role": "user", "content": "..."},
            {"role": "assistant", "content": message.content},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_use.id,
                        "content": str(result)
                    }
                ]
            }
        ]
    )
```

**Multi-turn loops:** After tool results, call the model again without a new user message when the model may chain further tool calls. Only append a user turn when the skill returns `needs_input` and you need disambiguation from the end user.

**Multi-skill hosts:** Use [`SkillContext`](skill_context.md) with `ctx.tools("claude")` and pass `tool_use.name` directly into `ctx.execute(tool_use.name, tool_use.input)` — sanitized tool names auto-resolve. For single-skill matching, use `SkillLoader.tool_name(bundle)`.

## Prompt caching

Skillware exposes stateless, opt-in Anthropic prompt-caching helpers while leaving TTL policy and `messages` breakpoints to your host loop:

```python
# Single-skill loop (2 breakpoints total: tool + system)
claude_tool = SkillLoader.to_claude_tool(skill, cache=True)
claude_system = SkillLoader.to_claude_system(skill, system="Host prompt.", cache=True)

# Multi-skill SkillContext (1 breakpoint on tools[-1] + 1 breakpoint on Block 0)
tools = ctx.tools("claude", cache=True, cache_ttl="1h")
system_blocks = ctx.system_blocks(
    "Host prompt.",
    provider="claude",
    cache=True,
    cache_ttl="1h",
    unlocked_skills=[selected_tool_name],  # appended in Block 1; Block 0 stays cached
)
```

- Placing `cache_control` only on `tools[-1]` consumes **1** of Anthropic's 4 allowed breakpoints regardless of how many skills are loaded, leaving breakpoints free for `system` and `messages`.
- If you mix TTLs in one request (`1h` vs `5m`), place longer-TTL blocks before shorter-TTL blocks. Passing `cache_ttl` with `cache=False` raises `ValueError`.
- See [SkillContext — Stateless prompt caching](skill_context.md#stateless-prompt-caching) and [`examples/claude_pdf_form_filler.py`](../../examples/claude_pdf_form_filler.py).
