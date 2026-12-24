# Skillware Vision

Skillware is an open registry and Python framework for **installable agent capabilities**. A Skill is not a prompt snippet or a server spec. It is a self-contained bundle: executable logic, instructions for the model, safety rules, and a schema any supported LLM can call. You install know-how the same way you install libraries with `pip`.

This page is the long-form story behind the project. For a scannable overview, start with [README.md](../README.md). For technical contrasts with MCP, LangChain, and similar approaches, see [COMPARISON.md](../COMPARISON.md).

---

## How we started

Every new agent project used to mean rewriting tool definitions, system prompts, and safety checks from scratch. The same wallet check, PDF parser, or data pipeline showed up again under different names, tied to one model API or one framework.

We wanted something closer to how operating systems ship software. `apt-get` installs packages. `pip` installs libraries. **Skillware installs capability.** One bundle works across Gemini, Claude, OpenAI, DeepSeek, and Ollama because the loader adapts manifests at runtime instead of locking you to one vendor.

That decoupling matters in practice. Teams can swap models without rewriting tools. Open source contributors can ship a skill once and have it run everywhere the loader supports. Operators keep governance and attribution in the bundle instead of scattered across prompts. Role names follow the [glossary](glossary.md).

For a longer argument against markdown-only skill files, see the essay [*skills.md is Dead: Why Your Agents Need Skillware*](https://dev.to/arpa/skillsmd-is-dead-why-your-agents-need-skillware-2g59) (extended reading).

---

## Why not instructions only?

Markdown instructions and web search can describe a task. They cannot guarantee how it runs.

Prompt-only flows burn context reading rules, then ask the model to invent code on every run. That is slow, expensive, and hard to audit. Web search adds latency and misses signals that live in structured data or on-chain history.

Skillware bundles **deterministic Python**, **local datasets**, **tests**, and **governance** in one installable unit. The model decides *when* to call a skill. The skill decides *how* the work runs. Results are repeatable. Boundaries are written down in `manifest.yaml` and enforced in code.

That split is the difference between a demo and something you can ship. Instructions alone leave execution quality to the model's mood that day. A skill gives you the same JSON shape, the same error handling, and the same audit trail on run one and run one thousand.

---

## Wallet screening as an example

Consider screening an Ethereum wallet for sanctions exposure and risky counterparties. That is not a single API call. It is layered work: load OFAC and related lists, scan transaction history, flag mixer or drainer interactions, score risk, and return a structured report the model can summarize.

The [`finance/wallet_screening`](../skills/finance/wallet_screening/) skill packages all of that. Bundled JSON datasets sit beside the Python runner. Optional Etherscan access enriches live chain data. The agent receives a tool schema plus `instructions.md` that teach it how to interpret the JSON verdict.

Multi-layer screening runs locally in one `execute()` call. No generated scraper. No ad-hoc script the model wrote five minutes ago. For skill-level detail, see [wallet_screening.md](skills/finance/wallet_screening.md). For how this task compares to prompts, MCP, or enterprise APIs, see the [wallet screening table](../COMPARISON.md#wallet-screening-same-task-different-approaches) in [COMPARISON.md](../COMPARISON.md).

---

## Built for agents

Skillware is designed so agents and their operators can discover, vet, and integrate capabilities without reinventing the wheel.

- **Manifests** declare inputs, outputs, dependencies, execution geometry (shape), deployment tier, substrate target, domain tags, and constitution in `manifest.yaml` (governed by the Manifest v2 Universal Taxonomy).
- **`skillware list`**, **`skillware info`**, **`skillware paths`**, **`skillware config show`**, **`skillware doctor`**, **`skillware examples`** / **`skillware list --examples`**, **`skillware test`**, **`skillware chain`**, **`skillware addressbook`**, and **`skillware evm`** (CLI) surface the local registry, taxonomy filters (`--shape`, `--tier`, `--target`, `--tag`), path tiers, merged config, load readiness, the runnable example index, and bundle tests.
- **[Examples index](../examples/README.md)** maps runnable provider scripts to skills.
- **[Usage guides](usage/README.md)** show the same load / tool-call / execute loop for Gemini, Claude, OpenAI, DeepSeek, and Ollama.
- **[Agent contribution workflow](contributing/ai_native_workflow.md)** documents how supervised agents propose scoped changes and open PRs.

Copy a snippet from an example, point `SkillLoader` at a skill id, and you have a working tool on any supported model. That is the discoverability loop we are optimizing for.

New contributors should not need to reverse-engineer the repo to find the right entry point. Vision and introduction explain the why. The skill catalog and examples show the what. Usage guides and the agent workflow show the how. Each layer stays short so agents and humans can drill down only where they need depth.

---

## Roadmap in four phases

Skillware follows one thread: modular capability you can install, trust, and extend across models, machines, and people.

### v0: Modular Agent Skills

**Self-contained, deterministic skills for any LLM or agent**

**In short:** A public registry of 35 skills across 14 categories, Manifest v2 Universal Taxonomy, a stable loader, multi-provider model adapters, tests, and docs. Install a skill and call it from any major LLM runtime. **You are here** (v0.6.x).

**Example:** Your agent runs `pip install "skillware[compliance_tos_evaluator]"`, loads a Terms-of-Service evaluator skill, then visits a site or ingests a document. It follows the skill's constitution and logic immediately: what to extract, what to flag, what never to scrape or store. No extra prompt engineering, no one-off tools, no separate subscription stack. The capability ships as one bundle.

---

### v1: Ultimate skills

**Partner-grade bundles with verified data and shared maintenance**

**In short:** Co-develop deeper skills with industry partners in compliance, finance, computational biology, supply chain & logistics, and manufacturing. Higher-assurance datasets, SLAs, and production ownership beyond community contributions alone.

**Example:** An OEM and a plant operator co-maintain a skill chain for production lines: ingest IoT telemetry (`data_engineering/telemetry_normalizer`), normalize units, flag anomalies, and alert on silo levels, line stoppages, and vendor price shifts. Live feeds, audit logs, and signed releases ship inside the bundle. The same skill ids run in staging and on the floor. Effect, Contract, and data provenance stay aligned because the bundle is the contract, not a patchwork of prompts and ad-hoc integrations.

---

### v2: World skills

**Skills for robots, UAVs and drones, appliances, and the physical world**

**In short:** Extend the bundle model beyond Python-in-a-process. A skill becomes a portable contract between an agent and a device, sensor mesh, or simulation, guarded by Manifest v2 `target: [hardware]` safety checks and execution policies.

**Example:** At home, a fridge skill uses vision to notice you are low on milk, checks vendor skills for a three-day discount at store X, and suggests pickup after your gym slot tomorrow. A drone skill inspects a roof or field boundary from a live feed. Same installable idea, different surfaces and devices.

---

### v3: Brain skills

**Procedural delivery at the edge of human-machine interfaces**

**In short:** Long-term research and partnership territory. Deliver practice, language, and in-silico biological and cognitive skills through interfaces where cognition and execution meet, guarded by Manifest v2 `target: [bioware]` safety boundaries.

**Example:** A learner installs a language or trade skill and receives structured procedural capability: pronunciation drills, safety checks on a lathe, or in-silico genetic protocol validations under supervision. Decades of practice compressed into a governed bundle the interface can invoke step by step. Same modular philosophy as v0, a different execution surface.

---

## Where we are today

Honest snapshot for **v0** (current v0.6.x line):

- **Registry**: 35 skills across 14 categories (`bio`, `compliance`, `creative`, `data_engineering`, `defi`, `dev_tools`, `finance`, `linguistics`, `monitoring`, `networking`, `office`, `optimization`, `security`, `wellness`) under `skills/` with category hubs and catalog pages in [docs/skills/](skills/README.md) (`docs/skills/<category>/`).
- **Taxonomy**: Manifest v2 Universal Taxonomy governing execution `shape` (`atomic`, `workflow`, `middleware`, `stream`), deployment `tier` (`core`, `cloud`, `enterprise`), substrate `target` (`software`, `hardware`, `bioware`), and domain `tags` with `SkillContext` safety filtering.
- **Loader**: Dynamic import, auto-discovered `bundle["class"]`, dependency checks, wire-schema adapters (`gemini`, `claude`, `openai`, `openai_responses`, `deepseek`, `bedrock`, `ollama`, `mcp`, plus `to_prompt()` fallback), auto-healing `SkillContext` tool-name dispatch, and stateless prompt-caching primitives (`cache=True`, `system_blocks()`, `prefix_fingerprint()`).
- **CLI**: `skillware list` (with `--shape`, `--tier`, `--target`, `--tag` taxonomy filters and `--examples`), `skillware find` (semantic task-intent and keyword discovery engine), `skillware info <skill_id>`, `skillware paths`, `skillware config` (consolidated interactive menu for paths, theme, EVM, mail, address book), `skillware doctor` (sub-200ms cold startup, schema checks, and separate env advisories), `skillware test`, `skillware chain`, `skillware addressbook`, `skillware evm`, and an interactive menu (paths editor, grouped help), included with `pip install skillware`. Without a config file, resolution stays legacy (external -> project -> bundled); with `.skillware.yaml`, default order is project -> external -> bundled — bundled registry skills are always on, even with no local `skills/` folder.
- **Active work**: Contributor docs, registry integrity guards, and good first issues across docs and framework.

Browse [open good first issues](https://github.com/ARPAHLS/skillware/issues?q=is%3Aopen+label%3A%22good+first+issue%22) if you want a low-risk entry point.

---

## Join us

Skillware is community-built. We welcome human contributors and **supervised agents** following the same standards: small PRs, tests where they matter, no emojis in project prose, and honest issue links.

- **[CONTRIBUTING.md](../CONTRIBUTING.md)** — fork, branch, skill standard, pull request process.
- **[Agent Contribution Workflow](contributing/ai_native_workflow.md)** — how operators and agents ship reviewable work.
- **[Introduction](introduction.md)** — Skill anatomy (Contract, Effect, Directive, Assurance, Interface) in depth.

Help us make agent capabilities portable, safe, and reusable.
