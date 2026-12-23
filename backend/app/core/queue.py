"""Async task queue: parallel downloads, serial per-task GPU pipeline.

New URL tasks enter a download queue consumed by N concurrent download workers
(I/O-bound, configurable via settings.max_download_concurrency, default 2).
Local files and browser uploads need no network download, so they skip the
download queue and go straight to the GPU queue.

A single GPU worker runs one task at a time and always finishes a task's
post-processing (polish/analyze/archive) before starting the next task's
transcription, so each task completes end-to-end as early as possible instead
of waiting for every queued transcription.

On backend restart, tasks that already completed DOWNLOAD are restored
directly into the GPU queue so they skip re-downloading.
"""

import asyncio
import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Coroutine, Literal
from uuid import UUID

from app.core.database import get_task_store
from app.core.events import TaskEvent, get_event_bus
from app.core.logging_setup import (
    log_event,
    reset_context,
    set_task_context,
    set_worker_context,
    task_id_var,
    worker_var,
)
from app.core.pipeline_steps.sources import _looks_like_local_path
from app.core.workflow import SINGLE_OUTPUTS
from app.models.task import Task, TaskStatus, TaskType

logger = logging.getLogger(__name__)

CheckpointStep = Literal["speaker_review", "polish", "analyze", "summary", "mindmap", "detail"]
_CHECKPOINT_PREREQUISITES = {
    "speaker_review": ["download", "separate", "transcribe"],
    "polish": ["download", "separate", "transcribe", "speaker_review"],
    "analyze": ["download", "separate", "transcribe", "speaker_review", "polish"],
    **{
        name: ["download", "separate", "transcribe", "speaker_review", "polish"]
        for name in SINGLE_OUTPUTS
    },
}
_ANALYSIS_OUTPUTS = (
    "summary.md", "summary.json", "mindmap.md", "mindmap.json", "detail.md", "analysis.json",
    "content_selection.json",
)
_POLISH_OUTPUTS = (
    "transcript_polished.srt",
    "transcript_polished.md",
    "transcript_lineage.json",
    "polish.checkpoint.json",
)
_SPEAKER_OUTPUTS = (
    "speaker_review.json",
    "subtitle_speakers.json",
    "speaker_identity.json",
    "speaker_quality.json",
    "speaker_review.checkpoint.json",
    "subtitle_speakers.checkpoint.json",
    "speaker_identity.checkpoint.json",
    "identity_evidence.checkpoint.json",
    "participant_evidence.json",
    "speaker_repair.checkpoint.json",
    "speaker_repair.preview.json",
)


def _checkpoint_outputs(task_dir: Path, from_step: CheckpointStep) -> list[Path]:
    if from_step in SINGLE_OUTPUTS:
        return []
    filenames = _ANALYSIS_OUTPUTS
    if from_step != "analyze":
        filenames += _POLISH_OUTPUTS
    if from_step == "speaker_review":
        filenames += _SPEAKER_OUTPUTS
    paths = [task_dir / name for name in filenames]
    if any(path.is_symlink() or (path.exists() and not path.is_file()) for path in paths):
        raise ValueError("A generated artifact is not a regular file")
    return paths


def finish_checkpoint_cleanup(task: Task) -> None:
    from app.core.artifacts import _write_lock
    from app.core.database import _save_task_row, task_write_transaction
    from app.core.paths import managed_child
    from app.core.settings import get_runtime_settings

    result = dict(task.result or {})
    if not result.pop("_checkpoint_cleanup_pending", False):
        return
    task_dir = managed_child(result["output_dir"], get_runtime_settings().data_root)
    with _write_lock, task_write_transaction() as conn:
        paths = _checkpoint_outputs(task_dir, result["_checkpoint_rerun_from"])
        for path in paths:
            path.unlink(missing_ok=True)
        conn.executemany(
            "DELETE FROM task_artifacts WHERE task_id=? AND filename=?",
            [(str(task.id), path.name) for path in paths],
        )
        _save_task_row(conn, task.model_copy(update={"result": result}))
    task.result = result


def task_is_read_only(task: Task) -> bool:
    return task.options.get("read_only") is True and bool(task.options.get("_remote_pull"))


def _flush_gpu_models(*, force: bool = False) -> None:
    """Release GPU models when VRAM is constrained or shutdown is forced."""
    import gc

    from app.core.compute_device import supports_model_residency

    keep_resident = not force and supports_model_residency(probe=False)
    try:
        from app.services.preprocessing.uvr import get_uvr_service, release_uvr_service

        if get_uvr_service()._separator is not None:
            log_event(logger, logging.INFO, "gpu.uvr.release")
            release_uvr_service()
    except Exception as e:
        log_event(logger, logging.WARNING, "gpu.uvr.release_failed", error=e)
    if keep_resident:
        log_event(logger, logging.INFO, "gpu.models.kept_resident", reason="vram_budget_sufficient")
        return
    try:
        from app.services.recognition import release_asr_models

        release_asr_models()
    except Exception as e:
        log_event(logger, logging.WARNING, "gpu.asr.release_failed", error=e)
    try:
        import sys

        # A cloud-only worker must not import PyTorch just to empty an unused cache.
        torch = sys.modules.get("torch")
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
            log_event(logger, logging.INFO, "gpu.cuda_cache.cleared")
    except Exception as e:
        log_event(logger, logging.WARNING, "gpu.cuda_cache.clear_failed", error=e)
    try:
        gc.collect()
        log_event(logger, logging.INFO, "runtime.gc.collected")
    except Exception:
        pass
    try:
        from app.services.analysis.local_llm_runtime import release_local_llm_runtime

        release_local_llm_runtime()
    except Exception as e:
        log_event(logger, logging.WARNING, "gpu.local_llm.release_failed", error=e)


def _release_transcription_models(*, force: bool = False) -> None:
    """Release ASR and UVR models before post-processing unless VRAM allows residency."""
    from app.core.compute_device import supports_model_residency

    try:
        from app.services.preprocessing.uvr import release_uvr_service

        release_uvr_service()
    except Exception as e:
        log_event(logger, logging.WARNING, "gpu.uvr.release_failed", error=e)
    if not force and supports_model_residency(probe=False):
        return
    try:
        from app.services.recognition import release_asr_models

        release_asr_models()
    except Exception as e:
        log_event(logger, logging.WARNING, "gpu.asr.release_failed", error=e)


