from skillware.cli import (
    _discover_skills,
    _resolve_pytest_targets,
    _parse_examples_index,
    _load_examples_index,
    _example_counts_by_skill,
    _example_github_url,
    _parse_nav,
    _NAV_EXIT,
    _NAV_BACK,
    cmd_list,
    cmd_examples,
    cmd_interactive,
    cmd_test,
    _short_description,
    cmd_help,
    cmd_paths,
    cmd_paths_submenu,
    cmd_doctor,
    cmd_doctor_install,
    cmd_info,
    cmd_theme_picker,
    cmd_theme,
)

import importlib.util

import pytest

from skillware.core.config import clear_config_cache


@pytest.fixture
def isolated_theme_environment(tmp_path, monkeypatch):
    """Keep theme reads and writes away from the user's real configuration."""
    repo = tmp_path / "repo"
    repo.mkdir()
    config_dir = tmp_path / "global-config"
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(config_dir))
    clear_config_cache()
    yield repo, config_dir
    clear_config_cache()


def test_discover_skills_returns_skills(tmp_path):
    # Create a fake skill directory structure
    skill_dir = tmp_path / "office" / "pdf_form_filler"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").touch()

    manifest = skill_dir / "manifest.yaml"
    manifest.write_text(
        "name: office/pdf_form_filler\n"
        "version: 0.1.0\n"
        "description: Fills PDF forms.\n"
        "requirements:\n"
        "  - pymupdf\n"
    )

    skills = _discover_skills(tmp_path)

    assert len(skills) == 1
    assert skills[0]["id"] == "office/pdf_form_filler"
    assert skills[0]["version"] == "0.1.0"


def test_discover_skills_empty_directory(tmp_path):
    # No skills created, directory is empty
    skills = _discover_skills(tmp_path)

    assert skills == []


def test_discover_skills_nonexistent_override_falls_back(tmp_path, monkeypatch):
    # An override path that does not exist should be ignored
    # and fall back to other roots without crashing
    monkeypatch.chdir(tmp_path)
    fake_path = tmp_path / "nonexistent"

    # Should not raise, just return empty list since no roots have skills
    skills = _discover_skills(fake_path)
    assert skills == []


def test_discover_skills_missing_optional_fields(tmp_path):
    # Manifest with only required fields, no version, description or requirements
    skill_dir = tmp_path / "office" / "minimal_skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").touch()

    manifest = skill_dir / "manifest.yaml"
    manifest.write_text("name: minimal_skill\n")

    skills = _discover_skills(tmp_path)

    assert len(skills) == 1
    assert skills[0]["version"] == "?"
    assert skills[0]["description"] == ""
    assert skills[0]["requirements"] == ""


def test_discover_skills_ignores_deeply_nested_manifest(tmp_path):
    # manifest.yaml three levels deep should not be picked up
    skill_dir = tmp_path / "office" / "pdf_form_filler" / "extra"
    skill_dir.mkdir(parents=True)

    manifest = skill_dir / "manifest.yaml"
    manifest.write_text("name: should_not_appear\nversion: 0.1.0\n")

    skills = _discover_skills(tmp_path)

    assert skills == []


def test_discover_skills_includes_issuer(tmp_path):
    # Manifest with issuer github handle
    skill_dir = tmp_path / "office" / "pdf_form_filler"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").touch()

    manifest = skill_dir / "manifest.yaml"
    manifest.write_text(
        "name: office/pdf_form_filler\n"
        "version: 0.1.0\n"
        "description: Fills PDF forms.\n"
        "issuer:\n"
        "  name: Ross Peili\n"
        "  github: rosspeili\n"
    )

    skills = _discover_skills(tmp_path)

    assert skills[0]["issuer"] == "rosspeili"


def test_discover_skills_issuer_falls_back_to_name(tmp_path):
    # Manifest with issuer name but no github handle
    skill_dir = tmp_path / "office" / "pdf_form_filler"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").touch()

    manifest = skill_dir / "manifest.yaml"
    manifest.write_text(
        "name: office/pdf_form_filler\n"
        "version: 0.1.0\n"
        "description: Fills PDF forms.\n"
        "issuer:\n"
        "  name: Ross Peili\n"
    )

    skills = _discover_skills(tmp_path)

    assert skills[0]["issuer"] == "Ross Peili"


def test_cmd_list_filter_by_category(tmp_path):
    # Only skills matching the category should appear
    import io
    from rich.console import Console

    for category, name in [
        ("office", "pdf_form_filler"),
        ("finance", "wallet_screening"),
    ]:
        skill_dir = tmp_path / category / name
        skill_dir.mkdir(parents=True)
        (skill_dir / "skill.py").touch()
        (skill_dir / "manifest.yaml").write_text(
            f"name: {category}/{name}\nversion: 0.1.0\ndescription: Test.\n"
        )

    buf = io.StringIO()
    cmd_list(
        skills_root_override=tmp_path,
        category_filter="office",
        console=Console(file=buf, force_terminal=False),
    )

    output = buf.getvalue()
    assert "office" in output
    assert "finance" not in output


def test_short_description_uses_short_description_field():
    """short_description field takes priority over description."""
    data = {
        "short_description": "Short one.",
        "description": "This is a much longer description that should not appear.",
    }
    assert _short_description(data) == "Short one."


def test_short_description_truncates_at_80_chars():
    """short_description longer than 80 chars should be truncated with …"""
    data = {"short_description": "A" * 90}
    result = _short_description(data)
    assert len(result) == 81  # 80 + "…"
    assert result.endswith("…")


def test_short_description_falls_back_to_first_sentence():
    """Without short_description, use first sentence of description."""
    data = {"description": "First sentence. Second sentence follows."}
    assert _short_description(data) == "First sentence."


def test_short_description_empty_manifest():
    """Empty manifest should return empty string."""
    assert _short_description({}) == ""


def test_cmd_interactive_exits_on_q(monkeypatch):
    """Entering q should exit cleanly."""
    import io
    from rich.console import Console

    monkeypatch.setattr("builtins.input", lambda _: "q")
    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))
    assert "Bye" in buf.getvalue()


def test_cmd_interactive_unknown_command(monkeypatch):
    """Unknown command should print error then exit on q."""
    import io
    from rich.console import Console

    responses = iter(["unknown_cmd", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))
    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))
    assert "Unknown command" in buf.getvalue()


def test_cmd_interactive_list_dispatch(tmp_path, monkeypatch):
    """Entering 2 or list should dispatch to cmd_list."""
    import io
    from rich.console import Console

    skill_dir = tmp_path / "office" / "test_skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").touch()
    (skill_dir / "manifest.yaml").write_text(
        "name: test_skill\nversion: 0.1.0\ndescription: Test.\n"
        "short_description: Test skill.\n"
    )

    responses = iter(["2", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))
    monkeypatch.chdir(tmp_path)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)
    cmd_interactive(console=console)

    output = buf.getvalue()
    assert "test_skill" in output


def test_main_module_invocation():
    """python -m skillware should be importable and callable."""
    import skillware.__main__  # noqa: F401 — just verify it imports cleanly
    from skillware.__main__ import main

    assert callable(main)


def test_cmd_help_includes_list_examples(capsys):
    """cmd_help should include category, test, and issuer examples."""
    import io
    from rich.console import Console

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)
    cmd_help(console=console)

    output = buf.getvalue()
    assert "Topics" in output
    assert "skills" in output
    assert "--category" in output
    assert "skillware test" in output or "test" in output
    assert "skillware examples" in output or "examples" in output


