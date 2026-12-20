# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""Registry host context for multi-skill agent sessions."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
from pathlib import Path
import time
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
    Union,
)
import warnings

from skillware.audit import AuditDispatcher, _canonical_json

from skillware.core.discovery import (
    SkillRoot,
    find_shadow_conflicts,
    get_skill_roots,
    list_registry_skill_ids,
)
from skillware.core.integrity import DIGEST_PREFIX
from skillware.core.loader import SkillLoader
from skillware.core.manifest_schema import SkillwareHardwareSafetyWarning
from skillware.core.secrets import SecretProvider, coerce_secret_provider

ContextMode = str  # brief | tools_only | directives

SYSTEM_BLOCK_PROVIDERS: Tuple[str, ...] = (
    "claude",
    "bedrock",
    "openai",
    "openai_responses",
    "deepseek",
    "ollama",
    "gemini",
)


@dataclass(frozen=True)
class PreparedSkill:
    skill_id: str
    directive: str
    manifest: Mapping[str, Any]
    bundle: Mapping[str, Any]


def _normalize_categories(raw: Optional[Sequence[str]]) -> Optional[frozenset]:
    if raw is None:
        return None
    values = {str(item).strip() for item in raw if str(item).strip()}
    return frozenset(values) if values else None


def _root_matches_filter(
    root: SkillRoot,
    *,
    roots: Optional[Union[str, Path, Sequence[Union[str, Path]]]],
    exclude_roots: Optional[Sequence[str]],
) -> bool:
    if exclude_roots:
        excluded = {str(item).strip().lower() for item in exclude_roots}
        if root.tier.value in excluded:
            return False

    if roots is None:
        return True

    if isinstance(roots, (str, Path)):
        roots_arg: Sequence[Union[str, Path]] = [roots]
    else:
        roots_arg = roots

    for entry in roots_arg:
        text = str(entry).strip().lower()
        if text in {"bundled", "project", "external", "override"}:
            if root.tier.value == text:
                return True
            continue
        path = Path(entry).expanduser().resolve()
        if root.path.resolve() == path:
            return True
    return False


def _discover_skill_ids(
    *,
    skill: Optional[str],
    skills: Optional[Iterable[str]],
    categories: Optional[Sequence[str]],
    roots: Optional[Union[str, Path, Sequence[Union[str, Path]]]],
    exclude_roots: Optional[Sequence[str]],
    max_skills: Optional[int],
) -> Tuple[List[str], List[str], Dict[str, str]]:
    """Return (skill_ids, warnings, trust_tier_by_id)."""
    warnings_list: List[str] = []
    tier_by_id: Dict[str, str] = {}
    winner_root: Dict[str, SkillRoot] = {}

    if skill is not None:
        sid = str(skill).strip()
        if not sid:
            return [], ["Empty skill filter"], {}
        return [sid], warnings_list, {sid: "unknown"}

    if skills is not None:
        raw_items: Iterable[str] = [skills] if isinstance(skills, str) else skills
        cleaned = [str(s).strip() for s in raw_items if str(s).strip()]
        if isinstance(skills, (set, frozenset)):
            ids = sorted(set(cleaned))
        else:
            ids = list(dict.fromkeys(cleaned))
        return ids, warnings_list, {sid: "unknown" for sid in ids}

    category_set = _normalize_categories(categories)
    roots_list = get_skill_roots()

    for conflict in find_shadow_conflicts(roots_list):
        warnings_list.append(
            f"Shadowed {conflict.skill_id!r} in {conflict.shadowed.path} (winner: {conflict.winner.path})"
        )

    for root in roots_list:
        if not root.exists:
            continue
        if not _root_matches_filter(root, roots=roots, exclude_roots=exclude_roots):
            continue
        for skill_id in list_registry_skill_ids(root.path):
            if skill_id in winner_root:
                continue
            if category_set is not None:
                category = skill_id.split("/", 1)[0]
                if category not in category_set:
                    continue
            winner_root[skill_id] = root
            tier_by_id[skill_id] = root.tier.value

    ids = sorted(winner_root.keys())
    if max_skills is not None and len(ids) > max_skills:
        omitted = ids[max_skills:]
        ids = ids[:max_skills]
        warnings_list.append(
            f"max_skills={max_skills} cap omitted: {', '.join(omitted)}"
        )

    return ids, warnings_list, tier_by_id


