"""Tests for deterministic bundle fingerprints and lockfile verification."""

import hashlib
import hmac
import json
from pathlib import Path

import pytest

from skillware.core.integrity import (
    BUNDLE_CORE_FILES,
    LOCKFILE_SCHEMA,
    LOCKFILE_SIGNING_KEY_ENV,
    SIGNATURE_ALGORITHM,
    STATUS_DRIFT,
    STATUS_MATCH,
    STATUS_MISSING,
    STATUS_NEW,
    STATUS_REMOVED,
    STATUS_SIGNATURE_MALFORMED,
    STATUS_SIGNATURE_MISMATCH,
    STATUS_SIGNATURE_MISSING_KEY,
    STATUS_SIGNATURE_MISSING_LOCKFILE,
    STATUS_SIGNATURE_MISSING_SIGNATURE,
    STATUS_SIGNATURE_SIGNED,
    STATUS_SIGNATURE_VALID,
    compute_bundle_fingerprint,
    compute_fingerprints,
    compare_fingerprints,
    load_lockfile,
    parse_lockfile_signature,
    signature_path_for,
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


def test_write_signed_lockfile_then_verify_valid(tmp_path, monkeypatch):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "  test-signing-key  ")

    written = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )

    assert written.written is True
    assert written.ok is True
    assert written.signature is not None
    assert written.signature.ok is True
    assert written.signature.status == STATUS_SIGNATURE_SIGNED
    assert written.signature.algorithm == SIGNATURE_ALGORITHM
    assert written.signature.sig_file == str(sig_file)
    assert sig_file.is_file()
    expected_hex = hmac.new(
        b"test-signing-key", lockfile.read_bytes(), hashlib.sha256
    ).hexdigest()
    assert sig_file.read_text(encoding="ascii") == (
        f"{SIGNATURE_ALGORITHM}:{expected_hex}\n"
    )
    assert list(tmp_path.glob(".*.tmp")) == []
    signature_payload = written.as_dict()["signature"]
    assert signature_payload == {
        "enabled": True,
        "ok": True,
        "status": STATUS_SIGNATURE_SIGNED,
        "algorithm": SIGNATURE_ALGORITHM,
        "sig_file": str(sig_file),
        "detail": "",
    }

    checked = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, verify_signature=True
    )
    assert checked.written is False
    assert checked.matched == 1
    assert checked.ok is True
    assert checked.signature is not None
    assert checked.signature.ok is True
    assert checked.signature.status == STATUS_SIGNATURE_VALID


def test_unsigned_lockfile_remains_supported_without_signature(tmp_path, monkeypatch):
    monkeypatch.delenv(LOCKFILE_SIGNING_KEY_ENV, raising=False)
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"

    written = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile
    )
    checked = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile
    )

    assert written.signature is None
    assert checked.signature is None
    assert "signature" not in written.as_dict()
    assert "signature" not in checked.as_dict()
    assert not signature_path_for(lockfile).exists()
    assert checked.ok is True
    assert checked.matched == 1


def test_signed_update_replaces_signature_and_reverifies(tmp_path, monkeypatch):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    first = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )
    assert first.ok is True
    first_signature = sig_file.read_bytes()

    (bundle_dir / "skill.py").write_text("# changed\n", encoding="utf-8")
    updated = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, update=True, sign=True
    )
    assert updated.written is True
    assert updated.ok is True
    assert updated.signature is not None
    assert updated.signature.status == STATUS_SIGNATURE_SIGNED
    assert sig_file.read_bytes() != first_signature

    checked = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, verify_signature=True
    )
    assert checked.ok is True
    assert checked.matched == 1
    assert checked.signature is not None
    assert checked.signature.status == STATUS_SIGNATURE_VALID


def test_unsigned_update_removes_stale_signature(tmp_path, monkeypatch):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )
    assert sig_file.is_file()

    updated = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, update=True
    )

    assert updated.written is True
    assert updated.signature is None
    assert updated.ok is True
    assert not sig_file.exists()
    checked = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile
    )
    assert checked.ok is True
    assert checked.signature is None


@pytest.mark.parametrize("key", [None, "", "   "])
def test_sign_missing_key_fails_closed_without_writing(tmp_path, monkeypatch, key):
    if key is None:
        monkeypatch.delenv(LOCKFILE_SIGNING_KEY_ENV, raising=False)
    else:
        monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, key)
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)

    report = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )

    assert report.written is False
    assert report.ok is False
    assert report.verdicts == ()
    assert report.signature is not None
    assert report.signature.ok is False
    assert report.signature.status == STATUS_SIGNATURE_MISSING_KEY
    assert LOCKFILE_SIGNING_KEY_ENV in report.signature.detail
    assert not lockfile.exists()
    assert not sig_file.exists()
    assert report.as_dict()["ok"] is False
    assert report.as_dict()["signature"]["status"] == STATUS_SIGNATURE_MISSING_KEY


