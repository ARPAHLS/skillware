"""Tests for SkillContext."""

import pytest

from skillware import SkillContext
from skillware.core.loader import SkillLoader


def test_skill_context_single_skill():
    ctx = SkillContext(skill="optimization/prompt_compressor")
    assert ctx.skill_ids == ["optimization/prompt_compressor"]
    system = ctx.merge_system("Host prompt")
    assert "Host prompt" in system
    assert "prompt_compressor" in system.lower() or "optimization" in system


def test_skill_context_tools_openai_matches_loader():
    ctx = SkillContext(skill="optimization/prompt_compressor", mode="brief")
    bundle = SkillLoader.load_skill(
        "optimization/prompt_compressor",
        execute_module=False,
    )
    expected = SkillLoader.to_openai_tool(bundle)
    tools = ctx.tools("openai")
    assert len(tools) == 1
    assert tools[0] == expected


def test_skill_context_tools_bedrock_matches_loader():
    ctx = SkillContext(skill="optimization/prompt_compressor", mode="brief")
    bundle = SkillLoader.load_skill(
        "optimization/prompt_compressor",
        execute_module=False,
    )
    expected = SkillLoader.to_bedrock_tool(bundle)
    tools = ctx.tools("bedrock")
    assert len(tools) == 1
    assert tools[0] == expected


def test_skill_context_tools_unknown_provider():
    ctx = SkillContext(skill="optimization/prompt_compressor")
    with pytest.raises(
        ValueError,
        match=(
            "choose gemini, claude, openai, openai_responses, "
            "deepseek, bedrock, ollama, or mcp"
        ),
    ):
        ctx.tools("unknown_provider")

    # Empty context must still reject invalid providers
    empty_ctx = SkillContext(skills=[])
    with pytest.raises(ValueError, match="Unknown provider"):
        empty_ctx.tools("unknown_provider")


def test_skill_context_wire_schema_providers_and_prompt():
    ctx = SkillContext(skill="optimization/prompt_compressor", mode="brief")
    bundle = SkillLoader.load_skill(
        "optimization/prompt_compressor", execute_module=False
    )

    assert ctx.tools("ollama") == ctx.tools("openai")
    assert ctx.tools("openai_responses") == [
        SkillLoader.to_openai_responses_tool(bundle)
    ]
    assert ctx.tools("openai_responses", strict=True) == [
        SkillLoader.to_openai_responses_tool(bundle, strict=True)
    ]
    assert ctx.tools("mcp") == [SkillLoader.to_mcp_tool(bundle)]
    assert ctx.prompt == ctx.ollama_prompt
    assert "optimization/prompt_compressor" in ctx.prompt


def test_skill_context_auto_healing_tool_name_resolution():
    ctx = SkillContext(skill="optimization/prompt_compressor", mode="brief")
    # Lazy loading intact before prepare/execute
    assert ctx._bundles["optimization/prompt_compressor"]["class"] is None
    assert (
        ctx.resolve_skill_id("optimization_prompt_compressor")
        == "optimization/prompt_compressor"
    )
    assert (
        ctx.resolve_skill_id("optimization/prompt_compressor")
        == "optimization/prompt_compressor"
    )
    # brief() resolves sanitized name without executing skill.py
    brief_line = ctx.brief("optimization_prompt_compressor")
    assert "prompt_compressor" in brief_line
    assert ctx._bundles["optimization/prompt_compressor"]["class"] is None

    # prepare() and execute() accept sanitized tool_call.name directly
    prep = ctx.prepare("optimization_prompt_compressor")
    assert prep.skill_id == "optimization/prompt_compressor"
    out = ctx.execute(
        "optimization_prompt_compressor",
        {
            "text": "Please summarize this long repetitive prompt about compliance.",
            "mode": "lossless",
        },
    )
    assert "compressed_text" in out


@pytest.mark.asyncio
async def test_skill_context_aexecute_auto_healing_tool_name():
    ctx = SkillContext(skill="optimization/prompt_compressor", mode="brief")
    out = await ctx.aexecute(
        "optimization_prompt_compressor",
        {
            "text": "Please summarize this async prompt.",
            "mode": "lossless",
        },
    )
    assert "compressed_text" in out


