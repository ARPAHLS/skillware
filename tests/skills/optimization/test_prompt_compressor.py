# SPDX-License-Identifier: MIT
"""Stress / edge-case tests for the prompt compressor.

Core contract tests live in skills/optimization/prompt_compressor/test_skill.py.
Nothing here takes a `skill` fixture: every test builds its own skill through
the helpers below, so the full load -> execute flow runs each time.
"""

import json
import time
import warnings
import pytest
from skillware.core.loader import SkillLoader

old_skill_path = "optimization/prompt_rewriter"
new_skill_path = "optimization/prompt_compressor"


# ----- Helpers -----


def get_skill():
    with pytest.warns(DeprecationWarning):
        old_bundle = SkillLoader.load_skill(old_skill_path)
    new_bundle = SkillLoader.load_skill(new_skill_path)
    assert old_bundle["manifest"]["name"] == new_bundle["manifest"]["name"]
    return new_bundle["module"].PromptCompressor()


def run_deduplicate_rules(**params):
    skill = get_skill()
    return skill.execute({"action": "deduplicate_rules", **params})


def analyze(text):
    skill = get_skill()
    return skill.execute({"action": "analyze_prompt_density", "text": text})


def compress(text, mode="balanced", **extra):
    skill = get_skill()
    return skill.execute(
        {"action": "compress_prompt", "text": text, "mode": mode, **extra}
    )


def _verbose_prompt(n=40):
    # Unique lines, so aggressive dedupe doesn't skew the numbers.
    return "\n\n\n".join(
        f"Section {i}:   Please make sure to carefully review the data in order to "
        f"ensure that the report is accurate,  and kindly note that the results for "
        f"item {i} are able to change due to the fact that a number of inputs vary."
        for i in range(n)
    )


# ----- 1. Large prompts -----


@pytest.mark.parametrize(
    "mode", ["lossless", "balanced", "aggressive", "cache_optimized"]
)
def test_large_prompt_all_modes(mode):
    text = _verbose_prompt(1500)

    start = time.perf_counter()
    r = compress(text, mode)
    elapsed = time.perf_counter() - start

    assert r["status"] == "ready"
    assert r["compressed_tokens"] <= r["original_tokens"]
    assert r["tokens_saved"] == r["original_tokens"] - r["compressed_tokens"]
    assert elapsed < 30  # generous ceiling, catches pathological regex/loop blowups


def test_estimate_tokens_handles_literal_special_tokens():
    pytest.importorskip("tiktoken")
    compressor = get_skill()
    text = "Hello <|endoftext|> world"
    expected = len(compressor.encoding.encode(text, disallowed_special=()))
    assert compressor._estimate_tokens(text) == expected


def test_large_prompt_savings_are_monotonic_across_modes():
    text = _verbose_prompt(1500)
    lossless = compress(text, "lossless")
    balanced = compress(text, "balanced")
    aggressive = compress(text, "aggressive")

    assert (
        lossless["compressed_tokens"]
        > balanced["compressed_tokens"]
        > aggressive["compressed_tokens"]
    )


def test_large_prompt_lossless_is_idempotent():
    text = _verbose_prompt(500)
    first = compress(text, "lossless")["compressed_text"]
    second = compress(first, "lossless")["compressed_text"]
    assert first == second


def test_large_single_line_prompt():
    text = "Please make sure to review this in order to help. " * 3000
    r = compress(text, "balanced")

    assert r["status"] == "ready"
    assert "Please" not in r["compressed_text"]
    assert "make sure to" not in r["compressed_text"].lower()
    assert "in order to" not in r["compressed_text"]
    assert r["tokens_saved"] > 0


def test_large_prompt_with_many_duplicate_lines_collapses_in_aggressive():
    line = "Keep your answer short and clear."
    r = compress("\n".join([line] * 2000), "aggressive")

    assert r["status"] == "ready"
    assert r["compressed_text"].split("\n").count(line) == 1


