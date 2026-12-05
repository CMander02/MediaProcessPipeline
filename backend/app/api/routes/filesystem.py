"""Filesystem browsing routes for file/folder selection."""

import asyncio
import logging
import mimetypes
import os
import subprocess
import sys
from email.utils import formatdate, parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from app.core.security import require_filesystem_access
from app.core.artifacts import ArtifactMirrorError, TEXT_SUFFIXES, get_artifact_store
from app.core.atomic_file import atomic_write_text
from app.core.paths import managed_child, task_output_paths
from app.core.database import get_task_store
from app.core.settings import get_runtime_settings
from app.core.workspace_lifecycle import run_in_thread

router = APIRouter(prefix="/filesystem", tags=["filesystem"])


class WriteFileRequest(BaseModel):
    path: str
    content: str
    task_id: UUID | None = None
    expected_content: str | None = None


class OpenFolderRequest(BaseModel):
    path: str


@router.get("/browse")
async def browse_directory(
    request: Request,
    path: str = Query(".", description="Directory path to browse"),
    mode: Literal["file", "directory", "all"] = Query("all", description="Filter mode"),
):
    """
    Browse filesystem directory.

    Returns list of files and directories in the specified path.
    NOTE: This endpoint intentionally allows browsing outside data_root —
    it powers the file picker for importing local media. Access control
    is provided by the API auth layer (see main.py middleware).
    """
    require_filesystem_access(request, get_runtime_settings())
    try:
        dir_path = Path(path).expanduser().resolve()

        if not dir_path.exists():
            return {
                "success": False,
                "error": f"Path does not exist: {path}",
                "path": str(dir_path),
                "items": [],
            }

        if not dir_path.is_dir():
            # If it's a file, return parent directory
            dir_path = dir_path.parent

        items = []
        try:
            for entry in sorted(dir_path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                try:
                    is_dir = entry.is_dir()

                    # Filter based on mode
                    if mode == "file" and is_dir:
                        continue
                    if mode == "directory" and not is_dir:
                        continue

                    # Skip hidden files on Unix
                    if entry.name.startswith('.') and os.name != 'nt':
                        continue

                    items.append({
                        "name": entry.name,
                        "path": str(entry),
                        "is_dir": is_dir,
                        "size": entry.stat().st_size if not is_dir else None,
                    })
                except (PermissionError, OSError):
                    continue
        except PermissionError:
            return {
                "success": False,
                "error": "Permission denied",
                "path": str(dir_path),
                "items": [],
            }

        # Add parent directory entry
        parent = dir_path.parent
        if parent != dir_path:  # Not at root
            items.insert(0, {
                "name": "..",
                "path": str(parent),
                "is_dir": True,
                "size": None,
            })

        return {
            "success": True,
            "path": str(dir_path),
            "items": items,
        }

    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"browse_directory error: {e}")
        return {
            "success": False,
            "error": "Failed to browse directory",
            "path": path,
            "items": [],
        }


