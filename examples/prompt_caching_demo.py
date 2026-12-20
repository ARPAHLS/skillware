# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""
Offline multi-provider prompt-caching showcase for SkillContext and SkillLoader.

Demonstrates (zero API keys, zero network):
1. Single-breakpoint tool caching across many skills on Claude and AWS Bedrock.
2. Progressive-disclosure-safe ``system_blocks()`` where Turn 2 directive unlocking
   never mutates Turn 1 Block 0 across Claude, Bedrock, OpenAI, DeepSeek, Ollama,
   and Gemini.
3. Cross-worker deterministic ``prefix_fingerprint()`` (native ``sha256:`` digest)
   suitable for CI drift guards and OpenAI ``prompt_cache_key`` sharding.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from skillware import SkillContext  # noqa: E402
from skillware.core.loader import SkillLoader  # noqa: E402

HOST_SYSTEM = "You are a bounded enterprise operations agent."
DEMO_SKILLS = {
    "security/prompt_injection_firewall",
    "optimization/prompt_rewriter",
    "monitoring/token_limiter",
    "compliance/tos_evaluator",
    "dev_tools/issue_resolver",
    "finance/wallet_screening",
}


def main() -> None:
    print("=== Skillware Stateless Prompt-Caching Demo (offline) ===")

    # 1. Deterministic ordering even from an unordered set
    ctx = SkillContext(
        skills=DEMO_SKILLS,
        mode="brief",
        check_requirements=False,
    )
    print(f"Loaded {len(ctx.skill_ids)} skills in deterministic order: {ctx.skill_ids}")

    # 2. Single-breakpoint tool caching on Claude & Bedrock
    claude_tools = ctx.tools("claude", cache=True, cache_ttl="1h")
    claude_breakpoints = sum(1 for t in claude_tools if "cache_control" in t)
    print(
        f"Claude tools: {len(claude_tools)} schemas, "
        f"breakpoints={claude_breakpoints} (last tool={claude_tools[-1]['name']})"
    )

    bedrock_tools = ctx.tools("bedrock", cache=True)
    bedrock_breakpoints = sum(1 for t in bedrock_tools if "cachePoint" in t)
    print(
        f"Bedrock tools: {len(bedrock_tools) - bedrock_breakpoints} toolSpecs, "
        f"cachePoints={bedrock_breakpoints}"
    )

    # Uniform cache=True works safely on every other wire schema
    for prov in ("openai", "openai_responses", "deepseek", "ollama", "mcp"):
        assert ctx.tools(prov, cache=True) == ctx.tools(prov)
    print("Uniform cache=True across OpenAI/Responses/DeepSeek/Ollama/MCP: OK")

    # 3. Progressive-disclosure-safe system_blocks() (Turn 1 -> Turn 2)
    t1_claude = ctx.system_blocks(
        HOST_SYSTEM, provider="claude", cache=True, cache_ttl="1h"
    )
    t1_fp = ctx.prefix_fingerprint(
        HOST_SYSTEM, provider="claude", cache=True, cache_ttl="1h"
    )

    # Model selects sanitized tool name on Turn 1 -> unlock full directive on Turn 2
    selected_tool = SkillLoader.tool_name("optimization/prompt_rewriter")
    t2_claude = ctx.system_blocks(
        HOST_SYSTEM,
        provider="claude",
        cache=True,
        cache_ttl="1h",
        unlocked_skills=[selected_tool],
    )
    assert t2_claude[0] == t1_claude[0]
    assert len(t2_claude) == 2

    # Execute deterministically via auto-healed sanitized tool name
    out = ctx.execute(
        selected_tool,
        {
            "raw_text": "Please summarize this repetitive quarterly compliance policy.",
            "compression_aggression": "low",
        },
    )
    t2_fp = ctx.prefix_fingerprint(
        HOST_SYSTEM, provider="claude", cache=True, cache_ttl="1h"
    )
    assert t2_fp == t1_fp
    print(f"Turn 1 == Turn 2 Block 0 byte-identical: {t2_claude[0] == t1_claude[0]}")
    print(f"Prefix fingerprint (Claude): {t1_fp}")

    # 4. OpenAI prompt_cache_key shard example
    openai_fp = ctx.prefix_fingerprint(HOST_SYSTEM, provider="openai")
    shard_key = f"tenant-acme:{openai_fp.split(':', 1)[1][:16]}"
    print(f"OpenAI prompt_cache_key example: {shard_key}")
    print(f"Sample Turn 2 execute output keys: {sorted(out.keys())}")

    # Verify JSON serializability across providers
    assert json.dumps(t2_claude)
    assert json.dumps(ctx.system_blocks(HOST_SYSTEM, provider="bedrock", cache=True))
    assert json.dumps(ctx.system_blocks(HOST_SYSTEM, provider="gemini"))
    print("Prompt-caching demo completed successfully.")


if __name__ == "__main__":
    main()
