"""Task management API routes.

Thin HTTP layer — all business logic lives in core.pipeline, core.queue,
core.database, and core.events.

IMPORTANT: Fixed routes (/stats, /events, /history) MUST be defined BEFORE
the /{task_id} catch-all, otherwise FastAPI tries to parse "events" as a UUID.
"""

import asyncio
import json
import logging
import re
from datetime import datetime
from functools import partial
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from app.core.atomic_file import atomic_write_text
from app.core.database import get_task_store
from app.core.events import get_event_bus
from app.core.paths import managed_staged_file
from app.core.public_urls import UnsafeURLError, validate_public_http_url
from app.core.pipeline import (
    PIPELINE_STEPS,
    PipelineStep,
    _clean_source_path,
    _looks_like_local_path,
    create_task_dir,
    pipeline_steps_schema,
)
from app.core.queue import CheckpointStep, get_task_queue, task_is_read_only
from app.core.security import filesystem_access_allowed
from app.core.settings import get_runtime_settings
from app.core.source_resolver import local_media_type, resolve_source_flow
from app.core.workspace_lifecycle import run_in_thread
from app.models import Task, TaskBatchCreate, TaskCreate, TaskStatus
from app.models.task import TaskImportItem, TaskImportResponse

router = APIRouter(prefix="/tasks", tags=["tasks"])
logger = logging.getLogger(__name__)


def _validate_public_http_url(url: str) -> None:
    """Validate URL task sources before they reach downloader backends."""
    # The source resolver accepts pasted BV identifiers with an accidental
    # https:// prefix. It fetches the official Bilibili API, never this host.
    bvid = re.fullmatch(r"https?://(BV[0-9A-Za-z]{10})/?", url)
    if bvid:
        url = f"https://www.bilibili.com/video/{bvid.group(1)}"
    try:
        validate_public_http_url(url)
    except UnsafeURLError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---------------------------------------------------------------------------
# Fixed-path routes (BEFORE /{task_id} to avoid route conflicts)
# ---------------------------------------------------------------------------


def _prepare_task(task_create: TaskCreate, request: Request, source: str) -> tuple[Task, dict]:
    """Apply the same access checks and initial flow to every task entry point."""
    runtime = get_runtime_settings()
    from app.core.workflow import snapshot_workflow
    from pydantic import ValidationError
    try:
        options = snapshot_workflow(task_create.options, runtime)
    except ValidationError as exc:
        raise HTTPException(422, detail="Invalid workflow options") from exc
    count = options.get("num_speakers")
    if count is not None:
        if isinstance(count, str) and count.isdecimal() and len(count) <= 2:
            count = int(count)
        if type(count) is not int or not 1 <= count <= 32:
            raise HTTPException(422, detail="说话人数应为 1 到 32 的整数，自动判断时请留空")
        options["num_speakers"] = count
    from app.core.remote_execution import KEY
    options.pop(KEY, None)
    if task_create.target_worker_id is not None:
        options[KEY] = {"target_worker_id": task_create.target_worker_id}
    if (
        _looks_like_local_path(source)
        and not filesystem_access_allowed(request, runtime)
        and managed_staged_file(source, runtime.data_root) is None
    ):
        raise HTTPException(status_code=403, detail="当前远程实例未开放本地路径任务提交。")
    task = Task(
        task_type=task_create.task_type,
        source=source,
        options=options,
        webhook_url=task_create.webhook_url,
        status=TaskStatus.QUEUED,
        current_step=PipelineStep.DOWNLOAD,
        message="等待处理...",
        steps=[s["id"] for s in PIPELINE_STEPS],
        completed_steps=[],
    )

    if source.lower().startswith(("http://", "https://")):
        _validate_public_http_url(source)

    if _looks_like_local_path(source):
        title = Path(source).stem
        media_type = local_media_type(source)
    else:
        title = str(task.id)
        media_type = "unknown"

    source_flow = resolve_source_flow(
        source,
        prefer_platform_subtitles=True,
        force_asr=bool(task.options.get("force_asr", runtime.force_asr)),
        task_options=task.options,
    )
    task.flow = source_flow.snapshot(status="queued", current_step="resolve")
    task.platform = source_flow.platform
    task.content_subtype = source_flow.content_subtype

    from app.core.content_identity import new_content_key
    archive_id = str(task.id)
    task.options = {**task.options, 'archive_id': archive_id, 'content_key': new_content_key(source, archive_id)}
    metadata = {
        'archive_id': archive_id,
        'content_key': task.options['content_key'],
        "title": title,
        "source_url": source,
        "source_type": source_flow.source_type,
        "platform": source_flow.platform,
        "content_subtype": source_flow.content_subtype,
        "flow_id": source_flow.flow_id,
        "media_type": media_type,
        "status": "queued",
    }
    return task, metadata