@router.post("/open-folder")
async def open_folder(req: OpenFolderRequest, request: Request):
    """Open a local folder in the system file manager."""
    require_filesystem_access(request, get_runtime_settings())
    try:
        target = Path(req.path).expanduser().resolve()
        data_root = Path(get_runtime_settings().data_root).resolve()
        try:
            target.relative_to(data_root)
        except ValueError:
            raise HTTPException(403, "Access denied: path outside data directory")

        if not target.exists():
            raise HTTPException(404, "Path not found")

        folder = target if target.is_dir() else target.parent
        if os.name == "nt":
            subprocess.Popen(["explorer.exe", str(folder)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
        return {"success": True, "path": str(folder)}
    except HTTPException:
        raise
    except Exception as e:
        logging.getLogger(__name__).warning(f"open_folder error: {e}")
        raise HTTPException(500, "Failed to open folder") from e


def _artifact_owner(file_path: Path, task_id: UUID | None = None):
    store = get_task_store()
    data_root = Path(get_runtime_settings().data_root).resolve()
    if task_id is not None:
        task = store.get(task_id)
        if task is None:
            raise ValueError("Task not found")
        for output_dir in task_output_paths(task):
            if output_dir in file_path.parents:
                return task.id, output_dir, file_path.relative_to(output_dir).as_posix()
        raise ValueError("File does not belong to this task")
    for parent in file_path.parents:
        if parent == data_root:
            break
        task = store.find_task_by_output_dir(parent)
        if task:
            return task.id, parent, file_path.relative_to(parent).as_posix()
    return None, file_path.parent, file_path.name


@router.get("/read")
async def read_file(path: str = Query(...), task_id: UUID | None = None):
    """Read the primary file, falling back to its SQLite copy when missing."""
    try:
        file_path = managed_child(path, get_runtime_settings().data_root)
        if file_path.suffix.lower() in TEXT_SUFFIXES:
            owner, directory, filename = _artifact_owner(file_path, task_id)
            return {"success": True, **get_artifact_store().read(owner, directory, filename)}
        return {"success": True, "content": file_path.read_text(encoding="utf-8"),
                "path": str(file_path), "source": "file"}
    except (OSError, ValueError, UnicodeError) as exc:
        return {"success": False, "error": str(exc)}


@router.post("/write")
async def write_file(req: WriteFileRequest):
    """Save the file atomically and report the state of its SQLite copy."""
    try:
        file_path = managed_child(req.path, get_runtime_settings().data_root)
        owner = None
        if file_path.suffix.lower() in TEXT_SUFFIXES:
            owner, directory, filename = _artifact_owner(file_path, req.task_id)
            get_artifact_store().write(owner, directory, filename, req.content, expected_content=req.expected_content)
        else:
            atomic_write_text(file_path, req.content)
        return {"success": True, "path": str(file_path), "file_saved": True,
                "mirror_saved": owner is not None}
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ArtifactMirrorError as exc:
        return {"success": False, "error": str(exc), "path": str(exc.path),
                "file_saved": True, "mirror_saved": False, "repair_needed": True}
    except (OSError, ValueError, UnicodeError) as exc:
        return {"success": False, "error": str(exc), "file_saved": False}


class RepairArtifactsRequest(BaseModel):
    task_id: UUID
    filename: str | None = None
    action: Literal["mirror", "restore-file"] = "mirror"


def _task_artifact_directory(task_id: UUID) -> Path:
    task = get_task_store().get(task_id)
    if task is None:
        raise HTTPException(404, "Task not found")
    directories = task_output_paths(task)
    if not directories:
        raise HTTPException(404, "Task has no output directory")
    return managed_child(directories[-1], get_runtime_settings().data_root)


@router.get("/artifacts/status")
async def artifact_status(task_id: UUID):
    directory = _task_artifact_directory(task_id)
    return {"task_id": str(task_id), "artifacts": get_artifact_store().inspect(task_id, directory)}


@router.post("/artifacts/repair")
async def repair_artifacts(req: RepairArtifactsRequest):
    directory = _task_artifact_directory(req.task_id)
    artifacts = get_artifact_store()
    if req.action == "restore-file":
        if not req.filename:
            raise HTTPException(400, "filename is required to restore a file")
        try:
            path = artifacts.restore_file(req.task_id, directory, req.filename)
        except (OSError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"success": True, "path": str(path)}
    report = artifacts.repair(req.task_id, directory, req.filename)
    return {"success": all(item["state"] == "synced" for item in report), "artifacts": report}


@lru_cache(maxsize=128)
def _browser_cache_matches(
    source: str, source_mtime: int, source_size: int,
    cache: str, cache_mtime: int, cache_size: int,
) -> bool:
    """Probe once per file revision, including caches made by older converters."""
    if cache_size <= 0 or cache_mtime < source_mtime:
        return False
    from app.services.recognition.chunking import ASRChunker

    try:
        chunker = ASRChunker()
        source_duration = chunker.probe_duration(source)
        cache_duration = chunker.probe_duration(cache)
        return source_duration > 0 and abs(source_duration - cache_duration) <= 2.0
    except (OSError, RuntimeError):
        return False


def _ensure_browser_playable(file_path: Path) -> tuple[Path, str]:
    """If the file is an m4a/ogg/etc. or HEIC image that Chrome may choke on,
    return a transcoded copy cached next to the original. Otherwise return the
    file as-is (using magic-byte MIME detection for images).
    """
    from app.services.archiving.thumbnails import (
        detect_image_format,
        image_mime_for_format,
        transcode_heic_to_jpeg_bytes,
    )

    if file_path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".heic"}:
        try:
            with file_path.open("rb") as handle:
                fmt = detect_image_format(handle.read(64))
        except OSError:
            fmt = None
        if fmt == "heic":
            import hashlib
            from app.core.paths import get_workspace_paths
            from app.core.settings import get_runtime_settings

            cache_dir = get_workspace_paths(get_runtime_settings().data_root).temporary("browser_image_cache")
            cache_dir.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(str(file_path.resolve()).encode("utf-8")).hexdigest()[:24]
            jpg_path = cache_dir / f"{digest}.jpg"
            source_mtime = file_path.stat().st_mtime_ns
            if jpg_path.is_file() and jpg_path.stat().st_size > 0 and jpg_path.stat().st_mtime_ns >= source_mtime:
                return jpg_path, "image/jpeg"
            try:
                converted = transcode_heic_to_jpeg_bytes(file_path.read_bytes(), source_path=file_path)
                jpg_path.write_bytes(converted)
                return jpg_path, "image/jpeg"
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("HEIC transcode failed for %s: %s", file_path.name, exc)
        if fmt and (mime := image_mime_for_format(fmt)):
            return file_path, mime
        ct, _ = mimetypes.guess_type(str(file_path))
        return file_path, ct or "application/octet-stream"

    needs_transcode = file_path.suffix.lower() in {".m4a", ".ogg", ".opus", ".wma", ".aac"}
    if not needs_transcode:
        ct, _ = mimetypes.guess_type(str(file_path))
        return file_path, ct or "application/octet-stream"

    mp3_path = file_path.with_suffix(".browser.mp3")
    if mp3_path.exists():
        source_stat, cache_stat = file_path.stat(), mp3_path.stat()
        if _browser_cache_matches(
            str(file_path), source_stat.st_mtime_ns, source_stat.st_size,
            str(mp3_path), cache_stat.st_mtime_ns, cache_stat.st_size,
        ):
            return mp3_path, "audio/mpeg"

    # Transcode once, cache the result
    import subprocess, logging
    logger = logging.getLogger(__name__)
    logger.info(f"Transcoding for browser playback: {file_path.name} → .browser.mp3")
    import tempfile
    fd, temporary = tempfile.mkstemp(prefix=".browser-", suffix=".tmp", dir=file_path.parent)
    os.close(fd)
    temporary_path = Path(temporary)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-protocol_whitelist", "file,pipe,crypto,data", "-i", str(file_path),
             "-c:a", "libmp3lame", "-q:a", "2", "-f", "mp3",
             str(temporary_path)],
            capture_output=True, check=True, timeout=300,
        )
        temporary_path.replace(mp3_path)
    except Exception as e:
        logger.warning(f"Transcode failed: {e}")
        ct, _ = mimetypes.guess_type(str(file_path))
        return file_path, ct or "application/octet-stream"
    finally:
        temporary_path.unlink(missing_ok=True)

    return mp3_path, "audio/mpeg"


