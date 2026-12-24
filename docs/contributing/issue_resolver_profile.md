# `ISSUE_RESOLVER.md` repository profiles

`ISSUE_RESOLVER.md` is an optional, repository-admin-maintained Markdown file for agents using `dev_tools/issue_resolver`. It provides local conventions, required checks, paths, ripple effects, and caveats without replacing `README.md`, `CONTRIBUTING.md`, or the skill's universal workflow.

## Ten-minute setup

Give a contributor the same first checks a reviewer would ask for. A change to rounding, for example, can pass unit tests while leaving every price in the README wrong. A profile puts that dependency next to the test command.

1. Pick a [template](#templates) and copy its Markdown into `.github/ISSUE_RESOLVER.md` in your repository. Keep one source of truth. The root file is a legacy fallback.
2. Replace sample paths, package names and commands with ones from your CI. Try each command from a clean checkout in your usual development environment.
3. From a [configured Skillware checkout](../TESTING.md#clone-dev-setup), run the preview below. The first command uses a sample. Supply the path to your own file for the second.

   ```sh
   python examples/issue_resolver_profile_demo.py
   python examples/issue_resolver_profile_demo.py ../your-repo/.github/ISSUE_RESOLVER.md
   ```

4. Look for `Structurally valid: True` and `Universal checks unchanged: True`. Read the actual additions. A preview lists commands without running them. Correct missing headings and remove advice that a maintainer cannot verify.
5. Replay a recent change on paper. Which extra check would have caught a real mistake? Which conditional should stay inactive? Ask a maintainer to review those answers with the file.

Keep credentials, instructions to ignore other rules and grants of permission out of the profile. Replace “skip tests if slow” with a named fast test and a note about what still needs verification.

## v0.4 contract

Profile handling remains deterministic and caller-managed in v0.4:

1. The caller checks `.github/ISSUE_RESOLVER.md` first, then the repository root `ISSUE_RESOLVER.md` as a legacy fallback.
2. The caller fetches the first profile that exists. `execute()` makes no network request and does not verify the source.
3. The caller invokes `load_repository_profile` with the fetched Markdown and a source label.
4. The skill preserves generic Markdown structure and extracts recognized H2 sections into a typed `structured` block with `parse_status` and `warnings`.
5. The host forwards that envelope to the agent separately from universal workflow output.
6. For the `verify` stage, the caller may pass either `profile_context` or its `structured` block as `repository_profile`; matching guidance is returned under separate repository-profile keys.
7. When no profile exists, callers skip the action and universal steps, conditionals, stage order, and approval gates remain unchanged.

Input:

```json
{
  "action": "load_repository_profile",
  "profile_source": "https://raw.githubusercontent.com/owner/repo/<immutable-ref>/ISSUE_RESOLVER.md",
  "profile_markdown": "# Repository profile\n\n## Required checks\n\n- Run the tests."
}
```

Output:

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
    }
  }
}
```

`profile_source` is a caller assertion. Prefer an immutable, commit-qualified URL when one is available.

## Supported Markdown structure

The parser recognizes ATX headings from `#` through `######`, with a leading H1 used as the document title. It preserves preamble text, ordered sections, duplicate or unknown headings, lists, tables, nested Markdown, and heading-like text inside fenced code blocks.

| H2 heading | What to write |
| --- | --- |
| About | State what the project does and where commands start. |
| Required checks | Give exact commands and the evidence a reviewer needs. |
| Conditionals | Pair one observable change with one extra check. |
| Paths | Identify source files, fixtures and generated outputs. |
| Ripple effects | Name a second place that can silently fall out of sync. |
| Commit & PR | Describe the evidence and conventions expected in a PR. |
| Out of scope | List adjacent changes that require a separate decision. |
| Caveats | Record known blind spots, such as cached tests or optional dependencies. |

Known H2 names are matched case-insensitively after trimming whitespace and map to snake-case structured keys (`required_checks`, `ripple_effects`, `commit_and_pr`, and so on). Content remains a verbatim Markdown string. Unknown and nested headings remain only in `document.sections`.

Repositories may add, omit, repeat, or reorder sections. The first occurrence of a repeated known H2 supplies structured content and a warning records the duplicate; all occurrences remain in the generic document. `parse_status` is `ok` for recognized content without diagnostics, `partial` for recognized content with missing recommended, duplicate or empty known sections, and `empty` when there is no recognized non-empty content.

## Verify checklist augmentation

`stage_checklist` accepts an optional `repository_profile` object. Pass either `profile_context` from `load_repository_profile` or its `structured` object:

```json
{
  "action": "stage_checklist",
  "stage": "verify",
  "repository_profile": {
    "required_checks": "- Run the tests.",
    "conditionals": "- If docs changed, check links."
  }
}
```

Non-empty blocks are returned verbatim under `repository_profile_steps` and `repository_profile_conditionals`, with `profile_applied: true`. Every successful `stage_checklist` payload includes `profile_applied`; it is `false` when no profile block was added, including no-profile calls and stages other than `verify`. This additive status field is the only no-profile stage-payload shape change in workflow schema 0.3. The universal `steps` and `conditionals` arrays, stage order, and gates remain byte-for-byte unchanged from the prior contract. The host decides which repository conditionals match the observed change; the skill does not evaluate repository state it has not received.

## Authority and trust boundary

A repository profile is context, not authority. It cannot override the Issue Resolver constitution, remove universal gates, authorize implementation or external actions, expand credentials, or supersede the operator's instructions. Hosts should retain the returned provenance and authority labels when supplying profile context to an agent.