def _initialize_task(task: Task, *, metadata: dict) -> None:
    task_dir = create_task_dir(task.id, metadata["title"])
    task.result = {"output_dir": str(task_dir)}
    # This is a new directory with no DB artifact mirror yet. Notify the index
    # only after the task transaction commits, and avoid nested artifact/DB locks.
    atomic_write_text(
        task_dir / "metadata.json", json.dumps(metadata, indent=2, ensure_ascii=False),
    )


@router.post("", response_model=Task)
async def create_task(task_create: TaskCreate, request: Request):
    """Create a new processing task and submit it to the queue."""
    return await _create_task(task_create, request)


async def _create_task(
    task_create, request, *, folder_id=None, explicit_folder=False, move_existing=False
):
    from app.services.ingestion.ytdlp import normalize_bilibili_source_url

    source = normalize_bilibili_source_url(_clean_source_path(task_create.source))
    task, metadata = await run_in_thread(_prepare_task, task_create, request, source)
    from app.core.task_import import detect_import_collection
    from app.core.database import task_write_transaction, _save_task_row
    from app.core.library import assign_import
    if not explicit_folder:
        await run_in_thread(detect_import_collection, source)
    _initialize_task(task, metadata=metadata)

    store = get_task_store()
    try:
        with task_write_transaction() as conn:
            _save_task_row(conn, task)
            try:
                assign_import(conn, task.options['content_key'], folder_id,
                              explicit=explicit_folder, move_existing=move_existing)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
    except BaseException:
        task_dir = Path(task.result['output_dir'])
        (task_dir / 'metadata.json').unlink(missing_ok=True)
        task_dir.rmdir()
        raise
    store._archive_changed(task)

    queue = get_task_queue()
    await queue.submit(task.id)

    return task


