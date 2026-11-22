import importlib.util
import subprocess
import sys
import warnings
import zipfile
from pathlib import Path

import pytest

from skillware.core.loader import (
    SKILLWARE_SKILL_PATH_ENV,
    SkillLoader,
    SkillwareIdentityWarning,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_load_skill_not_found():
    with pytest.raises(FileNotFoundError):
        SkillLoader.load_skill("nonexistent_skill_path_12345")


def test_load_skill_registry_has_manifest():
    old_bundle = SkillLoader.load_skill("optimization/prompt_rewriter")
    new_bundle = SkillLoader.load_skill("optimization/prompt_compressor")
    assert new_bundle["manifest"].get("name") == old_bundle["manifest"].get("name")
    assert new_bundle["manifest"].get("name") == "optimization/prompt_compressor"
    assert new_bundle["registry_id"] == "optimization/prompt_compressor"
    assert new_bundle["class"].__name__ == "PromptCompressor"
    assert SkillLoader.get_skill_class(new_bundle) is new_bundle["class"]


def test_load_skill_inspect_mode_skips_module_exec():
    bundle = SkillLoader.load_skill(
        "optimization/prompt_compressor",
        execute_module=False,
    )
    assert bundle["manifest"].get("name") == "optimization/prompt_compressor"
    assert bundle["instructions"]
    assert bundle["module"] is None
    assert bundle["class"] is None
    with pytest.raises(KeyError, match="execute_module=True"):
        SkillLoader.get_skill_class(bundle)


def test_load_skill_module_import_error_after_preflight(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "demo" / "hidden_import"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: demo/hidden_import\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "import undeclared_hidden_pkg\n"
        "from skillware.core.base_skill import BaseSkill\n"
        "class HiddenImportSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ImportError, match="Manifest requirement pre-flight passed"):
        SkillLoader.load_skill("demo/hidden_import")


def test_load_skill_can_skip_requirement_check():
    """Packaging smoke installs base wheel only; optional extras may be absent."""
    bundle = SkillLoader.load_skill(
        "compliance/mica_module",
        check_requirements=False,
    )
    assert bundle["manifest"].get("name") == "compliance/mica_module"
    assert bundle["class"].__name__ == "MiCAModuleSkill"


def test_load_skill_missing_requirements_suggests_skill_extra(monkeypatch):
    real_find_spec = importlib.util.find_spec

    def fake_find_spec(name, package=None):
        if name == "google.genai":
            return None
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)

    with pytest.raises(ImportError, match=r"skillware\[compliance_mica_module\]"):
        SkillLoader.load_skill("compliance/mica_module")


def test_load_skill_unpinned_requirement_ignores_installed_version(
    tmp_path, monkeypatch
):
    """Unpinned manifest deps only require importability, not a version match."""
    skill_dir = tmp_path / "skills" / "demo" / "unpinned"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: demo/unpinned\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n"
        "requirements:\n  - demo_pkg\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class UnpinnedSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name, package=None: object()
    )

    bundle = SkillLoader.load_skill("demo/unpinned")
    assert bundle["manifest"]["name"] == "demo/unpinned"


def test_load_skill_rejects_unsatisfied_version_specifier(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "demo" / "pinned"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: demo/pinned\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n"
        "requirements:\n  - demo_pkg>=2.0.0\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class PinnedSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name, package=None: object()
    )
    monkeypatch.setattr("skillware.core.extras.version", lambda _name: "1.0.0")

    with pytest.raises(ImportError, match="unsatisfied version requirements"):
        SkillLoader.load_skill("demo/pinned")


def test_load_skill_accepts_satisfied_version_specifier(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "demo" / "pinned_ok"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: demo/pinned_ok\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n"
        "requirements:\n  - demo_pkg>=2.0.0\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class PinnedOkSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name, package=None: object()
    )
    monkeypatch.setattr("skillware.core.extras.version", lambda _name: "2.1.0")

    bundle = SkillLoader.load_skill("demo/pinned_ok")
    assert bundle["class"].__name__ == "PinnedOkSkill"


def test_load_skill_class_is_instantiable():
    bundle = SkillLoader.load_skill("optimization/prompt_compressor")
    skill = bundle["class"]()
    result = skill.execute({"raw_text": "hello world"})
    assert "error" not in result


