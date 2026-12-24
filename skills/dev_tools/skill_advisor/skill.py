# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""dev_tools/skill_advisor — deterministic intent-to-skill discovery and routing."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

from skillware.chains import list_chains
from skillware.core.base_skill import BaseSkill
from skillware.core.discovery import (
    SkillRoot,
    SkillRootTier,
    find_shadow_conflicts,
    get_skill_roots,
)
from skillware.core.extras import normalize_pkg_name, requirement_import_module
from skillware.core.loader import SkillLoader
from skillware.core.manifest_schema import (
    VALID_SHAPES,
    VALID_TARGETS,
    VALID_TIERS,
)
from skillware.core.matcher import SkillMatcher, _STOPWORDS, _tokenize
from skillware.core.secrets import (
    CallableSecretProvider,
    MappingSecretProvider,
    SecretProvider,
    audit_manifest_env_vars,
    coerce_secret_provider,
)

SELF_SKILL_ID = "dev_tools/skill_advisor"
DEFAULT_TOP_K = 3
MAX_TOP_K = 20
MAX_INTENT_LENGTH = 4000
DEFAULT_MIN_CONFIDENCE = 30
VALID_ACTIONS = (
    "recommend",
    "plan_chain",
    "inspect_skill",
    "list_categories",
    "service_health",
)

# Compound-goal boundary splitters used by plan_chain when explicit `steps` are not supplied.
_NUMBERED_STEP_RE = re.compile(r"(?:^|\s)(?:\d+[\.\)]\s+)")
_COMPOUND_SPLIT_RE = re.compile(
    r"\s*(?:;|->|\u2192|\band\s+then\b|,\s*then\b|\bthen\b|\bfollowed\s+by\b|\bafter\s+that\b|\bnext,\s*)\s*",
    re.IGNORECASE,
)
_REQ_NAME_SPLIT_RE = re.compile(r"[<>=!~;\[\s]")


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _normalize_req_name(requirement: str) -> str:
    raw = str(requirement).strip()
    if not raw:
        return ""
    name = _REQ_NAME_SPLIT_RE.split(raw, maxsplit=1)[0].strip()
    return name


def _check_missing_packages(requirements: Sequence[str]) -> List[str]:
    """Return PEP 508 distribution names from `requirements` not installed in the active env."""
    missing: List[str] = []
    seen: set[str] = set()
    for req in requirements:
        raw_name = _normalize_req_name(req)
        if not raw_name:
            continue
        dist_name = normalize_pkg_name(raw_name)
        if dist_name in seen:
            continue
        seen.add(dist_name)
        found = False
        for candidate in (raw_name, dist_name):
            try:
                importlib.metadata.distribution(candidate)
                found = True
                break
            except importlib.metadata.PackageNotFoundError:
                continue
        if not found:
            import_mod = requirement_import_module(raw_name)
            try:
                if importlib.util.find_spec(import_mod) is not None:
                    found = True
            except (ImportError, ValueError, ModuleNotFoundError):
                found = False
        if not found:
            missing.append(dist_name)
    return sorted(missing)


def _extract_deprecated_flag(raw_manifest: Mapping[str, Any]) -> Tuple[bool, str]:
    """Return (is_deprecated, reason) from raw manifest metadata."""
    notice = str(raw_manifest.get("deprecation_notice") or "").strip()
    dep = raw_manifest.get("deprecated")
    if isinstance(dep, bool):
        if dep:
            return True, (notice or "Marked deprecated in manifest.")
        return False, ""
    if isinstance(dep, str) and dep.strip():
        return True, (notice or dep.strip())
    if isinstance(dep, dict):
        reason = str(
            dep.get("message")
            or dep.get("reason")
            or notice
            or "Marked deprecated in manifest."
        ).strip()
        return True, reason
    status = str(raw_manifest.get("status", "")).strip().lower()
    if status == "deprecated":
        return True, (notice or "Marked deprecated in manifest status.")
    return False, ""


