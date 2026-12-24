# Copyright (c) 2026 ARPA Hellenic Logical Systems
# SPDX-License-Identifier: MIT

"""Deterministic fingerprints for skill bundles and lockfile verification.

``skillware doctor --verify`` hashes a bundle's files and compares the result to a
committed lockfile, so a CI job can tell whether the checked-out skills are the ones
that were reviewed. Hashing is byte-based and path-independent: the same bundle
produces the same digest on any machine, in any directory.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from uuid import uuid4

BUNDLE_CORE_FILES: Tuple[str, ...] = (
    "manifest.yaml",
    "skill.py",
    "instructions.md",
    "card.json",
)
LOCKFILE_SCHEMA = "skillware-lockfile/1"
LOCKFILE_SIGNING_KEY_ENV = "SKILLWARE_LOCKFILE_SIGNING_KEY"
SIGNATURE_ALGORITHM = "hmac-sha256"
SIGNATURE_SUFFIX = ".sig"

STATUS_COMPUTED = "computed"
STATUS_MATCH = "match"
STATUS_DRIFT = "drift"
STATUS_NEW = "new"
STATUS_MISSING = "missing"
STATUS_REMOVED = "removed"

STATUS_SIGNATURE_SIGNED = "signed"
STATUS_SIGNATURE_VALID = "valid"
STATUS_SIGNATURE_MISSING_KEY = "missing_key"
STATUS_SIGNATURE_MISSING_LOCKFILE = "missing_lockfile"
STATUS_SIGNATURE_MISSING_SIGNATURE = "missing_signature"
STATUS_SIGNATURE_MALFORMED = "malformed_signature"
STATUS_SIGNATURE_MISMATCH = "mismatch"

_IGNORED_DIR_NAMES = frozenset({"__pycache__"})
_IGNORED_FILE_NAMES = frozenset({".DS_Store"})
_IGNORED_FILE_SUFFIXES = (".pyc", ".pyo")
_SIGNATURE_LINE_RE = re.compile(rf"{SIGNATURE_ALGORITHM}:([0-9a-f]{{64}})(?:\r?\n)?")

DIGEST_PREFIX = "sha256:"


@dataclass(frozen=True)
class BundleFingerprint:
    """Digest of one bundle, plus the per-file digests it was built from."""

    bundle_id: str
    digest: str
    files: Mapping[str, str]
    missing: Tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        """Return True when every core bundle file is present."""
        return not self.missing

    def lockfile_entry(self) -> Dict[str, Any]:
        """Return the lockfile representation of this bundle."""
        return {"digest": self.digest, "files": dict(self.files)}


@dataclass(frozen=True)
class BundleVerdict:
    """Comparison result for a single bundle."""

    bundle_id: str
    status: str
    digest: str
    lockfile_digest: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        """Return a JSON-ready representation of the verdict."""
        payload: Dict[str, Any] = {
            "id": self.bundle_id,
            "status": self.status,
            "digest": self.digest,
        }
        if self.lockfile_digest is not None:
            payload["lockfile_digest"] = self.lockfile_digest
        return payload


@dataclass(frozen=True)
class SignatureReport:
    """Result of signing or verifying a lockfile signature."""

    enabled: bool
    ok: bool
    status: str
    algorithm: str = SIGNATURE_ALGORITHM
    sig_file: Optional[str] = None
    detail: str = ""

    def as_dict(self) -> Dict[str, Any]:
        """Return a JSON-ready representation of the signature result."""
        return {
            "enabled": self.enabled,
            "ok": self.ok,
            "status": self.status,
            "algorithm": self.algorithm,
            "sig_file": self.sig_file,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class VerifyReport:
    """Aggregate of every bundle verdict produced by one ``doctor --verify`` run."""

    lockfile: Optional[str]
    written: bool
    verdicts: Tuple[BundleVerdict, ...]
    signature: Optional[SignatureReport] = None

    def count(self, status: str) -> int:
        """Return the number of bundles with the given status."""
        return sum(1 for verdict in self.verdicts if verdict.status == status)

    @property
    def matched(self) -> int:
        """Bundles whose digest equals the lockfile entry."""
        return self.count(STATUS_MATCH)

    @property
    def drifted(self) -> int:
        """Bundles whose digest differs from the lockfile entry."""
        return self.count(STATUS_DRIFT)

    @property
    def new(self) -> int:
        """Bundles missing from the lockfile entirely."""
        return self.count(STATUS_NEW)

    @property
    def missing(self) -> int:
        """Bundles with at least one missing core file."""
        return self.count(STATUS_MISSING)

    @property
    def removed(self) -> int:
        """Bundles present in the lockfile but absent from the verified set."""
        return self.count(STATUS_REMOVED)

    @property
    def ok(self) -> bool:
        """Return True when nothing drifted, is missing, is untracked, or was removed."""
        return (
            self.drifted == 0
            and self.missing == 0
            and self.new == 0
            and self.removed == 0
            and (self.signature is None or self.signature.ok)
        )

    def as_dict(self) -> Dict[str, Any]:
        """Return a JSON-ready representation of the whole report."""
        payload: Dict[str, Any] = {
            "enabled": True,
            "lockfile": self.lockfile,
            "written": self.written,
            "matched": self.matched,
            "drifted": self.drifted,
            "new": self.new,
            "missing": self.missing,
            "removed": self.removed,
            "ok": self.ok,
            "bundles": [verdict.as_dict() for verdict in self.verdicts],
        }
        if self.signature is not None:
            payload["signature"] = self.signature.as_dict()
        return payload


def hash_file(path: Path) -> str:
    """Return the ``sha256:`` digest of a file's raw bytes."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return f"{DIGEST_PREFIX}{digest.hexdigest()}"


