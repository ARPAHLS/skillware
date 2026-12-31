# Background Remover

**ID**: `creative/bg_remover`
**Issuer**: [@AyushSrivastava1818](https://github.com/AyushSrivastava1818) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.2.0` — 2 Aug 2026
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `image`, `segmentation`, `background_removal`, `vision`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Remove image backgrounds locally and return transparent PNGs for creative and deck pipelines.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Offline (`rembg`); first run may download the local model.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[creative_bg_remover]"`. See [Install extras](../../usage/install_extras.md).
**Category**: Creative

[Skill Library](../README.md) · [Creative](README.md) · [Testing](../../TESTING.md)

Deterministic, local background removal for still images using [rembg](https://github.com/danielgatis/rembg). Accepts Base64 image data or local file paths and returns transparent PNG output. No cloud credentials are required for the skill itself; provider API keys are only needed for the agent integration examples below.

## Capabilities

- Removes image backgrounds locally using `rembg`
- Accepts Base64 images or local file paths
- Produces transparent PNG output with width and height metadata
- Supports configurable `model` and optional `alpha_matting`
- Works offline after the initial ONNX model download

## Dependencies and first run

Two-step cost for operators:

1. **Install runtime packages** — `pip install "skillware[creative_bg_remover]"` (or `pip install "skillware[creative]"` for the whole category).
2. **First `execute()`** — downloads the selected ONNX model (~176 MB for `isnet-general-use`) to the rembg cache (`~/.u2net/` on Linux/macOS, `%USERPROFILE%\.u2net\` on Windows). Later runs reuse the cache and are much faster.

Unit tests mock `rembg` and do not download ONNX models in CI.

## Integration Guide

### Environment

This skill does not require API keys or cloud credentials.

```bash
pip install "skillware[creative_bg_remover]"
```

Provider API keys are only required when using the provider integration examples below.

## Input Parameters

| Parameter | Required | Description |
| :--- | :---: | :--- |
| `image` | No* | Base64-encoded still image (preferred for chat/upload handoff) |
| `input_path` | No* | Absolute or relative path to a local still image file |
| `output_path` | No | Optional path to write PNG; if omitted, use `image_base64` from the result |
| `model` | No | rembg model (`isnet-general-use`, `u2net`, `u2net_human_seg`, `silueta`; default `isnet-general-use`) |
| `alpha_matting` | No | Enable alpha matting when supported by the installed rembg version |

\* One of `image` or `input_path` is required. If both are sent, `image` wins.

## Model selection

| Use case | Suggested `model` | Notes |
| :--- | :--- | :--- |
| Products, logos, general scenes (default) | `isnet-general-use` | Best default for most requests |
| People, portraits, human subjects | `u2net_human_seg` | Prefer when the subject is a person |
| Legacy / simple scenes | `u2net` or `silueta` | Optional fallback models |
| Hair, fur, glass, fine edges | any model + `alpha_matting: true` | Slower; use when edge quality matters |

Agent routing details live in `skills/creative/bg_remover/instructions.md`.

## Output Schema

| Field | Description |
| :--- | :--- |
| `success` | `true` when processing completed; `false` on validation or runtime errors |
| `image_base64` | Base64-encoded transparent PNG (always set on success) |
| `mime_type` | Output MIME type (`image/png`) |
| `output_path` | Echo of the requested output path when provided |
| `width` | Output image width in pixels |
| `height` | Output image height in pixels |
| `model_used` | rembg model used for processing |
| `error` | Human-readable error message when `success` is `false` |
| `error_code` | `INVALID_INPUT`, `FILE_NOT_FOUND`, `MISSING_DEPENDENCY`, or `PROCESSING_FAILED` |

## Input scenarios

| Scenario | Example payload |
| :--- | :--- |
| Chat / upload / attachment handoff | `{"image": "<base64>"}` |
| Local file | `{"input_path": "/path/to/product.png"}` |
| Save to disk | `{"input_path": "product.png", "output_path": "product_no_bg.png"}` |
| URL (agent pre-step) | Agent downloads `https://example.com/photo.jpg` → temp file, then `{"input_path": "/tmp/photo.jpg", "output_path": "/tmp/photo_no_bg.png"}` |

## Output scenarios

| Scenario | Agent behavior |
| :--- | :--- |
| User wants a file on disk | Set `output_path`; prefer `{stem}_no_bg.png` beside the source unless the user specifies otherwise |
| Chat / API only | Omit `output_path`; decode or display `image_base64` |
| Save next to original | Same directory, new filename (e.g. `1223_no_bg.png`); do not overwrite the source unless asked |

## Cloud storage workflows

The skill does not call cloud APIs. The host agent downloads objects to temp files, invokes the skill locally, then uploads results.

| Provider | Workflow |
| :--- | :--- |
| **AWS S3** | GetObject → `/tmp/in.png` → `execute({input_path, output_path})` → PutObject from `output_path` |
| **Google Cloud Storage** | Download object → temp file → `execute({input_path, output_path})` → upload PNG |
| **Azure Blob** | Download blob → temp file → `execute({input_path, output_path})` → upload PNG |
| **Cloudflare R2** | Download object → temp file → `execute({input_path, output_path})` → upload PNG |

Example execute payload after download:

```json
{
  "input_path": "/tmp/input.png",
  "output_path": "/tmp/output.png"
}
```

## Bundle layout

The skill lives in `skills/creative/bg_remover/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — see Manifest Details above. **Assurance** — `test_skill.py` in the bundle.

### Directive (`instructions.md`)

Skill instructions: when to invoke, input/output conventions, URL and cloud pre-steps, model selection, and error codes.

### Effect (`skill.py`)

Lazy-imports `rembg` and Pillow, reuses cached rembg sessions, runs `remove`, and returns structured JSON with transparent PNG bytes.

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md)

Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

### Runnable examples

See [examples/README.md](../../../examples/README.md) for the current runnable-script inventory. See `examples/bg_remover_demo.py` for a runnable local example. The Claude, OpenAI, and DeepSeek sections below remain catalog snippets showing provider integration patterns.

Sample user request:

> Remove the background from `product.png` and save the transparent PNG as `product_no_bg.png`.

### Direct execute

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("creative/bg_remover")
skill = bundle["class"]()

result = skill.execute({
    "input_path": "product.png",
    "output_path": "product_no_bg.png",
})
print(result)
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

bundle = SkillLoader.load_skill("creative/bg_remover")
skill = bundle["class"]()

client = genai.Client()
tool = SkillLoader.to_gemini_tool(bundle)
tool_name = SkillLoader._sanitize_gemini_tool_name(
    bundle["manifest"]["name"]
)

response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents=(
        "Remove the background from product.png and save the result "
        "as product_no_bg.png."
    ),
    config=types.GenerateContentConfig(
        tools=[tool],
        system_instruction=bundle["instructions"],
    ),
)

for part in response.candidates[0].content.parts:
    if part.function_call and part.function_call.name == tool_name:
        result = skill.execute(dict(part.function_call.args))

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
bundle = SkillLoader.load_skill("creative/bg_remover")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{
        "role": "user",
        "content": "Remove the background from product.png and save it as product_no_bg.png.",
    }],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["output_path"], result["status"])
```

### OpenAI

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("creative/bg_remover")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {
            "role": "user",
            "content": "Remove the background from product.png and save it as product_no_bg.png.",
        },
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["output_path"], result["status"])
```

### DeepSeek

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("creative/bg_remover")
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
            "content": "Remove the background from product.png and save it as product_no_bg.png.",
        },
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["output_path"], result["status"])
```

### Ollama (prompt mode)

```python
import json

from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("creative/bg_remover")
skill = bundle["class"]()

prompt = SkillLoader.to_ollama_prompt(bundle)

print(prompt)
print("User: Remove the background from product.png and save it as product_no_bg.png.")

# When the model emits JSON tool arguments,
# pass them to execute():

result = skill.execute({
    "input_path": "product.png",
    "output_path": "product_no_bg.png",
})

print(json.dumps(result, indent=2))
```

## Limitations

- Still images only (no video or batch folder processing)
- First execution downloads the selected ONNX model
- Output quality depends on the selected `rembg` model
- The skill does not fetch URLs or cloud objects directly

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`creative/bg_remover`](https://github.com/ARPAHLS/skillware/tree/main/skills/creative/bg_remover)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`790787d`](https://github.com/ARPAHLS/skillware/commit/790787d0e72262ddfeb26f747f880012ca2b1ca6) | docs: five-provider Usage Examples guard and catalog loop backfill (#347) | 10 Sep 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4096824`](https://github.com/ARPAHLS/skillware/commit/4096824fbaeb87a2b48a90d1ba2bec29cf3a1766) | docs: document issuer.org policy and align ARPA-driven registry skills (#295) (#316) | 28 Aug 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`d32260e`](https://github.com/ARPAHLS/skillware/commit/d32260e) | feat(bg_remover): harden skill to v0.2.0 (#268) | 2 Aug 2026 | `0.2.0` | [@AyushSrivastava1818](https://github.com/AyushSrivastava1818), [@rosspeili](https://github.com/rosspeili) |
| [`c6d4c53`](https://github.com/ARPAHLS/skillware/commit/c6d4c53) | feat(creative): add offline background removal skill (#244) | 16 Jul 2026 | `0.1.0` | [@AyushSrivastava1818](https://github.com/AyushSrivastava1818), [@rosspeili](https://github.com/rosspeili) |
<!-- skill-history:end -->

## Enterprise disclaimer

This skill is provided for demonstration and integration purposes. It is intended as a starting point that you can adapt to your own workflows and image-processing requirements. For an enterprise-grade version of this skill with dedicated support, SLAs, and customization, contact skills@arpacorp.net.
