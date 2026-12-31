# PDF Form Filler Skill

**ID**: `office/pdf_form_filler`
**Issuer**: [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.2.4` — 24 Nov 2026
- **Tier**: `core`
- **Shape**: `workflow`
- **Target**: `software`
- **Tags**: `pdf`, `form_filling`, `documents`, `acrobat`, `compliance`, `tax`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Inspect, validate, and fill AcroForm PDFs deterministically with XFA guards, radio group handling, and vector flattening.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** 100% offline local Python execution with PyMuPDF. No mandatory external API keys required.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[office_pdf_form_filler]"`. See [Install extras](../../usage/install_extras.md).
[Skill Library](../README.md) · [Office](README.md) · [Testing](../../TESTING.md)

A deterministic productivity skill that inspects, validates, and fills AcroForm-based PDFs using structured multi-action dispatch, XFA dynamic form guards, and vector flattening.

## Capabilities

*   **Curated Template KB & 3-Tier Discovery**: Ships verified static AcroForm templates (starting with `us_irs_w8ben`, IRS Form W-8BEN Rev. Oct 2021) via `list_templates` and `get_template_schema`, with 3-tier operator overrides (`PDF_TEMPLATES_DIR`, `.skillware.yaml` `pdf.templates_dir`, `~/.config/skillware/pdf_templates/`).
*   **Section-Chunked Schemas**: `get_template_schema(section=...)` returns one logical section at a time to protect LLM context windows.
*   **PII Sensitivity Tagging & Redaction**: Fields tagged `sensitive: true` (TINs, birthdates) are masked in `confirmed: false` previews.
*   **Multi-Action Protocol**: Discrete actions (`list_templates`, `get_template_schema`, `inspect`, `validate`, `fill`) giving host models full visibility and control over field discovery and form filling.
*   **XFA Dynamic Form Guard**: Early detection and graceful error handling for unsupported Adobe LiveCycle dynamic forms.
*   **Radio Button Group Normalization**: Accurately aggregates shared-name radio widgets, mapping on-state export values and nearby labels without field collision.
*   **Confirmation Safety Gate & Configurable Output Directory**: Enforces explicit operator confirmation (`confirmed: true`) before persisting edits to `<template_id>_<timestamp>_<filler>.pdf` (never modifying bundled blank templates). Supports configurable output routing via explicit `output_dir`, `PDF_OUTPUT_DIR`, or `pdf.output_dir` (set via `skillware pdf output-dir <path>`), auto-creating missing folders.
*   **Tamper-Proof Flattening**: Optional vector baking (`flatten: true`) converts interactive form fields into permanent page graphics for formal compliance submissions.

## How it works

Any Skillware-connected agent (`SkillContext`, Gemini, Claude, OpenAI, DeepSeek, or Ollama) loads `office/pdf_form_filler` on demand, maps natural-language intent to a PDF template, and fills it safely:

```mermaid
flowchart LR
    A[User Intent] --> B[Agent Context]
    B --> C{Mode}
    C -->|Missing fields| D[Smart Interview]
    C -->|All data ready| E[Instant Fill]
    C -->|Unmapped PDF| F[Ad-Hoc Inspect]
    D --> G[PII Preview]
    E --> G
    F --> G
    G -->|Confirmed| H[Save PDF]
```

**Three agent execution paths:**

| Mode | Actions | Best for |
| :--- | :--- | :--- |
| **Smart Interview** | `session_init` -> `session_update` -> `session_preview` -> `session_finalize` | Conversational multi-turn filling (tax, HR, onboarding) with pause/resume and masked PII review |
| **Instant Fill** | `list_templates` -> `get_template_schema` -> `validate` -> `fill` | Automated pipelines where all field values are already available |
| **Ad-Hoc PDF** | `inspect` -> `validate` -> `fill` | One-off local AcroForm PDFs without a pre-built template |

**Customize for any team or industry (Tax, Legal, HR, Real Estate, Procurement):**

- **Add your own PDFs:** Run `skillware pdf init --dir ./my_forms` then `skillware pdf import ./incoming/ --auto-map` to ingest company NDAs, intake forms, or contracts outside `site-packages`.
- **Change where filled PDFs go:** Run `skillware pdf output-dir ./filled_forms` (or `--global`, or set `PDF_OUTPUT_DIR`). Non-existent folders are created automatically.
- **Audit & validate before agents run:** Run `skillware pdf status` (or `--json` in CI) to inspect active paths, flag unsupported XFA forms, and verify YAML maps against physical PDF widgets.
- **Use interactively:** Run `skillware` -> `config` -> `pdf` (or type `pdf` at the prompt).

## Bundle layout

The skill is self-contained in `skills/office/pdf_form_filler/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — see Manifest Details above. **Assurance** — `test_skill.py` in the bundle.

### Directive (`instructions.md`)
The directive provides operational guidance for host models to:
*   Inspect form fields and radio options (`action: "inspect"`).
*   Validate proposed edits against field types and export values (`action: "validate"`).
*   Enforce confirmation gates and optional flattening (`action: "fill"`).

### Effect (`skill.py` & `utils.py`)
*   **PDF Processing**: Uses `PyMuPDF` (fitz) for high-fidelity widget manipulation, radio button state resolution, and document flattening.
*   **Host Agnostic**: Operates 100% deterministically without internal LLM calls or vendor lock-in.
*   **Safety Guards**: Detects dynamic XFA forms and prevents unauthorized overwrites.

## Integration Guide

### Environment

None. This skill operates entirely deterministically and locally on PDF byte streams; no provider API keys or external services are required.

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).


Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

### Runnable examples

See [examples/README.md](../../../examples/README.md) for the current runnable-script inventory. The dedicated runnable scripts today are `examples/gemini_pdf_form_filler.py` and `examples/claude_pdf_form_filler.py`. The OpenAI, DeepSeek, and Ollama sections below are catalog snippets only unless separate runnable examples are added later.

| Provider | Reference script |
| :--- | :--- |
| Gemini | `examples/gemini_pdf_form_filler.py` |
| Claude | `examples/claude_pdf_form_filler.py` |

### Direct execute

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("office/pdf_form_filler")
filler = bundle["class"]()

# Step 1: Inspect PDF form fields and radio options
inspect_res = filler.execute({
    "action": "inspect",
    "pdf_path": "/absolute/path/to/form.pdf",
})
print(f"Detected {inspect_res['field_count']} fields across {inspect_res['page_count']} page(s).")

# Step 2: Validate proposed edits against AcroForm constraints
edits = {
    "page0_full_name": "Jane Doe",
    "page0_agree_terms": True,
    "page0_tax_class": "Individual",
}
valid_res = filler.execute({
    "action": "validate",
    "pdf_path": "/absolute/path/to/form.pdf",
    "edits": edits,
})
assert valid_res["valid"] is True

# Step 3: Fill with confirmation gate and vector flattening
fill_res = filler.execute({
    "action": "fill",
    "pdf_path": "/absolute/path/to/form.pdf",
    "edits": edits,
    "confirmed": True,
    "flatten": True,
})
print("Filled PDF saved to:", fill_res["output_path"])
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
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-4-neon")
bundle = SkillLoader.load_skill("office/pdf_form_filler")
skill = bundle["class"]()
client = genai.Client()
tool = SkillLoader.to_gemini_tool(bundle)
tool_name = SkillLoader._sanitize_gemini_tool_name(bundle["manifest"]["name"])
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Fill /path/to/form.pdf — name John Doe, check the terms box.",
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
bundle = SkillLoader.load_skill("office/pdf_form_filler")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": "Fill the W-9 PDF at forms/w9.pdf with vendor details."}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["status"])
```

### OpenAI

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("office/pdf_form_filler")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "Fill the W-9 PDF at forms/w9.pdf with vendor details."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"])
```
### DeepSeek

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("office/pdf_form_filler")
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
        {"role": "user", "content": "Fill the W-9 PDF at forms/w9.pdf with vendor details."},
    ],
    tools=[tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"])
```
### Ollama (prompt mode)

```python
import json
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("office/pdf_form_filler")
skill = bundle["class"]()
prompt = (
    "You may call tools as JSON blocks.\n"
    f"Tool: {bundle['manifest']['name']}\n"
    f"Instructions:\n{bundle['instructions']}\n"
    f"User: Fill the W-9 PDF at forms/w9.pdf with vendor details."
)
print(prompt)
result = skill.execute({
    "action": "fill",
    "pdf_path": "forms/w9.pdf",
    "field_values": {"name": "Acme Corp"},
})
print(json.dumps(result, indent=2))
```
## Bundled Tax & Compliance Templates

| `template_id` | Form | Revision | Sections |
| :--- | :--- | :--- | :--- |
| `us_irs_w8ben` | IRS Form W-8BEN (Individuals) | Rev. Oct 2021 | `part_1_identification`, `part_2_treaty`, `part_3_certification` |
| `us_irs_w9` | IRS Form W-9 (Request for TIN) | Rev. Mar 2024 | `part_1_identification`, `part_2_tin` |
| `us_irs_w8bene` | IRS Form W-8BEN-E (Entities) | Rev. Oct 2021 | `part_1_identification`, `part_30_certification` |
| `us_irs_f8966_fatca` | IRS Form 8966 (FATCA Report) | Rev. 2024 | `part_1_filer_identification`, `part_4_financial_information` |

```python
# Multi-turn curated template flow (see examples/pdf_form_filler_w8ben_demo.py)
skill.execute({"action": "list_templates", "category": "tax"})
skill.execute({"action": "get_template_schema", "template_id": "us_irs_w8ben", "section": "part_1_identification"})
skill.execute({"action": "fill", "template_id": "us_irs_w8ben", "edits": edits, "confirmed": False})  # PII-redacted preview
skill.execute({"action": "fill", "template_id": "us_irs_w8ben", "edits": edits, "confirmed": True, "flatten": True})
```

## Data Schema

The skill returns a JSON object with the result of the operation.

```json
{
  "status": "success",
  "output_path": "/path/to/form_filled.pdf",
  "filled_fields": [
    "page0_full_name",
    "page0_terms_check"
  ],
  "message": "Successfully filled 2 fields."
}
```

## Authoring custom maps

Use the `skillware pdf` CLI to manage proprietary or internal company PDF forms outside `site-packages` and configure a default output directory:

```bash
skillware pdf init --dir ./my_forms --output-dir ./filled_forms
skillware pdf output-dir ./filled_forms
skillware pdf import /path/to/company/forms/ --auto-map
skillware pdf status
skillware pdf status --json
skillware pdf inspect ./my_forms/vendor_nda.pdf --json
skillware pdf map-validate ./my_forms/vendor_nda.pdf ./my_forms/vendor_nda.yaml
```

Each `*.yaml` schema map defines top-level metadata (`form_id`, `template_id`, `title`, `source_pdf`, `pages`) and a `sections` list of fields (`id`, `pdf_field_name`, `field_type`, `page`, `label`, `required`, optional `sensitive: true` for PII, `export_value`, and `options` for radio/combobox widgets). When multi-part structural headings (such as `Part I` / `Part II` or `Section 1` / `Section 2`) appear on a page, `map-generate` automatically splits widgets into logical sections. Run `skillware pdf guide` for the full terminal quick-reference.

### Address Book Legal Profile Autofill (`v0.2.3`)

`session_init` optionally integrates with Skillware's shared operator address book (`addressbook.yaml`) via `use_profile: true` (defaults to the unique `is_self: true` contact) or `contact: "<id_or_alias>"` (for client/entity filing).

- **100% additive and optional:** The `profile_key` and `entity_types` metadata added to `kb/schemas/*.yaml` are completely ignored when `use_profile` is omitted (`false`) and `contact` is not passed. Everyday users who fill forms manually without an `addressbook.yaml` experience zero change in behavior.
- **Smart jurisdiction & format mapping:** Resolves multi-jurisdiction TINs (e.g. Greek AFM → W-8BEN `foreign_tin`), auto-slices US SSN/EIN into Form W-9's segmented boxes, expands ISO-2 country codes (`GR` → `Greece`), converts ISO-8601 `date_of_birth` to `MM-DD-YYYY`, and maps `authorized_signatory.name` to entity signature blocks (`W-8BEN-E`).
- **Fail-closed safety guards:** Ambiguous contact aliases return `status: "needs_input"` (`error_code: "ambiguous_contact"`) with disambiguation candidates; applying an `individual` profile to an `entity` form (or vice versa) emits an `entity_type_mismatch` warning; manual `session_update` overrides are tracked and surfaced as non-mutating `profile_updates_suggested` on `session_finalize`.

```python
from skillware.core.loader import SkillLoader

skill = SkillLoader.load_skill("office/pdf_form_filler")["class"]()

# Self-filing W-8BEN from is_self: true contact in addressbook.yaml
init = skill.execute({
    "action": "session_init",
    "template_id": "us_irs_w8ben",
    "use_profile": True,
})
print(init["contact_applied"], init["autofilled_fields"])

# Client W-9 filing with segmented EIN + entity classification checkbox
client_init = skill.execute({
    "action": "session_init",
    "template_id": "us_irs_w9",
    "contact": "acme_corp",
})
```

See [Address book operator config — Legal Profile](../../usage/addressbook_operator_config.md#legal-profile-multi-jurisdiction-form-autofill) for YAML schema and CLI setup (`skillware addressbook set-legal-profile`, `show --unmask`).

### Compliance Filing Receipts & Post-Fill Verification (`v0.2.4`)

- **Tamper-evident `filing_receipt`:** Every `fill` and `session_finalize` returns a `filing_receipt` (`schema_version: "skillware-pdf-receipt/1"`, `template_sha256`, `output_sha256`, `filled_count`, `skipped_count`, `flattened`, PII-redacted `redacted_fields`, and canonical SHA-256 `receipt_hash`). Pass `emit_receipt: true` to atomically persist `<output_path>.receipt.json` alongside the filled PDF.
- **Post-fill binary readback (`post_fill_verification`):** Automatically re-opens the written PDF with PyMuPDF to confirm `pdf_valid: true`, `remaining_widget_count == 0` when `flatten: true`, and widget value readback accuracy when `flatten: false`.
- **Encrypted & corrupt PDF guards:** Returns structured `encrypted_pdf_unsupported` and `corrupted_pdf` errors on password-protected or malformed files.

### Environment variables

| Variable | Required | Description |
| :--- | :---: | :--- |
| `PDF_TEMPLATES_DIR` | No | Overrides project/user/bundled template directory precedence. |
| `PDF_OUTPUT_DIR` | No | Default folder for filled PDF outputs (overrides `pdf.output_dir`; auto-created if missing). |
| `PDF_SESSIONS_DIR` | No | Directory for file-backed interview session JSON files (default `~/.config/skillware/pdf_sessions`). |

See [API keys for skills](../../usage/api_keys.md) and [CLI guide (`skillware pdf`)](../../usage/cli.md#skillware-pdf).

## Limitations

*   **AcroForms Only**: Does not support dynamic XFA forms; returns explicit `unsupported_xfa_form` error for LiveCycle forms.
*   **Interactive Confirmation**: Modifying files requires explicit `confirmed: true`.

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`office/pdf_form_filler`](https://github.com/ARPAHLS/skillware/tree/main/skills/office/pdf_form_filler)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`1f9a27a`](https://github.com/ARPAHLS/skillware/commit/1f9a27a4847618fb3de407a2fb2604ecbded6e97) | feat(pdf_form_filler): v0.2.4 SHA-256 compliance filing receipts (`emit_receipt`), post-fill binary readback, encrypted/corrupt PDF guards, and 6-provider + audit simulation crucible (#407) | 24 Nov 2026 | `0.2.4` | [@rosspeili](https://github.com/rosspeili) |
| [`528ab8f`](https://github.com/ARPAHLS/skillware/commit/528ab8f26a66e01b112df446472cd016b707a477) | feat(pdf_form_filler,addressbook): v0.2.3 multi-jurisdiction `legal_profile` autofill, W-9 segmented TINs, CLI `set-legal-profile` / `show --unmask`, and audit PII redaction (#408) | 24 Nov 2026 | `0.2.3` | [@rosspeili](https://github.com/rosspeili) |
| [`360353f`](https://github.com/ARPAHLS/skillware/commit/360353fdbc) | feat(cli,pdf_form_filler): v0.2.2 `skillware pdf` CLI tooling, configurable `pdf.output_dir`/`PDF_OUTPUT_DIR`, `status --json`, multi-section auto-mapping, and XFA/schema validation (#406) (#495) | 19 Nov 2026 | `0.2.2` | [@rosspeili](https://github.com/rosspeili) |
| [`e66d3cd`](https://github.com/ARPAHLS/skillware/commit/e66d3cd282) | feat(pdf_form_filler): v0.2.1 file-backed interview sessions, PII masking, and e-sign rendering (#405) (#492) | 18 Nov 2026 | `0.2.1` | [@rosspeili](https://github.com/rosspeili) |
| [`9b05cc7`](https://github.com/ARPAHLS/skillware/commit/9b05cc74ff) | feat(pdf_form_filler): v0.2.0 curated tax/FATCA KB (W-8BEN, W-9, W-8BEN-E, 8966), section-chunked schemas, and PII redaction (#404) (#486) | 18 Nov 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `0.1.2` | [@rosspeili](https://github.com/rosspeili) |
| [`f5942a8`](https://github.com/ARPAHLS/skillware/commit/f5942a89f01b95cbc240cdd73d7f8a6e452f2664) | Refactor into host-agnostic deterministic engine with multi-action dispatch, XFA guard, and radio groups (#403) | 16 Oct 2026 | `0.1.2` | [@rosspeili](https://github.com/rosspeili) |
| [`42df736`](https://github.com/ARPAHLS/skillware/commit/42df736318a4ee8fbf4c40bcfe1d3f3f00994fbc) | Fix pdf_form_filler helper imports without mutating sys.path (#399) | 30 Sep 2026 | `0.1.1` | [@Bdysj](https://github.com/Bdysj) |
| [`790787d`](https://github.com/ARPAHLS/skillware/commit/790787d0e72262ddfeb26f747f880012ca2b1ca6) | docs: five-provider Usage Examples guard and catalog loop backfill (#347) | 10 Sep 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`bca8181`](https://github.com/ARPAHLS/skillware/commit/bca8181) | Add category and per-skill pip extras with manifest sync (#236). (#256) | 16 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4814478`](https://github.com/ARPAHLS/skillware/commit/4814478) | Fix: to_gemini_tool to return types.Tool object. Fixes #223 (#229) | 10 Jul 2026 | `0.1.0` | [@Areen-09](https://github.com/Areen-09) |
| [`0d550d0`](https://github.com/ARPAHLS/skillware/commit/0d550d0) | docs: sweep vision, bundle class usage, and README Mermaid | 8 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`91bef48`](https://github.com/ARPAHLS/skillware/commit/91bef48) | docs: document manifest ID alignment and provider tool names (#201) | 1 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`673e227`](https://github.com/ARPAHLS/skillware/commit/673e227) | fix: align pdf_form_filler and evm_tx_handler manifest names with registry paths | 1 Jul 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`0f81d1f`](https://github.com/ARPAHLS/skillware/commit/0f81d1f) | Backfill bundle tests for six registry skills missing test_skill.py. | 10 Jun 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`5b68b78`](https://github.com/ARPAHLS/skillware/commit/5b68b78) | Feat/issue 93 cli visual redesign (#129) | 26 May 2026 | `0.1.0` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`52cce29`](https://github.com/ARPAHLS/skillware/commit/52cce29) | docs: clarify runnable examples across skill pages (#121) | 24 May 2026 | `0.1.0` | [@narutamaaurum](https://github.com/narutamaaurum) |
| [`a3a7ac8`](https://github.com/ARPAHLS/skillware/commit/a3a7ac8) | docs: update Gemini snippets to google-genai (#92) | 23 May 2026 | `0.1.0` | [@kunal-9090](https://github.com/kunal-9090) |
| [`cca7334`](https://github.com/ARPAHLS/skillware/commit/cca7334) | docs: skill docs revamp — remove emojis, add breadcrumbs, fix index, add missing sections (closes #52) (#82) | 21 May 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`e465dc4`](https://github.com/ARPAHLS/skillware/commit/e465dc4) | Fix skill path resolution and PyPI skill packaging. (#79) | 18 May 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`5b18e21`](https://github.com/ARPAHLS/skillware/commit/5b18e21) | Document per-skill usage examples across providers. | 17 May 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`39487f8`](https://github.com/ARPAHLS/skillware/commit/39487f8) | Add generic API keys guide for skills requiring external calls. | 17 May 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`f800f41`](https://github.com/ARPAHLS/skillware/commit/f800f41) | Add skill issuer attribution across registry and docs. | 17 May 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`e658e7e`](https://github.com/ARPAHLS/skillware/commit/e658e7e) | docs: update enterprise disclaimer heading and scope to ARPA catalog skills only | 16 May 2026 | `0.1.0` | [@shaansatsangi](https://github.com/shaansatsangi) |
| [`891f5cc`](https://github.com/ARPAHLS/skillware/commit/891f5cc) | docs: add standard enterprise disclaimer to all skill documentation pages (#59) | 16 May 2026 | `0.1.0` | [@shaansatsangi](https://github.com/shaansatsangi) |
| [`b6b8180`](https://github.com/ARPAHLS/skillware/commit/b6b8180) | feat: Make Skillware pip-installable and add release workflow (closes #7) | 15 Feb 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
| [`3838724`](https://github.com/ARPAHLS/skillware/commit/3838724) | feat: Add automated testing and strict linting (closes #8) | 15 Feb 2026 | `—` | [@rosspeili](https://github.com/rosspeili) |
| [`34e966c`](https://github.com/ARPAHLS/skillware/commit/34e966c) | feat(skills): add pdf_form_filler skill (Fixes #4) | 15 Feb 2026 | `—` | [@rosspeili](https://github.com/rosspeili) |
<!-- skill-history:end -->

## Enterprise disclaimer

This skill is provided for demonstration and integration purposes. It is intended as a starting point that you can adapt to your own data, schemas, and operational requirements. For an enterprise-grade version of this skill with dedicated support, SLAs, and customization—or for additional government, tax, legal, and custom AcroForm templates—contact skills@arpacorp.net.
