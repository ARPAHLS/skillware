# Skill Advisor Skill

**Domain:** `dev_tools`
**Skill ID:** `dev_tools/skill_advisor`
**Issuer:** [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.0` — 23 Dec 2026
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `agent`, `routing`, `discovery`, `matcher`, `tool_rag`, `meta`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Discover, verify readiness, and route single or multi-step user intents to local Skillware skills and chains offline.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, Bedrock, and MCP-compatible host loops.
**Runtime:** Offline, zero external dependencies, no API keys required.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[dev_tools_skill_advisor]"`. See [Install extras](../../usage/install_extras.md).
[Skill Library](../README.md) · [Dev Tools](README.md) · [Testing](../../TESTING.md)

A deterministic, offline registry router that lets lightweight subagents and host orchestrators discover the right Skillware skills or multi-step chains at runtime without pre-loading every tool definition into the prompt.

`dev_tools/skill_advisor` wraps Skillware's native [`SkillMatcher`](../../../skillware/core/matcher.py), root discovery, and merged `chains:` configuration into an atomic tool. Given a single intent or a compound multi-step goal, it returns ranked candidates with confidence scores, operational readiness (environment variables and installed Python packages), Manifest v2 taxonomy safety advisories, matching named YAML chains, and a ready-to-mount `skill_context_spec` that a host can pass directly into `SkillContext(skills=...)`.

The skill runs strictly read-only and offline: it makes no network calls, executes no other skills, never exposes environment variable values, and excludes itself from `recommend` and `plan_chain` to prevent self-recursion loops.

## Capabilities

- **Single-intent matching (`recommend`)**: Scores local skills against natural-language goals with optional `category`, `ready_only`, `shape`, `tier`, `target`, `tag`, `min_confidence` (default `30`), and `include_deprecated` filters.
- **Multi-step goal routing (`plan_chain`)**: Decomposes compound natural-language goals (or evaluates an explicit `steps` array), maps each step to its best skill, deduplicates in execution order, surfaces matching pre-configured YAML chains (`matching_named_chains`), and emits a unified `skill_context_spec`.
- **Deep schema inspection (`inspect_skill`)**: Returns full actions, parameter definitions, required and optional environment variable names, package requirements, constitution summary, and linked examples. Accepts canonical IDs (`dev_tools/issue_resolver`) or sanitized tool names (`dev_tools_issue_resolver`), and permits self-inspection.
- **Category browsing (`list_categories`)**: Summarizes available categories, skill counts, and ready counts with optional taxonomy filters.
- **Registry diagnostics (`service_health`)**: Reports discovered skill roots, indexed skill totals, missing env/package counts, deprecated skill counts, named chains, and shadow conflicts.
- **Zero secret leakage**: Probes required environment variables by presence only (compatible with `SecretProvider`), reporting only missing variable names and `pip install "skillware[...]"` extra hints.
- **Safety and abstain guards**: Abstains cleanly (`abstained: true`, `matches: []`) when no candidate meets `min_confidence`; surfaces confirmation advisories for `workflow` skills and physical safety gates for `hardware` / `bioware` substrates.

## Bundle layout

The skill lives in `skills/dev_tools/skill_advisor/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — `manifest.yaml` in the bundle. **Assurance** — `test_skill.py` in the bundle.

### Effect (`skill.py`)

A deterministic, thread-safe action router backed by `skillware.core.matcher.SkillMatcher`, `skillware.core.discovery`, `skillware.core.secrets.audit_manifest_env_vars`, and `skillware.chains.list_chains`. It caches the static registry index per instance while re-probing live environment and package readiness on every call.

| Action | Inputs besides `action` | Main result fields |
| :--- | :--- | :--- |
| `recommend` (default) | `intent`, optional `top_k`, `min_confidence`, `category`, `ready_only`, `shape`, `tier`, `target`, `tag`, `include_deprecated` | `total_matches`, `abstained`, `matches`, `recommended_context_skills`, `skill_context_spec`, `agent_hint` |
| `plan_chain` | `intent` or `steps`, optional `min_confidence` and taxonomy/readiness filters | `step_count`, `resolved_step_count`, `unresolved_steps`, `steps`, `matching_named_chains`, `skill_context_spec`, `agent_hint` |
| `inspect_skill` | `skill_id` (canonical ID or sanitized `tool_name`) | `skill_id`, `tool_name`, `version`, `actions`, `parameters`, `required_env`, `optional_env`, `requirements`, `readiness`, `examples`, `safety_advisories`, `agent_hint` |
| `list_categories` | Optional `category`, `ready_only`, `shape`, `tier`, `target`, `tag`, `include_deprecated` | `total_skills`, `total_categories`, `named_chains_count`, `categories`, `agent_hint` |
| `service_health` | None | `matcher_status`, `indexed_skills`, `ready_skills`, `skills_missing_env`, `skills_missing_packages`, `roots`, `shadow_conflicts`, `agent_hint` |

### Directive (`instructions.md`)

Agent-facing routing rules: when to invoke each action, how to hand `skill_context_spec["skills"]` from a lightweight router subagent to the main agent's `SkillContext`, how to handle abstentions without fabricating skill IDs, and how to honor workflow and hardware confirmation gates.

## Router-to-host handoff pattern

```python
from skillware import SkillContext
from skillware.core.loader import SkillLoader

advisor = SkillLoader.load_skill("dev_tools/skill_advisor")["class"]()
plan = advisor.execute({
    "action": "plan_chain",
    "intent": "scan prompt for injection attacks and then compress bloated prompt text",
})

spec = plan["skill_context_spec"]
ctx = SkillContext(skills=spec["skills"], mode=spec["recommended_mode"])
tools = ctx.tools("claude", cache=True)
```

## Integration Guide

### Environment

No environment variables or external API keys are required. When instantiated by a multi-tenant host with `secret_provider=...` (or `config=...` / `credential_fn=...`), readiness checks evaluate candidate skill `env_vars` against that provider without reading or exposing secret values.

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [SkillContext](../../usage/skill_context.md) · [API keys](../../usage/api_keys.md).

Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].SkillAdvisorSkill()` also works.

Sample user message: *Which installed skills should I mount to scan untrusted text for prompt injections and then compress it?*

### Runnable examples

| Script | Provider | Env vars |
| :--- | :--- | :--- |
| [`skill_advisor_demo.py`](../../../examples/skill_advisor_demo.py) | Local execute (offline) | None |

See [examples/README.md](../../../examples/README.md) and [Agent loops](../../usage/agent_loops.md) for the full inventory.

### Direct execute

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("dev_tools/skill_advisor")
skill = bundle["class"]()
result = skill.execute({
    "action": "recommend",
    "intent": "detect prompt injection attacks in untrusted user text",
    "top_k": 3,
})
print(result["recommended_context_skills"])
print(result["agent_hint"])
```

### Gemini

Swap `GEMINI_MODEL` to any current model listed in the [Gemini API models guide](https://aistudio.google.com/docs/models).

```python
import os
import google.genai as genai
from google.genai import types
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

bundle = SkillLoader.load_skill("dev_tools/skill_advisor")
skill = bundle["class"]()
client = genai.Client()
gemini_tool = SkillLoader.to_gemini_tool(bundle)
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Which installed skills should I mount to scan for prompt injections and then compress the prompt?",
    config=types.GenerateContentConfig(
        tools=[gemini_tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        follow_up = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[
                "Use this tool result to recommend which skills to mount.",
                {
                    "function_response": {
                        "name": part.function_call.name,
                        "response": {"result": result},
                    }
                },
            ],
            config=types.GenerateContentConfig(
                tools=[gemini_tool],
                system_instruction=bundle["instructions"],
            ),
        )
        print(follow_up.text)
```

### Claude

```python
import os
import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("dev_tools/skill_advisor")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[
        {
            "role": "user",
            "content": "Which installed skills should I mount to scan for prompt injections and then compress the prompt?",
        }
    ],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["recommended_context_skills"])
```

### OpenAI

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("dev_tools/skill_advisor")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {
            "role": "user",
            "content": "Which installed skills should I mount to scan for prompt injections and then compress the prompt?",
        },
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["recommended_context_skills"])
```

### DeepSeek

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("dev_tools/skill_advisor")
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
            "content": "Which installed skills should I mount to scan for prompt injections and then compress the prompt?",
        },
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["recommended_context_skills"])
```

### Ollama (prompt mode)

```python
import json
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("dev_tools/skill_advisor")
skill = bundle["class"]()
prompt = SkillLoader.to_prompt(bundle)
print(prompt)
result = skill.execute({
    "action": "recommend",
    "intent": "detect prompt injection attacks",
})
print(json.dumps(result, indent=2))
```

## Data Schema

### Input (action recommend)

```json
{
  "action": "recommend",
  "intent": "detect prompt injection attacks",
  "top_k": 3,
  "ready_only": false,
  "min_confidence": 30
}
```

### Input (action plan_chain)

```json
{
  "action": "plan_chain",
  "intent": "scan prompt for injection attacks and then compress bloated prompt text"
}
```

### Input (action inspect_skill)

```json
{
  "action": "inspect_skill",
  "skill_id": "security/prompt_injection_firewall"
}
```

### Output (status: ready — recommend)

```json
{
  "status": "ready",
  "action": "recommend",
  "intent": "detect prompt injection attacks",
  "total_matches": 1,
  "abstained": false,
  "matches": [
    {
      "skill_id": "security/prompt_injection_firewall",
      "tool_name": "security_prompt_injection_firewall",
      "category": "security",
      "version": "0.2.0",
      "confidence_pct": 94,
      "summary": "Offline prompt-injection firewall with local detectors and sanitization.",
      "issuer": "mrmasa88",
      "last_updated": "2026-09-21",
      "readiness": "ready",
      "is_ready": true,
      "missing_env": [],
      "missing_packages": [],
      "install_extra": null,
      "recommended_actions": [],
      "shape": "middleware",
      "tier": "core",
      "target": ["software"],
      "tags": ["security", "prompt_injection", "firewall", "safety"],
      "matched_terms": ["injection", "prompt"],
      "deprecated": false,
      "safety_advisories": [
        "Middleware skill: intended to guard or transform upstream/downstream tool inputs or outputs."
      ],
      "agent_hint": "High-confidence match on 'security/prompt_injection_firewall' (94%). Ready to execute."
    }
  ],
  "recommended_context_skills": ["security/prompt_injection_firewall"],
  "skill_context_spec": {
    "skills": ["security/prompt_injection_firewall"],
    "tool_names": ["security_prompt_injection_firewall"],
    "recommended_mode": "full",
    "all_ready": true,
    "missing_env": [],
    "missing_packages": [],
    "requires_operator_confirmation": false,
    "requires_hardware_opt_in": false
  },
  "agent_hint": "Top match: 'security/prompt_injection_firewall' (94% confidence, readiness: ready). Mount recommended_context_skills via SkillContext(skills=...) or call action 'inspect_skill' for full parameter schemas."
}
```

### Output (status: error)

```json
{
  "status": "error",
  "action": "inspect_skill",
  "message": "Skill 'nonexistent/unknown_skill' was not found in the local registry. Call action 'list_categories' or 'recommend' to discover valid skill IDs."
}
```

## Limitations

- **Deterministic lexical matching**: Relevance scoring relies on `SkillMatcher` tokenization, stemming, fuzzy action/tag matching, and manifest/directive text rather than remote neural embeddings. Very abstract intents benefit from calling `list_categories` or refining query terms.
- **Local registry scope**: Discovers skills across configured local Skillware roots (`project`, `external`, `bundled`) and merged YAML `chains:` only; it never queries remote marketplaces or external APIs.
- **Read-only advisory**: Returns ranked skill IDs, schemas, and `SkillContext` specifications; the host orchestrator decides whether to mount and execute the recommended skills.
- **Heuristic compound splitting**: Automatic `plan_chain` splitting relies on explicit step connectors (`then`, `and then`, `;`, `->`, numbered lists). For complex multi-step workflows, pass an explicit `steps` array.

Skill history and version notes: [CHANGELOG.md](../../../CHANGELOG.md) (#431).

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`dev_tools/skill_advisor`](https://github.com/ARPAHLS/skillware/tree/main/skills/dev_tools/skill_advisor)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`7ac6bfe`](https://github.com/ARPAHLS/skillware/commit/7ac6bfeb54082bd82872fa301e7da3bb3ea46c04) | Add `dev_tools/skill_advisor` v0.1.0 offline intent-to-skill discovery, readiness probing, and multi-step routing skill ([#431](https://github.com/ARPAHLS/skillware/issues/431), [#537](https://github.com/ARPAHLS/skillware/pull/537)) | 23 Dec 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
<!-- skill-history:end -->

## Enterprise disclaimer

This skill is provided for demonstration and integration purposes. It is intended as a starting point that you can adapt to your own repositories, workflows, and operational requirements. For an enterprise-grade version of this skill with dedicated support, SLAs, and customization, contact skills@arpacorp.net.
