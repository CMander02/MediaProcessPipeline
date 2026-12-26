"""Direct pipeline operation routes."""

import json
import logging
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile, File, Request, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Any, Literal

# Windows reserved device names (case-insensitive, with or without extension)
_WIN_RESERVED = re.compile(
    r'^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\..+)?$', re.IGNORECASE
)

from urllib.parse import urlparse

from app.core.paths import get_workspace_paths

from app.core.workspace_lifecycle import run_in_thread

from app.core.settings import get_runtime_settings
from app.core.source_resolver import AUDIO_EXTENSIONS, SUBTITLE_EXTENSIONS, VIDEO_EXTENSIONS
from app.core.pipeline import pipeline_steps_schema
from app.core.source_normalization import normalize_source_input
from app.core.public_urls import (
    UnsafeURLError,
    public_urlopen as urllib_urlopen,
    validate_public_http_url,
)
from app.core.security import require_filesystem_access
from app.services.archiving.thumbnails import (
    create_image_thumbnail,
    create_image_thumbnail_from_bytes,
    first_image_note_image,
    image_media_type,
)

logger = logging.getLogger(__name__)


def _validate_url(url: str) -> None:
    try:
        validate_public_http_url(url)
    except UnsafeURLError as exc:
        raise HTTPException(400, str(exc)) from exc

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


class DownloadRequest(BaseModel):
    url: str


class TranscribeRequest(BaseModel):
    audio_path: str
    language: str | None = None


class AnalyzeRequest(BaseModel):
    text: str
    language: str | None = None


class XiaohongshuLoginRequest(BaseModel):
    timeout_sec: int = 180


_ALLOWED_MEDIA_EXTS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS | SUBTITLE_EXTENSIONS
_MAX_SUBTITLE_BYTES = 16 * 1024 * 1024
_INVALID_SUBTITLE = "未找到有效字幕。请上传带时间码的 UTF-8 编码 SRT 或 VTT 文件。"

_THUMBNAIL_MAX_BYTES = 12 * 1024 * 1024
_RAW_IMAGE_FALLBACK_MAX_BYTES = 1024 * 1024
_THUMBNAIL_CACHE_HEADERS = {"Cache-Control": "private, max-age=604800"}
_REMOTE_THUMB_FAILURE_TTL_SEC = 6 * 3600.0
_REMOTE_THUMB_FAILURE_LOCK = threading.Lock()
_REMOTE_THUMB_FAILURES: dict[tuple[str, str], float] = {}


def clear_thumbnail_failure_cache() -> None:
    with _REMOTE_THUMB_FAILURE_LOCK:
        _REMOTE_THUMB_FAILURES.clear()


def _is_remote_thumb_failed(archive_dir: Path, url: str) -> bool:
    key = (str(archive_dir), url)
    with _REMOTE_THUMB_FAILURE_LOCK:
        failed_at = _REMOTE_THUMB_FAILURES.get(key)
        if failed_at is None:
            return False
        if time.monotonic() - failed_at < _REMOTE_THUMB_FAILURE_TTL_SEC:
            return True
        _REMOTE_THUMB_FAILURES.pop(key, None)
        return False


def _mark_remote_thumb_failed(archive_dir: Path, url: str) -> None:
    key = (str(archive_dir), url)
    with _REMOTE_THUMB_FAILURE_LOCK:
        if len(_REMOTE_THUMB_FAILURES) >= 2048:
            _REMOTE_THUMB_FAILURES.pop(next(iter(_REMOTE_THUMB_FAILURES)))
        _REMOTE_THUMB_FAILURES[key] = time.monotonic()


def _read_archive_metadata(archive_dir: Path) -> dict[str, Any]:
    meta_path = archive_dir / "metadata.json"
    if not meta_path.exists():
        return {}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _first_thumbnail_url(meta: dict[str, Any]) -> str | None:
    candidates: list[Any] = [meta.get("thumbnail")]
    extra = meta.get("extra")
    if isinstance(extra, dict):
        candidates.extend([
            extra.get("thumbnail"),
            extra.get("cover"),
            extra.get("cover_url"),
        ])
    for value in candidates:
        if isinstance(value, str):
            url = value.strip()
            if url.startswith("//"):
                url = f"https:{url}"
            if url.startswith(("http://", "https://")):
                return url
    return None


def _cache_remote_thumbnail(url: str, archive_dir: Path) -> Path | None:
    try:
        _validate_url(url)
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
                "Referer": f"{urlparse(url).scheme}://{urlparse(url).netloc}/",
            },
        )
        with urllib_urlopen(req, timeout=12) as response:
            data = response.read(_THUMBNAIL_MAX_BYTES + 1)
        if len(data) > _THUMBNAIL_MAX_BYTES:
            raise RuntimeError("thumbnail response too large")
        return create_image_thumbnail_from_bytes(data, archive_dir)
    except Exception as e:
        logger.debug("remote thumbnail fetch failed: %s", e)
        return None


