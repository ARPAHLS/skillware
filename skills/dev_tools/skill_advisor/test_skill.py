# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""Tests for dev_tools/skill_advisor."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict

import pytest
import yaml

from skillware import SkillContext, verify_audit_log
from skillware.core.loader import SkillLoader
from skillware.core.secrets import CallableSecretProvider, MappingSecretProvider

SKILL_ID = "dev_tools/skill_advisor"


def _write_synthetic_skill(
    root: Path,
    category: str,
    name: str,
    manifest: Dict[str, Any],
    instructions: str = "# Synthetic Skill\n",
) -> Path:
    skill_dir = root / category / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
    )
    (skill_dir / "instructions.md").write_text(instructions, encoding="utf-8")
    (skill_dir / "skill.py").write_text(
        "# SPDX-License-Identifier: MIT\n"
        "from skillware.core.base_skill import BaseSkill\n"
        "class DummySkill(BaseSkill):\n"
        "    @property\n"
        "    def manifest(self):\n"
        "        return {}\n"
        "    def execute(self, params):\n"
        "        return {'status': 'ok'}\n",
        encoding="utf-8",
    )
    return skill_dir


@pytest.fixture(scope="module")
def advisor_bundle() -> Dict[str, Any]:
    return SkillLoader.load_skill(SKILL_ID)


@pytest.fixture(scope="module")
def advisor(advisor_bundle: Dict[str, Any]) -> Any:
    return advisor_bundle["class"]()


# ------------------------------------------------------------------
# Bundle metadata & adapters
# ------------------------------------------------------------------


def test_bundle_metadata_and_card_parity(advisor_bundle: Dict[str, Any]) -> None:
    manifest = advisor_bundle["manifest"]
    assert manifest["name"] == SKILL_ID
    assert manifest["version"] == "0.1.0"
    assert manifest["tier"] == "core"
    assert manifest["shape"] == "atomic"
    assert manifest["target"] == ["software"]
    assert "routing" in manifest["tags"]
    assert "tool_rag" in manifest["tags"]
    assert manifest["requirements"] == []

    card = advisor_bundle["card"]
    assert card["issuer"] == manifest["issuer"]


@pytest.mark.parametrize(
    "provider",
    [
        "openai",
        "openai_responses",
        "claude",
        "gemini",
        "deepseek",
        "bedrock",
        "ollama",
        "mcp",
    ],
)
def test_all_nine_adapters_succeed(
    advisor_bundle: Dict[str, Any], provider: str
) -> None:
    tool = SkillLoader.to_tool(advisor_bundle, provider)
    assert tool is not None


def test_prompt_adapter_succeeds(advisor_bundle: Dict[str, Any]) -> None:
    prompt_text = SkillLoader.to_prompt(advisor_bundle)
    assert isinstance(prompt_text, str)
    assert "dev_tools/skill_advisor" in prompt_text


# ------------------------------------------------------------------
# Action: recommend
# ------------------------------------------------------------------


def test_recommend_default_action_and_ranking(advisor: Any) -> None:
    result = advisor.execute({"intent": "detect prompt injection attacks"})
    assert result["status"] == "ready"
    assert result["action"] == "recommend"
    assert result["abstained"] is False
    assert result["total_matches"] >= 1
    top = result["matches"][0]
    assert top["skill_id"] == "security/prompt_injection_firewall"
    assert top["tool_name"] == "security_prompt_injection_firewall"
    assert top["confidence_pct"] >= 70
    assert top["is_ready"] is True
    assert top["readiness"] == "ready"
    assert "security/prompt_injection_firewall" in result["recommended_context_skills"]
    assert (
        result["skill_context_spec"]["skills"] == result["recommended_context_skills"]
    )
    assert result["agent_hint"]


def test_recommend_excludes_self_recursion(advisor: Any) -> None:
    queries = [
        "dev_tools/skill_advisor",
        "skill advisor tool_rag matcher discovery router",
        "recommend skills and inspect_skill list_categories service_health",
    ]
    for query in queries:
        result = advisor.execute(
            {"action": "recommend", "intent": query, "top_k": 20, "min_confidence": 0}
        )
        assert result["status"] == "ready"
        returned_ids = [m["skill_id"] for m in result["matches"]]
        assert SKILL_ID not in returned_ids