def _release_local_llm_runtime(*, force: bool = False) -> None:
    """Release the managed llama.cpp process unless VRAM allows residency."""
    from app.core.compute_device import supports_model_residency

    if not force and supports_model_residency(probe=False):
        return
    try:
        from app.services.analysis.local_llm_runtime import release_local_llm_runtime

        release_local_llm_runtime()
    except Exception as e:
        log_event(logger, logging.WARNING, "gpu.local_llm.release_failed", error=e)


def _needs_download_queue(task: Any) -> bool:
    """Whether the task must pass through a download worker.

    URL pipeline tasks need a network download; local files and browser
    uploads only need a fast local move, so they go straight to the GPU
    queue. Non-pipeline tasks (recognition/preprocessing/analysis) have no
    download step at all and would otherwise occupy a download worker for
    their whole runtime.
    """
    if task.options.get("speaker_repair", {}).get("status") in {"queued", "running"}:
        return False
    if task.task_type == TaskType.INGESTION:
        return True
    if task.task_type != TaskType.PIPELINE:
        return False
    source = str(task.source or "")
    return not (source.startswith("upload://") or _looks_like_local_path(source))


class TaskQueue:
    """Three-stage queue: parallel download, serial per-task transcription + post-processing."""

    def __init__(self):
        self._download_queue: asyncio.Queue[UUID] = asyncio.Queue()
        self._gpu_queue: asyncio.Queue[UUID] = asyncio.Queue()
        self._postprocess_queue: asyncio.Queue[UUID] = asyncio.Queue()

        self._download_worker_tasks: list[asyncio.Task] = []
        self._gpu_worker_task: asyncio.Task | None = None

        # Pipeline calls accept (task_id, download_worker_call, stop_after_transcribe).
        self._pipeline_fn: Callable[..., Coroutine[Any, Any, None]] | None = None

        self._active_download_ids: set[UUID] = set()
        self._compute_ready = asyncio.Event()
        self._active_gpu_id: UUID | None = None
        self._running_tasks: dict[UUID, asyncio.Task] = {}
        self._run_finished: dict[UUID, asyncio.Event] = {}
        self._running = False

        # Exposed so pipeline.py can acquire it around GPU-heavy steps.
        # Always Semaphore(1) — one task on GPU at a time.
        self.gpu_semaphore = asyncio.Semaphore(1)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def current_task_id(self) -> UUID | None:
        """Backwards-compat: return current GPU task (or any download task)."""
        return self._active_gpu_id or next(iter(self._active_download_ids), None)

    @property
    def active_task_ids(self) -> set[UUID]:
        ids = set(self._active_download_ids)
        if self._active_gpu_id:
            ids.add(self._active_gpu_id)
        return ids

    @property
    def gpu_task_id(self) -> UUID | None:
        """The task transcribing or post-processing now."""
        return self._active_gpu_id

    @property
    def download_task_ids(self) -> set[UUID]:
        return set(self._active_download_ids)

    @property
    def download_count(self) -> int:
        """Active and queued network work, independent of the compute backlog."""
        return len(self._active_download_ids) + self._download_queue.qsize()

    @property
    def pending_count(self) -> int:
        return (
            self._download_queue.qsize()
            + self._gpu_queue.qsize()
            + self._postprocess_queue.qsize()
        )

    def set_pipeline(self, fn: Callable[..., Coroutine[Any, Any, None]]) -> None:
        self._pipeline_fn = fn

    async def submit(self, task_id: UUID) -> None:
        """Enqueue a new task.

        URL sources go to the download queue; local files, browser uploads
        and non-download task types skip it and go straight to the GPU queue.
        """
        store = get_task_store()
        bus = get_event_bus()
        from app.core.library import task_is_deleting
        task = store.get(task_id)
        if task and task_is_read_only(task):
            raise ValueError("Pulled archive records are read-only")
        if task and task_is_deleting(task):
            raise ValueError('content_deleting')
        if task and task.task_type == TaskType.PIPELINE:
            from app.core.settings import get_runtime_settings
            from app.core.workflow import snapshot_workflow
            options = snapshot_workflow(task.options, get_runtime_settings())
            if options != task.options:
                task.options = options
                store.save(task)
        store.update_status(task_id, TaskStatus.QUEUED)
        await bus.publish(TaskEvent(task_id, "queued"))
        task = store.get(task_id)
        from app.core.remote_execution import defer

        if (
            task is not None
            and not (task.result or {}).get("_checkpoint_rerun_from")
            and defer(task)
        ):
            return
        t_token = set_task_context(str(task_id))
        try:
            if task is not None and (
                (task.result or {}).get("_checkpoint_rerun_from")
                or task.options.get("speaker_repair", {}).get("status") in {"queued", "running"}
            ):
                await self.advance_to_postprocess(task_id)
            elif task is not None and not _needs_download_queue(task):
                await self._gpu_queue.put(task_id)
                self._compute_ready.set()
                log_event(
                    logger,
                    logging.INFO,
                    "queue.gpu.enqueued",
                    reason="no_download_needed",
                    depth=self._gpu_queue.qsize(),
                )
            else:
                await self._download_queue.put(task_id)
                log_event(
                    logger,
                    logging.INFO,
                    "queue.download.enqueued",
                    depth=self._download_queue.qsize(),
                )
        finally:
            reset_context(t_token, task_id_var)

    async def _end_speaker_repair(self, task) -> bool:
        """A speaker repair works on finished content: stopping it returns the task to completed."""
        intent = task.options.get("speaker_repair") or {}
        if intent.get("status") not in {"queued", "running"} or "archive" not in set(task.completed_steps or []):
            return False
        for queue in (self._download_queue, self._gpu_queue, self._postprocess_queue):
            self._remove_from_queue(queue, task.id)
        store = get_task_store()
        task.options = {**task.options, "speaker_repair": {**intent, "status": "cancelled"}}
        task.status = TaskStatus.COMPLETED
        task.message = "已停止人物补全" if intent.get("mode") == "auto" else "已停止人物复核"
        task.progress = 1.0
        task.current_step = "archive"
        task.completed_at = datetime.now()
        task.error = None
        if task.flow:
            steps = [step.get("id") for step in task.flow.get("steps", []) if isinstance(step, dict)]
            task.flow = {**task.flow, "status": "completed", "progress": 1.0, "current_step": "archive",
                         "completed_steps": steps or task.flow.get("completed_steps", [])}
        task.result = {**(task.result or {}), "speaker_repair": {"status": "cancelled"}}
        store.save(task)
        if task.result.get("output_dir"):
            from app.core.pipeline import update_metadata_status
            update_metadata_status(Path(task.result["output_dir"]), "completed")
        running = self._running_tasks.get(task.id)
        if running:
            running.cancel()
        await get_event_bus().publish(TaskEvent(task.id, "completed", {"output_dir": task.result.get("output_dir")}))
        log_event(logger, logging.INFO, "task.speaker_repair.stopped")
        return True

    async def cancel(self, task_id: UUID) -> bool:
        store = get_task_store()
        task = store.get(task_id)
        if not task:
            return False
        if task.status not in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.PROCESSING, TaskStatus.PAUSED):
            return False
        if await self._end_speaker_repair(task):
            return True
        self._remove_from_queue(self._download_queue, task_id)
        self._remove_from_queue(self._gpu_queue, task_id)
        self._remove_from_queue(self._postprocess_queue, task_id)
        if (task.result or {}).get("_summary_origin"):
            from app.core.pipeline_steps.summary import restore_finished_archive

            running = self._running_tasks.get(task_id)
            if running:
                running.cancel()
            await restore_finished_archive(task)
            return True
        store.update_status(task_id, TaskStatus.CANCELLED, completed_at=datetime.now())
        if task.result and task.result.get("output_dir"):
            try:
                from pathlib import Path

                from app.core.pipeline import update_metadata_status
                update_metadata_status(Path(task.result["output_dir"]), "cancelled")
            except Exception:
                log_event(logger, logging.DEBUG, "task.metadata_status.update_failed", status="cancelled", exc_info=True)
        bus = get_event_bus()
        running = self._running_tasks.get(task_id)
        if running:
            running.cancel()
        else:
            await bus.publish(TaskEvent(task_id, "cancelled"))
        t_token = set_task_context(str(task_id))
        try:
            log_event(logger, logging.INFO, "task.cancelled")
        finally:
            reset_context(t_token, task_id_var)
        return True

    async def pause(self, task_id: UUID) -> bool:
        """Pause a queued or running task and keep its checkpointed outputs."""
        store = get_task_store()
        task = store.get(task_id)
        if not task:
            return False
        if task.status not in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.PROCESSING):
            return False
        # A repair has nothing worth pausing; stopping it keeps the finished task.
        if await self._end_speaker_repair(task):
            return True

        self._remove_from_queue(self._download_queue, task_id)
        self._remove_from_queue(self._gpu_queue, task_id)
        self._remove_from_queue(self._postprocess_queue, task_id)

        flow = task.flow
        if flow:
            flow = dict(flow)
            flow["status"] = "paused"
        store.update_status(
            task_id,
            TaskStatus.PAUSED,
            message="已暂停",
            flow=flow,
            completed_at=None,
        )
        if task.result and task.result.get("output_dir") and not task.result.get("_summary_origin"):
            try:
                from app.core.pipeline import update_metadata_status
                update_metadata_status(Path(task.result["output_dir"]), "paused")
            except Exception:
                log_event(logger, logging.DEBUG, "task.metadata_status.update_failed", status="paused", exc_info=True)

        running = self._running_tasks.get(task_id)
        if running:
            running.cancel()

        bus = get_event_bus()
        await bus.publish(TaskEvent(task_id, "paused", {"status": "paused", "message": "已暂停"}))
        t_token = set_task_context(str(task_id))
        try:
            log_event(logger, logging.INFO, "task.paused")
        finally:
            reset_context(t_token, task_id_var)
        return True

    async def resume(
        self, task_id: UUID, *, force: bool = False,
        from_step: CheckpointStep | None = None, workflow: dict[str, bool] | None = None,
        summary_focus: str | None = None,
    ) -> bool:
        """Resume a task by putting it back on the queue.

        Normal resume accepts paused/failed tasks. ``force=True`` is used by
        checkpoint rerun: completed tasks keep durable local artifacts and drop
        downstream completed steps so the pipeline recomputes analysis/archive.
        """
        store = get_task_store()
        task = store.get(task_id)
        resumable = {TaskStatus.PAUSED, TaskStatus.FAILED}
        if force:
            resumable.update({TaskStatus.CANCELLED, TaskStatus.COMPLETED})
        if not task or task_is_read_only(task) or task.status not in resumable:
            return False
        # Pause only requests cancellation. The old pipeline still owns its
        # checkpoint and cancellation status until its cleanup has finished.
        running = self._running_tasks.get(task_id)
        finished = self._run_finished.get(task_id)
        if running is not None:
            await asyncio.gather(asyncio.shield(running), return_exceptions=True)
            if finished is not None:
                await finished.wait()
            task = store.get(task_id)
            if not task or task_is_read_only(task) or task.status not in resumable:
                return False
        from app.core.library import task_is_deleting
        if task_is_deleting(task):
            return False

        if summary_focus is not None and from_step != "summary":
            raise ValueError("摘要侧重点仅适用于单独重写摘要")
        if from_step in SINGLE_OUTPUTS and workflow is not None:
            raise ValueError("单独生成内容时不能修改原任务的流程")
        if workflow is not None:
            from app.core.settings import get_runtime_settings
            from app.core.workflow import snapshot_workflow

            task.options = snapshot_workflow({
                **task.options, "workflow": {**(task.options.get("workflow") or {}), **workflow},
            }, get_runtime_settings())
        if from_step is not None:
            self._reset_checkpoint(task, from_step, summary_focus=summary_focus)
            await get_event_bus().publish(TaskEvent(task_id, "resumed", {"status": "queued"}))
            await self.advance_to_postprocess(task_id)
            return True
        if workflow is not None:
            store.save(task)

        completed_steps = task.completed_steps
        current_step = task.current_step
        progress = task.progress
        if force and task.status == TaskStatus.COMPLETED:
            completed_steps = self._checkpoint_completed_steps(task)
            current_step = self._next_pipeline_step(completed_steps)
            progress = self._checkpoint_progress(completed_steps)

        flow = task.flow
        if flow:
            flow = dict(flow)
            flow["status"] = "queued"
            if force and task.status == TaskStatus.COMPLETED:
                flow_steps = flow.get("steps") if isinstance(flow.get("steps"), list) else []
                flow_step_ids = [str(step.get("id")) for step in flow_steps if isinstance(step, dict) and step.get("id")]
                if flow_step_ids:
                    previous_flow_done = flow.get("completed_steps")
                    if not isinstance(previous_flow_done, list):
                        previous_flow_done = []
                    flow["completed_steps"] = [step for step in previous_flow_done if step in flow_step_ids]
                    flow["current_step"] = flow.get("current_step") or flow_step_ids[0]
        store.update_status(
            task_id,
            TaskStatus.QUEUED,
            message="已重新排队，将从历史进度继续" if not force else "已重新排队，将基于已有文件断点续做",
            progress=progress,
            flow=flow,
            completed_at=None,
            completed_steps=completed_steps,
            current_step=current_step,
            error=None,
        )
        if task.result and task.result.get("output_dir") and not task.result.get("_summary_origin"):
            try:
                from app.core.pipeline import update_metadata_status
                update_metadata_status(Path(task.result["output_dir"]), "queued")
            except Exception:
                log_event(logger, logging.DEBUG, "task.metadata_status.update_failed", status="queued", exc_info=True)
        await get_event_bus().publish(TaskEvent(
            task_id,
            "resumed",
            {"status": "queued", "message": "已重新排队，将从历史进度继续" if not force else "已重新排队，将基于已有文件断点续做"},
        ))
        await self.submit(task_id)
        return True

    async def rerun_from_checkpoint(
        self, task_id: UUID, *, from_step: CheckpointStep | None = None,
        workflow: dict[str, bool] | None = None, summary_focus: str | None = None,
    ) -> bool:
        """Queue an in-place checkpoint rerun from any durable stopped state."""
        return await self.resume(
            task_id, force=True, from_step=from_step, workflow=workflow, summary_focus=summary_focus,
        )

    def _reset_checkpoint(
        self, task: Task, from_step: CheckpointStep, *, summary_focus: str | None = None,
    ) -> None:
        from app.core.artifacts import _write_lock, get_artifact_store
        from app.core.paths import managed_child
        from app.core.pipeline import update_metadata_status
        from app.core.pipeline_steps.context import parse_archive_metadata
        from app.core.pipeline_steps.subtitles import has_checkpoint_cues, restore_checkpoint_srt
        from app.core.settings import get_runtime_settings
        from app.core.workflow import stage_enabled

        result = task.result or {}
        archive = result.get("archive") or {}
        output_dir = result.get("output_dir") or archive.get("output_dir")
        if task.task_type != TaskType.PIPELINE or not output_dir:
            raise ValueError("A step-scoped rerun requires a pipeline transcript checkpoint")
        root = get_runtime_settings().data_root
        task_dir = managed_child(output_dir, root)
        if not task_dir.is_dir():
            raise ValueError("The checkpoint directory is missing")
        artifacts = get_artifact_store()
        def checkpoint(name: str) -> str | None:
            try:
                return artifacts.read(task.id, task_dir, name)["content"]
            except FileNotFoundError:
                return None

        with _write_lock:
            _checkpoint_outputs(task_dir, from_step)
            metadata_text = checkpoint("metadata.json")
            metadata = (
                json.loads(metadata_text) if metadata_text is not None else result.get("metadata")
            )
            if metadata is None:
                raise ValueError("The checkpoint metadata is missing")
            parse_archive_metadata(metadata, task_dir.name)
            single_output = from_step in SINGLE_OUTPUTS
            polished = (
                checkpoint("transcript_polished.srt")
                if from_step == "analyze" or single_output else None
            )
            use_polished = single_output and has_checkpoint_cues(polished)
            raw = None if use_polished else checkpoint("transcript.srt")
            subtitle = (
                None if use_polished or has_checkpoint_cues(raw)
                else restore_checkpoint_srt(task_dir, metadata)
            )
            if not use_polished and not has_checkpoint_cues(subtitle or raw):
                if single_output:
                    raise ValueError("找不到可用的润色字幕、原始字幕或平台字幕")
                raise ValueError("A raw transcript or platform subtitle checkpoint is required")
            if from_step == "analyze" and not has_checkpoint_cues(polished) and stage_enabled(task, "polish"):
                raise ValueError("A polished transcript is required; rerun from polish first")
            if not (task_dir / "metadata.json").is_file():
                artifacts.write(task.id, task_dir, "metadata.json", json.dumps(metadata))
            if subtitle or (raw and not (task_dir / "transcript.srt").is_file()):
                artifacts.write(task.id, task_dir, "transcript.srt", subtitle or raw)
            if polished and not (task_dir / "transcript_polished.srt").is_file():
                artifacts.write(task.id, task_dir, "transcript_polished.srt", polished)

            task.result = {
                **result, "output_dir": str(task_dir), "_checkpoint_rerun_from": from_step,
            }
            task.result.pop("_summary_focus", None)
            for name in SINGLE_OUTPUTS:
                task.result.pop(f"{name}_rewrite", None)
            task.result.pop("_checkpoint_cleanup_pending", None)
            if single_output:
                if task.status == TaskStatus.COMPLETED:
                    task.result["_summary_origin"] = {
                        "steps": task.completed_steps, "flow": task.flow,
                        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
                    }
                if summary_focus and summary_focus.strip():
                    task.result["_summary_focus"] = summary_focus.strip()
            else:
                task.result.pop("_summary_origin", None)
                task.result["_checkpoint_cleanup_pending"] = True
                for key in ("analysis", "archive", "remote_sync"):
                    task.result.pop(key, None)
            if subtitle:
                task.result["subtitle_source"] = "platform"
            if from_step in {"polish", "speaker_review"}:
                task.result.pop("speaker_repair", None)
            if not single_output:
                task.options.pop("speaker_repair", None)
            task.completed_steps = list(_CHECKPOINT_PREREQUISITES[from_step])
            task.current_step = "analyze" if single_output else from_step
            task.progress = self._checkpoint_progress(task.completed_steps)
            task.flow = None
            task.status = TaskStatus.QUEUED
            task.message = (
                f"已排队，使用现有字幕生成{SINGLE_OUTPUTS[from_step]}"
                if single_output else "已重新排队，将基于已有文件断点续做"
            )
            task.completed_at = None
            task.error = None
            task.updated_at = datetime.now()
            # The worker can finish cleanup after an interruption once the intent is durable.
            get_task_store().save(task)
            try:
                finish_checkpoint_cleanup(task)
            except (OSError, sqlite3.Error, ValueError) as exc:
                log_event(logger, logging.WARNING, "queue.checkpoint_cleanup_deferred", error=exc)
        if not task.result.get("_summary_origin"):
            update_metadata_status(task_dir, "queued")

    async def repair_speakers(self, task_id: UUID, mode: str, num_speakers: int | None = None) -> bool:
        """Run a speaker-only proposal through the existing serial GPU worker."""
        from uuid import uuid4

        from app.services.analysis.speaker_repair import repair_inputs
        store = get_task_store()
        task = store.get(task_id)
        if not task or task_is_read_only(task) or task.status not in {TaskStatus.COMPLETED, TaskStatus.PAUSED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
            return False
        from app.core.library import task_is_deleting
        if mode in {"auto", "audio"} and task.status != TaskStatus.COMPLETED:
            return False
        if task_id in self._running_tasks or task_is_deleting(task):
            return False
        if num_speakers is not None and (mode != "audio" or not 1 <= num_speakers <= 32):
            raise ValueError("仅按声音复核时可以指定 1 至 32 位说话人")
        repair_inputs(task, mode)  # Validate before changing queue/task state.
        previous = task.options.get("speaker_repair", {})
        task.options = {**task.options, "speaker_repair": {
            "mode": mode, "run_id": str(uuid4()), "attempt": int(previous.get("attempt", 0)) + 1,
            "trigger": "user", "status": "queued",
            "from_completed": task.status == TaskStatus.COMPLETED,
            **({"num_speakers": num_speakers} if num_speakers is not None else {}),
        }}
        task.status = TaskStatus.QUEUED
        task.error = None
        task.completed_at = None
        task.current_step = "speaker_review"
        task.progress = 0.0
        task.message = "已排队，将补全待定字幕和人物姓名" if mode == "auto" else "已排队，将生成人物复核候选"
        store.save(task)
        await self.advance_to_postprocess(task_id)
        return True

    async def rerun_full(self, task_id: UUID) -> bool:
        """Restart all processing stages in the task's existing directory."""
        store = get_task_store()
        task = store.get(task_id)
        if not task or task_is_read_only(task) or task.status not in {
            TaskStatus.FAILED, TaskStatus.COMPLETED, TaskStatus.CANCELLED, TaskStatus.PAUSED,
        } or task_id in self._running_tasks:
            return False
        from app.core.library import task_is_deleting
        if task_is_deleting(task):
            return False
        task_dir = next((p for p in self._task_output_dirs(task) if p.is_dir()), None)
        if task_dir:
            from app.core.paths import managed_child
            from app.core.settings import get_runtime_settings
            task_dir = managed_child(task_dir, get_runtime_settings().data_root)
            from app.core.content_identity import archive_content_key
            task.options.setdefault('content_key', archive_content_key({
                'metadata': self._read_task_metadata(task_dir), 'path': str(task_dir),
            }, task))
            # Validate the only input of a subtitle-only job before discarding
            # any output. A browser upload has left the staging directory.
            from app.core.pipeline_steps.sources import _looks_like_local_path
            from app.core.source_resolver import local_source_type
            if (_looks_like_local_path(task.source) or task.source.startswith("upload://")) and (
                local_source_type(task.source) == "local_subtitle"
            ):
                from app.services.recognition.subtitle_validation import check_subtitle_file
                source = Path(task.source)
                if not source.is_file():
                    source = managed_child(task_dir / "subtitles" / source.name, task_dir)
                check = await asyncio.to_thread(
                    check_subtitle_file, source, source.suffix[1:].lower(), None, standalone=True,
                )
                if not check["valid"]:
                    return False
                task.source = str(source)
            # Drop generated outputs and their fallback copies; retain source media,
            # downloaded subtitles, metadata, and user files for the new run.
            generated = (
                "transcript.srt", "transcript_polished.srt", "transcript_polished.md",
                "speaker_map.json", "speaker_review.json", "subtitle_speakers.json",
                "speaker_identity.json", "analysis.json", "summary.json", "summary.md",
                "mindmap.json", "mindmap.md", "detail.md", "subtitle_validation.json",
                "source_context.json", "source_context.asr.json",
                "speaker_quality.json", "participant_evidence.json", "transcript_lineage.json",
                "speaker_review.checkpoint.json", "subtitle_speakers.checkpoint.json",
                "speaker_identity.checkpoint.json", "identity_evidence.checkpoint.json",
                "speaker_repair.checkpoint.json", "speaker_repair.preview.json",
                "polish.checkpoint.json",
                ".asr-checkpoint.json", ".asr-checkpoint.tmp", ".cloud-asr-checkpoint.json",
            )
            for filename in generated:
                (task_dir / filename).unlink(missing_ok=True)
                store.delete_artifact(task_id, filename)
            descriptions = task_dir / "descriptions"
            if descriptions.is_dir():
                for path in descriptions.glob("*.md"):
                    path.unlink()
                    store.delete_artifact(task_id, path.relative_to(task_dir).as_posix())
            # Local staging sources may already have been moved into the archive.
            if _looks_like_local_path(task.source) and not Path(task.source).is_file():
                local_source = task_dir / Path(task.source).name
                if local_source.is_file():
                    task.source = str(local_source)
        task.result = {"output_dir": str(task_dir)} if task_dir else None
        task.options.pop("speaker_repair", None)
        task.completed_steps = []
        task.current_step = None
        task.flow = None
        task.steps = []
        task.error = None
        task.completed_at = None
        task.progress = 0
        task.status = TaskStatus.QUEUED
        task.message = "已重新排队，将在原文件夹完整重做"
        store.save(task)
        if task_dir:
            from app.core.pipeline import update_metadata_status
            update_metadata_status(task_dir, "queued")
        await get_event_bus().publish(TaskEvent(task_id, "resumed", {
            "status": "queued", "message": task.message,
        }))
        await self.submit(task_id)
        return True

    async def delete(self, task_id: UUID) -> dict[str, Any] | None:
        """Stop a task and remove its outputs through the recoverable archive lifecycle."""
        store = get_task_store()
        task = store.get(task_id)
        if not task:
            from app.core.archive_lifecycle import get_archive_lifecycle
            return get_archive_lifecycle().delete_task(task_id)

        self._remove_from_queue(self._download_queue, task_id)
        self._remove_from_queue(self._gpu_queue, task_id)
        self._remove_from_queue(self._postprocess_queue, task_id)
        running = self._running_tasks.get(task_id)
        if running:
            running.cancel()
            # Cancellation must finish before any physical output is removed.
            # wait_for can cancel twice and still wait forever for a draining thread.
            done, _ = await asyncio.wait({running}, timeout=3.0)
            if not done:
                from app.core.archive_lifecycle import ArchiveBusyError
                raise ArchiveBusyError('任务仍在停止，请稍后重新预览删除')
            if not running.cancelled():
                running.exception()

        # Refresh after cancellation so the journal captures the final output paths.
        task = store.get(task_id)
        if task is None:
            return None
        if task.status in {TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.PROCESSING, TaskStatus.PAUSED}:
            store.update_status(task_id, TaskStatus.CANCELLED, completed_at=datetime.now())
        from app.core.archive_lifecycle import get_archive_lifecycle
        payload = get_archive_lifecycle().delete_task(task_id)
        if payload is None:
            return None
        await get_event_bus().publish(TaskEvent(task_id, "deleted", payload))
        log_event(
            logger,
            logging.INFO,
            "task.deleted",
            deleted_paths=len(payload["deleted_paths"]),
            errors=len(payload["errors"]),
        )
        return payload

    def _remove_from_queue(self, queue: asyncio.Queue[UUID], task_id: UUID) -> int:
        removed = 0
        retained: list[UUID] = []
        raw_queue = queue._queue  # type: ignore[attr-defined]
        while raw_queue:
            item = raw_queue.popleft()
            if item == task_id:
                removed += 1
            else:
                retained.append(item)
        raw_queue.extend(retained)
        if removed:
            self._compute_ready.set()
        for _ in range(removed):
            try:
                queue.task_done()
            except ValueError:
                break
        return removed

    def _task_output_dirs(self, task: Any) -> list[Path]:
        result = task.result if isinstance(task.result, dict) else {}
        candidates: list[Any] = [result.get("output_dir")]
        archive = result.get("archive")
        if isinstance(archive, dict):
            candidates.append(archive.get("output_dir"))
        paths: list[Path] = []
        seen: set[str] = set()
        for value in candidates:
            if not value:
                continue
            try:
                path = Path(str(value)).resolve()
            except Exception:
                continue
            key = str(path)
            if key not in seen:
                seen.add(key)
                paths.append(path)
        return paths

    def _checkpoint_completed_steps(self, task: Any) -> list[str]:
        """Infer durable steps that can be reused during a forced checkpoint rerun."""
        ordered = self._pipeline_order(task)
        task_dir = next((path for path in self._task_output_dirs(task) if path.exists()), None)
        if task_dir is None:
            return []

        metadata = self._read_task_metadata(task_dir)
        result = task.result if isinstance(task.result, dict) else {}
        result_metadata = result.get("metadata") if isinstance(result.get("metadata"), dict) else {}
        content_subtype = (
            getattr(task, "content_subtype", None)
            or result_metadata.get("content_subtype")
            or metadata.get("content_subtype")
        )

        if content_subtype in {"image_note", "text_note"}:
            retained = {
                "download", "separate", "transcribe", "voiceprint", "speaker_review", "polish",
            }
            return [step for step in ordered if step in retained]

        has_download_artifact = (task_dir / "metadata.json").exists() or self._has_media_artifact(task_dir)
        has_raw_transcript = (task_dir / "transcript.srt").exists()
        has_polished_transcript = (task_dir / "transcript_polished.srt").exists()

        retained: set[str] = set()
        if has_download_artifact:
            retained.add("download")
        if has_raw_transcript or has_polished_transcript:
            retained.update({"download", "separate", "transcribe", "voiceprint"})
            if any(
                (task_dir / name).exists()
                for name in ("speaker_review.json", "subtitle_speakers.json")
            ):
                retained.add("speaker_review")
        if has_polished_transcript:
            retained.update({"speaker_review", "polish"})
        if has_raw_transcript:
            from app.core.workflow import step_skipped
            retained.update(step for step in ("speaker_review", "polish") if step_skipped(task, step))
        return [step for step in ordered if step in retained]

    def _pipeline_order(self, task: Any) -> list[str]:
        configured = [str(step) for step in (getattr(task, "steps", None) or []) if step]
        if configured:
            if "polish" in configured and "speaker_review" not in configured:
                configured.insert(configured.index("polish"), "speaker_review")
            return configured
        return [
            "download", "separate", "transcribe", "voiceprint", "speaker_review",
            "polish", "analyze", "archive",
        ]

    def _checkpoint_progress(self, completed_steps: list[str]) -> float:
        total = 8
        return min(1.0, max(0.0, len(completed_steps) / total))

    def _next_pipeline_step(self, completed_steps: list[str]) -> str | None:
        completed = set(completed_steps)
        for step in self._pipeline_order(None):
            if step not in completed:
                return step
        return "archive"

    def _read_task_metadata(self, task_dir: Path) -> dict[str, Any]:
        try:
            meta_path = task_dir / "metadata.json"
            if meta_path.exists():
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            log_event(logger, logging.DEBUG, "task.metadata.read_failed", path=task_dir, exc_info=True)
        return {}

    def _has_media_artifact(self, task_dir: Path) -> bool:
        media_suffixes = {
            ".mp4", ".mkv", ".mov", ".webm", ".avi",
            ".mp3", ".m4a", ".wav", ".flac", ".ogg",
            ".jpg", ".jpeg", ".png", ".webp",
        }
        try:
            for path in task_dir.rglob("*"):
                if path.is_file() and path.suffix.lower() in media_suffixes:
                    return True
        except Exception:
            log_event(logger, logging.DEBUG, "task.media_artifact.scan_failed", path=task_dir, exc_info=True)
        return False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if self._running:
            return
        self._running = True

        from app.core.settings import get_runtime_settings
        n_dl = get_runtime_settings().max_download_concurrency

        # Restore stale tasks from DB
        store = get_task_store()
        from app.core.pipeline import PipelineStep
        from app.models.task import TaskStatus as TS
        stale = store.list_by_statuses([TS.QUEUED, TS.PROCESSING])
        for task in stale:
            from app.core.library import task_is_deleting
            if task_is_deleting(task):
                continue
            if task.options.get("_remote_origin") and get_runtime_settings().remote_execution_worker_enabled:
                continue  # Reconnect and validate ownership before restoring remote work.
            scoped_rerun = (task.result or {}).get("_checkpoint_rerun_from")
            from app.core.remote_execution import defer
            if not scoped_rerun and defer(task):
                continue
            if task.status == TS.PROCESSING:
                store.update_status(task.id, TS.QUEUED, message="已重新排队")
            if scoped_rerun or task.options.get("speaker_repair", {}).get("status") in {
                "queued",
                "running",
            }:
                await self._postprocess_queue.put(task.id)
                continue
            # If download was already done, skip straight to GPU queue
            completed = set(task.completed_steps or [])
            if PipelineStep.DOWNLOAD in completed:
                # Check if this was a fast-path task that already finished LLM steps.
                # If TRANSCRIBE+ANALYZE+POLISH are done but ARCHIVE isn't, it was a
                # fast-path task interrupted during video download — send to download
                # queue to re-download the video, not GPU queue.
                fast_path_done = {PipelineStep.TRANSCRIBE, PipelineStep.ANALYZE, PipelineStep.POLISH}
                t_token = set_task_context(str(task.id))
                try:
                    if fast_path_done.issubset(completed) and PipelineStep.ARCHIVE not in completed:
                        await self._download_queue.put(task.id)
                        log_event(
                            logger,
                            logging.INFO,
                            "queue.download.restored",
                            reason="fast_path_redownload",
                            depth=self._download_queue.qsize(),
                        )
                    elif (
                        PipelineStep.TRANSCRIBE in completed
                        or task.content_subtype in {"image_note", "text_note"}
                    ):
                        await self._postprocess_queue.put(task.id)
                        log_event(
                            logger,
                            logging.INFO,
                            "queue.postprocess.restored",
                            reason="transcript_done",
                            depth=self._postprocess_queue.qsize(),
                        )
                    else:
                        await self._gpu_queue.put(task.id)
                        log_event(
                            logger,
                            logging.INFO,
                            "queue.gpu.restored",
                            reason="download_done",
                            depth=self._gpu_queue.qsize(),
                        )
                finally:
                    reset_context(t_token, task_id_var)
            else:
                t_token = set_task_context(str(task.id))
                try:
                    if not _needs_download_queue(task):
                        await self._gpu_queue.put(task.id)
                        log_event(
                            logger,
                            logging.INFO,
                            "queue.gpu.restored",
                            reason="no_download_needed",
                            depth=self._gpu_queue.qsize(),
                        )
                    else:
                        await self._download_queue.put(task.id)
                        log_event(
                            logger,
                            logging.INFO,
                            "queue.download.restored",
                            reason="restart",
                            depth=self._download_queue.qsize(),
                        )
                finally:
                    reset_context(t_token, task_id_var)

        # Start download workers
        for i in range(n_dl):
            t = asyncio.create_task(
                self._download_worker(worker_index=i + 1), name=f"dl-worker-{i + 1}"
            )
            self._download_worker_tasks.append(t)

        # Start single GPU worker
        self._gpu_worker_task = asyncio.create_task(
            self._gpu_worker(), name="gpu-worker"
        )

        log_event(logger, logging.INFO, "queue.started", download_workers=n_dl, gpu_workers=1)

    async def stop(self) -> None:
        self._running = False
        for t in self._download_worker_tasks:
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
        self._download_worker_tasks.clear()

        if self._gpu_worker_task:
            self._gpu_worker_task.cancel()
            try:
                await self._gpu_worker_task
            except asyncio.CancelledError:
                pass
            self._gpu_worker_task = None

        log_event(logger, logging.INFO, "queue.stopped")

    # ------------------------------------------------------------------
    # VRAM flush
    # ------------------------------------------------------------------

    async def _maybe_flush_all_models(self) -> None:
        """If queue is fully drained, release all GPU models to free VRAM."""
        if (
            self._download_queue.empty()
            and self._gpu_queue.empty()
            and self._postprocess_queue.empty()
            and not self._active_download_ids
            and self._active_gpu_id is None
        ):
            log_event(logger, logging.INFO, "queue.drained", action="release_gpu_models")
            await asyncio.to_thread(_flush_gpu_models)

    # ------------------------------------------------------------------
    # Workers
    # ------------------------------------------------------------------

    async def _download_worker(self, worker_index: int = 0) -> None:
        """Pull tasks, run DOWNLOAD step, then hand off to GPU queue."""
        worker_name = f"dl-{worker_index}"
        w_token = set_worker_context(worker_name)
        try:
            while self._running:
                try:
                    task_id = await self._download_queue.get()
                except asyncio.CancelledError:
                    break

                store = get_task_store()
                task = store.get(task_id)
                from app.core.library import task_is_deleting
                if not task or task.status in {TaskStatus.CANCELLED, TaskStatus.PAUSED} or task_is_deleting(task):
                    self._download_queue.task_done()
                    continue

                self._active_download_ids.add(task_id)
                finished = self._run_finished[task_id] = asyncio.Event()
                t_token = set_task_context(str(task_id))
                log_event(logger, logging.INFO, "queue.download.started")

                try:
                    if self._pipeline_fn:
                        running = asyncio.create_task(self._pipeline_fn(task_id, True))
                        self._running_tasks[task_id] = running
                        await running  # download-worker call
                except asyncio.CancelledError:
                    log_event(logger, logging.INFO, "queue.download.cancelled")
                except Exception:
                    log_event(logger, logging.ERROR, "queue.download.failed", exc_info=True)
                finally:
                    self._running_tasks.pop(task_id, None)
                    reset_context(t_token, task_id_var)
                    self._active_download_ids.discard(task_id)
                    self._download_queue.task_done()
                    self._run_finished.pop(task_id, None)
                    finished.set()
                    self._compute_ready.set()
        finally:
            reset_context(w_token, worker_var)

    async def _gpu_worker(self) -> None:
        """Finish each task before transcribing the next downloaded item."""
        from app.core.settings import get_runtime_settings

        w_token = set_worker_context("gpu-1")
        previous_stage: str | None = None
        try:
            while self._running:
                # Post-processing first: finish each task end-to-end before
                # starting the next task's transcription, so a steady stream
                # of new downloads/transcriptions can no longer starve tasks
                # that are one LLM pass away from completing.
                self._compute_ready.clear()
                if not self._postprocess_queue.empty():
                    source_queue = self._postprocess_queue
                    stage = "postprocess"
                elif not self._gpu_queue.empty():
                    source_queue = self._gpu_queue
                    stage = "transcribe"
                else:
                    await self._compute_ready.wait()
                    continue

                # Leave the item visible to cancellation, reconnect and queue
                # inspection until its download worker has finished cleanup.
                head = source_queue._queue[0]  # type: ignore[attr-defined]
                if self._active_download_ids and (
                    head in self._active_download_ids
                    or (stage == "transcribe" and not get_runtime_settings().pipeline_overlap)
                ):
                    await self._compute_ready.wait()
                    continue

                if stage != previous_stage:
                    if stage == "postprocess":
                        log_event(
                            logger,
                            logging.INFO,
                            "queue.transcription_batch.completed",
                            postprocess_depth=self._postprocess_queue.qsize() + 1,
                        )
                        await asyncio.to_thread(_release_transcription_models)
                    elif previous_stage == "postprocess":
                        await asyncio.to_thread(_release_local_llm_runtime)
                    previous_stage = stage
                    # Release may have yielded to a pause, cancel or new download.
                    continue

                task_id = source_queue.get_nowait()
                store = get_task_store()
                task = store.get(task_id)
                from app.core.library import task_is_deleting
                if not task or task.status in {TaskStatus.CANCELLED, TaskStatus.PAUSED} or task_is_deleting(task):
                    source_queue.task_done()
                    continue

                if (
                    stage == "transcribe"
                    and task.task_type == TaskType.PIPELINE
                    and task.content_subtype in {"image_note", "text_note"}
                ):
                    await self.advance_to_postprocess(task_id)
                    source_queue.task_done()
                    continue

                self._active_gpu_id = task_id
                finished = self._run_finished[task_id] = asyncio.Event()
                t_token = set_task_context(str(task_id))
                log_event(logger, logging.INFO, f"queue.{stage}.started")

                try:
                    if self._pipeline_fn:
                        running = asyncio.create_task(
                            self._pipeline_fn(
                                task_id,
                                False,
                                (
                                    stage == "transcribe"
                                    and task.task_type == TaskType.PIPELINE
                                ),
                            )
                        )
                        self._running_tasks[task_id] = running
                        await running
                except asyncio.CancelledError:
                    log_event(logger, logging.INFO, f"queue.{stage}.cancelled")
                except Exception:
                    log_event(
                        logger,
                        logging.ERROR,
                        f"queue.{stage}.failed",
                        exc_info=True,
                    )
                finally:
                    self._running_tasks.pop(task_id, None)
                    reset_context(t_token, task_id_var)
                    self._active_gpu_id = None
                    source_queue.task_done()
                    self._run_finished.pop(task_id, None)
                    finished.set()
                    await self._maybe_flush_all_models()
        finally:
            reset_context(w_token, worker_var)

    # ------------------------------------------------------------------
    # Called by pipeline to hand a task from download → GPU queue
    # ------------------------------------------------------------------

    async def advance_to_gpu(self, task_id: UUID) -> None:
        """Move a task from download stage to the GPU queue."""
        task = get_task_store().get(task_id)
        completed = set(task.completed_steps or []) if task else set()
        if task and (
            "transcribe" in completed
            or task.content_subtype in {"image_note", "text_note"}
        ):
            await self.advance_to_postprocess(task_id)
            return
        await self._gpu_queue.put(task_id)
        self._compute_ready.set()
        log_event(logger, logging.INFO, "queue.gpu.enqueued", depth=self._gpu_queue.qsize())

    async def advance_to_postprocess(self, task_id: UUID) -> None:
        """Move a transcript-ready task to the deferred LLM queue."""
        await self._postprocess_queue.put(task_id)
        self._compute_ready.set()
        log_event(
            logger,
            logging.INFO,
            "queue.postprocess.enqueued",
            depth=self._postprocess_queue.qsize(),
        )

    # ------------------------------------------------------------------
    # Inspection
    # ------------------------------------------------------------------

    def get_queue_snapshot(self) -> list[UUID]:
        dl = list(self._download_queue._queue)   # type: ignore[attr-defined]
        gpu = list(self._gpu_queue._queue)        # type: ignore[attr-defined]
        postprocess = list(self._postprocess_queue._queue)  # type: ignore[attr-defined]
        return dl + gpu + postprocess


# Singleton
_task_queue: TaskQueue | None = None


def get_task_queue() -> TaskQueue:
    global _task_queue
    if _task_queue is None:
        _task_queue = TaskQueue()
    return _task_queue
