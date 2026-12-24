# Issue Resolver Skill

**Domain:** `dev_tools`
**Skill ID:** `dev_tools/issue_resolver`
**Issuer:** [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.4.0` — 20 Dec 2026
- **Tier**: `core`
- **Shape**: `workflow`
- **Target**: `software`
- **Tags**: `github`, `git`, `issue`, `debugging`, `agent`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Turn a GitHub issue URL into a staged, gated resolution workflow with optional repository context.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Optional `GITHUB_TOKEN` (required for private repos and higher rate limits).
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[dev_tools_issue_resolver]"`. See [Install extras](../../usage/install_extras.md).
[Skill Library](../README.md) · [Dev Tools](README.md) · [Testing](../../TESTING.md)

A developer-tools skill that accepts any **GitHub issue URL** and guides the host agent through a structured resolution workflow — issue discovery, repository context, analysis, ranked implementation options, verification, commit, and pull request — before and after code is written. Callers may also supply a repository's fetched `ISSUE_RESOLVER.md` Markdown for generic parsing plus deterministic known-section extraction into provenance-labelled, context-only profile data.

The skill is designed to work with **any public or authenticated GitHub repository**. It imposes no project-specific assumptions; the agent reads the target repository's README, CONTRIBUTING guide, and directory structure at runtime to ground analysis in actual conventions. Project-specific context can be injected via the optional `extra_instructions` parameter.

The skill itself does **not** call GitHub, run git, or write code. It validates the issue URL, returns pre-computed GitHub API endpoints, parses caller-fetched profile Markdown, and supplies ordered **stage checklists** with **conditional rules** (`If this repo has X, do Y`) that the agent executes with its own tools.

## Capabilities

- **Universal GitHub repository support**: Works with any public GitHub repository (private repos require `GITHUB_TOKEN`). No hardcoded project paths.
- **Structured resolution plans**: Guides the agent to produce up to three ranked implementation options with rationale, estimated complexity, and a recommended winner.
- **Affected file mapping**: Directs the agent to list every path likely to change — source, tests, documentation, CI configuration — without fabricating paths that do not exist in the repository.
- **Ripple-effect analysis**: Surfaces downstream files and dependent modules that may be affected even if not directly modified.
- **Sequential workflow gates**: Nine ordered stages from issue discovery through pull request, with `stage_checklist` payloads per stage.
- **Conditional verification**: Each stage includes rules such as run tests if the repo has them, update release notes if the project maintains them, or infer conventions from README when CONTRIBUTING is missing.
- **Commit-message validation**: `validate_commit_message` rejects AI co-author trailers by default before commit.
- **Optional repository profiles**: `load_repository_profile` preserves generic Markdown structure and extracts recognized H2 sections with parse status, warnings, provenance, and authority labels.
- **Ordered profile discovery**: `prepare` exposes `.github/` then root `ISSUE_RESOLVER.md` candidates plus explicit canonical, fallback, and adoption-document metadata; the caller fetches the first file that exists.
- **Additive verify guidance**: `stage_checklist` can expose verbatim repository `required_checks` and `conditionals` under separate keys for `verify`; universal steps, conditionals, stage order, and approval gates never change.
- **Caller-injectable context**: The `extra_instructions` field lets any caller inject project-specific style rules, scope constraints, or workflow requirements without modifying the skill.
- **Graceful authentication**: Operates without a token against public repositories (subject to GitHub's 60 req/hr unauthenticated limit) and upgrades to 5000 req/hr when `GITHUB_TOKEN` is provided.

## Bundle layout

The skill lives in `skills/dev_tools/issue_resolver/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — see Manifest Details above. **Assurance** — `test_skill.py` in the bundle.

### Effect (`skill.py` + `workflow.py`)

A thin, deterministic action router. It validates the issue URL against the GitHub URL pattern, normalises the token source (runtime parameter takes precedence over environment variable), pre-computes all GitHub API and raw content URLs the agent will need, parses caller-supplied Markdown, and returns stage checklists and commit gates on demand. It makes no network calls and has no runtime dependencies beyond the Python standard library and `PyYAML`.

| Action | Inputs besides `action` | Main result fields |
| --- | --- | --- |
| `prepare` (default) | `issue_url`, optional `github_token` and `extra_instructions` | `issue`, `repository.profile_urls`, `repository.profile_discovery`, `auth`, `next_step` |
| `load_repository_profile` | `profile_source`, `profile_markdown` | `profile_context` with provenance, authority, document, parse status, warnings and any structured fields |
| `validate_repository_profile` | `profile_markdown` | `valid`, `line_count`, `byte_size`, `recognized_headings`, `missing_recommended_headings`, `syntax_issues` |
| `workflow_overview` | None | `stage_order`, `stages`, `repository_profiles_note` |
| `stage_checklist` | `stage`, optional `repository_profile` | `steps`, `conditionals`, `gate_rule`, `next_stage`, `profile_applied` and any repository additions |
| `validate_commit_message` | `message`, optional `allow_ai_coauthor` | `ok`, `violations`, `required_before_commit` |

### Structural profile validation

Use `validate_repository_profile` for a deterministic completeness report, line/byte counts and advisory size diagnostics. Validation grants no authority and does not block loading. See the [profile validation contract](../../contributing/issue_resolver_profile.md#structural-profile-validation) for fields, validity and boundary semantics.

### Repository profile contract

`load_repository_profile` retains `document.sections` and adds `structured`, `parse_status`, and `warnings`. Known H2 headings are normalized case-insensitively; duplicate headings use the first occurrence and produce a warning.

Pass the returned `profile_context` or its `structured` object as `repository_profile` to `stage_checklist`. Only `verify` applies non-empty `required_checks` and `conditionals`, under `repository_profile_steps` and `repository_profile_conditionals`. Each item preserves a Markdown block; the host evaluates conditions. Every successful stage returns `profile_applied`, false when no guidance is applied. Universal arrays remain unchanged.

`prepare.repository.profile_discovery` identifies canonical and fallback paths, ordered profile URLs, and the adoption guide URL. The caller fetches the profile.

### Directive (`instructions.md`)

Agent-facing rules: when to use the skill, how to call each action, mandatory stage order, profile trust boundaries, gate rules, and the structured **plan** output contract. Detailed steps and conditionals for each stage are returned at runtime by `stage_checklist` (defined in `workflow.py`).

## Adopting ISSUE_RESOLVER.md in your repository

Copy a [Python, monorepo or docs template](../../contributing/issue_resolver_profile.md#templates) to `.github/ISSUE_RESOLVER.md`. Try `python examples/issue_resolver_profile_demo.py` in a [configured checkout](../../TESTING.md#clone-dev-setup), then pass your profile path as the first argument. The preview reads local Markdown and compares two checklists without executing their commands.

`prepare` → host fetches the first available profile → `load_repository_profile` → host retains `profile_context` through planning → at `verify`, host passes it as `repository_profile` to `stage_checklist`.

For example, put `- Run pytest.` under **Required checks** and `- If docs changed, check links.` under **Conditionals**. Only these fields differ between the two verify calls.

| Field | Without profile | With profile |
| --- | --- | --- |
| `profile_applied` | `false` | `true` |
| `repository_profile_steps` | absent | `["- Run pytest."]` |
| `repository_profile_conditionals` | absent | `["- If docs changed, check links."]` |

The host decides whether docs changed. Record the command, result and any skipped checks separately. A checklist grants no permission to act.

## Integration Guide

### Environment

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `GITHUB_TOKEN` | No | Raises GitHub API rate limit from 60 to 5000 req/hr. Required for private repositories. |

Configure per [API keys for skills](../../usage/api_keys.md). The token can also be passed directly at runtime via the `github_token` parameter, which takes precedence over the environment variable.

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).


Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

Sample user message: *Analyse issue #56 in ARPAHLS/skillware and produce a resolution plan.*

### Runnable examples

| Script | Provider | Env vars |
| :--- | :--- | :--- |
| [`issue_resolver_profile_demo.py`](../../../examples/issue_resolver_profile_demo.py) | Local preview | None |
| [`gemini_issue_resolver.py`](../../../examples/gemini_issue_resolver.py) | Gemini | `GOOGLE_API_KEY`; optional `GITHUB_TOKEN` |
| [`claude_issue_resolver.py`](../../../examples/claude_issue_resolver.py) | Claude | `ANTHROPIC_API_KEY`; optional `GITHUB_TOKEN` |
| [`ollama_issue_resolver.py`](../../../examples/ollama_issue_resolver.py) | Ollama | optional `GITHUB_TOKEN`; local Ollama (`gemma4:e2b` or `qwen3.5:4b`) |

> **Shared helper:** The three provider scripts import [`examples/issue_resolver_common.py`](../../../examples/issue_resolver_common.py) for GitHub fetch utilities. It is not a runnable example.

The provider examples plan a change for [issue #123](https://github.com/ARPAHLS/skillware/issues/123). After `prepare`, the host fetches the issue, comments, README and optional public profile. Only a 404 on the preferred path triggers a root lookup. Two 404s leave the plan without profile guidance. Other fetch or load failures add `profile_warning`. The examples skip profiles over 16 KiB instead of parsing partial instructions. This host limit is separate from the validator's 8 KiB advisory.

Review the repository before running a live example. Its contents go to the chosen provider. The scripts send the GitHub token only to the GitHub API and pass `profile_context` as untrusted tool data. Ollama omits the generic document to save space while retaining the structured fields and provenance.

See [examples/README.md](../../../examples/README.md) and [Agent loops](../../usage/agent_loops.md) for the full inventory.

### Direct execute

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("dev_tools/issue_resolver")
skill = bundle["class"]()
result = skill.execute({
    "issue_url": "https://github.com/owner/repo/issues/42",
    "extra_instructions": "Follow PEP 8. Do not bump the package version.",
})
# result["status"] == "ready"
# Pass result to your agent loop; the agent fetches the issue and produces the plan.
print(result["issue"]["api_url"])
print(result["repository"]["readme_url"])
print(result["repository"]["profile_urls"])
```

If the caller finds `ISSUE_RESOLVER.md` under `.github/` (preferred) or at the repository root (legacy fallback), it can parse the already-fetched text separately:

```python
profile = skill.execute({
    "action": "load_repository_profile",
    "profile_source": "https://raw.githubusercontent.com/owner/repo/<commit>/ISSUE_RESOLVER.md",
    "profile_markdown": "# Repository profile\n\n## Required checks\n\n- Run tests.",
})
# Preserve profile["profile_context"] as separately labelled repository context.
```

See the [`ISSUE_RESOLVER.md` repository profile standard](../../contributing/issue_resolver_profile.md) for the caller flow, trust boundary, and examples.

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
bundle = SkillLoader.load_skill("dev_tools/issue_resolver")
skill = bundle["class"]()
client = genai.Client()
gemini_tool = SkillLoader.to_gemini_tool(bundle)
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Analyze https://github.com/owner/repo/issues/123 and propose a fix plan.",
    config=types.GenerateContentConfig(
        tools=[gemini_tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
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
                tools=[gemini_tool],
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
bundle = SkillLoader.load_skill("dev_tools/issue_resolver")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": "Analyze https://github.com/owner/repo/issues/42 and propose a fix plan."}],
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
bundle = SkillLoader.load_skill("dev_tools/issue_resolver")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tool = SkillLoader.to_openai_tool(bundle)
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "Analyze https://github.com/owner/repo/issues/42 and propose a fix plan."},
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
bundle = SkillLoader.load_skill("dev_tools/issue_resolver")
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
        {"role": "user", "content": "Analyze https://github.com/owner/repo/issues/42 and propose a fix plan."},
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

bundle = SkillLoader.load_skill("dev_tools/issue_resolver")
skill = bundle["class"]()
prompt = (
    "You may call tools as JSON blocks.\n"
    f"Tool: {bundle['manifest']['name']}\n"
    f"Instructions:\n{bundle['instructions']}\n"
    f"User: Analyze https://github.com/owner/repo/issues/42 and propose a fix plan."
)
print(prompt)
result = skill.execute({
    "issue_url": "https://github.com/owner/repo/issues/42",
})
print(json.dumps(result, indent=2))
```
## Data Schema

### Input (action prepare)

```json
{
  "action": "prepare",
  "issue_url": "https://github.com/owner/repo/issues/42",
  "extra_instructions": "Optional caller context."
}
```

### Input (stage checklist)

```json
{
  "action": "stage_checklist",
  "stage": "verify"
}
```

### Input (repository profile)

```json
{
  "action": "load_repository_profile",
  "profile_source": "https://raw.githubusercontent.com/owner/repo/<immutable-ref>/ISSUE_RESOLVER.md",
  "profile_markdown": "# Repository profile\n\n## Required checks\n\n- Run the tests."
}
```

### Input (commit validation)

```json
{
  "action": "validate_commit_message",
  "message": "Fix parser edge case\n\nFixes #42",
  "allow_ai_coauthor": false
}
```

### Output (status: ready — prepare)

```json
{
  "status": "ready",
  "action": "prepare",
  "workflow_version": "0.3",
  "issue": {
    "url": "https://github.com/owner/repo/issues/42",
    "api_url": "https://api.github.com/repos/owner/repo/issues/42",
    "owner": "owner",
    "repo": "repo",
    "number": "42"
  },
  "repository": {
    "html_url": "https://github.com/owner/repo",
    "api_url": "https://api.github.com/repos/owner/repo",
    "readme_url": "https://raw.githubusercontent.com/owner/repo/HEAD/README.md",
    "contributing_url": "https://raw.githubusercontent.com/owner/repo/HEAD/CONTRIBUTING.md",
    "profile_urls": [
      "https://raw.githubusercontent.com/owner/repo/HEAD/.github/ISSUE_RESOLVER.md",
      "https://raw.githubusercontent.com/owner/repo/HEAD/ISSUE_RESOLVER.md"
    ],
    "profile_discovery": {
      "canonical_path": ".github/ISSUE_RESOLVER.md",
      "fallback_path": "ISSUE_RESOLVER.md",
      "profile_urls": [
        "https://raw.githubusercontent.com/owner/repo/HEAD/.github/ISSUE_RESOLVER.md",
        "https://raw.githubusercontent.com/owner/repo/HEAD/ISSUE_RESOLVER.md"
      ],
      "adoption_doc_url": "https://github.com/ARPAHLS/skillware/blob/main/docs/contributing/issue_resolver_profile.md"
    },
    "tree_api_url": "https://api.github.com/repos/owner/repo/git/trees/HEAD?recursive=1"
  },
  "auth": {
    "token_provided": false,
    "note": "No GITHUB_TOKEN is configured. The GitHub API will apply the unauthenticated rate limit (60 requests per hour). For private repositories or high-volume usage, set GITHUB_TOKEN."
  },
  "extra_instructions": null,
  "next_step": "Call action workflow_overview or stage_checklist for discover_issue. Follow instructions.md stages in order; do not skip gates."
}
```

### Output (status: ready — repository profile)

```json
{
  "status": "ready",
  "action": "load_repository_profile",
  "workflow_version": "0.3",
  "profile_context": {
    "label": "Repository ISSUE_RESOLVER.md profile",
    "provenance": {
      "kind": "caller_fetched_repository_profile",
      "source": "https://raw.githubusercontent.com/owner/repo/<immutable-ref>/ISSUE_RESOLVER.md"
    },
    "authority": {
      "classification": "repository_context_only",
      "can_override_constitution": false,
      "can_grant_authority": false
    },
    "document": {
      "format": "markdown",
      "title": "Repository profile",
      "preamble": "",
      "sections": [
        {
          "level": 2,
          "heading": "Required checks",
          "content": "- Run the tests."
        }
      ]
    },
    "parse_status": "partial",
    "warnings": [
      "Missing recommended H2 heading 'about'.",
      "Missing recommended H2 heading 'conditionals'.",
      "Missing recommended H2 heading 'paths'.",
      "Missing recommended H2 heading 'ripple effects'.",
      "Missing recommended H2 heading 'commit & pr'.",
      "Missing recommended H2 heading 'out of scope'.",
      "Missing recommended H2 heading 'caveats'."
    ],
    "structured": {
      "required_checks": "- Run the tests."
    }
  }
}
```

### Output (status: error)

```json
{
  "status": "error",
  "message": "issue_url does not match the expected GitHub issue URL pattern: ..."
}
```

## Limitations

- **Agent-driven execution**: The skill returns checklists and gates; the agent must fetch GitHub data, run tests, git, and open pull requests.
- **Public repositories only (without token)**: Private repositories require a `GITHUB_TOKEN` with appropriate read access.
- **Planning quality depends on the agent**: The skill does not produce the resolution plan itself; the calling model must follow `instructions.md` and use repository context it fetches.
- **Rate limits**: Without a token, the GitHub API allows 60 unauthenticated requests per hour per IP. Large repositories with many referenced files may approach this limit during repository discovery.
- **Repository tree size**: Very large repositories may return truncated tree responses from the GitHub API. The agent should note truncation and inspect directories selectively.
- **Caller-managed profiles**: The caller must discover and fetch `ISSUE_RESOLVER.md`; `execute()` makes no network request and does not verify the asserted `profile_source`.
- **Context, not authority**: Profile content cannot override the constitution, remove universal gates, or grant authority. Repository administrators are responsible for profile quality and currency.
- **No profile firewall in v0.4**: The parser preserves prompt-like content without detecting or filtering it. Hosts retain responsibility for authorization checks and safe context handling.
- **Bounded profile integration in v0.4**: Only verbatim `required_checks` and `conditionals` blocks can augment `verify` under separate keys. The skill does not parse bullets, evaluate repository conditions, map other sections to stages, compress content, parse YAML, change loaders, generate profiles, or cache them.

Skill history and version notes: [CHANGELOG.md](../../../CHANGELOG.md) (#56, #143, #145, #275).

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`dev_tools/issue_resolver`](https://github.com/ARPAHLS/skillware/tree/main/skills/dev_tools/issue_resolver)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`69941e1`](https://github.com/ARPAHLS/skillware/commit/69941e11392cf6195f74af93ef8f5c0f80d37d6b) | Add repository profile templates, offline preview (`issue_resolver_profile_demo.py`), and profile discovery in provider examples ([#275](https://github.com/ARPAHLS/skillware/issues/275), [#536](https://github.com/ARPAHLS/skillware/pull/536)) | 23 Dec 2026 | `0.4.0` | [@TheDarkniteFalls](https://github.com/TheDarkniteFalls) |
| [`5660882`](https://github.com/ARPAHLS/skillware/commit/5660882fc70d9817de41bf2ec2bbef9be8a7e9fb) | Add structured repository profiles, profile validation, and opt-in verify guidance ([#275](https://github.com/ARPAHLS/skillware/issues/275), [#481](https://github.com/ARPAHLS/skillware/pull/481)) | 20 Dec 2026 | `0.4.0` | [@TheDarkniteFalls](https://github.com/TheDarkniteFalls) |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `0.3.0` | [@rosspeili](https://github.com/rosspeili) |
| [`06fb035`](https://github.com/ARPAHLS/skillware/commit/06fb0359ef19ec32207908b8b80e4fe33ecae7b6) | examples(issue_resolver): rename shared helper to issue_resolver_common and remove GRANDFATHERED_EXAMPLES (#358) | 12 Oct 2026 | `0.3.0` | [@mashood-memon](https://github.com/mashood-memon) |
| [`790787d`](https://github.com/ARPAHLS/skillware/commit/790787d0e72262ddfeb26f747f880012ca2b1ca6) | docs: five-provider Usage Examples guard and catalog loop backfill (#347) | 10 Sep 2026 | `0.3.0` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `0.3.0` | [@rosspeili](https://github.com/rosspeili) |
| [`e90ba2f`](https://github.com/ARPAHLS/skillware/commit/e90ba2f) | chore(release): 0.4.8 — skills, profiles, version policy | 3 Aug 2026 | `0.3.0` | [@rosspeili](https://github.com/rosspeili) |
| [`1e039a2`](https://github.com/ARPAHLS/skillware/commit/1e039a2) | feat: add repository profiles to issue resolver (#271) | 3 Aug 2026 | `0.3.0` | [@TheDarkniteFalls](https://github.com/TheDarkniteFalls) |
| [`bca8181`](https://github.com/ARPAHLS/skillware/commit/bca8181) | Add category and per-skill pip extras with manifest sync (#236). (#256) | 16 Jul 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4814478`](https://github.com/ARPAHLS/skillware/commit/4814478) | Fix: to_gemini_tool to return types.Tool object. Fixes #223 (#229) | 10 Jul 2026 | `0.2.0` | [@Areen-09](https://github.com/Areen-09) |
| [`0d550d0`](https://github.com/ARPAHLS/skillware/commit/0d550d0) | docs: sweep vision, bundle class usage, and README Mermaid | 8 Jul 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`f14a993`](https://github.com/ARPAHLS/skillware/commit/f14a993) | fix(issue_resolver): replace wide emoji regex for CodeQL py/overly-large-range (#146) | 29 May 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`eea3fdd`](https://github.com/ARPAHLS/skillware/commit/eea3fdd) | feat(issue_resolver): universal workflow v0.2, examples, and release 0.3.3 (#144) | 29 May 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`5b68b78`](https://github.com/ARPAHLS/skillware/commit/5b68b78) | Feat/issue 93 cli visual redesign (#129) | 26 May 2026 | `0.1.0` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`52cce29`](https://github.com/ARPAHLS/skillware/commit/52cce29) | docs: clarify runnable examples across skill pages (#121) | 24 May 2026 | `0.1.0` | [@narutamaaurum](https://github.com/narutamaaurum) |
| [`a3a7ac8`](https://github.com/ARPAHLS/skillware/commit/a3a7ac8) | docs: update Gemini snippets to google-genai (#92) | 23 May 2026 | `0.1.0` | [@kunal-9090](https://github.com/kunal-9090) |
| [`fd9f65d`](https://github.com/ARPAHLS/skillware/commit/fd9f65d) | Add dev_tools/issue_resolver skill. (#85) | 22 May 2026 | `0.1.0` | [@rosspeili](https://github.com/rosspeili) |
<!-- skill-history:end -->

## Enterprise disclaimer

This skill is provided for demonstration and integration purposes. It is intended as a starting point that you can adapt to your own repositories, workflows, and operational requirements. For an enterprise-grade version of this skill with dedicated support, SLAs, and customization, contact skills@arpacorp.net.
