# Data Engineering Agent Skills

Skills tailored for generating, parsing, and orchestrating large datasets for machine learning or analytics workflows.

This hub is the documentation landing page for Skillware **data engineering** agent skills. Runtime bundles stay at `skills/data_engineering/<skill_name>/` with stable registry IDs `data_engineering/<skill_name>` — do not rename those folders for search indexing.

[Skill Library](../README.md) · [Glossary](../../glossary.md) · [Sitemap](../../sitemap.md) · [Agent loops](../../usage/agent_loops.md)

## Catalog

| Skill | ID | Version | Issuer | Description |
| :--- | :--- | :--- | :--- | :--- |
| **[EVM Explorer Exporter](evm_explorer_exporter.md)** | `data_engineering/evm_explorer_exporter` | `0.1.0` (23 Dec 2026) | [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS)) | Explorer API or CSV export into canonical EVM tx rows for wallet_screening. |
| **[Synthetic Data Generator](synthetic_generator.md)** | `data_engineering/synthetic_generator` | `0.1.3` (23 Dec 2026) | [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS)) | Generates high-entropy structured synthetic data for model fine-tuning to avoid mode collapse. |
| **[Novelty Extractor](novelty_extractor.md)** | `data_engineering/novelty_extractor` | `0.1.0` (16 Jul 2026) | [@rizzoMartin](https://github.com/rizzoMartin) ([@ARPAHLS](https://github.com/ARPAHLS)) | Filters a text dataset by semantic novelty, retaining only chunks that carry new information above a configurable threshold. |
| **[Semantic Web Proxy](semantic_web_proxy.md)** | `data_engineering/semantic_web_proxy` | `0.1.0` (5 Sep 2026) | [@rizzoMartin](https://github.com/rizzoMartin) ([@ARPAHLS](https://github.com/ARPAHLS)) | Converts a live web page or raw HTML into token-efficient Markdown, text, or JSON, stripping boilerplate behind an SSRF guard and reporting estimated token savings. |
| **[Telemetry Normalizer](telemetry_normalizer.md)** | `data_engineering/telemetry_normalizer` | `0.1.0` (12 Oct 2026) | [@rin-katsuragi](https://github.com/rin-katsuragi) ([@ARPAHLS](https://github.com/ARPAHLS)) | Normalizes raw sensor telemetry into canonical SI units and W3C SOSA/SSN observations. |
| **[Unit Normalizer](unit_normalizer.md)** | `data_engineering/unit_normalizer` | `0.1.0` (1 Nov 2026) | [@rizzoMartin](https://github.com/rizzoMartin) ([@ARPAHLS](https://github.com/ARPAHLS)) | Normalizes mixed units, parses compound strings, and validates dimensions in batch. |

## Typical host pipelines

- Fetch a page to token-efficient Markdown, then keep only novel chunks: `data_engineering/semantic_web_proxy` → `data_engineering/novelty_extractor`.
- Harmonize mixed-unit records before analysis or actuation: `data_engineering/unit_normalizer` (`normalize_table` for CSV columns, `parse_quantity` for document strings). Continuous sensor streams belong to `data_engineering/telemetry_normalizer`.
- Build a fine-tune corpus: `data_engineering/synthetic_generator` (optional Gemini / Anthropic backends).
- Export explorer or CSV history, then screen: `data_engineering/evm_explorer_exporter` → `finance/wallet_screening`.

## Load by registry ID

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("data_engineering/synthetic_generator")
skill = bundle["class"]()
```

See the [Skill library](../README.md) for every category, and [install extras](../../usage/install_extras.md) for per-skill pip extras.
