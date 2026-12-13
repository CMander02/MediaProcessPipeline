"""Read platform captions once and run the same postprocessing as audio tasks."""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.core.pipeline_steps.artifacts import _prepare_source_context, _write_text_artifact
from app.core.pipeline_steps.context import PipelineContext
from app.core.pipeline_steps.state import PipelineStep, _raise_if_cancelled, _update_step
from app.core.pipeline_steps.transcript import _save_all_tracks_as_transcripts, _select_polish_track
from app.core.settings import get_runtime_settings
from app.core.workflow import stage_enabled
from app.models import MediaMetadata, Task


async def load_platform_transcript(ctx: PipelineContext) -> None:
    from app.services.recognition.subtitle_processor import process_subtitles

    subtitles = ctx.platform_subtitle or {}
    tracks = subtitles.get("tracks") or []
    if not tracks and subtitles.get("subtitle_path"):
        tracks = [{
            "path": subtitles["subtitle_path"],
            "lang": subtitles.get("subtitle_lang") or "unknown",
            "format": subtitles.get("subtitle_format") or "srt",
            "type": "cc",
        }]
    selected, detected = await _select_polish_track(
        tracks,
        detect_with_llm=not ctx.stop_after_transcribe and stage_enabled(ctx.task, "source_analysis"),
    )
    ctx.metadata.extra.update(
        subtitle_tracks=_save_all_tracks_as_transcripts(tracks, ctx.task_dir),
        selected_subtitle_lang=selected.get("lang") or "unknown",
        detected_language=detected,
        subtitle_translated=bool(selected.get("translated")),
        subtitle_engine=subtitles.get("subtitle_engine"),
        subtitle_diagnostics=subtitles.get("diagnostics") or [],
    )
    result = await process_subtitles(
        subtitle_path=selected["path"],
        subtitle_format=selected.get("format") or "srt",
        metadata=ctx.metadata,
        source_context=ctx.source_context,
        polish=False,
    )
    ctx.recognition_segments = result.get("segments", [])
    if ctx.metadata.content_subtype == "subtitle" and result.get("speakers"):
        ctx.metadata.extra["raw_speaker_label_contract"] = 1
    ctx.transcript = " ".join(segment["text"] for segment in ctx.recognition_segments)
    ctx.srt = result.get("srt", "")
    ctx.polished = result.get("polished_srt", "")
    ctx.polished_md = result.get("polished_md", "")
    ctx.subtitle_source = "platform"


async def _run_subtitle_fast_path(
    task: Task,
    task_dir: Path,
    platform_subtitle: dict,
    metadata: "MediaMetadata",
    video_ready: asyncio.Event | None = None,
) -> dict:
    """Run subtitle processing + LLM analysis — no GPU needed.

    This is the 'Branch A' of the fast path: processes platform subtitles
    through LLM for polish/analysis/summary/mindmap. Runs concurrently with
    video download (Branch B).

    Returns the text-related portion of the task result.
    """
    from app.core.pipeline_steps.postprocess import postprocess
    from app.services.analysis.source_context import source_context_to_analysis

    source_context = await _prepare_source_context(task, task_dir, metadata)
    await _raise_if_cancelled(task.id)
    await _update_step(task, PipelineStep.SEPARATE, completed=True)
    await _update_step(task, PipelineStep.TRANSCRIBE)
    ctx = PipelineContext(
        task=task,
        rt=get_runtime_settings(),
        task_dir=task_dir,
        metadata=metadata,
        has_subtitle=True,
        platform_subtitle=platform_subtitle,
        source_context=source_context,
        analysis=source_context_to_analysis(source_context),
        done=set(task.completed_steps or []),
    )
    await load_platform_transcript(ctx)
    await _raise_if_cancelled(task.id)
    if ctx.srt:
        await _write_text_artifact(task, task_dir, "transcript.srt", ctx.srt)
    await _update_step(task, PipelineStep.TRANSCRIBE, completed=True)
    if video_ready is not None:
        await video_ready.wait()
        await _raise_if_cancelled(task.id)
    await postprocess(ctx, finalize_archive=False)
    return {
        "transcript": ctx.transcript,
        "srt": ctx.srt,
        "polished": ctx.polished or "",
        "polished_md": ctx.polished_md or "",
        "recognition_segments": ctx.recognition_segments,
        "analysis": ctx.analysis,
        "summary": ctx.summary,
        "mindmap": ctx.mindmap,
        "subtitle_source": ctx.subtitle_source,
    }