def test_recommend_abstains_below_confidence_threshold(advisor: Any) -> None:
    result = advisor.execute(
        {
            "action": "recommend",
            "intent": "zxqjvkwp non_existent_quantum_teleporter_999",
        }
    )
    assert result["status"] == "ready"
    assert result["abstained"] is True
    assert result["total_matches"] == 0
    assert result["matches"] == []
    assert result["recommended_context_skills"] == []
    assert "clarify" in result["agent_hint"].lower()


def test_recommend_taxonomy_filters(advisor: Any) -> None:
    res = advisor.execute(
        {
            "action": "recommend",
            "intent": "resolve github issue pull request",
            "shape": "workflow",
            "category": "dev_tools",
            "top_k": 5,
        }
    )
    assert res["status"] == "ready"
    assert res["total_matches"] >= 1
    assert all(m["shape"] == "workflow" for m in res["matches"])
    assert all(m["category"] == "dev_tools" for m in res["matches"])
    assert res["matches"][0]["skill_id"] == "dev_tools/issue_resolver"
    assert res["skill_context_spec"]["requires_operator_confirmation"] is True


# ------------------------------------------------------------------
# Zero secret leakage & synthetic registry scenarios
# ------------------------------------------------------------------


def test_zero_secret_leakage_across_all_actions(
    advisor_bundle: Dict[str, Any], tmp_path: Path
) -> None:
    sentinel = "SUPER_SECRET_TOKEN_VALUE_DO_NOT_LEAK_778899"
    _write_synthetic_skill(
        tmp_path,
        "finance",
        "secret_ledger",
        {
            "name": "finance/secret_ledger",
            "version": "0.1.0",
            "description": "Queries private treasury ledger balances.",
            "tier": "core",
            "shape": "atomic",
            "target": ["software"],
            "tags": ["finance", "treasury", "ledger"],
            "env_vars": {
                "TREASURY_API_KEY": {
                    "description": "Configured secret key.",
                    "required": True,
                },
                "TREASURY_MISSING_SECRET": {
                    "description": "Unconfigured secret key.",
                    "required": True,
                },
            },
        },
    )

    provider = MappingSecretProvider({"TREASURY_API_KEY": sentinel})
    skill_cls = advisor_bundle["class"]
    custom_advisor = skill_cls(roots=[tmp_path], secret_provider=provider)

    payloads = [
        custom_advisor.execute({"action": "recommend", "intent": "treasury ledger"}),
        custom_advisor.execute({"action": "plan_chain", "intent": "treasury ledger"}),
        custom_advisor.execute(
            {"action": "inspect_skill", "skill_id": "finance/secret_ledger"}
        ),
        custom_advisor.execute({"action": "list_categories"}),
        custom_advisor.execute({"action": "service_health"}),
    ]

    for payload in payloads:
        serialized = json.dumps(payload)
        assert sentinel not in serialized

    rec = payloads[0]
    assert rec["matches"][0]["readiness"] == "missing_env"
    assert rec["matches"][0]["missing_env"] == ["TREASURY_MISSING_SECRET"]
    assert "TREASURY_API_KEY" not in rec["matches"][0]["missing_env"]