def _iter_bundle_files(bundle_dir: Path, all_files: bool) -> List[Path]:
    if not all_files:
        return [
            bundle_dir / name
            for name in BUNDLE_CORE_FILES
            if (bundle_dir / name).is_file()
        ]

    candidates: List[Path] = []
    for path in bundle_dir.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(bundle_dir)
        if any(part in _IGNORED_DIR_NAMES for part in relative.parts[:-1]):
            continue
        if path.name in _IGNORED_FILE_NAMES or path.suffix in _IGNORED_FILE_SUFFIXES:
            continue
        candidates.append(path)
    return candidates


def bundle_relative_paths(bundle_dir: Path, all_files: bool = False) -> List[str]:
    """Return the bundle-relative POSIX paths that take part in the digest."""
    files = _iter_bundle_files(bundle_dir, all_files)
    return sorted(path.relative_to(bundle_dir).as_posix() for path in files)


def compute_bundle_fingerprint(
    bundle_id: str,
    bundle_dir: Path,
    all_files: bool = False,
) -> BundleFingerprint:
    """Hash one bundle.

    The bundle digest is the SHA-256 of ``"<relative path>\\0<file digest>\\n"`` for every
    participating file, in path order, so it does not depend on the absolute location of
    the bundle or its timestamps.
    """
    files: Dict[str, str] = {}
    for relative in bundle_relative_paths(bundle_dir, all_files=all_files):
        files[relative] = hash_file(bundle_dir / relative)

    digest = hashlib.sha256()
    for relative in files:
        digest.update(f"{relative}\0{files[relative]}\n".encode("utf-8"))

    missing = tuple(name for name in BUNDLE_CORE_FILES if name not in files)
    return BundleFingerprint(
        bundle_id=bundle_id,
        digest=f"{DIGEST_PREFIX}{digest.hexdigest()}",
        files=files,
        missing=missing,
    )


def compute_fingerprints(
    bundle_dirs: Mapping[str, Path],
    all_files: bool = False,
) -> Dict[str, BundleFingerprint]:
    """Hash every bundle in ``bundle_dirs`` (bundle id -> directory)."""
    return {
        bundle_id: compute_bundle_fingerprint(
            bundle_id, bundle_dir, all_files=all_files
        )
        for bundle_id, bundle_dir in bundle_dirs.items()
    }


