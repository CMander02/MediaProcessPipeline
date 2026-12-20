"""Desktop-initiated polling; the server never needs an inbound desktop port."""

import asyncio
import logging
from contextlib import suppress
from pathlib import Path

import httpx

from app.core import remote_execution as execution
from app.core.database import get_task_store
from app.core.network import remote_httpx_client_kwargs
from app.core.paths import get_workspace_paths
from app.core.queue import get_task_queue
from app.core.settings import get_runtime_settings
from app.core.workspace_lifecycle import run_in_thread, uses_workspace
from app.models import Task, TaskStatus
from app.services.remote_archive_upload import RemoteArchiveUploadService, _normalized_server_url

logger = logging.getLogger(__name__)


class RemoteTaskWorker:
    def __init__(self):
        self.runner = None

    async def start(self):
        if self.runner is None:
            execution.server_started()
            self.runner = asyncio.create_task(self.run(), name="remote-task-worker")

    async def stop(self):
        if self.runner is not None:
            self.runner.cancel()
            with suppress(asyncio.CancelledError):
                await self.runner
            self.runner = None

    async def run(self):
        while True:
            try:
                for task_id in execution.fallbacks():
                    await get_task_queue().submit(task_id)
                settings = get_runtime_settings()
                if settings.remote_execution_worker_enabled:
                    await self.tick(settings)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Remote task polling failed: %s", exc)
            await asyncio.sleep(10)

    @uses_workspace
    async def tick(self, settings):
        await run_in_thread(execution.host_capabilities)
        server = _normalized_server_url(settings.remote_server_url)
        store = get_task_store()
        queue = get_task_queue()
        identity = {
            "worker_id": execution.worker_identity(settings),
            **execution.worker_metadata(settings),
        }
        headers = {"Authorization": f"Bearer {settings.remote_api_token}",
                   "User-Agent": "MPP-Task-Worker/1", "X-Requested-With": "MPP-Remote-Sync"}
        async with httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(60, connect=15),
            follow_redirects=False,
            **await run_in_thread(remote_httpx_client_kwargs, server),
        ) as client:
            async def poll(**fields):
                response = await client.post(
                    server + "/api/execution/poll", json={**identity, **fields}
                )
                response.raise_for_status()
                return response.json()

            async def refresh(uploading=None):
                # Persisted attempts are the source of truth after reconnect.
                # Validate each before resuming it, including queued downloads.
                attempts = {}
                completed = []
                candidates = store.find_remote_origin_tasks(server)
                for task in sorted(candidates, key=lambda t: t.created_at):
                    if RemoteArchiveUploadService._already_uploaded(task, server):
                        continue
                    attempt = task.options[execution.ORIGIN]["attempt"]
                    if task.id == uploading:
                        attempts[task.id] = attempt
                        continue
                    state = task.model_dump(
                        mode="json",
                        include={
                            "id",
                            "status",
                            "progress",
                            "current_step",
                            "completed_steps",
                            "message",
                            "error",
                        },
                    )
                    state["attempt"] = attempt
                    payload = await poll(state=state, capacity=False)
                    if await self._apply_command(task, payload.get("command"), store, queue):
                        attempts[task.id] = attempt
                        if task.status == TaskStatus.COMPLETED:
                            completed.append((task, state))
                returning = len(completed) + int(uploading in attempts)
                await self._fill_download_slots(
                    poll, attempts, queue, settings, server, client, returning
                )
                return completed

            upload_error = None
            for task, state in await refresh():
                current = store.get(task.id)
                if (
                    not current
                    or current.options.get(execution.ORIGIN, {}).get("settled")
                    or current.status != TaskStatus.COMPLETED
                    or current.options.get(execution.ORIGIN, {}).get("attempt") != state["attempt"]
                ):
                    continue
                try:
                    uploader = RemoteArchiveUploadService()
                    output = uploader._archive_dir(current, Path(settings.data_root).resolve())
                    if output is None:
                        raise ValueError("Completed remote task has no archive")
                    await self.upload_result(
                        uploader,
                        current,
                        output,
                        server,
                        settings,
                        store,
                        client,
                        state,
                        refresh=refresh,
                    )
                except Exception as exc:
                    # Leave the attempt unsettled for retry, but let other
                    # completed tasks commit their own archives in this tick.
                    upload_error = exc
            if upload_error:
                raise upload_error

    @staticmethod
    async def _apply_command(task, command, store, queue):
        current = store.get(task.id)
        if not current or current.options.get(execution.ORIGIN) != task.options[execution.ORIGIN]:
            return False
        if command != "processing":
            if current.status in {TaskStatus.QUEUED, TaskStatus.PROCESSING}:
                if command == "paused":
                    await queue.pause(task.id)
                else:
                    await queue.cancel(task.id)
            current = store.get(task.id)
            if current and current.options.get(execution.ORIGIN) == task.options[execution.ORIGIN]:
                current.options[execution.ORIGIN]["settled"] = True
                store.save(current)
            return False
        if (current.status in {TaskStatus.QUEUED, TaskStatus.PROCESSING}
                and task.id not in queue.active_task_ids
                and task.id not in queue.get_queue_snapshot()):
            await queue.submit(task.id)
        return True

    async def _fill_download_slots(
        self, poll, attempts, queue, settings, server, client, returning,
    ):
        limit = max(1, min(execution.MAX_PREFETCH_DOWNLOADS, settings.max_download_concurrency))
        idle = not attempts and not queue.active_task_ids and not queue.pending_count
        if not idle:
            # Reserve room for local downloads. Bound downloaded items waiting
            # for compute even when the server has hundreds of queued URLs.
            # A completed archive may be waiting for an upload retry. It still
            # owns a server attempt but no longer uses a download slot.
            in_compute = getattr(queue, "gpu_task_id", None) in attempts
            limit = min(
                limit - getattr(queue, "download_count", 0),
                limit - len(attempts) + int(in_compute) + returning,
                execution.MAX_PREFETCH_DOWNLOADS + 1 - len(attempts),
            )
            if limit <= 0 and not attempts:
                await poll(state=None, capacity=False)  # still advertise the node
        for _ in range(limit):
            fields = {} if idle else {"prefetch_attempts": list(attempts.values())}
            payload = await poll(state=None, capacity=idle, **fields)
            if not payload.get("task"):
                break
            assigned = Task.model_validate(payload["task"])
            if assigned.id in attempts:
                break
            if not idle and not assigned.source.lower().startswith(("http://", "https://")):
                raise ValueError("Prefetch requires a URL task")
            await self.accept(assigned, server, client, settings)
            attempts[assigned.id] = assigned.options[execution.KEY]["attempt"]
            idle = False

    async def upload_result(
        self, uploader, task, output, server, settings, store, client, state, *, refresh=None,
    ):
        keep_server_media = task.options.get("keep_server_media")
        if isinstance(keep_server_media, bool):
            settings = settings.model_copy(update={"remote_sync_include_media": keep_server_media})
        upload = asyncio.create_task(uploader._upload(task, output, server, settings, store))
        try:
            while not upload.done():
                await asyncio.wait({upload}, timeout=10)
                if upload.done():
                    break
                response = await client.post(server + "/api/execution/poll", json={
                    "worker_id": execution.worker_identity(settings), **execution.worker_metadata(settings), "capacity": False,
                    "state": {**state, "message": "正在回传归档"}})
                response.raise_for_status()
                if response.json().get("command") != "processing":
                    return
                if refresh is not None:
                    await refresh(uploading=task.id)
            await upload
        finally:
            if not upload.done():
                upload.cancel()
                with suppress(asyncio.CancelledError):
                    await upload

    async def accept(self, assigned, server, client, settings):
        store = get_task_store()
        marker = assigned.options[execution.KEY]
        existing = store.get(assigned.id)
        origin = {"server_url": server, "attempt": marker["attempt"]}
        if existing:
            previous = existing.options.get(execution.ORIGIN, {})
            if previous.get("server_url") != server:
                raise ValueError("Remote task conflicts with an existing local task")
            if previous.get("attempt") == marker["attempt"]:
                return
            if existing.status in {TaskStatus.QUEUED, TaskStatus.PROCESSING}:
                await get_task_queue().cancel(existing.id)
        source = assigned.source
        if not source.lower().startswith(("http://", "https://")):
            directory = get_workspace_paths(settings.data_root).temporary("remote_execution") / str(assigned.id)
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / ("source" + Path(source).suffix)
            part = target.with_suffix(target.suffix + ".part")
            try:
                async with client.stream("GET", server + f"/api/execution/tasks/{assigned.id}/source",
                    params={"worker_id": execution.worker_identity(settings), "attempt": marker["attempt"]},
                    timeout=httpx.Timeout(3600, connect=15)) as response:
                    response.raise_for_status()
                    with part.open("wb") as output:
                        async for chunk in response.aiter_bytes():
                            output.write(chunk)
                part.replace(target)
            finally:
                part.unlink(missing_ok=True)
            source = str(target)
        options = {key: value for key, value in assigned.options.items()
                   if key not in {execution.KEY, execution.ORIGIN, "output_dir", "audio_path", "upload_dir"}}
        options[execution.ORIGIN] = origin
        local = Task(id=assigned.id, task_type=assigned.task_type, source=source,
            options=options, status=TaskStatus.QUEUED, created_at=assigned.created_at,
            steps=assigned.steps, platform=assigned.platform, content_subtype=assigned.content_subtype)
        from app.api.routes.tasks import _initialize_task
        _initialize_task(local, metadata={"title": Path(source).stem if "://" not in source else str(local.id),
            "archive_id": str(local.id), "content_key": options.get("content_key"),
            "source_url": assigned.source, "status": "queued", "platform": assigned.platform})
        store.save(local)
        await get_task_queue().submit(local.id)


_service = None


def get_remote_task_worker():
    global _service
    if _service is None:
        _service = RemoteTaskWorker()
    return _service