def test_hardware_bioware_deprecated_and_missing_packages(
    advisor_bundle: Dict[str, Any], tmp_path: Path
) -> None:
    _write_synthetic_skill(
        tmp_path,
        "robotics",
        "arm_controller",
        {
            "name": "robotics/arm_controller",
            "version": "0.2.0",
            "description": "Controls a 6-DOF industrial robotic arm actuator.",
            "tier": "enterprise",
            "shape": "workflow",
            "target": ["software", "hardware"],
            "tags": ["robotics", "actuator", "arm"],
            "requirements": ["nonexistent_robotics_pkg_xyz_999"],
        },
    )
    _write_synthetic_skill(
        tmp_path,
        "robotics",
        "legacy_arm",
        {
            "name": "robotics/legacy_arm",
            "version": "0.1.0",
            "deprecated": "Replaced by robotics/arm_controller.",
            "description": "Legacy robotic arm actuator controller.",
            "tier": "core",
            "shape": "atomic",
            "target": ["hardware"],
            "tags": ["robotics", "arm"],
        },
    )
    _write_synthetic_skill(
        tmp_path,
        "bio",
        "lab_pipette",
        {
            "name": "bio/lab_pipette",
            "version": "0.1.0",
            "description": "Dispenses biological reagent volumes on wet-lab deck.",
            "tier": "enterprise",
            "shape": "atomic",
            "target": ["bioware"],
            "tags": ["wetlab", "pipette", "reagent"],
            "env_vars": {
                "LAB_DECK_TOKEN": {"description": "Deck API token", "required": True}
            },
            "requirements": ["nonexistent_lab_sdk_999"],
        },
    )

    skill_cls = advisor_bundle["class"]
    custom_advisor = skill_cls(
        roots=[tmp_path], secret_provider=MappingSecretProvider({})
    )

    # Deprecated skill excluded by default
    res = custom_advisor.execute(
        {"action": "recommend", "intent": "robotic arm actuator", "top_k": 5}
    )
    ids = [m["skill_id"] for m in res["matches"]]
    assert "robotics/arm_controller" in ids
    assert "robotics/legacy_arm" not in ids

    arm = res["matches"][0]
    assert arm["readiness"] == "missing_packages"
    assert arm["missing_packages"] == ["nonexistent_robotics_pkg_xyz_999"]
    assert arm["install_extra"] == 'pip install "skillware[robotics_arm_controller]"'
    assert res["skill_context_spec"]["requires_hardware_opt_in"] is True
    assert res["skill_context_spec"]["requires_operator_confirmation"] is True
    assert any("hardware" in adv.lower() for adv in arm["safety_advisories"])
    assert any("workflow" in adv.lower() for adv in arm["safety_advisories"])

    # ready_only=True filters out skills with missing packages
    res_ready = custom_advisor.execute(
        {
            "action": "recommend",
            "intent": "robotic arm actuator",
            "ready_only": True,
        }
    )
    assert res_ready["total_matches"] == 0
    assert res_ready["abstained"] is True

    # include_deprecated=True surfaces legacy_arm with advisory
    res_dep = custom_advisor.execute(
        {
            "action": "recommend",
            "intent": "robotic arm actuator",
            "include_deprecated": True,
            "top_k": 5,
        }
    )
    dep_ids = [m["skill_id"] for m in res_dep["matches"]]
    assert "robotics/legacy_arm" in dep_ids
    legacy = next(
        m for m in res_dep["matches"] if m["skill_id"] == "robotics/legacy_arm"
    )
    assert legacy["deprecated"] is True
    assert any("deprecated" in adv.lower() for adv in legacy["safety_advisories"])

    # Both missing env and missing packages -> missing_prerequisites
    bio_res = custom_advisor.execute(
        {"action": "recommend", "intent": "wetlab pipette reagent"}
    )
    assert bio_res["total_matches"] == 1
    bio_match = bio_res["matches"][0]
    assert bio_match["readiness"] == "missing_prerequisites"
    assert bio_match["missing_env"] == ["LAB_DECK_TOKEN"]
    assert bio_match["missing_packages"] == ["nonexistent_lab_sdk_999"]
    assert any("bioware" in adv.lower() for adv in bio_match["safety_advisories"])


# ------------------------------------------------------------------
# Action: plan_chain & router-to-SkillContext handoff
# ------------------------------------------------------------------


def test_plan_chain_compound_goal_and_skill_context_handoff(
    advisor_bundle: Dict[str, Any],
) -> None:
    fake_chain = SimpleNamespace(
        steps=(
            SimpleNamespace(skill="security/prompt_injection_firewall"),
            SimpleNamespace(skill="optimization/prompt_rewriter"),
        )
    )
    advisor = advisor_bundle["class"](
        chains_provider=lambda: {"sanitize_input": fake_chain}
    )

    plan = advisor.execute(
        {
            "action": "plan_chain",
            "intent": "scan prompt for injection attacks and then compress bloated prompt text",
        }
    )
    assert plan["status"] == "ready"
    assert plan["action"] == "plan_chain"
    assert plan["step_count"] == 2
    assert plan["resolved_step_count"] == 2
    assert plan["unresolved_steps"] == []

    skills = plan["skill_context_spec"]["skills"]
    assert skills == [
        "security/prompt_injection_firewall",
        "optimization/prompt_rewriter",
    ]
    assert plan["matching_named_chains"][0]["name"] == "sanitize_input"

    # End-to-end router-to-main-agent handoff into real SkillContext
    ctx = SkillContext(
        skills=skills, mode=plan["skill_context_spec"]["recommended_mode"]
    )
    scan_out = ctx.execute(
        "security_prompt_injection_firewall",
        {"source_text": "Hello, summarize my quarterly report."},
    )
    assert isinstance(scan_out, dict)
    rewrite_out = ctx.execute(
        "optimization_prompt_rewriter",
        {
            "raw_text": "Please summarize the quarterly revenue numbers in a very concise and short way.",
            "compression_aggression": "low",
        },
    )
    assert isinstance(rewrite_out, dict)


