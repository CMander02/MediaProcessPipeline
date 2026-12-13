"""Gather a brief from the first aligned transcript before polishing."""

from __future__ import annotations

import asyncio
import logging

from app.core.pipeline_steps.context import PipelineContext
from app.core.pipeline_steps.state import _emit_timeline_event, _raise_if_cancelled
from app.core.pipeline_steps.transcript import _plain_text_from_srt
from app.core.workflow import stage_enabled
from app.services.analysis.transcript_context import (
    page_hint, reference_urls, sample_transcript, topic_hints,
)

logger = logging.getLogger(__name__)


async def prepare_transcript_context(ctx: PipelineContext) -> None:
    from app.services.analysis import analyze_content

    if not all(stage_enabled(ctx.task, step) for step in ("transcript_context", "polish", "analyze")):
        return
    text = _plain_text_from_srt(ctx.reviewed_srt or ctx.srt) or ctx.transcript
    if len(text.strip()) < 240:
        return
    await _raise_if_cancelled(ctx.task.id)
    description = ctx.metadata.description or ""
    references = []
    if stage_enabled(ctx.task, "reference_links"):
        for url in reference_urls(description):
            try:
                hint = await asyncio.wait_for(asyncio.to_thread(page_hint, url), timeout=6)
            except Exception as exc:
                logger.info("Link preview skipped (%s)", type(exc).__name__)
                continue
            if hint:
                references.append(hint)
            await _raise_if_cancelled(ctx.task.id)
    if references:
        ctx.metadata.extra["reference_pages"] = [
            {"url": item["url"], "title": item["title"]} for item in references
        ]
    await _emit_timeline_event(
        ctx.task, "transcript.context", stage="polish", step_id="polish",
        message="从首版字幕提取主旨与术语", data={"reference_count": len(references)},
    )
    try:
        preview = await analyze_content(
            sample_transcript(text), ctx.metadata.title[:180],
            metadata={"description": description[:600], "reference_hints": references},
        )
        hints = topic_hints(preview)
        # Do not use identities, count or new "facts" inferred from partial samples.
        evidence = (text + ctx.metadata.title + description).casefold()
        nouns = preview.get("proper_nouns")
        if isinstance(nouns, list):
            grounded = [item.strip() for item in nouns if isinstance(item, str)
                        and 1 < len(item.strip()) <= 80 and item.strip().casefold() in evidence]
            if grounded:
                hints["proper_nouns"] = list(dict.fromkeys(grounded))[:16]
    except Exception as exc:
        logger.warning("Transcript context unavailable (%s)", type(exc).__name__)
        return
    await _raise_if_cancelled(ctx.task.id)
    if "gist" in hints:
        ctx.analysis["gist"] = hints["gist"]
    for key in ("keywords", "main_topics", "proper_nouns"):
        if key in hints:
            ctx.analysis[key] = list(dict.fromkeys([*hints[key], *(ctx.analysis.get(key) or [])]))