_media_preparations: dict[Path, asyncio.Task[tuple[Path, str]]] = {}


async def _prepare_browser_media(file_path: Path) -> tuple[Path, str]:
    """Keep probes/conversion off the event loop and share in-flight work."""
    pending = _media_preparations.get(file_path)
    if pending is None:
        pending = asyncio.create_task(run_in_thread(_ensure_browser_playable, file_path))
        _media_preparations[file_path] = pending

        def finished(task: asyncio.Task) -> None:
            if _media_preparations.get(file_path) is task:
                del _media_preparations[file_path]
            # A disconnected request must not leave an unobserved exception.
            if not task.cancelled():
                task.exception()

        pending.add_done_callback(finished)
    # Disconnecting one viewer must not cancel conversion for the other viewers.
    return await asyncio.shield(pending)


def _parse_range_header(range_header: str | None, file_size: int) -> tuple[int, int] | None:
    """Parse a single HTTP byte range.

    Returns None when there is no usable range. Raises HTTPException for an
    unsatisfiable range so browsers can retry cleanly.
    """
    if not range_header:
        return None

    unit, sep, spec = range_header.partition("=")
    if sep != "=" or unit.strip().lower() != "bytes" or not spec.strip():
        return None

    # Browsers issue single ranges for media seeks. Ignore additional ranges
    # instead of trying to produce multipart/byteranges.
    first_range = spec.split(",", 1)[0].strip()
    start_text, dash, end_text = first_range.partition("-")
    if dash != "-":
        return None

    try:
        if start_text == "":
            suffix_length = int(end_text)
            if suffix_length <= 0:
                raise ValueError
            start = max(file_size - suffix_length, 0)
            end = file_size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else file_size - 1
    except ValueError:
        raise HTTPException(
            status_code=416,
            detail="Invalid byte range",
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )

    if start < 0 or start >= file_size or end < start:
        raise HTTPException(
            status_code=416,
            detail="Requested range not satisfiable",
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )

    return start, min(end, file_size - 1)