def test_interactive_help_dispatches_to_cmd_help(monkeypatch):
    """Interactive menu option 7 / help opens topic submenu."""
    import io
    from rich.console import Console

    responses = iter(["7", "1", "", "b", "0"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)
    cmd_interactive(console=console)

    output = buf.getvalue()
    assert "Skills" in output
    assert "--category" in output
    assert "--issuer" in output


def test_builtin_theme_palettes_match_intended_roles():
    import skillware.cli as cli

    assert set(cli.THEMES) == {"pastel", "ocean", "mono"}

    pastel = cli.THEMES["pastel"]
    assert pastel.heading_style == "bold #C7CEEA"
    assert pastel.menu_style == "#FFDAC1"
    assert pastel.gradient_mid == (0x79, 0xB6, 0xD8)

    ocean = cli.THEMES["ocean"]
    for red, green, blue in (
        ocean.gradient_start,
        ocean.gradient_mid,
        ocean.gradient_end,
    ):
        assert blue > red
        assert blue >= green

    mono = cli.THEMES["mono"]
    for red, green, blue in (
        mono.gradient_start,
        mono.gradient_mid,
        mono.gradient_end,
    ):
        assert red == green == blue


@pytest.mark.parametrize("theme_name", ["pastel", "ocean", "mono"])
def test_builtin_theme_smoke_render(theme_name, isolated_theme_environment):
    import io

    from rich.console import Console

    import skillware.cli as cli
    from skillware.core.config import save_global_presentation_theme

    save_global_presentation_theme(theme_name)
    buf = io.StringIO()
    cmd_help(console=Console(file=buf, force_terminal=False))

    palette = cli.THEMES[theme_name]
    assert cli._active_theme() == palette
    assert cli.TABLE_STYLE == palette.heading_style
    assert cli.MENU_STYLE == palette.menu_style
    assert cli.ERROR_STYLE == f"bold {palette.error_color}"
    assert cli._gradient_splash_text(("TEST",)).plain == "TEST\n"
    assert "Topics" in buf.getvalue()


@pytest.mark.parametrize("theme_name", ["pastel", "ocean", "mono"])
def test_mail_submenu_uses_active_theme(theme_name, isolated_theme_environment):
    import io

    from rich.console import Console

    import skillware.cli_mail as cli_mail
    from skillware.cli_theme import THEMES
    from skillware.core.config import save_global_presentation_theme

    save_global_presentation_theme(theme_name)
    buf = io.StringIO()

    assert (
        cli_mail.cmd_mail_submenu(
            console=Console(file=buf, force_terminal=False),
            input_fn=lambda _prompt: "b",
        )
        is None
    )

    palette = THEMES[theme_name]
    assert cli_mail.TABLE_STYLE == palette.heading_style
    assert cli_mail.ID_STYLE == palette.id_style
    assert cli_mail.MENU_STYLE == palette.menu_style
    assert cli_mail.ERROR_STYLE == f"bold {palette.error_color}"
    assert "Mail settings" in buf.getvalue()


def test_theme_picker_persists_and_preserves_global_config(
    isolated_theme_environment,
):
    import io

    import yaml
    from rich.console import Console

    import skillware.cli as cli

    _repo, config_dir = isolated_theme_environment
    config_path = config_dir / "config.yaml"
    config_dir.mkdir()
    config_path.write_text(
        "paths:\n  project: auto\nchains:\n  default: []\n",
        encoding="utf-8",
    )
    responses = iter(["unknown", "2"])
    buf = io.StringIO()

    assert (
        cmd_theme_picker(
            console=Console(file=buf, force_terminal=False),
            input_fn=lambda _prompt: next(responses),
        )
        is None
    )

    saved = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert saved["presentation"]["theme"] == "ocean"
    assert saved["paths"] == {"project": "auto"}
    assert saved["chains"] == {"default": []}
    assert cli.TABLE_STYLE == cli.THEMES["ocean"].heading_style
    assert "Unknown theme: 'unknown'" in buf.getvalue()
    assert "Saved global theme 'ocean'" in buf.getvalue()


def test_interactive_theme_dispatches_and_refreshes(
    isolated_theme_environment, monkeypatch
):
    import io

    import yaml
    from rich.console import Console

    import skillware.cli as cli

    _repo, config_dir = isolated_theme_environment
    responses = iter(["4", "2", "3", "b", "q"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(responses))
    buf = io.StringIO()

    cmd_interactive(console=Console(file=buf, force_terminal=False))

    saved = yaml.safe_load((config_dir / "config.yaml").read_text(encoding="utf-8"))
    assert saved["presentation"]["theme"] == "mono"
    assert cli.TABLE_STYLE == cli.THEMES["mono"].heading_style
    assert "Current: pastel" in buf.getvalue()
    assert "Saved global theme 'mono'" in buf.getvalue()


def test_theme_picker_reports_project_override(isolated_theme_environment):
    import io

    import yaml
    from rich.console import Console

    from skillware.core.config import load_merged_config

    repo, config_dir = isolated_theme_environment
    (repo / ".skillware.yaml").write_text(
        "presentation:\n  theme: ocean\n",
        encoding="utf-8",
    )
    clear_config_cache()
    buf = io.StringIO()

    cmd_theme_picker(
        console=Console(file=buf, force_terminal=False),
        input_fn=lambda _prompt: "3",
    )

    global_config = yaml.safe_load(
        (config_dir / "config.yaml").read_text(encoding="utf-8")
    )
    assert global_config["presentation"]["theme"] == "mono"
    assert load_merged_config().presentation.theme == "ocean"
    assert "Project config keeps 'ocean' active" in buf.getvalue()


def test_version_flag(capsys):
    """skillware --version should print the installed version and exit."""
    import sys
    from skillware.cli import main

    monkeypatch_argv = sys.argv
    sys.argv = ["skillware", "--version"]
    try:
        with pytest.raises(SystemExit):
            main()
    finally:
        sys.argv = monkeypatch_argv

    captured = capsys.readouterr()
    assert "skillware" in captured.out.lower()


def _make_bundle(tmp_path, category, name, with_test=True):
    skill_dir = tmp_path / category / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").touch()
    (skill_dir / "manifest.yaml").write_text(
        f"name: {category}/{name}\nversion: 0.1.0\ndescription: Test.\n"
    )
    if with_test:
        (skill_dir / "test_skill.py").touch()
    return skill_dir


def test_resolve_pytest_targets_skill_id(tmp_path):
    _make_bundle(tmp_path, "office", "pdf_form_filler")
    targets, error = _resolve_pytest_targets(
        skills_root_override=tmp_path,
        skill_id="office/pdf_form_filler",
    )
    assert error is None
    assert targets == [tmp_path / "office" / "pdf_form_filler" / "test_skill.py"]


def test_resolve_pytest_targets_category(tmp_path):
    _make_bundle(tmp_path, "office", "pdf_form_filler")
    _make_bundle(tmp_path, "finance", "wallet_screening")
    targets, error = _resolve_pytest_targets(
        skills_root_override=tmp_path,
        category="office",
    )
    assert error is None
    assert targets == [tmp_path / "office"]


def test_resolve_pytest_targets_all_roots(tmp_path):
    _make_bundle(tmp_path, "office", "pdf_form_filler")
    targets, error = _resolve_pytest_targets(skills_root_override=tmp_path)
    assert error is None
    assert targets == [tmp_path]


def test_resolve_pytest_targets_missing_skill(tmp_path):
    targets, error = _resolve_pytest_targets(
        skills_root_override=tmp_path,
        skill_id="office/missing",
    )
    assert targets == []
    assert "No bundle test found" in error


def test_resolve_pytest_targets_skill_id_and_category_conflict():
    targets, error = _resolve_pytest_targets(
        skill_id="office/pdf_form_filler",
        category="office",
    )
    assert targets == []
    assert "not both" in error


def test_cmd_test_invokes_pytest(tmp_path, monkeypatch):
    import sys

    _make_bundle(tmp_path, "office", "pdf_form_filler")
    captured = {}

    def fake_run(cmd, check=False):
        captured["cmd"] = cmd

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr("skillware.cli.subprocess.run", fake_run)

    rc = cmd_test(
        skills_root_override=tmp_path,
        skill_id="office/pdf_form_filler",
    )
    assert rc == 0
    assert captured["cmd"][0] == sys.executable
    assert captured["cmd"][1:3] == ["-m", "pytest"]
    assert (
        str(tmp_path / "office" / "pdf_form_filler" / "test_skill.py")
        in captured["cmd"]
    )


def test_cmd_test_verbose_flag(tmp_path, monkeypatch):
    _make_bundle(tmp_path, "office", "pdf_form_filler")
    captured = {}

    def fake_run(cmd, check=False):
        captured["cmd"] = cmd

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr("skillware.cli.subprocess.run", fake_run)

    cmd_test(
        skills_root_override=tmp_path,
        skill_id="office/pdf_form_filler",
        verbose=True,
        no_header=True,
    )
    assert "-v" in captured["cmd"]
    assert "--no-header" in captured["cmd"]


def test_cmd_test_missing_bundle_returns_nonzero(tmp_path):
    rc = cmd_test(
        skills_root_override=tmp_path,
        skill_id="office/missing",
    )
    assert rc == 1


def test_main_test_subcommand_exits_with_cmd_test_code(monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setattr("skillware.cli.cmd_test", lambda **kwargs: 0)

    argv = sys.argv
    sys.argv = ["skillware", "test", "office/pdf_form_filler"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_interactive_test_dispatch(tmp_path, monkeypatch):
    """Entering 5 or test should dispatch to cmd_test."""
    import io
    from rich.console import Console

    _make_bundle(tmp_path, "office", "test_skill")
    captured = {}

    def fake_test(**kwargs):
        captured["called"] = True
        return 0

    monkeypatch.setattr("skillware.cli.cmd_test", fake_test)

    responses = iter(["5", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))

    assert captured.get("called") is True


def test_interactive_examples_dispatch(examples_readme, monkeypatch):
    """Entering examples should prompt and dispatch to cmd_examples."""
    import io
    from rich.console import Console

    captured = {}

    def fake_examples(**kwargs):
        captured["skill_id"] = kwargs.get("skill_id")
        return 0

    monkeypatch.setattr("skillware.cli.cmd_examples", fake_examples)

    responses = iter(["3", "", "0"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))

    assert captured.get("skill_id") is None


SAMPLE_EXAMPLES_README = (
    "# Examples\n\n"
    "## Runnable Scripts\n\n"
    "| Script | Skill ID | Provider | Required extra | Required env vars | Description |\n"
    "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
    "| `gemini_tos_evaluator.py` | `compliance/tos_evaluator` | Gemini | "
    "`[compliance_tos_evaluator]`, `[gemini]` | `GOOGLE_API_KEY` | Demo. |\n"
    "| `ollama_skills_test.py` | `finance/wallet_screening`, "
    "`office/pdf_form_filler` | Ollama | `[finance_wallet_screening]`, "
    "`[office_pdf_form_filler]` | None | Multi. |\n"
)


@pytest.fixture
def examples_readme(tmp_path, monkeypatch):
    readme = tmp_path / "examples" / "README.md"
    readme.parent.mkdir(parents=True)
    readme.write_text(SAMPLE_EXAMPLES_README, encoding="utf-8")
    monkeypatch.setattr("skillware.cli._examples_readme_path", lambda: readme)
    return readme


def test_parse_examples_index_handles_multi_skill_ids(examples_readme):
    rows = _parse_examples_index(examples_readme)
    assert len(rows) == 2
    assert rows[1]["skill_ids"] == [
        "finance/wallet_screening",
        "office/pdf_form_filler",
    ]


def test_example_counts_by_skill_includes_multi_skill_rows(examples_readme):
    rows = _parse_examples_index(examples_readme)
    counts = _example_counts_by_skill(rows)
    assert counts["compliance/tos_evaluator"] == 1
    assert counts["finance/wallet_screening"] == 1
    assert counts["office/pdf_form_filler"] == 1


def test_cmd_list_examples_column(tmp_path, examples_readme):
    import io
    from rich.console import Console

    _make_bundle(tmp_path, "compliance", "tos_evaluator")
    _make_bundle(tmp_path, "finance", "wallet_screening")
    _make_bundle(tmp_path, "office", "pdf_form_filler")
    _make_bundle(tmp_path, "data_engineering", "novelty_extractor")

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=200)
    cmd_list(
        skills_root_override=tmp_path,
        show_examples=True,
        console=console,
    )

    output = buf.getvalue()
    assert "EXAMPLES" in output
    assert "compliance" in output
    assert "finance" in output


def test_cmd_examples_lists_all_scripts(examples_readme):
    import io
    from rich.console import Console

    buf = io.StringIO()
    rc = cmd_examples(console=Console(file=buf, force_terminal=False, width=200))
    assert rc == 0
    output = buf.getvalue()
    assert "gemini_tos_evaluator.py" in output
    assert "ollama_skills_test.py" in output
    assert "Full notes:" in output
    assert "examples/README.md" in output


def test_cmd_examples_filters_by_skill_id(examples_readme):
    import io
    from rich.console import Console

    buf = io.StringIO()
    rc = cmd_examples(
        skill_id="compliance/tos_evaluator",
        console=Console(file=buf, force_terminal=False, width=200),
    )
    assert rc == 0
    output = buf.getvalue()
    assert "gemini_tos_evaluator.py" in output
    assert "ollama_skills_test.py" not in output


def test_example_github_url():
    url = _example_github_url("build_dataset_demo.py")
    assert url == (
        "https://github.com/ARPAHLS/skillware/blob/main/examples/build_dataset_demo.py"
    )


def test_cmd_examples_includes_github_links(examples_readme):
    import io
    from rich.console import Console

    buf = io.StringIO()
    cmd_examples(
        skill_id="compliance/tos_evaluator",
        console=Console(file=buf, force_terminal=False, width=220),
    )
    output = buf.getvalue()
    assert "gemini_tos_evaluator.py" in output
    assert "gemini" in output.lower()


def test_cmd_examples_unknown_skill_returns_nonzero(examples_readme):
    rc = cmd_examples(skill_id="compliance/missing")
    assert rc == 1


def test_load_examples_index_prefers_local_readme(examples_readme):
    rows, source = _load_examples_index()
    assert len(rows) == 2
    assert source == examples_readme


def test_load_examples_index_github_fallback(monkeypatch):
    monkeypatch.setattr("skillware.cli._examples_readme_path", lambda: None)

    class FakeResponse:
        text = SAMPLE_EXAMPLES_README

        def raise_for_status(self):
            return None

    monkeypatch.setattr(
        "skillware.cli.requests.get",
        lambda url, timeout: FakeResponse(),
    )

    rows, source = _load_examples_index()
    assert len(rows) == 2
    assert source == (
        "https://github.com/ARPAHLS/skillware/blob/main/examples/README.md"
    )


def test_load_examples_index_github_failure(monkeypatch):
    monkeypatch.setattr("skillware.cli._examples_readme_path", lambda: None)

    def raise_error(url, timeout):
        raise OSError("offline")

    monkeypatch.setattr("skillware.cli.requests.get", raise_error)

    rows, source = _load_examples_index()
    assert rows == []
    assert source is None


def test_main_examples_subcommand_exits_with_cmd_examples_code(monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setattr("skillware.cli.cmd_examples", lambda **kwargs: 0)

    argv = sys.argv
    sys.argv = ["skillware", "examples", "compliance/tos_evaluator"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_cmd_paths_shows_roots_and_tiers(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    root = tmp_path / "skills"
    root.mkdir()
    skill_dir = root / "office" / "demo"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").touch()
    (skill_dir / "manifest.yaml").write_text(
        "name: office/demo\nversion: 0.1.0\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    assert cmd_paths(console=console) == 0

    output = buf.getvalue()
    assert "Skill path resolution" in output
    assert "project" in output
    assert "bundled" in output
    assert str(root) in output or "skills" in output.lower()
    assert " 1 " in output or output.rstrip().endswith("1")


def test_cmd_help_includes_grouped_sections():
    import io
    from rich.console import Console

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)
    cmd_help(console=console)
    output = buf.getvalue()
    assert "Topics" in output
    assert "skills" in output
    assert "paths" in output
    assert "config" in output
    assert "context" in output
    assert "chains" in output
    assert "theme" in output
    assert "CLI usage examples" in output
    assert "skillware config show" in output
    assert "skillware context show" in output
    assert "skillware chain list" in output
    assert "skillware theme ocean" in output


def test_cmd_help_includes_paths_command():
    import io
    from rich.console import Console

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)
    cmd_help(console=console)
    output = buf.getvalue()
    assert "skillware paths" in output
    assert "skillware doctor" in output
    assert "coming soon" not in output.lower()


def test_main_paths_subcommand(monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setattr("skillware.cli.cmd_paths", lambda **kwargs: 0)

    argv = sys.argv
    sys.argv = ["skillware", "paths"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_interactive_paths_dispatches(monkeypatch):
    import io
    from rich.console import Console

    responses = iter(["4", "1", "1", "b", "b", "0"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    cmd_interactive(console=console)

    output = buf.getvalue()
    assert "Paths" in output
    assert "Skill path resolution" in output
    assert "not yet implemented" not in output.lower()


def test_parse_nav_exit_and_back():
    assert _parse_nav("0") == (None, _NAV_EXIT)
    assert _parse_nav("q") == (None, _NAV_EXIT)
    assert _parse_nav("quit") == (None, _NAV_EXIT)
    assert _parse_nav("b") == (None, _NAV_BACK)
    assert _parse_nav("back") == (None, _NAV_BACK)
    assert _parse_nav("list") == ("list", None)
    assert _parse_nav(None) == (None, _NAV_BACK)
    assert _parse_nav("") == ("", None)


def test_cmd_paths_submenu_edit_project(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    project_skills = tmp_path / "my-skills"
    project_skills.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "no-global"))

    responses = iter(["3", str(project_skills), "b"])
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    cmd_paths_submenu(console=console, input_fn=lambda _: next(responses))

    config_path = repo / ".skillware.yaml"
    assert config_path.is_file()
    assert str(project_skills.resolve()) in config_path.read_text(encoding="utf-8")


def test_cmd_paths_submenu_view_bundled(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    monkeypatch.chdir(tmp_path)
    responses = iter(["2", "b"])
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    cmd_paths_submenu(console=console, input_fn=lambda _: next(responses))
    output = buf.getvalue()
    assert "Bundled registry (read-only)" in output


def test_cmd_paths_submenu_edit_external(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    external = tmp_path / "external-skills"
    external.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "no-global"))

    responses = iter(["4", "a", str(external), "", "b"])
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    cmd_paths_submenu(console=console, input_fn=lambda _: next(responses))

    config_path = repo / ".skillware.yaml"
    assert config_path.is_file()
    assert str(external.resolve()) in config_path.read_text(encoding="utf-8")


def test_interactive_doctor_dispatches(monkeypatch):
    import io
    from rich.console import Console

    responses = iter(["6", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    cmd_interactive(console=console)

    output = buf.getvalue()
    assert "DEPS" in output
    assert "LOAD" in output
    assert "ENVS" in output
    assert "manifest requirements" in output.lower()


def test_cmd_doctor_reports_ok_skill(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    skill_dir = tmp_path / "skills" / "office" / "demo"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: office/demo\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class DemoSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    assert cmd_doctor(skill_id="office/demo", console=console) == 0

    output = buf.getvalue()
    assert "office/demo" in output
    assert " ok " in output or "ok" in output


def test_cmd_doctor_reports_missing_env_vars(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    skill_dir = tmp_path / "skills" / "finance" / "needs_key"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: finance/needs_key\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n"
        "env_vars:\n  ETHERSCAN_API_KEY:\n    required: true\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class NeedsKeySkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    assert cmd_doctor(skill_id="finance/needs_key", console=console) == 0

    output = buf.getvalue()
    assert "finance/needs_key" in output
    assert "ETHERSCAN_API_KEY" in output
    assert "Notice" in output


def test_cmd_doctor_reports_missing_deps(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    skill_dir = tmp_path / "skills" / "demo" / "needs_pkg"
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        "name: demo/needs_pkg\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n"
        "requirements:\n  - totally_missing_pkg_xyz\n",
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class NeedsPkgSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, package=None: None)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    assert cmd_doctor(skill_id="demo/needs_pkg", console=console) == 1

    output = buf.getvalue()
    assert "fail" in output
    assert "demo/needs_pkg" in output


def test_main_doctor_subcommand(monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setattr("skillware.cli.cmd_doctor", lambda **kwargs: 0)

    argv = sys.argv
    sys.argv = ["skillware", "doctor", "office/demo"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def _write_demo_skill(tmp_path, skill_id="office/demo", extra_manifest=""):
    category, name = skill_id.split("/")
    skill_dir = tmp_path / "skills" / category / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "manifest.yaml").write_text(
        f"name: {skill_id}\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n" + extra_manifest,
        encoding="utf-8",
    )
    (skill_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class DemoSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    return skill_dir


def test_cmd_paths_json_lists_tiers(tmp_path, monkeypatch, capsys):
    import json

    _write_demo_skill(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert cmd_paths(json_output=True) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["command"] == "paths"
    assert payload["roots"], "expected at least one resolved root"
    for entry in payload["roots"]:
        assert {"order", "tier", "path", "exists", "skill_count"} <= set(entry)
    assert "project" in {entry["tier"] for entry in payload["roots"]}
    assert {"project", "global", "loaded"} <= set(payload["config"])


def test_cmd_paths_json_without_roots_reports_empty_list(tmp_path, monkeypatch, capsys):
    import json

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "skillware.cli.get_skill_roots",
        lambda override=None, for_display=False: [],
    )

    assert cmd_paths(json_output=True) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["roots"] == []


def test_cmd_doctor_json_reports_healthy_skill(tmp_path, monkeypatch, capsys):
    import json

    _write_demo_skill(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert cmd_doctor(skill_id="office/demo", json_output=True) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["command"] == "doctor"
    assert payload["healthy"] is True
    assert payload["error"] is None
    assert payload["skills"][0]["id"] == "office/demo"
    assert payload["skills"][0]["schema"] == "ok"
    assert payload["summary"]["total"] == 1
    assert payload["summary"]["fatal_failures"] == 0


def test_cmd_doctor_json_marks_failures(tmp_path, monkeypatch, capsys):
    import json

    _write_demo_skill(
        tmp_path,
        skill_id="demo/needs_pkg",
        extra_manifest="requirements:\n  - totally_missing_pkg_xyz\n",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, package=None: None)

    assert cmd_doctor(skill_id="demo/needs_pkg", json_output=True) == 1
    payload = json.loads(capsys.readouterr().out)

    assert payload["healthy"] is False
    assert payload["skills"][0]["deps"] == "fail"
    assert payload["summary"]["fatal_failures"] == 1


def test_cmd_doctor_json_rejects_conflicting_filters(capsys):
    import json

    assert cmd_doctor(skill_id="office/demo", category="office", json_output=True) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is False
    assert payload["error"]


def test_cmd_doctor_install_json(tmp_path, monkeypatch, capsys):
    import json

    monkeypatch.chdir(tmp_path)

    rc = cmd_doctor_install(json_output=True)
    payload = json.loads(capsys.readouterr().out)

    assert rc in (0, 1)
    assert payload["command"] == "doctor"
    assert payload["mode"] == "install"
    assert isinstance(payload["healthy"], bool)
    assert {"unix", "windows"} <= set(payload["fix_commands"])
    assert isinstance(payload["issues"], list)


def test_main_doctor_json_flag_passes_through(monkeypatch):
    import sys
    from skillware.cli import main

    captured = {}

    def fake_doctor(**kwargs):
        captured.update(kwargs)
        return 0

    monkeypatch.setattr("skillware.cli.cmd_doctor", fake_doctor)

    argv = sys.argv
    sys.argv = ["skillware", "doctor", "--json"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv

    assert captured.get("json_output") is True


def test_main_paths_json_flag_passes_through(monkeypatch):
    import sys
    from skillware.cli import main

    captured = {}

    def fake_paths(**kwargs):
        captured.update(kwargs)
        return 0

    monkeypatch.setattr("skillware.cli.cmd_paths", fake_paths)

    argv = sys.argv
    sys.argv = ["skillware", "paths", "--json"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv

    assert captured.get("json_output") is True


def test_main_config_subcommand(monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setattr("skillware.cli.cmd_config_show", lambda **kwargs: 0)

    argv = sys.argv
    sys.argv = ["skillware", "config", "show"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_cmd_help_includes_mail_command():
    import io
    from rich.console import Console

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)
    cmd_help(console=console)
    output = buf.getvalue()
    assert "skillware mail" in output


def test_main_mail_subcommand(monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setattr("skillware.cli.cmd_mail", lambda *a, **k: 0)

    argv = sys.argv
    sys.argv = ["skillware", "mail", "addressbook", "show"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_cmd_mail_addressbook_add(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    from skillware.cli_mail import cmd_mail_addressbook_add

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=100)
    rc = cmd_mail_addressbook_add(
        console=console,
        display_name="Test User",
        email="test@example.com",
    )
    assert rc == 0
    ab = tmp_path / "cfg" / "addressbook.yaml"
    assert ab.is_file()


def test_interactive_mail_dispatches(monkeypatch):
    import io
    from rich.console import Console

    from skillware.cli import cmd_interactive

    responses = iter(["4", "4", "1", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    cmd_interactive(console=console)

    output = buf.getvalue()
    assert "mail>" in output.lower() or "Address book" in output


def test_cmd_theme_sets_name_directly(isolated_theme_environment):
    import io
    import yaml
    from rich.console import Console

    _repo, config_dir = isolated_theme_environment
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)

    rc = cmd_theme("ocean", console=console)
    assert rc == 0

    saved = yaml.safe_load((config_dir / "config.yaml").read_text(encoding="utf-8"))
    assert saved["presentation"]["theme"] == "ocean"
    assert "Saved global theme 'ocean'" in buf.getvalue()


def test_cmd_theme_rejects_unknown_name(isolated_theme_environment):
    import io
    from rich.console import Console

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)

    rc = cmd_theme("unknown", console=console)
    assert rc == 1
    assert "Unknown theme" in buf.getvalue()


def test_main_theme_subcommand(monkeypatch, isolated_theme_environment):
    import sys
    import yaml
    from skillware.cli import main

    _repo, config_dir = isolated_theme_environment
    argv = sys.argv
    sys.argv = ["skillware", "theme", "mono"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv

    saved = yaml.safe_load((config_dir / "config.yaml").read_text(encoding="utf-8"))
    assert saved["presentation"]["theme"] == "mono"


def test_main_theme_interactive_subcommand(monkeypatch, isolated_theme_environment):
    import sys
    from skillware.cli import main

    monkeypatch.setattr("builtins.input", lambda _: "2")
    argv = sys.argv
    sys.argv = ["skillware", "theme"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_cmd_evm_init_and_list(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    from skillware.cli_evm import cmd_evm_chains_list, cmd_evm_init

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    rc = cmd_evm_init(console=console, non_interactive=True)
    assert rc == 0
    evm_path = tmp_path / "cfg" / "evm.yaml"
    assert evm_path.is_file()

    buf2 = io.StringIO()
    console2 = Console(file=buf2, force_terminal=False, width=120)
    rc = cmd_evm_chains_list(console=console2)
    assert rc == 0
    output = buf2.getvalue()
    assert "ethereum" in output.lower()
    assert "base" in output.lower()


def test_main_evm_show_subcommand(tmp_path, monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    argv = sys.argv
    sys.argv = ["skillware", "evm", "show"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_help_includes_evm_group():
    from skillware.cli import HELP_GROUPS

    titles = [title for title, _commands, _doc in HELP_GROUPS]
    assert "EVM" in titles


def test_cmd_evm_validate_passes_on_defaults():
    from skillware.cli_evm import cmd_evm_validate

    assert cmd_evm_validate() == 0


def test_cmd_evm_chain_add_noninteractive(tmp_path, monkeypatch):
    from skillware.cli_evm import cmd_evm_chain_add, cmd_evm_init

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert cmd_evm_init(non_interactive=True) == 0
    assert (
        cmd_evm_chain_add(
            chain_name="arbitrum",
            chain_id=42161,
            rpc_env="ARBITRUM_RPC_URL",
        )
        == 0
    )


def test_cmd_evm_rpc_enable(tmp_path, monkeypatch):
    from skillware.cli_evm import cmd_evm_init, cmd_evm_rpc_enable
    from skillware.core.evm_config import load_evm_yaml, resolve_evm_config_path

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert cmd_evm_init(non_interactive=True) == 0
    assert cmd_evm_rpc_enable("base") == 0
    data = load_evm_yaml(resolve_evm_config_path())
    assert data["chains"]["base"]["enabled"] is True


def test_cmd_config_show_includes_evm(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    from skillware.cli import cmd_config_show

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    assert cmd_config_show(console=console) == 0
    assert "evm" in buf.getvalue().lower()


def test_cmd_evm_open_uses_os_helper(tmp_path, monkeypatch):
    from skillware.cli_evm import cmd_evm_init, cmd_evm_open

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert cmd_evm_init(non_interactive=True) == 0
    monkeypatch.setattr("skillware.cli_evm.open_path_in_os", lambda *a, **k: None)
    assert cmd_evm_open() == 0


def test_help_includes_addressbook_group():
    from skillware.cli import HELP_GROUPS

    titles = [title for title, _commands, _doc in HELP_GROUPS]
    assert "Addressbook" in titles


def test_cmd_addressbook_set_wallet(tmp_path, monkeypatch):
    from skillware.cli_addressbook import cmd_addressbook_set_wallet
    from skillware.core.mail_config import (
        init_addressbook_file,
        add_addressbook_contact,
    )

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    path = tmp_path / "cfg" / "addressbook.yaml"
    init_addressbook_file(path)
    add_addressbook_contact(path, display_name="Jane", email="jane@example.com")
    assert (
        cmd_addressbook_set_wallet(
            "jane",
            "0x1234567890123456789012345678901234567890",
        )
        == 0
    )


def test_cmd_addressbook_list_renders_table(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    from skillware.cli_addressbook import cmd_addressbook_list
    from skillware.core.mail_config import (
        init_addressbook_file,
        add_addressbook_contact,
    )

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    path = tmp_path / "cfg" / "addressbook.yaml"
    init_addressbook_file(path)
    add_addressbook_contact(
        path,
        display_name="Jane",
        email="jane@example.com",
        public_0x="0x1234567890123456789012345678901234567890",
    )
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=140)
    assert cmd_addressbook_list(console=console) == 0
    output = buf.getvalue()
    assert "jane" in output.lower()
    assert "public" in output.lower() or "0x" in output.lower()


def test_cmd_addressbook_open_uses_os_helper(tmp_path, monkeypatch):
    from skillware.cli_addressbook import cmd_addressbook_open

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(
        "skillware.cli_addressbook.open_path_in_os", lambda *a, **k: None
    )
    assert cmd_addressbook_open() == 0


def test_cmd_evm_token_add_degen_on_base(tmp_path, monkeypatch):
    from skillware.cli_evm import cmd_evm_init, cmd_evm_token_add

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert cmd_evm_init(non_interactive=True) == 0
    assert (
        cmd_evm_token_add(
            chain_name="base",
            symbol="degen",
            address="0x4ed4E862860beD51a9570b96d89aF5E1B0Efefed",
            decimals=18,
        )
        == 0
    )


def test_cmd_evm_tokens_list_shows_merged_registry(tmp_path, monkeypatch):
    import io

    from rich.console import Console

    from skillware.cli_evm import cmd_evm_init, cmd_evm_tokens_list

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert cmd_evm_init(non_interactive=True) == 0
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=140)
    assert cmd_evm_tokens_list(console=console) == 0
    output = buf.getvalue()
    assert "EVM tokens" in output
    assert "degen" in output.lower()
    assert "usdc" in output.lower()


def test_main_evm_tokens_list_subcommand(tmp_path, monkeypatch):
    import sys

    from skillware.cli import main

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    argv = sys.argv
    sys.argv = ["skillware", "evm", "tokens", "list"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_main_addressbook_list_subcommand(tmp_path, monkeypatch):
    import sys
    from skillware.cli import main

    monkeypatch.setenv("SKILLWARE_CONFIG_DIR", str(tmp_path / "cfg"))
    argv = sys.argv
    sys.argv = ["skillware", "addressbook", "list"]
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        sys.argv = argv


def test_cmd_help_brief_and_submenu_mapping():
    import io
    from rich.console import Console
    from skillware.cli import HELP_GROUPS, _HELP_MENU, cmd_help

    assert len(_HELP_MENU) == 16
    slugs = [slug for _, slug, _, _ in _HELP_MENU]
    assert "evm" in slugs
    assert "addressbook" in slugs
    assert "pdf" in slugs
    assert "audit" in slugs
    assert "general" in slugs

    for _key, slug, _summary, target in _HELP_MENU:
        if isinstance(target, int):
            assert 0 <= target < len(HELP_GROUPS)
            group_title = HELP_GROUPS[target][0].lower()
            if slug in ("evm", "addressbook", "pdf", "audit", "general"):
                assert slug in group_title
        else:
            assert target in ("install", "docs", "interactive")

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    cmd_help(console=console, brief=True)
    out = buf.getvalue()
    assert "Topics" in out
    assert "evm" in out
    assert "addressbook" in out
    assert "menu 1-7; help topic drill-down via 7" in out


def test_cmd_help_submenu_navigation_evm_and_addressbook():
    import io
    from rich.console import Console
    from skillware.cli import cmd_help_submenu

    inputs = iter(["9", "", "back"])
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    ret = cmd_help_submenu(console=console, input_fn=lambda _: next(inputs))
    assert ret is None
    out = buf.getvalue()
    assert "EVM" in out

    inputs2 = iter(["addressbook", "", "exit"])
    buf2 = io.StringIO()
    console2 = Console(file=buf2, force_terminal=False, width=120)
    ret2 = cmd_help_submenu(console=console2, input_fn=lambda _: next(inputs2))
    assert ret2 == "exit"
    out2 = buf2.getvalue()
    assert "Addressbook" in out2


def test_cli_docs_history_and_menu_sync():
    from pathlib import Path

    repo_root = Path(__file__).resolve().parent.parent
    cli_md = (repo_root / "docs" / "usage" / "cli.md").read_text(encoding="utf-8")
    assert "<!-- cli-history:begin -->" in cli_md
    assert "<!-- cli-history:end -->" in cli_md
    assert "2f20e20" in cli_md
    assert "5e524a1" in cli_md
    assert "dd90896" in cli_md
    assert "14 Jun 2026" in cli_md
    assert "[@rizzoMartin](https://github.com/rizzoMartin)" in cli_md
    assert "[@blade-dancer](https://github.com/bd-c3)" in cli_md
    assert "`4` / [`config`]" in cli_md
    assert "`3` / `evm`" in cli_md
    assert "`5` / `addressbook`" in cli_md


@pytest.mark.parametrize(
    "number,name,handler",
    [
        ("1", "paths", "cmd_paths_submenu"),
        ("2", "theme", "cmd_theme_picker"),
        ("3", "evm", "cmd_evm_submenu"),
        ("4", "mail", "cmd_mail_submenu"),
        ("5", "addressbook", "cmd_addressbook_interactive"),
        ("6", "pdf", "cmd_pdf_submenu"),
        ("7", "show", "cmd_config_show"),
        ("8", "open", "cmd_config_open"),
    ],
)
def test_config_submenu_dispatches_number_and_name(monkeypatch, number, name, handler):
    import io
    from rich.console import Console
    import skillware.cli as cli

    calls = []
    monkeypatch.setattr(cli, handler, lambda **kwargs: calls.append(kwargs))
    responses = iter([number, name.upper(), "b"])
    console = Console(file=io.StringIO(), force_terminal=False)
    assert (
        cli.cmd_config_submenu(console=console, input_fn=lambda _: next(responses))
        is None
    )
    assert len(calls) == 2
    assert all(call["console"] is console for call in calls)
    if name == "theme":
        assert all(call["show_back"] for call in calls)


@pytest.mark.parametrize("ending", ["0", "q", "quit", "exit"])
def test_interactive_config_exit_ends_session(monkeypatch, ending):
    import io
    from rich.console import Console

    responses = iter(["4", ending])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))
    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))
    assert buf.getvalue().count("Bye.") == 1


def test_config_back_returns_to_main_and_recovers_invalid_input(monkeypatch):
    import io
    from rich.console import Console
    import skillware.cli as cli

    calls = []
    monkeypatch.setattr(cli, "cmd_list", lambda **_: calls.append("list"))
    responses = iter(["config", "", "invalid", "back", "2", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))
    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))
    assert calls == ["list"]
    assert "Unknown config choice" in buf.getvalue()


@pytest.mark.parametrize("exception", [EOFError, KeyboardInterrupt])
def test_config_submenu_stops_on_closed_input(exception):
    import io
    from rich.console import Console
    from skillware.cli import cmd_config_submenu

    def closed_input(_):
        raise exception

    assert (
        cmd_config_submenu(
            console=Console(file=io.StringIO(), force_terminal=False),
            input_fn=closed_input,
        )
        is None
    )


@pytest.mark.parametrize("alias", ["paths", "theme", "evm", "mail", "addressbook"])
def test_main_menu_preserves_configuration_shortcuts(monkeypatch, alias):
    import io
    from rich.console import Console
    import skillware.cli as cli

    handler = {
        "paths": "cmd_paths_submenu",
        "theme": "cmd_theme_picker",
        "evm": "cmd_evm_submenu",
        "mail": "cmd_mail_submenu",
        "addressbook": "cmd_addressbook_interactive",
    }[alias]
    calls = []
    monkeypatch.setattr(cli, handler, lambda **_: calls.append(alias))
    responses = iter([alias, "0"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))
    cmd_interactive(console=Console(file=io.StringIO(), force_terminal=False))
    assert calls == [alias]


@pytest.mark.parametrize("child", ["paths", "theme", "evm", "mail", "addressbook"])
@pytest.mark.parametrize("through_config", [False, True])
def test_config_child_exit_propagates(monkeypatch, child, through_config):
    import io
    from rich.console import Console

    responses = iter((["4"] if through_config else []) + [child, "0"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))
    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))
    assert buf.getvalue().count("Bye.") == 1


@pytest.mark.parametrize("child", ["paths", "theme", "evm", "mail", "addressbook"])
def test_config_child_back_returns_to_config(monkeypatch, child):
    import io
    from rich.console import Console

    responses = iter(["4", child, "b", "b", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(responses))
    buf = io.StringIO()
    cmd_interactive(console=Console(file=buf, force_terminal=False))
    assert buf.getvalue().count("Bye.") == 1


def test_config_show_and_open_use_existing_configuration_handlers(monkeypatch):
    import io
    from rich.console import Console
    from skillware.cli import cmd_config_submenu
    from skillware.core.config import global_config_dir, global_config_path

    opened = []
    monkeypatch.setattr(
        "skillware.cli_addressbook.open_path_in_os",
        lambda target, **kwargs: opened.append(target),
    )
    responses = iter(["show", "open", "b"])
    buf = io.StringIO()
    assert (
        cmd_config_submenu(
            console=Console(file=buf, force_terminal=False),
            input_fn=lambda _: next(responses),
        )
        is None
    )
    assert "Skillware config" in buf.getvalue()
    assert opened == [global_config_dir()]
    assert not global_config_path().is_file()


@pytest.mark.parametrize("ending", ["b", "0", "q"])
def test_direct_addressbook_preserves_exit_status(ending):
    import io
    from rich.console import Console
    from skillware.cli_addressbook import cmd_addressbook_interactive

    assert (
        cmd_addressbook_interactive(
            console=Console(file=io.StringIO(), force_terminal=False),
            input_fn=lambda _: ending,
        )
        == 0
    )


def test_cmd_list_filter_by_shape(tmp_path):
    import io
    from rich.console import Console

    skill1 = tmp_path / "office" / "workflow_tool"
    skill1.mkdir(parents=True)
    (skill1 / "skill.py").touch()
    (skill1 / "manifest.yaml").write_text(
        "name: office/workflow_tool\nversion: 0.1.0\nshape: workflow\ndescription: Test workflow.\n",
        encoding="utf-8",
    )

    skill2 = tmp_path / "creative" / "atomic_tool"
    skill2.mkdir(parents=True)
    (skill2 / "skill.py").touch()
    (skill2 / "manifest.yaml").write_text(
        "name: creative/atomic_tool\nversion: 0.1.0\nshape: atomic\ndescription: Test atomic.\n",
        encoding="utf-8",
    )

    buf = io.StringIO()
    cmd_list(
        skills_root_override=tmp_path,
        shape_filter="workflow",
        console=Console(file=buf, force_terminal=False, width=160),
    )
    out = buf.getvalue()
    assert "workflow_tool" in out
    assert "atomic_tool" not in out


def test_cmd_list_filter_by_target(tmp_path):
    import io
    from rich.console import Console

    skill1 = tmp_path / "robotics" / "arm_controller"
    skill1.mkdir(parents=True)
    (skill1 / "skill.py").touch()
    (skill1 / "manifest.yaml").write_text(
        "name: robotics/arm_controller\nversion: 0.1.0\ntarget: [software, hardware]\ndescription: Test.\n",
        encoding="utf-8",
    )

    skill2 = tmp_path / "office" / "software_only"
    skill2.mkdir(parents=True)
    (skill2 / "skill.py").touch()
    (skill2 / "manifest.yaml").write_text(
        "name: office/software_only\nversion: 0.1.0\ntarget: [software]\ndescription: Test.\n",
        encoding="utf-8",
    )

    buf = io.StringIO()
    cmd_list(
        skills_root_override=tmp_path,
        target_filter="hardware",
        console=Console(file=buf, force_terminal=False, width=200),
    )
    out = buf.getvalue()
    assert "arm_controller" in out or "arm_control" in out
    assert "software_only" not in out


def test_cmd_list_filter_by_tag(tmp_path):
    import io
    from rich.console import Console

    skill1 = tmp_path / "compliance" / "aml_scanner"
    skill1.mkdir(parents=True)
    (skill1 / "skill.py").touch()
    (skill1 / "manifest.yaml").write_text(
        "name: compliance/aml_scanner\nversion: 0.1.0\ntags: [aml, sanctions]\ndescription: Test.\n",
        encoding="utf-8",
    )

    skill2 = tmp_path / "creative" / "bg_tool"
    skill2.mkdir(parents=True)
    (skill2 / "skill.py").touch()
    (skill2 / "manifest.yaml").write_text(
        "name: creative/bg_tool\nversion: 0.1.0\ntags: [vision, segmentation]\ndescription: Test.\n",
        encoding="utf-8",
    )

    buf = io.StringIO()
    cmd_list(
        skills_root_override=tmp_path,
        tag_filter="aml",
        console=Console(file=buf, force_terminal=False, width=160),
    )
    out = buf.getvalue()
    assert "aml_scanner" in out
    assert "bg_tool" not in out


def test_cmd_info_renders_taxonomy_panel(tmp_path):
    import io
    from rich.console import Console

    skill = tmp_path / "security" / "firewall"
    skill.mkdir(parents=True)
    (skill / "skill.py").touch()
    (skill / "manifest.yaml").write_text(
        "name: security/firewall\nversion: 0.2.0\nshape: middleware\ntier: core\n"
        "target: [software]\ntags: [security, firewall]\ndescription: Security firewall.\n",
        encoding="utf-8",
    )

    buf = io.StringIO()
    ret = cmd_info(
        "security/firewall",
        skills_root_override=tmp_path,
        console=Console(file=buf, force_terminal=False, width=120),
    )
    assert ret == 0
    out = buf.getvalue()
    assert "Taxonomy:" in out
    assert "middleware" in out
    assert "core" in out
    assert "software" in out
    assert "security, firewall" in out


def test_cmd_info_unknown_skill(tmp_path):
    import io
    from rich.console import Console

    buf = io.StringIO()
    ret = cmd_info(
        "nonexistent/skill",
        skills_root_override=tmp_path,
        console=Console(file=buf, force_terminal=False, width=120),
    )
    assert ret == 1
    assert "not found" in buf.getvalue().lower()


def test_cmd_doctor_schema_validation(tmp_path, monkeypatch):
    import io
    from rich.console import Console

    skill = tmp_path / "skills" / "office" / "valid_v2"
    skill.mkdir(parents=True)
    (skill / "manifest.yaml").write_text(
        "name: office/valid_v2\nversion: 0.1.0\nshape: atomic\ntier: core\n"
        "target: [software]\ntags: [office, documents]\ndescription: Test valid v2.\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (skill / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class ValidV2Skill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=140)
    ret = cmd_doctor(skill_id="office/valid_v2", console=console)
    assert ret == 0
    out = buf.getvalue()
    assert "SCHEMA" in out
    assert "Manifest v2 specification" in out


def test_cmd_list_hides_deprecated_by_default(tmp_path):
    """Deprecated skills are hidden from default cmd_list and shown with include_deprecated=True."""
    from io import StringIO
    from rich.console import Console
    from skillware.cli import cmd_list

    for name, deprecated in [("active_skill", False), ("old_skill", True)]:
        sdir = tmp_path / "demo" / name
        sdir.mkdir(parents=True)
        dep_line = "deprecated: true\n" if deprecated else ""
        (sdir / "manifest.yaml").write_text(
            f"name: demo/{name}\nversion: 0.1.0\n{dep_line}"
            "description: test skill\nparameters:\n  type: object\n  properties: {}\n",
            encoding="utf-8",
        )
        (sdir / "skill.py").write_text(
            "from skillware.core.base_skill import BaseSkill\n"
            "class S(BaseSkill):\n"
            "    def execute(self, **kwargs): return {}\n",
            encoding="utf-8",
        )

    buf_default = StringIO()
    cmd_list(
        skills_root_override=tmp_path, console=Console(file=buf_default, width=200)
    )
    out_default = buf_default.getvalue()
    assert "active_skill" in out_default
    assert "old_skill" not in out_default

    buf_all = StringIO()
    cmd_list(
        skills_root_override=tmp_path,
        include_deprecated=True,
        console=Console(file=buf_all, width=200),
    )
    out_all = buf_all.getvalue()
    assert "active_skill" in out_all
    assert "old_skill" in out_all


def _write_verifiable_skill(tmp_path, skill_id="office/demo"):
    """Demo skill plus the instructions.md / card.json that --verify hashes."""
    skill_dir = _write_demo_skill(tmp_path, skill_id=skill_id)
    (skill_dir / "instructions.md").write_text("# Demo\n", encoding="utf-8")
    (skill_dir / "card.json").write_text('{"title": "Demo"}\n', encoding="utf-8")
    return skill_dir


def test_cmd_doctor_verify_reports_without_writing(tmp_path, monkeypatch, capsys):
    import json

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert cmd_doctor(skill_id="office/demo", json_output=True, verify=True) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["verify"]["enabled"] is True
    assert payload["verify"]["lockfile"] is None
    assert payload["verify"]["written"] is False
    assert payload["verify"]["bundles"][0]["status"] == "computed"
    assert not (tmp_path / "skills.lock.json").exists()


def test_cmd_doctor_verify_writes_lockfile_then_matches(tmp_path, monkeypatch, capsys):
    import json

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"

    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 0
    written = json.loads(capsys.readouterr().out)
    assert written["verify"]["written"] is True
    assert lockfile.is_file()

    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 0
    matched = json.loads(capsys.readouterr().out)
    assert matched["verify"]["matched"] == 1
    assert matched["verify"]["drifted"] == 0
    assert matched["healthy"] is True


def test_cmd_doctor_verify_flags_drift(tmp_path, monkeypatch, capsys):
    import json

    skill_dir = _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 0
    capsys.readouterr()

    (skill_dir / "skill.py").write_text("# tampered\n", encoding="utf-8")

    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["verify"]["drifted"] == 1
    assert payload["verify"]["ok"] is False
    assert payload["healthy"] is False


def test_cmd_doctor_verify_counts_missing_core_file(tmp_path, monkeypatch, capsys):
    import json

    skill_dir = _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    (skill_dir / "card.json").unlink()

    assert cmd_doctor(skill_id="office/demo", json_output=True, verify=True) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["verify"]["missing"] == 1
    assert payload["verify"]["bundles"][0]["status"] == "missing"


def test_cmd_doctor_verify_rejects_update_without_lockfile(
    tmp_path, monkeypatch, capsys
):
    import json

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert cmd_doctor(skill_id="office/demo", json_output=True, update=True) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is False
    assert "--update requires --lockfile" in payload["error"]


def test_main_doctor_verify_flags_are_parsed(monkeypatch, tmp_path):
    import sys
    from skillware.cli import main

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    argv = [
        "skillware",
        "doctor",
        "office/demo",
        "--verify",
        "--lockfile",
        str(lockfile),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        monkeypatch.setattr(sys, "argv", sys.argv)
    assert lockfile.is_file()


def test_cmd_doctor_verify_reports_removed_bundle(tmp_path, monkeypatch, capsys):
    import json
    import shutil

    _write_verifiable_skill(tmp_path, "office/alpha")
    beta = _write_verifiable_skill(tmp_path, "ops/beta")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 0
    )
    written = json.loads(capsys.readouterr().out)
    assert {bundle["id"] for bundle in written["verify"]["bundles"]} == {
        "office/alpha",
        "ops/beta",
    }

    shutil.rmtree(beta)

    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)

    assert payload["healthy"] is False
    verify = payload["verify"]
    assert verify["enabled"] is True
    assert verify["written"] is False
    assert verify["matched"] == 1
    assert verify["drifted"] == 0
    assert verify["new"] == 0
    assert verify["missing"] == 0
    assert verify["removed"] == 1
    assert verify["ok"] is False
    bundles = {bundle["id"]: bundle for bundle in verify["bundles"]}
    assert bundles["office/alpha"]["status"] == "match"
    assert bundles["ops/beta"]["status"] == "removed"
    assert bundles["ops/beta"]["digest"] == ""
    assert bundles["ops/beta"]["lockfile_digest"].startswith("sha256:")


def test_cmd_doctor_verify_human_summary_reports_removed_bundle(tmp_path, monkeypatch):
    import io
    import shutil

    from rich.console import Console

    _write_verifiable_skill(tmp_path, "office/alpha")
    beta = _write_verifiable_skill(tmp_path, "ops/beta")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"

    first = io.StringIO()
    console = Console(file=first, force_terminal=False, width=200)
    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills", console=console, lockfile=lockfile
        )
        == 0
    )

    shutil.rmtree(beta)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=200)
    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills", console=console, lockfile=lockfile
        )
        == 1
    )
    output = buf.getvalue()
    assert (
        "verify: 1 matched, 0 drifted, 0 untracked, 0 incomplete, 1 removed" in output
    )
    assert "removed: ops/beta" in output


def test_cmd_doctor_verify_renamed_bundle_reports_removed_and_new(
    tmp_path, monkeypatch, capsys
):
    import json
    import shutil

    _write_verifiable_skill(tmp_path, "office/alpha")
    beta = _write_verifiable_skill(tmp_path, "ops/beta")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 0
    )
    capsys.readouterr()

    shutil.rmtree(beta)
    _write_verifiable_skill(tmp_path, "ops/gamma")

    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    verify = payload["verify"]
    assert verify["matched"] == 1
    assert verify["new"] == 1
    assert verify["removed"] == 1
    assert verify["ok"] is False
    assert payload["healthy"] is False
    statuses = {bundle["id"]: bundle["status"] for bundle in verify["bundles"]}
    assert statuses == {
        "office/alpha": "match",
        "ops/beta": "removed",
        "ops/gamma": "new",
    }


def test_cmd_doctor_verify_emptied_bundle_directory_reports_removed(
    tmp_path, monkeypatch, capsys
):
    import json
    import shutil

    _write_verifiable_skill(tmp_path, "office/alpha")
    beta = _write_verifiable_skill(tmp_path, "ops/beta")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 0
    )
    capsys.readouterr()

    for child in beta.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    assert beta.is_dir() and list(beta.iterdir()) == []

    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    verify = payload["verify"]
    assert verify["matched"] == 1
    assert verify["removed"] == 1
    assert verify["missing"] == 0
    statuses = {bundle["id"]: bundle["status"] for bundle in verify["bundles"]}
    assert statuses == {"office/alpha": "match", "ops/beta": "removed"}


def test_cmd_doctor_verify_incomplete_bundle_reports_missing_not_removed(
    tmp_path, monkeypatch, capsys
):
    import json

    _write_verifiable_skill(tmp_path, "office/alpha")
    beta = _write_verifiable_skill(tmp_path, "ops/beta")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 0
    )
    capsys.readouterr()

    (beta / "card.json").unlink()

    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    verify = payload["verify"]
    assert verify["matched"] == 1
    assert verify["missing"] == 1
    assert verify["removed"] == 0
    assert verify["ok"] is False
    statuses = {bundle["id"]: bundle["status"] for bundle in verify["bundles"]}
    assert statuses == {"office/alpha": "match", "ops/beta": "missing"}


def test_cmd_doctor_verify_empty_lockfile_reports_new_not_removed(
    tmp_path, monkeypatch, capsys
):
    import json

    from skillware.core.integrity import write_lockfile

    _write_verifiable_skill(tmp_path, "office/demo")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    write_lockfile(lockfile, {})

    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    verify = payload["verify"]
    assert verify["written"] is False
    assert verify["matched"] == 0
    assert verify["new"] == 1
    assert verify["removed"] == 0
    assert verify["ok"] is False
    assert [bundle["status"] for bundle in verify["bundles"]] == ["new"]


def test_cmd_doctor_verify_update_accepts_removed_bundle(tmp_path, monkeypatch, capsys):
    import json
    import shutil

    _write_verifiable_skill(tmp_path, "office/alpha")
    beta = _write_verifiable_skill(tmp_path, "ops/beta")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 0
    )
    capsys.readouterr()

    shutil.rmtree(beta)

    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
            update=True,
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    verify = payload["verify"]
    assert verify["written"] is True
    assert verify["removed"] == 0
    assert verify["ok"] is True
    assert [bundle["id"] for bundle in verify["bundles"]] == ["office/alpha"]

    assert (
        cmd_doctor(
            skills_root_override=tmp_path / "skills",
            json_output=True,
            lockfile=lockfile,
        )
        == 0
    )
    rechecked = json.loads(capsys.readouterr().out)
    assert rechecked["verify"]["matched"] == 1
    assert rechecked["verify"]["removed"] == 0
    assert rechecked["healthy"] is True


def test_main_doctor_verify_exits_1_when_bundle_removed(tmp_path, monkeypatch):
    import shutil
    import sys

    from skillware.cli import main

    _write_verifiable_skill(tmp_path, "office/alpha")
    beta = _write_verifiable_skill(tmp_path, "ops/beta")
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"

    argv = [
        "skillware",
        "doctor",
        "--skills-root",
        str(tmp_path / "skills"),
        "--verify",
        "--lockfile",
        str(lockfile),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        monkeypatch.setattr(sys, "argv", sys.argv)

    shutil.rmtree(beta)

    argv = [
        "skillware",
        "doctor",
        "--skills-root",
        str(tmp_path / "skills"),
        "--verify",
        "--lockfile",
        str(lockfile),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
    finally:
        monkeypatch.setattr(sys, "argv", sys.argv)


def test_cmd_doctor_sign_json_and_verify_sig(tmp_path, monkeypatch, capsys):
    import json

    from skillware.core.integrity import (
        LOCKFILE_SIGNING_KEY_ENV,
        signature_path_for,
    )

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "cli-test-key")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)

    assert (
        cmd_doctor(
            skill_id="office/demo", json_output=True, lockfile=lockfile, sign=True
        )
        == 0
    )
    signed = json.loads(capsys.readouterr().out)
    assert signed["healthy"] is True
    assert signed["verify"]["written"] is True
    assert signed["verify"]["signature"]["status"] == "signed"
    assert signed["verify"]["signature"]["ok"] is True
    assert signed["verify"]["signature"]["sig_file"] == str(sig_file)
    assert sig_file.is_file()

    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            verify_signature=True,
        )
        == 0
    )
    verified = json.loads(capsys.readouterr().out)
    assert verified["healthy"] is True
    assert verified["verify"]["ok"] is True
    assert verified["verify"]["matched"] == 1
    assert verified["verify"]["signature"]["status"] == "valid"

    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 0
    unsigned_view = json.loads(capsys.readouterr().out)
    assert "signature" not in unsigned_view["verify"]
    assert unsigned_view["healthy"] is True


def test_cmd_doctor_sign_missing_key_exits_1_without_writing(
    tmp_path, monkeypatch, capsys
):
    import json

    from skillware.core.integrity import (
        LOCKFILE_SIGNING_KEY_ENV,
        signature_path_for,
    )

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(LOCKFILE_SIGNING_KEY_ENV, raising=False)
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)

    assert (
        cmd_doctor(
            skill_id="office/demo", json_output=True, lockfile=lockfile, sign=True
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is False
    assert payload["verify"]["ok"] is False
    assert payload["verify"]["written"] is False
    assert payload["verify"]["signature"]["status"] == "missing_key"
    assert not lockfile.exists()
    assert not sig_file.exists()


def test_cmd_doctor_verify_sig_missing_key_exits_1(tmp_path, monkeypatch, capsys):
    import json

    from skillware.core.integrity import LOCKFILE_SIGNING_KEY_ENV

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(LOCKFILE_SIGNING_KEY_ENV, raising=False)
    lockfile = tmp_path / "skills.lock.json"
    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 0
    capsys.readouterr()

    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            verify_signature=True,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is False
    assert payload["verify"]["ok"] is False
    assert payload["verify"]["written"] is False
    assert payload["verify"]["signature"]["status"] == "missing_key"


def test_cmd_doctor_verify_sig_missing_signature_exits_1(tmp_path, monkeypatch, capsys):
    import json

    from skillware.core.integrity import LOCKFILE_SIGNING_KEY_ENV

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    lockfile = tmp_path / "skills.lock.json"
    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 0
    capsys.readouterr()
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "cli-test-key")

    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            verify_signature=True,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is False
    assert payload["verify"]["ok"] is False
    assert payload["verify"]["signature"]["status"] == "missing_signature"


def test_cmd_doctor_verify_sig_rejects_tampered_lockfile(tmp_path, monkeypatch, capsys):
    import json

    from skillware.core.integrity import LOCKFILE_SIGNING_KEY_ENV

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "cli-test-key")
    lockfile = tmp_path / "skills.lock.json"
    assert (
        cmd_doctor(
            skill_id="office/demo", json_output=True, lockfile=lockfile, sign=True
        )
        == 0
    )
    capsys.readouterr()
    lockfile.write_bytes(b'{"schema": "tampered/1", "bundles": {}}\n')

    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            verify_signature=True,
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is False
    assert payload["verify"]["ok"] is False
    assert payload["verify"]["signature"]["status"] == "mismatch"


def test_cmd_doctor_sign_and_verify_sig_flag_validation(tmp_path, monkeypatch, capsys):
    import json

    from skillware.core.integrity import LOCKFILE_SIGNING_KEY_ENV

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "cli-test-key")
    lockfile = tmp_path / "skills.lock.json"

    assert cmd_doctor(skill_id="office/demo", json_output=True, sign=True) == 2
    payload = json.loads(capsys.readouterr().out)
    assert "--sign requires --lockfile" in payload["error"]

    assert (
        cmd_doctor(skill_id="office/demo", json_output=True, verify_signature=True) == 2
    )
    payload = json.loads(capsys.readouterr().out)
    assert "--verify-sig requires --lockfile" in payload["error"]

    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            sign=True,
            verify_signature=True,
        )
        == 2
    )
    payload = json.loads(capsys.readouterr().out)
    assert "either --sign or --verify-sig" in payload["error"]

    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            update=True,
            verify_signature=True,
        )
        == 2
    )
    payload = json.loads(capsys.readouterr().out)
    assert "--verify-sig cannot be combined with --update" in payload["error"]

    assert cmd_doctor(skill_id="office/demo", json_output=True, lockfile=lockfile) == 0
    capsys.readouterr()
    before = lockfile.read_bytes()
    assert (
        cmd_doctor(
            skill_id="office/demo", json_output=True, lockfile=lockfile, sign=True
        )
        == 2
    )
    payload = json.loads(capsys.readouterr().out)
    assert "--update" in payload["error"]
    assert lockfile.read_bytes() == before


def test_cmd_doctor_sign_update_and_unsigned_update_removes_signature(
    tmp_path, monkeypatch, capsys
):
    import json

    from skillware.core.integrity import (
        LOCKFILE_SIGNING_KEY_ENV,
        signature_path_for,
    )

    skill_dir = _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "cli-test-key")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)

    assert (
        cmd_doctor(
            skill_id="office/demo", json_output=True, lockfile=lockfile, sign=True
        )
        == 0
    )
    capsys.readouterr()
    (skill_dir / "instructions.md").write_text("# Changed\n", encoding="utf-8")

    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            update=True,
            sign=True,
        )
        == 0
    )
    updated = json.loads(capsys.readouterr().out)
    assert updated["healthy"] is True
    assert updated["verify"]["written"] is True
    assert updated["verify"]["signature"]["status"] == "signed"
    assert (
        cmd_doctor(
            skill_id="office/demo",
            json_output=True,
            lockfile=lockfile,
            verify_signature=True,
        )
        == 0
    )
    capsys.readouterr()

    (skill_dir / "instructions.md").write_text("# Changed again\n", encoding="utf-8")
    assert (
        cmd_doctor(
            skill_id="office/demo", json_output=True, lockfile=lockfile, update=True
        )
        == 0
    )
    unsigned = json.loads(capsys.readouterr().out)
    assert unsigned["healthy"] is True
    assert "signature" not in unsigned["verify"]
    assert not sig_file.exists()