def _can_return_raw_image(path: Path) -> bool:
    try:
        size = path.stat().st_size
        if size <= 0 or size > _RAW_IMAGE_FALLBACK_MAX_BYTES:
            return False
        from app.services.archiving.thumbnails import detect_image_format

        with path.open("rb") as handle:
            if detect_image_format(handle.read(64)) == "heic":
                return False
        return True
    except OSError:
        return False


@router.get("/steps")
async def get_pipeline_steps():
    """Return canonical pipeline step ids, names, and order."""
    return {"steps": pipeline_steps_schema()}


def _sanitize_upload_name(raw_name: str) -> str:
    """Sanitize an uploaded filename for safe filesystem use."""
    # Remove directory components
    safe = raw_name.replace("/", "_").replace("\\", "_")
    # Remove characters illegal on Windows
    safe = re.sub(r'[<>:"|?*\x00-\x1f]', '_', safe)
    # Strip leading/trailing dots and spaces
    safe = safe.strip('. ')
    # Prefix Windows reserved device names
    stem = safe.split('.')[0] if '.' in safe else safe
    if _WIN_RESERVED.match(stem):
        safe = f"_{safe}"
    return safe or "uploaded_file"


def _staging_root() -> Path:
    rt = get_runtime_settings()
    return get_workspace_paths(rt.data_root).temporary("staging")