def _brief_line(skill_id: str, bundle: Mapping[str, Any], tier: str) -> str:
    manifest = bundle.get("manifest") or {}
    name = manifest.get("name", skill_id)
    short = manifest.get("short_description") or manifest.get("description") or ""
    short = str(short).strip().replace("\n", " ")
    if len(short) > 160:
        short = short[:157] + "..."
    reqs = manifest.get("requirements") or []
    req_hint = ""
    if isinstance(reqs, list) and reqs:
        req_hint = f" deps={','.join(str(r) for r in reqs[:3])}"

    shape = manifest.get("shape", "atomic")
    pkg_tier = manifest.get("tier", "core")
    target_list = manifest.get("target") or ["software"]
    if not isinstance(target_list, list):
        target_list = [target_list]
    target_str = ",".join(str(t) for t in target_list)
    taxonomy = f" [{pkg_tier}:{shape}:{target_str}]"

    return f"- **{name}** [{tier}]{taxonomy}{req_hint}: {short}"


class SkillContext:
    """
    Discovery-aware registry context for multi-skill hosts.

    Uses ``SkillLoader.load_skill(..., execute_module=False)`` for brief assembly;
    full module load on ``prepare()`` / ``execute()``.
    """

    def __init__(
        self,
        *,
        skill: Optional[str] = None,
        skills: Optional[Iterable[str]] = None,
        categories: Optional[Sequence[str]] = None,
        allowed_shapes: Optional[Sequence[str]] = None,
        allowed_tiers: Optional[Sequence[str]] = None,
        allowed_targets: Optional[Sequence[str]] = None,
        tags: Optional[Sequence[str]] = None,
        allow_hardware_execution: bool = False,
        roots: Optional[Union[str, Path, Sequence[Union[str, Path]]]] = None,
        exclude_roots: Optional[Sequence[str]] = None,
        max_skills: Optional[int] = None,
        mode: ContextMode = "brief",
        check_requirements: bool = True,
        secret_provider: Optional[SecretProvider | Mapping[str, str]] = None,
        max_concurrency: Optional[int] = None,
        on_dispatch: Optional[Callable[[Dict[str, Any]], None]] = None,
        audit_log_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.mode = mode if mode in {"brief", "tools_only", "directives"} else "brief"
        self._check_requirements = check_requirements
        self._secret_provider = coerce_secret_provider(secret_provider)
        self._max_concurrency = max_concurrency
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._audit: Optional[AuditDispatcher] = (
            AuditDispatcher(on_dispatch=on_dispatch, audit_log_path=audit_log_path)
            if (on_dispatch is not None or audit_log_path is not None)
            else None
        )
        self.allowed_shapes = (
            {str(s).strip().lower() for s in allowed_shapes}
            if allowed_shapes is not None
            else None
        )
        self.allowed_tiers = (
            {str(t).strip().lower() for t in allowed_tiers}
            if allowed_tiers is not None
            else None
        )
        self.allowed_targets = (
            {str(t).strip().lower() for t in allowed_targets}
            if allowed_targets is not None
            else None
        )
        self.tags = {str(t).strip().lower() for t in tags} if tags is not None else None
        self.allow_hardware_execution = allow_hardware_execution

        self.skill_ids, self.warnings, self._tier_by_id = _discover_skill_ids(
            skill=skill,
            skills=skills,
            categories=categories,
            roots=roots,
            exclude_roots=exclude_roots,
            max_skills=max_skills,
        )
        self._bundles: Dict[str, Dict[str, Any]] = {}
        self._instances: Dict[str, Any] = {}
        self._tool_name_to_id: Dict[str, str] = {}
        self._tool_name_collisions: Dict[str, List[str]] = {}
        self._base_skill_ids: Tuple[str, ...] = ()
        self._load_bundles()

    def _register_tool_name(self, skill_id: str, bundle: Mapping[str, Any]) -> None:
        """Record sanitized function tool name -> canonical skill_id mapping."""
        tname = SkillLoader.tool_name(bundle)
        if tname in self._tool_name_collisions:
            if skill_id not in self._tool_name_collisions[tname]:
                self._tool_name_collisions[tname].append(skill_id)
                self.warnings.append(
                    f"Tool name collision for {tname!r}: also matches {skill_id!r}; "
                    "pass the full registry skill_id explicitly."
                )
            return

        existing = self._tool_name_to_id.get(tname)
        if existing is not None and existing != skill_id:
            self._tool_name_collisions[tname] = [existing, skill_id]
            del self._tool_name_to_id[tname]
            self.warnings.append(
                f"Tool name collision for {tname!r} between {existing!r} and {skill_id!r}; "
                "pass the full registry skill_id explicitly."
            )
            return

        self._tool_name_to_id[tname] = skill_id

    def resolve_skill_id(self, name_or_id: str) -> str:
        """
        Resolve either a canonical registry ID (``'office/pdf_form_filler'``) or
        a provider-sanitized tool name (``'office_pdf_form_filler'``) to the
        loaded registry skill ID.

        Raises ``ValueError`` when a sanitized tool name ambiguously matches
        multiple loaded skills; falls through unchanged for unloaded IDs so
        downstream ``SkillLoader.load_skill()`` can load or report ``FileNotFoundError``.
        """
        cleaned = str(name_or_id or "").strip()
        if not cleaned:
            return cleaned
        if cleaned in self._bundles:
            return cleaned
        if cleaned in self._tool_name_collisions:
            candidates = ", ".join(repr(c) for c in self._tool_name_collisions[cleaned])
            raise ValueError(
                f"Ambiguous tool name {cleaned!r} matches multiple loaded skills "
                f"({candidates}); pass the full registry skill_id explicitly."
            )
        mapped = self._tool_name_to_id.get(cleaned)
        if mapped is not None:
            return mapped
        return cleaned

    def _matches_taxonomy_filters(self, manifest: Mapping[str, Any]) -> bool:
        if self.allowed_shapes is not None:
            shape = str(manifest.get("shape", "atomic")).strip().lower()
            if shape not in self.allowed_shapes:
                return False

        if self.allowed_tiers is not None:
            tier = str(manifest.get("tier", "core")).strip().lower()
            if tier not in self.allowed_tiers:
                return False

        if self.allowed_targets is not None:
            targets = manifest.get("target") or ["software"]
            if not isinstance(targets, list):
                targets = [targets]
            clean_targets = {str(t).strip().lower() for t in targets}
            if not clean_targets.issubset(self.allowed_targets):
                return False

        if self.tags is not None:
            manifest_tags = manifest.get("tags") or []
            if not isinstance(manifest_tags, list):
                manifest_tags = [manifest_tags]
            clean_tags = {str(t).strip().lower() for t in manifest_tags}
            if not clean_tags.intersection(self.tags):
                return False

        return True

    def _load_bundles(self) -> None:
        execute = self.mode == "directives"
        for skill_id in self.skill_ids:
            try:
                bundle = SkillLoader.load_skill(
                    skill_id,
                    check_requirements=self._check_requirements,
                    execute_module=execute,
                )
                manifest = bundle.get("manifest") or {}
                if not self._matches_taxonomy_filters(manifest):
                    continue
                self._bundles[skill_id] = bundle
                self._register_tool_name(skill_id, bundle)
            except Exception as exc:
                self.warnings.append(f"Skipped {skill_id!r}: {exc}")

        self.skill_ids = [sid for sid in self.skill_ids if sid in self._bundles]
        self._base_skill_ids = tuple(self.skill_ids)

    def brief(self, skill_id: str) -> str:
        resolved_id = self.resolve_skill_id(skill_id)
        bundle = self._bundles.get(resolved_id)
        if bundle is None:
            bundle = SkillLoader.load_skill(
                resolved_id,
                check_requirements=self._check_requirements,
                execute_module=False,
            )
        tier = self._tier_by_id.get(resolved_id, "unknown")
        return _brief_line(resolved_id, bundle, tier)

    def _system_append_for_ids(self, skill_ids: Sequence[str]) -> str:
        if self.mode == "tools_only":
            return ""
        if self.mode == "directives":
            parts: List[str] = []
            for skill_id in skill_ids:
                instructions = str(
                    self._bundles[skill_id].get("instructions") or ""
                ).strip()
                if instructions:
                    parts.append(f"## {skill_id}\n{instructions}")
            return ("\n\n".join(parts) + "\n") if parts else ""
        lines = ["## Skill registry (brief)"]
        for skill_id in skill_ids:
            lines.append(self.brief(skill_id))
        return "\n".join(lines) + "\n"

    def _system_append(self) -> str:
        return self._system_append_for_ids(self.skill_ids)

    def _merge_system_for_ids(self, system: str, skill_ids: Sequence[str]) -> str:
        append = self._system_append_for_ids(skill_ids)
        if not append.strip():
            return system
        if not system:
            return append.strip()
        return system.rstrip() + "\n\n" + append

    def merge_system(self, system: str) -> str:
        return self._merge_system_for_ids(system, self.skill_ids)

    def _build_tools_for_ids(
        self,
        skill_ids: Sequence[str],
        provider_key: str,
        *,
        cache: bool = False,
        cache_ttl: Optional[str] = None,
        **kwargs: Any,
    ) -> List[Any]:
        tools_list = [
            SkillLoader.to_tool(
                self._bundles[skill_id], provider_key, cache=False, **kwargs
            )
            for skill_id in skill_ids
        ]
        if cache and tools_list:
            if provider_key == "claude":
                tools_list[-1]["cache_control"] = SkillLoader._claude_cache_control(
                    cache_ttl
                )
            elif provider_key == "bedrock":
                tools_list.append(SkillLoader._bedrock_cache_point(cache_ttl))
        return tools_list

    def tools(
        self,
        provider: str,
        *,
        cache: bool = False,
        cache_ttl: Optional[str] = None,
        **kwargs: Any,
    ) -> List[Any]:
        """
        Return provider-formatted tool schemas for all loaded skills.

        When ``cache=True``:
        - ``claude`` attaches a single ``cache_control`` breakpoint on the final
          tool (``tools[-1]``), keeping breakpoint usage at 1 regardless of skill count.
        - ``bedrock`` appends a single trailing ``{"cachePoint": ...}`` entry.
        - All other providers safely accept ``cache=True`` as a no-op (relying on
          deterministic prefix ordering).

        Passing ``cache_ttl`` with ``cache=False`` raises ``ValueError``.
        """
        provider_key = SkillLoader._normalize_tool_provider(provider)
        ttl = SkillLoader._validate_cache_args(cache=cache, cache_ttl=cache_ttl)
        return self._build_tools_for_ids(
            self.skill_ids, provider_key, cache=cache, cache_ttl=ttl, **kwargs
        )

    def _get_directive(self, skill_id: str) -> Tuple[str, str]:
        """Resolve a skill ID or sanitized tool name and return (skill_id, directive)."""
        resolved_id = self.resolve_skill_id(skill_id)
        bundle = self._bundles.get(resolved_id)
        if bundle is None:
            bundle = SkillLoader.load_skill(
                resolved_id,
                check_requirements=self._check_requirements,
                execute_module=False,
            )
        directive = str(bundle.get("instructions") or "").strip()
        return resolved_id, directive

    def system_blocks(
        self,
        system: str = "",
        *,
        provider: str = "claude",
        cache: bool = False,
        cache_ttl: Optional[str] = None,
        unlocked_skills: Optional[Iterable[str]] = None,
        cache_unlocked: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Build progressive-disclosure-safe system blocks for multi-turn loops.

        - **Block 0 (Immutable Base Prefix):** ``merge_system(system)`` computed from
          the initial context skill list so Turn 1's cached prefix never mutates when
          directives are unlocked on Turn 2..N.
        - **Block 1 (Unlocked Directives):** Optional trailing block/message containing
          ``instructions.md`` directives for ``unlocked_skills`` (accepts canonical
          registry IDs or provider-sanitized tool names).

        Provider shapes:
        - ``claude``: ``[{"type": "text", "text": ..., "cache_control": ...}, ...]``
        - ``bedrock``: ``[{"text": ...}, {"cachePoint": ...}, ...]``
        - ``gemini``: ``[{"text": ...}, ...]``
        - ``openai``, ``openai_responses``, ``deepseek``, ``ollama``:
          ``[{"role": "system", "content": ...}, ...]``
        """
        provider_key = SkillLoader._normalize_tool_provider(provider)
        if provider_key not in SYSTEM_BLOCK_PROVIDERS:
            raise ValueError(
                f"Provider {provider!r} does not use system_blocks; choose "
                + ", ".join(SYSTEM_BLOCK_PROVIDERS)
            )
        ttl = SkillLoader._validate_cache_args(cache=cache, cache_ttl=cache_ttl)
        if cache_unlocked and not cache:
            raise ValueError("cache_unlocked requires cache=True")

        base_text = self._merge_system_for_ids(system, self._base_skill_ids).strip()

        unlocked_text = ""
        if unlocked_skills is not None:
            raw_unlocked: Iterable[str] = (
                [unlocked_skills]
                if isinstance(unlocked_skills, str)
                else unlocked_skills
            )
            cleaned_unlocked = [
                str(item).strip() for item in raw_unlocked if str(item).strip()
            ]
            resolved_ids = [self.resolve_skill_id(item) for item in cleaned_unlocked]
            if isinstance(unlocked_skills, (set, frozenset)):
                ordered_ids = sorted(set(resolved_ids))
            else:
                ordered_ids = list(dict.fromkeys(resolved_ids))

            parts: List[str] = []
            for sid in ordered_ids:
                canonical_id, directive = self._get_directive(sid)
                if directive:
                    parts.append(f"## {canonical_id}\n{directive}")
            unlocked_text = "\n\n".join(parts)

        blocks: List[Dict[str, Any]] = []
        if provider_key == "claude":
            if base_text:
                block0: Dict[str, Any] = {"type": "text", "text": base_text}
                if cache:
                    block0["cache_control"] = SkillLoader._claude_cache_control(ttl)
                blocks.append(block0)
            if unlocked_text:
                block1: Dict[str, Any] = {"type": "text", "text": unlocked_text}
                if cache and cache_unlocked:
                    block1["cache_control"] = SkillLoader._claude_cache_control(ttl)
                blocks.append(block1)
            return blocks

        if provider_key == "bedrock":
            if base_text:
                blocks.append({"text": base_text})
                if cache:
                    blocks.append(SkillLoader._bedrock_cache_point(ttl))
            if unlocked_text:
                blocks.append({"text": unlocked_text})
                if cache and cache_unlocked:
                    blocks.append(SkillLoader._bedrock_cache_point(ttl))
            return blocks

        if provider_key == "gemini":
            if base_text:
                blocks.append({"text": base_text})
            if unlocked_text:
                blocks.append({"text": unlocked_text})
            return blocks

        # openai, openai_responses, deepseek, ollama
        if base_text:
            blocks.append({"role": "system", "content": base_text})
        if unlocked_text:
            blocks.append({"role": "system", "content": unlocked_text})
        return blocks

    def prefix_fingerprint(
        self,
        system: str = "",
        *,
        provider: str = "claude",
        cache: bool = False,
        cache_ttl: Optional[str] = None,
        **kwargs: Any,
    ) -> str:
        """
        Return a deterministic ``sha256:<hex>`` fingerprint of the immutable
        Turn 1 prefix (base tools + base system block) for ``provider``.

        Uses Skillware's canonical JSON serialization and ``sha256:`` digest
        convention (zero external SDK dependencies, even for ``gemini``). Useful
        as a multi-tenant shard suffix (e.g. OpenAI ``prompt_cache_key``) and as
        a CI regression check confirming Turn 2 progressive disclosure never
        mutates the cached prefix.
        """
        provider_key = SkillLoader._normalize_tool_provider(provider)
        ttl = SkillLoader._validate_cache_args(cache=cache, cache_ttl=cache_ttl)

        if provider_key == "gemini":
            tools_payload: Any = [
                SkillLoader._gemini_function_declaration_dict(self._bundles[sid])
                for sid in self._base_skill_ids
            ]
        else:
            tools_payload = self._build_tools_for_ids(
                self._base_skill_ids,
                provider_key,
                cache=cache,
                cache_ttl=ttl,
                **kwargs,
            )

        if provider_key == "mcp":
            system_payload: Any = self._merge_system_for_ids(
                system, self._base_skill_ids
            ).strip()
        else:
            system_payload = self.system_blocks(
                system,
                provider=provider_key,
                cache=cache,
                cache_ttl=ttl,
            )

        canonical = _canonical_json(
            {
                "mode": self.mode,
                "provider": provider_key,
                "system": system_payload,
                "tools": tools_payload,
            }
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"{DIGEST_PREFIX}{digest}"

    @property
    def prompt(self) -> str:
        """
        Universal text/JSON tool-calling system prompt for custom, local, or
        legacy models without native tool-calling API support.
        """
        parts = [SkillLoader.to_prompt(self._bundles[sid]) for sid in self.skill_ids]
        if self.mode == "tools_only":
            return "\n".join(parts)
        return self._system_append() + "\n" + "\n".join(parts)

    @property
    def ollama_prompt(self) -> str:
        """Backward-compatible alias for ``prompt``."""
        return self.prompt

    def prepare(self, skill_id: str) -> PreparedSkill:
        resolved_id = self.resolve_skill_id(skill_id)
        if (
            resolved_id not in self._bundles
            or self._bundles[resolved_id].get("class") is None
        ):
            bundle = SkillLoader.load_skill(
                resolved_id,
                check_requirements=self._check_requirements,
                execute_module=True,
            )
            self._bundles[resolved_id] = bundle
            self._register_tool_name(resolved_id, bundle)
            if resolved_id not in self.skill_ids:
                self.skill_ids.append(resolved_id)
        bundle = self._bundles[resolved_id]
        manifest = bundle.get("manifest") or {}

        target = manifest.get("target") or ["software"]
        if not isinstance(target, list):
            target = [target]
        has_physical = any(
            str(t).strip().lower() in ("hardware", "bioware") for t in target
        )
        if has_physical and not self.allow_hardware_execution:
            warnings.warn(
                f"Skill '{resolved_id}' has physical execution target {target!r}. "
                "Executing in autonomous mode without human operator confirmation may cause physical "
                "or biological side effects. Set allow_hardware_execution=True to acknowledge.",
                SkillwareHardwareSafetyWarning,
                stacklevel=2,
            )

        return PreparedSkill(
            skill_id=resolved_id,
            directive=str(bundle.get("instructions") or ""),
            manifest=manifest,
            bundle=bundle,
        )

    def _skill_config(self, manifest: Mapping[str, Any]) -> Optional[Dict[str, str]]:
        if self._secret_provider is None:
            return None
        return SkillLoader.resolve_env_vars(manifest, self._secret_provider)

    def _get_instance(self, prep: PreparedSkill) -> Any:
        skill_id = prep.skill_id
        skill_cls = SkillLoader.get_skill_class(dict(prep.bundle))
        if self._secret_provider is None:
            if skill_id not in self._instances:
                self._instances[skill_id] = skill_cls()
            return self._instances[skill_id]
        config = self._skill_config(prep.manifest) or {}
        return skill_cls(config=config)

    def _get_semaphore(self) -> Optional[asyncio.Semaphore]:
        if self._max_concurrency is not None and self._max_concurrency > 0:
            if self._semaphore is None:
                self._semaphore = asyncio.Semaphore(self._max_concurrency)
            return self._semaphore
        return None

    def execute(
        self,
        skill_id: str,
        params: Mapping[str, Any],
        *,
        audit_meta: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        if self._audit is None:
            resolved_id = self.resolve_skill_id(skill_id)
            prep = self.prepare(resolved_id)
            instance = self._get_instance(prep)
            instance.validate_params(dict(params))
            return instance.execute(dict(params))

        t0 = time.perf_counter()
        audit_skill_id = skill_id
        try:
            resolved_id = self.resolve_skill_id(skill_id)
            audit_skill_id = resolved_id
            prep = self.prepare(resolved_id)
            audit_skill_id = prep.skill_id
            instance = self._get_instance(prep)
            instance.validate_params(dict(params))
            result = instance.execute(dict(params))
        except BaseException as exc:
            self._audit.emit(
                skill_id=audit_skill_id,
                params=params,
                status="error",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                context_mode=self.mode,
                error=exc,
                audit_meta=audit_meta,
            )
            raise
        self._audit.emit(
            skill_id=prep.skill_id,
            params=params,
            status="ok",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            context_mode=self.mode,
            audit_meta=audit_meta,
        )
        return result

    def call(
        self,
        skill_id: str,
        params: Mapping[str, Any],
        *,
        audit_meta: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        return self.execute(skill_id, params, audit_meta=audit_meta)

    async def aexecute(
        self,
        skill_id: str,
        params: Mapping[str, Any],
        *,
        timeout: Optional[float] = None,
        audit_meta: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        """
        Execute a registered skill asynchronously without blocking the event loop.
        """
        t0 = time.perf_counter() if self._audit is not None else 0.0
        audit_skill_id = skill_id
        try:
            resolved_id = self.resolve_skill_id(skill_id)
            audit_skill_id = resolved_id
            prep = self.prepare(resolved_id)
            audit_skill_id = prep.skill_id
            instance = self._get_instance(prep)
            instance.validate_params(dict(params))

            async def _run() -> Any:
                return await instance.aexecute(dict(params))

            sem = self._get_semaphore()
            if sem is not None:
                async with sem:
                    if timeout is not None and timeout > 0:
                        result = await asyncio.wait_for(_run(), timeout=timeout)
                    else:
                        result = await _run()
            else:
                if timeout is not None and timeout > 0:
                    result = await asyncio.wait_for(_run(), timeout=timeout)
                else:
                    result = await _run()
        except BaseException as exc:
            if self._audit is not None:
                self._audit.emit(
                    skill_id=audit_skill_id,
                    params=params,
                    status="error",
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                    context_mode=self.mode,
                    error=exc,
                    audit_meta=audit_meta,
                )
            raise
        if self._audit is not None:
            self._audit.emit(
                skill_id=prep.skill_id,
                params=params,
                status="ok",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                context_mode=self.mode,
                audit_meta=audit_meta,
            )
        return result

    async def acall(
        self,
        skill_id: str,
        params: Mapping[str, Any],
        *,
        timeout: Optional[float] = None,
        audit_meta: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        """Alias for aexecute()."""
        return await self.aexecute(
            skill_id, params, timeout=timeout, audit_meta=audit_meta
        )