def test_discover_skill_class_requires_exactly_one_subclass(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "broken" / "no_class"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: broken/no_class\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "def helper():\n    return 1\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ImportError, match="found none"):
        SkillLoader.load_skill("broken/no_class")


def test_discover_skill_class_rejects_multiple_subclasses(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "broken" / "two_classes"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: broken/two_classes\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class FirstSkill(BaseSkill):\n"
        "    @property\n"
        "    def manifest(self):\n"
        "        return {}\n"
        "    def execute(self, params):\n"
        "        return {}\n"
        "class SecondSkill(BaseSkill):\n"
        "    @property\n"
        "    def manifest(self):\n"
        "        return {}\n"
        "    def execute(self, params):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ImportError, match="found: \\['FirstSkill', 'SecondSkill'\\]"):
        SkillLoader.load_skill("broken/two_classes")


def test_load_skill_registry_id_matches_bundled_skills():
    with warnings.catch_warnings():
        warnings.simplefilter("error", SkillwareIdentityWarning)
        bundle = SkillLoader.load_skill("compliance/tos_evaluator")
    assert bundle["registry_id"] == "compliance/tos_evaluator"


def test_flat_skill_skips_identity_validation(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "my_flat_skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: different_from_path\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class FlatSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SkillwareIdentityWarning)
        bundle = SkillLoader.load_skill("my_flat_skill")
    assert bundle["registry_id"] is None


def test_registry_layout_mismatch_warns(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "finance" / "bad_manifest"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: finance/wrong_name\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class BadManifestSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    with pytest.warns(SkillwareIdentityWarning, match="does not match registry path"):
        bundle = SkillLoader.load_skill("finance/bad_manifest")
    assert bundle["registry_id"] == "finance/bad_manifest"


def test_registry_layout_missing_name_warns(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "office" / "no_name"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "version: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class NoNameSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    with pytest.warns(SkillwareIdentityWarning, match="missing 'name'"):
        bundle = SkillLoader.load_skill("office/no_name")
    assert bundle["registry_id"] == "office/no_name"


def test_env_root_registry_layout_validates(tmp_path, monkeypatch):
    root = tmp_path / "custom_skills"
    skill_dir = root / "monitoring" / "env_registry_skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: monitoring/env_registry_skill\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class EnvRegistrySkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(SKILLWARE_SKILL_PATH_ENV, str(root))
    monkeypatch.chdir(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SkillwareIdentityWarning)
        bundle = SkillLoader.load_skill("monitoring/env_registry_skill")
    assert bundle["registry_id"] == "monitoring/env_registry_skill"


def test_resolve_skill_from_project_skills_dir(tmp_path, monkeypatch):
    skill_dir = tmp_path / "skills" / "local_skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: local_skill\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class LocalSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    bundle = SkillLoader.load_skill("local_skill")
    assert bundle["manifest"]["name"] == "local_skill"
    assert bundle["registry_id"] is None


def test_resolve_skill_from_env_path(tmp_path, monkeypatch):
    root = tmp_path / "custom_skills"
    skill_dir = root / "env_skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: env_skill\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class EnvSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(SKILLWARE_SKILL_PATH_ENV, str(root))
    monkeypatch.chdir(tmp_path)
    bundle = SkillLoader.load_skill("env_skill")
    assert bundle["manifest"]["name"] == "env_skill"
    assert bundle["registry_id"] is None


def test_resolve_skill_prefers_env_over_cwd_legacy(tmp_path, monkeypatch):
    """Legacy mode (no YAML config): SKILLWARE_SKILL_PATH wins over cwd ./skills/."""
    env_root = tmp_path / "env_root"
    env_skill = env_root / "shared_id"
    env_skill.mkdir(parents=True)
    (env_skill / "manifest.yaml").write_text(
        "name: from_env\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (env_skill / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class EnvSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {'source': 'env'}\n",
        encoding="utf-8",
    )

    cwd_skill = tmp_path / "skills" / "shared_id"
    cwd_skill.mkdir(parents=True)
    (cwd_skill / "manifest.yaml").write_text(
        "name: from_cwd\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (cwd_skill / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class CwdSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {'source': 'cwd'}\n",
        encoding="utf-8",
    )

    monkeypatch.setenv(SKILLWARE_SKILL_PATH_ENV, str(env_root))
    monkeypatch.chdir(tmp_path)
    bundle = SkillLoader.load_skill("shared_id")
    assert bundle["manifest"]["name"] == "from_env"


def test_resolve_skill_prefers_cwd_over_env_in_configured_mode(tmp_path, monkeypatch):
    """Configured mode (#246 default order): project ./skills/ wins over env path."""
    from skillware.core.config import PROJECT_CONFIG_FILENAME, clear_config_cache

    env_root = tmp_path / "env_root"
    env_skill = env_root / "shared_id"
    env_skill.mkdir(parents=True)
    (env_skill / "manifest.yaml").write_text(
        "name: from_env\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (env_skill / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class EnvSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {'source': 'env'}\n",
        encoding="utf-8",
    )

    project_dir = tmp_path / "repo"
    cwd_skill = project_dir / "skills" / "shared_id"
    cwd_skill.mkdir(parents=True)
    (cwd_skill / "manifest.yaml").write_text(
        "name: from_cwd\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (cwd_skill / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class CwdSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {'source': 'cwd'}\n",
        encoding="utf-8",
    )
    (project_dir / PROJECT_CONFIG_FILENAME).write_text(
        "paths:\n  project: auto\n",
        encoding="utf-8",
    )

    monkeypatch.setenv(SKILLWARE_SKILL_PATH_ENV, str(env_root))
    monkeypatch.chdir(project_dir)
    clear_config_cache()
    bundle = SkillLoader.load_skill("shared_id")
    assert bundle["manifest"]["name"] == "from_cwd"


def test_wheel_includes_skill_manifest(tmp_path):
    wheel_dir = tmp_path / "wheels"
    wheel_dir.mkdir()

    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            str(REPO_ROOT),
            "--no-deps",
            "-w",
            str(wheel_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    wheels = list(wheel_dir.glob("skillware-*.whl"))
    assert len(wheels) == 1
    wheel_path = wheels[0]

    with zipfile.ZipFile(wheel_path) as archive:
        names = archive.namelist()
        assert any(
            n.endswith("skills/compliance/tos_evaluator/manifest.yaml") for n in names
        )
        assert any(
            n.endswith("skills/office/pdf_form_filler/manifest.yaml") for n in names
        )


def test_to_ollama_prompt():
    sample_bundle = {
        "manifest": {
            "name": "test_ollama_skill",
            "description": "A very useful test skill.",
            "parameters": {
                "type": "object",
                "properties": {
                    "arg1": {"type": "string", "description": "The first arg"}
                },
                "required": ["arg1"],
            },
        }
    }

    prompt = SkillLoader.to_ollama_prompt(sample_bundle)
    assert "### Tool: `test_ollama_skill`" in prompt
    assert "**Description:** A very useful test skill." in prompt
    assert "- `arg1` (string): The first arg [Required]" in prompt


def test_to_gemini_tool():
    sample_bundle = {
        "manifest": {
            "name": "finance/wallet_screening",
            "parameters": {
                "type": "object",
                "properties": {"param1": {"type": "string"}},
            },
        }
    }
    tool = SkillLoader.to_gemini_tool(sample_bundle)
    decl = tool.function_declarations[0]
    assert decl.name == "finance_wallet_screening"
    assert type(tool).__name__ == "Tool"
    # Gemini requires UPPERCASE types for Protobufs
    assert decl.parameters.type.name == "OBJECT"
    assert decl.parameters.properties["param1"].type.name == "STRING"

    # Array items must also be recursively uppercased
    array_bundle = {
        "manifest": {
            "name": "office/pdf_form_filler",
            "parameters": {
                "type": "object",
                "properties": {
                    "skip_fields": {"type": "array", "items": {"type": "string"}}
                },
            },
        }
    }
    arr_decl = SkillLoader.to_gemini_tool(array_bundle).function_declarations[0]
    assert arr_decl.parameters.properties["skip_fields"].type.name == "ARRAY"
    assert arr_decl.parameters.properties["skip_fields"].items.type.name == "STRING"


def test_adapters_normalize_empty_parameters():
    empty_bundle = {"manifest": {"name": "office/ping", "description": "No-arg skill"}}
    assert SkillLoader.to_claude_tool(empty_bundle)["input_schema"] == {
        "type": "object",
        "properties": {},
    }
    assert SkillLoader.to_openai_tool(empty_bundle)["function"]["parameters"] == {
        "type": "object",
        "properties": {},
    }
    assert SkillLoader.to_deepseek_tool(empty_bundle)["function"]["parameters"] == {
        "type": "object",
        "properties": {},
    }
    assert SkillLoader.to_bedrock_tool(empty_bundle)["toolSpec"]["inputSchema"][
        "json"
    ] == {"type": "object", "properties": {}}
    gem_decl = SkillLoader.to_gemini_tool(empty_bundle).function_declarations[0]
    assert gem_decl.parameters.type.name == "OBJECT"


def test_sanitize_gemini_tool_name():
    assert (
        SkillLoader._sanitize_gemini_tool_name("compliance/tos_evaluator")
        == "compliance_tos_evaluator"
    )
    assert (
        SkillLoader._sanitize_gemini_tool_name("wallet_screening") == "wallet_screening"
    )
    assert SkillLoader._sanitize_gemini_tool_name("") == "unknown_tool"
    assert SkillLoader._sanitize_gemini_tool_name("a" * 80).startswith("a")
    assert len(SkillLoader._sanitize_gemini_tool_name("a" * 80)) == 64


def test_to_claude_tool():
    sample_bundle = {
        "manifest": {
            "name": "test_claude_skill",
            "description": "desc",
            "parameters": {
                "type": "object",
                "properties": {"arg_claude": {"type": "string"}},
            },
        }
    }
    tool = SkillLoader.to_claude_tool(sample_bundle)
    assert tool["name"] == "test_claude_skill"
    assert tool["input_schema"]["type"] == "object"

    registry_bundle = {
        "manifest": {
            "name": "optimization/prompt_compressor",
            "description": "desc",
            "parameters": {"type": "object", "properties": {}},
        }
    }
    assert (
        SkillLoader.to_claude_tool(registry_bundle)["name"]
        == "optimization_prompt_compressor"
    )


def test_sanitize_openai_tool_name():
    assert (
        SkillLoader._sanitize_openai_tool_name("compliance/tos_evaluator")
        == "compliance_tos_evaluator"
    )
    assert (
        SkillLoader._sanitize_openai_tool_name("wallet_screening") == "wallet_screening"
    )
    assert SkillLoader._sanitize_openai_tool_name("") == "unknown_tool"
    assert SkillLoader._sanitize_openai_tool_name("a" * 80).startswith("a")
    assert len(SkillLoader._sanitize_openai_tool_name("a" * 80)) == 64


def test_to_openai_tool():
    sample_bundle = {
        "manifest": {
            "name": "compliance/tos_evaluator",
            "description": "Evaluate site policy.",
            "parameters": {
                "type": "object",
                "properties": {"target_url": {"type": "string", "description": "URL"}},
                "required": ["target_url"],
            },
        }
    }
    tool = SkillLoader.to_openai_tool(sample_bundle)
    assert tool["type"] == "function"
    assert tool["function"]["name"] == "compliance_tos_evaluator"
    assert tool["function"]["description"] == "Evaluate site policy."
    assert tool["function"]["parameters"]["type"] == "object"
    assert "target_url" in tool["function"]["parameters"]["properties"]


def test_sanitize_deepseek_tool_name():
    assert (
        SkillLoader._sanitize_deepseek_tool_name("compliance/tos_evaluator")
        == "compliance_tos_evaluator"
    )


def test_to_deepseek_tool():
    sample_bundle = {
        "manifest": {
            "name": "compliance/tos_evaluator",
            "description": "Evaluate site policy.",
            "parameters": {
                "type": "object",
                "properties": {"target_url": {"type": "string", "description": "URL"}},
                "required": ["target_url"],
            },
        }
    }
    tool = SkillLoader.to_deepseek_tool(sample_bundle)
    assert tool["type"] == "function"
    assert tool["function"]["name"] == "compliance_tos_evaluator"


def test_sanitize_bedrock_tool_name():
    assert (
        SkillLoader._sanitize_bedrock_tool_name("compliance/tos_evaluator")
        == "compliance_tos_evaluator"
    )
    assert SkillLoader._sanitize_bedrock_tool_name("") == "unknown_tool"


def test_to_bedrock_tool():
    sample_bundle = {
        "manifest": {
            "name": "compliance/tos_evaluator",
            "description": "Evaluate site policy.",
            "parameters": {
                "type": "object",
                "properties": {"target_url": {"type": "string", "description": "URL"}},
                "required": ["target_url"],
            },
        }
    }
    tool = SkillLoader.to_bedrock_tool(sample_bundle)
    spec = tool["toolSpec"]
    assert spec["name"] == "compliance_tos_evaluator"
    assert spec["description"] == "Evaluate site policy."
    assert spec["inputSchema"]["json"]["type"] == "object"
    assert "target_url" in spec["inputSchema"]["json"]["properties"]


def test_bedrock_tool_name_matches_openai_sanitization():
    sample_bundle = {
        "manifest": {
            "name": "finance/wallet_screening",
            "description": "Screen wallets.",
            "parameters": {"type": "object", "properties": {}},
        }
    }
    openai_name = SkillLoader.to_openai_tool(sample_bundle)["function"]["name"]
    bedrock_name = SkillLoader.to_bedrock_tool(sample_bundle)["toolSpec"]["name"]
    assert bedrock_name == openai_name == "finance_wallet_screening"


def test_load_skill_normalizes_manifest_v2():
    bundle = SkillLoader.load_skill("optimization/prompt_compressor")
    manifest = bundle["manifest"]
    assert "shape" in manifest
    assert "tier" in manifest
    assert "target" in manifest
    assert "tags" in manifest
    assert manifest["shape"] in ("atomic", "workflow", "middleware", "stream")
    assert manifest["tier"] in ("core", "cloud", "enterprise")
    assert isinstance(manifest["target"], list)
    assert isinstance(manifest["tags"], list)

    # BaseSkill instance properties
    skill_instance = bundle["class"]()
    assert skill_instance.shape == manifest["shape"]
    assert skill_instance.tier == manifest["tier"]
    assert skill_instance.target == manifest["target"]
    assert skill_instance.tags == manifest["tags"]


def test_load_skill_legacy_manifest_fallbacks(tmp_path):
    skill_dir = tmp_path / "legacy_skill"
    skill_dir.mkdir()
    (skill_dir / "manifest.yaml").write_text(
        "name: legacy_skill\nversion: 0.1.0\ndescription: A legacy skill without v2 fields.\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class LegacySkill(BaseSkill):\n"
        "    @property\n"
        "    def manifest(self):\n"
        "        return {'name': 'legacy_skill'}\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    bundle = SkillLoader.load_skill(str(skill_dir))
    manifest = bundle["manifest"]
    assert manifest["shape"] == "atomic"
    assert manifest["tier"] == "core"
    assert manifest["target"] == ["software"]
    assert manifest["tags"] == []

    inst = bundle["class"]()
    assert inst.shape == "atomic"
    assert inst.tier == "core"
    assert inst.target == ["software"]
    assert inst.tags == []


def test_load_skill_emits_deprecation_warning(tmp_path, monkeypatch):
    """Loading a skill with deprecated: true emits SkillwareDeprecationWarning."""
    from skillware.core.loader import SkillwareDeprecationWarning

    skill_dir = tmp_path / "skills" / "demo" / "legacy"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: demo/legacy\nversion: 0.1.0\ndeprecated: true\n"
        "deprecation_notice: Scheduled for removal in v0.7.0.\n"
        "description: test\nparameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class LegacySkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {'status': 'ok'}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    with pytest.warns(
        SkillwareDeprecationWarning, match="Scheduled for removal in v0.7.0"
    ):
        bundle = SkillLoader.load_skill("demo/legacy")
    assert bundle["manifest"]["deprecated"] is True


def test_tool_name_public_helper():
    bundle = {
        "manifest": {"name": "office/pdf_form_filler"},
        "registry_id": "office/pdf_form_filler",
    }
    assert SkillLoader.tool_name(bundle) == "office_pdf_form_filler"
    assert (
        SkillLoader.tool_name({"name": "office/pdf_form_filler"})
        == "office_pdf_form_filler"
    )
    assert SkillLoader.tool_name("office/pdf_form_filler") == "office_pdf_form_filler"
    assert SkillLoader.tool_name("office_pdf_form_filler") == "office_pdf_form_filler"
    assert (
        SkillLoader.tool_name({"manifest": {}, "registry_id": "defi/evm_reader"})
        == "defi_evm_reader"
    )
    assert SkillLoader.tool_name("") == "unknown_tool"
    assert SkillLoader.tool_name(None) == "unknown_tool"
    assert SkillLoader.tool_name({"manifest": None}) == "unknown_tool"
    assert len(SkillLoader.tool_name("x" * 100)) == 64


def test_to_openai_responses_tool():
    bundle = {
        "manifest": {
            "name": "compliance/tos_evaluator",
            "description": "Evaluate site policy.",
            "parameters": {
                "type": "object",
                "properties": {"target_url": {"type": "string"}},
                "required": ["target_url"],
            },
        }
    }
    tool = SkillLoader.to_openai_responses_tool(bundle)
    assert tool == {
        "type": "function",
        "name": "compliance_tos_evaluator",
        "description": "Evaluate site policy.",
        "parameters": {
            "type": "object",
            "properties": {"target_url": {"type": "string"}},
            "required": ["target_url"],
        },
    }
    strict_tool = SkillLoader.to_openai_responses_tool(bundle, strict=True)
    assert strict_tool["strict"] is True

    empty_tool = SkillLoader.to_openai_responses_tool(
        {"manifest": {"name": "office/ping"}}
    )
    assert empty_tool["parameters"] == {"type": "object", "properties": {}}


def test_to_mcp_tool():
    bundle = {
        "manifest": {
            "name": "defi/evm_reader",
            "description": "Read EVM state.",
            "parameters": {
                "type": "object",
                "properties": {"chain": {"type": "string"}},
                "required": ["chain"],
            },
        }
    }
    tool = SkillLoader.to_mcp_tool(bundle)
    assert tool == {
        "name": "defi_evm_reader",
        "description": "Read EVM state.",
        "inputSchema": {
            "type": "object",
            "properties": {"chain": {"type": "string"}},
            "required": ["chain"],
        },
    }
    empty_tool = SkillLoader.to_mcp_tool({"manifest": {"name": "office/ping"}})
    assert empty_tool["inputSchema"] == {"type": "object", "properties": {}}


def test_to_prompt_and_ollama_alias():
    bundle = {
        "manifest": {
            "name": "demo/echo",
            "description": "Echo text.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string", "description": "Input"}},
                "required": ["text"],
            },
        }
    }
    assert SkillLoader.to_prompt(bundle) == SkillLoader.to_ollama_prompt(bundle)
    # Null / empty parameters should not raise
    minimal = SkillLoader.to_prompt(
        {"manifest": {"name": "demo/empty", "parameters": {"properties": None}}}
    )
    assert "### Tool: `demo/empty`" in minimal
    assert "- None" in minimal


def test_to_tool_dispatcher_all_providers():
    bundle = {
        "manifest": {
            "name": "optimization/prompt_rewriter",
            "description": "Compress prompts.",
            "parameters": {
                "type": "object",
                "properties": {"raw_text": {"type": "string"}},
                "required": ["raw_text"],
            },
        }
    }
    assert SkillLoader.to_tool(bundle, "openai") == SkillLoader.to_openai_tool(bundle)
    assert SkillLoader.to_tool(bundle, "ollama") == SkillLoader.to_openai_tool(bundle)
    assert SkillLoader.to_tool(bundle, " OLLAMA ") == SkillLoader.to_openai_tool(bundle)
    assert SkillLoader.to_tool(
        bundle, "openai_responses"
    ) == SkillLoader.to_openai_responses_tool(bundle)
    assert SkillLoader.to_tool(
        bundle, "openai_responses", strict=True
    ) == SkillLoader.to_openai_responses_tool(bundle, strict=True)
    assert SkillLoader.to_tool(bundle, "claude") == SkillLoader.to_claude_tool(bundle)
    assert SkillLoader.to_tool(bundle, "deepseek") == SkillLoader.to_deepseek_tool(
        bundle
    )
    assert SkillLoader.to_tool(bundle, "bedrock") == SkillLoader.to_bedrock_tool(bundle)
    assert SkillLoader.to_tool(bundle, "mcp") == SkillLoader.to_mcp_tool(bundle)

    with pytest.raises(ValueError, match="openai_responses.*ollama, or mcp"):
        SkillLoader.to_tool(bundle, "unknown_provider")
    with pytest.raises(ValueError, match="Unknown provider"):
        SkillLoader.to_tool(bundle, "")

    pytest.importorskip("google.genai")
    gem = SkillLoader.to_tool(bundle, "gemini")
    assert gem.function_declarations[0].name == "optimization_prompt_rewriter"


def test_to_gemini_tool_handles_union_types_oneof_and_non_string_enums():
    pytest.importorskip("google.genai")
    bundle = {
        "manifest": {
            "name": "demo/complex_schema",
            "description": "Complex JSON schema edge cases.",
            "parameters": {
                "type": "object",
                "properties": {
                    "lines": {
                        "type": ["string", "array"],
                        "items": {"type": "string"},
                        "description": "String or lines.",
                    },
                    "optional_tag": {
                        "type": ["string", "null"],
                        "description": "Nullable tag.",
                    },
                    "reading_frame": {
                        "type": "integer",
                        "enum": [0, 1, 2],
                        "description": "Frame offset.",
                    },
                    "choice": {
                        "oneOf": [
                            {"type": "string"},
                            {"type": "integer"},
                        ]
                    },
                },
            },
        }
    }
    decl = SkillLoader.to_gemini_tool(bundle).function_declarations[0]
    props = decl.parameters.properties
    assert len(props["lines"].any_of) == 2
    assert {b.type.name for b in props["lines"].any_of} == {"STRING", "ARRAY"}
    assert props["optional_tag"].type.name == "STRING"
    assert props["optional_tag"].nullable is True
    assert props["reading_frame"].type.name == "INTEGER"
    assert props["reading_frame"].minimum == 0
    assert props["reading_frame"].maximum == 2
    assert "0, 1, 2" in (props["reading_frame"].description or "")
    assert len(props["choice"].any_of) == 2


def test_adapters_do_not_mutate_manifest():
    import copy

    bundle = {
        "manifest": {
            "name": "demo/immutable",
            "description": "Immutability check.",
            "parameters": {
                "type": "object",
                "properties": {
                    "nested": {
                        "type": "object",
                        "properties": {"flag": {"type": "boolean"}},
                    }
                },
            },
        }
    }
    snapshot = copy.deepcopy(bundle["manifest"])
    for provider in (
        "openai",
        "openai_responses",
        "claude",
        "deepseek",
        "bedrock",
        "ollama",
        "mcp",
    ):
        out = SkillLoader.to_tool(bundle, provider)
        if provider in ("openai", "deepseek", "ollama"):
            out["function"]["parameters"]["properties"]["injected"] = {"type": "string"}
        elif provider == "openai_responses":
            out["parameters"]["properties"]["injected"] = {"type": "string"}
        elif provider in ("claude", "mcp"):
            out["input_schema" if provider == "claude" else "inputSchema"][
                "properties"
            ]["injected"] = {"type": "string"}
        elif provider == "bedrock":
            out["toolSpec"]["inputSchema"]["json"]["properties"]["injected"] = {
                "type": "string"
            }
        assert bundle["manifest"] == snapshot


_BUNDLED_SKILL_IDS = sorted(
    f"{p.parent.parent.name}/{p.parent.name}"
    for p in (Path(__file__).resolve().parent.parent / "skills").glob(
        "*/*/manifest.yaml"
    )
)
_TOOL_NAME_RE = __import__("re").compile(r"^[a-zA-Z0-9_-]{1,64}$")


@pytest.mark.parametrize("skill_id", _BUNDLED_SKILL_IDS)
@pytest.mark.parametrize(
    "adapter",
    [
        "openai",
        "openai_responses",
        "claude",
        "gemini",
        "deepseek",
        "bedrock",
        "ollama",
        "mcp",
        "prompt",
    ],
)
def test_full_registry_adapter_contract_matrix(skill_id: str, adapter: str):
    """Every bundled skill must convert cleanly across every adapter without mutation."""
    import copy
    import json
    import warnings

    if adapter == "gemini":
        pytest.importorskip("google.genai")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        bundle = SkillLoader.load_skill(
            skill_id, check_requirements=False, execute_module=False
        )

    manifest_before = copy.deepcopy(bundle["manifest"])
    expected_name = SkillLoader.tool_name(bundle)
    assert _TOOL_NAME_RE.match(expected_name)

    if adapter == "prompt":
        text = SkillLoader.to_prompt(bundle)
        assert isinstance(text, str) and text.strip()
        assert text == SkillLoader.to_ollama_prompt(bundle)
    elif adapter == "gemini":
        tool = SkillLoader.to_tool(bundle, "gemini")
        decl = tool.function_declarations[0]
        assert decl.name == expected_name
        assert _TOOL_NAME_RE.match(decl.name)
        assert decl.parameters.type.name == "OBJECT"
    else:
        tool = SkillLoader.to_tool(bundle, adapter)
        serialized = json.dumps(tool)
        assert serialized
        if adapter in ("openai", "deepseek", "ollama"):
            assert tool["type"] == "function"
            name = tool["function"]["name"]
            params = tool["function"]["parameters"]
        elif adapter == "openai_responses":
            assert tool["type"] == "function"
            name = tool["name"]
            params = tool["parameters"]
        elif adapter == "claude":
            name = tool["name"]
            params = tool["input_schema"]
        elif adapter == "bedrock":
            name = tool["toolSpec"]["name"]
            params = tool["toolSpec"]["inputSchema"]["json"]
        elif adapter == "mcp":
            name = tool["name"]
            params = tool["inputSchema"]
        else:
            pytest.fail(f"Unhandled adapter {adapter!r}")
        assert name == expected_name
        assert _TOOL_NAME_RE.match(name)
        assert params.get("type") == "object"
        assert isinstance(params.get("properties"), dict)

    # Second call must produce identical manifest (zero mutation)
    assert bundle["manifest"] == manifest_before


# --- Stateless prompt-caching primitives & canonical schema determinism (#506) ---


def test_to_claude_tool_cache_opt_in_and_fail_closed():
    bundle = {
        "manifest": {
            "name": "office/pdf_form_filler",
            "description": "Fill PDF forms.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
            },
        }
    }

    plain = SkillLoader.to_claude_tool(bundle)
    assert "cache_control" not in plain

    cached = SkillLoader.to_claude_tool(bundle, cache=True)
    assert cached["cache_control"] == {"type": "ephemeral"}

    cached_1h = SkillLoader.to_claude_tool(bundle, cache=True, cache_ttl=" 1h ")
    assert cached_1h["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    # Mutating returned cache_control must not affect subsequent calls
    cached["cache_control"]["ttl"] = "999h"
    assert SkillLoader.to_claude_tool(bundle, cache=True)["cache_control"] == {
        "type": "ephemeral"
    }

    # Fail closed when cache_ttl is passed without cache=True or is empty
    with pytest.raises(ValueError, match="cache_ttl requires cache=True"):
        SkillLoader.to_claude_tool(bundle, cache=False, cache_ttl="1h")
    with pytest.raises(ValueError, match="non-empty string"):
        SkillLoader.to_claude_tool(bundle, cache=True, cache_ttl="   ")


def test_to_claude_system_and_to_bedrock_system():
    bundle = {
        "manifest": {"name": "demo/sys"},
        "instructions": "Follow safety gates strictly.",
    }

    claude_plain = SkillLoader.to_claude_system(bundle, system="You are a host.")
    assert claude_plain == [
        {
            "type": "text",
            "text": "You are a host.\n\nFollow safety gates strictly.",
        }
    ]
    claude_cached = SkillLoader.to_claude_system(
        bundle, system="You are a host.", cache=True, cache_ttl="1h"
    )
    assert claude_cached == [
        {
            "type": "text",
            "text": "You are a host.\n\nFollow safety gates strictly.",
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        }
    ]

    bedrock_plain = SkillLoader.to_bedrock_system(bundle, system="You are a host.")
    assert bedrock_plain == [
        {"text": "You are a host.\n\nFollow safety gates strictly."}
    ]
    bedrock_cached = SkillLoader.to_bedrock_system(
        bundle, system="You are a host.", cache=True
    )
    # Default Bedrock cachePoint omits 'ttl' for Amazon Nova compatibility
    assert bedrock_cached == [
        {"text": "You are a host.\n\nFollow safety gates strictly."},
        {"cachePoint": {"type": "default"}},
    ]
    bedrock_cached_1h = SkillLoader.to_bedrock_system(
        bundle, system="You are a host.", cache=True, cache_ttl="1h"
    )
    assert bedrock_cached_1h[-1] == {"cachePoint": {"type": "default", "ttl": "1h"}}

    # Empty text yields empty list
    assert SkillLoader.to_claude_system({"instructions": ""}, cache=True) == []
    assert SkillLoader.to_bedrock_system({"instructions": ""}, cache=True) == []

    # Fail-closed validation
    with pytest.raises(ValueError, match="cache_ttl requires cache=True"):
        SkillLoader.to_claude_system(bundle, cache=False, cache_ttl="5m")
    with pytest.raises(ValueError, match="cache_ttl requires cache=True"):
        SkillLoader.to_bedrock_system(bundle, cache=False, cache_ttl="5m")


def test_to_tool_cache_uniform_across_all_providers():
    bundle = {
        "manifest": {
            "name": "demo/cache_uniform",
            "description": "Test cache passthrough.",
            "parameters": {
                "type": "object",
                "properties": {"x": {"type": "string"}},
            },
        }
    }
    for provider in (
        "claude",
        "openai",
        "openai_responses",
        "deepseek",
        "bedrock",
        "ollama",
        "mcp",
    ):
        tool = SkillLoader.to_tool(bundle, provider, cache=True)
        if provider == "claude":
            assert tool["cache_control"] == {"type": "ephemeral"}
        else:
            assert "cache_control" not in tool

        with pytest.raises(ValueError, match="cache_ttl requires cache=True"):
            SkillLoader.to_tool(bundle, provider, cache=False, cache_ttl="1h")


def test_canonical_schema_key_order_is_insertion_order_independent():
    import json

    bundle_a = {
        "manifest": {
            "name": "demo/canon",
            "description": "Canonical schema check.",
            "parameters": {
                "type": "object",
                "required": ["b", "a"],
                "properties": {
                    "z_field": {
                        "description": "last",
                        "type": "string",
                        "enum": ["second", "first"],
                    },
                    "a_field": {
                        "type": "object",
                        "properties": {
                            "k2": {"type": "integer"},
                            "k1": {"type": "boolean"},
                        },
                    },
                },
            },
        }
    }
    bundle_b = {
        "manifest": {
            "name": "demo/canon",
            "description": "Canonical schema check.",
            "parameters": {
                "properties": {
                    "a_field": {
                        "properties": {
                            "k1": {"type": "boolean"},
                            "k2": {"type": "integer"},
                        },
                        "type": "object",
                    },
                    "z_field": {
                        "enum": ["second", "first"],
                        "type": "string",
                        "description": "last",
                    },
                },
                "required": ["b", "a"],
                "type": "object",
            },
        }
    }

    for provider in (
        "claude",
        "openai",
        "openai_responses",
        "deepseek",
        "bedrock",
        "ollama",
        "mcp",
    ):
        assert json.dumps(SkillLoader.to_tool(bundle_a, provider)) == json.dumps(
            SkillLoader.to_tool(bundle_b, provider)
        )
    assert json.dumps(
        SkillLoader._gemini_function_declaration_dict(bundle_a)
    ) == json.dumps(SkillLoader._gemini_function_declaration_dict(bundle_b))
    assert SkillLoader.to_prompt(bundle_a) == SkillLoader.to_prompt(bundle_b)
    # Enum list order must be preserved (only dict keys are sorted)
    out = SkillLoader.to_openai_tool(bundle_a)
    assert out["function"]["parameters"]["properties"]["z_field"]["enum"] == [
        "second",
        "first",
    ]
