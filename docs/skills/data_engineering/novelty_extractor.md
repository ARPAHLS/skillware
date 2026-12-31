# Novelty Extractor Skill

**Domain:** `data_engineering`
**Skill ID:** `data_engineering/novelty_extractor`
**Issuer:** [@rizzoMartin](https://github.com/rizzoMartin) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.0` — 16 Jul 2026
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `clustering`, `novelty`, `embeddings`, `data_mining`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Filter text datasets by semantic novelty using local embeddings, keeping only chunks that add information.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Offline.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[data_engineering_novelty_extractor]"`. See [Install extras](../../usage/install_extras.md).

[Skill Library](../README.md) · [Data Engineering](README.md) · [Testing](../../TESTING.md)

A data engineering skill that filters large text datasets by semantic novelty,
retaining only chunks that carry genuinely new information above a configurable
similarity threshold. Useful for dataset curation, training data distillation,
and multi-turn corpus processing.

## Capabilities

- **Local embeddings**: Uses `fastembed` with the `BAAI/bge-small-en-v1.5` model.
  No API key required. No cloud dependency.
- **Configurable threshold**: The `novelty_threshold` parameter controls how
  strict the filtering is. Lower values mean stricter filtering.
- **Stateless multi-turn support**: Pass `distilled_content` from a previous
  call as `baseline_chunks` to filter consistently across turns without hidden
  global state.
- **Pluggable chunking**: Supports `paragraph` (default) and `sentence`
  strategies, with an extensible design for future strategies.

## Bundle layout

The skill is located in `skills/data_engineering/novelty_extractor/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — see Manifest Details above. **Assurance** — `test_skill.py` in the bundle.

### Directive (`instructions.md`)
Explains when to invoke the skill, how to interpret outputs, and how to handle
multi-turn filtering by passing `distilled_content` as `baseline_chunks`.

### Effect (`skill.py`)
- **Chunking**: Splits input text using the configured strategy before embedding.
- **Embedding**: Embeds all chunks in a single batch call using `fastembed`
  (`BAAI/bge-small-en-v1.5`, ~50 MB, downloaded on first use).
- **Filtering**: Computes cosine similarity between each chunk vector and all
  previously seen vectors. Chunks below `novelty_threshold` are kept.
- **Baseline**: Embeds `baseline_chunks` at the start of each call to seed
  the seen-vectors list for cross-turn deduplication.

## Integration Guide

### Dependencies

This skill requires `fastembed` and `numpy`. Install them before loading:

```bash
pip install "skillware[data_engineering_novelty_extractor]"
```

On first use, `fastembed` downloads the `BAAI/bge-small-en-v1.5` model (~50 MB)
to a local cache. Subsequent calls reuse the cached model.

### Environment

This skill requires no API keys or environment variables.

## Usage Examples

Guides: [Usage index](../../usage/README.md) - [Agent loops](../../usage/agent_loops.md).


Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

Sample user message: *Filter this dataset and keep only the chunks that contain new information.*

### Direct execute

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("data_engineering/novelty_extractor")
skill = bundle["class"]()

result = skill.execute({
    "dataset_chunk": "Bitcoin is going to rise.\n\nBitcoin will increase.\n\nThe sky is blue.",
    "novelty_threshold": 0.85,
})
print(result["distilled_content"])
print(result["compression_ratio"])
print(result["redundant_chunks_dropped"])
```

### Multi-turn filtering

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("data_engineering/novelty_extractor")
skill = bundle["class"]()

result1 = skill.execute({
    "dataset_chunk": "first batch of text...",
    "novelty_threshold": 0.85,
})

result2 = skill.execute({
    "dataset_chunk": "second batch of text...",
    "novelty_threshold": 0.85,
    "baseline_chunks": result1["distilled_content"],
})

full_distilled = result1["distilled_content"] + "\n\n" + result2["distilled_content"]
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
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-helium")
bundle = SkillLoader.load_skill("data_engineering/novelty_extractor")
skill = bundle["class"]()
client = genai.Client()
tool = SkillLoader.to_gemini_tool(bundle)
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Filter this dataset and keep only novel chunks.",
    config=types.GenerateContentConfig(
        tools=[tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        print(result["distilled_content"])
```

### Claude

```python
import os
import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("data_engineering/novelty_extractor")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": "Filter this dataset chunk and keep only novel sentences."}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["distilled_content"])
```

### OpenAI

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("data_engineering/novelty_extractor")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "Filter this dataset chunk and keep only novel sentences."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["distilled_content"])
```
### DeepSeek

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("data_engineering/novelty_extractor")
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
        {"role": "user", "content": "Filter this dataset chunk and keep only novel sentences."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["distilled_content"])
```
### Ollama (prompt mode)

```python
import json
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("data_engineering/novelty_extractor")
skill = bundle["class"]()
prompt = (
    "You may call tools as JSON blocks.\n"
    f"Tool: {bundle['manifest']['name']}\n"
    f"Instructions:\n{bundle['instructions']}\n"
    f"User: Filter this dataset chunk and keep only novel sentences."
)
print(prompt)
result = skill.execute({
    "dataset_chunk": "Bitcoin is going to rise.\n\nBitcoin will increase.\n\nThe sky is blue.",
    "novelty_threshold": 0.85,
})
print(json.dumps(result, indent=2))
```
## Output Schema

```json
{
  "distilled_content": "Novel chunks joined by double newline.",
  "compression_ratio": "33.3%",
  "redundant_chunks_dropped": 1
}
```

On error:

```json
{
  "error": "Description of what went wrong.",
  "distilled_content": "",
  "compression_ratio": "0%",
  "redundant_chunks_dropped": 0
}
```

## Limitations

- **First-run model download**: `fastembed` downloads `BAAI/bge-small-en-v1.5`
  (~50 MB) on first use. Subsequent calls use the local cache.
- **Stateless by design**: The skill does not accumulate results across calls.
  The caller is responsible for passing `distilled_content` as `baseline_chunks`
  and for concatenating results across turns.
- **English-optimized model**: `BAAI/bge-small-en-v1.5` performs best on English
  text. Results on other languages may vary.
- **Threshold sensitivity**: Results depend on the chosen `novelty_threshold`.
  A value between 0.80 and 0.90 works well for most corpora.

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`data_engineering/novelty_extractor`](https://github.com/ARPAHLS/skillware/tree/main/skills/data_engineering/novelty_extractor)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`3d36648`](https://github.com/ARPAHLS/skillware/commit/3d366482cb3f659c0e6a5580b7336b20063010fa) | feat(core): shared BaseSkill.load_manifest_from_dir() helper and stub skill migration (#203) (#383) | 5 Oct 2026 | `0.1.0` | [@Achalnawal2745](https://github.com/Achalnawal2745) |
| [`790787d`](https://github.com/ARPAHLS/skillware/commit/790787d0e72262ddfeb26f747f880012ca2b1ca6) | docs: five-provider Usage Examples guard and catalog loop backfill (#347) | 10 Sep 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4096824`](https://github.com/ARPAHLS/skillware/commit/4096824fbaeb87a2b48a90d1ba2bec29cf3a1766) | docs: document issuer.org policy and align ARPA-driven registry skills (#295) (#316) | 28 Aug 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`bca8181`](https://github.com/ARPAHLS/skillware/commit/bca8181) | Add category and per-skill pip extras with manifest sync (#236). (#256) | 16 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`0d550d0`](https://github.com/ARPAHLS/skillware/commit/0d550d0) | docs: sweep vision, bundle class usage, and README Mermaid | 8 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`b994606`](https://github.com/ARPAHLS/skillware/commit/b994606) | fix(novelty_extractor): mock embeddings in bundle tests for offline CI | 13 Jun 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`5b68b78`](https://github.com/ARPAHLS/skillware/commit/5b68b78) | Feat/issue 93 cli visual redesign (#129) | 26 May 2026 | `0.1.0` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`5030981`](https://github.com/ARPAHLS/skillware/commit/5030981) | Feat/issue 24 novelty extractor (#116) | 25 May 2026 | `0.1.0` | [@rizzoMartin](https://github.com/rizzoMartin) |
<!-- skill-history:end -->
