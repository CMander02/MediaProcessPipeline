"""Postprocess responsibilities for the media pipeline."""

from __future__ import annotations

import logging

from app.core.async_utils import gather_cancel_on_error
from app.core.logging_setup import log_event
from app.core.workflow import stage_enabled
from app.core.pipeline_steps.artifacts import (
    _emit_file_ready,
    _schedule_kb_index,
    _write_detail_file,
    _write_mindmap_files,
    _write_summary_files,
    _write_text_artifact,
    write_metadata_json,
)
from app.core.pipeline_steps.context import PipelineContext
from app.core.pipeline_steps.speaker_review import (
    identify_transcript_speakers,
    restore_reviewed_transcript,
    review_transcript_speakers,
)
from app.core.pipeline_steps.state import PipelineStep, _raise_if_cancelled, _update_step
from app.core.pipeline_steps.transcript import _plain_text_from_srt, _user_language_hint, summary_input, transcript_language

logger = logging.getLogger(__name__)


def _polish_context(ctx: PipelineContext) -> dict:
    from app.services.analysis.source_context import merge_hotwords

    explicit = ctx.task.options.get("hotwords")
    hotwords = merge_hotwords(explicit, ctx.source_context)
    if hotwords:
        existing = ctx.analysis.get("proper_nouns") or []
        ctx.analysis["proper_nouns"] = list(dict.fromkeys([*hotwords, *existing]))
    context = dict(ctx.analysis)
    context["language"] = transcript_language(ctx.analysis, ctx.metadata.extra)
    if explicit:
        # A spelling inferred from the first ASR pass may itself be the error.
        # Keep user-supplied spellings distinct from these automatic guesses.
        context["user_hotwords"] = merge_hotwords(explicit, None)
    return context


