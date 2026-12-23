"""Regenerate one output from a durable transcript, without media or other models."""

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
from app.core.pipeline_steps.transcript import (
    _user_language_hint,
    summary_input,
    transcript_language,
)
from app.core.workflow import SINGLE_OUTPUTS
from app.models import Task, TaskStatus
from app.services.analysis.source_context import SourceContext, build_deterministic_source_context


async def restore_finished_archive(task: Task, error: str | None = None) -> None:
    """A failed or cancelled edit must not turn a finished archive into a failed task."""
    from app.core.database import get_task_store
    from app.core.events import TaskEvent, get_event_bus

    result = dict(task.result or {})
    origin = result.pop("_summary_origin")
    stage = result.pop("_checkpoint_rerun_from", "summary")
    key = f"{stage}_rewrite"
    label = SINGLE_OUTPUTS[stage]
    result.pop("_summary_focus", None)
    if error is None:
        task.message = f"已取消{label}重写"
        result[key] = {"status": "cancelled"}
    else:
        task.message = f"{label}重写未完成，已保留原归档"
        result[key] = {"status": "failed", "error": error}
    task.result = result
    task.status = TaskStatus.COMPLETED
    task.progress = 1.0
    task.error = None
    task.current_step = "archive"
    task.completed_steps = origin["steps"]
    task.flow = origin["flow"]
    task.completed_at = (
        datetime.fromisoformat(origin["completed_at"]) if origin["completed_at"] else None
    )
    task.updated_at = datetime.now()
    get_task_store().save(task)
    await get_event_bus().publish(
        TaskEvent(
            task.id,
            "completed",
            {
                "output_dir": result["output_dir"],
                "message": task.message,
                key: result[key],
            },
        )
    )


async def rewrite_output(ctx: PipelineContext) -> None:
    from app.core.artifacts import get_artifact_store
    from app.core.pipeline_steps.artifacts import _emit_file_ready, render_mindmap_files
    from app.services.analysis import generate_detail, generate_mindmap, summarize_text
    from app.services.analysis.source_context import canonicalize_text
    from app.services.analysis.text_locale import normalize_chinese_script

    task, directory, metadata = ctx.task, ctx.task_dir, ctx.metadata
    stage = task.result["_checkpoint_rerun_from"]
    label = SINGLE_OUTPUTS[stage]
    outputs = {stage: f"{stage}.md"}
    if stage != "detail":
        outputs[f"{stage}_json"] = f"{stage}.json"
    polished = has_checkpoint_cues(ctx.polished)
    transcript = ctx.polished if polished else ctx.srt
    if not has_checkpoint_cues(transcript):
        raise ValueError(f"找不到有效字幕，无法生成{label}")
    # Compare actual text, including absence, in case an editor saves while the model runs.
    expected = {
        name: path.read_text(encoding="utf-8") if (path := directory / name).is_file() else None
        for name in outputs.values()
    }
    expected["transcript_polished.srt"] = ctx.polished
    if not polished:
        expected["transcript.srt"] = ctx.srt

    refreshed_metadata = None
    if stage == "summary" and metadata.extra.get("derived_content_stale"):
        expected["metadata.json"] = (directory / "metadata.json").read_text(encoding="utf-8")
        refreshed_metadata = json.loads(expected["metadata.json"])
        extra = refreshed_metadata.setdefault("extra", {})
        extra["summary_speaker_revision"] = extra.get("speaker_revision", 0)
        if any(
            (directory / name).is_file() for name in ("mindmap.md", "mindmap.json", "detail.md")
        ):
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
    user_language = _user_language_hint({"language": language})
    if stage == "summary":
        summary = await summarize_text(
            summary_input(transcript, context),
            user_language=user_language,
            source_context=context,
        )
        if (
            not isinstance(summary, dict)
            or not isinstance(summary.get("tldr"), str)
            or not summary["tldr"].strip()
        ):
            raise ValueError("模型没有返回有效摘要，原摘要已保留")
        await _raise_if_cancelled(task.id)
        await _write_summary_files(
            task,
            directory,
            metadata,
            summary,
            expected=expected,
            refreshed_metadata=refreshed_metadata,
        )
        if refreshed_metadata is not None:
            result["metadata"] = refreshed_metadata
    else:
        if stage == "mindmap":
            info = {
                "title": metadata.title,
                "uploader": metadata.uploader,
                "description": metadata.description,
                "source_context": context,
                "chapters": [
                    {"title": c.title, "start_time": c.start_time} for c in metadata.chapters or []
                ],
            }
            text = await generate_mindmap(transcript, metadata=info, user_language=user_language)
        else:
            text = await generate_detail(transcript, user_language=user_language)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"模型没有返回有效{label}，原归档已保留")
        text = normalize_chinese_script(
            canonicalize_text(text, context), user_language, source_text=transcript
        )
        files = render_mindmap_files(text) if stage == "mindmap" else {"detail.md": text}
        await _raise_if_cancelled(task.id)
        get_artifact_store().replace_group(task.id, directory, files, expected)
        for name in files:
            await _emit_file_ready(task, name, str(directory / name))
    await _update_step(task, PipelineStep.ANALYZE, completed=True)
    result.pop("_checkpoint_rerun_from", None)
    origin = result.pop("_summary_origin", None)
    if origin:
        task.flow = origin["flow"]
    archive = dict(result.get("archive") or {})
    archive["files"] = {
        **(archive.get("files") or {}),
        **{key: str(directory / name) for key, name in outputs.items()},
    }
    result["archive"] = archive
    task.result = result
    await _update_step(task, PipelineStep.ARCHIVE, completed=True)
    if refreshed_metadata is None:
        update_metadata_status(directory, "completed")
    _schedule_kb_index(str(task.id), str(directory))
