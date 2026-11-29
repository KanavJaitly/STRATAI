"""Durable storage for the game manual system's files, in PostgreSQL (2026-11-29).

**Why.** The manual system keeps write-once files: the uploaded PDF, the processing ledger, the structure, the OCR
record, the verification reports, and ruleset approval records. Locally they live on disk. The hosted API runs on
Render's free plan, which has no persistent disk: every restart or redeploy starts with an empty filesystem. The hosted
database (Neon) is already the system of record, so it keeps these files too. No new service is introduced.

**How (write-through, local cache).** Every module keeps reading and writing its files on the local filesystem exactly
as before. With persistence on (`ARTIFACT_PERSISTENCE=database`):
- each completed write-once file is also stored in `stored_artifacts` (migration 0017), and each append to a log
  (`attempts.jsonl`, `runs.jsonl`) is applied there too;
- at startup every stored file except PDFs is written back to the local cache (a few MB of JSON);
- a PDF is fetched from the database only when it is read (`ensure_local`), so a cold start never downloads them all.

**Guarantees.**
- Write-once rows are immutable: the database refuses to change or delete them (triggers in 0017), and a second write
  of the same path with different bytes raises `storage_integrity`, as the filesystem write-once does.
- A log row only grows: an update that does not start with the stored bytes is refused (trigger).
- Every restored file is checked against its stored sha256 before it is written.
- A configured byte limit (`ARTIFACT_DB_MAX_BYTES`) keeps the files from filling the database (Neon's free plan has
  0.5 GB): a write past it is refused with `storage_full` before anything is stored.
- Lock and marker files are never stored: they are local to the running process by design.

Without persistence configured (local development, tests), every hook is a no-op.
"""

from __future__ import annotations

import hashlib
import logging
import os
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

KINDS = ("write_once", "append_log", "replaceable")
NEVER_STORED = frozenset({"lock", "running"})  # process-local markers
LAZY_SUFFIXES = (".pdf",)  # fetched on first read, never restored at startup