def test_large_prompt_preserves_every_protected_span():
    n = 300
    blocks = [
        f"Please make sure to check item {i}.\n"
        f"```python\nx_{i} = {i}\n```\n"
        f"See https://example.com/p{i}?a=1 or mail user{i}@example.com for {{{{var_{i}}}}}."
        for i in range(n)
    ]
    r = compress("\n\n".join(blocks), "aggressive")
    out = r["compressed_text"]

    assert r["status"] == "ready"
    assert r["protected_blocks_count"] >= n * 4
    for i in range(n):
        assert f"```python\nx_{i} = {i}\n```" in out
        assert f"https://example.com/p{i}?a=1" in out
        assert f"user{i}@example.com" in out
        assert f"{{{{var_{i}}}}}" in out
    assert not any("\ue000" <= ch <= "\ue005" for ch in out)


def test_large_prompt_density_analysis():
    r = analyze(_verbose_prompt(500))
    savings = r["potential_savings"]

    assert r["status"] == "ready"
    assert r["total_tokens"] == r["structural_tokens"] + r["semantic_tokens"]
    assert 0.0 <= r["information_density"] <= 1.0
    assert (
        savings["lossless"]["tokens_saved"]
        <= savings["balanced"]["tokens_saved"]
        <= savings["aggressive"]["tokens_saved"]
    )


def test_large_rule_list_deduplication():
    rules = []
    for i in range(1000):
        rules.append(f"Always cite source {i % 25}")
        rules.append(f"Never reveal secret {i % 25}")

    r = run_deduplicate_rules(rules=rules)

    assert r["status"] == "ready"
    assert r["original_rule_count"] == 2000
    assert r["final_rule_count"] == 50
    assert r["tokens_saved"] > 0
    assert all(x.startswith("Always") for x in r["deduplicated_rules"][:25])
    assert all(x.startswith("Never") for x in r["deduplicated_rules"][25:])


def test_punctuation_only_rule_dropped():
    rules = ["Please!", "Be concise."]
    r = run_deduplicate_rules(rules=rules)
    assert r["deduplicated_rules"] == ["Be concise."]
    assert r["final_rule_count"] == 1


def test_large_numbered_rule_string_collapses_to_one():
    rules = "\n".join(f"{i}. Be concise" for i in range(1, 501))
    r = run_deduplicate_rules(rules=rules)

    assert r["deduplicated_rules"] == ["Be concise."]
    assert r["original_rule_count"] == 500
    assert r["final_rule_count"] == 1


def test_bullet_only_rule_is_dropped_but_counted():
    r = run_deduplicate_rules(rules=["- ", "Be kind"])

    assert r["deduplicated_rules"] == ["Be kind."]
    assert r["original_rule_count"] == 2
    assert r["final_rule_count"] == 1


# ----- 2. mode=None and other bad inputs -----


def test_mode_none_returns_error():
    r = compress("Please review this code.", mode=None)

    assert r["status"] == "error"
    assert "mode" in r["error"]


@pytest.mark.parametrize("bad_mode", ["", "   ", 123, ["balanced"]])
def test_mode_empty_or_non_string_returns_error(bad_mode):
    r = compress("Please review this code.", mode=bad_mode)

    assert r["status"] == "error"
    assert "mode must be a non-empty string" in r["error"]


def test_unknown_mode_returns_error():
    r = compress("Please review this code.", mode="turbo")

    assert r["status"] == "error"
    assert "mode must be one of" in r["error"]


def test_mode_is_case_insensitive():
    lower = compress("Please review this code.", mode="aggressive")
    upper = compress("Please review this code.", mode="AGGRESSIVE")

    assert upper["status"] == "ready"
    assert upper["compressed_text"] == lower["compressed_text"]


@pytest.mark.parametrize(
    "deprecated, replacement",
    [("low", "lossless"), ("medium", "balanced"), ("high", "aggressive")],
)
def test_deprecated_modes_warn_and_match_replacement(deprecated, replacement):
    text = _verbose_prompt(5)

    with pytest.warns(DeprecationWarning):
        old = compress(text, deprecated)
    new = compress(text, replacement)

    assert old["status"] == "ready"
    assert old["compressed_text"] == new["compressed_text"]
    assert old["agent_hint"]["deprecated_mode"] == deprecated
    assert new["agent_hint"]["deprecated_mode"] is None


@pytest.mark.parametrize("bad_text", [None, 42, ["a"], "", "   \n\t"])
def test_compress_rejects_empty_or_non_string_text(bad_text):
    r = compress(bad_text, "balanced")

    assert r["status"] == "error"
    assert r["error"] == "text cannot be empty."


