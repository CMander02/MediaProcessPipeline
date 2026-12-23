"""Revisioned archive index and safe non-media synchronization helpers."""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import os
import re
import shutil
import stat
import threading
import zipfile
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile

from app.core.workspace_lifecycle import uses_workspace

from app.core.database import _database_root, _db_lock, _get_conn
from app.core.paths import iter_archive_directories, encode_workspace_paths, decode_workspace_paths
from app.core.settings import get_runtime_settings
from app.services.archiving.archive import get_archive_service

_MEDIA_EXTENSIONS = {
    ".3gp", ".aac", ".aiff", ".avi", ".flac", ".flv", ".m4a", ".m4v",
    ".mkv", ".mov", ".mp3", ".mp4", ".mpeg", ".mpg", ".oga", ".ogg",
    ".opus", ".wav", ".webm", ".wma", ".wmv",
}
_ROOT_TEXT_EXTENSIONS = {".json", ".md", ".srt", ".txt"}
_IMAGE_EXTENSIONS = {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
_ROOT_IMAGE_STEMS = {"cover", "thumbnail"}
_TEXT_DIRECTORIES = {"descriptions"}
_IMAGE_DIRECTORIES = {"images"}
_IGNORED_NAMES = {".lock", "lock", "tmp", "temp"}

MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024
MAX_MEMBER_BYTES = 10 * 1024 * 1024 * 1024
MAX_EXTRACTED_BYTES = 20 * 1024 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 20_000
MAX_COMPRESSION_RATIO = 200
_COMPRESSION_RATIO_ALLOWANCE = 10 * 1024 * 1024
_MAX_STRUCTURED_JSON_BYTES = 16 * 1024 * 1024
_BOUNDED_JSON_FILENAMES = {"metadata.json", "analysis.json"}
_SKIP_ARCHIVE_SUFFIXES = {".part", ".tmp", ".zip"}
_WINDOWS_RESERVED = re.compile(
    r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?$", re.IGNORECASE
)


@dataclass(frozen=True)
class SyncFile:
    relative_path: str
    size: int
    mime: str
    sha256: str
    mtime_ns: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "relative_path": self.relative_path,
            "size": self.size,
            "mime": self.mime,
            "sha256": self.sha256,
        }