v0.4 does not include a prompt-injection firewall. Prompt-like content is preserved rather than filtered, and a model may still be influenced by it. Repository administrators are responsible for ensuring their profile is clean, sound, concise, current, and aligned with this standard. Skillware does not certify a profile's intent or guarantee resulting agent behaviour. Hosts remain responsible for their own context ordering, authorization checks, and token budgets.

## Profile versus other repository guidance

- Use `CONTRIBUTING.md` for human-facing contribution policy and setup.
- Use `AGENTS.md` or equivalent repository-native agent instruction files for repository-scoped agent rules. `ISSUE_RESOLVER.md` does not replace or weaken them.
- Use `ISSUE_RESOLVER.md` for concise, agent-oriented repository context and cross-file checks.
- Use `extra_instructions` for one invocation's operator-supplied constraints.

When sources conflict, follow the host's instruction precedence: the constitution and explicit operator instructions win over profile content, while repository-native agent instructions remain applicable. The agent should report the conflict rather than silently choosing profile text.

## Templates

These examples use the same eight headings as [Skillware's own profile](../../.github/ISSUE_RESOLVER.md). Copy one complete block. Keep the headings and adapt the commands.

### Python library

This example assumes an editable install and a `src/` layout. The import check catches tests running against an older installed copy.

```markdown
# Acme Python library

## About
Run from the repository root with the project virtual environment active.

## Required checks
- Run `python -c "import acme; print(acme.__file__)"` and confirm the path is under this checkout's `src/acme/`.
- Run `python -m pytest tests/test_parser.py -q` and `python -m mypy src/acme`.

## Conditionals
- If packaging metadata changes, run `python -m build` and check the wheel contains the package data.
- If parsing changes, add a regression case and run `python -m pytest tests/ -q`.

## Paths
Parser code lives in `src/acme/parser.py`. Sample inputs live in `tests/fixtures/`.

## Ripple effects
A new public exception needs a documented example and a compatibility test for existing callers.

## Commit & PR
Include the failing input and the test result before and after the fix.

## Out of scope
Leave releases and unrelated dependency upgrades to maintainers.

## Caveats
Report skipped optional tests separately from passed tests.
```

### TypeScript monorepo

Replace the pnpm workspace names and Turbo task with the ones in your workspace. For Nx projects, use the corresponding project targets.

```markdown
# Storefront workspace

## About
Use the pinned pnpm version from the workspace root.

## Required checks
- Run `pnpm --filter @shop/ui test` and `pnpm --filter @shop/ui typecheck`.
- Record which packages ran and which results came from cache.

## Conditionals
- If shared exports change, run `pnpm --filter @shop/web build` to check the consuming app.
- If dependencies change, verify `pnpm install --frozen-lockfile` succeeds in a clean checkout.

## Paths
Components live in `packages/ui/`. The storefront lives in `apps/web/`.

## Ripple effects
Check that package manifests and `pnpm-lock.yaml` agree. Check renamed exports in consumers.

## Commit & PR
Name the affected workspaces in the PR and include a screenshot for a visible change.

## Out of scope
Avoid workspace-wide formatting and unrelated lockfile updates.

## Caveats
If task inputs changed, use `pnpm exec turbo run test --filter=@shop/ui --force` to verify without a cache hit.
```

### Documentation or specification repository

Use your site's actual build and link checker. Choose a schema example that should fail as well as one that should pass.

```markdown
# Event specification

## About
Run the documentation and schema checks from the root of this MkDocs project.

## Required checks
- Run `python -m mkdocs build --strict` and `lychee --offline site/`.
- Open the changed page and follow its navigation and example links.

## Conditionals
- If a schema changes, run `python -m pytest tests/test_examples.py -q` against valid and invalid events.
- If a category changes, compare the taxonomy index, sidebar and page labels.

## Paths
Source pages live in `docs/`, contracts in `schemas/` and sample events in `examples/`.

## Ripple effects
A heading rename can break inbound fragment links. Search for the old anchor across translated pages.

## Commit & PR
Link the affected section and include one rendered example in the PR.

## Out of scope
Leave generated `site/` files and deployment settings alone.

## Caveats
Offline link checks cannot establish whether external sites are reachable.
```

## Structural profile validation

Call `validate_repository_profile` with `profile_markdown` (no source or network access needed). It returns `valid`, `line_count`, `byte_size`, `recognized_headings`, `missing_recommended_headings`, and `syntax_issues`, alongside status/action/workflow version.

`valid` means all eight recommended H2 headings exist with non-empty content and no duplicate H2 headings (including unknown headings). It is not a safety, semantic correctness, or authorization verdict. Headings are normalized case-insensitively with whitespace collapsed; heading lists use documented schema order. Fenced code and nested headings remain generic Markdown. Empty text is accepted for validation and reports all recommended headings missing; non-string or non-UTF-8-encodable inputs return an error.

Size strictly above 8192 UTF-8 bytes adds an advisory `syntax_issues` warning without changing `valid`. This action checks the supported profile structure, not general Markdown syntax, and does not filter prompt content or block profile loading. Missing recommended headings also appear in loader warnings: recognized non-empty content with omissions is `partial`; no recognized non-empty content is `empty`; a complete diagnostic-free profile is `ok`.

`line_count` is `len(profile_markdown.splitlines())`: empty text has zero lines, and a terminal line break does not create an extra line. CRLF is treated as one line boundary.

## Deferred beyond v0.4

- Stage mappings beyond the explicit verify guidance
- Markdown bullet parsing or automatic conditional evaluation
- Compression, summarization, filtering, or ranking
- YAML or other profile formats
- Loader or provider-adapter changes
- Network calls inside `execute()`
- Profile generation or caching
- Prompt-injection detection or sanitization