def _resolve_staging_dir(staging_id: str) -> Path:
    """Resolve a staging dir path and verify it stays inside the staging root."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", staging_id):
        raise HTTPException(400, "invalid staging_id")
    from app.core.paths import managed_child

    root = _staging_root()
    candidate = next((base / staging_id for base in get_workspace_paths().staging_roots
                      if (base / staging_id).exists()), root / staging_id)
    try:
        managed_child(candidate, Path(get_runtime_settings().data_root))
    except ValueError:
        raise HTTPException(400, "invalid staging_id")
    return candidate


@router.post("/stage")
async def stage_file(file: UploadFile = File(...)):
    """Save an uploaded media file into a staging directory without creating
    a task. The frontend later calls POST /api/tasks with the returned `path`
    when the user clicks "开始处理" — that's when options are captured.

    Returns: {staging_id, path, filename, title, size, media_type}
    """
    raw_name = file.filename or "uploaded_file"

    ext = Path(raw_name).suffix.lower()
    if ext not in _ALLOWED_MEDIA_EXTS:
        raise HTTPException(
            400,
            f"不支持的文件格式: {ext or '(无扩展名)'}。"
            f"支持的格式: {', '.join(sorted(_ALLOWED_MEDIA_EXTS))}",
        )

    safe_name = _sanitize_upload_name(raw_name)
    title = Path(safe_name).stem
    is_subtitle = ext in SUBTITLE_EXTENSIONS
    media_type = "subtitle" if is_subtitle else "video" if ext in VIDEO_EXTENSIONS else "audio"

    from uuid import uuid4
    staging_id = uuid4().hex
    staging_dir = _staging_root() / staging_id
    staging_dir.mkdir(parents=True, exist_ok=True)
    dest_path = staging_dir / safe_name

    max_size = _MAX_SUBTITLE_BYTES if is_subtitle else 10 * 1024 * 1024 * 1024
    written = 0
    try:
        with open(dest_path, "wb") as f:
            while chunk := await file.read(8 * 1024 * 1024):
                written += len(chunk)
                if written > max_size:
                    if is_subtitle:
                        raise HTTPException(413, "字幕文件不能超过 16 MB")
                    raise HTTPException(413, "File too large (limit: 10 GB)")
                f.write(chunk)
        if is_subtitle:
            from app.services.recognition.subtitle_validation import check_subtitle_file
            check = await run_in_thread(check_subtitle_file, dest_path, ext[1:], None, standalone=True)
            if not check["valid"]:
                raise HTTPException(422, _INVALID_SUBTITLE)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    return {
        "staging_id": staging_id,
        "path": str(dest_path),
        "filename": safe_name,
        "title": title,
        "size": written,
        "media_type": media_type,
    }


@router.delete("/stage/{staging_id}")
async def delete_staged(staging_id: str):
    """Delete a staged file directory (called when user removes a queued file)."""
    staging_dir = _resolve_staging_dir(staging_id)
    from app.services.cleanup import get_cleanup_service

    try:
        get_cleanup_service().delete_staged_directory(staging_dir)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"deleted": True}


def sweep_stale_staging(max_age_hours: float = 24.0) -> int:
    """Remove staging directories older than max_age_hours. Called at daemon startup."""
    from app.services.cleanup import get_cleanup_service

    result = get_cleanup_service().cleanup_orphaned_files(
        max_age_hours=max_age_hours,
        include_unclassified=False,
    )
    return len(result["cleaned"])


@router.get("/probe")
async def probe_url(url: str):
    """Extract metadata from a URL without downloading (for hotword suggestions)."""
    url = normalize_source_input(url)
    await run_in_thread(_validate_url, url)

    def _probe(url: str) -> dict[str, Any]:
        from app.services.ingestion.platform.source_urls import _is_youtube_url
        from app.services.ingestion.subtitles import youtube_caption_choices
        from app.services.ingestion.ytdlp import get_ytdlp_service
        try:
            info = get_ytdlp_service().fetch_metadata(url)
            if not info:
                return {}
            return {
                "title": info.get("title"),
                "description": info.get("description"),
                "tags": info.get("tags") or [],
                "uploader": info.get("uploader") or info.get("channel"),
                "duration": info.get("duration"),
                # Languages with uploaded subtitles; auto captions are reported separately.
                "subtitles": sorted((info.get("subtitles") or {}).keys()),
                "auto_captions": bool(info.get("automatic_captions")),
                "caption_choices": youtube_caption_choices(info) if _is_youtube_url(url) else [],
            }
        except Exception as e:
            logger.warning(f"Probe failed for {url}: {e}")
            return {}

    result = await run_in_thread(_probe, url)
    if not result:
        raise HTTPException(status_code=404, detail="无法获取视频信息")
    return result


@router.get("/bilibili/collection")
async def inspect_bilibili_collection_url(url: str):
    """Return selectable entries when a Bilibili URL is multi-part or a season."""
    url = normalize_source_input(url)
    if not url.startswith(("http://", "https://")):
        bvid_match = re.search(r"\bBV[0-9A-Za-z]{10}\b", url)
        if bvid_match:
            url = f"https://www.bilibili.com/video/{bvid_match.group(0)}"
    await run_in_thread(_validate_url, url)
    from app.services.ingestion.platform.bilibili.collection import inspect_bilibili_collection

    try:
        return await run_in_thread(inspect_bilibili_collection, url)
    except Exception as e:
        logger.warning("Bilibili collection inspection failed for %s: %s", url, e)
        raise HTTPException(status_code=502, detail="无法读取哔哩哔哩合集信息") from e


@router.post("/download")
async def download(req: DownloadRequest):
    """Download media from URL."""
    await run_in_thread(_validate_url, req.url)
    from app.services.ingestion import download_media
    return await download_media(req.url)


@router.post("/scan")
async def scan(request: Request):
    """Scan inbox for new files."""
    require_filesystem_access(request, get_runtime_settings())
    from app.services.ingestion import scan_inbox
    files = await scan_inbox()
    return {"new_files": files, "count": len(files)}


@router.post("/separate")
async def separate(audio_path: str, request: Request):
    """Separate vocals from audio."""
    require_filesystem_access(request, get_runtime_settings())
    from app.services.preprocessing import separate_vocals
    return await separate_vocals(audio_path)


@router.post("/transcribe")
async def transcribe(req: TranscribeRequest, request: Request):
    """Transcribe audio file."""
    require_filesystem_access(request, get_runtime_settings())
    from app.services.recognition import transcribe_audio
    return await transcribe_audio(req.audio_path, req.language)


@router.post("/polish")
async def polish(req: AnalyzeRequest):
    """Polish transcript text."""
    from app.services.analysis import polish_text
    return {"polished": await polish_text(req.text)}


@router.post("/summarize")
async def summarize(req: AnalyzeRequest):
    """Generate summary."""
    from app.services.analysis import summarize_text
    return await summarize_text(req.text)


@router.post("/mindmap")
async def mindmap(req: AnalyzeRequest):
    """Generate mindmap."""
    from app.services.analysis import generate_mindmap
    return {
        "markdown": await generate_mindmap(
            req.text,
            user_language=req.language,
        )
    }


@router.get("/archives")
async def archives(
    lite: bool = False,
    page: int | None = Query(None, ge=1),
    page_size: int = Query(28, ge=1, le=500),
    search: str = "",
    media: str = Query("all", description="all, or comma-separated video,audio,image"),
    source: str = Query("all", description="all, or comma-separated source keys"),
    sort: Literal["processed_desc", "created_desc", "created_asc", "published_desc", "title_asc"] = "processed_desc",
    status: str = Query("all", description="all, or comma-separated processing,paused,failed,completed"),
    duplicates: bool = Query(False, description="List every run of sources processed more than once"),
    folder_id: str | None = None,
    unclassified: bool = False,
    offset: int | None = Query(None, ge=0),
    include_folders: bool = False,
):
    """List archived content (all, sorted by mtime desc)."""
    from app.services.archiving import list_archives
    if page is not None or folder_id or unclassified or include_folders:
        from app.core.archive_sync import get_archive_sync_service
        try:
            return await run_in_thread(get_archive_sync_service().list_page, page=page or 1,
                                       page_size=page_size, search=search, media=media,
                                       source=source, sort=sort, status=status,
                                       duplicates=duplicates, folder_id=folder_id, unclassified=unclassified, offset=offset,
                                       include_folders=include_folders)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {"archives": await list_archives(lite=lite)}


@router.get("/archives/duplicates/cleanup")
async def duplicate_cleanup_preview():
    """Failed attempts that a later run of the same source replaced."""
    from app.core.archive_sync import get_archive_sync_service
    items = await run_in_thread(get_archive_sync_service().duplicate_cleanup_candidates)
    return {"items": items, "count": len(items)}


@router.post("/archives/duplicates/cleanup")
async def duplicate_cleanup():
    """Delete failed attempts whose source also has a completed archive."""
    from app.core.archive_lifecycle import ArchiveBusyError, get_archive_lifecycle
    from app.core.archive_sync import get_archive_sync_service

    items = await run_in_thread(get_archive_sync_service().duplicate_cleanup_candidates)
    deleted: list[str] = []
    errors: list[dict] = []
    for item in items:
        try:
            await run_in_thread(get_archive_lifecycle().delete, item["path"])
            deleted.append(item["path"])
        except (ArchiveBusyError, FileNotFoundError, ValueError, OSError) as exc:
            errors.append({"path": item["path"], "title": item["title"], "error": str(exc)})
    return {"deleted": len(deleted), "errors": errors}


class ArchiveLookupRequest(BaseModel):
    sources: list[str]


@router.post("/archives/lookup")
async def lookup_archives(req: ArchiveLookupRequest):
    """Archives and current tasks already made from each submitted link."""
    from app.core.task_import import lookup_import_sources
    if len(req.sources) > 200:
        raise HTTPException(400, "Too many sources")
    return await run_in_thread(lookup_import_sources, req.sources)


@router.get("/archives/index")
async def archive_index_status():
    from app.core.archive_sync import get_archive_sync_service
    return await run_in_thread(get_archive_sync_service().index_status)


@router.post("/archives/reconcile")
async def reconcile_archives():
    from app.core.archive_sync import get_archive_sync_service
    service = get_archive_sync_service()
    await run_in_thread(service.reconcile)
    return service.index_status()


@router.get("/archives/detail")
async def archive_detail(path: str):
    """Return one archive with full metadata and analysis."""
    archive_dir = Path(path)
    if not archive_dir.is_dir():
        raise HTTPException(404, "Archive directory not found")

    rt = get_runtime_settings()
    data_root = Path(rt.data_root).resolve()
    try:
        archive_dir.resolve().relative_to(data_root)
    except ValueError:
        raise HTTPException(403, "Cannot access paths outside data directory")

    from app.services.archiving import get_archive

    archive = await get_archive(str(archive_dir), lite=False)
    if not archive:
        raise HTTPException(404, "Archive not found")
    from app.core.library import get_library_service
    archive = await run_in_thread(get_library_service().decorate, archive)
    return {"archive": archive}


class ArchiveDeleteRequest(BaseModel):
    path: str


@router.delete("/archives")
async def delete_archive(req: ArchiveDeleteRequest):
    """Delete an archive and recover interrupted removals on retry."""
    from app.core.archive_lifecycle import ArchiveBusyError, get_archive_lifecycle

    try:
        return await run_in_thread(get_archive_lifecycle().delete, req.path)
    except ArchiveBusyError as exc:
        raise HTTPException(409, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"Archive deletion pending: {exc}") from exc


class ArchiveRenameRequest(BaseModel):
    path: str
    title: str


@router.post("/archives/rename")
async def rename_archive(req: ArchiveRenameRequest):
    """Update the title in an archive's metadata.json."""
    archive_dir = Path(req.path)
    if not archive_dir.is_dir():
        raise HTTPException(404, "Archive directory not found")

    rt = get_runtime_settings()
    data_root = Path(rt.data_root).resolve()
    try:
        archive_dir.resolve().relative_to(data_root)
    except ValueError:
        raise HTTPException(403, "Cannot modify paths outside data directory")

    new_title = req.title.strip()
    if not new_title:
        raise HTTPException(400, "Title cannot be empty")

    meta_path = archive_dir / "metadata.json"
    meta = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
            if not isinstance(meta, dict):
                raise ValueError("Expected an object")
        except (ValueError, UnicodeError) as exc:
            raise HTTPException(409, "Archive metadata is invalid; original file preserved") from exc

    meta["title"] = new_title
    from app.core.artifacts import get_artifact_store
    from app.core.database import get_task_store
    task = get_task_store().find_task_by_output_dir(archive_dir)
    get_artifact_store().write(task.id if task else None, archive_dir, "metadata.json",
                               json.dumps(meta, ensure_ascii=False, indent=2))

    return {"success": True, "title": new_title}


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


