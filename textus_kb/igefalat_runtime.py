"""Runtime bootstrap for the gitignored IgeFalatok homiletical-aid SQLite artifact.

Same pattern as ``textus_kb.commentary_runtime`` (and, before it,
``theology_runtime`` / ``ruf_bible_local_db``): the database is built
locally (``scripts/igefalat_aid_prototype.py finalize``), uploaded once to a
PRIVATE Supabase Storage bucket and fetched from there on first use.

- ``get_status``: local-only, lenient validation (file opens, schema version,
  required tables). Never touches the network.
- ``ensure_status``: the single choke point for the UI. Local check first;
  only when no usable local file exists does it download from private
  Storage, verify the raw-byte SHA-256 (when configured) BEFORE writing,
  write a ``.part`` file, validate it strictly (schema + pinned record count
  + content hash) and atomically ``replace()`` it onto the real path. Never
  raises: every failure degrades to an "unavailable" status. The local file
  then acts as the cache for every later call and process.

An explicit ``database_path`` (or ``TEXTUS_IGEFALAT_DATABASE_PATH``) without
storage arguments never downloads, which keeps tests network-free.

The artifact holds only synthesized aids, Bible references and cited-source
metadata -- never the raw IgeFalatok or literature text.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_PATH = ROOT / "data" / "generated" / "igefalat_aids.sqlite3"

SCHEMA_VERSION = "1"
REQUIRED_TABLES = ("meta", "aids", "aid_passages", "aid_sources")

# Pinned production artifact (2026-12-09 finalize run).
EXPECTED_AID_COUNT = 614
EXPECTED_CONTENT_HASH = "d7d6e50fe9d0cdaa50e40851f5550bbad36827888b515b204bafedce21cbf65f"

IGEFALAT_DATABASE_PATH_ENV_VAR = "TEXTUS_IGEFALAT_DATABASE_PATH"
IGEFALAT_STORAGE_BUCKET_ENV_VAR = "TEXTUS_IGEFALAT_DB_STORAGE_BUCKET"
IGEFALAT_STORAGE_OBJECT_ENV_VAR = "TEXTUS_IGEFALAT_DB_STORAGE_OBJECT"
IGEFALAT_DATABASE_SHA256_ENV_VAR = "TEXTUS_IGEFALAT_DB_SHA256"
DEFAULT_STORAGE_BUCKET = "igefalat-db-private"
DEFAULT_STORAGE_OBJECT = "igefalat_aids.sqlite3"


@dataclass(frozen=True)
class IgefalatRuntimeStatus:
    available: bool
    reason: str
    database_path: str
    detail: str = ""


def content_hash(conn: sqlite3.Connection) -> str:
    """Deterministic hash of the distributed content (aid text + references + sources)."""
    digest = hashlib.sha256()
    for row in conn.execute("SELECT aid_id, reference_label, prompt_version, markdown FROM aids "
                            "WHERE status != 'error' ORDER BY aid_id"):
        digest.update("\x1f".join(str(v or "") for v in row).encode("utf-8") + b"\x1e")
    for table, cols in (("aid_passages", "aid_id, seq, book_id, start_chapter, start_verse, end_chapter, end_verse"),
                        ("aid_sources", "aid_id, tag, source_type, label, source_url, source_key")):
        for row in conn.execute(f"SELECT {cols} FROM {table} ORDER BY 1, 2"):
            digest.update("\x1f".join(str(v or "") for v in row).encode("utf-8") + b"\x1e")
    return digest.hexdigest()


def get_status(database_path: str | Path | None = None) -> IgefalatRuntimeStatus:
    return _validate_database(_resolve_database_path(database_path))


def ensure_status(
    database_path: str | Path | None = None,
    *,
    storage_bucket_id: str | None = None,
    storage_object_path: str | None = None,
    expected_database_sha256: str | None = None,
) -> IgefalatRuntimeStatus:
    explicit_path = database_path is not None
    env_override = bool(os.environ.get(IGEFALAT_DATABASE_PATH_ENV_VAR, "").strip())
    path = _resolve_database_path(database_path)
    status = _validate_database(path)
    if status.available:
        return status
    allow_download = (not explicit_path and not env_override) or (
        storage_bucket_id is not None or storage_object_path is not None
    )
    if not allow_download:
        return status
    return _download_and_install(
        path,
        storage_bucket_id=storage_bucket_id,
        storage_object_path=storage_object_path,
        expected_database_sha256=_resolve_expected_sha256(expected_database_sha256),
        fallback_reason=status.reason,
    )


def _download_and_install(
    path: Path,
    *,
    storage_bucket_id: str | None,
    storage_object_path: str | None,
    expected_database_sha256: str,
    fallback_reason: str = "",
) -> IgefalatRuntimeStatus:
    bucket_id = storage_bucket_id or _configured("storage_bucket", IGEFALAT_STORAGE_BUCKET_ENV_VAR)
    object_path = storage_object_path or _configured("storage_object", IGEFALAT_STORAGE_OBJECT_ENV_VAR)
    if not bucket_id or not object_path:
        return IgefalatRuntimeStatus(False, "storage_not_configured", str(path), fallback_reason)
    try:
        from supabase_client import get_supabase_client

        data = get_supabase_client().storage.from_(bucket_id).download(object_path)
    except Exception as exc:  # noqa: BLE001 - runtime bootstrap must fail closed
        return IgefalatRuntimeStatus(False, "download_failed", str(path), str(exc))
    if not data:
        return IgefalatRuntimeStatus(False, "download_empty", str(path))
    if expected_database_sha256 and hashlib.sha256(data).hexdigest() != expected_database_sha256:
        return IgefalatRuntimeStatus(False, "database_checksum_mismatch", str(path))

    tmp_path = path.with_suffix(path.suffix + ".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_bytes(data)
        strict = _validate_database(tmp_path, strict=True)
        if not strict.available:
            return IgefalatRuntimeStatus(False, strict.reason, str(path), strict.detail)
        tmp_path.replace(path)
    except OSError as exc:
        return IgefalatRuntimeStatus(False, "write_failed", str(path), str(exc))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return _validate_database(path)


def _validate_database(path: Path, *, strict: bool = False) -> IgefalatRuntimeStatus:
    if not path.is_file():
        return IgefalatRuntimeStatus(False, "database_missing", str(path))
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            missing = [t for t in REQUIRED_TABLES if t not in tables]
            if missing:
                return IgefalatRuntimeStatus(False, "schema_incompatible", str(path), f"missing={missing}")
            row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            if not row or row[0] != SCHEMA_VERSION:
                return IgefalatRuntimeStatus(False, "schema_incompatible", str(path),
                                             f"schema_version={row[0] if row else '<missing>'}")
            if strict:
                count = conn.execute("SELECT COUNT(*) FROM aids WHERE status != 'error'").fetchone()[0]
                problems = []
                if count != EXPECTED_AID_COUNT:
                    problems.append(f"aid_count={count} expected={EXPECTED_AID_COUNT}")
                if EXPECTED_CONTENT_HASH and content_hash(conn) != EXPECTED_CONTENT_HASH:
                    problems.append("content_hash mismatch")
                if problems:
                    return IgefalatRuntimeStatus(False, "metadata_validation_failed", str(path), "; ".join(problems))
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return IgefalatRuntimeStatus(False, "database_unopenable", str(path), str(exc))
    return IgefalatRuntimeStatus(True, "ok", str(path))


def _resolve_database_path(database_path: str | Path | None) -> Path:
    if database_path is not None:
        return Path(database_path)
    env_value = os.environ.get(IGEFALAT_DATABASE_PATH_ENV_VAR, "").strip()
    return Path(env_value) if env_value else DEFAULT_DATABASE_PATH


def _resolve_expected_sha256(expected: str | None) -> str:
    if expected is not None:
        return expected.strip().lower()
    return _configured("database_sha256", IGEFALAT_DATABASE_SHA256_ENV_VAR).lower()


def _configured(key: str, env_var: str) -> str:
    """Env var first, then ``[igefalat_database]`` in Streamlit secrets."""
    env_value = os.environ.get(env_var, "").strip()
    if env_value:
        return env_value
    try:
        import streamlit as st

        cfg = st.secrets.get("igefalat_database", {})
        value = cfg.get(key) if isinstance(cfg, dict) else getattr(cfg, key, "")
        return str(value or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = [
    "DEFAULT_DATABASE_PATH",
    "DEFAULT_STORAGE_BUCKET",
    "DEFAULT_STORAGE_OBJECT",
    "EXPECTED_AID_COUNT",
    "EXPECTED_CONTENT_HASH",
    "IGEFALAT_DATABASE_PATH_ENV_VAR",
    "IGEFALAT_DATABASE_SHA256_ENV_VAR",
    "IGEFALAT_STORAGE_BUCKET_ENV_VAR",
    "IGEFALAT_STORAGE_OBJECT_ENV_VAR",
    "IgefalatRuntimeStatus",
    "content_hash",
    "ensure_status",
    "get_status",
    "sha256_file",
]