class ArchiveSyncService:
    """Build and persist a server-owned, monotonically revisioned archive view."""

    def __init__(self) -> None:
        self.instance_id = str(uuid4())
        self._reconcile_lock = threading.Lock()
        self._dirty_lock = threading.Lock()
        self._dirty_paths: set[tuple[str, str]] = set()
        self._indexing = False

    def mark_changed(self, archive_dir: Path | str) -> None:
        """Collect artifact changes for the incremental archive index."""
        from app.core.paths import archive_directory
        try:
            directory = archive_directory(archive_dir, get_runtime_settings().data_root)
        except ValueError:
            return
        root = str(Path(get_runtime_settings().data_root).resolve())
        with self._dirty_lock:
            self._dirty_paths.add((root, str(directory)))

    def _take_pending(self) -> list[str]:
        root = str(Path(get_runtime_settings().data_root).resolve())
        with self._dirty_lock:
            pending = {entry for entry in self._dirty_paths if entry[0] == root}
            self._dirty_paths.difference_update(pending)
        return [path for _, path in sorted(pending)]

    @uses_workspace
    def flush_changes(self) -> int:
        """Publish only archive paths changed through application writes."""
        root = str(Path(get_runtime_settings().data_root).resolve())
        with self._dirty_lock:
            pending_here = any(entry[0] == root for entry in self._dirty_paths)
        if not pending_here:
            return self.current_revision()
        with self._reconcile_lock:
            pending = self._take_pending()
            for index, path in enumerate(pending):
                try:
                    self._index_directory(Path(path))
                except Exception:
                    for remaining in pending[index:]:
                        self.mark_changed(remaining)
                    raise
        return self.current_revision()

    def _index_directory(self, archive_dir: Path, task_map=None) -> str | None:
        from app.core.database import get_task_store

        service = get_archive_service()
        if task_map is None:
            owner = get_task_store().find_task_by_output_dir(archive_dir)
            task_map = {service._path_key(archive_dir): {
                "id": str(owner.id), "created_at": owner.created_at.isoformat(),
                "status": owner.status, "error": owner.error,
            }} if owner else {}
        item = service._archive_item(archive_dir, task_map, lite=True)
        if item is None:
            root = _database_root()
            rows = _get_conn().execute(
                "SELECT archive_id FROM archive_sync_index WHERE archive_path IN (?,?) AND deleted=0",
                (str(archive_dir), archive_dir.relative_to(root).as_posix()),
            ).fetchall()
            for row in rows:
                self._record_delete(str(row["archive_id"]))
            return None
        archive_id = self._ensure_archive_id(archive_dir, item.get("task_id"))
        # Metadata edits retain the creation time first observed for standalone archives.
        if service._path_key(archive_dir) not in task_map:
            previous = _get_conn().execute(
                "SELECT snapshot FROM archive_sync_index WHERE archive_id=?", (archive_id,)
            ).fetchone()
            if previous:
                snapshot = json.loads(previous["snapshot"])
                item["created_at"] = snapshot["created_at"]
                item["date"] = snapshot["date"]
        # _ensure_archive_id may have just added the ID to metadata.
        item["metadata"]["archive_id"] = archive_id
        self._upsert_if_changed(archive_id, archive_dir, self._file_state(archive_dir), item)
        return archive_id

    @uses_workspace
    def reconcile(self) -> int:
        """Index current archives and create tombstones for removed archives."""
        with self._reconcile_lock:
            self._indexing = True
            try:
                self._take_pending()
                return self._reconcile()
            finally:
                self._indexing = False

    def _reconcile(self) -> int:
        data_root = Path(get_runtime_settings().data_root).resolve()
        data_root.mkdir(parents=True, exist_ok=True)
        archive_service = get_archive_service()
        task_map = archive_service._archive_task_map()
        current_ids: set[str] = set()

        for archive_dir in sorted(iter_archive_directories(data_root), key=lambda item: item.name.casefold()):
            archive_id = self._index_directory(archive_dir, task_map)
            if archive_id:
                current_ids.add(archive_id)

        conn = _get_conn()
        active_rows = conn.execute(
            "SELECT archive_id FROM archive_sync_index WHERE deleted = 0"
        ).fetchall()
        for row in active_rows:
            archive_id = str(row["archive_id"])
            if archive_id not in current_ids:
                self._record_delete(archive_id)
        with _db_lock, conn:
            conn.execute("UPDATE archive_sync_meta SET last_reconciled_at=? WHERE id=1",
                         (datetime.now().astimezone().isoformat(),))
        return self.current_revision()

    @uses_workspace
    def index_status(self) -> dict:
        row = _get_conn().execute(
            "SELECT current_revision,last_reconciled_at FROM archive_sync_meta WHERE id=1"
        ).fetchone()
        return {"workspace_id": str(_database_root()),
                "instance_id": self.instance_id,
                "revision": row["current_revision"], "last_reconciled_at": row["last_reconciled_at"],
                "indexing": self._indexing}

    @uses_workspace
    def list_page(self, *, page=1, page_size=28, search="", media="all", source="all",
                  sort="processed_desc", status="all", duplicates=False, folder_id=None, unclassified=False, offset=None,
                  include_folders=False) -> dict:
        from app.core.archive_index import query_library

        self.flush_changes()
        with _db_lock:
            result = query_library(_get_conn(), page=page, page_size=page_size, search=search,
                                   media=media, source=source, sort=sort, status=status,
                                   duplicates=duplicates, folder_id=folder_id, unclassified=unclassified, offset=offset,
                                   include_folders=include_folders)
        root = _database_root()
        archives = []
        for row in result["rows"]:
            item = self.decode_snapshot(json.loads(row["snapshot"]), root)
            item['content_key'] = result['content_keys'][row['archive_id']]
            item['folder_id'] = result['folder_map'].get(item['content_key'])
            item['last_processed_at'] = result['processed_at'][row['archive_id']]
            attempts = result["attempts"].get(row["archive_id"])
            if attempts and not result["duplicates"]:
                item["attempts"] = attempts
            if duplicate_count := result["duplicate_counts"].get(row["archive_id"]):
                item["duplicate_count"] = duplicate_count
            archives.append(item)
        return {"archives": archives, "total": result["total"], "page": result["page"],
                "page_size": page_size, "facets": result["facets"],
                "archive_total": result['archive_total'], "folders": result['folders'], "entries": result['entries'],
                'library_revision': result['library_revision'], **self.index_status()}

    def _snapshots(self, archive_ids) -> list[dict]:
        rows = _get_conn().execute(
            "SELECT snapshot FROM archive_sync_index WHERE deleted=0 "
            "AND archive_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(archive_ids)),),
        ).fetchall()
        root = Path(get_runtime_settings().data_root).resolve()
        return [self.decode_snapshot(json.loads(row["snapshot"]), root) for row in rows]

    @uses_workspace
    def duplicate_cleanup_candidates(self) -> list[dict]:
        """Failed copies of sources that also have a finished archive."""
        from app.core.archive_index import duplicate_cleanup_ids

        self.flush_changes()
        return [{"path": item["path"], "title": item["title"]}
                for item in self._snapshots(duplicate_cleanup_ids(_get_conn()))]

    @uses_workspace
    def lookup_sources(self, sources: list[str]) -> dict[str, list[dict]]:
        """Archives already made from each link, for duplicate warnings before queueing."""
        from app.core.archive_index import archives_for_sources

        self.flush_changes()
        matches = archives_for_sources(_get_conn(), sources)
        items = {item.get("archive_id"): item for item in self._snapshots(
            {archive_id for ids in matches.values() for archive_id in ids})}
        return {
            source: [
                {"path": item["path"], "title": item["title"], "task_id": item.get("task_id"),
                 "created_at": item.get("created_at"),
                 "status": (item.get("metadata") or {}).get("status"),
                 "processing": bool(item.get("processing"))}
                for item in (items.get(archive_id) for archive_id in ids) if item
            ]
            for source, ids in matches.items()
        }

    @uses_workspace
    def list_all(self) -> list[dict]:
        self.flush_changes()
        rows = _get_conn().execute(
            "SELECT snapshot FROM archive_sync_index WHERE deleted=0 ORDER BY created_at DESC, archive_id ASC"
        ).fetchall()
        root = Path(get_runtime_settings().data_root).resolve()
        return [self.decode_snapshot(json.loads(row["snapshot"]), root) for row in rows]

    @uses_workspace
    def current_revision(self) -> int:
        row = _get_conn().execute(
            "SELECT current_revision FROM archive_sync_meta WHERE id = 1"
        ).fetchone()
        return int(row["current_revision"]) if row else 0

    @uses_workspace
    def changes(
        self, cursor: int, limit: int, compact: bool = False, recent: int = 0,
    ) -> dict[str, Any]:
        from app.core.library import revision
        self.flush_changes()
        conn = _get_conn()
        # A device needs only the current state of each changed archive, including tombstones.
        query = """
            SELECT revision, archive_id, operation, snapshot, changed_at
            FROM archive_sync_changes WHERE revision > ?
        """
        if compact:
            query += """ AND EXISTS (
                SELECT 1 FROM archive_sync_index i
                WHERE i.archive_id = archive_sync_changes.archive_id
                  AND i.revision = archive_sync_changes.revision
            )"""
        rows = conn.execute(
            query + " ORDER BY revision ASC LIMIT ?", (cursor, limit + 1)
        ).fetchall()
        has_more = len(rows) > limit
        page = rows[:limit]
        changes: list[dict[str, Any]] = []
        root = Path(get_runtime_settings().data_root).resolve()
        for row in page:
            change: dict[str, Any] = {
                "revision": int(row["revision"]),
                "archive_id": str(row["archive_id"]),
                "operation": str(row["operation"]),
                "changed_at": str(row["changed_at"]),
            }
            if row["snapshot"]:
                change["archive"] = self.decode_snapshot(json.loads(row["snapshot"]), root)
            changes.append(change)
        next_cursor = int(page[-1]["revision"]) if page else cursor
        # These snapshots have no effect on the ordered cursor. The client can retry
        # an interrupted text preview without losing the full file sync.
        previews = []
        if recent:
            for row in conn.execute(
                """SELECT snapshot FROM archive_sync_index WHERE deleted=0 AND revision > ?
                   ORDER BY created_at DESC, revision DESC LIMIT ?""", (cursor, recent),
            ):
                previews.append(self.decode_snapshot(json.loads(row["snapshot"]), root))
        return {
            **({"recent": previews} if recent else {}),
            "workspace_id": str(Path(get_runtime_settings().data_root).resolve()),
            "changes": changes,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "server_revision": self.current_revision(),
            'library_revision': revision(conn),
        }

    @uses_workspace
    def manifest(self, archive_id: str) -> dict[str, Any] | None:
        record = self._active_record(archive_id)
        if not record:
            return None
        archive_dir = Path(record["archive_path"])
        with self._reconcile_lock:
            self._index_directory(archive_dir)
        record = self._active_record(archive_id)
        if not record:
            return None
        files = [entry.as_dict() for entry in self._iter_sync_files(archive_dir, with_hash=True)]
        return {
            "workspace_id": str(Path(get_runtime_settings().data_root).resolve()),
            "archive_id": archive_id,
            "revision": int(record["revision"]),
            "files": files,
            "total_size": sum(int(entry["size"]) for entry in files),
        }

    @uses_workspace
    def resolve_declared_file(
        self,
        archive_id: str,
        relative_path: str,
    ) -> tuple[Path, SyncFile] | None:
        record = self._active_record(archive_id)
        if not record:
            return None
        normalized = self._normalize_relative_path(relative_path)
        if normalized is None:
            return None
        archive_dir = Path(record["archive_path"]).resolve()
        target = (archive_dir / Path(*PurePosixPath(normalized).parts)).resolve()
        try:
            target.relative_to(archive_dir)
        except ValueError:
            return None
        if not target.is_file() or target.is_symlink():
            return None
        allowed = {
            entry.relative_path: entry
            for entry in self._iter_sync_files(archive_dir, with_hash=True)
        }
        entry = allowed.get(normalized)
        return (target, entry) if entry else None

    @uses_workspace
    def rebuild(self) -> dict[str, int]:
        """Re-index current archives while preserving monotonic revision history."""
        conn = _get_conn()
        with _db_lock, conn:
            conn.execute("UPDATE archive_sync_index SET file_state='' WHERE deleted=0")
        revision = self.reconcile()
        count = conn.execute(
            "SELECT COUNT(*) FROM archive_sync_index WHERE deleted = 0"
        ).fetchone()[0]
        return {"archives": int(count), "revision": revision}

    def _ensure_archive_id(self, archive_dir: Path, task_id: object) -> str:
        metadata_path = archive_dir / "metadata.json"
        metadata: dict[str, Any] = {}
        if metadata_path.is_file():
            try:
                content = metadata_path.read_bytes()
            except OSError:
                content = b""
            for encoding in ("utf-8-sig", "gb18030"):
                try:
                    loaded = json.loads(content.decode(encoding))
                    if isinstance(loaded, dict):
                        metadata = loaded
                    break
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue

        candidates = (metadata.get("archive_id"), task_id, metadata.get("task_id"))
        archive_id: str | None = None
        for candidate in candidates:
            try:
                archive_id = str(UUID(str(candidate)))
                break
            except (TypeError, ValueError, AttributeError):
                continue
        if archive_id is None:
            archive_id = str(uuid4())

        existing = _get_conn().execute(
            "SELECT archive_path FROM archive_sync_index WHERE archive_id = ? AND deleted = 0",
            (archive_id,),
        ).fetchone()
        if existing:
            existing_path = _database_root() / existing["archive_path"]
            if (
                existing_path != archive_dir
                and existing_path.exists()
                and existing_path.resolve() != archive_dir.resolve()
            ):
                archive_id = str(uuid4())

        if metadata.get("archive_id") != archive_id:
            metadata["archive_id"] = archive_id
            from app.core.artifacts import get_artifact_store
            from app.core.database import get_task_store
            owner = get_task_store().find_task_by_output_dir(archive_dir)
            get_artifact_store().write(owner.id if owner else None, archive_dir, "metadata.json",
                                       json.dumps(metadata, indent=2, ensure_ascii=False), notify_index=False)
        return archive_id

    def _upsert_if_changed(
        self,
        archive_id: str,
        archive_dir: Path,
        file_state: str,
        item: dict[str, Any],
        *,
        transaction=None,
    ) -> None:
        conn = transaction if transaction is not None else _get_conn()
        row = conn.execute(
            "SELECT archive_path, revision, file_state, snapshot, deleted "
            "FROM archive_sync_index WHERE archive_id = ?",
            (archive_id,),
        ).fetchone()
        root = _database_root()
        resolved_dir = archive_dir.resolve()
        archive_path = resolved_dir.relative_to(root).as_posix()
        snapshot = dict(item)
        snapshot["archive_id"] = archive_id
        encoded, fields = encode_workspace_paths(snapshot, root)
        encoded["_path_fields"] = fields
        previous = json.loads(row["snapshot"]) if row else {}
        previous.pop("revision", None)
        if (
            row
            and not int(row["deleted"])
            and str(row["file_state"]) == file_state
            and previous == encoded
            and (
                row["archive_path"] == archive_path
                or (root / row["archive_path"]).resolve() == resolved_dir
            )
        ):
            return

        now = datetime.now().astimezone().isoformat()
        with (nullcontext() if transaction is not None else _db_lock), (nullcontext() if transaction is not None else conn):
            revision = self._next_revision_locked(conn)
            encoded["revision"] = revision
            snapshot_json = json.dumps(encoded, ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO archive_sync_index
                    (archive_id, archive_path, revision, fingerprint, file_state, snapshot, deleted, updated_at)
                VALUES (?, ?, ?, '', ?, ?, 0, ?)
                ON CONFLICT(archive_id) DO UPDATE SET
                    archive_path = excluded.archive_path,
                    revision = excluded.revision,
                    fingerprint = '',
                    file_state = excluded.file_state,
                    snapshot = excluded.snapshot,
                    deleted = 0,
                    updated_at = excluded.updated_at
                """,
                (archive_id, archive_path, revision, file_state, snapshot_json, now),
            )
            from app.core.archive_index import index_fields
            query_fields = index_fields(item)
            conn.execute(
                "UPDATE archive_sync_index SET " + ",".join(f"{key}=?" for key in query_fields)
                + " WHERE archive_id=?", (*query_fields.values(), archive_id),
            )
            conn.execute(
                """
                INSERT INTO archive_sync_changes
                    (revision, archive_id, operation, snapshot, changed_at)
                VALUES (?, ?, 'upsert', ?, ?)
                """,
                (revision, archive_id, snapshot_json, now),
            )
            if transaction is None:
                conn.commit()

    def _record_delete(self, archive_id: str) -> None:
        conn = _get_conn()
        row = conn.execute(
            "SELECT deleted FROM archive_sync_index WHERE archive_id = ?",
            (archive_id,),
        ).fetchone()
        if not row or int(row["deleted"]):
            return
        now = datetime.now().astimezone().isoformat()
        with _db_lock, conn:
            revision = self._next_revision_locked(conn)
            conn.execute(
                """
                UPDATE archive_sync_index
                SET revision = ?, deleted = 1, updated_at = ?
                WHERE archive_id = ?
                """,
                (revision, now, archive_id),
            )
            conn.execute(
                """
                INSERT INTO archive_sync_changes
                    (revision, archive_id, operation, snapshot, changed_at)
                VALUES (?, ?, 'delete', NULL, ?)
                """,
                (revision, archive_id, now),
            )
            conn.commit()

    @staticmethod
    def _next_revision_locked(conn) -> int:
        row = conn.execute(
            "SELECT current_revision FROM archive_sync_meta WHERE id = 1"
        ).fetchone()
        revision = int(row["current_revision"]) + 1
        conn.execute(
            "UPDATE archive_sync_meta SET current_revision = ? WHERE id = 1",
            (revision,),
        )
        return revision

    @staticmethod
    def decode_snapshot(snapshot: dict, root: Path | None = None) -> dict:
        fields = snapshot.pop("_path_fields", [])
        return decode_workspace_paths(snapshot, fields, root or Path(get_runtime_settings().data_root).resolve())

    @staticmethod
    def _active_record(archive_id: str):
        try:
            normalized_id = str(UUID(archive_id))
        except ValueError:
            return None
        row = _get_conn().execute(
            """
            SELECT archive_id, archive_path, revision, snapshot
            FROM archive_sync_index
            WHERE archive_id = ? AND deleted = 0
            """,
            (normalized_id,),
        ).fetchone()
        if row is None:
            return None
        record = dict(row)
        record["archive_path"] = str(Path(get_runtime_settings().data_root).resolve() / record["archive_path"])
        return record


    def _file_state(self, archive_dir: Path) -> str:
        files = [
            [entry.relative_path, entry.size, entry.mtime_ns]
            for entry in self._iter_sync_files(archive_dir, with_hash=False)
        ]
        return json.dumps(files, ensure_ascii=False, separators=(",", ":"))

    def _iter_sync_files(self, archive_dir: Path, *, with_hash: bool) -> Iterable[SyncFile]:
        root = archive_dir.resolve()
        for path in sorted(root.rglob("*"), key=lambda path: path.as_posix().casefold()):
            relative = path.relative_to(root)
            if not self._is_allowed(relative):
                continue
            try:
                # A single non-following stat rejects links and directories and
                # supplies both fields needed by the startup index.
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                resolved = path.resolve()
                resolved.relative_to(root)
            except (ValueError, FileNotFoundError, NotADirectoryError):
                continue
            relative_posix = relative.as_posix()
            sha256 = self._sha256(resolved) if with_hash else ""
            mime = mimetypes.guess_type(relative_posix)[0] or "application/octet-stream"
            if with_hash:
                info = resolved.stat()
            yield SyncFile(relative_posix, info.st_size, mime, sha256, info.st_mtime_ns)

    @staticmethod
    def _is_allowed(relative: Path) -> bool:
        parts = relative.parts
        if not parts or any(part.startswith(".") for part in parts):
            return False
        if any(part.casefold() in _IGNORED_NAMES for part in parts):
            return False
        suffix = relative.suffix.casefold()
        if suffix in _MEDIA_EXTENSIONS:
            return False
        if len(parts) == 1:
            if suffix in _ROOT_TEXT_EXTENSIONS:
                return True
            return suffix in _IMAGE_EXTENSIONS and relative.stem.casefold() in _ROOT_IMAGE_STEMS
        parent = parts[0].casefold()
        if parent in _IMAGE_DIRECTORIES:
            return suffix in _IMAGE_EXTENSIONS
        if parent in _TEXT_DIRECTORIES:
            return suffix in _ROOT_TEXT_EXTENSIONS
        return False

    @staticmethod
    def _normalize_relative_path(relative_path: str) -> str | None:
        raw = relative_path.replace("\\", "/")
        pure = PurePosixPath(raw)
        if not raw or pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
            return None
        return pure.as_posix()

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()


_sync_service: ArchiveSyncService | None = None


def get_archive_sync_service() -> ArchiveSyncService:
    global _sync_service
    if _sync_service is None:
        _sync_service = ArchiveSyncService()
    return _sync_service


async def stream_upload_to_path(
    upload: UploadFile,
    destination: Path,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> tuple[int, str]:
    """Stream an uploaded ZIP to disk with a hard size limit and checksum."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    digest = hashlib.sha256()
    try:
        with destination.open("wb") as output:
            while chunk := await upload.read(8 * 1024 * 1024):
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(413, "Archive upload exceeds the 10 GB limit")
                digest.update(chunk)
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    return written, digest.hexdigest()


def _safe_member_path(raw_name: str) -> PurePosixPath:
    normalized = raw_name.replace("\\", "/")
    if (
        not normalized
        or normalized.startswith("/")
        or re.match(r"^[A-Za-z]:", normalized)
        or "\x00" in normalized
        or any(ord(char) < 32 for char in normalized)
    ):
        raise ValueError(f"unsafe archive member path: {raw_name!r}")
    path = PurePosixPath(normalized)
    if not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"unsafe archive member path: {raw_name!r}")
    for part in path.parts:
        if ":" in part or part.endswith((" ", ".")) or _WINDOWS_RESERVED.match(part):
            raise ValueError(f"unsafe archive member path: {raw_name!r}")
    return path