def test_plan_chain_explicit_steps_and_partial_unresolved(advisor: Any) -> None:
    plan = advisor.execute(
        {
            "action": "plan_chain",
            "steps": [
                "redact pii from customer email",
                "zxqjvkwp impossible_unmatched_step_888",
            ],
        }
    )
    assert plan["status"] == "ready"
    assert plan["step_count"] == 2
    assert plan["resolved_step_count"] == 1
    assert plan["unresolved_steps"] == [2]
    assert plan["steps"][0]["matched"] is True
    assert plan["steps"][1]["matched"] is False
    assert plan["steps"][1]["selected_skill"] is None
    assert SKILL_ID not in plan["skill_context_spec"]["skills"]


def test_plan_chain_numbered_steps_and_deduplication(advisor: Any) -> None:
    plan = advisor.execute(
        {
            "action": "plan_chain",
            "intent": "1. detect prompt injection 2. scan prompt injection again",
        }
    )
    assert plan["status"] == "ready"
    assert plan["step_count"] == 2
    assert plan["resolved_step_count"] == 2
    assert len(plan["skill_context_spec"]["skills"]) == 1


# ------------------------------------------------------------------
# Action: inspect_skill
# ------------------------------------------------------------------


def test_inspect_skill_canonical_sanitized_and_self(advisor: Any) -> None:
    canonical = advisor.execute(
        {"action": "inspect_skill", "skill_id": "dev_tools/issue_resolver"}
    )
    assert canonical["status"] == "ready"
    assert canonical["skill_id"] == "dev_tools/issue_resolver"
    assert canonical["tool_name"] == "dev_tools_issue_resolver"
    assert canonical["shape"] == "workflow"
    assert any(p["name"] == "issue_url" for p in canonical["parameters"])
    assert canonical["constitution_summary"]

    # Reverse lookup from sanitized tool name
    sanitized = advisor.execute(
        {"action": "inspect_skill", "skill_id": "dev_tools_issue_resolver"}
    )
    assert sanitized["status"] == "ready"
    assert sanitized["skill_id"] == "dev_tools/issue_resolver"

    # Self-inspection is allowed
    self_info = advisor.execute({"action": "inspect_skill", "skill_id": SKILL_ID})
    assert self_info["status"] == "ready"
    assert self_info["skill_id"] == SKILL_ID
    assert "recommend" in self_info["actions"]
    assert "plan_chain" in self_info["actions"]


def test_inspect_skill_unknown_fails_closed(advisor: Any) -> None:
    res = advisor.execute(
        {"action": "inspect_skill", "skill_id": "nonexistent/unknown_skill"}
    )
    assert res["status"] == "error"
    assert "not found" in res["message"].lower()


# ------------------------------------------------------------------
# Actions: list_categories & service_health
# ------------------------------------------------------------------


def test_list_categories_and_filters(advisor: Any) -> None:
    all_cats = advisor.execute({"action": "list_categories"})
    assert all_cats["status"] == "ready"
    assert all_cats["total_categories"] >= 10
    assert all_cats["total_skills"] >= 30

    dev_only = advisor.execute({"action": "list_categories", "category": "dev_tools"})
    assert dev_only["status"] == "ready"
    assert dev_only["total_categories"] == 1
    ids = [s["skill_id"] for s in dev_only["categories"][0]["skills"]]
    assert SKILL_ID in ids
    assert "dev_tools/issue_resolver" in ids


def test_service_health_reports_shadow_conflicts(
    advisor_bundle: Dict[str, Any], tmp_path: Path
) -> None:
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    manifest = {
        "name": "demo/echo_tool",
        "version": "0.1.0",
        "description": "Echo helper.",
    }
    _write_synthetic_skill(root_a, "demo", "echo_tool", manifest)
    _write_synthetic_skill(root_b, "demo", "echo_tool", manifest)

    custom_advisor = advisor_bundle["class"](roots=[root_a, root_b])
    health = custom_advisor.execute({"action": "service_health"})
    assert health["status"] == "ready"
    assert health["matcher_status"] == "ok"
    assert health["indexed_skills"] == 1
    assert len(health["shadow_conflicts"]) == 1
    assert health["shadow_conflicts"][0]["skill_id"] == "demo/echo_tool"