def _resolve_archive_thumbnail(path: str) -> tuple[Path, str]:
    """Resolve or generate an archive thumbnail off the asyncio event loop."""
    archive_dir = Path(path)
    if not archive_dir.is_dir():
        raise HTTPException(404, "Archive directory not found")

    # Security: only allow paths under data_root
    data_root = _resolved_data_root()
    try:
        resolved_dir = archive_dir.resolve()
        resolved_dir.relative_to(data_root)
    except ValueError:
        raise HTTPException(403, "Cannot access paths outside data directory")

    cached = resolved_dir / "thumbnail.jpg"
    if cached.exists():
        return cached, "image/jpeg"

    for candidate in ("cover.jpg", "cover.png", "cover.webp"):
        cover = resolved_dir / candidate
        if cover.exists():
            thumb = create_image_thumbnail(cover, resolved_dir)
            if thumb:
                return thumb, "image/jpeg"
            if _can_return_raw_image(cover):
                return cover, image_media_type(cover)
            break

    first_image = first_image_note_image(resolved_dir)
    if first_image:
        thumb = create_image_thumbnail(first_image, resolved_dir)
        if thumb:
            return thumb, "image/jpeg"
        if _can_return_raw_image(first_image):
            return first_image, image_media_type(first_image)

    meta = _read_archive_metadata(resolved_dir)
    remote_thumb = _first_thumbnail_url(meta)
    if remote_thumb and not _is_remote_thumb_failed(resolved_dir, remote_thumb):
        thumb = _cache_remote_thumbnail(remote_thumb, resolved_dir)
        if thumb:
            return thumb, "image/jpeg"
        _mark_remote_thumb_failed(resolved_dir, remote_thumb)

    # Try to find video in archive directory
    video_exts = {".mp4", ".mkv", ".avi", ".webm", ".mov"}
    video_file = None
    for f in resolved_dir.iterdir():
        if f.is_file() and f.suffix.lower() in video_exts:
            video_file = f
            break

    if not video_file:
        source_url = meta.get("source_url", "")
        if source_url:
            try:
                original = Path(source_url)
                if original.exists() and original.suffix.lower() in video_exts:
                    video_file = original
            except Exception:
                pass

    if not video_file:
        raise HTTPException(404, "No thumbnail or video found")

    # Generate thumbnail via ffmpeg
    thumb_path = resolved_dir / "thumbnail.jpg"
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-ss", "3", "-i", str(video_file),
                "-vframes", "1", "-vf", "scale=480:-2",
                "-q:v", "5", str(thumb_path),
            ],
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        logger.warning(f"ffmpeg thumbnail failed: {e}")
        raise HTTPException(500, "Thumbnail generation failed")

    if thumb_path.exists():
        return thumb_path, "image/jpeg"

    raise HTTPException(500, "Thumbnail generation produced no output")