def _zip_member_is_symlink(info: zipfile.ZipInfo) -> bool:
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_IFMT(unix_mode) == stat.S_IFLNK


def safe_extract_zip(zip_path: Path, extraction_dir: Path) -> Path:
    """Validate and extract a portable archive without path traversal."""
    extraction_dir.mkdir(parents=True, exist_ok=False)
    extracted_total = 0
    seen: set[str] = set()
    try:
        with zipfile.ZipFile(zip_path, "r") as archive:
            infos = archive.infolist()
            if not infos or len(infos) > MAX_ARCHIVE_MEMBERS:
                raise ValueError("archive has an invalid number of members")
            validated: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
            for info in infos:
                member_path = _safe_member_path(info.filename)
                collision_key = member_path.as_posix().casefold()
                if collision_key in seen:
                    raise ValueError(f"duplicate archive member: {info.filename!r}")
                seen.add(collision_key)
                if info.flag_bits & 0x1:
                    raise ValueError("encrypted ZIP members are unsupported")
                if _zip_member_is_symlink(info):
                    raise ValueError(f"symbolic links are unsupported: {info.filename!r}")
                if info.file_size < 0 or info.file_size > MAX_MEMBER_BYTES:
                    raise ValueError(f"archive member is too large: {info.filename!r}")
                if (
                    member_path.name.casefold() in _BOUNDED_JSON_FILENAMES
                    and info.file_size > _MAX_STRUCTURED_JSON_BYTES
                ):
                    raise ValueError(f"structured JSON member is too large: {info.filename!r}")
                extracted_total += info.file_size
                if extracted_total > MAX_EXTRACTED_BYTES:
                    raise ValueError("archive expands beyond the 20 GB limit")
                if (
                    not info.is_dir()
                    and info.file_size > _COMPRESSION_RATIO_ALLOWANCE
                    and info.file_size
                    > info.compress_size * MAX_COMPRESSION_RATIO + _COMPRESSION_RATIO_ALLOWANCE
                ):
                    raise ValueError(f"suspicious ZIP compression ratio: {info.filename!r}")
                validated.append((info, member_path))

            root = extraction_dir.resolve()
            actual_total = 0
            for info, member_path in validated:
                target = (root / Path(*member_path.parts)).resolve()
                target.relative_to(root)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                member_written = 0
                with archive.open(info, "r") as source, target.open("xb") as output:
                    while chunk := source.read(1024 * 1024):
                        member_written += len(chunk)
                        actual_total += len(chunk)
                        if member_written > info.file_size or actual_total > MAX_EXTRACTED_BYTES:
                            raise ValueError("archive expanded beyond its declared size")
                        output.write(chunk)
                if member_written != info.file_size:
                    raise ValueError(f"archive member size mismatch: {info.filename!r}")

        if (extraction_dir / "metadata.json").is_file():
            return extraction_dir
        children = list(extraction_dir.iterdir())
        if (
            len(children) == 1
            and children[0].is_dir()
            and (children[0] / "metadata.json").is_file()
        ):
            return children[0]
        raise ValueError("archive must contain metadata.json at its root")
    except Exception:
        shutil.rmtree(extraction_dir, ignore_errors=True)
        raise


