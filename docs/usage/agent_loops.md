# Agent loops with Skillware

Every integration follows the same execution pattern. **Skillware** loads the bundle and adapts it to your runtime's tool format; **your host app** calls `execute()` and passes JSON back to the model. The diagram below is the loop you implement in code — for bundle contents, see the [Introduction](../introduction.md). Vocabulary: [glossary](../glossary.md).

**Multiple skills:** use [`SkillContext`](skill_context.md) for registry discovery, wire-schema tool generation, and auto-healing dispatch, or [skill chaining](skill_chaining.md) for deterministic middleware chains. Single-skill loops below are unchanged.

```mermaid
flowchart LR
    Load[load] --> Wire[wire]
    Wire --> Prompt[prompt]
    Prompt --> Execute[execute]
    Execute --> Return[return]
    Return --> Prompt
```

| Role | Steps |
| :--- | :--- |
| **Skillware** | load, wire |
| **Model** | prompt, return |
| **Host** | execute |

1. `bundle = SkillLoader.load_skill("<category>/<skill_name>")`
2. `skill = bundle["class"]()` — or `SkillLoader.get_skill_class(bundle)()`; `bundle["module"]` remains available for backward compatibility.
3. Adapt `bundle` for the model (`to_gemini_tool`, `to_claude_tool`, etc.).
4. Pass `bundle["instructions"]` as system context.
5. On tool call, **optionally** validate arguments with `skill.validate_params(arguments)` against manifest `parameters` JSON Schema (recommended before `execute()` in production agent loops), then `result = skill.execute(arguments)` and return JSON to the model.

| Step | Call |
| :--- | :--- |
| **load** | `SkillLoader.load_skill(id)` |
| **wire** | `to_*_tool(bundle)` + `bundle["instructions"]` &rarr; model |
| **prompt** | User query &rarr; model |
| **execute** | Optional: `skill.validate_params(args)`; then `bundle["class"]().execute(args)` |
| **return** | Tool result &rarr; model |

### Direct path (no model)

You can also run skills directly without an LLM or agent loop (e.g., `examples/token_limiter_loop.py`): load the skill, call `execute(args)` directly, and process the returned JSON. **`validate_params()` is optional** — direct scripts and many examples skip it; skills may still validate or error inside `execute()`.

```mermaid
flowchart LR
    Load((1. Load)) --> Execute((2. Execute)) --> JSON((3. JSON))
```

Provider guides contain full API details. Skill pages contain copy-paste examples with skill-specific paths and sample user messages.

OpenAI-compatible hosts reuse `to_openai_tool()`; see the [host guide](openai_compatible.md) and runnable [Groq example](../../examples/openai_compatible_host.py).

Enterprise cloud (Bedrock Converse, Azure OpenAI, Vertex AI) uses the same loop with existing adapters — see [enterprise_cloud.md](enterprise_cloud.md). Runnable Bedrock example: [`bedrock_tos_evaluator.py`](../../examples/bedrock_tos_evaluator.py).

**Optional param validation:** Some agent-loop examples (e.g. `claude_wallet_check.py`, `gemini_tos_evaluator.py`) call `skill.validate_params(...)` before `execute()`; others call `execute()` directly.

### Multi-turn tool loops

After you return a tool result to the model, **call the model again without a new user message** when it may chain another tool call or write its answer. Only append a user turn when you need input from the person (disambiguation, missing parameters, confirmation).

Repeat until the model stops with natural-language text (not `tool_use` / function calls). If the skill returns `needs_input`, show the user the candidates or `agent_hint`, then continue. Skill-specific playbooks (status envelopes, pipelines, rate limits) live on each [catalog page](../skills/README.md) and in `bundle["instructions"]` — not in this guide.

---

## Multi-skill sessions (SkillContext)