def test_skill_context_unloaded_sanitized_name_stays_scoped():
    ctx = SkillContext(skills=["monitoring/token_limiter"], mode="brief")
    with pytest.raises(FileNotFoundError):
        ctx.execute("optimization_prompt_compressor", {"text": "hi"})


def test_skill_context_dynamic_prepare_registers_tool_name():
    ctx = SkillContext(skills=["monitoring/token_limiter"], mode="brief")
    prep = ctx.prepare("optimization/prompt_compressor")
    assert prep.skill_id == "optimization/prompt_compressor"
    assert (
        ctx.resolve_skill_id("optimization_prompt_compressor")
        == "optimization/prompt_compressor"
    )


def test_skill_context_tool_name_collision_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLWARE_SKILL_PATH", str(tmp_path))
    for cat, name in (("foo", "bar_baz"), ("foo_bar", "baz")):
        sdir = tmp_path / cat / name
        sdir.mkdir(parents=True)
        (sdir / "manifest.yaml").write_text(
            f"name: {cat}/{name}\n"
            "version: 0.1.0\n"
            "tier: core\n"
            "shape: atomic\n"
            "target:\n  - software\n"
            "tags:\n  - demo\n  - test\n"
            "description: Collision test skill.\n"
            "parameters:\n  type: object\n  properties: {}\n",
            encoding="utf-8",
        )
        (sdir / "skill.py").write_text(
            "import os\n"
            "from skillware.core.base_skill import BaseSkill\n"
            f"class Skill_{cat}_{name}(BaseSkill):\n"
            "    @property\n"
            "    def manifest(self):\n"
            "        return self.load_manifest_from_dir(os.path.dirname(__file__))\n"
            "    def execute(self, params):\n"
            f"        return {{'who': '{cat}/{name}'}}\n",
            encoding="utf-8",
        )

    ctx = SkillContext(skills=["foo/bar_baz", "foo_bar/baz"])
    assert any("collision" in w.lower() for w in ctx.warnings)
    with pytest.raises(ValueError, match="Ambiguous tool name 'foo_bar_baz'"):
        ctx.resolve_skill_id("foo_bar_baz")
    with pytest.raises(ValueError, match="Ambiguous tool name 'foo_bar_baz'"):
        ctx.execute("foo_bar_baz", {})
    # Explicit registry IDs still work unambiguously
    assert ctx.execute("foo/bar_baz", {}) == {"who": "foo/bar_baz"}
    assert ctx.execute("foo_bar/baz", {}) == {"who": "foo_bar/baz"}


def test_skill_context_prepare_and_execute():
    ctx = SkillContext(skill="optimization/prompt_compressor")
    prep = ctx.prepare("optimization/prompt_compressor")
    assert prep.directive
    out = ctx.execute(
        "optimization/prompt_compressor",
        {
            "text": "Please summarize this long repetitive prompt about compliance.",
            "mode": "lossless",
        },
    )
    assert "compressed_text" in out


def test_skill_context_directives_mode_includes_instructions():
    ctx = SkillContext(skill="optimization/prompt_compressor", mode="directives")
    merged = ctx.merge_system("")
    prep = ctx.prepare("optimization/prompt_compressor")
    assert prep.directive.strip()[:40] in merged


def test_skill_context_filter_allowed_shapes():
    # Only atomic skills: should include bg_remover, exclude wallet_screening (workflow)
    ctx_atomic = SkillContext(
        skills=["creative/bg_remover", "finance/wallet_screening"],
        allowed_shapes=["atomic"],
    )
    assert ctx_atomic.skill_ids == ["creative/bg_remover"]

    # Only middleware skills: should include prompt_compressor, exclude wallet_screening
    ctx_middleware = SkillContext(
        skills=["optimization/prompt_compressor", "finance/wallet_screening"],
        allowed_shapes=["middleware"],
    )
    assert ctx_middleware.skill_ids == ["optimization/prompt_compressor"]

    # Only workflow skills: should include wallet_screening, exclude prompt_compressor
    ctx_workflow = SkillContext(
        skills=["optimization/prompt_compressor", "finance/wallet_screening"],
        allowed_shapes=["workflow"],
    )
    assert ctx_workflow.skill_ids == ["finance/wallet_screening"]


