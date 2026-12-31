# `SkillContext` Reference Guide

`SkillContext` is Skillware's host-side session manager for multi-skill agent loops. It discovers skills from configured roots, filters them by category or Manifest v2 taxonomy, generates provider tool schemas across wire formats, auto-resolves provider-sanitized tool names on dispatch, isolates runtime credentials, and optionally emits tamper-evident dispatch audit logs.

**Related guides:** [Usage index](README.md) · [Agent loops](agent_loops.md) · [Skill chaining](skill_chaining.md) · [Dispatch audit trail](audit_trail.md) · [API keys & secret providers](api_keys.md) · [CLI reference](cli.md#skillware-context)

---

## Quick start

```python
from skillware import SkillContext

ctx = SkillContext(categories=["security", "monitoring"], mode="brief")
system = ctx.merge_system("You are a bounded operations agent.")
tools = ctx.tools("openai")  # gemini | claude | openai | openai_responses | deepseek | bedrock | ollama | mcp

# Send system + tools + user message to your model client ...
# Pass the model's returned tool_call.name directly (sanitized or canonical ID):
result = ctx.execute(tool_call.name, tool_call_args)
```

`SkillContext` keeps module loading lazy (`execute_module=False`) during discovery and schema export in `brief` and `tools_only` modes; `skill.py` is imported only when `prepare()`, `execute()`, or `aexecute()` runs.

---

## Discovery filters

`SkillContext` searches the same skill roots as `skillware list` (`override` -> `project` -> `external` -> `bundled` when configured, or `SKILLWARE_SKILL_PATH` -> `./skills/` -> bundled by default).

| Parameter | Type | Behavior |
| :--- | :--- | :--- |
| `skill` | `Optional[str]` | Load one explicit registry ID (e.g. `"office/pdf_form_filler"`). |
| `skills` | `Optional[Iterable[str]]` | Load an explicit collection of skill IDs (preserves order for lists/tuples and deduplicates; sorts unordered `set`/`frozenset` deterministically). |
| `categories` | `Optional[Sequence[str]]` | Keep only skills whose top-level category matches (e.g. `["finance", "compliance"]`). |
| `roots` | `str \| Path \| Sequence[...]` | Restrict to named tiers (`"bundled"`, `"project"`, `"external"`, `"override"`) or explicit filesystem paths. |
| `exclude_roots` | `Optional[Sequence[str]]` | Exclude specific root tiers (e.g. `["external"]`). |
| `max_skills` | `Optional[int]` | Cap the number of discovered skills (sorted alphabetically); omitted IDs are recorded in `ctx.warnings`. |
| `check_requirements` | `bool` (default `True`) | Validate manifest `requirements` before loading; set `False` for schema-only inspection when optional extras are absent. |

Shadow conflicts (same registry ID in multiple roots) keep the higher-precedence root and append a diagnostic entry to `ctx.warnings`.

---

## Taxonomy filtering & hardware safety gate

Filter exposed tools using Manifest v2 metadata (`shape`, `tier`, `target`, `tags`):

```python
from skillware import SkillContext

# Headless autonomous loop: deterministic single-step and middleware skills only
ctx = SkillContext(
    allowed_shapes=["atomic", "middleware"],
    allowed_tiers=["core"],
    allowed_targets=["software"],
    tags=["compliance", "security"],
    allow_hardware_execution=False,  # default
)
```

- **`allowed_shapes`**: subset of `atomic`, `workflow`, `middleware`, `stream`.
- **`allowed_tiers`**: subset of `core`, `cloud`, `enterprise`.
- **`allowed_targets`**: a skill is included only if all of its declared `target` substrates (`software`, `hardware`, `bioware`) are permitted.
- **`tags`**: includes skills sharing at least one tag (case-insensitive).
- **Physical safety gate (`allow_hardware_execution=False`)**: calling `prepare()` or `execute()` on any skill targeting `hardware` or `bioware` emits `SkillwareHardwareSafetyWarning` unless `allow_hardware_execution=True` is explicitly passed.

---

## Context modes & progressive disclosure

| Mode | `merge_system()` output | `execute_module` at init | Best for |
| :--- | :--- | :---: | :--- |
| `"brief"` *(default)* | One-line summary per skill (`- **id** [root][tier:shape:target]: short_description`) | `False` | Large registries (10–30+ skills); saves prompt tokens |
| `"tools_only"` | Unchanged (`""` append) | `False` | Hosts owning their own system prompt |
| `"directives"` | Full `instructions.md` per skill | `True` | Small fixed skill sets (≤ 3 skills) |

### Progressive disclosure with `prepare()` and `brief()`

```python
# Inspect a one-line summary without executing skill.py (accepts canonical or sanitized name):
line = ctx.brief("office_pdf_form_filler")

# When the model picks a tool, lazily load its full Directive for the next turn:
prep = ctx.prepare("office_pdf_form_filler")
# prep.skill_id  -> "office/pdf_form_filler"
# prep.directive -> full instructions.md text
# prep.manifest  -> normalized Manifest v2 dict
# prep.bundle    -> full SkillLoader bundle
```

`prepare()` returns the Directive to the host; it does **not** mutate your system prompt automatically. Calling `prepare()` on a skill outside the initial filter list dynamically loads and registers it (including its sanitized tool name).

---

## Stateless prompt caching

Skillware keeps cache lifecycle, TTL policy, message-history breakpoints, and telemetry in the host, while solving the three prefix-caching problems only `SkillLoader` and `SkillContext` can solve:

1. **Always-on cross-worker prefix determinism:** `_discover_skill_ids()` sorts discovered roots and unordered `set`/`frozenset` inputs deterministically (while preserving order for `list`/`tuple`), and `_normalize_tool_parameters()` recursively canonicalizes dict key ordering. Automatic prefix caches (OpenAI, DeepSeek, Gemini Implicit Caching, vLLM/SGLang, Ollama KV-cache) stay byte-identical across workers (`PYTHONHASHSEED`) and restarts.
2. **Opt-in single-breakpoint tool caching (`cache=True`):**
   - `ctx.tools("claude", cache=True, cache_ttl="1h")` attaches `cache_control` **only on `tools[-1]`** — using 1 of Anthropic's 4 breakpoints even when 30+ skills are loaded.
   - `ctx.tools("bedrock", cache=True)` appends a single trailing `{"cachePoint": {"type": "default"}}` (omitting `ttl` unless `cache_ttl` is set, keeping Amazon Nova models compatible).
   - `ctx.tools(provider, cache=True)` is a safe no-op on `"openai"`, `"openai_responses"`, `"deepseek"`, `"gemini"`, `"ollama"`, and `"mcp"`.
   - Passing `cache_ttl` with `cache=False` (or `cache_unlocked=True` with `cache=False`) fails closed with `ValueError`.
3. **Progressive-disclosure-safe `system_blocks()`:** Mutating your Turn 1 system string on Turn 2 to insert an unlocked Directive invalidates the Turn 1 prefix cache on every provider. `system_blocks()` isolates Block 0 (immutable Turn 1 base prefix) from Block 1 (trailing unlocked directives):

```python
from skillware import SkillContext

ctx = SkillContext(categories=["security", "optimization"], mode="brief")
host_sys = "You are a bounded operations agent."

# Turn 1: cached tools (1 breakpoint) + immutable Block 0 (1 breakpoint)
tools = ctx.tools("claude", cache=True, cache_ttl="1h")
sys_t1 = ctx.system_blocks(host_sys, provider="claude", cache=True, cache_ttl="1h")
fp_t1 = ctx.prefix_fingerprint(host_sys, provider="claude", cache=True, cache_ttl="1h")

# Turn 2: model selects a tool -> unlock directive in Block 1 without touching Block 0
sys_t2 = ctx.system_blocks(
    host_sys,
    provider="claude",
    cache=True,
    cache_ttl="1h",
    unlocked_skills=["optimization_prompt_compressor"],  # canonical ID or sanitized tool name
    cache_unlocked=False,  # set True on long loops (uses 1 extra breakpoint -> 3/4 total)
)
assert sys_t2[0] == sys_t1[0]  # 100% cache hit on Block 0
assert ctx.prefix_fingerprint(host_sys, provider="claude", cache=True, cache_ttl="1h") == fp_t1
```

### Provider shapes & breakpoint budget

| Provider | `ctx.tools(..., cache=True)` | `ctx.system_blocks(..., cache=True)` | Notes |
| :--- | :--- | :--- | :--- |
| `"claude"` | `cache_control` on `tools[-1]` (1 bp) | `[{"type": "text", "text": ..., "cache_control": ...}, ...]` (1–2 bp) | Leaves 1–2 of Anthropic's 4 breakpoints for `messages`; place `1h` TTLs before `5m` TTLs if mixing |
| `"bedrock"` | Appends `{"cachePoint": ...}` (1 bp) | `[{"text": ...}, {"cachePoint": ...}, ...]` (1–2 bp) | Omit `cache_ttl` for Amazon Nova / 5m-only models; pass `cache_ttl="1h"` for Claude on Bedrock |
| `"openai"`, `"openai_responses"`, `"deepseek"`, `"ollama"` | Safe no-op (deterministic prefix) | `[{"role": "system", "content": ...}, ...]` | Pair with `ctx.prefix_fingerprint()` for OpenAI `prompt_cache_key` sharding |
| `"gemini"` | Safe no-op (deterministic prefix) | `[{"text": ...}, ...]` | Automatic via Gemini Implicit Caching, or pass to `client.caches.create(...)` for Explicit Caching |

### Single-skill helpers & prefix fingerprinting

- **Single-skill Claude / Bedrock:** `SkillLoader.to_claude_tool(bundle, cache=True)`, `SkillLoader.to_claude_system(bundle, system=..., cache=True)`, and `SkillLoader.to_bedrock_system(bundle, system=..., cache=True)`.
- **Native SHA-256 prefix fingerprint:** `ctx.prefix_fingerprint(system, provider=...)` returns a canonical `sha256:<hex>` digest (zero external SDK deps, including `"gemini"`) for CI drift assertions and multi-tenant cache shard keys (e.g. OpenAI `prompt_cache_key=f"{tenant_id}:{fp.split(':', 1)[1][:16]}"`).
- **Offline showcase:** [`examples/prompt_caching_demo.py`](../../examples/prompt_caching_demo.py).

---

## Wire-schema adapters (`tools()`, `prompt`, `SkillLoader.to_tool`)

Skillware groups adapters by **wire format**, not vendor brand name. Both `ctx.tools(provider, **kwargs)` and `SkillLoader.to_tool(bundle, provider, **kwargs)` dispatch through the same provider table:

| `provider` value | Wire schema / adapter | Covers |
| :--- | :--- | :--- |
| `"openai"` | `SkillLoader.to_openai_tool()` | OpenAI Chat Completions, Azure OpenAI, OpenRouter, vLLM, Groq, LiteLLM, Mistral, Together, Fireworks |
| `"ollama"` | `SkillLoader.to_openai_tool()` | Native Ollama tool calling (`ollama.chat(..., tools=ctx.tools("ollama"))`) |
| `"openai_responses"` | `SkillLoader.to_openai_responses_tool()` | OpenAI Responses API (`client.responses.create`, flat function schema; accepts optional `strict=True`) |
| `"claude"` | `SkillLoader.to_claude_tool()` | Anthropic Claude Messages API (`input_schema`) |
| `"gemini"` | `SkillLoader.to_gemini_tool()` | Google Gemini & Vertex AI (`google.genai.types.Tool`, Protobuf-normalized types/unions/enums) |
| `"deepseek"` | `SkillLoader.to_deepseek_tool()` | DeepSeek first-party API (kept separate by design) |
| `"bedrock"` | `SkillLoader.to_bedrock_tool()` | AWS Bedrock Converse API (`toolSpec.inputSchema.json`) |
| `"mcp"` | `SkillLoader.to_mcp_tool()` | Model Context Protocol `Tool` dict (`{"name", "description", "inputSchema"}`), zero extra deps |

Every adapter returns a deep-copied schema so mutating returned dicts never mutates `bundle["manifest"]`. Passing an unknown or empty provider raises `ValueError` even when `ctx.skill_ids` is empty.

### Universal prompt-mode fallback (`ctx.prompt`)

For models without native structured tool calling (raw `llama.cpp`, older local checkpoints, non-tool-calling OpenRouter/vLLM models):

```python
system_prompt = host_header + ctx.prompt
# ctx.ollama_prompt remains available as a backward-compatible alias for ctx.prompt
```

Single-skill equivalent: `SkillLoader.to_prompt(bundle)` (alias: `SkillLoader.to_ollama_prompt(bundle)`).

---

## Auto-healing tool-name dispatch

Provider APIs disallow `/` in function names, so adapters sanitize `"office/pdf_form_filler"` to `"office_pdf_form_filler"` (available publicly via `SkillLoader.tool_name(bundle_or_id)`).

`SkillContext` builds a sanitized-name reverse index during discovery and updates it on dynamic `prepare()`. You do **not** need manual reverse-lookup dicts:

```python
# All four methods accept either "office/pdf_form_filler" or "office_pdf_form_filler":
canonical_id = ctx.resolve_skill_id("office_pdf_form_filler")  # -> "office/pdf_form_filler"
brief_line = ctx.brief("office_pdf_form_filler")
prep = ctx.prepare("office_pdf_form_filler")
result = ctx.execute("office_pdf_form_filler", args)
```

### Security & collision guarantees

- **Scope isolation:** Unloaded sanitized names are never guessed across the registry. In a scoped context (`SkillContext(categories=["security"])`), passing `"office_pdf_form_filler"` fails closed with `FileNotFoundError`.
- **Collision fail-closed:** If two loaded skills sanitize to the exact same 64-character tool name (for example `foo/bar_baz` and `foo_bar/baz`), `SkillContext` appends a collision warning to `ctx.warnings` and raises `ValueError` if a caller passes the ambiguous sanitized name; calling either skill with its explicit `category/skill_name` ID still works.

---

## Async execution & concurrency throttling (`aexecute`)

Use `aexecute()` (alias: `acall()`) in async servers (FastAPI, streaming agent loops, concurrent tool fan-outs):

```python
import asyncio
from skillware import SkillContext

ctx = SkillContext(categories=["defi", "monitoring"], max_concurrency=8)

results = await asyncio.gather(
    ctx.aexecute("monitoring_rpc_health_probe", probe_args, timeout=15.0),
    ctx.aexecute("defi_evm_reader", reader_args, timeout=15.0),
)
```

- Skills implementing only synchronous `execute()` are offloaded via `asyncio.to_thread()` automatically.
- `max_concurrency=N` bounds concurrent executions with an `asyncio.Semaphore`.
- `timeout=float` raises `asyncio.TimeoutError` on deadline expiry.

---

## Credentials (`secret_provider`)

Pass a `MappingSecretProvider`, plain `dict`, or custom `SecretProvider` (`get(name) -> Optional[str]`) to inject manifest `env_vars` per skill without mutating process-global `os.environ`:

```python
from skillware import SkillContext
from skillware.core.secrets import MappingSecretProvider

ctx = SkillContext(
    skills=["finance/wallet_screening"],
    secret_provider=MappingSecretProvider({"ETHERSCAN_API_KEY": key_from_vault}),
)
```

When `secret_provider` is configured, each `execute()` instantiates the skill with only the keys declared in its manifest. See [API keys — Secret managers](api_keys.md#secret-managers).

---

## Dispatch audit trail & telemetry

Enable zero-lock-in dispatch auditing via `on_dispatch` and/or `audit_log_path`:

```python
from pathlib import Path
from skillware import SkillContext, verify_audit_log

ctx = SkillContext(
    categories=["finance"],
    audit_log_path=Path("logs/skill_audit.jsonl"),
)

result = ctx.execute(
    "finance_wallet_screening",  # sanitized tool name auto-resolves
    {"wallet_address": "0x..."},
    audit_meta={"trace_id": "req-123", "model": "gpt-4o"},
)
# Audit log records canonical skill_id="finance/wallet_screening"
assert verify_audit_log("logs/skill_audit.jsonl") is True
```

When neither `on_dispatch` nor `audit_log_path` is passed, dispatch incurs zero audit overhead. See the full [Dispatch audit trail & telemetry guide](audit_trail.md) for schema fields, secret/PII redaction, cost estimation, and OpenTelemetry/SIEM hooks.

---

## Diagnostics (`ctx.warnings`) & CLI mirror

Inspect non-fatal load issues, shadow conflicts, `max_skills` omissions, and tool-name collisions on `ctx.warnings`:

```python
for warning in ctx.warnings:
    logger.warning("SkillContext: %s", warning)
```

Preview the exact assembled context from the terminal:

```bash
skillware context show
skillware context show --categories security,compliance --roots project --mode brief
skillware context show --skill optimization/prompt_compressor --mode directives --export ctx.md
```

---

## Edge cases & production tips

| Situation | Behavior |
| :--- | :--- |
| Invalid `mode` string | Falls back silently to `"brief"`. |
| Skill fails requirement/import check at init | Omitted from `ctx.skill_ids`; reason appended to `ctx.warnings`. |
| `roots="bundled"` inside a git clone | May be empty because clone skills live under `./skills/` (`project` tier). |
| `ctx.tools("unknown")` on empty `ctx` | Always raises `ValueError` listing all 8 supported providers. |
| Mutating dicts returned by `ctx.tools(...)` | Safe — adapters deep-copy `parameters` so `bundle["manifest"]` is never mutated. |
| Parameter validation | `ctx.execute()` / `ctx.aexecute()` always run `instance.validate_params(dict(params))` before calling `execute()`. |
| Instance reuse | Without `secret_provider`, one skill instance is cached per `skill_id` on the `SkillContext`. |
| Deterministic middleware ordering | Do not let the model pick security middleware order — run [named chains (`run_chain`)](skill_chaining.md) before entering your `SkillContext` loop. |
| Dynamic skill selection (router subagent) | Bind a lightweight router step to [`dev_tools/skill_advisor`](../skills/dev_tools/skill_advisor.md) (`recommend` or `plan_chain`), then mount `result["skill_context_spec"]["skills"]` in the main agent's `SkillContext` ([`examples/skill_advisor_demo.py`](../../examples/skill_advisor_demo.py)). |