@dataclass
class ArchivePublication:
    """Keep the whole previous directory until the SQLite import commits."""

    target: Path
    journal_dir: Path
    had_existing: bool

    @property
    def backup(self) -> Path:
        return self.journal_dir / "previous"

    def rollback(self) -> None:
        if self.backup.exists():
            if self.target.exists():
                shutil.rmtree(self.target)
            os.replace(self.backup, self.target)
        elif not self.had_existing and self.target.exists():
            shutil.rmtree(self.target)
        shutil.rmtree(self.journal_dir)

    def finish(self) -> None:
        # A cleanup failure after commit must not report a failed import. The
        # journal survives and startup retries this idempotent cleanup.
        try:
            if self.backup.exists():
                shutil.rmtree(self.backup)
            (self.journal_dir / "journal.json").unlink(missing_ok=True)
            self.journal_dir.rmdir()
        except OSError:
            logging.getLogger(__name__).warning(
                "Committed import backup cleanup deferred: %s", self.journal_dir,
                exc_info=True,
            )


def publish_archive(
    extracted_root: Path, destination: Path, data_root: Path, *, task_id, import_id: str,
) -> ArchivePublication:
    """Swap directories with a durable recovery record; caller commits or rolls back."""
    from app.core.atomic_file import atomic_write_text
    from app.core.paths import archive_directory, get_workspace_paths

    root = data_root.resolve()
    target = archive_directory(destination, root)
    journal_dir = get_workspace_paths(root).backups / "sync-imports" / str(UUID(import_id))
    journal_dir.mkdir(parents=True, exist_ok=False)
    publication = ArchivePublication(target, journal_dir, target.exists())
    atomic_write_text(journal_dir / "journal.json", json.dumps({
        "task_id": str(task_id), "import_id": import_id,
        "destination": target.relative_to(root).as_posix(),
        "had_existing": publication.had_existing,
    }))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if publication.had_existing:
            os.replace(target, publication.backup)
        os.replace(extracted_root, target)
    except BaseException:
        publication.rollback()
        raise
    return publication