async def postprocess(ctx: PipelineContext, *, finalize_archive: bool = True) -> None:
    from app.services.analysis import (
        analyze_content,
        generate_detail,
        generate_mindmap,
        polish_text,
        summarize_text,
    )
    from app.services.archiving import archive_result

    # Guard: skip LLM if transcript is empty or trivially short
    if not ctx.transcript or len(ctx.transcript.strip()) < 10:
        log_event(
            logger,
            logging.WARNING,
            "pipeline.llm.skipped",
            reason="transcript_too_short",
            chars=len(ctx.transcript),
        )
        await _update_step(ctx.task, PipelineStep.POLISH, completed=True)
        await _update_step(ctx.task, PipelineStep.SPEAKER_REVIEW, completed=True)
        await _update_step(ctx.task, PipelineStep.ANALYZE, completed=True)

        empty_analysis = {
            "language": "unknown",
            "content_type": "unknown",
            "main_topics": [],
            "keywords": [],
            "proper_nouns": [],
            "speakers_detected": 0,
            "tone": "unknown",
        }
        empty_summary = {
            "tldr": "未检测到有效语音内容",
            "key_facts": [],
            "action_items": [],
            "topics": [],
        }
        if not finalize_archive:
            ctx.analysis = empty_analysis
            ctx.summary = empty_summary
            return
        await _update_step(ctx.task, PipelineStep.ARCHIVE)
        archive = await archive_result(
            ctx.metadata,
            polished_srt="",
            summary=empty_summary,
            mindmap="",
            original_srt=ctx.srt,
            work_dir=ctx.task_dir,
            task_id=str(ctx.task.id),
            analysis=empty_analysis,
        )
        write_metadata_json(ctx.task_dir, ctx.metadata, status="completed")
        await _update_step(ctx.task, PipelineStep.ARCHIVE, completed=True)

        ctx.task.result = {
            "metadata": ctx.metadata.model_dump(mode="json"),
            "transcript_segments": 0,
            "archive": archive,
            "output_dir": str(ctx.task_dir),
            "analysis": empty_analysis,
            "warning": "未检测到有效语音内容，跳过 LLM 分析",
        }
        return

    scoped_rerun = (ctx.task.result or {}).get("_checkpoint_rerun_from")
    if scoped_rerun and PipelineStep.SPEAKER_REVIEW in ctx.done:
        if PipelineStep.POLISH not in ctx.done:
            restore_reviewed_transcript(ctx)
    elif stage_enabled(ctx.task, "speaker_review") and not (
        ctx.metadata.content_subtype == "subtitle"
        and any(segment.get("speaker") for segment in ctx.recognition_segments)
        and not scoped_rerun
    ):
        await review_transcript_speakers(ctx)
        await identify_transcript_speakers(ctx)
    else:
        await _update_step(ctx.task, PipelineStep.SPEAKER_REVIEW, completed=True)

    # Polish the reviewed speaker labels, then generate downstream analysis.
    polish_ran = False
    if not stage_enabled(ctx.task, "polish"):
        await _update_step(ctx.task, PipelineStep.POLISH, completed=True)
    elif PipelineStep.POLISH in ctx.done:
        log_event(
            logger,
            logging.INFO,
            "pipeline.step.skipped",
            step=PipelineStep.POLISH,
            reason="already_done",
        )
        if not scoped_rerun:
            ctx.restore_transcript()
    else:
        await _update_step(ctx.task, PipelineStep.POLISH)
        if ctx.has_subtitle and ctx.polished:
            log_event(
                logger,
                logging.INFO,
                "pipeline.step.skipped",
                step=PipelineStep.POLISH,
                reason="platform_subtitle_prepolished",
            )
        else:
            from app.core.pipeline_steps.transcript_context import prepare_transcript_context

            await prepare_transcript_context(ctx)
            polish_context = _polish_context(ctx)
            ctx.polished = await polish_text(
                ctx.reviewed_srt or ctx.srt,
                context=polish_context,
                checkpoint_path=ctx.task_dir / "polish.checkpoint.json",
            )
            if lineage := polish_context.pop("_speaker_lineage", None):
                import json
                await _write_text_artifact(ctx.task, ctx.task_dir, "transcript_lineage.json", json.dumps(lineage, ensure_ascii=False, indent=2))
            await _raise_if_cancelled(ctx.task.id)
        if ctx.polished:
            from app.services.analysis import srt_to_markdown
            from app.services.analysis.speaker_quality import finalize_speaker_quality
            finalize_speaker_quality(ctx.metadata.extra, ctx.polished, ctx.task.options.get("num_speakers"))

            await _write_text_artifact(
                ctx.task, ctx.task_dir, "transcript_polished.srt", ctx.polished
            )
            ctx.polished_md = srt_to_markdown(ctx.polished, ctx.metadata.title)
            await _write_text_artifact(
                ctx.task, ctx.task_dir, "transcript_polished.md", ctx.polished_md
            )
            selected_lang = str(ctx.metadata.extra.get("selected_subtitle_lang") or "")
            for track in ctx.metadata.extra.get("subtitle_tracks") or []:
                if track.get("type") == "asr" or (
                    selected_lang and track.get("lang") == selected_lang
                ):
                    track["polished"] = True
            polish_ran = True
        await _update_step(ctx.task, PipelineStep.POLISH, completed=True)
        await _raise_if_cancelled(ctx.task.id)
    # end if POLISH not in done

    from app.services.analysis.speaker_quality import finalize_speaker_quality
    finalize_speaker_quality(ctx.metadata.extra, ctx.polished or ctx.reviewed_srt or ctx.srt, ctx.task.options.get("num_speakers"))
    speakers = ctx.metadata.extra["speakers"]

    # ── Step 5: Analyze + Summarize + Mindmap from polished text ─────────────
    # If an older interrupted task already completed ANALYZE before POLISH,
    # regenerate analysis outputs now so summary/mindmap reflect the polished SRT.
    if not any(stage_enabled(ctx.task, stage) for stage in ("analyze", "summary", "mindmap", "detail")):
        await _update_step(ctx.task, PipelineStep.ANALYZE, completed=True)
    elif PipelineStep.ANALYZE in ctx.done and not polish_ran:
        log_event(
            logger,
            logging.INFO,
            "pipeline.step.skipped",
            step=PipelineStep.ANALYZE,
            reason="already_done",
        )
        ctx.restore_analysis()
        ctx.restore_summary()
        ctx.restore_mindmap()
    else:
        await _update_step(ctx.task, PipelineStep.ANALYZE)
        video_metadata = {
            "uploader": ctx.metadata.uploader,
            "description": ctx.metadata.description,
            "tags": ctx.metadata.tags,
            "chapters": [
                {"title": ch.title, "start_time": ch.start_time} for ch in ctx.metadata.chapters
            ]
            if ctx.metadata.chapters
            else None,
            "source_context": ctx.source_context,
        }
        from app.services.analysis.content_selection import (
            CONTENT_SELECTION_RESPONSE_SCHEMA,
            CONTENT_SELECTION_SYSTEM_PROMPT,
        )
        from app.services.analysis.llm import get_llm_service
        from app.services.analysis.summary_source import outline_guided_context, prepare_summary_source

        async def select_call(prompt: str) -> str:
            return await get_llm_service()._call(
                prompt, stage="analyze", system_prompt=CONTENT_SELECTION_SYSTEM_PROMPT,
                response_schema=CONTENT_SELECTION_RESPONSE_SCHEMA,
            )

        if stage_enabled(ctx.task, "analyze") and any(
            stage_enabled(ctx.task, stage) for stage in ("summary", "mindmap", "detail")
        ):
            selected_source = await prepare_summary_source(
                ctx.polished or ctx.reviewed_srt or ctx.srt or ctx.transcript,
                {"title": ctx.metadata.title, **video_metadata}, ctx.source_context, select_call,
            )
        else:
            selected_source = {
                "text": ctx.polished or ctx.reviewed_srt or ctx.srt or ctx.transcript,
                "source_context": ctx.source_context,
                "selection": {"status": "skipped"},
            }
        import json as _json

        await _write_text_artifact(
            ctx.task, ctx.task_dir, "content_selection.json",
            _json.dumps(selected_source["selection"], ensure_ascii=False, indent=2),
        )
        summary_context = selected_source["source_context"]
        source_timeline = list(summary_context.get("timeline") or [])
        mindmap_metadata = {
            "title": ctx.metadata.title,
            "uploader": ctx.metadata.uploader,
            "description": ctx.metadata.description,
            "chapters": (
                [{"title": item["title"], "start_time": item["start"]} for item in source_timeline]
                if source_timeline
                else [
                    {"title": ch.title, "start_time": ch.start_time} for ch in ctx.metadata.chapters
                ]
                if ctx.metadata.chapters and selected_source["selection"]["status"] != "filtered"
                else None
            ),
            "source_context": summary_context,
        }

        mindmap_text = selected_source["text"]
        analysis_text = _plain_text_from_srt(ctx.polished) if ctx.polished else ctx.transcript

        from app.services.analysis.source_context import (
            canonicalize_text,
            merge_analysis_with_source,
        )

        if stage_enabled(ctx.task, "analyze"):
            ctx.analysis = await analyze_content(
                analysis_text, ctx.metadata.title, metadata=video_metadata
            )
        elif ctx.metadata.extra.get("detected_language"):
            ctx.analysis["language"] = ctx.metadata.extra["detected_language"]
        ctx.analysis = merge_analysis_with_source(ctx.analysis, ctx.source_context)
        ctx.analysis["language"] = transcript_language(ctx.analysis, ctx.metadata.extra)
        if speakers:
            ctx.analysis["speakers_detected"] = len(speakers)
        user_language = _user_language_hint(ctx.analysis)

        if ctx.analysis:
            await _write_text_artifact(
                ctx.task,
                ctx.task_dir,
                "analysis.json",
                _json.dumps(ctx.analysis, indent=2, ensure_ascii=False),
            )

        tasks = {}
        if stage_enabled(ctx.task, "mindmap"):
            tasks["mindmap"] = generate_mindmap(
                mindmap_text, metadata=mindmap_metadata, user_language=user_language,
            )
        if stage_enabled(ctx.task, "detail") and (
            ctx.task.options.get("workflow") is not None or ctx.rt.generate_video_detail
        ):
            tasks["detail"] = generate_detail(mindmap_text, user_language=user_language)
        results = dict(zip(tasks, await gather_cancel_on_error(*tasks.values()), strict=True))
        ctx.mindmap = results.get("mindmap", "")
        ctx.mindmap = canonicalize_text(ctx.mindmap, ctx.source_context)
        from app.services.analysis.text_locale import normalize_chinese_script

        ctx.mindmap = normalize_chinese_script(
            ctx.mindmap,
            user_language,
            source_text=mindmap_text,
        )
        if stage_enabled(ctx.task, "summary"):
            from app.services.analysis.transcript_context import topic_hints

            summary_context = outline_guided_context(summary_context, ctx.mindmap)
            if hints := topic_hints(ctx.analysis):
                summary_context["transcript_hints"] = hints
            ctx.summary = await summarize_text(
                summary_input(mindmap_text, summary_context),
                user_language=user_language,
                source_context=summary_context,
            )
        ctx.detail = canonicalize_text(results.get("detail", ""), ctx.source_context)
        await _raise_if_cancelled(ctx.task.id)

        if ctx.summary:
            await _write_summary_files(ctx.task, ctx.task_dir, ctx.metadata, ctx.summary)
        if ctx.mindmap:
            await _write_mindmap_files(ctx.task, ctx.task_dir, ctx.mindmap)
        if ctx.detail:
            await _write_detail_file(ctx.task, ctx.task_dir, ctx.detail)
        # The new summary and mind map were written from the current speaker names.
        ctx.metadata.extra.pop("derived_content_stale", None)
        ctx.metadata.extra.pop("derived_content_stale_reason", None)

        await _update_step(ctx.task, PipelineStep.ANALYZE, completed=True)
    # end if ANALYZE not in done


    if not finalize_archive:
        return

    # Step 6: Archive (finalize — writes any missing files, sets status to completed)
    await _raise_if_cancelled(ctx.task.id)
    await _update_step(ctx.task, PipelineStep.ARCHIVE)
    archive = await archive_result(
        ctx.metadata,
        polished_srt=ctx.polished or "",
        summary=ctx.summary,
        mindmap=ctx.mindmap,
        original_srt=ctx.srt,
        work_dir=ctx.task_dir,
        task_id=str(ctx.task.id),
        analysis=ctx.analysis,
    )

    # Update metadata status to completed
    meta_path = write_metadata_json(ctx.task_dir, ctx.metadata, status="completed")
    await _emit_file_ready(ctx.task, "metadata.json", str(meta_path))

    await _update_step(ctx.task, PipelineStep.ARCHIVE, completed=True)

    ctx.task.result = {
        "metadata": ctx.metadata.model_dump(mode="json"),
        "transcript_segments": (
            len(ctx.recognition_segments)
            or int((ctx.task.result or {}).get("transcript_segments") or 0)
        ),
        "archive": archive,
        "output_dir": str(ctx.task_dir),
        "analysis": ctx.analysis,
        "subtitle_source": (ctx.task.result or {}).get("subtitle_source") or ctx.subtitle_source,
    }

    # Async KB indexing (fail-soft)
    _schedule_kb_index(str(ctx.task.id), str(ctx.task_dir))