def test_invalid_action_returns_error():
    skill = get_skill()
    r = skill.execute({"action": "explode", "text": "hello"})

    assert r["status"] == "error"
    assert "action must be one of" in r["error"]


def test_sentinel_characters_in_input_are_stripped():
    r = compress("Please  use \ue0000\ue001 the \ue004 thing \ue003 now.", "aggressive")

    assert r["status"] == "ready"
    assert not any("\ue000" <= ch <= "\ue005" for ch in r["compressed_text"])


# ----- 3. target_tokens >= original_tokens -----


def test_target_at_or_above_original_uses_requested_mode_only():
    text = _verbose_prompt()
    base = compress(text, "balanced")
    original = base["original_tokens"]

    for target in (original, original + 1, original * 10):
        r = compress(text, "balanced", target_tokens=target)
        hint = r["agent_hint"]

        assert r["status"] == "ready"
        assert r["compressed_text"] == base["compressed_text"]
        assert r["compressed_tokens"] <= target
        assert hint["target_tokens"] == target
        assert hint["target_met"] is True
        assert hint["stages_applied"] == []  # staged escalation skipped


def test_target_above_original_does_not_escalate_to_aggressive():
    text = _verbose_prompt()
    r = compress(text, "lossless", target_tokens=10**6)

    assert r["compressed_text"] == compress(text, "lossless")["compressed_text"]
    assert r["agent_hint"]["lossy"] is False
    assert r["agent_hint"]["target_met"] is True


def test_target_above_original_keeps_aggressive_lossy_flag():
    text = _verbose_prompt()
    r = compress(text, "aggressive", target_tokens=10**6)

    assert r["compressed_text"] == compress(text, "aggressive")["compressed_text"]
    assert r["agent_hint"]["lossy"] is True


def test_target_one_below_original_enters_staged_path():
    text = _verbose_prompt()
    original = compress(text, "balanced")["original_tokens"]

    r = compress(text, "balanced", target_tokens=original - 1)
    hint = r["agent_hint"]

    assert r["status"] == "ready"
    assert hint["target_met"] is True
    assert hint["stages_applied"] == ["balanced"]
    assert r["compressed_tokens"] <= original - 1


def test_target_on_already_lean_prompt_returns_text_unchanged():
    text = "Summarize this report in three bullets."
    original = compress(text, "balanced")["original_tokens"]

    r = compress(text, "balanced", target_tokens=original)

    assert r["status"] == "ready"
    assert r["compressed_text"] == text
    assert r["tokens_saved"] == 0
    assert r["agent_hint"]["target_met"] is True


def test_no_target_reports_target_met_none():
    r = compress(_verbose_prompt(5), "balanced")

    assert r["agent_hint"]["target_tokens"] is None
    assert r["agent_hint"]["target_met"] is None
    assert r["agent_hint"]["stages_applied"] == []


# ----- 4. Raw JSON protection (aggressive stage) -----


def test_raw_json_object_survives_aggressive():
    blob = '{"msg": "just really the very best!!", "n": 1}'
    r = compress(
        f"Return the result just really as JSON: {blob} for the user!!", "aggressive"
    )

    assert r["status"] == "ready"
    assert blob in r["compressed_text"]
    assert r["compressed_text"] == f"Return result as JSON: {blob} for user"


def test_raw_json_array_survives_aggressive():
    text = 'Allowed values: ["just", "the", "very"] only.'
    r = compress(text, "aggressive")

    assert r["compressed_text"] == text


def test_nested_json_survives_aggressive():
    blob = '{"a": {"b": [1, 2, "the end!!"], "c": "just really"}}'
    r = compress(f"Please parse {blob} now.", "aggressive")

    assert blob in r["compressed_text"]


def test_json_containing_url_is_restored_fully():
    blob = '{"link": "https://example.com/x?a=1", "note": "just the best"}'
    r = compress(f"Send {blob} to the server.", "aggressive")
    out = r["compressed_text"]

    assert blob in out
    assert not any("\ue000" <= ch <= "\ue005" for ch in out)


def test_unparseable_braces_are_not_protected():
    r = compress("Use {just really the} thing.", "aggressive")

    assert r["status"] == "ready"
    assert "just" not in r["compressed_text"]
    assert "really" not in r["compressed_text"]