@router.get("/archives/thumbnail")
async def archive_thumbnail(path: str):
    """Get or generate a thumbnail for an archive directory.

    Uses a cached low-resolution thumbnail when available. Otherwise it tries
    local cover art, image-note content, platform cover URL, then video frame.
    """
    file_path, media_type = await run_in_thread(_resolve_archive_thumbnail, path)
    return FileResponse(file_path, media_type=media_type, headers=_THUMBNAIL_CACHE_HEADERS)


@router.post("/cleanup/{task_id}")
async def cleanup_task(task_id: str, dry_run: bool = False):
    """Clean up files from a specific task."""
    from app.services.cleanup import cleanup_failed_task
    return await cleanup_failed_task(task_id, dry_run=dry_run)


@router.post("/cleanup")
async def cleanup_all(max_age_hours: int = 24, dry_run: bool = False):
    """Clean up orphaned temporary files."""
    if max_age_hours < 1:
        raise HTTPException(400, "max_age_hours must be at least 1")
    from app.services.cleanup import cleanup_orphaned_files
    return await cleanup_orphaned_files(max_age_hours, dry_run=dry_run)


@router.get("/disk-usage")
async def disk_usage():
    """Get disk usage statistics for data directory."""
    from app.services.cleanup import get_disk_usage
    return await get_disk_usage()


