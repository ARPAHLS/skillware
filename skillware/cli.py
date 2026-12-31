# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

import argparse
import builtins
import json
import re
import subprocess
import sys
import yaml
from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from rich.table import Table
from rich.console import Console
from rich.text import Text
from rich.status import Status
from rich import box

from skillware.core.loader import SkillLoader
from skillware.core.integrity import (
    LOCKFILE_SIGNING_KEY_ENV,
    STATUS_DRIFT,
    STATUS_MISSING,
    STATUS_NEW,
    STATUS_REMOVED,
    BundleVerdict,
    VerifyReport,
    verify_bundle_fingerprints,
)
from skillware.core.matcher import SkillMatcher
from skillware.context import SkillContext
from skillware.chains import (
    ChainValidationError,
    list_chains,
    load_chain,
    required_host_input_keys,
    run_chain,
    validate_chain,
)
from skillware.core.config import (
    GLOBAL_CONFIG_FILENAME,
    PROJECT_CONFIG_FILENAME,
    format_config_sources,
    global_config_path,
    load_merged_config,
    load_project_paths_settings,
    project_config_write_path,
    save_global_presentation_theme,
    save_project_config,
)
from skillware.core.mail_config import format_mail_config_lines
from skillware.core.evm_config import format_evm_config_lines
from skillware.core.pdf_templates import format_pdf_config_lines
from skillware.cli_addressbook import (
    cmd_addressbook,
    cmd_addressbook_dispatch,
    cmd_addressbook_interactive,
    cmd_config_open,
)
from skillware.cli_mail import cmd_mail, cmd_mail_submenu
from skillware.cli_evm import cmd_evm, cmd_evm_dispatch, cmd_evm_submenu
from skillware.cli_pdf import cmd_pdf_dispatch, cmd_pdf_submenu
from skillware.cli_audit import cmd_audit_dispatch
from skillware.cli_theme import THEMES, ThemePalette, active_theme
from skillware.core.discovery import (
    SKILLWARE_SKILL_PATH_ENV,
    SkillRoot,
    bundled_skill_root,
    find_shadow_conflicts,
    get_skill_roots,
    list_flat_layout_skill_names,
    list_registry_skill_ids,
    resolution_order_summary,
)
from skillware.version_policy import (
    assess_install_health,
    emit_install_conflict_advisory,
    emit_upgrade_advisory,
    format_install_health_report,
    get_package_version_display,
)


def __getattr__(name: str) -> Any:
    """Lazily load requests to prevent importing urllib3 and certifi during CLI startup."""
    if name == "requests":
        import requests

        return requests
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")


def _active_theme() -> ThemePalette:
    """Return the configured palette; config normalization guarantees fallback."""
    return active_theme()


_DEFAULT_PALETTE = THEMES["pastel"]
TABLE_STYLE = _DEFAULT_PALETTE.heading_style
CATEGORY_STYLE = _DEFAULT_PALETTE.category_style
ID_STYLE = _DEFAULT_PALETTE.id_style
BORDER_STYLE = _DEFAULT_PALETTE.border_style
SPLASH_STYLE = _DEFAULT_PALETTE.splash_style
MENU_STYLE = _DEFAULT_PALETTE.menu_style
ERROR_STYLE = f"bold {_DEFAULT_PALETTE.error_color}"
ERROR_DIM_STYLE = f"dim {_DEFAULT_PALETTE.error_color}"
SPLASH_GRADIENT_START = _DEFAULT_PALETTE.gradient_start
SPLASH_GRADIENT_MID = _DEFAULT_PALETTE.gradient_mid
SPLASH_GRADIENT_END = _DEFAULT_PALETTE.gradient_end


def _apply_active_theme() -> None:
    """Refresh module styles from the currently merged configuration."""
    palette = _active_theme()
    global TABLE_STYLE, CATEGORY_STYLE, ID_STYLE, BORDER_STYLE
    global SPLASH_STYLE, MENU_STYLE, ERROR_STYLE, ERROR_DIM_STYLE
    global SPLASH_GRADIENT_START, SPLASH_GRADIENT_MID, SPLASH_GRADIENT_END

    TABLE_STYLE = palette.heading_style
    CATEGORY_STYLE = palette.category_style
    ID_STYLE = palette.id_style
    BORDER_STYLE = palette.border_style
    SPLASH_STYLE = palette.splash_style
    MENU_STYLE = palette.menu_style
    ERROR_STYLE = f"bold {palette.error_color}"
    ERROR_DIM_STYLE = f"dim {palette.error_color}"
    SPLASH_GRADIENT_START = palette.gradient_start
    SPLASH_GRADIENT_MID = palette.gradient_mid
    SPLASH_GRADIENT_END = palette.gradient_end


_DOCS_CLI = "docs/usage/cli.md"
_DOCS_CLI_LIST = f"{_DOCS_CLI}#skillware-list"
_DOCS_CLI_EXAMPLES = f"{_DOCS_CLI}#skillware-examples"
_DOCS_CLI_PATHS = f"{_DOCS_CLI}#skillware-paths"
_DOCS_CLI_CONFIG = f"{_DOCS_CLI}#skillware-config"
_DOCS_CLI_CONTEXT = f"{_DOCS_CLI}#skillware-context"
_DOCS_CLI_CHAIN = f"{_DOCS_CLI}#skillware-chain"
_DOCS_CLI_THEME = f"{_DOCS_CLI}#color-themes"
_DOCS_CLI_MAIL = f"{_DOCS_CLI}#skillware-mail"
_DOCS_CLI_EVM = f"{_DOCS_CLI}#skillware-evm"
_DOCS_CLI_PDF = f"{_DOCS_CLI}#skillware-pdf"
_DOCS_CLI_AUDIT = f"{_DOCS_CLI}#skillware-audit"
_DOCS_CLI_ADDRESSBOOK = f"{_DOCS_CLI}#skillware-addressbook"

HELP_GROUPS: List[Tuple[str, List[Tuple[str, str]], str]] = [
    (
        "Skills",
        [
            ("skillware list", "discover installed registry skills"),
            ("skillware list --category <n>", "filter by category"),
            (
                "skillware list --shape <s>",
                "filter by shape (atomic|workflow|middleware|stream)",
            ),
            ("skillware list --tier <t>", "filter by tier (core|cloud|enterprise)"),
            (
                "skillware list --target <t>",
                "filter by substrate (software|hardware|bioware)",
            ),
            ("skillware list --tag <kw>", "filter by domain keyword"),
            ("skillware list --issuer <h>", "filter by issuer"),
            ("skillware list --examples", "per-skill example script counts"),
            ("skillware list --skills-root <path>", "one-shot skills root override"),
            ("skillware info <id>", "view detailed skill taxonomy and metadata"),
            ("skillware test [id]", "run bundle tests via pytest"),
            ("skillware test --category <n>", "test all skills in a category"),
            ("skillware doctor [id]", "check schema, deps, and skill.py import"),
            ("skillware doctor --category <n>", "diagnose a category"),
            ("skillware doctor --install", "check editable vs PyPI install health"),
            (
                "skillware find <query>",
                "find and rank skills by intent, action, or keywords",
            ),
            (
                "skillware find <query> --inspect",
                "deep-inspect matched skill actions and parameters",
            ),
            (
                "skillware inspect <id>",
                "deep-inspect actions, parameters, and examples for a skill",
            ),
        ],
        _DOCS_CLI_LIST,
    ),
    (
        "Examples",
        [
            ("skillware examples", "list runnable scripts from examples/README.md"),
            ("skillware examples <id>", "scripts for one skill ID"),
        ],
        _DOCS_CLI_EXAMPLES,
    ),
    (
        "Paths",
        [
            ("skillware paths", "show resolution order, tiers, and shadowing"),
            ("skillware paths --skills-root <path>", "one-shot root override"),
            (
                "skillware (config -> paths)",
                "interactive paths submenu — view, edit, diagnose",
            ),
        ],
        _DOCS_CLI_PATHS,
    ),
    (
        "Config",
        [
            ("skillware config show", "merged global + project YAML (read-only)"),
        ],
        _DOCS_CLI_CONFIG,
    ),
    (
        "Context",
        [
            ("skillware context show", "registry brief (SkillContext)"),
            ("skillware context show --skill <id>", "single-skill context"),
            ("skillware context show --mode tools_only", "tool schemas only"),
            ("skillware context show --export <path>", "write context markdown"),
        ],
        _DOCS_CLI_CONTEXT,
    ),
    (
        "Chains",
        [
            ("skillware chain list", "list configured chains"),
            ("skillware chain show <name>", "show chain definition"),
            ("skillware chain validate [name]", "validate chain definitions"),
            ("skillware chain run <name> --var key=value", "execute a named chain"),
            (
                "skillware chain dry-run <name> --var key=value",
                "resolve without execute",
            ),
        ],
        _DOCS_CLI_CHAIN,
    ),
    (
        "Theme",
        [
            ("skillware theme", "interactive theme picker"),
            ("skillware theme <pastel|ocean|mono>", "set global CLI theme"),
            ("skillware (config -> theme)", "same picker from splash menu"),
        ],
        _DOCS_CLI_THEME,
    ),
    (
        "Mail",
        [
            ("skillware mail", "resolved address book and signature paths"),
            ("skillware mail addressbook init", "create user config addressbook.yaml"),
            ("skillware mail addressbook add", "interactive contact wizard"),
            ("skillware mail addressbook show", "resolved path and contact count"),
            ("skillware mail addressbook validate", "schema check"),
            ("skillware mail signature set", "paste or --file signature text"),
            (
                "skillware mail signature init",
                "default plain + HTML signature with logo",
            ),
            ("skillware (config -> mail)", "interactive mail submenu"),
        ],
        _DOCS_CLI_MAIL,
    ),
    (
        "EVM",
        [
            ("skillware evm", "resolved evm.yaml path and enabled chains"),
            ("skillware evm init", "create user evm.yaml from bundled defaults"),
            ("skillware evm chains list", "table of chains and RPC readiness"),
            ("skillware evm chain add", "interactive custom chain wizard"),
            ("skillware evm tokens list", "table of ERC-20 symbols per chain"),
            ("skillware evm token add", "register a custom ERC-20 token"),
            ("skillware evm rpc enable <chain>", "enable a chain in evm.yaml"),
            ("skillware evm validate", "schema and checksum validation"),
            ("skillware evm open [--dir]", "open evm.yaml in OS file manager"),
            ("skillware (config -> evm)", "interactive evm submenu"),
        ],
        _DOCS_CLI_EVM,
    ),
    (
        "Addressbook",
        [
            ("skillware addressbook list", "formatted contacts table"),
            ("skillware addressbook add", "interactive contact wizard"),
            ("skillware addressbook edit <id>", "update an existing contact"),
            ("skillware addressbook set-wallet <id> <0x>", "attach EVM wallet"),
            ("skillware addressbook open [--dir]", "open addressbook.yaml in OS"),
            ("skillware config open [--dir]", "open config folder in OS"),
            ("skillware mail addressbook …", "backward-compatible alias"),
            ("skillware (config -> addressbook)", "interactive addressbook submenu"),
        ],
        _DOCS_CLI_ADDRESSBOOK,
    ),
    (
        "PDF",
        [
            (
                "skillware pdf init [--dir <path>] [--output-dir <path>]",
                "initialize PDF templates dir and optional output dir",
            ),
            (
                "skillware pdf output-dir [<path>] [--global]",
                "view or configure default filled PDF output folder",
            ),
            (
                "skillware pdf import <folder> [--link] [--auto-map]",
                "batch-import PDF forms",
            ),
            (
                "skillware pdf status [--json]",
                "audit active paths, templates, maps, and XFA forms",
            ),
            (
                "skillware pdf templates list [--json]",
                "list bundled and user PDF templates",
            ),
            (
                "skillware pdf map-generate --missing",
                "scaffold schema maps for unmapped forms",
            ),
            (
                "skillware pdf map-generate <pdf> [--out <yaml>]",
                "generate schema map for one PDF",
            ),
            (
                "skillware pdf inspect <pdf> [--json]",
                "inspect widgets, XFA status, radio groups",
            ),
            (
                "skillware pdf map-validate <pdf> <yaml>",
                "validate schema map against PDF widgets",
            ),
            ("skillware pdf guide", "print schema spec and manual authoring tips"),
            ("skillware pdf open", "open active PDF templates dir in OS file manager"),
            ("skillware (config -> pdf)", "interactive pdf submenu"),
        ],
        _DOCS_CLI_PDF,
    ),
    (
        "Audit",
        [
            (
                "skillware audit inspect <file> [--table] [--json]",
                "readable audit events; filters --skill, --action, --status, --tail",
            ),
            (
                "skillware audit verify <file> [--json]",
                "check the hash chain; exit 0 valid, 1 tampered, 2 unreadable",
            ),
            (
                "skillware audit summary <file> [--json]",
                "calls, errors, latency, tokens, and cost per skill and action",
            ),
        ],
        _DOCS_CLI_AUDIT,
    ),
    (
        "General",
        [
            ("skillware", "interactive menu (splash + numbered options)"),
            ("skillware --help", "grouped command reference"),
            ("skillware --version", "installed package version"),
        ],
        _DOCS_CLI,
    ),
]

_PATHS_SUBMENU = [
    ("1", "view", "show resolution order, tiers, and shadowing"),
    ("2", "bundled", "view bundled registry root (read-only)"),
    ("3", "project", "set project path (auto or explicit directory)"),
    ("4", "external", "add or remove external skill roots"),
    ("5", "shadows", "shadowing summary only"),
    ("6", "flat", "diagnose flat-layout skills not shown in list"),
]

_THEME_CHOICES = [
    ("1", "pastel", "original Skillware palette"),
    ("2", "ocean", "deep blue, sky, and cyan"),
    ("3", "mono", "grayscale"),
]

_NAV_EXIT = "exit"
_NAV_BACK = "back"

# Interactive help topics: (key, slug, summary, HELP_GROUPS index or special tag)
_HELP_MENU: List[Tuple[str, str, str, Union[int, str]]] = [
    ("1", "skills", "list, find, test, doctor", 0),
    ("2", "examples", "indexed runnable scripts", 1),
    ("3", "paths", "resolution and path editor", 2),
    ("4", "config", "merged YAML settings", 3),
    ("5", "context", "registry brief (SkillContext)", 4),
    ("6", "chains", "list, validate, run named chains", 5),
    ("7", "theme", "CLI color theme picker", 6),
    ("8", "mail", "address book and signature setup", 7),
    ("9", "evm", "chains, tokens, and RPC config", 8),
    ("10", "addressbook", "shared contacts, identity, and wallets", 9),
    ("11", "pdf", "PDF form templates, XFA audit, mapping, validation", 10),
    ("12", "audit", "inspect, verify, and summarize audit logs", 11),
    ("13", "general", "menu, help, version", 12),
    ("14", "install", "pip install skillware", "install"),
    ("15", "docs", "full CLI guide online", "docs"),
    ("16", "interactive", "numbered splash menu", "interactive"),
]

_CLI_USAGE_EXAMPLES: Tuple[str, ...] = (
    "skillware list --category compliance",
    "skillware list --shape middleware",
    "skillware list --examples --category dev_tools",
    "skillware info optimization/prompt_rewriter",
    'skillware find "send email with attachments"',
    'skillware find "verify deepfake" --inspect',
    "skillware examples compliance/tos_evaluator",
    "skillware test finance/wallet_screening",
    "skillware paths",
    "skillware config show",
    "skillware context show",
    "skillware chain list",
    "skillware theme ocean",
    "skillware mail addressbook show",
    "skillware doctor --category compliance",
    "skillware audit verify logs/skill_audit.jsonl",
)
_SPLASH_LOGO_LINES = (
    "  ███████╗██╗  ██╗██╗██╗     ██╗     ██╗    ██╗ █████╗ ██████╗ ███████╗",
    "  ██╔════╝██║ ██╔╝██║██║     ██║     ██║    ██║██╔══██╗██╔══██╗██╔════╝",
    "  ███████╗█████╔╝ ██║██║     ██║     ██║ █╗ ██║███████║██████╔╝█████╗",
    "  ╚════██║██╔═██╗ ██║██║     ██║     ██║███╗██║██╔══██║██╔══██╗██╔══╝",
    "  ███████║██║  ██╗██║███████╗███████╗╚███╔███╔╝██║  ██║██║  ██║███████╗",
    "  ╚══════╝╚═╝  ╚═╝╚═╝╚══════╝╚══════╝ ╚══╝╚══╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚══════╝",
)

_EXAMPLES_README_REL = Path("examples") / "README.md"
_PARENT_WALK_LIMIT = 6
_SKILL_ID_PATTERN = re.compile(r"`([\w-]+/[\w-]+)`")
_EXAMPLES_GITHUB_BLOB_BASE = "https://github.com/ARPAHLS/skillware/blob/main/examples"
_EXAMPLES_README_GITHUB_URL = (
    "https://github.com/ARPAHLS/skillware/blob/main/examples/README.md"
)
_EXAMPLES_README_RAW_URL = (
    "https://raw.githubusercontent.com/ARPAHLS/skillware/main/examples/README.md"
)
_EXAMPLES_INDEX_SOURCE = Union[Path, str]


