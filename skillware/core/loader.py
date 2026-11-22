# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

import copy
import inspect
import os
import re
import warnings
import yaml
import json
import importlib.util
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Type

import skillware.core.discovery as _discovery
from skillware.core.discovery import (
    build_skill_not_found_message,
    bundled_skills_root,
    cwd_skill_roots,
    env_skill_roots,
    existing_skill_root_paths,
    get_skill_roots,
    is_skill_dir,
)
from skillware.core.extras import (
    build_skill_module_import_error,
    check_manifest_requirements,
)
from skillware.core.manifest_schema import normalize_manifest_v2

SKILLWARE_SKILL_PATH_ENV = _discovery.SKILLWARE_SKILL_PATH_ENV


class SkillwareIdentityWarning(UserWarning):
    """Emitted when manifest.name does not match the registry folder path (warn-only in v1)."""


class SkillwareDeprecationWarning(FutureWarning):
    """Emitted when loading a skill marked deprecated in manifest.yaml."""


class SkillLoader:
    """
    Utility to load skills dynamically or by path, bundling their
    manifests, instructions, and logic for LLM usage.
    """

    @staticmethod
    def _is_skill_dir(path: Path) -> bool:
        return is_skill_dir(path)

    @staticmethod
    def _bundled_skills_root() -> Path:
        return bundled_skills_root()

    @staticmethod
    def _env_skill_roots() -> List[Path]:
        return [root.path for root in env_skill_roots()]

    @staticmethod
    def _all_skill_roots() -> List[Path]:
        return existing_skill_root_paths()

    @staticmethod
    def _cwd_skill_roots() -> List[Path]:
        return [root.path for root in cwd_skill_roots()]

    @staticmethod
    def _expected_registry_id(skill_dir: Path) -> Optional[str]:
        """
        Return category/skill_name when the skill directory uses registry layout
        ({skill_root}/{category}/{skill_name}/). Flat layouts ({skill_root}/{skill_name}/)
        and arbitrary absolute paths outside skill roots return None.
        """
        resolved = skill_dir.resolve()
        parent = resolved.parent
        for root in SkillLoader._all_skill_roots():
            try:
                relative_parent = parent.relative_to(root)
            except ValueError:
                continue
            if len(relative_parent.parts) == 1:
                return f"{relative_parent.parts[0]}/{resolved.name}"
        return None

    @staticmethod
    def _validate_manifest_identity(
        skill_dir: Path, manifest: Dict[str, Any]
    ) -> Optional[str]:
        """
        Warn when manifest.name diverges from the path-derived registry ID.
        Returns the expected registry ID for registry-layout skills, else None.
        """
        expected = SkillLoader._expected_registry_id(skill_dir)
        if expected is None:
            return None

        manifest_name = manifest.get("name")
        if not manifest_name or not str(manifest_name).strip():
            warnings.warn(
                f"Skill at {skill_dir}: manifest.yaml is missing 'name'; "
                f"expected {expected!r} for registry layout (category/skill_name).",
                SkillwareIdentityWarning,
                stacklevel=4,
            )
            return expected

        manifest_name = str(manifest_name).strip()
        if manifest_name != expected:
            warnings.warn(
                f"Skill at {skill_dir}: manifest.yaml name {manifest_name!r} does not "
                f"match registry path {expected!r}. Set name to the full ID "
                f"(category/skill_name) or use a flat layout (<skill_root>/<skill_name>/) "
                f"for private local skills. See CONTRIBUTING.md.",
                SkillwareIdentityWarning,
                stacklevel=4,
            )
        return expected

    @staticmethod
    def _resolve_skill_path(skill_path: str) -> Path:
        """
        Resolve a skill directory from an absolute path, a path relative to cwd,
        or a registry skill id (category/skill_name).

        Search order when the path is not an existing skill directory:
        Uses ``discovery.get_skill_roots()`` (env/cwd/bundled legacy, or merged
        config when ``.skillware.yaml`` / global config exists).
        """
        raw = skill_path.strip()
        if not raw:
            raise FileNotFoundError("Skill path must not be empty.")

        direct = Path(raw)
        if direct.exists():
            resolved = direct.resolve()
            if SkillLoader._is_skill_dir(resolved):
                return resolved

        skill_id = raw.replace("\\", "/").strip("/")

        for root in get_skill_roots():
            attempt = (root.path / skill_id).resolve()
            if SkillLoader._is_skill_dir(attempt):
                return attempt

        raise FileNotFoundError(build_skill_not_found_message(skill_id))

    @staticmethod
    def _discover_skill_class(module: Any, skill_file: str) -> Type[Any]:
        """
        Return the single BaseSkill subclass defined in the loaded skill module.
        """
        from skillware.core.base_skill import BaseSkill

        skill_classes = [
            obj
            for _, obj in inspect.getmembers(module, inspect.isclass)
            if issubclass(obj, BaseSkill)
            and obj is not BaseSkill
            and obj.__module__ == module.__name__
        ]
        if len(skill_classes) == 1:
            return skill_classes[0]
        if not skill_classes:
            raise ImportError(
                f"Expected exactly one BaseSkill subclass in {skill_file}, found none."
            )
        names = [cls.__name__ for cls in skill_classes]
        raise ImportError(
            f"Expected exactly one BaseSkill subclass in {skill_file}, "
            f"found: {names}"
        )

    @staticmethod
    def get_skill_class(skill_bundle: Dict[str, Any]) -> Type[Any]:
        """Return the BaseSkill subclass from a bundle produced by load_skill()."""
        skill_class = skill_bundle.get("class")
        if skill_class is None:
            raise KeyError(
                "Skill bundle has no 'class' key; use SkillLoader.load_skill(..., "
                "execute_module=True) (default) for a full load."
            )
        return skill_class

    @staticmethod
    def resolve_env_vars(
        manifest: Mapping[str, Any],
        provider: Optional[Any] = None,
    ) -> Dict[str, str]:
        """
        Resolve manifest ``env_vars`` through a secret provider.

        Defaults to ``EnvSecretProvider`` (the framework path that reads
        ``os.environ``). Hosts can pass ``MappingSecretProvider`` or a custom
        ``get()`` implementation (Vault, workload identity, ephemeral STS tokens)
        to inject credentials without mutating global environment state.
        """
        from skillware.core.secrets import (
            EnvSecretProvider,
            resolve_manifest_env_vars,
        )

        active = provider if provider is not None else EnvSecretProvider()
        return resolve_manifest_env_vars(manifest, active)

    @staticmethod
    def load_skill(
        skill_path: str,
        *,
        check_requirements: bool = True,
        execute_module: bool = True,
    ) -> Dict[str, Any]:
        """
        Loads a skill and returns a bundled object with:
        - module: The loaded skill.py module (``None`` when ``execute_module=False``)
        - class: The BaseSkill subclass (``None`` when ``execute_module=False``)
        - manifest: The YAML metadata
        - instructions: The system prompt content
        - card: The UI card definition
        - registry_id: Path-derived registry ID when validation applies

        Set ``check_requirements=False`` for packaging smoke tests that install
        the base wheel without optional skill extras (``[all]``, ``[defi]``, etc.).

        Set ``execute_module=False`` for inspect-only loads (manifest, instructions,
        card, and optional requirement pre-flight) without executing ``skill.py``.
        """
        skill_aliases = {
            "optimization/prompt_rewriter": "optimization/prompt_compressor"
        }

        if skill_path in skill_aliases:
            warnings.warn(
                f"'{skill_path}' is deprecated; use '{skill_aliases[skill_path]}'.",
                DeprecationWarning,
                stacklevel=2,
            )
            skill_path = skill_aliases[skill_path]

        resolved_path = SkillLoader._resolve_skill_path(skill_path)
        skill_path = str(resolved_path)

        # Load Manifest
        manifest: Dict[str, Any] = {}
        manifest_path = os.path.join(skill_path, "manifest.yaml")
        if os.path.exists(manifest_path):
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = yaml.safe_load(f) or {}

        manifest = normalize_manifest_v2(manifest)
        registry_id = SkillLoader._validate_manifest_identity(resolved_path, manifest)

        if manifest.get("deprecated"):
            notice = manifest.get("deprecation_notice") or (
                "This skill is deprecated and scheduled for removal in a future release."
            )
            skill_label = manifest.get("name") or registry_id or skill_path
            warnings.warn(
                f"Skill '{skill_label}' is deprecated: {notice}",
                SkillwareDeprecationWarning,
                stacklevel=2,
            )

        # Check Dependencies
        if check_requirements and "requirements" in manifest:
            check_manifest_requirements(
                manifest["requirements"],
                registry_id=registry_id,
                manifest=manifest,
            )

        # Load Instructions
        instructions = ""
        inst_path = os.path.join(skill_path, "instructions.md")
        if os.path.exists(inst_path):
            with open(inst_path, "r", encoding="utf-8") as f:
                instructions = f.read()

        # Load Card
        card = {}
        card_path = os.path.join(skill_path, "card.json")
        if os.path.exists(card_path):
            with open(card_path, "r", encoding="utf-8") as f:
                card = json.load(f)

        base_bundle = {
            "manifest": manifest,
            "instructions": instructions,
            "card": card,
            "registry_id": registry_id,
        }

        if not execute_module:
            return {
                **base_bundle,
                "module": None,
                "class": None,
            }

        # Load Python Module
        skill_file = os.path.join(skill_path, "skill.py")
        spec = importlib.util.spec_from_file_location("skill_module", skill_file)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except ImportError as exc:
                raise ImportError(
                    build_skill_module_import_error(
                        manifest, registry_id, skill_file, exc
                    )
                ) from exc
            skill_class = SkillLoader._discover_skill_class(module, skill_file)
            return {
                **base_bundle,
                "module": module,
                "class": skill_class,
            }
        return {}

    SUPPORTED_TOOL_PROVIDERS: Tuple[str, ...] = (
        "gemini",
        "claude",
        "openai",
        "openai_responses",
        "deepseek",
        "bedrock",
        "ollama",
        "mcp",
    )

    @staticmethod
    def _canonicalize_schema(value: Any) -> Any:
        """Recursively copy and sort dict keys for cross-worker byte determinism."""
        if isinstance(value, Mapping):
            return {
                str(k): SkillLoader._canonicalize_schema(v)
                for k, v in sorted(value.items(), key=lambda item: str(item[0]))
            }
        if isinstance(value, (list, tuple)):
            return [SkillLoader._canonicalize_schema(item) for item in value]
        return copy.deepcopy(value)

    @staticmethod
    def _normalize_tool_parameters(parameters: Any) -> Dict[str, Any]:
        """Ensure provider tool schemas always include a canonical object root."""
        if not isinstance(parameters, Mapping) or not parameters:
            return {"properties": {}, "type": "object"}
        normalized: Dict[str, Any] = dict(parameters)
        if "type" not in normalized:
            normalized["type"] = "object"
        if normalized.get("type") == "object":
            normalized.setdefault("properties", {})
        result = SkillLoader._canonicalize_schema(normalized)
        assert isinstance(result, dict)
        return result

    @staticmethod
    def _validate_cache_args(
        *,
        cache: bool = False,
        cache_ttl: Optional[str] = None,
    ) -> Optional[str]:
        """Validate opt-in caching parameters fail-closed."""
        if cache_ttl is not None:
            if not cache:
                raise ValueError("cache_ttl requires cache=True")
            if not isinstance(cache_ttl, str) or not cache_ttl.strip():
                raise ValueError(
                    "cache_ttl must be a non-empty string (for example '5m' or '1h')"
                )
            return cache_ttl.strip()
        return None

    @staticmethod
    def _claude_cache_control(cache_ttl: Optional[str] = None) -> Dict[str, Any]:
        cc: Dict[str, Any] = {"type": "ephemeral"}
        if cache_ttl:
            cc["ttl"] = cache_ttl
        return cc

    @staticmethod
    def _bedrock_cache_point(cache_ttl: Optional[str] = None) -> Dict[str, Any]:
        cp: Dict[str, Any] = {"type": "default"}
        if cache_ttl:
            cp["ttl"] = cache_ttl
        return {"cachePoint": cp}

    @staticmethod
    def _combine_system_and_instructions(
        skill_bundle: Mapping[str, Any],
        system: str = "",
    ) -> str:
        instructions = str(skill_bundle.get("instructions") or "").strip()
        base = str(system or "").strip()
        if base and instructions:
            return f"{base}\n\n{instructions}"
        return base or instructions

    @staticmethod
    def tool_name(skill_bundle_or_name: Any) -> str:
        """
        Return the canonical sanitized function-calling tool name
        (for example ``'office_pdf_form_filler'`` from ``'office/pdf_form_filler'``).

        Accepts a skill bundle dict (from ``load_skill``), a manifest dict, or a
        registry ID / name string.
        """
        if isinstance(skill_bundle_or_name, Mapping):
            manifest = skill_bundle_or_name.get("manifest")
            if isinstance(manifest, Mapping):
                raw = (
                    manifest.get("name")
                    or skill_bundle_or_name.get("registry_id")
                    or "unknown_tool"
                )
            else:
                raw = skill_bundle_or_name.get("name") or "unknown_tool"
        else:
            raw = str(skill_bundle_or_name or "")
        return SkillLoader._sanitize_function_tool_name(str(raw))

    @staticmethod
    def to_claude_tool(
        skill_bundle: Dict[str, Any],
        *,
        cache: bool = False,
        cache_ttl: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Converts a skill manifest to an Anthropic Claude tool definition.

        Set ``cache=True`` (and optionally ``cache_ttl='5m'`` or ``'1h'``) to attach
        a single ``cache_control`` breakpoint on this tool for single-skill loops.
        For multi-skill loops, prefer ``SkillContext.tools('claude', cache=True)``
        which places ``cache_control`` only on the final tool (1 breakpoint total).
        """
        ttl = SkillLoader._validate_cache_args(cache=cache, cache_ttl=cache_ttl)
        manifest = skill_bundle.get("manifest") or {}
        name = SkillLoader._sanitize_claude_tool_name(
            manifest.get("name", "unknown_tool")
        )
        description = str(manifest.get("description") or "")
        parameters = SkillLoader._normalize_tool_parameters(
            manifest.get("parameters", {})
        )

        tool: Dict[str, Any] = {
            "name": name,
            "description": description,
            "input_schema": parameters,
        }
        if cache:
            tool["cache_control"] = SkillLoader._claude_cache_control(ttl)
        return tool

    @staticmethod
    def to_claude_system(
        skill_bundle: Dict[str, Any],
        *,
        system: str = "",
        cache: bool = False,
        cache_ttl: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Build Anthropic structured ``system`` content block(s) for a single skill bundle.

        Pass the returned list directly to ``client.messages.create(system=...)``.
        """
        ttl = SkillLoader._validate_cache_args(cache=cache, cache_ttl=cache_ttl)
        combined = SkillLoader._combine_system_and_instructions(skill_bundle, system)
        if not combined:
            return []
        block: Dict[str, Any] = {"type": "text", "text": combined}
        if cache:
            block["cache_control"] = SkillLoader._claude_cache_control(ttl)
        return [block]

    @staticmethod
    def to_bedrock_system(
        skill_bundle: Dict[str, Any],
        *,
        system: str = "",
        cache: bool = False,
        cache_ttl: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Build AWS Bedrock Converse ``system`` content block(s) for a single skill bundle.

        Pass the returned list directly to ``client.converse(system=...)``.
        """
        ttl = SkillLoader._validate_cache_args(cache=cache, cache_ttl=cache_ttl)
        combined = SkillLoader._combine_system_and_instructions(skill_bundle, system)
        if not combined:
            return []
        blocks: List[Dict[str, Any]] = [{"text": combined}]
        if cache:
            blocks.append(SkillLoader._bedrock_cache_point(ttl))
        return blocks

    @staticmethod
    def _sanitize_function_tool_name(name: str) -> str:
        """
        Normalizes manifest tool IDs for OpenAI-compatible function-calling APIs.
        Allows letters, digits, underscores, and hyphens (max 64 characters).
        """
        if not name or not str(name).strip():
            return "unknown_tool"
        safe = re.sub(r"[^a-zA-Z0-9_-]", "_", str(name).replace("/", "_"))
        safe = re.sub(r"_+", "_", safe).strip("_")
        if not safe:
            return "unknown_tool"
        return safe[:64]

    @staticmethod
    def _sanitize_claude_tool_name(name: str) -> str:
        return SkillLoader._sanitize_function_tool_name(name)

    @staticmethod
    def _sanitize_gemini_tool_name(name: str) -> str:
        return SkillLoader._sanitize_function_tool_name(name)

    @staticmethod
    def _sanitize_openai_tool_name(name: str) -> str:
        return SkillLoader._sanitize_function_tool_name(name)

    @staticmethod
    def _sanitize_deepseek_tool_name(name: str) -> str:
        return SkillLoader._sanitize_function_tool_name(name)

    @staticmethod
    def _gemini_function_declaration_dict(
        skill_bundle: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Build the canonical Gemini FunctionDeclaration payload dict without
        importing ``google-genai`` (used by ``to_gemini_tool`` and deterministic
        prefix fingerprinting).
        """
        manifest = skill_bundle.get("manifest") or {}
        raw_name = manifest.get("name", "unknown_tool")
        name = SkillLoader._sanitize_gemini_tool_name(raw_name)
        description = str(manifest.get("description") or "")
        parameters = SkillLoader._normalize_tool_parameters(
            manifest.get("parameters", {})
        )

        # Helper to recursively convert JSON Schema Draft-07 constructs into
        # Gemini OpenAPI 3.0 Protobuf Schema (UPPERCASE types, anyOf unions,
        # string-only enums).
        def sanitize_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
            new_schema = schema.copy()
            raw_type = new_schema.get("type")
            if isinstance(raw_type, str):
                new_schema["type"] = raw_type.upper()
            elif isinstance(raw_type, list):
                non_null = [
                    str(t).upper() for t in raw_type if str(t).lower() != "null"
                ]
                if len(non_null) < len(raw_type):
                    new_schema["nullable"] = True
                if len(non_null) == 1:
                    new_schema["type"] = non_null[0]
                elif len(non_null) > 1:
                    new_schema.pop("type", None)
                    items_schema = new_schema.pop("items", None)
                    props_schema = new_schema.pop("properties", None)
                    req_schema = new_schema.pop("required", None)
                    branches: List[Dict[str, Any]] = []
                    for t in non_null:
                        branch: Dict[str, Any] = {"type": t}
                        if t == "ARRAY" and isinstance(items_schema, dict):
                            branch["items"] = sanitize_schema(items_schema)
                        if t == "OBJECT" and isinstance(props_schema, dict):
                            branch["properties"] = {
                                k: sanitize_schema(v) if isinstance(v, dict) else v
                                for k, v in props_schema.items()
                            }
                            if isinstance(req_schema, list):
                                branch["required"] = list(req_schema)
                        branches.append(branch)
                    new_schema["anyOf"] = branches

            if "properties" in new_schema and isinstance(
                new_schema["properties"], dict
            ):
                new_schema["properties"] = {
                    k: sanitize_schema(v) if isinstance(v, dict) else v
                    for k, v in new_schema["properties"].items()
                }
            if "items" in new_schema and isinstance(new_schema["items"], dict):
                new_schema["items"] = sanitize_schema(new_schema["items"])
            if "additionalProperties" in new_schema and isinstance(
                new_schema["additionalProperties"], dict
            ):
                new_schema["additionalProperties"] = sanitize_schema(
                    new_schema["additionalProperties"]
                )
            if "oneOf" in new_schema and isinstance(new_schema["oneOf"], list):
                one_of = [
                    sanitize_schema(sub) if isinstance(sub, dict) else sub
                    for sub in new_schema.pop("oneOf")
                ]
                new_schema.setdefault("anyOf", one_of)
            if "anyOf" in new_schema and isinstance(new_schema["anyOf"], list):
                new_schema["anyOf"] = [
                    sanitize_schema(sub) if isinstance(sub, dict) else sub
                    for sub in new_schema["anyOf"]
                ]
            if "enum" in new_schema and isinstance(new_schema["enum"], list):
                raw_enum = new_schema["enum"]
                if new_schema.get("type") in (None, "STRING") and all(
                    isinstance(v, str) for v in raw_enum
                ):
                    new_schema["enum"] = list(raw_enum)
                elif new_schema.get("type") in (None, "STRING"):
                    new_schema["enum"] = [str(v) for v in raw_enum]
                else:
                    # Gemini Protobuf Schema only supports string enums; preserve
                    # numeric bounds and document allowed values in description.
                    new_schema.pop("enum", None)
                    numeric_vals = [
                        v
                        for v in raw_enum
                        if isinstance(v, (int, float)) and not isinstance(v, bool)
                    ]
                    if numeric_vals and len(numeric_vals) == len(raw_enum):
                        new_schema.setdefault("minimum", min(numeric_vals))
                        new_schema.setdefault("maximum", max(numeric_vals))
                    allowed_text = ", ".join(str(v) for v in raw_enum)
                    desc = str(new_schema.get("description") or "").strip()
                    if allowed_text and allowed_text not in desc:
                        suffix = f"Allowed values: {allowed_text}."
                        new_schema["description"] = (
                            f"{desc} {suffix}".strip() if desc else suffix
                        )
            return SkillLoader._canonicalize_schema(new_schema)

        return {
            "name": name,
            "description": description,
            "parameters": sanitize_schema(parameters),
        }

    @staticmethod
    def to_gemini_tool(skill_bundle: Dict[str, Any]) -> Any:
        """
        Converts a skill manifest to a Gemini function declaration.
        Handles type conversion (lowercase to UPPERCASE) for Gemini Protobuf compatibility.
        See: https://ai.google.dev/gemini-api/docs/generate-content/function-calling#how-it-works
        """
        try:
            from google.genai import types
        except ImportError:
            raise ImportError(
                "google-genai is required for to_gemini_tool. Install with: pip install google-genai"
            )

        declaration = SkillLoader._gemini_function_declaration_dict(skill_bundle)
        return types.Tool(
            function_declarations=[
                types.FunctionDeclaration.model_validate(declaration)
            ]
        )

    @staticmethod
    def to_openai_tool(skill_bundle: Dict[str, Any]) -> Dict[str, Any]:
        """
        Converts a skill manifest to an OpenAI Chat Completions tool definition.
        Also covers Azure OpenAI, OpenRouter, vLLM, Groq, LiteLLM, Mistral,
        Together, Fireworks, and native Ollama (``ollama.chat(..., tools=[...])``).
        See: https://platform.openai.com/docs/guides/function-calling
        """
        manifest = skill_bundle.get("manifest") or {}
        raw_name = manifest.get("name", "unknown_tool")
        description = str(manifest.get("description") or "")
        parameters = SkillLoader._normalize_tool_parameters(
            manifest.get("parameters", {})
        )

        return {
            "type": "function",
            "function": {
                "name": SkillLoader._sanitize_openai_tool_name(raw_name),
                "description": description,
                "parameters": parameters,
            },
        }

    @staticmethod
    def to_openai_responses_tool(
        skill_bundle: Dict[str, Any],
        *,
        strict: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Converts a skill manifest to an OpenAI Responses API function tool definition
        (``client.responses.create(..., tools=[...])``).
        See: https://platform.openai.com/docs/guides/function-calling
        """
        manifest = skill_bundle.get("manifest") or {}
        raw_name = manifest.get("name", "unknown_tool")
        description = str(manifest.get("description") or "")
        parameters = SkillLoader._normalize_tool_parameters(
            manifest.get("parameters", {})
        )
        tool: Dict[str, Any] = {
            "type": "function",
            "name": SkillLoader._sanitize_openai_tool_name(raw_name),
            "description": description,
            "parameters": parameters,
        }
        if strict is not None:
            tool["strict"] = bool(strict)
        return tool

    @staticmethod
    def to_mcp_tool(skill_bundle: Dict[str, Any]) -> Dict[str, Any]:
        """
        Converts a skill manifest to a Model Context Protocol (MCP) Tool schema dict
        (``{"name", "description", "inputSchema"}``) with zero extra dependencies.
        """
        manifest = skill_bundle.get("manifest") or {}
        description = str(manifest.get("description") or "")
        parameters = SkillLoader._normalize_tool_parameters(
            manifest.get("parameters", {})
        )
        return {
            "name": SkillLoader.tool_name(skill_bundle),
            "description": description,
            "inputSchema": parameters,
        }

    @staticmethod
    def to_deepseek_tool(skill_bundle: Dict[str, Any]) -> Dict[str, Any]:
        """
        Converts a skill manifest to a DeepSeek API tool definition.
        DeepSeek uses an OpenAI-compatible tools schema; this adapter is separate from
        to_openai_tool() by design. See: https://api-docs.deepseek.com/
        """
        manifest = skill_bundle.get("manifest") or {}
        raw_name = manifest.get("name", "unknown_tool")
        description = str(manifest.get("description") or "")
        parameters = SkillLoader._normalize_tool_parameters(
            manifest.get("parameters", {})
        )

        return {
            "type": "function",
            "function": {
                "name": SkillLoader._sanitize_deepseek_tool_name(raw_name),
                "description": description,
                "parameters": parameters,
            },
        }

    @staticmethod
    def _sanitize_bedrock_tool_name(name: str) -> str:
        return SkillLoader._sanitize_function_tool_name(name)

    @staticmethod
    def to_bedrock_tool(skill_bundle: Dict[str, Any]) -> Dict[str, Any]:
        """
        Converts a skill manifest to an AWS Bedrock Converse toolSpec entry.
        Pass the return value inside toolConfig.tools when calling converse().
        See: https://docs.aws.amazon.com/bedrock/latest/userguide/tool-use.html
        """
        manifest = skill_bundle.get("manifest") or {}
        raw_name = manifest.get("name", "unknown_tool")
        parameters = SkillLoader._normalize_tool_parameters(
            manifest.get("parameters", {})
        )
        return {
            "toolSpec": {
                "name": SkillLoader._sanitize_bedrock_tool_name(raw_name),
                "description": str(manifest.get("description") or ""),
                "inputSchema": {"json": parameters},
            }
        }

    @staticmethod
    def _normalize_tool_provider(provider: Any) -> str:
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError(
                f"Unknown provider {provider!r}; choose gemini, claude, openai, "
                "openai_responses, deepseek, bedrock, ollama, or mcp"
            )
        key = provider.strip().lower()
        if key not in SkillLoader.SUPPORTED_TOOL_PROVIDERS:
            raise ValueError(
                f"Unknown provider {provider!r}; choose gemini, claude, openai, "
                "openai_responses, deepseek, bedrock, ollama, or mcp"
            )
        return key

    @staticmethod
    def to_tool(
        skill_bundle: Dict[str, Any],
        provider: str,
        *,
        cache: bool = False,
        cache_ttl: Optional[str] = None,
        **kwargs: Any,
    ) -> Any:
        """
        Unified provider adapter dispatcher (grouped by wire schema).

        Dispatches ``gemini``, ``claude``, ``openai``, ``openai_responses``,
        ``deepseek``, ``bedrock``, ``ollama`` (wired to OpenAI Chat Completions
        schema), and ``mcp``.

        ``cache=True`` attaches ``cache_control`` on ``claude`` and is a safe
        no-op on single-tool adapters whose providers use prefix caching or
        list-level cache points (use ``SkillContext.tools(provider, cache=True)``
        for multi-skill Claude/Bedrock breakpoint placement). Passing
        ``cache_ttl`` with ``cache=False`` raises ``ValueError``.
        """
        key = SkillLoader._normalize_tool_provider(provider)
        ttl = SkillLoader._validate_cache_args(cache=cache, cache_ttl=cache_ttl)
        if key == "gemini":
            return SkillLoader.to_gemini_tool(skill_bundle, **kwargs)
        if key == "claude":
            return SkillLoader.to_claude_tool(
                skill_bundle, cache=cache, cache_ttl=ttl, **kwargs
            )
        if key in {"openai", "ollama"}:
            return SkillLoader.to_openai_tool(skill_bundle, **kwargs)
        if key == "openai_responses":
            return SkillLoader.to_openai_responses_tool(skill_bundle, **kwargs)
        if key == "deepseek":
            return SkillLoader.to_deepseek_tool(skill_bundle, **kwargs)
        if key == "bedrock":
            return SkillLoader.to_bedrock_tool(skill_bundle, **kwargs)
        if key == "mcp":
            return SkillLoader.to_mcp_tool(skill_bundle, **kwargs)
        raise ValueError(
            f"Unknown provider {provider!r}; choose gemini, claude, openai, "
            "openai_responses, deepseek, bedrock, ollama, or mcp"
        )

    @staticmethod
    def to_prompt(skill_bundle: Dict[str, Any]) -> str:
        """
        Converts a skill manifest to a universal textual tool specification
        suitable for a system prompt on any custom, local, or legacy model
        without native tool-calling API support (raw llama.cpp, older local
        checkpoints, or non-tool-calling OpenRouter/vLLM models).
        """
        manifest = skill_bundle.get("manifest") or {}
        name = manifest.get("name", "unknown_tool")
        description = str(manifest.get("description") or "").strip()
        parameters = manifest.get("parameters") or {}

        prompt = f"### Tool: `{name}`\n"
        prompt += f"**Description:** {description}\n"
        prompt += "**Parameters:**\n"

        props = (
            parameters.get("properties") or {}
            if isinstance(parameters, Mapping)
            else {}
        )
        required = (
            parameters.get("required") or [] if isinstance(parameters, Mapping) else []
        )
        if not isinstance(props, Mapping):
            props = {}
        if not isinstance(required, (list, tuple, set)):
            required = []

        if not props:
            prompt += "- None\n"
        else:
            for k, v in sorted(props.items(), key=lambda item: str(item[0])):
                prop_schema = v if isinstance(v, Mapping) else {}
                req_str = "Required" if k in required else "Optional"
                prompt += (
                    f"- `{k}` ({prop_schema.get('type', 'any')}): "
                    f"{prop_schema.get('description', '')} [{req_str}]\n"
                )

        return prompt

    @staticmethod
    def to_ollama_prompt(skill_bundle: Dict[str, Any]) -> str:
        """
        Backward-compatible alias for ``to_prompt()``.
        """
        return SkillLoader.to_prompt(skill_bundle)
