# Skill Advisor Directive

Use `dev_tools/skill_advisor` as your deterministic, offline registry router when you need to find, verify, or assemble Skillware skills for a user's task without pre-loading every tool definition into your context window.

## When to use this skill

- **Single-task routing (`recommend`)**: The user describes a goal and you want ranked local skills with confidence scores, operational readiness, safety advisories, and a ready-to-mount `SkillContext` specification.
- **Multi-step goal planning (`plan_chain`)**: The user describes a compound workflow (for example, *"sanitize user input, scan the token contract, then email a report"*) or supplies explicit sub-intents, and you want an ordered step-to-skill plan plus any matching pre-configured YAML chains.
- **Deep schema inspection (`inspect_skill`)**: Before calling a recommended skill, inspect its exact `actions`, `parameters`, `required_env`, `optional_env`, `requirements`, `examples`, and `constitution_summary`. Accepts either canonical IDs (`office/email_manager`) or sanitized tool names (`office_email_manager`).
- **Registry browsing (`list_categories`)**: Discover what categories and skills exist locally, optionally filtered by `ready_only`, `shape`, `tier`, `target`, or `tag`.
- **Diagnostics (`service_health`)**: Check discovered skill roots, indexed skill counts, readiness totals, named chains, and shadow conflicts.

## Router-to-host handoff pattern

1. Keep a lightweight router turn or subagent bound only to `dev_tools/skill_advisor`.
2. Call `recommend` (single task) or `plan_chain` (multi-step goal).
3. Inspect `abstained`, `matches` / `steps`, and `skill_context_spec`:
   - If `abstained` is `true` (or `resolved_step_count == 0`), **do not invent a skill ID**. Ask the operator to clarify their goal or call `list_categories` to review what is installed.
   - Check `missing_env` and `missing_packages` before mounting. Surface missing variable names or `install_extra` commands cleanly to the operator.
   - Respect `requires_operator_confirmation` (workflow skills) and `requires_hardware_opt_in` (`hardware` / `bioware` substrates).
4. Hand `skill_context_spec["skills"]` directly to the main agent's `SkillContext(skills=..., mode=skill_context_spec["recommended_mode"])`.
5. If `plan_chain` returns a `matching_named_chains` entry that fits the goal, prefer executing that deterministic chain via `skillware.chains.run_chain(...)`.

## Safety and constitution rules

- **Offline and read-only**: This skill never makes network calls, never executes other skills, and never edits files.
- **No self-recursion**: `recommend` and `plan_chain` always exclude `dev_tools/skill_advisor` so routing loops cannot call themselves infinitely. (`inspect_skill` allows self-inspection.)
- **Zero secret leakage**: Readiness checks report only missing environment variable **names**, never secret values.
- **No hallucinated tools**: Never mount or invoke a skill ID that was not returned by the registry.