def test_skill_context_filter_tags():
    # Tag 'aml' should match finance/wallet_screening
    ctx_aml = SkillContext(
        skills=["optimization/prompt_compressor", "finance/wallet_screening"],
        tags=["aml"],
    )
    assert ctx_aml.skill_ids == ["finance/wallet_screening"]

    # Unknown tag matches nothing
    ctx_none = SkillContext(
        skills=["optimization/prompt_compressor", "finance/wallet_screening"],
        tags=["nonexistent_xyz_tag"],
    )
    assert ctx_none.skill_ids == []


def test_skill_context_filter_allowed_targets():
    ctx = SkillContext(
        skills=["optimization/prompt_compressor"],
        allowed_targets=["software"],
    )
    assert ctx.skill_ids == ["optimization/prompt_compressor"]


def test_skill_context_brief_taxonomy_badge():
    ctx = SkillContext(skill="optimization/prompt_compressor")
    line = ctx.brief("optimization/prompt_compressor")
    assert "[core:middleware:software]" in line


def test_skill_context_hardware_safety_warning(tmp_path, monkeypatch):
    from skillware.core.manifest_schema import SkillwareHardwareSafetyWarning

    # Set discovery path to tmp_path
    monkeypatch.setenv("SKILLWARE_SKILL_PATH", str(tmp_path))

    # Create mock hardware skill
    robotics_dir = tmp_path / "robotics" / "arm_controller"
    robotics_dir.mkdir(parents=True)
    (robotics_dir / "manifest.yaml").write_text(
        "name: robotics/arm_controller\n"
        "version: 0.1.0\n"
        "tier: core\n"
        "shape: atomic\n"
        "target:\n"
        "  - software\n"
        "  - hardware\n"
        "tags:\n"
        "  - robotics\n"
        "  - hardware\n"
        "description: Actuates robotic arm joints.\n",
        encoding="utf-8",
    )
    (robotics_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class ArmController(BaseSkill):\n"
        "    @property\n"
        "    def manifest(self):\n"
        "        return self.load_manifest_from_dir(__file__)\n"
        "    def execute(self, params):\n"
        "        return {'status': 'moved'}\n",
        encoding="utf-8",
    )

    # 1. Without allow_hardware_execution: warns on prepare()
    ctx_safe = SkillContext(
        skill="robotics/arm_controller",
        allow_hardware_execution=False,
    )
    with pytest.warns(
        SkillwareHardwareSafetyWarning, match="physical execution target"
    ):
        ctx_safe.prepare("robotics/arm_controller")

    # 2. With allow_hardware_execution=True: no warning
    ctx_allowed = SkillContext(
        skill="robotics/arm_controller",
        allow_hardware_execution=True,
    )
    import warnings

    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("always")
        ctx_allowed.prepare("robotics/arm_controller")
        hw_warnings = [
            w
            for w in recorded
            if issubclass(w.category, SkillwareHardwareSafetyWarning)
        ]
        assert len(hw_warnings) == 0


# --- Stateless prompt-caching primitives & cross-worker determinism (#506) ---


def test_skill_context_deterministic_skill_ordering():
    import json

    ordered = [
        "optimization/prompt_compressor",
        "monitoring/token_limiter",
        "security/prompt_injection_firewall",
    ]
    ctx_list = SkillContext(skills=ordered)
    assert ctx_list.skill_ids == ordered

    # Duplicates in ordered sequence are deduplicated preserving first-seen order
    ctx_dedup = SkillContext(
        skills=[
            "optimization/prompt_compressor",
            "monitoring/token_limiter",
            "optimization/prompt_compressor",
        ]
    )
    assert ctx_dedup.skill_ids == [
        "optimization/prompt_compressor",
        "monitoring/token_limiter",
    ]

    # Unordered sets / frozensets sort deterministically
    ctx_set = SkillContext(skills=set(ordered))
    ctx_fset = SkillContext(skills=frozenset(ordered))
    assert ctx_set.skill_ids == sorted(ordered)
    assert ctx_fset.skill_ids == sorted(ordered)
    assert json.dumps(ctx_set.tools("openai")) == json.dumps(ctx_fset.tools("openai"))
    assert ctx_set.prefix_fingerprint(
        "Host", provider="openai"
    ) == ctx_fset.prefix_fingerprint("Host", provider="openai")

    # Bare string passed to skills= is treated as one ID, not iterated as chars
    ctx_str = SkillContext(skills="optimization/prompt_compressor")
    assert ctx_str.skill_ids == ["optimization/prompt_compressor"]