For the full `SkillContext` reference (discovery filters, taxonomy gates, progressive disclosure, auto-healing tool-name dispatch, async concurrency, secret providers, and audit hooks), see [skill_context.md](skill_context.md). For the choice between full Directives, brief registry lines, and deterministic chains, see [Choose host context (Directive vs brief)](skill_chaining.md#choose-host-context-directive-vs-brief). `SkillContext.execute()` validates skill parameters; `prepare()` returns the Directive to the host but does not inject it into the model context.

For agents that expose **many tools** from the registry, replace steps 1–4 with `SkillContext`:

```python
from skillware import SkillContext

ctx = SkillContext()  # or categories=, skills=, roots= — see skill_context.md
system = ctx.merge_system(host_system_prompt)
tools = ctx.tools("gemini")  # gemini | claude | openai | openai_responses | deepseek | bedrock | ollama | mcp

# Send system + tools + user message to the model ...
# On tool_call (pass the sanitized tool_call.name directly — auto-resolved):

result = ctx.execute(tool_call.name, arguments)  # auto-resolves, prepares, and validates parameters
# Return result JSON to the model; loop continues
```

| Single-skill loop | Multi-skill (`SkillContext`) |
| :--- | :--- |
| `SkillLoader.load_skill(id)` | `SkillContext(...)` discovers many IDs |
| `to_*_tool(bundle)` / `to_tool(bundle, provider)` | `ctx.tools(provider)` — list of tools |
| `bundle["instructions"]` in system | `ctx.merge_system()` — brief, directives, or empty (`tools_only`) |
| New instance per call (typical) | Reused instances on one `ctx` |

**Progressive disclosure & prompt caching:** call `ctx.prepare(tool_name_or_id)` when the model selects a tool if you need the full Directive in context, or use `ctx.system_blocks(host_system, provider=..., cache=True, unlocked_skills=[tool_name_or_id])` alongside `ctx.tools(provider, cache=True)` so Turn 2 directives append as a separate trailing block without invalidating Turn 1's prefix cache. See [SkillContext — Stateless prompt caching](skill_context.md#stateless-prompt-caching).

**Prompt-mode fallback:** use `ctx.prompt` (alias: `ctx.ollama_prompt`) for models without native tool calling; for native Ollama `tools=[...]`, use `ctx.tools("ollama")` ([ollama.md](ollama.md)).

**Deterministic middleware** (firewall → rewriter, scan → token gate): use a [manual Python chain](skill_chaining.md#host-decides-the-chain-manual-tier-1) or a [named YAML chain](skill_chaining.md#named-chains--predefined-yaml-pipelines-tier-2) — the model does not pick step order in those tiers.

**Hybrid:** run `run_chain("sanitize_input", ...)` on untrusted input, then start the agent loop with sanitized text and a filtered `SkillContext(categories=[...])`.

### Taxonomy-aware skill filtering and execution safety

Manifest v2 taxonomy allows host orchestrators to strictly filter and safety-gate skills exposed to models:

```python
from skillware import SkillContext

# 1. Filter skills for fully autonomous headless agents (exclude multi-step interactive workflows)
ctx_headless = SkillContext(allowed_shapes=["atomic", "middleware"])

# 2. Filter skills by domain tag
ctx_compliance = SkillContext(tags=["aml", "compliance"])

# 3. Hardware substrate safety gating:
# Attempting to load or execute skills targeting physical hardware without explicit opt-in
# emits a SkillwareHardwareSafetyWarning.
ctx_safe = SkillContext(allow_hardware_execution=False)
```

- **Shape-aware routing:** Autonomous agents can filter `allowed_shapes=["atomic", "middleware"]` for pure deterministic tool calls. Human-in-the-loop orchestrators can route `shape: "workflow"` skills to interactive confirmation gates before finalizing execution.
- **Physical safety guardrails:** When an agent runs in virtual or cloud environments without physical actuators connected, `allow_hardware_execution=False` ensures hardware-targeted skills trigger safety warnings before execution.

### Framework multi-skill examples

| Pattern | Script |
| :--- | :--- |
| Stateless prompt caching (offline multi-provider) | [`prompt_caching_demo.py`](../../examples/prompt_caching_demo.py) |
| Dynamic skill routing (`dev_tools/skill_advisor` -> `SkillContext`) | [`skill_advisor_demo.py`](../../examples/skill_advisor_demo.py) |
| `SkillContext` + optional Gemini loop | [`skill_context_gemini_loop.py`](../../examples/skill_context_gemini_loop.py) |
| Async tool loop + `SkillContext.aexecute` | [`async_tool_loop.py`](../../examples/async_tool_loop.py) |
| Named chain (`run_chain`, local) | [`sanitize_input_chain_demo.py`](../../examples/sanitize_input_chain_demo.py) |
| `SkillContext` + Ollama prompt mode | [`ollama_skills_test.py`](../../examples/ollama_skills_test.py) |

### Asynchronous agent loops (`aexecute`)

In modern async runtimes (FastAPI, async LLM clients, streaming agent loops, or multi-tool fan-outs), blocking the event loop degrades throughput. Skillware provides native asynchronous execution parity:

```python
from skillware import SkillContext

# Initialize context with optional concurrency throttling (semaphore-backed)
ctx = SkillContext(max_concurrency=10)

# In your async tool execution handler:
result = await ctx.aexecute(skill_id, arguments, timeout=30.0)
```

- **Dual Execution Parity:** Any skill can implement synchronous `execute()`, asynchronous `aexecute()`, or both.
- **Non-blocking Default:** Skills that only implement synchronous `execute()` are automatically offloaded to worker threads via `asyncio.to_thread`.
- **Bidirectional Bridging:** Synchronous hosts can call async skills via `skill.execute()`, and async hosts can call synchronous skills via `await skill.aexecute()`.
- **Concurrency Throttling:** `SkillContext(max_concurrency=N)` automatically protects downstream services and rate limits.
- **Timeouts:** `timeout=float` enforces deadlines, raising standard `asyncio.TimeoutError` upon expiration.

---

## Tool name matching

When using **`SkillContext`**, pass the model's returned `tool_call.name` directly into `ctx.execute(tool_call.name, args)`, `ctx.aexecute(...)`, `ctx.prepare(...)`, or `ctx.brief(...)` — `SkillContext.resolve_skill_id()` auto-resolves sanitized names to canonical registry IDs.

For manual single-skill loops, use public `SkillLoader.tool_name(bundle)` (returns e.g. `compliance_tos_evaluator`):

| Adapter | Match tool calls using |
| :--- | :--- |
| Gemini | `SkillLoader.tool_name(bundle)` or `tool.function_declarations[0].name` |
| Claude | `SkillLoader.tool_name(bundle)` or `to_claude_tool(bundle)["name"]` |
| OpenAI / Ollama (native) | `SkillLoader.tool_name(bundle)` or `to_openai_tool(bundle)["function"]["name"]` |
| OpenAI Responses API | `SkillLoader.tool_name(bundle)` or `to_openai_responses_tool(bundle)["name"]` |
| DeepSeek | `SkillLoader.tool_name(bundle)` or `to_deepseek_tool(bundle)["function"]["name"]` |
| Bedrock Converse | `SkillLoader.tool_name(bundle)` or `to_bedrock_tool(bundle)["toolSpec"]["name"]` |
| MCP | `SkillLoader.tool_name(bundle)` or `to_mcp_tool(bundle)["name"]` |
| Prompt mode (`to_prompt()`) | `"tool"` field in the JSON block the model emits (canonical `manifest["name"]` or sanitized name with `SkillContext`) |

**Registry manifest names:** Every bundled skill uses `manifest["name"]` = `category/skill_name` (for example `office/pdf_form_filler`, `defi/evm_tx_handler`). Match tool calls with `SkillLoader.tool_name(bundle)` or pass sanitized names directly into `SkillContext.execute()`. Do not hardcode legacy short names in examples. `SkillLoader.load_skill()` warns when `name` diverges from the folder path for registry-layout skills; use `bundle.get("registry_id")` for the path-derived ID when present.

## Minimal execute (no LLM)

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("compliance/tos_evaluator")
result = bundle["class"]().execute(
    {
        "target_url": "https://example.com",
        "intended_action": "crawl documentation for research",
    }
)
print(result)
```

---

## Reference scripts

Full runnable loops live under `examples/` where listed. See the
[examples index](../../examples/README.md) for script filenames, skill IDs,
per-skill pip extras, SDK extras, and required environment variables. Install
each skill with `pip install "skillware[<category>_<skill>]"` (see
[Install extras](install_extras.md)). Gemini reference scripts use the
`google-genai` SDK (`import google.genai`). Bedrock Converse reference:
[`bedrock_tos_evaluator.py`](../../examples/bedrock_tos_evaluator.py) ([bedrock.md](bedrock.md)).
All [skill catalog pages](../skills/README.md) include compact **Usage Examples** per provider.

`Local execute / mixed` means the checked-in script is not a single-provider
agent loop. It either calls `skill.execute(...)` directly or loads multiple
skills in one harness.

**Issue Resolver** — Run `python examples/issue_resolver_profile_demo.py` from a
[configured checkout](../TESTING.md#clone-dev-setup) to compare the standard
verify checklist with a [repository profile](../contributing/issue_resolver_profile.md)
offline. The three provider loops fetch public profiles after `prepare` and
forward them as untrusted `profile_context` alongside the issue and README.

**Suggested DeFi pre-trade host path:** optional `security/drainer_pattern_guard`
(when shipped) → `defi/token_security_scanner` → `defi/evm_reader` → `defi/evm_tx_handler`
preview/execute. Optional large-holder EOAs → `finance/wallet_screening`.
Use shared EVM operator config for chains (#379); tokens in `evm.tokens`, not
the address book.

| Skill | Local execute / mixed | Gemini | Claude | OpenAI | DeepSeek | Ollama |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `compliance/tos_evaluator` | - | `gemini_tos_evaluator.py` | `claude_tos_evaluator.py` | `openai_tos_evaluator.py` | `deepseek_tos_evaluator.py` | `ollama_tos_evaluator.py` |
| `finance/wallet_screening` | - | `gemini_wallet_check.py` | `claude_wallet_check.py` | (catalog page) | (catalog page) | `ollama_skills_test.py` (multi-skill) |
| `finance/ephemeral_wallet` | `ephemeral_wallet_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `office/gmail_handler` | `gmail_handler_demo.py` (local execute) | `gemini_gmail_handler.py` | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `office/pdf_form_filler` | `pdf_form_filler_w8ben_demo.py` (local execute) | `gemini_pdf_form_filler.py` | `claude_pdf_form_filler.py` | (catalog page) | (catalog page) | `ollama_skills_test.py` (multi-skill) |
| `office/web_form_mapper` | `web_form_mapping_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `compliance/mica_module` | - | `mica_rag_flow.py` | `mica_claude_flow.py` | (catalog page) | (catalog page) | `mica_ollama_flow.py` |
| `compliance/pii_masker` | `pii_guardrail_flow.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `security/prompt_injection_firewall` | `prompt_injection_firewall_demo.py`, `sanitize_input_chain_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `security/deceptive_ui_guard` | `deceptive_ui_guard_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `security/deepfake_guard` | `deepfake_guard_demo.py`, `kyc_authenticity_chain_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `creative/bg_remover` | `bg_remover_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `creative/deck_builder` | `deck_builder_demo.py`, `deck_builder_chain_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `optimization/prompt_rewriter` | `prompt_compression_demo.py`, `sanitize_input_chain_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | `ollama_skills_test.py` (multi-skill) |
| `optimization/context_optimizer` | `context_optimizer_demo.py`, `context_optimizer_chain_demo.py` (local execute; fastembed) | `context_optimizer_gemini_loop.py` | `context_optimizer_claude_loop.py` | (catalog page) | (catalog page) | (catalog page) |
| `data_engineering/synthetic_generator` | `build_dataset_demo.py` (local execute, Gemini backend) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `data_engineering/novelty_extractor` | `novelty_extractor_demo.py` (local execute) | `gemini_novelty_extractor.py` | (catalog page) | (catalog page) | (catalog page) | `ollama_novelty_extractor.py` |
| `data_engineering/semantic_web_proxy` | `semantic_web_proxy_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `data_engineering/telemetry_normalizer` | `telemetry_normalizer_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `data_engineering/unit_normalizer` | `unit_normalizer_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `data_engineering/evm_explorer_exporter` | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `dev_tools/issue_resolver` | - | `gemini_issue_resolver.py` | `claude_issue_resolver.py` | (catalog page) | (catalog page) | `ollama_issue_resolver.py` |
| `dev_tools/issue_resolver` | `issue_resolver_profile_demo.py` | `gemini_issue_resolver.py` | `claude_issue_resolver.py` | (catalog page) | (catalog page) | `ollama_issue_resolver.py` |
| `dev_tools/skill_advisor` | `skill_advisor_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `wellness/mental_coach` | `mental_coach_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `linguistics/korean_slang` | `korean_slang_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `defi/evm_reader` | `evm_reader_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `defi/evm_tx_handler` | - | `gemini_evm_tx_handler.py` | `claude_evm_tx_handler.py` | - | - | - |
| `defi/gas_estimator` | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `defi/token_security_scanner` | `token_security_scanner_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `monitoring/token_limiter` | `token_limiter_loop.py` (local execute) | `gemini_token_limiter.py`, `skill_context_gemini_loop.py` (multi-skill) | `claude_token_limiter.py` | (catalog page) | (catalog page) | (catalog page) |
| `monitoring/kpi_gate` | `kpi_gate_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `monitoring/rpc_health_probe` | `rpc_health_chain_demo.py` (local execute, gates `defi/evm_reader`) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `finance/uk_companies_house_handler` | `uk_companies_house_handler_demo.py` | `gemini_uk_companies_house_handler.py` | `claude_uk_companies_house_handler.py` | (catalog page) | (catalog page) | (catalog page) |
| `finance/technical_indicators` | `technical_indicators_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `bio/sequence_ops` | `bio_sequence_ops_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
| `networking/geo_ip_rotator` | `geo_ip_rotator_demo.py` (local execute) | (catalog page) | (catalog page) | (catalog page) | (catalog page) | (catalog page) |