def _flatten_table_cell(text: str, max_len: int = 80) -> str:
    """Strip markdown backticks and truncate for compact terminal tables."""
    cleaned = " ".join(text.replace("`", "").split())
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1] + "…"
    return cleaned


def _examples_readme_display_path(source: _EXAMPLES_INDEX_SOURCE) -> str:
    """Prefer a short relative path in CLI output; GitHub URL when loaded remotely."""
    if isinstance(source, str):
        return source
    try:
        return source.relative_to(Path.cwd()).as_posix()
    except ValueError:
        return "examples/README.md"


def _example_github_url(script: str) -> str:
    """Canonical GitHub blob URL for an indexed example script."""
    return f"{_EXAMPLES_GITHUB_BLOB_BASE}/{script}"


def _example_github_cell(script: str) -> Text:
    """Compact clickable label for the examples table (full URL is the link target)."""
    url = _example_github_url(script)
    return Text.from_markup(f'[link="{url}" dim {SPLASH_STYLE}]{script}[/link]')


def _examples_readme_path() -> Optional[Path]:
    """Resolve a local examples/README.md from checkout or cwd walk."""
    candidates: List[Path] = []

    package_root = Path(__file__).resolve().parent.parent
    candidates.append(package_root.parent / _EXAMPLES_README_REL)

    cwd = Path.cwd()
    for directory in [cwd, *list(cwd.parents)[:_PARENT_WALK_LIMIT]]:
        candidates.append(directory / _EXAMPLES_README_REL)

    seen = set()
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            return resolved

    return None


def _fetch_examples_readme_from_github() -> Optional[str]:
    """Download examples/README.md from the canonical repo on GitHub."""
    import requests

    try:
        response = requests.get(_EXAMPLES_README_RAW_URL, timeout=10)
        response.raise_for_status()
        return response.text
    except (requests.RequestException, OSError):
        return None


def _parse_examples_index_text(text: str) -> List[Dict[str, Any]]:
    """Parse the Runnable Scripts table from examples/README.md content."""
    section_start = text.find("## Runnable Scripts")
    if section_start == -1:
        return []

    rows: List[Dict[str, Any]] = []
    for line in text[section_start:].splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or ":---" in stripped:
            continue
        if "Script" in stripped and "Skill ID" in stripped:
            continue

        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 5:
            continue

        script = cells[0].strip("`")
        skill_ids = _SKILL_ID_PATTERN.findall(cells[1])
        if not skill_ids:
            skill_ids = [part.strip() for part in cells[1].split(",") if part.strip()]

        rows.append(
            {
                "script": script,
                "skill_ids": skill_ids,
                "provider": cells[2],
                "extra": cells[3],
                "env_vars": cells[4],
            }
        )

    return rows


def _parse_examples_index(readme_path: Path) -> List[Dict[str, Any]]:
    """Parse the Runnable Scripts table from a local examples/README.md file."""
    return _parse_examples_index_text(readme_path.read_text(encoding="utf-8"))