def _media_etag(stat: os.stat_result) -> str:
    return f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'


def _is_not_modified(request: Request, etag: str, mtime_sec: float) -> bool:
    if_none_match = request.headers.get("if-none-match")
    if if_none_match:
        tags = [part.strip() for part in if_none_match.split(",")]
        if "*" in tags or etag in tags or f"W/{etag}" in tags:
            return True
        return False
    if_modified_since = request.headers.get("if-modified-since")
    if if_modified_since:
        try:
            since = parsedate_to_datetime(if_modified_since).timestamp()
            if int(mtime_sec) <= int(since):
                return True
        except (TypeError, ValueError, OverflowError):
            pass
    return False


def _media_headers(
    file_path: Path,
    content_length: int,
    *,
    stat: os.stat_result | None = None,
    content_type: str = "",
) -> dict[str, str]:
    stat = stat or file_path.stat()
    cache_control = (
        "private, max-age=3600, must-revalidate"
        if content_type.startswith("image/")
        else "private, no-cache"
    )
    return {
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "ETag": _media_etag(stat),
        "Last-Modified": formatdate(stat.st_mtime, usegmt=True),
        "Cache-Control": cache_control,
        # Keep media responses inline. Attachment disposition can confuse
        # browser media controls and is not useful for an embedded player.
        "Content-Disposition": "inline",
    }


_DATA_ROOT_CACHE: tuple[str, Path] | None = None


def _resolved_data_root() -> Path:
    global _DATA_ROOT_CACHE
    raw = str(get_runtime_settings().data_root)
    cached = _DATA_ROOT_CACHE
    if cached is not None and cached[0] == raw:
        return cached[1]
    resolved = Path(raw).resolve()
    _DATA_ROOT_CACHE = (raw, resolved)
    return resolved


def _resolve_media_path(path: str) -> Path:
    file_path = Path(path).resolve()
    data_root = _resolved_data_root()
    try:
        file_path.relative_to(data_root)
    except ValueError:
        raise HTTPException(status_code=403, detail="Access denied: path outside data directory")
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")
    return file_path