def _extract_env_metadata(
    raw_manifest: Mapping[str, Any],
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Split declared manifest env_vars into required and optional metadata lists (names only)."""
    env_vars = raw_manifest.get("env_vars")
    if not isinstance(env_vars, dict):
        return [], []
    required: List[Dict[str, str]] = []
    optional: List[Dict[str, str]] = []
    for name in sorted(env_vars.keys()):
        if not isinstance(name, str) or not name.strip():
            continue
        meta = env_vars[name]
        desc = ""
        is_req = True
        if isinstance(meta, dict):
            desc = str(meta.get("description", "")).strip()
            is_req = bool(meta.get("required", False))
        elif isinstance(meta, str):
            desc = meta.strip()
        entry = {"name": name.strip(), "description": desc}
        if is_req:
            required.append(entry)
        else:
            optional.append(entry)
    return required, optional


def _extract_parameter_specs(raw_manifest: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Extract structured parameter definitions from manifest parameters schema."""
    params_schema = raw_manifest.get("parameters")
    if not isinstance(params_schema, dict):
        return []
    props = params_schema.get("properties")
    required_set = set(
        str(item)
        for item in (params_schema.get("required") or [])
        if isinstance(item, str)
    )
    if not isinstance(props, dict):
        props = {
            k: v
            for k, v in params_schema.items()
            if k not in ("type", "required", "properties", "$schema")
        }

    specs: List[Dict[str, Any]] = []
    for name in sorted(props.keys()):
        meta = props[name]
        if isinstance(meta, dict):
            entry: Dict[str, Any] = {
                "name": str(name),
                "type": str(meta.get("type", "any")),
                "required": str(name) in required_set,
                "description": str(meta.get("description", "")).strip(),
            }
            if isinstance(meta.get("enum"), list):
                entry["enum"] = list(meta["enum"])
            specs.append(entry)
        else:
            specs.append(
                {
                    "name": str(name),
                    "type": "any",
                    "required": str(name) in required_set,
                    "description": str(meta or "").strip(),
                }
            )
    return specs


def _build_safety_advisories(
    *,
    shape: str,
    targets: Sequence[str],
    deprecated: bool,
    deprecated_reason: str = "",
) -> List[str]:
    """Produce taxonomy-driven safety and governance advisories for host models."""
    advisories: List[str] = []
    lower_targets = [str(t).strip().lower() for t in targets]
    physical_targets = [t for t in lower_targets if t in ("hardware", "bioware")]
    if physical_targets:
        joined = "/".join(physical_targets)
        advisories.append(
            f"Targets {joined} substrate: require explicit operator confirmation and "
            "allow_hardware_execution=True before execution."
        )
    if shape == "workflow":
        advisories.append(
            "Workflow skill: follow staged checklists and confirm side effects with the "
            "operator before committing external actions."
        )
    elif shape == "middleware":
        advisories.append(
            "Middleware skill: intended to guard or transform upstream/downstream tool "
            "inputs or outputs."
        )
    elif shape == "stream":
        advisories.append(
            "Stream skill: designed for incremental or continuous event processing."
        )
    if deprecated:
        note = deprecated_reason or "Marked deprecated in manifest."
        advisories.append(f"Deprecated skill: {note}")
    return advisories


def _split_goal_into_steps(intent: str) -> List[str]:
    """Deterministically decompose a compound multi-step goal into ordered sub-intents."""
    cleaned = intent.strip()
    if not cleaned:
        return []

    # First check numbered lists such as "1. scan token 2. email report"
    if re.search(r"(?:^|\s)1[\.\)]\s+", cleaned) and re.search(
        r"\s+2[\.\)]\s+", cleaned
    ):
        parts = [
            part
            for raw in _NUMBERED_STEP_RE.split(cleaned)
            if (part := raw.strip(" ,;"))
        ]
        if len(parts) >= 2:
            return parts

    # Next split on explicit sequential connectors ("then", "and then", ";", "->", etc.)
    parts = [
        part for raw in _COMPOUND_SPLIT_RE.split(cleaned) if (part := raw.strip(" ,;"))
    ]
    if len(parts) >= 2:
        return parts

    return [cleaned]


class SkillAdvisorSkill(BaseSkill):
    """
    Deterministic intent-to-skill discovery, readiness probing, and routing advisor.

    Wraps `skillware.core.matcher.SkillMatcher`, `skillware.core.discovery`, and
    `skillware.chains` into an atomic, offline tool that router subagents and host
    loops can call to mount only the skills needed for a user's task.
    """

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        credential_fn: Optional[Callable[[str], Optional[str]]] = None,
        *,
        roots: Optional[Sequence[Path | str]] = None,
        matcher: Optional[SkillMatcher] = None,
        secret_provider: Optional[SecretProvider | Mapping[str, str]] = None,
        chains_provider: Optional[Callable[[], Mapping[str, Any]]] = None,
    ) -> None:
        super().__init__(config=config, credential_fn=credential_fn)
        self._manifest = self.load_manifest_from_dir(Path(__file__).resolve().parent)
        self._roots_override: Optional[List[Path]] = (
            [Path(r).expanduser().resolve() for r in roots]
            if roots is not None
            else None
        )
        self._injected_matcher = matcher
        self._secret_provider: Optional[SecretProvider] = coerce_secret_provider(
            secret_provider
        )
        if self._secret_provider is None and credential_fn is not None:
            self._secret_provider = CallableSecretProvider(credential_fn)
        elif self._secret_provider is None and self.config:
            str_cfg = {
                str(k): str(v)
                for k, v in self.config.items()
                if isinstance(k, str) and v is not None
            }
            if str_cfg:
                self._secret_provider = MappingSecretProvider(str_cfg)
        self._chains_provider = chains_provider
        self._lock = threading.RLock()
        self._cached_matcher: Optional[SkillMatcher] = None
        self._raw_manifest_cache: Dict[str, Dict[str, Any]] = {}

    @property
    def manifest(self) -> Dict[str, Any]:
        return self._manifest

    def refresh_index(self) -> None:
        """Clear cached matcher and manifest snapshots so the next execute() rescans disk."""
        with self._lock:
            self._cached_matcher = None
            self._raw_manifest_cache.clear()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_matcher(self) -> SkillMatcher:
        if self._injected_matcher is not None:
            return self._injected_matcher
        with self._lock:
            if self._cached_matcher is None:
                if self._roots_override is not None:
                    self._cached_matcher = SkillMatcher(roots=self._roots_override)
                else:
                    self._cached_matcher = SkillMatcher()
            return self._cached_matcher

    def _load_raw_manifest(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        manifest_path = str(record.get("manifest_path") or "")
        if not manifest_path:
            return {}
        with self._lock:
            cached = self._raw_manifest_cache.get(manifest_path)
            if cached is not None:
                return cached
        try:
            loaded = yaml.safe_load(Path(manifest_path).read_text(encoding="utf-8"))
            data = loaded if isinstance(loaded, dict) else {}
        except Exception:
            data = {}
        with self._lock:
            self._raw_manifest_cache[manifest_path] = data
        return data

    def _probe_readiness(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        """
        Evaluate environment and package readiness without ever reading or
        exposing secret values.
        """
        raw_manifest = self._load_raw_manifest(record)
        envs_status, envs_detail = audit_manifest_env_vars(
            raw_manifest, provider=self._secret_provider
        )
        missing_env: List[str] = []
        if envs_status == "fail" and envs_detail.startswith("missing: "):
            missing_env = [
                k.strip()
                for k in envs_detail.replace("missing: ", "").split(",")
                if k.strip()
            ]

        requirements = record.get("requirements") or []
        if not isinstance(requirements, list):
            requirements = []
        missing_packages = _check_missing_packages(requirements)

        env_ready = len(missing_env) == 0
        packages_ready = len(missing_packages) == 0
        is_ready = env_ready and packages_ready

        if is_ready:
            readiness = "ready"
        elif not env_ready and not packages_ready:
            readiness = "missing_prerequisites"
        elif not env_ready:
            readiness = "missing_env"
        else:
            readiness = "missing_packages"

        skill_id = str(record.get("skill_id", ""))
        install_extra = (
            f'pip install "skillware[{skill_id.replace("/", "_")}]"'
            if missing_packages and skill_id
            else None
        )
        return {
            "readiness": readiness,
            "is_ready": is_ready,
            "env_ready": env_ready,
            "packages_ready": packages_ready,
            "missing_env": missing_env,
            "missing_packages": missing_packages,
            "install_extra": install_extra,
        }

    def _load_named_chains(self) -> Dict[str, Any]:
        try:
            if self._chains_provider is not None:
                return dict(self._chains_provider())
            return dict(list_chains())
        except Exception:
            return {}

    def _build_candidate_payload(
        self,
        match_result: Any,
        record: Mapping[str, Any],
    ) -> Dict[str, Any]:
        raw_manifest = self._load_raw_manifest(record)
        probe = self._probe_readiness(record)
        deprecated, deprecated_reason = _extract_deprecated_flag(raw_manifest)
        raw_target = record.get("target")
        targets = (
            [str(t) for t in raw_target]
            if isinstance(raw_target, list) and raw_target
            else ["software"]
        )
        shape = str(record.get("shape") or "atomic").lower()
        tier = str(record.get("tier") or "core").lower()
        tags = list(record.get("tags") or [])
        safety_advisories = _build_safety_advisories(
            shape=shape,
            targets=targets,
            deprecated=deprecated,
            deprecated_reason=deprecated_reason,
        )
        recommended_actions = (
            list(match_result.matched_actions)
            or list(record.get("action_names") or [])[:3]
        )
        skill_id = str(record["skill_id"])
        tool_name = SkillLoader.tool_name(skill_id)
        agent_hint = self._build_candidate_hint(
            skill_id=skill_id,
            confidence_pct=int(match_result.confidence_pct),
            probe=probe,
            recommended_actions=recommended_actions,
            safety_advisories=safety_advisories,
        )
        return {
            "skill_id": skill_id,
            "tool_name": tool_name,
            "category": str(record["category"]),
            "version": str(record.get("version") or "0.1.0"),
            "confidence_pct": int(match_result.confidence_pct),
            "summary": str(record.get("summary") or ""),
            "issuer": str(record.get("issuer") or ""),
            "last_updated": str(record.get("last_updated") or "unknown"),
            "readiness": probe["readiness"],
            "is_ready": probe["is_ready"],
            "missing_env": probe["missing_env"],
            "missing_packages": probe["missing_packages"],
            "install_extra": probe["install_extra"],
            "recommended_actions": recommended_actions,
            "shape": shape,
            "tier": tier,
            "target": targets,
            "tags": tags,
            "matched_terms": list(match_result.matched_terms),
            "deprecated": deprecated,
            "safety_advisories": safety_advisories,
            "agent_hint": agent_hint,
        }

    @staticmethod
    def _build_candidate_hint(
        *,
        skill_id: str,
        confidence_pct: int,
        probe: Mapping[str, Any],
        recommended_actions: Sequence[str],
        safety_advisories: Sequence[str],
    ) -> str:
        parts: List[str] = []
        if probe["is_ready"]:
            if confidence_pct >= 80:
                parts.append(
                    f"High-confidence match on '{skill_id}' ({confidence_pct}%). Ready to execute."
                )
            elif confidence_pct >= 50:
                parts.append(
                    f"Moderate match on '{skill_id}' ({confidence_pct}%). Verify intent before execution."
                )
            else:
                parts.append(
                    f"Low-confidence match on '{skill_id}' ({confidence_pct}%). Confirm task details with operator."
                )
        else:
            gaps: List[str] = []
            if probe["missing_env"]:
                gaps.append(f"missing env var(s): {', '.join(probe['missing_env'])}")
            if probe["missing_packages"]:
                extra = probe.get("install_extra")
                pkg_msg = f"missing package(s): {', '.join(probe['missing_packages'])}"
                if extra:
                    pkg_msg += f" ({extra})"
                gaps.append(pkg_msg)
            parts.append(
                f"Candidate '{skill_id}' matches at {confidence_pct}% confidence, "
                f"but is not ready ({'; '.join(gaps)})."
            )

        if recommended_actions:
            parts.append(f"Recommended action(s): {', '.join(recommended_actions)}.")
        if safety_advisories:
            parts.append(" ".join(safety_advisories))
        return " ".join(parts)

    @staticmethod
    def _build_context_spec(candidates: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        ordered_skills: List[str] = []
        ordered_tools: List[str] = []
        seen: set[str] = set()
        missing_env_set: set[str] = set()
        missing_pkg_set: set[str] = set()
        requires_confirmation = False
        requires_hardware_opt_in = False

        for cand in candidates:
            sid = str(cand["skill_id"])
            if sid not in seen:
                seen.add(sid)
                ordered_skills.append(sid)
                ordered_tools.append(str(cand["tool_name"]))
            for env_name in cand.get("missing_env") or []:
                missing_env_set.add(str(env_name))
            for pkg_name in cand.get("missing_packages") or []:
                missing_pkg_set.add(str(pkg_name))
            if cand.get("shape") == "workflow":
                requires_confirmation = True
            targets = [str(t).lower() for t in (cand.get("target") or [])]
            if "hardware" in targets or "bioware" in targets:
                requires_confirmation = True
                requires_hardware_opt_in = True

        all_ready = bool(ordered_skills) and not missing_env_set and not missing_pkg_set
        return {
            "skills": ordered_skills,
            "tool_names": ordered_tools,
            "recommended_mode": "brief" if len(ordered_skills) > 3 else "full",
            "all_ready": all_ready,
            "missing_env": sorted(missing_env_set),
            "missing_packages": sorted(missing_pkg_set),
            "requires_operator_confirmation": requires_confirmation,
            "requires_hardware_opt_in": requires_hardware_opt_in,
        }

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_int(
        params: Mapping[str, Any],
        key: str,
        default: int,
        *,
        minimum: int,
        maximum: int,
    ) -> Tuple[Optional[int], Optional[str]]:
        if key not in params or params[key] is None:
            return default, None
        raw = params[key]
        if _is_bool(raw) or not isinstance(raw, int):
            return (
                None,
                f"Parameter '{key}' must be an integer between {minimum} and {maximum}.",
            )
        if raw < minimum or raw > maximum:
            return (
                None,
                f"Parameter '{key}' must be between {minimum} and {maximum} (got {raw}).",
            )
        return raw, None

    @staticmethod
    def _parse_bool(
        params: Mapping[str, Any],
        key: str,
        default: bool = False,
    ) -> Tuple[Optional[bool], Optional[str]]:
        if key not in params or params[key] is None:
            return default, None
        raw = params[key]
        if not isinstance(raw, bool):
            return None, f"Parameter '{key}' must be a boolean."
        return raw, None

    @staticmethod
    def _parse_optional_str(
        params: Mapping[str, Any],
        key: str,
        *,
        allowed: Optional[Sequence[str]] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        if key not in params or params[key] is None:
            return None, None
        raw = params[key]
        if not isinstance(raw, str):
            return None, f"Parameter '{key}' must be a string."
        cleaned = raw.strip()
        if not cleaned:
            return None, None
        if allowed is not None:
            lowered = cleaned.lower()
            if lowered not in allowed:
                return (
                    None,
                    f"Invalid '{key}' value '{cleaned}'. Expected one of: {', '.join(allowed)}.",
                )
            return lowered, None
        return cleaned, None

    def _extract_filters(
        self, params: Mapping[str, Any]
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        category, err = self._parse_optional_str(params, "category")
        if err:
            return None, err
        shape, err = self._parse_optional_str(params, "shape", allowed=VALID_SHAPES)
        if err:
            return None, err
        tier, err = self._parse_optional_str(params, "tier", allowed=VALID_TIERS)
        if err:
            return None, err
        target, err = self._parse_optional_str(params, "target", allowed=VALID_TARGETS)
        if err:
            return None, err
        tag, err = self._parse_optional_str(params, "tag")
        if err:
            return None, err
        ready_only, err = self._parse_bool(params, "ready_only", default=False)
        if err:
            return None, err
        include_deprecated, err = self._parse_bool(
            params, "include_deprecated", default=False
        )
        if err:
            return None, err
        return (
            {
                "category": category,
                "shape": shape,
                "tier": tier,
                "target": target,
                "tag": tag,
                "ready_only": bool(ready_only),
                "include_deprecated": bool(include_deprecated),
            },
            None,
        )

    def _search_candidates(
        self,
        matcher: SkillMatcher,
        query: str,
        *,
        top_k: int,
        min_confidence: int,
        filters: Mapping[str, Any],
    ) -> List[Dict[str, Any]]:
        """Run SkillMatcher.search(), enforce self-recursion & deprecation guards, and enrich."""
        # Over-fetch so excluding self / deprecated / missing-package items preserves top_k.
        pool_size = max(len(matcher._index), top_k + 10)
        raw_results = matcher.search(
            query,
            top_k=pool_size,
            category=filters["category"],
            ready_only=False,  # evaluated with both env + package probes below
            shape=filters["shape"],
            tier=filters["tier"],
            target=filters["target"],
            tag=filters["tag"],
            min_confidence=min_confidence,
        )

        candidates: List[Dict[str, Any]] = []
        for res in raw_results:
            if res.skill_id == SELF_SKILL_ID:
                continue
            record = matcher.get_skill(res.skill_id)
            if record is None:
                continue
            candidate = self._build_candidate_payload(res, record)
            if candidate["deprecated"] and not filters["include_deprecated"]:
                continue
            if filters["ready_only"] and not candidate["is_ready"]:
                continue
            candidates.append(candidate)
            if len(candidates) >= top_k:
                break
        return candidates

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _action_recommend(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        raw_intent = params.get("intent")
        if not isinstance(raw_intent, str) or not raw_intent.strip():
            return {
                "status": "error",
                "action": "recommend",
                "message": "Parameter 'intent' must be a non-empty string for action 'recommend'.",
            }
        intent = raw_intent.strip()
        if len(intent) > MAX_INTENT_LENGTH:
            return {
                "status": "error",
                "action": "recommend",
                "message": f"Parameter 'intent' exceeds maximum length of {MAX_INTENT_LENGTH} characters.",
            }

        top_k, err = self._parse_int(
            params, "top_k", DEFAULT_TOP_K, minimum=1, maximum=MAX_TOP_K
        )
        if err or top_k is None:
            return {
                "status": "error",
                "action": "recommend",
                "message": err or "Invalid 'top_k'.",
            }

        min_confidence, err = self._parse_int(
            params,
            "min_confidence",
            DEFAULT_MIN_CONFIDENCE,
            minimum=0,
            maximum=100,
        )
        if err or min_confidence is None:
            return {
                "status": "error",
                "action": "recommend",
                "message": err or "Invalid 'min_confidence'.",
            }

        filters, err = self._extract_filters(params)
        if err or filters is None:
            return {
                "status": "error",
                "action": "recommend",
                "message": err or "Invalid filters.",
            }

        matcher = self._get_matcher()
        candidates = self._search_candidates(
            matcher,
            intent,
            top_k=top_k,
            min_confidence=min_confidence,
            filters=filters,
        )

        spec = self._build_context_spec(candidates)
        abstained = len(candidates) == 0

        if abstained:
            agent_hint = (
                f"No installed skill met the {min_confidence}% confidence threshold for "
                f"intent '{intent}'. Do not fabricate a skill ID; clarify operator intent, "
                "relax filters, or call action 'list_categories' to inspect available skills."
            )
        else:
            top = candidates[0]
            hint_parts = [
                f"Top match: '{top['skill_id']}' ({top['confidence_pct']}% confidence, "
                f"readiness: {top['readiness']})."
            ]
            if len(candidates) > 1:
                others = ", ".join(c["skill_id"] for c in candidates[1:])
                hint_parts.append(f"Additional candidate(s): {others}.")
            if not top["is_ready"]:
                if top["missing_env"]:
                    hint_parts.append(
                        f"Missing required env var(s) for top match: {', '.join(top['missing_env'])}."
                    )
                if top["missing_packages"]:
                    hint_parts.append(
                        f"Missing Python package(s) for top match: {', '.join(top['missing_packages'])}."
                    )
            if spec["requires_hardware_opt_in"]:
                hint_parts.append(
                    "Physical safety gate: one or more candidates target hardware/bioware "
                    "and require explicit operator confirmation."
                )
            elif spec["requires_operator_confirmation"]:
                hint_parts.append(
                    "Confirmation gate: one or more candidates are workflow skills; confirm "
                    "plans and side effects with the operator."
                )
            hint_parts.append(
                "Mount recommended_context_skills via SkillContext(skills=...) or call "
                "action 'inspect_skill' for full parameter schemas."
            )
            agent_hint = " ".join(hint_parts)

        return {
            "status": "ready",
            "action": "recommend",
            "intent": intent,
            "total_matches": len(candidates),
            "abstained": abstained,
            "matches": candidates,
            "recommended_context_skills": spec["skills"],
            "skill_context_spec": spec,
            "agent_hint": agent_hint,
        }

    def _match_named_chains(
        self,
        intent_text: str,
        selected_skills: Sequence[str],
    ) -> List[Dict[str, Any]]:
        """Score pre-configured YAML chains against the goal tokens and resolved skills."""
        chains = self._load_named_chains()
        if not chains:
            return []

        query_tokens = {
            t for t in _tokenize(intent_text) if t not in _STOPWORDS and len(t) >= 3
        }
        selected_set = set(selected_skills)
        scored: List[Tuple[int, str, Dict[str, Any]]] = []

        for chain_name, definition in sorted(chains.items()):
            chain_skills = [
                str(step.skill) for step in getattr(definition, "steps", ())
            ]
            overlap = [s for s in chain_skills if s in selected_set]
            name_tokens = set(_tokenize(chain_name.replace("_", " ")))
            token_overlap = sorted(query_tokens & name_tokens)

            score = len(overlap) * 40 + len(token_overlap) * 25
            if score <= 0:
                continue

            reasons: List[str] = []
            if overlap:
                reasons.append(f"shares skill(s): {', '.join(overlap)}")
            if token_overlap:
                reasons.append(
                    f"matches chain name term(s): {', '.join(token_overlap)}"
                )
            scored.append(
                (
                    score,
                    chain_name,
                    {
                        "name": chain_name,
                        "skills": chain_skills,
                        "step_count": len(chain_skills),
                        "match_reason": "; ".join(reasons),
                    },
                )
            )

        scored.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in scored[:3]]

    def _action_plan_chain(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        raw_steps = params.get("steps")
        raw_intent = params.get("intent")

        sub_intents: List[str] = []
        if raw_steps is not None:
            if not isinstance(raw_steps, list) or not raw_steps:
                return {
                    "status": "error",
                    "action": "plan_chain",
                    "message": "Parameter 'steps' must be a non-empty list of strings.",
                }
            for idx, item in enumerate(raw_steps):
                if not isinstance(item, str) or not item.strip():
                    return {
                        "status": "error",
                        "action": "plan_chain",
                        "message": f"Parameter 'steps[{idx}]' must be a non-empty string.",
                    }
                cleaned_step = item.strip()
                if len(cleaned_step) > MAX_INTENT_LENGTH:
                    return {
                        "status": "error",
                        "action": "plan_chain",
                        "message": (
                            f"Parameter 'steps[{idx}]' exceeds maximum length of "
                            f"{MAX_INTENT_LENGTH} characters."
                        ),
                    }
                sub_intents.append(cleaned_step)
            if len(sub_intents) > MAX_TOP_K:
                return {
                    "status": "error",
                    "action": "plan_chain",
                    "message": f"Parameter 'steps' cannot exceed {MAX_TOP_K} items.",
                }
            intent_label = (
                raw_intent.strip()
                if isinstance(raw_intent, str) and raw_intent.strip()
                else " -> ".join(sub_intents)
            )
        else:
            if not isinstance(raw_intent, str) or not raw_intent.strip():
                return {
                    "status": "error",
                    "action": "plan_chain",
                    "message": "Provide a non-empty 'intent' string or 'steps' list for action 'plan_chain'.",
                }
            intent_label = raw_intent.strip()
            if len(intent_label) > MAX_INTENT_LENGTH:
                return {
                    "status": "error",
                    "action": "plan_chain",
                    "message": f"Parameter 'intent' exceeds maximum length of {MAX_INTENT_LENGTH} characters.",
                }
            sub_intents = _split_goal_into_steps(intent_label)
            if len(sub_intents) > MAX_TOP_K:
                return {
                    "status": "error",
                    "action": "plan_chain",
                    "message": (
                        f"Compound 'intent' expanded to {len(sub_intents)} steps; "
                        f"maximum allowed is {MAX_TOP_K}."
                    ),
                }

        min_confidence, err = self._parse_int(
            params,
            "min_confidence",
            DEFAULT_MIN_CONFIDENCE,
            minimum=0,
            maximum=100,
        )
        if err or min_confidence is None:
            return {
                "status": "error",
                "action": "plan_chain",
                "message": err or "Invalid 'min_confidence'.",
            }

        filters, err = self._extract_filters(params)
        if err or filters is None:
            return {
                "status": "error",
                "action": "plan_chain",
                "message": err or "Invalid filters.",
            }

        matcher = self._get_matcher()
        planned_steps: List[Dict[str, Any]] = []
        selected_candidates: List[Dict[str, Any]] = []
        unresolved_steps: List[int] = []

        for idx, sub_intent in enumerate(sub_intents, start=1):
            step_matches = self._search_candidates(
                matcher,
                sub_intent,
                top_k=3,
                min_confidence=min_confidence,
                filters=filters,
            )
            if step_matches:
                best = step_matches[0]
                selected_candidates.append(best)
                planned_steps.append(
                    {
                        "step_index": idx,
                        "sub_intent": sub_intent,
                        "matched": True,
                        "selected_skill": best["skill_id"],
                        "tool_name": best["tool_name"],
                        "confidence_pct": best["confidence_pct"],
                        "readiness": best["readiness"],
                        "is_ready": best["is_ready"],
                        "missing_env": best["missing_env"],
                        "missing_packages": best["missing_packages"],
                        "recommended_actions": best["recommended_actions"],
                        "safety_advisories": best["safety_advisories"],
                        "alternatives": [
                            {
                                "skill_id": alt["skill_id"],
                                "confidence_pct": alt["confidence_pct"],
                                "readiness": alt["readiness"],
                            }
                            for alt in step_matches[1:3]
                        ],
                    }
                )
            else:
                unresolved_steps.append(idx)
                planned_steps.append(
                    {
                        "step_index": idx,
                        "sub_intent": sub_intent,
                        "matched": False,
                        "selected_skill": None,
                        "tool_name": None,
                        "confidence_pct": 0,
                        "readiness": "unresolved",
                        "is_ready": False,
                        "missing_env": [],
                        "missing_packages": [],
                        "recommended_actions": [],
                        "safety_advisories": [],
                        "alternatives": [],
                    }
                )

        spec = self._build_context_spec(selected_candidates)
        matching_named_chains = self._match_named_chains(intent_label, spec["skills"])
        resolved_count = len(sub_intents) - len(unresolved_steps)

        hint_parts: List[str] = []
        if resolved_count == 0:
            hint_parts.append(
                f"No steps matched installed skills at >= {min_confidence}% confidence. "
                "Clarify operator intent or inspect available categories."
            )
        else:
            hint_parts.append(
                f"Resolved {resolved_count}/{len(sub_intents)} step(s) into "
                f"{len(spec['skills'])} unique skill(s): {', '.join(spec['skills'])}."
            )
            if unresolved_steps:
                hint_parts.append(
                    f"Unresolved step(s): {', '.join(str(i) for i in unresolved_steps)} — "
                    "clarify intent or handle outside Skillware."
                )
            if matching_named_chains:
                names = ", ".join(c["name"] for c in matching_named_chains)
                hint_parts.append(
                    f"Pre-configured named chain match(es): {names} (executable via run_chain)."
                )
            if spec["missing_env"]:
                hint_parts.append(
                    f"Missing required env var(s): {', '.join(spec['missing_env'])}."
                )
            if spec["missing_packages"]:
                hint_parts.append(
                    f"Missing Python package(s): {', '.join(spec['missing_packages'])}."
                )
            if spec["requires_hardware_opt_in"]:
                hint_parts.append(
                    "Requires explicit operator confirmation and allow_hardware_execution=True."
                )
            elif spec["requires_operator_confirmation"]:
                hint_parts.append(
                    "Includes workflow skill(s): confirm staged plans with the operator."
                )
            hint_parts.append(
                "Pass skill_context_spec.skills to SkillContext(skills=...) for the main agent."
            )

        return {
            "status": "ready",
            "action": "plan_chain",
            "intent": intent_label,
            "step_count": len(sub_intents),
            "resolved_step_count": resolved_count,
            "unresolved_steps": unresolved_steps,
            "steps": planned_steps,
            "matching_named_chains": matching_named_chains,
            "recommended_context_skills": spec["skills"],
            "skill_context_spec": spec,
            "agent_hint": " ".join(hint_parts),
        }

    def _resolve_skill_id(self, matcher: SkillMatcher, raw_id: str) -> Optional[str]:
        """Resolve either canonical `category/skill_name` or sanitized tool_name."""
        cleaned = raw_id.strip()
        if not cleaned:
            return None
        if matcher.get_skill(cleaned) is not None:
            return cleaned
        lowered = cleaned.lower()
        for record in matcher._index:
            sid = str(record["skill_id"])
            if sid.lower() == lowered or SkillLoader.tool_name(sid).lower() == lowered:
                return sid
        return None

    def _action_inspect_skill(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        raw_id = params.get("skill_id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            return {
                "status": "error",
                "action": "inspect_skill",
                "message": "Parameter 'skill_id' must be a non-empty string for action 'inspect_skill'.",
            }

        matcher = self._get_matcher()
        resolved_id = self._resolve_skill_id(matcher, raw_id)
        if resolved_id is None:
            return {
                "status": "error",
                "action": "inspect_skill",
                "message": (
                    f"Skill '{raw_id.strip()}' was not found in the local registry. "
                    "Call action 'list_categories' or 'recommend' to discover valid skill IDs."
                ),
            }

        details = matcher.inspect(resolved_id)
        record = matcher.get_skill(resolved_id)
        if details is None or record is None:
            return {
                "status": "error",
                "action": "inspect_skill",
                "message": f"Skill '{resolved_id}' metadata could not be loaded.",
            }

        raw_manifest = self._load_raw_manifest(record)
        probe = self._probe_readiness(record)
        deprecated, deprecated_reason = _extract_deprecated_flag(raw_manifest)
        required_env, optional_env = _extract_env_metadata(raw_manifest)
        parameter_specs = _extract_parameter_specs(raw_manifest)
        raw_target = details.get("target")
        targets = (
            [str(t) for t in raw_target]
            if isinstance(raw_target, list) and raw_target
            else ["software"]
        )
        shape = str(details.get("shape") or "atomic").lower()
        safety_advisories = _build_safety_advisories(
            shape=shape,
            targets=targets,
            deprecated=deprecated,
            deprecated_reason=deprecated_reason,
        )

        raw_constitution = raw_manifest.get("constitution")
        if isinstance(raw_constitution, str):
            constitution_summary = raw_constitution.strip()[:500]
        elif isinstance(raw_constitution, dict):
            constitution_summary = yaml.safe_dump(
                raw_constitution, sort_keys=True
            ).strip()[:500]
        else:
            constitution_summary = ""

        hint_parts = [
            f"Inspected '{resolved_id}' v{details['version']} ({shape}, readiness: {probe['readiness']})."
        ]
        if probe["missing_env"]:
            hint_parts.append(
                f"Configure required env var(s): {', '.join(probe['missing_env'])}."
            )
        if probe["missing_packages"]:
            extra = probe["install_extra"] or ""
            hint_parts.append(
                f"Install missing package(s): {', '.join(probe['missing_packages'])} ({extra})."
            )
        if safety_advisories:
            hint_parts.append(" ".join(safety_advisories))

        return {
            "status": "ready",
            "action": "inspect_skill",
            "skill_id": resolved_id,
            "tool_name": SkillLoader.tool_name(resolved_id),
            "category": details["category"],
            "name": details["name"],
            "title": details["title"],
            "version": details["version"],
            "summary": details["summary"],
            "description": details["description"],
            "issuer": details["issuer"],
            "last_updated": details["last_updated"],
            "deprecated": deprecated,
            "shape": shape,
            "tier": str(details.get("tier") or "core").lower(),
            "target": targets,
            "tags": list(details.get("tags") or []),
            "readiness": probe["readiness"],
            "is_ready": probe["is_ready"],
            "missing_env": probe["missing_env"],
            "missing_packages": probe["missing_packages"],
            "install_extra": probe["install_extra"],
            "required_env": required_env,
            "optional_env": optional_env,
            "requirements": list(record.get("requirements") or []),
            "actions": dict(details.get("actions") or {}),
            "parameters": parameter_specs,
            "constitution_summary": constitution_summary,
            "examples": list(details.get("examples") or []),
            "safety_advisories": safety_advisories,
            "agent_hint": " ".join(hint_parts),
        }

    def _action_list_categories(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        filters, err = self._extract_filters(params)
        if err or filters is None:
            return {
                "status": "error",
                "action": "list_categories",
                "message": err or "Invalid filters.",
            }

        matcher = self._get_matcher()
        grouped: Dict[str, List[Dict[str, Any]]] = {}

        for record in matcher._index:
            if (
                filters["category"]
                and record["category"].lower() != filters["category"].lower()
            ):
                continue
            if filters["shape"] and record["shape"].lower() != filters["shape"]:
                continue
            if filters["tier"] and record["tier"].lower() != filters["tier"]:
                continue
            if filters["target"]:
                rec_targets = [str(t).lower() for t in (record.get("target") or [])]
                if filters["target"] not in rec_targets:
                    continue
            if filters["tag"]:
                rec_tags = [str(t).lower() for t in (record.get("tags") or [])]
                if filters["tag"].lower() not in rec_tags:
                    continue

            raw_manifest = self._load_raw_manifest(record)
            deprecated, _ = _extract_deprecated_flag(raw_manifest)
            if deprecated and not filters["include_deprecated"]:
                continue

            probe = self._probe_readiness(record)
            if filters["ready_only"] and not probe["is_ready"]:
                continue

            cat = str(record["category"])
            grouped.setdefault(cat, []).append(
                {
                    "skill_id": record["skill_id"],
                    "tool_name": SkillLoader.tool_name(record["skill_id"]),
                    "summary": record["summary"],
                    "shape": record["shape"],
                    "tier": record["tier"],
                    "readiness": probe["readiness"],
                    "is_ready": probe["is_ready"],
                    "deprecated": deprecated,
                }
            )

        categories: List[Dict[str, Any]] = []
        total_skills = 0
        for cat in sorted(grouped.keys()):
            skills_list = sorted(grouped[cat], key=lambda item: item["skill_id"])
            total_skills += len(skills_list)
            ready_count = sum(1 for item in skills_list if item["is_ready"])
            categories.append(
                {
                    "category": cat,
                    "count": len(skills_list),
                    "ready_count": ready_count,
                    "skills": skills_list,
                }
            )

        named_chains = self._load_named_chains()
        agent_hint = (
            f"Discovered {total_skills} skill(s) across {len(categories)} category(ies) "
            f"and {len(named_chains)} named chain(s). Call action 'recommend' with a user "
            "intent or 'inspect_skill' with a specific skill_id."
        )
        return {
            "status": "ready",
            "action": "list_categories",
            "total_skills": total_skills,
            "total_categories": len(categories),
            "named_chains_count": len(named_chains),
            "categories": categories,
            "agent_hint": agent_hint,
        }

    def _action_service_health(self) -> Dict[str, Any]:
        matcher = self._get_matcher()

        if self._roots_override is not None:
            discovered_roots = [
                SkillRoot(
                    path=p,
                    tier=SkillRootTier.OVERRIDE,
                    source="override",
                    exists=p.is_dir(),
                )
                for p in self._roots_override
            ]
        elif self._injected_matcher is not None:
            discovered_roots = [
                SkillRoot(
                    path=p,
                    tier=SkillRootTier.OVERRIDE,
                    source="matcher",
                    exists=p.is_dir(),
                )
                for p in self._injected_matcher.roots
            ]
        else:
            discovered_roots = get_skill_roots(for_display=True)

        conflicts = find_shadow_conflicts(discovered_roots)
        ready_count = 0
        missing_env_count = 0
        missing_pkg_count = 0
        deprecated_count = 0
        categories: set[str] = set()

        for record in matcher._index:
            categories.add(str(record["category"]))
            raw_manifest = self._load_raw_manifest(record)
            deprecated, _ = _extract_deprecated_flag(raw_manifest)
            if deprecated:
                deprecated_count += 1
            probe = self._probe_readiness(record)
            if probe["is_ready"]:
                ready_count += 1
            if probe["missing_env"]:
                missing_env_count += 1
            if probe["missing_packages"]:
                missing_pkg_count += 1

        named_chains = self._load_named_chains()
        roots_payload = [
            {
                "path": str(root.path),
                "tier": root.tier.value,
                "source": root.source,
                "exists": root.exists,
            }
            for root in discovered_roots
        ]
        conflicts_payload = [
            {
                "skill_id": c.skill_id,
                "winner": str(c.winner.path),
                "shadowed": str(c.shadowed.path),
            }
            for c in conflicts
        ]

        hint = (
            f"Registry healthy: {len(matcher._index)} skill(s) indexed across "
            f"{len(categories)} category(ies) ({ready_count} ready, "
            f"{missing_env_count} missing env, {missing_pkg_count} missing packages, "
            f"{len(conflicts_payload)} shadow conflict(s))."
        )
        return {
            "status": "ready",
            "action": "service_health",
            "matcher_status": "ok",
            "indexed_skills": len(matcher._index),
            "ready_skills": ready_count,
            "skills_missing_env": missing_env_count,
            "skills_missing_packages": missing_pkg_count,
            "deprecated_skills": deprecated_count,
            "categories_count": len(categories),
            "named_chains_count": len(named_chains),
            "roots": roots_payload,
            "shadow_conflicts": conflicts_payload,
            "agent_hint": hint,
        }

    # ------------------------------------------------------------------
    # Entrypoint
    # ------------------------------------------------------------------

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(params, dict):
            return {
                "status": "error",
                "action": "unknown",
                "message": "Parameters must be provided as a JSON object / dict.",
            }

        raw_action = params.get("action")
        if raw_action is None:
            action = "recommend"
        elif isinstance(raw_action, str) and raw_action.strip():
            action = raw_action.strip().lower()
        else:
            return {
                "status": "error",
                "action": "unknown",
                "message": (
                    "Parameter 'action' must be one of: "
                    + ", ".join(VALID_ACTIONS)
                    + "."
                ),
            }

        if action == "recommend":
            return self._action_recommend(params)
        if action == "plan_chain":
            return self._action_plan_chain(params)
        if action == "inspect_skill":
            return self._action_inspect_skill(params)
        if action == "list_categories":
            return self._action_list_categories(params)
        if action == "service_health":
            return self._action_service_health()

        return {
            "status": "error",
            "action": action,
            "message": (
                f"Unsupported action '{action}'. Expected one of: "
                + ", ".join(VALID_ACTIONS)
                + "."
            ),
        }
