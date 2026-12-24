# Skill usage example template (contributors)

When adding **Usage Examples** to `docs/skills/<category>/<skill>.md`, include subsections for Gemini, Claude, OpenAI, DeepSeek, and Ollama (prompt mode). Each block should be runnable: imports, `load_env_file()`, `load_skill`, `bundle["class"]()` (or explicit `bundle["module"].ClassName()`), adapter, system instructions, sample user message, and `execute` on tool call.

Add **Recommended install:** `pip install "skillware[<category>_<skill>]"` near the top of every catalog page (use the registry ID with `/` replaced by `_`, even when the extra is empty today). Include the Manifest v2 metadata block as a scannable bulleted list (`- **Version**: ...`, `- **Tier**: ...`, `- **Shape**: ...`, `- **Target**: ...`, `- **Tags**: ...`) inside `<!-- skill-doc-meta:begin --> ... <!-- skill-doc-meta:end -->`. Add the intent block (**Solves**, **Works with**, **Runtime**) immediately after the metadata markers.

For Gemini sections, ensure the dispatch matches the sanitized tool name (`SkillLoader.tool_name(bundle)` or adapter-derived name; or pass `part.function_call.name` directly into `SkillContext.execute()`) rather than the raw registry ID with slashes. Do not manually wrap the tool output in `types.Tool(function_declarations=[...])`, as `to_gemini_tool()` already returns a `types.Tool` object.

Gemini sections define the model once, right after `load_env_file()`, and pass `model=GEMINI_MODEL` to every `generate_content(...)` or `chats.create(...)` call:

```python
# Swap models in one place (env var or default). Full list: https://aistudio.google.com/docs/models
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-helium")
```

Choose the default tier with [Swapping Gemini models](gemini.md#swapping-gemini-models).

Link to [agent_loops.md](agent_loops.md), [skill_chaining.md](skill_chaining.md) (multi-skill hosts), [install_extras.md](install_extras.md), and [README.md](README.md). List skill-specific env vars in an **Environment** table; link to [api_keys.md](api_keys.md) for setup.

Do not duplicate the full API keys guide on skill pages. For authoring `instructions.md` within the skill bundle itself, see [CONTRIBUTING.md (§3 instructions.md)](../../CONTRIBUTING.md#3-instructionsmd-directive) for append-only skill context guidelines.

## Bundle layout (catalog section)

Optional but recommended on catalog pages. Link [Introduction — Skill anatomy](../introduction.md#skill-anatomy) and the [glossary](../glossary.md).

```markdown
## Bundle layout

The skill lives in `skills/<category>/<skill_name>/`. Roles: [Skill anatomy](../../introduction.md#skill-anatomy) and the [glossary](../../glossary.md). **Contract** — see Manifest Details above. **Assurance** — `test_skill.py` in the bundle.

### Effect (`skill.py`)
…

### Directive (`instructions.md`)
…

### Corpus (optional)
… `kb/`, `data/`, …

### Reference (optional)
… `schemas/`, …
```

Use **Effect modules** for co-located helpers (`workflow.py`, …). Use **Corpus tooling** for offline maintenance scripts, not loaded by `execute()`. **Interface** (model adapters) is framework code—do not list it as a bundle file.