def _iter_file_range(file_path: Path, start: int, end: int, chunk_size: int = 1024 * 1024):
    with file_path.open("rb") as fh:
        fh.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            chunk = fh.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.api_route("/media", methods=["GET", "HEAD"])
async def serve_media(
    request: Request,
    path: str = Query(..., description="Media file path to serve"),
):
    """Serve a media file with correct Content-Type, ETag/304, and Range support.

    Security: only allows files under data_root.
    """
    file_path = await run_in_thread(_resolve_media_path, path)
    serve_path, content_type = await _prepare_browser_media(file_path)
    stat = await run_in_thread(serve_path.stat)
    file_size = stat.st_size
    byte_range = _parse_range_header(request.headers.get("range"), file_size)

    if byte_range:
        start, end = byte_range
        content_length = end - start + 1
        headers = _media_headers(serve_path, content_length, stat=stat, content_type=content_type)
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        if request.method == "HEAD":
            return Response(status_code=206, media_type=content_type, headers=headers)
        return StreamingResponse(
            _iter_file_range(serve_path, start, end),
            status_code=206,
            media_type=content_type,
            headers=headers,
        )

    headers = _media_headers(serve_path, file_size, stat=stat, content_type=content_type)
    if _is_not_modified(request, headers["ETag"], stat.st_mtime):
        not_modified_headers = {
            key: headers[key]
            for key in ("ETag", "Last-Modified", "Cache-Control")
        }
        return Response(status_code=304, headers=not_modified_headers)

    if request.method == "HEAD":
        return Response(media_type=content_type, headers=headers)

    return StreamingResponse(
        _iter_file_range(serve_path, 0, file_size - 1),
        media_type=content_type,
        headers=headers,
    )



MEDIA_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".webm", ".mov", ".flv", ".wmv",
    ".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a", ".wma",
}


@router.get("/scan-folder")
async def scan_folder(
    request: Request,
    path: str = Query(..., description="Root folder path to scan"),
    recursive: bool = Query(True, description="Scan subdirectories"),
):
    """List all media files in a directory (optionally recursive).

    NOTE: Intentionally allows scanning outside data_root — used for
    batch-importing from user-chosen folders. Protected by API auth layer.
    """
    require_filesystem_access(request, get_runtime_settings())
    try:
        folder = Path(path).expanduser().resolve()
        if not folder.exists() or not folder.is_dir():
            return {"success": False, "error": "Directory not found", "files": []}

        files = []
        iterator = folder.rglob("*") if recursive else folder.iterdir()
        for entry in iterator:
            try:
                if entry.is_file() and entry.suffix.lower() in MEDIA_EXTENSIONS:
                    files.append({
                        "path": str(entry),
                        "name": entry.name,
                        "size": entry.stat().st_size,
                    })
            except (PermissionError, OSError):
                continue

        files.sort(key=lambda f: f["name"].lower())
        return {"success": True, "path": str(folder), "files": files, "count": len(files)}
    except Exception as e:
        logging.getLogger(__name__).warning(f"scan_folder error: {e}")
        return {"success": False, "error": "Failed to scan folder", "files": []}


@router.get("/drives")
async def list_drives(request: Request):
    """
    List available drives (Windows) or mount points (Unix).
    """
    require_filesystem_access(request, get_runtime_settings())
    drives = []

    if os.name == 'nt':
        # Windows: list drive letters
        import string
        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            if Path(drive).exists():
                drives.append({
                    "name": f"{letter}:",
                    "path": drive,
                    "is_dir": True,
                })
    else:
        # Unix: common mount points
        common_paths = ["/", "/home", "/mnt", "/media"]
        for p in common_paths:
            if Path(p).exists():
                drives.append({
                    "name": p,
                    "path": p,
                    "is_dir": True,
                })

    return {
        "success": True,
        "drives": drives,
    }