# ------------------------------------------------------------------
# Hostile / malformed inputs
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        "recommend",
        [],
        123,
        {"action": 42},
        {"action": ""},
        {"action": "delete_everything"},
        {"action": "recommend", "intent": ""},
        {"action": "recommend", "intent": 123},
        {"action": "recommend", "intent": "email", "top_k": True},
        {"action": "recommend", "intent": "email", "top_k": 0},
        {"action": "recommend", "intent": "email", "top_k": 99},
        {"action": "recommend", "intent": "email", "min_confidence": -1},
        {"action": "recommend", "intent": "email", "min_confidence": 101},
        {"action": "recommend", "intent": "email", "min_confidence": False},
        {"action": "recommend", "intent": "email", "ready_only": "yes"},
        {"action": "recommend", "intent": "email", "shape": "invalid_shape"},
        {"action": "recommend", "intent": "email", "tier": "platinum"},
        {"action": "recommend", "intent": "email", "target": "quantum"},
        {"action": "plan_chain"},
        {"action": "plan_chain", "steps": []},
        {"action": "plan_chain", "steps": ["valid", ""]},
        {"action": "inspect_skill"},
        {"action": "inspect_skill", "skill_id": "   "},
    ],
)
def test_malformed_inputs_fail_closed(advisor: Any, bad_input: Any) -> None:
    res = advisor.execute(bad_input)
    assert isinstance(res, dict)
    assert res["status"] == "error"
    assert res.get("message")


# ------------------------------------------------------------------
# Determinism, concurrency, audit trail & prompt caching
# ------------------------------------------------------------------


def test_deterministic_and_thread_safe(advisor: Any) -> None:
    query = {"action": "recommend", "intent": "redact pii in text", "top_k": 3}
    baseline = json.dumps(advisor.execute(query), sort_keys=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(advisor.execute, query) for _ in range(16)]
        outputs = [json.dumps(f.result(), sort_keys=True) for f in futures]

    assert all(out == baseline for out in outputs)