def test_cmd_doctor_verify_sig_human_output(tmp_path, monkeypatch):
    import io

    from rich.console import Console

    from skillware.core.integrity import (
        LOCKFILE_SIGNING_KEY_ENV,
        signature_path_for,
    )

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "cli-test-key")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)

    first = io.StringIO()
    assert (
        cmd_doctor(
            skill_id="office/demo",
            console=Console(file=first, force_terminal=False, width=200),
            lockfile=lockfile,
            sign=True,
        )
        == 0
    )
    assert "signature: signed (hmac-sha256," in first.getvalue()

    second = io.StringIO()
    assert (
        cmd_doctor(
            skill_id="office/demo",
            console=Console(file=second, force_terminal=False, width=200),
            lockfile=lockfile,
            verify_signature=True,
        )
        == 0
    )
    output = second.getvalue()
    assert "verify: 1 matched" in output
    assert "signature: valid (hmac-sha256," in output

    sig_file.unlink()
    third = io.StringIO()
    assert (
        cmd_doctor(
            skill_id="office/demo",
            console=Console(file=third, force_terminal=False, width=200),
            lockfile=lockfile,
            verify_signature=True,
        )
        == 1
    )
    assert "signature error: missing_signature:" in third.getvalue()


def test_main_doctor_sign_and_verify_sig_flags_are_parsed(tmp_path, monkeypatch):
    import sys

    from skillware.cli import main
    from skillware.core.integrity import (
        LOCKFILE_SIGNING_KEY_ENV,
        signature_path_for,
    )

    _write_verifiable_skill(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "cli-test-key")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)

    argv = [
        "skillware",
        "doctor",
        "office/demo",
        "--verify",
        "--lockfile",
        str(lockfile),
        "--sign",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        monkeypatch.setattr(sys, "argv", sys.argv)
    assert sig_file.is_file()

    argv = [
        "skillware",
        "doctor",
        "office/demo",
        "--verify",
        "--lockfile",
        str(lockfile),
        "--verify-sig",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
    finally:
        monkeypatch.setattr(sys, "argv", sys.argv)


# --- skillware audit (#523) ---


def _audit_log(path):
    from skillware.audit import AuditDispatcher

    dispatcher = AuditDispatcher(audit_log_path=path)
    dispatcher.emit(
        skill_id="defi/evm_tx_handler",
        params={
            "action": "simulate",
            "intent": {"to": "0xabc", "value": 1.5},
            "api_key": "sk-abcdefghijklmnop",
        },
        status="ok",
        duration_ms=12.5,
        context_mode="brief",
        audit_meta={
            "trace_id": "req-1",
            "model": "gpt-4o-mini",
            "prompt_tokens": 1200,
            "completion_tokens": 350,
        },
    )
    dispatcher.emit(
        skill_id="defi/evm_tx_handler",
        params={"action": "send"},
        status="error",
        duration_ms=40.0,
        context_mode="brief",
        error=ValueError("nonce too low"),
        audit_meta={"trace_id": "req-2"},
    )
    dispatcher.emit(
        skill_id="optimization/prompt_rewriter",
        params={"raw_text": "Summarize"},
        status="ok",
        duration_ms=3.25,
        context_mode="directives",
        audit_meta={"trace_id": "req-3"},
    )
    return path


def _audit_console(width=120):
    import io

    from rich.console import Console

    buf = io.StringIO()
    return Console(file=buf, force_terminal=False, width=width), buf


def _edit_line(path, line_number, field, value):
    import json

    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[line_number - 1])
    record[field] = value
    lines[line_number - 1] = json.dumps(record)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _only_json(text):
    import json

    assert "\x1b" not in text
    return json.loads(text)


def test_audit_verify_exit_codes_and_pure_json(tmp_path, capsys):
    from skillware.cli_audit import cmd_audit_verify

    log_path = _audit_log(tmp_path / "audit.jsonl")
    assert cmd_audit_verify(log_path, as_json=True) == 0
    payload = _only_json(capsys.readouterr().out)
    assert payload["valid"] is True
    assert (payload["total_events"], payload["verified_events"]) == (3, 3)
    assert len(payload["tail_hash"]) == 64
    assert payload["error"] is None
    assert set(payload) == {
        "path",
        "valid",
        "total_events",
        "verified_events",
        "tail_hash",
        "error",
    }

    _edit_line(log_path, 2, "status", "ok")
    assert cmd_audit_verify(log_path, as_json=True) == 1
    payload = _only_json(capsys.readouterr().out)
    assert payload["valid"] is False
    assert payload["error"]["line_number"] == 2
    assert payload["error"]["reason"] == "event_hash_mismatch"

    assert cmd_audit_verify(tmp_path / "missing.jsonl", as_json=True) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Audit log not found" in captured.err
    assert cmd_audit_verify(tmp_path) == 2


def test_audit_verify_rich_output(tmp_path):
    from skillware.cli_audit import cmd_audit_verify

    log_path = _audit_log(tmp_path / "audit.jsonl")
    console, buf = _audit_console()
    assert cmd_audit_verify(log_path, console=console) == 0
    assert "VERIFIED  3 events" in buf.getvalue()

    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    console, buf = _audit_console()
    assert cmd_audit_verify(empty, console=console) == 0
    assert "0 events (empty audit log)" in buf.getvalue()

    lines = log_path.read_text(encoding="utf-8").splitlines()
    log_path.write_text(lines[0] + "\n" + lines[2] + "\n", encoding="utf-8")
    console, buf = _audit_console()
    assert cmd_audit_verify(log_path, console=console) == 1
    out = buf.getvalue()
    assert "TAMPERED  line 2: prev_hash_mismatch" in out
    assert "expected" in out and "actual" in out


def test_audit_inspect_cards_redaction_and_hashes(tmp_path):
    import json

    from skillware.cli_audit import cmd_audit_inspect

    log_path = _audit_log(tmp_path / "audit.jsonl")
    console, buf = _audit_console()
    assert cmd_audit_inspect(log_path, console=console) == 0
    out = buf.getvalue()
    assert "VERIFIED" in out
    assert "2 ok, 1 error" in out
    for text in ("#1", "#2", "#3", "intent:", "to: 0xabc", "api_key: [REDACTED]"):
        assert text in out
    assert "nonce too low" in out
    first = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
    assert first["event_hash"] not in out
    assert f"{first['event_hash'][:8]}...{first['event_hash'][-5:]}" in out

    console, buf = _audit_console(width=200)
    assert cmd_audit_inspect(log_path, raw_hashes=True, console=console) == 0
    assert first["event_hash"] in buf.getvalue()


def test_audit_inspect_filters_tail_limit_and_json(tmp_path, capsys):
    from skillware.cli_audit import cmd_audit_inspect

    log_path = _audit_log(tmp_path / "audit.jsonl")

    def lines_shown(**filters):
        assert cmd_audit_inspect(log_path, as_json=True, **filters) == 0
        payload = _only_json(capsys.readouterr().out)
        assert payload["verification"]["status"] == "verified"
        assert payload["total_events"] == 3
        return payload["matched_events"], [e["line"] for e in payload["events"]]

    assert lines_shown() == (3, [1, 2, 3])
    assert lines_shown(skill="defi/") == (2, [1, 2])
    assert lines_shown(skill="defi/evm_tx_handler", action="send") == (1, [2])
    assert lines_shown(status="error") == (1, [2])
    assert lines_shown(trace_id="req-3") == (1, [3])
    assert lines_shown(tail=2) == (3, [2, 3])
    assert lines_shown(limit=1) == (3, [1])
    assert lines_shown(tail=2, limit=1) == (3, [2])
    assert lines_shown(since="2000-01-01T00:00:00Z") == (3, [1, 2, 3])
    assert lines_shown(until="2000-01-01") == (0, [])
    assert lines_shown(since="2999-01-01T00:00:00+02:00") == (0, [])


def test_audit_inspect_table_and_notes(tmp_path):
    from skillware.cli_audit import cmd_audit_inspect

    log_path = _audit_log(tmp_path / "audit.jsonl")
    console, buf = _audit_console(width=160)
    assert cmd_audit_inspect(log_path, table=True, tail=2, console=console) == 0
    out = buf.getvalue()
    assert "Args preview" in out
    assert "optimization/prompt_rewriter" in out
    assert "Showing 2 of 3 matching events" in out

    console, buf = _audit_console()
    assert cmd_audit_inspect(log_path, status="ok", skill="nope", console=console) == 0
    assert "No events match the filters." in buf.getvalue()

    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    console, buf = _audit_console()
    assert cmd_audit_inspect(empty, console=console) == 0
    assert "0 events (empty audit log)" in buf.getvalue()


def test_audit_inspect_flags_a_crashed_write(tmp_path):
    from skillware.cli_audit import cmd_audit_inspect

    log_path = _audit_log(tmp_path / "audit.jsonl")
    text = log_path.read_text(encoding="utf-8")
    log_path.write_text(text[: len(text) - 30], encoding="utf-8")

    console, buf = _audit_console()
    assert cmd_audit_inspect(log_path, console=console) == 1
    out = buf.getvalue()
    assert "#1" in out and "#2" in out and "#3" not in out
    assert "TAMPERED (line 3: invalid_json)" in out
    assert "Chain check failed at line 3 (invalid_json)" in out

    console, buf = _audit_console()
    assert cmd_audit_inspect(log_path, verify=False, console=console) == 0
    out = buf.getvalue()
    assert "SKIPPED (--no-verify)" in out
    assert "Skipped unreadable line 3 (invalid_json)" in out


def test_audit_inspect_checks_the_whole_chain_whatever_the_filters(tmp_path):
    from skillware.cli_audit import cmd_audit_inspect

    log_path = _audit_log(tmp_path / "audit.jsonl")
    _edit_line(log_path, 1, "duration_ms", 1.0)
    console, buf = _audit_console()
    code = cmd_audit_inspect(
        log_path, skill="optimization/", table=True, console=console
    )
    assert code == 1
    assert "TAMPERED (line 1: event_hash_mismatch)" in buf.getvalue()


def test_audit_inspect_bad_arguments_exit_2(tmp_path, capsys):
    from skillware.cli_audit import cmd_audit_inspect

    log_path = _audit_log(tmp_path / "audit.jsonl")
    assert cmd_audit_inspect(log_path, since="yesterday") == 2
    assert "Invalid --since/--until timestamp" in capsys.readouterr().err
    assert cmd_audit_inspect(log_path, tail=0) == 2
    assert cmd_audit_inspect(log_path, limit=-1) == 2
    assert cmd_audit_inspect(log_path, status="broken") == 2
    assert cmd_audit_inspect(tmp_path / "missing.jsonl") == 2


def test_audit_summary_groups_totals_and_layouts(tmp_path, capsys):
    from skillware.cli_audit import cmd_audit_summary

    log_path = _audit_log(tmp_path / "audit.jsonl")
    assert cmd_audit_summary(log_path, as_json=True) == 0
    payload = _only_json(capsys.readouterr().out)
    groups = {(g["skill_id"], g["action"]): g for g in payload["groups"]}
    assert set(groups) == {
        ("defi/evm_tx_handler", "send"),
        ("defi/evm_tx_handler", "simulate"),
        ("optimization/prompt_rewriter", "execute"),
    }
    send = groups[("defi/evm_tx_handler", "send")]
    assert (send["calls"], send["ok"], send["errors"]) == (1, 0, 1)
    assert send["estimated_cost_usd"] is None
    totals = payload["totals"]
    assert (totals["calls"], totals["ok"], totals["errors"]) == (3, 2, 1)
    assert totals["max_duration_ms"] == 40.0
    assert (totals["prompt_tokens"], totals["completion_tokens"]) == (1200, 350)
    assert totals["estimated_cost_usd"] == pytest.approx(0.00039)
    assert payload["verification"]["status"] == "verified"

    console, buf = _audit_console(width=140)
    assert cmd_audit_summary(log_path, console=console) == 0
    out = buf.getvalue()
    assert "Completion" in out and "Total" in out and "VERIFIED" in out

    console, buf = _audit_console(width=60)
    assert cmd_audit_summary(log_path, console=console) == 0
    out = buf.getvalue()
    assert "prompt tokens 1,200" in out and "est. USD 0.00039" in out

    _edit_line(log_path, 3, "status", "error")
    console, buf = _audit_console()
    assert cmd_audit_summary(log_path, console=console) == 1
    assert "TAMPERED (line 3: event_hash_mismatch)" in buf.getvalue()


def test_audit_commands_never_modify_the_log(tmp_path, capsys):
    from skillware.cli_audit import (
        cmd_audit_inspect,
        cmd_audit_summary,
        cmd_audit_verify,
    )

    log_path = _audit_log(tmp_path / "audit.jsonl")
    before = (log_path.read_bytes(), log_path.stat().st_mtime_ns)
    console, _buf = _audit_console()
    cmd_audit_verify(log_path, console=console)
    cmd_audit_inspect(log_path, console=console)
    cmd_audit_inspect(log_path, table=True, as_json=True)
    cmd_audit_summary(log_path, console=console)
    capsys.readouterr()
    assert (log_path.read_bytes(), log_path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("theme_name", ["pastel", "ocean", "mono"])
def test_audit_commands_use_active_theme(
    theme_name, isolated_theme_environment, tmp_path
):
    import skillware.cli_audit as cli_audit
    from skillware.cli_theme import THEMES
    from skillware.core.config import save_global_presentation_theme

    save_global_presentation_theme(theme_name)
    log_path = _audit_log(tmp_path / "audit.jsonl")
    console, buf = _audit_console()
    assert cli_audit.cmd_audit_inspect(log_path, console=console) == 0

    palette = THEMES[theme_name]
    assert cli_audit.TABLE_STYLE == palette.heading_style
    assert cli_audit.ID_STYLE == palette.id_style
    assert cli_audit.BORDER_STYLE == palette.border_style
    assert cli_audit.ERROR_STYLE == f"bold {palette.error_color}"
    assert "VERIFIED" in buf.getvalue()


def test_main_audit_subcommands(tmp_path, monkeypatch, capsys):
    import sys

    from skillware.cli import main

    log_path = _audit_log(tmp_path / "audit.jsonl")

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["skillware", *argv])
        with pytest.raises(SystemExit) as exc:
            main()
        return exc.value.code

    assert run("audit", "verify", str(log_path), "--json") == 0
    assert _only_json(capsys.readouterr().out)["valid"] is True
    assert run("audit", "summary", str(log_path), "--json") == 0
    assert _only_json(capsys.readouterr().out)["totals"]["calls"] == 3
    assert (
        run(
            "audit",
            "inspect",
            str(log_path),
            "--skill",
            "defi/",
            "--status",
            "error",
            "--no-verify",
            "--json",
        )
        == 0
    )
    payload = _only_json(capsys.readouterr().out)
    assert payload["verification"] == {"status": "skipped"}
    assert [e["line"] for e in payload["events"]] == [2]
    assert run("audit", "verify", str(tmp_path / "missing.jsonl")) == 2
    assert run("audit") == 2
    assert run("audit", "inspect", str(log_path), "--status", "bogus") == 2
    assert run("audit", "inspect", str(log_path), "--tail", "x") == 2
    capsys.readouterr()


def test_help_includes_audit_group():
    from skillware.cli import HELP_GROUPS

    titles = [title for title, _commands, _doc in HELP_GROUPS]
    assert "Audit" in titles
