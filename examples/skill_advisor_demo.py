# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""Offline demo: router-to-host SkillContext handoff via dev_tools/skill_advisor.

Demonstrates how a lightweight router step discovers skills dynamically, plans
a multi-step skill chain, inspects schemas, abstains on out-of-scope queries,
and mounts only the selected skills into a main agent's SkillContext without
loading every tool in the registry up front.

Runs 100% offline with zero API keys:
    python examples/skill_advisor_demo.py
"""

from __future__ import annotations

from skillware import SkillContext
from skillware.core.loader import SkillLoader


def main() -> None:
    print("=== dev_tools/skill_advisor Offline Router Demo ===\n")

    bundle = SkillLoader.load_skill("dev_tools/skill_advisor")
    advisor = bundle["class"]()

    # 1. Registry health snapshot
    health = advisor.execute({"action": "service_health"})
    print(
        f"[1] Registry health: {health['matcher_status']} "
        f"({health['indexed_skills']} skills across {health['categories_count']} categories, "
        f"{health['ready_skills']} ready)"
    )

    # 2. Single-intent discovery
    rec = advisor.execute(
        {
            "action": "recommend",
            "intent": "detect prompt injection attempts before sending text to an LLM",
            "top_k": 3,
        }
    )
    top = rec["matches"][0]
    print(
        f"[2] Single-intent recommend: {top['skill_id']} "
        f"({top['confidence_pct']}% confidence, readiness={top['readiness']})"
    )
    print(f"    Recommended context skills: {rec['recommended_context_skills']}")

    # 3. Low-confidence abstain guard
    abstain = advisor.execute(
        {
            "action": "recommend",
            "intent": "zxqjvkwp impossible quantum teleporter task",
        }
    )
    print(
        f"[3] Out-of-scope query: abstained={abstain['abstained']} "
        f"(matches={abstain['total_matches']})"
    )

    # 4. Multi-step goal planning (plan_chain)
    plan = advisor.execute(
        {
            "action": "plan_chain",
            "intent": "scan prompt for injection attacks and then compress bloated prompt text",
        }
    )
    spec = plan["skill_context_spec"]
    print(
        f"[4] Multi-step plan_chain: resolved {plan['resolved_step_count']}/"
        f"{plan['step_count']} steps -> {spec['skills']}"
    )

    # 5. Deep schema inspection (accepts canonical ID or sanitized tool_name)
    inspected = advisor.execute(
        {
            "action": "inspect_skill",
            "skill_id": spec["tool_names"][0],
        }
    )
    param_names = [p["name"] for p in inspected["parameters"]]
    print(
        f"[5] Inspected {inspected['skill_id']} v{inspected['version']} "
        f"(shape={inspected['shape']}, params={param_names[:4]})"
    )

    # 6. Router-to-host SkillContext handoff (mount only the planned skills)
    ctx = SkillContext(skills=spec["skills"], mode=spec["recommended_mode"])
    claude_tools = ctx.tools("claude", cache=True)
    print(
        f"[6] Mounted SkillContext with {len(ctx.skill_ids)} skills "
        f"(tools={len(claude_tools)}, mode={spec['recommended_mode']})"
    )

    sample_text = (
        "Please summarize the quarterly revenue numbers in a concise and clear way "
        "for the board meeting next week."
    )
    fw_out = ctx.execute(
        "security_prompt_injection_firewall",
        {"source_text": sample_text},
    )
    rw_out = ctx.execute(
        "optimization_prompt_rewriter",
        {"raw_text": sample_text, "compression_aggression": "low"},
    )
    print(
        f"    Executed security/prompt_injection_firewall -> keys={sorted(fw_out.keys())[:4]}"
    )
    print(
        f"    Executed optimization/prompt_rewriter -> keys={sorted(rw_out.keys())[:4]}"
    )
    print("\nSkill advisor router demo completed successfully.")


if __name__ == "__main__":
    main()