def test_sign_existing_lockfile_without_update_is_rejected(tmp_path, monkeypatch):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)
    verify_bundle_fingerprints({"office/demo": bundle_dir}, lockfile_path=lockfile)
    before = lockfile.read_bytes()
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")

    with pytest.raises(ValueError, match="update=True"):
        verify_bundle_fingerprints(
            {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
        )

    assert lockfile.read_bytes() == before
    assert not sig_file.exists()


def test_signed_update_missing_key_leaves_existing_files_untouched(
    tmp_path, monkeypatch
):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )
    lock_before = lockfile.read_bytes()
    sig_before = sig_file.read_bytes()

    (bundle_dir / "skill.py").write_text("# changed\n", encoding="utf-8")
    monkeypatch.delenv(LOCKFILE_SIGNING_KEY_ENV, raising=False)
    report = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, update=True, sign=True
    )

    assert report.written is False
    assert report.ok is False
    assert report.signature is not None
    assert report.signature.status == STATUS_SIGNATURE_MISSING_KEY
    assert lockfile.read_bytes() == lock_before
    assert sig_file.read_bytes() == sig_before


def test_verify_signature_missing_lockfile_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)

    report = verify_bundle_fingerprints(
        {}, lockfile_path=lockfile, verify_signature=True
    )

    assert report.written is False
    assert report.ok is False
    assert report.verdicts == ()
    assert report.signature is not None
    assert report.signature.status == STATUS_SIGNATURE_MISSING_LOCKFILE
    assert not lockfile.exists()
    assert not sig_file.exists()


def test_verify_signature_missing_key_fails_closed(tmp_path, monkeypatch):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )
    monkeypatch.delenv(LOCKFILE_SIGNING_KEY_ENV, raising=False)

    report = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, verify_signature=True
    )

    assert report.written is False
    assert report.ok is False
    assert report.matched == 0
    assert report.verdicts == ()
    assert report.signature is not None
    assert report.signature.ok is False
    assert report.signature.status == STATUS_SIGNATURE_MISSING_KEY


def test_verify_signature_missing_signature_fails_closed(tmp_path, monkeypatch):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    verify_bundle_fingerprints({"office/demo": bundle_dir}, lockfile_path=lockfile)
    assert not signature_path_for(lockfile).exists()

    report = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, verify_signature=True
    )

    assert report.written is False
    assert report.ok is False
    assert report.verdicts == ()
    assert report.signature is not None
    assert report.signature.status == STATUS_SIGNATURE_MISSING_SIGNATURE
    assert not signature_path_for(lockfile).exists()


@pytest.mark.parametrize(
    "bad_signature",
    [
        "",
        f"{SIGNATURE_ALGORITHM}:{'A' * 64}\n",
        f"{SIGNATURE_ALGORITHM}:{'a' * 63}\n",
        f"sha256:{'a' * 64}\n",
        f"{SIGNATURE_ALGORITHM}:{'a' * 64} \n",
        f"{SIGNATURE_ALGORITHM}:{'a' * 64}\n\n",
    ],
)
def test_verify_signature_rejects_malformed_signature(
    tmp_path, monkeypatch, bad_signature
):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    sig_file = signature_path_for(lockfile)
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )
    sig_file.write_text(bad_signature, encoding="ascii")

    report = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, verify_signature=True
    )

    assert report.written is False
    assert report.ok is False
    assert report.verdicts == ()
    assert report.signature is not None
    assert report.signature.status == STATUS_SIGNATURE_MALFORMED


def test_verify_signature_rejects_tampered_lockfile_before_parsing(
    tmp_path, monkeypatch
):
    bundle_dir = _write_bundle(tmp_path / "skills")
    lockfile = tmp_path / "skills.lock.json"
    monkeypatch.setenv(LOCKFILE_SIGNING_KEY_ENV, "key-one")
    verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, sign=True
    )
    lockfile.write_bytes(b'{"schema": "tampered/1", "bundles": {}}\n')

    report = verify_bundle_fingerprints(
        {"office/demo": bundle_dir}, lockfile_path=lockfile, verify_signature=True
    )

    assert report.written is False
    assert report.ok is False
    assert report.verdicts == ()
    assert report.signature is not None
    assert report.signature.status == STATUS_SIGNATURE_MISMATCH
    assert "does not match" in report.signature.detail


def test_parse_lockfile_signature_accepts_canonical_lines():
    hexdigest = "a" * 64
    assert parse_lockfile_signature(f"{SIGNATURE_ALGORITHM}:{hexdigest}\n") == hexdigest
    assert parse_lockfile_signature(f"{SIGNATURE_ALGORITHM}:{hexdigest}") == hexdigest
    assert (
        parse_lockfile_signature(f"{SIGNATURE_ALGORITHM}:{hexdigest}\r\n") == hexdigest
    )
    assert parse_lockfile_signature(f"{SIGNATURE_ALGORITHM}:{hexdigest}\n\n") is None


def test_verify_signature_flag_combinations_are_rejected(tmp_path):
    lockfile = tmp_path / "skills.lock.json"
    with pytest.raises(ValueError, match="mutually exclusive"):
        verify_bundle_fingerprints(
            {}, lockfile_path=lockfile, sign=True, verify_signature=True
        )
    with pytest.raises(ValueError, match="update"):
        verify_bundle_fingerprints(
            {}, lockfile_path=lockfile, update=True, verify_signature=True
        )
    with pytest.raises(ValueError, match="lockfile_path"):
        verify_bundle_fingerprints({}, lockfile_path=None, sign=True)