def test_skill_context_tools_claude_single_breakpoint_across_many_skills():
    skills = [
        "compliance/tos_evaluator",
        "dev_tools/issue_resolver",
        "finance/wallet_screening",
        "monitoring/token_limiter",
        "optimization/prompt_compressor",
        "security/prompt_injection_firewall",
    ]
    ctx = SkillContext(skills=skills, check_requirements=False)
    assert len(ctx.skill_ids) == 6

    plain = ctx.tools("claude")
    assert all("cache_control" not in t for t in plain)

    cached = ctx.tools("claude", cache=True)
    assert len(cached) == 6
    assert all("cache_control" not in t for t in cached[:-1])
    assert cached[-1]["cache_control"] == {"type": "ephemeral"}

    cached_1h = ctx.tools("claude", cache=True, cache_ttl="1h")
    assert all("cache_control" not in t for t in cached_1h[:-1])
    assert cached_1h[-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    # Empty context returns [] without crashing
    assert SkillContext(skills=[]).tools("claude", cache=True) == []


def test_skill_context_tools_bedrock_and_uniform_provider_cache_noop():
    skills = [
        "compliance/tos_evaluator",
        "dev_tools/issue_resolver",
        "finance/wallet_screening",
        "monitoring/token_limiter",
        "optimization/prompt_compressor",
        "security/prompt_injection_firewall",
    ]
    ctx = SkillContext(skills=skills, check_requirements=False)

    bedrock_plain = ctx.tools("bedrock")
    assert len(bedrock_plain) == 6
    assert all("toolSpec" in t for t in bedrock_plain)

    bedrock_cached = ctx.tools("bedrock", cache=True)
    assert len(bedrock_cached) == 7
    assert bedrock_cached[-1] == {"cachePoint": {"type": "default"}}

    bedrock_cached_1h = ctx.tools("bedrock", cache=True, cache_ttl="1h")
    assert len(bedrock_cached_1h) == 7
    assert bedrock_cached_1h[-1] == {"cachePoint": {"type": "default", "ttl": "1h"}}

    assert SkillContext(skills=[]).tools("bedrock", cache=True) == []

    # All other providers accept cache=True as a safe no-op
    for provider in ("openai", "openai_responses", "deepseek", "ollama", "mcp"):
        assert ctx.tools(provider, cache=True) == ctx.tools(provider)

    # Fail closed on cache=False with cache_ttl across every provider
    for provider in (
        "claude",
        "bedrock",
        "openai",
        "openai_responses",
        "deepseek",
        "ollama",
        "mcp",
        "gemini",
    ):
        with pytest.raises(ValueError, match="cache_ttl requires cache=True"):
            ctx.tools(provider, cache=False, cache_ttl="1h")


def test_skill_context_system_blocks_progressive_disclosure_and_immutability():
    ctx = SkillContext(
        skills=[
            "security/prompt_injection_firewall",
            "optimization/prompt_compressor",
        ],
        mode="brief",
    )
    host_sys = "You are a bounded operations assistant."

    # 1. Claude: Block 0 is byte-identical before and after progressive disclosure
    t1_claude = ctx.system_blocks(host_sys, provider="claude", cache=True)
    assert len(t1_claude) == 1
    assert t1_claude[0]["type"] == "text"
    assert t1_claude[0]["cache_control"] == {"type": "ephemeral"}

    # Pass sanitized tool name (auto-healed) and duplicate canonical ID
    t2_claude = ctx.system_blocks(
        host_sys,
        provider="claude",
        cache=True,
        unlocked_skills=[
            "optimization_prompt_compressor",
            "optimization/prompt_compressor",
        ],
    )
    assert len(t2_claude) == 2
    assert t2_claude[0] == t1_claude[0]  # 100% cache hit on Block 0
    assert "cache_control" not in t2_claude[1]
    assert t2_claude[1]["text"].count("## optimization/prompt_compressor") == 1
    # Lazy loading preserved: skill.py still not imported
    assert ctx._bundles["optimization/prompt_compressor"]["class"] is None

    # Optional cache_unlocked=True adds a 2nd breakpoint on Block 1
    t2_claude_both = ctx.system_blocks(
        host_sys,
        provider="claude",
        cache=True,
        cache_ttl="1h",
        unlocked_skills=["optimization_prompt_compressor"],
        cache_unlocked=True,
    )
    assert t2_claude_both[0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert t2_claude_both[1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    # 2. Bedrock: Block 0 + cachePoint preserved byte-identically
    t1_bedrock = ctx.system_blocks(host_sys, provider="bedrock", cache=True)
    assert t1_bedrock == [
        {"text": t1_claude[0]["text"]},
        {"cachePoint": {"type": "default"}},
    ]
    t2_bedrock = ctx.system_blocks(
        host_sys,
        provider="bedrock",
        cache=True,
        unlocked_skills=["optimization_prompt_compressor"],
    )
    assert t2_bedrock[:2] == t1_bedrock
    assert len(t2_bedrock) == 3 and "text" in t2_bedrock[2]

    t2_bedrock_both = ctx.system_blocks(
        host_sys,
        provider="bedrock",
        cache=True,
        cache_ttl="1h",
        unlocked_skills=["optimization_prompt_compressor"],
        cache_unlocked=True,
    )
    assert t2_bedrock_both[1] == {"cachePoint": {"type": "default", "ttl": "1h"}}
    assert t2_bedrock_both[3] == {"cachePoint": {"type": "default", "ttl": "1h"}}

    # 3. OpenAI-compatible providers
    for prov in ("openai", "openai_responses", "deepseek", "ollama"):
        t1_oai = ctx.system_blocks(host_sys, provider=prov, cache=True)
        t2_oai = ctx.system_blocks(
            host_sys,
            provider=prov,
            cache=True,
            unlocked_skills=["optimization_prompt_compressor"],
        )
        assert len(t1_oai) == 1 and t1_oai[0]["role"] == "system"
        assert len(t2_oai) == 2 and t2_oai[0] == t1_oai[0]
        assert t2_oai[1]["role"] == "system"

    # 4. Gemini
    t1_gem = ctx.system_blocks(host_sys, provider="gemini", cache=True)
    t2_gem = ctx.system_blocks(
        host_sys,
        provider="gemini",
        cache=True,
        unlocked_skills=["optimization_prompt_compressor"],
    )
    assert t1_gem == [{"text": t1_claude[0]["text"]}]
    assert len(t2_gem) == 2 and t2_gem[0] == t1_gem[0]

    # 5. Even if prepare() dynamically loads an unlisted skill, Block 0 stays frozen
    fp_before = ctx.prefix_fingerprint(host_sys, provider="claude", cache=True)
    ctx.prepare("monitoring/token_limiter")
    t3_claude = ctx.system_blocks(
        host_sys,
        provider="claude",
        cache=True,
        unlocked_skills=["monitoring/token_limiter"],
    )
    assert t3_claude[0] == t1_claude[0]
    assert ctx.prefix_fingerprint(host_sys, provider="claude", cache=True) == fp_before

    # 6. Fail-closed validation
    with pytest.raises(ValueError, match="cache_unlocked requires cache=True"):
        ctx.system_blocks(host_sys, provider="claude", cache=False, cache_unlocked=True)
    with pytest.raises(ValueError, match="cache_ttl requires cache=True"):
        ctx.system_blocks(host_sys, provider="claude", cache=False, cache_ttl="1h")
    with pytest.raises(ValueError, match="does not use system_blocks"):
        ctx.system_blocks(host_sys, provider="mcp")


def test_skill_context_prefix_fingerprint_all_providers():
    ctx = SkillContext(
        skills=["security/prompt_injection_firewall", "optimization/prompt_compressor"],
        mode="brief",
    )
    seen = {}
    for provider in (
        "claude",
        "bedrock",
        "openai",
        "openai_responses",
        "deepseek",
        "ollama",
        "gemini",
        "mcp",
    ):
        fp = ctx.prefix_fingerprint("Host system", provider=provider)
        assert fp.startswith("sha256:") and len(fp) == 71
        assert fp == ctx.prefix_fingerprint("Host system", provider=provider)
        seen[provider] = fp

    # Changing system prompt or cache flag changes fingerprint cleanly
    assert ctx.prefix_fingerprint("Host system", provider="claude") != (
        ctx.prefix_fingerprint("Different system", provider="claude")
    )
    assert ctx.prefix_fingerprint("Host system", provider="claude", cache=False) != (
        ctx.prefix_fingerprint("Host system", provider="claude", cache=True)
    )
    assert ctx.prefix_fingerprint(
        "Host system", provider="claude", cache=True, cache_ttl="5m"
    ) != ctx.prefix_fingerprint(
        "Host system", provider="claude", cache=True, cache_ttl="1h"
    )
    assert seen["claude"] != seen["openai"]


def test_cross_process_pythonhashseed_prefix_determinism():
    import os
    import subprocess
    import sys

    snippet = (
        "import json\n"
        "from skillware import SkillContext\n"
        "ctx = SkillContext(\n"
        "    skills={\n"
        "        'security/prompt_injection_firewall',\n"
        "        'optimization/prompt_compressor',\n"
        "        'monitoring/token_limiter',\n"
        "    },\n"
        "    mode='brief',\n"
        ")\n"
        "out = {\n"
        "    'ids': ctx.skill_ids,\n"
        "    'openai_tools': json.dumps(ctx.tools('openai', cache=True)),\n"
        "    'claude_tools': json.dumps(ctx.tools('claude', cache=True, cache_ttl='1h')),\n"
        "    'bedrock_tools': json.dumps(ctx.tools('bedrock', cache=True)),\n"
        "    'claude_sys': json.dumps(\n"
        "        ctx.system_blocks(\n"
        "            'Host',\n"
        "            provider='claude',\n"
        "            cache=True,\n"
        "            unlocked_skills={\n"
        "                'optimization_prompt_compressor',\n"
        "                'monitoring_token_limiter',\n"
        "            },\n"
        "        )\n"
        "    ),\n"
        "    'prompt': ctx.prompt,\n"
        "    'fp_openai': ctx.prefix_fingerprint('Host', provider='openai'),\n"
        "    'fp_gemini': ctx.prefix_fingerprint('Host', provider='gemini'),\n"
        "}\n"
        "print(json.dumps(out, sort_keys=True))\n"
    )

    outputs = []
    for seed in ("1", "424242"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = seed
        proc = subprocess.run(
            [sys.executable, "-c", snippet],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        outputs.append(proc.stdout)

    assert outputs[0] == outputs[1]


def test_prompt_caching_edge_cases_gemini_strict_and_empty_blocks():
    ctx = SkillContext(
        skills=["optimization/prompt_compressor"],
        mode="tools_only",
    )
    # Empty system + tools_only -> [] when no unlocked skills, [Block 1] when unlocked
    assert ctx.system_blocks("", provider="claude", cache=True) == []
    unlocked_only = ctx.system_blocks(
        "",
        provider="claude",
        cache=True,
        unlocked_skills=["optimization_prompt_compressor"],
    )
    assert len(unlocked_only) == 1
    assert "cache_control" not in unlocked_only[0]

    # openai_responses strict=True forwards cleanly through tools() and prefix_fingerprint()
    strict_tools = ctx.tools("openai_responses", cache=True, strict=True)
    assert strict_tools[0]["strict"] is True
    assert ctx.prefix_fingerprint(
        "Host", provider="openai_responses", strict=True
    ) != ctx.prefix_fingerprint("Host", provider="openai_responses", strict=False)

    # Non-string cache_ttl and unknown unlocked skill fail closed
    with pytest.raises(ValueError, match="non-empty string"):
        ctx.tools("claude", cache=True, cache_ttl=True)  # type: ignore[arg-type]
    with pytest.raises(FileNotFoundError):
        ctx.system_blocks("Host", unlocked_skills=["nonexistent/missing_skill"])

    # Gemini tools(..., cache=True) works when google-genai is installed
    pytest.importorskip("google.genai")
    gem_tools = ctx.tools("gemini", cache=True)
    assert len(gem_tools) == 1
    assert (
        gem_tools[0].function_declarations[0].name == "optimization_prompt_compressor"
    )