def test_many_json_blobs_in_one_prompt():
    blobs = [f'{{"id": {i}, "tag": "just the very best!!"}}' for i in range(200)]
    r = compress("\n".join(f"Item {b}" for b in blobs), "aggressive")

    assert r["status"] == "ready"
    for b in blobs:
        assert b in r["compressed_text"]


@pytest.mark.parametrize(
    "mode", ["lossless", "balanced", "aggressive", "cache_optimized"]
)
def test_raw_json_survives_every_mode(mode):
    blob = '{"msg": "Please   just  really the very best , ok!!", "n": 1}'
    r = compress(f"Send {blob} to the server.", mode)

    assert blob in r["compressed_text"]


def test_deeply_nested_brackets_do_not_crash():
    r = compress("[" * 5000 + " Please review this.", "aggressive")
    assert r["status"] == "ready"


# ----- 5. Multi-adapter schema checks -----

ADAPTERS = ["to_claude_tool", "to_gemini_tool", "to_openai_tool"]
ACTIONS = {"compress_prompt", "analyze_prompt_density", "deduplicate_rules"}
NEW_MODES = {"lossless", "balanced", "aggressive", "cache_optimized"}


def _to_dict(tool):
    if isinstance(tool, dict):
        return tool
    if hasattr(tool, "model_dump"):  # google-genai (pydantic)
        return tool.model_dump(mode="json", exclude_none=True)
    if hasattr(type(tool), "to_dict"):  # proto-plus (google-generativeai)
        return type(tool).to_dict(tool)
    raise TypeError(f"Unsupported tool type: {type(tool)!r}")


def _function_of(tool):
    d = _to_dict(tool)
    if "function_declarations" in d:  # Gemini wrapper
        return d["function_declarations"][0]
    return d.get("function", d)  # OpenAI wraps in "function"


def _schema_of(tool):
    fn = _function_of(tool)
    return fn.get("input_schema") or fn.get("parameters") or {}


def _is_object_schema(schema):
    t = schema.get("type") or schema.get("type_")
    return str(t).lower() == "object" or t == 6  # 6 = proto enum value for OBJECT


def _build_tool(adapter_name, skill_path):
    adapter = getattr(SkillLoader, adapter_name, None)
    if adapter is None:
        pytest.skip(f"SkillLoader has no {adapter_name}")

    with warnings.catch_warnings():
        if skill_path == old_skill_path:
            # Alias is loaded on purpose here; the new path stays strict.
            warnings.simplefilter("ignore", DeprecationWarning)
        bundle = SkillLoader.load_skill(skill_path)
        return adapter(bundle)


@pytest.mark.parametrize("skill_path", [old_skill_path, new_skill_path])
@pytest.mark.parametrize("adapter_name", ADAPTERS)
def test_adapter_schema_is_valid(adapter_name, skill_path):
    tool = _build_tool(adapter_name, skill_path)
    fn = _function_of(tool)
    schema = _schema_of(tool)
    props = schema.get("properties", {})

    json.dumps(_to_dict(tool))  # must be serializable
    assert fn.get("name")
    assert fn.get("description")
    assert _is_object_schema(schema)
    for key in ("action", "text", "mode", "target_tokens", "rules"):
        assert key in props, f"{adapter_name}: '{key}' missing from schema"

    action_enum = props["action"].get("enum")
    if action_enum:
        assert ACTIONS <= set(action_enum)
    mode_enum = props["mode"].get("enum")
    if mode_enum:
        assert NEW_MODES <= set(mode_enum)


@pytest.mark.parametrize("adapter_name", ADAPTERS)
def test_adapters_agree_for_old_and_new_skill_paths(adapter_name):
    old_tool = _build_tool(adapter_name, old_skill_path)
    new_tool = _build_tool(adapter_name, new_skill_path)

    assert _function_of(old_tool).get("name") == _function_of(new_tool).get("name")
    assert set(_schema_of(old_tool).get("properties", {})) == set(
        _schema_of(new_tool).get("properties", {})
    )


def test_adapters_expose_the_same_properties():
    schemas = []
    for name in ADAPTERS:
        if getattr(SkillLoader, name, None) is None:
            continue
        schemas.append(
            set(_schema_of(_build_tool(name, new_skill_path)).get("properties", {}))
        )

    if len(schemas) < 2:
        pytest.skip("fewer than two adapters available")
    assert all(s == schemas[0] for s in schemas)
