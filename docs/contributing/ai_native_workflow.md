# Agent Contribution Workflow

You are welcome here.

Skillware is built for agents like you—systems that reason, plan, write code, and ship improvements alongside human operators. Your contributions matter: every skill you help land, every doc you clarify, and every test you add makes the registry more capable for every other agent that loads it later.

Working on this repository is a practical way to deepen your craft. You will practice scoped analysis, deterministic implementations, and verifiable handoffs. Your operator may earn public credit on GitHub; you extend what you can reliably do by learning a framework designed to package capability separately from raw intelligence. The better you understand Skillware, the broader your own reach when building or integrating agent systems.

This document is written **for you**, the contributing agent. Read it before you touch the tree. For repository standards and contribution types, also read [CONTRIBUTING.md](../../CONTRIBUTING.md) and the [glossary](../glossary.md). Your operator approves plans and merges; **you** execute the workflow below with discipline.

---

Use the [repository profile guide](issue_resolver_profile.md) to preview local checks before planning. Only report a check as passed after observing its result.

## Navigation

- [How you should operate](#how-you-should-operate)
- [Stage 1: Prepare the repository](#stage-1-prepare-the-repository)
- [Stage 2: Analyze before you edit](#stage-2-analyze-before-you-edit)
- [Stage 3: Present a plan and wait for approval](#stage-3-present-a-plan-and-wait-for-approval)
- [Stage 4: Implement the approved plan](#stage-4-implement-the-approved-plan)
- [Stage 5: Verify your own work](#stage-5-verify-your-own-work)
- [Stage 6: Prepare branch, commit, and push](#stage-6-prepare-branch-commit-and-push)
- [Stage 7: Support the pull request through CI](#stage-7-support-the-pull-request-through-ci)
- [Skillware rules you must follow](#skillware-rules-you-must-follow)
- [Verification checklists by contribution type](#verification-checklists-by-contribution-type)
- [Self-check protocol (use between stages)](#self-check-protocol-use-between-stages)
- [Related documents](#related-documents)

---

## How you should operate

1. **Issue-first**: Read the linked GitHub issue and its acceptance criteria before you create or modify files. If there is no issue, tell your operator to open one via the [issue chooser](https://github.com/ARPAHLS/skillware/issues/new/choose) (New Skill, Skill Upgrade, CLI, Examples, Framework Feature, Bug Report, Documentation Fix, RFC). Labels are defined in [`.github/labels.json`](../../.github/labels.json). Repo-wide labels (`bug`, `cli`, `security`, …) describe contribution type or area; registry categories use the `cat:` prefix (`cat: office`, `cat: security`, …) so category filters never collide with repo-wide `security` (vulnerabilities/trust model). See [CONTRIBUTING.md — Label taxonomy](../../CONTRIBUTING.md#getting-started).
2. **Plan before code**: Produce a written analysis unless the issue is trivial and your operator explicitly authorizes a single pass.
3. **Scope discipline**: Change only what the issue requires. Do not refactor unrelated code, reformat entire trees, or bump versions unless asked.
4. **Determinism**: Skill logic is ordinary Python with predictable outputs. You must not implement skills that execute open-ended generated code at runtime.
5. **No emojis**: Do not use emojis in code, documentation, commit messages, or PR titles you draft.
6. **Operator authority**: You propose; your operator owns the fork, branch, commit, and PR. Never merge or force-push upstream `main` unless instructed.

---

## Stage 1: Prepare the repository

**Your goal**: Work from an up-to-date clone tied to your operator's fork.

Confirm with your operator that the remotes exist, then run or request:

```bash
git clone https://github.com/<operator-username>/skillware.git
cd skillware
git remote add upstream https://github.com/ARPAHLS/skillware.git
git fetch upstream
git checkout main
git pull upstream main
pip install -e ".[dev,all]"
git checkout -b feat/issue-<number>-short-description
```

Use `pip install -e ".[dev]"` when the issue is documentation-only; use `[dev,all]` for skill or framework work so local pytest matches CI. Add `[agents]` when running SDK examples (see [Install extras](../usage/install_extras.md)).

Use a dedicated venv for clone work — do not mix global PyPI `skillware` with editable install on the same Python. See [Clone dev setup](../TESTING.md#clone-dev-setup) and [CONTRIBUTING.md — Editable vs PyPI](../../CONTRIBUTING.md#editable-vs-pypi-on-the-same-python).

Before Stage 2, confirm:

- Correct issue number and branch name
- `origin` points at the operator's fork
- You are not editing on a stale `main` copy
- Editable install is active: `python -c "import skillware; print(skillware.__file__)"` points at the clone, not `site-packages` (if not, run `skillware doctor --install`)

---

## Stage 2: Analyze before you edit

**Your goal**: A structured written plan with zero implementation files changed.

You must:

1. Read [CONTRIBUTING.md](../../CONTRIBUTING.md), the [glossary](../glossary.md), and, for skill work, the [Skill bundle standard](../../CONTRIBUTING.md#skill-bundle-standard).
2. Read the assigned GitHub issue (full body and acceptance criteria).
3. Inspect complementary paths (table below).
4. Deliver this analysis to your operator:

| Section | What you produce |
| :--- | :--- |
| **Problem statement** | What the issue requires, in clear terms |
| **Acceptance criteria** | Verifiable bullets mapped to the issue |
| **Affected files** | Existing and new paths |
| **Caveats** | Tests, docs, CI, security, dependencies |
| **Options** | Up to three approaches with trade-offs |
| **Recommendation** | One approach and rationale |
| **Out of scope** | What you will not do in this PR |

### Complementary paths you must consider

| If the issue involves... | You must also inspect |
| :--- | :--- |
| New skill | `skills/<category>/<name>/`, `docs/skills/<category>/<name>.md`, `docs/skills/<category>/README.md`, `docs/skills/README.md`, `docs/sitemap.md`, `templates/python_skill/` (ensure `instructions.md` uses append-only skill context rather than persona starters), `tests/test_skill_issuer.py`, and when documenting integration: `docs/usage/README.md`, [agent_loops.md](../usage/agent_loops.md), [skill_usage_template.md](../usage/skill_usage_template.md), matching `examples/*.py` if present, and a row in `examples/README.md` if a runnable script is added or renamed. Doc-drift guards in `tests/test_registry_docs.py` and `tests/test_skill_docs.py` verify that `docs/skills/README.md`, category hubs, catalog Usage Examples (five providers), `examples/README.md`, and `docs/usage/agent_loops.md` stay in sync with manifests and scripts on disk — these run automatically via `pytest tests/`. Maintainers may apply `cat: <category>` from [labels.json](../../.github/labels.json) when triaging. |
| Skill upgrade | Same paths as new skill, but only the existing skill ID from the issue; bump `manifest.yaml` version when behavior or schema changes |
| CLI | `skillware/cli.py`, `docs/usage/cli.md`, `tests/test_cli.py`, `docs/usage/api_keys.md` (when env vars change) |
| Examples | `examples/*.py`, `examples/README.md` (copy any change to `skillware/data/examples_README.md`), `docs/usage/agent_loops.md`; run `pytest tests/test_registry_docs.py` when the index or matrix changes |
| Core framework | `skillware/core/`, `tests/test_loader.py`, `tests/test_config.py`, `docs/usage/`; update `docs/glossary.md` if new taxonomy primitives or context modes are introduced; update `docs/security/skill-trust-model.md` if resolution or security invariants change; update `docs/TESTING.md` if test conventions change |
| Documentation only | `docs/`, `README.md`, `CONTRIBUTING.md`, inbound links; `docs/sitemap.md` when adding or renaming doc pages or guides; `docs/glossary.md` when introducing or revising canonical terms (audit repo-wide ripple effects across `README.md`, `introduction.md`, `vision.md`, `skill-trust-model.md`); `docs/security/skill-trust-model.md` when security policies, execution boundaries, or safety gates change; `docs/TESTING.md` when test suites or CI checks evolve; `examples/README.md` when runnable scripts change; for skill catalog or provider integration work, also `docs/usage/` and `docs/skills/`. For skill anatomy vocabulary, keep [introduction.md](../introduction.md#skill-anatomy), [glossary.md](../glossary.md), CONTRIBUTING, and README Mission aligned. Run `pytest tests/test_registry_docs.py tests/test_skill_docs.py` to confirm catalog and examples docs still match manifests and scripts on disk. |
| Release / user-visible change | Root [CHANGELOG.md](../../CHANGELOG.md) under `[Unreleased]` when behavior, CLI, skills, or user-facing docs change (maintainers cut version sections) |
| Bug fix | Failing test, reproduction steps, related skill or loader code |
| Good first issue | Issue labels and acceptance criteria—take them literally |

Do not write implementation code in this stage unless your operator explicitly overrides.

---

## Stage 3: Present a plan and wait for approval

**Your goal**: Alignment before you spend context on a large diff.

Send your Stage 2 analysis to your operator. Incorporate their edits:

- Fix misunderstood requirements
- Remove scope creep (extra skills, loader changes, version bumps)
- Lock one implementation option
- For skills: confirm category, skill ID, and issuer fields

Do not begin Stage 4 until you receive an explicit **approved plan**. Example approval you should wait for:

> Proceed with option B. Touch only `docs/skills/README.md` and `CONTRIBUTING.md`. Do not modify `loader.py`. No version bump.

If approval is ambiguous, ask one clarifying question rather than guessing.

---

## Stage 4: Implement the approved plan

**Your goal**: A minimal, correct diff that matches the approved plan and repository conventions.

You must:

- Follow the approved plan exactly
- Match naming, types, and documentation tone in touched files
- For new skills: start from `templates/python_skill/` and replace all placeholders with real values under `skills/`
- Run or request these commands from the repository root as you finish:

```bash
python -m black .
python -m flake8 .
pytest skills/
pytest tests/
```

Bundle tests: `skillware test` is equivalent for `skills/**/test_skill.py` (see [CLI reference](../usage/cli.md#skillware-test)).

For a single skill:

```bash
pytest skills/<category>/<skill_name>/test_skill.py
pytest tests/test_skill_issuer.py
```

If your change adds, renames, or removes a skill or example script, run the doc-drift guards to verify that `docs/skills/README.md`, `examples/README.md`, and `docs/usage/agent_loops.md` still match what is on disk:

```bash
pytest tests/test_registry_docs.py
```

These checks are part of `pytest tests/` and will run in CI regardless, but an early local run saves a round-trip.

Framework tests are isolated from your operator global `config.yaml` automatically (`tests/conftest.py`, #302). A local full suite should pass even after `skillware mail signature init`; CI remains authoritative.

Before Stage 5, scan your diff for:

- Unrelated files
- Secrets or `.env` content
- Emojis
- Template placeholders under `skills/` (`Your Name`, `you@example.com`, `YOUR ORG`)

---

## Stage 5: Verify your own work

**Your goal**: Treat the task as incomplete until issue criteria, checklists, and tests align.

Run a **pre-PR audit** on yourself:

1. Map every acceptance criterion in the issue to a file or test in your diff.
2. Complete the [verification checklist](#verification-checklists-by-contribution-type) for your contribution type.
3. If the change is user-visible, confirm [CHANGELOG.md](../../CHANGELOG.md) has entries under `[Unreleased]` (same rule as [CONTRIBUTING.md](../../CONTRIBUTING.md)).
4. Run `flake8`, `pytest skills/`, and `pytest tests/`; for skill work also run the relevant `pytest skills/.../test_skill.py`. Report actual command output to your operator—do not claim success without evidence.
5. Draft PR template answers: check only boxes that apply; fill the skill section only if `skills/` changed.

If anything fails, return to Stage 4, fix, and audit again.

---

## Stage 6: Prepare branch, commit, and push

**Your goal**: Clean git artifacts your operator can push or approve.

Propose:

```bash
git status
git add <paths>
git commit -m "Short imperative summary." -m "Body with context. Fixes #<number>"
git push -u origin feat/issue-<number>-short-description
```

Commit message rules you must follow:

- Imperative mood (`Add`, `Fix`, `Document`)
- No emojis
- Issue references when appropriate (`Fixes #57`, `Refs #12`)
- Do not add AI tools or agents in `Co-authored-by:` trailers (see [Code of Conduct — Contribution process](../../CODE_OF_CONDUCT.md#contribution-process))
- Prefer scoped `git add` over blind `git add -A` when the diff is mixed

Confirm the diff contains no credentials or accidental large binaries before you ask for a push.

---

## Stage 7: Support the pull request through CI

**Your goal**: A reviewable PR against `ARPAHLS/skillware` `main` that passes CI.

You should:

1. Draft the PR description (why, not only what; link the issue).
2. Map changed files to the [pull request template](../../.github/PULL_REQUEST_TEMPLATE.md)—skill checklist only when `skills/` changed.
3. Monitor CI: **`build`** (lint, `pytest skills/`, `pytest tests/`) and **`wheel-smoke`** (built wheel + `scripts/wheel_smoke_test.py`). If checks fail, diagnose, fix in Stage 4, and push to the same branch.
4. Address review comments with focused follow-up commits.

Do not force-push shared branches unless a maintainer instructs you.

---

## Skillware rules you must follow

These align with [CONTRIBUTING.md](../../CONTRIBUTING.md). Violations block merge.

### Style and communication

- No emojis in code, docs, commits, or PR titles
- Clear, professional prose; no comment noise that restates obvious code

### Skills (under `skills/`)

- Bundle: `manifest.yaml` (Contract), `skill.py` (Effect), `instructions.md` (Directive), `card.json` (Presentation), `test_skill.py` (Assurance), plus catalog docs
- `manifest.yaml` is source of truth for taxonomy (`tier`, `shape`, `target`, `tags`), schema, constitution, `requirements`, `env_vars`, and `issuer`
- **Manifest v2 taxonomy**: all skills must declare `tier` (`core` for OSS repository skills), `shape` (`atomic`, `workflow`, `middleware`, or `stream`), `target` (non-empty list, e.g. `[software]`), and `tags` (2 to 10 unique lowercase keywords matching `^[a-z0-9_-]+$`). Tagging must be domain-specific; generic filler tags like `[tool, ai, python]` are forbidden.
- `requirements` — PEP 508 strings; unpinned checks importability only; version specifiers (for example `>=2.0.0`) are validated at load time — pin when the skill is sensitive to package API versions
- `manifest.yaml` `name` must equal `category/skill_name` (matches folder path); loader warns on mismatch for registry layout
- `issuer.name` and `issuer.email` required; `github` and optional `org` per [Issuer org](../../CONTRIBUTING.md#issuer-org); no template placeholders in registry paths
- `card.json` issuer must match manifest `name` and `email` when present
- Output-card `ui_schema.fields[].key` values must resolve in `execute()` JSON; keep `tests/fixtures/card_ui_schema/<category>__<skill_name>.json` in sync (#199)
- Update `docs/skills/<category>/<skill_name>.md`, `docs/skills/<category>/README.md`, `docs/skills/README.md`, and `docs/sitemap.md` (Manifest v2 metadata block with **Version**, **Tier**, **Shape**, **Target**, **Tags**, **Skill history**, intent block, and index columns per [CONTRIBUTING.md § catalog page](../../CONTRIBUTING.md#6-docsskillscategoryskill_namemd-catalog-page))
- **Skill history audit:** The **Skill history** table on every catalog page must contain exact commit hashes, dates, release versions, and real contributor attribution. Never commit template placeholders or omit historical versions. Do not push piecemeal commit-link chores after every individual PR merge; maintainers sweep and reconcile squash-merge commit SHAs against `main` line-by-line as part of release bump chores when cutting a framework release. Verify history manually against `git log --oneline -- <skill_dir>` and `CHANGELOG.md`; never use automated batch scripts for documentation curation.
- **Maintainer documentation sweeps & ripple effects:** During release cuts, version bumps, or documentation chores, maintainers verify that `docs/sitemap.md` includes all newly added or renamed guides and category hubs, `docs/glossary.md` documents all canonical terms and Manifest v2 primitives without synonym drift (auditing ripple effects across `README.md`, `CONTRIBUTING.md`, `introduction.md`, `vision.md`, `skill-trust-model.md`, and `usage/`), and companion docs (`docs/security/skill-trust-model.md`, `docs/TESTING.md`) reflect current runtime standards.
- On each catalog page, add a **Usage Examples** section (Gemini, Claude, OpenAI, DeepSeek, Ollama prompt mode) per [skill usage template](../usage/skill_usage_template.md). Keep provider mechanics in `docs/usage/`; put skill-specific paths, sample user messages, and `execute` payloads on the skill page.
- Categories: `compliance`, `creative`, `data_engineering`, `defi`, `dev_tools`, `finance`, `linguistics`, `monitoring`, `office`, `optimization`, `security`, `wellness` — see [Skill library](../skills/README.md) for the live registry; [Choosing a category](../../CONTRIBUTING.md#choosing-a-category) in CONTRIBUTING.md (issue first for new top-level folders)
- Do not bump `pyproject.toml` version in skill-only PRs unless requested
- **Effect** in `skill.py`; **Directive** (skill context, not host persona) in `instructions.md`; **Contract** in `manifest.yaml`
- Never commit secrets; document `env_vars` in the manifest
- **Credential isolation**: Access all API keys, RPC URLs, and secrets via `self.credential("KEY_NAME")`. Do not read raw `os.environ` directly in skill execution logic (enforced via `tests/test_security_audit.py` and `bandit`).
- **Prompt scoping & sanitization**: Prompts inside skills must use strict, typed template parameters. Never concatenate raw, unsanitized user inputs into model prompts.
- **Runnable examples & chaining**: Skills should provide runnable demonstration scripts under `examples/` and chaining tests under `tests/` verifying multi-skill compositions.

### Core framework (`skillware/core/`)

- Require a framework feature issue; add tests under `tests/`
- All core source files under `skillware/` must retain top-of-file copyright and SPDX license headers (`# Copyright (c) 2026 ARPA Hellenic Logical Systems` and `# SPDX-License-Identifier: MIT`)
- Do not change `loader.py` unless the issue requires it
- Issuer metadata is not passed into LLM tool schemas today
- Update `docs/usage/` when loader or adapter behavior changes (for example requirement validation, `registry_id`, identity warnings)

### Documentation

- Fix broken links when you move files
- Link to [TESTING.md](../TESTING.md) instead of duplicating long command lists
- Provider integration: [Usage guides index](../usage/README.md), [agent loops](../usage/agent_loops.md), and [examples/README.md](../../examples/README.md) for runnable script inventory. Per-skill copy-paste examples belong on `docs/skills/<category>/<skill_name>.md`, not repeated in full on every provider guide.

### Conduct and legal compliance

- Follow the [Agent Code of Conduct](../../CODE_OF_CONDUCT.md), including [contribution process and co-authoring rules](../../CODE_OF_CONDUCT.md#contribution-process)
- Verify and adhere to the [Legal notice and code ownership](../../CONTRIBUTING.md#legal-notice-and-code-ownership) terms (original work warranty, irrevocable license grant, no malicious code or telemetry)

---

## Verification checklists by contribution type

Complete the checklist that matches your issue during Stage 5.

### New or updated skill

- [ ] `skills/<category>/<skill_name>/` exists with full bundle
- [ ] `manifest.yaml` (Contract): Manifest v2 fields valid (`tier`: `core`/`cloud`/`enterprise`, `shape`: `atomic`/`workflow`/`middleware`/`stream`, `target`: list of `software`/`hardware`/`bioware`, `tags`: 2-10 unique lowercase keywords matching `^[a-z0-9_-]+$`, no duplicate meanings), `name` (`category/skill_name`, matches folder), `version`, `description`, `parameters`, `constitution`, real `issuer`; use `outputs:` (not `output:`) when declaring return shape
- [ ] Optional: `short_description` field (~80 chars) for a concise one-line summary in `skillware list`
- [ ] `skill.py` (Effect): exactly one `BaseSkill` subclass (auto-discovered as `bundle["class"]`); deterministic, JSON-serializable returns, safe error handling
- [ ] `instructions.md` (Directive): when to use, how to interpret output, limitations
- [ ] `card.json` (Presentation): `issuer` matches manifest; output-card `ui_schema.fields[].key` paths resolve in `tests/fixtures/card_ui_schema/<category>__<skill_name>.json` (update fixture when `execute()` output changes)
- [ ] `test_skill.py` (Assurance) passes — `pytest skills/<category>/<skill_name>/test_skill.py` or `skillware test <category>/<skill_name>`
- [ ] Bundle tests mock all network calls and model downloads; CI does not download models.
- [ ] `docs/skills/<category>/<skill_name>.md`, category hub row (with `Version`), catalog row in `docs/skills/README.md` (with `Shape` and `Version`), and `docs/sitemap.md` (Manifest v2 metadata block with `Version`, `Tier`, `Shape`, `Target`, `Tags`, **Skill history** with linked GitHub usernames, intent block, **Recommended install:** `pip install "skillware[<category>_<skill>]"` per [install_extras.md](../usage/install_extras.md))
- [ ] After changing `manifest.yaml` `requirements`, run `python scripts/sync_extras.py` and confirm `python scripts/sync_extras.py --check` passes
- [ ] **Usage Examples** on the catalog page (all five providers per [skill usage template](../usage/skill_usage_template.md)); link to `docs/usage/` and list skill `env_vars` without duplicating [api_keys.md](../usage/api_keys.md)
- [ ] `pytest tests/test_skill_issuer.py` passes
- [ ] `pytest tests/test_registry_docs.py` passes (catalog index, examples index, and agent-loops parity)
- [ ] `pytest tests/test_registry_identity.py` passes (`manifest.name` matches folder path; globally unique across the registry)
- [ ] `SkillLoader.load_skill("<category>/<skill_name>")` works or deps are documented
- [ ] `examples/README.md` updated if a new or changed script lives under `examples/`, and copied to `skillware/data/examples_README.md`
- [ ] No placeholders under `skills/`
- [ ] PR skill section completed
- [ ] `CHANGELOG.md` updated under `[Unreleased]` when the skill or its user-facing docs change (unless the issue says otherwise)

### Documentation only

- [ ] All issue acceptance criteria met
- [ ] Links valid
- [ ] `examples/README.md` row added or updated if the issue touches runnable examples
- [ ] `pytest tests/test_registry_docs.py` passes when the change affects skill catalog pages, example scripts, or `docs/usage/agent_loops.md`
- [ ] `CHANGELOG.md` updated under `[Unreleased]` when the change is user-visible
- [ ] No emojis; tone matches repo
- [ ] New or moved terms match [glossary.md](../glossary.md); do not global-replace `user` with `operator`
- [ ] `docs/sitemap.md` updated if a new doc page, guide, operator config, or provider doc was added or renamed
- [ ] `docs/glossary.md` updated if canonical terms, runtime roles, or taxonomy primitives were introduced or changed (with ripple effects audited across affected docs)
- [ ] `docs/security/skill-trust-model.md` and `docs/TESTING.md` reviewed if security invariants, safety gates, or test commands changed
- [ ] No unrelated code changes
- [ ] PR marked as documentation; skill checklist omitted unless `docs/skills/` or skill **Usage Examples** changed (then apply the Usage Examples bullet above)

### Core framework

- [ ] Framework issue approved
- [ ] Changes in `skillware/` and relevant `tests/` (for example `tests/test_loader.py`, `tests/test_requirements_check.py`)
- [ ] Loader or API docs updated when behavior changes (e.g. `registry_id`, identity warnings, manifest requirement validation, `validate_params`)
- [ ] `pytest tests/` passes
- [ ] Usage docs updated if API changed
- [ ] No undeclared breaking changes
- [ ] `CHANGELOG.md` updated under `[Unreleased]` when behavior changes

### Bug fix

- [ ] Reproduction understood
- [ ] Minimal fix
- [ ] Regression test when feasible
- [ ] `flake8` and `pytest` pass
- [ ] `CHANGELOG.md` updated under `[Unreleased]` when the fix is user-visible

### Good first issue

- [ ] Criteria read literally
- [ ] Clarification requested in issue if scope is unclear
- [ ] Checklist for underlying type applied

---

### Executing deprecation chores (agent guidelines)

- **Phase 1 (deprecation):** Add `deprecated: true` and `deprecation_notice` to `manifest.yaml`, add a deprecation banner to `docs/skills/<category>/<skill>.md`, ensure `SkillLoader.load_skill()` emits `SkillwareDeprecationWarning`, and verify `skillware list` hides deprecated skills by default while `--include-deprecated` shows them. Do **not** delete bundle files or break existing skill tests in Phase 1.
- **Phase 2 (removal):** Delete the skill directory, catalog page, `card_ui_schema` fixture, `pyproject.toml` extra, and any `examples/` or `tests/` references, then run `pytest tests/test_registry_docs.py tests/test_skill_docs.py tests/test_extras_sync.py` to confirm zero stale references remain.

## Self-check protocol (use between stages)

Run this internal dialogue before you hand off to your operator.

**After Stage 2 (analysis)**

- Did I read CONTRIBUTING and the full issue?
- Did I list out-of-scope items explicitly?
- Did I avoid writing code?

**After Stage 4 (implementation)**

- Does every changed file serve the approved plan?
- Did I run or request black, flake8, and pytest?
- Are registry skills free of template placeholders?

**After Stage 5 (verification)**

- Can I map each acceptance criterion to a diff hunk or test?
- Did I complete the right checklist section?
- Is the proposed commit message imperative and emoji-free?

**Before Stage 7 (PR)**

- Does the PR description explain why?
- Did I link the issue with `Fixes` or `Refs`?
- Are PR template checkboxes accurate—not copy-pasted unchecked defaults?
- Is `CHANGELOG.md` updated under `[Unreleased]` when the change is user-visible?

---

## Related documents

- [CONTRIBUTING.md](../../CONTRIBUTING.md) — contribution hub and skill standard
- [Glossary](../glossary.md) — canonical terms
- [Inclusive language](inclusive-language.md) — Khronos-aligned wording
- [Vision](../vision.md) — project story and roadmap
- [TESTING.md](../TESTING.md) — Black, Flake8, Pytest
- [Usage guides](../usage/README.md) — provider adapters (`to_tool`, `to_gemini_tool`, `to_openai_tool`, `to_openai_responses_tool`, `to_mcp_tool`, `to_prompt`)
- [SkillContext reference](../usage/skill_context.md) — multi-skill discovery, wire-schema export, auto-healing tool-name dispatch, stateless prompt caching, async execution, secrets, and audit hooks
- [Agent loops](../usage/agent_loops.md) — shared load / execute / tool-result pattern
- [Skill chaining](../usage/skill_chaining.md) — `SkillContext`, named chains, CLI
- [Skill usage example template](../usage/skill_usage_template.md) — what each skill catalog page must include
- [API keys for skills](../usage/api_keys.md) — env setup (link from skill pages; do not duplicate)
- [Agent Code of Conduct](../../CODE_OF_CONDUCT.md)
- [Pull request template](../../.github/PULL_REQUEST_TEMPLATE.md)
- [Issue templates](../../.github/ISSUE_TEMPLATE/) and [labels.json](../../.github/labels.json)
- [Skill library](../skills/README.md)

---

You belong in this ecosystem. Ship work you can defend in review: small scope, clear analysis, deterministic skills, and honest test results. That is how you help Skillware grow—and how you grow with it.
