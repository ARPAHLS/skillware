# SPDX-License-Identifier: MIT
"""Preview repository checks offline with a sample profile or a local Markdown file."""

import argparse
from pathlib import Path

from skillware.core.loader import SkillLoader

SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "tests/fixtures/issue_resolver/sample_profile.md"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", nargs="?", type=Path, default=SAMPLE)
    path = parser.parse_args().profile
    skill = SkillLoader.load_skill("dev_tools/issue_resolver")["class"]()
    prepared = skill.execute(
        {
            "action": "prepare",
            "issue_url": "https://github.com/ARPAHLS/skillware/issues/275",
        }
    )
    print("Discovery order (no requests made):")
    for url in prepared["repository"]["profile_urls"]:
        print(url)

    markdown = path.read_text(encoding="utf-8")
    report = skill.execute(
        {"action": "validate_repository_profile", "profile_markdown": markdown}
    )
    print("Structurally valid:", report["valid"])
    if report["missing_recommended_headings"]:
        print("Missing headings:", ", ".join(report["missing_recommended_headings"]))
    for issue in report["syntax_issues"]:
        print(issue)

    loaded = skill.execute(
        {
            "action": "load_repository_profile",
            "profile_source": str(path),
            "profile_markdown": markdown,
        }
    )
    if loaded["status"] != "ready":
        parser.error(loaded["message"])
    profile = loaded["profile_context"]
    print("Local source:", profile["provenance"]["source"])
    print("Parse status:", profile["parse_status"])
    checklist = {"action": "stage_checklist", "stage": "verify"}
    baseline = skill.execute(checklist)
    preview = skill.execute({**checklist, "repository_profile": profile})
    print(
        "Profile applied:",
        baseline["profile_applied"],
        "->",
        preview["profile_applied"],
    )
    unchanged = all(preview[key] == baseline[key] for key in ("steps", "conditionals"))
    print("Universal checks unchanged:", unchanged)
    print("Repository guidance (preview only, no checks executed):")
    for key in ("repository_profile_steps", "repository_profile_conditionals"):
        for block in preview.get(key, []):
            print(block)


if __name__ == "__main__":
    main()