class MediaRetentionRequest(BaseModel):
    path: str
    policy: Literal["all", "playback", "text"] | None = None
    files: list[str] | None = None


@router.post("/media-retention/preview")
async def preview_media_retention(request: MediaRetentionRequest):
    from app.core.media_retention import get_media_retention_service
    try:
        return await run_in_thread(get_media_retention_service().preview, request.path, request.policy)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/media-retention/apply")
async def apply_media_retention(request: MediaRetentionRequest):
    from app.core.media_retention import get_media_retention_service
    if request.files is None:
        raise HTTPException(400, "Choose files from a media retention preview first")
    try:
        return await run_in_thread(get_media_retention_service().apply, request.path, request.policy,
                                   files=request.files)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/bilibili/status")
async def bilibili_login_status():
    """Check Bilibili login status using auth.py (settings or BBDown.data fallback)."""
    try:
        from app.services.ingestion.platform.bilibili.auth import is_logged_in, get_cookie
        from datetime import datetime, timezone

        cookie = get_cookie()
        if not cookie:
            return {"logged_in": False, "message": "未配置 Bilibili cookie（settings 或 BBDown.data）"}

        # Parse Expires and DedeUserID from cookie string
        expires_m = re.search(r'Expires=(\d+)', cookie)
        uid_m = re.search(r'DedeUserID=(\d+)', cookie)

        expires_dt = None
        days_left = None
        if expires_m:
            expires = int(expires_m.group(1))
            expires_dt = datetime.fromtimestamp(expires, tz=timezone.utc)
            now = datetime.now(tz=timezone.utc)
            if now >= expires_dt:
                return {"logged_in": False, "expires": expires_dt.isoformat(), "message": "Cookie 已过期"}
            days_left = (expires_dt - now).days

        # Expiry metadata is advisory; the nav API is the source of truth for session validity.
        logged = await run_in_thread(is_logged_in)
        uid = uid_m.group(1) if uid_m else "unknown"
        if logged:
            return {
                "logged_in": True,
                "uid": uid,
                "expires": expires_dt.isoformat() if expires_dt else None,
                "days_left": days_left,
            }
        return {
            "logged_in": False,
            "expires": expires_dt.isoformat() if expires_dt else None,
            "message": "Cookie 无效或未登录",
        }

    except Exception as e:
        return {"logged_in": False, "message": str(e)}


@router.post("/bilibili/auth/qr")
async def bilibili_generate_qr():
    from app.services.ingestion.platform.bilibili.login import get_bilibili_login_service

    try:
        return await run_in_thread(get_bilibili_login_service().generate)
    except Exception as exc:
        logger.warning("Bilibili QR generation failed: %s", type(exc).__name__)
        raise HTTPException(502, "获取 B 站二维码失败，请检查网络后重试") from exc


class BilibiliQrPollRequest(BaseModel):
    session_id: str


@router.post("/bilibili/auth/qr/poll")
async def bilibili_poll_qr(request: BilibiliQrPollRequest):
    from app.services.ingestion.platform.bilibili.login import get_bilibili_login_service

    try:
        return await run_in_thread(get_bilibili_login_service().poll, request.session_id)
    except Exception as exc:
        logger.warning("Bilibili QR poll failed: %s", type(exc).__name__)
        raise HTTPException(502, "B 站登录确认失败，请检查网络后重新扫码") from exc


@router.get("/xiaohongshu/auth/status")
async def xiaohongshu_auth_status():
    """Return Xiaohongshu Cookie/storage-state auth status."""
    from app.services.ingestion.platform.xiaohongshu.api import auth_state_status

    status = auth_state_status()
    status["auth_status"] = (
        "cookie_configured"
        if status.get("configured_cookie")
        else "storage_state_ready"
        if status.get("storage_state_exists") and status.get("cookie_count")
        else "not_configured"
    )
    return status


@router.post("/xiaohongshu/auth/login")
async def xiaohongshu_auth_login(request: XiaohongshuLoginRequest):
    """Open a browser for Xiaohongshu login and save Playwright storage_state."""
    from app.services.ingestion.platform.xiaohongshu.api import interactive_login

    try:
        return await run_in_thread(interactive_login, request.timeout_sec)
    except Exception as e:
        raise HTTPException(500, str(e)) from e


