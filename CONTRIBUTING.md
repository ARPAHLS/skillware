# Contributing to Skillware

Welcome to Skillware. We are building an open registry of modular, deterministic agent capabilities—skills that any compatible runtime can load. Most contributors add or improve **skills**, but documentation, framework fixes, tests, and good first issues are equally welcome.

This document is the single entry point for how to contribute. If you are an **AI agent** working on this repository, read **[Agent Contribution Workflow](docs/contributing/ai_native_workflow.md)** first. Human operators may use the same guide to supervise agent work.

---

## Navigation

| Section | Description |
| :--- | :--- |
| [Ways to contribute](#ways-to-contribute) | Choose your contribution type |
| [Getting started](#getting-started) | Fork, branch, install, open issues |
| [Universal expectations](#universal-expectations) | Standards that apply to every PR |
| [Pull request process](#pull-request-process) | From issue to merge |
| [Skill bundle standard](#skill-bundle-standard) | Required layout for registry skills |
| [Skill categories](#skill-categories) | Folder taxonomy under `skills/` |
| [What to avoid](#what-to-avoid) | Anti-patterns |
| [Safety and security](#safety-and-security) | High-risk skills |
| [Legal notice and code ownership](#legal-notice-and-code-ownership) | Inbound license terms and original work certification |
| [Related documents](#related-documents) | Code of conduct, testing, templates |

---

## Ways to contribute

Pick the path that matches your issue. Only the **skill** row requires the full bundle under [Skill bundle standard](#skill-bundle-standard).

| Type | What you change | Typical issue label | Before coding | Verify locally |
| :--- | :--- | :--- | :--- | :--- |
| **New skill** | `skills/<category>/<name>/`, `docs/skills/`, templates | `skill request`, `enhancement` | New Skill Proposal or approved issue | Bundle test + `pytest tests/test_skill_issuer.py` (see [TESTING.md](docs/TESTING.md)) |
| **Skill upgrade** | Existing bundle under `skills/` | `skill upgrade`, `enhancement` | Skill Upgrade issue | Bundle test + catalog/docs as needed |
| **Documentation** | `docs/`, `README.md`, `CONTRIBUTING.md` | `documentation` | Documentation Fix issue | Links valid; tone consistent |
| **Core framework** | `skillware/core/`, framework `tests/` | `core framework`, `enhancement` | Framework Feature issue | `pytest tests/`; update usage docs if API changes |
| **CLI** | `skillware/cli.py`, `docs/usage/cli.md` | `cli` | CLI issue | `pytest tests/test_cli.py` when relevant (`list`, `doctor`, `test`, `paths`, `examples`, menu); `pytest tests/test_config.py` when config paths or `.skillware.yaml` persistence changes |
| **Examples** | `examples/*.py`, agent loops, examples index | `examples` | Examples issue | Script runs; `pytest tests/test_registry_docs.py` when index changes; `pytest tests/test_skill_docs.py` when catalog provider snippets change |
| **Packaging** | `pyproject.toml`, `MANIFEST.in`, wheel | `packaging` | Packaging issue | `scripts/wheel_smoke_test.py` after wheel build (see [TESTING.md](docs/TESTING.md#packaging-smoke-test)) |
| **Bug fix** | Paths named in issue | `bug` | Bug Report | Reproduction or failing test |
| **Good first issue** | Usually docs, tests, or small fixes | `good first issue` | Read acceptance criteria literally | Checklist for underlying type above |
| **RFC / large change** | Architecture, manifest contract | `discussion`, `core framework` | RFC issue | Per RFC scope |

**Skills remain the primary contribution we expect**, but every type above should follow [Getting started](#getting-started), [Universal expectations](#universal-expectations), and [Pull request process](#pull-request-process).

---

## Getting started

### 1. Find or open an issue

Check [existing issues](https://github.com/ARPAHLS/skillware/issues) before starting work.

| Intent | Issue template |
| :--- | :--- |
| New capability in the registry | [New Skill Proposal](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| Upgrade an existing skill | [Skill Upgrade](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| Loader, adapters, `base_skill` | [Framework Feature](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| CLI (`list`, `test`, `doctor`, `examples`, menu) | [CLI](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| Runnable examples / agent loops | [Examples](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| PyPI wheel / install packaging | [Packaging](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| Docs only | [Documentation Fix](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| Incorrect behavior | [Bug Report](https://github.com/ARPAHLS/skillware/issues/new/choose) |
| Large or breaking design | [RFC](https://github.com/ARPAHLS/skillware/issues/new/choose) |

Issue chooser links: [CONTRIBUTING](CONTRIBUTING.md), [good first issues](https://github.com/ARPAHLS/skillware/issues?q=is%3Aopen+label%3A%22good+first+issue%22), [Skill Library](docs/skills/README.md). Labels are defined in [`.github/labels.json`](.github/labels.json) and synced automatically on merge to `main` (see [sync-labels workflow](.github/workflows/sync-labels.yml)).

**Label taxonomy:** Repo-wide labels describe contribution type or area (`bug`, `cli`, `security`, …). Registry **category** labels use the `cat:` prefix (`cat: office`, `cat: security`, …) so they never collide with repo-wide names — for example `security` is for vulnerabilities and trust-model work, while `cat: security` filters issues about skills under `skills/security/`. All `cat:` labels share one pastel color (`#E6D9F5`). Maintainers may add a `cat:` label when triaging skill issues and PRs.

Wait for maintainer feedback on non-trivial work before investing in a large PR.

Before writing docs, read the [glossary](docs/glossary.md).

### 2. Fork and clone

Fork [ARPAHLS/skillware](https://github.com/ARPAHLS/skillware) to your GitHub account, then clone your fork:

```bash
git clone https://github.com/<your-username>/skillware.git
cd skillware
git remote add upstream https://github.com/ARPAHLS/skillware.git
```

### 3. Sync and branch

```bash
git fetch upstream
git checkout main
git pull upstream main
git checkout -b feat/issue-<number>-short-description
```

### 4. Install dependencies

```bash
pip install -e ".[dev,all]"
```

For documentation-only PRs, `pip install -e ".[dev]"` is sufficient. For skill or framework work, use `[dev,all]` to match CI (optional `[agents]` for SDK examples — see [Install extras](docs/usage/install_extras.md)).

Prefer a dedicated venv for clone work — full setup, sanity check, and recovery: [TESTING.md — Clone dev setup](docs/TESTING.md#clone-dev-setup).

#### Editable vs PyPI on the same Python

Use **one install mode per interpreter** — editable **or** PyPI wheel, not both. Mixing `pip install -e ".[dev,all]"` from a clone with `pip install skillware` / `pip install -U skillware` on the same Python can leave orphan `skillware-*.dist-info` folders and make the CLI print `skillware None` / `vNone` ([#333](https://github.com/ARPAHLS/skillware/issues/333)).

**Before switching modes:**

```bash
python -m pip uninstall skillware -y
```

Then either editable (`pip install -e ".[dev,all]"` from the repo) or PyPI (`pip install skillware`). On Windows, prefer `py -3.13 -m pip` (or your target version) so you do not accidentally install into a different Python.

**If `pip uninstall` fails** (`uninstall-no-record-file`), run `skillware doctor --install` for copy-paste recovery commands, or use [`scripts/dev_install.ps1`](scripts/dev_install.ps1) / [`scripts/dev_install.sh`](scripts/dev_install.sh) from a clean repo checkout.

See [TESTING.md](docs/TESTING.md#clone-dev-setup) for clone dev setup and [TESTING.md](docs/TESTING.md) for the bundle / framework / maintainer / example model and pytest usage.

### 5. Implement and verify

Follow the table in [Ways to contribute](#ways-to-contribute), then [Pull request process](#pull-request-process).

---

## Universal expectations

These apply to **all** contributions, regardless of type.

### Code of conduct

Follow the [Agent Code of Conduct](CODE_OF_CONDUCT.md): deterministic skill outputs, documented dependencies, no malicious or deceptive code.

### Style

- **No emojis** in source code, documentation, commit messages, or PR titles.
- Use **Black** for formatting (CI runs `black --check`) and **Flake8** for linting (see [TESTING.md](docs/TESTING.md)).
- Core framework files (`skillware/**/*.py`) must include the standardized copyright notice and SPDX header (`# Copyright (c) 2026 ARPA Hellenic Logical Systems` and `# SPDX-License-Identifier: MIT`). Skill template files (`templates/python_skill/`) and community skills must include `# SPDX-License-Identifier: MIT` ([#416](https://github.com/ARPAHLS/skillware/issues/416)).
- Match existing naming, structure, and documentation tone in the files you touch.
- Use [glossary.md](docs/glossary.md) terms in new prose. Inclusive language: [inclusive-language.md](docs/contributing/inclusive-language.md). Do not global-replace `user` with `operator`.

### Scope

- Change only what the issue requires. Avoid unrelated refactors or drive-by edits.
- Do not bump the package version in `pyproject.toml` (or `CITATION.cff` `version` / `date-released`) unless the issue or a maintainer explicitly requests it (skill-only PRs typically do not version the framework). See [Maintainer: cutting a framework release](#maintainer-cutting-a-framework-release).
- When a PR changes **user-visible behavior** (framework features, new or changed skills, breaking fixes, CLI or documentation users rely on), add entries under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md) in the same PR (Keep a Changelog sections: Added / Changed / Fixed / Removed). Do not add version headers or publish releases; maintainers cut releases.
- Skill-only PRs that will not ship in the next PyPI release may omit a CHANGELOG entry; ask on the issue or use maintainer judgment.

### Tests and CI

- Add or update tests in the correct layer when behavior changes (see [TESTING.md](docs/TESTING.md)).
- **Skill bundle test** — `skills/<category>/<name>/test_skill.py` (required for new skills; ships in the wheel; runs in CI via `pytest skills/`).
- **Framework test** — `tests/test_*.py` at repo root (loader, CLI, issuer rules, doc-drift guards).
- **Maintainer skill test** — optional `tests/skills/<category>/test_<name>.py` for extra loader or edge-case coverage.
- **Usage examples** — `examples/*.py` are not tests and are not run in CI.
- **GitHub Actions** runs two jobs on every PR (see [`.github/workflows/ci.yml`](.github/workflows/ci.yml)):
  - **`build`** — editable install `pip install -e ".[dev,all]"`, then `python -m black --check .`, `flake8 .`, **`pytest skills/`** (bundle tests), **`pytest tests/`** (framework + maintainer tests).
  - **`wheel-smoke`** — builds a wheel, installs it in a fresh venv (base deps only), runs **`scripts/wheel_smoke_test.py`** to verify every bundled registry skill ships correctly. See [Packaging smoke test](docs/TESTING.md#packaging-smoke-test).
- Do not add per-skill pip lines or hardcoded skill paths to `.github/workflows/ci.yml`.
- Run locally before opening a PR:

  ```bash
  python -m black --check .
  python -m flake8 .
  python -m pytest skills/
  python -m pytest tests/
  ```

  Bundle tests can also be run with `skillware test` (see [CLI reference](docs/usage/cli.md#skillware-test)); requires `[dev]` or `[dev,all]`.

  For a single skill:

  ```bash
  python -m pytest skills/<category>/<skill_name>/test_skill.py
  ```

  Or: `skillware test <category>/<skill_name>`.

- Install packages from that skill's `manifest.yaml` `requirements` when they are not covered by `[all]`. After adding a skill with new third-party deps, run `python scripts/sync_extras.py` (see [Install extras](docs/usage/install_extras.md)).
- Wait for GitHub Actions CI to pass before requesting review.

### Pull request template

Use the [pull request template](.github/PULL_REQUEST_TEMPLATE.md). Complete the **New or updated skill** section only when this PR adds or changes files under `skills/`.

Before requesting review, verify your PR template checklist:

- Select the correct **change type** (skill, documentation, framework, bug fix).
- Confirm **local `flake8`, `black` and `pytest`** pass (both `pytest skills/` and `pytest tests/`).
- Add a **CHANGELOG** entry under `[Unreleased]` when the change is user-visible.
- Fill only the checkboxes that truthfully apply; do not leave unchecked defaults.

### AI agents and operators

Agents must follow [Agent Contribution Workflow](docs/contributing/ai_native_workflow.md). Human operators: approve the agent's plan before implementation, verify tests, and own the fork, commit, and PR. The operator remains responsible for the merged diff.

---

## Pull request process

1. **Link an issue** — Reference it in the PR description (`Fixes #123` or `Refs #123`).
2. **Fork and branch** — Work on a feature branch, not `main` of the upstream repo.
3. **Implement** — Use the checklist for your contribution type ([Ways to contribute](#ways-to-contribute)).
4. **Verify locally**:

   ```bash
   python -m black --check .
   python -m flake8 .
   pytest skills/
   pytest tests/
   ```

   Or `skillware test` for bundle tests (see [CLI reference](docs/usage/cli.md#skillware-test)).

   For skill work, also run:

   ```bash
   pytest skills/<category>/<skill_name>/test_skill.py
   pytest tests/test_skill_issuer.py
   ```

   Or `skillware test <category>/<skill_name>` for the bundle test only.

5. **Commit** — Clear imperative message, no emojis; include issue reference when appropriate. Do not add AI tools in `Co-authored-by:` trailers (see [Agent Code of Conduct](CODE_OF_CONDUCT.md#contribution-process)).
6. **Changelog** — If the PR is user-visible, add lines under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md) before opening the PR.
7. **Push** to your fork and open a PR into `ARPAHLS/skillware` `main`.
8. **CI** — Ensure checks pass; address review feedback on the same branch.

### Skill-specific steps (in addition to the above)

1. Copy or align with `templates/python_skill/`.
2. Create `skills/<category>/<skill_name>/` with the full bundle (see [Skill bundle standard](#skill-bundle-standard)).
3. Add `docs/skills/<category>/<skill_name>.md`, a row in `docs/skills/<category>/README.md`, a row in [docs/skills/README.md](docs/skills/README.md), and a link in [docs/sitemap.md](docs/sitemap.md).
4. When adding or renaming a runnable script under `examples/`, update [examples/README.md](examples/README.md) in the same PR, then copy it to `skillware/data/examples_README.md` (the packaged copy; a test fails if they differ).
5. Confirm `SkillLoader.load_skill("<category>/<skill_name>")` works or document required packages and environment variables.

---

## Skill bundle standard

Skills you submit are reviewed for origin and quality, not sandboxed at runtime — operators run them in their own process. Understand the [skill trust model](docs/security/skill-trust-model.md) before designing a skill's behavior.

Every registry skill lives in `skills/<category>/<skill_name>/` and **must** include the files below. This is the detailed standard for the **skill** contribution type.

### Skill anatomy (vocabulary)

Checklists below use **file names**; each file implements a **role**. The [README Mission](README.md#mission) summarizes the core roles; full reference: [docs/introduction.md — Skill anatomy](docs/introduction.md#skill-anatomy). Terms: [glossary.md](docs/glossary.md).

| Role | v0 file(s) | Required |
| :--- | :--- | :---: |
| **Contract** | `manifest.yaml` | Yes |
| **Effect** | `skill.py` (+ effect modules in the same folder) | Yes |
| **Directive** | `instructions.md` | Yes |
| **Assurance** | `test_skill.py` | Yes (registry) |
| **Presentation** | `card.json` | Recommended |
| **Corpus** | `kb/`, `data/`, bundled knowledge files | Optional |
| **Reference** | `schemas/`, maps, in-bundle spec fixtures | Optional |
| **Interface** | `skillware/core/loader.py` adapters | Framework (not in bundle) |

**Effect modules** (for example `workflow.py`, `budget.py`) are imported by `skill.py`—implementation detail, not a separate required file. **Corpus tooling** (for example `maintenance/`) refreshes Corpus offline and is not loaded by `execute()`.

### 1. `manifest.yaml` (Contract)

Defines the tool interface, execution taxonomy, safety constitution, dependencies, and issuer attribution.

**Required fields and sections:**

- `name` — registry skill ID in `category/skill_name` form; **must match** the folder path under `skills/` (same string as `SkillLoader.load_skill(...)` and the CLI `ID` column). Do not use a short name alone (for example `pdf_form_filler` without the `office/` prefix). The loader emits `SkillwareIdentityWarning` when a registry-layout skill (`<skill_root>/<category>/<skill_name>/`) has a missing or mismatched `name` (warn-only in v1; may become an error later). Flat private layouts (`<skill_root>/<skill_name>/`) skip this check. Enforced in CI via `tests/test_registry_identity.py` — mismatched or duplicate `manifest.name` blocks merge (#280).
- `version`, `description`
- `tier` — deployment tier: `core` (zero external paid cloud API dependencies; local compute), `cloud` (uses cloud API endpoints or hosted models), or `enterprise` (requires enterprise credentials, on-prem infrastructure, or KMS). All bundled OSS repository skills are `tier: core`.
- `shape` — execution archetype:
  - `atomic`: single-step tool execution returning a deterministic output.
  - `workflow`: multi-step orchestrated pipeline with distinct internal stages.
  - `middleware`: interceptor that inspects, sanitizes, or gates inputs/outputs before reaching models or tools.
  - `stream`: streaming event processor handling continuous or chunked metrics/telemetry.
- `target` — list of execution substrates (`software`, `hardware`, `bioware`). Pure software skills specify `[software]`. Robotics, edge devices, or sensor skills include `hardware`. Wetware or biosensor skills include `bioware`.
- `tags` — curated semantic and domain discovery keywords (see [Tag policy and guidelines](#tag-policy-and-guidelines) below).
- `issuer` — see [Issuer attribution](#issuer-attribution); `name` and `email` required, `github` and `org` optional
- `short_description` — optional one-line summary (~80 chars) shown in `skillware list` when present. Keep it accurate and searchable (the problem the skill solves); do not keyword-stuff.
- `parameters` — valid JSON Schema for LLM tool calling
- `constitution` — safety boundaries enforced at the prompt level
- `requirements` — when external packages are needed (for example `requests`, `pandas`). Use PEP 508 strings; add version specifiers (for example `web3>=6.0.0`) when the skill depends on a minimum package version — `SkillLoader.load_skill()` validates pins at load time (see [Install extras](docs/usage/install_extras.md#loader-behavior)).

#### Tag policy and guidelines

Every skill manifest must adhere to the catalog tag governance policy (enforced in CI via schema validation and `tests/test_registry_identity.py`):
1. **Quantity limit:** Minimum 2 and maximum 10 tags per skill (`maxItems: 10`). Recommended: 3 to 6 focused tags.
2. **Character format:** Strict lowercase alphanumeric, hyphens, and underscores matching `^[a-z0-9_-]+$`. No spaces, uppercase letters, or special characters.
3. **No duplicates:** Every tag in a manifest must be unique. Duplicate tags cause schema validation failures.
4. **Avoid semantic duplicates and synonym stuffing:** Do not repeat synonyms or closely overlapping variants (e.g. do not include both `presentation` and `deck`, or `slides` and `slide_deck`). Select the single canonical keyword for that concept.
5. **Domain and category guidelines:** Tags must describe specific capabilities, vertical regulations, protocols, or execution surfaces. Use the recommended seed pools below as guidance for your skill's category:
   - **Compliance:** Regulatory frameworks, statutory acronyms, privacy standards (e.g. `[mica, crypto, compliance, regulation, eu]`, `[pii, privacy, masking, gdpr, redaction]`, `[tos, legal, compliance, contracts, scraping, robots_txt]`).
   - **Security:** Attack surfaces, defensive layers, forensic methods (e.g. `[security, prompt_injection, firewall, safety]`, `[ui_safety, phishing, dark_patterns, vision]`, `[deepfake, audio, video, forensics, security]`).
   - **DeFi:** Blockchain protocols, EVM actions, security audits (e.g. `[web3, evm, ethereum, rpc, blockchain]`, `[web3, evm, transaction, signing, wallet]`, `[web3, security, erc20, honeypot, token]`).
   - **Finance:** Financial crimes, statutory filings, corporate verification (e.g. `[aml, sanctions, forensics, web3, compliance]`, `[kyc, companies_house, uk, corporate, filings]`).
   - **Office:** Document types, productivity workflows, browser interactions (e.g. `[pdf, form_filling, documents, acrobat]`, `[email, gmail, google_workspace, draft]`, `[forms, browser, automation, mapping]`).
   - **Creative:** Media processing, generation formats, presentation decks (e.g. `[image, segmentation, background_removal, vision]`, `[presentation, slides, pptx, powerpoint]`).
   - **Data Engineering:** Ingestion formats, telemetry standards, data synthesis (e.g. `[telemetry, normalization, metrics, streaming, iot, sensors]`, `[clustering, novelty, embeddings, data_mining]`, `[synthetic_data, generation, testing, mock]`, `[web, scraping, semantic, proxy, markdown]`).
   - **Monitoring:** Observability metrics, budgeting, loop control (e.g. `[kpi, metrics, evaluation, quality, gate]`, `[rate_limit, token_bucket, cost_control, quota]`).
   - **Optimization:** Context management, token reduction, prompt refinement (e.g. `[context, token_count, llm, pruning]`, `[prompt_engineering, compression, refinement, llm]`).
   - **Dev Tools:** Software development lifecycle, debugging, repository interaction (e.g. `[github, git, issue, debugging, agent]`).
   - **Linguistics:** Dialects, natural language registers, localized slang (e.g. `[nlp, slang, korean, translation, linguistics]`).
   - **Wellness:** Coaching boundaries, psychoeducation, crisis guardrails (e.g. `[wellness, coaching, mindfulness, reflection]`).
6. **Anti-patterns to avoid:**
   - Do not use generic filler tags like `[tool, ai, python, skill, helper, utility]` that dilute discovery.
   - Do not repeat variations of the exact same word (e.g. `[form, forms, forming]`).
   - Do not include personal names or organization names in tags (use the `issuer` block instead).
7. **Maintainer Stewardship Model:**
   - Contributors propose baseline tags and taxonomy fields in new skill proposals.
   - During code review and subsequent version bumps, maintainers audit and curate tags against the catalog to maintain cohesion, eliminate synonym sprawl, and keep discovery sharp.

**Optional but common:**

- `env_vars` — API keys and configuration (never hardcode secrets in `skill.py`); read them with `self.credential(name)` (config first, then env); document names on the catalog page and link to [API keys for skills](docs/usage/api_keys.md)
- `category`, `outputs`, `presentation` — when they clarify the skill contract. Use **`outputs:`** with named keys (never legacy singular **`output:`**).

**Example (Manifest v2):**

```yaml
name: category/generic_hello
version: 1.0.0
tier: core
shape: atomic
target:
  - software
tags:
  - greeting
  - localized
  - text
description: A friendly greeting skill.
issuer:
  name: Your Name
  email: you@example.com
  github: your_github_username
  org: YOUR ORG
parameters:
  type: object
  properties:
    name:
      type: string
  required:
    - name
constitution: |
  1. Do not greet offensive names.
  2. Always maintain a polite tone.
requirements:
  - requests
```

### 2. `skill.py` (Effect)

- Define **exactly one** concrete subclass of `BaseSkill` per skill file. `SkillLoader.load_skill()` discovers it automatically as `bundle["class"]` (see `SkillLoader.get_skill_class()`).
- Implement deterministic Python logic; inherit from `BaseSkill`.
- Expose the bundle manifest via `@property def manifest(self) -> Dict[str, Any]: return self.load_manifest_from_dir(os.path.dirname(__file__))` (template: `templates/python_skill/skill.py`).
- Accept a dictionary of inputs; return a JSON-serializable dictionary.
- Catch internal errors and return a structured error report; do not crash the host agent.
- Do **not** print to stdout or stderr for normal operation.
- Do **not** embed open-ended LLM code generation as the skill implementation.
- When you change the JSON shape returned by `execute()`, update `card.json` output fields (if present) and the matching fixture under `tests/fixtures/card_ui_schema/` in the same PR.

### 3. `instructions.md` (Directive)

The primary guide for the host LLM. Skill instructions should be a concise, append-only block focusing on this skill's context rather than assigning an overarching persona (host agents and LLMs already have their own system prompts).

- **Prefer skill context**: Open with what the skill does, its registry ID (`category/skill_name`), deterministic behavior, and key limits.
- **When to invoke / when not to invoke**: Clearly explain primary use cases and anti-patterns.
- **Outputs and errors**: Detail how to interpret returned fields (`image_base64`, paths, structured dicts) and handle error states.
- **Avoid persona starters**: Avoid opening with "You are an agent equipped with...", "You are an expert...", or narrative personality instructions that can conflict when multiple skills are appended to context.
- Keep prompts and persona here, not in `skill.py`.

### 4. `card.json` (Presentation)

- Recommended for every registry skill; all bundled skills under `skills/` ship one.
- Describes UI presentation (`name`, `description`, `icon`, `ui_schema`, and similar).
- When present, include an `issuer` object that matches `manifest.yaml` (`name` and `email` at minimum; copy `github` and `org` when used).
- For output cards (`ui_schema.type` = `card`), each `ui_schema.fields[].key` must be a dot path into the JSON returned by `execute()` (for example `metadata.wallet_address`, `preview.you_pay`). Update `card.json` in the same PR when you change the output shape.
- Add or refresh a representative output fixture at `tests/fixtures/card_ui_schema/<category>__<skill_name>.json` (one object or a `{"samples": [...]}` list when multiple execute paths surface different fields). CI validates keys via `tests/test_card_ui_schema.py` (#199).

### 5. `test_skill.py` (Assurance)

- **Required** for every new registry skill (template: `templates/python_skill/test_skill.py`; enforced by `tests/test_skill_issuer.py`).
- Unit tests for schema compliance and deterministic execution paths (offline; mock externals).
- Ships inside the skill bundle via `pip install skillware`.
- Run: `pytest skills/<category>/<skill_name>/test_skill.py` or `skillware test <category>/<skill_name>`
- Optional extra depth for maintainers: `tests/skills/<category>/test_<skill_name>.py` — see [TESTING.md](docs/TESTING.md).
- Mock network calls and first-run model downloads in bundle tests.

### Optional bundle assets

Not required for every skill. When present, document them on the catalog page under **Bundle layout** (see [skill usage template](docs/usage/skill_usage_template.md)).

- **Corpus** — `kb/`, `data/`, or other versioned knowledge files the Effect reads at runtime.
- **Reference** — `schemas/`, terminology maps, or in-bundle fixtures that define the public contract or demos.
- **Effect modules** — additional `.py` files imported only by `skill.py` (not separate registry roles).
- **Corpus tooling** — offline maintenance scripts (not loaded by `execute()`); keep out of the Effect import path unless intentional.

### Packaging (PyPI and `pip install`)

Registry skills are shipped inside the `skillware` wheel. Per-skill layout uses `manifest.yaml` and packaging hooks below — not per-skill edits to CI.

- Add an empty `__init__.py` in `skills/<category>/` when you introduce a **new category**, and in `skills/<category>/<skill_name>/` for each new skill directory (enforced by `tests/test_skill_issuer.py`).
- Non-Python files (`manifest.yaml`, `instructions.md`, `card.json`, data files) are included automatically via `MANIFEST.in` and `[tool.setuptools.package-data]` (`skills = ["**/*"]`).
- Confirm `SkillLoader.load_skill("<category>/<skill_name>")` works from the repo root. CI **wheel-smoke** verifies every bundled skill from a clean `pip install` of the built wheel; run [`scripts/wheel_smoke_test.py`](scripts/wheel_smoke_test.py) locally when changing packaging, `MANIFEST.in`, or skill bundle layout (see [TESTING.md](docs/TESTING.md#packaging-smoke-test)).

**Manifest `requirements` and optional extras**

- List runtime packages in the skill's `manifest.yaml` `requirements` (source of truth for loaders and docs).
- **Unpinned** entries (for example `requests`) — loader checks the importable module exists.
- **Pinned** entries (for example `rembg>=2.0.0`) — loader also verifies the installed distribution satisfies the specifier before `skill.py` runs. Pin when API or behavior breaks across versions; unpinned is fine for stable deps.
- Run `python scripts/sync_extras.py` after changing manifests — it regenerates category, per-skill, and `[all]` rows in `pyproject.toml`. Update the hand-maintained tables in [Install extras](docs/usage/install_extras.md) in the same PR; CI guards them via `tests/test_extras_sync.py::test_install_extras_guide_matches_pyproject`.
- Core already includes `requests`, `pyyaml`, and `beautifulsoup4` (manifests may say `bs4`); the sync script omits core packages from extras automatically.
- Hand-maintained extras (`dev`, `gemini`, `claude`, `openai`, `bedrock`, `agents`) stay above the generated block in `pyproject.toml`.
- Contributors and CI install skill runtime deps with `pip install -e ".[dev,all]"`; add `[agents]` when running SDK examples locally.

### 6. `docs/skills/<category>/<skill_name>.md` (catalog page)

- Human-readable documentation linked from the [Skill Library](docs/skills/README.md) and the category hub `docs/skills/<category>/README.md`.
- Include **ID**, **Issuer**, the Manifest v2 metadata block as a scannable bulleted list (**Version**, **Tier**, **Shape**, **Target**, **Tags** inside `<!-- skill-doc-meta:begin --> ... <!-- skill-doc-meta:end -->`), and **Recommended install** (`pip install "skillware[<category>_<skill>]"` — see [install_extras.md](install_extras.md)) near the top.
- Include the **intent** block (`<!-- skill-intent:begin -->`) with **Solves**, **Works with**, and **Runtime** lines so search and GitHub can match operator queries. Keep wording accurate; do not stuff keywords.
- Describe capabilities, prerequisites, arguments, and limitations.
- If the skill calls external services, list its environment variables in a short table and link to [API keys for skills](docs/usage/api_keys.md). Do not duplicate the full setup guide on the skill page.
- Add a **Usage Examples** section with runnable snippets for Gemini, Claude, OpenAI, DeepSeek, and Ollama (prompt mode). Follow [skill usage example template](docs/usage/skill_usage_template.md) and link to [usage guides](docs/usage/README.md) and [agent loops](docs/usage/agent_loops.md).
- Add a **Skill history** section before the statutory / enterprise disclaimers: a table of notable commits that touched the skill bundle or catalog page. Link each commit SHA and list contributors as linked GitHub usernames (`[@username](https://github.com/username)`). Append a row when you ship a skill update in the same PR. Note for contributors and maintainers: do **not** push piecemeal commit-link chore commits immediately after every individual squash-merge. Reconciling squash-merge commit SHAs on `main` is consolidated into maintainer release bump chores when cutting a framework release.
- **Regulatory / statutory knowledge skills** (for example MiCA, GDPR, EU AI Act): add a **Statutory knowledge notice** (`## Statutory knowledge notice`) immediately above **Enterprise disclaimer**, mirror the snapshot date and informational framing in `instructions.md` and `manifest.yaml` `constitution`, and expose `statutory_snapshot` on catalog cards when useful. Pattern: [templates/python_skill/README.md](templates/python_skill/README.md#regulatory-statutory-knowledge-skills) ([#397](https://github.com/ARPAHLS/skillware/issues/397)).

Do **not** add `skills/<category>/README.md` inside the runtime registry. Category landing pages belong under `docs/skills/<category>/README.md` so `SkillLoader.load_skill()` IDs stay stable.

### 7. Registry index row

- Add or update the skill table in `docs/skills/<category>/README.md` (Skill, ID, Version, Issuer, Description) **and** [docs/skills/README.md](docs/skills/README.md) (Skill, ID, Shape, Version, Issuer, Description). Set **Version** to `` `x.y.z` (DD Mon YYYY) `` from the manifest and the release/merge date.
- Add the catalog page and hub to [docs/sitemap.md](docs/sitemap.md).
- New top-level category: also add a row to the root README category table and a hub at `docs/skills/<category>/README.md`.

### Issuer attribution

The manifest is the **source of truth** for issuer data. Use real contact details in everything under `skills/`—not template placeholders (`Your Name`, `you@example.com`, `YOUR ORG`, and similar).

| Field | Required | Notes |
| :--- | :--- | :--- |
| `issuer.name` | Yes | Display name of the contributor or maintainer |
| `issuer.email` | Yes | Contact email for the skill author |
| `issuer.github` | No | GitHub username without `@` |
| `issuer.org` | No | Optional affiliation / design-ownership org (see [Issuer org](#issuer-org)) |

Registry-wide issuer rules are enforced in `tests/test_skill_issuer.py` (skills under `skills/` only; templates are excluded).

### Issuer org

`issuer.org` is an **optional single string** for affiliation or design ownership — not necessarily who wrote every line of code. Individual credit stays in `issuer.name`, `email`, and `github`. Omit `org` when no org applies. Use comma-separated values when multiple orgs apply (for example `ARPAHLS, AO`).

| Situation | `issuer.org` | Catalog Issuer line |
| :--- | :--- | :--- |
| **ARPA-maintainer / ARPA-audited skill** | `ARPAHLS` | `[@author](…) ([@ARPAHLS](…))` |
| **Third-party–driven skill** | contributor org or omit | `[@author](…) ([AO](https://github.com/0x-AO-Protocol))` or author only |
| **Co-affiliation (e.g. ARPAHLS + AO)** | `ARPAHLS, AO` | `[@author](…) ([@ARPAHLS](…), [AO](https://github.com/0x-AO-Protocol))` |

Separate multiple orgs with a comma in the single `org` string (for example `org: ARPAHLS, AO`). Match the catalog **Issuer** line to the manifest value.

---

## Skill categories

Place each skill under one top-level directory under `skills/`. Use an existing category when it fits.

| Category | Purpose | Examples in registry |
| :--- | :--- | :--- |
| `creative` | Image processing, media editing, and creative utilities | `bg_remover`, `deck_builder` |
| `compliance` | Privacy, policy, and regulatory guardrails | `pii_masker`, `mica_module`, `tos_evaluator` |
| `data_engineering` | Datasets, generation, and ETL-style tooling | `synthetic_generator`, `novelty_extractor`, `semantic_web_proxy` |
| `defi` | On-chain ops, trading, and agent wallet management | `evm_tx_handler` |
| `dev_tools` | Developer workflows, repo tooling, and coding | `issue_resolver` |
| `finance` | Fintech, blockchain, payments, and financial services | `wallet_screening`, `uk_companies_house_handler` |
| `linguistics` | Language adapters and internet-register lexicons | `korean_slang` |
| `office` | Documents, desktop work, and productivity automation | `pdf_form_filler`, `gmail_handler` |
| `optimization` | Middleware, efficiency, and token economics | `prompt_rewriter`, `context_optimizer` |
| `monitoring` | Agent loop observability, budget gates, and task control | `token_limiter`, `kpi_gate` |
| `networking` | Transport, egress routing, and connectivity middleware | `geo_ip_rotator` |
| `security` | Defenses for untrusted input reaching logical systems | `prompt_injection_firewall`, `deceptive_ui_guard` |
| `wellness` | Coaching guardrails and mental health support | `mental_coach` |

### Choosing a category

The table above is **illustrative**, not a closed list. When contributing a new skill, pick the category whose purpose best matches the skill's primary function.

Registry IDs are always `category/skill_name` from the folder path and must match the `name` field in `manifest.yaml` (same string as `SkillLoader.load_skill(...)` and the CLI `ID` column). For the live registry, see [Skill Library](docs/skills/README.md).

**New top-level category?** Open an issue and discuss with maintainers **before** adding a folder — do not create `skills/<new_category>/` in a pull request without that agreement.

When a new top-level category lands under `skills/`, update this table and the category dropdown in [`.github/ISSUE_TEMPLATE/01_skill_proposal.yml`](.github/ISSUE_TEMPLATE/01_skill_proposal.yml) in the same PR. Add a matching `cat: <category>` entry to [`.github/labels.json`](.github/labels.json) (same pastel color as other `cat:` labels; never use the bare folder name as a repo-wide label). Update `REGISTRY_CATEGORIES` in [`tests/test_github_labels.py`](tests/test_github_labels.py) in the same PR. Add `docs/skills/<category>/README.md`, a root README category table row, and a [sitemap](docs/sitemap.md) section. Labels sync via CI on merge to `main`. Do not add a `README.md` under `skills/<category>/`.

---

## Deprecation lifecycle & capability sunsetting

Retiring a bundled skill, category, or core API contract follows a structured two-phase window so downstream hosts are never broken silently:

1. **RFC requirement:** Open an RFC using `.github/ISSUE_TEMPLATE/05_rfc.yml` explaining why the capability is being retired, what replaces it, and the target versions for Phase 1 and Phase 2.
2. **Phase 1 — Warning & visibility reduction (minimum one minor release, e.g. `v0.6.x`):**
   - Keep the bundle operational so existing callers do not break mid-minor.
   - Set `deprecated: true` and `deprecation_notice` in the skill's `manifest.yaml`.
   - `SkillLoader.load_skill()` emits `SkillwareDeprecationWarning` (subclass of `FutureWarning`).
   - `skillware list` hides deprecated skills by default (pass `--include-deprecated` / `--all` to view them).
   - Add a deprecation banner to `docs/skills/<category>/<skill>.md` pointing to the RFC and any replacement.
3. **Phase 2 — Complete removal (next scheduled minor release, e.g. `v0.7.0`):**
   - Delete `skills/<category>/<skill>/` and `docs/skills/<category>/<skill>.md`.
   - Remove the skill's extra from `pyproject.toml` (`sync_extras.py`), `docs/usage/install_extras.md`, `docs/usage/agent_loops.md`, `docs/sitemap.md`, `docs/skills/README.md`, and `tests/fixtures/card_ui_schema/`.
   - **Category dissolution:** When the last skill in a category is removed, delete `skills/<category>/` and `docs/skills/<category>/`, and remove the category from `README.md`, `docs/skills/README.md`, `docs/sitemap.md`, and `.github/labels.json`.

## What to avoid

- **God skills** — One skill that does everything; split into focused capabilities.
- **Hardcoded models** — Do not hide prompts in `skill.py`; use `instructions.md`.
- **Vendor lock-in** — Prefer standard Python over framework-specific wrappers in skill logic.
- **Environment leaks** — No API keys in source; document `env_vars` in the manifest.
- **Placeholder issuers** — No template names or emails in committed registry skills.
- **Unrequested version bumps** — Do not change `pyproject.toml` version in routine skill PRs.

---

## Safety and security

- Skills that touch real-world assets (wallets, email, production APIs) should support a **dry run** or read-only mode when feasible. High-risk skills (on-chain transfers, wallet operations) should use preview and confirmation flows before sending transactions; read each skill's instructions before enabling live keys.
- Sanitize inputs in `skill.py` before external calls.
- Respect the skill `constitution` in both code and documentation.
- Malicious or deceptive contributions may be rejected and blocked from the project.
- **Registry review is not runtime isolation.** Passing maintainer review means a skill's *origin* is trusted; it does not sandbox the skill. All skills run in the host process regardless of tier. See the [skill trust model](docs/security/skill-trust-model.md).

---

## Legal notice and code ownership

By submitting a Pull Request to this project, you explicitly certify, represent, and agree that:

1. **Original Authorship & Authority:** The contribution is your own original creation, or you have verified that you possess the full legal authority and rights to submit it under the project's existing [MIT License](LICENSE).
2. **Permanent Irrevocable License:** You grant ARPA Hellenic Logical Systems and project maintainers a permanent, worldwide, non-exclusive, royalty-free, irrevocable, and sublicensable license to use, modify, adapt, prepare derivative works of, publicly display, publish, and distribute your code across all present and future releases of Skillware.
3. **Non-Revocability:** You understand and agree that once merged into the repository, contributions cannot be retroactively revoked, clawed back, or forced to be deleted from git commit history or distribution packages.
4. **Patent Non-Assertion:** You grant a royalty-free, perpetual patent license covering any patent claims you own, control, or license that are necessarily infringed by your contribution when combined with Skillware.
5. **No Malicious Logic or Undeclared Telemetry:** You warrant that your submission does not contain malicious logic, unauthorized credential exfiltration routines, hidden telemetry backdoors, or undisclosed third-party proprietary materials. All runtime credentials must be declared via manifest `env_vars` and resolved through `BaseSkill.credential()`.
6. **Third-Party Rights & Contributor Responsibility:** You represent and warrant that your submission does not copy, incorporate, or infringe upon any confidential, proprietary, or copyrighted code from your employer, former employers, or third parties without explicit authorization. You acknowledge that you remain personally responsible and legally liable for any willful misrepresentation or intellectual property infringement in your contribution.

---

## Related documents

| Document | Purpose |
| :--- | :--- |
| [API keys for skills](docs/usage/api_keys.md) | Configuring credentials for skills that call external services |
| [SkillContext reference](docs/usage/skill_context.md) | Multi-skill host sessions, wire-schema adapters, auto-healing dispatch, stateless prompt caching, and audit hooks |
| [Agent Contribution Workflow](docs/contributing/ai_native_workflow.md) | Workflow written for contributing agents; operators supervise |
| [Repository profile guide](docs/contributing/issue_resolver_profile.md) | Adapt a template and preview repository checks offline |
| [Glossary](docs/glossary.md) | Canonical terms (operator, host agent, skill bundle, anatomy roles) |
| [Inclusive language](docs/contributing/inclusive-language.md) | Khronos-aligned wording; exceptions |
| [TESTING.md](docs/TESTING.md) | Black, Flake8, Pytest, local CI parity |
| [Agent Code of Conduct](CODE_OF_CONDUCT.md) | Behavioral expectations for humans and agents |
| [docs/introduction.md](docs/introduction.md) | Skill anatomy: Contract / Effect / Directive (+ Assurance, Corpus, Interface) |
| [docs/vision.md](docs/vision.md) | Project story, roadmap, and agent discoverability |
| [docs/skills/README.md](docs/skills/README.md) | Published skill catalog (library index) |
| [docs/sitemap.md](docs/sitemap.md) | Crawl map of category hubs and catalog pages |
| [templates/python_skill/](templates/python_skill/) | Boilerplate for new skills |
| [Pull request template](.github/PULL_REQUEST_TEMPLATE.md) | PR checklist |
| [Issue templates](.github/ISSUE_TEMPLATE/) | Bug, docs, skills, CLI, examples, RFC chooser |
| [`.github/labels.json`](.github/labels.json) | Repo-wide and `cat: <category>` label taxonomy (synced via CI) |
| [CHANGELOG.md](CHANGELOG.md) | Release history; contributors add under `[Unreleased]` |
| [CITATION.cff](CITATION.cff) | Preferred software citation (Zenodo concept DOI `10.5281/zenodo.21552745`) |
| [Security policy](SECURITY.md) | Reporting vulnerabilities |

### Maintainer: cutting a framework release

Routine contributor PRs must **not** bump the package version. Maintainers cut releases (chore / release PR or direct maintainer commit) and should keep version surfaces in sync:

| Touch | Every framework release? | Notes |
| :--- | :--- | :--- |
| `pyproject.toml` → `[project].version` | **Yes** | Source of truth for PyPI / `importlib.metadata` / `skillware --version` |
| `CHANGELOG.md` | **Yes** | Move `[Unreleased]` into `## [X.Y.Z] - YYYY-MM-DD`; leave a fresh empty `[Unreleased]` |
| `CITATION.cff` → `version`, `date-released` | **Yes** | Match the release tag/date. Keep the Zenodo **concept DOI** in `identifiers` stable — do not swap it for a version DOI |
| Skill docs (`docs/skills/<category>/<skill_name>.md`) → **Skill history** | **Yes (for all touched skills)** | Audit the **Skill history** table manually line-by-line during release cuts. Reconcile commit links to match actual squash-merge commits on `main`, and verify dates, descriptions, and contributors. Never leave template placeholders; compare against `git log --oneline -- skills/<category>/<name>` and `CHANGELOG.md` to ensure complete attribution. (Do not push piecemeal history chores after individual PR merges; batch them here). |
| GitHub Release + tag (`vX.Y.Z`) | **Yes** | Triggers Zenodo archive when GitHub–Zenodo is linked (#269). Paste release notes from `CHANGELOG.md` in the GitHub Releases UI — **do not commit** maintainer draft files such as `.github/RELEASE_*.md` to the public tree. |
| PyPI upload | **Yes** | After tag / CI as usual |
| `README.md` **Citing** example version | **Optional** | Only if an example pin (e.g. `0.4.7`) is present; otherwise “record the version you used” is enough |
| `skillware/version_policy.py` + `SECURITY.md` | **Only when support windows change** | Not every release |
| CLI / loader code | **Usually no** | Version is read from installed package metadata |
| Skill `manifest.yaml` `version` | **No** (unless that skill changed) | Skill versions are independent of the framework version |
| `docs/contributing/ai_native_workflow.md` / `CODE_OF_CONDUCT.md` | **No** | Not version bump surfaces |

#### Strict Manual Verification Policy for Maintainers
Maintainer release preparation and documentation curation must always be conducted through **manual, line-by-line inspection and editing**. Never use automated batch scripts to update documentation, changelogs, or skill histories. Comparing past commits (`git log -p -- <skill_dir>`) and `CHANGELOG.md` ensures zero template placeholders, accurate commit numbers, and precise author attribution across every catalog page.

### Maintainer: documentation sweeps and chore updates

During release cuts, framework upgrades, or periodic documentation sweeps, maintainers must ensure navigation and canonical documentation surfaces remain synchronized with repository changes:

| Surface | Trigger / Condition | Maintenance action |
| :--- | :--- | :--- |
| `docs/sitemap.md` | Any doc page, guide, operator config, provider doc, or category hub added, renamed, or moved | Add crawl link under the corresponding section so crawl trees and documentation indexes remain complete. |
| `docs/glossary.md` | New architectural concepts, runtime roles, Manifest v2 taxonomy primitives, or config terms introduced or changed | Add/update canonical definitions; audit repo-wide ripple effects (`README.md`, `CONTRIBUTING.md`, `introduction.md`, `vision.md`, `skill-trust-model.md`, `usage/`) to eliminate stale synonyms or mismatched vocabulary. |
| `docs/security/skill-trust-model.md` | Security invariants, resolution tiers, AST audits, hardware safety gates, or credential mechanisms updated | Keep trust guarantees, provenance tiers (`override`, `external`, `project`, `bundled`), and security checklists aligned. |
| `docs/TESTING.md` | New test suites, AST audits, linters, or CI workflows added | Keep test commands, local CI parity instructions, and environment requirements up to date. |
| `COMPARISON.md` | Empirical benchmark updates, framework parity changes, or core differentiators revised | Synchronize comparison telemetry, benchmark figures, and architectural tables. |

README Citing badge and `pyproject.toml` `[project.urls]` `DOI` already point at the concept DOI. Do not add `.zenodo.json` unless a Zenodo-only field is required (it would override CFF).

---

Thank you for helping make agent capabilities portable, safe, and reusable.