def _example_counts_by_skill(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """Map skill ID to indexed script count (multi-skill rows count toward each ID)."""
    counts: Dict[str, int] = defaultdict(int)
    for row in rows:
        for skill_id in row["skill_ids"]:
            counts[skill_id] += 1
    return dict(counts)


def _load_examples_index() -> (
    Tuple[List[Dict[str, Any]], Optional[_EXAMPLES_INDEX_SOURCE]]
):
    readme_path = _examples_readme_path()
    if readme_path is not None:
        return (
            _parse_examples_index_text(readme_path.read_text(encoding="utf-8")),
            readme_path,
        )

    text = _fetch_examples_readme_from_github()
    if text is not None:
        return _parse_examples_index_text(text), _EXAMPLES_README_GITHUB_URL

    return [], None


def _get_skill_roots(skills_root_override: Optional[Path] = None) -> List[Path]:
    """Return existing skill root paths in loader resolution order."""
    return [root.path for root in get_skill_roots(skills_root_override)]


def _short_description(data: Dict[str, Any], max_len: int = 80) -> str:
    """Return short_description if present, else first sentence of description truncated."""
    short = data.get("short_description", "").strip()
    if short:
        return short[:max_len] + ("…" if len(short) > max_len else "")

    desc = data.get("description", "").strip()

    seps = [".", "!", "?"]

    for sep in seps:
        idx = desc.find(sep)
        if idx != -1:
            desc = desc[: idx + 1]
            break

    return desc[:max_len] + ("…" if len(desc) > max_len else "")


def _discover_skills(
    skills_root_override: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Walk all skill roots and return a list of dicts with each skill's metadata."""
    roots = _get_skill_roots(skills_root_override)

    skills = []
    seen_ids = set()

    for root in roots:
        for manifest_path in root.glob("*/*/manifest.yaml"):

            if not SkillLoader._is_skill_dir(manifest_path.parent):
                continue

            with open(manifest_path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}

            skill_id = f"{manifest_path.parent.parent.name}/{manifest_path.parent.name}"

            # skip duplicates found in multiple roots
            if skill_id in seen_ids:
                continue
            seen_ids.add(skill_id)

            issuer = data.get("issuer") or {}
            target_raw = data.get("target") or ["software"]
            target = (
                [str(t).strip().lower() for t in target_raw]
                if isinstance(target_raw, list)
                else [str(target_raw).strip().lower()]
            )

            skills.append(
                {
                    "id": skill_id,
                    "category": manifest_path.parent.parent.name,
                    "name": manifest_path.parent.name,
                    "version": data.get("version", "?").strip(),
                    "shape": str(data.get("shape") or "atomic").strip().lower(),
                    "tier": str(data.get("tier") or "core").strip().lower(),
                    "target": target,
                    "tags": [
                        str(t).strip().lower()
                        for t in (data.get("tags") or [])
                        if isinstance(t, str)
                    ],
                    "description": _short_description(data),
                    "requirements": ", ".join(data.get("requirements") or []).strip(),
                    "issuer": issuer.get("github") or issuer.get("name") or "",
                    "deprecated": bool(data.get("deprecated", False)),
                }
            )

    return skills


def _resolve_pytest_targets(
    skills_root_override: Optional[Path] = None,
    skill_id: Optional[str] = None,
    category: Optional[str] = None,
) -> Tuple[List[Path], Optional[str]]:
    """Build pytest path arguments for bundle tests (skills/**/test_skill.py)."""
    if skill_id and category:
        return [], "Use either a skill ID or --category, not both."

    roots = _get_skill_roots(skills_root_override)
    if not roots:
        return [], "No skill roots found. Check --skills-root or SKILLWARE_SKILL_PATH."

    if skill_id:
        parts = skill_id.split("/")
        if len(parts) != 2 or not all(parts):
            return (
                [],
                f"Invalid skill ID '{skill_id}'. Expected category/skill_name.",
            )

        category_name, skill_name = parts
        searched: List[Path] = []
        for root in roots:
            test_path = root / category_name / skill_name / "test_skill.py"
            searched.append(test_path)
            if test_path.is_file():
                return [test_path], None

        lines = [f"No bundle test found for '{skill_id}'."]
        for path in searched:
            lines.append(f"  looked for: {path}")
        return [], "\n".join(lines)

    if category:
        targets: List[Path] = []
        searched = []
        for root in roots:
            category_dir = root / category
            searched.append(category_dir)
            if category_dir.is_dir():
                targets.append(category_dir)

        if targets:
            return targets, None

        lines = [f"No skills directory found for category '{category}'."]
        for path in searched:
            lines.append(f"  looked for: {path}")
        return [], "\n".join(lines)

    return roots, None


def cmd_test(
    skills_root_override: Optional[Path] = None,
    skill_id: Optional[str] = None,
    category: Optional[str] = None,
    verbose: bool = False,
    no_header: bool = False,
    console: Optional[Console] = None,
) -> int:
    """Run bundle tests via pytest. Returns pytest's exit code."""
    _apply_active_theme()
    if console is None:
        console = Console(stderr=True)

    targets, error = _resolve_pytest_targets(
        skills_root_override=skills_root_override,
        skill_id=skill_id,
        category=category,
    )
    if error:
        console.print(error, style=ERROR_STYLE)
        return 2 if skill_id and category else 1

    pytest_args = [sys.executable, "-m", "pytest"]
    if verbose:
        pytest_args.append("-v")
    if no_header:
        pytest_args.append("--no-header")
    pytest_args.extend(str(path) for path in targets)

    result = subprocess.run(pytest_args, check=False)
    return result.returncode


def cmd_list(
    skills_root_override: Optional[Path] = None,
    category_filter: Optional[str] = None,
    issuer_filter: Optional[str] = None,
    shape_filter: Optional[str] = None,
    tier_filter: Optional[str] = None,
    target_filter: Optional[str] = None,
    tag_filter: Optional[str] = None,
    show_examples: bool = False,
    include_deprecated: bool = False,
    console: Optional[Console] = None,
) -> None:
    """Print a formatted table of all available skills."""
    _apply_active_theme()
    if console is None:
        console = Console()

    skills = _discover_skills(skills_root_override)

    if not include_deprecated:
        skills = [s for s in skills if not s.get("deprecated")]

    if category_filter:
        skills = [s for s in skills if s["category"] == category_filter]

    if issuer_filter:
        skills = [s for s in skills if s["issuer"] == issuer_filter]

    if shape_filter:
        shape_norm = shape_filter.strip().lower()
        skills = [s for s in skills if s.get("shape") == shape_norm]

    if tier_filter:
        tier_norm = tier_filter.strip().lower()
        skills = [s for s in skills if s.get("tier") == tier_norm]

    if target_filter:
        target_norm = target_filter.strip().lower()
        skills = [
            s
            for s in skills
            if target_norm in [str(t).lower() for t in s.get("target", [])]
        ]

    if tag_filter:
        tag_norm = tag_filter.strip().lower()
        skills = [
            s
            for s in skills
            if any(tag_norm == t or tag_norm in t for t in s.get("tags", []))
        ]

    if not skills:
        console.print("No skills found.")
        return

    example_counts: Dict[str, int] = {}
    if show_examples:
        rows, readme_source = _load_examples_index()
        if readme_source is None:
            console.print(
                "examples/README.md not found locally or on GitHub; "
                "cannot show example counts.",
                style=ERROR_STYLE,
            )
        else:
            example_counts = _example_counts_by_skill(rows)

    table = Table(
        box=box.SIMPLE_HEAVY,
        border_style=BORDER_STYLE,
        header_style=TABLE_STYLE,
        expand=True,
    )

    table.add_column("ID", style=ID_STYLE, no_wrap=True, ratio=2)
    table.add_column("VERSION", style="dim", no_wrap=True, ratio=1)
    table.add_column("SHAPE", style="dim", no_wrap=True, ratio=1)
    table.add_column("TIER", style="dim", no_wrap=True, ratio=1)
    table.add_column("TARGET", style="dim", no_wrap=True, ratio=1)
    table.add_column("CATEGORY", style=CATEGORY_STYLE, no_wrap=True, ratio=1)
    table.add_column("ISSUER", style="dim", no_wrap=True, ratio=1)
    table.add_column("DESCRIPTION", ratio=3)
    table.add_column("REQUIREMENTS", style="dim", ratio=2)
    if show_examples:
        table.add_column("EXAMPLES", style="dim", no_wrap=True, ratio=1)

    for skill in skills:
        target_val = skill.get("target") or ["software"]
        target_str = (
            "+".join(target_val) if isinstance(target_val, list) else str(target_val)
        )
        row = [
            skill["id"],
            skill["version"],
            skill.get("shape", "atomic"),
            skill.get("tier", "core"),
            target_str,
            skill["category"],
            skill["issuer"],
            skill["description"],
            skill["requirements"],
        ]
        if show_examples:
            count = example_counts.get(skill["id"], 0)
            row.append(str(count) if count else "-")
        table.add_row(*row)

    console.print(table)
    console.print(
        "Optional runtime deps: see docs/usage/install_extras.md",
        style="dim",
    )


def cmd_info(
    skill_id: str,
    skills_root_override: Optional[Path] = None,
    console: Optional[Console] = None,
) -> int:
    """Print detailed metadata and taxonomy panel for a skill."""
    _apply_active_theme()
    if console is None:
        console = Console()

    skills = _discover_skills(skills_root_override)
    skill = next((s for s in skills if s["id"] == skill_id), None)
    if not skill:
        console.print(f"Skill '{skill_id}' not found.", style=ERROR_STYLE)
        return 1

    from rich.panel import Panel

    shape = skill.get("shape", "atomic")
    tier = skill.get("tier", "core")
    target_list = skill.get("target") or ["software"]
    target_str = (
        ", ".join(target_list) if isinstance(target_list, list) else str(target_list)
    )
    tags_list = skill.get("tags") or []
    tags_str = ", ".join(tags_list) if tags_list else "—"

    shape_descriptions = {
        "atomic": "Single-step tool execution returning a deterministic output",
        "workflow": "Multi-step interactive flow with preview/confirmation",
        "middleware": "Interceptor inspecting, sanitizing, or gating inputs/outputs",
        "stream": "Continuous or chunked streaming event processor",
    }
    shape_desc = shape_descriptions.get(shape, "")
    shape_line = f"{shape} ({shape_desc})" if shape_desc else shape

    tier_descriptions = {
        "core": "Bundled open-source, local offline execution",
        "cloud": "Cloud API endpoints or hosted models",
        "enterprise": "Requires enterprise credentials or infrastructure",
    }
    tier_desc = tier_descriptions.get(tier, "")
    tier_line = f"{tier} ({tier_desc})" if tier_desc else tier

    content = (
        f"[bold]ID:[/bold] {skill['id']}\n"
        f"[bold]Version:[/bold] {skill['version']}\n"
        f"[bold]Category:[/bold] {skill['category']}\n"
        f"[bold]Issuer:[/bold] {skill['issuer'] or '—'}\n"
        f"[bold]Description:[/bold] {skill['description']}\n"
        f"[bold]Requirements:[/bold] {skill['requirements'] or '—'}\n\n"
        f"[bold cyan]Taxonomy:[/bold cyan]\n"
        f"  [bold]Shape:[/bold]  {shape_line}\n"
        f"  [bold]Tier:[/bold]   {tier_line}\n"
        f"  [bold]Target:[/bold] {target_str}\n"
        f"  [bold]Tags:[/bold]   {tags_str}"
    )

    panel = Panel(
        content,
        title=f"Skill Info: {skill_id}",
        border_style=BORDER_STYLE,
        expand=False,
    )
    console.print(panel)
    return 0


def cmd_find(
    query: str,
    skills_root_override: Optional[Path] = None,
    top_k: int = 5,
    category: Optional[str] = None,
    ready_only: bool = False,
    shape: Optional[str] = None,
    tier: Optional[str] = None,
    target: Optional[str] = None,
    tag: Optional[str] = None,
    min_confidence: int = 15,
    json_output: bool = False,
    inspect_target: Optional[str] = None,
    console: Optional[Console] = None,
    as_json: bool = False,
    inspect: Any = None,
    min_score: Optional[int] = None,
    limit: Optional[int] = None,
) -> int:
    """Find and rank skills by intent, action, or keywords."""
    _apply_active_theme()
    if console is None:
        console = Console()

    if as_json:
        json_output = True
    if min_score is not None:
        min_confidence = min_score
    if limit is not None:
        top_k = limit
    if inspect_target is None and inspect is not None:
        inspect_target = inspect if isinstance(inspect, str) else ""

    roots = [skills_root_override] if skills_root_override else None
    matcher = SkillMatcher(roots=roots)

    if inspect_target is not None:
        target_id = inspect_target.strip()
        if not target_id:
            results = matcher.search(
                query,
                top_k=1,
                category=category,
                ready_only=ready_only,
                shape=shape,
                tier=tier,
                target=target,
                tag=tag,
                min_confidence=min_confidence,
            )
            if not results:
                console.print(
                    f"No skills found matching '{query}' to inspect.",
                    style=ERROR_STYLE,
                )
                return 1
            target_id = results[0].skill_id

        return _render_find_inspection(matcher, target_id, console=console)

    results = matcher.search(
        query,
        top_k=top_k,
        category=category,
        ready_only=ready_only,
        shape=shape,
        tier=tier,
        target=target,
        tag=tag,
        min_confidence=min_confidence,
    )

    if json_output:
        import json

        payload = [r.to_dict() for r in results]
        console.print(json.dumps(payload, indent=2), soft_wrap=True)
        return 0

    if not results:
        console.print(f"No skills found matching '{query}'.", style=CATEGORY_STYLE)
        console.print(
            "Try broader keywords or browse all categories with 'skillware list'.",
            style="dim",
        )
        return 0

    table = Table(
        box=box.SIMPLE_HEAVY,
        border_style=BORDER_STYLE,
        header_style=TABLE_STYLE,
        expand=False,
    )

    table.add_column("MATCH", no_wrap=True)
    table.add_column("ID", style=ID_STYLE, no_wrap=True)
    table.add_column("CATEGORY", style=CATEGORY_STYLE, no_wrap=True)
    table.add_column("SUMMARY")
    table.add_column("FRESHNESS", style="dim", no_wrap=True)
    table.add_column("STATUS", no_wrap=True)

    for r in results:
        if r.confidence_pct >= 80:
            match_style = f"bold {ID_STYLE}"
        elif r.confidence_pct >= 50:
            match_style = CATEGORY_STYLE
        else:
            match_style = "dim"
        match_cell = Text(f"{r.confidence_pct}%", style=match_style)

        if r.is_ready:
            status_cell = Text("Ready", style=ID_STYLE)
        else:
            missing_text = f"Missing: {', '.join(r.missing_prerequisites)}"
            status_cell = Text(
                _flatten_table_cell(missing_text, 36), style=CATEGORY_STYLE
            )

        table.add_row(
            match_cell,
            r.skill_id,
            r.category,
            r.summary,
            r.last_updated,
            status_cell,
        )

    console.print(table)
    console.print(
        f"Found {len(results)} skill(s) matching '{query}'.",
        style="dim",
    )
    console.print(
        "Tip: Run 'skillware info <skill_id>' for taxonomy details or "
        "'skillware doctor <skill_id>' to check prerequisites.",
        style="dim",
    )
    return 0


def _render_find_inspection(
    matcher: SkillMatcher,
    skill_id: str,
    console: Optional[Console] = None,
) -> int:
    """Render deep-inspection panel for a skill discovered via find."""
    _apply_active_theme()
    if console is None:
        console = Console()

    info = matcher.inspect(skill_id)
    if not info:
        console.print(f"Skill '{skill_id}' not found in registry.", style=ERROR_STYLE)
        return 1

    from rich.panel import Panel

    shape = info.get("shape", "atomic")
    tier = info.get("tier", "core")
    target_list = info.get("target") or ["software"]
    target_str = (
        ", ".join(target_list) if isinstance(target_list, list) else str(target_list)
    )
    tags_list = info.get("tags") or []
    tags_str = ", ".join(tags_list) if tags_list else "-"

    if info["is_ready"]:
        readiness_line = f"[{ID_STYLE}]Ready (all prerequisites met)[/{ID_STYLE}]"
    else:
        missing_str = ", ".join(info["missing_prerequisites"])
        readiness_line = (
            f"[{CATEGORY_STYLE}]Missing prerequisites: {missing_str}[/{CATEGORY_STYLE}]"
        )

    actions_dict = info.get("actions") or {}
    if actions_dict:
        act_lines = []
        for a_name, a_desc in actions_dict.items():
            desc_part = f" - {a_desc}" if a_desc else ""
            act_lines.append(f"  - [bold]{a_name}[/bold]{desc_part}")
        actions_str = "\n".join(act_lines[:8])
        if len(actions_dict) > 8:
            actions_str += f"\n  - ... and {len(actions_dict) - 8} more action(s)"
    else:
        actions_str = "  -"

    params_list = info.get("parameters") or []
    params_str = ", ".join(params_list[:12]) if params_list else "-"
    if len(params_list) > 12:
        params_str += f", ... (+{len(params_list) - 12} more)"

    examples_list = info.get("examples") or []
    examples_str = (
        "\n".join(f"  - {ex}" for ex in examples_list) if examples_list else "  -"
    )

    content = (
        f"[bold]ID:[/bold] {info['skill_id']}\n"
        f"[bold]Version:[/bold] {info['version']}\n"
        f"[bold]Category:[/bold] {info['category']}\n"
        f"[bold]Issuer:[/bold] {info['issuer'] or '-'}\n"
        f"[bold]Freshness:[/bold] {info['last_updated']}\n"
        f"[bold]Status:[/bold] {readiness_line}\n"
        f"[bold]Summary:[/bold] {info['summary']}\n\n"
        f"[bold cyan]Taxonomy:[/bold cyan]\n"
        f"  [bold]Shape:[/bold]  {shape}\n"
        f"  [bold]Tier:[/bold]   {tier}\n"
        f"  [bold]Target:[/bold] {target_str}\n"
        f"  [bold]Tags:[/bold]   {tags_str}\n\n"
        f"[bold cyan]Supported Actions:[/bold cyan]\n"
        f"{actions_str}\n\n"
        f"[bold cyan]Parameters:[/bold cyan] {params_str}\n\n"
        f"[bold cyan]Runnable Examples:[/bold cyan]\n"
        f"{examples_str}"
    )

    panel = Panel(
        content,
        title=f"Skill Inspection: {skill_id}",
        border_style=BORDER_STYLE,
        expand=False,
    )
    console.print(panel)
    return 0


def cmd_examples(
    skill_id: Optional[str] = None,
    console: Optional[Console] = None,
) -> int:
    """Print runnable example scripts from examples/README.md."""
    _apply_active_theme()
    if console is None:
        console = Console()

    rows, readme_source = _load_examples_index()
    if readme_source is None:
        console.print(
            "Could not load examples/README.md from the repo or GitHub.",
            style=ERROR_STYLE,
        )
        return 1

    if skill_id:
        parts = skill_id.split("/")
        if len(parts) != 2 or not all(parts):
            console.print(
                f"Invalid skill ID '{skill_id}'. Expected category/skill_name.",
                style=ERROR_STYLE,
            )
            return 2

        rows = [row for row in rows if skill_id in row["skill_ids"]]
        if not rows:
            console.print(
                f"No indexed examples for '{skill_id}'. "
                f"See {_examples_readme_display_path(readme_source)} for the full inventory.",
                style=ERROR_STYLE,
            )
            return 1

    if not rows:
        console.print("No runnable scripts found in examples/README.md.")
        return 1

    table = Table(
        box=box.SIMPLE_HEAVY,
        border_style=BORDER_STYLE,
        header_style=TABLE_STYLE,
        expand=True,
    )
    table.add_column("SCRIPT", style=ID_STYLE, no_wrap=True, ratio=2)
    table.add_column("SKILL ID", style=CATEGORY_STYLE, ratio=2)
    table.add_column("PROVIDER", no_wrap=True, ratio=1)
    table.add_column("EXTRA", style="dim", ratio=2)
    table.add_column("GITHUB", style=f"dim {SPLASH_STYLE}", no_wrap=True, ratio=1)

    for row in rows:
        script = row["script"]
        table.add_row(
            script,
            ", ".join(row["skill_ids"]),
            _flatten_table_cell(row["provider"], max_len=36),
            _flatten_table_cell(row["extra"], max_len=48),
            _example_github_cell(script),
        )

    console.print(table)
    console.print(
        f"Full notes: {_examples_readme_display_path(readme_source)}",
        style="dim",
    )
    return 0


def _read_line(
    prompt: str, input_fn: Optional[Callable[[str], str]] = None
) -> Optional[str]:
    if input_fn is None:
        input_fn = builtins.input
    try:
        return input_fn(prompt).strip()
    except (KeyboardInterrupt, EOFError):
        return None


def _parse_nav(raw: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """
    Parse menu input. Returns ``(choice, nav)`` where ``nav`` is ``_NAV_EXIT``,
    ``_NAV_BACK``, or ``None`` for a normal command choice.
    """
    if raw is None:
        return None, _NAV_BACK
    text = raw.strip()
    if not text:
        return "", None
    key = text.lower()
    if key in ("0", "q", "quit", "exit"):
        return None, _NAV_EXIT
    if key in ("b", "back", "esc", "escape"):
        return None, _NAV_BACK
    return text, None


def _print_nav_footer(console: Console, *, show_back: bool = True) -> None:
    console.print("  ---", style="dim")
    if show_back:
        console.print("  b — back to previous menu", style="dim")
    console.print("  0 — exit Skillware", style="dim")
    console.print()


def _print_help_command_group(
    console: Console, group: Tuple[str, List[Tuple[str, str]], str]
) -> None:
    group_name, commands, doc_link = group
    console.print(Text(group_name, style=TABLE_STYLE))
    for command, description in commands:
        console.print(f"  {command} — {description}", style=MENU_STYLE)
    console.print(f"  Read more: {doc_link}", style=f"dim {SPLASH_STYLE}")
    console.print()


def _print_help_index(console: Console) -> None:
    console.print(Text("Usage", style=TABLE_STYLE))
    console.print(
        "  Run skillware and choose help (6) for full topic details.",
        style="dim",
    )
    console.print()
    console.print(Text("Topics", style=TABLE_STYLE))
    for key, slug, summary, _target in _HELP_MENU:
        console.print(f"  {key} {slug:<12}— {summary}", style=MENU_STYLE)
    console.print()


def _print_cli_usage_examples(console: Console) -> None:
    console.print(Text("CLI usage examples", style=TABLE_STYLE))
    for line in _CLI_USAGE_EXAMPLES:
        console.print(f"  {line}", style=MENU_STYLE)
    console.print()


def _print_help_static_topic(console: Console, topic: str) -> None:
    if topic == "install":
        console.print(Text("Install", style=TABLE_STYLE))
        console.print("  pip install skillware", style=MENU_STYLE)
        console.print('  pip install -e ".[dev,all]"  # local development', style="dim")
    elif topic == "docs":
        console.print(Text("Docs", style=TABLE_STYLE))
        console.print(
            "  https://github.com/arpahls/skillware/blob/main/docs/usage/cli.md",
            style=f"dim {SPLASH_STYLE}",
        )
    elif topic == "interactive":
        console.print(Text("Interactive mode", style=TABLE_STYLE))
        console.print("  skillware — open splash menu", style=MENU_STYLE)
        console.print("  1-10 or command name — run a command", style="dim")
        console.print("  0 — exit from any menu level", style="dim")
    console.print()


def _print_help_groups(console: Console, *, compact: bool = False) -> None:
    """Print all help groups (legacy flat dump). Prefer cmd_help(brief=True)."""
    console.print(Text("Usage", style=TABLE_STYLE))
    for group in HELP_GROUPS:
        _print_help_command_group(console, group)


def cmd_help_submenu(
    console: Optional[Console] = None, input_fn: Optional[Callable[[str], str]] = None
) -> Optional[str]:
    """Interactive help topics. Returns _NAV_EXIT to quit Skillware."""
    _apply_active_theme()
    if console is None:
        console = Console()

    topic_map = {key: target for key, _slug, _summary, target in _HELP_MENU}
    topic_map.update({slug: target for key, slug, _summary, target in _HELP_MENU})

    while True:
        console.print(Text("Help", style=TABLE_STYLE))
        for key, slug, summary, _target in _HELP_MENU:
            console.print(f"    [{key}] {slug:<12}— {summary}", style=MENU_STYLE)
        _print_nav_footer(console, show_back=True)

        raw = _read_line("  help> ", input_fn)
        choice, nav = _parse_nav(raw)
        if nav == _NAV_EXIT:
            return _NAV_EXIT
        if nav == _NAV_BACK:
            return None
        if not choice:
            continue

        target = topic_map.get(choice.lower())
        if target is None:
            console.print(f"  Unknown topic: '{choice}'", style=ERROR_DIM_STYLE)
            console.print()
            continue

        if isinstance(target, int):
            _print_help_command_group(console, HELP_GROUPS[target])
        else:
            _print_help_static_topic(console, target)

        pause = _read_line("  Press Enter to return to help topics… ", input_fn)
        _, pause_nav = _parse_nav(pause if pause else "")
        if pause_nav == _NAV_EXIT:
            return _NAV_EXIT
        if pause_nav == _NAV_BACK:
            continue
        console.print()


def _print_paths_submenu(console: Console) -> None:
    console.print(Text("Paths", style=TABLE_STYLE))
    console.print(
        f"  Project config: {project_config_write_path()}",
        style="dim",
    )
    console.print(
        "  Bundled registry is read-only and always available.",
        style="dim",
    )
    console.print()
    for key, name, desc in _PATHS_SUBMENU:
        console.print(f"    [{key}] {name:<10}— {desc}", style=MENU_STYLE)
    _print_nav_footer(console, show_back=True)


def _cmd_paths_show_bundled(console: Console) -> None:
    root = bundled_skill_root(include_missing=True)
    console.print(Text("Bundled registry (read-only)", style=TABLE_STYLE))
    console.print(f"  path: {root.path}", style=MENU_STYLE)
    console.print(f"  status: {'ok' if root.exists else 'missing'}", style="dim")
    if root.exists:
        skill_ids = list_registry_skill_ids(root.path)
        console.print(f"  skills: {len(skill_ids)} registry IDs", style=MENU_STYLE)
        for skill_id in skill_ids[:12]:
            console.print(f"    - {skill_id}", style="dim")
        if len(skill_ids) > 12:
            console.print(f"    … and {len(skill_ids) - 12} more", style="dim")
    console.print(
        "  Bundled skills ship with pip install skillware and cannot be edited here.",
        style="dim",
    )


def _cmd_paths_shadows_only(
    console: Console, skills_root_override: Optional[Path] = None
) -> None:
    roots = get_skill_roots(skills_root_override, for_display=True)
    conflicts = find_shadow_conflicts(roots)
    if not conflicts:
        console.print("No shadowing detected across active roots.", style=MENU_STYLE)
        return

    console.print(Text("Shadowing (first root wins)", style=TABLE_STYLE))
    for conflict in conflicts[:30]:
        console.print(
            f"  {conflict.skill_id}: "
            f"{conflict.winner.tier.value} at {conflict.winner.path} "
            f"shadows {conflict.shadowed.tier.value} at {conflict.shadowed.path}",
            style=ERROR_STYLE,
        )
    if len(conflicts) > 30:
        console.print(f"  … and {len(conflicts) - 30} more", style="dim")


def _cmd_paths_flat_diagnose(
    console: Console, skills_root_override: Optional[Path] = None
) -> None:
    roots = get_skill_roots(skills_root_override, for_display=True)
    console.print(Text("Flat-layout skills (loadable, not in list)", style=TABLE_STYLE))
    found_any = False
    for root in roots:
        if not root.exists:
            continue
        flat_names = list_flat_layout_skill_names(root.path)
        if not flat_names:
            continue
        found_any = True
        console.print(
            f"  {root.tier.value} @ {root.path}:",
            style=MENU_STYLE,
        )
        for name in flat_names:
            console.print(f"    - {name}/  (use absolute path or flat ID)", style="dim")
    if not found_any:
        console.print(
            "  No flat-layout skills found under active roots.",
            style="dim",
        )
    console.print(
        "  Registry layout category/skill_name/ appears in skillware list.",
        style="dim",
    )


def _cmd_paths_edit_project(
    console: Console, input_fn: Optional[Callable[[str], str]] = None
) -> None:
    paths = load_project_paths_settings()
    current = paths.project if paths.project is not None else "auto"
    console.print(f"  Current project path: {current}", style=MENU_STYLE)
    console.print(
        "  Enter 'auto', a directory path, or press Enter to keep.", style="dim"
    )
    raw = _read_line("  project> ", input_fn)
    if raw is None:
        console.print("  Cancelled.", style="dim")
        return
    if not raw:
        return

    if raw.lower() == "auto":
        paths.project = "auto"
    else:
        candidate = Path(raw).expanduser()
        if not candidate.is_dir():
            console.print(f"  Not a directory: {candidate}", style=ERROR_STYLE)
            return
        paths.project = str(candidate.resolve())

    target = save_project_config(paths)
    console.print(f"  Saved project path to {target}", style=ID_STYLE)


def _cmd_paths_edit_external(
    console: Console, input_fn: Optional[Callable[[str], str]] = None
) -> None:
    paths = load_project_paths_settings()
    while True:
        console.print(Text("External paths (project config)", style=TABLE_STYLE))
        if paths.external:
            for index, entry in enumerate(paths.external, start=1):
                console.print(f"    [{index}] {entry}", style=MENU_STYLE)
        else:
            console.print("    (none)", style="dim")
        console.print("  [a] add  [r] remove  [Enter] done", style="dim")
        raw = _read_line("  external> ", input_fn)
        if raw is None:
            console.print("  Cancelled.", style="dim")
            return
        if not raw:
            return

        choice = raw.lower()
        if choice == "a":
            path_raw = _read_line("  path> ", input_fn)
            if path_raw is None:
                console.print("  Cancelled.", style="dim")
                return
            if not path_raw:
                continue
            candidate = Path(path_raw).expanduser()
            if not candidate.is_dir():
                console.print(f"  Not a directory: {candidate}", style=ERROR_STYLE)
                continue
            resolved = str(candidate.resolve())
            if resolved not in paths.external:
                paths.external.append(resolved)
                target = save_project_config(paths)
                console.print(f"  Added and saved to {target}", style=ID_STYLE)
            else:
                console.print("  Path already listed.", style="dim")
        elif choice == "r":
            if not paths.external:
                console.print("  Nothing to remove.", style="dim")
                continue
            index_raw = _read_line("  remove #> ", input_fn)
            if index_raw is None:
                console.print("  Cancelled.", style="dim")
                return
            try:
                index = int(index_raw)
            except ValueError:
                console.print("  Enter a list number.", style=ERROR_STYLE)
                continue
            if index < 1 or index > len(paths.external):
                console.print("  Invalid number.", style=ERROR_STYLE)
                continue
            removed = paths.external.pop(index - 1)
            target = save_project_config(paths)
            console.print(f"  Removed {removed}; saved to {target}", style=ID_STYLE)
        else:
            console.print("  Unknown choice.", style=ERROR_DIM_STYLE)


def cmd_paths_submenu(
    skills_root_override: Optional[Path] = None,
    console: Optional[Console] = None,
    input_fn: Optional[Callable[[str], str]] = None,
) -> Optional[str]:
    """Interactive config -> paths submenu. Returns _NAV_EXIT to quit Skillware."""
    _apply_active_theme()
    if console is None:
        console = Console()

    submenu_commands = {
        "1": "view",
        "view": "view",
        "2": "bundled",
        "bundled": "bundled",
        "3": "project",
        "project": "project",
        "4": "external",
        "external": "external",
        "5": "shadows",
        "shadows": "shadows",
        "6": "flat",
        "flat": "flat",
    }

    while True:
        _print_paths_submenu(console)
        raw = _read_line("  paths> ", input_fn)
        choice, nav = _parse_nav(raw)
        if nav == _NAV_EXIT:
            return _NAV_EXIT
        if nav == _NAV_BACK:
            return None
        if not choice:
            continue

        command = submenu_commands.get(choice.lower())
        if command == "view":
            cmd_paths(skills_root_override=skills_root_override, console=console)
        elif command == "bundled":
            _cmd_paths_show_bundled(console)
        elif command == "project":
            _cmd_paths_edit_project(console, input_fn=input_fn)
        elif command == "external":
            _cmd_paths_edit_external(console, input_fn=input_fn)
        elif command == "shadows":
            _cmd_paths_shadows_only(console, skills_root_override=skills_root_override)
        elif command == "flat":
            _cmd_paths_flat_diagnose(console, skills_root_override=skills_root_override)
        elif command is None:
            console.print(f"  Unknown choice: '{choice}'", style=ERROR_DIM_STYLE)
        console.print()


def _skill_root_record(root: SkillRoot, order: int) -> Dict[str, Any]:
    """One resolvable skills root, in the shape consumed by ``paths --json``."""
    return {
        "order": order,
        "tier": root.tier.value,
        "path": str(root.path),
        "exists": bool(root.exists),
        "skill_count": len(list_registry_skill_ids(root.path)) if root.exists else None,
    }


def _paths_json_payload(cwd: Path, roots: List[SkillRoot]) -> Dict[str, Any]:
    """Machine-readable form of ``skillware paths`` for CI and agent consumption."""
    return {
        "command": "paths",
        "cwd": str(cwd),
        "roots": [
            _skill_root_record(root, index) for index, root in enumerate(roots, start=1)
        ],
        "shadowing": [
            {
                "skill_id": conflict.skill_id,
                "winner": {
                    "tier": conflict.winner.tier.value,
                    "path": str(conflict.winner.path),
                },
                "shadowed": {
                    "tier": conflict.shadowed.tier.value,
                    "path": str(conflict.shadowed.path),
                },
            }
            for conflict in find_shadow_conflicts(roots)
        ],
        "resolution_order": [
            {"label": label, "detail": detail}
            for label, detail in resolution_order_summary()
        ],
        "config": {
            "project": str(project_config_write_path()),
            "global": str(global_config_path()),
            "loaded": format_config_sources(load_merged_config()),
        },
    }


def cmd_paths(
    skills_root_override: Optional[Path] = None,
    console: Optional[Console] = None,
    json_output: bool = False,
) -> int:
    """Show skill root resolution order, tiers, and shadowing (read-only config via skillware config show)."""
    _apply_active_theme()
    if console is None:
        console = Console()

    cwd = Path.cwd().resolve()
    roots = get_skill_roots(skills_root_override, for_display=True)

    if json_output:
        # Resolve first, then serialise: JSON consumers still need a structured
        # answer when nothing resolved, not an error string meant for a terminal.
        print(json.dumps(_paths_json_payload(cwd, roots), indent=2, ensure_ascii=False))
        return 0 if roots else 1

    console.print(Text("Skill path resolution", style=TABLE_STYLE))
    console.print(f"  cwd: {cwd}", style="dim")
    console.print()

    if not roots:
        console.print(
            "No skill roots configured. Set "
            f"{SKILLWARE_SKILL_PATH_ENV} or use --skills-root.",
            style=ERROR_STYLE,
        )
        return 1

    table = Table(
        box=box.SIMPLE_HEAVY,
        border_style=BORDER_STYLE,
        header_style=TABLE_STYLE,
        expand=True,
    )
    table.add_column("ORDER", style=CATEGORY_STYLE, no_wrap=True, ratio=1)
    table.add_column("TIER", style=ID_STYLE, no_wrap=True, ratio=1)
    table.add_column("PATH", ratio=4)
    table.add_column("STATUS", no_wrap=True, ratio=1)
    table.add_column("SKILLS", style="dim", no_wrap=True, ratio=1)

    for index, root in enumerate(roots, start=1):
        skill_count = len(list_registry_skill_ids(root.path)) if root.exists else 0
        status = "ok" if root.exists else "missing"
        status_style = ID_STYLE if root.exists else ERROR_STYLE
        table.add_row(
            str(index),
            root.tier.value,
            str(root.path),
            Text(status, style=status_style),
            str(skill_count) if root.exists else "—",
        )

    console.print(table)
    console.print()

    conflicts = find_shadow_conflicts(roots)
    if conflicts:
        console.print(Text("Shadowing (first root wins on load)", style=TABLE_STYLE))
        for conflict in conflicts[:20]:
            console.print(
                f"  {conflict.skill_id}: "
                f"{conflict.winner.tier.value} at {conflict.winner.path} "
                f"shadows {conflict.shadowed.tier.value} at {conflict.shadowed.path}",
                style=ERROR_STYLE,
            )
        if len(conflicts) > 20:
            console.print(f"  … and {len(conflicts) - 20} more", style="dim")
        console.print()

    console.print(Text("Resolution order", style=TABLE_STYLE))
    for label, detail in resolution_order_summary():
        console.print(f"  {label}: {detail}", style="dim")
    console.print()

    console.print(Text("Tips", style=TABLE_STYLE))
    console.print(
        "  • One-shot override: skillware list --skills-root /path/to/skills",
        style=MENU_STYLE,
    )
    console.print(
        f"  • Persistent paths: {PROJECT_CONFIG_FILENAME} or {global_config_path()}",
        style=MENU_STYLE,
    )
    console.print(
        f"  • Legacy env override: export {SKILLWARE_SKILL_PATH_ENV}=/path/to/skills",
        style=MENU_STYLE,
    )
    console.print("  • Inspect merged config: skillware config show", style=MENU_STYLE)
    console.print(
        "  • Trust tiers: docs/security/skill-trust-model.md",
        style=f"dim {SPLASH_STYLE}",
    )
    console.print(
        "  • Flat-layout skills (<root>/<name>/) load but may not appear in list",
        style="dim",
    )
    return 0


def cmd_config_show(console: Optional[Console] = None) -> int:
    """Print merged global + project configuration (read-only)."""
    _apply_active_theme()
    if console is None:
        console = Console()

    config = load_merged_config(refresh=True)
    paths = config.paths
    console.print(Text("Skillware config", style=TABLE_STYLE))
    console.print()

    install_report = assess_install_health()
    console.print(Text("install (this Python)", style=TABLE_STYLE))
    install_style = MENU_STYLE if install_report.ok else ERROR_STYLE
    console.print(
        f"  skillware {install_report.display_version} — "
        f"{'OK' if install_report.ok else 'install conflict detected'}",
        style=install_style,
    )
    if not install_report.ok:
        console.print(
            "  Run: skillware doctor --install",
            style="dim",
        )
    console.print()

    console.print(Text("Config files", style=TABLE_STYLE))
    console.print(f"  Global (default): {global_config_path()}", style="dim")
    for line in format_config_sources(config):
        console.print(f"  Loaded: {line}", style=MENU_STYLE if config.layers else "dim")
    console.print()

    console.print(Text("presentation (active)", style=TABLE_STYLE))
    console.print(f"  theme: {config.presentation.theme}", style=MENU_STYLE)
    console.print()

    if not config.has_config_files:
        console.print(
            "No config files found — using legacy resolution "
            f"({SKILLWARE_SKILL_PATH_ENV} → ./skills/ walk → bundled).",
            style="dim",
        )
        console.print(
            f"Create {PROJECT_CONFIG_FILENAME} or {GLOBAL_CONFIG_FILENAME} to persist settings.",
            style="dim",
        )
        console.print(
            "  docs/usage/cli.md#skillware-config", style=f"dim {SPLASH_STYLE}"
        )
        console.print()
        console.print(Text("mail (resolved defaults)", style=f"bold {TABLE_STYLE}"))
        for line in format_mail_config_lines(config.mail):
            console.print(line, style=MENU_STYLE)
        console.print()
        console.print(Text("evm (resolved defaults)", style=f"bold {TABLE_STYLE}"))
        for line in format_evm_config_lines(config.evm):
            console.print(line, style=MENU_STYLE)
        console.print()
        console.print(Text("pdf (resolved defaults)", style=f"bold {TABLE_STYLE}"))
        for line in format_pdf_config_lines(config.pdf):
            console.print(line, style=MENU_STYLE)
        return 0

    console.print(Text("paths (active)", style=TABLE_STYLE))
    project_label = paths.project if paths.project is not None else "auto"
    console.print(f"  project: {project_label}", style=MENU_STYLE)
    if paths.external:
        console.print("  external:", style=MENU_STYLE)
        for entry in paths.external:
            console.print(f"    - {entry}", style="dim")
    else:
        console.print("  external: []", style=MENU_STYLE)

    order = " → ".join(paths.resolution_order)
    console.print(f"  resolution.order: {order}", style=MENU_STYLE)
    console.print(
        f"  legacy.honor_skillware_skill_path: {paths.honor_skillware_skill_path}",
        style=MENU_STYLE,
    )
    console.print()

    console.print(Text("mail (active)", style=f"bold {TABLE_STYLE}"))
    for line in format_mail_config_lines(config.mail):
        console.print(line, style=MENU_STYLE)
    console.print()

    console.print(Text("evm (active)", style=f"bold {TABLE_STYLE}"))
    for line in format_evm_config_lines(config.evm):
        console.print(line, style=MENU_STYLE)
    console.print()

    console.print(Text("pdf (active)", style=f"bold {TABLE_STYLE}"))
    for line in format_pdf_config_lines(config.pdf):
        console.print(line, style=MENU_STYLE)
    console.print()

    if config.chains:
        console.print(Text("chains (active)", style=TABLE_STYLE))
        for name in sorted(config.chains):
            definition = config.chains[name]
            console.print(
                f"  {name}: {len(definition.steps)} step(s)"
                + (f" — {definition.description}" if definition.description else ""),
                style=MENU_STYLE,
            )
        console.print()

    if config.extra:
        console.print(Text("Other sections (reserved)", style=TABLE_STYLE))
        for key in sorted(config.extra):
            console.print(f"  {key}: (present, not applied yet)", style="dim")
        console.print()

    console.print(
        "Bundled registry is always included and cannot be removed via config.",
        style="dim",
    )
    console.print(
        "Edit via interactive menu (paths, mail, themes) or YAML manually.",
        style="dim",
    )
    return 0


def _parse_host_vars(pairs: Optional[List[str]]) -> Dict[str, Any]:
    host: Dict[str, Any] = {}
    if not pairs:
        return host
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"Invalid --var {item!r}; use key=value or key=@file")
        key, raw = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"Invalid --var {item!r}; empty key")
        if raw.startswith("@"):
            path = Path(raw[1:]).expanduser()
            host[key] = path.read_text(encoding="utf-8")
        else:
            host[key] = raw
    return host


def cmd_context_show(
    *,
    skill: Optional[str] = None,
    categories: Optional[str] = None,
    roots: Optional[str] = None,
    mode: str = "brief",
    export_path: Optional[Path] = None,
    console: Optional[Console] = None,
) -> int:
    _apply_active_theme()
    if console is None:
        console = Console()

    cat_list = None
    if categories:
        cat_list = [part.strip() for part in categories.split(",") if part.strip()]

    ctx = SkillContext(
        skill=skill,
        categories=cat_list,
        roots=roots,
        mode=mode,
    )

    body = ctx.merge_system("")
    if export_path is not None:
        export_path.write_text(body, encoding="utf-8")
        console.print(f"Wrote context to {export_path}", style=MENU_STYLE)
        return 0

    console.print(Text("SkillContext", style=TABLE_STYLE))
    console.print(f"  mode: {mode}", style=MENU_STYLE)
    console.print(f"  skills: {len(ctx.skill_ids)}", style=MENU_STYLE)
    for sid in ctx.skill_ids:
        console.print(f"    - {sid}", style="dim")
    for warning in ctx.warnings:
        console.print(f"  warning: {warning}", style=ERROR_STYLE)
    console.print()
    if body.strip():
        console.print(body)
    return 0


def cmd_chain_list(console: Optional[Console] = None) -> int:
    _apply_active_theme()
    if console is None:
        console = Console()
    chains = list_chains(refresh=True)
    if not chains:
        console.print("No chains defined in config.", style="dim")
        return 0
    table = Table(
        box=box.SIMPLE_HEAVY, border_style=BORDER_STYLE, header_style=TABLE_STYLE
    )
    table.add_column("NAME", style=ID_STYLE)
    table.add_column("STEPS", style="dim")
    table.add_column("DESCRIPTION", ratio=2)
    table.add_column("WHEN", ratio=2, style="dim")
    for name in sorted(chains):
        definition = chains[name]
        table.add_row(
            name,
            str(len(definition.steps)),
            definition.description or "-",
            definition.when or "-",
        )
    console.print(table)
    return 0


def cmd_chain_show(name: str, console: Optional[Console] = None) -> int:
    _apply_active_theme()
    if console is None:
        console = Console()
    try:
        definition = load_chain(name, refresh=True)
    except ChainValidationError as exc:
        console.print(str(exc), style=ERROR_STYLE)
        return 1
    console.print(Text(f"Chain: {name}", style=TABLE_STYLE))
    if definition.description:
        console.print(f"  {definition.description}", style=MENU_STYLE)
    if definition.when:
        console.print(f"  when: {definition.when}", style="dim")
    host_keys = required_host_input_keys(definition)
    if host_keys:
        console.print("  required host_input:", style=MENU_STYLE)
        for key in host_keys:
            console.print(f"    - {key}", style="dim")
    for idx, step in enumerate(definition.steps):
        label = step.step_id or step.skill
        console.print(f"  [{idx}] {label} -> {step.skill}", style=MENU_STYLE)
        if step.when is not None:
            console.print(
                f"      when: {step.when.prior_step}.{step.when.field} "
                f"== {step.when.equals!r}",
                style="dim",
            )
    return 0


def cmd_chain_validate(name: Optional[str] = None, *, strict: bool = True) -> int:
    chains = list_chains(refresh=True)
    names = [name] if name else sorted(chains.keys())
    if not names:
        return 0
    had_error = False
    for chain_name in names:
        try:
            warnings_list = validate_chain(chain_name, strict=strict, refresh=True)
        except ChainValidationError as exc:
            print(f"error [{chain_name}]: {exc}", file=sys.stderr)
            had_error = True
            continue
        for msg in warnings_list:
            print(f"warning [{chain_name}]: {msg}", file=sys.stderr)
    return 1 if had_error else 0


def cmd_chain_run(
    name: str,
    *,
    host_vars: Optional[List[str]] = None,
    as_json: bool = False,
    dry_run: bool = False,
    console: Optional[Console] = None,
) -> int:
    _apply_active_theme()
    if console is None:
        console = Console()
    try:
        host_input = _parse_host_vars(host_vars)
    except ValueError as exc:
        console.print(str(exc), style=ERROR_STYLE)
        return 2
    try:
        result = run_chain(name, host_input=host_input, dry_run=dry_run)
    except ChainValidationError as exc:
        console.print(str(exc), style=ERROR_STYLE)
        return 1
    if as_json:
        import json

        payload = {
            "chain_name": result.chain_name,
            "status": result.status,
            "final": result.final,
            "errors": list(result.errors),
            "steps": [
                {
                    "index": step.index,
                    "skill_id": step.skill_id,
                    "status": step.status,
                    "output": step.output,
                    "skip_reason": step.skip_reason,
                }
                for step in result.steps
            ],
        }
        console.print(json.dumps(payload, indent=2))
        return 0 if result.status != "failed" else 1
    console.print(f"Chain {result.chain_name}: {result.status}", style=MENU_STYLE)
    for step in result.steps:
        console.print(
            f"  [{step.index}] {step.skill_id}: {step.status}",
            style=MENU_STYLE if step.status == "ok" else "dim",
        )
    for err in result.errors:
        console.print(f"  error: {err}", style=ERROR_STYLE)
    return 0 if result.status != "failed" else 1


def _save_global_theme_selection(selected: str, console: Console) -> None:
    """Persist a theme name globally and print effective vs saved notices."""
    target = save_global_presentation_theme(selected)
    _apply_active_theme()
    effective = load_merged_config().presentation.theme
    console.print(f"  Saved global theme '{selected}' to {target}", style=ID_STYLE)
    if effective != selected:
        console.print(
            f"  Project config keeps '{effective}' active in this directory.",
            style="dim",
        )


def cmd_theme(
    theme_name: Optional[str] = None,
    console: Optional[Console] = None,
    input_fn: Optional[Callable[[str], str]] = None,
) -> int:
    """Set or interactively choose the global CLI presentation theme."""
    _apply_active_theme()
    if console is None:
        console = Console()

    if theme_name is not None:
        selected = theme_name.lower()
        if selected not in THEMES:
            console.print(f"  Unknown theme: '{theme_name}'", style=ERROR_DIM_STYLE)
            console.print(
                f"  Choose from: {', '.join(sorted(THEMES))}",
                style="dim",
            )
            return 1
        _save_global_theme_selection(selected, console)
        return 0

    cmd_theme_picker(console=console, input_fn=input_fn, show_back=False)
    return 0


def cmd_theme_picker(
    console: Optional[Console] = None,
    input_fn: Optional[Callable[[str], str]] = None,
    *,
    show_back: bool = True,
) -> Optional[str]:
    """Select and persist a global CLI theme. Returns _NAV_EXIT when requested."""
    if console is None:
        console = Console()

    choices = {key: name for key, name, _description in _THEME_CHOICES}
    choices.update({name: name for _key, name, _description in _THEME_CHOICES})

    while True:
        _apply_active_theme()
        current = load_merged_config().presentation.theme
        console.print(Text("Theme", style=TABLE_STYLE))
        console.print(f"  Current: {current}", style=ID_STYLE)
        console.print()
        for key, name, description in _THEME_CHOICES:
            console.print(
                f"    [{key}] {name:<8}— {description}",
                style=MENU_STYLE,
            )
        _print_nav_footer(console, show_back=show_back)

        raw = _read_line("  theme> ", input_fn)
        choice, nav = _parse_nav(raw)
        if nav == _NAV_EXIT:
            return _NAV_EXIT
        if nav == _NAV_BACK:
            return None
        if not choice:
            continue

        selected = choices.get(choice.lower())
        if selected is None:
            console.print(f"  Unknown theme: '{choice}'", style=ERROR_DIM_STYLE)
            console.print()
            continue

        _save_global_theme_selection(selected, console)
        return None


def _doctor_load_target(
    skill_id: str, skills_root_override: Optional[Path] = None
) -> str:
    """Resolve skill path for doctor; honor --skills-root like list discovery."""
    if skills_root_override is not None:
        candidate = skills_root_override.expanduser().resolve() / skill_id
        if candidate.is_dir() and SkillLoader._is_skill_dir(candidate):
            return str(candidate)
    return skill_id


def _doctor_bundle_dir(
    skill_id: str, skills_root_override: Optional[Path] = None
) -> Optional[Path]:
    """Resolve the on-disk bundle directory for a skill ID, or None if it is unknown."""
    if skills_root_override is not None:
        candidate = skills_root_override.expanduser().resolve() / skill_id
        if candidate.is_dir() and SkillLoader._is_skill_dir(candidate):
            return candidate

    for root in _get_skill_roots():
        candidate = root / skill_id
        if candidate.is_dir() and SkillLoader._is_skill_dir(candidate):
            return candidate
    return None


def _doctor_verify_report(
    skill_ids: List[str],
    skills_root_override: Optional[Path],
    lockfile: Optional[Path],
    update: bool,
    all_files: bool,
    sign: bool = False,
    verify_signature: bool = False,
) -> VerifyReport:
    """Build the ``--verify`` report for the selected skills.

    A skill that cannot be mapped to a directory on disk is reported as missing rather
    than silently skipped, so a typo in the skill ID cannot pass a CI gate.
    """
    bundle_dirs: Dict[str, Path] = {}
    unresolved: List[str] = []
    for skill_id in skill_ids:
        bundle_dir = _doctor_bundle_dir(skill_id, skills_root_override)
        if bundle_dir is None:
            unresolved.append(skill_id)
        else:
            bundle_dirs[skill_id] = bundle_dir

    report = verify_bundle_fingerprints(
        bundle_dirs,
        lockfile_path=lockfile,
        all_files=all_files,
        update=update,
        sign=sign,
        verify_signature=verify_signature,
    )
    if unresolved:
        extra = tuple(
            BundleVerdict(bundle_id=skill_id, status=STATUS_MISSING, digest="")
            for skill_id in unresolved
        )
        report = VerifyReport(
            lockfile=report.lockfile,
            written=report.written,
            verdicts=report.verdicts + extra,
            signature=report.signature,
        )
    return report


def _print_verify_summary(console: Console, report: VerifyReport) -> None:
    """Print the human-readable ``--verify`` summary."""
    if report.written:
        console.print(
            f"verify: wrote {len(report.verdicts)} bundle digest(s) to {report.lockfile}",
            style="dim",
        )
    elif report.lockfile is None:
        console.print(
            f"verify: computed {len(report.verdicts)} bundle digest(s) (no lockfile given, nothing compared)",
            style="dim",
        )
    else:
        style = ID_STYLE if report.ok else ERROR_STYLE
        console.print(
            f"verify: {report.matched} matched, {report.drifted} drifted, "
            f"{report.new} untracked, {report.missing} incomplete, "
            f"{report.removed} removed ({report.lockfile})",
            style=style,
        )
    for verdict in report.verdicts:
        if verdict.status in (
            STATUS_DRIFT,
            STATUS_NEW,
            STATUS_MISSING,
            STATUS_REMOVED,
        ):
            console.print(f"  {verdict.status}: {verdict.bundle_id}", style=ERROR_STYLE)
    if report.signature is not None:
        signature = report.signature
        if signature.ok:
            console.print(
                f"signature: {signature.status} "
                f"({signature.algorithm}, {signature.sig_file})",
                style="dim",
            )
        else:
            console.print(
                f"signature error: {signature.status}: {signature.detail}",
                style=ERROR_STYLE,
            )


def _resolve_doctor_skill_ids(
    skills_root_override: Optional[Path] = None,
    skill_id: Optional[str] = None,
    category: Optional[str] = None,
) -> Tuple[List[str], Optional[str]]:
    if skill_id and category:
        return [], "Use either a skill ID or --category, not both."

    if skill_id:
        return [skill_id.replace("\\", "/").strip("/")], None

    skills = _discover_skills(skills_root_override)
    if category:
        skills = [skill for skill in skills if skill["category"] == category]

    if not skills:
        if category:
            return [], f"No skills found in category '{category}'."
        return [], "No skills found."

    return [skill["id"] for skill in skills], None


def _diagnose_skill(
    skill_id: str,
    skills_root_override: Optional[Path] = None,
) -> Tuple[str, str, str, str, str]:
    """Return (schema_status, deps_status, load_status, envs_status, detail)."""
    load_target = _doctor_load_target(skill_id, skills_root_override)
    bundle: Optional[Dict[str, Any]] = None

    from skillware.core.manifest_schema import validate_manifest_schema

    try:
        bundle = SkillLoader.load_skill(
            load_target,
            execute_module=False,
            check_requirements=True,
        )
        deps_status = "ok"
    except ImportError as exc:
        detail = _flatten_table_cell(str(exc).splitlines()[0], 72)
        return "skip", "fail", "skip", "—", detail

    manifest = (bundle or {}).get("manifest") or {}
    schema_errors = validate_manifest_schema(manifest, skill_id=skill_id)
    schema_status = "ok" if not schema_errors else "fail"
    schema_detail = "; ".join(schema_errors) if schema_errors else ""

    from skillware.core.secrets import audit_manifest_env_vars

    envs_status, envs_detail = audit_manifest_env_vars(manifest)

    try:
        SkillLoader.load_skill(
            load_target,
            execute_module=True,
            check_requirements=False,
        )
        combined_detail = ""
        if schema_detail:
            combined_detail = schema_detail
        if envs_detail:
            combined_detail = (
                f"{combined_detail}; {envs_detail}" if combined_detail else envs_detail
            )
        return schema_status, deps_status, "ok", envs_status, combined_detail
    except ImportError as exc:
        detail = _flatten_table_cell(str(exc).splitlines()[0], 72)
        parts = [p for p in [schema_detail, envs_detail, detail] if p]
        return schema_status, deps_status, "fail", envs_status, "; ".join(parts)


def _doctor_usage_error(message: str, console: Console, json_output: bool) -> int:
    if json_output:
        print(
            json.dumps(
                {
                    "command": "doctor",
                    "healthy": False,
                    "skills": [],
                    "summary": {
                        "total": 0,
                        "schema_valid": 0,
                        "fatal_failures": 0,
                        "missing_envs": 0,
                    },
                    "error": message,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        console.print(message, style=ERROR_STYLE)
    return 2


def cmd_doctor(
    skills_root_override: Optional[Path] = None,
    skill_id: Optional[str] = None,
    category: Optional[str] = None,
    console: Optional[Console] = None,
    json_output: bool = False,
    verify: bool = False,
    lockfile: Optional[Path] = None,
    update: bool = False,
    all_files: bool = False,
    sign: bool = False,
    verify_signature: bool = False,
) -> int:
    """Check manifest deps and skill.py import without running execute().

    With ``verify`` the selected bundles are also hashed: a lockfile is compared when
    one exists (drift, new, missing, or removed bundles exit 1), written when it is
    missing or ``update`` is set. ``sign`` writes a detached signature with the
    lockfile; ``verify_signature`` validates that signature before reading the
    lockfile and fails closed on any signature problem.
    """
    _apply_active_theme()
    if console is None:
        console = Console(stderr=True)

    usage_error: Optional[str] = None
    if sign and verify_signature:
        usage_error = "Use either --sign or --verify-sig, not both."
    elif sign and lockfile is None:
        usage_error = "--sign requires --lockfile PATH."
    elif verify_signature and lockfile is None:
        usage_error = "--verify-sig requires --lockfile PATH."
    elif verify_signature and update:
        usage_error = "--verify-sig cannot be combined with --update."
    elif update and lockfile is None:
        usage_error = "--update requires --lockfile PATH."
    elif sign and lockfile is not None and lockfile.is_file() and not update:
        usage_error = (
            "--sign requires a new lockfile or --update; "
            "pass --update to replace an existing lockfile."
        )
    if usage_error is not None:
        return _doctor_usage_error(usage_error, console, json_output)

    verify_enabled = (
        verify or lockfile is not None or update or sign or verify_signature
    )

    skill_ids, error = _resolve_doctor_skill_ids(
        skills_root_override=skills_root_override,
        skill_id=skill_id,
        category=category,
    )
    if error:
        if json_output:
            print(
                json.dumps(
                    {
                        "command": "doctor",
                        "healthy": False,
                        "skills": [],
                        "summary": {
                            "total": 0,
                            "schema_valid": 0,
                            "fatal_failures": 0,
                            "missing_envs": 0,
                        },
                        "error": error,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            console.print(error, style=ERROR_STYLE)
        return 2 if skill_id and category else 1

    table = Table(
        box=box.SIMPLE_HEAVY,
        border_style=BORDER_STYLE,
        header_style=TABLE_STYLE,
        expand=True,
    )
    table.add_column("ID", style=ID_STYLE, no_wrap=True, ratio=2)
    table.add_column("SCHEMA", no_wrap=True, ratio=1)
    table.add_column("DEPS", no_wrap=True, ratio=1)
    table.add_column("LOAD", no_wrap=True, ratio=1)
    table.add_column("ENVS", no_wrap=True, ratio=1)
    table.add_column("DETAIL", style="dim", ratio=4)

    fatal_failures = 0
    missing_envs_count = 0
    rows: List[Tuple[str, Text, Text, Text, Text, str]] = []
    records: List[Dict[str, Any]] = []
    spinner_label = (
        f"Diagnosing {len(skill_ids)} skill(s)…"
        if len(skill_ids) != 1
        else f"Diagnosing {skill_ids[0]}…"
    )
    # Skip the live spinner in JSON mode: stdout has to stay machine-parseable.
    spinner = (
        nullcontext()
        if json_output
        else Status(spinner_label, console=console, spinner="dots")
    )
    with spinner:
        for sid in sorted(skill_ids):
            try:
                (
                    schema_status,
                    deps_status,
                    load_status,
                    envs_status,
                    detail,
                ) = _diagnose_skill(sid, skills_root_override=skills_root_override)
            except FileNotFoundError as exc:
                console.print(str(exc), style=ERROR_STYLE)
                return 1

            if schema_status == "fail" or deps_status != "ok" or load_status == "fail":
                fatal_failures += 1

            if envs_status == "fail":
                missing_envs_count += 1

            schema_cell = (
                Text(schema_status, style=ID_STYLE)
                if schema_status == "ok"
                else (
                    Text("—", style="dim")
                    if schema_status == "skip"
                    else Text(schema_status, style=ERROR_STYLE)
                )
            )

            deps_cell = Text(
                deps_status,
                style=ID_STYLE if deps_status == "ok" else ERROR_STYLE,
            )
            if load_status == "skip":
                load_cell = Text("—", style="dim")
            elif load_status == "ok":
                load_cell = Text(load_status, style=ID_STYLE)
            else:
                load_cell = Text(load_status, style=ERROR_STYLE)

            if envs_status == "—":
                envs_cell = Text("—", style="dim")
            elif envs_status == "ok":
                envs_cell = Text(envs_status, style=ID_STYLE)
            else:
                envs_cell = Text(envs_status, style=CATEGORY_STYLE)

            rows.append(
                (sid, schema_cell, deps_cell, load_cell, envs_cell, detail or "—")
            )
            records.append(
                {
                    "id": sid,
                    "schema": schema_status,
                    "deps": deps_status,
                    "load": load_status,
                    "envs": envs_status,
                    "detail": detail or "",
                }
            )

    valid_schema_count = sum(1 for record in records if record["schema"] == "ok")

    verify_report: Optional[VerifyReport] = None
    if verify_enabled:
        verify_report = _doctor_verify_report(
            skill_ids,
            skills_root_override=skills_root_override,
            lockfile=lockfile,
            update=update,
            all_files=all_files,
            sign=sign,
            verify_signature=verify_signature,
        )
    verify_failed = verify_report is not None and not verify_report.ok

    if json_output:
        payload: Dict[str, Any] = {
            "command": "doctor",
            "healthy": not fatal_failures and not verify_failed,
            "skills": records,
            "summary": {
                "total": len(records),
                "schema_valid": valid_schema_count,
                "fatal_failures": fatal_failures,
                "missing_envs": missing_envs_count,
            },
            "error": None,
        }
        if verify_report is not None:
            payload["verify"] = verify_report.as_dict()
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 1 if fatal_failures or verify_failed else 0

    for sid, schema_cell, deps_cell, load_cell, envs_cell, detail in rows:
        table.add_row(sid, schema_cell, deps_cell, load_cell, envs_cell, detail)

    console.print(table)
    console.print(
        f"{valid_schema_count}/{len(rows)} skill manifests satisfy Manifest v2 specification",
        style="dim",
    )
    console.print(
        "SCHEMA = manifest v2 schema validity; DEPS = manifest requirements; "
        "LOAD = skill.py import; ENVS = required manifest env_vars (via EnvSecretProvider). "
        "See docs/usage/install_extras.md and docs/usage/api_keys.md",
        style="dim",
    )
    if missing_envs_count > 0:
        console.print(
            (
                f"Notice: {missing_envs_count} skill(s) declare required environment "
                "variables not set in this environment."
            ),
            style=CATEGORY_STYLE,
        )
        console.print(
            "Configure required keys before executing these skills (see docs/usage/api_keys.md).",
            style="dim",
        )
    if verify_report is not None:
        _print_verify_summary(console, verify_report)
    return 1 if fatal_failures or verify_failed else 0


def cmd_doctor_install(
    console: Optional[Console] = None,
    json_output: bool = False,
) -> int:
    """Report Python package install health (editable vs PyPI overlap)."""
    _apply_active_theme()
    if console is None:
        console = Console(stderr=True)

    report = assess_install_health()

    if json_output:
        print(
            json.dumps(
                {
                    "command": "doctor",
                    "mode": "install",
                    "healthy": report.ok,
                    "display_version": report.display_version,
                    "distribution_count": report.distribution_count,
                    "issues": [
                        {
                            "code": issue.code,
                            "message": issue.message,
                            "dist_label": issue.dist_label,
                        }
                        for issue in report.issues
                    ],
                    "fix_commands": {
                        "unix": list(report.fix_commands_unix),
                        "windows": list(report.fix_commands_windows),
                    },
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0 if report.ok else 1

    console.print(format_install_health_report(report))
    return 0 if report.ok else 1


def cmd_config_submenu(
    console: Optional[Console] = None, input_fn: Optional[Callable[[str], str]] = None
) -> Optional[str]:
    """Run configuration actions; return _NAV_EXIT only for a session exit."""
    if console is None:
        console = Console()
    menu = [
        ("1", "paths", "view, edit, and diagnose skill roots and shadowing"),
        ("2", "theme", "choose and save the CLI color theme"),
        ("3", "evm", "EVM chains, RPC endpoints, and tokens"),
        ("4", "mail", "address book and signature setup"),
        ("5", "addressbook", "shared contacts and EVM wallets"),
        ("6", "pdf", "PDF form templates, XFA audit, mapping, and validation"),
        ("7", "show", "print merged global and project configuration"),
        ("8", "open", "open configuration in the OS file manager"),
    ]
    commands = {number: name for number, name, _ in menu}
    commands.update({name: name for _, name, _ in menu})

    while True:
        _apply_active_theme()
        console.print(Text("Config", style=TABLE_STYLE))
        for number, name, description in menu:
            console.print(f"    [{number}] {name:<20}— {description}", style=MENU_STYLE)
        _print_nav_footer(console)
        choice, nav = _parse_nav(_read_line("  config> ", input_fn))
        if nav == _NAV_EXIT:
            return _NAV_EXIT
        if nav == _NAV_BACK:
            return None
        if not choice:
            continue
        command = commands.get(choice.lower())
        child_nav: Optional[Union[int, str]] = None
        if command == "paths":
            child_nav = cmd_paths_submenu(console=console, input_fn=input_fn)
        elif command == "theme":
            child_nav = cmd_theme_picker(
                console=console, input_fn=input_fn, show_back=True
            )
        elif command == "evm":
            child_nav = cmd_evm_submenu(console=console, input_fn=input_fn)
        elif command == "mail":
            child_nav = cmd_mail_submenu(console=console, input_fn=input_fn)
        elif command == "addressbook":
            child_nav = cmd_addressbook_interactive(
                console=console, input_fn=input_fn, return_navigation=True
            )
        elif command == "pdf":
            child_nav = cmd_pdf_submenu(console=console, input_fn=input_fn)
        elif command == "show":
            cmd_config_show(console=console)
        elif command == "open":
            cmd_config_open(console=console)
        else:
            console.print(f"  Unknown config choice: '{choice}'", style=ERROR_DIM_STYLE)
        if child_nav == _NAV_EXIT:
            return _NAV_EXIT
        console.print()


def _prompt_examples_skill_id(
    console: Console, input_fn: Optional[Callable[[str], str]] = None
) -> Tuple[Optional[str], Optional[str]]:
    """
    Return (skill_id or None for all, nav).
    nav is _NAV_EXIT or _NAV_BACK when the user cancels or navigates out.
    """
    console.print("  skill id (optional, Enter for all)", style="dim")
    raw = _read_line("  examples> ", input_fn)
    choice, nav = _parse_nav(raw if raw is not None else "")
    if nav == _NAV_EXIT:
        return None, _NAV_EXIT
    if nav == _NAV_BACK:
        return None, _NAV_BACK
    if raw is None:
        return None, _NAV_BACK
    if not choice:
        return None, None
    parts = choice.split("/")
    if len(parts) != 2 or not all(parts):
        console.print(
            f"  Invalid skill ID '{choice}'. Expected category/skill_name.",
            style=ERROR_DIM_STYLE,
        )
        return None, _NAV_BACK
    return choice, None


def _prompt_find_query(
    console: Console, input_fn: Optional[Callable[[str], str]] = None
) -> Tuple[Optional[str], Optional[str]]:
    """Return (query_string, nav)."""
    console.print(
        "  Search query or keywords (e.g. 'honeypot check', 'send email'):",
        style="dim",
    )
    raw = _read_line("  find> ", input_fn)
    choice, nav = _parse_nav(raw if raw is not None else "")
    if nav == _NAV_EXIT:
        return None, _NAV_EXIT
    if nav == _NAV_BACK:
        return None, _NAV_BACK
    if raw is None or not choice:
        return None, _NAV_BACK
    return choice, None


def _print_menu(console: Console, menu: List[Tuple[str, str, str]]) -> None:
    for num, name, desc in menu:
        console.print(f"    [{num}] {name:<20}— {desc}", style=MENU_STYLE)
    _print_nav_footer(console, show_back=False)


def cmd_help(console: Optional[Console] = None, *, brief: bool = True) -> None:
    """Print CLI help. Brief mode (default) shows topics + examples only."""
    _apply_active_theme()
    if console is None:
        console = Console()

    if brief:
        _print_help_index(console)
        _print_cli_usage_examples(console)
        console.print(Text("Install", style=TABLE_STYLE))
        console.print("  pip install skillware", style="dim")
        console.print()
        console.print(Text("Docs", style=TABLE_STYLE))
        console.print(
            "  https://github.com/arpahls/skillware/blob/main/docs/usage/cli.md",
            style=f"dim {SPLASH_STYLE}",
        )
        console.print()
        console.print(Text("Interactive mode", style=TABLE_STYLE))
        console.print(
            "  skillware — menu 1-7; help topic drill-down via 7", style="dim"
        )
        console.print("  0 — exit from any menu level", style="dim")
        console.print()
        return

    for group in HELP_GROUPS:
        _print_help_command_group(console, group)
    _print_cli_usage_examples(console)


def _rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    r, g, b = rgb
    return f"#{r:02x}{g:02x}{b:02x}"


def _lerp_rgb(
    start: Tuple[int, int, int], end: Tuple[int, int, int], t: float
) -> Tuple[int, int, int]:
    return (
        int(start[0] + (end[0] - start[0]) * t),
        int(start[1] + (end[1] - start[1]) * t),
        int(start[2] + (end[2] - start[2]) * t),
    )


def _splash_gradient_color(column: int, width: int) -> str:
    if width <= 1:
        return _rgb_to_hex(SPLASH_GRADIENT_START)
    t = column / (width - 1)
    if t <= 0.5:
        rgb = _lerp_rgb(SPLASH_GRADIENT_START, SPLASH_GRADIENT_MID, t / 0.5)
    else:
        rgb = _lerp_rgb(SPLASH_GRADIENT_MID, SPLASH_GRADIENT_END, (t - 0.5) / 0.5)
    return _rgb_to_hex(rgb)


def _gradient_text_line(line: str, width: int) -> Text:
    text = Text()
    for column, char in enumerate(line):
        text.append(char, style=_splash_gradient_color(column, width))
    return text


def _gradient_splash_text(logo_lines: Tuple[str, ...]) -> Text:
    width = max(len(line) for line in logo_lines)
    text = Text()
    for line in logo_lines:
        text.append(_gradient_text_line(line, width))
        text.append("\n")
    return text


def _package_version_str() -> str:
    return get_package_version_display()


def cmd_interactive(
    console: Optional[Console] = None, parser: Optional[argparse.ArgumentParser] = None
) -> None:
    """Launch ASCII splash screen and interactive menu."""
    _apply_active_theme()
    if console is None:
        console = Console()

    version = _package_version_str()
    logo_width = max(len(line) for line in _SPLASH_LOGO_LINES)

    console.print(_gradient_splash_text(_SPLASH_LOGO_LINES))
    console.print(
        _gradient_text_line(
            f"  Skillware v{version} — Skill Management Framework",
            logo_width,
        )
    )

    console.print(
        Text(
            "  https://skillware.site  ·  https://github.com/arpahls/skillware\n",
            style=f"dim {SPLASH_STYLE}",
        )
    )

    menu = [
        ("1", "find", "search and rank skills by intent, action, or keywords"),
        ("2", "list", "discover and display all locally installed skills"),
        ("3", "examples", "browse runnable scripts from examples/README.md"),
        ("4", "config", "configure paths, theme, evm, mail, addressbook, and pdf"),
        ("5", "test", "run bundle tests (test_skill.py) for one or all skills"),
        ("6", "doctor", "check manifest deps and skill.py import readiness"),
        ("7", "help", "grouped help topics and doc links"),
    ]

    commands = {
        "1": "find",
        "list": "list",
        "2": "list",
        "examples": "examples",
        "3": "examples",
        "test": "test",
        "4": "config",
        "config": "config",
        "paths": "paths",
        "5": "test",
        "doctor": "doctor",
        "6": "doctor",
        "help": "help",
        "7": "help",
        "mail": "mail",
        "theme": "theme",
        "evm": "evm",
        "addressbook": "addressbook",
        "pdf": "pdf",
        "find": "find",
        "search": "find",
    }

    _print_menu(console, menu)

    while True:
        raw = _read_line("  > ")
        if raw is None:
            console.print("\n  Bye.", style="dim")
            return
        choice, nav = _parse_nav(raw)
        if nav == _NAV_EXIT:
            console.print("  Bye.", style="dim")
            return
        if nav == _NAV_BACK:
            continue
        if not choice:
            continue

        # Support direct inline 'find <query>' or 'search <query>'
        first_token = choice.lower().split()[0] if choice else ""
        if first_token in ("find", "search") and len(choice.split()) > 1:
            cmd_find(query=choice.split(maxsplit=1)[1].strip(), console=console)
            console.print()
            _print_menu(console, menu)
            continue

        command = commands.get(choice.lower())

        if command == "list":
            cmd_list(console=console)
        elif command == "find":
            query_str, find_nav = _prompt_find_query(console)
            if find_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
            if find_nav != _NAV_BACK and query_str:
                cmd_find(query=query_str, console=console)
        elif command == "examples":
            skill_id, ex_nav = _prompt_examples_skill_id(console)
            if ex_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
            if ex_nav != _NAV_BACK:
                cmd_examples(skill_id=skill_id, console=console)
        elif command == "test":
            console.print("  Running bundle tests (pytest)…", style="dim")
            cmd_test(console=console)
        elif command == "config":
            config_nav = cmd_config_submenu(console=console)
            if config_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        elif command == "paths":
            paths_nav = cmd_paths_submenu(console=console)
            if paths_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        elif command == "doctor":
            rc = cmd_doctor(console=console)
            if rc:
                console.print(
                    f"  doctor detected issues (exit code {rc})", style=ERROR_DIM_STYLE
                )
        elif command == "mail":
            mail_nav = cmd_mail_submenu(console=console)
            if mail_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        elif command == "help":
            help_nav = cmd_help_submenu(console=console)
            if help_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        elif command == "theme":
            theme_nav = cmd_theme_picker(console=console, show_back=True)
            if theme_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        elif command == "evm":
            evm_nav = cmd_evm_submenu(console=console)
            if evm_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        elif command == "addressbook":
            addressbook_nav = cmd_addressbook_interactive(
                console=console, return_navigation=True
            )
            if addressbook_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        elif command == "pdf":
            pdf_nav = cmd_pdf_submenu(console=console)
            if pdf_nav == _NAV_EXIT:
                console.print("  Bye.", style="dim")
                return
        else:
            console.print(f"  Unknown command: '{choice}'", style=ERROR_DIM_STYLE)

        console.print()
        _print_menu(console, menu)


def main() -> None:
    """CLI entry point."""
    emit_upgrade_advisory()
    emit_install_conflict_advisory()

    parser = argparse.ArgumentParser(prog="skillware", add_help=False)

    parser.add_argument(
        "-h",
        "--help",
        action="store_true",
        help="Show this help message and exit.",
    )

    _version_str = _package_version_str()

    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"skillware {_version_str}",
    )

    subparsers = parser.add_subparsers(dest="command")
    list_parser = subparsers.add_parser("list", help="List all available skills.")
    list_parser.add_argument(
        "--skills-root",
        type=Path,
        default=None,
        help="Override the skills directory path.",
    )
    list_parser.add_argument(
        "--category",
        default=None,
        help="Filter skills by category.",
    )
    list_parser.add_argument(
        "--issuer",
        default=None,
        help="Filter skills by issuer GitHub handle or name.",
    )
    list_parser.add_argument(
        "--include-deprecated",
        "--all",
        action="store_true",
        dest="include_deprecated",
        help="Include deprecated skills in the listing.",
    )
    list_parser.add_argument(
        "--shape",
        choices=["atomic", "workflow", "middleware", "stream"],
        default=None,
        help="Filter skills by execution shape (atomic, workflow, middleware, stream).",
    )
    list_parser.add_argument(
        "--tier",
        choices=["core", "cloud", "enterprise"],
        default=None,
        help="Filter skills by deployment tier (core, cloud, enterprise).",
    )
    list_parser.add_argument(
        "--target",
        choices=["software", "hardware", "bioware"],
        default=None,
        help="Filter skills by target substrate (software, hardware, bioware).",
    )
    list_parser.add_argument(
        "--tag",
        default=None,
        help="Filter skills by domain keyword or semantic tag.",
    )
    list_parser.add_argument(
        "--examples",
        action="store_true",
        help="Add EXAMPLES column with indexed script count per skill.",
    )

    info_parser = subparsers.add_parser(
        "info",
        help="View detailed skill metadata and taxonomy badge panel.",
    )
    info_parser.add_argument(
        "skill_id",
        help="Registry skill ID (category/skill_name).",
    )
    info_parser.add_argument(
        "--skills-root",
        type=Path,
        default=None,
        help="Override the skills directory path.",
    )

    find_parser = subparsers.add_parser(
        "find",
        aliases=["search"],
        help="Find and rank skills by intent, action, or keywords.",
    )
    find_parser.add_argument(
        "query",
        help="Natural language query, task intent, or keywords.",
    )
    find_parser.add_argument(
        "-n",
        "--top",
        type=int,
        default=5,
        dest="top_k",
        help="Maximum number of skills to return (default: 5).",
    )
    find_parser.add_argument(
        "-c",
        "--category",
        default=None,
        help="Filter skills by category.",
    )
    find_parser.add_argument(
        "-r",
        "--ready-only",
        action="store_true",
        help="Filter to skills with all prerequisites met.",
    )
    find_parser.add_argument(
        "--shape",
        choices=["atomic", "workflow", "middleware", "stream"],
        default=None,
        help="Filter skills by execution shape.",
    )
    find_parser.add_argument(
        "--tier",
        choices=["core", "cloud", "enterprise"],
        default=None,
        help="Filter skills by deployment tier.",
    )
    find_parser.add_argument(
        "--target",
        choices=["software", "hardware", "bioware"],
        default=None,
        help="Filter skills by target substrate.",
    )
    find_parser.add_argument(
        "--tag",
        default=None,
        help="Filter skills by domain keyword or semantic tag.",
    )
    find_parser.add_argument(
        "--min-confidence",
        type=int,
        default=15,
        help="Minimum confidence percentage threshold (default: 15).",
    )
    find_parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON array.",
    )
    find_parser.add_argument(
        "--inspect",
        nargs="?",
        const="",
        default=None,
        dest="inspect_target",
        help="Deep-inspect actions, parameters, and examples for a skill (or top match).",
    )
    find_parser.add_argument(
        "--skills-root",
        type=Path,
        default=None,
        help="Override the skills directory path.",
    )

    examples_parser = subparsers.add_parser(
        "examples",
        help="List runnable example scripts from examples/README.md.",
    )
    examples_parser.add_argument(
        "skill_id",
        nargs="?",
        default=None,
        help="Optional skill ID (category/skill_name) to filter scripts.",
    )

    test_parser = subparsers.add_parser(
        "test",
        help="Run skill bundle tests (test_skill.py) via pytest.",
    )
    test_parser.add_argument(
        "skill_id",
        nargs="?",
        default=None,
        help="Skill ID (category/skill_name) to test.",
    )
    test_parser.add_argument(
        "--skills-root",
        type=Path,
        default=None,
        help="Override the skills directory path.",
    )
    test_parser.add_argument(
        "--category",
        default=None,
        help="Run bundle tests for all skills in a category.",
    )
    test_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Pass -v to pytest.",
    )
    test_parser.add_argument(
        "--no-header",
        action="store_true",
        help="Pass --no-header to pytest.",
    )

    paths_parser = subparsers.add_parser(
        "paths",
        help="Show skill root resolution order and shadowing.",
    )
    paths_parser.add_argument(
        "--skills-root",
        type=Path,
        default=None,
        help="Override the skills directory path for this command only.",
    )
    paths_parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON to stdout.",
    )

    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Check manifest deps and skill.py import readiness.",
    )
    doctor_parser.add_argument(
        "skill_id",
        nargs="?",
        default=None,
        help="Skill ID (category/skill_name) to diagnose.",
    )
    doctor_parser.add_argument(
        "--skills-root",
        type=Path,
        default=None,
        help="Override the skills directory path.",
    )
    doctor_parser.add_argument(
        "--category",
        default=None,
        help="Diagnose all skills in a category.",
    )
    doctor_parser.add_argument(
        "--install",
        action="store_true",
        help="Check skillware package install health (editable vs PyPI conflicts).",
    )
    doctor_parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON to stdout.",
    )
    doctor_parser.add_argument(
        "--verify",
        action="store_true",
        help="Hash the selected bundles and compare them against a lockfile.",
    )
    doctor_parser.add_argument(
        "--lockfile",
        type=Path,
        default=None,
        help="Path to a bundle lockfile; written when missing, compared when present.",
    )
    doctor_parser.add_argument(
        "--update",
        action="store_true",
        help="Rewrite the lockfile passed via --lockfile (requires --lockfile).",
    )
    doctor_parser.add_argument(
        "--all-files",
        action="store_true",
        dest="all_files",
        help="Hash every file in the bundle instead of the four core files.",
    )
    doctor_parser.add_argument(
        "--sign",
        action="store_true",
        help=(
            "When writing the lockfile, also write a detached HMAC-SHA256 signature "
            f"using {LOCKFILE_SIGNING_KEY_ENV} (requires --lockfile)."
        ),
    )
    doctor_parser.add_argument(
        "--verify-sig",
        action="store_true",
        dest="verify_signature",
        help=(
            "Verify <lockfile>.sig before reading the lockfile; fails closed on any "
            "signature problem (requires --lockfile)."
        ),
    )

    config_parser = subparsers.add_parser(
        "config",
        help="Show merged Skillware configuration (read-only).",
    )
    config_subparsers = config_parser.add_subparsers(dest="config_command")
    config_subparsers.add_parser(
        "show",
        help="Print merged global and project YAML settings.",
    )
    config_open = config_subparsers.add_parser(
        "open",
        help="Open global or project config in the OS file manager.",
    )
    config_open.add_argument(
        "--dir",
        action="store_true",
        help="Open the containing directory instead of the file.",
    )

    addressbook_parser = subparsers.add_parser(
        "addressbook",
        help="Shared operator address book (mail, defi, identity).",
    )
    addressbook_sub = addressbook_parser.add_subparsers(dest="addressbook_action")
    ab_show = addressbook_sub.add_parser(
        "show", help="Show resolved path/count or inspect one contact (masked PII)."
    )
    ab_show.add_argument("contact_id", nargs="?", default=None)
    ab_show.add_argument(
        "--unmask",
        action="store_true",
        help="Reveal masked tax IDs and birthdates.",
    )
    ab_show.add_argument("--json", action="store_true", dest="json_output")
    ab_lp = addressbook_sub.add_parser(
        "set-legal-profile",
        help="Attach or update legal_profile fields on a contact.",
    )
    ab_lp.add_argument("contact_id")
    ab_lp.add_argument(
        "--type", dest="profile_type", choices=["individual", "entity"], default=None
    )
    ab_lp.add_argument("--self", dest="is_self", action="store_true", default=None)
    ab_lp.add_argument("--citizenship", default=None)
    ab_lp.add_argument("--tax-country", dest="tax_country", default=None)
    ab_lp.add_argument("--tin", default=None)
    ab_lp.add_argument("--tin-type", dest="tin_type", default=None)
    ab_lp.add_argument("--ein", default=None)
    ab_lp.add_argument("--ssn", default=None)
    ab_lp.add_argument("--giin", default=None)
    ab_lp.add_argument("--lei", default=None)
    ab_lp.add_argument("--dob", default=None)
    ab_lp.add_argument("--street", default=None)
    ab_lp.add_argument("--city", default=None)
    ab_lp.add_argument("--state", default=None)
    ab_lp.add_argument("--postal", default=None)
    ab_lp.add_argument("--country", default=None)
    ab_lp.add_argument("--entity-class", dest="entity_class", default=None)
    ab_lp.add_argument("--signatory-name", dest="signatory_name", default=None)
    ab_lp.add_argument("--signatory-title", dest="signatory_title", default=None)
    ab_init = addressbook_sub.add_parser("init", help="Create template address book.")
    ab_init.add_argument("--path", type=Path, default=None)
    ab_init.add_argument("--force", action="store_true")
    ab_list = addressbook_sub.add_parser("list", help="List contacts in a table.")
    ab_list.add_argument(
        "--with-wallet",
        action="store_true",
        help="Only contacts with public_0x.",
    )
    ab_list.add_argument("--search", default=None, help="Filter contacts.")
    ab_list.add_argument("--json", action="store_true", dest="json_output")
    ab_add = addressbook_sub.add_parser("add", help="Add a contact.")
    ab_add.add_argument("--name", dest="display_name", default=None)
    ab_add.add_argument("--email", default=None)
    ab_add.add_argument("--wallet", dest="public_0x", default=None)
    ab_add.add_argument("--aliases", default=None)
    ab_add.add_argument("--org", default=None)
    ab_add.add_argument("--id", dest="contact_id", default=None)
    ab_edit = addressbook_sub.add_parser("edit", help="Edit an existing contact.")
    ab_edit.add_argument("contact_id", nargs="?", default=None)
    ab_wallet = addressbook_sub.add_parser(
        "set-wallet",
        help="Attach or update public_0x on a contact.",
    )
    ab_wallet.add_argument("contact_id")
    ab_wallet.add_argument("wallet_0x")
    ab_remove = addressbook_sub.add_parser("remove", help="Delete a contact.")
    ab_remove.add_argument("contact_id")
    ab_remove.add_argument("--yes", action="store_true")
    addressbook_sub.add_parser("validate", help="Validate address book schema.")
    ab_set = addressbook_sub.add_parser(
        "set-path",
        help="Persist mail.addressbook_path in project config.",
    )
    ab_set.add_argument("path", nargs="?", default=None)
    ab_open = addressbook_sub.add_parser(
        "open",
        help="Open addressbook.yaml in the OS file manager.",
    )
    ab_open.add_argument(
        "--dir",
        action="store_true",
        help="Open the containing directory instead of the file.",
    )

    theme_parser = subparsers.add_parser(
        "theme",
        help="Choose or set the CLI color theme.",
    )
    theme_parser.add_argument(
        "name",
        nargs="?",
        default=None,
        choices=sorted(THEMES.keys()),
        help="Theme name (pastel, ocean, mono). Omit for interactive picker.",
    )

    mail_parser = subparsers.add_parser(
        "mail",
        help="Address book and signature settings for office/gmail_handler.",
    )
    mail_subparsers = mail_parser.add_subparsers(dest="mail_area")
    mail_addressbook = mail_subparsers.add_parser(
        "addressbook",
        help="Manage addressbook.yaml path and validation.",
    )
    mail_addressbook_sub = mail_addressbook.add_subparsers(dest="mail_action")
    mail_addressbook_sub.add_parser(
        "show", help="Show resolved path and contact count."
    )
    ab_init = mail_addressbook_sub.add_parser(
        "init", help="Create template address book."
    )
    ab_init.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Target file path (default: resolved path).",
    )
    ab_init.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing file.",
    )
    mail_addressbook_sub.add_parser("validate", help="Validate address book schema.")
    ab_add = mail_addressbook_sub.add_parser(
        "add",
        help="Add a contact (interactive wizard or flags).",
    )
    ab_add.add_argument("--name", dest="display_name", default=None)
    ab_add.add_argument("--email", default=None)
    ab_add.add_argument("--aliases", default=None, help="Comma-separated aliases.")
    ab_add.add_argument("--org", default=None)
    ab_add.add_argument("--id", dest="contact_id", default=None)
    ab_add.add_argument("--wallet", dest="public_0x", default=None)
    mail_addressbook_sub.add_parser("list", help="List contacts in a table.")
    ab_edit_mail = mail_addressbook_sub.add_parser("edit", help="Edit a contact.")
    ab_edit_mail.add_argument("contact_id", nargs="?", default=None)
    ab_wallet_mail = mail_addressbook_sub.add_parser(
        "set-wallet",
        help="Attach or update public_0x on a contact.",
    )
    ab_wallet_mail.add_argument("contact_id")
    ab_wallet_mail.add_argument("wallet_0x")
    ab_remove_mail = mail_addressbook_sub.add_parser("remove", help="Delete a contact.")
    ab_remove_mail.add_argument("contact_id")
    ab_remove_mail.add_argument("--yes", action="store_true")
    ab_open_mail = mail_addressbook_sub.add_parser(
        "open", help="Open addressbook.yaml."
    )
    ab_open_mail.add_argument("--dir", action="store_true")
    ab_set = mail_addressbook_sub.add_parser(
        "set-path",
        help="Persist mail.addressbook_path in project config.",
    )
    ab_set.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Path to addressbook.yaml.",
    )

    mail_signature = mail_subparsers.add_parser(
        "signature",
        help="Manage outbound mail signature (plain text).",
    )
    mail_signature_sub = mail_signature.add_subparsers(dest="mail_action")
    mail_signature_sub.add_parser("show", help="Show resolved signature.")
    sig_init = mail_signature_sub.add_parser(
        "init",
        help="Create template signature file or inline config.",
    )
    sig_init.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Target signature file path.",
    )
    sig_init.add_argument(
        "--inline",
        action="store_true",
        help="Store default signature in mail.signature_plain instead of a file.",
    )
    sig_init.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing signature file.",
    )
    mail_signature_sub.add_parser("validate", help="Validate configured signature.")
    mail_signature_sub.add_parser("clear", help="Remove signature from project config.")
    mail_signature_sub.add_parser(
        "profiles",
        help="List named signature profiles and active profile.",
    )
    sig_profile = mail_signature_sub.add_parser(
        "set-profile",
        help="Set active signature profile in project config.",
    )
    sig_profile.add_argument(
        "profile_id",
        nargs="?",
        default=None,
        help="Profile id (e.g. default, formal).",
    )
    sig_add = mail_signature_sub.add_parser(
        "add-profile",
        help="Register plain/HTML paths for a named signature profile.",
    )
    sig_add.add_argument(
        "profile_id",
        nargs="?",
        default=None,
        help="Profile id to create or update.",
    )
    sig_add.add_argument(
        "--html",
        type=Path,
        dest="html_path",
        default=None,
        help="Path to HTML signature file.",
    )
    sig_add.add_argument(
        "--plain",
        type=Path,
        dest="plain_path",
        default=None,
        help="Path to plain-text signature file.",
    )
    sig_set = mail_signature_sub.add_parser(
        "set",
        help="Set signature from --file or inline text argument.",
    )
    sig_set.add_argument(
        "--file",
        type=Path,
        dest="signature_file",
        default=None,
        help="Read signature text from a file.",
    )
    sig_set.add_argument(
        "text",
        nargs="?",
        default=None,
        help="Signature plain text (use --file for multi-line).",
    )

    context_parser = subparsers.add_parser(
        "context",
        help="Show registry host context (SkillContext).",
    )
    context_sub = context_parser.add_subparsers(dest="context_command")
    context_show = context_sub.add_parser("show", help="Print brief registry context.")
    context_show.add_argument("--skill", default=None, help="Single skill ID.")
    context_show.add_argument(
        "--categories",
        default=None,
        help="Comma-separated categories filter.",
    )
    context_show.add_argument(
        "--roots",
        default=None,
        help="Root tier filter: bundled, project, or external.",
    )
    context_show.add_argument(
        "--mode",
        default="brief",
        choices=["brief", "tools_only", "directives"],
        help="Context mode.",
    )
    context_show.add_argument(
        "--export",
        type=Path,
        dest="export_path",
        default=None,
        help="Write context markdown to file.",
    )

    chain_parser = subparsers.add_parser(
        "chain",
        help="List, validate, and run named skill chains.",
    )
    chain_sub = chain_parser.add_subparsers(dest="chain_command")
    chain_sub.add_parser("list", help="List configured chains.")
    chain_show = chain_sub.add_parser("show", help="Show chain definition.")
    chain_show.add_argument("name", help="Chain name.")
    chain_validate = chain_sub.add_parser(
        "validate",
        help="Validate chain definitions (exit 1 on error).",
    )
    chain_validate.add_argument(
        "name",
        nargs="?",
        default=None,
        help="Optional chain name (default: all).",
    )
    chain_run = chain_sub.add_parser("run", help="Run a named chain.")
    chain_run.add_argument("name", help="Chain name.")
    chain_run.add_argument(
        "--var",
        action="append",
        dest="host_vars",
        default=None,
        help="Host input key=value or key=@file (repeatable).",
    )
    chain_run.add_argument(
        "--json",
        action="store_true",
        help="Print ChainResult as JSON.",
    )
    chain_dry = chain_sub.add_parser(
        "dry-run",
        help="Resolve chain params without executing skills.",
    )
    chain_dry.add_argument("name", help="Chain name.")
    chain_dry.add_argument(
        "--var",
        action="append",
        dest="host_vars",
        default=None,
        help="Host input key=value or key=@file (repeatable).",
    )
    chain_dry.add_argument(
        "--json",
        action="store_true",
        help="Print resolved steps as JSON.",
    )

    evm_parser = subparsers.add_parser(
        "evm",
        help="EVM chain and RPC settings for defi skills.",
    )
    evm_sub = evm_parser.add_subparsers(dest="evm_area")
    evm_sub.add_parser("show", help="Show resolved evm.yaml path and sources.")
    evm_init = evm_sub.add_parser("init", help="Create user evm.yaml from defaults.")
    evm_init.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Target file path (default: resolved global evm.yaml).",
    )
    evm_init.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing file.",
    )
    evm_init.add_argument(
        "--yes",
        action="store_true",
        help="Non-interactive init (enable all bundled chains).",
    )
    evm_chains = evm_sub.add_parser("chains", help="Chain registry commands.")
    evm_chains_sub = evm_chains.add_subparsers(dest="evm_action")
    evm_chains_list = evm_chains_sub.add_parser("list", help="List configured chains.")
    evm_chains_list.add_argument(
        "--json",
        action="store_true",
        help="Output JSON.",
    )
    evm_chain = evm_sub.add_parser("chain", help="Manage individual chains.")
    evm_chain_sub = evm_chain.add_subparsers(dest="evm_action")
    evm_chain_add = evm_chain_sub.add_parser("add", help="Add a custom chain.")
    evm_chain_add.add_argument("--name", dest="chain_name", default=None)
    evm_chain_add.add_argument("--chain-id", dest="chain_id", type=int, default=None)
    evm_chain_add.add_argument("--rpc-env", default=None)
    evm_chain_add.add_argument("--rpc-url", default=None)
    evm_tokens = evm_sub.add_parser("tokens", help="Token registry listing.")
    evm_tokens_sub = evm_tokens.add_subparsers(dest="evm_action")
    evm_tokens_list = evm_tokens_sub.add_parser(
        "list", help="List configured ERC-20 tokens."
    )
    evm_tokens_list.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON.",
    )
    evm_token = evm_sub.add_parser("token", help="Token registry commands.")
    evm_token_sub = evm_token.add_subparsers(dest="evm_action")
    evm_token_add = evm_token_sub.add_parser("add", help="Add a custom ERC-20 token.")
    evm_token_add.add_argument("--chain", dest="chain_name", default=None)
    evm_token_add.add_argument("--symbol", default=None)
    evm_token_add.add_argument("--address", default=None)
    evm_token_add.add_argument("--decimals", type=int, default=None)
    evm_rpc = evm_sub.add_parser("rpc", help="RPC enablement helpers.")
    evm_rpc_sub = evm_rpc.add_subparsers(dest="evm_action")
    evm_rpc_enable = evm_rpc_sub.add_parser("enable", help="Enable a chain.")
    evm_rpc_enable.add_argument("chain_name", help="Chain key in evm.yaml.")
    evm_sub.add_parser("validate", help="Validate merged EVM config.")
    evm_open = evm_sub.add_parser("open", help="Open evm.yaml in the file manager.")
    evm_open.add_argument(
        "--dir",
        action="store_true",
        help="Open the containing directory instead of the file.",
    )

    pdf_parser = subparsers.add_parser(
        "pdf",
        help="PDF form template management, inspection, auto-mapping, and validation.",
    )
    pdf_sub = pdf_parser.add_subparsers(dest="pdf_area")
    pdf_init = pdf_sub.add_parser(
        "init", help="Initialize user or project PDF templates directory."
    )
    pdf_init.add_argument(
        "--dir",
        dest="pdf_dir",
        default=None,
        help="Custom project templates directory (recorded in .skillware.yaml).",
    )
    pdf_init.add_argument(
        "--output-dir",
        dest="pdf_output_dir",
        default=None,
        help="Optional default output directory for filled PDFs (auto-created, recorded in .skillware.yaml).",
    )
    pdf_out = pdf_sub.add_parser(
        "output-dir",
        help="View or configure default output directory for filled PDFs.",
    )
    pdf_out.add_argument(
        "output_dir",
        nargs="?",
        default=None,
        help="Output folder path (auto-created if missing; omit to view current setting).",
    )
    pdf_out.add_argument(
        "--global",
        action="store_true",
        dest="global_scope",
        help="Persist pdf.output_dir in global config.yaml instead of project .skillware.yaml.",
    )
    pdf_import = pdf_sub.add_parser(
        "import", help="Batch-import PDF forms into the template directory."
    )
    pdf_import.add_argument("source", help="Folder or single PDF file to import.")
    pdf_import.add_argument(
        "--copy",
        action="store_true",
        help="Copy PDF files into the template directory (default).",
    )
    pdf_import.add_argument(
        "--link",
        action="store_true",
        help="Symlink PDF files instead of copying.",
    )
    pdf_import.add_argument(
        "--auto-map",
        action="store_true",
        help="Auto-generate schema maps for imported forms lacking a .yaml map.",
    )
    pdf_status = pdf_sub.add_parser(
        "status", help="Audit template directory status and detect XFA forms."
    )
    pdf_status.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON.",
    )
    pdf_templates = pdf_sub.add_parser(
        "templates", help="List bundled and user PDF templates."
    )
    pdf_templates_sub = pdf_templates.add_subparsers(dest="pdf_action")
    pdf_templates_list = pdf_templates_sub.add_parser(
        "list", help="List bundled and user PDF templates."
    )
    pdf_templates_list.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON.",
    )
    pdf_map_gen = pdf_sub.add_parser(
        "map-generate",
        help="Auto-generate boilerplate YAML schema maps (never overwrites without --force).",
    )
    pdf_map_gen.add_argument(
        "pdf_path",
        nargs="?",
        default=None,
        help="Path to a single PDF form (omit when using --missing).",
    )
    pdf_map_gen.add_argument(
        "--out",
        default=None,
        help="Output path for the generated YAML schema map.",
    )
    pdf_map_gen.add_argument(
        "--missing",
        action="store_true",
        help="Batch-generate maps for all unmapped forms in the active template directory.",
    )
    pdf_map_gen.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing YAML schema map.",
    )
    pdf_inspect = pdf_sub.add_parser(
        "inspect",
        help="Inspect a single PDF's widgets, XFA status, and radio groups.",
    )
    pdf_inspect.add_argument("pdf_path", help="Path to the PDF form to inspect.")
    pdf_inspect.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON.",
    )
    pdf_validate = pdf_sub.add_parser(
        "map-validate",
        help="Validate a YAML schema map against a PDF's physical widgets.",
    )
    pdf_validate.add_argument("pdf_path", help="Path to the PDF form.")
    pdf_validate.add_argument("schema_path", help="Path to the YAML schema map.")
    pdf_sub.add_parser(
        "guide", help="Print schema specification and manual authoring tips."
    )
    pdf_sub.add_parser(
        "open", help="Open active PDF templates directory in the OS file manager."
    )

    audit_parser = subparsers.add_parser(
        "audit",
        help="Read-only review and hash-chain check of SkillContext audit logs.",
    )
    audit_sub = audit_parser.add_subparsers(dest="audit_command")
    audit_inspect = audit_sub.add_parser(
        "inspect",
        help="Readable audit events, after checking the whole hash chain.",
    )
    audit_inspect.add_argument("path", help="Audit log (.jsonl) to read.")
    audit_inspect.add_argument(
        "--skill", default=None, help="Skill id, or part of one (e.g. defi/)."
    )
    audit_inspect.add_argument("--action", default=None, help="Exact action name.")
    audit_inspect.add_argument(
        "--status", choices=("ok", "error"), default=None, help="Event status."
    )
    audit_inspect.add_argument("--trace-id", dest="trace_id", default=None)
    audit_inspect.add_argument(
        "--since", default=None, help="ISO-8601 start time (UTC if no offset)."
    )
    audit_inspect.add_argument(
        "--until", default=None, help="ISO-8601 end time (UTC if no offset)."
    )
    audit_inspect.add_argument(
        "--tail", type=int, default=None, help="Show the last N matching events."
    )
    audit_inspect.add_argument(
        "--limit", type=int, default=None, help="Show at most N events."
    )
    audit_inspect.add_argument(
        "--table", action="store_true", help="One row per event instead of cards."
    )
    audit_inspect.add_argument(
        "--json", action="store_true", dest="as_json", help="Emit JSON on stdout."
    )
    audit_inspect.add_argument(
        "--no-verify",
        action="store_false",
        dest="verify",
        help="Skip the hash-chain check (large logs).",
    )
    audit_inspect.add_argument(
        "--raw-hashes",
        action="store_true",
        dest="raw_hashes",
        help="Show full 64-character SHA-256 hashes.",
    )
    audit_verify = audit_sub.add_parser(
        "verify",
        help="Check the hash chain: exit 0 valid, 1 tampered or malformed, 2 unreadable.",
    )
    audit_verify.add_argument("path", help="Audit log (.jsonl) to verify.")
    audit_verify.add_argument(
        "--json", action="store_true", dest="as_json", help="Emit JSON on stdout."
    )
    audit_summary = audit_sub.add_parser(
        "summary",
        help="Calls, errors, latency, tokens, and cost per skill and action.",
    )
    audit_summary.add_argument("path", help="Audit log (.jsonl) to summarize.")
    audit_summary.add_argument(
        "--json", action="store_true", dest="as_json", help="Emit JSON on stdout."
    )

    args = parser.parse_args()

    if args.help and args.command is None:
        cmd_help(Console())
        return

    if args.command == "list":
        cmd_list(
            skills_root_override=args.skills_root,
            category_filter=args.category,
            issuer_filter=args.issuer,
            shape_filter=args.shape,
            tier_filter=args.tier,
            target_filter=args.target,
            tag_filter=args.tag,
            show_examples=args.examples,
            include_deprecated=args.include_deprecated,
        )
    elif args.command == "info":
        raise SystemExit(
            cmd_info(
                skill_id=args.skill_id,
                skills_root_override=args.skills_root,
            )
        )
    elif args.command in ("find", "search"):
        raise SystemExit(
            cmd_find(
                query=args.query,
                skills_root_override=args.skills_root,
                top_k=args.top_k,
                category=args.category,
                ready_only=args.ready_only,
                shape=args.shape,
                tier=args.tier,
                target=args.target,
                tag=args.tag,
                min_confidence=args.min_confidence,
                json_output=args.json_output,
                inspect_target=args.inspect_target,
            )
        )
    elif args.command == "examples":
        raise SystemExit(cmd_examples(skill_id=args.skill_id))
    elif args.command == "test":
        raise SystemExit(
            cmd_test(
                skills_root_override=args.skills_root,
                skill_id=args.skill_id,
                category=args.category,
                verbose=args.verbose,
                no_header=args.no_header,
            )
        )
    elif args.command == "paths":
        raise SystemExit(
            cmd_paths(
                skills_root_override=args.skills_root,
                json_output=getattr(args, "json_output", False),
            )
        )
    elif args.command == "doctor":
        if getattr(args, "install", False):
            if args.skill_id or args.category or args.skills_root:
                print(
                    "doctor --install checks package metadata only; "
                    "skill/category flags are ignored.",
                    file=sys.stderr,
                )
            raise SystemExit(
                cmd_doctor_install(json_output=getattr(args, "json_output", False))
            )
        raise SystemExit(
            cmd_doctor(
                skills_root_override=args.skills_root,
                skill_id=args.skill_id,
                category=args.category,
                json_output=getattr(args, "json_output", False),
                verify=getattr(args, "verify", False),
                lockfile=getattr(args, "lockfile", None),
                update=getattr(args, "update", False),
                all_files=getattr(args, "all_files", False),
                sign=getattr(args, "sign", False),
                verify_signature=getattr(args, "verify_signature", False),
            )
        )
    elif args.command == "config":
        if args.config_command == "show":
            raise SystemExit(cmd_config_show())
        if args.config_command == "open":
            raise SystemExit(cmd_config_open(open_dir=getattr(args, "dir", False)))
        config_parser.print_help()
        raise SystemExit(2)
    elif args.command == "addressbook":
        action = getattr(args, "addressbook_action", None)
        if action is None:
            raise SystemExit(cmd_addressbook())
        kwargs = {}
        if action == "init":
            kwargs["path"] = getattr(args, "path", None)
            kwargs["force"] = getattr(args, "force", False)
        elif action == "list":
            kwargs["with_wallet"] = getattr(args, "with_wallet", False)
            kwargs["search"] = getattr(args, "search", None)
            kwargs["json_output"] = getattr(args, "json_output", False)
        elif action == "add":
            kwargs["display_name"] = getattr(args, "display_name", None)
            kwargs["email"] = getattr(args, "email", None)
            kwargs["public_0x"] = getattr(args, "public_0x", None)
            kwargs["aliases"] = getattr(args, "aliases", None)
            kwargs["org"] = getattr(args, "org", None)
            kwargs["contact_id"] = getattr(args, "contact_id", None)
        elif action == "edit":
            kwargs["contact_id"] = getattr(args, "contact_id", None)
        elif action == "set-wallet":
            kwargs["contact_id"] = getattr(args, "contact_id", None)
            kwargs["wallet_0x"] = getattr(args, "wallet_0x", None)
        elif action == "remove":
            kwargs["contact_id"] = getattr(args, "contact_id", None)
            kwargs["yes"] = getattr(args, "yes", False)
        elif action == "set-path":
            kwargs["path"] = getattr(args, "path", None)
        elif action == "open":
            kwargs["open_dir"] = getattr(args, "dir", False)
        elif action == "show":
            kwargs["contact_id"] = getattr(args, "contact_id", None)
            kwargs["unmask"] = getattr(args, "unmask", False)
            kwargs["json_output"] = getattr(args, "json_output", False)
        elif action == "set-legal-profile":
            for attr in (
                "contact_id",
                "profile_type",
                "is_self",
                "citizenship",
                "tax_country",
                "tin",
                "tin_type",
                "ein",
                "ssn",
                "giin",
                "lei",
                "dob",
                "street",
                "city",
                "state",
                "postal",
                "country",
                "entity_class",
                "signatory_name",
                "signatory_title",
            ):
                kwargs[attr] = getattr(args, attr, None)
        raise SystemExit(cmd_addressbook_dispatch(action, "run", **kwargs))
    elif args.command == "theme":
        raise SystemExit(cmd_theme(theme_name=getattr(args, "name", None)))
    elif args.command == "mail":
        if args.mail_area is None:
            raise SystemExit(cmd_mail())
        action = getattr(args, "mail_action", None) or "show"
        kwargs = {}
        if args.mail_area == "addressbook":
            if action == "init":
                kwargs["path"] = getattr(args, "path", None)
                kwargs["force"] = getattr(args, "force", False)
            elif action == "list":
                kwargs["with_wallet"] = getattr(args, "with_wallet", False)
                kwargs["search"] = getattr(args, "search", None)
                kwargs["json_output"] = getattr(args, "json_output", False)
            elif action == "add":
                kwargs["display_name"] = getattr(args, "display_name", None)
                kwargs["email"] = getattr(args, "email", None)
                kwargs["public_0x"] = getattr(args, "public_0x", None)
                kwargs["aliases"] = getattr(args, "aliases", None)
                kwargs["org"] = getattr(args, "org", None)
                kwargs["contact_id"] = getattr(args, "contact_id", None)
            elif action == "edit":
                kwargs["contact_id"] = getattr(args, "contact_id", None)
            elif action == "set-wallet":
                kwargs["contact_id"] = getattr(args, "contact_id", None)
                kwargs["wallet_0x"] = getattr(args, "wallet_0x", None)
            elif action == "remove":
                kwargs["contact_id"] = getattr(args, "contact_id", None)
                kwargs["yes"] = getattr(args, "yes", False)
            elif action == "open":
                kwargs["open_dir"] = getattr(args, "dir", False)
            elif action == "set-path":
                kwargs["path"] = getattr(args, "path", None)
        elif args.mail_area == "signature":
            if action == "init":
                kwargs["path"] = getattr(args, "path", None)
                kwargs["inline"] = getattr(args, "inline", False)
                kwargs["force"] = getattr(args, "force", False)
            elif action == "set":
                kwargs["file_path"] = getattr(args, "signature_file", None)
                kwargs["text"] = getattr(args, "text", None)
            elif action == "set-profile":
                kwargs["profile_id"] = getattr(args, "profile_id", None)
            elif action == "add-profile":
                kwargs["profile_id"] = getattr(args, "profile_id", None)
                kwargs["html_path"] = getattr(args, "html_path", None)
                kwargs["plain_path"] = getattr(args, "plain_path", None)
        raise SystemExit(cmd_mail(args.mail_area, action, **kwargs))
    elif args.command == "context":
        if args.context_command == "show":
            raise SystemExit(
                cmd_context_show(
                    skill=getattr(args, "skill", None),
                    categories=getattr(args, "categories", None),
                    roots=getattr(args, "roots", None),
                    mode=getattr(args, "mode", "brief"),
                    export_path=getattr(args, "export_path", None),
                )
            )
        context_parser.print_help()
        raise SystemExit(2)
    elif args.command == "chain":
        if args.chain_command == "list":
            raise SystemExit(cmd_chain_list())
        if args.chain_command == "show":
            raise SystemExit(cmd_chain_show(args.name))
        if args.chain_command == "validate":
            raise SystemExit(cmd_chain_validate(getattr(args, "name", None)))
        if args.chain_command == "run":
            raise SystemExit(
                cmd_chain_run(
                    args.name,
                    host_vars=getattr(args, "host_vars", None),
                    as_json=getattr(args, "json", False),
                )
            )
        if args.chain_command == "dry-run":
            raise SystemExit(
                cmd_chain_run(
                    args.name,
                    host_vars=getattr(args, "host_vars", None),
                    as_json=getattr(args, "json", False),
                    dry_run=True,
                )
            )
        chain_parser.print_help()
        raise SystemExit(2)
    elif args.command == "evm":
        area = getattr(args, "evm_area", None)
        action = getattr(args, "evm_action", None)
        if area is None:
            raise SystemExit(cmd_evm())
        if area == "show":
            raise SystemExit(cmd_evm_dispatch("show", "show"))
        if area == "init":
            raise SystemExit(
                cmd_evm_dispatch(
                    "init",
                    "init",
                    path=getattr(args, "path", None),
                    force=getattr(args, "force", False),
                    non_interactive=getattr(args, "yes", False),
                )
            )
        if area == "chains" and action == "list":
            raise SystemExit(
                cmd_evm_dispatch(
                    "chains",
                    "list",
                    json_output=getattr(args, "json", False),
                )
            )
        if area == "tokens" and action == "list":
            raise SystemExit(
                cmd_evm_dispatch(
                    "tokens",
                    "list",
                    json_output=getattr(args, "json", False),
                )
            )
        if area == "chain" and action == "add":
            raise SystemExit(
                cmd_evm_dispatch(
                    "chain",
                    "add",
                    chain_name=getattr(args, "chain_name", None),
                    chain_id=getattr(args, "chain_id", None),
                    rpc_env=getattr(args, "rpc_env", None),
                    rpc_url=getattr(args, "rpc_url", None),
                )
            )
        if area == "token" and action == "add":
            raise SystemExit(
                cmd_evm_dispatch(
                    "token",
                    "add",
                    chain_name=getattr(args, "chain_name", None),
                    symbol=getattr(args, "symbol", None),
                    address=getattr(args, "address", None),
                    decimals=getattr(args, "decimals", None),
                )
            )
        if area == "rpc" and action == "enable":
            raise SystemExit(
                cmd_evm_dispatch(
                    "rpc",
                    "enable",
                    chain_name=getattr(args, "chain_name", None),
                )
            )
        if area == "validate":
            raise SystemExit(cmd_evm_dispatch("validate", "validate"))
        if area == "open":
            raise SystemExit(
                cmd_evm_dispatch(
                    "open",
                    "open",
                    open_dir=getattr(args, "dir", False),
                )
            )
        evm_parser.print_help()
        raise SystemExit(2)
    elif args.command == "pdf":
        area = getattr(args, "pdf_area", None)
        action = getattr(args, "pdf_action", None)
        if area is None:
            raise SystemExit(cmd_pdf_dispatch("status"))
        if area == "init":
            raise SystemExit(
                cmd_pdf_dispatch(
                    "init",
                    dir=getattr(args, "pdf_dir", None),
                    output_dir=getattr(args, "pdf_output_dir", None),
                )
            )
        if area == "output-dir":
            raise SystemExit(
                cmd_pdf_dispatch(
                    "output-dir",
                    output_dir=getattr(args, "output_dir", None),
                    global_scope=getattr(args, "global_scope", False),
                )
            )
        if area == "import":
            raise SystemExit(
                cmd_pdf_dispatch(
                    "import",
                    source=args.source,
                    link=getattr(args, "link", False),
                    auto_map=getattr(args, "auto_map", False),
                )
            )
        if area == "status":
            raise SystemExit(
                cmd_pdf_dispatch("status", as_json=getattr(args, "as_json", False))
            )
        if area == "templates":
            if action in (None, "list"):
                raise SystemExit(
                    cmd_pdf_dispatch(
                        "templates",
                        "list",
                        as_json=getattr(args, "as_json", False),
                    )
                )
            pdf_templates.print_help()
            raise SystemExit(2)
        if area == "map-generate":
            raise SystemExit(
                cmd_pdf_dispatch(
                    "map-generate",
                    pdf_path=getattr(args, "pdf_path", None),
                    out=getattr(args, "out", None),
                    missing=getattr(args, "missing", False),
                    force=getattr(args, "force", False),
                )
            )
        if area == "inspect":
            raise SystemExit(
                cmd_pdf_dispatch(
                    "inspect",
                    pdf_path=args.pdf_path,
                    as_json=getattr(args, "as_json", False),
                )
            )
        if area == "map-validate":
            raise SystemExit(
                cmd_pdf_dispatch(
                    "map-validate",
                    pdf_path=args.pdf_path,
                    schema_path=args.schema_path,
                )
            )
        if area == "guide":
            raise SystemExit(cmd_pdf_dispatch("guide"))
        if area == "open":
            raise SystemExit(cmd_pdf_dispatch("open"))
        pdf_parser.print_help()
        raise SystemExit(2)
    elif args.command == "audit":
        audit_command = getattr(args, "audit_command", None)
        if audit_command is None:
            audit_parser.print_help()
            raise SystemExit(2)
        raise SystemExit(
            cmd_audit_dispatch(
                audit_command,
                path=args.path,
                as_json=getattr(args, "as_json", False),
                skill=getattr(args, "skill", None),
                action=getattr(args, "action", None),
                status=getattr(args, "status", None),
                trace_id=getattr(args, "trace_id", None),
                since=getattr(args, "since", None),
                until=getattr(args, "until", None),
                tail=getattr(args, "tail", None),
                limit=getattr(args, "limit", None),
                table=getattr(args, "table", False),
                verify=getattr(args, "verify", True),
                raw_hashes=getattr(args, "raw_hashes", False),
            )
        )
    else:
        cmd_interactive(parser=parser)


if __name__ == "__main__":
    main()