class StorageError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class DurableStore:
    """The database-backed copy of the files under one or more local roots, each stored under its root's name."""

    def __init__(self, database, roots: dict[str, Path], max_bytes: int) -> None:
        if not roots:
            raise ValueError("at least one root is required")
        self.database = database
        self.roots = {name: Path(root).resolve() for name, root in roots.items()}
        self.max_bytes = int(max_bytes)
        self.unavailable: str | None = None  # set by check_ready when the table cannot be used

    def check_ready(self) -> bool:
        """Whether stored_artifacts can be used. When it cannot (migration 0017 not applied, database down), every
        write is refused with storage_unavailable, so nothing is accepted onto a disk the next restart wipes."""
        try:
            with self.database.cursor() as cursor:
                cursor.execute("SELECT 1 FROM stored_artifacts LIMIT 1")
                cursor.fetchall()
        except Exception as exc:  # noqa: BLE001 -- reported, and writes are refused until it is fixed
            self.unavailable = f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}"
            logger.error("durable storage unavailable, manual-system writes are refused: %s", self.unavailable)
            return False
        self.unavailable = None
        return True

    def _require_ready(self) -> None:
        if self.unavailable is not None and not self.check_ready():
            raise StorageError("storage_unavailable", "durable storage for manual files is not available on this "
                                                      "server (is migration 0017 applied?): nothing was stored")

    # --- paths ---------------------------------------------------------------------------------------------------

    def key(self, path: Path) -> str | None:
        """The stored name of a local file (`<root name>/<relative path>`), or None when it is under no root."""
        resolved = Path(path).resolve()
        for name, root in self.roots.items():
            try:
                relative = resolved.relative_to(root)
            except ValueError:
                continue
            return f"{name}/{relative.as_posix()}"
        return None

    def local(self, key: str) -> Path:
        name, _, relative = key.partition("/")
        if name not in self.roots or not relative or ".." in Path(relative).parts:
            raise StorageError("storage_integrity", f"stored artifact {key!r} names no configured root")
        return self.roots[name] / relative

    # --- writes --------------------------------------------------------------------------------------------------

    def usage(self) -> int:
        with self.database.cursor() as cursor:
            cursor.execute("SELECT COALESCE(SUM(byte_size), 0) FROM stored_artifacts")
            return int(cursor.fetchone()[0])

    def _check_capacity(self, extra: int) -> None:
        self._require_ready()
        if self.usage() + extra > self.max_bytes:
            raise StorageError("storage_full", f"storing {extra} more bytes would exceed the configured limit of "
                                               f"{self.max_bytes} bytes for stored manual files")

    def persist(self, path: Path, kind: str = "write_once") -> None:
        """Store a completed local file. A write-once path already stored with other bytes is a storage_integrity
        error; the same bytes again are accepted (a concurrent identical writer)."""
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        key = self.key(path)
        if key is None or Path(path).name in NEVER_STORED:
            return
        self._require_ready()
        content = Path(path).read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        with self.database.cursor() as cursor:
            cursor.execute("SELECT sha256, kind, byte_size FROM stored_artifacts WHERE relpath = %s", (key,))
            row = cursor.fetchone()
        if row is not None:
            if row[0] == digest:
                return
            if kind == "write_once" or row[1] == "write_once":
                logger.error("storage_integrity: stored artifact %s differs from the local file", key)
                raise StorageError("storage_integrity", "a stored file exists with different content: write-once")
        self._check_capacity(len(content) - (0 if row is None else int(row[2])))
        with self.database.cursor() as cursor:
            if row is None:
                cursor.execute("INSERT INTO stored_artifacts (relpath, kind, content, sha256, byte_size) "
                               "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (relpath) DO NOTHING",
                               (key, kind, content, digest, len(content)))
            else:  # a replaceable file (an incomplete OCR record) replaced by a newer run
                cursor.execute("UPDATE stored_artifacts SET content = %s, sha256 = %s, byte_size = %s, "
                               "updated_at = now() WHERE relpath = %s", (content, digest, len(content), key))
        if row is None:  # a concurrent writer may have won the insert: it must have stored the same bytes
            with self.database.cursor() as cursor:
                cursor.execute("SELECT sha256 FROM stored_artifacts WHERE relpath = %s", (key,))
                stored = cursor.fetchone()
            if stored is None or stored[0] != digest:
                raise StorageError("storage_integrity", "a stored file exists with different content: write-once")

    def append(self, path: Path) -> None:
        """Bring the stored copy of an append-only log up to the local file (which only ever grows)."""
        key = self.key(path)
        if key is None:
            return
        self._require_ready()
        content = Path(path).read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        with self.database.cursor() as cursor:
            cursor.execute("SELECT byte_size FROM stored_artifacts WHERE relpath = %s", (key,))
            row = cursor.fetchone()
        self._check_capacity(len(content) - (row[0] if row else 0))
        with self.database.cursor() as cursor:
            cursor.execute(
                "INSERT INTO stored_artifacts (relpath, kind, content, sha256, byte_size) "
                "VALUES (%s, 'append_log', %s, %s, %s) ON CONFLICT (relpath) DO UPDATE SET content = EXCLUDED.content, "
                "sha256 = EXCLUDED.sha256, byte_size = EXCLUDED.byte_size, updated_at = now()",
                (key, content, digest, len(content)))

    def remove(self, path: Path) -> None:
        """Forget a replaceable file (an incomplete OCR record superseded by the complete one)."""
        key = self.key(path)
        if key is None:
            return
        with self.database.cursor() as cursor:
            cursor.execute("DELETE FROM stored_artifacts WHERE relpath = %s AND kind = 'replaceable'", (key,))

    # --- reads ---------------------------------------------------------------------------------------------------

    def _write_local(self, key: str, content: bytes, digest: str) -> None:
        if hashlib.sha256(content).hexdigest() != digest:
            logger.error("storage_integrity: stored artifact %s does not match its sha256", key)
            raise StorageError("storage_integrity", "a stored file does not match its recorded sha256")
        target = self.local(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(content)
        os.replace(temporary, target)

    def fetch(self, path: Path) -> bool:
        """Bring one stored file into the local cache when it is missing there; True when it is now local."""
        if Path(path).exists():
            return True
        key = self.key(path)
        if key is None:
            return False
        with self.database.cursor() as cursor:
            cursor.execute("SELECT content, sha256 FROM stored_artifacts WHERE relpath = %s", (key,))
            row = cursor.fetchone()
        if row is None:
            return False
        self._write_local(key, bytes(row[0]), row[1])
        return True

    def restore(self) -> dict[str, int]:
        """Write every stored file except PDFs into the local cache (startup). Files already local are kept when they
        match, and refused (storage_integrity, logged) when they do not."""
        restored = present = 0
        with self.database.cursor() as cursor:
            cursor.execute("SELECT relpath FROM stored_artifacts ORDER BY relpath")
            keys = [r[0] for r in cursor.fetchall() if not r[0].endswith(LAZY_SUFFIXES)]
        for key in keys:
            target = self.local(key)
            with self.database.cursor() as cursor:
                cursor.execute("SELECT content, sha256, kind FROM stored_artifacts WHERE relpath = %s", (key,))
                content, digest, kind = cursor.fetchone()
            if target.exists():
                local = target.read_bytes()
                if hashlib.sha256(local).hexdigest() == digest:
                    present += 1
                    continue
                if kind == "write_once":
                    logger.error("storage_integrity: local %s differs from its stored write-once copy", key)
                    continue
            self._write_local(key, bytes(content), digest)
            restored += 1
        return {"restored": restored, "already_local": present, "stored_pdfs_fetched_on_read": None}


class RefusingStore:
    """In production without durable storage configured: every file write is refused (storage_unavailable), so
    nothing is accepted onto a disk the next restart wipes. Reads of files already local are unaffected."""

    def __init__(self, reason: str) -> None:
        self.unavailable = reason
        self.roots: dict[str, Path] = {}
        self.max_bytes = 0

    def _refuse(self, *_args, **_kwargs) -> None:
        raise StorageError("storage_unavailable", f"manual files cannot be stored on this server: {self.unavailable}")

    persist = append = _check_capacity = _refuse

    def remove(self, path: Path) -> None:
        return None

    def fetch(self, path: Path) -> bool:
        return False

    def check_ready(self) -> bool:
        return False

    def usage(self) -> int:
        return 0


_ACTIVE: DurableStore | RefusingStore | None = None


def configure(store: DurableStore | RefusingStore | None) -> None:
    global _ACTIVE
    _ACTIVE = store


def active() -> DurableStore | RefusingStore | None:
    return _ACTIVE


def persisted(path: Path, kind: str = "write_once") -> None:
    if _ACTIVE is not None:
        _ACTIVE.persist(path, kind)


def appended(path: Path) -> None:
    if _ACTIVE is not None:
        _ACTIVE.append(path)


def removed(path: Path) -> None:
    if _ACTIVE is not None:
        _ACTIVE.remove(path)


def ensure_local(path: Path) -> bool:
    """True when the file is local (fetching it from the database first when persistence is on)."""
    if Path(path).exists():
        return True
    return _ACTIVE.fetch(path) if _ACTIVE is not None else False


def manual_pdf(storage_path: str | Path, season: int, sha256: str) -> Path:
    """A readable local path for a stored manual PDF: the recorded path when it exists, else the file fetched from the
    database (by its stored name, which depends only on season and sha256, never on where the cache lives)."""
    path = Path(storage_path)
    if path.exists() or _ACTIVE is None:
        return path
    if _ACTIVE.fetch(path):
        return path
    key = f"artifacts/game_manuals/{int(season)}/{sha256}.pdf"
    if "artifacts" in _ACTIVE.roots and isinstance(_ACTIVE, DurableStore):
        target = _ACTIVE.local(key)
        if _ACTIVE.fetch(target):
            return target
    return path


def check_capacity(extra_bytes: int) -> None:
    """Refuse (storage_full) before writing a file that would push the stored files past the limit."""
    if _ACTIVE is not None:
        _ACTIVE._check_capacity(extra_bytes)  # noqa: SLF001


def status() -> dict[str, Any]:
    """What the pages show about where manual files are kept."""
    if _ACTIVE is None:
        return {"persistence": "filesystem", "durable": None}
    if isinstance(_ACTIVE, RefusingStore):
        return {"persistence": "filesystem", "durable": False, "problem": _ACTIVE.unavailable}
    if _ACTIVE.unavailable is not None and not _ACTIVE.check_ready():
        return {"persistence": "database", "durable": False, "problem": "durable storage is not available"}
    try:
        used = _ACTIVE.usage()
    except Exception:  # noqa: BLE001
        return {"persistence": "database", "durable": False, "problem": "durable storage is not available"}
    return {"persistence": "database", "durable": True, "stored_bytes": used, "max_bytes": _ACTIVE.max_bytes}


__all__ = ["DurableStore", "RefusingStore", "StorageError", "active", "appended", "check_capacity", "configure", "ensure_local",
           "manual_pdf", "persisted", "removed", "status"]