@router.get("/twitter/auth/status")
async def twitter_auth_status():
    """Return the saved X browser-session status used for X Articles."""
    from app.services.ingestion.platform.twitter.api import auth_state_status

    return auth_state_status()


@router.post("/twitter/auth/login")
async def twitter_auth_login(request: XiaohongshuLoginRequest):
    """Open X in a browser and save the authenticated Playwright session."""
    from app.services.ingestion.platform.twitter.api import interactive_login

    try:
        return await run_in_thread(interactive_login, request.timeout_sec)
    except Exception as e:
        raise HTTPException(500, str(e)) from e


@router.get("/platforms")
async def get_platform_configs():
    """Get per-platform download strategy configs + auth status."""
    from app.services.ingestion.platform.bilibili.auth import is_logged_in as bili_logged_in
    from app.core.settings import get_runtime_settings
    import json
    rt = get_runtime_settings()
    try:
        stored = json.loads(rt.platform_configs or "{}")
    except Exception:
        stored = {}

    bilibili_cfg = stored.get("bilibili", {})
    youtube_cfg = stored.get("youtube", {})
    xiaohongshu_cfg = stored.get("xiaohongshu", {})
    if not isinstance(xiaohongshu_cfg, dict):
        xiaohongshu_cfg = {}

    try:
        bili_status = bili_logged_in()
    except Exception:
        bili_status = False
    try:
        from app.services.ingestion.platform.xiaohongshu.api import auth_state_status

        xhs_auth = auth_state_status()
    except Exception:
        xhs_auth = {"configured_cookie": False, "storage_state_exists": False, "cookie_count": 0}
    xhs_configured = bool(
        xhs_auth.get("configured_cookie")
        or (xhs_auth.get("storage_state_exists") and xhs_auth.get("cookie_count"))
    )

    return {
        "platforms": [
            {
                "id": "bilibili",
                "name": "哔哩哔哩",
                "status": "active",
                "auth_status": "logged_in" if bili_status else "not_logged_in",
                "preferred_quality": bilibili_cfg.get("preferred_quality", rt.bilibili_preferred_quality),
                "prefer_subtitle": bilibili_cfg.get("prefer_subtitle", rt.prefer_platform_subtitles),
                "subtitle_engine": bilibili_cfg.get("subtitle_engine", rt.bilibili_subtitle_engine),
                "subtitle_languages": bilibili_cfg.get("subtitle_languages", rt.subtitle_languages),
                "subtitle_strict_validation": bilibili_cfg.get(
                    "subtitle_strict_validation",
                    rt.bilibili_subtitle_strict_validation,
                ),
                "subtitle_min_coverage": bilibili_cfg.get(
                    "subtitle_min_coverage",
                    rt.bilibili_subtitle_min_coverage,
                ),
                "subtitle_allow_legacy_fallback": bilibili_cfg.get(
                    "subtitle_allow_legacy_fallback",
                    rt.bilibili_subtitle_allow_legacy_fallback,
                ),
            },
            {
                "id": "youtube",
                "name": "YouTube",
                "status": "active",
                "auth_status": "configured" if (rt.youtube_cookies_file or rt.youtube_cookies_browser) else "not_configured",
                "preferred_quality": youtube_cfg.get("preferred_quality", rt.youtube_preferred_quality),
                "prefer_subtitle": youtube_cfg.get("prefer_subtitle", rt.prefer_platform_subtitles),
                "subtitle_languages": youtube_cfg.get("subtitle_languages", rt.subtitle_languages),
                "allow_translated_subtitles": youtube_cfg.get("allow_translated_subtitles", True),
            },
            {
                "id": "xiaoyuzhou",
                "name": "小宇宙",
                "status": "active",
                "auth_status": "not_applicable",
                "preferred_quality": None,
                "prefer_subtitle": False,
            },
            {
                "id": "lexfridman",
                "name": "Lex Fridman Podcast",
                "status": "active",
                "auth_status": "not_applicable",
                "preferred_quality": None,
                "prefer_subtitle": False,
            },
            {
                "id": "apple_podcast",
                "name": "Apple Podcasts",
                "status": "active",
                "auth_status": "not_applicable",
                "preferred_quality": None,
                "prefer_subtitle": False,
            },
            {
                "id": "xiaohongshu",
                "name": "小红书",
                "status": "active",
                "auth_status": "configured" if xhs_configured else "optional",
                "preferred_quality": None,
                "prefer_subtitle": False,
                "storage_state_path": xhs_auth.get("storage_state_path"),
                "storage_state_exists": xhs_auth.get("storage_state_exists"),
                "login_cookie": xhs_auth.get("login_cookie"),
                "image_strategy_order": xiaohongshu_cfg.get(
                    "image_strategy_order",
                    ["raw_url", "cdn_fallback", "browser_request", "browser_interactive"],
                ),
                "fail_on_missing_images": xiaohongshu_cfg.get("fail_on_missing_images", True),
            },
            {
                "id": "zhihu",
                "name": "知乎",
                "status": "active",
                "auth_status": "not_applicable",
                "preferred_quality": None,
                "prefer_subtitle": False,
            },
        ]
    }