def recover_archive_imports(data_root: Path | str) -> None:
    """Recover interrupted imports before indexing or starting queue workers.

    SQLite commits task, mirrors, event and index together. Its import_id is the
    commit marker; uncommitted file swaps restore the complete old directory.
    The caller owns workspace access: startup uses run_in_thread, while a
    library switch already holds workspace_change's exclusive reservation.
    This covers process termination, not filesystem corruption or power-loss
    durability beyond the host filesystem's rename and SQLite guarantees.
    """
    from app.core.database import get_task_store
    from app.core.paths import archive_directory, get_workspace_paths, managed_child

    root = Path(data_root).resolve()
    journal_root = get_workspace_paths(root).backups / "sync-imports"
    if not journal_root.exists():
        return
    for journal in sorted(journal_root.glob("*/journal.json")):
        managed_child(journal, root)
        record = json.loads(journal.read_text(encoding="utf-8"))
        if str(UUID(record["import_id"])) != journal.parent.name:
            raise ValueError(f"Invalid import journal: {journal}")
        target = archive_directory(root / record["destination"], root)
        publication = ArchivePublication(target, journal.parent, record["had_existing"])
        task = get_task_store().get(UUID(record["task_id"]))
        synced = (task.result or {}).get("remote_sync", {}) if task else {}
        if synced.get("import_id") == record["import_id"]:
            publication.finish()
        else:
            publication.rollback()