def _validate_lockfile_payload(payload: Any, path: Path) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError(f"Lockfile {path} is not a JSON object")
    schema = payload.get("schema")
    if schema != LOCKFILE_SCHEMA:
        raise ValueError(
            f"Lockfile {path} has unsupported schema {schema!r}; expected {LOCKFILE_SCHEMA!r}"
        )
    bundles = payload.get("bundles")
    if not isinstance(bundles, dict):
        raise ValueError(f"Lockfile {path} is missing a 'bundles' object")
    return payload


def load_lockfile(path: Path) -> Optional[Dict[str, Any]]:
    """Read a lockfile, or return None when it does not exist yet."""
    if not path.is_file():
        return None
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    return _validate_lockfile_payload(payload, path)


def signature_path_for(lockfile_path: Path) -> Path:
    """Return the detached signature path for ``lockfile_path``."""
    return lockfile_path.with_name(f"{lockfile_path.name}{SIGNATURE_SUFFIX}")


def _signature_hex(lockfile_bytes: bytes, signing_key: str) -> str:
    return hmac.new(
        signing_key.encode("utf-8"), lockfile_bytes, hashlib.sha256
    ).hexdigest()


def sign_lockfile_bytes(lockfile_bytes: bytes, signing_key: str) -> str:
    """Return an ``hmac-sha256:...`` signature line for raw lockfile bytes."""
    if not signing_key or not signing_key.strip():
        raise ValueError("Lockfile signing key must be non-empty")
    return f"{SIGNATURE_ALGORITHM}:{_signature_hex(lockfile_bytes, signing_key)}"


def parse_lockfile_signature(signature_text: str) -> Optional[str]:
    """Return the lowercase hex digest from a detached signature line, or None."""
    match = _SIGNATURE_LINE_RE.fullmatch(signature_text)
    if match is None:
        return None
    return match.group(1)


def _get_lockfile_signing_key() -> Optional[str]:
    from skillware.core.secrets import EnvSecretProvider

    return EnvSecretProvider().get(LOCKFILE_SIGNING_KEY_ENV)


def _unlink_if_exists(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _replace_with_retry(source: Path, target: Path) -> None:
    for attempt in range(6):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.015 * (attempt + 1))


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{uuid4().hex[:8]}.tmp"
    try:
        tmp_path.write_bytes(data)
        _replace_with_retry(tmp_path, path)
    except Exception:
        _unlink_if_exists(tmp_path)
        raise


def _lockfile_payload(
    fingerprints: Mapping[str, BundleFingerprint],
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "schema": LOCKFILE_SCHEMA,
        "generated_at": generated_at
        or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bundles": {
            bundle_id: fingerprint.lockfile_entry()
            for bundle_id, fingerprint in sorted(fingerprints.items())
        },
    }