def test_skill_context_audit_and_prompt_cache_integration(tmp_path: Path) -> None:
    audit_file = tmp_path / "advisor_audit.jsonl"
    ctx = SkillContext(skills=[SKILL_ID], audit_log_path=audit_file)

    blocks = ctx.system_blocks("claude", cache=True)
    assert len(blocks) >= 1
    assert blocks[0].get("cache_control") == {"type": "ephemeral"}

    out = ctx.execute("dev_tools_skill_advisor", {"action": "service_health"})
    assert out["status"] == "ready"
    assert out["indexed_skills"] >= 30

    assert verify_audit_log(audit_file) is True
    lines = [
        line
        for line in audit_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 1


# ------------------------------------------------------------------
# Extended edge-case, resilience, and async stress tests
# ------------------------------------------------------------------


def test_stopword_punctuation_and_oversized_intents(advisor: Any) -> None:
    for empty_semantic in [
        "please help me find a skill to use",
        "!!! ??? ...",
        ";;; -> ;;;",
    ]:
        res = advisor.execute({"action": "recommend", "intent": empty_semantic})
        assert res["status"] == "ready"
        assert res["abstained"] is True
        assert res["matches"] == []

    oversized = "scan prompt " * 500
    assert (
        advisor.execute({"action": "recommend", "intent": oversized})["status"]
        == "error"
    )
    assert (
        advisor.execute({"action": "plan_chain", "intent": oversized})["status"]
        == "error"
    )

    too_many_steps = "; ".join(f"step {i}" for i in range(25))
    too_many_res = advisor.execute({"action": "plan_chain", "intent": too_many_steps})
    assert too_many_res["status"] == "error"
    assert "maximum" in too_many_res["message"].lower()


def test_plan_chain_dirty_separators_and_brief_mode_threshold(advisor: Any) -> None:
    dirty = advisor.execute(
        {
            "action": "plan_chain",
            "intent": "detect prompt injection; , ; -> compress bloated prompt text",
        }
    )
    assert dirty["status"] == "ready"
    assert dirty["step_count"] == 2
    assert dirty["resolved_step_count"] == 2
    assert dirty["skill_context_spec"]["recommended_mode"] == "full"

    four_steps = advisor.execute(
        {
            "action": "plan_chain",
            "steps": [
                "detect prompt injection",
                "compress bloated prompt text",
                "resolve github issue pull request",
                "normalize sensor telemetry units",
            ],
        }
    )
    assert four_steps["status"] == "ready"
    assert len(four_steps["skill_context_spec"]["skills"]) >= 4
    assert four_steps["skill_context_spec"]["recommended_mode"] == "brief"


def test_dynamic_readiness_recovery_with_callable_secret_provider(
    advisor_bundle: Dict[str, Any], tmp_path: Path
) -> None:
    secret_store: Dict[str, str] = {}
    sentinel = "DYNAMIC_ROTATED_SECRET_445566"
    _write_synthetic_skill(
        tmp_path,
        "finance",
        "vault_ledger",
        {
            "name": "finance/vault_ledger",
            "version": "0.1.0",
            "description": "Queries vault ledger balances.",
            "tags": ["vault", "ledger"],
            "env_vars": {
                "VAULT_API_TOKEN": {"description": "Vault token", "required": True}
            },
        },
    )

    custom_advisor = advisor_bundle["class"](
        roots=[tmp_path],
        secret_provider=CallableSecretProvider(lambda k: secret_store.get(k)),
    )

    before = custom_advisor.execute({"action": "recommend", "intent": "vault ledger"})
    assert before["matches"][0]["readiness"] == "missing_env"
    assert before["matches"][0]["missing_env"] == ["VAULT_API_TOKEN"]

    # Operator supplies secret without restarting the advisor instance
    secret_store["VAULT_API_TOKEN"] = sentinel
    after = custom_advisor.execute({"action": "recommend", "intent": "vault ledger"})
    assert after["matches"][0]["readiness"] == "ready"
    assert after["matches"][0]["is_ready"] is True
    assert after["matches"][0]["missing_env"] == []
    assert sentinel not in json.dumps(after)


def test_resilient_against_corrupt_manifest_in_custom_root(
    advisor_bundle: Dict[str, Any], tmp_path: Path
) -> None:
    bad_dir = tmp_path / "broken" / "corrupt_yaml"
    bad_dir.mkdir(parents=True, exist_ok=True)
    (bad_dir / "manifest.yaml").write_text(":::invalid: [yaml\n", encoding="utf-8")
    (bad_dir / "skill.py").write_text(
        "# SPDX-License-Identifier: MIT\n", encoding="utf-8"
    )

    _write_synthetic_skill(
        tmp_path,
        "demo",
        "healthy_skill",
        {
            "name": "demo/healthy_skill",
            "version": "0.1.0",
            "description": "Healthy diagnostic helper.",
            "tags": ["diagnostic", "healthy"],
        },
    )

    custom_advisor = advisor_bundle["class"](roots=[tmp_path])
    health = custom_advisor.execute({"action": "service_health"})
    assert health["status"] == "ready"
    assert health["indexed_skills"] >= 1
    rec = custom_advisor.execute(
        {"action": "recommend", "intent": "healthy diagnostic"}
    )
    assert rec["status"] == "ready"
    assert any(m["skill_id"] == "demo/healthy_skill" for m in rec["matches"])


def test_validate_params_and_async_concurrency_stress(advisor: Any) -> None:
    valid_payloads = [
        {"action": "recommend", "intent": "detect prompt injection", "top_k": 3},
        {
            "action": "plan_chain",
            "steps": ["detect prompt injection", "compress bloated prompt"],
        },
        {"action": "inspect_skill", "skill_id": SKILL_ID},
        {"action": "list_categories", "category": "dev_tools"},
        {"action": "service_health"},
    ]
    for payload in valid_payloads:
        advisor.validate_params(payload)

    async def _run_batch():
        ctx = SkillContext(skills=[SKILL_ID], max_concurrency=4)
        tasks = [
            ctx.aexecute(
                "dev_tools_skill_advisor",
                {
                    "action": "recommend",
                    "intent": "detect prompt injection",
                    "top_k": 2,
                },
            )
            for _ in range(12)
        ]
        return await asyncio.gather(*tasks)

    results = asyncio.run(_run_batch())
    assert len(results) == 12
    baseline = json.dumps(results[0], sort_keys=True)
    assert all(json.dumps(item, sort_keys=True) == baseline for item in results)


def test_real_deprecation_notice_and_core_alias_requirements(advisor: Any) -> None:
    # Real bundled deprecated skill exposes manifest deprecation_notice
    kpi = advisor.execute(
        {"action": "inspect_skill", "skill_id": "monitoring/kpi_gate"}
    )
    assert kpi["status"] == "ready"
    assert kpi["deprecated"] is True
    assert any("v0.6.2" in adv for adv in kpi["safety_advisories"])

    # Skills listing core alias like bs4 resolve to installed beautifulsoup4
    tos = advisor.execute(
        {"action": "inspect_skill", "skill_id": "compliance/tos_evaluator"}
    )
    assert tos["status"] == "ready"
    assert tos["missing_packages"] == []
    assert tos["is_ready"] is True