def archive_file_manifest(archive_dir: Path) -> dict[str, str]:
    """Map portable relative file names to published absolute paths."""
    return {
        path.relative_to(archive_dir).as_posix(): str(path.resolve())
        for path in sorted(archive_dir.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }


def is_archive_media_file(path: str | Path) -> bool:
    return Path(path).suffix.casefold() in _MEDIA_EXTENSIONS


def build_archive_zip(
    archive_dir: Path,
    destination: Path,
    *,
    include_media: bool = False,
) -> dict[str, Any]:
    """Create a portable archive ZIP and embed a checksum manifest."""
    archive_root = archive_dir.resolve()
    if not (archive_root / "metadata.json").is_file():
        raise ValueError("archive directory is missing metadata.json")
    candidates: list[tuple[Path, str]] = []
    for path in sorted(archive_root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"archive contains a symbolic link: {path}")
        if not path.is_file():
            continue
        relative = _safe_member_path(path.relative_to(archive_root).as_posix()).as_posix()
        if relative == "_sync_manifest.json" or path.suffix.casefold() in _SKIP_ARCHIVE_SUFFIXES:
            continue
        if not include_media and is_archive_media_file(path):
            continue
        candidates.append((path, relative))
    if len(candidates) + 1 > MAX_ARCHIVE_MEMBERS:
        raise ValueError("archive has too many files")

    destination.parent.mkdir(parents=True, exist_ok=True)
    manifest_files: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(
            destination,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
            allowZip64=True,
        ) as archive:
            for source_path, relative in candidates:
                digest = hashlib.sha256()
                size = 0
                with source_path.open("rb") as source, archive.open(
                    relative, "w", force_zip64=True
                ) as output:
                    while chunk := source.read(1024 * 1024):
                        size += len(chunk)
                        if size > MAX_MEMBER_BYTES:
                            raise ValueError(f"archive member is too large: {relative}")
                        digest.update(chunk)
                        output.write(chunk)
                manifest_files.append(
                    {"path": relative, "size": size, "sha256": digest.hexdigest()}
                )
            manifest = {
                "version": 1,
                "include_media": include_media,
                "files": manifest_files,
            }
            archive.writestr(
                "_sync_manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
            )
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return {
        "include_media": include_media,
        "file_count": len(manifest_files),
        "files": manifest_files,
    }
