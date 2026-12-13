"""Collect joint visual and transcript evidence before speaker assignment."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import subprocess
import tempfile
from pathlib import Path

from app.core.atomic_file import atomic_write_text
from app.core.pipeline_steps.state import PipelineStep, _raise_if_cancelled
from app.core.workspace_lifecycle import run_in_thread
from app.services.analysis.participant_evidence import extract_identity_evidence, frame_times

logger = logging.getLogger(__name__)


def _extract_frame(video: Path, directory: Path, timestamp: float, width: int = 1280) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    identifier = f"frame:{timestamp:.2f}"
    path = directory / f"frame-{timestamp:.2f}.jpg"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-protocol_whitelist", "file,pipe,crypto,data", "-ss", str(timestamp),
         "-i", str(video), "-frames:v", "1", "-vf", f"scale={width}:-2:force_original_aspect_ratio=decrease", str(path)],
        check=True, timeout=60, capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return {"id": identifier, "time": timestamp, "path": str(path)}


VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac"}


def _distinct_samples(frames: list[dict]) -> list[dict]:
    """A fixed podcast cover is a single observation even if sampled three times."""
    try:
        from PIL import Image, ImageChops, ImageStat
    except ImportError:
        Image = None

    distinct = []
    seen = []
    for frame in frames:
        path = Path(frame["path"])
        if Image is None:
            sample = path.read_bytes()
            if sample in seen:
                continue
        else:
            with Image.open(path) as image:
                sample = image.convert("L").resize((56, 32))
            # Ignore the small pixel differences caused by video compression.
            if any(ImageStat.Stat(ImageChops.difference(sample, prev)).mean[0] < 1 for prev in seen):
                continue
        seen.append(sample)
        distinct.append(frame)
    return distinct


async def estimate_visual_speaker_limit(ctx) -> None:
    """Optionally look at three small frames before allocating ASR/diarization models."""
    from app.core.model_router import resolve_asr_binding, resolve_vlm_binding
    from app.core.pipeline_steps.state import _emit_timeline_event
    from app.core.workflow import stage_enabled
    from app.services.analysis.source_context import speaker_constraints
    from app.services.analysis.vlm import get_vlm_service

    options = ctx.task.options
    if (not stage_enabled(ctx.task, "visual_speaker_count")
            or not stage_enabled(ctx.task, "diarize") or options.get("disable_diarization")
            or options.get("num_speakers") or not ctx.metadata):
        return
    video = Path(ctx.metadata.file_path or "")
    duration = float(ctx.metadata.duration_seconds or 0)
    if not video.is_file() or video.suffix.lower() not in VIDEO_EXTS:
        return
    if duration <= 0:
        from app.services.recognition.chunking import ASRChunker

        try:
            duration = await asyncio.to_thread(ASRChunker().probe_duration, video)
            ctx.metadata.duration_seconds = duration
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return
    if not math.isfinite(duration) or duration < 6:
        return
    exact, low, high = speaker_constraints(ctx.source_context, options)
    if exact:
        return
    context = {"title": (ctx.metadata.title or "")[:120], "description": (ctx.metadata.description or "")[:180]}
    report = {"status": "skipped"}
    message = "未配置可用的视觉模型，按原有线索分离说话人"
    try:
        asr = resolve_asr_binding(ctx.rt, options)
        if not asr.diarize or asr.provider == "moss_cpp":
            return
        binding = resolve_vlm_binding(ctx.rt)
        if binding.configured and binding.enabled:
            await _emit_timeline_event(ctx.task, "speaker.visual.started", stage="asr",
                                       step_id="transcribe", message="抽取 3 帧估计发言人数")
            with tempfile.TemporaryDirectory(dir=ctx.task_dir, prefix="speaker-sample-") as folder:
                frames = []
                for fraction in (0.12, 0.5, 0.87):
                    await _raise_if_cancelled(ctx.task.id)
                    frames.append(await run_in_thread(
                        _extract_frame, video, Path(folder), round(duration * fraction, 2), 560,
                    ))
                await _raise_if_cancelled(ctx.task.id)
                samples = await run_in_thread(_distinct_samples, frames)
                if len(samples) >= 2:
                    report = await run_in_thread(
                        get_vlm_service().describe_participants, samples, context, binding, count_only=True,
                    )
                else:
                    report = {"status": "skipped", "reason": "static_frames"}
            limit = report.get("max_speakers")
            if report.get("reason") == "static_frames":
                message = "抽取的画面相同，跳过视觉估计"
            elif not limit:
                report["status"] = "uncertain"
                message = "画面证据不足，沿用原有说话人范围"
            elif (high and limit > high) or (low and limit < low):
                report["status"] = "conflict"
                message = "画面人数与素材信息冲突，沿用原有说话人范围"
            else:
                report["status"] = "applied"
                ctx.source_context["speaker_count_hint"] = {
                    "min": low or 1, "max": limit, "confidence": report["confidence"],
                    "evidence": "多个全景出现相同的发言群体，仅作人数上限",
                }
                message = f"多个全景一致，本次按最多 {limit} 位说话人分离"
    except Exception as exc:
        logger.warning("Visual speaker estimate unavailable (%s)", type(exc).__name__)
        report = {"status": "failed", "reason": type(exc).__name__}
        message = "画面估计未完成，沿用原有说话人范围"
    await _raise_if_cancelled(ctx.task.id)
    ctx.metadata.extra["visual_speaker_count"] = report
    await _emit_timeline_event(ctx.task, "speaker.visual.result", stage="asr",
                               step_id="transcribe", message=message, data=report)


def _audio_participants_from_context(
    source_context: dict,
    evidence_rows: list[dict],
) -> tuple[list[dict], int | None, bool]:
    participants = []
    seen: set[str] = set()
    for candidate in source_context.get("speaker_candidates") or []:
        if not isinstance(candidate, dict):
            continue
        name = str(candidate.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        matching_quotes = [
            {
                "source": f"cue:{row['index']}",
                "quote": row["quote"],
                "verification": "exact_quote",
            }
            for row in evidence_rows
            if isinstance(row, dict) and isinstance(row.get("quote"), str) and name.casefold() in row["quote"].casefold()
        ]
        if not matching_quotes and candidate.get("evidence"):
            matching_quotes = [{
                "source": "metadata.description",
                "quote": str(candidate.get("evidence")),
                "verification": "source_metadata",
            }]
        participants.append({
            "name": name,
            "role": str(candidate.get("role") or ""),
            "evidence": matching_quotes,
        })
    hint = source_context.get("speaker_count_hint") or {}
    exact = hint.get("exact")
    count_estimate = int(exact) if isinstance(exact, int) and exact > 0 else None
    confidence = float(hint.get("confidence") or 0.0)
    roster_complete = bool(count_estimate and len(participants) == count_estimate and confidence >= 0.85)
    return participants, count_estimate, roster_complete


async def prepare_participant_evidence(ctx) -> None:
    if PipelineStep.POLISH in ctx.done or PipelineStep.ANALYZE in ctx.done:
        return
    metadata = ctx.metadata
    # The lightweight count pass already used the user's image budget.
    # Speaker review still has the transcript and metadata to identify participants.
    if metadata.extra.get("visual_speaker_count") and not ctx.task.options.get("participant_evidence"):
        return
    media_path = Path(metadata.file_path or "")
    suffix = media_path.suffix.lower()
    has_video_file = media_path.is_file() and suffix in VIDEO_EXTS
    has_audio_file = media_path.is_file() and suffix in AUDIO_EXTS
    if not has_video_file and not (has_audio_file and ctx.srt):
        return
    duration = float(metadata.duration_seconds or 0)
    source = {
        "platform": str(metadata.platform or ""), "uploader": metadata.uploader or "",
        "title": metadata.title or "", "description": metadata.description or "",
        "classification": ctx.source_context.get("content_type", ""),
    }
    candidate = re.search(r"播客|访谈|采访|对谈|圆桌|podcast|interview|panel", " ".join(source.values()), re.I)
    # Long audio/video triggers inspection, not an assumption that they are podcasts.
    if (
        not candidate
        and source["classification"] not in {"podcast", "podcast_interview", "interview"}
        and duration < 1800
        and not ctx.task.options.get("participant_evidence")
    ):
        return
    stat = media_path.stat()
    from app.core.model_router import resolve_vlm_binding
    from app.services.analysis.participant_evidence import PARTICIPANT_PROMPT
    if has_video_file:
        binding = resolve_vlm_binding(ctx.rt)
        inputs = {"version": 1, "video": str(media_path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                  "duration": duration, "metadata": source, "srt": ctx.srt,
                  "model": binding.model, "endpoint": binding.api_base, "prompt": PARTICIPANT_PROMPT,
                  "parameters": {key: value for key, value in binding.request_kwargs.items() if key != "api_key"},
                  "user_speaker_count": ctx.task.options.get("num_speakers")}
    else:
        inputs = {"version": 1, "audio": str(media_path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                  "duration": duration, "metadata": source, "srt": ctx.srt,
                  "source_candidates": ctx.source_context.get("speaker_candidates") or [],
                  "speaker_count_hint": ctx.source_context.get("speaker_count_hint") or {},
                  "user_speaker_count": ctx.task.options.get("num_speakers")}
    path = ctx.task_dir / "participant_evidence.json"
    report = None
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("inputs") == inputs and saved.get("status") == "completed":
            report = saved
    except (OSError, ValueError, AttributeError):
        pass
    if report is None:
        from app.core.queue import _release_local_llm_runtime, _release_transcription_models
        from app.services.analysis.vlm import get_vlm_service

        await _raise_if_cancelled(ctx.task.id)
        await asyncio.to_thread(_release_transcription_models)
        try:
            evidence = await extract_identity_evidence(ctx.srt, ctx.task_dir / "identity_evidence.checkpoint.json")
            if has_video_file:
                payload = {"metadata": source, "evidence": evidence["evidence"],
                           "acoustic_speakers": sorted({segment.get("speaker") for segment in ctx.recognition_segments if segment.get("speaker") and segment["speaker"].casefold() != "unknown"}),
                           "user_speaker_count": inputs["user_speaker_count"]}
                frames = []
                for timestamp in frame_times(duration):
                    await _raise_if_cancelled(ctx.task.id)
                    frames.append(await asyncio.to_thread(_extract_frame, media_path, ctx.task_dir / "participant_frames", timestamp))
                report = await asyncio.to_thread(get_vlm_service().describe_participants, frames, payload)
                unusable_intro = frames[0]["id"] in report["unusable_frames"]
                more = frame_times(duration, replace_intro=unusable_intro,
                                   supplement=bool(report["conflicts"] or report["uncertainties"] or not report["roster_complete"]))
                for timestamp in more:
                    if timestamp not in {f["time"] for f in frames}:
                        await _raise_if_cancelled(ctx.task.id)
                        frames.append(await asyncio.to_thread(_extract_frame, media_path, ctx.task_dir / "participant_frames", timestamp))
                if len(frames) > len(report["images"]):
                    report = await asyncio.to_thread(get_vlm_service().describe_participants, frames, payload)
                if evidence["status"] != "completed":
                    report["status"] = "partial"
                    report["uncertainties"].append("全文身份依据提取有未完成批次")
                report["text_evidence"] = evidence
            else:
                participants, count_estimate, roster_complete = _audio_participants_from_context(
                    ctx.source_context, evidence.get("evidence") or [],
                )
                report = {
                    "status": evidence["status"],
                    "participants": participants,
                    "count_estimate": inputs["user_speaker_count"] or count_estimate,
                    "roster_complete": roster_complete,
                    "conflicts": [],
                    "uncertainties": [] if evidence["status"] == "completed" else ["全文身份依据提取有未完成批次"],
                    "text_evidence": evidence,
                }
        except Exception as exc:
            logger.warning("参与者联合分析未完成：%s", exc)
            report = {"status": "failed", "error": str(exc), "participants": []}
        finally:
            await asyncio.to_thread(_release_local_llm_runtime)
        report["inputs"] = inputs
        atomic_write_text(path, json.dumps(report, ensure_ascii=False, indent=2))
    await _raise_if_cancelled(ctx.task.id)
    # Candidate presence and voice binding are separate facts.
    ctx.source_context["participant_evidence"] = {
        key: report.get(key) for key in (
            "status", "participants", "count_estimate", "roster_complete", "conflicts", "uncertainties"
        )
    }
    ctx.metadata.extra["participant_evidence"] = ctx.source_context["participant_evidence"]
