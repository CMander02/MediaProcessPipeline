"""Regenerate just the summary from a durable transcript, without media or other models."""

from __future__ import annotations

import json
from datetime import datetime

from app.core.pipeline_steps.artifacts import (
    _schedule_kb_index,
    _write_summary_files,
    update_metadata_status,
)
from app.core.pipeline_steps.context import PipelineContext
from app.core.pipeline_steps.state import PipelineStep, _raise_if_cancelled, _update_step
from app.core.pipeline_steps.subtitles import has_checkpoint_cues
from app.core.pipeline_steps.transcript import _user_language_hint, summary_input, transcript_language
from app.models import Task, TaskStatus
from app.services.analysis.source_context import SourceContext, build_deterministic_source_context


async def restore_finished_archive(task: Task, error: str | None = None) -> None:
    """A failed or cancelled summary edit must not turn a finished archive into a failed task."""
    from app.core.database import get_task_store
    from app.core.events import TaskEvent, get_event_bus

    result = dict(task.result or {})
    origin = result.pop("_summary_origin")
    result.pop("_checkpoint_rerun_from", None)
    result.pop("_summary_focus", None)
    if error is None:
        task.message = "已取消摘要重写"
        result["summary_rewrite"] = {"status": "cancelled"}
    else:
        task.message = "摘要重写未完成，已保留原归档"
        result["summary_rewrite"] = {"status": "failed", "error": error}
    task.result = result
    task.status = TaskStatus.COMPLETED
    task.progress = 1.0
    task.error = None
    task.current_step = "archive"
    task.completed_steps = origin["steps"]
    task.flow = origin["flow"]
    task.completed_at = datetime.fromisoformat(origin["completed_at"]) if origin["completed_at"] else None
    task.updated_at = datetime.now()
    get_task_store().save(task)
    await get_event_bus().publish(TaskEvent(task.id, "completed", {
        "output_dir": result["output_dir"], "message": task.message, "summary_rewrite": result["summary_rewrite"],
    }))


async def rewrite_summary(ctx: PipelineContext) -> None:
    from app.services.analysis import summarize_text

    task, directory, metadata = ctx.task, ctx.task_dir, ctx.metadata
    polished = has_checkpoint_cues(ctx.polished)
    transcript = ctx.polished if polished else ctx.srt
    if not has_checkpoint_cues(transcript):
        raise ValueError("找不到有效字幕，无法重写摘要")
    # Compare actual text, including absence, in case an editor saves while the model runs.
    expected = {
        name: path.read_text(encoding="utf-8") if (path := directory / name).is_file() else None
        for name in ("summary.json", "summary.md")
    }
    expected["transcript_polished.srt"] = ctx.polished
    if not polished:
        expected["transcript.srt"] = ctx.srt

    refreshed_metadata = None
    if metadata.extra.get("derived_content_stale"):
        expected["metadata.json"] = (directory / "metadata.json").read_text(encoding="utf-8")
        refreshed_metadata = json.loads(expected["metadata.json"])
        extra = refreshed_metadata.setdefault("extra", {})
        extra["summary_speaker_revision"] = extra.get("speaker_revision", 0)
        if any((directory / name).is_file() for name in ("mindmap.md", "mindmap.json", "detail.md")):
            extra["derived_content_stale_reason"] = "摘要已更新，其他笔记中的人物归属仍需核对"
        else:
            extra.pop("derived_content_stale", None)
            extra.pop("derived_content_stale_reason", None)
        refreshed_metadata["status"] = "completed"

    await _update_step(task, PipelineStep.ANALYZE)
    await _raise_if_cancelled(task.id)
    try:
        source = SourceContext.model_validate_json(
            (directory / "source_context.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        source = build_deterministic_source_context(metadata, task.options)
    context = source.model_dump(mode="json")
    result = dict(task.result or {})
    focus = result.pop("_summary_focus", "")
    if focus:
        context["summary_focus"] = focus
    # Existing summaries, outlines and speaker analysis can be stale after transcript edits.
    ctx.restore_analysis()
    language = transcript_language(ctx.analysis, metadata.extra, source.language_hint)
    summary = await summarize_text(
        summary_input(transcript, context),
        user_language=_user_language_hint({"language": language}),
        source_context=context,
    )
    if not isinstance(summary, dict) or not isinstance(summary.get("tldr"), str) or not summary["tldr"].strip():
        raise ValueError("模型没有返回有效摘要，原摘要已保留")
    await _raise_if_cancelled(task.id)
    await _write_summary_files(
        task, directory, metadata, summary, expected=expected, refreshed_metadata=refreshed_metadata,
    )
    if refreshed_metadata is not None:
        result["metadata"] = refreshed_metadata
    await _update_step(task, PipelineStep.ANALYZE, completed=True)
    result.pop("_checkpoint_rerun_from", None)
    origin = result.pop("_summary_origin", None)
    if origin:
        task.flow = origin["flow"]
    archive = dict(result.get("archive") or {})
    archive["files"] = {
        **(archive.get("files") or {}),
        "summary": str(directory / "summary.md"),
        "summary_json": str(directory / "summary.json"),
    }
    result["archive"] = archive
    task.result = result
    await _update_step(task, PipelineStep.ARCHIVE, completed=True)
    if refreshed_metadata is None:
        update_metadata_status(directory, "completed")
    _schedule_kb_index(str(task.id), str(directory))
