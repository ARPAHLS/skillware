"""Tests for deterministic bundle fingerprints and lockfile verification."""

import json
from pathlib import Path

import pytest

from skillware.core.integrity import (
    BUNDLE_CORE_FILES,
    LOCKFILE_SCHEMA,
    STATUS_DRIFT,
    STATUS_MATCH,
    STATUS_MISSING,
    STATUS_NEW,
    STATUS_REMOVED,
    compute_bundle_fingerprint,
    compute_fingerprints,
    compare_fingerprints,
    load_lockfile,
    verify_bundle_fingerprints,
    write_lockfile,
)


def _write_bundle(root: Path, bundle_id: str = "office/demo") -> Path:
    """Write a minimal bundle with all four core files plus one data file."""
    category, name = bundle_id.split("/")
    bundle_dir = root / category / name
    bundle_dir.mkdir(parents=True)
    (bundle_dir / "manifest.yaml").write_text(
        f"name: {bundle_id}\nversion: 0.1.0\ndescription: test\n"
        "parameters:\n  type: object\n  properties: {}\n",
        encoding="utf-8",
    )
    (bundle_dir / "skill.py").write_text(
        "from skillware.core.base_skill import BaseSkill\n"
        "class DemoSkill(BaseSkill):\n"
        "    def execute(self, **kwargs):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    (bundle_dir / "instructions.md").write_text("# Demo\n", encoding="utf-8")
    (bundle_dir / "card.json").write_text('{"title": "Demo"}\n', encoding="utf-8")
    (bundle_dir / "data.json").write_text('{"rows": 1}\n', encoding="utf-8")
    return bundle_dir


def test_bundle_digest_is_stable_across_locations(tmp_path):
    first = _write_bundle(tmp_path / "one")
    second = _write_bundle(tmp_path / "two" / "deeper")

    first_print = compute_bundle_fingerprint("office/demo", first)
    second_print = compute_bundle_fingerprint("office/demo", second)

    assert first_print.digest == second_print.digest
    assert compute_bundle_fingerprint("office/demo", first).digest == first_print.digest
    assert first_print.files == second_print.files


def test_core_scope_ignores_extra_data_files(tmp_path):
    bundle_dir = _write_bundle(tmp_path)
    before = compute_bundle_fingerprint("office/demo", bundle_dir)

    (bundle_dir / "data.json").write_text('{"rows": 2}\n', encoding="utf-8")
    after = compute_bundle_fingerprint("office/demo", bundle_dir)

    assert before.digest == after.digest
    assert set(before.files) == set(BUNDLE_CORE_FILES)
    assert "data.json" not in before.files


def test_all_files_scope_tracks_extra_data_files(tmp_path):
    bundle_dir = _write_bundle(tmp_path)
    before = compute_bundle_fingerprint("office/demo", bundle_dir, all_files=True)

    (bundle_dir / "data.json").write_text('{"rows": 2}\n', encoding="utf-8")
    after = compute_bundle_fingerprint("office/demo", bundle_dir, all_files=True)

    assert "data.json" in before.files
    assert before.digest != after.digest


def test_missing_core_file_is_reported(tmp_path):
    bundle_dir = _write_bundle(tmp_path)
    (bundle_dir / "card.json").unlink()

    fingerprint = compute_bundle_fingerprint("office/demo", bundle_dir)

    assert fingerprint.missing == ("card.json",)
    assert fingerprint.complete is False


def test_write_lockfile_then_load_round_trips(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    fingerprint = compute_bundle_fingerprint("office/demo", bundle_dir)
    lockfile = tmp_path / "skills.lock.json"

    payload = write_lockfile(
        lockfile, {"office/demo": fingerprint}, generated_at="2026-01-01T00:00:00Z"
    )

    assert payload["schema"] == LOCKFILE_SCHEMA
    assert payload["generated_at"] == "2026-01-01T00:00:00Z"
    assert payload["bundles"]["office/demo"]["digest"] == fingerprint.digest
    assert set(payload["bundles"]["office/demo"]["files"]) == set(BUNDLE_CORE_FILES)

    reloaded = load_lockfile(lockfile)
    assert reloaded is not None
    assert reloaded["bundles"]["office/demo"]["digest"] == fingerprint.digest
    assert json.loads(lockfile.read_text(encoding="utf-8"))["schema"] == LOCKFILE_SCHEMA


def test_load_lockfile_rejects_unknown_schema(tmp_path):
    lockfile = tmp_path / "skills.lock.json"
    lockfile.write_text(
        json.dumps({"schema": "other/1", "bundles": {}}), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="unsupported schema"):
        load_lockfile(lockfile)


def test_compare_flags_drifted_bundle(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    before = compute_bundle_fingerprint("office/demo", bundle_dir)
    lockfile = {"bundles": {"office/demo": before.lockfile_entry()}}

    (bundle_dir / "skill.py").write_text("# changed\n", encoding="utf-8")
    after = compute_bundle_fingerprint("office/demo", bundle_dir)
    verdicts = compare_fingerprints({"office/demo": after}, lockfile)

    assert verdicts[0].status == STATUS_DRIFT
    assert verdicts[0].lockfile_digest == before.digest


def test_compare_marks_untracked_bundle_as_new(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    fingerprint = compute_bundle_fingerprint("office/demo", bundle_dir)

    verdicts = compare_fingerprints({"office/demo": fingerprint}, {"bundles": {}})

    assert verdicts[0].status == STATUS_NEW


def test_compare_marks_incomplete_bundle_as_missing(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    (bundle_dir / "instructions.md").unlink()
    fingerprint = compute_bundle_fingerprint("office/demo", bundle_dir)

    verdicts = compare_fingerprints({"office/demo": fingerprint}, {"bundles": {}})

    assert verdicts[0].status == STATUS_MISSING


def test_verify_writes_lockfile_when_absent_then_matches(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    bundles = {"office/demo": bundle_dir}

    written = verify_bundle_fingerprints(bundles, lockfile_path=lockfile)
    assert written.written is True
    assert lockfile.is_file()

    checked = verify_bundle_fingerprints(bundles, lockfile_path=lockfile)
    assert checked.written is False
    assert checked.matched == 1
    assert checked.drifted == 0
    assert checked.ok is True


def test_verify_reports_digests_without_a_lockfile(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    bundles = {"office/demo": bundle_dir}

    report = verify_bundle_fingerprints(bundles, lockfile_path=None)

    assert report.lockfile is None
    assert report.written is False
    assert report.count("computed") == 1
    assert list(tmp_path.glob("*.json")) == []  # a report-only run writes nothing

    fingerprints = compute_fingerprints(bundles)
    assert fingerprints["office/demo"].digest == report.verdicts[0].digest


def test_compare_marks_lockfile_only_bundles_as_removed(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills", "ops/beta")
    fingerprint = compute_bundle_fingerprint("ops/beta", bundle_dir)
    stale_digest = "sha256:" + "0" * 64
    lockfile = {
        "bundles": {
            "office/alpha": {"digest": stale_digest, "files": {}},
            "ops/beta": fingerprint.lockfile_entry(),
            "ops/zeta": {"digest": stale_digest, "files": {}},
        }
    }

    verdicts = compare_fingerprints({"ops/beta": fingerprint}, lockfile)

    assert [(verdict.bundle_id, verdict.status) for verdict in verdicts] == [
        ("ops/beta", STATUS_MATCH),
        ("office/alpha", STATUS_REMOVED),
        ("ops/zeta", STATUS_REMOVED),
    ]
    removed = verdicts[1]
    assert removed.digest == ""
    assert removed.lockfile_digest == stale_digest
    assert removed.as_dict() == {
        "id": "office/alpha",
        "status": "removed",
        "digest": "",
        "lockfile_digest": stale_digest,
    }


def test_compare_combines_matched_new_and_removed(tmp_path):
    alpha = _write_bundle(tmp_path / "skills", "office/alpha")
    beta = _write_bundle(tmp_path / "skills", "ops/beta")
    alpha_print = compute_bundle_fingerprint("office/alpha", alpha)
    beta_print = compute_bundle_fingerprint("ops/beta", beta)
    lockfile = {
        "bundles": {
            "legacy/gone": {"digest": "sha256:" + "1" * 64, "files": {}},
            "office/alpha": alpha_print.lockfile_entry(),
        }
    }

    verdicts = compare_fingerprints(
        {"office/alpha": alpha_print, "ops/beta": beta_print}, lockfile
    )

    by_id = {verdict.bundle_id: verdict.status for verdict in verdicts}
    assert by_id == {
        "office/alpha": STATUS_MATCH,
        "ops/beta": STATUS_NEW,
        "legacy/gone": STATUS_REMOVED,
    }


def test_compare_prefers_missing_over_removed_for_incomplete_bundle(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    before = compute_bundle_fingerprint("office/demo", bundle_dir)
    lockfile = {"bundles": {"office/demo": before.lockfile_entry()}}

    (bundle_dir / "instructions.md").unlink()
    incomplete = compute_bundle_fingerprint("office/demo", bundle_dir)
    verdicts = compare_fingerprints({"office/demo": incomplete}, lockfile)

    assert [verdict.status for verdict in verdicts] == [STATUS_MISSING]


def test_compare_without_lockfile_or_empty_lockfile_reports_no_removed(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    fingerprint = compute_bundle_fingerprint("office/demo", bundle_dir)
    bundles = {"office/demo": fingerprint}

    without_lockfile = compare_fingerprints(bundles, None)
    empty_lockfile = compare_fingerprints(bundles, {"bundles": {}})

    assert [verdict.status for verdict in without_lockfile] == ["computed"]
    assert [verdict.status for verdict in empty_lockfile] == [STATUS_NEW]
    assert compare_fingerprints({}, {"bundles": {}}) == ()


def test_compare_marks_all_locked_bundles_removed_when_selection_is_empty(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "skills")
    fingerprint = compute_bundle_fingerprint("office/demo", bundle_dir)
    lockfile = {"bundles": {"office/demo": fingerprint.lockfile_entry()}}

    verdicts = compare_fingerprints({}, lockfile)

    assert [verdict.bundle_id for verdict in verdicts] == ["office/demo"]
    assert [verdict.status for verdict in verdicts] == [STATUS_REMOVED]
    assert verdicts[0].lockfile_digest == fingerprint.digest


def test_compare_removed_tolerates_malformed_lockfile_entry():
    verdicts = compare_fingerprints({}, {"bundles": {"office/demo": "not-a-dict"}})

    assert verdicts[0].status == STATUS_REMOVED
    assert verdicts[0].lockfile_digest is None
    assert "lockfile_digest" not in verdicts[0].as_dict()


def test_verify_reports_removed_bundle_after_deletion(tmp_path):
    alpha = _write_bundle(tmp_path / "skills", "office/alpha")
    beta = _write_bundle(tmp_path / "skills", "ops/beta")
    lockfile = tmp_path / "skills.lock.json"
    first = verify_bundle_fingerprints(
        {"office/alpha": alpha, "ops/beta": beta}, lockfile_path=lockfile
    )
    assert first.written is True

    report = verify_bundle_fingerprints({"office/alpha": alpha}, lockfile_path=lockfile)

    assert report.written is False
    assert report.matched == 1
    assert report.removed == 1
    assert report.ok is False
    removed = [
        verdict for verdict in report.verdicts if verdict.status == STATUS_REMOVED
    ]
    assert [verdict.bundle_id for verdict in removed] == ["ops/beta"]
    assert removed[0].digest == ""
    assert removed[0].lockfile_digest is not None
    payload = report.as_dict()
    assert payload["matched"] == 1
    assert payload["removed"] == 1
    assert payload["ok"] is False


def test_verify_update_accepts_removed_bundle(tmp_path):
    alpha = _write_bundle(tmp_path / "skills", "office/alpha")
    beta = _write_bundle(tmp_path / "skills", "ops/beta")
    lockfile = tmp_path / "skills.lock.json"
    verify_bundle_fingerprints(
        {"office/alpha": alpha, "ops/beta": beta}, lockfile_path=lockfile
    )

    updated = verify_bundle_fingerprints(
        {"office/alpha": alpha}, lockfile_path=lockfile, update=True
    )

    assert updated.written is True
    assert updated.removed == 0
    assert updated.ok is True
    assert set(load_lockfile(lockfile)["bundles"]) == {"office/alpha"}

    rechecked = verify_bundle_fingerprints(
        {"office/alpha": alpha}, lockfile_path=lockfile
    )
    assert rechecked.matched == 1
    assert rechecked.removed == 0
    assert rechecked.ok is True