@router.put("/platforms/{platform_id}")
async def update_platform_config(platform_id: str, config: dict):
    """Update per-platform download strategy."""
    from app.core.settings import patch_runtime_settings
    rt = get_runtime_settings()
    if platform_id in {"twitter", "youtube"} and "cookie" in config:
        await run_in_thread(_save_platform_cookie, platform_id, config["cookie"], rt.data_root)
        if len(config) == 1:
            return {"ok": True}
        config = {key: value for key, value in config.items() if key != "cookie"}
    try:
        stored = json.loads(rt.platform_configs or "{}")
    except Exception:
        stored = {}
    if platform_id == "youtube":
        for key in ("prefer_subtitle", "allow_translated_subtitles"):
            if key in config and not isinstance(config[key], bool):
                raise HTTPException(422, "字幕开关必须是布尔值")
        if "subtitle_languages" in config:
            languages = config["subtitle_languages"]
            if not isinstance(languages, str) or len(languages) > 96 or not re.fullmatch(
                r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]+)*(?:,\s*[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]+)*)*",
                languages.strip(),
            ):
                raise HTTPException(422, "请输入语言代码，例如 zh,en")
    existing = stored.get(platform_id, {})
    stored[platform_id] = {**existing, **config}

    updates: dict = {"platform_configs": json.dumps(stored)}
    if platform_id == "bilibili" and "preferred_quality" in config:
        updates["bilibili_preferred_quality"] = config["preferred_quality"]
    if platform_id == "bilibili" and "subtitle_engine" in config:
        updates["bilibili_subtitle_engine"] = config["subtitle_engine"]
    if platform_id == "bilibili" and "subtitle_languages" in config:
        updates["subtitle_languages"] = config["subtitle_languages"]
    if platform_id == "bilibili" and "subtitle_strict_validation" in config:
        updates["bilibili_subtitle_strict_validation"] = config["subtitle_strict_validation"]
    if platform_id == "bilibili" and "subtitle_min_coverage" in config:
        updates["bilibili_subtitle_min_coverage"] = config["subtitle_min_coverage"]
    if platform_id == "bilibili" and "subtitle_allow_legacy_fallback" in config:
        updates["bilibili_subtitle_allow_legacy_fallback"] = config["subtitle_allow_legacy_fallback"]
    if platform_id == "youtube" and "preferred_quality" in config:
        updates["youtube_preferred_quality"] = config["preferred_quality"]
    patch_runtime_settings(updates)
    return {"ok": True}


def _save_platform_cookie(platform_id: str, text: str, data_root: str) -> None:
    from http.cookies import CookieError, SimpleCookie

    from app.core.atomic_file import atomic_write_text
    from app.core.paths import managed_child
    from app.core.settings import patch_runtime_settings

    if not isinstance(text, str) or not text.strip() or len(text) > 1024 * 1024:
        raise HTTPException(400, "Expected nonempty cookie data up to 1 MiB")
    auth_dir = get_workspace_paths(data_root).auth
    if platform_id == "youtube":
        if not text.startswith(("# Netscape HTTP Cookie File", "# HTTP Cookie File")):
            raise HTTPException(400, "Expected a Netscape cookies.txt file")
        path = managed_child(auth_dir / "youtube_cli_cookies.txt", data_root)
        updates = {"youtube_cookies_file": str(path), "youtube_cookies_browser": ""}
    else:
        parsed = SimpleCookie()
        try:
            parsed.load(text)
        except CookieError:
            raise HTTPException(400, "Expected an X Cookie header") from None
        if any(name not in parsed or not parsed[name].value for name in ("auth_token", "ct0")):
            raise HTTPException(400, "The X Cookie header must contain auth_token and ct0")
        cookies = [
            {"name": name, "value": cookie.value, "domain": ".x.com", "path": "/",
             "expires": -1, "httpOnly": name == "auth_token", "secure": True, "sameSite": "Lax"}
            for name, cookie in parsed.items()
        ]
        text = json.dumps({"cookies": cookies, "origins": []})
        path = managed_child(auth_dir / "twitter_cli_storage_state.json", data_root)
        updates = {"twitter_storage_state_path": str(path)}
    atomic_write_text(path, text.rstrip() + "\n")
    patch_runtime_settings(updates)