@router.post("/batch", response_model=list[Task])
async def create_tasks_batch(batch_create: TaskBatchCreate, request: Request):
    """Create multiple tasks with one shared option set."""
    from app.core.archive_index import source_key
    from app.core.database import task_write_transaction
    from app.core.library import require_folder
    from app.services.ingestion.ytdlp import normalize_bilibili_source_url

    normalized_sources = [
        normalize_bilibili_source_url(_clean_source_path(source)) for source in batch_create.sources
    ]
    for source in normalized_sources:
        if source.lower().startswith(("http://", "https://")):
            await run_in_thread(_validate_public_http_url, source)
    try:
        if batch_create.folder_id is not None:
            with task_write_transaction() as conn:
                require_folder(conn, batch_create.folder_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    destinations, errors = await _collection_destinations(batch_create)
    if errors:
        raise HTTPException(400, list(errors.values()))

    tasks_created: list[Task] = []
    for source in normalized_sources:
        key = source_key(source) if destinations else None
        tasks_created.append(
            await _create_task(
                TaskCreate(
                    task_type=batch_create.task_type,
                    source=source,
                    options=batch_create.options,
                    webhook_url=batch_create.webhook_url,
                    target_worker_id=batch_create.target_worker_id,
                ),
                request,
                folder_id=destinations.get(key, batch_create.folder_id),
                explicit_folder=(
                    "folder_id" in batch_create.model_fields_set or key in destinations
                ),
                move_existing=batch_create.move_existing,
            )
        )
    return tasks_created


async def _collection_destinations(
    batch_create: TaskBatchCreate,
) -> tuple[dict[str, str], dict[str, str]]:
    from app.core.library import get_library_service
    from app.core.task_import import normalize_import_source
    from app.services.ingestion.platform.bilibili.collection import inspect_bilibili_collection

    destinations, errors = {}, {}
    for selection in batch_create.collection_folders:
        if not selection.create_folder:
            continue
        try:
            normalized_collection = await run_in_thread(normalize_import_source, selection.source)
            await run_in_thread(_validate_public_http_url, normalized_collection)
            collection = await run_in_thread(inspect_bilibili_collection, normalized_collection)
            folder = await run_in_thread(get_library_service().register_collection, collection, create=True)
            for member in collection.get('items') or []:
                if member.get('content_key'):
                    destinations[member['content_key']] = folder['id']
        except Exception as exc:
            errors[selection.source] = str(exc)
    return destinations, errors


@router.post("/import", response_model=TaskImportResponse)
async def import_tasks(batch_create: TaskBatchCreate, request: Request):
    """Import selected sources with per-item results and submit-time deduplication."""
    from app.core.archive_index import source_key
    from app.core.archive_sync import get_archive_sync_service
    from app.core.task_import import import_task, normalize_import_source, detect_import_collection

    await run_in_thread(get_archive_sync_service().flush_changes)
    items: list[TaskImportItem] = []
    seen: dict[str, TaskImportItem] = {}
    selected_collection_destinations, collection_errors = await _collection_destinations(
        batch_create
    )
    create_collection_errors = list(collection_errors.values())
    inspected_bvs = set()
    for source in batch_create.sources:
        content_key = None
        item = None
        try:
            normalized = await run_in_thread(normalize_import_source, source)
            content_key = source_key(normalized)
            if (
                "folder_id" not in batch_create.model_fields_set
                and content_key not in selected_collection_destinations
                and content_key and content_key.startswith("bilibili:")
            ):
                bv = content_key.split(':')[1]
                if bv not in inspected_bvs:
                    inspected_bvs.add(bv)
                    detection_error = await run_in_thread(detect_import_collection, normalized)
                    if detection_error:
                        collection_errors[source] = detection_error
            task, metadata = await run_in_thread(_prepare_task, TaskCreate(
                task_type=batch_create.task_type, source=normalized,
                options=batch_create.options, webhook_url=batch_create.webhook_url,
                target_worker_id=batch_create.target_worker_id,
            ), request, normalized)
            request_key = content_key or normalized
            if request_key in seen:
                previous = seen[request_key]
                item = previous.model_copy(update={
                    "source": source,
                    "outcome": "reused" if previous.outcome == "created" else previous.outcome,
                    "reason": "duplicate_in_request",
                })
            else:
                item = await run_in_thread(
                    import_task, task, partial(_initialize_task, metadata=metadata),
                    folder_id=(selected_collection_destinations.get(content_key)
                               if content_key in selected_collection_destinations else batch_create.folder_id),
                    explicit_folder=('folder_id' in batch_create.model_fields_set
                                     or content_key in selected_collection_destinations),
                    move_existing=batch_create.move_existing,
                )
                item.source = source
                seen[request_key] = item
                if item.outcome == "created":
                    queue = get_task_queue()
                    try:
                        await queue.submit(item.task.id)
                    except Exception as exc:
                        task_id = item.task.id
                        if (task_id not in queue.get_queue_snapshot()
                                and task_id not in queue.active_task_ids):
                            # A regular notification error is retryable through
                            # the existing resume action. Process interruption
                            # (BaseException) instead leaves QUEUED for startup.
                            message = f"入队失败，可重试此任务：{exc}"
                            store = get_task_store()
                            store.update_status(
                                task_id, TaskStatus.FAILED, error=message, message=message,
                            )
                            from app.core.pipeline import update_metadata_status
                            update_metadata_status(
                                Path(item.task.result["output_dir"]), "failed",
                            )
                            item.task = store.get(task_id)
                            item.outcome = "failed"
                            item.reason = "queue_notification_failed"
                            item.error = message
                        else:
                            logger.warning(
                                "Task %s was enqueued, but notification failed: %s", task_id, exc,
                            )
        except Exception as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            item = TaskImportItem(
                source=source, content_key=content_key, outcome="failed", error=str(detail),
            )
        if source in collection_errors:
            item.folder_error = collection_errors[source]
        elif create_collection_errors:
            item.folder_error = '; '.join(create_collection_errors)
        items.append(item)
    return TaskImportResponse(items=items)


@router.get("", response_model=list[Task])
async def list_tasks(
    status: TaskStatus | None = None,
    statuses: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """List tasks with optional filtering."""
    if limit < 1 or limit > 10000:
        raise HTTPException(400, "limit must be between 1 and 10000")
    if offset < 0:
        raise HTTPException(400, "offset must be non-negative")
    parsed_statuses: list[str] | None = None
    if statuses:
        parsed_statuses = [item.strip() for item in statuses.split(",") if item.strip()]
        valid = {item.value for item in TaskStatus}
        unknown = [item for item in parsed_statuses if item not in valid]
        if unknown:
            raise HTTPException(400, f"Unknown task statuses: {', '.join(unknown)}")
    store = get_task_store()
    return store.list(
        status=status.value if status else None,
        statuses=parsed_statuses,
        limit=limit,
        offset=offset,
    )


@router.get("/stats")
async def get_stats():
    """Get task count statistics."""
    store = get_task_store()
    return store.stats()


@router.get("/steps")
async def get_pipeline_steps():
    """Return canonical pipeline step ids, names, and order."""
    return {"steps": pipeline_steps_schema()}


@router.get("/events")
async def stream_all_events():
    """SSE stream for ALL task events (global dashboard)."""
    bus = get_event_bus()
    q = bus.subscribe_global()

    async def event_generator():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=30.0)
                    yield event.to_sse()
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            await bus.unsubscribe_global(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/history/stats")
async def get_history_stats():
    """Get history statistics (tasks in terminal states)."""
    store = get_task_store()
    return store.stats()


@router.get("/history")
async def get_history(status: str | None = None, limit: int = 50, offset: int = 0):
    """Get task history (completed/failed/cancelled)."""
    store = get_task_store()
    if status:
        tasks = store.list(status=status, limit=limit, offset=offset)
    else:
        completed = store.list(status="completed", limit=limit, offset=offset)
        failed = store.list(status="failed", limit=limit, offset=offset)
        cancelled = store.list(status="cancelled", limit=limit, offset=offset)
        tasks = sorted(
            completed + failed + cancelled,
            key=lambda t: t.created_at,
            reverse=True,
        )[:limit]
    return {
        "stats": store.stats(),
        "tasks": tasks,
    }


@router.get("/{task_id}/timeline")
async def get_task_timeline(task_id: UUID, limit: int = 1000):
    """Return persisted timeline events for a task."""
    store = get_task_store()
    task = store.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    return {"task_id": str(task_id), "events": store.list_events(task_id, limit=limit)}


# ---------------------------------------------------------------------------
# Dynamic-path routes (/{task_id} AFTER all fixed paths)
# ---------------------------------------------------------------------------


@router.get("/{task_id}", response_model=Task)
async def get_task(task_id: UUID):
    """Get task by ID."""
    store = get_task_store()
    task = store.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    return task


@router.post("/{task_id}/cancel")
async def cancel_task(task_id: UUID):
    """Cancel a pending, queued, paused, or running task."""
    queue = get_task_queue()
    if await queue.cancel(task_id):
        return {"message": "Cancelled", "task_id": str(task_id)}

    store = get_task_store()
    task = store.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    raise HTTPException(400, f"Cannot cancel task in status: {task.status}")


@router.post("/{task_id}/pause")
async def pause_task(task_id: UUID):
    """Pause a queued or running task while keeping checkpointed outputs."""
    queue = get_task_queue()
    if await queue.pause(task_id):
        return {"message": "Paused", "task_id": str(task_id)}

    store = get_task_store()
    task = store.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    raise HTTPException(400, f"Cannot pause task in status: {task.status}")


@router.post("/{task_id}/resume")
async def resume_task(task_id: UUID):
    """Resume a paused or failed task from its checkpoint."""
    queue = get_task_queue()
    if await queue.resume(task_id):
        return {"message": "Resumed", "task_id": str(task_id)}

    store = get_task_store()
    task = store.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    if task_is_read_only(task):
        raise HTTPException(409, "同步归档为只读记录，无法在本机重新执行")
    raise HTTPException(400, f"Cannot resume task in status: {task.status}")


class CheckpointRerunRequest(BaseModel):
    from_step: CheckpointStep | None = None
    summary_focus: str | None = Field(default=None, max_length=600)
    workflow: dict[str, bool] | None = None


@router.post("/{task_id}/checkpoint-rerun")
async def checkpoint_rerun_task(
    task_id: UUID, body: CheckpointRerunRequest | None = Body(default=None)
):
    """Rerun a task in place from durable checkpointed files."""
    queue = get_task_queue()
    try:
        options = body.model_dump(exclude_none=True) if body else {}
        if await queue.rerun_from_checkpoint(task_id, **options):
            return {"message": "Checkpoint rerun queued", "task_id": str(task_id)}
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    store = get_task_store()
    task = store.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    if task_is_read_only(task):
        raise HTTPException(409, "同步归档为只读记录，无法在本机重新执行")
    raise HTTPException(400, f"Cannot checkpoint-rerun task in status: {task.status}")


@router.post("/{task_id}/full-rerun")
async def full_rerun_task(task_id: UUID):
    """Restart processing in the original archive directory."""
    if await get_task_queue().rerun_full(task_id):
        return {"message": "Full rerun queued", "task_id": str(task_id)}
    task = get_task_store().get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    if task_is_read_only(task):
        raise HTTPException(409, "同步归档为只读记录，无法在本机重新执行")
    raise HTTPException(400, "请等待任务停止后再完整重做")


@router.delete("/{task_id}")
async def delete_task(task_id: UUID):
    """Delete a task and its output directory when it is under data_root."""
    queue = get_task_queue()
    from app.core.archive_lifecycle import ArchiveBusyError
    try:
        result = await queue.delete(task_id)
    except ArchiveBusyError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"Task deletion pending: {exc}") from exc
    if result is not None:
        return {"message": "Deleted", "task_id": str(task_id), **result}
    raise HTTPException(404, "Task not found")


@router.get("/{task_id}/events")
async def stream_task_events(task_id: UUID):
    """SSE stream for a specific task's events."""
    store = get_task_store()
    task = store.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")

    bus = get_event_bus()
    q = bus.subscribe_task(task_id)

    async def event_generator():
        try:
            # Send full progress snapshot so newly-connected clients can rebuild
            # UI state without waiting for the next live event. This matters
            # when the user navigates away from the result page and back during
            # processing — otherwise pipeline step state appears to "reset"
            # until the next step transition fires.
            snapshot = json.dumps(
                {
                    "task_id": str(task_id),
                    "type": "snapshot",
                    "timestamp": datetime.now().isoformat(),
                    "data": {
                        "status": task.status,
                        "progress": task.progress,
                        "message": task.message or "",
                        "current_step": task.current_step,
                        "completed_steps": task.completed_steps,
                        "flow": task.flow,
                        "error": task.error,
                    },
                },
                ensure_ascii=False,
            )
            yield f"data: {snapshot}\n\n"

            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=30.0)
                    yield event.to_sse()
                    if event.event_type in ("completed", "failed", "cancelled", "deleted"):
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            await bus.unsubscribe_task(task_id, q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.delete("/history/{task_id}")
async def delete_history_entry(task_id: str):
    """Use the same removal semantics as the task endpoint."""
    return await delete_task(UUID(task_id))