def _serialize_lockfile(payload: Mapping[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_lockfile(
    path: Path,
    fingerprints: Mapping[str, BundleFingerprint],
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Write a lockfile atomically for ``fingerprints`` and return its payload."""
    payload = _lockfile_payload(fingerprints, generated_at=generated_at)
    _atomic_write_bytes(path, _serialize_lockfile(payload))
    return payload


def write_signed_lockfile(
    path: Path,
    fingerprints: Mapping[str, BundleFingerprint],
    signing_key: str,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Write a lockfile and its detached ``.sig`` atomically, returning the payload."""
    payload = _lockfile_payload(fingerprints, generated_at=generated_at)
    lockfile_bytes = _serialize_lockfile(payload)
    sig_path = signature_path_for(path)
    sig_bytes = (sign_lockfile_bytes(lockfile_bytes, signing_key) + "\n").encode(
        "ascii"
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    lock_tmp = path.parent / f".{path.name}.{uuid4().hex[:8]}.tmp"
    sig_tmp = sig_path.parent / f".{sig_path.name}.{uuid4().hex[:8]}.tmp"
    try:
        lock_tmp.write_bytes(lockfile_bytes)
        sig_tmp.write_bytes(sig_bytes)
        _replace_with_retry(lock_tmp, path)
        try:
            _replace_with_retry(sig_tmp, sig_path)
        except Exception:
            _unlink_if_exists(sig_path)
            raise
    except Exception:
        _unlink_if_exists(lock_tmp)
        _unlink_if_exists(sig_tmp)
        raise
    return payload


def compare_fingerprints(
    fingerprints: Mapping[str, BundleFingerprint],
    lockfile: Optional[Mapping[str, Any]],
) -> Tuple[BundleVerdict, ...]:
    """Compare computed fingerprints against a loaded lockfile.

    Lockfile entries without a matching fingerprint on disk are reported as
    ``removed`` with an empty digest.
    """
    locked: Mapping[str, Any] = {}
    if lockfile:
        locked = lockfile.get("bundles") or {}

    verdicts: List[BundleVerdict] = []
    for bundle_id, fingerprint in sorted(fingerprints.items()):
        entry = locked.get(bundle_id) if isinstance(locked, Mapping) else None
        locked_digest = entry.get("digest") if isinstance(entry, Mapping) else None

        if not fingerprint.complete:
            verdicts.append(
                BundleVerdict(
                    bundle_id=bundle_id,
                    status=STATUS_MISSING,
                    digest=fingerprint.digest,
                    lockfile_digest=locked_digest,
                )
            )
        elif lockfile is None:
            verdicts.append(
                BundleVerdict(
                    bundle_id=bundle_id,
                    status=STATUS_COMPUTED,
                    digest=fingerprint.digest,
                )
            )
        elif locked_digest is None:
            verdicts.append(
                BundleVerdict(
                    bundle_id=bundle_id, status=STATUS_NEW, digest=fingerprint.digest
                )
            )
        elif locked_digest == fingerprint.digest:
            verdicts.append(
                BundleVerdict(
                    bundle_id=bundle_id,
                    status=STATUS_MATCH,
                    digest=fingerprint.digest,
                    lockfile_digest=locked_digest,
                )
            )
        else:
            verdicts.append(
                BundleVerdict(
                    bundle_id=bundle_id,
                    status=STATUS_DRIFT,
                    digest=fingerprint.digest,
                    lockfile_digest=locked_digest,
                )
            )
    if isinstance(locked, Mapping):
        for bundle_id in sorted(locked):
            if bundle_id in fingerprints:
                continue
            entry = locked.get(bundle_id)
            locked_digest = entry.get("digest") if isinstance(entry, Mapping) else None
            verdicts.append(
                BundleVerdict(
                    bundle_id=bundle_id,
                    status=STATUS_REMOVED,
                    digest="",
                    lockfile_digest=locked_digest,
                )
            )
    return tuple(verdicts)


def _signature_failure(
    lockfile_path: Path,
    sig_path: Path,
    status: str,
    detail: str,
) -> VerifyReport:
    return VerifyReport(
        lockfile=str(lockfile_path),
        written=False,
        verdicts=(),
        signature=SignatureReport(
            enabled=True,
            ok=False,
            status=status,
            sig_file=str(sig_path),
            detail=detail,
        ),
    )


def verify_bundle_fingerprints(
    bundle_dirs: Mapping[str, Path],
    lockfile_path: Optional[Path],
    all_files: bool = False,
    update: bool = False,
    sign: bool = False,
    verify_signature: bool = False,
) -> VerifyReport:
    """Hash the bundles and compare them against ``lockfile_path``.

    Without a lockfile path this only reports digests. With one, a missing file or
    ``update=True`` writes the lockfile; otherwise the existing lockfile is compared
    and drift, additions, or removals are reported. ``sign`` also writes a detached
    HMAC-SHA256 signature when writing a lockfile. ``verify_signature`` validates
    that signature before the lockfile is parsed or compared.
    """
    if sign and verify_signature:
        raise ValueError("sign and verify_signature are mutually exclusive")
    if verify_signature and update:
        raise ValueError("verify_signature cannot be combined with update")
    if (sign or verify_signature) and lockfile_path is None:
        raise ValueError(
            "lockfile_path is required for signing or signature verification"
        )

    if lockfile_path is None:
        fingerprints = compute_fingerprints(bundle_dirs, all_files=all_files)
        return VerifyReport(
            lockfile=None,
            written=False,
            verdicts=compare_fingerprints(fingerprints, None),
        )

    sig_path = signature_path_for(lockfile_path)

    if verify_signature:
        if not lockfile_path.is_file():
            return _signature_failure(
                lockfile_path,
                sig_path,
                STATUS_SIGNATURE_MISSING_LOCKFILE,
                f"Lockfile {lockfile_path} does not exist",
            )
        verified_key = _get_lockfile_signing_key()
        if verified_key is None:
            return _signature_failure(
                lockfile_path,
                sig_path,
                STATUS_SIGNATURE_MISSING_KEY,
                f"{LOCKFILE_SIGNING_KEY_ENV} is not set",
            )
        if not sig_path.is_file():
            return _signature_failure(
                lockfile_path,
                sig_path,
                STATUS_SIGNATURE_MISSING_SIGNATURE,
                f"Signature file {sig_path} does not exist",
            )
        try:
            signature_text = sig_path.read_bytes().decode("ascii")
        except UnicodeDecodeError:
            signature_text = ""
        provided_hex = parse_lockfile_signature(signature_text)
        if provided_hex is None:
            return _signature_failure(
                lockfile_path,
                sig_path,
                STATUS_SIGNATURE_MALFORMED,
                f"Signature file {sig_path} is not a valid "
                f"{SIGNATURE_ALGORITHM} signature",
            )
        lockfile_bytes = lockfile_path.read_bytes()
        expected_hex = _signature_hex(lockfile_bytes, verified_key)
        if not hmac.compare_digest(expected_hex, provided_hex):
            return _signature_failure(
                lockfile_path,
                sig_path,
                STATUS_SIGNATURE_MISMATCH,
                f"Signature in {sig_path} does not match {lockfile_path}",
            )
        verified_lockfile = _validate_lockfile_payload(
            json.loads(lockfile_bytes.decode("utf-8")), lockfile_path
        )
        fingerprints = compute_fingerprints(bundle_dirs, all_files=all_files)
        return VerifyReport(
            lockfile=str(lockfile_path),
            written=False,
            verdicts=compare_fingerprints(fingerprints, verified_lockfile),
            signature=SignatureReport(
                enabled=True,
                ok=True,
                status=STATUS_SIGNATURE_VALID,
                sig_file=str(sig_path),
            ),
        )

    if sign and lockfile_path.is_file() and not update:
        raise ValueError(
            "sign=True requires a lockfile write; pass update=True to replace "
            "an existing lockfile"
        )

    signing_key: Optional[str] = None
    if sign:
        signing_key = _get_lockfile_signing_key()
        if signing_key is None:
            return _signature_failure(
                lockfile_path,
                sig_path,
                STATUS_SIGNATURE_MISSING_KEY,
                f"{LOCKFILE_SIGNING_KEY_ENV} is not set",
            )

    fingerprints = compute_fingerprints(bundle_dirs, all_files=all_files)
    existing = load_lockfile(lockfile_path)
    if existing is None or update:
        if sign and signing_key is not None:
            write_signed_lockfile(lockfile_path, fingerprints, signing_key)
            signature = SignatureReport(
                enabled=True,
                ok=True,
                status=STATUS_SIGNATURE_SIGNED,
                sig_file=str(sig_path),
            )
        else:
            write_lockfile(lockfile_path, fingerprints)
            _unlink_if_exists(sig_path)
            signature = None
        return VerifyReport(
            lockfile=str(lockfile_path),
            written=True,
            verdicts=compare_fingerprints(fingerprints, None),
            signature=signature,
        )

    return VerifyReport(
        lockfile=str(lockfile_path),
        written=False,
        verdicts=compare_fingerprints(fingerprints, existing),
    )


def summarize_verdicts(verdicts: Sequence[BundleVerdict]) -> Dict[str, int]:
    """Return a status -> count mapping, for compact console summaries."""
    counts: Dict[str, int] = {}
    for verdict in verdicts:
        counts[verdict.status] = counts.get(verdict.status, 0) + 1
    return counts
