# CLI Reference

Skillware ships a `skillware` command-line tool for discovering and inspecting
skills installed locally. It mirrors the same path resolution order used by
`SkillLoader.load_skill()`, so the skills listed are exactly the ones your
agent can load.

## Splash

The interactive CLI opens with a gradient-styled **SKILLWARE** ASCII logo, a
version tagline, and footer links. The block art (from `skillware/cli.py`):

```text
  ███████╗██╗  ██╗██╗██╗     ██╗     ██╗    ██╗ █████╗ ██████╗ ███████╗
  ██╔════╝██║ ██╔╝██║██║     ██║     ██║    ██║██╔══██╗██╔══██╗██╔════╝
  ███████╗█████╔╝ ██║██║     ██║     ██║ █╗ ██║███████║██████╔╝█████╗
  ╚════██║██╔═██╗ ██║██║     ██║     ██║███╗██║██╔══██║██╔══██╗██╔══╝
  ███████║██║  ██╗██║███████╗███████╗╚███╔███╔╝██║  ██║██║  ██║███████╗
  ╚══════╝╚═╝  ╚═╝╚═╝╚══════╝╚══════╝ ╚══╝╚══╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚══════╝
```

Tagline: `Skillware v{version} — Skill Management Framework`. Gradient colors
follow the active [color theme](#color-themes). See
[Interactive menu](#interactive-menu) for a terminal screenshot.

## Installation

Install Skillware — `rich` is included as a core dependency:

    pip install skillware

## Running the CLI

After installation, the `skillware` command is available directly:

    skillware
    skillware list
    skillware doctor
    skillware config show
    skillware context show
    skillware chain list
    skillware theme ocean
    skillware addressbook list
    skillware evm chains list
    skillware evm tokens list
    skillware audit verify logs/skill_audit.jsonl
    skillware test
    skillware examples
    skillware --version

If `skillware` is not recognized, Python's `Scripts` directory may not be on
your PATH.

**Unix** — verify with:

    which skillware

**Windows** — verify with:

    where skillware

If the command is not found, use the module fallback (works on any OS as long
as Python is installed):

    python -m skillware
    python -m skillware list
    python -m skillware test finance/wallet_screening
    python -m skillware doctor optimization/prompt_rewriter
    python -m skillware list --category compliance
    python -m skillware --help

**Windows PATH fix** — add both `Python3x\` and `Python3x\Scripts\` to your
system PATH, or use the `py` launcher:

    py -3 -m pip install skillware
    py -3 -m skillware list

## Version advisory

On CLI startup, Skillware checks the installed package version **once per process** and warns on **duplicate or orphan install metadata** (editable + PyPI overlap — see [#333](https://github.com/ARPAHLS/skillware/issues/333)).
If you are on an **unsupported** release (below `0.3.5`, for example `0.3.4` or `0.2.9`), a single
dim message is printed to stderr suggesting an upgrade to `>= 0.4.7`. Installs in the
`0.3.5`–`0.4.6` band stay silent (no security backports, but no startup spam). Current
supported installs (`0.4.7` and above) stay silent.

Library use (`import skillware`, `SkillLoader`) never prints this message.

To disable the check in CI or automation:

    export SKILLWARE_NO_VERSION_CHECK=1

See [SECURITY.md](../../SECURITY.md) for the full supported-version policy.

## Interactive menu

Running `skillware` with no arguments launches an ASCII splash screen and an
interactive numbered menu:

    skillware

![Earlier Skillware splash and list output; current menu options are listed below](../../assets/skillware%20list.png)

The splash shows a gradient-styled **SKILLWARE** ASCII logo, a tagline in the
form `Skillware v{version} — Skill Management Framework` (same version string
as `skillware --version`), and dim footer links to the project site and
repository. The menu accepts both number input (`1`) and command name (`find`).
After each command completes, the menu re-prints automatically.

**Navigation (all menu levels):**

| Input | Action |
| :--- | :--- |
| `0` | Exit Skillware |
| `b` / `back` | Return to the previous menu (submenus only) |
| `q` | Same as `0` (exit) |
| `Ctrl+C` | Exit from the main menu |

Available commands:

| Input | Command | Status |
| :--- | :--- | :--- |
| `1` / [`find`](#skillware-find) | Search and rank skills by intent, action, or keywords | Available |
| `2` / [`list`](#skillware-list) | List all locally installed skills | Available |
| `3` / [`examples`](#skillware-examples) | Browse runnable example scripts (index from `examples/README.md`, or from GitHub when no local copy exists) | Available |
| `4` / [`config`](#interactive-config-submenu) | Configure paths, theme, EVM, mail, shared contacts, and PDF templates; show or open configuration | Available |
| `5` / [`test`](#skillware-test) | Run bundle tests (`test_skill.py`) for one or all skills | Available |
| `6` / [`doctor`](#skillware-doctor) | Check manifest deps and skill.py import readiness | Available |
| `7` / [`help`](#grouped-help) | Grouped help topics and doc links | Available |

### Interactive config submenu

Choose `4` / `config` to open the configuration menu:

| Input | Action |
| :--- | :--- |
| `1` / `paths` | View, edit and diagnose skill roots and shadowing |
| `2` / `theme` | Choose and save `pastel`, `ocean` or `mono` |
| `3` / `evm` | Configure EVM chains, RPC endpoints and tokens |
| `4` / `mail` | Configure the mail address book and signature |
| `5` / `addressbook` | Manage shared contacts and EVM wallets |
| `6` / `pdf` | Manage PDF form templates, XFA audit, auto-mapping, and validation |
| `7` / `show` | Print merged global and project YAML configuration |
| `8` / `open` | Open the configuration file or directory in the OS file manager |

Use `b` / `back` to return to the main menu, or `0` / `q` to exit Skillware.
Returning from a nested setup menu brings you back to config. Typing `paths`,
`theme`, `evm`, `mail`, `addressbook` or `pdf` directly at the main prompt remains a
shortcut to the corresponding submenu. Direct CLI commands are unchanged,
including `skillware config show` and `skillware config open`.

## Grouped help

`skillware --help` prints a **compact topic index**, **CLI usage examples**, and pointers to install/docs. For full command details per topic, run `skillware` and choose **`7` / `help`**, then pick a topic:

| Input | Topic |
| :--- | :--- |
| `1` / `skills` | `list`, `test`, `doctor` |
| `2` / `examples` | indexed runnable scripts |
| `3` / `paths` | resolution and paths submenu |
| `4` / `config` | merged YAML settings |
| `5` / `context` | `context show` — registry brief (SkillContext) |
| `6` / `chains` | `chain list`, `show`, `validate`, `run`, `dry-run` |
| `7` / `theme` | `theme` — CLI color theme picker or direct set |
| `8` / `mail` | address book and signature setup |
| `9` / `evm` | chains, tokens, and RPC config |
| `10` / `addressbook` | shared contacts, identity, and wallets |
| `11` / `pdf` | PDF form templates, XFA audit, mapping, validation |
| `12` / `audit` | `audit inspect`, `verify`, `summary` for audit logs |
| `13` / `general` | menu, `--help`, `--version` |
| `14` / `install` | pip install skillware |
| `15` / `docs` | link to this CLI guide |
| `16` / `interactive` | numbered splash menu |

Brief `--help` topic index matches the table above. Each topic expands to the command groups below when you choose **`7` / `help`** in the interactive menu:

| Group | Topics |
| :--- | :--- |
| **[Skills](#skillware-list)** | `list`, `test`, `doctor` |
| **[Examples](#skillware-examples)** | `examples` |
| **[Paths](#skillware-paths)** | `paths`, interactive paths submenu |
| **[Config](#skillware-config)** | `config show` |
| **[Context](#skillware-context)** | `context show` — registry brief (SkillContext) |
| **[Chains](#skillware-chain)** | `chain list`, `chain show`, `chain validate`, `chain run`, `chain dry-run` |
| **[Theme](#skillware-theme)** | `theme`, interactive `config -> theme`, direct `theme <name>` |
| **[Mail](#skillware-mail)** | `mail`, interactive mail submenu |
| **[EVM](#skillware-evm)** | `evm`, `evm init`, `evm chains list`, `evm chain add`, `evm tokens list`, `evm token add`, `evm rpc enable`, `evm validate`, `evm open` |
| **[Addressbook](#skillware-addressbook)** | `addressbook list`, `addressbook show [id] [--unmask] [--json]`, `addressbook add`, `addressbook edit`, `addressbook set-wallet`, `addressbook set-legal-profile`, `addressbook open` |
| **[PDF](#skillware-pdf)** | `pdf init`, `pdf output-dir`, `pdf import`, `pdf status`, `pdf templates list`, `pdf map-generate`, `pdf inspect`, `pdf map-validate`, `pdf guide`, `pdf open` |
| **[Audit](#skillware-audit)** | `audit inspect`, `audit verify`, `audit summary` |
| **[General](#interactive-menu)** | interactive menu, `--help`, `--version` |

## Commands

### skillware list

Print a table of all locally available skills.

    skillware list

Sample output:

    ID                           VERSION  CATEGORY    ISSUER      DESCRIPTION                                       REQUIREMENTS
    compliance/pii_masker        0.1.0    compliance  rosspeili   Detects and redacts PII locally using Ollama.     requests
    finance/wallet_screening     1.0.0    finance     rosspeili   Screens Ethereum wallets against OFAC sanctions.  requests
    office/pdf_form_filler       0.1.2    office      rosspeili   Fills PDF forms from natural language.            pymupdf

#### Flags

| Flag | Description |
| :--- | :--- |
| `--category <name>` | Show only skills in the given category. Discovered at runtime, never hardcoded. |
| `--shape <shape>` | Filter by execution shape: `atomic`, `workflow`, `middleware`, or `stream`. |
| `--tier <tier>` | Filter by deployment tier: `core`, `cloud`, or `enterprise`. |
| `--target <substrate>` | Filter by execution substrate: `software`, `hardware`, or `bioware`. |
| `--tag <keyword>` | Filter by domain keyword or semantic tag (e.g. `aml`, `pdf`, `sanctions`). |
| `--issuer <handle>` | Show only skills by a given GitHub handle or issuer name. |
| `--skills-root <path>` | Override the skills directory for this command only. |
| `--examples` | Add an **EXAMPLES** column with the count of indexed scripts per skill (`-` when none). Works with filters. |

#### Examples

    # Filter by execution shape
    skillware list --shape workflow
    skillware list --shape atomic

    # Filter by domain tag
    skillware list --tag aml
    skillware list --tag security

    # Filter by execution substrate
    skillware list --target hardware

    # Multi-flag discovery
    skillware list --category finance --shape workflow

    # Filter by category
    skillware list --category compliance

    # Show example script counts per skill
    skillware list --examples
    skillware list --examples --category dev_tools

    # Filter by issuer
    skillware list --issuer rosspeili

    # Use a custom skills directory
    skillware list --skills-root /path/to/my/skills

### skillware info

Inspect detailed metadata and the **Taxonomy Badge Panel** for any skill in the registry.

    skillware info finance/wallet_screening
    skillware info security/prompt_injection_firewall

Sample output:

    +------------------- Skill Info: finance/wallet_screening --------------------+
    | ID: finance/wallet_screening                                                |
    | Version: 1.1.0                                                              |
    | Category: finance                                                           |
    | Issuer: rosspeili                                                           |
    | Description: Screens Ethereum wallets against OFAC sanctions and mixer      |
    | lists.                                                                      |
    | Requirements: requests                                                      |
    |                                                                             |
    | Taxonomy:                                                                   |
    |   Shape:  workflow (Multi-step interactive flow with preview/confirmation)  |
    |   Tier:   core (Bundled open-source, local offline execution)               |
    |   Target: software                                                          |
    |   Tags:   aml, sanctions, forensics, web3, compliance                       |
    +-----------------------------------------------------------------------------+

### skillware find

Search, score, and rank registry skills by task intent, supported actions, taxonomy tags, or natural language query. Designed for both interactive human inspection and automated agent tool discovery.

```bash
skillware find "transcribe dna to rna"
skillware find "honeypot screening" --shape workflow
skillware find "send email" --ready-only
skillware find "deepfake" --json
skillware find "align" --inspect
```

#### Discovery Options

| Flag | Type | Description |
| :--- | :--- | :--- |
| `query` | positional | Natural language query, task intent, or keywords |
| `-n`, `--top` | int | Maximum number of skills to return (default: `5`) |
| `-c`, `--category` | string | Filter skills by category (e.g. `bio`, `finance`) |
| `-r`, `--ready-only` | flag | Filter to skills with all dependencies and prerequisites met |
| `--shape` | enum | Filter by shape (`atomic`, `workflow`, `middleware`, `stream`) |
| `--tier` | enum | Filter by tier (`core`, `cloud`, `enterprise`) |
| `--target` | enum | Filter by target substrate (`software`, `hardware`, `bioware`) |
| `--tag` | string | Filter by domain keyword or semantic tag |
| `--min-confidence` | int | Minimum confidence percentage threshold (default: `15`) |
| `--json` | flag | Emit machine-readable JSON array with agent hints |
| `--inspect [SKILL_ID]` | flag/str | Deep-inspect actions, parameters, and examples for top match or given skill |

#### Agent Discovery API

In addition to the CLI, Python agents can discover skills programmatically:

```python
from skillware import find_skills, inspect_skill

# Find matching skills ranked by confidence
matches = find_skills("transcribe dna to rna", ready_only=True)
for match in matches:
    print(f"{match.skill_id} ({match.confidence_pct}%): {match.summary}")
    print(f"Agent hint: {match.agent_hint}")

# Inspect skill actions and parameters
info = inspect_skill("bio/sequence_ops")
print(info["actions"])
```

### skillware examples

List runnable scripts indexed in `examples/README.md` (source of truth — the CLI does not scan `examples/*.py` directly). When no local `examples/README.md` is found (typical for `pip install`), the CLI loads the index from GitHub `main`.

    skillware examples
    skillware examples compliance/tos_evaluator
    skillware examples finance/wallet_screening

#### Arguments

| Input | Description |
| :--- | :--- |
| *(no args)* | All indexed scripts (script-first view) |
| `<category>/<skill_name>` | Scripts linked to that skill ID only |

Columns: Script, Skill ID(s), Provider, Required extra (pip extra name), and **GITHUB** — the script filename as a clickable link to `main` (ctrl+click; full URL not repeated in the cell). Environment variables and longer notes stay in `examples/README.md`; a one-line pointer is printed below the table.

Unknown skill IDs exit with a helpful message and non-zero status.

In the interactive menu, choose **`3` / `examples`**, optionally enter a skill ID, then browse the same table with GitHub links.

### skillware test

Run skill **bundle tests** (`test_skill.py`) via pytest. Uses the same skill roots as `skillware list` (`SKILLWARE_SKILL_PATH`, `--skills-root`, cwd `skills/`, bundled registry).

Requires pytest (`pip install -e ".[dev]"` or `pip install -e ".[dev,all]"`).

    skillware test
    skillware test finance/wallet_screening
    skillware test --category compliance
    skillware test --verbose
    skillware test office/pdf_form_filler --no-header

#### Arguments and flags

| Input | Description |
| :--- | :--- |
| *(no args)* | Run bundle tests under all resolved skill roots |
| `<category>/<skill_name>` | Run one skill's `test_skill.py` |
| `--category <name>` | Run all bundle tests in a category directory |
| `--skills-root <path>` | Override the skills directory for this command |
| `-v` / `--verbose` | Pass `-v` to pytest |
| `--no-header` | Pass `--no-header` to pytest |

Exit code matches pytest (non-zero on failures or missing test paths).

### skillware paths

Show where Skillware looks for skills — same order as `SkillLoader.load_skill()` —
with tier labels (**project**, **external**, **bundled**; order depends on
legacy vs config — see [Path resolution](#path-resolution)), per-root skill
counts, and shadowing warnings when the same registry ID exists in multiple roots.
Only **existing** roots are searched at load time; missing project directories
are skipped, and bundled skills from `pip install skillware` remain available.

    skillware paths
    skillware paths --skills-root /path/to/my/skills

#### Flags

| Flag | Description |
| :--- | :--- |
| `--skills-root <path>` | Override the skills directory for this command only (shows a single override root). |
| `--json` | Emit machine-readable JSON to stdout instead of Rich tables (for CI and agents). |

`--json` prints one object with `cwd`, `roots` (`order`, `tier`, `path`, `exists`, `skill_count`), `shadowing` (`skill_id`, `winner`, `shadowed`), `resolution_order`, and `config` (`project`, `global`, `loaded`). Exit code stays `0` when at least one root resolves and `1` otherwise.

Non-interactive `skillware paths` is read-only. To **persist** project and external roots, use the interactive **paths submenu** (`config -> paths`, or the `paths` shortcut) or edit `.skillware.yaml` manually.

#### Interactive paths submenu (menu `4`)

| Input | Action |
| :--- | :--- |
| `1` / `view` | Same table as `skillware paths` (resolution, tiers, shadowing) |
| `2` / `bundled` | Show bundled registry root (read-only; shipped with pip) |
| `3` / `project` | Set `paths.project` to `auto` or an explicit directory (saved to `.skillware.yaml`) |
| `4` / `external` | Add or remove `paths.external` entries (saved to project config) |
| `5` / `shadows` | Shadowing summary only |
| `6` / `flat` | List flat-layout skills (`<root>/<name>/`) that load but do not appear in `skillware list` |
| `b` / `back` | Return to the main menu |

Bundled registry paths cannot be edited. Global config (`~/.config/skillware/config.yaml`) is not modified by the submenu — use `skillware config show` to inspect merged settings.

### skillware doctor

Check whether skills are valid and can load in the current environment — Manifest v2 schema validity (**SCHEMA**), manifest **requirements** (**DEPS**), `skill.py` import (**LOAD**), and required **`env_vars`** (**ENVS**) — without running `execute()`. Uses the same skill roots as `skillware list`.

    skillware doctor
    skillware doctor finance/wallet_screening
    skillware doctor --category compliance
    skillware doctor --skills-root /path/to/my/skills
    skillware doctor --install
    skillware doctor --verify
    skillware doctor --verify --lockfile skills.lock.json
    skillware doctor --verify --lockfile skills.lock.json --update
    skillware doctor --verify --lockfile skills.lock.json --sign
    skillware doctor --verify --lockfile skills.lock.json --update --sign
    skillware doctor --verify --lockfile skills.lock.json --verify-sig

#### Arguments and flags

| Input | Description |
| :--- | :--- |
| *(no args)* | Diagnose all registry skills visible to `list` |
| `<category>/<skill_name>` | Diagnose one skill |
| `--category <name>` | Diagnose all skills in a category |
| `--skills-root <path>` | Override the skills directory for discovery and load |
| `--install` | Check Python package install health (editable vs PyPI conflicts); ignores skill args |
| `--json` | Emit machine-readable JSON to stdout instead of the Rich table |
| `--verify` | Hash the selected bundles and compare them against `--lockfile` |
| `--lockfile <path>` | Bundle lockfile: written when absent (or with `--update`), compared when present |
| `--update` | Rewrite the lockfile even though it exists; requires `--lockfile` |
| `--all-files` | Hash every file in the bundle instead of the four core files |
| `--sign` | With `--lockfile`: write a detached `<lockfile>.sig` HMAC-SHA256 signature using `SKILLWARE_LOCKFILE_SIGNING_KEY` (requires a new lockfile or `--update`) |
| `--verify-sig` | With `--lockfile`: verify `<lockfile>.sig` before trusting the lockfile; fails closed on any missing or invalid signature material |

**SCHEMA** validates the manifest against the Manifest v2 JSON Schema and tag governance policy. **DEPS** validates manifest `requirements`. **LOAD** imports `skill.py`; skipped (`—`) when **DEPS** fails. **ENVS** checks required manifest `env_vars` via `EnvSecretProvider` (your shell, `.env`, or CI secrets — see [API keys](api_keys.md)). Skills with no `env_vars` show `—`.

At the end of the diagnostic table, `skillware doctor` prints a summary of compliant manifests (e.g. `35/35 skill manifests satisfy Manifest v2 specification`).

Exit code is non-zero (`1`) when any skill fails hard integrity checks (**SCHEMA**, **DEPS**, or **LOAD**). Missing **ENVS** produces an informational notice advising which keys are required before executing those skills, returning exit code `0` so offline health audits succeed without requiring full sets of third-party API keys. For full bundle behavior, use `skillware test`.

**`doctor --install`** reports duplicate/orphan `skillware` distributions, suggests Unix and Windows recovery commands, and exits `0` when install metadata is healthy. Also summarized in **`skillware config show`** under **install (this Python)**.

`--json` emits one object on stdout: `command`, `healthy`, `skills[]` (`id`, `schema`, `deps`, `load`, `envs`, `detail`), and `summary` (`total`, `schema_valid`, `fatal_failures`, `missing_envs`). `doctor --install --json` instead returns `mode: "install"`, `display_version`, `distribution_count`, `issues[]`, and `fix_commands`. Exit codes are unchanged (`0` healthy, `1` unhealthy, `2` conflicting filters).

#### Bundle verification (`--verify`)

`skillware doctor --verify` hashes each selected bundle so CI can prove the skills it is about to run are the ones that were reviewed. The digest is SHA-256 over the bundle's files in path order, keyed only by bundle-relative paths and file bytes — the same bundle produces the same digest on any machine and in any directory.

By default the hashed files are `manifest.yaml`, `skill.py`, `instructions.md`, and `card.json`, so editing a data file such as `kb/corpus.json` does not show up as drift. Pass `--all-files` to fold every file in the bundle (excluding `__pycache__`, `*.pyc`, and `.DS_Store`) into the digest.

    skillware doctor --verify                        # report digests only, writes nothing
    skillware doctor --verify --lockfile skills.lock.json             # write it the first time
    skillware doctor --verify --lockfile skills.lock.json             # compare on later runs
    skillware doctor --verify --lockfile skills.lock.json --update    # accept reviewed changes

A run with `--lockfile` writes the lockfile when the file does not exist yet (or when `--update` is passed) and compares against it otherwise. Comparison statuses are `match`, `drift` (content changed), `new` (bundle absent from the lockfile), `missing` (a core bundle file is absent), and `removed` (a locked bundle is absent from the selected bundle set; its verdict has an empty `digest` and keeps `lockfile_digest`). Exit code is `1` when anything drifted, is untracked, is incomplete, or was removed, and `0` otherwise, so `--verify --lockfile ...` works as a CI gate next to `--json`.

With `--json`, the payload gains a `verify` object: `enabled`, `lockfile`, `written`, `matched`, `drifted`, `new`, `missing`, `removed`, `ok`, and `bundles[]` (`id`, `status`, `digest`, and `lockfile_digest` when known). When `--sign` or `--verify-sig` is used, `verify` also includes `signature` (`enabled`, `ok`, `status`, `algorithm`, `sig_file`, `detail`). `healthy` is true only when the diagnostic table and the verification both pass, so a pipeline can read one field.

The lockfile is a JSON file with a `schema` of `skillware-lockfile/1`, a `generated_at` timestamp, and a `bundles` map from skill ID to `{digest, files}`. Commit it and let CI run `--verify` without `--update`; regenerate it deliberately when a bundle changes. Line endings are part of the digest, so generate the lockfile on the same platform as the check (CI, not a mixed local checkout).

#### Lockfile signing (`--sign`, `--verify-sig`)

Lockfile signing is optional and uses only the Python standard library: HMAC-SHA256 (`hmac` + `hashlib`) with a shared secret read from `SKILLWARE_LOCKFILE_SIGNING_KEY` through `EnvSecretProvider` (surrounding whitespace is trimmed; unset or empty means no key). No new dependency or lockfile schema change is required, and unsigned lockfiles remain fully supported by default. HMAC is a shared-secret integrity check, not a statement of author identity; Ed25519 or Sigstore can be layered on later if public-key provenance is needed.

    export SKILLWARE_LOCKFILE_SIGNING_KEY="your-shared-secret"
    skillware doctor --verify --lockfile skills.lock.json --sign
    skillware doctor --verify --lockfile skills.lock.json --update --sign
    skillware doctor --verify --lockfile skills.lock.json --verify-sig

The detached signature is written to `<lockfile>.sig` (for example `skills.lock.json.sig`) as ASCII text `hmac-sha256:<64 lowercase hex>\n`, computed over the exact raw bytes of the lockfile with no JSON canonicalization. The verifier accepts one optional LF or CRLF terminator and rejects other deviations (uppercase hex, extra whitespace, wrong algorithm). Because line endings are part of the lockfile bytes, regenerate the signature on the same platform as the check.

- `--sign` requires `--lockfile` and applies only when a lockfile is written: a missing lockfile or `--update --sign`. If the lockfile already exists without `--update`, the command exits `2`. A missing or empty signing key fails closed with exit `1` and writes nothing. An unsigned write removes any stale `<lockfile>.sig`; lockfile and signature writes use same-directory temporary files plus `os.replace`, and a failed signing write fails closed.
- `--verify-sig` requires `--lockfile` and checks the signature before parsing or trusting the lockfile. It never creates a lockfile. Missing key, missing lockfile, missing signature, malformed signature, and HMAC mismatch all fail closed with exit `1` (`signature.status` is `missing_key`, `missing_lockfile`, `missing_signature`, `malformed_signature`, or `mismatch`; `verify.ok` and `healthy` are false). `--verify-sig` cannot be combined with `--sign` or `--update`, and `--sign` and `--verify-sig` are mutually exclusive (exit `2`).
- On success, `signature.status` is `signed` for a write and `valid` for verification with `signature.ok=true`. Human output adds one line: `signature: signed (hmac-sha256, <sig path>)` or `signature: valid (...)`, or `signature error: <status>: <detail>` on failure. Plain unsigned runs do not include `signature` in JSON and emit no signature line.

Rotate the shared secret with `--update --sign` so the lockfile and signature are rewritten together.

Interactive menu: **`5` / `doctor`**.

### skillware config

Show merged global + project Skillware configuration (read-only). The `paths`,
`mail`, and `presentation` sections are active; other top-level keys are
preserved for future settings.

    skillware config show

**Global config:** `~/.config/skillware/config.yaml` (Linux/macOS), `%APPDATA%/skillware/config.yaml` (Windows), or override with `SKILLWARE_CONFIG_DIR`.

**Project config:** `.skillware.yaml` in the repository root (walks up from cwd). See [`.skillware.yaml.example`](../../.skillware.yaml.example).

Example project file:

```yaml
paths:
  project: auto
  external:
    - /path/to/private-skills
resolution:
  order:
    - project
    - external
    - bundled
legacy:
  honor_skillware_skill_path: true
presentation:
  theme: ocean
mail:
  addressbook_path: ~/.config/skillware/addressbook.yaml
  signature_path: ~/.config/skillware/mail_signature.txt
  signature_html_path: ~/.config/skillware/mail_signature.html
  signature_plain: |
    —
    Agent Name
    Skillware Project
```

When no config file exists, resolution stays **legacy**: `SKILLWARE_SKILL_PATH` → `./skills/` walk → bundled. When config exists, `resolution.order` applies (default: project → external → bundled). The **bundled** registry from `pip install skillware` is always included and cannot be disabled. **Pip-only installs with no local `skills/` folder still resolve bundled registry skills** — only roots that exist on disk are searched; an empty project tier does not block bundled.

`skillware config show` reports the effective `presentation.theme`. To change
the global theme without editing YAML, use any of:

- `skillware theme ocean` — set directly
- `skillware theme` — interactive picker (non-menu)
- `skillware` → **`8` / `theme`** — same picker from the splash menu

The picker writes only `presentation.theme` in the global config and preserves unrelated settings.

A project `.skillware.yaml` value overrides the global selection while the CLI
runs inside that project. The picker still saves the global preference and
prints a notice that the project theme remains active. Remove or change the
project `presentation.theme` value to use the global selection there. Missing,
malformed, or unknown theme values fall back safely to `pastel`.

### skillware mail

Operator UX for **`office/gmail_handler`** address book, email signatures (including multi-profile), and attachment path settings — without editing bundled skill files. **Full operator guide:** [`docs/skills/office/gmail_handler.md`](../skills/office/gmail_handler.md) (fresh install checklist, precedence, plain vs HTML MIME, attachments, persistence).

    skillware mail
    skillware mail addressbook init
    skillware mail addressbook add
    skillware mail addressbook add --name "Jane" --email jane@example.com
    skillware mail addressbook show
    skillware mail addressbook validate
    skillware mail addressbook set-path ~/.config/skillware/addressbook.yaml
    skillware mail signature init
    skillware mail signature init --force
    skillware mail signature show
    skillware mail signature set --file ./signature.txt
    skillware mail signature validate
    skillware mail signature clear
    skillware mail signature profiles
    skillware mail signature set-profile formal
    skillware mail signature add-profile formal --html ~/.config/skillware/signatures/formal.html

**Nothing is configured by default.** Run **`addressbook init`** and **`signature init`** once to create files under your user config dir (`~/.config/skillware/` or `%APPDATA%/skillware/`). That data **survives skillware upgrades and reinstalls**; it is not stored inside the pip wheel.

**Precedence:** environment variables (`GMAIL_*`) → project `.skillware.yaml` → global `config.yaml` → skill bundled read-only defaults.

| Area | Actions |
|------|---------|
| Address book | **init**, **add** (wizard or `--name` / `--email` / `--aliases` / `--org` / `--id`), **show**, **validate**, **set-path** |
| Signature | **init** (plain + HTML + logo; `--force` overwrite), **show**, **set** (paste or `--file`), **validate**, **clear** |

**User config files** (after init):

| File | Purpose |
|------|---------|
| `addressbook.yaml` | Contacts |
| `mail_signature.txt` | Plain signature (`text/plain` MIME part) |
| `mail_signature.html` | HTML signature (logo, `—`, links — what Gmail shows) |
| `skillware_logo.png` | Local logo copy |
| `config.yaml` | Registers `mail.*` paths |

**Env overrides** (optional): `GMAIL_ADDRESSBOOK_PATH`, `GMAIL_SIGNATURE_PATH`, `GMAIL_SIGNATURE_HTML_PATH`, `GMAIL_SIGNATURE_PLAIN`, `GMAIL_SCAN_STATE_PATH`, `GMAIL_SEND_LEDGER_PATH`.

Interactive menu: **`7` / `mail`**. Submenu mirrors the commands above.

Test signature in your inbox (requires `.env` credentials):

    python examples/gmail_signature_test_send.py --to you@example.com --preview-only
    python examples/gmail_signature_test_send.py --to you@example.com

Non-interactive `skillware mail` (no subcommand) prints resolved paths and signature source — similar to the `mail` block in `skillware config show`.

### skillware addressbook

Shared operator **identity directory** for mail and defi skills (`public_0x` EVM wallets on contacts). **`skillware mail addressbook …`** remains a backward-compatible alias.

    skillware addressbook
    skillware addressbook list
    skillware addressbook list --with-wallet
    skillware addressbook list --search john
    skillware addressbook list --json
    skillware addressbook init
    skillware addressbook add
    skillware addressbook edit john_doe
    skillware addressbook set-wallet john_doe 0x71C7656EC7ab08859a784ab83b021a667C1D9f9
    skillware addressbook set-legal-profile me --type individual --self --citizenship GR --tax-country GR --tin 094123456 --tin-type AFM --dob 1990-05-15
    skillware addressbook show me
    skillware addressbook show me --unmask --json
    skillware addressbook remove john_doe --yes
    skillware addressbook validate
    skillware addressbook open
    skillware addressbook open --dir

Interactive menu: **`config -> addressbook`**, or the **`addressbook`** shortcut. Full operator guide: [Address book operator config](addressbook_operator_config.md). See also [EVM operator config](evm_operator_config.md) (tokens vs people).

### skillware config open

Open global or project config in the OS file manager:

    skillware config open
    skillware config open --dir

### skillware evm

Operator UX for **EVM chain and RPC settings** shared by defi skills. **Full operator guide:** [EVM operator config](evm_operator_config.md) (checklist, precedence, custom chains, tokens vs address book). This is **not** [`skillware chain`](#skillware-chain) (orchestration pipelines).

    skillware evm
    skillware evm init
    skillware evm init --yes
    skillware evm init --force
    skillware evm chains list
    skillware evm chains list --json
    skillware evm chain add --name arbitrum --chain-id 42161 --rpc-env ARBITRUM_RPC_URL
    skillware evm tokens list
    skillware evm tokens list --json
    skillware evm token add --chain base --symbol degen --address 0x4ed4E862860beD51a9570b96d89aF5E1B0Efefed --decimals 18
    skillware evm rpc enable base
    skillware evm validate
    skillware evm open
    skillware evm open --dir

Interactive menu: **`config -> evm`**, or the **`evm`** shortcut. RPC secrets: [API keys — EVM RPC](api_keys.md#evm-rpc-and-operator-config).

### skillware context

Show [**SkillContext**](skill_context.md) registry brief (discovered skills, compact blurbs). Does not execute skills.

    skillware context show
    skillware context show --skill optimization/prompt_rewriter
    skillware context show --categories security,compliance --roots bundled --mode brief
    skillware context show --export ctx.md

| `--mode` | Output |
| :--- | :--- |
| `brief` (default) | One-line summary per discovered skill |
| `tools_only` | Empty body (inspect skill list in header only) |
| `directives` | Full `instructions.md` per skill — use for small fixed sets |

See [Skill chaining](skill_chaining.md#skillcontext--discovery-filters).

### skillware chain

List, inspect, validate, and run **named chains** from merged config (`chains:` in `.skillware.yaml` / global `config.yaml`).

    skillware chain list
    skillware chain show sanitize_input
    skillware chain validate
    skillware chain validate sanitize_input
    skillware chain run sanitize_input --var source_text="hello"
    skillware chain run sanitize_input --var source_text=@./page.html --json
    skillware chain dry-run scan_then_gate --var source_text=hi --var task_id=t1 \
      --var current_token_count=1000 --var max_allowed_tokens=32000

| Subcommand | Description |
| :--- | :--- |
| `list` | Chain names, step counts, description, when |
| `show <name>` | Steps, bindings, required `host_input` keys |
| `validate [name]` | Structural + skill resolution; exit **1** on error (CI) |
| `run <name>` | Execute via `run_chain()`; `--var key=value` or `key=@file` |
| `dry-run <name>` | Resolve params and `when` without `execute()` |

See [Skill chaining](skill_chaining.md#named-chains-yaml--api).

### skillware audit

Read-only review of the hash-chained JSONL logs that `SkillContext(audit_log_path=...)` writes ([Dispatch audit trail](audit_trail.md)). The commands never write to the log.

    skillware audit verify logs/skill_audit.jsonl
    skillware audit verify logs/skill_audit.jsonl --json
    skillware audit inspect logs/skill_audit.jsonl
    skillware audit inspect logs/skill_audit.jsonl --skill defi/ --status error --tail 20
    skillware audit inspect logs/skill_audit.jsonl --table
    skillware audit inspect logs/skill_audit.jsonl --since 2026-12-01T00:00:00Z --json
    skillware audit summary logs/skill_audit.jsonl

| Subcommand | Description |
| :--- | :--- |
| `verify <path>` | Checks every line's `prev_hash` and `event_hash`. On failure, prints the 1-based line number, the reason (`invalid_utf8`, `invalid_json`, `not_object`, `missing_hashes`, `prev_hash_mismatch`, `event_hash_mismatch`), and the expected and actual hash where there is one. |
| `inspect <path>` | A summary panel (events, chain status, UTC time range, ok/error counts, total `duration_ms` and `estimated_cost_usd`), then one card per event with nested `args` indented and `[REDACTED]` values marked. `#N` is the event's line number, the same number `verify` reports. |
| `summary <path>` | Calls, ok, errors, average and maximum `duration_ms`, prompt and completion tokens, and estimated USD per `(skill_id, action)`, with totals and chain status. On a terminal narrower than 100 columns each group prints as a short block. |

`inspect` options:

| Option | Effect |
| :--- | :--- |
| `--skill <id>` | Events whose `skill_id` contains the text (`defi/evm_tx_handler` or `defi/`) |
| `--action <name>`, `--status ok\|error`, `--trace-id <id>` | Exact matches |
| `--since <iso>`, `--until <iso>` | Time window; a trailing `Z` or no offset means UTC |
| `--tail <N>` | The last N matching events |
| `--limit <N>` | At most N events (with `--tail`, the first N of that window) |
| `--table` | One row per event: line, time, skill, action, status, ms, trace, args preview |
| `--json` | JSON on stdout: `path`, `verification`, `total_events`, `matched_events`, `events` (`{"line", "event"}`), `unreadable_lines` |
| `--no-verify` | Skip the chain check for a very large log |
| `--raw-hashes` | Full 64-character hashes instead of `667743a1...f7893` |

Filters only choose what is shown: the chain check always reads the whole file in order. A line that a crashed write left half-written is reported at the bottom, after the events before it.

Exit codes for `verify`, and for `inspect` and `summary` while the chain is checked:

| Code | Meaning |
| :--- | :--- |
| `0` | The chain is valid (an empty log is valid) |
| `1` | A line is tampered, out of order, missing, or malformed |
| `2` | The file is missing or unreadable, or an argument is invalid |

`--json` output is written straight to stdout, with no Rich formatting or line wrapping, so it can go to `jq`. Errors go to stderr.

### `skillware pdf`

Manage custom PDF form template directories, batch-import forms, audit XFA/schema status, auto-generate YAML schema maps, inspect AcroForm widgets, configure output folders, and validate maps for `office/pdf_form_filler`.

```mermaid
flowchart LR
    A[Init Dir] --> B[Import PDFs]
    B --> C[Auto-Map]
    C --> D[Validate]
    D --> E[Agent Fill]
    E --> F[Output Dir]
```

```bash
skillware pdf init
skillware pdf init --dir ./my_forms --output-dir ./filled_forms
skillware pdf output-dir ./filled_forms
skillware pdf output-dir ./filled_forms --global
skillware pdf import /path/to/company/forms/ --copy
skillware pdf import /path/to/company/forms/ --auto-map
skillware pdf status
skillware pdf status --json
skillware pdf templates list --json
skillware pdf map-generate --missing
skillware pdf map-generate path/to/form.pdf --out map.yaml
skillware pdf inspect path/to/form.pdf --json
skillware pdf map-validate path/to/form.pdf map.yaml
skillware pdf guide
skillware pdf open
```

| Subcommand | Description |
| :--- | :--- |
| `init [--dir <path>] [--output-dir <path>]` | Create user template dir (`~/.config/skillware/pdf_templates/` or `%APPDATA%/skillware/pdf_templates`) or set project `pdf.templates_dir` / `pdf.output_dir` in `.skillware.yaml` (auto-creates missing folders) |
| `output-dir [<path>] [--global]` | View or set the default output folder for filled PDFs in `.skillware.yaml` or global `config.yaml` (auto-creates missing folders) |
| `import <folder> [--copy\|--link] [--auto-map]` | Batch-import PDFs, flag dynamic XFA forms, and optionally scaffold missing YAML maps without overwriting existing ones |
| `status [--json]` | Audit active search paths, output dir, and bundled/user templates (`[MAPPED - VALID]`, `[UNMAPPED]`, `[MAP INVALID]` with error details, `[UNSUPPORTED]` for XFA) |
| `templates list [--json]` | List bundled and user PDF form templates |
| `map-generate [--missing\|<pdf>] [--out <yaml>] [--force]` | Auto-generate boilerplate YAML maps with proximity labels, multi-section heading chunking, radio groups, and PII sensitivity detection (never overwrites without `--force`) |
| `inspect <pdf> [--json]` | Inspect AcroForm widgets, XFA status, and radio button groups |
| `map-validate <pdf> <yaml>` | Validate schema map widgets, page numbers, field types, radio states, and dropdown choices (exit `0` on success, `1` on error) |
| `guide` | Print quick-reference YAML schema specification and authoring tips |
| `open` | Open the active PDF templates directory in the OS file manager |

Also available interactively via `skillware` -> `config` -> `pdf` (or typing `pdf` directly at the main menu prompt).

**Template directory precedence:**

1. `PDF_TEMPLATES_DIR` environment variable
2. Project `.skillware.yaml` -> `pdf.templates_dir`
3. User config directory (`~/.config/skillware/pdf_templates/` or `%APPDATA%/skillware/pdf_templates` on Windows)
4. Bundled fallback (`skills/office/pdf_form_filler/kb/`)

**Output directory precedence (when explicit `output_path` is omitted):**

1. Per-call `output_dir` parameter
2. `PDF_OUTPUT_DIR` environment variable
3. Project `.skillware.yaml` -> `pdf.output_dir`
4. Global `config.yaml` -> `pdf.output_dir`
5. Default fallback: current working directory (template mode) or alongside input PDF (ad-hoc mode)

If PyMuPDF is not installed, commands that inspect or validate PDFs print an install hint (`pip install "skillware[office_pdf_form_filler]"`) and exit with code `1`.

## Path resolution

`skillware list`, `load_skill`, `test`, and `doctor` share the same roots as `SkillLoader`.

**Without config files (default):**

1. Roots listed in `SKILLWARE_SKILL_PATH` (OS path separator between multiple entries)
2. A `skills/` directory under the current working directory and its parents
3. Bundled skills installed with the `skillware` package

**With `.skillware.yaml` and/or global config:**

1. Tiers in `resolution.order` (default: project → external → bundled)
2. `paths.project`: `auto` (same walk as above) or an explicit directory
3. `paths.external`: persisted private/proprietary skill roots
4. Bundled registry always last-resort fallback (always on)

Run `skillware paths` for a live view of resolved roots, tiers, and shadowing. Run `skillware config show` for merged YAML settings.

To point the CLI at custom roots without config files:

    export SKILLWARE_SKILL_PATH=/path/to/my/skills
    skillware list

Or copy `.skillware.yaml.example` to `.skillware.yaml` and list paths under `paths.external`.

Only skills with both `manifest.yaml` and `skill.py` present are shown —
the same condition `SkillLoader` requires to load a skill successfully.

### Skill ID vs manifest `name` vs LLM tool name

| Concept | Source | Example (`office/pdf_form_filler`) |
| :--- | :--- | :--- |
| **CLI / loader ID** | Folder path `category/skill_name` | `office/pdf_form_filler` |
| **`manifest.yaml` `name`** | Should match the registry ID | `office/pdf_form_filler` |
| **Sanitized tool name** | Normalized via `SkillLoader.tool_name(bundle)` (used by Gemini, Claude, OpenAI, Responses, DeepSeek, Bedrock, Ollama, MCP) | `office_pdf_form_filler` |
| **Claude tool name** | Sanitized via `to_claude_tool()` | `office_pdf_form_filler` |
| **OpenAI / DeepSeek tool name** | Sanitized adapter name | `office_pdf_form_filler` |
| **Ollama prompt `"tool"`** | Same as manifest when using full IDs | `office/pdf_form_filler` |

`skillware list` always shows the **path-derived ID**; it does not read `manifest["name"]` for the ID column. Keep manifest `name` aligned with that ID so agent loops and `SkillLoader.to_*_tool()` stay consistent. `SkillLoader.load_skill()` warns via `SkillwareIdentityWarning` when a registry-layout skill has a missing or mismatched `name` (flat private skills under `<skill_root>/<skill_name>/` are not checked). See [Agent loops](agent_loops.md#tool-name-matching).

## Color themes

### skillware theme

Choose or set the CLI presentation theme (`pastel`, `ocean`, `mono`):

    skillware theme
    skillware theme ocean

Without a theme name, `skillware theme` opens the same interactive picker as `config -> theme` (also available via the `theme` shortcut). With a name, it saves globally immediately and prints a notice when project config overrides the effective theme in the current directory.

The selected theme is applied to tables, headings, categories, skill IDs,
menus, links, statuses, errors, and the splash gradient.

| Theme | Description | Splash gradient |
| :--- | :--- | :--- |
| `pastel` | Default and fallback; preserves the original Skillware lavender, peach, mint, ice, sky, and blush palette | `#D4E4F1` → `#79B6D8` → `#EBD8DC` |
| `ocean` | Deep blue, sky blue, and cyan | `#0C4A6E` → `#0284C7` → `#7DD3FC` |
| `mono` | Grayscale presentation | `#F0F0F0` → `#A0A0A0` → `#606060` |

Choose a theme interactively:

```text
skillware theme
theme> ocean
```

Or set directly:

```text
skillware theme ocean
```

From the splash menu:

```text
skillware
> 8
theme> ocean
```

The selection takes effect for subsequent output in the same session and is
used on the next CLI start. The splash is printed once at startup, so restart
the CLI to see the newly selected splash gradient.

## short_description field

Skill manifests can include a `short_description` field (max 80 chars) for
a concise one-line summary shown in `skillware list`:

    short_description: "Screens Ethereum wallets against OFAC sanctions and mixer lists."

If `short_description` is absent, the CLI falls back to the first sentence
of `description`, truncated to 80 characters.

<!-- cli-history:begin -->
## CLI history

Commits that touched the `skillware` CLI tool, its subcommands, or its documentation page (`docs/usage/cli.md`).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| `TBD` | feat(cli): add read-only `skillware audit` (`inspect`, `verify`, `summary`) and `verify_audit_log_detailed()` ([#523](https://github.com/ARPAHLS/skillware/issues/523)) | 31 Dec 2026 | `Unreleased` | [@abhishek-pandey7](https://github.com/abhishek-pandey7) |
| [`da60a7d`](https://github.com/ARPAHLS/skillware/commit/da60a7d83880015333460faf7aeba4272f86babb) | feat(integrity): detect `removed` bundles in `doctor --verify` and add optional fail-closed HMAC-SHA256 lockfile signing (`--sign`, `--verify-sig`) (#508) (#534) | 23 Dec 2026 | `Unreleased` | [@rise11hx-cmyk](https://github.com/rise11hx-cmyk) |
| [`528ab8f`](https://github.com/ARPAHLS/skillware/commit/528ab8f26a66e01b112df446472cd016b707a477) | feat(pdf_form_filler,addressbook): v0.2.3 multi-jurisdiction `legal_profile` autofill and `skillware addressbook set-legal-profile` / `show --unmask` CLI (#408) (#513) | 24 Nov 2026 | `0.6.3` | [@rosspeili](https://github.com/rosspeili) |
| [`2c6d36c`](https://github.com/ARPAHLS/skillware/commit/2c6d36c4d353f2366b914fe68bfd3763251b11a4) | feat(cli): add `--verify` bundle integrity check to `skillware doctor` (#482) (#493) | 22 Nov 2026 | `0.6.3` | [@rise11hx-cmyk](https://github.com/rise11hx-cmyk) |
| [`360353f`](https://github.com/ARPAHLS/skillware/commit/360353fdbc) | feat(cli,core): add `skillware pdf` command group (`output-dir`, `status --json`, `config -> pdf` submenu), `pdf_templates.py`, XFA detection, multi-section auto-mapping, and validation (#406) (#495) | 19 Nov 2026 | `0.6.3` | [@rosspeili](https://github.com/rosspeili) |
| [`bc1033e`](https://github.com/ARPAHLS/skillware/commit/bc1033e432) | feat(cli): add --json output to doctor and paths (#476) (#488) | 18 Nov 2026 | `0.6.2` | [@rise11hx-cmyk](https://github.com/rise11hx-cmyk) |
| [`ad55a64`](https://github.com/ARPAHLS/skillware/commit/ad55a64ea4) | feat(cli): consolidate configuration under option 4 config and prioritize find (#455) (#458) | 31 Oct 2026 | `0.6.1` | [@ect2000](https://github.com/ect2000) |
| [`0edccfc`](https://github.com/ARPAHLS/skillware/commit/0edccfc23d) | feat(core,cli): add SkillMatcher engine and skillware find command (#456) | 26 Oct 2026 | `0.6.1` | [@rosspeili](https://github.com/rosspeili) |
| [`d2a306c`](https://github.com/ARPAHLS/skillware/commit/d2a306cffc) | chore(release): cut v0.6.0 with bio category, sequence_ops foundational engine, wallet_screening v2, and 4.8s startup optimizations (#454) | 24 Oct 2026 | `0.6.0` | [@rosspeili](https://github.com/rosspeili) |
| [`e8bf3bf`](https://github.com/ARPAHLS/skillware/commit/e8bf3bf940) | perf(cli): resolve startup latency, scope distribution checks, and doctor env handling (#451) | 24 Oct 2026 | `0.6.0` | [@rosspeili](https://github.com/rosspeili) |
| [`f522b17`](https://github.com/ARPAHLS/skillware/commit/f522b17c0d) | chore(release): cut v0.5.9 with Manifest v2 Universal Taxonomy, telemetry_normalizer, AcroForm engine, and SPDX licensing | 20 Oct 2026 | `0.5.9` | [@rosspeili](https://github.com/rosspeili) |
| [`831856d`](https://github.com/ARPAHLS/skillware/commit/831856d8c6) | fix(catalog,cli): set optimization skills shape to middleware, restore CHANGELOG Added header, and expand cli usage examples (#440) | 19 Oct 2026 | `0.5.9` | [@rosspeili](https://github.com/rosspeili) |
| [`6d175e6`](https://github.com/ARPAHLS/skillware/commit/6d175e6a80) | feat(cli,docs): implement Manifest v2 discovery flags, info command, doctor schema checks, and catalog exporter (#440) | 19 Oct 2026 | `0.5.9` | [@rosspeili](https://github.com/rosspeili) |
| [`cdd258f`](https://github.com/ARPAHLS/skillware/commit/cdd258ff63) | docs(cli): sync interactive menu options and introduce CLI history table (#433) | 14 Oct 2026 | `0.5.9` | [@rosspeili](https://github.com/rosspeili) |
| [`2f20e20`](https://github.com/ARPAHLS/skillware/commit/2f20e20b08) | feat(core): standardize SPDX license identifiers and copyright headers (#416) (#422) | 11 Oct 2026 | `0.5.9` | [@blade-dancer](https://github.com/bd-c3) |
| [`f079bf3`](https://github.com/ARPAHLS/skillware/commit/f079bf3594) | fix(cli): detect editable/PyPI overlap and harden version display (#333) (#388) | 25 Sep 2026 | `0.5.7` | [@rosspeili](https://github.com/rosspeili) |
| [`85d29f4`](https://github.com/ARPAHLS/skillware/commit/85d29f48bb) | docs: addressbook guide, evm tokens list, and example polish (#373, #374) | 23 Sep 2026 | `0.5.7` | [@rosspeili](https://github.com/rosspeili) |
| [`30234c9`](https://github.com/ARPAHLS/skillware/commit/30234c9e0e) | feat(evm): add token add CLI, live integration tests, and card v0.3.0 ripples | 23 Sep 2026 | `0.5.7` | [@rosspeili](https://github.com/rosspeili) |
| [`004e8cb`](https://github.com/ARPAHLS/skillware/commit/004e8cbd82) | feat(core): shared addressbook public_0x and evm_tx_handler v0.3.0 (#373, #374) | 23 Sep 2026 | `0.5.7` | [@rosspeili](https://github.com/rosspeili) |
| [`13040ba`](https://github.com/ARPAHLS/skillware/commit/13040ba0db) | feat(core): add shared EVM operator config and skillware evm CLI (#379) (#380) | 23 Sep 2026 | `0.5.7` | [@rosspeili](https://github.com/rosspeili) |
| [`9e47261`](https://github.com/ARPAHLS/skillware/commit/9e47261b9d) | feat(cli): add theme subcommand and align help topics with context/chains | 04 Sep 2026 | `0.5.5` | [@rosspeili](https://github.com/rosspeili) |
| [`5fcf76a`](https://github.com/ARPAHLS/skillware/commit/5fcf76af90) | feat(cli): add theme picker and CLI color themes (#248, #305) | 03 Sep 2026 | `0.5.4` | [@harshthakur3](https://github.com/harshthakur3) |
| [`a1bab61`](https://github.com/ARPAHLS/skillware/commit/a1bab615ac) | Add mail CLI and config for gmail_handler operator UX (#292) | 19 Aug 2026 | `0.5.1` | [@rosspeili](https://github.com/rosspeili) |
| [`50c08fb`](https://github.com/ARPAHLS/skillware/commit/50c08fb6cf) | feat(cli): interactive paths editor, tiered help, and nav (#247) (#285) | 12 Aug 2026 | `0.4.9` | [@rosspeili](https://github.com/rosspeili) |
| [`eb20942`](https://github.com/ARPAHLS/skillware/commit/eb2094237f) | feat(config,cli): persistent YAML config and skillware config show (#246) (#283) | 10 Aug 2026 | `0.4.9` | [@rosspeili](https://github.com/rosspeili) |
| [`9de244b`](https://github.com/ARPAHLS/skillware/commit/9de244b3ee) | feat(loader,cli): inspect-only load and skillware doctor (#235) (#282) | 09 Aug 2026 | `0.4.9` | [@rosspeili](https://github.com/rosspeili) |
| [`c22c8df`](https://github.com/ARPAHLS/skillware/commit/c22c8df4d2) | feat(cli): add skillware paths and shared discovery module (#249) | 10 Jul 2026 | `0.4.5` | [@rosspeili](https://github.com/rosspeili) |
| [`b867202`](https://github.com/ARPAHLS/skillware/commit/b8672027ae) | docs: add CLI splash art and interactive menu screenshot to cli.md | 08 Jul 2026 | `0.4.3` | [@rosspeili](https://github.com/rosspeili) |
| [`087b0b3`](https://github.com/ARPAHLS/skillware/commit/087b0b33cb) | feat(cli): fix splash logo and add Rich gradient branding | 08 Jul 2026 | `0.4.2` | [@rosspeili](https://github.com/rosspeili) |
| [`93d0d9e`](https://github.com/ARPAHLS/skillware/commit/93d0d9e889) | docs: align CLI docs with examples menu and pip-install behavior (#194) | 29 Jun 2026 | `0.4.0` | [@uttam12331](https://github.com/uttam12331) |
| [`89a99a7`](https://github.com/ARPAHLS/skillware/commit/89a99a75c6) | feat: add interactive examples menu and GitHub source links (#126) | 26 Jun 2026 | `0.3.8` | [@rosspeili](https://github.com/rosspeili) |
| [`9827812`](https://github.com/ARPAHLS/skillware/commit/9827812b11) | feat: add skillware examples CLI and list --examples (#126) | 26 Jun 2026 | `0.3.8` | [@rosspeili](https://github.com/rosspeili) |
| [`b713fe4`](https://github.com/ARPAHLS/skillware/commit/b713fe4752) | feat: add skillware test CLI for bundle tests (#83) (#188) | 24 Jun 2026 | `0.3.8` | [@rosspeili](https://github.com/rosspeili) |
| [`04a3d69`](https://github.com/ARPAHLS/skillware/commit/04a3d693dd) | Wire skillware --help to cmd_help and clean up stale [cli] mentions | 14 Jun 2026 | `0.3.6` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`dd90896`](https://github.com/ARPAHLS/skillware/commit/dd90896286) | Add __main__.py, cmd_help, --version, and move rich to core | 14 Jun 2026 | `0.3.6` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`20093df`](https://github.com/ARPAHLS/skillware/commit/20093dff79) | feat: version support policy and CLI advisory for unsupported installs (#132) (#137) | 28 May 2026 | `0.3.3` | [@rosspeili](https://github.com/rosspeili) |
| [`0bd2410`](https://github.com/ARPAHLS/skillware/commit/0bd2410e38) | Feat/issue 130 cli polish ux (#131) | 27 May 2026 | `0.3.2` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`5b68b78`](https://github.com/ARPAHLS/skillware/commit/5b68b78b70) | Feat/issue 93 cli visual redesign (#129) | 26 May 2026 | `0.3.2` | [@rizzoMartin](https://github.com/rizzoMartin) |
| [`5e524a1`](https://github.com/ARPAHLS/skillware/commit/5e524a1396) | Feat/issue 16 cli for skill discovery (#84) | 22 May 2026 | `0.2.9` | [@rizzoMartin](https://github.com/rizzoMartin) |
<!-- cli-history:end -->
