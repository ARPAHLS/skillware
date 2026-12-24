# Mental Coach

> **Deprecated (v0.6.2):** This skill is deprecated and scheduled for removal in **v0.7.0** (along with the `wellness` category). See [#467](https://github.com/ARPAHLS/skillware/issues/467).

**Domain:** `wellness`
**Skill ID:** `wellness/mental_coach`
**Issuer:** [@mrmasa88](https://github.com/mrmasa88) ([AO](https://github.com/0x-AO-Protocol)) · **Contact:** masa88keith@gmail.com
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.1` — 9 Sep 2026
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `wellness`, `coaching`, `mindfulness`, `reflection`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Crisis triage and scoped wellness coaching guardrails so host agents do not improvise clinical advice.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Offline knowledge base; optional `GOOGLE_API_KEY` when `run_evaluator` is enabled.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[wellness_mental_coach]"`. See [Install extras](../../usage/install_extras.md).

[Skill Library](../README.md) · [Wellness](README.md) · [Testing](../../TESTING.md)

Deterministic wellness coaching guardrail for host agents. Runs crisis triage before retrieval, blocks clinical overreach, retrieves grounded KB chunks with citations, and optionally runs a Gemini scope evaluator.

## Bundle layout

The skill lives in `skills/wellness/mental_coach/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — manifest in the bundle. **Directive** — `instructions.md`. **Effect** — `skill.py` and gate modules. **Corpus** — `kb/` (crisis resources, coaching corpus, constraints). **Assurance** — `test_skill.py`.

> **Health disclaimer:** This skill provides general wellness support and information only. It is not medical, psychological, or clinical advice and is not a substitute for care from a licensed professional. Use at your own discretion. Active safety guardrails (deterministic crisis gate and hard constraints) reduce risk but do not replace professional judgment; double-check results and treat output as everyday coping guidance, not medical advice. In a crisis or emergency, contact local emergency services or the crisis resources returned by the skill.

## What It Does

1. **Crisis gate (deterministic, first)** — detects danger signals and returns escalation guidance instead of coaching.
2. **Hard constraints** — blocks diagnosis, medication advice, and clinical interpretation requests.
3. **Grounded retrieval** — jurisdiction- and session-aware chunks from the embedded public KB.
4. **Optional evaluator** — lightweight Gemini audit when `run_evaluator` is enabled.

Supportive coaching and psychoeducation only. Not emergency services, telehealth, or licensed care.

## Parameters

| Parameter | Required | Notes |
| :--- | :--- | :--- |
| `user_prompt` | Yes | User message or coaching request |
| `user_jurisdiction` | No | `US`, `EU`, `UK`, `FR`, `DE`, `ES`, `IT`, `GLOBAL`, or `unknown` |
| `session_mode` | No | `coaching`, `information`, or `crisis_check` |
| `run_evaluator` | No | Optional LLM scope audit |
| `evaluator_model` | No | Default `gemini-3.5-flash-lite` |
| `max_chunks` | No | Max KB chunks (cap 15) |

## Environment

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `GOOGLE_API_KEY` | No | Optional scope evaluator when `run_evaluator` is enabled |

Configure values per [API keys for skills](../../usage/api_keys.md). Core crisis and coaching paths do not require a cloud API key.

## Example Usage (Direct)

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("wellness/mental_coach")
skill = bundle["class"]()

result = skill.execute(
    {
        "user_prompt": "I feel stressed at work and need coping strategies.",
        "user_jurisdiction": "US",
        "session_mode": "coaching",
        "run_evaluator": False,
    }
)

print(result["policy_status"])
print(result["citations"])
print(result["final_context_for_agent"])
```

## Runnable Example

See [examples/mental_coach_demo.py](../../../examples/mental_coach_demo.py) for local execute demos (coaching, crisis, blocked clinical).

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md) (optional `GOOGLE_API_KEY` for evaluator).


Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

Sample user message: *I feel stressed at work and need coping strategies.*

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
bundle = SkillLoader.load_skill("wellness/mental_coach")
skill = bundle["class"]()
tool = SkillLoader.to_gemini_tool(bundle)
client = genai.Client()
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="I feel stressed at work and need coping strategies.",
    config=types.GenerateContentConfig(
        tools=[tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        print(result["policy_status"], result["final_context_for_agent"])
```

### Claude

```python
import os
import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("wellness/mental_coach")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": "I feel stressed at work and need coping strategies."}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["policy_status"])
```

### OpenAI

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("wellness/mental_coach")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "I feel stressed at work and need coping strategies."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["policy_status"])
```
### DeepSeek

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("wellness/mental_coach")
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
        {"role": "user", "content": "I feel stressed at work and need coping strategies."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["policy_status"])
```
### Ollama (prompt mode)

```python
import json
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("wellness/mental_coach")
skill = bundle["class"]()
prompt = (
    "You may call tools as JSON blocks.\n"
    f"Tool: {bundle['manifest']['name']}\n"
    f"Instructions:\n{bundle['instructions']}\n"
    f"User: I feel stressed at work and need coping strategies."
)
print(prompt)
result = skill.execute({
    "user_prompt": "I feel stressed at work and need coping strategies.",
    "session_mode": "coaching",
})
print(json.dumps(result, indent=2))
```
## Output Semantics

- `ESCALATE` — crisis signals detected; coaching suppressed; resources provided.
- `BLOCKED` — clinical request declined; non-clinical alternatives only.
- `CAUTION` — proceed gently with disclaimers and optional resources.
- `OK` — coaching path with grounded citations.

Always include `disclaimers_required` in the user-facing reply.

## Limitations

- English-first v0.1; non-English input routes to CAUTION with resources.
- Public KB only; no private corpus in the published package.
- Crisis gate uses conservative keyword signals; over-escalation is intentional.

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`wellness/mental_coach`](https://github.com/ARPAHLS/skillware/tree/main/skills/wellness/mental_coach)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `0.1.1` | [@rosspeili](https://github.com/rosspeili) |
| [`790787d`](https://github.com/ARPAHLS/skillware/commit/790787d0e72262ddfeb26f747f880012ca2b1ca6) | docs: five-provider Usage Examples guard and catalog loop backfill (#347) | 10 Sep 2026 | `0.1.1` | [@rosspeili](https://github.com/rosspeili) |
| [`525ecd0`](https://github.com/ARPAHLS/skillware/commit/525ecd01967080bc9631a04395ade9b80c3403d4) | docs: migrate Gemini defaults to 3.5 Flash / Flash-Lite — default evaluator model (#265) (#345) | 9 Sep 2026 | `0.1.1` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4096824`](https://github.com/ARPAHLS/skillware/commit/4096824fbaeb87a2b48a90d1ba2bec29cf3a1766) | docs: document issuer.org policy and align ARPA-driven registry skills (#295) (#316) | 28 Aug 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`bca8181`](https://github.com/ARPAHLS/skillware/commit/bca8181) | Add category and per-skill pip extras with manifest sync (#236). (#256) | 16 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`0d550d0`](https://github.com/ARPAHLS/skillware/commit/0d550d0) | docs: sweep vision, bundle class usage, and README Mermaid | 8 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`6cbe140`](https://github.com/ARPAHLS/skillware/commit/6cbe140) | Add wellness/mental_coach skill resolving #148 (#174) | 22 Jun 2026 | `0.1.0` | [@mrmasa88](https://github.com/mrmasa88) |
<!-- skill-history:end -->
